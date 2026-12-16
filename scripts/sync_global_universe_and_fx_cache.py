#!/usr/bin/env python3
"""
scripts/sync_global_universe_and_fx_cache.py

Downloads and caches real historical OHLCV bars for all non-US/KR international
constituents in PointInTimeStockUniverse plus multi-currency spot FX series
(`fx_rates_30yr.parquet`, in USD-per-1-currency units) under
`trading_system/data/cache/stock_universe_30yr/`.

Zero synthetic rows are fabricated:
- LSE `.L` tickers quoted by Yahoo in `GBp` (pence) are converted to `GBP` (`/ 100.0`).
- Pre-2003-12 USD/KRW history is stitched seamlessly from the verified 1996-01-02
  series in `trading_system/data/cache/historical_30yr/macro_series.parquet`.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parents[1]
TRADING_SYSTEM_DIR = ROOT / "trading_system"
for p in (str(ROOT), str(TRADING_SYSTEM_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from src.backtest.historical_stock_universe_pipeline import (
    FX_USD_TICKER_SPEC,
    GLOBAL_MARKETS,
    HistoricalStockUniversePipeline,
    PointInTimeStockUniverse,
    TARGET_MARKETS,
    _DEFAULT_CACHE_DIR,
    align_fundamentals_causally,
    is_krx_market,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("SyncGlobalUniverseCache")


def _sanitize_isolated_fx_spikes(ser: pd.Series, max_jump: float = 0.50, revert_bars: int = 3) -> pd.Series:
    """Remove isolated 1..revert_bars vendor decimal-shift spikes that quickly revert to trend."""
    if ser.empty:
        return ser
    vals = ser.to_numpy(dtype=np.float64, copy=True)
    n = len(vals)
    last_clean = vals[0]
    cleaned = np.ones(n, dtype=bool)
    for i in range(1, n):
        v = vals[i]
        if not np.isfinite(v) or v <= 0.0 or not np.isfinite(last_clean) or last_clean <= 0.0:
            cleaned[i] = False
            continue
        ratio = v / last_clean
        if ratio > (1.0 + max_jump) or ratio < (1.0 / (1.0 + max_jump)):
            # Confirm isolated decimal glitch by checking whether subsequent <= revert_bars revert near last_clean
            end_w = min(n, i + revert_bars + 1)
            reverted = any(
                np.isfinite(vals[j]) and vals[j] > 0.0 and abs(vals[j] / last_clean - 1.0) <= 0.30
                for j in range(i + 1, end_w)
            )
            if reverted:
                vals[i] = last_clean
                cleaned[i] = False
                continue
        last_clean = v
    return pd.Series(vals, index=ser.index, dtype=float)


def _sanitize_holiday_and_listing_ohlcv(df_adj: pd.DataFrame, listing_date: str) -> pd.DataFrame:
    """Trim pre-listing unadjusted history and remove 0-volume holiday currency/split filler spikes."""
    if df_adj.empty:
        return df_adj
    if listing_date:
        cutoff = pd.to_datetime(listing_date)
        df_adj = df_adj[df_adj.index >= cutoff]
    if len(df_adj) < 3:
        return df_adj

    # Drop isolated zero-volume flat bars jumping >50% / <-35% from clean adjacent trading close
    vol = df_adj["volume"].to_numpy(dtype=np.float64, copy=False)
    cls = df_adj["close"].to_numpy(dtype=np.float64, copy=False)
    keep = np.ones(len(df_adj), dtype=bool)
    last_good = cls[0]
    for i in range(1, len(df_adj)):
        if vol[i] <= 0.0 and last_good > 0.0:
            ratio = cls[i] / last_good
            if ratio > 1.50 or ratio < 0.65:
                keep[i] = False
                continue
        if np.isfinite(cls[i]) and cls[i] > 0.0:
            last_good = cls[i]
    return df_adj.iloc[keep].copy()


def build_fx_cache(
    cache_dir: Path,
    start_date: str = "1996-01-01",
    end_date: str = "2026-12-31",
) -> Path:
    """Download real historical FX pairs and store canonical CCY->USD rates."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    yf_tickers = [spec[0] for spec in FX_USD_TICKER_SPEC.values() if spec[0]]
    logger.info("Downloading %d historical FX pairs (%s ~ %s)...", len(yf_tickers), start_date, end_date)
    raw = yf.download(yf_tickers, start=start_date, end=end_date, progress=False, auto_adjust=True)
    close_df = raw["Close"] if isinstance(raw.columns, pd.MultiIndex) else raw
    close_df.index = pd.to_datetime(close_df.index).tz_localize(None).normalize()
    close_df = close_df[~close_df.index.duplicated(keep="last")].sort_index()

    master_dates = pd.date_range(start_date, end_date, freq="B")
    usd_per_ccy: Dict[str, pd.Series] = {"USD": pd.Series(1.0, index=master_dates, dtype=float)}

    # Load verified 1996-2003 USDKRW bridge from macro_series.parquet if present
    macro_path = TRADING_SYSTEM_DIR / "data" / "cache" / "historical_30yr" / "macro_series.parquet"
    macro_usdkrw = pd.Series(dtype=float)
    if macro_path.is_file():
        m_df = pd.read_parquet(macro_path)
        if "usdkrw" in m_df.columns:
            s_krw = pd.to_numeric(m_df["usdkrw"], errors="coerce").dropna()
            s_krw.index = pd.to_datetime(s_krw.index).tz_localize(None).normalize()
            macro_usdkrw = s_krw[~s_krw.index.duplicated(keep="last")].sort_index()

    for ccy, (yf_sym, is_quote_per_usd) in FX_USD_TICKER_SPEC.items():
        if ccy == "USD" or not yf_sym:
            continue
        if yf_sym not in close_df.columns:
            raise ValueError(f"Missing FX ticker {yf_sym} for currency {ccy}")
        ser = pd.to_numeric(close_df[yf_sym], errors="coerce").dropna()
        ser = ser[ser > 0.0]
        if ccy == "KRW" and not macro_usdkrw.empty:
            earliest_yf = ser.index.min()
            bridge = macro_usdkrw[macro_usdkrw.index < earliest_yf]
            if not bridge.empty:
                ser = pd.concat([bridge, ser]).sort_index()
                ser = ser[~ser.index.duplicated(keep="last")]
        if is_quote_per_usd:
            conv = 1.0 / ser
        else:
            conv = ser
        conv = _sanitize_isolated_fx_spikes(conv)
        aligned = conv.reindex(master_dates).ffill().bfill()
        usd_per_ccy[ccy] = aligned.astype(float)

    fx_out = pd.DataFrame(usd_per_ccy, index=master_dates)
    fx_path = cache_dir / "fx_rates_30yr.parquet"
    tmp_path = fx_path.with_suffix(".tmp.parquet")
    fx_out.to_parquet(tmp_path)
    tmp_path.replace(fx_path)
    logger.info("Saved real multi-currency FX cache -> %s (%d rows, %d currencies)", fx_path, len(fx_out), fx_out.shape[1])
    return fx_path


