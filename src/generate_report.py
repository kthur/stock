#!/usr/bin/env python3
"""
generate_report.py — Stock Prediction Dashboard HTML Generator

Thin CLI entrypoint and compatibility facade delegating parsing, benchmarking,
templates, and context preparation to the modular `src.reporting` package.

Usage:
    python -m src.generate_report
    python -m src.generate_report --result-dir path/to/result --out gh-pages/index.html
"""
from __future__ import annotations

import argparse
import html
import json
import logging
from pathlib import Path
from typing import Optional

from src.report_multipage import MARKET_FLAGS, build_all_pages, build_index_html
from src.reporting.benchmarks import (
    _BENCHMARKS_ROOT,
    HONEST_30YEAR_CRISIS_PATH,
    MULTI_ASSET_30YEAR_CRISIS_PATH,
    STOCK_UNIVERSE_M3_CRISIS_PATH,
    _build_mobile_bottom_nav_html,
    _build_strategy_hub_html,
    _generate_catalyst_chips,
    _get_initial_market_status,
    _parse_score_num,
    HIST_30YR_BEFORE_BENCHMARK_PATH,
    HIST_30YR_M3_BENCHMARK_PATH,
    HONEST_30YEAR_ANNUAL_PATH,
    HONEST_30YEAR_BENCHMARK_PATH,
    MULTI_ASSET_30YEAR_ANNUAL_PATH,
    MULTI_ASSET_30YEAR_BENCHMARK_PATH,
    OFFICIAL_30YEAR_BENCHMARK_PATH,
    PAPER_TRADING_REPORT_PATH,
    STOCK_UNIVERSE_BEFORE_BENCHMARK_PATH,
    STOCK_UNIVERSE_M3_ANNUAL_PATH,
    STOCK_UNIVERSE_M3_BENCHMARK_PATH,
    StrategyHealthInfo,
    _as_float,
    _fmt_pct,
    _fmt_ratio,
    _load_csv_dict_rows,
    _load_unscaled_summary,
    build_30year_benchmark_dashboard_html,
    build_history_section,
    build_honest_30year_suite_html,
    build_strategy_health_monitor_html,
    build_tab_status_banner,
    format_metric_cell,
    parse_coverage_diagnostics,
    parse_strategy_coverage_report,
)
from src.reporting.context import _prepare_report_context, build_html, generate_html
from src.reporting.parsers import (
    _CORE_ORDER,
    _INTL_ORDER,
    KNOWN_ALL_MKTS,
    REGIME_INFO,
    EnsembleData,
    EnsembleMarket,
    EnsembleRow,
    LeadLagRow,
    PortfolioAllocationData,
    PortfolioRow,
    RegRow,
    RegSection,
    RimRow,
    SectorRow,
    SimpleStrategyRow,
    StatArbRow,
    SurgeRow,
    SurgeSection,
    VcpRow,
    _generate_fallback_portfolio,
    _read,
    _safe_json,
    format_telegram_alert_summary,
    largest_remainder_round,
    make_stock_link,
    parse_accruals_quality,
    parse_arm_factor,
    parse_card_factor,
    parse_cross_asset_spillover,
    parse_darkpool,
    parse_dual_correction,
    parse_earnings_tone_drift,
    parse_ensemble,
    parse_event_driven,
    parse_factor_neutralized,
    parse_gamma_squeeze,
    parse_index_rebalance,
    parse_insider_buying,
    parse_inst_foreign_sector,
    parse_iv_skew,
    parse_latr_factor,
    parse_lead_lag,
    parse_lstm,
    parse_microstructure,
    parse_mq_factor,
    parse_order_flow,
    parse_overnight_gap,
    parse_portfolio_allocation,
    parse_range_expansion,
    parse_regression,
    parse_rim,
    parse_sector,
    parse_sentiment,
    parse_short_squeeze,
    parse_short_term_reversal,
    parse_stat_arb,
    parse_supply_chain,
    parse_supply_chain_gnn,
    parse_surge,
    parse_trend_efficiency,
    parse_valueup_catalyst,
    parse_vcp,
    parse_vcp_ml,
    parse_vol_target,
    ret_class,
    safe_float,
)

logger = logging.getLogger(__name__)


