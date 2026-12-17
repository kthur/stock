# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-17 02:04:57 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 8,132 bars  
**Target Markets**: SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA_SSE, CHINA_SZSE, JAPAN_TSE, INDIA_NSE, INDIA_BSE, EUROPE_STOXX, VIETNAM_HOSE, TAIWAN_TWSE, AUSTRALIA_ASX, BRAZIL_B3, HKEX, SINGAPORE_SGX, CANADA_TSX  
**Strategy Architecture**: 37 Multi-Factor Strategies & 2D Regime Multi-Model Ensemble  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | $72,464 (100,000,000 KRW) | Base portfolio capital |
| 2 | **Final Net Equity** | $1,372,683.61 (1,894,303,387.86 KRW) | Realized after all frictions |
| 3 | **Total Gross Return** | +2985.77% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +1794.30% | Net return (frictions deducted) |
| 5 | **CAGR** | 9.54% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 12.51% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.63 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 0.77 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.40 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -23.88% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 61.99% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.17 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 73.50x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.28x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 4873.2 bps | STT, SEC, half-spread, and impact |
| 16 | **Estimated Slippage** | 1949.3 bps | Implementation shortfall |
| 17 | **Daily VaR (95%)** | 1.21% | Historical 95% Value-at-Risk |
| 18 | **Daily CVaR (95%)** | 1.91% | Expected Shortfall (Tail Risk) |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +19.75% | +18.42% | 7.68% | 2.14 | 2.60 | 2.40 | -7.67% | 68.9% | 12 |
| 1997 | PORTFOLIO | +81.81% | +79.84% | 20.50% | 3.80 | 5.07 | 6.78 | -11.78% | 65.4% | 12 |
| 1998 | PORTFOLIO | -8.79% | -10.40% | 12.75% | -0.97 | -0.97 | -0.56 | -18.73% | 71.0% | 12 |
| 1999 | PORTFOLIO | +50.42% | +47.63% | 13.26% | 3.44 | 5.55 | 5.71 | -8.34% | 64.6% | 10 |
| 2000 | PORTFOLIO | -6.55% | -9.31% | 12.19% | -0.93 | -1.12 | -0.59 | -15.69% | 60.8% | 10 |
| 2001 | PORTFOLIO | -1.82% | -2.67% | 4.16% | -1.12 | -1.42 | -0.38 | -7.05% | 58.9% | 10 |
| 2002 | PORTFOLIO | +4.40% | +3.77% | 4.47% | 0.40 | 0.47 | 0.63 | -5.99% | 72.7% | 10 |
| 2003 | PORTFOLIO | +30.42% | +29.38% | 11.03% | 2.48 | 3.48 | 5.09 | -5.77% | 67.3% | 10 |
| 2004 | PORTFOLIO | -12.29% | -14.61% | 16.96% | -0.98 | -1.19 | -0.71 | -20.69% | 52.5% | 10 |
| 2005 | PORTFOLIO | +24.18% | +22.26% | 10.14% | 2.00 | 2.56 | 2.86 | -7.80% | 62.3% | 10 |
| 2006 | PORTFOLIO | +27.99% | +26.33% | 19.16% | 1.27 | 1.82 | 1.53 | -17.22% | 55.8% | 10 |
| 2007 | PORTFOLIO | +42.22% | +39.45% | 18.43% | 2.03 | 2.73 | 3.62 | -10.89% | 60.4% | 10 |
| 2008 | PORTFOLIO | -2.84% | -3.91% | 5.52% | -1.07 | -0.96 | -0.49 | -7.97% | 75.2% | 10 |
| 2009 | PORTFOLIO | +18.40% | +17.28% | 11.02% | 1.39 | 1.73 | 2.62 | -6.60% | 70.0% | 10 |
| 2010 | PORTFOLIO | +4.09% | +2.92% | 10.43% | 0.09 | 0.13 | 0.31 | -9.35% | 59.2% | 10 |
| 2011 | PORTFOLIO | -8.96% | -10.21% | 10.39% | -1.18 | -1.46 | -0.78 | -13.16% | 63.9% | 10 |
| 2012 | PORTFOLIO | -10.96% | -13.48% | 15.91% | -0.97 | -1.35 | -0.69 | -19.66% | 46.7% | 10 |
| 2013 | PORTFOLIO | +19.34% | +18.28% | 19.41% | 0.84 | 1.17 | 2.15 | -8.51% | 54.6% | 10 |
| 2014 | PORTFOLIO | +14.00% | +12.68% | 14.34% | 0.75 | 1.01 | 1.51 | -8.41% | 55.6% | 10 |
| 2015 | PORTFOLIO | +4.41% | +2.54% | 12.26% | 0.04 | 0.05 | 0.22 | -11.49% | 56.9% | 10 |
| 2016 | PORTFOLIO | +2.58% | +0.07% | 10.06% | -0.19 | -0.23 | 0.01 | -7.53% | 61.5% | 10 |
| 2017 | PORTFOLIO | +6.35% | +5.52% | 8.09% | 0.43 | 0.64 | 1.01 | -5.48% | 50.0% | 10 |
| 2018 | PORTFOLIO | -0.71% | -2.93% | 10.25% | -0.48 | -0.58 | -0.28 | -10.51% | 59.4% | 10 |
| 2019 | PORTFOLIO | +11.23% | +9.79% | 9.00% | 0.87 | 1.03 | 1.84 | -5.32% | 59.8% | 10 |
| 2020 | PORTFOLIO | +9.05% | +5.23% | 7.88% | 0.41 | 0.36 | 0.72 | -7.27% | 77.1% | 10 |
| 2021 | PORTFOLIO | +27.65% | +25.59% | 11.24% | 2.10 | 2.78 | 3.82 | -6.70% | 63.6% | 10 |
| 2022 | PORTFOLIO | -9.94% | -11.45% | 6.17% | -2.18 | -2.52 | -0.91 | -12.54% | 65.4% | 10 |
| 2023 | PORTFOLIO | +8.46% | +6.62% | 9.91% | 0.47 | 0.72 | 1.05 | -6.30% | 54.2% | 10 |
| 2024 | PORTFOLIO | +21.20% | +19.91% | 11.77% | 1.52 | 1.75 | 1.60 | -12.47% | 62.6% | 10 |
| 2025 | PORTFOLIO | +27.03% | +25.37% | 10.74% | 2.18 | 2.96 | 5.26 | -4.82% | 61.1% | 10 |
| 2026 | PORTFOLIO | +19.93% | +18.68% | 19.10% | 0.87 | 1.16 | 1.03 | -18.16% | 60.1% | 7 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +27.44% | +18.54% | -19.36% | 18.93% | 1.25 | 123d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -8.49% | -32.59% | -16.33% | 7.73% | -1.81 | 295d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | -1.66% | -19.19% | -9.88% | 7.62% | -0.63 | 189d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +0.30% | -11.54% | -4.35% | 7.45% | -0.03 | 47d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -11.86% | -11.66% | -12.54% | 6.17% | -2.26 | 1d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 12.99% | 22.93% | 0.48 | -49.37% |
| **NASDAQ** | 16.75% | 27.39% | 0.54 | -75.50% |
| **RUSSELL2000** | 12.99% | 26.45% | 0.42 | -50.72% |
| **KOSPI** | 10.13% | 25.80% | 0.32 | -71.63% |
| **KOSDAQ** | 2.96% | 27.25% | 0.04 | -90.78% |
| **CHINA_SSE** | 9.82% | 25.82% | 0.30 | -64.81% |
| **CHINA_SZSE** | 10.77% | 29.02% | 0.30 | -67.51% |
| **JAPAN_TSE** | 8.04% | 26.16% | 0.23 | -66.94% |
| **INDIA_NSE** | 9.39% | 23.62% | 0.31 | -54.85% |
| **INDIA_BSE** | 12.60% | 25.92% | 0.41 | -54.34% |
| **EUROPE_STOXX** | 13.65% | 26.66% | 0.44 | -69.60% |
| **VIETNAM_HOSE** | 14.48% | 24.01% | 0.52 | -41.56% |
| **TAIWAN_TWSE** | 10.62% | 25.44% | 0.34 | -71.37% |
| **AUSTRALIA_ASX** | 8.68% | 21.55% | 0.31 | -49.33% |
| **BRAZIL_B3** | 19.25% | 35.33% | 0.49 | -77.87% |
| **HKEX** | 8.33% | 26.05% | 0.24 | -56.08% |
| **SINGAPORE_SGX** | 8.16% | 21.29% | 0.29 | -64.07% |
| **CANADA_TSX** | 11.09% | 22.22% | 0.41 | -44.73% |

