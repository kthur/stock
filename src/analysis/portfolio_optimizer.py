"""
Portfolio Optimization Engine (Functional APIs):
Canonical analytical engine providing functional implementations of:
- Equal Risk Contribution / Risk Parity (calculate_risk_parity_weights)
- 2D Regime-Adaptive Black-Litterman (calculate_black_litterman_weights)
- Ledoit-Wolf Covariance Shrinkage & Spectral Denoising (shrink_covariance_matrix)
- Hierarchical Risk Parity (HRP) & Return-Tilted HRP (calculate_hrp_weights)
- Hierarchical Equal Risk Contribution (HERC) (calculate_herc_weights)
- Portfolio Constraints & Multi-Factor Neutralization (apply_portfolio_constraints)

For object-oriented risk wrapper, see `src.risk.portfolio_optimizer.PortfolioOptimizer`.
"""

import logging
import math
from typing import Optional, Any, Union, List, Dict, Tuple


import numpy as np
from scipy.optimize import minimize

logger = logging.getLogger(__name__)


def calculate_risk_parity_weights(cov_matrix: np.ndarray) -> np.ndarray:
    """
    Computes true Equal Risk Contribution (ERC) weights using a numerical solver.
    Ensures weights sum to 1.0 and each weight is between 0.0 and 1.0.
    In case of optimizer failure, falls back to inverse-volatility weighting,
    and if that fails, equal weighting.
    """
    # Guard against invalid inputs
    if cov_matrix is None or not isinstance(cov_matrix, (np.ndarray, list)):
        logger.error("Invalid covariance matrix: not a numpy array.")
        return np.array([])
    cov_matrix = np.asarray(cov_matrix, dtype=np.float64)

    n = cov_matrix.shape[0]
    if n == 0:
        return np.array([])
    if n == 1:
        return np.array([1.0])

    # Extract standard deviations (volatility) for fallback
    diag_vol = np.sqrt(np.maximum(np.diag(cov_matrix), 1e-8))

    # Check for non-finite values in covariance matrix
    if not np.all(np.isfinite(cov_matrix)):
        logger.error("Covariance matrix contains NaN or Inf values.")
        return np.array([])

    # Apply adaptive Tikhonov regularization (epsilon * I) only when ill-conditioned (cond_num > 1e4)
    cond_num = np.linalg.cond(cov_matrix) if n <= 200 else 1.0
    if cond_num > 1e4:
        logger.debug(f"High covariance condition number ({cond_num:.1e}); applying Tikhonov regularization.")
        cov_trace = float(np.trace(cov_matrix)) / max(n, 1)
        adaptive_eps = max(1e-6, 1e-5 * cov_trace) if np.isfinite(cov_trace) and cov_trace > 0 else 1e-6
        reg_cov = cov_matrix + adaptive_eps * np.eye(n)
    else:
        reg_cov = cov_matrix

    weights = None

    try:
        # Formulation B: Log-barrier optimization
        def objective(x):
            x = np.asarray(x)
            if np.any(x <= 1e-12):
                return 1e10
            # 0.5 * x^T * Sigma * x - sum(log(x))
            return 0.5 * float(x.T @ reg_cov @ x) - float(np.sum(np.log(x)))

        # Initial guess: equal weight scaled
        x0 = np.full(n, 1.0 / n)
        bounds = [(1e-8, None) for _ in range(n)]

        res = minimize(objective, x0, method="L-BFGS-B", bounds=bounds)

        if res.success:
            x_opt = res.x
            sum_x = np.sum(x_opt)
            if sum_x > 1e-12:
                weights = x_opt / sum_x
            else:
                logger.warning("Log-barrier optimal weights sum to zero. Trying Formulation A.")

        if weights is None:
            logger.warning(
                "Log-barrier optimization failed: "
                f"{res.message if 'res' in locals() else 'Unknown'}."
                " Trying Formulation A."
            )

            # Formulation A: Direct RC Variance Minimization
            def obj_variance(w):
                w = np.asarray(w)
                rc = w * (cov_matrix @ w)
                rc_diff = rc[:, np.newaxis] - rc[np.newaxis, :]
                return float(np.sum(rc_diff**2))

            w0 = np.full(n, 1.0 / n)
            cons = {"type": "eq", "fun": lambda w: float(np.sum(w) - 1.0)}
            bounds_a = [(0.0, 1.0) for _ in range(n)]

            res_a = minimize(obj_variance, w0, method="SLSQP", bounds=bounds_a, constraints=cons)
            if res_a.success:
                weights = res_a.x
            else:
                logger.error(f"Formulation A SLSQP optimization failed: {res_a.message}.")
    except Exception as e:
        logger.error(f"Exception during risk parity optimization: {e}")

    # Fallback 1: Inverse Volatility Weighting
    if weights is None:
        logger.warning("Attempting fallback to inverse-volatility weighting.")
        try:
            inv_vol = 1.0 / diag_vol
            sum_inv_vol = np.sum(inv_vol)
            if sum_inv_vol > 1e-12 and np.all(np.isfinite(inv_vol)):
                weights = inv_vol / sum_inv_vol
            else:
                weights = None
        except Exception as e:
            logger.error(f"Inverse volatility fallback failed: {e}")
            weights = None

    # Fallback 2: Equal Weighting
    if weights is None:
        logger.warning("Attempting fallback to equal weighting.")
        weights = np.full(n, 1.0 / n)

    # Float precision correction (ensure exact sum to 1.0 and clip to [0, 1])
    weights = np.where(np.isfinite(weights), weights, 1.0 / n)
    weights = np.clip(weights, 0.0, 1.0)
    sum_w = np.sum(weights)
    if sum_w > 1e-12:
        weights /= sum_w
    else:
        weights = np.full(n, 1.0 / n)

    return weights


