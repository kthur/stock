"""
src/pipeline/portfolio_oms_stage.py — Unified Allocator, 4Q Overlay & Execution OMS Stage

Extracted from src/run_pipeline.py: computes institutional multi-model target
weights, 4-Quadrant safe-haven allocations, OMS order execution plans, and
trailing-stop / 3-tier take-profit schedules.
"""
from __future__ import annotations

import inspect
import logging
import math
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

from src.analysis.regime_detector import MarketRegimeDetector
from src.data_layer.currency_utils import get_symbol_currency
from src.data_layer.global_market import GlobalMarketClient
from src.execution.fx_validation import (
    ALLOWED_ISO_CURRENCIES,
    parse_strict_bool_flag,
    parse_utc_datetime,
    validate_order_fx_record,
)
from src.risk.asset_location_tax_optimizer import (
    TaxLotEntry,
    build_dual_account_location_plan,
    net_same_currency_rebalance_fx,
    plan_annual_tax_gain_harvest,
    plan_cash_flow_directed_rebalance,
    plan_overseas_surrogate_tlh,
    select_income_shield_etf_substitution,
)
from src.risk.barbell_drift_trim import compute_daily_drift_trim_orders
from src.risk.tsmom_cta_sleeve import (
    compute_conditional_ls_tsmom_weights,
    compute_tsmom_sleeve_weights,
)

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_DEFAULT_CACHE_30Y = _REPO_ROOT / "data" / "cache" / "historical_30yr"

_SLEEVE_BUDGETS: Dict[str, Tuple[float, float, float]] = {
    "TRI_CHAMP_50_15_35": (0.50, 0.15, 0.35),
    "TRI_RET_40_15_45": (0.40, 0.15, 0.45),
    "TRI_RET_35_15_50": (0.35, 0.15, 0.50),
    "TRI_RET_38_12_50": (0.38, 0.12, 0.50),
    "TRI_RET_40_12_48": (0.40, 0.12, 0.48),
    "TRI_RET_42_10_48": (0.42, 0.10, 0.48),
    "BB_RET_50_50": (0.50, 0.00, 0.50),
    "LEGACY_SINGLE": (0.00, 0.00, 1.00),
}

_TSMOM_PANEL_FILES: Tuple[str, ...] = (
    "sp500_panel.parquet",
    "nasdaq_panel.parquet",
    "europe_stoxx_panel.parquet",
    "japan_tse_panel.parquet",
    "tlt_panel.parquet",
    "ief_panel.parquet",
    "tip_panel.parquet",
    "gold_panel.parquet",
    "silver_panel.parquet",
    "copper_panel.parquet",
    "commodity_dbc_panel.parquet",
    "dxy_usd_panel.parquet",
    "fx_eur_panel.parquet",
    "fx_jpy_panel.parquet",
)

_TSMOM_KEY_TO_ETF: Dict[str, str] = {
    "sp500": "SPY",
    "nasdaq": "QQQ",
    "europe_stoxx": "VGK",
    "japan_tse": "EWJ",
    "tlt": "TLT",
    "ief": "IEF",
    "tip": "TIP",
    "gold": "GLD",
    "silver": "SLV",
    "copper": "CPER",
    "commodity_dbc": "DBC",
    "dxy_usd": "UUP",
    "fx_eur": "FXE",
    "fx_jpy": "FXY",
}

# Non-leveraged 1x inverse ETFs for crisis short legs (no margin/short-borrow required).
_TSMOM_KEY_TO_INVERSE_ETF: Dict[str, str] = {
    "sp500": "SH",
    "nasdaq": "PSQ",
    "tlt": "TBF",
    "europe_stoxx": "EFZ",
    "japan_tse": "EFZ",
}

_TSMOM_SAFE_HAVEN_ETFS = frozenset({
    "TLT", "IEF", "TIP", "GLD", "SLV", "DBC", "UUP", "SH", "PSQ", "TBF", "EFZ",
})

_TSMOM_ASSET_CLASS_MAP: Dict[str, str] = {
    "SPY": "EQUITY_ETF",
    "QQQ": "EQUITY_ETF",
    "VGK": "EQUITY_ETF",
    "EWJ": "EQUITY_ETF",
    "TLT": "SAFE_HAVEN_TREASURY",
    "IEF": "SAFE_HAVEN_TREASURY",
    "TIP": "SAFE_HAVEN_TREASURY",
    "GLD": "SAFE_HAVEN_GOLD",
    "SLV": "SAFE_HAVEN_GOLD",
    "CPER": "COMMODITY_ETF",
    "DBC": "COMMODITY_ETF",
    "UUP": "CURRENCY_ETF",
    "FXE": "CURRENCY_ETF",
    "FXY": "CURRENCY_ETF",
    "SH": "SAFE_HAVEN_INVERSE",
    "PSQ": "SAFE_HAVEN_INVERSE",
    "TBF": "SAFE_HAVEN_INVERSE",
    "EFZ": "SAFE_HAVEN_INVERSE",
}

_CASH_SWEEP_ETFS: Dict[str, Tuple[str, str]] = {
    "KRW": ("459580.KS", "KOSPI"),
    "USD": ("BIL", "SP500"),
}

_TSMOM_KEY_TO_FUTURES_SLEEVE: Dict[str, str] = {
    "sp500": "SP500",
    "nasdaq": "NASDAQ",
    "tlt": "TLT",
    "ief": "IEF",
    "gold": "GOLD",
    "kospi": "KOSPI",
    "ktb_10y": "KTB_10Y",
}

# Conservative front-contract price sanity bounds to reject panel NAVs / spot composites
# (e.g. ief_panel=10.28 vs ZN~110, tlt_panel=7.29 vs ZB~115, ktb_10y_panel=107086 vs KTB10F~110,
#  kospi_panel=6820 vs MKS200~350-900, GLD ETF~200-450 vs MGC~500-10000).
_FUTURES_PRICE_SANITY_BOUNDS: Dict[str, Tuple[float, float]] = {
    "SP500": (1_000.0, 20_000.0),
    "NASDAQ": (3_000.0, 60_000.0),
    "KOSPI": (100.0, 2_000.0),
    "IEF": (70.0, 180.0),
    "TLT": (70.0, 220.0),
    "KTB_10Y": (70.0, 160.0),
    "GOLD": (500.0, 10_000.0),
}

_DEFAULT_TSMOM_LOOKBACK_WEIGHTS: Tuple[Tuple[int, float], ...] = ((63, 0.35), (252, 0.65))


def _infer_symbol_currency(symbol: str, market: Optional[str] = None) -> str:
    """Infer ISO currency via canonical symbol suffix rules (never silently map non-US tickers to USD/KRW)."""
    return get_symbol_currency(symbol, market)


def _validate_live_futures_quote(sleeve_key: str, price: Any) -> Tuple[bool, str]:
    """Validate that a futures reference price is finite, positive, and inside contract-unit bounds."""
    if not _is_valid_pos_num(price):
        return False, "INVALID_OR_MISSING_PRICE"
    px = float(price)
    bounds = _FUTURES_PRICE_SANITY_BOUNDS.get(str(sleeve_key).upper())
    if bounds is not None:
        lo, hi = bounds
        if px < lo or px > hi:
            return False, f"PRICE_OUT_OF_FUTURES_BAND({px:.2f} not in [{lo:.0f},{hi:.0f}])"
    return True, "OK"

_VALUATION_ONLY_KEYS = frozenset({
    "fx_rate", "valuation_fx_rate", "valuation_fx_source",
    "valuation_fx_missing", "valuation_fx_is_provisional",
})


def _parse_bool_flag(val: Any) -> Optional[bool]:
    return parse_strict_bool_flag(val)


def _is_valid_pos_num(val: Any) -> bool:
    try:
        fv = float(val)
        return bool(np.isfinite(fv) and fv > 0.0)
    except (TypeError, ValueError):
        return False


def _resolve_order_fx_meta(
    usdkrw_report: Any,
    usdkrw_report_meta: Optional[Dict[str, Any]],
    decision_at: Any = None,
    max_fx_age_days: float = 7.0,
    strict_order_fx: bool = False,
) -> Tuple[Optional[float], Dict[str, Any], Optional[str]]:
    """Separate display fallback FX from order-eligible FX metadata via shared validator."""
    if isinstance(usdkrw_report_meta, dict):
        meta = dict(usdkrw_report_meta)
        res = validate_order_fx_record(
            currency="USD",
            base_currency="KRW",
            meta=meta,
            decision_at=decision_at,
            max_age_days=max_fx_age_days,
            require_timestamps=(strict_order_fx or str(meta.get("source") or "") != "CALLER_DIRECT"),
            reject_caller_direct=strict_order_fx,
            strict_decision_tz=strict_order_fx,
            enforce_source_allowlist=strict_order_fx,
        )
        if not res["ok"]:
            meta["is_fallback"] = bool(res["is_fallback"] or meta.get("is_fallback", False))
            return None, meta, str(res["reason"])
        meta["rate"] = float(res["rate"])
        meta["observed_at"] = res["observed_at"] or meta.get("observed_at")
        meta["received_at"] = res["received_at"] or meta.get("received_at")
        return float(res["rate"]), meta, None
    if strict_order_fx:
        return (
            None,
            {
                "currency_pair": "USDKRW",
                "rate": None,
                "quote_unit": 1.0,
                "observed_at": None,
                "received_at": None,
                "source": "MISSING",
                "is_fallback": True,
            },
            "MISSING_FX_META(USD->KRW)",
        )
    if _is_valid_pos_num(usdkrw_report):
        rate_f = float(usdkrw_report)
        return (
            rate_f,
            {
                "currency_pair": "USDKRW",
                "rate": rate_f,
                "quote_unit": 1.0,
                "observed_at": None,
                "received_at": None,
                "source": "CALLER_DIRECT",
                "is_fallback": False,
            },
            None,
        )
    return (
        None,
        {
            "currency_pair": "USDKRW",
            "rate": None,
            "quote_unit": 1.0,
            "observed_at": None,
            "received_at": None,
            "source": "MISSING",
            "is_fallback": True,
        },
        "MISSING_USDKRW",
    )


