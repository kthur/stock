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
