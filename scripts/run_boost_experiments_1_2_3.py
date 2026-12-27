#!/usr/bin/env python3
"""
scripts/run_boost_experiments_1_2_3.py — Sequential Experiments 1, 2, and 3 (/boost).

Saves JSON outputs cleanly under `benchmarks/boost_exp{1,2,3}_*.json` WITHOUT overwriting
any verified legacy production baselines or production caches.

  --exp 1 : `futures_repo` vehicle mode (spread + roll/margin/gross-financing stress)
            & cost-aware Step 4b solver + Gârleanu-Pedersen rebalancing hurdle
  --exp 2 : Unified dividend-adjusted Total Return ETF equity universe (2005/2010/2012/full)
            comparing LEGACY46 vs GLOBAL_20C under identical TR data & friction regimes
  --exp 3 : GLOBAL_20C monthly-return covariance replacement for 9 step-only FRED bonds
            (with gap-duration normalization for BOND_MX_10Y) + unfunded capital-efficient
            FX_CARRY overlay separation + combined Exp 1+3 ablation, robustness & G1 lookahead
"""

from __future__ import annotations

import argparse
import json
import math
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
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.data_layer.currency_utils import MARKET_CURRENCY_MAP
from src.data_layer.global_20c_builder import _attach_macro_and_lags, _fetch_yf_daily, _sanitize_single_bar_glitches
from src.data_layer.multi_asset_registry import get_universe_preset

TR_CACHE_DIR = REPO_ROOT / "data" / "cache" / "tr_etf_experiment"
BENCH_DIR = REPO_ROOT / "benchmarks"

# 1-to-1 matched USD-listed dividend-adjusted Total Return ETFs (excluding duplicate/no-ETF KOSDAQ, CHINA_SZSE, INDIA_BSE)
TR_ETF_MAP: Dict[str, str] = {
    "SP500": "SPY",
    "NASDAQ": "QQQ",
    "RUSSELL2000": "IWM",
    "KOSPI": "EWY",
    "JAPAN_TSE": "EWJ",
    "CHINA_SSE": "FXI",
    "INDIA_NSE": "INDY",
    "EUROPE_STOXX": "VGK",
    "VIETNAM_HOSE": "VNM",
    "TAIWAN_TWSE": "EWT",
    "AUSTRALIA_ASX": "EWA",
    "BRAZIL_B3": "EWZ",
    "HKEX": "EWH",
    "SINGAPORE_SGX": "EWS",
    "CANADA_TSX": "EWC",
    "EQ_DE_DAX": "EWG",
    "EQ_GB_FTSE": "EWU",
    "EQ_FR_CAC": "EWQ",
    "EQ_CH_SMI": "EWL",
    "EQ_NL_AEX": "EWN",
    "EQ_IT_FTSEMIB": "EWI",
    "EQ_ES_IBEX": "EWP",
    "EQ_SE_OMX": "EWD",
    "EQ_NZ_NZX50": "ENZL",
    "EQ_MX_IPC": "EWW",
    "EQ_ZA_TOP40": "EZA",
    "EQ_MY_KLSE": "EWM",
}
OMIT_NO_TR_ETF = {"KOSDAQ", "CHINA_SZSE", "INDIA_BSE"}
STEP_ONLY_BONDS = {
    "BOND_ES_10Y", "BOND_FR_10Y", "BOND_IT_10Y", "BOND_MX_10Y",
    "BOND_NL_10Y", "BOND_NO_10Y", "BOND_PL_10Y", "BOND_SE_10Y", "BOND_ZA_10Y",
}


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


def _shock_df_after(df: pd.DataFrame, cut_dt: pd.Timestamp) -> pd.DataFrame:
    if df is None or df.empty:
        return df
    out = df.copy()
    mask = pd.to_datetime(out.index) > cut_dt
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


