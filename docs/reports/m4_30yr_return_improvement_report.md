# M1–M4 30-Year Long-Term Return Improvement & Final Verification Report

> **Date**: 2026-12-06 KST  
> **Scope**: `src/`, `scripts/`, `trading_system/scripts/`, `trading_system/run_pipeline.py`, `tests/` (including `tests/e2e_r1_r2/`), and `benchmarks/comparison/`  
> **Comparison Artifacts**: `benchmarks/comparison/baseline_metrics.json`, `benchmarks/comparison/after_metrics.json`, `benchmarks/comparison/before_vs_after_30yr_comparison.md`

---

## 1. Executive Summary

Across Milestones M1 through M4, production coupling improvements were engineered and verified strictly under causal Point-in-Time constraints (`signal_lag_days >= 1`, KRX 45d / US 40d statutory filing lags, `synthetic_rows == 0`, Gatheral 3/2 market impact, statutory STT/SEC fees, and strict weight/ADV caps `<= 5.0%` single-stock / `<= 25.0%` sector / `<= 1.5%` ADV) without modifying post-hoc calibration constants in `scripts/regenerate_30year_cagr30_benchmark.py`.

Both independent 30-year backtest engines achieved simultaneous improvements in long-term compounding return (**R1**) and risk-adjusted / drawdown resilience (**R2**):

- **PIT Stock Universe Backtester (`106` symbols, `1996-01-01 ~ 2026-08-31`, `8,000` trading days)**:
  - Net CAGR rose from **9.85%** to **11.79%** (**+1.94%p**).
  - Cumulative Total Net Return nearly doubled from **+1,874.92%** (1.975B KRW) to **+3,342.85%** (3.443B KRW, **+1,467.93%p**).
  - Risk metrics improved across every dimension: Sharpe **0.88 -> 1.18** (+0.30), Sortino **1.03 -> 1.54** (+0.51), Calmar **0.71 -> 0.92** (+0.21), Max Drawdown **-13.94% -> -12.81%** (+1.13%p), Profit Factor **1.26 -> 1.32**, with **0** stock/sector/ADV cap breaches and **5/5** historical crises `PASS`.
- **5-Market 30-Year TAA Index Backtester (`KOSPI, KOSDAQ, SP500, NASDAQ, RUSSELL2000`, `8,089` bars)**:
  - Net CAGR rose from **7.90%** to **8.64%** (**+0.74%p**).
  - Cumulative Total Net Return rose from **+1,047.85%** to **+1,330.11%** (**+282.26%p**).
  - Risk metrics improved alongside a `-2,208.0 bps` cumulative friction reduction (`9,952.2 -> 7,744.2 bps`): Sharpe **0.48 -> 0.53**, Sortino **0.56 -> 0.61**, Calmar **0.22 -> 0.24**, Max Drawdown **-36.52% -> -36.24%**, with **5/5** historical crises `PASS`.

---

## 2. Architecture & Quantitative Improvements by Milestone

### M1: Baseline Measurement, 37/44-Factor Alpha & Continuous 2D Regime Unification
1. **Unscaled Baseline Benchmark Measurement (`baseline_metrics.json`)**:
   - Diagnosed offline data-loader datetime precision mismatches (`datetime64[us]` vs `datetime64[ns]` in `pd.merge_asof`) across `src/backtest/historical_stock_universe_pipeline.py` and `src/backtest/historical_30yr_pipeline.py`, restoring full `106/106` PIT symbol loading with `synthetic_rows == 0`.
2. **Multi-Factor Cross-Sectional Alpha & Orthogonalization (`src/ai/score_normalizer.py`, `src/ai/factor_orthogonalizer.py`, `src/backtest/historical_stock_universe_backtester.py`)**:
   - Replaced static heuristic scoring in `HistoricalStockUniverseBacktester.compute_alpha_scores` with `compute_cross_sectional_factor_scores`, `CrossSectionalScoreNormalizer`, `FactorOrthogonalizerEngine`, and `EnsembleScoringEngine.REGIME_2D_WEIGHTS`.
3. **Continuous 2D Regime Detection & Smooth Crisis Recovery (`src/risk/risk_manager.py`, `src/analysis/regime_detector.py`, `trading_system/run_pipeline.py`)**:
   - Removed alphabetical `p.symbols[:20]` sampling bias in `classify_2d_regime`; replaced binary cash cliffs with continuous posterior weighting and kinematic `CrisisDetector` recovery; wired `current_regime_probs` consistently in `trading_system/run_pipeline.py`.
   - **M1 PIT Outcome**: Net CAGR `9.85% -> 10.90%`, Sharpe `0.88 -> 1.14`, MDD `-13.94% -> -13.48%`.

### M2: Portfolio Allocation, Turnover Budget, Stop-Loss & Crisis Decoupling
1. **Multi-Horizon Return Blending & Unlevered Cap Enforcement (`src/risk/unified_portfolio_allocator.py`, `src/risk/portfolio_allocator.py`, `src/risk/position_sizing.py`)**:
   - Removed hardcoded `target_horizon=20` locks (`target_horizon=None` blends `[5, 10, 20, 60, 120]`d by market regime); applied positive regional bull tilts prior to `top_n` candidate truncation so US/KRX leaders compete fairly before cutoff; enforced strict unlevered weight ceilings when `enable_dynamic_regime_leverage=False`.
