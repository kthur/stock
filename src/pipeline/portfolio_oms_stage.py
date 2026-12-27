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
from src.execution.fx_validation import (
    ALLOWED_ISO_CURRENCIES,
    parse_strict_bool_flag,
    parse_utc_datetime,
    validate_order_fx_record,
)

logger = logging.getLogger(__name__)

_VALUATION_ONLY_KEYS = frozenset({
    "fx_rate", "valuation_fx_rate", "valuation_fx_source",
    "valuation_fx_missing", "valuation_fx_is_provisional",
})


def _parse_bool_flag(val: Any) -> Optional[bool]:
    return parse_strict_bool_flag(val)


def _is_valid_pos_num(val: Any) -> bool:
    try:
        fv = float(val)
        return bool(np.isfinite(fv) and fv > 0.0)
    except (TypeError, ValueError):
        return False


def _resolve_order_fx_meta(
    usdkrw_report: Any,
    usdkrw_report_meta: Optional[Dict[str, Any]],
    decision_at: Any = None,
    max_fx_age_days: float = 7.0,
    strict_order_fx: bool = False,
) -> Tuple[Optional[float], Dict[str, Any], Optional[str]]:
    """Separate display fallback FX from order-eligible FX metadata via shared validator."""
    if isinstance(usdkrw_report_meta, dict):
        meta = dict(usdkrw_report_meta)
        res = validate_order_fx_record(
            currency="USD",
            base_currency="KRW",
            meta=meta,
            decision_at=decision_at,
            max_age_days=max_fx_age_days,
            require_timestamps=(strict_order_fx or str(meta.get("source") or "") != "CALLER_DIRECT"),
            reject_caller_direct=strict_order_fx,
            strict_decision_tz=strict_order_fx,
            enforce_source_allowlist=strict_order_fx,
        )
        if not res["ok"]:
            meta["is_fallback"] = bool(res["is_fallback"] or meta.get("is_fallback", False))
            return None, meta, str(res["reason"])
        meta["rate"] = float(res["rate"])
        meta["observed_at"] = res["observed_at"] or meta.get("observed_at")
        meta["received_at"] = res["received_at"] or meta.get("received_at")
        return float(res["rate"]), meta, None
    if strict_order_fx:
        return (
            None,
            {
                "currency_pair": "USDKRW",
                "rate": None,
                "quote_unit": 1.0,
                "observed_at": None,
                "received_at": None,
                "source": "MISSING",
                "is_fallback": True,
            },
            "MISSING_FX_META(USD->KRW)",
        )
    if _is_valid_pos_num(usdkrw_report):
        rate_f = float(usdkrw_report)
        return (
            rate_f,
            {
                "currency_pair": "USDKRW",
                "rate": rate_f,
                "quote_unit": 1.0,
                "observed_at": None,
                "received_at": None,
                "source": "CALLER_DIRECT",
                "is_fallback": False,
            },
            None,
        )
    return (
        None,
        {
            "currency_pair": "USDKRW",
            "rate": None,
            "quote_unit": 1.0,
            "observed_at": None,
            "received_at": None,
            "source": "MISSING",
            "is_fallback": True,
        },
        "MISSING_USDKRW",
    )


