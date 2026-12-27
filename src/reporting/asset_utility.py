"""
src/reporting/asset_utility.py — Real 30-Year Multi-Asset Utility Panels.

Layer 10 (`reporting`) module. Reads ONLY verified unscaled benchmark artifacts:
- `benchmarks/30year_global_20c_usd1x/backtest_30year_summary.json` (88 sleeves)
- `benchmarks/30year_multi_asset_usd1x/backtest_30year_summary.json` (fills KTB_10Y, FX_JPY/EUR/AUD, EUROPE_STOXX)

Renders pure CSS-grid panels (zero `<th>` elements so market page 42-column table
contracts remain invariant) showing:
1. Per-market useful companion assets (`market_*.html`): local equity history vs
   local sovereign bond, FX/carry, sector/commodity peers, and global safe havens.
2. Global Multi-Asset History Top Useful Assets (`index.html`): category-filterable
   ranking by Sharpe Ratio with volatility, MDD, CAGR, observation span, and honest caveats.
"""

from __future__ import annotations

import html
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GLOBAL_20C_SUMMARY_PATH = _REPO_ROOT / "benchmarks" / "30year_global_20c_usd1x" / "backtest_30year_summary.json"
_LEGACY_46_SUMMARY_PATH = _REPO_ROOT / "benchmarks" / "30year_multi_asset_usd1x" / "backtest_30year_summary.json"

