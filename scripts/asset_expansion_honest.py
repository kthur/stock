"""Universe expansion: add GOLD (2000+) and/or bond ETFs IEF/TLT (2002+).

Defensive assets only enter once their data starts (started-market logic),
so early years are unchanged. Compare full and 2011+ periods.
First run downloads and caches the new panels.
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_30yr_pipeline import GLOBAL_MARKETS

VARIANTS = {
    "baseline_18": list(GLOBAL_MARKETS),
    "plus_GOLD": list(GLOBAL_MARKETS) + ["GOLD"],
    "plus_IEF": list(GLOBAL_MARKETS) + ["IEF"],
    "plus_TLT": list(GLOBAL_MARKETS) + ["TLT"],
    "plus_GOLD_IEF": list(GLOBAL_MARKETS) + ["GOLD", "IEF"],
    "plus_GOLD_TLT": list(GLOBAL_MARKETS) + ["GOLD", "TLT"],
}
PERIODS = {"full": ("1996-01-01", "2026-08-31"),
           "late": ("2011-01-01", "2026-08-31")}

OUT = Path("benchmarks/30year_honest/asset_expansion.csv")
OUT.parent.mkdir(parents=True, exist_ok=True)
rows = []
for name, markets in VARIANTS.items():
    for pname, (start, end) in PERIODS.items():
        m = Historical30YrBacktester(
            start_date=start, end_date=end, markets=markets
        ).run_simulation().metrics
        row = {
            "variant": name, "period": pname,
            "cagr_pct": m["cagr_pct"], "sharpe_ratio": m["sharpe_ratio"],
            "max_drawdown_pct": m["max_drawdown_pct"],
            "annualized_volatility_pct": m["annualized_volatility_pct"],
            "annualized_turnover": m["annualized_turnover"],
            "total_friction_bps": m["total_friction_bps"],
        }
        rows.append(row)
        print(row, flush=True)
        with OUT.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
print(f"\nSaved {len(rows)} rows -> {OUT}")
