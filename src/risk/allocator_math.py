"""
allocator_math.py — Pure Horizon & Tail-Covariance Math Helpers for Risk Allocators.

Shared leaf module used by both ``PortfolioAllocator`` and ``UnifiedPortfolioAllocator``
so risk allocators form a strict acyclic dependency DAG.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

MULTI_HORIZON_TARGETS: Tuple[int, ...] = (5, 10, 20, 60, 120)
REGIME_HORIZON_WEIGHTS: Dict[str, Dict[int, float]] = {
    "BULL_LOW_VOL": {5: 0.15, 10: 0.20, 20: 0.30, 60: 0.20, 120: 0.15},
    "BULL_HIGH_VOL": {5: 0.25, 10: 0.25, 20: 0.25, 60: 0.15, 120: 0.10},
    "SIDEWAYS_LOW_VOL": {5: 0.20, 10: 0.25, 20: 0.30, 60: 0.15, 120: 0.10},
    "SIDEWAYS_HIGH_VOL": {5: 0.25, 10: 0.25, 20: 0.25, 60: 0.15, 120: 0.10},
    "BEAR_LOW_VOL": {5: 0.25, 10: 0.25, 20: 0.20, 60: 0.15, 120: 0.15},
    "BEAR_HIGH_VOL": {5: 0.30, 10: 0.25, 20: 0.20, 60: 0.15, 120: 0.10},
    "CRISIS": {5: 0.35, 10: 0.25, 20: 0.20, 60: 0.10, 120: 0.10},
    "DEFAULT": {5: 0.15, 10: 0.20, 20: 0.30, 60: 0.20, 120: 0.15},
}


def parse_target_horizon(target_horizon: Optional[Union[int, str]]) -> Optional[int]:
    """Parse explicit target horizon (int or e.g. '20d'); return None when unspecified."""
    if target_horizon is None:
        return None
    if isinstance(target_horizon, (int, np.integer)):
        return max(1, int(target_horizon))
    cleaned = str(target_horizon).strip().lower().rstrip("d")
    if cleaned.isdigit():
        return max(1, int(cleaned))
    return 20


def get_regime_horizon_weights(
    regime: Optional[Union[str, int, Dict[str, float]]] = None,
) -> Dict[int, float]:
    """Return normalized regime-adaptive weights over [5, 10, 20, 60, 120]d."""
    if isinstance(regime, dict) and regime:
        regime_key = max(regime.keys(), key=lambda k: regime[k])
        reg_str = str(regime_key).upper()
    elif regime is not None:
        reg_str = str(regime).upper()
    else:
        reg_str = "DEFAULT"
    if reg_str in ("2", "BULL"):
        reg_str = "BULL_LOW_VOL"
    elif reg_str in ("1", "SIDEWAYS", "NORMAL"):
        reg_str = "SIDEWAYS_LOW_VOL"
    elif reg_str in ("0", "BEAR"):
        reg_str = "BEAR_HIGH_VOL"
    for key in REGIME_HORIZON_WEIGHTS:
        if key != "DEFAULT" and key in reg_str:
            return dict(REGIME_HORIZON_WEIGHTS[key])
    if "CRISIS" in reg_str:
        return dict(REGIME_HORIZON_WEIGHTS["CRISIS"])
    if "BULL" in reg_str:
        return dict(REGIME_HORIZON_WEIGHTS["BULL_HIGH_VOL" if "HIGH_VOL" in reg_str else "BULL_LOW_VOL"])
    if "BEAR" in reg_str:
        return dict(REGIME_HORIZON_WEIGHTS["BEAR_LOW_VOL" if "LOW_VOL" in reg_str else "BEAR_HIGH_VOL"])
    if "SIDEWAYS" in reg_str:
        return dict(REGIME_HORIZON_WEIGHTS["SIDEWAYS_HIGH_VOL" if "HIGH_VOL" in reg_str else "SIDEWAYS_LOW_VOL"])
    return dict(REGIME_HORIZON_WEIGHTS["DEFAULT"])


def resolve_effective_horizon_days(
    target_horizon: Optional[Union[int, str]] = None,
    regime: Optional[Union[str, int, Dict[str, float]]] = None,
    available_horizons: Optional[Union[List[int], Tuple[int, ...], set]] = None,
) -> float:
    """Resolve effective horizon days: exact parsed horizon when explicit, or regime-weighted blend."""
    parsed = parse_target_horizon(target_horizon)
    if parsed is not None:
        return float(parsed)
    w_map = get_regime_horizon_weights(regime)
    if available_horizons:
        avail_set = {int(h) for h in available_horizons if int(h) in w_map}
        if avail_set:
            sub = {h: w_map[h] for h in avail_set}
            s_sub = sum(sub.values())
            if s_sub > 0:
                w_map = {h: w / s_sub for h, w in sub.items()}
    return float(sum(float(h) * float(w) for h, w in w_map.items()))


def blend_multi_horizon_returns_df(
    df: pd.DataFrame,
    regime: Optional[Union[str, int, Dict[str, float]]] = None,
) -> Tuple[Optional[pd.Series], List[int]]:
    """Blend available [5, 10, 20, 60, 120]d return columns from a predictions DataFrame."""
    w_map = get_regime_horizon_weights(regime)
    ret_sum = pd.Series(0.0, index=df.index, dtype=float)
    w_sum = pd.Series(0.0, index=df.index, dtype=float)
    found: List[int] = []
    for h, w in w_map.items():
        col = None
        for cand in (f"expected_return_{h}d", h, str(h)):
            if cand in df.columns:
                col = cand
                break
        if col is None:
            continue
        vals = pd.to_numeric(df[col], errors="coerce")
        valid_m = vals.notna() & np.isfinite(vals)
        if not valid_m.any():
            continue
        found.append(int(h))
        ret_sum = ret_sum + np.where(valid_m, vals.fillna(0.0) * float(w), 0.0)
        w_sum = w_sum + valid_m.astype(float) * float(w)
    if not found:
        return None, []
    blended = pd.Series(
        np.where(w_sum > 0.0, ret_sum / w_sum.replace(0.0, np.nan), np.nan),
        index=df.index,
        dtype=float,
    )
    return blended, found


def compute_tail_stress_cov(
    returns_matrix: np.ndarray,
    base_cov: np.ndarray,
    tail_quantile: float = 0.10,
    stress_weight: float = 0.30,
    use_clayton_copula: bool = True,
) -> np.ndarray:
    """Compute tail-stressed covariance matrix reflecting lower-tail dependence in crisis regimes."""
    if returns_matrix is None or len(returns_matrix) < 10 or returns_matrix.shape[1] < 2:
        return base_cov

    _, K = returns_matrix.shape
    mkt_ret = np.mean(returns_matrix, axis=1)
    tail_cutoff = np.quantile(mkt_ret, tail_quantile)
    tail_mask = mkt_ret <= tail_cutoff

    if tail_mask.sum() >= 3:
        tail_returns = returns_matrix[tail_mask]
        tail_cov = np.cov(tail_returns, rowvar=False)
        if tail_cov.shape == base_cov.shape and np.all(np.isfinite(tail_cov)):
            k_eff = float(np.clip(stress_weight, 0.0, 0.70))
            sigma_shrink = (1.0 - k_eff) * base_cov + k_eff * tail_cov

            if use_clayton_copula:
                stds = np.sqrt(np.maximum(np.diag(sigma_shrink), 1e-8))
                outer_std = np.outer(stds, stds)
                outer_std = np.where(outer_std > 0, outer_std, 1e-8)
                corr = np.clip(sigma_shrink / outer_std, -1.0, 1.0)

                try:
                    tail_rets_std = (tail_returns - np.mean(tail_returns, axis=0)) / np.maximum(
                        np.std(tail_returns, axis=0), 1e-6
                    )
                    joint_tail_prob = np.mean(tail_rets_std < -1.0, axis=1)
                    mean_tail_coincidence = float(np.mean(joint_tail_prob > 0.5))

                    if K >= 2 and len(tail_returns) >= 2:
                        t_corr = np.corrcoef(tail_returns, rowvar=False)
                        np.fill_diagonal(t_corr, 0.0)
                        off_diag = t_corr[np.triu_indices(K, k=1)]
                        avg_off_diag = (
                            float(np.nanmean(off_diag))
                            if len(off_diag) > 0 and np.any(np.isfinite(off_diag))
                            else 0.25
                        )
                        tau_est = float(
                            np.clip((2.0 / np.pi) * np.arcsin(np.clip(avg_off_diag, -0.99, 0.99)), 0.05, 0.85)
                        )
                    else:
                        tau_est = 0.25

                    tau_eff = float(np.clip(0.60 * tau_est + 0.40 * mean_tail_coincidence, 0.05, 0.80))
                    theta = max(0.01, 2.0 * tau_eff / max(1.0 - tau_eff, 1e-4))
                    lambda_l = float(np.clip(2.0 ** (-1.0 / theta), 0.10, 0.70))
                except Exception:
                    lambda_l = 0.25

                asym_corr = (1.0 - lambda_l) * corr + lambda_l * np.ones_like(corr)
                np.fill_diagonal(asym_corr, 1.0)
                c_evals, c_evecs = np.linalg.eigh(asym_corr)
                c_evals = np.maximum(c_evals, 1e-4)
                asym_corr = c_evecs @ np.diag(c_evals) @ c_evecs.T
                d_inv = 1.0 / np.sqrt(np.diag(asym_corr))
                asym_corr = asym_corr * np.outer(d_inv, d_inv)
                sigma_clayton = asym_corr * outer_std
                stressed_cov = (1.0 - lambda_l) * sigma_shrink + lambda_l * sigma_clayton
            else:
                stressed_cov = sigma_shrink

            res: np.ndarray = np.asarray(stressed_cov + 1e-5 * np.eye(K))
            from src.risk.dynamic_regime_leverage_allocator import DynamicRegimeLeverageAllocator

            return DynamicRegimeLeverageAllocator.denoise_covariance_nonlinear_rmt(
                res, top_modes=150, max_condition_number=45.0
            )

    return base_cov


def compute_downside_semi_cov(
    returns_matrix: np.ndarray,
    base_cov: Optional[np.ndarray] = None,
    target_return: float = 0.0,
    shrinkage_intensity: float = 0.20,
) -> np.ndarray:
    """Compute Downside Semi-Covariance Matrix (Sigma^-) for Sortino optimization."""
    if returns_matrix is None or len(returns_matrix) < 5 or returns_matrix.shape[1] < 2:
        return base_cov if base_cov is not None else np.eye(2)

    N, K = returns_matrix.shape
    downside_diff = np.minimum(returns_matrix - target_return, 0.0)
    semi_cov = np.dot(downside_diff.T, downside_diff) / max(N - 1, 1)

    if base_cov is not None and base_cov.shape == semi_cov.shape:
        k_shrink = float(np.clip(shrinkage_intensity, 0.0, 0.50))
        blended_semi = (1.0 - k_shrink) * semi_cov + k_shrink * base_cov
    else:
        blended_semi = semi_cov

    reg_target = np.diag(np.diag(blended_semi))
    np.fill_diagonal(reg_target, np.diag(blended_semi))

    delta = float(np.clip(shrinkage_intensity, 0.05, 0.30))
    shrunk_semi = (1.0 - delta) * blended_semi + delta * reg_target
    shrunk_semi += 1e-6 * np.eye(K)
    return np.asarray(shrunk_semi, dtype=np.float64)