def main(args_list: Optional[list[str]] = None):
    parser = argparse.ArgumentParser(description="Generate stock prediction HTML dashboard")
    parser.add_argument("--result-dir", default="result", help="Directory with result txt files")
    parser.add_argument("--out", default="gh-pages/index.html", help="Output HTML file path")
    args = parser.parse_args(args_list)

    result_dir = Path(args.result_dir).resolve()
    out_path = Path(args.out).resolve()

    # Prevent path traversal outside repository root
    project_root = Path(__file__).resolve().parent.parent
    if not (result_dir.is_relative_to(project_root) or result_dir.is_relative_to(Path.cwd())):
        logger.warning(f"result_dir {result_dir} is outside working directory.")
    if not (out_path.is_relative_to(project_root) or out_path.is_relative_to(Path.cwd())):
        logger.warning(f"out_path {out_path} is outside working directory.")

    ensemble = parse_ensemble(_read(result_dir / "ensemble_predictions.txt"))
    surge_date, surge_sections = parse_surge(_read(result_dir / "surge_predictions.txt"))
    vcp_date, vcp_rows = parse_vcp(_read(result_dir / "vcp_patterns.txt"))
    lag_date, follower_rows, leader_rows = parse_lead_lag(_read(result_dir / "lead_lag_predictions.txt"))
    vcp_ml_date, vcp_ml_sections = parse_vcp_ml(_read(result_dir / "vcp_ml_predictions.txt"))
    reg_date, reg_sections = parse_regression(_read(result_dir / "pipeline_result.txt"))
    lstm_date, lstm_rows = parse_lstm(_read(result_dir / "lstm_predictions.txt"))
    stat_arb_date, stat_arb_rows = parse_stat_arb(_read(result_dir / "stat_arb_predictions.txt"))
    sector_date, sector_rows = parse_sector(_read(result_dir / "sector_predictions.txt"))
    rim_date, rim_rows = parse_rim(_read(result_dir / "rim_predictions.txt"))
    portfolio_data = parse_portfolio_allocation(_read(result_dir / "portfolio_allocation.txt"), ensemble)
    event_date, event_rows = parse_event_driven(_read(result_dir / "event_driven_predictions.txt"))
    mq_date, mq_rows = parse_mq_factor(_read(result_dir / "mq_factor_predictions.txt"))
    iv_date, iv_rows = parse_iv_skew(_read(result_dir / "iv_skew_predictions.txt"))
    flow_date, flow_rows = parse_order_flow(_read(result_dir / "order_flow_predictions.txt"))
    reversal_date, reversal_rows = parse_short_term_reversal(_read(result_dir / "short_term_reversal_predictions.txt"))
    arm_date, arm_rows = parse_arm_factor(_read(result_dir / "arm_factor_predictions.txt"))
    card_date, card_rows = parse_card_factor(_read(result_dir / "card_factor_predictions.txt"))
    latr_date, latr_rows = parse_latr_factor(_read(result_dir / "latr_factor_predictions.txt"))
    ifs_date, ifs_rows = parse_inst_foreign_sector(_read(result_dir / "inst_foreign_sector_predictions.txt"))
    sc_date, supply_chain_rows = parse_supply_chain(_read(result_dir / "supply_chain_predictions.txt"))
    sent_date, sentiment_rows = parse_sentiment(_read(result_dir / "sentiment_predictions.txt"))
    fn_date, factor_neutralized_rows = parse_factor_neutralized(_read(result_dir / "factor_neutralized_predictions.txt"))
    vt_date, vol_target_rows = parse_vol_target(_read(result_dir / "vol_target_predictions.txt"))
    micro_date, microstructure_rows = parse_microstructure(_read(result_dir / "microstructure_predictions.txt"))
    aq_date, accruals_quality_rows = parse_accruals_quality(_read(result_dir / "accruals_quality_predictions.txt"))
    sq_date, short_squeeze_rows = parse_short_squeeze(_read(result_dir / "short_squeeze_predictions.txt"))
    vu_date, valueup_catalyst_rows = parse_valueup_catalyst(_read(result_dir / "valueup_catalyst_predictions.txt"))
    te_date, trend_efficiency_rows = parse_trend_efficiency(_read(result_dir / "trend_efficiency_predictions.txt"))
    gs_date, gamma_squeeze_rows = parse_gamma_squeeze(_read(result_dir / "gamma_squeeze_predictions.txt"))
    ib_date, insider_buying_rows = parse_insider_buying(_read(result_dir / "insider_buying_predictions.txt"))
    dp_text = _read(result_dir / "darkpool_predictions.txt") or _read(result_dir / "hft_order_flow_predictions.txt")
    dp_date, darkpool_rows = parse_darkpool(dp_text)
    etd_date, earnings_tone_drift_rows = parse_earnings_tone_drift(_read(result_dir / "earnings_tone_drift_predictions.txt"))
    dc_date, dual_correction_rows = parse_dual_correction(_read(result_dir / "dual_correction_predictions.txt"))
    ir_date, index_rebalance_rows = parse_index_rebalance(_read(result_dir / "index_rebalance_predictions.txt"))
    og_date, overnight_gap_rows = parse_overnight_gap(_read(result_dir / "overnight_gap_predictions.txt"))
    cas_date, cross_asset_rows = parse_cross_asset_spillover(_read(result_dir / "cross_asset_spillover_predictions.txt"))
    scgnn_date, supply_chain_gnn_rows = parse_supply_chain_gnn(_read(result_dir / "supply_chain_gnn_predictions.txt"))
    reb_date, range_expansion_rows = parse_range_expansion(_read(result_dir / "range_expansion_predictions.txt"))
    cov_text = _read(result_dir / "strategy_data_coverage_report.txt")

    # Build stock universe for Scenario Simulator (TOP stocks per market)
    from src.core.sector_rotation import SectorRotationEngine

    GICS_ELASTICITY_MAP = {
        'Information Technology': {'key': 'semi', 'elas': {'fx': 0.6, 'wti': -0.2, 'rate': -0.4, 'vix': -0.3}},
        'Health Care': {'key': 'bio', 'elas': {'fx': 0.1, 'wti': -0.1, 'rate': -0.5, 'vix': 0.2}},
        'Financials': {'key': 'fin', 'elas': {'fx': -0.2, 'wti': 0.1, 'rate': 0.7, 'vix': -0.2}},
        'Energy': {'key': 'energy', 'elas': {'fx': -0.1, 'wti': 0.9, 'rate': 0.2, 'vix': -0.1}},
        'Materials': {'key': 'materials', 'elas': {'fx': 0.2, 'wti': 0.6, 'rate': 0.1, 'vix': -0.3}},
        'Industrials': {'key': 'industrials', 'elas': {'fx': 0.5, 'wti': -0.4, 'rate': 0.0, 'vix': -0.3}},
        'Consumer Discretionary': {'key': 'auto', 'elas': {'fx': 0.4, 'wti': -0.3, 'rate': -0.3, 'vix': -0.4}},
        'Consumer Staples': {'key': 'staples', 'elas': {'fx': -0.4, 'wti': -0.5, 'rate': 0.1, 'vix': 0.3}},
        'Utilities': {'key': 'utilities', 'elas': {'fx': -0.6, 'wti': -0.7, 'rate': -0.3, 'vix': 0.4}},
        'Communication Services': {'key': 'comm', 'elas': {'fx': -0.1, 'wti': -0.1, 'rate': -0.2, 'vix': 0.1}},
        'Real Estate': {'key': 'reit', 'elas': {'fx': -0.2, 'wti': -0.2, 'rate': -0.8, 'vix': -0.2}},
    }

    scen_universe = []
    for m in ensemble.markets:
        mkt = m.market
        for r in m.rows[:15]:
            raw_sec = getattr(r, 'sector_rotation', 'General')
            gics = SectorRotationEngine.normalize_sector(raw_sec, symbol=r.symbol, name=r.name)
            sec_cfg = GICS_ELASTICITY_MAP.get(gics, GICS_ELASTICITY_MAP['Consumer Staples'])
            key = sec_cfg['key']
            elas = sec_cfg['elas']

            # Parse score string (e.g. "68.5%") to float [0, 1]
            try:
                score_num = float(r.score.replace("%", "").strip()) / 100.0
            except Exception:
                score_num = 0.5

            scen_universe.append({
                "sym": r.symbol,
                "name": r.name,
                "mkt": mkt,
                "sec": gics,
                "base": score_num,
                "key": key,
                "elas": elas
            })

    scenario_universe_json = _safe_json(scen_universe)

    # Build complete all_stocks_universe for Instant AutoComplete Search & 37-Factor Drawer lookup
    all_stocks_universe = []
    seen_syms = set()
    for m in ensemble.markets:
        mkt = m.market
        for r in m.rows[:15]:
            if r.symbol not in seen_syms:
                seen_syms.add(r.symbol)
                factors_list = [
                    r.reg, r.surge, r.lead_lag, r.vcp_rule, r.vcp_ml,
                    r.lstm, r.stat_arb, r.sector_rotation, r.rim_valuation, r.event_driven,
                    r.mq_factor, r.iv_skew, r.order_flow, r.short_term_reversal, r.arm_factor,
                    r.card_factor, r.latr_factor, r.inst_foreign_sector, r.supply_chain, r.sentiment,
                    r.factor_neutralized, r.vol_target, r.microstructure, r.accruals_quality, r.short_squeeze,
                    r.valueup_catalyst, r.trend_efficiency, r.gamma_squeeze, r.insider_buying, r.darkpool,
                    r.earnings_tone_drift, r.cross_asset_spillover, r.supply_chain_gnn, r.range_expansion, r.dual_correction,
                    r.index_rebalance, r.overnight_gap
                ]
                import urllib.parse
                factors_encoded = urllib.parse.quote(_safe_json(factors_list))
                all_stocks_universe.append({
                    "sym": r.symbol,
                    "name": r.name,
                    "mkt": mkt,
                    "score": r.score,
                    "ret": r.expected_return,
                    "factors": factors_encoded
                })
    all_stocks_universe_json = _safe_json(all_stocks_universe)

    # ── Honest Unscaled 30-Year Simulation Suite (loaded strictly from CSV/JSON artifacts) ──
    def _cum_curve_from_annual_csv(csv_path: Path) -> tuple[list[str], list[float]]:
        rows_csv = _load_csv_dict_rows(csv_path)
        if not rows_csv:
            return [], []
        lbls = ["Start"]
        vals = [0.0]
        comp = 1.0
        for row_c in rows_csv:
            yr = str(row_c.get("year") or "").strip()
            nr = _as_float(row_c.get("net_return_pct"))
            if not yr or nr is None:
                continue
            comp *= (1.0 + nr / 100.0)
            lbls.append(yr)
            vals.append(round((comp - 1.0) * 100.0, 2))
        return lbls, vals

    ma_lbls, ma_vals = _cum_curve_from_annual_csv(MULTI_ASSET_30YEAR_ANNUAL_PATH)
    su_lbls, su_vals = _cum_curve_from_annual_csv(STOCK_UNIVERSE_M3_ANNUAL_PATH)
    hn_lbls, hn_vals = _cum_curve_from_annual_csv(HONEST_30YEAR_ANNUAL_PATH)

    backtest_chart_labels = ma_lbls or su_lbls or hn_lbls
    n_pts = len(backtest_chart_labels)
    def _align_series(src_lbls: list[str], src_vals: list[float]) -> list[float]:
        if not n_pts or not src_lbls:
            return [0.0] * n_pts
        m_map = dict(zip(src_lbls, src_vals))
        last = 0.0
        out = []
        for lb in backtest_chart_labels:
            if lb in m_map:
                last = m_map[lb]
            out.append(last)
        return out

    backtest_chart_ensemble = _align_series(ma_lbls, ma_vals)
    backtest_chart_sp500 = _align_series(su_lbls, su_vals)
    backtest_chart_kospi = _align_series(hn_lbls, hn_vals)
    def _series_cagr_text(summary_path: Path) -> str:
        sdata = _load_unscaled_summary(summary_path) or {}
        c_val = _as_float((sdata.get("portfolio_overall") or {}).get("cagr_pct"))
        return f"{c_val:.2f}%" if c_val is not None else "N/A"

    # [CI-P1-2] Remove hardcoded deprecated 13.82% fallback; report N/A if benchmark JSON unavailable
    backtest_series_names = (
        f"🌐 46종 Multi-Asset 30Y 실측 (Net CAGR {_series_cagr_text(MULTI_ASSET_30YEAR_BENCHMARK_PATH)})",
        f"🧬 106종 PIT 주식유니버스 M3 (Net CAGR {_series_cagr_text(STOCK_UNIVERSE_M3_BENCHMARK_PATH)})",
        f"📊 18개 지수 Global TAA Honest (Net CAGR {_series_cagr_text(HONEST_30YEAR_BENCHMARK_PATH)})",
    )

    real_suites_specs = [
        ("🏆 37대 동적 앙상블 · 46종 Multi-Asset + 4Q Macro (Unscaled 30Y)", MULTI_ASSET_30YEAR_BENCHMARK_PATH, True),
        ("🧬 37대 동적 앙상블 · 106종 PIT 주식유니버스 (M1~M4 After)", STOCK_UNIVERSE_M3_BENCHMARK_PATH, True),
        ("🔬 106종 PIT 주식유니버스 Baseline (Before M1~M4)", STOCK_UNIVERSE_BEFORE_BENCHMARK_PATH, False),
        ("📊 18개 글로벌 지수 Honest TAA (1996~2026 Unscaled)", HONEST_30YEAR_BENCHMARK_PATH, False),
        ("🌍 5대 시장 Historical TAA (M1~M4 After)", HIST_30YR_M3_BENCHMARK_PATH, False),
        ("🌍 5대 시장 Historical TAA Baseline (Before)", HIST_30YR_BEFORE_BENCHMARK_PATH, False),
    ]
    p_rows = []
    for label_s, json_p, is_hl in real_suites_specs:
        sdata = _load_unscaled_summary(json_p)
        if not sdata:
            continue
        ov = sdata.get("portfolio_overall") or {}
        s_sharpe = _as_float(ov.get("sharpe_ratio"))
        s_mdd = _as_float(ov.get("max_drawdown_pct"))
        s_win = _as_float(ov.get("win_rate_pct"))
        s_cagr = _as_float(ov.get("cagr_pct"))
        row_style = ' style="font-weight:700; background:rgba(56, 189, 248, 0.12); color:#38bdf8;"' if is_hl else ''
        p_rows.append(
            f'<tr{row_style}><td>{html.escape(label_s)}</td>'
            f'<td class="pos">{_fmt_ratio(s_sharpe)}</td>'
            f'<td class="neg">{_fmt_pct(s_mdd)}</td>'
            f'<td>{_fmt_pct(s_win, 2)}</td>'
            f'<td class="pos">{_fmt_pct(s_cagr, 2, True)}</td></tr>'
        )
    if not p_rows:
        p_rows.append('<tr><td colspan="5" style="text-align:center; color:var(--muted);">Unscaled benchmark artifacts 없음</td></tr>')
    preloaded_backtest_table_html = "\n".join(p_rows)

    backtest_chart_labels_json = _safe_json(backtest_chart_labels)
    backtest_chart_ensemble_json = _safe_json(backtest_chart_ensemble)
    backtest_chart_sp500_json = _safe_json(backtest_chart_sp500)
    backtest_chart_kospi_json = _safe_json(backtest_chart_kospi)

    # ── Backtest summary: dynamic table rows from backtest_summary.json ──
    backtest_rows_html = ""
    backtest_note_html = ""
    bt_path = result_dir / "backtest_summary.json"
    if bt_path.exists():
        try:
            bt_data = json.loads(bt_path.read_text(encoding="utf-8"))
            if bt_data.get("insufficient_data"):
                bt_note = bt_data.get("note", "")
                backtest_note_html = (f"📌 <strong>실측 데이터 축적 단계</strong>: "
                                      f"아직 실현 수익률(outcome)이 충분히 축적되지 않았습니다. "
                                      f"예측 저장 후 {bt_data.get('horizon_days', 20)} 거래일이 경과한 관측이 "
                                      f"{bt_data.get('min_days', 10)}일치 이상 쌓이면 실측 성과가 자동 표시됩니다. "
                                      f"현재까지 실측 성과는 없으며, 아래 수치는 어떤 전략도 기대 수익률을 보증하지 않습니다.<br>")
                if bt_note:
                    backtest_note_html += f"<span style='color:var(--muted);'>ℹ️ {bt_note}</span><br>"
                backtest_rows_html = """
            <tr><td colspan="5" style="text-align:center; color:var(--muted); padding:24px;">
              ⏳ <strong>실측 백테스트 성과 축적 중</strong><br>
              <span style="font-size:12px;">실제 예측 기록 기반 성과가 쌓이기 전까지 어떤 수치도 표시되지 않습니다.
              (하드코딩된 기대수익률을 표시하지 않습니다)</span>
            </td></tr>"""
            else:
                bt_strats = bt_data.get("strategies", {})
                bt_rows = []
                for strat_name, m in bt_strats.items():
                    sharpe = m.get("sharpe_ratio", 0.0)
                    mdd = m.get("max_drawdown_pct", 0.0)
                    win = m.get("win_rate_pct", 0.0)
                    cagr = m.get("annualized_return_pct", 0.0)
                    sharpe_cls = "pos" if sharpe > 0 else "neg"
                    mdd_cls = "neg" if mdd < 0 else "pos"
                    cagr_cls = "pos" if cagr > 0 else "neg"
                    bt_rows.append(
                        f"<tr><td>{strat_name}</td>"
                        f"<td class=\"{sharpe_cls}\">{sharpe:.2f}</td>"
                        f"<td class=\"{mdd_cls}\">{mdd:+.1f}%</td>"
                        f"<td>{win:.1f}%</td>"
                        f"<td class=\"{cagr_cls}\">{cagr:+.1f}%</td></tr>"
                    )
                if bt_rows:
                    backtest_rows_html = "\n".join(bt_rows)
                    backtest_note_html = (
                        f"📌 <strong>검증 기간</strong>: 실현 수익률 기반 {bt_data.get('dates_used', '?')} 거래일, "
                        f"종목 {bt_data.get('symbols_used', '?')}개, 관측 {bt_data.get('outcome_rows', '?')}건 "
                        f"(Top {bt_data.get('top_n', 10)} 등가중, {bt_data.get('horizon_days', 20)}일 보유)<br>"
                    )
                else:
                    backtest_rows_html = ('<tr><td colspan="5" style="text-align:center; '
                                          'color:var(--muted);">측정 가능한 전략이 아직 없습니다.</td></tr>')
        except Exception as _bt_e:
            logger.warning(f"[generate_report] backtest_summary.json parse failed: {_bt_e}")
    if not backtest_rows_html:
        backtest_rows_html = ('<tr><td colspan="5" style="text-align:center; '
                              'color:var(--muted);">백테스트 데이터 없음</td></tr>')

    history_html = build_history_section(result_dir)

    # Calling _prepare_report_context below


    out_dir = out_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Prepare context once
    ctx = _prepare_report_context(
        ensemble,
        surge_date, surge_sections,
        vcp_date, vcp_rows,
        lag_date, follower_rows, leader_rows,
        vcp_ml_sections=vcp_ml_sections,
        reg_sections=reg_sections,
        portfolio_data=portfolio_data,
        lstm_rows=lstm_rows,
        stat_arb_rows=stat_arb_rows,
        sector_rows=sector_rows,
        rim_rows=rim_rows,
        event_rows=event_rows,
        mq_rows=mq_rows,
        iv_rows=iv_rows,
        flow_rows=flow_rows,
        reversal_rows=reversal_rows,
        arm_rows=arm_rows,
        card_rows=card_rows,
        latr_rows=latr_rows,
        ifs_rows=ifs_rows,
        supply_chain_rows=supply_chain_rows,
        sentiment_rows=sentiment_rows,
        factor_neutralized_rows=factor_neutralized_rows,
        vol_target_rows=vol_target_rows,
        microstructure_rows=microstructure_rows,
        accruals_quality_rows=accruals_quality_rows,
        short_squeeze_rows=short_squeeze_rows,
        valueup_catalyst_rows=valueup_catalyst_rows,
        trend_efficiency_rows=trend_efficiency_rows,
        gamma_squeeze_rows=gamma_squeeze_rows,
        insider_buying_rows=insider_buying_rows,
        darkpool_rows=darkpool_rows,
        earnings_tone_drift_rows=earnings_tone_drift_rows,
        dual_correction_rows=dual_correction_rows,
        index_rebalance_rows=index_rebalance_rows,
        overnight_gap_rows=overnight_gap_rows,
        cross_asset_rows=cross_asset_rows,
        supply_chain_gnn_rows=supply_chain_gnn_rows,
        range_expansion_rows=range_expansion_rows,
        scenario_universe_json=scenario_universe_json,
        all_stocks_universe_json=all_stocks_universe_json,
        preloaded_backtest_table_html=preloaded_backtest_table_html,
        backtest_chart_labels_json=backtest_chart_labels_json,
        backtest_chart_ensemble_json=backtest_chart_ensemble_json,
        backtest_chart_sp500_json=backtest_chart_sp500_json,
        backtest_chart_kospi_json=backtest_chart_kospi_json,
        backtest_rows_html=backtest_rows_html,
        backtest_note_html=backtest_note_html,
        history_html=history_html,
        strategy_coverage_report_text=cov_text,
        backtest_series_names=backtest_series_names,
    )

    # 2. Write all 7 static pages
    gen_files = build_all_pages(ctx, out_dir, out_path=out_path)
    print(f"[generate_report] Multi-Page Static Architecture deployed to: {out_dir.resolve()}")
    for key, fpath in gen_files.items():
        kb = fpath.stat().st_size // 1024
        print(f"  - {fpath.name:24s}: {kb:4d} KB")


if __name__ == "__main__":
    main()
