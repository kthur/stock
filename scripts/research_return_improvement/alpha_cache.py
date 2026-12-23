"""Self-contained tracked causal alpha cache wrapper with strategy ablation support."""
from __future__ import annotations

from typing import Any, Dict, Optional, Set, Tuple

import numpy as np
import pandas as pd

from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.ai.factor_orthogonalizer import FactorOrthogonalizerEngine
from src.ai.score_normalizer import CrossSectionalScoreNormalizer
from src.backtest.historical_stock_universe_backtester import (
    CANONICAL_37_COLUMNS,
    COL_TO_STRATEGY_MAP,
    HistoricalStockUniverseBacktester,
    compute_bayesian_coverage_shrinkage,
    compute_cross_sectional_factor_scores,
)


def factor_cache_key(date: pd.Timestamp, target_horizon, horizon_weights) -> str:
    if target_horizon is not None:
        signature = f"H{target_horizon}"
    elif horizon_weights:
        signature = "W" + "_".join(
            f"{k}:{round(float(v), 6)}" for k, v in sorted(horizon_weights.items(), key=lambda kv: str(kv[0]))
        )
    else:
        signature = "NONE"
    return f"{date.strftime('%Y-%m-%d')}_{signature}"


def patch_backtester_alpha_with_cache(
    bt: HistoricalStockUniverseBacktester,
    factor_cache: Dict[str, pd.DataFrame],
    drop_strategies: Optional[Set[str]] = None,
    *,
    tilts: Optional[Dict[Tuple[int, str, str], Dict[str, float]]] = None,
    local_scales: Optional[Dict[Tuple[str, str], Dict[str, float]]] = None,
    local_adjust_mode: str = "renorm",  # renorm | neutral_shrink
    weight_audit: Optional[Dict[Tuple[str, str], Set[str]]] = None,
    score_weight_audit: Optional[Dict[Tuple[str, str], Tuple[pd.DataFrame, pd.DataFrame]]] = None,
) -> None:
    """Wrap compute_alpha_scores with optional drop_strategies ablation and shared factor_cache."""
    drop_set = set(drop_strategies or ())
    adj_mode = str(local_adjust_mode or "renorm").strip().lower()
    if adj_mode not in {"renorm", "neutral_shrink"}:
        raise ValueError(f"Unsupported local_adjust_mode: {local_adjust_mode}")
    if tilts is not None and local_scales is not None:
        raise ValueError("Choose annual IC or local market adjustments for a single experiment")

    def custom_compute_alpha(
        date: Any,
        regime: Any,
        panel: Optional[Any] = None,
        target_horizon: Optional[int] = None,
        horizon_weights: Optional[Dict[Any, float]] = None,
        regime_probs: Optional[Dict[str, float]] = None,
    ) -> Dict[str, float]:
        p = panel or bt._panel or bt.load_panel()
        cur_date = pd.to_datetime(date)
        active_syms = p.get_active_symbols(cur_date)
        if not active_syms:
            return {}

        eff_horizon_weights = horizon_weights
        if target_horizon is None and eff_horizon_weights is None:
            _dom_r_key = str(
                max(regime_probs, key=lambda k: float(regime_probs[k] or 0.0))
                if isinstance(regime_probs, dict) and regime_probs
                else (
                    max(regime, key=lambda k: float(regime[k] or 0.0))
                    if isinstance(regime, dict) and regime
                    else regime
                )
            ).upper()
            eff_horizon_weights = dict(
                bt.REGIME_HORIZON_WEIGHTS.get(_dom_r_key, bt.REGIME_HORIZON_WEIGHTS["SIDEWAYS_LOW_VOL"])
            )

        c_key = factor_cache_key(cur_date, target_horizon, eff_horizon_weights)
        if c_key in factor_cache:
            df_factors = factor_cache[c_key]
        else:
            df_factors = compute_cross_sectional_factor_scores(
                p, cur_date, symbols=active_syms,
                target_horizon=target_horizon, horizon_weights=eff_horizon_weights,
            )
            factor_cache[c_key] = df_factors
        if df_factors.empty:
            return {}

        strat_cols = [c for c in CANONICAL_37_COLUMNS if c in df_factors.columns]
        raw_mat = df_factors[strat_cols].to_numpy(dtype=np.float64, copy=True)
        strat_names = [COL_TO_STRATEGY_MAP.get(c, c.replace("_score", "")) for c in strat_cols]

        df_in = df_factors.copy()
        for idx_c, s_name in enumerate(strat_names):
            if s_name in drop_set:
                col_c = strat_cols[idx_c]
                raw_mat[:, idx_c] = np.nan
                df_in[col_c] = np.nan
        valid_mask = np.isfinite(raw_mat)

        if getattr(bt, "normalizer", None) is None:
            bt.normalizer = CrossSectionalScoreNormalizer(method="student_t_4")
        norm_mode = str(getattr(bt, "alpha_norm_mode", "market") or "market").lower()
        reg_upper = str(regime).upper()
        if norm_mode == "global":
            eff_market_col = None
        elif norm_mode == "adaptive":
            eff_market_col = "market" if ("BULL_LOW_VOL" in reg_upper) else None
        elif norm_mode == "bear_global":
            eff_market_col = None if ("BEAR" in reg_upper or "CRISIS" in reg_upper or "SIDEWAYS_HIGH_VOL" in reg_upper) else "market"
        else:
            eff_market_col = "market"

        df_norm = bt.normalizer.normalize_scores(df_in, strategy_cols=strat_cols, market_col=eff_market_col, method="student_t_4")

        if getattr(bt, "orthogonalizer", None) is None:
            bt.orthogonalizer = FactorOrthogonalizerEngine(default_method="pca_zca", ridge_epsilon=0.50, preserve_top_k=12, cov_method="oas")
        valid_ortho_cols = [c for c in strat_cols if df_norm[c].notna().any()]
        if len(df_norm) >= 3 and len(valid_ortho_cols) >= 2:
            df_ortho = bt.orthogonalizer.orthogonalize(
                df_norm, strategy_cols=valid_ortho_cols, method="pca_zca",
                preserve_top_k=max(12, int(getattr(bt.orthogonalizer, "preserve_top_k", 12))), cov_method="oas",
            )
        else:
            df_ortho = df_norm

        reg_weights_table = EnsembleScoringEngine.REGIME_2D_WEIGHTS
        probs_in = regime_probs if isinstance(regime_probs, dict) and regime_probs else (regime if isinstance(regime, dict) and regime else None)

        def _map_rk(rk: Any) -> str:
            r_u = str(rk).strip().upper()
            if r_u in reg_weights_table:
                return r_u
            if r_u == "RELIEF_RALLY":
                return "BULL_HIGH_VOL"
            if r_u in ("2", "BULL"):
                return "BULL_LOW_VOL"
            if r_u in ("1", "SIDEWAYS", "NORMAL"):
                return "SIDEWAYS_LOW_VOL"
            if r_u in ("0", "BEAR"):
                return "BEAR_HIGH_VOL"
            if "CRISIS" in r_u:
                return "CRISIS"
            if "BULL" in r_u:
                return "BULL_HIGH_VOL" if "HIGH_VOL" in r_u else "BULL_LOW_VOL"
            if "BEAR" in r_u:
                return "BEAR_LOW_VOL" if "LOW_VOL" in r_u else "BEAR_HIGH_VOL"
            return "SIDEWAYS_HIGH_VOL" if "HIGH_VOL" in r_u else "SIDEWAYS_LOW_VOL"

        w_vec = np.zeros(len(strat_cols), dtype=np.float64)
        p_defensive = 0.0
        p_relief = 0.0
        if probs_in:
            tot_p = 0.0
            for rk, pv in probs_in.items():
                if pv is None:
                    continue
                pf = max(0.0, float(pv))
                if pf <= 0.0 or not np.isfinite(pf):
                    continue
                tot_p += pf
                rk_u = str(rk).strip().upper()
                if rk_u == "RELIEF_RALLY":
                    p_relief += pf
                if "BEAR" in rk_u or "CRISIS" in rk_u:
                    p_defensive += pf
                rw = reg_weights_table.get(_map_rk(rk), reg_weights_table["SIDEWAYS_LOW_VOL"])
                for idx_c, s_name in enumerate(strat_names):
                    w_vec[idx_c] += pf * float(rw.get(s_name, 0.0))
            if tot_p > 1e-12:
                w_vec /= tot_p
                p_defensive /= tot_p
                p_relief /= tot_p
            else:
                probs_in = None

        if not probs_in:
            rw = reg_weights_table.get(_map_rk(regime), reg_weights_table["SIDEWAYS_LOW_VOL"])
            for idx_c, s_name in enumerate(strat_names):
                w_vec[idx_c] = float(rw.get(s_name, 0.0))
            r_u = str(regime).upper()
            p_defensive = 1.0 if ("BEAR" in r_u or "CRISIS" in r_u) else 0.0
            p_relief = 1.0 if "RELIEF_RALLY" in r_u else 0.0

        if p_relief > 0.05:
            relief_boost_set = {"short_term_reversal", "dual_correction", "range_expansion_breakout", "vcp_ml", "order_flow"}
            for idx_c, s_name in enumerate(strat_names):
                if s_name in relief_boost_set:
                    w_vec[idx_c] *= (1.0 + 0.25 * p_relief)

        h_eff = 20.0
        if target_horizon is not None or eff_horizon_weights:
            if target_horizon is not None:
                try:
                    h_eff = float(int(target_horizon))
                except (ValueError, TypeError):
                    h_eff = 20.0
            else:
                hw_items = [(float(k), max(0.0, float(v))) for k, v in (eff_horizon_weights or {}).items()]
                hw_tot = sum(v for _, v in hw_items)
                h_eff = (sum(k * v for k, v in hw_items) / hw_tot) if hw_tot > 1e-12 else 20.0

            tiers = EnsembleScoringEngine.ALPHA_HORIZON_TIERS
            fast_set = set(tiers.get("fast", []))
            med_set = set(tiers.get("medium", []))
            slow_set = set(tiers.get("slow", []))
            if h_eff < 20.0:
                short_strength = min(1.0, (20.0 - h_eff) / 15.0)
                f_mult, m_mult, s_mult = 1.0 + 0.60 * short_strength, 1.0 + 0.15 * short_strength, 1.0 - 0.35 * short_strength
            elif h_eff > 20.0:
                long_strength = min(1.0, (h_eff - 20.0) / 80.0)
                f_mult, m_mult, s_mult = max(0.05, 1.0 - 0.90 * long_strength), 1.0 + 0.15 * long_strength, 1.0 + 0.95 * long_strength
            else:
                f_mult, m_mult, s_mult = 1.0, 1.0, 1.0
            for idx_c, s_name in enumerate(strat_names):
                if s_name in fast_set:
                    w_vec[idx_c] *= f_mult
                elif s_name in slow_set:
                    w_vec[idx_c] *= s_mult
                elif s_name in med_set:
                    w_vec[idx_c] *= m_mult

        if target_horizon is None or h_eff >= 10.0:
            swing_anchors = {"mq_factor", "fcf_velocity", "valueup_catalyst", "insider_buying", "vcp_rule", "vcp_ml", "cross_asset_spillover"}
            high_ic_swing = {"supply_chain_gnn", "supply_chain", "sector_rotation", "lead_lag", "trend_efficiency", "regression", "earnings_tone_drift"}
            medium_swing = {"lstm", "inst_foreign_sector", "factor_neutralized", "index_rebalance", "rim_valuation", "accruals_quality", "iv_skew", "macro_stress_spillover", "latr_factor", "card_factor", "vol_target"}
            high_churn_noise = {"microstructure", "order_flow", "short_term_reversal", "darkpool", "range_expansion_breakout", "overnight_gap_reversal", "cross_market_micro_momentum", "vpin_toxicity", "stealth_accumulation", "sentiment", "sentiment_divergence", "surge", "short_squeeze", "gamma_squeeze", "event_driven", "dual_correction"}
            weak_swing_proxies = {"arm_factor", "sue_sur_decay", "stat_arb"}
            for idx_c, s_name in enumerate(strat_names):
                if s_name in swing_anchors:
                    w_vec[idx_c] *= 2.20
                elif s_name in high_ic_swing:
                    w_vec[idx_c] *= 1.50
                elif s_name in medium_swing:
                    w_vec[idx_c] *= 0.90
                elif s_name in high_churn_noise:
                    w_vec[idx_c] *= 0.15
                elif s_name in weak_swing_proxies:
                    w_vec[idx_c] *= 0.25

        for idx_c, s_name in enumerate(strat_names):
            if s_name in drop_set:
                w_vec[idx_c] = 0.0

        w_sum = float(np.sum(w_vec))
        if w_sum > 1e-12:
            w_vec /= w_sum
        else:
            # All strategies dropped or zero-weighted: explicit no-signal (never reassign equal weights!)
            return {}

        if weight_audit is not None:
            weight_audit[(cur_date.strftime("%Y-%m-%d"), str(regime))] = {
                name for j, name in enumerate(strat_names)
                if w_vec[j] > 1e-12 and valid_mask[:, j].any()
            }

        S_norm = np.nan_to_num(df_norm[strat_cols].to_numpy(dtype=np.float64, copy=False), nan=0.0)
        S_ortho = np.nan_to_num(df_ortho[strat_cols].to_numpy(dtype=np.float64, copy=False), nan=0.0)
        S_mat = 0.75 * S_norm + 0.25 * S_ortho
        cov_vec = valid_mask.astype(np.float64) @ w_vec
        num_vec = (S_mat * valid_mask) @ w_vec
        if score_weight_audit is not None:
            before = valid_mask * w_vec
            after = before.copy()
        # Research-only adjustment, after exclusions. A zero weight stays zero.
        if (tilts or local_scales) and not probs_in and "CRISIS" not in reg_upper:
            markets = df_factors["symbol"].map(p.market_map)
            for market in markets.dropna().unique():
                scale = (local_scales.get((cur_date.strftime("%Y-%m-%d"), market))
                         if local_scales is not None else (tilts or {}).get((cur_date.year, market, _map_rk(regime))))
                if not scale:
                    continue
                mult = np.array([scale.get(name, 1.0) for name in strat_names], dtype=float)
                if not np.all(np.isfinite(mult) & (mult >= 0.8) & (mult <= 1.2)):
                    raise ValueError("Invalid strategy adjustment")
                rows = markets.eq(market).to_numpy()
                if adj_mode == "neutral_shrink":
                    # V7 §4.3: shrink strategy score deviation from 0.5 while keeping effective weights & coverage fixed.
                    s_adj = 0.50 + mult * (S_mat[rows] - 0.50)
                    if score_weight_audit is not None:
                        after[rows] = before[rows]
                    cov_vec[rows] = valid_mask[rows] @ w_vec
                    num_vec[rows] = (s_adj * valid_mask[rows]) @ w_vec
                else:
                    weights = w_vec * mult
                    weights /= weights.sum()
                    if score_weight_audit is not None:
                        after[rows] = valid_mask[rows] * weights
                    cov_vec[rows] = valid_mask[rows] @ weights
                    num_vec[rows] = (S_mat[rows] * valid_mask[rows]) @ weights
        if score_weight_audit is not None:
            # Coefficients in the raw score, after missingness, before coverage shrinkage.
            def normalized(values):
                total = values.sum(axis=1, keepdims=True)
                data = np.divide(values, total, out=np.zeros_like(values), where=total > 1e-8)
                return pd.DataFrame(data, index=df_factors["symbol"], columns=strat_names)

            score_weight_audit[(cur_date.strftime("%Y-%m-%d"), reg_upper)] = (normalized(before), normalized(after))
        raw_alpha_vec = np.where(cov_vec > 1e-8, num_vec / np.maximum(cov_vec, 1e-8), 0.50)
        cs_mean = float(np.mean(raw_alpha_vec)) if len(raw_alpha_vec) > 0 else 0.50

        if p_defensive > 0.05:
            def_cols = [c for c in ("macro_stress_spillover_score", "latr_score", "valueup_catalyst_score", "accruals_quality_score", "rim_score") if c in df_norm.columns and COL_TO_STRATEGY_MAP.get(c, c.replace("_score", "")) not in drop_set]
            if def_cols:
                def_mat = np.nan_to_num(df_norm[def_cols].to_numpy(dtype=np.float64, copy=False), nan=0.50)
                def_signal = np.mean(def_mat, axis=1) - 0.50
                raw_alpha_vec = raw_alpha_vec + 0.06 * p_defensive * def_signal

        syms_out = df_factors["symbol"].tolist()
        scores: Dict[str, float] = {}
        for i_s, sym in enumerate(syms_out):
            a_val = float(raw_alpha_vec[i_s])
            c_val = float(cov_vec[i_s])
            if c_val < 0.60:
                a_val = compute_bayesian_coverage_shrinkage(
                    raw_alpha=a_val, active_weight_coverage=c_val,
                    prior_neutral=cs_mean, min_coverage_threshold=0.60,
                )
            scores[sym] = float(np.clip(a_val, 0.0, 1.0))
        return scores

    bt.compute_alpha_scores = custom_compute_alpha  # type: ignore[method-assign]
