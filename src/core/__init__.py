"""
Core Trading System — Order Management, Microstructure, and Alpha Engines.

Uses PEP 562 lazy exports so lightweight consumers do not eagerly pull in heavy submodules.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.core.asset_management import (
        AccountSyncAgent,
        PortfolioManager,
    )
    from src.core.cross_asset_spillover import CrossAssetSpilloverEngine
    from src.core.distributed_order import (
        DistributedOrderConfig,
        DistributedOrderManager,
    )
    from src.core.dual_correction import DualCorrectionEngine
    from src.core.event_driven import EventDrivenEngine
    from src.core.fast_lob_engine import (
        FastLOBEngine,
        FastOrderBookMatchingEngine,
        MicrosecondHawkesIntensity,
        ZeroCopyRingBuffer,
    )
    from src.core.index_rebalance import IndexRebalanceEngine
    from src.core.mq_factor import MQFactorEngine
    from src.core.order_management import (
        Order,
        OrderManagementSystem,
        OrderStatus,
        OrderType,
    )
    from src.core.overnight_gap_reversal import OvernightGapReversalEngine
    from src.core.range_expansion_breakout import RangeExpansionBreakoutEngine
    from src.core.strategy_engine import (
        HybridStrategyEngine,
        OptimizationEngine,
        TradeSignal,
    )
    from src.core.supply_chain_gnn import SupplyChainGNNEngine

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    'AccountSyncAgent': ('src.core.asset_management', 'AccountSyncAgent'),
    'CrossAssetSpilloverEngine': ('src.core.cross_asset_spillover', 'CrossAssetSpilloverEngine'),
    'DistributedOrderConfig': ('src.core.distributed_order', 'DistributedOrderConfig'),
    'DistributedOrderManager': ('src.core.distributed_order', 'DistributedOrderManager'),
    'DualCorrectionEngine': ('src.core.dual_correction', 'DualCorrectionEngine'),
    'EventDrivenEngine': ('src.core.event_driven', 'EventDrivenEngine'),
    'FastLOBEngine': ('src.core.fast_lob_engine', 'FastLOBEngine'),
    'FastOrderBookMatchingEngine': ('src.core.fast_lob_engine', 'FastOrderBookMatchingEngine'),
    'HybridStrategyEngine': ('src.core.strategy_engine', 'HybridStrategyEngine'),
    'IndexRebalanceEngine': ('src.core.index_rebalance', 'IndexRebalanceEngine'),
    'MQFactorEngine': ('src.core.mq_factor', 'MQFactorEngine'),
    'MicrosecondHawkesIntensity': ('src.core.fast_lob_engine', 'MicrosecondHawkesIntensity'),
    'OptimizationEngine': ('src.core.strategy_engine', 'OptimizationEngine'),
    'Order': ('src.core.order_management', 'Order'),
    'OrderManagementSystem': ('src.core.order_management', 'OrderManagementSystem'),
    'OrderStatus': ('src.core.order_management', 'OrderStatus'),
    'OrderType': ('src.core.order_management', 'OrderType'),
    'OvernightGapReversalEngine': ('src.core.overnight_gap_reversal', 'OvernightGapReversalEngine'),
    'PortfolioManager': ('src.core.asset_management', 'PortfolioManager'),
    'RangeExpansionBreakoutEngine': ('src.core.range_expansion_breakout', 'RangeExpansionBreakoutEngine'),
    'SupplyChainGNNEngine': ('src.core.supply_chain_gnn', 'SupplyChainGNNEngine'),
    'TradeSignal': ('src.core.strategy_engine', 'TradeSignal'),
    'ZeroCopyRingBuffer': ('src.core.fast_lob_engine', 'ZeroCopyRingBuffer'),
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
    'AccountSyncAgent',
    'DistributedOrderConfig',
    'DistributedOrderManager',
    'HybridStrategyEngine',
    'OptimizationEngine',
    'Order',
    'OrderManagementSystem',
    'OrderStatus',
    'OrderType',
    'PortfolioManager',
    'TradeSignal',
    'FastLOBEngine',
    'ZeroCopyRingBuffer',
    'FastOrderBookMatchingEngine',
    'MicrosecondHawkesIntensity',
    'EventDrivenEngine',
    'MQFactorEngine',
    'CrossAssetSpilloverEngine',
    'SupplyChainGNNEngine',
    'RangeExpansionBreakoutEngine',
    'DualCorrectionEngine',
    'IndexRebalanceEngine',
    'OvernightGapReversalEngine',
]
