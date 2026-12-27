"""
src/reporting/market_registry.py — SSOT UX Metadata for Top-20 Global Markets.

Centralizes display labels, region groupings, flags, currencies, Yahoo Finance
exchange suffixes, and KST regular trading sessions so navigation, regional
filters, market overview cards, external quote links, and live session status
stay completely consistent across all 20 market pages.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple


MARKET_REGIONS: Tuple[Dict[str, object], ...] = (
    {
        "id": "CORE_5",
        "label": "핵심 5 (KR·US)",
        "short": "핵심 5",
        "icon": "⭐",
        "markets": ("KOSPI", "KOSDAQ", "SP500", "NASDAQ", "RUSSELL2000"),
    },
    {
        "id": "ASIA_DEV",
        "label": "아시아 선진",
        "short": "아시아 선진",
        "icon": "🌏",
        "markets": ("JAPAN_TSE", "TAIWAN_TWSE", "HKEX", "SINGAPORE_SGX"),
    },
    {
        "id": "ASIA_EMG",
        "label": "아시아 신흥",
        "short": "아시아 신흥",
        "icon": "🚀",
        "markets": ("CHINA_SSE", "CHINA_SZSE", "INDIA_NSE", "VIETNAM_HOSE"),
    },
    {
        "id": "EUROPE",
        "label": "유럽",
        "short": "유럽",
        "icon": "🌍",
        "markets": ("UK_LSE", "GERMANY_DAX", "FRANCE_CAC", "SWISS_SIX"),
    },
    {
        "id": "COMMODITY",
        "label": "원자재·아메리카",
        "short": "원자재",
        "icon": "🌎",
        "markets": ("CANADA_TSX", "AUSTRALIA_ASX", "BRAZIL_B3"),
    },
)

GLOBAL_20_MARKETS: Tuple[str, ...] = tuple(
    mkt for region in MARKET_REGIONS for mkt in region["markets"]  # type: ignore[attr-defined]
)
CORE_5_MARKETS: Tuple[str, ...] = MARKET_REGIONS[0]["markets"]  # type: ignore[assignment]
INTL_15_MARKETS: Tuple[str, ...] = GLOBAL_20_MARKETS[5:]

# hours_kst: list of (start_minute, end_minute) weekday KST ranges (supports wraparound e.g. [1410, 360]).
MARKET_UX_INFO: Dict[str, Dict[str, object]] = {
    "KOSPI": {"flag": "🇰🇷", "label": "KOSPI", "short": "KOSPI", "name_ko": "한국 코스피", "region": "CORE_5", "currency": "KRW", "yf_suffix": ".KS", "hours_kst": [[540, 930]]},
    "KOSDAQ": {"flag": "🇰🇷", "label": "KOSDAQ", "short": "KOSDAQ", "name_ko": "한국 코스닥", "region": "CORE_5", "currency": "KRW", "yf_suffix": ".KQ", "hours_kst": [[540, 930]]},
    "SP500": {"flag": "🇺🇸", "label": "S&P 500", "short": "S&P 500", "name_ko": "미국 S&P 500", "region": "CORE_5", "currency": "USD", "yf_suffix": "", "hours_kst": [[1410, 360]]},
    "NASDAQ": {"flag": "🇺🇸", "label": "NASDAQ", "short": "NASDAQ", "name_ko": "미국 나스닥", "region": "CORE_5", "currency": "USD", "yf_suffix": "", "hours_kst": [[1410, 360]]},
    "RUSSELL2000": {"flag": "🇺🇸", "label": "Russell 2000", "short": "Russell", "name_ko": "미국 러셀 2000", "region": "CORE_5", "currency": "USD", "yf_suffix": "", "hours_kst": [[1410, 360]]},
    "JAPAN_TSE": {"flag": "🇯🇵", "label": "일본 TSE", "short": "JP", "name_ko": "일본 도쿄증권거래소", "region": "ASIA_DEV", "currency": "JPY", "yf_suffix": ".T", "hours_kst": [[540, 690], [750, 900]]},
    "TAIWAN_TWSE": {"flag": "🇹🇼", "label": "대만 TWSE", "short": "TW", "name_ko": "대만 증권거래소", "region": "ASIA_DEV", "currency": "TWD", "yf_suffix": ".TW", "hours_kst": [[600, 870]]},
    "HKEX": {"flag": "🇭🇰", "label": "홍콩 HKEX", "short": "HK", "name_ko": "홍콩 증권거래소", "region": "ASIA_DEV", "currency": "HKD", "yf_suffix": ".HK", "hours_kst": [[630, 780], [840, 1020]]},
    "SINGAPORE_SGX": {"flag": "🇸🇬", "label": "싱가포르 SGX", "short": "SG", "name_ko": "싱가포르 거래소", "region": "ASIA_DEV", "currency": "SGD", "yf_suffix": ".SI", "hours_kst": [[600, 780], [840, 1080]]},
    "CHINA_SSE": {"flag": "🇨🇳", "label": "중국 SSE", "short": "CN-SH", "name_ko": "중국 상하이거래소", "region": "ASIA_EMG", "currency": "CNY", "yf_suffix": ".SS", "hours_kst": [[630, 750], [840, 960]]},
    "CHINA_SZSE": {"flag": "🇨🇳", "label": "중국 SZSE", "short": "CN-SZ", "name_ko": "중국 선전거래소", "region": "ASIA_EMG", "currency": "CNY", "yf_suffix": ".SZ", "hours_kst": [[630, 750], [840, 960]]},
    "INDIA_NSE": {"flag": "🇮🇳", "label": "인도 NSE", "short": "IN", "name_ko": "인도 국립증권거래소", "region": "ASIA_EMG", "currency": "INR", "yf_suffix": ".NS", "hours_kst": [[765, 1140]]},
    "VIETNAM_HOSE": {"flag": "🇻🇳", "label": "베트남 HOSE", "short": "VN", "name_ko": "베트남 호찌민거래소", "region": "ASIA_EMG", "currency": "VND", "yf_suffix": ".VN", "hours_kst": [[660, 810], [900, 1005]]},
    "UK_LSE": {"flag": "🇬🇧", "label": "영국 LSE", "short": "UK", "name_ko": "영국 런던증권거래소", "region": "EUROPE", "currency": "GBP", "yf_suffix": ".L", "hours_kst": [[1020, 90]]},
    "GERMANY_DAX": {"flag": "🇩🇪", "label": "독일 DAX", "short": "DE", "name_ko": "독일 프랑크푸르트(DAX)", "region": "EUROPE", "currency": "EUR", "yf_suffix": ".DE", "hours_kst": [[1020, 90]]},
    "FRANCE_CAC": {"flag": "🇫🇷", "label": "프랑스 CAC", "short": "FR", "name_ko": "프랑스 파리(CAC)", "region": "EUROPE", "currency": "EUR", "yf_suffix": ".PA", "hours_kst": [[1020, 90]]},
    "SWISS_SIX": {"flag": "🇨🇭", "label": "스위스 SIX", "short": "CH", "name_ko": "스위스 증권거래소", "region": "EUROPE", "currency": "CHF", "yf_suffix": ".SW", "hours_kst": [[1020, 90]]},
    "CANADA_TSX": {"flag": "🇨🇦", "label": "캐나다 TSX", "short": "CA", "name_ko": "캐나다 토론토거래소", "region": "COMMODITY", "currency": "CAD", "yf_suffix": ".TO", "hours_kst": [[1410, 360]]},
    "AUSTRALIA_ASX": {"flag": "🇦🇺", "label": "호주 ASX", "short": "AU", "name_ko": "호주 증권거래소", "region": "COMMODITY", "currency": "AUD", "yf_suffix": ".AX", "hours_kst": [[480, 840]]},
    "BRAZIL_B3": {"flag": "🇧🇷", "label": "브라질 B3", "short": "BR", "name_ko": "브라질 상파울루(B3)", "region": "COMMODITY", "currency": "BRL", "yf_suffix": ".SA", "hours_kst": [[1320, 300]]},
}

_REGION_META_BY_ID: Dict[str, Dict[str, object]] = {str(r["id"]): r for r in MARKET_REGIONS}


def get_market_ux(market: str) -> Dict[str, object]:
    """Return UX metadata dict for a market key (with safe fallback)."""
    key = str(market or "").upper()
    return MARKET_UX_INFO.get(
        key,
        {"flag": "🌐", "label": key or "GLOBAL", "short": key or "GLB", "name_ko": key or "글로벌", "region": "CORE_5", "currency": "USD", "yf_suffix": "", "hours_kst": []},
    )


def format_market_label(market: str, *, with_flag: bool = True) -> str:
    """Return friendly label such as '🇯🇵 일본 TSE' or '🇺🇸 S&P 500'."""
    info = get_market_ux(market)
    lbl = str(info["label"])
    if not with_flag:
        return lbl
    return f"{info['flag']} {lbl}"


def get_region_for_market(market: str) -> str:
    return str(get_market_ux(market).get("region", "CORE_5"))


def get_region_label(region_id: str) -> str:
    meta = _REGION_META_BY_ID.get(region_id)
    if not meta:
        return region_id
    return f"{meta['icon']} {meta['short']}"


def get_adjacent_markets(market: str, ordered_markets: List[str]) -> Tuple[Optional[str], Optional[str]]:
    """Return (prev_market, next_market) wrapping around ordered_markets."""
    mkt = str(market or "").upper()
    if not ordered_markets or mkt not in ordered_markets:
        return None, None
    idx = ordered_markets.index(mkt)
    prev_m = ordered_markets[(idx - 1) % len(ordered_markets)]
    next_m = ordered_markets[(idx + 1) % len(ordered_markets)]
    if prev_m == mkt:
        return None, None
    return prev_m, next_m


def format_market_yahoo_symbol(symbol: str, market: str) -> str:
    """Append Yahoo Finance exchange suffix for non-US symbols lacking an explicit suffix."""
    sym = str(symbol or "").strip()
    if not sym:
        return sym
    if any(ch in sym for ch in (".", "^", "=")):
        return sym
    suffix = str(get_market_ux(market).get("yf_suffix", ""))
    if not suffix:
        return sym
    return f"{sym}{suffix}"


def get_session_schedule_payload() -> Dict[str, Dict[str, object]]:
    """Compact JSON-serializable schedule map for live client-side global session badges."""
    return {
        mkt: {
            "label": info["label"],
            "flag": info["flag"],
            "region": info["region"],
            "hours": info["hours_kst"],
        }
        for mkt, info in MARKET_UX_INFO.items()
    }
