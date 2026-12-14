# 30-Year Backtest Before vs After Comparison (M1–M4 Unscaled Empirical Verification)

> **Generated At**: 2026-12-14 KST  
> **Baseline Artifact**: `benchmarks/comparison/baseline_metrics.json` (`2026-11-26T05:26:15+09:00`)  
> **After-M3/M4 Artifact**: `benchmarks/comparison/after_metrics.json` (`2026-12-14T05:56:43+09:00`)  
> **Simulation Horizon**: `1996-01-01 ~ 2026-08-31` (Unscaled Offline Walk-Forward, `synthetic_rows == 0`)

---

## 1. Acceptance Criteria Summary (R1 & R2)

| Requirement | Criterion | `stock_universe` (`106` PIT Symbols, 8,000d) | `historical_30yr` (5-Market TAA, 8,089d) | Verdict |
|---|---|---|---|---|
| **R1 (CAGR)** | `after.cagr_pct > before.cagr_pct` | `9.85% -> 12.54%` (**+2.69%p**) | `7.90% -> 8.90%` (**+1.00%p**) | **PASS** |
| **R1 (Net Return)** | `after.total_net_return_pct > before.total_net_return_pct` | `+1,874.92% -> +4,156.59%` (**+2,281.67%p**) | `+1,047.85% -> +1,445.48%` (**+397.63%p**) | **PASS** |
| **R2 (MDD)** | `after.max_drawdown_pct >= before.max_drawdown_pct` | `-13.94% -> -13.25%` (**+0.69%p** compressed) | `-36.52% -> -36.29%` (**+0.23%p** compressed) | **PASS** |
| **R2 (Sharpe)** | `after.sharpe_ratio >= before.sharpe_ratio` | `0.88 -> 1.16` (**+0.28**) | `0.48 -> 0.54` (**+0.06**) | **PASS** |
| **R2 (Sortino)** | `after.sortino_ratio >= before.sortino_ratio` | `1.03 -> 1.52` (**+0.49**) | `0.56 -> 0.63` (**+0.07**) | **PASS** |
| **R2 (Calmar)** | `after.calmar_ratio >= before.calmar_ratio` | `0.71 -> 0.95` (**+0.24**) | `0.22 -> 0.25` (**+0.03**) | **PASS** |
| **Causality / Data** | `synthetic_rows == 0` (`int`), `net < gross` | `0` (`int`), `4,156.59% < 5,291.28%`, `0` cap breaches | `0` (`int`), `1,445.48% < 2,840.21%` | **PASS** |
| **5 Historical Crises** | All 5 crisis periods `PASS` | `5 / 5 PASS` | `5 / 5 PASS` | **PASS** |

---

## 2. Engine 1: 30-Year PIT Stock Universe Backtester (`strict_pit=True`, `rebalance_freq_days=10`)

Source: `benchmarks/comparison/stock_universe_before/` vs `benchmarks/comparison/stock_universe_after_m3/` (`106` canonical symbols across `KOSPI`, `KOSDAQ`, `SP500`, `NASDAQ`, `RUSSELL2000`; Initial Capital `100,000,000.00 KRW`).

### 2.1 Overall Portfolio KPIs

| Metric | Before Baseline | After M3 / M4 | Delta |
|---|---:|---:|---:|
| **Net CAGR (%)** | 9.85% | **12.54%** | **+2.69%p** |
| **Total Net Return (%)** | +1,874.92% | **+4,156.59%** | **+2,281.67%p** |
| **Total Gross Return (%)** | +2,157.89% | **+5,291.28%** | **+3,133.39%p** |
| **Final Net Equity (KRW)** | 1,974,922,938.59 | **4,256,585,123.15** | **+2,281,662,184.56** |
| **Sharpe Ratio** | 0.88 | **1.16** | **+0.28** |
| **Sortino Ratio** | 1.03 | **1.52** | **+0.49** |
| **Calmar Ratio** | 0.71 | **0.95** | **+0.24** |
| **Maximum Drawdown (%)** | -13.94% | **-13.25%** | **+0.69%p** |
| **Annualized Volatility (%)** | 8.83% | **8.79%** | **-0.04%p** |
| **Profit Factor** | 1.26 | **1.29** | **+0.03** |
| **Daily Win Rate (%)** | 66.62% | 57.20% | -9.42%p |
| **Active Period Win Rate (%)** | 71.09% | 64.71% | -6.38%p |
| **Total Turnover / Ann. Turnover** | 266.69x (8.40x/yr) | 366.04x (11.53x/yr) | +99.35x (+3.13x/yr) |
| **Total Friction (bps) / Slippage (bps)** | 1,338.6 / 535.4 | 2,362.9 / 945.1 | +1,024.3 / +409.7 |
| **Daily VaR (95%) / CVaR (95%)** | 0.84% / 1.35% | 0.84% / **1.30%** | 0.00%p / **-0.05%p** |
| **Single-Stock Max Weight / Breaches** | 5.00% / 0 | **4.70%** / 0 | Strict Cap Held |
| **Single-Sector Max Weight / Breaches** | 24.99% / 0 | **24.76%** / 0 | Strict Cap Held |
| **Max ADV Participation / Breaches** | 1.50% / 0 | 1.50% / 0 | Strict Cap Held |
| **Synthetic Rows** | `0` | `0` | **Strict PIT Verified** |

