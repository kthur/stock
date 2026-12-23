"""Local breadth, measured on raw sessions, and research-only stock factor adjustments."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from scripts.research_return_improvement.config import CORE_5

TREND = ("vcp_rule", "mq_factor", "range_expansion_breakout")
REVERSION = ("stat_arb", "short_term_reversal", "dual_correction")

# V5 §7.2 #2: One-at-a-time local-regime discount predicates (True => apply discount factor).
# Note: short_term_reversal (14) and dual_correction (35) use BEAR as the observable daily proxy
# for "stabilization unconfirmed" / "anchor break" until tick/VWAP-level event series exist.
SINGLE_STRATEGY_LOCAL_RULES: dict[str, dict[str, Any]] = {
    "vcp_rule": {"discount_when": ("SIDEWAYS", "BEAR"), "basis": "NON_BULL_LOCAL_TREND"},
    "range_expansion_breakout": {"discount_when": ("SIDEWAYS", "BEAR"), "basis": "NON_BULL_LOCAL_TREND"},
    "mq_factor": {"discount_when": ("SIDEWAYS",), "basis": "SIDEWAYS_LOCAL_TREND"},
    "stat_arb": {"discount_when": ("BULL", "BEAR"), "basis": "NON_SIDEWAYS_LOCAL_TREND"},
    "short_term_reversal": {"discount_when": ("BEAR",), "basis": "BEAR_STABILIZATION_UNCONFIRMED_PROXY"},
    "dual_correction": {"discount_when": ("BEAR",), "basis": "BEAR_ANCHOR_BREAK_PROXY"},
}


def local_breadth(panel: Any, decisions: list[pd.Timestamp]) -> pd.DataFrame:
    """At each decision, use the latest *prior* observed local session and active listings.

    Each symbol needs 200 actual closes. Never roll through holidays using carried marks.
    Thin or stale markets are kept as unknown so the denominator is observable.
    """
    rows = []
    decisions = sorted(set(pd.Timestamp(t) for t in decisions))
    active = {t: set(panel.get_active_symbols(t)) for t in decisions}
    for market in CORE_5:
        syms = [s for s in panel.symbols if panel.market_map.get(s) == market]
        series = {}
        for s in syms:
            close = pd.to_numeric(panel.price_tensor[s]["close"], errors="coerce").sort_index()
            close = close[np.isfinite(close) & (close > 0)]
            meta = getattr(panel, "delisting_registry", {}).get(s)
            if meta is not None:
                close = close.loc[close.index >= meta.listing_date]
                if meta.delisting_date is not None:
                    close = close.loc[close.index < meta.delisting_date]
            series[s] = close - close.rolling(200, min_periods=200).mean()
        panel_diff = pd.DataFrame(series).sort_index()
        sessions = panel_diff.index
        for dt in decisions:
            pos = int(sessions.searchsorted(dt)) - 1
            prev = sessions[pos] if pos >= 0 else pd.NaT
            eligible = [s for s in syms if s in active[dt]]
            diff = panel_diff.iloc[pos][eligible].dropna() if pos >= 0 else pd.Series(dtype=float)
            enough = len(diff) >= 5 and dt - prev <= pd.Timedelta(days=7)
            k_above = int((diff > 0).sum()) if len(diff) > 0 else 0
            n_obs = len(diff)
            breadth = float(k_above / n_obs) if enough else np.nan
            trend = "UNKNOWN"
            unstable = False
            if enough:
                trend = "BULL" if breadth >= 0.55 else ("BEAR" if breadth < 0.35 else "SIDEWAYS")
                if n_obs - 1 < 5:
                    unstable = True
                else:
                    def _cls_b(val: float) -> str:
                        return "BULL" if val >= 0.55 else ("BEAR" if val < 0.35 else "SIDEWAYS")
                    if k_above >= 1 and _cls_b((k_above - 1) / (n_obs - 1)) != trend:
                        unstable = True
                    if k_above < n_obs and _cls_b(k_above / (n_obs - 1)) != trend:
                        unstable = True
            rows.append({
                "date": dt.strftime("%Y-%m-%d"), "market": market,
                "local_asof": prev.strftime("%Y-%m-%d") if pd.notna(prev) else None,
                "local_breadth_200d": breadth, "local_trend": trend,
                "n_symbols": n_obs, "n_above": k_above, "unstable": bool(unstable),
            })
    return pd.DataFrame(rows)


def local_adjustments(breadth: pd.DataFrame, mode: str) -> dict[tuple[str, str], dict[str, float]]:
    """Apply a relative discount, never an override of eligibility or total portfolio risk."""
    if mode not in {"trend", "reversion", "both"}:
        raise ValueError(f"Unknown adaptation: {mode}")
    if breadth.duplicated(["date", "market"]).any():
        raise ValueError("Duplicate local market observation")
    result = {}
    for r in breadth.itertuples():
        if r.local_trend not in {"BULL", "BEAR", "SIDEWAYS"} or r.n_symbols < 5:
            continue
        dt, prev = pd.Timestamp(r.date), pd.Timestamp(r.local_asof)
        if pd.isna(prev) or prev >= dt:
            raise ValueError("Local session must be known before the signal")
        if dt.year < 2006 or dt - prev > pd.Timedelta(days=7):
            continue
        discount = {}
        if mode in {"trend", "both"} and r.local_trend != "BULL":
            discount.update(dict.fromkeys(TREND, 0.8))
        if mode in {"reversion", "both"} and r.local_trend != "SIDEWAYS":
            discount.update(dict.fromkeys(REVERSION, 0.8))
        if discount:
            result[dt.strftime("%Y-%m-%d"), r.market] = discount
    return result


def mark_breadth_stability(breadth: pd.DataFrame) -> pd.DataFrame:
    """Annotate any breadth DataFrame with leave-one-symbol-out `unstable` flag (V7 §4.1)."""
    out = breadth.copy()
    flags: list[bool] = []
    def _cls(val: float) -> str:
        return "BULL" if val >= 0.55 else ("BEAR" if val < 0.35 else "SIDEWAYS")
    for r in out.itertuples():
        trend = str(getattr(r, "local_trend", "UNKNOWN"))
        n_obs = getattr(r, "n_symbols", 0)
        br = getattr(r, "local_breadth_200d", np.nan)
        if trend not in {"BULL", "SIDEWAYS", "BEAR"} or pd.isna(n_obs) or int(n_obs) < 5 or pd.isna(br):
            flags.append(False)
            continue
        n_i = int(n_obs)
        if n_i - 1 < 5:
            flags.append(True)
            continue
        k_i = int(getattr(r, "n_above")) if hasattr(r, "n_above") and pd.notna(getattr(r, "n_above")) else int(round(float(br) * n_i))
        flip_dn = k_i >= 1 and _cls((k_i - 1) / (n_i - 1)) != trend
        flip_up = k_i < n_i and _cls(k_i / (n_i - 1)) != trend
        flags.append(bool(flip_dn or flip_up))
    out["unstable"] = flags
    return out


def single_strategy_local_adjustments(
    breadth: pd.DataFrame,
    strategy_key: str,
    *,
    factor: float = 0.8,
    confirm_bars: int = 1,
    skip_unstable: bool = False,
    reset_on_unknown: bool = False,
) -> dict[tuple[str, str], dict[str, float]]:
    """One-at-a-time local-regime discount with symmetric confirmation hysteresis (V5 §7.2 #2-#3, V7 §4.4).

    - `UNKNOWN`, `n_symbols < 5`, or stale (`date - local_asof > 7d`) observations do NOT trigger
      a new discount and do NOT advance the confirmation streak (and release back to R3 when `reset_on_unknown=True`).
    - When `skip_unstable=True`, leave-one-symbol-out unstable observations do NOT start a new discount.
    - When `confirm_bars >= 2`, both entering and exiting the discounted state require
      `confirm_bars` distinct observed local sessions opposing the current state.
      Repeated holiday marks hold the confirmed state and never advance the streak.
    """
    if strategy_key not in SINGLE_STRATEGY_LOCAL_RULES:
        raise ValueError(f"Unsupported single-strategy local rule: {strategy_key}")
    if not np.isfinite(factor) or factor < 0.8 or factor > 1.2:
        raise ValueError(f"Adjustment factor out of [0.8, 1.2]: {factor}")
    if not isinstance(confirm_bars, (int, np.integer)) or confirm_bars < 1:
        raise ValueError(f"confirm_bars must be >= 1: {confirm_bars}")
    if breadth.duplicated(["date", "market"]).any():
        raise ValueError("Duplicate local market observation")
    need = int(confirm_bars)
    discount_when = set(SINGLE_STRATEGY_LOCAL_RULES[strategy_key]["discount_when"])
    src = mark_breadth_stability(breadth) if (skip_unstable and "unstable" not in breadth.columns) else breadth
    ordered = src.sort_values(["market", "date"], kind="mergesort")
    state_by_market: dict[str, tuple[bool, int]] = {}
    last_session: dict[str, pd.Timestamp] = {}
    last_year: dict[str, int] = {}
    result: dict[tuple[str, str], dict[str, float]] = {}
    for r in ordered.itertuples():
        is_unknown = r.local_trend not in {"BULL", "BEAR", "SIDEWAYS"} or pd.isna(r.n_symbols) or r.n_symbols < 5
        if is_unknown:
            if reset_on_unknown:
                state_by_market[r.market] = (False, 0)
            continue
        dt, prev = pd.Timestamp(r.date), pd.Timestamp(r.local_asof)
        if pd.isna(prev) or prev >= dt:
            if reset_on_unknown:
                state_by_market[r.market] = (False, 0)
            raise ValueError("Local session must be known before the signal")
        if dt.year < 2006:
            continue
        if dt - prev > pd.Timedelta(days=7):
            if reset_on_unknown:
                state_by_market[r.market] = (False, 0)
            continue
        if last_year.get(r.market) is not None and int(dt.year) != last_year[r.market]:
            # New calendar year rule boundary: reset confirmation streak.
            state_by_market[r.market] = (False, 0)
        last_year[r.market] = int(dt.year)
        active, streak = state_by_market.get(r.market, (False, 0))
        if skip_unstable and bool(getattr(r, "unstable", False)) and not active:
            # V7 §4.4 #3: do not start a new adjustment on a leave-one-out unstable observation.
            state_by_market[r.market] = (False, 0)
            continue
        want = r.local_trend in discount_when
        last = last_session.get(r.market)
        if last is not None and prev < last:
            if reset_on_unknown:
                state_by_market[r.market] = (False, 0)
            raise ValueError("Local session moved backwards")
        if prev == last:
            if active and abs(float(factor) - 1.0) > 1e-12:
                result[(dt.strftime("%Y-%m-%d"), r.market)] = {strategy_key: float(factor)}
            continue
        if last is not None and prev - last > pd.Timedelta(days=7):
            active, streak = False, 0
        last_session[r.market] = prev
        if need == 1:
            active, streak = want, 0
        elif want != active:
            streak += 1
            if streak >= need:
                active, streak = want, 0
        else:
            streak = 0
        state_by_market[r.market] = (active, streak)
        if active and abs(float(factor) - 1.0) > 1e-12:
            result[(dt.strftime("%Y-%m-%d"), r.market)] = {strategy_key: float(factor)}
    return result
