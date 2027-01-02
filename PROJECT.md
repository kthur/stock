# Project: Single-Root Institutional Architecture, 44-Strategy Expansion, Multi-Asset 4Q Macro & Benchmark Integrity (2027-01-02)

## Architecture
The system operates as an institutional multi-factor, multi-asset quantitative trading and execution platform covering **5 core markets (3,379 symbols across KOSPI, KOSDAQ, KONEX, S&P 500, NASDAQ, RUSSELL 2000)**, a **Top 20 global markets GHA workflow matrix**, and a **46-instrument Multi-Asset 4-Quadrant Macro engine (18 equity markets + 28 multi-asset sleeves)**. It runs in a **Single-Root `src/` architecture** (`484` Python files across `18` subpackages; **0 package SCCs / 0 upward DAG violations / 0 intra-package file 2-cycles / 13/13 PEP 562 lazy packages**, enforced by `tests/test_architecture_boundaries.py` after `aa36b526`):
1. `src/core/strategy_catalog.py` & `src/core/`: Single Source of Truth (`STRATEGY_CATALOG`) managing 44 registered strategy engines, including the 6 expanded candidate alpha factor engines (`SM-01`, `MF-01`, `AD-04`, `FM-01`, `SM-05`, `FM-02`) subclassing `BaseStrategyEngine` and decorated with `@register_strategy(StrategyMeta(...))` producing continuous scores bounded in `[0.05, 0.95]` with neutral baseline `0.50`:
   - `SM-01`: `StealthAccumulationEngine` (`stealth_accumulation.py`, `stealth_accumulation_score`)
   - `MF-01`: `VPINToxicityEngine` (`vpin_toxicity.py`, `vpin_toxicity_score`)
   - `AD-04`: `MacroStressSpilloverEngine` (`macro_stress_spillover.py`, `macro_stress_spillover_score`)
   - `FM-01`: `SUESURDecayEngine` (`sue_sur_decay.py`, `sue_sur_decay_score`)
   - `SM-05`: `SentimentDivergenceEngine` (`sentiment_divergence.py`, `sentiment_divergence_score`)
   - `FM-02`: `FCFVelocityEngine` (`fcf_velocity.py`, `fcf_velocity_score`)
2. `src/pipeline/strategy_executor.py`: Parallel evaluation via `ThreadPoolExecutor`, `STRATEGY_SCORE_COLUMNS` updated to 44 strategies, `StrategySpec` definitions with exception isolation and fallback handling, and atomic prediction report generation.
3. `src/ai/ensemble_scorer.py`: Strategy catalog expansion to 44 strategies, assignment to `ALPHA_HORIZON_TIERS`, recalibration of `REGIME_WEIGHTS` and `REGIME_2D_WEIGHTS` strictly summing to `1.0000` across all regimes, dynamic score normalization and PCA-ZCA whitening.
4. `src/backtest/historical_stock_universe_backtester.py`: Integration of 44 canonical score columns, closed-form causal historical proxies using strictly past data ($T-1$), zero synthetic row injection (`synthetic_rows == 0`).
5. Single-root consolidation & zero-cycle DAG (`25bc22f9`, `63764159`): Retired legacy `trading_system/` dual-tree and `.github/workflows/dual_tree_parity.yml`; decomposed pipeline (`src/pipeline/`) and reporting (`src/reporting/`, `src/report_multipage.py`), enforcing `0` SCCs via `tests/test_architecture_boundaries.py`.
6. Multi-Asset 4-Quadrant Macro & CME/CBOT execution (`450a07be`, `e9cefe1a`, `7452b475`, `3ae13ae3`~`9c8bc29a`): `FourQuadrantMacroEngine` (`Q1~Q4`, 7 sleeves, `46` instruments, `_apply_diversified_vol_waterfill`, `max_scale=1.38`), CME/CBOT Futures-Repo vehicle routing (`SmartOrderRouter.select_optimal_execution_vehicle`), 12 OMS Safety Gates (`oms_safety_gates.py`, `OMS_POLICY_VERSION="2026.12.23-v1"`, `resolve_asset_policy` 5%/15%/25%), fail-closed FX validation (`fx_validation.py`), corporate-action delisting settlement (`corporate_actions.py`), and USD-primary / KRW-secondary currency formatting (`src/utils/currency_display.py`).

