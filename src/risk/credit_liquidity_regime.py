"""
src/risk/credit_liquidity_regime.py — Causal Credit/Liquidity Regime & Dynamic 3-Way Risk Budget.

Pure Layer 6 (`risk`) module (`SHADOW_ONLY`, opt-in). Uses leading macro-credit indicators
(`BAMLH0A0HYM2` HY OAS, `NFCI`, `DFII10` real yield, Fed net liquidity `WALCL - WTREGEN - RRP*1000`)
to address two gaps identified in `kthur/stock` diagnostics:
  1. Trailing `VIX/VIX3M` and equity-bond correlation lag slow 2022-style rate/inflation shocks.
  2. Static `50/15/35` (`Core/TSMOM/Sat`) weights and `1.45x` leverage ignore regime volatility
     and credit-tightening cycles.

Strict causality contract:
  - Every macro series and return input is lagged `shift(1)` before rolling Z-score / volatility.
  - Missing macro inputs yield `status="UNAVAILABLE_NO_MACRO_DATA"` and neutral `leverage=base_lev`
    (never fabricates macro series).
"""

from __future__ import annotations

import math
from typing import Dict, Mapping, Optional

import numpy as np
import pandas as pd


def _rolling_causal_z(ser: pd.Series, window: int = 252, min_periods: int = 60) -> pd.Series:
    s = pd.to_numeric(ser, errors="coerce").ffill().shift(1)
    mu = s.rolling(int(window), min_periods=int(min_periods)).mean()
    sd = s.rolling(int(window), min_periods=int(min_periods)).std().replace(0.0, np.nan)
    return ((s - mu) / sd).clip(-3.5, 3.5)


def compute_credit_liquidity_stress(
    dates: pd.DatetimeIndex,
    *,
    hy_oas_pct: Optional[pd.Series] = None,
    nfci: Optional[pd.Series] = None,
    dfii10_pct: Optional[pd.Series] = None,
    walcl_usd_m: Optional[pd.Series] = None,
    tga_usd_m: Optional[pd.Series] = None,
    rrp_usd_b: Optional[pd.Series] = None,
    z_window: int = 252,
    stress_z_start: float = 0.50,
    stress_z_full: float = 2.00,
    min_leverage: float = 1.00,
    max_leverage: float = 1.45,
) -> Dict[str, object]:
    """Compute strictly T-1 causal credit/liquidity stress Z-score and leverage throttle."""
    idx = pd.DatetimeIndex(dates).sort_values()
    components: Dict[str, pd.Series] = {}

    if hy_oas_pct is not None and not hy_oas_pct.empty:
        hy = pd.to_numeric(hy_oas_pct, errors="coerce").reindex(idx).ffill()
        # Combine level z-score and 60d widening momentum
        hy_z = 0.60 * _rolling_causal_z(hy, z_window) + 0.40 * _rolling_causal_z(hy.diff(60), z_window)
        components["hy_oas_z"] = hy_z

    if nfci is not None and not nfci.empty:
        components["nfci_z"] = _rolling_causal_z(nfci.reindex(idx), z_window)

    if dfii10_pct is not None and not dfii10_pct.empty:
        r10 = pd.to_numeric(dfii10_pct, errors="coerce").reindex(idx).ffill()
        components["real_yield_mom_z"] = _rolling_causal_z(r10.diff(60), z_window)

    if walcl_usd_m is not None and tga_usd_m is not None and rrp_usd_b is not None:
        w_s = pd.to_numeric(walcl_usd_m, errors="coerce").reindex(idx).ffill()
        t_s = pd.to_numeric(tga_usd_m, errors="coerce").reindex(idx).ffill()
        r_s = pd.to_numeric(rrp_usd_b, errors="coerce").reindex(idx).ffill() * 1000.0  # B -> M USD
        net_liq = w_s - t_s - r_s
        # Falling net liquidity -> positive stress z-score
        components["net_liq_contraction_z"] = -_rolling_causal_z(net_liq.diff(60), z_window)

    if not components:
        neutral = pd.Series(0.0, index=idx, dtype=np.float64)
        lev_ser = pd.Series(float(max_leverage), index=idx, dtype=np.float64)
        return {
            "status": "UNAVAILABLE_NO_MACRO_DATA",
            "available_components": [],
            "composite_stress_z": neutral,
            "recommended_max_leverage": lev_ser,
            "duration_tilt_short_tips": pd.Series(False, index=idx, dtype=bool),
        }

    comp_df = pd.DataFrame(components, index=idx)
    comp_z = comp_df.mean(axis=1, skipna=True).fillna(0.0).clip(-3.0, 3.5)

    span = max(0.1, float(stress_z_full - stress_z_start))
    damp = ((comp_z - float(stress_z_start)) / span).clip(0.0, 1.0)
    rec_lev = float(max_leverage) - damp * max(0.0, float(max_leverage - min_leverage))

    # Flag short-TIPS / floating-rate tilt when real yields are rising quickly (`z > 1.0`)
    if "real_yield_mom_z" in comp_df.columns:
        dur_tilt = (comp_df["real_yield_mom_z"] > 1.0).fillna(False)
    else:
        dur_tilt = pd.Series(False, index=idx, dtype=bool)

    return {
        "status": "OK",
        "available_components": sorted(components.keys()),
        "composite_stress_z": comp_z,
        "recommended_max_leverage": rec_lev,
        "duration_tilt_short_tips": dur_tilt,
    }


