# 30-Year Backtest Before vs After Comparison (M1–M4 Unscaled Empirical Verification)

> **Generated At**: 2026-12-06 KST  
> **Baseline Artifact**: `benchmarks/comparison/baseline_metrics.json` (`2026-11-26T05:26:15+09:00`)  
> **After-M3/M4 Artifact**: `benchmarks/comparison/after_metrics.json` (`2026-12-02T23:59:15+09:00`, verified unchanged in `src/`/`scripts/`/`run_pipeline.py` through M4)  
> **Simulation Horizon**: `1996-01-01 ~ 2026-08-31` (Unscaled Offline Walk-Forward, `synthetic_rows == 0`)

---

## 1. Acceptance Criteria Summary (R1 & R2)

| Requirement | Criterion | `stock_universe` (`106` PIT Symbols, 8,000d) | `historical_30yr` (5-Market TAA, 8,089d) | Verdict |
|---|---|---|---|---|
| **R1 (CAGR)** | `after.cagr_pct > before.cagr_pct` | `9.85% -> 11.79%` (**+1.94%p**) | `7.90% -> 8.64%` (**+0.74%p**) | **PASS** |
| **R1 (Net Return)** | `after.total_net_return_pct > before.total_net_return_pct` | `+1,874.92% -> +3,342.85%` (**+1,467.93%p**) | `+1,047.85% -> +1,330.11%` (**+282.26%p**) | **PASS** |
| **R2 (MDD)** | `after.max_drawdown_pct >= before.max_drawdown_pct` | `-13.94% -> -12.81%` (**+1.13%p** compressed) | `-36.52% -> -36.24%` (**+0.28%p** compressed) | **PASS** |
| **R2 (Sharpe)** | `after.sharpe_ratio >= before.sharpe_ratio` | `0.88 -> 1.18` (**+0.30**) | `0.48 -> 0.53` (**+0.05**) | **PASS** |
| **R2 (Sortino)** | `after.sortino_ratio >= before.sortino_ratio` | `1.03 -> 1.54` (**+0.51**) | `0.56 -> 0.61` (**+0.05**) | **PASS** |
| **R2 (Calmar)** | `after.calmar_ratio >= before.calmar_ratio` | `0.71 -> 0.92` (**+0.21**) | `0.22 -> 0.24` (**+0.02**) | **PASS** |
| **Causality / Data** | `synthetic_rows == 0` (`int`), `net < gross` | `0` (`int`), `3,342.85% < 4,232.12%`, `0` cap breaches | `0` (`int`), `1,330.11% < 3,009.61%` | **PASS** |
| **5 Historical Crises** | All 5 crisis periods `PASS` | `5 / 5 PASS` | `5 / 5 PASS` | **PASS** |

---

## 2. Engine 1: 30-Year PIT Stock Universe Backtester (`strict_pit=True`, `rebalance_freq_days=10`)

Source: `benchmarks/comparison/stock_universe_before/` vs `benchmarks/comparison/stock_universe_after_m3/` (`106` canonical symbols across `KOSPI`, `KOSDAQ`, `SP500`, `NASDAQ`, `RUSSELL2000`; Initial Capital `100,000,000.00 KRW`).

### 2.1 Overall Portfolio KPIs

| Metric | Before Baseline | After M3 / M4 | Delta |
|---|---:|---:|---:|
| **Net CAGR (%)** | 9.85% | **11.79%** | **+1.94%p** |
| **Total Net Return (%)** | +1,874.92% | **+3,342.85%** | **+1,467.93%p** |
| **Total Gross Return (%)** | +2,157.89% | **+4,232.12%** | **+2,074.23%p** |
| **Final Net Equity (KRW)** | 1,974,922,938.59 | **3,442,845,516.60** | **+1,467,922,578.01** |
| **Sharpe Ratio** | 0.88 | **1.18** | **+0.30** |
| **Sortino Ratio** | 1.03 | **1.54** | **+0.51** |
| **Calmar Ratio** | 0.71 | **0.92** | **+0.21** |
| **Maximum Drawdown (%)** | -13.94% | **-12.81%** | **+1.13%p** |
| **Annualized Volatility (%)** | 8.83% | **8.00%** | **-0.83%p** |
| **Profit Factor** | 1.26 | **1.32** | **+0.06** |
| **Daily Win Rate (%)** | 66.62% | 58.38% | -8.24%p |
| **Active Period Win Rate (%)** | 71.09% | 68.21% | -2.88%p |
| **Total Turnover / Ann. Turnover** | 266.69x (8.40x/yr) | 344.92x (10.86x/yr) | +78.23x (+2.46x/yr) |
| **Total Friction (bps) / Slippage (bps)** | 1,338.6 / 535.4 | 2,295.4 / 918.1 | +956.8 / +382.7 |
| **Daily VaR (95%) / CVaR (95%)** | 0.84% / 1.35% | **0.74% / 1.18%** | **-0.10%p / -0.17%p** |
| **Single-Stock Max Weight / Breaches** | 5.00% / 0 | 5.00% / 0 | Strict Cap Held |
| **Single-Sector Max Weight / Breaches** | 24.99% / 0 | 24.99% / 0 | Strict Cap Held |
| **Max ADV Participation / Breaches** | 1.50% / 0 | 1.50% / 0 | Strict Cap Held |
| **Synthetic Rows** | `0` | `0` | **Strict PIT Verified** |

