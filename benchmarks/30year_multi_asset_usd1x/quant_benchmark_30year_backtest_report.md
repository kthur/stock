# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-26 22:34:35 KST  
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
| 2 | **Final Net Equity** | $1,888,046.37 (2,605,503,990.60 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +3094.45% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +2505.50% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 10.82% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 9.81% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.89 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.12 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.60 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -18.13% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 57.09% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.22 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 70.84x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.23x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 2022.9 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 14.7 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 809.1 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 1.01% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 1.52% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 682 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 10.82% | 9.81% | 0.89 | -18.13% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 10.51% | 9.74% | 0.87 | -18.13% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 9.68% | 9.70% | 0.80 | -18.13% |
| `since_2007` (2007-06-01 ~ End) | 5,022 | 8.82% | 9.62% | 0.72 | -16.50% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 10.19% | 10.11% | 0.81 | -12.02% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +7.24% | +6.72% | 6.74% | 0.70 | 0.70 | 0.65 | -10.27% | 68.6% | 21 |
| 1997 | PORTFOLIO | +21.40% | +20.95% | 11.61% | 1.63 | 1.73 | 2.03 | -10.31% | 60.5% | 21 |
| 1998 | PORTFOLIO | +14.04% | +13.65% | 7.60% | 1.53 | 1.87 | 2.04 | -6.68% | 60.1% | 23 |
| 1999 | PORTFOLIO | +39.39% | +38.54% | 14.29% | 2.56 | 4.27 | 4.13 | -9.34% | 57.1% | 22 |
| 2000 | PORTFOLIO | -6.84% | -8.10% | 15.08% | -0.67 | -0.83 | -0.45 | -18.13% | 50.8% | 24 |
| 2001 | PORTFOLIO | -0.03% | -0.45% | 4.06% | -0.60 | -0.93 | -0.14 | -3.21% | 50.2% | 23 |
| 2002 | PORTFOLIO | +9.36% | +8.70% | 6.59% | 1.02 | 1.43 | 1.49 | -5.84% | 57.9% | 23 |
| 2003 | PORTFOLIO | +23.09% | +22.54% | 7.87% | 2.61 | 3.74 | 3.29 | -6.86% | 59.8% | 21 |
| 2004 | PORTFOLIO | +8.33% | +7.78% | 9.53% | 0.61 | 0.84 | 0.61 | -12.76% | 54.2% | 22 |
| 2005 | PORTFOLIO | +16.69% | +16.24% | 8.00% | 1.78 | 2.39 | 2.29 | -7.11% | 56.1% | 22 |
| 2006 | PORTFOLIO | +29.75% | +28.64% | 12.19% | 2.19 | 2.75 | 1.71 | -16.73% | 59.6% | 21 |
| 2007 | PORTFOLIO | +37.54% | +36.59% | 13.27% | 2.61 | 3.25 | 4.22 | -8.67% | 63.2% | 22 |
| 2008 | PORTFOLIO | +1.00% | +0.26% | 11.29% | -0.15 | -0.23 | 0.02 | -14.60% | 53.8% | 23 |
| 2009 | PORTFOLIO | +16.79% | +15.11% | 12.48% | 1.05 | 1.62 | 2.26 | -6.70% | 49.8% | 22 |
| 2010 | PORTFOLIO | +10.87% | +10.13% | 8.33% | 0.98 | 1.21 | 1.20 | -8.43% | 57.9% | 22 |
| 2011 | PORTFOLIO | +6.05% | +5.50% | 8.33% | 0.42 | 0.56 | 1.16 | -4.73% | 55.4% | 23 |
| 2012 | PORTFOLIO | +6.12% | +5.82% | 5.29% | 0.72 | 1.12 | 1.37 | -4.24% | 54.4% | 21 |
| 2013 | PORTFOLIO | +23.85% | +23.50% | 9.30% | 2.31 | 3.19 | 3.48 | -6.75% | 58.2% | 22 |
| 2014 | PORTFOLIO | +12.36% | +12.03% | 9.24% | 1.09 | 1.27 | 2.00 | -6.01% | 59.8% | 22 |
| 2015 | PORTFOLIO | -9.38% | -10.14% | 8.97% | -1.35 | -1.53 | -0.65 | -15.57% | 51.7% | 22 |
| 2016 | PORTFOLIO | +2.16% | +1.45% | 6.09% | -0.09 | -0.12 | 0.32 | -4.59% | 53.6% | 23 |
| 2017 | PORTFOLIO | +19.71% | +19.24% | 7.49% | 2.30 | 2.91 | 5.54 | -3.47% | 57.3% | 21 |
| 2018 | PORTFOLIO | -8.32% | -9.34% | 10.51% | -1.08 | -1.33 | -0.64 | -14.66% | 52.9% | 24 |
| 2019 | PORTFOLIO | +12.86% | +12.39% | 5.60% | 1.85 | 2.79 | 4.38 | -2.83% | 57.5% | 22 |
| 2020 | PORTFOLIO | +12.30% | +11.25% | 7.42% | 1.25 | 1.46 | 1.97 | -5.72% | 59.9% | 23 |
| 2021 | PORTFOLIO | +14.67% | +13.95% | 8.10% | 1.48 | 2.09 | 3.81 | -3.66% | 59.0% | 23 |
| 2022 | PORTFOLIO | -0.28% | -1.68% | 9.19% | -0.40 | -0.51 | -0.19 | -8.61% | 55.8% | 23 |
| 2023 | PORTFOLIO | +9.71% | +8.93% | 10.68% | 0.65 | 0.98 | 0.78 | -11.49% | 54.2% | 22 |
| 2024 | PORTFOLIO | +8.58% | +7.84% | 11.72% | 0.50 | 0.65 | 0.82 | -9.51% | 56.5% | 22 |
| 2025 | PORTFOLIO | +26.49% | +25.48% | 9.58% | 2.45 | 3.10 | 3.75 | -6.80% | 61.7% | 23 |
| 2026 | PORTFOLIO | +20.12% | +19.61% | 16.97% | 1.04 | 1.22 | 1.76 | -11.12% | 64.7% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +21.11% | +1.96% | -10.31% | 9.64% | 1.87 | 106d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -6.04% | -14.89% | -18.13% | 9.67% | -1.20 | 879d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +2.71% | -28.09% | -14.60% | 10.99% | -0.04 | 209d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +2.14% | -8.08% | -5.72% | 10.35% | 0.16 | 88d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -1.68% | -9.97% | -8.61% | 9.19% | -0.41 | 278d | PASS |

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
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=14.7`).
   - Base currency: `USD`, cash-rate basis: `US_3M_TBILL`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
