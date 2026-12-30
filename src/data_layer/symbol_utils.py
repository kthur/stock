"""Shared yfinance symbol/suffix normalization helpers (DAG-safe under data_layer)."""
from __future__ import annotations

from typing import Dict, Mapping, Optional

# yfinance suffix mapping for global stock markets (SSOT)
_MARKET_SUFFIX_MAP: Dict[str, str] = {
    'KOSPI': '.KS',
    'KOSDAQ': '.KQ',
    'KRX': '.KS',
    'CHINA_SSE': '.SS',
    'SSE': '.SS',
    'CHINA_SZSE': '.SZ',
    'SZSE': '.SZ',
    'JAPAN_TSE': '.T',
    'TSE': '.T',
    'VIETNAM_HOSE': '.VN',
    'HOSE': '.VN',
    'INDIA_NSE': '.NS',
    'NSE': '.NS',
    'INDIA_BSE': '.BO',
    'BSE': '.BO',
    'TAIWAN_TWSE': '.TW',
    'TWSE': '.TW',
    'AUSTRALIA_ASX': '.AX',
    'ASX': '.AX',
    'BRAZIL_B3': '.SA',
    'B3': '.SA',
    'HKEX': '.HK',
    'SINGAPORE_SGX': '.SI',
    'SGX': '.SI',
    'CANADA_TSX': '.TO',
    'TSX': '.TO',
    'UK_LSE': '.L',
    'LSE': '.L',
    'GERMANY_DAX': '.DE',
    'DAX': '.DE',
    'FRANCE_CAC': '.PA',
    'CAC': '.PA',
    'SWISS_SIX': '.SW',
    'SIX': '.SW',
}
_KR_MARKET_SUFFIX: Dict[str, str] = _MARKET_SUFFIX_MAP  # backward compatibility alias

_KNOWN_YF_SUFFIXES = (
    '.KS', '.KQ', '.SS', '.SZ', '.T', '.VN', '.NS', '.BO',
    '.DE', '.PA', '.AS', '.L', '.SW', '.MI', '.TW', '.TWO',
    '.AX', '.SA', '.HK', '.SI', '.TO',
)

_US_MARKETS = ('SP500', 'NASDAQ', 'RUSSELL2000', 'NYSE', 'AMEX', 'US')


def format_canonical_yf_symbol(
    symbol: str,
    market: Optional[str] = None,
    suffix_map: Optional[Mapping[str, str]] = None,
) -> str:
    """Format symbol for yfinance downloading based on market and international ticker conventions.

    HKEX normalization: HK ticker codes must be 4-digit zero-padded integers (e.g. "1281.HK",
    "0700.HK"). Leading zeros beyond 4 digits (e.g. "01281" from fdr.StockListing) are stripped
    via int() conversion so that yfinance receives the canonical form.
    """
    m = str(market or '').strip().upper()
    s = str(symbol or '').strip()
    eff_map = suffix_map if suffix_map is not None else _MARKET_SUFFIX_MAP

    # ── HKEX: normalize BEFORE the generic suffix early-return ──────────────
    # Handles both bare codes ("01281", "700") and already-suffixed ("01281.HK")
    # regardless of whether market is explicit or inferred from the .HK suffix.
    is_hk_market = (m == 'HKEX')
    is_hk_suffix = s.upper().endswith('.HK')
    if is_hk_market or is_hk_suffix:
        numeric_part = s.split('.')[0]  # "01281.HK" -> "01281", "1281" -> "1281"
        if numeric_part.isdigit():
            # int() strips leading zeros; :04d re-pads to minimum 4 digits
            return f"{int(numeric_part):04d}.HK"
        # Non-numeric HK symbol (e.g. "HSBA.HK") — keep as-is with suffix
        return s if is_hk_suffix else f"{s}.HK"
    # ────────────────────────────────────────────────────────────────────────

    if any(s.upper().endswith(sfx) for sfx in _KNOWN_YF_SUFFIXES):
        return s

    if m in ('KOSPI', 'KOSDAQ', 'KRX'):
        canonical = s.zfill(6) if s.isdigit() and len(s) <= 6 else s
        suffix = eff_map.get(m, '.KS')
        return f"{canonical}{suffix}"

    if m in eff_map:
        suffix = eff_map[m]
        return f"{s}{suffix}"

    if m in _US_MARKETS:
        return s.replace('.', '-')

    # Fallback: if purely numeric and no explicit market specified, assume KRX
    if not m and s.isdigit() and len(s) <= 6:
        return f"{s.zfill(6)}.KS"

    return s
