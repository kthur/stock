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
_ENS_LINE_RE = re.compile(r"^\s*\d+\s+([A-Za-z0-9._-]+)\s+.*?\s+(-?\d+(?:\.\d+)?)%")
_DATE_HDR_RE = re.compile(r"^\s*Date:\s*(\d{4}-\d{2}-\d{2})")


def _parse_ensemble_txt(path: Path) -> Dict[str, float]:
    if not path.exists():
        return {}
    scores: Dict[str, float] = {}
    in_recs = False
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if "Top Recommendations" in line:
            in_recs = True
            continue
        if line.startswith("==="):
            in_recs = False
            continue
        if not in_recs or line.startswith("---") or line.startswith("Rank") or not line.strip():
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
                # Ensemble report always formats Ens Score as a percentage (e.g. `0.8%` -> 0.008, `82.5%` -> 0.825).
                scores[sym] = pct_val / 100.0
        except ValueError:
            continue
    return scores


def _parse_ensemble_dir_fallback(result_dir: Path) -> Dict[str, float]:
    if not result_dir.exists():
        return {}
    merged: Dict[str, float] = {}
    for fp in sorted(result_dir.glob("ensemble_predictions_*.txt")):
        for sym, val in _parse_ensemble_txt(fp).items():
            merged.setdefault(sym, val)
    return merged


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


def _parse_pipeline_csv_dir_fallback(result_dir: Path) -> Dict[str, float]:
    if not result_dir.exists():
        return {}
    merged: Dict[str, float] = {}
    for fp in sorted(result_dir.glob("pipeline_result_*.csv")):
        for sym, val in _parse_pipeline_csv(fp).items():
            merged.setdefault(sym, val)
    return merged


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


def _resolve_effective_as_of_date(
    requested_date: str,
    ensemble_txt: Path,
    cache_30y_dir: Path | None,
) -> tuple[str, str]:
    """Align export date with market data bar date so KST dates never appear in the future vs `sp500_panel`."""
    req_ts = pd.Timestamp(requested_date).normalize()
    basis = "requested"
    # Optional cap by sp500_panel.parquet max date (matches nextgen_shadow_stage.py default as_of_ts)
    if cache_30y_dir is not None:
        sp_path = cache_30y_dir / "sp500_panel.parquet"
        if sp_path.exists():
            try:
                sp_df = pd.read_parquet(sp_path)
                if not sp_df.empty:
                    sp_max = pd.Timestamp(pd.to_datetime(sp_df.index).max()).normalize()
                    if req_ts > sp_max:
                        req_ts = sp_max
                        basis = "clamped_to_sp500_panel_max"
            except Exception:
                pass
    if basis == "requested" and ensemble_txt.exists():
        for line in ensemble_txt.read_text(encoding="utf-8", errors="ignore").splitlines()[:20]:
            m = _DATE_HDR_RE.match(line)
            if m:
                hdr_ts = pd.Timestamp(m.group(1)).normalize()
                if hdr_ts <= req_ts:
                    req_ts = hdr_ts
                    basis = "ensemble_report_header"
                break
    return str(req_ts.date()), basis


def export_engine_scores(
    *,
    as_of_date: str,
    ensemble_txt: Path,
    pipeline_csv: Path,
    indicator_db: Path,
    out_parquet: Path,
    result_dir: Path | None = None,
    cache_30y_dir: Path | None = None,
) -> Dict[str, object]:
    eff_as_of, date_basis = _resolve_effective_as_of_date(as_of_date, ensemble_txt, cache_30y_dir)
    sp_panel_present = bool(
        cache_30y_dir is not None and (cache_30y_dir / "sp500_panel.parquet").exists()
    )
    eff_result_dir = result_dir if result_dir is not None else ensemble_txt.parent

    scores = _parse_ensemble_txt(ensemble_txt)
    source = "ensemble_predictions.txt" if scores else "none"
    if not scores:
        scores = _parse_ensemble_dir_fallback(eff_result_dir)
        if scores:
            source = "ensemble_predictions_*.txt"
    if not scores:
        scores = _parse_pipeline_csv(pipeline_csv)
        if scores:
            source = "pipeline_result.csv"
    if not scores:
        scores = _parse_pipeline_csv_dir_fallback(eff_result_dir)
        if scores:
            source = "pipeline_result_*.csv"
    if not scores:
        scores = _load_from_indicator_db(indicator_db, eff_as_of)
        if scores:
            source = "market_indicators.db:ensemble_predictions"

    if not scores:
        return {
            "status": "UNAVAILABLE",
            "source": "none",
            "n_exported": 0,
            "as_of_date": eff_as_of,
            "date_basis": date_basis,
            "cache_30y_sp500_present": sp_panel_present,
        }

    out_parquet.parent.mkdir(parents=True, exist_ok=True)
    as_ts = pd.Timestamp(eff_as_of).normalize()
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
        "date_basis": date_basis,
        "cache_30y_sp500_present": sp_panel_present,
        "n_exported": len(scores),
        "out_parquet": str(out_parquet),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Export merged real engine scores for Next-Gen shadow preview")
    parser.add_argument("--as-of-date", default=datetime.now(KST).strftime("%Y-%m-%d"))
    parser.add_argument("--result-dir", default=str(ROOT / "result"))
    parser.add_argument("--ensemble-txt", default=str(ROOT / "result" / "ensemble_predictions.txt"))
    parser.add_argument("--pipeline-csv", default=str(ROOT / "result" / "pipeline_result.csv"))
    parser.add_argument("--indicator-db", default=str(ROOT / "market_indicators.db"))
    parser.add_argument("--cache-30y-dir", default=str(ROOT / "data" / "cache" / "historical_30yr"))
    parser.add_argument("--out-parquet", default=str(ROOT / "data" / "shadow" / "nextgen_engine_scores.parquet"))
    args = parser.parse_args()
    res = export_engine_scores(
        as_of_date=args.as_of_date,
        ensemble_txt=Path(args.ensemble_txt),
        pipeline_csv=Path(args.pipeline_csv),
        indicator_db=Path(args.indicator_db),
        out_parquet=Path(args.out_parquet),
        result_dir=Path(args.result_dir),
        cache_30y_dir=Path(args.cache_30y_dir) if args.cache_30y_dir else None,
    )
    print(f"[ENGINE_EXPORT] {res}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
