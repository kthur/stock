"""
src/data_layer/sec_form4_fetcher.py — Official Free SEC EDGAR Form 4 Insider Filing Collector.

Pure Layer 2 (`data_layer`) module using SEC EDGAR public endpoints (`data.sec.gov`):
  - Resolves ticker -> 10-digit CIK via `https://www.sec.gov/files/company_tickers.json` (cached locally).
  - Fetches `submissions/CIK{cik}.json`, selects Form `4` / `4/A` filings, parses raw XML
    `<nonDerivativeTransaction>` elements (`P` = open market purchase, `S` = open market sale).
  - Emits records strictly tagged with `date_available = filing_date` (zero lookahead!) and
    compatible with `src/core/insider_buying.py` (`stock_code`, `trans_type`, `insider_role`,
    `shares`, `price`, `value_usd`, `repror`, `accession_number`, `source='SEC_FORM4'`).
  - Polite SEC-compliant `User-Agent` header + rate limiter (`>= 0.20s` between calls).
  - Fails gracefully with explicit status when offline; never fabricates filings.
"""

from __future__ import annotations

import json
import logging
import os
import time
from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urljoin

import pandas as pd
import requests

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_SEC_CACHE_DIR = ROOT / "data" / "cache" / "sec_pit"
DEFAULT_CIK_CACHE_PATH = DEFAULT_SEC_CACHE_DIR / "company_tickers.json"
DEFAULT_FORM4_PARQUET_PATH = DEFAULT_SEC_CACHE_DIR / "us_insider_filings.parquet"
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data/"


def get_sec_user_agent() -> str:
    return os.environ.get("SEC_EDGAR_USER_AGENT", "StockQuantResearchSystem/1.0 (research@example.com)")


def _xml_text(elem: Optional[ET.Element], path: str, default: str = "") -> str:
    if elem is None:
        return default
    node = elem.find(path)
    if node is None or node.text is None:
        return default
    return node.text.strip()


def _parse_float(raw: str) -> Optional[float]:
    s = str(raw or "").strip().replace(",", "")
    if not s:
        return None
    try:
        v = float(s)
        return v if v == v else None
    except ValueError:
        return None


