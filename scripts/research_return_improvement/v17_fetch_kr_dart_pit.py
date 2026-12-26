"""V17 OpenDART PIT Fundamentals Fetcher for KR STRICT_76 (22 Symbols).

Requires `DART_API_KEY` in environment (never hardcoded, never printed).
Reuses `src.data_layer.dart_corp_mapper.DARTCorpMapper` conventions and hits the
official OpenDART API (`corpCode.xml` + `fnlttSinglAcntAll.json`), preserving exact
`rcept_dt` (`filing_date`) and `date_available = rcept_dt + 1d` (strict PIT, zero backfill).

If `DART_API_KEY` is absent, writes an honest `BLOCKED_MISSING_DART_API_KEY` status JSON
and exits with code 0 without fabricating any data.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "scratch" / "return_improvement_v17" / "recovered_dart_pit"
FILING_COV_CSV = ROOT / "scratch" / "return_improvement_v13" / "audit_rep_20261225_011620" / "filing_coverage.csv"
# Exact 22 STRICT_76 KR symbols (9 KOSPI + 13 KOSDAQ) used when local scratch filing_coverage.csv is absent (e.g., clean CI).
STRICT_76_KR_SYMBOLS = (
    "005290", "018260", "032830", "034730", "035420", "035760", "035900", "036570",
    "039030", "041510", "051910", "055550", "058470", "066970", "068270", "086520",
    "091990", "095660", "105560", "196170", "247540", "278280",
)
REPORT_CODES: Tuple[Tuple[str, str], ...] = (
    ("11011", "FY"),
    ("11013", "Q1"),
    ("11012", "Q2"),
    ("11014", "Q3"),
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _download_corp_map(api_key: str) -> Dict[str, str]:
    url = f"https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key={urllib.parse.quote(api_key)}"
    with urllib.request.urlopen(url, timeout=30) as resp:
        blob = resp.read()
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        xml_bytes = zf.read(zf.namelist()[0])
    root = ET.fromstring(xml_bytes)  # nosec B314 - official OpenDART ZIP endpoint
    out: Dict[str, str] = {}
    for el in root.findall("list"):
        sc = (el.findtext("stock_code") or "").strip()
        cc = (el.findtext("corp_code") or "").strip()
        if sc and cc:
            out[sc] = cc
    return out


def _fetch_fs(api_key: str, corp_code: str, bsns_year: int, reprt_code: str, fs_div: str = "CFS") -> List[Dict[str, Any]]:
    qs = urllib.parse.urlencode({
        "crtfc_key": api_key,
        "corp_code": corp_code,
        "bsns_year": str(bsns_year),
        "reprt_code": reprt_code,
        "fs_div": fs_div,
    })
    url = f"https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json?{qs}"
    with urllib.request.urlopen(url, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("status") != "000":
        return []
    return list(data.get("list") or [])


def _parse_amt(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).replace(",", "").strip()
    if not s or s == "-":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if FILING_COV_CSV.is_file():
        cov = pd.read_csv(FILING_COV_CSV)
        kr_syms = sorted(cov[cov["market"].isin(["KOSPI", "KOSDAQ"])]["symbol"].astype(str).str.zfill(6).unique())
    else:
        kr_syms = sorted(STRICT_76_KR_SYMBOLS)
    api_key = os.environ.get("DART_API_KEY", "").strip()
    if not api_key:
        status = {
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "status": "BLOCKED_MISSING_DART_API_KEY",
            "kr_target_count": len(kr_syms),
            "kr_symbols": kr_syms,
            "note": (
                "Set DART_API_KEY (from https://opendart.fss.or.kr/) in environment or .env "
                "and re-run `python -m scripts.research_return_improvement.v17_fetch_kr_dart_pit`. "
                "OpenDART covers electronic financial statements primarily from 2015 onward; "
                "earlier 2006-2014 filings require manual/list.json disclosure parsing."
            ),
        }
        (OUT_DIR / "dart_recovery_summary.json").write_text(json.dumps(status, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[DART PIT] BLOCKED_MISSING_DART_API_KEY (ready for {len(kr_syms)} KR symbols once key is set)", flush=True)
        return

    print(f"[DART PIT] Fetching OpenDART corpCode.xml for {len(kr_syms)} KR symbols...", flush=True)
    corp_map = _download_corp_map(api_key)
    rows: List[Dict[str, Any]] = []
    years = list(range(2015, 2027))
    for sym in kr_syms:
        cc = corp_map.get(sym)
        if not cc:
            print(f"  MISS {sym}: corp_code not found", flush=True)
            continue
        sym_cnt = 0
        for yr in years:
            for rcode, rlabel in REPORT_CODES:
                time.sleep(0.12)
                items = _fetch_fs(api_key, cc, yr, rcode, fs_div="CFS")
                if not items:
                    items = _fetch_fs(api_key, cc, yr, rcode, fs_div="OFS")
                if not items:
                    continue
                rcept_no = str(items[0].get("rcept_no") or "")
                # rcept_no starts with YYYYMMDD reception date (exact filing date!)
                rcept_dt = f"{rcept_no[:4]}-{rcept_no[4:6]}-{rcept_no[6:8]}" if len(rcept_no) >= 8 and rcept_no[:8].isdigit() else None
                date_avail = (pd.Timestamp(rcept_dt) + pd.Timedelta(days=1)).strftime("%Y-%m-%d") if rcept_dt else None
                acct_map: Dict[str, Optional[float]] = {}
                for it in items:
                    nm = str(it.get("account_nm") or "").strip()
                    amt = _parse_amt(it.get("thstrm_amount"))
                    if amt is None:
                        continue
                    if nm in ("매출액", "수익(매출액)", "영업수익") and "revenue" not in acct_map:
                        acct_map["revenue"] = amt
                    elif nm in ("영업이익", "영업이익(손실)") and "operating_income" not in acct_map:
                        acct_map["operating_income"] = amt
                    elif nm in ("당기순이익", "당기순이익(손실)", "지배기업의 소유주에게 귀속되는 당기순이익") and "net_income" not in acct_map:
                        acct_map["net_income"] = amt
                    elif nm in ("자본총계",) and "equity" not in acct_map:
                        acct_map["equity"] = amt
                    elif nm in ("자산총계",) and "assets" not in acct_map:
                        acct_map["assets"] = amt
                    elif nm in ("영업활동현금흐름", "영업활동으로 인한 현금흐름") and "ocf" not in acct_map:
                        acct_map["ocf"] = amt
                if acct_map:
                    eq = acct_map.get("equity")
                    rev = acct_map.get("revenue")
                    rows.append({
                        "symbol": sym,
                        "corp_code": cc,
                        "fiscal_year": yr,
                        "report_code": rcode,
                        "report_label": rlabel,
                        "rcept_no": rcept_no,
                        "filed_date": rcept_dt,
                        "date_available": date_avail,
                        **acct_map,
                        "roe_pit": (acct_map["net_income"] / eq) if (acct_map.get("net_income") is not None and eq and eq > 0) else None,
                        "op_margin_pit": (acct_map["operating_income"] / rev) if (acct_map.get("operating_income") is not None and rev and rev > 0) else None,
                    })
                    sym_cnt += 1
        print(f"  OK {sym} ({cc}): {sym_cnt} filing periods", flush=True)

    df = pd.DataFrame(rows)
    out_p = OUT_DIR / "dart_kr22_pit.parquet"
    df.to_parquet(out_p, index=False)
    summary = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "OK" if not df.empty else "EMPTY",
        "kr_target_count": len(kr_syms),
        "kr_recovered_symbols": int(df["symbol"].nunique()) if not df.empty else 0,
        "rows": int(len(df)),
        "sha256": _sha256_file(out_p),
    }
    (OUT_DIR / "dart_recovery_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[DART PIT DONE] {summary}", flush=True)


if __name__ == "__main__":
    main()
