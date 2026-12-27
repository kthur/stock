"""
src/reporting/templates.py — HTML Body Renderers for Index, Strategy Panels & Footer
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from src.reporting.parsers import _CORE_ORDER, EnsembleData, PortfolioAllocationData, ret_class


def render_index_body(
    *,
    _FALLBACKS: dict[str, Any],
    _b_btns: Callable[..., str],
    _macro_cell: Callable[..., str],
    active_markets_ordered: list[str],
    backtest_note_html: str,
    backtest_rows_html: str,
    benchmark_30year_html: str,
    card_content: dict[str, str],
    crisis_badge_html: str,
    dec_badge_html: str,
    dec_cell: str,
    ensemble: EnsembleData,
    ensemble_panels: str,
    global_market_hub_html: str = "",
    global_asset_utility_html: str = "",
    health_monitor_html: str,
    history_html: str,
    honest_30year_html: str,
    kr_20d_ret: Any,
    kr_color: str,
    kr_label: str,
    kr_regime_raw: str,
    kr_weights_html: str,
    krx_pulse: str,
    krx_text: str,
    macro_score_col: str,
    macro_score_disp: str,
    now_kst: str,
    pit_var_cvar_disp: str,
    port_exp_ret_disp: str,
    port_rv_disp: str,
    port_vol_disp: str,
    portfolio_allocated_display: str,
    portfolio_cash_display: str,
    portfolio_data: Optional[PortfolioAllocationData] = None,
    portfolio_rows_html: str = "",
    portfolio_total_capital_display: str = "",
    preloaded_backtest_table_html: str = "",
    quadrant_strip_html: str = "",
    rationale_html: str = "",
    regime_matrix_rows_html: str = "",
    regime_summary_rows_html: str = "",
    report_date: str = "",
    scenario_mkt_btns_html: str = "",
    slippage_grid_cells: str = "",
    slippage_header_right: str = "",
    target_cash_disp: str = "",
    us_color: str = "",
    us_label: str = "",
    us_pulse: str = "",
    us_regime_raw: str = "",
    us_text: str = "",
    us_weights_html: str = "",
    vix_gate_color: str = "",
    vix_gate_status: str = "",
    weights_html: str = "",
) -> str:
    """Render the main index executive overview body."""
    return f"""<div class="header">
  <div class="header-top-row">
    <div>
      <h1>📈 Stock Prediction Dashboard <span class="badge badge-quant-edition">Multi-Market &amp; Multi-Asset Quant</span></h1>
      <p class="header-subtitle">한국(KRX) &amp; 미국(US) · Top-20 글로벌 유니버스 &middot; 37대 다변화 앙상블 &middot; 4-Quadrant 매크로 &amp; 12-Gate 기관 OMS 대시보드</p>
    </div>
    <div class="header-actions" style="display:flex; gap:10px; align-items:center;">
      <div class="font-scale-group">
        <button class="font-scale-btn" id="font-scale-small" onclick="setFontScale('small')" title="글자 작게 (88%)">A-</button>
        <button class="font-scale-btn active" id="font-scale-normal" onclick="setFontScale('normal')" title="글자 보통 (100%)">A</button>
        <button class="font-scale-btn" id="font-scale-large" onclick="setFontScale('large')" title="글자 크게 (115%)">A+</button>
      </div>
      <div class="theme-toggle-group">
        <button class="theme-btn active" id="theme-dark" onclick="switchTheme('dark')" title="Dark Pro 테마">🌌 Dark</button>
        <button class="theme-btn" id="theme-terminal" onclick="switchTheme('terminal')" title="블룸버그 터미널 고대비 테마">📟 Terminal</button>
        <button class="theme-btn" id="theme-light" onclick="switchTheme('light')" title="Daylight 라이트 모드">☀️ Light</button>
      </div>
    </div>
  </div>
  <div class="header-meta">
    <span class="badge" style="color: {us_color}; border-color: {us_color}; background: {us_color}20;">🇺🇸 US: {us_label}</span>
    <span class="badge" style="color: {kr_color}; border-color: {kr_color}; background: {kr_color}20;">🇰🇷 KR: {kr_label}</span>
    {dec_badge_html}
    <span class="badge market-hours-badge" id="krx-status-badge">🇰🇷 KRX <span class="{krx_pulse}" id="krx-pulse"></span> <span id="krx-status-text">{krx_text}</span></span>
    <span class="badge market-hours-badge" id="us-status-badge">🇺🇸 US <span class="{us_pulse}" id="us-pulse"></span> <span id="us-status-text">{us_text}</span></span>
    <span class="badge badge-date">📅 {report_date}</span>
    <span class="badge badge-updated">🔄 갱신: {now_kst}</span>
  </div>
</div>

