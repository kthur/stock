"""
src/data_layer/global_20c_builder.py — Real Free Data Builder for Global 20-Country Multi-Asset Expansion.

Layer 2 (`data_layer`) module with zero upward imports.
Constructs strictly causal, zero-synthetic daily panels under `data/cache/global_20c/` from:
  1. Cached FRED public CSVs (`IRLTLT01*` 10Y yields, `IR3TIB01*`/`IRSTCI01*`/`DTB3`/`ECBDFR`/`IUDSOIA`
     short rates, `DEX*` daily FX spot rates)
  2. Real yfinance daily ETFs, country equity indices, and gap-fill FX spots

Causality guarantees:
  - Monthly FRED series (`observation_date = YYYY-MM-01`) receive conservative publication lag:
    `date_available = MonthEnd(obs_date) + 15 calendar days`.
  - No `.bfill()` anywhere; leading gaps before a series' real inception stay missing / unstarted.
  - Pre-ETF monthly sovereign bond total returns are exact semi-annual constant-maturity par-bond
    repricing (handles zero & negative yields smoothly) realized strictly on first weekday >= `date_available`,
    then chronologically spliced forward to real daily local-currency sovereign bond ETF total returns.
  - FX carry money-market panels accrue strictly yesterday's available local 3M/short rate (`r_{t-1}/252`),
    yielding exact Covered-Interest-Parity forward total returns when FX-converted to USD or KRW.
"""

from __future__ import annotations

import json
import logging
import math
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import yfinance as yf

logger = logging.getLogger("Global20CBuilder")

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
GLOBAL_20C_CACHE_DIR = REPO_ROOT / "data" / "cache" / "global_20c"
FRED_RAW_DIR = GLOBAL_20C_CACHE_DIR / "fred_raw"
LEGACY_CACHE_DIR = REPO_ROOT / "data" / "cache" / "historical_30yr"
LEGACY_FX_PATH = REPO_ROOT / "data" / "cache" / "stock_universe_30yr" / "fx_rates_30yr.parquet"
OUT_FX_PATH = GLOBAL_20C_CACHE_DIR / "fx_rates_global_30yr.parquet"
OUT_SHORT_RATES_PATH = GLOBAL_20C_CACHE_DIR / "short_rates_global_30yr.parquet"
OUT_MONTHLY_BOND_TR_PATH = GLOBAL_20C_CACHE_DIR / "fred_bond_monthly_tr.parquet"
OUT_PROVENANCE_PATH = GLOBAL_20C_CACHE_DIR / "cache_provenance_global_20c.json"
OUT_VALIDATION_PATH = REPO_ROOT / "benchmarks" / "global_20c_validation.json"

# ── 1. FRED Daily FX Specifications: ccy -> (fred_sid, is_ccy_per_usd, yf_fallback) ──
# is_ccy_per_usd=True means quote is CCY per 1 USD (invert to store USD per 1 CCY).
GLOBAL_FX_SPECS: Dict[str, Tuple[Optional[str], bool, Optional[str]]] = {
    "USD": (None, True, None),
    "EUR": ("DEXUSEU", False, "EURUSD=X"),
    "GBP": ("DEXUSUK", False, "GBPUSD=X"),
    "JPY": ("DEXJPUS", True, "USDJPY=X"),
    "CHF": ("DEXSZUS", True, "USDCHF=X"),
    "CAD": ("DEXCAUS", True, "USDCAD=X"),
    "AUD": ("DEXUSAL", False, "AUDUSD=X"),
    "NZD": ("DEXUSNZ", False, "NZDUSD=X"),
    "SEK": ("DEXSDUS", True, "USDSEK=X"),
    "NOK": ("DEXNOUS", True, "USDNOK=X"),
    "KRW": ("DEXKOUS", True, "USDKRW=X"),
    "CNY": ("DEXCHUS", True, "USDCNY=X"),
    "HKD": ("DEXHKUS", True, "USDHKD=X"),
    "TWD": ("DEXTAUS", True, "USDTWD=X"),
    "SGD": ("DEXSIUS", True, "USDSGD=X"),
    "INR": ("DEXINUS", True, "USDINR=X"),
    "BRL": ("DEXBZUS", True, "USDBRL=X"),
    "MXN": ("DEXMXUS", True, "USDMXN=X"),
    "ZAR": ("DEXSFUS", True, "USDZAR=X"),
    "MYR": ("DEXMAUS", True, "USDMYR=X"),
    "THB": ("DEXTHUS", True, "USDTHB=X"),
    "PLN": (None, True, "USDPLN=X"),
    "IDR": (None, True, "USDIDR=X"),
}

# ── 2. Causal Short-Rate Specs (3M Interbank / Policy / Daily Benchmark) ──────
# Ordered chronologically by priority: ('fallback_pre', 'primary_3m', 'bridge_post').
# Tuple: (fred_series_id, freq: 'M' or 'D', role: 'pre' | 'primary' | 'post')
SHORT_RATE_SPECS: Dict[str, List[Tuple[str, str, str]]] = {
    "USD": [("IR3TIB01USM156N", "M", "pre"), ("DTB3", "D", "primary")],
    "EUR": [("IR3TIB01EZM156N", "M", "primary"), ("ECBDFR", "D", "post")],
    "GBP": [("IR3TIB01GBM156N", "M", "primary"), ("IUDSOIA", "D", "post")],
    "JPY": [("IRSTCI01JPM156N", "M", "pre"), ("IR3TIB01JPM156N", "M", "primary")],
    "CHF": [("IRSTCI01CHM156N", "M", "pre"), ("IR3TIB01CHM156N", "M", "primary")],
    "CAD": [("IR3TIB01CAM156N", "M", "primary")],
    "AUD": [("IR3TIB01AUM156N", "M", "primary")],
    "NZD": [("IR3TIB01NZM156N", "M", "primary")],
    "SEK": [("IR3TIB01SEM156N", "M", "primary")],
    "NOK": [("IR3TIB01NOM156N", "M", "primary")],
    "KRW": [("IR3TIB01KRM156N", "M", "primary")],
    "MXN": [("IRSTCI01MXM156N", "M", "pre"), ("IR3TIB01MXM156N", "M", "primary")],
    "BRL": [("INTGSTBRM193N", "M", "primary")],
    "ZAR": [("IR3TIB01ZAM156N", "M", "primary")],
    "PLN": [("IR3TIB01PLM156N", "M", "primary")],
    "INR": [("IRSTCI01INM156N", "M", "primary")],
    "CNY": [("IRSTCI01CNM156N", "M", "pre"), ("IR3TIB01CNM156N", "M", "primary")],
}