def _merge_symbol_meta(
    primary: Optional[Dict[str, Any]],
    secondary: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Merge authoritative fields across recommendation row (primary) and holdings snapshot (secondary).

    Valuation-only FX fields from holdings snapshots are NEVER copied into order metadata.
    """
    merged: Dict[str, Any] = {}
    for is_snap, src in ((True, secondary), (False, primary)):
        if not isinstance(src, dict):
            continue
        for k, v in src.items():
            if k in ("tradable", "is_tradable", "halted", "is_halted"):
                continue
            if is_snap and k in _VALUATION_ONLY_KEYS:
                continue
            if v is not None and not (isinstance(v, float) and not np.isfinite(v)):
                if k not in merged or merged[k] in (None, ""):
                    merged[k] = v
            elif k not in merged:
                merged[k] = v
    for key in ("tradable", "is_tradable", "halted", "is_halted"):
        vals = []
        for src in (primary, secondary):
            if isinstance(src, dict) and key in src and src[key] is not None:
                vals.append(src[key])
        if vals:
            merged[f"__all_{key}__"] = vals
    return merged


def _latest_infer_close(infer_df: Any) -> Tuple[bool, Optional[float]]:
    """Return (has_close_column_with_row, raw_latest_close_float_or_none)."""
    if not isinstance(infer_df, pd.DataFrame) or infer_df.empty:
        return False, None
    col = "Close" if "Close" in infer_df.columns else ("close" if "close" in infer_df.columns else None)
    if col is None:
        return False, None
    cl = infer_df[col]
    if isinstance(cl, pd.DataFrame):
        cl = cl.iloc[:, 0]
    try:
        raw_v = float(cl.iloc[-1])
        return True, raw_v if np.isfinite(raw_v) else None
    except (TypeError, ValueError):
        return True, None


def _evaluate_order_eligibility(
    *,
    symbol: str,
    source_role: str,
    meta: Dict[str, Any],
    infer_df: Any,
    eff_usdkrw: Optional[float],
    usdkrw_block_reason: Optional[str],
    decision_at: Any = None,
    max_fx_age_days: float = 7.0,
    max_price_age_days: float = 14.0,
    require_price_check: bool = True,
    strict_order_fx: bool = False,
) -> Dict[str, Any]:
    """Single ordered eligibility check: exchange_status -> session -> price -> fx -> lot_limits."""
    ccy = str(meta.get("currency") or "").upper().strip()
    mkt = str(meta.get("market") or "").upper().strip()
    if not ccy:
        if mkt in ("KOSPI", "KOSDAQ", "KONEX", "KRX") or symbol.isdigit() or symbol.endswith((".KS", ".KQ")):
            ccy = "KRW"
        elif mkt in ("SP500", "NASDAQ", "RUSSELL2000", "NYSE", "US"):
            ccy = "USD"
    has_infer_close, infer_last_close = _latest_infer_close(infer_df)
    pick_px = meta.get("close_price", meta.get("close"))

    def _res(ok: bool, stage: str, reason: str, fx_out: Optional[float] = None) -> Dict[str, Any]:
        return {
            "symbol": symbol,
            "source_role": source_role,
            "eligible": bool(ok),
            "stage": stage,
            "reason": reason,
            "currency": ccy,
            "market": mkt,
            "close_price": float(pick_px) if _is_valid_pos_num(pick_px) else None,
            "infer_last_close": float(infer_last_close) if _is_valid_pos_num(infer_last_close) else None,
            "fx_rate": fx_out,
            "fx_is_fallback": bool(meta.get("fx_is_fallback", False)),
        }

    # 1) Exchange status (metadata + infer bar flags; ANY authoritative source halting blocks)
    for t_key in ("tradable", "is_tradable"):
        for v in meta.get(f"__all_{t_key}__", []):
            parsed = _parse_bool_flag(v)
            if parsed is False:
                return _res(False, "EXCHANGE_STATUS", "EXPLICIT_HALT_FLAG")
            if parsed is None:
                return _res(False, "EXCHANGE_STATUS", "AMBIGUOUS_HALT_FLAG")
    for h_key in ("halted", "is_halted"):
        for v in meta.get(f"__all_{h_key}__", []):
            parsed = _parse_bool_flag(v)
            if parsed is True:
                return _res(False, "EXCHANGE_STATUS", "EXPLICIT_HALT_FLAG")
            if parsed is None:
                return _res(False, "EXCHANGE_STATUS", "AMBIGUOUS_HALT_FLAG")
    if isinstance(infer_df, pd.DataFrame) and not infer_df.empty:
        for t_col in ("tradable", "is_tradable"):
            if t_col in infer_df.columns:
                parsed = _parse_bool_flag(infer_df[t_col].iloc[-1])
                if parsed is False:
                    return _res(False, "EXCHANGE_STATUS", "INFER_BAR_NOT_TRADABLE")
                if parsed is None:
                    return _res(False, "EXCHANGE_STATUS", "AMBIGUOUS_HALT_FLAG")
        for h_col in ("halted", "is_halted"):
            if h_col in infer_df.columns:
                parsed = _parse_bool_flag(infer_df[h_col].iloc[-1])
                if parsed is True:
                    return _res(False, "EXCHANGE_STATUS", "INFER_BAR_HALTED")
                if parsed is None:
                    return _res(False, "EXCHANGE_STATUS", "AMBIGUOUS_HALT_FLAG")

    # 2) Session status (explicit session_open flag when present)
    if "session_open" in meta and meta["session_open"] is not None:
        s_open = _parse_bool_flag(meta["session_open"])
        if s_open is False:
            return _res(False, "SESSION", "SESSION_CLOSED")
        if s_open is None:
            return _res(False, "SESSION", "AMBIGUOUS_SESSION_FLAG")

    # 3) Independent price check (latest infer bar cannot be overridden by stale positive pick close_price)
    if require_price_check:
        if has_infer_close and not _is_valid_pos_num(infer_last_close):
            return _res(False, "PRICE", "INFER_BAR_INVALID_CLOSE")
        if not has_infer_close and not _is_valid_pos_num(pick_px):
            return _res(False, "PRICE", "MISSING_OR_INVALID_PRICE")
        if has_infer_close and isinstance(infer_df, pd.DataFrame) and isinstance(infer_df.index, pd.DatetimeIndex) and decision_at is not None:
            dec_dt_p = parse_utc_datetime(decision_at, allow_naive_utc=True)
            last_idx = infer_df.index[-1]
            if dec_dt_p is not None:
                last_ts = last_idx.tz_convert("UTC").to_pydatetime() if last_idx.tzinfo is not None else last_idx.to_pydatetime().replace(tzinfo=dec_dt_p.tzinfo)
                if (dec_dt_p - last_ts).total_seconds() > float(max_price_age_days) * 86400.0:
                    return _res(False, "PRICE", "STALE_INFER_CLOSE")
        if has_infer_close and _is_valid_pos_num(infer_last_close) and not _is_valid_pos_num(pick_px):
            pick_px = infer_last_close

    # 4) FX check (shared validator; strictly separate valuation fallback FX from order FX; ISO allowlist & sanity check)
    if ccy and ccy not in ALLOWED_ISO_CURRENCIES:
        return _res(False, "FX", f"UNSUPPORTED_CURRENCY({ccy})")
    fx_out: Optional[float] = 1.0 if ccy == "KRW" else None
    if ccy and ccy != "KRW":
        m_fx_meta = meta.get("fx_meta") if isinstance(meta.get("fx_meta"), dict) else None
        m_fx = meta.get("fx_rate")
        _ref_fx = float(eff_usdkrw) if (ccy == "USD" and _is_valid_pos_num(eff_usdkrw)) else None
        if m_fx_meta is not None:
            _fx_r = validate_order_fx_record(
                currency=ccy,
                base_currency="KRW",
                meta=m_fx_meta,
                decision_at=decision_at,
                max_age_days=max_fx_age_days,
                require_timestamps=(strict_order_fx or str(m_fx_meta.get("source") or "") != "CALLER_DIRECT"),
                reject_caller_direct=strict_order_fx,
                strict_decision_tz=strict_order_fx,
                enforce_source_allowlist=strict_order_fx,
                reference_rate=_ref_fx,
            )
            if not _fx_r["ok"]:
                return _res(False, "FX", str(_fx_r["reason"]))
            fx_out = float(_fx_r["rate"])
        elif m_fx is not None:
            _has_ts_meta = strict_order_fx or any(
                meta.get(k) not in (None, "")
                for k in ("fx_observed_at", "fx_received_at", "fx_currency_pair", "fx_source")
            )
            _syn_meta = {
                "rate": m_fx,
                "currency_pair": meta.get("fx_currency_pair") or f"{ccy}KRW",
                "quote_unit": meta.get("fx_quote_unit", 1.0),
                "observed_at": meta.get("fx_observed_at"),
                "received_at": meta.get("fx_received_at"),
                "source": meta.get("fx_source") or ("" if strict_order_fx else "CALLER_DIRECT"),
                "is_fallback": meta.get("fx_is_fallback", False),
            }
            _fx_r = validate_order_fx_record(
                currency=ccy,
                base_currency="KRW",
                meta=_syn_meta,
                decision_at=decision_at,
                max_age_days=max_fx_age_days,
                require_timestamps=bool(_has_ts_meta),
                reject_caller_direct=strict_order_fx,
                strict_decision_tz=strict_order_fx,
                enforce_source_allowlist=strict_order_fx,
                reference_rate=_ref_fx,
            )
            if not _fx_r["ok"]:
                return _res(False, "FX", str(_fx_r["reason"]))
            fx_out = float(_fx_r["rate"])
        elif ccy == "USD":
            if not _is_valid_pos_num(eff_usdkrw):
                return _res(False, "FX", usdkrw_block_reason or "MISSING_USDKRW")
            fx_out = float(eff_usdkrw)  # type: ignore[arg-type]
        else:
            return _res(False, "FX", f"MISSING_FX({ccy})")

    # 5) Lot/limits pre-screen passed (downstream OMS performs exact share floor / ADV / cash checks)
    return _res(True, "ELIGIBLE", "OK", fx_out=fx_out)


def _resolve_as_of_date_str(eff_as_of: Any) -> str:
    if eff_as_of is not None:
        dt = parse_utc_datetime(eff_as_of, allow_naive_utc=True)
        if dt is not None:
            return dt.date().isoformat()
        raw = str(eff_as_of).strip()
        if len(raw) >= 10:
            try:
                return pd.Timestamp(raw[:10]).date().isoformat()
            except Exception:
                pass
    return datetime.now(timezone.utc).date().isoformat()


def _resolve_ema_state_db_path(cfg: Any, trade_db_path: Optional[str]) -> Optional[str]:
    if trade_db_path and str(trade_db_path).strip():
        return str(trade_db_path).strip()
    if cfg is not None:
        for attr in ("DB_DIR", "db_dir", "DATA_DIR", "data_dir"):
            val = getattr(cfg, attr, None)
            if val and str(val).strip():
                return os.path.join(str(val).strip(), "ema_score_state.db")
    env_dir = (os.environ.get("DB_DIR") or os.environ.get("DATA_DIR") or "").strip()
    if env_dir:
        return os.path.join(env_dir, "ema_score_state.db")
    return None


def _load_prior_ema_scores(db_path: Optional[str], account_id: str, as_of_date_str: str) -> Dict[str, float]:
    if not db_path or not os.path.exists(db_path):
        return {}
    try:
        conn = sqlite3.connect(str(db_path))
        try:
            tbl = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='portfolio_ema_score_state'"
            ).fetchone()
            if tbl is None:
                return {}
            prev_row = conn.execute(
                "SELECT as_of_date FROM portfolio_ema_score_state "
                "WHERE account_id = ? AND as_of_date < ? ORDER BY as_of_date DESC LIMIT 1",
                (account_id, as_of_date_str),
            ).fetchone()
            if not prev_row or not prev_row[0]:
                return {}
            rows = conn.execute(
                "SELECT symbol, ema_score FROM portfolio_ema_score_state "
                "WHERE account_id = ? AND as_of_date = ?",
                (account_id, str(prev_row[0])),
            ).fetchall()
            return {
                str(sym): float(val)
                for sym, val in rows
                if val is not None and math.isfinite(float(val))
            }
        finally:
            conn.close()
    except Exception as exc:
        logger.debug(f"[PortfolioOMSStage] Prior EMA state load skipped: {exc}")
        return {}


def _save_ema_scores(
    db_path: Optional[str],
    account_id: str,
    as_of_date_str: str,
    ema_scores: Mapping[str, float],
) -> None:
    if not db_path or not ema_scores:
        return
    clean = {
        str(k): float(v)
        for k, v in ema_scores.items()
        if v is not None and math.isfinite(float(v))
    }
    if not clean:
        return
    try:
        parent_dir = os.path.dirname(os.path.abspath(str(db_path)))
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS portfolio_ema_score_state (
                    account_id TEXT NOT NULL,
                    as_of_date TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    ema_score REAL NOT NULL,
                    PRIMARY KEY (account_id, as_of_date, symbol)
                )
                """
            )
            conn.execute(
                "DELETE FROM portfolio_ema_score_state WHERE account_id = ? AND as_of_date = ?",
                (account_id, as_of_date_str),
            )
            conn.executemany(
                "INSERT INTO portfolio_ema_score_state (account_id, as_of_date, symbol, ema_score) VALUES (?, ?, ?, ?)",
                [(account_id, as_of_date_str, sym, val) for sym, val in clean.items()],
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        logger.debug(f"[PortfolioOMSStage] EMA state save skipped: {exc}")


def _to_naive_date_index(idx: pd.Index) -> pd.DatetimeIndex:
    dt_idx = pd.to_datetime(idx, errors="coerce")
    if getattr(dt_idx, "tz", None) is not None:
        dt_idx = dt_idx.tz_convert("UTC").tz_localize(None)
    return dt_idx.normalize()


def _extract_positive_close_series(df: Any, end_ts: pd.Timestamp) -> Optional[pd.Series]:
    if not isinstance(df, pd.DataFrame) or df.empty:
        return None
    c_col = "Close" if "Close" in df.columns else ("close" if "close" in df.columns else None)
    if c_col is None:
        return None
    cl = df[c_col]
    if isinstance(cl, pd.DataFrame):
        cl = cl.iloc[:, 0]
    ser = pd.to_numeric(cl, errors="coerce")
    if isinstance(df.index, pd.DatetimeIndex):
        norm_idx = _to_naive_date_index(df.index)
        valid_idx = norm_idx.notna() & (norm_idx <= end_ts)
        ser = pd.Series(ser.to_numpy(dtype=np.float64), index=norm_idx).loc[valid_idx]
        ser = ser[~ser.index.duplicated(keep="last")].sort_index()
    ser = ser.mask(ser <= 0.0, np.nan).dropna()
    return ser if len(ser) >= 260 else None


def _compute_live_tsmom_sleeve(
    *,
    cfg: Any,
    infer_data_dict: Any,
    etf_prices: Dict[str, Any],
    indicator_infer: Any,
    as_of_date_str: str,
    w_tsmom_budget: float,
    enable_cond_ls: bool,
) -> Dict[str, Any]:
    if w_tsmom_budget <= 0.0:
        return {
            "status": "DISABLED_ZERO_BUDGET",
            "weights": {},
            "raw_weights": {},
            "gross_weight": 0.0,
            "short_exposure": 0.0,
            "crisis_active": False,
            "asset_count": 0,
            "ref_prices": {},
        }

    end_ts = pd.Timestamp(as_of_date_str).normalize()
    raw_cache_dir = getattr(cfg, "cache_30y_dir", None) if cfg is not None else None
    cache_30y = Path(str(raw_cache_dir)) if raw_cache_dir else _DEFAULT_CACHE_30Y

    closes: Dict[str, pd.Series] = {}
    for fname in _TSMOM_PANEL_FILES:
        p = cache_30y / fname
        if not p.exists():
            continue
        try:
            df_p = pd.read_parquet(p)
            ser = _extract_positive_close_series(df_p, end_ts)
            if ser is not None and len(ser) >= 300:
                closes[fname.replace("_panel.parquet", "")] = ser
        except Exception:
            continue

    if len(closes) < 4:
        for src_map in (etf_prices, infer_data_dict):
            if not isinstance(src_map, dict):
                continue
            for sym_k, df_k in src_map.items():
                key_l = str(sym_k).strip().lower()
                if key_l in closes:
                    continue
                ser = _extract_positive_close_series(df_k, end_ts)
                if ser is not None:
                    closes[key_l] = ser

    if len(closes) < 4:
        return {
            "status": "UNAVAILABLE_INSUFFICIENT_ASSETS",
            "weights": {},
            "raw_weights": {},
            "gross_weight": 0.0,
            "short_exposure": 0.0,
            "crisis_active": False,
            "asset_count": len(closes),
            "ref_prices": {},
        }

    px_df = pd.DataFrame(closes).sort_index().ffill()
    ref_prices = {
        str(col): float(px_df[col].dropna().iloc[-1])
        for col in px_df.columns
        if not px_df[col].dropna().empty and float(px_df[col].dropna().iloc[-1]) > 0.0
    }

    vix_s: Optional[pd.Series] = None
    vix3m_s: Optional[pd.Series] = None
    macro_path = cache_30y / "macro_extended_series.parquet"
    if macro_path.exists():
        try:
            mdf = pd.read_parquet(macro_path)
            if not mdf.empty:
                mdf_idx = _to_naive_date_index(mdf.index)
                mdf = mdf.copy()
                mdf.index = mdf_idx
                mdf = mdf.loc[mdf.index.notna() & (mdf.index <= end_ts)].sort_index()
                if "vix" in mdf.columns:
                    vx = pd.to_numeric(mdf["vix"], errors="coerce").mask(lambda s: s <= 0.0, np.nan).dropna()
                    if not vx.empty:
                        vix_s = vx
                if "vix3m" in mdf.columns:
                    v3 = pd.to_numeric(mdf["vix3m"], errors="coerce").mask(lambda s: s <= 0.0, np.nan).dropna()
                    if not v3.empty:
                        vix3m_s = v3
        except Exception:
            pass

    if vix_s is None and isinstance(indicator_infer, pd.DataFrame) and not indicator_infer.empty:
        ind_df = indicator_infer.copy()
        if isinstance(ind_df.index, pd.DatetimeIndex):
            ind_df.index = _to_naive_date_index(ind_df.index)
            ind_df = ind_df.loc[ind_df.index.notna() & (ind_df.index <= end_ts)].sort_index()
        for v_col in ("vix_raw", "vix"):
            if v_col in ind_df.columns:
                vx_cand = pd.to_numeric(ind_df[v_col], errors="coerce").mask(lambda s: s <= 0.0, np.nan).dropna()
                if not vx_cand.empty and float(vx_cand.median()) > 5.0:
                    vix_s = vx_cand
                    break

    _raw_lb = getattr(cfg, "tsmom_lookback_weights", _DEFAULT_TSMOM_LOOKBACK_WEIGHTS) if cfg is not None else _DEFAULT_TSMOM_LOOKBACK_WEIGHTS
    try:
        _lb_weights: Tuple[Tuple[int, float], ...] = tuple((int(lb), float(wt)) for lb, wt in _raw_lb)
        if not _lb_weights:
            _lb_weights = _DEFAULT_TSMOM_LOOKBACK_WEIGHTS
    except Exception:
        _lb_weights = _DEFAULT_TSMOM_LOOKBACK_WEIGHTS

    _raw_rebal_ema = getattr(cfg, "tsmom_rebal_ema_alpha", 0.50) if cfg is not None else 0.50
    try:
        _rebal_ema_alpha = float(_raw_rebal_ema)
        if not (math.isfinite(_rebal_ema_alpha) and 0.0 < _rebal_ema_alpha <= 1.0):
            _rebal_ema_alpha = 0.50
    except Exception:
        _rebal_ema_alpha = 0.50

    _raw_sig_mode = getattr(cfg, "tsmom_signal_mode", "sign") if cfg is not None else "sign"
    _sig_mode = str(_raw_sig_mode or "sign").strip().lower()
    if _sig_mode not in ("sign", "continuous_tanh"):
        _sig_mode = "sign"

    _raw_z_scale = getattr(cfg, "tsmom_trend_z_scale", 1.0) if cfg is not None else 1.0
    try:
        _z_scale = float(_raw_z_scale) if not isinstance(_raw_z_scale, bool) else 1.0
        if not (math.isfinite(_z_scale) and _z_scale > 0.0):
            _z_scale = 1.0
    except Exception:
        _z_scale = 1.0

    crisis_active = False
    lb_weights_applied = False
    rebal_ema_applied = False
    signal_mode_applied = False
    trend_z_scale_applied = False
    use_eq_bench = bool(getattr(cfg, "tsmom_crisis_equity_benchmark", False)) if cfg is not None else False
    if enable_cond_ls:
        has_vix_term = (vix_s is not None and not vix_s.empty) and (vix3m_s is not None and not vix3m_s.empty)
        eq_b = (
            (px_df["sp500"] if "sp500" in px_df.columns else (px_df["spy"] if "spy" in px_df.columns else None))
            if use_eq_bench
            else None
        )
        _cls_kwargs: Dict[str, Any] = {
            "vix": vix_s,
            "vix3m": vix3m_s,
            "equity_benchmark": eq_b,
            "vix_ratio_threshold": 1.05,
            "equity_sma_window": 200,
            "crisis_short_scale": (1.0 if has_vix_term else 0.0),
            "target_vol": 0.12,
            "max_gross_leverage": 1.80,
            "min_assets": 4,
        }
        _cls_params = inspect.signature(compute_conditional_ls_tsmom_weights).parameters
        _cls_accepts_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in _cls_params.values())
        if "lookback_weights" in _cls_params or _cls_accepts_kw:
            _cls_kwargs["lookback_weights"] = _lb_weights
            lb_weights_applied = True
        if "rebal_ema_alpha" in _cls_params or _cls_accepts_kw:
            _cls_kwargs["rebal_ema_alpha"] = _rebal_ema_alpha
            rebal_ema_applied = True
        if "signal_mode" in _cls_params or _cls_accepts_kw:
            _cls_kwargs["signal_mode"] = _sig_mode
            signal_mode_applied = True
        if "trend_z_scale" in _cls_params or _cls_accepts_kw:
            _cls_kwargs["trend_z_scale"] = _z_scale
            trend_z_scale_applied = True
        c_out = compute_conditional_ls_tsmom_weights(px_df, **_cls_kwargs)
        w_df = c_out["weights"]  # type: ignore[assignment]
        last_row = w_df.iloc[-1]  # type: ignore[union-attr]
        crisis_active = bool(c_out["crisis_active"].iloc[-1]) and has_vix_term  # type: ignore[union-attr]
        status_str = "OK_CONDITIONAL_LS" if has_vix_term else "OK_LONG_FLAT_NO_VIX3M"
    else:
        _lf_kwargs: Dict[str, Any] = {
            "allow_short": False,
            "target_vol": 0.12,
            "max_gross_leverage": 1.80,
            "min_assets": 4,
        }
        _lf_params = inspect.signature(compute_tsmom_sleeve_weights).parameters
        _lf_accepts_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in _lf_params.values())
        if "lookback_weights" in _lf_params or _lf_accepts_kw:
            _lf_kwargs["lookback_weights"] = _lb_weights
            lb_weights_applied = True
        if "signal_mode" in _lf_params or _lf_accepts_kw:
            _lf_kwargs["signal_mode"] = _sig_mode
            signal_mode_applied = True
        if "trend_z_scale" in _lf_params or _lf_accepts_kw:
            _lf_kwargs["trend_z_scale"] = _z_scale
            trend_z_scale_applied = True
        w_df = compute_tsmom_sleeve_weights(px_df, **_lf_kwargs)
        last_row = w_df.iloc[-1]
        status_str = "OK_LONG_FLAT"

    raw_weights = {
        str(k): round(float(v), 6)
        for k, v in last_row.items()
        if v is not None and math.isfinite(float(v)) and abs(float(v)) > 1e-8
    }
    scaled_weights = {
        k: round(v * float(w_tsmom_budget), 6)
        for k, v in raw_weights.items()
    }
    short_exp = round(sum(-min(0.0, v) for v in scaled_weights.values()), 6)
    gross_exp = round(sum(abs(v) for v in scaled_weights.values()), 6)
    return {
        "status": status_str,
        "weights": scaled_weights,
        "raw_weights": raw_weights,
        "gross_weight": gross_exp,
        "short_exposure": short_exp,
        "crisis_active": bool(crisis_active),
        "crisis_equity_benchmark": bool(use_eq_bench),
        "asset_count": int(px_df.shape[1]),
        "vix3m_available": bool(vix3m_s is not None and not vix3m_s.empty),
        "lookback_weights": _lb_weights,
        "lookback_weights_applied": lb_weights_applied,
        "rebal_ema_alpha": _rebal_ema_alpha,
        "rebal_ema_applied": rebal_ema_applied,
        "signal_mode": _sig_mode,
        "signal_mode_applied": signal_mode_applied,
        "trend_z_scale": _z_scale,
        "trend_z_scale_applied": trend_z_scale_applied,
        "ref_prices": ref_prices,
    }