def parse_form4_xml(
    xml_bytes: bytes | str,
    *,
    symbol: str,
    cik: str,
    accession_number: str,
    filing_date: str,
) -> List[Dict[str, Any]]:
    """Parse SEC Form 4 XML into PIT-stamped open-market buy/sell rows (`P` / `S` codes).

    Non-open-market transactions (grants `A`, tax withholdings `F`, exercises `M`, gifts `G`)
    are intentionally excluded so the signal tracks true discretionary insider buying/selling.
    """
    raw = xml_bytes.encode("utf-8") if isinstance(xml_bytes, str) else xml_bytes
    if not raw or b"ownershipDocument" not in raw:
        return []
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, DefusedXmlException):
        return []

    owner = root.find(".//reportingOwner")
    owner_name = _xml_text(owner, "reportingOwnerId/rptOwnerName")
    is_director = _xml_text(owner, "reportingOwnerRelationship/isDirector").lower() in ("1", "true")
    is_officer = _xml_text(owner, "reportingOwnerRelationship/isOfficer").lower() in ("1", "true")
    is_10pct = _xml_text(owner, "reportingOwnerRelationship/isTenPercentOwner").lower() in ("1", "true")
    officer_title = _xml_text(owner, "reportingOwnerRelationship/officerTitle")

    title_u = officer_title.upper()
    if any(k in title_u for k in ("CEO", "CHIEF EXECUTIVE", "CHAIRMAN", "PRESIDENT")):
        role = "CEO" if "CHIEF EXECUTIVE" in title_u or "CEO" in title_u else "CHAIRMAN"
    elif is_10pct:
        role = "MAJOR_HOLDER"
    elif is_officer:
        role = officer_title or "EXECUTIVE"
    elif is_director:
        role = "DIRECTOR"
    else:
        role = "OTHER"

    rows: List[Dict[str, Any]] = []
    for tx in root.findall(".//nonDerivativeTable/nonDerivativeTransaction"):
        tx_code = _xml_text(tx, "transactionCoding/transactionCode").upper()
        if tx_code not in ("P", "S"):
            continue
        tx_date = _xml_text(tx, "transactionDate/value")
        shares = _parse_float(_xml_text(tx, "transactionAmounts/transactionShares/value"))
        price = _parse_float(_xml_text(tx, "transactionAmounts/transactionPricePerShare/value"))
        acq_disp = _xml_text(tx, "transactionAmounts/transactionAcquiredDisposedCode/value").upper()
        if shares is None or shares <= 0.0:
            continue
        trans_type = "BUY" if tx_code == "P" or acq_disp == "A" else "SELL"
        val_usd = (shares * price) if (price is not None and price > 0.0) else None
        rows.append({
            "stock_code": str(symbol).upper().strip(),
            "symbol": str(symbol).upper().strip(),
            "cik": str(cik).zfill(10),
            "accession_number": str(accession_number).strip(),
            "filing_date": str(filing_date)[:10],
            "date_available": str(filing_date)[:10],  # Strictly PIT: usable only from filing date!
            "trans_date": str(tx_date)[:10] if tx_date else str(filing_date)[:10],
            "trans_code": tx_code,
            "trans_type": trans_type,
            "shares": float(shares),
            "price": float(price) if price is not None else float("nan"),
            "value_usd": float(val_usd) if val_usd is not None else float("nan"),
            "repror": owner_name,
            "insider_role": role,
            "officer_title": officer_title,
            "is_director": bool(is_director),
            "is_officer": bool(is_officer),
            "is_10pct_owner": bool(is_10pct),
            "source": "SEC_FORM4",
        })
    return rows


