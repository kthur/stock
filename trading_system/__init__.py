# trading_system package init
import os
import sys
import importlib

_cur_dir = os.path.dirname(os.path.abspath(__file__))
_root_dir = os.path.dirname(_cur_dir)
if _root_dir not in sys.path:
    sys.path.insert(0, _root_dir)
if _cur_dir not in sys.path:
    sys.path.insert(1, _cur_dir)

# Single-Tree Architecture: Transparent MetaPathFinder routing `trading_system.src.*` to canonical `src.*`
class _TradingSystemSrcFinder:
    """Transparent MetaPathFinder routing legacy `trading_system.src.*` imports to `src.*`."""
    @classmethod
    def find_spec(cls, fullname, path=None, target=None):
        if fullname == "trading_system.src":
            try:
                mod = importlib.import_module("src")
                sys.modules[fullname] = mod
                return getattr(mod, "__spec__", None)
            except Exception:
                return None
        if fullname.startswith("trading_system.src."):
            real_name = fullname.replace("trading_system.src.", "src.", 1)
            try:
                mod = importlib.import_module(real_name)
                sys.modules[fullname] = mod
                return getattr(mod, "__spec__", None)
            except Exception:
                return None
        return None

if not any(getattr(f, "__name__", "") == "_TradingSystemSrcFinder" for f in sys.meta_path):
    sys.meta_path.insert(0, _TradingSystemSrcFinder)

try:
    import src
    sys.modules["trading_system.src"] = src
except Exception:
    pass

try:
    from trading_system.trading_system import StockTradingSystem
except Exception:
    pass

__all__ = ["StockTradingSystem"]
