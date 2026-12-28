"""
scripts/collect_krx_flow_daily.py — Daily Incremental `pykrx` Investor Flow Collector (`SHADOW_ONLY`).

Appends real KRX foreign/institutional net buying values into `data/cache/krx_flow/krx_investor_flows.parquet`.
Never fabricates data when `pykrx` is unavailable or returns empty; exits 0 cleanly for CI isolation.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.data_layer.krx_investor_flow_fetcher import (
    DEFAULT_KRX_FLOW_PARQUET,
    default_krx_date_window,
    fetch_krx_symbol_investor_flows,
)

DEFAULT_CORE_KRX_SYMBOLS: List[str] = [
    "005930", "000660", "035420", "035720", "051910", "006400", "005380", "000270",
    "009150", "068270", "105560", "055550", "086520", "247540", "196170", "028300",
]


def main() -> int:
    s_def, e_def = default_krx_date_window(lookback_days=14)
    parser = argparse.ArgumentParser(description="Collect daily KRX foreign/institutional flows via pykrx")
    parser.add_argument("--start-date", default=s_def)
    parser.add_argument("--end-date", default=e_def)
    parser.add_argument("--symbols", nargs="*", default=DEFAULT_CORE_KRX_SYMBOLS)
    parser.add_argument("--out-parquet", default=str(DEFAULT_KRX_FLOW_PARQUET))
    parser.add_argument("--report-json", default=str(ROOT / "benchmarks" / "krx_flow_collect_report.json"))
    args = parser.parse_args()

    res = fetch_krx_symbol_investor_flows(
        args.symbols,
        start_date=args.start_date,
        end_date=args.end_date,
        out_parquet=Path(args.out_parquet),
    )
    rp = Path(args.report_json)
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[KRX_FLOW] {res}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
