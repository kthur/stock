# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-28 00:37:17 KST  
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
| 2 | **Final Net Equity** | $1,954,554.72 (2,697,285,509.07 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +3284.26% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +2597.29% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 10.94% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 9.78% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.91 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.09 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.52 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -21.07% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 59.41% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.22 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 71.46x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.25x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 2255.3 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 14.0 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 902.1 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 1.01% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 1.52% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 681 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 10.94% | 9.78% | 0.91 | -21.07% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 10.60% | 9.70% | 0.88 | -21.07% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 9.27% | 9.75% | 0.75 | -21.07% |
| `since_2007` (2007-01-01 ~ End) | 5,131 | 9.34% | 9.73% | 0.76 | -20.86% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 10.48% | 9.74% | 0.87 | -12.19% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +12.60% | +12.44% | 2.10% | 4.97 | 3.25 | 6.86 | -1.81% | 94.2% | 21 |
| 1997 | PORTFOLIO | +22.61% | +22.12% | 11.96% | 1.68 | 1.71 | 2.06 | -10.72% | 63.2% | 21 |
| 1998 | PORTFOLIO | +21.59% | +21.15% | 5.06% | 3.79 | 3.57 | 6.67 | -3.17% | 80.8% | 22 |
| 1999 | PORTFOLIO | +41.28% | +40.40% | 14.99% | 2.56 | 4.19 | 4.43 | -9.11% | 59.0% | 22 |
| 2000 | PORTFOLIO | -8.88% | -10.24% | 16.61% | -0.74 | -0.87 | -0.49 | -21.07% | 50.8% | 24 |
| 2001 | PORTFOLIO | -1.65% | -2.15% | 4.15% | -1.00 | -1.57 | -0.45 | -4.75% | 49.4% | 23 |
| 2002 | PORTFOLIO | +5.85% | +5.31% | 6.34% | 0.52 | 0.76 | 0.61 | -8.63% | 55.9% | 23 |
| 2003 | PORTFOLIO | +23.56% | +22.92% | 7.93% | 2.64 | 3.90 | 3.89 | -5.89% | 59.8% | 21 |
| 2004 | PORTFOLIO | +7.54% | +6.88% | 9.62% | 0.51 | 0.69 | 0.52 | -13.34% | 54.6% | 22 |
| 2005 | PORTFOLIO | +20.40% | +19.98% | 7.93% | 2.27 | 3.08 | 2.99 | -6.68% | 61.1% | 22 |
| 2006 | PORTFOLIO | +29.30% | +28.59% | 11.04% | 2.41 | 3.13 | 1.88 | -15.23% | 61.1% | 21 |
| 2007 | PORTFOLIO | +34.59% | +33.53% | 12.55% | 2.51 | 3.14 | 4.75 | -7.06% | 63.6% | 22 |
| 2008 | PORTFOLIO | -3.70% | -4.49% | 11.82% | -0.55 | -0.80 | -0.29 | -15.56% | 52.7% | 22 |
| 2009 | PORTFOLIO | +11.89% | +9.60% | 11.18% | 0.68 | 1.02 | 1.38 | -6.96% | 51.7% | 23 |
| 2010 | PORTFOLIO | +11.39% | +10.47% | 8.81% | 0.96 | 1.13 | 1.26 | -8.30% | 61.3% | 22 |
| 2011 | PORTFOLIO | +5.44% | +4.81% | 9.93% | 0.28 | 0.35 | 0.72 | -6.68% | 55.4% | 23 |
| 2012 | PORTFOLIO | +6.87% | +6.59% | 6.15% | 0.75 | 1.12 | 1.25 | -5.27% | 54.8% | 21 |
| 2013 | PORTFOLIO | +30.91% | +30.45% | 10.08% | 2.82 | 3.96 | 3.83 | -7.96% | 59.8% | 22 |
| 2014 | PORTFOLIO | +13.57% | +13.13% | 9.33% | 1.19 | 1.37 | 2.12 | -6.18% | 62.1% | 22 |
| 2015 | PORTFOLIO | -11.92% | -13.01% | 10.71% | -1.40 | -1.43 | -0.67 | -19.34% | 52.5% | 22 |
| 2016 | PORTFOLIO | +1.37% | +0.61% | 6.31% | -0.22 | -0.29 | 0.13 | -4.67% | 54.8% | 23 |
| 2017 | PORTFOLIO | +20.67% | +20.17% | 7.53% | 2.41 | 3.08 | 5.81 | -3.47% | 57.7% | 21 |
| 2018 | PORTFOLIO | -8.29% | -9.49% | 10.23% | -1.12 | -1.40 | -0.62 | -15.25% | 52.1% | 24 |
| 2019 | PORTFOLIO | +13.63% | +13.15% | 5.10% | 2.19 | 3.13 | 4.24 | -3.10% | 62.1% | 22 |
| 2020 | PORTFOLIO | +11.98% | +10.91% | 7.29% | 1.22 | 1.42 | 2.11 | -5.18% | 62.2% | 23 |
| 2021 | PORTFOLIO | +15.34% | +14.51% | 8.51% | 1.47 | 2.03 | 4.28 | -3.39% | 59.0% | 23 |
| 2022 | PORTFOLIO | +1.57% | -0.11% | 8.83% | -0.24 | -0.32 | -0.02 | -7.07% | 54.6% | 23 |
| 2023 | PORTFOLIO | +9.56% | +8.59% | 9.38% | 0.70 | 1.04 | 0.87 | -9.89% | 53.9% | 22 |
| 2024 | PORTFOLIO | +10.55% | +9.77% | 11.12% | 0.70 | 0.94 | 1.06 | -9.20% | 57.6% | 22 |
| 2025 | PORTFOLIO | +23.48% | +22.35% | 8.99% | 2.26 | 2.74 | 3.06 | -7.30% | 60.5% | 23 |
| 2026 | PORTFOLIO | +21.99% | +21.44% | 17.21% | 1.13 | 1.41 | 1.88 | -11.42% | 65.3% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +29.40% | +2.47% | -10.72% | 8.70% | 3.02 | 114d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -11.95% | -14.53% | -21.07% | 10.58% | -1.65 | 919d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | -4.42% | -25.98% | -15.56% | 11.53% | -0.65 | 286d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +2.47% | -7.12% | -5.18% | 9.83% | 0.20 | 87d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -0.11% | -8.20% | -7.07% | 8.83% | -0.25 | 87d | PASS |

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
   - Rebalance frequency: `24` bars (`681` actual logged rebalance events); configured target volatility: `12.0%`.

3. **Execution Frictions, Financing & Known Bias Disclosures**:
   - Market friction parameters sourced from `multi_asset_registry.py` / `MARKET_COST_REGISTRY` (STT, brokerage fee, dynamic half-spread, square-root + 3/2 capacity impact).
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=14.0`).
   - Base currency: `KRW`, cash-rate basis: `KRW_SHORT_RATE`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
