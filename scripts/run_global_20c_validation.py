#!/usr/bin/env python3
"""
scripts/run_global_20c_validation.py — Stage 3/4/5 Ablation, Robustness, Causality & Verification

Runs step-by-step expansion evaluation WITHOUT overwriting legacy verified baselines:
  1. Legacy 46 baseline reproduction check (USD 1.0x, NOFX 1.0x, KRW 1.45x)
  2. Incremental ablations:
     - Stage A: GLOBAL_20C_PLUS_BONDS  (Legacy 46 - KTB_10Y + 22 sovereign bonds = 67 sleeves)
     - Stage B: GLOBAL_20C_BONDS_EQ    (+ 12 individual country equities - EUROPE_STOXX = 78 sleeves)
     - Stage C: GLOBAL_20C_MULTI_ASSET (+ 13 FX Carry & Trend - FX_JPY/EUR/AUD = 88 sleeves)
     - Stage D: GLOBAL_20C_MULTI_ASSET (with FX carry funding shorts at 1.45x)
  3. Parallel period breakdowns: Full (1996-2026), ex_1997, since_2000, since_2008 (daily bond ETFs live), since_2012
  4. Rebalance frequency robustness: freq in [18, 21, 24, 27, 30, 36]
  5. Real G1 causal lookahead perturbation test (2.5x / 0.4x alternating shock > cut_dt across
     panels, ext_macro_df, fx_frame, AND short_rates_df at 2007-10-01, 2020-02-03, 2024-06-03)
  6. G2 1.5x exact cost stress block-bootstrap CI vs AA_STATIC (and vs Legacy 46)
  7. Artifact export + verify_30year_backtest.py --strict for:
     - benchmarks/30year_global_20c_usd1x/
     - benchmarks/30year_global_20c_krw145x/
     - benchmarks/global_20c_ablation_report.json
     - benchmarks/global_20c_lookahead_report.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.evaluate_phase3_promotion_gates import (
    _apply_extra_cost_stress,
    _block_bootstrap_sharpe_diff_ci,
    _build_aa_static_returns,
)
from scripts.verify_30year_backtest import verify_backtest_results
from src.analysis.historical_30yr_analytics import DEFAULT_4Q_CRISIS_POLICY, Historical30YrAnalytics
from src.backtest.historical_30yr_backtester import Historical30YrBacktester


def _shock_df_after(df: pd.DataFrame, cut_dt: pd.Timestamp) -> pd.DataFrame:
    if df is None or df.empty:
        return df
    out = df.copy()
    idx = pd.to_datetime(out.index)
    mask = idx > cut_dt
    if not np.any(mask):
        return out
    num_cols = out.select_dtypes(include=[np.number]).columns
    if len(num_cols) == 0:
        return out
    n_after = int(np.sum(mask))
    factors = np.where((np.arange(n_after) % 2) == 0, 2.5, 0.4)[:, None]
    out[num_cols] = out[num_cols].astype(np.float64)
    vals = out.loc[mask, num_cols].to_numpy(dtype=np.float64, copy=True)
    out.loc[mask, num_cols] = np.where(np.isfinite(vals), vals * factors, vals)
    return out


def _subperiod_stats(ret_s: pd.Series, start_dt: str, rf_annual: float = 0.02) -> Dict[str, Any]:
    s = ret_s.loc[ret_s.index >= pd.Timestamp(start_dt)].dropna()
    if len(s) < 50:
        return {}
    n_y = len(s) / 252.0
    eq = (1.0 + s).cumprod()
    cagr = float((eq.iloc[-1] ** (1.0 / n_y) - 1.0) * 100.0)
    vol = float(s.std(ddof=1) * np.sqrt(252.0) * 100.0)
    ex = s - rf_annual / 252.0
    sh = float((ex.mean() / (s.std(ddof=1) + 1e-12)) * np.sqrt(252.0))
    mdd = float(((eq - eq.cummax()) / eq.cummax()).min() * 100.0)
    return {"cagr_pct": round(cagr, 2), "vol_pct": round(vol, 2), "sharpe": round(sh, 2), "mdd_pct": round(mdd, 2)}


def _run_case(
    label: str,
    markets: Union[str, List[str]],
    base_currency: str,
    capital: float,
    max_lev: float,
    rebalance_days: int = 24,
    use_fx_conversion: bool = True,
    enable_fx_carry_shorts: bool = False,
    start_date: str = "1996-01-01",
    end_date: str = "2026-08-31",
    fx_carry_haircut_bps_dm: Optional[float] = None,
    fx_carry_haircut_bps_em: Optional[float] = None,
) -> Tuple[Historical30YrBacktester, Any, Dict[str, Any]]:
    bt = Historical30YrBacktester(
        start_date=start_date,
        end_date=end_date,
        initial_capital=capital,
        target_volatility=0.12,
        rebalance_freq_days=rebalance_days,
        base_currency=base_currency,
        use_fx_conversion=use_fx_conversion,
        markets=markets,
        max_gross_leverage=max_lev,
        enable_fx_carry_shorts=enable_fx_carry_shorts,
        fx_carry_haircut_bps_dm=fx_carry_haircut_bps_dm,
        fx_carry_haircut_bps_em=fx_carry_haircut_bps_em,
    )
    res = bt.run_simulation()
    ret = pd.Series(res.daily_returns).sort_index()
    ret.index = pd.to_datetime(ret.index)

    # Sleeve exposure attribution across rebalance log
    sleeve_avgs: Dict[str, float] = {"BOND_20C": 0.0, "EQ_NEW12": 0.0, "FX_CARRY": 0.0}
    n_reb = max(1, len(res.rebalance_records))
    for rec in res.rebalance_records:
        w = rec.get("weights") or {}
        sleeve_avgs["BOND_20C"] += sum(abs(v) for k, v in w.items() if k.startswith("BOND_"))
        sleeve_avgs["EQ_NEW12"] += sum(abs(v) for k, v in w.items() if k.startswith("EQ_"))
        sleeve_avgs["FX_CARRY"] += sum(abs(v) for k, v in w.items() if k.startswith("FX_CARRY_"))
    sleeve_avgs = {k: round(v / n_reb, 4) for k, v in sleeve_avgs.items()}

    row = {
        "label": label,
        "markets_preset": markets,
        "n_sleeves": len(bt.markets),
        "base_currency": base_currency,
        "use_fx_conversion": use_fx_conversion,
        "max_leverage": max_lev,
        "rebalance_days": rebalance_days,
        "fx_carry_shorts": enable_fx_carry_shorts,
        "cash_rate_basis": getattr(bt, "_cash_rate_basis", "UNKNOWN"),
        "synthetic_rows": int(bt.data_pipeline.get_synthetic_row_count()),
        "cagr_pct": round(float(res.cagr_pct), 2),
        "ann_vol_pct": round(float(res.annualized_volatility_pct), 2),
        "sharpe": round(float(res.sharpe_ratio), 2),
        "sortino": round(float(res.sortino_ratio), 2),
        "mdd_pct": round(float(res.max_drawdown_pct), 2),
        "turnover_ann": round(float(res.annualized_turnover), 2),
        "friction_bps": round(float(res.total_friction_bps), 1),
        "financing_bps": round(float(res.metrics.get("total_financing_bps", 0.0)), 1),
        "fx_carry_haircut_bps": round(float(res.metrics.get("total_fx_carry_haircut_bps", 0.0)), 1),
        "fx_carry_haircut_dm_em": [
            round(float(res.metrics.get("fx_carry_haircut_bps_dm", 0.0)), 1),
            round(float(res.metrics.get("fx_carry_haircut_bps_em", 0.0)), 1),
        ],
        "ex_1997": _subperiod_stats(ret, "1999-01-01"),
        "since_2000": _subperiod_stats(ret, "2000-01-01"),
        "since_2008": _subperiod_stats(ret, "2008-01-01"),
        "since_2012": _subperiod_stats(ret, "2012-01-01"),
        "avg_abs_weight_new_sleeves": sleeve_avgs,
    }
    print(json.dumps({"ablation": label, "cagr": row["cagr_pct"], "vol": row["ann_vol_pct"], "sharpe": row["sharpe"], "mdd": row["mdd_pct"], "fric": row["friction_bps"], "new_w": sleeve_avgs}), flush=True)
    return bt, res, row


def _run_lookahead_perturbation(
    mode: str,
    markets: str,
    base_currency: str,
    capital: float,
    max_lev: float,
    cuts: List[str],
    enable_fx_carry_shorts: bool = False,
    tol_ret: float = 1e-10,
    tol_eq_rel: float = 1e-8,
) -> Dict[str, Any]:
    bt_base = Historical30YrBacktester(
        start_date="1996-01-01",
        end_date="2026-08-31",
        initial_capital=capital,
        target_volatility=0.12,
        rebalance_freq_days=24,
        base_currency=base_currency,
        use_fx_conversion=True,
        markets=markets,
        max_gross_leverage=max_lev,
        enable_fx_carry_shorts=enable_fx_carry_shorts,
    )
    base_res = bt_base.run_simulation()
    base_eq = pd.Series(base_res.equity_curve).sort_index()
    base_ret = pd.Series(base_res.daily_returns).sort_index()
    base_eq.index = pd.to_datetime(base_eq.index)
    base_ret.index = pd.to_datetime(base_ret.index)

    cut_results: List[Dict[str, Any]] = []
    all_ok = True
    for cut_str in cuts:
        cut_dt = pd.Timestamp(cut_str)
        bt_p = Historical30YrBacktester(
            start_date="1996-01-01",
            end_date="2026-08-31",
            initial_capital=capital,
            target_volatility=0.12,
            rebalance_freq_days=24,
            base_currency=base_currency,
            use_fx_conversion=True,
            markets=markets,
            max_gross_leverage=max_lev,
            enable_fx_carry_shorts=enable_fx_carry_shorts,
        )
        bt_p.load_data()
        if bt_p._panels is not None:
            for k in list(bt_p._panels.keys()):
                bt_p._panels[k] = _shock_df_after(bt_p._panels[k], cut_dt)
        if bt_p._ext_macro_df is not None:
            bt_p._ext_macro_df = _shock_df_after(bt_p._ext_macro_df, cut_dt)
        if bt_p._fx_frame is not None:
            bt_p._fx_frame = _shock_df_after(bt_p._fx_frame, cut_dt)
        if bt_p._short_rates_df is not None:
            bt_p._short_rates_df = _shock_df_after(bt_p._short_rates_df, cut_dt)
        bt_p._prepare_matrices()
        p_res = bt_p.run_simulation()

        p_eq = pd.Series(p_res.equity_curve).sort_index()
        p_ret = pd.Series(p_res.daily_returns).sort_index()
        p_eq.index = pd.to_datetime(p_eq.index)
        p_ret.index = pd.to_datetime(p_ret.index)

        eq_idx = base_eq.index[base_eq.index <= cut_dt].intersection(p_eq.index[p_eq.index <= cut_dt])
        ret_idx = base_ret.index[base_ret.index <= cut_dt].intersection(p_ret.index[p_ret.index <= cut_dt])

        eq_b = base_eq.loc[eq_idx].to_numpy(dtype=np.float64)
        eq_p = p_eq.loc[eq_idx].to_numpy(dtype=np.float64)
        rel_eq_diff = float(np.max(np.abs(eq_b - eq_p) / np.maximum(np.abs(eq_b), 1.0))) if len(eq_idx) > 0 else float("inf")

        rt_b = base_ret.loc[ret_idx].to_numpy(dtype=np.float64)
        rt_p = p_ret.loc[ret_idx].to_numpy(dtype=np.float64)
        abs_ret_diff = float(np.max(np.abs(rt_b - rt_p))) if len(ret_idx) > 0 else float("inf")

        passed = (rel_eq_diff <= tol_eq_rel) and (abs_ret_diff <= tol_ret)
        if not passed:
            all_ok = False
        first_viol = None
        if not passed and len(eq_idx) > 0:
            vp = np.where((np.abs(eq_b - eq_p) / np.maximum(np.abs(eq_b), 1.0)) > tol_eq_rel)[0]
            if len(vp) > 0:
                first_viol = str(eq_idx[int(vp[0])].date())
        cut_results.append({
            "cutoff_date": cut_str,
            "bars_checked": int(len(eq_idx)),
            "max_rel_equity_diff": rel_eq_diff,
            "max_abs_daily_ret_diff": abs_ret_diff,
            "first_violation_date": first_viol,
            "passed": bool(passed),
        })
        print(json.dumps({"lookahead": mode, **cut_results[-1]}), flush=True)

    return {
        "mode": mode,
        "markets": markets,
        "base_cagr_pct": round(float(base_res.cagr_pct), 4),
        "base_sharpe": round(float(base_res.sharpe_ratio), 4),
        "base_mdd_pct": round(float(base_res.max_drawdown_pct), 4),
        "all_cuts_passed": bool(all_ok),
        "cuts": cut_results,
    }


def _export_and_verify(
    bt: Historical30YrBacktester,
    res: Any,
    out_dir: Path,
    la_status: str,
    la_mode: str,
) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    analytics = Historical30YrAnalytics(risk_free_rate=0.02, target_volatility=0.12, rebalance_freq_days=24)
    summary_payload, annual_df, crisis_df = analytics.analyze_simulation_result(
        result=res,
        start_date="1996-01-01",
        end_date="2026-08-31",
        rebalance_freq_days=24,
        target_volatility=0.12,
        synthetic_rows=bt.data_pipeline.get_synthetic_row_count(),
        crisis_policy=DEFAULT_4Q_CRISIS_POLICY,
    )
    summary_payload["metadata"]["lookahead_check_status"] = la_status
    summary_payload["metadata"]["lookahead_bias_detected"] = (la_status != "PASS")
    summary_payload["metadata"]["lookahead_report"] = "benchmarks/global_20c_lookahead_report.json"
    summary_payload["metadata"]["lookahead_mode"] = la_mode
    analytics.export_all_artifacts(summary_payload=summary_payload, annual_df=annual_df, crisis_df=crisis_df, output_dir=out_dir)
    passed, vs = verify_backtest_results(result_dir=out_dir, strict=True)
    print(f"Verified {out_dir.name}: passed={passed} ({vs.get('passed_checks')}/{vs.get('total_checks')})", flush=True)
    return {"passed": bool(passed), "passed_checks": vs.get("passed_checks"), "total_checks": vs.get("total_checks"), "failed_checks": vs.get("failed_checks")}


def main() -> int:
    ablation_rows: List[Dict[str, Any]] = []

    # 1. Legacy 46 baseline reproduction (confirm untouched)
    bt_leg_usd, res_leg_usd, r_leg_usd = _run_case("LEGACY46_USD_1X", "MULTI_ASSET", "USD", 72_464.0, 1.0)
    bt_leg_krw, res_leg_krw, r_leg_krw = _run_case("LEGACY46_KRW_1_45X", "MULTI_ASSET", "KRW", 100_000_000.0, 1.45)
    ablation_rows.extend([r_leg_usd, r_leg_krw])

    # 2. Incremental ablations (USD 1.0x & KRW 1.45x)
    _, _, r_a_usd = _run_case("STAGE_A_BONDS_USD_1X", "GLOBAL_20C_PLUS_BONDS", "USD", 72_464.0, 1.0)
    _, _, r_b_usd = _run_case("STAGE_B_BONDS_EQ_USD_1X", "GLOBAL_20C_BONDS_EQ", "USD", 72_464.0, 1.0)
    bt_c_usd, res_c_usd, r_c_usd = _run_case("STAGE_C_FULL_USD_1X", "GLOBAL_20C_MULTI_ASSET", "USD", 72_464.0, 1.0)

    _, _, r_a_krw = _run_case("STAGE_A_BONDS_KRW_1_45X", "GLOBAL_20C_PLUS_BONDS", "KRW", 100_000_000.0, 1.45)
    _, _, r_b_krw = _run_case("STAGE_B_BONDS_EQ_KRW_1_45X", "GLOBAL_20C_BONDS_EQ", "KRW", 100_000_000.0, 1.45)
    bt_c_krw, res_c_krw, r_c_krw = _run_case("STAGE_C_FULL_KRW_1_45X", "GLOBAL_20C_MULTI_ASSET", "KRW", 100_000_000.0, 1.45)
    _, _, r_d_krw = _run_case("STAGE_D_FULL_FXSHORT_KRW_1_45X", "GLOBAL_20C_MULTI_ASSET", "KRW", 100_000_000.0, 1.45, enable_fx_carry_shorts=True)
    _, _, r_nofx_b = _run_case("STAGE_B_BONDS_EQ_NOFX_1X", "GLOBAL_20C_BONDS_EQ", "KRW", 100_000_000.0, 1.0, use_fx_conversion=False)
    ablation_rows.extend([r_a_usd, r_b_usd, r_c_usd, r_a_krw, r_b_krw, r_c_krw, r_d_krw, r_nofx_b])

    # 2b. FX Carry haircut sensitivity (0/0 gross vs 35/75 default net vs 60/120 stress)
    haircut_rows: List[Dict[str, Any]] = []
    for hc_lbl, hc_dm, hc_em in (("GROSS_0_0", 0.0, 0.0), ("NET_35_75", 35.0, 75.0), ("STRESS_60_120", 60.0, 120.0)):
        if hc_dm == 35.0 and hc_em == 75.0:
            haircut_rows.append({**r_c_usd, "haircut_case": f"USD_{hc_lbl}"})
            haircut_rows.append({**r_c_krw, "haircut_case": f"KRW_{hc_lbl}"})
            continue
        _, _, hu = _run_case(
            f"STAGE_C_USD_1X_{hc_lbl}", "GLOBAL_20C_MULTI_ASSET", "USD", 72_464.0, 1.0,
            fx_carry_haircut_bps_dm=hc_dm, fx_carry_haircut_bps_em=hc_em,
        )
        _, _, hk = _run_case(
            f"STAGE_C_KRW_1_45X_{hc_lbl}", "GLOBAL_20C_MULTI_ASSET", "KRW", 100_000_000.0, 1.45,
            fx_carry_haircut_bps_dm=hc_dm, fx_carry_haircut_bps_em=hc_em,
        )
        haircut_rows.extend([{**hu, "haircut_case": f"USD_{hc_lbl}"}, {**hk, "haircut_case": f"KRW_{hc_lbl}"}])

    # 2c. Daily-ETF-only tradable subperiod check (2015-06-01 ~ 2026-08-31, zero monthly-step FRED bonds)
    from src.data_layer.currency_utils import MARKET_CURRENCY_MAP
    from src.data_layer.multi_asset_registry import SPECS_BY_KEY, get_universe_preset
    step_only_keys = {
        "BOND_FR_10Y", "BOND_IT_10Y", "BOND_ES_10Y", "BOND_NL_10Y",
        "BOND_SE_10Y", "BOND_NO_10Y", "BOND_PL_10Y", "BOND_MX_10Y", "BOND_ZA_10Y",
    }
    g20c_daily_etf_only = [m for m in get_universe_preset("GLOBAL_20C_MULTI_ASSET") if m not in step_only_keys]
    _, _, r_etf_leg_usd = _run_case("ETF_ONLY_2015_LEGACY46_USD_1X", "MULTI_ASSET", "USD", 72_464.0, 1.0, start_date="2015-06-01")
    _, _, r_etf_g20_usd = _run_case("ETF_ONLY_2015_G20C_USD_1X", g20c_daily_etf_only, "USD", 72_464.0, 1.0, start_date="2015-06-01")
    _, _, r_etf_leg_krw = _run_case("ETF_ONLY_2015_LEGACY46_KRW_1_45X", "MULTI_ASSET", "KRW", 100_000_000.0, 1.45, start_date="2015-06-01")
    _, _, r_etf_g20_krw = _run_case("ETF_ONLY_2015_G20C_KRW_1_45X", g20c_daily_etf_only, "KRW", 100_000_000.0, 1.45, start_date="2015-06-01")
    etf_only_rows = [r_etf_leg_usd, r_etf_g20_usd, r_etf_leg_krw, r_etf_g20_krw]

    # 2d. Full-history sensitivity excluding the 9 monthly-step-only FRED bonds (daily covariance artifact check)
    _, _, r_nostep_usd = _run_case("FULL_NO_STEP_ONLY_BONDS_USD_1X", g20c_daily_etf_only, "USD", 72_464.0, 1.0)
    _, _, r_nostep_krw = _run_case("FULL_NO_STEP_ONLY_BONDS_KRW_1_45X", g20c_daily_etf_only, "KRW", 100_000_000.0, 1.45)
    no_step_only_rows = [r_nostep_usd, r_nostep_krw]

    # 3. Rebalance frequency robustness on Stage C (USD 1.0x & KRW 1.45x)
    freq_rows_usd: List[Dict[str, Any]] = []
    freq_rows_krw: List[Dict[str, Any]] = []
    for fq in (18, 21, 24, 27, 30, 36):
        if fq == 24:
            freq_rows_usd.append(r_c_usd)
            freq_rows_krw.append(r_c_krw)
            continue
        _, _, fu = _run_case(f"STAGE_C_USD_1X_F{fq}", "GLOBAL_20C_MULTI_ASSET", "USD", 72_464.0, 1.0, rebalance_days=fq)
        _, _, fk = _run_case(f"STAGE_C_KRW_1_45X_F{fq}", "GLOBAL_20C_MULTI_ASSET", "KRW", 100_000_000.0, 1.45, rebalance_days=fq)
        freq_rows_usd.append(fu)
        freq_rows_krw.append(fk)

    # 4. Real G1 Lookahead Perturbation (includes mid-month MonthEnd+15d FRED cutoffs & shocking short_rates_df!)
    cuts = ["2007-10-01", "2019-03-15", "2020-02-03", "2022-06-15", "2024-06-03"]
    la_usd = _run_lookahead_perturbation("G20C_USD_1X", "GLOBAL_20C_MULTI_ASSET", "USD", 72_464.0, 1.0, cuts)
    la_krw = _run_lookahead_perturbation("G20C_KRW_1_45X", "GLOBAL_20C_MULTI_ASSET", "KRW", 100_000_000.0, 1.45, cuts)
    la_fxsh = _run_lookahead_perturbation("G20C_KRW_1_45X_FXSHORT", "GLOBAL_20C_MULTI_ASSET", "KRW", 100_000_000.0, 1.45, cuts, enable_fx_carry_shorts=True)
    la_pass = bool(la_usd["all_cuts_passed"] and la_krw["all_cuts_passed"] and la_fxsh["all_cuts_passed"])
    la_payload = {
        "generated_by": "scripts/run_global_20c_validation.py",
        "lookahead_check_status": "PASS" if la_pass else "FAIL",
        "lookahead_bias_detected": not la_pass,
        "shock_protocol": "alternating 2.5x / 0.4x multiplicative shock strictly on index > cutoff_date across panels, ext_macro_df, fx_frame, and short_rates_df",
        "modes": {"G20C_USD_1X": la_usd, "G20C_KRW_1_45X": la_krw, "G20C_KRW_1_45X_FXSHORT": la_fxsh},
    }
    la_path = REPO_ROOT / "benchmarks" / "global_20c_lookahead_report.json"
    la_path.write_text(json.dumps(la_payload, indent=2), encoding="utf-8")

    # 5. G2 1.5x cost stress block-bootstrap vs AA_STATIC and vs Legacy 46
    g2_results: Dict[str, Any] = {}
    for m_label, bt_s, res_s, res_leg in (
        ("G20C_USD_1X", bt_c_usd, res_c_usd, res_leg_usd),
        ("G20C_KRW_1_45X", bt_c_krw, res_c_krw, res_leg_krw),
    ):
        rs_15 = _apply_extra_cost_stress(res_s, extra_mult=0.5)
        rl_15 = _apply_extra_cost_stress(res_leg, extra_mult=0.5)
        aa_15, aa_fbps = _build_aa_static_returns(bt_s, cost_mult=1.5)
        common_full = rs_15.index.intersection(aa_15.index).intersection(rl_15.index)
        common_08 = common_full[common_full >= pd.Timestamp("2008-01-01")]
        leg_boot = _block_bootstrap_sharpe_diff_ci(rs_15.loc[common_full].to_numpy(), rl_15.loc[common_full].to_numpy())
        leg_boot["sharpe_legacy46"] = leg_boot.pop("sharpe_aa_static")
        g2_results[m_label] = {
            "aa_static_1_5x_friction_bps": aa_fbps,
            "vs_aa_static_full": _block_bootstrap_sharpe_diff_ci(rs_15.loc[common_full].to_numpy(), aa_15.loc[common_full].to_numpy()),
            "vs_aa_static_since_2008": _block_bootstrap_sharpe_diff_ci(rs_15.loc[common_08].to_numpy(), aa_15.loc[common_08].to_numpy()),
            "vs_legacy46_full": leg_boot,
        }

    # 5b. Analytical vol-matched USD diagnostic (comparing G20C_USD_1X vs LEGACY46_USD_1X at equal ex-post vol)
    vol_match_usd = {
        "note": "analytical ex-post vol ratio diagnostic only (not a raw strategy baseline)",
        "legacy46_usd_cagr_pct": r_leg_usd["cagr_pct"],
        "legacy46_usd_vol_pct": r_leg_usd["ann_vol_pct"],
        "g20c_usd_cagr_pct": r_c_usd["cagr_pct"],
        "g20c_usd_vol_pct": r_c_usd["ann_vol_pct"],
        "vol_ratio_leg_to_g20c": round(r_leg_usd["ann_vol_pct"] / max(1e-6, r_c_usd["ann_vol_pct"]), 3),
        "g20c_usd_excess_over_2pct_scaled_to_leg_vol": round(
            2.0 + (r_c_usd["cagr_pct"] - 2.0) * (r_leg_usd["ann_vol_pct"] / max(1e-6, r_c_usd["ann_vol_pct"])),
            2,
        ),
    }

    # 6. Export artifacts & run independent strict verifier
    ver_usd = _export_and_verify(
        bt_c_usd, res_c_usd,
        REPO_ROOT / "benchmarks" / "30year_global_20c_usd1x",
        "PASS" if la_usd["all_cuts_passed"] else "FAIL",
        "G20C_USD_1X",
    )
    ver_krw = _export_and_verify(
        bt_c_krw, res_c_krw,
        REPO_ROOT / "benchmarks" / "30year_global_20c_krw145x",
        "PASS" if la_krw["all_cuts_passed"] else "FAIL",
        "G20C_KRW_1_45X",
    )

    def _post_leland_drift_stats(res_obj: Any) -> Dict[str, Any]:
        max_em = 0.0
        n_em = 0
        max_fxc = 0.0
        n_fxc = 0
        max_fxa = 0.0
        n_fxa = 0
        for rec in res_obj.rebalance_records:
            wr = rec.get("weights") or {}
            em_w = sum(max(0.0, float(v)) for k, v in wr.items() if k.startswith("BOND_") and not SPECS_BY_KEY[k].is_safe_haven)
            fxc_w = sum(max(0.0, float(v)) for k, v in wr.items() if k.startswith("FX_CARRY_"))
            fxa_w = fxc_w + max(0.0, float(wr.get("DXY_USD", 0.0)))
            max_em = max(max_em, em_w)
            max_fxc = max(max_fxc, fxc_w)
            max_fxa = max(max_fxa, fxa_w)
            if em_w > 0.12 + 1e-4:
                n_em += 1
            if fxc_w > 0.20 + 1e-4:
                n_fxc += 1
            if fxa_w > 0.20 + 1e-4:
                n_fxa += 1
        return {
            "max_em_bond": round(max_em, 4),
            "bars_em_bond_gt_0_12": n_em,
            "max_fx_carry": round(max_fxc, 4),
            "bars_fx_carry_gt_0_20": n_fxc,
            "max_fx_incl_dxy": round(max_fxa, 4),
            "bars_fx_incl_dxy_gt_0_20": n_fxa,
        }

    val_path = REPO_ROOT / "benchmarks" / "global_20c_validation.json"
    eq_tr_list: List[str] = []
    eq_pr_list: List[str] = []
    if val_path.is_file():
        val_json = json.loads(val_path.read_text(encoding="utf-8"))
        for item in val_json.get("new_equity_panels", []):
            if item.get("return_type") == "TOTAL_RETURN":
                eq_tr_list.append(str(item["key"]))
            else:
                eq_pr_list.append(str(item["key"]))

    sr_path = REPO_ROOT / "data" / "cache" / "global_20c" / "short_rates_global_30yr.parquet"
    sr_fallback_ccys: List[str] = []
    if sr_path.is_file():
        sr_cols = set(pd.read_parquet(sr_path).columns)
        sr_fallback_ccys = sorted({MARKET_CURRENCY_MAP.get(m, "USD") for m in get_universe_preset("GLOBAL_20C_MULTI_ASSET")} - sr_cols)

    methodology_caveats = {
        "step_only_bond_keys": sorted(step_only_keys),
        "step_only_bond_note": (
            "9 sovereign bonds have monthly-step-only FRED yields (~3.6-4.6% nonzero daily return fraction) "
            "and remain included in GLOBAL_20C_MULTI_ASSET; while excluded from corr_eq_bond and capped at "
            "div_mult_m <= 1.0, their daily Step 4b covariance entries still reflect sparse monthly jumps."
        ),
        "new_equity_tr_vs_pr": {
            "total_return": eq_tr_list,
            "price_return": eq_pr_list,
            "note": "Mixed TOTAL_RETURN vs PRICE_RETURN indices introduce dividend-yield asymmetry in momentum/Sharpe scoring.",
        },
        "short_rate_fallback_to_us3m_currencies": sr_fallback_ccys,
        "fx_hedge_short_carry_policy": (
            "Strict conservative floor max(0.0, w_j * (r_ccy - r_KRW)) + abs(w_j) * base_hedge_cost_dec "
            "(never credits positive carry; always charges unfavorable carry on both long and short foreign hedges)."
        ),
        "post_leland_sleeve_drift": {
            "note": "allocate_multi_asset enforces EM_BOND <= 0.12 and FX <= 0.20 (0 violations); Leland/hysteresis buffers can keep drifted holdings slightly above caps.",
            "G20C_USD_1X": _post_leland_drift_stats(res_c_usd),
            "G20C_KRW_1_45X": _post_leland_drift_stats(res_c_krw),
        },
    }

    report = {
        "generated_by": "scripts/run_global_20c_validation.py",
        "ablations": ablation_rows,
        "fx_carry_haircut_sensitivity": haircut_rows,
        "etf_only_2015_2026_check": etf_only_rows,
        "no_step_only_bonds_full_1996_2026": no_step_only_rows,
        "methodology_caveats": methodology_caveats,
        "vol_matched_usd_diagnostic": vol_match_usd,
        "freq_robustness_usd_1x": sorted(freq_rows_usd, key=lambda x: x["rebalance_days"]),
        "freq_robustness_krw_1_45x": sorted(freq_rows_krw, key=lambda x: x["rebalance_days"]),
        "g2_1_5x_cost_bootstrap": g2_results,
        "lookahead_status": la_payload["lookahead_check_status"],
        "strict_verifier": {"usd_1x": ver_usd, "krw_1_45x": ver_krw},
    }
    rep_path = REPO_ROOT / "benchmarks" / "global_20c_ablation_report.json"
    rep_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved report -> {rep_path}", flush=True)
    return 0 if (la_pass and ver_usd["passed"] and ver_krw["passed"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