def load_or_fetch_cik_map(
    *,
    cache_path: Path = DEFAULT_CIK_CACHE_PATH,
    max_age_days: int = 30,
    timeout: float = 10.0,
) -> Dict[str, str]:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    data: Optional[Dict[str, Any]] = None
    if cache_path.exists():
        age_sec = time.time() - cache_path.stat().st_mtime
        if age_sec < max_age_days * 86400:
            try:
                data = json.loads(cache_path.read_text(encoding="utf-8"))
            except Exception:
                data = None
    if data is None:
        resp = requests.get(SEC_TICKERS_URL, headers={"User-Agent": get_sec_user_agent()}, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        cache_path.write_text(json.dumps(data), encoding="utf-8")

    out: Dict[str, str] = {}
    for item in data.values():
        ticker = str(item.get("ticker", "")).upper().strip()
        cik_raw = str(item.get("cik_str", "")).strip()
        if ticker and cik_raw.isdigit():
            out[ticker] = cik_raw.zfill(10)
    return out


def fetch_symbol_form4_filings(
    symbol: str,
    cik: str,
    *,
    min_filing_date: str = "2023-01-01",
    max_filings: int = 25,
    sleep_sec: float = 0.22,
    timeout: float = 10.0,
    session: Optional[requests.Session] = None,
) -> List[Dict[str, Any]]:
    """Fetch & parse recent SEC Form 4 XML filings for one ticker."""
    sess = session or requests.Session()
    headers = {"User-Agent": get_sec_user_agent()}
    cik10 = str(cik).zfill(10)
    cik_int = str(int(cik10))
    sub_url = SEC_SUBMISSIONS_URL.format(cik=cik10)
    r = sess.get(sub_url, headers=headers, timeout=timeout)
    r.raise_for_status()
    payload = r.json()
    recent = payload.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    dates = recent.get("filingDate", [])
    accessions = recent.get("accessionNumber", [])
    prim_docs = recent.get("primaryDocument", [])

    collected: List[Dict[str, Any]] = []
    n_fetched = 0
    for form, fdate, acc, pdoc in zip(forms, dates, accessions, prim_docs):
        if form not in ("4", "4/A"):
            continue
        if str(fdate)[:10] < min_filing_date:
            continue
        if n_fetched >= int(max_filings):
            break
        # SEC primaryDocument may include XSLT prefix like `xslF345X05/form4.xml`; strip folder to get raw XML!
        raw_doc = str(pdoc).split("/")[-1]
        if not raw_doc.lower().endswith(".xml"):
            continue
        acc_nodash = str(acc).replace("-", "")
        xml_url = urljoin(SEC_ARCHIVES_BASE, f"{cik_int}/{acc_nodash}/{raw_doc}")
        if sleep_sec > 0.0:
            time.sleep(float(sleep_sec))
        try:
            rx = sess.get(xml_url, headers=headers, timeout=timeout)
            if rx.status_code != 200:
                continue
            rows = parse_form4_xml(
                rx.content,
                symbol=symbol,
                cik=cik10,
                accession_number=str(acc),
                filing_date=str(fdate),
            )
            collected.extend(rows)
            n_fetched += 1
        except Exception as exc:
            logger.debug("[SEC FORM4] Skipping %s %s: %s", symbol, acc, exc)
    return collected


def collect_sec_form4_incremental(
    symbols: Sequence[str],
    *,
    output_parquet: Path = DEFAULT_FORM4_PARQUET_PATH,
    cik_cache_path: Path = DEFAULT_CIK_CACHE_PATH,
    min_filing_date: str = "2024-01-01",
    max_filings_per_symbol: int = 15,
    sleep_sec: float = 0.22,
) -> Dict[str, Any]:
    """Incrementally collect SEC Form 4 filings for US symbols and deduplicate idempotently."""
    output_parquet.parent.mkdir(parents=True, exist_ok=True)
    try:
        cik_map = load_or_fetch_cik_map(cache_path=cik_cache_path)
    except Exception as exc:
        return {"status": "BLOCKED_NETWORK", "reason": f"{type(exc).__name__}: {exc}", "rows_total": 0, "rows_added": 0}

    old_df = pd.read_parquet(output_parquet) if output_parquet.exists() else pd.DataFrame()
    old_rows = len(old_df)
    new_rows: List[Dict[str, Any]] = []
    errors: Dict[str, str] = {}
    scanned = 0

    sess = requests.Session()
    for sym in symbols:
        su = str(sym).upper().strip()
        cik = cik_map.get(su) or cik_map.get(su.replace(".", "-"))
        if not cik:
            errors[su] = "CIK_NOT_FOUND"
            continue
        scanned += 1
        try:
            time.sleep(float(sleep_sec))
            rows = fetch_symbol_form4_filings(
                su,
                cik,
                min_filing_date=min_filing_date,
                max_filings=max_filings_per_symbol,
                sleep_sec=sleep_sec,
                session=sess,
            )
            new_rows.extend(rows)
        except Exception as exc:
            errors[su] = f"{type(exc).__name__}: {exc}"

    if new_rows:
        new_df = pd.DataFrame(new_rows)
        merged = pd.concat([old_df, new_df], ignore_index=True) if not old_df.empty else new_df
        dedup_cols = ["symbol", "accession_number", "trans_date", "trans_code", "shares", "repror"]
        avail_dedup = [c for c in dedup_cols if c in merged.columns]
        merged = merged.drop_duplicates(subset=avail_dedup, keep="last").sort_values(["date_available", "symbol"]).reset_index(drop=True)
        merged.to_parquet(output_parquet, index=False)
        rows_total = len(merged)
    else:
        rows_total = old_rows

    return {
        "status": "OK" if scanned > 0 else "NO_SYMBOLS_RESOLVED",
        "symbols_requested": len(symbols),
        "symbols_scanned": scanned,
        "rows_before": old_rows,
        "rows_added": rows_total - old_rows,
        "rows_total": rows_total,
        "output_parquet": str(output_parquet),
        "errors": errors,
    }