def compute_dynamic_three_way_risk_budget(
    sleeve_returns: Mapping[str, pd.Series],
    *,
    base_risk_budgets: Optional[Mapping[str, float]] = None,
    vol_lookback: int = 60,
    min_vol_periods: int = 20,
    vol_floor: float = 0.04,
    min_weight: float = 0.05,
    max_weight: float = 0.70,
    stress_z_latest: Optional[float] = None,
    crisis_tsmom_boost: float = 0.15,
) -> Dict[str, object]:
    """Compute strictly T-1 causal inverse-volatility weights across `core`, `lf_tsmom`, `sat`.

    Optionally boosts crisis-alpha sleeve (`lf_tsmom`) when `stress_z_latest > 0.75` and
    renormalizes strictly to sum=1.0 within `[min_weight, max_weight]` bounds.
    """
    keys = [k for k in ("core", "lf_tsmom", "sat") if k in sleeve_returns]
    if not keys:
        return {"weights": {}, "vols_ann": {}, "status": "UNAVAILABLE_NO_SLEEVES"}

    budgets = dict(base_risk_budgets or {"core": 0.50, "lf_tsmom": 0.15, "sat": 0.35})
    vols: Dict[str, float] = {}
    raw: Dict[str, float] = {}

    for k in keys:
        ser = pd.to_numeric(sleeve_returns[k], errors="coerce").dropna()
        # Exclude final contemporaneous bar strictly for T-1 causal budget calculation
        hist = ser.iloc[:-1].tail(int(vol_lookback)) if len(ser) > 1 else pd.Series(dtype=float)
        if len(hist) >= int(min_vol_periods):
            v_ann = max(float(vol_floor), float(hist.std() * math.sqrt(252.0)))
        else:
            v_ann = 0.12
        vols[k] = round(v_ann, 6)
        b_k = max(0.0, float(budgets.get(k, 1.0 / len(keys))))
        if k == "lf_tsmom" and stress_z_latest is not None and math.isfinite(float(stress_z_latest)) and float(stress_z_latest) > 0.75:
            scale = min(1.0, (float(stress_z_latest) - 0.75) / 1.25)
            b_k += float(crisis_tsmom_boost) * scale
        raw[k] = b_k / v_ann

    tot = sum(raw.values())
    if tot <= 1e-12:
        eq = round(1.0 / len(keys), 6)
        return {"weights": {k: eq for k in keys}, "vols_ann": vols, "status": "FALLBACK_EQUAL"}

    w = {k: raw[k] / tot for k in keys}
    # Iterative clip-and-renormalize to respect [min_weight, max_weight] while preserving sum=1.0
    lo = min(float(min_weight), 1.0 / len(keys))
    hi = max(float(max_weight), 1.0 / len(keys))
    for _ in range(10):
        w = {k: float(np.clip(v, lo, hi)) for k, v in w.items()}
        s_w = sum(w.values())
        if s_w <= 0.0:
            break
        w = {k: v / s_w for k, v in w.items()}
        if all(lo - 1e-9 <= v <= hi + 1e-9 for v in w.values()):
            break

    return {
        "status": "OK",
        "weights": {k: round(w[k], 6) for k in keys},
        "vols_ann": vols,
        "stress_z_used": round(float(stress_z_latest), 4) if (stress_z_latest is not None and math.isfinite(float(stress_z_latest))) else None,
    }


