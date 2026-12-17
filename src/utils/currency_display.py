"""
currency_display.py — Display Currency Formatting Helpers (USD Primary + KRW Secondary)

Provides zero-dependency helpers for formatting monetary figures across HTML
dashboards, Markdown benchmark reports, and CLI summaries with USD as the
primary display currency and KRW in parentheses, while leaving underlying
simulation and accounting values unchanged.
"""

from __future__ import annotations

import math
import re
from typing import Optional, Tuple

DEFAULT_USDKRW_RATE: float = 1380.0


def extract_usdkrw_rate(
    value: Optional[object],
    default: float = DEFAULT_USDKRW_RATE,
) -> float:
    """Parse a USD/KRW FX rate from numeric input or report text such as '1,342.08 KRW'."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) and 500.0 <= num <= 5000.0 else default

    text = str(value).strip()
    if not text:
        return default
    m = re.search(r"[\d,]+(?:\.\d+)?", text)
    if not m:
        return default
    try:
        num = float(m.group().replace(",", ""))
    except ValueError:
        return default
    return num if math.isfinite(num) and 500.0 <= num <= 5000.0 else default


def parse_money_amount_and_currency(
    raw_value: Optional[object],
    default_currency: str = "KRW",
) -> Tuple[Optional[float], str]:
    """Extract numeric amount and inferred source currency ('KRW' or 'USD').

    Legacy headers such as '1,000,000,000 KRW/USD' represent KRW-denominated
    capital unless USD is present without KRW.
    """
    default_ccy = str(default_currency or "KRW").strip().upper()
    if default_ccy not in ("KRW", "USD"):
        default_ccy = "KRW"

    if raw_value is None or isinstance(raw_value, bool):
        return None, default_ccy
    if isinstance(raw_value, (int, float)):
        num = float(raw_value)
        return (num if math.isfinite(num) else None), default_ccy

    text = str(raw_value).strip()
    if not text:
        return None, default_ccy

    upper = text.upper()
    if "KRW" in upper:
        ccy = "KRW"
    elif "USD" in upper or "$" in text:
        ccy = "USD"
    else:
        ccy = default_ccy

    m = re.search(r"[-+]?[\d,]+(?:\.\d+)?", text)
    if not m:
        return None, ccy
    try:
        num = float(m.group().replace(",", ""))
    except ValueError:
        return None, ccy
    return (num if math.isfinite(num) else None), ccy


def convert_to_usd_and_krw(
    amount: Optional[float],
    src_currency: str = "KRW",
    fx_rate: float = DEFAULT_USDKRW_RATE,
) -> Tuple[Optional[float], Optional[float]]:
    """Convert an amount in `src_currency` ('KRW' or 'USD') into (usd, krw)."""
    if amount is None or isinstance(amount, bool):
        return None, None
    val = float(amount)
    if not math.isfinite(val):
        return None, None

    eff_fx = extract_usdkrw_rate(fx_rate, default=DEFAULT_USDKRW_RATE)
    ccy = str(src_currency or "KRW").strip().upper()
    if ccy == "USD":
        return val, val * eff_fx
    return val / eff_fx, val


def format_compact_usd(usd_value: Optional[float]) -> str:
    """Format a USD magnitude cleanly using standard suffixes (K/M/B/T)."""
    if usd_value is None or isinstance(usd_value, bool):
        return "N/A"
    val = float(usd_value)
    if not math.isfinite(val):
        return "N/A"

    sign = "-" if val < 0 else ""
    abs_val = abs(val)
    if abs_val >= 1e12:
        return f"{sign}${abs_val / 1e12:,.2f}T"
    if abs_val >= 1e9:
        return f"{sign}${abs_val / 1e9:,.2f}B"
    if abs_val >= 1e6:
        return f"{sign}${abs_val / 1e6:,.2f}M"
    if abs_val >= 100.0:
        return f"{sign}${abs_val:,.0f}"
    if abs_val >= 1.0 or abs_val == 0.0:
        return f"{sign}${abs_val:,.2f}"
    return f"{sign}${abs_val:,.4f}"


def format_compact_krw(krw_value: Optional[float]) -> str:
    """Format KRW amount in 억원 when large, preserving existing Korean scale."""
    if krw_value is None or isinstance(krw_value, bool):
        return "N/A"
    val = float(krw_value)
    if not math.isfinite(val):
        return "N/A"
    return f"{val / 1e8:,.2f}억원"


def format_usd_amount(
    usd_value: Optional[float],
    decimals: Optional[int] = None,
) -> str:
    """Format exact USD value with adaptive precision when `decimals` is None."""
    if usd_value is None or isinstance(usd_value, bool):
        return "N/A"
    val = float(usd_value)
    if not math.isfinite(val):
        return "N/A"
    if decimals is None:
        abs_v = abs(val)
        if abs_v >= 100.0 or abs_v == 0.0:
            dec = 0
        elif abs_v >= 1.0:
            dec = 2
        else:
            dec = 4
    else:
        dec = max(0, int(decimals))
    sign = "-" if val < 0 else ""
    return f"{sign}${abs(val):,.{dec}f}"


def format_usd_with_krw(
    amount: Optional[object],
    src_currency: str = "KRW",
    fx_rate: float = DEFAULT_USDKRW_RATE,
    *,
    compact_usd: bool = False,
    compact_krw: bool = False,
    usd_decimals: Optional[int] = None,
    krw_decimals: int = 0,
    separator: str = " ",
) -> str:
    """Format a monetary figure with USD primary and KRW in parentheses.

    Examples:
        100_000_000 KRW @ 1380 -> '$72,464 (100,000,000 KRW)'
        15.0 KRW (fee, krw_decimals=2) -> '$0.0109 (15.00 KRW)'
        1_894_303_387.86 KRW (compact) -> '$1.37M (18.94억원)'
    """
    parsed_num, detected_ccy = parse_money_amount_and_currency(
        amount, default_currency=src_currency
    )
    usd_val, krw_val = convert_to_usd_and_krw(
        parsed_num, src_currency=detected_ccy, fx_rate=fx_rate
    )
    if usd_val is None or krw_val is None:
        return "N/A"

    usd_str = (
        format_compact_usd(usd_val)
        if compact_usd
        else format_usd_amount(usd_val, decimals=usd_decimals)
    )
    if compact_krw:
        krw_str = format_compact_krw(krw_val)
    else:
        krw_str = f"{krw_val:,.{max(0, int(krw_decimals))}f} KRW"

    return f"{usd_str}{separator}({krw_str})"
