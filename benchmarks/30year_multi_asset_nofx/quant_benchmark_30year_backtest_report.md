# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-26 22:35:31 KST  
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
| 2 | **Final Net Equity** | $2,010,718.72 (2,774,791,826.95 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +3343.85% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +2674.79% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 11.04% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 9.67% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.92 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.14 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.53 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -20.83% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 58.15% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.22 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 71.07x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.24x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 2145.2 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 13.9 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 858.1 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 0.99% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 1.50% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 682 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 11.04% | 9.67% | 0.92 | -20.83% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 10.74% | 9.58% | 0.90 | -20.83% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 9.79% | 9.51% | 0.82 | -20.83% |
| `since_2007` (2007-06-01 ~ End) | 5,022 | 9.10% | 9.37% | 0.76 | -16.78% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 10.81% | 9.83% | 0.89 | -12.26% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +10.22% | +9.66% | 6.75% | 1.13 | 1.13 | 0.95 | -10.18% | 69.0% | 21 |
| 1997 | PORTFOLIO | +21.47% | +21.00% | 12.03% | 1.58 | 1.62 | 1.89 | -11.13% | 61.3% | 21 |
| 1998 | PORTFOLIO | +15.86% | +15.47% | 7.59% | 1.78 | 2.13 | 2.37 | -6.54% | 60.9% | 23 |
| 1999 | PORTFOLIO | +38.23% | +37.40% | 14.31% | 2.47 | 4.16 | 3.89 | -9.61% | 57.9% | 22 |
| 2000 | PORTFOLIO | -9.11% | -10.46% | 16.49% | -0.76 | -0.89 | -0.50 | -20.83% | 51.1% | 24 |
| 2001 | PORTFOLIO | +1.12% | +0.68% | 4.00% | -0.33 | -0.52 | 0.25 | -2.71% | 51.0% | 23 |
| 2002 | PORTFOLIO | +8.93% | +8.32% | 6.25% | 1.01 | 1.44 | 1.25 | -6.65% | 58.2% | 23 |
| 2003 | PORTFOLIO | +23.31% | +22.76% | 7.79% | 2.67 | 3.83 | 3.39 | -6.71% | 59.4% | 21 |
| 2004 | PORTFOLIO | +7.93% | +7.32% | 9.20% | 0.58 | 0.80 | 0.59 | -12.50% | 54.6% | 22 |
| 2005 | PORTFOLIO | +18.99% | +18.54% | 8.06% | 2.05 | 2.73 | 2.75 | -6.74% | 59.6% | 22 |
| 2006 | PORTFOLIO | +29.10% | +28.24% | 11.00% | 2.38 | 3.02 | 1.82 | -15.50% | 60.8% | 21 |
| 2007 | PORTFOLIO | +32.90% | +31.97% | 12.19% | 2.46 | 3.01 | 4.32 | -7.40% | 63.6% | 22 |
| 2008 | PORTFOLIO | +2.48% | +1.71% | 11.47% | -0.03 | -0.04 | 0.12 | -14.19% | 55.0% | 23 |
| 2009 | PORTFOLIO | +15.50% | +13.83% | 11.31% | 1.05 | 1.59 | 2.28 | -6.06% | 53.6% | 22 |
| 2010 | PORTFOLIO | +10.62% | +9.86% | 7.79% | 1.01 | 1.25 | 1.32 | -7.48% | 58.6% | 22 |
| 2011 | PORTFOLIO | +7.16% | +6.63% | 8.36% | 0.55 | 0.70 | 1.46 | -4.55% | 56.5% | 23 |
| 2012 | PORTFOLIO | +6.04% | +5.71% | 5.27% | 0.70 | 1.08 | 1.34 | -4.25% | 57.1% | 21 |
| 2013 | PORTFOLIO | +26.70% | +26.27% | 9.32% | 2.61 | 3.62 | 3.53 | -7.44% | 59.0% | 22 |
| 2014 | PORTFOLIO | +11.30% | +10.87% | 9.11% | 0.97 | 1.12 | 1.77 | -6.16% | 61.3% | 22 |
| 2015 | PORTFOLIO | -8.68% | -9.61% | 9.61% | -1.21 | -1.32 | -0.59 | -16.18% | 55.6% | 22 |
| 2016 | PORTFOLIO | +2.19% | +1.46% | 5.99% | -0.09 | -0.12 | 0.33 | -4.40% | 54.8% | 23 |
| 2017 | PORTFOLIO | +18.52% | +18.01% | 7.40% | 2.16 | 2.70 | 5.29 | -3.41% | 58.1% | 21 |
| 2018 | PORTFOLIO | -8.88% | -10.07% | 10.10% | -1.19 | -1.49 | -0.65 | -15.58% | 51.7% | 24 |
| 2019 | PORTFOLIO | +13.79% | +13.21% | 5.28% | 2.13 | 3.08 | 4.47 | -2.96% | 60.5% | 22 |
| 2020 | PORTFOLIO | +12.44% | +11.33% | 7.43% | 1.26 | 1.47 | 2.11 | -5.36% | 62.6% | 23 |
| 2021 | PORTFOLIO | +15.36% | +14.60% | 8.10% | 1.56 | 2.17 | 4.44 | -3.29% | 58.2% | 23 |
| 2022 | PORTFOLIO | +1.17% | -0.46% | 8.76% | -0.28 | -0.38 | -0.06 | -7.29% | 54.6% | 23 |
| 2023 | PORTFOLIO | +11.09% | +10.20% | 9.67% | 0.85 | 1.26 | 1.01 | -10.12% | 55.8% | 22 |
| 2024 | PORTFOLIO | +11.33% | +10.52% | 11.32% | 0.75 | 1.01 | 1.14 | -9.22% | 57.6% | 22 |
| 2025 | PORTFOLIO | +24.09% | +22.96% | 9.28% | 2.26 | 2.72 | 3.04 | -7.55% | 60.9% | 23 |
| 2026 | PORTFOLIO | +21.91% | +21.41% | 17.36% | 1.12 | 1.39 | 1.83 | -11.70% | 66.5% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +22.84% | +2.47% | -11.13% | 9.95% | 1.98 | 104d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -7.97% | -14.53% | -20.83% | 10.39% | -1.30 | 883d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +3.65% | -25.98% | -14.19% | 11.01% | 0.05 | 209d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +2.58% | -7.12% | -5.36% | 10.14% | 0.20 | 87d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -0.46% | -8.20% | -7.29% | 8.76% | -0.29 | 88d | PASS |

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
   - Automated lookahead test status: **`PASS`** (`lookahead_bias_detected`: `False`) across `8,000` daily bars.
   - Weekend bars dropped from unified calendar: `145`.

2. **Actual Executed Regime & Allocation Engine**:
   - Multi-asset preset runs rule-based 2D regime classification + `FourQuadrantMacroEngine` (Q1~Q4 7-sleeve risk parity, calm contango vol water-fill with drawdown guard `rolling_drawdown < 0.08`).
   - Note: `MarketRegimeDetector` GMM, `REGIME_OPTIMIZER_BLENDS`, `QUADRANT_SLEEVE_BUDGETS`, and `optimize_multi_model_blend` are **not invoked** inside `Historical30YrBacktester`.
   - Rebalance frequency: `24` bars (`682` actual logged rebalance events); configured target volatility: `12.0%`.

3. **Execution Frictions, Financing & Known Bias Disclosures**:
   - Market friction parameters sourced from `multi_asset_registry.py` / `MARKET_COST_REGISTRY` (STT, brokerage fee, dynamic half-spread, square-root + 3/2 capacity impact).
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=13.9`).
   - Base currency: `KRW`, cash-rate basis: `KRW_SHORT_RATE`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
