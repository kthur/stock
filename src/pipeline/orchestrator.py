"""
Modular Pipeline Orchestrator
Coordinates execution stages (DataStage, TrainingStage, InferenceStage,
EnsembleStage, ReportingStage) and checkpointed parallel strategy scoring.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

import pandas as pd

from src.pipeline.report_generation import ReportGenerationStage
from src.pipeline.stages import (
    DataStage,
    EnsembleStage,
    InferenceStage,
    PipelineContext,
    ReportingStage,
    TrainingStage,
)
from src.pipeline.strategy_scoring import StrategyScoringStage
from src.pipeline_checkpoint import PipelineCheckpoint

logger = logging.getLogger(__name__)


class ModularPipelineOrchestrator:
    """Orchestrates end-to-end pipeline execution with stage delegation and checkpoint resume."""

    def __init__(self, checkpoint_enabled: bool = True, max_workers: int = 8):
        self.checkpoint = PipelineCheckpoint() if checkpoint_enabled else None
        workers = max(1, int(max_workers)) if max_workers is not None else 8
        self.strategy_stage = StrategyScoringStage(max_workers=workers)
        self.report_stage = ReportGenerationStage()
        self.stages = (
            DataStage(),
            TrainingStage(),
            InferenceStage(),
            EnsembleStage(),
            ReportingStage(),
        )

    def run(self, ctx: PipelineContext) -> PipelineContext:
        """Execute configured pipeline stages sequentially over a PipelineContext."""
        logger.info("=== Starting Modular Pipeline Orchestrator (Context Mode) ===")
        for stage in self.stages:
            ctx = stage.execute(ctx)
        return ctx

    def execute(
        self,
        strategy_engines: Dict[str, Any],
        prices_dict: Dict[str, pd.DataFrame],
        fundamentals_dict: Dict[str, Dict[str, Any]],
        macro_indicators: Dict[str, Any],
        universe_df: pd.DataFrame,
        resume: bool = False,
    ) -> Dict[str, Any]:
        """Runs modular parallel strategy scoring with optional checkpoint resume."""
        logger.info("=== Starting Modular Pipeline Orchestrator ===")

        if resume and self.checkpoint and self.checkpoint.exists("ensemble_scored"):
            logger.info("[ORCHESTRATOR] Resuming from 'ensemble_scored' checkpoint...")
            return self.checkpoint.load("ensemble_scored") or {}

        strategy_scores = self.strategy_stage.run_all_strategies(
            strategy_engines=strategy_engines,
            prices_dict=prices_dict,
            fundamentals_dict=fundamentals_dict,
            macro_indicators=macro_indicators,
            universe_df=universe_df,
        )

        if self.checkpoint:
            self.checkpoint.save("inference_complete", {"scores": strategy_scores})

        return dict(strategy_scores) if strategy_scores is not None else {}
