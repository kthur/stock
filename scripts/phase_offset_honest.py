"""Phase sensitivity: same 24d frequency, shift the rebalance calendar.

If CAGR swings widely with offset, the 24d peak is calendar luck and
tranche (staggered) rebalancing would be more robust in live trading.
"""
import csv
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.backtest.historical_30yr_backtester import Historical30YrBacktester

rows = []
for offset in range(0, 24, 2):
    bt = Historical30YrBacktester(rebalance_freq_days=24, rebalance_offset=offset)
    m = bt.run_simulation().metrics
    row = {
        "rebalance_offset": offset,
        "cagr_pct": m["cagr_pct"],
        "sharpe_ratio": m["sharpe_ratio"],
        "max_drawdown_pct": m["max_drawdown_pct"],
        "annualized_turnover": m["annualized_turnover"],
        "total_friction_bps": m["total_friction_bps"],
    }
    rows.append(row)
    print(row, flush=True)

out = Path("benchmarks/30year_honest/phase_offset.csv")
out.parent.mkdir(parents=True, exist_ok=True)
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)

cagrs = [r["cagr_pct"] for r in rows]
print(f"\nCAGR mean {statistics.mean(cagrs):.2f}  stdev {statistics.stdev(cagrs):.2f}  "
      f"min {min(cagrs):.2f}  max {max(cagrs):.2f}")
print(f"Saved -> {out}")
