"""Canonical market catalog shared by pipeline code and GitHub Actions."""

from __future__ import annotations

import json
import sys


CORE_MARKETS = (
    "SP500",
    "NASDAQ",
    "RUSSELL2000",
    "KOSPI",
    "KOSDAQ",
)

# Canonical values that the runtime accepts in the universe's ``market`` column.
# Keep exchange-specific international tags in MARKET_ALIASES below.
ALL_MARKETS = CORE_MARKETS + (
    "CHINA",
    "JAPAN",
    "INDIA",
    "EUROPE",
    "VIETNAM",
    "TAIWAN",
    "AUSTRALIA",
    "BRAZIL",
    "HKEX",
    "SINGAPORE",
    "CANADA",
    "NYSE",
    "AMEX",
    "US",
    "KONEX",
    "KRX",
)

# One job per market where possible. KRX is a composite universe containing the
# canonical Korean listings plus legacy symbols tagged simply as KRX.
ALL_TARGETS = (
    "SP500",
    "NASDAQ",
    "RUSSELL2000",
    "KRX",
    "CHINA",
    "JAPAN",
    "INDIA",
    "EUROPE",
    "VIETNAM",
    "TAIWAN",
    "AUSTRALIA",
    "BRAZIL",
    "HKEX",
    "SINGAPORE",
    "CANADA",
    "NYSE",
    "AMEX",
    "US",
)

MARKET_ALIASES = {
    "CHINA_SSE": "CHINA",
    "CHINA_SZSE": "CHINA",
    "SSE": "CHINA",
    "SZSE": "CHINA",
    "JAPAN_TSE": "JAPAN",
    "TSE": "JAPAN",
    "INDIA_NSE": "INDIA",
    "INDIA_BSE": "INDIA",
    "NSE": "INDIA",
    "BSE": "INDIA",
    "EUROPE_STOXX": "EUROPE",
    "STOXX": "EUROPE",
    "DAX": "EUROPE",
    "FTSE": "EUROPE",
    "CAC": "EUROPE",
    "VIETNAM_HOSE": "VIETNAM",
    "HOSE": "VIETNAM",
    "TAIWAN_TWSE": "TAIWAN",
    "TWSE": "TAIWAN",
    "AUSTRALIA_ASX": "AUSTRALIA",
    "ASX": "AUSTRALIA",
    "BRAZIL_B3": "BRAZIL",
    "B3": "BRAZIL",
    "HONGKONG": "HKEX",
    "SINGAPORE_SGX": "SINGAPORE",
    "SGX": "SINGAPORE",
    "CANADA_TSX": "CANADA",
    "TSX": "CANADA",
}

TARGET_GROUPS = {
    "ALL": ALL_TARGETS,
    "GLOBAL": ALL_TARGETS,
    "CORE_5": CORE_MARKETS,
    "CORE5": CORE_MARKETS,
    "KRX": ("KOSPI", "KOSDAQ", "KONEX", "KRX"),
    "KOREA": ("KOSPI", "KOSDAQ", "KONEX", "KRX"),
    "ASIA_DEV": ("JAPAN", "TAIWAN", "HKEX", "SINGAPORE"),
    "ASIA_EMG": ("CHINA", "INDIA", "VIETNAM"),
    "COMMODITY": ("AUSTRALIA", "BRAZIL", "CANADA"),
    "CN": ("CHINA",),
    "JP": ("JAPAN",),
    "IN": ("INDIA",),
    "EU": ("EUROPE",),
    "VN": ("VIETNAM",),
    "TW": ("TAIWAN",),
    "AU": ("AUSTRALIA",),
    "BR": ("BRAZIL",),
    "HK": ("HKEX",),
    "SG": ("SINGAPORE",),
    "CA": ("CANADA",),
    "RUSSELL": ("RUSSELL2000",),
}
TARGET_GROUPS.update({market: (market,) for market in ALL_MARKETS if market != "KRX"})
TARGET_GROUPS.update({alias: (canonical,) for alias, canonical in MARKET_ALIASES.items()})

# Raw market tags accepted from the stored universe before alias normalization.
SUPPORTED_MARKET_CODES = frozenset(ALL_MARKETS) | frozenset(MARKET_ALIASES)


def resolve_matrix_targets(target: str) -> list[str]:
    """Expand a workflow input into independent pipeline matrix jobs."""
    key = target.strip().upper()
    if key == "KRX":
        return ["KRX"]
    try:
        markets = TARGET_GROUPS[key]
    except KeyError as exc:
        raise ValueError(f"Unsupported market target: {target!r}") from exc
    return list(markets)


def resolve_market_target(target: str) -> list[str]:
    """Expand a target or comma-separated targets to canonical universe labels."""
    expanded: list[str] = []
    for item in target.split(","):
        key = item.strip().upper()
        if not key:
            continue
        try:
            markets = TARGET_GROUPS[key]
        except KeyError as exc:
            raise ValueError(f"Unsupported market target: {item!r}") from exc
        for market in markets:
            if market == "KRX":
                expanded.extend(("KOSPI", "KOSDAQ", "KONEX", "KRX"))
            else:
                expanded.append(market)
    return list(dict.fromkeys(expanded))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python market_catalog.py TARGET")
    try:
        print(json.dumps(resolve_matrix_targets(sys.argv[1])))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
