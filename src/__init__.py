"""주식 트레이딩 시스템 초기화 (PEP 562 lazy exports; torch mock only when BYPASS_TORCH=1)."""

import os

if os.getenv("BYPASS_TORCH", "").lower() in ("true", "1"):
    from src.utils.torch_fallback import install_torch_mock

    install_torch_mock()

__version__ = "186.0.0"
__author__ = "Stock Trading Team"
__all__ = [
    "AccountSyncAgent",
    "AssetHistoryDB",
    "HybridStrategyEngine",
    "MarketDataHandler",
    "NLPEngine",
    "OptimizationEngine",
    "OrderManagementSystem",
    "OrderType",
    "PortfolioManager",
    "TradeLogger",
    "TradeSignal",
]

_LAZY_EXPORTS = {
    "AccountSyncAgent": ("src.core", "AccountSyncAgent"),
    "HybridStrategyEngine": ("src.core", "HybridStrategyEngine"),
    "OptimizationEngine": ("src.core", "OptimizationEngine"),
    "OrderManagementSystem": ("src.core", "OrderManagementSystem"),
    "OrderType": ("src.core", "OrderType"),
    "PortfolioManager": ("src.core", "PortfolioManager"),
    "TradeSignal": ("src.core", "TradeSignal"),
    "MarketDataHandler": ("src.data_layer", "MarketDataHandler"),
    "NLPEngine": ("src.data_layer", "NLPEngine"),
    "AssetHistoryDB": ("src.persistence", "AssetHistoryDB"),
    "TradeLogger": ("src.persistence", "TradeLogger"),
}


def __getattr__(name: str):
    if name in _LAZY_EXPORTS:
        import importlib
        mod_path, attr = _LAZY_EXPORTS[name]
        mod = importlib.import_module(mod_path)
        return getattr(mod, attr)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
