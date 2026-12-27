"""Unit tests for src/reporting/asset_utility.py — Real 30-Year Multi-Asset Utility Panels."""

from __future__ import annotations

import re
from pathlib import Path

from src.generate_report import EnsembleData, EnsembleMarket, EnsembleRow
from src.report_multipage import build_all_pages
from src.reporting.asset_utility import (
    _GLOBAL_20C_SUMMARY_PATH,
    _LEGACY_46_SUMMARY_PATH,
    _classify_utility,
    build_global_asset_utility_html,
    build_market_asset_utility_html,
    load_multi_asset_history,
)
from src.reporting.context import _prepare_report_context
from src.reporting.market_registry import GLOBAL_20_MARKETS


def test_asset_utility_sources_are_non_quarantined_verified_benchmarks():
    assert "archived_quarantined" not in str(_GLOBAL_20C_SUMMARY_PATH)
    assert "archived_quarantined" not in str(_LEGACY_46_SUMMARY_PATH)
    assert _GLOBAL_20C_SUMMARY_PATH.exists()
    assert _LEGACY_46_SUMMARY_PATH.exists()


def test_load_multi_asset_history_merges_global_and_legacy_sleeves():
    data = load_multi_asset_history()
    assets = data["assets"]
    assert len(assets) >= 88
    for key in ("KTB_10Y", "FX_JPY", "FX_EUR", "FX_AUD", "EUROPE_STOXX", "GOLD", "IEF", "EQ_DE_DAX", "BOND_DE_10Y", "TBILL_US"):
        assert key in assets, f"Missing expected verified sleeve: {key}"
        assert "sharpe" in assets[key]
        assert "mdd_pct" in assets[key]
        assert "cagr_pct" in assets[key]


def test_market_asset_utility_html_all_20_markets_have_zero_th_tags():
    for mkt in GLOBAL_20_MARKETS:
        frag = build_market_asset_utility_html(mkt)
        assert frag, f"Empty asset utility panel for {mkt}"
        assert 'id="market-asset-utility"' in frag
        assert "allocation_quilt.html" in frag
        assert "Sharpe" in frag
        assert "MDD" in frag
        assert "CAGR" in frag
        assert len(re.findall(r"<th\b", frag)) == 0, f"Unexpected <th> inside {mkt} asset utility panel"

    jp = build_market_asset_utility_html("JAPAN_TSE")
    assert "일본 국채 10Y" in jp
    assert "엔화 (JPY)" in jp

    de = build_market_asset_utility_html("GERMANY_DAX")
    assert "독일 분트 10Y" in de
    assert "유럽 STOXX" in de


def test_classify_utility_honest_tags():
    assert _classify_utility({"cagr_pct": 6.27, "annualized_volatility_pct": 17.49, "sharpe": 0.24, "mdd_pct": -46.23})[0] == "⚖️ 분산·균형"
    assert _classify_utility({"cagr_pct": 0.15, "annualized_volatility_pct": 8.80, "sharpe": -0.21, "mdd_pct": -43.33})[0] == "📉 장기 부진"
    assert _classify_utility({"cagr_pct": 2.18, "annualized_volatility_pct": 0.39, "sharpe": 0.47, "mdd_pct": -0.78})[0] == "🛡️ 저변동 방어"
    assert _classify_utility({"cagr_pct": 10.55, "annualized_volatility_pct": 17.44, "sharpe": 0.49, "mdd_pct": -45.56})[0] == "⚡ 고효율 알파"


def test_global_asset_utility_html_tabs_and_filter_js():
    frag = build_global_asset_utility_html()
    assert 'id="global-asset-utility"' in frag
    assert "allocation_quilt.html" in frag
    assert "filterAssetUtility" in frag
    for tab in ("all", "equity", "bond", "commodity", "sector_credit", "fx"):
        assert f"filterAssetUtility('{tab}'" in frag
    assert len(re.findall(r"<th\b", frag)) == 0


def test_built_pages_embed_asset_utility_and_preserve_contracts(tmp_path: Path):
    ens = EnsembleData(date="2026-12-27")
    for m in ("KOSPI", "SP500", "JAPAN_TSE", "GERMANY_DAX"):
        mk = EnsembleMarket(market=m)
        mk.rows.append(EnsembleRow(rank=1, symbol="TST", name=f"Test {m}", score="80.0%", expected_return="+5.0%"))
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
    build_all_pages(ctx, tmp_path)

    idx_html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert 'id="global-asset-utility"' in idx_html
    assert len(idx_html.encode("utf-8")) < 1024 * 1024

    for m in GLOBAL_20_MARKETS:
        p = tmp_path / f"market_{m.lower()}.html"
        content = p.read_text(encoding="utf-8")
        assert 'id="market-asset-utility"' in content, f"Missing panel in {p.name}"
        assert 'href="#market-asset-utility"' in content, f"Missing anchor link in {p.name}"
        assert len(re.findall(r"<th\b", content)) == 42, f"Broken 42-col table contract in {p.name}"
