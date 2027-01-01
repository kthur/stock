"""
Persistence Layer Module
Provides access to SQLite WAL price databases, AI prediction stores, asset histories, and trade loggers.

Uses PEP 562 lazy imports so lightweight consumers (e.g., ``deploy-pages`` report
generation under ``requirements-report.txt`` importing ``src.persistence.data_validator``)
do not eagerly import ``aiosqlite`` via ``database.py``.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.persistence.database import AIPredictionDB, AssetHistoryDB, StockPriceDB, TradeLogger

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AIPredictionDB": ("src.persistence.database", "AIPredictionDB"),
    "AssetHistoryDB": ("src.persistence.database", "AssetHistoryDB"),
    "TradeLogger": ("src.persistence.database", "TradeLogger"),
    "StockPriceDB": ("src.persistence.database", "StockPriceDB"),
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
    "AIPredictionDB",
    "AssetHistoryDB",
    "TradeLogger",
    "StockPriceDB",
]