def calculate_black_litterman_weights(
    cov_matrix: np.ndarray,
    predicted_returns: np.ndarray,
    prior_weights: np.ndarray | None = None,
    risk_aversion: float = 2.5,
    tau: float = 0.05,
    omega_scale: float = 0.1,
    risk_free_rate: float = 0.02,
    meta_convictions: np.ndarray | None = None,
    symbols: Optional[list] = None,
    sectors: Optional[list] = None,
    regime: Optional[Any] = None,
    view_horizon: int = 20,
    returns_are_percentage: Optional[bool] = None,
    max_single_stock_weight: float = 0.20,
    max_sector_weight: float = 0.35,
) -> np.ndarray:
    """
    Computes optimal portfolio weights using the Black-Litterman model.
    Prior return: Pi = risk_aversion * cov_matrix @ prior_weights
    Views: Q = predicted_returns, P = Identity
    Uncertainty: Omega = diagonal of cov_matrix * omega_scale
    Updates expected returns and covariance matrix, then solves for tangency portfolio.
    Combines market equilibrium prior returns with strategy views and dynamic meta conviction.
    Supports 2D Regime-Adaptive Bayesian Uncertainty adjustment.
    """
    if cov_matrix is None or predicted_returns is None:
        return np.array([])

    # 2D Regime-Adaptive Bayesian Prior / View Uncertainty adjustment
    regime_str = str(regime).upper() if regime is not None else ""
    if "BEAR" in regime_str or "CRISIS" in regime_str:
        # In crisis/bear, discount views and anchor more to equilibrium prior
        tau = (tau or 0.05) * 0.50
        omega_scale = (omega_scale or 0.1) * 2.0
    elif "BULL" in regime_str:
        # In bull markets, give higher weight to predictive views
        tau = (tau or 0.05) * 1.50
        omega_scale = (omega_scale or 0.1) * 0.70

    tau = max(1e-4, float(tau)) if (tau is not None and np.isfinite(tau)) else 0.05
    omega_scale = max(1e-4, float(omega_scale)) if (omega_scale is not None and np.isfinite(omega_scale)) else 0.1
    risk_free_rate = float(risk_free_rate) if (risk_free_rate is not None and np.isfinite(risk_free_rate)) else 0.02

    n = cov_matrix.shape[0]
    if n == 0:
        return np.array([])
    if n == 1:
        return np.array([1.0])

    try:
        # Check for non-finite values in covariance matrix
        if not np.all(np.isfinite(cov_matrix)):
            raise ValueError("Covariance matrix contains NaN or Inf values.")

        # Prior weights (default to equal weights)
        if prior_weights is None:
            w_eq = np.full(n, 1.0 / n)
        else:
            w_eq = np.asarray(prior_weights)
            if len(w_eq) != n:
                w_eq = np.full(n, 1.0 / n)

        # Prior returns Pi: Pi = delta * Sigma @ w_eq
        horizon_cov = cov_matrix
        Pi = risk_aversion * (horizon_cov @ w_eq)

        # Views Q (predicted returns)
        Q = np.asarray(predicted_returns, dtype=float)
        if len(Q) != n:
            logger.warning("Length of predicted_returns does not match cov_matrix. Using flat returns.")
            Q = np.zeros(n)

        # V8-CRIT-02 & Phase 2 Fix: Dynamic scale auto-detection via median non-zero magnitude
        # (prevents a single outlier >= 1.0 from dividing all decimal views by 100)
        if returns_are_percentage is True:
            Q_decimal = Q / 100.0
        elif returns_are_percentage is False:
            Q_decimal = Q.copy()
        else:
            nz_abs = np.abs(Q[np.isfinite(Q) & (Q != 0.0)])
            if len(nz_abs) > 0 and float(np.median(nz_abs)) >= 1.0:
                logger.debug("Black-Litterman auto-scaled percentage views (median |Q| >= 1.0) by 1/100.")
                Q_decimal = Q / 100.0
            else:
                Q_decimal = Q.copy()

        # Clip extreme view returns to prevent numerical solver destabilization
        Q_decimal = np.clip(np.nan_to_num(Q_decimal, nan=0.0), -0.90, 2.0)

        # Convert cumulative horizon return to daily equivalent to match daily cov_matrix
        eff_horizon = max(int(view_horizon), 1)
        Q_daily = Q_decimal / float(eff_horizon)

        # Uncertainty Omega (diagonal covariance scaled by omega_scale / meta_conviction).
        # Phase 2 fix: do NOT divide Omega by eff_horizon (which made 200d views 200x overconfident
        # relative to prior tau * Sigma).
        if meta_convictions is not None and len(meta_convictions) == n:
            conv_scale = np.clip(np.asarray(meta_convictions, dtype=float), 0.10, 1.50)
            diag_omega = (np.diag(horizon_cov) * omega_scale) / conv_scale
            Omega = np.diag(np.maximum(diag_omega, 1e-8))
        else:
            diag_omega = np.diag(horizon_cov) * omega_scale
            Omega = np.diag(np.maximum(diag_omega, 1e-8))

        # Solve for posterior expected returns and covariance matrix
        # A = (tau * Sigma + Omega)
        A = tau * horizon_cov + Omega

        # mu_bl = Pi + tau * Sigma @ (tau * Sigma + Omega)^-1 @ (Q_daily - Pi)
        inv_A_diff = np.linalg.solve(A, Q_daily - Pi)
        mu_bl = Pi + tau * (horizon_cov @ inv_A_diff)

        # Sigma_bl = (1 + tau) * Sigma - tau^2 * Sigma @ (tau * Sigma + Omega)^-1 @ Sigma
        inv_A_Sigma = np.linalg.solve(A, horizon_cov)
        cov_bl = (1.0 + tau) * horizon_cov - (tau ** 2) * (horizon_cov @ inv_A_Sigma)

        # Check for non-finite values in updated values
        if not np.all(np.isfinite(mu_bl)) or not np.all(np.isfinite(cov_bl)):
            raise ValueError("Calculated BL expected returns or covariance contain NaN/Inf.")

        # Convert annualized risk-free rate to daily equivalent if in annual scale (> 0.005)
        rf_daily = (1.0 + risk_free_rate) ** (1.0 / 252.0) - 1.0 if risk_free_rate > 0.005 else risk_free_rate
        lambda_aversion = max(0.1, float(risk_aversion))

        # Smooth strictly convex Markowitz-Black-Litterman Quadratic Utility:
        # min_w 0.5 * lambda * w^T Sigma_BL w - w^T (mu_BL - rf)
        # Guarantees C-infinity smoothness and 100% SLSQP convergence without jump discontinuities.
        excess_mu = mu_bl - rf_daily

        def objective(w):
            w = np.asarray(w)
            return 0.5 * lambda_aversion * float(w @ cov_bl @ w) - float(w @ excess_mu)

        def objective_grad(w):
            w = np.asarray(w)
            return lambda_aversion * (cov_bl @ w) - excess_mu

        w0 = np.full(n, 1.0 / n)
        cons = {"type": "eq", "fun": lambda w: float(np.sum(w) - 1.0)}
        max_w_bound = float(max_single_stock_weight) if (n * float(max_single_stock_weight) >= 1.0 - 1e-9) else (min(0.85, max(float(max_single_stock_weight), 1.0 / max(n - 1, 1))) if n > 1 else 1.0)
        bounds = [(0.0, max_w_bound) for _ in range(n)]

        res = minimize(objective, w0, method="SLSQP", jac=objective_grad, bounds=bounds, constraints=cons, options={"ftol": 1e-12, "maxiter": 200})
        if res.success:
            weights = np.asarray(res.x)
            # Normalize to sum to exactly 1.0 and clip
            weights = np.clip(weights, 0.0, 1.0)
            sum_w = np.sum(weights)
            if sum_w > 0:
                weights = weights / sum_w
                return apply_portfolio_constraints(
                    weights,
                    symbols=symbols,
                    sectors=sectors,
                    max_single_stock_weight=max_single_stock_weight,
                    max_sector_weight=max_sector_weight
                )

    except Exception as e:
        logger.error(f"Black-Litterman optimization exception: {e}. Falling back to Risk Parity.")
        return calculate_risk_parity_weights(cov_matrix)

    # Fallback to Risk Parity
    return calculate_risk_parity_weights(cov_matrix)


def shrink_covariance_matrix(
    cov_matrix: np.ndarray,
    shrink_factor: Optional[float] = None,
    n_samples: Optional[int] = None,
    regime: Optional[str] = None,
    returns_matrix: Optional[np.ndarray] = None,
) -> np.ndarray:
    """
    Analytical Ledoit-Wolf optimal covariance shrinkage towards regime-adaptive target:
    - Default: Diagonal variance target F = mean(diag(S)) * I.
    - Bull regimes ('BULL'): Equicorrelation shrinkage target preserving alpha dispersion.
    - Bear/Crisis regimes ('BEAR', 'CRISIS'): Lower-tail downside semi-covariance shrinkage target.
    Stabilizes covariance matrix, mitigates sample noise, and minimizes Frobenius loss in portfolio optimization.
    """
    if cov_matrix is None or not isinstance(cov_matrix, np.ndarray) or cov_matrix.size == 0:
        return cov_matrix
    n = cov_matrix.shape[0]
    if n <= 1:
        return cov_matrix

    vols = np.sqrt(np.maximum(np.diag(cov_matrix), 1e-8))
    mean_var = float(np.mean(np.diag(cov_matrix)))
    reg_str = str(regime).upper() if regime is not None else ""

    if "BULL" in reg_str:
        # Equicorrelation shrinkage target: F_bull = diag(sigma) * ((1-rho)*I + rho*J) * diag(sigma)
        corr = cov_matrix / np.maximum(np.outer(vols, vols), 1e-8)
        np.fill_diagonal(corr, 0.0)
        mean_rho = float(np.sum(corr) / max(1, n * (n - 1)))
        mean_rho = float(np.clip(mean_rho, 0.0, 0.85))
        equi_corr = (1.0 - mean_rho) * np.eye(n, dtype=np.float64) + mean_rho * np.ones((n, n), dtype=np.float64)
        target = np.outer(vols, vols) * equi_corr
    elif ("BEAR" in reg_str or "CRISIS" in reg_str) and returns_matrix is not None and len(returns_matrix) >= 10:
        # Downside semi-covariance shrinkage target: F_bear = (1 - psi)*diag(S) + psi*S_semi
        ret_arr = np.asarray(returns_matrix, dtype=np.float64)
        downside = np.minimum(0.0, ret_arr - np.mean(ret_arr, axis=0))
        semi_cov = (downside.T @ downside) / max(1, len(ret_arr))
        psi = 0.50
        target = (1.0 - psi) * np.diag(np.diag(cov_matrix)) + psi * semi_cov
    elif "BEAR" in reg_str or "CRISIS" in reg_str:
        # Contagion target with elevated systemic correlation rho ~ 0.55
        rho_crisis = 0.55
        contagion_corr = (1.0 - rho_crisis) * np.eye(n, dtype=np.float64) + rho_crisis * np.ones((n, n), dtype=np.float64)
        target = np.outer(vols, vols) * contagion_corr
    else:
        # Canonical diagonal variance target
        target = mean_var * np.eye(n, dtype=np.float64)

    if shrink_factor is not None:
        delta = float(np.clip(shrink_factor, 0.0, 1.0))
    else:
        # Ledoit-Wolf (2004) Analytical Frobenius-norm Shrinkage Intensity Estimation:
        # When returns_matrix is provided, use the exact 4th-moment asymptotic variance estimator
        # pi_hat = (1 / T) * sum_t || z_t z_t^T - S ||_F^2, delta* = clip(pi_hat / (T * d^2), 0, 1).
        d2 = float(np.sum((cov_matrix - target) ** 2))
        if d2 < 1e-12:
            return cov_matrix
        if returns_matrix is not None and len(returns_matrix) >= 2:
            x_arr = np.asarray(returns_matrix, dtype=np.float64)
            x_arr = x_arr[np.all(np.isfinite(x_arr), axis=1)]
            if len(x_arr) >= 2 and x_arr.shape[1] == n:
                t_obs = float(len(x_arr))
                x_centered = x_arr - np.mean(x_arr, axis=0, keepdims=True)
                x2 = x_centered ** 2
                # Efficient exact sum_t || z_t z_t^T - S ||_F^2 = sum_t (z_t^T z_t)^2 - T * ||S||_F^2
                # where sample cov S = (x_centered.T @ x_centered) / t_obs
                s_emp = (x_centered.T @ x_centered) / t_obs
                norm_z_sq = np.sum(x2, axis=1)
                pi_hat = max(0.0, float(np.mean(norm_z_sq ** 2) - np.sum(s_emp ** 2)))
                delta = float(np.clip(pi_hat / max(t_obs * d2, 1e-12), 0.0, 1.0))
            else:
                t_eff = max(2, int(n_samples)) if n_samples is not None else 60
                asy_var = float(np.sum(cov_matrix ** 2)) / float(t_eff)
                delta = float(np.clip(asy_var / max(d2 + asy_var, 1e-8), 0.0, 1.0))
        else:
            t_eff = max(2, int(n_samples)) if n_samples is not None else 60
            asy_var = float(np.sum(cov_matrix ** 2)) / float(t_eff)
            delta = float(np.clip(asy_var / max(d2 + asy_var, 1e-8), 0.0, 1.0))

    shrunk_cov = (1.0 - delta) * cov_matrix + delta * target

    # R11-5 Fix: Enforce strict positive definiteness and maximum condition number clamp <= 1000
    try:
        eigvals, eigvecs = np.linalg.eigh(shrunk_cov)
        min_eigval = float(np.max(eigvals) * 1e-6)
        eigvals = np.maximum(eigvals, max(min_eigval, 1e-8))
        max_cond = 1000.0
        max_eig = float(np.max(eigvals))
        if max_eig / float(np.min(eigvals)) > max_cond:
            eigvals = np.maximum(eigvals, max_eig / max_cond)
        shrunk_cov = (eigvecs * eigvals) @ eigvecs.T
        shrunk_cov = 0.5 * (shrunk_cov + shrunk_cov.T)
    except Exception:
        np.fill_diagonal(shrunk_cov, np.diag(shrunk_cov) + 1e-4)

    return shrunk_cov


