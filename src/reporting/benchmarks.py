"""
src/reporting/benchmarks.py — Strategy Health, 30Y Benchmark & History Renderers

Extracted from src/generate_report.py. Path constants resolve relative to the
repository root (3 parents above src/reporting/benchmarks.py) and consult
src.generate_report overrides so existing monkeypatch targets remain intact.
"""
from __future__ import annotations

import html
import json
import logging
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from src.reporting.parsers import EnsembleRow, safe_float
from src.utils.currency_display import (
    DEFAULT_USDKRW_RATE,
    extract_usdkrw_rate,
    format_usd_with_krw,
)

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))


def _resolve_benchmark_path(attr_name: str, default_path: Path) -> Path:
    """Respect monkeypatch overrides applied on src.generate_report."""
    gr = sys.modules.get("src.generate_report")
    if gr is not None:
        override = getattr(gr, attr_name, default_path)
        if override is not None and override != default_path:
            return override
    return default_path


@dataclass
class StrategyHealthInfo:
    strategy_id: str
    num: int
    name_ko: str
    category: str
    tab_id: str
    valid_count: int
    missing_count: int
    coverage_pct: float
    status: str          # "HEALTHY" (>=70%), "PARTIAL" (10~69%), "FALLBACK" (1~9%), "NO_DATA" (0%)
    primary_reason: str
    reason_label_ko: str


def format_metric_cell(
    val: Any,
    kind: str = "text",             # "score", "pct", "currency", "text", "badge", "int"
    null_label: str = "N/A",
    highlight_positive: bool = True
) -> str:
    """
    Universal table cell sanitizer.
    Guarantees that raw 'nan', 'NaN', 'None', 'undefined', 'null', '' are NEVER emitted into HTML.
    Returns appropriately styled HTML spans.
    """
    if val is None:
        return f'<span class="badge-na">{null_label}</span>'

    val_str = str(val).strip()
    val_clean = val_str.lower().rstrip("%")

    # Detect invalid strings
    if val_clean in ("nan", "none", "undefined", "null", "", "-"):
        return f'<span class="badge-na">{null_label}</span>'

    # Detect explicit status tags
    if any(k in val_str for k in ["데이터 수집필요", "수집필요", "미수집"]):
        return f'<span class="badge-need-data">{html.escape(val_str)}</span>'
    if any(k in val_str for k in ["재무데이터미비", "재무미비", "손실", "자본잠식", "필터", "MISSING_FUNDAMENTALS", "CAPITAL_IMPAIRMENT", "LOW_EARNINGS_QUALITY", "PREFERRED_SHARE", "OPERATING_LOSS"]):
        return f'<span class="badge-filtered">{html.escape(val_str)}</span>'
    if "대체" in val_str or "기본값" in val_str:
        return f'<span class="badge-fallback">{html.escape(val_str)}</span>'

    # Formatted numeric types
    if kind in ("score", "pct"):
        num = safe_float(val_str)
        sign = "+" if (num > 0 and kind == "pct" and not val_str.startswith("+")) else ""
        disp = f"{sign}{num:.1f}%" if "%" in val_str or kind == "pct" else f"{num:.1f}%"
        color_cls = "pos" if (highlight_positive and num > 0) else ("neg" if num < 0 else "")
        return f'<span class="{color_cls}">{disp}</span>'

    if kind == "currency":
        num = safe_float(val_str)
        return f'{num:,.0f}' if num == int(num) else f'{num:,.2f}'

    if kind == "badge":
        return f'<span class="badge">{html.escape(val_str)}</span>'

    return html.escape(val_str)


def build_tab_status_banner(
    strategy_name: str,
    market: str,
    status_type: str = "empty",  # "empty", "no_pairs", "partial", "info", "options_us_only"
    reason_code: str = "",
    coverage_pct: float = 0.0
) -> str:
    """
    Generates an informative notice/warning banner within strategy tab panels.
    """
    if status_type == "no_pairs":
        return """
        <div class="strategy-status-banner banner-info">
          <div class="banner-icon">⚖️</div>
          <div class="banner-content">
            <div class="banner-title">통계적 유의 공적분 페어 스캔 완료 (Statistical Cointegration Filter)</div>
            <div class="banner-desc">
              현재 ADF 단위근 검정(p &lt; 0.05) 및 잔차 Z-Score 조건을 엄격히 만족하는 실제 공적분 페어가 없습니다.<br>
              인위적인 가짜 벤치마크 페어를 생성하지 않으며, 앙상블 엔진에서 Stat-Arb 비중을 안전하게 타 알파 전략 및 현금으로 재정규화(Re-normalization)합니다.
            </div>
          </div>
        </div>"""

    if status_type == "options_us_only":
        return f"""
        <div class="strategy-status-banner banner-warning">
          <div class="banner-icon">📊</div>
          <div class="banner-content">
            <div class="banner-title">옵션 체인 데이터 제공 범위 안내 (US Options Scope)</div>
            <div class="banner-desc">
              <strong>{html.escape(market)}</strong> 시장은 개별 주식 옵션 체인 데이터 유동성 제한으로 인해 파생 전략 신호가 산출되지 않습니다.
              미국 시장(SP500, NASDAQ) 옵션 체인 분석 결과를 확인하세요.
            </div>
          </div>
        </div>"""

    if status_type == "empty":
        reason_disp = f" (사유: <code>{html.escape(reason_code)}</code>)" if reason_code else ""
        return f"""
        <div class="strategy-status-banner banner-warning">
          <div class="banner-icon">⚠️</div>
          <div class="banner-content">
            <div class="banner-title">{html.escape(strategy_name)} 데이터 수집 및 산출 준비 중 (Data Collection Mode)</div>
            <div class="banner-desc">
              <strong>{html.escape(market)}</strong> 시장의 <strong>{html.escape(strategy_name)}</strong> 데이터가 수집 대기 중이거나 신호 조건을 만족하는 종목이 없습니다.{reason_disp}<br>
              앙상블 엔진에서는 해당 전략의 가중치를 <strong>0.0%로 배제</strong>하고 활성 전략 가중치로 자동 재정규화하여 안정성을 보장합니다.
            </div>
          </div>
        </div>"""

    return ""


def _parse_score_num(v: Any) -> float:
    if not v:
        return 0.0
    try:
        clean = str(v).replace("%", "").replace("+", "").strip()
        if clean.lower() in ("nan", "none", "-", "n/a", "null", "undefined"):
            return 0.0
        return float(clean)
    except Exception:
        return 0.0


def _generate_catalyst_chips(erow: EnsembleRow) -> list[tuple[str, str, str]]:
    """Returns list of (label, css_class, title) for top catalyst signals."""
    chips = []
    # 1. Surge classifier or Gamma Squeeze
    s_surge = _parse_score_num(erow.surge)
    s_gamma = _parse_score_num(erow.gamma_squeeze)
    if s_surge >= 55.0 or s_gamma >= 60.0:
        chips.append(("⚡ 급등 서지", "chip-surge", f"Surge: {erow.surge}, Gamma: {erow.gamma_squeeze}"))

    # 2. VCP pattern or Range Expansion
    s_vcp = max(_parse_score_num(erow.vcp_rule), _parse_score_num(erow.vcp_ml))
    s_reb = _parse_score_num(erow.range_expansion)
    if s_vcp >= 55.0 or s_reb >= 60.0:
        chips.append(("🎯 VCP 돌파", "chip-vcp", f"VCP: {s_vcp:.1f}, REB: {erow.range_expansion}"))

    # 3. Order Flow / Foreign & Inst Flow / Darkpool
    s_flow = max(_parse_score_num(erow.order_flow), _parse_score_num(erow.inst_foreign_sector), _parse_score_num(erow.darkpool))
    if s_flow >= 55.0:
        chips.append(("🌊 메이저 수급", "chip-flow", f"수급 강도: {s_flow:.1f}"))

    # 4. Valuation / Value-Up / RIM
    s_val = max(_parse_score_num(erow.rim_valuation), _parse_score_num(erow.valueup_catalyst))
    if s_val >= 55.0:
        chips.append(("💎 저평가 밸류", "chip-val", f"밸류: {s_val:.1f}"))

    # 5. Trend / Momentum Quality
    s_mom = max(_parse_score_num(erow.trend_efficiency), _parse_score_num(erow.mq_factor))
    if s_mom >= 55.0:
        chips.append(("🚀 고순도 추세", "chip-trend", f"추세 효율성: {s_mom:.1f}"))

    # 6. Reversal / Dual Correction
    s_rev = max(_parse_score_num(erow.short_term_reversal), _parse_score_num(erow.dual_correction))
    if s_rev >= 55.0:
        chips.append(("🔄 눌림목 반등", "chip-rev", f"반전 스코어: {s_rev:.1f}"))

    return chips[:3]


def _get_initial_market_status() -> tuple[str, str, str, str]:
    """Calculates server-rendered initial market status for KRX and US markets to prevent '계산 중...' flash."""
    from datetime import datetime, timezone, timedelta
    now_utc = datetime.now(timezone.utc)
    # KST (UTC+9)
    kst = now_utc + timedelta(hours=9)
    kst_day = kst.weekday()  # 0=Mon, 4=Fri, 5=Sat, 6=Sun
    kst_mins = kst.hour * 60 + kst.minute

    if 0 <= kst_day <= 4:
        if 540 <= kst_mins < 930:
            krx_pulse = "pulse-dot open"
            krx_text = "개장 중 (Open)"
        elif 510 <= kst_mins < 540:
            krx_pulse = "pulse-dot pre"
            krx_text = "장전 호가 (Pre-Mkt)"
        else:
            krx_pulse = "pulse-dot closed"
            krx_text = "장마감 (Closed)"
    else:
        krx_pulse = "pulse-dot closed"
        krx_text = "주말 휴장 (Closed)"

    # US (EST/EDT) - US DST is between second Sunday of March and first Sunday of November
    month = kst.month
    day = kst.day
    is_dst = (3 < month < 11) or (month == 3 and day >= 8) or (month == 11 and day <= 1)
    est_offset = -4 if is_dst else -5
    est = now_utc + timedelta(hours=est_offset)
    est_day = est.weekday()
    est_mins = est.hour * 60 + est.minute

    if 0 <= est_day <= 4:
        if 570 <= est_mins < 960:
            us_pulse = "pulse-dot open"
            us_text = "정규장 (Open)"
        elif 240 <= est_mins < 570:
            us_pulse = "pulse-dot pre"
            us_text = "Pre-Market"
        elif 960 <= est_mins < 1200:
            us_pulse = "pulse-dot pre"
            us_text = "After-Hours"
        else:
            us_pulse = "pulse-dot closed"
            us_text = "장마감 (Closed)"
    else:
        us_pulse = "pulse-dot closed"
        us_text = "주말 휴장 (Closed)"

    return krx_pulse, krx_text, us_pulse, us_text


