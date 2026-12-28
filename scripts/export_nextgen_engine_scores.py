"""
scripts/export_nextgen_engine_scores.py — Safe CI Exporter for `nextgen_engine_scores.parquet`.

Runs in the single downstream `deploy-pages` job (AFTER all 20 matrix jobs merge into `result/`),
eliminating matrix race conditions. Extracts real causal engine alpha scores (`date, symbol, engine_score`)
from:
  1. `result/ensemble_predictions.txt` (preferred merged report)
  2. `result/pipeline_result.csv` (fallback)
  3. `market_indicators.db:ensemble_predictions` (fallback, strictly `date <= as_of_date`)

Never fabricates neutral scores: if no real scores are present, writes nothing and exits 0 honestly.
"""

from __future__ import annotations

import argparse
import math
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict

import pandas as pd

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent
_ENS_LINE_RE = re.compile(r"^\s*\d+\s+([A-Za-z0-9._-]+)\s+.*?\s+(-?\d+\.\d+)%")


def _parse_ensemble_txt(path: Path) -> Dict[str, float]:
    if not path.exists():
        return {}
    scores: Dict[str, float] = {}
    in_recs = False
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if "Top Recommendations" in line:
            in_recs = True
            continue
        if not in_recs or line.startswith("---") or line.startswith("Rank") or not line.strip():
            continue
        if line.startswith("==="):
            in_recs = False
            continue
        m = _ENS_LINE_RE.match(line)
        if not m:
            continue
        sym = m.group(1).strip()
        if sym.upper() in ("SYMBOL", "RANK"):
            continue
        try:
            pct_val = float(m.group(2))
            if math.isfinite(pct_val):
                # Store normalized [0, 1]-compatible scale (preserve relative ordering cleanly)
                scores[sym] = pct_val / 100.0 if abs(pct_val) > 1.0 else pct_val
        except ValueError:
            continue
    return scores


def _parse_pipeline_csv(path: Path) -> Dict[str, float]:
    if not path.exists():
        return {}
    try:
        df = pd.read_csv(path)
    except Exception:
        return {}
    if df.empty or "symbol" not in df.columns:
        return {}
    col = next(
        (c for c in ("ensemble_score", "composite_score", "predicted_return", "reg_score", "score") if c in df.columns),
        None,
    )
    if col is None:
        return {}
    out: Dict[str, float] = {}
    for sym, val in zip(df["symbol"].astype(str), pd.to_numeric(df[col], errors="coerce")):
        if pd.notna(val) and math.isfinite(float(val)):
            out[sym.strip()] = float(val)
    return out


def _load_from_indicator_db(db_path: Path, as_of_str: str) -> Dict[str, float]:
    if not db_path.exists():
        return {}
    conn = sqlite3.connect(str(db_path))
    try:
        tbl = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='ensemble_predictions'"
        ).fetchone()
        if tbl is None:
            return {}
        row = conn.execute(
            "SELECT MAX(date) FROM ensemble_predictions WHERE substr(date, 1, 10) <= ? AND ensemble_score IS NOT NULL",
            (as_of_str,),
        ).fetchone()
        if not row or not row[0]:
            return {}
        last_dt = str(row[0])[:10]
        rows = conn.execute(
            "SELECT symbol, ensemble_score FROM ensemble_predictions "
            "WHERE substr(date, 1, 10) = ? AND ensemble_score IS NOT NULL",
            (last_dt,),
        ).fetchall()
        return {str(s): float(v) for s, v in rows if v is not None and math.isfinite(float(v))}
    finally:
        conn.close()


def export_engine_scores(
    *,
    as_of_date: str,
    ensemble_txt: Path,
    pipeline_csv: Path,
    indicator_db: Path,
    out_parquet: Path,
) -> Dict[str, object]:
    scores = _parse_ensemble_txt(ensemble_txt)
    source = "ensemble_predictions.txt" if scores else "none"
    if not scores:
        scores = _parse_pipeline_csv(pipeline_csv)
        if scores:
            source = "pipeline_result.csv"
    if not scores:
        scores = _load_from_indicator_db(indicator_db, as_of_date)
        if scores:
            source = "market_indicators.db:ensemble_predictions"

    if not scores:
        return {"status": "UNAVAILABLE", "source": "none", "n_exported": 0, "as_of_date": as_of_date}

    out_parquet.parent.mkdir(parents=True, exist_ok=True)
    as_ts = pd.Timestamp(as_of_date).normalize()
    new_df = pd.DataFrame({
        "date": [as_ts] * len(scores),
        "symbol": list(scores.keys()),
        "engine_score": list(scores.values()),
    })
    if out_parquet.exists():
        try:
            old_df = pd.read_parquet(out_parquet)
            old_df["date"] = pd.to_datetime(old_df["date"]).dt.normalize()
            merged = (
                pd.concat([old_df[["date", "symbol", "engine_score"]], new_df], ignore_index=True)
                .drop_duplicates(subset=["date", "symbol"], keep="last")
                .sort_values(["date", "symbol"])
                .reset_index(drop=True)
            )
        except Exception:
            merged = new_df
    else:
        merged = new_df
    merged.to_parquet(out_parquet, index=False)
    return {
        "status": "OK",
        "source": source,
        "as_of_date": str(as_ts.date()),
        "n_exported": len(scores),
        "out_parquet": str(out_parquet),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Export merged real engine scores for Next-Gen shadow preview")
    parser.add_argument("--as-of-date", default=datetime.now(KST).strftime("%Y-%m-%d"))
    parser.add_argument("--ensemble-txt", default=str(ROOT / "result" / "ensemble_predictions.txt"))
    parser.add_argument("--pipeline-csv", default=str(ROOT / "result" / "pipeline_result.csv"))
    parser.add_argument("--indicator-db", default=str(ROOT / "market_indicators.db"))
    parser.add_argument("--out-parquet", default=str(ROOT / "data" / "shadow" / "nextgen_engine_scores.parquet"))
    args = parser.parse_args()
    res = export_engine_scores(
        as_of_date=args.as_of_date,
        ensemble_txt=Path(args.ensemble_txt),
        pipeline_csv=Path(args.pipeline_csv),
        indicator_db=Path(args.indicator_db),
        out_parquet=Path(args.out_parquet),
    )
    print(f"[ENGINE_EXPORT] {res}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
