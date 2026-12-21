"""
Data Ingestion Stage
Delegates macro indicator loading and universe synchronization to PipelineDataFetcher.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Tuple

import pandas as pd

from src.pipeline.data_fetcher import PipelineDataFetcher

logger = logging.getLogger(__name__)


class DataIngestionStage:
    """Orchestrates data fetching across macro indicators, stock prices, and universe."""

    def __init__(self, fetcher: PipelineDataFetcher | None = None):
        self.fetcher = fetcher or PipelineDataFetcher()

    def fetch_all(
        self,
        config: Any,
        storage: Any = None,
    ) -> Tuple[Dict[str, Any], pd.DataFrame, Dict[str, pd.DataFrame]]:
        """Fetch macro indicators and universe via PipelineDataFetcher when storage is provided."""
        if storage is None:
            return {}, pd.DataFrame(), {}
        macro_indicators = self.fetcher.fetch_market_indicators(storage, config)
        universe_df = self.fetcher.load_universe(storage)
        return macro_indicators, universe_df, {}
