"""Corrected unified single-ledger engine fixing P1-1, P1-2, P1-3 and supporting Experiments A/B/C."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import pandas as pd

from scripts.research_return_improvement.config import (
    CORE_5,
    CORE_5_AND_SECTORS,
    SECTOR_BUCKET_RULES,
    SEMI_TICKERS,
    ExperimentConfig,
)
from src.backtest.historical_30yr_backtester import (
    BacktestSimulationResult,
    Historical30YrBacktester,
    MARKET_CURRENCY_MAP,
)
from src.backtest.historical_30yr_pipeline import HistoricalDataPipeline
from src.backtest.historical_stock_universe_backtester import (
    CANONICAL_37_COLUMNS,
    COL_TO_STRATEGY_MAP,
    HistoricalStockUniverseBacktester,
    compute_cross_sectional_factor_scores,
)
from src.backtest.historical_stock_universe_pipeline import (
    MultiStockPanel,
    normalize_market,
)
from src.backtest.multi_asset_engine import asset_to_sleeve

US_MKTS = frozenset({"SP500", "NASDAQ", "RUSSELL2000"})


def build_stock_panel_calendar_and_delisting_arrays(
    panel: MultiStockPanel,
    ma_dates: pd.DatetimeIndex,
    base_currency: str = "KRW",
) -> Dict[str, Any]:
    """
    P1-1: Builds strictly causal stock return arrays distinguishing ACTIVE, PRE_IPO,
    DELISTED, MISSING_BAR, and HOLIDAY statuses — plus explicit one-time delisting
    terminal loss settlement (never silently zeroed!).
    """
    syms = list(panel.symbols)
    n_dates = len(ma_dates)
    n_stk = len(syms)
    rets_mat = np.zeros((n_dates, n_stk), dtype=np.float64)
    fx_rets_mat = np.zeros((n_dates, n_stk), dtype=np.float64)
    # 0=ACTIVE, 1=PRE_IPO, 2=DELISTED, 3=MISSING_BAR, 4=HOLIDAY_NO_CLOSE
    status_mat = np.full((n_dates, n_stk), 3, dtype=np.int8)
    delist_bar_by_idx: Dict[int, Tuple[int, float]] = {}  # col_idx -> (ma_bar_idx, recovery_rate)
    history_bars_mat = np.zeros((n_dates, n_stk), dtype=np.int32)
    is_foreign = np.array([panel.get_symbol_currency(s) != base_currency for s in syms], dtype=bool)
    fx_missing_events: Dict[str, int] = {}

    raw_fx_df = panel.get_fx_rate_matrix(base_currency=base_currency) if panel.fx_matrix is not None else None
    fx_rets_all = pd.DataFrame(0.0, index=panel.dates, columns=syms)
    if raw_fx_df is not None and not raw_fx_df.empty:
        # Strictly causal ffill only (no bfill); first missing period recorded explicitly
        fx_rets_all = raw_fx_df.pct_change(1).replace([np.inf, -np.inf], np.nan)
        for s in syms:
            ccy_s = panel.get_symbol_currency(s)
            if ccy_s != base_currency and s in raw_fx_df.columns:
                n_miss = int(raw_fx_df[s].isna().sum())
                if n_miss > 0:
                    fx_missing_events[ccy_s] = max(fx_missing_events.get(ccy_s, 0), n_miss)

    close_df = panel.get_close_matrix()
    for j, sym in enumerate(syms):
        meta = panel.delisting_registry.get(sym)
        if sym not in close_df.columns:
            continue
        c_ser = pd.to_numeric(close_df[sym], errors="coerce")
        c_aligned = c_ser.reindex(ma_dates)
        valid_mask = c_aligned.notna() & (c_aligned > 0.0)
        # Re-open cumulative return computed directly from last valid close to current valid close (no missed gap!)
        c_ffill = c_aligned.ffill()
        loc_r = c_ffill.pct_change(1).replace([np.inf, -np.inf], np.nan)
        fx_ser = fx_rets_all[sym].reindex(ma_dates) if sym in fx_rets_all.columns else pd.Series(0.0, index=ma_dates)
        fx_r_arr = fx_ser.fillna(0.0).to_numpy(dtype=np.float64)
        # Combine local and FX return strictly on observed valid bars
        valid_arr = valid_mask.to_numpy(dtype=bool)
        loc_r_arr = np.where(valid_arr, np.nan_to_num(loc_r.to_numpy(dtype=np.float64), nan=0.0), 0.0)
        comb_r = (1.0 + loc_r_arr) * (1.0 + np.where(valid_arr, fx_r_arr, 0.0)) - 1.0

        # Cumulative valid trading bars observed strictly PRIOR to bar t (for Exp C history check)
        cum_hist = np.cumsum(valid_arr.astype(np.int32))
        history_bars_mat[:, j] = np.concatenate(([0], cum_hist[:-1]))

        list_ts = pd.Timestamp(meta.listing_date) if (meta is not None and meta.listing_date is not None) else None
        delist_ts = pd.Timestamp(meta.delisting_date) if (meta is not None and meta.delisting_date is not None) else None

        for i in range(n_dates):
            dt = ma_dates[i]
            if list_ts is not None and dt < list_ts:
                status_mat[i, j] = 1  # PRE_IPO
                comb_r[i] = 0.0
                fx_r_arr[i] = 0.0
            elif delist_ts is not None and dt >= delist_ts:
                status_mat[i, j] = 2  # DELISTED
                comb_r[i] = 0.0
                fx_r_arr[i] = 0.0
            elif not valid_arr[i]:
                # Distinguish holiday (no close in panel on that date) vs missing bar
                status_mat[i, j] = 4 if dt not in panel.dates else 3
                comb_r[i] = 0.0
                fx_r_arr[i] = 0.0
            else:
                status_mat[i, j] = 0  # ACTIVE

        if delist_ts is not None:
            pos_d = int(np.searchsorted(ma_dates, delist_ts, side="left"))
            if 0 <= pos_d < n_dates:
                rec_rate = float(getattr(meta, "recovery_rate", 0.0) if meta is not None else 0.0)
                rec_rate = max(0.0, min(1.0, rec_rate))
                delist_bar_by_idx[j] = (pos_d, rec_rate)

        rets_mat[:, j] = comb_r
        fx_rets_mat[:, j] = np.where(status_mat[:, j] == 0, fx_r_arr, 0.0)

    return {
        "symbols": syms,
        "rets_mat": rets_mat,
        "fx_rets_mat": fx_rets_mat,
        "status_mat": status_mat,
        "delist_bar_by_idx": delist_bar_by_idx,
        "history_bars_mat": history_bars_mat,
        "is_foreign": is_foreign,
        "fx_missing_days_by_ccy": fx_missing_events,
    }


def apply_delisting_settlements(
    bar_idx: int,
    holdings_arr: np.ndarray,
    n_ma: int,
    delist_bar_by_idx: Dict[int, Tuple[int, float]],
    already_settled: Set[int],
    stk_buckets: Dict[str, Dict[str, float]],
    stock_syms: List[str],
) -> Tuple[float, List[Dict[str, Any]]]:
    """
    P1-1: Applies one-time terminal delisting settlement on bar_idx.
    If a 2% position delists at 0% recovery rate (100% loss), PnL drag is -2% once,
    holdings drop to 0.0, and already_settled prevents duplicate loss!
    """
    total_drag = 0.0
    events: List[Dict[str, Any]] = []
    for col_j, (d_bar, rec_rate) in delist_bar_by_idx.items():
        if d_bar != bar_idx or col_j in already_settled:
            continue
        w_held = float(holdings_arr[n_ma + col_j])
        already_settled.add(col_j)
        if abs(w_held) > 1e-12:
            loss_drag = w_held * (rec_rate - 1.0)
            total_drag += loss_drag
            holdings_arr[n_ma + col_j] = 0.0
            sym = stock_syms[col_j]
            for bd in stk_buckets.values():
                bd.pop(sym, None)
            events.append({
                "symbol": sym,
                "bar_idx": bar_idx,
                "weight_before": round(w_held, 6),
                "recovery_rate": rec_rate,
                "terminal_pnl_frac": round(loss_drag, 6),
            })
    return total_drag, events


def build_causal_wf_pruning_schedule_purged20(
    panel: MultiStockPanel,
    rebal_dates: List[pd.Timestamp],
    factor_cache: Dict[str, pd.DataFrame],
    eval_calendar: Optional[pd.DatetimeIndex] = None,
) -> Dict[str, Any]:
    """
    P1-1 §6.3: Exact 20-trading-day purge before each evaluation year's FIRST eval trading day
    (NOT calendar Dec 1). Logs exact last realized date and actual trading-day gap per year.
    """
    cal = eval_calendar if eval_calendar is not None else panel.dates
    cal_pos = {d: idx for idx, d in enumerate(cal)}
    krw_ret_1d = panel.get_returns_matrix(horizon=1, base_currency="KRW")
    close_krw_idx = (1.0 + krw_ret_1d).cumprod()
    all_dates = close_krw_idx.index
    date_pos = {d: idx for idx, d in enumerate(all_dates)}
    fwd_10d_mat = close_krw_idx.shift(-11) / close_krw_idx.shift(-1) - 1.0

    bar_records: List[Dict[str, Any]] = []
    strat_cols: List[str] = []
    strat_names: List[str] = []
    valid_counts: Dict[str, int] = {}
    total_bars_seen = 0

    for dt in rebal_dates:
        c_key = f"{dt.strftime('%Y-%m-%d')}_None"
        if c_key not in factor_cache:
            active_syms = panel.get_active_symbols(dt)
            if not active_syms:
                continue
            factor_cache[c_key] = compute_cross_sectional_factor_scores(
                panel, dt, symbols=active_syms, target_horizon=None, horizon_weights=None
            )
        df_f = factor_cache[c_key]
        if df_f is None or df_f.empty or dt not in date_pos:
            continue
        pos = date_pos[dt]
        if pos + 11 >= len(all_dates):
            continue
        realized_dt = all_dates[pos + 11]
        if not strat_cols:
            strat_cols = [c for c in CANONICAL_37_COLUMNS if c in df_f.columns]
            strat_names = [COL_TO_STRATEGY_MAP.get(c, c.replace("_score", "")) for c in strat_cols]

        syms = df_f["symbol"].tolist()
        fwd_row = fwd_10d_mat.loc[dt, syms] if dt in fwd_10d_mat.index else pd.Series(dtype=float)
        fwd_rank = fwd_row.rank(pct=True)
        total_bars_seen += 1
        ic_row: Dict[str, float] = {}
        for col_c, sn in zip(strat_cols, strat_names):
            v = pd.to_numeric(df_f[col_c], errors="coerce")
            v.index = syms
            valid = v.notna() & fwd_rank.notna()
            if valid.sum() >= 10 and float(v[valid].std()) > 1e-8:
                ic_row[sn] = float(v[valid].rank(pct=True).corr(fwd_rank[valid]))
                valid_counts[sn] = valid_counts.get(sn, 0) + 1
            else:
                ic_row[sn] = np.nan
        bar_records.append({
            "date": dt,
            "realized_date": realized_dt,
            "ic": ic_row,
            "df_scores": df_f[strat_cols].rename(columns=dict(zip(strat_cols, strat_names))),
        })

    def _select_for_year(eval_year: int) -> Tuple[Set[str], Dict[str, Any]]:
        yr_bars = [d for d in cal if d.year == eval_year]
        if not yr_bars:
            return set(), {"n_train_bars": 0, "purge_gap_trading_days": None, "drops": []}
        first_eval_dt = yr_bars[0]
        first_pos = cal_pos[first_eval_dt]
        # Exact 20 trading days strictly BEFORE first_eval_dt
        purge_idx = max(0, first_pos - 20)
        purge_cutoff_dt = cal[purge_idx]
        train_bars = [b for b in bar_records if b["realized_date"] < purge_cutoff_dt]
        if len(train_bars) < 20:
            return set(), {
                "first_eval_date": str(first_eval_dt.date()),
                "purge_cutoff_date": str(purge_cutoff_dt.date()),
                "n_train_bars": len(train_bars),
                "drops": [],
            }
        last_real = max(b["realized_date"] for b in train_bars)
        last_real_pos = int(np.searchsorted(cal, last_real, side="left"))
        actual_gap = int(first_pos - last_real_pos)

        ic_df = pd.DataFrame([b["ic"] for b in train_bars])
        mean_ic = ic_df.mean(skipna=True).fillna(0.0)
        std_ic = ic_df.std(skipna=True).replace(0.0, np.nan)
        n_eff_b = ic_df.notna().sum().clip(lower=1)
        t_ic = (mean_ic / (std_ic / np.sqrt(n_eff_b))).fillna(0.0)
        avail_var_rate = ic_df.notna().mean()

        train_scores = pd.concat([b["df_scores"] for b in train_bars], ignore_index=True)
        corr_t = train_scores.corr(method="spearman").fillna(0.0)
        drops: Set[str] = set()
        pairs = []
        cols = list(corr_t.columns)
        for i in range(len(cols)):
            for j in range(i + 1, len(cols)):
                r = abs(float(corr_t.iloc[i, j]))
                if r >= 0.85:
                    pairs.append((r, cols[i], cols[j]))
        pairs.sort(reverse=True)
        for _, a, b in pairs:
            if a in drops or b in drops:
                continue
            drops.add(b if t_ic.get(a, 0.0) >= t_ic.get(b, 0.0) else a)
        for sn in cols:
            if float(t_ic.get(sn, 0.0)) < -0.50:
                drops.add(sn)
            elif float(avail_var_rate.get(sn, 0.0)) < 0.05 and float(mean_ic.get(sn, 0.0)) <= 0.0:
                drops.add(sn)
        assert actual_gap >= 20, f"Purge violation for {eval_year}: gap={actual_gap} < 20 trading days"
        return drops, {
            "first_eval_date": str(first_eval_dt.date()),
            "purge_cutoff_date": str(purge_cutoff_dt.date()),
            "last_realized_train_date": str(last_real.date()),
            "actual_purge_gap_trading_days": actual_gap,
            "n_train_bars": len(train_bars),
            "drops": sorted(drops),
        }

    drops_static, info_static = _select_for_year(2006)
    wf_schedule: Dict[int, Set[str]] = {yr: set() for yr in range(1996, 2006)}
    wf_diag: Dict[int, Any] = {}
    for yr in range(2006, 2027):
        d_yr, inf_yr = _select_for_year(yr)
        wf_schedule[yr] = d_yr
        wf_diag[yr] = inf_yr

    valid_rates = {sn: valid_counts.get(sn, 0) / max(1, total_bars_seen) for sn in strat_names}
    return {
        "static_96_05_drops": drops_static,
        "static_96_05_info": info_static,
        "wf_schedule": wf_schedule,
        "wf_diag": wf_diag,
        "factor_valid_rates": valid_rates,
    }


def compute_bucket_active_symbols(
    panel: MultiStockPanel,
    bucket: str,
    date: pd.Timestamp,
    *,
    eligible_filter: Optional[Set[str]] = None,
) -> List[str]:
    if bucket in CORE_5:
        syms = list(panel.get_active_symbols(date, market=bucket))
    else:
        sec_rule = SECTOR_BUCKET_RULES.get(bucket)
        if sec_rule is None:
            return []
        active_all = panel.get_active_symbols(date)
        if sec_rule == "__SEMIS__":
            syms = [s for s in active_all if s in SEMI_TICKERS and panel.market_map.get(s) in US_MKTS]
        else:
            syms = [s for s in active_all if panel.market_map.get(s) in US_MKTS and panel.sector_map.get(s) == sec_rule]
    if eligible_filter is not None:
        syms = [s for s in syms if s in eligible_filter]
    return syms


def allocate_stock_weights_in_bucket(
    alpha_scores: Dict[str, float],
    bucket: str,
    target_slice_w: float,
    date: pd.Timestamp,
    panel: MultiStockPanel,
    stock_vol_map: Dict[str, float],
    *,
    drop_incomplete_without_redistribute: bool = False,
    history_ok_syms: Optional[Set[str]] = None,
) -> Tuple[Dict[str, float], float]:
    """
    Allocates `target_slice_w` inside `bucket`.
    For Experiment C (`drop_incomplete_without_redistribute=True`), incomplete tickers
    lose ONLY their intended share, which stays in the originating ETF (never redistributed
    to the remaining few tickers!).
    Returns (weights_dict, shortfall_kept_in_etf).
    """
    if target_slice_w <= 1e-6:
        return {}, 0.0
    all_syms = [s for s in compute_bucket_active_symbols(panel, bucket, date) if s in alpha_scores]
    if len(all_syms) < 2:
        return {}, target_slice_w

    ranked = sorted(all_syms, key=lambda s: float(alpha_scores.get(s, 0.5)), reverse=True)
    top_n = max(2, min(6, len(ranked) // 2 + (1 if len(ranked) >= 3 else 0)))
    chosen = ranked[:min(len(ranked), top_n)]
    scores_pos = [max(0.05, float(alpha_scores[s]) - 0.35) for s in chosen]
    raw_w = [(sp ** 1.5) / max(0.12, float(stock_vol_map.get(s, 0.25))) for s, sp in zip(chosen, scores_pos)]
    tot_r = sum(raw_w)
    if tot_r <= 1e-12:
        return {}, target_slice_w

    cap_per_stock = max(target_slice_w / max(2, len(chosen)), 0.35 * target_slice_w)
    weights = {s: min(cap_per_stock, target_slice_w * (rw / tot_r)) for s, rw in zip(chosen, raw_w)}
    cur_tot = sum(weights.values())
    if cur_tot > 1e-9:
        sc = target_slice_w / cur_tot
        weights = {s: min(cap_per_stock, w * sc) for s, w in weights.items()}

    shortfall = 0.0
    if drop_incomplete_without_redistribute and history_ok_syms is not None:
        kept: Dict[str, float] = {}
        for s, w in weights.items():
            if s in history_ok_syms:
                kept[s] = w
            else:
                shortfall += w
        weights = kept

    weights = {s: round(w, 5) for s, w in weights.items() if w > 1e-5}
    shortfall = max(0.0, target_slice_w - sum(weights.values()))
    return weights, shortfall


def run_unified_experiment(
    cfg: ExperimentConfig,
    pipe_ma: HistoricalDataPipeline,
    panel: MultiStockPanel,
    bt_stock: HistoricalStockUniverseBacktester,
    stock_arrays: Dict[str, Any],
    stock_vols_df: Optional[pd.DataFrame],
    alpha_resolver: Optional[Any],
    *,
    capture_daily_targets: bool = False,
    legacy_w3_cohort: bool = False,
    start_date: str = "1996-01-01",
    end_date: str = "2026-08-31",
) -> Tuple[BacktestSimulationResult, Dict[str, Any]]:
    """
    Runs one reproducible single-ledger simulation bound strictly to `ExperimentConfig`.
    Implements:
    - P1-1: Delisting terminal loss settlement (one-time) + observation-status tracking
    - P1-2: Uniform `total_friction_multiplier`, execution-day re-pricing & cap checks for +1d lag,
            post-end-date pending orders left unfilled (0 turnover / 0 cost)
    - Exp A: KRW PnL attribution components (selection, FX/hedge, cash/borrow, friction, delisting)
    - Exp B: Net-positive expected-gain replacement hurdle (never blocks risk-down/caps/liquidations)
    - Exp C: Incomplete-ticker exclusion without redistribution (leaving shortfall in ETF)
    """
    bt = Historical30YrBacktester(
        data_pipeline=pipe_ma,
        start_date=start_date,
        end_date=end_date,
        rebalance_freq_days=24,
        base_currency="KRW",
        markets="MULTI_ASSET",
        max_gross_leverage=1.45,
        enable_dynamic_fx_hedge=True,
        slippage_multiplier=cfg.slippage_multiplier,
        total_friction_multiplier=cfg.total_friction_multiplier,
    )
    bt.load_data()
    bt._refresh_np_cache()
    dates = bt._aligned_dates
    n_bars = len(dates)
    active_mkts = list(bt._active_markets())
    n_ma = len(active_mkts)
    cols = bt._np_cols
    col_indices = [cols.index(m) if m in cols else -1 for m in active_mkts]

    ma_rets = np.zeros((n_bars, n_ma), dtype=np.float64)
    ma_fx_rets = np.zeros((n_bars, n_ma), dtype=np.float64)
    for j, ci in enumerate(col_indices):
        if ci >= 0:
            ma_rets[:, j] = bt._np_rets[:, ci]
            if bt._np_fx_rets is not None:
                ma_fx_rets[:, j] = bt._np_fx_rets[:, ci]

    loc_mat_sim = bt._np_local_prices if bt._np_local_prices is not None else bt._np_prices
    ma_is_foreign = np.array([
        (MARKET_CURRENCY_MAP.get(m, "USD") != bt.base_currency) and (asset_to_sleeve(m) != "FX")
        for m in active_mkts
    ], dtype=bool)
    us3m_arr = bt._ext_macro_arrays.get("us3m") if bt._ext_macro_arrays else None

    stock_syms: List[str] = stock_arrays["symbols"]
    n_stk = len(stock_syms)
    sym_to_idx = {s: idx for idx, s in enumerate(stock_syms)}
    status_mat: np.ndarray = stock_arrays["status_mat"]
    history_bars_mat: np.ndarray = stock_arrays["history_bars_mat"]
    delist_bar_by_idx: Dict[int, Tuple[int, float]] = stock_arrays["delist_bar_by_idx"]
    all_rets = np.hstack([ma_rets, stock_arrays["rets_mat"]]) if n_stk > 0 else ma_rets
    all_fx_rets = np.hstack([ma_fx_rets, stock_arrays["fx_rets_mat"]]) if n_stk > 0 else ma_fx_rets
    all_is_foreign = np.concatenate([ma_is_foreign, stock_arrays["is_foreign"]]) if n_stk > 0 else ma_is_foreign

    vols_cache_by_date: Dict[pd.Timestamp, Dict[str, float]] = {}

    def _get_ma_vols(dt_v: pd.Timestamp) -> Dict[str, float]:
        if dt_v not in vols_cache_by_date:
            _, ann_vols_m, _ = bt.compute_covariance_matrix(dt_v)
            vols_cache_by_date[dt_v] = {m: float(ann_vols_m[idx]) for idx, m in enumerate(active_mkts)}
        return vols_cache_by_date[dt_v]

    n_cohorts = max(1, int(bt.staggered_cohorts))
    cohort_step = max(3, bt.rebalance_freq_days // n_cohorts)
    cohort_targets: List[Optional[Dict[str, float]]] = [None] * n_cohorts
    cohort_hedges: List[float] = [0.0] * n_cohorts
    cohort_ptr = 0
    smoothed_target: Optional[Dict[str, float]] = None

    def _cohort_blend(raw_w: Dict[str, float], crisis_flag: bool, hedge_val: float) -> Tuple[Dict[str, float], float]:
        nonlocal cohort_ptr, smoothed_target
        raw_eq = sum(float(v) for k, v in raw_w.items() if bt._is_multi_asset_equity_like(k) and v > 0)
        raw_gross = sum(abs(float(v)) for v in raw_w.values())
        prev_eq = sum(float(v) for k, v in smoothed_target.items() if bt._is_multi_asset_equity_like(k) and v > 0) if smoothed_target is not None else raw_eq
        prev_gross = sum(abs(float(v)) for v in smoothed_target.values()) if smoothed_target is not None else raw_gross
        thrust_delta = 0.08 if legacy_w3_cohort else 0.10
        is_thrust = bool(bt._last_quadrant_telemetry.get("breadth_thrust_10d", 0.0) >= 0.65 and raw_eq > prev_eq + thrust_delta)
        if cfg.no_delay_risk_only:
            risk_down = (smoothed_target is not None) and (raw_eq < prev_eq - 0.02 or raw_gross < prev_gross - 0.03)
        else:
            risk_down = (smoothed_target is not None) and (raw_eq < prev_eq - 0.12)
        if crisis_flag or is_thrust or risk_down or all(c is None for c in cohort_targets):
            for c_idx in range(n_cohorts):
                cohort_targets[c_idx] = dict(raw_w)
                cohort_hedges[c_idx] = float(hedge_val)
            cohort_ptr = 0
            smoothed_target = dict(raw_w)
            return dict(raw_w), float(hedge_val)
        slot = cohort_ptr % n_cohorts
        cohort_targets[slot] = dict(raw_w)
        cohort_hedges[slot] = float(hedge_val)
        cohort_ptr += 1
        active_slots = [c for c in cohort_targets if c is not None]
        inv_k = 1.0 / max(1, len(active_slots))
        bw = {mk: sum(float(c.get(mk, 0.0)) for c in active_slots) * inv_k for mk in active_mkts}
        bh = sum(cohort_hedges[:len(active_slots)]) * inv_k
        alpha_s = 1.0 if legacy_w3_cohort else float(bt.ewma_smooth_alpha)
        if smoothed_target is None or alpha_s >= 0.999:
            smoothed_target = dict(bw)
        else:
            next_sm: Dict[str, float] = {}
            for mk in active_mkts:
                b_val = bw.get(mk, 0.0)
                p_val = float(smoothed_target.get(mk, 0.0))
                if abs(b_val) <= 1e-4 or (b_val * p_val < 0.0):
                    next_sm[mk] = b_val
                else:
                    val = alpha_s * b_val + (1.0 - alpha_s) * p_val
                    next_sm[mk] = val if abs(val) >= 0.005 else 0.0
            smoothed_target = next_sm
        return dict(smoothed_target), float(bh)

    def _compute_signal_targets(
        sig_date: pd.Timestamp,
        sig_bar_idx: int,
        regime: str,
        is_crisis: bool,
        w_ma_exec: Dict[str, float],
    ) -> Tuple[Dict[str, float], Dict[str, Dict[str, float]], Dict[str, float], float]:
        """Signal-day intent ONLY (never prices execution or charges cost prematurely)."""
        if cfg.substitution_fraction <= 1e-6 or alpha_resolver is None or n_stk == 0 or is_crisis:
            return dict(w_ma_exec), {}, {}, 0.0
        alphas_d = alpha_resolver.get(sig_date, regime)
        vol_row = stock_vols_df.loc[sig_date].to_dict() if (stock_vols_df is not None and sig_date in stock_vols_df.index) else {}
        hist_ok = {
            stock_syms[j]
            for j in range(n_stk)
            if history_bars_mat[sig_bar_idx, j] >= cfg.min_ticker_history_bars and status_mat[sig_bar_idx, j] == 0
        }
        tgt_stk_by_bucket: Dict[str, Dict[str, float]] = {}
        tgt_stk_all: Dict[str, float] = {}
        tot_shortfall = 0.0
        for bm in cfg.eligible_buckets:
            wm = float(w_ma_exec.get(bm, 0.0))
            if wm > 1e-4:
                slice_w = wm * float(cfg.substitution_fraction)
                s_w, sf = allocate_stock_weights_in_bucket(
                    alphas_d, bm, slice_w, sig_date, panel, vol_row,
                    drop_incomplete_without_redistribute=cfg.drop_incomplete_without_redistribute,
                    history_ok_syms=hist_ok,
                )
                tot_shortfall += sf
                if s_w:
                    tgt_stk_by_bucket[bm] = s_w
                    for sk, sv in s_w.items():
                        tgt_stk_all[sk] = tgt_stk_all.get(sk, 0.0) + sv
        return dict(w_ma_exec), tgt_stk_by_bucket, tgt_stk_all, tot_shortfall

    def _execute_on_fill_bar(
        exec_date: pd.Timestamp,
        exec_bar_idx: int,
        is_crisis_sig: bool,
        w_ma_intent: Dict[str, float],
        tgt_stk_by_bucket: Dict[str, Dict[str, float]],
        tgt_stk_all: Dict[str, float],
        alphas_sig: Dict[str, float],
        curr_arr: np.ndarray,
        equity_now: float,
    ) -> Tuple[np.ndarray, Dict[str, Dict[str, float]], float, float, float, float, Dict[str, Any]]:
        """
        P1-2: Recomputes executable qty, ADV caps, gross scaling, and friction on the
        ACTUAL execution bar using current holdings and final confirmed delta!
        """
        curr_ma_dict = {m: float(curr_arr[idx]) for idx, m in enumerate(active_mkts)}
        curr_stk_dict = {stock_syms[idx]: float(curr_arr[n_ma + idx]) for idx in range(n_stk) if abs(curr_arr[n_ma + idx]) > 1e-8}

        # Filter out delisted / non-active stocks at execution bar (cannot buy halted/delisted)
        tradable_tgt_stk: Dict[str, float] = {}
        for s, w in tgt_stk_all.items():
            sj = sym_to_idx.get(s)
            if sj is not None and status_mat[exec_bar_idx, sj] == 0:
                tradable_tgt_stk[s] = w

        # Experiment B: Net-positive-expected-gain replacement hurdle (never blocks risk-down/caps/crisis exits)
        hurdle_skipped_cnt = 0
        if cfg.enable_net_gain_replacement_hurdle and not is_crisis_sig and tradable_tgt_stk and curr_stk_dict:
            eff_cost_est = 0.0020 * cfg.total_friction_multiplier  # conservative ~20 bps roundtrip hurdle scaled uniformly
            h_scale = float(cfg.replacement_horizon_days) / 252.0
            kept_curr_alphas = [alphas_sig.get(s, 0.5) for s in curr_stk_dict if s not in tradable_tgt_stk]
            mean_curr_a = float(np.mean(kept_curr_alphas)) if kept_curr_alphas else 0.5
            for s, w in list(tradable_tgt_stk.items()):
                if s in curr_stk_dict:
                    continue
                exp_gain = (float(alphas_sig.get(s, 0.5)) - mean_curr_a) * 0.16 * h_scale
                if exp_gain <= eff_cost_est:
                    tradable_tgt_stk.pop(s, None)
                    hurdle_skipped_cnt += 1

        req_stk_notional = sum(abs(tradable_tgt_stk.get(s, 0.0) - curr_stk_dict.get(s, 0.0)) for s in set(tradable_tgt_stk) | set(curr_stk_dict)) * equity_now
        stk_exec_dict: Dict[str, float] = {}
        stk_fric_bps_adj = 0.0
        if tradable_tgt_stk or curr_stk_dict:
            stk_exec_dict, _, stk_fric_bps = bt_stock._execute_rebalance_orders(
                target_weights=tradable_tgt_stk,
                current_weights=curr_stk_dict,
                date=exec_date,
                portfolio_value=equity_now,
                panel=panel,
            )
            stk_fric_bps_adj = float(stk_fric_bps) * float(cfg.total_friction_multiplier)

        new_buckets: Dict[str, Dict[str, float]] = {}
        for sym, w_s in stk_exec_dict.items():
            if abs(w_s) <= 1e-8:
                continue
            src_total = float(tradable_tgt_stk.get(sym, 0.0))
            if src_total > 1e-8:
                for bm, bdict in tgt_stk_by_bucket.items():
                    bw_req = float(bdict.get(sym, 0.0))
                    if bw_req > 1e-8:
                        new_buckets.setdefault(bm, {})[sym] = float(w_s) * (bw_req / src_total)
            else:
                prev_tot = sum(float(bd.get(sym, 0.0)) for bd in stk_buckets.values())
                if prev_tot > 1e-8:
                    for bm, bd in stk_buckets.items():
                        pbw = float(bd.get(sym, 0.0))
                        if pbw > 1e-8:
                            new_buckets.setdefault(bm, {})[sym] = float(w_s) * (pbw / prev_tot)
                else:
                    new_buckets.setdefault(normalize_market(panel.market_map.get(sym, "SP500")), {})[sym] = float(w_s)

        ma_exec_final = dict(w_ma_intent)
        if not is_crisis_sig and cfg.substitution_fraction > 1e-6:
            for bm in cfg.eligible_buckets:
                wm = float(w_ma_intent.get(bm, 0.0))
                filled_bm = sum(new_buckets.get(bm, {}).values())
                if wm > 1e-4 and filled_bm > 0.0:
                    ma_exec_final[bm] = max(0.0, wm - filled_bm)

        tgt_arr = np.zeros(len(all_assets_dummy), dtype=np.float64)
        for idx, m in enumerate(active_mkts):
            tgt_arr[idx] = float(ma_exec_final.get(m, 0.0))
        for sym, w_s in stk_exec_dict.items():
            if sym in sym_to_idx:
                tgt_arr[n_ma + sym_to_idx[sym]] = float(w_s)

        # Gross leverage cap scaling FIRST, then recompute final friction ONLY on confirmed executed delta!
        tot_g = float(np.sum(np.abs(tgt_arr)))
        scaled_factor = 1.0
        if tot_g > bt.max_gross_leverage + 1e-4:
            scaled_factor = bt.max_gross_leverage / tot_g
            tgt_arr *= scaled_factor
            ma_exec_final = {m: float(tgt_arr[idx]) for idx, m in enumerate(active_mkts)}
            for bm in list(new_buckets.keys()):
                new_buckets[bm] = {s: v * scaled_factor for s, v in new_buckets[bm].items()}
            if stk_exec_dict:
                # Recompute stock friction on post-scale delta ratio so charged cost matches final traded volume
                pre_delta = sum(abs(stk_exec_dict.get(s, 0.0) - curr_stk_dict.get(s, 0.0)) for s in set(stk_exec_dict) | set(curr_stk_dict))
                post_delta = float(np.sum(np.abs(tgt_arr[n_ma:] - curr_arr[n_ma:])))
                if pre_delta > 1e-8:
                    stk_fric_bps_adj *= (post_delta / pre_delta)

        exec_stk_notional = float(np.sum(np.abs(tgt_arr[n_ma:] - curr_arr[n_ma:]))) * equity_now
        vols_dict_m = _get_ma_vols(exec_date)
        _, ma_fric_bps = bt.calculate_execution_frictions(curr_ma_dict, ma_exec_final, equity_now, vols_dict_m)
        tot_turn = 0.5 * float(np.sum(np.abs(tgt_arr - curr_arr)))
        cap_info = {
            "req_stk_notional": req_stk_notional,
            "exec_stk_notional": exec_stk_notional,
            "unfilled_stk_notional": max(0.0, req_stk_notional - exec_stk_notional),
            "gross_scaled": scaled_factor < 1.0 - 1e-6,
            "hurdle_skipped": hurdle_skipped_cnt,
        }
        return tgt_arr, new_buckets, tot_turn, float(ma_fric_bps) + stk_fric_bps_adj, float(ma_fric_bps), stk_fric_bps_adj, cap_info

    all_assets_dummy = active_mkts + [f"STK:{s}" for s in stock_syms]
    current_equity = bt.initial_capital
    gross_equity = bt.initial_capital
    peak_equity = bt.initial_capital
    current_holdings_arr = np.zeros(len(all_assets_dummy), dtype=np.float64)
    stk_buckets: Dict[str, Dict[str, float]] = {}
    bt._rolling_drawdown_state = 0.0
    already_delist_settled: Set[int] = set()

    # Pending queue stores SIGNAL INTENT (never precomputed pend_bps!)
    pending_queue: List[Dict[str, Any]] = []
    last_rebalance_bar = -999
    last_crisis_rotation_bar = -999
    active_fx_hedge_ratio = 0.0
    eff_borrow_spread_bps = min(bt.borrow_spread_bps, 25.0) if bt.execution_vehicle_mode == "futures_repo" else bt.borrow_spread_bps

    daily_net_equities = [bt.initial_capital]
    daily_gross_equities = [bt.initial_capital]
    daily_net_returns: List[float] = []
    daily_gross_returns: List[float] = []
    turnover_records: List[float] = []
    friction_records: List[float] = []
    friction_bps_records: List[float] = []
    financing_bps_records: List[float] = []
    rebalance_log: List[Dict[str, Any]] = []
    delist_events: List[Dict[str, Any]] = []
    daily_targets_saved: Dict[str, Dict[str, float]] = {}

    # KRW PnL attribution accumulators (Exp A)
    pnl_attr_krw = {
        "ma_price_fx_krw": 0.0,
        "stock_price_fx_krw": 0.0,
        "fx_hedge_krw": 0.0,
        "cash_interest_krw": 0.0,
        "borrow_cost_krw": 0.0,
        "friction_krw": 0.0,
        "delisting_loss_krw": 0.0,
    }
    cap_stats = {
        "req_stk_notional_krw": 0.0,
        "exec_stk_notional_krw": 0.0,
        "unfilled_stk_notional_krw": 0.0,
        "capped_rebalances": 0,
        "hurdle_skipped_entries": 0,
        "etf_shortfall_sum": 0.0,
        "post_end_unfilled_orders": 0,
    }
    tot_ma_fric_bps = 0.0
    tot_stk_fric_bps = 0.0
    avg_subst_weight_sum = 0.0
    n_subst_bars = 0
    held_sym_counts: Dict[str, int] = {}

    bt._inside_simulation = True
    try:
      for i in range(1, n_bars):
        cur_date = dates[i]
        peak_equity = max(peak_equity, current_equity)
        bt._rolling_drawdown_state = max(0.0, 1.0 - (current_equity / max(1.0, peak_equity)))

        us3m_prev_dec = bt.risk_free_rate
        if bt.enable_dynamic_rf and us3m_arr is not None and i > 0:
            v_rf = float(us3m_arr[i - 1])
            if math.isfinite(v_rf) and v_rf >= 0.0:
                us3m_prev_dec = float(np.clip(v_rf / 100.0, 0.0, 0.15))
        rf_daily_bar = (us3m_prev_dec / 252.0) if bt.enable_dynamic_rf else (bt.risk_free_rate / 252.0)

        # 1) Settle one-time delisting losses BEFORE evaluating day's return
        delist_drag, d_evs = apply_delisting_settlements(
            i, current_holdings_arr, n_ma, delist_bar_by_idx, already_delist_settled, stk_buckets, stock_syms,
        )
        if d_evs:
            delist_events.extend(d_evs)

        # 2) Execute matured pending orders ON execution bar with execution-day re-pricing & cap checks
        turnover_today = 0.0
        friction_currency_today = 0.0
        friction_bps_today = 0.0
        while pending_queue and pending_queue[0]["exec_bar"] <= i:
            item = pending_queue.pop(0)
            active_fx_hedge_ratio = float(item["next_hedge"])
            tgt_arr, new_bkts, turn_u, bps_u, ma_bps, stk_bps, c_info = _execute_on_fill_bar(
                cur_date, i, bool(item["is_crisis"]), item["w_ma_intent"],
                item["tgt_stk_by_bucket"], item["tgt_stk_all"], item["alphas_sig"],
                current_holdings_arr, current_equity,
            )
            current_holdings_arr = tgt_arr
            stk_buckets = {bm: dict(bd) for bm, bd in new_bkts.items()}
            turnover_today += turn_u
            friction_bps_today += bps_u
            friction_currency_today += (bps_u / 10_000.0) * current_equity
            tot_ma_fric_bps += ma_bps
            tot_stk_fric_bps += stk_bps
            cap_stats["req_stk_notional_krw"] += c_info["req_stk_notional"]
            cap_stats["exec_stk_notional_krw"] += c_info["exec_stk_notional"]
            cap_stats["unfilled_stk_notional_krw"] += c_info["unfilled_stk_notional"]
            if c_info["unfilled_stk_notional"] > 1.0 or c_info["gross_scaled"]:
                cap_stats["capped_rebalances"] += 1
            cap_stats["hurdle_skipped_entries"] += int(c_info["hurdle_skipped"])
            for j in range(n_stk):
                if abs(current_holdings_arr[n_ma + j]) > 1e-6:
                    held_sym_counts[stock_syms[j]] = held_sym_counts.get(stock_syms[j], 0) + 1
            rebalance_log.append({
                "signal_date": item["signal_date"],
                "tradable_date": dates[min(n_bars - 1, item["exec_bar"])].strftime("%Y-%m-%d"),
                "fill_date": cur_date.strftime("%Y-%m-%d"),
                "return_start_date": cur_date.strftime("%Y-%m-%d"),
                "bar_index": i,
                "regime": item["regime"],
                "is_crisis": bool(item["is_crisis"]),
                "turnover": round(turn_u, 4),
                "friction_bps": round(bps_u, 2),
                "ma_friction_bps": round(ma_bps, 2),
                "stock_friction_bps": round(stk_bps, 2),
                "stock_weight_sum": round(float(np.sum(np.abs(current_holdings_arr[n_ma:]))), 4),
            })
            if capture_daily_targets:
                d_tgt: Dict[str, float] = {}
                for idx, m in enumerate(active_mkts):
                    if abs(current_holdings_arr[idx]) > 1e-6:
                        d_tgt[m] = round(float(current_holdings_arr[idx]), 6)
                for j in range(n_stk):
                    if abs(current_holdings_arr[n_ma + j]) > 1e-6:
                        d_tgt[stock_syms[j]] = round(float(current_holdings_arr[n_ma + j]), 6)
                daily_targets_saved[cur_date.strftime("%Y-%m-%d")] = d_tgt

        is_rebalance_bar = (last_rebalance_bar < 0 and i >= 20 + bt.rebalance_offset) or (
            last_rebalance_bar >= 0 and (i - last_rebalance_bar >= cohort_step)
        )

        def _virtual_ma_holdings() -> Dict[str, float]:
            vw = {m: float(current_holdings_arr[idx]) for idx, m in enumerate(active_mkts)}
            for bm, bdict in stk_buckets.items():
                if bm in vw:
                    vw[bm] += sum(bdict.values())
            return vw

        if is_rebalance_bar:
            regime, is_crisis, macro_state = bt.classify_2d_regime(cur_date)
            if not is_crisis and i > 260 and loc_mat_sim is not None:
                above_cnt = 0
                started_cnt = 0
                for ci in col_indices:
                    if ci >= 0:
                        arr_l = loc_mat_sim[:i, ci]
                        lp_v = arr_l[~np.isnan(arr_l)]
                        if len(lp_v) >= 25:
                            started_cnt += 1
                            if float(lp_v[-1]) > float(np.mean(lp_v[-min(len(lp_v), 200):])):
                                above_cnt += 1
                if started_cnt > 0:
                    g_breadth = above_cnt / started_cnt
                    if g_breadth < 0.24:
                        regime = "BEAR_HIGH_VOL"
                    elif g_breadth >= 0.62 and regime == "SIDEWAYS_LOW_VOL" and float(macro_state.get("vix", 18.0)) < 22.0:
                        regime = "BULL_LOW_VOL"
            alphas = bt.compute_multi_factor_alpha(cur_date, regime)
            v_curr_ma = _virtual_ma_holdings()
            raw_target, w_ma_exec, _, _ = bt.allocate_portfolio(
                date=cur_date, regime=regime, is_crisis=is_crisis,
                current_weights=v_curr_ma, alphas=alphas,
                portfolio_value=current_equity, cohort_blend_fn=_cohort_blend,
            )
            if cfg.no_delay_risk_only and not legacy_w3_cohort:
                curr_eq_s = sum(float(v) for k, v in v_curr_ma.items() if bt._is_multi_asset_equity_like(k) and v > 0)
                tgt_eq_s = sum(float(v) for k, v in raw_target.items() if bt._is_multi_asset_equity_like(k) and v > 0)
                if tgt_eq_s < curr_eq_s - 0.02:
                    for m in active_mkts:
                        if bt._is_multi_asset_equity_like(m) and raw_target.get(m, 0.0) < v_curr_ma.get(m, 0.0) - 1e-6:
                            w_ma_exec[m] = round(float(raw_target.get(m, 0.0)), 4)

            next_hedge = float(bt._last_quadrant_telemetry.get("fx_hedge_ratio", 0.0))
            w_ma_int, tgt_bkts, tgt_all, sf = _compute_signal_targets(cur_date, i, regime, is_crisis, w_ma_exec)
            cap_stats["etf_shortfall_sum"] += sf
            alphas_stk_sig = (
                alpha_resolver.get(cur_date, regime)
                if (cfg.enable_net_gain_replacement_hurdle and alpha_resolver is not None and not is_crisis and cfg.substitution_fraction > 1e-6)
                else {}
            )
            pending_queue.append({
                "signal_date": cur_date.strftime("%Y-%m-%d"),
                "exec_bar": i + int(cfg.execution_lag) + int(cfg.extra_exec_lag_bars),
                "regime": regime,
                "is_crisis": is_crisis,
                "w_ma_intent": w_ma_int,
                "tgt_stk_by_bucket": tgt_bkts,
                "tgt_stk_all": tgt_all,
                "alphas_sig": alphas_stk_sig,
                "next_hedge": next_hedge,
            })
            last_rebalance_bar = i
        elif float(np.sum(current_holdings_arr)) > 0.05:
            _, is_crisis_now, _ = bt.classify_2d_regime(cur_date)
            if is_crisis_now:
                v_curr_ma = _virtual_ma_holdings()
                eq_w_curr = sum(v_curr_ma.get(m, 0.0) for m in active_mkts if bt._is_multi_asset_equity_like(m))
                if eq_w_curr > 0.08 and (i - last_crisis_rotation_bar >= 5):
                    alphas_c = bt.compute_multi_factor_alpha(cur_date, "CRISIS")
                    _, exec_c, _, _ = bt.allocate_portfolio(
                        date=cur_date, regime="CRISIS", is_crisis=True,
                        current_weights=v_curr_ma, alphas=alphas_c, portfolio_value=current_equity,
                    )
                    for c_idx in range(n_cohorts):
                        cohort_targets[c_idx] = dict(exec_c)
                        cohort_hedges[c_idx] = 0.0
                    smoothed_target = dict(exec_c)
                    # Crisis overrides any unexecuted risk-increasing pending orders (P1-2)
                    pending_queue.clear()
                    pending_queue.append({
                        "signal_date": cur_date.strftime("%Y-%m-%d"),
                        "exec_bar": i + int(cfg.execution_lag) + int(cfg.extra_exec_lag_bars),
                        "regime": "CRISIS",
                        "is_crisis": True,
                        "w_ma_intent": dict(exec_c),
                        "tgt_stk_by_bucket": {},
                        "tgt_stk_all": {},
                        "alphas_sig": {},
                        "next_hedge": 0.0,
                    })
                    last_crisis_rotation_bar = i
                    last_rebalance_bar = i

        avg_subst_weight_sum += float(np.sum(np.abs(current_holdings_arr[n_ma:])))
        n_subst_bars += 1

        # 3) Evaluate today's returns across ONE unified vector + KRW PnL attribution
        eq_open = current_equity
        row_r = all_rets[i]
        ma_ret_day = float(np.dot(current_holdings_arr[:n_ma], row_r[:n_ma]))
        stk_ret_day = float(np.dot(current_holdings_arr[n_ma:], row_r[n_ma:])) if n_stk > 0 else 0.0
        gross_day_ret = ma_ret_day + stk_ret_day + delist_drag

        fx_hedge_net = 0.0
        if bt.enable_dynamic_fx_hedge and active_fx_hedge_ratio > 1e-4:
            row_fx_r = all_fx_rets[i]
            hedged_foreign_w = float(np.sum(current_holdings_arr[all_is_foreign])) * active_fx_hedge_ratio
            fx_pnl = -active_fx_hedge_ratio * float(np.dot(current_holdings_arr[all_is_foreign], row_fx_r[all_is_foreign]))
            swap_drag_annual = max(0.0, us3m_prev_dec - 0.025) + (bt.fx_hedge_cost_bps_annual / 10_000.0)
            fx_hedge_net = fx_pnl - hedged_foreign_w * (swap_drag_annual / 252.0)
            gross_day_ret += fx_hedge_net

        long_w = float(np.sum(np.maximum(0.0, current_holdings_arr)))
        short_w = float(np.sum(np.maximum(0.0, -current_holdings_arr)))
        gross_w_now = long_w + short_w
        cash_w = max(0.0, 1.0 - gross_w_now)
        debt_w = max(0.0, long_w - 1.0)
        cash_day_ret = cash_w * rf_daily_bar
        gross_day_ret += cash_day_ret

        borrow_cost_drag = (
            debt_w * ((us3m_prev_dec + (eff_borrow_spread_bps / 10_000.0)) / 252.0)
            + short_w * ((bt.short_borrow_bps / 10_000.0) / 252.0)
        )
        financing_bps_today = borrow_cost_drag * 10_000.0
        friction_drag = (friction_currency_today / max(1.0, eq_open)) if eq_open > 0 else 0.0
        net_day_ret = gross_day_ret - friction_drag - borrow_cost_drag

        pnl_attr_krw["ma_price_fx_krw"] += eq_open * ma_ret_day
        pnl_attr_krw["stock_price_fx_krw"] += eq_open * stk_ret_day
        pnl_attr_krw["fx_hedge_krw"] += eq_open * fx_hedge_net
        pnl_attr_krw["cash_interest_krw"] += eq_open * cash_day_ret
        pnl_attr_krw["borrow_cost_krw"] -= eq_open * borrow_cost_drag
        pnl_attr_krw["friction_krw"] -= friction_currency_today
        pnl_attr_krw["delisting_loss_krw"] += eq_open * delist_drag

        gross_equity *= (1.0 + gross_day_ret)
        current_equity *= (1.0 + net_day_ret)
        daily_net_equities.append(current_equity)
        daily_gross_equities.append(gross_equity)
        daily_net_returns.append(net_day_ret)
        daily_gross_returns.append(gross_day_ret)
        turnover_records.append(turnover_today)
        friction_records.append(friction_currency_today)
        friction_bps_records.append(friction_bps_today)
        financing_bps_records.append(financing_bps_today)

        if np.any(np.abs(current_holdings_arr) > 0.0):
            drifted_vals = current_holdings_arr * (1.0 + row_r)
            if debt_w > 0.0 or short_w > 0.0:
                inv_tot = 1.0 / max(1e-6, 1.0 + net_day_ret)
            else:
                tot_drifted = float(np.sum(drifted_vals)) + cash_w * (1.0 + rf_daily_bar)
                inv_tot = (1.0 / tot_drifted) if tot_drifted > 0 else 1.0
            current_holdings_arr = drifted_vals * inv_tot
            if stk_buckets:
                for bm, bd in list(stk_buckets.items()):
                    for sym, sw in list(bd.items()):
                        s_idx = sym_to_idx.get(sym)
                        if s_idx is not None:
                            bd[sym] = sw * (1.0 + float(row_r[n_ma + s_idx])) * inv_tot
    finally:
        bt._inside_simulation = False

    # Post-end-date pending orders stay UNFILLED (zero turnover, zero cost)
    cap_stats["post_end_unfilled_orders"] = len(pending_queue)

    equity_series = pd.Series(daily_net_equities, index=dates)
    gross_equity_series = pd.Series(daily_gross_equities, index=dates)
    net_ret_series = pd.Series(daily_net_returns, index=dates[1:])
    gross_ret_series = pd.Series(daily_gross_returns, index=dates[1:])
    turnover_series = pd.Series(turnover_records, index=dates[1:])
    friction_series = pd.Series(friction_records, index=dates[1:])
    friction_bps_series = pd.Series(friction_bps_records, index=dates[1:])
    metrics = bt._compute_performance_metrics(
        equity_curve=equity_series, gross_equity_curve=gross_equity_series,
        net_returns=net_ret_series, gross_returns=gross_ret_series,
        turnover_series=turnover_series, friction_bps_series=friction_bps_series,
    )
    metrics["total_financing_bps"] = round(float(sum(financing_bps_records)), 1)
    res = BacktestSimulationResult(
        equity_curve=equity_series, daily_returns=net_ret_series, gross_returns=gross_ret_series,
        gross_equity_curve=gross_equity_series, turnover_series=turnover_series,
        friction_series=friction_series, friction_bps_series=friction_bps_series,
        rebalance_records=rebalance_log, market_returns=bt._return_matrix, metrics=metrics,
    )
    req_n = cap_stats["req_stk_notional_krw"]
    exec_n = cap_stats["exec_stk_notional_krw"]
    telemetry = {
        "config": cfg.to_dict(),
        "config_hash": cfg.config_hash(),
        "ma_friction_bps": round(tot_ma_fric_bps, 2),
        "stock_friction_bps": round(tot_stk_fric_bps, 2),
        "avg_stock_weight_sum": round(avg_subst_weight_sum / max(1, n_subst_bars), 4),
        "pnl_attribution_krw": {k: round(v, 2) for k, v in pnl_attr_krw.items()},
        "pnl_attribution_check_diff_krw": round((current_equity - bt.initial_capital) - sum(pnl_attr_krw.values()), 2),
        "delisting_events_count": len(delist_events),
        "delisting_events": delist_events[:20],
        "capacity": {
            **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in cap_stats.items()},
            "stock_fill_rate": round(exec_n / req_n, 4) if req_n > 1.0 else None,
        },
        "held_sym_counts": held_sym_counts,
        "daily_targets_saved": daily_targets_saved if capture_daily_targets else None,
    }
    return res, telemetry


def find_first_diverging_date(
    res_a: BacktestSimulationResult,
    res_b: BacktestSimulationResult,
    tol: float = 1e-8,
) -> Dict[str, Any]:
    """Pinpoints exact first diverging date between two return series (e.g. W3 vs W5)."""
    idx = res_a.daily_returns.index.intersection(res_b.daily_returns.index)
    ra = res_a.daily_returns.reindex(idx)
    rb = res_b.daily_returns.reindex(idx)
    diff = (ra - rb).abs()
    bad = diff[diff > tol]
    if bad.empty:
        return {"identical": True, "first_date": None, "max_abs_daily_diff": float(diff.max()) if len(diff) else 0.0}
    first_dt = bad.index[0]
    return {
        "identical": False,
        "first_date": first_dt.strftime("%Y-%m-%d"),
        "ret_a_on_first": round(float(ra.loc[first_dt]) * 100.0, 6),
        "ret_b_on_first": round(float(rb.loc[first_dt]) * 100.0, 6),
        "diff_bps_on_first": round(float((ra.loc[first_dt] - rb.loc[first_dt]) * 10_000.0), 4),
        "max_abs_daily_diff_bps": round(float(diff.max() * 10_000.0), 4),
    }


def make_experiment_configs() -> List[ExperimentConfig]:
    """Standard pre-specified Experiment A (2x2), B, and C configurations."""
    return [
        ExperimentConfig(candidate_id="EXP_A_00_BASE"),
        ExperimentConfig(candidate_id="EXP_A_10_NODELAY_0", no_delay_risk_only=True),
        ExperimentConfig(
            candidate_id="EXP_A_01_DELAY_50",
            substitution_fraction=0.50,
            eligible_buckets=CORE_5_AND_SECTORS,
            pruning_schedule_id="WF_EXPANDING_PURGE20",
            no_delay_risk_only=False,
        ),
        ExperimentConfig(
            candidate_id="EXP_A_11_NODELAY_50",
            substitution_fraction=0.50,
            eligible_buckets=CORE_5_AND_SECTORS,
            pruning_schedule_id="WF_EXPANDING_PURGE20",
            no_delay_risk_only=True,
        ),
        ExperimentConfig(
            candidate_id="EXP_B_NET_GAIN_HURDLE",
            substitution_fraction=0.50,
            eligible_buckets=CORE_5_AND_SECTORS,
            pruning_schedule_id="WF_EXPANDING_PURGE20",
            no_delay_risk_only=True,
            enable_net_gain_replacement_hurdle=True,
            replacement_horizon_days=24,
        ),
        ExperimentConfig(
            candidate_id="EXP_C_NO_REDISTRIB_INCOMPLETE",
            substitution_fraction=0.50,
            eligible_buckets=CORE_5_AND_SECTORS,
            pruning_schedule_id="WF_EXPANDING_PURGE20",
            no_delay_risk_only=True,
            drop_incomplete_without_redistribute=True,
            min_ticker_history_bars=252,
        ),
    ]
