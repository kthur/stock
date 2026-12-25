"""Unified single-ledger engine (V2 exact reproduction + V3 P0-2/P0-3 fixes & P1 E1-E7 hooks)."""
from __future__ import annotations

import math
from pathlib import Path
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
from src.backtest.corporate_actions import resolve_delisting_settlement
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
    *,
    use_raw_observations: bool = False,
    use_unified_delisting: bool = False,
) -> Dict[str, Any]:
    """
    Builds strictly causal stock return arrays distinguishing ACTIVE, PRE_IPO, DELISTED,
    MISSING_BAR, and HOLIDAY statuses — plus open/close gap decomposition and unified
    delisting settlement metadata.
    When `use_raw_observations=False` and `use_unified_delisting=False`, preserves exact V2 behavior.
    """
    syms = list(panel.symbols)
    n_dates = len(ma_dates)
    n_stk = len(syms)
    rets_mat = np.zeros((n_dates, n_stk), dtype=np.float64)
    loc_rets_mat = np.zeros((n_dates, n_stk), dtype=np.float64)
    gap_rets_mat = np.zeros((n_dates, n_stk), dtype=np.float64)
    oc_rets_mat = np.zeros((n_dates, n_stk), dtype=np.float64)
    has_open_mat = np.zeros((n_dates, n_stk), dtype=bool)
    fx_rets_mat = np.zeros((n_dates, n_stk), dtype=np.float64)
    # 0=ACTIVE (raw positive close), 1=PRE_IPO, 2=DELISTED, 3=MISSING_BAR, 4=HOLIDAY_NO_CLOSE
    status_mat = np.full((n_dates, n_stk), 3, dtype=np.int8)
    delist_bar_by_idx: Dict[int, Tuple[int, float, str]] = {}  # col_idx -> (ma_bar_idx, mult, settlement_status)
    history_bars_mat = np.zeros((n_dates, n_stk), dtype=np.int32)
    is_foreign = np.array([panel.get_symbol_currency(s) != base_currency for s in syms], dtype=bool)
    fx_missing_events: Dict[str, int] = {}

    raw_fx_df = panel.get_fx_rate_matrix(base_currency=base_currency) if panel.fx_matrix is not None else None
    fx_rets_all = pd.DataFrame(0.0, index=panel.dates, columns=syms)
    if raw_fx_df is not None and not raw_fx_df.empty:
        # Strictly causal ffill only (no bfill); first missing period recorded explicitly
        fx_rets_all = raw_fx_df.ffill().pct_change(1).replace([np.inf, -np.inf], np.nan)
        for s in syms:
            ccy_s = panel.get_symbol_currency(s)
            if ccy_s != base_currency and s in raw_fx_df.columns:
                n_miss = int(raw_fx_df[s].isna().sum())
                if n_miss > 0:
                    fx_missing_events[ccy_s] = max(fx_missing_events.get(ccy_s, 0), n_miss)

    close_df_ff = panel.get_close_matrix()
    for j, sym in enumerate(syms):
        meta = panel.delisting_registry.get(sym)
        pt_df = panel.price_tensor.get(sym)
        if use_raw_observations:
            if pt_df is None or pt_df.empty or "close" not in pt_df.columns:
                continue
            raw_c = pd.to_numeric(pt_df["close"], errors="coerce")
            raw_c_aligned = raw_c.reindex(ma_dates)
            raw_valid = (raw_c_aligned.notna() & (raw_c_aligned > 0.0)).to_numpy(dtype=bool)
            # Mark price uses strictly causal forward fill of observed closes only (never bfill!)
            c_mark = raw_c_aligned.where(raw_c_aligned > 0.0, np.nan).ffill()
            valid_arr = raw_valid
            c_ffill = c_mark
            if "open" in pt_df.columns:
                raw_o = pd.to_numeric(pt_df["open"], errors="coerce").reindex(ma_dates)
                o_valid = (raw_o.notna() & (raw_o > 0.0) & raw_valid).to_numpy(dtype=bool)
                prev_c = c_mark.shift(1)
                gap_s = ((raw_o / prev_c) - 1.0).replace([np.inf, -np.inf], np.nan)
                oc_s = ((raw_c_aligned / raw_o) - 1.0).replace([np.inf, -np.inf], np.nan)
                has_open_mat[:, j] = o_valid & prev_c.notna().to_numpy(dtype=bool) & (prev_c.to_numpy(dtype=np.float64) > 0.0)
                gap_rets_mat[:, j] = np.where(has_open_mat[:, j], np.nan_to_num(gap_s.to_numpy(dtype=np.float64), nan=0.0), 0.0)
                oc_rets_mat[:, j] = np.where(has_open_mat[:, j], np.nan_to_num(oc_s.to_numpy(dtype=np.float64), nan=0.0), 0.0)
        else:
            if sym not in close_df_ff.columns:
                continue
            c_ser = pd.to_numeric(close_df_ff[sym], errors="coerce")
            c_aligned = c_ser.reindex(ma_dates)
            valid_mask = c_aligned.notna() & (c_aligned > 0.0)
            c_ffill = c_aligned.ffill()
            valid_arr = valid_mask.to_numpy(dtype=bool)

        loc_r = c_ffill.pct_change(1).replace([np.inf, -np.inf], np.nan)
        fx_ser = fx_rets_all[sym].reindex(ma_dates) if sym in fx_rets_all.columns else pd.Series(0.0, index=ma_dates)
        fx_r_arr = fx_ser.fillna(0.0).to_numpy(dtype=np.float64)
        loc_r_arr = np.where(valid_arr, np.nan_to_num(loc_r.to_numpy(dtype=np.float64), nan=0.0), 0.0)

        # In V3 raw mode, held foreign positions continue marking FX changes even on market holidays!
        fx_eff = fx_r_arr if use_raw_observations else np.where(valid_arr, fx_r_arr, 0.0)
        comb_r = (1.0 + loc_r_arr) * (1.0 + fx_eff) - 1.0

        # Cumulative strictly-prior valid observations (RAW positive closes in V3 mode!)
        cum_hist = np.cumsum(valid_arr.astype(np.int32))
        history_bars_mat[:, j] = np.concatenate(([0], cum_hist[:-1]))

        list_ts = pd.Timestamp(meta.listing_date) if (meta is not None and meta.listing_date is not None) else None
        delist_ts = pd.Timestamp(meta.delisting_date) if (meta is not None and meta.delisting_date is not None) else None

        for i in range(n_dates):
            dt = ma_dates[i]
            if list_ts is not None and dt < list_ts:
                status_mat[i, j] = 1  # PRE_IPO
                comb_r[i] = 0.0
                loc_r_arr[i] = 0.0
                fx_eff[i] = 0.0
                has_open_mat[i, j] = False
                gap_rets_mat[i, j] = 0.0
                oc_rets_mat[i, j] = 0.0
            elif delist_ts is not None and dt >= delist_ts:
                status_mat[i, j] = 2  # DELISTED
                comb_r[i] = 0.0
                loc_r_arr[i] = 0.0
                fx_eff[i] = 0.0
                has_open_mat[i, j] = False
                gap_rets_mat[i, j] = 0.0
                oc_rets_mat[i, j] = 0.0
            elif not valid_arr[i]:
                # Holiday (no bar in panel) vs missing bar / halt
                status_mat[i, j] = 4 if dt not in panel.dates else 3
                loc_r_arr[i] = 0.0
                if use_raw_observations:
                    comb_r[i] = fx_r_arr[i] if is_foreign[j] else 0.0
                else:
                    comb_r[i] = 0.0
                    fx_eff[i] = 0.0
                has_open_mat[i, j] = False
                gap_rets_mat[i, j] = 0.0
                oc_rets_mat[i, j] = 0.0
            else:
                status_mat[i, j] = 0  # ACTIVE

        if delist_ts is not None:
            pos_d = int(np.searchsorted(ma_dates, delist_ts, side="left"))
            if 0 <= pos_d < n_dates:
                if use_unified_delisting:
                    prior_dt = ma_dates[max(0, pos_d - 1)]
                    d_info = resolve_delisting_settlement(sym, meta, panel, prior_dt)
                    delist_bar_by_idx[j] = (pos_d, float(d_info["multiplier"]), str(d_info["settlement_status"]))
                else:
                    rec_rate = float(getattr(meta, "recovery_rate", 0.0) if meta is not None else 0.0)
                    rec_rate = max(0.0, min(1.0, rec_rate))
                    delist_bar_by_idx[j] = (pos_d, rec_rate, "IMMEDIATE_CASH")

        rets_mat[:, j] = comb_r
        loc_rets_mat[:, j] = loc_r_arr
        fx_rets_mat[:, j] = fx_eff if use_raw_observations else np.where(status_mat[:, j] == 0, fx_r_arr, 0.0)

    return {
        "symbols": syms,
        "rets_mat": rets_mat,
        "loc_rets_mat": loc_rets_mat,
        "gap_rets_mat": gap_rets_mat,
        "oc_rets_mat": oc_rets_mat,
        "has_open_mat": has_open_mat,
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
    delist_bar_by_idx: Dict[int, Tuple[Any, ...]],
    already_settled: Set[int],
    stk_buckets: Dict[str, Dict[str, float]],
    stock_syms: List[str],
) -> Tuple[float, List[Dict[str, Any]]]:
    """Applies one-time terminal delisting settlement on bar_idx (supports 2-tuple or 3-tuple values)."""
    total_drag = 0.0
    events: List[Dict[str, Any]] = []
    for col_j, d_tuple in delist_bar_by_idx.items():
        d_bar = int(d_tuple[0])
        rec_rate = float(d_tuple[1])
        s_status = str(d_tuple[2]) if len(d_tuple) >= 3 else "IMMEDIATE_CASH"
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
                "settlement_status": s_status,
                "terminal_pnl_frac": round(loss_drag, 6),
            })
    return total_drag, events


