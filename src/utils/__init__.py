"""
Utility Package — Error Handling, Event Bus, Caching, Logging, Metrics & Health Checks.

Uses PEP 562 lazy exports so lightweight consumers do not eagerly pull in heavy submodules.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.utils.error_handler import (
        ErrorHandler,
        ErrorSeverity,
    )
    from src.utils.event_bus import EventBus
    from src.utils.health_checker import (
        ComponentHealth,
        HealthChecker,
        SystemHealthReport,
    )
    from src.utils.metrics_collector import (
        DEFAULT_METRICS_COLLECTOR,
        MetricType,
        MetricsCollector,
    )
    from src.utils.structured_logger import (
        LogLevel,
        StructuredLogRecord,
        StructuredLogger,
    )
    from src.utils.technical_cache import (
        CorrelationCache,
        TechnicalCache,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    'ComponentHealth': ('src.utils.health_checker', 'ComponentHealth'),
    'CorrelationCache': ('src.utils.technical_cache', 'CorrelationCache'),
    'DEFAULT_METRICS_COLLECTOR': ('src.utils.metrics_collector', 'DEFAULT_METRICS_COLLECTOR'),
    'ErrorHandler': ('src.utils.error_handler', 'ErrorHandler'),
    'ErrorSeverity': ('src.utils.error_handler', 'ErrorSeverity'),
    'EventBus': ('src.utils.event_bus', 'EventBus'),
    'HealthChecker': ('src.utils.health_checker', 'HealthChecker'),
    'LogLevel': ('src.utils.structured_logger', 'LogLevel'),
    'MetricType': ('src.utils.metrics_collector', 'MetricType'),
    'MetricsCollector': ('src.utils.metrics_collector', 'MetricsCollector'),
    'StructuredLogRecord': ('src.utils.structured_logger', 'StructuredLogRecord'),
    'StructuredLogger': ('src.utils.structured_logger', 'StructuredLogger'),
    'SystemHealthReport': ('src.utils.health_checker', 'SystemHealthReport'),
    'TechnicalCache': ('src.utils.technical_cache', 'TechnicalCache'),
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
    'ErrorHandler',
    'ErrorSeverity',
    'EventBus',
    'TechnicalCache',
    'CorrelationCache',
    'StructuredLogger',
    'StructuredLogRecord',
    'LogLevel',
    'MetricsCollector',
    'MetricType',
    'DEFAULT_METRICS_COLLECTOR',
    'HealthChecker',
    'ComponentHealth',
    'SystemHealthReport',
]
