"""Local breadth, measured on raw sessions, and research-only stock factor adjustments."""
from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from scripts.research_return_improvement.config import CORE_5

MARKET_TIMEZONES: dict[str, str] = {
    "KOSPI": "Asia/Seoul",
    "KOSDAQ": "Asia/Seoul",
    "KONEX": "Asia/Seoul",
    "SP500": "America/New_York",
    "NASDAQ": "America/New_York",
    "RUSSELL2000": "America/New_York",
    "JAPAN_TSE": "Asia/Tokyo",
}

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


def _session_date_str(val: Any, *, market: str | None = None) -> str:
    """Normalize date/timestamp to exchange-local YYYY-MM-DD session key (V10 §5.1)."""
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return ""
    try:
        ts = pd.Timestamp(val)
    except Exception:
        return str(val).strip()
    if pd.isna(ts):
        return ""
    if ts.tzinfo is not None and ts.utcoffset() is not None:
        tz_name = MARKET_TIMEZONES.get(str(market or "").upper(), "UTC")
        ts = ts.tz_convert(ZoneInfo(tz_name))
    return ts.strftime("%Y-%m-%d")


def _parse_session_ts(val: Any, *, market: str) -> tuple[bool, bool, pd.Timestamp | None, str]:
    """Parse observation/decision timestamp into (ok, is_tz_aware, cmp_ts, local_session_key)."""
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return False, False, None, ""
    if isinstance(val, str) and not val.strip():
        return False, False, None, ""
    try:
        ts = pd.Timestamp(val)
    except Exception:
        return False, False, None, ""
    if pd.isna(ts):
        return False, False, None, ""
    if ts.tzinfo is not None and ts.utcoffset() is not None:
        ts_utc = ts.tz_convert("UTC")
        tz_name = MARKET_TIMEZONES.get(str(market or "").upper(), "UTC")
        local_key = ts_utc.tz_convert(ZoneInfo(tz_name)).strftime("%Y-%m-%d")
        return True, True, ts_utc, local_key
    return True, False, ts, ts.strftime("%Y-%m-%d")


