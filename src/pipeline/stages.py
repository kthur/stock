"""
stages.py — Pipeline Stage Implementations

Implements cohesive, testable stages wired to PipelineDataFetcher, PipelineTrainer,
PipelinePredictor, EnsembleScoringEngine, and PipelineReporter:
  1. DataStage: Global indicators, universe loading, symbol-market map.
  2. TrainingStage: Regression, Surge classifier, Lead-Lag, VCP ML.
  3. InferenceStage: Multi-factor strategy signal generation.
  4. EnsembleStage: Dynamic weighting and score aggregation.
  5. ReportingStage: Text & JSONL prediction report generation.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class PipelineContext:
    """Shared state context passed between pipeline stages."""
    config: Any = None
    indicator_storage: Any = None
    price_db: Any = None
    universe_df: Optional[pd.DataFrame] = None
    indicators_df: Optional[pd.DataFrame] = None
    prices_dict: Dict[str, pd.DataFrame] = field(default_factory=dict)
    training_df: Optional[pd.DataFrame] = None
    prediction_model: Any = None
    vcp_ml_predictor: Any = None
    ensemble_engine: Any = None
    output_dir: Optional[Path] = None
    regime: str = "BULL_LOW_VOL"
    coverage_report_text: str = ""
    trained_models: Dict[str, Any] = field(default_factory=dict)
    inference_results: Dict[str, Any] = field(default_factory=dict)
    ensemble_results: Dict[str, Any] = field(default_factory=dict)
    generated_files: list = field(default_factory=list)


class BaseStage:
    """Abstract base class for pipeline stages."""
    name: str = "BaseStage"

    def execute(self, ctx: PipelineContext) -> PipelineContext:
        raise NotImplementedError


class DataStage(BaseStage):
    """Stage 1: Fetch and validate global market indicators and universe."""
    name = "DataStage"

    def execute(self, ctx: PipelineContext) -> PipelineContext:
        from src.pipeline.data_fetcher import PipelineDataFetcher

        fetcher = PipelineDataFetcher()
        if ctx.indicator_storage is not None:
            if ctx.indicators_df is None or ctx.indicators_df.empty:
                summary = fetcher.fetch_market_indicators(ctx.indicator_storage, ctx.config)
                if summary:
                    ctx.indicators_df = pd.DataFrame([summary])
            if ctx.universe_df is None or ctx.universe_df.empty:
                ctx.universe_df = fetcher.load_universe(ctx.indicator_storage)
        elif ctx.indicators_df is not None and not ctx.indicators_df.empty:
            logger.info("[%s] Indicators dataset loaded: %d rows", self.name, len(ctx.indicators_df))
        return ctx


class TrainingStage(BaseStage):
    """Stage 2: Model training for Regression, Surge, Lead-Lag, and VCP ML."""
    name = "TrainingStage"

    def execute(self, ctx: PipelineContext) -> PipelineContext:
        from src.pipeline.trainer import PipelineTrainer

        if ctx.prediction_model is not None and ctx.training_df is not None and not ctx.training_df.empty:
            trainer = PipelineTrainer()
            ind_df = ctx.indicators_df if ctx.indicators_df is not None else pd.DataFrame()
            univ_df = ctx.universe_df if ctx.universe_df is not None else pd.DataFrame()
            trained = trainer.train_all_models(
                prediction_model=ctx.prediction_model,
                vcp_ml_predictor=ctx.vcp_ml_predictor,
                df_train=ctx.training_df,
                indicator_df=ind_df,
                universe=univ_df,
                cfg=ctx.config,
            )
            ctx.trained_models.update(trained)
        return ctx


class InferenceStage(BaseStage):
    """Stage 3: Execute inference across registered alpha strategies."""
    name = "InferenceStage"

    def execute(self, ctx: PipelineContext) -> PipelineContext:
        from src.pipeline.predictor import PipelinePredictor

        if ctx.prices_dict and (ctx.prediction_model is not None or ctx.vcp_ml_predictor is not None):
            predictor = PipelinePredictor()
            symbols = (
                ctx.universe_df["symbol"].astype(str).tolist()
                if ctx.universe_df is not None and not ctx.universe_df.empty and "symbol" in ctx.universe_df.columns
                else list(ctx.prices_dict.keys())
            )
            ind_df = ctx.indicators_df if ctx.indicators_df is not None else pd.DataFrame()
            univ_df = ctx.universe_df if ctx.universe_df is not None else pd.DataFrame()
            ctx.inference_results.update(
                predictor.run_all_strategy_inference(
                    symbols=symbols,
                    prices_dict=ctx.prices_dict,
                    indicator_df=ind_df,
                    universe=univ_df,
                    prediction_model=ctx.prediction_model,
                    vcp_ml_predictor=ctx.vcp_ml_predictor,
                )
            )
        return ctx


class EnsembleStage(BaseStage):
    """Stage 4: Dynamic 2D Regime Ensemble and score aggregation."""
    name = "EnsembleStage"

    def execute(self, ctx: PipelineContext) -> PipelineContext:
        from src.pipeline.predictor import PipelinePredictor

        if ctx.inference_results and ctx.ensemble_engine is not None:
            predictor = PipelinePredictor()
            ens_df = predictor.calculate_regime_ensemble(
                ensemble_engine=ctx.ensemble_engine,
                regime=ctx.regime,
                strategy_outputs=ctx.inference_results,
            )
            ctx.ensemble_results["ensemble_df"] = ens_df
        return ctx


class ReportingStage(BaseStage):
    """Stage 5: Output text & JSONL prediction reports."""
    name = "ReportingStage"

    def execute(self, ctx: PipelineContext) -> PipelineContext:
        from src.pipeline.report_generation import ReportGenerationStage
        from src.pipeline.reporter import PipelineReporter

        ens_df = ctx.ensemble_results.get("ensemble_df")
        if ctx.output_dir is not None and isinstance(ens_df, pd.DataFrame):
            out_path = Path(ctx.output_dir)
            files = PipelineReporter().export_text_predictions(
                output_dir=out_path,
                ensemble_df=ens_df,
                coverage_report_text=ctx.coverage_report_text,
            )
            jsonl_path = ReportGenerationStage(output_dir=str(out_path)).export_jsonl_predictions(ens_df)
            files.append(jsonl_path)
            ctx.generated_files.extend(files)
        return ctx
