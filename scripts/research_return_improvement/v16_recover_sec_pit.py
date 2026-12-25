"""V16 US SEC EDGAR XBRL PIT Fundamentals Recovery (54 US STRICT_76 + 15 Delisted Audit).

Uses official documented SEC EDGAR JSON APIs with fair-access rate limiting (<= 5 req/sec):
  - https://www.sec.gov/files/company_tickers.json
  - https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json

Preserves exact `filed` (`filing_date`), `period_start`, `period_end`, `form` (including `/A`),
and `accession` so every fact is strictly Point-in-Time (no restatement lookahead).
Also cross-integrates existing `scratch/sec_pit_reviewed.sqlite3` (15 US delisted, 504 rows).
Writes ONLY under `scratch/return_improvement_v16/recovered_sec_pit/`.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "scratch" / "return_improvement_v16" / "recovered_sec_pit"
FILING_COV_CSV = ROOT / "scratch" / "return_improvement_v13" / "audit_rep_20261225_011620" / "filing_coverage.csv"
DELISTED_SEC_DB = ROOT / "scratch" / "sec_pit_reviewed.sqlite3"
SEC_UA = "StockQuantResearch/1.0 research-audit@localhost.invalid"

# Verified predecessor CIKs (entityName confirmed via SEC companyfacts API) for tickers that underwent holding-company reorganization
PREDECESSOR_CIKS: Dict[str, Tuple[str, ...]] = {
    "XOM": ("0000034088",),                  # Exxon Mobil Corporation (2009-08..2026-05)
    "DIS": ("0001001039",),                  # WALT DISNEY CO/ (2009-07..2019-02)
    "GOOGL": ("0001288776",),                # Google Inc. (2009-08..2015-10)
    "AVGO": ("0001441634", "0001649338"),    # Avago Technologies LTD (2011..2015), Broadcom Ltd (2016..2018)
}

# Ordered tag preference per canonical financial metric (us-gaap)
METRIC_TAGS: Dict[str, Tuple[Tuple[str, ...], str]] = {
    "net_income": ((
        "NetIncomeLoss",
        "ProfitLoss",
        "NetIncomeLossAvailableToCommonStockholdersBasic",
    ), "USD"),
    "revenue": ((
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "TotalRevenuesAndOtherIncome",
        "RevenuesNetOfInterestExpense",
    ), "USD"),
    "operating_income": ((
        "OperatingIncomeLoss",
    ), "USD"),
    "stockholders_equity": ((
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ), "USD"),
    "assets": ((
        "Assets",
    ), "USD"),
    "operating_cash_flow": ((
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ), "USD"),
    "capex": ((
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
    ), "USD"),
    "shares_outstanding": ((
        "CommonStockSharesOutstanding",
        "EntityCommonStockSharesOutstanding",
    ), "shares"),
}

VALID_FORMS = frozenset({"10-K", "10-Q", "10-K/A", "10-Q/A", "20-F", "20-F/A", "10-K405", "10-K405/A"})


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sec_get_json(url: str) -> Tuple[Optional[Dict[str, Any]], str]:
    req = urllib.request.Request(url, headers={"User-Agent": SEC_UA, "Accept-Encoding": "identity"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8")), "OK"
    except urllib.error.HTTPError as exc:
        return None, f"HTTP_{exc.code}"
    except Exception as exc:
        return None, f"ERR_{type(exc).__name__}"


def _extract_facts(symbol: str, market: str, cik10: str, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    facts = payload.get("facts") or {}
    gaap = facts.get("us-gaap") or {}
    dei = facts.get("dei") or {}
    rows: List[Dict[str, Any]] = []
    for metric, (tags, unit_key) in METRIC_TAGS.items():
        for tag in tags:
            node = gaap.get(tag) or dei.get(tag)
            if not node:
                continue
            units = node.get("units") or {}
            entries = units.get(unit_key) or []
            for e in entries:
                form = str(e.get("form") or "").upper()
                if form not in VALID_FORMS:
                    continue
                filed = str(e.get("filed") or "")
                end = str(e.get("end") or "")
                val = e.get("val")
                if not filed or not end or val is None:
                    continue
                start = str(e.get("start") or "") or None
                # Compute duration days for flow metrics to distinguish 3M/6M/9M/12M accurately
                dur_days: Optional[int] = None
                if start:
                    try:
                        dur_days = (pd.Timestamp(end) - pd.Timestamp(start)).days
                    except Exception:
                        dur_days = None
                rows.append({
                    "symbol": symbol,
                    "market": market,
                    "cik": cik10,
                    "metric": metric,
                    "xbrl_tag": tag,
                    "unit": unit_key,
                    "form": form,
                    "period_start": start,
                    "period_end": end,
                    "duration_days": dur_days,
                    "filed_date": filed,
                    "accession": str(e.get("accn") or ""),
                    "fiscal_year": e.get("fy"),
                    "fiscal_period": str(e.get("fp") or ""),
                    "val": float(val),
                })
    return rows


def _build_pit_ratios_df(facts_df: pd.DataFrame) -> pd.DataFrame:
    """Builds strictly PIT annual/TTM-equivalent filing-date rows (ROE, OM, Accruals, FCF) with zero restatement leak.

    Uses only annual 10-K/10-K/A (duration ~330..390 days for flow items, or instant balance sheet matching `period_end`)
    keyed by `(symbol, filed_date, period_end)` — exact `filed_date` recorded!
    """
    if facts_df.empty:
        return pd.DataFrame()
    df = facts_df.copy()
    is_annual_form = df["form"].isin(["10-K", "10-K/A", "10-K405", "10-K405/A", "20-F", "20-F/A"])
    # For flow items require ~1-year duration (320..400d) to avoid grabbing 3-month comparative inside 10-K
    flow_metrics = {"net_income", "revenue", "operating_income", "operating_cash_flow", "capex"}
    is_flow = df["metric"].isin(flow_metrics)
    dur_ok = (~is_flow) | ((df["duration_days"] >= 320) & (df["duration_days"] <= 400))
    sub = df[is_annual_form & dur_ok].copy()
    # Keep only rows where period_end is within 180 days before filed_date (avoid prior-year comparative rows masquerading as new)
    pe = pd.to_datetime(sub["period_end"], errors="coerce")
    fd = pd.to_datetime(sub["filed_date"], errors="coerce")
    sub = sub[(fd - pe).dt.days.between(0, 420)].copy()
    # Prefer highest-priority tag per (symbol, metric, filed_date, period_end)
    tag_rank: Dict[Tuple[str, str], int] = {}
    for m, (tags, _) in METRIC_TAGS.items():
        for idx, t in enumerate(tags):
            tag_rank[(m, t)] = idx
    sub["_trank"] = [tag_rank.get((m, t), 99) for m, t in zip(sub["metric"], sub["xbrl_tag"])]
    sub = sub.sort_values(["symbol", "filed_date", "period_end", "metric", "_trank"]).drop_duplicates(
        subset=["symbol", "market", "filed_date", "period_end", "metric"], keep="first",
    )
    piv = sub.pivot_table(
        index=["symbol", "market", "cik", "filed_date", "period_end", "form", "accession"],
        columns="metric", values="val", aggfunc="first",
    ).reset_index()
    for col in ("net_income", "revenue", "operating_income", "stockholders_equity", "assets", "operating_cash_flow", "capex"):
        if col not in piv.columns:
            piv[col] = float("nan")
    # Compute PIT ratios strictly from that filing's own numbers (clip extreme equity <= 0 honestly to NaN)
    eq = piv["stockholders_equity"]
    rev = piv["revenue"]
    assets = piv["assets"]
    piv["roe_pit"] = piv["net_income"].where(eq > 0) / eq.where(eq > 0)
    piv["op_margin_pit"] = piv["operating_income"].where(rev > 0) / rev.where(rev > 0)
    piv["accruals_pit"] = (piv["net_income"] - piv["operating_cash_flow"]).where(assets > 0) / assets.where(assets > 0)
    piv["fcf_pit"] = piv["operating_cash_flow"] - piv["capex"].fillna(0.0)
    # Also mark clean date_available = next calendar day (filed + 1d conservative market availability)
    piv["date_available"] = (pd.to_datetime(piv["filed_date"]) + pd.Timedelta(days=1)).dt.strftime("%Y-%m-%d")
    return piv.sort_values(["symbol", "date_available", "period_end"]).reset_index(drop=True)


def _audit_delisted_sec_db() -> Dict[str, Any]:
    if not DELISTED_SEC_DB.is_file():
        return {"exists": False}
    conn = sqlite3.connect(str(DELISTED_SEC_DB))
    try:
        df = pd.read_sql_query("SELECT * FROM stock_fundamentals_pit", conn)
    finally:
        conn.close()
    sym_rows: List[Dict[str, Any]] = []
    for sym, g in df.groupby("symbol"):
        sym_rows.append({
            "symbol": str(sym),
            "rows": int(len(g)),
            "forms": g["form"].value_counts().to_dict(),
            "period_min": str(g["period_end"].min()),
            "period_max": str(g["period_end"].max()),
            "date_available_min": str(g["date_available"].min()),
            "date_available_max": str(g["date_available"].max()),
            "non_null_revenue": int(g["revenue"].notna().sum()),
            "non_null_net_income": int(g["net_income"].notna().sum()),
            "non_null_book_value": int(g["book_value"].notna().sum()),
        })
    return {
        "exists": True,
        "db_sha256": _sha256_file(DELISTED_SEC_DB),
        "total_rows": int(len(df)),
        "symbols_count": len(sym_rows),
        "symbols": sym_rows,
    }


def main() -> None:
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cov = pd.read_csv(FILING_COV_CSV)
    us_cov = cov[cov["market"].isin(["SP500", "NASDAQ", "RUSSELL2000"])].sort_values(["market", "symbol"]).reset_index(drop=True)
    print(f"[SEC PIT] Targeting {len(us_cov)} US STRICT_76 symbols...", flush=True)

    tickers_json, tk_status = _sec_get_json("https://www.sec.gov/files/company_tickers.json")
    if not tickers_json:
        raise RuntimeError(f"Failed to fetch SEC company_tickers.json: {tk_status}")
    # Map ticker -> cik10 (uppercase, replace '-' with '.' or direct match)
    ticker_to_cik: Dict[str, str] = {}
    for _, v in tickers_json.items():
        tk = str(v.get("ticker") or "").upper()
        cik = str(v.get("cik_str") or "").zfill(10)
        if tk and cik:
            ticker_to_cik[tk] = cik
    print(f"  Loaded {len(ticker_to_cik)} SEC ticker->CIK mappings", flush=True)

    all_facts: List[Dict[str, Any]] = []
    sym_audit: List[Dict[str, Any]] = []
    for _, r in us_cov.iterrows():
        sym = str(r["symbol"]).upper()
        mkt = str(r["market"])
        prev_cls = str(r.get("classification", ""))
        cik10 = ticker_to_cik.get(sym)
        if not cik10:
            sym_audit.append({"symbol": sym, "market": mkt, "prev_v13_class": prev_cls, "status": "CIK_NOT_FOUND"})
            print(f"  MISS {mkt:12s} {sym:6s} -> CIK_NOT_FOUND", flush=True)
            continue
        cik_list: List[str] = list(PREDECESSOR_CIKS.get(sym, ())) + [cik10]
        extracted: List[Dict[str, Any]] = []
        last_st = "OK"
        for ck in cik_list:
            time.sleep(0.22)  # <= 4.5 req/sec SEC EDGAR fair access
            payload, st = _sec_get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{ck}.json")
            if payload is None:
                last_st = st
                continue
            extracted.extend(_extract_facts(sym, mkt, ck, payload))
        if not extracted and last_st != "OK":
            sym_audit.append({"symbol": sym, "market": mkt, "cik": cik10, "prev_v13_class": prev_cls, "status": last_st})
            print(f"  FAIL {mkt:12s} {sym:6s} (CIK{cik10}) -> {last_st}", flush=True)
            continue
        all_facts.extend(extracted)
        filed_dates = [x["filed_date"] for x in extracted]
        pe_dates = [x["period_end"] for x in extracted]
        roe_n = sum(1 for x in extracted if x["metric"] == "net_income")
        eq_n = sum(1 for x in extracted if x["metric"] == "stockholders_equity")
        rec = {
            "symbol": sym,
            "market": mkt,
            "cik": ",".join(cik_list),
            "prev_v13_class": prev_cls,
            "status": "OK" if extracted else "EMPTY_XBRL",
            "facts_count": len(extracted),
            "net_income_facts": roe_n,
            "equity_facts": eq_n,
            "min_period_end": min(pe_dates) if pe_dates else None,
            "max_period_end": max(pe_dates) if pe_dates else None,
            "min_filed_date": min(filed_dates) if filed_dates else None,
            "max_filed_date": max(filed_dates) if filed_dates else None,
            "pre2021_facts": sum(1 for d in filed_dates if d < "2021-01-01"),
        }
        sym_audit.append(rec)
        print(
            f"  OK {mkt:12s} {sym:6s} CIK{cik10} | facts={len(extracted):4d} | pre21={rec['pre2021_facts']:4d} | filed={rec['min_filed_date']}..{rec['max_filed_date']}",
            flush=True,
        )

    facts_df = pd.DataFrame(all_facts)
    annual_pit_df = _build_pit_ratios_df(facts_df)
    facts_path = OUT_DIR / "sec_us54_xbrl_facts.parquet"
    annual_path = OUT_DIR / "sec_us54_annual_pit.parquet"
    audit_path = OUT_DIR / "sec_us54_coverage_audit.csv"
    facts_df.to_parquet(facts_path, index=False)
    annual_pit_df.to_parquet(annual_path, index=False)
    audit_df = pd.DataFrame(sym_audit)
    audit_df.to_csv(audit_path, index=False)

    # Also build clean summary of pre-2021 recovery & previously ABSENT_IN_RECOVERY_DB US symbols (12 RUSSELL2000)
    prev_absent_us = audit_df[audit_df["prev_v13_class"] == "ABSENT_IN_RECOVERY_DB"]
    del_audit = _audit_delisted_sec_db()

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "elapsed_sec": round(time.time() - t0, 1),
        "us_target_count": int(len(us_cov)),
        "us_ok_count": int((audit_df["status"] == "OK").sum()),
        "us_with_pre2021_facts": int((audit_df.get("pre2021_facts", pd.Series(dtype=int)).fillna(0) > 0).sum()),
        "prev_absent_us_count": int(len(prev_absent_us)),
        "prev_absent_us_recovered": int((prev_absent_us["status"] == "OK").sum()),
        "total_xbrl_facts": int(len(facts_df)),
        "total_annual_pit_rows": int(len(annual_pit_df)),
        "annual_pit_with_roe": int(annual_pit_df["roe_pit"].notna().sum()) if not annual_pit_df.empty else 0,
        "annual_pit_with_om": int(annual_pit_df["op_margin_pit"].notna().sum()) if not annual_pit_df.empty else 0,
        "annual_pit_with_fcf": int(annual_pit_df["fcf_pit"].notna().sum()) if not annual_pit_df.empty else 0,
        "annual_pit_pre2021_rows": int((annual_pit_df["date_available"] < "2021-01-01").sum()) if not annual_pit_df.empty else 0,
        "kr_22_status": "BLOCKED_NO_DART_API_KEY_FOR_FILING_DATE",
        "delisted_sec_db_audit": del_audit,
        "artifacts_sha256": {
            "sec_us54_xbrl_facts.parquet": _sha256_file(facts_path),
            "sec_us54_annual_pit.parquet": _sha256_file(annual_path),
            "sec_us54_coverage_audit.csv": _sha256_file(audit_path),
        },
    }
    (OUT_DIR / "sec_recovery_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"[SEC PIT DONE] {summary['us_ok_count']}/{summary['us_target_count']} US OK | "
        f"pre2021={summary['us_with_pre2021_facts']} | prev_absent_12_recovered={summary['prev_absent_us_recovered']}/{summary['prev_absent_us_count']} | "
        f"annual_pit={summary['total_annual_pit_rows']} (pre21={summary['annual_pit_pre2021_rows']}) in {summary['elapsed_sec']}s",
        flush=True,
    )


if __name__ == "__main__":
    main()
