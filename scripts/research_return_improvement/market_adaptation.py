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


def _session_date_str(val: Any) -> str:
    """Normalize date/timestamp (including intraday strings or TZ-aware ISO) to YYYY-MM-DD session key."""
    ts = pd.Timestamp(val)
    if pd.isna(ts):
        return ""
    return ts.strftime("%Y-%m-%d")


def _check_duplicate_session_market(breadth: pd.DataFrame) -> None:
    if breadth.empty:
        return
    d_keys = breadth["date"].map(_session_date_str)
    m_keys = breadth["market"].astype(str)
    dup_df = pd.DataFrame({"_d": d_keys, "_m": m_keys})
    if dup_df.duplicated(["_d", "_m"]).any():
        raise ValueError("Duplicate local market observation")


def run_local_state_machine(
    breadth: pd.DataFrame,
    strategy_key: str,
    want_fn: Any,
    *,
    factor: float = 0.8,
    confirm_bars: int = 1,
    skip_unstable: bool = False,
    reset_on_unknown: bool = False,
    strict: bool = True,
) -> dict[tuple[str, str], dict[str, float]]:
    """Shared session-deduped state machine for both single-strategy and annual rules (V9 §5.1).

    - Rejects duplicate `(session_date(date), market)` across both callers.
    - Deduplicates intraday `local_asof` timestamps sharing the same local session date so two
      intraday observations (e.g. 10:00 and 15:00) count as ONE session, never two confirmation bars.
    - Standardizes corrupt-timestamp handling (`strict=True` raises ValueError; `strict=False`
      resets market state to `(False, 0)` and halts new adjustment until re-confirmed).
    """
    if not np.isfinite(factor) or factor < 0.8 or factor > 1.2:
        raise ValueError(f"Adjustment factor out of [0.8, 1.2]: {factor}")
    if not isinstance(confirm_bars, (int, np.integer)) or confirm_bars < 1:
        raise ValueError(f"confirm_bars must be >= 1: {confirm_bars}")
    _check_duplicate_session_market(breadth)
    need = int(confirm_bars)
    src = mark_breadth_stability(breadth) if (skip_unstable and "unstable" not in breadth.columns) else breadth
    ordered = src.assign(_sort_dt=pd.to_datetime(src["date"], errors="coerce")).sort_values(
        ["market", "_sort_dt", "date"], kind="mergesort"
    )
    state_by_market: dict[str, tuple[bool, int]] = {}
    last_session: dict[str, pd.Timestamp] = {}
    last_year: dict[str, int] = {}
    result: dict[tuple[str, str], dict[str, float]] = {}
    for r in ordered.itertuples(index=False):
        mkt = str(r.market)
        trend = str(r.local_trend)
        is_unknown = trend not in {"BULL", "BEAR", "SIDEWAYS"} or pd.isna(r.n_symbols) or int(r.n_symbols) < 5
        if is_unknown:
            if reset_on_unknown:
                state_by_market[mkt] = (False, 0)
            continue
        dt = pd.Timestamp(r.date)
        prev = pd.Timestamp(r.local_asof) if pd.notna(r.local_asof) else pd.NaT
        dt_key = dt.strftime("%Y-%m-%d")
        if pd.isna(prev) or prev >= dt:
            state_by_market[mkt] = (False, 0)
            if strict:
                raise ValueError("Local session must be known before the signal")
            continue
        if dt.year < 2006:
            continue
        if dt - prev > pd.Timedelta(days=7):
            if reset_on_unknown:
                state_by_market[mkt] = (False, 0)
            continue
        prev_session = prev.normalize()
        last = last_session.get(mkt)
        if last is not None and prev_session < last:
            state_by_market[mkt] = (False, 0)
            if strict:
                raise ValueError("Local session moved backwards")
            continue
        if last_year.get(mkt) is not None and int(dt.year) != last_year[mkt]:
            # New calendar year rule boundary: reset confirmation streak.
            state_by_market[mkt] = (False, 0)
        last_year[mkt] = int(dt.year)
        active, streak = state_by_market.get(mkt, (False, 0))
        if skip_unstable and bool(getattr(r, "unstable", False)) and not active:
            state_by_market[mkt] = (False, 0)
            continue
        want = bool(want_fn(int(dt.year), mkt, trend))
        if last is not None and prev_session == last:
            # Same local session (holiday repeat or multiple intraday timestamps): hold state, never advance streak.
            if active and abs(float(factor) - 1.0) > 1e-12:
                result[(dt_key, mkt)] = {strategy_key: float(factor)}
            continue
        if last is not None and prev_session - last > pd.Timedelta(days=7):
            active, streak = False, 0
        last_session[mkt] = prev_session
        if need == 1:
            active, streak = want, 0
        elif want != active:
            streak += 1
            if streak >= need:
                active, streak = want, 0
        else:
            streak = 0
        state_by_market[mkt] = (active, streak)
        if active and abs(float(factor) - 1.0) > 1e-12:
            result[(dt_key, mkt)] = {strategy_key: float(factor)}
    return result


def single_strategy_local_adjustments(
    breadth: pd.DataFrame,
    strategy_key: str,
    *,
    factor: float = 0.8,
    confirm_bars: int = 1,
    skip_unstable: bool = False,
    reset_on_unknown: bool = False,
    strict: bool = True,
) -> dict[tuple[str, str], dict[str, float]]:
    """One-at-a-time local-regime discount with symmetric confirmation hysteresis (V5 §7.2 #2-#3, V7 §4.4, V9 §5.1).

    - Delegates to `run_local_state_machine` so single-strategy and annual rules share identical
      session-ID deduplication, duplicate rejection, and corrupt-timestamp handling.
    """
    if strategy_key not in SINGLE_STRATEGY_LOCAL_RULES:
        raise ValueError(f"Unsupported single-strategy local rule: {strategy_key}")
    discount_when = set(SINGLE_STRATEGY_LOCAL_RULES[strategy_key]["discount_when"])
    return run_local_state_machine(
        breadth,
        strategy_key,
        lambda _yr, _mkt, trend: trend in discount_when,
        factor=factor,
        confirm_bars=confirm_bars,
        skip_unstable=skip_unstable,
        reset_on_unknown=reset_on_unknown,
        strict=strict,
    )
