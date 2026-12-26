# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-26 14:10:12 KST  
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
| 2 | **Final Net Equity** | $3,066,620.02 (4,231,935,624.19 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +6368.13% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +4131.94% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 12.52% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 15.00% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.73 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 0.97 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.54 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -23.12% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 54.50% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.17 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 91.50x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.88x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 3353.8 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 887.9 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 1341.5 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 1.38% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 2.16% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 656 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 12.52% | 15.00% | 0.73 | -23.12% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 10.27% | 13.94% | 0.63 | -18.43% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 9.84% | 14.13% | 0.59 | -18.43% |
| `since_2007` (2007-06-01 ~ End) | 5,022 | 10.43% | 14.19% | 0.63 | -16.35% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 15.00% | 13.37% | 0.96 | -16.35% |

> **Currency / Cash-Rate Warning**: KRW uninvested cash and borrow drag use US 3M T-Bill (^IRX) proxy because no historical KRW CD91/call series is cached.

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +24.87% | +23.35% | 9.08% | 2.35 | 2.71 | 2.37 | -9.83% | 65.5% | 21 |
| 1997 | PORTFOLIO | +115.30% | +110.31% | 33.45% | 3.24 | 3.64 | 5.23 | -21.11% | 62.1% | 21 |
| 1998 | PORTFOLIO | -9.69% | -10.36% | 12.52% | -0.99 | -1.14 | -0.58 | -17.76% | 52.9% | 21 |
| 1999 | PORTFOLIO | +37.60% | +36.53% | 14.09% | 2.45 | 3.93 | 5.07 | -7.20% | 57.5% | 21 |
| 2000 | PORTFOLIO | +5.36% | +3.86% | 14.52% | 0.13 | 0.17 | 0.24 | -16.31% | 58.5% | 22 |
| 2001 | PORTFOLIO | -2.01% | -3.15% | 8.70% | -0.59 | -0.79 | -0.35 | -8.94% | 51.3% | 20 |
| 2002 | PORTFOLIO | -3.01% | -4.19% | 7.16% | -0.86 | -1.20 | -0.31 | -13.67% | 51.3% | 22 |
| 2003 | PORTFOLIO | +26.39% | +25.43% | 10.56% | 2.22 | 3.52 | 4.55 | -5.59% | 55.2% | 21 |
| 2004 | PORTFOLIO | -8.03% | -9.21% | 16.38% | -0.68 | -0.86 | -0.53 | -17.52% | 49.2% | 22 |
| 2005 | PORTFOLIO | +23.56% | +22.19% | 16.66% | 1.21 | 1.47 | 1.63 | -13.59% | 59.2% | 22 |
| 2006 | PORTFOLIO | +14.16% | +13.00% | 15.95% | 0.69 | 0.90 | 0.71 | -18.43% | 57.7% | 21 |
| 2007 | PORTFOLIO | +49.17% | +47.04% | 19.03% | 2.37 | 3.33 | 4.53 | -10.38% | 58.2% | 22 |
| 2008 | PORTFOLIO | +21.85% | +19.93% | 20.55% | 0.87 | 1.39 | 1.72 | -11.60% | 52.7% | 22 |
| 2009 | PORTFOLIO | +3.49% | +2.22% | 12.23% | 0.02 | 0.03 | 0.15 | -14.59% | 52.5% | 22 |
| 2010 | PORTFOLIO | +1.36% | -0.08% | 13.32% | -0.16 | -0.26 | -0.01 | -11.05% | 47.5% | 21 |
| 2011 | PORTFOLIO | -2.37% | -3.56% | 13.69% | -0.41 | -0.64 | -0.26 | -13.42% | 51.9% | 21 |
| 2012 | PORTFOLIO | -1.59% | -2.26% | 16.80% | -0.25 | -0.36 | -0.25 | -8.99% | 50.2% | 21 |
| 2013 | PORTFOLIO | +26.40% | +25.51% | 17.08% | 1.38 | 1.99 | 3.95 | -6.45% | 52.1% | 22 |
| 2014 | PORTFOLIO | +19.08% | +17.97% | 16.02% | 1.00 | 1.29 | 1.87 | -9.60% | 53.6% | 22 |
| 2015 | PORTFOLIO | -2.42% | -3.72% | 13.14% | -0.44 | -0.63 | -0.26 | -14.44% | 47.9% | 21 |
| 2016 | PORTFOLIO | +6.27% | +4.68% | 10.98% | 0.24 | 0.38 | 0.76 | -6.14% | 49.8% | 22 |
| 2017 | PORTFOLIO | +8.26% | +6.80% | 11.17% | 0.43 | 0.64 | 1.10 | -6.17% | 51.9% | 21 |
| 2018 | PORTFOLIO | -4.68% | -6.61% | 13.25% | -0.65 | -0.87 | -0.51 | -12.84% | 51.3% | 22 |
| 2019 | PORTFOLIO | +20.94% | +19.49% | 10.24% | 1.71 | 2.36 | 2.61 | -7.46% | 57.9% | 22 |
| 2020 | PORTFOLIO | +14.21% | +11.91% | 10.09% | 0.98 | 1.32 | 1.69 | -7.03% | 52.3% | 20 |
| 2021 | PORTFOLIO | +30.28% | +28.13% | 13.49% | 1.94 | 2.48 | 3.57 | -7.88% | 61.7% | 22 |
| 2022 | PORTFOLIO | +4.77% | +2.87% | 11.16% | 0.08 | 0.11 | 0.26 | -11.14% | 53.9% | 20 |
| 2023 | PORTFOLIO | +9.67% | +8.42% | 11.81% | 0.54 | 0.89 | 1.16 | -7.23% | 52.7% | 22 |
| 2024 | PORTFOLIO | +29.33% | +26.31% | 16.48% | 1.48 | 1.90 | 1.80 | -14.66% | 55.0% | 21 |
| 2025 | PORTFOLIO | +31.72% | +28.56% | 15.06% | 1.76 | 2.30 | 3.51 | -8.15% | 58.6% | 22 |
| 2026 | PORTFOLIO | +13.45% | +12.15% | 17.67% | 0.57 | 0.78 | 0.74 | -16.35% | 59.0% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +58.39% | +30.58% | -23.12% | 28.29% | 1.95 | 240d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -4.60% | -8.81% | -16.31% | 10.69% | -0.95 | 160d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +29.26% | +6.63% | -11.60% | 19.46% | 1.34 | 36d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +4.32% | -6.25% | -4.74% | 11.64% | 0.33 | 8d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | +2.87% | -4.65% | -11.14% | 11.16% | 0.07 | 280d | PASS |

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
   - Automated lookahead test status: **`NOT_RUN`** (`lookahead_bias_detected`: `None`) across `8,000` daily bars.
   - Weekend bars dropped from unified calendar: `145`.

2. **Actual Executed Regime & Allocation Engine**:
   - Multi-asset preset runs rule-based 2D regime classification + `FourQuadrantMacroEngine` (Q1~Q4 7-sleeve risk parity, calm contango vol water-fill with drawdown guard `rolling_drawdown < 0.08`).
   - Note: `MarketRegimeDetector` GMM, `REGIME_OPTIMIZER_BLENDS`, `QUADRANT_SLEEVE_BUDGETS`, and `optimize_multi_model_blend` are **not invoked** inside `Historical30YrBacktester`.
   - Rebalance frequency: `24` bars (`656` actual logged rebalance events); configured target volatility: `12.0%`.

3. **Execution Frictions, Financing & Known Bias Disclosures**:
   - Market friction parameters sourced from `multi_asset_registry.py` / `MARKET_COST_REGISTRY` (STT, brokerage fee, dynamic half-spread, square-root + 3/2 capacity impact).
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=887.9`).
   - Base currency: `KRW`, cash-rate basis: `US_3M_PROXY_NO_KRW_SHORT_RATE`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