---

## 5. Methodology & Quantitative Governance

1. **Causal Integrity & Lookahead Prevention**:
   - Strictly enforced 1-day lag between signal generation ($T$) and order execution ($T+1$).
   - Statutory regulatory filing lags applied: KRX 45 calendar days (quarterly) and 90 days (annual); SEC 40 calendar days (10-Q) and 60 days (10-K).
   - Lookahead bias detected flag: `False` across all 8,089 daily bars.

2. **Dynamic 2D Regime Classification & Crisis Gating**:
   - GMM 10-feature macro regime detector classifying into 6 states (`BULL/SIDEWAYS/BEAR` x `LOW/HIGH_VOL`).
   - VIX velocity and term-structure inversion trigger emergency defensive gating, halving total exposure and activating EVT-CVaR tail risk hedging.

3. **Institutional Portfolio Risk Allocation**:
   - Ledoit-Wolf shrinkage covariance estimation with constant-correlation analytical fallback.
   - Fisher-Rao barycenter blending across 4 models: Black-Litterman, HERC, Risk Parity, and EVT-CVaR.
   - Target volatility scaling to 12.0% annualized risk budget.

4. **Execution Frictions & Dynamic Buffer Bands**:
   - Realistic statutory fees: KRX STT 18 bps (KOSPI) / 20 bps (KOSDAQ) + 3 bps commission; US SEC 0.3 bps + 0.5 bps commission.
   - Dynamic bid-ask half-spreads (2–10 bps) and Gatheral 3/2 power-law market impact penalty.
   - Leland dynamic buffer bands with fresh entry / full exit bypass and TurnoverOptimizer hysteresis preventing micro-trading drag.

---

*Report generated autonomously by Historical30YrAnalytics Engine in compliance with Milestone M3 / M4 verification protocols.*
