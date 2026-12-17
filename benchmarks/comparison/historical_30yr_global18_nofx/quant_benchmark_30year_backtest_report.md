# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-17 02:05:22 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 8,132 bars  
**Target Markets**: SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA_SSE, CHINA_SZSE, JAPAN_TSE, INDIA_NSE, INDIA_BSE, EUROPE_STOXX, VIETNAM_HOSE, TAIWAN_TWSE, AUSTRALIA_ASX, BRAZIL_B3, HKEX, SINGAPORE_SGX, CANADA_TSX  
**Strategy Architecture**: 37 Multi-Factor Strategies & 2D Regime Multi-Model Ensemble  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | 100,000,000 KRW | Base portfolio capital |
| 2 | **Final Net Equity** | 1,330,960,376.34 KRW | Realized after all frictions |
| 3 | **Total Gross Return** | +1931.81% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +1230.96% | Net return (frictions deducted) |
| 5 | **CAGR** | 8.35% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 9.51% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.68 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 0.76 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.40 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -20.67% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 64.04% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.19 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 73.54x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.28x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 4225.6 bps | STT, SEC, half-spread, and impact |
| 16 | **Estimated Slippage** | 1690.3 bps | Implementation shortfall |
| 17 | **Daily VaR (95%)** | 0.97% | Historical 95% Value-at-Risk |
| 18 | **Daily CVaR (95%)** | 1.55% | Expected Shortfall (Tail Risk) |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +9.23% | +7.85% | 7.37% | 0.79 | 0.91 | 0.79 | -9.90% | 67.3% | 12 |
| 1997 | PORTFOLIO | +18.15% | +16.83% | 11.47% | 1.29 | 1.39 | 1.33 | -12.68% | 63.4% | 12 |
| 1998 | PORTFOLIO | +17.76% | +16.04% | 9.64% | 1.46 | 1.60 | 1.76 | -9.11% | 73.9% | 12 |
| 1999 | PORTFOLIO | +50.98% | +48.31% | 12.97% | 3.57 | 5.68 | 5.01 | -9.63% | 63.9% | 10 |
| 2000 | PORTFOLIO | -7.52% | -10.29% | 12.28% | -1.00 | -1.12 | -0.63 | -16.42% | 60.4% | 10 |
| 2001 | PORTFOLIO | -1.52% | -2.34% | 3.98% | -1.09 | -1.23 | -0.38 | -6.24% | 63.5% | 10 |
| 2002 | PORTFOLIO | +5.00% | +4.38% | 3.91% | 0.61 | 0.81 | 1.13 | -3.87% | 73.5% | 10 |
| 2003 | PORTFOLIO | +31.02% | +29.80% | 10.17% | 2.73 | 3.61 | 6.90 | -4.32% | 65.0% | 10 |
| 2004 | PORTFOLIO | +3.74% | +2.71% | 10.81% | 0.07 | 0.07 | 0.18 | -15.12% | 57.5% | 10 |
| 2005 | PORTFOLIO | +28.84% | +28.27% | 7.91% | 3.32 | 4.38 | 3.93 | -7.20% | 63.5% | 10 |
| 2006 | PORTFOLIO | +23.33% | +21.91% | 10.89% | 1.83 | 2.28 | 1.32 | -16.65% | 58.9% | 10 |
| 2007 | PORTFOLIO | +21.42% | +18.56% | 12.74% | 1.30 | 1.65 | 1.84 | -10.06% | 61.5% | 10 |
| 2008 | PORTFOLIO | -6.66% | -7.40% | 3.71% | -2.53 | -1.97 | -0.89 | -8.29% | 78.6% | 10 |
| 2009 | PORTFOLIO | +21.53% | +19.91% | 10.83% | 1.65 | 1.83 | 3.00 | -6.63% | 74.6% | 10 |
| 2010 | PORTFOLIO | +6.16% | +4.78% | 8.88% | 0.31 | 0.32 | 0.48 | -9.91% | 61.1% | 10 |
| 2011 | PORTFOLIO | -5.22% | -5.78% | 9.57% | -0.81 | -0.91 | -0.50 | -11.49% | 63.1% | 10 |
| 2012 | PORTFOLIO | -5.51% | -7.02% | 9.92% | -0.91 | -1.16 | -0.44 | -16.13% | 55.2% | 10 |
| 2013 | PORTFOLIO | +25.67% | +24.87% | 10.69% | 2.14 | 2.72 | 2.40 | -10.38% | 59.6% | 10 |
| 2014 | PORTFOLIO | +13.98% | +13.01% | 9.52% | 1.16 | 1.56 | 1.68 | -7.74% | 59.8% | 10 |
| 2015 | PORTFOLIO | -3.69% | -5.95% | 11.69% | -0.68 | -0.69 | -0.35 | -17.04% | 60.0% | 10 |
| 2016 | PORTFOLIO | +0.26% | -1.73% | 7.01% | -0.53 | -0.55 | -0.30 | -5.79% | 62.3% | 10 |
| 2017 | PORTFOLIO | +18.88% | +17.80% | 6.68% | 2.37 | 3.33 | 6.39 | -2.79% | 57.7% | 10 |
| 2018 | PORTFOLIO | -9.19% | -10.94% | 9.19% | -1.41 | -1.42 | -0.63 | -17.35% | 59.8% | 10 |
| 2019 | PORTFOLIO | +6.89% | +5.57% | 7.03% | 0.51 | 0.56 | 1.00 | -5.60% | 59.4% | 10 |
| 2020 | PORTFOLIO | +7.75% | +4.16% | 9.02% | 0.24 | 0.18 | 0.48 | -8.62% | 81.3% | 10 |
| 2021 | PORTFOLIO | +17.32% | +15.66% | 10.03% | 1.36 | 1.79 | 2.79 | -5.62% | 61.3% | 10 |
| 2022 | PORTFOLIO | -6.77% | -8.03% | 5.49% | -1.83 | -1.68 | -0.76 | -10.63% | 71.2% | 10 |
| 2023 | PORTFOLIO | +7.16% | +5.46% | 7.37% | 0.47 | 0.62 | 0.74 | -7.39% | 56.1% | 10 |
| 2024 | PORTFOLIO | +6.72% | +5.72% | 9.77% | 0.38 | 0.39 | 0.48 | -11.79% | 61.5% | 10 |
| 2025 | PORTFOLIO | +21.54% | +19.85% | 8.37% | 2.13 | 2.78 | 5.04 | -3.93% | 63.0% | 10 |
| 2026 | PORTFOLIO | +25.22% | +24.59% | 16.16% | 1.40 | 1.82 | 2.81 | -8.76% | 65.9% | 7 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +12.91% | -8.72% | -12.99% | 10.96% | 0.84 | 298d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -9.02% | -36.42% | -17.36% | 7.61% | -1.91 | 246d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | -9.27% | -40.68% | -15.68% | 6.47% | -1.91 | 183d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | -0.43% | -10.99% | -6.53% | 9.34% | -0.10 | 47d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -8.57% | -12.46% | -10.63% | 5.49% | -1.94 | 90d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 9.99% | 18.51% | 0.43 | -56.78% |
| **NASDAQ** | 13.67% | 23.87% | 0.49 | -77.93% |
| **RUSSELL2000** | 9.98% | 22.66% | 0.35 | -59.89% |
| **KOSPI** | 10.13% | 25.80% | 0.32 | -71.63% |
| **KOSDAQ** | 2.96% | 27.25% | 0.04 | -90.78% |
| **CHINA_SSE** | 6.62% | 22.28% | 0.21 | -71.98% |
| **CHINA_SZSE** | 7.57% | 25.92% | 0.21 | -70.98% |
| **JAPAN_TSE** | 6.35% | 22.50% | 0.19 | -68.88% |
| **INDIA_NSE** | 11.15% | 19.93% | 0.46 | -59.86% |
| **INDIA_BSE** | 12.57% | 21.67% | 0.49 | -60.91% |
| **EUROPE_STOXX** | 10.49% | 21.93% | 0.39 | -72.68% |
| **VIETNAM_HOSE** | 13.22% | 21.32% | 0.53 | -47.67% |
| **TAIWAN_TWSE** | 7.88% | 20.94% | 0.28 | -66.22% |
| **AUSTRALIA_ASX** | 5.72% | 15.03% | 0.25 | -53.94% |
| **BRAZIL_B3** | 16.91% | 29.02% | 0.51 | -65.04% |
| **HKEX** | 5.94% | 24.18% | 0.16 | -65.18% |
| **SINGAPORE_SGX** | 4.55% | 17.79% | 0.14 | -67.72% |
| **CANADA_TSX** | 7.94% | 16.28% | 0.37 | -49.99% |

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