## Feature Inventory
| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| 1 | SM-01 Stealth Accumulation | Barclay-Warner medium-tier trade clustering with 10d exponential drift | M1 | Feasibility §2.2 |
| 2 | MF-01 Order Flow Toxicity | Volume-clock adverse selection (VPIN) with BVC volume splitting and crisis de-risking | M1 | Feasibility §2.1 |
| 3 | AD-04 Macro Stress Spillover | Cross-currency FX basis swap acceleration, 5Y sovereign CDS velocity, and stress beta firewall | M1 | Feasibility §2.4 |
| 4 | FM-01 SUE/SUR Memory Decay | 4-quarter SUE & SUR exponential memory decay kernel with statutory filing lag | M1 | Feasibility §2.3 |
| 5 | SM-05 Sentiment Divergence | Retail vs Institutional net flow spread interacted with 14d RSI overextension | M1 | Feasibility §2.2 |
| 6 | FM-02 FCF Yield Velocity/Accel | Floored EV ($EV \ge 0.20 \text{MCAP}$), 1st derivative (velocity) & 2nd derivative (acceleration) of FCF yield | M1 | Feasibility §2.3 |
| 7 | Strategy Executor Integration | Concurrent execution of 44 strategies in `AlphaStrategyExecutor` with `StrategySpec` entries | M1 | Architecture Survey |
| 8 | Prediction Reporter & Disk Output | Atomic text prediction reports and per-market partitions (`<name>_<market>.txt`) | M1 | Architecture Survey |
| 9 | Ensemble Scorer & Regime Weights | 44 strategies across 3 horizon tiers, `REGIME_2D_WEIGHTS` summing strictly to 1.0000 | M1 | Architecture Survey |
| 10 | Strategy Coverage & Orthogonalizer | Dynamic strategy discovery in `StrategyCoverageAnalyzer` and PCA-ZCA whitening | M1 | Architecture Survey |
| 11 | 30-Year Backtester Causal Proxies | Closed-form causal proxies strictly up to $T-1$, `CANONICAL_37_COLUMNS` expanded to 44 | M1 | Architecture Survey |
| 12 | 30-Year Benchmark Walk-Forward (Honest + Multi-Asset 4Q) | Official unscaled runs (`lookahead_check_status=PASS` 9/9 cuts): Global 18-Index TAA (`benchmarks/30year_honest/`: Net CAGR `9.09%`, Sharpe `0.59`, MDD `-22.50%`), Multi-Asset 4Q (`benchmarks/30year_multi_asset/`: KRW `1.45×` CD91 `14.39%` / SR `0.80` / MDD `-23.28%`; USD `1.00×` `10.82%` / SR `0.89`; No-FX `1.00×` `11.04%` / SR `0.92`), M1–M4 PIT (`12.67%` / `8.90%`). *(Legacy scaled `benchmarks/30year/status.json` is `QUARANTINED`, `verified=false`.)* | M1–M6 | Benchmark Survey / Honesty Audit |
| 13 | Single-Root `src/` & 0-SCC Monolith Decomposition | Retired `trading_system/` dual-tree and `dual_tree_parity.yml`; decomposed `src/pipeline/`, `src/reporting/`, `strategy_catalog.py` (44 SSOT), `0` SCCs enforced by AST boundary tests (`25bc22f9`, `63764159`) | M5 | Architecture Boundaries |
| 14 | Global Top 20, 4Q Macro, OMS/FX/Delisting Hardening & USD Display | Top 20 market matrix GHA (`daily_pipeline.yml`, `training.yml`), `_apply_diversified_vol_waterfill`, `resolve_asset_policy` (`2026.12.23-v1`: 5%/15%/25%), fail-closed FX (`fx_validation.py`), `corporate_actions.py`, 2-phase `SELL→BUY` W6 `0/60`, V3–V17 (`V16_macro_defer_b1` `SHADOW_ONLY`) | M5–M6 | Global, Multi-Asset & Execution Hardening |
| 15 | Unit, E2E, Honesty, Return-Improvement & Architecture Suites | `1,155` `test_*.py` suites + `4` `tests/e2e_r1_r2/` modules (`ci.yml` + `duckdb`; `test_architecture_boundaries.py`, `test_multi_asset_engine_unit.py`, `test_benchmark_honesty_regression.py`, `test_return_improvement_v3..v17.py`, `test_p0..p2_*`) | M1–M6 | CI / Verification Suite |

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| M1 | 6 Candidate Alpha Factors Implementation, Integration & Causal Proxies | Full implementation of SM-01, MF-01, AD-04, FM-01, SM-05, FM-02, pipeline/ensemble integration (44 strategies), causal T-1 backtest proxies, and unit/E2E verification | none | DONE |
| M5 | Single-Root Consolidation, Zero-Cycle DAG, Multi-Asset 4Q & Honest Benchmarks | Retired `trading_system/`, quarantined post-hoc scaled R186 (`81699552`), added 4Q Macro + 46-asset engine (`13.46%` CAGR after `7452b475`) + CME/CBOT routing (`450a07be`), USD display (`fd0e32b9`), 0-SCC decomposition (`63764159`) | M1 | DONE |
| M6 | V3–V17 Return Improvement, Fail-Closed OMS/FX, Delisting & PIT Universe | `fx_validation.py` + `market_data_loader.py` `usdkrw_received_at`, `corporate_actions.py`, `OMS_POLICY_VERSION="2026.12.23-v1"`, `oms_engine.py` `_db_settled_qty` / 2-phase `SELL→BUY` (W6 `0/60`), SEC US-54 (`54/54`), OpenDART collector, `36` research modules (`V16_macro_defer_b1`) | M5 | SHADOW_ONLY (`live_promotion=BLOCKED`) |

