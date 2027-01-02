"""
Pipeline Modular Architecture Package — Execution Stages, Orchestrator & Reporting.

Uses PEP 562 lazy exports so lightweight consumers do not eagerly pull in heavy submodules.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.pipeline.data_fetcher import PipelineDataFetcher
    from src.pipeline.data_ingestion import DataIngestionStage
    from src.pipeline.ensemble_allocation import EnsembleAllocationStage
    from src.pipeline.model_training import ModelTrainingStage
    from src.pipeline.orchestrator import ModularPipelineOrchestrator
    from src.pipeline.prediction_reporter import (
        format_prediction_line,
        get_target_markets_to_save,
        save_strategy_predictions_report,
        slice_top_dataframe,
    )
    from src.pipeline.predictor import PipelinePredictor
    from src.pipeline.report_generation import ReportGenerationStage
    from src.pipeline.reporter import PipelineReporter
    from src.pipeline.stages import (
        BaseStage,
        DataStage,
        EnsembleStage,
        InferenceStage,
        PipelineContext,
        ReportingStage,
        TrainingStage,
    )
    from src.pipeline.strategy_executor import (
        AlphaStrategyExecutor,
        PipelineStrategyContext,
        StrategyExecutionResult,
        StrategySpec,
    )
    from src.pipeline.strategy_scoring import StrategyScoringStage
    from src.pipeline.system_factory import SystemFactory
    from src.pipeline.trainer import PipelineTrainer

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    'AlphaStrategyExecutor': ('src.pipeline.strategy_executor', 'AlphaStrategyExecutor'),
    'BaseStage': ('src.pipeline.stages', 'BaseStage'),
    'DataIngestionStage': ('src.pipeline.data_ingestion', 'DataIngestionStage'),
    'DataStage': ('src.pipeline.stages', 'DataStage'),
    'EnsembleAllocationStage': ('src.pipeline.ensemble_allocation', 'EnsembleAllocationStage'),
    'EnsembleStage': ('src.pipeline.stages', 'EnsembleStage'),
    'InferenceStage': ('src.pipeline.stages', 'InferenceStage'),
    'ModelTrainingStage': ('src.pipeline.model_training', 'ModelTrainingStage'),
    'ModularPipelineOrchestrator': ('src.pipeline.orchestrator', 'ModularPipelineOrchestrator'),
    'PipelineContext': ('src.pipeline.stages', 'PipelineContext'),
    'PipelineDataFetcher': ('src.pipeline.data_fetcher', 'PipelineDataFetcher'),
    'PipelinePredictor': ('src.pipeline.predictor', 'PipelinePredictor'),
    'PipelineReporter': ('src.pipeline.reporter', 'PipelineReporter'),
    'PipelineStrategyContext': ('src.pipeline.strategy_executor', 'PipelineStrategyContext'),
    'PipelineTrainer': ('src.pipeline.trainer', 'PipelineTrainer'),
    'ReportGenerationStage': ('src.pipeline.report_generation', 'ReportGenerationStage'),
    'ReportingStage': ('src.pipeline.stages', 'ReportingStage'),
    'StrategyExecutionResult': ('src.pipeline.strategy_executor', 'StrategyExecutionResult'),
    'StrategyScoringStage': ('src.pipeline.strategy_scoring', 'StrategyScoringStage'),
    'StrategySpec': ('src.pipeline.strategy_executor', 'StrategySpec'),
    'SystemFactory': ('src.pipeline.system_factory', 'SystemFactory'),
    'TrainingStage': ('src.pipeline.stages', 'TrainingStage'),
    'format_prediction_line': ('src.pipeline.prediction_reporter', 'format_prediction_line'),
    'get_target_markets_to_save': ('src.pipeline.prediction_reporter', 'get_target_markets_to_save'),
    'save_strategy_predictions_report': ('src.pipeline.prediction_reporter', 'save_strategy_predictions_report'),
    'slice_top_dataframe': ('src.pipeline.prediction_reporter', 'slice_top_dataframe'),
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
    'PipelineContext',
    'BaseStage',
    'DataStage',
    'TrainingStage',
    'InferenceStage',
    'EnsembleStage',
    'ReportingStage',
    'PipelineDataFetcher',
    'PipelineTrainer',
    'PipelinePredictor',
    'PipelineReporter',
    'DataIngestionStage',
    'ModelTrainingStage',
    'StrategyScoringStage',
    'EnsembleAllocationStage',
    'ReportGenerationStage',
    'ModularPipelineOrchestrator',
    'AlphaStrategyExecutor',
    'PipelineStrategyContext',
    'StrategySpec',
    'StrategyExecutionResult',
    'save_strategy_predictions_report',
    'slice_top_dataframe',
    'get_target_markets_to_save',
    'format_prediction_line',
    'SystemFactory',
]
