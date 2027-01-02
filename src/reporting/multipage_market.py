"""
src/reporting/multipage_market.py — Per-Market 42-Column Ranking Page Builders.

Extracted from ``src/report_multipage.py``.
"""

from __future__ import annotations

import html
import json
import urllib.parse
from typing import Any

from src.reporting.multipage_chrome import _get_generated_markets, build_head, build_sticky_nav

def _render_market_page_body(mkt: str, mkt_data: Any, ctx: dict) -> str:
    """Renders the full 42-column ranking table and region-aware 20-market switcher."""
    from src.reporting.market_registry import (
        MARKET_REGIONS,
        format_market_label,
        format_market_yahoo_symbol,
        get_adjacent_markets,
        get_market_ux,
        get_region_for_market,
        get_region_label,
    )

    ux = get_market_ux(mkt)
    flag = str(ux["flag"])
    friendly_label = str(ux["label"])
    name_ko = str(ux["name_ko"])
    currency = str(ux["currency"])
    active_region = get_region_for_market(mkt)
    now_kst = ctx.get("now_kst", "")
    report_date = ctx.get("report_date", "N/A")
    rows_count = len(mkt_data.rows) if mkt_data and getattr(mkt_data, "rows", None) else 0

    all_mkts = _get_generated_markets(ctx)
    prev_m, next_m = get_adjacent_markets(mkt, all_mkts)

    region_tabs_html = [
        f'<button type="button" class="market-region-tab" data-rfilter="ALL" onclick="filterSwitcherRegion(\'ALL\', this)">전체 ({len(all_mkts)})</button>'
    ]
    for reg in MARKET_REGIONS:
        rid = str(reg["id"])
        r_cls = "market-region-tab active" if rid == active_region else "market-region-tab"
        r_cnt = sum(1 for m in all_mkts if get_region_for_market(m) == rid)
        region_tabs_html.append(
            f'<button type="button" class="{r_cls}" data-rfilter="{rid}" onclick="filterSwitcherRegion(\'{rid}\', this)">'
            f'{reg["icon"]} {reg["short"]} ({r_cnt})</button>'
        )

    opt_groups = []
    for reg in MARKET_REGIONS:
        r_mkts = [m for m in all_mkts if get_region_for_market(m) == reg["id"]]
        if not r_mkts:
            continue
        opts = "".join(
            f'<option value="market_{m.lower()}.html"{" selected" if m == mkt else ""}>{format_market_label(m)}</option>'
            for m in r_mkts
        )
        opt_groups.append(f'<optgroup label="{reg["icon"]} {reg["label"]}">{opts}</optgroup>')
    jump_select_html = (
        f'<select class="market-jump-select" id="market-jump-select" aria-label="시장 빠른 이동" '
        f'onchange="if(this.value) location.href=this.value;">{"".join(opt_groups)}</select>'
    )
    prev_next_html = ""
    if prev_m and next_m:
        prev_next_html = (
            f'<a href="market_{prev_m.lower()}.html" class="market-prev-next-btn" title="{format_market_label(prev_m)}">← {get_market_ux(prev_m)["short"]}</a>'
            f'<a href="market_{next_m.lower()}.html" class="market-prev-next-btn" title="{format_market_label(next_m)}">{get_market_ux(next_m)["short"]} →</a>'
        )

    quick_chips_html = "".join([
        f'<a href="market_{m.lower()}.html" data-region="{get_region_for_market(m)}" '
        f'class="market-quick-chip{" active" if mkt == m else ""}{" region-hidden" if get_region_for_market(m) != active_region else ""}">'
        f'<span class="session-dot" data-session-mkt="{m}"></span>'
        f'{format_market_label(m)}</a>'
        for m in all_mkts
    ])
    quick_switcher_html = f"""<div class="market-quick-switch-bar">
  <div class="market-switch-top">
    <div class="market-region-tabs">{"".join(region_tabs_html)}</div>
    <div class="market-switch-controls">{jump_select_html}{prev_next_html}</div>
  </div>
  <div class="market-chip-row" id="market-chip-row">{quick_chips_html}</div>
</div>
<script>
function filterSwitcherRegion(rid, btn) {{
  document.querySelectorAll('.market-region-tab').forEach(function(b) {{ b.classList.remove('active'); }});
  if (btn) btn.classList.add('active');
  document.querySelectorAll('#market-chip-row .market-quick-chip').forEach(function(chip) {{
    var show = (rid === 'ALL' || chip.getAttribute('data-region') === rid);
    chip.classList.toggle('region-hidden', !show);
  }});
}}
</script>"""

    rows_html = ""
    if mkt_data and getattr(mkt_data, "rows", None):
        for row_idx, erow in enumerate(mkt_data.rows):
            ret_disp = f"▲ {erow.expected_return}" if erow.expected_return.startswith('+') else (f"▼ {erow.expected_return}" if erow.expected_return.startswith('-') else erow.expected_return)
            rc = "pos" if erow.expected_return.startswith('+') else ("neg" if erow.expected_return.startswith('-') else "")

            # Stock link with exchange-aware Yahoo Finance suffix for global markets
            if mkt in ("KOSPI", "KOSDAQ"):
                symbol_link = f'<a href="https://m.stock.naver.com/domestic/stock/{erow.symbol}/total" target="_blank" rel="noopener noreferrer" class="stock-link" onclick="event.stopPropagation()">{erow.symbol}</a>'
            else:
                yf_sym = format_market_yahoo_symbol(erow.symbol, mkt)
                symbol_link = f'<a href="https://finance.yahoo.com/quote/{yf_sym}" target="_blank" rel="noopener noreferrer" class="stock-link" onclick="event.stopPropagation()">{erow.symbol}</a>'

            factors_dict = {
                "1. XGBoost 회귀": erow.reg,
                "2. Surge 분류기": erow.surge,
                "3. Lead-Lag": erow.lead_lag,
                "4. VCP 패턴 (Rule)": erow.vcp_rule,
                "5. VCP ML": erow.vcp_ml,
                "6. Strict LSTM": erow.lstm,
                "7. Stat-Arb": erow.stat_arb,
                "8. Sector Rotation": erow.sector_rotation,
                "9. RIM Valuation": erow.rim_valuation,
                "10. Event-Driven": erow.event_driven,
                "11. MQ Factor": erow.mq_factor,
                "12. Options IV Skew": erow.iv_skew,
                "13. Order Flow": erow.order_flow,
                "14. Short-Term Reversal": erow.short_term_reversal,
                "15. ARM Factor": erow.arm_factor,
                "16. CARD Factor": erow.card_factor,
                "17. LATR Factor": erow.latr_factor,
                "18. Inst & Foreign Sector": erow.inst_foreign_sector,
                "19. Supply Chain": erow.supply_chain,
                "20. NLP Sentiment": erow.sentiment,
                "21. Factor Neutralized": erow.factor_neutralized,
                "22. Vol Targeting": erow.vol_target,
                "23. Microstructure": erow.microstructure,
                "24. Accruals Quality": erow.accruals_quality,
                "25. Short Squeeze": erow.short_squeeze,
                "26. Value-Up Yield": erow.valueup_catalyst,
                "27. Trend Efficiency": erow.trend_efficiency,
                "28. Gamma Squeeze": erow.gamma_squeeze,
                "29. Insider Buying": erow.insider_buying,
                "30. Darkpool & HFT": erow.darkpool,
                "31. Tone Drift": erow.earnings_tone_drift,
                "32. Cross-Asset Spillover": erow.cross_asset_spillover,
                "33. Supply Chain GNN": erow.supply_chain_gnn,
                "34. Range Expansion": erow.range_expansion,
                "35. Dual Correction": erow.dual_correction,
                "36. Index Rebalance": erow.index_rebalance,
                "37. Overnight Gap": erow.overnight_gap,
            }
            factors_encoded = urllib.parse.quote(json.dumps(factors_dict, ensure_ascii=False))
            clean_name = html.escape(erow.name).replace("'", "\\'").replace('"', '&quot;')
            drawer_call = f"openStockDrawer('{erow.symbol}', '{clean_name}', '{mkt}', '{erow.score}', '{ret_disp}', '{factors_encoded}', {row_idx})"
            rank_badge_html = '<span class="rank-badge rank-1">1</span>' if erow.rank == 1 else ('<span class="rank-badge rank-2">2</span>' if erow.rank == 2 else ('<span class="rank-badge rank-3">3</span>' if erow.rank == 3 else f'#{erow.rank}'))

            rows_html += f"""
        <tr class="clickable-row" data-symbol="{erow.symbol}" data-name="{clean_name}" data-initial-rank="{erow.rank}" data-initial-order="{row_idx}" onclick="{drawer_call}" tabindex="0" onkeydown="if(event.key==='Enter'||event.key===' '){{event.preventDefault();this.click()}}" title="클릭하여 37대 전략 상세 보기">
          <td class="rank sticky-col sticky-rank"><button class="btn-watchlist" data-sym="{erow.symbol}" onclick="toggleWatchlist('{erow.symbol}', event)" title="관심종목 등록/해제">⭐</button>{rank_badge_html}</td>
          <td class="symbol sticky-col sticky-symbol">{symbol_link}</td>
          <td class="name sticky-col sticky-name">{html.escape(erow.name)}<span class="row-chevron" aria-hidden="true">›</span></td>
          <td class="score">{erow.score}</td>
          <td class="{rc}">{ret_disp}</td>
          <td class="col-strat col-cat-ai">{erow.reg}</td>
          <td class="col-strat col-cat-ai">{erow.surge}</td>
          <td class="col-strat col-cat-mom">{erow.lead_lag}</td>
          <td class="col-strat col-cat-mom">{erow.vcp_rule}</td>
          <td class="col-strat col-cat-ai">{erow.vcp_ml}</td>
          <td class="col-strat col-cat-ai">{erow.lstm}</td>
          <td class="col-strat col-cat-macro">{erow.stat_arb}</td>
          <td class="col-strat col-cat-mom">{erow.sector_rotation}</td>
          <td class="col-strat col-cat-val">{erow.rim_valuation}</td>
          <td class="col-strat col-cat-val">{erow.event_driven}</td>
          <td class="col-strat col-cat-mom">{erow.mq_factor}</td>
          <td class="col-strat col-cat-macro">{erow.iv_skew}</td>
          <td class="col-strat col-cat-flow">{erow.order_flow}</td>
          <td class="col-strat col-cat-mom">{erow.short_term_reversal}</td>
          <td class="col-strat col-cat-val">{erow.arm_factor}</td>
          <td class="col-strat col-cat-macro">{erow.card_factor}</td>
          <td class="col-strat col-cat-macro">{erow.latr_factor}</td>
          <td class="col-strat col-cat-flow">{erow.inst_foreign_sector}</td>
          <td class="col-strat col-cat-macro">{erow.supply_chain}</td>
          <td class="col-strat col-cat-macro">{erow.sentiment}</td>
          <td class="col-strat col-cat-macro">{erow.factor_neutralized}</td>
          <td class="col-strat col-cat-macro">{erow.vol_target}</td>
          <td class="col-strat col-cat-flow">{erow.microstructure}</td>
          <td class="col-strat col-cat-val">{erow.accruals_quality}</td>
          <td class="col-strat col-cat-flow">{erow.short_squeeze}</td>
          <td class="col-strat col-cat-val">{erow.valueup_catalyst}</td>
          <td class="col-strat col-cat-mom">{erow.trend_efficiency}</td>
          <td class="col-strat col-cat-flow">{erow.gamma_squeeze}</td>
          <td class="col-strat col-cat-flow">{erow.insider_buying}</td>
          <td class="col-strat col-cat-flow">{erow.darkpool}</td>
          <td class="col-strat col-cat-val">{erow.earnings_tone_drift}</td>
          <td class="col-strat col-cat-macro">{erow.cross_asset_spillover}</td>
          <td class="col-strat col-cat-macro">{erow.supply_chain_gnn}</td>
          <td class="col-strat col-cat-mom">{erow.range_expansion}</td>
          <td class="col-strat col-cat-mom">{erow.dual_correction}</td>
          <td class="col-strat col-cat-flow">{erow.index_rebalance}</td>
          <td class="col-strat col-cat-mom">{erow.overnight_gap}</td>
        </tr>"""
    else:
        rows_html = '<tr><td colspan="42" class="empty">데이터 없음</td></tr>'

    return f"""
<div class="header">
  <div style="font-size:0.85rem; color:var(--text-secondary); margin-bottom:8px;">
    <a href="index.html" style="color:var(--accent); text-decoration:none;">🏠 메인 대시보드</a> &gt; <span>{get_region_label(active_region)}</span> &gt; <span>{flag} {friendly_label}</span>
  </div>
  <div class="header-top-row">
    <div>
      <h1>{flag} {friendly_label} ({mkt}) <span class="badge badge-quant-edition">{get_region_label(active_region)}</span></h1>
      <p class="header-subtitle">{name_ko} 상장 종목 전체 {rows_count}개에 대한 37대 다변화 전략 팩터 및 순수 알파 스코어 전수 분석</p>
    </div>
    <div class="header-actions" style="display:flex; gap:10px; align-items:center;">
      <div class="theme-toggle-group">
        <button class="theme-btn active" id="theme-dark" onclick="switchTheme('dark')">🌌 Dark</button>
        <button class="theme-btn" id="theme-terminal" onclick="switchTheme('terminal')">📟 Terminal</button>
        <button class="theme-btn" id="theme-light" onclick="switchTheme('light')">☀️ Light</button>
      </div>
    </div>
  </div>
  <div class="header-meta">
    <span class="badge badge-quant-edition"><span class="session-dot" data-session-mkt="{mkt}"></span> {flag} {friendly_label} · {currency}</span>
    <span class="badge badge-date">총 분석 종목: {rows_count}개</span>
    <span class="badge badge-updated">📅 {report_date}</span>
    <span class="badge badge-updated">🔄 갱신: {now_kst}</span>
    <a href="#market-asset-utility" class="badge badge-updated" style="text-decoration:none; color:var(--accent);">🧭 연관 유용 자산 보기 ↓</a>
  </div>
</div>

{quick_switcher_html}

<div class="market-toolbar">
  <div class="preset-buttons">
    <button class="filter-btn active" id="preset-all" onclick="setColumnPreset('all')">전체 42컬럼</button>
    <button class="filter-btn" id="preset-ai" onclick="setColumnPreset('ai')">🤖 AI/ML 모델 (1,2,5,6)</button>
    <button class="filter-btn" id="preset-mom" onclick="setColumnPreset('mom')">📈 모멘텀/기술적 (3,4,8,11,14,27,34,35,37)</button>
    <button class="filter-btn" id="preset-val" onclick="setColumnPreset('val')">💎 가치/어닝 (9,10,15,24,26,31)</button>
    <button class="filter-btn" id="preset-flow" onclick="setColumnPreset('flow')">🌊 수급/미시구조 (13,18,23,25,28,29,30,36)</button>
    <button class="filter-btn" id="preset-macro" onclick="setColumnPreset('macro')">🌐 매크로/리스크 (7,12,16,17,19,20,21,22,32,33)</button>
  </div>
  <div class="market-toolbar-actions" style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
    <div class="market-search-wrap" style="position:relative; flex:1; max-width:320px; display:inline-flex; align-items:center;">
      <input type="text" class="market-search-input" id="market-search" placeholder="종목코드/종목명 검색..." oninput="filterMarketTable(this.value)">
      <button id="market-search-clear" onclick="clearMarketSearch()" aria-label="검색어 지우기" style="display:none; position:absolute; right:8px; top:50%; transform:translateY(-50%); background:none; border:none; color:var(--muted); font-size:16px; cursor:pointer; padding:6px; min-width:36px; min-height:36px; line-height:1;">✕</button>
    </div>
    <div class="market-density-controls" style="display:inline-flex; gap:4px; align-items:center;">
      <button class="filter-btn" id="mkt-density-comfortable" onclick="setTableDensity('comfortable')" title="표준 테이블 여백">📐 표준</button>
      <button class="filter-btn" id="mkt-density-compact" onclick="setTableDensity('compact')" title="컴팩트 테이블 여백">📐 컴팩트</button>
    </div>
    <div class="market-font-controls" style="display:inline-flex; gap:4px; align-items:center;">
      <button class="filter-btn mkt-font-btn" data-scale="small" onclick="setFontScale('small')" title="폰트 작게">A-</button>
      <button class="filter-btn mkt-font-btn active" data-scale="normal" onclick="setFontScale('normal')" title="폰트 보통">A</button>
      <button class="filter-btn mkt-font-btn" data-scale="large" onclick="setFontScale('large')" title="폰트 크게">A+</button>
    </div>
    <button class="btn-csv-export" onclick="exportMarketToCsv('{mkt}')">📥 CSV 내보내기</button>
  </div>
</div>

<div class="content market-content" style="padding: 0 32px 32px 32px;">
  <div class="table-scroll-hint" id="mkt-table-scroll-hint">👉 좌우로 스와이프하여 42개 전체 팩터 확인</div>
  <div class="table-wrap">
    <table id="market-full-table">
      <thead><tr>
        <th class="sticky-col sticky-rank" onclick="sortMarketTable(0)" title="종목 순위 (클릭 정렬)">순위 ↕</th>
        <th class="sticky-col sticky-symbol" onclick="sortMarketTable(1)" title="종목 티커 / 상장 코드 (클릭 정렬)">종목코드 ↕</th>
        <th class="sticky-col sticky-name" onclick="sortMarketTable(2)" title="기업 / 종목 명칭 (클릭 정렬)">종목명 ↕</th>
        <th onclick="sortMarketTable(3)" title="37대 다변화 전략 종합 앙상블 스코어 (클릭 정렬)">앙상블 ↕</th>
        <th onclick="sortMarketTable(4)" title="20D 순예상수익률 (클릭 정렬)">20D 예상수익률 ↕</th>
        <th class="col-strat col-cat-ai" onclick="sortMarketTable(5)" title="1. XGBoost 다중 기간 회귀">1. Reg ↕</th>
        <th class="col-strat col-cat-ai" onclick="sortMarketTable(6)" title="2. Surge 분류기">2. Surge ↕</th>
        <th class="col-strat col-cat-mom" onclick="sortMarketTable(7)" title="3. Lead-Lag 시차 상관">3. L-L ↕</th>
        <th class="col-strat col-cat-mom" onclick="sortMarketTable(8)" title="4. VCP 패턴 (Rule)">4. VCP-R ↕</th>
        <th class="col-strat col-cat-ai" onclick="sortMarketTable(9)" title="5. VCP 머신러닝">5. VCP-M ↕</th>
        <th class="col-strat col-cat-ai" onclick="sortMarketTable(10)" title="6. Strict Causal LSTM">6. LSTM ↕</th>
        <th class="col-strat col-cat-macro" onclick="sortMarketTable(11)" title="7. Stat-Arb 차익거래">7. S-Arb ↕</th>
        <th class="col-strat col-cat-mom" onclick="sortMarketTable(12)" title="8. Sector Rotation">8. Sec-R ↕</th>
        <th class="col-strat col-cat-val" onclick="sortMarketTable(13)" title="9. RIM Valuation">9. RIM ↕</th>
        <th class="col-strat col-cat-val" onclick="sortMarketTable(14)" title="10. Event-Driven 촉매">10. Event ↕</th>
        <th class="col-strat col-cat-mom" onclick="sortMarketTable(15)" title="11. MQ Factor">11. MQ ↕</th>
        <th class="col-strat col-cat-macro" onclick="sortMarketTable(16)" title="12. Options IV Skew">12. IV-Sk ↕</th>
        <th class="col-strat col-cat-flow" onclick="sortMarketTable(17)" title="13. Order Flow 수급">13. Flow ↕</th>
        <th class="col-strat col-cat-mom" onclick="sortMarketTable(18)" title="14. Short-Term Reversal">14. Rev ↕</th>
        <th class="col-strat col-cat-val" onclick="sortMarketTable(19)" title="15. ARM Factor">15. ARM ↕</th>
        <th class="col-strat col-cat-macro" onclick="sortMarketTable(20)" title="16. CARD Factor">16. CARD ↕</th>
        <th class="col-strat col-cat-macro" onclick="sortMarketTable(21)" title="17. LATR Factor">17. LATR ↕</th>
        <th class="col-strat col-cat-flow" onclick="sortMarketTable(22)" title="18. 외인/투신 수급">18. I&amp;F ↕</th>
        <th class="col-strat col-cat-macro" onclick="sortMarketTable(23)" title="19. Supply Chain 공급망">19. Supply ↕</th>
        <th class="col-strat col-cat-macro" onclick="sortMarketTable(24)" title="20. NLP Sentiment">20. NLP ↕</th>
        <th class="col-strat col-cat-macro" onclick="sortMarketTable(25)" title="21. Factor Neutralized">21. Neutral ↕</th>
        <th class="col-strat col-cat-macro" onclick="sortMarketTable(26)" title="22. Vol Targeting">22. Vol-T ↕</th>
        <th class="col-strat col-cat-flow" onclick="sortMarketTable(27)" title="23. Microstructure 호가">23. Micro ↕</th>
        <th class="col-strat col-cat-val" onclick="sortMarketTable(28)" title="24. Accruals Quality">24. Accrual ↕</th>
        <th class="col-strat col-cat-flow" onclick="sortMarketTable(29)" title="25. Short Squeeze">25. S-Sq ↕</th>
        <th class="col-strat col-cat-val" onclick="sortMarketTable(30)" title="26. Value-Up Yield">26. ValueUp ↕</th>
        <th class="col-strat col-cat-mom" onclick="sortMarketTable(31)" title="27. Trend Efficiency">27. TrendEff ↕</th>
        <th class="col-strat col-cat-flow" onclick="sortMarketTable(32)" title="28. Gamma Squeeze">28. GammaSq ↕</th>
        <th class="col-strat col-cat-flow" onclick="sortMarketTable(33)" title="29. Insider Buying">29. Insider ↕</th>
        <th class="col-strat col-cat-flow" onclick="sortMarketTable(34)" title="30. Darkpool &amp; HFT">30. Darkpool ↕</th>
        <th class="col-strat col-cat-val" onclick="sortMarketTable(35)" title="31. Tone Drift">31. ToneDrift ↕</th>
        <th class="col-strat col-cat-macro" onclick="sortMarketTable(36)" title="32. Cross-Asset Spillover">32. CAS ↕</th>
        <th class="col-strat col-cat-macro" onclick="sortMarketTable(37)" title="33. Supply Chain GNN">33. GNN ↕</th>
        <th class="col-strat col-cat-mom" onclick="sortMarketTable(38)" title="34. Range Expansion">34. REB ↕</th>
        <th class="col-strat col-cat-mom" onclick="sortMarketTable(39)" title="35. Dual Correction">35. Dual ↕</th>
        <th class="col-strat col-cat-flow" onclick="sortMarketTable(40)" title="36. Index Rebalance">36. Idx ↕</th>
        <th class="col-strat col-cat-mom" onclick="sortMarketTable(41)" title="37. Overnight Gap">37. Gap ↕</th>
      </tr></thead>
      <tbody>{rows_html}</tbody>
    </table>
  </div>
  <div class="mkt-pagination-bar" id="mkt-pagination-bar">
    <div class="mkt-page-controls">
      <button class="mkt-page-btn" id="mkt-page-prev" onclick="goMarketPage(-1)">◀ 이전</button>
      <span id="mkt-page-info" style="font-weight:700; color:var(--text-primary); padding:0 6px;">1 / 1</span>
      <button class="mkt-page-btn" id="mkt-page-next" onclick="goMarketPage(1)">다음 ▶</button>
    </div>
    <div class="mkt-page-controls">
      <span style="font-size:0.78rem; color:var(--text-secondary);">표시 행:</span>
      <button class="mkt-page-btn active" id="mkt-ps-50" onclick="setMarketPageSize(50)">50개</button>
      <button class="mkt-page-btn" id="mkt-ps-100" onclick="setMarketPageSize(100)">100개</button>
      <button class="mkt-page-btn" id="mkt-ps-0" onclick="setMarketPageSize(0)">전체</button>
    </div>
  </div>
</div>

<script>
let mktCurrentPage = 1;
let mktPageSize = 50;

function applyMarketPagination(targetPage) {{
  const tbody = document.querySelector('#market-full-table tbody');
  if (!tbody) return;
  const allRows = Array.from(tbody.querySelectorAll('tr.clickable-row'));
  const matchingRows = allRows.filter(r => r.style.display !== 'none');
  const totalMatching = matchingRows.length;

  if (targetPage !== undefined) mktCurrentPage = targetPage;

  if (mktPageSize <= 0 || totalMatching <= mktPageSize) {{
    allRows.forEach(r => r.classList.remove('mkt-page-hidden'));
    mktCurrentPage = 1;
  }} else {{
    const totalPages = Math.max(1, Math.ceil(totalMatching / mktPageSize));
    if (mktCurrentPage > totalPages) mktCurrentPage = totalPages;
    if (mktCurrentPage < 1) mktCurrentPage = 1;
    const startIdx = (mktCurrentPage - 1) * mktPageSize;
    const endIdx = startIdx + mktPageSize;
    matchingRows.forEach((r, idx) => {{
      if (idx >= startIdx && idx < endIdx) {{
        r.classList.remove('mkt-page-hidden');
      }} else {{
        r.classList.add('mkt-page-hidden');
      }}
    }});
  }}

  const totalPages = (mktPageSize <= 0 || totalMatching === 0) ? 1 : Math.max(1, Math.ceil(totalMatching / mktPageSize));
  const infoEl = document.getElementById('mkt-page-info');
  if (infoEl) {{
    infoEl.textContent = `${{mktCurrentPage}} / ${{totalPages}} (총 ${{totalMatching}}종목)`;
  }}
  const prevBtn = document.getElementById('mkt-page-prev');
  const nextBtn = document.getElementById('mkt-page-next');
  if (prevBtn) prevBtn.disabled = (mktCurrentPage <= 1 || mktPageSize <= 0);
  if (nextBtn) nextBtn.disabled = (mktCurrentPage >= totalPages || mktPageSize <= 0);
  const bar = document.getElementById('mkt-pagination-bar');
  if (bar) bar.style.display = (allRows.length <= 50) ? 'none' : 'flex';
}}

function goMarketPage(delta) {{
  applyMarketPagination(mktCurrentPage + delta);
  const tbl = document.getElementById('market-full-table');
  if (tbl && tbl.scrollIntoView) tbl.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
}}

function setMarketPageSize(size) {{
  mktPageSize = size;
  ['50', '100', '0'].forEach(k => {{
    const b = document.getElementById('mkt-ps-' + k);
    if (b) b.classList.toggle('active', parseInt(k, 10) === size);
  }});
  applyMarketPagination(1);
}}

// Apply initial pagination synchronously before full DOM finishes painting large universes
applyMarketPagination(1);

function setColumnPreset(preset) {{
  document.querySelectorAll('.preset-buttons .filter-btn').forEach(btn => btn.classList.remove('active'));
  const activeBtn = document.getElementById('preset-' + preset);
  if (activeBtn) activeBtn.classList.add('active');
  
  const ths = document.querySelectorAll('#market-full-table th');
  const trs = document.querySelectorAll('#market-full-table tbody tr');
  
  const presetMap = {{
    'all': [0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,41],
    'ai': [0,1,2,3,4, 5,6,9,10],
    'mom': [0,1,2,3,4, 7,8,12,15,18,31,38,39,41],
    'val': [0,1,2,3,4, 13,14,19,28,30,35],
    'flow': [0,1,2,3,4, 17,22,27,29,32,33,34,40],
    'macro': [0,1,2,3,4, 11,16,20,21,23,24,25,26,36,37]
  }};
  
  const visibleCols = new Set(presetMap[preset] || presetMap['all']);
  
  ths.forEach((th, idx) => {{
    th.style.display = visibleCols.has(idx) ? '' : 'none';
  }});
  
  trs.forEach(tr => {{
    Array.from(tr.children).forEach((td, idx) => {{
      td.style.display = visibleCols.has(idx) ? '' : 'none';
    }});
  }});
}}

let marketFilterDebounce = null;
function filterMarketTable(query) {{
  const clearBtn = document.getElementById('market-search-clear');
  if (clearBtn) clearBtn.style.display = (query && query.trim()) ? 'block' : 'none';
  
  if (marketFilterDebounce) clearTimeout(marketFilterDebounce);
  marketFilterDebounce = setTimeout(() => {{
    _applyMarketFilter(query);
  }}, 80);
}}

function clearMarketSearch() {{
  const input = document.getElementById('market-search');
  const clearBtn = document.getElementById('market-search-clear');
  if (input) {{
    input.value = '';
    _applyMarketFilter('');
    input.focus();
  }}
  if (clearBtn) clearBtn.style.display = 'none';
}}

function _applyMarketFilter(query) {{
  const q = (query || '').trim().toLowerCase();
  const tbody = document.querySelector('#market-full-table tbody');
  if (!tbody) return;
  const trs = tbody.querySelectorAll('tr:not(.search-empty-row)');
  let matches = 0;
  trs.forEach(tr => {{
    const sym = (tr.getAttribute('data-symbol') || '').toLowerCase();
    const name = (tr.getAttribute('data-name') || '').toLowerCase();
    if (!q || sym.includes(q) || name.includes(q)) {{
      tr.style.display = '';
      matches++;
    }} else {{
      tr.style.display = 'none';
    }}
  }});
  let emptyRow = tbody.querySelector('.search-empty-row');
  if (matches === 0 && trs.length > 0) {{
    if (!emptyRow) {{
      emptyRow = document.createElement('tr');
      emptyRow.className = 'search-empty-row';
      emptyRow.innerHTML = '<td colspan="100" class="empty" style="text-align:center; padding:36px 16px; color:var(--muted); font-size:0.9rem;">🔍 일치하는 종목이 없습니다. <button onclick="clearMarketSearch()" style="margin-left:8px; background:var(--surface2); border:1px solid var(--border); color:var(--accent); border-radius:4px; padding:4px 10px; cursor:pointer;">검색 초기화</button></td>';
      tbody.appendChild(emptyRow);
    }}
    emptyRow.style.display = '';
  }} else if (emptyRow) {{
    emptyRow.style.display = 'none';
  }}
  if (typeof applyMarketPagination === 'function') {{
    applyMarketPagination(1);
  }}
}}

let sortState = {{}};
function sortMarketTable(colIdx) {{
  const table = document.getElementById('market-full-table');
  const tbody = table.querySelector('tbody');
  const rows = Array.from(tbody.querySelectorAll('tr:not(.search-empty-row)'));
  const isAsc = sortState[colIdx] === 'asc';
  sortState[colIdx] = isAsc ? 'desc' : 'asc';

  // Visual active sort header indicator
  const ths = table.querySelectorAll('thead th');
  ths.forEach((th, idx) => {{
    th.classList.remove('sort-active');
    if (!th.getAttribute('data-orig-title')) {{
      th.setAttribute('data-orig-title', th.textContent.replace(/[▲▼↕]/g, '').trim());
    }}
    const baseTitle = th.getAttribute('data-orig-title');
    if (idx === colIdx) {{
      th.classList.add('sort-active');
      th.textContent = baseTitle + (sortState[colIdx] === 'asc' ? ' ▲' : ' ▼');
    }} else {{
      th.textContent = baseTitle + ' ↕';
    }}
  }});
  
  rows.sort((a, b) => {{
    const tdA = a.children[colIdx];
    const tdB = b.children[colIdx];
    if (!tdA || !tdB) return 0;
    const txtA = tdA.textContent.trim().replace('%', '').replace('▲', '').replace('▼', '').replace('#', '');
    const txtB = tdB.textContent.trim().replace('%', '').replace('▲', '').replace('▼', '').replace('#', '');
    const numA = parseFloat(txtA);
    const numB = parseFloat(txtB);
    if (!isNaN(numA) && !isNaN(numB)) {{
      return isAsc ? numA - numB : numB - numA;
    }}
    return isAsc ? txtA.localeCompare(txtB) : txtB.localeCompare(txtA);
  }});
  
  rows.forEach(r => tbody.appendChild(r));
  if (typeof applyMarketPagination === 'function') {{
    applyMarketPagination(1);
  }}
}}

function exportMarketToCsv(mktName) {{
  const table = document.getElementById('market-full-table');
  const rows = Array.from(table.querySelectorAll('tr:not(.search-empty-row)'));
  let csv = [];
  rows.forEach(row => {{
    const cols = Array.from(row.querySelectorAll('th, td'));
    const rowData = cols.map(c => '"' + (c.textContent || '').trim().replace(/"/g, '""') + '"');
    csv.push(rowData.join(','));
  }});
  const blob = new Blob([csv.join('\\n')], {{ type: 'text/csv;charset=utf-8;' }});
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.setAttribute('download', mktName.toLowerCase() + '_predictions.csv');
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
}}

function switchTheme(theme) {{
  document.documentElement.setAttribute('data-theme', theme);
  try {{
    localStorage.setItem('quant_theme', theme);
    localStorage.setItem('app_theme', theme);
    localStorage.setItem('theme', theme);
  }} catch(e) {{}}
  const metaTheme = document.getElementById('meta-theme-color');
  if (metaTheme) {{
    metaTheme.setAttribute('content', theme === 'light' ? '#ffffff' : (theme === 'terminal' ? '#0d1117' : '#131b26'));
  }}
  document.querySelectorAll('.theme-btn').forEach(btn => btn.classList.remove('active'));
  const btn = document.getElementById('theme-' + theme);
  if (btn) btn.classList.add('active');
}}

function setTableDensity(mode, silent = false) {{
  if (mode === 'compact') {{
    document.body.classList.add('table-compact');
    document.documentElement.classList.add('table-compact');
  }} else {{
    document.body.classList.remove('table-compact');
    document.documentElement.classList.remove('table-compact');
  }}
  try {{
    localStorage.setItem('table_density', mode);
  }} catch(e) {{}}
  document.getElementById('mkt-density-compact')?.classList.toggle('active', mode === 'compact');
  document.getElementById('mkt-density-comfortable')?.classList.toggle('active', mode !== 'compact');
  if (!silent) {{
    showToast(`테이블이 ${{mode === 'compact' ? '컴팩트' : '표준'}} 모드로 변경되었습니다.`, '📐');
  }}
}}

function setFontScale(scale, silent = false) {{
  document.documentElement.classList.remove('font-scale-small', 'font-scale-normal', 'font-scale-large');
  document.documentElement.classList.add(`font-scale-${{scale}}`);
  if (document.body) {{
    document.body.classList.remove('font-scale-small', 'font-scale-normal', 'font-scale-large');
    document.body.classList.add(`font-scale-${{scale}}`);
  }}
  try {{
    localStorage.setItem('quant_font_scale', scale);
  }} catch(e) {{}}
  document.querySelectorAll('.mkt-font-btn').forEach(btn => {{
    btn.classList.toggle('active', btn.getAttribute('data-scale') === scale);
  }});
  if (!silent) {{
    showToast(`폰트 크기가 '${{scale === 'small' ? '작게' : (scale === 'large' ? '크게' : '보통')}}' 로 변경되었습니다.`, '🔍');
  }}
}}

function copyStockSummary() {{
  const d = window.currentDrawerStockData;
  if (!d || !d.symbol) {{
    copyCurrentStockCode();
    return;
  }}
  let summary = `📊 [${{d.name || d.symbol}}] (${{d.symbol}} • ${{d.market}})\\n`;
  summary += `• 37대 앙상블 종합 스코어: ${{d.score}}\\n`;
  summary += `• 20D 예상 기대수익률: ${{d.expectedReturn}}\\n`;
  if (d.factors && Object.keys(d.factors).length > 0) {{
    const entries = Object.entries(d.factors).filter(([k, v]) => v !== null && v !== undefined && v !== 'None' && v !== '-' && !String(v).toLowerCase().includes('nan')).slice(0, 5);
    if (entries.length > 0) {{
      summary += `• 핵심 팩터 점수:\\n`;
      entries.forEach(([k, v]) => {{
        summary += `  - ${{k}}: ${{v}}\\n`;
      }});
    }}
  }}
  summary += `• 출처: Quant Dashboard (https://kthur.github.io/stock/)`;

  if (navigator.clipboard && navigator.clipboard.writeText) {{
    navigator.clipboard.writeText(summary).then(() => {{
      showToast(`[${{d.name || d.symbol}}] 퀀트 요약이 복사되었습니다.`, '📊');
    }}).catch(() => {{
      showToast(`[${{d.name || d.symbol}}] 요약 복사 완료`, '📊');
    }});
  }} else {{
    showToast(`[${{d.name || d.symbol}}] 요약 복사 완료`, '📊');
  }}
}}

function initTableScrollHint() {{
  const wrap = document.querySelector('.table-wrap');
  const hint = document.getElementById('mkt-table-scroll-hint');
  if (!wrap) return;
  wrap.addEventListener('scroll', function() {{
    if (wrap.scrollLeft > 25 && hint) {{
      hint.classList.add('hidden');
    }}
  }}, {{ passive: true }});
}}

function resetTableSort() {{
  const tbody = document.querySelector('#market-full-table tbody');
  if (!tbody) return;
  const rows = Array.from(tbody.querySelectorAll('tr:not(.search-empty-row)'));
  rows.sort((a, b) => {{
    const oA = parseInt(a.getAttribute('data-initial-order') || '0', 10);
    const oB = parseInt(b.getAttribute('data-initial-order') || '0', 10);
    return oA - oB;
  }});
  rows.forEach(r => tbody.appendChild(r));
  if (typeof applyMarketPagination === 'function') {{
    applyMarketPagination(1);
  }}
}}

function updateWatchlistUI() {{
  try {{
    const list = JSON.parse(localStorage.getItem('quant_watchlist') || '[]');
    document.querySelectorAll('.btn-watchlist').forEach(btn => {{
      const sym = btn.getAttribute('data-sym');
      btn.classList.toggle('active', list.includes(sym));
    }});
  }} catch(e) {{}}
}}

function toggleWatchlist(symbol, event) {{
  if (event) {{
    event.stopPropagation();
    const btn = event.currentTarget || (event.target && event.target.closest('.btn-watchlist'));
    if (btn) {{
      btn.classList.add('star-pop');
      setTimeout(() => btn.classList.remove('star-pop'), 350);
    }}
  }}
  let list = JSON.parse(localStorage.getItem('quant_watchlist') || '[]');
  const idx = list.indexOf(symbol);
  if (idx === -1) {{
    list.push(symbol);
    showToast(`[${{symbol}}] 관심종목에 등록되었습니다.`, '⭐');
  }} else {{
    list.splice(idx, 1);
    showToast(`[${{symbol}}] 관심종목에서 해제되었습니다.`, '⭐');
  }}
  localStorage.setItem('quant_watchlist', JSON.stringify(list));
  updateWatchlistUI();
}}

// ── Global Toast Notification ──
function showToast(msg, icon = 'ℹ️') {{
  const container = document.getElementById('toast-container');
  if (!container) return;
  const toast = document.createElement('div');
  toast.className = 'toast';
  toast.innerHTML = `<span>${{icon}}</span> <span>${{msg}}</span>`;
  container.appendChild(toast);
  setTimeout(() => toast.classList.add('show'), 10);
  setTimeout(() => {{
    toast.classList.remove('show');
    setTimeout(() => toast.remove(), 300);
  }}, 2800);
}}

// ── Copy Stock Code to Clipboard ──
function copyCurrentStockCode() {{
  const metaElem = document.getElementById('drawer-stock-meta');
  if (!metaElem) return;
  const code = metaElem.textContent.split('•')[0].trim();
  if (navigator.clipboard && navigator.clipboard.writeText) {{
    navigator.clipboard.writeText(code).then(() => {{
      showToast(`종목코드 [${{code}}] 가 클립보드에 복사되었습니다.`, '📋');
    }}).catch(() => {{
      showToast(`종목코드: ${{code}}`, '📋');
    }});
  }} else {{
    showToast(`종목코드: ${{code}}`, '📋');
  }}
}}

// ── Filter Drawer Factor Items ──
function filterDrawerFactors(cat, btn) {{
  document.querySelectorAll('.drawer-factor-tabs .drawer-factor-tab').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  
  let visibleCount = 0;
  document.querySelectorAll('#drawer-factors-grid .drawer-factor-item').forEach(item => {{
    const itemCat = item.getAttribute('data-factor-cat');
    const show = (cat === 'all' || itemCat === cat);
    item.style.display = show ? 'block' : 'none';
    if (show) visibleCount++;
  }});
  const countBadge = document.getElementById('drawer-factor-count-badge');
  if (countBadge) {{
    countBadge.textContent = cat === 'all' ? '37개 전수' : `${{visibleCount}}개 표시`;
  }}
}}

// ── Drawer Stock Navigation ──
let currentDrawerIndex = -1;
let drawerRadarChartInstance = null;

function renderDrawerRadarChart(factors) {{
  const canvas = document.getElementById('drawerRadarChart');
  if (!canvas || typeof Chart === 'undefined') return;

  const parseVal = (k) => {{
    const v = factors ? factors[k] : undefined;
    if (v === null || v === undefined) return 50;
    let s = String(v).trim();
    if (s.toLowerCase().includes('nan') || s === 'None' || s === '-' || s === '' || s === 'N/A') return 50;
    let num = parseFloat(s.replace(/[^0-9.-]/g, ''));
    if (isNaN(num)) return 50;
    if (num > 0 && num <= 1.0 && !s.includes('%')) {{
      num = num * 100;
    }}
    return Math.min(100, Math.max(0, num));
  }};

  // Full 37-Strategy Mapping across 5 Alpha Dimensions
  const aiKeys = ['1. XGBoost 회귀', '2. Surge 분류기', '5. VCP ML', '6. Strict LSTM'];
  const aiScore = aiKeys.reduce((acc, k) => acc + parseVal(k), 0) / aiKeys.length;

  const momKeys = [
    '3. Lead-Lag', '4. VCP 패턴 (Rule)', '8. Sector Rotation', '11. MQ Factor', 
    '14. Short-Term Reversal', '27. Trend Efficiency', '34. Range Expansion', 
    '35. Dual Correction', '37. Overnight Gap'
  ];
  const momScore = momKeys.reduce((acc, k) => acc + parseVal(k), 0) / momKeys.length;

  const valKeys = [
    '9. RIM Valuation', '10. Event-Driven', '15. ARM Factor', 
    '24. Accruals Quality', '26. Value-Up Yield', '31. Tone Drift'
  ];
  const valScore = valKeys.reduce((acc, k) => acc + parseVal(k), 0) / valKeys.length;

  const flowKeys = [
    '13. Order Flow', '18. Inst & Foreign Sector', '23. Microstructure', 
    '25. Short Squeeze', '28. Gamma Squeeze', '29. Insider Buying', 
    '30. Darkpool & HFT', '36. Index Rebalance'
  ];
  const flowScore = flowKeys.reduce((acc, k) => acc + parseVal(k), 0) / flowKeys.length;

  const macroKeys = [
    '7. Stat-Arb', '12. Options IV Skew', '16. CARD Factor', '17. LATR Factor', 
    '19. Supply Chain', '20. NLP Sentiment', '21. Factor Neutralized', 
    '22. Vol Targeting', '32. Cross-Asset Spillover', '33. Supply Chain GNN'
  ];
  const macroScore = macroKeys.reduce((acc, k) => acc + parseVal(k), 0) / macroKeys.length;

  if (drawerRadarChartInstance) {{
    drawerRadarChartInstance.destroy();
  }}

  const theme = document.documentElement.getAttribute('data-theme') || 'dark';
  const rGrid = theme === 'light' ? 'rgba(148, 163, 184, 0.28)' : (theme === 'terminal' ? '#1e3a5f' : 'rgba(255, 255, 255, 0.1)');
  const rAngle = theme === 'light' ? 'rgba(148, 163, 184, 0.35)' : (theme === 'terminal' ? 'rgba(0, 255, 102, 0.25)' : 'rgba(255, 255, 255, 0.15)');
  const rText = theme === 'light' ? '#1e293b' : (theme === 'terminal' ? '#00ff66' : '#e2e8f0');
  drawerRadarChartInstance = new Chart(canvas, {{
    type: 'radar',
    data: {{
      labels: ['AI/ML 예측 (4)', '모멘텀/추세 (9)', '밸류/퀄리티 (6)', '수급/스마트 (8)', '매크로/GNN (10)'],
      datasets: [{{
        label: '37대 알파 레이더',
        data: [aiScore.toFixed(1), momScore.toFixed(1), valScore.toFixed(1), flowScore.toFixed(1), macroScore.toFixed(1)],
        backgroundColor: 'rgba(56, 189, 248, 0.25)',
        borderColor: '#38bdf8',
        borderWidth: 2,
        pointBackgroundColor: '#38bdf8',
        pointBorderColor: '#fff',
        pointRadius: 3
      }}]
    }},
    options: {{
      responsive: true,
      maintainAspectRatio: false,
      scales: {{
        r: {{
          min: 0,
          max: 100,
          ticks: {{ display: false, stepSize: 25 }},
          grid: {{ color: rGrid }},
          angleLines: {{ color: rAngle }},
          pointLabels: {{
            color: rText,
            font: {{ size: 11, weight: '600' }}
          }}
        }}
      }},
      plugins: {{
        legend: {{ display: false }}
      }}
    }}
  }});
}}

function navigateDrawerStock(direction) {{
  const rows = Array.from(document.querySelectorAll('#market-full-table tbody tr.clickable-row')).filter(r => r.style.display !== 'none');
  if (!rows || rows.length === 0) return;
  if (currentDrawerIndex < 0 || currentDrawerIndex >= rows.length) {{
    currentDrawerIndex = 0;
  }}
  currentDrawerIndex = (currentDrawerIndex + direction + rows.length) % rows.length;
  const targetRow = rows[currentDrawerIndex];
  if (targetRow) {{
    targetRow.click();
  }}
}}

function openStockDrawer(symbol, name, market, score, expectedReturn, factorObjStr, stockIndex = -1) {{
  const drawer = document.getElementById('stock-drawer');
  const overlay = document.getElementById('stock-drawer-overlay');
  if (!drawer || !overlay) return;
  
  const rows = Array.from(document.querySelectorAll('#market-full-table tbody tr.clickable-row')).filter(r => r.style.display !== 'none');
  if (rows && rows.length > 0) {{
    const foundIdx = rows.findIndex(r => r.getAttribute('data-symbol') === symbol);
    if (foundIdx !== -1) {{
      currentDrawerIndex = foundIdx;
    }} else if (stockIndex >= 0) {{
      currentDrawerIndex = stockIndex;
    }}
  }} else if (stockIndex >= 0) {{
    currentDrawerIndex = stockIndex;
  }}

  const nameEl = document.getElementById('drawer-stock-name');
  if (nameEl) nameEl.textContent = name || symbol;
  const metaEl = document.getElementById('drawer-stock-meta');
  if (metaEl) metaEl.textContent = `${{symbol}} • ${{market}}`;
  const scoreEl = document.getElementById('drawer-score');
  if (scoreEl) scoreEl.textContent = (!score || score.toLowerCase().includes('nan') || score === 'None') ? 'N/A' : score;
  const retEl = document.getElementById('drawer-return');
  if (retEl) retEl.textContent = (!expectedReturn || expectedReturn.toLowerCase().includes('nan') || expectedReturn === 'None') ? 'N/A' : expectedReturn;

  const naverLink = document.getElementById('drawer-naver-link');
  const yahooLink = document.getElementById('drawer-yahoo-link');
  const tvLink = document.getElementById('drawer-tv-link');
  const cleanCode = symbol.split('.')[0];
  if (naverLink) {{
    if (market === 'KOSPI' || market === 'KOSDAQ') {{
      naverLink.href = `https://m.stock.naver.com/domestic/stock/${{cleanCode}}/total`;
      naverLink.style.display = 'inline-block';
    }} else {{
      naverLink.style.display = 'none';
    }}
  }}
  if (yahooLink) {{
    yahooLink.href = `https://finance.yahoo.com/quote/${{symbol}}`;
  }}
  if (tvLink) {{
    tvLink.href = `https://www.tradingview.com/symbols/${{cleanCode}}/`;
  }}

  let factors = {{}};
  try {{
    factors = JSON.parse(decodeURIComponent(factorObjStr || '{{}}'));
  }} catch(e) {{
    factors = {{}};
  }}

  const factorGrid = document.getElementById('drawer-factors-grid');
  if (factorGrid) {{
    let html = '';
    for (const [key, rawVal] of Object.entries(factors)) {{
      let valStr = (rawVal === null || rawVal === undefined) ? 'N/A' : String(rawVal).trim();
      let isNaNVal = valStr.toLowerCase().includes('nan') || valStr === 'None' || valStr === '-' || valStr === '' || valStr === 'N/A';
      let numVal = parseFloat(valStr) || 0;
      let barW = isNaNVal ? 0 : Math.min(100, Math.max(0, numVal));
      let badgeHtml = isNaNVal
        ? '<span class="badge-na">N/A</span>'
        : `<span style="color:${{numVal >= 70 ? '#2ea043' : (numVal >= 40 ? '#58a6ff' : '#8b949e')}}; font-weight:700;">${{valStr}}</span>`;

      let cat = 'macro';
      if (key.startsWith('1.') || key.startsWith('2.') || key.startsWith('5.') || key.startsWith('6.')) cat = 'ai';
      else if (key.startsWith('3.') || key.startsWith('4.') || key.startsWith('8.') || key.startsWith('11.') || key.startsWith('14.') || key.startsWith('27.') || key.startsWith('34.') || key.startsWith('35.') || key.startsWith('37.')) cat = 'mom';
      else if (key.startsWith('9.') || key.startsWith('10.') || key.startsWith('15.') || key.startsWith('24.') || key.startsWith('26.') || key.startsWith('31.')) cat = 'val';
      else if (key.startsWith('13.') || key.startsWith('18.') || key.startsWith('23.') || key.startsWith('25.') || key.startsWith('28.') || key.startsWith('29.') || key.startsWith('30.') || key.startsWith('36.')) cat = 'flow';

      html += `
        <div class="drawer-factor-item" data-factor-cat="${{cat}}" style="background:var(--surface2); padding:8px 12px; border-radius:6px; border:1px solid var(--border);">
          <div style="display:flex; justify-content:space-between; font-size:12px; margin-bottom:4px;">
            <span style="color:var(--text); font-weight:600;">${{key}}</span>
            ${{badgeHtml}}
          </div>
          <div style="height:4px; background:var(--border); border-radius:2px; overflow:hidden;">
            <div style="height:100%; width:${{barW}}%; background:${{numVal >= 70 ? '#2ea043' : (numVal >= 40 ? '#58a6ff' : '#8b949e')}}; border-radius:2px;"></div>
          </div>
        </div>`;
    }}
    factorGrid.innerHTML = html;
  }}

  // Reset factor category tabs to 'all'
  document.querySelectorAll('.drawer-factor-tabs .drawer-factor-tab').forEach(b => {{
    b.classList.toggle('active', b.getAttribute('data-cat') === 'all');
  }});
  const countBadge = document.getElementById('drawer-factor-count-badge');
  if (countBadge) countBadge.textContent = '37개 전수';

  window.currentDrawerStockData = {{
    symbol: symbol,
    name: name || symbol,
    market: market,
    score: score,
    expectedReturn: expectedReturn,
    factors: factors
  }};

  // Radar chart rendering
  renderDrawerRadarChart(factors);

  if (window._drawerAnimTimer) {{ clearTimeout(window._drawerAnimTimer); window._drawerAnimTimer = null; }}
  if (window._drawerCloseTimer) {{ clearTimeout(window._drawerCloseTimer); window._drawerCloseTimer = null; }}
  const isMobile = window.innerWidth <= 768;
  document.body.style.overflow = 'hidden';
  overlay.style.display = 'block';
  overlay.classList.add('open');
  drawer.style.visibility = 'visible';
  drawer.classList.add('open');
  window._drawerAnimTimer = setTimeout(() => {{
    if (isMobile) {{
      drawer.classList.add('drawer-open-mobile');
      drawer.style.bottom = '0px';
      drawer.style.right = '0px';
    }} else {{
      drawer.style.right = '0px';
      drawer.style.bottom = '0px';
    }}
    overlay.style.opacity = '1';
  }}, 10);
}}

function closeStockDrawer() {{
  if (window._drawerAnimTimer) {{ clearTimeout(window._drawerAnimTimer); window._drawerAnimTimer = null; }}
  if (window._drawerCloseTimer) {{ clearTimeout(window._drawerCloseTimer); window._drawerCloseTimer = null; }}
  const drawer = document.getElementById('stock-drawer');
  const overlay = document.getElementById('stock-drawer-overlay');
  if (drawer) {{
    drawer.style.transform = '';
    drawer.style.right = '-520px';
    drawer.style.bottom = '-100%';
    drawer.classList.remove('drawer-open-mobile');
    drawer.classList.remove('open');
    window._drawerCloseTimer = setTimeout(() => {{
      if (drawer.style.right === '-520px' && !drawer.classList.contains('drawer-open-mobile')) {{
        drawer.style.visibility = 'hidden';
      }}
    }}, 320);
  }}
  if (overlay) {{
    overlay.style.opacity = '0';
    overlay.classList.remove('open');
    setTimeout(() => {{ overlay.style.display = 'none'; }}, 300);
  }}
  document.body.style.overflow = '';
}}

// Keyboard navigation (Shortcuts, Escape to close, Left/Right arrow to navigate stocks)
window.addEventListener('keydown', (e) => {{
  if ((e.key === '?' || (e.key === '/' && e.shiftKey)) && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') {{
    e.preventDefault();
    toggleShortcutsModal();
    return;
  }}
  if ((e.key === 't' || e.key === 'T') && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') {{
    e.preventDefault();
    const currentTheme = document.documentElement.getAttribute('data-theme') || 'dark';
    const nextTheme = currentTheme === 'dark' ? 'terminal' : (currentTheme === 'terminal' ? 'light' : 'dark');
    switchTheme(nextTheme);
    return;
  }}
  if ((e.key === 'd' || e.key === 'D') && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') {{
    e.preventDefault();
    const isCompact = document.body.classList.contains('table-compact') || document.documentElement.classList.contains('table-compact');
    setTableDensity(isCompact ? 'comfortable' : 'compact');
    return;
  }}
  if (e.key === 'Escape') {{
    const shortcutsModal = document.getElementById('shortcuts-modal-overlay');
    if (shortcutsModal && shortcutsModal.style.display === 'flex') {{
      toggleShortcutsModal();
      return;
    }}
  }}
  const drawer = document.getElementById('stock-drawer');
  if (drawer && (drawer.style.right === '0px' || drawer.classList.contains('open') || drawer.classList.contains('drawer-open-mobile'))) {{
    if (e.key === 'ArrowLeft') navigateDrawerStock(-1);
    else if (e.key === 'ArrowRight') navigateDrawerStock(1);
    else if (e.key === 'Escape') closeStockDrawer();
  }}
}});

function initDrawerTouchSwipe() {{
  const drawer = document.getElementById('stock-drawer');
  if (!drawer) return;
  let startX = 0;
  let startY = 0;
  let currentX = 0;
  let currentY = 0;
  let isDragging = false;
  
  drawer.addEventListener('touchstart', function(e) {{
    if (e.touches.length !== 1) return;
    startX = e.touches[0].clientX;
    startY = e.touches[0].clientY;
    currentX = startX;
    currentY = startY;
    isDragging = (drawer.scrollTop <= 5);
  }}, {{ passive: true }});
  
  drawer.addEventListener('touchmove', function(e) {{
    if (!isDragging) return;
    currentX = e.touches[0].clientX;
    currentY = e.touches[0].clientY;
    const isMobile = window.innerWidth <= 768;
    if (isMobile) {{
      const diffY = currentY - startY;
      const diffX = Math.abs(currentX - startX);
      if (diffY > 0 && diffY > diffX && drawer.scrollTop <= 0) {{
        drawer.style.transform = `translateY(${{Math.min(diffY, 260)}}px)`;
        drawer.style.transition = 'none';
      }}
    }}
  }}, {{ passive: true }});
  
  drawer.addEventListener('touchend', function() {{
    const isMobile = window.innerWidth <= 768;
    drawer.style.transition = 'transform 0.25s cubic-bezier(0.16, 1, 0.3, 1), bottom 0.35s cubic-bezier(0.16, 1, 0.3, 1)';
    
    if (isMobile) {{
      const diffY = currentY - startY;
      const diffX = currentX - startX;
      if (diffY > 70 && drawer.scrollTop <= 10) {{
        drawer.style.transform = 'translateY(100%)';
        setTimeout(() => {{
          drawer.style.transform = '';
          closeStockDrawer();
        }}, 220);
      }} else {{
        drawer.style.transform = '';
        if (startY < 220 && Math.abs(diffX) > 65 && Math.abs(diffY) < 45) {{
          if (diffX < -65) navigateDrawerStock(1);
          else if (diffX > 65) navigateDrawerStock(-1);
        }}
      }}
    }} else {{
      const diffX = currentX - startX;
      if (diffX > 75) {{
        closeStockDrawer();
      }}
    }}
    isDragging = false;
  }});
}}

function updateMobileNavState(tabId) {{
  const mobItem = document.getElementById(`mob-nav-${{tabId}}`);
  if (mobItem) {{
    document.querySelectorAll('.mobile-bottom-nav .mobile-nav-item').forEach(item => {{
      item.classList.remove('active');
    }});
    mobItem.classList.add('active');
  }}
}}

// Cross-page and mobile navigation handlers for market pages
function switchMobileNav(tabId) {{
  if (tabId === 'home' || tabId === 'overview' || tabId === 'ensemble') {{
    window.location.href = 'index.html';
  }} else if (tabId === 'strategies') {{
    window.location.href = 'strategies.html';
  }} else if (tabId === 'portfolio' || tabId === 'backtest' || tabId === 'regime') {{
    window.location.href = `index.html#panel-${{tabId}}`;
  }} else if (tabId === 'presets') {{
    const p = document.querySelector('.preset-buttons');
    if (p) p.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
  }} else if (tabId === 'search') {{
    const s = document.getElementById('market-search');
    if (s) {{ s.focus(); s.scrollIntoView({{ behavior: 'smooth', block: 'center' }}); }}
  }} else if (tabId === 'drawer') {{
    const r = document.querySelector('.clickable-row');
    if (r) r.click();
  }} else if (tabId === 'top') {{
    window.scrollTo({{ top: 0, behavior: 'smooth' }});
  }} else {{
    window.location.href = `index.html#panel-${{tabId}}`;
  }}
}}

function openStrategyHub() {{
  window.location.href = 'strategies.html';
}}

function switchTabById(tabId) {{
  const indexTabs = ['ensemble', 'portfolio', 'backtest', 'regime', 'tab-ensemble', 'tab-portfolio', 'tab-backtest', 'tab-regime'];
  if (indexTabs.includes(tabId)) {{
    window.location.href = `index.html#panel-${{tabId}}`;
  }} else {{
    window.location.href = `strategies.html#panel-${{tabId}}`;
  }}
}}

// Initialize Market Page UX State
function initMarketPage() {{
  try {{
    const savedTheme = localStorage.getItem('quant_theme') || localStorage.getItem('app_theme') || localStorage.getItem('theme') || 'dark';
    switchTheme(savedTheme);
  }} catch(e) {{}}
  try {{
    const savedDensity = localStorage.getItem('table_density') || 'comfortable';
    setTableDensity(savedDensity, true);
  }} catch(e) {{}}
  try {{
    const savedFontScale = localStorage.getItem('quant_font_scale') || 'normal';
    setFontScale(savedFontScale, true);
  }} catch(e) {{}}
  try {{
    updateWatchlistUI();
  }} catch(e) {{}}
  try {{
    initTableScrollHint();
  }} catch(e) {{}}
  try {{
    initDrawerTouchSwipe();
  }} catch(e) {{}}
  try {{
    const backToTopBtn = document.getElementById('btn-back-to-top');
    if (backToTopBtn) {{
      window.addEventListener('scroll', function() {{
        backToTopBtn.style.display = window.scrollY > 300 ? 'flex' : 'none';
      }});
      backToTopBtn.addEventListener('click', function() {{
        window.scrollTo({{ top: 0, behavior: 'smooth' }});
      }});
    }}
  }} catch(e) {{}}
}}
if (document.readyState === 'loading') {{
  document.addEventListener('DOMContentLoaded', initMarketPage);
}} else {{
  initMarketPage();
}}
</script>
"""

