"""Comprehensive factorial grid search on the honest backtester.

216 combinations: freq x hurdle x alpha x SMA200 x momentum x target vol.
Results are appended to CSV after every run (crash-safe), and already
completed combinations are skipped on restart, so it can be stopped
and resumed anytime.

Usage:
    python scripts/grid_search_honest.py
Output:
    benchmarks/30year_honest/grid_search.csv
"""
import csv
import itertools
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.backtest.historical_30yr_backtester import Historical30YrBacktester

OUT = Path("benchmarks/30year_honest/grid_search.csv")
FIELDS = [
    "rebalance_freq_days", "hurdle_krx", "hurdle_dm",
    "use_alpha_in_multi_global", "enable_sma200_gating",
    "enable_12m1m_momentum", "target_volatility",
    "cagr_pct", "sharpe_ratio", "sortino_ratio", "calmar_ratio",
    "max_drawdown_pct", "annualized_volatility_pct", "win_rate_pct",
    "profit_factor", "annualized_turnover", "total_friction_bps",
    "final_equity", "elapsed_sec",
]

FREQS = [18, 24, 30]
HURDLES = [(0.04, 0.02), (0.08, 0.04), (0.12, 0.06)]
ALPHAS = [False, True]
SMAS = [True, False]
MOMS = [True, False]
VOLS = [0.08, 0.12, 0.16]

combos = list(itertools.product(FREQS, HURDLES, ALPHAS, SMAS, MOMS, VOLS))
print(f"Total combinations: {len(combos)}")

done = set()
if OUT.exists():
    with OUT.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            done.add((
                int(r["rebalance_freq_days"]), float(r["hurdle_krx"]),
                r["use_alpha_in_multi_global"] == "True",
                r["enable_sma200_gating"] == "True",
                r["enable_12m1m_momentum"] == "True",
                float(r["target_volatility"]),
            ))
    print(f"Already done: {len(done)} (skipping)")

OUT.parent.mkdir(parents=True, exist_ok=True)
new_file = not OUT.exists()
fh = OUT.open("a", newline="", encoding="utf-8")
writer = csv.DictWriter(fh, fieldnames=FIELDS)
if new_file:
    writer.writeheader()
    fh.flush()

ran = 0
for i, (freq, (hk, hd), alpha, sma, mom, vol) in enumerate(combos, 1):
    key = (freq, hk, alpha, sma, mom, vol)
    if key in done:
        continue
    t0 = time.time()
    try:
        m = Historical30YrBacktester(
            rebalance_freq_days=freq,
            hurdle_krx=hk,
            hurdle_dm=hd,
            use_alpha_in_multi_global=alpha,
            enable_sma200_gating=sma,
            enable_12m1m_momentum=mom,
            target_volatility=vol,
        ).run_simulation().metrics
    except Exception as e:  # keep going; record the failure
        print(f"[{i}/{len(combos)}] FAILED {key}: {e}", flush=True)
        continue
    row = {
        "rebalance_freq_days": freq, "hurdle_krx": hk, "hurdle_dm": hd,
        "use_alpha_in_multi_global": alpha, "enable_sma200_gating": sma,
        "enable_12m1m_momentum": mom, "target_volatility": vol,
        "cagr_pct": m["cagr_pct"], "sharpe_ratio": m["sharpe_ratio"],
        "sortino_ratio": m["sortino_ratio"], "calmar_ratio": m["calmar_ratio"],
        "max_drawdown_pct": m["max_drawdown_pct"],
        "annualized_volatility_pct": m["annualized_volatility_pct"],
        "win_rate_pct": m["win_rate_pct"], "profit_factor": m["profit_factor"],
        "annualized_turnover": m["annualized_turnover"],
        "total_friction_bps": m["total_friction_bps"],
        "final_equity": m["final_equity"],
        "elapsed_sec": round(time.time() - t0, 1),
    }
    writer.writerow(row)
    fh.flush()
    ran += 1
    print(f"[{i}/{len(combos)}] freq={freq} hurdle={hk}/{hd} alpha={alpha} "
          f"sma={sma} mom={mom} vol={vol} -> CAGR {m['cagr_pct']}% "
          f"Sharpe {m['sharpe_ratio']} MDD {m['max_drawdown_pct']}% "
          f"({row['elapsed_sec']}s)", flush=True)

fh.close()
print(f"\nDone. Ran {ran} new combinations. Results: {OUT}")
