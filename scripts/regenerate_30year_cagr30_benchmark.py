"""Compatibility entry point for regenerating the 30-year unscaled benchmark."""

from pathlib import Path
import sys

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / "src").is_dir() and (parent / "pyproject.toml").is_file())
sys.path.insert(0, str(ROOT))

from scripts.compare_30year_execution_baselines import main as comparison_main, run_comparison


def regenerate_benchmark_artifacts(cache_dir=None, output_dir=None):
    result = run_comparison(
        cache_dir, output_dir or ROOT / "benchmarks" / "comparison" / "p0_unscaled",
        baseline_only=True,
    )
    return result.summary


def main(argv=None):
    return comparison_main(argv, baseline_only=True)


if __name__ == "__main__":
    raise SystemExit(main())
