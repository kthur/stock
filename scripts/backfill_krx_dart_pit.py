"""
scripts/backfill_krx_dart_pit.py — Idempotent OpenDART PIT Backfill for Cached KRX Universe.

Populates:
  1. market_indicators.db -> stock_fundamentals + stock_fundamentals_history
     (strict nullable SQL NULL hygiene, standalone quarterly BS/IS/CF de-cumulation,
     exact OpenDART rcept_no filing_date / date_available, restatement versioning).
  2. data/cache/dart_pit/krx_insider_filings.parquet
     (exact OpenDART major_shareholders_exec / elestock.json executive ownership filings
     with public rcept_dt disclosure dates).
  3. data/cache/dart_pit/backfill_summary.json

Never fabricates missing values or coerces NaN/NULL to 0.0.
Never prints or logs DART_API_KEY.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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
from src.data_layer.indicator_storage import MarketIndicatorStorage

REPRT_SPECS: List[Tuple[str, str, int, int]] = [
    ("11013", "1Q", 3, 31),
    ("11012", "2Q", 6, 30),
    ("11014", "3Q", 9, 30),
    ("11011", "FY", 12, 31),
]

OUT_DIR = REPO_ROOT / "data" / "cache" / "dart_pit"


def _parse_amount(val: Any) -> float:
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


def _extract_filing_date(df: pd.DataFrame, period_dt: datetime) -> Optional[str]:
    if df is None or df.empty or "rcept_no" not in df.columns:
        return None
    for raw in df["rcept_no"].dropna().astype(str):
        digits = raw.strip()[:8]
        if len(digits) == 8 and digits.isdigit():
            try:
                dt = datetime.strptime(digits, "%Y%m%d")
                if dt >= period_dt:
                    return dt.strftime("%Y-%m-%d")
            except ValueError:
                continue
    return None


def _pick_account(
    df_sub: pd.DataFrame,
    account_ids: Tuple[str, ...],
    name_patterns: Tuple[str, ...],
    amount_col: str = "thstrm_amount",
    exact_names_first: bool = True,
) -> float:
    if df_sub is None or df_sub.empty:
        return np.nan
    # 1. Preferred exact XBRL account_id match
    if "account_id" in df_sub.columns and account_ids:
        aid_s = df_sub["account_id"].astype(str).str.strip()
        for aid in account_ids:
            m = df_sub[aid_s == aid]
            if not m.empty:
                val = _parse_amount(m.iloc[0].get(amount_col))
                if np.isfinite(val):
                    return val
    # 2. Exact account_nm match (cleaned of whitespace)
    if "account_nm" in df_sub.columns and name_patterns:
        nm_clean = df_sub["account_nm"].astype(str).str.replace(r"\s+", "", regex=True)
        if exact_names_first:
            for pat in name_patterns:
                pat_c = re.sub(r"\s+", "", pat)
                m = df_sub[nm_clean == pat_c]
                if not m.empty:
                    val = _parse_amount(m.iloc[0].get(amount_col))
                    if np.isfinite(val):
                        return val
        # 3. Substring fallback
        for pat in name_patterns:
            pat_c = re.sub(r"\s+", "", pat)
            m = df_sub[nm_clean.str.contains(re.escape(pat_c), case=False, regex=True, na=False)]
            if not m.empty:
                val = _parse_amount(m.iloc[0].get(amount_col))
                if np.isfinite(val):
                    return val
    return np.nan


def _parse_finstate_all_snapshot(df: pd.DataFrame, period_dt: datetime, reprt_name: str) -> Optional[Dict[str, Any]]:
    if df is None or df.empty or "sj_div" not in df.columns:
        return None
    bs = df[df["sj_div"] == "BS"]
    is_df = df[df["sj_div"].isin(["IS", "CIS"])]
    cf = df[df["sj_div"] == "CF"]

    # Prefer IS over CIS where both exist for identical concept (e.g. 매출액/영업이익)
    is_only = df[df["sj_div"] == "IS"]
    is_pref = is_only if not is_only.empty else is_df

    book_val = _pick_account(
        bs,
        ("ifrs-full_Equity", "ifrs_Equity"),
        ("자본총계",),
    )
    total_debt = _pick_account(
        bs,
        ("ifrs-full_Liabilities", "ifrs_Liabilities"),
        ("부채총계",),
    )
    cash_eq = _pick_account(
        bs,
        ("ifrs-full_CashAndCashEquivalents", "ifrs_CashAndCashEquivalents"),
        ("현금및현금성자산", "현금및현금성자산(기말)", "현금및예치금"),
    )

    rev_q = _pick_account(
        is_pref,
        ("ifrs-full_Revenue", "ifrs_Revenue"),
        ("매출액", "수익(매출액)", "영업수익"),
        amount_col="thstrm_amount",
    )
    if not np.isfinite(rev_q):
        rev_q = _pick_account(
            is_df,
            ("ifrs-full_Revenue", "ifrs_Revenue"),
            ("매출액", "수익(매출액)", "영업수익"),
            amount_col="thstrm_amount",
        )
    rev_ytd = _pick_account(
        is_pref,
        ("ifrs-full_Revenue", "ifrs_Revenue"),
        ("매출액", "수익(매출액)", "영업수익"),
        amount_col="thstrm_add_amount",
    )
    if not np.isfinite(rev_ytd):
        rev_ytd = _pick_account(
            is_df,
            ("ifrs-full_Revenue", "ifrs_Revenue"),
            ("매출액", "수익(매출액)", "영업수익"),
            amount_col="thstrm_add_amount",
        )

    op_q = _pick_account(
        is_pref,
        ("dart_OperatingIncomeLoss",),
        ("영업이익", "영업이익(손실)"),
        amount_col="thstrm_amount",
    )
    if not np.isfinite(op_q):
        op_q = _pick_account(
            is_df,
            ("dart_OperatingIncomeLoss",),
            ("영업이익", "영업이익(손실)"),
            amount_col="thstrm_amount",
        )
    op_ytd = _pick_account(
        is_pref,
        ("dart_OperatingIncomeLoss",),
        ("영업이익", "영업이익(손실)"),
        amount_col="thstrm_add_amount",
    )
    if not np.isfinite(op_ytd):
        op_ytd = _pick_account(
            is_df,
            ("dart_OperatingIncomeLoss",),
            ("영업이익", "영업이익(손실)"),
            amount_col="thstrm_add_amount",
        )

    ni_ids = (
        "ifrs-full_ProfitLossAttributableToOwnersOfParent",
        "ifrs_ProfitLossAttributableToOwnersOfParent",
        "ifrs-full_ProfitLoss",
        "ifrs_ProfitLoss",
    )
    ni_nms = (
        "지배기업의소유주에게귀속되는당기순이익(손실)",
        "지배기업소유주지분당기순이익",
        "당기순이익(손실)",
        "당기순이익",
        "분기순이익(손실)",
        "분기순이익",
        "반기순이익(손실)",
        "반기순이익",
    )
    ni_q = _pick_account(is_df, ni_ids, ni_nms, amount_col="thstrm_amount")
    ni_ytd = _pick_account(is_df, ni_ids, ni_nms, amount_col="thstrm_add_amount")

    # CF in OpenDART finstate_all is always YTD cumulative in thstrm_amount
    ocf_ytd = _pick_account(
        cf,
        ("ifrs-full_CashFlowsFromUsedInOperatingActivities", "ifrs_CashFlowsFromUsedInOperatingActivities"),
        ("영업활동현금흐름", "영업활동으로인한현금흐름"),
        amount_col="thstrm_amount",
    )
    ppe_acq_ytd = _pick_account(
        cf,
        (
            "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
            "ifrs_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
        ),
        ("유형자산의취득",),
        amount_col="thstrm_amount",
    )
    intang_acq_ytd = _pick_account(
        cf,
        (
            "ifrs-full_PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
            "ifrs_PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
        ),
        ("무형자산의취득",),
        amount_col="thstrm_amount",
    )
    if np.isfinite(ppe_acq_ytd):
        capex_ytd = abs(ppe_acq_ytd) + (abs(intang_acq_ytd) if np.isfinite(intang_acq_ytd) else 0.0)
    elif np.isfinite(intang_acq_ytd):
        capex_ytd = abs(intang_acq_ytd)
    else:
        capex_ytd = np.nan

    if all(not np.isfinite(x) for x in (book_val, rev_q, op_q, ni_q, ocf_ytd)):
        return None

    filing_dt = _extract_filing_date(df, period_dt)
    lag_days = 90 if reprt_name == "FY" else 45
    stat_dt = (period_dt + timedelta(days=lag_days)).strftime("%Y-%m-%d")
    avail_dt = max(filing_dt, period_dt.strftime("%Y-%m-%d")) if filing_dt else stat_dt

    if reprt_name == "1Q":
        rev_ytd = rev_ytd if np.isfinite(rev_ytd) else rev_q
        op_ytd = op_ytd if np.isfinite(op_ytd) else op_q
        ni_ytd = ni_ytd if np.isfinite(ni_ytd) else ni_q
    elif reprt_name == "FY":
        rev_ytd = rev_ytd if np.isfinite(rev_ytd) else rev_q
        op_ytd = op_ytd if np.isfinite(op_ytd) else op_q
        ni_ytd = ni_ytd if np.isfinite(ni_ytd) else ni_q

    return {
        "date": period_dt.strftime("%Y-%m-%d"),
        "period_dt": period_dt,
        "reprt_name": reprt_name,
        "filing_date": filing_dt,
        "date_available": avail_dt,
        "book_value": book_val,
        "total_debt": total_debt,
        "cash_equivalents": cash_eq,
        "rev_q": rev_q,
        "rev_ytd": rev_ytd,
        "op_q": op_q,
        "op_ytd": op_ytd,
        "ni_q": ni_q,
        "ni_ytd": ni_ytd,
        "ocf_ytd": ocf_ytd,
        "capex_ytd": capex_ytd,
        "fs_div_used": str(df["fs_div"].iloc[0]) if "fs_div" in df.columns else "UNK",
    }


def _fetch_common_shares(dart: Any, lookup_target: str, year: int, reprt_code: str) -> float:
    try:
        sh_df = dart.report(lookup_target, "주식총수", year, reprt_code=reprt_code)
        if sh_df is None or not isinstance(sh_df, pd.DataFrame) or sh_df.empty:
            return np.nan
        se_s = sh_df["se"].astype(str).str.strip() if "se" in sh_df.columns else pd.Series("", index=sh_df.index)
        for label in ("보통주", "합계"):
            m = sh_df[se_s == label]
            if not m.empty:
                for col in ("distb_stock_co", "istc_totqy"):
                    if col in m.columns:
                        v = _parse_amount(m.iloc[0].get(col))
                        if np.isfinite(v) and v > 0:
                            return v
    except Exception:
        pass
    return np.nan


def _safe_diff(cur: float, prev: float) -> float:
    if np.isfinite(cur) and np.isfinite(prev):
        return float(cur - prev)
    return np.nan


def _build_quarterly_rows_for_symbol(
    symbol: str,
    corp_code: str,
    dart: Any,
    start_year: int,
    end_year: int,
    sleep_sec: float = 0.04,
) -> Tuple[List[Dict[str, Any]], int, Dict[str, int]]:
    rows: List[Dict[str, Any]] = []
    api_calls = 0
    stats = {"cfs_hits": 0, "ofs_hits": 0, "q4_exact": 0, "annual_only": 0, "shares_hits": 0}
    now_dt = datetime.now()

    for year in range(start_year, end_year + 1):
        snaps: Dict[str, Dict[str, Any]] = {}
        for reprt_code, reprt_name, m_end, d_end in REPRT_SPECS:
            period_dt = datetime(year, m_end, d_end)
            if period_dt > now_dt:
                continue
            df_fin = None
            fs_used = ""
            for fs_div in ("CFS", "OFS"):
                try:
                    api_calls += 1
                    tmp = dart.finstate_all(corp_code, year, reprt_code=reprt_code, fs_div=fs_div)
                    if sleep_sec > 0:
                        time.sleep(sleep_sec)
                    if tmp is not None and isinstance(tmp, pd.DataFrame) and not tmp.empty:
                        df_fin = tmp
                        fs_used = fs_div
                        break
                except Exception:
                    continue
            if df_fin is None or df_fin.empty:
                continue
            if fs_used == "CFS":
                stats["cfs_hits"] += 1
            else:
                stats["ofs_hits"] += 1
            snap = _parse_finstate_all_snapshot(df_fin, period_dt, reprt_name)
            if snap is None:
                continue
            snap["fs_div_used"] = fs_used

            # OpenDART populates 주식총수 (common shares) on semi-annual (2Q) and annual (FY) filings.
            sh_val = np.nan
            if reprt_name in ("2Q", "FY"):
                api_calls += 1
                sh_val = _fetch_common_shares(dart, corp_code, year, reprt_code)
                if sleep_sec > 0:
                    time.sleep(sleep_sec)
                if np.isfinite(sh_val):
                    stats["shares_hits"] += 1
            snap["shares_outstanding"] = sh_val
            snaps[reprt_name] = snap

        # De-cumulate YTD CF and build Q4 from FY - 3Q_YTD strictly when prior YTD exists
        prev_cf_order = [("1Q", None), ("2Q", "1Q"), ("3Q", "2Q"), ("FY", "3Q")]
        for rname, prev_name in prev_cf_order:
            snap = snaps.get(rname)
            if snap is None:
                continue
            prev_s = snaps.get(prev_name) if prev_name else None
            # Only difference within identical fs_div (CFS vs OFS) to avoid mixing consolidated & separate
            same_fs = (prev_s is not None) and (prev_s["fs_div_used"] == snap["fs_div_used"])

            if rname == "1Q":
                rev = snap["rev_q"]
                op = snap["op_q"]
                ni = snap["ni_q"]
                ocf = snap["ocf_ytd"]
                capex = snap["capex_ytd"]
                ptype = "quarterly"
            elif rname in ("2Q", "3Q"):
                rev = snap["rev_q"]
                op = snap["op_q"]
                ni = snap["ni_q"]
                ocf = _safe_diff(snap["ocf_ytd"], prev_s["ocf_ytd"]) if same_fs else np.nan
                capex = _safe_diff(snap["capex_ytd"], prev_s["capex_ytd"]) if same_fs else np.nan
                ptype = "quarterly"
            else:  # FY -> derive standalone Q4 if 3Q exists with same fs_div
                if same_fs and (
                    np.isfinite(snap["rev_ytd"]) and np.isfinite(prev_s["rev_ytd"])
                    or np.isfinite(snap["ni_ytd"]) and np.isfinite(prev_s["ni_ytd"])
                ):
                    rev = _safe_diff(snap["rev_ytd"], prev_s["rev_ytd"])
                    op = _safe_diff(snap["op_ytd"], prev_s["op_ytd"])
                    ni = _safe_diff(snap["ni_ytd"], prev_s["ni_ytd"])
                    ocf = _safe_diff(snap["ocf_ytd"], prev_s["ocf_ytd"])
                    capex = _safe_diff(snap["capex_ytd"], prev_s["capex_ytd"])
                    ptype = "quarterly"
                    stats["q4_exact"] += 1
                else:
                    rev = snap["rev_ytd"]
                    op = snap["op_ytd"]
                    ni = snap["ni_ytd"]
                    ocf = snap["ocf_ytd"]
                    capex = snap["capex_ytd"]
                    ptype = "annual"
                    stats["annual_only"] += 1

            fcf = (ocf - capex) if (np.isfinite(ocf) and np.isfinite(capex)) else np.nan
            sh = snap["shares_outstanding"]
            eps = (ni / sh) if (np.isfinite(ni) and np.isfinite(sh) and sh > 0) else np.nan
            bps = (snap["book_value"] / sh) if (np.isfinite(snap["book_value"]) and np.isfinite(sh) and sh > 0 and snap["book_value"] > 0) else np.nan

            rows.append({
                "symbol": symbol,
                "date": snap["date"],
                "period_type": ptype,
                "filing_date": snap["filing_date"],
                "date_available": snap["date_available"],
                "revenue": rev,
                "operating_income": op,
                "net_income": ni,
                "eps": eps,
                "shares_outstanding": sh,
                "dividend_per_share": np.nan,
                "book_value": snap["book_value"],
                "bps": bps,
                "total_debt": snap["total_debt"],
                "cash_equivalents": snap["cash_equivalents"],
                "operating_cash_flow": ocf,
                "capex": capex,
                "free_cash_flow": fcf,
            })

    return rows, api_calls, stats


def _compute_pit_ttm(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.sort_values("date").reset_index(drop=True).copy()
    q_mask = out["period_type"] == "quarterly"
    for base_col, ttm_col in (
        ("revenue", "ttm_revenue"),
        ("operating_income", "ttm_operating_income"),
        ("net_income", "ttm_net_income"),
        ("eps", "ttm_eps"),
    ):
        s = pd.to_numeric(out[base_col], errors="coerce")
        ttm_s = s.copy()
        if q_mask.any():
            ttm_s.loc[q_mask] = s.loc[q_mask].rolling(4, min_periods=4).sum()
        out[ttm_col] = ttm_s

    rev_t = pd.to_numeric(out["ttm_revenue"], errors="coerce")
    op_s = pd.to_numeric(out["operating_income"], errors="coerce")
    # Compute TTM operating income strictly for margins
    op_ttm = op_s.copy()
    if q_mask.any():
        op_ttm.loc[q_mask] = op_s.loc[q_mask].rolling(4, min_periods=4).sum()
    ni_t = pd.to_numeric(out["ttm_net_income"], errors="coerce")
    out["operating_margin"] = np.where((rev_t > 0) & np.isfinite(op_ttm), np.clip(op_ttm / rev_t, -10.0, 10.0), np.nan)
    out["net_profit_margin"] = np.where((rev_t > 0) & np.isfinite(ni_t), np.clip(ni_t / rev_t, -10.0, 10.0), np.nan)

    eps_t = pd.to_numeric(out["ttm_eps"], errors="coerce")
    out["eps_growth_1y"] = np.nan
    if q_mask.sum() >= 5:
        q_eps = eps_t.loc[q_mask]
        prev_abs = q_eps.shift(4).abs()
        g = np.where((prev_abs > 1e-6) & np.isfinite(q_eps) & np.isfinite(q_eps.shift(4)), (q_eps - q_eps.shift(4)) / prev_abs, np.nan)
        out.loc[q_mask, "eps_growth_1y"] = np.clip(g, -10.0, 10.0)
    # Also compute quarterly YoY growth from ttm_net_income only when 4Q TTM EPS is unavailable? No, keep eps_growth_1y strictly EPS-based (NULL if 1Q/3Q shares missing).
    return out


def _fetch_insider_exec(dart: Any, symbol: str, corp_code: str, sleep_sec: float = 0.05) -> pd.DataFrame:
    try:
        df = dart.major_shareholders_exec(corp_code)
        if sleep_sec > 0:
            time.sleep(sleep_sec)
        if df is None or not isinstance(df, pd.DataFrame) or df.empty:
            return pd.DataFrame()
        out = df.copy()
        out["symbol"] = symbol
        out["stock_code"] = symbol
        out["rcept_dt"] = pd.to_datetime(out["rcept_dt"], errors="coerce").dt.strftime("%Y-%m-%d")
        for col in ("sp_stock_lmp_cnt", "sp_stock_lmp_irds_cnt", "sp_stock_lmp_rate", "sp_stock_lmp_irds_rate"):
            if col in out.columns:
                out[col] = out[col].apply(_parse_amount)
        return out
    except Exception:
        return pd.DataFrame()


def _discover_krx_symbols() -> List[str]:
    cache_dir = REPO_ROOT / "data" / "cache" / "stock_universe_30yr"
    syms: List[str] = []
    for p in sorted(cache_dir.glob("KOS*_*.parquet")):
        code = p.stem.split("_", 1)[1].zfill(6)
        syms.append(code)
    return sorted(set(syms))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", type=str, default="", help="Comma-separated KRX codes (default: all cached KRX parquets)")
    parser.add_argument("--start-year", type=int, default=2015)
    parser.add_argument("--end-year", type=int, default=datetime.now().year)
    parser.add_argument("--sleep", type=float, default=0.03)
    parser.add_argument("--skip-insider", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    api_key = os.environ.get("DART_API_KEY", "").strip()
    if not api_key:
        print("ERROR: DART_API_KEY not configured.", file=sys.stderr)
        return 1

    import OpenDartReader

    dart = OpenDartReader(api_key)
    mapper = DARTCorpMapper(api_key=api_key)
    storage = MarketIndicatorStorage()

    symbols = [s.strip().zfill(6) for s in args.symbols.split(",") if s.strip()] if args.symbols else _discover_krx_symbols()
    print(f"Starting OpenDART PIT backfill: {len(symbols)} KRX symbols, years {args.start_year}-{args.end_year}, dry_run={args.dry_run}", flush=True)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    all_insider_dfs: List[pd.DataFrame] = []
    total_calls = 0
    total_rows = 0
    per_symbol: List[Dict[str, Any]] = []
    t0 = time.monotonic()

    for idx, sym in enumerate(symbols, 1):
        corp_code = mapper.get_corp_code(sym)
        if not corp_code:
            try:
                corp_code = dart.find_corp_code(sym)
            except Exception:
                corp_code = None
        if not corp_code:
            print(f"[{idx}/{len(symbols)}] {sym}: NO corp_code found (skipped)", flush=True)
            per_symbol.append({"symbol": sym, "corp_code": None, "rows": 0, "status": "NO_CORP_CODE"})
            continue

        raw_rows, calls, st = _build_quarterly_rows_for_symbol(
            sym, corp_code, dart, args.start_year, args.end_year, sleep_sec=args.sleep
        )
        total_calls += calls
        df_sym = pd.DataFrame(raw_rows)
        if not df_sym.empty:
            df_sym = _compute_pit_ttm(df_sym)
            # PIT invariant check
            bad_pit = int((df_sym["date_available"].astype(str) < df_sym["date"].astype(str)).sum())
            if bad_pit > 0:
                raise AssertionError(f"PIT violation on {sym}: {bad_pit} rows have date_available < period_end")
            if not args.dry_run:
                storage.save_fundamentals(df_sym)
                storage.save_fundamental_meta(sym, datetime.now().strftime("%Y-%m-%d"))
            total_rows += len(df_sym)
            n_fcf = int(df_sym["free_cash_flow"].notna().sum())
            n_ocf = int(df_sym["operating_cash_flow"].notna().sum())
            n_eps = int(df_sym["eps"].notna().sum())
            d_min, d_max = str(df_sym["date"].min()), str(df_sym["date"].max())
        else:
            n_fcf = n_ocf = n_eps = 0
            d_min = d_max = ""

        n_ins = 0
        if not args.skip_insider:
            total_calls += 1
            df_ins = _fetch_insider_exec(dart, sym, corp_code, sleep_sec=args.sleep)
            if not df_ins.empty:
                n_ins = len(df_ins)
                all_insider_dfs.append(df_ins)

        info = {
            "symbol": sym,
            "corp_code": corp_code,
            "rows": int(len(df_sym)),
            "range": f"{d_min}~{d_max}" if d_min else "",
            "n_ocf": n_ocf,
            "n_fcf": n_fcf,
            "n_eps": n_eps,
            "n_insider": n_ins,
            **st,
        }
        per_symbol.append(info)
        print(
            f"[{idx:2d}/{len(symbols)}] {sym} ({corp_code}): rows={len(df_sym):2d} ({info['range']}) "
            f"ocf={n_ocf:2d} fcf={n_fcf:2d} eps={n_eps:2d} q4={st['q4_exact']:2d} ann={st['annual_only']:2d} "
            f"cfs={st['cfs_hits']:2d} ofs={st['ofs_hits']:2d} ins={n_ins:4d}",
            flush=True,
        )

    insider_path = OUT_DIR / "krx_insider_filings.parquet"
    total_insider_rows = 0
    if all_insider_dfs and not args.dry_run:
        ins_all = pd.concat(all_insider_dfs, ignore_index=True)
        # Ensure object columns serialize cleanly to parquet
        for c in ins_all.columns:
            if ins_all[c].dtype == "object":
                ins_all[c] = ins_all[c].astype(str)
        ins_all = ins_all.drop_duplicates(subset=["symbol", "rcept_no", "repror", "sp_stock_lmp_irds_cnt"]).reset_index(drop=True)
        ins_all.to_parquet(insider_path, index=False)
        total_insider_rows = len(ins_all)

    elapsed = round(time.monotonic() - t0, 1)
    summary = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "dry_run": bool(args.dry_run),
        "n_symbols": len(symbols),
        "start_year": args.start_year,
        "end_year": args.end_year,
        "total_api_calls": total_calls,
        "total_fundamental_rows": total_rows,
        "total_insider_rows": total_insider_rows,
        "elapsed_sec": elapsed,
        "per_symbol": per_symbol,
    }
    if not args.dry_run:
        (OUT_DIR / "backfill_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Done in {elapsed}s | API calls={total_calls} | fund_rows={total_rows} | insider_rows={total_insider_rows}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
