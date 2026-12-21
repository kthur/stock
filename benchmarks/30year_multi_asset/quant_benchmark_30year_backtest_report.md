# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-21 07:56:04 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 8,145 bars  
**Target Markets**: SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA_SSE, CHINA_SZSE, JAPAN_TSE, INDIA_NSE, INDIA_BSE, EUROPE_STOXX, VIETNAM_HOSE, TAIWAN_TWSE, AUSTRALIA_ASX, BRAZIL_B3, HKEX, SINGAPORE_SGX, CANADA_TSX, TBILL_US, SHY, IEF, TLT, TIP, KTB_10Y, GOLD, SILVER, GOLD_MINERS, COMMODITY_DBC, COPPER, AGRI_DBA, DXY_USD, FX_JPY, FX_EUR, FX_AUD, SECTOR_TECH, SECTOR_SEMIS, SECTOR_ENERGY, SECTOR_HEALTH, REIT_US, SECTOR_STAPLES, SECTOR_UTILITIES, SECTOR_FINANCIALS, SECTOR_DEFENSE, CREDIT_HY, CREDIT_IG, CREDIT_EM  
**Strategy Architecture**: 37 Multi-Factor Strategies & 2D Regime Multi-Model Ensemble  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | $72,464 (100,000,000 KRW) | Base portfolio capital |
| 2 | **Final Net Equity** | $3,364,904.60 (4,643,568,351.56 KRW) | Realized after all frictions |
| 3 | **Total Gross Return** | +7217.57% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +4543.57% | Net return (frictions deducted) |
| 5 | **CAGR** | 12.61% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 14.53% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.75 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 0.99 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.60 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -21.16% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 55.24% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.18 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 91.51x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.83x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 4059.4 bps | STT, SEC, half-spread, and impact |
| 16 | **Estimated Slippage** | 1623.8 bps | Implementation shortfall |
| 17 | **Daily VaR (95%)** | 1.35% | Historical 95% Value-at-Risk |
| 18 | **Daily CVaR (95%)** | 2.09% | Expected Shortfall (Tail Risk) |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +22.16% | +20.94% | 7.06% | 2.68 | 3.27 | 2.97 | -7.05% | 66.1% | 12 |
| 1997 | PORTFOLIO | +106.60% | +104.70% | 30.64% | 3.35 | 4.07 | 4.95 | -21.16% | 61.0% | 12 |
| 1998 | PORTFOLIO | +0.45% | -0.74% | 13.14% | -0.21 | -0.25 | -0.04 | -16.60% | 59.6% | 12 |
| 1999 | PORTFOLIO | +41.24% | +39.57% | 14.16% | 2.65 | 4.21 | 5.51 | -7.18% | 58.2% | 10 |
| 2000 | PORTFOLIO | +3.79% | +2.32% | 12.37% | 0.03 | 0.03 | 0.18 | -12.91% | 58.1% | 10 |
| 2001 | PORTFOLIO | +4.01% | +3.26% | 6.77% | 0.19 | 0.27 | 0.57 | -5.74% | 54.8% | 10 |
| 2002 | PORTFOLIO | +1.37% | +0.55% | 6.55% | -0.22 | -0.35 | 0.05 | -10.82% | 53.3% | 10 |
| 2003 | PORTFOLIO | +36.57% | +35.08% | 12.48% | 2.65 | 4.18 | 5.01 | -7.00% | 56.3% | 10 |
| 2004 | PORTFOLIO | -8.31% | -9.38% | 13.32% | -0.85 | -1.17 | -0.55 | -17.04% | 50.0% | 10 |
| 2005 | PORTFOLIO | +28.02% | +26.66% | 15.97% | 1.54 | 1.88 | 2.19 | -12.18% | 58.1% | 10 |
| 2006 | PORTFOLIO | +20.57% | +18.50% | 16.63% | 0.99 | 1.38 | 1.13 | -16.33% | 55.4% | 10 |
| 2007 | PORTFOLIO | +36.09% | +34.50% | 18.13% | 1.79 | 2.42 | 3.37 | -10.23% | 57.5% | 10 |
| 2008 | PORTFOLIO | +16.79% | +15.39% | 18.57% | 0.72 | 1.05 | 1.33 | -11.55% | 53.4% | 10 |
| 2009 | PORTFOLIO | +1.82% | -0.31% | 12.26% | -0.19 | -0.28 | -0.02 | -14.70% | 54.4% | 10 |
| 2010 | PORTFOLIO | +3.02% | +1.22% | 12.24% | -0.06 | -0.10 | 0.12 | -10.04% | 50.2% | 10 |
| 2011 | PORTFOLIO | -0.23% | -1.48% | 14.35% | -0.24 | -0.39 | -0.13 | -11.73% | 50.8% | 10 |
| 2012 | PORTFOLIO | -1.71% | -2.95% | 14.98% | -0.33 | -0.50 | -0.28 | -10.65% | 49.4% | 10 |
| 2013 | PORTFOLIO | +18.49% | +17.28% | 17.50% | 0.87 | 1.19 | 1.96 | -8.84% | 54.8% | 10 |
| 2014 | PORTFOLIO | +23.38% | +22.38% | 15.75% | 1.29 | 1.71 | 2.78 | -8.05% | 54.0% | 10 |
| 2015 | PORTFOLIO | -2.50% | -3.91% | 12.61% | -0.47 | -0.66 | -0.28 | -14.22% | 50.2% | 10 |
| 2016 | PORTFOLIO | +4.68% | +2.18% | 11.51% | 0.02 | 0.02 | 0.30 | -7.20% | 54.4% | 10 |
| 2017 | PORTFOLIO | +4.77% | +3.53% | 10.06% | 0.15 | 0.22 | 0.55 | -6.45% | 51.5% | 10 |
| 2018 | PORTFOLIO | -2.73% | -4.57% | 11.85% | -0.55 | -0.73 | -0.43 | -10.76% | 51.3% | 10 |
| 2019 | PORTFOLIO | +14.65% | +13.33% | 10.39% | 1.09 | 1.37 | 2.83 | -4.72% | 55.6% | 10 |
| 2020 | PORTFOLIO | +16.99% | +13.59% | 11.72% | 0.99 | 1.34 | 1.45 | -9.36% | 51.9% | 10 |
| 2021 | PORTFOLIO | +33.86% | +31.07% | 15.15% | 1.92 | 2.44 | 3.65 | -8.51% | 59.8% | 10 |
| 2022 | PORTFOLIO | +6.72% | +5.10% | 10.49% | 0.30 | 0.45 | 0.54 | -9.36% | 55.0% | 10 |
| 2023 | PORTFOLIO | +8.44% | +6.93% | 11.87% | 0.42 | 0.67 | 1.03 | -6.70% | 54.6% | 10 |
| 2024 | PORTFOLIO | +27.13% | +24.05% | 16.55% | 1.33 | 1.70 | 1.51 | -15.91% | 55.7% | 10 |
| 2025 | PORTFOLIO | +27.00% | +23.93% | 13.13% | 1.67 | 2.35 | 2.68 | -8.93% | 55.0% | 10 |
| 2026 | PORTFOLIO | +15.84% | +14.19% | 19.07% | 0.64 | 0.79 | 0.76 | -18.77% | 59.5% | 7 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +72.30% | +30.53% | -21.16% | 26.78% | 2.56 | 310d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | +4.92% | -8.81% | -12.91% | 8.94% | -0.07 | 665d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +20.19% | +6.63% | -11.55% | 17.30% | 0.99 | 163d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +3.14% | -6.25% | -6.09% | 13.95% | 0.19 | 36d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | +4.86% | -4.65% | -9.36% | 10.49% | 0.27 | 7d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 12.97% | 22.91% | 0.48 | -49.37% |
| **NASDAQ** | 16.72% | 27.37% | 0.54 | -75.50% |
| **RUSSELL2000** | 12.97% | 26.42% | 0.41 | -50.72% |
| **KOSPI** | 10.11% | 25.78% | 0.31 | -71.63% |
| **KOSDAQ** | 2.95% | 27.23% | 0.04 | -90.78% |
| **CHINA_SSE** | 9.81% | 25.81% | 0.30 | -64.81% |
| **CHINA_SZSE** | 10.76% | 29.00% | 0.30 | -67.51% |
| **JAPAN_TSE** | 8.02% | 26.14% | 0.23 | -66.94% |
| **INDIA_NSE** | 9.38% | 23.60% | 0.31 | -54.85% |
| **INDIA_BSE** | 12.58% | 25.90% | 0.41 | -54.34% |
| **EUROPE_STOXX** | 13.62% | 26.63% | 0.44 | -69.60% |
| **VIETNAM_HOSE** | 14.47% | 24.01% | 0.52 | -41.56% |
| **TAIWAN_TWSE** | 10.60% | 25.42% | 0.34 | -71.37% |
| **AUSTRALIA_ASX** | 8.67% | 21.53% | 0.31 | -49.33% |
| **BRAZIL_B3** | 19.22% | 35.30% | 0.49 | -77.87% |
| **HKEX** | 8.31% | 26.03% | 0.24 | -56.08% |
| **SINGAPORE_SGX** | 8.15% | 21.28% | 0.29 | -64.07% |
| **CANADA_TSX** | 11.07% | 22.21% | 0.41 | -44.73% |
| **TBILL_US** | 5.09% | 14.60% | 0.21 | -38.81% |
| **SHY** | 5.71% | 14.70% | 0.25 | -37.58% |
| **IEF** | 7.23% | 15.95% | 0.33 | -39.37% |
| **TLT** | 7.94% | 19.64% | 0.30 | -42.71% |
| **TIP** | 5.79% | 14.05% | 0.27 | -22.34% |
| **KTB_10Y** | 1.25% | 3.08% | -0.24 | -13.19% |
| **GOLD** | 13.98% | 21.21% | 0.56 | -42.24% |
| **SILVER** | 16.79% | 32.93% | 0.45 | -72.61% |
| **GOLD_MINERS** | 16.54% | 40.59% | 0.36 | -79.11% |
| **COMMODITY_DBC** | 8.29% | 22.16% | 0.28 | -72.42% |
| **COPPER** | 13.25% | 28.90% | 0.39 | -61.43% |
| **AGRI_DBA** | 4.89% | 20.30% | 0.14 | -64.13% |
| **DXY_USD** | 4.25% | 17.09% | 0.13 | -63.11% |
| **FX_JPY** | 1.84% | 17.75% | -0.01 | -51.50% |
| **FX_EUR** | 1.93% | 15.33% | -0.00 | -42.33% |
| **FX_AUD** | 3.15% | 16.97% | 0.07 | -41.00% |
| **SECTOR_TECH** | 18.27% | 28.81% | 0.56 | -79.88% |
| **SECTOR_SEMIS** | 25.32% | 36.78% | 0.63 | -81.86% |
| **SECTOR_ENERGY** | 15.31% | 29.87% | 0.45 | -65.14% |
| **SECTOR_HEALTH** | 14.65% | 21.91% | 0.58 | -35.30% |
| **REIT_US** | 14.85% | 27.63% | 0.47 | -56.05% |
| **SECTOR_STAPLES** | 11.65% | 20.33% | 0.47 | -52.60% |
| **SECTOR_UTILITIES** | 13.44% | 22.86% | 0.50 | -54.20% |
| **SECTOR_FINANCIALS** | 14.53% | 29.78% | 0.42 | -71.11% |
| **SECTOR_DEFENSE** | 18.44% | 24.68% | 0.67 | -48.21% |
| **CREDIT_HY** | 8.42% | 16.26% | 0.39 | -39.57% |
| **CREDIT_IG** | 7.95% | 16.43% | 0.36 | -42.99% |
| **CREDIT_EM** | 11.35% | 17.54% | 0.53 | -55.99% |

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
