"""
scripts/collect_sec_form4_daily.py — Incremental US SEC Form 4 Insider Collector (SHADOW_ONLY).

Collects real discretionary Form 4 open-market transactions (`P`/`S`) from official free
SEC EDGAR endpoints into `data/cache/sec_pit/us_insider_filings.parquet`.
Strictly keeps `insider_buying` at `weight=0.0` until multi-year OOS validation passes.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.data_layer.sec_form4_fetcher import collect_sec_form4_incremental

DEFAULT_SYMBOLS = ("AAPL", "MSFT", "NVDA", "UNH", "JNJ", "KO", "JPM", "AMZN", "GOOGL", "META")


def main() -> int:
    parser = argparse.ArgumentParser(description="Incremental SEC Form 4 insider collector")
    parser.add_argument("--symbols", nargs="*", default=list(DEFAULT_SYMBOLS))
    parser.add_argument("--min-filing-date", default="2025-01-01")
    parser.add_argument("--max-filings", type=int, default=12)
    parser.add_argument("--out-json", default=str(ROOT / "benchmarks" / "p5_sec_form4_report.json"))
    args = parser.parse_args()

    res = collect_sec_form4_incremental(
        args.symbols,
        min_filing_date=args.min_filing_date,
        max_filings_per_symbol=args.max_filings,
    )
    res["generated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S KST")
    res["strategy_weight_status"] = "QUARANTINED_WEIGHT_0_0_PENDING_MULTIYEAR_OOS"
    Path(args.out_json).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