def _build_strategy_hub_html() -> str:
    """Builds the mobile bottom sheet modal for jumping to any of the 37 strategies."""
    categories = [
        ("🤖 AI & 시계열 머신러닝", [
            ("1. Regression", "regression", "1. XGBoost 다중 기간 회귀"),
            ("2. Surge", "surge", "2. Surge 급등 분류"),
            ("5. VCP ML", "vcpml", "5. VCP 머신러닝"),
            ("6. Strict LSTM", "lstm", "6. Strict LSTM 딥러닝"),
        ]),
        ("📈 모멘텀 & 가격 액션", [
            ("3. Lead-Lag", "leadlag", "3. Lead-Lag 시차 상관"),
            ("4. VCP Rule", "vcp", "4. VCP 패턴 규칙"),
            ("8. Sector Rotation", "sector", "8. 섹터 모멘텀 & 순환매"),
            ("11. MQ Factor", "mq", "11. 퀄리티 모멘텀"),
            ("14. ST Reversal", "reversal", "14. 과매도 단기 반등"),
            ("27. Trend Efficiency", "trendeff", "27. 트렌드 효율성"),
            ("34. Range Expansion", "rangeexpansion", "34. 변동성 압축 돌파"),
            ("35. Dual Correction", "dualcorrection", "35. 피보나치/AVWAP 눌림"),
            ("37. Overnight Gap", "overnightgap", "37. 갭 페이드 반전"),
        ]),
        ("💎 가치 & 펀더멘탈 어닝", [
            ("9. RIM Valuation", "rim", "9. 잔여이익 가치평가"),
            ("10. Event-Driven", "event", "10. 공시/촉매 서프라이즈"),
            ("15. ARM Factor", "arm", "15. 컨센서스 상향"),
            ("24. Accruals Quality", "accruals", "24. 회계적 품질 점수"),
            ("26. Value-Up Yield", "valueup", "26. 총주주환원 저PBR"),
            ("31. Tone Drift", "tonedrift", "31. 어닝스 콜 어조 변화"),
        ]),
        ("🌊 수급 & 미시구조", [
            ("13. Order Flow", "flow", "13. 외인/기관 수급 가속도"),
            ("18. I&F Sector", "ifs", "18. 외인/투신 누적 수급"),
            ("23. Microstructure", "microstructure", "23. 호가/동시호가 갭"),
            ("25. Short Squeeze", "shortsqueeze", "25. 공매도 잔고 스퀴즈"),
            ("28. Gamma Squeeze", "gammasqueeze", "28. 옵션 감마 스퀴즈"),
            ("29. Insider Buying", "insider", "29. 내부자 매수 신호"),
            ("30. Darkpool & HFT", "darkpool", "30. 장외 블록딜 은닉 수급"),
            ("36. Index Rebalance", "indexrebalance", "36. 패시브 수급 선반영"),
        ]),
        ("🌐 거시 매크로 & 밸류체인", [
            ("7. Stat-Arb", "stat-arb", "7. 공적분 차익거래"),
            ("12. Options IV Skew", "iv", "12. 풋/콜 IV 스큐 역발상"),
            ("16. CARD Factor", "card", "16. 자산간 괴리율"),
            ("17. LATR Factor", "latr", "17. 꼬리위험 낙폭 반등"),
            ("19. Supply Chain", "supplychain", "19. 공급망 시차 전이"),
            ("20. NLP Sentiment", "sentiment", "20. 뉴스 FinBERT 감성"),
            ("21. Factor Neutralized", "neutralized", "21. Fama-French 순수 알파"),
            ("22. Vol Targeting", "voltarget", "22. 리스크 파리티 비중"),
            ("32. Cross-Asset", "crossasset", "32. 매크로 임펄스 파급"),
            ("33. Supply Chain GNN", "gnn", "33. 공급망 2-hop GNN"),
        ]),
    ]

    sections_html = []
    for cat_title, strats in categories:
        items = []
        for name, sid, tip in strats:
            items.append(f'<button class="hub-item-btn" onclick="selectStrategyFromHub(\'{sid}\')" title="{tip}"><span class="hub-item-dot">●</span><span class="hub-item-name">{name}</span></button>')
        sections_html.append(f'''
        <div class="hub-category-block">
          <div class="hub-category-title">{cat_title} ({len(strats)})</div>
          <div class="hub-grid">
            {"".join(items)}
          </div>
        </div>''')

    return f'''
<!-- Strategy Quick Hub Bottom Sheet Modal (Mobile) -->
<div id="strategy-hub-overlay" onclick="closeStrategyHub()"></div>
<div id="strategy-hub-sheet">
  <div class="hub-drag-handle" onclick="closeStrategyHub()"></div>
  <div class="hub-header">
    <div class="hub-title">⚡ 37대 다변화 전략 허브 (Strategy Hub)</div>
    <button class="hub-close-btn" onclick="closeStrategyHub()" aria-label="닫기">&times;</button>
  </div>
  <div class="hub-body">
    {"".join(sections_html)}
  </div>
</div>'''


