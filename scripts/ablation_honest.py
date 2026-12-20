"""Component ablation: what actually drives the honest benchmark?

Baseline = defaults. Each variant toggles one component.
Note: in multi-global mode the 37-strategy alpha is zeroed by default
(alloc_alphas), so 'alpha_on' tests whether it would help at all.
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.backtest.historical_30yr_backtester import Historical30YrBacktester

VARIANTS = {
    "baseline": {},
    "alpha_on_37strategy": {"use_alpha_in_multi_global": True},
    "no_sma200_gating": {"enable_sma200_gating": False},
    "no_12m1m_momentum": {"enable_12m1m_momentum": False},
    "no_fx_conversion": {"use_fx_conversion": False},
    "target_vol_08": {"target_volatility": 0.08},
    "target_vol_16": {"target_volatility": 0.16},
    "max_single_25": {"max_single_weight": 0.25},
    "max_single_100": {"max_single_weight": 1.00},
    "slippage_x2": {"slippage_multiplier": 2.0},
}

rows = []
for name, kwargs in VARIANTS.items():
    m = Historical30YrBacktester(**kwargs).run_simulation().metrics
    row = {
        "variant": name,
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

out = Path("benchmarks/30year_honest/ablation.csv")
out.parent.mkdir(parents=True, exist_ok=True)
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
print(f"\nSaved {len(rows)} rows -> {out}")
