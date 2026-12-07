"""Import reviewed SEC filing snapshots into a separate point-in-time SQLite DB."""

import argparse
from datetime import date, datetime, timedelta
import json
import math
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlparse

FIELDS = (
    "revenue", "operating_income", "net_income", "eps", "shares_outstanding",
    "dividend_per_share", "book_value", "bps", "total_debt", "cash_equivalents",
)


def import_filings(database: Path, filings: list[dict]) -> int:
    rows = []
    for filing in filings:
        period_end = date.fromisoformat(filing["period_end"])
        filed = datetime.fromisoformat(filing["filed_at"])
        accession = filing["accession"]
        cik = int(filing["cik"])
        form = filing["form"]
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession) or form not in {"10-K", "10-K/A", "10-Q", "10-Q/A"}:
            raise ValueError(f"Invalid SEC accession or form: {accession} {form}")
        if filed.tzinfo is not None or filed.date() < period_end:
            raise ValueError(f"Invalid SEC Eastern filing timestamp for {accession}")
        sources = [filing[key] for key in ("document_url", "filing_index_url")]
        for url in map(urlparse, sources):
            if url.scheme != "https" or url.hostname not in {"www.sec.gov", "sec.gov"}:
                raise ValueError(f"Expected SEC archival provenance for {accession}")
        facts = filing["facts"]
        if not facts or set(facts) - set(FIELDS) or any(
            type(value) not in (int, float) or not math.isfinite(value) for value in facts.values()
        ):
            raise ValueError(f"Invalid financial facts for {accession}")
        rows.append((
            filing["symbol"], cik, accession, form, period_end.isoformat(),
            "annual" if form.startswith("10-K") else "quarterly",
            filed.isoformat(timespec="seconds"),
            (filed.date() + timedelta(days=1)).isoformat(), *sources,
            *(facts.get(field) for field in FIELDS),
        ))

    database.parent.mkdir(parents=True, exist_ok=True)
    columns = ", ".join(f"{field} REAL" for field in FIELDS)
    with sqlite3.connect(database) as conn:
        conn.execute(f"""
            CREATE TABLE IF NOT EXISTS stock_fundamentals_pit (
                symbol TEXT NOT NULL, cik INTEGER NOT NULL, accession TEXT NOT NULL,
                form TEXT NOT NULL, period_end TEXT NOT NULL, period_type TEXT NOT NULL,
                filed_at TEXT NOT NULL, date_available TEXT NOT NULL,
                document_url TEXT NOT NULL, filing_index_url TEXT NOT NULL,
                {columns}, PRIMARY KEY (symbol, accession, period_end)
            )
        """)
        placeholders = ", ".join("?" for _ in range(10 + len(FIELDS)))
        conn.executemany(f"INSERT OR REPLACE INTO stock_fundamentals_pit VALUES ({placeholders})", rows)
        return conn.execute("SELECT count(*) FROM stock_fundamentals_pit").fetchone()[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("filings", type=Path, help="JSON containing reviewed SEC financial facts in base units")
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    count = import_filings(args.database, json.loads(args.filings.read_text(encoding="utf-8-sig")))
    print(f"{count} filing snapshots in {args.database}")


if __name__ == "__main__":
    main()
