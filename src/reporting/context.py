"""
src/reporting/context.py — Dashboard Context Builder & HTML Entrypoints
"""
from __future__ import annotations

import html
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from src.report_multipage import MARKET_FLAGS, build_all_pages, build_index_html
from src.reporting.benchmarks import (
    STOCK_UNIVERSE_M3_BENCHMARK_PATH,
    _as_float,
    _build_mobile_bottom_nav_html,
    _build_strategy_hub_html,
    _generate_catalyst_chips,
    _get_initial_market_status,
    _load_unscaled_summary,
    _parse_score_num,
    build_30year_benchmark_dashboard_html,
    build_honest_30year_suite_html,
    build_strategy_health_monitor_html,
    build_tab_status_banner,
    format_metric_cell,
    parse_coverage_diagnostics,
    parse_strategy_coverage_report,
)
from src.reporting.parsers import (
    _CORE_ORDER,
    _INTL_ORDER,
    KNOWN_ALL_MKTS,
    REGIME_INFO,
    EnsembleData,
    LeadLagRow,
    PortfolioAllocationData,
    RegSection,
    RimRow,
    SectorRow,
    SimpleStrategyRow,
    StatArbRow,
    SurgeSection,
    VcpRow,
    _generate_fallback_portfolio,
    _safe_json,
    largest_remainder_round,
    make_stock_link,
    ret_class,
    safe_float,
)
from src.reporting.scripts import render_dashboard_script
from src.reporting.styles import REPORT_STYLE_HTML, STOCK_DRAWER_HTML
from src.reporting.templates import render_bottom_body, render_index_body, render_row2_body
from src.utils.currency_display import (
    DEFAULT_USDKRW_RATE,
    extract_usdkrw_rate,
    format_usd_with_krw,
    parse_money_amount_and_currency,
)

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))

