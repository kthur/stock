"""
src/risk/allocation_types.py — Shared Portfolio Allocation Result Types
"""
from __future__ import annotations

from typing import Any, Dict, Optional


class AllocationResult(dict):
    """
    Standard Allocation Result Container for UnifiedPortfolioAllocator per PROJECT.md:98–103.
    Subclasses dict for 100% dictionary backward-compatibility while exposing structured attributes.
    """
    def __init__(
        self,
        target_weights: Dict[str, float],
        net_leverage: float,
        gross_leverage: float,
        model_weights: Optional[Dict[str, float]] = None,
        market_impact_penalty: float = 0.0,
        regime: str = "BULL_LOW_VOL",
        leland_filtered: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ):
        super().__init__(target_weights)
        self.target_weights = target_weights
        self.net_leverage = float(net_leverage)
        self.gross_leverage = float(gross_leverage)
        self.model_weights = model_weights or {}
        self.market_impact_penalty = float(market_impact_penalty)
        self.regime = str(regime)
        self.leland_filtered = bool(leland_filtered)
        self.metadata = metadata or {}

    def __getitem__(self, key: Any) -> Any:
        if super().__contains__(key):
            return super().__getitem__(key)
        if key == "weights":
            return self.target_weights
        if key == "target_vol":
            return self.metadata.get("target_volatility", 0.110)
        if hasattr(self, key):
            return getattr(self, key)
        if self.metadata and key in self.metadata:
            return self.metadata[key]
        raise KeyError(key)

    def get(self, key: Any, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key: Any) -> bool:
        return (
            super().__contains__(key)
            or hasattr(self, key)
            or (self.metadata is not None and key in self.metadata)
            or key in ("weights", "target_vol")
        )
