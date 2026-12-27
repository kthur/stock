#!/usr/bin/env python3
"""
scripts/probe_global_20c_coverage.py — Stage 1 Free Data Coverage Inventory

Probes actual obtainable time-series ranges from free sources (FRED public CSV,
yfinance ETFs/indices/FX, and local parquet cache) for:
  1. ~20-country Global Sovereign Bonds (DM + EM local currency & USD)
  2. ~20-country Individual Equity Indices
  3. Major & EM Currencies (spot FX + 3M short rates for FX carry & trend)

Outputs JSON inventory to benchmarks/global_20c_data_coverage.json.
"""

from __future__ import annotations

import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import yfinance as yf

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_JSON = REPO_ROOT / "benchmarks" / "global_20c_data_coverage.json"

# 1. FRED OECD 10Y sovereign yields & 3M interbank/short rates + daily rates
FRED_10Y_SERIES: Dict[str, str] = {
    "US": "DGS10",
    "US_M": "IRLTLT01USM156N",
    "DE": "IRLTLT01DEM156N",
    "GB": "IRLTLT01GBM156N",
    "JP": "IRLTLT01JPM156N",
    "FR": "IRLTLT01FRM156N",
    "IT": "IRLTLT01ITM156N",
    "ES": "IRLTLT01ESM156N",
    "NL": "IRLTLT01NLM156N",
    "CH": "IRLTLT01CHM156N",
    "SE": "IRLTLT01SEM156N",
    "NO": "IRLTLT01NOM156N",
    "CA": "IRLTLT01CAM156N",
    "AU": "IRLTLT01AUM156N",
    "NZ": "IRLTLT01NZM156N",
    "KR": "IRLTLT01KRM156N",
    "PL": "IRLTLT01PLM156N",
    "HU": "IRLTLT01HUM156N",
    "MX": "IRLTLT01MXM156N",
    "ZA": "IRLTLT01ZAM156N",
    "BR": "IRLTLT01BRM156N",
    "IN": "INDIRLTLT01STM",
    "CL": "IRLTLT01CLM156N",
    "CO": "IRLTLT01COM156N",
    "CZ": "IRLTLT01CZM156N",
    "AT": "IRLTLT01ATM156N",
    "BE": "IRLTLT01BEM156N",
    "DK": "IRLTLT01DKM156N",
    "FI": "IRLTLT01FIM156N",
    "PT": "IRLTLT01PTM156N",
    "IE": "IRLTLT01IEM156N",
    "GR": "IRLTLT01GRM156N",
    "IL": "IRLTLT01ILM156N",
    "SK": "IRLTLT01SKM156N",
    "SI": "IRLTLT01SIM156N",
}

FRED_3M_SERIES: Dict[str, str] = {
    "USD_D": "DTB3",
    "USD": "IR3TIB01USM156N",
    "EUR": "IR3TIB01EZM156N",
    "DEM": "IR3TIB01DEM156N",
    "GBP": "IR3TIB01GBM156N",
    "JPY": "IR3TIB01JPM156N",
    "CHF": "IR3TIB01CHM156N",
    "CAD": "IR3TIB01CAM156N",
    "AUD": "IR3TIB01AUM156N",
    "NZD": "IR3TIB01NZM156N",
    "SEK": "IR3TIB01SEM156N",
    "NOK": "IR3TIB01NOM156N",
    "KRW": "IR3TIB01KRM156N",
    "CNY": "IR3TIB01CNM156N",
    "INR": "IR3TIB01INM156N",
    "BRL": "IR3TIB01BRM156N",
    "MXN": "IR3TIB01MXM156N",
    "ZAR": "IR3TIB01ZAM156N",
    "PLN": "IR3TIB01PLM156N",
    "SGD": "IR3TIB01SGM156N",
    "HKD": "IR3TIB01HKM156N",
    "TWD": "IR3TIB01TWM156N",
    "IDR": "IR3TIB01IDM156N",
    "CLP": "IR3TIB01CLM156N",
    "CZK": "IR3TIB01CZM156N",
    "HUF": "IR3TIB01HUM156N",
    "DKK": "IR3TIB01DKM156N",
}