_ASSET_LABELS: Dict[str, Tuple[str, str]] = {
    # Core & Global Equities
    "SP500": ("🇺🇸 S&P 500", "equity"),
    "NASDAQ": ("🇺🇸 NASDAQ", "equity"),
    "RUSSELL2000": ("🇺🇸 Russell 2000", "equity"),
    "KOSPI": ("🇰🇷 KOSPI", "equity"),
    "KOSDAQ": ("🇰🇷 KOSDAQ", "equity"),
    "JAPAN_TSE": ("🇯🇵 일본 TSE", "equity"),
    "CHINA_SSE": ("🇨🇳 중국 SSE", "equity"),
    "CHINA_SZSE": ("🇨🇳 중국 SZSE", "equity"),
    "HKEX": ("🇭🇰 홍콩 HKEX", "equity"),
    "INDIA_NSE": ("🇮🇳 인도 NSE", "equity"),
    "INDIA_BSE": ("🇮🇳 인도 BSE", "equity"),
    "TAIWAN_TWSE": ("🇹🇼 대만 TWSE", "equity"),
    "VIETNAM_HOSE": ("🇻🇳 베트남 HOSE", "equity"),
    "AUSTRALIA_ASX": ("🇦🇺 호주 ASX", "equity"),
    "BRAZIL_B3": ("🇧🇷 브라질 B3", "equity"),
    "SINGAPORE_SGX": ("🇸🇬 싱가포르 SGX", "equity"),
    "CANADA_TSX": ("🇨🇦 캐나다 TSX", "equity"),
    "EUROPE_STOXX": ("🇪🇺 유럽 STOXX", "equity"),
    "EQ_DE_DAX": ("🇩🇪 독일 DAX", "equity"),
    "EQ_GB_FTSE": ("🇬🇧 영국 FTSE", "equity"),
    "EQ_FR_CAC": ("🇫🇷 프랑스 CAC", "equity"),
    "EQ_CH_SMI": ("🇨🇭 스위스 SMI", "equity"),
    "EQ_NL_AEX": ("🇳🇱 네덜란드 AEX", "equity"),
    "EQ_IT_FTSEMIB": ("🇮🇹 이탈리아 FTSEMIB", "equity"),
    "EQ_ES_IBEX": ("🇪🇸 스페인 IBEX", "equity"),
    "EQ_SE_OMX": ("🇸🇪 스웨덴 OMX", "equity"),
    "EQ_NZ_NZX50": ("🇳🇿 뉴질랜드 NZX50", "equity"),
    "EQ_MX_IPC": ("🇲🇽 멕시코 IPC", "equity"),
    "EQ_ZA_TOP40": ("🇿🇦 남아공 TOP40", "equity"),
    "EQ_MY_KLSE": ("🇲🇾 말레이시아 KLSE", "equity"),
    # Rates / Sovereign Bonds
    "TBILL_US": ("💵 미국 T-Bill 3M", "bond"),
    "SHY": ("🏛️ 미국채 단기 (SHY)", "bond"),
    "IEF": ("🏛️ 미국채 중기 7-10Y (IEF)", "bond"),
    "TLT": ("🏛️ 미국채 장기 20Y+ (TLT)", "bond"),
    "TIP": ("🛡️ 미국 물가채 (TIPS)", "bond"),
    "KTB_10Y": ("🇰🇷 한국 국고채 10Y (ETF)", "bond"),
    "BOND_KR_10Y": ("🇰🇷 한국 국채 10Y", "bond"),
    "BOND_JP_10Y": ("🇯🇵 일본 국채 10Y", "bond"),
    "BOND_CN_BOND": ("🇨🇳 중국 국채", "bond"),
    "BOND_IN_10Y": ("🇮🇳 인도 국채 10Y", "bond"),
    "BOND_DE_10Y": ("🇩🇪 독일 분트 10Y", "bond"),
    "BOND_GB_10Y": ("🇬🇧 영국 길트 10Y", "bond"),
    "BOND_FR_10Y": ("🇫🇷 프랑스 국채 10Y", "bond"),
    "BOND_CH_10Y": ("🇨🇭 스위스 국채 10Y", "bond"),
    "BOND_CA_10Y": ("🇨🇦 캐나다 국채 10Y", "bond"),
    "BOND_AU_10Y": ("🇦🇺 호주 국채 10Y", "bond"),
    "BOND_SG_10Y": ("🇸🇬 싱가포르 국채 10Y", "bond"),
    "BOND_BR_INFL": ("🇧🇷 브라질 물가채", "bond"),
    "BOND_EM_LOCAL": ("🌏 신흥국 로컬국채", "bond"),
    "BOND_IT_10Y": ("🇮🇹 이탈리아 국채 10Y", "bond"),
    "BOND_ES_10Y": ("🇪🇸 스페인 국채 10Y", "bond"),
    "BOND_NL_10Y": ("🇳🇱 네덜란드 국채 10Y", "bond"),
    "BOND_SE_10Y": ("🇸🇪 스웨덴 국채 10Y", "bond"),
    "BOND_NO_10Y": ("🇳🇴 노르웨이 국채 10Y", "bond"),
    "BOND_NZ_10Y": ("🇳🇿 뉴질랜드 국채 10Y", "bond"),
    "BOND_PL_10Y": ("🇵🇱 폴란드 국채 10Y", "bond"),
    "BOND_MX_10Y": ("🇲🇽 멕시코 국채 10Y", "bond"),
    "BOND_ZA_10Y": ("🇿🇦 남아공 국채 10Y", "bond"),
    # Gold / Commodities
    "GOLD": ("🥇 금 (Gold)", "commodity"),
    "SILVER": ("🥈 은 (Silver)", "commodity"),
    "GOLD_MINERS": ("⛏️ 금광 주식 (GDX)", "commodity"),
    "COMMODITY_DBC": ("🛢️ 원자재 지수 (DBC)", "commodity"),
    "COPPER": ("🧱 구리 (Copper)", "commodity"),
    "AGRI_DBA": ("🌾 농산물 (DBA)", "commodity"),
    # Sectors / Credit / REIT
    "SECTOR_TECH": ("💻 기술 섹터 (XLK)", "sector_credit"),
    "SECTOR_SEMIS": ("🔬 반도체 (SMH)", "sector_credit"),
    "SECTOR_DEFENSE": ("🛩️ 방산 (ITA)", "sector_credit"),
    "SECTOR_HEALTH": ("🏥 헬스케어 (XLV)", "sector_credit"),
    "SECTOR_STAPLES": ("🛒 필수소비재 (XLP)", "sector_credit"),
    "SECTOR_UTILITIES": ("⚡ 유틸리티 (XLU)", "sector_credit"),
    "SECTOR_ENERGY": ("⛽ 에너지 (XLE)", "sector_credit"),
    "SECTOR_FINANCIALS": ("🏦 금융 (XLF)", "sector_credit"),
    "REIT_US": ("🏢 미국 리츠 (VNQ)", "sector_credit"),
    "CREDIT_IG": ("📜 투자등급 회사채 (LQD)", "sector_credit"),
    "CREDIT_HY": ("🔥 하이일드 채권 (HYG)", "sector_credit"),
    "CREDIT_EM": ("🌐 신흥국 달러채 (EMB)", "sector_credit"),
    # FX / Carry
    "DXY_USD": ("💵 달러 인덱스 (DXY)", "fx"),
    "FX_JPY": ("🇯🇵 엔화 (JPY)", "fx"),
    "FX_EUR": ("🇪🇺 유로화 (EUR)", "fx"),
    "FX_AUD": ("🇦🇺 호주달러 (AUD)", "fx"),
    "FX_CARRY_EUR": ("💱 EUR 캐리", "fx"),
    "FX_CARRY_JPY": ("💱 JPY 캐리", "fx"),
    "FX_CARRY_GBP": ("💱 GBP 캐리", "fx"),
    "FX_CARRY_CHF": ("💱 CHF 캐리", "fx"),
    "FX_CARRY_CAD": ("💱 CAD 캐리", "fx"),
    "FX_CARRY_AUD": ("💱 AUD 캐리", "fx"),
    "FX_CARRY_NZD": ("💱 NZD 캐리", "fx"),
    "FX_CARRY_SEK": ("💱 SEK 캐리", "fx"),
    "FX_CARRY_NOK": ("💱 NOK 캐리", "fx"),
    "FX_CARRY_KRW": ("💱 KRW 캐리", "fx"),
    "FX_CARRY_MXN": ("💱 MXN 캐리", "fx"),
    "FX_CARRY_BRL": ("💱 BRL 캐리", "fx"),
    "FX_CARRY_ZAR": ("💱 ZAR 캐리", "fx"),
}

