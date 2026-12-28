"""
scripts/collect_dart_insider_daily.py — Idempotent Daily OpenDART Insider Filing Accumulator.

OpenDART's `major_shareholders_exec` (elestock.json) retains only ~2 years of history.
Running this daily merges new disclosures into data/cache/dart_pit/krx_insider_filings.parquet
so a multi-year, multi-regime PIT dataset accumulates over time for genuine OOS testing
of `insider_buying` (kept quarantined at weight=0.0 until validated on >= 3 years & broad universe).

Never prints or logs DART_API_KEY. Exits 0 cleanly if DART_API_KEY is absent.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import List

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / ".env", override=False)
except Exception:
    pass

from src.data_layer.dart_corp_mapper import DARTCorpMapper

DEFAULT_OUT = REPO_ROOT / "data" / "cache" / "dart_pit" / "krx_insider_filings.parquet"


def _parse_num(val: object) -> float:
    if val is None or pd.isna(val):
        return np.nan
    s = str(val).strip().replace(",", "")
    if s in ("", "-", "N/A", "nan", "None"):
        return np.nan
    try:
        f = float(s)
        return f if np.isfinite(f) else np.nan
    except (ValueError, TypeError):
        return np.nan


def _discover_symbols(limit: int = 0) -> List[str]:
    syms: List[str] = []
    cache_dir = REPO_ROOT / "data" / "cache" / "stock_universe_30yr"
    if cache_dir.exists():
        for p in sorted(cache_dir.glob("KOS*_*.parquet")):
            syms.append(p.stem.split("_", 1)[1].zfill(6))
    syms = sorted(set(syms))
    if limit > 0:
        syms = syms[:limit]
    return syms


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=str, default=str(DEFAULT_OUT))
    parser.add_argument("--symbols", type=str, default="")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--sleep", type=float, default=0.05)
    args = parser.parse_args()

    api_key = os.environ.get("DART_API_KEY", "").strip()
    if not api_key:
        print("SKIP: DART_API_KEY not configured; exiting 0 cleanly.", flush=True)
        return 0

    import OpenDartReader

    dart = OpenDartReader(api_key)
    mapper = DARTCorpMapper(api_key=api_key)
    symbols = [s.strip().zfill(6) for s in args.symbols.split(",") if s.strip()] if args.symbols else _discover_symbols(args.limit)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    existing = pd.read_parquet(out_path) if out_path.exists() else pd.DataFrame()
    new_frames: List[pd.DataFrame] = []
    for sym in symbols:
        cc = mapper.get_corp_code(sym)
        if not cc:
            continue
        try:
            df = dart.major_shareholders_exec(cc)
            if args.sleep > 0:
                time.sleep(args.sleep)
            if df is None or not isinstance(df, pd.DataFrame) or df.empty:
                continue
            tmp = df.copy()
            tmp["symbol"] = sym
            tmp["stock_code"] = sym
            tmp["rcept_dt"] = pd.to_datetime(tmp["rcept_dt"], errors="coerce").dt.strftime("%Y-%m-%d")
            for col in ("sp_stock_lmp_cnt", "sp_stock_lmp_irds_cnt", "sp_stock_lmp_rate", "sp_stock_lmp_irds_rate"):
                if col in tmp.columns:
                    tmp[col] = tmp[col].apply(_parse_num)
            for col in tmp.columns:
                if tmp[col].dtype == "object":
                    tmp[col] = tmp[col].astype(str)
            new_frames.append(tmp)
        except Exception:
            continue

    frames = ([existing] if not existing.empty else []) + new_frames
    if not frames:
        print("No insider filings retrieved.", flush=True)
        return 0

    merged = pd.concat(frames, ignore_index=True)
    for col in merged.columns:
        if merged[col].dtype == "object":
            merged[col] = merged[col].astype(str)
    dedup_cols = [c for c in ("symbol", "rcept_no", "repror", "sp_stock_lmp_irds_cnt") if c in merged.columns]
    before_n = len(existing)
    merged = merged.drop_duplicates(subset=dedup_cols).reset_index(drop=True)
    tmp_path = out_path.with_suffix(".parquet.tmp")
    merged.to_parquet(tmp_path, index=False)
    tmp_path.replace(out_path)
    print(f"Accumulated insider filings: {before_n} -> {len(merged)} rows (+{len(merged) - before_n} new) across {merged['symbol'].nunique()} symbols", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
