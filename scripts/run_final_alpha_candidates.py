"""Final Alpha Candidate Validation (Unit-Verified FRED KRW CD91 Percent Units + Native 1.5x Stress).

Tests the winning S3 (TR dividend-ratio splice) + DEDUP (44 unique markets) + cost_efficiency_k
+ S4 (base-currency dynamic financing-cost-aware leverage) combinations across USD and KRW,
reporting BOTH dynamic rf_daily AND static rf=0.02 Sharpe & G2 bootstrap side-by-side.
Also validates S7 (USD FX carry sleeves inclusion vs exclusion).
Outputs: benchmarks/final_alpha_candidates.json
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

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
from src.data_layer.multi_asset_registry import get_universe_preset


def _extract_rf_daily(bt: Historical30YrBacktester, base_ccy: str, index: pd.Index) -> np.ndarray:
    ext = getattr(bt, "_ext_macro_arrays", None) or {}
    dates_bt = pd.to_datetime(bt._aligned_dates) if bt._aligned_dates is not None else index
    arr = ext.get("krw_cd91") if (base_ccy == "KRW" and ext.get("krw_cd91") is not None) else ext.get("us3m")
    if arr is not None and len(arr) == len(dates_bt):
        s = pd.Series(np.asarray(arr, dtype=np.float64), index=dates_bt)
        vals = s.to_numpy(dtype=np.float64)
        fin = np.isfinite(vals)
        if np.any(fin) and float(np.nanmedian(vals[fin])) > 0.50:
            s = s / 100.0
        return (s.clip(lower=0.0, upper=0.30) / 252.0).reindex(index).ffill().fillna(0.02 / 252.0).to_numpy(dtype=np.float64)
    return np.full(len(index), 0.02 / 252.0, dtype=np.float64)


def main() -> int:
    analytics = Historical30YrAnalytics(risk_free_rate=0.02)
    legacy46 = get_universe_preset("MULTI_ASSET")
    dedup44 = [m for m in legacy46 if m not in ("INDIA_BSE", "CHINA_SZSE")]
    dedup_nofx = [m for m in dedup44 if not m.startswith("FX_")]

    # Common AA_STATIC benchmarks (TR & Price-return) for exact apples-to-apples comparison
    refs: Dict[str, tuple[pd.Series, pd.Series]] = {}
    for ccy, cap, use_tr in (("USD", 72_464.0, False), ("USD", 72_464.0, True), ("KRW", 100_000_000.0, False), ("KRW", 100_000_000.0, True)):
        bt_r = Historical30YrBacktester(
            start_date="1996-01-01", end_date="2026-08-31", initial_capital=cap,
            target_volatility=0.12, rebalance_freq_days=24, base_currency=ccy,
            use_fx_conversion=True, markets=legacy46, max_gross_leverage=1.0, use_tr_etf_splice=use_tr,
        )
        bt_r.load_data()
        bt_r._prepare_matrices()
        aa_s, _ = _build_aa_static_returns(bt_r, cost_mult=1.5)
        rf_s = pd.Series(_extract_rf_daily(bt_r, ccy, aa_s.index), index=aa_s.index)
        refs[f"{ccy}_{'TR' if use_tr else 'PX'}"] = (aa_s, rf_s)

    cases: List[tuple[str, str, float, float, bool, List[str], Dict[str, Any]]] = [
        ("USD_BASE_1X", "USD", 72_464.0, 1.0, True, legacy46, {"use_tr_etf_splice": False}),
        ("USD_S3_TR_1X", "USD", 72_464.0, 1.0, True, legacy46, {"use_tr_etf_splice": True}),
        ("USD_DEDUP_TR_1X", "USD", 72_464.0, 1.0, True, dedup44, {"use_tr_etf_splice": True}),
        ("USD_DEDUP_TR_CEFF3_1X", "USD", 72_464.0, 1.0, True, dedup44, {"use_tr_etf_splice": True, "cost_efficiency_k": 3.0}),
        ("USD_DEDUP_TR_125X_DYN", "USD", 72_464.0, 1.25, True, dedup44, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}),
        ("USD_DEDUP_TR_CEFF3_125X", "USD", 72_464.0, 1.25, True, dedup44, {"use_tr_etf_splice": True, "cost_efficiency_k": 3.0, "dynamic_financing_leverage": True}),
        ("USD_DEDUP_NOFX_TR_125X", "USD", 72_464.0, 1.25, True, dedup_nofx, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}),
        ("NOFX_BASE_1X", "KRW", 100_000_000.0, 1.0, False, legacy46, {"use_tr_etf_splice": False}),
        ("NOFX_DEDUP_TR_1X", "KRW", 100_000_000.0, 1.0, False, dedup44, {"use_tr_etf_splice": True}),
        ("KRW_BASE_145X", "KRW", 100_000_000.0, 1.45, True, legacy46, {"use_tr_etf_splice": False}),
        ("KRW_TR_145X", "KRW", 100_000_000.0, 1.45, True, legacy46, {"use_tr_etf_splice": True}),
        ("KRW_TR_DYNLEV", "KRW", 100_000_000.0, 1.45, True, legacy46, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}),
        ("KRW_DEDUP_TR_DYNLEV", "KRW", 100_000_000.0, 1.45, True, dedup44, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}),
        ("KRW_DEDUP_TR_CEFF3_DYN", "KRW", 100_000_000.0, 1.45, True, dedup44, {"use_tr_etf_splice": True, "cost_efficiency_k": 3.0, "dynamic_financing_leverage": True}),
    ]

    results = []
    out_path = REPO_ROOT / "benchmarks" / "final_alpha_candidates.json"
    for name, ccy, cap, lev, use_fx, mkts, kw in cases:
        t0 = time.time()
        use_tr = bool(kw.get("use_tr_etf_splice", False))
        bt_1x = Historical30YrBacktester(
            start_date="1996-01-01", end_date="2026-08-31", initial_capital=cap,
            target_volatility=0.12, rebalance_freq_days=24, base_currency=ccy,
            use_fx_conversion=use_fx, markets=mkts, max_gross_leverage=lev, **kw,
        )
        res_1x = bt_1x.run_simulation()
        aa_ret, rf_ser = refs[f"{ccy}_{'TR' if use_tr else 'PX'}"]
        summ_dyn, _, _ = analytics.analyze_simulation_result(
            result=res_1x, start_date="1996-01-01", end_date="2026-08-31",
            rebalance_freq_days=24, target_volatility=0.12,
            synthetic_rows=bt_1x.data_pipeline.get_synthetic_row_count(),
            rf_daily_series=rf_ser.reindex(res_1x.daily_returns.index).ffill().fillna(0.02 / 252.0),
        )
        summ_fix, _, _ = analytics.analyze_simulation_result(
            result=res_1x, start_date="1996-01-01", end_date="2026-08-31",
            rebalance_freq_days=24, target_volatility=0.12,
            synthetic_rows=bt_1x.data_pipeline.get_synthetic_row_count(),
        )
        po = summ_dyn["portfolio_overall"]
        pb = summ_dyn["parallel_period_baselines"]

        # Native 1.5x cost stress re-simulation
        bt_15 = Historical30YrBacktester(
            start_date="1996-01-01", end_date="2026-08-31", initial_capital=cap,
            target_volatility=0.12, rebalance_freq_days=24, base_currency=ccy,
            use_fx_conversion=use_fx, markets=mkts, max_gross_leverage=lev,
            total_friction_multiplier=1.5, **kw,
        )
        res_15 = bt_15.run_simulation()
        s15 = pd.Series(res_15.daily_returns).sort_index()
        s15.index = pd.to_datetime(s15.index)
        cidx = s15.index.intersection(aa_ret.index)
        rf_arr = rf_ser.reindex(cidx).ffill().fillna(0.02 / 252.0).to_numpy(dtype=np.float64)
        ci_full_dyn = _block_bootstrap_sharpe_diff_ci(s15.loc[cidx].to_numpy(dtype=np.float64), aa_ret.loc[cidx].to_numpy(dtype=np.float64), rf_daily=rf_arr)
        ci_full_fix = _block_bootstrap_sharpe_diff_ci(s15.loc[cidx].to_numpy(dtype=np.float64), aa_ret.loc[cidx].to_numpy(dtype=np.float64), rf_daily=0.02 / 252.0)
        p07 = cidx >= pd.Timestamp("2007-01-01")
        ci_s07_dyn = _block_bootstrap_sharpe_diff_ci(s15.loc[cidx[p07]].to_numpy(dtype=np.float64), aa_ret.loc[cidx[p07]].to_numpy(dtype=np.float64), rf_daily=rf_arr[p07])

        row = {
            "name": name, "ccy": ccy, "lev": lev, "use_fx": use_fx, "n_mkts": len(mkts), "use_tr": use_tr,
            "cagr": po["cagr_pct"], "ex97": pb["ex_1997"].get("cagr_pct"), "s00": pb["since_2000"].get("cagr_pct"),
            "s07": pb["since_2007"].get("cagr_pct"), "s18": pb["since_2018"].get("cagr_pct"),
            "vol": po["annualized_volatility_pct"], "sh_dyn_rf": po["sharpe_ratio"],
            "sh_rf02": summ_fix["portfolio_overall"]["sharpe_ratio"],
            "mdd": po["max_drawdown_pct"], "turn": po["annualized_turnover"],
            "fric_1x": po["total_friction_bps"], "fin_1x": po["total_financing_bps"],
            "fric_15x": round(float(res_15.total_friction_bps), 2),
            "g2_full_dyn": ci_full_dyn, "g2_full_rf02": ci_full_fix, "g2_s07_dyn": ci_s07_dyn,
            "sec": round(time.time() - t0, 1),
        }
        results.append(row)
        out_path.write_text(json.dumps({"results": results}, indent=2), encoding="utf-8")
        print(
            f"{name:24s} | CAGR={row['cagr']:5.2f}% (ex97={row['ex97']:5.2f} s07={row['s07']:5.2f} s18={row['s18']:5.2f}) "
            f"Sh(rf)={row['sh_dyn_rf']:4.2f} Sh(2%)={row['sh_rf02']:4.2f} MDD={row['mdd']:6.2f}% "
            f"Fric={row['fric_1x']:6.1f} Fin={row['fin_1x']:6.1f} | "
            f"pFull={ci_full_dyn['prob_diff_gt_0']:.4f} pFull2%={ci_full_fix['prob_diff_gt_0']:.4f} ps07={ci_s07_dyn['prob_diff_gt_0']:.4f} ({row['sec']}s)",
            flush=True,
        )
    print(f"Saved: {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