def _summarize_result(label: str, bt: Historical30YrBacktester, res: Any) -> Dict[str, Any]:
    ret = pd.Series(res.daily_returns).sort_index()
    ret.index = pd.to_datetime(ret.index)
    n_reb = max(1, len(res.rebalance_records))
    sleeve_avgs: Dict[str, float] = {"EQUITY": 0.0, "RATES": 0.0, "BOND_20C": 0.0, "STEP_BONDS": 0.0, "FX_CARRY": 0.0}
    for rec in res.rebalance_records:
        w = rec.get("weights") or {}
        sleeve_avgs["BOND_20C"] += sum(abs(v) for k, v in w.items() if k.startswith("BOND_"))
        sleeve_avgs["STEP_BONDS"] += sum(abs(v) for k, v in w.items() if k in STEP_ONLY_BONDS)
        sleeve_avgs["FX_CARRY"] += sum(abs(v) for k, v in w.items() if k.startswith("FX_CARRY_"))
        sleeve_avgs["EQUITY"] += sum(abs(v) for k, v in w.items() if k.startswith("EQ_") or k in ("SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "JAPAN_TSE", "CHINA_SSE", "INDIA_NSE", "EUROPE_STOXX", "VIETNAM_HOSE", "TAIWAN_TWSE", "AUSTRALIA_ASX", "BRAZIL_B3", "HKEX", "SINGAPORE_SGX", "CANADA_TSX"))
        sleeve_avgs["RATES"] += sum(abs(v) for k, v in w.items() if k.startswith("BOND_") or k in ("IEF", "TLT", "TIP", "SHY", "TBILL_US"))
    sleeve_avgs = {k: round(v / n_reb, 4) for k, v in sleeve_avgs.items()}

    row = {
        "label": label,
        "n_sleeves": len(bt.markets),
        "n_bars": int(len(ret)),
        "start_date": bt.start_date,
        "base_currency": bt.base_currency,
        "max_leverage": bt.max_gross_leverage,
        "vehicle": bt.execution_vehicle_mode,
        "eff_borrow_spread_bps": res.metrics.get("eff_borrow_spread_bps"),
        "cagr_pct": round(float(res.cagr_pct), 2),
        "ann_vol_pct": round(float(res.annualized_volatility_pct), 2),
        "sharpe": round(float(res.sharpe_ratio), 2),
        "sortino": round(float(res.sortino_ratio), 2),
        "mdd_pct": round(float(res.max_drawdown_pct), 2),
        "turnover_ann": round(float(res.annualized_turnover), 2),
        "rebalance_events": int(len(res.rebalance_records)),
        "friction_bps": round(float(res.total_friction_bps), 1),
        "financing_bps": round(float(res.metrics.get("total_financing_bps", 0.0)), 1),
        "funding_debt_bps": round(float(res.metrics.get("total_funding_debt_bps", 0.0)), 1),
        "short_borrow_bps": round(float(res.metrics.get("total_short_borrow_bps", 0.0)), 1),
        "futures_roll_bps": round(float(res.metrics.get("total_futures_roll_bps", 0.0)), 1),
        "fx_carry_haircut_bps": round(float(res.metrics.get("total_fx_carry_haircut_bps", 0.0)), 1),
        "total_drag_bps": round(float(res.total_friction_bps) + float(res.metrics.get("total_financing_bps", 0.0)), 1),
        "avg_funded_gross": res.metrics.get("avg_funded_gross", 0.0),
        "avg_fx_overlay_gross": res.metrics.get("avg_fx_overlay_gross", 0.0),
        "ex_1997": _subperiod_stats(ret, "1999-01-01"),
        "since_2000": _subperiod_stats(ret, "2000-01-01"),
        "since_2007": _subperiod_stats(ret, "2007-01-01"),
        "since_2008": _subperiod_stats(ret, "2008-01-01"),
        "since_2012": _subperiod_stats(ret, "2012-01-01"),
        "avg_abs_weights": sleeve_avgs,
    }
    print(json.dumps({
        "run": label,
        "cagr": row["cagr_pct"],
        "vol": row["ann_vol_pct"],
        "sharpe": row["sharpe"],
        "mdd": row["mdd_pct"],
        "turn": row["turnover_ann"],
        "fric": row["friction_bps"],
        "fin": row["financing_bps"],
        "drag": row["total_drag_bps"],
        "fx_ov_w": row["avg_fx_overlay_gross"],
        "step_w": sleeve_avgs["STEP_BONDS"],
    }), flush=True)
    return row


def _g2_eval(bt: Historical30YrBacktester, res: Any, ref_res: Optional[Any] = None, since_dt: str = "2007-01-01") -> Dict[str, Any]:
    rs_15 = _apply_extra_cost_stress(res, extra_mult=0.5)
    aa_15, aa_fbps = _build_aa_static_returns(bt, cost_mult=1.5)
    common = rs_15.index.intersection(aa_15.index)
    common_s = common[common >= pd.Timestamp(since_dt)]
    out: Dict[str, Any] = {
        "aa_static_1_5x_friction_bps": aa_fbps,
        "vs_aa_static_full": _block_bootstrap_sharpe_diff_ci(rs_15.loc[common].to_numpy(), aa_15.loc[common].to_numpy()),
        f"vs_aa_static_since_{since_dt[:4]}": _block_bootstrap_sharpe_diff_ci(rs_15.loc[common_s].to_numpy(), aa_15.loc[common_s].to_numpy()),
    }
    if ref_res is not None:
        rf_15 = _apply_extra_cost_stress(ref_res, extra_mult=0.5)
        ci_r = rs_15.index.intersection(rf_15.index)
        cmp_r = _block_bootstrap_sharpe_diff_ci(rs_15.loc[ci_r].to_numpy(), rf_15.loc[ci_r].to_numpy())
        cmp_r["sharpe_ref"] = cmp_r.pop("sharpe_aa_static")
        out["vs_ref_full"] = cmp_r
    return out


def _lookahead_check(mode: str, kwargs: Dict[str, Any], cuts: List[str], precomputed_res: Optional[Any] = None) -> Dict[str, Any]:
    if precomputed_res is not None:
        res_b = precomputed_res
    else:
        bt_b = Historical30YrBacktester(**kwargs)
        res_b = bt_b.run_simulation()
    eq_b_s = pd.Series(res_b.equity_curve).sort_index()
    rt_b_s = pd.Series(res_b.daily_returns).sort_index()
    eq_b_s.index = pd.to_datetime(eq_b_s.index)
    rt_b_s.index = pd.to_datetime(rt_b_s.index)

    all_ok = True
    cut_rows: List[Dict[str, Any]] = []
    for c_str in cuts:
        cut_dt = pd.Timestamp(c_str)
        bt_p = Historical30YrBacktester(**kwargs)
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
        res_p = bt_p.run_simulation()
        eq_p_s = pd.Series(res_p.equity_curve).sort_index()
        rt_p_s = pd.Series(res_p.daily_returns).sort_index()
        eq_p_s.index = pd.to_datetime(eq_p_s.index)
        rt_p_s.index = pd.to_datetime(rt_p_s.index)

        eq_idx = eq_b_s.index[eq_b_s.index <= cut_dt].intersection(eq_p_s.index[eq_p_s.index <= cut_dt])
        rt_idx = rt_b_s.index[rt_b_s.index <= cut_dt].intersection(rt_p_s.index[rt_p_s.index <= cut_dt])
        eb, ep = eq_b_s.loc[eq_idx].to_numpy(np.float64), eq_p_s.loc[eq_idx].to_numpy(np.float64)
        rb, rp = rt_b_s.loc[rt_idx].to_numpy(np.float64), rt_p_s.loc[rt_idx].to_numpy(np.float64)
        rel_eq = float(np.max(np.abs(eb - ep) / np.maximum(np.abs(eb), 1.0))) if len(eq_idx) else float("inf")
        abs_rt = float(np.max(np.abs(rb - rp))) if len(rt_idx) else float("inf")
        ok = (rel_eq <= 1e-8) and (abs_rt <= 1e-10)
        if not ok:
            all_ok = False
        cut_rows.append({"cutoff_date": c_str, "bars_checked": int(len(eq_idx)), "max_rel_equity_diff": rel_eq, "max_abs_daily_ret_diff": abs_rt, "passed": ok})
        print(json.dumps({"lookahead": mode, **cut_rows[-1]}), flush=True)
    return {"mode": mode, "all_cuts_passed": all_ok, "cuts": cut_rows}


# ==============================================================================
# Experiment 1: futures_repo & Cost-Aware Step 4b / Rebalancing Hurdle
# ==============================================================================

def run_exp1() -> Dict[str, Any]:
    print("\n=== EXPERIMENT 1: futures_repo & Cost-Aware Rebalancing ===", flush=True)
    variants: List[Tuple[str, Dict[str, Any]]] = [
        ("CASH_ETF_BASE", {"execution_vehicle_mode": "cash_etf"}),
        ("FUTURES_REPO_15_0ROLL", {"execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0, "futures_roll_cost_bps_annual": 0.0}),
        ("FUTURES_REPO_REAL_15_10R_25S", {"execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0, "futures_roll_cost_bps_annual": 10.0, "futures_short_borrow_bps": 25.0}),
        ("FUTURES_REPO_STRESS_25_20R", {"execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 25.0, "futures_roll_cost_bps_annual": 20.0, "futures_short_borrow_bps": 35.0}),
        ("FUTURES_REPO_GROSS_25_15R", {"execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 25.0, "futures_roll_cost_bps_annual": 15.0, "futures_short_borrow_bps": 35.0, "futures_financing_on_gross": True}),
        ("CASH_COST_SOLVER_H05", {"execution_vehicle_mode": "cash_etf", "enable_cost_aware_solver": True, "cost_aware_horizon_years": 0.50}),
        ("CASH_GP_HURDLE_R10", {"execution_vehicle_mode": "cash_etf", "enable_cost_aware_rebal_hurdle": True, "cost_aware_hurdle_ratio": 1.0, "cost_aware_horizon_years": 0.50}),
        ("CASH_COST_BOTH", {"execution_vehicle_mode": "cash_etf", "enable_cost_aware_solver": True, "enable_cost_aware_rebal_hurdle": True, "cost_aware_hurdle_ratio": 1.0, "cost_aware_horizon_years": 0.50}),
        ("CASH_GP_HURDLE_R20", {"execution_vehicle_mode": "cash_etf", "enable_cost_aware_rebal_hurdle": True, "cost_aware_hurdle_ratio": 2.0, "cost_aware_horizon_years": 0.50}),
        ("CASH_GP_HIGH_PEN_R50", {"execution_vehicle_mode": "cash_etf", "enable_cost_aware_rebal_hurdle": True, "cost_aware_hurdle_ratio": 5.0, "cost_aware_horizon_years": 0.25}),
        ("FUT_REAL_COST_BOTH", {"execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0, "futures_roll_cost_bps_annual": 10.0, "futures_short_borrow_bps": 25.0, "enable_cost_aware_solver": True, "enable_cost_aware_rebal_hurdle": True, "cost_aware_hurdle_ratio": 1.0, "cost_aware_horizon_years": 0.50}),
        ("FUT_REAL_GP_R50_SOLV", {"execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0, "futures_roll_cost_bps_annual": 10.0, "futures_short_borrow_bps": 25.0, "enable_cost_aware_solver": True, "enable_cost_aware_rebal_hurdle": True, "cost_aware_hurdle_ratio": 5.0, "cost_aware_horizon_years": 0.25}),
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
        for v_lbl, v_kw in variants:
            kw = {"start_date": "1996-01-01", "end_date": "2026-08-31", "rebalance_freq_days": 24, "target_volatility": 0.12, **base_kw, **v_kw}
            bt = Historical30YrBacktester(**kw)
            res = bt.run_simulation()
            rows.append(_summarize_result(f"{tgt_lbl}__{v_lbl}", bt, res))
            if tgt_lbl == "LEGACY46_KRW_1_45X" and v_lbl == "FUT_REAL_COST_BOTH":
                la_precomp = res
            if v_lbl == "CASH_ETF_BASE":
                base_res = res
                g2_map[f"{tgt_lbl}__{v_lbl}"] = _g2_eval(bt, res, None, since_dt="2007-01-01" if "LEGACY" in tgt_lbl else "2008-01-01")
            elif v_lbl in ("FUTURES_REPO_15_0ROLL", "FUTURES_REPO_REAL_15_10R_25S", "FUTURES_REPO_GROSS_25_15R", "CASH_COST_BOTH", "CASH_GP_HIGH_PEN_R50", "FUT_REAL_COST_BOTH", "FUT_REAL_GP_R50_SOLV"):
                g2_map[f"{tgt_lbl}__{v_lbl}"] = _g2_eval(bt, res, base_res, since_dt="2007-01-01" if "LEGACY" in tgt_lbl else "2008-01-01")

    la = _lookahead_check(
        "EXP1_LEGACY46_KRW_FUT_REAL_COST_BOTH",
        {
            "start_date": "1996-01-01", "end_date": "2026-08-31", "rebalance_freq_days": 24,
            "target_volatility": 0.12, "markets": "MULTI_ASSET", "base_currency": "KRW",
            "initial_capital": 100_000_000.0, "max_gross_leverage": 1.45,
            "execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0,
            "futures_roll_cost_bps_annual": 10.0, "futures_short_borrow_bps": 25.0,
            "enable_cost_aware_solver": True, "enable_cost_aware_rebal_hurdle": True,
            "cost_aware_hurdle_ratio": 1.0, "cost_aware_horizon_years": 0.50,
        },
        cuts=["2007-10-01", "2020-02-03", "2024-06-03"],
        precomputed_res=la_precomp,
    )
    payload = {"experiment": "EXP1_FUTURES_REPO_AND_COST_AWARE", "results": rows, "g2_1_5x_stress": g2_map, "lookahead": la}
    out = BENCH_DIR / "boost_exp1_futures_repo_cost_aware.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


# ==============================================================================
# Experiment 2: Unified Total-Return ETF Equity Universe
# ==============================================================================

def _build_or_load_tr_etf_panels(fx_df: pd.DataFrame, macro_df: pd.DataFrame) -> Tuple[Dict[str, pd.DataFrame], Dict[str, Any]]:
    TR_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    panels_local: Dict[str, pd.DataFrame] = {}
    audit: Dict[str, Any] = {}
    for mkt_key, tk in TR_ETF_MAP.items():
        pq = TR_CACHE_DIR / f"{mkt_key.lower()}_{tk.lower()}_local_tr.parquet"
        usd_pq = TR_CACHE_DIR / f"{mkt_key.lower()}_{tk.lower()}_usd_tr.parquet"
        if usd_pq.exists():
            usd_df = pd.read_parquet(usd_pq)
            usd_df.index = pd.to_datetime(usd_df.index).tz_localize(None).normalize()
        else:
            usd_df, _ = _fetch_yf_daily(tk, start_date="1996-01-01", end_date="2026-09-01")
            usd_df["Close"] = _sanitize_single_bar_glitches(usd_df["Close"], max_jump=0.30, revert_tol=0.12, window=5)
            usd_df.to_parquet(usd_pq)

        ccy = MARKET_CURRENCY_MAP.get(mkt_key, "USD").upper()
        if ccy == "USD":
            loc_df = usd_df.copy()
        else:
            fx_s = fx_df[ccy].reindex(usd_df.index).ffill()
            valid_fx = fx_s.notna() & (fx_s > 0.0)
            usd_v = usd_df.loc[valid_fx].copy()
            fx_v = fx_s.loc[valid_fx]
            loc_df = usd_v.copy()
            for col in ("Open", "High", "Low", "Close"):
                loc_df[col] = usd_v[col] / fx_v
        panel = _attach_macro_and_lags(loc_df, macro_df)
        panel.to_parquet(pq)
        panels_local[mkt_key] = panel
        audit[mkt_key] = {
            "etf_ticker": tk,
            "local_currency": ccy,
            "start": panel.index.min().strftime("%Y-%m-%d"),
            "end": panel.index.max().strftime("%Y-%m-%d"),
            "bars": int(len(panel)),
        }
    return panels_local, audit


def _run_with_tr_override(
    label: str,
    markets_list: List[str],
    base_currency: str,
    capital: float,
    max_lev: float,
    start_date: str,
    tr_panels: Dict[str, pd.DataFrame],
    use_us_etf_friction: bool = False,
    extra_kw: Optional[Dict[str, Any]] = None,
) -> Tuple[Historical30YrBacktester, Any, Dict[str, Any]]:
    kw: Dict[str, Any] = {
        "start_date": start_date,
        "end_date": "2026-08-31",
        "rebalance_freq_days": 24,
        "target_volatility": 0.12,
        "markets": markets_list,
        "base_currency": base_currency,
        "initial_capital": capital,
        "max_gross_leverage": max_lev,
        **(extra_kw or {}),
    }
    bt = Historical30YrBacktester(**kw)
    if use_us_etf_friction:
        bt.MARKET_FRICTION_CONFIG = dict(bt.MARKET_FRICTION_CONFIG)
        us_etf_fric = {
            "sell_stt_rate": 0.00003,
            "brokerage_fee_rate": 0.00005,
            "base_spread_rate": 0.0004,
            "base_volatility": 0.015,
            "impact_coeff": 0.40,
            "is_krx": 0.0,
        }
        for mk in tr_panels:
            if mk in markets_list:
                bt.MARKET_FRICTION_CONFIG[mk] = dict(us_etf_fric)
    bt.load_data()
    assert bt._panels is not None
    dt_s = pd.Timestamp(start_date)
    dt_e = pd.Timestamp("2026-08-31")
    for mk, tr_df in tr_panels.items():
        if mk in markets_list:
            sl = tr_df.loc[(tr_df.index >= dt_s) & (tr_df.index <= dt_e)].copy()
            bt._panels[mk] = sl
    bt._prepare_matrices()
    res = bt.run_simulation()
    row = _summarize_result(label, bt, res)
    return bt, res, row


def run_exp2() -> Dict[str, Any]:
    print("\n=== EXPERIMENT 2: Unified Total-Return ETF Universe (PR vs TR) ===", flush=True)
    fx_df = pd.read_parquet(REPO_ROOT / "data" / "cache" / "global_20c" / "fx_rates_global_30yr.parquet")
    fx_df.index = pd.to_datetime(fx_df.index).tz_localize(None).normalize()
    macro_df = pd.read_parquet(REPO_ROOT / "data" / "cache" / "historical_30yr" / "macro_series.parquet")
    macro_df.index = pd.to_datetime(macro_df.index).tz_localize(None).normalize()

    tr_panels, tr_audit = _build_or_load_tr_etf_panels(fx_df, macro_df)

    # Measure exact PR vs TR dividend gap (USD terms, common window 2012-03-01 ~ 2026-08-31)
    bt_pr_ref = Historical30YrBacktester(markets="GLOBAL_20C_MULTI_ASSET", base_currency="USD", start_date="2010-01-01", end_date="2026-08-31")
    bt_pr_ref.load_data()
    bt_leg_ref = Historical30YrBacktester(markets="MULTI_ASSET", base_currency="USD", start_date="2010-01-01", end_date="2026-08-31")
    bt_leg_ref.load_data()
    div_gap_audit: List[Dict[str, Any]] = []
    for mk, tk in TR_ETF_MAP.items():
        pr_src = bt_pr_ref._panels.get(mk) if (bt_pr_ref._panels and mk in bt_pr_ref._panels) else (bt_leg_ref._panels.get(mk) if bt_leg_ref._panels else None)
        tr_usd_df = pd.read_parquet(TR_CACHE_DIR / f"{mk.lower()}_{tk.lower()}_usd_tr.parquet")
        tr_usd_df.index = pd.to_datetime(tr_usd_df.index).tz_localize(None).normalize()
        if pr_src is None or pr_src.empty:
            continue
        ccy = MARKET_CURRENCY_MAP.get(mk, "USD").upper()
        pr_c = pr_src["Close"].copy()
        pr_c.index = pd.to_datetime(pr_c.index).tz_localize(None).normalize()
        pr_usd = pr_c if ccy == "USD" else (pr_c * fx_df[ccy].reindex(pr_c.index).ffill())
        common_d = pr_usd.dropna().index.intersection(tr_usd_df["Close"].dropna().index)
        common_d = common_d[common_d >= pd.Timestamp("2012-03-01")]
        if len(common_d) < 252:
            continue
        yrs = (common_d[-1] - common_d[0]).days / 365.25
        pr_cagr = ((pr_usd.loc[common_d].iloc[-1] / pr_usd.loc[common_d].iloc[0]) ** (1.0 / yrs) - 1.0) * 100.0
        tr_cagr = ((tr_usd_df["Close"].loc[common_d].iloc[-1] / tr_usd_df["Close"].loc[common_d].iloc[0]) ** (1.0 / yrs) - 1.0) * 100.0
        div_gap_audit.append({
            "key": mk, "etf": tk, "ccy": ccy,
            "start": common_d[0].strftime("%Y-%m-%d"),
            "pr_usd_cagr_pct": round(float(pr_cagr), 2),
            "tr_usd_cagr_pct": round(float(tr_cagr), 2),
            "gap_tr_minus_pr_pp": round(float(tr_cagr - pr_cagr), 2),
        })
    print("Mean TR-PR gap (pp/yr, 2012-2026):", round(float(np.mean([x["gap_tr_minus_pr_pp"] for x in div_gap_audit])), 2), flush=True)

    leg_mkts = [m for m in get_universe_preset("MULTI_ASSET") if m not in OMIT_NO_TR_ETF]
    g20_mkts = [m for m in get_universe_preset("GLOBAL_20C_MULTI_ASSET") if m not in OMIT_NO_TR_ETF]
    g20_nostep = [m for m in g20_mkts if m not in STEP_ONLY_BONDS]

    rows: List[Dict[str, Any]] = []
    for s_lbl, s_dt in (("2010_2026", "2010-09-15"), ("2005_2026", "2005-04-01"), ("2015_2026", "2015-06-01")):
        for base_lbl, base_ccy, cap, lev in (("USD_1X", "USD", 72_464.0, 1.0), ("KRW_1_45X", "KRW", 100_000_000.0, 1.45)):
            # 1) PR matched baseline (same omitted 3 indices for strict apples-to-apples)
            for u_lbl, u_mkts in (("LEG43_PR", leg_mkts), ("G20C85_PR", g20_mkts)):
                bt_p = Historical30YrBacktester(start_date=s_dt, end_date="2026-08-31", rebalance_freq_days=24, target_volatility=0.12, markets=u_mkts, base_currency=base_ccy, initial_capital=cap, max_gross_leverage=lev)
                res_p = bt_p.run_simulation()
                rows.append(_summarize_result(f"{s_lbl}_{base_lbl}_{u_lbl}", bt_p, res_p))
            # 2) TR matched (original market frictions — isolates dividend gap)
            for u_lbl, u_mkts in (("LEG43_TR_ORIGFRIC", leg_mkts), ("G20C85_TR_ORIGFRIC", g20_mkts), ("G20C76_NOSTEP_TR_ORIGFRIC", g20_nostep)):
                _, _, r = _run_with_tr_override(f"{s_lbl}_{base_lbl}_{u_lbl}", u_mkts, base_ccy, cap, lev, s_dt, tr_panels, use_us_etf_friction=False)
                rows.append(r)
            # 3) TR matched (US-listed EW* ETF frictions — realistic ETF execution)
            for u_lbl, u_mkts in (("LEG43_TR_ETFFRIC", leg_mkts), ("G20C85_TR_ETFFRIC", g20_mkts), ("G20C76_NOSTEP_TR_ETFFRIC", g20_nostep)):
                _, _, r = _run_with_tr_override(f"{s_lbl}_{base_lbl}_{u_lbl}", u_mkts, base_ccy, cap, lev, s_dt, tr_panels, use_us_etf_friction=True)
                rows.append(r)

    payload = {
        "experiment": "EXP2_UNIFIED_TOTAL_RETURN_ETF_UNIVERSE",
        "omitted_no_tr_etf": sorted(OMIT_NO_TR_ETF),
        "tr_etf_audit": tr_audit,
        "dividend_gap_2012_2026_usd": div_gap_audit,
        "results": rows,
    }
    out = BENCH_DIR / "boost_exp2_tr_etf_universe.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


# ==============================================================================
# Experiment 3: Monthly Covariance for 9 Step-Only Bonds + Unfunded FX_CARRY Overlay
# ==============================================================================

def _audit_step_bond_covariance() -> List[Dict[str, Any]]:
    """Compare daily-jump cov vs monthly-aligned gap-normalized cov on 9 step-only FRED bonds."""
    sample_dt = pd.Timestamp("2024-06-03")
    bt_d = Historical30YrBacktester(markets="GLOBAL_20C_MULTI_ASSET", base_currency="USD", max_gross_leverage=1.0, use_monthly_cov_for_step_bonds=False)
    bt_d.load_data()
    cov_d, vol_d, mkts_d = bt_d.compute_covariance_matrix(sample_dt)

    bt_m = Historical30YrBacktester(markets="GLOBAL_20C_MULTI_ASSET", base_currency="USD", max_gross_leverage=1.0, use_monthly_cov_for_step_bonds=True)
    bt_m.load_data()
    cov_m, vol_m, mkts_m = bt_m.compute_covariance_matrix(sample_dt)

    sp_i = mkts_d.index("SP500")
    de_i = mkts_d.index("BOND_DE_10Y")
    fr_i = mkts_d.index("BOND_FR_10Y")
    out: List[Dict[str, Any]] = []
    for k in sorted(STEP_ONLY_BONDS):
        j = mkts_d.index(k)
        def _corr(cm: np.ndarray, a: int, b: int) -> float:
            d = math.sqrt(max(1e-18, cm[a, a] * cm[b, b]))
            return round(float(cm[a, b] / d), 3)
        out.append({
            "bond": k,
            "daily_ann_vol_pct": round(float(vol_d[j] * 100.0), 2),
            "monthly_ann_vol_pct": round(float(vol_m[j] * 100.0), 2),
            "daily_corr_sp500": _corr(cov_d, j, sp_i),
            "monthly_corr_sp500": _corr(cov_m, j, sp_i),
            "daily_corr_de10y": _corr(cov_d, j, de_i),
            "monthly_corr_de10y": _corr(cov_m, j, de_i),
            "daily_corr_fr10y": _corr(cov_d, j, fr_i),
            "monthly_corr_fr10y": _corr(cov_m, j, fr_i),
        })
    print("Covariance audit (as of 2024-06-03 USD):", json.dumps(out), flush=True)
    return out


def run_exp3() -> Dict[str, Any]:
    print("\n=== EXPERIMENT 3: Step-Only Bond Monthly Cov + Unfunded FX_CARRY Overlay ===", flush=True)
    cov_audit = _audit_step_bond_covariance()

    variants: List[Tuple[str, Dict[str, Any]]] = [
        ("G20C_BASE", {}),
        ("G20C_MCOV", {"use_monthly_cov_for_step_bonds": True}),
        ("G20C_MCOV_RELAXDIV", {"use_monthly_cov_for_step_bonds": True, "relax_step_only_div_cap": True}),
        ("G20C_UNFUNDED_FX_0M", {"unfunded_fx_carry_overlay": True, "fx_overlay_margin_frac": 0.0, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30}),
        ("G20C_UNFUNDED_FX_5M", {"unfunded_fx_carry_overlay": True, "fx_overlay_margin_frac": 0.05, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30}),
        ("G20C_MCOV_UNFUNDED_FX", {"use_monthly_cov_for_step_bonds": True, "unfunded_fx_carry_overlay": True, "fx_overlay_margin_frac": 0.0, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30}),
        ("G20C_MCOV_UNFUNDED_FX_VB2", {"use_monthly_cov_for_step_bonds": True, "unfunded_fx_carry_overlay": True, "fx_overlay_margin_frac": 0.0, "fx_overlay_vol_budget": 0.02, "fx_overlay_max_gross": 0.25}),
        ("G20C_MCOV_UNFUNDED_FX_SHORT", {"use_monthly_cov_for_step_bonds": True, "unfunded_fx_carry_overlay": True, "fx_overlay_margin_frac": 0.0, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30, "enable_fx_carry_shorts": True}),
        ("G20C_MCOV_UFX_FUT_REAL_COST", {
            "use_monthly_cov_for_step_bonds": True, "unfunded_fx_carry_overlay": True,
            "fx_overlay_margin_frac": 0.0, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30,
            "execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0,
            "futures_roll_cost_bps_annual": 10.0, "futures_short_borrow_bps": 25.0,
            "enable_cost_aware_solver": True, "enable_cost_aware_rebal_hurdle": True,
            "cost_aware_hurdle_ratio": 1.0, "cost_aware_horizon_years": 0.50,
        }),
    ]
    rows: List[Dict[str, Any]] = []
    g2_map: Dict[str, Any] = {}
    leg_refs: Dict[str, Any] = {}
    la_precomp_ufx: Optional[Any] = None
    la_precomp_comb: Optional[Any] = None
    for tgt_lbl, base_kw in (
        ("USD_1X", {"base_currency": "USD", "initial_capital": 72_464.0, "max_gross_leverage": 1.0}),
        ("KRW_1_45X", {"base_currency": "KRW", "initial_capital": 100_000_000.0, "max_gross_leverage": 1.45}),
    ):
        bt_leg = Historical30YrBacktester(start_date="1996-01-01", end_date="2026-08-31", rebalance_freq_days=24, target_volatility=0.12, markets="MULTI_ASSET", **base_kw)
        res_leg = bt_leg.run_simulation()
        leg_refs[tgt_lbl] = res_leg
        for v_lbl, v_kw in variants:
            kw = {"start_date": "1996-01-01", "end_date": "2026-08-31", "rebalance_freq_days": 24, "target_volatility": 0.12, "markets": "GLOBAL_20C_MULTI_ASSET", **base_kw, **v_kw}
            bt = Historical30YrBacktester(**kw)
            res = bt.run_simulation()
            rows.append(_summarize_result(f"{tgt_lbl}__{v_lbl}", bt, res))
            if tgt_lbl == "KRW_1_45X" and v_lbl == "G20C_MCOV_UNFUNDED_FX":
                la_precomp_ufx = res
            elif tgt_lbl == "KRW_1_45X" and v_lbl == "G20C_MCOV_UFX_FUT_REAL_COST":
                la_precomp_comb = res
            if v_lbl in ("G20C_BASE", "G20C_MCOV", "G20C_UNFUNDED_FX_0M", "G20C_MCOV_UNFUNDED_FX", "G20C_MCOV_UFX_FUT_REAL_COST"):
                g2_map[f"{tgt_lbl}__{v_lbl}"] = _g2_eval(bt, res, res_leg, since_dt="2008-01-01")

    # Rebalance frequency robustness on G20C_MCOV_UNFUNDED_FX (USD_1X & KRW_1_45X)
    freq_rows: List[Dict[str, Any]] = []
    for fq in (18, 21, 24, 27, 30, 36):
        if fq == 24:
            for r_ex in rows:
                if r_ex["label"].endswith("__G20C_MCOV_UNFUNDED_FX"):
                    freq_rows.append({**r_ex, "label": f"FREQ24_{r_ex['label'].split('__')[0]}"})
            continue
        for tgt_lbl, base_kw in (
            ("USD_1X", {"base_currency": "USD", "initial_capital": 72_464.0, "max_gross_leverage": 1.0}),
            ("KRW_1_45X", {"base_currency": "KRW", "initial_capital": 100_000_000.0, "max_gross_leverage": 1.45}),
        ):
            bt_f = Historical30YrBacktester(
                start_date="1996-01-01", end_date="2026-08-31", rebalance_freq_days=fq,
                target_volatility=0.12, markets="GLOBAL_20C_MULTI_ASSET",
                use_monthly_cov_for_step_bonds=True, unfunded_fx_carry_overlay=True,
                fx_overlay_margin_frac=0.0, fx_overlay_vol_budget=0.03, fx_overlay_max_gross=0.30,
                **base_kw,
            )
            res_f = bt_f.run_simulation()
            freq_rows.append(_summarize_result(f"FREQ{fq}_{tgt_lbl}", bt_f, res_f))

    # G1 Lookahead perturbation across 5 mid-month cutoffs on Exp 3 combined + Exp 1+3 combined
    cuts = ["2007-10-01", "2019-03-15", "2020-02-03", "2022-06-15", "2024-06-03"]
    la_ufx = _lookahead_check(
        "EXP3_G20C_KRW_MCOV_UNFUNDED_FX",
        {
            "start_date": "1996-01-01", "end_date": "2026-08-31", "rebalance_freq_days": 24,
            "target_volatility": 0.12, "markets": "GLOBAL_20C_MULTI_ASSET",
            "base_currency": "KRW", "initial_capital": 100_000_000.0, "max_gross_leverage": 1.45,
            "use_monthly_cov_for_step_bonds": True, "unfunded_fx_carry_overlay": True,
            "fx_overlay_margin_frac": 0.0, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30,
        },
        cuts=cuts,
        precomputed_res=la_precomp_ufx,
    )
    la_comb = _lookahead_check(
        "EXP1_3_G20C_KRW_MCOV_UFX_FUT_REAL_COST",
        {
            "start_date": "1996-01-01", "end_date": "2026-08-31", "rebalance_freq_days": 24,
            "target_volatility": 0.12, "markets": "GLOBAL_20C_MULTI_ASSET",
            "base_currency": "KRW", "initial_capital": 100_000_000.0, "max_gross_leverage": 1.45,
            "use_monthly_cov_for_step_bonds": True, "unfunded_fx_carry_overlay": True,
            "fx_overlay_margin_frac": 0.0, "fx_overlay_vol_budget": 0.03, "fx_overlay_max_gross": 0.30,
            "execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0,
            "futures_roll_cost_bps_annual": 10.0, "futures_short_borrow_bps": 25.0,
            "enable_cost_aware_solver": True, "enable_cost_aware_rebal_hurdle": True,
            "cost_aware_hurdle_ratio": 1.0, "cost_aware_horizon_years": 0.50,
        },
        cuts=cuts,
        precomputed_res=la_precomp_comb,
    )
    payload = {
        "experiment": "EXP3_MONTHLY_COV_AND_UNFUNDED_FX_OVERLAY",
        "step_bond_covariance_audit_2024_06_03": cov_audit,
        "results": rows,
        "g2_1_5x_stress": g2_map,
        "freq_robustness": freq_rows,
        "lookahead": {"EXP3_MCOV_UNFUNDED_FX": la_ufx, "EXP1_3_COMBINED": la_comb},
    }
    out = BENCH_DIR / "boost_exp3_mcov_unfunded_fx.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exp", choices=["1", "2", "3", "all"], required=True)
    args = parser.parse_args()
    if args.exp in ("1", "all"):
        run_exp1()
    if args.exp in ("2", "all"):
        run_exp2()
    if args.exp in ("3", "all"):
        run_exp3()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
