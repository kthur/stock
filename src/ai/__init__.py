"""
AI & Quantitative Modeling Layer — ML Models, Factor Engines, Sentiment & Ensemble Scoring.

Uses PEP 562 lazy exports so lightweight consumers do not eagerly pull in heavy submodules.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.ai.diffusion_denoiser_engine import (
        DiffusionDenoiserConfig,
        DiffusionDenoiserEngine,
        DiffusionDenoiserOutput,
        SdeType,
        TimeDecomposition,
    )
    from src.ai.diffusion_volatility_surface_forecaster import (
        DiffusionVolatilityConfig,
        DiffusionVolatilityEngine,
        DiffusionVolatilitySurfaceForecaster,
        SDEType,
        ScoreDiffusionVolatilityForecaster,
        VolatilitySurfaceOutput,
    )
    from src.ai.ensemble_scorer import EnsembleScoringEngine
    from src.ai.ensemble_weight_registry import (
        CANONICAL_37_STRATEGIES,
        DEFAULT_WEIGHT_REGISTRY,
        EnsembleWeightRegistry,
        MarketRegimeType,
        StrategyCategory,
        StrategyWeightProfile,
    )
    from src.ai.factor_orthogonalizer import FactorOrthogonalizerEngine
    from src.ai.factor_suppression import FactorSuppressionEngine
    from src.ai.hawkes_cross_excitation_alpha_engine import (
        FlowDirection,
        HawkesAlphaOutput,
        HawkesConfig,
        HawkesCrossExcitationAlphaEngine,
        HawkesCrossExcitationEngine,
        HawkesQueueImbalanceEngine,
        MarketNode,
    )
    from src.ai.hawkes_microstructure_engine import (
        HawkesChannel,
        HawkesFitResult,
        HawkesIntensitySnapshot,
        HawkesMicrostructureEngine,
        HawkesParameters4D,
        MicrostructureEvent,
    )
    from src.ai.llm_earnings_agent import LLMEarningsAgent
    from src.ai.llm_integration import (
        InvestmentOpinion,
        LLMEngine,
        SentimentType,
    )
    from src.ai.lob_transformer_engine import (
        HorizonPrediction,
        LOBAttentionHeatmap,
        LOBTransformerConfig,
        LOBTransformerEngine,
        LOBTransformerOutput,
        PriceDirection,
    )
    from src.ai.macro_factor_timing import (
        DynamicMacroFactorTimingEngine,
        MacroConditioningEngine,
        MacroFactorTimingEngine,
        Phase106MacroFactorTimingEngine,
        modulate_macro_factor_weights,
    )
    from src.ai.marl_liquidity_harvester import (
        AdaptiveLiquidityHarvester,
        AgentAction,
        AgentObservation,
        AgentRole,
        DecPOMDPLiquidityEngine,
        HarvesterQuoteResult,
        InternalNettingResult,
        MARLHarvesterConfig,
        MARLHarvestingOutput,
        MARLLiquidityConfig,
        MARLLiquidityHarvester,
        MultiAgentReinforcementLearningHarvester,
        NettingResult,
        QuoteAction,
        QuoteSide,
        ToxicityLevel,
    )
    from src.ai.mfdfa_singularity_alpha_engine import (
        FractalRegime,
        FragilityAlertLevel,
        LongMemoryAlphaVector,
        MFDFAConfig,
        MFDFASingularityAlphaEngine,
        SingularitySpectrumResult,
    )
    from src.ai.microprice_drift_forecaster import (
        DriftProjection,
        MicropriceDriftConfig,
        MicropriceDriftForecaster,
        MicropriceForecasterOutput,
    )
    from src.ai.modular_ensemble_decoupler import (
        DecoupledEnsembleOutput,
        ModularEnsembleDecoupler,
    )
    from src.ai.neural_sde_volatility_forecaster import (
        JumpProcessType,
        NeuralSDEConfig,
        NeuralSDEVolatilityForecaster,
        VolatilitySurface,
    )
    from src.ai.path_signature_alpha_engine import (
        ContinuousRoughPathSignatureForecaster,
        LevyAreaResult,
        PathSignatureAlphaEngine,
        PathSignatureConfig,
        PathSignatureOutput,
        RoughFragilityLevel,
        RoughHurstResult,
        RoughPathSignatureAlphaEngine,
        RoughVolatilityRegime,
        SignatureResult,
    )
    from src.ai.pino_fluid_price_discovery import (
        FluidRegime,
        PINOFluidConfig,
        PINOFluidForecastResult,
        PINOFluidPriceDiscoveryEngine,
        PINONetworkNumPy,
        SpectralConv1dNumPy,
        SpectralConv2dNumPy,
    )
    from src.ai.prediction_model import OnDevicePredictionModel
    from src.ai.score_normalizer import CrossSectionalScoreNormalizer
    from src.ai.sentiment import SentimentAnalyzer
    from src.ai.temporal_gat_lead_lag_forecaster import (
        TemporalGATConfig,
        TemporalGATLeadLagForecaster,
    )
    from src.ai.vectorized_score_normalizer import VectorizedScoreNormalizer

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    'AdaptiveLiquidityHarvester': ('src.ai.marl_liquidity_harvester', 'AdaptiveLiquidityHarvester'),
    'AgentAction': ('src.ai.marl_liquidity_harvester', 'AgentAction'),
    'AgentObservation': ('src.ai.marl_liquidity_harvester', 'AgentObservation'),
    'AgentRole': ('src.ai.marl_liquidity_harvester', 'AgentRole'),
    'CANONICAL_37_STRATEGIES': ('src.ai.ensemble_weight_registry', 'CANONICAL_37_STRATEGIES'),
    'ContinuousRoughPathSignatureForecaster': ('src.ai.path_signature_alpha_engine', 'ContinuousRoughPathSignatureForecaster'),
    'CrossSectionalScoreNormalizer': ('src.ai.score_normalizer', 'CrossSectionalScoreNormalizer'),
    'DEFAULT_WEIGHT_REGISTRY': ('src.ai.ensemble_weight_registry', 'DEFAULT_WEIGHT_REGISTRY'),
    'DecPOMDPLiquidityEngine': ('src.ai.marl_liquidity_harvester', 'DecPOMDPLiquidityEngine'),
    'DecoupledEnsembleOutput': ('src.ai.modular_ensemble_decoupler', 'DecoupledEnsembleOutput'),
    'DiffusionDenoiserConfig': ('src.ai.diffusion_denoiser_engine', 'DiffusionDenoiserConfig'),
    'DiffusionDenoiserEngine': ('src.ai.diffusion_denoiser_engine', 'DiffusionDenoiserEngine'),
    'DiffusionDenoiserOutput': ('src.ai.diffusion_denoiser_engine', 'DiffusionDenoiserOutput'),
    'DiffusionVolatilityConfig': ('src.ai.diffusion_volatility_surface_forecaster', 'DiffusionVolatilityConfig'),
    'DiffusionVolatilityEngine': ('src.ai.diffusion_volatility_surface_forecaster', 'DiffusionVolatilityEngine'),
    'DiffusionVolatilitySurfaceForecaster': ('src.ai.diffusion_volatility_surface_forecaster', 'DiffusionVolatilitySurfaceForecaster'),
    'DriftProjection': ('src.ai.microprice_drift_forecaster', 'DriftProjection'),
    'DynamicMacroFactorTimingEngine': ('src.ai.macro_factor_timing', 'DynamicMacroFactorTimingEngine'),
    'EnsembleScoringEngine': ('src.ai.ensemble_scorer', 'EnsembleScoringEngine'),
    'EnsembleWeightRegistry': ('src.ai.ensemble_weight_registry', 'EnsembleWeightRegistry'),
    'FactorOrthogonalizerEngine': ('src.ai.factor_orthogonalizer', 'FactorOrthogonalizerEngine'),
    'FactorSuppressionEngine': ('src.ai.factor_suppression', 'FactorSuppressionEngine'),
    'FlowDirection': ('src.ai.hawkes_cross_excitation_alpha_engine', 'FlowDirection'),
    'FluidRegime': ('src.ai.pino_fluid_price_discovery', 'FluidRegime'),
    'FractalRegime': ('src.ai.mfdfa_singularity_alpha_engine', 'FractalRegime'),
    'FragilityAlertLevel': ('src.ai.mfdfa_singularity_alpha_engine', 'FragilityAlertLevel'),
    'HarvesterQuoteResult': ('src.ai.marl_liquidity_harvester', 'HarvesterQuoteResult'),
    'HawkesAlphaOutput': ('src.ai.hawkes_cross_excitation_alpha_engine', 'HawkesAlphaOutput'),
    'HawkesChannel': ('src.ai.hawkes_microstructure_engine', 'HawkesChannel'),
    'HawkesConfig': ('src.ai.hawkes_cross_excitation_alpha_engine', 'HawkesConfig'),
    'HawkesCrossExcitationAlphaEngine': ('src.ai.hawkes_cross_excitation_alpha_engine', 'HawkesCrossExcitationAlphaEngine'),
    'HawkesCrossExcitationEngine': ('src.ai.hawkes_cross_excitation_alpha_engine', 'HawkesCrossExcitationEngine'),
    'HawkesFitResult': ('src.ai.hawkes_microstructure_engine', 'HawkesFitResult'),
    'HawkesIntensitySnapshot': ('src.ai.hawkes_microstructure_engine', 'HawkesIntensitySnapshot'),
    'HawkesMicrostructureEngine': ('src.ai.hawkes_microstructure_engine', 'HawkesMicrostructureEngine'),
    'HawkesParameters4D': ('src.ai.hawkes_microstructure_engine', 'HawkesParameters4D'),
    'HawkesQueueImbalanceEngine': ('src.ai.hawkes_cross_excitation_alpha_engine', 'HawkesQueueImbalanceEngine'),
    'HorizonPrediction': ('src.ai.lob_transformer_engine', 'HorizonPrediction'),
    'InternalNettingResult': ('src.ai.marl_liquidity_harvester', 'InternalNettingResult'),
    'InvestmentOpinion': ('src.ai.llm_integration', 'InvestmentOpinion'),
    'JumpProcessType': ('src.ai.neural_sde_volatility_forecaster', 'JumpProcessType'),
    'LLMEarningsAgent': ('src.ai.llm_earnings_agent', 'LLMEarningsAgent'),
    'LLMEngine': ('src.ai.llm_integration', 'LLMEngine'),
    'LOBAttentionHeatmap': ('src.ai.lob_transformer_engine', 'LOBAttentionHeatmap'),
    'LOBTransformerConfig': ('src.ai.lob_transformer_engine', 'LOBTransformerConfig'),
    'LOBTransformerEngine': ('src.ai.lob_transformer_engine', 'LOBTransformerEngine'),
    'LOBTransformerOutput': ('src.ai.lob_transformer_engine', 'LOBTransformerOutput'),
    'LevyAreaResult': ('src.ai.path_signature_alpha_engine', 'LevyAreaResult'),
    'LongMemoryAlphaVector': ('src.ai.mfdfa_singularity_alpha_engine', 'LongMemoryAlphaVector'),
    'MARLHarvesterConfig': ('src.ai.marl_liquidity_harvester', 'MARLHarvesterConfig'),
    'MARLHarvestingOutput': ('src.ai.marl_liquidity_harvester', 'MARLHarvestingOutput'),
    'MARLLiquidityConfig': ('src.ai.marl_liquidity_harvester', 'MARLLiquidityConfig'),
    'MARLLiquidityHarvester': ('src.ai.marl_liquidity_harvester', 'MARLLiquidityHarvester'),
    'MFDFAConfig': ('src.ai.mfdfa_singularity_alpha_engine', 'MFDFAConfig'),
    'MFDFASingularityAlphaEngine': ('src.ai.mfdfa_singularity_alpha_engine', 'MFDFASingularityAlphaEngine'),
    'MacroConditioningEngine': ('src.ai.macro_factor_timing', 'MacroConditioningEngine'),
    'MacroFactorTimingEngine': ('src.ai.macro_factor_timing', 'MacroFactorTimingEngine'),
    'MarketNode': ('src.ai.hawkes_cross_excitation_alpha_engine', 'MarketNode'),
    'MarketRegimeType': ('src.ai.ensemble_weight_registry', 'MarketRegimeType'),
    'MicropriceDriftConfig': ('src.ai.microprice_drift_forecaster', 'MicropriceDriftConfig'),
    'MicropriceDriftForecaster': ('src.ai.microprice_drift_forecaster', 'MicropriceDriftForecaster'),
    'MicropriceForecasterOutput': ('src.ai.microprice_drift_forecaster', 'MicropriceForecasterOutput'),
    'MicrostructureEvent': ('src.ai.hawkes_microstructure_engine', 'MicrostructureEvent'),
    'ModularEnsembleDecoupler': ('src.ai.modular_ensemble_decoupler', 'ModularEnsembleDecoupler'),
    'MultiAgentReinforcementLearningHarvester': ('src.ai.marl_liquidity_harvester', 'MultiAgentReinforcementLearningHarvester'),
    'NettingResult': ('src.ai.marl_liquidity_harvester', 'NettingResult'),
    'NeuralSDEConfig': ('src.ai.neural_sde_volatility_forecaster', 'NeuralSDEConfig'),
    'NeuralSDEVolatilityForecaster': ('src.ai.neural_sde_volatility_forecaster', 'NeuralSDEVolatilityForecaster'),
    'OnDevicePredictionModel': ('src.ai.prediction_model', 'OnDevicePredictionModel'),
    'PINOFluidConfig': ('src.ai.pino_fluid_price_discovery', 'PINOFluidConfig'),
    'PINOFluidForecastResult': ('src.ai.pino_fluid_price_discovery', 'PINOFluidForecastResult'),
    'PINOFluidPriceDiscoveryEngine': ('src.ai.pino_fluid_price_discovery', 'PINOFluidPriceDiscoveryEngine'),
    'PINONetworkNumPy': ('src.ai.pino_fluid_price_discovery', 'PINONetworkNumPy'),
    'PathSignatureAlphaEngine': ('src.ai.path_signature_alpha_engine', 'PathSignatureAlphaEngine'),
    'PathSignatureConfig': ('src.ai.path_signature_alpha_engine', 'PathSignatureConfig'),
    'PathSignatureOutput': ('src.ai.path_signature_alpha_engine', 'PathSignatureOutput'),
    'Phase106MacroFactorTimingEngine': ('src.ai.macro_factor_timing', 'Phase106MacroFactorTimingEngine'),
    'PriceDirection': ('src.ai.lob_transformer_engine', 'PriceDirection'),
    'QuoteAction': ('src.ai.marl_liquidity_harvester', 'QuoteAction'),
    'QuoteSide': ('src.ai.marl_liquidity_harvester', 'QuoteSide'),
    'RoughFragilityLevel': ('src.ai.path_signature_alpha_engine', 'RoughFragilityLevel'),
    'RoughHurstResult': ('src.ai.path_signature_alpha_engine', 'RoughHurstResult'),
    'RoughPathSignatureAlphaEngine': ('src.ai.path_signature_alpha_engine', 'RoughPathSignatureAlphaEngine'),
    'RoughVolatilityRegime': ('src.ai.path_signature_alpha_engine', 'RoughVolatilityRegime'),
    'SDEType': ('src.ai.diffusion_volatility_surface_forecaster', 'SDEType'),
    'ScoreDiffusionVolatilityForecaster': ('src.ai.diffusion_volatility_surface_forecaster', 'ScoreDiffusionVolatilityForecaster'),
    'SdeType': ('src.ai.diffusion_denoiser_engine', 'SdeType'),
    'SentimentAnalyzer': ('src.ai.sentiment', 'SentimentAnalyzer'),
    'SentimentType': ('src.ai.llm_integration', 'SentimentType'),
    'SignatureResult': ('src.ai.path_signature_alpha_engine', 'SignatureResult'),
    'SingularitySpectrumResult': ('src.ai.mfdfa_singularity_alpha_engine', 'SingularitySpectrumResult'),
    'SpectralConv1dNumPy': ('src.ai.pino_fluid_price_discovery', 'SpectralConv1dNumPy'),
    'SpectralConv2dNumPy': ('src.ai.pino_fluid_price_discovery', 'SpectralConv2dNumPy'),
    'StrategyCategory': ('src.ai.ensemble_weight_registry', 'StrategyCategory'),
    'StrategyWeightProfile': ('src.ai.ensemble_weight_registry', 'StrategyWeightProfile'),
    'TemporalGATConfig': ('src.ai.temporal_gat_lead_lag_forecaster', 'TemporalGATConfig'),
    'TemporalGATLeadLagForecaster': ('src.ai.temporal_gat_lead_lag_forecaster', 'TemporalGATLeadLagForecaster'),
    'TimeDecomposition': ('src.ai.diffusion_denoiser_engine', 'TimeDecomposition'),
    'ToxicityLevel': ('src.ai.marl_liquidity_harvester', 'ToxicityLevel'),
    'VectorizedScoreNormalizer': ('src.ai.vectorized_score_normalizer', 'VectorizedScoreNormalizer'),
    'VolatilitySurface': ('src.ai.neural_sde_volatility_forecaster', 'VolatilitySurface'),
    'VolatilitySurfaceOutput': ('src.ai.diffusion_volatility_surface_forecaster', 'VolatilitySurfaceOutput'),
    'modulate_macro_factor_weights': ('src.ai.macro_factor_timing', 'modulate_macro_factor_weights'),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = target
    value = getattr(importlib.import_module(mod_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals().keys()) | set(__all__))


__all__ = [
    'OnDevicePredictionModel',
    'EnsembleScoringEngine',
    'CrossSectionalScoreNormalizer',
    'VectorizedScoreNormalizer',
    'FactorOrthogonalizerEngine',
    'FactorSuppressionEngine',
    'LLMEarningsAgent',
    'InvestmentOpinion',
    'LLMEngine',
    'SentimentAnalyzer',
    'SentimentType',
    'DynamicMacroFactorTimingEngine',
    'MacroFactorTimingEngine',
    'Phase106MacroFactorTimingEngine',
    'MacroConditioningEngine',
    'modulate_macro_factor_weights',
    'HawkesMicrostructureEngine',
    'HawkesChannel',
    'MicrostructureEvent',
    'HawkesParameters4D',
    'HawkesIntensitySnapshot',
    'HawkesFitResult',
    'MicropriceDriftForecaster',
    'MicropriceDriftConfig',
    'DriftProjection',
    'MicropriceForecasterOutput',
    'DiffusionDenoiserEngine',
    'DiffusionDenoiserConfig',
    'SdeType',
    'TimeDecomposition',
    'DiffusionDenoiserOutput',
    'LOBTransformerEngine',
    'LOBTransformerConfig',
    'PriceDirection',
    'HorizonPrediction',
    'LOBAttentionHeatmap',
    'LOBTransformerOutput',
    'NeuralSDEVolatilityForecaster',
    'NeuralSDEConfig',
    'JumpProcessType',
    'VolatilitySurface',
    'TemporalGATLeadLagForecaster',
    'TemporalGATConfig',
    'PINOFluidPriceDiscoveryEngine',
    'PINOFluidConfig',
    'PINOFluidForecastResult',
    'FluidRegime',
    'SpectralConv1dNumPy',
    'SpectralConv2dNumPy',
    'PINONetworkNumPy',
    'MFDFASingularityAlphaEngine',
    'MFDFAConfig',
    'SingularitySpectrumResult',
    'LongMemoryAlphaVector',
    'FractalRegime',
    'FragilityAlertLevel',
    'PathSignatureAlphaEngine',
    'PathSignatureConfig',
    'PathSignatureOutput',
    'SignatureResult',
    'RoughHurstResult',
    'LevyAreaResult',
    'RoughVolatilityRegime',
    'RoughFragilityLevel',
    'ContinuousRoughPathSignatureForecaster',
    'RoughPathSignatureAlphaEngine',
    'MARLLiquidityHarvester',
    'MARLHarvesterConfig',
    'MARLLiquidityConfig',
    'HarvesterQuoteResult',
    'MARLHarvestingOutput',
    'InternalNettingResult',
    'NettingResult',
    'AgentObservation',
    'AgentAction',
    'QuoteAction',
    'AgentRole',
    'ToxicityLevel',
    'QuoteSide',
    'MultiAgentReinforcementLearningHarvester',
    'DecPOMDPLiquidityEngine',
    'AdaptiveLiquidityHarvester',
]
