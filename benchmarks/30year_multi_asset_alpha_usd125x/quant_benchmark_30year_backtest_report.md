# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-28 00:38:49 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 7,990 bars (weekend bars dropped: 145)  
**Base Currency**: USD (Cash Rate Basis: `US_3M_TBILL`)  
**Target Markets**: SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA_SSE, JAPAN_TSE, INDIA_NSE, EUROPE_STOXX, VIETNAM_HOSE, TAIWAN_TWSE, AUSTRALIA_ASX, BRAZIL_B3, HKEX, SINGAPORE_SGX, CANADA_TSX, TBILL_US, SHY, IEF, TLT, TIP, KTB_10Y, GOLD, SILVER, GOLD_MINERS, COMMODITY_DBC, COPPER, AGRI_DBA, DXY_USD, SECTOR_TECH, SECTOR_SEMIS, SECTOR_ENERGY, SECTOR_HEALTH, REIT_US, SECTOR_STAPLES, SECTOR_UTILITIES, SECTOR_FINANCIALS, SECTOR_DEFENSE, CREDIT_HY, CREDIT_IG, CREDIT_EM  
**Architecture**: 41 Active Asset Sleeves (Registered Alpha Catalog: 44 strategies, not all invoked in index/sleeve mode)  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | $72,464 (100,000,320 KRW) | Base portfolio capital (USD) |
| 2 | **Final Net Equity** | $3,868,349.15 (5,338,321,827.00 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +7229.19% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +5238.30% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 13.37% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 11.12% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 1.00 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.25 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.69 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -19.41% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 57.32% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.24 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 78.00x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.46x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 2532.6 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 636.2 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 1013.1 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 1.15% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 1.71% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 682 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 7,990 | 13.37% | 11.12% | 1.00 | -19.41% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,729 | 13.14% | 11.04% | 0.99 | -19.41% |
| `since_2000` (2000-01-01 ~ End) | 6,946 | 12.20% | 11.03% | 0.92 | -19.41% |
| `since_2007` (2007-01-01 ~ End) | 5,125 | 11.80% | 11.10% | 0.88 | -17.96% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 12.73% | 11.31% | 0.94 | -12.96% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +8.52% | +7.97% | 6.94% | 0.86 | 0.88 | 0.79 | -10.10% | 69.3% | 21 |
| 1997 | PORTFOLIO | +21.89% | +21.07% | 13.21% | 1.44 | 1.48 | 1.74 | -12.13% | 59.8% | 21 |
| 1998 | PORTFOLIO | +14.33% | +13.79% | 7.98% | 1.48 | 1.76 | 1.89 | -7.28% | 59.0% | 23 |
| 1999 | PORTFOLIO | +51.38% | +50.34% | 16.00% | 3.02 | 5.24 | 4.60 | -10.94% | 56.7% | 22 |
| 2000 | PORTFOLIO | -6.59% | -7.92% | 15.87% | -0.63 | -0.76 | -0.41 | -19.41% | 51.1% | 24 |
| 2001 | PORTFOLIO | +0.67% | +0.20% | 4.20% | -0.43 | -0.67 | 0.05 | -3.75% | 53.5% | 23 |
| 2002 | PORTFOLIO | +11.91% | +11.02% | 7.66% | 1.18 | 1.66 | 1.76 | -6.27% | 57.7% | 23 |
| 2003 | PORTFOLIO | +30.12% | +29.26% | 9.91% | 2.75 | 3.99 | 3.82 | -7.65% | 58.5% | 21 |
| 2004 | PORTFOLIO | +18.29% | +17.17% | 11.35% | 1.34 | 1.90 | 1.31 | -13.15% | 54.8% | 22 |
| 2005 | PORTFOLIO | +22.82% | +21.54% | 9.70% | 2.01 | 2.78 | 2.87 | -7.50% | 55.4% | 22 |
| 2006 | PORTFOLIO | +32.66% | +31.08% | 13.12% | 2.22 | 2.87 | 2.00 | -15.50% | 61.1% | 21 |
| 2007 | PORTFOLIO | +43.08% | +41.41% | 14.91% | 2.64 | 3.22 | 4.25 | -9.75% | 62.8% | 22 |
| 2008 | PORTFOLIO | -0.32% | -1.54% | 13.02% | -0.27 | -0.39 | -0.09 | -17.16% | 51.1% | 22 |
| 2009 | PORTFOLIO | +20.23% | +18.28% | 13.17% | 1.24 | 1.96 | 2.55 | -7.18% | 50.8% | 22 |
| 2010 | PORTFOLIO | +15.80% | +14.68% | 10.00% | 1.27 | 1.62 | 1.61 | -9.12% | 58.9% | 22 |
| 2011 | PORTFOLIO | +8.74% | +7.84% | 9.88% | 0.59 | 0.77 | 1.40 | -5.59% | 57.3% | 24 |
| 2012 | PORTFOLIO | +8.20% | +7.55% | 6.77% | 0.82 | 1.27 | 1.51 | -5.01% | 54.4% | 21 |
| 2013 | PORTFOLIO | +25.24% | +24.64% | 10.56% | 2.14 | 2.87 | 3.08 | -8.00% | 58.9% | 22 |
| 2014 | PORTFOLIO | +16.32% | +15.72% | 11.63% | 1.18 | 1.40 | 2.11 | -7.45% | 60.8% | 22 |
| 2015 | PORTFOLIO | -11.18% | -12.22% | 11.34% | -1.25 | -1.30 | -0.68 | -17.94% | 51.9% | 22 |
| 2016 | PORTFOLIO | +3.75% | +2.60% | 7.12% | 0.08 | 0.11 | 0.43 | -6.11% | 53.1% | 23 |
| 2017 | PORTFOLIO | +27.02% | +25.96% | 8.85% | 2.71 | 3.48 | 6.25 | -4.16% | 56.9% | 21 |
| 2018 | PORTFOLIO | -7.82% | -9.46% | 12.26% | -0.93 | -1.09 | -0.58 | -16.45% | 52.1% | 24 |
| 2019 | PORTFOLIO | +15.63% | +14.65% | 6.48% | 1.95 | 2.89 | 4.12 | -3.56% | 57.9% | 22 |
| 2020 | PORTFOLIO | +18.26% | +16.19% | 8.88% | 1.60 | 1.81 | 2.21 | -7.31% | 61.1% | 23 |
| 2021 | PORTFOLIO | +21.76% | +20.42% | 10.69% | 1.72 | 2.41 | 4.32 | -4.72% | 58.6% | 23 |
| 2022 | PORTFOLIO | -0.63% | -2.51% | 9.62% | -0.47 | -0.61 | -0.28 | -9.11% | 55.0% | 23 |
| 2023 | PORTFOLIO | +9.63% | +8.47% | 10.74% | 0.60 | 0.91 | 0.68 | -12.55% | 55.0% | 22 |
| 2024 | PORTFOLIO | +12.38% | +10.96% | 12.74% | 0.70 | 0.94 | 1.10 | -9.97% | 57.2% | 22 |
| 2025 | PORTFOLIO | +31.21% | +29.32% | 10.41% | 2.62 | 3.31 | 3.97 | -7.39% | 63.6% | 23 |
| 2026 | PORTFOLIO | +23.51% | +22.28% | 19.17% | 1.06 | 1.23 | 1.94 | -11.48% | 65.3% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +20.27% | +4.38% | -12.13% | 10.80% | 1.59 | 113d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -1.95% | -13.73% | -19.41% | 10.30% | -0.72 | 702d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +1.62% | -27.82% | -17.16% | 12.63% | -0.12 | 240d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +1.11% | -8.54% | -7.31% | 11.46% | 0.05 | 95d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -2.51% | -8.95% | -9.11% | 9.62% | -0.48 | 376d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 10.09% | 18.69% | 0.43 | -55.50% |
| **NASDAQ** | 11.28% | 24.08% | 0.39 | -77.93% |
| **RUSSELL2000** | 8.47% | 22.85% | 0.28 | -59.04% |
| **KOSPI** | 5.84% | 33.20% | 0.12 | -85.26% |
| **KOSDAQ** | -2.60% | 33.28% | -0.14 | -92.96% |
| **CHINA_SSE** | 6.41% | 22.90% | 0.19 | -68.39% |
| **JAPAN_TSE** | 4.12% | 24.41% | 0.09 | -65.25% |
| **INDIA_NSE** | 5.60% | 22.92% | 0.16 | -69.04% |
| **EUROPE_STOXX** | 7.90% | 24.69% | 0.24 | -72.68% |
| **VIETNAM_HOSE** | 8.69% | 22.67% | 0.30 | -48.45% |
| **TAIWAN_TWSE** | 8.27% | 23.89% | 0.26 | -64.60% |
| **AUSTRALIA_ASX** | 8.47% | 20.16% | 0.32 | -66.01% |
| **BRAZIL_B3** | 10.32% | 34.74% | 0.24 | -79.54% |
| **HKEX** | 6.04% | 24.54% | 0.16 | -64.09% |
| **SINGAPORE_SGX** | 7.44% | 19.31% | 0.28 | -66.86% |
| **CANADA_TSX** | 8.87% | 19.30% | 0.36 | -61.37% |
| **TBILL_US** | 2.19% | 0.39% | 0.48 | -0.78% |
| **SHY** | 2.79% | 1.81% | 0.44 | -5.71% |
| **IEF** | 4.10% | 6.42% | 0.33 | -23.92% |
| **TLT** | 4.09% | 13.08% | 0.16 | -48.35% |
| **TIP** | 3.95% | 5.94% | 0.33 | -14.51% |
| **KTB_10Y** | -0.81% | 9.85% | -0.29 | -33.71% |
| **GOLD** | 10.57% | 17.45% | 0.49 | -45.56% |
| **SILVER** | 9.66% | 31.16% | 0.25 | -76.28% |
| **GOLD_MINERS** | 5.61% | 39.08% | 0.09 | -80.57% |
| **COMMODITY_DBC** | 5.10% | 18.73% | 0.17 | -76.36% |
| **COPPER** | 7.74% | 26.72% | 0.21 | -69.41% |
| **AGRI_DBA** | 0.76% | 16.44% | -0.08 | -69.38% |
| **DXY_USD** | 0.95% | 7.79% | -0.13 | -41.11% |
| **SECTOR_TECH** | 11.72% | 25.74% | 0.38 | -82.05% |
| **SECTOR_SEMIS** | 15.41% | 34.58% | 0.39 | -86.24% |
| **SECTOR_ENERGY** | 8.50% | 27.22% | 0.24 | -71.26% |
| **SECTOR_HEALTH** | 10.16% | 17.14% | 0.48 | -39.17% |
| **REIT_US** | 8.74% | 24.47% | 0.28 | -73.07% |
| **SECTOR_STAPLES** | 7.60% | 14.78% | 0.38 | -35.89% |
| **SECTOR_UTILITIES** | 8.75% | 18.49% | 0.37 | -52.27% |
| **SECTOR_FINANCIALS** | 7.80% | 27.12% | 0.21 | -82.69% |
| **SECTOR_DEFENSE** | 13.14% | 20.84% | 0.53 | -59.72% |
| **CREDIT_HY** | 5.22% | 8.80% | 0.37 | -34.25% |
| **CREDIT_IG** | 4.72% | 8.12% | 0.34 | -24.95% |
| **CREDIT_EM** | 7.88% | 11.28% | 0.52 | -42.64% |

---

## 5. Methodology & Quantitative Governance

1. **Causal Integrity & Lookahead Check Status**:
   - Strictly enforced 1-bar execution lag between signal decision (`bar i`, info `< i`) and execution (`bar i+1`).
   - Automated lookahead test status: **`PASS`** (`lookahead_bias_detected`: `False`) across `7,990` daily bars.
   - Weekend bars dropped from unified calendar: `145`.

2. **Actual Executed Regime & Allocation Engine**:
   - Multi-asset preset runs rule-based 2D regime classification + `FourQuadrantMacroEngine` (Q1~Q4 7-sleeve risk parity, calm contango vol water-fill with drawdown guard `rolling_drawdown < 0.08`).
   - Note: `MarketRegimeDetector` GMM, `REGIME_OPTIMIZER_BLENDS`, `QUADRANT_SLEEVE_BUDGETS`, and `optimize_multi_model_blend` are **not invoked** inside `Historical30YrBacktester`.
   - Rebalance frequency: `24` bars (`682` actual logged rebalance events); configured target volatility: `12.0%`.

3. **Execution Frictions, Financing & Known Bias Disclosures**:
   - Market friction parameters sourced from `multi_asset_registry.py` / `MARKET_COST_REGISTRY` (STT, brokerage fee, dynamic half-spread, square-root + 3/2 capacity impact).
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=636.2`).
   - Base currency: `USD`, cash-rate basis: `US_3M_TBILL`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
