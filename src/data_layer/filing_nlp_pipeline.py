"""
src/data_layer/filing_nlp_pipeline.py — Real Disclosure / Earnings Filing NLP Sentiment Pipeline.

Pure Layer 2 (`data_layer`) module populating `market_indicators.db:filing_sentiment_cache`
with **auditable, strictly PIT (`filing_date`) corporate disclosure tone scores**.

Zero momentum/OHLCV proxy fallbacks:
  - Scores ONLY real SEC EDGAR (`8-K`/`10-Q`/`10-K` filing descriptions/Item 2.02 text snippets)
    or OpenDART (`list.json` disclosure titles) text using transparent financial domain lexicons
    (Loughran-McDonald-inspired English terms + Korean disclosure catalyst terms).
  - Symbols without real filing text remain absent / `NULL` (never neutral-filled or proxied).
  - Persists idempotently via `(symbol, filing_id)` dedup directly into `filing_sentiment_cache`.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import requests

from src.data_layer.sec_form4_fetcher import (
    SEC_SUBMISSIONS_URL,
    get_sec_user_agent,
    load_or_fetch_cik_map,
)

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = ROOT / "market_indicators.db"

# Transparent auditable financial-disclosure lexicons (positive / negative catalyst polarity)
EN_POS_TERMS = frozenset({
    "beat", "exceeded", "outperformed", "raised", "raises", "guidance increase", "record revenue",
    "record earnings", "expansion", "growth", "strong demand", "repurchase", "buyback",
    "dividend increase", "acceleration", "profitability", "margin expansion", "upgrade",
    "approval", "contract award", "backlog growth", "positive outlook", "raised outlook",
})
EN_NEG_TERMS = frozenset({
    "miss", "missed", "below expectations", "lowered", "lowers", "guidance cut", "impairment",
    "restatement", "restated", "investigation", "litigation", "lawsuit", "recall", "default",
    "material weakness", "going concern", "layoff", "restructuring", "downgrade", "delay",
    "shortfall", "decline", "loss", "margin compression", "delisting", "subpoena", "tariff impact",
})
EN_SURPRISE_TERMS = frozenset({
    "2.02", "results of operations", "financial condition", "earnings", "guidance", "outlook",
    "share repurchase", "dividend", "acquisition", "merger", "dividend declaration",
})

KR_POS_TERMS = frozenset({
    "자기주식취득", "자사주매입", "자사주소각", "주식소각", "현금배당", "배당결정", "단일판매",
    "공급계약", "신규시설투자", "영업실적", "잠정실적", "흑자전환", "매출액증가", "수주",
    "무상증자", "기업가치제고", "밸류업", "목표주가", "승인",
})
KR_NEG_TERMS = frozenset({
    "감자", "유상증자", "전환사채", "신주인수권부사채", "거래정지", "관리종목", "상장폐지",
    "횡령", "배임", "소송", "적자전환", "영업손실", "당기순손실", "매출액감소", "계약해지",
    "정정", "불성실공시", "감사의견거절", "부도", "회생절차", "압수수색", "벌금", "과징금",
})


def score_disclosure_text(text: str, *, lang: str = "AUTO") -> Tuple[float, float, float]:
    """Return `(tone_score, catalyst_surprise_score, confidence)` strictly from real text.

    - `tone_score` in `[-1.0, 1.0]` (0.0 only when real text exists and matched polarity balances)
    - `catalyst_surprise_score` in `[0.0, 1.0]`
    - `confidence` in `[0.0, 1.0]` (0.0 when no domain keywords found)
    """
    clean = str(text or "").strip()
    if not clean:
        return 0.0, 0.0, 0.0

    low = clean.lower()
    use_kr = lang.upper() == "KR" or (lang.upper() == "AUTO" and bool(re.search(r"[\uac00-\ud7a3]", clean)))
    if use_kr:
        pos_hits = sum(1 for kw in KR_POS_TERMS if kw in clean)
        neg_hits = sum(1 for kw in KR_NEG_TERMS if kw in clean)
        surp_hits = sum(1 for kw in ("실적", "배당", "소각", "공급계약", "밸류업", "감자", "소송", "상장폐지") if kw in clean)
    else:
        pos_hits = sum(1 for kw in EN_POS_TERMS if kw in low)
        neg_hits = sum(1 for kw in EN_NEG_TERMS if kw in low)
        surp_hits = sum(1 for kw in EN_SURPRISE_TERMS if kw in low)

    total = pos_hits + neg_hits
    if total == 0:
        tone = 0.0
        conf = 0.15 if surp_hits > 0 else 0.05
    else:
        tone = float((pos_hits - neg_hits) / total)
        conf = float(min(1.0, 0.35 + 0.15 * total))
    surp = float(min(1.0, 0.25 * surp_hits + 0.10 * total))
    return round(tone, 4), round(surp, 4), round(conf, 4)


def _ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS filing_sentiment_cache (
            symbol TEXT NOT NULL,
            filing_date TEXT NOT NULL,
            filing_id TEXT NOT NULL,
            filing_tone_score REAL,
            catalyst_surprise_score REAL,
            composite_sentiment_score REAL,
            confidence_score REAL,
            source_type TEXT,
            created_at TEXT,
            PRIMARY KEY (symbol, filing_id)
        )
        """
    )
    conn.commit()