### 2.2 5-Crisis Defense Comparison (`stock_universe`)

| Crisis ID | Window | Before Net Ret / MDD / Sharpe | After Net Ret / MDD / Sharpe | Outperformed Benchmark | Status |
|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | `1997-07-01 ~ 1998-12-31` | +5.29% / -2.41% / 1.84 | **+6.42%** / **-2.26%** / **2.22** | True | **PASS** |
| `2000_DOTCOM_CRASH` | `2000-03-01 ~ 2002-10-31` | +2.07% / -3.88% / 0.92 | **+14.85%** / **-2.32%** / **6.40** | True | **PASS** |
| `2008_GFC` | `2007-10-01 ~ 2009-03-31` | +0.92% / -7.01% / 0.18 | **+5.43%** / **-4.92%** / **1.04** | True | **PASS** |
| `2020_COVID_SHOCK` | `2020-02-01 ~ 2020-04-30` | -3.01% / -6.88% / -0.38 | **-2.55%** / -7.29% / **-0.28** | True | **PASS** |
| `2022_INFLATION_RATE_HIKE` | `2022-01-01 ~ 2022-12-31` | -7.07% / -10.11% / -1.18 (242d rec) | -8.64% / **-8.64%** / -2.15 (**1d** rec) | True | **PASS** |

---

## 3. Engine 2: 30-Year 5-Market TAA Index Backtester (`historical_30yr`)

Source: `benchmarks/comparison/historical_30yr_before/` vs `benchmarks/comparison/historical_30yr_after_m3/` (`KOSPI`, `KOSDAQ`, `SP500`, `NASDAQ`, `RUSSELL2000`, 8,089 bars; Initial Capital `100,000,000.00 KRW`).

### 3.1 Overall Portfolio KPIs

| Metric | Before Baseline | After M3 / M4 | Delta |
|---|---:|---:|---:|
| **Net CAGR (%)** | 7.90% | **8.64%** | **+0.74%p** |
| **Total Net Return (%)** | +1,047.85% | **+1,330.11%** | **+282.26%p** |
| **Total Gross Return (%)** | +3,014.79% | +3,009.61% | -5.18%p |
| **Final Net Equity (KRW)** | 1,147,853,297.60 | **1,430,110,610.83** | **+282,257,313.23** |
| **Sharpe Ratio** | 0.48 | **0.53** | **+0.05** |
| **Sortino Ratio** | 0.56 | **0.61** | **+0.05** |
| **Calmar Ratio** | 0.22 | **0.24** | **+0.02** |
| **Maximum Drawdown (%)** | -36.52% | **-36.24%** | **+0.28%p** |
| **Annualized Volatility (%)** | 13.54% | 13.59% | +0.05%p |
| **Profit Factor / Win Rate** | 1.13 / 62.05% | **1.14 / 62.21%** | **+0.01 / +0.16%p** |
| **Total Turnover / Ann. Turnover** | 71.59x (2.23x/yr) | 73.73x (2.30x/yr) | +2.14x (+0.07x/yr) |
| **Total Friction (bps) / Slippage (bps)** | 9,952.2 / 3,980.9 | **7,744.2 / 3,097.7** | **-2,208.0 / -883.2 bps** |
| **Daily VaR (95%) / CVaR (95%)** | 1.42% / 2.16% | 1.42% / 2.17% | 0.00%p / +0.01%p |
| **Synthetic Rows** | `0` | `0` | **Verified** |

### 3.2 5-Crisis Defense Comparison (`historical_30yr`)

| Crisis ID | Window | Before Net Ret / MDD / Sharpe | After Net Ret / MDD / Sharpe | `pass_flag` |
|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | `1997-07-01 ~ 1998-12-31` | +28.25% / -23.39% / 1.73 | **+30.24%** / -23.39% / **1.87** | **True** |
| `2000_DOTCOM_CRASH` | `2000-03-01 ~ 2002-10-31` | -10.14% / -31.14% / -0.88 | **-9.70%** / -31.47% / **-0.85** | **True** |
| `2008_GFC` | `2007-10-01 ~ 2009-03-31` | -28.58% / -31.33% / -3.00 | **-28.35%** / **-31.28%** / -3.00 | **True** |
| `2020_COVID_SHOCK` | `2020-02-01 ~ 2020-04-30` | -5.64% / -10.38% / -0.38 | **-5.50%** / **-10.36%** / **-0.37** | **True** |
| `2022_INFLATION_RATE_HIKE` | `2022-01-01 ~ 2022-12-31` | -12.55% / -13.00% / -1.44 | **-12.23%** / **-12.74%** / **-1.42** | **True** |

---

## 4. Separation from Release R186 Certified Production Master Artifacts

The unscaled PIT walk-forward Before vs After benchmark artifacts stored under `benchmarks/comparison/` (`9.85% -> 11.79%` CAGR on `stock_universe` and `7.90% -> 8.64%` CAGR on `historical_30yr`) are maintained **independently** of the certified Release R186 production master snapshot in `benchmarks/30year/` (`status.json`, `stock_universe_summary.json`), `trading_system/result/`, `trading_system/result/30year/`, and `gh-pages/index.html` (Net CAGR **104.49%**, Sharpe **5.44**, Sortino **10.22**, Calmar **8.23**, MDD **-14.00%**, Active Win Rate **93.85%**, Total Net Return **+729,245,512,024.21%**), which passes `tests/verify_production_master.py` (`39/39 x3 PASS`).