def _check_duplicate_session_market(breadth: pd.DataFrame) -> None:
    if breadth.empty:
        return
    d_keys = [_session_date_str(d, market=str(m)) for d, m in zip(breadth["date"], breadth["market"])]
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
    """Shared exchange-session-deduped state machine (V9 §5.1, V10 §5.1).

    - Rejects duplicate `(exchange_session_date(date), market)` across both callers.
    - Converts TZ-aware `local_asof` to exchange-local timezone before deriving session ID so
      KST `15:30+09:00` and UTC `06:30Z` collapse to ONE session, never two confirmation bars.
    - Rejects mixed naive/TZ-aware streams and unparseable timestamps without `TypeError`/`DateParseError`
      (`strict=True` raises `ValueError`; `strict=False` resets state to `(False, 0)` and halts new adjustment).
    """
    if not np.isfinite(factor) or factor < 0.8 or factor > 1.2:
        raise ValueError(f"Adjustment factor out of [0.8, 1.2]: {factor}")
    if not isinstance(confirm_bars, (int, np.integer)) or confirm_bars < 1:
        raise ValueError(f"confirm_bars must be >= 1: {confirm_bars}")
    _check_duplicate_session_market(breadth)
    need = int(confirm_bars)
    src = mark_breadth_stability(breadth) if (skip_unstable and "unstable" not in breadth.columns) else breadth
    sort_keys = []
    for d_v, m_v in zip(src["date"], src["market"]):
        ok_d, aw_d, ts_d, _ = _parse_session_ts(d_v, market=str(m_v))
        if not ok_d or ts_d is None:
            sort_keys.append(pd.NaT)
        else:
            sort_keys.append(ts_d.tz_convert("UTC").tz_localize(None) if aw_d else ts_d)
    ordered = src.assign(_sort_dt=sort_keys).sort_values(
        ["market", "_sort_dt", "date"], kind="mergesort"
    )
    state_by_market: dict[str, tuple[bool, int]] = {}
    last_session_key: dict[str, str] = {}
    last_session_ts: dict[str, pd.Timestamp] = {}
    last_tz_mode: dict[str, bool] = {}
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
        ok_dt, aw_dt, dt_ts, dt_key = _parse_session_ts(r.date, market=mkt)
        if not ok_dt or dt_ts is None:
            state_by_market[mkt] = (False, 0)
            if strict:
                raise ValueError("Unparseable decision date")
            continue
        ok_prev, aw_prev, prev_ts, prev_key = _parse_session_ts(r.local_asof, market=mkt)
        if not ok_prev or prev_ts is None:
            state_by_market[mkt] = (False, 0)
            if strict:
                raise ValueError("Local session must be known before the signal")
            continue
        if aw_dt != aw_prev:
            # Mix of naive and TZ-aware between date and local_asof -> compare strictly in explicit schema or reset
            if aw_dt and not aw_prev:
                state_by_market[mkt] = (False, 0)
                if strict:
                    raise ValueError("Mixed naive and timezone-aware local session")
                continue
            # Naive decision date paired with TZ-aware local_asof: compare exchange-local date only if strictly earlier,
            # otherwise never silently attach a timezone to the naive timestamp.
            dt_cmp = pd.Timestamp(dt_key)
            prev_cmp_date = pd.Timestamp(prev_key)
            if prev_cmp_date >= dt_cmp:
                state_by_market[mkt] = (False, 0)
                if strict:
                    raise ValueError("Local session must be known before the signal")
                continue
            age_delta = dt_cmp - prev_cmp_date
        else:
            if prev_ts >= dt_ts:
                state_by_market[mkt] = (False, 0)
                if strict:
                    raise ValueError("Local session must be known before the signal")
                continue
            age_delta = dt_ts - prev_ts
        prev_mode = last_tz_mode.get(mkt)
        if prev_mode is not None and prev_mode != aw_prev:
            state_by_market[mkt] = (False, 0)
            if strict:
                raise ValueError("Mixed naive and timezone-aware local session")
            continue
        dt_year = int(dt_key[:4])
        if dt_year < 2006:
            continue
        # V11 §3.2: reject non-trading weekend sessions (Sat/Sun) in exchange-local calendar.
        try:
            if pd.Timestamp(prev_key).weekday() >= 5:
                state_by_market[mkt] = (False, 0)
                if strict:
                    raise ValueError(f"Non-trading weekend session: {prev_key}")
                continue
        except ValueError:
            raise
        except Exception:
            state_by_market[mkt] = (False, 0)
            if strict:
                raise ValueError("Unparseable local session date")
            continue
        # V11 §3.2: enforce received_at <= decision_at when receipt timestamp column is supplied.
        rec_raw = getattr(r, "local_received_at", None)
        if rec_raw is None:
            rec_raw = getattr(r, "received_at", None)
        if rec_raw is not None and not (isinstance(rec_raw, float) and np.isnan(rec_raw)) and str(rec_raw).strip() != "":
            ok_rec, aw_rec, rec_ts, rec_key = _parse_session_ts(rec_raw, market=mkt)
            if not ok_rec or rec_ts is None:
                state_by_market[mkt] = (False, 0)
                if strict:
                    raise ValueError("Unparseable observation received_at")
                continue
            if aw_rec and aw_dt:
                if rec_ts > dt_ts:
                    state_by_market[mkt] = (False, 0)
                    if strict:
                        raise ValueError("Observation received after decision")
                    continue
            elif (not aw_rec) and (not aw_dt):
                if rec_ts > dt_ts:
                    state_by_market[mkt] = (False, 0)
                    if strict:
                        raise ValueError("Observation received after decision")
                    continue
            elif aw_rec and not aw_dt:
                if pd.Timestamp(rec_key) > pd.Timestamp(dt_key):
                    state_by_market[mkt] = (False, 0)
                    if strict:
                        raise ValueError("Observation received after decision")
                    continue
            else:
                state_by_market[mkt] = (False, 0)
                if strict:
                    raise ValueError("Mixed naive and timezone-aware received_at")
                continue
        if age_delta > pd.Timedelta(days=7):
            if reset_on_unknown:
                state_by_market[mkt] = (False, 0)
            continue
        last_key = last_session_key.get(mkt)
        last_ts = last_session_ts.get(mkt)
        if last_key is not None and prev_key < last_key:
            state_by_market[mkt] = (False, 0)
            if strict:
                raise ValueError("Local session moved backwards")
            continue
        if last_year.get(mkt) is not None and dt_year != last_year[mkt]:
            state_by_market[mkt] = (False, 0)
        last_year[mkt] = dt_year
        active, streak = state_by_market.get(mkt, (False, 0))
        if skip_unstable and bool(getattr(r, "unstable", False)) and not active:
            state_by_market[mkt] = (False, 0)
            continue
        want = bool(want_fn(dt_year, mkt, trend))
        if last_key is not None and prev_key == last_key:
            # Same exchange-local session (holiday repeat, intraday repeat, or KST/UTC equivalent instant): hold state.
            last_tz_mode[mkt] = aw_prev
            if active and abs(float(factor) - 1.0) > 1e-12:
                result[(dt_key, mkt)] = {strategy_key: float(factor)}
            continue
        if last_ts is not None and (pd.Timestamp(prev_key) - pd.Timestamp(last_key)) > pd.Timedelta(days=7):
            active, streak = False, 0
        last_session_key[mkt] = prev_key
        last_session_ts[mkt] = prev_ts
        last_tz_mode[mkt] = aw_prev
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
