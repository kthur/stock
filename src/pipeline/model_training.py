"""
Model Training Stage
Delegates model training and fitting to PipelineTrainer.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

import pandas as pd

from src.pipeline.trainer import PipelineTrainer

logger = logging.getLogger(__name__)


class ModelTrainingStage:
    """Orchestrates model training and probability calibrator fitting."""

    def __init__(self, trainer: PipelineTrainer | None = None):
        self.trainer = trainer or PipelineTrainer()

    def train_all(self, training_data: Dict[str, Any]) -> Dict[str, Any]:
        """Train models from a structured training_data payload via PipelineTrainer."""
        df_train = training_data.get("df_train")
        prediction_model = training_data.get("prediction_model")
        if not isinstance(df_train, pd.DataFrame) or df_train.empty or prediction_model is None:
            return {"status": "skipped"}
        return self.trainer.train_all_models(
            prediction_model=prediction_model,
            vcp_ml_predictor=training_data.get("vcp_ml_predictor"),
            df_train=df_train,
            indicator_df=training_data.get("indicator_df", pd.DataFrame()),
            universe=training_data.get("universe", pd.DataFrame()),
            cfg=training_data.get("cfg"),
        )