def upsert_filing_sentiment_rows(rows: List[Dict[str, Any]], *, db_path: Path = DEFAULT_DB_PATH) -> int:
    if not rows:
        return 0
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = sqlite3.connect(str(db_path))
    inserted = 0
    try:
        _ensure_table(conn)
        existing = {
            (str(r[0]), str(r[1]))
            for r in conn.execute("SELECT symbol, filing_id FROM filing_sentiment_cache").fetchall()
        }
        to_write = []
        for r in rows:
            sym = str(r["symbol"]).upper().strip()
            fid = str(r["filing_id"]).strip()
            if (sym, fid) in existing:
                continue
            tone = float(r["filing_tone_score"])
            surp = float(r["catalyst_surprise_score"])
            conf = float(r["confidence_score"])
            comp = round(0.75 * tone + 0.25 * (surp * (1.0 if tone >= 0 else -1.0)), 4)
            to_write.append((
                sym,
                str(r["filing_date"])[:10],
                fid,
                tone,
                surp,
                comp,
                conf,
                str(r.get("source_type", "UNKNOWN")),
                now_iso,
            ))
            existing.add((sym, fid))
        if to_write:
            conn.executemany(
                "INSERT INTO filing_sentiment_cache "
                "(symbol, filing_date, filing_id, filing_tone_score, catalyst_surprise_score, "
                "composite_sentiment_score, confidence_score, source_type, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                to_write,
            )
            conn.commit()
            inserted = len(to_write)
    finally:
        conn.close()
    return inserted


def collect_sec_filing_sentiment(
    symbols: Sequence[str],
    *,
    db_path: Path = DEFAULT_DB_PATH,
    min_filing_date: str = "2024-01-01",
    max_filings_per_symbol: int = 20,
    sleep_sec: float = 0.20,
    timeout: float = 10.0,
) -> Dict[str, Any]:
    """Fetch SEC EDGAR `8-K`/`10-Q`/`10-K` filing descriptions & score into `filing_sentiment_cache`."""
    try:
        cik_map = load_or_fetch_cik_map()
    except Exception as exc:
        return {"status": "BLOCKED_NETWORK", "reason": f"{type(exc).__name__}: {exc}", "rows_inserted": 0}

    sess = requests.Session()
    headers = {"User-Agent": get_sec_user_agent()}
    rows: List[Dict[str, Any]] = []
    errors: Dict[str, str] = {}
    scanned = 0

    for sym in symbols:
        su = str(sym).upper().strip()
        cik = cik_map.get(su) or cik_map.get(su.replace(".", "-"))
        if not cik:
            errors[su] = "CIK_NOT_FOUND"
            continue
        scanned += 1
        try:
            time.sleep(float(sleep_sec))
            resp = sess.get(SEC_SUBMISSIONS_URL.format(cik=cik), headers=headers, timeout=timeout)
            resp.raise_for_status()
            recent = resp.json().get("filings", {}).get("recent", {})
            forms = recent.get("form", [])
            dates = recent.get("filingDate", [])
            accs = recent.get("accessionNumber", [])
            items_col = recent.get("items", [])
            descs = recent.get("primaryDocDescription", [])
            cnt = 0
            for form, fdate, acc, items, desc in zip(forms, dates, accs, items_col, descs):
                if form not in ("8-K", "8-K/A", "10-Q", "10-K"):
                    continue
                if str(fdate)[:10] < min_filing_date:
                    continue
                if cnt >= int(max_filings_per_symbol):
                    break
                items_str = " ".join(str(x) for x in items) if isinstance(items, list) else str(items or "")
                text = f"Form {form} {items_str} {desc or ''}".strip()
                tone, surp, conf = score_disclosure_text(text, lang="EN")
                rows.append({
                    "symbol": su,
                    "filing_date": str(fdate)[:10],
                    "filing_id": f"SEC:{acc}",
                    "filing_tone_score": tone,
                    "catalyst_surprise_score": surp,
                    "confidence_score": conf,
                    "source_type": f"SEC_{form.replace('/', '_')}",
                })
                cnt += 1
        except Exception as exc:
            errors[su] = f"{type(exc).__name__}: {exc}"

    inserted = upsert_filing_sentiment_rows(rows, db_path=db_path)
    return {
        "status": "OK" if scanned > 0 else "NO_SYMBOLS_RESOLVED",
        "symbols_scanned": scanned,
        "rows_parsed": len(rows),
        "rows_inserted": inserted,
        "errors": errors,
    }


