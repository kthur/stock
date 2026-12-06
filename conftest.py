import sys
import os
import importlib
import importlib.machinery
import pytest

os.environ.setdefault("BYPASS_TORCH", "false")

# Root conftest.py: Ensure root src is primary on sys.path
root_dir = os.path.dirname(os.path.abspath(__file__))
ts_dir = os.path.join(root_dir, "trading_system")

if root_dir not in sys.path:
    sys.path.insert(0, root_dir)
if ts_dir not in sys.path:
    sys.path.insert(1, ts_dir)

# Single-Tree Architecture: Transparent MetaPathFinder + AliasLoader routing `trading_system.src.*` to `src.*`
# Preserves exact module identity (`m1 is m2`) and original `src.*` metadata regardless of import order.
class _TradingSystemSrcAliasLoader:
    def __init__(self, mod):
        self._mod = mod
        self._orig_name = getattr(mod, "__name__", None)
        self._orig_spec = getattr(mod, "__spec__", None)
        self._orig_pkg = getattr(mod, "__package__", None)
        self._has_path = hasattr(mod, "__path__")
        self._orig_path = list(mod.__path__) if self._has_path else None

    def create_module(self, spec):
        return self._mod

    def exec_module(self, module):
        if self._orig_name is not None:
            module.__name__ = self._orig_name
        if self._orig_spec is not None:
            module.__spec__ = self._orig_spec
        if self._orig_pkg is not None:
            module.__package__ = self._orig_pkg
        if self._has_path and self._orig_path is not None:
            module.__path__ = self._orig_path


class _TradingSystemSrcFinder:
    @classmethod
    def find_spec(cls, fullname, path=None, target=None):
        if fullname == "trading_system.src":
            real_name = "src"
        elif fullname.startswith("trading_system.src."):
            real_name = fullname.replace("trading_system.src.", "src.", 1)
        else:
            return None
        try:
            mod = importlib.import_module(real_name)
            orig_spec = getattr(mod, "__spec__", None)
            is_pkg = hasattr(mod, "__path__")
            spec = importlib.machinery.ModuleSpec(
                fullname,
                _TradingSystemSrcAliasLoader(mod),
                origin=getattr(orig_spec, "origin", None),
                is_package=is_pkg,
            )
            if is_pkg:
                spec.submodule_search_locations = list(mod.__path__)
            return spec
        except Exception:
            return None

if not any(getattr(f, "__name__", "") == "_TradingSystemSrcFinder" for f in sys.meta_path):
    sys.meta_path.insert(0, _TradingSystemSrcFinder)

try:
    import src
    sys.modules["trading_system.src"] = src
except Exception:
    pass


@pytest.fixture
def temp_model_dir(tmp_path):
    d = tmp_path / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d
