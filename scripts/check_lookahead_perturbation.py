"""
scripts/check_lookahead_perturbation.py — Real G1 Causal Lookahead Perturbation Test.

Mutates ALL future price, return, macro, and FX bars strictly AFTER each cutoff date T_cut
(shocking future values by 2.5x / 0.4x alternating) and verifies that Historical30YrBacktester
equity curve and daily returns on every bar <= T_cut remain identical (max abs diff <= 1e-8).

Covers:
  - LEGACY46 baselines: USD_1X, NOFX_1X, KRW_1_45X
  - Winning S3+S4+S7+DEDUP alpha candidates: USD_DEDUP_NOFX_TR_125X, KRW_TR_DYNLEV
  - Equity-only 18-market baseline: BASE18_HONEST

Outputs: benchmarks/lookahead_perturbation_report.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.data_layer.multi_asset_registry import get_universe_preset


def _shock_df_after(df: pd.DataFrame, cut_dt: pd.Timestamp) -> pd.DataFrame:
    """Multiply all numeric columns strictly after cut_dt by alternating huge shocks."""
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
    # Apply multiplicative shock strictly after cutoff_date
    out.loc[mask, num_cols] = np.where(np.isfinite(vals), vals * factors, vals)
    return out


def _run_perturbation_case(
    mode: str,
    base_currency: str,
    capital: float,
    max_lev: float,
    cut_dates: List[str],
    use_fx_conversion: bool = True,
    markets: Optional[List[str]] = None,
    bt_kwargs: Optional[Dict[str, Any]] = None,
    tol_ret: float = 1e-10,
    tol_eq_rel: float = 1e-8,
) -> Dict[str, Any]:
    extra_kw = dict(bt_kwargs or {})
    mkts = list(markets) if markets is not None else ["MULTI_ASSET"]
    bt_base = Historical30YrBacktester(
        start_date="1996-01-01",
        end_date="2026-08-31",
        initial_capital=capital,
        target_volatility=0.12,
        rebalance_freq_days=24,
        base_currency=base_currency,
        use_fx_conversion=use_fx_conversion,
        markets=mkts,
        max_gross_leverage=max_lev,
        **extra_kw,
    )
    base_res = bt_base.run_simulation()
    base_eq = pd.Series(base_res.equity_curve).sort_index()
    base_ret = pd.Series(base_res.daily_returns).sort_index()
    base_eq.index = pd.to_datetime(base_eq.index)
    base_ret.index = pd.to_datetime(base_ret.index)

    cut_results: List[Dict[str, Any]] = []
    all_passed = True

    for cut_str in cut_dates:
        cut_dt = pd.Timestamp(cut_str)
        bt_p = Historical30YrBacktester(
            start_date="1996-01-01",
            end_date="2026-08-31",
            initial_capital=capital,
            target_volatility=0.12,
            rebalance_freq_days=24,
            base_currency=base_currency,
            use_fx_conversion=use_fx_conversion,
            markets=mkts,
            max_gross_leverage=max_lev,
            **extra_kw,
        )
        bt_p.load_data()
        if bt_p._panels is not None:
            for k in list(bt_p._panels.keys()):
                bt_p._panels[k] = _shock_df_after(bt_p._panels[k], cut_dt)
        if bt_p._ext_macro_df is not None:
            bt_p._ext_macro_df = _shock_df_after(bt_p._ext_macro_df, cut_dt)
        if bt_p._fx_frame is not None:
            bt_p._fx_frame = _shock_df_after(bt_p._fx_frame, cut_dt)
        if bool(getattr(bt_p, "use_tr_etf_splice", False)):
            _tr_dir = REPO_ROOT / "data" / "cache" / "tr_etf_experiment"
            _tr_map = {
                "SP500": "SPY", "NASDAQ": "QQQ", "RUSSELL2000": "IWM", "KOSPI": "EWY",
                "JAPAN_TSE": "EWJ", "CHINA_SSE": "FXI", "INDIA_NSE": "INDY", "TAIWAN_TWSE": "EWT",
                "AUSTRALIA_ASX": "EWA", "HKEX": "EWH", "SINGAPORE_SGX": "EWS", "CANADA_TSX": "EWC",
            }
            _ovr: Dict[str, pd.DataFrame] = {}
            for _m, _tk in _tr_map.items():
                _p = _tr_dir / f"{_tk}_tr.parquet"
                if _m in mkts and _p.exists():
                    _tdf = _shock_df_after(pd.read_parquet(_p), cut_dt)
                    _mask_t = pd.to_datetime(_tdf.index) > cut_dt
                    if "Close" in _tdf.columns and np.any(_mask_t):
                        _tdf.loc[_mask_t, "Close"] = _tdf.loc[_mask_t, "Close"] * 1.15
                    _ovr[_m] = _tdf
            bt_p._tr_etf_overrides = _ovr
        bt_p._prepare_matrices()
        pert_res = bt_p.run_simulation()

        p_eq = pd.Series(pert_res.equity_curve).sort_index()
        p_ret = pd.Series(pert_res.daily_returns).sort_index()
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
            all_passed = False

        # Find first violating date if any
        first_viol = None
        if not passed and len(eq_idx) > 0:
            v_pos = np.where((np.abs(eq_b - eq_p) / np.maximum(np.abs(eq_b), 1.0)) > tol_eq_rel)[0]
            if len(v_pos) > 0:
                first_viol = str(eq_idx[int(v_pos[0])].date())

        cut_results.append({
            "cutoff_date": cut_str,
            "bars_checked": int(len(eq_idx)),
            "max_rel_equity_diff": rel_eq_diff,
            "max_abs_daily_ret_diff": abs_ret_diff,
            "first_violation_date": first_viol,
            "passed": bool(passed),
        })
        print(json.dumps({"mode": mode, **cut_results[-1]}), flush=True)

    bt_config = {
        "start_date": str(bt_base.start_date),
        "end_date": str(bt_base.end_date),
        "initial_capital": round(float(bt_base.initial_capital), 4),
        "target_volatility": round(float(bt_base.target_volatility), 6),
        "rebalance_freq_days": int(bt_base.rebalance_freq_days),
        "rebalance_offset": int(bt_base.rebalance_offset),
        "base_currency": str(bt_base.base_currency).upper(),
        "use_fx_conversion": bool(bt_base.use_fx_conversion),
        "markets": list(bt_base.markets),
        "max_gross_leverage": round(float(bt_base.max_gross_leverage), 6),
        "execution_vehicle_mode": str(bt_base.execution_vehicle_mode),
        "enable_dynamic_fx_hedge": bool(bt_base.enable_dynamic_fx_hedge),
        "vol_parity_exp": round(float(bt_base.vol_parity_exp), 6),
        "damp_rel_drift_bypass": round(float(bt_base.damp_rel_drift_bypass), 6),
        "cash_corr_blend": round(float(bt_base.multi_asset_engine.cash_corr_blend), 6),
        "cash_corr_gamma": round(float(bt_base.multi_asset_engine.cash_corr_gamma), 6),
        "include_credit_in_cash_corr_solver": bool(bt_base.multi_asset_engine.include_credit_in_cash_corr_solver),
        "safe_cash_max_deploy": round(float(bt_base.multi_asset_engine.safe_cash_max_deploy), 6),
        "total_friction_multiplier": round(float(bt_base.total_friction_multiplier), 6),
        "slippage_multiplier": round(float(bt_base.slippage_multiplier), 6),
        "use_tr_etf_splice": bool(bt_base.use_tr_etf_splice),
        "staggered_signal_only": bool(bt_base.staggered_signal_only),
        "dynamic_financing_leverage": bool(bt_base.dynamic_financing_leverage),
        "financing_hurdle_spread_bps": round(float(bt_base.financing_hurdle_spread_bps), 6),
        "cost_efficiency_k": round(float(bt_base.cost_efficiency_k), 6),
    }
    return {
        "mode": mode,
        "config": bt_config,
        "cash_rate_basis": getattr(bt_base, "_cash_rate_basis", None),
        "cash_rate_warning": getattr(bt_base, "_cash_rate_warning", None),
        "base_cagr_pct": round(float(base_res.cagr_pct), 4),
        "base_sharpe": round(float(base_res.sharpe_ratio), 4),
        "base_mdd_pct": round(float(base_res.max_drawdown_pct), 4),
        "all_cuts_passed": bool(all_passed),
        "cuts": cut_results,
    }


def main() -> int:
    cuts = ["2007-10-01", "2020-02-03", "2024-06-03"]
    legacy46 = get_universe_preset("MULTI_ASSET")
    dedup_nofx = [
        m for m in legacy46 if m not in ("INDIA_BSE", "CHINA_SZSE") and not m.startswith("FX_")
    ]
    base18 = [
        "SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ",
        "CHINA_SSE", "CHINA_SZSE", "JAPAN_TSE", "INDIA_NSE", "INDIA_BSE",
        "EUROPE_STOXX", "VIETNAM_HOSE", "TAIWAN_TWSE", "AUSTRALIA_ASX",
        "BRAZIL_B3", "HKEX", "SINGAPORE_SGX", "CANADA_TSX",
    ]

    modes_out: Dict[str, Any] = {}
    cases = [
        ("USD_1X", "USD", 72_464.0, 1.0, True, legacy46, {}),
        ("NOFX_1X", "KRW", 100_000_000.0, 1.0, False, legacy46, {}),
        ("KRW_1_45X", "KRW", 100_000_000.0, 1.45, True, legacy46, {}),
        (
            "USD_DEDUP_NOFX_TR_125X",
            "USD",
            72_464.0,
            1.25,
            True,
            dedup_nofx,
            {"use_tr_etf_splice": True, "dynamic_financing_leverage": True},
        ),
        (
            "KRW_TR_DYNLEV",
            "KRW",
            100_000_000.0,
            1.45,
            True,
            legacy46,
            {"use_tr_etf_splice": True, "dynamic_financing_leverage": True},
        ),
        ("BASE18_HONEST", "KRW", 100_000_000.0, 1.0, True, base18, {}),
        (
            "KRW_NOTR_LEGACY",
            "KRW",
            100_000_000.0,
            1.45,
            True,
            legacy46,
            {"use_tr_etf_splice": False, "dynamic_financing_leverage": False},
        ),
    ]
    for mode, ccy, cap, lev, use_fx, mkts, kw in cases:
        modes_out[mode] = _run_perturbation_case(
            mode, ccy, cap, lev, cuts, use_fx_conversion=use_fx, markets=mkts, bt_kwargs=kw
        )

    overall_pass = all(bool(rep["all_cuts_passed"]) for rep in modes_out.values())
    total_cuts = sum(len(rep["cuts"]) for rep in modes_out.values())
    passed_cuts = sum(sum(1 for c in rep["cuts"] if c["passed"]) for rep in modes_out.values())
    payload = {
        "generated_by": "scripts/check_lookahead_perturbation.py",
        "lookahead_check_status": "PASS" if overall_pass else "FAIL",
        "lookahead_bias_detected": not overall_pass,
        "total_cuts": total_cuts,
        "passed_cuts": passed_cuts,
        "shock_protocol": "alternating 2.5x / 0.4x multiplicative shock strictly on index > cutoff_date across panels, ext_macro_df, and fx_frame",
        "modes": modes_out,
    }
    out_path = REPO_ROOT / "benchmarks" / "lookahead_perturbation_report.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved: {out_path} | STATUS={payload['lookahead_check_status']} ({passed_cuts}/{total_cuts})", flush=True)
    return 0 if overall_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
