"""V16 Real-Instrument Data Recovery (ETF Proxies, Spot FX, Delisted OHLCV Probes, KR Check).

Non-destructive: writes ONLY under `scratch/return_improvement_v16/recovered_data/`.
Never fabricates missing bars or backfills pre-inception ETF prices.
"""
from __future__ import annotations

import hashlib
import json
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

from scripts.research_return_improvement.instrument_map import INDEX_TO_DOCUMENTED_ETF_PROXY  # noqa: E402

OUT_ROOT = ROOT / "scratch" / "return_improvement_v16" / "recovered_data"
UA = "Mozilla/5.0 (compatible; stock-quant-research/1.0)"
P1 = 820454400   # 1996-01-01T00:00:00Z
P2 = 1798761600  # 2027-01-01T00:00:00Z (clamped to latest available real bar)

TARGET_FX_PAIRS: Tuple[Tuple[str, str, str], ...] = (
    # (ccy, direct_krw_ticker, usd_cross_ticker)
    ("TWD", "TWDKRW=X", "TWD=X"),
    ("SGD", "SGDKRW=X", "SGD=X"),
    ("CNY", "CNYKRW=X", "CNY=X"),
    ("CAD", "CADKRW=X", "CAD=X"),
    ("BRL", "BRLKRW=X", "BRL=X"),
    ("USD", "KRW=X", "KRW=X"),
    ("JPY", "JPYKRW=X", "JPY=X"),
)

EVAL_DELISTED_11: Tuple[Tuple[str, str, str], ...] = (
    ("NEW", "US", "NEW"),
    ("BSC", "US", "BSC"),
    ("CC", "US", "CC"),
    ("LEH", "US", "LEH"),
    ("WB", "US", "WB"),
    ("WM", "US", "WM"),
    ("TMA", "US", "TMA"),
    ("BBI", "US", "BBI"),
    ("GTAT", "US", "GTAT"),
    ("038530", "KRX", "038530.KQ"),
    ("001720", "KRX", "001720.KS"),
)