def _prepare_report_context(
    ensemble: EnsembleData,
    surge_date: str, surge_sections: list[SurgeSection],
    vcp_date: str, vcp_rows: list[VcpRow],
    lag_date: str, follower_rows: list[LeadLagRow], leader_rows: list[LeadLagRow],
    vcp_ml_sections: Optional[list[SurgeSection]] = None,
    reg_sections: Optional[list[RegSection]] = None,
    portfolio_data: Optional[PortfolioAllocationData] = None,
    lstm_rows: Optional[list[SimpleStrategyRow]] = None,
    stat_arb_rows: Optional[list[StatArbRow]] = None,
    sector_rows: Optional[list[SectorRow]] = None,
    rim_rows: Optional[list[RimRow]] = None,
    event_rows: Optional[list[SimpleStrategyRow]] = None,
    mq_rows: Optional[list[SimpleStrategyRow]] = None,
    iv_rows: Optional[list[SimpleStrategyRow]] = None,
    flow_rows: Optional[list[SimpleStrategyRow]] = None,
    reversal_rows: Optional[list[SimpleStrategyRow]] = None,
    arm_rows: Optional[list[SimpleStrategyRow]] = None,
    card_rows: Optional[list[SimpleStrategyRow]] = None,
    latr_rows: Optional[list[SimpleStrategyRow]] = None,
    ifs_rows: Optional[list[SimpleStrategyRow]] = None,
    supply_chain_rows: Optional[list[SimpleStrategyRow]] = None,
    sentiment_rows: Optional[list[SimpleStrategyRow]] = None,
    factor_neutralized_rows: Optional[list[SimpleStrategyRow]] = None,
    vol_target_rows: Optional[list[SimpleStrategyRow]] = None,
    microstructure_rows: Optional[list[SimpleStrategyRow]] = None,
    accruals_quality_rows: Optional[list[SimpleStrategyRow]] = None,
    short_squeeze_rows: Optional[list[SimpleStrategyRow]] = None,
    valueup_catalyst_rows: Optional[list[SimpleStrategyRow]] = None,
    trend_efficiency_rows: Optional[list[SimpleStrategyRow]] = None,
    gamma_squeeze_rows: Optional[list[SimpleStrategyRow]] = None,
    insider_buying_rows: Optional[list[SimpleStrategyRow]] = None,
    darkpool_rows: Optional[list[SimpleStrategyRow]] = None,
    earnings_tone_drift_rows: Optional[list[SimpleStrategyRow]] = None,
    dual_correction_rows: Optional[list[SimpleStrategyRow]] = None,
    index_rebalance_rows: Optional[list[SimpleStrategyRow]] = None,
    overnight_gap_rows: Optional[list[SimpleStrategyRow]] = None,
    cross_asset_rows: Optional[list[SimpleStrategyRow]] = None,
    supply_chain_gnn_rows: Optional[list[SimpleStrategyRow]] = None,
    range_expansion_rows: Optional[list[SimpleStrategyRow]] = None,
    scenario_universe_json: str = "[]",
    all_stocks_universe_json: str = "[]",
    preloaded_backtest_table_html: str = "",
    backtest_chart_labels_json: str = "[]",
    backtest_chart_ensemble_json: str = "[]",
    backtest_chart_sp500_json: str = "[]",
    backtest_chart_kospi_json: str = "[]",
    backtest_rows_html: str = "",
    backtest_note_html: str = "",
    history_html: str = "",
    strategy_coverage_report_text: str = "",
    backtest_series_names: Optional[tuple[str, str, str]] = None,
) -> str:
    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")

    # Map parsed strategy rows for dynamic coverage fallback
    parsed_strategies_map = {
        "regression": [r for sec in (reg_sections or []) for r in sec.rows],
        "surge": [r for sec in (surge_sections or []) for r in sec.rows],
        "lead_lag": (follower_rows or []),
        "vcp_rule": (vcp_rows or []),
        "vcp_ml": [r for sec in (vcp_ml_sections or []) for r in sec.rows],
        "lstm": (lstm_rows or []),
        "stat_arb": (stat_arb_rows or []),
        "sector_rotation": (sector_rows or []),
        "rim_valuation": (rim_rows or []),
        "event_driven": (event_rows or []),
        "mq_factor": (mq_rows or []),
        "iv_skew": (iv_rows or []),
        "order_flow": (flow_rows or []),
        "short_term_reversal": (reversal_rows or []),
        "arm_factor": (arm_rows or []),
        "card_factor": (card_rows or []),
        "latr_factor": (latr_rows or []),
        "inst_foreign_sector": (ifs_rows or []),
        "supply_chain": (supply_chain_rows or []),
        "sentiment": (sentiment_rows or []),
        "factor_neutralized": (factor_neutralized_rows or []),
        "vol_target": (vol_target_rows or []),
        "microstructure": (microstructure_rows or []),
        "accruals_quality": (accruals_quality_rows or []),
        "short_squeeze": (short_squeeze_rows or []),
        "valueup_catalyst": (valueup_catalyst_rows or []),
        "trend_efficiency": (trend_efficiency_rows or []),
        "gamma_squeeze": (gamma_squeeze_rows or []),
        "insider_buying": (insider_buying_rows or []),
        "darkpool": (darkpool_rows or []),
        "earnings_tone_drift": (earnings_tone_drift_rows or []),
        "cross_asset_spillover": (cross_asset_rows or []),
        "supply_chain_gnn": (supply_chain_gnn_rows or []),
        "range_expansion": (range_expansion_rows or []),
        "range_expansion_breakout": (range_expansion_rows or []),
        "dual_correction": (dual_correction_rows or []),
        "index_rebalance": (index_rebalance_rows or []),
        "overnight_gap": (overnight_gap_rows or []),
        "overnight_gap_reversal": (overnight_gap_rows or []),
    }
    total_eval_symbols = sum(len(m.rows) for m in ensemble.markets) if (ensemble and ensemble.markets) else 948
    if total_eval_symbols == 0:
        total_eval_symbols = 948
    total_symbols_cov, health_items = parse_strategy_coverage_report(
        cov_text=strategy_coverage_report_text,
        parsed_strategies_map=parsed_strategies_map,
        total_symbols_fallback=total_eval_symbols,
    )
    cov_diag = parse_coverage_diagnostics(strategy_coverage_report_text)
    health_monitor_html = build_strategy_health_monitor_html(
        total_symbols_cov, health_items, cov_text=strategy_coverage_report_text
    )
    display_fx_rate = extract_usdkrw_rate(
        getattr(ensemble, "usdkrw", None),
        default=DEFAULT_USDKRW_RATE,
    )
    benchmark_30year_html = build_30year_benchmark_dashboard_html(fx_rate=display_fx_rate)
    honest_30year_html = build_honest_30year_suite_html(fx_rate=display_fx_rate)
    def resolve_regime_info(reg_name: str, fallback_label: str = "BULL_LOW_VOL") -> tuple[str, str]:
        r = (reg_name or "").strip().upper()
        if r in REGIME_INFO:
            return REGIME_INFO[r]
        for key in ["BULL_LOW_VOL", "BULL_HIGH_VOL", "BEAR_LOW_VOL", "BEAR_HIGH_VOL", "SIDEWAYS_LOW_VOL", "SIDEWAYS_HIGH_VOL"]:
            if key in r:
                return REGIME_INFO[key]
        if "BULL" in r:
            return f"🟢 {r}", "#2ea043"
        elif "BEAR" in r:
            return f"🔴 {r}", "#f85149"
        elif "SIDEWAYS" in r:
            return f"🟡 {r}", "#d29922"
        return REGIME_INFO.get(fallback_label, ("🟢 BULL_LOW_VOL", "#2ea043"))

    us_regime_raw = ensemble.us_regime or ensemble.regime or "BULL_LOW_VOL"
    kr_regime_raw = ensemble.kr_regime or ensemble.regime or "SIDEWAYS_LOW_VOL"

    us_label, us_color = resolve_regime_info(us_regime_raw, "BULL_LOW_VOL")
    kr_label, kr_color = resolve_regime_info(kr_regime_raw, "SIDEWAYS_LOW_VOL")
    report_date = ensemble.date or surge_date or vcp_date or lag_date or "N/A"

    # Collect all known and active markets from ensemble and all strategy data
    all_seen_markets = set()
    if ensemble and ensemble.markets:
        for emkt in ensemble.markets:
            if emkt.rows and emkt.market in KNOWN_ALL_MKTS:
                all_seen_markets.add(emkt.market)
    if portfolio_data and portfolio_data.rows:
        for prow in portfolio_data.rows:
            if prow.market and prow.market.upper() in KNOWN_ALL_MKTS:
                all_seen_markets.add(prow.market.upper())

    for row_coll in [vcp_rows, follower_rows, sector_rows, rim_rows, event_rows, mq_rows, iv_rows, flow_rows, reversal_rows, arm_rows, card_rows, latr_rows, ifs_rows, supply_chain_rows, sentiment_rows, factor_neutralized_rows, vol_target_rows, microstructure_rows, accruals_quality_rows, short_squeeze_rows, valueup_catalyst_rows, trend_efficiency_rows, gamma_squeeze_rows, insider_buying_rows, darkpool_rows, earnings_tone_drift_rows, lstm_rows, cross_asset_rows, supply_chain_gnn_rows, range_expansion_rows, dual_correction_rows, index_rebalance_rows, overnight_gap_rows]:
        if row_coll and isinstance(row_coll, (list, tuple)):
            for crow in row_coll:
                m_val = getattr(crow, 'market', None)
                if m_val and m_val.upper() in KNOWN_ALL_MKTS:
                    all_seen_markets.add(m_val.upper())
    for sec_coll in [surge_sections, vcp_ml_sections, reg_sections]:
        if sec_coll and isinstance(sec_coll, (list, tuple)):
            for sc_item in sec_coll:
                m_val = getattr(sc_item, 'market', None)
                if m_val and m_val.upper() in KNOWN_ALL_MKTS:
                    all_seen_markets.add(m_val.upper())

    active_markets_ordered = []
    for mkt in _CORE_ORDER + _INTL_ORDER:
        if mkt in all_seen_markets and mkt not in active_markets_ordered:
            active_markets_ordered.append(mkt)
    for mkt in sorted(all_seen_markets):
        if mkt in KNOWN_ALL_MKTS and mkt not in active_markets_ordered:
            active_markets_ordered.append(mkt)
    if not active_markets_ordered:
        active_markets_ordered = _CORE_ORDER

    def _b_btns(gid: str, m_list: Optional[list[str]] = None) -> str:
        from src.reporting.market_registry import MARKET_REGIONS, format_market_label

        target_mkts = m_list if m_list is not None else active_markets_ordered
        buttons = [f'<button class="filter-btn active" onclick="filterMarket(this,\'{gid}\')" data-mkt="all">전체 ({len(target_mkts)})</button>']
        if len(target_mkts) > 5:
            target_set = set(target_mkts)
            added_region = False
            for reg in MARKET_REGIONS:
                r_mkts = [m for m in reg["markets"] if m in target_set]  # type: ignore[union-attr]
                if r_mkts:
                    added_region = True
                    buttons.append(
                        f'<button class="filter-btn filter-btn-region" onclick="filterMarket(this,\'{gid}\')" '
                        f'data-region-mkts="{",".join(r_mkts)}">{reg["icon"]} {reg["short"]} ({len(r_mkts)})</button>'
                    )
            if added_region:
                buttons.append('<span class="filter-btn-sep" aria-hidden="true"></span>')
        for mkt in target_mkts:
            buttons.append(f'<button class="filter-btn" onclick="filterMarket(this,\'{gid}\')" data-mkt="{mkt}">{format_market_label(mkt)}</button>')
        return "\n            ".join(buttons)

    # ── Top-20 Global Market Overview Hub (compact region matrix for index.html) ──
    from src.reporting.market_registry import GLOBAL_20_MARKETS, MARKET_REGIONS, format_market_label

    _ens_counts: dict[str, int] = {}
    if ensemble and getattr(ensemble, "markets", None):
        for _em in ensemble.markets:
            if _em.market:
                _ens_counts[_em.market.upper()] = len(_em.rows) if getattr(_em, "rows", None) else 0
    _active_count_20 = sum(1 for _m in GLOBAL_20_MARKETS if _ens_counts.get(_m, 0) > 0)
    _hub_region_cards = []
    for _reg in MARKET_REGIONS:
        _r_mkts = list(_reg["markets"])  # type: ignore[arg-type]
        _r_active = sum(1 for _m in _r_mkts if _ens_counts.get(_m, 0) > 0)
        _tiles = []
        for _m in _r_mkts:
            _cnt = _ens_counts.get(_m, 0)
            _cnt_cls = "global-mkt-count has-data" if _cnt > 0 else "global-mkt-count"
            _cnt_txt = f"{_cnt}" if _cnt > 0 else "대기"
            _tiles.append(
                f'<a href="market_{_m.lower()}.html" class="global-mkt-tile" title="{format_market_label(_m)} 전용 페이지 열기">'
                f'<span class="global-mkt-tile-left"><span class="session-dot" data-session-mkt="{_m}"></span>{format_market_label(_m)}</span>'
                f'<span class="{_cnt_cls}">{_cnt_txt}</span></a>'
            )
        _hub_region_cards.append(
            f'<div class="global-region-card">'
            f'<div class="global-region-head"><span>{_reg["icon"]} {_reg["short"]}</span><span>{_r_active}/{len(_r_mkts)}</span></div>'
            f'<div class="global-region-tiles">{"".join(_tiles)}</div>'
            f'</div>'
        )
    global_market_hub_html = (
        f'<section class="global-market-hub" aria-label="Top-20 글로벌 시장 현황">'
        f'<div class="global-hub-header">'
        f'<span class="global-hub-title">🌐 Top-20 글로벌 시장 퀵 내비게이션</span>'
        f'<span class="global-hub-meta">데이터 활성 {_active_count_20}/{len(GLOBAL_20_MARKETS)}개 시장 · 초록 점 = 현재 정규장 개장 (KST)</span>'
        f'</div>'
        f'<div class="global-hub-regions">{"".join(_hub_region_cards)}</div>'
        f'</section>'
    )
    from src.reporting.asset_utility import build_global_asset_utility_html
    global_asset_utility_html = build_global_asset_utility_html()

    # ── Tab: Ensemble ──
    ensemble_panels = ""
    for mkt in active_markets_ordered:
        mkt_data = next((em for em in ensemble.markets if em.market == mkt), None)
        flag = MARKET_FLAGS.get(mkt, "")
        rows_html = ""
        cards_html = ""
        if mkt_data and mkt_data.rows:
            display_limit = 100
            display_rows = mkt_data.rows[:display_limit] if len(mkt_data.rows) > display_limit else mkt_data.rows
            for row_idx, erow in enumerate(display_rows):
                rc = ret_class(erow.expected_return)
                ret_disp = f"▲ {erow.expected_return}" if erow.expected_return.startswith('+') else (f"▼ {erow.expected_return}" if erow.expected_return.startswith('-') else erow.expected_return)
                symbol_link = make_stock_link(erow.symbol, mkt)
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
                import urllib.parse
                factors_encoded = urllib.parse.quote(_safe_json(factors_dict))
                clean_sym = html.escape(str(erow.symbol), quote=True)
                clean_name = html.escape(erow.name).replace("'", "\\'").replace('"', '&quot;')
                drawer_call = f"openStockDrawer('{clean_sym}', '{clean_name}', '{mkt}', '{erow.score}', '{ret_disp}', '', {row_idx})"
                rank_badge_html = '<span class="rank-badge rank-1">1</span>' if erow.rank == 1 else ('<span class="rank-badge rank-2">2</span>' if erow.rank == 2 else ('<span class="rank-badge rank-3">3</span>' if erow.rank == 3 else f'#{erow.rank}'))
                rows_html += f"""
            <tr class="clickable-row" data-symbol="{clean_sym}" data-initial-rank="{erow.rank}" data-initial-order="{row_idx}" onclick="{drawer_call}" tabindex="0" onkeydown="if(event.key==='Enter'||event.key===' '){{event.preventDefault();{drawer_call}}}" title="클릭하여 37대 전략 상세 보기">
              <td class="rank sticky-col sticky-rank"><button class="btn-watchlist" data-sym="{clean_sym}" onclick="toggleWatchlist('{clean_sym}', event)" title="관심종목 등록/해제">⭐</button>{rank_badge_html}</td>
              <td class="symbol sticky-col sticky-symbol">{symbol_link}</td>
              <td class="name sticky-col sticky-name">{html.escape(erow.name)}<span class="row-chevron" aria-hidden="true">›</span></td>
              <td class="score">{format_metric_cell(erow.score, kind="score")}</td>
              <td class="{rc}">{format_metric_cell(ret_disp, kind="pct")}</td>
              <td class="col-strat col-cat-ai">{format_metric_cell(erow.reg, kind="score")}</td>
              <td class="col-strat col-cat-ai">{format_metric_cell(erow.surge, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.lead_lag, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.vcp_rule, kind="score")}</td>
              <td class="col-strat col-cat-ai">{format_metric_cell(erow.vcp_ml, kind="score")}</td>
              <td class="col-strat col-cat-ai">{format_metric_cell(erow.lstm, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.stat_arb, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.sector_rotation, kind="score")}</td>
              <td class="col-strat col-cat-val">{format_metric_cell(erow.rim_valuation, kind="score")}</td>
              <td class="col-strat col-cat-val">{format_metric_cell(erow.event_driven, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.mq_factor, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.iv_skew, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.order_flow, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.short_term_reversal, kind="score")}</td>
              <td class="col-strat col-cat-val">{format_metric_cell(erow.arm_factor, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.card_factor, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.latr_factor, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.inst_foreign_sector, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.supply_chain, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.sentiment, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.factor_neutralized, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.vol_target, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.microstructure, kind="score")}</td>
              <td class="col-strat col-cat-val">{format_metric_cell(erow.accruals_quality, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.short_squeeze, kind="score")}</td>
              <td class="col-strat col-cat-val">{format_metric_cell(erow.valueup_catalyst, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.trend_efficiency, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.gamma_squeeze, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.insider_buying, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.darkpool, kind="score")}</td>
              <td class="col-strat col-cat-val">{format_metric_cell(erow.earnings_tone_drift, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.cross_asset_spillover, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.supply_chain_gnn, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.range_expansion, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.dual_correction, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.index_rebalance, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.overnight_gap, kind="score")}</td>
            </tr>"""

                card_rank_badge_html = '<span class="rank-badge rank-1">🥇 1</span>' if erow.rank == 1 else ('<span class="rank-badge rank-2">🥈 2</span>' if erow.rank == 2 else ('<span class="rank-badge rank-3">🥉 3</span>' if erow.rank == 3 else f'<span class="rank-badge rank-other">#{erow.rank}</span>'))
                score_num = _parse_score_num(erow.score)
                score_bar_pct = min(100.0, max(0.0, score_num))
                score_color = "#10b981" if score_num >= 70 else ("#38bdf8" if score_num >= 50 else "#94a3b8")
                chips = _generate_catalyst_chips(erow)
                chips_html = "".join([f'<span class="stock-card-chip {c[1]}" title="{c[2]}">{c[0]}</span>' for c in chips])
                if not chips_html:
                    chips_html = '<span class="stock-card-chip chip-neutral" title="다변화 균형 포트폴리오">⚖️ 균형 알파</span>'
                ret_pill_class = "pill-pos" if "pos" in rc else ("pill-neg" if "neg" in rc else "pill-neutral")

                cards_html += f"""
        <div class="stock-card" data-symbol="{erow.symbol}" data-initial-rank="{erow.rank}" data-initial-order="{row_idx}" data-score="{score_num}" data-ret="{erow.expected_return}" data-surge="{erow.surge}" data-rim="{erow.rim_valuation}" data-vcp="{erow.vcp_rule}" onclick="{drawer_call}" tabindex="0" onkeydown="if(event.key==='Enter'||event.key===' '){{event.preventDefault();{drawer_call}}}" title="클릭하여 37대 전략 상세 보기">
          <div class="stock-card-header">
            <div class="card-header-left">
              <span class="stock-card-rank"><button class="btn-watchlist" data-sym="{erow.symbol}" onclick="toggleWatchlist('{erow.symbol}', event)" title="관심종목 등록/해제">⭐</button>{card_rank_badge_html}</span>
              <span class="badge card-market-badge">{flag} {mkt}</span>
            </div>
            <div class="card-header-right">
              <span class="card-ret-pill {ret_pill_class}">{ret_disp}</span>
            </div>
          </div>
          <div class="stock-card-body">
            <div class="stock-card-title">{html.escape(erow.name)}</div>
            <div class="stock-card-code">{symbol_link}</div>
          </div>
          <div class="stock-card-score-box">
            <div class="score-box-labels">
              <span class="score-title">37대 앙상블 종합 스코어</span>
              <span class="score-num" style="color:{score_color};">{erow.score}점</span>
            </div>
            <div class="score-bar-track">
              <div class="score-bar-fill" style="width:{score_bar_pct:.1f}%; background:{score_color};"></div>
            </div>
          </div>
          <div class="stock-card-chips">
            {chips_html}
          </div>
          <div class="stock-card-footer">
            <span class="footer-stats">회귀: {erow.reg} | Surge: {erow.surge}</span>
            <span class="footer-action">37대 팩터 분석 ›</span>
          </div>
        </div>"""
        else:
            rows_html = '<tr><td colspan="42" class="empty">데이터 없음</td></tr>'
            cards_html = '<div class="empty" style="padding:20px; grid-column:1/-1; text-align:center; color:var(--muted);">데이터 없음</div>'

        ensemble_panels += f"""
    <div class="market-panel" data-market="{mkt}">
      <h3 class="market-title">{flag} {mkt}</h3>
      <div class="table-wrap">
        <table>
          <thead><tr>
            <th class="sticky-col sticky-rank" title="종목 순위">순위 ↕</th>
            <th class="sticky-col sticky-symbol" title="종목 티커 / 상장 코드">종목코드 ↕</th>
            <th class="sticky-col sticky-name" title="기업 / 종목 명칭 (클릭 시 37대 전략 상세 분해)">종목명 ↕</th>
            <th title="37대 다변화 전략 종합 앙상블 스코어">앙상블 ↕</th>
            <th title="20D 순예상수익률 (거래비용 차감)">20D 예상수익률 ↕</th>
            <th class="col-strat col-cat-ai" title="1. XGBoost 다중 기간 회귀 기본적/기술적 예상수익률">1. Reg ↕</th>
            <th class="col-strat col-cat-ai" title="2. Surge 분류기 단기 20%+ 급등 확률">2. Surge ↕</th>
            <th class="col-strat col-cat-mom" title="3. Lead-Lag 후행 반응 종목 시차 상관성">3. L-L ↕</th>
            <th class="col-strat col-cat-mom" title="4. VCP 변동성 수축 패턴 규칙 검출">4. VCP-R ↕</th>
            <th class="col-strat col-cat-ai" title="5. VCP 머신러닝 급등 예측">5. VCP-M ↕</th>
            <th class="col-strat col-cat-ai" title="6. Strict Causal 시계열 LSTM 딥러닝">6. LSTM ↕</th>
            <th class="col-strat col-cat-macro" title="7. Stat-Arb 공적분 잔차 평균회귀 Z-score">7. S-Arb ↕</th>
            <th class="col-strat col-cat-mom" title="8. Sector Rotation 상대모멘텀 & 순환매">8. Sec-R ↕</th>
            <th class="col-strat col-cat-val" title="9. Residual Income Model 잔여이익 가치평가 및 안전마진">9. RIM ↕</th>
            <th class="col-strat col-cat-val" title="10. Event-Driven 공시, 실적 서프라이즈, 자사주 촉매">10. Event ↕</th>
            <th class="col-strat col-cat-mom" title="11. Momentum Quality (12M-1M 모멘텀 - 반전 노이즈 제거 + ROE)">11. MQ ↕</th>
            <th class="col-strat col-cat-macro" title="12. Options Put/Call Implied Volatility Skew 역발상 점수">12. IV-Sk ↕</th>
            <th class="col-strat col-cat-flow" title="13. Order Flow Imbalance 외인/기관 순매수 수급 가속도">13. Flow ↕</th>
            <th class="col-strat col-cat-mom" title="14. Short-Term Reversal 과매도/볼린저 하단 이탈 단기 반등">14. Rev ↕</th>
            <th class="col-strat col-cat-val" title="15. Analyst Revision Momentum EPS/목표가 상향 조정">15. ARM ↕</th>
            <th class="col-strat col-cat-macro" title="16. Cross-Asset Regime Divergence (주식-환율-유가 괴리율 매수)">16. CARD ↕</th>
            <th class="col-strat col-cat-macro" title="17. Liquidity-Adjusted Tail Risk (52주 고점 낙폭 + 유동성 서지)">17. LATR ↕</th>
            <th class="col-strat col-cat-flow" title="18. Institutional &amp; Foreigner Sector Flow 2개월 수급 누적">18. I&amp;F ↕</th>
            <th class="col-strat col-cat-macro" title="19. Supply Chain Momentum 전방 공급망 전이">19. Supply ↕</th>
            <th class="col-strat col-cat-macro" title="20. NLP Sentiment FinBERT 공시/뉴스 감성">20. NLP ↕</th>
            <th class="col-strat col-cat-macro" title="21. Fama-French Multi-Factor Style Neutralized 순수 알파">21. Neutral ↕</th>
            <th class="col-strat col-cat-macro" title="22. Dynamic Volatility Targeting 리스크 파리티">22. Vol-T ↕</th>
            <th class="col-strat col-cat-flow" title="23. Microstructure Imbalance 호가/동시호가 갭">23. Micro ↕</th>
            <th class="col-strat col-cat-val" title="24. Accruals Quality Anomaly 영업현금흐름 괴리 회계 품질">24. Accrual ↕</th>
            <th class="col-strat col-cat-flow" title="25. Short Interest &amp; Squeeze 공매도 잔고 숏스퀴즈">25. S-Sq ↕</th>
            <th class="col-strat col-cat-val" title="26. Value-Up Catalyst 저PBR 및 총주주환원율">26. ValueUp ↕</th>
            <th class="col-strat col-cat-mom" title="27. Kaufman Trend Efficiency 고순도 추세 필터">27. TrendEff ↕</th>
            <th class="col-strat col-cat-flow" title="28. Gamma Squeeze 옵션 델타/감마 가속도">28. GammaSq ↕</th>
            <th class="col-strat col-cat-flow" title="29. Insider Buying 임원/대주주 내부자 매수">29. Insider ↕</th>
            <th class="col-strat col-cat-flow" title="30. High-Frequency Darkpool / Block Order Flow">30. Darkpool ↕</th>
            <th class="col-strat col-cat-val" title="31. Earnings Tone Drift 실적 콘퍼런스콜 톤 변화">31. ToneDrift ↕</th>
            <th class="col-strat col-cat-macro" title="32. Cross-Asset Spillover 거시 탄력도 벡터 임펄스">32. CAS ↕</th>
            <th class="col-strat col-cat-macro" title="33. Supply Chain GNN 2-hop 그래프 메시지 패싱">33. GNN ↕</th>
            <th class="col-strat col-cat-mom" title="34. Range Expansion Breakout 변동성 압축 돌파">34. REB ↕</th>
            <th class="col-strat col-cat-mom" title="35. Dual Correction 가격/기간 조정 눌림목">35. Dual ↕</th>
            <th class="col-strat col-cat-flow" title="36. Index Rebalance 패시브 수급 선반영">36. Idx ↕</th>
            <th class="col-strat col-cat-mom" title="37. Overnight Gap Reversal 갭 페이드 반전">37. Gap ↕</th>
          </tr></thead>
          <tbody>{rows_html}</tbody>
        </table>
      </div>
      <div class="stock-cards-wrap">
        {cards_html}
      </div>
    </div>"""


    # ── Tab: Ensemble Summary for index.html (Top 5 picks per market if > 5 stocks) ──
    ensemble_panels_summary = ""
    summary_syms = set()
    for mkt in active_markets_ordered:
        mkt_data = next((em for em in ensemble.markets if em.market == mkt), None)
        flag = MARKET_FLAGS.get(mkt, "")
        rows_html_summary = ""
        cards_html_summary = ""
        if mkt_data and mkt_data.rows:
            display_limit = 15
            is_large_universe = len(mkt_data.rows) > display_limit
            display_rows = mkt_data.rows[:display_limit] if is_large_universe else mkt_data.rows
            for erow in mkt_data.rows[:25]:
                summary_syms.add(erow.symbol)
            for row_idx, erow in enumerate(display_rows):
                rc = ret_class(erow.expected_return)
                ret_disp = f"▲ {erow.expected_return}" if erow.expected_return.startswith('+') else (f"▼ {erow.expected_return}" if erow.expected_return.startswith('-') else erow.expected_return)
                symbol_link = make_stock_link(erow.symbol, mkt)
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
                import urllib.parse
                factors_encoded = urllib.parse.quote(_safe_json(factors_dict))
                clean_sym = html.escape(str(erow.symbol), quote=True)
                clean_name = html.escape(erow.name).replace("'", "\\\'").replace('"', '&quot;')
                drawer_call = f"openStockDrawer('{clean_sym}', '{clean_name}', '{mkt}', '{erow.score}', '{ret_disp}', '', {row_idx})"
                rank_badge_html = '<span class="rank-badge rank-1">1</span>' if erow.rank == 1 else ('<span class="rank-badge rank-2">2</span>' if erow.rank == 2 else ('<span class="rank-badge rank-3">3</span>' if erow.rank == 3 else f'#{erow.rank}'))
                rows_html_summary += f'''
            <tr class="clickable-row" data-symbol="{clean_sym}" data-initial-rank="{erow.rank}" data-initial-order="{row_idx}" onclick="{drawer_call}" tabindex="0" onkeydown="if(event.key==='Enter'||event.key===' '){{event.preventDefault();this.click()}}" title="클릭하여 37대 전략 상세 보기">
              <td class="rank sticky-col sticky-rank"><button class="btn-watchlist" data-sym="{clean_sym}" onclick="toggleWatchlist('{clean_sym}', event)" title="관심종목 등록/해제">⭐</button>{rank_badge_html}</td>
              <td class="symbol sticky-col sticky-symbol">{symbol_link}</td>
              <td class="name sticky-col sticky-name">{html.escape(erow.name)}<span class="row-chevron" aria-hidden="true">›</span></td>
              <td class="score">{format_metric_cell(erow.score, kind="score")}</td>
              <td class="{rc}">{format_metric_cell(ret_disp, kind="pct")}</td>
              <td class="col-strat col-cat-ai">{format_metric_cell(erow.reg, kind="score")}</td>
              <td class="col-strat col-cat-ai">{format_metric_cell(erow.surge, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.lead_lag, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.vcp_rule, kind="score")}</td>
              <td class="col-strat col-cat-ai">{format_metric_cell(erow.vcp_ml, kind="score")}</td>
              <td class="col-strat col-cat-ai">{format_metric_cell(erow.lstm, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.stat_arb, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.sector_rotation, kind="score")}</td>
              <td class="col-strat col-cat-val">{format_metric_cell(erow.rim_valuation, kind="score")}</td>
              <td class="col-strat col-cat-val">{format_metric_cell(erow.event_driven, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.mq_factor, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.iv_skew, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.order_flow, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.short_term_reversal, kind="score")}</td>
              <td class="col-strat col-cat-val">{format_metric_cell(erow.arm_factor, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.card_factor, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.latr_factor, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.inst_foreign_sector, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.supply_chain, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.sentiment, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.factor_neutralized, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.vol_target, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.microstructure, kind="score")}</td>
              <td class="col-strat col-cat-val">{format_metric_cell(erow.accruals_quality, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.short_squeeze, kind="score")}</td>
              <td class="col-strat col-cat-val">{format_metric_cell(erow.valueup_catalyst, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.trend_efficiency, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.gamma_squeeze, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.insider_buying, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.darkpool, kind="score")}</td>
              <td class="col-strat col-cat-val">{format_metric_cell(erow.earnings_tone_drift, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.cross_asset_spillover, kind="score")}</td>
              <td class="col-strat col-cat-macro">{format_metric_cell(erow.supply_chain_gnn, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.range_expansion, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.dual_correction, kind="score")}</td>
              <td class="col-strat col-cat-flow">{format_metric_cell(erow.index_rebalance, kind="score")}</td>
              <td class="col-strat col-cat-mom">{format_metric_cell(erow.overnight_gap, kind="score")}</td>
            </tr>'''

            cta_button_html = f'''
        <div class="market-cta-box" style="margin: 16px 0; padding: 14px 20px; background: var(--surface2); border: 1px solid var(--border); border-radius: 8px; text-align: center;">
          <span style="color: var(--text-secondary); margin-right: 12px;">{format_market_label(mkt)} 전체 {len(mkt_data.rows)}개 종목 42컬럼 팩터 및 순위 분석:</span>
          <a href="market_{mkt.lower()}.html" class="btn btn-primary" style="display:inline-block; padding: 8px 18px; background: var(--accent); color: #fff; text-decoration: none; border-radius: 6px; font-weight: 600; font-size: 0.9rem;">
            {format_market_label(mkt)} 전용 대시보드 열기 &rarr;
          </a>
        </div>''' if is_large_universe else ""
        else:
            rows_html_summary = '<tr><td colspan="42" class="empty">데이터 없음</td></tr>'
            cta_button_html = ""

        ensemble_panels_summary += f'''
    <div class="market-panel" data-market="{mkt}">
      <h3 class="market-title">{flag} {mkt}</h3>
      <div class="table-wrap">
        <table>
          <thead><tr>
            <th class="sticky-col sticky-rank" title="종목 순위">순위 ↕</th>
            <th class="sticky-col sticky-symbol" title="종목 티커 / 상장 코드">종목코드 ↕</th>
            <th class="sticky-col sticky-name" title="기업 / 종목 명칭 (클릭 시 37대 전략 상세 분해)">종목명 ↕</th>
            <th title="37대 다변화 전략 종합 앙상블 스코어">앙상블 ↕</th>
            <th title="20D 순예상수익률 (거래비용 차감)">20D 예상수익률 ↕</th>
            <th class="col-strat col-cat-ai" title="1. XGBoost 다중 기간 회귀 기본적/기술적 예상수익률">1. Reg ↕</th>
            <th class="col-strat col-cat-ai" title="2. Surge 분류기 단기 20%+ 급등 확률">2. Surge ↕</th>
            <th class="col-strat col-cat-mom" title="3. Lead-Lag 후행 반응 종목 시차 상관성">3. L-L ↕</th>
            <th class="col-strat col-cat-mom" title="4. VCP 변동성 수축 패턴 규칙 검출">4. VCP-R ↕</th>
            <th class="col-strat col-cat-ai" title="5. VCP 머신러닝 급등 예측">5. VCP-M ↕</th>
            <th class="col-strat col-cat-ai" title="6. Strict Causal 시계열 LSTM 딥러닝">6. LSTM ↕</th>
            <th class="col-strat col-cat-macro" title="7. Stat-Arb 공적분 잔차 평균회귀 Z-score">7. S-Arb ↕</th>
            <th class="col-strat col-cat-mom" title="8. Sector Rotation 상대모멘텀 & 순환매">8. Sec-R ↕</th>
            <th class="col-strat col-cat-val" title="9. Residual Income Model 잔여이익 가치평가 및 안전마진">9. RIM ↕</th>
            <th class="col-strat col-cat-val" title="10. Event-Driven 공시, 실적 서프라이즈, 자사주 촉매">10. Event ↕</th>
            <th class="col-strat col-cat-mom" title="11. Momentum Quality (12M-1M 모멘텀 - 반전 노이즈 제거 + ROE)">11. MQ ↕</th>
            <th class="col-strat col-cat-macro" title="12. Options Put/Call Implied Volatility Skew 역발상 점수">12. IV-Sk ↕</th>
            <th class="col-strat col-cat-flow" title="13. Order Flow Imbalance 외인/기관 순매수 수급 가속도">13. Flow ↕</th>
            <th class="col-strat col-cat-mom" title="14. Short-Term Reversal 과매도/볼린저 하단 이탈 단기 반등">14. Rev ↕</th>
            <th class="col-strat col-cat-val" title="15. Analyst Revision Momentum EPS/목표가 상향 조정">15. ARM ↕</th>
            <th class="col-strat col-cat-macro" title="16. Cross-Asset Regime Divergence (주식-환율-유가 괴리율 매수)">16. CARD ↕</th>
            <th class="col-strat col-cat-macro" title="17. Liquidity-Adjusted Tail Risk (52주 고점 낙폭 + 유동성 서지)">17. LATR ↕</th>
            <th class="col-strat col-cat-flow" title="18. Institutional &amp; Foreigner Sector Flow 2개월 수급 누적">18. I&amp;F ↕</th>
            <th class="col-strat col-cat-macro" title="19. Supply Chain Momentum 전방 공급망 전이">19. Supply ↕</th>
            <th class="col-strat col-cat-macro" title="20. NLP Sentiment FinBERT 공시/뉴스 감성">20. NLP ↕</th>
            <th class="col-strat col-cat-macro" title="21. Fama-French Multi-Factor Style Neutralized 순수 알파">21. Neutral ↕</th>
            <th class="col-strat col-cat-macro" title="22. Dynamic Volatility Targeting 리스크 파리티">22. Vol-T ↕</th>
            <th class="col-strat col-cat-flow" title="23. Microstructure Imbalance 호가/동시호가 갭">23. Micro ↕</th>
            <th class="col-strat col-cat-val" title="24. Accruals Quality Anomaly 영업현금흐름 괴리 회계 품질">24. Accrual ↕</th>
            <th class="col-strat col-cat-flow" title="25. Short Interest &amp; Squeeze 공매도 잔고 숏스퀴즈">25. S-Sq ↕</th>
            <th class="col-strat col-cat-val" title="26. Value-Up Catalyst 저PBR 및 총주주환원율">26. ValueUp ↕</th>
            <th class="col-strat col-cat-mom" title="27. Kaufman Trend Efficiency 고순도 추세 필터">27. TrendEff ↕</th>
            <th class="col-strat col-cat-flow" title="28. Gamma Squeeze 옵션 델타/감마 가속도">28. GammaSq ↕</th>
            <th class="col-strat col-cat-flow" title="29. Insider Buying 임원/대주주 내부자 매수">29. Insider ↕</th>
            <th class="col-strat col-cat-flow" title="30. High-Frequency Darkpool / Block Order Flow">30. Darkpool ↕</th>
            <th class="col-strat col-cat-val" title="31. Earnings Tone Drift 실적 콘퍼런스콜 톤 변화">31. ToneDrift ↕</th>
            <th class="col-strat col-cat-macro" title="32. Cross-Asset Spillover 거시 탄력도 벡터 임펄스">32. CAS ↕</th>
            <th class="col-strat col-cat-macro" title="33. Supply Chain GNN 2-hop 그래프 메시지 패싱">33. GNN ↕</th>
            <th class="col-strat col-cat-mom" title="34. Range Expansion Breakout 변동성 압축 돌파">34. REB ↕</th>
            <th class="col-strat col-cat-mom" title="35. Dual Correction 가격/기간 조정 눌림목">35. Dual ↕</th>
            <th class="col-strat col-cat-flow" title="36. Index Rebalance 패시브 수급 선반영">36. Idx ↕</th>
            <th class="col-strat col-cat-mom" title="37. Overnight Gap Reversal 갭 페이드 반전">37. Gap ↕</th>
          </tr></thead>
          <tbody>{rows_html_summary}</tbody>
        </table>
      </div>
      {cta_button_html}
    </div>'''
    def _render_weights_html(w_dict: dict) -> str:
        if not w_dict:
            return '<span style="color:var(--muted); padding:12px; display:block;">데이터 없음</span>'

        canonical_priority = [
            ("reg", 1), ("회귀", 1),
            ("srg", 2), ("surge", 2), ("급등", 2),
            ("lead", 3), ("선행", 3),
            ("vcp_rule", 4), ("vcp-r", 4), ("vcp rule", 4),
            ("vcp_ml", 5), ("vcp-m", 5), ("vcp ml", 5),
            ("vcp", 4),
            ("lstm", 6),
            ("stat_arb", 7), ("s-arb", 7), ("공적분", 7),
            ("sector", 8), ("sec-r", 8), ("섹터", 8),
            ("rim", 9), ("가치", 9),
            ("event", 10), ("공시", 10),
            ("mq", 11), ("모멘텀", 11),
            ("iv", 12), ("옵션", 12),
            ("flow", 13), ("수급", 13),
            ("reversal", 14), ("rev", 14), ("반전", 14),
            ("arm", 15), ("컨센", 15),
            ("card", 16), ("괴리", 16),
            ("latr", 17), ("tail", 17),
            ("inst", 18), ("ifs", 18), ("외인", 18),
            ("supply_chain_gnn", 33),
            ("supply", 19), ("공급망", 19),
            ("sentiment", 20), ("nlp", 20), ("감성", 20),
            ("neutral", 21), ("중립", 21),
            ("vol", 22), ("변동성", 22),
            ("micro", 23), ("호가", 23),
            ("accrual", 24), ("발생액", 24),
            ("squeeze", 25), ("숏스퀴즈", 25),
            ("value", 26), ("밸류업", 26),
            ("trend", 27), ("추세", 27),
            ("gamma", 28), ("감마", 28),
            ("insider", 29), ("내부자", 29),
            ("darkpool", 30), ("hft", 30), ("다크풀", 30),
            ("tone", 31), ("drift", 31), ("어조", 31),
            ("cross_asset", 32), ("spillover", 32), ("크로스", 32),
            ("gnn", 33),
            ("expansion", 34), ("breakout", 34), ("돌파", 34),
            ("dual", 35), ("correction", 35), ("조정", 35),
            ("rebalance", 36), ("index", 36), ("리밸런싱", 36),
            ("gap", 37), ("overnight", 37), ("갭", 37),
        ]
        def get_priority(name: str) -> int:
            n_lower = name.lower()
            for key, prio in canonical_priority:
                if key in n_lower:
                    return prio
            return 999

        sorted_items = sorted(w_dict.items(), key=lambda item: get_priority(item[0]))
        raw_keys = []
        raw_vals = []
        for k, v in sorted_items:
            val_pct = float(v.replace("%", "").strip()) if isinstance(v, str) and "%" in v else (float(v) if isinstance(v, (int, float)) else 0.0)
            raw_keys.append(k)
            raw_vals.append(val_pct)

        # Apply Largest Remainder Method (Hare-Niemeyer) so sum is strictly 100.0%
        rounded_vals = largest_remainder_round(raw_vals, target_sum=100.0, decimals=1)

        out_html = '<div class="weights-grid">'
        for k, norm_val_pct in zip(raw_keys, rounded_vals):
            v_disp = f"{norm_val_pct:.1f}%"
            bar_w = min(100, int(norm_val_pct * 12.0))
            high_cls = " style='font-weight:700; color:#38bdf8;'" if norm_val_pct >= 4.0 else ""
            out_html += f'''
            <div class="weight-item">
              <div class="wk-wrap">
                <span class="wk"{high_cls}>{k}</span>
                <div class="weight-mini-track"><div class="weight-mini-bar" style="width:{bar_w}%"></div></div>
              </div>
              <span class="wv"{high_cls}>{v_disp}</span>
            </div>'''
        out_html += '</div>'
        return out_html

    us_weights_html = _render_weights_html(ensemble.us_weights or ensemble.weights)
    kr_weights_html = _render_weights_html(ensemble.kr_weights or ensemble.weights)
    weights_html = _render_weights_html(ensemble.weights)

    regimes_table_data = [
        ("BULL_LOW_VOL", "🟢", "고수익 + 저변동성", [3, 10, 3, 3, 8, 6, 3, 6, 4, 6, 6, 2, 3, 2, 6, 4, 5, 7, 3, 3, 3, 3, 3], "공격적 돌파 &amp; 모멘텀 추종"),
        ("BULL_HIGH_VOL", "🟢", "고수익 + 고변동성", [3, 12, 3, 3, 8, 6, 3, 5, 4, 6, 6, 2, 3, 3, 5, 4, 5, 5, 3, 3, 3, 3, 3], "신중한 모멘텀 &amp; 리스크 관리"),
        ("SIDEWAYS_LOW_VOL", "🟡", "횡보 + 저변동성", [7, 3, 5, 3, 5, 7, 9, 6, 7, 6, 6, 3, 4, 4, 6, 6, 6, 7, 3, 3, 3, 3, 3], "섹터 순환매 &amp; 내재가치/Stat-Arb"),
        ("SIDEWAYS_HIGH_VOL", "🟡", "횡보 + 고변동성", [7, 3, 5, 3, 5, 5, 11, 6, 7, 6, 6, 3, 4, 4, 5, 7, 6, 7, 3, 3, 3, 3, 3], "잔차 평균회귀 &amp; 가치주 차익거래"),
        ("BEAR_LOW_VOL", "🔴", "음수 수익 + 저변동성", [16, 2, 2, 2, 2, 3, 9, 5, 11, 4, 7, 4, 3, 5, 6, 7, 6, 6, 3, 3, 3, 3, 3], "방어적 펀더멘탈 &amp; RIM 가치 안전마진"),
        ("BEAR_HIGH_VOL", "🔴", "음수 수익 + 고변동성", [17, 0, 2, 2, 2, 3, 11, 3, 11, 4, 7, 4, 3, 6, 5, 8, 6, 5, 3, 3, 3, 3, 3], "최고 수준의 자본 보존 (현금 70%)"),
    ]
    regime_matrix_rows_html = ""
    us_clean = us_regime_raw.strip().upper()
    kr_clean = kr_regime_raw.strip().upper()
    for reg_key, icon, desc, pct_list, goal in regimes_table_data:
        is_us = reg_key in us_clean
        is_kr = reg_key in kr_clean
        badges = []
        if is_us:
            badges.append('<span style="background:#2ea04330; color:#3fb950; font-size:11px; padding:2px 6px; border-radius:4px; font-weight:700; margin-left:6px; border:1px solid #3fb95060;">🇺🇸 US 현재</span>')
        if is_kr:
            badges.append('<span style="background:#388bfd30; color:#58a6ff; font-size:11px; padding:2px 6px; border-radius:4px; font-weight:700; margin-left:6px; border:1px solid #58a6ff60;">🇰🇷 KR 현재</span>')
        badge_str = " ".join(badges)
        row_style = ' style="background: rgba(56, 139, 253, 0.15); border-left: 3px solid #38bdf8;"' if (is_us or is_kr) else ""
        cols_td = "".join(f"<td>{p}%</td>" for p in pct_list)
        regime_matrix_rows_html += f"""
            <tr{row_style}>
              <td>{icon} <strong>{reg_key}</strong>{badge_str}</td>
              <td>{desc}</td>
              {cols_td}
              <td>{goal}</td>
            </tr>"""

    regimes_summary_data = [
        ("BULL_LOW_VOL", "🟢", "고수익 + 저변동성", [("Surge", "10%"), ("VCP-M", "8%"), ("InstFor", "7%"), ("Sec-R", "6%"), ("LSTM", "6%")], "공격적 돌파 &amp; 모멘텀 추종"),
        ("BULL_HIGH_VOL", "🟢", "고수익 + 고변동성", [("Surge", "12%"), ("VCP-M", "8%"), ("LSTM", "6%"), ("InstFor", "5%"), ("Reg", "3%")], "신중한 모멘텀 &amp; 리스크 관리"),
        ("SIDEWAYS_LOW_VOL", "🟡", "횡보 + 저변동성", [("Stat-Arb", "9%"), ("RIM", "7%"), ("InstFor", "7%"), ("MQ", "6%"), ("Event", "6%")], "섹터 순환매 &amp; 내재가치/Stat-Arb"),
        ("SIDEWAYS_HIGH_VOL", "🟡", "횡보 + 고변동성", [("Stat-Arb", "11%"), ("RIM", "7%"), ("InstFor", "7%"), ("CARD", "7%"), ("MQ", "6%")], "잔차 평균회귀 &amp; 가치주 차익거래"),
        ("BEAR_LOW_VOL", "🔴", "음수 수익 + 저변동성", [("Reg/Cash", "16%"), ("RIM", "11%"), ("Stat-Arb", "9%"), ("MQ", "7%"), ("CARD", "7%")], "방어적 펀더멘탈 &amp; RIM 가치 안전마진"),
        ("BEAR_HIGH_VOL", "🔴", "음수 수익 + 고변동성", [("Reg/Cash", "17%"), ("Stat-Arb", "11%"), ("RIM", "11%"), ("CARD", "8%"), ("MQ", "7%")], "최고 수준의 자본 보존 (현금 70%)"),
    ]
    regime_summary_rows_html = ""
    for reg_key, icon, desc, top_strats, goal in regimes_summary_data:
        is_us = reg_key in us_clean
        is_kr = reg_key in kr_clean
        badges = []
        if is_us:
            badges.append('<span style="background:#2ea04330; color:#3fb950; font-size:11px; padding:2px 6px; border-radius:4px; font-weight:700; margin-left:6px; border:1px solid #3fb95060;">🇺🇸 US 현재</span>')
        if is_kr:
            badges.append('<span style="background:#388bfd30; color:#58a6ff; font-size:11px; padding:2px 6px; border-radius:4px; font-weight:700; margin-left:6px; border:1px solid #58a6ff60;">🇰🇷 KR 현재</span>')
        badge_str = " ".join(badges)
        row_style = ' style="background: rgba(56, 139, 253, 0.15); border-left: 3px solid #38bdf8;"' if (is_us or is_kr) else ""
        strat_badges = "".join([f'<span class="badge" style="background:rgba(56,189,248,0.15); color:#38bdf8; font-size:10.5px; padding:2px 6px; margin:1px 2px;">{s} {p}</span>' for s, p in top_strats])
        regime_summary_rows_html += f"""
            <tr{row_style}>
              <td style="white-space:nowrap;">{icon} <strong>{reg_key}</strong>{badge_str}</td>
              <td style="white-space:nowrap;">{desc}</td>
              <td><div style="display:flex; flex-wrap:wrap; gap:4px;">{strat_badges}</div></td>
              <td>{goal}</td>
            </tr>"""

    rationale_html = ""
    card_content = ""
    if ensemble.decision_rationale:
        lines = [line.strip() for line in ensemble.decision_rationale.strip().split('\n') if line.strip()]
        for line in lines:
            if line.startswith('[') and line.endswith(']'):
                card_content += f'<div style="font-weight:700; color:var(--accent); font-size:12px; margin:10px 0 4px; border-bottom:1px solid var(--border); padding-bottom:2px;">{line}</div>'
            elif line.startswith('•'):
                card_content += f'<div style="font-size:11px; color:var(--text); margin-bottom:3px; padding-left:6px; border-left:2px solid var(--accent);">{line}</div>'
            elif ':' in line and ('%' in line or 'Sharpe' in line or 'Base' in line):
                parts = line.split(':', 1)
                k = parts[0].strip().replace('-', '').strip()
                v = parts[1].strip()
                card_content += f'<div style="display:flex; justify-content:space-between; font-size:11px; padding:2px 4px; background:var(--surface2); border-radius:3px; margin-bottom:2px;"><span style="color:var(--muted);">{k}</span><span style="font-weight:600; color:var(--accent);">{v}</span></div>'
            else:
                card_content += f'<div style="font-size:11px; color:var(--muted); margin-bottom:3px; line-height:1.3;">{line}</div>'

        rationale_html = f"""
    <div class="card rationale-card collapsible-card" style="margin-top: 15px; background: var(--surface); border: 1px solid var(--border); border-radius: 8px; overflow: hidden;">
      <div class="collapsible-header" onclick="toggleSection('rationale-body', 'rationale-icon')" style="padding: 12px 14px; cursor: pointer; display: flex; justify-content: space-between; align-items: center; background: var(--surface2); user-select: none;">
        <h3 style="color: #38bdf8; margin: 0; font-size: 13px; display:flex; align-items:center; gap:6px;">🧠 <span>2D Regime &amp; Strategy Rationale</span></h3>
        <span id="rationale-icon" style="color: var(--accent); font-size: 11px; font-weight: 600;">▼ 접기</span>
      </div>
      <div id="rationale-body" style="padding: 12px; max-height: 380px; overflow-y: auto; overscroll-behavior: contain;">{card_content}</div>
    </div>"""

    # Fallback detection: pipeline defaults are shown to users as "기본값" so a
    # stale/contaminated indicator is never mistaken for live market data.
    _FALLBACKS = {
        "sp500": "+0.050% / day",
        "vix": "18.50",
        "us10y": "4.25%",
        "kr10y": "3.15%",
        "usdkrw": "1,380.00 KRW",
        "wti": "$75.50 / bbl",
        "gold": "$220.00",
    }

    def _macro_cell(label: str, value: str, fallback: str, cls: str = "") -> str:
        marker = ""
        val_clean = str(value or "").strip()
        if not val_clean or val_clean.lower() in ("nan", "none", "null", "undefined", "n/a", "-"):
            return f'<div class="macro-item"><span class="ml">{label}</span><span class="mv {cls}"><span class="badge-na">N/A</span></span></div>'
        try:
            if abs(safe_float(val_clean) - safe_float(fallback)) < 1e-9 and safe_float(fallback) != 0.0:
                marker = '<span class="fallback-badge">기본값</span>'
        except Exception:
            marker = ""
        return f'<div class="macro-item"><span class="ml">{label}</span><span class="mv {cls}">{html.escape(val_clean)}{marker}</span></div>'

    tooltip_text = (
        '<strong>🇺🇸/🇰🇷 한·미 증시 동조화(Coupling) / 디커플링(Decoupling) 지표</strong><br>'
        '• <strong>커플링 (Coupling, 상관계수 &ge; 0.40)</strong>: 미국 증시(S&amp;P500)와 한국 증시(KOSPI/KOSDAQ) 간의 시차 상관관계가 높아 미 증시 상/하방 변동이 국내 증시에 직접 전이됩니다.<br>'
        '• <strong>디커플링 (Decoupling, 상관계수 &lt; 0.40)</strong>: 한·미 증시 상관성이 약화되어 환율/원자재/수급 등 독자적 대내외 변수에 의해 국내 증시가 개별적 방향성을 보입니다.'
    )

    kr_20d_ret = getattr(ensemble, 'kr_return', None) or "N/A"
    max_alloc_val = safe_float(ensemble.max_allocation) if ensemble.max_allocation else 85.0
    target_cash_disp = f"{max(0.0, 100.0 - max_alloc_val):.1f}%"

    # Dynamic Card 1 Gate & Crisis computation
    _vix_num = _as_float(re.sub(r"[^\d.\-+]", "", str(ensemble.vix or "")))
    if _vix_num is None:
        vix_gate_color, vix_gate_status = "#d29922", "Standby (VIX 미수신)"
        crisis_badge_html = '<span class="badge badge-crisis-none" style="color: #2ea043; border-color: rgba(46, 160, 67, 0.5); background: rgba(46, 160, 67, 0.15);">🛡️ Crisis: NONE</span>'
    elif _vix_num >= 30.0:
        vix_gate_color, vix_gate_status = "#f85149", f"ELEVATED / SPIKE ALERT (VIX {_vix_num:.2f} &ge; 30.0 임계)"
        crisis_badge_html = f'<span class="badge badge-crisis-alert" style="color: #f85149; border-color: rgba(248, 81, 73, 0.6); background: rgba(248, 81, 73, 0.18);">🚨 Crisis: ELEVATED (VIX {_vix_num:.1f})</span>'
    elif _vix_num >= 25.0:
        vix_gate_color, vix_gate_status = "#d29922", f"Caution (VIX {_vix_num:.2f} / 임계치 30.0, 15% Spike 감시)"
        crisis_badge_html = '<span class="badge badge-crisis-none" style="color: #d29922; border-color: rgba(210, 153, 34, 0.5); background: rgba(210, 153, 34, 0.15);">⚠️ Crisis: CAUTION</span>'
    else:
        vix_gate_color, vix_gate_status = "#2ea043", f"Normal (VIX {_vix_num:.2f} &lt; 25.0, 임계치 30.0 / 15% Spike 감지)"
        crisis_badge_html = '<span class="badge badge-crisis-none" style="color: #2ea043; border-color: rgba(46, 160, 67, 0.5); background: rgba(46, 160, 67, 0.15);">🛡️ Crisis: NONE</span>'

    _reg_u = str(ensemble.regime or "").upper()
    if "BEAR" in _reg_u:
        macro_score_disp = "방어 모드 (Bear Regime · Drawdown Speed 감시 활성)"
        macro_score_col = "#f85149"
    elif "SIDEWAYS" in _reg_u:
        macro_score_disp = "중립/순환 모드 (Sideways Regime · Drawdown Speed 0%/5d)"
        macro_score_col = "#d29922"
    else:
        macro_score_disp = "정상 확장 모드 (Bull/Low Stress · Drawdown Speed 안정)"
        macro_score_col = "#2ea043"

    # 4-Quadrant Macro & Multi-Asset Overlay strip
    _q_state = getattr(ensemble, "quadrant_state", "") or ""
    _q_z = getattr(ensemble, "quadrant_zscores", "") or ""
    _q_probs = getattr(ensemble, "quadrant_probs", {}) or {}
    _sh_w = getattr(ensemble, "safe_haven_weight", "") or ""
    _fx_h = getattr(ensemble, "fx_hedge_ratio", "") or ""
    _sh_etfs = getattr(ensemble, "safe_haven_etfs", "") or ""
    if _q_state:
        _qp_txt = " | ".join(f"{k}:{v}" for k, v in _q_probs.items()) if _q_probs else "-"
        quadrant_strip_html = f"""
        <div class="quadrant-overlay-strip" style="display:flex; gap:12px; flex-wrap:wrap; padding:8px 12px; background:var(--surface); border:1px solid var(--border); border-radius:6px; margin-bottom:14px; font-size:11.5px; color:var(--text);">
          <span>🧭 <strong>4-Quadrant Macro</strong>: <strong style="color:#38bdf8;">{html.escape(_q_state)}</strong> ({html.escape(_q_z)})</span>
          <span>📊 <strong>확률분포</strong>: {html.escape(_qp_txt)}</span>
          <span>🛡️ <strong>Safe-Haven ETF 비중</strong>: <strong style="color:#2ea043;">{html.escape(_sh_w or '0.0%')}</strong> {html.escape(_sh_etfs)}</span>
          <span>💱 <strong>동적 USD/KRW FX 헤지</strong>: <strong style="color:#e3b341;">{html.escape(_fx_h or 'N/A')}</strong></span>
        </div>"""
    else:
        quadrant_strip_html = """
        <div class="quadrant-overlay-strip" style="display:flex; gap:12px; flex-wrap:wrap; padding:8px 12px; background:var(--surface); border:1px solid var(--border); border-radius:6px; margin-bottom:14px; font-size:11.5px; color:var(--muted);">
          <span>🧭 <strong>4-Quadrant Macro &amp; Multi-Asset Overlay</strong>: Q1 Goldilocks / Q2 Reflation / Q3 Stagflation / Q4 Deflation-Bust 엔진 및 동적 USD/KRW FX 헤지·CME/CBOT 선물-ETF 라우팅 대기 (차기 파이프라인 실행 시 실시간 텔레메트리 반영)</span>
        </div>"""

    if ensemble.decoupling_status:
        dec_status = ensemble.decoupling_status
        dec_corr = ensemble.decoupling_corr or "-"
        dec_class = "neg" if any(k in dec_status.upper() for k in ["DECOUP", "DECOUPLING", "DECOUPLED"]) else "pos"
        dec_cell = (
            f'<div class="macro-item macro-item-decoupling tooltip-wrapper" tabindex="0" onclick="toggleTooltip(this, event)" role="button" aria-label="한미 증시 동조화 지표 설명">'
            f'<span class="ml">🇺🇸/🇰🇷 한·미 동조화 상태 <span class="info-icon">ℹ️</span></span>'
            f'<span class="mv {dec_class}">{dec_status} (상관: {dec_corr})</span>'
            f'<div class="tooltip-content">{tooltip_text}</div>'
            f'</div>'
        )
        dec_badge_html = f'<span class="badge" style="color:#e3b341; border-color:#e3b341; background:#e3b34120;">⚡ Decoupled ({dec_status})</span>' if "DECOUP" in dec_status.upper() else f'<span class="badge" style="color:#38bdf8; border-color:#38bdf8; background:#38bdf820;">🔗 Coupled (상관: {dec_corr})</span>'
    else:
        dec_cell = (
            f'<div class="macro-item macro-item-decoupling tooltip-wrapper" tabindex="0" onclick="toggleTooltip(this, event)" role="button" aria-label="한미 증시 동조화 지표 설명">'
            f'<span class="ml">🇺🇸/🇰🇷 한·미 동조화 상태 <span class="info-icon">ℹ️</span></span>'
            f'<span class="mv">미분석</span>'
            f'<div class="tooltip-content">{tooltip_text}</div>'
            f'</div>'
        )
        dec_badge_html = '<span class="badge" style="color:#38bdf8; border-color:#38bdf8; background:#38bdf820;">🔗 Coupled (S&amp;P500 ⟷ KOSPI)</span>'

    macro_html = f"""
    <div class="macro-grid">
      {dec_cell}
      {_macro_cell("S&amp;P500 20d Ret", ensemble.sp500_return, _FALLBACKS["sp500"], ret_class(ensemble.sp500_return or "0%"))}
      {_macro_cell("KOSPI 20d Ret", kr_20d_ret, "+0.422% / day", ret_class(kr_20d_ret))}
      {_macro_cell("VIX 공포지수", ensemble.vix, _FALLBACKS["vix"])}
      {_macro_cell("USD/KRW 환율", ensemble.usdkrw, _FALLBACKS["usdkrw"])}
      {_macro_cell("US 10Y 국채금리", ensemble.us10y, _FALLBACKS["us10y"])}
      {_macro_cell("KR 10Y 국채금리", ensemble.kr10y, _FALLBACKS["kr10y"])}
      {_macro_cell("WTI 국제유가", ensemble.wti, _FALLBACKS["wti"])}
      {_macro_cell("GLD ETF", ensemble.gold, _FALLBACKS["gold"])}
      <div class="macro-item"><span class="ml">최대허용배분</span><span class="mv pos">{ensemble.max_allocation or '85.0%'}</span></div>
      <div class="macro-item"><span class="ml">목표 현금비중</span><span class="mv">{target_cash_disp}</span></div>
    </div>"""

    # ── Tab: Portfolio (HRP) ──
    portfolio_data = portfolio_data or _generate_fallback_portfolio(ensemble)
    cap_num_parsed, cap_src_ccy = parse_money_amount_and_currency(
        portfolio_data.total_capital or "100,000,000 KRW",
        default_currency="KRW",
    )
    portfolio_total_capital_display = format_usd_with_krw(
        cap_num_parsed if cap_num_parsed is not None else 100_000_000.0,
        src_currency=cap_src_ccy,
        fx_rate=display_fx_rate,
    )
    portfolio_allocated_display = format_usd_with_krw(
        portfolio_data.allocated_capital or "50,000,000",
        src_currency=cap_src_ccy,
        fx_rate=display_fx_rate,
    )
    portfolio_cash_display = format_usd_with_krw(
        portfolio_data.remaining_cash or "50,000,000",
        src_currency=cap_src_ccy,
        fx_rate=display_fx_rate,
    )
    portfolio_rows_html = ""
    chart_labels = []
    chart_weights = []
    market_weights = {"KOSPI": 0.0, "KOSDAQ": 0.0, "SP500": 0.0, "NASDAQ": 0.0, "RUSSELL2000": 0.0, "CASH": 0.0}

    if portfolio_data and portfolio_data.rows:
        _w_sum_kpi = 0.0
        _ret_weighted_acc = 0.0
        _vol_weighted_acc = 0.0
        for idx, port_r in enumerate(portfolio_data.rows):
            rc = ret_class(port_r.expected_return)
            symbol_link = make_stock_link(port_r.symbol, port_r.market)
            leland_tag = '<span class="badge-healthy">🟢 BUY (New Entry)</span>' if idx < 10 else '<span class="badge-fallback">🟡 HOLD (Within &plusmn;2.5%)</span>'
            amt_disp = format_usd_with_krw(
                port_r.amount,
                src_currency=cap_src_ccy,
                fx_rate=display_fx_rate,
            )
            amt_cell = amt_disp if amt_disp != "N/A" else html.escape(str(port_r.amount))
            portfolio_rows_html += f"""
            <tr>
              <td class="rank">#{port_r.rank}</td>
              <td class="symbol">{symbol_link}</td>
              <td class="name">{html.escape(port_r.name)}</td>
              <td>{MARKET_FLAGS.get(port_r.market, '')} {port_r.market}</td>
              <td class="{rc}">{port_r.expected_return}</td>
              <td>{port_r.volatility}</td>
              <td class="pos">{port_r.weight}</td>
              <td>{amt_cell}</td>
              <td>{leland_tag}</td>
            </tr>"""
            w_float = safe_float(port_r.weight)
            r_float = _as_float(str(port_r.expected_return or "").replace("%", "").replace("+", "").strip())
            v_float = _as_float(str(port_r.volatility or "").replace("%", "").strip())
            if w_float > 0:
                if r_float is not None:
                    _ret_weighted_acc += w_float * r_float
                if v_float is not None:
                    _vol_weighted_acc += w_float * v_float
                _w_sum_kpi += w_float
            chart_labels.append(port_r.name)
            chart_weights.append(w_float)
            m_key = port_r.market if port_r.market else "UNKNOWN"
            market_weights[m_key] = market_weights.get(m_key, 0.0) + w_float

        if _w_sum_kpi > 0:
            _avg_20d_ret = _ret_weighted_acc / _w_sum_kpi
            _avg_vol = _vol_weighted_acc / _w_sum_kpi
            port_exp_ret_disp = f"{_avg_20d_ret:+.2f}% <span style='font-size:11px; color:var(--muted);'>(20D 가중)</span>"
            port_vol_disp = f"{_avg_vol:.2f}% <span style='font-size:11px; color:var(--muted);'>(종목 가중)</span>"
            port_rv_disp = f"{(_avg_20d_ret / _avg_vol):.2f} <span style='font-size:11px; color:var(--muted);'>(20D R/V)</span>" if _avg_vol > 0 else "N/A"
        else:
            port_exp_ret_disp, port_vol_disp, port_rv_disp = "N/A", "N/A", "N/A"

        sum_alloc_w = sum(chart_weights)
        rem_cash_val = safe_float(portfolio_data.remaining_cash_pct) if portfolio_data.remaining_cash_pct else max(0.0, 100.0 - sum_alloc_w)
        if sum_alloc_w + rem_cash_val > 100.0 or rem_cash_val <= 0:
            rem_cash_val = max(0.0, round(100.0 - sum_alloc_w, 2))

        if rem_cash_val > 0:
            market_weights["CASH"] = round(rem_cash_val, 2)
            chart_labels.append("Remaining Cash")
            chart_weights.append(round(rem_cash_val, 2))
    else:
        portfolio_rows_html = '<tr><td colspan="9" class="empty">포트폴리오 배분 데이터 없음</td></tr>'
        port_exp_ret_disp, port_vol_disp, port_rv_disp = "N/A", "N/A", "N/A"

    # Real PIT 95% Daily VaR / CVaR from M3 unscaled benchmark when present
    _pit_su = _load_unscaled_summary(STOCK_UNIVERSE_M3_BENCHMARK_PATH)
    _pit_ov = (_pit_su or {}).get("portfolio_overall") or {}
    _var95_val = _as_float(_pit_ov.get("var_95_pct"))
    _cvar95_val = _as_float(_pit_ov.get("cvar_95_pct"))
    pit_var_cvar_disp = f"-{_var95_val:.2f}% / -{_cvar95_val:.2f}% (30Y 일간 실측)" if (_var95_val is not None and _cvar95_val is not None) else "동적 EVT-GPD 상한 적용 (포트폴리오 미축적)"

    # Dynamic Milestone 4 Slippage Map from cov_diag
    _m4_default_bps = {
        "KOSPI": ("🇰🇷", cov_diag["m4_market_bps"].get("KOSPI", "미측정 (기본모델)")),
        "KOSDAQ": ("🇰🇷", cov_diag["m4_market_bps"].get("KOSDAQ", "미측정 (기본모델)")),
        "SP500": ("🇺🇸", cov_diag["m4_market_bps"].get("SP500", "미측정 (기본모델)")),
        "NASDAQ": ("🇺🇸", cov_diag["m4_market_bps"].get("NASDAQ", "미측정 (기본모델)")),
        "RUSSELL2000": ("🇺🇸", cov_diag["m4_market_bps"].get("RUSSELL2000", "미측정 (기본모델)")),
    }
    slippage_grid_cells = "\n          ".join(
        f'<div style="background:var(--surface2); padding:6px 10px; border-radius:4px; border:1px solid var(--border);">{flg} <strong>{mkt_k}</strong>: {html.escape(val_s)}</div>'
        for mkt_k, (flg, val_s) in _m4_default_bps.items()
    )
    slippage_header_right = f"실측 평균 슬리피지: {html.escape(cov_diag['m4_avg_slippage'])} ({cov_diag['m4_samples']:,}샘플 · {html.escape(cov_diag['m4_window'])})" if cov_diag.get("has_m4") else "슬리피지 피드백 대기 (trade_logs.db)"

    # ── Tab: Surge ──
    horizons = sorted(set(sec.horizon for sec in surge_sections), key=lambda h: int(match_hz.group()) if (match_hz := re.search(r"\d+", h)) else 0) if surge_sections else ["1일", "3일", "5일", "10일", "20일", "60일", "120일"]
    surge_tabs_nav = ""
    surge_tabs_content = ""
    for i, hz in enumerate(horizons):
        active = "active" if i == 0 else ""
        surge_tabs_nav += f'<button class="hz-tab {active}" data-hz="{hz}" onclick="switchHz(this)">{hz}</button>'
        hz_sections_surge = [s for s in surge_sections if s.horizon == hz]
        panels = ""
        for mkt in active_markets_ordered:
            s_surge = next((sec for sec in hz_sections_surge if sec.market == mkt), None)
            flag = MARKET_FLAGS.get(mkt, "")
            rows_html = ""
            if s_surge and s_surge.rows:
                for sr in s_surge.rows:
                    prob = safe_float(sr.probability)
                    bar_w = min(100, int(prob))
                    color = "#2ea043" if prob >= 20 else "#d29922" if prob >= 10 else "#8b949e"
                    prob_label = f"{sr.probability}%" if sr.probability.lower() not in ("nan", "none") else "N/A"
                    symbol_link = make_stock_link(sr.symbol, mkt)
                    rows_html += f"""
              <tr>
                <td class="rank">#{sr.rank}</td>
                <td class="symbol">{symbol_link}</td>
                <td class="name">{html.escape(sr.name)}</td>
                <td>
                  <div class="prob-bar">
                    <div class="prob-fill" style="width:{bar_w}%;background:{color}"></div>
                    <span class="prob-label" style="color:{color}">{prob_label}</span>
                  </div>
                </td>
              </tr>"""
            if not rows_html:
                rows_html = '<tr><td colspan="4" class="empty">데이터 없음</td></tr>'
            panels += f"""
          <div class="market-panel" data-market="{mkt}">
            <h3 class="market-title">{flag} {mkt}</h3>
            <div class="table-wrap">
              <table>
                <thead><tr><th>순위</th><th>종목코드</th><th>종목명</th><th>급등확률 (≥20%)</th></tr></thead>
                <tbody>{rows_html}</tbody>
              </table>
            </div>
          </div>"""
        display = "block" if i == 0 else "none"
        surge_tabs_content += f"""
    <div class="hz-content" data-hz="{hz}" style="display:{display}">
      <div class="filter-bar">
        {_b_btns(f'surge-hz-{hz}')}
      </div>
      <div id="surge-hz-{hz}-panels">
        {panels}
      </div>
    </div>"""

    # ── Tab: VCP ──
    vcp_by_market: dict[str, list[VcpRow]] = {}
    for vr in vcp_rows:
        vcp_by_market.setdefault(vr.market, []).append(vr)

    vcp_panels = ""
    for mkt in active_markets_ordered:
        flag = MARKET_FLAGS.get(mkt, "")
        rows_vcp = vcp_by_market.get(mkt, [])
        rows_html = ""
        for vr in rows_vcp:
            checks = [
                f'<span class="chk {"ok" if vr.ma50 else "no"}">MA50</span>',
                f'<span class="chk {"ok" if vr.ma200 else "no"}">MA200</span>',
                f'<span class="chk {"ok" if vr.near_high else "no"}">고점근접</span>',
                f'<span class="chk {"ok" if vr.vol_declining else "no"}">거래량↓</span>',
            ]
            score_val = int(vr.score.split("/")[0]) if vr.score else 0
            score_color = "#2ea043" if score_val >= 90 else "#d29922" if score_val >= 70 else "#8b949e"
            symbol_link = make_stock_link(vr.symbol, mkt)
            rows_html += f"""
            <tr>
              <td class="rank">#{vr.rank}</td>
              <td class="symbol">{symbol_link}</td>
              <td class="name">{html.escape(vr.name)}</td>
              <td><span style="color:{score_color};font-weight:600">{vr.score}</span></td>
              <td>{vr.current_range}</td>
              <td class="contraction">{vr.contraction}</td>
              <td>{"".join(checks)}</td>
            </tr>"""
        if not rows_html:
            rows_html = '<tr><td colspan="7" class="empty">패턴 없음</td></tr>'
        vcp_panels += f"""
      <div class="market-panel" data-market="{mkt}">
        <h3 class="market-title">{flag} {mkt}</h3>
        <div class="table-wrap">
          <table>
            <thead><tr>
              <th>순위</th><th>종목코드</th><th>종목명</th>
              <th>점수</th><th>현재범위</th><th>수축 패턴</th><th>조건</th>
            </tr></thead>
            <tbody>{rows_html}</tbody>
          </table>
        </div>
      </div>"""

    # ── Tab: Lead-Lag ──
    lag_by_market: dict[str, list[LeadLagRow]] = {}
    for lr in follower_rows:
        lag_by_market.setdefault(lr.market, []).append(lr)

    lag_panels = ""
    for mkt in active_markets_ordered:
        flag = MARKET_FLAGS.get(mkt, "")
        rows_ll = lag_by_market.get(mkt, [])
        rows_html = ""
        for lr in rows_ll:
            rc = ret_class(lr.score)
            symbol_link = make_stock_link(lr.symbol, mkt)
            rows_html += f"""
            <tr>
              <td class="rank">#{lr.rank}</td>
              <td class="symbol">{symbol_link}</td>
              <td class="name">{html.escape(lr.name)}</td>
              <td class="{rc}">{lr.score}</td>
            </tr>"""
        if not rows_html:
            rows_html = '<tr><td colspan="4" class="empty">데이터 없음</td></tr>'
        lag_panels += f"""
      <div class="market-panel" data-market="{mkt}">
        <h3 class="market-title">{flag} {mkt}</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>순위</th><th>종목코드</th><th>종목명</th><th>예상수익률</th></tr></thead>
            <tbody>{rows_html}</tbody>
          </table>
        </div>
      </div>"""

    # Leader section
    leader_rows_html = ""
    for ldr in leader_rows[:10]:
        rc = ret_class(ldr.score)
        symbol_link = make_stock_link(ldr.symbol, getattr(ldr, 'market', 'KOSPI'))
        leader_rows_html += f"""
        <tr>
          <td class="rank">#{ldr.rank}</td>
          <td class="symbol">{symbol_link}</td>
          <td class="name">{html.escape(ldr.name)}</td>
          <td class="{rc}">{ldr.score}</td>
        </tr>"""

    # ── Tab: VCP ML ──
    vcp_ml_sections = vcp_ml_sections or []
    vcp_ml_horizons = sorted(set(sec.horizon for sec in vcp_ml_sections), key=lambda h: int(match_hz.group()) if (match_hz := re.search(r"\d+", h)) else 0) if vcp_ml_sections else ["1일", "3일", "5일", "10일", "20일", "60일", "120일"]
    vcp_ml_tabs_nav = ""
    vcp_ml_tabs_content = ""
    for i, hz in enumerate(vcp_ml_horizons):
        active = "active" if i == 0 else ""
        vcp_ml_tabs_nav += f'<button class="hz-tab {active}" data-hz="{hz}" onclick="switchHz(this)">{hz}</button>'
        hz_sections_vcp = [s for s in vcp_ml_sections if s.horizon == hz]
        panels = ""
        for mkt in active_markets_ordered:
            s_vcp = next((sec for sec in hz_sections_vcp if sec.market == mkt), None)
            flag = MARKET_FLAGS.get(mkt, "")
            rows_html = ""
            if s_vcp and s_vcp.rows:
                for vml in s_vcp.rows:
                    prob = safe_float(vml.probability)
                    bar_w = min(100, int(prob))
                    color = "#2ea043" if prob >= 20 else "#d29922" if prob >= 10 else "#8b949e"
                    prob_label = f"{vml.probability}%" if vml.probability.lower() not in ("nan", "none") else "N/A"
                    symbol_link = make_stock_link(vml.symbol, mkt)
                    rows_html += f"""
            <tr>
              <td class="rank">#{vml.rank}</td>
              <td class="symbol">{symbol_link}</td>
              <td class="name">{html.escape(vml.name)}</td>
              <td>
                <div class="prob-bar">
                  <div class="prob-fill" style="width:{bar_w}%;background:{color}"></div>
                  <span class="prob-label" style="color:{color}">{prob_label}</span>
                </div>
              </td>
            </tr>"""
            if not rows_html:
                rows_html = '<tr><td colspan="4" class="empty">데이터 없음</td></tr>'
            panels += f"""
        <div class="market-panel" data-market="{mkt}">
          <h3 class="market-title">{flag} {mkt}</h3>
          <div class="table-wrap">
            <table>
              <thead><tr><th>순위</th><th>종목코드</th><th>종목명</th><th>급등확률 (≥20%)</th></tr></thead>
              <tbody>{rows_html}</tbody>
            </table>
          </div>
        </div>"""

        display_style = "display: block;" if i == 0 else "display: none;"
        vcp_ml_tabs_content += f"""
    <div class="hz-content" data-hz="{hz}" style="{display_style}">
      <div class="filter-bar">
        {_b_btns(f'vcp_ml-hz-{hz}')}
      </div>
      <div id="vcp_ml-hz-{hz}-panels">
        {panels}
      </div>
    </div>"""

    # ── Tab: Regression ──
    reg_sections = reg_sections or []
    reg_horizons = sorted(set(sec.horizon for sec in reg_sections), key=lambda h: int(match_hz.group()) if (match_hz := re.search(r"\d+", h)) else 0) if reg_sections else ["1d", "5d", "20d", "60d"]
    reg_tabs_nav = ""
    reg_tabs_content = ""
    for i, hz in enumerate(reg_horizons):
        active = "active" if i == 0 else ""
        reg_tabs_nav += f'<button class="hz-tab {active}" data-hz="{hz}" onclick="switchHz(this)">{hz}</button>'
        hz_sections_reg = [s for s in reg_sections if s.horizon == hz]
        panels = ""
        for mkt in active_markets_ordered:
            s_reg = next((sec for sec in hz_sections_reg if sec.market in [mkt, "S&P " + mkt, mkt.replace("SP", "S&P")]), None)
            flag = MARKET_FLAGS.get(mkt, "")
            rows_html = ""
            if s_reg and s_reg.rows:
                for reg_row in s_reg.rows:
                    rc = ret_class(reg_row.expected_return)
                    symbol_link = make_stock_link(reg_row.symbol, mkt)
                    rows_html += f"""
            <tr>
              <td class="rank">#{reg_row.rank}</td>
              <td class="symbol">{symbol_link}</td>
              <td class="name">{html.escape(reg_row.name)}</td>
              <td class="{rc}">{reg_row.expected_return}</td>
            </tr>"""
            if not rows_html:
                rows_html = '<tr><td colspan="4" class="empty">데이터 없음</td></tr>'
            panels += f"""
        <div class="market-panel" data-market="{mkt}">
          <h3 class="market-title">{flag} {mkt}</h3>
          <div class="table-wrap">
            <table>
              <thead><tr><th>순위</th><th>종목코드</th><th>종목명</th><th>예상수익률 ({hz})</th></tr></thead>
              <tbody>{rows_html}</tbody>
            </table>
          </div>
        </div>"""

        display_style = "display: block;" if i == 0 else "display: none;"
        reg_tabs_content += f"""
    <div class="hz-content" data-hz="{hz}" style="{display_style}">
      <div class="filter-bar">
        {_b_btns(f'reg-hz-{hz}')}
      </div>
      <div id="reg-hz-{hz}-panels">
        {panels}
      </div>
    </div>"""

    # ── Tab: Stat-Arb ──
    stat_arb_rows_html = ""
    stat_arb_banner = ""
    if stat_arb_rows:
        for sa_r in stat_arb_rows:
            z_val = safe_float(sa_r.z_score)
            z_class = "pos" if z_val > 0 else "neg"
            stat_arb_rows_html += f"""
            <tr>
              <td class="symbol"><strong>{html.escape(sa_r.pair)}</strong></td>
              <td class="{z_class}">{sa_r.z_score}</td>
              <td>{sa_r.correlation}</td>
              <td>{sa_r.beta}</td>
              <td><span class="badge">{sa_r.signal}</span></td>
            </tr>"""
    else:
        stat_arb_banner = build_tab_status_banner(strategy_name="Stat-Arb Cointegration", market="전체", status_type="no_pairs")
        stat_arb_rows_html = '<tr><td colspan="5" class="empty">조건을 만족하는 공적분 페어가 없습니다</td></tr>'

    # ── Tab: Sector Rotation ──
    sector_panels = ""
    for mkt in active_markets_ordered:
        flag = MARKET_FLAGS.get(mkt, "")
        rows_html = ""
        mkt_sector_rows = [sec_r for sec_r in (sector_rows or []) if sec_r.market == mkt]
        if mkt_sector_rows:
            for sec_r in mkt_sector_rows:
                symbol_link = make_stock_link(sec_r.symbol, mkt)
                rows_html += f"""
            <tr>
              <td class="rank">#{sec_r.rank}</td>
              <td class="symbol">{symbol_link}</td>
              <td class="name">{html.escape(sec_r.name)}</td>
              <td>{MARKET_FLAGS.get(sec_r.market, '')} {sec_r.market}</td>
              <td><span class="badge">{sec_r.sector}</span></td>
              <td class="pos">{sec_r.score}</td>
            </tr>"""
        else:
            rows_html = '<tr><td colspan="6" class="empty">데이터 없음</td></tr>'

        sector_panels += f"""
    <div class="market-panel" data-market="{mkt}">
      <h3 class="market-title">{flag} {mkt}</h3>
      <div class="table-wrap">
        <table>
          <thead><tr>
            <th>순위</th><th>종목코드</th><th>종목명</th><th>시장</th><th>표준 GICS 섹터</th><th>섹터 스코어</th>
          </tr></thead>
          <tbody>{rows_html}</tbody>
        </table>
      </div>
    </div>"""

    # ── Tab: RIM Valuation ──
    rim_panels = ""
    for mkt in active_markets_ordered:
        flag = MARKET_FLAGS.get(mkt, "")
        mkt_rim_rows = [rim_r for rim_r in (rim_rows or []) if rim_r.market == mkt]
        banner_html = ""
        if mkt_rim_rows:
            rows_html = ""
            for rim_r in mkt_rim_rows:
                symbol_link = make_stock_link(rim_r.symbol, mkt)
                p_cell = format_metric_cell(rim_r.price, kind="currency")
                iv_cell = format_metric_cell(rim_r.intrinsic_value, kind="currency")
                disc_cell = format_metric_cell(rim_r.discount, kind="pct")
                roe_raw_cell = format_metric_cell(rim_r.roe_raw, kind="pct", highlight_positive=False)
                roe_adj_cell = format_metric_cell(rim_r.roe_adj, kind="pct", highlight_positive=False)
                eq_cell = format_metric_cell(rim_r.eq, kind="pct", highlight_positive=False)
                filter_disp = format_metric_cell(rim_r.filter_tags, kind="badge") if rim_r.filter_tags else '<span class="badge-na">-</span>'
                score_display = format_metric_cell(rim_r.rim_score or rim_r.score, kind="score")
                rows_html += f"""
            <tr>
              <td class="rank">#{rim_r.rank}</td>
              <td class="symbol">{symbol_link}</td>
              <td class="name">{html.escape(rim_r.name)}</td>
              <td>{p_cell}</td>
              <td class="pos">{iv_cell}</td>
              <td>{disc_cell}</td>
              <td>{roe_raw_cell}</td>
              <td>{roe_adj_cell}</td>
              <td>{eq_cell}</td>
              <td>{filter_disp}</td>
              <td class="score">{score_display}</td>
            </tr>"""
        else:
            banner_html = build_tab_status_banner(strategy_name="RIM 가치평가 (Residual Income Model)", market=mkt, status_type="empty", reason_code="NO_FUNDAMENTAL_DATA")
            rows_html = '<tr><td colspan="11" class="empty">데이터 없음 (재무데이터 미비 또는 적격 RIM 대상 종목 없음)</td></tr>'

        rim_panels += f"""
    <div class="market-panel" data-market="{mkt}">
      <h3 class="market-title">{flag} {mkt}</h3>
      {banner_html}
      <div class="table-wrap">
        <table>
          <thead><tr>
            <th>순위</th><th>종목코드</th><th>종목명</th><th>현재가</th><th>RIM 적정가(V0)</th><th>안전마진(할인율)</th><th>ROE(보고)</th><th>ROE(조정)</th><th>EQ</th><th>필터</th><th>RIM 스코어</th>
          </tr></thead>
          <tbody>{rows_html}</tbody>
        </table>
      </div>
    </div>"""

    # ── Helper: build per-market panels for simple strategy tables ──
    def _build_simple_panels(
        rows_list: list,
        panel_id: str,
        col_header: str,
        score_attr: str = "score",
        score_class: str = "pos",
        strategy_name: str = "",
        missing_reason_code: str = "",
    ) -> str:
        panels_html = ""
        for mkt in active_markets_ordered:
            flag = MARKET_FLAGS.get(mkt, "")
            mkt_rows = [r for r in (rows_list or []) if r.market == mkt]
            banner_html = ""
            if mkt_rows:
                rows_html = ""
                for row in mkt_rows:
                    sym_link = make_stock_link(row.symbol, mkt)
                    score_val = getattr(row, score_attr, row.score)
                    score_cell = format_metric_cell(score_val, kind="score")
                    rows_html += f"""
            <tr>
              <td class="rank">#{row.rank}</td>
              <td class="symbol">{sym_link}</td>
              <td class="name">{html.escape(row.name)}</td>
              <td>{MARKET_FLAGS.get(row.market, "")} {row.market}</td>
              <td class="{score_class}">{score_cell}</td>
            </tr>"""
            else:
                st_name = strategy_name or col_header
                banner_html = build_tab_status_banner(
                    strategy_name=st_name,
                    market=mkt,
                    status_type="empty",
                    reason_code=missing_reason_code or "INSUFFICIENT_PRICE_HISTORY",
                )
                rows_html = '<tr><td colspan="5" class="empty">데이터 없음</td></tr>'

            panels_html += f"""
    <div class="market-panel" data-market="{mkt}">
      <h3 class="market-title">{flag} {mkt}</h3>
      {banner_html}
      <div class="table-wrap">
        <table>
          <thead><tr>
            <th>순위 ↕</th><th>종목코드 ↕</th><th>종목명 ↕</th><th>시장 ↕</th><th>{col_header} ↕</th>
          </tr></thead>
          <tbody>{rows_html}</tbody>
        </table>
      </div>
    </div>"""
        return panels_html

    lstm_panels  = _build_simple_panels(lstm_rows or [],   "lstm",  "LSTM 스코어", strategy_name="Strict Causal LSTM", missing_reason_code="INSUFFICIENT_PRICE_HISTORY")
    event_panels = _build_simple_panels(event_rows or [], "event", "이벤트 스코어", strategy_name="Event-Driven 촉매", missing_reason_code="NO_CORPORATE_FILING")
    mq_panels    = _build_simple_panels(mq_rows or [],    "mq",    "MQ 스코어", strategy_name="Momentum Quality Factor", missing_reason_code="NO_FUNDAMENTAL_DATA")
    iv_panels    = _build_simple_panels(iv_rows or [],    "iv",    "IV Skew 스코어", strategy_name="Options IV Skew", missing_reason_code="NO_OPTIONS_CHAIN")
    flow_panels  = _build_simple_panels(flow_rows or [],  "flow",  "수급 스코어", strategy_name="Order Flow Imbalance", missing_reason_code="INSUFFICIENT_PRICE_HISTORY")
    reversal_panels = _build_simple_panels(reversal_rows or [], "reversal", "반전 스코어", strategy_name="Short-Term Reversal", missing_reason_code="INSUFFICIENT_PRICE_HISTORY")
    arm_panels    = _build_simple_panels(arm_rows or [],    "arm",    "ARM 스코어", strategy_name="Analyst Revision Momentum", missing_reason_code="NO_FUNDAMENTAL_DATA")
    card_panels   = _build_simple_panels(card_rows or [],   "card",   "CARD 스코어", strategy_name="Cross-Asset Regime Divergence", missing_reason_code="STRATEGY_SIGNAL_NEUTRAL")
    latr_panels   = _build_simple_panels(latr_rows or [],   "latr",   "LATR 스코어", strategy_name="Liquidity-Adjusted Tail Risk", missing_reason_code="INSUFFICIENT_PRICE_HISTORY")
    ifs_panels    = _build_simple_panels(ifs_rows or [],    "ifs",    "외인/투신 수급 스코어", strategy_name="외인/투신 수급 강도", missing_reason_code="INSUFFICIENT_PRICE_HISTORY")
    supplychain_panels = _build_simple_panels(supply_chain_rows or [], "supplychain", "밸류체인 스코어", strategy_name="Supply Chain Momentum", missing_reason_code="NO_SUPPLY_CHAIN_MAPPING")
    sentiment_panels   = _build_simple_panels(sentiment_rows or [],   "sentiment",   "NLP 감성 스코어", strategy_name="NLP Sentiment Engine", missing_reason_code="NO_CORPORATE_FILING")
    neutralized_panels = _build_simple_panels(factor_neutralized_rows or [], "neutralized", "순수 알파 스코어", strategy_name="Factor Neutralized Alpha", missing_reason_code="STRATEGY_SIGNAL_NEUTRAL")
    voltarget_panels   = _build_simple_panels(vol_target_rows or [],   "voltarget",   "변동성 타겟 스코어", strategy_name="Volatility Targeting", missing_reason_code="STRATEGY_SIGNAL_NEUTRAL")
    microstructure_panels = _build_simple_panels(microstructure_rows or [], "microstructure", "미시구조 스코어", strategy_name="Microstructure Imbalance", missing_reason_code="INSUFFICIENT_PRICE_HISTORY")
    accruals_panels       = _build_simple_panels(accruals_quality_rows or [], "accruals", "회계 품질 스코어", strategy_name="Accruals Quality Anomaly", missing_reason_code="NO_FUNDAMENTAL_DATA")
    shortsqueeze_panels   = _build_simple_panels(short_squeeze_rows or [], "shortsqueeze", "숏스퀴즈 스코어", strategy_name="Short Squeeze Catalyst", missing_reason_code="INSUFFICIENT_PRICE_HISTORY")
    valueup_panels        = _build_simple_panels(valueup_catalyst_rows or [], "valueup", "Value-Up 스코어", strategy_name="Value-Up & Shareholder Yield", missing_reason_code="NO_FUNDAMENTAL_DATA")
    trendeff_panels       = _build_simple_panels(trend_efficiency_rows or [], "trendeff", "추세 효율성 스코어", strategy_name="Kaufman Trend Efficiency", missing_reason_code="INSUFFICIENT_PRICE_HISTORY")
    gammasqueeze_panels   = _build_simple_panels(gamma_squeeze_rows or [], "gammasqueeze", "감마 스퀴즈 스코어", strategy_name="Options Gamma Squeeze", missing_reason_code="NO_OPTIONS_CHAIN")
    insider_panels        = _build_simple_panels(insider_buying_rows or [], "insider", "내부자 매수 스코어", strategy_name="Insider Buying Tracker", missing_reason_code="NO_INSIDER_FILING")
    darkpool_panels       = _build_simple_panels(darkpool_rows or [], "darkpool", "다크풀 수급 스코어", strategy_name="Darkpool & HFT Flow", missing_reason_code="NON_US_MARKET_SCOPE")
    tonedrift_panels      = _build_simple_panels(earnings_tone_drift_rows or [], "tonedrift", "어닝 톤 드리프트 스코어", strategy_name="Earnings Call Tone Drift", missing_reason_code="NO_EARNINGS_TRANSCRIPT")
    dualcorrection_panels = _build_simple_panels(dual_correction_rows or [], "dualcorrection", "Dual Correction 스코어", strategy_name="Dual Correction Regime", missing_reason_code="INSUFFICIENT_PRICE_HISTORY")
    indexrebalance_panels = _build_simple_panels(index_rebalance_rows or [], "indexrebalance", "Index Rebalance 스코어", strategy_name="Index Rebalance Flow", missing_reason_code="INSUFFICIENT_UNIVERSE_DATA")
    overnightgap_panels   = _build_simple_panels(overnight_gap_rows or [], "overnightgap", "Overnight Gap Reversal 스코어", strategy_name="Overnight Gap Reversal", missing_reason_code="INSUFFICIENT_PRICE_HISTORY")
    crossasset_panels     = _build_simple_panels(cross_asset_rows or [], "crossasset", "Cross-Asset Spillover 스코어", strategy_name="Cross-Asset Spillover Momentum", missing_reason_code="INSUFFICIENT_PRICE_HISTORY")
    gnn_panels            = _build_simple_panels(supply_chain_gnn_rows or [], "gnn", "Supply Chain GNN 스코어", strategy_name="Supply Chain GNN", missing_reason_code="NO_SUPPLY_CHAIN_MAPPING")
    rangeexpansion_panels = _build_simple_panels(range_expansion_rows or [], "rangeexpansion", "Range Expansion 스코어", strategy_name="Range Expansion Breakout", missing_reason_code="INSUFFICIENT_PRICE_HISTORY")

    # JSON strings for Chart.js safely serialized to prevent XSS
    hrp_labels_json = _safe_json(chart_labels)
    hrp_weights_json = _safe_json(chart_weights)
    mkt_labels_json = _safe_json(list(market_weights.keys()))
    mkt_weights_json = _safe_json([round(v, 2) for v in market_weights.values()])

    strategy_hub_html = _build_strategy_hub_html()
    mobile_bottom_nav_html = _build_mobile_bottom_nav_html()
    krx_pulse, krx_text, us_pulse, us_text = _get_initial_market_status()

    try:
        _all_stocks_list = json.loads(all_stocks_universe_json) if all_stocks_universe_json else []
    except Exception:
        _all_stocks_list = []
    all_stocks_summary_universe = [s for s in _all_stocks_list if isinstance(s, dict) and s.get("sym") in summary_syms]
    all_stocks_summary_universe_json = _safe_json(all_stocks_summary_universe)

    # ── Multi-Page Pre-Rendered Blocks ──
    scenario_mkt_btns_html = "\n      ".join(
        f'<button class="filter-btn" onclick="filterScenarioMarket(this,\'{m}\')">{MARKET_FLAGS.get(m, "🌐")} {m} (TOP 20)</button>'
        for m in active_markets_ordered
    )
    style_content = REPORT_STYLE_HTML
    rendered_index_body = render_index_body(
        _FALLBACKS=_FALLBACKS,
        _b_btns=_b_btns,
        _macro_cell=_macro_cell,
        active_markets_ordered=active_markets_ordered,
        backtest_note_html=backtest_note_html,
        backtest_rows_html=backtest_rows_html,
        benchmark_30year_html=benchmark_30year_html,
        card_content=card_content,
        crisis_badge_html=crisis_badge_html,
        dec_badge_html=dec_badge_html,
        dec_cell=dec_cell,
        ensemble=ensemble,
        ensemble_panels=ensemble_panels,
        global_market_hub_html=global_market_hub_html,
        global_asset_utility_html=global_asset_utility_html,
        health_monitor_html=health_monitor_html,
        history_html=history_html,
        honest_30year_html=honest_30year_html,
        kr_20d_ret=kr_20d_ret,
        kr_color=kr_color,
        kr_label=kr_label,
        kr_regime_raw=kr_regime_raw,
        kr_weights_html=kr_weights_html,
        krx_pulse=krx_pulse,
        krx_text=krx_text,
        macro_score_col=macro_score_col,
        macro_score_disp=macro_score_disp,
        now_kst=now_kst,
        pit_var_cvar_disp=pit_var_cvar_disp,
        port_exp_ret_disp=port_exp_ret_disp,
        port_rv_disp=port_rv_disp,
        port_vol_disp=port_vol_disp,
        portfolio_allocated_display=portfolio_allocated_display,
        portfolio_cash_display=portfolio_cash_display,
        portfolio_data=portfolio_data,
        portfolio_rows_html=portfolio_rows_html,
        portfolio_total_capital_display=portfolio_total_capital_display,
        preloaded_backtest_table_html=preloaded_backtest_table_html,
        quadrant_strip_html=quadrant_strip_html,
        rationale_html=rationale_html,
        regime_matrix_rows_html=regime_matrix_rows_html,
        regime_summary_rows_html=regime_summary_rows_html,
        report_date=report_date,
        scenario_mkt_btns_html=scenario_mkt_btns_html,
        slippage_grid_cells=slippage_grid_cells,
        slippage_header_right=slippage_header_right,
        target_cash_disp=target_cash_disp,
        us_color=us_color,
        us_label=us_label,
        us_pulse=us_pulse,
        us_regime_raw=us_regime_raw,
        us_text=us_text,
        us_weights_html=us_weights_html,
        vix_gate_color=vix_gate_color,
        vix_gate_status=vix_gate_status,
        weights_html=weights_html,
    )
    rendered_index_body_summary = rendered_index_body.replace(ensemble_panels, ensemble_panels_summary)
    rendered_row2_body = render_row2_body(
        _b_btns=_b_btns,
        accruals_panels=accruals_panels,
        arm_panels=arm_panels,
        card_panels=card_panels,
        crossasset_panels=crossasset_panels,
        darkpool_panels=darkpool_panels,
        dualcorrection_panels=dualcorrection_panels,
        event_panels=event_panels,
        flow_panels=flow_panels,
        gammasqueeze_panels=gammasqueeze_panels,
        gnn_panels=gnn_panels,
        ifs_panels=ifs_panels,
        indexrebalance_panels=indexrebalance_panels,
        insider_panels=insider_panels,
        iv_panels=iv_panels,
        lag_panels=lag_panels,
        latr_panels=latr_panels,
        leader_rows_html=leader_rows_html,
        lstm_panels=lstm_panels,
        microstructure_panels=microstructure_panels,
        mq_panels=mq_panels,
        neutralized_panels=neutralized_panels,
        overnightgap_panels=overnightgap_panels,
        rangeexpansion_panels=rangeexpansion_panels,
        reg_tabs_content=reg_tabs_content,
        reg_tabs_nav=reg_tabs_nav,
        reversal_panels=reversal_panels,
        rim_panels=rim_panels,
        sector_panels=sector_panels,
        sentiment_panels=sentiment_panels,
        shortsqueeze_panels=shortsqueeze_panels,
        stat_arb_banner=stat_arb_banner,
        stat_arb_rows_html=stat_arb_rows_html,
        supplychain_panels=supplychain_panels,
        surge_tabs_content=surge_tabs_content,
        surge_tabs_nav=surge_tabs_nav,
        tonedrift_panels=tonedrift_panels,
        trendeff_panels=trendeff_panels,
        valueup_panels=valueup_panels,
        vcp_ml_tabs_content=vcp_ml_tabs_content,
        vcp_ml_tabs_nav=vcp_ml_tabs_nav,
        vcp_panels=vcp_panels,
        voltarget_panels=voltarget_panels,
    )
    rendered_script_body = render_dashboard_script(
        all_stocks_universe_json=all_stocks_universe_json,
        backtest_chart_ensemble_json=backtest_chart_ensemble_json,
        backtest_chart_kospi_json=backtest_chart_kospi_json,
        backtest_chart_labels_json=backtest_chart_labels_json,
        backtest_chart_sp500_json=backtest_chart_sp500_json,
        backtest_series_names=backtest_series_names,
        hrp_labels_json=hrp_labels_json,
        hrp_weights_json=hrp_weights_json,
        mkt_labels_json=mkt_labels_json,
        mkt_weights_json=mkt_weights_json,
        scenario_universe_json=scenario_universe_json,
    )
    rendered_script_body_summary = rendered_script_body.replace(
        all_stocks_universe_json, all_stocks_summary_universe_json
    )
    rendered_drawer_body = STOCK_DRAWER_HTML
    rendered_bottom_body = render_bottom_body(
        mobile_bottom_nav_html=mobile_bottom_nav_html,
        strategy_hub_html=strategy_hub_html,
    )
    return locals()


def build_html(*args, **kwargs) -> str:
    """Backward-compatible entry point returning index.html content."""
    ctx = _prepare_report_context(*args, **kwargs)
    return build_index_html(ctx, is_executive_summary=False)


generate_html = build_html
