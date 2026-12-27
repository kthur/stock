"""Fast, honest controlled ablation for S1 (blind L1 vs interior-only/freq), S2 (futures_repo),
S3 (verified 12-index TR dividend-ratio splice + signal-only 4-cohort), and S4 (KRW dynamic financing leverage).
Saves full results to benchmarks/s1_s4_alpha_ablation.json.
"""

from __future__ import annotations

import json
import sys
import time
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


def _run_one(
    name: str,
    base_ccy: str,
    capital: float,
    max_lev: float,
    use_fx: bool,
    extra_kwargs: Dict[str, Any],
    analytics: Historical30YrAnalytics,
    rebal_freq: int = 24,
) -> Dict[str, Any]:
    t0 = time.time()
    bt_1x = Historical30YrBacktester(
        start_date="1996-01-01",
        end_date="2026-08-31",
        initial_capital=capital,
        target_volatility=0.12,
        rebalance_freq_days=rebal_freq,
        base_currency=base_ccy,
        use_fx_conversion=use_fx,
        markets=["MULTI_ASSET"],
        max_gross_leverage=max_lev,
        **extra_kwargs,
    )
    res_1x = bt_1x.run_simulation()
    rf_arr_1x = _extract_rf_daily(bt_1x, base_ccy, res_1x.daily_returns.index)
    rf_1x_ser = pd.Series(rf_arr_1x, index=res_1x.daily_returns.index)
    summary_1x, _, _ = analytics.analyze_simulation_result(
        result=res_1x,
        start_date="1996-01-01",
        end_date="2026-08-31",
        rebalance_freq_days=rebal_freq,
        target_volatility=0.12,
        synthetic_rows=bt_1x.data_pipeline.get_synthetic_row_count(),
        rf_daily_series=rf_1x_ser,
    )
    po = summary_1x["portfolio_overall"]
    pb = summary_1x["parallel_period_baselines"]

    # Exact bar-level 1.5x cost stress (native re-sim verified separately on winner!)
    aa_ret, aa_fric_bps = _build_aa_static_returns(bt_1x, cost_mult=1.5)
    fb = pd.Series(res_1x.friction_bps_series).sort_index()
    fb.index = pd.to_datetime(fb.index)
    s15 = pd.Series(res_1x.daily_returns).sort_index()
    s15.index = pd.to_datetime(s15.index)
    s15 = s15 - (0.5 * fb.reindex(s15.index, fill_value=0.0).fillna(0.0)) / 10_000.0
    cidx = s15.index.intersection(aa_ret.index)
    rf_arr = _extract_rf_daily(bt_1x, base_ccy, cidx)
    ci_full = _block_bootstrap_sharpe_diff_ci(
        s15.loc[cidx].to_numpy(dtype=np.float64),
        aa_ret.loc[cidx].to_numpy(dtype=np.float64),
        rf_daily=rf_arr,
        n_boot=2000,
        block_len=21,
        seed=42,
    )
    post07 = cidx >= pd.Timestamp("2007-01-01")
    ci_s07 = _block_bootstrap_sharpe_diff_ci(
        s15.loc[cidx[post07]].to_numpy(dtype=np.float64),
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
        "rebal_freq": rebal_freq,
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
        "aa_static_15x_fric_bps": aa_fric_bps,
        "g2_full": ci_full,
        "g2_since_2007": ci_s07,
        "g2_pass_both": bool(ci_full["significant_gt_0"] and ci_s07["significant_gt_0"]),
        "elapsed_sec": round(time.time() - t0, 1),
    }
    print(
        f"{name:24s} | CAGR={row['cagr_1x_pct']:5.2f}% (ex97={row['ex97_1x_pct']:5.2f} s07={row['s07_1x_pct']:5.2f}) "
        f"Sh={row['sharpe_1x_dyn_rf']:4.2f} MDD={row['mdd_1x_pct']:6.2f}% Turn={row['turnover_1x']:4.2f}x "
        f"Fric={row['friction_1x_bps']:6.1f} Fin={row['financing_1x_bps']:6.1f} | "
        f"Full p={ci_full['prob_diff_gt_0']:.4f} [{ci_full['ci_95_low']:+.3f},{ci_full['ci_95_high']:+.3f}] | "
        f"s07 p={ci_s07['prob_diff_gt_0']:.4f} [{ci_s07['ci_95_low']:+.3f},{ci_s07['ci_95_high']:+.3f}] | "
        f"PASS={row['g2_pass_both']} ({row['elapsed_sec']}s)",
        flush=True,
    )
    return row


