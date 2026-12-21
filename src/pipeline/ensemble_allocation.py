"""
Ensemble Allocation Stage
Delegates score combination and regime blending to EnsembleScoringEngine / PipelinePredictor.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

import pandas as pd

from src.pipeline.predictor import PipelinePredictor

logger = logging.getLogger(__name__)


class EnsembleAllocationStage:
    """Orchestrates strategy score ensembling and regime-aware allocation."""

    def __init__(self, predictor: PipelinePredictor | None = None):
        self.predictor = predictor or PipelinePredictor()

    def allocate(
        self,
        strategy_results: Dict[str, Any],
        regime_label: str = "BULL_LOW_VOL",
        ensemble_engine: Any = None,
    ) -> pd.DataFrame:
        """Compute regime-weighted ensemble scores using the injected or default engine."""
        if not strategy_results:
            return pd.DataFrame(columns=["symbol", "ensemble_score", "expected_return", "market"])
        if ensemble_engine is None:
            from src.ai.ensemble_scorer import EnsembleScoringEngine
            ensemble_engine = EnsembleScoringEngine(config=None)
        return self.predictor.calculate_regime_ensemble(
            ensemble_engine=ensemble_engine,
            regime=regime_label,
            strategy_outputs=strategy_results,
        )
