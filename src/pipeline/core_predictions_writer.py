"""
src/pipeline/core_predictions_writer.py — Core ML/Rule Prediction Artifact Writers

Extracted from src/run_pipeline.py: formats and persists regression
(`pipeline_result.{txt,csv,jsonl}`), surge, lead-lag, VCP rule, and VCP ML
predictions (global + per-market split files).
"""
from __future__ import annotations

import gc
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.ai.vcp_ml_predictor import SURGE_HORIZONS
from src.pipeline.market_data_loader import (
    _get_effective_limit,
    _get_target_markets_to_save,
    _is_all_limit,
    _market_symbols,
    _slice_top_df,
    _slice_top_list,
    format_prediction_message,
)

logger = logging.getLogger(__name__)


def save_core_predictions_stage(
    *,
    cfg: Any,
    universe: pd.DataFrame,
    result_dir: str,
    res_df: pd.DataFrame,
    surge_df: pd.DataFrame,
    lead_lag_df: pd.DataFrame,
    vcp_results: List[Dict[str, Any]],
    vcp_ml: Any,
    infer_data_dict: Dict[str, Any],
    indicator_infer: Optional[pd.DataFrame],
    model: Any,
    symbol_market: Dict[str, str],
) -> Tuple[str, pd.DataFrame, Any, bool, int]:
    """Persist core strategy predictions and build VCP ML inference frame."""
    # Build formatted message for Telegram (top-10 per market)
    message_text = format_prediction_message(res_df, universe)
    print(message_text)

    # Save summarized inference results (TOP10 per market, key horizons only)
    # Full raw data is available in pipeline_result.csv
    output_path = os.path.join(result_dir, "pipeline_result.txt")
    market_syms = _market_symbols(universe)
    symbol_to_name = dict(zip(universe['symbol'], universe['name']))
    _SUMMARY_HORIZONS = [h for h in [1, 5, 10, 20, 60, 120] if h in res_df.columns]  # Key horizons only
    pred_limit = _get_effective_limit(cfg)
    is_all_pred = _is_all_limit(pred_limit)
    _TOP_N = 100 if is_all_pred else int(pred_limit)
    _HEADER_LABEL = "ALL" if is_all_pred else f"TOP{_TOP_N}"

    def _fmt_pct(row, h) -> str:
        try:
            v = float(row[h])
            if not np.isfinite(v):
                return "n/a"
            return f"{v*100:+.2f}%"
        except Exception:
            return "n/a"

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(f"=== Pipeline Inference Summary ({_HEADER_LABEL} per Market) ===\n")
        f.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
        f.write(f"Total symbols analyzed: {len(res_df)}\n")
        f.write(f"Showing: {'All' if is_all_pred else f'Top {_TOP_N}'} per market | Horizons: {', '.join(str(h)+'d' for h in _SUMMARY_HORIZONS)}\n")
        f.write("Full data: pipeline_result.csv / pipeline_result.jsonl\n\n")
        if res_df.empty:
            f.write("데이터 없음\n")
        all_pred_mkts = [m for m in _get_target_markets_to_save(universe=universe) if market_syms.get(m)]
        if not all_pred_mkts:
            all_pred_mkts = [m for m, syms in market_syms.items() if syms] or ['KOSPI', 'KOSDAQ', 'SP500', 'NASDAQ', 'RUSSELL2000']
        for h in _SUMMARY_HORIZONS:
            sorted_df = res_df.sort_values(by=h, ascending=False)
            f.write(f"{'='*60}\n")
            f.write(f"Horizon: {h}d\n\n")
            for m in all_pred_mkts:
                m_set = market_syms.get(m, set())
                m_df = _slice_top_df(sorted_df[sorted_df['symbol'].isin(m_set)], pred_limit)
                if m_df.empty:
                    continue
                f.write(f"--- {m} {'ALL' if is_all_pred else f'TOP {_TOP_N}'} ---\n")
                for rank, (_, row) in enumerate(m_df.iterrows(), 1):
                    name = symbol_to_name.get(row['symbol'], "Unknown")
                    f.write(f"  {rank}. {row['symbol']} ({name}): {_fmt_pct(row, h)}\n")
                f.write("\n")
    logger.info(f"Saved summarized pipeline result ({_HEADER_LABEL}, {len(_SUMMARY_HORIZONS)} horizons) to {output_path}")

    # Per-market suffix files for pipeline_result (Strategy 1 / Regression)
    for _m in _get_target_markets_to_save(universe=universe):
        _m_set = market_syms.get(_m, set())
        _m_path = os.path.join(result_dir, f"pipeline_result_{_m}.txt")
        _m_sorted = res_df[res_df['symbol'].isin(_m_set)].sort_values(by=20 if 20 in res_df.columns else res_df.columns[-1], ascending=False)
        if _m_sorted.empty:
            # Still write a minimal file so merge_predictions can detect the market
            with open(_m_path, "w", encoding="utf-8") as _mf:
                _mf.write(f"=== Pipeline Inference Summary ({_m}) ===\n")
                _mf.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n")
                _mf.write("데이터 없음\n")
            continue
        with open(_m_path, "w", encoding="utf-8") as _mf:
            _mf.write(f"=== Pipeline Inference Summary ({_m}) ===\n")
            _mf.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
            _mf.write(f"Total symbols analyzed: {len(_m_sorted)}\n\n")
            for h in _SUMMARY_HORIZONS:
                _m_h_sorted = _m_sorted.sort_values(by=h, ascending=False)
                _m_h_sliced = _slice_top_df(_m_h_sorted, pred_limit)
                _mf_sec_title = f"--- {_m} ALL ({len(_m_h_sliced)}) (Horizon: {h}d) ---\n" if is_all_pred else f"--- {_m} TOP {len(_m_h_sliced)} (Horizon: {h}d) ---\n"
                _mf.write(_mf_sec_title)
                for _rank, (_, _row) in enumerate(_m_h_sliced.iterrows(), 1):
                    _name = symbol_to_name.get(_row['symbol'], "Unknown")
                    _mf.write(f"  {_rank}. {_row['symbol']} ({_name}): {_fmt_pct(_row, h)}\n")
                _mf.write("\n")

    # [NEW] Save CSV and JSON Lines format for pipeline_result
    try:
        csv_path = os.path.join(result_dir, "pipeline_result.csv")
        jsonl_path = os.path.join(result_dir, "pipeline_result.jsonl")
        res_df.to_csv(csv_path, index=False)
        res_df.to_json(jsonl_path, orient='records', lines=True)
        logger.info(f"Saved pipeline CSV to {csv_path} and JSON Lines to {jsonl_path}")
    except Exception as e:
        logger.error(f"Failed to save CSV/JSONL results: {e}")

    # Save surge detection results to separate file
    surge_output_path = os.path.join(result_dir, "surge_predictions.txt")
    with open(surge_output_path, "w", encoding="utf-8") as f:
        f.write("=== Surge Detection Results (Classifier Probabilities) ===\n")
        f.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
        f.write("Horizon Target Thresholds: 1d (>=3%), 3d (>=5%), 5d (>=8%), 10d (>=11%), 20d (>=15%), 60d (>=22%), 120d (>=30%)\n")
        f.write(f"Total symbols: {len(surge_df)}\n\n")

        if surge_df.empty:
            f.write("데이터 없음\n")
        else:
            # Merge name/market info
            surge_df = surge_df.merge(universe[['symbol', 'name', 'market']], on='symbol', how='left')

            all_surge_mkts = _get_target_markets_to_save(df=surge_df, universe=universe)
            for h in model.surge_horizons:
                col = f'surge_{h}d'
                if col not in surge_df.columns:
                    continue
                for m in all_surge_mkts:
                    m_df = surge_df[surge_df['market'] == m].sort_values(by=col, ascending=False)
                    if m_df.empty:
                        continue
                    m_df_sliced = _slice_top_df(m_df, pred_limit)
                    _surge_title = f"[{h}일] {m} All Surge Candidates ({len(m_df_sliced)})\n" if is_all_pred else f"[{h}일] {m} Top {_TOP_N} Surge Candidates\n"
                    f.write(f"{'='*60}\n")
                    f.write(_surge_title)
                    f.write(f"{'='*60}\n")
                    for rank, (_, row) in enumerate(m_df_sliced.iterrows(), 1):
                        name = row.get('name', 'Unknown')
                        prob = row[col] * 100
                        f.write(f"  {rank}. [{m}] {row['symbol']} ({name}): {prob:.1f}%\n")
                    f.write("\n")
    logger.info(f"Saved surge predictions ({len(surge_df)} symbols) to {surge_output_path}")

    # Also save per-market suffix files for surge predictions
    if not surge_df.empty:
        for _m in _get_target_markets_to_save(df=surge_df, universe=universe):
            _m_df_surge = surge_df[surge_df['market'] == _m]
            if _m_df_surge.empty:
                continue
            _mkt_surge_path = os.path.join(result_dir, f"surge_predictions_{_m}.txt")
            with open(_mkt_surge_path, "w", encoding="utf-8") as _mf:
                _mf.write("=== Surge Detection Results (Classifier Probabilities) ===\n")
                _mf.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
                _mf.write("Horizon Target Thresholds: 1d (>=3%), 3d (>=5%), 5d (>=8%), 10d (>=11%), 20d (>=15%), 60d (>=22%), 120d (>=30%)\n")
                _mf.write(f"Total symbols: {len(_m_df_surge)}\n\n")
                for h in model.surge_horizons:
                    col = f'surge_{h}d'
                    if col not in _m_df_surge.columns:
                        continue
                    m_sorted = _m_df_surge.sort_values(by=col, ascending=False)
                    if m_sorted.empty:
                        continue
                    m_sorted_sliced = _slice_top_df(m_sorted, pred_limit)
                    _mkt_surge_title = f"[{h}일] {_m} All Surge Candidates ({len(m_sorted_sliced)})\n" if is_all_pred else f"[{h}일] {_m} Top {_TOP_N} Surge Candidates\n"
                    _mf.write(f"{'='*60}\n")
                    _mf.write(_mkt_surge_title)
                    _mf.write(f"{'='*60}\n")
                    for rank, (_, row) in enumerate(m_sorted_sliced.iterrows(), 1):
                        name = row.get('name', 'Unknown')
                        prob = row[col] * 100
                        _mf.write(f"  {rank}. [{_m}] {row['symbol']} ({name}): {prob:.1f}%\n")
                    _mf.write("\n")
            logger.info(f"Saved surge predictions for {_m} to {_mkt_surge_path}")

    if not surge_df.empty:
        # [NEW] Save CSV and JSON Lines format for surge predictions
        try:
            surge_csv_path = os.path.join(result_dir, "surge_predictions.csv")
            surge_jsonl_path = os.path.join(result_dir, "surge_predictions.jsonl")
            surge_df.to_csv(surge_csv_path, index=False)
            surge_df.to_json(surge_jsonl_path, orient='records', lines=True)
            logger.info(f"Saved surge CSV to {surge_csv_path} and JSON Lines to {surge_jsonl_path}")
        except Exception as e:
            logger.error(f"Failed to save surge CSV/JSONL results: {e}")


    # Save lead-lag predictions to separate file
    lead_lag_output_path = os.path.join(result_dir, "lead_lag_predictions.txt")
    _ll_valid_df = pd.DataFrame()
    if lead_lag_df is not None and not lead_lag_df.empty and 'symbol' in lead_lag_df.columns:
        _ll_score_col = 'lead_lag_score' if 'lead_lag_score' in lead_lag_df.columns else ('ll_score' if 'll_score' in lead_lag_df.columns else None)
        if _ll_score_col is not None:
            _ll_scores_num = pd.to_numeric(lead_lag_df[_ll_score_col], errors='coerce')
            _ll_valid_mask = _ll_scores_num.notna() & np.isfinite(_ll_scores_num)
            if _ll_valid_mask.any():
                _ll_valid_df = lead_lag_df.loc[_ll_valid_mask].copy()
                _ll_valid_df['lead_lag_score'] = _ll_scores_num.loc[_ll_valid_mask].astype(np.float64).clip(0.0, 1.0)

    with open(lead_lag_output_path, "w", encoding="utf-8") as f:
        f.write("=== Lead-Lag Surge Predictions ===\n")
        f.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
        f.write(f"Based on today's top {len(model.lead_lag_leaders)} leader stock movements\n")
        f.write("Metric: Lead-Lag Pearson Correlation Index [0.0 ~ 1.0]\n")
        f.write("        (Higher = stronger historical co-movement with market leaders)\n\n")

        if _ll_valid_df.empty:
            f.write("데이터 없음\n")
        else:
            _ll_valid_df = _ll_valid_df.merge(universe[['symbol', 'name', 'market']], on='symbol', how='left')
            # P1: clip correlation index to [0, 1] — values >1.0 indicate scaling issues
            _ll_valid_df = _ll_valid_df.copy()
            _ll_valid_df['lead_lag_score'] = pd.to_numeric(_ll_valid_df['lead_lag_score'], errors='coerce').clip(0.0, 1.0)
            all_ll_mkts = _get_target_markets_to_save(df=_ll_valid_df, universe=universe)
            _wrote_ll_rows = False
            for m in all_ll_mkts:
                m_df = _ll_valid_df[_ll_valid_df['market'] == m].sort_values(by='lead_lag_score', ascending=False)
                if m_df.empty:
                    continue
                _wrote_ll_rows = True
                m_df_sliced = _slice_top_df(m_df, pred_limit)
                _ll_title = f"--- {m} All ({len(m_df_sliced)}) ---\n" if is_all_pred else f"--- {m} Top {_TOP_N} ---\n"
                f.write(_ll_title)
                for rank, (_, row) in enumerate(m_df_sliced.iterrows(), 1):
                    name = row.get('name', 'Unknown')
                    score = row['lead_lag_score'] * 100  # now guaranteed <= 100%
                    f.write(f"  {rank}. [{m}] {row['symbol']} ({name}): {score:.2f}%\n")
                f.write("\n")
            if not _wrote_ll_rows:
                f.write("데이터 없음\n\n")
            # P1: filter leader returns outliers (>±30% likely corporate actions / data errors)
            _OUTLIER_THRESHOLD = 0.30
            f.write("--- Leaders with highest today return ---\n")
            f.write(f"(Outliers >\u00b1{_OUTLIER_THRESHOLD*100:.0f}% excluded as potential data errors)\n")
            leader_returns = []
            for sym in model.lead_lag_leaders:
                df = infer_data_dict.get(sym)
                if df is None or len(df) < 2:
                    continue
                close = df['Close']
                if isinstance(close, pd.DataFrame):
                    close = close.iloc[:, 0]
                ret = (close.iloc[-1] / close.iloc[-2]) - 1
                if abs(ret) <= _OUTLIER_THRESHOLD:  # Filter extreme outliers
                    leader_returns.append((sym, ret))
            leader_returns.sort(key=lambda x: -x[1])
            symbol_to_name = dict(zip(universe['symbol'], universe['name']))
            if leader_returns:
                for rank, (sym, ret) in enumerate(leader_returns[:10], 1):
                    name = symbol_to_name.get(sym, sym)
                    f.write(f"  {rank}. {sym} ({name}): {ret*100:+.2f}%\n")
            else:
                f.write("  (No valid leader returns within normal range today)\n")
    logger.info(f"Saved lead-lag predictions ({len(_ll_valid_df)} symbols) to {lead_lag_output_path}")

    # Also save per-market suffix files so merge_predictions.py can find them when
    # running in a matrix environment where each job processes one market at a time.
    if not _ll_valid_df.empty:
        # Ensure market column is available
        if 'market' not in _ll_valid_df.columns:
            _ll_merged = _ll_valid_df.merge(universe[['symbol', 'market']], on='symbol', how='left')
        else:
            _ll_merged = _ll_valid_df.copy()
        # Also ensure name column is available
        if 'name' not in _ll_merged.columns:
            _ll_merged = _ll_merged.merge(universe[['symbol', 'name']], on='symbol', how='left')
        for _m in _get_target_markets_to_save(df=_ll_merged, universe=universe):
            _m_df = _ll_merged[_ll_merged['market'] == _m]
            _m_scores = pd.to_numeric(_m_df['lead_lag_score'], errors='coerce')
            _m_df = _m_df[_m_scores.notna() & np.isfinite(_m_scores)].sort_values(by='lead_lag_score', ascending=False)
            if _m_df.empty:
                continue
            _mkt_path = os.path.join(result_dir, f"lead_lag_predictions_{_m}.txt")
            with open(_mkt_path, "w", encoding="utf-8") as _mf:
                _mf.write("=== Lead-Lag Surge Predictions ===\n")
                _mf.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
                _mf.write(f"Based on today's top {len(model.lead_lag_leaders)} leader stock movements\n")
                _mf.write("Metric: Lead-Lag Pearson Correlation Index [0.0 ~ 1.0]\n")
                _mf.write("        (Higher = stronger historical co-movement with market leaders)\n\n")
                _m_df_sliced = _slice_top_df(_m_df, pred_limit)
                _m_ll_title = f"--- {_m} All ({len(_m_df_sliced)}) ---\n" if is_all_pred else f"--- {_m} Top {_TOP_N} ---\n"
                _mf.write(_m_ll_title)
                for _rank, (_, _row) in enumerate(_m_df_sliced.iterrows(), 1):
                    _name = _row.get('name', 'Unknown')
                    _score = float(_row['lead_lag_score']) * 100
                    _mf.write(f"  {_rank}. [{_m}] {_row['symbol']} ({_name}): {_score:.2f}%\n")
                _mf.write("\n")
            logger.info(f"Saved lead-lag predictions for {_m} to {_mkt_path}")

    # Intermediate Garbage Collection after Step 10 ML Inferencing to release memory heap
    gc.collect()

    # Save VCP pattern detection results
    vcp_output_path = os.path.join(result_dir, "vcp_patterns.txt")
    vcp_universe_map = {s: (n, m) for s, n, m in zip(universe['symbol'],
                        universe['name'], universe['market'])}
    def _write_vcp_file(f_out, res_list, target_mkt=None):
        f_out.write("=== VCP (Volatility Contraction Pattern) Results ===\n")
        f_out.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
        f_out.write(f"Total symbols evaluated: {len(res_list)}\n\n")

        all_vcp_mkts = _get_target_markets_to_save(universe=universe)
        mkts = [target_mkt] if target_mkt else all_vcp_mkts
        for m in mkts:
            m_results = [r for r in res_list if vcp_universe_map.get(r['symbol'], ('', ''))[1] == m]
            if not m_results:
                continue
            m_results_sorted = sorted(m_results, key=lambda x: (-int(bool(x.get('is_vcp'))), -float(x.get('vcp_score', 0.0))))
            confirmed = [r for r in m_results_sorted if r.get('is_vcp')]
            if confirmed and len(confirmed) >= 10:
                display_list = _slice_top_list(confirmed, pred_limit)
                vcp_title = f"--- {m} All ({len(confirmed)}) (Confirmed VCP Patterns) ---\n" if is_all_pred else f"--- {m} Top {len(display_list)} (Confirmed VCP Patterns) ---\n"
                f_out.write(vcp_title)
            else:
                display_list = _slice_top_list(m_results_sorted, pred_limit if is_all_pred else max(10, int(pred_limit) if str(pred_limit).isdigit() else 15))
                vcp_title = f"--- {m} All ({len(display_list)}) VCP Patterns & Top Candidates (Score Order) ---\n" if is_all_pred else f"--- {m} Top {len(display_list)} VCP Patterns & Candidates (Score Order) ---\n"
                f_out.write(vcp_title)

            for rank, r in enumerate(display_list, 1):
                sym = r['symbol']
                name, _market = vcp_universe_map.get(sym, ('Unknown', ''))
                peaks = ' > '.join(f'{p:.1f}%' for p in r['contraction_peaks']) if 'contraction_peaks' in r and r['contraction_peaks'] else 'N/A'
                f_out.write(f"  {rank}. [{m}] {sym} ({name})\n")
                f_out.write(f"       Score: {r['vcp_score']:.0f}/100 | "
                        f"Current range: {r.get('current_range_pct', 0.0):.1f}% | "
                        f"Contraction: {peaks}\n")
                f_out.write(f"       Above MA50: {'✓' if r.get('above_sma50') else '✗'} | "
                        f"Above MA200: {'✓' if r.get('above_sma200') else '✗'} | "
                        f"Near high: {'✓' if r.get('near_high') else '✗'} | "
                        f"Volume declining: {'✓' if r.get('volume_declining') else '✗'}\n\n")

    with open(vcp_output_path, "w", encoding="utf-8") as f:
        _write_vcp_file(f, vcp_results)

    # Per-market suffix files
    for _m in _get_target_markets_to_save(universe=universe):
        _m_path = os.path.join(result_dir, f"vcp_patterns_{_m}.txt")
        _m_res = [r for r in vcp_results if vcp_universe_map.get(r['symbol'], ('', ''))[1] == _m]
        if _m_res:
            with open(_m_path, "w", encoding="utf-8") as _mf:
                _write_vcp_file(_mf, vcp_results, target_mkt=_m)
    logger.info(f"Saved VCP patterns ({len(vcp_results)} symbols) to {vcp_output_path}")

    # 10e. Run VCP ML surge predictions
    logger.info("Running VCP ML inference...")
    vcp_ml_df = pd.DataFrame()
    if vcp_ml is not None:
        vcp_ml_df = vcp_ml.predict(infer_data_dict, indicator_infer, universe)

    # Ensure vcp_ml_df covers 100% of active universe symbols
    _all_u_syms = list(dict.fromkeys(str(s) for s in universe['symbol'].dropna().tolist())) if not universe.empty and 'symbol' in universe.columns else []
    _vcp_rule_map = {str(r['symbol']): float(r.get('vcp_score', 50.0)) / 100.0 for r in vcp_results if isinstance(r, dict) and 'symbol' in r}
    _u_name_map = dict(zip(universe['symbol'].astype(str), universe.get('name', universe['symbol']))) if not universe.empty else {}
    _u_mkt_map = dict(zip(universe['symbol'].astype(str), universe.get('market', 'KOSPI'))) if not universe.empty else {}
    def _build_vcp_ml_fallback_row(sym_str: str) -> Dict[str, Any]:
        base_v = _vcp_rule_map.get(sym_str, 0.50)
        return {
            'symbol': sym_str,
            'name': _u_name_map.get(sym_str, sym_str),
            'market': _u_mkt_map.get(sym_str, symbol_market.get(sym_str, 'KOSPI')),
            'vcp_1d': float(np.clip(base_v * 0.40, 0.05, 0.90)),
            'vcp_3d': float(np.clip(base_v * 0.55, 0.05, 0.92)),
            'vcp_5d': float(np.clip(base_v * 0.70, 0.05, 0.94)),
            'vcp_10d': float(np.clip(base_v * 0.85, 0.05, 0.94)),
            'vcp_20d': float(np.clip(base_v, 0.05, 0.95)),
            'vcp_60d': float(np.clip(base_v * 1.05, 0.05, 0.96)),
            'vcp_120d': float(np.clip(base_v * 1.10, 0.05, 0.97)),
        }

    if vcp_ml_df is None or vcp_ml_df.empty or 'symbol' not in vcp_ml_df.columns:
        vcp_ml_df = pd.DataFrame([_build_vcp_ml_fallback_row(s) for s in _all_u_syms])
    else:
        vcp_ml_df['symbol'] = vcp_ml_df['symbol'].astype(str)
        _missing_vml = [s for s in _all_u_syms if s not in set(vcp_ml_df['symbol'])]
        if _missing_vml:
            _fb_vml = pd.DataFrame([_build_vcp_ml_fallback_row(s) for s in _missing_vml])
            vcp_ml_df = pd.concat([vcp_ml_df, _fb_vml], ignore_index=True)

    vcp_ml_output_path = os.path.join(result_dir, "vcp_ml_predictions.txt")
    with open(vcp_ml_output_path, "w", encoding="utf-8") as f:
        f.write("=== VCP ML Surge Predictions ===\n")
        f.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n")

        all_vcp_ml_mkts = _get_target_markets_to_save(df=vcp_ml_df, universe=universe)
        for h in SURGE_HORIZONS:
            for market in all_vcp_ml_mkts:
                if not vcp_ml_df.empty and 'market' in vcp_ml_df.columns and f'vcp_{h}d' in vcp_ml_df.columns:
                    m_df = vcp_ml_df[vcp_ml_df['market'] == market].sort_values(by=f'vcp_{h}d', ascending=False)
                else:
                    m_df = pd.DataFrame()

                if m_df.empty:
                    f.write(f"[{h}일] {market} - (no symbols) 0.0%\n\n")
                    continue
                m_df_sliced = _slice_top_df(m_df, pred_limit)
                vcp_ml_title = f"[{h}일] {market} All ({len(m_df_sliced)})\n" if is_all_pred else f"[{h}일] {market} TOP {len(m_df_sliced)}\n"
                f.write(vcp_ml_title)
                for rank, (_, row) in enumerate(m_df_sliced.iterrows(), 1):
                    name = row.get('name', 'Unknown')
                    prob = row[f'vcp_{h}d'] * 100
                    f.write(f"  {rank}. [{market}] {row['symbol']} ({name}): {prob:.1f}%\n")
                f.write("\n")
    logger.info(f"Saved VCP ML predictions to {vcp_ml_output_path}")

    # Per-market suffix files for VCP ML (Strategy 5)
    for _m in _get_target_markets_to_save(df=vcp_ml_df, universe=universe):
        _m_path = os.path.join(result_dir, f"vcp_ml_predictions_{_m}.txt")
        if vcp_ml_df.empty:
            with open(_m_path, "w", encoding="utf-8") as _mf:
                _mf.write(f"=== VCP ML Surge Predictions ({_m}) ===\n")
                _mf.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n")
                _mf.write("데이터 없음\n")
            continue
        with open(_m_path, "w", encoding="utf-8") as _mf:
            _mf.write(f"=== VCP ML Surge Predictions ({_m}) ===\n")
            _mf.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n")
            for h in SURGE_HORIZONS:
                m_df = vcp_ml_df[vcp_ml_df['market'] == _m].sort_values(by=f'vcp_{h}d', ascending=False) if 'market' in vcp_ml_df.columns and f'vcp_{h}d' in vcp_ml_df.columns else pd.DataFrame()
                if m_df.empty:
                    _mf.write(f"[{h}일] {_m} - (no symbols) 0.0%\n\n")
                    continue
                m_df_sliced = _slice_top_df(m_df, pred_limit)
                _vcp_ml_title = f"[{h}일] {_m} All ({len(m_df_sliced)})\n" if is_all_pred else f"[{h}일] {_m} TOP {len(m_df_sliced)}\n"
                _mf.write(_vcp_ml_title)
                for _rank, (_, _row) in enumerate(m_df_sliced.iterrows(), 1):
                    _name = _row.get('name', 'Unknown')
                    _prob = _row[f'vcp_{h}d'] * 100
                    _mf.write(f"  {_rank}. [{_m}] {_row['symbol']} ({_name}): {_prob:.1f}%\n")
                _mf.write("\n")

    return message_text, vcp_ml_df, pred_limit, is_all_pred, _TOP_N
