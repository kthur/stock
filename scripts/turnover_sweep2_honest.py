"""Sweep 2: rebalance frequency (incl. shorter) x no-trade hurdle width.

Sweep 1 showed leland_cost_bps / turnover_threshold_pct are unused in
multi-global mode; the effective buffer is the hardcoded hurdle
(KRX 8% / DM 4%), now parameterized as hurdle_krx / hurdle_dm.
Longer frequency cut friction but lost more CAGR, so test shorter too.
"""
import csv
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.backtest.historical_30yr_backtester import Historical30YrBacktester

FREQS = [12, 18, 24, 30]
HURDLES = [(0.04, 0.02), (0.08, 0.04), (0.12, 0.06), (0.16, 0.08)]

rows = []
for freq, (hk, hd) in itertools.product(FREQS, HURDLES):
    bt = Historical30YrBacktester(
        rebalance_freq_days=freq, hurdle_krx=hk, hurdle_dm=hd
    )
    m = bt.run_simulation().metrics
    row = {
        "rebalance_freq_days": freq,
        "hurdle_krx": hk,
        "hurdle_dm": hd,
        "cagr_pct": m["cagr_pct"],
        "sharpe_ratio": m["sharpe_ratio"],
        "max_drawdown_pct": m["max_drawdown_pct"],
        "annualized_turnover": m["annualized_turnover"],
        "total_friction_bps": m["total_friction_bps"],
        "final_equity": m["final_equity"],
    }
    rows.append(row)
    print(row, flush=True)

out = Path("benchmarks/30year_honest/turnover_sweep2.csv")
out.parent.mkdir(parents=True, exist_ok=True)
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
print(f"\nSaved {len(rows)} rows -> {out}")
print("Best CAGR:", max(rows, key=lambda r: r["cagr_pct"]))
print("Best Sharpe:", max(rows, key=lambda r: r["sharpe_ratio"]))
