# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-02 23:53:37 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 8,089 bars  
**Target Markets**: KOSPI, KOSDAQ, SP500, NASDAQ, RUSSELL2000  
**Strategy Architecture**: 37 Multi-Factor Strategies & 2D Regime Multi-Model Ensemble  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | 100,000,000 KRW | Base portfolio capital |
| 2 | **Final Net Equity** | 1,430,110,610.83 KRW | Realized after all frictions |
| 3 | **Total Gross Return** | +3009.61% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +1330.11% | Net return (frictions deducted) |
| 5 | **CAGR** | 8.64% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 13.59% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.53 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 0.61 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.24 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -36.24% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 62.21% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.14 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 73.73x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.30x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 7744.2 bps | STT, SEC, half-spread, and impact |
| 16 | **Estimated Slippage** | 3097.7 bps | Implementation shortfall |
| 17 | **Daily VaR (95%)** | 1.42% | Historical 95% Value-at-Risk |
| 18 | **Daily CVaR (95%)** | 2.17% | Expected Shortfall (Tail Risk) |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +13.12% | +10.19% | 8.21% | 1.00 | 1.18 | 0.82 | -12.41% | 61.8% | 12 |
| 1997 | PORTFOLIO | +18.37% | +16.30% | 11.03% | 1.30 | 1.59 | 1.89 | -8.61% | 57.5% | 12 |
| 1998 | PORTFOLIO | +26.82% | +21.34% | 14.98% | 1.29 | 1.60 | 0.91 | -23.39% | 62.6% | 12 |
| 1999 | PORTFOLIO | +63.96% | +59.24% | 19.60% | 2.92 | 4.42 | 3.41 | -17.39% | 57.9% | 10 |
| 2000 | PORTFOLIO | -10.66% | -14.12% | 27.10% | -0.59 | -0.75 | -0.45 | -31.47% | 57.1% | 10 |
| 2001 | PORTFOLIO | +13.31% | +9.07% | 11.69% | 0.60 | 0.74 | 0.81 | -11.18% | 67.6% | 10 |
| 2002 | PORTFOLIO | +5.78% | +3.94% | 10.31% | 0.19 | 0.22 | 0.28 | -13.91% | 73.0% | 10 |
| 2003 | PORTFOLIO | +41.31% | +39.48% | 14.76% | 2.54 | 3.51 | 6.64 | -5.94% | 68.3% | 10 |
| 2004 | PORTFOLIO | +0.61% | -2.38% | 12.69% | -0.34 | -0.44 | -0.16 | -14.70% | 56.7% | 10 |
| 2005 | PORTFOLIO | +21.69% | +18.66% | 10.38% | 1.60 | 2.35 | 2.17 | -8.59% | 58.9% | 10 |
| 2006 | PORTFOLIO | -2.65% | -4.11% | 11.48% | -0.53 | -0.53 | -0.28 | -14.74% | 66.8% | 10 |
| 2007 | PORTFOLIO | +14.02% | +11.40% | 13.01% | 0.72 | 0.83 | 1.01 | -11.32% | 58.9% | 10 |
| 2008 | PORTFOLIO | -21.04% | -25.32% | 10.58% | -2.58 | -2.15 | -1.04 | -24.31% | 79.2% | 10 |
| 2009 | PORTFOLIO | +11.69% | +8.24% | 11.03% | 0.57 | 0.50 | 0.91 | -9.01% | 73.4% | 10 |
| 2010 | PORTFOLIO | +10.47% | +8.43% | 14.35% | 0.45 | 0.55 | 0.58 | -14.44% | 56.8% | 10 |
| 2011 | PORTFOLIO | -9.83% | -15.29% | 18.41% | -0.94 | -1.01 | -0.64 | -23.88% | 59.2% | 10 |
| 2012 | PORTFOLIO | +8.16% | +5.92% | 11.54% | 0.34 | 0.55 | 0.61 | -9.73% | 50.6% | 10 |
| 2013 | PORTFOLIO | +26.02% | +24.74% | 11.10% | 2.05 | 2.56 | 4.52 | -5.47% | 60.2% | 10 |
| 2014 | PORTFOLIO | +4.22% | +3.11% | 10.74% | 0.10 | 0.13 | 0.44 | -7.10% | 54.8% | 10 |
| 2015 | PORTFOLIO | -4.80% | -7.53% | 10.37% | -0.92 | -1.13 | -0.48 | -15.53% | 58.1% | 10 |
| 2016 | PORTFOLIO | +7.30% | +5.13% | 7.27% | 0.43 | 0.48 | 1.19 | -4.29% | 62.3% | 10 |
| 2017 | PORTFOLIO | +17.47% | +16.33% | 6.87% | 2.09 | 2.90 | 4.97 | -3.29% | 57.5% | 10 |
| 2018 | PORTFOLIO | +6.16% | +4.94% | 10.63% | 0.28 | 0.28 | 0.54 | -9.17% | 62.9% | 10 |
| 2019 | PORTFOLIO | +19.74% | +17.53% | 12.09% | 1.28 | 1.52 | 2.09 | -8.38% | 61.0% | 10 |
| 2020 | PORTFOLIO | +24.78% | +20.77% | 14.50% | 1.29 | 1.37 | 1.86 | -11.16% | 69.2% | 10 |
| 2021 | PORTFOLIO | +6.50% | +4.80% | 12.42% | 0.23 | 0.30 | 0.64 | -7.48% | 56.1% | 10 |
| 2022 | PORTFOLIO | -8.15% | -11.75% | 10.09% | -1.36 | -1.21 | -0.92 | -12.74% | 82.3% | 10 |
| 2023 | PORTFOLIO | +15.96% | +11.75% | 12.10% | 0.81 | 1.20 | 1.11 | -10.58% | 56.2% | 10 |
| 2024 | PORTFOLIO | +18.54% | +17.94% | 14.08% | 1.13 | 1.45 | 1.65 | -10.88% | 56.1% | 10 |
| 2025 | PORTFOLIO | +25.78% | +23.27% | 11.91% | 1.79 | 2.24 | 2.06 | -11.27% | 61.8% | 10 |
| 2026 | PORTFOLIO | +35.21% | +34.25% | 28.94% | 1.11 | 1.34 | 1.85 | -18.49% | 65.3% | 7 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +30.24% | +2.93% | -23.39% | 14.21% | 1.87 | 69d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -9.70% | -51.40% | -31.47% | 17.92% | -0.85 | 634d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | -28.35% | -42.26% | -31.28% | 10.49% | -3.00 | 143d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | -5.50% | -6.73% | -10.36% | 16.18% | -0.37 | 45d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -12.23% | -25.82% | -12.74% | 10.09% | -1.42 | 38d | PASS |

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
