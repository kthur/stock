"""Winner Robustness Audit: Rebalance-Frequency Sweep (18..36d) + FX-Sleeve / Leverage Ablation.

Checks whether USD_DEDUP_NOFX_TR_125X and KRW_TR_DYNLEV are robust across neighboring
rebalance frequencies (not a freq=24 spike), and tests apples-to-apples unlevered 1.0x,
1.45x USD dynamic, and KRW NOFX dynamic combinations.
Outputs: benchmarks/winner_robustness_audit.json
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


def _run_one(
    analytics: Historical30YrAnalytics,
    name: str,
    ccy: str,
    cap: float,
    lev: float,
    freq: int,
    mkts: List[str],
    kw: Dict[str, Any],
    aa_ref: tuple[pd.Series, pd.Series] | None = None,
) -> Dict[str, Any]:
    t0 = time.time()
    bt = Historical30YrBacktester(
        start_date="1996-01-01",
        end_date="2026-08-31",
        initial_capital=cap,
        target_volatility=0.12,
        rebalance_freq_days=freq,
        base_currency=ccy,
        use_fx_conversion=True,
        markets=mkts,
        max_gross_leverage=lev,
        **kw,
    )
    res = bt.run_simulation()
    rf_arr = _extract_rf_daily(bt, ccy, res.daily_returns.index)
    rf_ser = pd.Series(rf_arr, index=res.daily_returns.index)
    summ_dyn, _, _ = analytics.analyze_simulation_result(
        result=res,
        start_date="1996-01-01",
        end_date="2026-08-31",
        rebalance_freq_days=freq,
        target_volatility=0.12,
        synthetic_rows=bt.data_pipeline.get_synthetic_row_count(),
        rf_daily_series=rf_ser,
    )
    summ_fix, _, _ = analytics.analyze_simulation_result(
        result=res,
        start_date="1996-01-01",
        end_date="2026-08-31",
        rebalance_freq_days=freq,
        target_volatility=0.12,
        synthetic_rows=bt.data_pipeline.get_synthetic_row_count(),
    )
    po = summ_dyn["portfolio_overall"]
    pb = summ_dyn["parallel_period_baselines"]
    row: Dict[str, Any] = {
        "name": name,
        "ccy": ccy,
        "lev": lev,
        "freq": freq,
        "n_mkts": len(mkts),
        "cagr": po["cagr_pct"],
        "ex97": pb["ex_1997"].get("cagr_pct"),
        "s07": pb["since_2007"].get("cagr_pct"),
        "s18": pb["since_2018"].get("cagr_pct") if "since_2018" in pb else None,
        "vol": po["annualized_volatility_pct"],
        "sh_dyn_rf": po["sharpe_ratio"],
        "sh_rf02": summ_fix["portfolio_overall"]["sharpe_ratio"],
        "mdd": po["max_drawdown_pct"],
        "fric_1x": po["total_friction_bps"],
        "fin_1x": po["total_financing_bps"],
        "sec": round(time.time() - t0, 1),
    }
    if aa_ref is not None:
        aa_ret, aa_rf = aa_ref
        bt15 = Historical30YrBacktester(
            start_date="1996-01-01",
            end_date="2026-08-31",
            initial_capital=cap,
            target_volatility=0.12,
            rebalance_freq_days=freq,
            base_currency=ccy,
            use_fx_conversion=True,
            markets=mkts,
            max_gross_leverage=lev,
            total_friction_multiplier=1.5,
            **kw,
        )
        res15 = bt15.run_simulation()
        s15 = pd.Series(res15.daily_returns).sort_index()
        s15.index = pd.to_datetime(s15.index)
        ci_idx = s15.index.intersection(aa_ret.index)
        p07 = ci_idx[ci_idx >= pd.Timestamp("2007-01-01")]
        row["g2_full_dyn"] = _block_bootstrap_sharpe_diff_ci(
            s15.loc[ci_idx].to_numpy(dtype=np.float64),
            aa_ret.loc[ci_idx].to_numpy(dtype=np.float64),
            rf_daily=aa_rf.loc[ci_idx].to_numpy(dtype=np.float64),
        )
        row["g2_s07_dyn"] = _block_bootstrap_sharpe_diff_ci(
            s15.loc[p07].to_numpy(dtype=np.float64),
            aa_ret.loc[p07].to_numpy(dtype=np.float64),
            rf_daily=aa_rf.loc[p07].to_numpy(dtype=np.float64),
        )
        row["fric_15x"] = round(float(res15.total_friction_bps), 1)
    print(json.dumps(row), flush=True)
    return row


def main() -> int:
    analytics = Historical30YrAnalytics(risk_free_rate=0.02)
    legacy46 = get_universe_preset("MULTI_ASSET")
    dedup44 = [m for m in legacy46 if m not in ("INDIA_BSE", "CHINA_SZSE")]
    dedup_nofx = [m for m in dedup44 if not m.startswith("FX_")]
    legacy_nofx = [m for m in legacy46 if not m.startswith("FX_")]

    refs: Dict[str, tuple[pd.Series, pd.Series]] = {}
    for ccy, cap in (("USD", 72_464.0), ("KRW", 100_000_000.0)):
        bt_r = Historical30YrBacktester(
            start_date="1996-01-01",
            end_date="2026-08-31",
            initial_capital=cap,
            target_volatility=0.12,
            rebalance_freq_days=24,
            base_currency=ccy,
            use_fx_conversion=True,
            markets=legacy46,
            max_gross_leverage=1.0,
            use_tr_etf_splice=True,
        )
        bt_r.load_data()
        bt_r._prepare_matrices()
        aa_s, _ = _build_aa_static_returns(bt_r, cost_mult=1.5)
        rf_s = pd.Series(_extract_rf_daily(bt_r, ccy, aa_s.index), index=aa_s.index)
        refs[ccy] = (aa_s, rf_s)

    # 1. Extra ablation candidates at freq=24 (with native 1.5x G2)
    ablations: List[Dict[str, Any]] = [
        _run_one(analytics, "USD_DEDUP_NOFX_TR_1X", "USD", 72_464.0, 1.0, 24, dedup_nofx, {"use_tr_etf_splice": True}, refs["USD"]),
        _run_one(analytics, "USD_DEDUP_NOFX_TR_145X_DYN", "USD", 72_464.0, 1.45, 24, dedup_nofx, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}, refs["USD"]),
        _run_one(analytics, "KRW_NOFX_TR_DYNLEV", "KRW", 100_000_000.0, 1.45, 24, legacy_nofx, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}, refs["KRW"]),
        _run_one(analytics, "KRW_DEDUP_NOFX_TR_DYNLEV", "KRW", 100_000_000.0, 1.45, 24, dedup_nofx, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}, refs["KRW"]),
    ]

    # 2. Frequency robustness sweep (18, 21, 24, 27, 30, 36) for top USD & KRW winners
    freqs = [18, 21, 24, 27, 30, 36]
    usd_sweep = [
        _run_one(analytics, f"USD_WIN_F{fq}", "USD", 72_464.0, 1.25, fq, dedup_nofx, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True})
        for fq in freqs
    ]
    krw_sweep = [
        _run_one(analytics, f"KRW_WIN_F{fq}", "KRW", 100_000_000.0, 1.45, fq, legacy46, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True})
        for fq in freqs
    ]

    def _stats(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        cagrs = [r["cagr"] for r in rows]
        shs = [r["sh_dyn_rf"] for r in rows]
        mdds = [r["mdd"] for r in rows]
        f24 = next(r for r in rows if r["freq"] == 24)
        nb = [r["cagr"] for r in rows if r["freq"] in (21, 27)]
        return {
            "cagr_min": min(cagrs),
            "cagr_max": max(cagrs),
            "cagr_range_pp": round(max(cagrs) - min(cagrs), 2),
            "cagr_mean": round(sum(cagrs) / len(cagrs), 2),
            "sharpe_dyn_min": min(shs),
            "sharpe_dyn_max": max(shs),
            "mdd_worst": min(mdds),
            "mdd_mildest": max(mdds),
            "freq24_vs_21_27_avg_pp": round(f24["cagr"] - (sum(nb) / len(nb)), 2),
        }

    out = {
        "generated_by": "scripts/run_winner_robustness_and_ablation.py",
        "ablations_f24": ablations,
        "usd_dedup_nofx_tr_125x_freq_sweep": usd_sweep,
        "usd_sweep_summary": _stats(usd_sweep),
        "krw_tr_dynlev_145x_freq_sweep": krw_sweep,
        "krw_sweep_summary": _stats(krw_sweep),
    }
    out_path = REPO_ROOT / "benchmarks" / "winner_robustness_audit.json"
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"Saved: {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