# Also probe BIS/OECD central bank policy rates for EM/currencies missing 3M interbank
FRED_CB_POLICY: Dict[str, str] = {
    "USD": "IRSTCI01USM156N",
    "BRA": "IRSTCI01BRM156N",
    "IND": "IRSTCI01INM156N",
    "CHN": "IRSTCI01CNM156N",
    "IDN": "IRSTCI01IDM156N",
    "ZAF": "IRSTCI01ZAM156N",
    "MEX": "IRSTCI01MXM156N",
    "KOR": "IRSTCI01KRM156N",
    "POL": "IRSTCI01PLM156N",
    "SGP": "IRSTCI01SGM156N",
    "CBR_BR": "CBPMRBRM",
    "BIS_BR": "CBPBRM",
}

# 2. Sovereign Bond ETFs / Futures / Mutual Funds on yfinance
YF_BOND_ETFS: Dict[str, str] = {
    "BWX_INTL_TREAS": "BWX",
    "IGOV_INTL_TREAS": "IGOV",
    "BNDX_INTL_AGG": "BNDX",
    "EMLC_EM_LOCAL": "EMLC",
    "LEMB_EM_LOCAL": "LEMB",
    "EMB_EM_USD": "EMB",
    "VWOB_EM_USD": "VWOB",
    "DE_BUND_ETF": "IBGL.L",
    "DE_BUND_EXHA": "EXHA.DE",
    "DE_BUND_RX": "IS0L.DE",
    "DE_BUND_SGLD": "SYBB.DE",
    "UK_GILT_IGLT": "IGLT.L",
    "UK_GILT_VGOV": "VGOV.L",
    "FR_OAT_X1G": "X1G.DE",
    "FR_OAT_FR10": "CB3.PA",
    "EU_GOV_IBGL": "IBGL.AS",
    "EU_GOV_SEGA": "SEGA.L",
    "JP_JGB_2510": "2510.T",
    "JP_JGB_2561": "2561.T",
    "JP_JGB_1677": "1677.T",
    "AU_GOV_VGB": "VGB.AX",
    "AU_GOV_IAF": "IAF.AX",
    "AU_GOV_AGVT": "AGVT.AX",
    "CA_GOV_XBB": "XBB.TO",
    "CA_GOV_XLB": "XLB.TO",
    "CA_GOV_ZFL": "ZFL.TO",
    "CH_GOV_CSBGC0": "CSBGC0.SW",
    "CH_GOV_CSBGC7": "CSBGC7.SW",
    "KR_KTB10Y_148070": "148070.KS",
    "KR_KTB3Y_114260": "114260.KS",
    "CN_GOV_CBON": "CBON",
    "CN_GOV_2829": "2829.HK",
    "SG_GOV_A35": "A35.SI",
    "IN_GOV_GILT": "LTGILTBEES.NS",
    "MX_GOV_M10": "CORPTRAC.MX",
    "BR_GOV_IMAB11": "IMAB11.SA",
    "ZA_GOV_GOVI": "GOVI.JO",
    "NZ_GOV_NZB": "NZB.NZ",
    "FGBL_BUND_FUT": "FGBL=F",
    "CGB_CA_FUT": "CGB=F",
    "JGB_FUT": "JGB=F",
}

# 3. Individual Country Equity Indices on yfinance (target: 20+ countries)
YF_EQUITY_INDICES: Dict[str, List[str]] = {
    "US_SP500": ["^GSPC"],
    "DE_DAX": ["^GDAXI"],
    "GB_FTSE100": ["^FTSE"],
    "FR_CAC40": ["^FCHI"],
    "CH_SMI": ["^SSMI"],
    "NL_AEX": ["^AEX"],
    "IT_FTSEMIB": ["FTSEMIB.MI", "EWI"],
    "ES_IBEX35": ["^IBEX"],
    "SE_OMXS30": ["^OMX"],
    "JP_N225": ["^N225"],
    "KR_KOSPI": ["^KS11"],
    "CA_TSX": ["^GSPTSE"],
    "AU_ASX200": ["^AXJO"],
    "NZ_NZX50": ["^NZ50"],
    "SG_STI": ["^STI"],
    "HK_HSI": ["^HSI"],
    "TW_TAIEX": ["^TWII"],
    "CN_SSE": ["000001.SS"],
    "IN_BSESN": ["^BSESN"],
    "BR_BVSP": ["^BVSP"],
    "MX_IPC": ["^MXX"],
    "ZA_J203": ["^J203.JO", "EZA"],
    "ID_JKSE": ["^JKSE"],
    "MY_KLSE": ["^KLSE"],
    "TH_SET": ["^SET.BK"],
    "PL_WIG20": ["EPOL", "^WIG20"],
    "TR_XU100": ["XU100.IS", "TUR"],
}

