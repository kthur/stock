"""Architectural boundary and hygiene guardrails enforced over `src/` AST."""

from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Set, Tuple

SRC_ROOT = Path(__file__).resolve().parent.parent / "src"

LAYER_ORDER: Dict[str, int] = {
    "feature_store": 0,
    "notification": 0,
    "utils": 0,
    "persistence": 1,
    "data_layer": 2,
    "core": 3,
    "ai": 4,
    "analysis": 5,
    "risk": 6,
    "execution": 7,
    "strategy": 8,
    "broker": 8,
    "realtime": 8,
    "backtest": 9,
    "pipeline": 10,
    "reporting": 10,
    "telegram_bot": 10,
    "web": 10,
}

LAZY_EXPORT_PACKAGES: Tuple[str, ...] = (
    "ai",
    "analysis",
    "broker",
    "core",
    "data_layer",
    "execution",
    "notification",
    "persistence",
    "pipeline",
    "reporting",
    "risk",
    "strategy",
    "utils",
)

# Zero intra-package file 2-cycles across all of src/ (down from 5 -> 4 -> 0!).
KNOWN_INTRA_PACKAGE_TWO_CYCLES: Set[Tuple[str, str]] = set()

FORBIDDEN_WRAPPER_BASES = {
    "_VersionInt",
    "_ReleaseStr",
    "_FeatureStr",
    "_PhaseInt",
    "_LeverageFloat",
    "_TopModesInt",
    "_KappaFloat",
    "_CurvatureFloat",
}


def _pkg_of(path: Path) -> str:
    rel = path.relative_to(SRC_ROOT)
    return rel.parts[0] if len(rel.parts) > 1 else "(root)"


def _resolve_import_packages(py: Path, node: ast.AST) -> List[str]:
    targets: List[str] = []
    if isinstance(node, ast.ImportFrom):
        if node.level == 0 and node.module and node.module.startswith("src."):
            parts = node.module.split(".")
            targets.append(parts[1] if len(parts) > 2 or (len(parts) == 2 and (SRC_ROOT / parts[1]).is_dir()) else "(root)")
        elif node.level >= 1:
            cur = py.parent
            for _ in range(node.level - 1):
                cur = cur.parent
            if cur == SRC_ROOT and node.module:
                first = node.module.split(".")[0]
                targets.append(first if (SRC_ROOT / first).is_dir() else "(root)")
            elif cur == SRC_ROOT and not node.module:
                for alias in node.names:
                    if (SRC_ROOT / alias.name).is_dir():
                        targets.append(alias.name)
            elif SRC_ROOT in cur.parents:
                targets.append(cur.relative_to(SRC_ROOT).parts[0])
    elif isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name.startswith("src."):
                parts = alias.name.split(".")
                targets.append(parts[1] if len(parts) > 2 or (len(parts) == 2 and (SRC_ROOT / parts[1]).is_dir()) else "(root)")
    return targets


def _iter_src_trees():
    for py in sorted(SRC_ROOT.rglob("*.py")):
        yield py, ast.parse(py.read_text(encoding="utf-8"), filename=str(py))


def test_zero_package_cycles_in_src() -> None:
    """Enforce DAG: zero mutual package 2-cycles and zero SCCs of size > 1."""
    adj: Dict[str, Set[str]] = defaultdict(set)
    for py, tree in _iter_src_trees():
        spkg = _pkg_of(py)
        if spkg == "(root)":
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.ImportFrom, ast.Import)):
                for dpkg in _resolve_import_packages(py, node):
                    if dpkg != spkg and dpkg != "(root)":
                        adj[spkg].add(dpkg)

    mutual = sorted(
        {tuple(sorted((u, v))) for u in adj for v in adj[u] if u in adj.get(v, set()) and u < v}
    )
    assert mutual == [], f"Unexpected mutual package cycles: {mutual}"

    # Tarjan SCC check
    index = 0
    indices: Dict[str, int] = {}
    lowlink: Dict[str, int] = {}
    stack: List[str] = []
    on_stack: Set[str] = set()
    sccs: List[List[str]] = []

    def strongconnect(v: str) -> None:
        nonlocal index
        indices[v] = lowlink[v] = index
        index += 1
        stack.append(v)
        on_stack.add(v)
        for w in sorted(adj.get(v, set())):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            comp: List[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                sccs.append(sorted(comp))

    for pkg in sorted(set(adj.keys()) | {v for vals in adj.values() for v in vals}):
        if pkg not in indices:
            strongconnect(pkg)

    assert sccs == [], f"Unexpected strongly connected package cycles: {sccs}"


def test_zero_upward_layer_violations_in_src() -> None:
    """Enforce strict architectural layer hierarchy without upward imports."""
    violations: List[Tuple[str, str, str]] = []
    for py, tree in _iter_src_trees():
        sp = _pkg_of(py)
        if sp not in LAYER_ORDER:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.ImportFrom, ast.Import)):
                for dp in _resolve_import_packages(py, node):
                    if dp in LAYER_ORDER and dp != sp and LAYER_ORDER[sp] < LAYER_ORDER[dp]:
                        violations.append((sp, dp, f"{py.relative_to(SRC_ROOT)}:{node.lineno}"))

    assert violations == [], f"Upward layer violations detected: {violations}"


