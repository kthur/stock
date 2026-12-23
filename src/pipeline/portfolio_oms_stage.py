"""
src/pipeline/portfolio_oms_stage.py — Unified Allocator, 4Q Overlay & Execution OMS Stage

Extracted from src/run_pipeline.py: computes institutional multi-model target
weights, 4-Quadrant safe-haven allocations, OMS order execution plans, and
trailing-stop / 3-tier take-profit schedules.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.analysis.regime_detector import MarketRegimeDetector
from src.data_layer.global_market import GlobalMarketClient

logger = logging.getLogger(__name__)


def run_portfolio_and_oms_stage(
    *,
    cfg: Any,
    ensemble_df_merged: pd.DataFrame,
    infer_data_dict: Dict[str, Any],
    indicator_infer: Optional[pd.DataFrame],
    current_2d_regime: str,
    current_2d_regime_probs: Optional[Dict[str, float]],
    max_alloc: float,
    crisis_lvl: Any,
    usdkrw_report: float,
    _trade_db_path: Optional[str],
) -> Tuple[pd.DataFrame, pd.DataFrame, Any, float, float, List[Dict[str, Any]]]:
    """Run UnifiedPortfolioAllocator, 4Q defensive overlay, and ExecutionOMSEngine."""
    # ── Institutional Portfolio Optimization (Unified Multi-Model Allocator) ──
    unified_alloc_df = pd.DataFrame()
    allocator_failed = False
    holdings_snapshot: Optional[Dict[str, Any]] = None
    _ext_max_alloc = float(max_alloc) if (max_alloc is not None and np.isfinite(float(max_alloc))) else 1.0
    try:
        from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator
        _curr_regime_str = str(current_2d_regime if 'current_2d_regime' in locals() else "BULL_LOW_VOL").upper()
        _probs_2d = current_2d_regime_probs if 'current_2d_regime_probs' in locals() and isinstance(current_2d_regime_probs, dict) else None
        if _probs_2d and sum(max(0.0, float(v)) for v in _probs_2d.values()) > 0:
            _tot_2d = sum(max(0.0, float(v)) for v in _probs_2d.values())
            _target_vol = 0.0
            _regime_max_alloc = 0.0
            for _rk, _rp in _probs_2d.items():
                _b_sub = UnifiedPortfolioAllocator.REGIME_ADAPTIVE_RISK_BUDGET.get(
                    str(_rk).upper(),
                    UnifiedPortfolioAllocator.REGIME_ADAPTIVE_RISK_BUDGET.get("SIDEWAYS_LOW_VOL", {})
                )
                _w_p = max(0.0, float(_rp)) / _tot_2d
                _target_vol += _w_p * float(_b_sub.get("target_vol", 0.12))
                _regime_max_alloc += _w_p * float(_b_sub.get("max_exposure", 0.90))
            _max_alloc = min(_ext_max_alloc, _regime_max_alloc)
        else:
            _budget_cfg = UnifiedPortfolioAllocator.REGIME_ADAPTIVE_RISK_BUDGET.get(
                _curr_regime_str,
                UnifiedPortfolioAllocator.REGIME_ADAPTIVE_RISK_BUDGET.get("SIDEWAYS_LOW_VOL", {})
            )
            _target_vol = float(_budget_cfg.get("target_vol", 0.12))
            _max_alloc = min(_ext_max_alloc, float(_budget_cfg.get("max_exposure", _ext_max_alloc)))
        logger.info(f"[PORTFOLIO OPTIMIZATION] Initializing UnifiedPortfolioAllocator with 30-year optimized budget for {_curr_regime_str}: target_vol={_target_vol:.1%}, max_exposure={_max_alloc:.1%}")

        _has_probs_2d = bool(_probs_2d and sum(max(0.0, float(v)) for v in _probs_2d.values()) > 0)
        unified_allocator = UnifiedPortfolioAllocator(
            target_volatility=_target_vol,
            default_max_total_allocation=_max_alloc,
            target_horizon=None,
            enable_dynamic_regime_leverage=False,
            regime_budget_already_applied=_has_probs_2d,
            config=cfg,
        )
        curr_holdings_dict: Dict[str, Any] = {}
        if _trade_db_path and os.path.exists(_trade_db_path):
            try:
                from src.execution.oms_engine import ExecutionOMSEngine
                _temp_oms = ExecutionOMSEngine(db_path=_trade_db_path)
                if hasattr(_temp_oms, "get_account_holdings_snapshot"):
                    holdings_snapshot = _temp_oms.get_account_holdings_snapshot(usdkrw_rate=float(usdkrw_report or 1350.0))
                    if holdings_snapshot.get("ok", False):
                        curr_holdings_dict = dict(holdings_snapshot["holdings"])
                    else:
                        logger.error(f"[Pipeline] Holdings snapshot failed (fail-closed): {holdings_snapshot.get('error')}")
                elif hasattr(_temp_oms, "get_current_holdings_details_from_db"):
                    curr_holdings_dict = _temp_oms.get_current_holdings_details_from_db()
                else:
                    curr_holdings_dict = _temp_oms.get_current_holdings_from_db()
            except Exception as _oms_e:
                logger.warning(f"[Pipeline] Failed to load current holdings from ExecutionOMSEngine: {_oms_e}")
                holdings_snapshot = {"ok": False, "error": str(_oms_e), "holdings": {}}

        _alloc_cap = (
            float(holdings_snapshot["nav"])
            if (holdings_snapshot is not None and holdings_snapshot.get("ok", False) and holdings_snapshot.get("nav") is not None and float(holdings_snapshot["nav"]) > 0)
            else float(getattr(cfg, 'portfolio_capital_krw', 100_000_000.0))
        )
        unified_alloc_df = unified_allocator.allocate(
            predictions_df=ensemble_df_merged,
            prices_dict=infer_data_dict,
            total_portfolio_value=_alloc_cap,
            regime=(_probs_2d if _probs_2d else (current_2d_regime if 'current_2d_regime' in locals() else "BULL_LOW_VOL")),
            regime_probs=_probs_2d,
            current_holdings=curr_holdings_dict,
            top_n=30,
            base_currency="KRW",
            usd_krw=float(usdkrw_report if 'usdkrw_report' in locals() and usdkrw_report else 1350.0),
        )
        if not unified_alloc_df.empty:
            weight_map = dict(zip(unified_alloc_df['symbol'].astype(str), unified_alloc_df['weight'].astype(float)))
            ensemble_df_merged['portfolio_weight'] = ensemble_df_merged['symbol'].astype(str).map(weight_map).fillna(0.0)
            # Re-sort by portfolio_weight so top picks correspond to actual optimized allocations!
            sort_cols = ['portfolio_weight']
            for extra_col in ['ensemble_expected_return', 'ensemble_score']:
                if extra_col in ensemble_df_merged.columns:
                    sort_cols.append(extra_col)
            ensemble_df_merged = ensemble_df_merged.sort_values(by=sort_cols, ascending=[False] * len(sort_cols)).reset_index(drop=True)
            logger.info(f"[PORTFOLIO OPTIMIZATION] Injected {len(weight_map)} institutional multi-model weights and re-sorted ensemble_df_merged")
    except Exception as _p_opt_e:
        allocator_failed = True
        logger.error(f"[PORTFOLIO OPTIMIZATION] UnifiedPortfolioAllocator failed — blocking default 5% fallback buys: {_p_opt_e}")

    # ── Phase 5: 4-Quadrant Macro & Multi-Asset Safe-Haven Overlay (Stocks + Bonds + Gold + Commodities + FX) ──
    live_4q_state = None
    live_fx_hedge_ratio = 0.0
    live_safe_haven_weight = 0.0
    live_defensive_allocs: List[Dict[str, Any]] = []
    try:
        from src.backtest.multi_asset_engine import MultiAssetPortfolioEngine

        _macro_det = MarketRegimeDetector()
        _ind_src = indicator_infer if 'indicator_infer' in locals() and indicator_infer is not None else locals().get("macro_df", pd.DataFrame())
        live_4q_state = _macro_det.classify_4q_macro_regime(_ind_src)
        _eq_weight_sum = float(ensemble_df_merged['portfolio_weight'].sum()) if 'portfolio_weight' in ensemble_df_merged.columns else 0.0
        _etf_prices: Dict[str, Any] = {}
        _def_syms = (
            "GLD", "IEF", "TLT", "SHY", "TIP", "DBC", "UUP", "273130.KS", "305720.KS",
            "TBF", "XLK", "SMH", "XLE", "XLV", "HYG", "EMB", "XLP", "XLU", "XLF", "ITA",
        )
        for _ds in _def_syms:
            if 'infer_data_dict' in locals() and isinstance(infer_data_dict, dict) and _ds in infer_data_dict:
                _etf_prices[_ds] = infer_data_dict[_ds]

        # Fetch missing multi-asset ETF histories cleanly via GlobalMarketClient if online/available
        if len(_etf_prices) < len(_def_syms) and os.environ.get("HISTORICAL_OFFLINE", "").strip() != "1":
            try:
                _gmc = GlobalMarketClient()
                for _ds in _def_syms:
                    if _ds not in _etf_prices:
                        _hdf = _gmc.fetch_history(_ds, days=320)
                        if _hdf is not None and not getattr(_hdf, "empty", True):
                            _etf_prices[_ds] = _hdf
            except Exception as _etf_e:
                logger.warning(f"[PortfolioOMSStage] Multi-asset defensive ETF history fetch skipped: {_etf_e}")

        _usdkrw_arr = None
        if isinstance(_ind_src, pd.DataFrame) and not _ind_src.empty:
            for _fx_col in ("usdkrw", "usdkrw_raw"):
                if _fx_col in _ind_src.columns and not _ind_src[_fx_col].dropna().empty:
                    _usdkrw_arr = pd.to_numeric(_ind_src[_fx_col], errors="coerce").dropna().to_numpy(dtype=np.float64)
                    break

        _live_lev = float(getattr(cfg, "max_gross_leverage", 1.45) if "cfg" in locals() and cfg is not None else 1.45)
        _ma_live = MultiAssetPortfolioEngine(max_gross_leverage=_live_lev)
        live_defensive_allocs, live_fx_hedge_ratio, live_safe_haven_weight = _ma_live.build_live_defensive_allocations(
            quadrant_state=live_4q_state,
            current_equity_weight_sum=_eq_weight_sum,
            regime_2d=str(current_2d_regime if 'current_2d_regime' in locals() else "BULL_LOW_VOL"),
            etf_prices=_etf_prices,
            usdkrw_series=_usdkrw_arr,
            allow_bull_overlay=True,
            max_gross_leverage=_live_lev,
            enable_cta_inverse_hedge=True,
        )
        if live_defensive_allocs:
            for _d_rec in live_defensive_allocs:
                if 'infer_data_dict' in locals() and isinstance(infer_data_dict, dict) and _d_rec["symbol"] in _etf_prices:
                    infer_data_dict[_d_rec["symbol"]] = _etf_prices[_d_rec["symbol"]]
            logger.info(
                f"[MULTI-ASSET OVERLAY] Prepared {len(live_defensive_allocs)} defensive safe-haven allocations "
                f"(quadrant={live_4q_state.get('dominant_quadrant')}, safe_weight={live_safe_haven_weight:.1%}, "
                f"fx_hedge={live_fx_hedge_ratio:.0%})"
            )
    except Exception as _ma_live_e:
        logger.warning(f"[MULTI-ASSET OVERLAY] Live defensive multi-asset integration skipped cleanly: {_ma_live_e}")

    # ── Execution OMS Order Plan Generation & DB Logging ──
    try:
        from src.execution.oms_engine import ExecutionOMSEngine
        _oms_db_path = (
            _trade_db_path
            if '_trade_db_path' in locals() and _trade_db_path
            else os.environ.get(
                "TRADE_LOGS_DB_PATH",
                os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "trade_logs.db")),
            )
        )
        oms_engine = ExecutionOMSEngine(
            db_path=_oms_db_path,
            lot_size_krx=1,
            config=cfg,
        )
        # Select all positive weight allocations first (up to top 30), or fallback to top 20
        if 'portfolio_weight' in ensemble_df_merged.columns:
            pos_weight_df = ensemble_df_merged[ensemble_df_merged['portfolio_weight'] > 0.0]
            if len(pos_weight_df) >= 3:
                top_picks_dicts = pos_weight_df.head(30).to_dict(orient="records")
            else:
                top_picks_dicts = ensemble_df_merged.head(20).to_dict(orient="records")
        else:
            top_picks_dicts = ensemble_df_merged.head(20).to_dict(orient="records")

        # Enrich top picks with the latest observed close price so order plans
        # carry a real reference price (never the 1.0 fallback).
        _last_close_map = {}
        if 'infer_data_dict' in locals() and infer_data_dict:
            for _sym, _sdf in infer_data_dict.items():
                try:
                    _cl = _sdf['Close']
                    if isinstance(_cl, pd.DataFrame):
                        _cl = _cl.iloc[:, 0]
                    _last_close_map[str(_sym)] = float(_cl.iloc[-1])
                except Exception:
                    continue
        _ens_ret_unit = getattr(ensemble_df_merged, 'attrs', {}).get('expected_return_unit')
        for _pick in top_picks_dicts:
            _p_sym = _pick.get('symbol')
            if _pick.get('close_price') is None and _p_sym is not None:
                _pick['close_price'] = _last_close_map.get(str(_p_sym), _pick.get('close'))
            if _ens_ret_unit and 'expected_return_unit' not in _pick:
                _pick['expected_return_unit'] = _ens_ret_unit
        _crisis_lvl_str = "NORMAL"
        if 'crisis_lvl' in locals() and crisis_lvl is not None:
            _crisis_lvl_str = getattr(crisis_lvl, 'value', str(crisis_lvl))
        # P0-2: Never fabricate uniform 5% weights when allocator failed or returned empty target!
        if allocator_failed or (holdings_snapshot is not None and not holdings_snapshot.get("ok", True)):
            logger.error("[OMS ENGINE] Aborting new risk-increasing order plans due to allocator or holdings snapshot failure.")
            return (
                ensemble_df_merged,
                unified_alloc_df,
                live_4q_state,
                live_fx_hedge_ratio,
                live_safe_haven_weight,
                live_defensive_allocs,
            )
        p_weights = ensemble_df_merged['portfolio_weight'] if 'portfolio_weight' in ensemble_df_merged.columns else pd.Series(0.0, index=ensemble_df_merged.index)
        weight_dict = dict(zip(ensemble_df_merged['symbol'], p_weights))
        if 'live_defensive_allocs' in locals() and live_defensive_allocs:
            _top_syms_existing = {p.get('symbol') for p in top_picks_dicts if isinstance(p, dict)}
            _eq_sum_check = sum(float(v or 0.0) for v in weight_dict.values())
            _gross_cap = float(getattr(cfg, "max_gross_leverage", 1.45) if cfg is not None else 1.45)
            for _d_rec in live_defensive_allocs:
                _dsym = str(_d_rec.get("symbol", ""))
                _dw = float(_d_rec.get("portfolio_weight", 0.0))
                if _dsym and _dsym not in _top_syms_existing and _dw > 0:
                    _cur_gross = sum(float(v or 0.0) for v in weight_dict.values())
                    if _cur_gross + _dw > _gross_cap:
                        _dw = max(0.0, _gross_cap - _cur_gross)
                    if _dw > 0:
                        _d_copy = dict(_d_rec)
                        _d_copy["portfolio_weight"] = round(_dw, 4)
                        top_picks_dicts.append(_d_copy)
                        weight_dict[_dsym] = round(_dw, 4)
                        _top_syms_existing.add(_dsym)
            _ = _eq_sum_check
        curr_holdings = (
            {s: float(info["weight"]) for s, info in holdings_snapshot["holdings"].items()}
            if (holdings_snapshot is not None and holdings_snapshot.get("ok", False))
            else oms_engine.get_current_holdings_from_db()
        )

        def _is_valid_pos_num(_val: Any) -> bool:
            try:
                _fv = float(_val)
                return np.isfinite(_fv) and _fv > 0.0
            except (TypeError, ValueError):
                return False

        _eff_usdkrw = float(usdkrw_report if 'usdkrw_report' in locals() and usdkrw_report else 1350.0)
        _non_tradable_syms: set[str] = set()
        _infer_dict = infer_data_dict if ('infer_data_dict' in locals() and isinstance(infer_data_dict, dict)) else {}

        def _is_halted_or_missing_fx(_sym_str: str, _meta: Optional[Dict[str, Any]]) -> Optional[str]:
            if _meta:
                if _meta.get("tradable") is False or _meta.get("is_halted") is True or _meta.get("halted") is True:
                    return "EXPLICIT_HALT_FLAG"
                _m_ccy = str(_meta.get("currency") or "").upper()
                if _m_ccy and _m_ccy not in ("KRW", "USD") and not _is_valid_pos_num(_meta.get("fx_rate")):
                    return f"MISSING_FX({_m_ccy})"
                if _m_ccy == "USD" and not _is_valid_pos_num(_meta.get("fx_rate")) and not _is_valid_pos_num(_eff_usdkrw):
                    return "MISSING_USDKRW"
            _sdf = _infer_dict.get(_sym_str)
            if isinstance(_sdf, pd.DataFrame) and not _sdf.empty:
                for _flag_col in ("tradable", "is_tradable"):
                    if _flag_col in _sdf.columns:
                        try:
                            if _sdf[_flag_col].iloc[-1] is False or str(_sdf[_flag_col].iloc[-1]).lower() == "false":
                                return "INFER_BAR_NOT_TRADABLE"
                        except Exception:
                            pass
                for _h_col in ("halted", "is_halted"):
                    if _h_col in _sdf.columns:
                        try:
                            if bool(_sdf[_h_col].iloc[-1]):
                                return "INFER_BAR_HALTED"
                        except Exception:
                            pass
            return None

        # Pre-check top_picks_dicts for unpriced / halted / missing-FX entries
        for _pick in top_picks_dicts:
            if not isinstance(_pick, dict):
                continue
            _psym = str(_pick.get("symbol") or "").strip()
            if not _psym:
                continue
            if _pick.get("fx_rate") is None:
                _pccy = str(_pick.get("currency") or "").upper()
                if _pccy == "KRW":
                    _pick["fx_rate"] = 1.0
                elif _pccy == "USD" and _is_valid_pos_num(_eff_usdkrw):
                    _pick["fx_rate"] = _eff_usdkrw
            _block_r = _is_halted_or_missing_fx(_psym, _pick)
            if _block_r is not None:
                _non_tradable_syms.add(_psym)
                logger.warning(f"[OMS ENGINE] Marking {_psym} non-tradable ({_block_r}); keeping any existing holding in risk accounting.")
            elif not _is_valid_pos_num(_pick.get("close_price")):
                _non_tradable_syms.add(_psym)
                logger.warning(f"[OMS ENGINE] Marking {_psym} non-tradable (MISSING_OR_INVALID_PRICE).")

        # Phase 101 (F478): Rebalance Liquidation Guarantee (skipping non-tradable holdings!)
        # Explicitly merge existing tradable holdings dropped below top 30 (rank > 30) into top_picks_dicts
        # with target weight 0.0 and action 'SELL'. Non-tradable holdings stay in risk accounting without forced sale.
        top_symbols = {p.get('symbol') for p in top_picks_dicts if isinstance(p, dict)}
        if curr_holdings:
            for h_sym in curr_holdings.keys():
                _h_str = str(h_sym)
                if h_sym not in top_symbols:
                    h_row = ensemble_df_merged[ensemble_df_merged['symbol'] == h_sym] if ('ensemble_df_merged' in locals() and not ensemble_df_merged.empty) else pd.DataFrame()
                    h_dict = h_row.iloc[0].to_dict() if not h_row.empty else {}
                    _h_px = h_dict.get("close_price") if h_dict else None
                    if not _is_valid_pos_num(_h_px):
                        _h_px = _last_close_map.get(_h_str, h_dict.get("close") if h_dict else None)
                    _h_block = _is_halted_or_missing_fx(_h_str, h_dict)
                    if _h_str in _non_tradable_syms or _h_block is not None or not _is_valid_pos_num(_h_px):
                        _non_tradable_syms.add(_h_str)
                        logger.warning(
                            f"[OMS ENGINE] Holding {_h_str} kept in risk accounting without forced liquidation "
                            f"(reason={_h_block or 'MISSING_OR_INVALID_PRICE'})."
                        )
                        continue
                    weight_dict[h_sym] = 0.0
                    if h_dict:
                        h_dict['portfolio_weight'] = 0.0
                        h_dict['action'] = "SELL"
                        h_dict['close_price'] = float(_h_px)
                        if _ens_ret_unit and 'expected_return_unit' not in h_dict:
                            h_dict['expected_return_unit'] = _ens_ret_unit
                        top_picks_dicts.append(h_dict)
                    else:
                        top_picks_dicts.append({
                            "symbol": h_sym,
                            "portfolio_weight": 0.0,
                            "action": "SELL",
                            "close_price": float(_h_px),
                            "reason": "REBALANCE_LIQUIDATION_DROPPED_TOP30"
                        })
                    top_symbols.add(h_sym)

        # UnifiedPortfolioAllocator already performed Leland dynamic buffer bands and regime/crisis scaling.
        # If unified allocator succeeded, disable redundant double-buffering and redundant OMS crisis multiplication.
        _applied_leland_in_alloc = ('unified_alloc_df' in locals() and not unified_alloc_df.empty)
        _eff_account_id = getattr(cfg, "account_id", None) or getattr(oms_engine, "account_id", "DEFAULT_ACCOUNT")
        _eff_avail_cash = None
        if holdings_snapshot is not None and holdings_snapshot.get("ok", False) and holdings_snapshot.get("available_cash") is not None:
            _eff_avail_cash = float(holdings_snapshot["available_cash"])
        _eff_nav = (
            float(holdings_snapshot["nav"])
            if (holdings_snapshot is not None and holdings_snapshot.get("ok", False) and holdings_snapshot.get("nav") is not None and float(holdings_snapshot["nav"]) > 0)
            else float(cfg.portfolio_capital_krw)
        )
        for _pick in top_picks_dicts:
            if isinstance(_pick, dict) and _pick.get("fx_rate") is None:
                _pccy = str(_pick.get("currency") or "").upper()
                if _pccy == "KRW":
                    _pick["fx_rate"] = 1.0
                elif _pccy == "USD" and _is_valid_pos_num(_eff_usdkrw):
                    _pick["fx_rate"] = _eff_usdkrw
        order_plans = oms_engine.generate_order_plan(
            top_picks_dicts, weight_dict,
            total_capital=_eff_nav,
            available_cash=_eff_avail_cash,
            account_id=_eff_account_id,
            as_of=(holdings_snapshot.get("as_of") if (holdings_snapshot is not None and holdings_snapshot.get("ok", False)) else None),
            crisis_level=_crisis_lvl_str,
            regime_label=(current_2d_regime if 'current_2d_regime' in locals() else "BULL"),
            current_holdings=curr_holdings,
            usdkrw_rate=_eff_usdkrw,
            use_leland_buffer=(not _applied_leland_in_alloc),
            prices_dict=(infer_data_dict if 'infer_data_dict' in locals() else None),
            crisis_already_applied=_applied_leland_in_alloc,
            exposure_scaled=_applied_leland_in_alloc,
            buffer_applied=_applied_leland_in_alloc,
            non_tradable_symbols=_non_tradable_syms or None,
        )
        logger.info(f"[OMS ENGINE] Generated & saved {len(order_plans)} order execution plans to trade_logs.db (crisis_level={_crisis_lvl_str}, current_holdings={len(curr_holdings)}, non_tradable={len(_non_tradable_syms)})")

        # ── Trailing Stop & 3-Tier Profit Taking Plans ──
        try:
            detailed_holdings = oms_engine.get_current_holdings_details_from_db() if hasattr(oms_engine, "get_current_holdings_details_from_db") else {}
            if detailed_holdings:
                tradable_detailed = {}
                for _h_sym, _h_info in detailed_holdings.items():
                    if str(_h_sym) in _non_tradable_syms:
                        continue
                    _h_px = _last_close_map.get(str(_h_sym))
                    if _h_px and _h_px > 0:
                        _h_info['current_price'] = _h_px
                    tradable_detailed[_h_sym] = _h_info
                trailing_stop_plans = oms_engine.calculate_trailing_stop_plan(
                    current_holdings=tradable_detailed,
                    prices_dict=infer_data_dict if 'infer_data_dict' in locals() else None,
                    regime=current_2d_regime if 'current_2d_regime' in locals() else "BULL_LOW_VOL",
                    enable_3tier_tp=True
                ) if tradable_detailed else []
                if trailing_stop_plans:
                    logger.info(f"[OMS ENGINE] Evaluated {len(tradable_detailed)} tradable holdings: Generated {len(trailing_stop_plans)} trailing stop / 3-Tier profit taking plans")
        except Exception as _ts_e:
            logger.debug(f"[OMS ENGINE] Trailing stop calculation skipped: {_ts_e}")
    except Exception as _oms_e:
        logger.warning(f"[OMS ENGINE] Order plan generation skipped: {_oms_e}")
    return (
        ensemble_df_merged,
        unified_alloc_df,
        live_4q_state,
        live_fx_hedge_ratio,
        live_safe_haven_weight,
        live_defensive_allocs,
    )