<!-- ════════════════════════════════════════════════════════════════════════════ -->
<!-- CARD 1: Market Regime & Risk Gates Console (시장 레짐 & 리스크 제어 콘솔)    -->
<!-- ════════════════════════════════════════════════════════════════════════════ -->
<div class="regime-risk-card" style="margin: 16px 32px 20px; background: var(--surface); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; box-shadow: 0 4px 12px rgba(0,0,0,0.3);">
  <div class="regime-risk-header" style="display: flex; justify-content: space-between; align-items: center; padding: 14px 20px; background: linear-gradient(90deg, var(--surface2) 0%, var(--surface) 100%); border-bottom: 1px solid var(--border); flex-wrap: wrap; gap: 10px;">
    <div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
      <span style="font-size: 18px;">🌐</span>
      <h2 style="font-size: 15px; font-weight: 700; color: var(--text); margin: 0;">2D Market Regime &amp; Risk Gates (시장 레짐 &amp; 리스크 제어 콘솔)</h2>
    </div>
    <div class="regime-badge-strip" style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
      <span class="badge badge-regime-us" style="color: {us_color}; border-color: {us_color}; background: {us_color}20;">🇺🇸 US: {us_label}</span>
      <span class="badge badge-regime-kr" style="color: {kr_color}; border-color: {kr_color}; background: {kr_color}20;">🇰🇷 KR: {kr_label}</span>
      {dec_badge_html}
      {crisis_badge_html}
      <span class="badge badge-date">📅 {report_date}</span>
      <span class="badge badge-updated">🔄 {now_kst}</span>
    </div>
  </div>

  <div class="regime-risk-body" style="padding: 16px 20px; background: var(--bg);">
    <!-- Global Macro Metric Grid (10 tiles) -->
    <div class="macro-grid" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 10px; margin-bottom: 14px;">
      {dec_cell}
      {_macro_cell("S&amp;P 500 20d Ret", ensemble.sp500_return, _FALLBACKS["sp500"], ret_class(ensemble.sp500_return or "0%"))}
      {_macro_cell("KOSPI 20d Ret", kr_20d_ret, "+0.422% / day", ret_class(kr_20d_ret))}
      {_macro_cell("VIX 공포지수", ensemble.vix, _FALLBACKS["vix"])}
      {_macro_cell("USD/KRW 환율", ensemble.usdkrw, _FALLBACKS["usdkrw"])}
      {_macro_cell("US 10Y 국채금리", ensemble.us10y, _FALLBACKS["us10y"])}
      {_macro_cell("KR 10Y 국채금리", ensemble.kr10y, _FALLBACKS["kr10y"])}
      {_macro_cell("WTI 국제유가", ensemble.wti, _FALLBACKS["wti"])}
      {_macro_cell("GLD ETF", ensemble.gold, _FALLBACKS["gold"])}
      <div class="macro-item tooltip-wrapper" tabindex="0" onclick="toggleTooltip(this, event)" role="button" aria-label="최대 허용 배분 비중 설명">
        <span class="ml">최대허용배분 <span class="info-icon">ℹ️</span></span>
        <span class="mv pos">{ensemble.max_allocation or '85.0%'}</span>
        <div class="tooltip-content">
          <strong>최대 자본 배분 한도 (Max Capital Allocation)</strong><br>
          현재 감지된 시장 2D 레짐에 따라 허용되는 주식 자산 최대 투자 비중입니다. 잔여 자본은 현금 버퍼로 보존됩니다.
        </div>
      </div>
      <div class="macro-item tooltip-wrapper" tabindex="0" onclick="toggleTooltip(this, event)" role="button" aria-label="목표 현금 비중 설명">
        <span class="ml">목표 현금비중 <span class="info-icon">ℹ️</span></span>
        <span class="mv">{target_cash_disp}</span>
        <div class="tooltip-content">
          <strong>목표 현금 버퍼 (Target Cash Reserve)</strong><br>
          하방 꼬리위험 방어를 위해 포트폴리오에 강제 배분되는 최소 무위험 현금 잔고입니다.
        </div>
      </div>
    </div>

    <!-- Risk Defense & Gating Status Bars -->
    <div class="gate-status-strip" style="display: flex; gap: 12px; flex-wrap: wrap; padding: 8px 12px; background: var(--surface2); border-radius: 6px; border-left: 3px solid var(--accent); margin-bottom: 10px; font-size: 12px; color: var(--text);">
      <div style="display:flex; align-items:center; gap:6px;">
        <span style="color:{vix_gate_color}; font-weight:700;">● VIX Fast Shock Gate</span>: <span style="color:var(--muted);">{vix_gate_status}</span>
      </div>
      <div style="display:flex; align-items:center; gap:6px;">
        <span style="color:{macro_score_col}; font-weight:700;">● Macro Composite Score</span>: <span style="color:var(--muted);">{macro_score_disp}</span>
      </div>
      <div style="display:flex; align-items:center; gap:6px;">
        <span style="color:#2ea043; font-weight:700;">● OMS 12-Gate &amp; Intraday Stop-Loss</span>: <span style="color:var(--muted);">Active (Physical Conservation &middot; Crowding &amp; Hawkes Protected)</span>
      </div>
    </div>
    {quadrant_strip_html}

    <!-- Collapsible 2D Matrix & AI Decision Rationale -->
    <div class="regime-collapsible-wrapper">
      <div class="collapsible-header" onclick="toggleSection('regime-console-details', 'regime-console-icon')" style="padding: 10px 14px; cursor: pointer; display: flex; justify-content: space-between; align-items: center; background: var(--surface); border: 1px solid var(--border); border-radius: 6px; user-select: none;">
        <span style="color: #38bdf8; font-size: 13px; font-weight: 600; display:flex; align-items:center; gap:6px;">
          🎯 <span>2D Regime Dynamic Matrix &amp; AI Decision Rationale (6-레짐 매트릭스 &amp; 전략 가중치)</span>
        </span>
        <span id="regime-console-icon" style="color: var(--accent); font-size: 11px; font-weight: 600;">▼ 접기</span>
      </div>
      <div id="regime-console-details" style="margin-top: 10px; display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 14px;">
        <!-- Left: 6-Regime Matrix -->
        <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 12px;">
          <div style="font-size: 13px; font-weight: 700; color: var(--accent); margin-bottom: 8px;">🌐 6-Regime Dynamic Matrix (Direction &times; Volatility)</div>
          <div class="table-wrap" style="max-height: 260px;">
            <table style="font-size: 11.5px;">
              <thead>
                <tr>
                  <th>2D 레짐</th><th>시장 특성</th><th>핵심 전략 배분</th><th>전략 핵심 목표</th>
                </tr>
              </thead>
              <tbody>
                {regime_summary_rows_html}
              </tbody>
            </table>
          </div>
        </div>

        <!-- Right: AI Strategy Decision Rationale & Weights -->
        <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 12px; display: flex; flex-direction: column; gap: 10px;">
          <div style="font-size: 13px; font-weight: 700; color: #38bdf8;">🧠 AI Strategy Decision Rationale &amp; Dynamic Weights</div>
          <div style="max-height: 200px; overflow-y: auto; font-size: 11.5px; line-height: 1.45; color: var(--text);">
            {card_content if card_content else '<span style="color:var(--muted)">레짐 기반 전략 가중치가 정상 적용되었습니다.</span>'}
          </div>
        </div>
      </div>
    </div>

    <!-- 37대 전략 핵심 가이드 아코디언 (Card 1 내부 통합) -->
    <div class="regime-collapsible-wrapper" style="margin-top: 10px;">
      <div class="collapsible-header" onclick="toggleStratGuide()" style="padding: 10px 14px; cursor: pointer; display: flex; justify-content: space-between; align-items: center; background: var(--surface); border: 1px solid var(--border); border-radius: 6px; user-select: none;">
        <span style="color: var(--accent); font-size: 13px; font-weight: 600; display:flex; align-items:center; gap:6px;">
          📖 <span>37대 다변화 전략 핵심 가이드 (Strategy Overview)</span>
        </span>
        <span id="strat-guide-icon" style="color: var(--accent); font-size: 11px; font-weight: 600;">▶ 보기</span>
      </div>
      <div id="strat-guide-body" style="display: none; margin-top: 10px;">
        <div class="strat-grid">
          <div class="strat-card-item"><div class="strat-card-name">1. XGBoost 회귀</div><div class="strat-card-desc">1~200일 Horizon별 예상수익률 머신러닝 추정</div></div>
          <div class="strat-card-item"><div class="strat-card-name">2. Surge 분류기</div><div class="strat-card-desc">20% 이상 급등 가능성을 4개 구간별 확률로 예측</div></div>
          <div class="strat-card-item"><div class="strat-card-name">3. Lead-Lag</div><div class="strat-card-desc">업종 지수/대형 선행주 대비 후행 반응 종목 시차 포착</div></div>
          <div class="strat-card-item"><div class="strat-card-name">4. VCP 패턴 (Rule)</div><div class="strat-card-desc">변동성 수축(VCP) + 거래량 감축 규칙 기반 파동 검출</div></div>
          <div class="strat-card-item"><div class="strat-card-name">5. VCP ML</div><div class="strat-card-desc">시장별 특화 XGBoost로 VCP 패턴 성패 확률 수치화</div></div>
          <div class="strat-card-item"><div class="strat-card-name">6. Strict Causal LSTM</div><div class="strat-card-desc">시점 분리 정규화 시계열 딥러닝 종목 모멘텀 추적</div></div>
          <div class="strat-card-item"><div class="strat-card-name">7. Stat-Arb</div><div class="strat-card-desc">공적분 잔차 평균회귀 Z-score 기반 횡보장 차익거래</div></div>
          <div class="strat-card-item"><div class="strat-card-name">8. Sector Rotation</div><div class="strat-card-desc">KRX/GICS 업종 상대모멘텀 및 순환매 수급 스코어링</div></div>
          <div class="strat-card-item"><div class="strat-card-name">9. RIM Valuation</div><div class="strat-card-desc">잔여이익 모델 기반 정밀 가치평가 및 안전마진 측정</div></div>
          <div class="strat-card-item"><div class="strat-card-name">10. Event-Driven</div><div class="strat-card-desc">DART 공시, 실적 서프라이즈, 자사주, 거래량 3배 신호</div></div>
          <div class="strat-card-item"><div class="strat-card-name">11. MQ Factor</div><div class="strat-card-desc">12M-1M 노이즈 제거 모멘텀 + 영업이익률/ROE 퀄리티</div></div>
          <div class="strat-card-item"><div class="strat-card-name">12. Options IV Skew</div><div class="strat-card-desc">yfinance 풋/콜 IV Skew 및 공포 역발상 매수 점수</div></div>
          <div class="strat-card-item"><div class="strat-card-name">13. Order Flow</div><div class="strat-card-desc">외인/기관 순매수 수급 가속도 (MFI) 추적</div></div>
          <div class="strat-card-item"><div class="strat-card-name">14. Short-Term Reversal</div><div class="strat-card-desc">3~5일 연속 과매도/볼린저 하단 이탈 단기 반등 포착</div></div>
          <div class="strat-card-item"><div class="strat-card-name">15. ARM Factor</div><div class="strat-card-desc">증권가 컨센서스(EPS/목표가) 상향 조정 및 실적 서프라이즈</div></div>
          <div class="strat-card-item"><div class="strat-card-name">16. CARD Factor</div><div class="strat-card-desc">주식-원자재-환율 이탈 괴리율 역발상 매수 점수</div></div>
          <div class="strat-card-item"><div class="strat-card-name">17. LATR Factor</div><div class="strat-card-desc">52주 고점 낙폭(DD) + 유동성 서지 + 하방 꼬리위험 반등</div></div>
          <div class="strat-card-item"><div class="strat-card-name">18. Inst &amp; Foreign Sector</div><div class="strat-card-desc">외인/투신 2개월 수급 누적 &amp; 업종 주도주 상관성</div></div>
          <div class="strat-card-item"><div class="strat-card-name">19. Supply Chain</div><div class="strat-card-desc">전방 대표기업 수익률 기반 부품/장비 공급망 시차 온기 전이</div></div>
          <div class="strat-card-item"><div class="strat-card-name">20. NLP Sentiment</div><div class="strat-card-desc">DART/SEC 공시 및 뉴스 FinBERT 텍스트 감성 분석</div></div>
          <div class="strat-card-item"><div class="strat-card-name">21. Factor Neutralized</div><div class="strat-card-desc">Fama-French 5-Factor 노출 제거 순수 알파(Pure Alpha)</div></div>
          <div class="strat-card-item"><div class="strat-card-name">22. Vol Targeting</div><div class="strat-card-desc">실산출 변동성 기반 타겟 변동성 리스크 파리티 비중 산출</div></div>
          <div class="strat-card-item"><div class="strat-card-name">23. Microstructure</div><div class="strat-card-desc">호가창 매수/매도 잔량 불균형 및 동시호가 수급 오버나이트 갭</div></div>
          <div class="strat-card-item"><div class="strat-card-name">24. Accruals Quality</div><div class="strat-card-desc">당기순이익 대비 영업현금흐름(OCF) 괴리율 회계 품질 점수</div></div>
          <div class="strat-card-item"><div class="strat-card-name">25. Short Squeeze</div><div class="strat-card-desc">공매도 잔고 비율 + Days-to-Cover + 모멘텀 숏스퀴즈 촉매</div></div>
          <div class="strat-card-item"><div class="strat-card-name">26. Value-Up Yield</div><div class="strat-card-desc">PBR 1배 미만 + 순현금/시총 + 총주주환원율(배당+자사주소각)</div></div>
          <div class="strat-card-item"><div class="strat-card-name">27. Kaufman Trend Efficiency</div><div class="strat-card-desc">5D/10D/20D KER(트렌드 효율성) + Hurst Exponent 고순도 추세</div></div>
          <div class="strat-card-item"><div class="strat-card-name">28. Gamma Squeeze</div><div class="strat-card-desc">옵션 델타/감마 헤징 수급 폭발 및 숏가속도 갭 상승 포착</div></div>
          <div class="strat-card-item"><div class="strat-card-name">29. Insider Buying</div><div class="strat-card-desc">임원/주요주주 경영진 내부자 순매수 촉매 수치화</div></div>
          <div class="strat-card-item"><div class="strat-card-name">30. Darkpool &amp; HFT</div><div class="strat-card-desc">장외 다크풀 대량 거래 및 동시호가 수급 은닉 자금 추적</div></div>
          <div class="strat-card-item"><div class="strat-card-name">31. Earnings Tone Drift</div><div class="strat-card-desc">실적발표 텍스트 FinBERT 어조(Tone) 변화 및 60D 어닝 드리프트</div></div>
          <div class="strat-card-item"><div class="strat-card-name">32. Cross-Asset Spillover</div><div class="strat-card-desc">업종별 거시지표(SOX/FX/WTI/TNX/VIX/Gold/DXY/SP500) 탄력도 벡터 기반 매크로 임펄스 &amp; 미가격 리드-래그 파급</div></div>
          <div class="strat-card-item"><div class="strat-card-name">33. Supply Chain GNN</div><div class="strat-card-desc">글로벌 밸류체인 2-hop 그래프 메시지 패싱 + 불위그 쇼크 비선형 증폭 &amp; 업종 플로우 유동성 모멘텀</div></div>
          <div class="strat-card-item"><div class="strat-card-name">34. Range Expansion Breakout</div><div class="strat-card-desc">변동성 압축(NR7/볼린저 스퀴즈/Inside Day) 후 REF≥1.5 레인지 확장 + RVOL≥1.8 거래량 서지 + CLV≥0.65</div></div>
          <div class="strat-card-item"><div class="strat-card-name">35. Dual Correction</div><div class="strat-card-desc">피보나치(38.2%/50%/61.8%) 및 AVWAP 가격 조정 + 거래량 고갈 정밀 눌림목 반등</div></div>
          <div class="strat-card-item"><div class="strat-card-name">36. Index Rebalance Flow</div><div class="strat-card-desc">KOSPI200/MSCI/SP500 패시브 ETF 수급 리밸런싱 15~30일 선반영 차익</div></div>
          <div class="strat-card-item"><div class="strat-card-name">37. Overnight Gap Reversal</div><div class="strat-card-desc">개장가-전일종가 갭 정규화(ATR) 기반 통계적 갭 메우기 및 오버익스텐션 반전</div></div>
        </div>
      </div>
    </div>
  </div>
