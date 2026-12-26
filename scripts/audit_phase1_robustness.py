"""
scripts/audit_phase1_robustness.py — Phase 1 Rebalance-Frequency Robustness & FX/TR Audit.

Evaluates MULTI_ASSET (46 sleeves) across neighboring rebalance frequencies (18, 21, 24, 27, 30, 36)
on unlevered USD 1.0x ($72,464 equiv) and KRW 1.45x (100M KRW) using strictly causal weekday bars,
emitting `benchmarks/phase1_robustness_audit.json` so parameter fragility (`freq=24` spike) is
transparently quantified.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.analysis.historical_30yr_analytics import Historical30YrAnalytics
from src.backtest.historical_30yr_backtester import Historical30YrBacktester


def main() -> int:
    freqs = [18, 21, 24, 27, 30, 36]
    analytics = Historical30YrAnalytics(risk_free_rate=0.02)
    rows_usd: List[Dict[str, Any]] = []
    rows_krw: List[Dict[str, Any]] = []

    for mode, base_ccy, capital, max_lev, bucket in (
        ("USD_1X", "USD", 72_464.0, 1.0, rows_usd),
        ("KRW_1_45X", "KRW", 100_000_000.0, 1.45, rows_krw),
    ):
        for fq in freqs:
            bt = Historical30YrBacktester(
                start_date="1996-01-01",
                end_date="2026-08-31",
                initial_capital=capital,
                target_volatility=0.12,
                rebalance_freq_days=fq,
                base_currency=base_ccy,
                use_fx_conversion=True,
                markets=["MULTI_ASSET"],
                max_gross_leverage=max_lev,
            )
            res = bt.run_simulation()
            summary, _, _ = analytics.analyze_simulation_result(
                result=res,
                start_date="1996-01-01",
                end_date="2026-08-31",
                rebalance_freq_days=fq,
                target_volatility=0.12,
                synthetic_rows=bt.data_pipeline.get_synthetic_row_count(),
            )
            po = summary["portfolio_overall"]
            pb = summary["parallel_period_baselines"]
            entry = {
                "mode": mode,
                "rebalance_freq_days": fq,
                "cagr_pct": po["cagr_pct"],
                "ex_1997_cagr_pct": pb["ex_1997"].get("cagr_pct"),
                "since_2007_cagr_pct": pb["since_2007"].get("cagr_pct"),
                "ann_vol_pct": po["annualized_volatility_pct"],
                "sharpe": po["sharpe_ratio"],
                "mdd_pct": po["max_drawdown_pct"],
                "friction_bps": po["total_friction_bps"],
                "financing_bps": po["total_financing_bps"],
                "rebalance_events": summary["rebalance_summary"]["total_rebalance_events"],
            }
            bucket.append(entry)
            print(json.dumps(entry))

    def _spread_stats(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        cagrs = [r["cagr_pct"] for r in rows]
        shs = [r["sharpe"] for r in rows]
        f24 = next((r for r in rows if r["rebalance_freq_days"] == 24), None)
        neighbors = [r["cagr_pct"] for r in rows if r["rebalance_freq_days"] in (21, 27)]
        nb_avg = sum(neighbors) / len(neighbors) if neighbors else 0.0
        return {
            "cagr_min": min(cagrs),
            "cagr_max": max(cagrs),
            "cagr_range_pp": round(max(cagrs) - min(cagrs), 2),
            "sharpe_min": min(shs),
            "sharpe_max": max(shs),
            "freq24_vs_21_27_avg_pp": round(f24["cagr_pct"] - nb_avg, 2) if f24 else None,
        }

    out = {
        "generated_by": "scripts/audit_phase1_robustness.py",
        "usd_1x": rows_usd,
        "usd_1x_summary": _spread_stats(rows_usd),
        "krw_1_45x": rows_krw,
        "krw_1_45x_summary": _spread_stats(rows_krw),
    }
    out_path = REPO_ROOT / "benchmarks" / "phase1_robustness_audit.json"
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"Saved: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
