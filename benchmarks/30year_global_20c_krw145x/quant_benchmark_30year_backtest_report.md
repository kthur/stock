# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-27 02:01:49 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 8,000 bars (weekend bars dropped: 145)  
**Base Currency**: KRW (Cash Rate Basis: `KRW_SHORT_RATE`)  
**Target Markets**: SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA_SSE, CHINA_SZSE, JAPAN_TSE, INDIA_NSE, INDIA_BSE, VIETNAM_HOSE, TAIWAN_TWSE, AUSTRALIA_ASX, BRAZIL_B3, HKEX, SINGAPORE_SGX, CANADA_TSX, TBILL_US, SHY, IEF, TLT, TIP, GOLD, SILVER, GOLD_MINERS, COMMODITY_DBC, COPPER, AGRI_DBA, DXY_USD, SECTOR_TECH, SECTOR_SEMIS, SECTOR_ENERGY, SECTOR_HEALTH, REIT_US, SECTOR_STAPLES, SECTOR_UTILITIES, SECTOR_FINANCIALS, SECTOR_DEFENSE, CREDIT_HY, CREDIT_IG, CREDIT_EM, BOND_DE_10Y, BOND_GB_10Y, BOND_JP_10Y, BOND_FR_10Y, BOND_IT_10Y, BOND_ES_10Y, BOND_NL_10Y, BOND_CH_10Y, BOND_SE_10Y, BOND_NO_10Y, BOND_CA_10Y, BOND_AU_10Y, BOND_NZ_10Y, BOND_KR_10Y, BOND_SG_10Y, BOND_PL_10Y, BOND_MX_10Y, BOND_ZA_10Y, BOND_IN_10Y, BOND_CN_BOND, BOND_BR_INFL, BOND_EM_LOCAL, EQ_DE_DAX, EQ_GB_FTSE, EQ_FR_CAC, EQ_CH_SMI, EQ_NL_AEX, EQ_IT_FTSEMIB, EQ_ES_IBEX, EQ_SE_OMX, EQ_NZ_NZX50, EQ_MX_IPC, EQ_ZA_TOP40, EQ_MY_KLSE, FX_CARRY_EUR, FX_CARRY_JPY, FX_CARRY_GBP, FX_CARRY_CHF, FX_CARRY_CAD, FX_CARRY_AUD, FX_CARRY_NZD, FX_CARRY_SEK, FX_CARRY_NOK, FX_CARRY_KRW, FX_CARRY_MXN, FX_CARRY_BRL, FX_CARRY_ZAR  
**Architecture**: 88 Active Asset Sleeves (Registered Alpha Catalog: 44 strategies, not all invoked in index/sleeve mode)  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | $72,464 (100,000,000 KRW) | Base portfolio capital (KRW) |
| 2 | **Final Net Equity** | $4,048,587.30 (5,587,050,479.68 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +10740.10% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +5487.05% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 13.51% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 13.47% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.86 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.11 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.63 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -21.57% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 55.26% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.21 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 98.41x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 3.10x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 3995.4 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 2632.2 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 1598.2 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 1.25% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 1.95% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 682 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 13.51% | 13.47% | 0.86 | -21.57% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 11.61% | 12.33% | 0.79 | -20.95% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 11.06% | 12.39% | 0.75 | -20.95% |
| `since_2007` (2007-06-01 ~ End) | 5,022 | 10.57% | 12.42% | 0.71 | -20.95% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 15.93% | 12.99% | 1.05 | -16.28% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +28.35% | +24.57% | 8.88% | 2.54 | 3.01 | 2.67 | -9.19% | 69.0% | 21 |
| 1997 | PORTFOLIO | +101.48% | +91.71% | 32.34% | 2.77 | 3.09 | 4.25 | -21.57% | 61.3% | 21 |
| 1998 | PORTFOLIO | -3.29% | -4.04% | 12.83% | -0.47 | -0.51 | -0.32 | -12.77% | 55.2% | 23 |
| 1999 | PORTFOLIO | +35.77% | +34.67% | 13.11% | 2.49 | 4.00 | 4.76 | -7.29% | 57.1% | 22 |
| 2000 | PORTFOLIO | +2.33% | +0.52% | 15.70% | -0.09 | -0.13 | 0.03 | -17.22% | 55.4% | 24 |
| 2001 | PORTFOLIO | -3.86% | -5.04% | 7.92% | -0.89 | -1.28 | -0.48 | -10.47% | 48.3% | 23 |
| 2002 | PORTFOLIO | +2.93% | +1.21% | 8.37% | -0.09 | -0.12 | 0.08 | -14.31% | 54.0% | 23 |
| 2003 | PORTFOLIO | +37.21% | +34.55% | 10.91% | 2.98 | 4.88 | 5.62 | -6.14% | 54.0% | 22 |
| 2004 | PORTFOLIO | +2.10% | -0.42% | 12.42% | -0.20 | -0.28 | -0.03 | -15.07% | 53.0% | 21 |
| 2005 | PORTFOLIO | +26.69% | +24.12% | 12.22% | 1.81 | 2.38 | 2.57 | -9.37% | 58.5% | 22 |
| 2006 | PORTFOLIO | +20.40% | +17.75% | 14.49% | 1.09 | 1.53 | 0.97 | -18.30% | 55.4% | 22 |
| 2007 | PORTFOLIO | +51.43% | +47.32% | 15.46% | 2.93 | 3.39 | 4.52 | -10.47% | 60.9% | 22 |
| 2008 | PORTFOLIO | +25.40% | +23.44% | 18.38% | 1.17 | 1.60 | 2.14 | -10.93% | 54.2% | 22 |
| 2009 | PORTFOLIO | +13.24% | +11.01% | 10.69% | 0.84 | 1.22 | 1.18 | -9.31% | 54.4% | 22 |
| 2010 | PORTFOLIO | +7.49% | +5.05% | 10.97% | 0.28 | 0.39 | 0.45 | -11.24% | 50.2% | 22 |
| 2011 | PORTFOLIO | +1.32% | -0.94% | 10.68% | -0.28 | -0.37 | -0.10 | -9.31% | 53.5% | 23 |
| 2012 | PORTFOLIO | -1.33% | -3.18% | 8.21% | -0.63 | -0.92 | -0.32 | -9.93% | 50.2% | 21 |
| 2013 | PORTFOLIO | +24.20% | +21.80% | 11.96% | 1.66 | 2.59 | 3.21 | -6.80% | 54.4% | 22 |
| 2014 | PORTFOLIO | +14.72% | +12.13% | 13.70% | 0.74 | 1.06 | 1.38 | -8.79% | 52.5% | 22 |
| 2015 | PORTFOLIO | -0.22% | -1.86% | 12.99% | -0.30 | -0.42 | -0.15 | -12.48% | 52.5% | 22 |
| 2016 | PORTFOLIO | +6.70% | +4.91% | 7.99% | 0.36 | 0.50 | 0.95 | -5.16% | 55.6% | 23 |
| 2017 | PORTFOLIO | +3.12% | +1.63% | 9.46% | -0.04 | -0.05 | 0.25 | -6.52% | 53.9% | 21 |
| 2018 | PORTFOLIO | -11.73% | -14.14% | 11.95% | -1.35 | -1.57 | -0.68 | -20.77% | 51.0% | 24 |
| 2019 | PORTFOLIO | +17.76% | +16.09% | 8.32% | 1.69 | 2.32 | 2.38 | -6.77% | 58.6% | 22 |
| 2020 | PORTFOLIO | +17.82% | +14.58% | 8.89% | 1.42 | 1.65 | 1.92 | -7.60% | 58.0% | 23 |
| 2021 | PORTFOLIO | +33.37% | +30.12% | 12.83% | 2.19 | 3.21 | 4.92 | -6.13% | 56.7% | 23 |
| 2022 | PORTFOLIO | +9.74% | +7.12% | 11.01% | 0.47 | 0.70 | 0.75 | -9.50% | 50.8% | 23 |
| 2023 | PORTFOLIO | +15.06% | +12.61% | 14.64% | 0.72 | 1.05 | 1.47 | -8.58% | 50.0% | 22 |
| 2024 | PORTFOLIO | +27.86% | +23.85% | 15.05% | 1.45 | 1.98 | 1.79 | -13.31% | 56.1% | 22 |
| 2025 | PORTFOLIO | +32.62% | +28.83% | 12.63% | 2.12 | 2.57 | 3.12 | -9.25% | 60.9% | 23 |
| 2026 | PORTFOLIO | +16.72% | +15.09% | 19.85% | 0.66 | 0.83 | 0.93 | -16.28% | 59.0% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +59.77% | +26.39% | -21.57% | 27.67% | 2.05 | 393d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -6.67% | -1.39% | -17.22% | 11.39% | -1.07 | 386d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +36.58% | +11.83% | -10.93% | 16.59% | 2.02 | 37d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +1.90% | -7.64% | -5.67% | 10.79% | 0.13 | 102d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | +7.12% | -5.24% | -9.50% | 11.01% | 0.46 | 250d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 10.21% | 21.51% | 0.38 | -49.37% |
| **NASDAQ** | 12.66% | 26.17% | 0.41 | -75.50% |
| **RUSSELL2000** | 9.24% | 25.06% | 0.29 | -50.72% |
| **KOSPI** | 6.63% | 26.27% | 0.18 | -71.63% |
| **KOSDAQ** | -0.83% | 27.48% | -0.10 | -90.78% |
| **CHINA_SSE** | 6.27% | 24.63% | 0.17 | -64.91% |
| **CHINA_SZSE** | 6.25% | 27.91% | 0.15 | -67.47% |
| **JAPAN_TSE** | 4.23% | 24.18% | 0.09 | -66.92% |
| **INDIA_NSE** | 6.39% | 22.95% | 0.19 | -55.02% |
| **INDIA_BSE** | 8.06% | 25.29% | 0.24 | -61.74% |
| **VIETNAM_HOSE** | 11.09% | 23.99% | 0.38 | -40.72% |
| **TAIWAN_TWSE** | 6.64% | 23.05% | 0.20 | -72.95% |
| **AUSTRALIA_ASX** | 6.37% | 21.06% | 0.21 | -48.94% |
| **BRAZIL_B3** | 8.48% | 36.43% | 0.18 | -84.19% |
| **HKEX** | 4.75% | 24.57% | 0.11 | -56.09% |
| **SINGAPORE_SGX** | 5.17% | 20.21% | 0.16 | -65.76% |
| **CANADA_TSX** | 8.48% | 21.24% | 0.31 | -50.17% |
| **TBILL_US** | 4.03% | 12.74% | 0.16 | -38.32% |
| **SHY** | 4.64% | 12.87% | 0.20 | -37.58% |
| **IEF** | 5.97% | 14.46% | 0.27 | -39.37% |
| **TLT** | 5.97% | 18.67% | 0.21 | -42.66% |
| **TIP** | 4.73% | 11.53% | 0.24 | -21.47% |
| **GOLD** | 11.42% | 19.22% | 0.49 | -42.25% |
| **SILVER** | 10.51% | 31.17% | 0.27 | -72.47% |
| **GOLD_MINERS** | 7.51% | 39.83% | 0.14 | -79.14% |
| **COMMODITY_DBC** | 5.64% | 20.01% | 0.18 | -72.28% |
| **COPPER** | 8.57% | 26.54% | 0.25 | -61.50% |
| **AGRI_DBA** | 2.67% | 18.22% | 0.04 | -64.14% |
| **DXY_USD** | 26.74% | 13739.97% | 0.00 | -63.07% |
| **SECTOR_TECH** | 13.72% | 27.69% | 0.42 | -79.88% |
| **SECTOR_SEMIS** | 17.47% | 35.86% | 0.43 | -82.11% |
| **SECTOR_ENERGY** | 10.45% | 28.85% | 0.29 | -64.99% |
| **SECTOR_HEALTH** | 12.14% | 20.56% | 0.49 | -35.30% |
| **REIT_US** | 10.71% | 26.72% | 0.33 | -56.17% |
| **SECTOR_STAPLES** | 9.53% | 18.83% | 0.40 | -52.60% |
| **SECTOR_UTILITIES** | 10.70% | 21.71% | 0.40 | -54.20% |
| **SECTOR_FINANCIALS** | 9.73% | 28.84% | 0.27 | -71.24% |
| **SECTOR_DEFENSE** | 15.16% | 23.32% | 0.56 | -47.47% |
| **CREDIT_HY** | 7.11% | 14.24% | 0.36 | -39.57% |
| **CREDIT_IG** | 6.61% | 14.92% | 0.31 | -42.99% |
| **CREDIT_EM** | 9.81% | 15.56% | 0.50 | -55.99% |
| **BOND_DE_10Y** | 2.92% | 12.62% | 0.07 | -33.47% |
| **BOND_GB_10Y** | 4.85% | 15.54% | 0.18 | -39.25% |
| **BOND_JP_10Y** | 1.26% | 16.33% | -0.05 | -52.89% |
| **BOND_FR_10Y** | 3.18% | 12.64% | 0.09 | -33.70% |
| **BOND_IT_10Y** | 4.06% | 13.21% | 0.16 | -33.84% |
| **BOND_ES_10Y** | 3.91% | 12.94% | 0.15 | -33.72% |
| **BOND_NL_10Y** | 3.23% | 12.61% | 0.10 | -33.50% |
| **BOND_CH_10Y** | 4.75% | 15.70% | 0.17 | -51.34% |
| **BOND_SE_10Y** | 4.85% | 15.93% | 0.18 | -45.20% |
| **BOND_NO_10Y** | 4.64% | 16.06% | 0.16 | -50.60% |
| **BOND_CA_10Y** | 6.19% | 14.14% | 0.30 | -41.51% |
| **BOND_AU_10Y** | 6.73% | 15.40% | 0.31 | -46.33% |
| **BOND_NZ_10Y** | 7.26% | 15.91% | 0.33 | -53.44% |
| **BOND_KR_10Y** | 4.67% | 6.17% | 0.43 | -20.29% |
| **BOND_SG_10Y** | 4.42% | 8.73% | 0.28 | -12.65% |
| **BOND_PL_10Y** | 5.56% | 17.07% | 0.21 | -44.52% |
| **BOND_MX_10Y** | 5.90% | 15.96% | 0.24 | -39.52% |
| **BOND_ZA_10Y** | 8.13% | 19.33% | 0.32 | -49.74% |
| **BOND_IN_10Y** | 4.29% | 10.19% | 0.22 | -20.13% |
| **BOND_CN_BOND** | 4.26% | 9.06% | 0.25 | -16.66% |
| **BOND_BR_INFL** | 2.94% | 20.39% | 0.05 | -39.16% |
| **BOND_EM_LOCAL** | 1.91% | 10.25% | -0.01 | -27.63% |
| **EQ_DE_DAX** | 6.22% | 23.33% | 0.18 | -65.49% |
| **EQ_GB_FTSE** | 4.86% | 20.92% | 0.14 | -60.02% |
| **EQ_FR_CAC** | 2.92% | 22.66% | 0.04 | -54.10% |
| **EQ_CH_SMI** | 7.74% | 20.04% | 0.29 | -58.57% |
| **EQ_NL_AEX** | 2.86% | 21.84% | 0.04 | -61.95% |
| **EQ_IT_FTSEMIB** | 1.61% | 24.27% | -0.02 | -69.40% |
| **EQ_ES_IBEX** | 2.74% | 23.39% | 0.03 | -64.14% |
| **EQ_SE_OMX** | 8.43% | 23.91% | 0.27 | -32.57% |
| **EQ_NZ_NZX50** | 9.47% | 16.51% | 0.45 | -41.95% |
| **EQ_MX_IPC** | 9.50% | 26.34% | 0.28 | -69.19% |
| **EQ_ZA_TOP40** | 4.56% | 22.36% | 0.11 | -50.47% |
| **EQ_MY_KLSE** | 2.10% | 22.52% | 0.00 | -79.45% |
| **FX_CARRY_EUR** | 2.15% | 11.56% | 0.01 | -38.65% |
| **FX_CARRY_JPY** | 0.69% | 15.79% | -0.08 | -49.72% |
| **FX_CARRY_GBP** | 4.64% | 13.94% | 0.19 | -42.87% |
| **FX_CARRY_CHF** | 3.52% | 15.16% | 0.10 | -52.63% |
| **FX_CARRY_CAD** | 4.22% | 13.28% | 0.17 | -41.13% |
| **FX_CARRY_AUD** | 5.84% | 14.52% | 0.26 | -46.60% |
| **FX_CARRY_NZD** | 6.17% | 15.07% | 0.28 | -53.15% |
| **FX_CARRY_SEK** | 2.62% | 14.89% | 0.04 | -50.96% |
| **FX_CARRY_NOK** | 4.02% | 15.23% | 0.13 | -47.53% |
| **FX_CARRY_KRW** | 4.49% | 0.23% | 10.71 | 0.00% |
| **FX_CARRY_MXN** | 9.89% | 14.57% | 0.54 | -39.15% |
| **FX_CARRY_BRL** | 11.42% | 17.94% | 0.53 | -55.78% |
| **FX_CARRY_ZAR** | 5.60% | 17.49% | 0.21 | -60.28% |

---

## 5. Methodology & Quantitative Governance

1. **Causal Integrity & Lookahead Check Status**:
   - Strictly enforced 1-bar execution lag between signal decision (`bar i`, info `< i`) and execution (`bar i+1`).
   - Automated lookahead test status: **`PASS`** (`lookahead_bias_detected`: `False`) across `8,000` daily bars.
   - Weekend bars dropped from unified calendar: `145`.

2. **Actual Executed Regime & Allocation Engine**:
   - Multi-asset preset runs rule-based 2D regime classification + `FourQuadrantMacroEngine` (Q1~Q4 7-sleeve risk parity, calm contango vol water-fill with drawdown guard `rolling_drawdown < 0.08`).
   - Note: `MarketRegimeDetector` GMM, `REGIME_OPTIMIZER_BLENDS`, `QUADRANT_SLEEVE_BUDGETS`, and `optimize_multi_model_blend` are **not invoked** inside `Historical30YrBacktester`.
   - Rebalance frequency: `24` bars (`682` actual logged rebalance events); configured target volatility: `12.0%`.

3. **Execution Frictions, Financing & Known Bias Disclosures**:
   - Market friction parameters sourced from `multi_asset_registry.py` / `MARKET_COST_REGISTRY` (STT, brokerage fee, dynamic half-spread, square-root + 3/2 capacity impact).
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=2632.2`).
   - Base currency: `KRW`, cash-rate basis: `KRW_SHORT_RATE`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