## Interface Contracts
### 1. Alpha Factor Engines (`src/core/`)
- Base class: `BaseStrategyEngine` (`src/core/base_strategy.py`)
- Decorator: `@register_strategy(StrategyMeta(...))` (`src/core/strategy_registry.py`)
- Methods:
  - `compute_scores(prices_dict, fundamentals_dict=None, indicators_df=None, **kwargs) -> pd.DataFrame / ScoreDataFrame`
  - `calculate_scores(symbols=None, prices_dict=None, **kwargs) -> pd.DataFrame`
- Score Column & Values:
  - `stealth_accumulation_score` $\in [0.05, 0.95]$, baseline $0.50$
  - `vpin_toxicity_score` $\in [0.05, 0.95]$, baseline $0.50$
  - `macro_stress_spillover_score` $\in [0.05, 0.95]$, baseline $0.50$
  - `sue_sur_decay_score` $\in [0.05, 0.95]$, baseline $0.50$
  - `sentiment_divergence_score` $\in [0.05, 0.95]$, baseline $0.50$
  - `fcf_velocity_score` $\in [0.05, 0.95]$, baseline $0.50$
- Output text files:
  - `stealth_accumulation_predictions.txt`
  - `vpin_toxicity_predictions.txt`
  - `macro_stress_spillover_predictions.txt`
  - `sue_sur_decay_predictions.txt`
  - `sentiment_divergence_predictions.txt`
  - `fcf_velocity_predictions.txt`

### 2. Strategy Executor (`src/pipeline/strategy_executor.py`)
- `STRATEGY_SCORE_COLUMNS`: Contains all 44 active strategy keys mapped to score columns.
- `_build_default_strategy_specs()`: 44 `StrategySpec` definitions with evaluator closures.
- Exception isolation: Any failing strategy is caught, logged, and filled via `_ensure_complete_strategy_df` with neutral/momentum fallback.

