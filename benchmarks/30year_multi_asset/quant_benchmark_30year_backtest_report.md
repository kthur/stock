# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-22 06:28:50 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 8,145 bars  
**Target Markets**: SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA_SSE, CHINA_SZSE, JAPAN_TSE, INDIA_NSE, INDIA_BSE, EUROPE_STOXX, VIETNAM_HOSE, TAIWAN_TWSE, AUSTRALIA_ASX, BRAZIL_B3, HKEX, SINGAPORE_SGX, CANADA_TSX, TBILL_US, SHY, IEF, TLT, TIP, KTB_10Y, GOLD, SILVER, GOLD_MINERS, COMMODITY_DBC, COPPER, AGRI_DBA, DXY_USD, FX_JPY, FX_EUR, FX_AUD, SECTOR_TECH, SECTOR_SEMIS, SECTOR_ENERGY, SECTOR_HEALTH, REIT_US, SECTOR_STAPLES, SECTOR_UTILITIES, SECTOR_FINANCIALS, SECTOR_DEFENSE, CREDIT_HY, CREDIT_IG, CREDIT_EM  
**Strategy Architecture**: 37 Multi-Factor Strategies & 2D Regime Multi-Model Ensemble  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | $72,464 (100,000,000 KRW) | Base portfolio capital |
| 2 | **Final Net Equity** | $4,298,424.26 (5,931,825,472.69 KRW) | Realized after all frictions |
| 3 | **Total Gross Return** | +9487.71% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +5831.83% | Net return (frictions deducted) |
| 5 | **CAGR** | 13.46% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 14.80% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.79 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.07 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.67 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -20.18% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 54.57% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.19 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 98.37x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 3.04x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 3930.9 bps | STT, SEC, half-spread, and impact |
| 16 | **Estimated Slippage** | 1572.4 bps | Implementation shortfall |
| 17 | **Daily VaR (95%)** | 1.36% | Historical 95% Value-at-Risk |
| 18 | **Daily CVaR (95%)** | 2.12% | Expected Shortfall (Tail Risk) |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +22.07% | +19.62% | 8.78% | 2.01 | 2.32 | 1.96 | -10.00% | 58.7% | 12 |
| 1997 | PORTFOLIO | +120.88% | +116.21% | 29.52% | 3.87 | 4.77 | 6.07 | -19.15% | 55.8% | 12 |
| 1998 | PORTFOLIO | -0.68% | -1.79% | 13.45% | -0.28 | -0.33 | -0.11 | -15.95% | 57.6% | 12 |
| 1999 | PORTFOLIO | +44.17% | +42.68% | 14.36% | 2.83 | 4.77 | 6.05 | -7.05% | 59.0% | 10 |
| 2000 | PORTFOLIO | +7.67% | +6.01% | 12.19% | 0.33 | 0.46 | 0.51 | -11.76% | 56.9% | 10 |
| 2001 | PORTFOLIO | +6.45% | +5.44% | 8.14% | 0.42 | 0.61 | 0.98 | -5.52% | 51.3% | 10 |
| 2002 | PORTFOLIO | +0.35% | -0.52% | 6.82% | -0.37 | -0.53 | -0.05 | -11.48% | 54.0% | 10 |
| 2003 | PORTFOLIO | +33.01% | +31.70% | 11.70% | 2.54 | 4.18 | 5.30 | -5.99% | 55.9% | 10 |
| 2004 | PORTFOLIO | -5.96% | -7.07% | 14.80% | -0.61 | -0.86 | -0.46 | -15.30% | 49.6% | 10 |
| 2005 | PORTFOLIO | +26.40% | +24.90% | 15.56% | 1.47 | 1.84 | 2.17 | -11.46% | 58.1% | 10 |
| 2006 | PORTFOLIO | +18.39% | +16.45% | 16.56% | 0.87 | 1.21 | 1.04 | -15.88% | 55.4% | 10 |
| 2007 | PORTFOLIO | +34.68% | +33.03% | 17.80% | 1.74 | 2.35 | 3.15 | -10.49% | 57.9% | 10 |
| 2008 | PORTFOLIO | +18.85% | +17.45% | 19.76% | 0.78 | 1.15 | 1.46 | -11.93% | 54.2% | 10 |
| 2009 | PORTFOLIO | +3.35% | +1.86% | 12.49% | -0.01 | -0.02 | 0.12 | -14.92% | 52.9% | 10 |
| 2010 | PORTFOLIO | -0.10% | -1.94% | 12.86% | -0.31 | -0.48 | -0.16 | -12.29% | 46.7% | 10 |
| 2011 | PORTFOLIO | +0.53% | -0.78% | 14.05% | -0.20 | -0.31 | -0.06 | -12.58% | 53.5% | 10 |
| 2012 | PORTFOLIO | -2.13% | -2.92% | 18.00% | -0.27 | -0.39 | -0.28 | -10.39% | 49.8% | 10 |
| 2013 | PORTFOLIO | +28.24% | +27.22% | 17.87% | 1.41 | 2.03 | 4.19 | -6.49% | 52.5% | 10 |
| 2014 | PORTFOLIO | +21.28% | +19.96% | 16.29% | 1.10 | 1.41 | 2.16 | -9.24% | 56.3% | 10 |
| 2015 | PORTFOLIO | -5.30% | -6.80% | 13.47% | -0.65 | -0.90 | -0.41 | -16.52% | 48.3% | 10 |
| 2016 | PORTFOLIO | +7.02% | +4.82% | 11.93% | 0.24 | 0.35 | 0.68 | -7.06% | 53.6% | 10 |
| 2017 | PORTFOLIO | +8.00% | +6.34% | 11.91% | 0.36 | 0.52 | 0.90 | -7.07% | 51.1% | 10 |
| 2018 | PORTFOLIO | -1.33% | -3.47% | 13.55% | -0.40 | -0.54 | -0.34 | -10.08% | 51.3% | 10 |
| 2019 | PORTFOLIO | +21.35% | +19.60% | 10.87% | 1.62 | 2.23 | 3.89 | -5.03% | 56.3% | 10 |
| 2020 | PORTFOLIO | +14.54% | +11.59% | 10.45% | 0.92 | 1.24 | 1.42 | -8.18% | 51.5% | 10 |
| 2021 | PORTFOLIO | +32.39% | +29.62% | 14.28% | 1.93 | 2.48 | 3.68 | -8.05% | 62.8% | 10 |
| 2022 | PORTFOLIO | +9.03% | +7.31% | 10.67% | 0.50 | 0.75 | 0.74 | -9.87% | 53.1% | 10 |
| 2023 | PORTFOLIO | +8.37% | +6.51% | 12.47% | 0.36 | 0.60 | 0.86 | -7.61% | 53.9% | 10 |
| 2024 | PORTFOLIO | +31.03% | +27.55% | 16.14% | 1.58 | 2.09 | 2.00 | -13.79% | 56.1% | 10 |
| 2025 | PORTFOLIO | +31.08% | +27.63% | 14.09% | 1.82 | 2.66 | 3.51 | -7.88% | 58.4% | 10 |
| 2026 | PORTFOLIO | +13.11% | +11.67% | 17.80% | 0.54 | 0.72 | 0.67 | -17.52% | 59.0% | 7 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +75.50% | +30.53% | -20.00% | 25.63% | 2.80 | 102d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | +8.63% | -8.81% | -11.76% | 9.27% | 0.33 | 647d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +22.81% | +6.63% | -11.93% | 18.10% | 1.09 | 163d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +2.53% | -6.25% | -5.43% | 11.96% | 0.17 | 36d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | +7.07% | -4.65% | -9.87% | 10.67% | 0.47 | 7d | PASS |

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
