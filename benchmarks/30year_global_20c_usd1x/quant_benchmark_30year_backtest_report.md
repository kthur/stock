# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-27 02:01:49 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 8,000 bars (weekend bars dropped: 145)  
**Base Currency**: USD (Cash Rate Basis: `US_3M_TBILL`)  
**Target Markets**: SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA_SSE, CHINA_SZSE, JAPAN_TSE, INDIA_NSE, INDIA_BSE, VIETNAM_HOSE, TAIWAN_TWSE, AUSTRALIA_ASX, BRAZIL_B3, HKEX, SINGAPORE_SGX, CANADA_TSX, TBILL_US, SHY, IEF, TLT, TIP, GOLD, SILVER, GOLD_MINERS, COMMODITY_DBC, COPPER, AGRI_DBA, DXY_USD, SECTOR_TECH, SECTOR_SEMIS, SECTOR_ENERGY, SECTOR_HEALTH, REIT_US, SECTOR_STAPLES, SECTOR_UTILITIES, SECTOR_FINANCIALS, SECTOR_DEFENSE, CREDIT_HY, CREDIT_IG, CREDIT_EM, BOND_DE_10Y, BOND_GB_10Y, BOND_JP_10Y, BOND_FR_10Y, BOND_IT_10Y, BOND_ES_10Y, BOND_NL_10Y, BOND_CH_10Y, BOND_SE_10Y, BOND_NO_10Y, BOND_CA_10Y, BOND_AU_10Y, BOND_NZ_10Y, BOND_KR_10Y, BOND_SG_10Y, BOND_PL_10Y, BOND_MX_10Y, BOND_ZA_10Y, BOND_IN_10Y, BOND_CN_BOND, BOND_BR_INFL, BOND_EM_LOCAL, EQ_DE_DAX, EQ_GB_FTSE, EQ_FR_CAC, EQ_CH_SMI, EQ_NL_AEX, EQ_IT_FTSEMIB, EQ_ES_IBEX, EQ_SE_OMX, EQ_NZ_NZX50, EQ_MX_IPC, EQ_ZA_TOP40, EQ_MY_KLSE, FX_CARRY_EUR, FX_CARRY_JPY, FX_CARRY_GBP, FX_CARRY_CHF, FX_CARRY_CAD, FX_CARRY_AUD, FX_CARRY_NZD, FX_CARRY_SEK, FX_CARRY_NOK, FX_CARRY_KRW, FX_CARRY_MXN, FX_CARRY_BRL, FX_CARRY_ZAR  
**Architecture**: 88 Active Asset Sleeves (Registered Alpha Catalog: 44 strategies, not all invoked in index/sleeve mode)  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | $72,464 (100,000,320 KRW) | Base portfolio capital (USD) |
| 2 | **Final Net Equity** | $996,028.77 (1,374,519,702.60 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +1614.67% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +1274.52% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 8.61% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 8.06% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.82 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.02 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.52 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -16.65% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 56.54% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.21 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 73.53x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.32x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 2043.9 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 167.2 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 817.5 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 0.82% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 1.25% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 682 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 8.61% | 8.06% | 0.82 | -16.65% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 8.58% | 8.04% | 0.81 | -16.65% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 7.72% | 8.08% | 0.71 | -16.65% |
| `since_2007` (2007-06-01 ~ End) | 5,022 | 6.14% | 7.98% | 0.54 | -16.57% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 8.14% | 8.66% | 0.72 | -11.38% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +8.26% | +7.72% | 5.24% | 1.09 | 1.13 | 1.00 | -7.73% | 67.8% | 21 |
| 1997 | PORTFOLIO | +10.41% | +9.76% | 8.39% | 0.93 | 0.97 | 1.20 | -8.12% | 57.1% | 21 |
| 1998 | PORTFOLIO | +15.06% | +14.44% | 6.76% | 1.84 | 2.20 | 1.96 | -7.36% | 59.0% | 23 |
| 1999 | PORTFOLIO | +31.25% | +30.55% | 10.24% | 2.79 | 4.51 | 4.64 | -6.58% | 55.9% | 22 |
| 2000 | PORTFOLIO | -5.90% | -7.12% | 13.20% | -0.69 | -0.84 | -0.43 | -16.64% | 51.1% | 24 |
| 2001 | PORTFOLIO | -2.35% | -2.95% | 3.37% | -1.47 | -2.08 | -0.62 | -4.76% | 50.6% | 23 |
| 2002 | PORTFOLIO | +11.29% | +10.69% | 4.40% | 1.97 | 2.65 | 4.06 | -2.63% | 60.1% | 23 |
| 2003 | PORTFOLIO | +23.08% | +22.68% | 5.90% | 3.50 | 5.42 | 5.78 | -3.93% | 60.9% | 21 |
| 2004 | PORTFOLIO | +11.23% | +10.45% | 8.13% | 1.04 | 1.37 | 0.95 | -10.95% | 56.9% | 22 |
| 2005 | PORTFOLIO | +11.17% | +10.60% | 6.72% | 1.28 | 1.76 | 2.15 | -4.94% | 58.9% | 22 |
| 2006 | PORTFOLIO | +33.21% | +32.05% | 10.50% | 2.86 | 3.72 | 2.37 | -13.55% | 63.9% | 21 |
| 2007 | PORTFOLIO | +35.21% | +34.29% | 10.50% | 3.07 | 3.61 | 5.00 | -6.86% | 63.6% | 22 |
| 2008 | PORTFOLIO | -0.65% | -1.22% | 8.38% | -0.38 | -0.59 | -0.09 | -13.41% | 51.9% | 23 |
| 2009 | PORTFOLIO | +11.40% | +9.85% | 10.26% | 0.77 | 1.24 | 1.47 | -6.72% | 51.0% | 22 |
| 2010 | PORTFOLIO | +9.55% | +8.85% | 7.28% | 0.94 | 1.17 | 1.22 | -7.26% | 58.2% | 22 |
| 2011 | PORTFOLIO | +4.11% | +3.54% | 7.08% | 0.22 | 0.29 | 0.74 | -4.81% | 55.8% | 23 |
| 2012 | PORTFOLIO | +6.28% | +5.87% | 5.77% | 0.67 | 1.04 | 1.40 | -4.19% | 51.0% | 21 |
| 2013 | PORTFOLIO | +13.64% | +13.21% | 7.03% | 1.59 | 2.11 | 2.24 | -5.88% | 55.9% | 22 |
| 2014 | PORTFOLIO | +6.77% | +6.30% | 6.10% | 0.71 | 0.93 | 1.39 | -4.53% | 54.8% | 22 |
| 2015 | PORTFOLIO | -9.91% | -10.65% | 8.34% | -1.52 | -1.70 | -0.69 | -15.42% | 50.6% | 22 |
| 2016 | PORTFOLIO | +1.84% | +1.09% | 5.85% | -0.15 | -0.22 | 0.19 | -5.68% | 52.1% | 23 |
| 2017 | PORTFOLIO | +12.59% | +11.99% | 5.49% | 1.82 | 2.56 | 5.84 | -2.05% | 59.2% | 21 |
| 2018 | PORTFOLIO | -10.63% | -11.72% | 8.71% | -1.58 | -1.91 | -0.72 | -16.37% | 51.3% | 24 |
| 2019 | PORTFOLIO | +10.08% | +9.43% | 5.35% | 1.39 | 1.92 | 3.58 | -2.63% | 56.7% | 22 |
| 2020 | PORTFOLIO | +11.15% | +10.01% | 6.04% | 1.33 | 1.60 | 1.85 | -5.41% | 58.8% | 23 |
| 2021 | PORTFOLIO | +8.99% | +8.36% | 6.86% | 0.93 | 1.30 | 2.28 | -3.67% | 54.8% | 23 |
| 2022 | PORTFOLIO | -0.27% | -1.51% | 8.28% | -0.42 | -0.54 | -0.20 | -7.62% | 53.5% | 23 |
| 2023 | PORTFOLIO | +13.91% | +12.95% | 10.28% | 1.07 | 1.51 | 1.42 | -9.14% | 53.5% | 22 |
| 2024 | PORTFOLIO | +4.61% | +3.59% | 10.12% | 0.16 | 0.20 | 0.37 | -9.68% | 54.2% | 22 |
| 2025 | PORTFOLIO | +23.89% | +22.69% | 8.58% | 2.41 | 3.02 | 3.46 | -6.56% | 61.3% | 23 |
| 2026 | PORTFOLIO | +14.87% | +14.37% | 12.00% | 1.03 | 1.15 | 2.01 | -7.15% | 65.3% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +18.64% | +1.32% | -8.12% | 7.84% | 1.98 | 96d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -5.49% | -7.73% | -16.65% | 8.17% | -1.35 | 381d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +0.25% | -22.78% | -13.41% | 8.25% | -0.35 | 257d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +1.08% | -8.61% | -5.41% | 8.15% | 0.07 | 89d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -1.51% | -10.62% | -7.62% | 8.28% | -0.43 | 244d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 8.26% | 18.66% | 0.34 | -56.78% |
| **NASDAQ** | 10.66% | 24.07% | 0.36 | -77.93% |
| **RUSSELL2000** | 7.31% | 22.84% | 0.23 | -59.89% |
| **KOSPI** | 4.75% | 32.60% | 0.08 | -85.26% |
| **KOSDAQ** | -2.58% | 32.70% | -0.14 | -92.84% |
| **CHINA_SSE** | 4.77% | 22.77% | 0.12 | -69.22% |
| **CHINA_SZSE** | 4.78% | 26.41% | 0.11 | -68.58% |
| **JAPAN_TSE** | 2.43% | 23.46% | 0.02 | -70.28% |
| **INDIA_NSE** | 4.31% | 23.53% | 0.10 | -69.15% |
| **INDIA_BSE** | 6.54% | 24.35% | 0.19 | -70.53% |
| **VIETNAM_HOSE** | 8.68% | 22.67% | 0.29 | -48.45% |
| **TAIWAN_TWSE** | 5.13% | 22.84% | 0.14 | -71.90% |
| **AUSTRALIA_ASX** | 4.48% | 21.23% | 0.12 | -68.26% |
| **BRAZIL_B3** | 6.56% | 36.59% | 0.12 | -82.96% |
| **HKEX** | 2.89% | 24.43% | 0.04 | -65.19% |
| **SINGAPORE_SGX** | 3.31% | 19.75% | 0.07 | -73.91% |
| **CANADA_TSX** | 6.56% | 19.85% | 0.23 | -62.55% |
| **TBILL_US** | 2.18% | 0.39% | 0.47 | -0.78% |
| **SHY** | 2.78% | 1.81% | 0.43 | -5.71% |
| **IEF** | 4.09% | 6.42% | 0.33 | -23.92% |
| **TLT** | 4.09% | 13.07% | 0.16 | -48.35% |
| **TIP** | 3.94% | 5.93% | 0.33 | -14.51% |
| **GOLD** | 10.55% | 17.44% | 0.49 | -45.56% |
| **SILVER** | 9.65% | 31.14% | 0.25 | -76.28% |
| **GOLD_MINERS** | 5.60% | 39.05% | 0.09 | -80.57% |
| **COMMODITY_DBC** | 5.09% | 18.72% | 0.17 | -76.36% |
| **COPPER** | 7.73% | 26.70% | 0.21 | -69.41% |
| **AGRI_DBA** | 0.76% | 16.43% | -0.08 | -69.38% |
| **DXY_USD** | 0.95% | 7.79% | -0.13 | -41.11% |
| **SECTOR_TECH** | 11.70% | 25.72% | 0.38 | -82.05% |
| **SECTOR_SEMIS** | 15.39% | 34.56% | 0.39 | -86.24% |
| **SECTOR_ENERGY** | 8.49% | 27.20% | 0.24 | -71.26% |
| **SECTOR_HEALTH** | 10.15% | 17.13% | 0.48 | -39.17% |
| **REIT_US** | 8.73% | 24.46% | 0.28 | -73.07% |
| **SECTOR_STAPLES** | 7.59% | 14.78% | 0.38 | -35.89% |
| **SECTOR_UTILITIES** | 8.74% | 18.48% | 0.36 | -52.27% |
| **SECTOR_FINANCIALS** | 7.79% | 27.10% | 0.21 | -82.69% |
| **SECTOR_DEFENSE** | 13.12% | 20.82% | 0.53 | -59.72% |
| **CREDIT_HY** | 5.21% | 8.80% | 0.37 | -34.25% |
| **CREDIT_IG** | 4.72% | 8.11% | 0.33 | -24.95% |
| **CREDIT_EM** | 7.87% | 11.27% | 0.52 | -42.64% |
| **BOND_DE_10Y** | 2.41% | 10.13% | 0.04 | -36.39% |
| **BOND_GB_10Y** | 3.05% | 10.85% | 0.10 | -48.39% |
| **BOND_JP_10Y** | -0.48% | 11.04% | -0.22 | -60.47% |
| **BOND_FR_10Y** | 2.66% | 10.23% | 0.06 | -38.32% |
| **BOND_IT_10Y** | 3.54% | 10.99% | 0.14 | -40.17% |
| **BOND_ES_10Y** | 3.39% | 10.66% | 0.13 | -38.20% |
| **BOND_NL_10Y** | 2.71% | 10.21% | 0.07 | -38.66% |
| **BOND_CH_10Y** | 2.95% | 10.58% | 0.09 | -29.95% |
| **BOND_SE_10Y** | 3.05% | 12.35% | 0.09 | -45.60% |
| **BOND_NO_10Y** | 2.85% | 12.61% | 0.07 | -49.44% |
| **BOND_CA_10Y** | 4.37% | 9.09% | 0.26 | -26.20% |
| **BOND_AU_10Y** | 4.90% | 12.73% | 0.23 | -32.83% |
| **BOND_NZ_10Y** | 5.42% | 12.98% | 0.26 | -30.63% |
| **BOND_KR_10Y** | 4.16% | 12.05% | 0.18 | -38.61% |
| **BOND_SG_10Y** | 2.34% | 7.45% | 0.05 | -23.10% |
| **BOND_PL_10Y** | 4.91% | 15.17% | 0.19 | -51.67% |
| **BOND_MX_10Y** | 5.63% | 14.70% | 0.25 | -41.99% |
| **BOND_ZA_10Y** | 6.27% | 17.49% | 0.24 | -46.23% |
| **BOND_IN_10Y** | 2.94% | 8.27% | 0.11 | -19.01% |
| **BOND_CN_BOND** | 2.36% | 5.57% | 0.06 | -14.13% |
| **BOND_BR_INFL** | 1.03% | 20.31% | -0.05 | -42.25% |
| **BOND_EM_LOCAL** | 1.07% | 9.81% | -0.10 | -32.33% |
| **EQ_DE_DAX** | 5.69% | 24.07% | 0.15 | -68.52% |
| **EQ_GB_FTSE** | 3.00% | 20.03% | 0.05 | -65.10% |
| **EQ_FR_CAC** | 2.41% | 23.55% | 0.02 | -62.38% |
| **EQ_CH_SMI** | 5.84% | 18.20% | 0.21 | -53.01% |
| **EQ_NL_AEX** | 2.35% | 22.57% | 0.02 | -68.29% |
| **EQ_IT_FTSEMIB** | 1.11% | 25.21% | -0.04 | -75.12% |
| **EQ_ES_IBEX** | 2.23% | 24.28% | 0.01 | -71.38% |
| **EQ_SE_OMX** | 8.96% | 25.78% | 0.27 | -42.94% |
| **EQ_NZ_NZX50** | 8.88% | 17.63% | 0.39 | -65.75% |
| **EQ_MX_IPC** | 7.56% | 25.87% | 0.21 | -64.50% |
| **EQ_ZA_TOP40** | 3.16% | 24.70% | 0.05 | -58.59% |
| **EQ_MY_KLSE** | 0.30% | 21.18% | -0.08 | -86.84% |
| **FX_CARRY_EUR** | 1.65% | 8.95% | -0.04 | -36.60% |
| **FX_CARRY_JPY** | -1.09% | 10.17% | -0.30 | -52.61% |
| **FX_CARRY_GBP** | 2.79% | 8.85% | 0.09 | -40.15% |
| **FX_CARRY_CHF** | 1.69% | 9.93% | -0.03 | -32.18% |
| **FX_CARRY_CAD** | 2.37% | 7.86% | 0.05 | -32.65% |
| **FX_CARRY_AUD** | 3.96% | 11.68% | 0.17 | -36.79% |
| **FX_CARRY_NZD** | 4.29% | 12.03% | 0.19 | -34.66% |
| **FX_CARRY_SEK** | 0.80% | 11.09% | -0.11 | -46.60% |
| **FX_CARRY_NOK** | 2.17% | 11.64% | 0.01 | -48.68% |
| **FX_CARRY_KRW** | 2.64% | 12.83% | 0.05 | -52.13% |
| **FX_CARRY_MXN** | 7.95% | 10.69% | 0.56 | -36.67% |
| **FX_CARRY_BRL** | 9.45% | 15.41% | 0.48 | -43.19% |
| **FX_CARRY_ZAR** | 3.73% | 15.53% | 0.11 | -49.00% |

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
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=167.2`).
   - Base currency: `USD`, cash-rate basis: `US_3M_TBILL`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
