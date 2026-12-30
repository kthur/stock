# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-30 08:10:52 KST  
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
| 2 | **Final Net Equity** | $2,221,257.67 (3,065,335,584.60 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +3680.97% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +2965.33% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 11.38% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 9.77% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.95 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.18 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.59 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -19.16% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 57.53% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.23 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 70.35x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.22x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 2082.5 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 15.3 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 833.0 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 1.00% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 1.51% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 682 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 11.38% | 9.77% | 0.95 | -19.16% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 11.08% | 9.69% | 0.93 | -19.16% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 10.12% | 9.60% | 0.84 | -19.16% |
| `since_2007` (2007-01-01 ~ End) | 5,131 | 9.93% | 9.59% | 0.83 | -15.75% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 10.52% | 9.89% | 0.86 | -11.94% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +8.12% | +7.59% | 6.86% | 0.82 | 0.82 | 0.74 | -10.23% | 69.3% | 21 |
| 1997 | PORTFOLIO | +22.02% | +21.52% | 11.92% | 1.64 | 1.73 | 2.08 | -10.37% | 60.9% | 21 |
| 1998 | PORTFOLIO | +13.71% | +13.34% | 7.47% | 1.52 | 1.82 | 2.06 | -6.49% | 59.4% | 23 |
| 1999 | PORTFOLIO | +45.44% | +44.48% | 14.93% | 2.84 | 4.86 | 4.38 | -10.16% | 56.3% | 22 |
| 2000 | PORTFOLIO | -4.22% | -5.56% | 15.64% | -0.48 | -0.60 | -0.29 | -19.16% | 51.1% | 24 |
| 2001 | PORTFOLIO | -0.02% | -0.47% | 4.09% | -0.61 | -0.92 | -0.13 | -3.67% | 53.3% | 23 |
| 2002 | PORTFOLIO | +9.85% | +9.23% | 6.22% | 1.16 | 1.62 | 1.80 | -5.12% | 57.9% | 23 |
| 2003 | PORTFOLIO | +22.14% | +21.62% | 7.86% | 2.49 | 3.53 | 3.17 | -6.82% | 59.4% | 21 |
| 2004 | PORTFOLIO | +10.72% | +10.22% | 9.29% | 0.88 | 1.24 | 0.83 | -12.34% | 54.6% | 22 |
| 2005 | PORTFOLIO | +16.58% | +16.13% | 8.14% | 1.74 | 2.27 | 2.14 | -7.54% | 58.5% | 22 |
| 2006 | PORTFOLIO | +31.50% | +30.40% | 11.66% | 2.44 | 2.99 | 1.88 | -16.14% | 60.4% | 21 |
| 2007 | PORTFOLIO | +38.08% | +37.19% | 13.31% | 2.64 | 3.19 | 4.29 | -8.66% | 64.0% | 22 |
| 2008 | PORTFOLIO | +0.23% | -0.54% | 11.47% | -0.22 | -0.33 | -0.04 | -14.70% | 53.4% | 23 |
| 2009 | PORTFOLIO | +16.98% | +15.09% | 12.57% | 1.04 | 1.60 | 2.18 | -6.92% | 49.8% | 22 |
| 2010 | PORTFOLIO | +11.74% | +10.99% | 8.37% | 1.07 | 1.36 | 1.30 | -8.43% | 58.2% | 22 |
| 2011 | PORTFOLIO | +6.47% | +5.96% | 7.95% | 0.50 | 0.64 | 1.35 | -4.40% | 56.1% | 23 |
| 2012 | PORTFOLIO | +7.10% | +6.81% | 5.41% | 0.89 | 1.39 | 1.59 | -4.28% | 55.6% | 21 |
| 2013 | PORTFOLIO | +23.97% | +23.63% | 9.43% | 2.29 | 3.10 | 3.30 | -7.16% | 58.6% | 22 |
| 2014 | PORTFOLIO | +11.83% | +11.50% | 9.33% | 1.02 | 1.20 | 1.91 | -6.01% | 59.4% | 22 |
| 2015 | PORTFOLIO | -8.40% | -9.19% | 8.71% | -1.28 | -1.47 | -0.61 | -15.19% | 50.2% | 22 |
| 2016 | PORTFOLIO | +2.28% | +1.62% | 5.97% | -0.06 | -0.08 | 0.35 | -4.58% | 54.0% | 23 |
| 2017 | PORTFOLIO | +19.96% | +19.50% | 7.08% | 2.47 | 3.15 | 6.16 | -3.16% | 57.3% | 21 |
| 2018 | PORTFOLIO | -8.40% | -9.46% | 10.23% | -1.12 | -1.36 | -0.64 | -14.74% | 51.3% | 24 |
| 2019 | PORTFOLIO | +12.75% | +12.27% | 5.42% | 1.90 | 2.89 | 4.56 | -2.69% | 57.9% | 22 |
| 2020 | PORTFOLIO | +12.77% | +11.68% | 7.24% | 1.34 | 1.56 | 2.17 | -5.39% | 61.5% | 23 |
| 2021 | PORTFOLIO | +15.44% | +14.72% | 8.19% | 1.55 | 2.20 | 3.93 | -3.75% | 59.0% | 23 |
| 2022 | PORTFOLIO | -1.85% | -3.35% | 8.79% | -0.61 | -0.80 | -0.41 | -8.25% | 55.0% | 23 |
| 2023 | PORTFOLIO | +10.83% | +10.00% | 10.17% | 0.79 | 1.20 | 0.88 | -11.42% | 55.4% | 22 |
| 2024 | PORTFOLIO | +10.17% | +9.40% | 11.76% | 0.63 | 0.82 | 0.96 | -9.83% | 57.6% | 22 |
| 2025 | PORTFOLIO | +27.86% | +26.72% | 9.22% | 2.68 | 3.36 | 3.97 | -6.73% | 65.1% | 23 |
| 2026 | PORTFOLIO | +20.03% | +19.39% | 16.48% | 1.05 | 1.23 | 1.85 | -10.46% | 65.3% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +20.33% | +2.63% | -10.37% | 9.63% | 1.79 | 104d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -3.07% | -14.03% | -19.16% | 9.87% | -0.87 | 795d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +1.96% | -27.21% | -14.70% | 11.19% | -0.10 | 209d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +1.90% | -8.06% | -5.39% | 9.89% | 0.14 | 88d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -3.35% | -9.33% | -8.25% | 8.79% | -0.62 | 374d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 10.07% | 18.67% | 0.43 | -55.50% |
| **NASDAQ** | 11.27% | 24.07% | 0.38 | -77.93% |
| **RUSSELL2000** | 8.46% | 22.84% | 0.28 | -59.04% |
| **KOSPI** | 5.83% | 33.18% | 0.12 | -85.26% |
| **KOSDAQ** | -2.60% | 33.26% | -0.14 | -92.96% |
| **CHINA_SSE** | 6.40% | 22.89% | 0.19 | -68.39% |
| **CHINA_SZSE** | 4.76% | 26.41% | 0.10 | -68.54% |
| **JAPAN_TSE** | 4.12% | 24.40% | 0.09 | -65.25% |
| **INDIA_NSE** | 5.59% | 22.91% | 0.16 | -69.04% |
| **INDIA_BSE** | 7.39% | 23.70% | 0.23 | -70.42% |
| **EUROPE_STOXX** | 7.89% | 24.67% | 0.24 | -72.68% |
| **VIETNAM_HOSE** | 8.68% | 22.67% | 0.29 | -48.45% |
| **TAIWAN_TWSE** | 8.26% | 23.87% | 0.26 | -64.60% |
| **AUSTRALIA_ASX** | 8.46% | 20.15% | 0.32 | -66.01% |
| **BRAZIL_B3** | 10.31% | 34.72% | 0.24 | -79.54% |
| **HKEX** | 6.03% | 24.53% | 0.16 | -64.09% |
| **SINGAPORE_SGX** | 7.43% | 19.30% | 0.28 | -66.86% |
| **CANADA_TSX** | 8.86% | 19.29% | 0.36 | -61.37% |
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
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=15.3`).
   - Base currency: `USD`, cash-rate basis: `US_3M_TBILL`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
