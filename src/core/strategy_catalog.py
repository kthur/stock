"""
strategy_catalog.py — Single Source of Truth (SSOT) for Multi-Factor Strategy Metadata.

Centralizes canonical strategy keys, score column names, DataFrame variable conventions,
multi-horizon tier assignments (slow/medium/fast), alpha half-lives, and report specs
so pipeline execution, ensemble scoring, correlation monitoring, and OMS half-life routing
share one authoritative definition without cross-package circular dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class StrategyCatalogEntry:
    key: str
    score_col: str
    horizon_tier: str  # 'slow' | 'medium' | 'fast'
    half_life_days: float
    display_name: str
    executor_key: str = ""
    df_name: str = ""
    alt_score_cols: Tuple[str, ...] = ()
    alt_df_names: Tuple[str, ...] = ()
    correlation_score_col: str = ""
    is_core_factor: bool = True  # True for strategies 9-44 consolidated by EnsembleScoringEngine
    output_file: str = ""

    @property
    def resolved_output_file(self) -> str:
        """Canonical prediction report filename for this strategy."""
        return self.output_file or f"{self.key}_predictions.txt"


STRATEGY_CATALOG: Tuple[StrategyCatalogEntry, ...] = (
    # Core ML & Statistical / Pattern Models (1-8)
    StrategyCatalogEntry("regression", "reg_score", "slow", 20.0, "XGBoost Multi-Horizon Regression", is_core_factor=False, output_file="pipeline_result.txt"),
    StrategyCatalogEntry("surge", "surge_score", "medium", 1.0, "Surge Probability Classifier", is_core_factor=False),
    StrategyCatalogEntry("lead_lag", "lead_lag_score", "medium", 5.0, "2-Tier Cross-Border Lead-Lag", correlation_score_col="ll_score", is_core_factor=False),
    StrategyCatalogEntry("vcp_rule", "vcp_score", "medium", 10.0, "VCP Volatility Contraction Pattern", correlation_score_col="vcp_rule_score", is_core_factor=False, output_file="vcp_patterns.txt"),
    StrategyCatalogEntry("vcp_ml", "vcp_ml_score", "medium", 10.0, "VCP ML Surge Predictor", is_core_factor=False),
    StrategyCatalogEntry("lstm", "lstm_score", "medium", 10.0, "Strict Causal LSTM", is_core_factor=False),
    StrategyCatalogEntry("stat_arb", "stat_arb_score", "medium", 7.0, "Stat-Arb Cointegration", is_core_factor=False),
    StrategyCatalogEntry("sector_rotation", "sector_score", "medium", 10.0, "Sector Rotation Momentum", is_core_factor=False, output_file="sector_predictions.txt"),
    # Factor & Catalyst Alpha Engines (9-44)
    StrategyCatalogEntry("rim_valuation", "rim_score", "slow", 60.0, "RIM Valuation", df_name="rim_df", output_file="rim_predictions.txt"),
    StrategyCatalogEntry("event_driven", "event_score", "medium", 10.0, "Event-Driven Disclosure Catalyst", executor_key="event", df_name="event_df"),
    StrategyCatalogEntry("mq_factor", "mq_score", "slow", 15.0, "Momentum Quality (MQ) Factor", executor_key="mq", df_name="mq_df"),
    StrategyCatalogEntry("iv_skew", "iv_skew_score", "slow", 5.0, "Options Put/Call IV Skew", df_name="iv_skew_df"),
    StrategyCatalogEntry("order_flow", "order_flow_score", "fast", 3.0, "Order Flow Imbalance (MFI)", df_name="order_flow_df"),
    StrategyCatalogEntry("short_term_reversal", "reversal_score", "fast", 3.0, "Short-Term Mean Reversal", executor_key="reversal", df_name="reversal_df"),
    StrategyCatalogEntry("arm_factor", "arm_score", "slow", 20.0, "Analyst Revision Momentum (ARM)", executor_key="arm", df_name="arm_df"),
    StrategyCatalogEntry("card_factor", "card_score", "slow", 20.0, "Cross-Asset Regime Divergence (CARD)", executor_key="card", df_name="card_df"),
    StrategyCatalogEntry("latr_factor", "latr_score", "slow", 20.0, "Liquidity-Adjusted Tail Risk (LATR)", executor_key="latr", df_name="latr_df"),
    StrategyCatalogEntry("inst_foreign_sector", "inst_foreign_sector_score", "medium", 20.0, "Inst & Foreign Accumulation", df_name="inst_foreign_sector_df"),
    StrategyCatalogEntry("supply_chain", "supply_chain_score", "medium", 20.0, "Supply Chain Lead-Lag Momentum", df_name="supply_chain_df"),
    StrategyCatalogEntry("sentiment", "sentiment_score", "medium", 10.0, "NLP & FinBERT Sentiment Catalyst", df_name="sentiment_df"),
    StrategyCatalogEntry("factor_neutralized", "factor_neutralized_score", "slow", 20.0, "Multi-Factor Style Neutralized", df_name="factor_neutralized_df", alt_score_cols=("neutralized_score",)),
    StrategyCatalogEntry("vol_target", "vol_target_score", "slow", 20.0, "Dynamic Volatility Targeting", df_name="vol_target_df"),
    StrategyCatalogEntry("microstructure", "microstructure_score", "fast", 0.5, "Order Book Microstructure Imbalance", df_name="microstructure_df"),
    StrategyCatalogEntry("accruals_quality", "accruals_quality_score", "slow", 30.0, "Accruals Quality Anomaly", df_name="accruals_quality_df"),
    StrategyCatalogEntry("short_squeeze", "short_squeeze_score", "medium", 15.0, "Short Interest & Squeeze Catalyst", df_name="short_squeeze_df"),
    StrategyCatalogEntry("valueup_catalyst", "valueup_catalyst_score", "slow", 45.0, "Value-Up & Shareholder Yield", df_name="valueup_catalyst_df"),
    StrategyCatalogEntry("trend_efficiency", "trend_efficiency_score", "medium", 15.0, "Kaufman Trend Efficiency", df_name="trend_efficiency_df"),
    StrategyCatalogEntry("gamma_squeeze", "gamma_squeeze_score", "medium", 2.0, "Options Gamma Squeeze", df_name="gamma_squeeze_df"),
    StrategyCatalogEntry("insider_buying", "insider_buying_score", "medium", 30.0, "Insider Buying Catalyst", df_name="insider_buying_df"),
    StrategyCatalogEntry("darkpool", "darkpool_score", "fast", 1.0, "HFT Order Flow & Dark Pool", df_name="darkpool_df"),
    StrategyCatalogEntry("earnings_tone_drift", "earnings_tone_drift_score", "slow", 30.0, "Earnings Tone Drift NLP", df_name="earnings_tone_drift_df"),
    StrategyCatalogEntry("cross_asset_spillover", "cross_asset_spillover_score", "medium", 5.0, "Cross-Asset Spillover Momentum", df_name="cross_asset_spillover_df", alt_score_cols=("cross_asset_score",)),
    StrategyCatalogEntry("supply_chain_gnn", "supply_chain_gnn_score", "medium", 10.0, "Supply Chain GNN & Sector Flow", df_name="supply_chain_gnn_df"),
    StrategyCatalogEntry("range_expansion_breakout", "range_expansion_score", "fast", 2.0, "Range Expansion Breakout", df_name="range_expansion_df", alt_score_cols=("range_expansion_breakout_score", "breakout_score"), alt_df_names=("range_expansion_breakout_df",), output_file="range_expansion_predictions.txt"),
    StrategyCatalogEntry("dual_correction", "dual_correction_score", "medium", 5.0, "Dual Correction", df_name="dual_correction_df", alt_score_cols=("correction_score",)),
    StrategyCatalogEntry("index_rebalance", "index_rebalance_score", "medium", 20.0, "Index Rebalance", df_name="index_rebalance_df", alt_score_cols=("rebalance_score",)),
    StrategyCatalogEntry("overnight_gap_reversal", "overnight_gap_score", "fast", 1.0, "Overnight Gap Reversal", df_name="overnight_gap_df", alt_score_cols=("gap_score",), alt_df_names=("overnight_gap_reversal_df",), output_file="overnight_gap_predictions.txt"),
    StrategyCatalogEntry("cross_market_micro_momentum", "cross_market_micro_mom_score", "fast", 1.0, "Cross-Market Micro Momentum", df_name="cross_market_micro_momentum_df", alt_score_cols=("micro_mom_score",), alt_df_names=("cross_market_micro_mom_df",)),
    StrategyCatalogEntry("stealth_accumulation", "stealth_accumulation_score", "medium", 5.0, "Institutional Stealth Accumulation", df_name="stealth_accumulation_df", alt_df_names=("stealth_accumulation_df",)),
    StrategyCatalogEntry("vpin_toxicity", "vpin_toxicity_score", "fast", 1.0, "Order Flow Toxicity (VPIN)", df_name="vpin_toxicity_df", alt_df_names=("vpin_toxicity_df",)),
    StrategyCatalogEntry("macro_stress_spillover", "macro_stress_spillover_score", "fast", 3.0, "Macro-Financial Stress Spillover", df_name="macro_stress_spillover_df", alt_df_names=("macro_stress_spillover_df",)),
    StrategyCatalogEntry("sue_sur_decay", "sue_sur_decay_score", "slow", 20.0, "SUE/SUR Multi-Quarter Memory Decay", df_name="sue_sur_decay_df", alt_df_names=("sue_sur_decay_df",)),
    StrategyCatalogEntry("sentiment_divergence", "sentiment_divergence_score", "medium", 5.0, "Retail vs Inst Sentiment Divergence", df_name="sentiment_divergence_df", alt_df_names=("sentiment_divergence_df",)),
    StrategyCatalogEntry("fcf_velocity", "fcf_velocity_score", "slow", 30.0, "FCF Yield Velocity & Acceleration", df_name="fcf_velocity_df", alt_df_names=("fcf_velocity_df",)),
)


def get_strategy_score_columns(*, correlation_aliases: bool = False) -> Dict[str, str]:
    """Return canonical mapping from strategy key to score column name."""
    mapping: Dict[str, str] = {}
    for entry in STRATEGY_CATALOG:
        col = entry.correlation_score_col if (correlation_aliases and entry.correlation_score_col) else entry.score_col
        mapping[entry.key] = col
    return mapping


def get_factor_consolidation_specs() -> List[Tuple[str, str, str, List[str], List[str]]]:
    """Return consolidation specs for factor strategies (strategies 9-44)."""
    specs: List[Tuple[str, str, str, List[str], List[str]]] = []
    for entry in STRATEGY_CATALOG:
        if not entry.is_core_factor:
            continue
        candidate_cols = [entry.score_col, *entry.alt_score_cols]
        specs.append((entry.key, entry.df_name, entry.score_col, candidate_cols, list(entry.alt_df_names)))
    return specs


def get_alpha_horizon_tiers() -> Dict[str, List[str]]:
    """Return 3-tier ('slow', 'medium', 'fast') strategy grouping."""
    tiers: Dict[str, List[str]] = {"slow": [], "medium": [], "fast": []}
    for entry in STRATEGY_CATALOG:
        tiers[entry.horizon_tier].append(entry.key)
    return tiers


def get_strategy_alpha_half_lives() -> Dict[str, float]:
    """Return expected alpha half-lives (in days) for OMS execution pacing."""
    half_lives = {entry.key: entry.half_life_days for entry in STRATEGY_CATALOG}
    # Legacy aliases supported by historical order plans
    half_lives["dual_correction_regime"] = half_lives["dual_correction"]
    half_lives["index_rebalance_structural_flow"] = half_lives["index_rebalance"]
    half_lives["overnight_gap"] = half_lives["overnight_gap_reversal"]
    return half_lives


STRATEGY_ALPHA_HALF_LIVES: Dict[str, float] = {
    "microstructure": 0.5,
    "hft": 0.5,
    "darkpool": 0.5,
    "darkpool_hft": 0.5,
    "short_term_reversal": 1.5,
    "order_flow": 2.0,
    "gamma_squeeze": 2.0,
    "iv_skew": 2.5,
    "lead_lag": 5.0,
    "event_driven": 5.0,
    "surge": 5.0,
    "supply_chain": 7.0,
    "vcp_ml": 8.0,
    "vcp_pattern": 8.0,
    "vcp_rule": 8.0,
    "stat_arb": 10.0,
    "sector_rotation": 10.0,
    "sentiment": 10.0,
    "card_factor": 12.0,
    "arm_factor": 15.0,
    "short_squeeze": 15.0,
    "insider_buying": 15.0,
    "inst_foreign_sector": 20.0,
    "index_rebalance": 15.0,
    "regression": 20.0,
    "lstm": 20.0,
    "mq_factor": 20.0,
    "factor_neutralized": 25.0,
    "latr_factor": 30.0,
    "trend_efficiency": 30.0,
    "vol_target": 30.0,
    "rim_valuation": 45.0,
    "accruals_quality": 45.0,
    "value_up": 60.0,
    "valueup_catalyst": 60.0,
    "tone_drift": 60.0,
    "earnings_tone_drift": 60.0,
    "cross_asset_spillover": 5.0,
    "cross_asset": 5.0,
    "supply_chain_gnn": 7.0,
    "range_expansion_breakout": 1.5,
    "range_expansion": 1.5,
    "intraday_breakout": 1.5,
    "dual_correction": 4.0,
    "overnight_gap_reversal": 0.5,
    "overnight_gap": 0.5,
}

REGIME_PI_STATIONARY: Dict[str, float] = {
    "BULL_LOW_VOL": 0.20,
    "BULL_HIGH_VOL": 0.15,
    "SIDEWAYS_LOW_VOL": 0.25,
    "SIDEWAYS_HIGH_VOL": 0.15,
    "BEAR_LOW_VOL": 0.12,
    "BEAR_HIGH_VOL": 0.08,
    "CRISIS": 0.05,
}

STRATEGY_ALPHA_ELASTICITY_CLASSES: Dict[str, float] = {
    "order_flow": 1.30, "microstructure": 1.30, "darkpool": 1.30, "darkpool_hft": 1.30,
    "overnight_gap": 1.30, "overnight_gap_reversal": 1.30, "stat_arb": 1.30, "iv_skew": 1.30,
    "surge": 1.30, "gamma_squeeze": 1.30, "short_term_reversal": 1.30, "hft": 1.30,
    "vcp_ml": 1.00, "vcp_rule": 1.00, "vcp": 1.00, "vcp_patterns": 1.00,
    "trend_efficiency": 1.00, "sector_rotation": 1.00, "sector": 1.00,
    "range_expansion": 1.00, "range_expansion_breakout": 1.00, "mq_factor": 1.00,
    "short_squeeze": 1.00, "lead_lag": 1.00, "supply_chain": 1.00,
    "event_driven": 0.75, "event": 0.75, "sentiment": 0.75, "dual_correction": 0.75,
    "index_rebalance": 0.75, "index_rebalance_structural_flow": 0.75,
    "insider_buying": 0.75, "earnings_tone_drift": 0.75, "tone_drift": 0.75,
    "card_factor": 0.75, "latr_factor": 0.75, "cross_asset_spillover": 0.75,
    "supply_chain_gnn": 0.75, "inst_foreign_sector": 0.75,
    "rim_valuation": 0.40, "rim": 0.40, "valueup_catalyst": 0.40, "value_up": 0.40,
    "accruals_quality": 0.40, "arm_factor": 0.40, "factor_neutralized": 0.40,
    "vol_target": 0.40, "regression": 0.40, "lstm": 0.40,
}

TREND_STRATEGY_NAMES: List[str] = [
    "regression", "surge", "vcp_rule", "vcp_ml", "lstm",
    "range_expansion_breakout", "supply_chain_gnn", "mq_factor",
    "trend_efficiency", "supply_chain", "lead_lag",
]

REVERSAL_STRATEGY_NAMES: List[str] = [
    "short_term_reversal", "stat_arb", "iv_skew", "microstructure",
    "card_factor", "latr_factor",
]


def compute_single_regime_alpha_half_lives(
    regime: object = "SIDEWAYS_LOW_VOL",
    *,
    base_half_lives: Optional[Dict[str, float]] = None,
    trend_strategies: Optional[List[str]] = None,
) -> Dict[str, float]:
    """Compute deterministic regime-scaled half-lives for a single discrete regime."""
    import math

    reg_str = str(regime).upper()
    if "CRISIS" in reg_str:
        kappa_regime = 0.30
    elif "BEAR_HIGH_VOL" in reg_str or ("BEAR" in reg_str and "HIGH_VOL" in reg_str):
        kappa_regime = 0.50
    elif "SIDEWAYS_HIGH_VOL" in reg_str:
        kappa_regime = 0.70
    elif "BULL_HIGH_VOL" in reg_str:
        kappa_regime = 0.75
    elif "BEAR_LOW_VOL" in reg_str or "BEAR" in reg_str:
        kappa_regime = 0.85
    elif "BULL_LOW_VOL" in reg_str or "BULL" in reg_str:
        kappa_regime = 1.30
    else:
        kappa_regime = 1.00

    fast_strats = {
        "microstructure", "hft", "darkpool", "darkpool_hft",
        "short_term_reversal", "order_flow", "range_expansion_breakout",
        "range_expansion", "intraday_breakout", "overnight_gap_reversal", "overnight_gap",
    }
    slow_strats = {
        "rim_valuation", "accruals_quality", "value_up", "valueup_catalyst",
        "tone_drift", "earnings_tone_drift", "latr_factor", "mq_factor",
        "vol_target", "factor_neutralized", "arm_factor", "regression",
    }

    half_life_map = base_half_lives if base_half_lives is not None else STRATEGY_ALPHA_HALF_LIVES
    trend_set = set(trend_strategies if trend_strategies is not None else TREND_STRATEGY_NAMES)
    adaptive_half_lives: Dict[str, float] = {}
    for strat, base_tau in half_life_map.items():
        if strat in fast_strats:
            kappa_tier = min(1.0, float(kappa_regime ** 1.2))
        elif strat in slow_strats:
            kappa_tier = max(0.60, float(math.sqrt(kappa_regime)))
        else:
            kappa_tier = 1.00
        tau_scaled = float(base_tau * kappa_regime * kappa_tier)
        if strat in trend_set:
            if "SIDEWAYS" in reg_str:
                tau_scaled *= 0.50
            elif "BULL" in reg_str:
                tau_scaled *= 1.35
        adaptive_half_lives[strat] = max(0.10, round(tau_scaled, 2))
    return adaptive_half_lives


def get_regime_adaptive_alpha_half_lives(
    regime: object = "SIDEWAYS_LOW_VOL",
    regime_probs: Optional[Dict[str, float]] = None,
    prev_regime_probs: Optional[Dict[str, float]] = None,
    transition_matrix: object = None,
    version: int = 6,
    *,
    base_half_lives: Optional[Dict[str, float]] = None,
    trend_strategies: Optional[List[str]] = None,
    pi_stationary: Optional[Dict[str, float]] = None,
    elasticity_classes: Optional[Dict[str, float]] = None,
    **kwargs: object,
) -> Dict[str, float]:
    """Compute discrete or probabilistic regime-adaptive strategy alpha half-lives."""
    import math

    probs_dict: Optional[Dict[str, float]] = None
    if isinstance(regime, dict):
        probs_dict = regime
    elif regime_probs is not None and isinstance(regime_probs, dict):
        probs_dict = regime_probs

    if probs_dict is not None and len(probs_dict) > 0:
        cleaned_probs = {str(k): max(0.0, float(v)) for k, v in probs_dict.items() if float(v) > 0.0}
        tot_p = sum(cleaned_probs.values())
        pi_norm = {k: v / tot_p for k, v in cleaned_probs.items()} if tot_p > 0 else {"SIDEWAYS_LOW_VOL": 1.0}

        expected_tau: Dict[str, float] = {}
        for reg_k, p_val in pi_norm.items():
            tau_m = compute_single_regime_alpha_half_lives(
                reg_k, base_half_lives=base_half_lives, trend_strategies=trend_strategies
            )
            for strat, val in tau_m.items():
                expected_tau[strat] = expected_tau.get(strat, 0.0) + p_val * val

        shannon_h = -float(sum(p * math.log(p + 1e-12) for p in pi_norm.values()))
        max_h = float(math.log(max(2.0, float(len(pi_norm)), 7.0)))
        h_norm = max(0.0, min(1.0, shannon_h / max(1e-4, max_h)))
        phi_entropy = float(math.exp(-0.35 * (h_norm ** 2)))

        phi_jump = 1.0
        if prev_regime_probs is not None and isinstance(prev_regime_probs, dict) and len(prev_regime_probs) > 0:
            prev_tot = sum(max(0.0, float(v)) for v in prev_regime_probs.values())
            if prev_tot > 0:
                prev_pi = {str(k): max(0.0, float(v)) / prev_tot for k, v in prev_regime_probs.items()}
                all_states = set(pi_norm.keys()) | set(prev_pi.keys())
                d_tv = 0.5 * sum(abs(pi_norm.get(s, 0.0) - prev_pi.get(s, 0.0)) for s in all_states)
                phi_jump = float(math.exp(-0.50 * max(0.0, d_tv - 0.25)))

        if int(version) <= 5:
            base_damping = max(1e-4, min(1.0, phi_entropy * phi_jump))
            return {strat: max(0.10, round(float(val * base_damping), 2)) for strat, val in expected_tau.items()}

        pi_stat = pi_stationary if pi_stationary is not None else REGIME_PI_STATIONARY
        d_kl = 0.0
        for reg_k, p_val in pi_norm.items():
            if p_val > 0.0:
                p_inf = pi_stat.get(reg_k, 0.05)
                d_kl += p_val * math.log((p_val + 1e-12) / (p_inf + 1e-12))

        high_vol_states = {"CRISIS", "BEAR_HIGH_VOL", "SIDEWAYS_HIGH_VOL", "BULL_HIGH_VOL"}
        curr_high_vol = sum(prob for state, prob in pi_norm.items() if str(state).upper() in high_vol_states)
        stat_high_vol = sum(pi_stat.get(s, 0.0) for s in high_vol_states)
        s_vol = float(curr_high_vol - stat_high_vol)

        if int(version) >= 9:
            hurst = float(kwargs.get("hurst_exponent", kwargs.get("hurst", 0.50)))
            h_scale = float(max(1e-4, 2.0 * hurst) ** 0.65)
            kappa_markov = max(0.18, min(0.50, 0.22 * (1.0 + 0.70 * max(0.0, s_vol)) * h_scale))
            phi_kl = float(math.exp(-kappa_markov * max(0.0, d_kl)))
        elif int(version) >= 8:
            hurst = float(kwargs.get("hurst_exponent", kwargs.get("hurst", 0.50)))
            h_scale = float(max(1e-4, 2.0 * hurst) ** 0.5)
            kappa_markov = max(0.20, min(0.55, 0.25 * (1.0 + 0.80 * max(0.0, s_vol)) * h_scale))
            phi_kl = float(math.exp(-kappa_markov * max(0.0, d_kl)))
        elif int(version) >= 7:
            kappa_markov = max(0.25, min(0.45, 0.25 * (1.0 + 0.80 * max(0.0, s_vol))))
            phi_kl = float(math.exp(-kappa_markov * max(0.0, d_kl)))
        else:
            phi_kl = float(math.exp(-0.25 * max(0.0, d_kl)))

        base_damping = max(1e-4, min(1.0, phi_entropy * phi_jump * phi_kl))
        elast_map = elasticity_classes if elasticity_classes is not None else STRATEGY_ALPHA_ELASTICITY_CLASSES
        return {
            strat: max(0.10, round(float(val * (base_damping ** elast_map.get(strat, 1.00))), 2))
            for strat, val in expected_tau.items()
        }

    reg_param = regime if isinstance(regime, (int, str)) else str(regime)
    return compute_single_regime_alpha_half_lives(
        reg_param, base_half_lives=base_half_lives, trend_strategies=trend_strategies
    )


__all__ = [
    "StrategyCatalogEntry",
    "STRATEGY_CATALOG",
    "get_strategy_score_columns",
    "get_factor_consolidation_specs",
    "get_alpha_horizon_tiers",
    "get_strategy_alpha_half_lives",
    "STRATEGY_ALPHA_HALF_LIVES",
    "REGIME_PI_STATIONARY",
    "STRATEGY_ALPHA_ELASTICITY_CLASSES",
    "TREND_STRATEGY_NAMES",
    "REVERSAL_STRATEGY_NAMES",
    "compute_single_regime_alpha_half_lives",
    "get_regime_adaptive_alpha_half_lives",
]
