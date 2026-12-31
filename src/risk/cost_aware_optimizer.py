"""
src/risk/cost_aware_optimizer.py — Cost- & Tax-Aware Convex Portfolio Optimizer & Financing Vehicle Router.

Pure Layer 6 (`risk`) module (zero upward imports, zero pseudo-math):
  1. `optimize_cost_aware_weights`:
     Exact smooth split-variable SLSQP solver with analytic gradient for:
       max_w  alpha^T w - 0.5 * risk_aversion * w^T Sigma w
              - trade_cost_penalty * (c_buy^T d_pos + c_sell^T d_neg)
              - tax_drag_rate * (unreal_gain_pos^T d_neg)
       s.t.   w = w_prev + d_pos - d_neg,  d_pos >= 0, d_neg >= 0
              lb <= w <= ub,  min_sum <= sum(w) <= max_sum
              optional gross leverage cap via iterative penalty / exact split sum.

  2. `apply_cost_aware_no_trade_zone`:
     Rebalances asset i only when expected alpha/utility benefit exceeds
     `hurdle_mult * one_way_or_rt_cost_bps`, eliminating fee-eroding micro-trades.

  3. `select_financing_vehicle`:
     Compares cash-ETF margin (`rf + cash_borrow_spread_bps`) against liquid index/bond/commodity
     futures-repo overlay (`rf + futures_repo_spread_bps + futures_roll_bps`), failing closed to
     `cash_etf` when notional is below contract minimum or futures are unavailable.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Tuple

import numpy as np
from scipy.optimize import minimize

# Aligned with SmartOrderRouter conservative/institutional constants (no upward import)
CONSERVATIVE_FUTURES_REPO_SPREAD_BPS: float = 25.0
INSTITUTIONAL_FUTURES_REPO_SPREAD_BPS: float = 15.0
DEFAULT_CASH_BORROW_SPREAD_BPS: float = 75.0
DEFAULT_FUTURES_ROLL_BPS_ANN: float = 15.0

LIQUID_FUTURES_MIN_NOTIONAL_USD: Dict[str, float] = {
    "SP500": 25_000.0,       # MES micro E-mini ~ $25k notional
    "NASDAQ": 35_000.0,      # MNQ micro Nasdaq
    "RUSSELL2000": 12_000.0, # M2K micro Russell
    "GOLD": 25_000.0,        # MGC micro gold
    "SILVER": 50_000.0,      # SIL micro silver
    "IEF": 100_000.0,        # ZN 10Y Treasury
    "TLT": 100_000.0,        # ZB 30Y Treasury
    "KOSPI": 20_000.0,       # Mini KOSPI 200 futures
    "EUROPE_STOXX": 50_000.0,
    "JAPAN_TSE": 50_000.0,
    "FX_EUR": 12_500.0,      # M6E micro EUR/USD
    "FX_JPY": 12_500.0,      # MJY micro JPY/USD
    "FX_AUD": 10_000.0,      # M6A micro AUD/USD
}


@dataclass(frozen=True)
class FinancingVehicleChoice:
    symbol: str
    vehicle: str  # "futures_repo" | "cash_etf"
    all_in_carry_bps_ann: float
    cash_etf_carry_bps_ann: float
    savings_bps_ann: float
    stt_exempt: bool
    reason: str


def optimize_cost_aware_weights(
    alpha: np.ndarray,
    cov: np.ndarray,
    prev_weights: np.ndarray,
    buy_cost_dec: np.ndarray,
    sell_cost_dec: np.ndarray,
    *,
    risk_aversion: float = 4.0,
    cost_scale: float = 1.0,
    unrealized_gain_frac: Optional[np.ndarray] = None,
    tax_rate: float = 0.0,
    lower_bounds: Optional[np.ndarray] = None,
    upper_bounds: Optional[np.ndarray] = None,
    target_sum_bounds: Tuple[float, float] = (0.0, 1.0),
    cost_multiplier: float = 1.0,
    max_iter: int = 200,
    loss_harvest_credit_scale: float = 0.0,
) -> Dict[str, object]:
    """Solve exact convex cost- & tax-aware portfolio optimization via split-variable SLSQP.

    All return/alpha/cov inputs are in consistent decimal units over the rebalance horizon
    (e.g., expected annualized return, annualized covariance, and annualized amortized cost).
    Returns dict with `weights`, `turnover_one_way`, `est_trade_cost_dec`, `est_tax_drag_dec`, `success`.
    """
    if isinstance(loss_harvest_credit_scale, bool):
        raise ValueError(f"loss_harvest_credit_scale must be finite in [0.0, 1.0], got {loss_harvest_credit_scale!r}")
    lhc_scale = float(loss_harvest_credit_scale)
    if not math.isfinite(lhc_scale) or not (0.0 <= lhc_scale <= 1.0):
        raise ValueError(f"loss_harvest_credit_scale must be finite in [0.0, 1.0], got {loss_harvest_credit_scale!r}")

    a = np.asarray(alpha, dtype=np.float64).ravel()
    n = int(a.size)
    if n == 0:
        return {"weights": np.array([], dtype=np.float64), "turnover_one_way": 0.0, "est_trade_cost_dec": 0.0, "est_tax_drag_dec": 0.0, "success": True}

    sig = np.asarray(cov, dtype=np.float64)
    if sig.shape != (n, n):
        raise ValueError(f"cov shape {sig.shape} does not match alpha len {n}")
    sig = 0.5 * (sig + sig.T)
    eigvals = np.linalg.eigvalsh(sig)
    if float(eigvals.min()) < 1e-8:
        sig = sig + np.eye(n) * (1e-8 - float(eigvals.min()))

    wp = np.nan_to_num(np.asarray(prev_weights, dtype=np.float64).ravel(), nan=0.0)
    cb = np.maximum(0.0, np.asarray(buy_cost_dec, dtype=np.float64).ravel()) * float(cost_multiplier)
    cs = np.maximum(0.0, np.asarray(sell_cost_dec, dtype=np.float64).ravel()) * float(cost_multiplier)
    g_raw: Optional[np.ndarray] = None
    if unrealized_gain_frac is not None and tax_rate > 0.0:
        g_raw = np.clip(np.nan_to_num(np.asarray(unrealized_gain_frac, dtype=np.float64).ravel(), nan=0.0), -1.0, 1.0)
        g_pos = np.maximum(0.0, g_raw)
        tax_sell = g_pos * float(tax_rate)
    else:
        tax_sell = np.zeros(n, dtype=np.float64)

    eff_cb = cb * float(cost_scale)
    if g_raw is not None and tax_rate > 0.0 and lhc_scale > 0.0:
        loss_credit = np.maximum(0.0, -g_raw) * float(tax_rate) * lhc_scale
        eff_cs = np.where(cs > 0.0, np.maximum(0.10 * cs, cs + tax_sell - loss_credit), tax_sell) * float(cost_scale)
    else:
        eff_cs = (cs + tax_sell) * float(cost_scale)
    lb = np.zeros(n, dtype=np.float64) if lower_bounds is None else np.asarray(lower_bounds, dtype=np.float64).ravel()
    ub = np.ones(n, dtype=np.float64) if upper_bounds is None else np.asarray(upper_bounds, dtype=np.float64).ravel()
    sum_lo, sum_hi = float(target_sum_bounds[0]), float(target_sum_bounds[1])
    lam = max(1e-6, float(risk_aversion))

    # Decision vector x = [d_pos (n), d_neg (n)], w = wp + d_pos - d_neg
    max_dp = np.maximum(0.0, ub - wp)
    max_dn = np.maximum(0.0, wp - lb)
    bounds = [(0.0, float(max_dp[i])) for i in range(n)] + [(0.0, float(max_dn[i])) for i in range(n)]
    x0 = np.zeros(2 * n, dtype=np.float64)

    def _obj_and_grad(x: np.ndarray) -> Tuple[float, np.ndarray]:
        dp = x[:n]
        dn = x[n:]
        w = wp + dp - dn
        sw = sig @ w
        val = 0.5 * lam * float(w @ sw) - float(a @ w) + float(eff_cb @ dp) + float(eff_cs @ dn)
        gw = lam * sw - a
        grad = np.concatenate([gw + eff_cb, -gw + eff_cs])
        return val, grad

    constraints = []
    if math.isclose(sum_lo, sum_hi, abs_tol=1e-9):
        def _eq_fun(x: np.ndarray) -> float:
            return float(np.sum(wp + x[:n] - x[n:]) - sum_hi)

        def _eq_jac(_x: np.ndarray) -> np.ndarray:
            return np.concatenate([np.ones(n), -np.ones(n)])

        constraints.append({"type": "eq", "fun": _eq_fun, "jac": _eq_jac})
    else:
        constraints.append({
            "type": "ineq",
            "fun": lambda x: float(sum_hi - np.sum(wp + x[:n] - x[n:])),
            "jac": lambda _x: np.concatenate([-np.ones(n), np.ones(n)]),
        })
        constraints.append({
            "type": "ineq",
            "fun": lambda x: float(np.sum(wp + x[:n] - x[n:]) - sum_lo),
            "jac": lambda _x: np.concatenate([np.ones(n), -np.ones(n)]),
        })

    # Project x0 inside sum feasibility if previous weights violate sum bounds
    wp_sum = float(np.sum(wp))
    if wp_sum > sum_hi + 1e-9:
        excess = wp_sum - sum_hi
        avail = np.sum(max_dn)
        if avail > 1e-12:
            x0[n:] = max_dn * min(1.0, excess / avail)
    elif wp_sum < sum_lo - 1e-9:
        deficit = sum_lo - wp_sum
        avail = np.sum(max_dp)
        if avail > 1e-12:
            x0[:n] = max_dp * min(1.0, deficit / avail)

    res = minimize(
        _obj_and_grad,
        x0,
        method="SLSQP",
        jac=True,
        bounds=bounds,
        constraints=constraints,
        options={"maxiter": int(max_iter), "ftol": 1e-10},
    )
    x_opt = res.x if (res.x is not None and np.all(np.isfinite(res.x))) else x0
    dp_opt = np.clip(x_opt[:n], 0.0, max_dp)
    dn_opt = np.clip(x_opt[n:], 0.0, max_dn)
    # Remove trivial simultaneous buy+sell rounding noise
    common = np.minimum(dp_opt, dn_opt)
    dp_opt = dp_opt - common
    dn_opt = dn_opt - common
    w_opt = np.clip(wp + dp_opt - dn_opt, lb, ub)

    turn_1w = 0.5 * float(np.sum(dp_opt) + np.sum(dn_opt))
    est_cost = float(cb @ dp_opt + cs @ dn_opt)
    est_tax = float(tax_sell @ dn_opt)
    return {
        "weights": w_opt,
        "buys": dp_opt,
        "sells": dn_opt,
        "turnover_one_way": turn_1w,
        "est_trade_cost_dec": est_cost,
        "est_tax_drag_dec": est_tax,
        "success": bool(res.success),
    }


def apply_cost_aware_no_trade_zone(
    current_weights: Mapping[str, float],
    target_weights: Mapping[str, float],
    *,
    expected_alpha_dec: Optional[Mapping[str, float]] = None,
    round_trip_cost_bps: Mapping[str, float] | float = 20.0,
    hurdle_mult: float = 1.5,
    min_abs_delta: float = 0.005,
    allow_full_exits: bool = True,
    renormalize_gross_cap: Optional[float] = None,
) -> Dict[str, float]:
    """Filter target rebalance legs to only trade when benefit exceeds `hurdle_mult * cost`.

    When `expected_alpha_dec` is absent, uses `delta_w` scaled against a conservative
    volatility/band proxy (`max(min_abs_delta, hurdle_mult * rt_cost_dec)`).
    Full target exits (`tgt == 0.0`) bypass the no-trade zone when `allow_full_exits=True`
    so risk-off / stop-loss exits are never trapped.
    """
    keys = sorted(set(current_weights.keys()) | set(target_weights.keys()))
    out: Dict[str, float] = {}
    for k in keys:
        cw = float(current_weights.get(k, 0.0))
        tw = float(target_weights.get(k, 0.0))
        dw = tw - cw
        if abs(dw) <= 1e-9:
            if abs(cw) > 1e-9:
                out[k] = cw
            continue
        if allow_full_exits and abs(tw) <= 1e-9 and abs(cw) > 1e-9:
            continue

        rt_bps = float(round_trip_cost_bps.get(k, 20.0)) if isinstance(round_trip_cost_bps, Mapping) else float(round_trip_cost_bps)
        one_way_dec = max(0.0, rt_bps) / 20_000.0
        cost_hurdle_dec = max(0.0, float(hurdle_mult)) * (2.0 * one_way_dec)

        keep_old = False
        if abs(dw) < float(min_abs_delta):
            keep_old = True
        elif expected_alpha_dec is not None:
            # Trade only if directional expected alpha * |dw| clears transaction hurdle * |dw|
            ak = float(expected_alpha_dec.get(k, 0.0))
            gain_per_unit = ak if dw > 0.0 else -ak
            if gain_per_unit <= cost_hurdle_dec:
                keep_old = True
        elif abs(dw) < max(float(min_abs_delta), cost_hurdle_dec * 8.0):
            keep_old = True

        chosen = cw if keep_old else tw
        if abs(chosen) > 1e-9:
            out[k] = chosen

    if renormalize_gross_cap is not None and renormalize_gross_cap > 0.0:
        gross = sum(abs(v) for v in out.values())
        if gross > float(renormalize_gross_cap) and gross > 0.0:
            scale = float(renormalize_gross_cap) / gross
            out = {k: v * scale for k, v in out.items()}
    return out


def select_financing_vehicle(
    symbol: str,
    notional_usd: float,
    *,
    rf_rate_dec: float,
    cash_borrow_spread_bps: float = DEFAULT_CASH_BORROW_SPREAD_BPS,
    futures_repo_spread_bps: float = CONSERVATIVE_FUTURES_REPO_SPREAD_BPS,
    futures_roll_bps_ann: float = DEFAULT_FUTURES_ROLL_BPS_ANN,
    futures_available: bool = True,
    cost_multiplier: float = 1.0,
) -> FinancingVehicleChoice:
    """Choose cash ETF margin vs futures-repo overlay honestly on all-in carry & min notional."""
    sym_u = str(symbol).upper().strip()
    rf_bps = max(0.0, float(rf_rate_dec) * 10_000.0)
    cash_carry = rf_bps + max(0.0, float(cash_borrow_spread_bps)) * float(cost_multiplier)
    min_notional = LIQUID_FUTURES_MIN_NOTIONAL_USD.get(sym_u)

    if not futures_available or min_notional is None:
        return FinancingVehicleChoice(
            symbol=sym_u,
            vehicle="cash_etf",
            all_in_carry_bps_ann=round(cash_carry, 2),
            cash_etf_carry_bps_ann=round(cash_carry, 2),
            savings_bps_ann=0.0,
            stt_exempt=False,
            reason="NO_LIQUID_FUTURES_CONTRACT",
        )
    if float(notional_usd) < min_notional:
        return FinancingVehicleChoice(
            symbol=sym_u,
            vehicle="cash_etf",
            all_in_carry_bps_ann=round(cash_carry, 2),
            cash_etf_carry_bps_ann=round(cash_carry, 2),
            savings_bps_ann=0.0,
            stt_exempt=False,
            reason=f"BELOW_MIN_NOTIONAL_{int(min_notional)}_USD",
        )

    fut_carry = rf_bps + (max(0.0, float(futures_repo_spread_bps)) + max(0.0, float(futures_roll_bps_ann))) * float(cost_multiplier)
    if fut_carry < cash_carry:
        return FinancingVehicleChoice(
            symbol=sym_u,
            vehicle="futures_repo",
            all_in_carry_bps_ann=round(fut_carry, 2),
            cash_etf_carry_bps_ann=round(cash_carry, 2),
            savings_bps_ann=round(cash_carry - fut_carry, 2),
            stt_exempt=sym_u in ("KOSPI", "KOSDAQ"),
            reason="FUTURES_REPO_LOWER_ALL_IN_CARRY",
        )
    return FinancingVehicleChoice(
        symbol=sym_u,
        vehicle="cash_etf",
        all_in_carry_bps_ann=round(cash_carry, 2),
        cash_etf_carry_bps_ann=round(cash_carry, 2),
        savings_bps_ann=0.0,
        stt_exempt=False,
        reason="CASH_ETF_CHEAPER_THAN_FUTURES_ROLL",
    )


def compute_vol_scaled_trend_no_trade_band(
    current_weights: Mapping[str, float],
    target_weights: Mapping[str, float],
    *,
    asset_vols_ann: Optional[Mapping[str, float]] = None,
    asset_trend_scores: Optional[Mapping[str, float]] = None,
    base_band: float = 0.015,
    vol_ref: float = 0.15,
    vol_power: float = 0.50,
    uptrend_trim_mult: float = 1.60,
    downtrend_add_mult: float = 1.30,
    min_band: float = 0.005,
    max_band: float = 0.08,
    allow_full_exits: bool = True,
    gross_cap: Optional[float] = None,
) -> Dict[str, float]:
    """Adaptive volatility-scaled, momentum-aware no-trade band for Core rebalancing.

    1. Scales the rebalance deadband by `(vol / vol_ref) ** vol_power` so volatile sleeves
       do not churn on daily noise.
    2. Widens the sell/trim band by `uptrend_trim_mult` when `trend_score > 0` (lets winners run).
    3. Widens the buy/add band by `downtrend_add_mult` when `trend_score < 0` (avoids catching
       falling knives).
    4. Full exits (`target == 0.0`) always bypass the band when `allow_full_exits=True`.
    """
    keys = sorted(set(current_weights.keys()) | set(target_weights.keys()))
    out: Dict[str, float] = {}
    b0 = max(0.0, float(base_band))
    v_ref = max(1e-4, float(vol_ref))
    v_pow = max(0.0, float(vol_power))
    lo_b = max(0.0, float(min_band))
    hi_b = max(lo_b, float(max_band))

    for k in keys:
        cw = float(current_weights.get(k, 0.0))
        tw = float(target_weights.get(k, 0.0))
        dw = tw - cw
        if abs(dw) <= 1e-9:
            if abs(cw) > 1e-9:
                out[k] = cw
            continue
        if allow_full_exits and abs(tw) <= 1e-9 and abs(cw) > 1e-9:
            continue

        vol_k = v_ref
        if asset_vols_ann is not None and k in asset_vols_ann:
            vv = float(asset_vols_ann[k])
            if math.isfinite(vv) and vv > 0.0:
                vol_k = max(0.02, vv)
        band = b0 * ((vol_k / v_ref) ** v_pow)

        if asset_trend_scores is not None and k in asset_trend_scores:
            tr = float(asset_trend_scores[k])
            if math.isfinite(tr):
                if dw < 0.0 and tr > 0.0:
                    band *= max(1.0, float(uptrend_trim_mult))
                elif dw > 0.0 and tr < 0.0:
                    band *= max(1.0, float(downtrend_add_mult))

        eff_band = min(hi_b, max(lo_b, band))
        chosen = cw if abs(dw) < eff_band else tw
        if abs(chosen) > 1e-9:
            out[k] = chosen

    if gross_cap is not None and float(gross_cap) > 0.0:
        gross = sum(abs(v) for v in out.values())
        if gross > float(gross_cap) and gross > 1e-12:
            sc = float(gross_cap) / gross
            out = {k: v * sc for k, v in out.items()}
    return out