def test_no_forbidden_reflection_or_sys_modules_hacks() -> None:
    """Disallow sys._getframe inspection, sys.modules self-mutation, wrapper subclasses, and src.scripts imports."""
    offenders: List[str] = []
    for py, tree in _iter_src_trees():
        rel = str(py.relative_to(SRC_ROOT))
        text = py.read_text(encoding="utf-8")
        if "_getframe(" in text:
            offenders.append(f"{rel}: contains sys._getframe")
        if "src.scripts" in text:
            offenders.append(f"{rel}: references retired src.scripts")
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Subscript)
                        and isinstance(target.value, ast.Attribute)
                        and isinstance(target.value.value, ast.Name)
                        and target.value.value.id == "sys"
                        and target.value.attr == "modules"
                    ):
                        # Only allow optional missing-wheel fallbacks (torch / stable_baselines3) in src/utils/torch_fallback.py
                        key_ok = False
                        rel_posix = Path(rel).as_posix()
                        if rel_posix == "utils/torch_fallback.py" and isinstance(target.slice, ast.Constant) and isinstance(target.slice.value, str):
                            if target.slice.value == "stable_baselines3" or target.slice.value.startswith("torch"):
                                key_ok = True
                        if not key_ok:
                            offenders.append(f"{rel}:{node.lineno}: sys.modules mutation")
            if isinstance(node, ast.ClassDef) and node.name in FORBIDDEN_WRAPPER_BASES:
                offenders.append(f"{rel}:{node.lineno}: legacy wrapper class {node.name}")

    assert offenders == [], f"Architectural hygiene violations: {offenders}"


def test_strategy_catalog_ssot_integrity() -> None:
    """Verify Strategy Catalog SSOT contains full multi-factor registry and identity invariants."""
    from src.core.strategy_catalog import STRATEGY_CATALOG, get_regime_adaptive_alpha_half_lives
    from src.data_layer.data_validator import DataValidator as DataValidatorShim
    from src.persistence.database import DataValidator as DataValidatorDb

    assert len(STRATEGY_CATALOG) >= 44
    assert DataValidatorShim is DataValidatorDb
    half_lives = get_regime_adaptive_alpha_half_lives("BULL_LOW_VOL")
    assert half_lives and half_lives.get("regression", 0.0) > 0.0


def test_configurable_db_dir_override(tmp_path, monkeypatch) -> None:
    """Verify DB_DIR overrides default relative database paths cleanly across config and stores."""
    from src.config import TradingConfig
    from src.data_layer.indicator_storage import MarketIndicatorStorage
    from src.execution.oms_engine import ExecutionOMSEngine
    from src.persistence.database import StockPriceDB

    db_dir = tmp_path / "custom_db_root"
    monkeypatch.setenv("DB_DIR", str(db_dir))
    monkeypatch.delenv("DB_PATH", raising=False)
    monkeypatch.delenv("STOCK_PRICE_DB_PATH", raising=False)
    monkeypatch.delenv("TRADE_LOGS_DB_PATH", raising=False)
    monkeypatch.delenv("REALTIME_STATE_DB", raising=False)

    cfg = TradingConfig()
    assert Path(cfg.db_path).parent.resolve() == db_dir.resolve()
    assert Path(cfg.stock_price_db_path).parent.resolve() == db_dir.resolve()
    assert Path(cfg.trade_logs_db_path).parent.resolve() == db_dir.resolve()

    price_db = StockPriceDB()
    ind_db = MarketIndicatorStorage()
    oms = ExecutionOMSEngine()
    try:
        assert Path(price_db.db_path).parent.resolve() == db_dir.resolve()
        assert Path(ind_db.db_path).parent.resolve() == db_dir.resolve()
        assert Path(oms.db_path).parent.resolve() == db_dir.resolve()
    finally:
        price_db.close()
        ind_db.close()


