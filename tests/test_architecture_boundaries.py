"""Architectural boundary and hygiene guardrails enforced over `src/` AST."""

from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Set, Tuple

SRC_ROOT = Path(__file__).resolve().parent.parent / "src"

LAYER_ORDER: Dict[str, int] = {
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
    "web": 10,
}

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
                        # Only allow optional missing-wheel fallbacks (torch / stable_baselines3) in root src/__init__.py
                        key_ok = False
                        if rel == "__init__.py" and isinstance(target.slice, ast.Constant) and isinstance(target.slice.value, str):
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

