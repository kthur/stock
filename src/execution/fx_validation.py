"""Single shared order-FX validation contract (V8 §3.2).

Zero internal package imports so any execution or pipeline module can share
exact, fail-closed FX checks without introducing dependency cycles.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import numpy as np


def parse_strict_bool_flag(val: Any) -> Optional[bool]:
    """Strictly parse bool / 0-1 / 'true'-'false' flags; return None on ambiguous or NaN."""
    if isinstance(val, (bool, np.bool_)):
        return bool(val)
    if isinstance(val, (int, np.integer)):
        return bool(val) if int(val) in (0, 1) else None
    if isinstance(val, (float, np.floating)):
        fv = float(val)
        if not math.isfinite(fv):
            return None
        return bool(int(fv)) if fv in (0.0, 1.0) else None
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("true", "1", "yes"):
            return True
        if s in ("false", "0", "no"):
            return False
        return None
    return None


def parse_utc_datetime(val: Any, *, allow_naive_utc: bool = False) -> Optional[datetime]:
    """Parse ISO/datetime preserving microseconds and timezone; reject date-only/numeric/unparseable."""
    if val is None or isinstance(val, (bool, int, float, np.number)):
        return None
    if isinstance(val, datetime):
        dt = val
    else:
        s = str(val).strip()
        if not s or ("T" not in s and " " not in s):
            # Reject bare dates (e.g. "2026-12-23") and empty strings
            return None
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        if allow_naive_utc:
            return dt.replace(tzinfo=timezone.utc)
        return None
    return dt.astimezone(timezone.utc)


def _norm_pair(pair: Any) -> str:
    return str(pair or "").upper().replace("/", "").replace("-", "").replace("_", "").replace("=X", "").strip()


ALLOWED_ISO_CURRENCIES = frozenset({
    "KRW", "USD", "JPY", "EUR", "GBP", "HKD", "CNY", "TWD",
    "SGD", "CAD", "BRL", "AUD", "CHF", "VND",
})

FX_SOURCE_PAIR_MAP: Dict[str, str] = {
    "USDKRW=X": "USDKRW",
    "JPYKRW=X": "JPYKRW",
    "EURKRW=X": "EURKRW",
    "GBPKRW=X": "GBPKRW",
    "CNYKRW=X": "CNYKRW",
    "HKDKRW=X": "HKDKRW",
    "TWDKRW=X": "TWDKRW",
    "SGDKRW=X": "SGDKRW",
    "CADKRW=X": "CADKRW",
    "BRLKRW=X": "BRLKRW",
    "AUDKRW=X": "AUDKRW",
    "CHFKRW=X": "CHFKRW",
    "VNDKRW=X": "VNDKRW",
}

DEFAULT_ALLOWED_ORDER_FX_SOURCES = frozenset({
    *FX_SOURCE_PAIR_MAP.keys(),
    "YFINANCE", "MARKET_DATA_LOADER", "BROKER_FX", "IBKR_FX",
    "ECB_FX", "FRED_FX", "PICK_FEED",
})


def validate_order_fx_record(
    *,
    currency: str,
    base_currency: str = "KRW",
    meta: Optional[Dict[str, Any]],
    decision_at: Any,
    max_age_days: float = 7.0,
    require_timestamps: bool = True,
    allowed_sources: Optional[set[str]] = None,
    reject_caller_direct: bool = False,
    strict_decision_tz: bool = False,
    enforce_source_allowlist: bool = False,
    reference_rate: Optional[float] = None,
    max_deviation_ratio: float = 0.20,
) -> Dict[str, Any]:
    """Single ordered validation for order-eligible FX quotes (V8 §3.2 #3, V9 §2.2).

    Order:
      1) Currency / base currency identity & ISO allowlist (only same-currency returns 1.0)
      2) Meta presence, non-empty source, non-fallback flag/source, optional source whitelist
      3) Currency pair and direction match (rejects inverted or cross-currency mismatch)
      4) Positive finite rate, quote unit normalization (supports JPY 100-unit quotes), sanity deviation check
      5) Strict UTC timestamp ordering: observed_at <= received_at <= decision_at & age <= max_age_days
    """
    ccy = str(currency or "").upper().strip()
    base = str(base_currency or "KRW").upper().strip()
    expected_pair = f"{ccy}{base}"

    def _fail(reason: str, *, pair: str = "", source: str = "", is_fb: bool = False) -> Dict[str, Any]:
        return {
            "ok": False,
            "rate": None,
            "raw_rate": None,
            "quote_unit": 1.0,
            "pair": pair or expected_pair,
            "source": source,
            "source_id": str((meta or {}).get("source_id") or "") if isinstance(meta, dict) else "",
            "observed_at": str((meta or {}).get("observed_at") or "") if isinstance(meta, dict) else "",
            "received_at": str((meta or {}).get("received_at") or "") if isinstance(meta, dict) else "",
            "is_fallback": bool(is_fb),
            "reason": reason,
        }

    if not ccy or ccy == "UNK":
        return _fail("UNKNOWN_CURRENCY")
    if ccy not in ALLOWED_ISO_CURRENCIES or base not in ALLOWED_ISO_CURRENCIES:
        return _fail(f"UNSUPPORTED_CURRENCY({ccy}->{base})")
    if ccy == base:
        return {
            "ok": True,
            "rate": 1.0,
            "raw_rate": 1.0,
            "quote_unit": 1.0,
            "pair": expected_pair,
            "source": "IDENTITY_SAME_CURRENCY",
            "source_id": "IDENTITY",
            "observed_at": "",
            "received_at": "",
            "is_fallback": False,
            "reason": "OK_SAME_CURRENCY",
        }
    if not isinstance(meta, dict):
        return _fail(f"MISSING_FX_META({ccy}->{base})")

    source = str(meta.get("source") or "").strip()
    src_u = source.upper()
    is_fb = parse_strict_bool_flag(meta.get("is_fallback"))
    if is_fb is True or src_u.startswith(("REPORT_FALLBACK", "VALUATION_FALLBACK", "MISSING")):
        return _fail(f"FALLBACK_FX_RATE_REJECTED({ccy}->{base})", source=source, is_fb=True)
    if is_fb is None:
        return _fail(f"AMBIGUOUS_FX_FALLBACK_FLAG({ccy}->{base})", source=source, is_fb=True)
    if reject_caller_direct and (not source or src_u == "CALLER_DIRECT"):
        return _fail(f"MISSING_OR_DIRECT_FX_SOURCE({ccy}->{base})", source=source)
    eff_allowed_sources = allowed_sources if allowed_sources is not None else (
        DEFAULT_ALLOWED_ORDER_FX_SOURCES if enforce_source_allowlist else None
    )
    if eff_allowed_sources is not None and source not in eff_allowed_sources and src_u not in {s.upper() for s in eff_allowed_sources}:
        return _fail(f"DISALLOWED_FX_SOURCE({ccy}->{base})", source=source)
    if src_u in FX_SOURCE_PAIR_MAP and FX_SOURCE_PAIR_MAP[src_u] != expected_pair:
        return _fail(f"FX_SOURCE_PAIR_MISMATCH({source}!={expected_pair})", pair=FX_SOURCE_PAIR_MAP[src_u], source=source)

    raw_pair = meta.get("currency_pair")
    norm_pair = _norm_pair(raw_pair)
    if raw_pair is not None and str(raw_pair).strip() != "":
        if norm_pair != expected_pair:
            return _fail(f"FX_PAIR_MISMATCH({norm_pair}!={expected_pair})", pair=norm_pair, source=source)
    elif require_timestamps:
        return _fail(f"MISSING_FX_PAIR({expected_pair})", source=source)

    # Quote unit normalization (e.g. JPY quoted per 100 JPY in some KRW feeds)
    q_unit_raw = meta.get("quote_unit", 1.0)
    try:
        q_unit = float(1.0 if q_unit_raw is None else q_unit_raw)
    except (TypeError, ValueError):
        return _fail(f"INVALID_FX_QUOTE_UNIT({ccy}->{base})", pair=norm_pair or expected_pair, source=source)
    if not math.isfinite(q_unit) or q_unit <= 0.0:
        return _fail(f"INVALID_FX_QUOTE_UNIT({ccy}->{base})", pair=norm_pair or expected_pair, source=source)
    if not (abs(q_unit - 1.0) < 1e-12 or (ccy == "JPY" and abs(q_unit - 100.0) < 1e-12)):
        return _fail(f"UNSUPPORTED_FX_QUOTE_UNIT({ccy}:{q_unit})", pair=norm_pair or expected_pair, source=source)

    rate_raw = meta.get("rate")
    try:
        rate_f = float(rate_raw) if rate_raw is not None else float("nan")
    except (TypeError, ValueError):
        rate_f = float("nan")
    if not math.isfinite(rate_f) or rate_f <= 0.0:
        return _fail(f"INVALID_FX_RATE({ccy}->{base})", pair=norm_pair or expected_pair, source=source)
    eff_rate = rate_f / q_unit
    if not math.isfinite(eff_rate) or eff_rate <= 0.01:
        return _fail(f"INVALID_FX_RATE({ccy}->{base})", pair=norm_pair or expected_pair, source=source)
    if reference_rate is not None and math.isfinite(reference_rate) and reference_rate > 0.01:
        if abs(eff_rate / float(reference_rate) - 1.0) > float(max_deviation_ratio):
            return _fail(f"FX_SANITY_DEVIATION({ccy}->{base}:{eff_rate:.4f}!={reference_rate:.4f})", pair=norm_pair or expected_pair, source=source)

    obs_raw = meta.get("observed_at")
    rec_raw = meta.get("received_at")
    obs_dt = parse_utc_datetime(obs_raw, allow_naive_utc=False) if obs_raw not in (None, "") else None
    rec_dt = parse_utc_datetime(rec_raw, allow_naive_utc=False) if rec_raw not in (None, "") else None
    dec_dt = parse_utc_datetime(decision_at, allow_naive_utc=(not strict_decision_tz))

    if strict_decision_tz and dec_dt is None:
        return _fail(f"DECISION_TZ_UNKNOWN({ccy}->{base})", pair=norm_pair or expected_pair, source=source)

    if require_timestamps:
        if obs_raw in (None, ""):
            return _fail(f"MISSING_FX_OBSERVED_AT({ccy}->{base})", pair=norm_pair or expected_pair, source=source)
        if obs_dt is None:
            return _fail(f"FX_TZ_UNKNOWN_OBSERVED_AT({ccy}->{base})", pair=norm_pair or expected_pair, source=source)
        if rec_raw in (None, ""):
            return _fail(f"MISSING_FX_RECEIVED_AT({ccy}->{base})", pair=norm_pair or expected_pair, source=source)
        if rec_dt is None:
            return _fail(f"FX_TZ_UNKNOWN_RECEIVED_AT({ccy}->{base})", pair=norm_pair or expected_pair, source=source)
        if dec_dt is None:
            return _fail(f"MISSING_DECISION_AT({ccy}->{base})", pair=norm_pair or expected_pair, source=source)
    elif (obs_raw not in (None, "") and obs_dt is None) or (rec_raw not in (None, "") and rec_dt is None):
        return _fail(f"FX_TZ_UNKNOWN({ccy}->{base})", pair=norm_pair or expected_pair, source=source)

    if obs_dt is not None and rec_dt is not None and obs_dt > rec_dt:
        return _fail(f"FX_RECEIVED_BEFORE_OBSERVED({ccy}->{base})", pair=norm_pair or expected_pair, source=source)
    if dec_dt is not None:
        if rec_dt is not None and rec_dt > dec_dt:
            return _fail(f"FX_FUTURE_RECEIVED({ccy}->{base})", pair=norm_pair or expected_pair, source=source)
        if obs_dt is not None and obs_dt > dec_dt:
            return _fail(f"FX_FUTURE_OBSERVED({ccy}->{base})", pair=norm_pair or expected_pair, source=source)
        if obs_dt is not None and (dec_dt - obs_dt).total_seconds() > float(max_age_days) * 86400.0:
            return _fail(f"STALE_FX_RATE({ccy}->{base})", pair=norm_pair or expected_pair, source=source)

    return {
        "ok": True,
        "rate": eff_rate,
        "raw_rate": rate_f,
        "quote_unit": q_unit,
        "pair": norm_pair or expected_pair,
        "source": source,
        "source_id": str(meta.get("source_id") or ""),
        "observed_at": obs_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ") if obs_dt is not None else "",
        "received_at": rec_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ") if rec_dt is not None else "",
        "is_fallback": False,
        "reason": "OK",
    }
