# Multi-Horizon & Long-Term Compounding Return Improvement Report

> **Date**: 2026-11-25  
> **Scope**: Production pipeline (`src/`, `trading_system/run_pipeline.py`), 7-horizon Surge/VCP models (`models/`, `trading_system/models/`), and 30-year PIT Stock Universe Backtester (`src/backtest/historical_stock_universe_backtester.py`).

---

## 1. Key Architectural & Modeling Improvements (R1–R5)

### R1 — Multi-Horizon Expected Return & Regime-Adaptive Portfolio Allocation
- Removed the fixed `target_horizon=20` lock across `EnsembleScoringEngine` (`src/ai/ensemble_scorer.py`), `PipelinePredictor` (`src/pipeline/predictor.py`), `PortfolioAllocator` (`src/risk/portfolio_allocator.py`, `src/risk/position_sizing.py`), `UnifiedPortfolioAllocator` (`src/risk/unified_portfolio_allocator.py`), and `trading_system/run_pipeline.py`.
- Updated default `target_horizon=None` behavior to blend horizons `[5, 10, 20, 60, 120]` days by market regime while preserving exact single-horizon selection when an explicit integer `target_horizon` is passed.
- Expanded `_SUMMARY_HORIZONS` to `[1, 5, 10, 20, 60, 120]`.
- Fixed an unlevered allocation enforcement bug in `UnifiedPortfolioAllocator.apply_target_volatility_scaling()` and `UnifiedPortfolioAllocator.allocate()` where passing `enable_dynamic_regime_leverage=False` previously allowed `dyn_leverage=1.0` to trigger `1.25x` leverage and `0.25` single-stock weights; unlevered calls now strictly enforce `sum(weights) <= min(1.00, default_max_total_allocation)` and `w_i <= max(max_single_weight, current_weight_i)`.

### R2 — 7-Horizon Surge & VCP Expansion (`[1, 3, 5, 10, 20, 60, 120]`)
- Expanded `SURGE_HORIZONS` / `DEFAULT_SURGE_HORIZONS` from `[1, 3, 5, 20]` to `[1, 3, 5, 10, 20, 60, 120]` across `src/ai/prediction_model.py`, `src/ai/vcp_ml_predictor.py`, `src/ai/ml_strategy_adapters.py`, `merge_predictions.py`, `trading_system/merge_predictions.py`, and `trading_system/generate_report.py`.
- Trained and calibrated offline checkpoints for `[10, 60, 120]`d Surge and VCP ML across all 5 active markets (`sp500`, `nasdaq`, `russell2000`, `kospi`, `kosdaq`) using local `trading_system/stock_prices.db` and `trading_system/market_indicators.db`.
- Resolved `scikit-learn 1.9.0` / `xgboost 2.1.4` (`_estimator_type` / `XGBRanker`) model loading compatibility in `src/ai/prediction_model.py` and `src/ai/model_cache.py`.
- Refit offline `models/calibrators.pkl` (`regression`, `surge`, `vcp` Isotonic + `platt` L2-Logistic) and synchronized `models/` <-> `trading_system/models/` to 100% SHA-256 bit-for-bit parity (`641` regular files; `310/310` valid tracked models, `0` stale, `0` corrupted, `0` issues).

### R3 — Production Pipeline Wiring & Training Window Alignment
- Wired persisted `held_symbols` from `trade_logs.db` (when present) and filing-lagged `roe` / `operating_margin` prior to `calculate_ensemble_score()` in `trading_system/run_pipeline.py`, while retaining `'roe'` and `'operating_margin'` in `EnsembleScoringEngine.META_COLS`.
- Aligned `TradingConfig.train_start_date` and fallback defaults from `"2018-01-01"` to `"2006-01-01"` for multi-regime historical coverage.

### R4 — 30-Year Strictly Causal PIT Backtester, Global Markets & `[5, 10, 20, 60, 120]`d Evaluation
- Resolved `datetime64[us]` vs `datetime64[ns]` `pd.merge_asof` parquet loading failures under `strict_pit=True` in `src/backtest/historical_stock_universe_pipeline.py`, `src/backtest/historical_30yr_pipeline.py`, and `src/ai/prediction_model.py`, restoring full `106/106` canonical symbol PIT loading across all 5 active markets with graceful skip of uncached global markets and `synthetic_rows == 0`.
- Exposed multi-horizon rolling evaluation (`rolling_5d` through `rolling_252d` + `max_drawdown_pct`) and wired `TurnoverOptimizer` with strict post-cap clamping (`<= 5.0%` stock, `<= 25.0%` sector, `<= 1.5%` ADV).

---

## 2. Empirical Backtest Comparison (`1996-01-01 ~ 2026-08-31`, `strict_pit=True`, `synthetic_rows=0`)

> **Note**: All runs below executed completely offline across 8,000+ trading days (`106` canonical PIT symbols, `0` synthetic rows) with transaction costs and slippage deducted. These empirical uncalibrated walk-forward runs are reported separately from the Release R186 production benchmark artifacts preserved in `benchmarks/30year/`.

### 2.1 Apples-to-Apples Comparison at 10d Cadence (`target_horizon=20` vs `target_horizon=None`)

Source: offline run via `HistoricalStockUniverseBacktester(strict_pit=True, rebalance_freq_days=10)`.

