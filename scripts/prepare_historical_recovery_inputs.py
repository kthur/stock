"""Validate KRX/CRSP exports and publish a separate 106-symbol backtest cache.

CRSP CIZ StkDelists DelistingDt is the last exchange price date. If needed,
provide a separate last_trade_date for the last actual trade. Use
delisting_effective_date for an independently verified effective date.
Run with --help for the CSV inputs and optional execution arguments.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.compare_30year_execution_baselines import (
    END_DATE, START_DATE, HistoricalStockUniversePipeline, run_comparison,
)

US_NAMES = {
    "BBI": "BLOCKBUSTER", "BSC": "BEAR STEARNS", "CC": "CIRCUIT CITY",
    "CMRC": "COMMERCE ONE", "ENE": "ENRON", "ETYS": "ETOYS",
    "GTAT": "GT ADVANCED|GT SOLAR", "IPET": "PETS COM", "LEH": "LEHMAN BROTHERS",
    "NEW": "NEW CENTURY FINANCIAL", "TMA": "THORNBURG", "WB": "WACHOVIA",
    "WBVN": "WEBVAN", "WCOM": "WORLDCOM", "WM": "WASHINGTON MUTUAL",
    "JPM": "JPMORGAN|JP MORGAN|J P MORGAN", "WFC": "WELLS FARGO",
}
ACQUIRERS = {"JPM": "2008-05-30", "WFC": "2008-12-31"}
PRICE_FIELDS = {
    "open": ("dlyopen", "openprc", "open", "시가"),
    "high": ("dlyhigh", "high", "고가"),
    "low": ("dlylow", "low", "저가"),
    "close": ("dlyclose", "dlyprc", "prc", "close", "종가"),
    "volume": ("dlyvol", "vol", "volume", "거래량"),
}


def read_csv(path):
    for encoding in ("utf-8-sig", "cp949"):
        try:
            data = pd.read_csv(path, dtype=str, encoding=encoding)
            data.columns = data.columns.str.strip().str.lower()
            return data
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Unsupported CSV encoding: {path}")


def column(frame, *names):
    for name in names:
        if name in frame:
            return frame[name].str.strip()
    raise ValueError(f"Missing required column ({' / '.join(names)})")


def dates(values):
    text = values.str.replace(r"^(\d{4})(\d{2})(\d{2})$", r"\1-\2-\3", regex=True)
    return pd.to_datetime(text, format="mixed").dt.normalize()


def numbers(values):
    return pd.to_numeric(values.str.replace(",", "", regex=False), errors="coerce")


def ohlcv(frame, date_names):
    series = {name: numbers(column(frame, *aliases)).to_numpy() for name, aliases in PRICE_FIELDS.items()}
    data = pd.DataFrame(series, index=pd.DatetimeIndex(dates(column(frame, *date_names)), name="date"))
    if data.index.hasnans or data.index.has_duplicates:
        raise ValueError("Duplicate or missing trading date")
    # A zero-volume row carries no executable OHLC bar. This also excludes
    # CRSP signed quote observations on nontrading dates.
    data = data.loc[~data["volume"].eq(0)]
    if data.empty or not np.isfinite(data.to_numpy()).all() or (data <= 0).any().any():
        raise ValueError("Missing or nonpositive trade OHLCV")
    if ((data["low"] > data[["open", "close"]].min(axis=1))
        | (data["high"] < data[["open", "close"]].max(axis=1))).any():
        raise ValueError("Trade OHLC values are outside the reported high/low")
    return data.sort_index()


def krx_prices(raw_path, adjusted_path):
    def load(path):
        source = read_csv(path)
        codes = column(source, "symbol", "종목코드", "short_code")
        if not codes.str.zfill(6).eq("008400").all():
            raise ValueError(f"{path}: expected C& Heavy Industries common shares (008400)")
        return source, ohlcv(source, ("date", "일자"))

    source, raw = load(raw_path)
    if adjusted_path:
        _, adjusted = load(adjusted_path)
    else:
        factor = numbers(column(source, "price_adjustment_factor", "수정주가조정계수"))
        factor.index = pd.DatetimeIndex(dates(column(source, "date", "일자")))
        factor = factor.reindex(raw.index)
        if not np.isfinite(factor.to_numpy()).all() or (factor <= 0).any():
            raise ValueError("008400: invalid or missing cumulative price adjustment factors")
        adjusted = raw.copy()
        fields = list(PRICE_FIELDS)[:4]
        adjusted[fields] = raw[fields].div(factor, axis=0)
    if not raw.index.equals(adjusted.index):
        raise ValueError("008400: KRX raw and adjusted trading dates differ")
    if raw.index.min() > pd.Timestamp("1996-01-08") or raw.index.max() != pd.Timestamp("2009-05-12"):
        raise ValueError("008400: expected coverage from January 1996 through the May 12, 2009 last trade")
    adjusted["unadjusted_close"] = raw["close"]
    return adjusted


def resolve_security(history, symbol):
    tickers = column(history, "ticker", "tsymbol").str.upper()
    names = column(history, "comnam", "securitynm", "issuernm", "issuername", "company_name")
    names = names.str.upper().str.replace(r"[^A-Z0-9]+", " ", regex=True)
    aliases = {symbol, "SOLR"} if symbol == "GTAT" else {symbol}
    matches = tickers.isin(aliases) & names.str.contains(US_NAMES[symbol], na=False)
    if "shrcd" in history:
        matches &= column(history, "shrcd").isin({"10", "11", "18"})
    matched = history.loc[matches]
    ids = column(matched, "permno").dropna().unique()
    if len(ids) != 1:
        raise ValueError(f"{symbol}: expected one historical common-share PERMNO, found {list(ids)}")
    if symbol == "GTAT" and set(tickers.loc[matched.index]) != aliases:
        raise ValueError("GTAT: include the historical SOLR and GTAT name records")
    return ids[0]


def crsp_prices(source, events, symbol, permno, meta):
    subset = source.loc[column(source, "permno").eq(permno)].copy()
    date_names = ("dlycaldt", "date")
    trade_dates = dates(column(subset, *date_names))
    if symbol in ACQUIRERS:
        date = pd.Timestamp(ACQUIRERS[symbol])
        subset = subset.loc[trade_dates.eq(date)]
        # The acquisition-date close is all that is needed from an acquirer.
        close = numbers(column(subset, *PRICE_FIELDS["close"]))
        if len(close) != 1 or not np.isfinite(close.iloc[0]) or close.iloc[0] <= 0:
            raise ValueError(f"{symbol}: missing/invalid acquisition-day raw close on {date.date()}")
        volume = numbers(column(subset, *PRICE_FIELDS["volume"])).iloc[0]
        if not np.isfinite(volume) or volume <= 0:
            raise ValueError(f"{symbol}: acquisition-date close lacks trading volume")
        return date, float(close.iloc[0])

    event = events.loc[column(events, "permno").eq(permno)]
    if len(event) != 1:
        raise ValueError(f"{symbol}: expected one CRSP delisting event for PERMNO {permno}")
    last_trade = dates(column(event, "last_trade_date", "delistingdt", "dlstdlycaldt")).iloc[0]
    delisting = meta.delisting_date
    effective_field = next((f for f in ("delisting_effective_date", "delisting_date", "dlstdt", "delisteffectivedt") if f in event), None)
    if effective_field:
        effective = dates(column(event, effective_field)).iloc[0]
        if pd.notna(effective) and effective != delisting:
            raise ValueError(
                f"{symbol}: exported effective date {effective.date()} differs from registry {delisting.date()}"
            )
    if pd.isna(last_trade) or last_trade > delisting:
        raise ValueError(f"{symbol}: last trade is missing or later than the registry delisting date")
    first = max(pd.Timestamp(START_DATE), meta.listing_date)
    subset = subset.loc[trade_dates.between(first, last_trade)]
    raw = ohlcv(subset, date_names)
    if raw.index.max() != last_trade or raw.index.min() > first + pd.Timedelta(days=90):
        raise ValueError(f"{symbol}: incomplete first/last trading-date coverage for PERMNO {permno}")
    event_close = next((field for field in ("last_unadjusted_close", "last_trade_close") if field in event), None)
    if event_close is None and "deldtprc" in event and "delistingdt" in event:
        if dates(column(event, "delistingdt")).iloc[0] == last_trade:
            event_close = "deldtprc"
    if event_close:
        expected = numbers(column(event, event_close)).iloc[0]
        if np.isfinite(expected) and not np.isclose(expected, raw["close"].iloc[-1], rtol=0, atol=0.0001):
            raise ValueError(f"{symbol}: daily raw close disagrees with the delisting export")
    factor = numbers(column(subset, "dlycumfacpr", "cfacpr", "price_adjustment_factor"))
    factor.index = pd.DatetimeIndex(dates(column(subset, *date_names)))
    factor = factor.reindex(raw.index)
    if not np.isfinite(factor.to_numpy()).all() or (factor <= 0).any():
        raise ValueError(f"{symbol}: invalid or missing cumulative price adjustment factors")
    adj = raw.copy()
    adj[list(PRICE_FIELDS)[:4]] = raw[list(PRICE_FIELDS)[:4]].div(factor, axis=0)
    adj["unadjusted_close"] = raw["close"]
    return adj


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_fundamentals(db, recovered):
    # Validation applies to recovered issuers, without using operational DB
    # defaults or cached synthetic statements as evidence for their coverage.
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        statements = pd.read_sql_query(
            "SELECT symbol, period_end, date_available FROM stock_fundamentals_pit", conn,
        )
    gaps = []
    for symbol, frame in recovered.items():
        first, last = frame.index[[0, -1]]
        rows = statements.loc[statements["symbol"].eq(symbol)]
        available = dates(rows["date_available"])
        periods = dates(rows["period_end"])
        usable = available.loc[
            available.le(last) & available.ge(first - pd.Timedelta(days=185)) & periods.lt(available)
        ]
        coverage = pd.DatetimeIndex([first, *usable.clip(lower=first), last]).sort_values()
        if usable.empty or (coverage[1:] - coverage[:-1]).max() > pd.Timedelta(days=185):
            gaps.append(symbol)
    if gaps:
        raise ValueError(f"Incomplete filing history for recovered issuers: {', '.join(gaps)}")


def build(args):
    sources = [args.krx_raw, args.crsp_daily, args.crsp_names, args.crsp_events]
    if args.krx_adjusted:
        sources.append(args.krx_adjusted)
    missing = [str(path) for path in sources if not path.is_file()]
    if missing:
        raise ValueError(f"Missing input CSV files: {', '.join(missing)}")
    pipeline = HistoricalStockUniversePipeline(cache_dir=args.base_cache, use_cache=False, strict_pit=True)
    universe = pipeline.universe
    history, daily, events = map(read_csv, (args.crsp_names, args.crsp_daily, args.crsp_events))
    recovered = {"008400": krx_prices(args.krx_raw, args.krx_adjusted)}
    audit = {"008400": {"provider": "KRX", "security_code": "008400"}}
    acquired = {}
    permnos = set()
    for symbol in US_NAMES:
        permno = resolve_security(history, symbol)
        if permno in permnos:
            raise ValueError(f"CRSP PERMNO {permno} assigned to multiple issuers")
        permnos.add(permno)
        meta = universe.get_listing_metadata(symbol)
        data = crsp_prices(daily, events, symbol, permno, meta)
        audit[symbol] = {"provider": "CRSP", "permno": permno}
        if symbol in ACQUIRERS:
            acquired[symbol] = data
            audit[symbol].update(close_date=str(data[0].date()), unadjusted_close=data[1])
        else:
            recovered[symbol] = data
    for symbol, frame in recovered.items():
        audit[symbol].update(
            first_trade=str(frame.index.min().date()), last_trade=str(frame.index.max().date()),
            last_unadjusted_close=float(frame["unadjusted_close"].iloc[-1]), rows=len(frame),
            delisting_date=str(universe.get_listing_metadata(symbol).delisting_date.date()),
        )

    names = {
        f"{universe.get_listing_metadata(symbol).market}_{symbol}.parquet": symbol
        for symbol in universe.get_all_symbols()
    }
    if len(names) != 106:
        raise ValueError(f"Expected the 106-symbol benchmark registry, found {len(names)}")
    source_hashes = {str(path.resolve()): digest(path) for path in sources}
    if args.output_cache.exists():
        manifest = json.loads((args.output_cache / "recovery_manifest.json").read_text(encoding="utf-8"))
        hashes = manifest["parquet_sha256"]
        if (manifest["sources_sha256"] != source_hashes or set(hashes) != set(names)
            or any(digest(args.output_cache / name) != value for name, value in hashes.items())):
            raise ValueError("Existing output cache differs from the current inputs or recorded hashes")
        return recovered
    args.output_cache.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output_cache.parent, prefix="recovery-") as tmp:
        candidate = Path(tmp) / "cache"
        candidate.mkdir()
        for name, symbol in sorted(names.items()):
            output = candidate / name
            if symbol in recovered:
                recovered[symbol].to_parquet(output)
                continue
            original = args.base_cache / name
            if symbol in acquired:
                frame = pd.read_parquet(original)
                on, close = acquired[symbol]
                if on not in frame.index:
                    raise ValueError(f"{symbol}: missing effective-date bar in base cache")
                frame.loc[on, "unadjusted_close"] = close
                frame.to_parquet(output)
            else:
                shutil.copyfile(original, output)
        (candidate / "recovery_manifest.json").write_text(
            json.dumps({
                "sources_sha256": source_hashes,
                "parquet_sha256": {name: digest(candidate / name) for name in sorted(names)},
                "securities": audit,
            }, indent=2) + "\n", encoding="utf-8",
        )
        candidate.rename(args.output_cache)
    return recovered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("krx-raw", "crsp-daily", "crsp-names", "crsp-events", "base-cache", "output-cache"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    parser.add_argument(
        "--krx-adjusted", type=Path,
        help="Adjusted KRX CSV, optional when the raw file includes cumulative price adjustment factors (raw / factor)",
    )
    parser.add_argument("--indicators-db", type=Path)
    parser.add_argument("--run-output", type=Path, help=f"Run the unscaled {START_DATE} to {END_DATE} benchmark")
    args = parser.parse_args()
    if args.run_output and not args.indicators_db:
        parser.error("--run-output requires --indicators-db")
    try:
        recovered = build(args)
        print(f"Validated price cache: {args.output_cache}")
        if args.run_output:
            verify_fundamentals(args.indicators_db, recovered)
            run_comparison(args.output_cache, args.run_output, baseline_only=True, indicators_db=args.indicators_db)
    except (OSError, ValueError, sqlite3.Error, pd.errors.DatabaseError) as error:
        parser.exit(2, f"Recovery blocked: {error}\n")


if __name__ == "__main__":
    main()