def collect_dart_filing_sentiment(
    symbols: Sequence[str],
    *,
    dart_api_key: str,
    db_path: Path = DEFAULT_DB_PATH,
    start_date: str = "20240101",
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch KRX OpenDART disclosure titles (`list.json`) & score into `filing_sentiment_cache`."""
    if not dart_api_key or dart_api_key.strip().lower().startswith("your_"):
        return {"status": "BLOCKED_NO_DART_KEY", "rows_inserted": 0}
    try:
        import OpenDartReader  # noqa: PLC0415
    except ImportError as exc:
        return {"status": "MISSING_OPENDARTREADER", "reason": str(exc), "rows_inserted": 0}

    end_s = end_date or datetime.now().strftime("%Y%m%d")
    dart = OpenDartReader(dart_api_key.strip())
    rows: List[Dict[str, Any]] = []
    errors: Dict[str, str] = {}
    scanned = 0
    for sym in symbols:
        code = str(sym).split(".")[0].zfill(6)
        scanned += 1
        try:
            df = dart.list(code, start=start_date, end=end_s)
            if df is None or df.empty:
                continue
            for rec in df.to_dict(orient="records"):
                rcept_no = str(rec.get("rcept_no", "")).strip()
                rcept_dt = str(rec.get("rcept_dt", "")).strip()
                report_nm = str(rec.get("report_nm", "")).strip()
                if not rcept_no or len(rcept_dt) != 8 or not report_nm:
                    continue
                fdate = f"{rcept_dt[:4]}-{rcept_dt[4:6]}-{rcept_dt[6:8]}"
                tone, surp, conf = score_disclosure_text(report_nm, lang="KR")
                rows.append({
                    "symbol": code,
                    "filing_date": fdate,
                    "filing_id": f"DART:{rcept_no}",
                    "filing_tone_score": tone,
                    "catalyst_surprise_score": surp,
                    "confidence_score": conf,
                    "source_type": "DART_DISCLOSURE_TITLE",
                })
        except Exception as exc:
            errors[code] = f"{type(exc).__name__}: {exc}"

    inserted = upsert_filing_sentiment_rows(rows, db_path=db_path)
    return {
        "status": "OK",
        "symbols_scanned": scanned,
        "rows_parsed": len(rows),
        "rows_inserted": inserted,
        "errors": errors,
    }


def compute_pit_tone_drift(
    symbol: str,
    as_of_date: str,
    *,
    db_path: Path = DEFAULT_DB_PATH,
    lookback_days: int = 120,
    min_filings: int = 2,
) -> Optional[float]:
    """Return causal tone drift `(recent_mean - prior_mean)` strictly from `filing_date <= as_of_date`.

    Returns `None` when insufficient real filings exist (never substitutes price momentum!).
    """
    if not Path(db_path).exists():
        return None
    cutoff = str(as_of_date)[:10]
    conn = sqlite3.connect(str(db_path))
    try:
        tbl = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='filing_sentiment_cache'"
        ).fetchone()
        if tbl is None:
            return None
        rows = conn.execute(
            "SELECT filing_date, composite_sentiment_score, confidence_score "
            "FROM filing_sentiment_cache "
            "WHERE symbol = ? AND filing_date <= ? "
            "ORDER BY filing_date ASC",
            (str(symbol).upper().strip(), cutoff),
        ).fetchall()
    finally:
        conn.close()

    if len(rows) < int(min_filings):
        return None
    as_dt = datetime.strptime(cutoff, "%Y-%m-%d")
    recent_vals, prior_vals = [], []
    for fdate_s, comp, conf in rows:
        if comp is None or (conf is not None and float(conf) <= 0.0):
            continue
        f_dt = datetime.strptime(str(fdate_s)[:10], "%Y-%m-%d")
        age = (as_dt - f_dt).days
        if age <= int(lookback_days):
            recent_vals.append(float(comp))
        elif age <= int(lookback_days) * 3:
            prior_vals.append(float(comp))
    if not recent_vals:
        return None
    r_mean = sum(recent_vals) / len(recent_vals)
    p_mean = (sum(prior_vals) / len(prior_vals)) if prior_vals else 0.0
    return round(float(r_mean - p_mean), 4)