def _load_causal_cd91_rate(cfg: Any, as_of_date_str: str) -> Tuple[Optional[float], Optional[str]]:
    raw_cd91 = getattr(cfg, "krw_cd91_path", None) if cfg is not None else None
    if raw_cd91:
        path = Path(str(raw_cd91))
    else:
        raw_cache_dir = getattr(cfg, "cache_30y_dir", None) if cfg is not None else None
        cache_30y = Path(str(raw_cache_dir)) if raw_cache_dir else _DEFAULT_CACHE_30Y
        path = cache_30y / "krw_cd91_fred.parquet"
    if not path.exists():
        return None, None
    try:
        kdf = pd.read_parquet(path)
        if "date_available" not in kdf.columns or "krw_cd91" not in kdf.columns:
            return None, None
        as_ts = pd.Timestamp(as_of_date_str).normalize()
        work = kdf.copy()
        work["date_available"] = pd.to_datetime(work["date_available"], errors="coerce").dt.normalize()
        work["rate_dec"] = pd.to_numeric(work["krw_cd91"], errors="coerce") / 100.0
        elig = work[(work["date_available"] <= as_ts) & work["rate_dec"].notna()].sort_values("date_available")
        if elig.empty:
            return None, None
        last = elig.iloc[-1]
        rate = float(np.clip(float(last["rate_dec"]), 0.0, 0.30))
        return round(rate, 6), str(pd.Timestamp(last["date_available"]).date())
    except Exception:
        return None, None


def _slice_df_causal(df: Any, eff_as_of: Any) -> Any:
    """Slice a DataFrame strictly <= eff_as_of without mutating caller data."""
    if eff_as_of is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    dec_dt = parse_utc_datetime(eff_as_of, allow_naive_utc=True)
    if dec_dt is None:
        return df
    if isinstance(df.index, pd.DatetimeIndex):
        if df.index.tz is not None:
            cut_ts = pd.Timestamp(dec_dt)
            return df.loc[df.index.tz_convert("UTC") <= cut_ts].copy()
        cut_date = pd.Timestamp(dec_dt.date())
        return df.loc[df.index.normalize() <= cut_date].copy()
    if "date" in df.columns:
        dt_col = pd.to_datetime(df["date"], errors="coerce")
        if getattr(dt_col.dt, "tz", None) is not None:
            cut_ts = pd.Timestamp(dec_dt)
            return df.loc[dt_col.dt.tz_convert("UTC") <= cut_ts].copy()
        cut_date = pd.Timestamp(dec_dt.date())
        return df.loc[dt_col.dt.normalize() <= cut_date].copy()
    return df


def _slice_prices_dict_causal(prices_dict: Any, eff_as_of: Any) -> Any:
    if not isinstance(prices_dict, dict):
        return prices_dict
    if eff_as_of is None:
        return dict(prices_dict)
    return {k: _slice_df_causal(v, eff_as_of) for k, v in prices_dict.items()}


