# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-28 00:39:57 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 7,987 bars (weekend bars dropped: 145)  
**Base Currency**: KRW (Cash Rate Basis: `FIXED_RISK_FREE_RATE`)  
**Target Markets**: SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA_SSE, CHINA_SZSE, JAPAN_TSE, INDIA_NSE, INDIA_BSE, EUROPE_STOXX, VIETNAM_HOSE, TAIWAN_TWSE, AUSTRALIA_ASX, BRAZIL_B3, HKEX, SINGAPORE_SGX, CANADA_TSX  
**Architecture**: 18 Active Asset Sleeves (Registered Alpha Catalog: 44 strategies, not all invoked in index/sleeve mode)  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | $72,464 (100,000,000 KRW) | Base portfolio capital (KRW) |
| 2 | **Final Net Equity** | $910,346.40 (1,256,278,035.87 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +2104.89% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +1156.28% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 8.31% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 12.93% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.53 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 0.63 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.29 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -29.16% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 61.26% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.15 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 73.19x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.31x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 5615.2 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 0.0 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 2246.1 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 1.23% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 1.95% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 347 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 7,987 | 8.31% | 12.93% | 0.53 | -29.16% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,727 | 6.78% | 12.15% | 0.44 | -25.13% |
| `since_2000` (2000-01-01 ~ End) | 6,946 | 6.45% | 12.21% | 0.41 | -22.41% |
| `since_2007` (2007-01-01 ~ End) | 5,125 | 6.82% | 12.13% | 0.44 | -20.02% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 9.47% | 10.82% | 0.71 | -18.21% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +15.89% | +14.64% | 8.11% | 1.56 | 1.70 | 1.66 | -8.83% | 65.8% | 11 |
| 1997 | PORTFOLIO | +69.39% | +67.91% | 27.25% | 2.42 | 2.69 | 3.84 | -17.69% | 62.3% | 10 |
| 1998 | PORTFOLIO | -18.72% | -20.65% | 12.14% | -1.87 | -1.87 | -0.82 | -25.13% | 65.1% | 12 |
| 1999 | PORTFOLIO | +49.56% | +46.84% | 13.38% | 3.35 | 5.20 | 5.73 | -8.17% | 63.5% | 11 |
| 2000 | PORTFOLIO | -9.70% | -12.50% | 12.55% | -1.16 | -1.34 | -0.66 | -18.86% | 60.0% | 12 |
| 2001 | PORTFOLIO | -2.60% | -3.49% | 4.29% | -1.28 | -1.53 | -0.43 | -8.03% | 59.2% | 12 |
| 2002 | PORTFOLIO | +3.90% | +3.24% | 4.47% | 0.28 | 0.33 | 0.53 | -6.16% | 72.3% | 12 |
| 2003 | PORTFOLIO | +31.12% | +30.03% | 11.01% | 2.54 | 3.58 | 5.53 | -5.43% | 67.7% | 10 |
| 2004 | PORTFOLIO | -13.12% | -15.56% | 16.94% | -1.04 | -1.27 | -0.73 | -21.32% | 51.7% | 11 |
| 2005 | PORTFOLIO | +23.69% | +21.65% | 10.36% | 1.90 | 2.43 | 2.87 | -7.54% | 62.3% | 11 |
| 2006 | PORTFOLIO | +27.64% | +25.84% | 19.19% | 1.24 | 1.79 | 1.49 | -17.38% | 55.0% | 11 |
| 2007 | PORTFOLIO | +38.36% | +35.40% | 18.67% | 1.79 | 2.44 | 3.12 | -11.35% | 59.2% | 12 |
| 2008 | PORTFOLIO | -3.14% | -4.48% | 5.57% | -1.16 | -1.05 | -0.52 | -8.56% | 75.2% | 12 |
| 2009 | PORTFOLIO | +18.70% | +17.37% | 10.96% | 1.40 | 1.72 | 2.66 | -6.52% | 70.8% | 11 |
| 2010 | PORTFOLIO | +2.32% | +0.92% | 10.52% | -0.10 | -0.15 | 0.09 | -9.84% | 59.2% | 11 |
| 2011 | PORTFOLIO | -7.15% | -8.60% | 10.03% | -1.06 | -1.41 | -0.73 | -11.72% | 63.1% | 11 |
| 2012 | PORTFOLIO | -6.91% | -9.93% | 15.99% | -0.75 | -1.04 | -0.59 | -16.95% | 47.5% | 11 |
| 2013 | PORTFOLIO | +19.06% | +17.79% | 19.44% | 0.81 | 1.13 | 2.06 | -8.62% | 54.6% | 11 |
| 2014 | PORTFOLIO | +14.51% | +12.99% | 14.35% | 0.77 | 1.03 | 1.52 | -8.53% | 55.9% | 10 |
| 2015 | PORTFOLIO | +2.73% | +0.54% | 12.45% | -0.12 | -0.14 | 0.04 | -12.52% | 56.1% | 11 |
| 2016 | PORTFOLIO | +3.51% | +0.55% | 10.20% | -0.14 | -0.17 | 0.08 | -6.84% | 61.5% | 12 |
| 2017 | PORTFOLIO | +6.91% | +5.92% | 8.14% | 0.48 | 0.71 | 1.13 | -5.22% | 50.4% | 11 |
| 2018 | PORTFOLIO | -1.62% | -4.20% | 10.45% | -0.59 | -0.73 | -0.38 | -10.98% | 58.2% | 13 |
| 2019 | PORTFOLIO | +10.61% | +8.89% | 8.99% | 0.77 | 0.91 | 1.63 | -5.44% | 60.1% | 11 |
| 2020 | PORTFOLIO | +9.59% | +5.00% | 7.81% | 0.38 | 0.36 | 0.74 | -6.75% | 77.5% | 12 |
| 2021 | PORTFOLIO | +24.33% | +21.89% | 11.38% | 1.75 | 2.29 | 3.22 | -6.80% | 62.5% | 12 |
| 2022 | PORTFOLIO | -8.83% | -10.71% | 6.14% | -2.07 | -2.37 | -0.91 | -11.81% | 66.5% | 12 |
| 2023 | PORTFOLIO | +7.21% | +5.00% | 9.98% | 0.30 | 0.46 | 0.73 | -6.89% | 53.5% | 11 |
| 2024 | PORTFOLIO | +22.01% | +20.38% | 11.88% | 1.55 | 1.80 | 1.68 | -12.10% | 62.2% | 11 |
| 2025 | PORTFOLIO | +22.37% | +20.27% | 10.89% | 1.68 | 2.29 | 3.75 | -5.41% | 59.4% | 12 |
| 2026 | PORTFOLIO | +19.16% | +17.35% | 19.14% | 0.80 | 1.07 | 0.95 | -18.21% | 60.1% | 7 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +9.45% | +18.65% | -29.16% | 23.62% | 0.27 | 258d | FAIL |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -9.73% | -32.59% | -18.04% | 7.94% | -1.92 | 541d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | -1.62% | -19.19% | -10.47% | 7.63% | -0.62 | 222d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | -0.02% | -11.54% | -5.15% | 7.60% | -0.07 | 134d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -10.71% | -11.66% | -11.81% | 6.14% | -2.08 | 299d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 10.25% | 23.14% | 0.36 | -49.37% |
| **NASDAQ** | 12.70% | 27.64% | 0.39 | -75.50% |
| **RUSSELL2000** | 9.28% | 26.69% | 0.27 | -50.72% |
| **KOSPI** | 6.64% | 26.29% | 0.18 | -71.63% |
| **KOSDAQ** | -0.83% | 27.50% | -0.10 | -90.78% |
| **CHINA_SSE** | 6.28% | 25.95% | 0.16 | -64.81% |
| **CHINA_SZSE** | 6.26% | 29.15% | 0.15 | -67.51% |
| **JAPAN_TSE** | 4.49% | 26.40% | 0.09 | -66.94% |
| **INDIA_NSE** | 6.39% | 23.62% | 0.19 | -54.85% |
| **INDIA_BSE** | 8.97% | 26.05% | 0.27 | -54.34% |
| **EUROPE_STOXX** | 9.88% | 26.90% | 0.29 | -69.60% |
| **VIETNAM_HOSE** | 11.24% | 24.01% | 0.38 | -41.56% |
| **TAIWAN_TWSE** | 7.17% | 25.56% | 0.20 | -71.37% |
| **AUSTRALIA_ASX** | 6.29% | 21.74% | 0.20 | -49.33% |
| **BRAZIL_B3** | 12.34% | 35.65% | 0.29 | -77.87% |
| **HKEX** | 4.81% | 26.28% | 0.11 | -56.08% |
| **SINGAPORE_SGX** | 5.85% | 21.48% | 0.18 | -64.07% |
| **CANADA_TSX** | 8.53% | 22.42% | 0.29 | -44.73% |

---

## 5. Methodology & Quantitative Governance

1. **Causal Integrity & Lookahead Check Status**:
   - Strictly enforced 1-bar execution lag between signal decision (`bar i`, info `< i`) and execution (`bar i+1`).
   - Automated lookahead test status: **`PASS`** (`lookahead_bias_detected`: `False`) across `7,987` daily bars.
   - Weekend bars dropped from unified calendar: `145`.

2. **Actual Executed Regime & Allocation Engine**:
   - Multi-asset preset runs rule-based 2D regime classification + `FourQuadrantMacroEngine` (Q1~Q4 7-sleeve risk parity, calm contango vol water-fill with drawdown guard `rolling_drawdown < 0.08`).
   - Note: `MarketRegimeDetector` GMM, `REGIME_OPTIMIZER_BLENDS`, `QUADRANT_SLEEVE_BUDGETS`, and `optimize_multi_model_blend` are **not invoked** inside `Historical30YrBacktester`.
   - Rebalance frequency: `24` bars (`347` actual logged rebalance events); configured target volatility: `12.0%`.

3. **Execution Frictions, Financing & Known Bias Disclosures**:
   - Market friction parameters sourced from `multi_asset_registry.py` / `MARKET_COST_REGISTRY` (STT, brokerage fee, dynamic half-spread, square-root + 3/2 capacity impact).
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=0.0`).
   - Base currency: `KRW`, cash-rate basis: `FIXED_RISK_FREE_RATE`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