# 4. FX Pairs on yfinance (especially currencies NOT yet in fx_rates_30yr.parquet)
YF_FX_PAIRS: Dict[str, str] = {
    "EUR": "EURUSD=X",
    "JPY": "USDJPY=X",
    "GBP": "GBPUSD=X",
    "CHF": "USDCHF=X",
    "CAD": "USDCAD=X",
    "AUD": "AUDUSD=X",
    "NZD": "NZDUSD=X",
    "SEK": "USDSEK=X",
    "NOK": "USDNOK=X",
    "KRW": "USDKRW=X",
    "CNY": "USDCNY=X",
    "HKD": "USDHKD=X",
    "TWD": "USDTWD=X",
    "SGD": "USDSGD=X",
    "INR": "USDINR=X",
    "BRL": "USDBRL=X",
    "MXN": "USDMXN=X",
    "ZAR": "USDZAR=X",
    "PLN": "USDPLN=X",
    "IDR": "USDIDR=X",
    "THB": "USDTHB=X",
    "MYR": "USDMYR=X",
    "TRY": "USDTRY=X",
}


FRED_RAW_DIR = REPO_ROOT / "data" / "cache" / "global_20c" / "fred_raw"


def probe_fred(label: str, sid: str) -> Tuple[str, Dict[str, Any]]:
    FRED_RAW_DIR.mkdir(parents=True, exist_ok=True)
    cache_csv = FRED_RAW_DIR / f"{sid}.csv"
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
    raw = ""
    if cache_csv.exists() and cache_csv.stat().st_size > 20:
        raw = cache_csv.read_text(encoding="utf-8", errors="ignore")
    else:
        for attempt in range(2):
            try:
                proc = subprocess.run(
                    ["curl.exe", "-sS", "-L", "--max-time", "15", url],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                if proc.returncode != 0:
                    if attempt == 0:
                        time.sleep(0.4)
                        continue
                    return label, {"series_id": sid, "ok": False, "error": (proc.stderr or f"rc={proc.returncode}")[:120]}
                cand = proc.stdout or ""
                if cand.startswith("observation_date,") or cand.startswith("DATE,"):
                    raw = cand
                    cache_csv.write_text(raw, encoding="utf-8")
                    break
                return label, {"series_id": sid, "ok": False, "error": cand[:80].replace("\n", " ")}
            except Exception as exc:
                if attempt == 0:
                    time.sleep(0.4)
                    continue
                return label, {"series_id": sid, "ok": False, "error": str(exc)[:120]}
    if not raw:
        return label, {"series_id": sid, "ok": False, "error": "empty"}
    rows = []
    for line in raw.splitlines()[1:]:
        parts = line.split(",")
        if len(parts) == 2 and parts[1] not in ("", "."):
            rows.append(parts[0])
    if not rows:
        return label, {"series_id": sid, "ok": False, "obs": 0}
    return label, {
        "series_id": sid,
        "ok": True,
        "obs": len(rows),
        "start": rows[0],
        "end": rows[-1],
    }


def probe_yf(label: str, ticker: str, start: str = "1996-01-01", end: str = "2026-09-01") -> Tuple[str, Dict[str, Any]]:
    try:
        h = yf.Ticker(ticker).history(start=start, end=end, auto_adjust=True)
        if h is None or h.empty:
            return label, {"ticker": ticker, "ok": False, "obs": 0}
        idx = pd.to_datetime(h.index).tz_localize(None)
        return label, {
            "ticker": ticker,
            "ok": True,
            "obs": int(len(h)),
            "start": idx.min().strftime("%Y-%m-%d"),
            "end": idx.max().strftime("%Y-%m-%d"),
        }
    except Exception as exc:
        return label, {"ticker": ticker, "ok": False, "error": str(exc)[:120]}


def probe_yf_list(label: str, tickers: List[str]) -> Tuple[str, Dict[str, Any]]:
    attempts = []
    for tk in tickers:
        _, info = probe_yf(label, tk)
        attempts.append(info)
        if info.get("ok") and info.get("obs", 0) > 100:
            return label, {**info, "attempts": attempts}
    return label, {"ok": False, "attempts": attempts}


def main() -> int:
    import sys
    fred_only = "--fred-only" in sys.argv
    existing: Dict[str, Any] = {}
    if fred_only and OUT_JSON.exists():
        existing = json.loads(OUT_JSON.read_text(encoding="utf-8"))

    print("Probing FRED 10Y yields...", flush=True)
    fred_10y: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(probe_fred, k, v) for k, v in FRED_10Y_SERIES.items()]
        for f in as_completed(futs):
            k, res = f.result()
            fred_10y[k] = res
    ok_10y = sum(1 for v in fred_10y.values() if v.get("ok"))
    print(f"  FRED 10Y OK: {ok_10y}/{len(fred_10y)}", flush=True)

    print("Probing FRED 3M short rates...", flush=True)
    fred_3m: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(probe_fred, k, v) for k, v in FRED_3M_SERIES.items()]
        for f in as_completed(futs):
            k, res = f.result()
            fred_3m[k] = res
    ok_3m = sum(1 for v in fred_3m.values() if v.get("ok"))
    print(f"  FRED 3M OK: {ok_3m}/{len(fred_3m)}", flush=True)

    print("Probing FRED CB policy / short rates...", flush=True)
    fred_cb: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(probe_fred, k, v) for k, v in FRED_CB_POLICY.items()]
        for f in as_completed(futs):
            k, res = f.result()
            fred_cb[k] = res
    print(f"  FRED CB OK: {sum(1 for v in fred_cb.values() if v.get('ok'))}/{len(fred_cb)}", flush=True)

    if fred_only and existing:
        yf_bonds = existing.get("yf_bond_etfs", {})
        yf_eq = existing.get("yf_equity_indices", {})
        yf_fx = existing.get("yf_fx_spots", {})
    else:
        print("Probing yfinance Sovereign Bond ETFs/Futures...", flush=True)
        yf_bonds = {}
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(probe_yf, k, v) for k, v in YF_BOND_ETFS.items()]
            for f in as_completed(futs):
                k, res = f.result()
                yf_bonds[k] = res
        print(f"  YF Bonds OK: {sum(1 for v in yf_bonds.values() if v.get('ok'))}/{len(yf_bonds)}", flush=True)

        print("Probing yfinance Equity Country Indices...", flush=True)
        yf_eq = {}
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(probe_yf_list, k, v) for k, v in YF_EQUITY_INDICES.items()]
            for f in as_completed(futs):
                k, res = f.result()
                yf_eq[k] = res
        print(f"  YF Equity OK: {sum(1 for v in yf_eq.values() if v.get('ok'))}/{len(yf_eq)}", flush=True)

        print("Probing yfinance FX spot pairs...", flush=True)
        yf_fx = {}
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(probe_yf, k, v) for k, v in YF_FX_PAIRS.items()]
            for f in as_completed(futs):
                k, res = f.result()
                yf_fx[k] = res
        print(f"  YF FX OK: {sum(1 for v in yf_fx.values() if v.get('ok'))}/{len(yf_fx)}", flush=True)

    out = {
        "fred_10y": dict(sorted(fred_10y.items())),
        "fred_3m": dict(sorted(fred_3m.items())),
        "fred_cb_policy": dict(sorted(fred_cb.items())),
        "yf_bond_etfs": dict(sorted(yf_bonds.items())),
        "yf_equity_indices": dict(sorted(yf_eq.items())),
        "yf_fx_spots": dict(sorted(yf_fx.items())),
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"Saved coverage inventory to {OUT_JSON}", flush=True)

    # Print concise summary tables
    print("\n--- FRED 10Y ---")
    for k, v in out["fred_10y"].items():
        if v.get("ok"):
            print(f"  {k:<6} {v['series_id']:<18} {v['start']} -> {v['end']} ({v['obs']})")
    print("\n--- FRED 3M ---")
    for k, v in out["fred_3m"].items():
        if v.get("ok"):
            print(f"  {k:<6} {v['series_id']:<18} {v['start']} -> {v['end']} ({v['obs']})")
    print("\n--- FRED CB ---")
    for k, v in out["fred_cb_policy"].items():
        if v.get("ok"):
            print(f"  {k:<8} {v['series_id']:<18} {v['start']} -> {v['end']} ({v['obs']})")
    print("\n--- YF BONDS ---")
    for k, v in out["yf_bond_etfs"].items():
        if v.get("ok"):
            print(f"  {k:<18} {v['ticker']:<14} {v['start']} -> {v['end']} ({v['obs']})")
    print("\n--- YF EQUITY ---")
    for k, v in out["yf_equity_indices"].items():
        if v.get("ok"):
            print(f"  {k:<14} {v['ticker']:<12} {v['start']} -> {v['end']} ({v['obs']})")
    print("\n--- YF FX ---")
    for k, v in out["yf_fx_spots"].items():
        if v.get("ok"):
            print(f"  {k:<6} {v['ticker']:<12} {v['start']} -> {v['end']} ({v['obs']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