</div>

{health_monitor_html}
{benchmark_30year_html}
{honest_30year_html}

<!-- ══════════════════════════════════════════════════════ -->
<!-- Row 1: 상단 코어 시스템 (전략 가중치 + 메인 시스템 탭) -->
<!-- ══════════════════════════════════════════════════════ -->
<div class="search-bar-wrap">
  <div class="search-top-row">
    <div class="search-input-container">
      <span class="search-icon">🔍</span>
      <input type="text" id="stock-search-input" oninput="filterStockTables()" placeholder="종목명 또는 종목코드 실시간 검색... (예: 삼성전자, 005930, AAPL)" autocomplete="off">
      <button id="search-clear-btn" class="search-clear-btn" onclick="clearSearchInput()" title="검색어 지우기 (Esc)">&times;</button>
      <span class="search-shortcut-badge">Ctrl+K</span>
      <div id="search-autocomplete-dropdown"></div>
    </div>
    <div id="search-status" class="search-status-counter"></div>
  </div>
  <div class="quick-filter-chips">
    <span class="quick-filter-label">⚡ 원클릭 퀵 필터:</span>
    <button class="chip-btn active" onclick="applyQuickFilter('all', this)">전체보기</button>
    <button class="chip-btn" onclick="applyQuickFilter('top10', this)">🔥 TOP 10</button>
    <button class="chip-btn" onclick="applyQuickFilter('surge', this)">⚡ 급등 30%↑</button>
    <button class="chip-btn" onclick="applyQuickFilter('rim', this)">💎 RIM 저평가</button>
    <button class="chip-btn" onclick="applyQuickFilter('vcp', this)">🎯 VCP 돌파</button>
    <button class="chip-btn" onclick="applyQuickFilter('positive', this)">📈 양수 수익률</button>
    <button class="chip-btn" id="chip-watchlist" onclick="applyQuickFilter('watchlist', this)">⭐ 관심종목 (<span id="watchlist-count">0</span>)</button>
  </div>
</div>

<nav class="tabs main-system-tabs" role="tablist" aria-label="메인 대시보드 탭" style="margin-bottom: 16px; border-bottom: 2px solid var(--border);">
  <button class="tab active" role="tab" id="tab-ensemble" aria-selected="true" aria-controls="panel-ensemble" onclick="switchTab(this,'ensemble')">🏆 37대 앙상블 TOP 종목</button>
  <button class="tab" role="tab" id="tab-portfolio" aria-selected="false" aria-controls="panel-portfolio" onclick="switchTab(this,'portfolio')">💼 Portfolio (HRP)</button>
  <button class="tab" role="tab" id="tab-backtest" aria-selected="false" aria-controls="panel-backtest" onclick="switchTab(this,'backtest')">📊 Backtest</button>
  <button class="tab" role="tab" id="tab-regime" aria-selected="false" aria-controls="panel-regime" onclick="switchTab(this,'regime')">🎯 Regime Info</button>
  <button class="tab" role="tab" id="tab-scenario" aria-selected="false" aria-controls="panel-scenario" onclick="switchTab(this,'scenario')">🔮 Scenario Simulator (시나리오 시뮬레이터)</button>
  <button class="tab" role="tab" id="tab-history" aria-selected="false" aria-controls="panel-history" onclick="switchTab(this,'history')">📜 파이프라인 이력 &amp; 비교</button>
</nav>

