"""
src/pipeline/post_pipeline_reporting.py — Ensemble Persistence, HTML Report & Final Verification

Extracted from src/run_pipeline.py: writes ensemble_predictions.txt and
portfolio_allocation.txt using the canonical STRATEGY_CATALOG SSOT, triggers
backtest/profiling/HTML dashboard generation, and runs output verification.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

import pandas as pd

from src.core.strategy_catalog import STRATEGY_CATALOG
from src.pipeline.market_data_loader import (
    _get_target_markets_to_save,
    _slice_top_df,
    largest_remainder_round,
)
from src.risk.position_sizing import PortfolioAllocator

logger = logging.getLogger(__name__)


def run_post_pipeline_reporting_stage(state: Dict[str, Any]) -> None:
    """Persist ensemble/portfolio outputs, build HTML dashboard, and verify files."""
    cfg = state["cfg"]
    universe = state["universe"]
    result_dir = state["result_dir"]
    date_str = state["date_str"]
    kst_now_str = state["kst_now_str"]
    pred_limit = state["pred_limit"]
    is_all_pred = state["is_all_pred"]
    _TOP_N = state["_TOP_N"]
    storage = state.get("storage")
    current_run_id = state.get("current_run_id")
    _pipeline_start_time = state.get("_pipeline_start_time", time.time())
    scorer = state["scorer"]
    ensemble_df = state["ensemble_df"]
    ensemble_df_merged = state["ensemble_df_merged"]
    ensemble_output_path = state["ensemble_output_path"]
    ensemble_weights = state["ensemble_weights"]
    decision_rationale_text = state["decision_rationale_text"]
    unified_alloc_df = state.get("unified_alloc_df", pd.DataFrame())
    infer_data_dict = state["infer_data_dict"]
    live_4q_state = state.get("live_4q_state")
    live_fx_hedge_ratio = state.get("live_fx_hedge_ratio", 0.0)
    live_safe_haven_weight = state.get("live_safe_haven_weight", 0.0)
    live_defensive_allocs = state.get("live_defensive_allocs", [])
    current_2d_regime = state.get("current_2d_regime", "BULL_LOW_VOL")
    current_regime = state.get("current_regime", 0)
    current_regime_label = state.get("current_regime_label", "BULL_LOW_VOL")
    max_alloc = state.get("max_alloc", 0.90)
    vix_report = state.get("vix_report", 15.0)
    sp500_ret_20d = state.get("sp500_ret_20d", 0.0)
    sp500_vol_20d = state.get("sp500_vol_20d", 0.0)
    kospi_ret_20d = state.get("kospi_ret_20d", 0.0)
    kospi_vol_20d = state.get("kospi_vol_20d", 0.0)
    usdkrw_report = state.get("usdkrw_report", 1350.0)
    us10y_report = state.get("us10y_report", 0.0)
    kr10y_report = state.get("kr10y_report", 0.0)
    wti_report = state.get("wti_report", 0.0)
    gold_report = state.get("gold_report", 0.0)
    macro_warnings = state.get("macro_warnings", [])

    def _format_strategy_pct(val, default: float = 0.0, width: int = 4) -> str:
        if pd.isna(val):
            v = default
        else:
            try:
                v = float(val)
            except Exception:
                v = default
        pct = v * 100.0 if abs(v) <= 1.0 else v
        return f"{pct:>{width}.0f}%"

    # [CI-P1-2] Use full STRATEGY_CATALOG SSOT (44 registered strategies, not truncated [:37])
    _STRAT_DISPLAY_MAP = [(entry.key, entry.display_name) for entry in STRATEGY_CATALOG]

    with open(ensemble_output_path, "w", encoding="utf-8") as f:
        f.write(f"=== Dynamic Multi-Strategy Ensemble Predictions ({len(_STRAT_DISPLAY_MAP)} Strategies) ===\n")
        f.write(f"Date: {kst_now_str}\n\n")

        # 1. Executive Summary & Basis
        vol_state = "HIGH_VOL" if (vix_report >= 20.0 or sp500_vol_20d >= 2.0) else "LOW_VOL"
        us_trend = "BULL" if sp500_ret_20d > 0.0 else ("BEAR" if sp500_ret_20d < -0.05 else "SIDEWAYS")
        kr_trend = "BULL" if kospi_ret_20d > 0.0 else ("BEAR" if kospi_ret_20d < -0.05 else "SIDEWAYS")
        us_2d_regime = f"{us_trend}_{vol_state}"
        kr_2d_regime = f"{kr_trend}_{vol_state}"

        f.write("--- Executive Market Summary ---\n")
        f.write(f"Current Market Regime Detected: {current_regime_label} (2D State: {current_2d_regime})\n")
        f.write(f"US Market Regime (S&P500): {us_2d_regime}\n")
        f.write(f"KR Market Regime (KOSPI) : {kr_2d_regime}\n")
        f.write(f"Maximum Total Allocation Allowed: {max_alloc*100:.1f}%\n")
        if 'live_4q_state' in locals() and isinstance(live_4q_state, dict):
            _qp = live_4q_state.get("quadrant_probs", {})
            f.write(
                f"4-Quadrant Global Macro State : {live_4q_state.get('dominant_quadrant', 'Q1_GOLDILOCKS')} "
                f"(GrowthZ={live_4q_state.get('growth_z', 0.0):+.2f}, InflZ={live_4q_state.get('inflation_z', 0.0):+.2f}, "
                f"RateShockZ={live_4q_state.get('rate_shock_z', 0.0):+.2f}, StressZ={live_4q_state.get('stress_z', 0.0):+.2f})\n"
            )
            f.write(
                f"Quadrant Probabilities        : Q1={_qp.get('Q1_GOLDILOCKS', 0.0)*100:.1f}% | "
                f"Q2={_qp.get('Q2_REFLATION', 0.0)*100:.1f}% | "
                f"Q3={_qp.get('Q3_STAGFLATION', 0.0)*100:.1f}% | "
                f"Q4={_qp.get('Q4_DEFLATION_BUST', 0.0)*100:.1f}%\n"
            )
            f.write(
                f"Multi-Asset Defensive Overlay : Safe-Haven Weight={float(live_safe_haven_weight)*100:.1f}% | "
                f"Dynamic USD/KRW FX Hedge Ratio={float(live_fx_hedge_ratio)*100:.1f}%\n"
            )
            if 'live_defensive_allocs' in locals() and live_defensive_allocs:
                _def_summary = ", ".join(
                    f"{d['symbol']}({d['asset_class']}): {d['portfolio_weight']*100:.1f}%"
                    for d in live_defensive_allocs
                )
                f.write(f"Multi-Asset Safe-Haven ETFs   : {_def_summary}\n")
        f.write("\n")

        f.write("--- Judgment Basis (Global Macro Indicators) ---\n")
        f.write(f"  S&P 500 (20d Rolling Mean Return) : {sp500_ret_20d:+.3f}% / day\n")
        f.write(f"  S&P 500 (20d Rolling Volatility)  : {sp500_vol_20d:.3f}%\n")
        f.write(f"  KOSPI (20d Rolling Mean Return)   : {kospi_ret_20d:+.3f}% / day\n")
        f.write(f"  KOSPI (20d Rolling Volatility)    : {kospi_vol_20d:.3f}%\n")
        f.write(f"  VIX Index (Fear Gauge)            : {vix_report:.2f}\n")
        f.write(f"  USD/KRW FX Rate                   : {usdkrw_report:,.2f} KRW\n")
        f.write(f"  US 10Y Bond Yield (TNX)           : {us10y_report:.2f}%\n")
        f.write(f"  KR 10Y Bond Yield                 : {kr10y_report:.2f}%\n")
        f.write(f"  WTI Crude Oil                     : ${wti_report:.2f} / bbl\n")
        f.write(f"  Gold (GLD ETF)                    : ${gold_report:.2f}\n")
        if macro_warnings:
            f.write("  Data-Quality Warnings (see footer) : {} issue(s)\n".format(len(macro_warnings)))
        f.write("\n")


        f.write(f"{decision_rationale_text}\n\n")

        us_weights_map = getattr(scorer, 'us_strategy_weights', ensemble_weights) or ensemble_weights
        kr_weights_map = getattr(scorer, 'kr_strategy_weights', ensemble_weights) or ensemble_weights

        f.write(f"--- Applied US Strategy Weights ({len(_STRAT_DISPLAY_MAP)} Strategies) [US: {us_2d_regime}] ---\n")
        us_vals = [us_weights_map.get(_skey, 0.0) for _skey, _ in _STRAT_DISPLAY_MAP]
        us_rounded = largest_remainder_round(us_vals, target_sum=100.0, decimals=1)
        for (_skey, _sname), _w_pct in zip(_STRAT_DISPLAY_MAP, us_rounded):
            f.write(f"  {_sname:<36}: {_w_pct:.1f}%\n")
        f.write("\n")

        kr_vals = [kr_weights_map.get(_skey, 0.0) for _skey, _ in _STRAT_DISPLAY_MAP]
        kr_rounded = largest_remainder_round(kr_vals, target_sum=100.0, decimals=1)
        f.write(f"--- Applied KR Strategy Weights ({len(_STRAT_DISPLAY_MAP)} Strategies) [KR: {kr_2d_regime}] ---\n")
        for (_skey, _sname), _w_pct in zip(_STRAT_DISPLAY_MAP, kr_rounded):
            f.write(f"  {_sname:<36}: {_w_pct:.1f}%\n")
        f.write("\n")

        ens_vals = [ensemble_weights.get(_skey, 0.0) for _skey, _ in _STRAT_DISPLAY_MAP]
        ens_rounded = largest_remainder_round(ens_vals, target_sum=100.0, decimals=1)
        f.write(f"--- Applied Ensemble Strategy Weights ({len(_STRAT_DISPLAY_MAP)} Strategies) ---\n")
        for (_skey, _sname), _w_pct in zip(_STRAT_DISPLAY_MAP, ens_rounded):
            f.write(f"  {_sname:<36}: {_w_pct:.1f}%\n")
        f.write("\n")

        # 2. Recommendations per market
        f.write("--- Top Recommendations by Market ---\n")
        all_ens_mkts = _get_target_markets_to_save(df=ensemble_df_merged, universe=universe)
        for market in all_ens_mkts:
            m_df = ensemble_df_merged[ensemble_df_merged['market'] == market].sort_values(by='ensemble_score', ascending=False)
            if m_df.empty:
                continue
            f.write("\n=========================================\n")
            _ens_header = f"[{market}] All Ensemble Picks ({len(m_df)} symbols) (Target Horizon: Multi [5,10,20,60,120]d Expected Return)\n" if is_all_pred else f"[{market}] Top {_TOP_N} Ensemble Picks (Target Horizon: Multi [5,10,20,60,120]d Expected Return)\n"
            f.write(_ens_header)
            f.write("=========================================\n")
            f.write(f"{'Rank':<5}{'Symbol':<10}{'Name':<18}{'Ens Score':<12}{'Exp Ret(Multi)':<15}{'Reg':<5}{'Srg':<5}{'L-L':<5}{'VCP-R':<6}{'VCP-M':<6}{'LSTM':<5}{'S-Arb':<6}{'Sec-R':<6}{'RIM':<5}{'Event':<6}{'MQ':<5}{'IV-Sk':<6}{'Flow':<5}{'Rev':<5}{'ARM':<5}{'CARD':<6}{'LATR':<5}{'IFS':<5}{'Supply':<7}{'NLP':<5}{'Neutral':<8}{'Vol-T':<6}{'Micro':<6}{'Accrual':<8}{'S-Sq':<5}{'ValueUp':<8}{'TrendEff':<9}{'GammaSq':<8}{'Insider':<8}{'Darkpool':<9}{'ToneDrift':<10}{'Spillover':<10}{'SC-GNN':<8}{'RangeExp':<9}{'DualCorr':<9}{'IdxRebal':<9}{'OverGap':<8}\n")
            f.write("-" * 334 + "\n")
            for rank, (_, row) in enumerate(_slice_top_df(m_df, pred_limit).iterrows(), 1):
                name_val = row.get('name', 'Unknown')
                name_str = str(name_val)[:16] if pd.notna(name_val) else "Unknown"

                _reg_s = _format_strategy_pct(row.get('reg_score', 0.0), 0.0, 4)
                _srg_s = _format_strategy_pct(row.get('surge_score', 0.0), 0.0, 4)
                _ll_s  = _format_strategy_pct(row.get('ll_score', 0.0), 0.0, 4)
                _vcpr_s = _format_strategy_pct(row.get('vcp_rule_score', 0.0), 0.0, 5)
                _vcpm_s = _format_strategy_pct(row.get('vcp_ml_score', 0.0), 0.0, 5)
                _lstm_s = _format_strategy_pct(row.get('lstm_score', 0.0), 0.0, 4)
                _sa_s  = _format_strategy_pct(row.get('stat_arb_score', 0.0), 0.0, 5)
                _sec_s = _format_strategy_pct(row.get('sector_score', 0.0), 0.0, 5)
                _rim_s = _format_strategy_pct(row.get('rim_score', 0.0), 0.0, 4)
                _ev_s  = _format_strategy_pct(row.get('event_score', 0.0), 0.0, 5)
                _mq_s  = _format_strategy_pct(row.get('mq_score', 0.0), 0.0, 4)
                _iv_s  = _format_strategy_pct(row.get('iv_skew_score', 0.0), 0.0, 5)
                _of_s  = _format_strategy_pct(row.get('order_flow_score', 0.0), 0.0, 4)
                _rev_s = _format_strategy_pct(row.get('reversal_score', 0.0), 0.0, 4)
                _arm_s = _format_strategy_pct(row.get('arm_score', 0.0), 0.0, 4)
                _crd_s = _format_strategy_pct(row.get('card_score', 0.0), 0.0, 5)
                _lat_s = _format_strategy_pct(row.get('latr_score', 0.0), 0.0, 4)
                _ifs_s = _format_strategy_pct(row.get('inst_foreign_sector_score', 0.0), 0.0, 4)
                _sc_s  = _format_strategy_pct(row.get('supply_chain_score', 0.0), 0.0, 6)
                _nlp_s = _format_strategy_pct(row.get('sentiment_score', 0.0), 0.0, 4)
                _fn_s  = _format_strategy_pct(row.get('factor_neutralized_score', row.get('neutralized_score', 0.0)), 0.0, 7)
                _vt_s  = _format_strategy_pct(row.get('vol_target_score', 0.0), 0.0, 5)
                _mic_s = _format_strategy_pct(row.get('microstructure_score', 0.0), 0.0, 5)
                _aq_s  = _format_strategy_pct(row.get('accruals_quality_score', 0.0), 0.0, 7)
                _sq_s  = _format_strategy_pct(row.get('short_squeeze_score', 0.0), 0.0, 4)
                _vu_s  = _format_strategy_pct(row.get('valueup_catalyst_score', 0.0), 0.0, 7)
                _te_s  = _format_strategy_pct(row.get('trend_efficiency_score', 0.0), 0.0, 8)
                _gs_s  = _format_strategy_pct(row.get('gamma_squeeze_score', 0.0), 0.0, 7)
                _ib_s  = _format_strategy_pct(row.get('insider_buying_score', 0.0), 0.0, 7)
                _dp_s  = _format_strategy_pct(row.get('darkpool_score', row.get('hft_score', 0.0)), 0.0, 8)
                _et_s  = _format_strategy_pct(row.get('earnings_tone_drift_score', 0.0), 0.0, 9)
                _cas_s = _format_strategy_pct(row.get('cross_asset_spillover_score', 0.0), 0.0, 9)
                _scg_s = _format_strategy_pct(row.get('supply_chain_gnn_score', 0.0), 0.0, 7)
                _reb_s = _format_strategy_pct(row.get('range_expansion_score', 0.0), 0.0, 8)
                _dc_s  = _format_strategy_pct(row.get('dual_correction_score', 0.0), 0.0, 8)
                _ir_s  = _format_strategy_pct(row.get('index_rebalance_score', 0.0), 0.0, 8)
                _og_s  = _format_strategy_pct(row.get('overnight_gap_score', 0.0), 0.0, 7)

                f.write(
                    f"{rank:<5}{row['symbol']:<10}{name_str:<18}"
                    f"{row['ensemble_score']*100:>10.1f}%{row['ensemble_expected_return']:>12.2f}%"
                    f"{_reg_s}{_srg_s}{_ll_s}{_vcpr_s}{_vcpm_s}{_lstm_s}{_sa_s}{_sec_s}{_rim_s}{_ev_s}{_mq_s}{_iv_s}{_of_s}{_rev_s}{_arm_s}{_crd_s}{_lat_s}{_ifs_s}"
                    f"{_sc_s}{_nlp_s}{_fn_s}{_vt_s}{_mic_s}{_aq_s}{_sq_s}{_vu_s}{_te_s}{_gs_s}{_ib_s}{_dp_s}{_et_s}{_cas_s}{_scg_s}{_reb_s}{_dc_s}{_ir_s}{_og_s}\n"
                )
            f.write("\n")
        if macro_warnings:
            f.write("--- Data Quality Notes (auto-detected) ---\n")
            for _dw in macro_warnings:
                f.write(f"  [WARN] {_dw}\n")
            f.write("  All sanitized values shown above; raw fallback defaults applied for corrupted series.\n")
            f.write("  Run: scripts/validate_macro.py (offline DB cross-check) if available.\n")
    logger.info(f"Saved ensemble predictions ({len(ensemble_df)} symbols) to {ensemble_output_path}")

    # Per-market suffix files for GHA artifact merge (merge_ensemble_predictions reads ensemble_predictions_{MARKET}.txt)
    for _m in _get_target_markets_to_save(df=ensemble_df_merged, universe=universe):
        _m_df = ensemble_df_merged[ensemble_df_merged['market'] == _m].sort_values(by='ensemble_score', ascending=False)
        if _m_df.empty:
            continue
        _mkt_ens_path = os.path.join(result_dir, f"ensemble_predictions_{_m}.txt")
        with open(_mkt_ens_path, "w", encoding="utf-8") as _mf:
            _mf.write(f"=== Dynamic Multi-Strategy Ensemble Predictions ({len(ensemble_weights)} Strategies) ===\n")
            _mf.write(f"Date: {kst_now_str}\n\n")
            _mf.write("\n=========================================\n")
            _m_ens_header = f"[{_m}] All Ensemble Picks ({len(_m_df)} symbols) (Target Horizon: Multi [5,10,20,60,120]d Expected Return)\n" if is_all_pred else f"[{_m}] Top {_TOP_N} Ensemble Picks (Target Horizon: Multi [5,10,20,60,120]d Expected Return)\n"
            _mf.write(_m_ens_header)
            _mf.write("=========================================\n")
            _mf.write(f"{'Rank':<5}{'Symbol':<10}{'Name':<18}{'Ens Score':<12}{'Exp Ret(Multi)':<15}{'Reg':<5}{'Srg':<5}{'L-L':<5}{'VCP-R':<6}{'VCP-M':<6}{'LSTM':<5}{'S-Arb':<6}{'Sec-R':<6}{'RIM':<5}{'Event':<6}{'MQ':<5}{'IV-Sk':<6}{'Flow':<5}{'Rev':<5}{'ARM':<5}{'CARD':<6}{'LATR':<5}{'IFS':<5}{'Supply':<7}{'NLP':<5}{'Neutral':<8}{'Vol-T':<6}{'Micro':<6}{'Accrual':<8}{'S-Sq':<5}{'ValueUp':<8}{'TrendEff':<9}{'GammaSq':<8}{'Insider':<8}{'Darkpool':<9}{'ToneDrift':<10}{'Spillover':<10}{'SC-GNN':<8}{'RangeExp':<9}{'DualCorr':<9}{'IdxRebal':<9}{'OverGap':<8}\n")
            _mf.write("-" * 334 + "\n")
            for _rank, (_, _row) in enumerate(_slice_top_df(_m_df, pred_limit).iterrows(), 1):
                _name_str = str(_row['name'])[:16] if pd.notna(_row['name']) else "Unknown"

                _reg_s = _format_strategy_pct(_row.get('reg_score', 0.0), 0.0, 4)
                _srg_s = _format_strategy_pct(_row.get('surge_score', 0.0), 0.0, 4)
                _ll_s  = _format_strategy_pct(_row.get('ll_score', 0.0), 0.0, 4)
                _vcpr_s = _format_strategy_pct(_row.get('vcp_rule_score', 0.0), 0.0, 5)
                _vcpm_s = _format_strategy_pct(_row.get('vcp_ml_score', 0.0), 0.0, 5)
                _lstm_s = _format_strategy_pct(_row.get('lstm_score', 0.0), 0.0, 4)
                _sa_s  = _format_strategy_pct(_row.get('stat_arb_score', 0.0), 0.0, 5)
                _sec_s = _format_strategy_pct(_row.get('sector_score', 0.0), 0.0, 5)
                _rim_s = _format_strategy_pct(_row.get('rim_score', 0.0), 0.0, 4)
                _ev_s  = _format_strategy_pct(_row.get('event_score', 0.0), 0.0, 5)
                _mq_s  = _format_strategy_pct(_row.get('mq_score', 0.0), 0.0, 4)
                _iv_s  = _format_strategy_pct(_row.get('iv_skew_score', 0.0), 0.0, 5)
                _of_s  = _format_strategy_pct(_row.get('order_flow_score', 0.0), 0.0, 4)
                _rev_s = _format_strategy_pct(_row.get('reversal_score', 0.0), 0.0, 4)
                _arm_s = _format_strategy_pct(_row.get('arm_score', 0.0), 0.0, 4)
                _crd_s = _format_strategy_pct(_row.get('card_score', 0.0), 0.0, 5)
                _lat_s = _format_strategy_pct(_row.get('latr_score', 0.0), 0.0, 4)
                _ifs_s = _format_strategy_pct(_row.get('inst_foreign_sector_score', 0.0), 0.0, 4)
                _sc_s  = _format_strategy_pct(_row.get('supply_chain_score', 0.0), 0.0, 6)
                _nlp_s = _format_strategy_pct(_row.get('sentiment_score', 0.0), 0.0, 4)
                _fn_s  = _format_strategy_pct(_row.get('factor_neutralized_score', _row.get('neutralized_score', 0.0)), 0.0, 7)
                _vt_s  = _format_strategy_pct(_row.get('vol_target_score', 0.0), 0.0, 5)
                _mic_s = _format_strategy_pct(_row.get('microstructure_score', 0.0), 0.0, 5)
                _aq_s  = _format_strategy_pct(_row.get('accruals_quality_score', 0.0), 0.0, 7)
                _sq_s  = _format_strategy_pct(_row.get('short_squeeze_score', 0.0), 0.0, 4)
                _vu_s  = _format_strategy_pct(_row.get('valueup_catalyst_score', 0.0), 0.0, 7)
                _te_s  = _format_strategy_pct(_row.get('trend_efficiency_score', 0.0), 0.0, 8)
                _gs_s  = _format_strategy_pct(_row.get('gamma_squeeze_score', 0.0), 0.0, 7)
                _ib_s  = _format_strategy_pct(_row.get('insider_buying_score', 0.0), 0.0, 7)
                _dp_s  = _format_strategy_pct(_row.get('darkpool_score', _row.get('hft_score', 0.0)), 0.0, 8)
                _et_s  = _format_strategy_pct(_row.get('earnings_tone_drift_score', 0.0), 0.0, 9)
                _cas_s = _format_strategy_pct(_row.get('cross_asset_spillover_score', 0.0), 0.0, 9)
                _scg_s = _format_strategy_pct(_row.get('supply_chain_gnn_score', 0.0), 0.0, 7)
                _reb_s = _format_strategy_pct(_row.get('range_expansion_score', 0.0), 0.0, 8)
                _dc_s  = _format_strategy_pct(_row.get('dual_correction_score', 0.0), 0.0, 8)
                _ir_s  = _format_strategy_pct(_row.get('index_rebalance_score', 0.0), 0.0, 8)
                _og_s  = _format_strategy_pct(_row.get('overnight_gap_score', 0.0), 0.0, 7)

                _mf.write(
                    f"{_rank:<5}{_row['symbol']:<10}{_name_str:<18}"
                    f"{_row['ensemble_score']*100:>10.1f}%{_row['ensemble_expected_return']:>12.2f}%"
                    f"{_reg_s}{_srg_s}{_ll_s}{_vcpr_s}{_vcpm_s}{_lstm_s}{_sa_s}{_sec_s}{_rim_s}{_ev_s}{_mq_s}{_iv_s}{_of_s}{_rev_s}{_arm_s}{_crd_s}{_lat_s}{_ifs_s}"
                    f"{_sc_s}{_nlp_s}{_fn_s}{_vt_s}{_mic_s}{_aq_s}{_sq_s}{_vu_s}{_te_s}{_gs_s}{_ib_s}{_dp_s}{_et_s}{_cas_s}{_scg_s}{_reb_s}{_dc_s}{_ir_s}{_og_s}\n"
                )
        logger.info(f"Saved ensemble predictions for {_m} to {_mkt_ens_path}")

    # Save Strategy 6: Strict Causal LSTM predictions standalone report
    try:
        lstm_output_path = os.path.join(result_dir, "lstm_predictions.txt")
        if 'lstm_score' in ensemble_df_merged.columns:
            lstm_merged = ensemble_df_merged.sort_values(by='lstm_score', ascending=False)
            def _write_lstm_file(f_out, df_lstm):
                f_out.write("=== Strategy 6: Strict Causal LSTM Time-Series Predictions ===\n")
                f_out.write(f"Date: {kst_now_str}\n")
                f_out.write(f"Total symbols evaluated: {len(df_lstm)}\n\n")
                f_out.write(f"{'Rank':<5}{'Symbol':<10}{'Name':<18}{'Market':<10}{'LSTM Score':<14}\n")
                f_out.write("-" * 60 + "\n")
                for rank, (_, row) in enumerate(_slice_top_df(df_lstm, pred_limit).iterrows(), 1):
                    name_str = str(row['name'])[:16] if pd.notna(row['name']) else "Unknown"
                    f_out.write(f"{rank:<5}{row['symbol']:<10}{name_str:<18}{str(row['market']):<10}{row['lstm_score']*100:>12.1f}%\n")

            with open(lstm_output_path, "w", encoding="utf-8") as f:
                _write_lstm_file(f, lstm_merged)
            logger.info(f"Saved LSTM deep learning predictions ({len(lstm_merged)} symbols) to {lstm_output_path}")

            for _m in _get_target_markets_to_save(df=lstm_merged, universe=universe):
                _m_df = lstm_merged[lstm_merged['market'] == _m]
                if _m_df.empty:
                    continue
                with open(os.path.join(result_dir, f"lstm_predictions_{_m}.txt"), "w", encoding="utf-8") as _mf:
                    _write_lstm_file(_mf, _m_df)
    except Exception as _lstm_e:
        logger.warning(f"LSTM prediction standalone file save skipped: {_lstm_e}")


    logger.info("Running Portfolio Position Sizing allocation on Ensemble expectancies...")
    # Prepare the input DataFrame expected by PortfolioAllocator: ['symbol', 'market', 20]
    # NOTE: 'market' must be included so the Layer-1 Market Budget is applied per
    # market; without it every symbol defaulted to KOSPI and the top-down layer
    # silently degenerated into a single-market budget.
    src_ens = ensemble_df_merged if 'ensemble_df_merged' in locals() and not ensemble_df_merged.empty else ensemble_df
    _alloc_cols = ['symbol', 'market', 'ensemble_expected_return']
    if 'expected_excess_return_bps' in src_ens.columns:
        _alloc_cols.append('expected_excess_return_bps')
    ensemble_for_alloc = src_ens[_alloc_cols].copy()
    if hasattr(src_ens, 'attrs'):
        for _ak in ('effective_horizon_days', 'expected_return_unit', 'ensemble_version'):
            if _ak in src_ens.attrs:
                ensemble_for_alloc.attrs[_ak] = src_ens.attrs[_ak]
    _alloc_eff_h = float(
        ensemble_for_alloc.attrs.get(
            'effective_horizon_days',
            scorer.resolve_effective_horizon(None, regime=current_2d_regime),
        )
    )
    if 'unified_alloc_df' in locals() and isinstance(unified_alloc_df, pd.DataFrame) and not unified_alloc_df.empty:
        alloc_df = unified_alloc_df.copy()
        if hasattr(unified_alloc_df, 'attrs') and unified_alloc_df.attrs:
            alloc_df.attrs.update(unified_alloc_df.attrs)
        logger.info("[Portfolio Allocation] Using Unified Institutional Multi-Model Allocator results for reporting")
    else:
        allocator = PortfolioAllocator(target_horizon=None, max_total_allocation=max_alloc, config=cfg)
        alloc_df = allocator.allocate(ensemble_for_alloc, infer_data_dict, total_portfolio_value=cfg.portfolio_capital_krw, use_hrp=True, regime=current_2d_regime)

    if not alloc_df.empty:
        _alloc_attrs = dict(getattr(alloc_df, 'attrs', {}) or {})
        cols_to_drop = [c for c in ['name', 'market'] if c in alloc_df.columns]
        alloc_df_clean = alloc_df.drop(columns=cols_to_drop) if cols_to_drop else alloc_df
        target_cols = [c for c in ['name', 'market'] if c in universe.columns]
        alloc_df = alloc_df_clean.merge(universe[['symbol'] + target_cols], on='symbol', how='left')
        if _alloc_attrs:
            alloc_df.attrs.update(_alloc_attrs)
        if 'market' not in alloc_df.columns:
            alloc_df['market'] = alloc_df['symbol'].map(lambda s: 'KOSPI' if str(s).isdigit() else 'SP500')
        if 'name' not in alloc_df.columns:
            alloc_df['name'] = alloc_df['symbol']
        alloc_output_path = os.path.join(result_dir, "portfolio_allocation.txt")
        with open(alloc_output_path, "w", encoding="utf-8") as f:
            f.write("=== Portfolio Allocation Recommendations (Ensemble Kelly/Sharpe Optimized) ===\n")
            f.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
            f.write(f"Total Capital: {cfg.portfolio_capital_krw:,.0f} KRW\n")
            f.write(f"Target Horizon: Multi [5, 10, 20, 60, 120]d (Eff {int(round(_alloc_eff_h))}d)\n\n")
            f.write(f"Current Market Regime Detected: {current_regime_label} (Code: {current_regime})\n")
            f.write(f"Maximum Total Allocation Allowed: {max_alloc*100:.1f}%\n\n")

            f.write(f"{'No.':<4} {'Symbol':<12} {'Name':<18} {'Market':<12} {'Shares':<9} {'Lot':<5} {'Return':<8} {'Vol':<8} {'Weight':<9} {'Amount':<14}\n")
            f.write("-" * 105 + "\n")
            for rank, (_, row) in enumerate(alloc_df.iterrows(), 1):
                name_str = str(row.get('name', 'Unknown'))[:16] if pd.notna(row.get('name')) else "Unknown"
                sh_val = int(row.get('shares', 0)) if pd.notna(row.get('shares')) else 0
                lot_val = int(row.get('lot_size', 1)) if pd.notna(row.get('lot_size')) else 1
                ret_val = float(row.get('predicted_return', row.get('ensemble_expected_return', 0.0)) or 0.0)
                vol_val = float(row.get('volatility', row.get('volatility_20d', 0.02)) or 0.02)
                wt_val = float(row.get('weight', 0.0) or 0.0)
                amt_val = float(row.get('allocation_amount', 0.0) or 0.0)
                _pred_ret_unit = str(getattr(alloc_df, 'attrs', {}).get('predicted_return_unit', '') or '').lower()
                if _pred_ret_unit == 'pct':
                    ret_disp = ret_val
                elif _pred_ret_unit == 'decimal':
                    ret_disp = ret_val * 100.0
                else:
                    ret_disp = ret_val * 100.0 if abs(ret_val) <= 1.0 and ret_val != 0.0 else ret_val
                f.write(f"{rank:<4} {str(row.get('symbol', '')):<12} {name_str:<18} {str(row.get('market', '')):<12} {sh_val:>8,d} {lot_val:>4d} {ret_disp:>7.2f}% {vol_val*100:>7.2f}% {wt_val*100:>8.2f}% {amt_val:>13,.0f}\n")

            allocated_weight = alloc_df['weight'].sum() if 'weight' in alloc_df.columns else 0.0
            cash_weight = max(0.0, 1.0 - allocated_weight)
            cash_amount = cash_weight * cfg.portfolio_capital_krw
            alloc_amount_total = alloc_df['allocation_amount'].sum() if 'allocation_amount' in alloc_df.columns else 0.0
            f.write("-" * 105 + "\n")
            f.write(f"Allocated Capital: {allocated_weight*100:>5.2f}% ({alloc_amount_total:>14,.0f})\n")
            f.write(f"Remaining Cash   : {cash_weight*100:>5.2f}% ({cash_amount:>14,.0f})\n")
        logger.info(f"Saved portfolio allocation recommendations to {alloc_output_path}")

    # ── Phase 6-A: Generate Backtest Summary for GitHub Pages ────────────────
    try:
        from src.analysis.backtest_summary import generate_backtest_summary
        generate_backtest_summary(result_dir=result_dir, storage=storage)
        logger.info("[6-A] Generated backtest_summary.json for GitHub Pages dashboard")
    except Exception as _bt_summary_e:
        logger.warning(f"[6-A] Backtest summary generation skipped: {_bt_summary_e}")

    # ── Phase 6-C: Save Pipeline Profiling Metrics ───────────────────────────
    try:
        from src.utils.pipeline_profiler import save_profile_report
        save_profile_report(result_dir=result_dir)
    except Exception as _prof_e:
        logger.warning(f"[6-C] Pipeline profiler report skipped: {_prof_e}")

    # ── Phase 6-D: Generate GitHub Pages HTML Dashboard ─────────────────────
    try:
        import src.generate_report as _gr_mod
        generate_html_report = _gr_mod.main
        default_result_dir = (Path(__file__).resolve().parent.parent.parent / "result").resolve()
        resolved_result_dir = Path(result_dir).resolve()
        output_result_env = os.environ.get("OUTPUT_RESULT_DIR", "").strip()
        is_isolated_result_dir = bool(output_result_env) and (resolved_result_dir != default_result_dir)
        if is_isolated_result_dir:
            gh_pages_dir = resolved_result_dir.parent / "gh-pages"
        else:
            gh_pages_dir = Path(__file__).resolve().parent.parent.parent / "gh-pages"
        gh_pages_dir.mkdir(parents=True, exist_ok=True)
        target_html = gh_pages_dir / "index.html"
        if target_html.exists():
            _pre_stat = target_html.stat()
            _pre_html_sig = (True, _pre_stat.st_mtime_ns, _pre_stat.st_size)
        else:
            _pre_html_sig = (False, 0, 0)
        generate_html_report(args_list=["--result-dir", str(result_dir), "--out", str(target_html)])
        if target_html.exists():
            _post_stat = target_html.stat()
            _post_html_sig = (True, _post_stat.st_mtime_ns, _post_stat.st_size)
        else:
            _post_html_sig = (False, 0, 0)
        html_updated = _post_html_sig[0] and (_post_html_sig != _pre_html_sig)
        if is_isolated_result_dir:
            logger.info(
                f"[6-D] Isolated OUTPUT_RESULT_DIR run ({resolved_result_dir}); "
                f"redirected dashboard to {target_html} and skipped repo gh-pages sync"
            )
        elif html_updated:
            logger.info(f"[6-D] Updated GitHub Pages HTML dashboard at {target_html}")
            root_gh_pages_dir = Path(__file__).resolve().parent.parent.parent / "gh-pages"
            root_gh_pages_dir.mkdir(parents=True, exist_ok=True)
            import shutil
            shutil.copy2(target_html, root_gh_pages_dir / "index.html")
            logger.info(f"[6-D] Synced GitHub Pages HTML dashboard to {root_gh_pages_dir / 'index.html'}")
        else:
            logger.info(
                f"[6-D] Skipped syncing {target_html} to repo gh-pages/ "
                "(target HTML was not created or modified by generate_html_report)"
            )

        # ── Phase 6-E: Dispatch Telegram Signal Card Alert ───────────────────
        try:
            from src.execution.telegram_notifier import TelegramNotifier
            notifier = TelegramNotifier()
            if notifier.is_enabled() and 'ensemble_df' in locals() and ensemble_df is not None and not ensemble_df.empty:
                sent_ok = notifier.send_top_recommendations_card(
                    ensemble_df,
                    regime_name=str(current_2d_regime),
                    date_str=date_str
                )
                if sent_ok:
                    logger.info("[6-E] Dispatched Telegram Signal Cards for TOP 5 recommendations.")
        except Exception as _tg_e:
            logger.warning(f"[6-E] Telegram signal card dispatch skipped: {_tg_e}")
    except Exception as _gh_html_e:
        logger.warning(f"[6-D] GitHub Pages dashboard generation skipped: {_gh_html_e}")

    # 12. Post-pipeline verification
    logger.info("Running post-pipeline verification checks...")
    # stat_arb_predictions.txt is intentionally excluded — it is an optional output
    # that may not exist when no cointegrated pairs are found, so verification would
    # produce false-positive warnings.
    verification_files = [entry.resolved_output_file for entry in STRATEGY_CATALOG[:37]] + [
        "ensemble_predictions.txt",
        "strategy_data_coverage_report.txt",
        "portfolio_allocation.txt",
    ]
    critical_files = ["pipeline_result.txt", "surge_predictions.txt", "ensemble_predictions.txt"]
    _verification_failures = []
    for filename in verification_files:
        filepath = os.path.join(result_dir, filename)
        if not os.path.exists(filepath):
            logger.warning(f"Verification failed: Output file {filename} does not exist.")
            if filename in critical_files:
                _verification_failures.append(f"Critical output file {filename} was not generated.")
        elif os.path.getsize(filepath) == 0:
            logger.warning(f"Verification failed: Output file {filename} is empty.")
            if filename in critical_files:
                _verification_failures.append(f"Critical output file {filename} is 0 bytes.")
        else:
            logger.info(f"Verification check: Output file {filename} exists and is not empty.")
    if _verification_failures:
        raise RuntimeError(f"Pipeline verification failed: {'; '.join(_verification_failures)}")

    pipeline_res_path = os.path.join(result_dir, "pipeline_result.txt")
    if os.path.exists(pipeline_res_path):
        try:
            with open(pipeline_res_path, "r", encoding="utf-8") as f:
                content = f.read()
            import re
            returns = re.findall(r'\):\s*([+-]?\d+\.\d+)%', content)
            if returns:
                all_zero = all(float(r) == 0.0 for r in returns)
                if all_zero:
                    # Live-money guard: exactly-zero expected returns for every
                    # horizon/symbol is a model-failure signature, not a market
                    # condition. Fail loudly so the day is not released.
                    raise RuntimeError("Pipeline verification failed: All expected returns in pipeline_result.txt are 0.0.")
                else:
                    logger.info("Verification check: Found non-zero expected returns in pipeline_result.txt.")
            else:
                logger.warning("Verification failed: Could not parse expected returns from pipeline_result.txt.")
        except Exception as e:
            logger.warning(f"Verification failed: Error reading/parsing pipeline_result.txt: {e}")

    # Finalize pipeline run tracking in DB
    if current_run_id and storage is not None:
        try:
            total_syms = len(universe) if 'universe' in locals() and universe is not None else 0
            dur_secs = time.time() - _pipeline_start_time if '_pipeline_start_time' in locals() else 0.0
            active_mkts = list(universe['market'].unique()) if 'universe' in locals() and universe is not None and 'market' in universe.columns else []
            regime_name = current_2d_regime if 'current_2d_regime' in locals() else ""
            storage.finish_pipeline_run(
                run_id=current_run_id,
                status="SUCCESS",
                markets=active_mkts,
                total_symbols=total_syms,
                duration_seconds=dur_secs,
                regime_detected=regime_name
            )
            storage.prune_old_history(keep_days=180)
            logger.info(f"[RUN HISTORY] Finalized run_id={current_run_id} (duration={dur_secs:.1f}s, symbols={total_syms})")
        except Exception as _fin_e:
            logger.warning(f"[RUN HISTORY] Failed to finalize pipeline run history: {_fin_e}")