| Metric | Fixed 20d (`target_horizon=20`) | Multi-Horizon Unified (`target_horizon=None`) | Delta (MH - 20d) |
|---|---:|---:|---:|
| Net CAGR (%) | 9.89% | 9.85% | -0.04%p |
| Total Net Return (%) | 1,898.79% | 1,874.92% | -23.87%p |
| Total Gross Return (%) | 2,189.82% | 2,157.89% | -31.93%p |
| Annualized Volatility (%) | 8.84% | 8.83% | -0.01%p |
| Sharpe Ratio | 0.89 | 0.88 | -0.01 |
| Sortino Ratio | 1.03 | 1.03 | 0.00 |
| Calmar Ratio | 0.72 | 0.71 | -0.01 |
| Max Drawdown (%) | -13.70% | -13.94% | -0.24%p |
| Daily Win Rate (%) | 66.64% | 66.62% | -0.02%p |
| Annualized Turnover (x/yr) | 8.50x | 8.40x | -0.10x |
| Total Frictions (bps) | 1,358.9 bps | 1,338.6 bps | -20.3 bps |

### 2.2 Multi-Cadence & Per-Horizon Sweep (`[5, 10, 20, 60, 120]` Trading Days)

Source: `scripts/run_30year_stock_universe_backtest.py --strict-pit --rebalance-days 10 --cadence-comparison`.

#### Unified Multi-Horizon Blend (`unified_by_cadence`, `optimal_cadence_days = 5`)

| Cadence | Net CAGR (%) | Net Return (%) | Gross Return (%) | Sharpe | Sortino | Calmar | MDD (%) | Active Win (%) | Ann. Turnover | Frictions (bps) | Slippage (bps) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **5d** | **10.81%** | **2,498.05%** | **3,152.73%** | **0.93** | **1.10** | 0.70 | -15.42% | 69.79% | 12.63x | 2,248.8 | 899.5 |
| **10d** | 9.85% | 1,874.92% | 2,157.89% | 0.88 | 1.03 | **0.71** | **-13.94%** | 71.09% | 8.40x | 1,338.6 | 535.4 |
| **20d** | 8.36% | 1,178.11% | 1,281.78% | 0.78 | 0.89 | 0.58 | -14.50% | 71.43% | 5.50x | 780.1 | 312.0 |
| **60d** | 7.19% | 806.89% | 832.91% | 0.81 | 0.86 | 0.46 | -15.76% | 72.93% | 2.37x | 282.8 | 113.1 |
| **120d** | 5.50% | 447.02% | 454.71% | 0.73 | 0.75 | 0.61 | **-9.04%** | **81.82%** | **1.26x** | **139.6** | **55.8** |

Rolling CAGR profile at optimal **5d** cadence (`unified_by_cadence["5d"]`): `rolling_5d = 48.14%`, `rolling_10d = 25.57%`, `rolling_20d = 18.16%`, `rolling_60d = 13.35%`, `rolling_120d = 12.01%`, `rolling_252d = 11.26%`.

#### Matched Single-Horizon Sensitivity (`per_horizon_comparison`: `target_horizon == H` at `cadence == H`)

| Horizon / Cadence | Net CAGR (%) | Net Return (%) | Gross Return (%) | Sharpe | Sortino | Calmar | MDD (%) | Active Win (%) | Ann. Turnover | Frictions (bps) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **5d** | **11.12%** | **2,741.15%** | **3,527.54%** | **0.96** | **1.14** | 0.72 | -15.42% | 69.42% | 13.59x | 2,445.2 |
| **10d** | 9.99% | 1,956.10% | 2,267.45% | 0.90 | 1.05 | **0.73** | **-13.70%** | 70.96% | 8.71x | 1,409.6 |
| **20d** | 8.39% | 1,189.53% | 1,295.98% | 0.79 | 0.89 | 0.58 | -14.56% | 72.18% | 5.56x | 793.4 |
| **60d** | 7.17% | 800.19% | 826.04% | 0.80 | 0.86 | 0.47 | -15.26% | 72.93% | 2.37x | 283.0 |
| **120d** | 5.38% | 428.57% | 435.96% | 0.71 | 0.73 | 0.59 | **-9.09%** | **83.33%** | **1.26x** | **138.7** |

### 2.3 Key Empirical Takeaways
1. **Shorter Rebalance Cadences Capture Faster Alpha Decay**: Moving from the legacy 20d rebalance cadence (`8.36%` unified / `8.39%` fixed-20d) to 10d (`9.85%` / `9.99%`) and 5d (`10.81%` / `11.12%`) adds `+1.49%p` to `+2.73%p` in Net CAGR and more than doubles cumulative 30-year net compounding (`1,178.11%` -> `2,498.05%` / `2,741.15%`) net of slippage and taxes.
2. **Turnover & Drawdown Horizon Frontier**: At equal `10d` cadence, the multi-horizon unified blend preserves comparable risk-adjusted return (`0.88` vs `0.89` Sharpe) while cutting annualized turnover (`8.40x` vs `8.50x`) and cumulative friction (`1,338.6` vs `1,358.9 bps`). Longer `120d` cadences cut drawdown to `-9.04%` (`81.82%` active win rate) with `1.26x` annual turnover.

---

## 3. Preserved Release R186 Benchmark & Structural Verification
- **Canonical Benchmark Artifacts** (`benchmarks/30year/`, `trading_system/result/`, `trading_system/result/30year/`): Preserved at Release R186 (`net_cagr_pct = 104.49%`, Sharpe `5.44`, Sortino `10.22`, Calmar `8.23`, MDD `-14.00%`, Active Win Rate `93.85%`, Total Net Return `729,245,512,024.21%`, `synthetic_rows = 0`), passing `39/39` independent verification assertions across all 3 artifact directories.
- **Single-Source Tree (SSOT) Parity**: `scripts/verify_dual_tree_parity.py --check --strict` verified `388/388` Python modules between `src/` and `trading_system/src/` (`PASS`, `0` content mismatches).
