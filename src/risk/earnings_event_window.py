"""
src/risk/earnings_event_window.py — Causal Earnings Calendar Blackout & PEAD Event Window.

Pure Layer 6 (`risk`) module (`SHADOW_ONLY`, opt-in). Separates two distinct earnings effects:
  1. **Pre-earnings blackout (`[-pre_blackout_days, 0]`)**: blocks *new discretionary entries/adds*
     immediately before scheduled earnings announcements to avoid unnecessary overnight gap risk
     (existing core winners may be held or capped; never forces blind liquidation).
  2. **Post-earnings announcement drift (`[+1, +post_drift_days]`)**: surfaces strictly causal
     (`announcement_date < as_of_date`) surprise/gap-drift scores for optional secondary tilt.

Honest causality contract:
  - Future announcement *results* (EPS actual / surprise / post-earnings return) are strictly
    ignored unless `announcement_date < as_of_date`.
  - Scheduled future dates are only consulted for pre-earnings blackout (public calendar info).
"""

from __future__ import annotations

import math
from typing import Dict, Mapping, Optional, Tuple

import pandas as pd


def classify_earnings_event_windows(
    earnings_events: pd.DataFrame,
    as_of_date: str,
    *,
    pre_blackout_days: int = 3,
    post_drift_days: int = 20,
) -> Dict[str, object]:
    """Classify symbols into pre-earnings blackout vs causal post-earnings PEAD drift windows.

    Expected columns: `symbol`, `announcement_date` (YYYY-MM-DD), optional `surprise_z` or
    `post_gap_ret` (used ONLY strictly when `announcement_date < as_of_date`).
    """
    if earnings_events is None or earnings_events.empty:
        return {
            "status": "UNAVAILABLE_NO_CALENDAR",
            "blackout_symbols": [],
            "pead_scores": {},
            "pead_active_count": 0,
        }
    if not {"symbol", "announcement_date"}.issubset(earnings_events.columns):
        return {
            "status": "UNAVAILABLE_BAD_SCHEMA",
            "blackout_symbols": [],
            "pead_scores": {},
            "pead_active_count": 0,
        }

    as_ts = pd.Timestamp(as_of_date).normalize()
    pre_d = max(0, int(pre_blackout_days))
    post_d = max(1, int(post_drift_days))

    work = earnings_events.copy()
    work["_sym"] = work["symbol"].astype(str).str.strip().str.upper()
    work["_dt"] = pd.to_datetime(work["announcement_date"], errors="coerce").dt.normalize()
    work = work.dropna(subset=["_dt"])

    blackout: set[str] = set()
    pead_num: Dict[str, Tuple[float, int]] = {}

    has_sz = "surprise_z" in work.columns
    has_gap = "post_gap_ret" in work.columns

    for _, row in work.iterrows():
        sym = str(row["_sym"])
        ev_dt = pd.Timestamp(row["_dt"])
        days_since = int((as_ts - ev_dt).days)

        # Upcoming scheduled earnings (0 <= ev_dt - as_ts <= pre_d) -> blackout new adds
        if -pre_d <= days_since <= 0:
            blackout.add(sym)
            continue

        # Strictly past earnings (1 <= days_since <= post_d) -> causal PEAD drift
        if 1 <= days_since <= post_d and (has_sz or has_gap):
            sz_val: Optional[float] = None
            if has_sz and pd.notna(row["surprise_z"]):
                fv = float(row["surprise_z"])
                if math.isfinite(fv):
                    sz_val = max(-4.0, min(4.0, fv))
            gap_val: Optional[float] = None
            if has_gap and pd.notna(row["post_gap_ret"]):
                gv = float(row["post_gap_ret"])
                if math.isfinite(gv):
                    gap_val = max(-0.40, min(0.40, gv))

            if sz_val is None and gap_val is None:
                continue
            # Combined normalized PEAD signal decayed linearly over post_drift_days
            decay = max(0.0, 1.0 - (days_since - 1) / float(post_d))
            raw_sig = (
                (0.65 * (sz_val / 2.0) + 0.35 * (gap_val / 0.08))
                if (sz_val is not None and gap_val is not None)
                else ((sz_val / 2.0) if sz_val is not None else (gap_val / 0.08))
            )
            eff_sig = float(max(-1.5, min(1.5, raw_sig)) * decay)
            prev = pead_num.get(sym)
            if prev is None or days_since < prev[1]:
                pead_num[sym] = (eff_sig, days_since)

    pead_scores = {k: round(v[0], 6) for k, v in sorted(pead_num.items())}
    return {
        "status": "OK",
        "as_of_date": str(as_ts.date()),
        "blackout_symbols": sorted(blackout),
        "pead_scores": pead_scores,
        "pead_active_count": len(pead_scores),
    }


def apply_earnings_blackout_to_targets(
    current_weights: Mapping[str, float],
    target_weights: Mapping[str, float],
    blackout_symbols: set[str] | list[str] | tuple[str, ...],
    *,
    allow_risk_reducing_sells: bool = True,
) -> Dict[str, float]:
    """Hold current weight for symbols inside pre-earnings blackout instead of initiating/adding."""
    blk = {str(s).strip().upper() for s in blackout_symbols}
    all_syms = sorted({str(k).strip().upper() for k in current_values_keys(current_weights, target_weights)})
    out: Dict[str, float] = {}
    for sym in all_syms:
        cw = float(current_weights.get(sym, 0.0))
        tw = float(target_weights.get(sym, 0.0))
        if sym in blk:
            if tw > cw:
                out[sym] = cw  # block new entry or increase into imminent earnings gap
            elif tw < cw and not allow_risk_reducing_sells:
                out[sym] = cw
            else:
                out[sym] = tw
        else:
            out[sym] = tw
    return {k: v for k, v in out.items() if abs(v) > 1e-8}


def current_values_keys(a: Mapping[str, float], b: Mapping[str, float]) -> set[str]:
    return set(a.keys()) | set(b.keys())