### 3. Ensemble Scorer (`src/ai/ensemble_scorer.py`)
- `ALPHA_HORIZON_TIERS`:
  - `slow`: 14 strategies (added `sue_sur_decay`, `fcf_velocity`)
  - `medium`: 21 strategies (added `stealth_accumulation`, `sentiment_divergence`)
  - `fast`: 9 strategies (added `vpin_toxicity`, `macro_stress_spillover`)
  - Total: 44 strategies
- `REGIME_WEIGHTS` and `REGIME_2D_WEIGHTS`:
  - Reallocated across 44 strategies such that $\sum_{i=1}^{44} w_i = 1.0000$ strictly for every regime.
- `calculate_ensemble_score()` & `combine_predictions()`: Accepts 44 strategy DataFrames, performs cross-sectional score normalization, and PCA-ZCA whitening.

### 4. Backtester (`src/backtest/historical_stock_universe_backtester.py`)
- `CANONICAL_37_COLUMNS` / `CANONICAL_44_COLUMNS`: Contains all 44 strategy score columns.
- `compute_cross_sectional_factor_scores()`: Computes causal historical proxies strictly up to $T-1$, guaranteeing `synthetic_rows == 0`.

### 5. Benchmark Performance Guardrails
- **Authoritative Unscaled Global TAA (`benchmarks/30year_honest/backtest_30year_summary.json`)**:
  - `synthetic_rows: 0`, `return_multiplier: 1.0`, `return_provenance: "raw_simulation_no_post_hoc_scaling"`
  - Net CAGR `9.09%`, Sharpe `0.59`, Sortino `0.73`, Calmar `0.40`, MDD `-22.50%`, Win Rate `61.77%` (`18` indices, `8,132` trading days)
- **Authoritative Multi-Asset 4Q Macro (`benchmarks/30year_multi_asset/backtest_30year_summary.json`, `8,000` weekday bars, `lookahead_check_status=PASS` 9/9 cuts)**:
  - `KRW 1.45× (CD91)`: Net CAGR `14.39%`, Vol `15.93%`, Sharpe `0.80`, MDD `-23.28%` (`ex_1997` `12.08%`, `since_2000` `11.30%`, `since_2007` `11.88%`)
  - `USD 1.00×`: Net CAGR `10.82%`, Vol `9.81%`, Sharpe `0.89`, MDD `-18.13%`* (`benchmarks/30year_multi_asset_usd1x/`)
  - `Local No-FX 1.00×`: Net CAGR `11.04%`, Vol `9.67%`, Sharpe `0.92`, MDD `-20.83%` (`benchmarks/30year_multi_asset_nofx/`)
- **Quarantined Legacy (`benchmarks/30year/status.json`)**:
  - Marked `QUARANTINED` (`verified: false`) due to post-hoc annual scaling; **must not** be used for live allocation or official reporting.

### 6. Execution, FX & Delisting Integrity Contracts (`3ae13ae3` ~ `9c8bc29a`)
- `src/execution/fx_validation.py` (`validate_order_fx_record`): Fail-closed UTC ordering (`observed_at <= received_at <= decision_at`), `max_age_days=7.0`, `max_deviation_ratio=0.20`, JPY 100-unit quote handling; fed live `usdkrw_received_at` from `src/pipeline/market_data_loader.py`.
- `src/execution/oms_safety_gates.py` (`OMSSafetyGatekeeper.resolve_asset_policy`): `OMS_POLICY_VERSION = "2026.12.23-v1"` separating Single Equity (`5%`), Broad ETF (`15%`), and Safe-Haven (`25%`) caps.
- `src/execution/oms_engine.py`: Ledger-first DB cash/holdings, open-order netting, `_db_settled_qty` full-liquidation BUY-side bug fix, and 2-phase `SELL→BUY` execution (W6 `0/60` violations).
- `src/backtest/corporate_actions.py` (`resolve_delisting_settlement`): Merger exchange ratios, `recovery_rate`, `terminal_loss_pct`, and `DELAYED_RECEIVABLE` modeling; `SHADOW_ONLY=True` / `live_promotion=BLOCKED` until `DART_API_KEY`, paid delisted OHLCV, and 60-day frozen shadow pass (`docs/V17_RESULTS.md`).