def build_ma_open_gap_arrays(
    pipe_ma: HistoricalDataPipeline,
    active_mkts: List[str],
    ma_dates: pd.DatetimeIndex,
    loc_mat_sim: Optional[np.ndarray],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Extracts causal local open->close and prev_close->open gap returns for multi-asset panels."""
    n_dates = len(ma_dates)
    n_ma = len(active_mkts)
    gap_mat = np.zeros((n_dates, n_ma), dtype=np.float64)
    oc_mat = np.zeros((n_dates, n_ma), dtype=np.float64)
    has_open = np.zeros((n_dates, n_ma), dtype=bool)
    cache_dir = getattr(pipe_ma, "cache_dir", None)
    if cache_dir is None:
        return gap_mat, oc_mat, has_open
    cache_path = Path(cache_dir)
    for j, m in enumerate(active_mkts):
        p_file = cache_path / f"{m.lower()}_panel.parquet"
        if not p_file.is_file():
            continue
        try:
            df = pd.read_parquet(p_file)
            if "open" not in df.columns or "close" not in df.columns:
                continue
            if not isinstance(df.index, pd.DatetimeIndex):
                if "date" in df.columns:
                    df = df.set_index(pd.to_datetime(df["date"]))
                else:
                    continue
            o_s = pd.to_numeric(df["open"], errors="coerce").reindex(ma_dates)
            c_s = pd.to_numeric(df["close"], errors="coerce").reindex(ma_dates)
            c_mark = c_s.where(c_s > 0.0, np.nan).ffill()
            prev_c = c_mark.shift(1)
            ok = (o_s.notna() & (o_s > 0.0) & c_s.notna() & (c_s > 0.0) & prev_c.notna() & (prev_c > 0.0)).to_numpy(dtype=bool)
            if ok.any():
                g_arr = ((o_s / prev_c) - 1.0).replace([np.inf, -np.inf], np.nan).to_numpy(dtype=np.float64)
                oc_arr = ((c_s / o_s) - 1.0).replace([np.inf, -np.inf], np.nan).to_numpy(dtype=np.float64)
                ok = ok & np.isfinite(g_arr) & np.isfinite(oc_arr) & (np.abs(g_arr) < 0.50) & (np.abs(oc_arr) < 0.50)
                has_open[:, j] = ok
                gap_mat[:, j] = np.where(ok, np.nan_to_num(g_arr, nan=0.0), 0.0)
                oc_mat[:, j] = np.where(ok, np.nan_to_num(oc_arr, nan=0.0), 0.0)
        except Exception:
            continue
    _ = loc_mat_sim
    return gap_mat, oc_mat, has_open


def build_causal_wf_pruning_schedule_purged20(
    panel: MultiStockPanel,
    rebal_dates: List[pd.Timestamp],
    factor_cache: Dict[str, pd.DataFrame],
    eval_calendar: Optional[pd.DatetimeIndex] = None,
) -> Dict[str, Any]:
    """Exact 20-trading-day purge before each evaluation year's FIRST eval trading day."""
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
        c_key = f"{dt.strftime('%Y-%m-%d')}_None_RAW"
        legacy_key = f"{dt.strftime('%Y-%m-%d')}_None"
        if c_key not in factor_cache:
            if legacy_key in factor_cache:
                factor_cache[c_key] = factor_cache[legacy_key]
            else:
                active_syms = panel.get_active_symbols(dt)
                if not active_syms:
                    continue
                df_comp = compute_cross_sectional_factor_scores(
                    panel, dt, symbols=active_syms, target_horizon=None, horizon_weights=None
                )
                factor_cache[c_key] = df_comp
                factor_cache[legacy_key] = df_comp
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
    weight_scheme: str = "POW15",  # POW15 | LINEAR | EQUAL
    tradable_syms: Optional[Set[str]] = None,
) -> Tuple[Dict[str, float], float]:
    """Allocates `target_slice_w` inside `bucket` with optional E4 weighting schemes."""
    if target_slice_w <= 1e-6:
        return {}, 0.0
    all_syms = [
        s for s in compute_bucket_active_symbols(panel, bucket, date)
        if s in alpha_scores and (tradable_syms is None or s in tradable_syms)
    ]
    if len(all_syms) < 2:
        return {}, target_slice_w

    ranked = sorted(all_syms, key=lambda s: float(alpha_scores.get(s, 0.5)), reverse=True)
    top_n = max(2, min(6, len(ranked) // 2 + (1 if len(ranked) >= 3 else 0)))
    chosen = ranked[:min(len(ranked), top_n)]
    scores_pos = [max(0.05, float(alpha_scores[s]) - 0.35) for s in chosen]
    ws_u = str(weight_scheme or "POW15").upper()
    if ws_u == "EQUAL":
        raw_w = [1.0 for _ in chosen]
    elif ws_u == "LINEAR":
        raw_w = [sp / max(0.12, float(stock_vol_map.get(s, 0.25))) for s, sp in zip(chosen, scores_pos)]
    else:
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


def _resolve_eligible_buckets(cfg: ExperimentConfig) -> Tuple[str, ...]:
    m = str(cfg.e1_bucket_mode or "BOTH").upper()
    if m == "NONE":
        return ()
    if m == "CORE_5":
        return CORE_5
    if m == "SECTORS_6":
        return tuple(SECTOR_BUCKET_RULES.keys())
    return cfg.eligible_buckets


# Declarative risk-down mode table (V9 §3.4): single source of truth replacing scattered mode sets.
# Maps mode -> (b1_action, b1_require_same, b2_action); actions in {"immediate", "confirm", "off"}.
RD_MODE_TABLE: Dict[str, Tuple[str, bool, str]] = {
    "both": ("immediate", False, "immediate"),
    "drop_branch1": ("off", False, "immediate"),
    "drop_branch2": ("immediate", False, "off"),
    "none": ("off", False, "off"),
    "confirm_2": ("confirm", False, "confirm"),
    "confirm_b1": ("confirm", False, "immediate"),
    "confirm_b1_same": ("confirm", True, "immediate"),
    "confirm_same": ("confirm", True, "confirm"),
}


def apply_b1_defer_cap_eq_weights(
    w_ma_exec: Dict[str, float],
    equity_keys: List[str],
    curr_eq_s: float,
    *,
    rounding: str = "legacy",
) -> Tuple[Dict[str, float], bool]:
    """Caps positive equity-like weights so total equity never exceeds `curr_eq_s` (V10 §4.4, V11 §5.2).

    With `rounding="largest_remainder_1bp"`, uses a sum-preserving floor-1bp budget
    `floor(max(0, curr_eq_s) * 10_000)` and caps every individual key at its pre-cap
    floor-1bp weight so branch-2 / crisis cuts are never undone by rounding.
    """
    out = dict(w_ma_exec)
    eq_pos = sorted(m for m in equity_keys if float(out.get(m, 0.0)) > 0.0)
    eq_exec_pre_cap = sum(float(out[m]) for m in eq_pos)
    if eq_exec_pre_cap <= curr_eq_s + 1e-6 or not eq_pos:
        return out, False
    scale_cap = max(0.0, curr_eq_s) / max(eq_exec_pre_cap, 1e-9)
    if str(rounding).strip().lower() == "largest_remainder_1bp":
        budget_bp = max(0, int(math.floor(max(0.0, curr_eq_s) * 10_000.0 + 1e-12)))
        scaled_bp = {m: float(out[m]) * scale_cap * 10_000.0 for m in eq_pos}
        max_bp = {m: max(0, int(math.floor(float(out[m]) * 10_000.0 + 1e-12))) for m in eq_pos}
        floors_bp = {m: min(max_bp[m], max(0, int(math.floor(scaled_bp[m] + 1e-12)))) for m in eq_pos}
        rem_bp = max(0, budget_bp - sum(floors_bp.values()))
        eligible_rem = [mk for mk in eq_pos if floors_bp[mk] < max_bp[mk]]
        order_rem = sorted(eligible_rem, key=lambda mk: (-(scaled_bp[mk] - floors_bp[mk]), mk))
        for mk in order_rem[:rem_bp]:
            floors_bp[mk] += 1
        for mk in eq_pos:
            out[mk] = round(floors_bp[mk] / 10_000.0, 4)
    else:
        for mk in eq_pos:
            out[mk] = round(float(out[mk]) * scale_cap, 4)
    return out, True


def _resolve_rd_mode_contract(
    rd_mode: str,
    *,
    no_delay_risk_only: bool,
    legacy_w3_cohort: bool = False,
    rd_b1_confirm_start_year: Optional[int] = None,
) -> Dict[str, Any]:
    norm = str(rd_mode or "both").strip().lower()
    if norm not in RD_MODE_TABLE:
        raise ValueError(f"Unsupported rd_mode: {rd_mode}")
    raw_b1, req_same, raw_b2 = RD_MODE_TABLE[norm]
    b1_eff = raw_b1 if no_delay_risk_only else "off"
    b2_eff = raw_b2 if (no_delay_risk_only and not legacy_w3_cohort) else "off"
    return {
        "rd_mode": norm,
        "b1_action": b1_eff,
        "b1_require_same": bool(req_same and b1_eff == "confirm"),
        "b2_action": b2_eff,
        "no_delay_risk_only": bool(no_delay_risk_only),
        "legacy_w3_cohort": bool(legacy_w3_cohort),
        "rd_b1_confirm_start_year": int(rd_b1_confirm_start_year) if rd_b1_confirm_start_year is not None else None,
        "priority_order": ["crisis_protection", "large_cut_12pct", "suppress_risk_down_bars", "mode_table"],
    }


def _fill_pnl_and_marks(
    previous: np.ndarray,
    target: np.ndarray,
    close_return: np.ndarray,
    gap: np.ndarray,
    intraday: np.ndarray,
    has_open: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray]:
    """Split retained, closed and opened lots. Realized PnL belongs to cash, never to sold lots."""
    retained = np.where(
        previous * target > 0.0,
        np.sign(previous) * np.minimum(np.abs(previous), np.abs(target)),
        0.0,
    )
    closed, opened = previous - retained, target - retained
    exit_return = np.where(has_open, gap, close_return)
    entry_return = np.where(has_open, intraday, 0.0)
    held_pnl = retained * close_return + opened * entry_return
    return held_pnl + closed * exit_return, target + held_pnl


def _pair_swaps_gated(
    targets: Dict[str, float],
    requested: Dict[str, Dict[str, float]],
    holdings: Dict[str, float],
    sources: Dict[str, Dict[str, float]],
    locked: Set[str],
    allow_swap_fn: Any,
) -> int:
    """Intra-bucket discretionary swap gate driven by caller predicate (returns True to allow swap)."""
    original = set(targets)
    count = 0
    for bucket, planned in requested.items():
        existing = sources.get(bucket, {})
        outgoing = sorted(
            (s for s in existing if s in holdings and s not in original and s not in locked),
        )
        incoming = sorted(
            (s for s in planned if s in original and s not in holdings),
        )
        for new, old in zip(incoming, outgoing):
            if allow_swap_fn(bucket, old, new):
                continue
            keep = min(planned[new], existing[old], holdings[old] - targets.get(old, 0.0))
            if keep <= 1e-8:
                continue
            targets[new] -= planned.pop(new)
            if targets[new] <= 1e-8:
                targets.pop(new)
            planned[old] = keep
            targets[old] = targets.get(old, 0.0) + keep
            count += 1
    return count


def _pair_swaps(
    targets: Dict[str, float],
    requested: Dict[str, Dict[str, float]],
    holdings: Dict[str, float],
    sources: Dict[str, Dict[str, float]],
    scores: Dict[str, float],
    locked: Set[str],
    gain_scale: float,
    swap_cost: float,
) -> int:
    """Compare within each source only. Holding a name cannot increase its exposure."""
    original = set(targets)
    count = 0
    for bucket, planned in requested.items():
        existing = sources.get(bucket, {})
        outgoing = sorted(
            (s for s in existing if s in holdings and s not in original and s not in locked and s in scores),
            key=lambda s: (-scores[s], s),
        )
        incoming = sorted(
            (s for s in planned if s in original and s not in holdings and s in scores),
            key=lambda s: (scores[s], s),
        )
        for new, old in zip(incoming, outgoing):
            if (scores[new] - scores[old]) * gain_scale > swap_cost:
                continue
            # Return any excess of the requested swap to its original ETF.
            keep = min(planned[new], existing[old], holdings[old] - targets.get(old, 0.0))
            if keep <= 1e-8:
                continue
            targets[new] -= planned.pop(new)
            if targets[new] <= 1e-8:
                targets.pop(new)
            planned[old] = keep
            targets[old] = targets.get(old, 0.0) + keep
            count += 1
    return count


def _adaptive_fraction(history: List[float], limit: float) -> float:
    if len(history) < 3:
        return 0.0
    recent = np.asarray(history[-24:], dtype=np.float64)
    mu = float(np.mean(recent))
    if not math.isfinite(mu) or mu <= 0.0:
        return 0.0
    se = float(np.std(recent, ddof=1) / math.sqrt(len(recent)))
    return limit if mu > se else 0.5 * limit


def _basket_return(
    returns: np.ndarray, first_return: np.ndarray, start: int, end: int, col: int,
) -> float:
    """Open on the execution bar (or close fallback), mark at a completed close."""
    return float((1.0 + first_return[col]) * np.prod(1.0 + returns[start + 1:end + 1, col]) - 1.0)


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
    capture_substitution_ledger: bool = False,
    capture_risk_down_events: bool = False,
    capture_risk_decisions: bool = False,
    capture_pnl_series: bool = False,
    capture_daily_eq_weights: bool = False,
    suppress_risk_down_bars: Optional[Set[int]] = None,
    rd_mode: str = "both",  # see RD_MODE_TABLE
    rd_b1_confirm_start_year: Optional[int] = None,
    b1_defer_cap_eq_to_prev: bool = False,
    b1_defer_cap_rounding: str = "legacy",  # legacy | largest_remainder_1bp
    reentry_policy: str = "NONE",  # V16 opt-in post-risk-down re-entry / macro-gated defer policy
    swap_gate_fn: Optional[Any] = None,
    stop_after_bar: Optional[int] = None,
    legacy_w3_cohort: bool = False,
    start_date: str = "1996-01-01",
    end_date: str = "2026-08-31",
) -> Tuple[BacktestSimulationResult, Dict[str, Any]]:
    """
    Unified single-ledger simulation supporting:
    - Exact V2 reproduction (when v3 flags are False)
    - V3 P0-2: open-gap execution timing, raw tradability/history, locked untradable holdings, unified delisting
    - V3 P0-3: exact NAV denominator parity, per-order post-scale friction, component cost multipliers, separate unfilled buys/sells
    - V3 P1: E1 bucket scopes, E2 adaptive substitution, E3 B0/B1/B2 replacement hurdles, E4 weighting schemes,
             E5 re-entry rules, E6 cash/FX hedge/leverage modes, E7 cohort offsets & capital scales
    """
    eff_mults = cfg.effective_cost_multipliers()
    bt = Historical30YrBacktester(
        data_pipeline=pipe_ma,
        start_date=start_date,
        end_date=end_date,
        rebalance_freq_days=24,
        rebalance_offset=int(cfg.rebalance_offset_bars),
        base_currency="KRW",
        markets="MULTI_ASSET",
        initial_capital=float(cfg.initial_capital_krw),
        max_gross_leverage=float(cfg.max_gross_leverage),
        enable_dynamic_fx_hedge=(str(cfg.e6_fx_hedge_mode).upper() != "UNHEDGED"),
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
    ma_gap_mat, ma_oc_mat, ma_has_open = (
        build_ma_open_gap_arrays(pipe_ma, active_mkts, dates, loc_mat_sim)
        if cfg.use_open_gap_timing
        else (np.zeros((n_bars, n_ma)), np.zeros((n_bars, n_ma)), np.zeros((n_bars, n_ma), dtype=bool))
    )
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
    delist_bar_by_idx: Dict[int, Tuple[Any, ...]] = stock_arrays["delist_bar_by_idx"]
    all_rets = np.hstack([ma_rets, stock_arrays["rets_mat"]]) if n_stk > 0 else ma_rets
    all_fx_rets = np.hstack([ma_fx_rets, stock_arrays["fx_rets_mat"]]) if n_stk > 0 else ma_fx_rets
    all_is_foreign = np.concatenate([ma_is_foreign, stock_arrays["is_foreign"]]) if n_stk > 0 else ma_is_foreign
    stk_gap_mat = stock_arrays.get("gap_rets_mat", np.zeros((n_bars, n_stk)))
    stk_oc_mat = stock_arrays.get("oc_rets_mat", np.zeros((n_bars, n_stk)))
    stk_has_open = stock_arrays.get("has_open_mat", np.zeros((n_bars, n_stk), dtype=bool))
    all_gap_mat = np.hstack([ma_gap_mat, stk_gap_mat]) if n_stk > 0 else ma_gap_mat
    all_oc_mat = np.hstack([ma_oc_mat, stk_oc_mat]) if n_stk > 0 else ma_oc_mat
    all_has_open = np.hstack([ma_has_open, stk_has_open]) if n_stk > 0 else ma_has_open

    # Daily FX is marked at the close. Use the KRW close return to maintain
    # (1 + gap) * (1 + entry return) == (1 + close return) on each open.
    if cfg.use_open_gap_timing:
        all_oc_mat = np.divide(1.0 + all_rets, 1.0 + all_gap_mat,
                               out=np.ones_like(all_rets), where=all_has_open) - 1.0

    eligible_buckets = _resolve_eligible_buckets(cfg)
    # Causal E2 adaptive substitution history: completed bucket net excess returns ONLY!
    e2_bucket_hist: Dict[str, List[float]] = {b: [] for b in eligible_buckets}
    e2_open_baskets: Dict[str, Dict[str, Any]] = {}
    e2_shadow: Dict[str, Dict[str, Any]] = {}
    e2_choices: Dict[str, int] = {"zero": 0, "half": 0, "full": 0}

    vols_cache_by_date: Dict[pd.Timestamp, Dict[str, float]] = {}

    def _get_ma_vols(dt_v: pd.Timestamp) -> Dict[str, float]:
        if dt_v not in vols_cache_by_date:
            _, ann_vols_m, _ = bt.compute_covariance_matrix(dt_v)
            vols_cache_by_date[dt_v] = {m: float(ann_vols_m[idx]) for idx, m in enumerate(active_mkts)}
        return vols_cache_by_date[dt_v]

    # Pre-index causal adv_20d arrays for fast O(log N) lookup inside per-order friction calculation
    _adv_idx_cache: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
    for _sym_a in stock_syms:
        _pt_a = panel.price_tensor.get(_sym_a)
        if _pt_a is not None and not _pt_a.empty and "adv_20d" in _pt_a.columns:
            _a_vals = pd.to_numeric(_pt_a["adv_20d"], errors="coerce").to_numpy(dtype=np.float64)
            _ok_a = np.isfinite(_a_vals) & (_a_vals > 0.0)
            if _ok_a.any():
                _adv_idx_cache[_sym_a] = (_pt_a.index.to_numpy()[_ok_a], _a_vals[_ok_a])

    _usdkrw_arr_fast = bt._ext_macro_arrays.get("usdkrw") if (bt._ext_macro_arrays and "usdkrw" in bt._ext_macro_arrays) else None

    def _compute_stock_order_cost_breakdown(
        sym: str,
        change_w: float,
        exec_dt: pd.Timestamp,
        port_val: float,
    ) -> Dict[str, float]:
        if abs(change_w) <= 1e-12:
            return {"fee": 0.0, "tax": 0.0, "spread": 0.0, "impact": 0.0, "total": 0.0}
        notional = abs(change_w) * port_val
        adv_local = 1e9
        _a_pair = _adv_idx_cache.get(sym)
        if _a_pair is not None:
            _a_dts, _a_vals_arr = _a_pair
            _pos_a = int(np.searchsorted(_a_dts, np.datetime64(exec_dt), side="left")) - 1
            if _pos_a >= 0:
                adv_local = float(_a_vals_arr[_pos_a])
        is_krx = panel.get_symbol_currency(sym) == "KRW"
        fx_to_krw = 1.0
        if not is_krx and _usdkrw_arr_fast is not None:
            pos_dt = int(np.searchsorted(dates, exec_dt, side="left"))
            fx_to_krw = max(500.0, float(_usdkrw_arr_fast[min(pos_dt, len(_usdkrw_arr_fast) - 1)]))
        adv_krw = max(100.0, adv_local * fx_to_krw)
        fric_cfg = bt_stock._get_stock_friction_config(sym, panel.market_map.get(sym, "SP500")) if hasattr(bt_stock, "_get_stock_friction_config") else {
            "brokerage_fee_rate": 0.00015 if is_krx else 0.0002,
            "sell_stt_rate": 0.0018 if is_krx else 0.0000278,
            "base_half_spread": 0.0005 if is_krx else 0.0003,
            "base_volatility": 0.25,
        }
        fee = notional * float(fric_cfg.get("brokerage_fee_rate", 0.0002)) * eff_mults["fee"]
        tax = (notional * float(fric_cfg.get("sell_stt_rate", 0.0)) * eff_mults["tax"]) if change_w < 0.0 else 0.0
        spread = notional * float(fric_cfg.get("base_half_spread", 0.0004)) * eff_mults["spread"]
        impact = notional * float(bt_stock.gatheral_kappa) * float(fric_cfg.get("base_volatility", 0.25)) * ((notional / adv_krw) ** 1.5) * eff_mults["impact"]
        return {"fee": fee, "tax": tax, "spread": spread, "impact": impact, "total": fee + tax + spread + impact}

    n_cohorts = max(1, int(bt.staggered_cohorts))
    cohort_step = max(3, bt.rebalance_freq_days // n_cohorts)
    cohort_targets: List[Optional[Dict[str, float]]] = [None] * n_cohorts
    cohort_hedges: List[float] = [0.0] * n_cohorts
    cohort_ptr = 0
    smoothed_target: Optional[Dict[str, float]] = None
    in_post_risk_down_reentry = False
    suppress_rd_set: Set[int] = set(suppress_risk_down_bars or ())
    current_bar_i = 0
    last_cohort_rd = False
    reentry_policy_norm = str(reentry_policy or "NONE").strip().upper()
    _cur_vix_cb = 18.0
    _cur_breadth_cb = 0.5
    daily_eq_weights_rows: List[Dict[str, Any]] = []

    rd_contract = _resolve_rd_mode_contract(
        rd_mode,
        no_delay_risk_only=bool(cfg.no_delay_risk_only),
        legacy_w3_cohort=bool(legacy_w3_cohort),
        rd_b1_confirm_start_year=rd_b1_confirm_start_year,
    )
    rd_mode_norm = rd_contract["rd_mode"]
    rd_b1_active = rd_contract["b1_action"] != "off"
    rd_b2_active = rd_contract["b2_action"] != "off"
    rd_b1_confirm_mode = rd_contract["b1_action"] == "confirm"
    rd_b1_require_same = bool(rd_contract["b1_require_same"])
    rd_b2_confirm_mode = rd_contract["b2_action"] == "confirm"
    current_bar_year = 0
    rd_b1_pending = False
    rd_b1_pending_bar: Optional[int] = None
    rd_b1_pending_reasons: Set[str] = set()
    rd_b1_expires_bar: Optional[int] = None
    rd_b2_pending = False
    rd_b2_pending_bar: Optional[int] = None
    last_rd_flags: Dict[str, Any] = {}
    risk_decisions: List[Dict[str, Any]] = []
    irregular_crisis_flag = False

    def _cohort_blend(raw_w: Dict[str, float], crisis_flag: bool, hedge_val: float) -> Tuple[Dict[str, float], float]:
        nonlocal cohort_ptr, smoothed_target, in_post_risk_down_reentry, last_cohort_rd
        nonlocal rd_b1_pending, rd_b1_pending_bar, rd_b1_pending_reasons, rd_b1_expires_bar, last_rd_flags
        raw_eq = sum(float(v) for k, v in raw_w.items() if bt._is_multi_asset_equity_like(k) and v > 0)
        raw_gross = sum(abs(float(v)) for v in raw_w.values())
        prev_eq = sum(float(v) for k, v in smoothed_target.items() if bt._is_multi_asset_equity_like(k) and v > 0) if smoothed_target is not None else raw_eq
        prev_gross = sum(abs(float(v)) for v in smoothed_target.values()) if smoothed_target is not None else raw_gross
        thrust_delta = 0.08 if legacy_w3_cohort else 0.10
        is_thrust = bool(bt._last_quadrant_telemetry.get("breadth_thrust_10d", 0.0) >= 0.65 and raw_eq > prev_eq + thrust_delta)
        has_sm = smoothed_target is not None
        rd_cohort_eq_2 = has_sm and (raw_eq < prev_eq - 0.02)
        rd_cohort_gross_3 = has_sm and (raw_gross < prev_gross - 0.03)
        rd_normal_12 = has_sm and (raw_eq < prev_eq - 0.12)
        cur_b1_reasons: Set[str] = set()
        if rd_cohort_eq_2:
            cur_b1_reasons.add("EQ_2PCT")
        if rd_cohort_gross_3:
            cur_b1_reasons.add("GROSS_3PCT")
        prev_pending_reasons = set(rd_b1_pending_reasons)
        prev_pending_bar = rd_b1_pending_bar
        # Expire stale pending if more than one regular rebalance interval was missed
        if rd_b1_expires_bar is not None and current_bar_i > rd_b1_expires_bar:
            rd_b1_pending = False
            rd_b1_pending_bar = None
            rd_b1_pending_reasons = set()
            rd_b1_expires_bar = None
        b1_deferred = False
        b1_confirmed = False
        b1_same_trigger = False
        if crisis_flag:
            risk_down = rd_normal_12
            rd_b1_pending = False
            rd_b1_pending_bar = None
            rd_b1_pending_reasons = set()
            rd_b1_expires_bar = None
        elif rd_b1_active and (current_bar_i not in suppress_rd_set):
            early_b1_want = bool(cur_b1_reasons)
            use_b1_confirm = rd_b1_confirm_mode and (
                rd_b1_confirm_start_year is None or current_bar_year >= int(rd_b1_confirm_start_year)
            )
            if use_b1_confirm and reentry_policy_norm in ("MACRO_DEFER_B1", "COMBINED_MACRO_DEFER_THRUST"):
                # V16: only defer minor branch-1 trims when macro stress is calm; cut immediately under stress!
                if _cur_vix_cb >= 24.0 or _cur_breadth_cb < 0.50:
                    use_b1_confirm = False
                    rd_b1_pending = False
                    rd_b1_pending_bar = None
                    rd_b1_pending_reasons = set()
                    rd_b1_expires_bar = None
            if use_b1_confirm:
                if rd_normal_12:
                    risk_down = True
                    rd_b1_pending = False
                    rd_b1_pending_bar = None
                    rd_b1_pending_reasons = set()
                    rd_b1_expires_bar = None
                elif early_b1_want:
                    overlap_ok = (not rd_b1_require_same) or bool(cur_b1_reasons & rd_b1_pending_reasons)
                    if rd_b1_pending and rd_b1_pending_bar is not None and current_bar_i > rd_b1_pending_bar and overlap_ok:
                        risk_down = True
                        b1_confirmed = True
                        b1_same_trigger = bool(cur_b1_reasons & prev_pending_reasons)
                        rd_b1_pending = False
                        rd_b1_pending_bar = None
                        rd_b1_pending_reasons = set()
                        rd_b1_expires_bar = None
                    else:
                        risk_down = False
                        b1_deferred = True
                        rd_b1_pending = True
                        rd_b1_pending_bar = current_bar_i
                        rd_b1_pending_reasons = set(cur_b1_reasons)
                        rd_b1_expires_bar = current_bar_i + max(cohort_step * 2, cohort_step + 6)
                else:
                    risk_down = False
                    rd_b1_pending = False
                    rd_b1_pending_bar = None
                    rd_b1_pending_reasons = set()
                    rd_b1_expires_bar = None
            else:
                risk_down = bool(rd_normal_12 or early_b1_want)
        else:
            risk_down = bool(rd_normal_12)
        last_cohort_rd = bool(risk_down)
        last_rd_flags = {
            "raw_eq_cohort": round(raw_eq, 6),
            "prev_eq_cohort": round(prev_eq, 6),
            "raw_gross_cohort": round(raw_gross, 6),
            "prev_gross_cohort": round(prev_gross, 6),
            "rd_branch_cohort_eq": bool(rd_cohort_eq_2),
            "rd_branch_cohort_gross": bool(rd_cohort_gross_3),
            "rd_normal_cut_12pct": bool(rd_normal_12),
            "rd_b1_applied": bool(risk_down),
            "rd_b1_deferred": bool(b1_deferred),
            "rd_b1_confirmed": bool(b1_confirmed),
            "rd_b1_same_trigger": bool(b1_same_trigger),
            "rd_b1_reasons": ",".join(sorted(cur_b1_reasons)),
            "rd_b1_pending_reason_prev": ",".join(sorted(prev_pending_reasons)),
            "rd_b1_gap_bars": (current_bar_i - prev_pending_bar) if (b1_confirmed and prev_pending_bar is not None) else None,
            "rd_b1_expires_bar": rd_b1_expires_bar,
            "is_thrust": bool(is_thrust),
        }
        fast_reentry_snap = False
        if (not crisis_flag) and (not risk_down) and in_post_risk_down_reentry and raw_eq > prev_eq:
            if reentry_policy_norm in ("FAST_THRUST_REENTRY", "COMBINED_MACRO_DEFER_THRUST"):
                fast_reentry_snap = (raw_eq > prev_eq + 0.05) and (_cur_vix_cb < 22.0) and (_cur_breadth_cb >= 0.55)
            elif reentry_policy_norm == "FAST_VIX_REENTRY":
                fast_reentry_snap = (raw_eq > prev_eq + 0.03) and (_cur_vix_cb < 20.0)
            elif reentry_policy_norm == "UNCOND_SNAP_UP_5PCT":
                fast_reentry_snap = (raw_eq > prev_eq + 0.05)
        if crisis_flag or is_thrust or fast_reentry_snap or risk_down or all(c is None for c in cohort_targets):
            if risk_down or crisis_flag:
                in_post_risk_down_reentry = True
            elif (fast_reentry_snap or is_thrust) and reentry_policy_norm != "NONE":
                in_post_risk_down_reentry = False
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
        if reentry_policy_norm == "EWMA_ALPHA_1_RECOVERY" and in_post_risk_down_reentry and raw_eq > prev_eq:
            alpha_s = 1.0
        elif reentry_policy_norm == "EWMA_ALPHA_1_RECOVERY" and in_post_risk_down_reentry and raw_eq <= prev_eq + 0.01:
            in_post_risk_down_reentry = False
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
        shadow: Dict[str, Dict[str, float]],
    ) -> Tuple[Dict[str, float], Dict[str, Dict[str, float]], Dict[str, float], float]:
        if cfg.substitution_fraction <= 1e-6 or not eligible_buckets or alpha_resolver is None or n_stk == 0 or is_crisis:
            return dict(w_ma_exec), {}, {}, 0.0
        alphas_d = alpha_resolver.get(sig_date, regime)
        if not alphas_d:
            return dict(w_ma_exec), {}, {}, 0.0
        vol_row = stock_vols_df.loc[sig_date].to_dict() if (stock_vols_df is not None and sig_date in stock_vols_df.index) else {}
        tradable_now = {stock_syms[j] for j in range(n_stk) if status_mat[sig_bar_idx, j] == 0} if cfg.use_raw_tradable_and_history else None
        hist_ok = {
            stock_syms[j]
            for j in range(n_stk)
            if history_bars_mat[sig_bar_idx, j] >= cfg.min_ticker_history_bars and status_mat[sig_bar_idx, j] == 0
        }
        tgt_stk_by_bucket: Dict[str, Dict[str, float]] = {}
        tgt_stk_all: Dict[str, float] = {}
        tot_shortfall = 0.0
        for bm in eligible_buckets:
            wm = float(w_ma_exec.get(bm, 0.0))
            eff_sf = float(cfg.substitution_fraction)
            if wm > 1e-4 and cfg.e2_adaptive_subst:
                # Continue observing eligible alternatives after a losing sample too.
                watch, _ = allocate_stock_weights_in_bucket(
                    alphas_d, bm, wm * eff_sf, sig_date, panel, vol_row,
                    drop_incomplete_without_redistribute=cfg.drop_incomplete_without_redistribute,
                    history_ok_syms=hist_ok, weight_scheme=cfg.e4_weight_scheme, tradable_syms=tradable_now,
                )
                if watch:
                    shadow[bm] = watch
                    fraction = _adaptive_fraction(e2_bucket_hist[bm], eff_sf)
                    e2_choices["zero" if not fraction else "full" if fraction == eff_sf else "half"] += 1
                    eff_sf = fraction
                else:
                    eff_sf = 0.0
            if wm > 1e-4 and eff_sf > 1e-6:
                slice_w = wm * eff_sf
                s_w, sf = allocate_stock_weights_in_bucket(
                    alphas_d, bm, slice_w, sig_date, panel, vol_row,
                    drop_incomplete_without_redistribute=cfg.drop_incomplete_without_redistribute,
                    history_ok_syms=hist_ok,
                    weight_scheme=cfg.e4_weight_scheme,
                    tradable_syms=tradable_now,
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
        curr_ma_dict = {m: float(curr_arr[idx]) for idx, m in enumerate(active_mkts)}
        curr_stk_dict = {stock_syms[idx]: float(curr_arr[n_ma + idx]) for idx in range(n_stk) if abs(curr_arr[n_ma + idx]) > 1e-8}

        # Filter untradable targets AND lock untradable existing holdings!
        tradable_tgt_stk: Dict[str, float] = {}
        for s, w in tgt_stk_all.items():
            sj = sym_to_idx.get(s)
            if sj is not None and status_mat[exec_bar_idx, sj] == 0:
                tradable_tgt_stk[s] = w
        locked_syms: Set[str] = set()
        if cfg.lock_untradable_holdings:
            for s, cw in curr_stk_dict.items():
                sj = sym_to_idx.get(s)
                if sj is not None and abs(cw) > 1e-8 and status_mat[exec_bar_idx, sj] != 0:
                    locked_syms.add(s)

        # E3 / Experiment B replacement hurdle modes (never blocks crisis exits or locked holds)
        hurdle_skipped_cnt = 0
        eff_h_mode = str(cfg.e3_hurdle_mode or "NONE").upper()
        if eff_h_mode == "NONE" and cfg.enable_net_gain_replacement_hurdle:
            eff_h_mode = "B0"
        if swap_gate_fn is not None and not is_crisis_sig and tradable_tgt_stk and curr_stk_dict:
            _sig_bar_q = int(item.get("sig_bar", max(0, exec_bar_idx - 1)))
            _sig_dt_q = str(item.get("signal_date", ""))
            _reg_q = str(item.get("regime", ""))
            hurdle_skipped_cnt = _pair_swaps_gated(
                tradable_tgt_stk, tgt_stk_by_bucket, curr_stk_dict, stk_buckets, locked_syms,
                lambda bkt, old_s, new_s: bool(swap_gate_fn(_sig_bar_q, bkt, old_s, new_s, _sig_dt_q, _reg_q, alphas_sig)),
            )
        elif eff_h_mode != "NONE" and not is_crisis_sig and tradable_tgt_stk and curr_stk_dict:
            eff_cost_est = 0.0020 * cfg.total_friction_multiplier
            h_scale = float(cfg.replacement_horizon_days) / 252.0
            kept_curr_alphas = [alphas_sig.get(s, 0.5) for s in curr_stk_dict if s not in tradable_tgt_stk and s not in locked_syms]
            mean_curr_a = float(np.mean(kept_curr_alphas)) if kept_curr_alphas else 0.5
            if eff_h_mode == "B0":
                for s in list(tradable_tgt_stk.keys()):
                    if s in curr_stk_dict:
                        continue
                    exp_gain = (float(alphas_sig.get(s, 0.5)) - mean_curr_a) * 0.16 * h_scale
                    if exp_gain <= eff_cost_est:
                        tradable_tgt_stk.pop(s, None)
                        hurdle_skipped_cnt += 1
            elif eff_h_mode == "B1":
                hurdle_skipped_cnt = _pair_swaps(
                    tradable_tgt_stk, tgt_stk_by_bucket, curr_stk_dict, stk_buckets,
                    alphas_sig, locked_syms, 0.16 * h_scale, 0.0027 * cfg.total_friction_multiplier,
                )
            elif eff_h_mode == "B2":
                # 3-way basket choice per bucket: new basket vs existing basket vs stay in ETF!
                for bm, new_b in list(tgt_stk_by_bucket.items()):
                    old_b = {s: float(w) for s, w in stk_buckets.get(bm, {}).items() if s not in locked_syms and status_mat[exec_bar_idx, sym_to_idx[s]] == 0}
                    b_budget = sum(new_b.values())
                    if b_budget <= 1e-6:
                        continue
                    new_a = sum(float(alphas_sig.get(s, 0.5)) * w for s, w in new_b.items()) / b_budget
                    old_tot = sum(old_b.values())
                    old_a = (sum(float(alphas_sig.get(s, 0.5)) * w for s, w in old_b.items()) / old_tot) if old_tot > 1e-6 else 0.5
                    turn_new = sum(abs(new_b.get(s, 0.0) - old_b.get(s, 0.0)) for s in set(new_b) | set(old_b)) / max(1e-6, b_budget)
                    net_new = (new_a - 0.5) * 0.16 * h_scale - turn_new * 0.0011 * cfg.total_friction_multiplier
                    net_old = (old_a - 0.5) * 0.16 * h_scale if old_tot > 1e-6 else -1.0
                    net_etf = 0.0
                    best = max(("NEW", net_new), ("OLD", net_old), ("ETF", net_etf), key=lambda x: x[1])[0]
                    if best == "OLD" and old_tot > 1e-6:
                        sc = b_budget / old_tot
                        for s in list(new_b.keys()):
                            tradable_tgt_stk[s] = max(0.0, tradable_tgt_stk.get(s, 0.0) - new_b[s])
                            if tradable_tgt_stk[s] <= 1e-6:
                                tradable_tgt_stk.pop(s, None)
                        tgt_stk_by_bucket[bm] = {s: w * sc for s, w in old_b.items()}
                        for s, w in tgt_stk_by_bucket[bm].items():
                            tradable_tgt_stk[s] = tradable_tgt_stk.get(s, 0.0) + w
                        hurdle_skipped_cnt += 1
                    elif best == "ETF":
                        for s in list(new_b.keys()):
                            tradable_tgt_stk[s] = max(0.0, tradable_tgt_stk.get(s, 0.0) - new_b[s])
                            if tradable_tgt_stk[s] <= 1e-6:
                                tradable_tgt_stk.pop(s, None)
                        tgt_stk_by_bucket[bm] = {}
                        hurdle_skipped_cnt += 1

        # Separate requested buy & sell notionals (per-order, never net unexpected sell vs unfilled buy!)
        req_buy_notional = 0.0
        req_sell_notional = 0.0
        for s in set(tradable_tgt_stk) | set(curr_stk_dict):
            if s in locked_syms:
                continue
            dw = tradable_tgt_stk.get(s, 0.0) - curr_stk_dict.get(s, 0.0)
            if dw > 0:
                req_buy_notional += dw * equity_now
            elif dw < 0:
                req_sell_notional += (-dw) * equity_now
        req_stk_notional = req_buy_notional + req_sell_notional

        stk_exec_dict: Dict[str, float] = {}
        stk_fric_bps_adj = 0.0
        if tradable_tgt_stk or curr_stk_dict:
            stk_exec_dict, _, stk_fric_bps = bt_stock._execute_rebalance_orders(
                target_weights=tradable_tgt_stk,
                current_weights=curr_stk_dict,
                date=exec_date,
                portfolio_value=equity_now,
                panel=panel,
                locked_symbols=locked_syms if cfg.lock_untradable_holdings else None,
            )
            stk_fric_bps_adj = float(stk_fric_bps) * float(cfg.total_friction_multiplier)
        # Ensure locked holdings remain untouched even if downstream clipped anything
        if cfg.lock_untradable_holdings:
            for ls in locked_syms:
                stk_exec_dict[ls] = curr_stk_dict[ls]

        new_buckets: Dict[str, Dict[str, float]] = {}
        for sym, w_s in stk_exec_dict.items():
            if abs(w_s) <= 1e-8:
                continue
            src_total = float(tradable_tgt_stk.get(sym, 0.0))
            if sym in locked_syms:
                prev_tot = sum(float(bd.get(sym, 0.0)) for bd in stk_buckets.values())
                if prev_tot > 1e-8:
                    for bm, bd in stk_buckets.items():
                        pbw = float(bd.get(sym, 0.0))
                        if pbw > 1e-8:
                            new_buckets.setdefault(bm, {})[sym] = float(w_s) * (pbw / prev_tot)
                    continue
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
            for bm in eligible_buckets:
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

        # Gross leverage cap scaling FIRST (preserving locked untradable holdings intact!)
        tot_g = float(np.sum(np.abs(tgt_arr)))
        scaled_factor = 1.0
        if tot_g > bt.max_gross_leverage + 1e-4:
            if cfg.lock_untradable_holdings and locked_syms:
                locked_mask = np.zeros(len(tgt_arr), dtype=bool)
                for ls in locked_syms:
                    locked_mask[n_ma + sym_to_idx[ls]] = True
                locked_gross = float(np.sum(np.abs(tgt_arr[locked_mask])))
                unlocked_gross = float(np.sum(np.abs(tgt_arr[~locked_mask])))
                room = max(0.0, bt.max_gross_leverage - locked_gross)
                if unlocked_gross > 1e-9:
                    scaled_factor = min(1.0, room / unlocked_gross)
                    tgt_arr[~locked_mask] *= scaled_factor
            else:
                scaled_factor = bt.max_gross_leverage / tot_g
                tgt_arr *= scaled_factor
            ma_exec_final = {m: float(tgt_arr[idx]) for idx, m in enumerate(active_mkts)}
            for bm in list(new_buckets.keys()):
                new_buckets[bm] = {
                    s: (v if (cfg.lock_untradable_holdings and s in locked_syms) else v * scaled_factor)
                    for s, v in new_buckets[bm].items()
                }

        # Recompute stock friction on FINAL executed delta (per-order in V3 mode!)
        cost_bd = {"fee": 0.0, "tax": 0.0, "spread": 0.0, "impact": 0.0, "total": 0.0}
        if cfg.use_per_order_post_scale_friction:
            for j in range(n_stk):
                sym_j = stock_syms[j]
                dw_final = float(tgt_arr[n_ma + j] - curr_arr[n_ma + j])
                if abs(dw_final) > 1e-9 and sym_j not in locked_syms:
                    bd_j = _compute_stock_order_cost_breakdown(sym_j, dw_final, exec_date, equity_now)
                    for ck in cost_bd:
                        cost_bd[ck] += bd_j[ck]
            stk_fric_bps_adj = (cost_bd["total"] / max(1.0, equity_now)) * 10_000.0
        elif scaled_factor < 1.0 - 1e-6 and stk_exec_dict:
            pre_delta = sum(abs(stk_exec_dict.get(s, 0.0) - curr_stk_dict.get(s, 0.0)) for s in set(stk_exec_dict) | set(curr_stk_dict))
            post_delta = float(np.sum(np.abs(tgt_arr[n_ma:] - curr_arr[n_ma:])))
            if pre_delta > 1e-8:
                stk_fric_bps_adj *= (post_delta / pre_delta)

        # Per-order unfilled tracking (never net unexpected sell of B against unfilled buy of A!)
        exec_stk_notional = 0.0
        unfilled_buy_notional = 0.0
        unfilled_sell_notional = 0.0
        for s in set(tradable_tgt_stk) | set(curr_stk_dict):
            if s in locked_syms:
                continue
            sj = sym_to_idx[s]
            req_dw = tradable_tgt_stk.get(s, 0.0) - curr_stk_dict.get(s, 0.0)
            fin_dw = float(tgt_arr[n_ma + sj]) - curr_stk_dict.get(s, 0.0)
            exec_stk_notional += abs(fin_dw) * equity_now
            if req_dw > 1e-9:
                filled_same_dir = max(0.0, min(req_dw, fin_dw))
                unfilled_buy_notional += (req_dw - filled_same_dir) * equity_now
            elif req_dw < -1e-9:
                filled_same_dir = max(0.0, min(-req_dw, -fin_dw))
                unfilled_sell_notional += ((-req_dw) - filled_same_dir) * equity_now

        vols_dict_m = _get_ma_vols(exec_date)
        _, ma_fric_bps = bt.calculate_execution_frictions(curr_ma_dict, ma_exec_final, equity_now, vols_dict_m)
        tot_turn = 0.5 * float(np.sum(np.abs(tgt_arr - curr_arr)))
        cap_info = {
            "req_stk_notional": req_stk_notional,
            "req_buy_notional": req_buy_notional,
            "req_sell_notional": req_sell_notional,
            "exec_stk_notional": exec_stk_notional,
            "unfilled_stk_notional": unfilled_buy_notional + unfilled_sell_notional,
            "unfilled_buy_notional": unfilled_buy_notional,
            "unfilled_sell_notional": unfilled_sell_notional,
            "gross_scaled": scaled_factor < 1.0 - 1e-6,
            "hurdle_skipped": hurdle_skipped_cnt,
            "locked_count": len(locked_syms),
            "stock_cost_breakdown_krw": cost_bd,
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
    substitution_events: List[Dict[str, Any]] = []
    risk_down_events: List[Dict[str, Any]] = []

    pnl_attr_krw = {
        "ma_price_fx_krw": 0.0,
        "stock_price_fx_krw": 0.0,
        "fx_hedge_krw": 0.0,
        "cash_interest_krw": 0.0,
        "borrow_cost_krw": 0.0,
        "friction_krw": 0.0,
        "delisting_loss_krw": 0.0,
    }
    daily_pnl_rows: List[Dict[str, Any]] = []
    cap_stats = {
        "req_stk_notional_krw": 0.0,
        "req_buy_notional_krw": 0.0,
        "req_sell_notional_krw": 0.0,
        "exec_stk_notional_krw": 0.0,
        "unfilled_stk_notional_krw": 0.0,
        "unfilled_buy_notional_krw": 0.0,
        "unfilled_sell_notional_krw": 0.0,
        "capped_rebalances": 0,
        "hurdle_skipped_entries": 0,
        "etf_shortfall_sum": 0.0,
        "post_end_unfilled_orders": 0,
        "open_fills": 0,
        "close_fallback_fills": 0,
        "locked_hold_events": 0,
    }
    stock_cost_totals_krw = {"fee": 0.0, "tax": 0.0, "spread": 0.0, "impact": 0.0}
    tot_ma_fric_bps = 0.0
    tot_stk_fric_bps = 0.0
    avg_subst_weight_sum = 0.0
    n_subst_bars = 0
    held_sym_counts: Dict[str, int] = {}
    e5_half_step_pending = False

    def _close_baskets(book: Dict[str, Dict[str, Any]], bar_i: int, *, shadow: bool) -> None:
        dt_i = dates[bar_i]
        for bm, info in list(book.items()):
            start_i = info["start_bar"]
            book.pop(bm)
            if bar_i <= start_i:
                continue
            b_weights = info["weights"]
            b_tot = sum(b_weights.values())
            if b_tot <= 1e-8 or bm not in active_mkts:
                continue
            bm_idx = active_mkts.index(bm)
            # Only post-fill PnL on the first bar. A close fill earns zero that day.
            first = all_oc_mat[start_i] if cfg.use_open_gap_timing else all_rets[start_i]
            r_etf = _basket_return(all_rets, first, start_i, bar_i, bm_idx)
            r_bsk = 0.0
            for s, sw in b_weights.items():
                sj = sym_to_idx.get(s)
                if sj is not None:
                    r_s = _basket_return(all_rets, first, start_i, bar_i, n_ma + sj)
                    if sj in delist_bar_by_idx:
                        bar, mult, *_ = delist_bar_by_idx[sj]
                        if start_i < bar <= bar_i:
                            r_s = (1.0 + r_s) * mult - 1.0
                    r_bsk += (sw / b_tot) * r_s
            net_exc = r_bsk - r_etf - 0.0020 * cfg.total_friction_multiplier
            if shadow:
                if math.isfinite(net_exc):
                    e2_bucket_hist[bm].append(net_exc)
                continue
            if capture_substitution_ledger:
                substitution_events.append({
                    "bucket": bm,
                    "start_date": dates[start_i].strftime("%Y-%m-%d"),
                    "end_date": dt_i.strftime("%Y-%m-%d"),
                    "hold_bars": int(bar_i - start_i + 1),
                    "budget_weight": round(b_tot, 6),
                    "basket_ret_pct": round(r_bsk * 100.0, 4),
                    "etf_ret_pct": round(r_etf * 100.0, 4),
                    "net_excess_pct": round(net_exc * 100.0, 4),
                    "net_excess_krw": round(net_exc * b_tot * info["entry_equity"], 2),
                })

    bt._inside_simulation = True
    try:
      for i in range(1, n_bars):
        if stop_after_bar is not None and i > stop_after_bar:
            break
        current_bar_i = i
        cur_date = dates[i]
        current_bar_year = int(cur_date.year)
        peak_equity = max(peak_equity, current_equity)
        bt._rolling_drawdown_state = max(0.0, 1.0 - (current_equity / max(1.0, peak_equity)))

        us3m_prev_dec = bt.risk_free_rate
        if bt.enable_dynamic_rf and us3m_arr is not None and i > 0:
            v_rf = float(us3m_arr[i - 1])
            if math.isfinite(v_rf) and v_rf >= 0.0:
                us3m_prev_dec = float(np.clip(v_rf / 100.0, 0.0, 0.15))
        cash_mode = str(cfg.e6_cash_mode or "DYNAMIC_RF").upper()
        if cash_mode == "ZERO":
            rf_daily_bar = 0.0
        elif cash_mode == "SHORT_ETF_PROXY":
            rf_daily_bar = max(0.0, us3m_prev_dec - 0.0015) / 252.0
        else:
            rf_daily_bar = (us3m_prev_dec / 252.0) if bt.enable_dynamic_rf else (bt.risk_free_rate / 252.0)

        # 1) Settle one-time delisting losses BEFORE evaluating day's return
        delist_drag, d_evs = apply_delisting_settlements(
            i, current_holdings_arr, n_ma, delist_bar_by_idx, already_delist_settled, stk_buckets, stock_syms,
        )
        if d_evs:
            delist_events.extend(d_evs)

        # 2) Execute matured pending orders ON execution bar
        prev_holdings_before_fill = current_holdings_arr.copy()
        filled_today = False
        turnover_today = 0.0
        friction_currency_today = 0.0
        friction_bps_today = 0.0
        while pending_queue and pending_queue[0]["exec_bar"] <= i:
            item = pending_queue.pop(0)
            if capture_substitution_ledger:
                _close_baskets(e2_open_baskets, i - 1, shadow=False)
            if cfg.e2_adaptive_subst:
                _close_baskets(e2_shadow, i - 1, shadow=True)
                for bm, watch in item.get("shadow", {}).items():
                    tradable = {s: w for s, w in watch.items() if status_mat[i, sym_to_idx[s]] == 0}
                    if tradable:
                        e2_shadow[bm] = {"start_bar": i, "weights": tradable}
            fx_h_mode = str(cfg.e6_fx_hedge_mode or "DYNAMIC").upper()
            if fx_h_mode == "UNHEDGED":
                active_fx_hedge_ratio = 0.0
            elif fx_h_mode == "FIXED_50":
                active_fx_hedge_ratio = 0.50
            else:
                active_fx_hedge_ratio = float(item["next_hedge"])

            tgt_arr, new_bkts, turn_u, bps_u, ma_bps, stk_bps, c_info = _execute_on_fill_bar(
                cur_date, i, bool(item["is_crisis"]), item["w_ma_intent"],
                item["tgt_stk_by_bucket"], item["tgt_stk_all"], item["alphas_sig"],
                current_holdings_arr, current_equity,
            )
            current_holdings_arr = tgt_arr
            stk_buckets = {bm: dict(bd) for bm, bd in new_bkts.items()}
            if capture_substitution_ledger and new_bkts:
                for bm, bd in new_bkts.items():
                    if bd:
                        e2_open_baskets[bm] = {"start_bar": i, "weights": dict(bd), "entry_equity": float(current_equity)}
            filled_today = True
            turnover_today += turn_u
            friction_bps_today += bps_u
            friction_currency_today += (bps_u / 10_000.0) * current_equity
            tot_ma_fric_bps += ma_bps
            tot_stk_fric_bps += stk_bps
            cap_stats["req_stk_notional_krw"] += c_info["req_stk_notional"]
            cap_stats["req_buy_notional_krw"] += c_info["req_buy_notional"]
            cap_stats["req_sell_notional_krw"] += c_info["req_sell_notional"]
            cap_stats["exec_stk_notional_krw"] += c_info["exec_stk_notional"]
            cap_stats["unfilled_stk_notional_krw"] += c_info["unfilled_stk_notional"]
            cap_stats["unfilled_buy_notional_krw"] += c_info["unfilled_buy_notional"]
            cap_stats["unfilled_sell_notional_krw"] += c_info["unfilled_sell_notional"]
            cap_stats["locked_hold_events"] += int(c_info["locked_count"])
            for ck, cv in c_info["stock_cost_breakdown_krw"].items():
                if ck in stock_cost_totals_krw:
                    stock_cost_totals_krw[ck] += float(cv)
            if c_info["unfilled_stk_notional"] > 1.0 or c_info["gross_scaled"]:
                cap_stats["capped_rebalances"] += 1
            cap_stats["hurdle_skipped_entries"] += int(c_info["hurdle_skipped"])
            for j in range(n_stk):
                if abs(current_holdings_arr[n_ma + j]) > 1e-6:
                    held_sym_counts[stock_syms[j]] = held_sym_counts.get(stock_syms[j], 0) + 1
            has_any_open = bool(np.any(all_has_open[i])) if cfg.use_open_gap_timing else False
            if cfg.use_open_gap_timing:
                if has_any_open:
                    cap_stats["open_fills"] += 1
                else:
                    cap_stats["close_fallback_fills"] += 1
            rebalance_log.append({
                "signal_date": item["signal_date"],
                "tradable_date": dates[min(n_bars - 1, item["exec_bar"])].strftime("%Y-%m-%d"),
                "fill_date": cur_date.strftime("%Y-%m-%d"),
                "fill_price_basis": ("OPEN" if has_any_open else "CLOSE_FALLBACK") if cfg.use_open_gap_timing else "CLOSE_V2_LEGACY",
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
            g_breadth = 0.5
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
            triggered_rd = False
            last_cohort_rd = False
            _cur_vix_cb = float(macro_state.get("vix", 18.0))
            _cur_breadth_cb = float(g_breadth)
            raw_target, w_ma_exec, _, _ = bt.allocate_portfolio(
                date=cur_date, regime=regime, is_crisis=is_crisis,
                current_weights=v_curr_ma, alphas=alphas,
                portfolio_value=current_equity, cohort_blend_fn=_cohort_blend,
            )
            curr_eq_s = sum(float(v) for k, v in v_curr_ma.items() if bt._is_multi_asset_equity_like(k) and v > 0)
            tgt_eq_s = sum(float(v) for k, v in raw_target.items() if bt._is_multi_asset_equity_like(k) and v > 0)
            exec_eq_s = sum(float(v) for k, v in w_ma_exec.items() if bt._is_multi_asset_equity_like(k) and v > 0)
            rd_exec_eq_2 = (not legacy_w3_cohort) and (tgt_eq_s < curr_eq_s - 0.02)
            b2_deferred = False
            b2_confirmed = False
            if is_crisis:
                rd_b2_pending = False
                rd_b2_pending_bar = None
            elif rd_b2_active and (i not in suppress_rd_set) and not legacy_w3_cohort:
                if rd_b2_confirm_mode:
                    if last_rd_flags.get("rd_normal_cut_12pct"):
                        if rd_exec_eq_2:
                            triggered_rd = True
                        rd_b2_pending = False
                        rd_b2_pending_bar = None
                    elif rd_exec_eq_2:
                        if rd_b2_pending and rd_b2_pending_bar is not None and i > rd_b2_pending_bar:
                            triggered_rd = True
                            b2_confirmed = True
                            rd_b2_pending = False
                            rd_b2_pending_bar = None
                        else:
                            b2_deferred = True
                            rd_b2_pending = True
                            rd_b2_pending_bar = i
                    else:
                        rd_b2_pending = False
                        rd_b2_pending_bar = None
                elif rd_exec_eq_2:
                    triggered_rd = True
            if triggered_rd:
                for m in active_mkts:
                    if bt._is_multi_asset_equity_like(m) and raw_target.get(m, 0.0) < v_curr_ma.get(m, 0.0) - 1e-6:
                        w_ma_exec[m] = round(float(raw_target.get(m, 0.0)), 4)
            # V10 §4.4 #4 / V11 §5.2: cap ONLY equity increases while branch 1 defers (never block cuts/b2/crisis!).
            b1_defer_capped = False
            if b1_defer_cap_eq_to_prev and (not is_crisis) and bool(last_rd_flags.get("rd_b1_deferred", False)):
                _eq_keys_cap = [m for m in active_mkts if bt._is_multi_asset_equity_like(m)]
                w_ma_exec, b1_defer_capped = apply_b1_defer_cap_eq_weights(
                    w_ma_exec, _eq_keys_cap, curr_eq_s, rounding=b1_defer_cap_rounding,
                )
            # E5: Post-risk-down re-entry gating
            e5_mode = str(cfg.e5_reentry_mode or "BASE").upper()
            if triggered_rd or is_crisis:
                e5_half_step_pending = True
            elif e5_mode in ("HALF_STEP", "BREADTH_VOL_CONFIRM") and e5_half_step_pending and exec_eq_s > curr_eq_s + 0.02 and not is_crisis:
                vix_now = float(macro_state.get("vix", 18.0))
                allow_full = (e5_mode == "HALF_STEP") or (g_breadth >= 0.55 and vix_now < 24.0)
                if e5_mode == "HALF_STEP":
                    for m in active_mkts:
                        if bt._is_multi_asset_equity_like(m) and w_ma_exec.get(m, 0.0) > v_curr_ma.get(m, 0.0) + 1e-6:
                            w_ma_exec[m] = round(v_curr_ma.get(m, 0.0) + 0.5 * (w_ma_exec[m] - v_curr_ma.get(m, 0.0)), 4)
                    e5_half_step_pending = False
                elif allow_full:
                    e5_half_step_pending = False
                else:
                    for m in active_mkts:
                        if bt._is_multi_asset_equity_like(m) and w_ma_exec.get(m, 0.0) > v_curr_ma.get(m, 0.0) + 1e-6:
                            w_ma_exec[m] = round(v_curr_ma.get(m, 0.0) + 0.5 * (w_ma_exec[m] - v_curr_ma.get(m, 0.0)), 4)

            if capture_risk_decisions:
                risk_decisions.append({
                    "date": cur_date.strftime("%Y-%m-%d"),
                    "bar_idx": i,
                    "rd_mode": rd_mode_norm,
                    "regime": regime,
                    "is_crisis": bool(is_crisis),
                    "rd_branch_cohort_eq": bool(last_rd_flags.get("rd_branch_cohort_eq", False)),
                    "rd_branch_cohort_gross": bool(last_rd_flags.get("rd_branch_cohort_gross", False)),
                    "rd_normal_cut_12pct": bool(last_rd_flags.get("rd_normal_cut_12pct", False)),
                    "rd_b1_applied": bool(last_rd_flags.get("rd_b1_applied", False)),
                    "rd_b1_deferred": bool(last_rd_flags.get("rd_b1_deferred", False)),
                    "rd_b1_confirmed": bool(last_rd_flags.get("rd_b1_confirmed", False)),
                    "rd_b1_same_trigger": bool(last_rd_flags.get("rd_b1_same_trigger", False)),
                    "rd_b1_reasons": str(last_rd_flags.get("rd_b1_reasons", "")),
                    "rd_b1_pending_reason_prev": str(last_rd_flags.get("rd_b1_pending_reason_prev", "")),
                    "rd_b1_gap_bars": last_rd_flags.get("rd_b1_gap_bars"),
                    "rd_b1_expires_bar": last_rd_flags.get("rd_b1_expires_bar"),
                    "rd_branch_exec_eq": bool(rd_exec_eq_2),
                    "rd_b2_applied": bool(triggered_rd),
                    "rd_b2_deferred": bool(b2_deferred),
                    "rd_b2_confirmed": bool(b2_confirmed),
                    "defer_new_target_up_gt1pp": bool(last_rd_flags.get("rd_b1_deferred", False) and (tgt_eq_s > curr_eq_s + 0.01)),
                    "defer_raw_target_up_gt1pp": bool(last_rd_flags.get("rd_b1_deferred", False) and (tgt_eq_s > curr_eq_s + 0.01)),
                    "defer_exec_target_up_gt1pp": bool(last_rd_flags.get("rd_b1_deferred", False) and (sum(float(v) for k, v in w_ma_exec.items() if bt._is_multi_asset_equity_like(k) and v > 0) > curr_eq_s + 0.01)),
                    "b1_defer_capped": bool(b1_defer_capped),
                    "raw_eq_exact": tgt_eq_s,
                    "exec_eq_exact": sum(float(v) for k, v in w_ma_exec.items() if bt._is_multi_asset_equity_like(k) and v > 0),
                    "any_early_signal": bool(
                        last_rd_flags.get("rd_branch_cohort_eq", False)
                        or last_rd_flags.get("rd_branch_cohort_gross", False)
                        or rd_exec_eq_2
                    ),
                    "any_applied": bool(last_rd_flags.get("rd_b1_applied", False) or triggered_rd or is_crisis),
                    "raw_eq_target": round(tgt_eq_s, 4),
                    "prev_eq": round(curr_eq_s, 4),
                    "prev_eq_exact": curr_eq_s,
                    "new_eq": round(sum(float(v) for k, v in w_ma_exec.items() if bt._is_multi_asset_equity_like(k) and v > 0), 4),
                    "vix": round(float(macro_state.get("vix", 0.0)), 2),
                    "breadth": round(g_breadth, 3),
                })

            if capture_risk_down_events and (triggered_rd or is_crisis):
                risk_down_events.append({
                    "date": cur_date.strftime("%Y-%m-%d"),
                    "bar_idx": i,
                    "regime": regime,
                    "is_crisis": bool(is_crisis),
                    "triggered_rd": bool(triggered_rd),
                    "cohort_risk_down": bool(last_cohort_rd),
                    "raw_eq_target": round(tgt_eq_s, 4),
                    "prev_eq": round(curr_eq_s, 4),
                    "new_eq": round(sum(float(v) for k, v in w_ma_exec.items() if bt._is_multi_asset_equity_like(k) and v > 0), 4),
                    "vix": round(float(macro_state.get("vix", 0.0)), 2),
                    "breadth": round(g_breadth, 3),
                })

            next_hedge = float(bt._last_quadrant_telemetry.get("fx_hedge_ratio", 0.0))
            shadow_targets: Dict[str, Dict[str, float]] = {}
            w_ma_int, tgt_bkts, tgt_all, sf = _compute_signal_targets(
                cur_date, i, regime, is_crisis, w_ma_exec, shadow_targets,
            )
            cap_stats["etf_shortfall_sum"] += sf
            need_alphas_sig = (
                (swap_gate_fn is not None)
                or cfg.enable_net_gain_replacement_hurdle
                or str(cfg.e3_hurdle_mode).upper() != "NONE"
            )
            alphas_stk_sig = (
                alpha_resolver.get(cur_date, regime)
                if (need_alphas_sig and alpha_resolver is not None and not is_crisis and cfg.substitution_fraction > 1e-6)
                else {}
            )
            pending_queue.append({
                "signal_date": cur_date.strftime("%Y-%m-%d"),
                "sig_bar": i,
                "exec_bar": i + int(cfg.execution_lag) + int(cfg.extra_exec_lag_bars),
                "regime": regime,
                "is_crisis": is_crisis,
                "shadow": shadow_targets,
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
                    e5_half_step_pending = True
                    # V8 §5.1: clear pending confirmation state on irregular crisis rotation!
                    rd_b1_pending = False
                    rd_b1_pending_bar = None
                    rd_b1_pending_reasons = set()
                    rd_b1_expires_bar = None
                    rd_b2_pending = False
                    rd_b2_pending_bar = None
                    irregular_crisis_flag = True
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
        if capture_daily_eq_weights:
            held_eq_w = sum(
                float(current_holdings_arr[idx])
                for idx, m in enumerate(active_mkts)
                if bt._is_multi_asset_equity_like(m) and current_holdings_arr[idx] > 0
            )
            # V8 §4.1-§4.2: record matched bucket-equivalent equity exposure alongside residual MA & stock sleeve.
            v_now_eq = _virtual_ma_holdings()
            virtual_eq_w = sum(float(v) for k, v in v_now_eq.items() if bt._is_multi_asset_equity_like(k) and v > 0)
            actual_stk_eq_w = float(np.sum(np.maximum(0.0, current_holdings_arr[n_ma:]))) if n_stk > 0 else 0.0
            daily_eq_weights_rows.append({
                "date": cur_date.strftime("%Y-%m-%d"),
                "bar_idx": i,
                "held_eq_w": held_eq_w,
                "virtual_eq_w": virtual_eq_w,
                "actual_stk_eq_w": actual_stk_eq_w,
                "filled_today": bool(filled_today),
                "is_irregular_crisis_bar": bool(irregular_crisis_flag),
            })
        irregular_crisis_flag = False

        # 3) Evaluate today's returns (with open-gap separation when cfg.use_open_gap_timing=True!)
        eq_open = current_equity
        row_r = all_rets[i]
        # In V3 open-gap timing, avoid O(N) Python loop when no open prices match changed entries
        if cfg.use_open_gap_timing and filled_today:
            asset_contrib, fill_marks = _fill_pnl_and_marks(
                prev_holdings_before_fill, current_holdings_arr, row_r,
                all_gap_mat[i], all_oc_mat[i], all_has_open[i],
            )
            ma_ret_day = float(np.sum(asset_contrib[:n_ma]))
            stk_ret_day = float(np.sum(asset_contrib[n_ma:])) if n_stk > 0 else 0.0
        else:
            ma_ret_day = float(np.dot(current_holdings_arr[:n_ma], row_r[:n_ma]))
            stk_ret_day = float(np.dot(current_holdings_arr[n_ma:], row_r[n_ma:])) if n_stk > 0 else 0.0
        gross_day_ret = ma_ret_day + stk_ret_day + delist_drag

        fx_hedge_net = 0.0
        if str(cfg.e6_fx_hedge_mode).upper() != "UNHEDGED" and bt.enable_dynamic_fx_hedge and active_fx_hedge_ratio > 1e-4:
            row_fx_r = all_fx_rets[i]
            hedged_foreign_w = float(np.sum(current_holdings_arr[all_is_foreign])) * active_fx_hedge_ratio
            fx_pnl = -active_fx_hedge_ratio * float(np.dot(current_holdings_arr[all_is_foreign], row_fx_r[all_is_foreign]))
            swap_drag_annual = (max(0.0, us3m_prev_dec - 0.025) + (bt.fx_hedge_cost_bps_annual / 10_000.0)) * eff_mults["hedge"]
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
        ) * eff_mults["borrow"]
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

        if capture_pnl_series:
            daily_pnl_rows.append({
                "date": cur_date.strftime("%Y-%m-%d"),
                "eq_open": eq_open,
                "ma_ret": ma_ret_day,
                "stk_ret": stk_ret_day,
                "fx_hedge_ret": fx_hedge_net,
                "cash_ret": cash_day_ret,
                "borrow_drag": -borrow_cost_drag,
                "friction_drag": -friction_drag,
                "delist_drag": delist_drag,
                "net_ret": net_day_ret,
            })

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

        # 4) Next-day weight drift (exact NAV denominator in V3 mode!)
        if np.any(np.abs(current_holdings_arr) > 0.0):
            if cfg.use_open_gap_timing and filled_today:
                drifted_vals = fill_marks
            else:
                drifted_vals = current_holdings_arr * (1.0 + row_r)
            if cfg.use_unified_delisting_and_nav or debt_w > 0.0 or short_w > 0.0:
                inv_tot = 1.0 / max(1e-6, 1.0 + net_day_ret)
            else:
                tot_drifted = float(np.sum(drifted_vals)) + cash_w * (1.0 + rf_daily_bar)
                inv_tot = (1.0 / tot_drifted) if tot_drifted > 0 else 1.0
            pre_mark = current_holdings_arr
            current_holdings_arr = drifted_vals * inv_tot
            if stk_buckets:
                for bm, bd in list(stk_buckets.items()):
                    for sym, sw in list(bd.items()):
                        s_idx = sym_to_idx.get(sym)
                        if s_idx is not None:
                            pos = n_ma + s_idx
                            if cfg.use_open_gap_timing and filled_today:
                                # Keep aggregate source exposure equal to the marked position.
                                bd[sym] = sw * current_holdings_arr[pos] / pre_mark[pos] if pre_mark[pos] else 0.0
                            else:
                                bd[sym] = sw * (1.0 + float(row_r[pos])) * inv_tot
    finally:
        bt._inside_simulation = False

    if capture_substitution_ledger:
        _close_baskets(e2_open_baskets, n_bars - 1, shadow=False)

    cap_stats["post_end_unfilled_orders"] = len(pending_queue)

    # Compute forward 5/20/60d avoided-loss/missed-rally stats for E5 risk-down events
    if capture_risk_down_events and risk_down_events:
        nr_arr = np.asarray(daily_net_returns, dtype=np.float64)
        for ev in risk_down_events:
            bi = int(ev["bar_idx"])
            for h_rd in (5, 20, 60):
                end_i = min(len(nr_arr), bi + h_rd)
                if end_i > bi:
                    ev[f"fwd_{h_rd}d_port_pct"] = round((float(np.prod(1.0 + nr_arr[bi:end_i])) - 1.0) * 100.0, 3)

    used_dates = dates[:len(daily_net_equities)]
    equity_series = pd.Series(daily_net_equities, index=used_dates)
    gross_equity_series = pd.Series(daily_gross_equities, index=used_dates)
    net_ret_series = pd.Series(daily_net_returns, index=used_dates[1:])
    gross_ret_series = pd.Series(daily_gross_returns, index=used_dates[1:])
    turnover_series = pd.Series(turnover_records, index=used_dates[1:])
    friction_series = pd.Series(friction_records, index=used_dates[1:])
    friction_bps_series = pd.Series(friction_bps_records, index=used_dates[1:])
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
        "rd_mode_contract": rd_contract,
        "cost_multipliers_applied": eff_mults,
        "ma_friction_bps": round(tot_ma_fric_bps, 2),
        "stock_friction_bps": round(tot_stk_fric_bps, 2),
        "stock_cost_totals_krw": {k: round(v, 2) for k, v in stock_cost_totals_krw.items()},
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
        "adaptive_choices": e2_choices,
        "adaptive_observations": {k: len(v) for k, v in e2_bucket_hist.items()},
        "daily_targets_saved": daily_targets_saved if capture_daily_targets else None,
        "substitution_events": substitution_events if capture_substitution_ledger else None,
        "risk_down_events": risk_down_events if capture_risk_down_events else None,
        "risk_decisions": risk_decisions if capture_risk_decisions else None,
        "daily_pnl_rows": daily_pnl_rows if capture_pnl_series else None,
        "daily_eq_weights": daily_eq_weights_rows if capture_daily_eq_weights else None,
    }
    return res, telemetry


def find_first_diverging_date(
    res_a: BacktestSimulationResult,
    res_b: BacktestSimulationResult,
    tol: float = 1e-8,
) -> Dict[str, Any]:
    """Pinpoints exact first diverging date between two return series."""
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


def make_experiment_configs(*, v3_fixes: bool = False) -> List[ExperimentConfig]:
    """Standard pre-specified Experiment A (2x2), B, and C configurations."""
    v3_kw = {
        "use_open_gap_timing": v3_fixes,
        "use_raw_tradable_and_history": v3_fixes,
        "lock_untradable_holdings": v3_fixes,
        "use_unified_delisting_and_nav": v3_fixes,
        "use_per_order_post_scale_friction": v3_fixes,
    }
    return [
        ExperimentConfig(candidate_id="EXP_A_00_BASE", **v3_kw),
        ExperimentConfig(candidate_id="EXP_A_10_NODELAY_0", no_delay_risk_only=True, **v3_kw),
        ExperimentConfig(
            candidate_id="EXP_A_01_DELAY_50",
            substitution_fraction=0.50,
            eligible_buckets=CORE_5_AND_SECTORS,
            pruning_schedule_id="WF_EXPANDING_PURGE20",
            no_delay_risk_only=False,
            **v3_kw,
        ),
        ExperimentConfig(
            candidate_id="EXP_A_11_NODELAY_50",
            substitution_fraction=0.50,
            eligible_buckets=CORE_5_AND_SECTORS,
            pruning_schedule_id="WF_EXPANDING_PURGE20",
            no_delay_risk_only=True,
            **v3_kw,
        ),
        ExperimentConfig(
            candidate_id="EXP_B_NET_GAIN_HURDLE",
            substitution_fraction=0.50,
            eligible_buckets=CORE_5_AND_SECTORS,
            pruning_schedule_id="WF_EXPANDING_PURGE20",
            no_delay_risk_only=True,
            enable_net_gain_replacement_hurdle=True,
            replacement_horizon_days=24,
            **v3_kw,
        ),
        ExperimentConfig(
            candidate_id="EXP_C_NO_REDISTRIB_INCOMPLETE",
            substitution_fraction=0.50,
            eligible_buckets=CORE_5_AND_SECTORS,
            pruning_schedule_id="WF_EXPANDING_PURGE20",
            no_delay_risk_only=True,
            drop_incomplete_without_redistribute=True,
            min_ticker_history_bars=252,
            **v3_kw,
        ),
    ]