def _build_market_mobile_bottom_nav_html() -> str:
    """Builds the mobile fixed bottom navigation bar for dedicated market pages."""
    return '''
<!-- Mobile Ergonomic Bottom Navigation Bar for Market Pages -->
<nav id="mobile-bottom-nav" class="mobile-bottom-nav">
  <button class="mobile-nav-item active" id="mob-nav-ensemble" onclick="switchMobileNav('ensemble')" aria-label="앙상블 대시보드">
    <span class="mob-nav-icon">🏆</span>
    <span class="mob-nav-label">앙상블</span>
  </button>
  <button class="mobile-nav-item" id="mob-nav-portfolio" onclick="switchMobileNav('portfolio')" aria-label="포트폴리오 배분">
    <span class="mob-nav-icon">💼</span>
    <span class="mob-nav-label">포트폴리오</span>
  </button>
  <button class="mobile-nav-item" id="mob-nav-backtest" onclick="switchMobileNav('backtest')" aria-label="전략 백테스트">
    <span class="mob-nav-icon">📊</span>
    <span class="mob-nav-label">백테스트</span>
  </button>
  <button class="mobile-nav-item" id="mob-nav-regime" onclick="switchMobileNav('regime')" aria-label="시장 레짐 정보">
    <span class="mob-nav-icon">🎯</span>
    <span class="mob-nav-label">레짐/매크로</span>
  </button>
  <button class="mobile-nav-item" id="mob-nav-strategies" onclick="openStrategyHub()" aria-label="37대 전략 허브">
    <span class="mob-nav-icon">⚡</span>
    <span class="mob-nav-label">37전략</span>
  </button>
</nav>'''

