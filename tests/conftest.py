"""
Global Pytest fixtures for the Stock Trading System test suite.
"""
import sys
import pytest
from pathlib import Path

# Add project root to sys.path (strictly ahead of trading_system/ so `trading_system` resolves as a package)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_TRADING_SYS = _PROJECT_ROOT / "trading_system"
if str(_TRADING_SYS) not in sys.path:
    sys.path.insert(0, str(_TRADING_SYS))
if str(_PROJECT_ROOT) in sys.path:
    sys.path.remove(str(_PROJECT_ROOT))
sys.path.insert(0, str(_PROJECT_ROOT))


@pytest.fixture
def temp_db_path(tmp_path):
    """Provides a temporary SQLite database path for isolated database tests."""
    return str(tmp_path / "test_stock_prices.db")


@pytest.fixture
def temp_model_dir(tmp_path):
    d = tmp_path / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


@pytest.fixture
def synthetic_regression_data():
    import numpy as np
    import pandas as pd
    np.random.seed(42)
    n = 100
    X = pd.DataFrame({
        'feature_1': np.random.randn(n),
        'feature_2': np.random.randn(n),
        'feature_3': np.random.randn(n),
    })
    y = pd.Series(2.0 * X['feature_1'] - 1.0 * X['feature_2'] + np.random.randn(n) * 0.1)
    return X, y


@pytest.fixture
def synthetic_surge_data():
    import numpy as np
    import pandas as pd
    np.random.seed(42)
    n = 100
    X = pd.DataFrame({
        'ret_1d': np.random.randn(n),
        'vol_20d': np.abs(np.random.randn(n)),
        'rsi_14': np.random.uniform(30, 70, size=n),
    })
    y = pd.Series((np.arange(n) % 2).astype(int))
    return X, y


@pytest.fixture
def synthetic_prices_dict():
    import numpy as np
    import pandas as pd
    np.random.seed(42)
    n = 250
    dict_prices = {}
    for sym in ["AAPL", "MSFT", "GOOGL", "005930", "000660"]:
        dates = pd.date_range("2025-01-01", periods=n, freq="D")
        returns = np.random.normal(0.0005, 0.015, size=n)
        price_paths = 100.0 * np.exp(np.cumsum(returns))
        high = price_paths * (1 + np.abs(np.random.normal(0, 0.005, size=n)))
        low = price_paths * (1 - np.abs(np.random.normal(0, 0.005, size=n)))
        volume = np.random.randint(100000, 1000000, size=n)

        df = pd.DataFrame({
            "Open": price_paths,
            "High": high,
            "Low": low,
            "Close": price_paths,
            "Volume": volume
        }, index=dates)
        dict_prices[sym] = df
    return dict_prices


@pytest.fixture
def mock_ohlcv_df():
    """Provides a standard mock OHLCV pandas DataFrame for unit tests."""
    import numpy as np
    import pandas as pd
    dates = pd.date_range(end=pd.Timestamp.now(), periods=100, freq='D')
    np.random.seed(42)
    prices = 100.0 + np.cumsum(np.random.randn(100) * 0.5)
    df = pd.DataFrame({
        'Open': prices + np.random.randn(100) * 0.1,
        'High': prices + 1.0,
        'Low': prices - 1.0,
        'Close': prices,
        'Volume': np.random.randint(1000, 10000, size=100)
    }, index=dates)
    return df


@pytest.fixture(autouse=True)
def _isolate_global_runtime_state(tmp_path, monkeypatch):
    """Isolate kill-switch, daemon state, and trade_logs DB from repo root during tests."""
    import os
    from pathlib import Path

    ks_dir = tmp_path / "runtime_state"
    ks_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DAEMON_STATE_PATH", str(ks_dir / "daemon_state.json"))
    if not os.environ.get("TRADE_LOGS_DB_PATH"):
        monkeypatch.setenv("TRADE_LOGS_DB_PATH", str(ks_dir / "trade_logs.db"))

    try:
        from src.execution import kill_switch
        monkeypatch.setattr(kill_switch, "KILL_SWITCH_FILE", ks_dir / "KILL_SWITCH")
        monkeypatch.setattr(kill_switch, "WORKSPACE_KILL_SWITCH_FILE", ks_dir / "WORKSPACE_KILL_SWITCH")
        monkeypatch.setattr(kill_switch, "STATE_FILE", ks_dir / "kill_switch_state.json")
    except Exception:
        pass

    yield

    # Clean up dummy namespace-less ModuleType('trading_system') injected by legacy sys.modules shims
    # (e.g., src/core/simd_lob_matching_core.py) so subsequent package imports resolve cleanly.
    import types
    for _mod_name in ("trading_system", "trading_system.src"):
        _mod_obj = sys.modules.get(_mod_name)
        if (
            type(_mod_obj) is types.ModuleType
            and getattr(_mod_obj, "__spec__", None) is None
            and not hasattr(_mod_obj, "__path__")
        ):
            sys.modules.pop(_mod_name, None)


