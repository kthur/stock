# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-26 14:11:20 KST  
**Simulation Horizon**: 1996-01-01 ~ 2026-08-31  
**Total Trading Days**: 8,000 bars (weekend bars dropped: 145)  
**Base Currency**: KRW (Cash Rate Basis: `US_3M_PROXY_NO_KRW_SHORT_RATE`)  
**Target Markets**: SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA_SSE, CHINA_SZSE, JAPAN_TSE, INDIA_NSE, INDIA_BSE, EUROPE_STOXX, VIETNAM_HOSE, TAIWAN_TWSE, AUSTRALIA_ASX, BRAZIL_B3, HKEX, SINGAPORE_SGX, CANADA_TSX, TBILL_US, SHY, IEF, TLT, TIP, KTB_10Y, GOLD, SILVER, GOLD_MINERS, COMMODITY_DBC, COPPER, AGRI_DBA, DXY_USD, FX_JPY, FX_EUR, FX_AUD, SECTOR_TECH, SECTOR_SEMIS, SECTOR_ENERGY, SECTOR_HEALTH, REIT_US, SECTOR_STAPLES, SECTOR_UTILITIES, SECTOR_FINANCIALS, SECTOR_DEFENSE, CREDIT_HY, CREDIT_IG, CREDIT_EM  
**Architecture**: 46 Active Asset Sleeves (Registered Alpha Catalog: 44 strategies, not all invoked in index/sleeve mode)  

---

## 1. Executive Performance Summary