def compute_tail_stressed_covariance(
    cov_matrix: np.ndarray,
    returns_matrix: Optional[np.ndarray] = None,
    tail_quantile: float = 0.10,
    stress_blend: float = 0.30
) -> np.ndarray:
    """
    Blends Ledoit-Wolf regularized covariance with Lower-Tail joint covariance matrix
    to protect portfolio during market contagion / drawdown regimes.
    """
    if returns_matrix is None or len(returns_matrix) < 20 or returns_matrix.shape[1] < 2:
        return cov_matrix

    try:
        mkt_returns = np.mean(returns_matrix, axis=1)
        threshold = np.quantile(mkt_returns, tail_quantile)
        tail_mask = mkt_returns <= threshold

        if np.sum(tail_mask) >= 5:
            tail_cov = np.cov(returns_matrix[tail_mask], rowvar=False)
            if tail_cov.shape == cov_matrix.shape and np.all(np.isfinite(tail_cov)):
                k_eff = float(np.clip(stress_blend, 0.0, 0.70))
                stressed = (1.0 - k_eff) * cov_matrix + k_eff * tail_cov
                np.fill_diagonal(stressed, np.diag(stressed) + 1e-6)
                return stressed
    except Exception as e:
        logger.debug(f"Tail-stressed covariance calculation fallback: {e}")

    return cov_matrix


def _repair_non_finite_covariance(cov_matrix: np.ndarray) -> np.ndarray:
    """
    Repairs non-finite covariance entries without fabricating correlation.
    - Off-diagonal: mirror the transposed entry if finite, otherwise assume uncorrelated (0.0).
    - Diagonal: missing/non-positive variances fall back to the median finite variance (or 0.04 ~ 20% vol).
    Returns a symmetric, fully finite matrix. No-op when the input is already finite.
    """
    if np.all(np.isfinite(cov_matrix)):
        return cov_matrix
    cov = np.array(cov_matrix, dtype=np.float64, copy=True)
    diag = np.diag(cov)
    diag_ok = np.isfinite(diag) & (diag > 0)
    safe_diag_default = float(np.median(diag[diag_ok])) if np.any(diag_ok) else 0.04

    finite_mask = np.isfinite(cov)
    cov = np.where(finite_mask, cov, np.where(finite_mask.T, cov.T, 0.0))
    cov = 0.5 * (cov + cov.T)
    np.fill_diagonal(cov, np.where(diag_ok, diag, safe_diag_default))
    return cov


def calculate_hrp_weights(
    cov_matrix: np.ndarray,
    symbols: Optional[list] = None,
    sectors: Optional[list] = None,
    returns_matrix: Optional[np.ndarray] = None,
    tail_stress: bool = True,
    linkage_method: str = "ward",
    use_rmt_denoising: bool = True,
    expected_returns: Optional[np.ndarray] = None,
    alpha_tilt_exponent: float = 1.0,
    prices: Optional[Union[np.ndarray, List[float], Dict[str, float]]] = None,
    total_capital: Optional[float] = None,
    lot_sizes: Optional[Union[np.ndarray, List[int], Dict[str, int], int]] = None
) -> Union[np.ndarray, Dict[str, Any]]:
    """
    Computes Hierarchical Risk Parity (HRP) weights based on Marcos Lopez de Prado's algorithm.
    Enhanced with:
    1. RMT Marchenko-Pastur Spectral Denoising.
    2. Ward / Complete hierarchical clustering (eliminates single-linkage chaining artifacts).
    3. Quasi-diagonalization & Hierarchical Recursive Bisection.
    4. Return-Tilted HRP (R-HRP): Conviction alpha tilting based on risk-adjusted expected returns.
    5. Discrete Lot-Size Sizing: Accounts for minimum order quantities and lot sizes when prices/capital provided.
    """
    if cov_matrix is None or not isinstance(cov_matrix, (np.ndarray, list)):
        logger.error("Invalid covariance matrix for HRP: not a numpy array.")
        return np.array([])
    cov_matrix = np.asarray(cov_matrix, dtype=np.float64)

    n = cov_matrix.shape[0]
    if n == 0:
        return np.array([])
    if n == 1:
        return np.array([1.0])

    try:
        from scipy.cluster.hierarchy import linkage
        from scipy.spatial.distance import squareform

        # Repair non-finite entries BEFORE shrinkage: shrinkage uses mean(diag(S)), so a single NaN
        # would otherwise propagate to every entry and collapse HRP into equal weights.
        cov_matrix = _repair_non_finite_covariance(cov_matrix)

        # Apply Ledoit-Wolf covariance shrinkage ([RK-P2-4]: use 4th-moment optimal intensity when returns_matrix supplied)
        if returns_matrix is not None and returns_matrix.shape[0] >= 5:
            cov_matrix = shrink_covariance_matrix(cov_matrix, returns_matrix=returns_matrix)
        else:
            cov_matrix = shrink_covariance_matrix(cov_matrix, shrink_factor=0.15)

        # Apply RMT Marchenko-Pastur Denoising if sufficient historical sample available
        if use_rmt_denoising and returns_matrix is not None and returns_matrix.shape[0] > n and n >= 3:
            try:
                from src.analysis.fx_adjusted_covariance import FXAdjustedCovarianceEngine
                cov_matrix = FXAdjustedCovarianceEngine.denoise_covariance_marchenko_pastur(
                    cov_matrix=cov_matrix,
                    t_obs=returns_matrix.shape[0],
                    n_assets=n
                )
            except Exception as _rmt_e:
                logger.debug(f"[HRP] RMT Denoising fallback: {_rmt_e}")

        # Apply Tail Stress Covariance if returns_matrix is provided
        if tail_stress and returns_matrix is not None:
            cov_matrix = compute_tail_stressed_covariance(cov_matrix, returns_matrix=returns_matrix)

        # Replace non-finite entries safely (tail-stress can also introduce non-finite values).
        cov_matrix = _repair_non_finite_covariance(cov_matrix)

        # Standard deviation & correlation matrix
        vols = np.sqrt(np.abs(np.diag(cov_matrix)))
        diag_vols = vols[np.isfinite(vols) & (vols >= 1e-4)]
        median_vol = float(np.median(diag_vols)) if len(diag_vols) > 0 else 0.20
        vols = np.where((vols < 1e-4) | ~np.isfinite(vols), median_vol, vols)
        outer_vols = np.outer(vols, vols)
        corr = cov_matrix / outer_vols
        corr = np.nan_to_num(corr, nan=0.0)
        corr = np.clip(corr, -1.0, 1.0)
        np.fill_diagonal(corr, 1.0)

        # Distance matrix d_ij = sqrt(0.5 * (1 - corr_ij))
        dist = np.sqrt(np.maximum(0.0, 0.5 * (1.0 - corr)))
        dist = 0.5 * (dist + dist.T)
        np.fill_diagonal(dist, 0.0)

        # Linkage matrix: Ward / Complete avoids seriation chaining
        dist_condensed = squareform(dist, checks=False)
        method_choice = str(linkage_method).lower()
        if method_choice not in ["ward", "complete", "average", "single"]:
            method_choice = "ward"
        try:
            link = linkage(dist_condensed, method=method_choice)
        except Exception:
            link = linkage(dist_condensed, method="average")

        # Quasi-diagonalization
        def get_quasi_diag(link_mat, num_items):
            sort_ix = [int(link_mat[-1, 0]), int(link_mat[-1, 1])]
            num_clusters = link_mat.shape[0]
            for i in range(num_clusters - 1, -1, -1):
                cluster_id = num_items + i
                if cluster_id in sort_ix:
                    idx = sort_ix.index(cluster_id)
                    sort_ix[idx:idx+1] = [int(link_mat[i, 0]), int(link_mat[i, 1])]
            return sort_ix

        quasi_diag = get_quasi_diag(link, n)

        # Recursive Bisection via Queue
        weights = np.ones(n)
        items = [quasi_diag]

        while len(items) > 0:
            new_items = []
            for c in items:
                if len(c) > 1:
                    mid = len(c) // 2
                    c_left = c[:mid]
                    c_right = c[mid:]

                    # Variance of left & right clusters
                    cov_left = cov_matrix[np.ix_(c_left, c_left)]
                    vols_left = np.maximum(np.sqrt(np.maximum(np.diag(cov_left), 1e-12)), 1e-6)
                    inv_vol_left = 1.0 / (vols_left ** 2)
                    w_left = inv_vol_left / max(float(np.sum(inv_vol_left)), 1e-12)
                    var_left = max(float(w_left @ cov_left @ w_left), 1e-16)

                    cov_right = cov_matrix[np.ix_(c_right, c_right)]
                    vols_right = np.maximum(np.sqrt(np.maximum(np.diag(cov_right), 1e-12)), 1e-6)
                    inv_vol_right = 1.0 / (vols_right ** 2)
                    w_right = inv_vol_right / max(float(np.sum(inv_vol_right)), 1e-12)
                    var_right = max(float(w_right @ cov_right @ w_right), 1e-16)

                    # Return-Tilted HRP (R-HRP) conviction scoring
                    if expected_returns is not None and len(expected_returns) == n and alpha_tilt_exponent > 0:
                        er_arr = np.nan_to_num(np.asarray(expected_returns, dtype=float), nan=0.0)
                        mu_left = float(w_left @ er_arr[c_left])
                        mu_right = float(w_right @ er_arr[c_right])
                        min_er = float(np.min(er_arr))
                        er_shift = max(0.0, -min_er) + 1e-4
                        adj_mu_left = max(1e-6, mu_left + er_shift)
                        adj_mu_right = max(1e-6, mu_right + er_shift)
                        sharpe_left = adj_mu_left / max(np.sqrt(var_left), 1e-6)
                        sharpe_right = adj_mu_right / max(np.sqrt(var_right), 1e-6)
                        score_left = (max(sharpe_left, 1e-4)) ** alpha_tilt_exponent
                        score_right = (max(sharpe_right, 1e-4)) ** alpha_tilt_exponent
                        tilt_var_left = var_left / max(score_left, 1e-4)
                        tilt_var_right = var_right / max(score_right, 1e-4)
                        tot_tilt_var = tilt_var_left + tilt_var_right
                        ratio = tilt_var_left / tot_tilt_var if tot_tilt_var > 1e-12 else 0.50
                        alpha = float(np.clip(1.0 - ratio if np.isfinite(ratio) else 0.50, 0.01, 0.99))
                    else:
                        tot_var = var_left + var_right
                        if tot_var < 1e-12 or not np.isfinite(tot_var):
                            alpha = 0.50
                        else:
                            ratio = var_left / tot_var
                            alpha = float(np.clip(1.0 - ratio if np.isfinite(ratio) else 0.50, 0.01, 0.99))

                    weights[c_left] *= alpha
                    weights[c_right] *= (1.0 - alpha)

                    new_items.extend([c_left, c_right])
            items = [c for c in new_items if len(c) > 1]

        weights = np.where(np.isfinite(weights), weights, 1.0 / n)
        weights = np.clip(weights, 0.0, 1.0)
        sum_w = float(np.sum(weights))
        if sum_w > 1e-12 and np.isfinite(sum_w):
            weights = weights / sum_w
            constrained_weights = apply_portfolio_constraints(weights, symbols=symbols, sectors=sectors)
            if prices is not None and total_capital is not None and float(total_capital) > 0:
                disc = discretize_weights_to_lot_sizes(
                    constrained_weights,
                    prices=prices,
                    total_capital=float(total_capital),
                    lot_sizes=lot_sizes,
                    max_single_cap=0.20
                )
                return np.asarray(disc['realized_weights'], dtype=np.float64)
            return constrained_weights

    except Exception as e:
        logger.error(f"HRP optimization exception: {e}. Falling back to Risk Parity.")
        return calculate_risk_parity_weights(cov_matrix)

    return calculate_risk_parity_weights(cov_matrix)