def compute_unified_tail_risk_scaler(
    dates: pd.DatetimeIndex,
    *,
    portfolio_returns: Optional[pd.Series] = None,
    vix_ratio: Optional[pd.Series] = None,
    credit_stress_z: Optional[pd.Series] = None,
    target_vol_ann: float = 0.14,
    vol_lookback: int = 21,
    min_scale: float = 0.50,
    max_scale: float = 1.00,
    vix_ratio_start: float = 1.00,
    vix_ratio_full: float = 1.15,
    credit_z_start: float = 0.75,
    credit_z_full: float = 2.25,
) -> Dict[str, object]:
    """Single non-compounding causal T-1 tail-risk exposure scaler.

    Combines Moreira-Muir realized-volatility targeting, `VIX/VIX3M` term-structure backwardation,
    and credit/liquidity stress Z-score via `min(...)` so risk overlays never double-penalize.
    """
    idx = pd.DatetimeIndex(dates).sort_values()
    lo = max(0.0, float(min_scale))
    hi = max(lo, float(max_scale))
    components: Dict[str, pd.Series] = {}

    if portfolio_returns is not None and not portfolio_returns.empty:
        rp = pd.to_numeric(portfolio_returns, errors="coerce").reindex(idx).fillna(0.0).shift(1)
        rv = (rp.rolling(max(5, int(vol_lookback)), min_periods=max(5, int(vol_lookback) // 2)).std() * math.sqrt(252.0)).clip(lower=0.04)
        vol_sc = (float(target_vol_ann) / rv).clip(lower=lo, upper=hi).fillna(hi)
        components["vol_managed"] = vol_sc

    if vix_ratio is not None and not vix_ratio.empty:
        vr = pd.to_numeric(vix_ratio, errors="coerce").reindex(idx).ffill().shift(1)
        span_v = max(1e-4, float(vix_ratio_full - vix_ratio_start))
        damp_v = ((vr - float(vix_ratio_start)) / span_v).clip(0.0, 1.0).fillna(0.0)
        components["vix_term"] = (hi - damp_v * (hi - lo)).clip(lower=lo, upper=hi)

    if credit_stress_z is not None and not credit_stress_z.empty:
        cz = pd.to_numeric(credit_stress_z, errors="coerce").reindex(idx).ffill().shift(1)
        span_c = max(1e-4, float(credit_z_full - credit_z_start))
        damp_c = ((cz - float(credit_z_start)) / span_c).clip(0.0, 1.0).fillna(0.0)
        components["credit_stress"] = (hi - damp_c * (hi - lo)).clip(lower=lo, upper=hi)

    if not components:
        return {
            "status": "UNAVAILABLE_NO_INPUTS",
            "available_components": [],
            "scale": pd.Series(hi, index=idx, dtype=np.float64),
            "components": {},
        }

    comp_df = pd.DataFrame(components, index=idx)
    unified = comp_df.min(axis=1).clip(lower=lo, upper=hi).fillna(hi)
    return {
        "status": "OK",
        "available_components": sorted(components.keys()),
        "scale": unified,
        "components": components,
    }


def compute_credit_carry_rotation_weights(
    dates: pd.DatetimeIndex,
    *,
    credit_stress_z: Optional[pd.Series] = None,
    hy_oas_pct: Optional[pd.Series] = None,
    base_credit_weight: float = 0.25,
    stress_exit_z: float = 0.75,
    stress_full_exit_z: float = 1.75,
) -> Dict[str, object]:
    """Strictly T-1 rotation between credit carry (`credit_carry`) and safe Treasury (`treasury`)."""
    idx = pd.DatetimeIndex(dates).sort_values()
    base_w = float(np.clip(base_credit_weight, 0.0, 1.0))

    if credit_stress_z is not None and not credit_stress_z.empty:
        z_ser = pd.to_numeric(credit_stress_z, errors="coerce").reindex(idx).ffill().shift(1).fillna(0.0)
        source = "credit_stress_z"
    elif hy_oas_pct is not None and not hy_oas_pct.empty:
        hy = pd.to_numeric(hy_oas_pct, errors="coerce").reindex(idx).ffill()
        z_ser = (0.60 * _rolling_causal_z(hy, 252) + 0.40 * _rolling_causal_z(hy.diff(60), 252)).fillna(0.0)
        source = "hy_oas_pct"
    else:
        return {
            "status": "UNAVAILABLE_NO_CREDIT_DATA",
            "source": "none",
            "credit_weight": pd.Series(base_w, index=idx, dtype=np.float64),
            "treasury_weight": pd.Series(1.0 - base_w, index=idx, dtype=np.float64),
        }

    span = max(0.1, float(stress_full_exit_z - stress_exit_z))
    damp = ((z_ser - float(stress_exit_z)) / span).clip(0.0, 1.0)
    w_cred = (base_w * (1.0 - damp)).clip(0.0, base_w)
    w_tsy = 1.0 - w_cred
    return {
        "status": "OK",
        "source": source,
        "credit_weight": w_cred,
        "treasury_weight": w_tsy,
    }
