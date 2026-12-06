"""Compatibility entry point for the unscaled 30-year benchmark."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.regenerate_30year_cagr30_benchmark import main


if __name__ == "__main__":
    raise SystemExit(main())
