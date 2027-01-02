"""
src/risk/carry_and_factor_sleeve.py — Causal Curve/Roll Carry, Style Factor Sleeve & Dynamic FX Hedge Budget.

Pure Layer 6 (`risk`) module (strictly T-1 causal, zero upward imports, zero fabricated curves):
  1. `compute_bond_curve_carry_weights`:
     Uses real yield-curve / real-rate / short-rate differentials (`10Y-3M` slope rolldown,
     `TIP-IEF` inflation/real-rate relative carry, `KR-US` rate differential FX carry).
  2. `compute_commodity_roll_yield_carry`:
     Computes annualized futures roll-yield `(F_front / F_deferred - 1) * (365 / days_between)`
     ONLY when real front/deferred series are supplied; returns empty with explicit `data_mode`
     when curve data is unavailable (never invents synthetic term structures).
  3. `compute_factor_etf_sleeve_weights`:
     Causal inverse-volatility / equal-risk style factor sleeve (`QUAL, VLUE, MTUM, USMV`, etc.)
     with optional 12-1 momentum tilt and strict leverage cap.
  4. `compute_causal_fx_hedge_budget`:
     Dynamic `USD/KRW` hedge ratio in `[0.0, 1.0]` combining:
       - Interest-rate carry (`r_kr - r_us`, lagged): reduces hedging when KR<US (negative forward carry)
       - Trailing 5-year USD/KRW z-score (PPP/REER mean-reversion proxy, NO hardcoded 2020s levels!)
       - Crisis safe-haven release (lagged VIX): drops hedge toward `0.0` during equity panics so USD
         retains its natural portfolio crisis buffer.
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd


def compute_bond_curve_carry_weights(
    dates: pd.DatetimeIndex,
    *,
    us3m_pct: pd.Series,
    us10y_pct: pd.Series,
    us5y_pct: Optional[pd.Series] = None,
    tips_nom_ratio: Optional[pd.Series] = None,
    krw_cd91_pct: Optional[pd.Series] = None,
    bond_vol_ann: Optional[pd.DataFrame] = None,
    target_vol: float = 0.08,
    max_gross: float = 1.20,
) -> pd.DataFrame:
    """Compute strictly T-1 causal rate-curve rolldown & carry weights over `{tlt, ief, tip, dxy_usd}`.

    Inputs are percentage yield levels (e.g. `4.25` for 4.25%). All signals are lagged `shift(1)`.
    """
    idx = pd.DatetimeIndex(dates).sort_values()
    y3m = pd.to_numeric(us3m_pct, errors="coerce").reindex(idx).ffill().shift(1) / 100.0
    y10 = pd.to_numeric(us10y_pct, errors="coerce").reindex(idx).ffill().shift(1) / 100.0
    slope_10_3m = (y10 - y3m).fillna(0.0)

    if us5y_pct is not None:
        y5 = pd.to_numeric(us5y_pct, errors="coerce").reindex(idx).ffill().shift(1) / 100.0
        slope_10_5 = (y10 - y5).fillna(0.0)
    else:
        slope_10_5 = slope_10_3m * 0.5

    # Duration carry: positive steep curve favors TLT/IEF; inverted curve flattens/reduces duration
    sig_tlt = np.tanh((slope_10_3m * 100.0) / 1.50).clip(-0.5, 1.0)
    sig_ief = np.tanh(((slope_10_3m * 0.65 + slope_10_5 * 0.35) * 100.0) / 1.20).clip(-0.5, 1.0)

    if tips_nom_ratio is not None:
        tr = pd.to_numeric(tips_nom_ratio, errors="coerce").reindex(idx).ffill().shift(1)
        tr_z = ((tr - tr.rolling(252, min_periods=60).mean()) / tr.rolling(252, min_periods=60).std().replace(0.0, np.nan)).fillna(0.0)
        # Positive real-yield/breakeven momentum favors TIP
        sig_tip = np.tanh(tr_z / 1.5).clip(-0.5, 1.0)
    else:
        sig_tip = pd.Series(0.0, index=idx)

    if krw_cd91_pct is not None:
        # Note: caller supplies FRED percent (`5.0` = 5%)
        ykr = pd.to_numeric(krw_cd91_pct, errors="coerce").reindex(idx).ffill().shift(1) / 100.0
        # When US short rate > KR short rate, USD has positive FX carry for KRW investor
        fx_diff = (y3m - ykr).fillna(0.0)
        sig_usd = np.tanh((fx_diff * 100.0) / 2.0).clip(-0.5, 1.0)
    else:
        sig_usd = pd.Series(0.0, index=idx)

    raw = pd.DataFrame({
        "tlt": sig_tlt.to_numpy(dtype=np.float64),
        "ief": sig_ief.to_numpy(dtype=np.float64),
        "tip": sig_tip.to_numpy(dtype=np.float64),
        "dxy_usd": sig_usd.to_numpy(dtype=np.float64),
    }, index=idx)

    # Risk-scale inversely by causal volatility when supplied
    out = pd.DataFrame(0.0, index=idx, columns=raw.columns, dtype=np.float64)
    default_vols = {"tlt": 0.14, "ief": 0.065, "tip": 0.06, "dxy_usd": 0.08}
    for col in raw.columns:
        if bond_vol_ann is not None and col in bond_vol_ann.columns:
            v = pd.to_numeric(bond_vol_ann[col], errors="coerce").reindex(idx).ffill().fillna(default_vols[col]).clip(lower=0.03)
        else:
            v = pd.Series(default_vols[col], index=idx)
        out[col] = raw[col] * (float(target_vol) / v) / float(len(raw.columns))

    # Long-flat default floor on negative signals for cash-ETF compatibility (keep mild carry short off)
    out = out.clip(lower=0.0)
    gross = out.abs().sum(axis=1)
    scale = np.where(gross > float(max_gross), float(max_gross) / np.maximum(gross, 1e-12), 1.0)
    out = out.mul(scale, axis=0)
    return out


def compute_commodity_roll_yield_carry(
    front_close: Optional[pd.DataFrame] = None,
    deferred_close: Optional[pd.DataFrame] = None,
    *,
    days_between_contracts: float = 60.0,
) -> Tuple[pd.DataFrame, str]:
    """Compute strictly T-1 annualized commodity futures roll-yield.

    Honest contract: returns `(empty_df, 'UNAVAILABLE_NO_CURVE_DATA')` when front/deferred
    futures curve series are not supplied. Never fabricates synthetic contango/backwardation.
    """
    if front_close is None or deferred_close is None or front_close.empty or deferred_close.empty:
        return pd.DataFrame(), "UNAVAILABLE_NO_CURVE_DATA"
    common_cols = sorted(set(front_close.columns) & set(deferred_close.columns))
    common_idx = front_close.index.intersection(deferred_close.index).sort_values()
    if not common_cols or len(common_idx) < 2:
        return pd.DataFrame(), "UNAVAILABLE_INSUFFICIENT_OVERLAP"
    f_px = front_close.loc[common_idx, common_cols].apply(pd.to_numeric, errors="coerce").mask(lambda x: x <= 0.0, np.nan).shift(1)
    d_px = deferred_close.loc[common_idx, common_cols].apply(pd.to_numeric, errors="coerce").mask(lambda x: x <= 0.0, np.nan).shift(1)
    ann_mult = 365.0 / max(1.0, float(days_between_contracts))
    ry = ((f_px / d_px) - 1.0) * ann_mult
    return ry.clip(-1.0, 1.0), "REAL_CURVE"


def compute_factor_etf_sleeve_weights(
    close_prices: pd.DataFrame,
    *,
    vol_lookback: int = 60,
    mom_tilt_weight: float = 0.0,
    max_gross: float = 1.0,
    min_assets: int = 2,
) -> pd.DataFrame:
    """Compute strictly T-1 inverse-volatility global style factor ETF weights (`QUAL/VLUE/MTUM/USMV`)."""
    if close_prices.empty:
        return pd.DataFrame(index=close_prices.index, columns=close_prices.columns, dtype=np.float64)
    px = close_prices.apply(pd.to_numeric, errors="coerce").mask(lambda x: x <= 0.0, np.nan)
    rets = px.pct_change(fill_method=None)
    vol = rets.rolling(vol_lookback, min_periods=max(20, vol_lookback // 2)).std().shift(1) * math.sqrt(252.0)
    mom12_1 = (px.shift(21) / px.shift(252) - 1.0)

    w_out = np.zeros(px.shape, dtype=np.float64)
    v_arr = vol.to_numpy(dtype=np.float64)
    m_arr = mom12_1.to_numpy(dtype=np.float64)
    mt = float(np.clip(mom_tilt_weight, 0.0, 1.0))

    for i in range(len(px)):
        vr = v_arr[i]
        valid = np.isfinite(vr) & (vr > 0.02)
        if int(np.sum(valid)) < int(min_assets):
            continue
        inv_v = np.zeros(px.shape[1], dtype=np.float64)
        inv_v[valid] = 1.0 / np.maximum(vr[valid], 0.05)
        inv_v /= float(np.sum(inv_v))
        if mt > 0.0:
            mr = m_arr[i]
            m_valid = valid & np.isfinite(mr)
            if int(np.sum(m_valid)) >= int(min_assets):
                # Cross-sectional rank tilt inside valid factor ETFs only
                ranks = np.argsort(np.argsort(np.where(m_valid, mr, -1e9)))
                m_score = np.where(m_valid, (ranks - ranks[m_valid].min()) + 1.0, 0.0)
                if m_score.sum() > 0:
                    m_w = m_score / m_score.sum()
                    inv_v = (1.0 - mt) * inv_v + mt * m_w
        w_out[i] = inv_v * float(max_gross)
    return pd.DataFrame(w_out, index=px.index, columns=px.columns, dtype=np.float64)


def compute_causal_fx_hedge_budget(
    usdkrw: pd.Series,
    us_short_rate_pct: pd.Series,
    kr_short_rate_pct: pd.Series,
    vix: pd.Series,
    *,
    base_hedge_ratio: float = 0.35,
    valuation_lookback_days: int = 1260,  # ~5 years rolling, strictly trailing!
    carry_sensitivity: float = 8.0,
    val_sensitivity: float = 0.25,
    vix_crisis_start: float = 24.0,
    vix_crisis_full: float = 38.0,
    min_hedge: float = 0.0,
    max_hedge: float = 0.90,
) -> pd.Series:
    """Compute strictly T-1 causal `USD/KRW` dynamic hedge ratio in `[min_hedge, max_hedge]`.

    Components (all lagged `shift(1)`):
      1. Rate carry: `r_kr - r_us` (decimal). Positive -> cheaper/rewarded to hedge USD back to KRW.
      2. Trailing 5Y valuation z-score: high USD/KRW relative to trailing 5Y mean -> lean into hedging
         (mean-reversion protection against KRW strength cycles like 2003–2007, 2009–2012, 2017).
      3. Crisis safe-haven release: linearly tapers hedge toward `min_hedge` as lagged VIX moves from
         `vix_crisis_start` to `vix_crisis_full`, preserving natural USD crisis buffer.
    """
    idx = usdkrw.index.sort_values()
    fx = pd.to_numeric(usdkrw, errors="coerce").reindex(idx).ffill().mask(lambda x: x <= 0.0, np.nan).shift(1)
    log_fx = np.log(fx)
    mu_5y = log_fx.rolling(valuation_lookback_days, min_periods=252).mean()
    sd_5y = log_fx.rolling(valuation_lookback_days, min_periods=252).std().replace(0.0, np.nan)
    fx_z = ((log_fx - mu_5y) / sd_5y).clip(-2.5, 2.5).fillna(0.0)

    r_us = (pd.to_numeric(us_short_rate_pct, errors="coerce").reindex(idx).ffill().shift(1) / 100.0).fillna(0.03)
    r_kr = (pd.to_numeric(kr_short_rate_pct, errors="coerce").reindex(idx).ffill().shift(1) / 100.0).fillna(0.03)
    carry_spread = (r_kr - r_us).clip(-0.05, 0.15)  # + means KR rate higher -> positive hedge carry

    vx = pd.to_numeric(vix, errors="coerce").reindex(idx).ffill().shift(1).fillna(18.0)
    crisis_damp = 1.0 - ((vx - float(vix_crisis_start)) / max(1.0, float(vix_crisis_full - vix_crisis_start))).clip(0.0, 1.0)

    raw_h = float(base_hedge_ratio) + float(carry_sensitivity) * carry_spread + float(val_sensitivity) * fx_z
    h_eff = (raw_h * crisis_damp).clip(float(min_hedge), float(max_hedge))
    return pd.Series(h_eff.to_numpy(dtype=np.float64), index=idx, name="fx_hedge_ratio")


def apply_fx_hedge_overlay_to_krw_returns(
    krw_port_returns: pd.Series,
    usdkrw: pd.Series,
    us_short_rate_pct: pd.Series,
    kr_short_rate_pct: pd.Series,
    hedge_ratio: pd.Series,
    *,
    usd_exposure_frac: float = 0.70,
    hedge_cost_bps_rt: float = 6.0,
    internal_fx_hedge_active: bool = False,
) -> Dict[str, pd.Series]:
    """Apply causal USD/KRW FX forward hedge PnL & CIP carry differential to a KRW return stream.

    Forward hedge PnL for hedging `w_h = usd_exposure_frac * hedge_ratio_{t-1}` of USD exposure:
      `pnl_t = w_h * ((r_kr_{t-1} - r_us_{t-1}) / 252 - r_fx_t) - |w_h_t - w_h_{t-1}| * hedge_cost_bps_rt / 20000`.
    When `internal_fx_hedge_active=True`, returns un-overlaid `krw_port_returns` to prevent double-hedging.
    """
    idx = krw_port_returns.index.sort_values()
    rp = pd.to_numeric(krw_port_returns, errors="coerce").reindex(idx).fillna(0.0)
    if internal_fx_hedge_active:
        zeros = pd.Series(0.0, index=idx, dtype=np.float64)
        return {
            "hedged_returns": rp.clip(lower=-0.95),
            "hedge_pnl": zeros,
            "effective_hedge_weight": zeros,
        }
    fx = pd.to_numeric(usdkrw, errors="coerce").reindex(idx).ffill().mask(lambda x: x <= 0.0, np.nan)
    fx_ret = fx.pct_change(fill_method=None).fillna(0.0).clip(-0.20, 0.20)
    r_us = (pd.to_numeric(us_short_rate_pct, errors="coerce").reindex(idx).ffill().shift(1) / 100.0).fillna(0.03) / 252.0
    r_kr = (pd.to_numeric(kr_short_rate_pct, errors="coerce").reindex(idx).ffill().shift(1) / 100.0).fillna(0.03) / 252.0
    h = pd.to_numeric(hedge_ratio, errors="coerce").reindex(idx).ffill().fillna(0.0).clip(0.0, 1.0)
    w_h = h * float(np.clip(usd_exposure_frac, 0.0, 1.0))
    dw = w_h.diff().abs().fillna(w_h.iloc[0] if len(w_h) else 0.0)
    cost = dw * (float(hedge_cost_bps_rt) / 20_000.0)
    hedge_pnl = w_h * ((r_kr - r_us) - fx_ret) - cost
    return {
        "hedged_returns": (rp + hedge_pnl).clip(lower=-0.95),
        "hedge_pnl": hedge_pnl,
        "effective_hedge_weight": w_h,
    }


def compute_commodity_term_structure_weights(
    front_close: Optional[pd.DataFrame] = None,
    deferred_close: Optional[pd.DataFrame] = None,
    *,
    asset_returns: Optional[pd.DataFrame] = None,
    days_between_contracts: float = 60.0,
    target_vol: float = 0.10,
    vol_lookback: int = 60,
    max_gross: float = 1.0,
    allow_short: bool = True,
) -> Tuple[pd.DataFrame, str]:
    """Build strictly T-1 commodity backwardation/contango carry weights from real futures curves.

    Returns `(empty_df, 'UNAVAILABLE_NO_CURVE_DATA')` when front/deferred series are absent.
    """
    roll_yield, mode = compute_commodity_roll_yield_carry(
        front_close=front_close,
        deferred_close=deferred_close,
        days_between_contracts=days_between_contracts,
    )
    if mode != "REAL_CURVE" or roll_yield.empty:
        return pd.DataFrame(), mode

    idx = roll_yield.index
    cols = list(roll_yield.columns)
    # Cross-sectional + sign blend of backwardation roll yield
    sig = np.tanh(roll_yield / 0.10)
    if not allow_short:
        sig = sig.clip(lower=0.0)

    if asset_returns is not None and not asset_returns.empty:
        vol = (
            asset_returns.reindex(idx)[cols]
            .apply(pd.to_numeric, errors="coerce")
            .rolling(vol_lookback, min_periods=max(20, vol_lookback // 2))
            .std()
            .shift(1)
            * math.sqrt(252.0)
        ).clip(lower=0.08)
    else:
        f_ret = front_close.reindex(idx)[cols].apply(pd.to_numeric, errors="coerce").pct_change(fill_method=None)
        vol = (f_ret.rolling(vol_lookback, min_periods=max(20, vol_lookback // 2)).std().shift(1) * math.sqrt(252.0)).clip(lower=0.08)

    raw = (sig * (float(target_vol) / vol.fillna(0.25))) / max(1.0, float(len(cols)))
    gross = raw.abs().sum(axis=1)
    scale = np.where(gross > float(max_gross), float(max_gross) / np.maximum(gross, 1e-12), 1.0)
    return raw.mul(scale, axis=0).fillna(0.0), "REAL_CURVE"


def compute_vol_targeted_trend_crypto_weights(
    close_prices: pd.DataFrame,
    *,
    sma_window: int = 200,
    vol_lookback: int = 60,
    target_portfolio_vol_contrib: float = 0.02,
    max_single_weight: float = 0.05,
    max_total_weight: float = 0.05,
) -> pd.DataFrame:
    """Strictly T-1 causal trend-filtered, volatility-targeted digital-asset sleeve (`<= 5%` cap).

    Holds `0%` whenever lagged price `< SMA(sma_window)` to avoid crypto bear-market `-70%+` drawdowns.
    """
    if close_prices.empty:
        return pd.DataFrame(index=close_prices.index, columns=close_prices.columns, dtype=np.float64)
    px = close_prices.apply(pd.to_numeric, errors="coerce").mask(lambda x: x <= 0.0, np.nan)
    px_lag = px.shift(1)
    sma_lag = px.rolling(int(sma_window), min_periods=max(50, int(sma_window) // 2)).mean().shift(1)
    rets = px.pct_change(fill_method=None)
    vol_lag = rets.rolling(int(vol_lookback), min_periods=max(20, int(vol_lookback) // 2)).std().shift(1) * math.sqrt(252.0)

    trend_on = (px_lag >= sma_lag).astype(np.float64)
    n_cols = max(1, px.shape[1])
    per_asset_vol = float(target_portfolio_vol_contrib) / float(n_cols)
    raw = trend_on * (per_asset_vol / vol_lag.clip(lower=0.25))
    raw = raw.clip(lower=0.0, upper=float(max_single_weight)).fillna(0.0)

    tot = raw.sum(axis=1)
    cap_scale = np.where(tot > float(max_total_weight), float(max_total_weight) / np.maximum(tot, 1e-12), 1.0)
    return raw.mul(cap_scale, axis=0)


def compute_roll_optimized_commodity_proxy_weights(
    close_prices: pd.DataFrame,
    *,
    vol_lookback: int = 60,
    trend_sma: int = 200,
    max_gross: float = 1.0,
) -> Dict[str, object]:
    """Strictly T-1 ETF proxy weights across roll-optimized commodity ETFs (`PDBC/USCI/COMB/DBC`).

    Honest fallback when front/deferred futures curve data is unavailable (`UNAVAILABLE_NO_CURVE_DATA`).
    Allocates inverse-vol strictly to ETFs trading above lagged `SMA(trend_sma)`.
    """
    if close_prices is None or close_prices.empty:
        return {"status": "UNAVAILABLE_NO_COMMODITY_ETF_DATA", "weights": pd.DataFrame()}
    px = close_prices.apply(pd.to_numeric, errors="coerce").mask(lambda x: x <= 0.0, np.nan)
    px_lag = px.shift(1)
    sma_lag = px.rolling(int(trend_sma), min_periods=max(40, int(trend_sma) // 2)).mean().shift(1)
    rets = px.pct_change(fill_method=None)
    vol_lag = (rets.rolling(int(vol_lookback), min_periods=max(20, int(vol_lookback) // 2)).std().shift(1) * math.sqrt(252.0)).clip(lower=0.08)

    active = (px_lag >= sma_lag).astype(np.float64)
    inv_v = active / vol_lag
    row_sum = inv_v.sum(axis=1)
    norm_w = inv_v.div(row_sum.replace(0.0, np.nan), axis=0).fillna(0.0) * float(max_gross)
    return {"status": "OK_ETF_PROXY", "weights": norm_w}


def compute_sector_momentum_rotation_weights(
    close_prices: pd.DataFrame,
    *,
    top_k: int = 3,
    mom_long: int = 252,
    mom_skip: int = 21,
    mom_short: int = 126,
    vol_lookback: int = 60,
    trend_sma: int = 200,
    max_gross: float = 1.0,
) -> Dict[str, object]:
    """Strictly T-1 causal ETF sector momentum rotation (survivorship-free alpha sleeve).

    Scores sectors by equal blend of `12-1m` and `6-1m` compounded momentum, selects `top_k`
    sectors strictly above lagged `SMA(trend_sma)`, and sizes inversely by trailing volatility
    (unused slots remain in cash/T-bills rather than forcing exposure in bear markets).
    """
    if close_prices is None or close_prices.empty or close_prices.shape[1] < 2:
        return {"status": "UNAVAILABLE_INSUFFICIENT_SECTORS", "weights": pd.DataFrame()}

    px = close_prices.apply(pd.to_numeric, errors="coerce").mask(lambda x: x <= 0.0, np.nan)
    px_lag = px.shift(1)
    sma_lag = px.rolling(int(trend_sma), min_periods=max(40, int(trend_sma) // 2)).mean().shift(1)
    mom_12_1 = px.shift(int(mom_skip)) / px.shift(int(mom_long)) - 1.0
    mom_6_1 = px.shift(int(mom_skip)) / px.shift(int(mom_short)) - 1.0
    score = 0.50 * mom_12_1 + 0.50 * mom_6_1

    rets = px.pct_change(fill_method=None)
    vol = (rets.rolling(int(vol_lookback), min_periods=max(20, int(vol_lookback) // 2)).std().shift(1) * math.sqrt(252.0)).clip(lower=0.06)

    n_rows, n_cols = px.shape
    w_arr = np.zeros((n_rows, n_cols), dtype=np.float64)
    sc_v = score.to_numpy(dtype=np.float64)
    vol_v = vol.to_numpy(dtype=np.float64)
    trend_v = (px_lag >= sma_lag).to_numpy(dtype=bool)
    k_eff = max(1, min(int(top_k), n_cols))

    for i in range(n_rows):
        sc_row = sc_v[i]
        vol_row = vol_v[i]
        tr_row = trend_v[i]
        valid = np.isfinite(sc_row) & np.isfinite(vol_row)
        if not np.any(valid):
            continue
        # Rank ALL valid sectors for top_k selection, then allocate cash if selected sector < SMA200
        idx_valid = np.where(valid)[0]
        ranked = idx_valid[np.argsort(-sc_row[idx_valid])]
        picked = ranked[:k_eff]
        inv_raw = np.zeros(n_cols, dtype=np.float64)
        for j in picked:
            if tr_row[j]:
                inv_raw[j] = 1.0 / max(0.06, vol_row[j])
        # Slot-budgeted sizing: each picked uptrend slot gets max_gross/k_eff vol-scaled share (cash if risk-off)
        active_picked = [j for j in picked if inv_raw[j] > 0.0]
        if not active_picked:
            continue
        sub_sum = float(sum(inv_raw[j] for j in active_picked))
        target_gross = float(max_gross) * (len(active_picked) / float(k_eff))
        for j in active_picked:
            w_arr[i, j] = (inv_raw[j] / sub_sum) * target_gross

    return {
        "status": "OK",
        "weights": pd.DataFrame(w_arr, index=px.index, columns=px.columns, dtype=np.float64),
    }
