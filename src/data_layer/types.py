"""Shared market data primitives for data_layer, analysis, and strategy modules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(slots=True)
class PriceBar:
    """가격 바 (OHLCV)"""

    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int


__all__ = ["PriceBar"]
