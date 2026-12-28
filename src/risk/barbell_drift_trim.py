"""
src/risk/barbell_drift_trim.py — Validated SHADOW_ONLY Helpers for Drift Trimming & Hybrid Rank Blending.

1. `compute_daily_drift_trim_orders`:
   Implements the validated `DAILY_1_20X_TO_1_00X` single-stock drift-trimming rule
   (observed max weight reduced from 16.01% -> 13.37% on W10_K26_V35 and 19.15% -> 16.06%
   on W12_K10_V35 with only 3 trims / +2.2~2.6 bps friction over 26.5 years, avoiding the
   133~192-trade churn of DAILY_1_00X_HARD_CAP).

2. `blend_rank_percentile_scores`:
   Opt-in causal rank-percentile blender for `ENGINE_BASE_ALPHA` + `CatBoostRanker(YetiRank)`
   (or `XGBRanker+CatBoostRanker`) hybrid experiments (3C1: +1.58~1.67%p CAGR at 1.5x cost stress
   with +0.34~0.55x turnover delta, p=0.943~0.945 vs ENGINE_RAW). Does NOT alter default weights.

3. `apply_causal_ema_smoothing` / `smooth_score_panel_ema`:
   Validated by Next-Gen Exp 1 (`ENG65_BASECAT35_EMA05`, `alpha=0.50`):
   1x 19.66%/SR 1.14, 1.5x 19.21%/SR 1.11 vs ENGINE_RAW 16.64%/SR 0.96
   (`delta_SR = +0.1561`, 95% CI `[+0.0107, +0.3009]`, `p = 0.9825`, `significant_gt_0 = True`,
   turnover `-1.05x`, friction `-215.0 bps`). Opt-in only; does NOT alter live defaults.
"""

from __future__ import annotations

import math
from typing import Dict, Mapping, Optional

import pandas as pd


def compute_daily_drift_trim_orders(
    current_weights: Mapping[str, float],
    max_stock_weight: float,
    *,
    trigger_mult: float = 1.20,
    target_mult: float = 1.00,
    min_trade_weight: float = 1e-4,
    locked_symbols: Optional[set[str]] = None,
) -> Dict[str, float]:
    """Return symbol -> weight_to_sell for positions drifting past `trigger_mult * max_stock_weight`.

    Designed to be evaluated at day T close and executed at day T+1 close (strictly causal).
    """
    cap = float(max_stock_weight)
    if not (math.isfinite(cap) and cap > 0.0):
        raise ValueError(f"max_stock_weight must be positive finite, got {max_stock_weight!r}")
    if trigger_mult < target_mult or target_mult <= 0.0:
        raise ValueError(f"Invalid multipliers: trigger_mult={trigger_mult}, target_mult={target_mult}")

    trig_cap = cap * float(trigger_mult)
    tgt_cap = cap * float(target_mult)
    locked = locked_symbols or set()
    sells: Dict[str, float] = {}
    for sym, raw_w in current_weights.items():
        if sym in locked:
            continue
        w = float(raw_w)
        if not (math.isfinite(w) and w > trig_cap):
            continue
        excess = w - tgt_cap
        if excess > float(min_trade_weight):
            sells[str(sym)] = excess
    return sells


def blend_rank_percentile_scores(
    engine_scores: Mapping[str, float],
    ml_rank_scores: Mapping[str, float],
    *,
    ml_weight: float = 0.25,
    scale_low: float = 0.05,
    scale_high: float = 0.95,
) -> Dict[str, float]:
    """Monotonically map both score dictionaries onto [scale_low, scale_high] rank percentiles and blend.

    Symbols missing from `ml_rank_scores` keep their normalized engine score (no fabricated neutral fill).
    """
    wm = float(ml_weight)
    if not (0.0 <= wm <= 1.0):
        raise ValueError(f"ml_weight must be in [0, 1], got {ml_weight!r}")
    if not engine_scores:
        return {}

    eng_s = pd.Series(
        {str(k): float(v) for k, v in engine_scores.items() if v is not None and math.isfinite(float(v))},
        dtype=float,
    )
    if eng_s.empty:
        return {}
    span = float(scale_high - scale_low)
    eng_pct = (float(scale_low) + span * eng_s.rank(pct=True, method="average")).clip(scale_low, scale_high)
    if wm <= 0.0 or not ml_rank_scores:
        return {k: float(v) for k, v in eng_pct.items()}

    ml_s = pd.Series(
        {str(k): float(v) for k, v in ml_rank_scores.items() if k in eng_pct.index and v is not None and math.isfinite(float(v))},
        dtype=float,
    )
    ml_pct = (
        (float(scale_low) + span * ml_s.rank(pct=True, method="average")).clip(scale_low, scale_high)
        if not ml_s.empty
        else pd.Series(dtype=float)
    )
    we = 1.0 - wm
    out: Dict[str, float] = {}
    for sym, ev in eng_pct.items():
        if sym in ml_pct.index:
            out[sym] = float(we * ev + wm * float(ml_pct.loc[sym]))
        else:
            out[sym] = float(ev)
    return out