def calculate_herc_weights(
    cov_matrix: np.ndarray,
    symbols: Optional[list] = None,
    sectors: Optional[list] = None,
    linkage_method: str = "ward",
    max_k: int = 5,
    risk_measure: str = "volatility",
    max_single_stock_weight: float = 0.20,
    max_sector_weight: float = 0.35,
    returns_matrix: Optional[Union[np.ndarray, Any]] = None,
    returns_df: Optional[Any] = None,
    **kwargs
) -> np.ndarray:
    """
    Computes Hierarchical Equal Risk Contribution (HERC) portfolio weights (Raffinot 2017, Lopez de Prado 2020).
    1. Computes Ward/Complete linkage hierarchical clustering on correlation distance matrix.
    2. Determines optimal cluster partition via cophenetic/gap tree slicing.
    3. Allocates Equal Risk Contribution (ERC) across top-level macro clusters:
       w_k = (1 / sigma_k) / sum(1 / sigma_m).
    4. Allocates inverse-variance / risk parity within each cluster.
    """
    if cov_matrix is None or not isinstance(cov_matrix, np.ndarray):
        return np.array([])
    n = cov_matrix.shape[0]
    if n == 0:
        return np.array([])
    if n == 1:
        return np.ones(n)

    try:
        from scipy.cluster.hierarchy import linkage, fcluster
        from scipy.spatial.distance import squareform

        # Ensure valid correlation matrix
        stds = np.sqrt(np.maximum(np.diag(cov_matrix), 1e-8))
        corr = cov_matrix / np.outer(stds, stds)
        corr = np.nan_to_num(corr, nan=0.0)
        corr = np.clip(corr, -1.0, 1.0)
        np.fill_diagonal(corr, 1.0)

        # Distance matrix
        dist = np.sqrt(np.maximum(0.0, 0.5 * (1.0 - corr)))
        dist = 0.5 * (dist + dist.T)
        np.fill_diagonal(dist, 0.0)
        dist_condensed = squareform(dist, checks=False)

        link_method = str(linkage_method).lower()
        if link_method not in ["ward", "complete", "average", "single"]:
            link_method = "ward"
        try:
            link = linkage(dist_condensed, method=link_method)
        except Exception:
            link = linkage(dist_condensed, method="average")

        # Determine optimal number of clusters K (2 <= K <= min(n, max_k))
        k = max(2, min(n, int(max_k)))
        cluster_labels = fcluster(link, t=k, criterion="maxclust")

        # Cluster level risk & weights
        cluster_weights = np.zeros(n)
        cluster_risks = {}

        # Phase 101 (F476): Sortino HERC cluster allocation:
        # Check for returns_matrix or returns_df for downside semivariance
        ret_data = returns_matrix if returns_matrix is not None else returns_df
        if ret_data is not None and hasattr(ret_data, 'values'):
            ret_data = ret_data.values
        if ret_data is not None and not isinstance(ret_data, np.ndarray):
            try:
                ret_data = np.asarray(ret_data, dtype=np.float64)
            except Exception:
                ret_data = None

        is_sortino = (
            str(risk_measure).lower() == "sortino"
            and ret_data is not None
            and isinstance(ret_data, np.ndarray)
            and ret_data.ndim == 2
            and ret_data.shape[1] == n
            and ret_data.shape[0] > 1
        )

        for c_id in np.unique(cluster_labels):
            idx = np.where(cluster_labels == c_id)[0]
            cov_c = cov_matrix[np.ix_(idx, idx)]
            stds_c = np.maximum(np.sqrt(np.maximum(np.diag(cov_c), 1e-8)), 1e-4)
            inv_var = 1.0 / (stds_c ** 2)
            w_intra = inv_var / max(np.sum(inv_var), 1e-12)

            if is_sortino:
                # Downside semivariance: sigma_k^- = sqrt(1/T * sum(min(R_k, 0)^2))
                cluster_returns = ret_data[:, idx] @ w_intra
                downside_returns = np.minimum(cluster_returns, 0.0)
                sigma_down = float(np.sqrt(np.mean(downside_returns ** 2)))
                cluster_risks[c_id] = max(sigma_down, 1e-6)
            else:
                var_c = float(w_intra.T @ cov_c @ w_intra)
                cluster_risks[c_id] = np.sqrt(max(var_c, 1e-8))

        # Equal Risk Contribution (ERC) across clusters (inversely weighted by cluster risk)
        inv_cluster_risks = {c_id: 1.0 / max(v, 1e-6) for c_id, v in cluster_risks.items()}
        sum_inv_risks = sum(inv_cluster_risks.values())
        cluster_capital = {c_id: (inv_v / sum_inv_risks) for c_id, inv_v in inv_cluster_risks.items()}

        for c_id in np.unique(cluster_labels):
            idx = np.where(cluster_labels == c_id)[0]
            cov_c = cov_matrix[np.ix_(idx, idx)]
            stds_c = np.maximum(np.sqrt(np.maximum(np.diag(cov_c), 1e-8)), 1e-4)
            inv_var = 1.0 / (stds_c ** 2)
            w_intra = inv_var / max(np.sum(inv_var), 1e-12)
            cluster_weights[idx] = w_intra * cluster_capital[c_id]

        sum_w = np.sum(cluster_weights)
        if sum_w > 1e-12:
            herc_w = cluster_weights / sum_w
            return apply_portfolio_constraints(
                herc_w,
                symbols=symbols,
                sectors=sectors,
                max_single_stock_weight=max_single_stock_weight,
                max_sector_weight=max_sector_weight
            )
        return np.full(n, 1.0 / n)
    except Exception as e:
        logger.debug(f"[HERC] Fallback to HRP: {e}")
        hrp_res = calculate_hrp_weights(cov_matrix, symbols=symbols, sectors=sectors)
        return np.asarray(hrp_res['realized_weights'] if isinstance(hrp_res, dict) else hrp_res, dtype=np.float64)