| # | Metric | Value | Target Constraint / Unit |
|---|---|---|---|
| 1 | **Initial Capital** | $72,464 (100,000,000 KRW) | Base portfolio capital (KRW) |
| 2 | **Final Net Equity** | $1,281,606.79 (1,768,617,365.90 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +2102.36% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +1668.62% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 9.47% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 8.98% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.83 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.03 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.54 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -17.51% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 57.05% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.21 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 80.11x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.52x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 2174.4 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 18.5 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 869.8 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 0.92% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 1.40% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 655 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 9.47% | 8.98% | 0.83 | -17.51% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 9.24% | 8.93% | 0.81 | -17.51% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 8.44% | 8.85% | 0.73 | -17.51% |
| `since_2007` (2007-06-01 ~ End) | 5,022 | 7.29% | 8.95% | 0.61 | -17.51% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 8.75% | 9.30% | 0.73 | -11.27% |

> **Currency / Cash-Rate Warning**: KRW uninvested cash and borrow drag use US 3M T-Bill (^IRX) proxy because no historical KRW CD91/call series is cached.

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +10.17% | +9.80% | 6.47% | 1.21 | 1.25 | 1.07 | -9.19% | 65.1% | 21 |
| 1997 | PORTFOLIO | +17.75% | +17.25% | 10.18% | 1.50 | 1.55 | 1.84 | -9.39% | 60.5% | 21 |
| 1998 | PORTFOLIO | +12.71% | +12.28% | 8.01% | 1.28 | 1.54 | 1.72 | -7.15% | 59.0% | 21 |
| 1999 | PORTFOLIO | +31.55% | +30.72% | 13.11% | 2.19 | 3.61 | 3.47 | -8.86% | 56.3% | 21 |
| 2000 | PORTFOLIO | -3.32% | -4.69% | 13.84% | -0.48 | -0.57 | -0.28 | -16.77% | 52.3% | 22 |
| 2001 | PORTFOLIO | +0.66% | +0.25% | 4.03% | -0.43 | -0.67 | 0.09 | -2.86% | 48.7% | 20 |
| 2002 | PORTFOLIO | +8.96% | +8.24% | 5.40% | 1.15 | 1.77 | 1.59 | -5.17% | 57.9% | 22 |
| 2003 | PORTFOLIO | +23.31% | +22.83% | 7.37% | 2.83 | 4.37 | 4.72 | -4.83% | 59.0% | 21 |
| 2004 | PORTFOLIO | +8.34% | +7.77% | 7.53% | 0.77 | 1.05 | 0.69 | -11.30% | 55.0% | 21 |
| 2005 | PORTFOLIO | +18.88% | +18.42% | 7.28% | 2.26 | 2.91 | 2.86 | -6.45% | 58.5% | 22 |
| 2006 | PORTFOLIO | +22.48% | +21.62% | 9.49% | 2.07 | 2.78 | 1.59 | -13.58% | 60.4% | 22 |
| 2007 | PORTFOLIO | +28.24% | +27.28% | 11.54% | 2.19 | 2.64 | 4.05 | -6.73% | 63.6% | 22 |
| 2008 | PORTFOLIO | -4.04% | -4.89% | 10.05% | -0.69 | -1.01 | -0.33 | -14.77% | 51.5% | 21 |
| 2009 | PORTFOLIO | +12.62% | +11.52% | 10.01% | 0.95 | 1.49 | 1.98 | -5.83% | 51.7% | 22 |
| 2010 | PORTFOLIO | +7.16% | +6.34% | 7.46% | 0.58 | 0.67 | 0.90 | -7.03% | 57.9% | 21 |
| 2011 | PORTFOLIO | +2.95% | +2.44% | 8.87% | 0.05 | 0.07 | 0.37 | -6.68% | 55.4% | 21 |
| 2012 | PORTFOLIO | +6.40% | +6.04% | 5.92% | 0.68 | 1.00 | 1.38 | -4.37% | 56.7% | 21 |
| 2013 | PORTFOLIO | +25.16% | +24.63% | 9.22% | 2.46 | 3.37 | 3.31 | -7.44% | 58.2% | 22 |
| 2014 | PORTFOLIO | +11.61% | +11.18% | 8.79% | 1.04 | 1.26 | 1.97 | -5.68% | 59.4% | 22 |
| 2015 | PORTFOLIO | -9.34% | -10.32% | 9.70% | -1.27 | -1.44 | -0.61 | -16.92% | 52.9% | 21 |
| 2016 | PORTFOLIO | +3.27% | +2.49% | 6.26% | 0.08 | 0.11 | 0.60 | -4.13% | 50.2% | 22 |
| 2017 | PORTFOLIO | +20.21% | +19.73% | 6.75% | 2.63 | 3.40 | 6.30 | -3.13% | 58.9% | 21 |
| 2018 | PORTFOLIO | -6.49% | -7.49% | 9.39% | -1.01 | -1.21 | -0.54 | -13.97% | 52.5% | 22 |
| 2019 | PORTFOLIO | +11.49% | +10.91% | 5.24% | 1.70 | 2.35 | 4.99 | -2.19% | 59.8% | 22 |
| 2020 | PORTFOLIO | +11.19% | +9.68% | 8.09% | 0.95 | 1.08 | 1.63 | -5.96% | 58.8% | 20 |
| 2021 | PORTFOLIO | +15.65% | +14.70% | 8.82% | 1.44 | 1.93 | 3.22 | -4.56% | 59.0% | 22 |
| 2022 | PORTFOLIO | -0.97% | -2.31% | 8.02% | -0.54 | -0.72 | -0.33 | -7.09% | 55.0% | 20 |
| 2023 | PORTFOLIO | +9.52% | +8.57% | 9.02% | 0.73 | 1.06 | 0.99 | -8.68% | 56.5% | 22 |
| 2024 | PORTFOLIO | +10.51% | +9.70% | 11.00% | 0.70 | 0.88 | 1.02 | -9.53% | 57.6% | 21 |
| 2025 | PORTFOLIO | +17.35% | +16.24% | 8.81% | 1.62 | 1.94 | 2.12 | -7.67% | 57.1% | 22 |
| 2026 | PORTFOLIO | +15.09% | +14.33% | 14.99% | 0.82 | 0.97 | 1.27 | -11.27% | 66.5% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +18.78% | +2.47% | -9.39% | 9.22% | 1.70 | 98d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -1.71% | -14.53% | -16.77% | 8.68% | -0.83 | 782d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | -5.32% | -25.98% | -16.27% | 9.96% | -0.85 | 264d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +2.27% | -7.12% | -5.96% | 10.78% | 0.16 | 94d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -2.31% | -8.20% | -7.09% | 8.02% | -0.55 | 269d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 8.26% | 18.66% | 0.34 | -56.78% |
| **NASDAQ** | 10.66% | 24.07% | 0.36 | -77.93% |
| **RUSSELL2000** | 7.31% | 22.84% | 0.23 | -59.89% |
| **KOSPI** | 6.63% | 26.27% | 0.18 | -71.63% |
| **KOSDAQ** | -0.83% | 27.48% | -0.10 | -90.78% |
| **CHINA_SSE** | 4.03% | 22.37% | 0.09 | -71.98% |
| **CHINA_SZSE** | 4.04% | 26.01% | 0.08 | -70.98% |
| **JAPAN_TSE** | 3.75% | 22.69% | 0.08 | -68.88% |
| **INDIA_NSE** | 8.95% | 19.92% | 0.35 | -59.86% |
| **INDIA_BSE** | 10.04% | 21.76% | 0.37 | -60.91% |
| **EUROPE_STOXX** | 8.00% | 22.11% | 0.27 | -72.68% |
| **VIETNAM_HOSE** | 10.68% | 21.32% | 0.41 | -47.67% |
| **TAIWAN_TWSE** | 5.58% | 21.03% | 0.17 | -66.22% |
| **AUSTRALIA_ASX** | 4.60% | 15.15% | 0.17 | -53.94% |
| **BRAZIL_B3** | 12.32% | 29.26% | 0.35 | -65.04% |
| **HKEX** | 2.94% | 24.38% | 0.04 | -65.18% |
| **SINGAPORE_SGX** | 2.96% | 17.94% | 0.05 | -67.72% |
| **CANADA_TSX** | 6.63% | 16.41% | 0.28 | -49.99% |
| **TBILL_US** | 2.18% | 0.39% | 0.47 | -0.78% |
| **SHY** | 2.78% | 1.81% | 0.43 | -5.71% |
| **IEF** | 4.09% | 6.42% | 0.33 | -23.92% |
| **TLT** | 4.09% | 13.07% | 0.16 | -48.35% |
| **TIP** | 3.94% | 5.93% | 0.33 | -14.51% |
| **KTB_10Y** | 1.21% | 3.08% | -0.26 | -13.19% |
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
   - Automated lookahead test status: **`NOT_RUN`** (`lookahead_bias_detected`: `None`) across `8,000` daily bars.
   - Weekend bars dropped from unified calendar: `145`.

2. **Actual Executed Regime & Allocation Engine**:
   - Multi-asset preset runs rule-based 2D regime classification + `FourQuadrantMacroEngine` (Q1~Q4 7-sleeve risk parity, calm contango vol water-fill with drawdown guard `rolling_drawdown < 0.08`).
   - Note: `MarketRegimeDetector` GMM, `REGIME_OPTIMIZER_BLENDS`, `QUADRANT_SLEEVE_BUDGETS`, and `optimize_multi_model_blend` are **not invoked** inside `Historical30YrBacktester`.
   - Rebalance frequency: `24` bars (`655` actual logged rebalance events); configured target volatility: `12.0%`.

3. **Execution Frictions, Financing & Known Bias Disclosures**:
   - Market friction parameters sourced from `multi_asset_registry.py` / `MARKET_COST_REGISTRY` (STT, brokerage fee, dynamic half-spread, square-root + 3/2 capacity impact).
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=18.5`).
   - Base currency: `KRW`, cash-rate basis: `US_3M_PROXY_NO_KRW_SHORT_RATE`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