def run_portfolio_and_oms_stage(
    *,
    cfg: Any,
    ensemble_df_merged: pd.DataFrame,
    infer_data_dict: Dict[str, Any],
    indicator_infer: Optional[pd.DataFrame],
    current_2d_regime: str,
    current_2d_regime_probs: Optional[Dict[str, float]],
    max_alloc: float,
    crisis_lvl: Any,
    usdkrw_report: Any,
    _trade_db_path: Optional[str],
    usdkrw_report_meta: Optional[Dict[str, Any]] = None,
    order_eligibility_out: Optional[List[Dict[str, Any]]] = None,
    as_of: Optional[Any] = None,
    strict_order_fx: bool = True,
    idempotency_key: Optional[str] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame, Any, float, float, List[Dict[str, Any]]]:
    """Run UnifiedPortfolioAllocator, 4Q defensive overlay, and ExecutionOMSEngine."""
    # V8 §3.2 #5 / V9 §2.1: lock account_id and configured initial_capital ONCE at stage entry.
    _eff_account_id = str(getattr(cfg, "account_id", None) or "DEFAULT_ACCOUNT")
    _cfg_capital = float(getattr(cfg, "portfolio_capital_krw", 100_000_000.0))
    _eff_as_of: Any = as_of if as_of is not None else getattr(cfg, "as_of", None)

    _raw_sleeve_mode = getattr(cfg, "live_sleeve_mode", None) if cfg is not None else None
    eff_sleeve_mode = str(_raw_sleeve_mode or "LEGACY_SINGLE").strip().upper()
    if eff_sleeve_mode not in _SLEEVE_BUDGETS:
        logger.warning(f"[PortfolioOMSStage] Unknown live_sleeve_mode={eff_sleeve_mode!r}; defaulting to LEGACY_SINGLE")
        eff_sleeve_mode = "LEGACY_SINGLE"
    w_core_budget, w_tsmom_budget, w_sat_budget = _SLEEVE_BUDGETS[eff_sleeve_mode]
    is_multi_sleeve = (eff_sleeve_mode != "LEGACY_SINGLE")
    _raw_core_mode = getattr(cfg, "core_engine_mode", None) if cfg is not None else None
    eff_core_engine_mode = str(_raw_core_mode or "BASE_D050").strip().upper()
    if eff_core_engine_mode not in ("BASE_D050", "SLSQP_COST_1_0X"):
        logger.warning(f"[PortfolioOMSStage] Unknown core_engine_mode={eff_core_engine_mode!r}; defaulting to BASE_D050")
        eff_core_engine_mode = "BASE_D050"
    _raw_loc_rule = getattr(cfg, "asset_location_rule", None) if cfg is not None else None
    eff_loc_rule = str(_raw_loc_rule or "F_LOC_SAT_CORE_TSMOM_IRP7030").strip().upper()
    if eff_loc_rule not in ("F_LOC_SAT_CORE_TSMOM_IRP7030", "F_LOC_SAT_FIRST_IRP7030"):
        logger.warning(
            f"[PortfolioOMSStage] Unknown asset_location_rule={eff_loc_rule!r}; "
            "defaulting to F_LOC_SAT_CORE_TSMOM_IRP7030"
        )
        eff_loc_rule = "F_LOC_SAT_CORE_TSMOM_IRP7030"
    _has_explicit_max_lev = (cfg is not None) and hasattr(cfg, "max_gross_leverage")
    eff_gross_cap = (
        min(1.45, max(0.0, float(getattr(cfg, "max_gross_leverage", 1.00))))
        if _has_explicit_max_lev
        else 1.45
    )
    _ema_db_path = _resolve_ema_state_db_path(cfg, _trade_db_path)

    _val_usdkrw_for_snapshot = float(usdkrw_report) if _is_valid_pos_num(usdkrw_report) else 0.0
    _eff_usdkrw, _eff_usdkrw_meta, _usdkrw_block_reason = _resolve_order_fx_meta(
        usdkrw_report, usdkrw_report_meta, decision_at=_eff_as_of, strict_order_fx=strict_order_fx,
    )
    _usdkrw_is_unreliable = (_eff_usdkrw is None) or bool(_eff_usdkrw_meta.get("is_fallback", False))
    _causal_infer_data_dict = _slice_prices_dict_causal(infer_data_dict, _eff_as_of)
    _causal_indicator_infer = _slice_df_causal(indicator_infer, _eff_as_of)
    # ── Institutional Portfolio Optimization (Unified Multi-Model Allocator) ──
    unified_alloc_df = pd.DataFrame()
    allocator_failed = False
    holdings_snapshot: Optional[Dict[str, Any]] = None
    _ext_max_alloc = float(max_alloc) if (max_alloc is not None and np.isfinite(float(max_alloc))) else 1.0
    try:
        from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator
        _curr_regime_str = str(current_2d_regime if 'current_2d_regime' in locals() else "BULL_LOW_VOL").upper()
        _probs_2d = current_2d_regime_probs if 'current_2d_regime_probs' in locals() and isinstance(current_2d_regime_probs, dict) else None
        if _probs_2d and sum(max(0.0, float(v)) for v in _probs_2d.values()) > 0:
            _tot_2d = sum(max(0.0, float(v)) for v in _probs_2d.values())
            _target_vol = 0.0
            _regime_max_alloc = 0.0
            for _rk, _rp in _probs_2d.items():
                _b_sub = UnifiedPortfolioAllocator.REGIME_ADAPTIVE_RISK_BUDGET.get(
                    str(_rk).upper(),
                    UnifiedPortfolioAllocator.REGIME_ADAPTIVE_RISK_BUDGET.get("SIDEWAYS_LOW_VOL", {})
                )
                _w_p = max(0.0, float(_rp)) / _tot_2d
                _target_vol += _w_p * float(_b_sub.get("target_vol", 0.12))
                _regime_max_alloc += _w_p * float(_b_sub.get("max_exposure", 0.90))
            _max_alloc = min(_ext_max_alloc, _regime_max_alloc)
        else:
            _budget_cfg = UnifiedPortfolioAllocator.REGIME_ADAPTIVE_RISK_BUDGET.get(
                _curr_regime_str,
                UnifiedPortfolioAllocator.REGIME_ADAPTIVE_RISK_BUDGET.get("SIDEWAYS_LOW_VOL", {})
            )
            _target_vol = float(_budget_cfg.get("target_vol", 0.12))
            _max_alloc = min(_ext_max_alloc, float(_budget_cfg.get("max_exposure", _ext_max_alloc)))
        logger.info(f"[PORTFOLIO OPTIMIZATION] Initializing UnifiedPortfolioAllocator with 30-year optimized budget for {_curr_regime_str}: target_vol={_target_vol:.1%}, max_exposure={_max_alloc:.1%}")

        _has_probs_2d = bool(_probs_2d and sum(max(0.0, float(v)) for v in _probs_2d.values()) > 0)
        unified_allocator = UnifiedPortfolioAllocator(
            target_volatility=_target_vol,
            default_max_total_allocation=_max_alloc,
            target_horizon=None,
            enable_dynamic_regime_leverage=False,
            regime_budget_already_applied=_has_probs_2d,
            config=cfg,
        )
        curr_holdings_dict: Dict[str, Any] = {}
        if _trade_db_path and os.path.exists(_trade_db_path):
            try:
                from src.execution.oms_engine import ExecutionOMSEngine
                _temp_oms = ExecutionOMSEngine(
                    db_path=_trade_db_path,
                    initial_capital=_cfg_capital,
                    account_id=_eff_account_id,
                )
                if hasattr(_temp_oms, "get_account_holdings_snapshot"):
                    _snap_px_map: Dict[str, float] = {}
                    if isinstance(_causal_infer_data_dict, dict):
                        for _ps_k, _ps_df in _causal_infer_data_dict.items():
                            try:
                                if _ps_df is None or _ps_df.empty:
                                    continue
                                _cl_s = _ps_df["Close"]
                                if isinstance(_cl_s, pd.DataFrame):
                                    _cl_s = _cl_s.iloc[:, 0]
                                _v_px = float(_cl_s.iloc[-1])
                                _snap_px_map[str(_ps_k)] = _v_px
                            except Exception:
                                continue
                    holdings_snapshot = _temp_oms.get_account_holdings_snapshot(
                        account_id=_eff_account_id,
                        prices=_snap_px_map or None,
                        as_of=_eff_as_of,
                        usdkrw_rate=_val_usdkrw_for_snapshot,
                        usdkrw_is_fallback=bool(_eff_usdkrw_meta.get("is_fallback", False)),
                        usdkrw_reliable=(not _usdkrw_is_unreliable),
                    )
                    if holdings_snapshot.get("ok", False):
                        _snap_acct = holdings_snapshot.get("account_id")
                        if _snap_acct and str(_snap_acct) != _eff_account_id:
                            logger.error(f"[Pipeline] Account mismatch in holdings snapshot: expected={_eff_account_id} got={_snap_acct}")
                            holdings_snapshot = {"ok": False, "error": f"ACCOUNT_MISMATCH({_snap_acct}!={_eff_account_id})", "holdings": {}}
                        else:
                            curr_holdings_dict = dict(holdings_snapshot["holdings"])
                            if _eff_as_of is None and holdings_snapshot.get("as_of_utc") is not None:
                                _eff_as_of = holdings_snapshot.get("as_of_utc")
                                _eff_usdkrw, _eff_usdkrw_meta, _usdkrw_block_reason = _resolve_order_fx_meta(
                                    usdkrw_report, usdkrw_report_meta, decision_at=_eff_as_of, strict_order_fx=strict_order_fx,
                                )
                                _causal_infer_data_dict = _slice_prices_dict_causal(infer_data_dict, _eff_as_of)
                                _causal_indicator_infer = _slice_df_causal(indicator_infer, _eff_as_of)
                    else:
                        logger.error(f"[Pipeline] Holdings snapshot failed (fail-closed): {holdings_snapshot.get('error')}")
                elif hasattr(_temp_oms, "get_current_holdings_details_from_db"):
                    curr_holdings_dict = _temp_oms.get_current_holdings_details_from_db()
                else:
                    curr_holdings_dict = _temp_oms.get_current_holdings_from_db()
            except Exception as _oms_e:
                logger.warning(f"[Pipeline] Failed to load current holdings from ExecutionOMSEngine: {_oms_e}")
                holdings_snapshot = {"ok": False, "error": str(_oms_e), "holdings": {}}

        _alloc_cap = _cfg_capital
        if holdings_snapshot is not None and holdings_snapshot.get("ok", False):
            _snap_nav = holdings_snapshot.get("nav_krw") if holdings_snapshot.get("nav_krw") is not None else holdings_snapshot.get("nav")
            if _snap_nav is not None and float(_snap_nav) > 0:
                _alloc_cap = float(_snap_nav)
        _live_rf_rate = 0.02
        try:
            _rf_src = _causal_indicator_infer if _causal_indicator_infer is not None else locals().get("macro_df")
            if _rf_src is not None and not getattr(_rf_src, "empty", True) and "us3m" in _rf_src.columns:
                _us3m_s = pd.to_numeric(_rf_src["us3m"], errors="coerce").dropna()
                if not _us3m_s.empty:
                    _live_rf_rate = float(np.clip(float(_us3m_s.iloc[-1]) / 100.0, 0.0, 0.15))
        except Exception:
            _live_rf_rate = 0.02

        _eff_as_of_date_str = _resolve_as_of_date_str(_eff_as_of)
        _prev_ema_scores = _load_prior_ema_scores(_ema_db_path, _eff_account_id, _eff_as_of_date_str)

        _raw_vol_cap_cfg = getattr(cfg, "slsqp_vol_scaled_max_cap", 0.1000) if cfg is not None else 0.1000
        try:
            _vol_cap_cfg = float(_raw_vol_cap_cfg) if not isinstance(_raw_vol_cap_cfg, bool) else 0.1000
            if not (math.isfinite(_vol_cap_cfg) and 0.05 <= _vol_cap_cfg <= 1.0):
                _vol_cap_cfg = 0.1000
        except (TypeError, ValueError):
            _vol_cap_cfg = 0.1000
        if is_multi_sleeve:
            _eff_vol_scaled_max_cap = max(
                0.05,
                min(_vol_cap_cfg, math.floor((0.05 / max(w_sat_budget, 0.01)) * 10_000) / 10_000),
            )
        else:
            _eff_vol_scaled_max_cap = _vol_cap_cfg

        _raw_lhc_cfg = getattr(cfg, "slsqp_loss_harvest_credit_scale", 0.0) if cfg is not None else 0.0
        try:
            _eff_lhc_scale = float(_raw_lhc_cfg) if not isinstance(_raw_lhc_cfg, bool) else 0.0
            if not (math.isfinite(_eff_lhc_scale) and 0.0 <= _eff_lhc_scale <= 1.0):
                _eff_lhc_scale = 0.0
        except (TypeError, ValueError):
            _eff_lhc_scale = 0.0

        _alloc_sig_params = inspect.signature(unified_allocator.allocate).parameters
        _alloc_accepts_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in _alloc_sig_params.values())
        _alloc_extra_kwargs: Dict[str, Any] = {}
        if "vol_scaled_max_cap" in _alloc_sig_params or _alloc_accepts_kw:
            _alloc_extra_kwargs["vol_scaled_max_cap"] = _eff_vol_scaled_max_cap
        if "loss_harvest_credit_scale" in _alloc_sig_params or _alloc_accepts_kw:
            _alloc_extra_kwargs["loss_harvest_credit_scale"] = _eff_lhc_scale

        unified_alloc_df = unified_allocator.allocate(
            predictions_df=ensemble_df_merged,
            prices_dict=_causal_infer_data_dict,
            total_portfolio_value=_alloc_cap,
            regime=(_probs_2d if _probs_2d else (current_2d_regime if 'current_2d_regime' in locals() else "BULL_LOW_VOL")),
            regime_probs=_probs_2d,
            current_holdings=curr_holdings_dict,
            top_n=30,
            base_currency="KRW",
            usd_krw=(None if _usdkrw_is_unreliable else float(_eff_usdkrw)),  # type: ignore[arg-type]
            include_cash_asset=bool(getattr(cfg, "include_cash_asset", True) if "cfg" in locals() and cfg is not None else True),
            risk_free_rate=_live_rf_rate,
            prev_ema_scores=_prev_ema_scores,
            **_alloc_extra_kwargs,
        )
        _cur_ema_scores = (getattr(unified_alloc_df, "attrs", {}) or {}).get("ema_scores")
        if isinstance(_cur_ema_scores, dict) and _cur_ema_scores:
            _save_ema_scores(_ema_db_path, _eff_account_id, _eff_as_of_date_str, _cur_ema_scores)

        if not unified_alloc_df.empty:
            raw_weight_map = dict(zip(unified_alloc_df['symbol'].astype(str), unified_alloc_df['weight'].astype(float)))
            if is_multi_sleeve:
                sat_weight_map = {k: round(float(v) * w_sat_budget, 6) for k, v in raw_weight_map.items()}
            else:
                sat_weight_map = raw_weight_map
            ensemble_df_merged['portfolio_weight'] = ensemble_df_merged['symbol'].astype(str).map(sat_weight_map).fillna(0.0)
            # Re-sort by portfolio_weight so top picks correspond to actual optimized allocations!
            sort_cols = ['portfolio_weight']
            for extra_col in ['ensemble_expected_return', 'ensemble_score']:
                if extra_col in ensemble_df_merged.columns:
                    sort_cols.append(extra_col)
            ensemble_df_merged = ensemble_df_merged.sort_values(by=sort_cols, ascending=[False] * len(sort_cols)).reset_index(drop=True)
            logger.info(
                f"[PORTFOLIO OPTIMIZATION] Injected {len(sat_weight_map)} weights "
                f"(mode={eff_sleeve_mode}, w_sat={w_sat_budget:.2f}) and re-sorted ensemble_df_merged"
            )
    except Exception as _p_opt_e:
        allocator_failed = True
        logger.error(f"[PORTFOLIO OPTIMIZATION] UnifiedPortfolioAllocator failed — blocking default 5% fallback buys: {_p_opt_e}")

    # ── Phase 5: 4-Quadrant Macro & Multi-Asset Safe-Haven Overlay (Stocks + Bonds + Gold + Commodities + FX) ──
    live_4q_state = None
    live_fx_hedge_ratio = 0.0
    live_safe_haven_weight = 0.0
    live_defensive_allocs: List[Dict[str, Any]] = []
    _etf_prices: Dict[str, Any] = {}
    _ind_src = _causal_indicator_infer if _causal_indicator_infer is not None else locals().get("macro_df", pd.DataFrame())
    try:
        from src.backtest.multi_asset_engine import FourQuadrantMacroEngine, MultiAssetPortfolioEngine

        _macro_det = MarketRegimeDetector()
        from src.data_layer.multi_asset_registry import get_defensive_symbols
        _def_syms = get_defensive_symbols()
        for _ds in _def_syms:
            if isinstance(_causal_infer_data_dict, dict) and _ds in _causal_infer_data_dict:
                _etf_prices[_ds] = _causal_infer_data_dict[_ds]
        # [RK-P0-2] Single SSOT 4Q macro engine shared with backtester (no live train-serve skew)
        live_4q_state = FourQuadrantMacroEngine.classify_from_dataframe(_ind_src, etf_prices=_etf_prices)
        if live_4q_state.get("is_fail_neutral"):
            live_4q_state["base_3d"] = _macro_det.predict_3d_macro_regime(_ind_src)
        _eq_weight_sum = float(ensemble_df_merged['portfolio_weight'].sum()) if 'portfolio_weight' in ensemble_df_merged.columns else 0.0

        # Fetch missing multi-asset ETF histories cleanly via GlobalMarketClient if online/available
        if len(_etf_prices) < len(_def_syms) and os.environ.get("HISTORICAL_OFFLINE", "").strip() != "1":
            try:
                _gmc = GlobalMarketClient()
                for _ds in _def_syms:
                    if _ds not in _etf_prices:
                        _hdf = _gmc.fetch_history(_ds, days=320)
                        if _hdf is not None and not getattr(_hdf, "empty", True):
                            _etf_prices[_ds] = _slice_df_causal(_hdf, _eff_as_of)
            except Exception as _etf_e:
                logger.warning(f"[PortfolioOMSStage] Multi-asset defensive ETF history fetch skipped: {_etf_e}")

        _usdkrw_arr = None
        if isinstance(_ind_src, pd.DataFrame) and not _ind_src.empty:
            for _fx_col in ("usdkrw", "usdkrw_raw"):
                if _fx_col in _ind_src.columns and not _ind_src[_fx_col].dropna().empty:
                    _usdkrw_arr = pd.to_numeric(_ind_src[_fx_col], errors="coerce").dropna().to_numpy(dtype=np.float64)
                    break

        _live_lev = eff_gross_cap
        _ma_live = MultiAssetPortfolioEngine(max_gross_leverage=_live_lev)
        live_defensive_allocs, live_fx_hedge_ratio, live_safe_haven_weight = _ma_live.build_live_defensive_allocations(
            quadrant_state=live_4q_state,
            current_equity_weight_sum=_eq_weight_sum,
            regime_2d=str(current_2d_regime if 'current_2d_regime' in locals() else "BULL_LOW_VOL"),
            etf_prices=_etf_prices,
            usdkrw_series=_usdkrw_arr,
            allow_bull_overlay=True,
            max_gross_leverage=_live_lev,
            enable_cta_inverse_hedge=True,
        )
        if is_multi_sleeve and live_defensive_allocs:
            _dom_q_str = str((live_4q_state or {}).get("dominant_quadrant", "")).upper()
            _reg_str_c = str(current_2d_regime or "").upper()
            _is_crisis_4q = ("CRISIS" in _reg_str_c) or (_dom_q_str == "Q4_DEFLATION_BUST")
            _core_target_cap = w_core_budget * eff_gross_cap
            _core_sleeve_cap = (
                min(max(0.0, eff_gross_cap - _eq_weight_sum), max(_core_target_cap, 0.55 * min(1.0, eff_gross_cap)))
                if _is_crisis_4q
                else min(max(0.0, eff_gross_cap - _eq_weight_sum), _core_target_cap)
            )
            _tot_def = sum(max(0.0, float(d.get("portfolio_weight", 0.0) or 0.0)) for d in live_defensive_allocs)
            if _tot_def > _core_sleeve_cap + 1e-9 and _tot_def > 0.0:
                _def_scale = _core_sleeve_cap / _tot_def
                for _d_rec in live_defensive_allocs:
                    _d_rec["portfolio_weight"] = round(float(_d_rec.get("portfolio_weight", 0.0) or 0.0) * _def_scale, 4)
                live_safe_haven_weight = round(sum(float(d.get("portfolio_weight", 0.0) or 0.0) for d in live_defensive_allocs), 4)
        if live_defensive_allocs:
            for _d_rec in live_defensive_allocs:
                if isinstance(_causal_infer_data_dict, dict) and _d_rec["symbol"] in _etf_prices:
                    _causal_infer_data_dict[_d_rec["symbol"]] = _etf_prices[_d_rec["symbol"]]
            logger.info(
                f"[MULTI-ASSET OVERLAY] Prepared {len(live_defensive_allocs)} defensive safe-haven allocations "
                f"(quadrant={live_4q_state.get('dominant_quadrant')}, safe_weight={live_safe_haven_weight:.1%}, "
                f"cash_weight={max(0.0, 1.0 - _eq_weight_sum - live_safe_haven_weight):.1%}, "
                f"corr_eb={live_4q_state.get('corr_eq_bond_60d', -0.25):+.2f}, fx_hedge={live_fx_hedge_ratio:.0%})"
            )
        if isinstance(live_4q_state, dict):
            live_4q_state["cash_weight"] = round(max(0.0, 1.0 - _eq_weight_sum - live_safe_haven_weight), 4)
    except Exception as _ma_live_e:
        logger.warning(f"[MULTI-ASSET OVERLAY] Live defensive multi-asset integration skipped cleanly: {_ma_live_e}")

    # ── Execution OMS Order Plan Generation & DB Logging ──
    try:
        from src.execution.oms_engine import ExecutionOMSEngine
        _oms_db_path = (
            _trade_db_path
            if '_trade_db_path' in locals() and _trade_db_path
            else os.environ.get(
                "TRADE_LOGS_DB_PATH",
                os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "trade_logs.db")),
            )
        )
        oms_engine = ExecutionOMSEngine(
            db_path=_oms_db_path,
            initial_capital=_cfg_capital,
            lot_size_krx=1,
            account_id=_eff_account_id,
            config=cfg,
        )
        # Select all positive weight allocations first (up to top 30), or fallback to top 20
        if 'portfolio_weight' in ensemble_df_merged.columns:
            pos_weight_df = ensemble_df_merged[ensemble_df_merged['portfolio_weight'] > 0.0]
            if len(pos_weight_df) >= 3:
                top_picks_dicts = pos_weight_df.head(30).to_dict(orient="records")
            else:
                top_picks_dicts = ensemble_df_merged.head(20).to_dict(orient="records")
        else:
            top_picks_dicts = ensemble_df_merged.head(20).to_dict(orient="records")

        # Enrich top picks with the latest observed close price so order plans
        # carry a real reference price (never the 1.0 fallback).
        _last_close_map = {}
        if _causal_infer_data_dict:
            for _sym, _sdf in _causal_infer_data_dict.items():
                try:
                    if _sdf is None or _sdf.empty:
                        continue
                    _cl = _sdf['Close']
                    if isinstance(_cl, pd.DataFrame):
                        _cl = _cl.iloc[:, 0]
                    _last_close_map[str(_sym)] = float(_cl.iloc[-1])
                except Exception:
                    continue
        _ens_ret_unit = getattr(ensemble_df_merged, 'attrs', {}).get('expected_return_unit')
        for _pick in top_picks_dicts:
            _p_sym = _pick.get('symbol')
            if _pick.get('close_price') is None and _p_sym is not None:
                _pick['close_price'] = _last_close_map.get(str(_p_sym), _pick.get('close'))
            if _ens_ret_unit and 'expected_return_unit' not in _pick:
                _pick['expected_return_unit'] = _ens_ret_unit
        _crisis_lvl_str = "NORMAL"
        if 'crisis_lvl' in locals() and crisis_lvl is not None:
            _crisis_lvl_str = getattr(crisis_lvl, 'value', str(crisis_lvl))
        # P0-2: Never fabricate uniform 5% weights when allocator failed or returned empty target!
        if allocator_failed or (holdings_snapshot is not None and not holdings_snapshot.get("ok", True)):
            logger.error("[OMS ENGINE] Aborting new risk-increasing order plans due to allocator or holdings snapshot failure.")
            return (
                ensemble_df_merged,
                unified_alloc_df,
                live_4q_state,
                live_fx_hedge_ratio,
                live_safe_haven_weight,
                live_defensive_allocs,
            )
        p_weights = ensemble_df_merged['portfolio_weight'] if 'portfolio_weight' in ensemble_df_merged.columns else pd.Series(0.0, index=ensemble_df_merged.index)
        weight_dict = dict(zip(ensemble_df_merged['symbol'], p_weights))
        _defensive_syms_set: set[str] = set()
        if 'live_defensive_allocs' in locals() and live_defensive_allocs:
            _top_syms_existing = {p.get('symbol') for p in top_picks_dicts if isinstance(p, dict)}
            _eq_sum_check = sum(float(v or 0.0) for v in weight_dict.values())
            _gross_cap = eff_gross_cap
            for _d_rec in live_defensive_allocs:
                _dsym = str(_d_rec.get("symbol", ""))
                _dw = float(_d_rec.get("portfolio_weight", 0.0))
                if _dsym:
                    _defensive_syms_set.add(_dsym)
                if _dsym and _dsym not in _top_syms_existing and _dw > 0:
                    _cur_gross = sum(abs(float(v or 0.0)) for v in weight_dict.values())
                    if _cur_gross + _dw > _gross_cap:
                        _dw = max(0.0, _gross_cap - _cur_gross)
                    if _dw > 0:
                        _d_copy = dict(_d_rec)
                        _d_copy["portfolio_weight"] = round(_dw, 4)
                        top_picks_dicts.append(_d_copy)
                        weight_dict[_dsym] = round(_dw, 4)
                        _top_syms_existing.add(_dsym)
            _ = _eq_sum_check

        # ── Multi-Sleeve Coordinator Plan (TSMOM + Drift-Trim + FX Netting + CD91 Sweep + Optional Futures Stack) ──
        _plan_as_of_date = _resolve_as_of_date_str(_eff_as_of)
        _tsmom_res: Dict[str, Any] = {
            "status": "SKIPPED_LEGACY_SINGLE" if not is_multi_sleeve else "DISABLED_ZERO_BUDGET",
            "weights": {},
            "raw_weights": {},
            "gross_weight": 0.0,
            "short_exposure": 0.0,
            "crisis_active": False,
            "asset_count": 0,
            "ref_prices": {},
        }
        if is_multi_sleeve and w_tsmom_budget > 0.0:
            try:
                _tsmom_res = _compute_live_tsmom_sleeve(
                    cfg=cfg,
                    infer_data_dict=_causal_infer_data_dict,
                    etf_prices=_etf_prices,
                    indicator_infer=_ind_src,
                    as_of_date_str=_plan_as_of_date,
                    w_tsmom_budget=w_tsmom_budget,
                    enable_cond_ls=bool(getattr(cfg, "enable_conditional_ls_tsmom", False)),
                )
            except Exception as _tsm_exc:
                logger.warning(f"[PortfolioOMSStage] TSMOM sleeve computation skipped cleanly: {_tsm_exc}")
                _tsmom_res["status"] = f"ERROR({type(_tsm_exc).__name__})"

        _dropped_short_weight = 0.0
        _dropped_short_keys: List[str] = []
        _unmapped_tsmom_keys: List[str] = []
        _unmapped_tsmom_weight = 0.0
        _missing_price_tsmom_keys: List[str] = []
        _tsmom_applied_weight = 0.0
        _inverse_etf_applied_weight = 0.0
        _inverse_etf_keys: List[str] = []
        _tsmom_capped_weight = 0.0
        _tsmom_target_gross = 0.0
        _uninvested_residual_weight = 0.0
        if is_multi_sleeve and _tsmom_res.get("weights"):
            _top_syms_now = {p.get("symbol") for p in top_picks_dicts if isinstance(p, dict)}
            for _tk, _tw_raw in _tsmom_res["weights"].items():
                _tw = float(_tw_raw)
                if not math.isfinite(_tw) or abs(_tw) <= 1e-6:
                    continue
                _tk_l = str(_tk).lower()
                _is_short_leg = (_tw < 0.0)
                _alloc_w = abs(_tw)
                _tsmom_target_gross += _alloc_w
                if _is_short_leg:
                    _etf_sym = _TSMOM_KEY_TO_INVERSE_ETF.get(_tk_l)
                    if not _etf_sym:
                        _dropped_short_weight += _alloc_w
                        _dropped_short_keys.append(str(_tk))
                        continue
                else:
                    _etf_sym = _TSMOM_KEY_TO_ETF.get(_tk_l)
                    if not _etf_sym:
                        _unmapped_tsmom_keys.append(str(_tk))
                        _unmapped_tsmom_weight += _alloc_w
                        continue
                _etf_df = _etf_prices.get(_etf_sym)
                if (_etf_df is None or getattr(_etf_df, "empty", True)) and isinstance(_causal_infer_data_dict, dict):
                    _etf_df = _causal_infer_data_dict.get(_etf_sym)
                if _etf_df is None or getattr(_etf_df, "empty", True):
                    _missing_price_tsmom_keys.append(f"{_tk}->{_etf_sym}")
                    if _is_short_leg:
                        _dropped_short_weight += _alloc_w
                        _dropped_short_keys.append(str(_tk))
                    continue
                _has_c, _c_px = _latest_infer_close(_etf_df)
                if not _has_c or not _is_valid_pos_num(_c_px):
                    _missing_price_tsmom_keys.append(f"{_tk}->{_etf_sym}")
                    if _is_short_leg:
                        _dropped_short_weight += _alloc_w
                        _dropped_short_keys.append(str(_tk))
                    continue
                _cur_gross = sum(abs(float(v or 0.0)) for v in weight_dict.values())
                _existing_w = float(weight_dict.get(_etf_sym, 0.0) or 0.0)
                _is_sh_etf = (_etf_sym in _TSMOM_SAFE_HAVEN_ETFS)
                _single_cap = 0.25 if _is_sh_etf else 0.10
                _room_gross = max(0.0, eff_gross_cap - _cur_gross)
                _room_cap = max(0.0, _single_cap - _existing_w)
                _add_w = min(_alloc_w, _room_gross, _room_cap)
                if _add_w < _alloc_w:
                    _tsmom_capped_weight += (_alloc_w - _add_w)
                if _add_w > 1e-4:
                    _tsmom_applied_weight += _add_w
                    if _is_short_leg:
                        _inverse_etf_applied_weight += _add_w
                        _inverse_etf_keys.append(f"{_tk}->{_etf_sym}")
                    if _is_sh_etf:
                        _defensive_syms_set.add(_etf_sym)
                    if _etf_sym in weight_dict or _etf_sym in _top_syms_now:
                        _new_w = round(_existing_w + _add_w, 4)
                        weight_dict[_etf_sym] = _new_w
                        for _p_rec in top_picks_dicts:
                            if isinstance(_p_rec, dict) and _p_rec.get("symbol") == _etf_sym:
                                _p_rec["portfolio_weight"] = _new_w
                                break
                    else:
                        _ts_pick = {
                            "symbol": _etf_sym,
                            "market": "SP500",
                            "currency": "USD",
                            "asset_class": _TSMOM_ASSET_CLASS_MAP.get(_etf_sym, "SAFE_HAVEN_TREASURY" if _is_sh_etf else "EQUITY_ETF"),
                            "is_safe_haven": _is_sh_etf,
                            "close_price": float(_c_px),
                            "portfolio_weight": round(_add_w, 4),
                            "sleeve": "TSMOM_INVERSE_HEDGE" if _is_short_leg else "TSMOM_DEFENSIVE",
                        }
                        top_picks_dicts.append(_ts_pick)
                        weight_dict[_etf_sym] = round(_add_w, 4)
                        _top_syms_now.add(_etf_sym)
            _uninvested_residual_weight = max(0.0, _tsmom_target_gross - _tsmom_applied_weight)
            if _dropped_short_weight > 1e-6 or _unmapped_tsmom_keys or _uninvested_residual_weight > 1e-4:
                logger.warning(
                    f"[PortfolioOMSStage] TSMOM live-vs-backtest gap: "
                    f"target_gross={_tsmom_target_gross:.4f}, applied={_tsmom_applied_weight:.4f}, "
                    f"inverse_applied={_inverse_etf_applied_weight:.4f} (keys={sorted(_inverse_etf_keys)}), "
                    f"dropped_short_weight={_dropped_short_weight:.4f} (keys={sorted(_dropped_short_keys)}), "
                    f"unmapped_tsmom_keys={sorted(_unmapped_tsmom_keys)} (weight={_unmapped_tsmom_weight:.4f}), "
                    f"missing_price_keys={sorted(_missing_price_tsmom_keys)}, "
                    f"capped_weight={_tsmom_capped_weight:.4f}, "
                    f"uninvested_residual_weight={_uninvested_residual_weight:.4f}"
                )

        if sum(abs(float(v or 0.0)) for v in weight_dict.values()) > eff_gross_cap + 1e-9:
            _tot_gw = sum(abs(float(v or 0.0)) for v in weight_dict.values())
            _g_scale = eff_gross_cap / _tot_gw if _tot_gw > 0.0 else 1.0
            weight_dict = {k: round(float(v) * _g_scale, 6) for k, v in weight_dict.items()}
            for _p_rec in top_picks_dicts:
                if isinstance(_p_rec, dict) and _p_rec.get("symbol") in weight_dict:
                    _p_rec["portfolio_weight"] = weight_dict[_p_rec["symbol"]]
        if holdings_snapshot is not None and holdings_snapshot.get("ok", False):
            # Preserve exact integer quantity/shares (never round weight and truncate 1 share -> 0!)
            curr_holdings: Dict[str, Any] = {s: dict(info) for s, info in holdings_snapshot["holdings"].items()}
        else:
            try:
                curr_holdings = oms_engine.get_current_holdings_from_db(account_id=_eff_account_id)
            except TypeError:
                curr_holdings = oms_engine.get_current_holdings_from_db()

        _non_tradable_syms: set[str] = set()
        _infer_dict = _causal_infer_data_dict if isinstance(_causal_infer_data_dict, dict) else {}
        _snap_holdings_map: Dict[str, Dict[str, Any]] = (
            dict(holdings_snapshot.get("holdings") or {})
            if (holdings_snapshot is not None and holdings_snapshot.get("ok", False))
            else {}
        )
        _elig_records: List[Dict[str, Any]] = []

        # Single ordered eligibility check across top_picks_dicts (candidates)
        for _pick in top_picks_dicts:
            if not isinstance(_pick, dict):
                continue
            _psym = str(_pick.get("symbol") or "").strip()
            if not _psym:
                continue
            _snap_p = _snap_holdings_map.get(_psym)
            _merged_p = _merge_symbol_meta(_pick, _snap_p)
            _ev_p = _evaluate_order_eligibility(
                symbol=_psym,
                source_role="CANDIDATE_AND_HOLDING" if _snap_p else "CANDIDATE",
                meta=_merged_p,
                infer_df=_infer_dict.get(_psym),
                eff_usdkrw=_eff_usdkrw,
                usdkrw_block_reason=_usdkrw_block_reason,
                decision_at=_eff_as_of,
                strict_order_fx=strict_order_fx,
            )
            _elig_records.append(_ev_p)
            if not _ev_p["eligible"]:
                _non_tradable_syms.add(_psym)
                logger.warning(f"[OMS ENGINE] Marking {_psym} non-tradable ({_ev_p['stage']}:{_ev_p['reason']}); keeping any existing holding in risk accounting.")
            else:
                if _pick.get("currency") in (None, "") and _ev_p["currency"]:
                    _pick["currency"] = _ev_p["currency"]
                if _ev_p["infer_last_close"] is not None and not _is_valid_pos_num(_pick.get("close_price")):
                    _pick["close_price"] = _ev_p["infer_last_close"]

        # Phase 101 (F478): Rebalance Liquidation Guarantee (skipping non-tradable holdings!)
        # Merge authoritative snapshot metadata (currency, is_halted, fx_rate) so holding-only symbols cannot bypass gates.
        top_symbols = {p.get('symbol') for p in top_picks_dicts if isinstance(p, dict)}
        if curr_holdings:
            for h_sym in curr_holdings.keys():
                _h_str = str(h_sym)
                if h_sym not in top_symbols:
                    h_row = ensemble_df_merged[ensemble_df_merged['symbol'] == h_sym] if ('ensemble_df_merged' in locals() and not ensemble_df_merged.empty) else pd.DataFrame()
                    h_dict = h_row.iloc[0].to_dict() if not h_row.empty else {}
                    _snap_h = _snap_holdings_map.get(_h_str) or _snap_holdings_map.get(h_sym)
                    _merged_h = _merge_symbol_meta(h_dict, _snap_h)
                    _h_px = _merged_h.get("close_price")
                    if not _is_valid_pos_num(_h_px):
                        _h_px = _last_close_map.get(_h_str, _merged_h.get("close", _merged_h.get("current_price")))
                    if _is_valid_pos_num(_h_px) and _merged_h.get("close_price") is None:
                        _merged_h["close_price"] = float(_h_px)
                    _ev_h = _evaluate_order_eligibility(
                        symbol=_h_str,
                        source_role="HOLDING_ONLY",
                        meta=_merged_h,
                        infer_df=_infer_dict.get(_h_str),
                        eff_usdkrw=_eff_usdkrw,
                        usdkrw_block_reason=_usdkrw_block_reason,
                        decision_at=_eff_as_of,
                        strict_order_fx=strict_order_fx,
                    )
                    _elig_records.append(_ev_h)
                    if _h_str in _non_tradable_syms or not _ev_h["eligible"]:
                        _non_tradable_syms.add(_h_str)
                        logger.warning(
                            f"[OMS ENGINE] Holding {_h_str} kept in risk accounting without forced liquidation "
                            f"(reason={_ev_h['stage']}:{_ev_h['reason']})."
                        )
                        continue
                    weight_dict[h_sym] = 0.0
                    _out_h = dict(h_dict) if h_dict else {"symbol": h_sym, "reason": "REBALANCE_LIQUIDATION_DROPPED_TOP30"}
                    _out_h["portfolio_weight"] = 0.0
                    _out_h["action"] = "SELL"
                    _out_h["close_price"] = float(_ev_h["infer_last_close"] if _ev_h["infer_last_close"] is not None else _ev_h["close_price"])
                    if _ev_h["currency"] and not _out_h.get("currency"):
                        _out_h["currency"] = _ev_h["currency"]
                    if _ens_ret_unit and 'expected_return_unit' not in _out_h:
                        _out_h['expected_return_unit'] = _ens_ret_unit
                    top_picks_dicts.append(_out_h)
                    top_symbols.add(h_sym)

        # Also evaluate pending-only symbols if present in snapshot so the union matches V7 §3.1
        if holdings_snapshot is not None and holdings_snapshot.get("ok", False):
            _pend_syms = set(holdings_snapshot.get("reserved_buy_qty", {}).keys()) | set(holdings_snapshot.get("reserved_sell_qty", {}).keys())
            for _ps in sorted(_pend_syms - top_symbols - set(_non_tradable_syms)):
                _ps_str = str(_ps)
                _ev_pend = _evaluate_order_eligibility(
                    symbol=_ps_str,
                    source_role="PENDING_ONLY",
                    meta=_merge_symbol_meta(None, _snap_holdings_map.get(_ps_str)),
                    infer_df=_infer_dict.get(_ps_str),
                    eff_usdkrw=_eff_usdkrw,
                    usdkrw_block_reason=_usdkrw_block_reason,
                    decision_at=_eff_as_of,
                    strict_order_fx=strict_order_fx,
                )
                _elig_records.append(_ev_pend)
                if not _ev_pend["eligible"]:
                    _non_tradable_syms.add(_ps_str)

        if isinstance(order_eligibility_out, list):
            order_eligibility_out.extend(_elig_records)

        # V8 §3.2 #4-#5: if snapshot NAV is unreliable (e.g. held JPY with missing JPYKRW FX), abort account-wide new plans!
        if holdings_snapshot is not None and holdings_snapshot.get("ok", False) and holdings_snapshot.get("nav_reliable") is False:
            logger.error(
                f"[OMS ENGINE] Aborting account {_eff_account_id} order plans: NAV unreliable "
                f"reasons={holdings_snapshot.get('nav_unreliable_reasons')}"
            )
            return (
                ensemble_df_merged,
                unified_alloc_df,
                live_4q_state,
                live_fx_hedge_ratio,
                live_safe_haven_weight,
                live_defensive_allocs,
            )

        # UnifiedPortfolioAllocator already performed Leland dynamic buffer bands and regime/crisis scaling.
        # V9 §2.1: pass the exact SAME snapshot NAV and available_cash_krw (0.0 stays 0.0, never None!).
        _applied_leland_in_alloc = ('unified_alloc_df' in locals() and not unified_alloc_df.empty)
        _eff_avail_cash: Optional[float] = None
        if holdings_snapshot is not None and holdings_snapshot.get("ok", False):
            if holdings_snapshot.get("available_cash_krw") is not None:
                _eff_avail_cash = float(holdings_snapshot["available_cash_krw"])
            elif holdings_snapshot.get("available_cash") is not None:
                _eff_avail_cash = float(holdings_snapshot["available_cash"])
            elif holdings_snapshot.get("cash_krw") is not None:
                _res_c = float(holdings_snapshot.get("reserved_cash_krw", 0.0) or 0.0)
                _eff_avail_cash = max(0.0, float(holdings_snapshot["cash_krw"]) - _res_c)
        _eff_nav = _alloc_cap
        _drift_trim_orders: Dict[str, float] = {}
        _applied_trim_orders: Dict[str, float] = {}
        if bool(getattr(cfg, "enable_daily_drift_trim", False)) and curr_holdings:
            _slsqp_cap_cfg = float(getattr(cfg, "slsqp_hard_cap", 0.10))
            _dt_cap = (w_sat_budget * _slsqp_cap_cfg) if is_multi_sleeve else _slsqp_cap_cfg
            _dt_trig = float(getattr(cfg, "drift_trim_trigger_mult", 1.20))
            _dt_targ = float(getattr(cfg, "drift_trim_target_mult", 1.00))
            if _dt_cap > 0.0 and _dt_targ > 0.0 and _dt_trig >= _dt_targ:
                _held_sat_w: Dict[str, float] = {}
                for _hs, _hinfo in curr_holdings.items():
                    if str(_hs) in _defensive_syms_set:
                        continue
                    if isinstance(_hinfo, (int, float)):
                        _hw = float(_hinfo)
                    elif isinstance(_hinfo, dict):
                        if _hinfo.get("weight") is not None:
                            _hw = float(_hinfo["weight"])
                        else:
                            _hq = float(_hinfo.get("quantity") or _hinfo.get("shares") or 0.0)
                            _hp = float(_hinfo.get("current_price") or _hinfo.get("entry_price") or 0.0)
                            _hw = (_hq * _hp / _eff_nav) if _eff_nav > 0 else 0.0
                    else:
                        _hw = 0.0
                    if math.isfinite(_hw) and _hw > 0.0:
                        _held_sat_w[str(_hs)] = _hw
                if _held_sat_w:
                    _drift_trim_orders = compute_daily_drift_trim_orders(
                        _held_sat_w,
                        _dt_cap,
                        trigger_mult=_dt_trig,
                        target_mult=_dt_targ,
                        locked_symbols=_non_tradable_syms or None,
                    )
                    # Promote drift trims into live target weights (weight_dict + top_picks_dicts).
                    # compute_daily_drift_trim_orders() returns positive weight_to_sell magnitudes.
                    for _trim_sym, _trim_sell_w in _drift_trim_orders.items():
                        _sell_amt = float(_trim_sell_w or 0.0)
                        if not math.isfinite(_sell_amt) or _sell_amt <= 0.0:
                            continue
                        _cur_held_w = _held_sat_w.get(str(_trim_sym), 0.0)
                        _base_tgt = float(weight_dict.get(_trim_sym, _cur_held_w) or 0.0)
                        _trim_cap_tgt = max(0.0, _cur_held_w - _sell_amt)
                        _new_tgt = round(min(_base_tgt, _trim_cap_tgt), 4)
                        if _new_tgt < _base_tgt - 1e-6 or str(_trim_sym) not in weight_dict:
                            weight_dict[str(_trim_sym)] = _new_tgt
                            _applied_trim_orders[str(_trim_sym)] = round(_new_tgt - _base_tgt, 6)
                            _found_tp = False
                            for _p_rec in top_picks_dicts:
                                if isinstance(_p_rec, dict) and str(_p_rec.get("symbol")) == str(_trim_sym):
                                    _p_rec["portfolio_weight"] = _new_tgt
                                    _found_tp = True
                                    break
                            if not _found_tp:
                                _h_meta = curr_holdings.get(_trim_sym)
                                _h_px = _last_close_map.get(str(_trim_sym))
                                if not _is_valid_pos_num(_h_px) and isinstance(_h_meta, dict):
                                    _h_px = _h_meta.get("current_price") or _h_meta.get("entry_price")
                                top_picks_dicts.append({
                                    "symbol": str(_trim_sym),
                                    "market": (_h_meta.get("market") if isinstance(_h_meta, dict) else None) or ("KOSPI" if _infer_symbol_currency(str(_trim_sym)) == "KRW" else "SP500"),
                                    "currency": _infer_symbol_currency(str(_trim_sym), _h_meta.get("market") if isinstance(_h_meta, dict) else None),
                                    "close_price": float(_h_px) if _is_valid_pos_num(_h_px) else 0.0,
                                    "portfolio_weight": _new_tgt,
                                    "sleeve": "DRIFT_TRIM",
                                })

        # Multi-sleeve Gate-3 guard for held positions in [0.050, 0.054] drift band:
        # cap non-trim / non-SELL equity weight increases at <= 0.05 while leaving held-drift holds/trims intact.
        if is_multi_sleeve and weight_dict:
            def _resolve_held_weight_for_gate3(sym_key: str) -> float:
                if not curr_holdings:
                    return 0.0
                _base_k = str(sym_key).split(".")[0]
                _h_obj_g = None
                for _ck_g in (str(sym_key), _base_k, f"{_base_k}.KS", f"{_base_k}.KQ"):
                    if _ck_g in curr_holdings:
                        _h_obj_g = curr_holdings[_ck_g]
                        break
                if _h_obj_g is None:
                    return 0.0
                if isinstance(_h_obj_g, (int, float)):
                    _hw_g = float(_h_obj_g)
                    return _hw_g if math.isfinite(_hw_g) and _hw_g > 0.0 else 0.0
                if isinstance(_h_obj_g, dict):
                    if _h_obj_g.get("weight") is not None:
                        _hw_g = float(_h_obj_g["weight"])
                        return _hw_g if math.isfinite(_hw_g) and _hw_g > 0.0 else 0.0
                    if _is_valid_pos_num(_h_obj_g.get("market_value_krw")) and _eff_nav > 0.0:
                        return float(_h_obj_g["market_value_krw"]) / _eff_nav
                    _hq_g = float(_h_obj_g.get("quantity") or _h_obj_g.get("shares") or 0.0)
                    _hp_g = float(_h_obj_g.get("current_price") or _h_obj_g.get("entry_price") or 0.0)
                    if _hq_g > 0.0 and _hp_g > 0.0 and _eff_nav > 0.0:
                        _hccy_g = str(_h_obj_g.get("currency") or _infer_symbol_currency(str(sym_key), _h_obj_g.get("market"))).upper().strip()
                        _fx_g = 1.0 if _hccy_g == "KRW" else (float(_eff_usdkrw) if (_hccy_g == "USD" and _is_valid_pos_num(_eff_usdkrw)) else 1.0)
                        return (_hq_g * _hp_g * _fx_g) / _eff_nav
                return 0.0

            for _eq_sym in list(weight_dict.keys()):
                _eq_s = str(_eq_sym)
                if _eq_s in _defensive_syms_set or _eq_s in _applied_trim_orders:
                    continue
                _w_tgt = float(weight_dict.get(_eq_sym, 0.0) or 0.0)
                if not math.isfinite(_w_tgt) or _w_tgt <= 0.05 + 1e-9:
                    continue
                _cur_hw = _resolve_held_weight_for_gate3(_eq_s)
                if _cur_hw <= 0.05 + 1e-9 or _w_tgt > _cur_hw + 1e-6:
                    weight_dict[_eq_sym] = 0.05
                    for _p_rec in top_picks_dicts:
                        if isinstance(_p_rec, dict) and str(_p_rec.get("symbol")) == _eq_s:
                            _p_rec["portfolio_weight"] = 0.05
                    if isinstance(ensemble_df_merged, pd.DataFrame) and not ensemble_df_merged.empty and "portfolio_weight" in ensemble_df_merged.columns:
                        ensemble_df_merged.loc[ensemble_df_merged["symbol"].astype(str) == _eq_s, "portfolio_weight"] = 0.05

        _fx_netting_plan: Dict[str, Any] = {}
        try:
            _all_fx_syms = sorted(set(str(k) for k in weight_dict) | set(str(k) for k in curr_holdings))
            _deltas_krw: Dict[str, float] = {}
            _sym_ccy_map: Dict[str, str] = {}
            _ens_ccy_lookup: Dict[str, str] = {}
            _ens_mkt_lookup: Dict[str, str] = {}
            if isinstance(ensemble_df_merged, pd.DataFrame) and not ensemble_df_merged.empty and "symbol" in ensemble_df_merged.columns:
                for _, _er in ensemble_df_merged.iterrows():
                    _er_sym = str(_er["symbol"])
                    if _er.get("currency"):
                        _ens_ccy_lookup[_er_sym] = str(_er["currency"]).upper().strip()
                    if _er.get("market"):
                        _ens_mkt_lookup[_er_sym] = str(_er["market"]).upper().strip()
            for _fs in _all_fx_syms:
                _tgt_w = float(weight_dict.get(_fs, 0.0) or 0.0)
                _h_obj = curr_holdings.get(_fs)
                if isinstance(_h_obj, (int, float)):
                    _cur_w = float(_h_obj)
                elif isinstance(_h_obj, dict):
                    if _h_obj.get("weight") is not None:
                        _cur_w = float(_h_obj["weight"])
                    else:
                        _hq = float(_h_obj.get("quantity") or _h_obj.get("shares") or 0.0)
                        _hp = float(_h_obj.get("current_price") or _h_obj.get("entry_price") or 0.0)
                        _cur_w = (_hq * _hp / _eff_nav) if _eff_nav > 0 else 0.0
                else:
                    _cur_w = 0.0
                _deltas_krw[_fs] = (_tgt_w - _cur_w) * _eff_nav
                _ccy_s = _ens_ccy_lookup.get(_fs)
                if not _ccy_s:
                    _h_mkt = _h_obj.get("market") if isinstance(_h_obj, dict) else None
                    _ccy_s = _infer_symbol_currency(_fs, _h_mkt or _ens_mkt_lookup.get(_fs))
                _sym_ccy_map[_fs] = _ccy_s
            _fx_netting_plan = net_same_currency_rebalance_fx(_deltas_krw, _sym_ccy_map, base_currency="KRW")
        except Exception as _fxn_exc:
            logger.debug(f"[PortfolioOMSStage] FX netting skipped: {_fxn_exc}")

        _cd91_sweep_plan: Dict[str, Any] = {
            "enabled": bool(getattr(cfg, "enable_cd91_idle_cash_sweep", False)),
            "execution_mode": "LIVE_ORDER_PLAN" if bool(getattr(cfg, "enable_cd91_idle_cash_sweep", False)) else "DISABLED",
            "status": "DISABLED",
            "rate_decimal": None,
            "date_available": None,
            "sweep_symbol": None,
            "sweep_currency": None,
            "applied_weight": 0.0,
        }
        _cur_gross_pre_sweep = sum(abs(float(v or 0.0)) for v in weight_dict.values())
        _idle_cash_w = max(0.0, min(1.0, eff_gross_cap) - _cur_gross_pre_sweep)
        _cd91_sweep_plan["idle_cash_weight"] = round(_idle_cash_w, 6)
        _cd91_sweep_plan["idle_cash_krw"] = round(_idle_cash_w * _eff_nav)
        if _cd91_sweep_plan["enabled"]:
            _cd91_dec, _cd91_dt = _load_causal_cd91_rate(cfg, _plan_as_of_date)
            _cd91_sweep_plan["rate_decimal"] = _cd91_dec
            _cd91_sweep_plan["date_available"] = _cd91_dt
            if _cd91_dec is not None:
                _cd91_sweep_plan["est_annual_yield_krw"] = round(_idle_cash_w * _eff_nav * float(_cd91_dec))

            # Auto-select sweep ETF by account / idle-cash currency: KRW -> 459580.KS, USD -> BIL
            _snap_sw = holdings_snapshot if isinstance(holdings_snapshot, dict) else {}
            _pref_ccy = str(_snap_sw.get("idle_cash_currency") or _snap_sw.get("account_currency") or "").upper().strip()
            if _pref_ccy not in ("KRW", "USD"):
                _c_usd = _snap_sw.get("cash_usd")
                _c_krw = _snap_sw.get("cash_krw")
                if _c_usd is not None and _c_krw is not None and _is_valid_pos_num(_eff_usdkrw):
                    _pref_ccy = "USD" if (float(_c_usd or 0.0) * float(_eff_usdkrw)) > float(_c_krw or 0.0) else "KRW"
                else:
                    _w_krw = sum(abs(float(v or 0.0)) for k, v in weight_dict.items() if _sym_ccy_map.get(str(k), _infer_symbol_currency(str(k))) == "KRW")
                    _w_usd = sum(abs(float(v or 0.0)) for k, v in weight_dict.items() if _sym_ccy_map.get(str(k), _infer_symbol_currency(str(k))) == "USD")
                    _pref_ccy = "USD" if _w_usd > _w_krw else "KRW"
            _ccy_order = [_pref_ccy, "USD" if _pref_ccy == "KRW" else "KRW"]

            def _lookup_sweep_px(_sym_cand: str) -> Optional[float]:
                _df_cand = _etf_prices.get(_sym_cand)
                if (_df_cand is None or getattr(_df_cand, "empty", True)) and isinstance(_causal_infer_data_dict, dict):
                    _df_cand = _causal_infer_data_dict.get(_sym_cand)
                if _df_cand is not None and not getattr(_df_cand, "empty", True):
                    _hc, _cp = _latest_infer_close(_df_cand)
                    if _hc and _is_valid_pos_num(_cp):
                        return float(_cp)
                _lp = _last_close_map.get(_sym_cand)
                return float(_lp) if _is_valid_pos_num(_lp) else None

            if _idle_cash_w <= 0.005:
                _cd91_sweep_plan["status"] = "NO_IDLE_CASH"
            else:
                _chosen_sym: Optional[str] = None
                _chosen_ccy: Optional[str] = None
                _chosen_mkt: Optional[str] = None
                _chosen_px: Optional[float] = None
                for _ccy_cand in _ccy_order:
                    _sym_cand, _mkt_cand = _CASH_SWEEP_ETFS[_ccy_cand]
                    if _ccy_cand == "USD" and _usdkrw_is_unreliable and strict_order_fx:
                        continue
                    _px_cand = _lookup_sweep_px(_sym_cand)
                    if _is_valid_pos_num(_px_cand):
                        _chosen_sym, _chosen_ccy, _chosen_mkt, _chosen_px = _sym_cand, _ccy_cand, _mkt_cand, float(_px_cand)
                        break
                if _chosen_sym is None or _chosen_px is None:
                    _cd91_sweep_plan["execution_mode"] = "ADVISORY_ONLY_NO_PRICE"
                    _cd91_sweep_plan["status"] = "SKIPPED_NO_SWEEP_ETF_PRICE"
                else:
                    _ex_sw = float(weight_dict.get(_chosen_sym, 0.0) or 0.0)
                    _add_sw = min(_idle_cash_w, max(0.0, 0.25 - _ex_sw), max(0.0, eff_gross_cap - _cur_gross_pre_sweep))
                    if _add_sw > 0.005:
                        _new_sw = round(_ex_sw + _add_sw, 4)
                        weight_dict[_chosen_sym] = _new_sw
                        _defensive_syms_set.add(_chosen_sym)
                        _found_sw = False
                        for _p_rec in top_picks_dicts:
                            if isinstance(_p_rec, dict) and str(_p_rec.get("symbol")) == _chosen_sym:
                                _p_rec["portfolio_weight"] = _new_sw
                                _found_sw = True
                                break
                        if not _found_sw:
                            top_picks_dicts.append({
                                "symbol": _chosen_sym,
                                "market": _chosen_mkt,
                                "currency": _chosen_ccy,
                                "asset_class": "SAFE_HAVEN_CASH",
                                "is_safe_haven": True,
                                "close_price": float(_chosen_px),
                                "portfolio_weight": _new_sw,
                                "sleeve": "CASH_SWEEP",
                            })
                        _cd91_sweep_plan["execution_mode"] = "LIVE_ORDER_PLAN"
                        _cd91_sweep_plan["status"] = "APPLIED"
                        _cd91_sweep_plan["sweep_symbol"] = _chosen_sym
                        _cd91_sweep_plan["sweep_currency"] = _chosen_ccy
                        _cd91_sweep_plan["applied_weight"] = round(_add_sw, 6)
                    else:
                        _cd91_sweep_plan["status"] = "CAPPED_AT_SAFE_HAVEN_LIMIT"
                        _cd91_sweep_plan["sweep_symbol"] = _chosen_sym
                        _cd91_sweep_plan["sweep_currency"] = _chosen_ccy

        _futures_plan: Optional[Dict[str, Any]] = None
        if bool(getattr(cfg, "enable_futures_stack_routing", False)):
            try:
                from src.execution.futures_stack_router import build_futures_stack_plan
                _fut_targets: Dict[str, float] = {}
                _fut_ref_px_raw: Dict[str, float] = {}
                for _tk, _tw in (_tsmom_res.get("weights") or {}).items():
                    _f_key = _TSMOM_KEY_TO_FUTURES_SLEEVE.get(str(_tk).lower())
                    if _f_key and abs(float(_tw)) > 1e-6:
                        _fut_targets[_f_key] = _fut_targets.get(_f_key, 0.0) + float(_tw)
                        if _tk in (_tsmom_res.get("ref_prices") or {}):
                            _fut_ref_px_raw[_f_key] = float(_tsmom_res["ref_prices"][_tk])
                for _d_rec in (live_defensive_allocs or []):
                    _ds = str(_d_rec.get("symbol", "")).upper()
                    _dw = float(_d_rec.get("portfolio_weight", 0.0) or 0.0)
                    _d_key = {"SPY": "SP500", "QQQ": "NASDAQ", "IEF": "IEF", "TLT": "TLT", "GLD": "GOLD", "069500.KS": "KOSPI", "148070.KS": "KTB_10Y"}.get(_ds)
                    if _d_key and _dw > 1e-6:
                        _fut_targets[_d_key] = _fut_targets.get(_d_key, 0.0) + _dw
                        _px_d = _last_close_map.get(_ds)
                        if _is_valid_pos_num(_px_d):
                            _fut_ref_px_raw[_d_key] = float(_px_d)

                # P0 fail-closed guard: NEVER pass panel NAVs / spot ETF closes as futures contract prices.
                # Require explicit live front-contract quotes (`live_futures_quotes` or `futures_quotes_are_live=True`)
                # AND pass per-contract price sanity bounds before invoking build_futures_stack_plan().
                _snap_for_fut = holdings_snapshot if isinstance(holdings_snapshot, dict) else {}
                _live_fut_quotes = _snap_for_fut.get("live_futures_quotes")
                if not isinstance(_live_fut_quotes, Mapping):
                    _live_fut_quotes = getattr(cfg, "live_futures_quotes", None)
                _has_live_quote_map = isinstance(_live_fut_quotes, Mapping) and len(_live_fut_quotes) > 0
                _quotes_are_live_flag = bool(getattr(cfg, "futures_quotes_are_live", False))

                _verified_fut_targets: Dict[str, float] = {}
                _verified_fut_px: Dict[str, float] = {}
                _fallback_residuals: List[Dict[str, Any]] = []
                for _fk, _fw in sorted(_fut_targets.items()):
                    if _has_live_quote_map and _fk in _live_fut_quotes:  # type: ignore[operator]
                        _cand_px = _live_fut_quotes[_fk]  # type: ignore[index]
                    elif _quotes_are_live_flag and _fk in _fut_ref_px_raw:
                        _cand_px = _fut_ref_px_raw[_fk]
                    else:
                        _fallback_residuals.append({
                            "sleeve_key": _fk,
                            "vehicle": "CASH_ETF_FALLBACK",
                            "target_weight": round(float(_fw), 6),
                            "reason": "NO_LIVE_FRONT_CONTRACT_QUOTE",
                        })
                        continue
                    _px_ok, _px_reason = _validate_live_futures_quote(_fk, _cand_px)
                    if not _px_ok:
                        _fallback_residuals.append({
                            "sleeve_key": _fk,
                            "vehicle": "CASH_ETF_FALLBACK",
                            "target_weight": round(float(_fw), 6),
                            "rejected_price": _cand_px,
                            "reason": _px_reason,
                        })
                        continue
                    _verified_fut_targets[_fk] = float(_fw)
                    _verified_fut_px[_fk] = float(_cand_px)

                if not _verified_fut_targets:
                    logger.warning(
                        f"[PortfolioOMSStage] Futures stack routing failed closed to CASH_ETF_FALLBACK "
                        f"({len(_fallback_residuals)} sleeve(s) lacked verified live front-contract quotes)."
                    )
                    _futures_plan = {
                        "mode": "SHADOW_ONLY",
                        "execution_mode": "ADVISORY_ONLY",
                        "status": "CASH_ETF_FALLBACK_NO_LIVE_FUTURES_QUOTES",
                        "live_orders_submitted": 0,
                        "futures_orders": [],
                        "etf_residuals": _fallback_residuals,
                    }
                elif _is_valid_pos_num(_eff_usdkrw):
                    _cd91_pct = float(_cd91_sweep_plan["rate_decimal"]) * 100.0 if _cd91_sweep_plan.get("rate_decimal") is not None else 2.50
                    _futures_plan = build_futures_stack_plan(
                        _verified_fut_targets,
                        _verified_fut_px,
                        nav_krw=_eff_nav,
                        usdkrw=float(_eff_usdkrw),
                        as_of=pd.Timestamp(_plan_as_of_date).date(),
                        collateral_yield_krw_pct=_cd91_pct,
                    )
                    _futures_plan["execution_mode"] = "ADVISORY_ONLY"
                    if _fallback_residuals:
                        _futures_plan["etf_residuals"] = list(_futures_plan.get("etf_residuals") or []) + _fallback_residuals
                else:
                    _futures_plan = {
                        "mode": "SHADOW_ONLY",
                        "execution_mode": "ADVISORY_ONLY",
                        "status": "CASH_ETF_FALLBACK_NO_FX",
                        "live_orders_submitted": 0,
                        "futures_orders": [],
                        "etf_residuals": _fallback_residuals,
                    }
            except Exception as _fut_exc:
                logger.debug(f"[PortfolioOMSStage] Futures stack routing skipped: {_fut_exc}")
                _futures_plan = {"execution_mode": "ADVISORY_ONLY", "status": f"SKIPPED({type(_fut_exc).__name__})", "futures_orders": []}

        _overseas_lots: List[TaxLotEntry] = []
        _skipped_no_fx_lots = 0
        try:
            for _hs, _hinfo in (curr_holdings or {}).items():
                if not isinstance(_hinfo, dict):
                    continue
                _sym_s = str(_hs)
                _ccy_h = str(_hinfo.get("currency") or _sym_ccy_map.get(_sym_s) or "").upper().strip()
                if not _ccy_h:
                    _ccy_h = _infer_symbol_currency(_sym_s, _hinfo.get("market"))
                if _ccy_h == "KRW":
                    continue  # Overseas 2.5M KRW exemption / surrogate TLH applies only to foreign-listed direct equities/ETFs
                _qty_h = float(_hinfo.get("quantity") or _hinfo.get("shares") or 0.0)
                if not (math.isfinite(_qty_h) and _qty_h > 0.0):
                    continue
                _ep_krw = _hinfo.get("entry_price_krw") or _hinfo.get("cost_basis_krw_per_share")
                _cp_krw = _hinfo.get("current_price_krw")
                if _is_valid_pos_num(_ep_krw) and _is_valid_pos_num(_cp_krw):
                    _basis_krw, _mkt_krw = float(_ep_krw), float(_cp_krw)
                elif _ccy_h == "USD" and (not _usdkrw_is_unreliable) and _is_valid_pos_num(_eff_usdkrw):
                    _ep_raw = _hinfo.get("entry_price")
                    _cp_raw = _hinfo.get("current_price") or _last_close_map.get(_sym_s)
                    if not (_is_valid_pos_num(_ep_raw) and _is_valid_pos_num(_cp_raw)):
                        continue
                    _cost_fx_raw = _hinfo.get("cost_fx_rate") or _hinfo.get("entry_fx_rate")
                    _basis_fx = float(_cost_fx_raw) if _is_valid_pos_num(_cost_fx_raw) else float(_eff_usdkrw)
                    if not _is_valid_pos_num(_cost_fx_raw):
                        logger.debug("[PortfolioOMSStage] Tax lot %s missing entry/cost FX rate; falling back to spot %.2f", _sym_s, _eff_usdkrw)
                    _basis_krw = float(_ep_raw) * _basis_fx
                    _mkt_krw = float(_cp_raw) * float(_eff_usdkrw)
                else:
                    _skipped_no_fx_lots += 1
                    continue
                _overseas_lots.append(
                    TaxLotEntry(
                        lot_id=str(_hinfo.get("lot_id") or f"{_sym_s}_AGG"),
                        symbol=_sym_s,
                        account_type="GENERAL_OVERSEAS",
                        quantity=_qty_h,
                        cost_basis_krw_per_share=_basis_krw,
                        current_price_krw=_mkt_krw,
                        acquired_date=str(_hinfo.get("acquired_date") or _plan_as_of_date),
                    )
                )
        except Exception as _lot_exc:
            logger.debug(f"[PortfolioOMSStage] Overseas tax lot extraction skipped: {_lot_exc}")

        _ytd_gain_raw = (
            holdings_snapshot.get("ytd_realized_gain_krw")
            if isinstance(holdings_snapshot, dict)
            else None
        )
        if _ytd_gain_raw is None:
            _ytd_gain_raw = getattr(cfg, "ytd_realized_gain_krw", 0.0)
        try:
            _ytd_gain = float(_ytd_gain_raw or 0.0)
            if not math.isfinite(_ytd_gain):
                _ytd_gain = 0.0
        except (TypeError, ValueError):
            _ytd_gain = 0.0
        _ex_krw = float(getattr(cfg, "annual_tax_gain_exemption_krw", 2_500_000.0))
        _tax_rate_cfg = float(getattr(cfg, "slsqp_tax_rate", 0.22))

        _tax_gain_harvest_plan: Dict[str, Any] = {
            "enabled": bool(getattr(cfg, "enable_annual_tax_gain_harvest", False)),
            "execution_mode": "ADVISORY_ONLY",
            "status": "DISABLED",
            "orders": [],
            "net_alpha_krw": 0,
        }
        if _tax_gain_harvest_plan["enabled"]:
            try:
                if _overseas_lots:
                    _tgh_out = plan_annual_tax_gain_harvest(
                        _overseas_lots,
                        ytd_realized_gain_krw=_ytd_gain,
                        exemption_krw=_ex_krw,
                        tax_rate=_tax_rate_cfg,
                    )
                    _tax_gain_harvest_plan = {
                        "enabled": True,
                        "execution_mode": "ADVISORY_ONLY",
                        "status": "OK",
                        "skipped_no_fx": _skipped_no_fx_lots,
                        **_tgh_out,
                    }
                else:
                    _tax_gain_harvest_plan["status"] = "SKIPPED_NO_FX" if _skipped_no_fx_lots > 0 else "NO_OVERSEAS_LOTS"
                    _tax_gain_harvest_plan["skipped_no_fx"] = _skipped_no_fx_lots
            except Exception as _tgh_exc:
                logger.debug(f"[PortfolioOMSStage] Tax gain harvest advisory skipped: {_tgh_exc}")
                _tax_gain_harvest_plan["status"] = f"SKIPPED({type(_tgh_exc).__name__})"

        _same_year_tlh_advisory: Dict[str, Any] = {
            "enabled": True,
            "execution_mode": "ADVISORY_ONLY",
            "status": "NO_OVERSEAS_LOTS",
            "skipped_no_fx": _skipped_no_fx_lots,
            "taxable_gain_before_tlh_krw": round(max(0.0, _ytd_gain - _ex_krw)),
            "harvested_loss_total_krw": 0,
            "tax_saved_total_krw": 0,
            "friction_total_krw": 0,
            "net_tax_alpha_krw": 0,
            "orders": [],
        }
        try:
            if _overseas_lots:
                _tlh_out = plan_overseas_surrogate_tlh(
                    _overseas_lots,
                    ytd_realized_gain_krw=_ytd_gain,
                    exemption_krw=_ex_krw,
                    tax_rate=_tax_rate_cfg,
                )
                _same_year_tlh_advisory = {
                    "enabled": True,
                    "execution_mode": "ADVISORY_ONLY",
                    "status": "OK",
                    "skipped_no_fx": _skipped_no_fx_lots,
                    **_tlh_out,
                }
            elif _skipped_no_fx_lots > 0:
                _same_year_tlh_advisory["status"] = "SKIPPED_NO_FX"
        except Exception as _tlh_exc:
            logger.debug(f"[PortfolioOMSStage] Same-year TLH advisory skipped: {_tlh_exc}")
            _same_year_tlh_advisory["status"] = f"SKIPPED({type(_tlh_exc).__name__})"

        _dual_account_location_plan: Dict[str, Any] = {
            "execution_mode": "ADVISORY_ONLY",
            "rule": eff_loc_rule,
            "status": "SKIPPED_LEGACY_SINGLE",
        }
        if is_multi_sleeve:
            try:
                _snap_loc = holdings_snapshot if isinstance(holdings_snapshot, dict) else {}
                _raw_isa_bal = _snap_loc.get("isa_balance_krw", getattr(cfg, "isa_balance_krw", None))
                _raw_irp_bal = _snap_loc.get("irp_balance_krw", getattr(cfg, "irp_balance_krw", None))
                _isa_bal = (
                    float(_raw_isa_bal)
                    if (_raw_isa_bal is not None and not isinstance(_raw_isa_bal, bool) and math.isfinite(float(_raw_isa_bal)) and float(_raw_isa_bal) >= 0.0)
                    else None
                )
                _irp_bal = (
                    float(_raw_irp_bal)
                    if (_raw_irp_bal is not None and not isinstance(_raw_irp_bal, bool) and math.isfinite(float(_raw_irp_bal)) and float(_raw_irp_bal) >= 0.0)
                    else None
                )
                _core_strat_lbl = "CORE_SLSQP_COST_1_0X" if eff_core_engine_mode == "SLSQP_COST_1_0X" else "CORE_BASE_D050"
                _loc_out = build_dual_account_location_plan(
                    _eff_nav,
                    target_core_weight=w_core_budget,
                    target_lf_weight=w_tsmom_budget,
                    target_sat_weight=w_sat_budget,
                    isa_balance_krw=_isa_bal,
                    irp_balance_krw=_irp_bal,
                    core_strategy=_core_strat_lbl,
                    asset_location_rule=eff_loc_rule,
                )
                _dual_account_location_plan = {
                    "execution_mode": "ADVISORY_ONLY",
                    "status": "OK" if _eff_nav > 0.0 else "NO_CAPITAL",
                    **_loc_out,
                }
            except Exception as _loc_exc:
                logger.debug(f"[PortfolioOMSStage] Dual-account location plan skipped: {_loc_exc}")
                _dual_account_location_plan["status"] = f"SKIPPED({type(_loc_exc).__name__})"

        _income_shield_plan: Dict[str, Any] = {
            "enabled": bool(getattr(cfg, "enable_income_shield_advisory", False)),
            "execution_mode": "ADVISORY_ONLY",
            "status": "DISABLED",
            "exceeds_threshold": False,
            "substitutions": [],
            "est_annual_tax_saved_krw": 0,
        }
        if _income_shield_plan["enabled"]:
            try:
                _snap_dict = holdings_snapshot if isinstance(holdings_snapshot, dict) else {}
                _proj_inc = _snap_dict.get("projected_general_interest_div_krw")
                if _proj_inc is None:
                    _proj_inc = getattr(cfg, "projected_general_interest_div_krw", None)
                _dist_yields = _snap_dict.get("distribution_yields")
                if _dist_yields is None:
                    _dist_yields = getattr(cfg, "distribution_yields", None)
                if _proj_inc is not None and math.isfinite(float(_proj_inc)) and isinstance(_dist_yields, Mapping) and _dist_yields:
                    _h_krw_map: Dict[str, float] = {}
                    for _hs, _hinfo in (curr_holdings or {}).items():
                        _sym_s = str(_hs)
                        if isinstance(_hinfo, (int, float)):
                            _v_krw = float(_hinfo) * _eff_nav
                        elif isinstance(_hinfo, dict):
                            if _is_valid_pos_num(_hinfo.get("market_value_krw")):
                                _v_krw = float(_hinfo["market_value_krw"])
                            elif _hinfo.get("weight") is not None:
                                _v_krw = float(_hinfo["weight"]) * _eff_nav
                            else:
                                _ccy_h = str(_hinfo.get("currency") or _sym_ccy_map.get(_sym_s) or "KRW").upper().strip()
                                _hq = float(_hinfo.get("quantity") or _hinfo.get("shares") or 0.0)
                                _hp = float(_hinfo.get("current_price") or _last_close_map.get(_sym_s) or 0.0)
                                if _ccy_h == "KRW":
                                    _v_krw = _hq * _hp
                                elif _ccy_h == "USD" and (not _usdkrw_is_unreliable) and _is_valid_pos_num(_eff_usdkrw):
                                    _v_krw = _hq * _hp * float(_eff_usdkrw)
                                else:
                                    _v_krw = 0.0
                        else:
                            _v_krw = 0.0
                        if math.isfinite(_v_krw) and _v_krw > 0.0:
                            _h_krw_map[_sym_s] = _v_krw
                    _ish_out = select_income_shield_etf_substitution(
                        float(_proj_inc),
                        _h_krw_map,
                        {str(k): float(v) for k, v in _dist_yields.items() if v is not None and math.isfinite(float(v))},
                        threshold_krw=float(getattr(cfg, "income_shield_threshold_krw", 20_000_000.0)),
                    )
                    _income_shield_plan = {"enabled": True, "execution_mode": "ADVISORY_ONLY", "status": "OK", **_ish_out}
                else:
                    _income_shield_plan["status"] = "SKIPPED_NO_INCOME_INPUT"
            except Exception as _ish_exc:
                logger.debug(f"[PortfolioOMSStage] Income shield advisory skipped: {_ish_exc}")
                _income_shield_plan["status"] = f"SKIPPED({type(_ish_exc).__name__})"

        _cash_flow_rebal_plan: Dict[str, Any] = {
            "enabled": bool(getattr(cfg, "enable_cash_flow_directed_rebalance", False)),
            "execution_mode": "ADVISORY_ONLY",
            "status": "DISABLED",
            "sells_avoided_krw": 0,
            "est_sell_drag_saved_krw": 0,
        }
        if _cash_flow_rebal_plan["enabled"]:
            try:
                _snap_dict = holdings_snapshot if isinstance(holdings_snapshot, dict) else {}
                _inflow_raw = _snap_dict.get("pending_cash_inflow_krw")
                if _inflow_raw is None:
                    _inflow_raw = _snap_dict.get("cash_inflow_krw")
                if _inflow_raw is None:
                    _inflow_raw = getattr(cfg, "pending_cash_inflow_krw", 0.0)
                _inflow_krw = float(_inflow_raw or 0.0) if _inflow_raw is not None else 0.0
                if math.isfinite(_inflow_krw) and _inflow_krw > 0.0 and curr_holdings and weight_dict:
                    _cur_vals_krw: Dict[str, float] = {}
                    for _cs in set(str(k) for k in weight_dict) | set(str(k) for k in curr_holdings):
                        _h_obj = curr_holdings.get(_cs)
                        if isinstance(_h_obj, (int, float)):
                            _cv = float(_h_obj) * _eff_nav
                        elif isinstance(_h_obj, dict):
                            if _is_valid_pos_num(_h_obj.get("market_value_krw")):
                                _cv = float(_h_obj["market_value_krw"])
                            elif _h_obj.get("weight") is not None:
                                _cv = float(_h_obj["weight"]) * _eff_nav
                            else:
                                _ccy_c = str(_h_obj.get("currency") or _sym_ccy_map.get(_cs) or "KRW").upper().strip()
                                _hq = float(_h_obj.get("quantity") or _h_obj.get("shares") or 0.0)
                                _hp = float(_h_obj.get("current_price") or _last_close_map.get(_cs) or 0.0)
                                if _ccy_c == "KRW":
                                    _cv = _hq * _hp
                                elif _ccy_c == "USD" and (not _usdkrw_is_unreliable) and _is_valid_pos_num(_eff_usdkrw):
                                    _cv = _hq * _hp * float(_eff_usdkrw)
                                else:
                                    _cv = 0.0
                        else:
                            _cv = 0.0
                        if math.isfinite(_cv) and _cv > 0.0:
                            _cur_vals_krw[_cs] = _cv
                    _cfd_out = plan_cash_flow_directed_rebalance(
                        _cur_vals_krw,
                        {str(k): float(v) for k, v in weight_dict.items() if float(v or 0.0) > 0.0},
                        _inflow_krw,
                    )
                    _cash_flow_rebal_plan = {"enabled": True, "execution_mode": "ADVISORY_ONLY", "status": "OK", **_cfd_out}
                else:
                    _cash_flow_rebal_plan["status"] = "NO_CASH_INFLOW"
            except Exception as _cfd_exc:
                logger.debug(f"[PortfolioOMSStage] Cash-flow directed rebalance skipped: {_cfd_exc}")
                _cash_flow_rebal_plan["status"] = f"SKIPPED({type(_cfd_exc).__name__})"

        _daily_drift_trim_plan: Dict[str, Any] = {
            "enabled": bool(getattr(cfg, "enable_daily_drift_trim", False)),
            "execution_mode": "LIVE_ORDER_PLAN" if bool(getattr(cfg, "enable_daily_drift_trim", False)) else "DISABLED",
            "applied_to_order_plan": bool(_applied_trim_orders),
            "orders": _drift_trim_orders,
            "applied_orders": _applied_trim_orders,
        }

        _multi_sleeve_plan: Dict[str, Any] = {
            "live_sleeve_mode": eff_sleeve_mode,
            "core_engine_mode": eff_core_engine_mode,
            "asset_location_rule": eff_loc_rule,
            "as_of_date": _plan_as_of_date,
            "gross_leverage_cap": eff_gross_cap,
            "budgets": {
                "core": w_core_budget,
                "tsmom": w_tsmom_budget,
                "satellite": w_sat_budget,
            },
            "satellite_weights": {
                str(k): round(float(v), 6)
                for k, v in weight_dict.items()
                if str(k) not in _defensive_syms_set and float(v or 0.0) > 0.0
            },
            "core_defensive_weights": {
                str(d["symbol"]): round(float(d.get("portfolio_weight", 0.0) or 0.0), 6)
                for d in (live_defensive_allocs or [])
                if d.get("symbol")
            },
            "tsmom_status": _tsmom_res.get("status"),
            "tsmom_lookback_weights": _tsmom_res.get("lookback_weights"),
            "tsmom_rebal_ema_alpha": _tsmom_res.get("rebal_ema_alpha"),
            "tsmom_rebal_ema_applied": bool(_tsmom_res.get("rebal_ema_applied", False)),
            "tsmom_signal_mode": _tsmom_res.get("signal_mode", "sign"),
            "tsmom_trend_z_scale": _tsmom_res.get("trend_z_scale", 1.0),
            "tsmom_target_weights": dict(_tsmom_res.get("weights") or {}),
            "tsmom_short_exposure": float(_tsmom_res.get("short_exposure") or 0.0),
            "tsmom_crisis_active": bool(_tsmom_res.get("crisis_active", False)),
            "tsmom_crisis_equity_benchmark": bool(_tsmom_res.get("crisis_equity_benchmark", False)),
            "inverse_etf_applied_weight": round(_inverse_etf_applied_weight, 6),
            "inverse_etf_keys": sorted(_inverse_etf_keys),
            "dropped_short_weight": round(_dropped_short_weight, 6),
            "unmapped_tsmom_keys": sorted(_unmapped_tsmom_keys),
            "uninvested_residual_weight": round(_uninvested_residual_weight, 6),
            "tsmom_applied_weight": round(_tsmom_applied_weight, 6),
            "tsmom_capped_weight": round(_tsmom_capped_weight, 6),
            "tsmom_missing_price_keys": sorted(_missing_price_tsmom_keys),
            "drift_trim_orders": _drift_trim_orders,
            "daily_drift_trim": _daily_drift_trim_plan,
            "fx_netting": _fx_netting_plan,
            "cd91_cash_sweep": _cd91_sweep_plan,
            "cd91_idle_cash_sweep": _cd91_sweep_plan,
            "futures_stack_plan": _futures_plan,
            "dual_account_location_plan": _dual_account_location_plan,
            "same_year_tlh_advisory": _same_year_tlh_advisory,
            "tax_gain_harvest_plan": _tax_gain_harvest_plan,
            "annual_tax_gain_harvest": _tax_gain_harvest_plan,
            "income_shield_plan": _income_shield_plan,
            "income_shield_advisory": _income_shield_plan,
            "cash_flow_rebalance_plan": _cash_flow_rebal_plan,
            "cash_flow_directed_rebalance": _cash_flow_rebal_plan,
            "total_planned_gross_weight": round(sum(abs(float(v or 0.0)) for v in weight_dict.values()), 6),
        }
        logger.info(
            f"[PortfolioOMSStage] Live controls: daily_drift_trim={len(_applied_trim_orders)}/{len(_drift_trim_orders)} applied, "
            f"cd91_idle_cash_sweep={_cd91_sweep_plan.get('status')} ({_cd91_sweep_plan.get('sweep_symbol') or '-'} "
            f"{_cd91_sweep_plan.get('applied_weight', 0.0):.2%}); "
            f"Advisory-only (execution_mode=ADVISORY_ONLY): "
            f"annual_tax_gain_harvest={_tax_gain_harvest_plan.get('status')}, "
            f"income_shield_advisory={_income_shield_plan.get('status')}, "
            f"cash_flow_directed_rebalance={_cash_flow_rebal_plan.get('status')}"
        )
        if isinstance(unified_alloc_df, pd.DataFrame):
            unified_alloc_df.attrs["multi_sleeve_plan"] = _multi_sleeve_plan

        _eff_policy_config: Optional[Dict[str, Any]] = None
        if not is_multi_sleeve:
            _max_eq_w = max(
                (float(v or 0.0) for k, v in weight_dict.items() if str(k) not in _defensive_syms_set),
                default=0.0,
            )
            if _max_eq_w > 0.05 + 1e-9:
                _eff_policy_config = {"max_single_stock_weight": float(_max_eq_w)}

        _oms_plan_kwargs: Dict[str, Any] = {
            "total_capital": _eff_nav,
            "available_cash": _eff_avail_cash,
            "account_id": _eff_account_id,
            "as_of": _eff_as_of,
            "crisis_level": _crisis_lvl_str,
            "regime_label": (current_2d_regime if 'current_2d_regime' in locals() else "BULL"),
            "current_holdings": curr_holdings,
            "usdkrw_rate": _eff_usdkrw,
            "usdkrw_meta": _eff_usdkrw_meta,
            "require_valid_fx_rate": True,
            "strict_order_fx": strict_order_fx,
            "idempotency_key": idempotency_key,
            "use_leland_buffer": (not _applied_leland_in_alloc),
            "prices_dict": _causal_infer_data_dict,
            "crisis_already_applied": _applied_leland_in_alloc,
            "exposure_scaled": _applied_leland_in_alloc,
            "buffer_applied": _applied_leland_in_alloc,
            "non_tradable_symbols": _non_tradable_syms or None,
        }
        if _eff_policy_config is not None:
            _oms_plan_kwargs["policy_config"] = _eff_policy_config

        order_plans = oms_engine.generate_order_plan(
            top_picks_dicts,
            weight_dict,
            **_oms_plan_kwargs,
        )
        logger.info(f"[OMS ENGINE] Generated & saved {len(order_plans)} order execution plans to trade_logs.db (crisis_level={_crisis_lvl_str}, current_holdings={len(curr_holdings)}, non_tradable={len(_non_tradable_syms)})")

        # ── Trailing Stop & 3-Tier Profit Taking Plans ──
        try:
            detailed_holdings = {}
            if hasattr(oms_engine, "get_current_holdings_details_from_db"):
                try:
                    detailed_holdings = oms_engine.get_current_holdings_details_from_db(account_id=_eff_account_id)
                except TypeError:
                    detailed_holdings = oms_engine.get_current_holdings_details_from_db()
            if detailed_holdings:
                tradable_detailed = {}
                for _h_sym, _h_info in detailed_holdings.items():
                    if str(_h_sym) in _non_tradable_syms:
                        continue
                    _h_px = _last_close_map.get(str(_h_sym))
                    if _h_px and _h_px > 0:
                        _h_info['current_price'] = _h_px
                    tradable_detailed[_h_sym] = _h_info
                trailing_stop_plans = oms_engine.calculate_trailing_stop_plan(
                    current_holdings=tradable_detailed,
                    prices_dict=_causal_infer_data_dict,
                    regime=current_2d_regime if 'current_2d_regime' in locals() else "BULL_LOW_VOL",
                    enable_3tier_tp=True
                ) if tradable_detailed else []
                if trailing_stop_plans:
                    logger.info(f"[OMS ENGINE] Evaluated {len(tradable_detailed)} tradable holdings: Generated {len(trailing_stop_plans)} trailing stop / 3-Tier profit taking plans")
        except Exception as _ts_e:
            logger.debug(f"[OMS ENGINE] Trailing stop calculation skipped: {_ts_e}")
    except ValueError as _oms_ve:
        if "IDEMPOTENCY_CONFLICT" in str(_oms_ve):
            raise
        logger.warning(f"[OMS ENGINE] Order plan generation skipped: {_oms_ve}")
    except Exception as _oms_e:
        logger.warning(f"[OMS ENGINE] Order plan generation skipped: {_oms_e}")
    return (
        ensemble_df_merged,
        unified_alloc_df,
        live_4q_state,
        live_fx_hedge_ratio,
        live_safe_haven_weight,
        live_defensive_allocs,
    )
