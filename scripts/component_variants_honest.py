"""Round 2 component variants: concentration, tilts, guards, caps.

Each variant is measured on full period AND 2011+; only improvements
in both count. Baseline must reproduce CAGR 9.09 / 5.80.
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.backtest.historical_30yr_backtester import Historical30YrBacktester

VARIANTS = {
    "baseline": {},
    "topk_3": {"top_k": 3},
    "topk_7": {"top_k": 7},
    "topk_10": {"top_k": 10},
    "sellrank_6": {"sell_rank": 6},
    "sellrank_12": {"sell_rank": 12},
    "volparity_0": {"vol_parity_exp": 0.0},
    "volparity_06": {"vol_parity_exp": 0.60},
    "volparity_10": {"vol_parity_exp": 1.00},
    "costeff_0": {"cost_efficiency_k": 0.0},
    "costeff_260": {"cost_efficiency_k": 260.0},
    "divbonus_0": {"div_bonus_k": 0.0},
    "divbonus_04": {"div_bonus_k": 0.40},
    "no_expansion_tilt": {"use_expansion_tilt": False},
    "dc_cap_04": {"death_cross_cap": 0.40},
    "dc_cap_08": {"death_cross_cap": 0.80},
    "dc_cap_10": {"death_cross_cap": 1.00},
    "no_bubble_guard": {"use_bubble_guard": False},
    # promising momentum combo from previous round, for reference
    "mom_skip30_conv12": {"mom_skip_days": 30, "conviction_exp": 1.2},
}
PERIODS = {"full": ("1996-01-01", "2026-08-31"),
           "late": ("2011-01-01", "2026-08-31")}

OUT = Path("benchmarks/30year_honest/component_variants.csv")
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