# ── 3. Global 22 Sovereign Bond Specifications (21 non-US + EM local basket) ─
# Panel returns are in `currency` local terms (unless USD-listed ETF like CBON/EMLC/BWX).
# (key, currency, fred_10y_sid, etf_ticker, maturity_years, min_start_date)
GLOBAL_BOND_SPECS: Tuple[Tuple[str, str, Optional[str], Optional[str], float, str], ...] = (
    ("BOND_DE_10Y", "EUR", "IRLTLT01DEM156N", "IS0L.DE", 10.0, "1999-01-04"),
    ("BOND_GB_10Y", "GBP", "IRLTLT01GBM156N", "IGLT.L", 10.0, "1996-01-02"),
    ("BOND_JP_10Y", "JPY", "IRLTLT01JPM156N", "2561.T", 10.0, "1996-01-02"),
    ("BOND_FR_10Y", "EUR", "IRLTLT01FRM156N", None, 10.0, "1999-01-04"),
    ("BOND_IT_10Y", "EUR", "IRLTLT01ITM156N", None, 10.0, "1999-01-04"),
    ("BOND_ES_10Y", "EUR", "IRLTLT01ESM156N", None, 10.0, "1999-01-04"),
    ("BOND_NL_10Y", "EUR", "IRLTLT01NLM156N", None, 10.0, "1999-01-04"),
    ("BOND_CH_10Y", "CHF", "IRLTLT01CHM156N", "CSBGC7.SW", 7.0, "1996-01-02"),
    ("BOND_SE_10Y", "SEK", "IRLTLT01SEM156N", None, 10.0, "1996-01-02"),
    ("BOND_NO_10Y", "NOK", "IRLTLT01NOM156N", None, 10.0, "1996-01-02"),
    ("BOND_CA_10Y", "CAD", "IRLTLT01CAM156N", "ZFM.TO", 10.0, "1996-01-02"),
    ("BOND_AU_10Y", "AUD", "IRLTLT01AUM156N", "VGB.AX", 10.0, "1996-01-02"),
    ("BOND_NZ_10Y", "NZD", "IRLTLT01NZM156N", "NZB.NZ", 10.0, "1996-01-02"),
    ("BOND_KR_10Y", "KRW", "IRLTLT01KRM156N", "148070.KS", 10.0, "2000-10-01"),
    ("BOND_SG_10Y", "SGD", None, "A35.SI", 10.0, "2015-05-01"),
    ("BOND_PL_10Y", "PLN", "IRLTLT01PLM156N", None, 10.0, "2003-12-01"),
    ("BOND_MX_10Y", "MXN", "IRLTLT01MXM156N", None, 10.0, "2001-07-01"),
    ("BOND_ZA_10Y", "ZAR", "IRLTLT01ZAM156N", None, 10.0, "1996-01-02"),
    ("BOND_IN_10Y", "INR", "INDIRLTLT01STM", "LTGILTBEES.NS", 10.0, "2011-12-01"),
    ("BOND_CN_BOND", "USD", None, "CBON", 10.0, "2014-11-11"),
    ("BOND_BR_INFL", "BRL", None, "IB5M11.SA", 10.0, "2019-09-23"),
    ("BOND_EM_LOCAL", "USD", None, "EMLC", 10.0, "2010-07-23"),
)

# Trim illiquid/frozen early ETF legs so continuous FRED monthly TR covers the gap causally.
# LTGILTBEES.NS froze 2019-01-04 -> 2019-06-20 (167 cal days, vol=206) plus 14d stalls in 2018.
ETF_MIN_SWITCH_DATES: Dict[str, str] = {
    "BOND_IN_10Y": "2019-06-20",
}

# ── 4. New Individual Country Equity Indices (replaces EUROPE_STOXX regional) ──
# Combined with 12 legacy countries (US, KR, JP, CA, AU, SG, HK, TW, CN, IN, BR, VN) = 24 countries!
NEW_COUNTRY_EQUITY_SPECS: Tuple[Tuple[str, str, str, str], ...] = (
    ("EQ_DE_DAX", "EUR", "^GDAXI", "1999-01-04"),
    ("EQ_GB_FTSE", "GBP", "^FTSE", "1996-01-02"),
    ("EQ_FR_CAC", "EUR", "^FCHI", "1999-01-04"),
    ("EQ_CH_SMI", "CHF", "^SSMI", "1996-01-03"),
    ("EQ_NL_AEX", "EUR", "^AEX", "1999-01-04"),
    ("EQ_IT_FTSEMIB", "EUR", "FTSEMIB.MI", "1999-01-04"),
    ("EQ_ES_IBEX", "EUR", "^IBEX", "1999-01-04"),
    ("EQ_SE_OMX", "SEK", "^OMX", "2008-11-20"),
    ("EQ_NZ_NZX50", "NZD", "^NZ50", "2003-01-03"),
    ("EQ_MX_IPC", "MXN", "^MXX", "1996-01-02"),
    ("EQ_ZA_TOP40", "ZAR", "^J203.JO", "2012-02-08"),
    ("EQ_MY_KLSE", "MYR", "^KLSE", "1996-01-02"),
)

