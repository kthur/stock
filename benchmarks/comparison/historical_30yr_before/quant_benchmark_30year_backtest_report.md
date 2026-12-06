# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-11-26 01:13:28 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 8,089 bars  
**Target Markets**: KOSPI, KOSDAQ, SP500, NASDAQ, RUSSELL2000  
**Strategy Architecture**: 37 Multi-Factor Strategies & 2D Regime Multi-Model Ensemble  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | 100,000,000 KRW | Base portfolio capital |
| 2 | **Final Net Equity** | 1,147,853,297.60 KRW | Realized after all frictions |
| 3 | **Total Gross Return** | +3014.79% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +1047.85% | Net return (frictions deducted) |
| 5 | **CAGR** | 7.90% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 13.54% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.48 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 0.56 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.22 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -36.52% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 62.05% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.13 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 71.59x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.23x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 9952.2 bps | STT, SEC, half-spread, and impact |
| 16 | **Estimated Slippage** | 3980.9 bps | Implementation shortfall |
| 17 | **Daily VaR (95%)** | 1.42% | Historical 95% Value-at-Risk |
| 18 | **Daily CVaR (95%)** | 2.16% | Expected Shortfall (Tail Risk) |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +13.46% | +9.90% | 8.16% | 0.97 | 1.15 | 0.81 | -12.15% | 61.8% | 12 |
| 1997 | PORTFOLIO | +18.02% | +15.01% | 10.93% | 1.19 | 1.45 | 1.72 | -8.73% | 58.1% | 12 |
| 1998 | PORTFOLIO | +26.82% | +20.10% | 15.03% | 1.20 | 1.49 | 0.86 | -23.39% | 62.6% | 12 |
| 1999 | PORTFOLIO | +62.44% | +54.68% | 19.21% | 2.74 | 4.11 | 3.12 | -17.51% | 57.9% | 10 |
| 2000 | PORTFOLIO | -10.30% | -15.09% | 26.96% | -0.63 | -0.80 | -0.48 | -31.14% | 57.1% | 10 |
| 2001 | PORTFOLIO | +13.31% | +8.68% | 11.71% | 0.57 | 0.70 | 0.76 | -11.45% | 68.3% | 10 |
| 2002 | PORTFOLIO | +6.56% | +3.78% | 10.12% | 0.18 | 0.21 | 0.29 | -13.27% | 72.6% | 10 |
| 2003 | PORTFOLIO | +41.13% | +38.57% | 14.82% | 2.47 | 3.41 | 6.49 | -5.94% | 68.3% | 10 |
| 2004 | PORTFOLIO | +0.86% | -2.62% | 12.68% | -0.36 | -0.47 | -0.18 | -14.88% | 56.3% | 10 |
| 2005 | PORTFOLIO | +21.30% | +16.90% | 10.36% | 1.44 | 2.10 | 1.90 | -8.90% | 58.9% | 10 |
| 2006 | PORTFOLIO | -1.57% | -3.73% | 11.08% | -0.52 | -0.52 | -0.27 | -13.85% | 66.0% | 10 |
| 2007 | PORTFOLIO | +13.83% | +10.08% | 12.86% | 0.63 | 0.73 | 0.91 | -11.11% | 58.9% | 10 |
| 2008 | PORTFOLIO | -21.04% | -25.16% | 10.55% | -2.57 | -2.14 | -1.04 | -24.15% | 79.2% | 10 |
| 2009 | PORTFOLIO | +11.66% | +7.32% | 11.14% | 0.48 | 0.42 | 0.78 | -9.32% | 73.0% | 10 |
| 2010 | PORTFOLIO | +10.49% | +7.52% | 14.45% | 0.38 | 0.47 | 0.51 | -14.77% | 56.8% | 10 |
| 2011 | PORTFOLIO | -9.86% | -15.67% | 18.43% | -0.96 | -1.04 | -0.65 | -23.93% | 58.5% | 10 |
| 2012 | PORTFOLIO | +8.29% | +5.55% | 11.37% | 0.31 | 0.51 | 0.58 | -9.49% | 50.2% | 10 |
| 2013 | PORTFOLIO | +25.99% | +23.83% | 11.12% | 1.96 | 2.45 | 4.27 | -5.58% | 59.9% | 10 |
| 2014 | PORTFOLIO | +4.12% | +2.43% | 10.76% | 0.04 | 0.05 | 0.33 | -7.47% | 54.0% | 10 |
| 2015 | PORTFOLIO | -4.67% | -8.35% | 10.37% | -1.00 | -1.23 | -0.52 | -15.94% | 58.1% | 10 |
| 2016 | PORTFOLIO | +7.30% | +4.41% | 7.28% | 0.33 | 0.37 | 1.00 | -4.42% | 62.3% | 10 |
| 2017 | PORTFOLIO | +16.94% | +15.27% | 6.90% | 1.92 | 2.67 | 4.68 | -3.27% | 57.5% | 10 |
| 2018 | PORTFOLIO | +5.79% | +3.68% | 10.68% | 0.16 | 0.16 | 0.40 | -9.27% | 63.7% | 10 |
| 2019 | PORTFOLIO | +19.90% | +17.48% | 12.11% | 1.28 | 1.52 | 2.08 | -8.38% | 60.6% | 10 |
| 2020 | PORTFOLIO | +24.51% | +19.75% | 14.49% | 1.23 | 1.30 | 1.73 | -11.43% | 69.2% | 10 |
| 2021 | PORTFOLIO | +6.08% | +3.79% | 12.27% | 0.15 | 0.20 | 0.52 | -7.31% | 55.4% | 10 |
| 2022 | PORTFOLIO | -8.15% | -12.08% | 10.12% | -1.39 | -1.24 | -0.93 | -13.00% | 82.3% | 10 |
| 2023 | PORTFOLIO | +15.93% | +10.81% | 12.09% | 0.73 | 1.08 | 1.01 | -10.72% | 55.4% | 10 |
| 2024 | PORTFOLIO | +19.36% | +18.44% | 14.14% | 1.16 | 1.50 | 1.73 | -10.64% | 55.8% | 10 |
| 2025 | PORTFOLIO | +25.72% | +22.24% | 11.94% | 1.69 | 2.12 | 1.94 | -11.45% | 61.4% | 10 |
| 2026 | PORTFOLIO | +34.93% | +32.95% | 28.82% | 1.07 | 1.28 | 1.80 | -18.28% | 64.7% | 7 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +28.25% | +2.93% | -23.39% | 14.21% | 1.73 | 69d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -10.14% | -51.40% | -31.14% | 17.82% | -0.88 | 634d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | -28.58% | -42.26% | -31.33% | 10.48% | -3.00 | 143d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | -5.64% | -6.73% | -10.38% | 16.22% | -0.38 | 45d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -12.55% | -25.82% | -13.00% | 10.12% | -1.44 | 38d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **KOSPI** | 10.18% | 25.87% | 0.32 | -71.63% |
| **KOSDAQ** | 2.97% | 27.32% | 0.04 | -90.78% |
| **SP500** | 10.05% | 18.56% | 0.43 | -56.78% |
| **NASDAQ** | 13.75% | 23.93% | 0.49 | -77.93% |
| **RUSSELL2000** | 10.03% | 22.72% | 0.35 | -59.89% |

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