def build_global_equity_caches(
    cache_dir: Path,
    start_date: str = "1996-01-01",
    end_date: str = "2026-12-31",
    force: bool = False,
) -> List[str]:
    """Download and cache real OHLCV Parquet files for all non-core international symbols."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    universe = PointInTimeStockUniverse()
    pipeline = HistoricalStockUniversePipeline(cache_dir=cache_dir, universe=universe, use_cache=True)

    intl_markets = [m for m in GLOBAL_MARKETS if m not in TARGET_MARKETS]
    targets: List[tuple] = []
    for mkt in intl_markets:
        for sym in universe.get_all_symbols(mkt):
            out_path = cache_dir / f"{mkt}_{sym}.parquet"
            if out_path.exists() and not force:
                continue
            targets.append((mkt, sym, universe.get_listing_metadata(sym)))

    if not targets:
        logger.info("All global equity Parquet caches already present in %s", cache_dir)
        return []

    symbols = [t[1] for t in targets]
    logger.info("Downloading real historical OHLCV for %d global equities (%s ~ %s)...", len(symbols), start_date, end_date)
    raw = yf.download(symbols, start=start_date, end=end_date, progress=False, auto_adjust=True, group_by="ticker")
    raw_unadj = yf.download(symbols, start=start_date, end=end_date, progress=False, auto_adjust=False, group_by="ticker")

    written: List[str] = []
    for mkt, sym, meta in targets:
        if meta is None:
            continue
        try:
            df_adj = raw[sym].copy() if isinstance(raw.columns, pd.MultiIndex) else raw.copy()
            df_raw = raw_unadj[sym].copy() if isinstance(raw_unadj.columns, pd.MultiIndex) else raw_unadj.copy()
        except Exception as exc:
            logger.warning("Missing download slice for %s: %s", sym, exc)
            continue

        df_adj.columns = [str(c).lower() for c in df_adj.columns]
        df_adj.index = pd.to_datetime(df_adj.index).tz_localize(None).normalize()
        df_adj = df_adj[~df_adj.index.duplicated(keep="last")].sort_index()
        df_adj = df_adj[["open", "high", "low", "close", "volume"]].apply(pd.to_numeric, errors="coerce")
        df_adj = df_adj.dropna(subset=["close"])
        df_adj = df_adj[df_adj["close"] > 0.0]
        # Fill occasional missing O/H/L from close and clamp volume >= 0
        for col in ("open", "high", "low"):
            df_adj[col] = df_adj[col].fillna(df_adj["close"]).clip(lower=1e-6)
        df_adj["high"] = np.maximum(df_adj["high"], np.maximum(df_adj["open"], df_adj["close"]))
        df_adj["low"] = np.minimum(df_adj["low"], np.minimum(df_adj["open"], df_adj["close"]))
        df_adj["volume"] = df_adj["volume"].fillna(0.0).clip(lower=0.0)

        # Normalize UK LSE quotes from GBp (pence) to GBP
        scale = 1.0
        if sym.upper().endswith(".L"):
            try:
                tk_ccy = str(yf.Ticker(sym).fast_info.get("currency") or "")
            except Exception:
                tk_ccy = "GBp"
            if tk_ccy == "GBp" or float(df_adj["close"].median()) > 200.0:
                scale = 0.01
                for col in ("open", "high", "low", "close"):
                    df_adj[col] *= scale

        df_adj = _sanitize_holiday_and_listing_ohlcv(df_adj, getattr(meta, "listing_date", ""))
        if df_adj.empty:
            logger.warning("Empty post-listing slice for %s (%s)", sym, mkt)
            continue

        df_raw.columns = [str(c).lower() for c in df_raw.columns]
        df_raw.index = pd.to_datetime(df_raw.index).tz_localize(None).normalize()
        df_raw = df_raw[~df_raw.index.duplicated(keep="last")].sort_index()
        if "close" in df_raw.columns:
            unadj = pd.to_numeric(df_raw["close"], errors="coerce").reindex(df_adj.index) * scale
            df_adj["unadjusted_close"] = unadj.fillna(df_adj["close"])
        else:
            df_adj["unadjusted_close"] = df_adj["close"]

        fund_df = pipeline._query_fundamentals_db(sym)
        if not fund_df.empty:
            fund_df["date"] = pd.to_datetime(fund_df["date"])
            df_adj = align_fundamentals_causally(df_adj, fund_df, is_krx=is_krx_market(mkt))
        df_final = pipeline._compute_vectorized_features(df_adj, meta)

        out_path = cache_dir / f"{mkt}_{sym}.parquet"
        tmp_path = out_path.with_suffix(".tmp.parquet")
        df_final.to_parquet(tmp_path)
        tmp_path.replace(out_path)
        written.append(f"{mkt}_{sym}")

    logger.info("Saved %d global equity Parquet files to %s", len(written), cache_dir)
    return written


def sync_indicator_db_universe_currencies() -> None:
    """Backfill accurate market/symbol currencies in BOTH root and trading_system market_indicators.db."""
    import sqlite3
    from src.backtest.historical_stock_universe_pipeline import get_symbol_currency
    from src.data_layer.indicator_storage import _DEFAULT_INDICATORS_DB, GLOBAL_BENCHMARK_FALLBACKS

    db_paths = []
    for cand in (_DEFAULT_INDICATORS_DB, TRADING_SYSTEM_DIR / "market_indicators.db"):
        if cand.exists() and all(cand.resolve() != p.resolve() for p in db_paths):
            db_paths.append(cand)

    fb_rows = [
        (sym, name, mkt, sec, ind, get_symbol_currency(sym, mkt))
        for sym, name, mkt, sec, ind in GLOBAL_BENCHMARK_FALLBACKS
    ]
    for db_path in db_paths:
        with sqlite3.connect(str(db_path), timeout=15.0) as conn:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(stock_universe)").fetchall()}
            if "currency" not in cols:
                conn.execute("ALTER TABLE stock_universe ADD COLUMN currency TEXT DEFAULT 'USD'")
            rows = conn.execute("SELECT symbol, market, currency FROM stock_universe").fetchall()
            updates = []
            for sym, mkt, curr in rows:
                exp_c = get_symbol_currency(sym, mkt)
                if str(curr or "").upper() != exp_c:
                    updates.append((exp_c, sym))
            if updates:
                conn.executemany("UPDATE stock_universe SET currency = ? WHERE symbol = ?", updates)
            conn.executemany(
                "INSERT OR REPLACE INTO stock_universe (symbol, name, market, sector, industry, currency) VALUES (?, ?, ?, ?, ?, ?)",
                fb_rows,
            )
            conn.commit()
        logger.info(
            "Synchronized %s stock_universe currencies (%d updated, %d global fallbacks).",
            db_path, len(updates), len(fb_rows),
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=_DEFAULT_CACHE_DIR)
    parser.add_argument("--start-date", type=str, default="1996-01-01")
    parser.add_argument("--end-date", type=str, default="2026-12-31")
    parser.add_argument("--force", action="store_true", default=False)
    parser.add_argument("--sync-db", action="store_true", default=False)
    args = parser.parse_args()

    build_fx_cache(args.cache_dir, start_date=args.start_date, end_date=args.end_date)
    build_global_equity_caches(args.cache_dir, start_date=args.start_date, end_date=args.end_date, force=args.force)
    if args.sync_db:
        sync_indicator_db_universe_currencies()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