@pytest.fixture(scope="module", autouse=True)
def _protect_shared_repo_reports(request):
    """Snapshot and restore shared benchmark/dashboard artifacts if a test module mutates them."""
    import os
    from pathlib import Path

    repo_root = Path(__file__).resolve().parent.parent
    protected_dirs = [
        repo_root / "benchmarks",
        repo_root / "docs",
        repo_root / "reports",
        repo_root / "gh-pages",
        repo_root / "trading_system" / "gh-pages",
        repo_root / "trading_system" / "reports",
        repo_root / "trading_system" / "result",
    ]
    protected_files = [
        repo_root / "data" / "optimized_params.json",
        repo_root / "data" / "strategy_comparison.json",
    ]
    snapshots = {}
    preexisting = set()
    for p in protected_files:
        if p.exists() and p.is_file():
            preexisting.add(p)
            try:
                snapshots[p] = (p.stat().st_mtime_ns, p.read_bytes())
            except OSError:
                pass
    for base_dir in protected_dirs:
        if not base_dir.exists():
            continue
        for p in base_dir.rglob("*"):
            if p.is_file():
                preexisting.add(p)
                try:
                    snapshots[p] = (p.stat().st_mtime_ns, p.read_bytes())
                except OSError:
                    pass

    yield

    for p in protected_files:
        if p.exists() and p.is_file() and p not in preexisting:
            try:
                p.unlink()
            except OSError:
                pass
    for base_dir in protected_dirs:
        if not base_dir.exists():
            continue
        for p in list(base_dir.rglob("*")):
            if p.is_file() and p not in preexisting:
                try:
                    p.unlink()
                except OSError:
                    pass
    for p, (orig_mtime_ns, orig_bytes) in snapshots.items():
        try:
            if (not p.exists()) or p.read_bytes() != orig_bytes:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(orig_bytes)
                os.utime(p, ns=(orig_mtime_ns, orig_mtime_ns))
        except OSError:
            pass


@pytest.fixture(scope="module", autouse=True)
def _guard_repo_models_immutable(request):
    """Verify tests do not add, remove, or mutate files under repo models/ or trading_system/models/."""
    import os
    from pathlib import Path

    repo_root = Path(__file__).resolve().parent.parent
    model_dirs = [
        repo_root / "models",
        repo_root / "trading_system" / "models",
    ]

    def _scan_dir(d: Path):
        state = {}
        if not d.exists():
            return state
        with os.scandir(d) as it:
            for entry in it:
                if entry.is_file(follow_symlinks=False):
                    st = entry.stat(follow_symlinks=False)
                    state[entry.name] = (st.st_mtime_ns, st.st_size)
        return state

    before = {str(d): _scan_dir(d) for d in model_dirs}
    yield
    after = {str(d): _scan_dir(d) for d in model_dirs}

    diffs = []
    for d_str, b_map in before.items():
        a_map = after.get(d_str, {})
        added = sorted(set(a_map) - set(b_map))
        removed = sorted(set(b_map) - set(a_map))
        changed = sorted(k for k in (set(a_map) & set(b_map)) if a_map[k] != b_map[k])
        if added or removed or changed:
            diffs.append(
                f"{d_str}: added={added[:5]} (n={len(added)}), "
                f"removed={removed[:5]} (n={len(removed)}), "
                f"changed={changed[:5]} (n={len(changed)})"
            )
    if diffs:
        pytest.fail(
            f"Test module {request.node.name} mutated repo model directory: " + "; ".join(diffs)
        )


