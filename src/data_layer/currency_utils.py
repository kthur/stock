"""Canonical market & symbol currency normalization utilities."""

from __future__ import annotations

from typing import Dict, Optional

try:
    from src.config import MARKET_COST_REGISTRY as _CONFIG_MARKET_COST_REGISTRY
except Exception:  # pragma: no cover - standalone fallback
    _CONFIG_MARKET_COST_REGISTRY = {
        "SP500": {"aliases": ("S&P500", "NYSE", "US", "AMEX")},
        "NASDAQ": {"aliases": ()},
        "RUSSELL2000": {"aliases": ("RUSSELL",)},
        "KOSPI": {"aliases": ("KRX",)},
        "KOSDAQ": {"aliases": ()},
        "CHINA_SSE": {"aliases": ("CHINA", "SSE", "CSI300")},
        "CHINA_SZSE": {"aliases": ("SZSE",)},
        "JAPAN_TSE": {"aliases": ("JAPAN", "TSE", "NIKKEI", "TOPIX")},
        "INDIA_NSE": {"aliases": ("INDIA", "NSE", "NIFTY50")},
        "INDIA_BSE": {"aliases": ("BSE", "SENSEX")},
        "EUROPE_STOXX": {"aliases": ("EUROPE", "STOXX", "DAX", "FTSE", "CAC")},
        "VIETNAM_HOSE": {"aliases": ("VIETNAM", "HOSE", "VN30", "HNX")},
        "TAIWAN_TWSE": {"aliases": ("TAIWAN", "TWSE", "TAIEX")},
        "AUSTRALIA_ASX": {"aliases": ("AUSTRALIA", "ASX", "ASX200")},
        "BRAZIL_B3": {"aliases": ("BRAZIL", "B3", "IBOVESPA")},
        "HKEX": {"aliases": ("HONGKONG", "HANGSENG")},
        "SINGAPORE_SGX": {"aliases": ("SINGAPORE", "SGX", "STI")},
        "CANADA_TSX": {"aliases": ("CANADA", "TSX")},
    }

MARKET_ALIASES: Dict[str, str] = {
    "sp500": "SP500",
    "s&p500": "SP500",
    "^gspc": "SP500",
    "gspc": "SP500",
    "us": "SP500",
    "nyse": "SP500",
    "amex": "SP500",
    "nasdaq": "NASDAQ",
    "^ixic": "NASDAQ",
    "ixic": "NASDAQ",
    "russell2000": "RUSSELL2000",
    "russell": "RUSSELL2000",
    "^rut": "RUSSELL2000",
    "rut": "RUSSELL2000",
    "kospi": "KOSPI",
    "krx": "KOSPI",
    "^ks11": "KOSPI",
    "ks11": "KOSPI",
    "kosdaq": "KOSDAQ",
    "^kq11": "KOSDAQ",
    "kq11": "KOSDAQ",
    "uk": "EUROPE_STOXX",
}
for _canon_mkt, _mkt_info in _CONFIG_MARKET_COST_REGISTRY.items():
    MARKET_ALIASES.setdefault(_canon_mkt.lower(), _canon_mkt)
    for _alias in _mkt_info.get("aliases", ()):
        MARKET_ALIASES.setdefault(str(_alias).strip().lower(), _canon_mkt)

MARKET_CURRENCY_MAP: Dict[str, str] = {
    "KOSPI": "KRW",
    "KOSDAQ": "KRW",
    "SP500": "USD",
    "NASDAQ": "USD",
    "RUSSELL2000": "USD",
    "CHINA_SSE": "CNY",
    "CHINA_SZSE": "CNY",
    "JAPAN_TSE": "JPY",
    "INDIA_NSE": "INR",
    "INDIA_BSE": "INR",
    "EUROPE_STOXX": "EUR",
    "VIETNAM_HOSE": "VND",
    "TAIWAN_TWSE": "TWD",
    "AUSTRALIA_ASX": "AUD",
    "BRAZIL_B3": "BRL",
    "HKEX": "HKD",
    "SINGAPORE_SGX": "SGD",
    "CANADA_TSX": "CAD",
    "TBILL_US": "USD",
    "SHY": "USD",
    "IEF": "USD",
    "TLT": "USD",
    "TIP": "USD",
    "KTB_10Y": "KRW",
    "GOLD": "USD",
    "SILVER": "USD",
    "COMMODITY_DBC": "USD",
    "COPPER": "USD",
    "AGRI_DBA": "USD",
    "DXY_USD": "USD",
    "FX_JPY": "USD",
    "FX_EUR": "USD",
    "FX_AUD": "USD",
    "SECTOR_TECH": "USD",
    "SECTOR_SEMIS": "USD",
    "SECTOR_ENERGY": "USD",
    "SECTOR_HEALTH": "USD",
    "GOLD_MINERS": "USD",
    "REIT_US": "USD",
    "CREDIT_HY": "USD",
    "CREDIT_IG": "USD",
    "CREDIT_EM": "USD",
    "SECTOR_STAPLES": "USD",
    "SECTOR_UTILITIES": "USD",
    "SECTOR_FINANCIALS": "USD",
    "SECTOR_DEFENSE": "USD",
}


def normalize_market(market: Optional[str]) -> str:
    """Normalizes any market identifier or ticker to canonical market name."""
    if not market:
        return "SP500"
    k = str(market).strip().lower()
    return MARKET_ALIASES.get(k, str(market).strip().upper())


def is_krx_market(market: str) -> bool:
    """Returns True if the market belongs to Korea Exchange (KOSPI or KOSDAQ)."""
    m = normalize_market(market)
    return m in ("KOSPI", "KOSDAQ")


def get_market_currency(market: Optional[str]) -> str:
    """Returns canonical base currency for any of the 18 supported markets or aliases."""
    if not market:
        return "USD"
    raw_u = str(market).strip().upper()
    if raw_u in ("FTSE", "UK", "UK_LSE", "LSE"):
        return "GBP"
    if raw_u in ("SWISS_SIX", "SIX", "SWISS"):
        return "CHF"
    norm = normalize_market(market)
    return MARKET_CURRENCY_MAP.get(norm, "USD")


def get_symbol_currency(symbol: Optional[str], market: Optional[str] = None) -> str:
    """Resolve exact trading currency for an international or domestic equity symbol."""
    sym_u = str(symbol or "").strip().upper()
    if sym_u.endswith(".L"):
        return "GBP"
    if sym_u.endswith(".SW"):
        return "CHF"
    if sym_u.endswith((".DE", ".PA", ".AS", ".MC", ".MI", ".BR", ".LS", ".HE", ".VI")):
        return "EUR"
    if sym_u.endswith(".T"):
        return "JPY"
    if sym_u.endswith((".SS", ".SZ")):
        return "CNY"
    if sym_u.endswith(".HK"):
        return "HKD"
    if sym_u.endswith((".TW", ".TWO")):
        return "TWD"
    if sym_u.endswith((".NS", ".BO")):
        return "INR"
    if sym_u.endswith(".AX"):
        return "AUD"
    if sym_u.endswith(".TO"):
        return "CAD"
    if sym_u.endswith(".SI"):
        return "SGD"
    if sym_u.endswith(".SA"):
        return "BRL"
    if sym_u.endswith(".VN"):
        return "VND"
    if sym_u.endswith((".KS", ".KQ")) or (sym_u.isdigit() and len(sym_u) == 6):
        return "KRW"
    return get_market_currency(market)


__all__ = [
    "MARKET_ALIASES",
    "MARKET_CURRENCY_MAP",
    "normalize_market",
    "is_krx_market",
    "get_market_currency",
    "get_symbol_currency",
]