def apply_portfolio_constraints(
    weights: np.ndarray,
    symbols: Optional[list] = None,
    sectors: Optional[list] = None,
    max_single_stock_weight: float = 0.20,  # A-1 Fix: aligned with PortfolioAllocator (was 0.10)
    max_sector_weight: float = 0.35,        # A-1 Fix: aligned with PortfolioAllocator (was 0.25)
    factor_loadings: Optional[Any] = None,
    max_factor_exposure: float = 0.35
) -> np.ndarray:
    """
    Applies single stock cap (default 10.0%), sector cap (default 25.0%),
    and optional multi-factor exposure constraints (default |beta| <= 0.35) with iterative redistribution.
    """
    if weights is None or len(weights) == 0:
        return np.array([])

    n = len(weights)
    w = np.nan_to_num(np.copy(weights), nan=0.0, posinf=0.0, neginf=0.0)

    # 1. Single stock weight capping and Sector weight capping with joint iterative convergence
    cap_weight = max_single_stock_weight if (n * max_single_stock_weight >= 1.0 - 1e-9) else (min(0.85, max(max_single_stock_weight, 1.0 / max(n - 1, 1))) if n > 1 else 1.0)

    def _enforce_caps_and_waterfill(w_in: np.ndarray) -> np.ndarray:
        w_out = np.nan_to_num(np.copy(w_in), nan=0.0, posinf=0.0, neginf=0.0)
        w_out = np.maximum(0.0, w_out)
        if n == 0:
            return w_out

        if sectors and len(sectors) == n:
            import pandas as pd
            sec_series = pd.Series(sectors)
            num_unique_sectors = max(1, len(sec_series.unique()))
            eff_max_sec = max_sector_weight if (num_unique_sectors * max_sector_weight >= 1.0 - 1e-9) else 1.0
            feasible_cap = min(
                1.0,
                sum(
                    min(int((sec_series == s_name).sum()) * cap_weight, eff_max_sec)
                    for s_name in sec_series.unique()
                ),
            )
        else:
            sec_series = None
            eff_max_sec = 1.0
            feasible_cap = min(1.0, float(n) * cap_weight)

        for _outer in range(6):
            changed = False

            # Single stock weight capping (respecting sector headroom)
            for _ in range(10):
                over_mask = w_out > cap_weight + 1e-8
                if not np.any(over_mask):
                    break
                changed = True
                excess = float(np.sum(w_out[over_mask] - cap_weight))
                w_out[over_mask] = cap_weight
                under_mask = ~over_mask
                if np.any(under_mask) and np.sum(w_out[under_mask]) > 1e-12:
                    for _redis_iter in range(10):
                        if excess < 1e-12:
                            break
                        if sec_series is not None:
                            cur_sec_sums = pd.Series(w_out).groupby(sec_series).sum().to_dict()
                            sec_hr = np.array(
                                [max(0.0, eff_max_sec - float(cur_sec_sums.get(sec_series.iloc[idx], 0.0))) for idx in range(n)],
                                dtype=float,
                            )
                        else:
                            sec_hr = np.full(n, 1.0, dtype=float)
                        room = np.where(under_mask, np.minimum(np.maximum(0.0, cap_weight - w_out), sec_hr), 0.0)
                        total_room = float(np.sum(room))
                        if total_room < 1e-12:
                            break
                        alloc = excess * (room / total_room)
                        if sec_series is not None:
                            applied = np.zeros(n, dtype=float)
                            for s_name in sec_series.unique():
                                s_idx = (sec_series == s_name).values & under_mask
                                if not np.any(s_idx):
                                    continue
                                s_room_tot = max(0.0, eff_max_sec - float(cur_sec_sums.get(s_name, 0.0)))
                                if s_room_tot <= 1e-12:
                                    continue
                                s_alloc = np.minimum(room[s_idx], alloc[s_idx])
                                s_sum = float(np.sum(s_alloc))
                                if s_sum > s_room_tot and s_sum > 1e-12:
                                    s_alloc = s_alloc * (s_room_tot / s_sum)
                                applied[s_idx] = s_alloc
                        else:
                            applied = np.minimum(room, alloc)
                        added = float(np.sum(applied))
                        if added <= 1e-12:
                            break
                        w_out += applied
                        excess -= added
                else:
                    break

            # Sector weight capping if sectors provided
            if sec_series is not None:
                for _ in range(10):
                    df_w = pd.DataFrame({'weight': w_out, 'sector': sec_series})
                    sec_sums = df_w.groupby('sector')['weight'].sum()
                    over_sectors = sec_sums[sec_sums > eff_max_sec + 1e-6]
                    if over_sectors.empty:
                        break
                    changed = True
                    excess_total = 0.0
                    for sec, total_s in over_sectors.items():
                        scale = eff_max_sec / total_s
                        sec_mask = (sec_series == sec).values
                        excess_total += float(np.sum(w_out[sec_mask] * (1.0 - scale)))
                        w_out[sec_mask] *= scale

                    under_mask = ~sec_series.isin(over_sectors.index).values
                    if np.any(under_mask) and np.sum(w_out[under_mask]) > 1e-12:
                        remaining_excess = excess_total
                        unique_secs = sec_series.unique()
                        for _redis_iter in range(15):
                            if remaining_excess < 1e-12:
                                break
                            cur_sec_sums = pd.Series(w_out).groupby(sec_series).sum().to_dict()
                            sec_headroom = np.array(
                                [max(0.0, eff_max_sec - float(cur_sec_sums.get(sec_series.iloc[idx], 0.0))) for idx in range(n)],
                                dtype=float,
                            )
                            stock_room = np.maximum(0.0, cap_weight - w_out)
                            room = np.where(under_mask, np.minimum(stock_room, sec_headroom), 0.0)
                            total_room = float(np.sum(room))
                            if total_room < 1e-12:
                                break
                            alloc = remaining_excess * (room / total_room)
                            applied = np.zeros(n, dtype=float)
                            for s_name in unique_secs:
                                s_idx = (sec_series == s_name).values & under_mask
                                if not np.any(s_idx):
                                    continue
                                s_room_tot = max(0.0, eff_max_sec - float(cur_sec_sums.get(s_name, 0.0)))
                                if s_room_tot <= 1e-12:
                                    continue
                                s_alloc = np.minimum(stock_room[s_idx], alloc[s_idx])
                                s_sum = float(np.sum(s_alloc))
                                if s_sum > s_room_tot and s_sum > 1e-12:
                                    s_alloc = s_alloc * (s_room_tot / s_sum)
                                applied[s_idx] = s_alloc
                            added = float(np.sum(applied))
                            if added <= 1e-12:
                                break
                            w_out += applied
                            remaining_excess -= added
                    else:
                        break

            if not changed:
                break

        sum_w = float(np.sum(w_out))
        if sum_w > feasible_cap + 1e-9 and sum_w > 1e-12:
            w_out = w_out * (feasible_cap / sum_w)
            sum_w = float(np.sum(w_out))

        # Sector-headroom- and stock-headroom-bounded water-filling up to feasible_cap
        if sum_w < feasible_cap - 1e-9:
            remaining = feasible_cap - sum_w
            for _wf_iter in range(15):
                if remaining < 1e-12:
                    break
                if sec_series is not None:
                    cur_sec_sums = pd.Series(w_out).groupby(sec_series).sum().to_dict()
                    sec_headroom = np.array(
                        [max(0.0, eff_max_sec - float(cur_sec_sums.get(sec_series.iloc[idx], 0.0))) for idx in range(n)],
                        dtype=float,
                    )
                else:
                    sec_headroom = np.full(n, 1.0, dtype=float)
                stock_room = np.maximum(0.0, cap_weight - w_out)
                room = np.minimum(stock_room, sec_headroom)
                tot_room = float(np.sum(room))
                if tot_room < 1e-12:
                    break
                pref = (w_out * room) if float(np.sum(w_out * room)) > 1e-12 else room
                pref_sum = float(np.sum(pref))
                alloc = remaining * (pref / pref_sum) if pref_sum > 1e-12 else np.zeros(n, dtype=float)
                if sec_series is not None:
                    applied = np.zeros(n, dtype=float)
                    for s_name in sec_series.unique():
                        s_idx = (sec_series == s_name).values
                        s_room_tot = max(0.0, eff_max_sec - float(cur_sec_sums.get(s_name, 0.0)))
                        if s_room_tot <= 1e-12:
                            continue
                        s_alloc = np.minimum(stock_room[s_idx], alloc[s_idx])
                        s_sum = float(np.sum(s_alloc))
                        if s_sum > s_room_tot and s_sum > 1e-12:
                            s_alloc = s_alloc * (s_room_tot / s_sum)
                        applied[s_idx] = s_alloc
                else:
                    applied = np.minimum(room, alloc)
                added = float(np.sum(applied))
                if added <= 1e-12:
                    break
                w_out += applied
                remaining -= added

        return np.clip(w_out, 0.0, cap_weight)

    w = _enforce_caps_and_waterfill(w)

    # 3. Factor exposure capping (e.g. Beta, Size, Value <= max_factor_exposure)
    if factor_loadings is not None:
        try:
            import pandas as pd
            if isinstance(factor_loadings, pd.DataFrame) and not factor_loadings.empty:
                f_df = factor_loadings.reindex(symbols).fillna(0.0) if symbols else factor_loadings.fillna(0.0)
                f_mat = f_df.values
                if f_mat.shape[0] == n:
                    for _ in range(5):
                        exposures = w @ f_mat
                        breaches = np.abs(exposures) > max_factor_exposure
                        if not np.any(breaches):
                            break
                        for f_idx in np.where(breaches)[0]:
                            target_scale = max_factor_exposure / max(1e-6, abs(exposures[f_idx]))
                            # V7-12: Use damped reduction (1 + target_scale)/2 to avoid over-suppressing multi-factor loading stocks
                            damped_scale = (1.0 + target_scale) * 0.50
                            f_col = f_mat[:, f_idx]
                            high_loading = np.abs(f_col) > np.median(np.abs(f_col))
                            w[high_loading] *= damped_scale
                        w = _enforce_caps_and_waterfill(w)
        except Exception as _fe:
            logger.debug(f"Factor constraint application skipped: {_fe}")

    w = _enforce_caps_and_waterfill(w)

    return w