<div class="content main-system-content" style="padding:0; margin-bottom: 24px;">
  <!-- ══ 37대 앙상블 TOP 종목 Tab Panel ══ -->
  <div class="tab-panel active" id="panel-ensemble" role="tabpanel" aria-labelledby="tab-ensemble">
    {global_market_hub_html}
    {global_asset_utility_html}
    <div class="row1-wrapper">
      <!-- 좌: 전략 사이드바 -->
      <div class="strategy-sidebar">
        <div class="weights-section">
          <div class="weights-title" onclick="toggleSection('weights-body', 'weights-icon')">
            <span>⚙️ 전략 가중치 (37 Strategies)</span>
            <span id="weights-icon" style="color:var(--accent); font-size:11px; font-weight:600;">▼ 접기</span>
          </div>
          <div id="weights-body">
            {weights_html if weights_html else '<span style="color:var(--muted); padding:12px; display:block;">데이터 없음</span>'}
          </div>
        </div>
        {rationale_html}
      </div>

      <!-- 우: 앙상블 종목 결과 -->
      <div class="ensemble-main">
        <div class="table-guide-banner">
          <span>💡</span> <span><strong>종목 행(Row)</strong>이나 <strong>카드</strong>를 클릭하면 <strong>37대 다변화 전략 상세 분해 Drawer</strong>가 열립니다.</span>
        </div>
        <div class="ensemble-controls-bar">
          <div class="controls-left">
            <span class="ensemble-main-title">🏆 37대 앙상블 TOP 종목 리스트</span>
            <div class="view-mode-toggle">
              <button class="view-mode-btn active" id="btn-view-table" onclick="setViewMode('table')">📋 테이블</button>
              <button class="view-mode-btn" id="btn-view-card" onclick="setViewMode('card')">🃏 카드</button>
            </div>
            <div class="density-toggle">
              <button class="density-btn" id="btn-density-compact" onclick="setTableDensity('compact')" title="컴팩트 밀도 보기">컴팩트</button>
              <button class="density-btn active" id="btn-density-comfortable" onclick="setTableDensity('comfortable')" title="표준 밀도 보기">표준</button>
            </div>
            <div class="column-presets-group">
              <span class="col-preset-label">📊 컬럼:</span>
              <button class="col-preset-btn active" id="col-preset-all" onclick="setColumnPreset('all', this)" title="37대 모든 전략 컬럼 표시">전체 (37)</button>
              <button class="col-preset-btn" id="col-preset-ai" onclick="setColumnPreset('ai', this)" title="AI/머신러닝 예측 모델 (1,2,5,6)">🤖 AI/ML</button>
              <button class="col-preset-btn" id="col-preset-mom" onclick="setColumnPreset('mom', this)" title="모멘텀 및 기술적 돌파 (3,4,8,11,14,27,34,35,37)">📈 모멘텀</button>
              <button class="col-preset-btn" id="col-preset-val" onclick="setColumnPreset('val', this)" title="가치평가 및 회계 퀄리티 (9,10,15,24,26,31)">💎 밸류</button>
              <button class="col-preset-btn" id="col-preset-flow" onclick="setColumnPreset('flow', this)" title="수급 및 스마트머니 (13,18,23,25,28,29,30,36)">🌊 수급</button>
              <button class="col-preset-btn" id="col-preset-macro" onclick="setColumnPreset('macro', this)" title="매크로 및 리스크 관리 (7,12,16,17,19,20,21,22,32,33)">🌐 매크로</button>
            </div>
            <button class="btn-reset-sort" onclick="resetTableSort()" title="원래 앙상블 순위로 정렬 초기화">🔄 정렬 리셋</button>
            <button class="btn-export-csv" onclick="exportEnsembleTableToCSV()" title="현재 앙상블 테이블을 CSV 파일로 다운로드">
              📥 CSV 다운로드
            </button>
          </div>
          <div class="filter-bar" id="filter-ensemble" style="margin:0">
            {_b_btns('ensemble', [m for m in active_markets_ordered if any(em.market == m and em.rows for em in ensemble.markets)] or _CORE_ORDER)}
          </div>
        </div>
        <div id="ensemble-panels">
        {ensemble_panels}
        </div>
      </div>
    </div>
  </div>

  <!-- ══ CARD 3: Portfolio Optimization & Execution OMS Command Center ══ -->
  <div class="tab-panel" id="panel-portfolio" role="tabpanel" aria-labelledby="tab-portfolio">
    <div class="macro-strip" style="margin-bottom: 20px; border-radius: 8px;">
      <div class="macro-grid" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(155px, 1fr)); gap: 12px;">
        <div class="macro-item"><span class="ml">총 자본금</span><span class="mv">{portfolio_total_capital_display}</span></div>
        <div class="macro-item"><span class="ml">투자기간</span><span class="mv">{portfolio_data.target_horizon or '20d'}</span></div>
        <div class="macro-item"><span class="ml">배분 비중</span><span class="mv pos">{portfolio_data.allocated_capital_pct or '50.0%'} &middot; {portfolio_allocated_display}</span></div>
        <div class="macro-item"><span class="ml">현금 잔고</span><span class="mv">{portfolio_data.remaining_cash_pct or '50.0%'} &middot; {portfolio_cash_display}</span></div>
        <div class="macro-item"><span class="ml">포트폴리오 예상수익률</span><span class="mv pos">{port_exp_ret_disp}</span></div>
        <div class="macro-item"><span class="ml">실현 변동성 (Vol)</span><span class="mv">{port_vol_disp}</span></div>
        <div class="macro-item"><span class="ml">Sharpe Ratio</span><span class="mv pos">{port_rv_disp}</span></div>
      </div>
    </div>

    <!-- Allocation Visualizations: Donut & Exposure Charts -->
    <div class="charts-grid" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr)); gap: 20px; margin-bottom: 20px;">
      <div class="chart-card" style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px; min-width: 0; overflow: hidden;">
        <h3 style="font-size: 14px; font-weight: 600; color: var(--muted); margin-bottom: 12px;">📊 Unified Multi-Model &amp; HRP Risk Parity Allocation Weights</h3>
        <div style="position: relative; height: 260px; width: 100%; min-width: 0;">
          <canvas id="hrpDonutChart"></canvas>
        </div>
      </div>
      <div class="chart-card" style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px; min-width: 0; overflow: hidden;">
        <h3 style="font-size: 14px; font-weight: 600; color: var(--muted); margin-bottom: 12px;">🌐 Market Exposure Allocation (Equities &amp; Cash/Overlay)</h3>
        <div style="position: relative; height: 260px; width: 100%; min-width: 0;">
          <canvas id="marketExposureChart"></canvas>
        </div>
      </div>
    </div>

    <!-- Tail Risk EVT-CVaR & Leland Buffer Bands Panel -->
    <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px; margin-bottom: 20px;">
      <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px;">
        <div style="font-size: 13px; font-weight: 700; color: #38bdf8; margin-bottom: 8px; display:flex; align-items:center; gap:6px;">
          🛡️ <span>EVT-GPD Tail Risk Budgeting &amp; 4-Model Blend</span>
        </div>
        <div style="font-size: 12px; color: var(--muted); line-height: 1.6;">
          <div>• <strong>95% Parametric VaR / CVaR</strong>: <span style="color:var(--text); font-weight:600;">{pit_var_cvar_disp}</span></div>
          <div>• <strong>99% Extreme Value GPD CVaR</strong>: <span style="color:var(--text); font-weight:600;">BL + HERC + RP + EVT-CVaR 4모델 통합 하방 제어</span></div>
          <div>• <strong>Clayton Copula Lower Tail Dependence (&lambda;L)</strong>: <span style="color:var(--text); font-weight:600;">위기 동반급락 꼬리위험 제약 적용</span></div>
          <div>• <strong>Tail Risk Loss Budget</strong>: <span style="color:#2ea043; font-weight:600;">단일종목 5% / 업종 25% / ADV 1.5% 상한 (Active)</span></div>
        </div>
      </div>

      <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px;">
        <div style="font-size: 13px; font-weight: 700; color: #38bdf8; margin-bottom: 8px; display:flex; align-items:center; gap:6px;">
          ⚙️ <span>Leland No-Trade Buffer Bands &amp; Cost Model (SOR Vehicle Routing)</span>
        </div>
        <div style="font-size: 12px; color: var(--muted); line-height: 1.6;">
          <div>• <strong>Dynamic No-Trade Band</strong>: <span style="color:#e3b341; font-weight:600;">&plusmn;2.50% Band (턴오버/세금 억제)</span></div>
          <div>• <strong>Rebalance Bypass</strong>: <span style="color:#2ea043; font-weight:600;">New Entry &amp; Full Exit Active (즉시 집행)</span></div>
          <div>• <strong>Friction Costs Applied</strong>: <span style="color:var(--text);">STT 0.15% &middot; SEC &middot; CME/CBOT Futures-Repo (25bps+roll) vs Cash ETF (75bps) &middot; 3/2승 시장충격</span></div>
          <div>• <strong>Execution Slicing</strong>: <span style="color:#38bdf8; font-weight:600;">Almgren-Chriss Optimal Slicing Active</span></div>
        </div>
      </div>
    </div>

    <!-- Milestone 4: Real-time Closed-Loop Slippage Feedback & 12-Gate OMS Engine -->
    <div class="weights-section" style="margin-bottom: 20px;">
      <div class="weights-title">⚡ Execution OMS &amp; Closed-Loop Realized Slippage Map (12-Gate &middot; trade_logs.db)</div>
      <div style="padding: 12px 14px; font-size: 12px; color: var(--muted); line-height: 1.6;">
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:8px;">
          <span style="font-weight:700; color:var(--text);">OMS 12-Safety Gates: <span class="badge-healthy">🟢 ACTIVE (Size/Price/Weight/Limit/Sector/ADV/Cash + Gate 8~12 Hedge/Capital/Impact/Hawkes/Collateral)</span></span>
          <span style="color:var(--accent); font-weight:600;">{slippage_header_right}</span>
        </div>
        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(145px, 1fr)); gap:8px; margin-top:8px;">
          {slippage_grid_cells}
        </div>
      </div>
    </div>

    <!-- Position Allocation & Orders Table -->
    <div class="market-panel">
      <h3 class="market-title">💼 HRP Risk Parity Position Allocation &amp; Execution Orders</h3>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>순위</th><th>종목코드</th><th>종목명</th><th>시장</th>
              <th title="20일(20D) Horizon 기준 순예상수익률 (%)">예상수익률 (20D)</th><th>변동성</th><th>비중</th><th>투자금액 (USD / KRW)</th><th>Leland 실행 상태</th>
            </tr>
          </thead>
          <tbody>
            {portfolio_rows_html}
          </tbody>
        </table>
      </div>
    </div>
  </div>

  <!-- ══ Backtest Tab Panel ══ -->
  <div class="tab-panel" id="panel-backtest">
    <div class="chart-card" style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px; margin-bottom: 20px; min-width: 0; overflow: hidden;">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px; flex-wrap:wrap; gap:8px;">
        <h3 style="font-size: 14px; font-weight: 600; color: #38bdf8; margin: 0;">📈 30년 무배수 실측 누적 수익률 곡선 (1996~2026 Raw Unscaled Cumulative Curve)</h3>
        <span class="badge" style="color:#2ea043; border-color:#2ea043; background:#2ea04320; font-size:11px;">Raw Unscaled PIT Simulation (Mult=1.0 · Synthetic=0)</span>
      </div>
      <div style="position: relative; height: 280px; width: 100%; min-width: 0;">
        <canvas id="backtestReturnsChart"></canvas>
      </div>
      <div style="font-size: 11.5px; color: var(--muted); margin-top: 8px; display:flex; justify-content:space-between; flex-wrap:wrap; gap:6px;">
        <span>체결 1바 지연, 청산 비용·슬리피지 전액 차감, 사후 연간 스케일링 미적용</span>
        <span>과거 R186 배수적용 수치(CAGR 104.49%)는 격리 폐기됨</span>
      </div>
    </div>

    <div class="weights-section">
      <div class="weights-title">📊 37대 전략 · 30년 무배수 시뮬레이션 스위트 비교 (Raw Unscaled 1996~2026)</div>
      <div style="font-size: 12px; color: var(--muted); padding: 12px 14px 0; line-height: 1.5;">
        📌 <strong>검증 방식</strong>: KRX 45일 / SEC 40일 Dynamic Filing Lag, Next-Bar Open/Close 체결, 사후 스케일링 없음(<code>return_multiplier = 1.0</code>)<br>
        📌 <strong>멀티에셋 확장</strong>: 4-Quadrant 거시 레짐(Q1~Q4) + 현금(CASH) 자산 포함 교차상관 배분 + 안전자산 ETF/CME 선물-Repo 라우팅 + 동적 USD/KRW FX 헤지 반영
      </div>
      <div class="table-wrap" style="padding: 12px 14px;">
        <table>
          <thead>
            <tr>
              <th>벤치마크 엔진 / 시나리오 (Simulation)</th><th>Sharpe Ratio</th><th>Max Drawdown (MDD)</th><th>승률 (Win Rate)</th><th>연환산 수익률 (CAGR)</th>
            </tr>
          </thead>
          <tbody>
            {preloaded_backtest_table_html}
          </tbody>
        </table>
      </div>
    </div>

    <div class="weights-section" style="margin-top: 20px;">
      <div class="weights-title">🔴 실측 프로덕션 아웃컴 트래킹 현황 (Live Production Outcomes)</div>
      <div style="font-size: 12px; color: var(--muted); padding: 12px 14px; line-height: 1.5;">
        {backtest_note_html}
      </div>
      <div class="table-wrap" style="padding: 0 14px 14px;">
        <table>
          <thead>
            <tr>
              <th>전략 (Strategy)</th><th>Sharpe Ratio</th><th>Max Drawdown (MDD)</th><th>승률 (Win Rate)</th><th>연환산 수익률 (CAGR)</th>
            </tr>
          </thead>
          <tbody>
            {backtest_rows_html}
          </tbody>
        </table>
      </div>
    </div>
  </div>

  <!-- ══ Regime & Strategy Tab Panel ══ -->
  <div class="tab-panel" id="panel-regime">
    <div class="weights-section">
      <div class="weights-title">🎯 현재 감지된 시장 레짐 및 시장별 동적 가중치</div>
      <div class="macro-grid" style="margin-bottom: 16px;">
        <div class="macro-item"><span class="ml">US 레짐 (S&P500)</span><span class="mv badge" style="color:{us_color};border-color:{us_color};background:{us_color}20;">🇺🇸 {us_label}</span></div>
        <div class="macro-item"><span class="ml">KR 레짐 (KOSPI)</span><span class="mv badge" style="color:{kr_color};border-color:{kr_color};background:{kr_color}20;">🇰🇷 {kr_label}</span></div>
        <div class="macro-item"><span class="ml">시장 상관성 (20d)</span><span class="mv">{ensemble.decoupling_corr or '0.85'}</span></div>
        <div class="macro-item"><span class="ml">디커플링 상태</span><span class="mv">{ensemble.decoupling_status or 'COUPLED'}</span></div>
        <div class="macro-item"><span class="ml">허용 배분</span><span class="mv">{ensemble.max_allocation or '85.0%'}</span></div>
      </div>

      <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px;">
        <div style="background: var(--surface2); border: 1px solid var(--border); border-radius: 8px; padding: 12px;">
          <div style="font-weight: 700; color: #38bdf8; margin-bottom: 8px; font-size: 13px; display:flex; align-items:center; gap:6px;">
            🇺🇸 <span>미국 시장 동적 전략 가중치 ({us_regime_raw})</span>
          </div>
          {us_weights_html}
        </div>
        <div style="background: var(--surface2); border: 1px solid var(--border); border-radius: 8px; padding: 12px;">
          <div style="font-weight: 700; color: #38bdf8; margin-bottom: 8px; font-size: 13px; display:flex; align-items:center; gap:6px;">
            🇰🇷 <span>한국 시장 동적 전략 가중치 ({kr_regime_raw})</span>
          </div>
          {kr_weights_html}
        </div>
      </div>
    </div>

    <div class="section-title">🌐 2D Market Regime Dynamic Matrix (Direction × Volatility - 37 Strategies)</div>
    <div class="market-panel">
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>2D 레짐</th><th>시장 특성</th><th>Reg</th><th>Surge</th><th>L-L</th><th>VCP-R</th><th>VCP-M</th><th>LSTM</th><th>S-Arb</th><th>Sec-R</th><th>RIM</th><th>Event</th><th>MQ</th><th>IV-Sk</th><th>Flow</th><th>Rev</th><th>ARM</th><th>CARD</th><th>LATR</th><th>InstFor</th><th>SC</th><th>Sent</th><th>Neutral</th><th>VolT</th><th>Micro</th><th>전략 핵심 목표</th>
            </tr>
          </thead>
          <tbody>
            {regime_matrix_rows_html}
          </tbody>
        </table>
      </div>
    </div>

    <div class="section-title">⚙️ Regime Detector Reference Parameters</div>
    <div class="market-panel" style="padding: 16px; background: var(--surface2);">
      <ul style="list-style: square; padding-left: 20px; color: var(--muted); font-size: 13px; line-height: 1.8;">
        <li><strong style="color:var(--text)">Multi-Variable GMM Cluster Fitting:</strong> 3-component Gaussian Mixture Model trained on S&amp;P 500, VIX, US 10Y Yield, USD/KRW FX, and Yield Curve Spread.</li>
        <li><strong style="color:var(--text)">Fast VIX/Market Shock Override:</strong> Zero-lag BEAR signal triggering on sudden VIX spike (&gt; 25.0 or 15% 1-day jump).</li>
        <li><strong style="color:var(--text)">Dynamic Sharpe Scaling:</strong> Base weights dynamically adjusted using rolling Sharpe ratio exponential multiplier.</li>
        <li><strong style="color:var(--text)">Kelly Optimization &amp; HRP:</strong> 37-Strategy Ensemble scores mapped to expected returns with maximum allocation constraints per regime.</li>
      </ul>
    </div>
  </div>

  <!-- ══ Scenario Simulator Tab Panel ══ -->
  <div class="tab-panel" id="panel-scenario">
    <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 20px; margin-bottom: 20px;">
      <h3 style="color: var(--accent); margin-top:0; font-size: 1.25rem;"><i class="fas fa-sliders-h"></i> 대화형 거시경제 &amp; 섹터 경기 시나리오 시뮬레이터</h3>
      <p style="color: var(--muted); font-size: 0.9rem;">섹터 경기 전망 및 거시 지표 슬라이더를 조작하면 시나리오 조건부 수혜/타격 예측 종목이 실시간 계산됩니다.</p>
      
      <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr)); gap: 20px; margin-top: 15px;">
        <!-- Sector Outlook Sliders -->
        <div style="background: var(--surface2); border: 1px solid var(--border); padding: 15px; border-radius: 8px;">
          <h4 style="color: var(--accent); margin-top:0; border-bottom: 1px solid var(--border); padding-bottom: 5px; margin-bottom: 12px;">🏢 섹터별 경기 전망</h4>
          <div style="margin-bottom: 12px;">
            <label style="display:flex; justify-content:space-between; color:var(--text); font-size:0.85rem;">
              <span>반도체 / IT</span><span id="val-semi" style="color:var(--blue); font-weight:bold;">0.0</span>
            </label>
            <input type="range" id="scen-semi" min="-1" max="1" step="0.1" value="0" style="width:100%" oninput="updateScenarioSim()">
          </div>
          <div style="margin-bottom: 12px;">
            <label style="display:flex; justify-content:space-between; color:var(--text); font-size:0.85rem;">
              <span>자동차 / 이차전지</span><span id="val-auto" style="color:var(--blue); font-weight:bold;">0.0</span>
            </label>
            <input type="range" id="scen-auto" min="-1" max="1" step="0.1" value="0" style="width:100%" oninput="updateScenarioSim()">
          </div>
          <div style="margin-bottom: 12px;">
            <label style="display:flex; justify-content:space-between; color:var(--text); font-size:0.85rem;">
              <span>에너지 / 화학 / 철강</span><span id="val-energy" style="color:var(--blue); font-weight:bold;">0.0</span>
            </label>
            <input type="range" id="scen-energy" min="-1" max="1" step="0.1" value="0" style="width:100%" oninput="updateScenarioSim()">
          </div>
          <div style="margin-bottom: 12px;">
            <label style="display:flex; justify-content:space-between; color:var(--text); font-size:0.85rem;">
              <span>금융 / 은행 / 증권</span><span id="val-fin" style="color:var(--blue); font-weight:bold;">0.0</span>
            </label>
            <input type="range" id="scen-fin" min="-1" max="1" step="0.1" value="0" style="width:100%" oninput="updateScenarioSim()">
          </div>
          <div style="margin-bottom: 12px;">
            <label style="display:flex; justify-content:space-between; color:var(--text); font-size:0.85rem;">
              <span>식음료 / 필수소비재</span><span id="val-staples" style="color:var(--blue); font-weight:bold;">0.0</span>
            </label>
            <input type="range" id="scen-staples" min="-1" max="1" step="0.1" value="0" style="width:100%" oninput="updateScenarioSim()">
          </div>
        </div>

        <!-- Macro Indicator Sliders -->
        <div style="background: var(--surface2); border: 1px solid var(--border); padding: 15px; border-radius: 8px;">
          <h4 style="color: var(--red); margin-top:0; border-bottom: 1px solid var(--border); padding-bottom: 5px; margin-bottom: 12px;">🌐 거시경제(Macro) 지표 변동</h4>
          <div style="margin-bottom: 12px;">
            <label style="display:flex; justify-content:space-between; color:var(--text); font-size:0.85rem;">
              <span>원/달러 환율 변동 (%)</span><span id="val-fx" style="color:var(--red); font-weight:bold;">0.0%</span>
            </label>
            <input type="range" id="scen-fx" min="-15" max="15" step="0.5" value="0" style="width:100%" oninput="updateScenarioSim()">
          </div>
          <div style="margin-bottom: 12px;">
            <label style="display:flex; justify-content:space-between; color:var(--text); font-size:0.85rem;">
              <span>유가 WTI 변동 (%)</span><span id="val-wti" style="color:var(--red); font-weight:bold;">0.0%</span>
            </label>
            <input type="range" id="scen-wti" min="-30" max="30" step="1" value="0" style="width:100%" oninput="updateScenarioSim()">
          </div>
          <div style="margin-bottom: 12px;">
            <label style="display:flex; justify-content:space-between; color:var(--text); font-size:0.85rem;">
              <span>미국 10년물 국채 금리 (%)</span><span id="val-rate" style="color:var(--red); font-weight:bold;">4.0%</span>
            </label>
            <input type="range" id="scen-rate" min="2.0" max="6.0" step="0.1" value="4.0" style="width:100%" oninput="updateScenarioSim()">
          </div>
          <div style="margin-bottom: 12px;">
            <label style="display:flex; justify-content:space-between; color:var(--text); font-size:0.85rem;">
              <span>VIX 공포지수 변동 (%)</span><span id="val-vix" style="color:var(--red); font-weight:bold;">0.0%</span>
            </label>
            <input type="range" id="scen-vix" min="-40" max="60" step="2" value="0" style="width:100%" oninput="updateScenarioSim()">
          </div>

          <div style="margin-top: 15px; display: flex; gap: 10px; flex-wrap: wrap;">
            <button onclick="applyPresetScenario('semicon_boom')" style="background:#2563eb; color:#fff; border:none; padding:6px 12px; border-radius:4px; font-size:0.8rem; cursor:pointer;">🚀 반도체 호황</button>
            <button onclick="applyPresetScenario('stagflation')" style="background:#e11d48; color:#fff; border:none; padding:6px 12px; border-radius:4px; font-size:0.8rem; cursor:pointer;">⚠️ 스태그플레이션</button>
            <button onclick="resetScenarioSliders()" style="background:#475569; color:#fff; border:none; padding:6px 12px; border-radius:4px; font-size:0.8rem; cursor:pointer;">🔄 초기화</button>
          </div>
        </div>
      </div>
    </div>

    <!-- Scenario Market Filter Bar & Table -->
    <div class="filter-bar" id="filter-scenario" style="margin-bottom: 15px;">
      <button class="filter-btn active" onclick="filterScenarioMarket(this,'all')">전체 (TOP 30)</button>
      {scenario_mkt_btns_html}
    </div>

    <div class="table-wrap">
      <table class="data-table" id="table-scenario-results">
        <thead>
          <tr>
            <th>순위</th>
            <th>시장</th>
            <th>종목코드</th>
            <th>종목명</th>
            <th>섹터</th>
            <th>기본 점수</th>
            <th>시뮬레이션 점수</th>
            <th>변동폭</th>
            <th>수혜 / 타격 판단 근거 (Impact Rationale)</th>
          </tr>
        </thead>
        <tbody id="tbody-scenario-sim">
          <!-- Populated by JS -->
        </tbody>
      </table>
    </div>
  </div>

  <!-- ══ Pipeline Run History & Comparison Tab Panel ══ -->
  <div class="tab-panel" id="panel-history">
    {history_html}
  </div>
