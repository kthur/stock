"""Momentum signal variants, each checked on full period AND 2011+.

A variant only counts as an improvement if it helps in both periods
(guards against fitting the 1996-2010 regime).
"""
import csv
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.backtest.historical_30yr_backtester import Historical30YrBacktester

VARIANTS = {}
# lookback x skip factorial
for lb, skip in itertools.product([126, 189, 252, 378], [1, 20, 40]):
    VARIANTS[f"lb{lb}_skip{skip}"] = {
        "mom_lookback_days": lb, "mom_skip_days": skip}
# blend weights (12M-1M, 120d, 60d, 20d)
VARIANTS["blend_current"] = {"mom_blend": (0.40, 0.25, 0.20, 0.15)}
VARIANTS["blend_pure12m"] = {"mom_blend": (1.00, 0.00, 0.00, 0.00)}
VARIANTS["blend_equal"] = {"mom_blend": (0.25, 0.25, 0.25, 0.25)}
VARIANTS["blend_long"] = {"mom_blend": (0.60, 0.25, 0.10, 0.05)}
VARIANTS["blend_short"] = {"mom_blend": (0.15, 0.20, 0.30, 0.35)}
# conviction exponent (concentration)
for ce in [1.50, 3.00]:
    VARIANTS[f"conv_exp_{ce}"] = {"conviction_exp": ce}

PERIODS = {"full": ("1996-01-01", "2026-08-31"),
           "late": ("2011-01-01", "2026-08-31")}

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
            "annualized_turnover": m["annualized_turnover"],
            "total_friction_bps": m["total_friction_bps"],
        }
        rows.append(row)
        print(row, flush=True)

out = Path("benchmarks/30year_honest/momentum_variants.csv")
out.parent.mkdir(parents=True, exist_ok=True)
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
print(f"\nSaved {len(rows)} rows -> {out}")