def discretize_weights_to_lot_sizes(
    weights: Union[np.ndarray, List[float], Dict[str, float]],
    prices: Union[np.ndarray, List[float], Dict[str, float]],
    total_capital: float,
    lot_sizes: Optional[Union[np.ndarray, List[int], Dict[str, int], int]] = None,
    min_order_quantities: Optional[Union[np.ndarray, List[int], Dict[str, int], int]] = None,
    max_single_cap: float = 0.20,
    allow_greedy_remainder: bool = True
) -> Dict[str, Any]:
    """
    Converts continuous portfolio weights into executable discrete lot-sized integer shares.

    Parameters
    ----------
    weights : array-like or dict of symbol -> weight
    prices : array-like or dict of symbol -> latest close price
    total_capital : float, total cash/portfolio capital available
    lot_sizes : array-like or dict or int, lot size per asset (e.g. 1 for US/KRX, 100 for JP/VN)
    min_order_quantities : array-like or dict or int, minimum order shares per asset
    max_single_cap : float, maximum allowed weight per single asset (e.g. 0.20)
    allow_greedy_remainder : bool, whether to allocate residual cash to top remaining lots

    Returns
    -------
    Dict with:
      - 'shares': np.ndarray of discrete integer shares
      - 'amounts': np.ndarray of discrete capital allocated per asset (shares * price)
      - 'realized_weights': np.ndarray of actual weights (amounts / total_capital)
      - 'lot_sizes': np.ndarray of lot size applied per asset
      - 'min_order_quantities': np.ndarray of min order qty per asset
      - 'unallocated_cash': float, leftover cash
      - 'total_allocated': float, total cash allocated
      - 'is_executable': np.ndarray of bool, whether asset received >= min_order_quantity
    """
    if isinstance(weights, dict):
        symbols = list(weights.keys())
        w_arr = np.array([float(weights[s]) for s in symbols], dtype=float)
        if isinstance(prices, dict):
            p_arr = np.array([float(prices.get(s, 0.0) or 0.0) for s in symbols], dtype=float)
        else:
            p_arr = np.asarray(prices, dtype=float)
        if isinstance(lot_sizes, dict):
            l_arr = np.array([int(lot_sizes.get(s, 1) or 1) for s in symbols], dtype=int)
        elif isinstance(lot_sizes, (int, float)):
            l_arr = np.full(len(symbols), max(1, int(lot_sizes)), dtype=int)
        elif lot_sizes is not None:
            l_arr = np.asarray(lot_sizes, dtype=int)
        else:
            l_arr = np.ones(len(symbols), dtype=int)

        if isinstance(min_order_quantities, dict):
            m_arr = np.array([int(min_order_quantities.get(s, l_arr[i]) or l_arr[i]) for i, s in enumerate(symbols)], dtype=int)
        elif isinstance(min_order_quantities, (int, float)):
            m_arr = np.full(len(symbols), max(1, int(min_order_quantities)), dtype=int)
        elif min_order_quantities is not None:
            m_arr = np.asarray(min_order_quantities, dtype=int)
        else:
            m_arr = np.copy(l_arr)
    else:
        w_arr = np.asarray(weights, dtype=float)
        p_arr = np.asarray(prices, dtype=float) if prices is not None else np.zeros_like(w_arr)
        n = len(w_arr)
        if isinstance(lot_sizes, (int, float)):
            l_arr = np.full(n, max(1, int(lot_sizes)), dtype=int)
        elif lot_sizes is not None:
            l_arr = np.asarray(lot_sizes, dtype=int)
        else:
            l_arr = np.ones(n, dtype=int)

        if isinstance(min_order_quantities, (int, float)):
            m_arr = np.full(n, max(1, int(min_order_quantities)), dtype=int)
        elif min_order_quantities is not None:
            m_arr = np.asarray(min_order_quantities, dtype=int)
        else:
            m_arr = np.copy(l_arr)

    n = len(w_arr)
    if n == 0 or total_capital <= 0:
        return {
            'shares': np.array([], dtype=int),
            'amounts': np.array([]),
            'realized_weights': np.array([]),
            'lot_sizes': np.array([], dtype=int),
            'min_order_quantities': np.array([], dtype=int),
            'unallocated_cash': float(total_capital),
            'total_allocated': 0.0,
            'is_executable': np.array([], dtype=bool)
        }

    # Ensure clean price and lot arrays
    p_arr = np.where(np.isfinite(p_arr) & (p_arr > 0), p_arr, 0.0)
    l_arr = np.maximum(1, np.where(np.isfinite(l_arr), l_arr, 1))
    m_arr = np.maximum(l_arr, np.where(np.isfinite(m_arr), m_arr, l_arr))
    w_arr = np.nan_to_num(w_arr, nan=0.0)
    w_arr = np.clip(w_arr, 0.0, max_single_cap)

    # 1. Compute initial raw and lot-sized share quantities
    target_capital = w_arr * float(total_capital)
    raw_shares = np.where(p_arr > 0, target_capital / p_arr, 0.0)
    shares = np.where(p_arr > 0, (raw_shares // l_arr) * l_arr, 0).astype(int)

    # 2. Check minimum order feasibility & rounding up for high-conviction borderline allocations
    max_single_amount = float(total_capital * max_single_cap * 1.15)
    for i in range(n):
        if p_arr[i] <= 0:
            shares[i] = 0
            continue
        min_order_cost = float(m_arr[i] * p_arr[i])
        if shares[i] < m_arr[i]:
            # If target capital covers at least 50% of the minimum lot cost and does not exceed cap
            if target_capital[i] >= 0.50 * min_order_cost and min_order_cost <= max_single_amount:
                shares[i] = int(m_arr[i])
            else:
                shares[i] = 0

    # 3. Budget enforcement: ensure sum(shares * price) <= total_capital
    allocated_amounts = shares.astype(float) * p_arr
    total_allocated = float(np.sum(allocated_amounts))

    if total_allocated > total_capital:
        # Scale down or prune assets starting from lowest relative allocation / lowest weight
        sort_indices = np.argsort(w_arr)  # Smallest weights first
        for idx in sort_indices:
            if total_allocated <= total_capital:
                break
            if shares[idx] > 0 and p_arr[idx] > 0:
                cost_i = float(shares[idx] * p_arr[idx])
                shares[idx] = 0
                total_allocated -= cost_i

    # 4. Composite remainder lot allocation: distribute residual cash to top assets with highest composite conviction (V7-13)
    target_budget_sum = float(np.sum(w_arr) * total_capital)
    max_budget = min(total_capital, target_budget_sum) if target_budget_sum < (total_capital * 0.95) else total_capital
    remaining_cash = float(max_budget - np.sum(shares.astype(float) * p_arr))
    if allow_greedy_remainder and remaining_cash > 0:
        lot_costs = l_arr.astype(float) * p_arr
        valid_mask = (p_arr > 0) & (lot_costs > 0) & (shares >= m_arr)
        if np.any(valid_mask):
            # Composite priority: 50% fractional lot remainder + 50% target weight conviction
            remainders = np.where(valid_mask, ((raw_shares - shares.astype(float)) / l_arr.astype(float) * 0.50) + (w_arr * 0.50), -1.0)
            priority_order = np.argsort(-remainders)  # Highest remainder first

            for p_idx in priority_order:
                if remaining_cash <= 0:
                    break
                if not valid_mask[p_idx]:
                    continue
                lot_cost = float(lot_costs[p_idx])
                pos_cap_i = min(float(total_capital * max_single_cap), float(target_capital[p_idx] + lot_cost))
                curr_pos_val = float(shares[p_idx] * p_arr[p_idx])

                while remaining_cash >= lot_cost and (curr_pos_val + lot_cost) <= pos_cap_i:
                    shares[p_idx] += int(l_arr[p_idx])
                    remaining_cash -= lot_cost
                    curr_pos_val += lot_cost

    final_amounts = shares.astype(float) * p_arr
    final_total_alloc = float(np.sum(final_amounts))
    realized_weights = final_amounts / max(float(total_capital), 1e-6)
    is_executable = (shares >= m_arr) & (shares > 0)

    return {
        'shares': shares,
        'amounts': final_amounts,
        'realized_weights': realized_weights,
        'lot_sizes': l_arr,
        'min_order_quantities': m_arr,
        'unallocated_cash': float(total_capital - final_total_alloc),
        'total_allocated': final_total_alloc,
        'is_executable': is_executable
    }


def _summarize_correlation_matrix(cmat: np.ndarray) -> Tuple[float, float]:
    """
    Summarizes an asset or sleeve correlation matrix into:
      - mean_cross_corr: mean off-diagonal pairwise correlation
      - absorption_ratio: largest eigenvalue share (systemic co-movement / contagion)
    """
    n_k = int(cmat.shape[0])
    if n_k < 2:
        return 0.20, 0.50
    c_clean = np.clip(np.nan_to_num(np.asarray(cmat, dtype=np.float64), nan=0.0), -0.95, 0.95)
    c_clean = 0.5 * (c_clean + c_clean.T)
    np.fill_diagonal(c_clean, 1.0)
    mean_c = (float(np.sum(c_clean)) - n_k) / max(1, n_k * (n_k - 1))
    eigvals = np.linalg.eigvalsh(c_clean)
    eig_pos = np.maximum(0.0, eigvals)
    tot_eig = max(1.0, float(np.sum(eig_pos)))
    ar = float(np.max(eig_pos)) / tot_eig
    return float(np.clip(mean_c, -0.50, 0.95)), float(np.clip(ar, 0.20, 0.98))


def compute_cross_asset_correlation_metrics_from_returns(
    returns_matrix: Any,
    lookback: int = 60,
) -> Dict[str, float]:
    """
    Computes cross-asset correlation diagnostics (`mean_cross_corr`, `absorption_ratio`,
    `avg_corr`) from a T x N matrix or DataFrame of asset/sleeve returns.
    """
    if returns_matrix is None:
        return {"mean_cross_corr": 0.20, "absorption_ratio": 0.50, "n_assets": 0.0}
    arr = np.asarray(returns_matrix, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[0] < 10 or arr.shape[1] < 2:
        return {"mean_cross_corr": 0.20, "absorption_ratio": 0.50, "n_assets": float(arr.shape[1] if arr.ndim == 2 else 0)}
    tail = arr[-min(arr.shape[0], max(15, int(lookback))):]
    stds = np.nanstd(tail, axis=0)
    live = np.where(np.isfinite(stds) & (stds > 1e-8))[0]
    if len(live) < 2:
        return {"mean_cross_corr": 0.20, "absorption_ratio": 0.50, "n_assets": float(len(live))}
    sub = np.nan_to_num(tail[:, live], nan=0.0)
    cmat = np.corrcoef(sub, rowvar=False)
    mean_c, ar = _summarize_correlation_matrix(cmat)
    return {
        "mean_cross_corr": round(mean_c, 4),
        "absorption_ratio": round(ar, 4),
        "n_assets": float(len(live)),
    }


def compute_cross_asset_correlation_state(
    sleeve_groups: Dict[str, List[str]],
    p_valid_map: Dict[str, np.ndarray],
    started_map: Dict[str, bool],
    lookback: int = 60,
) -> Dict[str, float]:
    """
    Computes causal cross-asset correlation structure across economic asset classes
    (`EQUITY`, `RATES`, `GOLD`, `CMDTY`, `CREDIT`, `FX`) relative to risk-free zero-correlation CASH.
    """
    sl_rets: Dict[str, np.ndarray] = {}
    win = max(20, int(lookback))
    for sname, cols in sleeve_groups.items():
        if not cols:
            continue
        series_list: List[np.ndarray] = []
        for c in cols:
            if not started_map.get(c, False):
                continue
            pa = p_valid_map.get(c)
            if pa is None or len(pa) < win + 2:
                continue
            tail = pa[-(win + 1):]
            rb = np.diff(tail) / np.maximum(1e-12, tail[:-1])
            if np.all(np.isfinite(rb)) and float(np.std(rb)) > 1e-8:
                series_list.append(rb)
        if series_list:
            sl_rets[sname] = np.mean(np.vstack(series_list), axis=0)

    def _pair_corr(a: str, b: str, default: float) -> float:
        if a in sl_rets and b in sl_rets:
            sa, sb = sl_rets[a], sl_rets[b]
            if float(np.std(sa)) > 1e-8 and float(np.std(sb)) > 1e-8:
                c = float(np.corrcoef(sa, sb)[0, 1])
                if math.isfinite(c):
                    return float(np.clip(c, -0.95, 0.95))
        return default

    keys = [k for k in ("EQUITY", "RATES", "GOLD", "CMDTY", "CREDIT") if k in sl_rets]
    if len(keys) >= 2:
        cmat = np.corrcoef(np.vstack([sl_rets[k] for k in keys]))
        mean_c, ar = _summarize_correlation_matrix(cmat)
    else:
        mean_c, ar = 0.20, 0.50

    return {
        "corr_eq_bond": _pair_corr("EQUITY", "RATES", -0.10),
        "corr_eq_cmdty": _pair_corr("EQUITY", "CMDTY", 0.25),
        "corr_eq_gold": _pair_corr("EQUITY", "GOLD", 0.05),
        "corr_bond_cmdty": _pair_corr("RATES", "CMDTY", 0.15),
        "corr_bond_gold": _pair_corr("RATES", "GOLD", 0.35),
        "mean_cross_corr": mean_c,
        "absorption_ratio": ar,
    }


def calculate_cash_inclusive_correlation_weights(
    expected_returns: np.ndarray,
    cov_annual: np.ndarray,
    risk_free_rate: float = 0.02,
    basis_matrix: Optional[np.ndarray] = None,
    sleeve_names: Optional[List[str]] = None,
    sleeve_caps: Optional[np.ndarray] = None,
    asset_caps: Optional[np.ndarray] = None,
    borrow_spread_dec: float = 0.0075,
    max_gross_leverage: float = 1.45,
    target_vol: float = 0.135,
    tan_weight: float = 0.30,
    cash_gamma: float = 2.6,
    hedge_bonus_k: float = 0.35,
    eq_corr_boost: float = 0.65,
    absorption_ratio: float = 0.50,
    min_risky_floor: float = 0.20,
    max_risky_ceil: Optional[float] = None,
    enable_cost_aware: bool = False,
    prev_weights: Optional[np.ndarray] = None,
    asset_rt_costs: Optional[np.ndarray] = None,
    cost_aware_horizon_years: float = 0.50,
    cost_aware_penalty_mult: float = 1.0,
) -> Tuple[np.ndarray, float, Dict[str, Any]]:
    """
    Solves Two-Fund Cash-Inclusive Cross-Asset Correlation Portfolio Optimization.

    Models `CASH` as a zero-correlation, zero-variance-drag asset earning `risk_free_rate`.
    Combines regularized Tangency excess-return directions with correlation-penalized
    excess-Sharpe Risk Parity (`tan_weight` blend), and applies a two-tier hurdle:
      - Up to 1.0x capital competes strictly against `CASH` (`expected_return - risk_free_rate`)
      - Leverage > 1.0x only triggers when excess return clears `risk_free_rate + borrow_spread`
        with positive risk-adjusted Sharpe, leaving uncompetitive capital in explicit `CASH`.
      - When `enable_cost_aware=True` and `asset_rt_costs` is supplied, deducts annualized
        one-way entry/switch transaction costs from unheld candidates and deducts expected
        portfolio rebalancing cost (`sum(|dw| * 0.5 * rt_cost) / horizon`) before sizing
        cash competition and leverage > 1.0x.

    Returns:
      (risky_asset_weights, explicit_cash_weight, diagnostics)
    """
    mu_raw = np.asarray(expected_returns, dtype=np.float64).ravel()
    mu_raw_gross = mu_raw.copy()
    n_assets = int(mu_raw.shape[0])
    cov_a = np.asarray(cov_annual, dtype=np.float64)
    if n_assets == 0 or cov_a.shape != (n_assets, n_assets):
        return np.zeros(max(0, n_assets), dtype=np.float64), 1.0, {
            "cash_weight": 1.0,
            "excess_sharpe": 0.0,
            "diversification_ratio": 1.0,
            "k_star": 0.0,
        }

    rt_costs_arr: Optional[np.ndarray] = None
    prev_w_arr: Optional[np.ndarray] = None
    ca_horizon = max(0.10, float(cost_aware_horizon_years))
    ca_mult = max(0.0, float(cost_aware_penalty_mult))
    if enable_cost_aware and asset_rt_costs is not None:
        _rt = np.asarray(asset_rt_costs, dtype=np.float64).ravel()
        if _rt.shape[0] == n_assets:
            rt_costs_arr = np.maximum(0.0, np.nan_to_num(_rt, nan=0.0))
        if prev_weights is not None:
            _pw = np.asarray(prev_weights, dtype=np.float64).ravel()
            if _pw.shape[0] == n_assets:
                prev_w_arr = np.nan_to_num(_pw, nan=0.0)
        else:
            prev_w_arr = np.zeros(n_assets, dtype=np.float64)
        # Penalize unheld assets for direction/screening hysteresis only (mu_raw_gross kept clean
        # for portfolio-level sizing below so unheld entry costs are never double-counted).
        unheld_mask = (np.abs(prev_w_arr) <= 1e-4).astype(np.float64)
        mu_raw = mu_raw_gross - ca_mult * unheld_mask * (0.5 * rt_costs_arr / ca_horizon)

    if basis_matrix is not None:
        U = np.asarray(basis_matrix, dtype=np.float64)
        n_units = int(U.shape[1])
        Sigma_u = (U.T @ cov_a @ U)
        mu_u = U.T @ mu_raw
        mu_u_gross = U.T @ mu_raw_gross
    else:
        U = np.eye(n_assets, dtype=np.float64)
        n_units = n_assets
        Sigma_u = cov_a
        mu_u = mu_raw
        mu_u_gross = mu_raw_gross

    if n_units == 0:
        return np.zeros(n_assets, dtype=np.float64), 1.0, {
            "cash_weight": 1.0,
            "excess_sharpe": 0.0,
            "diversification_ratio": 1.0,
            "k_star": 0.0,
        }

    Sigma_u = 0.5 * (Sigma_u + Sigma_u.T)
    Sigma_u = np.nan_to_num(Sigma_u, nan=0.0)
    unit_vols = np.sqrt(np.maximum(1e-4, np.diag(Sigma_u)))
    corr_u = np.clip(np.nan_to_num(Sigma_u / np.outer(unit_vols, unit_vols), nan=0.0), -0.95, 0.95)
    np.fill_diagonal(corr_u, 1.0)

    rf = float(max(0.0, risk_free_rate))
    mu_ex = np.clip(np.nan_to_num(mu_u, nan=0.0) - rf, -0.10, 0.34)
    mu_ex_gross = np.clip(np.nan_to_num(mu_u_gross, nan=0.0) - rf, -0.10, 0.34)
    sr_u = mu_ex / np.maximum(0.05, unit_vols)

    names = list(sleeve_names) if sleeve_names and len(sleeve_names) == n_units else [f"A_{i}" for i in range(n_units)]
    eq_idx = names.index("EQUITY_BOOK") if "EQUITY_BOOK" in names else -1

    keep_score = np.zeros(n_units, dtype=np.float64)
    for i, sname in enumerate(names):
        if basis_matrix is not None:
            rho_with_eq = float(corr_u[i, eq_idx]) if (eq_idx >= 0 and i != eq_idx) else 0.35
            hedge_val = max(0.0, 0.15 - rho_with_eq) * hedge_bonus_k if (eq_idx >= 0 and i != eq_idx) else 0.0
            eff_sr = float(sr_u[i]) + hedge_val
            if sname != "EQUITY_BOOK" and (eff_sr < 0.22 or (rho_with_eq > 0.25 and float(sr_u[i]) < 0.35)):
                continue
            if float(mu_ex[i]) <= 0.005 and hedge_val <= 0.02:
                continue
            keep_score[i] = max(0.02, eff_sr)
        else:
            peers = [j for j in range(n_units) if j != i]
            avg_rho = float(np.mean([corr_u[i, j] for j in peers])) if peers else 0.0
            hedge_val = max(0.0, 0.15 - avg_rho) * hedge_bonus_k
            eff_sr = float(sr_u[i]) + hedge_val
            if float(mu_ex[i]) <= 0.002 and hedge_val <= 0.03:
                continue
            if eff_sr <= 0.05:
                continue
            keep_score[i] = max(0.02, eff_sr)

    if float(np.sum(keep_score)) <= 1e-9:
        return np.zeros(n_assets, dtype=np.float64), 1.0, {
            "cash_weight": 1.0,
            "excess_sharpe": 0.0,
            "diversification_ratio": 1.0,
            "k_star": 0.0,
        }

    reg_cov = 0.72 * Sigma_u + 0.28 * np.diag(np.maximum(1e-4, np.diag(Sigma_u)))
    evals, evecs = np.linalg.eigh(reg_cov)
    inv_cov = evecs @ np.diag(1.0 / np.maximum(evals, 1e-4)) @ evecs.T

    mu_pos = np.where(keep_score > 0.0, np.maximum(0.01, mu_ex), 0.0)
    w_tan_raw = np.where(keep_score > 0.0, np.maximum(0.0, inv_cov @ mu_pos), 0.0)

    avg_peer_corr = np.zeros(n_units, dtype=np.float64)
    if n_units > 1:
        for i in range(n_units):
            peers = [j for j in range(n_units) if j != i and keep_score[j] > 0.0]
            avg_peer_corr[i] = float(np.mean([corr_u[i, j] for j in peers])) if peers else 0.0
    corr_div_factor = np.clip(1.20 - float(eq_corr_boost) * avg_peer_corr, 0.50, 1.55)
    sr_tilt = np.power(np.maximum(0.05, keep_score), 1.35)
    w_erc_raw = np.where(keep_score > 0.0, (sr_tilt * corr_div_factor) / np.maximum(0.06, unit_vols), 0.0)

    u_tan = w_tan_raw / float(np.sum(w_tan_raw)) if float(np.sum(w_tan_raw)) > 1e-9 else np.zeros(n_units)
    u_erc = w_erc_raw / float(np.sum(w_erc_raw)) if float(np.sum(w_erc_raw)) > 1e-9 else np.zeros(n_units)
    tw = float(np.clip(tan_weight, 0.0, 1.0))
    u_comb = tw * u_tan + (1.0 - tw) * u_erc
    s_comb = float(np.sum(u_comb))
    if s_comb <= 1e-9:
        return np.zeros(n_assets, dtype=np.float64), 1.0, {
            "cash_weight": 1.0,
            "excess_sharpe": 0.0,
            "diversification_ratio": 1.0,
            "k_star": 0.0,
        }
    u_comb /= s_comb

    if sleeve_caps is not None and len(sleeve_caps) == n_units:
        caps = np.asarray(sleeve_caps, dtype=np.float64)
        for _ in range(4):
            over = u_comb > caps
            if not np.any(over):
                break
            ex = float(np.sum(u_comb[over] - caps[over]))
            u_comb[over] = caps[over]
            under = (~over) & (keep_score > 0.0)
            if np.any(under) and float(np.sum(u_comb[under])) > 1e-9:
                u_comb[under] += ex * (u_comb[under] / float(np.sum(u_comb[under])))
        if float(np.sum(u_comb)) > 1e-9:
            u_comb /= float(np.sum(u_comb))

    p_ex_mu_1x_gross = float(np.dot(u_comb, mu_ex_gross))
    p_var = max(1e-5, float(u_comb @ Sigma_u @ u_comb))
    p_vol = math.sqrt(p_var)
    div_r = float(np.dot(u_comb, unit_vols)) / max(1e-6, p_vol)

    eff_max_g = float(max_gross_leverage) if max_risky_ceil is None else float(min(max_gross_leverage, max_risky_ceil))
    gamma = max(0.5, float(cash_gamma))
    est_turn_cost_ann_1x = 0.0
    if enable_cost_aware and rt_costs_arr is not None and prev_w_arr is not None:
        w_dir_1x = np.maximum(0.0, U @ u_comb)
        k_init_1x = float(np.clip(max(0.0, p_ex_mu_1x_gross) / (gamma * p_var), min_risky_floor, min(1.00, eff_max_g)))
        est_turn_cost_ann_1x = float(
            ca_mult * np.sum(np.abs(w_dir_1x * k_init_1x - prev_w_arr) * (0.5 * rt_costs_arr)) / ca_horizon
        )
    # Deduct total amortized rebalancing cost (unheld entries + held delta) exactly ONCE from gross excess return
    p_ex_mu_1x_net = p_ex_mu_1x_gross - est_turn_cost_ann_1x
    p_ex_sr = p_ex_mu_1x_net / max(0.04, p_vol)
    kelly_1x = float(np.clip(max(0.0, p_ex_mu_1x_net) / (gamma * p_var), min_risky_floor, min(1.00, eff_max_g)))

    k_lev_add = 0.0
    p_ex_mu_lev_gross = p_ex_mu_1x_gross - max(0.0, float(borrow_spread_dec))
    est_turn_cost_ann_lev = 0.0
    if eff_max_g > 1.001 and kelly_1x >= 0.99 and p_ex_mu_lev_gross > 0.015 and p_ex_sr > 0.45:
        kelly_full_gross = max(0.0, p_ex_mu_lev_gross / (gamma * p_var))
        vol_cap_k = (float(target_vol) * 1.12) / max(0.04, p_vol)
        k_cand_lev = max(1.0, min(kelly_full_gross, vol_cap_k, eff_max_g))
        p_ex_mu_lev = p_ex_mu_lev_gross
        if enable_cost_aware and rt_costs_arr is not None and prev_w_arr is not None:
            w_cand_lev = np.maximum(0.0, U @ (k_cand_lev * u_comb))
            est_turn_cost_ann_lev = float(
                ca_mult * np.sum(np.abs(w_cand_lev - prev_w_arr) * (0.5 * rt_costs_arr)) / ca_horizon
            )
            p_ex_mu_lev = p_ex_mu_lev_gross - est_turn_cost_ann_lev
        if p_ex_mu_lev > 0.015:
            kelly_full = max(0.0, p_ex_mu_lev / (gamma * p_var))
            k_lev_add = max(0.0, min(kelly_full, vol_cap_k, eff_max_g) - 1.00)

    k_star = kelly_1x + k_lev_add
    ar = float(absorption_ratio)
    if ar > 0.74 and p_ex_sr < 0.35:
        k_star *= max(0.65, 1.0 - 0.55 * ((ar - 0.74) / 0.20) * (1.0 - max(0.0, p_ex_sr) / 0.35))
    k_star = float(np.clip(k_star, min_risky_floor, max(min_risky_floor, eff_max_g)))

    w_assets = np.maximum(0.0, U @ (k_star * u_comb))
    if asset_caps is not None and len(asset_caps) == n_assets:
        w_assets = np.minimum(w_assets, np.asarray(asset_caps, dtype=np.float64))

    tot_w = float(np.sum(w_assets))
    cash_w = max(0.0, 1.0 - tot_w)
    return w_assets, cash_w, {
        "cash_weight": round(cash_w, 4),
        "excess_sharpe": round(float(p_ex_sr), 4),
        "diversification_ratio": round(float(div_r), 3),
        "k_star": round(float(k_star), 4),
        "absorption_ratio": round(ar, 4),
        "p_ex_mu_1x_gross": round(p_ex_mu_1x_gross, 6),
        "p_ex_mu_1x_net": round(p_ex_mu_1x_net, 6),
        "est_turn_cost_ann_1x": round(est_turn_cost_ann_1x, 6),
        "est_turn_cost_ann_lev": round(est_turn_cost_ann_lev, 6),
    }