</div>

<!-- ══════════════════════════════════════════════════════ -->
<!-- Row 2: 개별 전략 상세 탭                               -->
<!-- ══════════════════════════════════════════════════════ -->
"""


def render_row2_body(
    *,
    _b_btns: Callable[..., str],
    accruals_panels: str,
    arm_panels: str,
    card_panels: str,
    crossasset_panels: str,
    darkpool_panels: str,
    dualcorrection_panels: str,
    event_panels: str,
    flow_panels: str,
    gammasqueeze_panels: str,
    gnn_panels: str,
    ifs_panels: str,
    indexrebalance_panels: str,
    insider_panels: str,
    iv_panels: str,
    lag_panels: str,
    latr_panels: str,
    leader_rows_html: str,
    lstm_panels: str,
    microstructure_panels: str,
    mq_panels: str,
    neutralized_panels: str,
    overnightgap_panels: str,
    rangeexpansion_panels: str,
    reg_tabs_content: str,
    reg_tabs_nav: str,
    reversal_panels: str,
    rim_panels: str,
    sector_panels: str,
    sentiment_panels: str,
    shortsqueeze_panels: str,
    stat_arb_banner: str,
    stat_arb_rows_html: str,
    supplychain_panels: str,
    surge_tabs_content: str,
    surge_tabs_nav: str,
    tonedrift_panels: str,
    trendeff_panels: str,
    valueup_panels: str,
    vcp_ml_tabs_content: str,
    vcp_ml_tabs_nav: str,
    vcp_panels: str,
    voltarget_panels: str,
) -> str:
    """Render Row 2 individual strategy tabs and panels."""
    return f"""<div class="row2-wrapper">