OTHER_DELISTED_15: Tuple[Tuple[str, str], ...] = (
    ("CMRC", "CMRC"),
    ("ETYS", "ETYS"),
    ("IPET", "IPET"),
    ("ENE", "ENE"),
    ("WCOM", "WCOM"),
    ("WBVN", "WBVN"),
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _fetch_yahoo_chart(ticker: str, p1: int = P1, p2: int = P2) -> Tuple[Optional[pd.DataFrame], Dict[str, Any]]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?period1={p1}&period2={p2}&interval=1d&events=div,splits"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    fetched_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read()
        data = json.loads(raw.decode("utf-8"))
        chart = data.get("chart") or {}
        err = chart.get("error")
        if err:
            return None, {"ticker": ticker, "status": "ERROR", "detail": str(err), "fetched_at_utc": fetched_utc}
        res_list = chart.get("result") or []
        if not res_list:
            return None, {"ticker": ticker, "status": "EMPTY", "detail": "no result", "fetched_at_utc": fetched_utc}
        res = res_list[0]
        meta = res.get("meta") or {}
        ts_list = res.get("timestamp") or []
        ind = (res.get("indicators") or {}).get("quote") or [{}]
        q = ind[0] if ind else {}
        adj_list = ((res.get("indicators") or {}).get("adjclose") or [{}])
        adj = adj_list[0].get("adjclose") if adj_list else None
        if not ts_list:
            return None, {"ticker": ticker, "status": "EMPTY_TIMESTAMPS", "currency": meta.get("currency"), "fetched_at_utc": fetched_utc}
        dates = pd.to_datetime(ts_list, unit="s", utc=True).tz_convert(None).normalize()
        df = pd.DataFrame({
            "date": dates,
            "open": q.get("open"),
            "high": q.get("high"),
            "low": q.get("low"),
            "close": q.get("close"),
            "adj_close": adj if adj is not None else q.get("close"),
            "volume": q.get("volume"),
        })
        df = df.dropna(subset=["close"])
        df = df[df["close"] > 0]
        # Deduplicate keeping last bar per calendar date
        df = df.sort_values("date").drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
        if df.empty:
            return None, {"ticker": ticker, "status": "NO_VALID_CLOSES", "fetched_at_utc": fetched_utc}
        info = {
            "ticker": ticker,
            "status": "OK",
            "rows": int(len(df)),
            "first_date": str(df["date"].iloc[0].date()),
            "last_date": str(df["date"].iloc[-1].date()),
            "currency": meta.get("currency"),
            "exchange": meta.get("exchangeName"),
            "instrument_type": meta.get("instrumentType"),
            "timezone": meta.get("exchangeTimezoneName"),
            "fetched_at_utc": fetched_utc,
        }
        return df, info
    except urllib.error.HTTPError as exc:
        return None, {"ticker": ticker, "status": f"HTTP_{exc.code}", "detail": str(exc.reason), "fetched_at_utc": fetched_utc}
    except Exception as exc:
        return None, {"ticker": ticker, "status": f"ERR_{type(exc).__name__}", "detail": str(exc), "fetched_at_utc": fetched_utc}


def main() -> None:
    t0 = time.time()
    etf_dir = OUT_ROOT / "etfs"
    fx_dir = OUT_ROOT / "fx"
    del_dir = OUT_ROOT / "delisted_probe"
    for d in (etf_dir, fx_dir, del_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 1. All unique documented ETF proxies (17 unique tickers covering all 18 RAW_INDEX_SIGNALS)
    etf_rows: List[Dict[str, Any]] = []
    seen_etf: set[str] = set()
    print("[1/3] Recovering documented equity ETF proxies...", flush=True)
    for sig_id, ticker in sorted(INDEX_TO_DOCUMENTED_ETF_PROXY.items()):
        if ticker in seen_etf:
            etf_rows.append({"signal_asset_id": sig_id, "ticker": ticker, "status": "SHARED_WITH_ANOTHER_SIGNAL"})
            continue
        seen_etf.add(ticker)
        df, info = _fetch_yahoo_chart(ticker)
        info["signal_asset_id"] = sig_id
        if df is not None:
            safe_fn = ticker.replace(".", "_").replace("=", "_")
            out_p = etf_dir / f"{safe_fn}.parquet"
            df.to_parquet(out_p, index=False)
            info["path"] = str(out_p.relative_to(ROOT)).replace("\\", "/")
            info["sha256"] = _sha256_file(out_p)
            print(f"  OK {sig_id:15s} -> {ticker:10s} | {info['rows']:5d} rows | {info['first_date']}..{info['last_date']} | {info['currency']}", flush=True)
        else:
            print(f"  FAIL {sig_id:15s} -> {ticker:10s} | {info['status']} ({info.get('detail','')})", flush=True)
        etf_rows.append(info)
        time.sleep(0.15)

    # 2. Spot FX direct KRW pairs + USD cross pairs for cross-check
    fx_rows: List[Dict[str, Any]] = []
    fx_frames: Dict[str, pd.DataFrame] = {}
    print("[2/3] Recovering spot FX (direct XXXKRW=X + USD cross verification)...", flush=True)
    for ccy, direct_tk, usd_tk in TARGET_FX_PAIRS:
        for role, tk in (("direct_krw", direct_tk), ("usd_cross", usd_tk)):
            if tk in fx_frames:
                continue
            df, info = _fetch_yahoo_chart(tk)
            info["currency"] = ccy
            info["role"] = role
            if df is not None:
                safe_fn = tk.replace("=", "_").replace(".", "_")
                out_p = fx_dir / f"{safe_fn}.parquet"
                df.to_parquet(out_p, index=False)
                info["path"] = str(out_p.relative_to(ROOT)).replace("\\", "/")
                info["sha256"] = _sha256_file(out_p)
                fx_frames[tk] = df
                print(f"  OK {ccy} {role:10s} {tk:10s} | {info['rows']:5d} rows | {info['first_date']}..{info['last_date']}", flush=True)
            else:
                print(f"  FAIL {ccy} {role:10s} {tk:10s} | {info['status']}", flush=True)
            fx_rows.append(info)
            time.sleep(0.15)

    # Cross-check direct XXXKRW vs (USDKRW / USDXXX) on overlapping 2020-2026 bars
    fx_xcheck: List[Dict[str, Any]] = []
    usdkrw = fx_frames.get("KRW=X")
    if usdkrw is not None:
        uk = usdkrw.set_index("date")["close"].rename("usdkrw")
        for ccy, direct_tk, usd_tk in TARGET_FX_PAIRS:
            if ccy == "USD":
                continue
            d_df = fx_frames.get(direct_tk)
            u_df = fx_frames.get(usd_tk)
            if d_df is not None and u_df is not None:
                merged = pd.concat([
                    d_df.set_index("date")["close"].rename("direct"),
                    uk,
                    u_df.set_index("date")["close"].rename("usdxxx"),
                ], axis=1).dropna()
                merged = merged[merged.index >= "2015-01-01"]
                if len(merged):
                    implied = merged["usdkrw"] / merged["usdxxx"]
                    rel = (merged["direct"] / implied - 1.0).abs()
                    fx_xcheck.append({
                        "ccy": ccy,
                        "overlap_rows": int(len(merged)),
                        "median_rel_diff_bps": round(float(rel.median() * 10_000.0), 2),
                        "p99_rel_diff_bps": round(float(rel.quantile(0.99) * 10_000.0), 2),
                        "direct_last_date": str(d_df["date"].iloc[-1].date()),
                        "direct_last_close": round(float(d_df["close"].iloc[-1]), 4),
                        "implied_last_close": round(float(implied.iloc[-1]), 4),
                    })
                    print(f"  XCHECK {ccy}: overlap={len(merged)}, med_diff={fx_xcheck[-1]['median_rel_diff_bps']}bp, p99={fx_xcheck[-1]['p99_rel_diff_bps']}bp", flush=True)

    # 3. Probe delisted OHLCV availability (honestly record Yahoo/KRX availability)
    del_rows: List[Dict[str, Any]] = []
    print("[3/3] Probing delisted stocks OHLCV availability (no fabrication)...", flush=True)
    for sym, mkt, tk in list(EVAL_DELISTED_11) + [(s, "US", t) for s, t in OTHER_DELISTED_15]:
        df, info = _fetch_yahoo_chart(tk)
        info["symbol"] = sym
        info["market"] = mkt
        info["bucket"] = "EVAL_11" if any(sym == e[0] for e in EVAL_DELISTED_11) else "OTHER_US"
        if df is not None:
            safe_fn = tk.replace(".", "_")
            out_p = del_dir / f"{safe_fn}.parquet"
            df.to_parquet(out_p, index=False)
            info["path"] = str(out_p.relative_to(ROOT)).replace("\\", "/")
            info["sha256"] = _sha256_file(out_p)
            print(f"  HIT {info['bucket']:8s} {sym:8s} ({tk:10s}) | {info['rows']:5d} rows | {info['first_date']}..{info['last_date']} | last={df['close'].iloc[-1]:.2f}", flush=True)
        else:
            print(f"  MISS {info['bucket']:8s} {sym:8s} ({tk:10s}) | {info['status']}", flush=True)
        del_rows.append(info)
        time.sleep(0.15)

    # Check FinanceDataReader quickly for the 2 KR delisted stocks (001720, 038530) + pykrx sample fundamental check
    fdr_kr_checks: Dict[str, Any] = {}
    try:
        import FinanceDataReader as fdr
        for code in ("001720", "038530"):
            try:
                kdf = fdr.DataReader(code, "1996-01-01", "2026-08-31")
                if kdf is not None and not kdf.empty:
                    fdr_kr_checks[code] = {"status": "OK", "rows": int(len(kdf)), "first": str(kdf.index[0].date()), "last": str(kdf.index[-1].date()), "last_close": float(kdf["Close"].iloc[-1])}
                    kdf.to_parquet(del_dir / f"fdr_{code}.parquet")
                    print(f"  FDR HIT {code}: {fdr_kr_checks[code]}", flush=True)
                else:
                    fdr_kr_checks[code] = {"status": "EMPTY"}
            except Exception as exc:
                fdr_kr_checks[code] = {"status": f"ERR_{type(exc).__name__}", "detail": str(exc)[:120]}
    except Exception as exc:
        fdr_kr_checks["import_error"] = str(exc)

    pykrx_check: Dict[str, Any] = {}
    try:
        from pykrx import stock as krx_stock
        sample_df = krx_stock.get_market_fundamental_by_date("20200102", "20200110", "005930")
        sample_2006 = krx_stock.get_market_fundamental_by_date("20060102", "20060110", "005930")
        pykrx_check = {
            "2020_rows": int(len(sample_df)) if sample_df is not None else 0,
            "2020_cols": list(sample_df.columns) if sample_df is not None and not sample_df.empty else [],
            "2006_rows": int(len(sample_2006)) if sample_2006 is not None else 0,
            "has_filing_date": False,
        }
        print(f"  PYKRX check: {pykrx_check}", flush=True)
    except Exception as exc:
        pykrx_check = {"status": f"ERR_{type(exc).__name__}", "detail": str(exc)[:150], "has_filing_date": False}
        print(f"  PYKRX err: {pykrx_check}", flush=True)

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "elapsed_sec": round(time.time() - t0, 1),
        "etf_ok": sum(1 for r in etf_rows if r.get("status") == "OK"),
        "etf_total_unique": len(seen_etf),
        "etf_rows": etf_rows,
        "fx_rows": fx_rows,
        "fx_xcheck": fx_xcheck,
        "delisted_rows": del_rows,
        "fdr_kr_checks": fdr_kr_checks,
        "pykrx_check": pykrx_check,
    }
    (OUT_ROOT / "market_data_recovery_manifest.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[DONE] Recovered {summary['etf_ok']}/{summary['etf_total_unique']} ETFs, {sum(1 for r in fx_rows if r['status']=='OK')}/{len(fx_rows)} FX series in {summary['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
