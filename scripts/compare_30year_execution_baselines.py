"""Run unscaled 30-year PIT accounting and rebalance comparisons."""

import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.backtest.historical_stock_universe_backtester import HistoricalStockUniverseBacktester
from src.backtest.historical_stock_universe_pipeline import HistoricalStockUniversePipeline

SIGNAL_WEIGHTS = None
START_DATE = "1996-01-01"
END_DATE = "2026-08-31"


def _load_before(path):
    spec = importlib.util.spec_from_file_location("_p0_before_engine", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"Could not load the pre-fix engine from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.HistoricalStockUniverseBacktester


def run_comparison(
    cache_dir, output_dir, before_engine=None, baseline_only=False, indicators_db=None,
    expected_symbols=106, only=None,
):
    pipeline = HistoricalStockUniversePipeline(
        cache_dir=cache_dir, indicators_db_path=indicators_db, strict_pit=True,
    )
    if not any(pipeline.cache_dir.glob("*.parquet")):
        raise ValueError(f"No real price Parquet files in {pipeline.cache_dir}")
    settings = dict(
        pipeline=pipeline, start_date=START_DATE, end_date=END_DATE,
        strict_pit=True, symbols_per_market=1000,
        markets=HistoricalStockUniverseBacktester.TARGET_MARKETS,
    )
    baseline = HistoricalStockUniverseBacktester(**settings)
    panel = baseline.load_panel()
    markets = set(panel.market_map.values())
    first_bar = min((frame.index.min() for frame in panel.price_tensor.values()), default=None)
    last_bar = max((frame.index.max() for frame in panel.price_tensor.values()), default=None)
    if (
        len(panel.symbols) != expected_symbols
        or markets != set(baseline.TARGET_MARKETS)
        or first_bar is None or str(first_bar.date()) > "1996-01-08"
        or last_bar is None or str(last_bar.date()) < "2026-08-24"
        or pipeline.get_synthetic_row_count() != 0
    ):
        raise ValueError(
            f"Incomplete 30-year PIT inputs: {len(panel.symbols)}/{expected_symbols} symbols, "
            f"{len(markets)}/5 markets, observed dates {first_bar} to {last_bar}"
        )

    runs = [("after_10d", baseline)]
    if not baseline_only:
        if before_engine is not None:
            before_class = _load_before(before_engine)
            runs.insert(0, ("before_10d", before_class(**settings)))
    if only:
        runs = [(label, engine) for label, engine in runs if label in only]
        if {label for label, _ in runs} != set(only):
            raise ValueError("The requested run is unavailable with the selected engine arguments")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    provenance = {
        "simulation_period": [START_DATE, END_DATE],
        "return_multiplier": 1.0,
        "synthetic_rows": pipeline.get_synthetic_row_count(),
        "reference_symbol_count": 106,
        "missing_reference_symbols": sorted(
            set().union(*(pipeline.universe.get_all_symbols(market) for market in markets))
            - set(panel.symbols)
        ),
        "signal_horizon_weights": SIGNAL_WEIGHTS,
        "symbols": sorted(panel.symbols),
        "markets": sorted(markets),
        "input_hashes": {
            f"{panel.market_map[symbol]}_{symbol}.parquet": hashlib.sha256(
                (pipeline.cache_dir / f"{panel.market_map[symbol]}_{symbol}.parquet").read_bytes()
            ).hexdigest()
            for symbol in sorted(panel.symbols)
        },
        "fundamentals_db_sha256": None,
        "runs": {},
    }
    if pipeline.indicators_db_path.is_file():
        with pipeline.indicators_db_path.open("rb") as stream:
            provenance["fundamentals_db_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
    baseline_result = None
    for label, engine in runs:
        print(f"Running {label} on the shared {len(panel.symbols)}-symbol PIT panel", flush=True)
        engine._panel = panel
        result = engine.run_backtest(horizon_weights=SIGNAL_WEIGHTS)
        output = output_dir / label
        engine.export_artifacts(result, result_dir=output)
        result.daily_curve.to_csv(output / "daily_curve.csv", index_label="date")
        provenance["runs"][label] = {
            "rebalance_days": engine.rebalance_freq_days,
            "metrics": result.metrics,
        }
        if label == "after_10d":
            baseline_result = result
    baseline_metrics = provenance["runs"].get("after_10d", {}).get("metrics", {})
    comparison_metrics = (
        "cagr_pct", "total_net_return_pct", "sharpe_ratio", "sortino_ratio",
        "max_drawdown_pct", "annualized_turnover", "total_friction_bps",
    )
    for row in provenance["runs"].values():
        row["delta_vs_after_10d"] = {
            key: round(row["metrics"][key] - baseline_metrics[key], 6)
            for key in comparison_metrics if key in baseline_metrics
        }
    (output_dir / "comparison.json").write_text(
        json.dumps(provenance, indent=2, default=str) + "\n", encoding="utf-8",
    )
    return baseline_result


def main(argv=None, *, baseline_only=False):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--indicators-db", type=Path)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "benchmarks" / "comparison" / "p0_unscaled")
    if not baseline_only:
        parser.add_argument("--before-engine", type=Path)
        parser.add_argument(
            "--only", nargs="+", choices=("before_10d", "after_10d"),
            help="Run selected cases into a separate output directory",
        )
        parser.add_argument("--expected-symbols", type=int, default=106,
                            help="Required observed symbol count for a labeled subset comparison")
    args = parser.parse_args(argv)
    if not baseline_only and not args.before_engine and (not args.only or "before_10d" in args.only):
        parser.error("--before-engine is required for a before-and-after comparison")
    try:
        run_comparison(
            args.cache_dir, args.output_dir, getattr(args, "before_engine", None),
            baseline_only, args.indicators_db, getattr(args, "expected_symbols", 106),
            getattr(args, "only", None),
        )
    except (OSError, ValueError) as error:
        parser.exit(2, f"Backtest blocked: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
