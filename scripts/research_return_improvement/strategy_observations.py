"""Stock factor diagnostics on actual C decision dates. No future returns enter the strategy."""
from __future__ import annotations

from collections import Counter

import numpy as np
import pandas as pd

from scripts.research_return_improvement.alpha_cache import factor_cache_key
from scripts.research_return_improvement.config import CORE_5
from scripts.research_return_improvement.strategy_regime import rank_ic
from src.backtest.historical_stock_universe_backtester import (
    CANONICAL_44_COLUMNS, COL_TO_STRATEGY_MAP, compute_cross_sectional_factor_scores,
)

HORIZONS = (5, 10, 20)


def score_frames(panel, bt, cache, signal_keys):
    """Use the same date, horizon blend and pre-exclusion score columns as C."""
    for day, regime in sorted(signal_keys):
        dt = pd.Timestamp(day)
        hw = bt.REGIME_HORIZON_WEIGHTS.get(regime, bt.REGIME_HORIZON_WEIGHTS["SIDEWAYS_LOW_VOL"])
        key = factor_cache_key(dt, None, hw)
        raw = cache.get(key)
        if raw is None:
            raw = compute_cross_sectional_factor_scores(
                panel, dt, symbols=panel.get_active_symbols(dt), target_horizon=None, horizon_weights=hw,
            )
        if raw.empty:
            continue
        cols = [c for c in CANONICAL_44_COLUMNS if c in raw]
        frame = raw.set_index("symbol")[cols].rename(columns=COL_TO_STRATEGY_MAP)
        yield day, regime, frame.replace([np.inf, -np.inf], np.nan)


def factor_valid_rates(panel, bt, cache, signal_keys):
    """Frequency of a varying raw score across at least five stocks, before exclusions."""
    counts = Counter()
    for _, _, frame in score_frames(panel, bt, cache, signal_keys):
        valid = frame.count().ge(5) & frame.nunique().gt(1)
        counts.update({k: int(v) for k, v in valid.items()})
    return {name: n / len(signal_keys) for name, n in counts.items()} if signal_keys else {}


def measure_ic(panel, bt, cache, signals, breadth, calendar):
    """Cross-sectional IC within a market, on a fixed grid starting from the actual signal."""
    if signals.date.duplicated().any() or breadth.duplicated(["date", "market"]).any():
        raise ValueError("Duplicate signal or market session")
    local = breadth.set_index(["date", "market"])
    close = pd.DataFrame({s: panel.price_tensor[s]["close"] for s in panel.symbols}, index=calendar)
    opens = pd.DataFrame({s: panel.price_tensor[s].get("open", np.nan) for s in panel.symbols}, index=calendar)
    seen = np.isfinite(close) & (close > 0)
    eligible = seen & (seen.cumsum().shift(1, fill_value=0) >= 252)
    opens = opens.where(np.isfinite(opens) & (opens > 0) & seen)
    target = {h: close.where(seen).shift(-h) / opens.shift(-1) - 1 for h in HORIZONS}
    markets = pd.Series(panel.market_map)
    rows = []
    for day, regime, frame in score_frames(panel, bt, cache, zip(signals.date, signals.regime)):
        dt = pd.Timestamp(day)
        pos = calendar.get_loc(dt)
        frame = frame.loc[eligible.loc[dt].reindex(frame.index, fill_value=False)]
        for market, x in frame.groupby(markets.reindex(frame.index)):
            if market not in CORE_5 or len(x) < 5:
                continue
            state = local.loc[(day, market)]
            for h in HORIZONS:
                if pos + h >= len(calendar) or calendar[pos + h].year > 2025:
                    continue
                y = target[h].loc[dt, x.index]
                rows.append({
                    "date": day, "realized": calendar[pos + h].strftime("%Y-%m-%d"), "market": market,
                    "global_regime": regime, "local_trend": state.local_trend,
                    "horizon": h, "eligible": len(x), "observed": int(y.notna().sum()),
                    **rank_ic(x, y).to_dict(),
                })
    if not rows:
        raise ValueError("No usable signal dates")
    return pd.DataFrame(rows)


def summarize_ic(frame):
    ids = ["date", "realized", "market", "global_regime", "local_trend", "horizon"]
    values = frame.drop(columns=["eligible", "observed"]).melt(id_vars=ids, var_name="strategy", value_name="ic")
    values["early"] = values.ic.where(values.realized < "2021-01-01")
    values["recent"] = values.ic.where(values.date >= "2021-01-01")
    values["year"] = values.date.str[:4].where(values.ic.notna())
    return values.groupby(["strategy", "market", "horizon", "local_trend"]).agg(
        n=("ic", "count"), years=("year", "nunique"), mean_ic=("ic", "mean"),
        early_n=("early", "count"), early_ic=("early", "mean"),
        recent_n=("recent", "count"), recent_ic=("recent", "mean"),
    ).reset_index()
