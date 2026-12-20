"""Combined follow-up: mom_skip_days x conviction_exp factorial.

Momentum variants (2026-12-18) found two single-factor improvements that
helped in BOTH full period and 2011+:
  - mom_skip_days 20 -> 40  (CAGR 9.09->9.37 full, 5.80->6.25 late)
  - conviction_exp 2.30 -> 1.50 (+0.18pp full, +0.14pp late)
This tests whether they stack, and whether the optimum is a plateau
(robust) or a spike (overfit), by sweeping neighbours of both.
A combo only counts as an improvement if it beats baseline in both periods.
"""
import csv
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.backtest.historical_30yr_backtester import Historical30YrBacktester

SKIPS = [20, 30, 40, 50, 60]          # 20 = current baseline
CONVS = [1.20, 1.50, 1.80, 2.30]      # 2.30 = current baseline
PERIODS = {"full": ("1996-01-01", "2026-08-31"),
           "late": ("2011-01-01", "2026-08-31")}
FIELDS = ["variant", "period", "mom_skip_days", "conviction_exp",
          "cagr_pct", "sharpe_ratio", "max_drawdown_pct",
          "annualized_volatility_pct", "annualized_turnover",
          "total_friction_bps", "final_equity"]

out = Path("benchmarks/30year_honest/momentum_combo.csv")
out.parent.mkdir(parents=True, exist_ok=True)

done = set()
if out.exists():
    with out.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            done.add((r["variant"], r["period"]))
    print(f"Resuming: {len(done)} rows already done", flush=True)

new_file = not out.exists()
with out.open("a", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=FIELDS)
    if new_file:
        w.writeheader()
    for skip, conv in itertools.product(SKIPS, CONVS):
        name = f"skip{skip}_conv{conv}"
        for pname, (start, end) in PERIODS.items():
            if (name, pname) in done:
                continue
            try:
                m = Historical30YrBacktester(
                    start_date=start, end_date=end,
                    mom_skip_days=skip, conviction_exp=conv,
                ).run_simulation().metrics
            except Exception as e:  # keep going; record the failure
                print({"variant": name, "period": pname, "error": repr(e)},
                      flush=True)
                continue
            row = {"variant": name, "period": pname,
                   "mom_skip_days": skip, "conviction_exp": conv,
                   **{k: m.get(k) for k in FIELDS[4:]}}
            w.writerow(row)
            f.flush()
            print(row, flush=True)

print(f"\nSaved -> {out}")
print("Baseline check: skip20_conv2.3 full should be CAGR 9.09, "
      "late 5.80; skip40_conv2.3 full 9.37, late 6.25.")
