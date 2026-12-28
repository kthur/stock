"""
src/data_layer/krx_investor_flow_fetcher.py — Real `pykrx` Foreign & Institutional Flow Collector.

Layer 2 (`data_layer`) module. Fetches actual KRX daily net buying value by investor type
(`기관합계`, `외국인합계`, `개인`) and optional foreign ownership exhaustion rate via `pykrx`
into an isolated PIT parquet cache (`data/cache/krx_flow/krx_investor_flows.parquet`).

Honest fail-closed guarantees:
  - Never synthesizes flow proxies from OHLCV when `pykrx` is unavailable or returns empty data.
  - Stamps `date_available = trade_date + 1 day` (conservative T+1 causal visibility).
  - Keeps `ENABLE_PROXY_STRATEGIES=false` and `inst_foreign_sector` `weight=0.0` untouched.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import pandas as pd

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_KRX_FLOW_PARQUET = ROOT / "data" / "cache" / "krx_flow" / "krx_investor_flows.parquet"


def _normalize_krx_ticker(sym: str) -> str:
    s = str(sym).strip().upper()
    for suf in (".KS", ".KQ"):
        if s.endswith(suf):
            s = s[: -len(suf)]
    return s.zfill(6) if s.isdigit() and len(s) <= 6 else s


def fetch_krx_symbol_investor_flows(
    symbols: Sequence[str],
    *,
    start_date: str,
    end_date: str,
    out_parquet: Path = DEFAULT_KRX_FLOW_PARQUET,
) -> Dict[str, object]:
    """Fetch daily KRX investor net buy values via `pykrx` and append idempotently to parquet."""
    try:
        from pykrx import stock as pykrx_stock  # type: ignore[import-not-found]
    except Exception as exc:
        return {
            "status": "UNAVAILABLE_NO_PYKRX",
            "error": str(exc),
            "symbols_requested": len(symbols),
            "symbols_fetched": 0,
            "rows_added": 0,
        }

    s_fmt = pd.Timestamp(start_date).strftime("%Y%m%d")
    e_fmt = pd.Timestamp(end_date).strftime("%Y%m%d")
    frames: List[pd.DataFrame] = []
    errors: List[str] = []
    fetched = 0

    for raw_sym in symbols:
        ticker = _normalize_krx_ticker(raw_sym)
        if not (len(ticker) == 6 and ticker.isdigit()):
            continue
        try:
            df = pykrx_stock.get_market_trading_value_by_date(s_fmt, e_fmt, ticker)
            if df is None or df.empty:
                continue
            work = df.copy()
            work.index = pd.to_datetime(work.index).normalize()
            inst_col = next((c for c in ("기관합계", "기관", "institutional") if c in work.columns), None)
            frgn_col = next((c for c in ("외국인합계", "외국인", "foreign") if c in work.columns), None)
            indiv_col = next((c for c in ("개인", "individual", "retail") if c in work.columns), None)
            if inst_col is None and frgn_col is None:
                continue
            rec = pd.DataFrame({
                "trade_date": work.index,
                "date_available": work.index + pd.Timedelta(days=1),
                "symbol": ticker,
                "inst_net_krw": pd.to_numeric(work[inst_col], errors="coerce") if inst_col else pd.NA,
                "foreign_net_krw": pd.to_numeric(work[frgn_col], errors="coerce") if frgn_col else pd.NA,
                "retail_net_krw": pd.to_numeric(work[indiv_col], errors="coerce") if indiv_col else pd.NA,
            })
            # Optional foreign ownership rate (safe best-effort)
            try:
                fdf = pykrx_stock.get_exhaustion_rates_of_foreign_investment(s_fmt, e_fmt, ticker)
                if fdf is not None and not fdf.empty and "지분율" in fdf.columns:
                    fdf_idx = pd.to_datetime(fdf.index).normalize()
                    fr_ser = pd.to_numeric(fdf["지분율"], errors="coerce")
                    fr_ser.index = fdf_idx
                    rec["foreign_ownership_pct"] = rec["trade_date"].map(fr_ser)
                else:
                    rec["foreign_ownership_pct"] = pd.NA
            except Exception:
                rec["foreign_ownership_pct"] = pd.NA
            frames.append(rec.reset_index(drop=True))
            fetched += 1
        except Exception as exc:
            errors.append(f"{ticker}: {exc}")
            logger.warning("[KRX_FLOW] Failed fetching %s: %s", ticker, exc)

    if not frames:
        return {
            "status": "UNAVAILABLE_EMPTY_RESPONSE",
            "symbols_requested": len(symbols),
            "symbols_fetched": 0,
            "rows_added": 0,
            "errors": errors[:10],
        }

    new_df = pd.concat(frames, ignore_index=True)
    out_parquet.parent.mkdir(parents=True, exist_ok=True)
    if out_parquet.exists():
        try:
            old_df = pd.read_parquet(out_parquet)
            old_df["trade_date"] = pd.to_datetime(old_df["trade_date"]).dt.normalize()
            old_df["date_available"] = pd.to_datetime(old_df["date_available"]).dt.normalize()
            merged = (
                pd.concat([old_df, new_df], ignore_index=True)
                .drop_duplicates(subset=["trade_date", "symbol"], keep="last")
                .sort_values(["trade_date", "symbol"])
                .reset_index(drop=True)
            )
        except Exception:
            merged = new_df.sort_values(["trade_date", "symbol"]).reset_index(drop=True)
    else:
        merged = new_df.sort_values(["trade_date", "symbol"]).reset_index(drop=True)
    merged.to_parquet(out_parquet, index=False)
    return {
        "status": "OK",
        "symbols_requested": len(symbols),
        "symbols_fetched": fetched,
        "rows_added": int(len(new_df)),
        "total_rows": int(len(merged)),
        "out_parquet": str(out_parquet),
        "errors": errors[:10],
    }


def default_krx_date_window(lookback_days: int = 14, *, today: Optional[datetime] = None) -> tuple[str, str]:
    now = today or datetime.now(KST)
    end_s = now.strftime("%Y-%m-%d")
    start_s = (now - timedelta(days=max(1, int(lookback_days)))).strftime("%Y-%m-%d")
    return start_s, end_s
