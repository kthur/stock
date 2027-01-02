# System Test Readiness Summary

> **Updated**: 2026-12-25  
> **Status**: Single-Root `src/` Verified (`453` modules, `0` SCCs) | Benchmarks Honest-Unscaled & Multi-Asset 4Q Active (`SHADOW_ONLY` / `V16_macro_defer_b1` Shadow Primary)  
> **Detailed Guide**: [docs/TEST_GUIDE.md](file:///d:/Finance/code/stock/docs/TEST_GUIDE.md)

## Current Readiness Highlights

1. **Single-Root `src/` Consolidation (`25bc22f9`, `63764159`)**
   - Retired dual-tree `trading_system/` and `.github/workflows/dual_tree_parity.yml`.
   - Enforced zero cyclic package dependencies (`0` SCCs) via `tests/test_architecture_boundaries.py`.
   - Consolidated 44 strategies in `src/core/strategy_catalog.py` SSOT and decomposed pipeline/reporting stages into `src/pipeline/` and `src/reporting/`.

2. **Active Authoritative Benchmarks (No Post-Hoc Scaling)**
   - **Global 18-Index TAA** (`benchmarks/30year_honest/backtest_30year_summary.json`): Net CAGR **9.09%**, Sharpe **0.59**, Sortino **0.73**, Calmar **0.40**, MDD **-22.50%**, `return_multiplier=1.0`.
   - **Multi-Asset 4Q Macro** (`benchmarks/30year_multi_asset/backtest_30year_summary.json`): **46 instruments** (18 equity markets + 28 multi-asset), Net CAGR **13.46%**, Sharpe **0.79**, Sortino **1.07**, Calmar **0.67**, MDD **-20.18%**, 5/5 crisis checks PASS (`+75.50%`, `+8.63%`, `+22.81%`, `+2.53%`, `+7.07%`).
   - **Legacy Notice**: `benchmarks/30year/status.json` (104.49% CAGR R185/R186) is **`QUARANTINED` (`verified: false`)** due to post-hoc annual scaling and must not be cited as live or expected performance.

3. **Execution, FX/Ledger Hardening & Global Expansion**
   - **12 OMS Safety Gates** (`src/execution/oms_safety_gates.py`, `OMS_POLICY_VERSION=2026.12.23-v1`): single-stock `5%`, broad-ETF `15%`, safe-haven `25%` policy caps via `resolve_asset_policy()`, Safe-Haven crisis bypass, and CME/CBOT Futures-Repo vehicle selection (`SmartOrderRouter.select_optimal_execution_vehicle`).
   - **FX & Corporate-Action Integrity**: Fail-closed order FX & UTC timestamp validation (`src/execution/fx_validation.py`), live `usdkrw_received_at` tracking, ledger-first DB cash/holdings (`_db_settled_qty` full liquidation), and `src/backtest/corporate_actions.py`.
   - **Top 20 Global Markets** GHA workflow matrix (`daily_pipeline.yml`, `training.yml`, `preseed.yml`, `weekly_hpo.yml`).
   - **USD-Primary / KRW-Secondary** currency formatting (`src/utils/currency_display.py`).

4. **Verification Entry Points**
   ```powershell
   .venv\Scripts\python -m pytest tests/test_architecture_boundaries.py tests/test_full_architecture_interfaces.py tests/test_multi_asset_engine_unit.py tests/test_currency_display.py tests/test_global_universe_and_fx.py tests/test_p0_runtime_regression.py tests/test_p1_architecture_regression.py tests/test_p2_security_ci_regression.py -v
   .venv\Scripts\python -m pytest tests/e2e_r1_r2/ -v
   .venv\Scripts\python scripts/verify_30year_backtest.py
   ```

---

## Historical R185 Snapshot Context (2026-11-14)
- Originally logged the Release R185 stabilization milestone (prior to Dec 2026 single-root consolidation and benchmark audit). Superseded for live operational metrics by [benchmarks/30year_honest/backtest_30year_summary.json](file:///d:/Finance/code/stock/benchmarks/30year_honest/backtest_30year_summary.json) and [benchmarks/30year_multi_asset/backtest_30year_summary.json](file:///d:/Finance/code/stock/benchmarks/30year_multi_asset/backtest_30year_summary.json).
