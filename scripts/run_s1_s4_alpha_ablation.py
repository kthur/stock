"""Controlled S1-S4 Alpha Strategy Ablation & G2 1.5x Native Cost Bootstrap Evaluator.

Tests each strategy proposal honestly on the exact 30-year aligned weekday panel (1996-2026)
with real FRED KRW CD91 cached locally, native 1.5x cost stress re-simulation, dynamic rf_daily,
and fixed AA_STATIC sleeve keys (EUROPE_STOXX, JAPAN_TSE, CHINA_SSE, INDIA_NSE, etc.).
Outputs: benchmarks/s1_s4_alpha_ablation.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.evaluate_phase3_promotion_gates import (
    _block_bootstrap_sharpe_diff_ci,
    _build_aa_static_returns,
)
from src.analysis.historical_30yr_analytics import Historical30YrAnalytics
from src.backtest.historical_30yr_backtester import Historical30YrBacktester


def _extract_rf_daily(bt: Historical30YrBacktester, base_ccy: str, index: pd.Index) -> np.ndarray:
    ext = getattr(bt, "_ext_macro_arrays", None) or {}
    dates_bt = pd.to_datetime(bt._aligned_dates) if bt._aligned_dates is not None else index
    arr = ext.get("krw_cd91") if (base_ccy == "KRW" and ext.get("krw_cd91") is not None) else ext.get("us3m")
    if arr is not None and len(arr) == len(dates_bt):
        s = pd.Series(np.asarray(arr, dtype=np.float64), index=dates_bt)
        vals = s.to_numpy(dtype=np.float64)
        fin = np.isfinite(vals)
        if np.any(fin) and float(np.nanmedian(vals[fin])) > 1.0:
            s = s / 100.0
        return (s.clip(lower=0.0, upper=0.30) / 252.0).reindex(index).ffill().fillna(0.02 / 252.0).to_numpy(dtype=np.float64)
    return np.full(len(index), 0.02 / 252.0, dtype=np.float64)


def _run_case(
    name: str,
    base_ccy: str,
    capital: float,
    max_lev: float,
    use_fx: bool,
    extra_kwargs: Dict[str, Any],
    analytics: Historical30YrAnalytics,
) -> Dict[str, Any]:
    # 1.0x native run
    bt_1x = Historical30YrBacktester(
        start_date="1996-01-01",
        end_date="2026-08-31",
        initial_capital=capital,
        target_volatility=0.12,
        rebalance_freq_days=24,
        base_currency=base_ccy,
        use_fx_conversion=use_fx,
        markets=["MULTI_ASSET"],
        max_gross_leverage=max_lev,
        **extra_kwargs,
    )
    res_1x = bt_1x.run_simulation()
    rf_1x_ser = pd.Series(_extract_rf_daily(bt_1x, base_ccy, res_1x.daily_returns.index), index=res_1x.daily_returns.index)
    summary_1x, _, _ = analytics.analyze_simulation_result(
        result=res_1x,
        start_date="1996-01-01",
        end_date="2026-08-31",
        rebalance_freq_days=24,
        target_volatility=0.12,
        synthetic_rows=bt_1x.data_pipeline.get_synthetic_row_count(),
        rf_daily_series=rf_1x_ser,
    )
    po = summary_1x["portfolio_overall"]
    pb = summary_1x["parallel_period_baselines"]

    # Native 1.5x cost stress run vs matching AA_STATIC (same TR flag for apples-to-apples!)
    bt_15 = Historical30YrBacktester(
        start_date="1996-01-01",
        end_date="2026-08-31",
        initial_capital=capital,
        target_volatility=0.12,
        rebalance_freq_days=24,
        base_currency=base_ccy,
        use_fx_conversion=use_fx,
        markets=["MULTI_ASSET"],
        max_gross_leverage=max_lev,
        total_friction_multiplier=1.5,
        **extra_kwargs,
    )
    res_15 = bt_15.run_simulation()
    aa_ret, aa_fric_bps = _build_aa_static_returns(bt_15, cost_mult=1.5)
    strat_15 = pd.Series(res_15.daily_returns).sort_index()
    strat_15.index = pd.to_datetime(strat_15.index)
    cidx = strat_15.index.intersection(aa_ret.index)
    rf_arr = _extract_rf_daily(bt_15, base_ccy, cidx)
    ci_full = _block_bootstrap_sharpe_diff_ci(
        strat_15.loc[cidx].to_numpy(dtype=np.float64),
        aa_ret.loc[cidx].to_numpy(dtype=np.float64),
        rf_daily=rf_arr,
        n_boot=2000,
        block_len=21,
        seed=42,
    )
    post07 = cidx >= pd.Timestamp("2007-01-01")
    ci_s07 = _block_bootstrap_sharpe_diff_ci(
        strat_15.loc[cidx[post07]].to_numpy(dtype=np.float64),
        aa_ret.loc[cidx[post07]].to_numpy(dtype=np.float64),
        rf_daily=rf_arr[post07],
        n_boot=2000,
        block_len=21,
        seed=42,
    )
    row = {
        "name": name,
        "base_ccy": base_ccy,
        "max_lev": max_lev,
        "cagr_1x_pct": po["cagr_pct"],
        "ex97_1x_pct": pb["ex_1997"].get("cagr_pct"),
        "s00_1x_pct": pb["since_2000"].get("cagr_pct"),
        "s07_1x_pct": pb["since_2007"].get("cagr_pct"),
        "s18_1x_pct": pb["since_2018"].get("cagr_pct"),
        "vol_1x_pct": po["annualized_volatility_pct"],
        "sharpe_1x_dyn_rf": po["sharpe_ratio"],
        "mdd_1x_pct": po["max_drawdown_pct"],
        "turnover_1x": po["annualized_turnover"],
        "friction_1x_bps": po["total_friction_bps"],
        "financing_1x_bps": po["total_financing_bps"],
        "friction_15x_bps": round(float(res_15.total_friction_bps), 2),
        "aa_static_15x_fric_bps": aa_fric_bps,
        "g2_full": ci_full,
        "g2_since_2007": ci_s07,
        "g2_pass_both": bool(ci_full["significant_gt_0"] and ci_s07["significant_gt_0"]),
    }
    print(
        f"{name:22s} | CAGR={row['cagr_1x_pct']:5.2f}% Sh(rf)={row['sharpe_1x_dyn_rf']:4.2f} "
        f"MDD={row['mdd_1x_pct']:6.2f}% Turn={row['turnover_1x']:4.2f}x Fric1x={row['friction_1x_bps']:6.1f} Fin={row['financing_1x_bps']:6.1f} | "
        f"G2 Full p={ci_full['prob_diff_gt_0']:.4f} [{ci_full['ci_95_low']:+.3f},{ci_full['ci_95_high']:+.3f}] | "
        f"s07 p={ci_s07['prob_diff_gt_0']:.4f} [{ci_s07['ci_95_low']:+.3f},{ci_s07['ci_95_high']:+.3f}] | PASS={row['g2_pass_both']}",
        flush=True,
    )
    return row


def main() -> int:
    analytics = Historical30YrAnalytics(risk_free_rate=0.02)
    usd_cases = [
        ("USD_BASE", {}),
        ("USD_S1_L1_0.5", {"convex_l1_lambda": 0.5, "min_trade_delta": 0.005}),
        ("USD_S1_L1_1.0", {"convex_l1_lambda": 1.0, "min_trade_delta": 0.005}),
        ("USD_S1_L1_2.0", {"convex_l1_lambda": 2.0, "min_trade_delta": 0.010}),
        ("USD_S1_L1_3.0", {"convex_l1_lambda": 3.0, "min_trade_delta": 0.010}),
        ("USD_S1_L1_5.0", {"convex_l1_lambda": 5.0, "min_trade_delta": 0.015}),
        ("USD_S3_TR", {"use_tr_etf_splice": True}),
        ("USD_S3_TR_SIG4", {"use_tr_etf_splice": True, "staggered_cohorts": 4, "staggered_signal_only": True}),
        ("USD_S1_S3_L1_1.5", {"use_tr_etf_splice": True, "convex_l1_lambda": 1.5, "min_trade_delta": 0.010}),
        ("USD_S1_S3_L1_3.0", {"use_tr_etf_splice": True, "convex_l1_lambda": 3.0, "min_trade_delta": 0.010}),
        ("USD_S1_S3_L1_3_SIG4", {"use_tr_etf_splice": True, "convex_l1_lambda": 3.0, "min_trade_delta": 0.010, "staggered_cohorts": 4, "staggered_signal_only": True}),
        ("USD_S1_S2_S3", {
            "use_tr_etf_splice": True, "convex_l1_lambda": 3.0, "min_trade_delta": 0.010,
            "execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0,
            "futures_roll_cost_bps_annual": 10.0, "futures_financing_on_gross": True,
            "futures_exempt_index_stt": True,
        }),
    ]
    krw_cases = [
        ("KRW_BASE_145X", {}),
        ("KRW_S4_DYNLEV", {"dynamic_financing_leverage": True}),
        ("KRW_S1_S4", {"convex_l1_lambda": 2.0, "min_trade_delta": 0.010, "dynamic_financing_leverage": True}),
        ("KRW_S1_S3_S4", {"use_tr_etf_splice": True, "convex_l1_lambda": 2.0, "min_trade_delta": 0.010, "dynamic_financing_leverage": True}),
        ("KRW_S1_S3_S4_L3", {"use_tr_etf_splice": True, "convex_l1_lambda": 3.0, "min_trade_delta": 0.010, "dynamic_financing_leverage": True}),
        ("KRW_S1_S2_S3_S4", {
            "use_tr_etf_splice": True, "convex_l1_lambda": 3.0, "min_trade_delta": 0.010,
            "dynamic_financing_leverage": True,
            "execution_vehicle_mode": "futures_repo", "futures_borrow_spread_bps": 15.0,
            "futures_roll_cost_bps_annual": 10.0, "futures_financing_on_gross": True,
            "futures_exempt_index_stt": True,
        }),
    ]

    results = []
    for name, kw in usd_cases:
        results.append(_run_case(name, "USD", 72_464.0, 1.0, True, kw, analytics))
    for name, kw in krw_cases:
        results.append(_run_case(name, "KRW", 100_000_000.0, 1.45, True, kw, analytics))

    out_path = REPO_ROOT / "benchmarks" / "s1_s4_alpha_ablation.json"
    out_path.write_text(json.dumps({"results": results}, indent=2), encoding="utf-8")
    print(f"Saved: {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