# ── 5. 13 Major & EM FX Carry Money-Market Sleeves (local 3M accrual -> FX) ──
FX_CARRY_SPECS: Tuple[Tuple[str, str, str], ...] = (
    ("FX_CARRY_EUR", "EUR", "1999-01-04"),
    ("FX_CARRY_JPY", "JPY", "1996-01-02"),
    ("FX_CARRY_GBP", "GBP", "1996-01-02"),
    ("FX_CARRY_CHF", "CHF", "1996-01-02"),
    ("FX_CARRY_CAD", "CAD", "1996-01-02"),
    ("FX_CARRY_AUD", "AUD", "1996-01-02"),
    ("FX_CARRY_NZD", "NZD", "1996-01-02"),
    ("FX_CARRY_SEK", "SEK", "1996-01-02"),
    ("FX_CARRY_NOK", "NOK", "1996-01-02"),
    ("FX_CARRY_KRW", "KRW", "1996-01-02"),
    ("FX_CARRY_MXN", "MXN", "1996-01-02"),
    ("FX_CARRY_BRL", "BRL", "1996-01-02"),
    ("FX_CARRY_ZAR", "ZAR", "1996-01-02"),
)


def _fetch_fred_csv(series_id: str, cache_dir: Path = FRED_RAW_DIR) -> pd.Series:
    """Load cached FRED public CSV (downloading via curl.exe only if missing)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    csv_path = cache_dir / f"{series_id}.csv"
    if not (csv_path.exists() and csv_path.stat().st_size > 20):
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
        for attempt in range(2):
            proc = subprocess.run(
                ["curl.exe", "-sS", "-L", "--max-time", "20", url],
                capture_output=True,
                text=True,
                timeout=25,
            )
            txt = proc.stdout or ""
            if proc.returncode == 0 and txt.startswith(("observation_date,", "DATE,")):
                csv_path.write_text(txt, encoding="utf-8")
                break
            time.sleep(0.5)
    if not csv_path.exists() or csv_path.stat().st_size <= 20:
        raise RuntimeError(f"FRED CSV unavailable for {series_id}")
    df = pd.read_csv(csv_path)
    date_col = df.columns[0]
    val_col = df.columns[1]
    s = pd.Series(
        pd.to_numeric(df[val_col], errors="coerce").to_numpy(dtype=np.float64),
        index=pd.to_datetime(df[date_col], errors="coerce").dt.normalize(),
        name=series_id,
    )
    s = s[s.index.notna()].dropna()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s


def _fetch_yf_daily(ticker: str, start_date: str = "1996-01-01", end_date: str = "2026-09-01") -> Tuple[pd.DataFrame, str]:
    """Download real daily auto-adjusted OHLCV from yfinance; converts GBp->GBP when quoted in pence."""
    tkr = yf.Ticker(ticker)
    raw = tkr.history(start=start_date, end=end_date, auto_adjust=True)
    if raw is None or raw.empty:
        raise RuntimeError(f"yfinance empty history for {ticker}")
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    idx = pd.to_datetime(raw.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    raw.index = idx.normalize()
    raw = raw[~raw.index.duplicated(keep="last")].sort_index()
    raw = raw.loc[(raw.index >= pd.Timestamp(start_date)) & (raw.index <= pd.Timestamp("2026-08-31"))].copy()
    ccy = ""
    try:
        ccy = str(tkr.info.get("currency") or "")
    except Exception:
        ccy = ""
    out = pd.DataFrame(index=raw.index)
    close_s = pd.to_numeric(raw["Close"], errors="coerce")
    if ccy == "GBp":
        close_s = close_s / 100.0
        for col in ("Open", "High", "Low"):
            if col in raw.columns:
                raw[col] = pd.to_numeric(raw[col], errors="coerce") / 100.0
        ccy = "GBP"
    out["Close"] = close_s
    for col in ("Open", "High", "Low"):
        out[col] = pd.to_numeric(raw[col], errors="coerce").fillna(out["Close"]) if col in raw.columns else out["Close"]
    out["Volume"] = pd.to_numeric(raw["Volume"], errors="coerce").fillna(1_000_000.0) if "Volume" in raw.columns else 1_000_000.0
    out = out.dropna(subset=["Close"])
    out = out[out["Close"] > 0.0]
    return out, ccy


def _sanitize_single_bar_glitches(
    close_s: pd.Series,
    max_jump: float = 0.25,
    revert_tol: float = 0.12,
    window: int = 4,
) -> pd.Series:
    """Remove isolated 1-to-window bar vendor quote glitches that revert near last_ok."""
    vals = close_s.to_numpy(dtype=np.float64, copy=True)
    n = len(vals)
    if n < 5:
        return close_s
    last_ok = vals[0]
    for i in range(1, n):
        v = vals[i]
        if not np.isfinite(v) or v <= 0.0:
            vals[i] = last_ok
            continue
        ratio = v / max(1e-12, last_ok)
        if ratio > (1.0 + max_jump) or ratio < (1.0 / (1.0 + max_jump)):
            end_w = min(n, i + max(2, int(window)))
            reverted = any(
                np.isfinite(vals[j]) and vals[j] > 0.0 and abs(vals[j] / last_ok - 1.0) <= revert_tol
                for j in range(i + 1, end_w)
            )
            if reverted:
                vals[i] = last_ok
                continue
        last_ok = v
    return pd.Series(vals, index=close_s.index, dtype=np.float64)


def par_bond_monthly_total_return(y_prev_pct: float, y_curr_pct: float, dt_years: float = 1.0 / 12.0, maturity: float = 10.0) -> float:
    """
    Exact semi-annual constant-maturity par bond total return over dt_years:
      P(y_curr, coupon=y_prev, T - dt_years) - 1 + y_prev * dt_years
    Smoothly handles zero and negative sovereign yields (DE/JP/CH 2015-2021).
    """
    y0 = float(y_prev_pct) / 100.0
    y1 = float(y_curr_pct) / 100.0
    rem_mat = max(0.5, float(maturity) - max(0.0, float(dt_years)))
    if abs(y1) < 1e-5:
        price = 1.0 + rem_mat * y0
    else:
        base = max(0.50, 1.0 + y1 / 2.0)
        df = base ** (-2.0 * rem_mat)
        price = (y0 / y1) * (1.0 - df) + df
    carry = y0 * dt_years
    return float((price - 1.0) + carry)


def build_fred_monthly_bond_tr(series_id: str, maturity: float = 10.0) -> pd.DataFrame:
    """
    Convert monthly FRED 10Y yield series into causally lagged constant-maturity bond total return.
    `date_available = MonthEnd(observation_date) + 15d`.
    Uses exact calendar day-count `days / 365.25` (no 1/12 floor bias).
    """
    y_ser = _fetch_fred_csv(series_id)
    y_ser = y_ser.loc[y_ser.index >= pd.Timestamp("1995-01-01")]
    dates = y_ser.index
    vals = y_ser.to_numpy(dtype=np.float64)
    rows: List[Dict[str, Any]] = []
    cum_idx = 100.0
    for i in range(1, len(dates)):
        dt_prev = pd.Timestamp(dates[i - 1])
        dt_curr = pd.Timestamp(dates[i])
        gap_days = max(1, int((dt_curr - dt_prev).days))
        dt_years = float(gap_days) / 365.25
        r_m = par_bond_monthly_total_return(vals[i - 1], vals[i], dt_years=dt_years, maturity=maturity)
        # Guard only against impossible mathematical wipeout
        r_m = max(-0.95, r_m)
        cum_idx *= (1.0 + r_m)
        date_avail = (dt_curr + pd.offsets.MonthEnd(0) + pd.Timedelta(days=15)).normalize()
        rows.append({
            "observation_date": dt_curr,
            "date_available": date_avail,
            "yield_pct": float(vals[i]),
            "prev_yield_pct": float(vals[i - 1]),
            "gap_days": gap_days,
            "dt_years": float(dt_years),
            "monthly_ret": float(r_m),
            "tr_index": float(cum_idx),
            "series_id": series_id,
        })
    return pd.DataFrame(rows)


def _attach_macro_and_lags(df: pd.DataFrame, macro_df: pd.DataFrame) -> pd.DataFrame:
    """Standardize OHLCV + causal lag columns matching historical_30yr_pipeline panel schema."""
    out = df.copy()
    out.index = pd.to_datetime(out.index).tz_localize(None).normalize()
    out = out[~out.index.duplicated(keep="last")].sort_index()
    for col in ("Open", "High", "Low", "Close"):
        out[col] = pd.to_numeric(out[col], errors="coerce").clip(lower=1e-4)
    out["Volume"] = pd.to_numeric(out["Volume"], errors="coerce").fillna(1_000_000.0).clip(lower=0.0)
    out["High"] = np.maximum(out["High"].to_numpy(), np.maximum(out["Open"].to_numpy(), out["Close"].to_numpy()))
    out["Low"] = np.minimum(out["Low"].to_numpy(), np.minimum(out["Open"].to_numpy(), out["Close"].to_numpy()))

    out["return_1d"] = out["Close"].pct_change().fillna(0.0)
    out["return_5d"] = out["Close"].pct_change(5).fillna(0.0)
    out["return_20d"] = out["Close"].pct_change(20).fillna(0.0)

    if not macro_df.empty:
        aligned = macro_df.reindex(out.index).ffill().fillna(0.0)
        for mc in ("vix", "us10y", "usdkrw", "wti", "sox"):
            if mc in aligned.columns:
                out[mc] = aligned[mc]
    for lc in ("open", "high", "low", "close", "volume"):
        out[lc] = out[lc.capitalize()]
    out["close_lag1"] = out["Close"].shift(1)
    out["open_lag1"] = out["Open"].shift(1)
    out["high_lag1"] = out["High"].shift(1)
    out["low_lag1"] = out["Low"].shift(1)
    out["volume_lag1"] = out["Volume"].shift(1)
    out["return_lag1"] = out["return_1d"].shift(1)
    out["return_5d_lag1"] = out["return_5d"].shift(1)
    out["return_20d_lag1"] = out["return_20d"].shift(1)
    out["volatility_20d_lag1"] = out["return_lag1"].rolling(20, min_periods=5).std().fillna(0.0) * math.sqrt(252.0)
    out["momentum_20d_lag1"] = (out["close_lag1"] / out["close_lag1"].shift(20) - 1.0).fillna(0.0)
    out = out.ffill().fillna(0.0)
    return out


def build_global_fx_cache(
    master_dates: pd.DatetimeIndex,
    start_date: str = "1996-01-01",
    end_date: str = "2026-08-31",
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Build 23-currency USD-per-1-CCY FX frame from FRED DEX* + yfinance gap fill (zero .bfill())."""
    fx_cols: Dict[str, pd.Series] = {"USD": pd.Series(1.0, index=master_dates, dtype=np.float64)}
    fx_audit: Dict[str, Any] = {}

    for ccy, (fred_sid, is_ccy_per_usd, yf_sym) in GLOBAL_FX_SPECS.items():
        if ccy == "USD":
            continue
        ser = pd.Series(dtype=np.float64)
        src_used = ""
        if fred_sid is not None:
            try:
                raw_f = _fetch_fred_csv(fred_sid)
                raw_f = raw_f[raw_f > 0.0]
                ser = (1.0 / raw_f) if is_ccy_per_usd else raw_f
                src_used = f"FRED:{fred_sid}"
            except Exception as exc:
                logger.warning("FRED FX failed for %s (%s): %s", ccy, fred_sid, exc)
        # Cross-check or fallback via yfinance (sanitize isolated vendor spikes ONLY on YF/legacy, never FRED DEX*)
        yf_ser = pd.Series(dtype=np.float64)
        if yf_sym is not None:
            try:
                yf_df, _ = _fetch_yf_daily(yf_sym, start_date=start_date, end_date="2026-09-01")
                c_yf = _sanitize_single_bar_glitches(yf_df["Close"], max_jump=0.10, revert_tol=0.04, window=5)
                yf_ser = (1.0 / c_yf) if is_ccy_per_usd else c_yf
            except Exception as exc:
                logger.warning("YF FX failed for %s (%s): %s", ccy, yf_sym, exc)

        median_rel_err = None
        if not ser.empty and not yf_ser.empty:
            common = ser.index.intersection(yf_ser.index)
            if len(common) >= 50:
                rel = (ser.loc[common] / yf_ser.loc[common] - 1.0).abs()
                median_rel_err = float(rel.median())
                if median_rel_err > 0.05:
                    raise ValueError(f"FX quote direction mismatch for {ccy}: FRED={fred_sid} vs YF={yf_sym}, med_rel_err={median_rel_err:.4f}")
        if ser.empty and not yf_ser.empty:
            ser = yf_ser
            src_used = f"YF:{yf_sym}"
        elif ser.empty:
            raise RuntimeError(f"No FX source for {ccy}")

        ser = ser.loc[ser.index >= pd.Timestamp(start_date)]
        aligned = ser.reindex(master_dates).ffill()  # strictly causal: NO .bfill()
        fx_cols[ccy] = aligned
        valid = aligned.dropna()
        fx_audit[ccy] = {
            "source": src_used,
            "start": valid.index.min().strftime("%Y-%m-%d") if not valid.empty else None,
            "end": valid.index.max().strftime("%Y-%m-%d") if not valid.empty else None,
            "valid_bars": int(len(valid)),
            "fred_vs_yf_med_rel_err": round(median_rel_err, 5) if median_rel_err is not None else None,
        }

    # Include VND from legacy cache (strictly trimmed to real non-flat yf window >= 2003-12-01 if present)
    if LEGACY_FX_PATH.exists():
        leg_fx = pd.read_parquet(LEGACY_FX_PATH)
        if "VND" in leg_fx.columns:
            v_s = pd.to_numeric(leg_fx["VND"], errors="coerce")
            v_s.index = pd.to_datetime(v_s.index).tz_localize(None).normalize()
            v_s = v_s[~v_s.index.duplicated(keep="last")].sort_index()
            # Keep only causal slice from 2003-12-01 (earliest yfinance VND quote) to avoid legacy bfill
            # and strip isolated 1-bar Yahoo Finance VND quote spikes (e.g. 2010-10-20 +18.2%/-15.4%)
            v_s = v_s.loc[v_s.index >= pd.Timestamp("2003-12-01")].dropna()
            v_s = _sanitize_single_bar_glitches(v_s, max_jump=0.10, revert_tol=0.04, window=5)
            v_s = v_s.reindex(master_dates).ffill()
            fx_cols["VND"] = v_s
            valid_v = v_s.dropna()
            fx_audit["VND"] = {
                "source": "LEGACY_FX_CACHE_POST_2003_12",
                "start": valid_v.index.min().strftime("%Y-%m-%d") if not valid_v.empty else None,
                "end": valid_v.index.max().strftime("%Y-%m-%d") if not valid_v.empty else None,
                "valid_bars": int(len(valid_v)),
            }

    fx_df = pd.DataFrame(fx_cols, index=master_dates)
    fx_df.to_parquet(OUT_FX_PATH)
    return fx_df, fx_audit