## Code Layout
- `src/core/`: `strategy_catalog.py` (44-strategy SSOT) and quantitative feature engines (`cross_market_micro_momentum.py`, `stealth_accumulation.py`, `vpin_toxicity.py`, `macro_stress_spillover.py`, `sue_sur_decay.py`, `sentiment_divergence.py`, `fcf_velocity.py`, etc.)
- `src/pipeline/`: Decomposed pipeline stages (`strategy_executor.py`, `prediction_reporter.py`, `market_data_loader.py`, `ensemble_risk_stage.py`, `portfolio_oms_stage.py`, `post_pipeline_reporting.py`, `system_factory.py`)
- `src/ai/`: Ensemble engine (`ensemble_scorer.py`, V3 §8.4 explicit bps contract), cross-sectional normalizer (`score_normalizer.py`), factor orthogonalizer (`factor_orthogonalizer.py`), factor suppression (`factor_suppression.py` w/ lazy symbol resolver hook), and `_compat/` (isolated Phase compat/wrapper modules)
- `src/analysis/`: 4Q macro regime engine (`regime_detector.py`), strategy coverage analyzer (`coverage_analyzer.py`), portfolio optimizer (`portfolio_optimizer.py`)
- `src/backtest/`: Explicit package (`__init__.py`), multi-asset 4Q engine (`multi_asset_engine.py`), corporate-action delisting (`corporate_actions.py`), 30-year backtester (`historical_stock_universe_backtester.py`, `historical_stock_universe_pipeline.py`)
- `src/execution/`: `oms_engine.py`, `oms_safety_gates.py` (`OMS_POLICY_VERSION="2026.12.23-v1"`), `fx_validation.py`, `smart_order_router.py` (CME/CBOT Futures-Repo routing)
- `src/risk/`: `allocator_math.py` (shared horizon & tail-covariance leaf module), `portfolio_allocator.py`, `unified_portfolio_allocator.py`, and `_compat/` (isolated Phase compat/wrapper modules)
- `src/reporting/`: Modularized dashboard/benchmark generators (`benchmarks.py`, `context.py`, `parsers.py`, `scripts.py`, `styles.py`, `templates.py`, `multipage_{catalog,styles,chrome,market}.py`, plus slim 239L facade `src/report_multipage.py`)
- `src/utils/`: Shared utilities including USD-primary / KRW-secondary formatting (`currency_display.py`) and `BYPASS_TORCH=1` mock installer (`torch_fallback.py`)
- `scripts/demos/`: 5 standalone demo scripts (relocated out of `src/demos/` in `aa36b526`)
- `scripts/research_return_improvement/`: `36` modules covering Portfolio Return Improvement V3–V17 (`run_v16_multi_horizon.py`, `run_v17_audit.py`, `collect_dart_pit.py`, `collect_sec_edgar_pit.py`, `live_shadow_reconciliation.py`, etc.)
- `benchmarks/`: `30year_honest/` (18-index TAA), `30year_multi_asset/` (46-asset 4Q Macro), `comparison/` (M1–M4 PIT), and quarantined legacy `30year/` (`QUARANTINED`)
- `result/` & `gh-pages/`: Single-root production outputs and 7-page static dashboard (`index.html`)
- `tests/`: Unified regression suites (`1,155` `test_*.py` modules + `4` `tests/e2e_r1_r2/` suites, `test_architecture_boundaries.py`, `test_multi_asset_engine_unit.py`, `test_currency_display.py`, `test_benchmark_honesty_regression.py`, `test_return_improvement_v3..v17.py`, `test_p0..p2_*`)