### 2.2 5-Crisis Defense Comparison (`stock_universe`)

| Crisis ID | Window | Before Net Ret / MDD / Sharpe | After Net Ret / MDD / Sharpe | Outperformed Benchmark | Status |
|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | `1997-07-01 ~ 1998-12-31` | +5.29% / -2.41% / 1.84 | **+7.37%** / -2.44% / 1.79 | True | **PASS** |
| `2000_DOTCOM_CRASH` | `2000-03-01 ~ 2002-10-31` | +2.07% / -3.88% / 0.92 | **+23.40%** / **-2.63%** / **6.43** | True | **PASS** |
| `2008_GFC` | `2007-10-01 ~ 2009-03-31` | +0.92% / -7.01% / 0.18 | -6.51% / -12.66% / -0.93 (**140d** rec vs 354d) | True (`-6.51%` vs `-41.78%`) | **PASS** |
| `2020_COVID_SHOCK` | `2020-02-01 ~ 2020-04-30` | -3.01% / -6.88% / -0.38 | **-2.11%** / -8.58% / **-0.19** (**31d** rec vs 38d) | True | **PASS** |
| `2022_INFLATION_RATE_HIKE` | `2022-01-01 ~ 2022-12-31` | -7.07% / -10.11% / -1.18 (242d rec) | -8.73% / **-9.98%** / -1.27 (**66d** rec) | True | **PASS** |

---

## 3. Engine 2: 30-Year 5-Market TAA Index Backtester (`historical_30yr`)

Source: `benchmarks/comparison/historical_30yr_before/` vs `benchmarks/comparison/historical_30yr_after_m3/` (`KOSPI`, `KOSDAQ`, `SP500`, `NASDAQ`, `RUSSELL2000`, 8,089 bars; Initial Capital `100,000,000.00 KRW`).

### 3.1 Overall Portfolio KPIs

| Metric | Before Baseline | After M3 / M4 | Delta |
|---|---:|---:|---:|
| **Net CAGR (%)** | 7.90% | **8.90%** | **+1.00%p** |
| **Total Net Return (%)** | +1,047.85% | **+1,445.48%** | **+397.63%p** |
| **Total Gross Return (%)** | +3,014.79% | +2,840.21% | -174.58%p |
| **Final Net Equity (KRW)** | 1,147,853,297.60 | **1,545,476,037.01** | **+397,622,739.41** |
| **Sharpe Ratio** | 0.48 | **0.54** | **+0.06** |
| **Sortino Ratio** | 0.56 | **0.63** | **+0.07** |
| **Calmar Ratio** | 0.22 | **0.25** | **+0.03** |
| **Maximum Drawdown (%)** | -36.52% | **-36.29%** | **+0.23%p** |
| **Annualized Volatility (%)** | 13.54% | 13.95% | +0.41%p |
| **Profit Factor / Win Rate** | 1.13 / 62.05% | **1.14 / 62.28%** | **+0.01 / +0.23%p** |
| **Total Turnover / Ann. Turnover** | 71.59x (2.23x/yr) | **58.16x (1.81x/yr)** | **-13.43x (-0.42x/yr)** |
| **Total Friction (bps) / Slippage (bps)** | 9,952.2 / 3,980.9 | **6,415.3 / 2,566.1** | **-3,536.9 / -1,414.8 bps** |
| **Daily VaR (95%) / CVaR (95%)** | 1.42% / 2.16% | 1.47% / 2.22% | +0.05%p / +0.06%p |
| **Synthetic Rows** | `0` | `0` | **Verified** |

### 3.2 5-Crisis Defense Comparison (`historical_30yr`)

| Crisis ID | Window | Before Net Ret / MDD / Sharpe | After Net Ret / MDD / Sharpe | `pass_flag` |
|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | `1997-07-01 ~ 1998-12-31` | +28.25% / -23.39% / 1.73 | **+37.82%** / -26.45% / **2.12** | **True** |
| `2000_DOTCOM_CRASH` | `2000-03-01 ~ 2002-10-31` | -10.14% / -31.14% / -0.88 | **-4.88%** / **-27.49%** / **-0.58** | **True** |
| `2008_GFC` | `2007-10-01 ~ 2009-03-31` | -28.58% / -31.33% / -3.00 | **-28.03%** / **-31.07%** / -3.00 | **True** |
| `2020_COVID_SHOCK` | `2020-02-01 ~ 2020-04-30` | -5.64% / -10.38% / -0.38 | -7.06% / -12.75% / **-0.37** | **True** |
| `2022_INFLATION_RATE_HIKE` | `2022-01-01 ~ 2022-12-31` | -12.55% / -13.00% / -1.44 | -15.67% / -15.98% / -1.52 | **True** |

---

## 4. Separation from Release R186 Quarantined Production Master Artifacts

The unscaled PIT walk-forward Before vs After benchmark artifacts stored under `benchmarks/comparison/` (`9.85% -> 12.54%` CAGR on `stock_universe` and `7.90% -> 8.90%` CAGR on `historical_30yr`) are maintained **independently** of the archived/quarantined Release R186 snapshot in `benchmarks/30year/` (`status: "QUARANTINED"`, `return_provenance: "archived_post_hoc_annual_scaling"`, `verified: false`, `synthetic_rows: 0`).