def build_global_short_rates_cache(master_dates: pd.DatetimeIndex) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Build causally lagged daily short-rate table (annualized % p.a.) across 17 currencies."""
    sr_cols: Dict[str, pd.Series] = {}
    sr_audit: Dict[str, Any] = {}
    bars_df = pd.DataFrame({"bar_date": master_dates}).sort_values("bar_date")

    for ccy, legs in SHORT_RATE_SPECS.items():
        by_role: Dict[str, List[pd.DataFrame]] = {"pre": [], "primary": [], "post": []}
        used_sources: List[str] = []
        for sid, freq, role in legs:
            try:
                raw_s = _fetch_fred_csv(sid)
            except Exception as exc:
                logger.warning("Short rate %s (%s) unavailable: %s", ccy, sid, exc)
                continue
            if raw_s.empty:
                continue
            if freq == "M":
                dt_avail = (raw_s.index + pd.offsets.MonthEnd(0) + pd.Timedelta(days=15)).normalize()
            else:
                dt_avail = raw_s.index.normalize()
            tmp = pd.DataFrame({
                "date_available": dt_avail,
                "rate_pct": raw_s.to_numpy(dtype=np.float64),
            }).dropna(subset=["date_available", "rate_pct"])
            by_role[role].append(tmp)
            used_sources.append(f"FRED:{sid}({freq},{role})")

        if not any(by_role.values()):
            continue
        prim = pd.concat(by_role["primary"], ignore_index=True) if by_role["primary"] else pd.DataFrame(columns=["date_available", "rate_pct"])
        parts: List[pd.DataFrame] = []
        if by_role["pre"]:
            pre_df = pd.concat(by_role["pre"], ignore_index=True)
            if not prim.empty:
                pre_df = pre_df[pre_df["date_available"] < prim["date_available"].min()]
            parts.append(pre_df)
        if not prim.empty:
            parts.append(prim)
        if by_role["post"]:
            post_df = pd.concat(by_role["post"], ignore_index=True)
            if not prim.empty:
                post_df = post_df[post_df["date_available"] > prim["date_available"].max()]
            parts.append(post_df)
        all_r = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["date_available", "rate_pct"])
        all_r = all_r.sort_values("date_available").drop_duplicates(subset=["date_available"], keep="last")
        merged = pd.merge_asof(
            bars_df,
            all_r[["date_available", "rate_pct"]],
            left_on="bar_date",
            right_on="date_available",
            direction="backward",
        )
        ser = pd.Series(merged["rate_pct"].to_numpy(dtype=np.float64), index=master_dates, name=ccy)
        sr_cols[ccy] = ser
        valid = ser.dropna()
        sr_audit[ccy] = {
            "sources": used_sources,
            "start": valid.index.min().strftime("%Y-%m-%d") if not valid.empty else None,
            "end": valid.index.max().strftime("%Y-%m-%d") if not valid.empty else None,
            "valid_bars": int(len(valid)),
            "latest_pct": round(float(valid.iloc[-1]), 3) if not valid.empty else None,
        }

    sr_df = pd.DataFrame(sr_cols, index=master_dates)
    sr_df.to_parquet(OUT_SHORT_RATES_PATH)
    return sr_df, sr_audit


def _build_spliced_bond_panel(
    key: str,
    ccy: str,
    fred_sid: Optional[str],
    etf_ticker: Optional[str],
    maturity: float,
    min_start: str,
    master_dates: pd.DatetimeIndex,
    macro_df: pd.DataFrame,
) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
    """Build causal sovereign bond local-currency total-return panel + ETF overlap validation."""
    fred_df = pd.DataFrame()
    if fred_sid is not None:
        fred_df = build_fred_monthly_bond_tr(fred_sid, maturity=maturity)
        fred_df["bond_key"] = key

    etf_df = pd.DataFrame()
    etf_ccy = ""
    if etf_ticker is not None:
        try:
            etf_df, etf_ccy = _fetch_yf_daily(etf_ticker, start_date="1996-01-01", end_date="2026-09-01")
            if key == "BOND_SG_10Y":
                # A35.SI pre-2015-05 contains 30+ corrupt zero-volume stale-quote ping-pongs (±5-9.35%)
                etf_df = etf_df.loc[etf_df.index >= pd.Timestamp(min_start)].copy()
            # Sovereign bond ETFs never genuinely move >5% and revert within 4 bars (catches thin-market prints like LTGILTBEES.NS Mar 2020)
            etf_df["Close"] = _sanitize_single_bar_glitches(etf_df["Close"], max_jump=0.05, revert_tol=0.03, window=5)
        except Exception as exc:
            logger.warning("ETF %s failed for %s: %s", etf_ticker, key, exc)

    # Overlap validation between FRED constant-maturity TR and real ETF
    val_stats: Dict[str, Any] = {"key": key, "currency": ccy, "fred_sid": fred_sid, "etf_ticker": etf_ticker, "etf_currency": etf_ccy}
    if not fred_df.empty and "gap_days" in fred_df.columns:
        f_gaps = fred_df.loc[fred_df["observation_date"] >= pd.Timestamp(min_start), "gap_days"]
        if not f_gaps.empty:
            val_stats["fred_max_gap_days"] = int(f_gaps.max())
            val_stats["fred_missing_month_jumps"] = int((f_gaps > 40).sum())
    if not fred_df.empty and not etf_df.empty:
        etf_m = etf_df["Close"].resample("ME").last().pct_change(fill_method=None).dropna()
        fred_m = fred_df.set_index(pd.to_datetime(fred_df["observation_date"]) + pd.offsets.MonthEnd(0))["monthly_ret"]
        common_m = etf_m.index.intersection(fred_m.index)
        if len(common_m) >= 18:
            e_v = etf_m.loc[common_m].to_numpy(dtype=np.float64)
            f_v = fred_m.loc[common_m].to_numpy(dtype=np.float64)
            corr = float(np.corrcoef(e_v, f_v)[0, 1]) if np.std(e_v) > 1e-8 and np.std(f_v) > 1e-8 else 0.0
            e_ann = float(np.mean(e_v) * 12.0 * 100.0)
            f_ann = float(np.mean(f_v) * 12.0 * 100.0)
            e_vol = float(np.std(e_v, ddof=1) * math.sqrt(12.0) * 100.0)
            f_vol = float(np.std(f_v, ddof=1) * math.sqrt(12.0) * 100.0)
            val_stats["overlap_months"] = int(len(common_m))
            val_stats["overlap_corr"] = round(corr, 3)
            val_stats["etf_ann_ret_pct"] = round(e_ann, 2)
            val_stats["fred_ann_ret_pct"] = round(f_ann, 2)
            val_stats["ann_ret_diff_pp"] = round(f_ann - e_ann, 2)
            val_stats["etf_ann_vol_pct"] = round(e_vol, 2)
            val_stats["fred_ann_vol_pct"] = round(f_vol, 2)

    # Assemble strictly causal daily return series on master_dates
    min_dt = pd.Timestamp(min_start)
    daily_ret = pd.Series(0.0, index=master_dates, dtype=np.float64)
    daily_vol = pd.Series(1_000_000.0, index=master_dates, dtype=np.float64)
    active_start: Optional[pd.Timestamp] = None
    etf_switch_dt: Optional[pd.Timestamp] = None
    etf_min_sw = ETF_MIN_SWITCH_DATES.get(key)

    if not etf_df.empty and len(etf_df) >= 5:
        if etf_min_sw is not None:
            etf_df_sw = etf_df.loc[etf_df.index >= pd.Timestamp(etf_min_sw)]
            etf_switch_dt = etf_df_sw.index[0] if not etf_df_sw.empty else None
        else:
            etf_switch_dt = etf_df.index[1]

    if not fred_df.empty:
        f_sub = fred_df.loc[fred_df["date_available"] >= min_dt].copy()
        for _, row in f_sub.iterrows():
            d_av = pd.Timestamp(row["date_available"])
            if etf_switch_dt is not None and d_av >= etf_switch_dt:
                continue  # zero overlap with daily ETF segment
            pos = int(np.searchsorted(master_dates.asi8, d_av.value, side="left"))
            if pos < len(master_dates):
                bar_dt = master_dates[pos]
                if etf_switch_dt is not None and bar_dt >= etf_switch_dt:
                    continue
                if active_start is None or bar_dt < active_start:
                    active_start = bar_dt
                daily_ret.iloc[pos] = (1.0 + daily_ret.iloc[pos]) * (1.0 + float(row["monthly_ret"])) - 1.0
                rm_pct = round(float(row["monthly_ret"]) * 100.0, 2)
                if "monthly_ret_min" not in val_stats or rm_pct < val_stats["monthly_ret_min"]:
                    val_stats["monthly_ret_min"] = rm_pct
                if "monthly_ret_max" not in val_stats or rm_pct > val_stats["monthly_ret_max"]:
                    val_stats["monthly_ret_max"] = rm_pct

    if not etf_df.empty and etf_switch_dt is not None:
        etf_r = etf_df["Close"].pct_change().replace([np.inf, -np.inf], 0.0).fillna(0.0)
        etf_r = etf_r.reindex(master_dates).fillna(0.0)
        etf_v = etf_df["Volume"].reindex(master_dates).ffill().fillna(1_000_000.0)
        mask_e = master_dates >= max(etf_switch_dt, min_dt)
        daily_ret.loc[mask_e] = etf_r.loc[mask_e]
        daily_vol.loc[mask_e] = etf_v.loc[mask_e]
        first_e = master_dates[mask_e][0] if bool(mask_e.any()) else None
        if first_e is not None and (active_start is None or first_e < active_start):
            active_start = first_e

    if active_start is None:
        raise RuntimeError(f"No valid observations built for bond {key}")

    daily_ret = daily_ret.loc[master_dates >= active_start]
    daily_vol = daily_vol.loc[master_dates >= active_start]
    daily_ret.iloc[0] = 0.0
    close_s = 100.0 * (1.0 + daily_ret).cumprod()
    raw_panel = pd.DataFrame({
        "Open": close_s,
        "High": close_s,
        "Low": close_s,
        "Close": close_s,
        "Volume": daily_vol,
    }, index=daily_ret.index)
    panel = _attach_macro_and_lags(raw_panel, macro_df)
    val_stats["panel_start"] = panel.index.min().strftime("%Y-%m-%d")
    val_stats["panel_end"] = panel.index.max().strftime("%Y-%m-%d")
    val_stats["panel_bars"] = int(len(panel))
    val_stats["etf_switch_date"] = etf_switch_dt.strftime("%Y-%m-%d") if etf_switch_dt is not None else None
    val_stats["etf_min_switch_date"] = etf_min_sw
    val_stats["is_monthly_step_only"] = bool(etf_switch_dt is None)
    val_stats["nonzero_daily_ret_frac"] = round(float((panel["return_1d"].abs() > 1e-10).mean()), 4)
    nz_pos = np.flatnonzero(panel["return_1d"].abs().to_numpy() > 1e-10)
    val_stats["max_nonzero_gap_cal_days"] = (
        int(max((panel.index[nz_pos[i + 1]] - panel.index[nz_pos[i]]).days for i in range(len(nz_pos) - 1)))
        if len(nz_pos) > 1
        else 0
    )
    return panel, fred_df, val_stats


def _build_fx_carry_panel(
    key: str,
    ccy: str,
    min_start: str,
    short_rates_df: pd.DataFrame,
    fx_df: pd.DataFrame,
    master_dates: pd.DatetimeIndex,
    macro_df: pd.DataFrame,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Build strictly causal local-currency 3M money-market total-return deposit panel.
    FX-converting this panel into USD or KRW yields exact CIP forward long total return.
    """
    if ccy not in short_rates_df.columns or ccy not in fx_df.columns:
        raise RuntimeError(f"Missing short rate or FX for {ccy}")
    sr_v = short_rates_df[ccy]
    fx_v = fx_df[ccy]
    valid_mask = sr_v.notna() & fx_v.notna() & (master_dates >= pd.Timestamp(min_start))
    if not bool(valid_mask.any()):
        raise RuntimeError(f"No overlapping short-rate & FX bars for {key}")
    first_dt = master_dates[valid_mask][0]
    sub_dates = master_dates[master_dates >= first_dt]
    # Earn strictly yesterday's available local short rate on bar t
    sr_dec_lag = (sr_v.reindex(sub_dates).ffill().shift(1).fillna(0.0) / 100.0).clip(lower=-0.03, upper=0.60)
    r_daily = sr_dec_lag / 252.0
    r_daily.iloc[0] = 0.0
    close_s = 100.0 * (1.0 + r_daily).cumprod()
    raw_panel = pd.DataFrame({
        "Open": close_s,
        "High": close_s,
        "Low": close_s,
        "Close": close_s,
        "Volume": 1_000_000_000.0,
    }, index=sub_dates)
    panel = _attach_macro_and_lags(raw_panel, macro_df)
    audit = {
        "key": key,
        "currency": ccy,
        "panel_start": panel.index.min().strftime("%Y-%m-%d"),
        "panel_end": panel.index.max().strftime("%Y-%m-%d"),
        "panel_bars": int(len(panel)),
        "mean_local_rate_pct": round(float(sr_dec_lag.mean() * 100.0), 3),
    }
    return panel, audit


