"""
src/pipeline/ensemble_risk_stage.py — Concurrent Strategy Scoring, Macro Risk & Ensemble Stage

Extracted from src/run_pipeline.py: runs AlphaStrategyExecutor (Strategies 10-37),
coverage diagnostics, 2D macro indicator validation, RiskManager/CrisisDetector
gating, rolling meta-retrainer, attribution analysis, Black-Litterman preview,
and produces the merged ensemble ranking DataFrame.
"""
from __future__ import annotations

import gc
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

from src.pipeline.market_data_loader import (
    _notify_telegram,
    _prepare_lagged_fundamentals_df,
    detect_shared_series_corruption,
)
from src.risk.position_sizing import PortfolioAllocator

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))
_repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def run_ensemble_and_risk_stage(state: Dict[str, Any]) -> Dict[str, Any]:
    """Execute concurrent multi-factor strategies, dynamic ensemble, and risk gating."""
    cfg = state["cfg"]
    universe = state["universe"]
    symbol_market = state["symbol_market"]
    result_dir = state["result_dir"]
    date_str = state["date_str"]
    pred_limit = state["pred_limit"]
    storage = state.get("storage")
    price_db = state.get("price_db")
    model = state.get("model")
    scorer = state["scorer"]
    regime_detector = state.get("regime_detector")
    current_run_id = state.get("current_run_id")
    previous_run_id = state.get("previous_run_id")
    indicator_infer = state.get("indicator_infer")
    indicator_train = state.get("indicator_train")
    infer_data_dict = state["infer_data_dict"]
    infer_fund_cache = state.get("infer_fund_cache")
    df_rim_input = state.get("df_rim_input")
    fund_df_lagged = state.get("fund_df_lagged")
    res_df = state.get("res_df")
    surge_df = state.get("surge_df")
    lead_lag_df = state.get("lead_lag_df")
    vcp_results = state.get("vcp_results")
    vcp_ml_df = state.get("vcp_ml_df")
    stat_arb_df = state.get("stat_arb_df")
    sector_df = state.get("sector_df")
    rim_df = state.get("rim_df")
    slippage_metrics = state.get("slippage_metrics")
    db_path_trade = state.get("db_path_trade")
    _all_u_syms = state.get("_all_u_syms")
    current_2d_regime = state.get("current_2d_regime", "BULL_LOW_VOL")
    current_2d_regime_probs = state.get("current_2d_regime_probs")
    current_regime = state.get("current_regime", 0)
    current_regime_label = state.get("current_regime_label", "BULL_LOW_VOL")
    us_2d_regime = state.get("us_2d_regime", current_2d_regime)
    kr_2d_regime = state.get("kr_2d_regime", current_2d_regime)
    decoupling_status = state.get("decoupling_status", "COUPLED")
    decoupling_info = state.get("decoupling_info")
    max_alloc = state.get("max_alloc", 0.90)
    oms_engine = state.get("oms_engine")
    order_plans = state.get("order_plans")
    # Define KST timestamp for all strategy write functions (must be before strategies 10-14)
    kst_now_str = datetime.now(KST).strftime('%Y-%m-%d %H:%M KST')

    from src.pipeline.prediction_reporter import save_strategy_predictions_report as _ext_save_report

    def _save_strategy_predictions_report(
        df_strat: pd.DataFrame,
        score_col: str,
        title: str,
        output_filename: str,
        score_header: str = "Score",
        header_width: int = 14
    ) -> None:
        _ext_save_report(
            df_strat=df_strat,
            score_col=score_col,
            title=title,
            output_filename=output_filename,
            result_dir=result_dir,
            universe=universe,
            pred_limit=pred_limit,
            score_header=score_header,
            header_width=header_width,
            kst_now_str=kst_now_str,
        )

    # =========================================================================
    # Phase 10-Parallel: Concurrent Multi-Factor Strategy Scoring Engine (Modular Architecture)
    # =========================================================================
    from src.pipeline.strategy_executor import AlphaStrategyExecutor, PipelineStrategyContext

    _strat_ctx = PipelineStrategyContext(
        universe=universe,
        infer_data_dict=infer_data_dict,
        cfg=cfg,
        indicator_infer=indicator_infer if 'indicator_infer' in locals() else None,
        df_rim_input=df_rim_input if ('df_rim_input' in locals() and df_rim_input is not None and not df_rim_input.empty) else None,
        infer_fund_cache=infer_fund_cache if 'infer_fund_cache' in locals() else None,
        storage=storage if 'storage' in locals() else None,
        model=model if 'model' in locals() else None,
        current_2d_regime=current_2d_regime if 'current_2d_regime' in locals() else None,
        res_df=res_df if ('res_df' in locals() and res_df is not None and not res_df.empty) else None,
        date_str=date_str if 'date_str' in locals() else None,
        pred_limit=pred_limit,
        result_dir=result_dir,
    )

    _strat_executor = AlphaStrategyExecutor()
    _strat_result = _strat_executor.execute_all(_strat_ctx, fallback_on_error=False)
    _raw_strat_outputs = _strat_result.raw_outputs

    # Expose shared context variables for downstream compatibility
    m5_sentiment_metrics_list = _strat_result.m5_sentiment_metrics_list
    sector_mapping = _strat_result.sector_mapping
    _arm_fund = _strat_result.arm_fund
    symbols_list = _strat_ctx.symbols_list
    eff_filings = _strat_ctx.eff_filings

    # Strategy individual output DataFrames
    event_df = _strat_result.get('event')
    mq_df = _strat_result.get('mq')
    iv_skew_df = _strat_result.get('iv_skew')
    order_flow_df = _strat_result.get('order_flow')
    reversal_df = _strat_result.get('reversal')
    arm_df = _strat_result.get('arm')
    card_df = _strat_result.get('card')
    latr_df = _strat_result.get('latr')
    inst_foreign_sector_df = _strat_result.get('inst_foreign_sector')
    supply_chain_df = _strat_result.get('supply_chain')
    sentiment_df = _strat_result.get('sentiment')
    factor_neutralized_df = _strat_result.get('factor_neutralized')
    vol_target_df = _strat_result.get('vol_target')
    microstructure_df = _strat_result.get('microstructure')
    accruals_quality_df = _strat_result.get('accruals_quality')
    short_squeeze_df = _strat_result.get('short_squeeze')
    valueup_catalyst_df = _strat_result.get('valueup_catalyst')
    trend_efficiency_df = _strat_result.get('trend_efficiency')
    gamma_squeeze_df = _strat_result.get('gamma_squeeze')
    insider_buying_df = _strat_result.get('insider_buying')
    earnings_tone_drift_df = _strat_result.get('earnings_tone_drift')
    darkpool_df = _strat_result.get('darkpool')
    dual_correction_df = _strat_result.get('dual_correction')
    index_rebalance_df = _strat_result.get('index_rebalance')
    overnight_gap_df = _strat_result.get('overnight_gap_reversal')
    cross_asset_spillover_df = _strat_result.get('cross_asset_spillover')
    supply_chain_gnn_df = _strat_result.get('supply_chain_gnn')
    range_expansion_breakout_df = _strat_result.get('range_expansion_breakout')
    cross_market_micro_momentum_df = _strat_result.get('cross_market_micro_momentum')
    stealth_accumulation_df = _strat_result.get('stealth_accumulation')
    vpin_toxicity_df = _strat_result.get('vpin_toxicity')
    macro_stress_spillover_df = _strat_result.get('macro_stress_spillover')
    sue_sur_decay_df = _strat_result.get('sue_sur_decay')
    sentiment_divergence_df = _strat_result.get('sentiment_divergence')
    fcf_velocity_df = _strat_result.get('fcf_velocity')
    lstm_df_for_ens = _strat_result.get('lstm')

    # Backfill realized outcomes for previously stored ensemble predictions so that
    # rolling Sharpe weighting & calibrator fitting operate on real realized returns.
    try:
        _outcome_updated = storage.update_ensemble_outcomes(
            prices_getter=price_db.get_prices, horizon=20, days=240
        )
        if _outcome_updated > 0:
            logger.info(f"[OUTCOME] Backfilled realized returns for {_outcome_updated} ensemble predictions.")
    except Exception as _oc_e:
        logger.warning(f"[OUTCOME] Outcome backfill skipped: {_oc_e}")

    # Calculate rolling Sharpes for all strategies if strategy_returns exists
    strategy_returns = {}
    try:
        hist_df = storage.get_ensemble_predictions_history(days=90)
        if hist_df is not None and not hist_df.empty:
            for strat, col in [
                ('regression', 'reg_score'), ('surge', 'surge_score'), ('lead_lag', 'll_score'),
                ('vcp_rule', 'vcp_rule_score'), ('vcp_ml', 'vcp_ml_score'), ('lstm', 'lstm_score'),
                ('stat_arb', 'stat_arb_score'), ('sector_rotation', 'sector_score'),
                ('rim_valuation', 'rim_score'), ('event_driven', 'event_score'),
                ('mq_factor', 'mq_score'), ('iv_skew', 'iv_skew_score'),
                ('order_flow', 'order_flow_score'), ('short_term_reversal', 'reversal_score'),
                ('arm_factor', 'arm_score'),
                ('card_factor', 'card_score'),
                ('latr_factor', 'latr_score'),
                ('inst_foreign_sector', 'inst_foreign_sector_score'),
                ('supply_chain', 'supply_chain_score'),
                ('sentiment', 'sentiment_score'),
                ('factor_neutralized', 'factor_neutralized_score'),
                ('vol_target', 'vol_target_score'),
                ('microstructure', 'microstructure_score'),
                ('accruals_quality', 'accruals_quality_score'),
                ('short_squeeze', 'short_squeeze_score'),
                ('valueup_catalyst', 'valueup_catalyst_score'),
                ('trend_efficiency', 'trend_efficiency_score'),
                ('gamma_squeeze', 'gamma_squeeze_score'),
                ('insider_buying', 'insider_buying_score'),
                ('darkpool', 'darkpool_score'),
                ('earnings_tone_drift', 'earnings_tone_drift_score'),
                ('cross_asset_spillover', 'cross_asset_spillover_score'),
                ('supply_chain_gnn', 'supply_chain_gnn_score'),
                ('range_expansion_breakout', 'range_expansion_score'),
                ('dual_correction', 'dual_correction_score'),
                ('index_rebalance', 'index_rebalance_score'),
                ('overnight_gap_reversal', 'overnight_gap_score'),
                ('cross_market_micro_momentum', 'cross_market_micro_mom_score'),
                ('stealth_accumulation', 'stealth_accumulation_score'),
                ('vpin_toxicity', 'vpin_toxicity_score'),
                ('macro_stress_spillover', 'macro_stress_spillover_score'),
                ('sue_sur_decay', 'sue_sur_decay_score'),
                ('sentiment_divergence', 'sentiment_divergence_score'),
                ('fcf_velocity', 'fcf_velocity_score'),
            ]:
                if col in hist_df.columns and 'outcome_return' in hist_df.columns:
                    valid_sub = hist_df[hist_df[col].notna() & hist_df['outcome_return'].notna()]
                    if not valid_sub.empty:
                        strat_series = valid_sub.groupby('date').apply(lambda d: (d[col] * d['outcome_return']).mean(), include_groups=False)
                        strategy_returns[strat] = strat_series
    except Exception as _sr_e:
        logger.debug(f"Strategy returns computation for Sharpe weighting: {_sr_e}")

    rolling_sharpes = scorer.compute_rolling_sharpe(strategy_returns) if strategy_returns else None

    # Force Garbage Collection before heavy Ensemble Scoring
    gc.collect()

    # ── M1: Strategy Defect & Baseline Alignment for Sparse Strategies ──
    # 1. Align vcp_rule across full universe preserving np.nan for missing/non-triggered entries
    all_u_symbols = universe['symbol'].astype(str).tolist() if ('symbol' in universe.columns and not universe.empty) else list(infer_data_dict.keys())
    vcp_dict: Dict[str, float] = {}
    if vcp_results:
        if isinstance(vcp_results, list):
            for r in vcp_results:
                if isinstance(r, dict) and 'symbol' in r:
                    s_val = r.get('vcp_score', np.nan)
                    try:
                        s_raw = float(s_val)
                        if not np.isfinite(s_raw):
                            vcp_dict[str(r['symbol'])] = np.nan
                        else:
                            s_float = s_raw / 100.0 if s_raw > 1.0 else s_raw
                            vcp_dict[str(r['symbol'])] = float(np.clip(s_float, 0.05, 0.98))
                    except (ValueError, TypeError):
                        vcp_dict[str(r['symbol'])] = np.nan
        elif isinstance(vcp_results, pd.DataFrame) and not vcp_results.empty:
            c_name = 'vcp_rule_score' if 'vcp_rule_score' in vcp_results.columns else ('vcp_score' if 'vcp_score' in vcp_results.columns else None)
            if c_name:
                for _, r in vcp_results.iterrows():
                    s_val = r.get(c_name, np.nan)
                    try:
                        s_raw = float(s_val)
                        if not np.isfinite(s_raw):
                            vcp_dict[str(r['symbol'])] = np.nan
                        else:
                            s_float = s_raw / 100.0 if s_raw > 1.0 else s_raw
                            vcp_dict[str(r['symbol'])] = float(np.clip(s_float, 0.05, 0.98))
                    except (ValueError, TypeError):
                        vcp_dict[str(r['symbol'])] = np.nan
    vcp_rule_df = pd.DataFrame([
        {'symbol': s, 'vcp_rule_score': vcp_dict.get(s, np.nan)}
        for s in all_u_symbols
    ])
    vcp_rule_df['vcp_rule_score'] = pd.to_numeric(vcp_rule_df['vcp_rule_score'], errors='coerce').astype(np.float64)

    # 2. Align lead_lag across full universe preserving np.nan for missing/non-triggered entries
    if lead_lag_df is None or lead_lag_df.empty:
        lead_lag_df = pd.DataFrame({
            'symbol': all_u_symbols,
            'll_score': np.full(len(all_u_symbols), np.nan, dtype=np.float64),
        })
    else:
        ll_col = 'll_score' if 'll_score' in lead_lag_df.columns else ('lead_lag_score' if 'lead_lag_score' in lead_lag_df.columns else None)
        if ll_col and ll_col != 'll_score':
            lead_lag_df = lead_lag_df.rename(columns={ll_col: 'll_score'})
        if 'll_score' not in lead_lag_df.columns:
            lead_lag_df['ll_score'] = np.nan
        ll_vals = pd.to_numeric(lead_lag_df['ll_score'], errors='coerce').astype(np.float64)
        ll_vals = ll_vals.where(np.isfinite(ll_vals), np.nan)
        ll_dict = dict(zip(lead_lag_df['symbol'].astype(str), ll_vals))
        lead_lag_df = pd.DataFrame([
            {
                'symbol': s,
                'll_score': float(np.clip(ll_dict[s], 0.05, 0.98)) if (s in ll_dict and np.isfinite(ll_dict[s])) else np.nan,
            }
            for s in all_u_symbols
        ])
        lead_lag_df['ll_score'] = pd.to_numeric(lead_lag_df['ll_score'], errors='coerce').astype(np.float64)

    # 3. Align stat_arb across full universe preserving np.nan for missing/non-triggered entries
    if stat_arb_df is None or stat_arb_df.empty:
        stat_arb_df = pd.DataFrame({
            'symbol': all_u_symbols,
            'stat_arb_score': np.full(len(all_u_symbols), np.nan, dtype=np.float64),
            'long_only_mode': False,
        })
    else:
        sa_vals = pd.to_numeric(stat_arb_df.get('stat_arb_score', pd.Series(np.nan, index=stat_arb_df.index)), errors='coerce').astype(np.float64)
        sa_vals = sa_vals.where(np.isfinite(sa_vals), np.nan)
        sa_dict = dict(zip(stat_arb_df['symbol'].astype(str), sa_vals))
        stat_arb_df = pd.DataFrame([
            {
                'symbol': s,
                'stat_arb_score': float(np.clip(sa_dict[s], 0.05, 0.98)) if (s in sa_dict and np.isfinite(sa_dict[s])) else np.nan,
                'long_only_mode': False,
            }
            for s in all_u_symbols
        ])
        stat_arb_df['stat_arb_score'] = pd.to_numeric(stat_arb_df['stat_arb_score'], errors='coerce').astype(np.float64)

    # Strategy Execution Health Gate: Check non-empty strategies
    _all_strategy_dfs = {
        'regression': res_df, 'surge': surge_df, 'lead_lag': lead_lag_df, 'vcp_rule': vcp_rule_df,
        'vcp_ml': vcp_ml_df, 'lstm': lstm_df_for_ens, 'stat_arb': stat_arb_df, 'sector': sector_df,
        'rim': rim_df, 'event': event_df, 'mq': mq_df, 'iv_skew': iv_skew_df, 'order_flow': order_flow_df,
        'reversal': reversal_df, 'arm': arm_df, 'card': card_df, 'latr': latr_df,
        'inst_foreign_sector': inst_foreign_sector_df, 'supply_chain': supply_chain_df,
        'sentiment': sentiment_df, 'factor_neutralized': factor_neutralized_df, 'vol_target': vol_target_df,
        'microstructure': microstructure_df, 'accruals_quality': accruals_quality_df,
        'short_squeeze': short_squeeze_df, 'valueup_catalyst': valueup_catalyst_df,
        'trend_efficiency': trend_efficiency_df, 'gamma_squeeze': gamma_squeeze_df,
        'insider_buying': insider_buying_df, 'darkpool': darkpool_df,
        'earnings_tone_drift': earnings_tone_drift_df,
        'dual_correction': dual_correction_df,
        'index_rebalance': index_rebalance_df,
        'overnight_gap_reversal': overnight_gap_df,
        'cross_asset_spillover': cross_asset_spillover_df,
        'supply_chain_gnn': supply_chain_gnn_df,
        'range_expansion_breakout': range_expansion_breakout_df,
        'cross_market_micro_momentum': cross_market_micro_momentum_df,
        'stealth_accumulation': stealth_accumulation_df,
        'vpin_toxicity': vpin_toxicity_df,
        'macro_stress_spillover': macro_stress_spillover_df,
        'sue_sur_decay': sue_sur_decay_df,
        'sentiment_divergence': sentiment_divergence_df,
        'fcf_velocity': fcf_velocity_df,
    }
    _active_strats = [name for name, df in _all_strategy_dfs.items() if df is not None and not (isinstance(df, pd.DataFrame) and df.empty)]
    _strat_coverage = len(_active_strats) / len(_all_strategy_dfs)
    logger.info(f"[STRATEGY HEALTH GATE] Active strategies: {len(_active_strats)}/{len(_all_strategy_dfs)} ({_strat_coverage:.1%})")
    if _strat_coverage < 0.20:
        _notify_telegram(f"🚨 [경고] 활성 전략 수 심각한 부족: {len(_active_strats)}/{len(_all_strategy_dfs)} ({_strat_coverage:.1%})", "CRITICAL")

    # Safely load held_symbols from trade_logs.db ONLY if DB exists on disk (never auto-create empty DB)
    held_symbols_set = set()
    _trade_db_path = db_path_trade if 'db_path_trade' in locals() else os.environ.get(
        "TRADE_LOGS_DB_PATH",
        os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "trade_logs.db")),
    )
    if _trade_db_path and os.path.exists(_trade_db_path):
        try:
            from src.execution.oms_engine import ExecutionOMSEngine
            _pre_oms = ExecutionOMSEngine(db_path=_trade_db_path)
            _pre_holdings = _pre_oms.get_current_holdings_from_db() or {}
            held_symbols_set = {str(s) for s, q in _pre_holdings.items() if q and float(q) > 0}
        except Exception as _hs_e:
            logger.debug(f"[Pipeline] Pre-ensemble held_symbols lookup skipped: {_hs_e}")

    # Ensure filing-lag-compliant roe and operating_margin are available independently of RIM
    if 'fund_df_lagged' not in locals() or fund_df_lagged is None or fund_df_lagged.empty:
        try:
            fund_df_lagged = _prepare_lagged_fundamentals_df(
                storage,
                _all_u_syms,
                date_str,
                universe_df=universe if 'universe' in locals() else None,
            )
        except Exception as _f_ens_e:
            logger.debug(f"[Pipeline] Standalone lagged fundamentals fetch skipped: {_f_ens_e}")
            fund_df_lagged = pd.DataFrame()

    # Regime-adaptive multi-horizon [5, 10, 20, 60, 120]d Ensemble (target_horizon=None)
    ensemble_df = scorer.calculate_ensemble_score(
        regime=current_2d_regime,
        us_regime=us_2d_regime if 'us_2d_regime' in locals() else current_2d_regime,
        kr_regime=kr_2d_regime if 'kr_2d_regime' in locals() else current_2d_regime,
        regime_probs=current_2d_regime_probs if 'current_2d_regime_probs' in locals() else None,
        decoupling_status=decoupling_status if 'decoupling_status' in locals() else 'COUPLED',
        dual_regimes=decoupling_info if 'decoupling_info' in locals() else None,
        regression_df=res_df,
        surge_df=surge_df,
        lead_lag_df=lead_lag_df,
        vcp_rule_df=vcp_rule_df,
        vcp_ml_df=vcp_ml_df,
        lstm_df=lstm_df_for_ens,
        stat_arb_df=stat_arb_df,
        sector_df=sector_df,
        rim_df=rim_df,
        event_df=event_df,
        mq_df=mq_df,
        iv_skew_df=iv_skew_df,
        order_flow_df=order_flow_df,
        reversal_df=reversal_df,
        arm_df=arm_df,
        card_df=card_df,
        latr_df=latr_df,
        inst_foreign_sector_df=inst_foreign_sector_df,
        supply_chain_df=supply_chain_df,
        sentiment_df=sentiment_df,
        factor_neutralized_df=factor_neutralized_df,
        vol_target_df=vol_target_df,
        microstructure_df=microstructure_df,
        accruals_quality_df=accruals_quality_df,
        short_squeeze_df=short_squeeze_df,
        valueup_catalyst_df=valueup_catalyst_df,
        trend_efficiency_df=trend_efficiency_df,
        gamma_squeeze_df=gamma_squeeze_df,
        insider_buying_df=insider_buying_df,
        darkpool_df=darkpool_df,
        earnings_tone_drift_df=earnings_tone_drift_df,
        cross_asset_spillover_df=cross_asset_spillover_df,
        supply_chain_gnn_df=supply_chain_gnn_df,
        range_expansion_breakout_df=range_expansion_breakout_df,
        dual_correction_df=dual_correction_df,
        index_rebalance_df=index_rebalance_df,
        overnight_gap_df=overnight_gap_df,
        cross_market_micro_momentum_df=cross_market_micro_momentum_df,
        stealth_accumulation_df=stealth_accumulation_df,
        vpin_toxicity_df=vpin_toxicity_df,
        macro_stress_spillover_df=macro_stress_spillover_df,
        sue_sur_decay_df=sue_sur_decay_df,
        sentiment_divergence_df=sentiment_divergence_df,
        fcf_velocity_df=fcf_velocity_df,
        rolling_sharpes=rolling_sharpes,
        target_horizon=None,
        held_symbols=held_symbols_set if held_symbols_set else None,
        fundamentals_df=fund_df_lagged if ('fund_df_lagged' in locals() and isinstance(fund_df_lagged, pd.DataFrame) and not fund_df_lagged.empty) else None,
        prices_dict=infer_data_dict if 'infer_data_dict' in locals() else None,
        version=196
    )

    # Pre-Market Overnight Gap Shifter calibration for KRX markets
    try:
        from src.data_layer.overnight_gap_shifter import OvernightGapShifter
        gap_shifter = OvernightGapShifter()
        on_indicator_df = indicator_infer if 'indicator_infer' in locals() else locals().get('indicator_df', None)
        on_factors = gap_shifter.fetch_overnight_factors(on_indicator_df)
        krx_gap = gap_shifter.compute_opening_gap_estimate(on_factors)
        if abs(krx_gap) >= 0.20 and ensemble_df is not None and not ensemble_df.empty:
            logger.info(f"[OVERNIGHT GAP SHIFTER] Estimated KRX opening gap: {krx_gap:+.2f}% (SPY: {on_factors.get('spy_return', 0.0):+.2f}%, USD/KRW: {on_factors.get('usdkrw_change', 0.0):+.2f}%)")
            ensemble_df = gap_shifter.apply_gap_shift_to_scores(ensemble_df, krx_gap, market='KRX')
    except Exception as _ge:
        logger.debug(f"[OVERNIGHT GAP SHIFTER] Bypassed: {_ge}")


    try:
        if ensemble_df is not None and not ensemble_df.empty and storage is not None:
            storage.save_ensemble_predictions(ensemble_df, date_str)
            logger.info(f"[ENSEMBLE DB] Saved {len(ensemble_df)} ensemble prediction rows for {date_str}.")

            # Save multi-run prediction history & strategy weights for cross-run tracking
            if 'current_run_id' in locals() and current_run_id:
                storage.save_ensemble_history(current_run_id, ensemble_df, date_str)
                weights_dict = getattr(scorer, '_prev_weights', {}) or getattr(scorer, 'strategy_weights', {})
                if not weights_dict and hasattr(scorer, 'strategy_cols'):
                    weights_dict = {col[0]: 1.0 / len(scorer.strategy_cols) for col in scorer.strategy_cols}
                storage.save_strategy_weights(current_run_id, weights_dict, regime=current_2d_regime if 'current_2d_regime' in locals() else '')

                # Generate cross-run comparison report if previous run exists
                if 'previous_run_id' in locals() and previous_run_id:
                    try:
                        comparison = storage.compare_runs(previous_run_id, current_run_id, top_n=20)
                        cmp_report = storage.generate_comparison_report(comparison)
                        logger.info("\n" + cmp_report)

                        _res_dir = Path(__file__).resolve().parent.parent / "result"
                        _res_dir.mkdir(exist_ok=True)
                        with open(_res_dir / "run_comparison.txt", "w", encoding="utf-8") as _cmp_f:
                            _cmp_f.write(cmp_report)
                        logger.info(f"[RUN HISTORY] Saved run_comparison.txt comparing {previous_run_id} vs {current_run_id}")
                    except Exception as _cmp_e:
                        logger.warning(f"[RUN HISTORY] Failed to generate run comparison report: {_cmp_e}")
    except Exception as _ens_save_e:
        logger.warning(f"[ENSEMBLE DB] Save skipped: {_ens_save_e}")


    # 11f. Save Ensemble Predictions Report (ensemble_predictions.txt)
    # Gather decision basis metrics (kst_now_str and KST already defined above)

    def _safe_float(val, default: float) -> float:
        try:
            v = float(val)
            return default if (pd.isna(v) or np.isnan(v)) else v
        except Exception:
            return default

    def _safe_yield(val, default: float) -> float:
        """Parse yield safely, rejecting only NaN, infinite, or out-of-bound values."""
        try:
            v = float(val)
            if pd.isna(v) or np.isnan(v) or np.isinf(v) or v < -10.0 or v > 100.0:
                return default
            return v
        except Exception:
            return default

    db_macro = storage.get_latest_global_indicators() if storage is not None else {}

    def _compute_20d_ret_vol(col_name: str, default_ret: float, default_vol: float) -> tuple:
        if 'indicator_infer' in locals() and indicator_infer is not None and col_name in indicator_infer.columns:
            series = indicator_infer[col_name].dropna().tail(20)
            if not series.empty:
                ret = _safe_float(series.mean(), default_ret)
                vol = _safe_float(series.std(), default_vol) if len(series) > 1 else default_vol
                # Auto-scale raw decimal returns/volatilities to percentage representation (x 100.0)
                # In financial markets, daily volatility in percent is typically >= 0.20%, and daily return in decimal is <= 0.05
                is_decimal = (len(series) > 1 and vol <= 0.10 and abs(ret) <= 0.20 and (vol > 1e-7 or abs(ret) > 1e-7)) or (len(series) == 1 and 1e-7 < abs(ret) <= 0.02)
                if is_decimal:
                    ret *= 100.0
                    vol *= 100.0
                return ret, vol
        return default_ret, default_vol

    sp500_ret_20d, sp500_vol_20d = _compute_20d_ret_vol('sp500_change', 0.05, 1.0)
    kospi_ret_20d, kospi_vol_20d = _compute_20d_ret_vol('kospi_change', 0.05, 1.2)

    def _extract_macro_indicator(
        name: str,
        raw_val: float,
        ticker: str,
        db_macro_key: str,
        default_val: float,
        min_val: float = 0.0,
        max_val: float = 1000.0,
        is_yield: bool = False
    ) -> float:
        val = raw_val
        if is_yield and pd.notna(val) and val > 20.0:
            val = val / 10.0
        if (pd.isna(val) or val <= min_val or val > max_val) and price_db is not None:
            try:
                _df = price_db.get_prices(ticker, start_date=(datetime.now() - timedelta(days=10)).strftime('%Y-%m-%d'))
                if _df is not None and not _df.empty and 'Close' in _df.columns:
                    _c = float(_df['Close'].dropna().iloc[-1])
                    val = _c / 10.0 if (is_yield and _c > 20) else _c
            except Exception as e:
                logger.warning(f"Failed price_db lookup for macro indicator {name} ({ticker}): {e}")
        if (pd.isna(val) or val <= min_val or val > max_val) and db_macro_key in db_macro:
            try:
                _c = float(db_macro[db_macro_key])
                val = _c / 10.0 if (is_yield and _c > 20) else _c
            except Exception as e:
                logger.warning(f"Failed db_macro lookup for macro indicator {name} ({db_macro_key}): {e}")
        return _safe_yield(val, default_val) if is_yield else _safe_float(val, default_val)

    # 1. VIX
    vix_raw = float(indicator_infer['vix_raw'].dropna().iloc[-1]) if ('vix_raw' in indicator_infer.columns and not indicator_infer['vix_raw'].dropna().empty) else np.nan
    vix_val = _extract_macro_indicator('VIX', vix_raw, '^VIX', '^VIX', getattr(cfg, 'default_vix', 18.5), min_val=0.0, max_val=150.0)

    # 2. USD/KRW (retain provenance metadata separately from report display fallback; never fake UTC on naive index)
    _usdkrw_series_clean = indicator_infer['usdkrw_raw'].dropna() if ('usdkrw_raw' in indicator_infer.columns and not indicator_infer['usdkrw_raw'].dropna().empty) else pd.Series(dtype=float)
    usdkrw_raw = float(_usdkrw_series_clean.iloc[-1]) if not _usdkrw_series_clean.empty else np.nan
    usdkrw_observed_at: Optional[str] = None
    usdkrw_tz_known = False
    if not _usdkrw_series_clean.empty and isinstance(_usdkrw_series_clean.index, pd.DatetimeIndex):
        _fx_idx_last = _usdkrw_series_clean.index[-1]
        if _fx_idx_last.tzinfo is not None and _fx_idx_last.utcoffset() is not None:
            usdkrw_observed_at = _fx_idx_last.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            usdkrw_tz_known = True
    usdkrw_received_at: Optional[str] = None
    if 'usdkrw_received_at' in indicator_infer.columns:
        _rec_clean = indicator_infer['usdkrw_received_at'].dropna()
        if not _rec_clean.empty:
            _raw_rec = _rec_clean.iloc[-1]
            if isinstance(_raw_rec, datetime) and _raw_rec.tzinfo is not None:
                usdkrw_received_at = _raw_rec.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            elif isinstance(_raw_rec, str) and ("Z" in _raw_rec or "+" in _raw_rec[10:] or "-" in _raw_rec[10:]):
                usdkrw_received_at = _raw_rec
    usdkrw_default_cfg = float(getattr(cfg, 'default_usdkrw', 1380.0))
    usdkrw_val = _extract_macro_indicator('USDKRW', usdkrw_raw, 'USDKRW=X', 'USDKRW=X', usdkrw_default_cfg, min_val=500.0, max_val=3000.0)
    usdkrw_is_fallback = not (pd.notna(usdkrw_raw) and np.isfinite(usdkrw_raw) and 500.0 <= usdkrw_raw <= 3000.0)
    usdkrw_source = "REPORT_FALLBACK_DEFAULT" if usdkrw_is_fallback else "USDKRW=X"

    # 3. US 10Y
    us10y_raw = float(indicator_infer['us10y'].dropna().iloc[-1]) if ('us10y' in indicator_infer.columns and not indicator_infer['us10y'].dropna().empty) else np.nan
    us10y_val = _extract_macro_indicator('US10Y', us10y_raw, '^TNX', '^TNX', getattr(cfg, 'default_us10y', 4.25), min_val=0.0, max_val=25.0, is_yield=True)

    # 4. KR 10Y
    kr10y_raw = float(indicator_infer['kr10y'].dropna().iloc[-1]) if ('kr10y' in indicator_infer.columns and not indicator_infer['kr10y'].dropna().empty) else np.nan
    kr10y_val = _extract_macro_indicator('KR10Y', kr10y_raw, 'FRED:IRLTLT01KRM156N', 'FRED:IRLTLT01KRM156N', getattr(cfg, 'default_kr10y', 3.15), min_val=0.0, max_val=25.0, is_yield=True)

    # WTI Crude Oil
    wti_raw = float(indicator_infer['wti_raw'].dropna().iloc[-1]) if ('wti_raw' in indicator_infer.columns and not indicator_infer['wti_raw'].dropna().empty) else np.nan
    wti_val = _extract_macro_indicator('WTI', wti_raw, 'CL=F', 'CL=F', getattr(cfg, 'default_wti', 75.0), min_val=10.0, max_val=300.0)

    # Gold
    gold_raw = float(indicator_infer['gold_raw'].dropna().iloc[-1]) if ('gold_raw' in indicator_infer.columns and not indicator_infer['gold_raw'].dropna().empty) else np.nan
    gold_val = _extract_macro_indicator('Gold', gold_raw, 'GLD', 'GLD', getattr(cfg, 'default_gold', 220.0), min_val=10.0, max_val=5000.0)

    # DXY (US Dollar Index)
    dxy_raw = float(indicator_infer['dxy_raw'].dropna().iloc[-1]) if ('dxy_raw' in indicator_infer.columns and not indicator_infer['dxy_raw'].dropna().empty) else np.nan
    dxy_val = _extract_macro_indicator('DXY', dxy_raw, 'DX-Y.NYB', 'DX-Y.NYB', getattr(cfg, 'default_dxy', 103.5), min_val=50.0, max_val=200.0)

    # SOX (PHLX Semiconductor Sector)
    sox_raw = float(indicator_infer['sox_raw'].dropna().iloc[-1]) if ('sox_raw' in indicator_infer.columns and not indicator_infer['sox_raw'].dropna().empty) else np.nan
    sox_val = _extract_macro_indicator('SOX', sox_raw, '^SOX', '^SOX', getattr(cfg, 'default_sox', 5000.0), min_val=100.0, max_val=30000.0)

    # ══ P0: Macro Indicator Data-Integrity Gate ══════════════════════════════
    # Protect the report AND the crisis/regime gating against corrupted/duplicated
    # indicator series (e.g. VIX/WTI/Gold/US10Y all resolving to one shared value).
    # Verified values survive; out-of-band or mutually-identical values are replaced
    # with documented conservative defaults and a visible data-quality warning.
    macro_warnings: list[str] = []

    # ══ P0: Cross-asset distinctness check on RAW values (pre-replacement) ════
    # Must run BEFORE plausibility bounds replace out-of-range values, otherwise a
    # shared-series contamination (e.g. every indicator holding one ticker's Close,
    # like 103.478) survives: VIX gets defaulted first, then WTI/Gold fall inside
    # plausible ranges and the max-min spread becomes large. Detect identical raw
    # values across unrelated tickers to catch DB cache contamination.
    if detect_shared_series_corruption(vix_val, wti_val, gold_val, us10y_val):
        macro_warnings.append(
            "VIX/WTI/Gold/US10Y raw values nearly identical -> shared-series cache corruption detected; using defaults"
        )
        vix_val = 18.5
        wti_val = 75.0
        gold_val = 220.0
        us10y_val = 4.25
        kr10y_val = 3.35
        usdkrw_val = 1380.0
        usdkrw_is_fallback = True
        usdkrw_source = "REPORT_FALLBACK_CORRUPTED_MACRO"

    def _plausible_bounds(name: str, val: float, lo: float, hi: float, default: float) -> float:
        nonlocal macro_warnings
        try:
            v = float(val)
            ok = pd.notna(v) and lo <= v <= hi
        except Exception:
            v = default
            ok = False
        if not ok:
            macro_warnings.append(f"{name}={'%s' % (val if pd.notna(val) else 'missing')} invalid (plausible range [{lo},{hi}]) -> default {default}")
            return default
        return v

    vix_report = _plausible_bounds("VIX Index", vix_val, 8.0, 55.0, 18.5)
    us10y_report = _plausible_bounds("US 10Y Yield", us10y_val, 0.5, 15.0, 4.25)
    kr10y_report = _plausible_bounds("KR 10Y Yield", kr10y_val, 0.5, 15.0, 3.35)
    usdkrw_report = _plausible_bounds("USD/KRW", usdkrw_val, 950.0, 2200.0, 1380.0)
    if not (pd.notna(usdkrw_val) and 950.0 <= float(usdkrw_val) <= 2200.0):
        usdkrw_is_fallback = True
        usdkrw_source = "REPORT_FALLBACK_BOUNDS"
    usdkrw_report_meta = {
        "currency_pair": "USDKRW",
        "rate": float(usdkrw_report),
        "quote_unit": 1.0,
        "observed_at": None if (usdkrw_is_fallback or not usdkrw_tz_known) else usdkrw_observed_at,
        "received_at": None if usdkrw_is_fallback else usdkrw_received_at,
        "source": usdkrw_source,
        "source_id": f"{usdkrw_source}:{usdkrw_observed_at or 'UNVERIFIED'}",
        "is_fallback": bool(usdkrw_is_fallback),
        "tz_known": bool(usdkrw_tz_known),
    }
    wti_report = _plausible_bounds("WTI Crude", wti_val, 25.0, 180.0, 75.0)
    gold_report = _plausible_bounds("Gold (GLD)", gold_val, 100.0, 800.0, 220.0)
    dxy_report = _plausible_bounds("DXY Index", dxy_val, 50.0, 200.0, 103.5)
    sox_report = _plausible_bounds("SOX Index", sox_val, 100.0, 30000.0, 5000.0)

    # Cross-asset distinctness check: identical values across unrelated tickers
    # indicates a shared-series / DB cache contamination (not a real market state).
    fin_macros = [float(x) for x in (vix_report, wti_report, gold_report)
                  if pd.notna(x) and x != 0.0]
    if len(fin_macros) >= 2 and max(fin_macros) - min(fin_macros) < 1.0:
        macro_warnings.append("VIX/WTI/Gold are nearly identical -> shared-series cache corruption detected; using defaults")
        vix_report = 18.5
        wti_report = 75.0
        gold_report = 220.0

    if macro_warnings:
        logger.warning(f"[PIN] Macro data-issue warnings detected ({len(macro_warnings)}): {{}}".format("; ".join(macro_warnings)))


    ensemble_weights = scorer.compute_dynamic_weights_from_sharpe(
        rolling_sharpes or {},
        current_2d_regime,
        vix_val=vix_report,
        regime_probs=current_2d_regime_probs if 'current_2d_regime_probs' in locals() else None,
    )

    # ── RiskManager & CrisisDetector Integration ──
    try:
        from src.risk.risk_manager import RiskManager, CrisisDetector, CrisisLevel
        risk_mgr = RiskManager()
        crisis_detector = CrisisDetector(risk_mgr)
        state_restored = crisis_detector.load_state()
        if not state_restored and 'indicator_infer' in locals() and indicator_infer is not None and not indicator_infer.empty:
            crisis_detector.seed_history_from_dataframe(indicator_infer)

        crisis_lvl = crisis_detector.evaluate(
            vix=vix_report,
            usdkrw=usdkrw_report,
            oil=wti_report,
            tnx=us10y_report,
            dxy=dxy_report
        )
        crisis_detector.save_state()
        logger.info(f"[RISK MANAGER] Current Market Crisis Level evaluated: {crisis_lvl.value}")
        if crisis_lvl in [CrisisLevel.SEVERE, CrisisLevel.ACTIVE]:
            logger.warning(f"[RISK MANAGER] Crisis Level {crisis_lvl.value} active! Applying continuous crisis dampening.")
            scale_factor = 0.50 if crisis_lvl == CrisisLevel.ACTIVE else 0.15
            reversal_cols = [c for c in ['short_term_reversal', 'oversold_bounce', 'stat_arb'] if c in ensemble_df.columns]
            if reversal_cols:
                reversal_mask = (ensemble_df[reversal_cols] > 0.65).any(axis=1)
                row_scale = np.where(reversal_mask, max(scale_factor, 0.50), scale_factor)
                ensemble_df['ensemble_expected_return'] = ensemble_df['ensemble_expected_return'] * row_scale
                if 'risk_scale' in ensemble_df.columns:
                    ensemble_df['risk_scale'] = ensemble_df['risk_scale'] * row_scale
                else:
                    ensemble_df['risk_scale'] = row_scale
                if crisis_lvl == CrisisLevel.SEVERE:
                    ensemble_df.loc[~reversal_mask, 'ensemble_score'] *= 0.10
            else:
                ensemble_df['ensemble_expected_return'] *= scale_factor
                ensemble_df['risk_scale'] = (ensemble_df['risk_scale'] * scale_factor) if 'risk_scale' in ensemble_df.columns else scale_factor
                if crisis_lvl == CrisisLevel.SEVERE:
                    ensemble_df.loc[:, 'ensemble_score'] *= 0.10
            # Keep all canonical return aliases strictly synchronized (§8.4)
            ensemble_df['net_expected_return'] = ensemble_df['ensemble_expected_return']
            if 'expected_excess_return_bps' in ensemble_df.columns:
                ensemble_df['expected_excess_return_bps'] = ensemble_df['ensemble_expected_return'] * 100.0
            if 'net_expected_bps' in ensemble_df.columns:
                ensemble_df['net_expected_bps'] = ensemble_df['ensemble_expected_return'] * 100.0

        # Intraday Microstructure Risk Evaluation
        if 'infer_data_dict' in locals() and infer_data_dict:
            intraday_results = risk_mgr.check_intraday_risk(infer_data_dict)
            triggered_symbols = [sym for sym, res in intraday_results.items() if res.triggered]
            if triggered_symbols:
                logger.warning(f"[INTRADAY RISK] Intraday stop-loss triggered for {len(triggered_symbols)} symbols: {triggered_symbols}")
                trig_mask = ensemble_df['symbol'].isin(triggered_symbols)
                ensemble_df.loc[trig_mask, 'ensemble_expected_return'] = -0.99
                ensemble_df.loc[trig_mask, 'net_expected_return'] = -0.99
                ensemble_df.loc[trig_mask, 'ensemble_score'] = 0.0
                if 'expected_excess_return_bps' in ensemble_df.columns:
                    ensemble_df.loc[trig_mask, 'expected_excess_return_bps'] = -99.0
                if 'net_expected_bps' in ensemble_df.columns:
                    ensemble_df.loc[trig_mask, 'net_expected_bps'] = -99.0
                if 'risk_scale' in ensemble_df.columns:
                    ensemble_df.loc[trig_mask, 'risk_scale'] = 0.0
    except Exception as _rm_e:
        logger.warning(f"RiskManager evaluation failed: {_rm_e}. Applying conservative VIX crisis fallback (scaling expected returns by 0.50).")
        if 'ensemble_df' in locals() and ensemble_df is not None and not ensemble_df.empty:
            if 'ensemble_expected_return' in ensemble_df.columns:
                ensemble_df['ensemble_expected_return'] = ensemble_df['ensemble_expected_return'] * 0.50
                ensemble_df['net_expected_return'] = ensemble_df['ensemble_expected_return']
                ensemble_df['risk_scale'] = (ensemble_df['risk_scale'] * 0.50) if 'risk_scale' in ensemble_df.columns else 0.50
                if 'expected_excess_return_bps' in ensemble_df.columns:
                    ensemble_df['expected_excess_return_bps'] = ensemble_df['ensemble_expected_return'] * 100.0
                if 'net_expected_bps' in ensemble_df.columns:
                    ensemble_df['net_expected_bps'] = ensemble_df['ensemble_expected_return'] * 100.0

    # Milestone 3: CPCV & Historical Stress Testing Engine
    m3_report_str = ""
    try:
        from src.ai.cpcv_stress_tester import CPCVStressTester
        cpcv_tester = CPCVStressTester(n_splits=6, n_test_splits=2, purge_window=5, embargo_window=10)

        # Strategy matrix for PBO
        raw_scores_df = getattr(scorer, 'raw_scores', None)

        # C6 FIX: Use actual historical market returns for stress testing,
        # NOT the current-point expected return snapshot (which is all positive and
        # produces MDD=0, VaR=0, CVaR=0 — meaningless stress test results).
        # Retrieve historical daily returns from market index data for realistic stress simulation.
        ens_returns = None
        try:
            # Try to get historical market index returns (S&P500 proxy) from indicator history
            hist_indicators = indicator_train if ('indicator_train' in locals() and indicator_train is not None and not indicator_train.empty) else None
            if hist_indicators is not None and 'sp500_return' in hist_indicators.columns:
                ens_returns = hist_indicators['sp500_return'].dropna().values
            elif hist_indicators is not None and 'sp500_close' in hist_indicators.columns:
                sp500 = hist_indicators['sp500_close'].dropna()
                if len(sp500) >= 20:
                    ens_returns = sp500.pct_change().dropna().values
        except Exception as _hist_e:
            logger.debug(f"Historical returns retrieval for stress test: {_hist_e}")

        # Fallback: apply scenario-specific synthetic stress shocks
        scenarios = ["2008_CRISIS", "2020_COVID", "2022_FED_HIKE"]
        stress_reports = {}
        if ens_returns is None or len(ens_returns) < 20:
            logger.warning("[STRESS TEST] No historical returns available. Using synthetic scenario-based stress vectors.")
            np.random.seed(42)
            # Generate synthetic crisis return series based on scenario characteristics
            synthetic_returns = {
                "2008_CRISIS": np.concatenate([
                    np.random.normal(-0.02, 0.04, 60),   # 3-month crash phase
                    np.random.normal(-0.005, 0.03, 120),  # 6-month extended bear
                    np.random.normal(0.005, 0.02, 72),    # partial recovery
                ]),
                "2020_COVID": np.concatenate([
                    np.random.normal(-0.04, 0.06, 25),    # 1-month sharp crash
                    np.random.normal(0.01, 0.03, 100),    # V-shaped recovery
                ]),
                "2022_FED_HIKE": np.concatenate([
                    np.random.normal(-0.005, 0.02, 180),  # prolonged grinding bear
                    np.random.normal(0.002, 0.015, 72),   # slow recovery
                ]),
            }
            for sc in scenarios:
                stress_reports[sc] = cpcv_tester.run_historical_stress_test(
                    synthetic_returns.get(sc, np.random.normal(-0.01, 0.03, 252)),
                    scenario=sc
                )
        else:
            for sc in scenarios:
                stress_reports[sc] = cpcv_tester.run_historical_stress_test(ens_returns, scenario=sc)

        if raw_scores_df is not None and isinstance(raw_scores_df, pd.DataFrame) and not raw_scores_df.empty:
            pbo_res = cpcv_tester.compute_pbo(raw_scores_df)
        else:
            score_cols = [c for c in ensemble_df.columns if c.endswith('_score') or c.endswith('_return')]
            if len(score_cols) >= 2:
                pbo_res = cpcv_tester.compute_pbo(ensemble_df[score_cols])
            else:
                pbo_res = cpcv_tester.compute_pbo(ensemble_df[['ensemble_expected_return']])


        # Update RiskManager
        if 'risk_mgr' in locals() and risk_mgr is not None:
            risk_mgr.update_stress_test_results(stress_reports)

        # Build report section
        m3_text_lines = [
            "================================================================================",
            "[MILESTONE 3: CPCV & HISTORICAL STRESS TEST REPORT]",
            "================================================================================",
            f"Evaluation Time (KST): {kst_now_str}",
            f"CPCV Combinatorial Folds: {pbo_res.get('n_combinations', 15)} (N=6, k=2)",
            "Purge Window: 5 bars | Embargo Window: 10 bars",
            f"Probability of Backtest Overfitting (PBO): {pbo_res.get('pbo', 0.0):.4f} ({pbo_res.get('pbo', 0.0)*100:.2f}%) -> Overfitted: {pbo_res.get('is_overfitted', False)}",
            "",
            "--- Historical Macro Crisis Stress Test Scenarios ---"
        ]

        overall_passed = True
        for sc in scenarios:
            rep = stress_reports[sc]
            if not rep.pass_flag:
                overall_passed = False
            m3_text_lines.extend([
                f"Scenario: {sc}",
                f"  - Stressed MDD: {rep.mdd*100:.2f}% (Threshold: {rep.details.get('mdd_threshold', 0.30)*100:.2f}%)",
                f"  - Stressed Sharpe Ratio: {rep.stress_sharpe:.2f}",
                f"  - 95% VaR / CVaR: {rep.var_95*100:.2f}% / {rep.cvar_95*100:.2f}%",
                f"  - 99% VaR / CVaR: {rep.var_99*100:.2f}% / {rep.cvar_99*100:.2f}%",
                f"  - Stress Recovery Time: {rep.stress_recovery_time} bars",
                f"  - Stress Test Pass Flag: {'PASS' if rep.pass_flag else 'FAIL'}",
                ""
            ])

        adj_fact = getattr(risk_mgr, 'stress_test_adjustment_factor', 1.0) if 'risk_mgr' in locals() and risk_mgr is not None else 1.0
        status_str = f"PASSED (Position Capacity: {adj_fact:.2f}x)" if overall_passed else f"FAILED (Position Capacity Capped: {adj_fact:.2f}x)"
        m3_text_lines.extend([
            f"Overall Stress Test Status: {status_str}",
            "================================================================================\n"
        ])
        m3_report_str = "\n".join(m3_text_lines)

    except Exception as _m3_e:
        logger.warning(f"Milestone 3 CPCV & Stress Test calculation skipped: {_m3_e}")

    # Generate Decision Rationale Summary
    try:
        if 'regime_detector' in locals() and indicator_infer is not None and not indicator_infer.empty:
            decoupling_info = regime_detector.predict_dual_market_regime(indicator_infer)
    except Exception as _dec_e:
        logger.warning(f"Dual market decoupling info computation skipped: {_dec_e}")
    decision_rationale_text = scorer.get_regime_reasoning_summary(current_2d_regime, rolling_sharpes, decoupling_info=decoupling_info)

    # Generate Strategy Data Coverage & Missingness Analysis Report
    try:
        from src.analysis.coverage_analyzer import StrategyCoverageAnalyzer
        cov_analyzer = StrategyCoverageAnalyzer()
        cov_data = cov_analyzer.analyze_coverage(
            ensemble_df,
            prices_dict=infer_data_dict,
            features_df=df_rim_input if 'df_rim_input' in locals() else None,
            raw_scores=getattr(scorer, 'raw_scores', None)
        )
        cov_report_text = cov_analyzer.generate_coverage_report(cov_data, date_str=kst_now_str)

        # Build Milestone 4 Report Block
        m4_report_str = ""
        if 'slippage_metrics' in locals() and slippage_metrics is not None:
            m4_map = slippage_metrics.market_slippage_map
            m4_text_lines = [
                "================================================================================",
                "[MILESTONE 4: CLOSED-LOOP REALIZED SLIPPAGE REPORT]",
                "================================================================================",
                f"Evaluation Time (KST): {kst_now_str}",
                "Database Path: trade_logs.db",
                "Analysis Window: 30 days",
                f"Total Execution Samples Analyzed: {slippage_metrics.sample_count}",
                f"Overall Realized Average Slippage: {slippage_metrics.avg_slippage_bps:.2f} bps",
                f"Empirical Market Impact Alpha: {slippage_metrics.market_impact_alpha:.4f}",
                f"Dynamic Cost Scaling Factor: {slippage_metrics.cost_scaling_factor:.2f}x",
                "",
                "--- Realized Slippage Map by Market ---",
                f"  - KOSPI      : {m4_map.get('KOSPI', 5.0):.2f} bps",
                f"  - KOSDAQ     : {m4_map.get('KOSDAQ', 5.0):.2f} bps",
                f"  - SP500      : {m4_map.get('SP500', 5.0):.2f} bps",
                f"  - NASDAQ     : {m4_map.get('NASDAQ', 5.0):.2f} bps",
                f"  - RUSSELL2000: {m4_map.get('RUSSELL2000', 5.0):.2f} bps",
                "================================================================================\n"
            ]
            m4_report_str = "\n".join(m4_text_lines)

        m5_report_str = ""
        try:
            m5_metrics = m5_sentiment_metrics_list if 'm5_sentiment_metrics_list' in locals() else []
            m5_report_str = cov_analyzer.generate_m5_sentiment_report(m5_metrics, kst_now_str=kst_now_str)
        except Exception as _m5_e:
            logger.warning(f"Milestone 5 sentiment report formatting skipped: {_m5_e}")

        cov_output_path = os.path.join(result_dir, "strategy_data_coverage_report.txt")
        report_sections = [cov_report_text]
        if 'm3_report_str' in locals() and m3_report_str:
            report_sections.append(m3_report_str)
        if m4_report_str:
            report_sections.append(m4_report_str)
        if m5_report_str:
            report_sections.append(m5_report_str)

        with open(cov_output_path, "w", encoding="utf-8") as f_cov:
            f_cov.write("\n\n".join(report_sections))
        logger.info(f"Saved Strategy Data Coverage report to {cov_output_path}")

        # Generate detailed Symbol Exclusion Diagnostics (JSON & Text Summary)
        try:
            import json
            from src.analysis.symbol_inspector import SymbolInspector
            sym_inspector = SymbolInspector(
                price_db=locals().get('price_db'),
                indicator_storage=locals().get('storage'),
                oms_engine=locals().get('oms_engine')
            )
            diag_batch = sym_inspector.generate_batch_diagnostics(
                universe_df=locals().get('universe'),
                ensemble_df=locals().get('ensemble_df'),
                order_plans_df=locals().get('order_plans'),
            )

            diag_json_path = os.path.join(result_dir, "symbol_exclusion_diagnostics.json")
            with open(diag_json_path, "w", encoding="utf-8") as f_dj:
                json.dump(diag_batch, f_dj, ensure_ascii=False, indent=2)

            diag_txt_path = os.path.join(result_dir, "symbol_exclusion_diagnostics.txt")
            with open(diag_txt_path, "w", encoding="utf-8") as f_dt:
                f_dt.write(f"=== Symbol Exclusion Diagnostics Summary ({kst_now_str}) ===\n")
                f_dt.write(f"Total Evaluated: {diag_batch.get('total_symbols_evaluated', 0):,} symbols\n\n")
                f_dt.write("Stage Breakdown:\n")
                for stg, cnt in diag_batch.get("stage_breakdown", {}).items():
                    f_dt.write(f"  - {stg:<16}: {cnt:>5,} symbols\n")
                f_dt.write("\nTop Exclusion Reasons:\n")
                for r_k, r_v in list(diag_batch.get("top_exclusion_reasons", {}).items())[:10]:
                    f_dt.write(f"  - {r_k:<30}: {r_v:>5,} symbols\n")
            logger.info(f"Saved Symbol Exclusion Diagnostics to {diag_json_path} and {diag_txt_path}")
        except Exception as _diag_e:
            logger.warning(f"Symbol Exclusion Diagnostics generation skipped: {_diag_e}")
    except Exception as _cov_e:
        logger.warning(f"Strategy Coverage analysis skipped: {_cov_e}")

    # ── Task 2 & 4: Meta-Learner Auto Rolling Retrain & Strategy Attribution Analysis ──
    try:
        from src.ai.meta_ensemble_learner import MetaEnsembleLearner
        meta_retrainer = MetaEnsembleLearner()
        if 'hist_df' in locals() and hist_df is not None and not hist_df.empty:
            meta_retrainer.auto_rolling_retrain(hist_df)
    except Exception as _mr_e:
        logger.warning(f"Meta-Learner auto rolling retrain skipped: {_mr_e}")

    try:
        from src.analysis.attribution_analyzer import StrategyAttributionAnalyzer
        attr_analyzer = StrategyAttributionAnalyzer(output_dir=Path(result_dir))
        attr_analyzer.analyze_attribution(ensemble_df, weights=ensemble_weights if 'ensemble_weights' in locals() else None)
    except Exception as _attr_e:
        logger.warning(f"Strategy Attribution analysis skipped: {_attr_e}")

    # ── Task 3: Black-Litterman Portfolio Allocation Output ──
    # PortfolioAllocator imported at module level
    try:
        allocator = PortfolioAllocator(config=cfg)
        top_preds = ensemble_df.head(20).set_index('symbol')['ensemble_expected_return'].to_dict()
        _bl_ret_is_pct = (
            str(ensemble_df.attrs.get('expected_return_unit', '')).lower() == 'pct'
            if hasattr(ensemble_df, 'attrs') and 'expected_return_unit' in ensemble_df.attrs
            else None
        )
        bl_alloc_df = allocator.allocate_black_litterman(
            prices_dict=infer_data_dict,
            predicted_returns=top_preds,
            total_portfolio_value=getattr(cfg, 'portfolio_capital_krw', 100_000_000.0),
            returns_are_percentage=_bl_ret_is_pct,
        )
        if not bl_alloc_df.empty:
            bl_path = os.path.join(result_dir, "portfolio_allocation_black_litterman.txt")
            with open(bl_path, "w", encoding="utf-8") as f_bl:
                f_bl.write("=== Black-Litterman Optimal Asset Allocation ===\n")
                f_bl.write(f"Date: {kst_now_str}\n\n")
                f_bl.write(f"{'Rank':<5}{'Symbol':<10}{'Shares':<10}{'Lot':<6}{'Weight (%)':<15}{'Allocation (KRW)':<20}\n")
                f_bl.write("-" * 66 + "\n")
                for rank, (_, row) in enumerate(bl_alloc_df.iterrows(), 1):
                    sh_val = int(row.get('shares', 0)) if pd.notna(row.get('shares')) else 0
                    lot_val = int(row.get('lot_size', 1)) if pd.notna(row.get('lot_size')) else 1
                    f_bl.write(f"{rank:<5}{row['symbol']:<10}{sh_val:>8,d}  {lot_val:>4d}  {row['weight']*100:>12.2f}%   {row['allocation_amount']:>18,.0f}\n")
            logger.info(f"Saved Black-Litterman portfolio allocation to {bl_path}")
    except Exception as _bl_e:
        logger.warning(f"Black-Litterman portfolio allocation output skipped: {_bl_e}")

    ensemble_output_path = os.path.join(result_dir, "ensemble_predictions.txt")
    target_cols = [c for c in ['name', 'market'] if c in universe.columns]
    cols_to_drop = [c for c in target_cols if c in ensemble_df.columns]
    ensemble_clean = ensemble_df.drop(columns=cols_to_drop) if cols_to_drop else ensemble_df
    univ_cols = ['symbol'] + target_cols
    ensemble_df_merged = ensemble_clean.merge(universe[univ_cols], on='symbol', how='left')

    target_env = os.environ.get("INFERENCE_TARGET", "").strip().upper()
    if target_env and target_env not in ['ALL', 'CORE_5', 'ASIA_DEV', 'ASIA_EMG', 'COMMODITY'] and ',' not in target_env:
        ensemble_df_merged['market'] = ensemble_df_merged['market'].fillna(target_env)

    def _infer_market_from_symbol(sym: str) -> str:
        s = str(sym)
        if s.isdigit() or s.endswith(('.KS', '.KQ')):
            return 'KOSPI'
        if s.endswith('.T'):
            return 'JAPAN_TSE'
        if s.endswith(('.TW', '.TWO')):
            return 'TAIWAN_TWSE'
        if s.endswith(('.SS', '.SZ')):
            return 'CHINA_SSE'
        if s.endswith(('.NS', '.BO')):
            return 'INDIA_NSE'
        if s.endswith('.L'):
            return 'UK_LSE'
        if s.endswith('.DE'):
            return 'GERMANY_DAX'
        if s.endswith('.PA'):
            return 'FRANCE_CAC'
        if s.endswith('.SW'):
            return 'SWISS_SIX'
        if s.endswith(('.AS', '.MC', '.MI', '.BR')):
            return 'EUROPE_STOXX'
        if s.endswith('.VN'):
            return 'VIETNAM_HOSE'
        if s.endswith('.AX'):
            return 'AUSTRALIA_ASX'
        if s.endswith('.SA'):
            return 'BRAZIL_B3'
        if s.endswith('.HK'):
            return 'HKEX'
        if s.endswith('.SI'):
            return 'SINGAPORE_SGX'
        if s.endswith('.TO'):
            return 'CANADA_TSX'
        return 'SP500'

    if 'market' not in ensemble_df_merged.columns or ensemble_df_merged['market'].isna().all():
        ensemble_df_merged['market'] = ensemble_df_merged['symbol'].map(_infer_market_from_symbol)
    else:
        ensemble_df_merged['market'] = ensemble_df_merged['market'].fillna(ensemble_df_merged['symbol'].map(_infer_market_from_symbol))
    if 'name' not in ensemble_df_merged.columns:
        ensemble_df_merged['name'] = ensemble_df_merged['symbol']
    if hasattr(ensemble_df, 'attrs'):
        for _ak in ('effective_horizon_days', 'expected_return_unit', 'ensemble_version'):
            if _ak in ensemble_df.attrs:
                ensemble_df_merged.attrs[_ak] = ensemble_df.attrs[_ak]

    return {
        "kst_now_str": locals().get("kst_now_str", ""),
        "_trade_db_path": locals().get("_trade_db_path"),
        "crisis_lvl": locals().get("crisis_lvl"),
        "decision_rationale_text": locals().get("decision_rationale_text", ""),
        "ensemble_df": locals().get("ensemble_df", pd.DataFrame()),
        "ensemble_df_merged": locals().get("ensemble_df_merged", pd.DataFrame()),
        "ensemble_output_path": locals().get("ensemble_output_path", os.path.join(result_dir, "ensemble_predictions.txt")),
        "ensemble_weights": locals().get("ensemble_weights", {}),
        "gold_report": locals().get("gold_report", 0.0),
        "kospi_ret_20d": locals().get("kospi_ret_20d", 0.0),
        "kospi_vol_20d": locals().get("kospi_vol_20d", 0.0),
        "kr10y_report": locals().get("kr10y_report", 0.0),
        "macro_warnings": locals().get("macro_warnings", []),
        "sp500_ret_20d": locals().get("sp500_ret_20d", 0.0),
        "sp500_vol_20d": locals().get("sp500_vol_20d", 0.0),
        "us10y_report": locals().get("us10y_report", 0.0),
        "usdkrw_report": locals().get("usdkrw_report", 1380.0),
        "usdkrw_report_meta": locals().get("usdkrw_report_meta", {
            "currency_pair": "USDKRW",
            "rate": float(locals().get("usdkrw_report", 1380.0)),
            "observed_at": None,
            "received_at": None,
            "source": "REPORT_FALLBACK_DEFAULT",
            "is_fallback": True,
        }),
        "vix_report": locals().get("vix_report", 15.0),
        "wti_report": locals().get("wti_report", 0.0),
        "current_2d_regime": locals().get("current_2d_regime", current_2d_regime),
        "current_2d_regime_probs": locals().get("current_2d_regime_probs", current_2d_regime_probs),
        "current_regime": locals().get("current_regime", current_regime),
        "current_regime_label": locals().get("current_regime_label", current_regime_label),
        "max_alloc": locals().get("max_alloc", max_alloc),
    }
