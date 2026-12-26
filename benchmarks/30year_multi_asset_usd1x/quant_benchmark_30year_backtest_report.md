# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-26 14:12:18 KST  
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
| 2 | **Final Net Equity** | $1,367,468.05 (1,887,105,909.00 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +2221.96% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +1787.10% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 9.70% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 9.03% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.85 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.06 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.61 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -15.80% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 56.83% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.21 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 79.37x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.50x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 2055.6 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 17.8 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 822.2 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 0.93% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 1.39% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 655 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 9.70% | 9.03% | 0.85 | -15.80% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 9.47% | 8.99% | 0.83 | -15.80% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 8.72% | 8.92% | 0.76 | -15.80% |
| `since_2007` (2007-06-01 ~ End) | 5,022 | 7.39% | 9.01% | 0.61 | -15.36% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 8.33% | 9.33% | 0.69 | -11.35% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +10.33% | +9.97% | 6.49% | 1.23 | 1.27 | 1.08 | -9.27% | 65.1% | 21 |
| 1997 | PORTFOLIO | +17.84% | +17.35% | 10.24% | 1.50 | 1.56 | 1.85 | -9.39% | 60.5% | 21 |
| 1998 | PORTFOLIO | +12.61% | +12.19% | 8.07% | 1.26 | 1.50 | 1.68 | -7.24% | 59.4% | 21 |
| 1999 | PORTFOLIO | +30.38% | +29.51% | 12.85% | 2.14 | 3.49 | 3.44 | -8.59% | 55.9% | 21 |
| 2000 | PORTFOLIO | -3.82% | -5.09% | 13.14% | -0.54 | -0.64 | -0.32 | -15.80% | 52.3% | 22 |
| 2001 | PORTFOLIO | +0.42% | +0.03% | 4.06% | -0.49 | -0.75 | 0.01 | -2.97% | 48.7% | 20 |
| 2002 | PORTFOLIO | +10.19% | +9.46% | 5.43% | 1.37 | 2.07 | 2.19 | -4.33% | 57.5% | 22 |
| 2003 | PORTFOLIO | +24.75% | +24.28% | 7.54% | 2.96 | 4.54 | 4.96 | -4.89% | 57.9% | 21 |
| 2004 | PORTFOLIO | +6.92% | +6.35% | 7.78% | 0.56 | 0.75 | 0.54 | -11.84% | 54.6% | 21 |
| 2005 | PORTFOLIO | +17.80% | +17.33% | 7.33% | 2.09 | 2.66 | 2.56 | -6.77% | 60.8% | 22 |
| 2006 | PORTFOLIO | +26.34% | +25.24% | 10.22% | 2.27 | 2.97 | 1.65 | -15.25% | 58.1% | 22 |
| 2007 | PORTFOLIO | +31.60% | +30.68% | 11.84% | 2.42 | 2.93 | 4.18 | -7.35% | 64.4% | 22 |
| 2008 | PORTFOLIO | -3.02% | -3.82% | 10.32% | -0.56 | -0.87 | -0.26 | -14.44% | 51.5% | 21 |
| 2009 | PORTFOLIO | +14.62% | +13.45% | 10.84% | 1.06 | 1.64 | 2.27 | -5.92% | 51.3% | 22 |
| 2010 | PORTFOLIO | +8.84% | +7.98% | 7.69% | 0.78 | 0.93 | 1.13 | -7.04% | 57.1% | 21 |
| 2011 | PORTFOLIO | +3.62% | +3.10% | 8.50% | 0.13 | 0.17 | 0.48 | -6.53% | 55.4% | 21 |
| 2012 | PORTFOLIO | +6.20% | +5.90% | 5.89% | 0.66 | 0.96 | 1.32 | -4.47% | 56.3% | 21 |
| 2013 | PORTFOLIO | +24.64% | +24.26% | 9.52% | 2.34 | 3.16 | 3.41 | -7.12% | 57.9% | 22 |
| 2014 | PORTFOLIO | +10.95% | +10.45% | 9.14% | 0.92 | 1.11 | 1.80 | -5.81% | 58.2% | 22 |
| 2015 | PORTFOLIO | -7.04% | -7.78% | 8.79% | -1.11 | -1.31 | -0.54 | -14.29% | 51.7% | 21 |
| 2016 | PORTFOLIO | +2.81% | +2.06% | 6.50% | 0.01 | 0.01 | 0.45 | -4.60% | 52.5% | 22 |
| 2017 | PORTFOLIO | +19.33% | +18.87% | 6.78% | 2.49 | 3.17 | 5.89 | -3.20% | 56.5% | 21 |
| 2018 | PORTFOLIO | -5.64% | -6.67% | 9.99% | -0.87 | -1.03 | -0.50 | -13.28% | 52.1% | 22 |
| 2019 | PORTFOLIO | +11.24% | +10.80% | 5.97% | 1.47 | 1.98 | 4.33 | -2.49% | 58.6% | 22 |
| 2020 | PORTFOLIO | +11.26% | +9.80% | 8.23% | 0.95 | 1.06 | 1.53 | -6.41% | 58.4% | 20 |
| 2021 | PORTFOLIO | +15.23% | +14.20% | 8.69% | 1.40 | 1.84 | 3.32 | -4.28% | 60.5% | 22 |
| 2022 | PORTFOLIO | -2.99% | -4.03% | 8.01% | -0.75 | -0.98 | -0.60 | -6.68% | 53.9% | 20 |
| 2023 | PORTFOLIO | +8.71% | +8.00% | 9.94% | 0.60 | 0.91 | 0.77 | -10.43% | 55.0% | 22 |
| 2024 | PORTFOLIO | +9.33% | +8.58% | 11.41% | 0.58 | 0.73 | 0.88 | -9.80% | 56.1% | 21 |
| 2025 | PORTFOLIO | +18.13% | +17.09% | 9.18% | 1.64 | 1.99 | 2.16 | -7.91% | 60.5% | 22 |
| 2026 | PORTFOLIO | +13.67% | +13.07% | 12.42% | 0.89 | 1.07 | 1.55 | -8.42% | 65.9% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +18.80% | +1.96% | -9.39% | 9.28% | 1.69 | 97d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -0.04% | -14.89% | -15.80% | 8.26% | -0.67 | 728d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | -4.03% | -28.09% | -15.36% | 10.14% | -0.70 | 238d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +1.55% | -8.08% | -6.41% | 11.08% | 0.09 | 94d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -4.03% | -9.97% | -6.68% | 8.01% | -0.76 | 266d | PASS |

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
   - Automated lookahead test status: **`NOT_RUN`** (`lookahead_bias_detected`: `None`) across `8,000` daily bars.
   - Weekend bars dropped from unified calendar: `145`.

2. **Actual Executed Regime & Allocation Engine**:
   - Multi-asset preset runs rule-based 2D regime classification + `FourQuadrantMacroEngine` (Q1~Q4 7-sleeve risk parity, calm contango vol water-fill with drawdown guard `rolling_drawdown < 0.08`).
   - Note: `MarketRegimeDetector` GMM, `REGIME_OPTIMIZER_BLENDS`, `QUADRANT_SLEEVE_BUDGETS`, and `optimize_multi_model_blend` are **not invoked** inside `Historical30YrBacktester`.
   - Rebalance frequency: `24` bars (`655` actual logged rebalance events); configured target volatility: `12.0%`.

3. **Execution Frictions, Financing & Known Bias Disclosures**:
   - Market friction parameters sourced from `multi_asset_registry.py` / `MARKET_COST_REGISTRY` (STT, brokerage fee, dynamic half-spread, square-root + 3/2 capacity impact).
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=17.8`).
   - Base currency: `USD`, cash-rate basis: `US_3M_TBILL`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