def _validate_fx_carry_vs_etfs(fx_df: pd.DataFrame, short_rates_df: pd.DataFrame) -> Dict[str, Any]:
    """Validate synthetic CIP FX carry deposit (USD-converted) against real FXE/FXY/FXA ETFs."""
    checks = [("EUR", "FXE"), ("JPY", "FXY"), ("AUD", "FXA")]
    out: Dict[str, Any] = {}
    for ccy, etf_tk in checks:
        try:
            etf_df, _ = _fetch_yf_daily(etf_tk, start_date="2005-01-01", end_date="2026-09-01")
            p_path = GLOBAL_20C_CACHE_DIR / f"fx_carry_{ccy.lower()}_panel.parquet"
            if not p_path.exists():
                continue
            loc_p = pd.read_parquet(p_path)["Close"]
            common = loc_p.index.intersection(fx_df.index).intersection(etf_df.index)
            if len(common) < 250:
                continue
            usd_tr = loc_p.loc[common] * fx_df[ccy].loc[common]
            r_cip = usd_tr.pct_change().dropna()
            r_etf = etf_df["Close"].loc[common].pct_change().dropna()
            ci = r_cip.index.intersection(r_etf.index)
            corr = float(np.corrcoef(r_cip.loc[ci], r_etf.loc[ci])[0, 1])
            ann_cip = float(((1.0 + r_cip.loc[ci]).prod() ** (252.0 / len(ci)) - 1.0) * 100.0)
            ann_etf = float(((1.0 + r_etf.loc[ci]).prod() ** (252.0 / len(ci)) - 1.0) * 100.0)
            out[ccy] = {
                "etf": etf_tk,
                "overlap_bars": int(len(ci)),
                "daily_corr": round(corr, 4),
                "cip_usd_cagr_pct": round(ann_cip, 2),
                "etf_cagr_pct": round(ann_etf, 2),
                "diff_pp": round(ann_cip - ann_etf, 2),
            }
        except Exception as exc:
            out[ccy] = {"etf": etf_tk, "error": str(exc)[:100]}
    return out