def _merge_symbol_meta(
    primary: Optional[Dict[str, Any]],
    secondary: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Merge authoritative fields across recommendation row (primary) and holdings snapshot (secondary).

    Valuation-only FX fields from holdings snapshots are NEVER copied into order metadata.
    """
    merged: Dict[str, Any] = {}
    for is_snap, src in ((True, secondary), (False, primary)):
        if not isinstance(src, dict):
            continue
        for k, v in src.items():
            if k in ("tradable", "is_tradable", "halted", "is_halted"):
                continue
            if is_snap and k in _VALUATION_ONLY_KEYS:
                continue
            if v is not None and not (isinstance(v, float) and not np.isfinite(v)):
                if k not in merged or merged[k] in (None, ""):
                    merged[k] = v
            elif k not in merged:
                merged[k] = v
    for key in ("tradable", "is_tradable", "halted", "is_halted"):
        vals = []
        for src in (primary, secondary):
            if isinstance(src, dict) and key in src and src[key] is not None:
                vals.append(src[key])
        if vals:
            merged[f"__all_{key}__"] = vals
    return merged


def _latest_infer_close(infer_df: Any) -> Tuple[bool, Optional[float]]:
    """Return (has_close_column_with_row, raw_latest_close_float_or_none)."""
    if not isinstance(infer_df, pd.DataFrame) or infer_df.empty:
        return False, None
    col = "Close" if "Close" in infer_df.columns else ("close" if "close" in infer_df.columns else None)
    if col is None:
        return False, None
    cl = infer_df[col]
    if isinstance(cl, pd.DataFrame):
        cl = cl.iloc[:, 0]
    try:
        raw_v = float(cl.iloc[-1])
        return True, raw_v if np.isfinite(raw_v) else None
    except (TypeError, ValueError):
        return True, None


def _evaluate_order_eligibility(
    *,
    symbol: str,
    source_role: str,
    meta: Dict[str, Any],
    infer_df: Any,
    eff_usdkrw: Optional[float],
    usdkrw_block_reason: Optional[str],
    decision_at: Any = None,
    max_fx_age_days: float = 7.0,
    max_price_age_days: float = 14.0,
    require_price_check: bool = True,
    strict_order_fx: bool = False,
) -> Dict[str, Any]:
    """Single ordered eligibility check: exchange_status -> session -> price -> fx -> lot_limits."""
    ccy = str(meta.get("currency") or "").upper().strip()
    mkt = str(meta.get("market") or "").upper().strip()
    if not ccy:
        if mkt in ("KOSPI", "KOSDAQ", "KONEX", "KRX") or symbol.isdigit() or symbol.endswith((".KS", ".KQ")):
            ccy = "KRW"
        elif mkt in ("SP500", "NASDAQ", "RUSSELL2000", "NYSE", "US"):
            ccy = "USD"
    has_infer_close, infer_last_close = _latest_infer_close(infer_df)
    pick_px = meta.get("close_price", meta.get("close"))

    def _res(ok: bool, stage: str, reason: str, fx_out: Optional[float] = None) -> Dict[str, Any]:
        return {
            "symbol": symbol,
            "source_role": source_role,
            "eligible": bool(ok),
            "stage": stage,
            "reason": reason,
            "currency": ccy,
            "market": mkt,
            "close_price": float(pick_px) if _is_valid_pos_num(pick_px) else None,
            "infer_last_close": float(infer_last_close) if _is_valid_pos_num(infer_last_close) else None,
            "fx_rate": fx_out,
            "fx_is_fallback": bool(meta.get("fx_is_fallback", False)),
        }

    # 1) Exchange status (metadata + infer bar flags; ANY authoritative source halting blocks)
    for t_key in ("tradable", "is_tradable"):
        for v in meta.get(f"__all_{t_key}__", []):
            parsed = _parse_bool_flag(v)
            if parsed is False:
                return _res(False, "EXCHANGE_STATUS", "EXPLICIT_HALT_FLAG")
            if parsed is None:
                return _res(False, "EXCHANGE_STATUS", "AMBIGUOUS_HALT_FLAG")
    for h_key in ("halted", "is_halted"):
        for v in meta.get(f"__all_{h_key}__", []):
            parsed = _parse_bool_flag(v)
            if parsed is True:
                return _res(False, "EXCHANGE_STATUS", "EXPLICIT_HALT_FLAG")
            if parsed is None:
                return _res(False, "EXCHANGE_STATUS", "AMBIGUOUS_HALT_FLAG")
    if isinstance(infer_df, pd.DataFrame) and not infer_df.empty:
        for t_col in ("tradable", "is_tradable"):
            if t_col in infer_df.columns:
                parsed = _parse_bool_flag(infer_df[t_col].iloc[-1])
                if parsed is False:
                    return _res(False, "EXCHANGE_STATUS", "INFER_BAR_NOT_TRADABLE")
                if parsed is None:
                    return _res(False, "EXCHANGE_STATUS", "AMBIGUOUS_HALT_FLAG")
        for h_col in ("halted", "is_halted"):
            if h_col in infer_df.columns:
                parsed = _parse_bool_flag(infer_df[h_col].iloc[-1])
                if parsed is True:
                    return _res(False, "EXCHANGE_STATUS", "INFER_BAR_HALTED")
                if parsed is None:
                    return _res(False, "EXCHANGE_STATUS", "AMBIGUOUS_HALT_FLAG")

    # 2) Session status (explicit session_open flag when present)
    if "session_open" in meta and meta["session_open"] is not None:
        s_open = _parse_bool_flag(meta["session_open"])
        if s_open is False:
            return _res(False, "SESSION", "SESSION_CLOSED")
        if s_open is None:
            return _res(False, "SESSION", "AMBIGUOUS_SESSION_FLAG")

    # 3) Independent price check (latest infer bar cannot be overridden by stale positive pick close_price)
    if require_price_check:
        if has_infer_close and not _is_valid_pos_num(infer_last_close):
            return _res(False, "PRICE", "INFER_BAR_INVALID_CLOSE")
        if not has_infer_close and not _is_valid_pos_num(pick_px):
            return _res(False, "PRICE", "MISSING_OR_INVALID_PRICE")
        if has_infer_close and isinstance(infer_df, pd.DataFrame) and isinstance(infer_df.index, pd.DatetimeIndex) and decision_at is not None:
            dec_dt_p = parse_utc_datetime(decision_at, allow_naive_utc=True)
            last_idx = infer_df.index[-1]
            if dec_dt_p is not None:
                last_ts = last_idx.tz_convert("UTC").to_pydatetime() if last_idx.tzinfo is not None else last_idx.to_pydatetime().replace(tzinfo=dec_dt_p.tzinfo)
                if (dec_dt_p - last_ts).total_seconds() > float(max_price_age_days) * 86400.0:
                    return _res(False, "PRICE", "STALE_INFER_CLOSE")
        if has_infer_close and _is_valid_pos_num(infer_last_close) and not _is_valid_pos_num(pick_px):
            pick_px = infer_last_close

    # 4) FX check (shared validator; strictly separate valuation fallback FX from order FX; ISO allowlist & sanity check)
    if ccy and ccy not in ALLOWED_ISO_CURRENCIES:
        return _res(False, "FX", f"UNSUPPORTED_CURRENCY({ccy})")
    fx_out: Optional[float] = 1.0 if ccy == "KRW" else None
    if ccy and ccy != "KRW":
        m_fx_meta = meta.get("fx_meta") if isinstance(meta.get("fx_meta"), dict) else None
        m_fx = meta.get("fx_rate")
        _ref_fx = float(eff_usdkrw) if (ccy == "USD" and _is_valid_pos_num(eff_usdkrw)) else None
        if m_fx_meta is not None:
            _fx_r = validate_order_fx_record(
                currency=ccy,
                base_currency="KRW",
                meta=m_fx_meta,
                decision_at=decision_at,
                max_age_days=max_fx_age_days,
                require_timestamps=(strict_order_fx or str(m_fx_meta.get("source") or "") != "CALLER_DIRECT"),
                reject_caller_direct=strict_order_fx,
                strict_decision_tz=strict_order_fx,
                enforce_source_allowlist=strict_order_fx,
                reference_rate=_ref_fx,
            )
            if not _fx_r["ok"]:
                return _res(False, "FX", str(_fx_r["reason"]))
            fx_out = float(_fx_r["rate"])
        elif m_fx is not None:
            _has_ts_meta = strict_order_fx or any(
                meta.get(k) not in (None, "")
                for k in ("fx_observed_at", "fx_received_at", "fx_currency_pair", "fx_source")
            )
            _syn_meta = {
                "rate": m_fx,
                "currency_pair": meta.get("fx_currency_pair") or f"{ccy}KRW",
                "quote_unit": meta.get("fx_quote_unit", 1.0),
                "observed_at": meta.get("fx_observed_at"),
                "received_at": meta.get("fx_received_at"),
                "source": meta.get("fx_source") or ("" if strict_order_fx else "CALLER_DIRECT"),
                "is_fallback": meta.get("fx_is_fallback", False),
            }
            _fx_r = validate_order_fx_record(
                currency=ccy,
                base_currency="KRW",
                meta=_syn_meta,
                decision_at=decision_at,
                max_age_days=max_fx_age_days,
                require_timestamps=bool(_has_ts_meta),
                reject_caller_direct=strict_order_fx,
                strict_decision_tz=strict_order_fx,
                enforce_source_allowlist=strict_order_fx,
                reference_rate=_ref_fx,
            )
            if not _fx_r["ok"]:
                return _res(False, "FX", str(_fx_r["reason"]))
            fx_out = float(_fx_r["rate"])
        elif ccy == "USD":
            if not _is_valid_pos_num(eff_usdkrw):
                return _res(False, "FX", usdkrw_block_reason or "MISSING_USDKRW")
            fx_out = float(eff_usdkrw)  # type: ignore[arg-type]
        else:
            return _res(False, "FX", f"MISSING_FX({ccy})")

    # 5) Lot/limits pre-screen passed (downstream OMS performs exact share floor / ADV / cash checks)
    return _res(True, "ELIGIBLE", "OK", fx_out=fx_out)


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
    usdkrw_report: Any,
    _trade_db_path: Optional[str],
    usdkrw_report_meta: Optional[Dict[str, Any]] = None,
    order_eligibility_out: Optional[List[Dict[str, Any]]] = None,
    as_of: Optional[Any] = None,
    strict_order_fx: bool = True,
    idempotency_key: Optional[str] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame, Any, float, float, List[Dict[str, Any]]]:
    """Run UnifiedPortfolioAllocator, 4Q defensive overlay, and ExecutionOMSEngine."""
    # V8 §3.2 #5 / V9 §2.1: lock account_id and configured initial_capital ONCE at stage entry.
    _eff_account_id = str(getattr(cfg, "account_id", None) or "DEFAULT_ACCOUNT")
    _cfg_capital = float(getattr(cfg, "portfolio_capital_krw", 100_000_000.0))
    _eff_as_of: Any = as_of if as_of is not None else getattr(cfg, "as_of", None)
    _val_usdkrw_for_snapshot = float(usdkrw_report) if _is_valid_pos_num(usdkrw_report) else 0.0
    _eff_usdkrw, _eff_usdkrw_meta, _usdkrw_block_reason = _resolve_order_fx_meta(
        usdkrw_report, usdkrw_report_meta, decision_at=_eff_as_of, strict_order_fx=strict_order_fx,
    )
    _usdkrw_is_unreliable = (_eff_usdkrw is None) or bool(_eff_usdkrw_meta.get("is_fallback", False))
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
                _temp_oms = ExecutionOMSEngine(
                    db_path=_trade_db_path,
                    initial_capital=_cfg_capital,
                    account_id=_eff_account_id,
                )
                if hasattr(_temp_oms, "get_account_holdings_snapshot"):
                    _snap_px_map: Dict[str, float] = {}
                    if isinstance(infer_data_dict, dict):
                        _dec_dt_snap = parse_utc_datetime(_eff_as_of, allow_naive_utc=True) if _eff_as_of is not None else None
                        for _ps_k, _ps_df in infer_data_dict.items():
                            try:
                                _sdf_use = _ps_df
                                if _dec_dt_snap is not None and isinstance(_ps_df, pd.DataFrame) and isinstance(_ps_df.index, pd.DatetimeIndex):
                                    if _ps_df.index.tz is not None:
                                        _cut_ts = pd.Timestamp(_dec_dt_snap)
                                        _sdf_use = _ps_df.loc[_ps_df.index.tz_convert("UTC") <= _cut_ts]
                                    else:
                                        _cut_date = pd.Timestamp(_dec_dt_snap.date())
                                        _sdf_use = _ps_df.loc[_ps_df.index.normalize() <= _cut_date]
                                if _sdf_use is None or _sdf_use.empty:
                                    continue
                                _cl_s = _sdf_use["Close"]
                                if isinstance(_cl_s, pd.DataFrame):
                                    _cl_s = _cl_s.iloc[:, 0]
                                _v_px = float(_cl_s.iloc[-1])
                                _snap_px_map[str(_ps_k)] = _v_px
                            except Exception:
                                continue
                    holdings_snapshot = _temp_oms.get_account_holdings_snapshot(
                        account_id=_eff_account_id,
                        prices=_snap_px_map or None,
                        as_of=_eff_as_of,
                        usdkrw_rate=_val_usdkrw_for_snapshot,
                        usdkrw_is_fallback=bool(_eff_usdkrw_meta.get("is_fallback", False)),
                        usdkrw_reliable=(not _usdkrw_is_unreliable),
                    )
                    if holdings_snapshot.get("ok", False):
                        _snap_acct = holdings_snapshot.get("account_id")
                        if _snap_acct and str(_snap_acct) != _eff_account_id:
                            logger.error(f"[Pipeline] Account mismatch in holdings snapshot: expected={_eff_account_id} got={_snap_acct}")
                            holdings_snapshot = {"ok": False, "error": f"ACCOUNT_MISMATCH({_snap_acct}!={_eff_account_id})", "holdings": {}}
                        else:
                            curr_holdings_dict = dict(holdings_snapshot["holdings"])
                            if _eff_as_of is None and holdings_snapshot.get("as_of_utc") is not None:
                                _eff_as_of = holdings_snapshot.get("as_of_utc")
                                _eff_usdkrw, _eff_usdkrw_meta, _usdkrw_block_reason = _resolve_order_fx_meta(
                                    usdkrw_report, usdkrw_report_meta, decision_at=_eff_as_of, strict_order_fx=strict_order_fx,
                                )
                    else:
                        logger.error(f"[Pipeline] Holdings snapshot failed (fail-closed): {holdings_snapshot.get('error')}")
                elif hasattr(_temp_oms, "get_current_holdings_details_from_db"):
                    curr_holdings_dict = _temp_oms.get_current_holdings_details_from_db()
                else:
                    curr_holdings_dict = _temp_oms.get_current_holdings_from_db()
            except Exception as _oms_e:
                logger.warning(f"[Pipeline] Failed to load current holdings from ExecutionOMSEngine: {_oms_e}")
                holdings_snapshot = {"ok": False, "error": str(_oms_e), "holdings": {}}

        _alloc_cap = _cfg_capital
        if holdings_snapshot is not None and holdings_snapshot.get("ok", False):
            _snap_nav = holdings_snapshot.get("nav_krw") if holdings_snapshot.get("nav_krw") is not None else holdings_snapshot.get("nav")
            if _snap_nav is not None and float(_snap_nav) > 0:
                _alloc_cap = float(_snap_nav)
        _live_rf_rate = 0.02
        try:
            _rf_src = indicator_infer if 'indicator_infer' in locals() and indicator_infer is not None else locals().get("macro_df")
            if _rf_src is not None and not getattr(_rf_src, "empty", True) and "us3m" in _rf_src.columns:
                _us3m_s = pd.to_numeric(_rf_src["us3m"], errors="coerce").dropna()
                if not _us3m_s.empty:
                    _live_rf_rate = float(np.clip(float(_us3m_s.iloc[-1]) / 100.0, 0.0, 0.15))
        except Exception:
            _live_rf_rate = 0.02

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
            include_cash_asset=bool(getattr(cfg, "include_cash_asset", True) if "cfg" in locals() and cfg is not None else True),
            risk_free_rate=_live_rf_rate,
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
        from src.backtest.multi_asset_engine import FourQuadrantMacroEngine, MultiAssetPortfolioEngine

        _macro_det = MarketRegimeDetector()
        _ind_src = indicator_infer if 'indicator_infer' in locals() and indicator_infer is not None else locals().get("macro_df", pd.DataFrame())
        _etf_prices: Dict[str, Any] = {}
        from src.data_layer.multi_asset_registry import get_defensive_symbols
        _def_syms = get_defensive_symbols()
        for _ds in _def_syms:
            if 'infer_data_dict' in locals() and isinstance(infer_data_dict, dict) and _ds in infer_data_dict:
                _etf_prices[_ds] = infer_data_dict[_ds]
        # [RK-P0-2] Single SSOT 4Q macro engine shared with backtester (no live train-serve skew)
        live_4q_state = FourQuadrantMacroEngine.classify_from_dataframe(_ind_src, etf_prices=_etf_prices)
        if live_4q_state.get("is_fail_neutral"):
            live_4q_state["base_3d"] = _macro_det.predict_3d_macro_regime(_ind_src)
        _eq_weight_sum = float(ensemble_df_merged['portfolio_weight'].sum()) if 'portfolio_weight' in ensemble_df_merged.columns else 0.0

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
                f"cash_weight={max(0.0, 1.0 - _eq_weight_sum - live_safe_haven_weight):.1%}, "
                f"corr_eb={live_4q_state.get('corr_eq_bond_60d', -0.25):+.2f}, fx_hedge={live_fx_hedge_ratio:.0%})"
            )
        if isinstance(live_4q_state, dict):
            live_4q_state["cash_weight"] = round(max(0.0, 1.0 - _eq_weight_sum - live_safe_haven_weight), 4)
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
            initial_capital=_cfg_capital,
            lot_size_krx=1,
            account_id=_eff_account_id,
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
            _dec_dt_lc = parse_utc_datetime(_eff_as_of, allow_naive_utc=True) if _eff_as_of is not None else None
            for _sym, _sdf in infer_data_dict.items():
                try:
                    _sdf_lc = _sdf
                    if _dec_dt_lc is not None and isinstance(_sdf, pd.DataFrame) and isinstance(_sdf.index, pd.DatetimeIndex):
                        if _sdf.index.tz is not None:
                            _sdf_lc = _sdf.loc[_sdf.index.tz_convert("UTC") <= pd.Timestamp(_dec_dt_lc)]
                        else:
                            _sdf_lc = _sdf.loc[_sdf.index.normalize() <= pd.Timestamp(_dec_dt_lc.date())]
                    if _sdf_lc is None or _sdf_lc.empty:
                        continue
                    _cl = _sdf_lc['Close']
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
        if holdings_snapshot is not None and holdings_snapshot.get("ok", False):
            # Preserve exact integer quantity/shares (never round weight and truncate 1 share -> 0!)
            curr_holdings: Dict[str, Any] = {s: dict(info) for s, info in holdings_snapshot["holdings"].items()}
        else:
            try:
                curr_holdings = oms_engine.get_current_holdings_from_db(account_id=_eff_account_id)
            except TypeError:
                curr_holdings = oms_engine.get_current_holdings_from_db()

        _non_tradable_syms: set[str] = set()
        _infer_dict = infer_data_dict if ('infer_data_dict' in locals() and isinstance(infer_data_dict, dict)) else {}
        _snap_holdings_map: Dict[str, Dict[str, Any]] = (
            dict(holdings_snapshot.get("holdings") or {})
            if (holdings_snapshot is not None and holdings_snapshot.get("ok", False))
            else {}
        )
        _elig_records: List[Dict[str, Any]] = []

        # Single ordered eligibility check across top_picks_dicts (candidates)
        for _pick in top_picks_dicts:
            if not isinstance(_pick, dict):
                continue
            _psym = str(_pick.get("symbol") or "").strip()
            if not _psym:
                continue
            _snap_p = _snap_holdings_map.get(_psym)
            _merged_p = _merge_symbol_meta(_pick, _snap_p)
            _ev_p = _evaluate_order_eligibility(
                symbol=_psym,
                source_role="CANDIDATE_AND_HOLDING" if _snap_p else "CANDIDATE",
                meta=_merged_p,
                infer_df=_infer_dict.get(_psym),
                eff_usdkrw=_eff_usdkrw,
                usdkrw_block_reason=_usdkrw_block_reason,
                decision_at=_eff_as_of,
                strict_order_fx=strict_order_fx,
            )
            _elig_records.append(_ev_p)
            if not _ev_p["eligible"]:
                _non_tradable_syms.add(_psym)
                logger.warning(f"[OMS ENGINE] Marking {_psym} non-tradable ({_ev_p['stage']}:{_ev_p['reason']}); keeping any existing holding in risk accounting.")
            else:
                if _pick.get("currency") in (None, "") and _ev_p["currency"]:
                    _pick["currency"] = _ev_p["currency"]
                if _ev_p["infer_last_close"] is not None and not _is_valid_pos_num(_pick.get("close_price")):
                    _pick["close_price"] = _ev_p["infer_last_close"]

        # Phase 101 (F478): Rebalance Liquidation Guarantee (skipping non-tradable holdings!)
        # Merge authoritative snapshot metadata (currency, is_halted, fx_rate) so holding-only symbols cannot bypass gates.
        top_symbols = {p.get('symbol') for p in top_picks_dicts if isinstance(p, dict)}
        if curr_holdings:
            for h_sym in curr_holdings.keys():
                _h_str = str(h_sym)
                if h_sym not in top_symbols:
                    h_row = ensemble_df_merged[ensemble_df_merged['symbol'] == h_sym] if ('ensemble_df_merged' in locals() and not ensemble_df_merged.empty) else pd.DataFrame()
                    h_dict = h_row.iloc[0].to_dict() if not h_row.empty else {}
                    _snap_h = _snap_holdings_map.get(_h_str) or _snap_holdings_map.get(h_sym)
                    _merged_h = _merge_symbol_meta(h_dict, _snap_h)
                    _h_px = _merged_h.get("close_price")
                    if not _is_valid_pos_num(_h_px):
                        _h_px = _last_close_map.get(_h_str, _merged_h.get("close", _merged_h.get("current_price")))
                    if _is_valid_pos_num(_h_px) and _merged_h.get("close_price") is None:
                        _merged_h["close_price"] = float(_h_px)
                    _ev_h = _evaluate_order_eligibility(
                        symbol=_h_str,
                        source_role="HOLDING_ONLY",
                        meta=_merged_h,
                        infer_df=_infer_dict.get(_h_str),
                        eff_usdkrw=_eff_usdkrw,
                        usdkrw_block_reason=_usdkrw_block_reason,
                        decision_at=_eff_as_of,
                        strict_order_fx=strict_order_fx,
                    )
                    _elig_records.append(_ev_h)
                    if _h_str in _non_tradable_syms or not _ev_h["eligible"]:
                        _non_tradable_syms.add(_h_str)
                        logger.warning(
                            f"[OMS ENGINE] Holding {_h_str} kept in risk accounting without forced liquidation "
                            f"(reason={_ev_h['stage']}:{_ev_h['reason']})."
                        )
                        continue
                    weight_dict[h_sym] = 0.0
                    _out_h = dict(h_dict) if h_dict else {"symbol": h_sym, "reason": "REBALANCE_LIQUIDATION_DROPPED_TOP30"}
                    _out_h["portfolio_weight"] = 0.0
                    _out_h["action"] = "SELL"
                    _out_h["close_price"] = float(_ev_h["infer_last_close"] if _ev_h["infer_last_close"] is not None else _ev_h["close_price"])
                    if _ev_h["currency"] and not _out_h.get("currency"):
                        _out_h["currency"] = _ev_h["currency"]
                    if _ens_ret_unit and 'expected_return_unit' not in _out_h:
                        _out_h['expected_return_unit'] = _ens_ret_unit
                    top_picks_dicts.append(_out_h)
                    top_symbols.add(h_sym)

        # Also evaluate pending-only symbols if present in snapshot so the union matches V7 §3.1
        if holdings_snapshot is not None and holdings_snapshot.get("ok", False):
            _pend_syms = set(holdings_snapshot.get("reserved_buy_qty", {}).keys()) | set(holdings_snapshot.get("reserved_sell_qty", {}).keys())
            for _ps in sorted(_pend_syms - top_symbols - set(_non_tradable_syms)):
                _ps_str = str(_ps)
                _ev_pend = _evaluate_order_eligibility(
                    symbol=_ps_str,
                    source_role="PENDING_ONLY",
                    meta=_merge_symbol_meta(None, _snap_holdings_map.get(_ps_str)),
                    infer_df=_infer_dict.get(_ps_str),
                    eff_usdkrw=_eff_usdkrw,
                    usdkrw_block_reason=_usdkrw_block_reason,
                    decision_at=_eff_as_of,
                    strict_order_fx=strict_order_fx,
                )
                _elig_records.append(_ev_pend)
                if not _ev_pend["eligible"]:
                    _non_tradable_syms.add(_ps_str)

        if isinstance(order_eligibility_out, list):
            order_eligibility_out.extend(_elig_records)

        # V8 §3.2 #4-#5: if snapshot NAV is unreliable (e.g. held JPY with missing JPYKRW FX), abort account-wide new plans!
        if holdings_snapshot is not None and holdings_snapshot.get("ok", False) and holdings_snapshot.get("nav_reliable") is False:
            logger.error(
                f"[OMS ENGINE] Aborting account {_eff_account_id} order plans: NAV unreliable "
                f"reasons={holdings_snapshot.get('nav_unreliable_reasons')}"
            )
            return (
                ensemble_df_merged,
                unified_alloc_df,
                live_4q_state,
                live_fx_hedge_ratio,
                live_safe_haven_weight,
                live_defensive_allocs,
            )

        # UnifiedPortfolioAllocator already performed Leland dynamic buffer bands and regime/crisis scaling.
        # V9 §2.1: pass the exact SAME snapshot NAV and available_cash_krw (0.0 stays 0.0, never None!).
        _applied_leland_in_alloc = ('unified_alloc_df' in locals() and not unified_alloc_df.empty)
        _eff_avail_cash: Optional[float] = None
        if holdings_snapshot is not None and holdings_snapshot.get("ok", False):
            if holdings_snapshot.get("available_cash_krw") is not None:
                _eff_avail_cash = float(holdings_snapshot["available_cash_krw"])
            elif holdings_snapshot.get("available_cash") is not None:
                _eff_avail_cash = float(holdings_snapshot["available_cash"])
            elif holdings_snapshot.get("cash_krw") is not None:
                _res_c = float(holdings_snapshot.get("reserved_cash_krw", 0.0) or 0.0)
                _eff_avail_cash = max(0.0, float(holdings_snapshot["cash_krw"]) - _res_c)
        _eff_nav = _alloc_cap
        order_plans = oms_engine.generate_order_plan(
            top_picks_dicts, weight_dict,
            total_capital=_eff_nav,
            available_cash=_eff_avail_cash,
            account_id=_eff_account_id,
            as_of=_eff_as_of,
            crisis_level=_crisis_lvl_str,
            regime_label=(current_2d_regime if 'current_2d_regime' in locals() else "BULL"),
            current_holdings=curr_holdings,
            usdkrw_rate=_eff_usdkrw,
            usdkrw_meta=_eff_usdkrw_meta,
            require_valid_fx_rate=True,
            strict_order_fx=strict_order_fx,
            idempotency_key=idempotency_key,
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
            detailed_holdings = {}
            if hasattr(oms_engine, "get_current_holdings_details_from_db"):
                try:
                    detailed_holdings = oms_engine.get_current_holdings_details_from_db(account_id=_eff_account_id)
                except TypeError:
                    detailed_holdings = oms_engine.get_current_holdings_details_from_db()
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
    except ValueError as _oms_ve:
        if "IDEMPOTENCY_CONFLICT" in str(_oms_ve):
            raise
        logger.warning(f"[OMS ENGINE] Order plan generation skipped: {_oms_ve}")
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
