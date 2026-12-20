"""Turnover-reduction sweep on the honest 30-year backtester (2026-12-18).

Varies rebalance frequency, Leland buffer width and turnover threshold,
records net CAGR / Sharpe / MDD / friction / turnover for each combo.
Baseline = current defaults (freq 24, leland 20bps, threshold 3%).

Usage (from repo root):
    python scripts/turnover_sweep_honest.py
Output:
    benchmarks/30year_honest/turnover_sweep.csv
"""
import csv
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.backtest.historical_30yr_backtester import Historical30YrBacktester

FREQS = [24, 40, 60]
LELANDS = [20.0, 40.0, 80.0]
THRESHOLDS = [0.03, 0.06]

rows = []
for freq, leland, thr in itertools.product(FREQS, LELANDS, THRESHOLDS):
    bt = Historical30YrBacktester(
        rebalance_freq_days=freq,
        leland_cost_bps=leland,
        turnover_threshold_pct=thr,
    )
    m = bt.run_simulation().metrics
    row = {
        "rebalance_freq_days": freq,
        "leland_cost_bps": leland,
        "turnover_threshold_pct": thr,
        "cagr_pct": m["cagr_pct"],
        "sharpe_ratio": m["sharpe_ratio"],
        "max_drawdown_pct": m["max_drawdown_pct"],
        "annualized_volatility_pct": m["annualized_volatility_pct"],
        "annualized_turnover": m["annualized_turnover"],
        "total_friction_bps": m["total_friction_bps"],
        "final_equity": m["final_equity"],
    }
    rows.append(row)
    print(row, flush=True)

out = Path("benchmarks/30year_honest/turnover_sweep.csv")
out.parent.mkdir(parents=True, exist_ok=True)
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
print(f"\nSaved {len(rows)} rows -> {out}")
best = max(rows, key=lambda r: r["cagr_pct"])
print("Best CAGR combo:", best)