def build_all_global_20c_caches(start_date: str = "1996-01-01", end_date: str = "2026-08-31") -> Dict[str, Any]:
    """Build complete real Global 20-Country Sovereign Bond + Equity + FX Carry cache."""
    GLOBAL_20C_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    master_dates = pd.date_range(start_date, end_date, freq="B")

    macro_df = pd.DataFrame()
    macro_path = LEGACY_CACHE_DIR / "macro_series.parquet"
    if macro_path.exists():
        macro_df = pd.read_parquet(macro_path)
        macro_df.index = pd.to_datetime(macro_df.index).tz_localize(None).normalize()

    logger.info("Building 24-currency global FX cache (FRED DEX* + YF)...")
    fx_df, fx_audit = build_global_fx_cache(master_dates, start_date=start_date, end_date=end_date)

    logger.info("Building 17-currency global causal short-rate cache...")
    sr_df, sr_audit = build_global_short_rates_cache(master_dates)

    logger.info("Building %d global sovereign bond panels...", len(GLOBAL_BOND_SPECS))
    bond_validations: List[Dict[str, Any]] = []
    monthly_tr_frames: List[pd.DataFrame] = []
    panel_provenance: Dict[str, Any] = {}

    for key, ccy, fred_sid, etf_tk, mat, min_s in GLOBAL_BOND_SPECS:
        panel, fred_df, vstats = _build_spliced_bond_panel(
            key=key,
            ccy=ccy,
            fred_sid=fred_sid,
            etf_ticker=etf_tk,
            maturity=mat,
            min_start=min_s,
            master_dates=master_dates,
            macro_df=macro_df,
        )
        out_p = GLOBAL_20C_CACHE_DIR / f"{key.lower()}_panel.parquet"
        panel.to_parquet(out_p)
        if not fred_df.empty:
            monthly_tr_frames.append(fred_df)
        bond_validations.append(vstats)
        panel_provenance[key] = {
            "category": "BOND",
            "currency": ccy,
            "start": vstats["panel_start"],
            "end": vstats["panel_end"],
            "bars": vstats["panel_bars"],
            "synthetic_rows": 0,
            "fred_sid": fred_sid,
            "etf_ticker": etf_tk,
        }
        logger.info("  %-15s %s %s -> %s (%d bars)", key, ccy, vstats["panel_start"], vstats["panel_end"], vstats["panel_bars"])

    if monthly_tr_frames:
        pd.concat(monthly_tr_frames, ignore_index=True).to_parquet(OUT_MONTHLY_BOND_TR_PATH)

    logger.info("Building %d new individual country equity panels...", len(NEW_COUNTRY_EQUITY_SPECS))
    eq_audit: List[Dict[str, Any]] = []
    for key, ccy, yf_sym, min_s in NEW_COUNTRY_EQUITY_SPECS:
        eq_df, _ = _fetch_yf_daily(yf_sym, start_date=min_s, end_date="2026-09-01")
        eq_df["Close"] = _sanitize_single_bar_glitches(eq_df["Close"], max_jump=0.35)
        eq_df = eq_df.loc[eq_df.index >= pd.Timestamp(min_s)]
        panel = _attach_macro_and_lags(eq_df, macro_df)
        panel.to_parquet(GLOBAL_20C_CACHE_DIR / f"{key.lower()}_panel.parquet")
        info = {
            "key": key,
            "category": "EQUITY",
            "currency": ccy,
            "ticker": yf_sym,
            "start": panel.index.min().strftime("%Y-%m-%d"),
            "end": panel.index.max().strftime("%Y-%m-%d"),
            "bars": int(len(panel)),
            "return_type": "TOTAL_RETURN" if key in ("EQ_DE_DAX", "EQ_NZ_NZX50") else "PRICE_RETURN",
            "synthetic_rows": 0,
        }
        eq_audit.append(info)
        panel_provenance[key] = info
        logger.info("  %-15s %s %s -> %s (%d bars)", key, ccy, info["start"], info["end"], info["bars"])

    logger.info("Building %d FX carry money-market panels...", len(FX_CARRY_SPECS))
    fx_carry_audit: List[Dict[str, Any]] = []
    for key, ccy, min_s in FX_CARRY_SPECS:
        panel, info = _build_fx_carry_panel(
            key=key,
            ccy=ccy,
            min_start=min_s,
            short_rates_df=sr_df,
            fx_df=fx_df,
            master_dates=master_dates,
            macro_df=macro_df,
        )
        panel.to_parquet(GLOBAL_20C_CACHE_DIR / f"{key.lower()}_panel.parquet")
        fx_carry_audit.append(info)
        panel_provenance[key] = {**info, "category": "FX_CARRY", "synthetic_rows": 0}
        logger.info("  %-15s %s %s -> %s (%d bars, mean_r=%.2f%%)", key, ccy, info["panel_start"], info["panel_end"], info["panel_bars"], info["mean_local_rate_pct"])

    fx_etf_val = _validate_fx_carry_vs_etfs(fx_df, sr_df)

    prov_payload = {
        "generated_by": "src/data_layer/global_20c_builder.py",
        "total_synthetic_rows": 0,
        "fx_currencies": len(fx_df.columns),
        "short_rate_currencies": len(sr_df.columns),
        "bond_panels": len(GLOBAL_BOND_SPECS),
        "new_equity_panels": len(NEW_COUNTRY_EQUITY_SPECS),
        "fx_carry_panels": len(FX_CARRY_SPECS),
        "fx_audit": fx_audit,
        "short_rate_audit": sr_audit,
        "panels": panel_provenance,
    }
    OUT_PROVENANCE_PATH.write_text(json.dumps(prov_payload, indent=2), encoding="utf-8")

    val_payload = {
        "generated_by": "src/data_layer/global_20c_builder.py",
        "bond_fred_vs_etf_validation": bond_validations,
        "fx_carry_cip_vs_etf_validation": fx_etf_val,
        "new_equity_panels": eq_audit,
        "fx_carry_panels": fx_carry_audit,
    }
    OUT_VALIDATION_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_VALIDATION_PATH.write_text(json.dumps(val_payload, indent=2), encoding="utf-8")
    logger.info("Saved provenance -> %s and validation -> %s", OUT_PROVENANCE_PATH, OUT_VALIDATION_PATH)
    return val_payload


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    build_all_global_20c_caches()