def apply_causal_ema_smoothing(
    current_scores: Mapping[str, float],
    prev_ema_scores: Optional[Mapping[str, float]] = None,
    *,
    alpha: float = 0.50,
) -> Dict[str, float]:
    """One-step strictly causal per-symbol EMA smoothing (`adjust=False` recurrence).

    For continuing symbols: `ema_t = alpha * score_t + (1 - alpha) * ema_{t-1}`.
    Newly entering symbols initialize at `score_t` (no neutral fill or lookback bias).
    """
    a = float(alpha)
    if not (math.isfinite(a) and 0.0 < a <= 1.0):
        raise ValueError(f"alpha must be in (0, 1], got {alpha!r}")
    if not current_scores:
        return {}

    prev = prev_ema_scores or {}
    one_minus_a = 1.0 - a
    out: Dict[str, float] = {}
    for sym, raw_v in current_scores.items():
        if raw_v is None:
            continue
        cur = float(raw_v)
        if not math.isfinite(cur):
            continue
        key = str(sym)
        pv = prev.get(key, prev.get(sym))
        if pv is not None:
            pf = float(pv)
            if math.isfinite(pf):
                out[key] = float(a * cur + one_minus_a * pf)
                continue
        out[key] = cur
    return out


def smooth_score_panel_ema(
    scores_df: pd.DataFrame,
    score_col: str,
    *,
    alpha: float = 0.50,
    date_col: str = "date",
    symbol_col: str = "symbol",
) -> pd.Series:
    """Strictly causal per-symbol EMA (`ewm(alpha=alpha, adjust=False).mean()`) aligned to `scores_df.index`."""
    a = float(alpha)
    if not (math.isfinite(a) and 0.0 < a <= 1.0):
        raise ValueError(f"alpha must be in (0, 1], got {alpha!r}")
    if scores_df.empty:
        return pd.Series(dtype=float, index=scores_df.index)
    ordered = scores_df[[date_col, symbol_col, score_col]].sort_values([symbol_col, date_col], kind="mergesort")
    smoothed = ordered.groupby(symbol_col, sort=False)[score_col].transform(
        lambda s: pd.to_numeric(s, errors="coerce").ewm(alpha=a, adjust=False).mean()
    )
    return smoothed.reindex(scores_df.index)


def blend_staggered_satellite_cohorts(
    cohort_history: list[Mapping[str, float]],
    new_target_weights: Mapping[str, float],
    *,
    n_cohorts: int = 4,
    crisis_derisk_flush_ratio: float = 0.50,
    min_weight: float = 1e-5,
) -> tuple[Dict[str, float], list[Dict[str, float]]]:
    """Average `n_cohorts` staggered Satellite rebalance sleeves with asymmetric de-risk flush.

    Reduces single-day rebalance timing luck and market impact while flushing all cohorts
    immediately if target gross drops below `crisis_derisk_flush_ratio * prev_avg_gross`.
    """
    k = max(1, int(n_cohorts))
    clean_new = {
        str(sym): float(w)
        for sym, w in new_target_weights.items()
        if w is not None and math.isfinite(float(w)) and float(w) > 0.0
    }
    clean_hist = [
        {str(s): float(v) for s, v in h.items() if math.isfinite(float(v)) and float(v) > 0.0}
        for h in cohort_history[-(k - 1):]
        if h
    ] if k > 1 else []

    if clean_hist:
        prev_gross = sum(sum(h.values()) for h in clean_hist) / float(len(clean_hist))
    else:
        prev_gross = 0.0
    new_gross = sum(clean_new.values())

    # Asymmetric de-risk flush prevents slow cohort lag during sudden crashes
    if k > 1 and prev_gross > 0.10 and new_gross <= prev_gross * float(crisis_derisk_flush_ratio):
        updated_hist = [dict(clean_new) for _ in range(k)]
        return dict(clean_new), updated_hist

    updated_hist = (clean_hist + [dict(clean_new)])[-k:]
    all_syms = sorted({s for h in updated_hist for s in h})
    denom = float(len(updated_hist))
    avg_w: Dict[str, float] = {}
    for sym in all_syms:
        val = sum(h.get(sym, 0.0) for h in updated_hist) / denom
        if val >= float(min_weight):
            avg_w[sym] = round(val, 6)
    return avg_w, updated_hist