<div class="strategy-tabs-label">📊 개별 전략 상세 (Individual Strategies)</div>

<nav class="tabs">
  <button class="tab active" onclick="switchTab(this,'regression')">1. Regression</button>
  <button class="tab" onclick="switchTab(this,'surge')">2. Surge</button>
  <button class="tab" onclick="switchTab(this,'leadlag')">3. Lead-Lag</button>
  <button class="tab" onclick="switchTab(this,'vcp')">4. VCP Rule</button>
  <button class="tab" onclick="switchTab(this,'vcpml')">5. VCP ML</button>
  <button class="tab" onclick="switchTab(this,'lstm')">6. Strict LSTM</button>
  <button class="tab" onclick="switchTab(this,'stat-arb')">7. Stat-Arb</button>
  <button class="tab" onclick="switchTab(this,'sector')">8. Sector Rotation</button>
  <button class="tab" onclick="switchTab(this,'rim')">9. RIM Valuation</button>
  <button class="tab" onclick="switchTab(this,'event')">10. Event-Driven</button>
  <button class="tab" onclick="switchTab(this,'mq')">11. MQ Factor</button>
  <button class="tab" onclick="switchTab(this,'iv')">12. Options IV Skew</button>
  <button class="tab" onclick="switchTab(this,'flow')">13. Order Flow</button>
  <button class="tab" onclick="switchTab(this,'reversal')">14. ST Reversal</button>
  <button class="tab" onclick="switchTab(this,'arm')">15. ARM Factor</button>
  <button class="tab" onclick="switchTab(this,'card')">16. CARD Factor</button>
  <button class="tab" onclick="switchTab(this,'latr')">17. LATR Factor</button>
  <button class="tab" onclick="switchTab(this,'ifs')">18. 외인/투신 수급</button>
  <button class="tab" onclick="switchTab(this,'supplychain')">19. Supply Chain</button>
  <button class="tab" onclick="switchTab(this,'sentiment')">20. NLP Sentiment</button>
  <button class="tab" onclick="switchTab(this,'neutralized')">21. Factor Neutralized</button>
  <button class="tab" onclick="switchTab(this,'voltarget')">22. Vol Targeting</button>
  <button class="tab" onclick="switchTab(this,'microstructure')">23. Microstructure</button>
  <button class="tab" onclick="switchTab(this,'accruals')">24. Accruals Quality</button>
  <button class="tab" onclick="switchTab(this,'shortsqueeze')">25. Short Squeeze</button>
  <button class="tab" onclick="switchTab(this,'valueup')">26. Value-Up Yield</button>
  <button class="tab" onclick="switchTab(this,'trendeff')">27. Trend Efficiency</button>
  <button class="tab" onclick="switchTab(this,'gammasqueeze')">28. Gamma Squeeze</button>
  <button class="tab" onclick="switchTab(this,'insider')">29. Insider Buying</button>
  <button class="tab" onclick="switchTab(this,'darkpool')">30. Darkpool &amp; HFT</button>
  <button class="tab" onclick="switchTab(this,'tonedrift')">31. Tone Drift</button>
  <button class="tab" onclick="switchTab(this,'crossasset')">32. Cross-Asset</button>
  <button class="tab" onclick="switchTab(this,'gnn')">33. Supply Chain GNN</button>
  <button class="tab" onclick="switchTab(this,'rangeexpansion')">34. Range Expansion</button>
  <button class="tab" onclick="switchTab(this,'dualcorrection')">35. Dual Correction</button>
  <button class="tab" onclick="switchTab(this,'indexrebalance')">36. Index Rebalance</button>
  <button class="tab" onclick="switchTab(this,'overnightgap')">37. Overnight Gap</button>
