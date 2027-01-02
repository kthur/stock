"""
price_adjuster.py — Corporate Action & Stock Split Resilient Price Adjuster

Detects price discontinuities (splits, reverse splits, corporate actions)
and normalizes OHLCV price series to ensure continuous, reliable input
for all 31 multi-factor quantitative strategy engines.
"""

from __future__ import annotations

import logging
import math
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


class CorporateActionAdjuster:
    """Detects and adjusts stock split price jumps/drops in OHLCV DataFrames."""

    def __init__(self, split_threshold_pct: float = 0.40) -> None:
        self.split_threshold_pct = split_threshold_pct

    def adjust_ohlcv(self, df_prices: pd.DataFrame) -> pd.DataFrame:
        """Detect unadjusted stock split price gaps and scale OHLCV appropriately.

        Args:
            df_prices: OHLCV DataFrame with Date/Datetime index or column and 'Close', 'Open', 'High', 'Low', 'Volume'.

        Returns:
            Cleaned and split-adjusted OHLCV DataFrame.
        """
        if df_prices is None or df_prices.empty:
            return df_prices

        close_col = None
        for col in ["Close", "close"]:
            if col in df_prices.columns:
                close_col = col
                break
        if close_col is None or len(df_prices) < 2:
            return df_prices

        df = df_prices.copy()
        close_series = df[close_col]
        if isinstance(close_series, pd.DataFrame):
            close_series = close_series.iloc[:, 0]

        # Calculate overnight price ratios
        close_num = pd.to_numeric(close_series, errors='coerce')
        prev_close = close_num.shift(1).replace(0, np.nan)
        ratios = (close_num / prev_close).fillna(1.0)

        # Detect split ratio anomalies (e.g., 1:2 split -> 0.50, 1:5 split -> 0.20, 5:1 reverse split -> 5.0)
        split_mask = (ratios < (1.0 - self.split_threshold_pct)) | (ratios > (1.0 + 1.5 * self.split_threshold_pct))

        if split_mask.any():
            split_indices = df.index[split_mask]
            for idx in split_indices:
                r_val = ratios.loc[idx]
                r = float(r_val.iloc[0] if isinstance(r_val, pd.Series) else r_val)
                if r <= 0 or not np.isfinite(r):
                    continue
                logger.info("[CorporateActionAdjuster] Stock split/action ratio %.2fx detected at %s. Adjusting prior history...", r, idx)

                # Backward adjust prior prices before split
                prior_mask = df.index < idx
                price_cols = [c for c in df.columns if str(c).lower() in ["open", "high", "low", "close", "adj close"]]
                for pc in price_cols:
                    df[pc] = pd.to_numeric(df[pc], errors='coerce').astype(float)
                df.loc[prior_mask, price_cols] = df.loc[prior_mask, price_cols] * r
                vol_cols = [c for c in df.columns if str(c).lower() == "volume"]
                if vol_cols:
                    df[vol_cols[0]] = pd.to_numeric(df[vol_cols[0]], errors='coerce').astype(float)
                    if r > 1e-6:
                        df.loc[prior_mask, vol_cols[0]] = df.loc[prior_mask, vol_cols[0]] / r

        return df

    def filter_price_spikes(self, df_prices: pd.DataFrame, max_spike_pct: float = 3.0) -> pd.DataFrame:
        """Sanity filter to clean single-day abnormal spikes (> 300%) or unadjusted splits."""
        return filter_price_spikes(df_prices, max_return=max_spike_pct, adjuster=self)


def filter_price_spikes(
    df: pd.DataFrame,
    max_return: float = 3.0,
    max_spike_pct: float | None = None,
    adjuster: CorporateActionAdjuster | None = None,
) -> pd.DataFrame:
    """Filter, clean, or adjust single-day abnormal price spikes (>300% change magnitude) or unadjusted splits."""
    if max_spike_pct is not None:
        max_return = max_spike_pct
    if df is None or df.empty:
        return df

    try:
        adjusted = (adjuster or CorporateActionAdjuster()).adjust_ohlcv(df)
    except Exception as e:
        logger.debug(f"[PriceAdjuster] CorporateActionAdjuster error in filter_price_spikes: {e}")
        adjusted = df.copy()

    cols_lower = {str(c).lower(): c for c in adjusted.columns}
    close_col = cols_lower.get("close")
    if close_col is None or len(adjusted) < 2:
        return adjusted

    try:
        close = pd.to_numeric(adjusted[close_col], errors='coerce')
        prev_close = close.shift(1).replace(0, np.nan)
        ratios = (close / prev_close).fillna(1.0)
        mags = ratios.apply(lambda r: (max(r, 1.0 / r) - 1.0) if (pd.notna(r) and r > 0) else 0.0)

        if (mags > max_return).any():
            logger.warning(
                f"[PriceAdjuster] filter_price_spikes: handling price spike/split anomalies (> {max_return:.0%})"
            )
            n = len(adjusted)
            price_cols = [cols_lower[k] for k in ["open", "high", "low", "close"] if k in cols_lower]
            for pc in price_cols:
                adjusted[pc] = pd.to_numeric(adjusted[pc], errors='coerce')

            close_arr = adjusted[close_col].to_numpy(dtype=np.float64, copy=True)

            for i in range(1, n):
                r = float(ratios.iloc[i])
                if r <= 0 or pd.isna(r):
                    continue
                mag = max(r, 1.0 / r) - 1.0
                if mag > max_return:
                    idx_curr = adjusted.index[i]
                    p_prev = float(close_arr[i - 1])

                    is_isolated = False
                    if i + 1 < n:
                        p_next = float(close_arr[i + 1])
                        r_next = p_next / p_prev if p_prev > 0 else 1.0
                        mag_next = max(r_next, 1.0 / r_next) - 1.0 if (pd.notna(r_next) and r_next > 0) else 0.0
                        if mag_next <= max_return:
                            is_isolated = True

                    if is_isolated:
                        p_next_val = float(close_arr[i + 1]) if (i + 1 < n and math.isfinite(float(close_arr[i + 1]))) else p_prev
                        p_fill = (p_prev + p_next_val) / 2.0 if (p_prev > 0 and math.isfinite(p_prev)) else p_next_val
                        p_fill = p_fill if math.isfinite(p_fill) else p_prev
                        for pc in price_cols:
                            adjusted.loc[idx_curr, pc] = p_fill
                        close_arr[i] = p_fill
                    elif i + 1 == n:
                        for pc in price_cols:
                            adjusted.loc[idx_curr, pc] = p_prev
                        close_arr[i] = p_prev
                    else:
                        if r > 0 and math.isfinite(r):
                            prior_mask = adjusted.index < idx_curr
                            for pc in price_cols:
                                adjusted.loc[prior_mask, pc] = adjusted.loc[prior_mask, pc] * r
                            volume_col = cols_lower.get("volume")
                            if volume_col is not None:
                                adjusted.loc[prior_mask, volume_col] = adjusted.loc[prior_mask, volume_col] / r
                            close_arr = adjusted[close_col].to_numpy(dtype=np.float64, copy=True)
                            close_s = pd.Series(close_arr)
                            ratios = (close_s / close_s.shift(1).replace(0, np.nan)).fillna(1.0)
    except Exception as e:
        logger.warning(f"[PriceAdjuster] filter_price_spikes failed: {e}")

    return adjusted