def test_all_src_subpackages_have_init() -> None:
    """Every Python subpackage directory under src/ must declare __init__.py."""
    ignored = {"__pycache__", "logs"}
    missing = [
        d.name
        for d in sorted(SRC_ROOT.iterdir())
        if d.is_dir() and d.name not in ignored and not (d / "__init__.py").is_file()
    ]
    assert missing == [], f"Subpackage directories missing __init__.py: {missing}"


def test_lazy_package_inits_contract() -> None:
    """Standardized package __init__.py files must use PEP 562 lazy exports with valid __all__."""
    offenders: List[str] = []
    for pkg in LAZY_EXPORT_PACKAGES:
        init_path = SRC_ROOT / pkg / "__init__.py"
        tree = ast.parse(init_path.read_text(encoding="utf-8"), filename=str(init_path))
        top_defs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        if "__getattr__" not in top_defs or "__dir__" not in top_defs:
            offenders.append(f"{pkg}: missing __getattr__ or __dir__")

        lazy_keys: Set[str] = set()
        all_names: List[str] = []
        for node in tree.body:
            # Disallow eager package-relative/src.* imports outside TYPE_CHECKING
            if isinstance(node, (ast.ImportFrom, ast.Import)):
                if isinstance(node, ast.ImportFrom) and (
                    node.level >= 1 or (node.module and node.module.startswith("src."))
                ):
                    offenders.append(f"{pkg}:{node.lineno}: eager runtime import {node.module}")
            if isinstance(node, ast.Try):
                offenders.append(f"{pkg}:{node.lineno}: try/except import swallowing in __init__.py")
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "_LAZY_EXPORTS":
                if isinstance(node.value, ast.Dict):
                    for k in node.value.keys:
                        if isinstance(k, ast.Constant) and isinstance(k.value, str):
                            lazy_keys.add(k.value)
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "_LAZY_EXPORTS" and isinstance(node.value, ast.Dict):
                        for k in node.value.keys:
                            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                                lazy_keys.add(k.value)
                    if isinstance(t, ast.Name) and t.id == "__all__" and isinstance(node.value, ast.List):
                        all_names = [
                            el.value
                            for el in node.value.elts
                            if isinstance(el, ast.Constant) and isinstance(el.value, str)
                        ]

        stale = sorted(set(all_names) - lazy_keys)
        if stale:
            offenders.append(f"{pkg}: __all__ names missing from _LAZY_EXPORTS: {stale}")

    assert offenders == [], f"Lazy __init__.py contract violations: {offenders}"


def test_intra_package_file_cycles_ratchet() -> None:
    """Prevent introducing new intra-package file-level 2-cycles beyond the known legacy baseline."""
    mod_set: Set[str] = set()
    for py in SRC_ROOT.rglob("*.py"):
        rel = py.relative_to(SRC_ROOT).with_suffix("")
        parts = list(rel.parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if len(parts) >= 2:
            mod_set.add("src." + ".".join(parts))

    file_adj: Dict[str, Set[str]] = defaultdict(set)
    for py, tree in _iter_src_trees():
        rel = py.relative_to(SRC_ROOT)
        spkg = _pkg_of(py)
        if spkg == "(root)":
            continue
        src_mod = "src." + ".".join(rel.with_suffix("").parts)
        if src_mod.endswith(".__init__"):
            continue
        for node in ast.walk(tree):
            target_mod = None
            if isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module and node.module.startswith(f"src.{spkg}."):
                    target_mod = node.module
                elif node.level >= 1:
                    base = list(rel.parent.parts)
                    for _ in range(node.level - 1):
                        if base:
                            base.pop()
                    if node.module:
                        target_mod = "src." + ".".join(base + [node.module])
            if target_mod and target_mod in mod_set and target_mod != src_mod:
                file_adj[src_mod].add(target_mod)

    found_cycles: Set[Tuple[str, str]] = set()
    for u, vs in file_adj.items():
        for v in vs:
            if u in file_adj.get(v, set()):
                found_cycles.add((min(u, v), max(u, v)))

    new_cycles = sorted(found_cycles - KNOWN_INTRA_PACKAGE_TWO_CYCLES)
    assert new_cycles == [], f"New intra-package file 2-cycles detected: {new_cycles}"


