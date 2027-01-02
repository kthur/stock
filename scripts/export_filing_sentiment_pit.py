"""
scripts/export_filing_sentiment_pit.py — Export filing_sentiment_cache from market_indicators.db
into isolated data/cache/filing_pit/filing_sentiment_cache.db (atomic, read-only on source).
"""

from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path
from typing import Dict


def export_filing_sentiment_pit(
    source_db: Path = Path("market_indicators.db"),
    out_db: Path = Path("data/cache/filing_pit/filing_sentiment_cache.db"),
) -> Dict[str, object]:
    if not source_db.exists():
        return {"status": "UNAVAILABLE_NO_SOURCE_DB", "source_db": str(source_db), "rows": 0}

    src = sqlite3.connect(f"file:{source_db.as_posix()}?mode=ro", uri=True)
    try:
        tbl = src.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='filing_sentiment_cache'"
        ).fetchone()
        if tbl is None or not tbl[0]:
            return {"status": "UNAVAILABLE_NO_TABLE", "source_db": str(source_db), "rows": 0}
        create_sql = str(tbl[0])
        rows = src.execute("SELECT * FROM filing_sentiment_cache").fetchall()
        cols = [r[1] for r in src.execute("PRAGMA table_info('filing_sentiment_cache')").fetchall()]
        if not rows:
            return {"status": "UNAVAILABLE_EMPTY", "source_db": str(source_db), "rows": 0}
    finally:
        src.close()

    out_db.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = out_db.with_suffix(".tmp.db")
    if tmp_db.exists():
        tmp_db.unlink()

    dst = sqlite3.connect(str(tmp_db))
    try:
        dst.execute(create_sql)
        placeholders = ",".join(["?"] * len(cols))
        dst.executemany(f"INSERT INTO filing_sentiment_cache VALUES ({placeholders})", rows)  # nosec B608
        dst.execute(
            "CREATE INDEX IF NOT EXISTS idx_fsc_sym_date ON filing_sentiment_cache(symbol, filing_date)"
        )
        dst.commit()
    finally:
        dst.close()

    os.replace(tmp_db, out_db)
    return {
        "status": "OK",
        "source_db": str(source_db),
        "out_db": str(out_db),
        "rows": len(rows),
        "columns": cols,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export filing_sentiment_cache to isolated PIT SQLite DB.")
    parser.add_argument("--source-db", type=Path, default=Path("market_indicators.db"))
    parser.add_argument("--out-db", type=Path, default=Path("data/cache/filing_pit/filing_sentiment_cache.db"))
    args = parser.parse_args()
    res = export_filing_sentiment_pit(args.source_db, args.out_db)
    print(res)


if __name__ == "__main__":
    main()
