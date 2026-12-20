"""Is the 24-day rebalance peak real or phase luck?

Sweep rebalance frequency on two sub-periods separately.
If 24d wins in both halves, it is a robust sweet spot; if the peak
moves, the full-period optimum is likely overfit to calendar phase.
"""
import csv
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.backtest.historical_30yr_backtester import Historical30YrBacktester

PERIODS = [("1996-01-01", "2010-12-31"), ("2011-01-01", "2026-08-31"),
           ("1996-01-01", "2026-08-31")]
FREQS = [12, 18, 21, 24, 27, 30, 36]

rows = []
for (start, end), freq in itertools.product(PERIODS, FREQS):
    bt = Historical30YrBacktester(
        start_date=start, end_date=end, rebalance_freq_days=freq
    )
    m = bt.run_simulation().metrics
    row = {
        "period": f"{start}~{end}",
        "rebalance_freq_days": freq,
        "cagr_pct": m["cagr_pct"],
        "sharpe_ratio": m["sharpe_ratio"],
        "max_drawdown_pct": m["max_drawdown_pct"],
        "annualized_turnover": m["annualized_turnover"],
        "total_friction_bps": m["total_friction_bps"],
    }
    rows.append(row)
    print(row, flush=True)

out = Path("benchmarks/30year_honest/freq_subperiod.csv")
out.parent.mkdir(parents=True, exist_ok=True)
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
print(f"\nSaved {len(rows)} rows -> {out}")
for start, end in PERIODS:
    sub = [r for r in rows if r["period"] == f"{start}~{end}"]
    print(start, "best:", max(sub, key=lambda r: r["cagr_pct"]))
