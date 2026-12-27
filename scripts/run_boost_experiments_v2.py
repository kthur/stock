#!/usr/bin/env python3
"""
scripts/run_boost_experiments_v2.py — Targeted Follow-Up Verification for Review Fixes (Exp 1b, 2b, 3b).

Tests every bug fix and previously untested hypothesis identified during adversarial review:
  --exp 1b : Fixed Cost-Aware Step 4b (no unheld entry double-count), KRW RF in GP hurdle,
             stacked GP+hysteresis, futures index STT exemption, FX_CARRY excluded from futures roll,
             and honest gross-notional implied futures financing stress.
  --exp 2b : Clean TR ETF universe (E1VFVN30.VN for Vietnam, MCHI/ASHR for China, native TR
             ^GDAXI/^NZ50 comparison, pure ^NDX vs QQQ dividend gap, direct-USD returns without
             US-holiday FX noise, matching Leland US-ETF cost bps, and G2 bootstrap diffs).
  --exp 3b : Vectorized gap-chained monthly step-bond cov (`raw` vs `horizon_matched` 60d/756d),
             matched-funded-vol / combined-target unfunded FX_CARRY overlay alpha test, G2 stress,
             and G1 lookahead perturbation verification across 5 mid-month cutoffs.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import types
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.evaluate_phase3_promotion_gates import (
    _apply_extra_cost_stress,
    _block_bootstrap_sharpe_diff_ci,
)
from scripts.run_boost_experiments_1_2_3 import (
    BENCH_DIR,
    OMIT_NO_TR_ETF,
    STEP_ONLY_BONDS,
    TR_CACHE_DIR,
    TR_ETF_MAP,
    _g2_eval,
    _lookahead_check,
    _summarize_result,
)
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.data_layer.global_20c_builder import (
    _attach_macro_and_lags,
    _fetch_yf_daily,
    _sanitize_single_bar_glitches,
)
from src.data_layer.multi_asset_registry import get_universe_preset


def run_exp1b() -> Dict[str, Any]:
    print("\n=== EXPERIMENT 1b: Fixed Cost-Aware + Index Futures STT Exemption ===", flush=True)
    variants: List[Tuple[str, Dict[str, Any]]] = [
        ("CASH_ETF_BASE", {"execution_vehicle_mode": "cash_etf"}),
        ("FUT_REAL_15_10R_25S", {"execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0, "futures_roll_cost_bps_annual": 10.0, "futures_short_borrow_bps": 25.0}),
        ("FUT_STTEX_15_10R_25S", {"execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0, "futures_roll_cost_bps_annual": 10.0, "futures_short_borrow_bps": 25.0, "futures_exempt_index_stt": True}),
        ("FUT_STTEX_GROSS_15_10R", {"execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0, "futures_roll_cost_bps_annual": 10.0, "futures_short_borrow_bps": 25.0, "futures_exempt_index_stt": True, "futures_financing_on_gross": True}),
        ("FUT_STTEX_GROSS_25_15R", {"execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 25.0, "futures_roll_cost_bps_annual": 15.0, "futures_short_borrow_bps": 35.0, "futures_exempt_index_stt": True, "futures_financing_on_gross": True}),
        ("CASH_COST_SOLVER_FIXED_H05", {"execution_vehicle_mode": "cash_etf", "enable_cost_aware_solver": True, "cost_aware_horizon_years": 0.50}),
        ("CASH_GP_HURDLE_KRWRF_R10", {"execution_vehicle_mode": "cash_etf", "enable_cost_aware_rebal_hurdle": True, "cost_aware_hurdle_ratio": 1.0, "cost_aware_horizon_years": 0.50}),
        ("CASH_GP_STACK_HYST_R10", {"execution_vehicle_mode": "cash_etf", "enable_cost_aware_rebal_hurdle": True, "cost_aware_stack_hysteresis": True, "cost_aware_hurdle_ratio": 1.0, "cost_aware_horizon_years": 0.50}),
        ("CASH_GP_STACK_HYST_R20", {"execution_vehicle_mode": "cash_etf", "enable_cost_aware_rebal_hurdle": True, "cost_aware_stack_hysteresis": True, "cost_aware_hurdle_ratio": 2.0, "cost_aware_horizon_years": 0.50}),
        ("CASH_GP_STACK_HYST_R50", {"execution_vehicle_mode": "cash_etf", "enable_cost_aware_rebal_hurdle": True, "cost_aware_stack_hysteresis": True, "cost_aware_hurdle_ratio": 5.0, "cost_aware_horizon_years": 0.25}),
        ("FUT_STTEX_SOLV_STACK_R10", {"execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0, "futures_roll_cost_bps_annual": 10.0, "futures_short_borrow_bps": 25.0, "futures_exempt_index_stt": True, "enable_cost_aware_solver": True, "enable_cost_aware_rebal_hurdle": True, "cost_aware_stack_hysteresis": True, "cost_aware_hurdle_ratio": 1.0, "cost_aware_horizon_years": 0.50}),
    ]
    rows: List[Dict[str, Any]] = []
    g2_map: Dict[str, Any] = {}
    la_precomp: Optional[Any] = None
    targets = [
        ("LEGACY46_USD_1X", {"markets": "MULTI_ASSET", "base_currency": "USD", "initial_capital": 72_464.0, "max_gross_leverage": 1.0}),
        ("LEGACY46_KRW_1_45X", {"markets": "MULTI_ASSET", "base_currency": "KRW", "initial_capital": 100_000_000.0, "max_gross_leverage": 1.45}),
        ("G20C_KRW_1_45X", {"markets": "GLOBAL_20C_MULTI_ASSET", "base_currency": "KRW", "initial_capital": 100_000_000.0, "max_gross_leverage": 1.45}),
    ]
    for tgt_lbl, base_kw in targets:
        base_res = None
        since_dt = "2007-01-01" if "LEGACY" in tgt_lbl else "2008-01-01"
        for v_lbl, v_kw in variants:
            kw = {"start_date": "1996-01-01", "end_date": "2026-08-31", "rebalance_freq_days": 24, "target_volatility": 0.12, **base_kw, **v_kw}
            bt = Historical30YrBacktester(**kw)
            res = bt.run_simulation()
            rows.append(_summarize_result(f"{tgt_lbl}__{v_lbl}", bt, res))
            if tgt_lbl == "LEGACY46_KRW_1_45X" and v_lbl == "FUT_STTEX_SOLV_STACK_R10":
                la_precomp = res
            if v_lbl == "CASH_ETF_BASE":
                base_res = res
                g2_map[f"{tgt_lbl}__{v_lbl}"] = _g2_eval(bt, res, None, since_dt=since_dt)
            elif v_lbl in ("FUT_REAL_15_10R_25S", "FUT_STTEX_15_10R_25S", "FUT_STTEX_GROSS_15_10R", "CASH_COST_SOLVER_FIXED_H05", "CASH_GP_STACK_HYST_R10", "CASH_GP_STACK_HYST_R50", "FUT_STTEX_SOLV_STACK_R10"):
                g2_map[f"{tgt_lbl}__{v_lbl}"] = _g2_eval(bt, res, base_res, since_dt=since_dt)

    la = _lookahead_check(
        "EXP1B_LEGACY46_KRW_FUT_STTEX_SOLV_STACK_R10",
        {
            "start_date": "1996-01-01", "end_date": "2026-08-31", "rebalance_freq_days": 24,
            "target_volatility": 0.12, "markets": "MULTI_ASSET", "base_currency": "KRW",
            "initial_capital": 100_000_000.0, "max_gross_leverage": 1.45,
            "execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0,
            "futures_roll_cost_bps_annual": 10.0, "futures_short_borrow_bps": 25.0,
            "futures_exempt_index_stt": True, "enable_cost_aware_solver": True,
            "enable_cost_aware_rebal_hurdle": True, "cost_aware_stack_hysteresis": True,
            "cost_aware_hurdle_ratio": 1.0, "cost_aware_horizon_years": 0.50,
        },
        cuts=["2007-10-01", "2020-02-03", "2024-06-03"],
        precomputed_res=la_precomp,
    )
    payload = {"experiment": "EXP1B_FIXED_COST_AWARE_AND_FUT_STT_EXEMPT", "results": rows, "g2_1_5x_stress": g2_map, "lookahead": la}
    out = BENCH_DIR / "boost_exp1b_v2.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


def _fetch_or_load_tr_ticker(name: str, ticker: str) -> pd.DataFrame:
    TR_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    pq = TR_CACHE_DIR / f"{name}.parquet"
    if pq.exists():
        df = pd.read_parquet(pq)
        df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
        return df
    df, _ = _fetch_yf_daily(ticker, start_date="2005-01-01", end_date="2026-09-01")
    df["Close"] = _sanitize_single_bar_glitches(df["Close"], max_jump=0.30, revert_tol=0.12, window=5)
    df.to_parquet(pq)
    return df


def _run_tr_clean(
    label: str,
    markets_list: List[str],
    base_currency: str,
    capital: float,
    max_lev: float,
    start_date: str,
    local_tr_panels: Dict[str, pd.DataFrame],
    usd_tr_dfs: Dict[str, pd.DataFrame],
    us_etf_keys: set,
) -> Tuple[Historical30YrBacktester, Any, Dict[str, Any]]:
    bt = Historical30YrBacktester(
        start_date=start_date,
        end_date="2026-08-31",
        rebalance_freq_days=24,
        target_volatility=0.12,
        markets=markets_list,
        base_currency=base_currency,
        initial_capital=capital,
        max_gross_leverage=max_lev,
    )
    # Match US-listed ETF frictions in BOTH actual friction calc AND Leland buffer resolver
    bt.MARKET_FRICTION_CONFIG = dict(bt.MARKET_FRICTION_CONFIG)
    us_etf_fric = {
        "sell_stt_rate": 0.00003,
        "brokerage_fee_rate": 0.00005,
        "base_spread_rate": 0.0004,
        "base_volatility": 0.015,
        "impact_coeff": 0.40,
        "is_krx": 0.0,
    }
    for mk in us_etf_keys:
        if mk in markets_list:
            bt.MARKET_FRICTION_CONFIG[mk] = dict(us_etf_fric)

    orig_resolver = bt.unified_allocator.resolve_market_cost_bps

    def _patched_resolver(self_alloc: Any, symbol: Any = None, market: Any = None, default_cost_bps: float = 20.0, config: Any = None) -> float:
        if market in us_etf_keys and market in markets_list:
            return 5.3  # 0.3 bps SEC + 1.0 bps RT brok + 4.0 bps spread
        return orig_resolver(symbol=symbol, market=market, default_cost_bps=default_cost_bps, config=config)

    bt.unified_allocator.resolve_market_cost_bps = types.MethodType(_patched_resolver, bt.unified_allocator)

    bt.load_data()
    assert bt._panels is not None
    dt_s = pd.Timestamp(start_date)
    dt_e = pd.Timestamp("2026-08-31")
    for mk, tr_df in local_tr_panels.items():
        if mk in markets_list:
            bt._panels[mk] = tr_df.loc[(tr_df.index >= dt_s) & (tr_df.index <= dt_e)].copy()
    bt._prepare_matrices()

    # For USD runs, replace US-listed ETF columns directly with USD Adj Close series to eliminate
    # artificial US-holiday FX noise introduced by dividing by FX and multiplying back.
    if base_currency == "USD" and bt._aligned_dates is not None and bt._price_matrix is not None and bt._return_matrix is not None:
        uidx = bt._aligned_dates
        for mk in us_etf_keys:
            if mk in markets_list and mk in usd_tr_dfs and mk in bt._return_matrix.columns:
                u_s = pd.to_numeric(usd_tr_dfs[mk]["Close"], errors="coerce").reindex(uidx).ffill()
                bt._price_matrix[mk] = u_s
                bt._local_price_matrix[mk] = u_s
                bt._return_matrix[mk] = u_s.pct_change(fill_method=None).fillna(0.0)
                if bt._fx_ret_matrix is not None and mk in bt._fx_ret_matrix.columns:
                    bt._fx_ret_matrix[mk] = 0.0
        bt._refresh_np_cache()

    res = bt.run_simulation()
    return bt, res, _summarize_result(label, bt, res)


def run_exp2b() -> Dict[str, Any]:
    print("\n=== EXPERIMENT 2b: Clean TR ETF Universe (E1VFVN30.VN + MCHI + Native TR + Direct USD) ===", flush=True)
    fx_df = pd.read_parquet(REPO_ROOT / "data" / "cache" / "global_20c" / "fx_rates_global_30yr.parquet")
    fx_df.index = pd.to_datetime(fx_df.index).tz_localize(None).normalize()
    macro_df = pd.read_parquet(REPO_ROOT / "data" / "cache" / "historical_30yr" / "macro_series.parquet")
    macro_df.index = pd.to_datetime(macro_df.index).tz_localize(None).normalize()

    # Load clean replacements
    vn_loc_raw = _fetch_or_load_tr_ticker("vietnam_e1vfvn30_local_tr", "E1VFVN30.VN")
    mchi_usd = _fetch_or_load_tr_ticker("china_mchi_usd_tr", "MCHI")
    ashr_usd = _fetch_or_load_tr_ticker("china_ashr_usd_tr", "ASHR")
    csi300_loc = _fetch_or_load_tr_ticker("china_510300_local_tr", "510300.SS")
    ndx_usd = _fetch_or_load_tr_ticker("nasdaq_ndx_pr", "^NDX")

    def _usd_to_local(usd_df: pd.DataFrame, ccy: str) -> pd.DataFrame:
        if ccy == "USD":
            return _attach_macro_and_lags(usd_df.copy(), macro_df)
        fx_s = fx_df[ccy].reindex(usd_df.index).ffill()
        valid = fx_s.notna() & (fx_s > 0.0)
        loc_df = usd_df.loc[valid].copy()
        for col in ("Open", "High", "Low", "Close"):
            loc_df[col] = loc_df[col] / fx_s.loc[valid]
        return _attach_macro_and_lags(loc_df, macro_df)

    # Clean panel set:
    # - Keep native TR indices EQ_DE_DAX (^GDAXI) & EQ_NZ_NZX50 (^NZ50) untouched
    # - Use local-currency E1VFVN30.VN for VIETNAM_HOSE
    # - Use MCHI (2011+) or 510300.SS (2012+) / ASHR (2013+) for CHINA_SSE
    # - Reuse cached US-listed TR ETFs for all remaining equity markets
    local_tr_mchi: Dict[str, pd.DataFrame] = {}
    usd_tr_mchi: Dict[str, pd.DataFrame] = {}
    us_etf_keys_mchi: set = set()
    for mk, tk in TR_ETF_MAP.items():
        if mk in ("EQ_DE_DAX", "EQ_NZ_NZX50"):
            continue  # Keep already-TR native indices
        if mk == "VIETNAM_HOSE":
            local_tr_mchi[mk] = _attach_macro_and_lags(vn_loc_raw.copy(), macro_df)
            continue
        if mk == "CHINA_SSE":
            usd_tr_mchi[mk] = mchi_usd
            local_tr_mchi[mk] = _usd_to_local(mchi_usd, "CNY")
            us_etf_keys_mchi.add(mk)
            continue
        u_df = pd.read_parquet(TR_CACHE_DIR / f"{mk.lower()}_{tk.lower()}_usd_tr.parquet")
        u_df.index = pd.to_datetime(u_df.index).tz_localize(None).normalize()
        l_df = pd.read_parquet(TR_CACHE_DIR / f"{mk.lower()}_{tk.lower()}_local_tr.parquet")
        l_df.index = pd.to_datetime(l_df.index).tz_localize(None).normalize()
        usd_tr_mchi[mk] = u_df
        local_tr_mchi[mk] = l_df
        us_etf_keys_mchi.add(mk)

    # Pure basket-mismatch audit (including ^NDX vs QQQ and E1VFVN30.VN vs VNINDEX and 510300.SS / MCHI / ASHR)
    bt_pr_ref = Historical30YrBacktester(markets="GLOBAL_20C_MULTI_ASSET", base_currency="USD", start_date="2010-01-01", end_date="2026-08-31")
    bt_pr_ref.load_data()
    bt_leg_ref = Historical30YrBacktester(markets="MULTI_ASSET", base_currency="USD", start_date="2010-01-01", end_date="2026-08-31")
    bt_leg_ref.load_data()

    def _cagr_pair(a: pd.Series, b: pd.Series, s_dt: str) -> Dict[str, Any]:
        c = a.dropna().index.intersection(b.dropna().index)
        c = c[c >= pd.Timestamp(s_dt)]
        yrs = (c[-1] - c[0]).days / 365.25
        ca = ((a.loc[c].iloc[-1] / a.loc[c].iloc[0]) ** (1.0 / yrs) - 1.0) * 100.0
        cb = ((b.loc[c].iloc[-1] / b.loc[c].iloc[0]) ** (1.0 / yrs) - 1.0) * 100.0
        return {"start": str(c[0].date()), "a_cagr": round(float(ca), 2), "b_cagr": round(float(cb), 2), "diff_b_minus_a_pp": round(float(cb - ca), 2)}

    qqq_usd = pd.read_parquet(TR_CACHE_DIR / "nasdaq_qqq_usd_tr.parquet")
    qqq_usd.index = pd.to_datetime(qqq_usd.index).tz_localize(None).normalize()
    vn_pr = bt_leg_ref._panels["VIETNAM_HOSE"]["Close"].copy()
    vn_pr.index = pd.to_datetime(vn_pr.index).tz_localize(None).normalize()
    cn_pr = bt_leg_ref._panels["CHINA_SSE"]["Close"].copy()
    cn_pr.index = pd.to_datetime(cn_pr.index).tz_localize(None).normalize()
    cn_pr_usd = cn_pr * fx_df["CNY"].reindex(cn_pr.index).ffill()
    proxy_checks = {
        "NASDAQ_NDX_vs_QQQ": _cagr_pair(ndx_usd["Close"], qqq_usd["Close"], "2012-03-01"),
        "VIETNAM_VNINDEX_local_vs_E1VFVN30": _cagr_pair(vn_pr, vn_loc_raw["Close"], "2014-09-18"),
        "CHINA_SSE_usd_vs_MCHI": _cagr_pair(cn_pr_usd, mchi_usd["Close"], "2012-03-01"),
        "CHINA_SSE_usd_vs_ASHR": _cagr_pair(cn_pr_usd, ashr_usd["Close"], "2013-11-06"),
        "CHINA_SSE_local_vs_510300SS": _cagr_pair(cn_pr, csi300_loc["Close"], "2012-05-04"),
    }
    print("Clean proxy audit:", json.dumps(proxy_checks), flush=True)

    # Also build CSI300 local variant
    local_tr_csi = dict(local_tr_mchi)
    local_tr_csi["CHINA_SSE"] = _attach_macro_and_lags(csi300_loc.copy(), macro_df)
    us_etf_keys_csi = set(us_etf_keys_mchi) - {"CHINA_SSE"}

    leg_mkts = [m for m in get_universe_preset("MULTI_ASSET") if m not in OMIT_NO_TR_ETF]
    g20_mkts = [m for m in get_universe_preset("GLOBAL_20C_MULTI_ASSET") if m not in OMIT_NO_TR_ETF]
    g20_nostep = [m for m in g20_mkts if m not in STEP_ONLY_BONDS]
    # Also 2005-2026 clean subset omitting VIETNAM_HOSE (since E1VFVN30.VN starts 2014-09)
    leg_novn = [m for m in leg_mkts if m != "VIETNAM_HOSE"]
    g20_novn = [m for m in g20_mkts if m != "VIETNAM_HOSE"]

    rows: List[Dict[str, Any]] = []
    cmp_boot: Dict[str, Any] = {}
    windows = [
        ("2015_2026_CLEAN_MCHI_VN30", "2014-09-22", leg_mkts, g20_mkts, g20_nostep, local_tr_mchi, usd_tr_mchi, us_etf_keys_mchi),
        ("2015_2026_CLEAN_CSI300_VN30", "2014-09-22", leg_mkts, g20_mkts, g20_nostep, local_tr_csi, usd_tr_mchi, us_etf_keys_csi),
        ("2011_2026_CLEAN_MCHI_NOVN", "2011-04-04", leg_novn, g20_novn, [m for m in g20_novn if m not in STEP_ONLY_BONDS], local_tr_mchi, usd_tr_mchi, us_etf_keys_mchi),
    ]
    for w_lbl, s_dt, l_mk, g_mk, gn_mk, l_tr, u_tr, us_k in windows:
        for b_lbl, b_ccy, cap, lev in (("USD_1X", "USD", 72_464.0, 1.0), ("KRW_1_45X", "KRW", 100_000_000.0, 1.45)):
            _, res_leg, r_leg = _run_tr_clean(f"{w_lbl}_{b_lbl}_LEG", l_mk, b_ccy, cap, lev, s_dt, l_tr, u_tr, us_k)
            _, res_g20, r_g20 = _run_tr_clean(f"{w_lbl}_{b_lbl}_G20C", g_mk, b_ccy, cap, lev, s_dt, l_tr, u_tr, us_k)
            _, res_gns, r_gns = _run_tr_clean(f"{w_lbl}_{b_lbl}_G20C_NOSTEP", gn_mk, b_ccy, cap, lev, s_dt, l_tr, u_tr, us_k)
            rows.extend([r_leg, r_g20, r_gns])
            # Paired G2 1.5x cost bootstrap: G20C vs LEG
            rl = _apply_extra_cost_stress(res_leg, 0.5)
            rg = _apply_extra_cost_stress(res_g20, 0.5)
            rn = _apply_extra_cost_stress(res_gns, 0.5)
            ci = rl.index.intersection(rg.index).intersection(rn.index)
            cmp_g = _block_bootstrap_sharpe_diff_ci(rg.loc[ci].to_numpy(), rl.loc[ci].to_numpy())
            cmp_g["sharpe_leg"] = cmp_g.pop("sharpe_aa_static")
            cmp_n = _block_bootstrap_sharpe_diff_ci(rn.loc[ci].to_numpy(), rl.loc[ci].to_numpy())
            cmp_n["sharpe_leg"] = cmp_n.pop("sharpe_aa_static")
            cmp_boot[f"{w_lbl}_{b_lbl}"] = {"G20C_vs_LEG_1_5x": cmp_g, "G20C_NOSTEP_vs_LEG_1_5x": cmp_n}

    payload = {
        "experiment": "EXP2B_CLEAN_TR_ETF_UNIVERSE",
        "proxy_audit": proxy_checks,
        "results": rows,
        "paired_1_5x_bootstrap": cmp_boot,
    }
    out = BENCH_DIR / "boost_exp2b_v2.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


def _audit_step_bond_cov_v2() -> List[Dict[str, Any]]:
    sample_dt = pd.Timestamp("2024-06-03")
    bt_d = Historical30YrBacktester(markets="GLOBAL_20C_MULTI_ASSET", base_currency="USD", max_gross_leverage=1.0, use_monthly_cov_for_step_bonds=False)
    bt_d.load_data()
    cov_d, vol_d, mkts_d = bt_d.compute_covariance_matrix(sample_dt)

    bt_r = Historical30YrBacktester(markets="GLOBAL_20C_MULTI_ASSET", base_currency="USD", max_gross_leverage=1.0, use_monthly_cov_for_step_bonds=True, monthly_cov_vol_scale_mode="raw")
    bt_r.load_data()
    cov_r, vol_r, _ = bt_r.compute_covariance_matrix(sample_dt)

    bt_h = Historical30YrBacktester(markets="GLOBAL_20C_MULTI_ASSET", base_currency="USD", max_gross_leverage=1.0, use_monthly_cov_for_step_bonds=True, monthly_cov_vol_scale_mode="horizon_matched")
    bt_h.load_data()
    cov_h, vol_h, _ = bt_h.compute_covariance_matrix(sample_dt)

    sp_i, de_i, fr_i = mkts_d.index("SP500"), mkts_d.index("BOND_DE_10Y"), mkts_d.index("BOND_FR_10Y")

    def _corr(cm: np.ndarray, a: int, b: int) -> float:
        return round(float(cm[a, b] / math.sqrt(max(1e-18, cm[a, a] * cm[b, b]))), 3)

    out: List[Dict[str, Any]] = []
    for k in sorted(STEP_ONLY_BONDS):
        j = mkts_d.index(k)
        out.append({
            "bond": k,
            "daily_vol_pct": round(float(vol_d[j] * 100.0), 2),
            "raw_36m_vol_pct": round(float(vol_r[j] * 100.0), 2),
            "hm_60d_vol_pct": round(float(vol_h[j] * 100.0), 2),
            "peer_de_60d_vol_pct": round(float(vol_d[de_i] * 100.0), 2),
            "hm_corr_sp500": _corr(cov_h, j, sp_i),
            "hm_corr_de10y": _corr(cov_h, j, de_i),
            "raw_corr_fr10y": _corr(cov_r, j, fr_i),
            "hm_corr_fr10y": _corr(cov_h, j, fr_i),
        })
    print("Cov v2 audit (2024-06-03 USD):", json.dumps(out), flush=True)
    return out


def run_exp3b() -> Dict[str, Any]:
    print("\n=== EXPERIMENT 3b: Vectorized Horizon-Matched Cov + Matched-Vol Unfunded FX Overlay ===", flush=True)
    cov_audit = _audit_step_bond_cov_v2()

    variants: List[Tuple[str, Dict[str, Any]]] = [
        ("G20C_BASE", {}),
        ("G20C_MCOV_RAW", {"use_monthly_cov_for_step_bonds": True, "monthly_cov_vol_scale_mode": "raw"}),
        ("G20C_MCOV_HM", {"use_monthly_cov_for_step_bonds": True, "monthly_cov_vol_scale_mode": "horizon_matched"}),
        ("G20C_UFX_ADDITIVE", {"unfunded_fx_carry_overlay": True, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30, "fx_overlay_vol_target_mode": "additive"}),
        ("G20C_UFX_MATCHED_VOL", {"unfunded_fx_carry_overlay": True, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30, "fx_overlay_vol_target_mode": "matched_funded_vol"}),
        ("G20C_MCOV_HM_UFX_MATCHED_VOL", {"use_monthly_cov_for_step_bonds": True, "monthly_cov_vol_scale_mode": "horizon_matched", "unfunded_fx_carry_overlay": True, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30, "fx_overlay_vol_target_mode": "matched_funded_vol"}),
        ("G20C_MCOV_HM_UFX_COMB_TARGET", {"use_monthly_cov_for_step_bonds": True, "monthly_cov_vol_scale_mode": "horizon_matched", "unfunded_fx_carry_overlay": True, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30, "fx_overlay_vol_target_mode": "combined_target"}),
        ("G20C_MCOV_HM_UFX_MV_FUT_STTEX", {
            "use_monthly_cov_for_step_bonds": True, "monthly_cov_vol_scale_mode": "horizon_matched",
            "unfunded_fx_carry_overlay": True, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30,
            "fx_overlay_vol_target_mode": "matched_funded_vol",
            "execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0,
            "futures_roll_cost_bps_annual": 10.0, "futures_short_borrow_bps": 25.0,
            "futures_exempt_index_stt": True,
        }),
    ]
    rows: List[Dict[str, Any]] = []
    g2_map: Dict[str, Any] = {}
    la_precomp: Optional[Any] = None
    for tgt_lbl, base_kw in (
        ("USD_1X", {"base_currency": "USD", "initial_capital": 72_464.0, "max_gross_leverage": 1.0}),
        ("KRW_1_45X", {"base_currency": "KRW", "initial_capital": 100_000_000.0, "max_gross_leverage": 1.45}),
    ):
        bt_leg = Historical30YrBacktester(start_date="1996-01-01", end_date="2026-08-31", rebalance_freq_days=24, target_volatility=0.12, markets="MULTI_ASSET", **base_kw)
        res_leg = bt_leg.run_simulation()
        for v_lbl, v_kw in variants:
            kw = {"start_date": "1996-01-01", "end_date": "2026-08-31", "rebalance_freq_days": 24, "target_volatility": 0.12, "markets": "GLOBAL_20C_MULTI_ASSET", **base_kw, **v_kw}
            bt = Historical30YrBacktester(**kw)
            res = bt.run_simulation()
            rows.append(_summarize_result(f"{tgt_lbl}__{v_lbl}", bt, res))
            if tgt_lbl == "KRW_1_45X" and v_lbl == "G20C_MCOV_HM_UFX_MATCHED_VOL":
                la_precomp = res
            if v_lbl in ("G20C_BASE", "G20C_MCOV_HM", "G20C_UFX_MATCHED_VOL", "G20C_MCOV_HM_UFX_MATCHED_VOL", "G20C_MCOV_HM_UFX_MV_FUT_STTEX"):
                g2_map[f"{tgt_lbl}__{v_lbl}"] = _g2_eval(bt, res, res_leg, since_dt="2008-01-01")

    la = _lookahead_check(
        "EXP3B_G20C_KRW_MCOV_HM_UFX_MATCHED_VOL",
        {
            "start_date": "1996-01-01", "end_date": "2026-08-31", "rebalance_freq_days": 24,
            "target_volatility": 0.12, "markets": "GLOBAL_20C_MULTI_ASSET",
            "base_currency": "KRW", "initial_capital": 100_000_000.0, "max_gross_leverage": 1.45,
            "use_monthly_cov_for_step_bonds": True, "monthly_cov_vol_scale_mode": "horizon_matched",
            "unfunded_fx_carry_overlay": True, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30,
            "fx_overlay_vol_target_mode": "matched_funded_vol",
        },
        cuts=["2007-10-01", "2019-03-15", "2020-02-03", "2022-06-15", "2024-06-03"],
        precomputed_res=la_precomp,
    )
    payload = {"experiment": "EXP3B_HORIZON_MATCHED_COV_AND_MATCHED_VOL_FX", "cov_audit_2024_06_03": cov_audit, "results": rows, "g2_1_5x_stress": g2_map, "lookahead": la}
    out = BENCH_DIR / "boost_exp3b_v2.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exp", choices=["1b", "2b", "3b", "all"], required=True)
    args = parser.parse_args()
    if args.exp in ("1b", "all"):
        run_exp1b()
    if args.exp in ("2b", "all"):
        run_exp2b()
    if args.exp in ("3b", "all"):
        run_exp3b()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
