"""Stack the validated improvements and check they compound.

Candidates: momentum skip30+conv1.2, GOLD+IEF universe, death-cross cap 0.40.
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_30yr_pipeline import GLOBAL_MARKETS

G = list(GLOBAL_MARKETS)
MOM = {"mom_skip_days": 30, "conviction_exp": 1.2}
VARIANTS = {
    "baseline": {},
    "mom_only": dict(MOM),
    "gold_ief_only": {"markets": G + ["GOLD", "IEF"]},
    "mom_gold_ief": {**MOM, "markets": G + ["GOLD", "IEF"]},
    "mom_ief": {**MOM, "markets": G + ["IEF"]},
    "mom_gold": {**MOM, "markets": G + ["GOLD"]},
    "mom_gold_ief_dc04": {**MOM, "markets": G + ["GOLD", "IEF"],
                          "death_cross_cap": 0.40},
    "mom_dc04": {**MOM, "death_cross_cap": 0.40},
}
PERIODS = {"full": ("1996-01-01", "2026-08-31"),
           "late": ("2011-01-01", "2026-08-31")}

OUT = Path("benchmarks/30year_honest/stack_improvements.csv")
OUT.parent.mkdir(parents=True, exist_ok=True)
rows = []
for name, kwargs in VARIANTS.items():
    for pname, (start, end) in PERIODS.items():
        m = Historical30YrBacktester(
            start_date=start, end_date=end, **kwargs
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
