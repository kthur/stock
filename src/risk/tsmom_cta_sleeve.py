"""
src/risk/tsmom_cta_sleeve.py — Validated SHADOW_ONLY Opt-In TSMOM/CTA Trend Diversifier Helpers.

Grounded in Next-Gen Experiment 4 (`benchmarks/nextgen_exp4_core_tsmom_cta.json`,
8,000 weekday bars, 14 real cached liquid futures-proxy panels, FRED KRW CD91 causal lag):
- `TSMOM_LONG_FLAT` (`allow_short=False`, default):
  - `LF_85_15`: 1x 13.72%/Vol 13.51%/SR 0.87/MDD -18.25% | 1.5x 13.09%/SR 0.83
    (`delta_SR = +0.0349`, 95% CI `[+0.0081, +0.0615]`, `p = 0.9945`, `significant_gt_0 = True` vs CORE_DYNFIN200)
  - `LF_80_20`: 1x 13.48%/Vol 12.97%/SR 0.89/MDD -17.38% | 1.5x 12.85%/SR 0.84
    (`delta_SR = +0.0474`, 95% CI `[+0.0102, +0.0843]`, `p = 0.9925`, `significant_gt_0 = True` vs CORE_DYNFIN200)
- `TSMOM_LONG_SHORT` (`allow_short=True`, opt-in research mode):
  - Strong crisis alpha (2008 +27.14%, 2022 +16.65%), `LS_80_20` `p = 0.955` vs CORE_DYNFIN200 (not 95% two-sided sig).

NOTE: Adding this diversifier lowers raw CAGR vs 100% Core (`14.41% -> 13.48%` at 1x) in exchange for
lower volatility, shallower MDD, and significantly higher Sharpe. Does NOT modify live/default configs.
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd


DEFAULT_TSMOM_LOOKBACK_WEIGHTS: Tuple[Tuple[int, float], ...] = ((21, 0.20), (63, 0.30), (252, 0.50))
DEFAULT_COND_LS_LOOKBACK_WEIGHTS: Tuple[Tuple[int, float], ...] = ((63, 0.35), (252, 0.65))


def compute_tsmom_sleeve_weights(
    close_prices: pd.DataFrame,
    *,
    allow_short: bool = False,
    target_vol: float = 0.12,
    vol_lookback: int = 60,
    min_vol_periods: int = 30,
    vol_floor: float = 0.04,
    min_valid_vol: float = 0.02,
    max_gross_leverage: float = 1.80,
    min_assets: int = 4,
    lookback_weights: Tuple[Tuple[int, float], ...] = DEFAULT_TSMOM_LOOKBACK_WEIGHTS,
    signal_mode: str = "sign",
    trend_z_scale: float = 1.0,
) -> pd.DataFrame:
    """Compute strictly causal T-1 blended TSMOM inverse-volatility target weights.

    At bar index `i`, signals and volatility depend strictly on closes `<= i - 1`,
    so perturbing close price on day `i` cannot change weights returned for day `i`.
    """
    if signal_mode not in ("sign", "continuous_tanh"):
        raise ValueError(f"signal_mode must be 'sign' or 'continuous_tanh', got {signal_mode!r}")
    if isinstance(trend_z_scale, bool):
        raise ValueError(f"trend_z_scale must be a finite positive float, got {trend_z_scale!r}")
    z_scale = float(trend_z_scale)
    if not (math.isfinite(z_scale) and z_scale > 0.0):
        raise ValueError(f"trend_z_scale must be finite and > 0.0, got {trend_z_scale!r}")

    if close_prices.empty:
        return pd.DataFrame(index=close_prices.index, columns=close_prices.columns, dtype=np.float64)
    if target_vol <= 0.0 or max_gross_leverage <= 0.0:
        raise ValueError("target_vol and max_gross_leverage must be positive.")

    px = close_prices.apply(pd.to_numeric, errors="coerce")
    px = px.mask(px <= 0.0, np.nan)
    rets_raw = px.pct_change(fill_method=None)
    vol_ann = rets_raw.rolling(vol_lookback, min_periods=min_vol_periods).std().shift(1) * math.sqrt(252.0)

    px_lag1 = px.shift(1)
    sig = pd.DataFrame(0.0, index=px.index, columns=px.columns, dtype=np.float64)
    weight_sum = 0.0
    max_lb = max(lb for lb, _ in lookback_weights)
    for lb, wt in lookback_weights:
        denom = px.shift(1 + int(lb))
        ret_lb = px_lag1 / denom - 1.0
        if signal_mode == "sign":
            sig_lb = np.sign(ret_lb)
        else:
            vol_lb = (vol_ann / math.sqrt(252.0)) * math.sqrt(float(lb))
            z_lb = ret_lb / vol_lb.clip(lower=1e-4)
            sig_lb = np.tanh(z_lb / z_scale)
        sig = sig + float(wt) * sig_lb.fillna(0.0)
        weight_sum += float(wt)
    if weight_sum > 0.0 and not math.isclose(weight_sum, 1.0):
        sig = sig / weight_sum
    if not allow_short:
        sig = sig.clip(lower=0.0)

    # Require non-NaN lagged price, lagged return, and full longest lookback observation
    valid_mask = px_lag1.notna() & rets_raw.shift(1).notna() & px.shift(1 + int(max_lb)).notna()
    sig_arr = sig.where(valid_mask, np.nan).to_numpy(dtype=np.float64)
    vol_arr = vol_ann.to_numpy(dtype=np.float64)

    n_rows, n_cols = px.shape
    w_out = np.zeros((n_rows, n_cols), dtype=np.float64)
    for i in range(n_rows):
        v_row = vol_arr[i]
        s_row = sig_arr[i]
        valid = np.isfinite(v_row) & (v_row > float(min_valid_vol)) & np.isfinite(s_row)
        n_v = int(np.sum(valid))
        if n_v < int(min_assets):
            continue
        raw = np.zeros(n_cols, dtype=np.float64)
        raw[valid] = (
            s_row[valid]
            * (float(target_vol) / np.maximum(v_row[valid], float(vol_floor)))
            / float(n_v)
            * math.sqrt(min(n_v, 6))
        )
        gross = float(np.sum(np.abs(raw)))
        if gross > float(max_gross_leverage) and gross > 0.0:
            raw *= float(max_gross_leverage) / gross
        w_out[i] = raw

    return pd.DataFrame(w_out, index=px.index, columns=px.columns, dtype=np.float64)


def blend_core_and_cta_series(
    core_returns: pd.Series,
    cta_returns: pd.Series,
    *,
    w_core: float = 0.80,
    w_cta: float = 0.20,
    rebal_freq_days: int = 63,
    rebal_cost_bps_rt: float = 15.0,
) -> Dict[str, pd.Series]:
    """Blend Core and TSMOM/CTA daily return series with periodic drifting rebalance and explicit RT cost."""
    wc0 = float(w_core)
    wt0 = float(w_cta)
    if not (wc0 >= 0.0 and wt0 >= 0.0 and math.isclose(wc0 + wt0, 1.0, abs_tol=1e-9)):
        raise ValueError(f"Weights must be non-negative and sum to 1.0, got ({w_core}, {w_cta})")
    idx = core_returns.index.intersection(cta_returns.index).sort_values()
    if len(idx) == 0:
        empty = pd.Series(dtype=float)
        return {"ret": empty, "w_core": empty, "w_cta": empty}

    rc = core_returns.reindex(idx).to_numpy(dtype=np.float64)
    rt = cta_returns.reindex(idx).to_numpy(dtype=np.float64)
    wc, wt = wc0, wt0
    out_r = np.empty(len(idx), dtype=np.float64)
    out_wc = np.empty(len(idx), dtype=np.float64)
    out_wt = np.empty(len(idx), dtype=np.float64)
    for i in range(len(idx)):
        out_wc[i] = wc
        out_wt[i] = wt
        rp = wc * rc[i] + wt * rt[i]
        vc, vt = wc * (1.0 + rc[i]), wt * (1.0 + rt[i])
        tot = vc + vt
        wcd, wtd = (vc / tot, vt / tot) if tot > 0.0 else (wc0, wt0)
        if i > 0 and rebal_freq_days > 0 and (i % int(rebal_freq_days) == 0):
            turn = 0.5 * (abs(wcd - wc0) + abs(wtd - wt0))
            rp -= turn * 2.0 * (float(rebal_cost_bps_rt) / 10_000.0)
            wc, wt = wc0, wt0
        else:
            wc, wt = wcd, wtd
        out_r[i] = rp

    return {
        "ret": pd.Series(out_r, index=idx),
        "w_core": pd.Series(out_wc, index=idx),
        "w_cta": pd.Series(out_wt, index=idx),
    }


def compute_conditional_ls_tsmom_weights(
    close_prices: pd.DataFrame,
    *,
    vix: Optional[pd.Series] = None,
    vix3m: Optional[pd.Series] = None,
    equity_benchmark: Optional[pd.Series] = None,
    vix_ratio_threshold: float = 1.05,
    equity_sma_window: int = 200,
    crisis_short_scale: float = 1.0,
    target_vol: float = 0.12,
    vol_lookback: int = 60,
    min_vol_periods: int = 30,
    max_gross_leverage: float = 1.80,
    min_assets: int = 4,
    lookback_weights: Tuple[Tuple[int, float], ...] = DEFAULT_TSMOM_LOOKBACK_WEIGHTS,
    rebal_ema_alpha: float = 1.0,
    signal_mode: str = "sign",
    trend_z_scale: float = 1.0,
) -> Dict[str, pd.DataFrame | pd.Series]:
    """Compute strictly T-1 causal TSMOM switching between `LONG_FLAT` and `LONG_SHORT`.

    Motivation (Next-Gen Exp 4): `TSMOM_LONG_SHORT` delivered crisis convexity
    (`2008 +27.14%`, `2022 +16.65%`) while `LONG_FLAT` avoids calm-bull short drag.
    Activates shorts strictly when lagged `VIX / VIX3M > vix_ratio_threshold` OR
    lagged `equity_benchmark < SMA(equity_sma_window)` (both `shift(1)` causal).
    Set `lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS` to drop the noisy 21d horizon
    and `rebal_ema_alpha < 1.0` for causal exponential weight smoothing.
    """
    if signal_mode not in ("sign", "continuous_tanh"):
        raise ValueError(f"signal_mode must be 'sign' or 'continuous_tanh', got {signal_mode!r}")
    if isinstance(trend_z_scale, bool):
        raise ValueError(f"trend_z_scale must be a finite positive float, got {trend_z_scale!r}")
    z_scale = float(trend_z_scale)
    if not (math.isfinite(z_scale) and z_scale > 0.0):
        raise ValueError(f"trend_z_scale must be finite and > 0.0, got {trend_z_scale!r}")
    alpha = float(rebal_ema_alpha)
    if not (math.isfinite(alpha) and 0.0 < alpha <= 1.0):
        raise ValueError(f"rebal_ema_alpha must be in (0.0, 1.0], got {rebal_ema_alpha}")

    w_lf = compute_tsmom_sleeve_weights(
        close_prices,
        allow_short=False,
        target_vol=target_vol,
        vol_lookback=vol_lookback,
        min_vol_periods=min_vol_periods,
        max_gross_leverage=max_gross_leverage,
        min_assets=min_assets,
        lookback_weights=lookback_weights,
        signal_mode=signal_mode,
        trend_z_scale=z_scale,
    )
    w_ls = compute_tsmom_sleeve_weights(
        close_prices,
        allow_short=True,
        target_vol=target_vol,
        vol_lookback=vol_lookback,
        min_vol_periods=min_vol_periods,
        max_gross_leverage=max_gross_leverage,
        min_assets=min_assets,
        lookback_weights=lookback_weights,
        signal_mode=signal_mode,
        trend_z_scale=z_scale,
    )
    idx = close_prices.index
    crisis_flag = pd.Series(False, index=idx, dtype=bool)

    if vix is not None and vix3m is not None:
        vx = pd.to_numeric(vix, errors="coerce").reindex(idx).ffill().shift(1)
        v3 = pd.to_numeric(vix3m, errors="coerce").reindex(idx).ffill().shift(1).mask(lambda s: s <= 0.0, np.nan)
        ratio = (vx / v3)
        crisis_flag = crisis_flag | (ratio > float(vix_ratio_threshold)).fillna(False)

    if equity_benchmark is not None:
        eq = pd.to_numeric(equity_benchmark, errors="coerce").reindex(idx).ffill().mask(lambda s: s <= 0.0, np.nan)
        eq_lag = eq.shift(1)
        eq_sma = eq.rolling(int(equity_sma_window), min_periods=max(60, int(equity_sma_window) // 2)).mean().shift(1)
        crisis_flag = crisis_flag | (eq_lag < eq_sma).fillna(False)

    s_scale = float(np.clip(crisis_short_scale, 0.0, 1.0))
    # In crisis bars, blend LF and LS by crisis_short_scale (1.0 == pure LS)
    w_crisis = (1.0 - s_scale) * w_lf + s_scale * w_ls
    mask_2d = crisis_flag.to_numpy(dtype=bool)[:, None]
    w_eff_arr = np.where(mask_2d, w_crisis.to_numpy(dtype=np.float64), w_lf.to_numpy(dtype=np.float64))
    if alpha < 1.0 and len(w_eff_arr) > 0:
        w_sm = np.empty_like(w_eff_arr, dtype=np.float64)
        w_sm[0] = w_eff_arr[0]
        one_minus = 1.0 - alpha
        for i in range(1, len(w_eff_arr)):
            w_sm[i] = alpha * w_eff_arr[i] + one_minus * w_sm[i - 1]
        w_eff_arr = w_sm

    w_eff = pd.DataFrame(
        w_eff_arr,
        index=idx,
        columns=close_prices.columns,
        dtype=np.float64,
    )
    return {
        "weights": w_eff,
        "crisis_active": crisis_flag,
        "crisis_fraction": pd.Series([float(crisis_flag.mean())] if len(crisis_flag) else [0.0]),
        "weights_lf": w_lf,
        "weights_ls": w_ls,
    }
