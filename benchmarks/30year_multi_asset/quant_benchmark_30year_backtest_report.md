# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-30 08:12:00 KST  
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
| 2 | **Final Net Equity** | $5,198,506.06 (7,173,938,364.24 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +10886.27% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +7073.94% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 14.41% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 15.38% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.82 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.09 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.69 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -20.75% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 56.04% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.19 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 82.00x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.58x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 3541.5 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 718.1 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 1416.6 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 1.44% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 2.19% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 682 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 14.41% | 15.38% | 0.82 | -20.75% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 12.26% | 14.40% | 0.74 | -19.47% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 11.96% | 14.72% | 0.71 | -19.47% |
| `since_2007` (2007-01-01 ~ End) | 5,131 | 13.77% | 14.91% | 0.81 | -16.88% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 18.39% | 13.83% | 1.15 | -14.19% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +15.51% | +15.29% | 3.84% | 3.46 | 2.82 | 4.17 | -3.66% | 88.1% | 21 |
| 1997 | PORTFOLIO | +106.50% | +105.60% | 32.97% | 3.14 | 3.48 | 5.09 | -20.75% | 62.5% | 21 |
| 1998 | PORTFOLIO | -6.21% | -7.14% | 10.40% | -0.88 | -0.98 | -0.49 | -14.67% | 58.6% | 23 |
| 1999 | PORTFOLIO | +45.04% | +44.07% | 15.77% | 2.67 | 4.34 | 5.34 | -8.25% | 58.6% | 22 |
| 2000 | PORTFOLIO | +2.61% | +1.06% | 17.05% | -0.05 | -0.07 | 0.05 | -19.47% | 58.1% | 24 |
| 2001 | PORTFOLIO | +0.04% | -0.65% | 7.42% | -0.36 | -0.53 | -0.10 | -6.41% | 51.0% | 23 |
| 2002 | PORTFOLIO | -0.40% | -1.52% | 7.99% | -0.44 | -0.56 | -0.12 | -12.76% | 55.6% | 23 |
| 2003 | PORTFOLIO | +23.10% | +21.85% | 9.96% | 1.99 | 2.90 | 3.35 | -6.52% | 60.5% | 21 |
| 2004 | PORTFOLIO | -6.83% | -8.13% | 17.22% | -0.59 | -0.75 | -0.50 | -16.27% | 53.0% | 22 |
| 2005 | PORTFOLIO | +22.72% | +21.42% | 16.53% | 1.17 | 1.43 | 1.53 | -14.03% | 56.1% | 22 |
| 2006 | PORTFOLIO | +23.14% | +21.74% | 18.14% | 1.09 | 1.51 | 1.35 | -16.15% | 55.8% | 21 |
| 2007 | PORTFOLIO | +49.81% | +48.26% | 19.67% | 2.35 | 3.30 | 4.74 | -10.19% | 58.6% | 22 |
| 2008 | PORTFOLIO | +20.35% | +18.78% | 21.47% | 0.78 | 1.26 | 1.46 | -12.89% | 53.4% | 23 |
| 2009 | PORTFOLIO | +9.09% | +7.14% | 14.05% | 0.37 | 0.55 | 0.45 | -15.78% | 53.3% | 22 |
| 2010 | PORTFOLIO | +6.73% | +4.82% | 14.74% | 0.19 | 0.34 | 0.40 | -12.18% | 48.7% | 22 |
| 2011 | PORTFOLIO | -2.13% | -3.73% | 14.06% | -0.41 | -0.60 | -0.28 | -13.16% | 49.6% | 23 |
| 2012 | PORTFOLIO | -0.70% | -1.52% | 16.31% | -0.22 | -0.30 | -0.16 | -9.25% | 50.6% | 21 |
| 2013 | PORTFOLIO | +24.34% | +23.65% | 16.08% | 1.35 | 1.93 | 3.41 | -6.93% | 54.8% | 22 |
| 2014 | PORTFOLIO | +24.20% | +22.90% | 16.18% | 1.29 | 1.68 | 2.67 | -8.57% | 57.9% | 22 |
| 2015 | PORTFOLIO | +2.09% | +0.41% | 13.93% | -0.11 | -0.18 | 0.03 | -13.87% | 48.7% | 22 |
| 2016 | PORTFOLIO | +6.73% | +4.50% | 12.78% | 0.20 | 0.30 | 0.61 | -7.39% | 51.3% | 23 |
| 2017 | PORTFOLIO | +12.19% | +10.42% | 11.92% | 0.71 | 1.05 | 1.73 | -6.04% | 52.3% | 21 |
| 2018 | PORTFOLIO | -4.11% | -6.28% | 13.27% | -0.62 | -0.86 | -0.46 | -13.74% | 51.7% | 24 |
| 2019 | PORTFOLIO | +25.75% | +23.94% | 10.95% | 2.00 | 2.89 | 2.72 | -8.79% | 58.2% | 22 |
| 2020 | PORTFOLIO | +15.58% | +13.31% | 10.15% | 1.11 | 1.48 | 2.07 | -6.43% | 54.2% | 23 |
| 2021 | PORTFOLIO | +34.43% | +31.89% | 13.92% | 2.15 | 2.74 | 3.69 | -8.64% | 60.9% | 23 |
| 2022 | PORTFOLIO | +6.99% | +4.40% | 11.27% | 0.21 | 0.33 | 0.47 | -9.44% | 53.5% | 23 |
| 2023 | PORTFOLIO | +13.29% | +11.53% | 13.37% | 0.71 | 1.27 | 1.46 | -7.89% | 52.3% | 22 |
| 2024 | PORTFOLIO | +33.44% | +30.71% | 16.41% | 1.75 | 2.34 | 2.22 | -13.82% | 55.0% | 22 |
| 2025 | PORTFOLIO | +37.71% | +34.59% | 15.23% | 2.14 | 2.90 | 4.66 | -7.42% | 57.1% | 23 |
| 2026 | PORTFOLIO | +18.83% | +17.77% | 18.57% | 0.85 | 1.13 | 1.25 | -14.19% | 57.8% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +60.36% | +31.44% | -20.75% | 27.64% | 2.07 | 393d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -3.35% | -7.89% | -19.47% | 11.89% | -0.75 | 464d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +29.68% | +7.94% | -12.89% | 20.03% | 1.33 | 36d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +3.79% | -6.23% | -6.15% | 12.39% | 0.26 | 95d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | +4.40% | -3.97% | -9.44% | 11.27% | 0.21 | 248d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 12.08% | 23.13% | 0.44 | -46.60% |
| **NASDAQ** | 13.30% | 27.62% | 0.41 | -75.49% |
| **RUSSELL2000** | 10.44% | 26.66% | 0.32 | -49.36% |
| **KOSPI** | 7.75% | 26.30% | 0.22 | -71.63% |
| **KOSDAQ** | -0.83% | 27.48% | -0.10 | -90.78% |
| **CHINA_SSE** | 7.95% | 25.99% | 0.23 | -64.81% |
| **CHINA_SZSE** | 6.25% | 29.13% | 0.15 | -67.51% |
| **JAPAN_TSE** | 5.97% | 26.42% | 0.15 | -63.59% |
| **INDIA_NSE** | 7.71% | 23.71% | 0.24 | -54.85% |
| **INDIA_BSE** | 8.95% | 26.03% | 0.27 | -54.34% |
| **EUROPE_STOXX** | 9.86% | 26.87% | 0.29 | -69.60% |
| **VIETNAM_HOSE** | 11.23% | 24.01% | 0.38 | -41.56% |
| **TAIWAN_TWSE** | 9.83% | 25.72% | 0.30 | -69.99% |
| **AUSTRALIA_ASX** | 10.43% | 22.01% | 0.38 | -48.01% |
| **BRAZIL_B3** | 12.32% | 35.62% | 0.29 | -77.87% |
| **HKEX** | 7.97% | 26.38% | 0.23 | -56.08% |
| **SINGAPORE_SGX** | 9.39% | 21.65% | 0.34 | -63.48% |
| **CANADA_TSX** | 10.84% | 22.57% | 0.39 | -44.11% |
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
   - Rebalance frequency: `24` bars (`682` actual logged rebalance events); configured target volatility: `12.0%`.

3. **Execution Frictions, Financing & Known Bias Disclosures**:
   - Market friction parameters sourced from `multi_asset_registry.py` / `MARKET_COST_REGISTRY` (STT, brokerage fee, dynamic half-spread, square-root + 3/2 capacity impact).
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=718.1`).
   - Base currency: `KRW`, cash-rate basis: `KRW_SHORT_RATE`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