# Mapping: Market Key -> list of (asset_key, role_label)
_MARKET_COMPANIONS: Dict[str, List[Tuple[str, str]]] = {
    "KOSPI": [("KOSPI", "자국 주식"), ("BOND_KR_10Y", "자국 국채"), ("FX_CARRY_KRW", "통화·캐리"), ("DXY_USD", "글로벌 달러"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "KOSDAQ": [("KOSDAQ", "자국 주식"), ("KOSPI", "대형주 비교"), ("BOND_KR_10Y", "자국 국채"), ("FX_CARRY_KRW", "통화·캐리"), ("GOLD", "인플레 방어"), ("SHY", "단기 안전자산"), ("TBILL_US", "현금 대피처")],
    "SP500": [("SP500", "자국 주식"), ("SECTOR_HEALTH", "방어 섹터"), ("SECTOR_DEFENSE", "핵심 알파"), ("SECTOR_TECH", "성장 섹터"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TIP", "물가연동채"), ("TBILL_US", "현금 대피처")],
    "NASDAQ": [("NASDAQ", "자국 주식"), ("SECTOR_SEMIS", "핵심 섹터"), ("SECTOR_HEALTH", "방어 섹터"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TLT", "금리 헤지"), ("SHY", "단기 안전자산"), ("TBILL_US", "현금 대피처")],
    "RUSSELL2000": [("RUSSELL2000", "자국 주식"), ("SP500", "대형주 비교"), ("CREDIT_HY", "크레딧 프록시"), ("REIT_US", "리츠 분산"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "JAPAN_TSE": [("JAPAN_TSE", "자국 주식"), ("BOND_JP_10Y", "자국 국채"), ("FX_JPY", "통화 헤지"), ("FX_CARRY_JPY", "통화·캐리"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "TAIWAN_TWSE": [("TAIWAN_TWSE", "자국 주식"), ("SECTOR_SEMIS", "핵심 섹터"), ("SECTOR_TECH", "연관 섹터"), ("DXY_USD", "글로벌 달러"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "HKEX": [("HKEX", "자국 주식"), ("BOND_CN_BOND", "연관 국채"), ("CREDIT_EM", "EM 크레딧"), ("DXY_USD", "글로벌 달러"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "SINGAPORE_SGX": [("SINGAPORE_SGX", "자국 주식"), ("BOND_SG_10Y", "자국 국채"), ("REIT_US", "리츠 분산"), ("DXY_USD", "글로벌 달러"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "CHINA_SSE": [("CHINA_SSE", "자국 주식"), ("BOND_CN_BOND", "자국 국채"), ("COPPER", "경기·원자재"), ("DXY_USD", "글로벌 달러"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "CHINA_SZSE": [("CHINA_SZSE", "자국 주식"), ("BOND_CN_BOND", "자국 국채"), ("COPPER", "경기·원자재"), ("SECTOR_TECH", "성장 섹터"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "INDIA_NSE": [("INDIA_NSE", "자국 주식"), ("INDIA_BSE", "대체 지수"), ("BOND_IN_10Y", "자국 국채"), ("GOLD", "실물 방어"), ("COMMODITY_DBC", "원자재 연동"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "VIETNAM_HOSE": [("VIETNAM_HOSE", "자국 주식"), ("BOND_EM_LOCAL", "EM 로컬국채"), ("CREDIT_EM", "EM 크레딧"), ("DXY_USD", "글로벌 달러"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "UK_LSE": [("EQ_GB_FTSE", "자국 주식"), ("BOND_GB_10Y", "자국 국채"), ("FX_CARRY_GBP", "통화·캐리"), ("COMMODITY_DBC", "에너지·원자재"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "GERMANY_DAX": [("EQ_DE_DAX", "자국 주식"), ("BOND_DE_10Y", "자국 국채"), ("FX_EUR", "통화 헤지"), ("EUROPE_STOXX", "유럽 벤치마크"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "FRANCE_CAC": [("EQ_FR_CAC", "자국 주식"), ("BOND_FR_10Y", "자국 국채"), ("FX_EUR", "통화 헤지"), ("EUROPE_STOXX", "유럽 벤치마크"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "SWISS_SIX": [("EQ_CH_SMI", "자국 주식"), ("BOND_CH_10Y", "자국 국채"), ("FX_CARRY_CHF", "통화·캐리"), ("SECTOR_HEALTH", "연관 방어섹터"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")],
    "CANADA_TSX": [("CANADA_TSX", "자국 주식"), ("BOND_CA_10Y", "자국 국채"), ("FX_CARRY_CAD", "통화·캐리"), ("COMMODITY_DBC", "원자재 연동"), ("COPPER", "산업금속"), ("GOLD", "인플레 방어"), ("TBILL_US", "현금 대피처")],
    "AUSTRALIA_ASX": [("AUSTRALIA_ASX", "자국 주식"), ("BOND_AU_10Y", "자국 국채"), ("FX_AUD", "통화 헤지"), ("COPPER", "산업금속"), ("COMMODITY_DBC", "원자재 연동"), ("GOLD", "인플레 방어"), ("TBILL_US", "현금 대피처")],
    "BRAZIL_B3": [("BRAZIL_B3", "자국 주식"), ("BOND_BR_INFL", "자국 물가채"), ("FX_CARRY_BRL", "통화·캐리"), ("AGRI_DBA", "농산물 연동"), ("COMMODITY_DBC", "원자재 연동"), ("GOLD", "인플레 방어"), ("TBILL_US", "현금 대피처")],
}

_CAT_TABS: Tuple[Tuple[str, str], ...] = (
    ("all", "전체 TOP"),
    ("equity", "주식"),
    ("bond", "국채·현금"),
    ("commodity", "금·원자재"),
    ("sector_credit", "섹터·크레딧"),
    ("fx", "FX·캐리"),
)


@lru_cache(maxsize=1)
def load_multi_asset_history() -> Dict[str, Any]:
    """Load verified unscaled USD 1.0x 30-year per-asset metrics."""
    merged: Dict[str, Dict[str, Any]] = {}
    period = "1996-01-01 ~ 2026-08-31"
    source_note = "30year_global_20c_usd1x"

    if _LEGACY_46_SUMMARY_PATH.exists():
        try:
            legacy = json.loads(_LEGACY_46_SUMMARY_PATH.read_text(encoding="utf-8"))
            mb = legacy.get("market_breakdown") or {}
            for k, v in mb.items():
                if isinstance(v, dict):
                    merged[str(k)] = dict(v)
        except Exception:
            pass

    if _GLOBAL_20C_SUMMARY_PATH.exists():
        try:
            g20 = json.loads(_GLOBAL_20C_SUMMARY_PATH.read_text(encoding="utf-8"))
            meta = g20.get("metadata") or {}
            period = str(meta.get("simulation_period") or period)
            mb = g20.get("market_breakdown") or {}
            for k, v in mb.items():
                if isinstance(v, dict):
                    merged[str(k)] = dict(v)
        except Exception:
            pass

    return {
        "period": period,
        "source": source_note,
        "assets": merged,
    }


def _classify_utility(stats: Dict[str, Any]) -> Tuple[str, str]:
    cagr = float(stats.get("cagr_pct", 0.0) or 0.0)
    vol = float(stats.get("annualized_volatility_pct", 0.0) or 0.0)
    sharpe = float(stats.get("sharpe", 0.0) or 0.0)
    mdd = float(stats.get("mdd_pct", 0.0) or 0.0)

    if vol <= 12.0 and mdd >= -25.0 and sharpe >= 0.25:
        return "🛡️ 저변동 방어", "au-tag-defensive"
    if sharpe >= 0.40:
        return "⚡ 고효율 알파", "au-tag-alpha"
    if mdd <= -60.0:
        return "⚠️ 고변동·주의", "au-tag-warn"
    if cagr > 0.0 and sharpe >= 0.0 and mdd > -55.0:
        return "⚖️ 분산·균형", "au-tag-balanced"
    return "📉 장기 부진", "au-tag-muted"


def _fmt_years(obs_days: Any) -> str:
    try:
        d = int(obs_days or 0)
        return f"{d / 252.0:.1f}Y" if d > 0 else "N/A"
    except Exception:
        return "N/A"


def _render_asset_row(
    asset_key: str,
    stats: Dict[str, Any],
    *,
    role_label: str = "",
    cat: str = "equity",
    is_primary: bool = False,
) -> str:
    lbl, inferred_cat = _ASSET_LABELS.get(asset_key, (asset_key, cat))
    tag_text, tag_cls = _classify_utility(stats)
    cagr = float(stats.get("cagr_pct", 0.0) or 0.0)
    vol = float(stats.get("annualized_volatility_pct", 0.0) or 0.0)
    sharpe = float(stats.get("sharpe", 0.0) or 0.0)
    mdd = float(stats.get("mdd_pct", 0.0) or 0.0)
    years = _fmt_years(stats.get("obs_days"))

    # Bar width scaled to Sharpe in [-0.3, +0.65]
    bar_pct = max(0.0, min(100.0, (sharpe / 0.60) * 100.0)) if sharpe > 0 else 0.0
    bar_cls = "au-bar-pos" if sharpe >= 0.25 else ("au-bar-mid" if sharpe >= 0 else "au-bar-neg")
    cagr_cls = "pos" if cagr >= 0 else "neg"
    row_cls = "au-row au-row-primary" if is_primary else "au-row"
    role_html = f'<span class="au-role">{html.escape(role_label)}</span>' if role_label else ""

    return (
        f'<div class="{row_cls}" data-au-cat="{html.escape(inferred_cat)}">'
        f'<div class="au-cell-name"><span>{html.escape(lbl)}</span>{role_html}</div>'
        f'<div class="au-cell-num {cagr_cls}">{cagr:+.2f}%</div>'
        f'<div class="au-cell-num">{vol:.2f}%</div>'
        f'<div class="au-cell-sharpe">'
        f'<span class="au-sharpe-val">{sharpe:+.2f}</span>'
        f'<span class="au-bar-track"><span class="au-bar-fill {bar_cls}" style="width:{bar_pct:.1f}%"></span></span>'
        f'</div>'
        f'<div class="au-cell-num neg">{mdd:.2f}%</div>'
        f'<div class="au-cell-num au-muted">{years}</div>'
        f'<div class="au-cell-tag"><span class="au-tag {tag_cls}">{tag_text}</span></div>'
        f'</div>'
    )


def build_market_asset_utility_html(market_key: str) -> str:
    """Render per-market Multi-Asset History & Useful Companion Assets card (zero `<th>` tags)."""
    data = load_multi_asset_history()
    assets = data.get("assets") or {}
    period = str(data.get("period") or "1996-01-01 ~ 2026-08-31")
    mkt = str(market_key or "").upper()
    companions = _MARKET_COMPANIONS.get(mkt)
    if not companions:
        companions = [(mkt, "자국 주식"), ("GOLD", "인플레 방어"), ("IEF", "미국 중기채"), ("TBILL_US", "현금 대피처")]

    rows = []
    for idx, (a_key, role) in enumerate(companions):
        st = assets.get(a_key)
        if not st:
            continue
        rows.append(_render_asset_row(a_key, st, role_label=role, is_primary=(idx == 0)))

    if not rows:
        return ""

    # Pick highest-Sharpe non-primary companion as one-line insight
    best_comp: Optional[Tuple[str, str, Dict[str, Any]]] = None
    for a_key, role in companions[1:]:
        st = assets.get(a_key)
        if st and (best_comp is None or float(st.get("sharpe", -99)) > float(best_comp[2].get("sharpe", -99))):
            best_comp = (a_key, role, st)

    insight_html = ""
    if best_comp:
        b_lbl = _ASSET_LABELS.get(best_comp[0], (best_comp[0], ""))[0]
        b_sh = float(best_comp[2].get("sharpe", 0.0))
        b_mdd = float(best_comp[2].get("mdd_pct", 0.0))
        insight_html = (
            f'<div class="au-insight">'
            f'💡 실측 보완 1순위: <strong>{html.escape(b_lbl)}</strong> ({html.escape(best_comp[1])}) · '
            f'Sharpe <strong>{b_sh:+.2f}</strong> / MDD <strong>{b_mdd:.2f}%</strong> '
            f'<span class="au-muted">(USD 1.0× 무레버리지 단일 자산 기준)</span>'
            f'</div>'
        )

    return f"""
<section class="au-section" id="market-asset-utility" aria-label="유용한 연관 자산 히스토리">
  <div class="au-header">
    <div>
      <h2 class="au-title">🧭 Multi-Asset History: 이 시장과 함께 보면 유용한 자산</h2>
      <p class="au-subtitle">실측 기간 {html.escape(period)} · USD 1.0× 무레버리지(Raw Unscaled) 기준 · 자국 국채/통화/원자재/글로벌 방어 자산 비교</p>
    </div>
    <a href="allocation_quilt.html" class="au-quilt-link">🧩 연도별 자산 퀼트 전체 보기 →</a>
  </div>
  {insight_html}
  <div class="au-grid-wrap">
    <div class="au-grid-table">
      <div class="au-row au-row-head">
        <div>자산 / 역할</div>
        <div class="au-num-head">CAGR</div>
        <div class="au-num-head">변동성</div>
        <div class="au-num-head">Sharpe</div>
        <div class="au-num-head">MDD</div>
        <div class="au-num-head">기간</div>
        <div class="au-num-head">활용 판정</div>
      </div>
      {"".join(rows)}
    </div>
  </div>
  <p class="au-footnote">출처: <code>benchmarks/30year_global_20c_usd1x</code> (보조: <code>30year_multi_asset_usd1x</code>) · FX 캐리 및 신흥국 자산은 롤오버·유동성·스프레드 리스크를 수반하므로 단독 추천이 아닙니다. 과거 수익률은 미래를 보장하지 않습니다.</p>
</section>"""


def build_global_asset_utility_html(*, top_n_per_cat: int = 8) -> str:
    """Render compact category-filterable Global Multi-Asset Utility ranking card for index.html."""
    data = load_multi_asset_history()
    assets = data.get("assets") or {}
    period = str(data.get("period") or "1996-01-01 ~ 2026-08-31")
    if not assets:
        return ""

    # Collect overall top 10 + top N per category (deduped for initial 'all' view)
    ranked_all = sorted(
        [(k, v) for k, v in assets.items() if int(v.get("obs_days", 0) or 0) >= 1000],
        key=lambda kv: -float(kv[1].get("sharpe", -99.0)),
    )
    selected: List[Tuple[str, Dict[str, Any], str]] = []
    seen_all: set[str] = set()
    # Keep top 12 for "all"
    for k, v in ranked_all[:12]:
        _, cat = _ASSET_LABELS.get(k, (k, "equity"))
        selected.append((k, v, cat))
        seen_all.add(k)
    # Also ensure every category has up to top_n_per_cat entries (marked hidden until tab selected)
    cat_extra_rows: List[str] = []
    all_rows: List[str] = [
        _render_asset_row(k, v, role_label="TOP", cat=cat).replace('class="au-row"', 'class="au-row au-is-all"', 1)
        for k, v, cat in selected
    ]
    by_cat: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    for k, v in ranked_all:
        _, cat = _ASSET_LABELS.get(k, (k, "equity"))
        by_cat.setdefault(cat, []).append((k, v))
    for cat_id, _ in _CAT_TABS[1:]:
        for k, v in by_cat.get(cat_id, [])[:top_n_per_cat]:
            row_html = _render_asset_row(k, v, role_label="", cat=cat_id)
            cat_extra_rows.append(row_html.replace('class="au-row"', f'class="au-row au-cat-item au-hidden" data-au-tab="{cat_id}"', 1))

    tabs_html = "".join(
        f'<button type="button" class="au-cat-tab{" active" if cid == "all" else ""}" '
        f'onclick="filterAssetUtility(\'{cid}\', this)">{lbl}</button>'
        for cid, lbl in _CAT_TABS
    )

    return f"""
<section class="au-section au-section-global" id="global-asset-utility" aria-label="장기적으로 유용한 멀티에셋 히스토리">
  <div class="au-header">
    <div>
      <h2 class="au-title">💎 Multi-Asset History: 장기적으로 유용한 자산 TOP ({len(ranked_all)}종 실측)</h2>
      <p class="au-subtitle">{html.escape(period)} · USD 1.0× 무레버리지(Raw Unscaled) Sharpe 기준 · 어떤 자산이 분산·방어·알파에 기여했는지 한눈에 확인</p>
    </div>
    <a href="allocation_quilt.html" class="au-quilt-link">🧩 연도별 자산 퀼트 →</a>
  </div>
  <div class="au-cat-tabs">{tabs_html}</div>
  <div class="au-grid-wrap">
    <div class="au-grid-table" id="global-au-table">
      <div class="au-row au-row-head">
        <div>자산</div>
        <div class="au-num-head">CAGR</div>
        <div class="au-num-head">변동성</div>
        <div class="au-num-head">Sharpe</div>
        <div class="au-num-head">MDD</div>
        <div class="au-num-head">기간</div>
        <div class="au-num-head">활용 판정</div>
      </div>
      {"".join(all_rows)}
      {"".join(cat_extra_rows)}
    </div>
  </div>
  <p class="au-footnote">출처: <code>benchmarks/30year_global_20c_usd1x</code> (보조: <code>30year_multi_asset_usd1x</code>) · FX 캐리 및 EM 채권/주식은 롤오버·스프레드·유동성 리스크 유의. 개별 시장 페이지에서 자국 국채/통화 비교를 확인할 수 있습니다.</p>
</section>
<script>
function filterAssetUtility(cat, btn) {{
  var section = document.getElementById('global-asset-utility');
  if (!section) return;
  section.querySelectorAll('.au-cat-tab').forEach(function(b) {{ b.classList.remove('active'); }});
  if (btn) btn.classList.add('active');
  section.querySelectorAll('#global-au-table .au-row:not(.au-row-head)').forEach(function(row) {{
    if (cat === 'all') {{
      row.classList.toggle('au-hidden', !row.classList.contains('au-is-all'));
    }} else {{
      row.classList.toggle('au-hidden', row.getAttribute('data-au-tab') !== cat);
    }}
  }});
}}
</script>"""
