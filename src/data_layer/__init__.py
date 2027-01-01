"""
Data Layer Module — Market Indicators, Corporate Fundamentals, and Storage
Provides access to global market clients, FRED/ECOS data, point-in-time universe,
DART corporate filings, dark pool trackers, and SQLite WAL indicator storage.
Phase 113: Polars vectorized technical engine, DuckDB high-frequency OLAP, and streaming feature store.

Uses PEP 562 lazy imports so lightweight consumers (e.g., ``deploy-pages`` report
generation under ``requirements-report.txt`` importing ``src.data_layer.data_validator``)
do not eagerly pull in heavy/optional dependencies like ``FinanceDataReader``.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.data_layer.darkpool_tracker import DarkPoolTrackerEngine
    from src.data_layer.dart_fundamental_fetcher import DARTFundamentalFetcher
    from src.data_layer.duckdb_analytical_engine import DuckDBAnalyticalEngine
    from src.data_layer.fred_client import FredApiClient
    from src.data_layer.global_market import GlobalMarketClient
    from src.data_layer.indicator_storage import MarketIndicatorStorage
    from src.data_layer.market_data_handler import MarketDataHandler
    from src.data_layer.nlp_engine import NLPEngine, Sentiment
    from src.data_layer.pcap_market_feed_processor import (
        HardwareTimestampTracker,
        ITCHFeedPacketProcessor,
        ITCHMessage,
        MoldUDP64Parser,
        NASDAQITCH50Parser,
        PCAPMarketFeedProcessor,
    )
    from src.data_layer.point_in_time_universe import PointInTimeUniverseManager
    from src.data_layer.polars_indicator_engine import PolarsIndicatorEngine
    from src.data_layer.realtime_feature_store import MarketTick, RealTimeFeatureStore
    from src.data_layer.streaming_ingest_engine import (
        IngestTelemetry,
        StreamEventType,
        StreamingIngestEngine,
        StreamTickEvent,
    )
    from src.data_layer.tiered_storage_manager import (
        PriceRecord,
        StorageTier,
        TieredStorageManager,
    )

    PointInTimeUniverse = PointInTimeUniverseManager

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "GlobalMarketClient": ("src.data_layer.global_market", "GlobalMarketClient"),
    "MarketDataHandler": ("src.data_layer.market_data_handler", "MarketDataHandler"),
    "NLPEngine": ("src.data_layer.nlp_engine", "NLPEngine"),
    "Sentiment": ("src.data_layer.nlp_engine", "Sentiment"),
    "FredApiClient": ("src.data_layer.fred_client", "FredApiClient"),
    "MarketIndicatorStorage": ("src.data_layer.indicator_storage", "MarketIndicatorStorage"),
    "DarkPoolTrackerEngine": ("src.data_layer.darkpool_tracker", "DarkPoolTrackerEngine"),
    "PointInTimeUniverse": ("src.data_layer.point_in_time_universe", "PointInTimeUniverseManager"),
    "PointInTimeUniverseManager": ("src.data_layer.point_in_time_universe", "PointInTimeUniverseManager"),
    "DARTFundamentalFetcher": ("src.data_layer.dart_fundamental_fetcher", "DARTFundamentalFetcher"),
    "PolarsIndicatorEngine": ("src.data_layer.polars_indicator_engine", "PolarsIndicatorEngine"),
    "DuckDBAnalyticalEngine": ("src.data_layer.duckdb_analytical_engine", "DuckDBAnalyticalEngine"),
    "RealTimeFeatureStore": ("src.data_layer.realtime_feature_store", "RealTimeFeatureStore"),
    "MarketTick": ("src.data_layer.realtime_feature_store", "MarketTick"),
    "PCAPMarketFeedProcessor": ("src.data_layer.pcap_market_feed_processor", "PCAPMarketFeedProcessor"),
    "NASDAQITCH50Parser": ("src.data_layer.pcap_market_feed_processor", "NASDAQITCH50Parser"),
    "MoldUDP64Parser": ("src.data_layer.pcap_market_feed_processor", "MoldUDP64Parser"),
    "HardwareTimestampTracker": ("src.data_layer.pcap_market_feed_processor", "HardwareTimestampTracker"),
    "ITCHFeedPacketProcessor": ("src.data_layer.pcap_market_feed_processor", "ITCHFeedPacketProcessor"),
    "ITCHMessage": ("src.data_layer.pcap_market_feed_processor", "ITCHMessage"),
    "StreamingIngestEngine": ("src.data_layer.streaming_ingest_engine", "StreamingIngestEngine"),
    "StreamTickEvent": ("src.data_layer.streaming_ingest_engine", "StreamTickEvent"),
    "StreamEventType": ("src.data_layer.streaming_ingest_engine", "StreamEventType"),
    "IngestTelemetry": ("src.data_layer.streaming_ingest_engine", "IngestTelemetry"),
    "TieredStorageManager": ("src.data_layer.tiered_storage_manager", "TieredStorageManager"),
    "PriceRecord": ("src.data_layer.tiered_storage_manager", "PriceRecord"),
    "StorageTier": ("src.data_layer.tiered_storage_manager", "StorageTier"),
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
    "GlobalMarketClient",
    "MarketDataHandler",
    "NLPEngine",
    "Sentiment",
    "FredApiClient",
    "MarketIndicatorStorage",
    "DarkPoolTrackerEngine",
    "PointInTimeUniverse",
    "PointInTimeUniverseManager",
    "DARTFundamentalFetcher",
    "PolarsIndicatorEngine",
    "DuckDBAnalyticalEngine",
    "RealTimeFeatureStore",
    "MarketTick",
    "PCAPMarketFeedProcessor",
    "NASDAQITCH50Parser",
    "MoldUDP64Parser",
    "HardwareTimestampTracker",
    "ITCHFeedPacketProcessor",
    "ITCHMessage",
    "StreamingIngestEngine",
    "StreamTickEvent",
    "StreamEventType",
    "TieredStorageManager",
    "StorageTier",
]
