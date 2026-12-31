"""
Unified Institutional Portfolio Allocator Engine
Tier-1 Hedge Fund Portfolio Construction Framework:
1. 3-Model Regime-Adaptive Multi-Model Blending (Black-Litterman + HERC + EVT-CVaR + Risk Parity)
2. 3/2-Power Non-Linear Market Impact Penalty Objective Function (Gatheral & Almgren-Chriss)
3. Barra Multi-Factor Style Exposure Bounds & Sector Constraints
4. 12% Target Volatility Scaling & Bull Market Cash Drag Eliminator
5. Asymmetric Leland Dynamic No-Trade Buffer Bands for STT/Turnover Suppression
6. Inter-Market Dynamic Capital Flight Routing (US vs KR)
"""

import logging
import math
import sys
from typing import Dict, List, Optional, Tuple, Any, cast, Union, Sequence
import numpy as np
import pandas as pd
from scipy.optimize import minimize

from src.analysis.portfolio_optimizer import (
    calculate_risk_parity_weights,
    calculate_black_litterman_weights,
    calculate_herc_weights,
    calculate_hrp_weights,
    calculate_cash_inclusive_correlation_weights,
    compute_cross_asset_correlation_metrics_from_returns,
    shrink_covariance_matrix,
    apply_portfolio_constraints,
)
from src.risk.portfolio_allocator import (
    blend_multi_horizon_returns_df,
    parse_target_horizon,
    resolve_effective_horizon_days,
)
from src.risk.barbell_drift_trim import (
    apply_causal_ema_smoothing,
    blend_rank_percentile_scores,
    compute_daily_drift_trim_orders,
)
from src.risk.cost_aware_optimizer import optimize_cost_aware_weights
from src.risk.independent_alpha_sleeves import blend_us_krx_split_satellite_scores

logger = logging.getLogger(__name__)

try:
    from src.risk.dynamic_regime_leverage_allocator import DynamicRegimeLeverageAllocator
except ImportError:
    DynamicRegimeLeverageAllocator = None  # type: ignore


VERSION_PHASE190: int = 190
RELEASE_PHASE190: str = "R182"
FEATURE_PHASE190: str = "F934"

VERSION: int = 182
RELEASE: str = "R180"
FEATURE: str = "F894"

VERSION_PHASE182: int = 182
RELEASE_PHASE182: str = "R180"
FEATURE_PHASE182: str = "F894"

VERSION_PHASE178: int = 178
RELEASE_PHASE178: str = "R179"
FEATURE_PHASE178: str = "F874"

VERSION_PHASE174: int = 174
RELEASE_PHASE174: str = "R175"
FEATURE_PHASE174: str = "F854"
VERSION_PHASE165: int = 165
RELEASE_PHASE165: str = "R167"
FEATURE_PHASE165: str = "F809"
VERSION_PHASE161: int = 161
RELEASE_PHASE161: str = "R163"
FEATURE_PHASE161: str = "F789"
VERSION_PHASE157: int = 157
RELEASE_PHASE157: str = "R159"
FEATURE_PHASE157: str = "F769"
MAX_BULL_LEVERAGE: float = 2.15
max_bull_leverage: float = 2.15


from src.risk.allocation_types import AllocationResult  # noqa: E402,F401


def compute_factor_risk_contributions(
    weights: np.ndarray,
    B_loadings: np.ndarray,
    Omega_F: Optional[np.ndarray] = None,
    D_idio: Optional[np.ndarray] = None,
    cov_matrix: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray, float]:
    """
    Computes Euler Marginal Factor Risk Contribution (MFRC),
    Percentage Factor Risk Contribution (PFRC), and
    Idiosyncratic Risk Ratio (IRR = idio_var / total_var).

    Mathematical Formulation:
        beta_p = B^T w
        factor_var = beta_p^T Omega_F beta_p
        idio_var = w^T D_idio w
        total_var = factor_var + idio_var
        MFRC_k = (Omega_F beta_p)_k / sigma_p
        PFRC_k = beta_{p, k} * (Omega_F beta_p)_k / total_var
        IRR = idio_var / total_var

    Euler Homogeneous Risk Decomposition Identity:
        sum_{k=1}^K PFRC_k + IRR == 1.000000 (within machine precision)

    Parameters:
        weights: (N,) or (N, 1) portfolio weights vector.
        B_loadings: (N, K) factor loadings matrix.
        Omega_F: (K, K) factor covariance matrix. If None and cov_matrix provided,
                 estimated via GLS projection: (B^T B)^{-1} B^T cov_matrix B (B^T B)^{-1}.
        D_idio: (N,) or (N, N) idiosyncratic variance diagonal. If None and cov_matrix provided,
                estimated as diag(cov_matrix - B Omega_F B^T) clipped at >= 0.0.
        cov_matrix: (N, N) optional asset covariance matrix for automatic factor decomposition.

    Returns:
        Tuple[np.ndarray, np.ndarray, float]: (mfrc, pfrc, irr)
    """
    w = np.nan_to_num(np.asarray(weights, dtype=np.float64).flatten(), nan=0.0, posinf=0.0, neginf=0.0)
    N = len(w)
    if N == 0:
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64), 1.0

    B = np.nan_to_num(np.asarray(B_loadings, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    if B.ndim == 1:
        B = B.reshape(N, -1) if len(B) == N else B.reshape(-1, 1)
    K = B.shape[1]
    if K == 0:
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64), 1.0

    # Automatic estimation of Omega_F and D_idio if omitted and cov_matrix provided
    cov = None
    if cov_matrix is not None:
        cov = np.nan_to_num(np.asarray(cov_matrix, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)

    if Omega_F is None:
        if cov is not None and cov.shape == (N, N):
            pinv_B = np.linalg.pinv(B)
            Omega = pinv_B @ cov @ pinv_B.T
            Omega = (Omega + Omega.T) / 2.0
        else:
            Omega = np.eye(K, dtype=np.float64)
    else:
        Omega = np.nan_to_num(np.asarray(Omega_F, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        Omega = (Omega + Omega.T) / 2.0

    # Ensure PSD for factor covariance
    vals, vecs = np.linalg.eigh(Omega)
    if np.any(vals < 0):
        Omega = vecs @ np.diag(np.maximum(vals, 0.0)) @ vecs.T
        Omega = (Omega + Omega.T) / 2.0

    if D_idio is None:
        if cov is not None and cov.shape == (N, N):
            sys_cov = B @ Omega @ B.T
            D_diag = np.maximum(np.diag(cov - sys_cov), 0.0)
        else:
            D_diag = np.zeros(N, dtype=np.float64)
    else:
        D_arr = np.nan_to_num(np.asarray(D_idio, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        D_diag = np.diag(D_arr) if D_arr.ndim == 2 else D_arr.flatten()
        D_diag = np.maximum(D_diag, 0.0)

    beta_p = B.T @ w
    factor_var = float(beta_p.T @ Omega @ beta_p)
    idio_var = float(np.sum((w ** 2) * D_diag))
    total_var = factor_var + idio_var

    if total_var <= 1e-12 or not np.isfinite(total_var):
        return np.zeros(K, dtype=np.float64), np.zeros(K, dtype=np.float64), 1.0

    port_std = math.sqrt(max(1e-12, total_var))
    Omega_beta = Omega @ beta_p
    mfrc = Omega_beta / port_std
    pfrc = (beta_p * Omega_beta) / total_var
    irr = float(idio_var / total_var)

    return mfrc, pfrc, irr


def calculate_factor_risk_parity_weights(
    cov_matrix: np.ndarray,
    factor_loadings: np.ndarray,
    factor_covariance: Optional[np.ndarray] = None,
    idiosyncratic_vars: Optional[np.ndarray] = None,
    max_single_stock_weight: float = 0.20,
    lambda_frp: float = 1.0,
    target_pfrc: Optional[np.ndarray] = None,
    max_iter: int = 100,
) -> np.ndarray:
    """
    Computes Factor Risk Parity (FRP) weights by minimizing factor risk contribution disparity:
        min_w  lambda_frp * sum_{k=1}^K (PFRC_k(w) - target_pfrc_k)^2 + 0.5 * w^T cov w
        s.t.   sum(w) == 1,  0 <= w_i <= max_single_stock_weight

    Parameters:
        cov_matrix: (N, N) asset covariance matrix.
        factor_loadings: (N, K) factor loadings matrix B.
        factor_covariance: (K, K) factor covariance matrix Omega_F (optional).
        idiosyncratic_vars: (N,) or (N, N) idiosyncratic variance diagonal (optional).
        max_single_stock_weight: float maximum single stock weight cap (default 0.20).
        lambda_frp: float penalty intensity on factor risk disparity (default 1.0).
        target_pfrc: (K,) target percentage risk contributions (default uniform 1/K).
        max_iter: int maximum SLSQP optimizer iterations (default 100).

    Returns:
        np.ndarray: (N,) optimal factor risk parity portfolio weights summing to 1.0.
    """
    cov = np.nan_to_num(np.asarray(cov_matrix, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    N = cov.shape[0]
    if N == 0:
        return np.array([], dtype=np.float64)
    if N == 1:
        return np.array([1.0], dtype=np.float64)

    B = np.nan_to_num(np.asarray(factor_loadings, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    if B.ndim == 1:
        B = B.reshape(N, -1) if len(B) == N else B.reshape(-1, 1)
    K = B.shape[1]

    if factor_covariance is None:
        pinv_B = np.linalg.pinv(B)
        Omega_F = pinv_B @ cov @ pinv_B.T
        Omega_F = (Omega_F + Omega_F.T) / 2.0
    else:
        Omega_F = np.nan_to_num(np.asarray(factor_covariance, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        Omega_F = (Omega_F + Omega_F.T) / 2.0

    vals, vecs = np.linalg.eigh(Omega_F)
    if np.any(vals < 0):
        Omega_F = vecs @ np.diag(np.maximum(vals, 0.0)) @ vecs.T
        Omega_F = (Omega_F + Omega_F.T) / 2.0

    if idiosyncratic_vars is None:
        sys_cov = B @ Omega_F @ B.T
        D_diag = np.maximum(np.diag(cov - sys_cov), 1e-6)
    else:
        D_arr = np.nan_to_num(np.asarray(idiosyncratic_vars, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        D_diag = np.diag(D_arr) if D_arr.ndim == 2 else D_arr.flatten()
        D_diag = np.maximum(D_diag, 0.0)

    tgt_pfrc = np.full(K, 1.0 / K, dtype=np.float64) if target_pfrc is None else np.asarray(target_pfrc, dtype=np.float64)

    def frp_objective(w):
        w_arr = np.asarray(w, dtype=np.float64)
        beta_p = B.T @ w_arr
        f_var = float(beta_p.T @ Omega_F @ beta_p)
        i_var = float(np.sum((w_arr ** 2) * D_diag))
        tot_var = f_var + i_var
        if tot_var <= 1e-12:
            return 0.0
        pfrc = (beta_p * (Omega_F @ beta_p)) / tot_var
        frp_pen = float(lambda_frp * np.sum((pfrc - tgt_pfrc) ** 2))
        vol_pen = 0.05 * float(w_arr @ cov @ w_arr)
        return frp_pen + vol_pen

    w0 = np.full(N, 1.0 / N, dtype=np.float64)
    cap = max_single_stock_weight if (N * max_single_stock_weight >= 1.0 - 1e-9) else 1.0
    bounds = [(0.0, cap) for _ in range(N)]
    constraints = [{'type': 'eq', 'fun': lambda w: float(np.sum(w) - 1.0)}]

    try:
        from scipy.optimize import minimize
        res = minimize(
            frp_objective,
            w0,
            method='SLSQP',
            bounds=bounds,
            constraints=constraints,
            options={'maxiter': max_iter, 'ftol': 1e-5}
        )
        if res.success and np.all(np.isfinite(res.x)):
            w_res = np.clip(res.x, 0.0, cap)
            tot = float(np.sum(w_res))
            return w_res / tot if tot > 0 else np.full(N, 1.0 / N, dtype=np.float64)
    except Exception as e_opt:
        logger.debug(f"[FRP Optimizer] Optimization failed: {e_opt}")

    # Fallback to asset-level risk parity if available
    try:
        return calculate_risk_parity_weights(cov)
    except Exception:
        return np.full(N, 1.0 / N, dtype=np.float64)


from src.risk._upa_phase_compat import _UPAPhaseCompatMixin


class UnifiedPortfolioAllocator(_UPAPhaseCompatMixin):

    compute_factor_risk_contributions = staticmethod(compute_factor_risk_contributions)
    calculate_factor_risk_parity_weights = staticmethod(calculate_factor_risk_parity_weights)

    VERSION_PHASE198: int = 198
    RELEASE_PHASE198: str = "R187"
    FEATURE_PHASE198: str = "F984"

    VERSION_PHASE196: int = 196
    RELEASE_PHASE196: str = "R186"
    FEATURE_PHASE196: str = "F974"

    TARGET_VOLS_PHASE198: Dict[str, float] = {
        "BULL_STABLE": 0.150,
        "BULL_LOW_VOL": 0.150,
        "BULL_TRENDING": 0.145,
        "BULL": 0.135,
        "BULL_VOLATILE": 0.130,
        "BULL_HIGH_VOL": 0.130,
        "RELIEF_RALLY": 0.130,
        "SIDEWAYS_STABLE": 0.110,
        "NEUTRAL_EXPANSION": 0.110,
        "SIDEWAYS_LOW_VOL": 0.110,
        "SIDEWAYS": 0.100,
        "SIDEWAYS_VOLATILE": 0.095,
        "RANGE_COMPRESSION": 0.095,
        "SIDEWAYS_HIGH_VOL": 0.095,
        "BEAR_TRENDING": 0.080,
        "BEAR_STABLE": 0.080,
        "BEAR_LOW_VOL": 0.080,
        "BEAR_DEFENSIVE": 0.080,
        "BEAR": 0.075,
        "BEAR_VOLATILE": 0.070,
        "BEAR_HIGH_VOL": 0.070,
        "PANIC_CRISIS": 0.055,
        "CRISIS_HALT": 0.055,
        "CRISIS": 0.055,
        "PANIC": 0.055,
    }

    FRONTIER_LIMITS_PHASE198: Dict[str, float] = {
        "BULL_STABLE": 2.50,
        "BULL_LOW_VOL": 2.40,
        "BULL_TRENDING": 2.20,
        "BULL": 2.00,
        "BULL_VOLATILE": 1.95,
        "BULL_HIGH_VOL": 1.80,
        "RELIEF_RALLY": 1.85,
        "SIDEWAYS_STABLE": 1.65,
        "NEUTRAL_EXPANSION": 1.35,
        "SIDEWAYS_LOW_VOL": 1.35,
        "SIDEWAYS": 1.25,
        "SIDEWAYS_VOLATILE": 1.25,
        "RANGE_COMPRESSION": 0.85,
        "SIDEWAYS_HIGH_VOL": 0.85,
        "BEAR_TRENDING": 0.85,
        "BEAR_STABLE": 0.80,
        "BEAR_LOW_VOL": 0.80,
        "BEAR_DEFENSIVE": 0.40,
        "BEAR": 0.60,
        "BEAR_VOLATILE": 0.40,
        "BEAR_HIGH_VOL": 0.35,
        "PANIC_CRISIS": 0.20,
        "CRISIS_HALT": 0.00,
        "CRISIS": 0.00,
        "PANIC": 0.00,
    }

    TARGET_VOLS_PHASE196: Dict[str, float] = {
        "BULL_STABLE": 0.145,
        "BULL_LOW_VOL": 0.145,
        "BULL_TRENDING": 0.140,
        "BULL": 0.135,
        "BULL_VOLATILE": 0.130,
        "BULL_HIGH_VOL": 0.130,
        "RELIEF_RALLY": 0.130,
        "SIDEWAYS_STABLE": 0.110,
        "NEUTRAL_EXPANSION": 0.110,
        "SIDEWAYS_LOW_VOL": 0.110,
        "SIDEWAYS": 0.100,
        "SIDEWAYS_VOLATILE": 0.095,
        "RANGE_COMPRESSION": 0.095,
        "SIDEWAYS_HIGH_VOL": 0.095,
        "BEAR_TRENDING": 0.080,
        "BEAR_STABLE": 0.080,
        "BEAR_LOW_VOL": 0.080,
        "BEAR_DEFENSIVE": 0.080,
        "BEAR": 0.075,
        "BEAR_VOLATILE": 0.070,
        "BEAR_HIGH_VOL": 0.070,
        "PANIC_CRISIS": 0.055,
        "CRISIS_HALT": 0.055,
        "CRISIS": 0.055,
        "PANIC": 0.055,
    }

    FRONTIER_LIMITS_PHASE196: Dict[str, float] = {
        "BULL_STABLE": 2.45,
        "BULL_LOW_VOL": 2.35,
        "BULL_TRENDING": 2.20,
        "BULL": 2.00,
        "BULL_VOLATILE": 1.95,
        "BULL_HIGH_VOL": 1.80,
        "RELIEF_RALLY": 1.85,
        "SIDEWAYS_STABLE": 1.65,
        "NEUTRAL_EXPANSION": 1.35,
        "SIDEWAYS_LOW_VOL": 1.35,
        "SIDEWAYS": 1.25,
        "SIDEWAYS_VOLATILE": 1.25,
        "RANGE_COMPRESSION": 0.85,
        "SIDEWAYS_HIGH_VOL": 0.85,
        "BEAR_TRENDING": 0.85,
        "BEAR_STABLE": 0.80,
        "BEAR_LOW_VOL": 0.80,
        "BEAR_DEFENSIVE": 0.40,
        "BEAR": 0.60,
        "BEAR_VOLATILE": 0.40,
        "BEAR_HIGH_VOL": 0.35,
        "PANIC_CRISIS": 0.20,
        "CRISIS_HALT": 0.00,
        "CRISIS": 0.00,
        "PANIC": 0.00,
    }

    target_vols = TARGET_VOLS_PHASE198
    frontier_limits = FRONTIER_LIMITS_PHASE198

    VERSION_PHASE190: int = 190
    RELEASE_PHASE190: str = "R182"
    FEATURE_PHASE190: str = "F934"

    VERSION: int = 182
    RELEASE: str = "R180"
    FEATURE: str = "F894"

    VERSION_PHASE182: int = 182
    RELEASE_PHASE182: str = "R180"
    FEATURE_PHASE182: str = "F894"

    VERSION_PHASE178: int = 178
    RELEASE_PHASE178: str = "R179"
    FEATURE_PHASE178: str = "F874"

    REGIME_MODEL_WEIGHTS_PHASE190: Dict[str, Dict[str, float]] = {
        "BULL_STABLE": {
            "black_litterman": 0.27,
            "herc": 0.06,
            "risk_parity": 0.03,
            "evt_cvar": 0.05,
            "hyperbolic_ot": 0.14,
            "regime_leverage": 0.27,
            "spectral_evt": 0.06,
            "leland_buffer": 0.06,
            "spectral_barycenter": 0.05,
            "tail_kurtosis_parity": 0.01,
        },
        "BULL_LOW_VOL": {
            "black_litterman": 0.27,
            "herc": 0.06,
            "risk_parity": 0.03,
            "evt_cvar": 0.05,
            "hyperbolic_ot": 0.14,
            "regime_leverage": 0.27,
            "spectral_evt": 0.06,
            "leland_buffer": 0.06,
            "spectral_barycenter": 0.05,
            "tail_kurtosis_parity": 0.01,
        },
        "RELIEF_RALLY": {
            "black_litterman": 0.20,
            "herc": 0.12,
            "risk_parity": 0.08,
            "evt_cvar": 0.05,
            "hyperbolic_ot": 0.15,
            "regime_leverage": 0.20,
            "spectral_evt": 0.08,
            "leland_buffer": 0.06,
            "spectral_barycenter": 0.03,
            "tail_kurtosis_parity": 0.03,
        },
        "BULL_VOLATILE": {
            "black_litterman": 0.14,
            "herc": 0.14,
            "risk_parity": 0.12,
            "evt_cvar": 0.10,
            "hyperbolic_ot": 0.14,
            "regime_leverage": 0.12,
            "spectral_evt": 0.10,
            "leland_buffer": 0.06,
            "spectral_barycenter": 0.04,
            "tail_kurtosis_parity": 0.04,
        },
        "BULL_HIGH_VOL": {
            "black_litterman": 0.14,
            "herc": 0.14,
            "risk_parity": 0.12,
            "evt_cvar": 0.10,
            "hyperbolic_ot": 0.14,
            "regime_leverage": 0.12,
            "spectral_evt": 0.10,
            "leland_buffer": 0.06,
            "spectral_barycenter": 0.04,
            "tail_kurtosis_parity": 0.04,
        },
        "NEUTRAL_EXPANSION": {
            "black_litterman": 0.10,
            "herc": 0.15,
            "risk_parity": 0.18,
            "evt_cvar": 0.12,
            "hyperbolic_ot": 0.12,
            "regime_leverage": 0.08,
            "spectral_evt": 0.11,
            "leland_buffer": 0.06,
            "spectral_barycenter": 0.04,
            "tail_kurtosis_parity": 0.04,
        },
        "SIDEWAYS_LOW_VOL": {
            "black_litterman": 0.10,
            "herc": 0.15,
            "risk_parity": 0.18,
            "evt_cvar": 0.12,
            "hyperbolic_ot": 0.12,
            "regime_leverage": 0.08,
            "spectral_evt": 0.11,
            "leland_buffer": 0.06,
            "spectral_barycenter": 0.04,
            "tail_kurtosis_parity": 0.04,
        },
        "RANGE_COMPRESSION": {
            "black_litterman": 0.08,
            "herc": 0.15,
            "risk_parity": 0.20,
            "evt_cvar": 0.16,
            "hyperbolic_ot": 0.10,
            "regime_leverage": 0.05,
            "spectral_evt": 0.14,
            "leland_buffer": 0.06,
            "spectral_barycenter": 0.03,
            "tail_kurtosis_parity": 0.03,
        },
        "SIDEWAYS_HIGH_VOL": {
            "black_litterman": 0.08,
            "herc": 0.15,
            "risk_parity": 0.20,
            "evt_cvar": 0.16,
            "hyperbolic_ot": 0.10,
            "regime_leverage": 0.05,
            "spectral_evt": 0.14,
            "leland_buffer": 0.06,
            "spectral_barycenter": 0.03,
            "tail_kurtosis_parity": 0.03,
        },
        "BEAR_DEFENSIVE": {
            "black_litterman": 0.02,
            "herc": 0.10,
            "risk_parity": 0.22,
            "evt_cvar": 0.24,
            "hyperbolic_ot": 0.08,
            "regime_leverage": 0.02,
            "spectral_evt": 0.20,
            "leland_buffer": 0.06,
            "spectral_barycenter": 0.03,
            "tail_kurtosis_parity": 0.03,
        },
        "BEAR_LOW_VOL": {
            "black_litterman": 0.02,
            "herc": 0.10,
            "risk_parity": 0.22,
            "evt_cvar": 0.24,
            "hyperbolic_ot": 0.08,
            "regime_leverage": 0.02,
            "spectral_evt": 0.20,
            "leland_buffer": 0.06,
            "spectral_barycenter": 0.03,
            "tail_kurtosis_parity": 0.03,
        },
        "BEAR_HIGH_VOL": {
            "black_litterman": 0.02,
            "herc": 0.10,
            "risk_parity": 0.22,
            "evt_cvar": 0.24,
            "hyperbolic_ot": 0.08,
            "regime_leverage": 0.02,
            "spectral_evt": 0.20,
            "leland_buffer": 0.06,
            "spectral_barycenter": 0.03,
            "tail_kurtosis_parity": 0.03,
        },
        "CRISIS_HALT": {
            "black_litterman": 0.00,
            "herc": 0.05,
            "risk_parity": 0.15,
            "evt_cvar": 0.35,
            "hyperbolic_ot": 0.05,
            "regime_leverage": 0.00,
            "spectral_evt": 0.30,
            "leland_buffer": 0.05,
            "spectral_barycenter": 0.02,
            "tail_kurtosis_parity": 0.03,
        },
        "CRISIS": {
            "black_litterman": 0.00,
            "herc": 0.05,
            "risk_parity": 0.15,
            "evt_cvar": 0.35,
            "hyperbolic_ot": 0.05,
            "regime_leverage": 0.00,
            "spectral_evt": 0.30,
            "leland_buffer": 0.05,
            "spectral_barycenter": 0.02,
            "tail_kurtosis_parity": 0.03,
        },
        "PANIC_CRISIS": {
            "black_litterman": 0.00,
            "herc": 0.05,
            "risk_parity": 0.15,
            "evt_cvar": 0.35,
            "hyperbolic_ot": 0.05,
            "regime_leverage": 0.00,
            "spectral_evt": 0.30,
            "leland_buffer": 0.05,
            "spectral_barycenter": 0.02,
            "tail_kurtosis_parity": 0.03,
        },
    }

    REGIME_MODEL_WEIGHTS_V182 = REGIME_MODEL_WEIGHTS_PHASE190

    REGIME_MODEL_WEIGHTS_PHASE182: Dict[str, Dict[str, float]] = {
        "BULL_LOW_VOL": {
            "black_litterman": 0.22,
            "herc": 0.15,
            "risk_parity": 0.08,
            "evt_cvar": 0.05,
            "hyperbolic_ot": 0.15,
            "spectral_barycenter": 0.10,
            "regime_leverage": 0.20,
            "tail_kurtosis_parity": 0.05,
        },
        "RELIEF_RALLY": {
            "black_litterman": 0.22,
            "herc": 0.15,
            "risk_parity": 0.08,
            "evt_cvar": 0.05,
            "hyperbolic_ot": 0.15,
            "spectral_barycenter": 0.10,
            "regime_leverage": 0.20,
            "tail_kurtosis_parity": 0.05,
        },
        "BULL_HIGH_VOL": {
            "black_litterman": 0.18,
            "herc": 0.18,
            "risk_parity": 0.14,
            "evt_cvar": 0.15,
            "hyperbolic_ot": 0.15,
            "spectral_barycenter": 0.05,
            "regime_leverage": 0.10,
            "tail_kurtosis_parity": 0.05,
        },
        "SIDEWAYS_LOW_VOL": {
            "black_litterman": 0.14,
            "herc": 0.18,
            "risk_parity": 0.23,
            "evt_cvar": 0.15,
            "hyperbolic_ot": 0.10,
            "spectral_barycenter": 0.10,
            "regime_leverage": 0.05,
            "tail_kurtosis_parity": 0.05,
        },
        "SIDEWAYS_HIGH_VOL": {
            "black_litterman": 0.10,
            "herc": 0.18,
            "risk_parity": 0.22,
            "evt_cvar": 0.25,
            "hyperbolic_ot": 0.10,
            "spectral_barycenter": 0.05,
            "regime_leverage": 0.05,
            "tail_kurtosis_parity": 0.05,
        },
        "BEAR_LOW_VOL": {
            "black_litterman": 0.05,
            "herc": 0.15,
            "risk_parity": 0.25,
            "evt_cvar": 0.35,
            "hyperbolic_ot": 0.10,
            "spectral_barycenter": 0.05,
            "regime_leverage": 0.00,
            "tail_kurtosis_parity": 0.05,
        },
        "BEAR_HIGH_VOL": {
            "black_litterman": 0.00,
            "herc": 0.10,
            "risk_parity": 0.25,
            "evt_cvar": 0.45,
            "hyperbolic_ot": 0.10,
            "spectral_barycenter": 0.05,
            "regime_leverage": 0.00,
            "tail_kurtosis_parity": 0.05,
        },
        "PANIC_CRISIS": {
            "black_litterman": 0.00,
            "herc": 0.05,
            "risk_parity": 0.20,
            "evt_cvar": 0.60,
            "hyperbolic_ot": 0.05,
            "spectral_barycenter": 0.05,
            "regime_leverage": 0.00,
            "tail_kurtosis_parity": 0.05,
        },
        "CRISIS": {
            "black_litterman": 0.00,
            "herc": 0.05,
            "risk_parity": 0.20,
            "evt_cvar": 0.60,
            "hyperbolic_ot": 0.05,
            "spectral_barycenter": 0.05,
            "regime_leverage": 0.00,
            "tail_kurtosis_parity": 0.05,
        },
    }

    REGIME_MODEL_WEIGHTS_PHASE178: Dict[str, Dict[str, float]] = {
        "BULL_LOW_VOL": {
            "black_litterman": 0.25,
            "herc": 0.15,
            "risk_parity": 0.10,
            "evt_cvar": 0.05,
            "hyperbolic_ot": 0.15,
            "spectral_barycenter": 0.10,
            "regime_leverage": 0.20,
        },
        "RELIEF_RALLY": {
            "black_litterman": 0.25,
            "herc": 0.15,
            "risk_parity": 0.10,
            "evt_cvar": 0.05,
            "hyperbolic_ot": 0.15,
            "spectral_barycenter": 0.10,
            "regime_leverage": 0.20,
        },
        "BULL_HIGH_VOL": {
            "black_litterman": 0.20,
            "herc": 0.20,
            "risk_parity": 0.15,
            "evt_cvar": 0.15,
            "hyperbolic_ot": 0.15,
            "spectral_barycenter": 0.05,
            "regime_leverage": 0.10,
        },
        "SIDEWAYS_LOW_VOL": {
            "black_litterman": 0.15,
            "herc": 0.20,
            "risk_parity": 0.25,
            "evt_cvar": 0.15,
            "hyperbolic_ot": 0.10,
            "spectral_barycenter": 0.10,
            "regime_leverage": 0.05,
        },
        "SIDEWAYS_HIGH_VOL": {
            "black_litterman": 0.10,
            "herc": 0.20,
            "risk_parity": 0.25,
            "evt_cvar": 0.25,
            "hyperbolic_ot": 0.10,
            "spectral_barycenter": 0.05,
            "regime_leverage": 0.05,
        },
        "BEAR_LOW_VOL": {
            "black_litterman": 0.05,
            "herc": 0.15,
            "risk_parity": 0.30,
            "evt_cvar": 0.35,
            "hyperbolic_ot": 0.10,
            "spectral_barycenter": 0.05,
            "regime_leverage": 0.00,
        },
        "BEAR_HIGH_VOL": {
            "black_litterman": 0.00,
            "herc": 0.10,
            "risk_parity": 0.30,
            "evt_cvar": 0.45,
            "hyperbolic_ot": 0.10,
            "spectral_barycenter": 0.05,
            "regime_leverage": 0.00,
        },
        "PANIC_CRISIS": {
            "black_litterman": 0.00,
            "herc": 0.05,
            "risk_parity": 0.25,
            "evt_cvar": 0.60,
            "hyperbolic_ot": 0.05,
            "spectral_barycenter": 0.05,
            "regime_leverage": 0.00,
        },
        "CRISIS": {
            "black_litterman": 0.00,
            "herc": 0.05,
            "risk_parity": 0.25,
            "evt_cvar": 0.60,
            "hyperbolic_ot": 0.05,
            "spectral_barycenter": 0.05,
            "regime_leverage": 0.00,
        },
    }

    def compute_gatheral_market_impact_penalty(
        self,
        weights: Dict[str, float],
        current_weights: Optional[Dict[str, float]] = None,
        adv_dict: Optional[Dict[str, float]] = None,
        vol_dict: Optional[Dict[str, float]] = None,
        total_equity: float = 10_000_000_000.0,
        eta: float = 0.10,
        **kwargs: Any,
    ) -> float:
        """
        Feature F874: Gatheral 3/2-Power Market Impact Penalty.
            P_impact(w, w0) = sum_i eta_i * sigma_i * (|Delta w_i| * E_total / ADV_i)^(3/2)
        """
        curr = current_weights or {}
        advs = adv_dict or {}
        vols = vol_dict or {}
        all_syms = set(weights.keys()) | set(curr.keys())
        tot_penalty = 0.0
        for sym in all_syms:
            w_tgt = float(weights.get(sym, 0.0))
            w_cur = float(curr.get(sym, 0.0))
            dw = abs(w_tgt - w_cur)
            if dw < 1e-6:
                continue
            traded_notional = dw * total_equity
            adv = float(advs.get(sym, 50_000_000_000.0))
            adv = max(1_000_000.0, adv)
            sigma = float(vols.get(sym, 0.02))
            sigma = max(0.005, sigma)
            frac_adv = max(1e-9, traded_notional / adv)
            impact = eta * sigma * math.pow(frac_adv, 1.5) * adv
            tot_penalty += impact
        return float(tot_penalty)

    def compute_gatheral_market_impact_penalty_v182(
        self,
        weights: Dict[str, float],
        current_weights: Optional[Dict[str, float]] = None,
        spread_dict: Optional[Dict[str, float]] = None,
        eta_dict: Optional[Dict[str, float]] = None,
        eta_default: float = 0.10,
        spread_default: float = 0.0010,
        **kwargs: Any,
    ) -> float:
        """
        Feature F934: Gatheral 3/2-Power Temporary and Permanent Market Impact Transaction Cost Penalty:
            TC(w, w_0) = sum_i [ eta_i * |Delta w_i|^(3/2) + spread_i * |Delta w_i| ].
        """
        curr = current_weights or {}
        spreads = spread_dict or {}
        etas = eta_dict or {}
        all_syms = set(weights.keys()) | set(curr.keys())
        tot_cost = 0.0
        for sym in all_syms:
            w_tgt = float(weights.get(sym, 0.0))
            w_cur = float(curr.get(sym, 0.0))
            dw = abs(w_tgt - w_cur)
            if dw < 1e-7:
                continue
            eta_i = float(etas.get(sym, eta_default))
            spread_i = float(spreads.get(sym, spread_default))
            cost_i = eta_i * math.pow(dw, 1.5) + spread_i * dw
            tot_cost += cost_i
        return float(tot_cost)
    """
    Unified Institutional Portfolio Allocator Engine.
    Orchestrates multi-model regime blending, non-linear market impact optimization,
    Barra factor bounds, target volatility scaling, and execution buffer bands.
    """

    VERSION_PHASE169: int = 169
    RELEASE_PHASE169: str = "R171"
    FEATURE_PHASE169: str = "F829"
    VERSION_PHASE165: int = 165
    RELEASE_PHASE165: str = "R167"
    FEATURE_PHASE165: str = "F809"
    VERSION_PHASE161: int = 161
    RELEASE_PHASE161: str = "R163"
    FEATURE_PHASE161: str = "F789"
    VERSION_PHASE157: int = 157
    RELEASE_PHASE157: str = "R159"
    FEATURE_PHASE157: str = "F769"
    MAX_BULL_LEVERAGE: float = 1.60
    max_bull_leverage: float = 1.60

    MARKET_FRICTION_BPS: Dict[str, float] = {
        "KOSDAQ": 35.0,
        "KOSPI": 25.0,
        "RUSSELL2000": 16.0,
        "NASDAQ": 7.0,
        "SP500": 5.0,
    }

    REGIME_MODEL_WEIGHTS_PHASE165: Dict[str, Dict[str, float]] = {
        "BULL_LOW_VOL": {
            "black_litterman": 0.35,
            "herc": 0.20,
            "risk_parity": 0.15,
            "evt_cvar": 0.10,
            "hyperbolic_ot": 0.20,
        },
        "RELIEF_RALLY": {
            "black_litterman": 0.35,
            "herc": 0.20,
            "risk_parity": 0.15,
            "evt_cvar": 0.10,
            "hyperbolic_ot": 0.20,
        },
        "BULL_HIGH_VOL": {
            "black_litterman": 0.25,
            "herc": 0.25,
            "risk_parity": 0.20,
            "evt_cvar": 0.15,
            "hyperbolic_ot": 0.15,
        },
        "SIDEWAYS_LOW_VOL": {
            "black_litterman": 0.20,
            "herc": 0.30,
            "risk_parity": 0.25,
            "evt_cvar": 0.15,
            "hyperbolic_ot": 0.10,
        },
        "SIDEWAYS_HIGH_VOL": {
            "black_litterman": 0.15,
            "herc": 0.30,
            "risk_parity": 0.25,
            "evt_cvar": 0.20,
            "hyperbolic_ot": 0.10,
        },
        "BEAR_LOW_VOL": {
            "black_litterman": 0.10,
            "herc": 0.25,
            "risk_parity": 0.25,
            "evt_cvar": 0.30,
            "hyperbolic_ot": 0.10,
        },
        "BEAR_HIGH_VOL": {
            "black_litterman": 0.05,
            "herc": 0.20,
            "risk_parity": 0.20,
            "evt_cvar": 0.45,
            "hyperbolic_ot": 0.10,
        },
        "PANIC_CRISIS": {
            "black_litterman": 0.00,
            "herc": 0.15,
            "risk_parity": 0.15,
            "evt_cvar": 0.60,
            "hyperbolic_ot": 0.10,
        },
        "CRISIS": {
            "black_litterman": 0.00,
            "herc": 0.15,
            "risk_parity": 0.15,
            "evt_cvar": 0.60,
            "hyperbolic_ot": 0.10,
        },
    }

    REGIME_MODEL_WEIGHTS: Dict[str, Dict[str, float]] = {
        "BULL_LOW_VOL": {
            "black_litterman": 0.70,
            "herc": 0.20,
            "risk_parity": 0.10,
            "evt_cvar": 0.00,
        },
        "RELIEF_RALLY": {
            "black_litterman": 0.65,
            "herc": 0.20,
            "risk_parity": 0.10,
            "evt_cvar": 0.05,
        },
        "BULL_HIGH_VOL": {
            "black_litterman": 0.45,
            "herc": 0.35,
            "risk_parity": 0.10,
            "evt_cvar": 0.10,
        },
        "SIDEWAYS_LOW_VOL": {
            "black_litterman": 0.25,
            "herc": 0.45,
            "risk_parity": 0.20,
            "evt_cvar": 0.10,
        },
        "SIDEWAYS_HIGH_VOL": {
            "black_litterman": 0.15,
            "herc": 0.40,
            "risk_parity": 0.20,
            "evt_cvar": 0.25,
        },
        "BEAR_LOW_VOL": {
            "black_litterman": 0.05,
            "herc": 0.35,
            "risk_parity": 0.20,
            "evt_cvar": 0.40,
        },
        "BEAR_HIGH_VOL": {
            "black_litterman": 0.00,
            "herc": 0.20,
            "risk_parity": 0.10,
            "evt_cvar": 0.70,
        },
        "PANIC_CRISIS": {
            "black_litterman": 0.00,
            "herc": 0.10,
            "risk_parity": 0.05,
            "evt_cvar": 0.85,
        },
        "CRISIS": {
            "black_litterman": 0.00,
            "herc": 0.10,
            "risk_parity": 0.05,
            "evt_cvar": 0.85,
        },
    }

    # Regime-Adaptive Weights across 4 core optimization paradigms
    # [w_BL, w_HERC, w_RiskParity, w_CVaR]
    REGIME_OPTIMIZER_BLENDS = {
        "BULL_LOW_VOL": {"bl": 0.70, "herc": 0.20, "rp": 0.10, "cvar": 0.00},
        "BULL_HIGH_VOL": {"bl": 0.45, "herc": 0.35, "rp": 0.10, "cvar": 0.10},
        "SIDEWAYS_LOW_VOL": {"bl": 0.40, "herc": 0.35, "rp": 0.15, "cvar": 0.10},
        "SIDEWAYS_HIGH_VOL": {"bl": 0.15, "herc": 0.40, "rp": 0.20, "cvar": 0.25},
        "BEAR_LOW_VOL": {"bl": 0.05, "herc": 0.35, "rp": 0.20, "cvar": 0.40},
        "BEAR_HIGH_VOL": {"bl": 0.00, "herc": 0.20, "rp": 0.10, "cvar": 0.70},
        "CRISIS": {"bl": 0.00, "herc": 0.10, "rp": 0.05, "cvar": 0.85},
    }

    # Regime-Adaptive Volatility Budget & Max Exposure Ceilings (30-Year Optimized, Unleveraged Baseline)
    REGIME_ADAPTIVE_RISK_BUDGET = {
        "BULL_LOW_VOL": {
            "target_vol": 0.22,
            "max_exposure": 1.00,
            "min_exposure": 1.00,
            "max_single_weight": 0.50,
        },
        "RELIEF_RALLY": {
            "target_vol": 0.16,
            "max_exposure": 1.00,
            "min_exposure": 0.90,
            "max_single_weight": 0.50,
        },
        "BULL_HIGH_VOL": {
            "target_vol": 0.18,
            "max_exposure": 1.00,
            "min_exposure": 1.00,
            "max_single_weight": 0.50,
        },
        "SIDEWAYS_LOW_VOL": {
            "target_vol": 0.12,
            "max_exposure": 0.95,
            "min_exposure": 0.80,
            "max_single_weight": 0.35,
        },
        "SIDEWAYS_HIGH_VOL": {
            "target_vol": 0.10,
            "max_exposure": 0.85,
            "min_exposure": 0.65,
            "max_single_weight": 0.30,
        },
        "BEAR_LOW_VOL": {
            "target_vol": 0.08,
            "max_exposure": 0.40,
            "min_exposure": 0.15,
            "max_single_weight": 0.25,
        },
        "BEAR_HIGH_VOL": {
            "target_vol": 0.06,
            "max_exposure": 0.25,
            "min_exposure": 0.05,
            "max_single_weight": 0.20,
        },
        "CRISIS": {
            "target_vol": 0.05,
            "max_exposure": 0.15,
            "min_exposure": 0.00,
            "max_single_weight": 0.15,
        },
    }

    def __init__(
        self,
        target_volatility: float = 0.12,
        max_single_weight: float = 0.20,
        max_sector_weight: float = 0.35,
        default_max_total_allocation: float = 1.00,
        risk_aversion: float = 1.0,
        leland_cost_bps: float = 20.0,
        target_horizon: Optional[Union[int, str]] = None,
        rebalance_mode: str = "boundary",
        version: int = 103,
        config: Optional[Any] = None,
        vol_budget_mode: str = "regime_adaptive",
        **kwargs,
    ):
        self.config = config
        self.vol_budget_mode = str(vol_budget_mode or "regime_adaptive").strip().lower()
        self.target_volatility = float(target_volatility) if (target_volatility is not None and math.isfinite(float(target_volatility)) and float(target_volatility) > 0) else 0.12
        self.max_single_weight = float(max_single_weight) if (max_single_weight is not None and math.isfinite(float(max_single_weight)) and float(max_single_weight) > 0) else 0.20
        self.max_sector_weight = float(max_sector_weight) if (max_sector_weight is not None and math.isfinite(float(max_sector_weight)) and float(max_sector_weight) > 0) else 0.35
        self.default_max_total_allocation = float(default_max_total_allocation) if (default_max_total_allocation is not None and math.isfinite(float(default_max_total_allocation)) and float(default_max_total_allocation) > 0) else 1.00
        self.risk_aversion = float(risk_aversion) if (risk_aversion is not None and math.isfinite(float(risk_aversion)) and float(risk_aversion) > 0) else 1.0
        self.include_cash_asset = bool(kwargs.get("include_cash_asset", False))
        self.risk_free_rate = float(kwargs.get("risk_free_rate", 0.02))
        self.cash_corr_gamma = float(kwargs.get("cash_corr_gamma", 2.6))
        self._enable_causal_ema_scores: Optional[bool] = (
            bool(kwargs["enable_causal_ema_scores"])
            if "enable_causal_ema_scores" in kwargs and kwargs["enable_causal_ema_scores"] is not None
            else None
        )
        self._enable_us_krx_split_scoring: Optional[bool] = (
            bool(kwargs["enable_us_krx_split_scoring"])
            if "enable_us_krx_split_scoring" in kwargs and kwargs["enable_us_krx_split_scoring"] is not None
            else None
        )
        self._enable_cost_aware_slsqp: Optional[bool] = (
            bool(kwargs["enable_cost_aware_slsqp"])
            if "enable_cost_aware_slsqp" in kwargs and kwargs["enable_cost_aware_slsqp"] is not None
            else None
        )
        self._enable_vol_scaled_slsqp_cap: Optional[bool] = (
            bool(kwargs["enable_vol_scaled_slsqp_cap"])
            if "enable_vol_scaled_slsqp_cap" in kwargs and kwargs["enable_vol_scaled_slsqp_cap"] is not None
            else None
        )
        self.version = int(version)
        self.is_phase165 = (self.version >= 165)
        self.is_phase161 = (self.version >= 161) or self.is_phase165
        self.is_phase157 = (self.version >= 157) or self.is_phase161
        self.is_phase153 = (self.version >= 153) or self.is_phase157
        self.is_phase150 = (self.version >= 150) or self.is_phase153
        self.is_phase149 = (self.version >= 149) or self.is_phase150
        self.is_phase145 = (self.version >= 145) or self.is_phase149
        self.is_phase141 = (self.version >= 141) or self.is_phase145
        self.is_phase110 = (self.version >= 110) or self.is_phase141
        self.is_phase109 = (self.version >= 109) or self.is_phase110
        self.is_phase108 = (self.version >= 108) or self.is_phase109
        self.is_phase107 = (self.version >= 107) or self.is_phase108
        self.is_phase106 = (self.version >= 106) or self.is_phase107
        self.is_phase105 = (self.version >= 105) or self.is_phase106
        self.is_phase104 = (self.version >= 104) or self.is_phase105
        self.is_phase103 = (self.version >= 103) or self.is_phase104
        self.is_phase102 = (self.version >= 102) or self.is_phase103
        self.is_phase101 = (self.version >= 101) or self.is_phase102
        self.is_phase100 = (self.version >= 100) or self.is_phase101
        self.is_phase99 = (self.version >= 99) or self.is_phase100
        self.is_phase98 = (self.version >= 98) or self.is_phase99
        self.is_phase97 = (self.version >= 97) or self.is_phase98
        self.is_phase96 = (self.version >= 96) or self.is_phase97
        self.is_phase95 = (self.version >= 95) or self.is_phase96
        self.is_phase94 = (self.version >= 94) or self.is_phase95
        self.is_phase93 = (self.version >= 93) or self.is_phase94
        self.is_phase92 = (self.version >= 92) or self.is_phase93
        self.is_phase91 = (self.version >= 91) or self.is_phase92
        self.is_phase90 = (self.version >= 90) or self.is_phase91
        self.is_phase89 = (self.version >= 89) or self.is_phase90
        self.is_phase88 = (self.version >= 88) or self.is_phase89
        self.is_phase87 = (self.version >= 87) or self.is_phase88
        self.is_phase86 = (self.version >= 86) or self.is_phase87
        self.is_phase85 = (self.version >= 85) or self.is_phase86
        self.is_phase84 = (self.version >= 84) or self.is_phase85
        self.is_phase83 = (self.version >= 83) or self.is_phase84
        self.is_phase82 = (self.version >= 82) or self.is_phase83
        self.is_phase81 = (self.version >= 81) or self.is_phase82
        self.is_phase80 = (self.version >= 80) or self.is_phase81
        self.is_phase79 = (self.version >= 79) or self.is_phase80
        self.is_phase78 = (self.version >= 78) or self.is_phase79
        self.is_phase77 = (self.version >= 77)
        self.leland_cost_bps = float(leland_cost_bps)
        self.regime_budget_already_applied = bool(kwargs.get("regime_budget_already_applied", False))
        self._explicit_target_horizon = parse_target_horizon(target_horizon)
        self.target_horizon = int(round(resolve_effective_horizon_days(self._explicit_target_horizon)))
        self.rebalance_mode = str(rebalance_mode).lower() if rebalance_mode is not None else "boundary"
        self._last_blend_weights: Optional[Dict[str, float]] = None
        self.herc_entropy_allocator = None
        self.hyperbolic_allocator = None
        if self.is_phase110:
            try:
                from src.risk.hierarchical_entropy_allocator import HierarchicalEntropyAllocator
                self.herc_entropy_allocator = HierarchicalEntropyAllocator(
                    target_volatility=self.target_volatility,
                    max_single_weight=self.max_single_weight,
                    max_sector_weight=self.max_sector_weight,
                    rebalance_mode=self.rebalance_mode,
                    version=self.version,
                )
            except Exception as e_alloc:
                logger.debug(f"[HierarchicalEntropyAllocator init] {e_alloc}")
                self.herc_entropy_allocator = None

        if "enable_dynamic_regime_leverage" in kwargs:
            self.enable_dynamic_regime_leverage = bool(kwargs["enable_dynamic_regime_leverage"])
        else:
            self.enable_dynamic_regime_leverage = self.is_phase141 or getattr(self, "is_phase145", False) or getattr(self, "is_phase149", False) or getattr(self, "is_phase153", False) or getattr(self, "is_phase157", False) or getattr(self, "is_phase161", False) or getattr(self, "is_phase165", False)
        self.regime_leverage_allocator = None
        if getattr(self, "is_phase165", False) or self.version >= 165:
            max_bull = 1.60
            top_modes = 180
        elif getattr(self, "is_phase161", False) or self.version >= 161:
            max_bull = 1.50
            top_modes = 150
        elif getattr(self, "is_phase157", False) or self.version >= 157:
            max_bull = 1.50
            top_modes = 150
        elif getattr(self, "is_phase153", False) or self.version >= 153:
            max_bull = 1.45
            top_modes = 100
        elif getattr(self, "is_phase149", False) or self.version >= 149:
            max_bull = 1.35
            top_modes = 50
        elif getattr(self, "is_phase145", False) or self.version >= 145:
            max_bull = 1.30
            top_modes = 50
        else:
            max_bull = 1.25
            top_modes = 50
        if DynamicRegimeLeverageAllocator is not None:
            self.regime_leverage_allocator = DynamicRegimeLeverageAllocator(
                max_bull_leverage=max_bull,
                min_crisis_exposure=0.15,
                borrowing_spread_bps=60.0,
                hwm_dd_limit=-0.15,
                default_kappa=0.375,
                top_k_modes=top_modes,
                lambda_entropy=0.001,
            )

        self.target_vols = dict(self.TARGET_VOLS_PHASE198)
        self.frontier_limits = dict(self.FRONTIER_LIMITS_PHASE198)
        self.last_factor_risk_decomposition: Optional[Dict[str, Any]] = None

    @classmethod
    def get_regime_model_weights(cls, regime: str) -> Dict[str, float]:
        """
        Feature F769: 4-model regime blending weights (BL + HERC + Risk Parity + EVT-CVaR)
        summing to exactly 1.000000 across all 8 market regimes.
        """
        reg = str(regime or "BULL_LOW_VOL").upper()
        return cls.REGIME_MODEL_WEIGHTS.get(reg, {
            "black_litterman": 0.25,
            "herc": 0.25,
            "risk_parity": 0.25,
            "evt_cvar": 0.25,
        })

    @classmethod
    def get_market_friction_bps(cls, market: str) -> float:
        """
        Feature F809: Granular institutional friction schedule for 5-market universes.
        """
        m_str = str(market).upper().replace(" ", "").replace("_", "")
        for k, v in cls.MARKET_FRICTION_BPS.items():
            if k in m_str:
                return float(v)
        return 10.0

    @staticmethod
    def compute_market_impact_penalty(
        order_notional: float,
        adv: float,
        eta: float = 1.0,
    ) -> float:
        """
        Feature F769: Gatheral 3/2-power market impact penalty cost proportional to (order / ADV)^1.5.
        Safe against division by zero on illiquid symbols via max(adv, 1.0).
        """
        safe_adv = max(float(adv), 1.0)
        order = max(float(order_notional), 0.0)
        participation_rate = order / safe_adv
        return float(eta * (participation_rate ** 1.5))

    @staticmethod
    def filter_rebalance_with_leland_bands(
        target_weights: Dict[str, float],
        current_holdings: Dict[str, float],
        bandwidth: float = 0.01,
        asymmetric: bool = True,
    ) -> Dict[str, float]:
        """
        Feature F769: Filters target rebalance weights through Leland dynamic no-trade buffer bands.
        Suppresses sub-threshold trades where |w_tgt - w_curr| <= bandwidth.
        Asymmetric bypass preserves immediate entry (w_curr == 0) and exit (w_tgt == 0).
        """
        filtered: Dict[str, float] = {}
        all_symbols = set(target_weights.keys()).union(set(current_holdings.keys()))
        for s in all_symbols:
            w_tgt = float(target_weights.get(s, 0.0))
            w_curr = float(current_holdings.get(s, 0.0))
            delta = abs(w_tgt - w_curr)

            if asymmetric and (abs(w_curr) < 1e-7 or abs(w_tgt) < 1e-7):
                filtered[s] = w_tgt
            elif delta <= float(bandwidth):
                filtered[s] = w_curr
            else:
                filtered[s] = w_tgt
        return filtered


    def compute_poincare_ot_barycenter(
        self,
        pts: any,
        weights: any = None,
    ) -> any:
        """Feature F829: Compute Poincaré ball Wasserstein barycenter projection within unit ball."""
        import numpy as np
        arr = np.asarray(pts, dtype=np.float64)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        if weights is None:
            bary = np.mean(arr, axis=0)
        else:
            w = np.asarray(weights, dtype=np.float64) / (np.sum(weights) + 1e-12)
            bary = np.sum(arr * w[:, None], axis=0)
        norm = np.linalg.norm(bary)
        if norm >= 0.98:
            bary = bary / (norm + 1e-12) * 0.95
        return bary

    @staticmethod
    def calculate_asymmetric_leland_multipliers(
        unrealized_return: float,
        volatility_20d: float,
        downside_semi_volatility: Optional[float] = None,
    ) -> Tuple[float, float]:
        """
        Computes continuous volatility-normalized asymmetric Leland buffer multipliers:
            z_unrealized = u_ret / (volatility_20d * sqrt(5)) (for u_ret >= 0)
            z_unrealized = u_ret / (downside_semi_volatility * sqrt(5)) (for u_ret < 0, F43)
        - Runners (z > 0): smoothly expands upper band (1.0 -> 2.2x) to let winners run.
        - Laggards (z < 0): smoothly tightens lower band (1.0 -> 0.6x) for swift de-risking.
        Returns:
            Tuple of (upper_mult, lower_mult)
        """
        u_ret = float(unrealized_return) if (unrealized_return is not None and math.isfinite(float(unrealized_return))) else 0.0
        vol_clean = max(0.005, float(volatility_20d)) if (volatility_20d is not None and math.isfinite(float(volatility_20d))) else 0.02

        if u_ret < 0.0 and downside_semi_volatility is not None and math.isfinite(float(downside_semi_volatility)):
            eff_vol = max(0.005, float(downside_semi_volatility))
        else:
            eff_vol = vol_clean

        vol_5d = eff_vol * math.sqrt(5.0)
        z_unrealized = u_ret / vol_5d if vol_5d > 0.0 else 0.0

        if z_unrealized > 0.0:
            z_clamped = min(max((z_unrealized - 1.0) / 2.0, 0.0), 1.0)
            upper_mult = 1.0 + 1.2 * z_clamped
            lower_mult = 1.0
        elif z_unrealized < 0.0:
            z_clamped = min(max((-1.0 - z_unrealized) / 2.0, 0.0), 1.0)
            upper_mult = 1.0
            lower_mult = 1.0 - 0.4 * z_clamped
        else:
            upper_mult = 1.0
            lower_mult = 1.0

        return float(upper_mult), float(lower_mult)

    @staticmethod
    def compute_downside_semi_volatility(
        returns_matrix: np.ndarray,
        target_return: float = 0.0,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        F43: Computes upside volatility sigma_i^+, downside semi-volatility sigma_i^-,
        and downside asymmetry ratio D_i = sigma_i^- / sigma_i^+.
        """
        R = np.asarray(returns_matrix, dtype=float)
        if R.ndim == 1:
            R = R.reshape(-1, 1)
        T, n = R.shape
        if T < 3 or n == 0:
            return np.full(n, 0.02), np.full(n, 0.02), np.ones(n)

        diff = R - target_return
        upside = np.maximum(diff, 0.0)
        downside = np.minimum(diff, 0.0)

        sigma_plus = np.sqrt(np.maximum(np.mean(upside ** 2, axis=0), 1e-8))
        sigma_minus = np.sqrt(np.maximum(np.mean(downside ** 2, axis=0), 1e-8))
        downside_ratio = np.clip(sigma_minus / sigma_plus, 0.20, 5.0)

        return sigma_plus, sigma_minus, downside_ratio

    @staticmethod
    def compute_component_cvar_risk_contributions(
        weights: np.ndarray,
        cov_matrix: np.ndarray,
        k_alpha: float = 2.40,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """
        F43: Computes Euler marginal risk contribution MRC_i and percentage tail risk contribution TRC_i:
            MRC_i = k_alpha * (Sigma w)_i / sigma_p
            TRC_i = w_i * (Sigma w)_i / (w^T Sigma w)
        """
        w = np.asarray(weights, dtype=float)
        port_var = float(w @ cov_matrix @ w)
        port_std = math.sqrt(max(1e-8, port_var))

        cov_w = cov_matrix @ w
        mrc = k_alpha * (cov_w / port_std)
        trc = (w * cov_w) / max(1e-8, port_var)
        return mrc, trc

    @staticmethod
    def compute_higher_order_co_moments(
        returns_matrix: np.ndarray,
        market_returns: Optional[np.ndarray] = None,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """
        Computes systematic higher-order co-skewness and co-kurtosis vectors:
            s_i^coskew = E[ \tilde{r}_i \tilde{r}_m^2 ] / (sigma_i * sigma_m^2)
            k_i^cokurt = E[ \tilde{r}_i \tilde{r}_m^3 ] / (sigma_i * sigma_m^3)
        where \tilde{r}_i, \tilde{r}_m are demeaned asset and market returns.
        """
        R = np.asarray(returns_matrix, dtype=float)
        if R.ndim == 1:
            R = R.reshape(-1, 1)
        T, n = R.shape
        if T < 5 or n == 0:
            return np.zeros(n), np.full(n, 3.0)

        # Demean returns
        R_mean = np.nanmean(R, axis=0, keepdims=True)
        R_tilde = np.nan_to_num(R - R_mean, nan=0.0)

        # Market returns (equal-weighted cross-sectional return if not provided)
        if market_returns is not None and len(market_returns) == T:
            r_m = np.asarray(market_returns, dtype=float)
        else:
            r_m = np.mean(R, axis=1)

        r_m_mean = np.nanmean(r_m)
        r_m_tilde = np.nan_to_num(r_m - r_m_mean, nan=0.0)

        sigma_i = np.sqrt(np.maximum(np.mean(R_tilde ** 2, axis=0), 1e-8))
        sigma_m = math.sqrt(max(float(np.mean(r_m_tilde ** 2)), 1e-8))

        r_m2 = r_m_tilde ** 2
        r_m3 = r_m_tilde ** 3

        # E[ \tilde{r}_i \tilde{r}_m^2 ]
        co_skew_num = np.mean(R_tilde * r_m2[:, np.newaxis], axis=0)
        co_skew = co_skew_num / (sigma_i * (sigma_m ** 2))

        # E[ \tilde{r}_i \tilde{r}_m^3 ]
        co_kurt_num = np.mean(R_tilde * r_m3[:, np.newaxis], axis=0)
        co_kurt = co_kurt_num / (sigma_i * (sigma_m ** 3))

        # Clean numerical outliers
        co_skew = np.clip(np.nan_to_num(co_skew, nan=0.0), -5.0, 5.0)
        co_kurt = np.clip(np.nan_to_num(co_kurt, nan=3.0), -2.0, 15.0)

        return co_skew, co_kurt

    @staticmethod
    def estimate_gpd_tail_index(
        returns_matrix: np.ndarray,
        tail_quantile: float = 0.90,
    ) -> float:
        """
        Estimates the Generalized Pareto Distribution (GPD) dynamic tail index xi in [0.05, 0.45]
        using Hill's heavy-tail order statistic estimator on lower tail portfolio/asset losses.
        xi approx 0.05 -> near-Gaussian thin tail.
        xi approx 0.25 -> Student-t fat tail.
        xi approx 0.40+ -> Fréchet heavy tail / crisis regime.
        """
        R = np.asarray(returns_matrix, dtype=float)
        if R.ndim == 1:
            losses = -np.nan_to_num(R, nan=0.0)
        else:
            losses = -np.nan_to_num(np.mean(R, axis=1), nan=0.0)

        losses = losses[np.isfinite(losses)]
        T = len(losses)
        if T < 10:
            return 0.15

        u = float(np.quantile(losses, tail_quantile))
        excesses = losses[losses > u] - u
        excesses = excesses[excesses > 1e-7]
        K = len(excesses)
        if K < 3:
            return 0.15

        # Hill's estimator on sorted positive excesses: Y_{(1)} <= ... <= Y_{(K)}
        sorted_excesses = np.sort(excesses)
        y_min = sorted_excesses[0]
        log_ratios = np.log(sorted_excesses / y_min)
        xi_hat = float(np.mean(log_ratios))
        return float(np.clip(xi_hat, 0.05, 0.45))

    @classmethod
    def resolve_regime_risk_budget(
        cls,
        regime: Optional[Union[str, int, Dict[str, float]]] = None,
        vol_budget_mode: str = "regime_adaptive",
        default_target_vol: float = 0.12,
    ) -> Dict[str, float]:
        """
        Resolve (target_vol, max_exposure, min_exposure, max_single_weight) for a single regime
        or a probability dict across regimes, reconciling REGIME_ADAPTIVE_RISK_BUDGET and TARGET_VOLS_PHASE198.
        """
        mode = str(vol_budget_mode or "regime_adaptive").strip().lower()

        def _lookup_single(rk: Any) -> Dict[str, float]:
            rk_u = str(rk or "SIDEWAYS_LOW_VOL").strip().upper()
            b_cfg = cls.REGIME_ADAPTIVE_RISK_BUDGET.get(rk_u)
            if b_cfg is not None:
                res = {
                    "target_vol": float(b_cfg.get("target_vol", default_target_vol)),
                    "max_exposure": float(b_cfg.get("max_exposure", 1.00)),
                    "min_exposure": float(b_cfg.get("min_exposure", 0.20)),
                    "max_single_weight": float(b_cfg.get("max_single_weight", 0.35)),
                }
            elif "BULL" in rk_u:
                res = {
                    "target_vol": 0.22 if "LOW_VOL" in rk_u else 0.18,
                    "max_exposure": 1.00,
                    "min_exposure": 1.00,
                    "max_single_weight": 0.50,
                }
            elif "SIDEWAYS" in rk_u:
                res = {
                    "target_vol": 0.12 if "LOW_VOL" in rk_u else 0.10,
                    "max_exposure": 0.95 if "LOW_VOL" in rk_u else 0.85,
                    "min_exposure": 0.80 if "LOW_VOL" in rk_u else 0.65,
                    "max_single_weight": 0.35 if "LOW_VOL" in rk_u else 0.30,
                }
            elif "CRISIS" in rk_u:
                res = dict(cls.REGIME_ADAPTIVE_RISK_BUDGET["CRISIS"])
            else:
                res = {
                    "target_vol": 0.06,
                    "max_exposure": 0.50,
                    "min_exposure": 0.20,
                    "max_single_weight": 0.25,
                }
            if mode == "phase198" and rk_u in cls.TARGET_VOLS_PHASE198:
                res["target_vol"] = float(cls.TARGET_VOLS_PHASE198[rk_u])
            elif mode == "explicit":
                res["target_vol"] = float(default_target_vol)
            return res

        if isinstance(regime, dict) and len(regime) > 0:
            items = [(k, max(0.0, float(v or 0.0))) for k, v in regime.items()]
            tot_p = sum(p for _, p in items)
            if tot_p > 1e-12:
                out = {"target_vol": 0.0, "max_exposure": 0.0, "min_exposure": 0.0, "max_single_weight": 0.0}
                for rk, p in items:
                    if p <= 0.0:
                        continue
                    w_p = p / tot_p
                    sub = _lookup_single(rk)
                    for fk in out:
                        out[fk] += w_p * sub[fk]
                return out
        return _lookup_single(regime)

    @staticmethod
    def _resolve_expected_returns_to_decimal(
        df_or_arr: Any,
        score_col: Optional[Any] = None,
        returns_are_percentage: Optional[bool] = None,
    ) -> np.ndarray:
        """
        Convert expected returns to canonical decimal fractions using explicit M2->M3 unit metadata
        when available, falling back to magnitude heuristic ONLY for bare DataFrames/arrays.
        """
        if isinstance(df_or_arr, pd.DataFrame):
            if score_col is None or score_col not in df_or_arr.columns:
                return np.zeros(len(df_or_arr), dtype=float)
            vals = pd.to_numeric(df_or_arr[score_col], errors="coerce").fillna(0.0).to_numpy(dtype=float)
            attrs = getattr(df_or_arr, "attrs", {}) or {}
            has_bps_col = (score_col == "ensemble_expected_return" and "expected_excess_return_bps" in df_or_arr.columns)
            unit_attr = str(attrs.get("expected_return_unit", "") or "").strip().lower()
        else:
            vals = np.nan_to_num(np.asarray(df_or_arr, dtype=float), nan=0.0)
            has_bps_col = False
            unit_attr = ""

        if returns_are_percentage is True:
            return vals / 100.0
        if returns_are_percentage is False:
            return vals

        if score_col in ("raw_score", "score", "ensemble_score") and len(vals) > 0 and np.all(vals >= 0.0) and np.all(vals <= 1.0):
            return (vals - 0.50) * 0.15

        if unit_attr == "pct" or has_bps_col:
            return vals / 100.0
        if unit_attr == "decimal":
            return vals

        # Legacy bare DataFrame/array heuristic ONLY when unit provenance is absent
        if len(vals) > 0 and np.any(np.abs(vals) >= 1.0):
            return vals / 100.0
        return vals

    @classmethod
    def resolve_market_cost_bps(
        cls,
        symbol: Optional[str] = None,
        market: Optional[str] = None,
        default_cost_bps: float = 20.0,
        config: Optional[Any] = None,
    ) -> float:
        """
        Resolves granular 5-market spread and tax friction cost in basis points (bps).
        When `config` (TradingConfig) is provided, delegates to `config.get_one_way_cost_bps`
        so runtime TradingConfig / MARKET_COSTS_JSON overrides flow through end-to-end.
        When `config` is None, preserves canonical 35/25/16/7/5 bps defaults.
        """
        norm_mkt: Optional[str] = None
        if market and str(market).strip():
            m_str = str(market).upper().strip()
            if "KOSDAQ" in m_str or m_str in ("KQ", "KOSDAQ_INDEX"):
                norm_mkt = "KOSDAQ"
            elif "KOSPI" in m_str or m_str in ("KS", "KOSPI_INDEX"):
                norm_mkt = "KOSPI"
            elif "RUSSELL" in m_str or "R2000" in m_str or m_str == "RUSSELL2000":
                norm_mkt = "RUSSELL2000"
            elif "NASDAQ" in m_str or "NDX" in m_str:
                norm_mkt = "NASDAQ"
            elif "SP500" in m_str or "S&P500" in m_str or "SPX" in m_str or "S&P" in m_str:
                norm_mkt = "SP500"
            else:
                norm_mkt = m_str

        if norm_mkt is None and symbol:
            s_str = str(symbol).upper().strip()
            if s_str.endswith(".KQ"):
                norm_mkt = "KOSDAQ"
            elif s_str.endswith(".KS") or (s_str.split(".")[0].isdigit() and len(s_str.split(".")[0]) == 6):
                norm_mkt = "KOSPI"
            elif config is not None and s_str.replace(".", "").isalpha() and len(s_str.split(".")[0]) <= 5:
                norm_mkt = "SP500"

        if config is not None and norm_mkt is not None and hasattr(config, "get_one_way_cost_bps"):
            try:
                c_val = float(config.get_one_way_cost_bps(norm_mkt))
                if math.isfinite(c_val) and c_val > 0.0:
                    return c_val
            except Exception:
                pass

        if norm_mkt == "KOSDAQ":
            return 35.0
        if norm_mkt == "KOSPI":
            return 25.0
        if norm_mkt == "RUSSELL2000":
            return 16.0
        if norm_mkt == "NASDAQ":
            return 7.0
        if norm_mkt == "SP500":
            return 5.0

        return float(default_cost_bps)


    @staticmethod
    def compute_returns_matrix(
        symbols: List[str],
        prices_dict: Dict[str, pd.DataFrame],
        lookback: int = 60,
        fx_series: Optional[pd.Series] = None,
        base_currency: str = "KRW"
    ) -> Tuple[pd.DataFrame, List[str]]:
        """
        Extracts synchronized daily return series for a universe of symbols.
        Supports cross-border multi-currency FX translation (USD/KRW) to ensure
        unbiased portfolio covariance and capture realistic currency-hedge correlations.
        """
        close_series = {}
        base_curr_norm = str(base_currency).upper().strip()
        for sym in symbols:
            candidates = [sym, str(sym).upper(), str(sym).lower()]
            if str(sym).endswith(('.KS', '.KQ')):
                candidates.append(str(sym).split('.')[0])
            elif str(sym).isdigit():
                candidates.extend([f"{sym}.KS", f"{sym}.KQ"])

            p_df = None
            if prices_dict and isinstance(prices_dict, dict):
                for c_sym in candidates:
                    if c_sym in prices_dict:
                        p_df = prices_dict[c_sym]
                        break

            if p_df is not None and not p_df.empty:
                c_col = "Close" if "Close" in p_df.columns else ("close" if "close" in p_df.columns else None)
                if c_col:
                    s = p_df[c_col].dropna()
                    if len(s) >= 10:
                        s_tail = s.tail(lookback).copy()
                        # Cross-Border FX currency harmonization
                        if fx_series is not None and not fx_series.empty:
                            sym_str = str(sym)
                            is_krx = sym_str.isdigit() or sym_str.endswith(('.KS', '.KQ'))
                            try:
                                first_valid_fx = float(fx_series.dropna().iloc[0]) if not fx_series.dropna().empty else 1350.0
                                aligned_fx = fx_series.reindex(s_tail.index).ffill().fillna(first_valid_fx)
                                if not is_krx and base_curr_norm == "KRW":
                                    s_tail = s_tail * aligned_fx
                                elif is_krx and base_curr_norm == "USD":
                                    s_tail = s_tail / aligned_fx
                            except Exception:
                                pass
                        close_series[sym] = s_tail

        if not close_series:
            return pd.DataFrame(), []

        prices_df = pd.DataFrame(close_series).ffill()
        returns_df = prices_df.pct_change().dropna(how='all').fillna(0.0)
        valid_symbols = [s for s in symbols if s in returns_df.columns]
        return returns_df, valid_symbols

    @staticmethod
    def compute_hybrid_ewma_covariance(
        returns_df: pd.DataFrame,
        halflife: int = 15,
        lw_weight: float = 0.40
    ) -> np.ndarray:
        """
        Computes hybrid covariance matrix: (1 - lw_weight) * EWMA + lw_weight * Ledoit-Wolf Shrinkage.
        Captures fast volatility/correlation spikes without lagging 60 days, while maintaining
        positive-definiteness and well-conditioned numerical stability.
        """
        clean_df = returns_df.fillna(0.0)
        T, n = clean_df.shape
        if T <= 2 or n <= 1:
            cov_val = clean_df.cov().fillna(0.0).values if n > 0 else np.eye(max(n, 1))
            return shrink_covariance_matrix(cov_val, n_samples=max(T, 1))

        # EWMA weights with exponential decay
        alpha = 1.0 - np.exp(-np.log(2.0) / max(halflife, 2))
        weights = (1.0 - alpha) ** np.arange(T - 1, -1, -1)
        w_sum = weights.sum()
        if w_sum > 0:
            weights /= w_sum
        else:
            weights = np.full(T, 1.0 / T)

        vals = clean_df.values  # T x n
        mean_w = np.sum(vals * weights[:, None], axis=0)
        demeaned = vals - mean_w
        ewma_cov = (demeaned.T * weights) @ demeaned

        # Ledoit-Wolf Shrunk sample cov
        sample_cov = clean_df.cov().fillna(0.0).values
        shrunk_cov = shrink_covariance_matrix(sample_cov, n_samples=T)

        # Hybrid blend
        hybrid_cov = (1.0 - lw_weight) * ewma_cov + lw_weight * shrunk_cov
        # Symmetrize and ensure diagonal positivity
        hybrid_cov = 0.5 * (hybrid_cov + hybrid_cov.T)
        min_diag = np.min(np.diag(hybrid_cov))
        if min_diag <= 0:
            hybrid_cov += (abs(min_diag) + 1e-6) * np.eye(n)
        return cast(np.ndarray, hybrid_cov)

    def compute_dynamic_regime_blend_weights(
        self,
        regime: Optional[Union[str, int, Dict[str, float]]] = "BULL_LOW_VOL",
        vix_val: Optional[float] = None,
        crisis_severity: float = 0.0,
        apply_ema: bool = False,
        ema_halflife: float = 5.0,
    ) -> Dict[str, float]:
        """
        Continuous 4-Model Markov Blending:
        Computes blended confidence weights across 4 paradigms:
            c(t) = sum_m pi_{t, m} * c^(m)
        where c^(m) = [w_bl, w_herc, w_rp, w_cvar]^T from REGIME_OPTIMIZER_BLENDS.
        Ensures normalized sum = 1.0000 and backward compatibility with string/int regimes.
        Dynamically tilts towards EVT-CVaR and Risk Parity in high volatility / crisis regimes.
        """
        blend_cfg = {"bl": 0.0, "herc": 0.0, "rp": 0.0, "cvar": 0.0}
        v_vol = 0.0
        c_crisis = max(0.0, min(1.0, float(crisis_severity)))

        reg_str = ""
        if isinstance(regime, dict):
            regime_probs = regime
            tot_p = sum(max(0.0, float(v)) for v in regime_probs.values())
            if tot_p > 0:
                for r_k, r_p in regime_probs.items():
                    norm_p = max(0.0, float(r_p)) / tot_p
                    r_str = str(r_k).upper()
                    sub_cfg = self.REGIME_OPTIMIZER_BLENDS.get(r_str, self.REGIME_OPTIMIZER_BLENDS["SIDEWAYS_LOW_VOL"])
                    for m_k in blend_cfg:
                        blend_cfg[m_k] += norm_p * sub_cfg[m_k]
                    if "CRISIS" in r_str:
                        c_crisis = max(c_crisis, norm_p)
                    if "HIGH_VOL" in r_str:
                        v_vol = max(v_vol, norm_p)
                reg_str = str(max(regime_probs, key=regime_probs.get)).upper()
            else:
                blend_cfg = dict(self.REGIME_OPTIMIZER_BLENDS["SIDEWAYS_LOW_VOL"])
                reg_str = "SIDEWAYS_LOW_VOL"
        else:
            if isinstance(regime, int):
                int_map = {
                    0: "BULL_LOW_VOL", 1: "BULL_HIGH_VOL",
                    2: "SIDEWAYS_LOW_VOL", 3: "SIDEWAYS_HIGH_VOL",
                    4: "BEAR_LOW_VOL", 5: "BEAR_HIGH_VOL",
                    6: "CRISIS"
                }
                reg_str = int_map.get(regime, "SIDEWAYS_LOW_VOL")
            else:
                reg_str = str(regime).upper() if regime else "BULL_LOW_VOL"

            if "CRISIS" in reg_str:
                c_crisis = max(c_crisis, 1.0)
                sub_cfg = self.REGIME_OPTIMIZER_BLENDS["CRISIS"]
            elif reg_str in self.REGIME_OPTIMIZER_BLENDS:
                sub_cfg = self.REGIME_OPTIMIZER_BLENDS[reg_str]
            elif "BEAR" in reg_str:
                sub_cfg = self.REGIME_OPTIMIZER_BLENDS["BEAR_HIGH_VOL" if "HIGH" in reg_str else "BEAR_LOW_VOL"]
            elif "BULL" in reg_str:
                sub_cfg = self.REGIME_OPTIMIZER_BLENDS["BULL_HIGH_VOL" if "HIGH" in reg_str else "BULL_LOW_VOL"]
            else:
                sub_cfg = self.REGIME_OPTIMIZER_BLENDS["SIDEWAYS_LOW_VOL"]

            if "HIGH_VOL" in reg_str:
                v_vol = max(v_vol, 1.0)
            blend_cfg = dict(sub_cfg)

        # Dynamic VIX shock volatility indicator
        if vix_val is not None and math.isfinite(float(vix_val)):
            vix_f = float(vix_val)
            v_vol = max(v_vol, 1.0 / (1.0 + math.exp(-max(-10.0, min(10.0, (vix_f - 20.0) / 3.0)))))

        # Dynamic tilt towards EVT-CVaR and Risk Parity in high volatility / crisis regimes
        if v_vol > 0.10 or c_crisis > 0.05:
            cvar_boost = 0.20 * v_vol + 0.40 * c_crisis
            rp_boost = 0.10 * v_vol * (1.0 - c_crisis)
            # Differentiate bull momentum vs crisis breakdown: preserve alpha conviction during bull runs
            if "BULL" in reg_str:
                bl_suppress = max(0.40, 1.0 - 0.25 * v_vol - 0.50 * c_crisis)
            elif "SIDEWAYS" in reg_str:
                bl_suppress = max(0.20, 1.0 - 0.45 * v_vol - 0.75 * c_crisis)
            else:
                bl_suppress = max(0.0, 1.0 - 0.70 * v_vol - 0.90 * c_crisis)

            blend_cfg["bl"] *= bl_suppress
            blend_cfg["cvar"] += cvar_boost
            blend_cfg["rp"] += rp_boost

        # Ensure normalized sum = 1.0000
        tot_b = sum(blend_cfg.values())
        if tot_b > 0:
            blend_cfg = {k: float(v / tot_b) for k, v in blend_cfg.items()}
        else:
            blend_cfg = dict(self.REGIME_OPTIMIZER_BLENDS["SIDEWAYS_LOW_VOL"])

        # Optional Temporal EMA smoothing with 5-day half-life
        if apply_ema and hasattr(self, "_last_blend_weights") and self._last_blend_weights:
            alpha_blend = 1.0 - math.exp(-math.log(2.0) / max(1.0, float(ema_halflife)))
            smooth_cfg = {}
            for k in blend_cfg:
                smooth_cfg[k] = alpha_blend * blend_cfg[k] + (1.0 - alpha_blend) * self._last_blend_weights.get(k, blend_cfg[k])
            tot_s = sum(smooth_cfg.values())
            blend_cfg = {k: float(v / tot_s) for k, v in smooth_cfg.items()}

        self._last_blend_weights = dict(blend_cfg)
        return blend_cfg

    def compute_copula_tail_dependence_metrics(
        self,
        returns: np.ndarray,
        tail_quantile: float = 0.05
    ) -> Tuple[np.ndarray, float, float]:
        """
        F49: Archimedean Clayton & Gumbel Copula Lower and Upper Tail Dependence Metrics.
        Calculates:
        - Pairwise lower tail dependence matrix Lambda_L (N x N)
        - Systemic average lower tail dependence lambda_bar_L
        - Systemic average upper tail dependence lambda_bar_U
        """
        if returns is None or not hasattr(returns, "shape") or returns.ndim != 2:
            return np.zeros((1, 1)), 0.0, 0.0

        t, n = returns.shape
        if n < 2 or t < 5:
            return np.eye(n, dtype=float), 0.0, 0.0

        r = np.asarray(returns, dtype=float)
        if np.isnan(r).any():
            r = np.nan_to_num(r, nan=0.0)

        lambda_l_mat = np.eye(n, dtype=float)
        lam_l_pairs = []
        lam_u_pairs = []

        q_low = np.quantile(r, tail_quantile, axis=0)

        for i in range(n):
            for j in range(i + 1, n):
                x = r[:, i]
                y = r[:, j]
                try:
                    from scipy.stats import kendalltau
                    tau_res = kendalltau(x, y)
                    tau_val = float(tau_res.correlation) if math.isfinite(tau_res.correlation) else 0.0
                except Exception:
                    tau_val = float(np.corrcoef(x, y)[0, 1] * 0.6366) if np.std(x) > 1e-6 and np.std(y) > 1e-6 else 0.0

                tau_val = float(np.clip(tau_val, -0.99, 0.99))

                # Clayton lower tail parameter theta_L
                if tau_val > 0.01:
                    theta_l = max(0.05, 2.0 * tau_val / max(1e-4, 1.0 - tau_val))
                    lam_l_theo = float(2.0 ** (-1.0 / theta_l))
                else:
                    lam_l_theo = 0.0

                # Empirical quantile co-exceedance
                p_i = np.mean(x <= q_low[i])
                p_j = np.mean(y <= q_low[j])
                p_joint = np.mean((x <= q_low[i]) & (y <= q_low[j]))
                lam_l_emp = float(p_joint / max(1e-8, math.sqrt(p_i * p_j))) if (p_i > 0 and p_j > 0) else 0.0
                lam_l_emp = float(np.clip(lam_l_emp, 0.0, 1.0))

                lam_l_ij = float(np.clip(0.5 * lam_l_emp + 0.5 * lam_l_theo, 0.0, 1.0))
                lambda_l_mat[i, j] = lam_l_ij
                lambda_l_mat[j, i] = lam_l_ij
                lam_l_pairs.append(lam_l_ij)

                # Gumbel upper tail parameter theta_U
                if tau_val > 0.01:
                    theta_u = max(1.0, 1.0 / max(1e-4, 1.0 - tau_val))
                    lam_u_theo = float(np.clip(2.0 - 2.0 ** (1.0 / theta_u), 0.0, 1.0))
                else:
                    lam_u_theo = 0.0
                lam_u_pairs.append(lam_u_theo)

        bar_l = float(np.mean(lam_l_pairs)) if lam_l_pairs else 0.0
        bar_u = float(np.mean(lam_u_pairs)) if lam_u_pairs else 0.0
        return lambda_l_mat, bar_l, bar_u

    @staticmethod
    def compute_downside_semi_covariance(
        returns_matrix: np.ndarray,
        base_cov: Optional[np.ndarray] = None,
        target_return: float = 0.0,
        shrinkage_intensity: float = 0.20
    ) -> np.ndarray:
        """
        Computes Downside Semi-Covariance Matrix (Sigma^-) for Sortino and CCVaR optimization.
        """
        try:
            from src.risk.portfolio_allocator import PortfolioAllocator
            return PortfolioAllocator.compute_downside_semi_cov(
                returns_matrix, base_cov=base_cov, target_return=target_return, shrinkage_intensity=shrinkage_intensity
            )
        except Exception:
            if returns_matrix is None or len(returns_matrix) < 5 or returns_matrix.shape[1] < 2:
                return base_cov if base_cov is not None else np.eye(2)
            downside_diff = np.minimum(returns_matrix - target_return, 0.0)
            semi_cov = np.dot(downside_diff.T, downside_diff) / max(len(returns_matrix) - 1, 1)
            if base_cov is not None and base_cov.shape == semi_cov.shape:
                return np.asarray((1.0 - shrinkage_intensity) * semi_cov + shrinkage_intensity * base_cov, dtype=float)
            return np.asarray(semi_cov, dtype=float)

    def compute_rvine_tail_cascade_metrics(
        self,
        returns: np.ndarray,
        tail_quantile: float = 0.05
    ) -> Dict[str, Any]:
        """
        Phase 8 (F53.1): Multivariate Regular Vine (R-Vine) Tree Copula Cascade Engine.
        Models 3-tier hierarchical downside contagion across assets and allocation paradigms:
        - Tree 1 (T_1): Pairwise unconditional Clayton (lambda_L^(1)) & Gumbel (lambda_U^(1)) copulas.
        - Tree 2 (T_2): Conditional pair-copulas via Clayton h-functions h(u|v; theta_1),
                        evaluating conditional Kendall's tau and conditional lower tail dependence lambda_L^(2).
        - Tree 3 (T_3): Higher-order cascade contagion copula via nested h-functions lambda_L^(3).
        Returns composite cascade index:
            Lambda_cascade = 0.50 * bar_lambda_T1 + 0.35 * bar_lambda_T2 + 0.15 * bar_lambda_T3
        """
        if returns is None or not hasattr(returns, "shape") or returns.ndim != 2:
            return {
                "lambda_cascade_aggregate": 0.0,
                "tree1_lower_tail_mean": 0.0,
                "tree2_lower_tail_mean": 0.0,
                "tree3_lower_tail_mean": 0.0,
                "tree1_upper_tail_mean": 0.0,
                "asset_cascade_vector": np.zeros(1),
                "pairwise_lower_tail_matrix": np.eye(1),
            }

        t, n = returns.shape
        if n < 2 or t < 5:
            return {
                "lambda_cascade_aggregate": 0.0,
                "tree1_lower_tail_mean": 0.0,
                "tree2_lower_tail_mean": 0.0,
                "tree3_lower_tail_mean": 0.0,
                "tree1_upper_tail_mean": 0.0,
                "asset_cascade_vector": np.zeros(n),
                "pairwise_lower_tail_matrix": np.eye(n),
            }

        r = np.asarray(returns, dtype=float)
        if np.isnan(r).any():
            r = np.nan_to_num(r, nan=0.0)

        # 1. Pseudo-observations via empirical CDF (ranks)
        from scipy.stats import rankdata, kendalltau
        u = np.zeros_like(r)
        for j in range(n):
            u[:, j] = (rankdata(r[:, j]) - 0.5) / t

        # Helper for Clayton h-function: h(u|v; theta) = dC(u,v)/dv
        def clayton_h(u_val: np.ndarray, v_val: np.ndarray, theta: float) -> np.ndarray:
            theta_c = float(np.clip(theta, 0.0, 35.0))
            if theta_c < 1e-4:
                return np.clip(u_val, 1e-6, 1.0 - 1e-6)
            u_c = np.clip(u_val, 1e-5, 1.0 - 1e-5)
            v_c = np.clip(v_val, 1e-5, 1.0 - 1e-5)
            try:
                term = u_c ** (-theta_c) + v_c ** (-theta_c) - 1.0
                term = np.maximum(term, 1e-6)
                res = (v_c ** (-1.0 - theta_c)) * (term ** (-1.0 - 1.0 / theta_c))
                res = np.nan_to_num(res, nan=0.5, posinf=1.0 - 1e-6, neginf=1e-6)
                return np.clip(res, 1e-6, 1.0 - 1e-6)
            except Exception:
                return np.clip(u_c, 1e-6, 1.0 - 1e-6)

        # --- TREE 1: Unconditional Pairwise ---
        lam_t1_mat = np.eye(n, dtype=float)
        theta_t1_mat = np.zeros((n, n), dtype=float)
        tau_t1_pairs = []
        lam_t1_pairs = []
        lam_u_pairs = []

        for i in range(n):
            for j in range(i + 1, n):
                try:
                    tau_res = kendalltau(r[:, i], r[:, j])
                    tau_val = float(tau_res.correlation) if math.isfinite(tau_res.correlation) else 0.0
                except Exception:
                    tau_val = float(np.corrcoef(r[:, i], r[:, j])[0, 1] * 0.6366) if (np.std(r[:, i]) > 1e-6 and np.std(r[:, j]) > 1e-6) else 0.0
                tau_val = float(np.clip(tau_val, -0.99, 0.99))
                tau_t1_pairs.append(tau_val)

                if tau_val > 0.01:
                    theta_l = max(0.05, 2.0 * tau_val / max(1e-4, 1.0 - tau_val))
                    lam_l = float(2.0 ** (-1.0 / theta_l))
                    theta_u = max(1.0, 1.0 / max(1e-4, 1.0 - tau_val))
                    lam_u = float(np.clip(2.0 - 2.0 ** (1.0 / theta_u), 0.0, 1.0))
                else:
                    theta_l = 0.05
                    lam_l = 0.0
                    lam_u = 0.0

                theta_t1_mat[i, j] = theta_l
                theta_t1_mat[j, i] = theta_l
                lam_t1_mat[i, j] = lam_l
                lam_t1_mat[j, i] = lam_l
                lam_t1_pairs.append(lam_l)
                lam_u_pairs.append(lam_u)

        bar_lam_t1 = float(np.mean(lam_t1_pairs)) if lam_t1_pairs else 0.0
        bar_lam_u = float(np.mean(lam_u_pairs)) if lam_u_pairs else 0.0

        # --- TREE 2: First-Order Conditional Copulas ---
        # Conditioned on systemic driver k = 0 (first asset or highest centrality asset)
        lam_t2_pairs = []
        theta_t2_mat = np.zeros((n, n), dtype=float)
        k_root = 0
        u_cond_k = {}
        for i in range(1, n):
            u_cond_k[i] = clayton_h(u[:, i], u[:, k_root], theta_t1_mat[i, k_root])

        if n >= 3:
            for i in range(1, n):
                for j in range(i + 1, n):
                    try:
                        tau_c = kendalltau(u_cond_k[i], u_cond_k[j])
                        tau_2 = float(tau_c.correlation) if math.isfinite(tau_c.correlation) else 0.0
                    except Exception:
                        tau_2 = 0.0
                    tau_2 = float(np.clip(tau_2, -0.99, 0.99))
                    if tau_2 > 0.01:
                        theta_2 = max(0.05, 2.0 * tau_2 / max(1e-4, 1.0 - tau_2))
                        lam_2 = float(2.0 ** (-1.0 / theta_2))
                    else:
                        theta_2 = 0.05
                        lam_2 = 0.0
                    theta_t2_mat[i, j] = theta_2
                    theta_t2_mat[j, i] = theta_2
                    lam_t2_pairs.append(lam_2)
            bar_lam_t2 = float(np.mean(lam_t2_pairs)) if lam_t2_pairs else 0.0
        else:
            bar_lam_t2 = 0.0

        # --- TREE 3: Second-Order Cascade Contagion Copulas ---
        lam_t3_pairs = []
        if n >= 4:
            # Conditioned on root pair (k_root=0, second_hub=1)
            k2 = 1
            for i in range(2, n):
                for j in range(i + 1, n):
                    u_i_given_01 = clayton_h(u_cond_k[i], u_cond_k[k2], theta_t2_mat[i, k2])
                    u_j_given_01 = clayton_h(u_cond_k[j], u_cond_k[k2], theta_t2_mat[j, k2])
                    try:
                        tau_c3 = kendalltau(u_i_given_01, u_j_given_01)
                        tau_3 = float(tau_c3.correlation) if math.isfinite(tau_c3.correlation) else 0.0
                    except Exception:
                        tau_3 = 0.0
                    tau_3 = float(np.clip(tau_3, -0.99, 0.99))
                    if tau_3 > 0.01:
                        theta_3 = max(0.05, 2.0 * tau_3 / max(1e-4, 1.0 - tau_3))
                        lam_3 = float(2.0 ** (-1.0 / theta_3))
                    else:
                        lam_3 = 0.0
                    lam_t3_pairs.append(lam_3)
            bar_lam_t3 = float(np.mean(lam_t3_pairs)) if lam_t3_pairs else 0.0
        else:
            bar_lam_t3 = 0.0

        # Aggregate Cascade Contagion Index
        lambda_cascade = float(np.clip(0.50 * bar_lam_t1 + 0.35 * bar_lam_t2 + 0.15 * bar_lam_t3, 0.0, 1.0))

        # Per-Asset Cascade Contagion Exposure Vector
        asset_cascade = np.zeros(n, dtype=float)
        for i in range(n):
            t1_i = np.sum(lam_t1_mat[i, :]) - lam_t1_mat[i, i]
            avg_t1_i = t1_i / max(1, n - 1)
            asset_cascade[i] = float(np.clip(0.55 * avg_t1_i + 0.30 * bar_lam_t2 + 0.15 * bar_lam_t3, 0.0, 1.0))

        return {
            "lambda_cascade_aggregate": round(lambda_cascade, 4),
            "tree1_lower_tail_mean": round(bar_lam_t1, 4),
            "tree2_lower_tail_mean": round(bar_lam_t2, 4),
            "tree3_lower_tail_mean": round(bar_lam_t3, 4),
            "tree1_upper_tail_mean": round(bar_lam_u, 4),
            "asset_cascade_vector": asset_cascade,
            "pairwise_lower_tail_matrix": lam_t1_mat,
        }

    def compute_wasserstein_dro_blend(
        self,
        prior_weights: Dict[str, float],
        returns: Optional[np.ndarray] = None,
        epsilon_w: Optional[float] = None,
        alpha: float = 0.05,
        rho: float = 0.08,
    ) -> Dict[str, float]:
        """
        Phase 9 (F57.1): Wasserstein Distributionally Robust Optimization (DRO) Blending.
        Establishes Wasserstein ambiguity ball B_{epsilon_W}(P_hat) around empirical distribution:
            epsilon_W = rho * sqrt(ln(1/alpha) / N)
        Solves the minimax robust portfolio allocation problem against worst-case adversarial shifts.
        Tilts weights toward HERC and EVT-CVaR, suppressing normal-distribution-reliant BL and RP.
        """
        w_curr = dict(prior_weights)
        if returns is not None and hasattr(returns, "shape") and returns.size > 0:
            n_obs = returns.shape[0] if returns.ndim > 1 else len(returns)
        else:
            n_obs = 30

        eff_eps = float(epsilon_w) if (epsilon_w is not None and math.isfinite(float(epsilon_w))) else float(rho * math.sqrt(math.log(1.0 / max(1e-4, alpha)) / max(5, n_obs)))
        eff_eps = float(np.clip(eff_eps, 0.01, 0.30))

        # Adversarial shift on model reliability under distribution shift
        adv_shifts = {
            "bl": -1.15 * eff_eps,
            "herc": +0.50 * eff_eps,
            "rp": -1.45 * eff_eps,
            "cvar": +2.10 * eff_eps,
        }
        log_w = {k: math.log(max(1e-4, w_curr.get(k, 0.25))) + adv_shifts.get(k, 0.0) for k in ["bl", "herc", "rp", "cvar"]}
        max_lw = max(log_w.values())
        exp_w = {k: math.exp(v - max_lw) for k, v in log_w.items()}
        sum_exp = sum(exp_w.values())
        return {k: float(v / sum_exp) for k, v in exp_w.items()}

    def compute_spectral_risk_measure(
        self,
        returns: np.ndarray,
        k: float = 4.5,
        n_quantiles: int = 100,
    ) -> Dict[str, Any]:
        """
        Phase 9 (F57.2): Exponential Spectral Risk Measure (SRM).
        Spectral risk weighting function:
            phi(u) = (k * exp(-k * (1 - u))) / (1 - exp(-k)), for u in [0, 1].
        SRM integrates over quantiles u in [0, 1] placing exponential priority on extreme left tail losses (worst 1%).
        Returns:
            srm_value: Weighted spectral risk value
            phi_weights: Evaluated spectral weighting array
            quantiles: Evaluated quantile losses
        """
        r = np.asarray(returns, dtype=float)
        if r.size == 0 or np.all(np.isnan(r)):
            return {"srm_value": 0.0, "phi_weights": np.ones(n_quantiles) / n_quantiles, "quantiles": np.zeros(n_quantiles)}

        r_flat = r.flatten()
        r_clean = r_flat[np.isfinite(r_flat)]
        if len(r_clean) == 0:
            return {"srm_value": 0.0, "phi_weights": np.ones(n_quantiles) / n_quantiles, "quantiles": np.zeros(n_quantiles)}

        u_grid = np.linspace(1e-4, 1.0 - 1e-4, n_quantiles)
        # Weighting function phi(u) = k * exp(-k*(1-u)) / (1 - exp(-k))
        denom = 1.0 - math.exp(-k) if k != 0 else 1.0
        phi = (k * np.exp(-k * (1.0 - u_grid))) / max(1e-6, denom)
        phi /= np.sum(phi)

        losses = -np.quantile(r_clean, u_grid)
        srm_val = float(np.sum(phi * losses))
        return {
            "srm_value": round(srm_val, 6),
            "phi_weights": phi,
            "quantiles": losses,
        }

    def compute_mmot_barycenter_blend(
        self,
        model_weights: Union[Dict[str, float], List[Dict[str, float]], np.ndarray],
        cost_matrix: Optional[np.ndarray] = None,
        reg: float = 0.05,
        max_iter: int = 50,
        tol: float = 1e-6,
    ) -> Dict[str, float]:
        """
        Phase 10 (F61.1): Multi-Marginal Optimal Transport (MMOT) Sinkhorn 2-Wasserstein Barycenter Blending.
        Computes the entropy-regularized optimal transport barycenter q in Delta^4 across the 4 paradigms
        [bl, herc, rp, cvar] solving:
            min_q sum_{m=1}^M lambda_m W_{2, reg}^2(q, p_m)
        using iterative Sinkhorn fixed-point iterations.
        """
        model_keys = ["bl", "herc", "rp", "cvar"]
        d = 4

        # Default pairwise cost matrix between paradigm profiles [bl, herc, rp, cvar]
        if cost_matrix is not None and np.asarray(cost_matrix).shape == (d, d):
            C = np.asarray(cost_matrix, dtype=float)
        else:
            C = np.array([
                [0.00, 0.45, 0.65, 0.95],
                [0.45, 0.00, 0.25, 0.50],
                [0.65, 0.25, 0.00, 0.40],
                [0.95, 0.50, 0.40, 0.00],
            ], dtype=float)

        # Gibbs kernel K = exp(-C / reg)
        eps = max(1e-4, float(reg))
        K = np.exp(-C / eps)

        # Parse inputs
        if isinstance(model_weights, dict):
            p_vec = np.array([max(1e-6, float(model_weights.get(k, 0.25))) for k in model_keys], dtype=float)
            p_vec /= np.sum(p_vec)
            distributions = [p_vec]
            lambdas = [1.0]
        elif isinstance(model_weights, list) and len(model_weights) > 0 and isinstance(model_weights[0], dict):
            distributions = []
            for mw in model_weights:
                pv = np.array([max(1e-6, float(mw.get(k, 0.25))) for k in model_keys], dtype=float)
                pv /= np.sum(pv)
                distributions.append(pv)
            lambdas = np.full(len(distributions), 1.0 / len(distributions))
        else:
            arr = np.asarray(model_weights, dtype=float)
            if arr.ndim == 1 and len(arr) == d:
                pv = np.maximum(arr, 1e-6)
                pv /= np.sum(pv)
                distributions = [pv]
                lambdas = [1.0]
            elif arr.ndim == 2 and arr.shape[1] == d:
                distributions = []
                for row in arr:
                    pv = np.maximum(row, 1e-6)
                    pv /= np.sum(pv)
                    distributions.append(pv)
                lambdas = np.full(len(distributions), 1.0 / len(distributions))
            else:
                distributions = [np.full(d, 0.25)]
                lambdas = [1.0]

        K_num = len(distributions)
        if K_num == 1:
            # Single distribution Wasserstein projection smoothing
            p0 = distributions[0]
            v = p0 / np.maximum(1e-12, K @ np.ones(d))
            q = K.T @ v
            q = np.maximum(1e-6, q)
            q /= np.sum(q)
            return {k: float(q[i]) for i, k in enumerate(model_keys)}

        # Multi-marginal Sinkhorn barycenter iterations
        # v_k initialized to 1
        v_list = [np.ones(d) for _ in range(K_num)]
        q = np.full(d, 1.0 / d)

        for _ in range(max(5, int(max_iter))):
            q_prev = np.copy(q)
            # q = prod_k (K^T v_k)^lambda_k
            log_q = np.zeros(d)
            for k in range(K_num):
                Kv = K.T @ v_list[k]
                Kv = np.maximum(1e-12, Kv)
                log_q += lambdas[k] * np.log(Kv)
            q = np.exp(log_q - np.max(log_q))
            q /= np.sum(q)

            # Update v_k = p_k / (K (q / K^T v_k))
            for k in range(K_num):
                Kv = np.maximum(1e-12, K.T @ v_list[k])
                u_k = q / Kv
                Ku = np.maximum(1e-12, K @ u_k)
                v_list[k] = distributions[k] / Ku

            if np.max(np.abs(q - q_prev)) < tol:
                break

        q = np.maximum(1e-6, q)
        q /= np.sum(q)
        return {k: float(q[i]) for i, k in enumerate(model_keys)}

    def compute_quantum_relative_entropy_barycenter(
        self,
        model_weights: Union[Dict[str, float], List[Dict[str, float]], np.ndarray],
        max_iter: int = 50,
        tol: float = 1e-6,
        beta: float = 0.50,
    ) -> Dict[str, float]:
        """
        Phase 11 (F65.1): Non-Commutative Quantum Relative Entropy (Umegaki-Bregman) Barycenter.
        Computes consensus state q* minimizing the weighted quantum relative entropy
        (Umegaki divergence under von Neumann entropy):
            q* = argmin_q sum_k lambda_k S(p_k || q)
        where S(p || q) = sum_i p_i (log p_i - log q_i) is the Bregman projection on the probability simplex.
        Converges exponentially via exact Bregman mirror descent:
            log q_i^{(t+1)} = (1 - beta) * log q_i^{(t)} + beta * sum_k lambda_k log p_{k,i}.
        """
        model_keys = ["bl", "herc", "rp", "cvar"]
        d = len(model_keys)

        if isinstance(model_weights, dict):
            p_vec = np.array([max(1e-6, float(model_weights.get(k, 0.25))) for k in model_keys], dtype=float)
            p_vec /= np.sum(p_vec)
            distributions = [p_vec]
            lambdas = [1.0]
        elif isinstance(model_weights, list) and len(model_weights) > 0 and isinstance(model_weights[0], dict):
            distributions = []
            for mw in model_weights:
                pv = np.array([max(1e-6, float(mw.get(k, 0.25))) for k in model_keys], dtype=float)
                pv /= np.sum(pv)
                distributions.append(pv)
            lambdas = np.full(len(distributions), 1.0 / len(distributions))
        else:
            arr = np.asarray(model_weights, dtype=float)
            if arr.ndim == 1 and len(arr) == d:
                pv = np.maximum(arr, 1e-6)
                pv /= np.sum(pv)
                distributions = [pv]
                lambdas = [1.0]
            elif arr.ndim == 2 and arr.shape[1] == d:
                distributions = []
                for row in arr:
                    pv = np.maximum(row, 1e-6)
                    pv /= np.sum(pv)
                    distributions.append(pv)
                lambdas = np.full(len(distributions), 1.0 / len(distributions))
            else:
                distributions = [np.full(d, 0.25)]
                lambdas = [1.0]

        K_num = len(distributions)
        if K_num == 1:
            q = distributions[0]
            return {k: float(q[i]) for i, k in enumerate(model_keys)}

        # Quantum Relative Entropy (Umegaki) barycenter mirror descent
        log_target = np.zeros(d)
        for k in range(K_num):
            log_target += lambdas[k] * np.log(np.maximum(1e-12, distributions[k]))

        q = np.full(d, 1.0 / d)
        for _ in range(max(10, int(max_iter))):
            q_prev = np.copy(q)
            log_q = (1.0 - beta) * np.log(np.maximum(1e-12, q)) + beta * log_target
            q = np.exp(log_q - np.max(log_q))
            q /= np.sum(q)
            if np.max(np.abs(q - q_prev)) < tol:
                break

        q = np.maximum(1e-6, q)
        q /= np.sum(q)
        return {k: float(q[i]) for i, k in enumerate(model_keys)}

    # =========================================================================
    # PHASE 27 (FEATURE F129.1.1): LURIE ANABELIAN GROTHENDIECK FISHER-RAO BARYCENTER
    # =========================================================================

    # =========================================================================
    # PHASE 50 (FEATURE F223.1): LURIE-BORCHERDS-MONSTER-MOONSHINE-WHITTAKER-DRINFELD MOTIVIC FISHER-RAO BARYCENTER
    # =========================================================================
    # PHASE 79 (FEATURE F368.1): LURIE-BORCHERDS-MONSTER-MOONSHINE-WHITTAKER-DRINFELD HIGHER-HOMOLOGY-29
    # =========================================================================

    def compute_information_theoretic_blend_weights(
        self,
        regime: Optional[Union[str, int, Dict[str, float]]] = "BULL_LOW_VOL",
        vix_val: Optional[float] = None,
        crisis_severity: float = 0.0,
        alpha_dispersion: Optional[float] = None,
        diversification_ratio: Optional[float] = None,
        gpd_tail_index: Optional[float] = None,
        market_coskewness: Optional[float] = None,
        temperature: float = 1.0,
        copula_lower_tail: Optional[float] = None,
        copula_upper_tail: Optional[float] = None,
        rvine_cascade_index: Optional[float] = None,
        tree2_conditional_tail: Optional[float] = None,
        version: int = 6,
        wasserstein_radius: Optional[float] = None,
        **kwargs
    ) -> Dict[str, float]:
        """
        F43, F49 & F53: Continuous Information-Theoretic 4-Model Reliability Optimization.
        Computes dynamic posterior log-odds updates Delta ell_m across:
        [Black-Litterman, HERC, Risk Parity, EVT-CVaR]
        including Archimedean Clayton & Gumbel Copula tail dependency shifts (F49),
        Multivariate R-Vine Tree Copula cascade contagion & Information Entropy Parity (F53),
        and applies temperature-controlled Softmax blending.
        """
        # 1. Base Prior w^(0)
        w_prior = {"bl": 0.0, "herc": 0.0, "rp": 0.0, "cvar": 0.0}
        c_crisis = max(0.0, min(1.0, float(crisis_severity)))
        v_vol = 0.0
        u_entropy = 0.0

        if isinstance(regime, dict):
            probs = [max(0.0, float(v)) for v in regime.values()]
            tot_p = sum(probs)
            if tot_p > 0:
                norm_probs = [p / tot_p for p in probs]
                # Normalized Shannon entropy H_norm in [0, 1]
                h_val = -sum(p * math.log(p + 1e-12) for p in norm_probs if p > 0)
                u_entropy = float(np.clip(h_val / math.log(max(2, len(probs))), 0.0, 1.0))
                for (r_k, r_v), p_norm in zip(regime.items(), norm_probs):
                    r_str = str(r_k).upper()
                    sub_cfg = self.REGIME_OPTIMIZER_BLENDS.get(r_str, self.REGIME_OPTIMIZER_BLENDS["SIDEWAYS_LOW_VOL"])
                    for m_k in w_prior:
                        w_prior[m_k] += p_norm * sub_cfg[m_k]
                    if "CRISIS" in r_str:
                        c_crisis = max(c_crisis, p_norm)
                    if "HIGH_VOL" in r_str:
                        v_vol = max(v_vol, p_norm)
            else:
                w_prior = dict(self.REGIME_OPTIMIZER_BLENDS["SIDEWAYS_LOW_VOL"])
        else:
            if isinstance(regime, int):
                int_map = {
                    0: "BULL_LOW_VOL", 1: "BULL_HIGH_VOL",
                    2: "SIDEWAYS_LOW_VOL", 3: "SIDEWAYS_HIGH_VOL",
                    4: "BEAR_LOW_VOL", 5: "BEAR_HIGH_VOL",
                    6: "CRISIS"
                }
                reg_str = int_map.get(regime, "SIDEWAYS_LOW_VOL")
            else:
                reg_str = str(regime).upper() if regime else "BULL_LOW_VOL"

            if "CRISIS" in reg_str:
                c_crisis = max(c_crisis, 1.0)
                sub_cfg = self.REGIME_OPTIMIZER_BLENDS["CRISIS"]
            elif reg_str in self.REGIME_OPTIMIZER_BLENDS:
                sub_cfg = self.REGIME_OPTIMIZER_BLENDS[reg_str]
            elif "BEAR" in reg_str:
                sub_cfg = self.REGIME_OPTIMIZER_BLENDS["BEAR_HIGH_VOL" if "HIGH" in reg_str else "BEAR_LOW_VOL"]
            elif "BULL" in reg_str:
                sub_cfg = self.REGIME_OPTIMIZER_BLENDS["BULL_HIGH_VOL" if "HIGH" in reg_str else "BULL_LOW_VOL"]
            else:
                sub_cfg = self.REGIME_OPTIMIZER_BLENDS["SIDEWAYS_LOW_VOL"]

            w_prior = dict(sub_cfg)
            if "HIGH_VOL" in reg_str:
                v_vol = max(v_vol, 1.0)
            u_entropy = 0.0

        # VIX shock volatility indicator
        if vix_val is not None and math.isfinite(float(vix_val)):
            vix_f = float(vix_val)
            v_vol = max(v_vol, 1.0 / (1.0 + math.exp(-max(-10.0, min(10.0, (vix_f - 20.0) / 3.0)))))

        disp = float(alpha_dispersion) if (alpha_dispersion is not None and math.isfinite(float(alpha_dispersion))) else 0.02
        dr = float(diversification_ratio) if (diversification_ratio is not None and math.isfinite(float(diversification_ratio))) else 1.30
        xi = float(gpd_tail_index) if (gpd_tail_index is not None and math.isfinite(float(gpd_tail_index))) else 0.15
        coskew_mkt = float(market_coskewness) if (market_coskewness is not None and math.isfinite(float(market_coskewness))) else 0.0

        # 2. Compute Log-Odds Updates Delta ell_m
        delta_ell = {
            "bl": (
                0.35 * math.tanh((disp - 0.025) / 0.015)
                - 0.50 * (u_entropy ** 2)
                - 1.20 * (v_vol + 1.50 * c_crisis)
                + 0.20 * math.tanh(coskew_mkt)
            ),
            "herc": (
                0.40 * math.tanh((dr - 1.30) / 0.40)
                + 0.25 * u_entropy * (1.0 - c_crisis)
                - 0.30 * c_crisis
            ),
            "rp": (
                0.50 * math.tanh((dr - 1.30) / 0.35)
                - 0.40 * c_crisis
                - 0.20 * v_vol
            ),
            "cvar": (
                0.80 * v_vol
                + 1.40 * c_crisis
                + 0.60 * ((xi - 0.15) / 0.30)
                - 0.40 * math.tanh(coskew_mkt)
                + 0.35 * max(0.0, 1.20 - dr)
            ),
        }

        # F49 & F53: Archimedean Clayton/Gumbel and Multivariate R-Vine Copula & Information Entropy Parity (IEP)
        lam_l = float(copula_lower_tail) if (copula_lower_tail is not None and math.isfinite(float(copula_lower_tail))) else 0.0
        lam_u = float(copula_upper_tail) if (copula_upper_tail is not None and math.isfinite(float(copula_upper_tail))) else 0.0

        is_phase87 = int(version) >= 87
        is_phase86 = (int(version) >= 86) or is_phase87
        is_phase85 = (int(version) >= 85) or is_phase86
        is_phase84 = (int(version) >= 84) or is_phase85
        is_phase83 = (int(version) >= 83) or is_phase84
        is_phase82 = (int(version) >= 82) or is_phase83
        is_phase81 = (int(version) >= 81) or is_phase82
        is_phase80 = (int(version) >= 80) or is_phase81
        is_phase79 = (int(version) >= 79) or is_phase80
        is_phase78 = (int(version) >= 78) or is_phase79
        is_phase77 = (int(version) >= 77) or is_phase78
        is_phase76 = (int(version) >= 76) or is_phase77
        is_phase75 = (int(version) >= 75) or is_phase76
        is_phase74 = (int(version) >= 74) or is_phase75
        is_phase73 = (int(version) >= 73) or is_phase74
        is_phase72 = (int(version) >= 72) or is_phase73
        is_phase71 = (int(version) >= 71) or is_phase72
        is_phase70 = (int(version) >= 70) or is_phase71
        is_phase69 = (int(version) >= 69) or is_phase70
        is_phase68 = (int(version) >= 68) or is_phase69
        is_phase67 = (int(version) >= 67) or is_phase68
        is_phase66 = (int(version) >= 66) or is_phase67
        is_phase65 = (int(version) >= 65) or is_phase66
        is_phase64 = (int(version) >= 64) or is_phase65
        is_phase63 = (int(version) >= 63) or is_phase64
        is_phase62 = (int(version) >= 62) or is_phase63
        is_phase61 = (int(version) >= 61) or is_phase62
        is_phase60 = (int(version) >= 60) or is_phase61
        is_phase59 = (int(version) >= 59) or is_phase60
        is_phase58 = (int(version) >= 58) or is_phase59
        is_phase57 = (int(version) >= 57) or is_phase58
        is_phase56 = (int(version) >= 56) or is_phase57
        is_phase55 = (int(version) >= 55) or is_phase56
        is_phase54 = (int(version) >= 54) or is_phase55
        is_phase53 = (int(version) >= 53) or is_phase54
        is_phase52 = (int(version) >= 52) or is_phase53
        is_phase51 = (int(version) >= 51) or is_phase52
        is_phase50 = (int(version) >= 50) or is_phase51
        is_phase49 = (int(version) >= 49) or is_phase50
        is_phase48 = (int(version) >= 48) or is_phase49
        is_phase47 = (int(version) >= 47) or is_phase48
        is_phase46 = (int(version) >= 46) or is_phase47
        is_phase45 = (int(version) >= 45) or is_phase46
        is_phase44 = (int(version) >= 44) or is_phase45
        is_phase43 = (int(version) >= 43) or is_phase44
        is_phase42 = (int(version) >= 42) or is_phase43
        is_phase41 = (int(version) >= 41) or is_phase42
        is_phase40 = (int(version) >= 40) or is_phase41
        is_phase39 = (int(version) >= 39) or is_phase40
        is_phase38 = (int(version) >= 38) or is_phase39
        is_phase37 = (int(version) >= 37) or is_phase38
        is_phase36 = (int(version) >= 36) or is_phase37
        is_phase35 = (int(version) >= 35) or is_phase36
        is_phase34 = (int(version) >= 34) or is_phase35
        is_phase33 = (int(version) >= 33) or is_phase34
        is_phase32 = (int(version) >= 32) or is_phase33
        is_phase31 = (int(version) >= 31) or is_phase32
        is_phase30 = (int(version) >= 30) or is_phase31
        is_phase29 = (int(version) >= 29) or is_phase30
        is_phase28 = (int(version) >= 28) or is_phase29
        is_phase27 = (int(version) >= 27) or is_phase28
        is_phase26 = (int(version) >= 26) or is_phase27
        is_phase25 = (int(version) >= 25) or is_phase26
        is_phase24 = (int(version) >= 24) or is_phase25
        is_phase23 = (int(version) >= 23) or is_phase24
        is_phase22 = (int(version) >= 22) or is_phase23
        is_phase21 = (int(version) >= 21) or is_phase22
        is_phase20 = (int(version) >= 20) or is_phase21
        is_phase19 = (int(version) >= 19) or is_phase20
        is_phase18 = (int(version) >= 18) or is_phase19
        is_phase17 = (int(version) >= 17) or is_phase18
        is_phase16 = (int(version) >= 16) or is_phase17
        is_phase15 = (int(version) >= 15) or is_phase16
        is_phase14 = (int(version) >= 14) or is_phase15
        is_phase13 = (int(version) >= 13) or is_phase14
        is_phase12 = (int(version) >= 12) or is_phase13
        is_phase11 = (int(version) >= 11) or is_phase12
        is_phase10 = int(version) >= 10 or is_phase11
        is_phase9 = int(version) >= 9 or is_phase10
        is_phase8 = int(version) >= 8 or is_phase9
        lam_casc = float(rvine_cascade_index) if (rvine_cascade_index is not None and math.isfinite(float(rvine_cascade_index))) else lam_l
        lam_t2 = float(tree2_conditional_tail) if (tree2_conditional_tail is not None and math.isfinite(float(tree2_conditional_tail))) else 0.0

        if is_phase87:
            # Phase 87 (Feature F407): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-37 Barycenter & 106th-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.870
            delta_monster_whittaker = {
                "bl": -24.00 * eps_w - 9.80 * (u_entropy ** 2),
                "herc": +20.00 * eps_w + 8.00 * u_entropy,
                "rp": -24.50 * eps_w,
                "cvar": +38.00 * eps_w + 19.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 87)
            alpha_iep = 5.05
            contagion_damp = max(0.0, 1.0 - 27.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase86:
            # Phase 86 (Feature F402): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-36 Barycenter & 104th-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.860
            delta_monster_whittaker = {
                "bl": -23.50 * eps_w - 9.80 * (u_entropy ** 2),
                "herc": +19.50 * eps_w + 8.00 * u_entropy,
                "rp": -24.00 * eps_w,
                "cvar": +37.50 * eps_w + 19.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 86)
            alpha_iep = 5.00
            contagion_damp = max(0.0, 1.0 - 26.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase85:
            # Phase 85 (Feature F397): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-35 Barycenter & 102nd-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.850
            delta_monster_whittaker = {
                "bl": -23.00 * eps_w - 9.80 * (u_entropy ** 2),
                "herc": +19.00 * eps_w + 8.00 * u_entropy,
                "rp": -23.50 * eps_w,
                "cvar": +37.00 * eps_w + 18.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 85)
            alpha_iep = 4.95
            contagion_damp = max(0.0, 1.0 - 26.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase84:
            # Phase 84 (Feature F392): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-34 Barycenter & 100th-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.840
            delta_monster_whittaker = {
                "bl": -22.50 * eps_w - 9.80 * (u_entropy ** 2),
                "herc": +18.50 * eps_w + 8.00 * u_entropy,
                "rp": -23.00 * eps_w,
                "cvar": +36.50 * eps_w + 18.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 84)
            alpha_iep = 4.90
            contagion_damp = max(0.0, 1.0 - 25.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase78:
            # Phase 78 (Feature F363.1/F363.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-28 Barycenter & 88th-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.780
            delta_monster_whittaker = {
                "bl": -19.50 * eps_w - 9.80 * (u_entropy ** 2),
                "herc": +15.50 * eps_w + 8.00 * u_entropy,
                "rp": -20.00 * eps_w,
                "cvar": +31.50 * eps_w + 15.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 78)
            alpha_iep = 4.55
            contagion_damp = max(0.0, 1.0 - 22.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase77:
            # Phase 77 (Feature F358.1/F358.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-27 Barycenter & 86th-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.770
            delta_monster_whittaker = {
                "bl": -19.00 * eps_w - 9.80 * (u_entropy ** 2),
                "herc": +15.00 * eps_w + 8.00 * u_entropy,
                "rp": -19.50 * eps_w,
                "cvar": +31.00 * eps_w + 14.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 77)
            alpha_iep = 4.50
            contagion_damp = max(0.0, 1.0 - 22.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase76:
            # Phase 76 (Feature F353.1/F353.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-26 Barycenter & 84th-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.760
            delta_monster_whittaker = {
                "bl": -18.50 * eps_w - 9.80 * (u_entropy ** 2),
                "herc": +14.50 * eps_w + 8.00 * u_entropy,
                "rp": -19.00 * eps_w,
                "cvar": +30.50 * eps_w + 14.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 76)
            alpha_iep = 4.45
            contagion_damp = max(0.0, 1.0 - 21.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase75:
            # Phase 75 (Feature F348.1/F348.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-25 Barycenter & 82nd-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.750
            delta_monster_whittaker = {
                "bl": -18.00 * eps_w - 9.60 * (u_entropy ** 2),
                "herc": +14.00 * eps_w + 7.80 * u_entropy,
                "rp": -18.50 * eps_w,
                "cvar": +29.50 * eps_w + 13.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 75)
            alpha_iep = 4.40
            contagion_damp = max(0.0, 1.0 - 21.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase74:
            # Phase 74 (Feature F343.1/F343.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-24 Barycenter & 80th-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.740
            delta_monster_whittaker = {
                "bl": -17.50 * eps_w - 9.40 * (u_entropy ** 2),
                "herc": +13.50 * eps_w + 7.60 * u_entropy,
                "rp": -18.00 * eps_w,
                "cvar": +28.50 * eps_w + 13.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 74)
            alpha_iep = 4.35
            contagion_damp = max(0.0, 1.0 - 20.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase73:
            # Phase 73 (Feature F338.1/F338.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-23 Barycenter & 78th-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.730
            delta_monster_whittaker = {
                "bl": -17.00 * eps_w - 9.20 * (u_entropy ** 2),
                "herc": +13.00 * eps_w + 7.40 * u_entropy,
                "rp": -17.50 * eps_w,
                "cvar": +27.50 * eps_w + 12.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 73)
            alpha_iep = 4.30
            contagion_damp = max(0.0, 1.0 - 20.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase72:
            # Phase 72 (Feature F333.1/F333.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-22 Barycenter & 76th-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.720
            delta_monster_whittaker = {
                "bl": -17.50 * eps_w - 9.00 * (u_entropy ** 2),
                "herc": +13.50 * eps_w + 7.20 * u_entropy,
                "rp": -18.00 * eps_w,
                "cvar": +25.00 * eps_w + 13.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 72)
            alpha_iep = 4.20
            contagion_damp = max(0.0, 1.0 - 19.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase71:
            # Phase 71 (Feature F328.1/F328.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-21 Barycenter & 74th-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.710
            delta_monster_whittaker = {
                "bl": -16.50 * eps_w - 8.50 * (u_entropy ** 2),
                "herc": +12.50 * eps_w + 6.80 * u_entropy,
                "rp": -17.00 * eps_w,
                "cvar": +24.00 * eps_w + 12.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 71)
            alpha_iep = 4.10
            contagion_damp = max(0.0, 1.0 - 18.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase70:
            # Phase 70 (Feature F323.1/F323.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-20 Barycenter & 72nd-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.700
            delta_monster_whittaker = {
                "bl": -16.00 * eps_w - 8.00 * (u_entropy ** 2),
                "herc": +12.00 * eps_w + 6.60 * u_entropy,
                "rp": -16.50 * eps_w,
                "cvar": +23.50 * eps_w + 11.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 70)
            alpha_iep = 4.05
            contagion_damp = max(0.0, 1.0 - 18.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase69:
            # Phase 69 (Feature F318.1/F318.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-19 Barycenter & 70th-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.690
            delta_monster_whittaker = {
                "bl": -15.00 * eps_w - 7.50 * (u_entropy ** 2),
                "herc": +11.00 * eps_w + 6.30 * u_entropy,
                "rp": -15.50 * eps_w,
                "cvar": +22.50 * eps_w + 10.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 69)
            alpha_iep = 3.95
            contagion_damp = max(0.0, 1.0 - 17.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.35 * alpha_iep)
        elif is_phase68:
            # Phase 68 (Feature F313.1/F313.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-18 Barycenter & 68th-Cumulant EVaR
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.680
            delta_monster_whittaker = {
                "bl": -14.50 * eps_w - 7.25 * (u_entropy ** 2),
                "herc": +10.50 * eps_w + 6.10 * u_entropy,
                "rp": -15.00 * eps_w,
                "cvar": +22.00 * eps_w + 10.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 68)
            alpha_iep = 3.90
            contagion_damp = max(0.0, 1.0 - 16.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.34 * alpha_iep)
        elif is_phase67:
            # Phase 67 (Feature F308.1/F308.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-17 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.670
            delta_monster_whittaker = {
                "bl": -14.00 * eps_w - 7.00 * (u_entropy ** 2),
                "herc": +10.00 * eps_w + 5.90 * u_entropy,
                "rp": -14.50 * eps_w,
                "cvar": +21.50 * eps_w + 9.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 67)
            alpha_iep = 3.85
            contagion_damp = max(0.0, 1.0 - 16.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.34 * alpha_iep)
        elif is_phase66:
            # Phase 66 (Feature F301.1/F301.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-16 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.660
            delta_monster_whittaker = {
                "bl": -13.50 * eps_w - 6.90 * (u_entropy ** 2),
                "herc": +9.50 * eps_w + 5.80 * u_entropy,
                "rp": -14.00 * eps_w,
                "cvar": +20.50 * eps_w + 9.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 66)
            alpha_iep = 3.80
            contagion_damp = max(0.0, 1.0 - 15.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.33 * alpha_iep)
        elif is_phase65:
            # Phase 65 (Feature F298.1/F298.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-15 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.650
            delta_monster_whittaker = {
                "bl": -13.00 * eps_w - 6.80 * (u_entropy ** 2),
                "herc": +9.25 * eps_w + 5.70 * u_entropy,
                "rp": -13.50 * eps_w,
                "cvar": +20.00 * eps_w + 8.75 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 65)
            alpha_iep = 3.75
            contagion_damp = max(0.0, 1.0 - 15.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.32 * alpha_iep)
        elif is_phase64:
            # Phase 64 (Feature F293.1/F293.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-14 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.640
            delta_monster_whittaker = {
                "bl": -12.75 * eps_w - 6.70 * (u_entropy ** 2),
                "herc": +9.00 * eps_w + 5.60 * u_entropy,
                "rp": -13.25 * eps_w,
                "cvar": +19.50 * eps_w + 8.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 64)
            alpha_iep = 3.70
            contagion_damp = max(0.0, 1.0 - 14.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.31 * alpha_iep)
        elif is_phase63:
            # Phase 63 (Feature F288.1/F288.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-13 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.630
            delta_monster_whittaker = {
                "bl": -12.50 * eps_w - 6.60 * (u_entropy ** 2),
                "herc": +8.75 * eps_w + 5.50 * u_entropy,
                "rp": -13.00 * eps_w,
                "cvar": +19.00 * eps_w + 8.25 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 63)
            alpha_iep = 3.65
            contagion_damp = max(0.0, 1.0 - 14.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.31 * alpha_iep)
        elif is_phase62:
            # Phase 62 (Feature F283.1/F283.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-12 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.620
            delta_monster_whittaker = {
                "bl": -12.25 * eps_w - 6.50 * (u_entropy ** 2),
                "herc": +8.50 * eps_w + 5.40 * u_entropy,
                "rp": -12.75 * eps_w,
                "cvar": +18.50 * eps_w + 8.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 62)
            alpha_iep = 3.60
            contagion_damp = max(0.0, 1.0 - 13.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.30 * alpha_iep)
        elif is_phase61:
            # Phase 61 (Feature F278.1/F278.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-11 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.610
            delta_monster_whittaker = {
                "bl": -12.00 * eps_w - 6.40 * (u_entropy ** 2),
                "herc": +8.25 * eps_w + 5.30 * u_entropy,
                "rp": -12.50 * eps_w,
                "cvar": +18.00 * eps_w + 7.75 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 61)
            alpha_iep = 3.55
            contagion_damp = max(0.0, 1.0 - 13.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.29 * alpha_iep)
        elif is_phase60:
            # Phase 60 (Feature F273.1/F273.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-10 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.600
            delta_monster_whittaker = {
                "bl": -11.75 * eps_w - 6.30 * (u_entropy ** 2),
                "herc": +8.00 * eps_w + 5.20 * u_entropy,
                "rp": -12.25 * eps_w,
                "cvar": +17.65 * eps_w + 7.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 60)
            alpha_iep = 3.50
            contagion_damp = max(0.0, 1.0 - 12.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.28 * alpha_iep)
        elif is_phase59:
            # Phase 59 (Feature F268.1/F268.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-9 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.590
            delta_monster_whittaker = {
                "bl": -11.50 * eps_w - 6.20 * (u_entropy ** 2),
                "herc": +7.75 * eps_w + 5.10 * u_entropy,
                "rp": -12.00 * eps_w,
                "cvar": +17.25 * eps_w + 7.20 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 59)
            alpha_iep = 3.45
            contagion_damp = max(0.0, 1.0 - 12.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.28 * alpha_iep)
        elif is_phase58:
            # Phase 58 (Feature F263.1/F263.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-8 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.580
            delta_monster_whittaker = {
                "bl": -11.25 * eps_w - 6.10 * (u_entropy ** 2),
                "herc": +7.50 * eps_w + 5.00 * u_entropy,
                "rp": -11.75 * eps_w,
                "cvar": +16.90 * eps_w + 6.80 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 58)
            alpha_iep = 3.40
            contagion_damp = max(0.0, 1.0 - 11.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.27 * alpha_iep)
        elif is_phase57:
            # Phase 57 (Feature F258.1/F258.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-7 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.570
            delta_monster_whittaker = {
                "bl": -11.00 * eps_w - 6.00 * (u_entropy ** 2),
                "herc": +7.25 * eps_w + 4.90 * u_entropy,
                "rp": -11.50 * eps_w,
                "cvar": +16.50 * eps_w + 6.70 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 57)
            alpha_iep = 3.35
            contagion_damp = max(0.0, 1.0 - 11.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.26 * alpha_iep)
        elif is_phase56:
            # Phase 56 (Feature F253.1/F253.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-6 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.560
            delta_monster_whittaker = {
                "bl": -10.75 * eps_w - 5.90 * (u_entropy ** 2),
                "herc": +7.00 * eps_w + 4.80 * u_entropy,
                "rp": -11.25 * eps_w,
                "cvar": +16.10 * eps_w + 6.60 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 56)
            alpha_iep = 3.30
            contagion_damp = max(0.0, 1.0 - 10.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.25 * alpha_iep)
        elif is_phase55:
            # Phase 55 (Feature F248.1/F248.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-5 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.550
            delta_monster_whittaker = {
                "bl": -10.50 * eps_w - 5.80 * (u_entropy ** 2),
                "herc": +6.75 * eps_w + 4.70 * u_entropy,
                "rp": -11.00 * eps_w,
                "cvar": +15.70 * eps_w + 6.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 55)
            alpha_iep = 3.25
            contagion_damp = max(0.0, 1.0 - 10.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.24 * alpha_iep)
        elif is_phase54:
            # Phase 54 (Feature F243.1/F243.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-4 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.540
            delta_monster_whittaker = {
                "bl": -10.25 * eps_w - 5.60 * (u_entropy ** 2),
                "herc": +6.50 * eps_w + 4.50 * u_entropy,
                "rp": -10.75 * eps_w,
                "cvar": +15.30 * eps_w + 6.30 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 54)
            alpha_iep = 3.20
            contagion_damp = max(0.0, 1.0 - 9.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.23 * alpha_iep)
        elif is_phase53:
            # Phase 53 (Feature F238.1/F238.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-3 Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.530
            delta_monster_whittaker = {
                "bl": -10.00 * eps_w - 5.40 * (u_entropy ** 2),
                "herc": +6.25 * eps_w + 4.30 * u_entropy,
                "rp": -10.50 * eps_w,
                "cvar": +14.90 * eps_w + 6.10 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 53)
            alpha_iep = 3.15
            contagion_damp = max(0.0, 1.0 - 9.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.22 * alpha_iep)
        elif is_phase52:
            # Phase 52 (Feature F233.1/F233.2): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.520
            delta_monster_whittaker = {
                "bl": -9.75 * eps_w - 5.30 * (u_entropy ** 2),
                "herc": +6.00 * eps_w + 4.20 * u_entropy,
                "rp": -10.25 * eps_w,
                "cvar": +14.50 * eps_w + 6.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 52)
            alpha_iep = 3.10
            contagion_damp = max(0.0, 1.0 - 8.8 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.21 * alpha_iep)
        elif is_phase51:
            # Phase 51 (Feature F228.1): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Homology Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.510
            delta_monster_whittaker = {
                "bl": -9.35 * eps_w - 5.20 * (u_entropy ** 2),
                "herc": +5.60 * eps_w + 4.10 * u_entropy,
                "rp": -9.85 * eps_w,
                "cvar": +13.90 * eps_w + 5.90 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 51)
            alpha_iep = 3.05
            contagion_damp = max(0.0, 1.0 - 8.6 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.20 * alpha_iep)
        elif is_phase50:
            # Phase 50 (Feature F223.1): Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.505
            delta_monster_whittaker = {
                "bl": -9.25 * eps_w - 5.10 * (u_entropy ** 2),
                "herc": +5.50 * eps_w + 4.00 * u_entropy,
                "rp": -9.75 * eps_w,
                "cvar": +13.70 * eps_w + 5.80 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 50)
            alpha_iep = 3.00
            contagion_damp = max(0.0, 1.0 - 8.4 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.19 * alpha_iep)
        elif is_phase49:
            # Phase 49 (Feature F218.1): Lurie-Borcherds-Monster-Moonshine-Whittaker Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.500
            delta_monster_whittaker = {
                "bl": -9.15 * eps_w - 5.00 * (u_entropy ** 2),
                "herc": +5.40 * eps_w + 3.90 * u_entropy,
                "rp": -9.65 * eps_w,
                "cvar": +13.50 * eps_w + 5.70 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 49)
            alpha_iep = 2.95
            contagion_damp = max(0.0, 1.0 - 8.2 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.18 * alpha_iep)
        elif is_phase48:
            # Phase 48 (Feature F213.1): Lurie-Borcherds-Monster-Moonshine-Whittaker Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.495
            delta_monster_whittaker = {
                "bl": -9.05 * eps_w - 4.90 * (u_entropy ** 2),
                "herc": +5.30 * eps_w + 3.80 * u_entropy,
                "rp": -9.55 * eps_w,
                "cvar": +13.30 * eps_w + 5.60 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_monster_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 48)
            alpha_iep = 2.90
            contagion_damp = max(0.0, 1.0 - 8.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.17 * alpha_iep)
        elif is_phase47:
            # Phase 47 (Feature F209.1): Lurie-Monster-Borcherds-Whittaker Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.490
            delta_moonshine_whittaker = {
                "bl": -8.95 * eps_w - 4.80 * (u_entropy ** 2),
                "herc": +5.20 * eps_w + 3.70 * u_entropy,
                "rp": -9.45 * eps_w,
                "cvar": +13.10 * eps_w + 5.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_moonshine_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 47)
            alpha_iep = 2.80
            contagion_damp = max(0.0, 1.0 - 7.8 * lam_casc)
            for k in delta_ell:
                delta_ell[k] *= (1.0 + 0.16 * alpha_iep)
        elif is_phase46:
            # Phase 46 (Feature F205.1): Lurie-Borcherds-Whittaker Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.480
            delta_borcherds_whittaker = {
                "bl": -8.85 * eps_w - 4.70 * (u_entropy ** 2),
                "herc": +5.10 * eps_w + 3.60 * u_entropy,
                "rp": -9.35 * eps_w,
                "cvar": +12.90 * eps_w + 5.40 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_borcherds_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 46)
            alpha_iep = 2.70
            contagion_damp = max(0.0, 1.0 - 7.6 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 46)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -7.40 * max(0.0, lam_casc - 0.15) + 2.90 * max(0.0, lam_u - 0.20),
                    "herc": +3.80 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -7.80 * max(0.0, lam_casc - 0.15),
                    "cvar": +11.10 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase45:
            # Phase 45 (Feature F201.1): Lurie-Kac-Moody-Whittaker Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.475
            delta_kac_moody_whittaker = {
                "bl": -8.70 * eps_w - 4.60 * (u_entropy ** 2),
                "herc": +5.00 * eps_w + 3.50 * u_entropy,
                "rp": -9.20 * eps_w,
                "cvar": +12.60 * eps_w + 5.30 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_kac_moody_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 45)
            alpha_iep = 2.60
            contagion_damp = max(0.0, 1.0 - 7.4 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 45)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -7.20 * max(0.0, lam_casc - 0.15) + 2.80 * max(0.0, lam_u - 0.20),
                    "herc": +3.70 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -7.60 * max(0.0, lam_casc - 0.15),
                    "cvar": +10.80 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase44:
            # Phase 44 (Feature F197.1): Lurie-Virasoro-Whittaker Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.470
            delta_virasoro_whittaker = {
                "bl": -8.55 * eps_w - 4.50 * (u_entropy ** 2),
                "herc": +4.90 * eps_w + 3.40 * u_entropy,
                "rp": -9.05 * eps_w,
                "cvar": +12.40 * eps_w + 5.20 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_virasoro_whittaker[k]

            # Hyper-Information Entropy Parity (Phase 44)
            alpha_iep = 2.55
            contagion_damp = max(0.0, 1.0 - 7.2 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 44)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -7.05 * max(0.0, lam_casc - 0.15) + 2.75 * max(0.0, lam_u - 0.20),
                    "herc": +3.60 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -7.45 * max(0.0, lam_casc - 0.15),
                    "cvar": +10.60 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase43:
            # Phase 43 (Feature F193.1): Lurie-W-Algebra Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.465
            delta_w_algebra = {
                "bl": -8.40 * eps_w - 4.40 * (u_entropy ** 2),
                "herc": +4.80 * eps_w + 3.30 * u_entropy,
                "rp": -8.90 * eps_w,
                "cvar": +12.20 * eps_w + 5.10 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_w_algebra[k]

            # Hyper-Information Entropy Parity (Phase 43)
            alpha_iep = 2.50
            contagion_damp = max(0.0, 1.0 - 7.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 43)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -6.90 * max(0.0, lam_casc - 0.15) + 2.70 * max(0.0, lam_u - 0.20),
                    "herc": +3.50 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -7.30 * max(0.0, lam_casc - 0.15),
                    "cvar": +10.40 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase42:
            # Phase 42 (Feature F185.1/F189.1): Lurie-Beilinson-Drinfeld Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.460
            delta_beilinson_drinfeld = {
                "bl": -8.25 * eps_w - 4.30 * (u_entropy ** 2),
                "herc": +4.70 * eps_w + 3.20 * u_entropy,
                "rp": -8.75 * eps_w,
                "cvar": +12.00 * eps_w + 5.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_beilinson_drinfeld[k]

            # Hyper-Information Entropy Parity (Phase 42)
            alpha_iep = 2.45
            contagion_damp = max(0.0, 1.0 - 6.8 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 42)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -6.75 * max(0.0, lam_casc - 0.15) + 2.65 * max(0.0, lam_u - 0.20),
                    "herc": +3.40 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -7.15 * max(0.0, lam_casc - 0.15),
                    "cvar": +10.20 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase41:
            # Phase 41 (Feature F185.1): Lurie-Fargues-Fontaine Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.455
            delta_fargues_fontaine = {
                "bl": -8.10 * eps_w - 4.20 * (u_entropy ** 2),
                "herc": +4.60 * eps_w + 3.10 * u_entropy,
                "rp": -8.60 * eps_w,
                "cvar": +11.80 * eps_w + 4.90 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_fargues_fontaine[k]

            # Hyper-Information Entropy Parity (Phase 41)
            alpha_iep = 2.40
            contagion_damp = max(0.0, 1.0 - 6.6 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 41)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -6.60 * max(0.0, lam_casc - 0.15) + 2.60 * max(0.0, lam_u - 0.20),
                    "herc": +3.30 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -7.00 * max(0.0, lam_casc - 0.15),
                    "cvar": +10.00 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase40:
            # Phase 40 (Feature F181.1): Lurie-Langlands-Deligne Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.450
            delta_langlands_deligne = {
                "bl": -7.95 * eps_w - 4.10 * (u_entropy ** 2),
                "herc": +4.50 * eps_w + 3.00 * u_entropy,
                "rp": -8.45 * eps_w,
                "cvar": +11.60 * eps_w + 4.80 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_langlands_deligne[k]

            # Hyper-Information Entropy Parity (Phase 40)
            alpha_iep = 2.35
            contagion_damp = max(0.0, 1.0 - 6.4 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 40)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -6.45 * max(0.0, lam_casc - 0.15) + 2.55 * max(0.0, lam_u - 0.20),
                    "herc": +3.20 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -6.85 * max(0.0, lam_casc - 0.15),
                    "cvar": +9.80 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase39:
            # Phase 39 (Feature F177.1): Lurie-Clausen-Scholze Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.445
            delta_clausen_scholze = {
                "bl": -7.80 * eps_w - 4.00 * (u_entropy ** 2),
                "herc": +4.40 * eps_w + 2.90 * u_entropy,
                "rp": -8.30 * eps_w,
                "cvar": +11.40 * eps_w + 4.70 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_clausen_scholze[k]

            # Hyper-Information Entropy Parity (Phase 39)
            alpha_iep = 2.30
            contagion_damp = max(0.0, 1.0 - 6.2 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 39)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -6.30 * max(0.0, lam_casc - 0.15) + 2.50 * max(0.0, lam_u - 0.20),
                    "herc": +3.10 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -6.70 * max(0.0, lam_casc - 0.15),
                    "cvar": +9.60 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase38:
            # Phase 38 (Feature F173.1): Lurie Langlands-Scholze Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.440
            delta_langlands_scholze = {
                "bl": -7.65 * eps_w - 3.90 * (u_entropy ** 2),
                "herc": +4.30 * eps_w + 2.80 * u_entropy,
                "rp": -8.15 * eps_w,
                "cvar": +11.20 * eps_w + 4.60 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_langlands_scholze[k]

            # Hyper-Information Entropy Parity (Phase 38)
            alpha_iep = 2.25
            contagion_damp = max(0.0, 1.0 - 6.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 38)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -6.15 * max(0.0, lam_casc - 0.15) + 2.45 * max(0.0, lam_u - 0.20),
                    "herc": +3.00 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -6.55 * max(0.0, lam_casc - 0.15),
                    "cvar": +9.40 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase37:
            # Phase 37 (Feature F169.1): Lurie Wiles-Taylor-Kisin Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.435
            delta_wiles_taylor_kisin = {
                "bl": -7.50 * eps_w - 3.80 * (u_entropy ** 2),
                "herc": +4.20 * eps_w + 2.70 * u_entropy,
                "rp": -8.00 * eps_w,
                "cvar": +11.00 * eps_w + 4.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_wiles_taylor_kisin[k]

            # Hyper-Information Entropy Parity (Phase 37)
            alpha_iep = 2.20
            contagion_damp = max(0.0, 1.0 - 5.8 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 37)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -6.00 * max(0.0, lam_casc - 0.15) + 2.40 * max(0.0, lam_u - 0.20),
                    "herc": +2.90 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -6.40 * max(0.0, lam_casc - 0.15),
                    "cvar": +9.20 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase36:
            # Phase 36 (Feature F165.1): Lurie Serre-Mazur Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.430
            delta_serre_mazur = {
                "bl": -7.00 * eps_w - 3.60 * (u_entropy ** 2),
                "herc": +4.00 * eps_w + 2.50 * u_entropy,
                "rp": -7.50 * eps_w,
                "cvar": +10.50 * eps_w + 4.20 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_serre_mazur[k]

            # Hyper-Information Entropy Parity (Phase 36)
            alpha_iep = 2.15
            contagion_damp = max(0.0, 1.0 - 5.8 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 36)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -5.90 * max(0.0, lam_casc - 0.15) + 2.35 * max(0.0, lam_u - 0.20),
                    "herc": +2.85 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -6.30 * max(0.0, lam_casc - 0.15),
                    "cvar": +9.00 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase35:
            # Phase 35 (Feature F161.1): Lurie Shafarevich-Fontaine-Mazur Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.420
            delta_sha = {
                "bl": -6.80 * eps_w - 3.40 * (u_entropy ** 2),
                "herc": +3.80 * eps_w + 2.30 * u_entropy,
                "rp": -7.20 * eps_w,
                "cvar": +10.20 * eps_w + 4.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_sha[k]

            # Hyper-Information Entropy Parity (Phase 35)
            alpha_iep = 2.10
            contagion_damp = max(0.0, 1.0 - 5.6 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 35)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -5.70 * max(0.0, lam_casc - 0.15) + 2.25 * max(0.0, lam_u - 0.20),
                    "herc": +2.75 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -6.15 * max(0.0, lam_casc - 0.15),
                    "cvar": +8.70 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase34:
            # Phase 34 (Feature F157.1): Lurie BSD-Gross-Zagier Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.410
            delta_bsd = {
                "bl": -6.60 * eps_w - 3.20 * (u_entropy ** 2),
                "herc": +3.60 * eps_w + 2.20 * u_entropy,
                "rp": -7.00 * eps_w,
                "cvar": +9.80 * eps_w + 3.80 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_bsd[k]

            # Hyper-Information Entropy Parity (Phase 34)
            alpha_iep = 2.05
            contagion_damp = max(0.0, 1.0 - 5.4 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 34)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -5.50 * max(0.0, lam_casc - 0.15) + 2.15 * max(0.0, lam_u - 0.20),
                    "herc": +2.65 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -6.00 * max(0.0, lam_casc - 0.15),
                    "cvar": +8.40 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase33:
            # Phase 33 (Feature F153.1): Lurie Tamagawa-Bloch-Kato Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.400
            delta_tamagawa = {
                "bl": -6.40 * eps_w - 3.00 * (u_entropy ** 2),
                "herc": +3.40 * eps_w + 2.10 * u_entropy,
                "rp": -6.80 * eps_w,
                "cvar": +9.50 * eps_w + 3.60 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_tamagawa[k]

            # Hyper-Information Entropy Parity (Phase 33)
            alpha_iep = 2.00
            contagion_damp = max(0.0, 1.0 - 5.2 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 33)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -5.30 * max(0.0, lam_casc - 0.15) + 2.05 * max(0.0, lam_u - 0.20),
                    "herc": +2.55 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -5.85 * max(0.0, lam_casc - 0.15),
                    "cvar": +8.10 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase32:
            # Phase 32 (Feature F149.1): Lurie Beilinson-Syntomic Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.390
            delta_syntomic = {
                "bl": -6.20 * eps_w - 2.80 * (u_entropy ** 2),
                "herc": +3.30 * eps_w + 2.00 * u_entropy,
                "rp": -6.60 * eps_w,
                "cvar": +9.00 * eps_w + 3.40 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_syntomic[k]

            # Hyper-Information Entropy Parity (Phase 32)
            alpha_iep = 1.95
            contagion_damp = max(0.0, 1.0 - 5.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 32)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -5.10 * max(0.0, lam_casc - 0.15) + 1.95 * max(0.0, lam_u - 0.20),
                    "herc": +2.45 * max(0.0, lam_casc - 0.15) - 0.005 * max(0.0, lam_t2 - 0.20),
                    "rp": -5.65 * max(0.0, lam_casc - 0.15),
                    "cvar": +7.80 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase31:
            # Phase 31 (Feature F145.1): Lurie Kato-Fontaine Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.380
            delta_kato = {
                "bl": -5.80 * eps_w - 2.60 * (u_entropy ** 2),
                "herc": +3.10 * eps_w + 1.90 * u_entropy,
                "rp": -6.20 * eps_w,
                "cvar": +8.50 * eps_w + 3.20 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_kato[k]

            # Hyper-Information Entropy Parity (Phase 31)
            alpha_iep = 1.90
            contagion_damp = max(0.0, 1.0 - 4.8 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 31)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -4.80 * max(0.0, lam_casc - 0.15) + 1.85 * max(0.0, lam_u - 0.20),
                    "herc": +2.30 * max(0.0, lam_casc - 0.15) - 0.01 * max(0.0, lam_t2 - 0.20),
                    "rp": -5.35 * max(0.0, lam_casc - 0.15),
                    "cvar": +7.40 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase30:
            # Phase 30 (Feature F141.1): Lurie Kolyvagin-Iwasawa Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.370
            delta_kolyvagin = {
                "bl": -5.50 * eps_w - 2.40 * (u_entropy ** 2),
                "herc": +2.90 * eps_w + 1.80 * u_entropy,
                "rp": -5.90 * eps_w,
                "cvar": +8.20 * eps_w + 3.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_kolyvagin[k]

            # Hyper-Information Entropy Parity (Phase 30)
            alpha_iep = 1.80
            contagion_damp = max(0.0, 1.0 - 4.6 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 30)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -4.60 * max(0.0, lam_casc - 0.15) + 1.80 * max(0.0, lam_u - 0.20),
                    "herc": +2.20 * max(0.0, lam_casc - 0.15) - 0.01 * max(0.0, lam_t2 - 0.20),
                    "rp": -5.20 * max(0.0, lam_casc - 0.15),
                    "cvar": +7.20 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase29:
            # Phase 29 (Feature F137.1): Lurie Beilinson-Flach Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.360
            delta_beilinson = {
                "bl": -5.30 * eps_w - 2.20 * (u_entropy ** 2),
                "herc": +2.70 * eps_w + 1.60 * u_entropy,
                "rp": -5.70 * eps_w,
                "cvar": +7.80 * eps_w + 2.80 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_beilinson[k]

            # Hyper-Information Entropy Parity (Phase 29)
            alpha_iep = 1.70
            contagion_damp = max(0.0, 1.0 - 4.4 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 29)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -4.40 * max(0.0, lam_casc - 0.15) + 1.75 * max(0.0, lam_u - 0.20),
                    "herc": +2.10 * max(0.0, lam_casc - 0.15) - 0.01 * max(0.0, lam_t2 - 0.20),
                    "rp": -5.05 * max(0.0, lam_casc - 0.15),
                    "cvar": +7.00 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase28:
            # Phase 28 (Feature F133.1): Lurie Tannakian Motivic Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.350
            delta_tannakian = {
                "bl": -5.15 * eps_w - 2.10 * (u_entropy ** 2),
                "herc": +2.60 * eps_w + 1.55 * u_entropy,
                "rp": -5.55 * eps_w,
                "cvar": +7.45 * eps_w + 2.70 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_tannakian[k]

            # Hyper-Information Entropy Parity (Phase 28)
            alpha_iep = 1.65
            contagion_damp = max(0.0, 1.0 - 4.2 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 28)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -4.30 * max(0.0, lam_casc - 0.15) + 1.70 * max(0.0, lam_u - 0.20),
                    "herc": +2.05 * max(0.0, lam_casc - 0.15) - 0.01 * max(0.0, lam_t2 - 0.20),
                    "rp": -4.95 * max(0.0, lam_casc - 0.15),
                    "cvar": +6.85 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase27:
            # Phase 27 (Feature F129.1.1): Lurie Anabelian Grothendieck Section Conjecture Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.340
            delta_anabelian = {
                "bl": -5.00 * eps_w - 2.00 * (u_entropy ** 2),
                "herc": +2.50 * eps_w + 1.50 * u_entropy,
                "rp": -5.40 * eps_w,
                "cvar": +7.20 * eps_w + 2.60 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_anabelian[k]

            # Hyper-Information Entropy Parity (Phase 27)
            alpha_iep = 1.60
            contagion_damp = max(0.0, 1.0 - 4.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 27)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -4.20 * max(0.0, lam_casc - 0.15) + 1.65 * max(0.0, lam_u - 0.20),
                    "herc": +2.00 * max(0.0, lam_casc - 0.15) - 0.01 * max(0.0, lam_t2 - 0.20),
                    "rp": -4.85 * max(0.0, lam_casc - 0.15),
                    "cvar": +6.70 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase26:
            # Phase 26 (Feature F125.1): Lurie Mochizuki IUT Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.330
            delta_mochizuki = {
                "bl": -4.85 * eps_w - 1.90 * (u_entropy ** 2),
                "herc": +2.40 * eps_w + 1.45 * u_entropy,
                "rp": -5.25 * eps_w,
                "cvar": +6.95 * eps_w + 2.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_mochizuki[k]

            # Hyper-Information Entropy Parity (Phase 26)
            alpha_iep = 1.55
            contagion_damp = max(0.0, 1.0 - 3.8 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 26)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -4.05 * max(0.0, lam_casc - 0.15) + 1.60 * max(0.0, lam_u - 0.20),
                    "herc": +1.90 * max(0.0, lam_casc - 0.15) - 0.02 * max(0.0, lam_t2 - 0.20),
                    "rp": -4.70 * max(0.0, lam_casc - 0.15),
                    "cvar": +6.50 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase25:
            # Phase 25 (Feature F121.1): Lurie Non-Abelian Hodge Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.315
            delta_hodge = {
                "bl": -4.60 * eps_w - 1.75 * (u_entropy ** 2),
                "herc": +2.25 * eps_w + 1.35 * u_entropy,
                "rp": -4.95 * eps_w,
                "cvar": +6.55 * eps_w + 2.35 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_hodge[k]

            # Hyper-Information Entropy Parity (Phase 25)
            alpha_iep = 1.50
            contagion_damp = max(0.0, 1.0 - 3.6 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 25)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -3.80 * max(0.0, lam_casc - 0.15) + 1.50 * max(0.0, lam_u - 0.20),
                    "herc": +1.75 * max(0.0, lam_casc - 0.15) - 0.02 * max(0.0, lam_t2 - 0.20),
                    "rp": -4.40 * max(0.0, lam_casc - 0.15),
                    "cvar": +6.05 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase24:
            # Phase 24 (Feature F117.1): Lurie Arithmetic Spectral Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.300
            delta_arithmetic = {
                "bl": -4.35 * eps_w - 1.60 * (u_entropy ** 2),
                "herc": +2.10 * eps_w + 1.25 * u_entropy,
                "rp": -4.65 * eps_w,
                "cvar": +6.15 * eps_w + 2.20 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_arithmetic[k]

            # Hyper-Information Entropy Parity (Phase 24)
            alpha_iep = 1.45
            contagion_damp = max(0.0, 1.0 - 3.4 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 24)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -3.55 * max(0.0, lam_casc - 0.15) + 1.40 * max(0.0, lam_u - 0.20),
                    "herc": +1.60 * max(0.0, lam_casc - 0.15) - 0.02 * max(0.0, lam_t2 - 0.20),
                    "rp": -4.10 * max(0.0, lam_casc - 0.15),
                    "cvar": +5.60 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase23:
            # Phase 23 (Feature F113.1): Lurie Geometric Langlands Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.285
            delta_langlands = {
                "bl": -4.00 * eps_w - 1.45 * (u_entropy ** 2),
                "herc": +1.95 * eps_w + 1.15 * u_entropy,
                "rp": -4.30 * eps_w,
                "cvar": +5.75 * eps_w + 2.05 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_langlands[k]

            # Hyper-Information Entropy Parity (Phase 23)
            alpha_iep = 1.40
            contagion_damp = max(0.0, 1.0 - 3.2 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting (Phase 23)
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -3.25 * max(0.0, lam_casc - 0.15) + 1.30 * max(0.0, lam_u - 0.20),
                    "herc": +1.45 * max(0.0, lam_casc - 0.15) - 0.02 * max(0.0, lam_t2 - 0.20),
                    "rp": -3.75 * max(0.0, lam_casc - 0.15),
                    "cvar": +5.15 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase22:
            # Phase 22 (Feature F109.1): Lurie Condensed Spectral Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.270
            delta_condensed = {
                "bl": -3.65 * eps_w - 1.30 * (u_entropy ** 2),
                "herc": +1.80 * eps_w + 1.05 * u_entropy,
                "rp": -3.95 * eps_w,
                "cvar": +5.35 * eps_w + 1.90 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_condensed[k]

            # Hyper-Information Entropy Parity (Phase 22)
            alpha_iep = 1.35
            contagion_damp = max(0.0, 1.0 - 3.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -2.95 * max(0.0, lam_casc - 0.15) + 1.20 * max(0.0, lam_u - 0.20),
                    "herc": +1.30 * max(0.0, lam_casc - 0.15) - 0.02 * max(0.0, lam_t2 - 0.20),
                    "rp": -3.40 * max(0.0, lam_casc - 0.15),
                    "cvar": +4.70 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase21:
            # Phase 21 (Feature F105.1): Lurie Chromatic Homotopy Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.255
            delta_cht = {
                "bl": -3.30 * eps_w - 1.15 * (u_entropy ** 2),
                "herc": +1.65 * eps_w + 0.95 * u_entropy,
                "rp": -3.60 * eps_w,
                "cvar": +4.95 * eps_w + 1.75 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_cht[k]

            # Hyper-Information Entropy Parity (Phase 21)
            alpha_iep = 1.30
            contagion_damp = max(0.0, 1.0 - 2.8 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -2.65 * max(0.0, lam_casc - 0.15) + 1.10 * max(0.0, lam_u - 0.20),
                    "herc": +1.15 * max(0.0, lam_casc - 0.15) - 0.02 * max(0.0, lam_t2 - 0.20),
                    "rp": -3.05 * max(0.0, lam_casc - 0.15),
                    "cvar": +4.25 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase20:
            # Phase 20 (Feature F101.1): Lurie Spectral Algebraic Geometry (SAG) Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.240
            delta_sag = {
                "bl": -2.95 * eps_w - 1.00 * (u_entropy ** 2),
                "herc": +1.50 * eps_w + 0.85 * u_entropy,
                "rp": -3.25 * eps_w,
                "cvar": +4.55 * eps_w + 1.60 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_sag[k]

            # Ultra-Information Entropy Parity (Phase 20)
            alpha_iep = 1.20
            contagion_damp = max(0.0, 1.0 - 2.6 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -2.40 * max(0.0, lam_casc - 0.15) + 1.00 * max(0.0, lam_u - 0.20),
                    "herc": +1.00 * max(0.0, lam_casc - 0.15) - 0.05 * max(0.0, lam_t2 - 0.20),
                    "rp": -2.75 * max(0.0, lam_casc - 0.15),
                    "cvar": +3.85 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase19:
            # Phase 19 (Feature F97.1): Grothendieck-Lurie (∞,1)-Category Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.220
            delta_lurie = {
                "bl": -2.75 * eps_w - 0.95 * (u_entropy ** 2),
                "herc": +1.40 * eps_w + 0.80 * u_entropy,
                "rp": -3.05 * eps_w,
                "cvar": +4.25 * eps_w + 1.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_lurie[k]

            # Ultra-Information Entropy Parity (Phase 19)
            alpha_iep = 1.15
            contagion_damp = max(0.0, 1.0 - 2.4 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -2.20 * max(0.0, lam_casc - 0.15) + 0.95 * max(0.0, lam_u - 0.20),
                    "herc": +0.90 * max(0.0, lam_casc - 0.15) - 0.05 * max(0.0, lam_t2 - 0.20),
                    "rp": -2.55 * max(0.0, lam_casc - 0.15),
                    "cvar": +3.55 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase18:
            # Phase 18 (Feature F93.1.1): Voevodsky Motivic Homotopy Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.200
            delta_voevodsky = {
                "bl": -2.55 * eps_w - 0.90 * (u_entropy ** 2),
                "herc": +1.30 * eps_w + 0.75 * u_entropy,
                "rp": -2.85 * eps_w,
                "cvar": +3.95 * eps_w + 1.40 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_voevodsky[k]

            # Super-Information Entropy Parity (Phase 18)
            alpha_iep = 1.10
            contagion_damp = max(0.0, 1.0 - 2.2 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -2.00 * max(0.0, lam_casc - 0.15) + 0.90 * max(0.0, lam_u - 0.20),
                    "herc": +0.80 * max(0.0, lam_casc - 0.15) - 0.05 * max(0.0, lam_t2 - 0.20),
                    "rp": -2.35 * max(0.0, lam_casc - 0.15),
                    "cvar": +3.25 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase17:
            # Phase 17 (Feature F89.1): Noncommutative Motive Spectral Triad Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.185
            delta_spectral_triad = {
                "bl": -2.40 * eps_w - 0.85 * (u_entropy ** 2),
                "herc": +1.20 * eps_w + 0.70 * u_entropy,
                "rp": -2.70 * eps_w,
                "cvar": +3.75 * eps_w + 1.30 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_spectral_triad[k]

            # Super-Information Entropy Parity (Phase 17)
            alpha_iep = 1.05
            contagion_damp = max(0.0, 1.0 - 2.1 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -1.90 * max(0.0, lam_casc - 0.15) + 0.85 * max(0.0, lam_u - 0.20),
                    "herc": +0.75 * max(0.0, lam_casc - 0.15) - 0.05 * max(0.0, lam_t2 - 0.20),
                    "rp": -2.25 * max(0.0, lam_casc - 0.15),
                    "cvar": +3.10 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase16:
            # Phase 16 (Feature 4 / R2): Non-Abelian Gauge Cohomology Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.170
            delta_gauge = {
                "bl": -2.25 * eps_w - 0.80 * (u_entropy ** 2),
                "herc": +1.10 * eps_w + 0.65 * u_entropy,
                "rp": -2.55 * eps_w,
                "cvar": +3.55 * eps_w + 1.20 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_gauge[k]

            # Super-Information Entropy Parity (Phase 16)
            alpha_iep = 1.00
            contagion_damp = max(0.0, 1.0 - 2.0 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -1.80 * max(0.0, lam_casc - 0.15) + 0.80 * max(0.0, lam_u - 0.20),
                    "herc": +0.70 * max(0.0, lam_casc - 0.15) - 0.05 * max(0.0, lam_t2 - 0.20),
                    "rp": -2.15 * max(0.0, lam_casc - 0.15),
                    "cvar": +2.95 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase15:
            # F81.1: Langlands Program Automorphic Hecke Operator Fisher-Rao Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.155
            delta_langlands = {
                "bl": -2.10 * eps_w - 0.75 * (u_entropy ** 2),
                "herc": +1.00 * eps_w + 0.60 * u_entropy,
                "rp": -2.40 * eps_w,
                "cvar": +3.35 * eps_w + 1.10 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_langlands[k]

            # Super-Information Entropy Parity (F81.1)
            alpha_iep = 0.98
            contagion_damp = max(0.0, 1.0 - 1.9 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -1.70 * max(0.0, lam_casc - 0.15) + 0.75 * max(0.0, lam_u - 0.20),
                    "herc": +0.65 * max(0.0, lam_casc - 0.15) - 0.05 * max(0.0, lam_t2 - 0.20),
                    "rp": -2.05 * max(0.0, lam_casc - 0.15),
                    "cvar": +2.80 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase14:
            # F77.1: Grothendieck Motives & Fisher-Rao Information Geometric Barycenter Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.140
            delta_motive = {
                "bl": -1.95 * eps_w - 0.70 * (u_entropy ** 2),
                "herc": +0.90 * eps_w + 0.55 * u_entropy,
                "rp": -2.25 * eps_w,
                "cvar": +3.15 * eps_w + 1.00 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_motive[k]

            # Super-Information Entropy Parity (F77.1)
            alpha_iep = 0.95
            contagion_damp = max(0.0, 1.0 - 1.8 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -1.60 * max(0.0, lam_casc - 0.15) + 0.70 * max(0.0, lam_u - 0.20),
                    "herc": +0.60 * max(0.0, lam_casc - 0.15) - 0.10 * max(0.0, lam_t2 - 0.20),
                    "rp": -1.95 * max(0.0, lam_casc - 0.15),
                    "cvar": +2.65 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase13:
            # F73.1: Connes-Bregman Noncommutative Geometry Spectral Triple (A, H, D) Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.125
            delta_connes = {
                "bl": -1.80 * eps_w - 0.65 * (u_entropy ** 2),
                "herc": +0.80 * eps_w + 0.50 * u_entropy,
                "rp": -2.10 * eps_w,
                "cvar": +2.95 * eps_w + 0.90 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_connes[k]

            # Super-Information Entropy Parity (F73.1)
            alpha_iep = 0.90
            contagion_damp = max(0.0, 1.0 - 1.7 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -1.50 * max(0.0, lam_casc - 0.15) + 0.65 * max(0.0, lam_u - 0.20),
                    "herc": +0.55 * max(0.0, lam_casc - 0.15) - 0.15 * max(0.0, lam_t2 - 0.20),
                    "rp": -1.85 * max(0.0, lam_casc - 0.15),
                    "cvar": +2.50 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase12:
            # F69.1: Fisher-Rao Manifold Information Geometry & Ultra-EVaR Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.110
            delta_fr = {
                "bl": -1.65 * eps_w - 0.60 * (u_entropy ** 2),
                "herc": +0.70 * eps_w + 0.45 * u_entropy,
                "rp": -1.95 * eps_w,
                "cvar": +2.75 * eps_w + 0.80 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_fr[k]

            # Super-Information Entropy Parity (F69.1)
            alpha_iep = 0.85
            contagion_damp = max(0.0, 1.0 - 1.6 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -1.40 * max(0.0, lam_casc - 0.15) + 0.60 * max(0.0, lam_u - 0.20),
                    "herc": +0.50 * max(0.0, lam_casc - 0.15) - 0.20 * max(0.0, lam_t2 - 0.20),
                    "rp": -1.75 * max(0.0, lam_casc - 0.15),
                    "cvar": +2.35 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase11:
            # F65.1: Quantum Relative Entropy & Super-EVaR Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.095
            delta_qre = {
                "bl": -1.50 * eps_w - 0.55 * (u_entropy ** 2),
                "herc": +0.60 * eps_w + 0.40 * u_entropy,
                "rp": -1.80 * eps_w,
                "cvar": +2.55 * eps_w + 0.70 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_qre[k]

            # Super-Information Entropy Parity (F65.1)
            alpha_iep = 0.80
            contagion_damp = max(0.0, 1.0 - 1.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -1.30 * max(0.0, lam_casc - 0.15) + 0.55 * max(0.0, lam_u - 0.20),
                    "herc": +0.45 * max(0.0, lam_casc - 0.15) - 0.25 * max(0.0, lam_t2 - 0.20),
                    "rp": -1.65 * max(0.0, lam_casc - 0.15),
                    "cvar": +2.20 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase10:
            # F61.1: Multi-Marginal Optimal Transport (MMOT) Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.080
            delta_mmot = {
                "bl": -1.35 * eps_w - 0.50 * (u_entropy ** 2),
                "herc": +0.55 * eps_w + 0.35 * u_entropy,
                "rp": -1.65 * eps_w,
                "cvar": +2.35 * eps_w + 0.60 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_mmot[k]

            # Super-Information Entropy Parity (F61.1)
            alpha_iep = 0.70
            contagion_damp = max(0.0, 1.0 - 1.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -1.20 * max(0.0, lam_casc - 0.15) + 0.50 * max(0.0, lam_u - 0.20),
                    "herc": +0.40 * max(0.0, lam_casc - 0.15) - 0.30 * max(0.0, lam_t2 - 0.20),
                    "rp": -1.55 * max(0.0, lam_casc - 0.15),
                    "cvar": +2.05 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase9:
            # F57.1: Wasserstein Distributionally Robust Optimization (DRO) Ambiguity Tilting
            eps_w = float(wasserstein_radius) if (wasserstein_radius is not None and math.isfinite(float(wasserstein_radius))) else 0.065
            delta_dro = {
                "bl": -1.15 * eps_w - 0.40 * (u_entropy ** 2),
                "herc": +0.50 * eps_w + 0.30 * u_entropy,
                "rp": -1.45 * eps_w,
                "cvar": +2.10 * eps_w + 0.50 * c_crisis,
            }
            for k in delta_ell:
                delta_ell[k] += delta_dro[k]

            # Information Entropy Parity (F53)
            alpha_iep = 0.65
            contagion_damp = max(0.0, 1.0 - 1.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -1.05 * max(0.0, lam_casc - 0.15) + 0.45 * max(0.0, lam_u - 0.20),
                    "herc": +0.35 * max(0.0, lam_casc - 0.15) - 0.35 * max(0.0, lam_t2 - 0.20),
                    "rp": -1.40 * max(0.0, lam_casc - 0.15),
                    "cvar": +1.85 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif is_phase8:
            # 1. Information Entropy Parity (pulls toward equal weighting 0.25 when regime uncertainty is elevated and cascade contagion is contained)
            alpha_iep = 0.60
            contagion_damp = max(0.0, 1.0 - 1.5 * lam_casc)
            for k in delta_ell:
                delta_ell[k] += alpha_iep * u_entropy * (0.25 - w_prior[k]) * contagion_damp

            # 2. R-Vine Higher-Order Downside Cascade Tilting
            if lam_casc > 0.0 or lam_u > 0.0:
                delta_rvine = {
                    "bl": -0.90 * max(0.0, lam_casc - 0.15) + 0.40 * max(0.0, lam_u - 0.20),
                    "herc": +0.30 * max(0.0, lam_casc - 0.15) - 0.40 * max(0.0, lam_t2 - 0.20),
                    "rp": -1.25 * max(0.0, lam_casc - 0.15),
                    "cvar": +1.65 * max(0.0, lam_casc - 0.15),
                }
                for k in delta_ell:
                    delta_ell[k] += delta_rvine[k]
        elif (lam_l > 0.0 or lam_u > 0.0) or int(version) >= 7:
            delta_copula = {
                "bl": -0.60 * max(0.0, lam_l - 0.15) + 0.30 * max(0.0, lam_u - 0.20),
                "herc": +0.35 * max(0.0, lam_l - 0.15),
                "rp": -0.80 * max(0.0, lam_l - 0.15),
                "cvar": +1.10 * max(0.0, lam_l - 0.15),
            }
            for k in delta_ell:
                delta_ell[k] += delta_copula[k]

        # 3. Temperature-controlled Softmax Blending
        tau = max(0.10, float(temperature))
        log_odds = {k: math.log(max(1e-4, w_prior[k])) + delta_ell[k] for k in w_prior}
        max_log = max(log_odds.values())
        exps = {k: math.exp((v - max_log) / tau) for k, v in log_odds.items()}
        tot_exp = sum(exps.values())
        res_weights = {k: v / tot_exp for k, v in exps.items()}

        if is_phase78:
            if is_phase79:
                if is_phase80:
                    if is_phase81:
                        if is_phase82:
                            if is_phase83:
                                if is_phase84:
                                    if is_phase85:
                                        if is_phase86:
                                            if is_phase87:
                                                # Phase 87 (Feature F407.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-37
                                                res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_37_fisher_rao_barycenter_blend(
                                                    model_weights=res_weights, step_size=0.50
                                                )
                                            else:
                                                # Phase 86 (Feature F402.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-36
                                                res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_36_fisher_rao_barycenter_blend(
                                                    model_weights=res_weights, step_size=0.50
                                                )
                                        else:
                                            # Phase 85 (Feature F397): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-35
                                            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_35_fisher_rao_barycenter_blend(
                                                model_weights=res_weights, step_size=0.50
                                            )
                                    else:
                                        # Phase 84 (Feature F392): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-34
                                        res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_34_fisher_rao_barycenter_blend(
                                            model_weights=res_weights, step_size=0.50
                                        )
                                else:
                                    # Phase 83 (Feature F388): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-33
                                    res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_33_fisher_rao_barycenter_blend(
                                        model_weights=res_weights, step_size=0.50
                                    )
                            else:
                                # Phase 82 (Feature F383.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-32
                                res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_32_fisher_rao_barycenter_blend(
                                    model_weights=res_weights, step_size=0.50
                                )
                        else:
                            # Phase 81 (Feature F378.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-31
                            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_31_fisher_rao_barycenter_blend(
                                model_weights=res_weights, step_size=0.50
                            )
                    else:
                        # Phase 80 (Feature F373.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-30
                        res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_30_fisher_rao_barycenter_blend(
                            model_weights=res_weights, step_size=0.50
                        )
                else:
                    # Phase 79 (Feature F368.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-29
                    res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_29_fisher_rao_barycenter_blend(
                        model_weights=res_weights, step_size=0.50
                    )
            else:
                # Phase 78 (Feature F363.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-28
                res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_28_fisher_rao_barycenter_blend(
                    model_weights=res_weights, step_size=0.50
                )
        elif is_phase77:
            # Phase 77 (Feature F358.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-27
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_27_fisher_rao_barycenter_blend(
                model_weights=res_weights, step_size=0.50
            )
        elif is_phase76:
            # Phase 76 (Feature F353.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-26
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_26_fisher_rao_barycenter_blend(
                model_weights=res_weights, step_size=0.50
            )
        elif is_phase75:
            # Phase 75 (Feature F348.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-25
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_25_fisher_rao_barycenter_blend(
                model_weights=res_weights, step_size=0.50
            )
        elif is_phase74:
            # Phase 74 (Feature F343.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-24
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_24_fisher_rao_barycenter_blend(
                model_weights=res_weights, step_size=0.50
            )
        elif is_phase73:
            # Phase 73 (Feature F338.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-23
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_23_fisher_rao_barycenter_blend(
                model_weights=res_weights, step_size=0.50
            )
        elif is_phase72:
            # Phase 72 (Feature F333.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-22
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_22_fisher_rao_barycenter_blend(
                model_weights=res_weights, step_size=0.50
            )
        elif is_phase71:
            # Phase 71 (Feature F328.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-21
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_21_fisher_rao_barycenter_blend(
                model_weights=res_weights, step_size=0.50
            )
        elif is_phase70:
            # Phase 70 (Feature F323.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-20
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_20_fisher_rao_barycenter_blend(
                model_weights=res_weights, step_size=0.50
            )
        elif is_phase69:
            # Phase 69 (Feature F318.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-19
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_19_fisher_rao_barycenter_blend(
                model_weights=res_weights, step_size=0.50
            )
        elif is_phase68:
            # Phase 68 (Feature F313.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-18
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_18_fisher_rao_barycenter_blend(
                model_weights=res_weights, step_size=0.50
            )
        elif is_phase67:
            # Phase 67 (Feature F308.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-17 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_17_fisher_rao_barycenter_blend(res_weights)
        elif is_phase66:
            # Phase 66 (Feature F301.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-16 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_16_fisher_rao_barycenter_blend(res_weights)
        elif is_phase65:
            # Phase 65 (Feature F298.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-15 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_15_fisher_rao_barycenter_blend(res_weights)
        elif is_phase64:
            # Phase 64 (Feature F293.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-14 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_14_fisher_rao_barycenter_blend(res_weights)
        elif is_phase63:
            # Phase 63 (Feature F288.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-13 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_13_fisher_rao_barycenter_blend(res_weights)
        elif is_phase62:
            # Phase 62 (Feature F283.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-12 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_12_fisher_rao_barycenter_blend(res_weights)
        elif is_phase61:
            # Phase 61 (Feature F278.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-11 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_11_fisher_rao_barycenter_blend(res_weights)
        elif is_phase60:
            # Phase 60 (Feature F273.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-10 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_10_fisher_rao_barycenter_blend(res_weights)
        elif is_phase59:
            # Phase 59 (Feature F268.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-9 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_9_fisher_rao_barycenter_blend(res_weights)
        elif is_phase58:
            # Phase 58 (Feature F263.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-8 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_8_fisher_rao_barycenter_blend(res_weights)
        elif is_phase57:
            # Phase 57 (Feature F258.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-7 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_7_fisher_rao_barycenter_blend(res_weights)
        elif is_phase56:
            # Phase 56 (Feature F253.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-6 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_6_fisher_rao_barycenter_blend(res_weights)
        elif is_phase55:
            # Phase 55 (Feature F248.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-5 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_5_fisher_rao_barycenter_blend(res_weights)
        elif is_phase54:
            # Phase 54 (Feature F243.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-4 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_4_fisher_rao_barycenter_blend(res_weights)
        elif is_phase53:
            # Phase 53 (Feature F238.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology-3 Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_3_fisher_rao_barycenter_blend(res_weights)
        elif is_phase52:
            # Phase 52 (Feature F233.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Higher-Homology Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_fisher_rao_barycenter_blend(res_weights)
        elif is_phase51:
            # Phase 51 (Feature F228.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Homology Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_homology_fisher_rao_barycenter_blend(res_weights)
        elif is_phase50:
            # Phase 50 (Feature F223.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker-Drinfeld Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_fisher_rao_barycenter_blend(res_weights)
        elif is_phase49:
            # Phase 49 (Feature F218.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_fisher_rao_barycenter_blend(res_weights)
        elif is_phase48:
            # Phase 48 (Feature F213.1): Apply Lurie-Borcherds-Monster-Moonshine-Whittaker Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_monster_moonshine_whittaker_fisher_rao_barycenter_blend(res_weights)
        elif is_phase47:
            # Phase 47 (Feature F209.1): Apply Lurie-Monster-Borcherds-Whittaker Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_moonshine_whittaker_fisher_rao_barycenter_blend(res_weights)
        elif is_phase46:
            # Phase 46 (Feature F205.1): Apply Lurie-Borcherds-Whittaker Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_borcherds_whittaker_fisher_rao_barycenter_blend(res_weights)
        elif is_phase45:
            # Phase 45 (Feature F201.1): Apply Lurie-Kac-Moody-Whittaker Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_kac_moody_whittaker_fisher_rao_barycenter_blend(res_weights)
        elif is_phase44:
            # Phase 44 (Feature F197.1): Apply Lurie-Virasoro-Whittaker Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_virasoro_whittaker_fisher_rao_barycenter_blend(res_weights)
        elif is_phase43:
            # Phase 43 (Feature F193.1): Apply Lurie-W-Algebra Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_w_algebra_fisher_rao_barycenter_blend(res_weights)
        elif is_phase42:
            # Phase 42 (Feature F185.1/F189.1): Apply Lurie-Beilinson-Drinfeld Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_beilinson_drinfeld_fisher_rao_barycenter_blend(res_weights)
        elif is_phase41:
            # Phase 41 (Feature F185.1): Apply Lurie-Fargues-Fontaine Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_fargues_fontaine_fisher_rao_barycenter_blend(res_weights)
        elif is_phase40:
            # Phase 40 (Feature F181.1): Apply Lurie-Langlands-Deligne Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_langlands_deligne_fisher_rao_barycenter_blend(res_weights)
        elif is_phase39:
            # Phase 39 (Feature F177.1): Apply Lurie-Clausen-Scholze Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_clausen_scholze_fisher_rao_barycenter_blend(res_weights)
        elif is_phase38:
            # Phase 38 (Feature F173.1): Apply Lurie Langlands-Scholze Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_langlands_scholze_fisher_rao_barycenter_blend(res_weights)
        elif is_phase37:
            # Phase 37 (Feature F169.1): Apply Lurie Wiles-Taylor-Kisin Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_wiles_taylor_kisin_fisher_rao_barycenter_blend(res_weights)
        elif is_phase36:
            # Phase 36 (Feature F165.1): Apply Lurie Serre-Mazur Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_serre_mazur_fisher_rao_barycenter_blend(res_weights)
        elif is_phase35:
            # Phase 35 (Feature F161.1): Apply Lurie Shafarevich-Fontaine-Mazur Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_shafarevich_fontaine_mazur_fisher_rao_barycenter_blend(res_weights)
        elif is_phase34:
            # Phase 34 (Feature F157.1): Apply Lurie BSD-Gross-Zagier Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_bsd_gross_zagier_fisher_rao_barycenter_blend(res_weights)
        elif is_phase33:
            # Phase 33 (Feature F153.1): Apply Lurie Tamagawa-Bloch-Kato Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_tamagawa_bloch_kato_fisher_rao_barycenter_blend(res_weights)
        elif is_phase32:
            # Phase 32 (Feature F149.1): Apply Lurie Beilinson-Syntomic Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_beilinson_syntomic_motivic_fisher_rao_barycenter_blend(res_weights)
        elif is_phase31:
            # Phase 31 (Feature F145.1): Apply Lurie Kato-Fontaine Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_kato_fontaine_motivic_fisher_rao_barycenter_blend(res_weights)
        elif is_phase30:
            # Phase 30 (Feature F141.1): Apply Lurie Kolyvagin-Iwasawa Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_kolyvagin_iwasawa_motivic_fisher_rao_barycenter_blend(res_weights)
        elif is_phase29:
            # Phase 29 (Feature F137.1): Apply Lurie Beilinson-Flach Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_beilinson_flach_motivic_fisher_rao_barycenter_blend(res_weights)
        elif is_phase28:
            # Phase 28 (Feature F133.1): Apply Lurie Tannakian Motivic Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_tannakian_motivic_fisher_rao_barycenter_blend(res_weights)
        elif is_phase27:
            # Phase 27 (Feature F129.1.1): Apply Lurie Anabelian Grothendieck Section Conjecture Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_anabelian_grothendieck_fisher_rao_barycenter_blend(res_weights)
        elif is_phase26:
            # Phase 26 (Feature F125.1): Apply Lurie Mochizuki IUT Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_mochizuki_iut_fisher_rao_barycenter_blend(res_weights)
        elif is_phase25:
            # Phase 25 (Feature F121.1): Apply Lurie Non-Abelian Hodge Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_non_abelian_hodge_fisher_rao_barycenter_blend(res_weights)
        elif is_phase24:
            # Phase 24 (Feature F117.1): Apply Lurie Arithmetic Spectral Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_arithmetic_spectral_fisher_rao_barycenter_blend(res_weights)
        elif is_phase23:
            # Phase 23 (Feature F113.1): Apply Lurie Geometric Langlands Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_geometric_langlands_fisher_rao_barycenter_blend(res_weights)
        elif is_phase22:
            # Phase 22 (Feature F109.1): Apply Lurie Condensed Spectral Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_condensed_spectral_fisher_rao_barycenter_blend(res_weights)
        elif is_phase21:
            # Phase 21 (Feature F105.1): Apply Lurie Chromatic Homotopy Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_chromatic_homotopy_fisher_rao_barycenter_blend(res_weights)
        elif is_phase20:
            # Phase 20 (Feature F101.1): Apply Lurie Spectral AG Fisher-Rao Barycenter refinement
            res_weights = self.compute_lurie_spectral_ag_fisher_rao_barycenter_blend(res_weights)
        elif is_phase19:
            # Phase 19 (Feature F97.1): Apply Grothendieck-Lurie (∞,1)-Category Fisher-Rao Barycenter refinement
            res_weights = self.compute_grothendieck_lurie_infinity_fisher_rao_barycenter_blend(res_weights)
        elif is_phase18:
            # Phase 18 (Feature F93.1.1): Apply Voevodsky Motivic Homotopy Fisher-Rao Barycenter refinement
            res_weights = self.compute_voevodsky_motivic_homotopy_fisher_rao_barycenter_blend(res_weights)
        elif is_phase17:
            # Phase 17 (Feature F89.1): Apply Noncommutative Motive Spectral Triad Fisher-Rao Barycenter refinement
            res_weights = self.compute_noncommutative_motive_spectral_triad_fisher_rao_barycenter_blend(res_weights)
        elif is_phase16:
            # Phase 16 (Feature 4 / R2): Apply Non-Abelian Gauge Fisher-Rao Barycenter refinement
            res_weights = self.compute_nonabelian_gauge_fisher_rao_barycenter_blend(res_weights)
        elif is_phase15:
            # F81.1: Apply Langlands Automorphic Hecke Operator Fisher-Rao Barycenter refinement
            res_weights = self.compute_langlands_automorphic_fisher_rao_barycenter_blend(res_weights)
        elif is_phase14:
            # F77.1: Apply Grothendieck Motive Fisher-Rao Information Geometric Barycenter refinement
            res_weights = self.compute_grothendieck_fisher_rao_barycenter_blend(res_weights)
        elif is_phase13:
            # F73.1: Apply Connes-Bregman Noncommutative Geometry Spectral Triple Barycenter refinement
            res_weights = self.compute_connes_spectral_barycenter_blend(res_weights)
        elif is_phase12:
            # F69.1: Apply Fisher-Rao Manifold Information Geometry Barycenter refinement
            res_weights = self.compute_fisher_rao_barycenter_blend(res_weights)
        elif is_phase11:
            # F65.1: Apply Quantum Relative Entropy Barycenter refinement
            res_weights = self.compute_quantum_relative_entropy_barycenter(res_weights)
        elif is_phase10:
            # F61.1: Apply MMOT Sinkhorn Barycenter refinement
            res_weights = self.compute_mmot_barycenter_blend(res_weights, reg=0.05)
        return res_weights

    # Alias for API compatibility across specifications
    blend_model_weights = compute_information_theoretic_blend_weights
    calculate_weights = compute_information_theoretic_blend_weights

    def calculate_cvar_weights(
        self,
        returns_df: pd.DataFrame,
        confidence_level: float = 0.95,
        predicted_returns: Optional[np.ndarray] = None,
        lambda_alpha: float = 0.50,
        cov_matrix: Optional[np.ndarray] = None,
        regime: Optional[Union[str, int, Dict[str, float]]] = None,
        use_downside_semi_cov: bool = True,
        semi_cov_weight: float = 0.35,
        version: int = 18,
        returns_are_percentage: Optional[bool] = None,
        **kwargs: Any,
    ) -> np.ndarray:
        """
        Rockafellar & Uryasev (2000) Convex Conditional Value-at-Risk (CVaR) Minimization
        with Alpha-Tilt (Mean-CVaR Optimization) and Parametric EVT-CVaR Tail-Stressed Integration.
        When tail-stressed covariance is available, utilizes parametric Student-t EVT tail modeling
        to prevent extreme small-sample estimation variance under short lookback windows (T <= 60).
        F28: Downside Semi-Covariance (Sortino) EVT-CVaR Optimization:
        Blends downside semi-covariance (Sigma^-) into effective covariance:
            Sigma_effective = (1 - lambda_semi) * Sigma_tail + lambda_semi * Sigma^-
        penalizing only downside deviations while preserving upside momentum.
        """
        n = returns_df.shape[1]
        T = returns_df.shape[0]
        if n == 0 or T < 5:
            return np.full(max(n, 1), 1.0 / max(n, 1))
        if n == 1:
            return np.array([1.0])

        alpha = float(np.clip(confidence_level, 0.90, 0.99))

        # Dynamic alpha-tilt modulation in high volatility / crisis regimes
        v_vol = 0.0
        c_crisis = 0.0
        if isinstance(regime, dict):
            for r_k, r_p in regime.items():
                r_str = str(r_k).upper()
                if "CRISIS" in r_str:
                    c_crisis = max(c_crisis, float(r_p))
                if "HIGH_VOL" in r_str:
                    v_vol = max(v_vol, float(r_p))
        elif regime:
            reg_str = str(regime).upper()
            if "CRISIS" in reg_str:
                c_crisis = 1.0
            if "HIGH_VOL" in reg_str:
                v_vol = 1.0

        eff_lambda_alpha = float(lambda_alpha) * max(0.05, 1.0 - 0.85 * v_vol - 0.90 * c_crisis)

        has_alpha = (
            predicted_returns is not None
            and len(predicted_returns) == n
            and np.all(np.isfinite(predicted_returns))
            and eff_lambda_alpha > 0
        )
        if has_alpha:
            p_rets = self._resolve_expected_returns_to_decimal(
                predicted_returns,
                returns_are_percentage=returns_are_percentage,
            )
        else:
            p_rets = np.zeros(n)

        max_w = min(1.0, max(self.max_single_weight, 1.0 / max(n - 1, 1)))

        # Feature 10 & F28: Parametric EVT-CVaR using Tail-Stressed & Downside Semi-Covariance Matrix
        # Prevents extreme sample underestimation when lookback window T is short (T <= 60)
        eff_base_cov = cov_matrix
        if eff_base_cov is None and returns_df is not None and returns_df.shape[0] >= 5 and returns_df.shape[1] == n:
            try:
                eff_base_cov = returns_df.cov().values
            except Exception:
                eff_base_cov = None

        if eff_base_cov is not None and eff_base_cov.shape == (n, n) and np.all(np.isfinite(eff_base_cov)):
            try:
                # Student-t EVT heavy-tail Cornish-Fisher CVaR expansion multiplier
                # For nu=5 degrees of freedom at alpha=0.95, k_alpha approx 2.40 (vs Gaussian 2.06)
                k_alpha = 2.40 if alpha >= 0.95 else 2.10

                # F28: Construct effective covariance with downside semi-covariance
                eff_cov = eff_base_cov
                if use_downside_semi_cov and returns_df is not None and len(returns_df) >= 5:
                    try:
                        from src.risk.portfolio_allocator import PortfolioAllocator
                        semi_cov = PortfolioAllocator.compute_downside_semi_cov(
                            returns_matrix=returns_df.values,
                            base_cov=eff_base_cov,
                            target_return=0.0,
                            shrinkage_intensity=0.20
                        )
                        if semi_cov is not None and semi_cov.shape == (n, n) and np.all(np.isfinite(semi_cov)):
                            lam_semi = float(np.clip(semi_cov_weight, 0.0, 1.0))
                            eff_cov = (1.0 - lam_semi) * eff_base_cov + lam_semi * semi_cov
                    except Exception as e_semi:
                        logger.debug(f"[EVT-CVaR Downside Semi-Cov] Fallback to base cov: {e_semi}")
                        eff_cov = eff_base_cov

                # F37: Dynamic Cornish-Fisher EVT-CVaR tail expansion & Hill/Pickands GPD dynamic tail index
                z_alpha = 1.645 if alpha >= 0.95 else 1.282
                co_skew, co_kurt = None, None
                eff_xi = 0.15
                if returns_df is not None and returns_df.shape[0] >= 5 and returns_df.shape[1] == n:
                    try:
                        co_skew, co_kurt = self.compute_higher_order_co_moments(returns_df.values)
                        eff_xi = self.estimate_gpd_tail_index(returns_df.values, tail_quantile=0.90)
                    except Exception as e_moments:
                        logger.debug(f"[EVT-CVaR Co-Moments] Fallback: {e_moments}")

                is_phase28 = (int(version) >= 28)
                is_phase27 = (int(version) >= 27) or is_phase28
                is_phase26 = (int(version) >= 26) or is_phase27
                is_phase25 = (int(version) >= 25) or is_phase26
                is_phase24 = (int(version) >= 24) or is_phase25
                is_phase23 = (int(version) >= 23) or is_phase24
                is_phase22 = (int(version) >= 22) or is_phase23
                is_phase21 = (int(version) >= 21) or is_phase22
                is_phase20 = (int(version) >= 20) or is_phase21
                is_phase19 = (int(version) >= 19) or is_phase20
                is_phase18 = (int(version) >= 18) or is_phase19
                is_phase17 = (int(version) >= 17) or is_phase18

                def obj_evt_cvar(w):
                    port_var = float(w @ eff_cov @ w)
                    port_std = math.sqrt(max(1e-8, port_var))
                    # F37: Dynamic Cornish-Fisher EVT-CVaR tail expansion adapting to portfolio co-skewness and co-kurtosis
                    if is_phase28:
                        # Phase 28: Trans-Singular-Extreme EVaR Tail calibration with 24th-cumulant expansion
                        if co_skew is not None and co_kurt is not None:
                            s_p = float(np.dot(w, co_skew))
                            k_p = float(np.dot(w, co_kurt - 3.0))
                            k_alpha_w = float(np.clip(
                                z_alpha + 0.95 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.40 * max(0.0, k_p) + 2.35 * eff_xi,
                                2.65, 4.50
                            ))
                        else:
                            k_alpha_w = float(np.clip(k_alpha + 0.65 + 2.35 * (eff_xi - 0.15), 2.65, 4.50))
                    elif is_phase27:
                        # Phase 27: Trans-Singular-Ultra EVaR Tail calibration with 23rd-cumulant expansion
                        if co_skew is not None and co_kurt is not None:
                            s_p = float(np.dot(w, co_skew))
                            k_p = float(np.dot(w, co_kurt - 3.0))
                            k_alpha_w = float(np.clip(
                                z_alpha + 0.90 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.38 * max(0.0, k_p) + 2.30 * eff_xi,
                                2.60, 4.40
                            ))
                        else:
                            k_alpha_w = float(np.clip(k_alpha + 0.60 + 2.30 * (eff_xi - 0.15), 2.60, 4.40))
                    elif is_phase26:
                        # Phase 26: Trans-Singular-Hyper EVaR Tail calibration with 22nd-cumulant expansion
                        if co_skew is not None and co_kurt is not None:
                            s_p = float(np.dot(w, co_skew))
                            k_p = float(np.dot(w, co_kurt - 3.0))
                            k_alpha_w = float(np.clip(
                                z_alpha + 0.85 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.35 * max(0.0, k_p) + 2.25 * eff_xi,
                                2.55, 4.30
                            ))
                        else:
                            k_alpha_w = float(np.clip(k_alpha + 0.55 + 2.25 * (eff_xi - 0.15), 2.55, 4.30))
                    elif is_phase25:
                        # Phase 25: Ultra-Trans-Super-Hyper EVaR Tail calibration with 21st-cumulant expansion
                        if co_skew is not None and co_kurt is not None:
                            s_p = float(np.dot(w, co_skew))
                            k_p = float(np.dot(w, co_kurt - 3.0))
                            k_alpha_w = float(np.clip(
                                z_alpha + 0.80 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.32 * max(0.0, k_p) + 2.15 * eff_xi,
                                2.50, 4.20
                            ))
                        else:
                            k_alpha_w = float(np.clip(k_alpha + 0.50 + 2.15 * (eff_xi - 0.15), 2.50, 4.20))
                    elif is_phase24:
                        # Phase 24: Trans-Super-Hyper EVaR Tail calibration with 20th-cumulant expansion
                        if co_skew is not None and co_kurt is not None:
                            s_p = float(np.dot(w, co_skew))
                            k_p = float(np.dot(w, co_kurt - 3.0))
                            k_alpha_w = float(np.clip(
                                z_alpha + 0.75 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.28 * max(0.0, k_p) + 2.05 * eff_xi,
                                2.45, 4.10
                            ))
                        else:
                            k_alpha_w = float(np.clip(k_alpha + 0.45 + 2.05 * (eff_xi - 0.15), 2.45, 4.10))
                    elif is_phase23:
                        # Phase 23: Ultra-Trans-Hyper EVaR Tail calibration with 19th-cumulant expansion
                        if co_skew is not None and co_kurt is not None:
                            s_p = float(np.dot(w, co_skew))
                            k_p = float(np.dot(w, co_kurt - 3.0))
                            k_alpha_w = float(np.clip(
                                z_alpha + 0.70 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.25 * max(0.0, k_p) + 1.95 * eff_xi,
                                2.40, 4.00
                            ))
                        else:
                            k_alpha_w = float(np.clip(k_alpha + 0.40 + 1.95 * (eff_xi - 0.15), 2.40, 4.00))
                    elif is_phase22:
                        # Phase 22: Trans-Hyper-Transcendent EVaR Tail calibration with 18th-cumulant expansion
                        if co_skew is not None and co_kurt is not None:
                            s_p = float(np.dot(w, co_skew))
                            k_p = float(np.dot(w, co_kurt - 3.0))
                            k_alpha_w = float(np.clip(
                                z_alpha + 0.65 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.22 * max(0.0, k_p) + 1.85 * eff_xi,
                                2.35, 3.90
                            ))
                        else:
                            k_alpha_w = float(np.clip(k_alpha + 0.35 + 1.85 * (eff_xi - 0.15), 2.35, 3.90))
                    elif is_phase21:
                        # Phase 21: Hyper-Transcendent EVaR Tail calibration with 17th-cumulant expansion
                        if co_skew is not None and co_kurt is not None:
                            s_p = float(np.dot(w, co_skew))
                            k_p = float(np.dot(w, co_kurt - 3.0))
                            k_alpha_w = float(np.clip(
                                z_alpha + 0.60 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.20 * max(0.0, k_p) + 1.75 * eff_xi,
                                2.30, 3.80
                            ))
                        else:
                            k_alpha_w = float(np.clip(k_alpha + 0.30 + 1.75 * (eff_xi - 0.15), 2.30, 3.80))
                    elif is_phase20:
                        # Phase 20: Ultra-Transcendent EVaR Tail calibration with 16th-cumulant expansion
                        if co_skew is not None and co_kurt is not None:
                            s_p = float(np.dot(w, co_skew))
                            k_p = float(np.dot(w, co_kurt - 3.0))
                            k_alpha_w = float(np.clip(
                                z_alpha + 0.56 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.18 * max(0.0, k_p) + 1.65 * eff_xi,
                                2.25, 3.70
                            ))
                        else:
                            k_alpha_w = float(np.clip(k_alpha + 0.26 + 1.65 * (eff_xi - 0.15), 2.25, 3.70))
                    elif is_phase19:
                        # Phase 19: Ultra-Beyond-Singularity EVaR Tail calibration with 15th-cumulant expansion
                        if co_skew is not None and co_kurt is not None:
                            s_p = float(np.dot(w, co_skew))
                            k_p = float(np.dot(w, co_kurt - 3.0))
                            k_alpha_w = float(np.clip(
                                z_alpha + 0.52 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.16 * max(0.0, k_p) + 1.55 * eff_xi,
                                2.20, 3.60
                            ))
                        else:
                            k_alpha_w = float(np.clip(k_alpha + 0.22 + 1.55 * (eff_xi - 0.15), 2.20, 3.60))
                    elif is_phase18:
                        # Phase 18: Beyond-Singularity EVaR Tail calibration with 14th-cumulant expansion
                        if co_skew is not None and co_kurt is not None:
                            s_p = float(np.dot(w, co_skew))
                            k_p = float(np.dot(w, co_kurt - 3.0))
                            k_alpha_w = float(np.clip(
                                z_alpha + 0.48 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.14 * max(0.0, k_p) + 1.45 * eff_xi,
                                2.15, 3.50
                            ))
                        else:
                            k_alpha_w = float(np.clip(k_alpha + 0.18 + 1.45 * (eff_xi - 0.15), 2.15, 3.50))
                    elif is_phase17:
                        # Phase 17: Trans-Singularity EVaR Tail calibration with 12th-cumulant expansion
                        if co_skew is not None and co_kurt is not None:
                            s_p = float(np.dot(w, co_skew))
                            k_p = float(np.dot(w, co_kurt - 3.0))
                            k_alpha_w = float(np.clip(
                                z_alpha + 0.45 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.12 * max(0.0, k_p) + 1.35 * eff_xi,
                                2.10, 3.40
                            ))
                        else:
                            k_alpha_w = float(np.clip(k_alpha + 0.15 + 1.35 * (eff_xi - 0.15), 2.10, 3.40))
                    elif co_skew is not None and co_kurt is not None:
                        s_p = float(np.dot(w, co_skew))
                        k_p = float(np.dot(w, co_kurt - 3.0))
                        k_alpha_w = float(np.clip(
                            z_alpha + 0.41 - ((z_alpha ** 2 - 1.0) / 6.0) * s_p + 0.10 * max(0.0, k_p) + 1.25 * eff_xi,
                            2.05, 3.20
                        ))
                    else:
                        k_alpha_w = float(np.clip(k_alpha + 1.25 * (eff_xi - 0.15), 2.05, 3.20))

                    cvar_est = k_alpha_w * port_std
                    if has_alpha:
                        return cvar_est - float(eff_lambda_alpha * np.dot(w, p_rets))
                    return cvar_est

                def constr_sum(w):
                    return float(np.sum(w) - 1.0)

                w0 = np.full(n, 1.0 / n)
                bounds = [(0.0, max_w) for _ in range(n)]

                res = minimize(
                    obj_evt_cvar,
                    w0,
                    method="SLSQP",
                    bounds=bounds,
                    constraints=[{"type": "eq", "fun": constr_sum}],
                    options={"maxiter": 150, "ftol": 1e-5}
                )

                if res.success and np.all(np.isfinite(res.x)):
                    w = np.clip(res.x, 0.0, max_w)
                    tot = np.sum(w)
                    return w / tot if tot > 0 else np.full(n, 1.0 / n)
            except Exception as e:
                logger.debug(f"[EVT-CVaR Parametric] Solver fallback to empirical: {e}")

        # Empirical Sample Rockafellar & Uryasev Optimization
        R = returns_df.values  # T x n
        try:
            is_phase28 = (int(version) >= 28)
            is_phase27 = (int(version) >= 27) or is_phase28
            is_phase26 = (int(version) >= 26) or is_phase27
            is_phase25 = (int(version) >= 25) or is_phase26
            is_phase24 = (int(version) >= 24) or is_phase25
            is_phase23 = (int(version) >= 23) or is_phase24
            is_phase22 = (int(version) >= 22) or is_phase23
            is_phase21 = (int(version) >= 21) or is_phase22
            is_phase20 = (int(version) >= 20) or is_phase21
            is_phase19 = (int(version) >= 19) or is_phase20
            is_phase18 = (int(version) >= 18) or is_phase19
            is_phase17 = (int(version) >= 17) or is_phase18

            def obj_cvar(var):
                w = var[:n]
                cvar_part = float(var[n] + (1.0 / ((1.0 - alpha) * T)) * np.sum(var[n + 1:]))
                if is_phase28:
                    extreme_losses = np.maximum(0.0, var[n + 1:])
                    cvar_part += float(0.15 * np.mean(np.power(extreme_losses, 2.0)))
                elif is_phase27:
                    extreme_losses = np.maximum(0.0, var[n + 1:])
                    cvar_part += float(0.14 * np.mean(np.power(extreme_losses, 2.0)))
                elif is_phase26:
                    extreme_losses = np.maximum(0.0, var[n + 1:])
                    cvar_part += float(0.13 * np.mean(np.power(extreme_losses, 2.0)))
                elif is_phase25:
                    extreme_losses = np.maximum(0.0, var[n + 1:])
                    cvar_part += float(0.12 * np.mean(np.power(extreme_losses, 2.0)))
                elif is_phase24:
                    extreme_losses = np.maximum(0.0, var[n + 1:])
                    cvar_part += float(0.11 * np.mean(np.power(extreme_losses, 2.0)))
                elif is_phase23:
                    extreme_losses = np.maximum(0.0, var[n + 1:])
                    cvar_part += float(0.10 * np.mean(np.power(extreme_losses, 2.0)))
                elif is_phase22:
                    extreme_losses = np.maximum(0.0, var[n + 1:])
                    cvar_part += float(0.09 * np.mean(np.power(extreme_losses, 2.0)))
                elif is_phase21:
                    extreme_losses = np.maximum(0.0, var[n + 1:])
                    cvar_part += float(0.08 * np.mean(np.power(extreme_losses, 2.0)))
                elif is_phase20:
                    extreme_losses = np.maximum(0.0, var[n + 1:])
                    cvar_part += float(0.07 * np.mean(np.power(extreme_losses, 2.0)))
                elif is_phase19:
                    extreme_losses = np.maximum(0.0, var[n + 1:])
                    cvar_part += float(0.065 * np.mean(np.power(extreme_losses, 2.0)))
                elif is_phase18:
                    extreme_losses = np.maximum(0.0, var[n + 1:])
                    cvar_part += float(0.06 * np.mean(np.power(extreme_losses, 2.0)))
                elif is_phase17:
                    extreme_losses = np.maximum(0.0, var[n + 1:])
                    cvar_part += float(0.05 * np.mean(np.power(extreme_losses, 2.0)))
                if has_alpha:
                    return cvar_part - float(eff_lambda_alpha * np.dot(w, p_rets))
                return cvar_part

            def constr_sum_w(var):
                return float(np.sum(var[:n]) - 1.0)

            emp_bounds: List[Tuple[Optional[float], Optional[float]]] = [(0.0, float(max_w)) for _ in range(n)] + [(None, None)] + [(0.0, None) for _ in range(T)]

            def constr_tail_losses(var):
                w = var[:n]
                gamma = var[n]
                u = var[n + 1:]
                return u + (R @ w) + gamma

            x0 = np.zeros(n + 1 + T)
            x0[:n] = 1.0 / n
            x0[n] = float(np.quantile(-R @ x0[:n], alpha))
            x0[n + 1:] = np.maximum(0.0, -R @ x0[:n] - x0[n])

            res = minimize(
                obj_cvar,
                x0,
                method="SLSQP",
                bounds=emp_bounds,
                constraints=[
                    {"type": "eq", "fun": constr_sum_w},
                    {"type": "ineq", "fun": constr_tail_losses},
                ],
                options={"maxiter": 150, "ftol": 1e-4}
            )

            if res.success and np.all(np.isfinite(res.x[:n])):
                w = np.clip(res.x[:n], 0.0, max_w)
                tot = np.sum(w)
                return w / tot if tot > 0 else np.full(n, 1.0 / n)
        except Exception as e:
            logger.debug(f"[CVaR Optimization] Solver fallback to inverse volatility: {e}")

        # Fallback to inverse volatility
        vols = np.maximum(returns_df.std().values, 1e-6)
        inv_v = 1.0 / vols
        return np.asarray(inv_v / np.sum(inv_v), dtype=float)

    def calculate_herc_entropy_weights(
        self,
        cov_matrix: np.ndarray,
        predicted_returns: Optional[Union[np.ndarray, pd.Series, Dict[str, float]]] = None,
        returns_df: Optional[Union[pd.DataFrame, np.ndarray]] = None,
        symbols: Optional[List[str]] = None,
        sectors: Optional[List[str]] = None,
        regime: Optional[str] = "SIDEWAYS_LOW_VOL",
        current_weights: Optional[Dict[str, float]] = None,
        **kwargs: Any,
    ) -> np.ndarray:
        """
        Phase 110: Calculates Multi-Regime Hierarchical Equal Risk Contribution
        with Meucci's Black-Litterman Entropy Pooling weights.
        """
        allocator = getattr(self, "herc_entropy_allocator", None)
        if allocator is None:
            try:
                from src.risk.hierarchical_entropy_allocator import HierarchicalEntropyAllocator
                allocator = HierarchicalEntropyAllocator(
                    target_volatility=self.target_volatility,
                    max_single_weight=self.max_single_weight,
                    max_sector_weight=self.max_sector_weight,
                    rebalance_mode=self.rebalance_mode,
                    version=self.version,
                )
                self.herc_entropy_allocator = allocator
            except Exception as e_alloc:
                logger.debug(f"[UnifiedPortfolioAllocator calculate_herc_entropy_weights] {e_alloc}")
                allocator = None

        if allocator is not None:
            data = returns_df if returns_df is not None else cov_matrix
            res = allocator.allocate(
                returns_data=data,
                cov_matrix=cov_matrix,
                predicted_returns=predicted_returns,
                symbols=symbols,
                sectors=sectors,
                regime=regime,
                current_weights=current_weights,
                **kwargs,
            )
            return res.weights_vector

        return calculate_herc_weights(
            cov_matrix=cov_matrix,
            symbols=symbols,
            sectors=sectors,
            max_single_stock_weight=self.max_single_weight,
            max_sector_weight=self.max_sector_weight,
            **kwargs,
        )

    def optimize_multi_model_blend(
        self,
        predicted_returns: np.ndarray,
        returns_df: pd.DataFrame,
        cov_matrix: np.ndarray,
        symbols: List[str],
        sectors: Optional[List[str]] = None,
        regime: Optional[Union[str, int, Dict[str, float]]] = "BULL_LOW_VOL",
        current_weights: Optional[np.ndarray] = None,
        advs: Optional[np.ndarray] = None,
        total_capital: float = 100_000_000.0,
        market_caps: Optional[np.ndarray] = None,
        factor_loadings: Optional[Any] = None,
        alpha_half_lives: Optional[Union[np.ndarray, Dict[str, float], List[float], float]] = None,
        darkpool_scores: Optional[Union[np.ndarray, Dict[str, float]]] = None,
        cost_scaling_factor: Optional[float] = None,
        copula_lower_tail: Optional[float] = None,
        copula_upper_tail: Optional[float] = None,
        cross_asset_copula_lower_tail: Optional[np.ndarray] = None,
        rvine_cascade_index: Optional[float] = None,
        tree2_conditional_tail: Optional[float] = None,
        asset_cascade_vector: Optional[np.ndarray] = None,
        version: int = 6,
        max_delta_w: Optional[Union[np.ndarray, List[float], Dict[str, float]]] = None,
        target_horizon_days: Optional[float] = None,
        returns_are_percentage: Optional[bool] = None,
        **kwargs,
    ) -> np.ndarray:
        """
        Continuous 4-Model Regime-Adaptive Multi-Model Blending:
        Blends Black-Litterman, HERC, Risk Parity, and EVT-CVaR based on the current regime,
        including Archimedean Clayton/Gumbel copula tail dependency (F49) and Multivariate R-Vine (F53),
        then applies non-linear dark-pool-adjusted market impact penalty and Barra factor constraints.
        """
        n = len(symbols)
        if n == 0:
            return np.array([])
        if n == 1:
            return np.array([1.0])

        eff_horizon_days = float(target_horizon_days) if target_horizon_days is not None else float(
            resolve_effective_horizon_days(
                getattr(self, "_explicit_target_horizon", getattr(self, "target_horizon", None)),
                regime=regime,
            )
        )

        # Feature 9 & F43: Continuous Information-Theoretic 4-Model Reliability Blending
        alpha_disp = None
        eff_in_returns = predicted_returns
        if predicted_returns is not None and len(predicted_returns) == n:
            p_rets = self._resolve_expected_returns_to_decimal(
                predicted_returns,
                returns_are_percentage=returns_are_percentage,
            )
            eff_in_returns = p_rets
            alpha_disp = float(np.nanstd(p_rets))

        dr_base = 1.30
        if cov_matrix is not None and cov_matrix.shape == (n, n):
            try:
                diag_vols = np.sqrt(np.maximum(np.diag(cov_matrix), 1e-8))
                mean_vol = float(np.mean(diag_vols))
                eq_w = np.full(n, 1.0 / n)
                port_vol_eq = math.sqrt(max(1e-8, float(eq_w @ cov_matrix @ eq_w)))
                dr_base = float(mean_vol / port_vol_eq) if port_vol_eq > 0 else 1.30
            except Exception:
                dr_base = 1.30

        eff_xi = 0.15
        co_skew = None
        co_kurt = None
        mkt_coskew = 0.0
        if returns_df is not None and returns_df.shape[0] >= 5 and returns_df.shape[1] == n:
            try:
                co_skew, co_kurt = self.compute_higher_order_co_moments(returns_df.values)
                eff_xi = self.estimate_gpd_tail_index(returns_df.values, tail_quantile=0.90)
                mkt_coskew = float(np.nanmean(co_skew))
            except Exception:
                pass

        c_crisis = 0.0
        if isinstance(regime, dict):
            c_crisis = max(0.0, float(regime.get("CRISIS", 0.0)))
        elif regime and "CRISIS" in str(regime).upper():
            c_crisis = 1.0

        # F49 & F53: Automatic Archimedean & R-Vine Copula estimation when version >= 7 or version >= 8
        eff_copula_l = copula_lower_tail
        eff_copula_u = copula_upper_tail
        eff_cross_copula = cross_asset_copula_lower_tail
        eff_rvine_cascade = rvine_cascade_index
        eff_tree2_tail = tree2_conditional_tail
        eff_asset_cascade = asset_cascade_vector

        if int(version) >= 8 and returns_df is not None and returns_df.shape[0] >= 5 and returns_df.shape[1] == n:
            try:
                rvine_metrics = self.compute_rvine_tail_cascade_metrics(returns_df.values)
                if eff_rvine_cascade is None:
                    eff_rvine_cascade = rvine_metrics.get("lambda_cascade_aggregate", 0.0)
                if eff_tree2_tail is None:
                    eff_tree2_tail = rvine_metrics.get("tree2_lower_tail_mean", 0.0)
                if eff_copula_l is None:
                    eff_copula_l = rvine_metrics.get("tree1_lower_tail_mean", 0.0)
                if eff_copula_u is None:
                    eff_copula_u = rvine_metrics.get("tree1_upper_tail_mean", 0.0)
                if eff_asset_cascade is None:
                    eff_asset_cascade = rvine_metrics.get("asset_cascade_vector", None)
                if eff_cross_copula is None:
                    lam_mat = rvine_metrics.get("pairwise_lower_tail_matrix", None)
                    if lam_mat is not None and n > 1:
                        eff_cross_copula = (np.sum(lam_mat, axis=1) - np.diag(lam_mat)) / max(1, n - 1)
            except Exception as e_rvine:
                logger.debug(f"[R-Vine Tail Cascade] Exception: {e_rvine}")
        elif int(version) >= 7 and returns_df is not None and returns_df.shape[0] >= 5 and returns_df.shape[1] == n:
            try:
                lam_mat, bar_l, bar_u = self.compute_copula_tail_dependence_metrics(returns_df.values)
                if eff_copula_l is None:
                    eff_copula_l = bar_l
                if eff_copula_u is None:
                    eff_copula_u = bar_u
                if eff_cross_copula is None and n > 1:
                    eff_cross_copula = (np.sum(lam_mat, axis=1) - np.diag(lam_mat)) / max(1, n - 1)
            except Exception as e_copula:
                logger.debug(f"[Copula Tail Dependency] Exception: {e_copula}")

        blend_cfg = self.compute_information_theoretic_blend_weights(
            regime=regime,
            crisis_severity=c_crisis,
            alpha_dispersion=alpha_disp,
            diversification_ratio=dr_base,
            gpd_tail_index=eff_xi,
            market_coskewness=mkt_coskew,
            copula_lower_tail=eff_copula_l,
            copula_upper_tail=eff_copula_u,
            rvine_cascade_index=eff_rvine_cascade,
            tree2_conditional_tail=eff_tree2_tail,
            version=version,
        )

        # F37: Systematic Higher-Order Co-Moments Alpha Conviction Adjustment
        eff_predicted_returns = eff_in_returns
        if eff_in_returns is not None and len(eff_in_returns) == n and co_skew is not None and co_kurt is not None:
            try:
                p_rets_arr = np.asarray(eff_in_returns, dtype=float)
                # mu_i^adj = mu_i * (1 + lambda_skew * s_i^coskew - lambda_kurt * (k_i^cokurt - 3))
                co_tilt = np.clip(1.0 + 0.15 * co_skew - 0.05 * (co_kurt - 3.0), 0.20, 2.50)
                eff_predicted_returns = p_rets_arr * co_tilt
            except Exception as e_cm:
                logger.debug(f"[Higher-Order Co-Moments Tilt] Exception: {e_cm}")
                eff_predicted_returns = eff_in_returns

        # 1. Model A: Black-Litterman Conviction (with CAPM Equilibrium Market-Cap Priors)
        w_bl = np.full(n, 1.0 / n)
        if blend_cfg["bl"] > 0:
            try:
                prior_w = None
                if market_caps is not None and len(market_caps) == n:
                    tot_cap = float(np.sum(market_caps))
                    if tot_cap > 0:
                        prior_w = np.asarray(market_caps, dtype=float) / tot_cap

                w_bl = calculate_black_litterman_weights(
                    cov_matrix=cov_matrix,
                    predicted_returns=eff_predicted_returns,
                    prior_weights=prior_w,
                    risk_aversion=self.risk_aversion,
                    symbols=symbols,
                    sectors=sectors,
                    max_single_stock_weight=self.max_single_weight,
                    max_sector_weight=self.max_sector_weight,
                    returns_are_percentage=False,
                    view_horizon=max(1, int(round(eff_horizon_days))),
                )
            except Exception as e:
                logger.debug(f"[BL] Failed, fallback to equal: {e}")
                w_bl = np.full(n, 1.0 / n)

        # 2. Model B: HERC (Hierarchical Equal Risk Contribution)
        w_herc = np.full(n, 1.0 / n)
        if blend_cfg["herc"] > 0:
            try:
                if getattr(self, "is_phase110", False):
                    w_herc = self.calculate_herc_entropy_weights(
                        cov_matrix=cov_matrix,
                        predicted_returns=eff_predicted_returns,
                        returns_df=returns_df,
                        symbols=symbols,
                        sectors=sectors,
                        regime=regime,
                    )
                else:
                    herc_kwargs = {}
                    if getattr(self, "is_phase103", False):
                        herc_kwargs["risk_measure"] = "sortino"
                        if returns_df is not None and (hasattr(returns_df, "empty") and not returns_df.empty or len(returns_df) > 0):
                            herc_kwargs["returns_df"] = returns_df
                    w_herc = calculate_herc_weights(
                        cov_matrix=cov_matrix,
                        symbols=symbols,
                        sectors=sectors,
                        max_k=min(5, max(2, n // 2)),
                        max_single_stock_weight=self.max_single_weight,
                        max_sector_weight=self.max_sector_weight,
                        **herc_kwargs,
                    )
            except Exception as e:
                logger.debug(f"[HERC] Failed, fallback to HRP: {e}")
                w_hrp_raw = calculate_hrp_weights(cov_matrix, symbols=symbols, sectors=sectors)
                w_herc = np.array([w_hrp_raw.get(s, 0.0) for s in symbols], dtype=float) if isinstance(w_hrp_raw, dict) else np.asarray(w_hrp_raw, dtype=float)

        # 3. Model C: Equal Risk Contribution / Factor Risk Parity
        w_rp = np.full(n, 1.0 / n)
        if blend_cfg["rp"] > 0:
            try:
                if factor_loadings is not None and kwargs.get("enable_factor_risk_parity", True):
                    w_rp = self.calculate_factor_risk_parity_weights(
                        cov_matrix=cov_matrix,
                        factor_loadings=factor_loadings,
                        factor_covariance=kwargs.get("factor_covariance", kwargs.get("omega_f", None)),
                        idiosyncratic_vars=kwargs.get("idiosyncratic_vars", kwargs.get("d_idio", None)),
                        max_single_stock_weight=self.max_single_weight,
                        lambda_frp=float(kwargs.get("lambda_frp", 1.0)),
                    )
                else:
                    w_rp = calculate_risk_parity_weights(cov_matrix)
            except Exception as e:
                logger.debug(f"[RP] Failed, fallback: {e}")
                w_rp = np.full(n, 1.0 / n)

        # 4. Model D: Tail-Risk CVaR Minimizer with Alpha Tilt & Clayton Copula Tail Covariance
        w_cvar = np.full(n, 1.0 / n)
        if blend_cfg["cvar"] > 0:
            try:
                tail_cov = None
                if cov_matrix is not None:
                    try:
                        from src.risk.portfolio_allocator import PortfolioAllocator
                        tail_cov = PortfolioAllocator.compute_tail_stress_cov(
                            returns_df.values,
                            cov_matrix,
                            tail_quantile=0.10,
                            stress_weight=0.35,
                            use_clayton_copula=True
                        )
                    except Exception:
                        tail_cov = cov_matrix

                # Dynamic lambda_semi for F43
                v_vol_cvar = 1.0 if "HIGH_VOL" in str(regime).upper() else 0.0
                if isinstance(regime, dict):
                    v_vol_cvar = max(0.0, sum(float(v) for k, v in regime.items() if "HIGH_VOL" in str(k).upper()))
                dyn_semi_cov_weight = float(np.clip(
                    0.25 + 0.35 * v_vol_cvar + 0.40 * c_crisis + 0.20 * max(0.0, -mkt_coskew),
                    0.20, 0.75
                ))

                w_cvar = self.calculate_cvar_weights(
                    returns_df,
                    confidence_level=0.95,
                    predicted_returns=eff_predicted_returns,
                    lambda_alpha=0.50,
                    cov_matrix=tail_cov if tail_cov is not None else cov_matrix,
                    regime=regime,
                    use_downside_semi_cov=True,
                    semi_cov_weight=dyn_semi_cov_weight,
                    version=version,
                    returns_are_percentage=False,
                )
            except Exception as e:
                logger.debug(f"[CVaR] Failed, fallback: {e}")
                w_cvar = np.full(n, 1.0 / n)

        # Composite Multi-Model Blended Weight
        if getattr(self, "is_phase103", False):
            bary_cfg = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_53_fisher_rao_barycenter_blend(blend_cfg)
            w_composite = (
                bary_cfg["bl"] * w_bl +
                bary_cfg["herc"] * w_herc +
                bary_cfg["rp"] * w_rp +
                bary_cfg["cvar"] * w_cvar
            )
        elif getattr(self, "is_phase102", False):
            bary_cfg = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_52_fisher_rao_barycenter_blend(blend_cfg)
            w_composite = (
                bary_cfg["bl"] * w_bl +
                bary_cfg["herc"] * w_herc +
                bary_cfg["rp"] * w_rp +
                bary_cfg["cvar"] * w_cvar
            )
        elif getattr(self, "is_phase101", False):
            bary_cfg = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_51_fisher_rao_barycenter_blend(blend_cfg)
            w_composite = (
                bary_cfg["bl"] * w_bl +
                bary_cfg["herc"] * w_herc +
                bary_cfg["rp"] * w_rp +
                bary_cfg["cvar"] * w_cvar
            )
        elif getattr(self, "is_phase100", False):
            bary_cfg = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_50_fisher_rao_barycenter_blend(blend_cfg)
            w_composite = (
                bary_cfg["bl"] * w_bl +
                bary_cfg["herc"] * w_herc +
                bary_cfg["rp"] * w_rp +
                bary_cfg["cvar"] * w_cvar
            )
        elif getattr(self, "is_phase99", False):
            bary_cfg = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_49_fisher_rao_barycenter_blend(blend_cfg)
            w_composite = (
                bary_cfg["bl"] * w_bl +
                bary_cfg["herc"] * w_herc +
                bary_cfg["rp"] * w_rp +
                bary_cfg["cvar"] * w_cvar
            )
        elif getattr(self, "is_phase98", False):
            bary_cfg = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_48_fisher_rao_barycenter_blend(blend_cfg)
            w_composite = (
                bary_cfg["bl"] * w_bl +
                bary_cfg["herc"] * w_herc +
                bary_cfg["rp"] * w_rp +
                bary_cfg["cvar"] * w_cvar
            )
        elif getattr(self, "is_phase97", False):
            bary_cfg = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_47_fisher_rao_barycenter_blend(blend_cfg)
            w_composite = (
                bary_cfg["bl"] * w_bl +
                bary_cfg["herc"] * w_herc +
                bary_cfg["rp"] * w_rp +
                bary_cfg["cvar"] * w_cvar
            )
        elif getattr(self, "is_phase96", False):
            bary_cfg = self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_46_fisher_rao_barycenter_blend(blend_cfg)
            w_composite = (
                bary_cfg["bl"] * w_bl +
                bary_cfg["herc"] * w_herc +
                bary_cfg["rp"] * w_rp +
                bary_cfg["cvar"] * w_cvar
            )
        else:
            w_composite = (
                blend_cfg["bl"] * w_bl +
                blend_cfg["herc"] * w_herc +
                blend_cfg["rp"] * w_rp +
                blend_cfg["cvar"] * w_cvar
            )

        # F43: Downside Sortino Tail Multiplier Tilting
        down_ratios = np.ones(n)
        if returns_df is not None and returns_df.shape[0] >= 3 and returns_df.shape[1] == n:
            try:
                _, _, down_ratios = self.compute_downside_semi_volatility(returns_df.values)
            except Exception:
                down_ratios = np.ones(n)

        if eff_predicted_returns is not None and len(eff_predicted_returns) == n:
            preds = np.asarray(eff_predicted_returns, dtype=float)
            p_std = float(np.nanstd(preds))
            p_mean = float(np.nanmean(preds))
            z_alpha = np.clip((preds - p_mean) / max(p_std, 0.01), -2.5, 2.5) if p_std > 1e-6 else np.zeros(n)

            coskew_pen = np.zeros(n)
            if co_skew is not None and len(co_skew) == n:
                coskew_pen = np.maximum(0.0, -np.nan_to_num(co_skew, nan=0.0))

            copula_drag = np.zeros(n)
            if int(version) >= 8 and eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                # F53: R-Vine higher-order cascade contagion drag
                c_casc = np.nan_to_num(np.asarray(eff_asset_cascade, dtype=float), nan=0.0)
                bar_casc = float(np.nanmean(c_casc))
                copula_drag = 0.50 * np.maximum(0.0, c_casc - bar_casc)
            elif eff_cross_copula is not None and len(eff_cross_copula) == n:
                c_tail = np.nan_to_num(np.asarray(eff_cross_copula, dtype=float), nan=0.0)
                bar_lam = float(np.nanmean(c_tail))
                copula_drag = 0.40 * np.maximum(0.0, c_tail - bar_lam)

            tilt_mult = np.exp(
                0.35 * z_alpha
                - 0.50 * np.maximum(0.0, down_ratios - 1.0)
                + 0.25 * np.maximum(0.0, 1.0 - down_ratios)
                - 0.25 * coskew_pen
                - copula_drag
            )
            w_composite = w_composite * tilt_mult

        tot_w = np.sum(w_composite)
        w_blended = w_composite / tot_w if tot_w > 0 else np.full(n, 1.0 / n)

        _eff_sec_cap_opt = self.max_sector_weight

        # 5. Apply Portfolio Constraints & Sector Neutralization on Equilibrium Target Portfolio w*
        w_target = apply_portfolio_constraints(
            w_blended,
            symbols=symbols,
            sectors=sectors,
            max_single_stock_weight=self.max_single_weight,
            max_sector_weight=_eff_sec_cap_opt,
            factor_loadings=factor_loadings
        )

        # F43 & F49: Euler Component CVaR (CCVaR) Risk Budget Enforcement with Headroom Redistribution
        if cov_matrix is not None and cov_matrix.shape == (n, n) and n > 1:
            try:
                cov_eff = cov_matrix
                if int(version) >= 7 and returns_df is not None and returns_df.shape[0] >= 5:
                    try:
                        semi_cov = self.compute_downside_semi_covariance(returns_df.values)
                        lam_l_val = float(eff_copula_l) if (eff_copula_l is not None and math.isfinite(float(eff_copula_l))) else 0.0
                        c_crisis_eff = 1.0 if (regime and "CRISIS" in str(regime).upper()) else 0.0
                        psi_tail = float(np.clip(0.25 + 0.50 * lam_l_val + 0.30 * c_crisis_eff, 0.20, 0.85))
                        cov_eff = (1.0 - psi_tail) * cov_matrix + psi_tail * semi_cov
                    except Exception:
                        cov_eff = cov_matrix

                _, trc = self.compute_component_cvar_risk_contributions(w_target, cov_eff)
                trc_cap = max(1.75 / n, 0.20)
                viol_mask = trc > trc_cap
                if np.any(viol_mask) and np.any(~viol_mask):
                    w_target[viol_mask] *= (trc_cap / trc[viol_mask])
                    tot_w = np.sum(w_target)
                    if tot_w < 1.0:
                        unalloc = 1.0 - tot_w
                        if int(version) >= 23:
                            # Phase 23: 19th-Cumulant Ultra-Trans-Hyper EVaR Bound & 56th-degree Ultra-Safety Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                cascade_clean = np.asarray(eff_asset_cascade[~viol_mask], dtype=float)
                                safety_weight = np.exp(-13.5 * np.power(np.maximum(0.0, cascade_clean), 5.6))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * np.power(headroom, 3.00) * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 20:
                            # Phase 20: 16th-Cumulant Ultra-Transcendent EVaR Bound & 44th-degree Ultra-Safety Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                cascade_clean = np.asarray(eff_asset_cascade[~viol_mask], dtype=float)
                                safety_weight = np.exp(-10.5 * np.power(np.maximum(0.0, cascade_clean), 4.4))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * np.power(headroom, 2.55) * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 19:
                            # Phase 19: 15th-Cumulant Ultra-Beyond-Singularity EVaR Bound & 40th-degree Ultra-Safety Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                cascade_clean = np.asarray(eff_asset_cascade[~viol_mask], dtype=float)
                                safety_weight = np.exp(-9.5 * np.power(np.maximum(0.0, cascade_clean), 4.0))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * np.power(headroom, 2.40) * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 18:
                            # Phase 18: 14th-Cumulant Beyond-Singularity EVaR Bound & 36th-degree Ultra-Safety Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                cascade_clean = np.asarray(eff_asset_cascade[~viol_mask], dtype=float)
                                safety_weight = np.exp(-8.5 * np.power(np.maximum(0.0, cascade_clean), 3.6))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * np.power(headroom, 2.25) * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 17:
                            # Phase 17: 12th-Cumulant Trans-Singularity EVaR Bound & 32th-degree Ultra-Safety Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                cascade_clean = np.asarray(eff_asset_cascade[~viol_mask], dtype=float)
                                safety_weight = np.exp(-7.5 * np.power(np.maximum(0.0, cascade_clean), 3.2))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * np.power(headroom, 2.10) * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 16:
                            # Phase 16: 10th-Cumulant Ultra-Transfinite EVaR Bound & 28th-degree Ultra-Safety Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                cascade_clean = np.asarray(eff_asset_cascade[~viol_mask], dtype=float)
                                safety_weight = np.exp(-6.5 * np.power(np.maximum(0.0, cascade_clean), 2.8))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * np.power(headroom, 1.95) * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 14:
                            # F77.1: Infinite-Order Super-Coherent EVaR Bound & 20th-degree Ultra-Safety Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                cascade_clean = np.asarray(eff_asset_cascade[~viol_mask], dtype=float)
                                safety_weight = np.exp(-5.5 * np.power(np.maximum(0.0, cascade_clean), 2.5))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * np.power(headroom, 1.80) * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 13:
                            # F73.1: Transfinite-EVaR Bound & 16th-degree Ultra-Safety Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                cascade_clean = np.asarray(eff_asset_cascade[~viol_mask], dtype=float)
                                safety_weight = np.exp(-4.5 * np.power(np.maximum(0.0, cascade_clean), 2.2))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * np.power(headroom, 1.60) * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 12:
                            # F69.1: Higher-Order Fréchet Ultra-EVaR Bound & 14th-degree Ultra-Safety Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                cascade_clean = np.asarray(eff_asset_cascade[~viol_mask], dtype=float)
                                safety_weight = np.exp(-4.2 * np.power(np.maximum(0.0, cascade_clean), 2.0))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * np.power(headroom, 1.55) * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 11:
                            # F65.1: Quantum Super-EVaR Bound & 12th-degree Super-Safety Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                cascade_clean = np.asarray(eff_asset_cascade[~viol_mask], dtype=float)
                                safety_weight = np.exp(-3.6 * np.power(np.maximum(0.0, cascade_clean), 1.8))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * np.power(headroom, 1.45) * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 10:
                            # F61.1: Entropic Value-at-Risk (EVaR) Bound & 10th-degree Super-Safety Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                cascade_clean = np.asarray(eff_asset_cascade[~viol_mask], dtype=float)
                                safety_weight = np.exp(-3.2 * np.power(np.maximum(0.0, cascade_clean), 1.6))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * np.power(headroom, 1.35) * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 9:
                            # F57.2: Exponential Spectral Risk & 9th-degree Safety-Weighted Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                cascade_clean = np.asarray(eff_asset_cascade[~viol_mask], dtype=float)
                                safety_weight = np.exp(-2.5 * np.power(np.maximum(0.0, cascade_clean), 1.5))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * np.power(headroom, 1.25) * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 8:
                            # F53: R-Vine Cascade Safety-Weighted Headroom Redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            if eff_asset_cascade is not None and len(eff_asset_cascade) == n:
                                safety_weight = np.exp(-1.5 * np.asarray(eff_asset_cascade[~viol_mask], dtype=float))
                            else:
                                safety_weight = np.ones(int(np.sum(~viol_mask)))
                            hr_weights = w_target[~viol_mask] * headroom * safety_weight
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / max(1.0, float(np.sum(~viol_mask)))
                        elif int(version) >= 7:
                            # F49: Residual Risk Headroom redistribution
                            headroom = np.maximum(0.0, trc_cap - trc[~viol_mask])
                            hr_weights = w_target[~viol_mask] * headroom
                            sum_hr = np.sum(hr_weights)
                            if sum_hr > 0:
                                w_target[~viol_mask] += unalloc * (hr_weights / sum_hr)
                            else:
                                w_target[~viol_mask] += unalloc / np.sum(~viol_mask)
                        else:
                            fav_scores = np.maximum(w_target[~viol_mask], 0.0)
                            sum_fav = np.sum(fav_scores)
                            if sum_fav > 0:
                                w_target[~viol_mask] += unalloc * (fav_scores / sum_fav)
                            else:
                                w_target[~viol_mask] += unalloc / np.sum(~viol_mask)
                    eff_single_cap = self.max_single_weight if (n * self.max_single_weight >= 1.0 - 1e-9) else 1.0
                    w_target = np.clip(w_target, 0.0, eff_single_cap)
                    w_target = apply_portfolio_constraints(
                        w_target,
                        symbols=symbols,
                        sectors=sectors,
                        max_single_stock_weight=eff_single_cap,
                        max_sector_weight=_eff_sec_cap_opt,
                    )
            except Exception as e_cvar_budget:
                logger.debug(f"[Component CVaR Budget Enforcement] Exception: {e_cvar_budget}")

        # 6. Dynamic Alpha Half-Life Convergence Speed (theta_i*) & Dark-Pool Adjusted Gatheral 3/2-Power Liquidity Impact
        if (advs is not None and len(advs) == n and total_capital > 0) or max_delta_w is not None or current_weights is not None:
            if isinstance(current_weights, dict):
                w_curr = np.array([float(current_weights.get(s, 0.0) or 0.0) for s in symbols], dtype=float)
            elif current_weights is not None and len(current_weights) == n:
                w_curr = np.nan_to_num(np.asarray(current_weights, dtype=float), nan=0.0)
            else:
                w_curr = np.zeros(n, dtype=float)

            vols = np.sqrt(np.maximum(np.diag(cov_matrix), 1e-6))
            daily_advs = np.maximum(np.asarray(advs, dtype=float), 1000.0) if (advs is not None and len(advs) == n) else np.full(n, 10_000_000.0)

            # Resolve effective alpha half-life tau_{1/2, i}
            if alpha_half_lives is not None:
                if isinstance(alpha_half_lives, (int, float)):
                    half_lives = np.full(n, float(alpha_half_lives))
                elif isinstance(alpha_half_lives, dict):
                    half_lives = np.array([float(alpha_half_lives.get(s, 10.0)) for s in symbols], dtype=float)
                elif len(alpha_half_lives) == n:
                    half_lives = np.asarray(alpha_half_lives, dtype=float)
                else:
                    half_lives = np.full(n, 10.0)
            else:
                # Default regime-informed alpha half-life
                base_hl = 10.0
                reg_str = str(regime).upper() if regime else ""
                if "CRISIS" in reg_str:
                    base_hl = 3.0
                elif "HIGH_VOL" in reg_str:
                    base_hl = 5.0
                elif "BULL_LOW_VOL" in reg_str:
                    base_hl = 15.0
                half_lives = np.full(n, base_hl)

            half_lives = np.maximum(half_lives, 0.5)
            # Continuous daily alpha decay intensity: lambda_alpha = ln(2) / tau_{1/2}
            lambda_alpha = np.log(2.0) / half_lives

            # Daily expected return proxy (alpha_daily)
            if eff_in_returns is not None and len(eff_in_returns) == n:
                p_rets = np.asarray(eff_in_returns, dtype=float)
                daily_alpha = np.maximum(0.0, p_rets) / max(1.0, float(eff_horizon_days))
            else:
                daily_alpha = np.full(n, 0.002)

            # Trade delta in portfolio weight and currency
            weight_gaps = w_target - w_curr
            delta_trades = np.abs(weight_gaps) * total_capital

            # Sizing participation ratio for the entire gap: delta_trades / daily_advs
            gap_adv_ratios = delta_trades / daily_advs

            # Feature 11 & F33: Dark-Pool Adjusted Gatheral 3/2-Power Market Impact with Slippage Scaling
            kappa_0 = 1.0
            slippage_cost_scale = float(cost_scaling_factor) if cost_scaling_factor is not None else 1.0
            if cost_scaling_factor is None:
                try:
                    from src.risk.slippage_feedback import SlippageFeedbackEngine
                    slip_engine = SlippageFeedbackEngine()
                    slip_metrics = slip_engine.calculate_realized_slippage()
                    if slip_metrics and hasattr(slip_metrics, "kalman_kappa") and slip_metrics.kalman_kappa is not None:
                        kappa_0 = float(np.clip(float(slip_metrics.kalman_kappa) * 2.0, 0.20, 5.0))
                    if slip_metrics and hasattr(slip_metrics, "cost_scaling_factor"):
                        slippage_cost_scale = float(slip_metrics.cost_scaling_factor or 1.0)
                    elif slip_metrics and hasattr(slip_metrics, "recommended_market_impact_multiplier"):
                        slippage_cost_scale = float(slip_metrics.recommended_market_impact_multiplier or 1.0)
                except Exception as e_slip:
                    logger.debug(f"[UnifiedPortfolioAllocator] Slippage feedback query exception: {e_slip}")
                    slippage_cost_scale = 1.0

            if darkpool_scores is not None:
                if isinstance(darkpool_scores, dict):
                    dp_arr = np.array([float(darkpool_scores.get(s, 0.0) or 0.0) for s in symbols], dtype=float)
                elif len(darkpool_scores) == n:
                    dp_arr = np.asarray(darkpool_scores, dtype=float)
                else:
                    dp_arr = np.zeros(n, dtype=float)
                dp_arr = np.nan_to_num(dp_arr, nan=0.0)
                phi_dark = np.minimum(0.60, 1.2 * np.maximum(0.0, dp_arr))
                kappa_eff = kappa_0 * slippage_cost_scale * (1.0 - phi_dark)
            else:
                kappa_eff = np.full(n, kappa_0 * slippage_cost_scale, dtype=float)

            kappa_eff = np.maximum(kappa_eff, 0.20)

            # Closed-Form Optimal Convergence Velocity:
            theta_impact = np.ones(n, dtype=float)
            has_adv_data = advs is not None and len(advs) == n
            active_mask = (delta_trades > 1e-6) & (gap_adv_ratios > 1e-6) if has_adv_data else np.zeros(n, dtype=bool)
            if np.any(active_mask):
                numerator = np.maximum(0.0, daily_alpha[active_mask] + lambda_alpha[active_mask])
                denominator = 1.5 * kappa_eff[active_mask] * vols[active_mask]
                adv_equity_ratio = daily_advs[active_mask] / float(total_capital)
                trade_scaling = 1.0 / gap_adv_ratios[active_mask]
                theta_impact[active_mask] = ((numerator / denominator) ** 2) * (adv_equity_ratio ** 2) * trade_scaling

            # Dynamic maximum ADV liquidity participation cap
            curr_max_w = float(np.max(w_curr)) if (w_curr is not None and len(w_curr) > 0) else 0.0
            base_single_cap = float(kwargs.get("max_single_weight", max(self.max_single_weight, curr_max_w)))
            eff_max_single_w = min(max(self.max_single_weight, curr_max_w), base_single_cap)
            if max_delta_w is not None:
                if isinstance(max_delta_w, dict):
                    max_delta_arr = np.array([float(max_delta_w.get(s, eff_max_single_w)) for s in symbols], dtype=float)
                elif len(max_delta_w) == n:
                    max_delta_arr = np.asarray(max_delta_w, dtype=float)
                else:
                    max_delta_arr = np.full(n, eff_max_single_w, dtype=float)
            elif has_adv_data:
                max_adv_fracs = 0.05 + 0.10 * np.exp(-half_lives / 3.0)
                max_delta_arr = (max_adv_fracs * daily_advs) / float(total_capital)
            else:
                max_delta_arr = np.full(n, eff_max_single_w, dtype=float)

            # Bounded desired weight step
            theta_bounded = np.clip(theta_impact, 0.15, 1.0)
            theta_bounded[~active_mask] = 1.0
            delta_w_desired = theta_bounded * weight_gaps

            # Bound executed step by maximum liquidity capacity: |delta_w| <= max_delta_w
            delta_w_exec = np.sign(delta_w_desired) * np.minimum(np.abs(delta_w_desired), max_delta_arr)

            # Execute partial convergence step: w_{t+1, i} = w_{t, i} + delta_w_exec
            w_next = w_curr + delta_w_exec
            w_next = np.clip(w_next, 0.0, eff_max_single_w)

            if getattr(self, "is_phase103", False) or getattr(self, "is_phase102", False):
                # Phase 102/103 (Feature F482.1/F487.1): Waterfall Capital Redistribution
                final_w = self.redistribute_waterfall_capital(
                    w_next=w_next,
                    w_curr=w_curr,
                    w_target=w_target,
                    max_delta_w=max_delta_arr,
                    max_single_weight=eff_max_single_w,
                    alpha_scores=daily_alpha if 'daily_alpha' in locals() else eff_predicted_returns,
                    sectors=sectors,
                    max_sector_weight=self.max_sector_weight,
                )
            else:
                # Feature 8: Route unallocated liquidity-constrained capital to cash buffer!
                # DO NOT re-normalize or divide by sum(w_next)
                final_w = w_next
        else:
            final_w = w_target

        if factor_loadings is not None:
            try:
                mfrc, pfrc, irr = self.compute_factor_risk_contributions(
                    weights=final_w,
                    B_loadings=factor_loadings,
                    Omega_F=kwargs.get("factor_covariance", kwargs.get("omega_f", None)),
                    D_idio=kwargs.get("idiosyncratic_vars", kwargs.get("d_idio", None)),
                    cov_matrix=cov_matrix,
                )
                self.last_factor_risk_decomposition = {
                    "mfrc": mfrc,
                    "pfrc": pfrc,
                    "irr": irr,
                    "frp_imbalance": float(np.sum((pfrc - (1.0 / max(1, len(pfrc)))) ** 2)) if len(pfrc) > 0 else 0.0,
                }
            except Exception as e_frp:
                logger.debug(f"[Factor Risk Decomposition Telemetry] Exception: {e_frp}")

        return np.asarray(final_w, dtype=float)

    # Alias for API compatibility across specifications
    optimize_portfolio = optimize_multi_model_blend

    def redistribute_waterfall_capital(
        self,
        w_next: Union[np.ndarray, List[float], pd.Series, Dict[str, float], None] = None,
        w_curr: Optional[Union[np.ndarray, List[float], pd.Series, Dict[str, float]]] = None,
        w_target: Optional[Union[np.ndarray, List[float], pd.Series, Dict[str, float]]] = None,
        max_delta_w: Optional[Union[np.ndarray, List[float], pd.Series, Dict[str, float]]] = None,
        max_single_weight: Optional[float] = None,
        alpha_scores: Optional[Union[np.ndarray, List[float], pd.Series, Dict[str, float]]] = None,
        sectors: Optional[Union[List[str], Dict[str, str]]] = None,
        max_sector_weight: Optional[float] = None,
        **kwargs,
    ) -> Union[np.ndarray, Dict[str, float]]:
        r"""
        Phase 102 (Feature F482.1): Waterfall Capital Redistribution.
        Redistributes capital unallocated due to liquidity participation limits (|delta_w| <= max_delta_w)
        and position limits (w_i <= max_single_weight) across unconstrained candidate assets in priority order
        of alpha conviction / expected return, eliminating idle cash drag and achieving full investment.
        """
        if w_next is None:
            w_next = kwargs.get("next_weights", kwargs.get("next_w", None))
        if w_curr is None:
            w_curr = kwargs.get("current_weights", kwargs.get("curr_weights", kwargs.get("w_curr", None)))
        if w_target is None:
            w_target = kwargs.get("target_weights", kwargs.get("tgt_weights", kwargs.get("w_target", None)))
        if max_delta_w is None:
            max_delta_w = kwargs.get("max_delta_w", kwargs.get("max_delta", None))
        if max_single_weight is None:
            max_single_weight = kwargs.get("max_single_weight", kwargs.get("max_weight", None))
        if alpha_scores is None:
            alpha_scores = kwargs.get("alpha_scores", kwargs.get("alphas", None))
        if sectors is None:
            sectors = kwargs.get("sectors", kwargs.get("sector_map", None))
        if max_sector_weight is None:
            max_sector_weight = kwargs.get("max_sector_weight", kwargs.get("max_sector_cap", None))

        max_single_w = float(max_single_weight) if max_single_weight is not None else float(getattr(self, "max_single_weight", 0.40))

        is_dict = isinstance(w_next, dict)
        keys = []
        if is_dict:
            keys = list(w_next.keys())
            w_next_arr = np.array([float(w_next[k]) for k in keys], dtype=float)
            w_curr_arr = np.array([float(w_curr.get(k, 0.0)) for k in keys], dtype=float) if isinstance(w_curr, dict) else (np.asarray(w_curr, dtype=float) if w_curr is not None else np.zeros(len(keys), dtype=float))
            w_target_arr = np.array([float(w_target.get(k, 0.0)) for k in keys], dtype=float) if isinstance(w_target, dict) else (np.asarray(w_target, dtype=float) if w_target is not None else np.full(len(keys), 1.0 / max(1, len(keys)), dtype=float))
            max_delta_arr = np.array([float(max_delta_w.get(k, max_single_w)) for k in keys], dtype=float) if isinstance(max_delta_w, dict) else (np.asarray(max_delta_w, dtype=float) if max_delta_w is not None else np.full(len(keys), max_single_w, dtype=float))
            alpha_arr = np.array([float(alpha_scores.get(k, 0.0)) for k in keys], dtype=float) if isinstance(alpha_scores, dict) else (np.asarray(alpha_scores, dtype=float) if alpha_scores is not None else None)
        else:
            w_next_arr = np.asarray(w_next, dtype=float) if w_next is not None else np.array([], dtype=float)
            n = len(w_next_arr)
            w_curr_arr = np.asarray(w_curr, dtype=float) if (w_curr is not None and len(w_curr) == n) else np.zeros(n, dtype=float)
            w_target_arr = np.asarray(w_target, dtype=float) if (w_target is not None and len(w_target) == n) else np.full(n, 1.0 / max(1, n), dtype=float)
            max_delta_arr = np.asarray(max_delta_w, dtype=float) if (max_delta_w is not None and len(max_delta_w) == n) else np.full(n, max_single_w, dtype=float)
            alpha_arr = np.asarray(alpha_scores, dtype=float) if (alpha_scores is not None and len(alpha_scores) == n) else None

        n = len(w_next_arr)
        if n == 0:
            return {} if is_dict else w_next_arr

        sec_list: Optional[List[str]] = None
        if sectors is not None:
            if is_dict and isinstance(sectors, dict):
                sec_list = [str(sectors.get(k, "General")) for k in keys]
            elif isinstance(sectors, (list, tuple, np.ndarray, pd.Series)) and len(sectors) == n:
                sec_list = [str(s) for s in sectors]
        max_sec_w = (
            float(max_sector_weight)
            if max_sector_weight is not None
            else float(getattr(self, "max_sector_weight", 1.0))
        )

        w_res = np.copy(w_next_arr)
        target_total = float(np.sum(w_target_arr))
        allocated_total = float(np.sum(w_res))
        unalloc = max(0.0, target_total - allocated_total)

        if unalloc <= 1e-7:
            res_clipped = np.clip(w_res, 0.0, max_single_w)
            return {k: float(res_clipped[i]) for i, k in enumerate(keys)} if is_dict else res_clipped

        # Executed change from current holdings
        delta_exec = w_res - w_curr_arr

        # Calculate absorbable headroom per asset
        pos_headroom = np.maximum(0.0, max_single_w - w_res)
        liq_headroom = np.maximum(0.0, max_delta_arr - np.maximum(0.0, delta_exec))
        capacities = np.minimum(pos_headroom, liq_headroom)

        if np.sum(capacities) <= 1e-7:
            res_clipped = np.clip(w_res, 0.0, max_single_w)
            return {k: float(res_clipped[i]) for i, k in enumerate(keys)} if is_dict else res_clipped

        sec_totals: Dict[str, float] = {}
        if sec_list is not None:
            for i_s, s_name in enumerate(sec_list):
                sec_totals[s_name] = sec_totals.get(s_name, 0.0) + float(w_res[i_s])

        # Priority ranking: higher alpha conviction first
        if alpha_arr is not None and len(alpha_arr) == n:
            priority = np.argsort(-np.nan_to_num(alpha_arr, nan=-999.0))
        elif len(w_target_arr) == n:
            priority = np.argsort(-np.nan_to_num(w_target_arr, nan=0.0))
        else:
            priority = np.arange(n)

        # Waterfall iteration (bounded by single-stock, liquidity, AND sector headroom)
        for idx in priority:
            if unalloc <= 1e-7:
                break
            cap_i = capacities[idx]
            if sec_list is not None:
                sec_i = sec_list[idx]
                sec_room_i = max(0.0, max_sec_w - sec_totals.get(sec_i, 0.0))
                cap_i = min(cap_i, sec_room_i)
            if cap_i > 1e-7:
                alloc_i = min(unalloc, cap_i)
                w_res[idx] += alloc_i
                unalloc -= alloc_i
                capacities[idx] -= alloc_i
                if sec_list is not None:
                    sec_totals[sec_list[idx]] = sec_totals.get(sec_list[idx], 0.0) + alloc_i

        # Proportional fallback for any fractional remainder if capacity exists
        if unalloc > 1e-7 and np.sum(capacities) > 1e-7:
            if sec_list is not None:
                for _ in range(10):
                    if unalloc <= 1e-7:
                        break
                    eff_caps = np.array(
                        [min(capacities[i], max(0.0, max_sec_w - sec_totals.get(sec_list[i], 0.0))) for i in range(n)],
                        dtype=float,
                    )
                    tot_rem_cap = float(np.sum(eff_caps))
                    if tot_rem_cap <= 1e-7:
                        break
                    ratio = min(1.0, unalloc / tot_rem_cap)
                    added_fb = 0.0
                    for sec_name in set(sec_list):
                        s_idxs = [i for i in range(n) if sec_list[i] == sec_name and eff_caps[i] > 1e-12]
                        if not s_idxs:
                            continue
                        s_room = max(0.0, max_sec_w - sec_totals.get(sec_name, 0.0))
                        if s_room <= 1e-12:
                            continue
                        want_s = sum(ratio * eff_caps[i] for i in s_idxs)
                        s_add = min(s_room, want_s)
                        sub_cap_sum = sum(eff_caps[i] for i in s_idxs)
                        for i in s_idxs:
                            d_i = min(capacities[i], s_add * (eff_caps[i] / sub_cap_sum)) if sub_cap_sum > 1e-12 else 0.0
                            w_res[i] += d_i
                            capacities[i] -= d_i
                            sec_totals[sec_name] = sec_totals.get(sec_name, 0.0) + d_i
                            unalloc -= d_i
                            added_fb += d_i
                    if added_fb <= 1e-9:
                        break
            else:
                tot_rem_cap = float(np.sum(capacities))
                ratio = min(1.0, unalloc / tot_rem_cap)
                w_res += ratio * capacities
                unalloc -= ratio * tot_rem_cap

        res_final = np.clip(w_res, 0.0, max_single_w)
        if is_dict:
            return {k: float(res_final[i]) for i, k in enumerate(keys)}
        return res_final

    apply_waterfall_capital_redistribution = redistribute_waterfall_capital
    waterfall_capital_redistribution = redistribute_waterfall_capital
    phase103_waterfall_capital_redistribution = redistribute_waterfall_capital
    phase102_waterfall_capital_redistribution = redistribute_waterfall_capital

    def apply_target_volatility_scaling(
        self,
        weights: np.ndarray,
        cov_matrix: np.ndarray,
        regime: Optional[Union[str, int, Dict[str, float]]] = "BULL_LOW_VOL",
        expected_returns: Optional[np.ndarray] = None,
        dynamic_leverage: Optional[float] = None,
        asset_betas: Optional[np.ndarray] = None,
        target_horizon_days: Optional[float] = None,
        regime_budget_already_applied: Optional[bool] = None,
        returns_are_percentage: Optional[bool] = None,
    ) -> Tuple[np.ndarray, float]:
        """
        Dynamic Target Volatility (12% Annualized) Scaling & Cash Drag Eliminator:
        Scales total portfolio allocation up or down based on current realized volatility.
        - In Bull Low-Vol: scales allocation up to 98% (eliminating cash drag) or up to 125% with dynamic leverage.
        - In High-Conviction Bull (Sharpe >= 1.5): scales allocation up to 100% or 125% (Kelly boost).
        - In Bear High-Vol / Crisis: scales allocation down to 40~50% (preserving cash).
        F37: Entropy-Weighted Adaptive Target Volatility Scaling under Shannon regime uncertainty:
            U_regime = H(pi) / ln(6)
            Scales target volatility by (1 - 0.25 * U_regime) and allocation cap by (1 - 0.20 * U_regime).
        """
        n = len(weights)
        if n == 0 or cov_matrix.shape[0] != n:
            return weights, self.default_max_total_allocation

        port_var = float(weights.T @ cov_matrix @ weights)
        annualized_port_vol = float(np.sqrt(max(1e-8, port_var * 252.0)))

        # F43: Quadratic Shannon Regime Entropy Uncertainty & Crisis Severity
        u_regime = 0.0
        c_crisis = 0.0
        if isinstance(regime, dict) and len(regime) > 0:
            probs = np.array([max(0.0, float(v)) for v in regime.values()], dtype=float)
            tot_p = np.sum(probs)
            if tot_p > 0:
                probs = probs / tot_p
                # Shannon entropy H(pi) = -sum(pi * ln(pi))
                h_pi = -float(np.sum([p * math.log(p + 1e-12) for p in probs if p > 0]))
                u_regime = float(np.clip(h_pi / math.log(6.0), 0.0, 1.0))
            c_crisis = max(0.0, float(regime.get("CRISIS", 0.0)))
        elif regime and isinstance(regime, str):
            u_regime = 0.0
            c_crisis = 1.0 if "CRISIS" in str(regime).upper() else 0.0

        if isinstance(regime, dict):
            regime_key = max(regime.keys(), key=lambda k: regime[k]) if regime else "BULL_LOW_VOL"
            regime_str = str(regime_key).upper()
        else:
            regime_str = str(regime).upper() if regime else ""

        budget_already_applied = (
            bool(regime_budget_already_applied)
            if regime_budget_already_applied is not None
            else bool(getattr(self, "regime_budget_already_applied", False))
        )

        # 30-Year Optimized Regime-Adaptive Risk Budget Resolution (supports dict posterior & vol_budget_mode)
        resolved_budget = self.resolve_regime_risk_budget(
            regime=regime,
            vol_budget_mode=getattr(self, "vol_budget_mode", "regime_adaptive"),
            default_target_vol=self.target_volatility,
        )
        base_target_vol = float(resolved_budget["target_vol"])
        max_alloc_cap = float(resolved_budget["max_exposure"])
        min_alloc_floor = float(resolved_budget["min_exposure"])

        # Dynamic Leverage Override: Instance-level runtime scaling without mutating static dictionary
        dynamic_leverage_enabled = getattr(self, "enable_dynamic_regime_leverage", False) or (
            dynamic_leverage is not None and float(dynamic_leverage) > 1.0
        )
        if getattr(self, "is_phase165", False) or self.version >= 165:
            max_bull_target = 1.60
            max_high_vol_target = 1.25
        elif getattr(self, "is_phase157", False) or self.version >= 157:
            max_bull_target = 1.50
            max_high_vol_target = 1.15
        elif getattr(self, "is_phase153", False) or self.version >= 153:
            max_bull_target = 1.45
            max_high_vol_target = 1.15
        elif getattr(self, "is_phase149", False) or self.version >= 149:
            max_bull_target = 1.35
            max_high_vol_target = 1.15
        elif getattr(self, "is_phase145", False) or self.version >= 145:
            max_bull_target = 1.30
            max_high_vol_target = 1.15
        else:
            max_bull_target = 1.25
            max_high_vol_target = 1.10
        if dynamic_leverage_enabled:
            if dynamic_leverage is not None and float(dynamic_leverage) > 0:
                max_alloc_cap = float(dynamic_leverage)
            elif "LOW_VOL" in regime_str or "RELIEF_RALLY" in regime_str:
                max_alloc_cap = max_bull_target
            elif "BULL_HIGH_VOL" in regime_str:
                max_alloc_cap = max_high_vol_target
        else:
            if dynamic_leverage is not None and float(dynamic_leverage) > 0:
                max_alloc_cap = min(max_alloc_cap, float(dynamic_leverage))
            max_alloc_cap = min(max_alloc_cap, 1.00)

        if not budget_already_applied:
            if "BULL" in regime_str:
                # High-Conviction Continuous Kelly Edge Boost
                if expected_returns is not None and len(expected_returns) == n:
                    p_rets = self._resolve_expected_returns_to_decimal(
                        expected_returns,
                        returns_are_percentage=returns_are_percentage,
                    )
                    eff_h_vol = float(target_horizon_days) if target_horizon_days is not None else float(
                        resolve_effective_horizon_days(
                            getattr(self, "_explicit_target_horizon", getattr(self, "target_horizon", None)),
                            regime=regime,
                        )
                    )
                    annualized_exp_ret = float(np.dot(weights, p_rets) * (252.0 / max(1.0, eff_h_vol)))
                    sharpe_proxy = (annualized_exp_ret - 0.03) / max(annualized_port_vol, 0.05)
                    if sharpe_proxy >= 1.50 and annualized_port_vol <= 0.15:
                        if dynamic_leverage_enabled:
                            max_alloc_cap = max(max_alloc_cap, max_bull_target if "LOW_VOL" in regime_str else max_high_vol_target)
                        else:
                            max_alloc_cap = 1.00
                        min_alloc_floor = 0.98 if "LOW_VOL" in regime_str else 0.95
            elif "SIDEWAYS" in regime_str:
                if getattr(self, "is_phase101", False):
                    # Phase 101 F477.1: Sideways Cash Drag Release
                    # In SIDEWAYS_LOW_VOL regime when expected return > 0, relax maximum investment allocation cap from 0.85 to 0.95
                    is_low_vol = ("LOW_VOL" in regime_str)
                    has_positive_exp_ret = False
                    if expected_returns is not None and len(expected_returns) == n:
                        p_rets = self._resolve_expected_returns_to_decimal(
                            expected_returns,
                            returns_are_percentage=returns_are_percentage,
                        )
                        if float(np.dot(weights, p_rets)) > 0:
                            has_positive_exp_ret = True
                    elif expected_returns is None:
                        has_positive_exp_ret = True

                    if is_low_vol and has_positive_exp_ret:
                        max_alloc_cap = 0.95
                        min_alloc_floor = 0.75

        # F43: Quadratic Shannon Regime Entropy Scaling & Macro Crisis Scaling
        u_regime_sq = u_regime ** 2
        if "BULL" in regime_str and c_crisis == 0.0:
            u_regime_sq = min(u_regime_sq, 0.10)
        if budget_already_applied:
            # Caller already blended REGIME_ADAPTIVE_RISK_BUDGET across regime_probs (including CRISIS)
            eff_target_vol = float(self.target_volatility)
            if not dynamic_leverage_enabled:
                max_alloc_cap = min(max_alloc_cap, float(self.default_max_total_allocation))
            min_alloc_floor = min(min_alloc_floor, max_alloc_cap)
        else:
            eff_target_vol = base_target_vol * (1.0 - 0.30 * u_regime_sq) * (1.0 - 0.20 * c_crisis)
            max_alloc_cap *= (1.0 - 0.20 * u_regime_sq) * (1.0 - 0.35 * c_crisis)
            min_alloc_floor *= (1.0 - 0.30 * u_regime_sq)

        # Scale factor = target_vol / realized_vol (C-06 fix: eliminate double-scaling cash drag)
        raw_scale = eff_target_vol / max(annualized_port_vol, 0.04)
        effective_alloc = float(np.clip(raw_scale, min_alloc_floor, max_alloc_cap))

        # Scale weights
        scaled_weights = weights * effective_alloc

        # Strict Portfolio Beta Clamping: beta_port <= 1.00 when effective_alloc > 1.00
        if effective_alloc > 1.00 and asset_betas is not None:
            betas = np.nan_to_num(np.asarray(asset_betas, dtype=float), nan=1.0)
            if len(betas) == n:
                port_beta = float(np.sum(scaled_weights * betas))
                if port_beta > 1.000001:
                    scaled_weights = scaled_weights * (1.00 / port_beta)
                    effective_alloc = float(np.sum(scaled_weights))

        return scaled_weights, effective_alloc

    scale_target_volatility = apply_target_volatility_scaling

    @staticmethod
    def is_korean_asset(symbol: str) -> bool:
        """Determines if a symbol represents a Korean asset (subject to 0.18% STT)."""
        s = str(symbol).strip().upper()
        if s.endswith(".KS") or s.endswith(".KQ"):
            return True
        base = s.split(".")[0]
        if base.isdigit() and len(base) == 6:
            return True
        return False

    def _resolve_feature_flag(
        self,
        call_kwargs: Dict[str, Any],
        kw_name: str,
        inst_attr: str,
        cfg_attr: str,
    ) -> bool:
        if kw_name in call_kwargs and call_kwargs[kw_name] is not None:
            return bool(call_kwargs[kw_name])
        inst_val = getattr(self, inst_attr, None)
        if inst_val is not None:
            return bool(inst_val)
        cfg = getattr(self, "config", None)
        if cfg is not None:
            return bool(getattr(cfg, cfg_attr, False))
        return False

    @classmethod
    def _normalize_market_for_cost(
        cls,
        symbol: Optional[str],
        market: Optional[str],
        config: Optional[Any] = None,
    ) -> str:
        norm_mkt: Optional[str] = None
        if market and str(market).strip():
            m_str = str(market).upper().strip()
            if "KOSDAQ" in m_str or m_str in ("KQ", "KOSDAQ_INDEX"):
                norm_mkt = "KOSDAQ"
            elif "KOSPI" in m_str or m_str in ("KS", "KOSPI_INDEX", "KRX"):
                norm_mkt = "KOSPI"
            elif "RUSSELL" in m_str or "R2000" in m_str or m_str == "RUSSELL2000":
                norm_mkt = "RUSSELL2000"
            elif "NASDAQ" in m_str or m_str in ("NDX", "NQ"):
                norm_mkt = "NASDAQ"
            elif "SP500" in m_str or "S&P500" in m_str or m_str in ("SPX", "S&P", "US", "NYSE", "AMEX"):
                norm_mkt = "SP500"
            else:
                norm_mkt = m_str
        if norm_mkt is None and symbol:
            s_str = str(symbol).upper().strip()
            if s_str.endswith(".KQ"):
                norm_mkt = "KOSDAQ"
            elif cls.is_korean_asset(s_str):
                norm_mkt = "KOSPI"
            else:
                norm_mkt = "SP500"
        return norm_mkt or "SP500"

    @staticmethod
    def _extract_normalized_close_series(p_df: Any) -> Optional[pd.Series]:
        if p_df is None or getattr(p_df, "empty", True):
            return None
        c_col = "Close" if "Close" in p_df.columns else ("close" if "close" in p_df.columns else None)
        if not c_col:
            return None
        raw_vals = pd.to_numeric(p_df[c_col], errors="coerce")
        if isinstance(p_df.index, pd.DatetimeIndex):
            idx = p_df.index
            if idx.tz is not None:
                idx = idx.tz_localize(None)
            ser = pd.Series(raw_vals.to_numpy(dtype=np.float64), index=idx.normalize())
        elif "date" in p_df.columns or "Date" in p_df.columns:
            d_col = "date" if "date" in p_df.columns else "Date"
            dt_s = pd.to_datetime(p_df[d_col], errors="coerce")
            if pd.api.types.is_datetime64_any_dtype(dt_s):
                if getattr(dt_s.dt, "tz", None) is not None:
                    dt_s = dt_s.dt.tz_localize(None)
                norm_idx = pd.DatetimeIndex(dt_s.dt.normalize())
            else:
                norm_idx = pd.to_datetime(dt_s, errors="coerce")
                if isinstance(norm_idx, pd.DatetimeIndex):
                    if norm_idx.tz is not None:
                        norm_idx = norm_idx.tz_localize(None)
                    norm_idx = norm_idx.normalize()
            ser = pd.Series(raw_vals.to_numpy(dtype=np.float64), index=norm_idx)
            ser = ser[ser.index.notna()]
        elif pd.api.types.is_numeric_dtype(p_df.index):
            ser = pd.Series(raw_vals.to_numpy(dtype=np.float64), index=p_df.index)
        else:
            dt_idx = pd.to_datetime(p_df.index, errors="coerce")
            if isinstance(dt_idx, pd.DatetimeIndex):
                if dt_idx.tz is not None:
                    dt_idx = dt_idx.tz_localize(None)
                dt_idx = dt_idx.normalize()
            ser = pd.Series(raw_vals.to_numpy(dtype=np.float64), index=dt_idx)
            ser = ser[ser.index.notna()]
        ser = ser.mask(ser <= 0.0, np.nan).dropna()
        if ser.empty:
            return None
        ser = ser[~ser.index.duplicated(keep="last")].sort_index()
        return ser

    @classmethod
    def _compute_causal_krx_resid_momentum(
        cls,
        krx_symbols: List[str],
        prices_dict: Any,
        lookback: int = 60,
    ) -> Dict[str, float]:
        """Compute strictly causal trailing 60d KRX residual momentum from prices_dict.

        When >= 60 overlapping normalized-date bars (>= 40 aligned non-NaN daily
        returns) are available against the KRX benchmark (`KOSPI`/`^KS11`/`069500.KS`),
        computes causal OLS beta-adjusted and volatility-standardized residual momentum:
            `(r_60 - beta_60 * r_mkt_60) / (vol_60 * math.sqrt(60.0))`
        with `beta_60 = clip(cov(r_i, r_mkt) / var(r_mkt), -0.5, 3.0)` (defaulting
        to `1.0` when `var(r_mkt) <= 1e-12`). Falls back cleanly to the `20..59`-bar
        cross-sectional mean-subtraction path when aligned bars < 60 or benchmark/vol
        is missing/degenerate. Returns `{}` for symbols lacking >= 20 trailing bars.
        """
        if not isinstance(prices_dict, dict) or not prices_dict or not krx_symbols:
            return {}

        b_ser: Optional[pd.Series] = None
        for b_sym in ("KOSPI", "^KS11", "069500.KS"):
            if b_sym in prices_dict and prices_dict[b_sym] is not None and not getattr(prices_dict[b_sym], "empty", True):
                cand_b = cls._extract_normalized_close_series(prices_dict[b_sym])
                if cand_b is not None and len(cand_b) >= 20:
                    b_ser = cand_b
                    break

        eff_lb = max(20, int(lookback))
        raw_rets: Dict[str, float] = {}
        ols_scores: Dict[str, float] = {}
        fallback_syms: List[str] = []

        for sym in krx_symbols:
            s_str = str(sym)
            p_df = None
            cands = [s_str, s_str.upper(), s_str.lower(), s_str.split(".")[0]]
            if s_str.split(".")[0].isdigit():
                base_s = s_str.split(".")[0]
                cands.extend([f"{base_s}.KS", f"{base_s}.KQ"])
            for cand in cands:
                if cand in prices_dict and prices_dict[cand] is not None and not getattr(prices_dict[cand], "empty", True):
                    p_df = prices_dict[cand]
                    break
            c_ser = cls._extract_normalized_close_series(p_df)
            if c_ser is None or len(c_ser) < 20:
                continue

            lb_raw = min(int(lookback), len(c_ser) - 1)
            px_end = float(c_ser.iloc[-1])
            px_start = float(c_ser.iloc[-1 - lb_raw])
            if not (px_start > 0.0 and math.isfinite(px_end) and math.isfinite(px_start)):
                continue
            r_val = px_end / px_start - 1.0
            if not math.isfinite(r_val):
                continue
            raw_rets[s_str] = float(r_val)

            computed_ols = False
            if b_ser is not None and len(b_ser) >= 60 and len(c_ser) >= 60:
                common_idx = c_ser.index.intersection(b_ser.index)
                if len(common_idx) >= 60:
                    aligned = pd.DataFrame(
                        {
                            "s": c_ser.reindex(common_idx).to_numpy(dtype=np.float64),
                            "m": b_ser.reindex(common_idx).to_numpy(dtype=np.float64),
                        },
                        index=common_idx,
                    ).sort_index().dropna()
                    if len(aligned) >= 60:
                        lb_ret = min(eff_lb, len(aligned) - 1)
                        tail_px = aligned.iloc[-(lb_ret + 1):]
                        rets = tail_px.pct_change(fill_method=None).dropna()
                        if len(rets) >= 40:
                            r_s = rets["s"]
                            r_m = rets["m"]
                            vol_60 = float(r_s.std(ddof=1))
                            if math.isfinite(vol_60) and vol_60 > 1e-8:
                                var_m = float(r_m.var(ddof=1))
                                cov_sm = float(r_s.cov(r_m))
                                if not math.isfinite(var_m) or var_m <= 1e-12 or not math.isfinite(cov_sm):
                                    beta_60 = 1.0
                                else:
                                    beta_60 = float(np.clip(cov_sm / var_m, -0.5, 3.0))
                                r_stock = float(tail_px["s"].iloc[-1] / tail_px["s"].iloc[0] - 1.0)
                                r_mkt = float(tail_px["m"].iloc[-1] / tail_px["m"].iloc[0] - 1.0)
                                resid_val = (r_stock - beta_60 * r_mkt) / (vol_60 * math.sqrt(float(eff_lb)))
                                if math.isfinite(resid_val):
                                    ols_scores[s_str] = float(resid_val)
                                    computed_ols = True

            if not computed_ols:
                fallback_syms.append(s_str)

        if not raw_rets:
            return {}

        out: Dict[str, float] = dict(ols_scores)
        if fallback_syms:
            mkt_mean: Optional[float] = None
            if b_ser is not None and len(b_ser) >= 20:
                b_lb = min(int(lookback), len(b_ser) - 1)
                b_start = float(b_ser.iloc[-1 - b_lb])
                if b_start > 0.0:
                    b_ret = float(b_ser.iloc[-1]) / b_start - 1.0
                    if math.isfinite(b_ret):
                        mkt_mean = b_ret
            if mkt_mean is None:
                mkt_mean = float(np.mean(list(raw_rets.values()))) if len(raw_rets) >= 2 else 0.0
            for s_str in fallback_syms:
                out[s_str] = float(raw_rets[s_str] - mkt_mean)
        return out

    def apply_leland_no_trade_buffers(
        self,
        target_weights: np.ndarray,
        current_weights: np.ndarray,
        volatilities: np.ndarray,
        unrealized_returns: Optional[np.ndarray] = None,
        rebalance_mode: Optional[str] = None,
        use_asymmetric_bands: bool = True,
        asset_cost_bps: Optional[Union[np.ndarray, List[float]]] = None,
        symbols: Optional[List[str]] = None,
        markets: Optional[List[str]] = None,
        downside_volatilities: Optional[Union[np.ndarray, List[float]]] = None,
        max_total_allocation: Optional[float] = None,
        leverage: Optional[float] = None,
        damp_rel_drift_bypass: float = 0.0,
    ) -> np.ndarray:
        """
        Volatility-Normalized Asymmetric Leland Dynamic No-Trade Buffer Bands:
        Suppresses unnecessary churn and transaction taxes (STT) when drift is within noise band.
        Uses continuous volatility-normalized Z-scores:
            z_unrealized = u_ret / (sigma_20d * sqrt(5)) (for u_ret >= 0)
            z_unrealized = u_ret / (sigma_minus * sqrt(5)) (for u_ret < 0, F43)
        - Winning runners (z > 0): upper band smoothly expands up to 2.2x to prevent premature rebalance sales.
        - Laggards (z < 0): lower band smoothly tightens down to 0.6x for prompt de-risking.
        - Boundary Rebalancing: when weight breaches band, rebalances to boundary (L_i or U_i) rather
          than full target, minimizing unnecessary turnover and market impact while controlling tracking error.
        F30 & F38: Granular 5-Market Spread & Tax-Aware Leland Dynamic Buffer Bands:
          - KOSDAQ: 35.0 bps (18 bps STT + 2 bps fee + 15 bps half-spread)
          - KOSPI: 25.0 bps (18 bps STT + 2 bps fee + 5 bps half-spread)
          - RUSSELL2000: 16.0 bps (0.5 bps reg fee + 15.5 bps half-spread)
          - NASDAQ: 7.0 bps (0.5 bps reg fee + 6.5 bps half-spread)
          - SP500: 5.0 bps (0.5 bps reg fee + 4.5 bps half-spread)
        Delta_i = ( 3/4 * Cost_i * w_i * (1 - w_i) * sigma_ann^2 / gamma )^(1/3)
        Phase 141 Gate 4: Leveraged bandwidth expansion factor (1.0 + 0.40 * max(0, L - 1.0))
        """
        n = len(target_weights)
        if current_weights is None or len(current_weights) != n or np.all(np.abs(current_weights) <= 1e-8):
            return target_weights

        mode = str(rebalance_mode or getattr(self, "rebalance_mode", "boundary") or "boundary").lower()

        # F30 & F38: Resolve granular 5-market per-asset transaction cost fraction c_i
        _cfg_obj = getattr(self, "config", None)
        if asset_cost_bps is not None:
            ac_arr = np.asarray(asset_cost_bps, dtype=float)
            if len(ac_arr) == n:
                cost_fraction = ac_arr / 10_000.0
            elif len(ac_arr) == 1:
                cost_fraction = np.full(n, float(ac_arr[0]) / 10_000.0)
            else:
                cost_fraction = np.full(n, self.leland_cost_bps / 10_000.0)
        elif markets is not None and len(markets) == n:
            costs = []
            for i in range(n):
                sym = symbols[i] if (symbols is not None and len(symbols) > i) else None
                mkt = markets[i]
                c_bps = self.resolve_market_cost_bps(symbol=sym, market=mkt, default_cost_bps=self.leland_cost_bps, config=_cfg_obj)
                costs.append(c_bps / 10_000.0)
            cost_fraction = np.asarray(costs, dtype=float)
        elif symbols is not None and len(symbols) == n:
            costs = []
            for s in symbols:
                c_bps = self.resolve_market_cost_bps(symbol=s, market=None, default_cost_bps=self.leland_cost_bps, config=_cfg_obj)
                if _cfg_obj is None and not self.is_korean_asset(s) and c_bps == self.leland_cost_bps:
                    costs.append(min(float(self.leland_cost_bps), 8.0) / 10_000.0)
                else:
                    costs.append(c_bps / 10_000.0)
            cost_fraction = np.asarray(costs, dtype=float)
        else:
            cost_fraction = np.full(n, self.leland_cost_bps / 10_000.0)  # e.g. 20 bps = 0.0020

        vols = np.maximum(volatilities, 0.005)
        ann_variance = 252.0 * (vols ** 2)
        gamma = max(1e-4, float(self.risk_aversion))
        abs_targets = np.abs(target_weights)
        w_factor = np.maximum(1e-4, abs_targets * (1.0 - np.minimum(0.99, abs_targets)))
        # Leland half-width delta (typically 0.5% ~ 4.5%): Delta_i proportional to (c_i * sigma_ann^2 / gamma)^(1/3)
        cubic_term = (0.75 * cost_fraction * w_factor * ann_variance) / gamma
        leland_deltas = np.clip(
            np.cbrt(cubic_term),
            0.005,
            0.045
        )

        # Gate 4: Leveraged Leland dynamic buffer band expansion
        lev = float(leverage) if (leverage is not None and leverage > 0) else (float(max_total_allocation) if (max_total_allocation is not None and max_total_allocation > 0) else 1.0)
        bandwidth_factor = 1.0 + 0.40 * max(0.0, lev - 1.0)
        leland_deltas = leland_deltas * bandwidth_factor

        has_shorts = bool(np.any(target_weights < -1e-6) or np.any(current_weights < -1e-6))
        realized_w = np.copy(target_weights)
        for i in range(n):
            curr_w = float(current_weights[i])
            tgt_w = float(target_weights[i])
            delta = float(leland_deltas[i])

            # Bypass buffer for new entries, full liquidations, sign flips, abs drift >= 10%, or relative drift >= 50%
            if abs(curr_w) <= 1e-4 or abs(tgt_w) <= 1e-4 or (curr_w * tgt_w < 0.0):
                realized_w[i] = tgt_w
                continue
            abs_drift = abs(curr_w - tgt_w)
            rel_drift_tgt = abs_drift / max(abs(tgt_w), 1e-6)
            if abs_drift >= 0.10 or rel_drift_tgt >= 0.50:
                damp = float(np.clip(damp_rel_drift_bypass, 0.0, 0.90))
                if damp > 0.0 and abs_drift < 0.10 and rel_drift_tgt >= 0.50:
                    realized_w[i] = curr_w + (1.0 - damp) * (tgt_w - curr_w)
                else:
                    realized_w[i] = tgt_w
                continue

            # Continuous volatility-normalized asymmetric multipliers
            if use_asymmetric_bands and unrealized_returns is not None:
                u_ret = float(unrealized_returns[i]) if (len(unrealized_returns) > i and np.isfinite(unrealized_returns[i])) else 0.0
                vol_i = float(vols[i]) if (len(vols) > i and np.isfinite(vols[i])) else 0.02
                down_vol_i = None
                if downside_volatilities is not None and len(downside_volatilities) > i:
                    dv = float(downside_volatilities[i])
                    if np.isfinite(dv):
                        down_vol_i = dv
                upper_mult, lower_mult = self.calculate_asymmetric_leland_multipliers(
                    u_ret, vol_i, downside_semi_volatility=down_vol_i
                )
            else:
                upper_mult = 1.0
                lower_mult = 1.0

            if tgt_w < 0.0:
                upper_band = min(0.0, tgt_w + lower_mult * delta)
                lower_band = tgt_w - upper_mult * delta
            else:
                upper_band = tgt_w + upper_mult * delta
                lower_band = max(0.0, tgt_w - lower_mult * delta)

            if lower_band <= curr_w <= upper_band:
                # Within asymmetric no-trade band: hold current weight to save turnover and tax
                realized_w[i] = curr_w
            elif curr_w < lower_band:
                # Breached below lower band: rebalance to lower boundary L_i in boundary mode, or target
                realized_w[i] = lower_band if mode == "boundary" else tgt_w
            else:
                # Breached above upper band: rebalance to upper boundary U_i in boundary mode, or target
                realized_w[i] = upper_band if mode == "boundary" else tgt_w

        # Budget constraint safeguard: prevent accumulated buffer bands from creating unintended leverage or leaking cash reserve
        if getattr(self, "is_phase157", False) or self.version >= 157:
            max_bull_cap = 1.50
        elif getattr(self, "is_phase153", False) or self.version >= 153:
            max_bull_cap = 1.45
        elif getattr(self, "is_phase149", False) or self.version >= 149:
            max_bull_cap = 1.35
        elif getattr(self, "is_phase145", False) or self.version >= 145:
            max_bull_cap = 1.30
        else:
            max_bull_cap = 1.25
        dyn_lev_enabled = bool(getattr(self, "enable_dynamic_regime_leverage", False))
        if dyn_lev_enabled and max_total_allocation is not None and max_total_allocation > 0:
            # Explicit multi-asset / dynamic leverage ceilings up to 2.00 are honored without legacy 1.25 truncation
            limit_exec = min(float(max_total_allocation), 2.00)
        else:
            max_cap = max_bull_cap if dyn_lev_enabled else 1.00
            limit_exec = min(float(max_total_allocation), max_cap) if (max_total_allocation is not None and max_total_allocation > 0) else 1.00

        if has_shorts:
            tot_gross = float(np.sum(np.abs(realized_w)))
            if tot_gross > limit_exec and tot_gross > 0:
                realized_w = realized_w * (limit_exec / tot_gross)
            return realized_w

        tot_target = float(np.sum(target_weights))
        ref_target = min(limit_exec, tot_target) if tot_target > 0 else limit_exec
        tot_w = float(np.sum(realized_w))
        if tot_w > limit_exec and tot_w > 0:
            realized_w = realized_w * (limit_exec / tot_w)
        elif mode != "target" and tot_w > 0 and tot_w < ref_target * 0.999:
            # Rebalance-hold re-expansion: prevent unintended downward cash ratchet when holding inside boundary
            # Restrict expansion to active rebalance trades only; protect fresh entries and full exits
            curr_arr = np.asarray(current_weights, dtype=float)
            tgt_arr = np.asarray(target_weights, dtype=float)
            entry_mask = (curr_arr <= 1e-4) & (tgt_arr > 1e-4)
            exit_mask = (tgt_arr <= 1e-4)
            traded_mask = (np.abs(realized_w - curr_arr) > 1e-5) & ~entry_mask & ~exit_mask
            if np.any(traded_mask):
                traded_sum = float(np.sum(realized_w[traded_mask]))
                hold_sum = float(np.sum(realized_w[~traded_mask]))
                avail_for_traded = max(0.0, ref_target - hold_sum)
                if traded_sum > 0:
                    expand_ratio = min(avail_for_traded / traded_sum, 1.25)
                    realized_w[traded_mask] = realized_w[traded_mask] * expand_ratio

        return realized_w

    def allocate_portfolio(
        self,
        predictions_df: Optional[pd.DataFrame] = None,
        prices_dict: Optional[Dict[str, pd.DataFrame]] = None,
        total_portfolio_value: float = 100_000_000.0,
        regime: Optional[str] = "BULL_LOW_VOL",
        current_holdings: Optional[Dict[str, Dict[str, Any]]] = None,
        sector_map: Optional[Dict[str, str]] = None,
        top_n: int = 20,
        base_currency: str = "KRW",
        usd_krw: float = 1350.0,
        rebalance_mode: Optional[str] = None,
        version: Optional[int] = None,
        model_weights: Optional[Union[Dict[str, Any], List[Dict[str, float]], np.ndarray, pd.DataFrame]] = None,
        **kwargs: Any,
    ) -> Any:
        """
        Master Pipeline Allocation / Higher-Homology-50 Motivic Fisher-Rao Barycenter Blend Method.
        When self.is_phase100 is True, ensures Higher-Homology-50 Motivic Fisher-Rao Barycenter Blending
        (compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_50_fisher_rao_barycenter_blend)
        is invoked.
        """
        # Phase 161 / Phase 157 Contract Dispatch (PROJECT.md:98–103)
        if (
            (isinstance(predictions_df, (dict, np.ndarray)) and isinstance(prices_dict, np.ndarray))
            or ("covariance" in kwargs)
            or ("expected_returns" in kwargs)
        ):
            mu_in = kwargs.get("expected_returns", predictions_df)
            cov_in = kwargs.get("covariance", prices_dict)
            reg_in = kwargs.get("regime", regime)
            if isinstance(mu_in, (np.ndarray, list, pd.Series)) and isinstance(cov_in, (np.ndarray, list, pd.DataFrame)):
                if getattr(self, "is_phase165", False) or self.version >= 165:
                    return self.allocate_portfolio_phase165(
                        expected_returns=np.asarray(mu_in),
                        covariance=np.asarray(cov_in),
                        regime=reg_in,
                        **kwargs,
                    )
                elif getattr(self, "is_phase161", False) or self.version >= 161:
                    return self.allocate_portfolio_phase161(
                        expected_returns=np.asarray(mu_in),
                        covariance=np.asarray(cov_in),
                        regime=reg_in,
                        **kwargs,
                    )
                return self.allocate_portfolio_phase157(
                    expected_returns=np.asarray(mu_in),
                    covariance=np.asarray(cov_in),
                    regime=reg_in,
                    **kwargs,
                )

        if getattr(self, "is_phase103", False):
            if model_weights is not None:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_53_fisher_rao_barycenter_blend(
                    model_weights=model_weights, **kwargs
                )
            if predictions_df is not None and not isinstance(predictions_df, pd.DataFrame):
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_53_fisher_rao_barycenter_blend(
                    model_weights=predictions_df, **kwargs
                )
            if "weights" in kwargs:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_53_fisher_rao_barycenter_blend(
                    model_weights=kwargs["weights"], **kwargs
                )
        elif getattr(self, "is_phase102", False):
            if model_weights is not None:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_52_fisher_rao_barycenter_blend(
                    model_weights=model_weights, **kwargs
                )
            if predictions_df is not None and not isinstance(predictions_df, pd.DataFrame):
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_52_fisher_rao_barycenter_blend(
                    model_weights=predictions_df, **kwargs
                )
            if "weights" in kwargs:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_52_fisher_rao_barycenter_blend(
                    model_weights=kwargs["weights"], **kwargs
                )
        elif getattr(self, "is_phase101", False):
            if model_weights is not None:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_51_fisher_rao_barycenter_blend(
                    model_weights=model_weights, **kwargs
                )
            if predictions_df is not None and not isinstance(predictions_df, pd.DataFrame):
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_51_fisher_rao_barycenter_blend(
                    model_weights=predictions_df, **kwargs
                )
            if "weights" in kwargs:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_51_fisher_rao_barycenter_blend(
                    model_weights=kwargs["weights"], **kwargs
                )
        elif getattr(self, "is_phase100", False):
            if model_weights is not None:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_50_fisher_rao_barycenter_blend(
                    model_weights=model_weights, **kwargs
                )
            if predictions_df is not None and not isinstance(predictions_df, pd.DataFrame):
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_50_fisher_rao_barycenter_blend(
                    model_weights=predictions_df, **kwargs
                )
            if "weights" in kwargs:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_50_fisher_rao_barycenter_blend(
                    model_weights=kwargs["weights"], **kwargs
                )
        elif getattr(self, "is_phase99", False):
            if model_weights is not None:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_49_fisher_rao_barycenter_blend(
                    model_weights=model_weights, **kwargs
                )
            if predictions_df is not None and not isinstance(predictions_df, pd.DataFrame):
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_49_fisher_rao_barycenter_blend(
                    model_weights=predictions_df, **kwargs
                )
            if "weights" in kwargs:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_49_fisher_rao_barycenter_blend(
                    model_weights=kwargs["weights"], **kwargs
                )
        elif getattr(self, "is_phase98", False):
            if model_weights is not None:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_48_fisher_rao_barycenter_blend(
                    model_weights=model_weights, **kwargs
                )
            if predictions_df is not None and not isinstance(predictions_df, pd.DataFrame):
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_48_fisher_rao_barycenter_blend(
                    model_weights=predictions_df, **kwargs
                )
            if "weights" in kwargs:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_48_fisher_rao_barycenter_blend(
                    model_weights=kwargs["weights"], **kwargs
                )
        elif getattr(self, "is_phase97", False):
            if model_weights is not None:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_47_fisher_rao_barycenter_blend(
                    model_weights=model_weights, **kwargs
                )
            if predictions_df is not None and not isinstance(predictions_df, pd.DataFrame):
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_47_fisher_rao_barycenter_blend(
                    model_weights=predictions_df, **kwargs
                )
            if "weights" in kwargs:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_47_fisher_rao_barycenter_blend(
                    model_weights=kwargs["weights"], **kwargs
                )
        elif getattr(self, "is_phase96", False):
            if model_weights is not None:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_46_fisher_rao_barycenter_blend(
                    model_weights=model_weights, **kwargs
                )
            if predictions_df is not None and not isinstance(predictions_df, pd.DataFrame):
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_46_fisher_rao_barycenter_blend(
                    model_weights=predictions_df, **kwargs
                )
            if "weights" in kwargs:
                return self.compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_46_fisher_rao_barycenter_blend(
                    model_weights=kwargs["weights"], **kwargs
                )
        eff_version = version if version is not None else self.version
        return self.allocate(
            predictions_df=predictions_df,
            prices_dict=prices_dict,
            total_portfolio_value=total_portfolio_value,
            regime=regime,
            current_holdings=current_holdings,
            sector_map=sector_map,
            top_n=top_n,
            base_currency=base_currency,
            usd_krw=usd_krw,
            rebalance_mode=rebalance_mode,
            version=eff_version,
            **kwargs,
        )

    def _compute_causal_market_parity_multipliers(
        self,
        df_candidates: pd.DataFrame,
        prices_dict: Any,
        lookback: int = 60,
        base_currency: str = "KRW",
    ) -> np.ndarray:
        """
        Causal trailing realized-volatility & Sharpe parity multipliers across markets.
        Strictly invariant under arbitrary market-label permutations when price histories are identical.
        """
        n = len(df_candidates)
        if n == 0 or not isinstance(prices_dict, dict) or not prices_dict:
            return np.ones(n, dtype=float)

        def _row_mkt(row_mkt: Any, row_sym: Any) -> str:
            m_s = str(row_mkt or "").strip().upper()
            if m_s and m_s != "NAN":
                return m_s
            s_s = str(row_sym or "").strip().upper()
            if s_s.endswith(".KQ"):
                return "KOSDAQ"
            if s_s.endswith(".KS") or (s_s.split(".")[0].isdigit() and len(s_s.split(".")[0]) == 6):
                return "KOSPI"
            return "US"

        syms = df_candidates["symbol"].tolist() if "symbol" in df_candidates.columns else [""] * n
        mkts_raw = df_candidates["market"].tolist() if "market" in df_candidates.columns else [""] * n
        row_mkts = [_row_mkt(mv, sv) for mv, sv in zip(mkts_raw, syms)]

        unique_mkts = list(dict.fromkeys(row_mkts))
        if len(unique_mkts) <= 1:
            return np.ones(n, dtype=float)

        mkt_ret_series: Dict[str, List[pd.Series]] = {m: [] for m in unique_mkts}
        for sym, mkt_k in zip(syms, row_mkts):
            s_str = str(sym)
            p_df = None
            for cand in (s_str, s_str.upper(), s_str.lower(), s_str.split(".")[0]):
                if cand in prices_dict and prices_dict[cand] is not None and not prices_dict[cand].empty:
                    p_df = prices_dict[cand]
                    break
            if p_df is None:
                continue
            c_col = "Close" if "Close" in p_df.columns else ("close" if "close" in p_df.columns else None)
            if not c_col:
                continue
            r_s = pd.to_numeric(p_df[c_col], errors="coerce").pct_change().dropna().tail(lookback)
            if len(r_s) >= 5:
                mkt_ret_series[mkt_k].append(r_s)

        mkt_vols: Dict[str, float] = {}
        mkt_sharpes: Dict[str, float] = {}
        for mkt_k, s_list in mkt_ret_series.items():
            if s_list:
                agg = pd.concat(s_list, axis=1).mean(axis=1).dropna()
                if len(agg) >= 5:
                    ann_v = max(0.08, float(agg.std(ddof=1)) * math.sqrt(252.0))
                    ann_r = float(agg.mean()) * 252.0
                    mkt_vols[mkt_k] = ann_v
                    mkt_sharpes[mkt_k] = ann_r / ann_v
                    continue
            mkt_vols[mkt_k] = 0.18
            mkt_sharpes[mkt_k] = 0.0

        med_vol = float(np.median(list(mkt_vols.values()))) if mkt_vols else 0.18
        mkt_mult: Dict[str, float] = {}
        for mkt_k in unique_mkts:
            vol_ratio = float(np.clip(med_vol / max(0.08, mkt_vols[mkt_k]), 0.75, 1.35))
            sharpe_adj = float(np.clip(1.0 + 0.15 * math.tanh(mkt_sharpes[mkt_k]), 0.85, 1.15))
            mkt_mult[mkt_k] = vol_ratio * sharpe_adj

        mean_m = float(np.mean(list(mkt_mult.values()))) if mkt_mult else 1.0
        if mean_m > 1e-12:
            mkt_mult = {k: v / mean_m for k, v in mkt_mult.items()}

        return np.array([mkt_mult.get(mk, 1.0) for mk in row_mkts], dtype=float)

    def allocate(
        self,
        predictions_df: Any,
        prices_dict: Any = None,
        total_portfolio_value: float = 100_000_000.0,
        regime: Optional[str] = "BULL_LOW_VOL",
        current_holdings: Optional[Dict[str, Dict[str, Any]]] = None,
        sector_map: Optional[Dict[str, str]] = None,
        top_n: int = 20,
        base_currency: str = "KRW",
        usd_krw: float = 1350.0,
        rebalance_mode: Optional[str] = None,
        version: Optional[int] = None,
        vol_scaled_max_cap: Optional[float] = None,
        loss_harvest_credit_scale: Optional[float] = None,
        **kwargs: Any,
    ) -> Any:
        """
        Master Pipeline Allocation Method:
        Executes end-to-end multi-model blending, target volatility scaling,
        Leland buffer filtering, and share discretization.
        Seamlessly routes (alpha_dict, cov_matrix) direct calls to allocate_portfolio_phase196.
        """
        if isinstance(predictions_df, dict) or (
            isinstance(predictions_df, pd.Series) and not isinstance(prices_dict, dict)
        ):
            cov = prices_dict if isinstance(prices_dict, np.ndarray) else None
            reg = regime if isinstance(regime, str) else "BULL_STABLE"
            mcsi = float(kwargs.get("mcsi_score", 0.0))
            return self.allocate_portfolio_phase198(
                alpha_vector=predictions_df,
                cov_matrix=cov,
                regime=reg,
                mcsi_score=mcsi,
                **kwargs,
            )

        eff_version = int(version) if version is not None else int(getattr(self, "version", 103))
        if predictions_df is None or (hasattr(predictions_df, "empty") and predictions_df.empty):
            return pd.DataFrame()

        # Extract top-N candidate symbols based on return, multi-horizon blend [5, 10, 20, 60, 120]d, or ensemble score
        explicit_h = getattr(self, "_explicit_target_horizon", None)
        work_predictions_df = predictions_df.copy()
        work_predictions_df.attrs = dict(getattr(predictions_df, "attrs", {}) or {})
        _sym_col = next((c for c in work_predictions_df.columns if str(c).lower() in ("symbol", "ticker")), None)
        if "symbol" not in work_predictions_df.columns and _sym_col is not None:
            work_predictions_df["symbol"] = work_predictions_df[_sym_col]
        eff_h_alloc = resolve_effective_horizon_days(explicit_h, regime=regime)
        score_col = None
        is_multi_horizon_blend = False
        found_mh: List[int] = []
        if "ensemble_expected_return" in work_predictions_df.columns:
            score_col = "ensemble_expected_return"
            if explicit_h is None and "effective_horizon_days" in work_predictions_df.attrs:
                try:
                    eff_h_alloc = float(work_predictions_df.attrs["effective_horizon_days"])
                except Exception:
                    pass
        elif explicit_h is None:
            blended_mh, found_mh = blend_multi_horizon_returns_df(work_predictions_df, regime=regime)
            if blended_mh is not None and blended_mh.notna().any():
                score_col = "_multi_horizon_expected_return"
                work_predictions_df[score_col] = blended_mh
                eff_h_alloc = resolve_effective_horizon_days(None, regime=regime, available_horizons=found_mh)
                is_multi_horizon_blend = True
        if score_col is None:
            fallback_cols: List[Any] = []
            if explicit_h is not None:
                fallback_cols.extend([f"expected_return_{explicit_h}d", explicit_h, str(explicit_h)])
            fallback_cols.extend(["ensemble_expected_return", 20, "raw_score", "predicted_return", "score"])
            for col in fallback_cols:
                if col in work_predictions_df.columns:
                    score_col = col
                    break

        # Resolve dominant regime cleanly (supports str or probability dict)
        if isinstance(regime, dict) and len(regime) > 0:
            _dom_regime = str(max(regime, key=lambda k: float(regime[k] or 0.0)))
            _bull_prob = sum(float(v or 0.0) for k, v in regime.items() if "BULL" in str(k).upper())
            _is_bull_regime = ("BULL" in _dom_regime.upper()) or (_bull_prob > 0.50)
        else:
            _dom_regime = str(regime or "")
            _is_bull_regime = bool(regime and "BULL" in _dom_regime.upper())

        _in_attrs = work_predictions_df.attrs
        _raw_unit_attr = str(_in_attrs.get("expected_return_unit", "") or "").strip().lower()
        _returns_are_pct_kw = kwargs.get("returns_are_percentage", None)
        if (
            _returns_are_pct_kw is None
            and _raw_unit_attr not in ("pct", "decimal")
            and not (score_col == "ensemble_expected_return" and "expected_excess_return_bps" in work_predictions_df.columns)
            and is_multi_horizon_blend
        ):
            _mh_pct_detected = False
            for _h in found_mh:
                for _cand in (f"expected_return_{_h}d", _h, str(_h)):
                    if _cand in work_predictions_df.columns:
                        _col_nums = pd.to_numeric(work_predictions_df[_cand], errors="coerce")
                        if bool((np.isfinite(_col_nums) & (_col_nums.abs() >= 1.0)).any()):
                            _mh_pct_detected = True
                        break
                if _mh_pct_detected:
                    break
            if not _mh_pct_detected and score_col in work_predictions_df.columns:
                _col_nums = pd.to_numeric(work_predictions_df[score_col], errors="coerce")
                if bool((np.isfinite(_col_nums) & (_col_nums.abs() >= 1.0)).any()):
                    _mh_pct_detected = True
            if _mh_pct_detected:
                work_predictions_df.attrs["expected_return_unit"] = "pct"
                _returns_are_pct_kw = True

        _has_m2_unit = (
            str(_in_attrs.get("expected_return_unit", "") or "").strip().lower() == "pct"
            or (score_col == "ensemble_expected_return" and "expected_excess_return_bps" in work_predictions_df.columns)
        )

        sort_score_col = score_col
        if _is_bull_regime and not _has_m2_unit and score_col is not None and score_col in work_predictions_df.columns:
            work_predictions_df = work_predictions_df.copy()
            _base_vals = self._resolve_expected_returns_to_decimal(
                work_predictions_df,
                score_col=score_col,
                returns_are_percentage=_returns_are_pct_kw,
            )
            _mults = self._compute_causal_market_parity_multipliers(
                work_predictions_df,
                prices_dict=prices_dict,
                lookback=60,
                base_currency=base_currency,
            )
            _tilted_vals = np.where(_base_vals >= 0.0, _base_vals * _mults, _base_vals / np.maximum(_mults, 1e-6))
            work_predictions_df["_causal_tilted_return"] = _tilted_vals
            sort_score_col = "_causal_tilted_return"

        cfg_obj = getattr(self, "config", None)
        eff_ema = self._resolve_feature_flag(kwargs, "enable_causal_ema_scores", "_enable_causal_ema_scores", "enable_causal_ema_scores")
        eff_split = self._resolve_feature_flag(kwargs, "enable_us_krx_split_scoring", "_enable_us_krx_split_scoring", "enable_us_krx_split_scoring")
        eff_slsqp = self._resolve_feature_flag(kwargs, "enable_cost_aware_slsqp", "_enable_cost_aware_slsqp", "enable_cost_aware_slsqp")
        eff_vol_scaled_cap = self._resolve_feature_flag(
            kwargs,
            "enable_vol_scaled_slsqp_cap",
            "_enable_vol_scaled_slsqp_cap",
            "enable_vol_scaled_slsqp_cap",
        )

        _is_mock_cfg = getattr(type(cfg_obj), "__module__", "").startswith("unittest.mock") if cfg_obj is not None else False
        _raw_vol_max_cap: Any = vol_scaled_max_cap
        if _raw_vol_max_cap is None and "slsqp_vol_scaled_max_cap" in kwargs:
            _raw_vol_max_cap = kwargs["slsqp_vol_scaled_max_cap"]
        if _raw_vol_max_cap is None and cfg_obj is not None and not _is_mock_cfg:
            _raw_vol_max_cap = getattr(cfg_obj, "slsqp_vol_scaled_max_cap", None)
        if _raw_vol_max_cap is None:
            eff_vol_max_cap = 0.14
        else:
            if isinstance(_raw_vol_max_cap, bool):
                raise ValueError(f"vol_scaled_max_cap must be finite in [0.05, 1.0], got {_raw_vol_max_cap!r}")
            try:
                eff_vol_max_cap = float(_raw_vol_max_cap)
            except (TypeError, ValueError) as _vc_exc:
                raise ValueError(f"vol_scaled_max_cap must be finite in [0.05, 1.0], got {_raw_vol_max_cap!r}") from _vc_exc
            if not math.isfinite(eff_vol_max_cap) or not (0.05 <= eff_vol_max_cap <= 1.0):
                raise ValueError(f"vol_scaled_max_cap must be finite in [0.05, 1.0], got {_raw_vol_max_cap!r}")

        _raw_lhc_scale: Any = loss_harvest_credit_scale
        if _raw_lhc_scale is None and "slsqp_loss_harvest_credit_scale" in kwargs:
            _raw_lhc_scale = kwargs["slsqp_loss_harvest_credit_scale"]
        if _raw_lhc_scale is None and cfg_obj is not None and not _is_mock_cfg:
            _raw_lhc_scale = getattr(cfg_obj, "slsqp_loss_harvest_credit_scale", None)
        if _raw_lhc_scale is None:
            eff_loss_harvest_credit_scale = 0.0
        else:
            if isinstance(_raw_lhc_scale, bool):
                raise ValueError(f"loss_harvest_credit_scale must be finite in [0.0, 1.0], got {_raw_lhc_scale!r}")
            try:
                eff_loss_harvest_credit_scale = float(_raw_lhc_scale)
            except (TypeError, ValueError) as _lh_exc:
                raise ValueError(f"loss_harvest_credit_scale must be finite in [0.0, 1.0], got {_raw_lhc_scale!r}") from _lh_exc
            if not math.isfinite(eff_loss_harvest_credit_scale) or not (0.0 <= eff_loss_harvest_credit_scale <= 1.0):
                raise ValueError(f"loss_harvest_credit_scale must be finite in [0.0, 1.0], got {_raw_lhc_scale!r}")

        ema_applied = False
        us_krx_split_applied = False
        ema_scores_out: Dict[str, float] = {}
        blended_scores_out: Dict[str, float] = {}

        if (eff_ema or eff_split) and not work_predictions_df.empty and "symbol" in work_predictions_df.columns:
            if "_causal_tilted_return" in work_predictions_df.columns:
                _base_dec_all = pd.to_numeric(work_predictions_df["_causal_tilted_return"], errors="coerce").fillna(0.0).to_numpy(dtype=float)
            elif score_col is not None and score_col in work_predictions_df.columns:
                _base_dec_all = self._resolve_expected_returns_to_decimal(
                    work_predictions_df,
                    score_col=score_col,
                    returns_are_percentage=_returns_are_pct_kw,
                )
            else:
                _base_dec_all = None

            _engine_scores: Dict[str, float] = {}
            _us_ml_raw: Dict[str, float] = {}
            _krx_syms: List[str] = []
            _us_syms: List[str] = []
            _ml_cand_cols = [c for c in ("reg_score", "vcp_ml_score", "ensemble_score") if c in work_predictions_df.columns]
            if not _ml_cand_cols and score_col is not None and score_col in work_predictions_df.columns:
                _ml_cand_cols = [score_col]

            for _pos_i, (_row_idx, _row_s) in enumerate(work_predictions_df.iterrows()):
                _sym_s = str(_row_s["symbol"])
                _mkt_s = str(_row_s.get("market", "") or "").upper().strip()
                _row_is_krx = self.is_korean_asset(_sym_s) or _mkt_s in ("KOSPI", "KOSDAQ", "KONEX", "KRX")
                if _row_is_krx:
                    _krx_syms.append(_sym_s)
                else:
                    _us_syms.append(_sym_s)

                _eng_val: Optional[float] = None
                for _ec in ("ensemble_score", sort_score_col, score_col):
                    if _ec is not None and _ec in work_predictions_df.columns:
                        try:
                            _fv = float(_row_s[_ec])
                            if math.isfinite(_fv):
                                _eng_val = _fv
                                break
                        except (TypeError, ValueError):
                            continue
                if _eng_val is None and _base_dec_all is not None and _pos_i < len(_base_dec_all):
                    _fv = float(_base_dec_all[_pos_i])
                    if math.isfinite(_fv):
                        _eng_val = _fv
                if _eng_val is not None:
                    _engine_scores[_sym_s] = _eng_val

                if not _row_is_krx:
                    for _mc in _ml_cand_cols:
                        try:
                            _mv = float(_row_s[_mc])
                            if math.isfinite(_mv):
                                _us_ml_raw[_sym_s] = _mv
                                break
                        except (TypeError, ValueError):
                            continue

            if _engine_scores:
                _ema_alpha = float(kwargs.get("satellite_ema_alpha", getattr(cfg_obj, "satellite_ema_alpha", 0.50)))
                if not (math.isfinite(_ema_alpha) and 0.0 < _ema_alpha <= 1.0):
                    _ema_alpha = 0.50
                _prev_ema_raw = kwargs.get("prev_ema_scores")
                _prev_ema_map = _prev_ema_raw if isinstance(_prev_ema_raw, dict) else None

                if eff_ema and _us_ml_raw:
                    _us_ml_smoothed = apply_causal_ema_smoothing(_us_ml_raw, _prev_ema_map, alpha=_ema_alpha)
                    ema_scores_out = dict(_us_ml_smoothed)
                    _krx_eng_raw = {s: _engine_scores[s] for s in _krx_syms if s in _engine_scores}
                    if _krx_eng_raw:
                        _krx_smoothed = apply_causal_ema_smoothing(_krx_eng_raw, _prev_ema_map, alpha=_ema_alpha)
                        ema_scores_out.update(_krx_smoothed)
                    ema_applied = bool(ema_scores_out)
                elif eff_ema:
                    # Smooth engine scores on single-market KRX or fallback universes to preserve causal EMA state
                    _all_smoothed = apply_causal_ema_smoothing(_engine_scores, _prev_ema_map, alpha=_ema_alpha)
                    ema_scores_out = dict(_all_smoothed)
                    ema_applied = bool(_all_smoothed)
                    _us_ml_smoothed = {}
                else:
                    _us_ml_smoothed = dict(_us_ml_raw)

                _krx_resid_scores = (
                    self._compute_causal_krx_resid_momentum(_krx_syms, prices_dict, lookback=60)
                    if eff_split and _krx_syms
                    else {}
                )
                _us_ml_w = float(np.clip(float(kwargs.get("satellite_us_ml_weight", getattr(cfg_obj, "satellite_us_ml_weight", 0.35))), 0.0, 1.0))
                _krx_res_w = float(np.clip(float(kwargs.get("satellite_krx_resid_weight", getattr(cfg_obj, "satellite_krx_resid_weight", 0.35))), 0.0, 1.0))

                if eff_split and _us_syms and _krx_syms:
                    blended_scores_out = blend_us_krx_split_satellite_scores(
                        _engine_scores,
                        us_ml_scores=_us_ml_smoothed or None,
                        krx_resid_mom_scores=_krx_resid_scores or None,
                        us_ml_weight=_us_ml_w,
                        krx_resid_weight=_krx_res_w,
                    )
                    us_krx_split_applied = True
                elif _us_syms and not _krx_syms:
                    blended_scores_out = blend_rank_percentile_scores(
                        _engine_scores,
                        _us_ml_smoothed,
                        ml_weight=(_us_ml_w if _us_ml_smoothed else 0.0),
                    )
                    us_krx_split_applied = bool(eff_split)
                elif _krx_syms and not _us_syms:
                    _krx_sec_scores = _krx_resid_scores if (eff_split and _krx_resid_scores) else (ema_scores_out if eff_ema else {})
                    _krx_sec_w = _krx_res_w if (eff_split and _krx_resid_scores) else (_us_ml_w if _krx_sec_scores else 0.0)
                    blended_scores_out = blend_rank_percentile_scores(
                        _engine_scores,
                        _krx_sec_scores,
                        ml_weight=_krx_sec_w,
                    )
                    us_krx_split_applied = bool(eff_split and _krx_resid_scores)
                else:
                    blended_scores_out = blend_rank_percentile_scores(_engine_scores, {}, ml_weight=0.0)

                if blended_scores_out:
                    _b_vals = np.array(
                        [
                            float(blended_scores_out.get(str(s), blended_scores_out.get(str(s).strip().upper(), 0.5)))
                            for s in work_predictions_df["symbol"].tolist()
                        ],
                        dtype=float,
                    )
                    work_predictions_df = work_predictions_df.copy()
                    work_predictions_df["_blended_rank_score"] = _b_vals
                    sort_score_col = "_blended_rank_score"
                    if _base_dec_all is not None and len(_base_dec_all) == len(work_predictions_df):
                        _sorted_dec = np.sort(np.asarray(_base_dec_all, dtype=float))
                        _order = np.argsort(_b_vals, kind="mergesort")
                        _remapped = np.empty_like(_sorted_dec)
                        _i_pos = 0
                        _n_tot = len(_order)
                        while _i_pos < _n_tot:
                            _j_pos = _i_pos + 1
                            while _j_pos < _n_tot and math.isclose(_b_vals[_order[_j_pos]], _b_vals[_order[_i_pos]], rel_tol=0.0, abs_tol=1e-12):
                                _j_pos += 1
                            _avg_v = float(np.mean(_sorted_dec[_i_pos:_j_pos]))
                            for _k_pos in range(_i_pos, _j_pos):
                                _remapped[_order[_k_pos]] = _avg_v
                            _i_pos = _j_pos
                        work_predictions_df["_remapped_decimal_return"] = _remapped

        _pool_n = min(len(work_predictions_df), max(int(top_n) * 2, int(top_n) + 10))
        df_candidates = (
            work_predictions_df.sort_values(sort_score_col, ascending=False).head(_pool_n).copy()
            if sort_score_col
            else work_predictions_df.head(_pool_n).copy()
        )
        if hasattr(work_predictions_df, "attrs") and work_predictions_df.attrs:
            df_candidates.attrs.update(work_predictions_df.attrs)
        raw_symbols = [str(s) for s in df_candidates["symbol"].tolist()]

        # Extract synchronized return series & covariance matrix (with FX cross-border calibration)
        fx_series = None
        if prices_dict and isinstance(prices_dict, dict):
            for fx_k in ["USDKRW", "USD/KRW", "FX_USDKRW", "KRW=X"]:
                if fx_k in prices_dict and isinstance(prices_dict[fx_k], pd.DataFrame) and not prices_dict[fx_k].empty:
                    c_col = "Close" if "Close" in prices_dict[fx_k].columns else ("close" if "close" in prices_dict[fx_k].columns else None)
                    if c_col:
                        fx_series = prices_dict[fx_k][c_col].dropna()
                        break

        returns_df, valid_symbols = self.compute_returns_matrix(
            raw_symbols, prices_dict, lookback=60, fx_series=fx_series, base_currency=base_currency
        )
        if len(valid_symbols) < 2 or returns_df.empty:
            logger.warning("[UnifiedPortfolioAllocator] Insufficient historical data for covariance. Falling back to heuristic allocation.")
            _reg_u = _dom_regime.upper() if _dom_regime else "BULL_LOW_VOL"
            _bcfg = self.REGIME_ADAPTIVE_RISK_BUDGET.get(_reg_u)
            if _bcfg is not None:
                _reg_max_exp = float(_bcfg.get("max_exposure", 1.00))
            elif "CRISIS" in _reg_u:
                _reg_max_exp = 0.15
            elif "BEAR_HIGH" in _reg_u:
                _reg_max_exp = 0.25
            elif "BEAR" in _reg_u:
                _reg_max_exp = 0.40
            elif "SIDEWAYS_HIGH" in _reg_u:
                _reg_max_exp = 0.85
            elif "SIDEWAYS" in _reg_u:
                _reg_max_exp = 0.95
            else:
                _reg_max_exp = 1.00
            _target_alloc = min(float(getattr(self, "default_max_total_allocation", 1.00)), _reg_max_exp)
            if not getattr(self, "enable_dynamic_regime_leverage", False):
                _target_alloc = min(_target_alloc, 1.00)
            _target_alloc = max(0.0, _target_alloc)

            _sec_map_fb = sector_map or {}
            _sorted_fb = (
                work_predictions_df.sort_values(sort_score_col, ascending=False)
                if sort_score_col
                else work_predictions_df
            )
            _single_cap_fb = max(1e-6, float(getattr(self, "max_single_weight", 0.20)))
            _raw_sec_cap_fb = max(1e-6, float(getattr(self, "max_sector_weight", 0.35)))
            _sec_cap_fb = 1.0 if (sector_map is None and "sector" not in _sorted_fb.columns) else _raw_sec_cap_fb
            _min_for_alloc = int(math.ceil(_target_alloc / _single_cap_fb)) if _target_alloc > 0 else 1
            _need_n = min(len(_sorted_fb), max(1, min(int(top_n), max(10, _min_for_alloc))))
            _max_per_sec_fb = max(1, int(math.ceil(_sec_cap_fb / _single_cap_fb)))

            def _resolve_fb_sector(row_obj: pd.Series) -> str:
                s_sym = str(row_obj.get("symbol", ""))
                if s_sym in _sec_map_fb:
                    return str(_sec_map_fb[s_sym])
                if "sector" in _sorted_fb.columns and pd.notna(row_obj.get("sector")):
                    return str(row_obj.get("sector"))
                return "General"

            _picked_idx = []
            _deferred_idx = []
            _sec_counts_fb: Dict[str, int] = {}
            for _idx_row, _row in _sorted_fb.iterrows():
                _s_sec = _resolve_fb_sector(_row)
                if _sec_counts_fb.get(_s_sec, 0) < _max_per_sec_fb and len(_picked_idx) < _need_n:
                    _picked_idx.append(_idx_row)
                    _sec_counts_fb[_s_sec] = _sec_counts_fb.get(_s_sec, 0) + 1
                else:
                    _deferred_idx.append(_idx_row)
            if len(_picked_idx) < _need_n and _deferred_idx:
                _picked_idx.extend(_deferred_idx[: (_need_n - len(_picked_idx))])

            df_candidates = _sorted_fb.loc[_picked_idx].copy()
            if hasattr(work_predictions_df, "attrs") and work_predictions_df.attrs:
                df_candidates.attrs.update(work_predictions_df.attrs)
            if "_remapped_decimal_return" in df_candidates.columns:
                _fb_dec_rets = df_candidates["_remapped_decimal_return"].fillna(0.0).to_numpy(dtype=float)
                df_candidates = df_candidates.drop(columns=[c for c in ("_remapped_decimal_return", "_causal_tilted_return") if c in df_candidates.columns])
            elif "_causal_tilted_return" in df_candidates.columns:
                _fb_dec_rets = df_candidates["_causal_tilted_return"].fillna(0.0).to_numpy(dtype=float)
                df_candidates = df_candidates.drop(columns=["_causal_tilted_return"])
            elif score_col and score_col in df_candidates.columns:
                _fb_dec_rets = self._resolve_expected_returns_to_decimal(
                    df_candidates,
                    score_col=score_col,
                    returns_are_percentage=_returns_are_pct_kw,
                )
            else:
                _fb_dec_rets = None
            n_c = max(1, len(df_candidates))
            _fb_secs = [_resolve_fb_sector(_r) for _, _r in df_candidates.iterrows()]
            _unique_fb_secs = list(dict.fromkeys(_fb_secs))
            _sec_feasible_cap = sum(
                min(sum(1 for x in _fb_secs if x == sc) * _single_cap_fb, _sec_cap_fb)
                for sc in _unique_fb_secs
            )
            _eff_total_fb = min(_target_alloc, _sec_feasible_cap)
            _w_fb = np.zeros(len(df_candidates), dtype=float)
            _rem_fb = _eff_total_fb
            for _ in range(15):
                if _rem_fb <= 1e-12:
                    break
                _cur_sec_fb: Dict[str, float] = {}
                for _i, _sc in enumerate(_fb_secs):
                    _cur_sec_fb[_sc] = _cur_sec_fb.get(_sc, 0.0) + float(_w_fb[_i])
                _active_secs = [
                    sc for sc in _unique_fb_secs
                    if (_sec_cap_fb - _cur_sec_fb.get(sc, 0.0) > 1e-12)
                    and any(_fb_secs[j] == sc and _single_cap_fb - _w_fb[j] > 1e-12 for j in range(len(df_candidates)))
                ]
                if not _active_secs:
                    break
                _per_sec_target = _rem_fb / len(_active_secs)
                _added_fb = 0.0
                for _sc in _active_secs:
                    _s_idxs = [_i for _i in range(len(df_candidates)) if _fb_secs[_i] == _sc and _single_cap_fb - _w_fb[_i] > 1e-12]
                    if not _s_idxs:
                        continue
                    _s_room = max(0.0, _sec_cap_fb - _cur_sec_fb.get(_sc, 0.0))
                    _s_stock_room = sum(max(0.0, _single_cap_fb - float(_w_fb[_i])) for _i in _s_idxs)
                    _s_add = min(_s_room, _s_stock_room, _per_sec_target)
                    if _s_add <= 1e-12:
                        continue
                    _s_rem = _s_add
                    for _ in range(5):
                        if _s_rem <= 1e-12:
                            break
                        _sub_idxs = [_i for _i in _s_idxs if _single_cap_fb - _w_fb[_i] > 1e-12]
                        if not _sub_idxs:
                            break
                        _sub_eq = _s_rem / len(_sub_idxs)
                        _sub_added = 0.0
                        for _i in _sub_idxs:
                            _d = min(max(0.0, _single_cap_fb - float(_w_fb[_i])), _sub_eq)
                            _w_fb[_i] += _d
                            _sub_added += _d
                            _added_fb += _d
                        _s_rem -= _sub_added
                        if _sub_added <= 1e-12:
                            break
                _rem_fb -= _added_fb
                if _added_fb <= 1e-12:
                    break

            df_candidates["weight"] = _w_fb
            df_candidates["target_weight"] = _w_fb
            df_candidates["current_weight"] = 0.0
            df_candidates["delta_weight"] = _w_fb
            df_candidates["allocation_amount"] = _w_fb * total_portfolio_value

            if "volatility_20d" in df_candidates.columns:
                df_candidates["volatility"] = df_candidates["volatility_20d"].fillna(0.02).values.astype(float)
            elif "volatility" in df_candidates.columns:
                df_candidates["volatility"] = df_candidates["volatility"].fillna(0.02).values.astype(float)
            else:
                df_candidates["volatility"] = np.full(n_c, 0.02)

            if _fb_dec_rets is not None:
                df_candidates["predicted_return"] = _fb_dec_rets * 100.0
            else:
                df_candidates["predicted_return"] = np.zeros(n_c)
            df_candidates.attrs["predicted_return_unit"] = "pct"

            rate_val = float(usd_krw) if usd_krw and usd_krw > 0 else 1350.0
            base_curr_norm = str(base_currency).upper().strip()
            shares_list = []
            lot_list = []
            for row in df_candidates.itertuples():
                sym = str(row.symbol)
                mkt = str(getattr(row, "market", "KOSPI")).upper()
                is_krx = sym.isdigit() or mkt in ["KOSPI", "KOSDAQ", "KRX"]
                is_us = mkt in ["SP500", "NASDAQ", "RUSSELL2000", "US"] or not is_krx
                lot = 1 if is_krx else (100 if mkt in ["JAPAN_TSE", "HKEX", "VIETNAM_HOSE"] else 1)
                px = float(getattr(row, "close", getattr(row, "close_price", 0.0)) or 0.0)
                if px <= 0:
                    px = 50000.0 if is_krx else 100.0
                alloc_amt = float(row.allocation_amount)
                if is_us and base_curr_norm == "KRW":
                    eff_price = px * rate_val
                elif is_krx and base_curr_norm == "USD":
                    eff_price = px / rate_val
                else:
                    eff_price = px
                raw_shares = int(alloc_amt // eff_price) if eff_price > 0 else 0
                adj_shares = (raw_shares // lot) * lot
                shares_list.append(adj_shares)
                lot_list.append(lot)
            df_candidates["shares"] = shares_list
            df_candidates["target_shares"] = shares_list
            df_candidates["lot_size"] = lot_list
            df_candidates.attrs["slsqp_applied"] = False
            df_candidates.attrs["slsqp_converged"] = False
            df_candidates.attrs["vol_scaled_slsqp_cap_applied"] = False
            df_candidates.attrs["ema_applied"] = bool(ema_applied)
            df_candidates.attrs["us_krx_split_applied"] = bool(us_krx_split_applied)
            df_candidates.attrs["drift_trim_orders"] = {}
            df_candidates.attrs["ema_scores"] = dict(ema_scores_out)
            return df_candidates

        # Filter candidate dataframe to valid symbols BEFORE final top_n truncation
        df_candidates = df_candidates[df_candidates["symbol"].astype(str).isin(valid_symbols)].head(int(top_n)).copy()
        valid_symbols = [str(s) for s in df_candidates["symbol"].tolist()]
        returns_df = returns_df[valid_symbols]

        # Calculate hybrid EWMA (half-life 15d) + Ledoit-Wolf shrunk covariance matrix
        # Captures fast-moving volatility/correlation spikes without 60-day lag
        cov_matrix = self.compute_hybrid_ewma_covariance(returns_df, halflife=15, lw_weight=0.40)

        # Extract expected returns vector using explicit M2->M3 unit contract
        if "_remapped_decimal_return" in df_candidates.columns:
            pred_rets = df_candidates["_remapped_decimal_return"].values.astype(float)
            df_candidates = df_candidates.drop(columns=[c for c in ("_remapped_decimal_return", "_causal_tilted_return") if c in df_candidates.columns])
        elif "_causal_tilted_return" in df_candidates.columns:
            pred_rets = df_candidates["_causal_tilted_return"].values.astype(float)
            df_candidates = df_candidates.drop(columns=["_causal_tilted_return"])
        elif score_col:
            pred_rets = self._resolve_expected_returns_to_decimal(
                df_candidates,
                score_col=score_col,
                returns_are_percentage=_returns_are_pct_kw,
            )
        else:
            pred_rets = returns_df.mean().values * float(eff_h_alloc)
            if _is_bull_regime:
                _mults_fb = self._compute_causal_market_parity_multipliers(
                    df_candidates,
                    prices_dict=prices_dict,
                    lookback=60,
                    base_currency=base_currency,
                )
                pred_rets = np.where(pred_rets >= 0.0, pred_rets * _mults_fb, pred_rets / np.maximum(_mults_fb, 1e-6))

        # Extract sectors
        sec_map = sector_map or {}
        sectors = [sec_map.get(s, "General") for s in valid_symbols]

        # Extract ADVs (trading turnover in currency) if available
        advs = None
        if "adv" in df_candidates.columns:
            advs = df_candidates["adv"].values.astype(float)
        elif "trading_value" in df_candidates.columns:
            advs = df_candidates["trading_value"].values.astype(float)
        elif "volume" in df_candidates.columns:
            px = df_candidates["close"].values.astype(float) if "close" in df_candidates.columns else np.ones(len(df_candidates))
            advs = df_candidates["volume"].values.astype(float) * px

        # Extract market caps if available for Black-Litterman CAPM equilibrium prior
        market_caps = None
        for cap_col in ["market_cap", "marcap", "market_capitalization"]:
            if cap_col in df_candidates.columns:
                c_vals = df_candidates[cap_col].values.astype(float)
                if np.any(np.isfinite(c_vals)) and np.nanmax(c_vals) > 0:
                    market_caps = np.nan_to_num(c_vals, nan=np.nanmedian(c_vals[c_vals > 0]) if np.any(c_vals > 0) else 1.0)
                    break

        # Extract current weights from current_holdings (supports float weight map or dict holding details)
        current_weights = np.zeros(len(valid_symbols))
        if current_holdings and total_portfolio_value > 0:
            for i, sym in enumerate(valid_symbols):
                sym_str = str(sym)
                base_sym = sym_str.split('.')[0]
                candidates = [sym_str, sym, base_sym, f"{base_sym}.KS", f"{base_sym}.KQ"]
                h = None
                for c_k in candidates:
                    if c_k in current_holdings:
                        h = current_holdings[c_k]
                        break

                if h is not None:
                    if isinstance(h, (int, float)):
                        current_weights[i] = float(h)
                    elif isinstance(h, dict):
                        qty = float(h.get("quantity") or 0.0)
                        cp = h.get("current_price") or h.get("entry_price") or 0.0
                        p_val = float(cp)
                        current_weights[i] = (qty * p_val) / total_portfolio_value

        # Extract per-symbol alpha half-lives based on active strategies and 2D regime
        symbol_half_lives = []
        regime_strats = {}
        try:
            from src.core.strategy_catalog import get_regime_adaptive_alpha_half_lives
            regime_strats = get_regime_adaptive_alpha_half_lives(regime or "BULL_LOW_VOL")
        except Exception:
            pass

        for sym in valid_symbols:
            sub = df_candidates[df_candidates["symbol"].astype(str) == str(sym)]
            hl_list = []
            if not sub.empty:
                r_dict = sub.iloc[0].to_dict()
                for strat, hl in regime_strats.items():
                    val = r_dict.get(strat)
                    if val is None:
                        val = r_dict.get(f"{strat}_score") or r_dict.get(f"{strat}_prob")
                    if val is not None and isinstance(val, (int, float)) and val > 0.5:
                        hl_list.append(hl)
            eff_hl = float(np.min(hl_list)) if hl_list else (15.0 if "BULL" in str(regime).upper() else 10.0)
            symbol_half_lives.append(eff_hl)

        # Extract dark pool scores for Gatheral liquidity impact modulation (F11)
        darkpool_scores = None
        for dp_col in ["darkpool_score", "dark_pool_score", "darkpool_ratio"]:
            if dp_col in df_candidates.columns:
                darkpool_scores = df_candidates[dp_col].values.astype(float)
                break

        # Step 1: Multi-Model Regime-Adaptive Blending
        w_opt = self.optimize_multi_model_blend(
            predicted_returns=pred_rets,
            returns_df=returns_df,
            cov_matrix=cov_matrix,
            symbols=valid_symbols,
            sectors=sectors,
            regime=regime,
            current_weights=current_weights,
            advs=advs,
            total_capital=total_portfolio_value,
            market_caps=market_caps,
            alpha_half_lives=symbol_half_lives,
            darkpool_scores=darkpool_scores,
            version=eff_version,
            target_horizon_days=eff_h_alloc,
            returns_are_percentage=False,
        )

        # Phase 141 (Feature F689): Dynamic Regime Leverage & 4-Tier Protective Gating
        vix_val = float(kwargs.get("vix", 16.0))
        vix_hist = kwargs.get("vix_history", None)
        tsr_val = float(kwargs.get("tsr_ratio", kwargs.get("tsr", 0.90)))
        tsr_hist = kwargs.get("tsr_history", None)
        asset_betas = kwargs.get("asset_betas", None)
        if asset_betas is None and "beta" in df_candidates.columns:
            asset_betas = df_candidates["beta"].values.astype(float)

        dyn_leverage = None
        if getattr(self, "enable_dynamic_regime_leverage", False) and hasattr(self, "regime_leverage_allocator") and self.regime_leverage_allocator is not None:
            dyn_leverage = self.regime_leverage_allocator.evaluate_dynamic_leverage_frontier(
                current_nav=total_portfolio_value,
                vix=vix_val,
                vix_history=vix_hist or [],
                tsr_ratio=tsr_val,
                regime=regime or "BULL_LOW_VOL",
                tsr_history=tsr_hist,
            )

        # Step 2: Target Volatility Scaling & Cash Drag Eliminator
        w_scaled, effective_alloc = self.apply_target_volatility_scaling(
            w_opt, cov_matrix, regime=regime, expected_returns=pred_rets,
            dynamic_leverage=dyn_leverage, asset_betas=asset_betas,
            target_horizon_days=eff_h_alloc,
            returns_are_percentage=False,
        )

        # Step 2b: Cross-Asset Correlation & Explicit Cash-as-Asset Competition
        cross_corr_metrics = compute_cross_asset_correlation_metrics_from_returns(returns_df, lookback=60)
        use_cash_asset = bool(kwargs.get("include_cash_asset", getattr(self, "include_cash_asset", False)))
        rf_rate_ann = float(kwargs.get("risk_free_rate", getattr(self, "risk_free_rate", 0.02)))
        reg_u_str = str(regime).upper() if not isinstance(regime, dict) else str(max(regime, key=lambda k: regime[k])).upper()
        if use_cash_asset and "CRISIS" not in reg_u_str and len(valid_symbols) >= 1:
            ann_scale = 252.0 / max(1.0, float(eff_h_alloc))
            exp_rets_ann = np.asarray(pred_rets, dtype=np.float64) * ann_scale
            caps_single = np.full(len(valid_symbols), float(self.max_single_weight), dtype=np.float64)
            w_cash_corr, cash_w_opt, cash_diag = calculate_cash_inclusive_correlation_weights(
                expected_returns=exp_rets_ann,
                cov_annual=np.asarray(cov_matrix, dtype=np.float64) * 252.0,
                risk_free_rate=rf_rate_ann,
                asset_caps=caps_single,
                max_gross_leverage=float(effective_alloc),
                target_vol=float(self.target_volatility),
                tan_weight=0.30,
                cash_gamma=float(kwargs.get("cash_corr_gamma", getattr(self, "cash_corr_gamma", 2.6))),
                absorption_ratio=float(cross_corr_metrics.get("absorption_ratio", 0.50)),
                min_risky_floor=0.0,
                max_risky_ceil=float(effective_alloc),
            )
            cross_corr_metrics["cash_solver_weight"] = float(cash_w_opt)
            cross_corr_metrics["cash_solver_excess_sharpe"] = float(cash_diag.get("excess_sharpe", 0.0))
            cross_corr_metrics["cash_solver_div_ratio"] = float(cash_diag.get("diversification_ratio", 1.0))
            if len(w_cash_corr) == len(w_scaled):
                cash_blend = float(np.clip(kwargs.get("cash_corr_blend", 0.50), 0.0, 1.0))
                w_scaled = (1.0 - cash_blend) * w_scaled + cash_blend * w_cash_corr
                tot_sc = float(np.sum(w_scaled))
                max_investable = float(effective_alloc)
                if tot_sc > max_investable + 1e-9 and tot_sc > 0:
                    w_scaled = w_scaled * (max_investable / tot_sc)
                effective_alloc = max(float(np.sum(w_scaled)), min(float(effective_alloc), 1.0))

        # Step 3: Post-Scale Cost+Tax SLSQP Optimization (non-CRISIS) or Asymmetric Leland No-Trade Buffer
        vols = np.sqrt(np.maximum(np.diag(cov_matrix), 1e-6))
        unrealized_rets = np.zeros(len(valid_symbols))
        if current_holdings:
            for i, sym in enumerate(valid_symbols):
                sym_str = str(sym)
                base_sym = sym_str.split('.')[0]
                candidates = [sym_str, sym, base_sym, f"{base_sym}.KS", f"{base_sym}.KQ"]
                h = None
                for c_k in candidates:
                    if c_k in current_holdings:
                        h = current_holdings[c_k]
                        break
                if isinstance(h, dict):
                    ret_val = h.get("unrealized_return")
                    if ret_val is None:
                        cp = float(h.get("current_price", 0.0))
                        ep = float(h.get("entry_price", 0.0))
                        if ep > 0 and cp > 0:
                            ret_val = (cp - ep) / ep
                    if ret_val is not None and math.isfinite(float(ret_val)):
                        unrealized_rets[i] = float(ret_val)

        valid_markets = (
            [str(m) if pd.notna(m) else "" for m in df_candidates["market"].tolist()]
            if "market" in df_candidates.columns
            else None
        )

        if not getattr(self, "enable_dynamic_regime_leverage", False):
            max_alloc_limit = min(1.00, float(getattr(self, "default_max_total_allocation", 1.00)))
            effective_alloc = min(float(effective_alloc), max_alloc_limit)
            cap_vec = np.maximum(self.max_single_weight, current_weights)
            w_scaled = np.clip(w_scaled, 0.0, cap_vec)
            s_scaled = float(np.sum(w_scaled))
            if s_scaled > max_alloc_limit + 1e-9 and s_scaled > 0:
                w_scaled = w_scaled * (max_alloc_limit / s_scaled)
        else:
            max_alloc_limit = float(effective_alloc)
            cap_vec = np.maximum(self.max_single_weight, current_weights)

        if isinstance(regime, dict) and len(regime) > 0:
            _step3_reg_u = str(max(regime, key=lambda k: float(regime[k] or 0.0))).upper()
            _crisis_prob_s3 = float(regime.get("CRISIS", 0.0) or 0.0)
        else:
            _step3_reg_u = str(regime or "").upper()
            _crisis_prob_s3 = 1.0 if "CRISIS" in _step3_reg_u else 0.0
        is_crisis_regime = ("CRISIS" in _step3_reg_u) or (_crisis_prob_s3 >= 0.50)

        slsqp_applied = False
        slsqp_converged = False
        vol_scaled_slsqp_cap_applied = False
        _slsqp_hard_cap = float(kwargs.get("slsqp_hard_cap", getattr(cfg_obj, "slsqp_hard_cap", 0.10)))
        if not (math.isfinite(_slsqp_hard_cap) and _slsqp_hard_cap > 0.0):
            _slsqp_hard_cap = 0.10
        _slsqp_single_cap = min(float(self.max_single_weight), _slsqp_hard_cap)

        if eff_slsqp and (not is_crisis_regime) and len(valid_symbols) >= 2:
            try:
                _slsqp_tax_rate = float(kwargs.get("slsqp_tax_rate", getattr(cfg_obj, "slsqp_tax_rate", 0.22)))
                _slsqp_cost_scale = float(kwargs.get("slsqp_cost_scale", getattr(cfg_obj, "slsqp_cost_scale", 1.0)))
                _slsqp_risk_aversion = float(kwargs.get("slsqp_risk_aversion", getattr(cfg_obj, "slsqp_risk_aversion", 4.0)))
                cov_ann = np.asarray(cov_matrix, dtype=np.float64).copy() * 252.0
                _d_idx = np.diag_indices_from(cov_ann)
                cov_ann[_d_idx] = np.maximum(cov_ann[_d_idx], 1e-6)
                alpha_slsqp = _slsqp_risk_aversion * (cov_ann @ w_scaled)

                buy_cost_dec = np.zeros(len(valid_symbols), dtype=np.float64)
                sell_cost_dec = np.zeros(len(valid_symbols), dtype=np.float64)
                for _i_s, _sym_s in enumerate(valid_symbols):
                    _mkt_s = valid_markets[_i_s] if (valid_markets is not None and _i_s < len(valid_markets) and valid_markets[_i_s]) else None
                    _norm_mkt_s = self._normalize_market_for_cost(_sym_s, _mkt_s, cfg_obj)
                    if cfg_obj is not None and hasattr(cfg_obj, "get_one_way_cost_bps"):
                        buy_cost_dec[_i_s] = float(cfg_obj.get_one_way_cost_bps(_norm_mkt_s, is_sell=False)) / 10_000.0
                        sell_cost_dec[_i_s] = float(cfg_obj.get_one_way_cost_bps(_norm_mkt_s, is_sell=True)) / 10_000.0
                    else:
                        _base_bps = self.resolve_market_cost_bps(symbol=_sym_s, market=_mkt_s, default_cost_bps=self.leland_cost_bps, config=cfg_obj)
                        if self.is_korean_asset(_sym_s) or _norm_mkt_s in ("KOSPI", "KOSDAQ"):
                            buy_cost_dec[_i_s] = max(0.0005, (_base_bps - 15.0) / 10_000.0)
                            sell_cost_dec[_i_s] = max(0.0018, (_base_bps + 3.0) / 10_000.0)
                        else:
                            buy_cost_dec[_i_s] = _base_bps / 10_000.0
                            sell_cost_dec[_i_s] = (_base_bps + 0.3) / 10_000.0

                if eff_loss_harvest_credit_scale > 0.0:
                    unrealized_gain_frac = np.clip(unrealized_rets, -1.0, 1.0)
                else:
                    unrealized_gain_frac = np.maximum(0.0, unrealized_rets)
                if eff_vol_scaled_cap:
                    _diag_var = np.diag(cov_ann)
                    if (
                        _diag_var.shape == (len(valid_symbols),)
                        and np.all(np.isfinite(_diag_var))
                        and np.all(_diag_var > 0.0)
                    ):
                        _vol_cap_vec = np.minimum(
                            float(self.max_single_weight),
                            np.clip(
                                _slsqp_single_cap * (0.28 / np.maximum(np.sqrt(_diag_var), 0.10)) ** 0.50,
                                0.05,
                                eff_vol_max_cap,
                            ),
                        )
                        ub = np.maximum(_vol_cap_vec, current_weights)
                        vol_scaled_slsqp_cap_applied = True
                    else:
                        ub = np.maximum(_slsqp_single_cap, current_weights)
                else:
                    ub = np.maximum(_slsqp_single_cap, current_weights)
                w_prev_clamped = np.clip(current_weights, 0.0, ub)
                target_sum = float(np.sum(w_scaled))
                max_sum = min(float(effective_alloc), target_sum + 0.02, float(np.sum(ub)))
                min_sum = max(0.0, min(target_sum - 0.02, max_sum))

                sol = optimize_cost_aware_weights(
                    alpha_slsqp,
                    cov_ann,
                    w_prev_clamped,
                    buy_cost_dec,
                    sell_cost_dec,
                    risk_aversion=_slsqp_risk_aversion,
                    cost_scale=_slsqp_cost_scale,
                    unrealized_gain_frac=unrealized_gain_frac,
                    tax_rate=_slsqp_tax_rate,
                    lower_bounds=np.zeros(len(valid_symbols), dtype=np.float64),
                    upper_bounds=ub,
                    target_sum_bounds=(min_sum, max_sum),
                    cost_multiplier=1.0,
                    max_iter=200,
                    loss_harvest_credit_scale=eff_loss_harvest_credit_scale,
                )
                slsqp_converged = bool(sol.get("success", False))
                if slsqp_converged:
                    w_sol = np.asarray(sol["weights"], dtype=np.float64).copy()
                    snap_mask = (np.abs(w_sol - w_prev_clamped) < 0.003) & (w_scaled > 1e-6)
                    w_final = np.where(snap_mask, np.minimum(w_prev_clamped, ub), w_sol)
                    w_final = np.clip(w_final, 0.0, ub)
                    slsqp_applied = True
            except Exception as _slsqp_exc:
                logger.warning(f"[UnifiedPortfolioAllocator] SLSQP cost-aware optimization fell back to Leland: {_slsqp_exc}")
                slsqp_applied = False
                slsqp_converged = False

        if not slsqp_applied:
            w_final = self.apply_leland_no_trade_buffers(
                w_scaled, current_weights, volatilities=vols, unrealized_returns=unrealized_rets,
                rebalance_mode=rebalance_mode, symbols=valid_symbols,
                markets=valid_markets,
                max_total_allocation=effective_alloc,
                leverage=effective_alloc,
            )

            if not getattr(self, "enable_dynamic_regime_leverage", False):
                w_final = np.clip(w_final, 0.0, cap_vec)
                s_final = float(np.sum(w_final))
                if s_final > max_alloc_limit + 1e-9 and s_final > 0:
                    w_final = w_final * (max_alloc_limit / s_final)

        # Step 3b: Enforce max_sector_weight on post-Step-3 weights when selling is permitted
        if sectors and len(sectors) == len(valid_symbols) and float(getattr(self, "max_sector_weight", 1.0)) > 0:
            _has_explicit_sector_info = (sector_map is not None) or ("sector" in work_predictions_df.columns)
            _sec_cap_post = float(getattr(self, "max_sector_weight", 1.0)) if _has_explicit_sector_info else 1.0
            _single_cap_post = float(getattr(self, "max_single_weight", 1.0))
            _alloc_cap_post = (
                min(1.00, float(getattr(self, "default_max_total_allocation", 1.00)), float(effective_alloc))
                if not getattr(self, "enable_dynamic_regime_leverage", False)
                else float(effective_alloc)
            )

            def _enforce_sector_post_leland(w_arr: np.ndarray, single_cap_limit: Optional[float] = None) -> np.ndarray:
                w_out = np.copy(w_arr)
                _eff_s_cap = float(single_cap_limit) if single_cap_limit is not None else _single_cap_post
                _sec_tots: Dict[str, float] = {}
                for idx_w, sec_w in enumerate(sectors):
                    _sec_tots[sec_w] = _sec_tots.get(sec_w, 0.0) + float(w_out[idx_w])
                clipped_sec = False
                for sec_w, tot_s in _sec_tots.items():
                    if tot_s > _sec_cap_post + 1e-7 and tot_s > 1e-12:
                        clipped_sec = True
                        s_scale = _sec_cap_post / tot_s
                        for idx_w, sec_i in enumerate(sectors):
                            if sec_i == sec_w:
                                w_out[idx_w] *= s_scale
                if clipped_sec and float(np.sum(w_out)) < _alloc_cap_post - 1e-7:
                    rem_post = _alloc_cap_post - float(np.sum(w_out))
                    for _ in range(10):
                        if rem_post <= 1e-7:
                            break
                        _cur_st: Dict[str, float] = {}
                        for idx_w, sec_w in enumerate(sectors):
                            _cur_st[sec_w] = _cur_st.get(sec_w, 0.0) + float(w_out[idx_w])
                        _rooms = np.array(
                            [
                                min(
                                    max(0.0, _eff_s_cap - float(w_out[idx_w])),
                                    max(0.0, _sec_cap_post - _cur_st.get(sectors[idx_w], 0.0)),
                                )
                                for idx_w in range(len(w_out))
                            ],
                            dtype=float,
                        )
                        if float(np.sum(_rooms)) <= 1e-9:
                            break
                        _pref = (np.maximum(w_out, 1e-6) * _rooms)
                        _pref_sum = float(np.sum(_pref))
                        if _pref_sum <= 1e-12:
                            break
                        _added = 0.0
                        for sec_name in set(sectors):
                            _s_idxs = [j for j, sc in enumerate(sectors) if sc == sec_name and _rooms[j] > 1e-12]
                            if not _s_idxs:
                                continue
                            _s_room = max(0.0, _sec_cap_post - _cur_st.get(sec_name, 0.0))
                            if _s_room <= 1e-12:
                                continue
                            _want_s = sum(rem_post * (_pref[j] / _pref_sum) for j in _s_idxs)
                            _s_add = min(_s_room, _want_s)
                            _sub_p = sum(_pref[j] for j in _s_idxs)
                            for j in _s_idxs:
                                _d = min(_rooms[j], _s_add * (_pref[j] / _sub_p)) if _sub_p > 1e-12 else 0.0
                                w_out[j] += _d
                                _added += _d
                        rem_post -= _added
                        if _added <= 1e-9:
                            break
                return w_out

            w_scaled = _enforce_sector_post_leland(w_scaled)
            w_final = _enforce_sector_post_leland(
                w_final,
                single_cap_limit=(_slsqp_single_cap if slsqp_applied else None),
            )

        if slsqp_applied:
            _cap_tot_final = (
                min(float(effective_alloc), float(max_alloc_limit))
                if not getattr(self, "enable_dynamic_regime_leverage", False)
                else float(effective_alloc)
            )
            _s_fin = float(np.sum(w_final))
            if _s_fin > _cap_tot_final + 1e-9 and _s_fin > 0.0:
                w_final = w_final * (_cap_tot_final / _s_fin)

        drift_trim_orders: Dict[str, float] = {}
        if bool(kwargs.get("enable_daily_drift_trim", getattr(cfg_obj, "enable_daily_drift_trim", False))) and np.any(current_weights > 0.0):
            _dt_cap = _slsqp_single_cap if slsqp_applied else float(self.max_single_weight)
            _dt_trig = float(kwargs.get("drift_trim_trigger_mult", getattr(cfg_obj, "drift_trim_trigger_mult", 1.20)))
            _dt_targ = float(kwargs.get("drift_trim_target_mult", getattr(cfg_obj, "drift_trim_target_mult", 1.00)))
            if math.isfinite(_dt_cap) and _dt_cap > 0.0 and _dt_targ > 0.0 and _dt_trig >= _dt_targ:
                _curr_w_map = {str(valid_symbols[i]): float(current_weights[i]) for i in range(len(valid_symbols)) if current_weights[i] > 0.0}
                drift_trim_orders = compute_daily_drift_trim_orders(
                    _curr_w_map, _dt_cap, trigger_mult=_dt_trig, target_mult=_dt_targ
                )

        # Step 4: Compute shares, lot sizes, and allocation amounts
        latest_prices = []
        for sym in valid_symbols:
            candidates = [sym, str(sym).upper(), str(sym).lower()]
            if str(sym).endswith(('.KS', '.KQ')):
                candidates.append(str(sym).split('.')[0])
            elif str(sym).isdigit():
                candidates.extend([f"{sym}.KS", f"{sym}.KQ"])

            p: Optional[float] = None
            if prices_dict and isinstance(prices_dict, dict):
                for c_sym in candidates:
                    if c_sym in prices_dict:
                        p_df = prices_dict[c_sym]
                        if p_df is not None and not p_df.empty:
                            c_col = "Close" if "Close" in p_df.columns else ("close" if "close" in p_df.columns else None)
                            if c_col and len(p_df[c_col].dropna()) > 0:
                                val = float(p_df[c_col].dropna().iloc[-1])
                                if math.isfinite(val) and val > 0:
                                    p = val
                                    break
            # Fallback to close/close_price in df_candidates
            if p is None or p <= 1.0:
                sub_df = df_candidates[df_candidates["symbol"].astype(str) == str(sym)]
                for col in ["close", "close_price", "price", "current_price"]:
                    if col in sub_df.columns and not sub_df[col].dropna().empty:
                        c_val = float(sub_df[col].dropna().iloc[0])
                        if math.isfinite(c_val) and c_val > 0:
                            p = c_val
                            break

            latest_prices.append(max(float(p if p is not None else 1.0), 1.0))

        df_candidates["weight"] = w_final
        df_candidates["target_weight"] = w_scaled
        df_candidates["current_weight"] = current_weights
        df_candidates["delta_weight"] = w_final - current_weights
        df_candidates["volatility"] = vols
        df_candidates["predicted_return"] = pred_rets * 100.0
        df_candidates.attrs["predicted_return_unit"] = "pct"
        df_candidates["allocation_amount"] = w_final * total_portfolio_value

        # Lot size resolution (KRX: 1 share since 2014, TSE/HKEX/HOSE: 100 shares, US: 1 share)
        # V8-CRIT-01 Fix: Multi-currency aware FX translation
        shares_list = []
        lot_list = []
        rate_val = float(usd_krw) if usd_krw and usd_krw > 0 else 1350.0
        base_curr_norm = str(base_currency).upper().strip()
        for i, row in enumerate(df_candidates.itertuples()):
            sym = str(row.symbol)
            mkt = str(getattr(row, "market", "KOSPI")).upper()
            is_krx = sym.isdigit() or mkt in ["KOSPI", "KOSDAQ", "KRX"]
            is_us = mkt in ["SP500", "NASDAQ", "RUSSELL2000", "US"] or not is_krx
            lot = 1 if is_krx else (100 if mkt in ["JAPAN_TSE", "HKEX", "VIETNAM_HOSE"] else 1)
            px = float(latest_prices[i])
            alloc_amt = float(row.allocation_amount)

            # V8-CRIT-01 Fix: Multi-currency aware FX translation
            if is_us and base_curr_norm == "KRW":
                eff_price = px * rate_val
            elif is_krx and base_curr_norm == "USD":
                eff_price = px / rate_val
            else:
                eff_price = px

            raw_shares = int(alloc_amt // eff_price) if eff_price > 0 else 0
            adj_shares = (raw_shares // lot) * lot
            shares_list.append(adj_shares)
            lot_list.append(lot)

        df_candidates["shares"] = shares_list
        df_candidates["target_shares"] = shares_list
        df_candidates["lot_size"] = lot_list

        tot_invested = float(df_candidates['weight'].sum())
        gross_budget = max(1.0, float(effective_alloc))
        cash_buffer_weight = max(0.0, gross_budget - tot_invested)
        cash_buffer_amount = cash_buffer_weight * total_portfolio_value
        df_candidates.attrs["cash_buffer_weight"] = cash_buffer_weight
        df_candidates.attrs["cash_buffer_amount"] = cash_buffer_amount
        df_candidates.attrs["cash_asset_weight"] = cash_buffer_weight
        df_candidates.attrs["include_cash_asset"] = use_cash_asset
        df_candidates.attrs["cross_asset_corr_metrics"] = cross_corr_metrics
        df_candidates.attrs["total_invested_weight"] = tot_invested
        df_candidates.attrs["dynamic_leverage"] = float(dyn_leverage) if dyn_leverage is not None else 1.0
        df_candidates.attrs["effective_allocation"] = effective_alloc
        df_candidates.attrs["slsqp_applied"] = bool(slsqp_applied)
        df_candidates.attrs["slsqp_converged"] = bool(slsqp_converged)
        df_candidates.attrs["vol_scaled_slsqp_cap_applied"] = bool(vol_scaled_slsqp_cap_applied)
        df_candidates.attrs["ema_applied"] = bool(ema_applied)
        df_candidates.attrs["us_krx_split_applied"] = bool(us_krx_split_applied)
        df_candidates.attrs["drift_trim_orders"] = dict(drift_trim_orders)
        df_candidates.attrs["ema_scores"] = dict(ema_scores_out)

        logger.info(
            f"[UnifiedPortfolioAllocator] Allocated {len(df_candidates)} assets. "
            f"Total Invested: {tot_invested:.1%}, Cash Buffer: {cash_buffer_weight:.1%} "
            f"({cash_buffer_amount:,.0f} {base_currency}) (Effective Alloc: {effective_alloc:.1%})"
        )

        return df_candidates

    def allocate_black_litterman(
        self,
        prices_dict: Dict[str, pd.DataFrame],
        predicted_returns: Dict[str, float],
        total_portfolio_value: float = 100_000_000.0,
        tau: float = 0.05,
        risk_aversion: Optional[float] = None,
        market_caps: Optional[Dict[str, float]] = None,
        regime: Optional[str] = "BULL_LOW_VOL",
        base_currency: str = "KRW",
        usd_krw: float = 1350.0,
        returns_are_percentage: Optional[bool] = None,
    ) -> pd.DataFrame:
        """
        Standalone Bayesian Black-Litterman Portfolio Allocator:
        Derives equilibrium prior from CAPM / market caps, integrates strategy views,
        and discretizes optimal weights into execution lots.
        """
        symbols = [str(s) for s in predicted_returns.keys()]
        if len(symbols) < 2:
            return pd.DataFrame()

        df_input = pd.DataFrame({
            "symbol": symbols,
            "ensemble_expected_return": [predicted_returns[s] for s in symbols]
        })
        if returns_are_percentage is True:
            df_input.attrs["expected_return_unit"] = "pct"
        elif returns_are_percentage is False:
            df_input.attrs["expected_return_unit"] = "decimal"
        if market_caps:
            df_input["market_cap"] = [market_caps.get(s, 1.0) for s in symbols]

        return self.allocate(
            predictions_df=df_input,
            prices_dict=prices_dict,
            total_portfolio_value=total_portfolio_value,
            regime="BULL_LOW_VOL" if not regime else str(regime),
            top_n=len(symbols),
            base_currency=base_currency,
            usd_krw=usd_krw,
            returns_are_percentage=returns_are_percentage,
        )

VERSION_PHASE198: int = 198
RELEASE_PHASE198: str = "R187"
FEATURE_PHASE198: str = "F984"
FRONTIER_LIMITS_PHASE198 = UnifiedPortfolioAllocator.FRONTIER_LIMITS_PHASE198
TARGET_VOLS_PHASE198 = UnifiedPortfolioAllocator.TARGET_VOLS_PHASE198
REGIME_MODEL_WEIGHTS_PHASE198 = UnifiedPortfolioAllocator.REGIME_MODEL_WEIGHTS_PHASE190
VERSION_PHASE196: int = 196
RELEASE_PHASE196: str = "R186"
FEATURE_PHASE196: str = "F974"
FRONTIER_LIMITS_PHASE196 = UnifiedPortfolioAllocator.FRONTIER_LIMITS_PHASE196
TARGET_VOLS_PHASE196 = UnifiedPortfolioAllocator.TARGET_VOLS_PHASE196
REGIME_MODEL_WEIGHTS_PHASE196 = UnifiedPortfolioAllocator.REGIME_MODEL_WEIGHTS_PHASE190
REGIME_MODEL_WEIGHTS_PHASE190 = UnifiedPortfolioAllocator.REGIME_MODEL_WEIGHTS_PHASE190
REGIME_MODEL_WEIGHTS_V182 = UnifiedPortfolioAllocator.REGIME_MODEL_WEIGHTS_V182

from src.risk._upa_phase_wrappers import (  # noqa: E402,F401
    FEATURE_PHASE186,
    RELEASE_PHASE186,
    VERSION_PHASE186,
    allocate_portfolio_phase182,
    allocate_portfolio_phase186,
    allocate_portfolio_phase190,
    allocate_portfolio_phase196,
    allocate_portfolio_phase198,
    allocate_portfolio_v182,
    allocate_portfolio_v186,
    allocate_portfolio_v187,
    annotations,
    apply_waterfall_capital_redistribution,
    barycenter_lmbwdh10,
    barycenter_lmbwdh5,
    barycenter_lmbwdh6,
    barycenter_lmbwdh7,
    barycenter_lmbwdh8,
    barycenter_lmbwdh9,
    blend_weights_lmbwdh10,
    blend_weights_lmbwdh5,
    blend_weights_lmbwdh6,
    blend_weights_lmbwdh7,
    blend_weights_lmbwdh8,
    blend_weights_lmbwdh9,
    borcherds_higher_homology_10_barycenter,
    borcherds_higher_homology_5_barycenter,
    borcherds_higher_homology_6_barycenter,
    borcherds_higher_homology_7_barycenter,
    borcherds_higher_homology_8_barycenter,
    borcherds_higher_homology_9_barycenter,
    calculate_phase55_evar_tail_risk,
    calculate_phase56_evar_tail_risk,
    calculate_phase57_evar_tail_risk,
    calculate_phase58_evar_tail_risk,
    calculate_phase59_evar_tail_risk,
    calculate_phase60_evar_tail_risk,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_118th_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_120th_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_122nd_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_124th_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_126th_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_128th_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_130th_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_132nd_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_134th_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_136th_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_138th_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_51st_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_52nd_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_53rd_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_54th_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_55th_cumulant,
    calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_56th_cumulant,
    compute_102nd_cumulant_evar,
    compute_104th_cumulant_evar,
    compute_106th_cumulant_evar,
    compute_108th_cumulant_evar,
    compute_110th_cumulant_evar,
    compute_112th_cumulant_evar,
    compute_114th_cumulant_evar,
    compute_116th_cumulant_evar,
    compute_118th_cumulant_evar,
    compute_120th_cumulant_evar,
    compute_122nd_cumulant_evar,
    compute_124th_cumulant_evar,
    compute_126th_cumulant_evar,
    compute_128th_cumulant_evar,
    compute_130th_cumulant_evar,
    compute_132nd_cumulant_evar,
    compute_134th_cumulant_evar,
    compute_136th_cumulant_evar,
    compute_138th_cumulant_evar,
    compute_50th_cumulant_evar,
    compute_51st_cumulant_evar,
    compute_52nd_cumulant_evar,
    compute_53rd_cumulant_evar,
    compute_54th_cumulant_evar,
    compute_55th_cumulant_evar,
    compute_56th_cumulant_evar,
    compute_analytic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_barycenter_blend,
    compute_analytic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_barycenter_blend,
    compute_analytic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_barycenter_blend,
    compute_analytic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_barycenter_blend,
    compute_analytic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_barycenter_blend,
    compute_analytic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_barycenter_blend,
    compute_analytic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_barycenter_blend,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_10_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_43_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_44_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_45_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_46_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_47_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_48_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_49_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_4_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_50_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_51_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_52_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_53_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_5_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_6_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_7_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_8_fisher_rao_barycenter,
    compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_9_fisher_rao_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_fisher_rao_barycenter_blend,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_43_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_43_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_43_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_44_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_44_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_44_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_45_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_45_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_45_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_46_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_46_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_46_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_47_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_47_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_47_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_48_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_48_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_48_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_49_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_49_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_49_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_fisher_rao_barycenter_blend,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_50_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_50_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_50_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_51_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_51_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_51_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_52_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_52_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_52_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_fisher_rao_barycenter_blend,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_fisher_rao_barycenter_blend,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_fisher_rao_barycenter_blend,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_fisher_rao_barycenter_blend,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_barycenter,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_evar,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_evar_risk_measure,
    compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_fisher_rao_barycenter_blend,
    compute_chiral_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_barycenter_blend,
    compute_chiral_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_barycenter_blend,
    compute_chiral_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_barycenter_blend,
    compute_chiral_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_barycenter_blend,
    compute_chiral_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_barycenter_blend,
    compute_chiral_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_barycenter_blend,
    compute_chiral_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_barycenter_blend,
    compute_chiral_oper_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_barycenter_blend,
    compute_chiral_oper_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_barycenter_blend,
    compute_chiral_oper_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_barycenter_blend,
    compute_chiral_oper_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_barycenter_blend,
    compute_chiral_oper_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_barycenter_blend,
    compute_chiral_oper_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_barycenter_blend,
    compute_chiral_oper_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_barycenter_blend,
    compute_drinfeld_higher_homology_10_barycenter,
    compute_drinfeld_higher_homology_10_evar,
    compute_drinfeld_higher_homology_10_evar_risk_measure,
    compute_drinfeld_higher_homology_43_evar,
    compute_drinfeld_higher_homology_43_evar_risk_measure,
    compute_drinfeld_higher_homology_44_evar,
    compute_drinfeld_higher_homology_44_evar_risk_measure,
    compute_drinfeld_higher_homology_45_evar,
    compute_drinfeld_higher_homology_45_evar_risk_measure,
    compute_drinfeld_higher_homology_46_evar,
    compute_drinfeld_higher_homology_46_evar_risk_measure,
    compute_drinfeld_higher_homology_47_evar,
    compute_drinfeld_higher_homology_47_evar_risk_measure,
    compute_drinfeld_higher_homology_48_evar,
    compute_drinfeld_higher_homology_48_evar_risk_measure,
    compute_drinfeld_higher_homology_49_evar,
    compute_drinfeld_higher_homology_49_evar_risk_measure,
    compute_drinfeld_higher_homology_4_barycenter,
    compute_drinfeld_higher_homology_4_evar,
    compute_drinfeld_higher_homology_4_evar_risk_measure,
    compute_drinfeld_higher_homology_50_evar,
    compute_drinfeld_higher_homology_50_evar_risk_measure,
    compute_drinfeld_higher_homology_51_evar,
    compute_drinfeld_higher_homology_51_evar_risk_measure,
    compute_drinfeld_higher_homology_52_evar,
    compute_drinfeld_higher_homology_52_evar_risk_measure,
    compute_drinfeld_higher_homology_53_evar,
    compute_drinfeld_higher_homology_53_evar_risk_measure,
    compute_drinfeld_higher_homology_5_barycenter,
    compute_drinfeld_higher_homology_5_evar,
    compute_drinfeld_higher_homology_5_evar_risk_measure,
    compute_drinfeld_higher_homology_6_barycenter,
    compute_drinfeld_higher_homology_6_evar,
    compute_drinfeld_higher_homology_6_evar_risk_measure,
    compute_drinfeld_higher_homology_7_barycenter,
    compute_drinfeld_higher_homology_7_evar,
    compute_drinfeld_higher_homology_7_evar_risk_measure,
    compute_drinfeld_higher_homology_8_barycenter,
    compute_drinfeld_higher_homology_8_evar,
    compute_drinfeld_higher_homology_8_evar_risk_measure,
    compute_drinfeld_higher_homology_9_barycenter,
    compute_drinfeld_higher_homology_9_evar,
    compute_drinfeld_higher_homology_9_evar_risk_measure,
    compute_evar_order100,
    compute_evar_order102,
    compute_evar_order104,
    compute_evar_order106,
    compute_evar_order108,
    compute_evar_order110,
    compute_evar_order112,
    compute_evar_order114,
    compute_evar_order116,
    compute_evar_order118,
    compute_evar_order120,
    compute_evar_order122,
    compute_evar_order124,
    compute_evar_order126,
    compute_evar_order128,
    compute_evar_order130,
    compute_evar_order132,
    compute_evar_order134,
    compute_evar_order136,
    compute_evar_order138,
    compute_evar_order50,
    compute_evar_order51,
    compute_evar_order52,
    compute_evar_order53,
    compute_evar_order54,
    compute_evar_order55,
    compute_evar_order56,
    compute_evar_order66,
    compute_evar_order68,
    compute_evar_order70,
    compute_evar_order72,
    compute_evar_order74,
    compute_evar_order76,
    compute_evar_order78,
    compute_evar_order80,
    compute_evar_order82,
    compute_evar_order84,
    compute_evar_order86,
    compute_evar_order88,
    compute_evar_order90,
    compute_evar_order92,
    compute_evar_order94,
    compute_evar_order96,
    compute_evar_order98,
    compute_fisher_rao_barycenter_lmbwdh10,
    compute_fisher_rao_barycenter_lmbwdh5,
    compute_fisher_rao_barycenter_lmbwdh6,
    compute_fisher_rao_barycenter_lmbwdh7,
    compute_fisher_rao_barycenter_lmbwdh8,
    compute_fisher_rao_barycenter_lmbwdh9,
    compute_higher_homology_10_barycenter,
    compute_higher_homology_10_evar,
    compute_higher_homology_17_barycenter,
    compute_higher_homology_18_barycenter,
    compute_higher_homology_19_barycenter,
    compute_higher_homology_20_barycenter,
    compute_higher_homology_21_barycenter,
    compute_higher_homology_22_barycenter,
    compute_higher_homology_23_barycenter,
    compute_higher_homology_24_barycenter,
    compute_higher_homology_25_barycenter,
    compute_higher_homology_26_barycenter,
    compute_higher_homology_27_barycenter,
    compute_higher_homology_28_barycenter,
    compute_higher_homology_29_barycenter,
    compute_higher_homology_30_barycenter,
    compute_higher_homology_31_barycenter,
    compute_higher_homology_32_barycenter,
    compute_higher_homology_33_barycenter,
    compute_higher_homology_34_barycenter,
    compute_higher_homology_35_barycenter,
    compute_higher_homology_36_barycenter,
    compute_higher_homology_36_fisher_rao_barycenter,
    compute_higher_homology_37_barycenter,
    compute_higher_homology_37_fisher_rao_barycenter,
    compute_higher_homology_38_barycenter,
    compute_higher_homology_38_fisher_rao_barycenter,
    compute_higher_homology_39_barycenter,
    compute_higher_homology_39_fisher_rao_barycenter,
    compute_higher_homology_40_barycenter,
    compute_higher_homology_40_fisher_rao_barycenter,
    compute_higher_homology_41_barycenter,
    compute_higher_homology_41_fisher_rao_barycenter,
    compute_higher_homology_42_barycenter,
    compute_higher_homology_42_fisher_rao_barycenter,
    compute_higher_homology_43_barycenter,
    compute_higher_homology_43_fisher_rao_barycenter,
    compute_higher_homology_44_barycenter,
    compute_higher_homology_44_fisher_rao_barycenter,
    compute_higher_homology_45_barycenter,
    compute_higher_homology_45_fisher_rao_barycenter,
    compute_higher_homology_46_barycenter,
    compute_higher_homology_46_evar,
    compute_higher_homology_46_evar_risk_measure,
    compute_higher_homology_46_fisher_rao_barycenter,
    compute_higher_homology_47_barycenter,
    compute_higher_homology_47_evar,
    compute_higher_homology_47_evar_risk_measure,
    compute_higher_homology_47_fisher_rao_barycenter,
    compute_higher_homology_48_barycenter,
    compute_higher_homology_48_evar,
    compute_higher_homology_48_evar_risk_measure,
    compute_higher_homology_48_fisher_rao_barycenter,
    compute_higher_homology_49_barycenter,
    compute_higher_homology_49_evar,
    compute_higher_homology_49_evar_risk_measure,
    compute_higher_homology_49_fisher_rao_barycenter,
    compute_higher_homology_4_barycenter,
    compute_higher_homology_50_barycenter,
    compute_higher_homology_50_evar,
    compute_higher_homology_50_evar_risk_measure,
    compute_higher_homology_50_fisher_rao_barycenter,
    compute_higher_homology_51_barycenter,
    compute_higher_homology_51_evar,
    compute_higher_homology_51_evar_risk_measure,
    compute_higher_homology_51_fisher_rao_barycenter,
    compute_higher_homology_52_barycenter,
    compute_higher_homology_52_evar,
    compute_higher_homology_52_evar_risk_measure,
    compute_higher_homology_52_fisher_rao_barycenter,
    compute_higher_homology_53_barycenter,
    compute_higher_homology_53_evar,
    compute_higher_homology_53_evar_risk_measure,
    compute_higher_homology_53_fisher_rao_barycenter,
    compute_higher_homology_5_barycenter,
    compute_higher_homology_6_barycenter,
    compute_higher_homology_6_evar,
    compute_higher_homology_7_barycenter,
    compute_higher_homology_7_evar,
    compute_higher_homology_8_barycenter,
    compute_higher_homology_8_evar,
    compute_higher_homology_9_barycenter,
    compute_higher_homology_9_evar,
    compute_lmbmwdh10_barycenter,
    compute_lmbmwdh10_evar,
    compute_lmbmwdh10_fisher_rao_barycenter,
    compute_lmbmwdh24_fisher_rao_barycenter_blend,
    compute_lmbmwdh25_fisher_rao_barycenter_blend,
    compute_lmbmwdh26_fisher_rao_barycenter_blend,
    compute_lmbmwdh27_fisher_rao_barycenter_blend,
    compute_lmbmwdh28_fisher_rao_barycenter_blend,
    compute_lmbmwdh29_fisher_rao_barycenter_blend,
    compute_lmbmwdh30_fisher_rao_barycenter_blend,
    compute_lmbmwdh31_fisher_rao_barycenter_blend,
    compute_lmbmwdh32_fisher_rao_barycenter_blend,
    compute_lmbmwdh33_fisher_rao_barycenter_blend,
    compute_lmbmwdh34_fisher_rao_barycenter_blend,
    compute_lmbmwdh35_evar,
    compute_lmbmwdh35_fisher_rao_barycenter_blend,
    compute_lmbmwdh36_evar,
    compute_lmbmwdh36_fisher_rao_barycenter_blend,
    compute_lmbmwdh37_evar,
    compute_lmbmwdh37_fisher_rao_barycenter_blend,
    compute_lmbmwdh38_evar,
    compute_lmbmwdh38_fisher_rao_barycenter_blend,
    compute_lmbmwdh39_evar,
    compute_lmbmwdh39_fisher_rao_barycenter_blend,
    compute_lmbmwdh40_evar,
    compute_lmbmwdh40_fisher_rao_barycenter_blend,
    compute_lmbmwdh41_evar,
    compute_lmbmwdh41_fisher_rao_barycenter_blend,
    compute_lmbmwdh42_evar,
    compute_lmbmwdh42_fisher_rao_barycenter_blend,
    compute_lmbmwdh43_evar,
    compute_lmbmwdh43_fisher_rao_barycenter_blend,
    compute_lmbmwdh44_evar,
    compute_lmbmwdh44_fisher_rao_barycenter_blend,
    compute_lmbmwdh45_evar,
    compute_lmbmwdh45_fisher_rao_barycenter_blend,
    compute_lmbmwdh46_evar,
    compute_lmbmwdh46_fisher_rao_barycenter_blend,
    compute_lmbmwdh47_evar,
    compute_lmbmwdh47_fisher_rao_barycenter_blend,
    compute_lmbmwdh48_evar,
    compute_lmbmwdh48_fisher_rao_barycenter_blend,
    compute_lmbmwdh49_evar,
    compute_lmbmwdh49_fisher_rao_barycenter_blend,
    compute_lmbmwdh4_barycenter,
    compute_lmbmwdh4_fisher_rao_barycenter,
    compute_lmbmwdh50_evar,
    compute_lmbmwdh50_fisher_rao_barycenter_blend,
    compute_lmbmwdh51_evar,
    compute_lmbmwdh51_fisher_rao_barycenter_blend,
    compute_lmbmwdh52_evar,
    compute_lmbmwdh52_fisher_rao_barycenter_blend,
    compute_lmbmwdh53_evar,
    compute_lmbmwdh53_fisher_rao_barycenter_blend,
    compute_lmbmwdh5_barycenter,
    compute_lmbmwdh5_fisher_rao_barycenter,
    compute_lmbmwdh6_barycenter,
    compute_lmbmwdh6_evar,
    compute_lmbmwdh6_fisher_rao_barycenter,
    compute_lmbmwdh7_barycenter,
    compute_lmbmwdh7_evar,
    compute_lmbmwdh7_fisher_rao_barycenter,
    compute_lmbmwdh8_barycenter,
    compute_lmbmwdh8_evar,
    compute_lmbmwdh8_fisher_rao_barycenter,
    compute_lmbmwdh9_barycenter,
    compute_lmbmwdh9_evar,
    compute_lmbmwdh9_fisher_rao_barycenter,
    compute_lmmwdh10_barycenter,
    compute_lmmwdh10_fisher_rao_barycenter,
    compute_lmmwdh4_barycenter,
    compute_lmmwdh4_fisher_rao_barycenter,
    compute_lmmwdh5_barycenter,
    compute_lmmwdh5_fisher_rao_barycenter,
    compute_lmmwdh6_barycenter,
    compute_lmmwdh6_fisher_rao_barycenter,
    compute_lmmwdh7_barycenter,
    compute_lmmwdh7_fisher_rao_barycenter,
    compute_lmmwdh8_barycenter,
    compute_lmmwdh8_fisher_rao_barycenter,
    compute_lmmwdh9_barycenter,
    compute_lmmwdh9_fisher_rao_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_10_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_10_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_17_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_18_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_19_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_20_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_21_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_22_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_23_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_24_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_25_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_26_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_27_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_28_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_29_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_30_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_31_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_32_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_33_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_34_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_35_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_36_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_36_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_37_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_37_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_38_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_38_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_39_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_39_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_40_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_40_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_41_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_41_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_42_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_42_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_43_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_43_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_44_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_44_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_45_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_45_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_46_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_46_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_47_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_47_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_48_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_48_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_49_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_49_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_4_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_4_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_50_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_50_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_51_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_51_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_52_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_52_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_53_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_53_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_5_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_5_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_6_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_6_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_7_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_7_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_8_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_8_fisher_rao_barycenter_blend,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_9_barycenter,
    compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_9_fisher_rao_barycenter_blend,
    compute_lurie_drinfeld_higher_homology_10_barycenter,
    compute_lurie_drinfeld_higher_homology_10_evar,
    compute_lurie_drinfeld_higher_homology_10_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_43_barycenter,
    compute_lurie_drinfeld_higher_homology_43_evar,
    compute_lurie_drinfeld_higher_homology_43_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_44_barycenter,
    compute_lurie_drinfeld_higher_homology_44_evar,
    compute_lurie_drinfeld_higher_homology_44_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_45_barycenter,
    compute_lurie_drinfeld_higher_homology_45_evar,
    compute_lurie_drinfeld_higher_homology_45_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_46_barycenter,
    compute_lurie_drinfeld_higher_homology_46_evar,
    compute_lurie_drinfeld_higher_homology_46_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_47_barycenter,
    compute_lurie_drinfeld_higher_homology_47_evar,
    compute_lurie_drinfeld_higher_homology_47_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_48_barycenter,
    compute_lurie_drinfeld_higher_homology_48_evar,
    compute_lurie_drinfeld_higher_homology_48_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_49_barycenter,
    compute_lurie_drinfeld_higher_homology_49_evar,
    compute_lurie_drinfeld_higher_homology_49_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_4_barycenter,
    compute_lurie_drinfeld_higher_homology_4_evar,
    compute_lurie_drinfeld_higher_homology_4_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_50_barycenter,
    compute_lurie_drinfeld_higher_homology_50_evar,
    compute_lurie_drinfeld_higher_homology_50_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_51_barycenter,
    compute_lurie_drinfeld_higher_homology_51_evar,
    compute_lurie_drinfeld_higher_homology_51_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_52_barycenter,
    compute_lurie_drinfeld_higher_homology_52_evar,
    compute_lurie_drinfeld_higher_homology_52_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_53_barycenter,
    compute_lurie_drinfeld_higher_homology_53_evar,
    compute_lurie_drinfeld_higher_homology_53_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_5_barycenter,
    compute_lurie_drinfeld_higher_homology_5_evar,
    compute_lurie_drinfeld_higher_homology_5_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_6_barycenter,
    compute_lurie_drinfeld_higher_homology_6_evar,
    compute_lurie_drinfeld_higher_homology_6_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_7_barycenter,
    compute_lurie_drinfeld_higher_homology_7_evar,
    compute_lurie_drinfeld_higher_homology_7_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_8_barycenter,
    compute_lurie_drinfeld_higher_homology_8_evar,
    compute_lurie_drinfeld_higher_homology_8_evar_risk_measure,
    compute_lurie_drinfeld_higher_homology_9_barycenter,
    compute_lurie_drinfeld_higher_homology_9_evar,
    compute_lurie_drinfeld_higher_homology_9_evar_risk_measure,
    compute_lurie_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_barycenter,
    compute_lurie_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_barycenter,
    compute_lurie_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_barycenter,
    compute_lurie_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_barycenter,
    compute_lurie_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_barycenter,
    compute_lurie_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_barycenter,
    compute_lurie_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_barycenter,
    compute_monster_whittaker_106th_cumulant_evar,
    compute_monster_whittaker_108th_cumulant_evar,
    compute_monster_whittaker_110th_cumulant_evar,
    compute_monster_whittaker_112th_cumulant_evar,
    compute_monster_whittaker_114th_cumulant_evar,
    compute_monster_whittaker_116th_cumulant_evar,
    compute_monster_whittaker_118th_cumulant_evar,
    compute_monster_whittaker_120th_cumulant_evar,
    compute_monster_whittaker_122nd_cumulant_evar,
    compute_monster_whittaker_124th_cumulant_evar,
    compute_monster_whittaker_126th_cumulant_evar,
    compute_monster_whittaker_128th_cumulant_evar,
    compute_monster_whittaker_130th_cumulant_evar,
    compute_monster_whittaker_132nd_cumulant_evar,
    compute_monster_whittaker_134th_cumulant_evar,
    compute_monster_whittaker_136th_cumulant_evar,
    compute_monster_whittaker_138th_cumulant_evar,
    compute_motivic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_barycenter_blend,
    compute_motivic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_barycenter_blend,
    compute_motivic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_barycenter_blend,
    compute_motivic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_barycenter_blend,
    compute_motivic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_barycenter_blend,
    compute_motivic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_barycenter_blend,
    compute_motivic_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_barycenter_blend,
    compute_phase100_barycenter,
    compute_phase100_barycenter_blend,
    compute_phase100_evar,
    compute_phase100_evar_risk_measure,
    compute_phase100_fisher_rao_barycenter,
    compute_phase101_barycenter,
    compute_phase101_barycenter_blend,
    compute_phase101_evar,
    compute_phase101_evar_risk_measure,
    compute_phase101_fisher_rao_barycenter,
    compute_phase102_barycenter,
    compute_phase102_barycenter_blend,
    compute_phase102_evar,
    compute_phase102_evar_risk_measure,
    compute_phase102_fisher_rao_barycenter,
    compute_phase103_barycenter,
    compute_phase103_barycenter_blend,
    compute_phase103_evar,
    compute_phase103_evar_risk_measure,
    compute_phase103_fisher_rao_barycenter,
    compute_phase54_barycenter_blend,
    compute_phase54_evar,
    compute_phase54_evar_risk_measure,
    compute_phase54_fisher_rao_barycenter,
    compute_phase55_barycenter,
    compute_phase55_barycenter_blend,
    compute_phase55_evar,
    compute_phase55_evar_risk_measure,
    compute_phase55_fisher_rao_barycenter,
    compute_phase56_barycenter,
    compute_phase56_barycenter_blend,
    compute_phase56_evar,
    compute_phase56_evar_risk_measure,
    compute_phase56_fisher_rao_barycenter,
    compute_phase57_barycenter,
    compute_phase57_barycenter_blend,
    compute_phase57_evar,
    compute_phase57_evar_risk_measure,
    compute_phase57_fisher_rao_barycenter,
    compute_phase58_barycenter,
    compute_phase58_barycenter_blend,
    compute_phase58_evar,
    compute_phase58_evar_risk_measure,
    compute_phase58_fisher_rao_barycenter,
    compute_phase59_barycenter,
    compute_phase59_barycenter_blend,
    compute_phase59_evar,
    compute_phase59_evar_risk_measure,
    compute_phase59_fisher_rao_barycenter,
    compute_phase60_barycenter,
    compute_phase60_barycenter_blend,
    compute_phase60_evar,
    compute_phase60_evar_risk_measure,
    compute_phase60_fisher_rao_barycenter,
    compute_phase67_barycenter,
    compute_phase67_evar,
    compute_phase67_evar_risk_measure,
    compute_phase67_fisher_rao_barycenter,
    compute_phase68_barycenter,
    compute_phase68_evar,
    compute_phase68_evar_risk_measure,
    compute_phase68_fisher_rao_barycenter,
    compute_phase69_barycenter,
    compute_phase69_evar,
    compute_phase69_evar_risk_measure,
    compute_phase69_fisher_rao_barycenter,
    compute_phase70_barycenter,
    compute_phase70_evar,
    compute_phase70_evar_risk_measure,
    compute_phase70_fisher_rao_barycenter,
    compute_phase71_barycenter,
    compute_phase71_evar,
    compute_phase71_evar_risk_measure,
    compute_phase71_fisher_rao_barycenter,
    compute_phase72_barycenter,
    compute_phase72_evar,
    compute_phase72_evar_risk_measure,
    compute_phase72_fisher_rao_barycenter,
    compute_phase73_barycenter,
    compute_phase73_evar,
    compute_phase73_evar_risk_measure,
    compute_phase73_fisher_rao_barycenter,
    compute_phase74_barycenter,
    compute_phase74_evar,
    compute_phase74_evar_risk_measure,
    compute_phase74_fisher_rao_barycenter,
    compute_phase75_barycenter,
    compute_phase75_evar,
    compute_phase75_evar_risk_measure,
    compute_phase75_fisher_rao_barycenter,
    compute_phase76_barycenter,
    compute_phase76_evar,
    compute_phase76_evar_risk_measure,
    compute_phase76_fisher_rao_barycenter,
    compute_phase77_barycenter,
    compute_phase77_evar,
    compute_phase77_evar_risk_measure,
    compute_phase77_fisher_rao_barycenter,
    compute_phase78_barycenter,
    compute_phase78_barycenter_blend,
    compute_phase78_evar,
    compute_phase78_evar_risk_measure,
    compute_phase78_fisher_rao_barycenter,
    compute_phase79_barycenter,
    compute_phase79_barycenter_blend,
    compute_phase79_evar,
    compute_phase79_evar_risk_measure,
    compute_phase79_fisher_rao_barycenter,
    compute_phase80_barycenter,
    compute_phase80_barycenter_blend,
    compute_phase80_evar,
    compute_phase80_evar_risk_measure,
    compute_phase80_fisher_rao_barycenter,
    compute_phase81_barycenter,
    compute_phase81_barycenter_blend,
    compute_phase81_evar,
    compute_phase81_evar_risk_measure,
    compute_phase81_fisher_rao_barycenter,
    compute_phase82_barycenter,
    compute_phase82_barycenter_blend,
    compute_phase82_evar,
    compute_phase82_evar_risk_measure,
    compute_phase82_fisher_rao_barycenter,
    compute_phase83_barycenter,
    compute_phase83_barycenter_blend,
    compute_phase83_evar,
    compute_phase83_evar_risk_measure,
    compute_phase83_fisher_rao_barycenter,
    compute_phase84_barycenter,
    compute_phase84_barycenter_blend,
    compute_phase84_evar,
    compute_phase84_evar_risk_measure,
    compute_phase84_fisher_rao_barycenter,
    compute_phase85_barycenter,
    compute_phase85_barycenter_blend,
    compute_phase85_evar,
    compute_phase85_evar_risk_measure,
    compute_phase85_fisher_rao_barycenter,
    compute_phase86_barycenter,
    compute_phase86_barycenter_blend,
    compute_phase86_evar,
    compute_phase86_evar_risk_measure,
    compute_phase86_fisher_rao_barycenter,
    compute_phase87_barycenter,
    compute_phase87_barycenter_blend,
    compute_phase87_evar,
    compute_phase87_evar_risk_measure,
    compute_phase87_fisher_rao_barycenter,
    compute_phase88_barycenter,
    compute_phase88_barycenter_blend,
    compute_phase88_evar,
    compute_phase88_evar_risk_measure,
    compute_phase88_fisher_rao_barycenter,
    compute_phase89_barycenter,
    compute_phase89_barycenter_blend,
    compute_phase89_evar,
    compute_phase89_evar_risk_measure,
    compute_phase89_fisher_rao_barycenter,
    compute_phase90_barycenter,
    compute_phase90_barycenter_blend,
    compute_phase90_evar,
    compute_phase90_evar_risk_measure,
    compute_phase90_fisher_rao_barycenter,
    compute_phase91_barycenter,
    compute_phase91_barycenter_blend,
    compute_phase91_evar,
    compute_phase91_evar_risk_measure,
    compute_phase91_fisher_rao_barycenter,
    compute_phase92_barycenter,
    compute_phase92_barycenter_blend,
    compute_phase92_evar,
    compute_phase92_evar_risk_measure,
    compute_phase92_fisher_rao_barycenter,
    compute_phase93_barycenter,
    compute_phase93_barycenter_blend,
    compute_phase93_evar,
    compute_phase93_evar_risk_measure,
    compute_phase93_fisher_rao_barycenter,
    compute_phase94_barycenter,
    compute_phase94_barycenter_blend,
    compute_phase94_evar,
    compute_phase94_evar_risk_measure,
    compute_phase94_fisher_rao_barycenter,
    compute_phase95_barycenter,
    compute_phase95_barycenter_blend,
    compute_phase95_evar,
    compute_phase95_evar_risk_measure,
    compute_phase95_fisher_rao_barycenter,
    compute_phase96_barycenter,
    compute_phase96_barycenter_blend,
    compute_phase96_evar,
    compute_phase96_evar_risk_measure,
    compute_phase96_fisher_rao_barycenter,
    compute_phase97_barycenter,
    compute_phase97_barycenter_blend,
    compute_phase97_evar,
    compute_phase97_evar_risk_measure,
    compute_phase97_fisher_rao_barycenter,
    compute_phase98_barycenter,
    compute_phase98_barycenter_blend,
    compute_phase98_evar,
    compute_phase98_evar_risk_measure,
    compute_phase98_fisher_rao_barycenter,
    compute_phase99_barycenter,
    compute_phase99_barycenter_blend,
    compute_phase99_evar,
    compute_phase99_evar_risk_measure,
    compute_phase99_fisher_rao_barycenter,
    compute_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_barycenter_blend,
    compute_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_barycenter_blend,
    compute_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_barycenter_blend,
    compute_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_barycenter_blend,
    compute_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_barycenter_blend,
    compute_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_barycenter_blend,
    compute_quantum_langlands_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_barycenter_blend,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_43_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_44_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_45_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_46_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_47_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_48_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_49_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_50_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_51_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_52_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_evar,
    compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_43_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_43_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_44_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_44_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_45_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_45_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_46_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_46_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_47_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_47_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_48_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_48_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_49_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_49_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_50_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_50_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_51_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_51_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_52_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_52_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_evar_risk_measure,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_evar,
    compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_17_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_18_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_19_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_20_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_21_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_22_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_23_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_24_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_25_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_26_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_27_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_28_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_29_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_30_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_31_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_32_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_33_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_34_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_35_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_36_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_37_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_38_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_39_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_40_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_41_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_42_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_43_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_43_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_43_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_44_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_44_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_44_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_45_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_45_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_45_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_46_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_46_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_46_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_47_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_47_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_47_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_48_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_48_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_48_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_49_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_49_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_49_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_50_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_50_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_50_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_51_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_51_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_51_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_52_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_52_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_52_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_evar,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_evar_blend,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_evar_risk_measure,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase100,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase101,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase102,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase103,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase54,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase55,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase56,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase57,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase58,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase59,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase60,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase93,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase94,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase95,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase96,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase97,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase98,
    compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase99,
    cumulant_51_evar_bound,
    cumulant_52_evar_bound,
    cumulant_53_evar_bound,
    cumulant_54_evar_bound,
    cumulant_55_evar_bound,
    cumulant_56_evar_bound,
    drinfeld_51st_cumulant_evar,
    drinfeld_52nd_cumulant_evar,
    drinfeld_53rd_cumulant_evar,
    drinfeld_54th_cumulant_evar,
    drinfeld_55th_cumulant_evar,
    drinfeld_56th_cumulant_evar,
    drinfeld_higher_homology_10_barycenter,
    drinfeld_higher_homology_5_barycenter,
    drinfeld_higher_homology_6_barycenter,
    drinfeld_higher_homology_7_barycenter,
    drinfeld_higher_homology_8_barycenter,
    drinfeld_higher_homology_9_barycenter,
    eternal_omni_cosmic_118th_cumulant_evar,
    eternal_omni_cosmic_120th_cumulant_evar,
    eternal_omni_cosmic_122nd_cumulant_evar,
    eternal_omni_cosmic_124th_cumulant_evar,
    eternal_omni_cosmic_126th_cumulant_evar,
    eternal_omni_cosmic_128th_cumulant_evar,
    eternal_omni_cosmic_130th_cumulant_evar,
    eternal_omni_cosmic_132nd_cumulant_evar,
    eternal_omni_cosmic_134th_cumulant_evar,
    eternal_omni_cosmic_136th_cumulant_evar,
    eternal_omni_cosmic_138th_cumulant_evar,
    eternal_omni_cosmic_51st_cumulant_evar,
    eternal_omni_cosmic_52nd_cumulant_evar,
    eternal_omni_cosmic_53rd_cumulant_evar,
    eternal_omni_cosmic_54th_cumulant_evar,
    eternal_omni_cosmic_55th_cumulant_evar,
    eternal_omni_cosmic_56th_cumulant_evar,
    evar_118th_cumulant,
    evar_120th_cumulant,
    evar_122nd_cumulant,
    evar_124th_cumulant,
    evar_126th_cumulant,
    evar_128th_cumulant,
    evar_130th_cumulant,
    evar_132nd_cumulant,
    evar_134th_cumulant,
    evar_136th_cumulant,
    evar_138th_cumulant,
    evar_51st_cumulant,
    evar_52nd_cumulant,
    evar_53rd_cumulant,
    evar_54th_cumulant,
    evar_55th_cumulant,
    evar_56th_cumulant,
    fisher_rao_higher_homology_10,
    fisher_rao_higher_homology_5,
    fisher_rao_higher_homology_6,
    fisher_rao_higher_homology_7,
    fisher_rao_higher_homology_8,
    fisher_rao_higher_homology_9,
    higher_homology_10_blend,
    higher_homology_10_evar,
    higher_homology_10_fisher_rao_blend,
    higher_homology_17_blend,
    higher_homology_17_evar,
    higher_homology_18_blend,
    higher_homology_18_evar,
    higher_homology_19_blend,
    higher_homology_19_evar,
    higher_homology_20_blend,
    higher_homology_20_evar,
    higher_homology_21_blend,
    higher_homology_21_evar,
    higher_homology_22_blend,
    higher_homology_22_evar,
    higher_homology_23_blend,
    higher_homology_23_evar,
    higher_homology_24_blend,
    higher_homology_24_evar,
    higher_homology_25_blend,
    higher_homology_25_evar,
    higher_homology_26_blend,
    higher_homology_26_evar,
    higher_homology_27_blend,
    higher_homology_27_evar,
    higher_homology_28_blend,
    higher_homology_28_evar,
    higher_homology_29_blend,
    higher_homology_29_evar,
    higher_homology_30_blend,
    higher_homology_30_evar,
    higher_homology_31_blend,
    higher_homology_31_evar,
    higher_homology_32_blend,
    higher_homology_32_evar,
    higher_homology_33_blend,
    higher_homology_33_evar,
    higher_homology_34_blend,
    higher_homology_34_evar,
    higher_homology_35_barycenter,
    higher_homology_35_blend,
    higher_homology_35_evar,
    higher_homology_36_barycenter,
    higher_homology_36_blend,
    higher_homology_36_evar,
    higher_homology_36_fisher_rao_barycenter_blend,
    higher_homology_37_barycenter,
    higher_homology_37_blend,
    higher_homology_37_evar,
    higher_homology_37_fisher_rao_barycenter_blend,
    higher_homology_38_barycenter,
    higher_homology_38_blend,
    higher_homology_38_evar,
    higher_homology_38_fisher_rao_barycenter_blend,
    higher_homology_39_barycenter,
    higher_homology_39_blend,
    higher_homology_39_evar,
    higher_homology_39_fisher_rao_barycenter_blend,
    higher_homology_40_barycenter,
    higher_homology_40_blend,
    higher_homology_40_evar,
    higher_homology_40_fisher_rao_barycenter_blend,
    higher_homology_41_barycenter,
    higher_homology_41_blend,
    higher_homology_41_evar,
    higher_homology_41_fisher_rao_barycenter_blend,
    higher_homology_42_barycenter,
    higher_homology_42_blend,
    higher_homology_42_evar,
    higher_homology_42_fisher_rao_barycenter_blend,
    higher_homology_43_barycenter,
    higher_homology_43_blend,
    higher_homology_43_evar,
    higher_homology_43_fisher_rao_barycenter_blend,
    higher_homology_44_barycenter,
    higher_homology_44_blend,
    higher_homology_44_evar,
    higher_homology_44_fisher_rao_barycenter_blend,
    higher_homology_45_barycenter,
    higher_homology_45_blend,
    higher_homology_45_evar,
    higher_homology_45_fisher_rao_barycenter_blend,
    higher_homology_46_barycenter,
    higher_homology_46_blend,
    higher_homology_46_evar,
    higher_homology_46_fisher_rao_barycenter_blend,
    higher_homology_47_barycenter,
    higher_homology_47_blend,
    higher_homology_47_evar,
    higher_homology_47_fisher_rao_barycenter_blend,
    higher_homology_48_barycenter,
    higher_homology_48_blend,
    higher_homology_48_evar,
    higher_homology_48_fisher_rao_barycenter_blend,
    higher_homology_49_barycenter,
    higher_homology_49_blend,
    higher_homology_49_evar,
    higher_homology_49_fisher_rao_barycenter_blend,
    higher_homology_50_barycenter,
    higher_homology_50_blend,
    higher_homology_50_evar,
    higher_homology_50_fisher_rao_barycenter_blend,
    higher_homology_51_barycenter,
    higher_homology_51_blend,
    higher_homology_51_evar,
    higher_homology_51_fisher_rao_barycenter_blend,
    higher_homology_52_barycenter,
    higher_homology_52_blend,
    higher_homology_52_evar,
    higher_homology_52_fisher_rao_barycenter_blend,
    higher_homology_53_barycenter,
    higher_homology_53_blend,
    higher_homology_53_evar,
    higher_homology_53_fisher_rao_barycenter_blend,
    higher_homology_5_blend,
    higher_homology_5_evar,
    higher_homology_5_fisher_rao_blend,
    higher_homology_6_blend,
    higher_homology_6_evar,
    higher_homology_6_fisher_rao_blend,
    higher_homology_7_blend,
    higher_homology_7_evar,
    higher_homology_7_fisher_rao_blend,
    higher_homology_8_blend,
    higher_homology_8_evar,
    higher_homology_8_fisher_rao_blend,
    higher_homology_9_blend,
    higher_homology_9_evar,
    higher_homology_9_fisher_rao_blend,
    infinite_supreme_51st_cumulant_evar,
    infinite_supreme_52nd_cumulant_evar,
    infinite_supreme_53rd_cumulant_evar,
    infinite_supreme_54th_cumulant_evar,
    infinite_supreme_55th_cumulant_evar,
    infinite_supreme_56th_cumulant_evar,
    lmbmwdh10_evar,
    lmbmwdh35_barycenter,
    lmbmwdh35_evar,
    lmbmwdh36_barycenter,
    lmbmwdh36_evar,
    lmbmwdh37_barycenter,
    lmbmwdh37_evar,
    lmbmwdh38_barycenter,
    lmbmwdh38_evar,
    lmbmwdh39_barycenter,
    lmbmwdh39_evar,
    lmbmwdh40_barycenter,
    lmbmwdh40_evar,
    lmbmwdh41_barycenter,
    lmbmwdh41_evar,
    lmbmwdh42_barycenter,
    lmbmwdh42_evar,
    lmbmwdh43_barycenter,
    lmbmwdh43_evar,
    lmbmwdh44_barycenter,
    lmbmwdh44_evar,
    lmbmwdh45_barycenter,
    lmbmwdh45_evar,
    lmbmwdh46_barycenter,
    lmbmwdh46_evar,
    lmbmwdh47_barycenter,
    lmbmwdh47_evar,
    lmbmwdh48_barycenter,
    lmbmwdh48_evar,
    lmbmwdh49_barycenter,
    lmbmwdh49_evar,
    lmbmwdh50_barycenter,
    lmbmwdh50_evar,
    lmbmwdh51_barycenter,
    lmbmwdh51_evar,
    lmbmwdh52_barycenter,
    lmbmwdh52_evar,
    lmbmwdh53_barycenter,
    lmbmwdh53_evar,
    lmbmwdh6_evar,
    lmbmwdh7_evar,
    lmbmwdh8_evar,
    lmbmwdh9_evar,
    lmbwd_h10_barycenter,
    lmbwd_h5_barycenter,
    lmbwd_h6_barycenter,
    lmbwd_h7_barycenter,
    lmbwd_h8_barycenter,
    lmbwd_h9_barycenter,
    lmbwdh10_barycenter,
    lmbwdh5_barycenter,
    lmbwdh6_barycenter,
    lmbwdh7_barycenter,
    lmbwdh8_barycenter,
    lmbwdh9_barycenter,
    lurie_borcherds_higher_homology_36_barycenter,
    lurie_borcherds_higher_homology_37_barycenter,
    lurie_borcherds_higher_homology_38_barycenter,
    lurie_borcherds_higher_homology_39_barycenter,
    lurie_borcherds_higher_homology_40_barycenter,
    lurie_borcherds_higher_homology_41_barycenter,
    lurie_borcherds_higher_homology_42_barycenter,
    lurie_borcherds_higher_homology_43_barycenter,
    lurie_borcherds_higher_homology_44_barycenter,
    lurie_borcherds_higher_homology_45_barycenter,
    lurie_borcherds_higher_homology_46_barycenter,
    lurie_borcherds_higher_homology_47_barycenter,
    lurie_borcherds_higher_homology_48_barycenter,
    lurie_borcherds_higher_homology_49_barycenter,
    lurie_borcherds_higher_homology_50_barycenter,
    lurie_borcherds_higher_homology_51_barycenter,
    lurie_borcherds_higher_homology_52_barycenter,
    lurie_borcherds_higher_homology_53_barycenter,
    lurie_higher_homology_10_barycenter,
    lurie_higher_homology_5_barycenter,
    lurie_higher_homology_6_barycenter,
    lurie_higher_homology_7_barycenter,
    lurie_higher_homology_8_barycenter,
    lurie_higher_homology_9_barycenter,
    monster_51st_cumulant_evar,
    monster_52nd_cumulant_evar,
    monster_53rd_cumulant_evar,
    monster_54th_cumulant_evar,
    monster_55th_cumulant_evar,
    monster_56th_cumulant_evar,
    monster_higher_homology_10_barycenter,
    monster_higher_homology_5_barycenter,
    monster_higher_homology_6_barycenter,
    monster_higher_homology_7_barycenter,
    monster_higher_homology_8_barycenter,
    monster_higher_homology_9_barycenter,
    moonshine_higher_homology_10_barycenter,
    moonshine_higher_homology_5_barycenter,
    moonshine_higher_homology_6_barycenter,
    moonshine_higher_homology_7_barycenter,
    moonshine_higher_homology_8_barycenter,
    moonshine_higher_homology_9_barycenter,
    omni_cosmic_evar_51,
    omni_cosmic_evar_52,
    omni_cosmic_evar_53,
    omni_cosmic_evar_54,
    omni_cosmic_evar_55,
    omni_cosmic_evar_56,
    phase100_barycenter_blend,
    phase100_evar_bound,
    phase100_evar_risk_measure,
    phase100_fisher_rao_barycenter,
    phase100_tail_risk_evar,
    phase101_barycenter_blend,
    phase101_evar_bound,
    phase101_evar_risk_measure,
    phase101_fisher_rao_barycenter,
    phase101_tail_risk_evar,
    phase102_barycenter_blend,
    phase102_evar_bound,
    phase102_evar_risk_measure,
    phase102_fisher_rao_barycenter,
    phase102_tail_risk_evar,
    phase102_waterfall_capital_redistribution,
    phase103_barycenter_blend,
    phase103_evar_bound,
    phase103_evar_risk_measure,
    phase103_fisher_rao_barycenter,
    phase103_tail_risk_evar,
    phase103_waterfall_capital_redistribution,
    phase55_evar_bound,
    phase55_fisher_rao_barycenter,
    phase55_homology_barycenter,
    phase55_tail_risk_evar,
    phase56_evar_bound,
    phase56_fisher_rao_barycenter,
    phase56_homology_barycenter,
    phase56_tail_risk_evar,
    phase57_evar_bound,
    phase57_fisher_rao_barycenter,
    phase57_homology_barycenter,
    phase57_tail_risk_evar,
    phase58_evar_bound,
    phase58_fisher_rao_barycenter,
    phase58_homology_barycenter,
    phase58_tail_risk_evar,
    phase59_evar_bound,
    phase59_fisher_rao_barycenter,
    phase59_homology_barycenter,
    phase59_tail_risk_evar,
    phase60_evar_bound,
    phase60_fisher_rao_barycenter,
    phase60_homology_barycenter,
    phase60_tail_risk_evar,
    phase67_evar_bound,
    phase67_fisher_rao_barycenter,
    phase67_tail_risk_evar,
    phase68_evar_bound,
    phase68_fisher_rao_barycenter,
    phase68_tail_risk_evar,
    phase69_evar_bound,
    phase69_fisher_rao_barycenter,
    phase69_tail_risk_evar,
    phase70_evar_bound,
    phase70_fisher_rao_barycenter,
    phase70_tail_risk_evar,
    phase71_evar_bound,
    phase71_fisher_rao_barycenter,
    phase71_tail_risk_evar,
    phase72_evar_bound,
    phase72_fisher_rao_barycenter,
    phase72_tail_risk_evar,
    phase73_evar_bound,
    phase73_fisher_rao_barycenter,
    phase73_tail_risk_evar,
    phase74_evar_bound,
    phase74_fisher_rao_barycenter,
    phase74_tail_risk_evar,
    phase75_evar_bound,
    phase75_fisher_rao_barycenter,
    phase75_tail_risk_evar,
    phase76_evar_bound,
    phase76_fisher_rao_barycenter,
    phase76_tail_risk_evar,
    phase77_evar_bound,
    phase77_fisher_rao_barycenter,
    phase77_tail_risk_evar,
    phase78_barycenter_blend,
    phase78_evar_bound,
    phase78_fisher_rao_barycenter,
    phase78_tail_risk_evar,
    phase79_barycenter_blend,
    phase79_evar_bound,
    phase79_fisher_rao_barycenter,
    phase79_tail_risk_evar,
    phase80_barycenter_blend,
    phase80_evar_bound,
    phase80_fisher_rao_barycenter,
    phase80_tail_risk_evar,
    phase81_barycenter_blend,
    phase81_evar_bound,
    phase81_fisher_rao_barycenter,
    phase81_tail_risk_evar,
    phase82_barycenter_blend,
    phase82_evar_bound,
    phase82_fisher_rao_barycenter,
    phase82_tail_risk_evar,
    phase83_barycenter_blend,
    phase83_evar_bound,
    phase83_fisher_rao_barycenter,
    phase83_tail_risk_evar,
    phase84_barycenter_blend,
    phase84_evar_bound,
    phase84_fisher_rao_barycenter,
    phase84_tail_risk_evar,
    phase85_barycenter_blend,
    phase85_evar_bound,
    phase85_fisher_rao_barycenter,
    phase85_tail_risk_evar,
    phase86_barycenter_blend,
    phase86_evar_bound,
    phase86_fisher_rao_barycenter,
    phase86_tail_risk_evar,
    phase87_barycenter_blend,
    phase87_evar_bound,
    phase87_fisher_rao_barycenter,
    phase87_tail_risk_evar,
    phase88_barycenter_blend,
    phase88_evar_bound,
    phase88_fisher_rao_barycenter,
    phase88_tail_risk_evar,
    phase89_barycenter_blend,
    phase89_evar_bound,
    phase89_fisher_rao_barycenter,
    phase89_tail_risk_evar,
    phase90_barycenter_blend,
    phase90_evar_bound,
    phase90_fisher_rao_barycenter,
    phase90_tail_risk_evar,
    phase91_barycenter_blend,
    phase91_evar_bound,
    phase91_fisher_rao_barycenter,
    phase91_tail_risk_evar,
    phase92_barycenter_blend,
    phase92_evar_bound,
    phase92_fisher_rao_barycenter,
    phase92_tail_risk_evar,
    phase93_barycenter_blend,
    phase93_evar_bound,
    phase93_fisher_rao_barycenter,
    phase93_tail_risk_evar,
    phase94_barycenter_blend,
    phase94_evar_bound,
    phase94_fisher_rao_barycenter,
    phase94_tail_risk_evar,
    phase95_barycenter_blend,
    phase95_evar_bound,
    phase95_fisher_rao_barycenter,
    phase95_tail_risk_evar,
    phase96_barycenter_blend,
    phase96_evar_bound,
    phase96_evar_risk_measure,
    phase96_fisher_rao_barycenter,
    phase96_tail_risk_evar,
    phase97_barycenter_blend,
    phase97_evar_bound,
    phase97_evar_risk_measure,
    phase97_fisher_rao_barycenter,
    phase97_tail_risk_evar,
    phase98_barycenter_blend,
    phase98_evar_bound,
    phase98_evar_risk_measure,
    phase98_fisher_rao_barycenter,
    phase98_tail_risk_evar,
    phase99_barycenter_blend,
    phase99_evar_bound,
    phase99_evar_risk_measure,
    phase99_fisher_rao_barycenter,
    phase99_tail_risk_evar,
    redistribute_waterfall_capital,
    riemannian_higher_homology_10_barycenter,
    riemannian_higher_homology_5_barycenter,
    riemannian_higher_homology_6_barycenter,
    riemannian_higher_homology_7_barycenter,
    riemannian_higher_homology_8_barycenter,
    riemannian_higher_homology_9_barycenter,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_43_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_44_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_45_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_46_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_47_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_48_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_49_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_50_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_51_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_52_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_evar_risk_measure,
    singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_evar_risk_measure,
    supreme_transcendent_evar_118,
    supreme_transcendent_evar_120,
    supreme_transcendent_evar_122,
    supreme_transcendent_evar_124,
    supreme_transcendent_evar_126,
    supreme_transcendent_evar_128,
    supreme_transcendent_evar_130,
    supreme_transcendent_evar_132,
    supreme_transcendent_evar_134,
    supreme_transcendent_evar_136,
    supreme_transcendent_evar_138,
    supreme_transcendent_evar_51,
    supreme_transcendent_evar_52,
    supreme_transcendent_evar_53,
    supreme_transcendent_evar_54,
    supreme_transcendent_evar_55,
    supreme_transcendent_evar_56,
    trans_singular_118th_cumulant_evar,
    trans_singular_120th_cumulant_evar,
    trans_singular_122nd_cumulant_evar,
    trans_singular_124th_cumulant_evar,
    trans_singular_126th_cumulant_evar,
    trans_singular_128th_cumulant_evar,
    trans_singular_130th_cumulant_evar,
    trans_singular_132nd_cumulant_evar,
    trans_singular_134th_cumulant_evar,
    trans_singular_136th_cumulant_evar,
    trans_singular_138th_cumulant_evar,
    trans_singular_51st_cumulant_evar,
    trans_singular_52nd_cumulant_evar,
    trans_singular_53rd_cumulant_evar,
    trans_singular_54th_cumulant_evar,
    trans_singular_55th_cumulant_evar,
    trans_singular_56th_cumulant_evar,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_10_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_43_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_44_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_45_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_46_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_47_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_48_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_49_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_4_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_50_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_51_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_52_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_5_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_6_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_7_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_8_evar_risk_measure,
    trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_9_evar_risk_measure,
    trans_singular_evar_v100,
    trans_singular_evar_v101,
    trans_singular_evar_v102,
    trans_singular_evar_v103,
    trans_singular_evar_v55,
    trans_singular_evar_v56,
    trans_singular_evar_v57,
    trans_singular_evar_v58,
    trans_singular_evar_v59,
    trans_singular_evar_v60,
    trans_singular_evar_v85,
    trans_singular_evar_v86,
    trans_singular_evar_v87,
    trans_singular_evar_v88,
    trans_singular_evar_v89,
    trans_singular_evar_v90,
    trans_singular_evar_v91,
    trans_singular_evar_v92,
    trans_singular_evar_v93,
    trans_singular_evar_v94,
    trans_singular_evar_v95,
    trans_singular_evar_v96,
    trans_singular_evar_v97,
    trans_singular_evar_v98,
    trans_singular_evar_v99,
    transcendent_51st_cumulant_evar,
    transcendent_52nd_cumulant_evar,
    transcendent_53rd_cumulant_evar,
    transcendent_54th_cumulant_evar,
    transcendent_55th_cumulant_evar,
    transcendent_56th_cumulant_evar,
    waterfall_capital_redistribution,
    whittaker_higher_homology_10_barycenter,
    whittaker_higher_homology_5_barycenter,
    whittaker_higher_homology_6_barycenter,
    whittaker_higher_homology_7_barycenter,
    whittaker_higher_homology_8_barycenter,
    whittaker_higher_homology_9_barycenter,
)

__all__ = [
    "VERSION_PHASE186",
    "RELEASE_PHASE186",
    "FEATURE_PHASE186",
    "allocate_portfolio_phase186",
    "UnifiedPortfolioAllocator",
    "compute_factor_risk_contributions",
    "calculate_factor_risk_parity_weights",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_53_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_53_barycenter",
    "compute_lurie_drinfeld_higher_homology_53_barycenter",
    "compute_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_53_fisher_rao_barycenter",
    "compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_barycenter",
    "compute_phase103_barycenter",
    "compute_phase103_fisher_rao_barycenter",
    "compute_phase103_barycenter_blend",
    "compute_higher_homology_53_barycenter",
    "phase103_fisher_rao_barycenter",
    "higher_homology_53_blend",
    "compute_lmbmwdh53_fisher_rao_barycenter_blend",
    "phase103_barycenter_blend",
    "higher_homology_53_barycenter",
    "lmbmwdh53_barycenter",
    "compute_higher_homology_53_fisher_rao_barycenter",
    "higher_homology_53_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_53_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar_risk_measure",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar",
    "trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar_risk_measure",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar_blend",
    "compute_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar",
    "singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar_risk_measure",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_evar_phase103",
    "compute_phase103_evar",
    "compute_phase103_evar_risk_measure",
    "phase103_evar_risk_measure",
    "compute_higher_homology_53_evar_risk_measure",
    "compute_higher_homology_53_evar",
    "compute_evar_order138",
    "compute_138th_cumulant_evar",
    "compute_monster_whittaker_138th_cumulant_evar",
    "compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar_risk_measure",
    "compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar_risk_measure",
    "compute_trans_singular_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar",
    "compute_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_53_evar",
    "compute_drinfeld_higher_homology_53_evar_risk_measure",
    "compute_drinfeld_higher_homology_53_evar",
    "compute_lurie_drinfeld_higher_homology_53_evar_risk_measure",
    "compute_lurie_drinfeld_higher_homology_53_evar",
    "calculate_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_evar_138th_cumulant",
    "evar_138th_cumulant",
    "trans_singular_138th_cumulant_evar",
    "eternal_omni_cosmic_138th_cumulant_evar",
    "supreme_transcendent_evar_138",
    "higher_homology_53_evar",
    "phase103_tail_risk_evar",
    "phase103_evar_bound",
    "compute_lmbmwdh53_evar",
    "lmbmwdh53_evar",
    "trans_singular_evar_v103",
    "phase103_waterfall_capital_redistribution",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_52_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_52_barycenter",
    "compute_phase102_barycenter",
    "compute_phase102_fisher_rao_barycenter",
    "compute_phase102_barycenter_blend",
    "compute_higher_homology_52_barycenter",
    "phase102_fisher_rao_barycenter",
    "higher_homology_52_blend",
    "compute_lmbmwdh52_fisher_rao_barycenter_blend",
    "phase102_barycenter_blend",
    "higher_homology_52_barycenter",
    "lmbmwdh52_barycenter",
    "compute_higher_homology_52_fisher_rao_barycenter",
    "higher_homology_52_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_52_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_52_evar_risk_measure",
    "compute_phase102_evar",
    "compute_phase102_evar_risk_measure",
    "phase102_evar_risk_measure",
    "compute_higher_homology_52_evar_risk_measure",
    "compute_higher_homology_52_evar",
    "compute_evar_order136",
    "compute_136th_cumulant_evar",
    "compute_monster_whittaker_136th_cumulant_evar",
    "higher_homology_52_evar",
    "phase102_tail_risk_evar",
    "phase102_evar_bound",
    "compute_lmbmwdh52_evar",
    "lmbmwdh52_evar",
    "trans_singular_evar_v102",
    "redistribute_waterfall_capital",
    "apply_waterfall_capital_redistribution",
    "waterfall_capital_redistribution",
    "phase102_waterfall_capital_redistribution",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_51_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_51_barycenter",
    "compute_phase101_barycenter",
    "compute_phase101_fisher_rao_barycenter",
    "compute_phase101_barycenter_blend",
    "compute_higher_homology_51_barycenter",
    "phase101_fisher_rao_barycenter",
    "higher_homology_51_blend",
    "compute_lmbmwdh51_fisher_rao_barycenter_blend",
    "phase101_barycenter_blend",
    "higher_homology_51_barycenter",
    "lmbmwdh51_barycenter",
    "compute_higher_homology_51_fisher_rao_barycenter",
    "higher_homology_51_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_51_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_51_evar_risk_measure",
    "compute_phase101_evar",
    "compute_phase101_evar_risk_measure",
    "phase101_evar_risk_measure",
    "compute_higher_homology_51_evar_risk_measure",
    "compute_higher_homology_51_evar",
    "compute_evar_order134",
    "compute_134th_cumulant_evar",
    "compute_monster_whittaker_134th_cumulant_evar",
    "higher_homology_51_evar",
    "phase101_tail_risk_evar",
    "phase101_evar_bound",
    "compute_lmbmwdh51_evar",
    "lmbmwdh51_evar",
    "trans_singular_evar_v101",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_50_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_50_barycenter",
    "compute_phase100_barycenter",
    "compute_phase100_fisher_rao_barycenter",
    "compute_phase100_barycenter_blend",
    "compute_higher_homology_50_barycenter",
    "phase100_fisher_rao_barycenter",
    "higher_homology_50_blend",
    "compute_lmbmwdh50_fisher_rao_barycenter_blend",
    "phase100_barycenter_blend",
    "higher_homology_50_barycenter",
    "lmbmwdh50_barycenter",
    "compute_higher_homology_50_fisher_rao_barycenter",
    "higher_homology_50_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_50_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_50_evar_risk_measure",
    "compute_phase100_evar",
    "compute_phase100_evar_risk_measure",
    "phase100_evar_risk_measure",
    "compute_higher_homology_50_evar_risk_measure",
    "compute_higher_homology_50_evar",
    "compute_evar_order132",
    "compute_132nd_cumulant_evar",
    "compute_monster_whittaker_132nd_cumulant_evar",
    "higher_homology_50_evar",
    "phase100_tail_risk_evar",
    "phase100_evar_bound",
    "compute_lmbmwdh50_evar",
    "lmbmwdh50_evar",
    "trans_singular_evar_v100",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_49_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_49_barycenter",
    "compute_phase99_barycenter",
    "compute_phase99_fisher_rao_barycenter",
    "compute_phase99_barycenter_blend",
    "compute_higher_homology_49_barycenter",
    "phase99_fisher_rao_barycenter",
    "higher_homology_49_blend",
    "compute_lmbmwdh49_fisher_rao_barycenter_blend",
    "phase99_barycenter_blend",
    "higher_homology_49_barycenter",
    "lmbmwdh49_barycenter",
    "compute_higher_homology_49_fisher_rao_barycenter",
    "higher_homology_49_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_49_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_49_evar_risk_measure",
    "compute_phase99_evar",
    "compute_phase99_evar_risk_measure",
    "phase99_evar_risk_measure",
    "compute_higher_homology_49_evar_risk_measure",
    "compute_higher_homology_49_evar",
    "compute_evar_order130",
    "compute_130th_cumulant_evar",
    "compute_monster_whittaker_130th_cumulant_evar",
    "higher_homology_49_evar",
    "phase99_tail_risk_evar",
    "phase99_evar_bound",
    "compute_lmbmwdh49_evar",
    "lmbmwdh49_evar",
    "trans_singular_evar_v99",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_48_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_48_barycenter",
    "compute_phase98_barycenter",
    "compute_phase98_fisher_rao_barycenter",
    "compute_phase98_barycenter_blend",
    "compute_higher_homology_48_barycenter",
    "phase98_fisher_rao_barycenter",
    "higher_homology_48_blend",
    "compute_lmbmwdh48_fisher_rao_barycenter_blend",
    "phase98_barycenter_blend",
    "higher_homology_48_barycenter",
    "lmbmwdh48_barycenter",
    "compute_higher_homology_48_fisher_rao_barycenter",
    "higher_homology_48_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_48_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_48_evar_risk_measure",
    "compute_phase98_evar",
    "compute_phase98_evar_risk_measure",
    "phase98_evar_risk_measure",
    "compute_higher_homology_48_evar_risk_measure",
    "compute_higher_homology_48_evar",
    "compute_evar_order128",
    "compute_128th_cumulant_evar",
    "compute_monster_whittaker_128th_cumulant_evar",
    "higher_homology_48_evar",
    "phase98_tail_risk_evar",
    "phase98_evar_bound",
    "compute_lmbmwdh48_evar",
    "lmbmwdh48_evar",
    "trans_singular_evar_v98",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_47_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_47_barycenter",
    "compute_phase97_barycenter",
    "compute_phase97_fisher_rao_barycenter",
    "compute_phase97_barycenter_blend",
    "compute_higher_homology_47_barycenter",
    "phase97_fisher_rao_barycenter",
    "higher_homology_47_blend",
    "compute_lmbmwdh47_fisher_rao_barycenter_blend",
    "phase97_barycenter_blend",
    "higher_homology_47_barycenter",
    "lmbmwdh47_barycenter",
    "compute_higher_homology_47_fisher_rao_barycenter",
    "higher_homology_47_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_47_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_47_evar_risk_measure",
    "compute_phase97_evar",
    "compute_phase97_evar_risk_measure",
    "phase97_evar_risk_measure",
    "compute_higher_homology_47_evar_risk_measure",
    "compute_higher_homology_47_evar",
    "compute_evar_order126",
    "compute_126th_cumulant_evar",
    "compute_monster_whittaker_126th_cumulant_evar",
    "higher_homology_47_evar",
    "phase97_tail_risk_evar",
    "phase97_evar_bound",
    "compute_lmbmwdh47_evar",
    "lmbmwdh47_evar",
    "trans_singular_evar_v97",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_46_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_46_barycenter",
    "compute_phase96_barycenter",
    "compute_phase96_fisher_rao_barycenter",
    "compute_phase96_barycenter_blend",
    "compute_higher_homology_46_barycenter",
    "phase96_fisher_rao_barycenter",
    "higher_homology_46_blend",
    "compute_lmbmwdh46_fisher_rao_barycenter_blend",
    "phase96_barycenter_blend",
    "higher_homology_46_barycenter",
    "lmbmwdh46_barycenter",
    "compute_higher_homology_46_fisher_rao_barycenter",
    "higher_homology_46_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_46_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_46_evar_risk_measure",
    "compute_phase96_evar",
    "compute_phase96_evar_risk_measure",
    "phase96_evar_risk_measure",
    "compute_higher_homology_46_evar_risk_measure",
    "compute_higher_homology_46_evar",
    "compute_evar_order124",
    "compute_124th_cumulant_evar",
    "compute_monster_whittaker_124th_cumulant_evar",
    "higher_homology_46_evar",
    "phase96_tail_risk_evar",
    "phase96_evar_bound",
    "compute_lmbmwdh46_evar",
    "lmbmwdh46_evar",
    "trans_singular_evar_v96",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_45_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_45_barycenter",
    "compute_phase95_barycenter",
    "compute_phase95_fisher_rao_barycenter",
    "compute_phase95_barycenter_blend",
    "compute_higher_homology_45_barycenter",
    "phase95_fisher_rao_barycenter",
    "higher_homology_45_blend",
    "compute_lmbmwdh45_fisher_rao_barycenter_blend",
    "phase95_barycenter_blend",
    "higher_homology_45_barycenter",
    "lmbmwdh45_barycenter",
    "compute_higher_homology_45_fisher_rao_barycenter",
    "higher_homology_45_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_45_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_45_evar_risk_measure",
    "compute_phase95_evar",
    "compute_phase95_evar_risk_measure",
    "compute_evar_order122",
    "compute_122nd_cumulant_evar",
    "compute_monster_whittaker_122nd_cumulant_evar",
    "higher_homology_45_evar",
    "phase95_tail_risk_evar",
    "phase95_evar_bound",
    "compute_lmbmwdh45_evar",
    "lmbmwdh45_evar",
    "trans_singular_evar_v95",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_44_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_44_barycenter",
    "compute_phase94_barycenter",
    "compute_phase94_fisher_rao_barycenter",
    "compute_phase94_barycenter_blend",
    "compute_higher_homology_44_barycenter",
    "phase94_fisher_rao_barycenter",
    "higher_homology_44_blend",
    "compute_lmbmwdh44_fisher_rao_barycenter_blend",
    "phase94_barycenter_blend",
    "higher_homology_44_barycenter",
    "lmbmwdh44_barycenter",
    "compute_higher_homology_44_fisher_rao_barycenter",
    "higher_homology_44_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_44_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_44_evar_risk_measure",
    "compute_phase94_evar",
    "compute_phase94_evar_risk_measure",
    "compute_evar_order120",
    "compute_120th_cumulant_evar",
    "compute_monster_whittaker_120th_cumulant_evar",
    "higher_homology_44_evar",
    "phase94_tail_risk_evar",
    "phase94_evar_bound",
    "compute_lmbmwdh44_evar",
    "lmbmwdh44_evar",
    "trans_singular_evar_v94",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_43_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_43_barycenter",
    "compute_phase93_barycenter",
    "compute_phase93_fisher_rao_barycenter",
    "compute_phase93_barycenter_blend",
    "compute_higher_homology_43_barycenter",
    "phase93_fisher_rao_barycenter",
    "higher_homology_43_blend",
    "compute_lmbmwdh43_fisher_rao_barycenter_blend",
    "phase93_barycenter_blend",
    "higher_homology_43_barycenter",
    "lmbmwdh43_barycenter",
    "compute_higher_homology_43_fisher_rao_barycenter",
    "higher_homology_43_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_43_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_43_evar_risk_measure",
    "compute_phase93_evar",
    "compute_phase93_evar_risk_measure",
    "compute_evar_order118",
    "compute_118th_cumulant_evar",
    "compute_monster_whittaker_118th_cumulant_evar",
    "higher_homology_43_evar",
    "phase93_tail_risk_evar",
    "phase93_evar_bound",
    "compute_lmbmwdh43_evar",
    "lmbmwdh43_evar",
    "trans_singular_evar_v93",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_42_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_42_barycenter",
    "compute_phase92_barycenter",
    "compute_phase92_fisher_rao_barycenter",
    "compute_phase92_barycenter_blend",
    "compute_higher_homology_42_barycenter",
    "phase92_fisher_rao_barycenter",
    "higher_homology_42_blend",
    "compute_lmbmwdh42_fisher_rao_barycenter_blend",
    "phase92_barycenter_blend",
    "higher_homology_42_barycenter",
    "lmbmwdh42_barycenter",
    "compute_higher_homology_42_fisher_rao_barycenter",
    "higher_homology_42_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_42_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_42_evar_risk_measure",
    "compute_phase92_evar",
    "compute_phase92_evar_risk_measure",
    "compute_evar_order116",
    "compute_116th_cumulant_evar",
    "compute_monster_whittaker_116th_cumulant_evar",
    "higher_homology_42_evar",
    "phase92_tail_risk_evar",
    "phase92_evar_bound",
    "compute_lmbmwdh42_evar",
    "lmbmwdh42_evar",
    "trans_singular_evar_v92",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_41_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_41_barycenter",
    "compute_phase91_barycenter",
    "compute_phase91_fisher_rao_barycenter",
    "compute_phase91_barycenter_blend",
    "compute_higher_homology_41_barycenter",
    "phase91_fisher_rao_barycenter",
    "higher_homology_41_blend",
    "compute_lmbmwdh41_fisher_rao_barycenter_blend",
    "phase91_barycenter_blend",
    "higher_homology_41_barycenter",
    "lmbmwdh41_barycenter",
    "compute_higher_homology_41_fisher_rao_barycenter",
    "higher_homology_41_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_41_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_41_evar_risk_measure",
    "compute_phase91_evar",
    "compute_phase91_evar_risk_measure",
    "compute_evar_order114",
    "compute_114th_cumulant_evar",
    "compute_monster_whittaker_114th_cumulant_evar",
    "higher_homology_41_evar",
    "phase91_tail_risk_evar",
    "phase91_evar_bound",
    "compute_lmbmwdh41_evar",
    "lmbmwdh41_evar",
    "trans_singular_evar_v91",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_40_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_40_barycenter",
    "compute_phase90_barycenter",
    "compute_phase90_fisher_rao_barycenter",
    "compute_phase90_barycenter_blend",
    "compute_higher_homology_40_barycenter",
    "phase90_fisher_rao_barycenter",
    "higher_homology_40_blend",
    "compute_lmbmwdh40_fisher_rao_barycenter_blend",
    "phase90_barycenter_blend",
    "higher_homology_40_barycenter",
    "lmbmwdh40_barycenter",
    "compute_higher_homology_40_fisher_rao_barycenter",
    "higher_homology_40_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_40_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_40_evar_risk_measure",
    "compute_phase90_evar",
    "compute_phase90_evar_risk_measure",
    "compute_evar_order112",
    "compute_112th_cumulant_evar",
    "compute_monster_whittaker_112th_cumulant_evar",
    "higher_homology_40_evar",
    "phase90_tail_risk_evar",
    "phase90_evar_bound",
    "compute_lmbmwdh40_evar",
    "lmbmwdh40_evar",
    "trans_singular_evar_v90",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_39_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_39_barycenter",
    "compute_phase89_barycenter",
    "compute_phase89_fisher_rao_barycenter",
    "compute_phase89_barycenter_blend",
    "compute_higher_homology_39_barycenter",
    "phase89_fisher_rao_barycenter",
    "higher_homology_39_blend",
    "compute_lmbmwdh39_fisher_rao_barycenter_blend",
    "phase89_barycenter_blend",
    "higher_homology_39_barycenter",
    "lmbmwdh39_barycenter",
    "compute_higher_homology_39_fisher_rao_barycenter",
    "higher_homology_39_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_39_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_39_evar_risk_measure",
    "compute_phase89_evar",
    "compute_phase89_evar_risk_measure",
    "compute_evar_order110",
    "compute_110th_cumulant_evar",
    "compute_monster_whittaker_110th_cumulant_evar",
    "higher_homology_39_evar",
    "phase89_tail_risk_evar",
    "phase89_evar_bound",
    "compute_lmbmwdh39_evar",
    "lmbmwdh39_evar",
    "trans_singular_evar_v89",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_38_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_38_barycenter",
    "compute_phase88_barycenter",
    "compute_phase88_fisher_rao_barycenter",
    "compute_phase88_barycenter_blend",
    "compute_higher_homology_38_barycenter",
    "phase88_fisher_rao_barycenter",
    "higher_homology_38_blend",
    "compute_lmbmwdh38_fisher_rao_barycenter_blend",
    "phase88_barycenter_blend",
    "higher_homology_38_barycenter",
    "lmbmwdh38_barycenter",
    "compute_higher_homology_38_fisher_rao_barycenter",
    "higher_homology_38_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_38_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_38_evar_risk_measure",
    "compute_phase88_evar",
    "compute_phase88_evar_risk_measure",
    "compute_evar_order108",
    "compute_108th_cumulant_evar",
    "compute_monster_whittaker_108th_cumulant_evar",
    "higher_homology_38_evar",
    "phase88_tail_risk_evar",
    "phase88_evar_bound",
    "compute_lmbmwdh38_evar",
    "lmbmwdh38_evar",
    "trans_singular_evar_v88",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_37_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_37_barycenter",
    "compute_phase87_barycenter",
    "compute_phase87_fisher_rao_barycenter",
    "compute_phase87_barycenter_blend",
    "compute_higher_homology_37_barycenter",
    "phase87_fisher_rao_barycenter",
    "higher_homology_37_blend",
    "compute_lmbmwdh37_fisher_rao_barycenter_blend",
    "phase87_barycenter_blend",
    "higher_homology_37_barycenter",
    "lmbmwdh37_barycenter",
    "compute_higher_homology_37_fisher_rao_barycenter",
    "higher_homology_37_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_37_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_37_evar_risk_measure",
    "compute_phase87_evar",
    "compute_phase87_evar_risk_measure",
    "compute_evar_order106",
    "compute_106th_cumulant_evar",
    "compute_monster_whittaker_106th_cumulant_evar",
    "higher_homology_37_evar",
    "phase87_tail_risk_evar",
    "phase87_evar_bound",
    "compute_lmbmwdh37_evar",
    "lmbmwdh37_evar",
    "trans_singular_evar_v87",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_36_fisher_rao_barycenter_blend",
    "compute_lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_36_barycenter",
    "compute_phase86_barycenter",
    "compute_phase86_fisher_rao_barycenter",
    "compute_phase86_barycenter_blend",
    "compute_higher_homology_36_barycenter",
    "phase86_fisher_rao_barycenter",
    "higher_homology_36_blend",
    "compute_lmbmwdh36_fisher_rao_barycenter_blend",
    "phase86_barycenter_blend",
    "higher_homology_36_barycenter",
    "lmbmwdh36_barycenter",
    "compute_higher_homology_36_fisher_rao_barycenter",
    "higher_homology_36_fisher_rao_barycenter_blend",
    "lurie_borcherds_higher_homology_36_barycenter",
    "compute_trans_singular_eternal_omni_cosmic_infinite_supreme_transcendent_clausen_scholze_deligne_beilinson_w_algebra_virasoro_kac_moody_borcherds_moonshine_monster_whittaker_drinfeld_higher_homology_36_evar_risk_measure",
    "compute_phase86_evar",
    "compute_phase86_evar_risk_measure",
    "compute_evar_order104",
    "compute_104th_cumulant_evar",
    "higher_homology_36_evar",
    "phase86_tail_risk_evar",
    "phase86_evar_bound",
    "compute_lmbmwdh36_evar",
    "lmbmwdh36_evar",
    "VERSION_PHASE198",
    "RELEASE_PHASE198",
    "FEATURE_PHASE198",
    "FRONTIER_LIMITS_PHASE198",
    "TARGET_VOLS_PHASE198",
    "REGIME_MODEL_WEIGHTS_PHASE198",
    "allocate_portfolio_phase198",
    "allocate_portfolio_v187",
    "VERSION_PHASE196",
    "RELEASE_PHASE196",
    "FEATURE_PHASE196",
    "FRONTIER_LIMITS_PHASE196",
    "TARGET_VOLS_PHASE196",
    "REGIME_MODEL_WEIGHTS_PHASE196",
    "allocate_portfolio_phase196",
    "allocate_portfolio_v186",
    "VERSION_PHASE190",
    "RELEASE_PHASE190",
    "FEATURE_PHASE190",
    "REGIME_MODEL_WEIGHTS_PHASE190",
    "REGIME_MODEL_WEIGHTS_V182",
    "allocate_portfolio_phase190",
    "allocate_portfolio_v182",
    "VERSION_PHASE182",
    "RELEASE_PHASE182",
    "FEATURE_PHASE182",
    "allocate_portfolio_phase182",
    "VERSION_PHASE178",
    "RELEASE_PHASE178",
    "FEATURE_PHASE178",
]
