"""
Strategy Package — Asset Allocation & Famous Investor Strategy Engines.

Uses PEP 562 lazy exports so lightweight consumers do not eagerly pull in heavy submodules.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.strategy.asset_allocation import AssetAllocator
    from src.strategy.famous_investors import (
        BuffettStrategy,
        DividendStrategy,
        InvestorSignal,
        InvestorStrategyEngine,
        InvestorType,
        LynchStrategy,
        MinervaStrategy,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    'AssetAllocator': ('src.strategy.asset_allocation', 'AssetAllocator'),
    'BuffettStrategy': ('src.strategy.famous_investors', 'BuffettStrategy'),
    'DividendStrategy': ('src.strategy.famous_investors', 'DividendStrategy'),
    'InvestorSignal': ('src.strategy.famous_investors', 'InvestorSignal'),
    'InvestorStrategyEngine': ('src.strategy.famous_investors', 'InvestorStrategyEngine'),
    'InvestorType': ('src.strategy.famous_investors', 'InvestorType'),
    'LynchStrategy': ('src.strategy.famous_investors', 'LynchStrategy'),
    'MinervaStrategy': ('src.strategy.famous_investors', 'MinervaStrategy'),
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
    'AssetAllocator',
    'BuffettStrategy',
    'DividendStrategy',
    'InvestorSignal',
    'InvestorStrategyEngine',
    'InvestorType',
    'LynchStrategy',
    'MinervaStrategy',
]
