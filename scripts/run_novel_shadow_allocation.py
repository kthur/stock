"""
scripts/run_novel_shadow_allocation.py — CLI Runner for NOVEL_ASSET_CLASS_PLUS SHADOW_ONLY Mode.

Logs strictly causal T-1 target tickets to an isolated SQLite DB (`data/shadow/novel_allocation_shadow.db`)
and updates `benchmarks/allocation_ablation/novel_plus_shadow_latest.json`. Never places live orders.

Usage:
    python scripts/run_novel_shadow_allocation.py
    python scripts/run_novel_shadow_allocation.py --capital-usd 250000 --preset NOVEL_ASSET_CLASS_PLUS
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.pipeline.allocation_shadow_stage import (
    DEFAULT_BOOK_ID,
    run_novel_shadow_allocation,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run isolated SHADOW_ONLY Novel Asset Class allocation")
    parser.add_argument("--preset", default="NOVEL_ASSET_CLASS_PLUS")
    parser.add_argument("--book-id", default=DEFAULT_BOOK_ID)
    parser.add_argument("--mode", default="SHADOW_ONLY", help="SHADOW_ONLY or DRY_RUN (LIVE is blocked)")
    parser.add_argument("--capital-usd", type=float, default=100_000.0)
    parser.add_argument("--start-date", default="2007-06-01")
    parser.add_argument("--end-date", default="2026-08-31")
    parser.add_argument("--allow-download", action="store_true", help="Download missing real total-return ETF panels via yfinance")
    args = parser.parse_args()

    snap = run_novel_shadow_allocation(
        preset=args.preset,
        book_id=args.book_id,
        mode=args.mode,
        capital_usd=args.capital_usd,
        start_date=args.start_date,
        end_date=args.end_date,
        allow_download=bool(args.allow_download),
    )
    print(
        f"[{snap['mode']}] book={snap['book_id']} run_id={snap['run_id']} as_of={snap['as_of_date']} "
        f"quadrant={snap['dominant_quadrant']} gross={snap['gross_weight']:.1%} cash={snap['cash_weight']:.1%} "
        f"fx={snap['fx_status']} live_orders={snap['live_orders_submitted']}"
    )
    for t in snap["tickets"]:
        if t["clipped_weight"] > 0 or abs(t["delta_weight"]) > 0.0001:
            clip_tag = " [CLIPPED]" if t["was_clipped"] else ""
            print(
                f"  {t['action']:4s} {t['symbol']:5s} ({t['asset_bucket']:10s} cap={t['max_weight']:.0%}) "
                f"wt={t['clipped_weight']:.2%} delta={t['delta_weight']:+.2%} "
                f"usd=${t['target_usd']:,.0f} (krw~{t['target_krw_memo']:,.0f}){clip_tag}"
            )


if __name__ == "__main__":
    main()
