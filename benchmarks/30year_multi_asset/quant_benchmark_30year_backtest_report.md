# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-26 22:36:20 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 8,000 bars (weekend bars dropped: 145)  
**Base Currency**: KRW (Cash Rate Basis: `KRW_SHORT_RATE`)  
**Target Markets**: SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA_SSE, CHINA_SZSE, JAPAN_TSE, INDIA_NSE, INDIA_BSE, EUROPE_STOXX, VIETNAM_HOSE, TAIWAN_TWSE, AUSTRALIA_ASX, BRAZIL_B3, HKEX, SINGAPORE_SGX, CANADA_TSX, TBILL_US, SHY, IEF, TLT, TIP, KTB_10Y, GOLD, SILVER, GOLD_MINERS, COMMODITY_DBC, COPPER, AGRI_DBA, DXY_USD, FX_JPY, FX_EUR, FX_AUD, SECTOR_TECH, SECTOR_SEMIS, SECTOR_ENERGY, SECTOR_HEALTH, REIT_US, SECTOR_STAPLES, SECTOR_UTILITIES, SECTOR_FINANCIALS, SECTOR_DEFENSE, CREDIT_HY, CREDIT_IG, CREDIT_EM  
**Architecture**: 46 Active Asset Sleeves (Registered Alpha Catalog: 44 strategies, not all invoked in index/sleeve mode)  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | $72,464 (100,000,000 KRW) | Base portfolio capital (KRW) |
| 2 | **Final Net Equity** | $5,171,934.83 (7,137,270,065.78 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +11933.68% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +7037.27% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 14.39% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 15.93% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.80 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.07 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.62 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -23.28% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 54.81% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.19 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 84.86x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.67x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 3691.8 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 1530.9 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 1476.7 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 1.48% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 2.25% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 683 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 14.39% | 15.93% | 0.80 | -23.28% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 12.08% | 14.77% | 0.71 | -19.49% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 11.30% | 14.93% | 0.66 | -19.49% |
| `since_2007` (2007-06-01 ~ End) | 5,022 | 11.88% | 14.89% | 0.69 | -16.78% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 16.96% | 14.01% | 1.05 | -14.47% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +29.23% | +25.83% | 9.53% | 2.50 | 2.99 | 2.57 | -10.06% | 67.0% | 21 |
| 1997 | PORTFOLIO | +124.42% | +115.01% | 36.04% | 3.14 | 3.59 | 4.94 | -23.28% | 60.9% | 21 |
| 1998 | PORTFOLIO | -2.94% | -3.57% | 13.62% | -0.41 | -0.46 | -0.27 | -13.24% | 54.4% | 23 |
| 1999 | PORTFOLIO | +43.60% | +42.59% | 15.82% | 2.57 | 4.15 | 5.18 | -8.22% | 59.0% | 22 |
| 2000 | PORTFOLIO | +0.57% | -1.24% | 17.14% | -0.19 | -0.24 | -0.06 | -19.49% | 56.5% | 24 |
| 2001 | PORTFOLIO | -1.21% | -2.70% | 8.98% | -0.52 | -0.75 | -0.31 | -8.71% | 51.0% | 23 |
| 2002 | PORTFOLIO | -3.91% | -5.54% | 8.36% | -0.90 | -1.15 | -0.36 | -15.49% | 51.0% | 23 |
| 2003 | PORTFOLIO | +26.90% | +25.01% | 11.77% | 1.96 | 3.10 | 2.81 | -8.91% | 54.0% | 22 |
| 2004 | PORTFOLIO | -2.04% | -3.60% | 17.42% | -0.32 | -0.45 | -0.24 | -15.01% | 50.8% | 21 |
| 2005 | PORTFOLIO | +26.36% | +24.82% | 16.44% | 1.39 | 1.69 | 1.81 | -13.70% | 58.1% | 22 |
| 2006 | PORTFOLIO | +23.69% | +21.74% | 17.71% | 1.11 | 1.46 | 1.27 | -17.06% | 58.5% | 22 |
| 2007 | PORTFOLIO | +41.56% | +39.72% | 19.35% | 1.95 | 2.74 | 3.94 | -10.08% | 59.0% | 22 |
| 2008 | PORTFOLIO | +24.30% | +22.53% | 21.68% | 0.95 | 1.53 | 1.68 | -13.45% | 55.0% | 22 |
| 2009 | PORTFOLIO | +8.67% | +6.78% | 13.92% | 0.34 | 0.51 | 0.43 | -15.65% | 52.1% | 22 |
| 2010 | PORTFOLIO | +5.30% | +3.35% | 14.21% | 0.09 | 0.17 | 0.28 | -11.75% | 49.0% | 22 |
| 2011 | PORTFOLIO | -0.81% | -2.39% | 14.48% | -0.30 | -0.45 | -0.17 | -13.69% | 50.8% | 24 |
| 2012 | PORTFOLIO | -3.12% | -4.12% | 16.88% | -0.36 | -0.51 | -0.40 | -10.22% | 50.6% | 21 |
| 2013 | PORTFOLIO | +26.71% | +25.89% | 17.53% | 1.36 | 1.97 | 4.19 | -6.18% | 54.0% | 22 |
| 2014 | PORTFOLIO | +24.07% | +22.61% | 16.01% | 1.29 | 1.68 | 2.60 | -8.68% | 55.2% | 22 |
| 2015 | PORTFOLIO | -1.84% | -3.37% | 13.56% | -0.40 | -0.58 | -0.23 | -14.85% | 48.7% | 22 |
| 2016 | PORTFOLIO | +7.38% | +5.26% | 13.07% | 0.25 | 0.40 | 0.72 | -7.29% | 51.3% | 23 |
| 2017 | PORTFOLIO | +10.08% | +8.26% | 11.75% | 0.53 | 0.79 | 1.39 | -5.94% | 51.5% | 21 |
| 2018 | PORTFOLIO | -5.00% | -7.25% | 14.19% | -0.65 | -0.90 | -0.50 | -14.47% | 51.3% | 24 |
| 2019 | PORTFOLIO | +25.29% | +23.58% | 11.08% | 1.95 | 2.79 | 2.77 | -8.50% | 57.1% | 22 |
| 2020 | PORTFOLIO | +16.23% | +13.86% | 10.18% | 1.16 | 1.54 | 2.11 | -6.56% | 53.8% | 23 |
| 2021 | PORTFOLIO | +32.55% | +30.08% | 13.99% | 2.01 | 2.58 | 3.60 | -8.35% | 61.7% | 23 |
| 2022 | PORTFOLIO | +7.68% | +5.19% | 11.43% | 0.28 | 0.42 | 0.57 | -9.05% | 53.9% | 23 |
| 2023 | PORTFOLIO | +12.78% | +11.08% | 13.71% | 0.66 | 1.16 | 1.32 | -8.39% | 53.5% | 22 |
| 2024 | PORTFOLIO | +29.13% | +26.65% | 16.61% | 1.48 | 1.96 | 1.84 | -14.47% | 55.3% | 22 |
| 2025 | PORTFOLIO | +35.76% | +32.53% | 15.75% | 1.94 | 2.61 | 4.12 | -7.90% | 57.5% | 23 |
| 2026 | PORTFOLIO | +16.47% | +15.35% | 18.33% | 0.73 | 0.94 | 1.08 | -14.27% | 57.8% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +74.47% | +30.58% | -23.28% | 30.50% | 2.34 | 385d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -9.74% | -8.81% | -19.49% | 12.34% | -1.24 | 379d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +32.41% | +6.63% | -13.45% | 20.27% | 1.45 | 36d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +4.69% | -6.25% | -6.00% | 12.62% | 0.33 | 93d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | +5.19% | -4.65% | -9.05% | 11.43% | 0.27 | 247d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 10.24% | 23.12% | 0.36 | -49.37% |
| **NASDAQ** | 12.68% | 27.62% | 0.39 | -75.50% |
| **RUSSELL2000** | 9.27% | 26.66% | 0.27 | -50.72% |
| **KOSPI** | 6.63% | 26.27% | 0.18 | -71.63% |
| **KOSDAQ** | -0.83% | 27.48% | -0.10 | -90.78% |
| **CHINA_SSE** | 6.27% | 25.93% | 0.16 | -64.81% |
| **CHINA_SZSE** | 6.25% | 29.13% | 0.15 | -67.51% |
| **JAPAN_TSE** | 4.48% | 26.38% | 0.09 | -66.94% |
| **INDIA_NSE** | 6.38% | 23.60% | 0.19 | -54.85% |
| **INDIA_BSE** | 8.95% | 26.03% | 0.27 | -54.34% |
| **EUROPE_STOXX** | 9.86% | 26.87% | 0.29 | -69.60% |
| **VIETNAM_HOSE** | 11.23% | 24.01% | 0.38 | -41.56% |
| **TAIWAN_TWSE** | 7.16% | 25.54% | 0.20 | -71.37% |
| **AUSTRALIA_ASX** | 6.28% | 21.73% | 0.20 | -49.33% |
| **BRAZIL_B3** | 12.32% | 35.62% | 0.29 | -77.87% |
| **HKEX** | 4.80% | 26.26% | 0.11 | -56.08% |
| **SINGAPORE_SGX** | 5.84% | 21.47% | 0.18 | -64.07% |
| **CANADA_TSX** | 8.52% | 22.41% | 0.29 | -44.73% |
| **TBILL_US** | 4.05% | 14.73% | 0.14 | -38.81% |
| **SHY** | 4.66% | 14.83% | 0.18 | -37.58% |
| **IEF** | 5.99% | 16.09% | 0.25 | -39.37% |
| **TLT** | 5.99% | 19.82% | 0.20 | -42.71% |
| **TIP** | 4.75% | 14.05% | 0.20 | -22.34% |
| **KTB_10Y** | 1.21% | 3.08% | -0.26 | -13.19% |
| **GOLD** | 11.44% | 21.21% | 0.45 | -42.24% |
| **SILVER** | 10.53% | 32.93% | 0.26 | -72.61% |
| **GOLD_MINERS** | 7.53% | 40.96% | 0.13 | -79.11% |
| **COMMODITY_DBC** | 5.66% | 22.16% | 0.17 | -72.42% |
| **COPPER** | 8.60% | 28.90% | 0.23 | -61.43% |
| **AGRI_DBA** | 2.75% | 20.30% | 0.04 | -64.13% |
| **DXY_USD** | 2.79% | 17.24% | 0.05 | -63.11% |
| **FX_JPY** | 0.25% | 17.87% | -0.10 | -51.50% |
| **FX_EUR** | 0.74% | 15.34% | -0.08 | -42.33% |
| **FX_AUD** | 1.68% | 16.97% | -0.02 | -41.00% |
| **SECTOR_TECH** | 13.74% | 29.07% | 0.40 | -79.88% |
| **SECTOR_SEMIS** | 17.49% | 37.11% | 0.42 | -81.86% |
| **SECTOR_ENERGY** | 10.47% | 30.14% | 0.28 | -65.14% |
| **SECTOR_HEALTH** | 12.16% | 22.11% | 0.46 | -35.30% |
| **REIT_US** | 10.73% | 27.84% | 0.31 | -56.05% |
| **SECTOR_STAPLES** | 9.55% | 20.52% | 0.37 | -52.60% |
| **SECTOR_UTILITIES** | 10.72% | 23.07% | 0.38 | -54.20% |
| **SECTOR_FINANCIALS** | 9.76% | 30.04% | 0.26 | -71.11% |
| **SECTOR_DEFENSE** | 15.18% | 24.91% | 0.53 | -48.21% |
| **CREDIT_HY** | 7.13% | 16.41% | 0.31 | -39.57% |
| **CREDIT_IG** | 6.63% | 16.58% | 0.28 | -42.99% |
| **CREDIT_EM** | 9.84% | 17.70% | 0.44 | -55.99% |

---

## 5. Methodology & Quantitative Governance

1. **Causal Integrity & Lookahead Check Status**:
   - Strictly enforced 1-bar execution lag between signal decision (`bar i`, info `< i`) and execution (`bar i+1`).
   - Automated lookahead test status: **`PASS`** (`lookahead_bias_detected`: `False`) across `8,000` daily bars.
   - Weekend bars dropped from unified calendar: `145`.

2. **Actual Executed Regime & Allocation Engine**:
   - Multi-asset preset runs rule-based 2D regime classification + `FourQuadrantMacroEngine` (Q1~Q4 7-sleeve risk parity, calm contango vol water-fill with drawdown guard `rolling_drawdown < 0.08`).
   - Note: `MarketRegimeDetector` GMM, `REGIME_OPTIMIZER_BLENDS`, `QUADRANT_SLEEVE_BUDGETS`, and `optimize_multi_model_blend` are **not invoked** inside `Historical30YrBacktester`.
   - Rebalance frequency: `24` bars (`683` actual logged rebalance events); configured target volatility: `12.0%`.

3. **Execution Frictions, Financing & Known Bias Disclosures**:
   - Market friction parameters sourced from `multi_asset_registry.py` / `MARKET_COST_REGISTRY` (STT, brokerage fee, dynamic half-spread, square-root + 3/2 capacity impact).
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=1530.9`).
   - Base currency: `KRW`, cash-rate basis: `KRW_SHORT_RATE`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