def build_market_html(market_name: str, ctx: dict) -> str:
    """Builds a dedicated 42-column ranking table page for the specified market."""
    from src.reporting.market_registry import get_market_ux

    mkt = market_name.upper()
    ux = get_market_ux(mkt)
    now_kst = ctx.get("now_kst", "")
    flag = str(ux["flag"])
    friendly_label = str(ux["label"])
    base_styles = ctx.get("style_content", "")
    head_html = build_head(
        title=f"{flag} {friendly_label} ({mkt}) 42-Column Matrix | Top-20 Global Quant",
        description=f"{ux['name_ko']} ({mkt}) 유니버스 전체 종목에 대한 42컬럼 앙상블 점수 및 37대 다변화 팩터 정밀 분석",
        active_page=mkt.lower(),
        base_styles=base_styles
    )
    nav_html = build_sticky_nav(mkt.lower(), now_kst, active_markets=_get_generated_markets(ctx))
    ensemble = ctx.get("ensemble")
    mkt_data = next((em for em in ensemble.markets if em.market == mkt), None) if ensemble and getattr(ensemble, "markets", None) else None

    content_html = _render_market_page_body(mkt, mkt_data, ctx)
    from src.reporting.asset_utility import build_market_asset_utility_html
    asset_utility_html = build_market_asset_utility_html(mkt)
    drawer = ctx.get("rendered_drawer_body", "")
    mobile_bottom_nav_html = _build_market_mobile_bottom_nav_html()

    return f"""<!DOCTYPE html>
<html lang="ko">
{head_html}
<body>
{nav_html}
{content_html}
{asset_utility_html}
{drawer}
{mobile_bottom_nav_html}
<!-- Global Toast Container -->
<div id="toast-container"></div>
<!-- Back to Top FAB -->
<button id="btn-back-to-top" onclick="window.scrollTo({{top: 0, behavior: 'smooth'}})" title="맨 위로 이동">▲</button>
</body>
</html>"""