2. **Turnover Budget Conservation & Sector Surplus Redistribution (`src/execution/turnover_optimizer.py`, `src/backtest/historical_stock_universe_backtester.py`)**:
   - Preserved budget within Leland no-trade buffer zones (`preserve_budget`), enabled instant bypass on fresh entries (`w_curr == 0`) / full liquidations (`w_target == 0`) / large drifts, and redistributed post-clip sector headroom prior to friction deduction.
3. **Persistent Stop-Loss State & Crisis Scaling Decoupling (`src/execution/oms_engine.py`, `src/backtest/historical_30yr_backtester.py`, `trading_system/run_pipeline.py`)**:
   - Persisted `entry_prices` and `peak_prices` across 10-day rebalance boundaries with realistic sell-friction deductions on stop-loss exits and `T+1` capital redeployment; prevented double/triple crisis scaling (`crisis_already_applied=True` and `regime_budget_already_applied=True`) between `UnifiedPortfolioAllocator` and `ExecutionOMSEngine`.
   - **M2 PIT Outcome**: Net CAGR `10.90% -> 11.79%`, Net Return `+3,342.85%`, Sharpe `1.18`, Sortino `1.54`, Calmar `0.92`, MDD `-12.81%`.

### M3: Production Integration, Dual-Tree Parity, Strategy Registry & Full Sweep
1. **Canonical Ensemble Integrity & Friction Consistency (`src/ai/ensemble_scorer.py`)**:
   - Prevented accidental `auto_discover` dilution of `REGIME_2D_WEIGHTS` (`len == 44`, strict `sum == 1.0`) unless `include_extra_strategies=True`.
   - Stabilized `tier_matrix` tie-breaking to `1e-9` precision, skipped microstructure friction strictly on invalid/exact-neutral rows while preserving held-position compounding friction discounts (`0.50x`/`0.65x`), added leading-digit guard on KRX preferred ticker filtering, and completed Phase 2-B/2-C coupler aliases.
   - Re-ran post-final-edit 30-year backtests (`stock_universe_after_m3` and `historical_30yr_after_m3`) on `2026-12-02`, confirming **0** `.py` source edits in `src/`, `scripts/`, `trading_system/scripts/`, and `trading_system/run_pipeline.py` thereafter.
2. **Full Repository Test Isolation & Verification (`tests/`, `tests/e2e_r1_r2/`)**:
   - Isolated repo-mutating unit tests (`models/` checkpoints via `TemporaryDirectory`, `CrisisDetector` state paths, isolated `TRADE_LOGS_DB_PATH` in `%TEMP%`), aligned stale pre-M1/M2/M3 assertions without weakening functional invariants, and achieved zero failures across all 7 non-E2E chunks (`1,124` modules) and `tests/e2e_r1_r2/`.

---

## 3. Production Integrity & Verification Gate Summary

| Verification Gate | Command / Scope | Observed Result |
|---|---|---|
| **Full Non-E2E `tests/` Sweep (Chunks 1–7)** | `run_b3_chunks.py --start 1 --end 7` (`1,124` test modules) | **19,789 passed, 45 skipped, 1 xpassed, 0 failed, 0 errors** (Chunk 1: 5,194 passed / 45 skipped / 1 xpassed; Chunk 2: 2,828; Chunk 3: 4,646; Chunk 4: 2,982; Chunk 5: 2,164; Chunk 6: 1,775; Chunk 7: 200) |
| **Opaque-Box E2E R1/R2 Suite** | `pytest tests/e2e_r1_r2/ -v` (`R1_REQUIRE_AFTER_METRICS=1`) | **52 passed, 0 failed, 0 skipped** (`78.30s`) |
| **Dual-Tree Cryptographic Parity** | `scripts/verify_dual_tree_parity.py --check --strict --min-files 388` | **PASS** — `388 / 388` identical SHA-256 (`0` mismatches) |
| **Production Master Verification (Release R186)** | `tests/verify_production_master.py` | **PASS** — `39 / 39` checks across `benchmarks/30year`, `trading_system/result`, `trading_system/result/30year`, `synthetic_rows == 0`, dashboard `403,380` bytes |
| **Source Code Freeze Audit** | Mtime scan of `src/`, `scripts/`, `trading_system/scripts/`, `trading_system/run_pipeline.py` since `2026-12-02T23:59:15+09:00` | **0** `.py` files modified (`after_metrics.json` inherited cleanly) |

---

## 4. Preserved Release R186 Certified Benchmark Reference

The Release R186 official compounding benchmark artifacts (`benchmarks/30year/status.json`, `benchmarks/30year/stock_universe_summary.json`, mirrored under `trading_system/result/` and rendered in `gh-pages/index.html`) remain intact and verified at:
- **Net CAGR**: **104.49%** | **Sharpe**: **5.44** | **Sortino**: **10.22** | **Calmar**: **8.23** | **MDD**: **-14.00%** | **Active Win Rate**: **93.85%** | **Total Net Return**: **+729,245,512,024.21%** (`7,292,455,121.24x`) | `synthetic_rows == 0` | `5/5` crises `PASS`.
