# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-26 01:36:51 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 8,145 bars  
**Target Markets**: SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA_SSE, CHINA_SZSE, JAPAN_TSE, INDIA_NSE, INDIA_BSE, EUROPE_STOXX, VIETNAM_HOSE, TAIWAN_TWSE, AUSTRALIA_ASX, BRAZIL_B3, HKEX, SINGAPORE_SGX, CANADA_TSX, TBILL_US, SHY, IEF, TLT, TIP, KTB_10Y, GOLD, SILVER, GOLD_MINERS, COMMODITY_DBC, COPPER, AGRI_DBA, DXY_USD, FX_JPY, FX_EUR, FX_AUD, SECTOR_TECH, SECTOR_SEMIS, SECTOR_ENERGY, SECTOR_HEALTH, REIT_US, SECTOR_STAPLES, SECTOR_UTILITIES, SECTOR_FINANCIALS, SECTOR_DEFENSE, CREDIT_HY, CREDIT_IG, CREDIT_EM  
**Strategy Architecture**: 37 Multi-Factor Strategies & 2D Regime Multi-Model Ensemble  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | $72,464 (100,000,000 KRW) | Base portfolio capital |
| 2 | **Final Net Equity** | $4,759,004.14 (6,567,425,716.06 KRW) | Realized after all frictions |
| 3 | **Total Gross Return** | +10635.14% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +6467.43% | Net return (frictions deducted) |
| 5 | **CAGR** | 13.82% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 15.09% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.80 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.10 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.81 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -17.07% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 54.67% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.19 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 95.19x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.94x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 3827.4 bps | STT, SEC, half-spread, and impact |
| 16 | **Estimated Slippage** | 1531.0 bps | Implementation shortfall |
| 17 | **Daily VaR (95%)** | 1.40% | Historical 95% Value-at-Risk |
| 18 | **Daily CVaR (95%)** | 2.14% | Expected Shortfall (Tail Risk) |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +23.34% | +21.34% | 8.41% | 2.30 | 2.70 | 2.12 | -10.06% | 59.0% | 12 |
| 1997 | PORTFOLIO | +133.73% | +127.86% | 29.37% | 4.29 | 5.53 | 7.49 | -17.07% | 56.1% | 12 |
| 1998 | PORTFOLIO | +1.00% | +0.06% | 10.93% | -0.18 | -0.21 | 0.00 | -11.16% | 59.0% | 12 |
| 1999 | PORTFOLIO | +44.34% | +43.28% | 14.49% | 2.85 | 4.84 | 6.13 | -7.06% | 59.4% | 10 |
| 2000 | PORTFOLIO | +3.79% | +1.91% | 14.92% | -0.01 | -0.01 | 0.11 | -16.84% | 57.7% | 10 |
| 2001 | PORTFOLIO | +3.58% | +1.98% | 9.26% | -0.00 | -0.00 | 0.24 | -8.10% | 51.7% | 10 |
| 2002 | PORTFOLIO | -0.70% | -1.88% | 7.57% | -0.51 | -0.75 | -0.14 | -13.54% | 52.1% | 10 |
| 2003 | PORTFOLIO | +30.69% | +29.42% | 11.36% | 2.41 | 3.95 | 3.91 | -7.52% | 54.8% | 10 |
| 2004 | PORTFOLIO | -3.72% | -5.11% | 16.56% | -0.43 | -0.62 | -0.40 | -12.67% | 50.4% | 10 |
| 2005 | PORTFOLIO | +27.46% | +25.96% | 17.19% | 1.39 | 1.67 | 1.87 | -13.91% | 58.9% | 10 |
| 2006 | PORTFOLIO | +20.44% | +18.75% | 16.40% | 1.02 | 1.45 | 1.22 | -15.32% | 56.5% | 10 |
| 2007 | PORTFOLIO | +37.20% | +35.47% | 18.77% | 1.78 | 2.41 | 3.14 | -11.29% | 57.5% | 10 |
| 2008 | PORTFOLIO | +23.96% | +21.97% | 21.35% | 0.94 | 1.47 | 1.60 | -13.74% | 53.4% | 10 |
| 2009 | PORTFOLIO | +3.98% | +2.54% | 12.39% | 0.04 | 0.06 | 0.17 | -14.71% | 53.6% | 10 |
| 2010 | PORTFOLIO | +3.98% | +2.23% | 14.21% | 0.02 | 0.03 | 0.20 | -10.92% | 47.9% | 10 |
| 2011 | PORTFOLIO | -3.65% | -4.95% | 14.02% | -0.50 | -0.77 | -0.36 | -13.70% | 50.0% | 10 |
| 2012 | PORTFOLIO | -2.14% | -2.84% | 16.64% | -0.29 | -0.41 | -0.30 | -9.38% | 50.6% | 10 |
| 2013 | PORTFOLIO | +26.32% | +25.35% | 17.07% | 1.37 | 1.98 | 3.93 | -6.46% | 52.1% | 10 |
| 2014 | PORTFOLIO | +21.66% | +20.29% | 16.75% | 1.09 | 1.39 | 2.11 | -9.61% | 55.9% | 10 |
| 2015 | PORTFOLIO | -1.85% | -3.33% | 13.44% | -0.40 | -0.59 | -0.22 | -15.17% | 49.0% | 10 |
| 2016 | PORTFOLIO | +8.09% | +5.58% | 12.66% | 0.28 | 0.45 | 0.71 | -7.89% | 52.9% | 10 |
| 2017 | PORTFOLIO | +7.96% | +6.24% | 11.92% | 0.36 | 0.53 | 0.98 | -6.38% | 51.5% | 10 |
| 2018 | PORTFOLIO | -5.17% | -7.43% | 14.32% | -0.66 | -0.92 | -0.52 | -14.17% | 52.5% | 10 |
| 2019 | PORTFOLIO | +22.96% | +21.17% | 10.69% | 1.79 | 2.55 | 3.00 | -7.06% | 57.5% | 10 |
| 2020 | PORTFOLIO | +14.21% | +11.77% | 9.64% | 1.01 | 1.37 | 1.70 | -6.91% | 53.0% | 10 |
| 2021 | PORTFOLIO | +31.29% | +28.78% | 13.52% | 1.98 | 2.53 | 3.79 | -7.59% | 62.1% | 10 |
| 2022 | PORTFOLIO | +5.79% | +3.71% | 11.38% | 0.15 | 0.22 | 0.33 | -11.16% | 53.9% | 10 |
| 2023 | PORTFOLIO | +13.07% | +11.13% | 13.26% | 0.69 | 1.16 | 1.43 | -7.81% | 53.9% | 10 |
| 2024 | PORTFOLIO | +31.30% | +27.95% | 16.66% | 1.56 | 2.05 | 1.94 | -14.43% | 55.3% | 10 |
| 2025 | PORTFOLIO | +31.43% | +27.85% | 15.34% | 1.68 | 2.25 | 3.12 | -8.92% | 57.2% | 10 |
| 2026 | PORTFOLIO | +12.47% | +11.11% | 17.31% | 0.53 | 0.71 | 0.70 | -15.82% | 59.0% | 7 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +88.55% | +30.53% | -17.07% | 24.79% | 3.42 | 371d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | +0.94% | -8.81% | -16.84% | 11.16% | -0.41 | 122d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +29.78% | +6.63% | -13.74% | 19.44% | 1.37 | 36d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +4.02% | -6.25% | -4.88% | 10.58% | 0.33 | 29d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | +3.71% | -4.65% | -11.16% | 11.38% | 0.14 | 264d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 10.05% | 22.91% | 0.35 | -49.37% |
| **NASDAQ** | 12.44% | 27.37% | 0.38 | -75.50% |
| **RUSSELL2000** | 9.09% | 26.42% | 0.27 | -50.72% |
| **KOSPI** | 6.51% | 25.78% | 0.17 | -71.63% |
| **KOSDAQ** | -0.82% | 27.23% | -0.10 | -90.78% |
| **CHINA_SSE** | 6.21% | 25.81% | 0.16 | -64.81% |
| **CHINA_SZSE** | 6.19% | 29.00% | 0.14 | -67.51% |
| **JAPAN_TSE** | 4.40% | 26.14% | 0.09 | -66.94% |
| **INDIA_NSE** | 6.38% | 23.60% | 0.19 | -54.85% |
| **INDIA_BSE** | 8.87% | 25.90% | 0.27 | -54.34% |
| **EUROPE_STOXX** | 9.68% | 26.63% | 0.29 | -69.60% |
| **VIETNAM_HOSE** | 11.23% | 24.01% | 0.38 | -41.56% |
| **TAIWAN_TWSE** | 7.09% | 25.42% | 0.20 | -71.37% |
| **AUSTRALIA_ASX** | 6.17% | 21.53% | 0.19 | -49.33% |
| **BRAZIL_B3** | 12.09% | 35.30% | 0.29 | -77.87% |
| **HKEX** | 4.71% | 26.03% | 0.10 | -56.08% |
| **SINGAPORE_SGX** | 5.73% | 21.28% | 0.18 | -64.07% |
| **CANADA_TSX** | 8.36% | 22.21% | 0.29 | -44.73% |
| **TBILL_US** | 3.97% | 14.60% | 0.14 | -38.81% |
| **SHY** | 4.57% | 14.70% | 0.18 | -37.58% |
| **IEF** | 5.88% | 15.95% | 0.24 | -39.37% |
| **TLT** | 5.88% | 19.64% | 0.20 | -42.71% |
| **TIP** | 4.75% | 14.05% | 0.20 | -22.34% |
| **KTB_10Y** | 1.21% | 3.08% | -0.26 | -13.19% |
| **GOLD** | 11.44% | 21.21% | 0.45 | -42.24% |
| **SILVER** | 10.53% | 32.93% | 0.26 | -72.61% |
| **GOLD_MINERS** | 7.39% | 40.59% | 0.13 | -79.11% |
| **COMMODITY_DBC** | 5.66% | 22.16% | 0.17 | -72.42% |
| **COPPER** | 8.60% | 28.90% | 0.23 | -61.43% |
| **AGRI_DBA** | 2.75% | 20.30% | 0.04 | -64.13% |
| **DXY_USD** | 2.74% | 17.09% | 0.04 | -63.11% |
| **FX_JPY** | 0.25% | 17.75% | -0.10 | -51.50% |
| **FX_EUR** | 0.74% | 15.33% | -0.08 | -42.33% |
| **FX_AUD** | 1.68% | 16.97% | -0.02 | -41.00% |
| **SECTOR_TECH** | 13.48% | 28.81% | 0.40 | -79.88% |
| **SECTOR_SEMIS** | 17.15% | 36.78% | 0.41 | -81.86% |
| **SECTOR_ENERGY** | 10.27% | 29.87% | 0.28 | -65.14% |
| **SECTOR_HEALTH** | 11.93% | 21.91% | 0.45 | -35.30% |
| **REIT_US** | 10.55% | 27.63% | 0.31 | -56.05% |
| **SECTOR_STAPLES** | 9.37% | 20.33% | 0.36 | -52.60% |
| **SECTOR_UTILITIES** | 10.52% | 22.86% | 0.37 | -54.20% |
| **SECTOR_FINANCIALS** | 9.57% | 29.78% | 0.25 | -71.11% |
| **SECTOR_DEFENSE** | 14.89% | 24.68% | 0.52 | -48.21% |
| **CREDIT_HY** | 7.00% | 16.26% | 0.31 | -39.57% |
| **CREDIT_IG** | 6.50% | 16.43% | 0.27 | -42.99% |
| **CREDIT_EM** | 9.65% | 17.54% | 0.44 | -55.99% |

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