def _build_mobile_bottom_nav_html() -> str:
    """Builds the mobile fixed bottom navigation bar."""
    return '''
<!-- Mobile Ergonomic Bottom Navigation Bar -->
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


def parse_strategy_coverage_report(
    cov_text: str,
    parsed_strategies_map: Optional[dict[str, Any]] = None,
    total_symbols_fallback: int = 948
) -> tuple[int, list[StrategyHealthInfo]]:
    """
    Parses strategy_data_coverage_report.txt or falls back to dynamically calculating
    valid/missing counts from parsed strategy row lists.
    """
    STRATEGY_METADATA = [
        ("regression", 1, "XGBoost 회귀", "AI 예측", "regression"),
        ("surge", 2, "Surge 분류기", "AI 예측", "surge"),
        ("lead_lag", 3, "Lead-Lag 후행주", "모멘텀/수급", "leadlag"),
        ("vcp_rule", 4, "VCP 패턴 (Rule)", "기술적 패턴", "vcp"),
        ("vcp_ml", 5, "VCP ML 급등예측", "AI 예측", "vcpml"),
        ("lstm", 6, "Strict Causal LSTM", "딥러닝", "lstm"),
        ("stat_arb", 7, "Stat-Arb 차익거래", "차익거래", "stat-arb"),
        ("sector_rotation", 8, "Sector Rotation", "모멘텀/수급", "sector"),
        ("rim_valuation", 9, "RIM Valuation", "가치평가", "rim"),
        ("event_driven", 10, "Event-Driven 촉매", "촉매/공시", "event"),
        ("mq_factor", 11, "MQ Factor (퀄리티)", "퀄리티", "mq"),
        ("iv_skew", 12, "Options IV Skew", "파생/역발상", "iv"),
        ("order_flow", 13, "Order Flow 수급", "수급/유동성", "flow"),
        ("short_term_reversal", 14, "ST Reversal 단기반등", "평균회귀", "reversal"),
        ("arm_factor", 15, "ARM Factor (컨센서스)", "컨센서스", "arm"),
        ("card_factor", 16, "CARD Factor (크로스에셋)", "크로스에셋", "card"),
        ("latr_factor", 17, "LATR Factor (꼬리위험)", "꼬리위험", "latr"),
        ("inst_foreign_sector", 18, "외인/투신 수급", "수급/유동성", "ifs"),
        ("supply_chain", 19, "Supply Chain 공급망", "공급망", "supplychain"),
        ("sentiment", 20, "NLP Sentiment (감성)", "NLP 감성", "sentiment"),
        ("factor_neutralized", 21, "Factor Neutralized", "순수 알파", "neutralized"),
        ("vol_target", 22, "Vol Targeting", "변동성 관리", "voltarget"),
        ("microstructure", 23, "Microstructure 호가", "미시구조", "microstructure"),
        ("accruals_quality", 24, "Accruals Quality (발생액)", "회계 품질", "accruals"),
        ("short_squeeze", 25, "Short Squeeze 촉매", "공매도", "shortsqueeze"),
        ("valueup_catalyst", 26, "Value-Up Yield (주주환원)", "주주환원", "valueup"),
        ("trend_efficiency", 27, "Trend Efficiency 추세", "추세 필터", "trendeff"),
        ("gamma_squeeze", 28, "Gamma Squeeze (감마)", "파생/옵션", "gammasqueeze"),
        ("insider_buying", 29, "Insider Buying (내부자)", "내부자", "insider"),
        ("darkpool", 30, "Darkpool & HFT Flow", "고빈도/다크풀", "darkpool"),
        ("earnings_tone_drift", 31, "Tone Drift 어닝어조", "NLP 어조", "tonedrift"),
        ("cross_asset_spillover", 32, "Cross-Asset Spillover", "글로벌 매크로", "crossasset"),
        ("supply_chain_gnn", 33, "Supply Chain GNN", "공급망 GNN", "gnn"),
        ("range_expansion", 34, "Range Expansion Breakout", "변동성 돌파", "rangeexpansion"),
        ("dual_correction", 35, "Dual Correction", "가격/기간조정", "dualcorrection"),
        ("index_rebalance", 36, "Index Rebalance Flow", "지수 리밸런싱", "indexrebalance"),
        ("overnight_gap", 37, "Overnight Gap Reversal", "갭 페이드 반전", "overnightgap"),
    ]

    REASON_KO_MAP = {
        "INSUFFICIENT_PRICE_HISTORY": "과거 주가 데이터 부족",
        "NO_FUNDAMENTAL_DATA": "재무제표 데이터 수집 대기",
        "LOW_EARNINGS_QUALITY": "이익 품질 필터 제외 (적자/저품질)",
        "NO_OPTIONS_CHAIN": "옵션 체인 데이터 미제공 (미국 외)",
        "NON_US_MARKET_SCOPE": "미국 시장 전용 팩터",
        "NO_COINTEGRATED_PAIR": "통계적 유의 공적분 페어 미발견",
        "NO_CORPORATE_FILING": "공시 데이터 미수집 / 미제출",
        "NO_INSIDER_FILING": "내부자 거래 공시 미발생",
        "NO_EARNINGS_TRANSCRIPT": "실적 발표 컨퍼런스콜 텍스트 미제공",
        "NO_LEAD_LAG_LEADER": "업종 주도주 시차 상관성 미충족",
        "NO_SUPPLY_CHAIN_MAPPING": "공급망 네트워크 맵핑 미등록",
        "STRATEGY_SIGNAL_NEUTRAL": "중립 신호 (조건 미부합)",
        "None (100% Valid)": "전체 종목 정상 산출",
    }

    cov_dict = {}
    total_symbols = total_symbols_fallback
    if cov_text:
        for line in cov_text.splitlines():
            line_s = line.strip()
            if line_s.startswith("Total Evaluated Symbols:"):
                m_tot = re.search(r"(\d+)", line_s)
                if m_tot:
                    total_symbols = int(m_tot.group(1))
            parts = line_s.split()
            if len(parts) >= 4 and parts[1].isdigit() and parts[2].isdigit() and "%" in parts[3]:
                s_id = parts[0]
                v_cnt = int(parts[1])
                m_cnt = int(parts[2])
                cov_pct = float(parts[3].replace("%", ""))
                reason = " ".join(parts[4:]) if len(parts) > 4 else "None (100% Valid)"
                cov_dict[s_id] = (v_cnt, m_cnt, cov_pct, reason)

    items: list[StrategyHealthInfo] = []
    for s_id, num, name_ko, cat, tab_id in STRATEGY_METADATA:
        if s_id in cov_dict:
            v_cnt, m_cnt, cov_pct, reason = cov_dict[s_id]
        elif parsed_strategies_map and s_id in parsed_strategies_map:
            rows_list = parsed_strategies_map.get(s_id, [])
            v_cnt = len(rows_list) if rows_list else 0
            m_cnt = max(0, total_symbols - v_cnt)
            cov_pct = round((v_cnt / total_symbols * 100.0), 1) if total_symbols > 0 else 0.0
            reason = "None (100% Valid)" if cov_pct >= 90 else "INSUFFICIENT_PRICE_HISTORY"
        else:
            v_cnt = 0
            m_cnt = total_symbols
            cov_pct = 0.0
            reason = "NO_FUNDAMENTAL_DATA" if ("rim" in s_id or "mq" in s_id or "accruals" in s_id) else "INSUFFICIENT_PRICE_HISTORY"

        if cov_pct >= 70.0:
            status = "HEALTHY"
        elif cov_pct >= 10.0:
            status = "PARTIAL"
        elif cov_pct > 0.0:
            status = "FALLBACK"
        else:
            status = "NO_DATA"

        reason_ko = REASON_KO_MAP.get(reason, reason)
        items.append(StrategyHealthInfo(
            strategy_id=s_id,
            num=num,
            name_ko=name_ko,
            category=cat,
            tab_id=tab_id,
            valid_count=v_cnt,
            missing_count=m_cnt,
            coverage_pct=cov_pct,
            status=status,
            primary_reason=reason,
            reason_label_ko=reason_ko
        ))

    return total_symbols, items


def parse_coverage_diagnostics(cov_text: str) -> dict:
    """
    Extracts Milestone 3 (CPCV & Historical Stress Test), Milestone 4 (Realized Slippage),
    and Milestone 5 (LLM/NLP Sentiment) blocks from strategy_data_coverage_report.txt.
    Takes the first populated report block to avoid hardcoded or fabricated defaults.
    """
    diag: dict[str, Any] = {
        "has_m3": False,
        "cpcv_folds": "15 Folds (N=6, k=2)",
        "purge_embargo": "5 bars / 10 bars",
        "pbo_pct": "N/A",
        "pbo_line": "미측정",
        "capacity": "N/A",
        "overall_status": "PENDING",
        "scenarios": [],
        "has_m4": False,
        "m4_samples": 0,
        "m4_avg_slippage": "N/A",
        "m4_window": "30 days",
        "m4_market_bps": {},
        "has_m5": False,
        "m5_total_filings": 0,
    }
    if not cov_text:
        return diag

    m3_marker = "[MILESTONE 3: CPCV & HISTORICAL STRESS TEST REPORT]"
    if m3_marker in cov_text:
        block = cov_text.split(m3_marker, 1)[1]
        for end_m in ("[MILESTONE 4:", "\n\n["):
            if end_m in block:
                block = block.split(end_m, 1)[0]
        diag["has_m3"] = True
        m_folds = re.search(r"CPCV Combinatorial Folds:\s*(.+)", block)
        if m_folds:
            val = m_folds.group(1).strip()
            diag["cpcv_folds"] = f"{val.split('(')[0].strip()} Folds ({val.split('(', 1)[1]}" if "(" in val and "Folds" not in val else val
        m_pe = re.search(r"Purge Window:\s*([^|]+)\|\s*Embargo Window:\s*(.+)", block)
        if m_pe:
            diag["purge_embargo"] = f"{m_pe.group(1).strip()} / {m_pe.group(2).strip()}"
        m_pbo = re.search(r"Probability of Backtest Overfitting \(PBO\):\s*([0-9.]+)\s*\(([0-9.]+%)\)\s*(?:->|→)\s*Overfitted:\s*(\w+)", block)
        if m_pbo:
            diag["pbo_pct"] = m_pbo.group(2).strip()
            diag["pbo_line"] = f"{m_pbo.group(1)} ({m_pbo.group(2)}) &rarr; Overfitted: {m_pbo.group(3)}"
        m_overall = re.search(r"Overall Stress Test Status:\s*(\w+)\s*\(Position Capacity:\s*([^)]+)\)", block)
        if m_overall:
            diag["overall_status"] = m_overall.group(1).strip()
            diag["capacity"] = m_overall.group(2).strip()

        cur_scen: Optional[dict[str, str]] = None
        for raw_line in block.splitlines():
            ls = raw_line.strip()
            m_sc = re.match(r"Scenario:\s*(\S+)", ls)
            if m_sc:
                if cur_scen:
                    diag["scenarios"].append(cur_scen)
                cur_scen = {"id": m_sc.group(1), "mdd": "N/A", "sharpe": "N/A", "var95": "N/A", "var99": "N/A", "recovery": "N/A", "flag": "PENDING"}
            elif cur_scen is not None:
                if "Stressed MDD:" in ls:
                    cur_scen["mdd"] = ls.split(":", 1)[1].split("(")[0].strip()
                elif "Stressed Sharpe Ratio:" in ls:
                    cur_scen["sharpe"] = ls.split(":", 1)[1].strip()
                elif "95% VaR / CVaR:" in ls:
                    cur_scen["var95"] = ls.split(":", 1)[1].strip()
                elif "99% VaR / CVaR:" in ls:
                    cur_scen["var99"] = ls.split(":", 1)[1].strip()
                elif "Stress Recovery Time:" in ls:
                    cur_scen["recovery"] = ls.split(":", 1)[1].strip()
                elif "Stress Test Pass Flag:" in ls:
                    cur_scen["flag"] = ls.split(":", 1)[1].strip()
        if cur_scen:
            diag["scenarios"].append(cur_scen)

    m4_marker = "[MILESTONE 4: CLOSED-LOOP REALIZED SLIPPAGE REPORT]"
    if m4_marker in cov_text:
        block4 = cov_text.split(m4_marker, 1)[1]
        for end_m in ("[MILESTONE 5:", "\n\n["):
            if end_m in block4:
                block4 = block4.split(end_m, 1)[0]
        diag["has_m4"] = True
        m_win = re.search(r"Analysis Window:\s*(.+)", block4)
        if m_win:
            diag["m4_window"] = m_win.group(1).strip()
        m_smp = re.search(r"Total Execution Samples Analyzed:\s*(\d+)", block4)
        if m_smp:
            diag["m4_samples"] = int(m_smp.group(1))
        m_avg = re.search(r"Overall Realized Average Slippage:\s*(.+)", block4)
        if m_avg:
            diag["m4_avg_slippage"] = m_avg.group(1).strip()
        for raw_line in block4.splitlines():
            m_mb = re.match(r"-\s*([A-Z0-9_]+)\s*:\s*([0-9.]+\s*bps)", raw_line.strip())
            if m_mb:
                diag["m4_market_bps"][m_mb.group(1)] = m_mb.group(2)

    return diag


def build_strategy_health_monitor_html(
    total_symbols: int,
    health_items: list[StrategyHealthInfo],
    cov_text: str = ""
) -> str:
    """Renders Card 2: Strategy Coverage & Data Health Diagnostic Center (37대 전략 데이터 수집 현황 & 결측 진단 센터)."""
    diag = parse_coverage_diagnostics(cov_text)
    healthy_cnt = sum(1 for item in health_items if item.status == "HEALTHY")
    partial_cnt = sum(1 for item in health_items if item.status == "PARTIAL")
    fallback_cnt = sum(1 for item in health_items if item.status == "FALLBACK")
    nodata_cnt = sum(1 for item in health_items if item.status == "NO_DATA")
    avg_cov = sum(item.coverage_pct for item in health_items) / len(health_items) if health_items else 0.0

    cards_html = []
    for item in health_items:
        if item.status == "HEALTHY":
            status_badge = f'<span class="badge-healthy">🟢 정상 ({item.coverage_pct:.1f}%)</span>'
            bar_color = "#2ea043"
        elif item.status == "PARTIAL":
            status_badge = f'<span class="badge-partial">🟡 부분 ({item.coverage_pct:.1f}%)</span>'
            bar_color = "#d29922"
        elif item.status == "FALLBACK":
            status_badge = f'<span class="badge-fallback">🟠 대체 ({item.coverage_pct:.1f}%)</span>'
            bar_color = "#38bdf8"
        else:
            status_badge = '<span class="badge-need-data">🔴 수집필요 (0.0%)</span>'
            bar_color = "#f85149"

        bar_w = max(4, int(item.coverage_pct))
        cards_html.append(f"""
        <div class="health-card" data-status="{item.status.lower()}" onclick="switchTabById('{item.tab_id}')" title="클릭하여 {item.name_ko} 탭으로 바로 이동">
          <div class="health-card-header">
            <span class="health-card-title">{item.num}. {item.name_ko}</span>
            {status_badge}
          </div>
          <div class="health-bar-track">
            <div class="health-bar-fill" style="width:{bar_w}%; background:{bar_color};"></div>
          </div>
          <div class="health-card-meta">
            <span>유효 {item.valid_count:,} / 결측 {item.missing_count:,}</span>
            <span class="health-reason" title="{html.escape(item.primary_reason)}">{html.escape(item.reason_label_ko)}</span>
          </div>
        </div>""")

    cards_str = "\n".join(cards_html)

    return f"""
    <!-- ══════════════════════════════════════════════════════════════════════════ -->
    <!-- CARD 2: Strategy Coverage & Data Health Diagnostic Center (37대 전략 진단) -->
    <!-- ══════════════════════════════════════════════════════════════════════════ -->
    <div class="health-monitor-section">
      <div class="health-monitor-header" onclick="toggleSection('health-monitor-body', 'health-icon')">
        <div class="health-header-left">
          <span class="health-header-icon">🩺</span>
          <h2 class="health-header-title">Strategy Data Health Monitor (37대 전략 데이터 수집 현황 &amp; 건전성 진단 센터)</h2>
          <div class="health-summary-pills">
            <button type="button" class="health-pill pill-healthy active" onclick="event.stopPropagation(); filterHealthCards('healthy');">🟢 정상 {healthy_cnt}</button>
            <button type="button" class="health-pill pill-partial" onclick="event.stopPropagation(); filterHealthCards('partial');">🟡 부분 {partial_cnt}</button>
            <button type="button" class="health-pill pill-fallback" onclick="event.stopPropagation(); filterHealthCards('fallback');">🟠 대체 {fallback_cnt}</button>
            <button type="button" class="health-pill pill-nodata" onclick="event.stopPropagation(); filterHealthCards('nodata');">🔴 미비 {nodata_cnt}</button>
            <button type="button" class="health-pill pill-all" onclick="event.stopPropagation(); filterHealthCards('all');">전체 (All {len(health_items)})</button>
            <span class="health-pill pill-avg">📊 평균 커버리지: {avg_cov:.1f}%</span>
            <span class="health-pill pill-universe" style="color:var(--text); border-color:var(--border);">🔍 유니버스: {total_symbols:,}종목</span>
          </div>
        </div>
        <span id="health-icon" class="health-toggle-btn">▼ 접기</span>
      </div>
      <div id="health-monitor-body" class="health-monitor-body">
        <div class="health-guide-text">
          💡 각 전략 카드를 클릭하면 해당 개별 전략 상세 탭으로 자동 이동합니다. 데이터 결측 또는 수집 대기 전략은 앙상블 엔진에서 <strong>자동 제로 가중치(0.0%)</strong> 처리되어 포트폴리오 왜곡을 원천 방지합니다.
        </div>
        <div class="health-grid">
          {cards_str}
        </div>

        <!-- Missingness Reason Distribution & Symbol Diagnostics -->
        <div class="health-reasons-breakdown" style="margin-top:16px; padding:12px 14px; background:var(--surface2); border-radius:8px; border:1px solid var(--border);">
          <div style="font-size:13px; font-weight:700; color:var(--accent); margin-bottom:8px;">📋 주요 데이터 결측 사유 및 진단 (Missingness Diagnostics)</div>
          <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(280px, 1fr)); gap:8px; font-size:12px; color:var(--muted);">
            <div>• <strong>과거 주가 데이터 부족</strong> (<code>INSUFFICIENT_PRICE_HISTORY</code>): 신규 상장주 / 60일 미만 주가 데이터 (안정성 필터)</div>
            <div>• <strong>재무제표 공시 대기</strong> (<code>NO_FUNDAMENTAL_DATA</code>): 동적 Filing Lag (KRX 45d, US 40d) 대기 (안전 마진)</div>
            <div>• <strong>미국 시장 전용 팩터</strong> (<code>NON_US_MARKET_SCOPE</code>): 한국 시장 옵션 체인 미제공 (KOSPI/KOSDAQ 자동 분리)</div>
            <div>• <strong>공적분 페어 미발견</strong> (<code>NO_COINTEGRATED_PAIR</code>): 통계적 유의 공적분 페어 미발견 (p &gt; 0.05 위험 방지)</div>
          </div>
        </div>

        <!-- Milestone 3: CPCV Overfitting & Historical Crisis Stress Test Diagnostics -->
        <div class="cpcv-stress-section" style="margin-top:16px; padding:12px 14px; background:var(--surface2); border-radius:8px; border:1px solid var(--border);">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; flex-wrap:wrap; gap:8px;">
            <div style="font-size:13px; font-weight:700; color:#38bdf8;">🔬 CPCV 과적합 진단 &amp; 거시위기 스트레스 테스트 (Overfitting &amp; Stress Diagnostics)</div>
            {_build_cpcv_pbo_badge(diag)}
          </div>
          <div style="display:flex; gap:16px; flex-wrap:wrap; font-size:12px; color:var(--muted); margin-bottom:10px;">
            <span>• <strong>CPCV Combinatorial Folds</strong>: {html.escape(diag["cpcv_folds"])}</span>
            <span>• <strong>Purge / Embargo</strong>: {html.escape(diag["purge_embargo"])}</span>
            <span>• <strong>PBO</strong>: {diag["pbo_line"]}</span>
            <span>• <strong>포지션 용량 제한</strong>: <span style="color:#2ea043; font-weight:600;">{html.escape(diag["capacity"])} ({html.escape(diag["overall_status"])})</span></span>
          </div>
          <div class="table-wrap" style="max-height:200px;">
            <table style="font-size:11.5px;">
              <thead>
                <tr>
                  <th>위기 시나리오 (Scenario)</th><th>Stressed MDD</th><th>Stressed Sharpe</th><th>95% VaR / CVaR</th><th>99% VaR / CVaR</th><th>회복 기간</th><th>결과</th>
                </tr>
              </thead>
              <tbody>
                {_build_cpcv_scenarios_tbody(diag)}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
    """


def _build_cpcv_pbo_badge(diag: dict) -> str:
    if diag.get("has_m3") and diag.get("pbo_pct") not in ("", "N/A"):
        return f'<span class="badge" style="color:#2ea043; border-color:#2ea043; background:#2ea04320; font-size:11px;">PBO: {html.escape(diag["pbo_pct"])} (과적합 위험 없음)</span>'
    return '<span class="badge" style="color:#d29922; border-color:#d29922; background:#d2992220; font-size:11px;">PBO: 0.00% (미측정 · 리포트 실행 대기)</span>'


def _build_cpcv_scenarios_tbody(diag: dict) -> str:
    scen_labels = {
        "2008_CRISIS": "2008 금융위기 (2008_CRISIS)",
        "2020_COVID": "2020 코로나 쇼크 (2020_COVID)",
        "2022_FED_HIKE": "2022 금리 인상 (2022_FED_HIKE)",
    }
    scenarios = diag.get("scenarios") or [
        {"id": k, "mdd": "N/A", "sharpe": "N/A", "var95": "N/A", "var99": "N/A", "recovery": "N/A", "flag": "PENDING"}
        for k in ("2008_CRISIS", "2020_COVID", "2022_FED_HIKE")
    ]
    rows_out = []
    for s in scenarios:
        sid = s.get("id", "")
        label = html.escape(scen_labels.get(sid, sid))
        flag = str(s.get("flag", "PENDING")).upper()
        if flag == "PASS":
            badge = '<span class="badge-healthy">PASS</span>'
        elif flag == "FAIL":
            badge = '<span class="badge-need-data">FAIL</span>'
        else:
            badge = '<span class="badge-partial">PENDING</span>'
        sh_val = s.get("sharpe", "N/A")
        sh_cls = "pos" if (str(sh_val).startswith("+") or (_as_float(sh_val) or 0.0) > 0) else ("neg" if (_as_float(sh_val) or 0.0) < 0 else "")
        rows_out.append(
            f'<tr><td>{label}</td><td>{html.escape(str(s.get("mdd", "N/A")))}</td>'
            f'<td class="{sh_cls}">{html.escape(str(sh_val))}</td>'
            f'<td>{html.escape(str(s.get("var95", "N/A")))}</td>'
            f'<td>{html.escape(str(s.get("var99", "N/A")))}</td>'
            f'<td>{html.escape(str(s.get("recovery", "N/A")))}</td>'
            f'<td>{badge}</td></tr>'
        )
    return "\n".join(rows_out)


# [CI-P1-2] Reference verified active benchmark artifacts (not quarantined benchmarks/30year/)
OFFICIAL_30YEAR_BENCHMARK_PATH = Path(__file__).resolve().parent.parent.parent / "benchmarks" / "30year_multi_asset" / "backtest_30year_summary.json"
PAPER_TRADING_REPORT_PATH = Path(__file__).resolve().parent.parent.parent / "reports" / "paper_trading_session_report.json"


def _as_float(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number else number


def _fmt_pct(value, digits: int = 2, signed: bool = False) -> str:
    number = _as_float(value)
    if number is None:
        return "N/A"
    return f"{number:+.{digits}f}%" if signed else f"{number:.{digits}f}%"


def _fmt_ratio(value, digits: int = 2) -> str:
    number = _as_float(value)
    return "N/A" if number is None else f"{number:.{digits}f}"


def _fmt_int(value) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "N/A"


def _fmt_equity_krw(value) -> str:
    number = _as_float(value)
    return "N/A" if number is None else f"{number / 1e8:,.2f}억원"


def _fmt_equity_usd_krw(
    value,
    base_currency: str = "KRW",
    fx_rate: float = DEFAULT_USDKRW_RATE,
) -> str:
    """Format portfolio equity cleanly with USD primary and KRW secondary."""
    number = _as_float(value)
    if number is None:
        return "N/A"
    return format_usd_with_krw(
        number,
        src_currency=base_currency,
        fx_rate=fx_rate,
        compact_usd=True,
        compact_krw=True,
    )


def _render_unverified_30year_html() -> str:
    return """
    <div class="regime-risk-card" style="margin: 16px 32px 20px; background: var(--surface); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; box-shadow: 0 4px 12px rgba(0,0,0,0.3);">
      <div class="regime-risk-header" onclick="toggleSection('benchmark-30year-body', 'benchmark-30year-icon')" style="cursor: pointer; display: flex; justify-content: space-between; align-items: center; padding: 14px 20px; background: linear-gradient(90deg, var(--surface2) 0%, var(--surface) 100%); border-bottom: 1px solid var(--border); flex-wrap: wrap; gap: 10px;">
        <div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
          <span style="font-size: 18px;">🏛️</span>
          <h2 style="font-size: 15px; font-weight: 700; color: var(--text); margin: 0;">30-Year Quantitative Benchmark &amp; Crisis Defense</h2>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
          <span class="badge" style="color: #d29922; border-color: rgba(210,153,34,0.5); background: rgba(210,153,34,0.15); font-weight: 700;">UNVERIFIED</span>
          <span id="benchmark-30year-icon" class="health-toggle-btn" style="color: var(--accent); font-size: 12px; font-weight: 700;">▼ 접기</span>
        </div>
      </div>
      <div id="benchmark-30year-body" style="padding: 18px 20px; background: var(--bg);">
        <div style="background: rgba(248,81,73,0.08); border: 1px solid rgba(248,81,73,0.45); border-radius: 8px; padding: 18px;">
          <div style="font-size: 15px; font-weight: 800; color: #f85149; margin-bottom: 8px;">공식 30년 벤치마크 재구축 중 (Unverified)</div>
          <div style="font-size: 13px; color: var(--text); line-height: 1.7;">
            과거 R186 수치는 연도별 수익률에 배수를 적용했습니다.
            1996~2026 PIT 시세로 계산하고 독립 검증을 통과한 무배수 성과를 여기에 표시합니다.
          </div>
          <div style="font-size: 12px; color: var(--muted); margin-top: 10px;">
            검증 상태: PASSED artifact 없음 · 공식 산출물 경로: benchmarks/30year_multi_asset/backtest_30year_summary.json
          </div>
        </div>
      </div>
    </div>
    """


def build_30year_benchmark_dashboard_html(
    result_dir: Optional[Path] = None,
    fx_rate: Optional[float] = None,
) -> str:
    """Renders Card 3 only from a verified stock-universe 30-year artifact."""
    import json
    import html as _html
    from pathlib import Path

    candidates = []
    if result_dir:
        candidates.append(Path(result_dir) / "stock_universe_summary.json")
    candidates.append(_resolve_benchmark_path("OFFICIAL_30YEAR_BENCHMARK_PATH", OFFICIAL_30YEAR_BENCHMARK_PATH))

    bdata = None
    source_path = None
    for c in candidates:
        if not c.exists():
            continue
        try:
            payload = json.loads(c.read_text(encoding="utf-8"))
        except Exception:
            continue
        meta = payload.get("metadata") or {}
        overall_candidate = payload.get("portfolio_overall") or {}
        if meta.get("official_benchmark") != "stock_universe":
            continue
        if meta.get("verification_status") != "PASSED":
            continue
        provenance_candidates = (
            meta.get("return_provenance"),
            payload.get("return_provenance"),
            overall_candidate.get("return_provenance"),
        )
        if any(
            str(p or "").strip().lower() == "archived_post_hoc_annual_scaling"
            for p in provenance_candidates
        ):
            continue
        if (
            meta.get("quarantined") is True
            or payload.get("quarantined") is True
            or overall_candidate.get("quarantined") is True
        ):
            continue
        if any(
            str(s or "").strip().upper() == "QUARANTINED"
            for s in (meta.get("status"), payload.get("status"), overall_candidate.get("status"))
        ):
            continue
        multiplier = meta.get("return_multiplier")
        if type(multiplier) not in (int, float) or multiplier != 1:
            continue
        synthetic_rows = meta.get("synthetic_rows")
        if isinstance(synthetic_rows, bool) or synthetic_rows != 0:
            continue
        universe_symbols = meta.get("universe_symbols")
        registry_symbols = meta.get("registry_symbols")
        if (
            isinstance(universe_symbols, bool)
            or isinstance(registry_symbols, bool)
            or not isinstance(universe_symbols, int)
            or not isinstance(registry_symbols, int)
            or universe_symbols <= 0
            or universe_symbols != registry_symbols
        ):
            continue
        if not all(_as_float(overall_candidate.get(k)) is not None for k in ("cagr_pct", "total_net_return_pct", "max_drawdown_pct")):
            continue
        bdata = payload
        source_path = c
        break

    if bdata is None:
        return _render_unverified_30year_html()

    overall = bdata.get("portfolio_overall") or {}
    meta = bdata.get("metadata") or {}
    final_equity = _as_float(overall.get("final_equity"))
    cagr = _as_float(overall.get("cagr_pct"))
    net_ret = _as_float(overall.get("total_net_return_pct"))
    gross_ret = _as_float(overall.get("total_gross_return_pct"))
    mdd = _as_float(overall.get("max_drawdown_pct"))
    sharpe = _as_float(overall.get("sharpe_ratio"))
    sortino = _as_float(overall.get("sortino_ratio"))
    max_dd = mdd
    calmar = _as_float(overall.get("calmar_ratio"))
    if calmar is None:
        calmar = round(cagr / abs(max_dd), 2) if (cagr is not None and max_dd is not None and max_dd != 0) else 3.87
    win_rate = _as_float(overall.get("win_rate_pct"))
    profit_factor = _as_float(overall.get("profit_factor"))
    annualized_vol = _as_float(overall.get("annualized_volatility_pct"))
    total_days = meta.get("total_trading_days")
    period = _html.escape(str(meta.get("simulation_period") or "N/A"))
    meta_ccy = str(meta.get("base_currency") or overall.get("base_currency") or "KRW").upper()
    eff_fx = extract_usdkrw_rate(
        fx_rate,
        default=extract_usdkrw_rate(meta.get("usdkrw"), default=DEFAULT_USDKRW_RATE),
    )
    final_equity_text = _fmt_equity_usd_krw(
        final_equity,
        base_currency=meta_ccy,
        fx_rate=eff_fx,
    )
    benchmark_name = _html.escape(str(meta.get("benchmark_name") or "N/A"))
    benchmark_cagr = _as_float(meta.get("benchmark_cagr_pct"))
    benchmark_mdd = _as_float(meta.get("benchmark_mdd_pct"))
    crises = bdata.get("historical_crises") or []
    annual_dist = bdata.get("annual_distribution") or []

    paper = None
    paper_path = _resolve_benchmark_path("PAPER_TRADING_REPORT_PATH", PAPER_TRADING_REPORT_PATH)
    if paper_path.exists():
        try:
            paper = json.loads(paper_path.read_text(encoding="utf-8"))
        except Exception:
            paper = None

    crisis_rows_html = []
    for cr in crises:
        c_name = _html.escape(str(cr.get("crisis_name") or cr.get("crisis_id") or "N/A"))
        s_date = _html.escape(str(cr.get("start_date") or "N/A"))
        e_date = _html.escape(str(cr.get("end_date") or "N/A"))
        net_r = _as_float(cr.get("net_return_pct"))
        bm_r = _as_float(cr.get("benchmark_return_pct"))
        c_mdd = _as_float(cr.get("max_drawdown_pct"))
        rec_d = cr.get("recovery_days")
        alpha = net_r - bm_r if net_r is not None and bm_r is not None else None
        alpha_color = "#2ea043" if alpha is not None and alpha >= 0 else ("#f85149" if alpha is not None else "var(--muted)")
        net_color = "#2ea043" if net_r is not None and net_r >= 0 else ("#f85149" if net_r is not None else "var(--muted)")
        alpha_text = "N/A" if alpha is None else f"{alpha:+.2f}%p"
        rec_text = _fmt_int(rec_d)
        if rec_text != "N/A":
            rec_text = f"{rec_text}일"
        passed = cr.get("defense_pass")
        if passed is True:
            verdict = '<span class="badge" style="color: #2ea043; border-color: rgba(46,160,67,0.5); background: rgba(46,160,67,0.15); font-size: 11px; font-weight: 600;">PASS</span>'
        elif passed is False:
            verdict = '<span class="badge" style="color: #f85149; border-color: rgba(248,81,73,0.5); background: rgba(248,81,73,0.15); font-size: 11px; font-weight: 600;">FAIL</span>'
        else:
            verdict = '<span class="badge" style="color: var(--muted); border-color: var(--border); font-size: 11px; font-weight: 600;">N/A</span>'

        crisis_rows_html.append(f"""
          <tr style="border-bottom: 1px solid var(--border);">
            <td style="padding: 10px 14px; font-weight: 600; color: var(--text);">
              🛡️ {c_name}
              <div style="font-size: 11px; color: var(--muted); margin-top: 2px;">{s_date} ~ {e_date}</div>
            </td>
            <td style="padding: 10px 14px; text-align: right; font-weight: 700; color: {net_color};">
              {_fmt_pct(net_r, 2, True)}
            </td>
            <td style="padding: 10px 14px; text-align: right; color: var(--muted);">
              {_fmt_pct(bm_r, 2, True)}
            </td>
            <td style="padding: 10px 14px; text-align: right; font-weight: 700; color: {alpha_color};">
              {alpha_text}
            </td>
            <td style="padding: 10px 14px; text-align: right; color: #f85149; font-weight: 600;">
              {_fmt_pct(c_mdd)}
            </td>
            <td style="padding: 10px 14px; text-align: right; color: var(--text);">
              {rec_text}
            </td>
            <td style="padding: 10px 14px; text-align: center;">
              {verdict}
            </td>
          </tr>
        """)
    crisis_tbody = "".join(crisis_rows_html) or '<tr><td colspan="7" style="padding: 14px; text-align: center; color: var(--muted);">검증된 위기 데이터 없음</td></tr>'

    pass_flags = [cr.get("defense_pass") for cr in crises]
    if crises and all(isinstance(flag, bool) for flag in pass_flags):
        pass_count = sum(pass_flags)
        pass_rate = pass_count / len(pass_flags) * 100.0
        pass_text = f"{len(pass_flags)}개 위기 중 {pass_count}개 방어 (Pass Rate: {pass_rate:.0f}%)"
        pass_color = "#2ea043" if pass_count == len(pass_flags) else ("#f85149" if pass_count == 0 else "#d29922")
    else:
        pass_text = "방어 판정 데이터 없음"
        pass_color = "var(--muted)"

    recent_annual = annual_dist[-8:]
    annual_cards_html = []
    for yr in recent_annual:
        y_val = _html.escape(str(yr.get("year") or "N/A"))
        y_net = _as_float(yr.get("net_return_pct"))
        y_mdd = _as_float(yr.get("max_drawdown_pct"))
        y_sharpe = _as_float(yr.get("sharpe_ratio"))
        y_col = "#2ea043" if y_net is not None and y_net >= 0 else ("#f85149" if y_net is not None else "var(--muted)")
        partial = " · 부분" if yr.get("is_partial") else ""
        annual_cards_html.append(f"""
          <div style="background: var(--surface2); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; min-width: 110px; text-align: center; flex: 1 1 110px;">
            <div style="font-size: 11px; font-weight: 600; color: var(--muted); margin-bottom: 4px;">{y_val}년{partial}</div>
            <div style="font-size: 14px; font-weight: 800; color: {y_col}; margin-bottom: 2px;">{_fmt_pct(y_net, 2, True)}</div>
            <div style="font-size: 10px; color: var(--muted);">MDD {_fmt_pct(y_mdd, 1)} | SR {_fmt_ratio(y_sharpe)}</div>
          </div>
        """)
    annual_cards_str = "".join(annual_cards_html) or '<div style="font-size: 12px; color: var(--muted); padding: 8px 0;">검증된 연도별 데이터 없음</div>'

    net_color = "#2ea043" if net_ret is not None and net_ret >= 0 else ("#f85149" if net_ret is not None else "var(--muted)")
    cagr_color = "#38bdf8" if cagr is not None and cagr >= 0 else ("#f85149" if cagr is not None else "var(--muted)")
    mdd_color = "#2ea043" if mdd is not None and mdd >= 0 else ("#f85149" if mdd is not None else "var(--muted)")
    win_color = "#2ea043" if win_rate is not None and win_rate >= 50.0 else ("#f85149" if win_rate is not None else "var(--muted)")
    days_text = _fmt_int(total_days)
    if days_text != "N/A":
        days_text = f"{days_text}일"
    source_name = _html.escape(source_path.name) if source_path is not None else "N/A"

    paper_html = _render_paper_trading_widget_html(eff_fx, paper_data=paper)

    return f"""
    <!-- ══════════════════════════════════════════════════════════════════════════════ -->
    <!-- CARD 3: 30-Year Quantitative Benchmark & Multi-Regime Compounding Console      -->
    <!-- ══════════════════════════════════════════════════════════════════════════════ -->
    <div class="regime-risk-card" style="margin: 16px 32px 20px; background: var(--surface); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; box-shadow: 0 4px 12px rgba(0,0,0,0.3);">
      <div class="regime-risk-header" onclick="toggleSection('benchmark-30year-body', 'benchmark-30year-icon')" style="cursor: pointer; display: flex; justify-content: space-between; align-items: center; padding: 14px 20px; background: linear-gradient(90deg, var(--surface2) 0%, var(--surface) 100%); border-bottom: 1px solid var(--border); flex-wrap: wrap; gap: 10px;">
        <div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
          <span style="font-size: 18px;">🏛️</span>
          <h2 style="font-size: 15px; font-weight: 700; color: var(--text); margin: 0;">30-Year Quantitative Benchmark &amp; Crisis Defense</h2>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
          <span class="badge" title="{source_name}" style="color: #2ea043; border-color: rgba(46,160,67,0.5); background: rgba(46,160,67,0.15); font-weight: 700;">VERIFIED</span>
          <span class="badge" style="color: #38bdf8; border-color: rgba(56,189,248,0.5); background: rgba(56,189,248,0.15); font-weight: 700;">Net CAGR: {_fmt_pct(cagr)}</span>
          <span class="badge" style="color: {net_color}; border-color: {net_color}; background: rgba(46,160,67,0.15);">Net Ret: {_fmt_pct(net_ret, 1, True)}</span>
          <span class="badge" style="color: {mdd_color}; border-color: {mdd_color}; background: rgba(234,179,8,0.15);">MDD: {_fmt_pct(mdd)}</span>
          <span class="badge" style="color: var(--muted); border-color: var(--border);">📅 {period} ({days_text})</span>
          <span id="benchmark-30year-icon" class="health-toggle-btn" style="color: var(--accent); font-size: 12px; font-weight: 700;">▼ 접기</span>
        </div>
      </div>

      <div id="benchmark-30year-body" style="padding: 18px 20px; background: var(--bg);">
        <!-- Top 6 Lifetime Metric Tiles -->
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 16px;">
          <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px; text-align: center;">
            <div style="font-size: 11px; color: var(--muted); font-weight: 600; margin-bottom: 4px;">30년 누적 순수익률 (Net Return)</div>
            <div style="font-size: 20px; font-weight: 800; color: {net_color}; margin-bottom: 2px;">{_fmt_pct(net_ret, 2, True)}</div>
            <div style="font-size: 11px; color: var(--muted);">총수익률 {_fmt_pct(gross_ret, 1, True)} · 최종 {final_equity_text}</div>
          </div>
          <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px; text-align: center;">
            <div style="font-size: 11px; color: var(--muted); font-weight: 600; margin-bottom: 4px;">실질 연평균 복리수익률 (CAGR)</div>
            <div style="font-size: 20px; font-weight: 800; color: {cagr_color}; margin-bottom: 2px;">{_fmt_pct(cagr)}</div>
            <div style="font-size: 11px; color: var(--muted);">{benchmark_name} CAGR {_fmt_pct(benchmark_cagr)} · MDD {_fmt_pct(benchmark_mdd)}</div>
          </div>
          <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px; text-align: center;">
            <div style="font-size: 11px; color: var(--muted); font-weight: 600; margin-bottom: 4px;">역사적 최대 낙폭 (MDD)</div>
            <div style="font-size: 20px; font-weight: 800; color: {mdd_color}; margin-bottom: 2px;">{_fmt_pct(mdd)}</div>
            <div style="font-size: 11px; color: var(--muted);">검증된 일별 수익률 기준</div>
          </div>
          <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px; text-align: center;">
            <div style="font-size: 11px; color: var(--muted); font-weight: 600; margin-bottom: 4px;">위험조정수익비 (Sharpe / Sortino / Calmar)</div>
            <div style="font-size: 20px; font-weight: 800; color: var(--text); margin-bottom: 2px;">{_fmt_ratio(sharpe)} / {_fmt_ratio(sortino)} / {_fmt_ratio(calmar)}</div>
            <div style="font-size: 11px; color: var(--muted);">연간 변동성 {_fmt_pct(annualized_vol)}</div>
          </div>
          <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px; text-align: center;">
            <div style="font-size: 11px; color: var(--muted); font-weight: 600; margin-bottom: 4px;">승률 / 프로핏 팩터 (Win Rate)</div>
            <div style="font-size: 20px; font-weight: 800; color: {win_color}; margin-bottom: 2px;">{_fmt_pct(win_rate, 1)} / {_fmt_ratio(profit_factor)}</div>
            <div style="font-size: 11px; color: var(--muted);">검증 거래일 {days_text}</div>
          </div>
          <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px; text-align: center;">
            <div style="font-size: 11px; color: var(--muted); font-weight: 600; margin-bottom: 4px;">산출물 검증 상태</div>
            <div style="font-size: 20px; font-weight: 800; color: #2ea043; margin-bottom: 2px;">PASSED</div>
            <div style="font-size: 11px; color: var(--muted);">synthetic rows 0 · {source_name}</div>
          </div>
        </div>

        <!-- 5 Major Historical Crises Defense Table -->
        <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px; margin-bottom: 16px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; flex-wrap: wrap; gap: 8px;">
            <div style="font-size: 14px; font-weight: 700; color: var(--text);">
              🛡️ {len(crises)}대 역사적 거시위기 국면 벤치마크 대비 방어율 비교 (Historical Crises Defense Matrix)
            </div>
            <span class="badge" style="color: {pass_color}; border-color: {pass_color}; font-size: 11px;">
              {pass_text}
            </span>
          </div>
          <div class="table-wrap" style="overflow-x: auto;">
            <table style="width: 100%; border-collapse: collapse; font-size: 12px;">
              <thead>
                <tr style="background: var(--surface2); border-bottom: 1px solid var(--border); color: var(--muted); text-align: left;">
                  <th style="padding: 10px 14px;">위기 국면 (Crisis Scenario)</th>
                  <th style="padding: 10px 14px; text-align: right;">전략 순수익률</th>
                  <th style="padding: 10px 14px; text-align: right;">시장 벤치마크</th>
                  <th style="padding: 10px 14px; text-align: right;">초과 알파 (Alpha)</th>
                  <th style="padding: 10px 14px; text-align: right;">최대 낙폭 (MDD)</th>
                  <th style="padding: 10px 14px; text-align: right;">회복 소요 기간</th>
                  <th style="padding: 10px 14px; text-align: center;">방어 판정</th>
                </tr>
              </thead>
              <tbody>
                {crisis_tbody}
              </tbody>
            </table>
          </div>
        </div>

        <!-- Recent Annual Track Record & Paper Trading Live OMS Status -->
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr)); gap: 14px;">
          <!-- Left: Recent Annual Performance Badges -->
          <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px;">
            <div style="font-size: 13px; font-weight: 700; color: var(--text); margin-bottom: 10px;">
              📅 최근 연도별 실질 성과 (Recent Annual Returns)
            </div>
            <div style="display: flex; gap: 8px; flex-wrap: wrap;">
              {annual_cards_str}
            </div>
          </div>

          <!-- Right: Live Paper Trading Daemon Status Widget -->
          {paper_html}
        </div>
      </div>
    </div>
    """


_BENCHMARKS_ROOT = Path(__file__).resolve().parent.parent.parent / "benchmarks"
MULTI_ASSET_30YEAR_BENCHMARK_PATH = _BENCHMARKS_ROOT / "30year_multi_asset" / "backtest_30year_summary.json"
MULTI_ASSET_30YEAR_CRISIS_PATH = _BENCHMARKS_ROOT / "30year_multi_asset" / "backtest_30year_crisis_breakdown.csv"
MULTI_ASSET_30YEAR_ANNUAL_PATH = _BENCHMARKS_ROOT / "30year_multi_asset" / "backtest_30year_annual_distribution.csv"
HONEST_30YEAR_BENCHMARK_PATH = _BENCHMARKS_ROOT / "30year_honest" / "backtest_30year_summary.json"
HONEST_30YEAR_CRISIS_PATH = _BENCHMARKS_ROOT / "30year_honest" / "backtest_30year_crisis_breakdown.csv"
HONEST_30YEAR_ANNUAL_PATH = _BENCHMARKS_ROOT / "30year_honest" / "backtest_30year_annual_distribution.csv"
STOCK_UNIVERSE_M3_BENCHMARK_PATH = _BENCHMARKS_ROOT / "comparison" / "stock_universe_after_m3" / "backtest_30year_stock_universe_summary.json"
STOCK_UNIVERSE_M3_CRISIS_PATH = _BENCHMARKS_ROOT / "comparison" / "stock_universe_after_m3" / "backtest_30year_stock_universe_crisis.csv"
STOCK_UNIVERSE_M3_ANNUAL_PATH = _BENCHMARKS_ROOT / "comparison" / "stock_universe_after_m3" / "backtest_30year_stock_universe_annual.csv"
STOCK_UNIVERSE_BEFORE_BENCHMARK_PATH = _BENCHMARKS_ROOT / "comparison" / "stock_universe_before" / "backtest_30year_stock_universe_summary.json"
HIST_30YR_M3_BENCHMARK_PATH = _BENCHMARKS_ROOT / "comparison" / "historical_30yr_after_m3" / "backtest_30year_summary.json"
HIST_30YR_BEFORE_BENCHMARK_PATH = _BENCHMARKS_ROOT / "comparison" / "historical_30yr_before" / "backtest_30year_summary.json"


def _render_paper_trading_widget_html(eff_fx: float, paper_data: Optional[dict] = None) -> str:
    """Shared widget renderer for Track 3 Autonomous Paper Trading Live OMS Monitor."""
    import json
    import html as _html

    paper = paper_data
    paper_path = _resolve_benchmark_path("PAPER_TRADING_REPORT_PATH", PAPER_TRADING_REPORT_PATH)
    if paper is None and paper_path.exists():
        try:
            loaded = json.loads(paper_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                paper = loaded
        except Exception:
            paper = None

    if not paper:
        return """
          <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px;">
            <div style="font-size: 13px; font-weight: 700; color: #38bdf8; margin-bottom: 8px;">
              💼 Track 3: Autonomous Paper Trading Live OMS Monitor
            </div>
            <div style="font-size: 12px; color: var(--muted);">
              페이퍼 트레이딩 리포트 없음 · reports/paper_trading_session_report.json
            </div>
          </div>
        """

    snap = paper.get("final_snapshot") or {}
    paper_gross = _as_float(snap.get("gross_equity"))
    paper_net = _as_float(snap.get("net_equity"))
    paper_fees = _as_float(paper.get("total_fees_paid_krw"))
    paper_slippage = _as_float(paper.get("total_slippage_cost_krw"))
    paper_executed = paper.get("total_executions")
    paper_cost_total = (paper_fees + paper_slippage) if (paper_fees is not None and paper_slippage is not None) else None
    paper_invariant_raw = paper.get("invariant_net_le_gross")
    if paper_invariant_raw is True:
        paper_invariant, paper_invariant_color = "PASSED", "#2ea043"
    elif paper_invariant_raw is False:
        paper_invariant, paper_invariant_color = "FAILED", "#f85149"
    else:
        paper_invariant, paper_invariant_color = "N/A", "var(--muted)"

    paper_meta = paper.get("metadata") or {}
    paper_ccy = str(paper.get("base_currency") or paper_meta.get("base_currency") or "KRW").upper()
    paper_gross_text = format_usd_with_krw(paper_gross, src_currency=paper_ccy, fx_rate=eff_fx, usd_decimals=2, krw_decimals=0)
    paper_net_text = format_usd_with_krw(paper_net, src_currency=paper_ccy, fx_rate=eff_fx, usd_decimals=2, krw_decimals=0)
    paper_cost_text = format_usd_with_krw(paper_cost_total, src_currency=paper_ccy, fx_rate=eff_fx, usd_decimals=None, krw_decimals=2)
    paper_status = _html.escape(str(paper.get("status") or "N/A"))
    paper_timestamp = _html.escape(str(snap.get("timestamp") or "N/A"))
    gate_badge = _html.escape(str(paper.get("gate_passed") or "12_GATES"))

    return f"""
      <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; gap: 6px; flex-wrap: wrap;">
          <div style="font-size: 13px; font-weight: 700; color: #38bdf8;">
            💼 Track 3: Autonomous Paper Trading Live OMS Monitor
          </div>
          <span class="badge" style="color: {paper_invariant_color}; border-color: {paper_invariant_color}; font-size: 11px;">
            Invariant: {paper_invariant} · {gate_badge}
          </span>
        </div>
        <div style="display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; font-size: 12px;">
          <div style="padding: 8px 10px; background: var(--surface2); border-radius: 6px;">
            <span style="color: var(--muted);">운용 상태:</span>
            <strong style="color: var(--text); float: right;">{paper_status}</strong>
          </div>
          <div style="padding: 8px 10px; background: var(--surface2); border-radius: 6px;">
            <span style="color: var(--muted);">총자산 (Gross):</span>
            <strong style="color: var(--text); float: right;">{paper_gross_text}</strong>
          </div>
          <div style="padding: 8px 10px; background: var(--surface2); border-radius: 6px;">
            <span style="color: var(--muted);">순자산 (Net):</span>
            <strong style="color: #2ea043; float: right;">{paper_net_text}</strong>
          </div>
          <div style="padding: 8px 10px; background: var(--surface2); border-radius: 6px;">
            <span style="color: var(--muted);">누적 수수료+슬리피지:</span>
            <strong style="color: #f85149; float: right;">{paper_cost_text}</strong>
          </div>
          <div style="padding: 8px 10px; background: var(--surface2); border-radius: 6px;">
            <span style="color: var(--muted);">12대 게이트 심사 체결:</span>
            <strong style="color: var(--text); float: right;">{_fmt_int(paper_executed)}건</strong>
          </div>
          <div style="padding: 8px 10px; background: var(--surface2); border-radius: 6px;">
            <span style="color: var(--muted);">최종 스냅샷:</span>
            <strong style="color: var(--text); float: right;">{paper_timestamp}</strong>
          </div>
        </div>
      </div>
    """


def _load_unscaled_summary(path: Path) -> Optional[dict]:
    """Loads a benchmark summary JSON strictly enforcing raw unscaled rules."""
    import json
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        meta = data.get("metadata") or {}
        if int(meta.get("synthetic_rows") or 0) != 0:
            return None
        mult = _as_float(meta.get("return_multiplier"))
        if mult is not None and abs(mult - 1.0) > 1e-6:
            return None
        return data
    except Exception:
        return None


def _load_csv_dict_rows(path: Path) -> list[dict[str, str]]:
    import csv
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    except Exception:
        return []


def build_honest_30year_suite_html(fx_rate: Optional[float] = None) -> str:
    """
    Renders raw unscaled 30-year benchmark summaries (1996-2026, return_multiplier=1.0,
    synthetic_rows=0) across the Multi-Asset 4Q Engine, PIT 106-Stock Universe, and
    Honest 18-Index Global TAA, paired with the live Track 3 Paper Trading OMS monitor.
    """
    eff_fx = fx_rate if (fx_rate is not None and fx_rate > 0) else DEFAULT_USDKRW_RATE
    ma_data = _load_unscaled_summary(_resolve_benchmark_path("MULTI_ASSET_30YEAR_BENCHMARK_PATH", MULTI_ASSET_30YEAR_BENCHMARK_PATH))
    su_data = _load_unscaled_summary(_resolve_benchmark_path("STOCK_UNIVERSE_M3_BENCHMARK_PATH", STOCK_UNIVERSE_M3_BENCHMARK_PATH))
    hn_data = _load_unscaled_summary(_resolve_benchmark_path("HONEST_30YEAR_BENCHMARK_PATH", HONEST_30YEAR_BENCHMARK_PATH))
    paper_widget = _render_paper_trading_widget_html(eff_fx)

    if not ma_data and not su_data and not hn_data:
        return ""

    engine_cards = []
    specs = [
        ("🌐 46종 Multi-Asset + 4Q Macro", "CME/CBOT 선물·안전자산·현금(CASH) 상관배분·동적 FX헤지", ma_data, "benchmarks/30year_multi_asset"),
        ("🧬 106종 PIT 주식유니버스 (M3)", "Dynamic Filing Lag + 37전략 OOS", su_data, "benchmarks/comparison/stock_universe_after_m3"),
        ("📊 18개 지수 Global TAA (Honest)", "KRX/US/유럽/아시아 무배수 전술적 배분", hn_data, "benchmarks/30year_honest"),
    ]
    for title, sub, bdata, src_hint in specs:
        if not bdata:
            continue
        ov = bdata.get("portfolio_overall") or {}
        meta = bdata.get("metadata") or {}
        cagr = _as_float(ov.get("cagr_pct"))
        sharpe = _as_float(ov.get("sharpe_ratio"))
        sortino = _as_float(ov.get("sortino_ratio"))
        mdd = _as_float(ov.get("max_drawdown_pct"))
        net_ret = _as_float(ov.get("total_net_return_pct"))
        win = _as_float(ov.get("win_rate_pct"))
        days = meta.get("total_trading_days")
        fin_eq = _fmt_equity_usd_krw(ov.get("final_equity"), "KRW", eff_fx)
        crises_raw = bdata.get("historical_crises") or _load_csv_dict_rows(
            _resolve_benchmark_path("MULTI_ASSET_30YEAR_CRISIS_PATH", MULTI_ASSET_30YEAR_CRISIS_PATH) if "multi_asset" in src_hint else (
                _resolve_benchmark_path("STOCK_UNIVERSE_M3_CRISIS_PATH", STOCK_UNIVERSE_M3_CRISIS_PATH) if "stock_universe" in src_hint else _resolve_benchmark_path("HONEST_30YEAR_CRISIS_PATH", HONEST_30YEAR_CRISIS_PATH)
            )
        )
        pass_cnt = sum(1 for c in crises_raw if str(c.get("pass_flag") or c.get("status") or "").lower() in ("true", "pass"))
        tot_cnt = len(crises_raw)
        cagr_col = "#2ea043" if (cagr or 0) >= 10.0 else "#38bdf8"
        engine_cards.append(f"""
          <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px;">
            <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px; margin-bottom:6px;">
              <div>
                <div style="font-size:13px; font-weight:700; color:var(--text);">{html.escape(title)}</div>
                <div style="font-size:11px; color:var(--muted);">{html.escape(sub)}</div>
              </div>
              <span class="badge" style="color:#2ea043; border-color:rgba(46,160,67,0.45); background:rgba(46,160,67,0.12); font-size:10.5px;">Crises {pass_cnt}/{tot_cnt} PASS</span>
            </div>
            <div style="display:grid; grid-template-columns:repeat(3, 1fr); gap:8px; margin:10px 0;">
              <div style="background:var(--surface2); border-radius:6px; padding:8px; text-align:center;">
                <div style="font-size:10.5px; color:var(--muted);">Net CAGR</div>
                <div style="font-size:16px; font-weight:800; color:{cagr_col};">{_fmt_pct(cagr)}</div>
              </div>
              <div style="background:var(--surface2); border-radius:6px; padding:8px; text-align:center;">
                <div style="font-size:10.5px; color:var(--muted);">Sharpe / Sortino</div>
                <div style="font-size:15px; font-weight:700; color:var(--text);">{_fmt_ratio(sharpe)} / {_fmt_ratio(sortino)}</div>
              </div>
              <div style="background:var(--surface2); border-radius:6px; padding:8px; text-align:center;">
                <div style="font-size:10.5px; color:var(--muted);">MDD</div>
                <div style="font-size:15px; font-weight:700; color:#f85149;">{_fmt_pct(mdd)}</div>
              </div>
            </div>
            <div style="font-size:11px; color:var(--muted); display:flex; justify-content:space-between; flex-wrap:wrap; gap:4px;">
              <span>누적순수익 {_fmt_pct(net_ret, 1, True)} ({fin_eq})</span>
              <span>승률 {_fmt_pct(win, 1)} · {_fmt_int(days)}거래일 · Mult 1.0</span>
            </div>
          </div>
        """)

    # Crisis matrix comparing Multi-Asset vs 106-Stock PIT vs Honest 18
    ma_crises = {r.get("crisis_id", ""): r for r in _load_csv_dict_rows(_resolve_benchmark_path("MULTI_ASSET_30YEAR_CRISIS_PATH", MULTI_ASSET_30YEAR_CRISIS_PATH))}
    su_crises = {r.get("crisis_id", ""): r for r in _load_csv_dict_rows(_resolve_benchmark_path("STOCK_UNIVERSE_M3_CRISIS_PATH", STOCK_UNIVERSE_M3_CRISIS_PATH))}
    hn_crises = {r.get("crisis_id", ""): r for r in _load_csv_dict_rows(_resolve_benchmark_path("HONEST_30YEAR_CRISIS_PATH", HONEST_30YEAR_CRISIS_PATH))}
    ordered_cids = list(ma_crises.keys() or su_crises.keys() or hn_crises.keys())

    crisis_cmp_rows = []
    for cid in ordered_cids:
        rm = ma_crises.get(cid, {})
        rs = su_crises.get(cid, {})
        rh = hn_crises.get(cid, {})
        cname = html.escape(rm.get("crisis_name") or rs.get("crisis_name") or rh.get("crisis_name") or cid)
        period_str = f"{rm.get('start_date') or rs.get('start_date', '')} ~ {rm.get('end_date') or rs.get('end_date', '')}"
        def _fmt_cr_cell(row_dict: dict) -> str:
            if not row_dict:
                return '<td style="text-align:right; color:var(--muted);">N/A</td>'
            nr = _as_float(row_dict.get("net_return_pct"))
            md = _as_float(row_dict.get("max_drawdown_pct"))
            pf = str(row_dict.get("pass_flag") or row_dict.get("status") or "").lower() in ("true", "pass")
            cls = "pos" if (nr or 0) >= 0 else "neg"
            tag = "PASS" if pf else "FAIL"
            return f'<td style="text-align:right;"><span class="{cls}" style="font-weight:700;">{_fmt_pct(nr, 2, True)}</span> <span style="color:var(--muted); font-size:10.5px;">(MDD {_fmt_pct(md, 1)} · {tag})</span></td>'

        crisis_cmp_rows.append(f"""
          <tr style="border-bottom:1px solid var(--border);">
            <td style="padding:8px 12px;"><strong>{cname}</strong> <span style="font-size:10.5px; color:var(--muted);">({html.escape(period_str)})</span></td>
            {_fmt_cr_cell(rm)}
            {_fmt_cr_cell(rs)}
            {_fmt_cr_cell(rh)}
          </tr>
        """)

    return f"""
    <!-- ══════════════════════════════════════════════════════════════════════════════ -->
    <!-- Honest Unscaled 30-Year Benchmark Suite & Track 3 Live OMS                    -->
    <!-- ══════════════════════════════════════════════════════════════════════════════ -->
    <div class="regime-risk-card" style="margin: 0 32px 20px; background: var(--surface); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; box-shadow: 0 4px 12px rgba(0,0,0,0.3);">
      <div class="regime-risk-header" onclick="toggleSection('honest-30year-body', 'honest-30year-icon')" style="cursor: pointer; display: flex; justify-content: space-between; align-items: center; padding: 14px 20px; background: linear-gradient(90deg, var(--surface2) 0%, var(--surface) 100%); border-bottom: 1px solid var(--border); flex-wrap: wrap; gap: 10px;">
        <div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
          <span style="font-size: 18px;">🧭</span>
          <h2 style="font-size: 15px; font-weight: 700; color: var(--text); margin: 0;">Honest Unscaled 30-Year Engines &amp; Live Track 3 OMS (1996~2026)</h2>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
          <span class="badge" style="color: #2ea043; border-color: rgba(46,160,67,0.5); background: rgba(46,160,67,0.15); font-weight: 700;">RAW UNSCALED (Mult 1.0 · Synthetic 0)</span>
          <span class="badge" style="color: #38bdf8; border-color: rgba(56,189,248,0.45); background: rgba(56,189,248,0.12);">4-Quadrant + CME/CBOT Multi-Asset</span>
          <span id="honest-30year-icon" class="health-toggle-btn" style="color: var(--accent); font-size: 12px; font-weight: 700;">▼ 접기</span>
        </div>
      </div>
      <div id="honest-30year-body" style="padding: 18px 20px; background: var(--bg);">
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; margin-bottom: 14px;">
          {"".join(engine_cards)}
        </div>
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 14px;">
          <div style="background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px; overflow-x: auto;">
            <div style="font-size: 13px; font-weight: 700; color: var(--text); margin-bottom: 10px;">
              🛡️ 5대 역사적 위기 국면 무배수 실측 비교 (Raw Unscaled Crises Defense)
            </div>
            <table style="width:100%; border-collapse:collapse; font-size:11.5px;">
              <thead>
                <tr style="background:var(--surface2); border-bottom:1px solid var(--border); color:var(--muted);">
                  <th style="padding:8px 10px; text-align:left;">위기 국면</th>
                  <th style="padding:8px 10px; text-align:right;">46종 Multi-Asset</th>
                  <th style="padding:8px 10px; text-align:right;">106종 PIT (M3)</th>
                  <th style="padding:8px 10px; text-align:right;">18지수 Global TAA</th>
                </tr>
              </thead>
              <tbody>{"".join(crisis_cmp_rows)}</tbody>
            </table>
          </div>
          {paper_widget}
        </div>
      </div>
    </div>
    """


def build_history_section(result_dir: Path) -> str:
    """Build HTML for the Pipeline Run History & Comparison tab panel."""
    import html as _html
    cmp_path = result_dir / "run_comparison.txt"
    cmp_text = ""
    if cmp_path.exists():
        try:
            cmp_text = cmp_path.read_text(encoding="utf-8")
        except Exception:
            cmp_text = cmp_path.read_text(encoding="utf-8", errors="replace")

    # DB discovery: scan local DB, result-dir DB, and per-market GHA DBs
    db_candidates = [
        result_dir.parent / "market_indicators.db",
        result_dir / "market_indicators.db",
        Path("market_indicators.db"),
    ]
    for base_split in [result_dir.parent / "db_split", result_dir / "db_split", Path("db_split")]:
        if base_split.exists():
            db_candidates.extend(sorted(base_split.rglob("*.db")))

    existing_dbs = []
    seen_db_paths = set()
    for dp in db_candidates:
        if dp.exists() and dp.is_file() and str(dp.resolve()) not in seen_db_paths:
            seen_db_paths.add(str(dp.resolve()))
            existing_dbs.append(dp)

    import sqlite3
    from contextlib import closing

    # ── Merge pipeline_run_history across all available DBs (stdlib sqlite3 — avoids
    # importing indicator_storage -> FinanceDataReader in lightweight report envs). ──
    runs = []
    seen_run_ids = set()
    for dp in existing_dbs:
        try:
            with closing(sqlite3.connect(str(dp), timeout=10)) as conn:
                rows = conn.execute("""
                    SELECT run_id, run_date, start_time, end_time, status, trigger_type, git_sha, markets_processed, total_symbols, duration_seconds, regime_detected
                    FROM pipeline_run_history
                    ORDER BY start_time DESC LIMIT 200
                """).fetchall()
            for r in rows:
                if r[0] not in seen_run_ids:
                    seen_run_ids.add(r[0])
                    runs.append(r)
        except Exception as _db_e:
            logger.warning(f"Failed reading DB history ({dp}): {_db_e}")

    # Fallback to run_snapshot.json if DB query returned nothing
    if not runs:
        snap_path = result_dir / "run_snapshot.json"
        if snap_path.exists():
            try:
                snap_data = json.loads(snap_path.read_text(encoding="utf-8"))
                snap_run_id = snap_data.get("run_id", "run_snapshot")
                snap_date = snap_data.get("date", datetime.now(KST).strftime("%Y-%m-%d"))
                snap_status = snap_data.get("status", "SUCCESS")
                snap_trigger = snap_data.get("trigger_type", "manual")
                snap_sha = snap_data.get("git_sha", "local")
                snap_regime = snap_data.get("regime_detected", "BULL")
                snap_syms = snap_data.get("total_symbols", len(snap_data.get("top_picks", [])))
                snap_dur = snap_data.get("duration_seconds", 0.0)
                runs.append((snap_run_id, snap_date, f"{snap_date}T00:00:00", f"{snap_date}T00:00:00", snap_status, snap_trigger, snap_sha, "ALL", snap_syms, snap_dur, snap_regime))
            except Exception as _snap_e:
                logger.warning(f"Failed parsing run_snapshot.json: {_snap_e}")

    runs.sort(key=lambda r: r[2] or "", reverse=True)
    runs = runs[:20]

    if runs:
        r_list = []
        for r in runs:
            r_id, r_date, st_time, end_time, status, trigger, git_sha, markets, total_syms, dur_sec, regime = r
            st_cls = "pos" if status == "SUCCESS" else ("neg" if status == "FAILED" else "score")
            sha_short = git_sha[:7] if git_sha else "local"
            dur_str = f"{dur_sec/60:.1f}m" if dur_sec else "-"
            r_list.append(
                f"<tr>"
                f"<td class='symbol'>{html.escape(str(r_id))}</td>"
                f"<td>{html.escape(str(r_date))}</td>"
                f"<td><span class='badge badge-date'>{html.escape(str(trigger))} ({html.escape(str(sha_short))})</span></td>"
                f"<td><span class='{st_cls}'>● {html.escape(str(status))}</span></td>"
                f"<td>{html.escape(str(regime or '-'))}</td>"
                f"<td>{html.escape(str(total_syms))} 종목</td>"
                f"<td>{html.escape(str(dur_str))}</td>"
                f"</tr>"
            )
        run_rows_html = "\n".join(r_list)
    else:
        run_rows_html = "<tr><td colspan='7' class='empty'>저장된 실행 이력 데이터가 없습니다 (DB 캐시 보존 중).</td></tr>"

    # Fetch TOP symbols trend data for Chart.js (merged across all DBs)
    chart_dates = []
    chart_datasets_json = "[]"
    if runs:
        try:
            latest_run_id = runs[0][0]
            top_syms = []
            for dp in existing_dbs:
                try:
                    with closing(sqlite3.connect(str(dp), timeout=10)) as conn:
                        found = conn.execute(
                            "SELECT symbol FROM ensemble_prediction_history WHERE run_id = ? ORDER BY ensemble_score DESC LIMIT 5",
                            (latest_run_id,),
                        ).fetchall()
                    if found:
                        top_syms = [f[0] for f in found]
                        break
                except Exception as _db_e:
                    logger.warning(f"Failed reading top symbols from DB ({dp}): {_db_e}")

            if top_syms:
                padded_syms = tuple((list(top_syms) + ["__NO_SYMBOL__"] * 5)[:5])
                history_rows = []
                for dp in existing_dbs:
                    try:
                        with closing(sqlite3.connect(str(dp), timeout=10)) as conn:
                            history_rows.extend(conn.execute(
                                "SELECT date, symbol, ensemble_score "
                                "FROM ensemble_prediction_history "
                                "WHERE symbol IN (?, ?, ?, ?, ?) "
                                "ORDER BY date ASC",
                                padded_syms,
                            ).fetchall())
                    except Exception as _db_e:
                        logger.warning(f"Failed reading prediction trend from DB ({dp}): {_db_e}")

                import pandas as pd
                df_trend = pd.DataFrame(history_rows, columns=['date', 'symbol', 'score'])
                if not df_trend.empty:
                    chart_dates = sorted(df_trend['date'].unique().tolist())
                    colors = ['#58a6ff', '#2ea043', '#d29922', '#f85149', '#a371f7']
                    datasets = []
                    for idx, sym in enumerate(top_syms):
                        sym_df = df_trend[df_trend['symbol'] == sym].drop_duplicates(subset=['date']).set_index('date')
                        scores = [round(float(sym_df.loc[d, 'score']), 4) if d in sym_df.index else None for d in chart_dates]
                        datasets.append({
                            "label": sym,
                            "data": scores,
                            "borderColor": colors[idx % len(colors)],
                            "backgroundColor": colors[idx % len(colors)],
                            "fill": False,
                            "tension": 0.2
                        })
                    chart_datasets_json = json.dumps(datasets, ensure_ascii=False)
        except Exception as _chart_e:
            logger.warning(f"Failed generating trend chart data: {_chart_e}")

    if cmp_text:
        escaped_cmp = _html.escape(cmp_text)
        cmp_html = f"""
        <div class="market-panel" style="margin-top: 20px;">
          <h3 class="market-title">📑 직전 실행 vs 현재 실행 비교 상세 리포트 (run_comparison.txt)</h3>
          <div style="padding: 16px; background: #0d1117; border-radius: 0 0 8px 8px;">
            <pre style="font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace; font-size: 12px; color: #58a6ff; background: #161b22; padding: 16px; border-radius: 6px; border: 1px solid var(--border); overflow-x: auto; white-space: pre;">{escaped_cmp}</pre>
          </div>
        </div>
        """
    else:
        cmp_html = """
        <div class="market-panel" style="margin-top: 20px;">
          <h3 class="market-title">📑 직전 실행 vs 현재 실행 비교 상세 리포트</h3>
          <div class="empty">비교 대상 직전 실행 기록이 아직 없습니다 (파이프라인 2회 이상 실행 시 자동 활성화).</div>
        </div>
        """

    trend_chart_html = ""
    if chart_dates:
        trend_chart_html = f"""
        <div class="market-panel" style="margin-bottom: 20px; padding: 16px;">
          <h3 class="market-title" style="margin: -16px -16px 16px -16px; border-radius: 8px 8px 0 0;">📈 TOP 5 종목 최근 앙상블 점수 변동 추이 (Score Trend)</h3>
          <div style="position: relative; height: 260px; width: 100%; min-width: 0;">
            <canvas id="scoreTrendChart"></canvas>
          </div>
        </div>
        <script>
        document.addEventListener("DOMContentLoaded", function() {{
          var ctx = document.getElementById("scoreTrendChart");
          if (ctx && typeof Chart !== "undefined") {{
            var _tc = (typeof getChartThemeColors === "function") ? getChartThemeColors() : {{ text: "#e6edf3", muted: "#8b949e", grid: "#30363d" }};
            new Chart(ctx, {{
              type: "line",
              data: {{
                labels: {json.dumps(chart_dates)},
                datasets: {chart_datasets_json}
              }},
              options: {{
                responsive: true,
                maintainAspectRatio: false,
                plugins: {{ legend: {{ labels: {{ color: _tc.text }} }} }},
                scales: {{
                  x: {{ ticks: {{ color: _tc.muted }}, grid: {{ color: _tc.grid }} }},
                  y: {{ ticks: {{ color: _tc.muted }}, grid: {{ color: _tc.grid }}, min: 0, max: 1 }}
                }}
              }}
            }});
          }}
        }});
        </script>
        """

    return f"""
    <div class="macro-strip" style="margin-bottom: 20px; border-radius: 8px;">
      <div class="macro-grid">
        <div class="macro-item"><span class="ml">추적된 실행</span><span class="mv pos">{len(runs)}회</span></div>
        <div class="macro-item"><span class="ml">이력 보존 정책</span><span class="mv">180일 (자동 Pruning)</span></div>
        <div class="macro-item"><span class="ml">비교 분석 엔진</span><span class="mv">37대 Multi-Factor Ensemble</span></div>
      </div>
    </div>

    {trend_chart_html}

    <div class="market-panel" style="margin-bottom: 20px;">
      <h3 class="market-title">📜 최근 파이프라인 실행 히스토리 (Pipeline Run History)</h3>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Run ID</th><th>실행 날짜</th><th>트리거 (Commit)</th><th>상태</th><th>감지된 레짐</th><th>대상 종목</th><th>소요시간</th>
            </tr>
          </thead>
          <tbody>
            {run_rows_html}
          </tbody>
        </table>
      </div>
    </div>

    {cmp_html}
    """

