"""
scripts/run_nextgen_shadow_logger.py — CLI Runner for Parallel Next-Gen SHADOW_ONLY Books.

Logs frozen Exp 6-validated candidate books (`tri_50_15_35_ema05_shadow`, `bb_60_0_40_ema05_shadow`)
to an isolated SQLite DB (`data/shadow/nextgen_shadow.db`) and writes
`benchmarks/nextgen_shadow_latest.json`. Never touches `novel_allocation_shadow.db`, `trade_logs.db`,
or any live broker.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.pipeline.nextgen_shadow_stage import run_nextgen_shadow_snapshot

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run isolated parallel Next-Gen SHADOW_ONLY logger")
    parser.add_argument("--mode", default="SHADOW_ONLY", help="SHADOW_ONLY or DRY_RUN (LIVE is blocked)")
    parser.add_argument("--as-of-date", default=None, help="Optional YYYY-MM-DD cutoff (default: latest cached bar)")
    args = parser.parse_args()

    snap = run_nextgen_shadow_snapshot(mode=args.mode, as_of_date=args.as_of_date)
    print(
        f"[{snap['mode']}] as_of={snap['as_of_date']} cd91={snap['krw_cd91_decimal']} "
        f"(avail={snap['krw_cd91_date_available']}) live_orders={snap['live_orders_submitted']}"
    )
    for b in snap["books"]:
        print(
            f"  book={b['book_id']} days={b['observed_shadow_days']}/{b['required_shadow_days']} "
            f"tsmom_active={b['tsmom_active_assets']} gross={b['tsmom_gross_weight']:.2f} "
            f"ml={b['ml_status']} (src={b['ml_source_date']}, age={b['ml_staleness_days']}d) "
            f"ema_syms={b['sat_ema_count']} drift_trims={b['drift_trim_count']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
