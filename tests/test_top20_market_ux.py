"""Tests for Top-20 global market UX revamp across navigation, switcher, hub, links, and region filters."""

from __future__ import annotations

import re
from pathlib import Path

from src.generate_report import EnsembleData, EnsembleMarket, EnsembleRow, build_html
from src.report_multipage import build_all_pages, build_sticky_nav
from src.reporting.context import _prepare_report_context
from src.reporting.market_registry import (
    CORE_5_MARKETS,
    GLOBAL_20_MARKETS,
    INTL_15_MARKETS,
    MARKET_REGIONS,
    format_market_yahoo_symbol,
    get_adjacent_markets,
)
from src.reporting.parsers import make_stock_link


def test_market_registry_covers_all_20_unique_markets():
    assert len(GLOBAL_20_MARKETS) == 20
    assert len(set(GLOBAL_20_MARKETS)) == 20
    assert len(CORE_5_MARKETS) == 5
    assert len(INTL_15_MARKETS) == 15
    region_union = [m for r in MARKET_REGIONS for m in r["markets"]]
    assert region_union == list(GLOBAL_20_MARKETS)


def test_yahoo_suffix_links_for_global_markets():
    assert format_market_yahoo_symbol("7203", "JAPAN_TSE") == "7203.T"
    assert format_market_yahoo_symbol("7203.T", "JAPAN_TSE") == "7203.T"
    assert format_market_yahoo_symbol("0700", "HKEX") == "0700.HK"
    assert format_market_yahoo_symbol("RELIANCE", "INDIA_NSE") == "RELIANCE.NS"
    assert format_market_yahoo_symbol("AAPL", "SP500") == "AAPL"
    link_jp = make_stock_link("7203", "JAPAN_TSE")
    assert "https://finance.yahoo.com/quote/7203.T" in link_jp
    link_kr = make_stock_link("005930", "KOSPI")
    assert "m.stock.naver.com/domestic/stock/005930/total" in link_kr


def test_adjacent_markets_wrap_around():
    prev_m, next_m = get_adjacent_markets(GLOBAL_20_MARKETS[0], list(GLOBAL_20_MARKETS))
    assert prev_m == GLOBAL_20_MARKETS[-1]
    assert next_m == GLOBAL_20_MARKETS[1]


def test_sticky_nav_uses_global_dropdown_and_highlights_intl_active():
    nav_index = build_sticky_nav("index", "2026-12-27 15:00 KST", list(GLOBAL_20_MARKETS))
    assert 'id="nav-global-dropdown"' in nav_index
    assert "글로벌 (15)" in nav_index
    assert '<a href="index.html" class="nav-link active nav-active">' in nav_index
    for m in GLOBAL_20_MARKETS:
        assert f'href="market_{m.lower()}.html"' in nav_index

    nav_jp = build_sticky_nav("japan_tse", "2026-12-27 15:00 KST", list(GLOBAL_20_MARKETS))
    assert "nav-global-trigger has-active" in nav_jp
    assert '<a href="market_japan_tse.html" class="nav-link active nav-active">' in nav_jp


def test_build_all_pages_emits_20_market_pages_and_region_filters(tmp_path: Path):
    ens = EnsembleData(date="2026-12-27")
    for m in ("KOSPI", "SP500", "JAPAN_TSE", "CHINA_SSE", "GERMANY_DAX", "AUSTRALIA_ASX"):
        mk = EnsembleMarket(market=m)
        sym = "7203" if m == "JAPAN_TSE" else ("005930" if m == "KOSPI" else "TST")
        mk.rows.append(EnsembleRow(rank=1, symbol=sym, name=f"Test {m}", score="80.0%", expected_return="+5.0%"))
        ens.markets.append(mk)

    ctx = _prepare_report_context(
        ensemble=ens,
        surge_date="2026-12-27",
        surge_sections=[],
        vcp_date="2026-12-27",
        vcp_rows=[],
        lag_date="2026-12-27",
        follower_rows=[],
        leader_rows=[],
    )
    generated = build_all_pages(ctx, tmp_path)
    for m in GLOBAL_20_MARKETS:
        p = tmp_path / f"market_{m.lower()}.html"
        assert p.exists(), f"Missing generated page {p.name}"
        assert m.lower() in generated

    idx_html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "global-market-hub" in idx_html
    assert "data-region-mkts=" in idx_html
    assert len(idx_html.encode("utf-8")) < 1024 * 1024

    jp_html = (tmp_path / "market_japan_tse.html").read_text(encoding="utf-8")
    assert "일본 TSE (JAPAN_TSE)" in jp_html
    assert "https://finance.yahoo.com/quote/7203.T" in jp_html
    assert 'id="market-jump-select"' in jp_html
    assert "filterSwitcherRegion" in jp_html
    assert len(re.findall(r"<th\b", jp_html)) == 42
