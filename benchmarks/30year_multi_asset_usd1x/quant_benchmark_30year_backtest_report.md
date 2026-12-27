# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-28 00:36:33 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 8,000 bars (weekend bars dropped: 145)  
**Base Currency**: USD (Cash Rate Basis: `US_3M_TBILL`)  
**Target Markets**: SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA_SSE, CHINA_SZSE, JAPAN_TSE, INDIA_NSE, INDIA_BSE, EUROPE_STOXX, VIETNAM_HOSE, TAIWAN_TWSE, AUSTRALIA_ASX, BRAZIL_B3, HKEX, SINGAPORE_SGX, CANADA_TSX, TBILL_US, SHY, IEF, TLT, TIP, KTB_10Y, GOLD, SILVER, GOLD_MINERS, COMMODITY_DBC, COPPER, AGRI_DBA, DXY_USD, FX_JPY, FX_EUR, FX_AUD, SECTOR_TECH, SECTOR_SEMIS, SECTOR_ENERGY, SECTOR_HEALTH, REIT_US, SECTOR_STAPLES, SECTOR_UTILITIES, SECTOR_FINANCIALS, SECTOR_DEFENSE, CREDIT_HY, CREDIT_IG, CREDIT_EM  
**Architecture**: 46 Active Asset Sleeves (Registered Alpha Catalog: 44 strategies, not all invoked in index/sleeve mode)  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | $72,464 (100,000,320 KRW) | Base portfolio capital (USD) |
| 2 | **Final Net Equity** | $1,970,453.00 (2,719,225,140.00 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +3245.98% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +2619.22% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 10.96% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 9.86% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.90 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.13 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.60 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -18.41% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 57.14% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.22 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 70.93x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.23x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 2059.6 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 14.2 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 823.8 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 1.02% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 1.52% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 682 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 10.96% | 9.86% | 0.90 | -18.41% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 10.67% | 9.80% | 0.88 | -18.41% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 9.69% | 9.70% | 0.80 | -18.41% |
| `since_2007` (2007-01-01 ~ End) | 5,131 | 9.63% | 9.71% | 0.79 | -16.33% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 10.09% | 10.05% | 0.81 | -12.01% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +7.08% | +6.56% | 6.70% | 0.68 | 0.68 | 0.64 | -10.31% | 69.0% | 21 |
| 1997 | PORTFOLIO | +21.22% | +20.78% | 11.62% | 1.62 | 1.72 | 2.01 | -10.34% | 60.5% | 21 |
| 1998 | PORTFOLIO | +14.03% | +13.64% | 7.55% | 1.54 | 1.88 | 2.04 | -6.68% | 60.1% | 23 |
| 1999 | PORTFOLIO | +45.90% | +44.88% | 15.25% | 2.81 | 4.83 | 4.30 | -10.43% | 57.1% | 22 |
| 2000 | PORTFOLIO | -6.87% | -8.17% | 15.24% | -0.67 | -0.83 | -0.44 | -18.41% | 50.4% | 24 |
| 2001 | PORTFOLIO | -0.02% | -0.44% | 4.06% | -0.60 | -0.93 | -0.14 | -3.15% | 50.2% | 23 |
| 2002 | PORTFOLIO | +9.36% | +8.71% | 6.59% | 1.02 | 1.44 | 1.49 | -5.83% | 57.9% | 23 |
| 2003 | PORTFOLIO | +23.04% | +22.49% | 7.86% | 2.61 | 3.74 | 3.28 | -6.86% | 59.8% | 21 |
| 2004 | PORTFOLIO | +8.27% | +7.73% | 9.52% | 0.60 | 0.84 | 0.61 | -12.64% | 54.6% | 22 |
| 2005 | PORTFOLIO | +16.81% | +16.33% | 8.21% | 1.75 | 2.29 | 2.11 | -7.74% | 58.1% | 22 |
| 2006 | PORTFOLIO | +30.50% | +29.42% | 12.02% | 2.28 | 2.91 | 1.81 | -16.29% | 59.6% | 21 |
| 2007 | PORTFOLIO | +37.51% | +36.56% | 13.46% | 2.57 | 3.16 | 4.05 | -9.03% | 62.8% | 22 |
| 2008 | PORTFOLIO | +1.03% | +0.28% | 11.30% | -0.15 | -0.23 | 0.02 | -14.61% | 53.8% | 23 |
| 2009 | PORTFOLIO | +16.94% | +15.07% | 12.70% | 1.03 | 1.56 | 2.20 | -6.85% | 50.6% | 22 |
| 2010 | PORTFOLIO | +11.22% | +10.47% | 8.29% | 1.02 | 1.28 | 1.25 | -8.36% | 57.5% | 22 |
| 2011 | PORTFOLIO | +6.30% | +5.76% | 8.25% | 0.46 | 0.59 | 1.27 | -4.55% | 56.5% | 23 |
| 2012 | PORTFOLIO | +6.24% | +5.95% | 5.28% | 0.75 | 1.16 | 1.40 | -4.24% | 55.6% | 21 |
| 2013 | PORTFOLIO | +23.90% | +23.56% | 9.28% | 2.32 | 3.18 | 3.46 | -6.81% | 57.9% | 22 |
| 2014 | PORTFOLIO | +12.30% | +11.96% | 9.32% | 1.07 | 1.24 | 1.99 | -6.01% | 59.8% | 22 |
| 2015 | PORTFOLIO | -10.20% | -10.94% | 8.88% | -1.46 | -1.67 | -0.71 | -15.37% | 50.2% | 22 |
| 2016 | PORTFOLIO | +2.11% | +1.40% | 6.11% | -0.10 | -0.13 | 0.30 | -4.67% | 53.6% | 23 |
| 2017 | PORTFOLIO | +20.45% | +19.92% | 7.43% | 2.41 | 3.04 | 5.78 | -3.45% | 58.1% | 21 |
| 2018 | PORTFOLIO | -8.07% | -9.10% | 10.66% | -1.04 | -1.28 | -0.63 | -14.46% | 52.5% | 24 |
| 2019 | PORTFOLIO | +12.78% | +12.30% | 5.59% | 1.84 | 2.78 | 4.41 | -2.79% | 58.2% | 22 |
| 2020 | PORTFOLIO | +12.50% | +11.46% | 7.45% | 1.27 | 1.48 | 1.97 | -5.81% | 59.9% | 23 |
| 2021 | PORTFOLIO | +14.35% | +13.59% | 8.09% | 1.43 | 2.02 | 3.63 | -3.74% | 57.9% | 23 |
| 2022 | PORTFOLIO | -0.31% | -1.63% | 8.93% | -0.41 | -0.53 | -0.20 | -8.11% | 55.0% | 23 |
| 2023 | PORTFOLIO | +9.34% | +8.52% | 10.65% | 0.61 | 0.92 | 0.71 | -11.94% | 53.9% | 22 |
| 2024 | PORTFOLIO | +9.01% | +8.26% | 11.93% | 0.52 | 0.71 | 0.89 | -9.26% | 56.9% | 22 |
| 2025 | PORTFOLIO | +25.74% | +24.72% | 9.52% | 2.39 | 3.00 | 3.50 | -7.07% | 61.3% | 23 |
| 2026 | PORTFOLIO | +19.92% | +19.41% | 16.53% | 1.05 | 1.26 | 1.77 | -10.97% | 64.7% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +20.84% | +1.96% | -10.34% | 9.60% | 1.85 | 106d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -5.78% | -14.89% | -18.41% | 9.71% | -1.16 | 878d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +2.82% | -28.09% | -14.61% | 11.00% | -0.03 | 209d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +2.10% | -8.08% | -5.81% | 10.42% | 0.15 | 88d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -1.63% | -9.97% | -8.11% | 8.93% | -0.41 | 278d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 8.26% | 18.66% | 0.34 | -56.78% |
| **NASDAQ** | 10.66% | 24.07% | 0.36 | -77.93% |
| **RUSSELL2000** | 7.31% | 22.84% | 0.23 | -59.89% |
| **KOSPI** | 4.73% | 33.15% | 0.08 | -85.26% |
| **KOSDAQ** | -2.60% | 33.26% | -0.14 | -92.96% |
| **CHINA_SSE** | 4.75% | 22.82% | 0.12 | -69.16% |
| **CHINA_SZSE** | 4.76% | 26.41% | 0.10 | -68.54% |
| **JAPAN_TSE** | 2.65% | 24.35% | 0.03 | -68.19% |
| **INDIA_NSE** | 4.28% | 22.79% | 0.10 | -69.04% |
| **INDIA_BSE** | 7.39% | 23.70% | 0.23 | -70.42% |
| **EUROPE_STOXX** | 7.89% | 24.67% | 0.24 | -72.68% |
| **VIETNAM_HOSE** | 8.68% | 22.67% | 0.29 | -48.45% |
| **TAIWAN_TWSE** | 5.62% | 23.69% | 0.15 | -66.22% |
| **AUSTRALIA_ASX** | 4.38% | 19.88% | 0.12 | -68.18% |
| **BRAZIL_B3** | 10.31% | 34.72% | 0.24 | -79.54% |
| **HKEX** | 2.92% | 24.42% | 0.04 | -65.19% |
| **SINGAPORE_SGX** | 3.94% | 19.12% | 0.10 | -67.72% |
| **CANADA_TSX** | 6.57% | 19.13% | 0.24 | -62.74% |
| **TBILL_US** | 2.18% | 0.39% | 0.47 | -0.78% |
| **SHY** | 2.78% | 1.81% | 0.43 | -5.71% |
| **IEF** | 4.09% | 6.42% | 0.33 | -23.92% |
| **TLT** | 4.09% | 13.07% | 0.16 | -48.35% |
| **TIP** | 3.94% | 5.93% | 0.33 | -14.51% |
| **KTB_10Y** | -0.81% | 9.85% | -0.29 | -33.71% |
| **GOLD** | 10.55% | 17.44% | 0.49 | -45.56% |
| **SILVER** | 9.65% | 31.14% | 0.25 | -76.28% |
| **GOLD_MINERS** | 5.60% | 39.05% | 0.09 | -80.57% |
| **COMMODITY_DBC** | 5.09% | 18.72% | 0.17 | -76.36% |
| **COPPER** | 7.73% | 26.70% | 0.21 | -69.41% |
| **AGRI_DBA** | 0.76% | 16.43% | -0.08 | -69.38% |
| **DXY_USD** | 0.95% | 7.79% | -0.13 | -41.11% |
| **FX_JPY** | -1.37% | 10.24% | -0.33 | -56.95% |
| **FX_EUR** | 0.15% | 8.80% | -0.21 | -43.33% |
| **FX_AUD** | -0.16% | 12.28% | -0.18 | -47.90% |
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
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=14.2`).
   - Base currency: `USD`, cash-rate basis: `US_3M_TBILL`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
