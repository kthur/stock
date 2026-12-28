"""
scripts/collect_filing_sentiment_daily.py — Incremental SEC + OpenDART Filing Sentiment Collector.

Populates `market_indicators.db:filing_sentiment_cache` strictly from real corporate filings
(NO OHLCV momentum fallback). Never prints or logs `DART_API_KEY`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.data_layer.filing_nlp_pipeline import (
    collect_dart_filing_sentiment,
    collect_sec_filing_sentiment,
)

DEFAULT_US_SYMBOLS = ("AAPL", "MSFT", "NVDA", "UNH", "JNJ", "KO", "JPM", "AMZN")
DEFAULT_KR_SYMBOLS = ("005930", "000660", "035420", "005380", "012330", "009150", "051910", "068270")


def _load_env_key(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if val:
        return val
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line_s = line.strip()
            if line_s.startswith(f"{name}="):
                return line_s.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect real SEC & OpenDART filing sentiment scores")
    parser.add_argument("--us-symbols", nargs="*", default=list(DEFAULT_US_SYMBOLS))
    parser.add_argument("--kr-symbols", nargs="*", default=list(DEFAULT_KR_SYMBOLS))
    parser.add_argument("--min-filing-date", default="2024-01-01")
    parser.add_argument("--max-sec-filings", type=int, default=15)
    parser.add_argument("--db-path", default=str(ROOT / "market_indicators.db"), help="Target SQLite DB path for filing_sentiment_cache")
    parser.add_argument("--out-json", default=str(ROOT / "benchmarks" / "p5_filing_sentiment_report.json"))
    args = parser.parse_args()

    target_db = Path(args.db_path)
    target_db.parent.mkdir(parents=True, exist_ok=True)
    sec_res = collect_sec_filing_sentiment(
        args.us_symbols,
        db_path=target_db,
        min_filing_date=args.min_filing_date,
        max_filings_per_symbol=args.max_sec_filings,
    )
    dart_key = _load_env_key("DART_API_KEY")
    dart_res = collect_dart_filing_sentiment(
        args.kr_symbols,
        dart_api_key=dart_key,
        db_path=target_db,
        start_date=args.min_filing_date.replace("-", ""),
    )
    out = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "strategy_weight_status": "QUARANTINED_WEIGHT_0_0_PENDING_MULTIYEAR_OOS",
        "db_path": str(target_db),
        "sec_edgar": sec_res,
        "krx_opendart": dart_res,
    }
    Path(args.out_json).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