</nav>

<div class="content row2-content" style="padding: 24px 32px;">
  <!-- ══ 1. Regression Tab ══ -->
  <div class="tab-panel active" id="panel-regression">
    <div class="hz-tabs">{reg_tabs_nav}</div>
    {reg_tabs_content}
  </div>

  <!-- ══ 2. Surge Tab ══ -->
  <div class="tab-panel" id="panel-surge">
    <div class="hz-tabs">{surge_tabs_nav}</div>
    {surge_tabs_content}
  </div>

  <!-- ══ 3. Lead-Lag Tab ══ -->
  <div class="tab-panel" id="panel-leadlag">
    <div class="filter-bar" id="filter-leadlag">
      {_b_btns('leadlag')}
    </div>
    <div id="leadlag-panels">
    {lag_panels}
    </div>
    <div class="section-title">📊 오늘 상승한 Leader 종목 (Top 10)</div>
    <div class="market-panel">
      <div class="table-wrap">
        <table>
          <thead><tr><th>순위</th><th>종목코드</th><th>종목명</th><th>수익률</th></tr></thead>
          <tbody>{leader_rows_html if leader_rows_html else '<tr><td colspan="4" class="empty">데이터 없음</td></tr>'}</tbody>
        </table>
      </div>
    </div>
  </div>

  <!-- ══ 4. VCP Pattern (Rule) Tab ══ -->
  <div class="tab-panel" id="panel-vcp">
    <div class="filter-bar" id="filter-vcp">
      {_b_btns('vcp')}
    </div>
    <div id="vcp-panels">
    {vcp_panels}
    </div>
  </div>

  <!-- ══ 5. VCP ML Tab ══ -->
  <div class="tab-panel" id="panel-vcpml">
    <div class="hz-tabs">{vcp_ml_tabs_nav}</div>
    {vcp_ml_tabs_content}
  </div>

  <!-- ══ 6. Strict LSTM Tab ══ -->
  <div class="tab-panel" id="panel-lstm">
    <div class="filter-bar" id="filter-lstm">
      {_b_btns('lstm')}
    </div>
    <div id="lstm-panels">
    {lstm_panels}
    </div>
  </div>

  <!-- ══ Stat-Arb Tab ══ -->
  <div class="tab-panel" id="panel-stat-arb">
    <div class="section-title">⚖️ Cointegrated Stat-Arb Pairs &amp; Mean-Reversion Signals (Strategy 7)</div>
    {stat_arb_banner}
    <div class="market-panel">
      <div class="table-wrap">
        <table>
          <thead><tr>
            <th>페어 (Pair)</th><th>Z-Score</th><th>상관계수 (Correlation)</th><th>헤지비율 (Beta)</th><th>매매 신호 (Signal)</th>
          </tr></thead>
          <tbody>{stat_arb_rows_html if stat_arb_rows_html else '<tr><td colspan="5" class="empty">조건을 만족하는 공적분 페어가 없습니다</td></tr>'}</tbody>
        </table>
      </div>
    </div>
  </div>

  <!-- ══ Sector Rotation Tab ══ -->
  <div class="tab-panel" id="panel-sector">
    <div class="filter-bar" id="filter-sector">
      {_b_btns('sector')}
    </div>
    <div id="sector-panels">
    {sector_panels}
    </div>
  </div>

  <!-- ══ RIM Valuation Tab ══ -->
  <div class="tab-panel" id="panel-rim">
    <div class="filter-bar" id="filter-rim">
      {_b_btns('rim')}
    </div>
    <div id="rim-panels">
    {rim_panels}
    </div>
  </div>

  <!-- ══ Event-Driven Tab ══ -->
  <div class="tab-panel" id="panel-event">
    <div class="filter-bar" id="filter-event">
      {_b_btns('event')}
    </div>
    <div id="event-panels">
    {event_panels}
    </div>
  </div>

  <!-- ══ MQ Factor Tab ══ -->
  <div class="tab-panel" id="panel-mq">
    <div class="filter-bar" id="filter-mq">
      {_b_btns('mq')}
    </div>
    <div id="mq-panels">
    {mq_panels}
    </div>
  </div>

  <!-- ══ IV Skew Tab ══ -->
  <div class="tab-panel" id="panel-iv">
    <div class="filter-bar" id="filter-iv">
      {_b_btns('iv')}
    </div>
    <div id="iv-panels">
    {iv_panels}
    </div>
  </div>

  <!-- ══ Order Flow Tab ══ -->
  <div class="tab-panel" id="panel-flow">
    <div class="filter-bar" id="filter-flow">
      {_b_btns('flow')}
    </div>
    <div id="flow-panels">
    {flow_panels}
    </div>
  </div>

  <!-- ══ Short-Term Reversal Tab ══ -->
  <div class="tab-panel" id="panel-reversal">
    <div class="filter-bar" id="filter-reversal">
      {_b_btns('reversal')}
    </div>
    <div id="reversal-panels">
    {reversal_panels}
    </div>
  </div>

  <!-- ══ ARM Factor Tab ══ -->
  <div class="tab-panel" id="panel-arm">
    <div class="filter-bar" id="filter-arm">
      {_b_btns('arm')}
    </div>
    <div id="arm-panels">
    {arm_panels}
    </div>
  </div>

  <!-- ══ CARD Factor Tab ══ -->
  <div class="tab-panel" id="panel-card">
    <div class="filter-bar" id="filter-card">
      {_b_btns('card')}
    </div>
    <div id="card-panels">
    {card_panels}
    </div>
  </div>

  <!-- ══ LATR Factor Tab ══ -->
  <div class="tab-panel" id="panel-latr">
    <div class="filter-bar" id="filter-latr">
      {_b_btns('latr')}
    </div>
    <div id="latr-panels">
    {latr_panels}
    </div>
  </div>

  <!-- ══ Inst & Foreign Sector Tab ══ -->
  <div class="tab-panel" id="panel-ifs">
    <div class="filter-bar" id="filter-ifs">
      {_b_btns('ifs')}
    </div>
    <div id="ifs-panels">
    {ifs_panels}
    </div>
  </div>

  <!-- ══ Supply Chain Tab ══ -->
  <div class="tab-panel" id="panel-supplychain">
    <div class="filter-bar" id="filter-supplychain">
      {_b_btns('supplychain')}
    </div>
    <div id="supplychain-panels">
    {supplychain_panels}
    </div>
  </div>

  <!-- ══ NLP Sentiment Tab ══ -->
  <div class="tab-panel" id="panel-sentiment">
    <div class="filter-bar" id="filter-sentiment">
      {_b_btns('sentiment')}
    </div>
    <div id="sentiment-panels">
    {sentiment_panels}
    </div>
  </div>

  <!-- ══ Factor Neutralized Tab ══ -->
  <div class="tab-panel" id="panel-neutralized">
    <div class="filter-bar" id="filter-neutralized">
      {_b_btns('neutralized')}
    </div>
    <div id="neutralized-panels">
    {neutralized_panels}
    </div>
  </div>

  <!-- ══ Vol Targeting Tab ══ -->
  <div class="tab-panel" id="panel-voltarget">
    <div class="filter-bar" id="filter-voltarget">
      {_b_btns('voltarget')}
    </div>
    <div id="voltarget-panels">
    {voltarget_panels}
    </div>
  </div>

  <!-- ══ Microstructure Tab ══ -->
  <div class="tab-panel" id="panel-microstructure">
    <div class="filter-bar" id="filter-microstructure">
      {_b_btns('microstructure')}
    </div>
    <div id="microstructure-panels">
    {microstructure_panels}
    </div>
  </div>

  <!-- ══ Accruals Quality Tab ══ -->
  <div class="tab-panel" id="panel-accruals">
    <div class="filter-bar" id="filter-accruals">
      {_b_btns('accruals')}
    </div>
    <div id="accruals-panels">
    {accruals_panels}
    </div>
  </div>

  <!-- ══ Short Squeeze Tab ══ -->
  <div class="tab-panel" id="panel-shortsqueeze">
    <div class="filter-bar" id="filter-shortsqueeze">
      {_b_btns('shortsqueeze')}
    </div>
    <div id="shortsqueeze-panels">
    {shortsqueeze_panels}
    </div>
  </div>

  <!-- ══ Value-Up Yield Tab ══ -->
  <div class="tab-panel" id="panel-valueup">
    <div class="filter-bar" id="filter-valueup">
      {_b_btns('valueup')}
    </div>
    <div id="valueup-panels">
    {valueup_panels}
    </div>
  </div>

  <!-- ══ Trend Efficiency Tab ══ -->
  <div class="tab-panel" id="panel-trendeff">
    <div class="filter-bar" id="filter-trendeff">
      {_b_btns('trendeff')}
    </div>
    <div id="trendeff-panels">
    {trendeff_panels}
    </div>
  </div>

  <!-- ══ Gamma Squeeze Tab ══ -->
  <div class="tab-panel" id="panel-gammasqueeze">
    <div class="filter-bar" id="filter-gammasqueeze">
      {_b_btns('gammasqueeze')}
    </div>
    <div id="gammasqueeze-panels">
    {gammasqueeze_panels}
    </div>
  </div>

  <!-- ══ Insider Buying Tab ══ -->
  <div class="tab-panel" id="panel-insider">
    <div class="filter-bar" id="filter-insider">
      {_b_btns('insider')}
    </div>
    <div id="insider-panels">
    {insider_panels}
    </div>
  </div>

  <!-- ══ Darkpool & HFT Tab ══ -->
  <div class="tab-panel" id="panel-darkpool">
    <div class="filter-bar" id="filter-darkpool">
      {_b_btns('darkpool')}
    </div>
    <div id="darkpool-panels">
    {darkpool_panels}
    </div>
  </div>

  <!-- ══ 31. Earnings Tone Drift Tab ══ -->
  <div class="tab-panel" id="panel-tonedrift">
    <div class="filter-bar" id="filter-tonedrift">
      {_b_btns('tonedrift')}
    </div>
    <div id="tonedrift-panels">
    {tonedrift_panels}
    </div>
  </div>

  <!-- ══ 32. Cross-Asset Spillover Tab ══ -->
  <div class="tab-panel" id="panel-crossasset">
    <div class="filter-bar" id="filter-crossasset">
      {_b_btns('crossasset')}
    </div>
    <div id="crossasset-panels">
    {crossasset_panels}
    </div>
  </div>

  <!-- ══ 33. Supply Chain GNN Tab ══ -->
  <div class="tab-panel" id="panel-gnn">
    <div class="filter-bar" id="filter-gnn">
      {_b_btns('gnn')}
    </div>
    <div id="gnn-panels">
    {gnn_panels}
    </div>
  </div>

  <!-- ══ 34. Range Expansion Breakout Tab ══ -->
  <div class="tab-panel" id="panel-rangeexpansion">
    <div class="filter-bar" id="filter-rangeexpansion">
      {_b_btns('rangeexpansion')}
    </div>
    <div id="rangeexpansion-panels">
    {rangeexpansion_panels}
    </div>
  </div>

  <!-- ══ 35. Dual Correction Tab ══ -->
  <div class="tab-panel" id="panel-dualcorrection">
    <div class="filter-bar" id="filter-dualcorrection">
      {_b_btns('dualcorrection')}
    </div>
    <div id="dualcorrection-panels">
    {dualcorrection_panels}
    </div>
  </div>

  <!-- ══ 36. Index Rebalance Tab ══ -->
  <div class="tab-panel" id="panel-indexrebalance">
    <div class="filter-bar" id="filter-indexrebalance">
      {_b_btns('indexrebalance')}
    </div>
    <div id="indexrebalance-panels">
    {indexrebalance_panels}
    </div>
  </div>

  <!-- ══ 37. Overnight Gap Reversal Tab ══ -->
  <div class="tab-panel" id="panel-overnightgap">
    <div class="filter-bar" id="filter-overnightgap">
      {_b_btns('overnightgap')}
    </div>
    <div id="overnightgap-panels">
    {overnightgap_panels}
    </div>
  </div>

</div><!-- end .content -->
</div><!-- end .row2-wrapper -->"""


def render_bottom_body(*, mobile_bottom_nav_html: str, strategy_hub_html: str) -> str:
    """Render Strategy Hub, mobile bottom nav, toast container and FAB."""
    return f"""<!-- Strategy Hub & Mobile Bottom Nav Component Insertion -->
{strategy_hub_html}
{mobile_bottom_nav_html}

<!-- Global Toast Container -->
<div id="toast-container"></div>

<!-- Back to Top FAB -->
<button id="btn-back-to-top" onclick="window.scrollTo({{top: 0, behavior: 'smooth'}})" title="맨 위로 이동">▲</button>

"""
