# Test Infrastructure Overview

> **Updated**: 2026-12-25 (Single-Root `src/` Architecture — Historical R185 Baseline Archived Below)

## Current Test Infrastructure (`tests/` + `.github/workflows/ci.yml`)

- **Single-Root Structure**: All production code resides under `src/` (`453` Python modules), with all test suites unified under `tests/` (`1,155` `test_*.py` modules + `tests/e2e_r1_r2/`). Legacy `trading_system/` and `.github/workflows/dual_tree_parity.yml` have been retired (`25bc22f9`, `63764159`).
- **Architectural Boundary Enforcement**: `tests/test_architecture_boundaries.py` validates zero package cycles (`0` SCCs) and `0` upward layer violations across the `src/` DAG.
- **CI Quality Gates (`.github/workflows/ci.yml`)**: Installs `duckdb` alongside test deps and runs `ruff`, `mypy`, `bandit`, `pip-audit`, architecture boundary checks, and scoped regression suites.
- **Key Domain Verification Suites**:
  - `tests/test_architecture_boundaries.py` & `tests/test_full_architecture_interfaces.py`
  - `tests/test_multi_asset_engine_unit.py` (4-Quadrant Macro + 46-asset sleeve risk parity + calm contango vol water-fill)
  - `tests/test_currency_display.py` & `tests/test_global_universe_and_fx.py` (USD-primary / KRW-secondary formatting, 18 equity markets)
  - `tests/test_return_improvement_v3.py` .. `tests/test_return_improvement_v17.py` & `tests/test_backtester_reliability.py` (FX validation, corporate-action settlement, OMS open-order netting, `_db_settled_qty` full liquidation, SEC US-54 PIT, `V16_macro_defer_b1`)
  - `tests/test_p0_runtime_regression.py`, `tests/test_p1_architecture_regression.py`, `tests/test_p2_security_ci_regression.py`
  - `tests/test_benchmark_honesty_regression.py` (enforces quarantine of post-hoc scaled `benchmarks/30year/` and integrity of `benchmarks/30year_honest/` & `benchmarks/30year_multi_asset/`)
  - `tests/e2e_r1_r2/` (52 end-to-end tests)
- **Quick Execution**:
  ```powershell
  .venv\Scripts\python -m pytest tests/test_architecture_boundaries.py tests/test_full_architecture_interfaces.py tests/test_p0_runtime_regression.py tests/test_p1_architecture_regression.py tests/test_p2_security_ci_regression.py -v
  ```

---

## Historical Note: Release R185 Baseline (2026-11-14)
- Earlier R185 documentation tracked a 130-test production baseline prior to the Dec 2026 single-root consolidation (`25bc22f9`), monolith decomposition (`63764159`), and benchmark honesty audit (`81699552`). See [TEST_GUIDE.md](file:///d:/Finance/code/stock/docs/TEST_GUIDE.md) for current verification procedures.