def main() -> int:
    analytics = Historical30YrAnalytics(risk_free_rate=0.02)
    cases = [
        # --- USD 1.0x baselines & individual levers ---
        ("USD_BASE_F24", "USD", 72_464.0, 1.0, True, {}, 24),
        ("USD_S3_TR_F24", "USD", 72_464.0, 1.0, True, {"use_tr_etf_splice": True}, 24),
        ("USD_S3_TR_SIG4_F24", "USD", 72_464.0, 1.0, True, {"use_tr_etf_splice": True, "staggered_cohorts": 4, "staggered_signal_only": True}, 24),
        ("USD_S1_DAMP85_F24", "USD", 72_464.0, 1.0, True, {"use_tr_etf_splice": True, "damp_rel_drift_bypass": 0.85}, 24),
        ("USD_S1_F32_TR", "USD", 72_464.0, 1.0, True, {"use_tr_etf_splice": True}, 32),
        ("USD_S1_F42_TR", "USD", 72_464.0, 1.0, True, {"use_tr_etf_splice": True}, 42),
        ("USD_S1_F63_TR", "USD", 72_464.0, 1.0, True, {"use_tr_etf_splice": True}, 63),
        ("USD_S1_L1_0.15_TR", "USD", 72_464.0, 1.0, True, {"use_tr_etf_splice": True, "convex_l1_lambda": 0.15}, 24),
        ("USD_S1_TOPK5_SR9_TR", "USD", 72_464.0, 1.0, True, {"use_tr_etf_splice": True, "top_k": 5, "sell_rank": 9}, 24),
        ("USD_S1_TOPK6_SR12_TR", "USD", 72_464.0, 1.0, True, {"use_tr_etf_splice": True, "top_k": 6, "sell_rank": 12}, 24),
        ("USD_S1_TOPK6_SR12_F32", "USD", 72_464.0, 1.0, True, {"use_tr_etf_splice": True, "top_k": 6, "sell_rank": 12}, 32),
        ("USD_S1_F24_EWMA070_TR", "USD", 72_464.0, 1.0, True, {"use_tr_etf_splice": True, "ewma_smooth_alpha": 0.70}, 24),
        ("USD_S1_S2_FUT15_TR", "USD", 72_464.0, 1.0, True, {
            "use_tr_etf_splice": True, "execution_vehicle_mode": "futures_repo",
            "futures_borrow_spread_bps": 15.0, "futures_roll_cost_bps_annual": 10.0,
            "futures_financing_on_gross": True, "futures_exempt_index_stt": True,
        }, 24),
        # --- KRW 1.45x CD91 levers ---
        ("KRW_BASE_145X", "KRW", 100_000_000.0, 1.45, True, {}, 24),
        ("KRW_S3_TR_145X", "KRW", 100_000_000.0, 1.45, True, {"use_tr_etf_splice": True}, 24),
        ("KRW_S4_DYNLEV", "KRW", 100_000_000.0, 1.45, True, {"dynamic_financing_leverage": True}, 24),
        ("KRW_S3_S4_TR_DYNLEV", "KRW", 100_000_000.0, 1.45, True, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}, 24),
        ("KRW_S3_S4_F32", "KRW", 100_000_000.0, 1.45, True, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}, 32),
        ("KRW_S3_S4_TOPK6_SR12", "KRW", 100_000_000.0, 1.45, True, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True, "top_k": 6, "sell_rank": 12}, 24),
    ]

    results = []
    out_path = REPO_ROOT / "benchmarks" / "s1_s4_alpha_ablation.json"
    for name, ccy, cap, lev, fx, kw, freq in cases:
        row = _run_one(name, ccy, cap, lev, fx, kw, analytics, rebal_freq=freq)
        results.append(row)
        out_path.write_text(json.dumps({"results": results}, indent=2), encoding="utf-8")
    print(f"Saved all {len(results)} cases -> {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
