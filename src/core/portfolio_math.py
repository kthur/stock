"""Pure covariance shrinkage, risk-parity, and sector-constraint portfolio math helper."""

from __future__ import annotations

from typing import Callable, Dict, Optional, Union

import numpy as np
import pandas as pd
from scipy.optimize import minimize


class PortfolioMathHelper:
    """Shared quantitative optimization primitives without risk/execution layer imports."""

    def __init__(self, default_max_weight: float = 0.15, default_max_sector_weight: float = 0.30):
        safe_max_w = float(default_max_weight) if (default_max_weight is not None and np.isfinite(default_max_weight)) else 0.15
        self.default_max_weight = max(0.01, min(1.0, safe_max_w))
        safe_sec_w = float(default_max_sector_weight) if (default_max_sector_weight is not None and np.isfinite(default_max_sector_weight)) else 0.30
        self.default_max_sector_weight = max(0.01, min(1.0, safe_sec_w))

    def calculate_covariance_matrix(
        self,
        returns_df: pd.DataFrame,
        shrinkage: Optional[float] = None,
        tail_stress_weight: float = 0.0,
        tail_stress_fn: Optional[Callable[[np.ndarray, np.ndarray, float], np.ndarray]] = None,
    ) -> pd.DataFrame:
        """Calculate covariance matrix with Ledoit-Wolf shrinkage and optional tail-stress hook."""
        if returns_df.empty or len(returns_df) < 5:
            n_assets = len(returns_df.columns) if not returns_df.empty else 1
            cols = returns_df.columns if not returns_df.empty else ["ASSET"]
            return pd.DataFrame(np.eye(n_assets) * 0.0004, index=cols, columns=cols)

        clean_returns = returns_df.dropna()
        if len(clean_returns) >= 10 and clean_returns.shape[1] >= 2 and shrinkage is None:
            try:
                from sklearn.covariance import LedoitWolf

                lw = LedoitWolf()
                lw.fit(clean_returns.values)
                cov_mat = lw.covariance_
                if tail_stress_weight > 0 and tail_stress_fn is not None:
                    cov_mat = tail_stress_fn(clean_returns.values, cov_mat, tail_stress_weight)
                return pd.DataFrame(cov_mat, index=returns_df.columns, columns=returns_df.columns)
            except Exception:
                pass

        safe_shrinkage = float(shrinkage) if (shrinkage is not None and np.isfinite(shrinkage)) else 0.1
        safe_shrinkage = max(0.0, min(1.0, safe_shrinkage))
        cov_sample = returns_df.cov().fillna(0.0)
        n_assets = cov_sample.shape[0]
        prior = np.eye(n_assets) * np.trace(cov_sample.values) / max(n_assets, 1)
        shrunk_cov = (1.0 - safe_shrinkage) * cov_sample.values + safe_shrinkage * prior
        if tail_stress_weight > 0 and len(clean_returns) >= 5 and tail_stress_fn is not None:
            shrunk_cov = tail_stress_fn(clean_returns.values, shrunk_cov, tail_stress_weight)
        return pd.DataFrame(shrunk_cov, index=returns_df.columns, columns=returns_df.columns)

    def optimize_risk_parity(
        self,
        returns_df: pd.DataFrame,
        max_weight: Optional[float] = None,
    ) -> Dict[str, float]:
        """Equal Risk Contribution (ERC) risk parity solver."""
        if max_weight is None:
            max_weight = self.default_max_weight

        symbols = list(returns_df.columns)
        n_assets = len(symbols)
        if n_assets == 0:
            return {}
        if n_assets == 1:
            return {symbols[0]: 1.0}

        eff_max_w = max(float(max_weight), 1.05 / n_assets)
        cov_matrix = self.calculate_covariance_matrix(returns_df).values

        def risk_budget_objective(weights, cov):
            portfolio_vol = np.sqrt(np.dot(weights.T, np.dot(cov, weights)))
            if portfolio_vol < 1e-8:
                return 0.0
            marginal_contrib = np.dot(cov, weights) / portfolio_vol
            risk_contrib = weights * marginal_contrib
            target_risk = portfolio_vol / n_assets
            return np.sum((risk_contrib - target_risk) ** 2)

        init_weights = np.ones(n_assets) / n_assets
        bounds = tuple((0.0, eff_max_w) for _ in range(n_assets))
        constraints = ({"type": "eq", "fun": lambda w: np.sum(w) - 1.0},)

        res = minimize(
            risk_budget_objective,
            init_weights,
            args=(cov_matrix,),
            method="SLSQP",
            bounds=bounds,
            constraints=constraints,
            options={"maxiter": 500, "ftol": 1e-9},
        )
        weights = init_weights if not res.success else res.x / np.sum(res.x)
        return {sym: float(w) for sym, w in zip(symbols, weights)}

    def optimize_return_tilted_risk_parity(
        self,
        returns_df: pd.DataFrame,
        expected_returns: Optional[Union[pd.Series, Dict[str, float]]] = None,
        tilt_exponent: float = 1.0,
        max_weight: Optional[float] = None,
    ) -> Dict[str, float]:
        """Return-tilted ERC risk parity optimizer with Sharpe-Kelly tilting."""
        if max_weight is None:
            max_weight = self.default_max_weight

        symbols = list(returns_df.columns)
        n_assets = len(symbols)
        if n_assets == 0:
            return {}
        if n_assets == 1:
            return {symbols[0]: 1.0}

        eff_max_w = max(float(max_weight), 1.05 / n_assets)
        base_erc = self.optimize_risk_parity(returns_df, max_weight=eff_max_w)
        if expected_returns is None or (isinstance(expected_returns, (pd.Series, dict)) and len(expected_returns) == 0):
            return base_erc

        if isinstance(expected_returns, pd.Series):
            er_dict = expected_returns.to_dict()
        elif isinstance(expected_returns, dict):
            er_dict = expected_returns
        else:
            er_dict = {}

        er_vals = np.array([float(er_dict.get(s, 1.0)) for s in symbols], dtype=np.float64)
        er_vals = np.nan_to_num(er_vals, nan=1.0, posinf=1.0, neginf=0.0)
        er_pos = np.maximum(er_vals, 0.001)
        mean_er = float(np.mean(er_pos)) if np.mean(er_pos) > 0 else 1.0
        raw_tilt_factors = (er_pos / mean_er) ** max(0.1, min(3.0, float(tilt_exponent)))

        vols = returns_df.std(ddof=1).values
        vols = np.where((vols <= 0) | np.isnan(vols), 0.015, vols)
        kelly_factors = er_pos / (vols ** 1.5)
        mean_kelly = float(np.mean(kelly_factors)) if np.mean(kelly_factors) > 0 else 1.0
        kelly_tilt = (kelly_factors / mean_kelly) ** max(0.1, min(2.0, float(tilt_exponent)))
        tilt_factors = 0.50 * raw_tilt_factors + 0.50 * kelly_tilt

        if np.any(er_vals >= 15.0):
            eff_max_w = min(0.30, max(eff_max_w, 0.25))

        raw_erc_arr = np.array([base_erc.get(s, 1.0 / n_assets) for s in symbols], dtype=np.float64)
        tilted_raw = raw_erc_arr * tilt_factors
        tilted_target = tilted_raw / max(np.sum(tilted_raw), 1e-12)

        def projection_objective(w):
            return np.sum((w - tilted_target) ** 2)

        init_weights = np.clip(tilted_target, 0.0, eff_max_w)
        init_weights = init_weights / max(np.sum(init_weights), 1e-12)
        bounds = tuple((0.0, eff_max_w) for _ in range(n_assets))
        constraints = ({"type": "eq", "fun": lambda w: np.sum(w) - 1.0},)

        res = minimize(
            projection_objective,
            init_weights,
            method="SLSQP",
            bounds=bounds,
            constraints=constraints,
            options={"maxiter": 300, "ftol": 1e-9},
        )
        if not res.success:
            final_weights = np.clip(tilted_target, 0.0, eff_max_w)
            final_weights = final_weights / max(np.sum(final_weights), 1e-12)
        else:
            final_weights = res.x / max(np.sum(res.x), 1e-12)
        return {sym: float(w) for sym, w in zip(symbols, final_weights)}

    def apply_factor_and_sector_constraints(
        self,
        weights: Dict[str, float],
        sector_map: Dict[str, str],
        max_sector_weight: Optional[float] = None,
    ) -> Dict[str, float]:
        """Caps sector weights cleanly while keeping total sum <= 1.0."""
        if max_sector_weight is None:
            max_sector_weight = self.default_max_sector_weight
        if not weights:
            return {}
        total_w = sum(weights.values())
        if total_w < 1e-8:
            return dict(weights)

        symbols = list(weights.keys())
        w_arr = np.array([weights[s] for s in symbols], dtype=np.float64)
        if total_w > 1.0 + 1e-8:
            w_arr /= total_w

        sectors = sorted(list(set(sector_map.get(s, "Unknown") for s in symbols)))
        eff_max_sector_w = max(float(max_sector_weight), 1.05 / max(1, len(sectors)))

        for _ in range(10):
            for sec in sectors:
                idx = [i for i, s in enumerate(symbols) if sector_map.get(s, "Unknown") == sec]
                if idx:
                    s_sum = np.sum(w_arr[idx])
                    if s_sum > eff_max_sector_w + 1e-8:
                        w_arr[idx] *= (eff_max_sector_w / s_sum)

            w_tot = np.sum(w_arr)
            if abs(w_tot - 1.0) < 1e-6 or w_tot <= 0:
                break
            if w_tot > 1.0:
                w_arr /= w_tot
            else:
                eligible_secs = []
                for sec in sectors:
                    idx = [i for i, s in enumerate(symbols) if sector_map.get(s, "Unknown") == sec]
                    if idx and np.sum(w_arr[idx]) < eff_max_sector_w - 1e-8:
                        eligible_secs.append(sec)
                if not eligible_secs:
                    break
                needed = 1.0 - w_tot
                eligible_idx = [i for i, s in enumerate(symbols) if sector_map.get(s, "Unknown") in eligible_secs]
                el_sum = np.sum(w_arr[eligible_idx])
                if el_sum > 1e-8:
                    w_arr[eligible_idx] *= (1.0 + (needed / el_sum))
                else:
                    w_arr[eligible_idx] += (needed / len(eligible_idx))

        for sec in sectors:
            idx = [i for i, s in enumerate(symbols) if sector_map.get(s, "Unknown") == sec]
            if idx:
                s_sum = np.sum(w_arr[idx])
                if s_sum > eff_max_sector_w + 1e-8:
                    w_arr[idx] *= (eff_max_sector_w / s_sum)

        w_tot = np.sum(w_arr)
        if w_tot > 1.0 + 1e-8:
            w_arr /= w_tot
        return {sym: float(w) for sym, w in zip(symbols, w_arr)}


__all__ = ["PortfolioMathHelper"]
