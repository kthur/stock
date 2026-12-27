# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-28 00:38:04 KST  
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
| 2 | **Final Net Equity** | $3,903,915.32 (5,387,403,135.72 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +8548.93% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +5287.40% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 13.38% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 15.71% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.75 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.00 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.64 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -20.76% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 56.01% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.18 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 85.05x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.68x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 3489.0 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 1244.2 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 1395.6 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 1.46% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 2.24% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 682 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 13.38% | 15.71% | 0.75 | -20.76% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 11.05% | 14.60% | 0.65 | -19.58% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 10.65% | 14.90% | 0.62 | -19.58% |
| `since_2007` (2007-01-01 ~ End) | 5,131 | 12.68% | 15.02% | 0.74 | -18.64% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 17.24% | 14.05% | 1.06 | -14.70% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +16.90% | +16.08% | 5.44% | 2.59 | 2.24 | 3.20 | -5.02% | 87.0% | 21 |
| 1997 | PORTFOLIO | +124.94% | +115.64% | 35.11% | 3.24 | 3.75 | 5.57 | -20.75% | 60.9% | 21 |
| 1998 | PORTFOLIO | -6.95% | -7.87% | 10.64% | -0.93 | -1.02 | -0.51 | -15.44% | 58.6% | 23 |
| 1999 | PORTFOLIO | +43.96% | +42.95% | 16.02% | 2.56 | 4.10 | 5.14 | -8.36% | 59.0% | 22 |
| 2000 | PORTFOLIO | -0.15% | -1.88% | 17.10% | -0.23 | -0.29 | -0.10 | -19.58% | 57.3% | 24 |
| 2001 | PORTFOLIO | -1.86% | -3.21% | 8.70% | -0.60 | -0.86 | -0.40 | -8.07% | 51.3% | 23 |
| 2002 | PORTFOLIO | -2.23% | -3.68% | 8.11% | -0.70 | -0.87 | -0.26 | -14.39% | 54.4% | 23 |
| 2003 | PORTFOLIO | +23.44% | +21.94% | 10.59% | 1.88 | 2.69 | 2.98 | -7.36% | 60.5% | 21 |
| 2004 | PORTFOLIO | -6.85% | -8.33% | 17.89% | -0.58 | -0.74 | -0.50 | -16.71% | 53.0% | 22 |
| 2005 | PORTFOLIO | +21.14% | +19.46% | 17.07% | 1.02 | 1.21 | 1.34 | -14.53% | 58.9% | 22 |
| 2006 | PORTFOLIO | +19.05% | +17.74% | 18.15% | 0.87 | 1.16 | 0.96 | -18.41% | 56.9% | 21 |
| 2007 | PORTFOLIO | +49.69% | +48.21% | 19.56% | 2.36 | 3.31 | 4.50 | -10.72% | 59.4% | 22 |
| 2008 | PORTFOLIO | +20.03% | +18.46% | 21.78% | 0.76 | 1.21 | 1.40 | -13.18% | 53.0% | 23 |
| 2009 | PORTFOLIO | +5.99% | +4.49% | 13.42% | 0.19 | 0.27 | 0.30 | -14.93% | 52.9% | 22 |
| 2010 | PORTFOLIO | +7.38% | +5.50% | 14.28% | 0.25 | 0.43 | 0.46 | -11.93% | 49.4% | 22 |
| 2011 | PORTFOLIO | -2.66% | -4.10% | 14.30% | -0.43 | -0.62 | -0.28 | -14.72% | 50.0% | 23 |
| 2012 | PORTFOLIO | -2.89% | -3.83% | 16.73% | -0.35 | -0.48 | -0.40 | -9.47% | 51.7% | 21 |
| 2013 | PORTFOLIO | +25.46% | +24.75% | 16.24% | 1.40 | 2.05 | 3.95 | -6.27% | 54.4% | 22 |
| 2014 | PORTFOLIO | +22.65% | +21.22% | 16.07% | 1.20 | 1.58 | 2.46 | -8.63% | 56.7% | 22 |
| 2015 | PORTFOLIO | -3.89% | -5.32% | 13.64% | -0.54 | -0.78 | -0.36 | -14.63% | 48.3% | 22 |
| 2016 | PORTFOLIO | +6.72% | +4.69% | 12.87% | 0.21 | 0.32 | 0.63 | -7.46% | 52.1% | 23 |
| 2017 | PORTFOLIO | +10.29% | +8.52% | 11.94% | 0.55 | 0.80 | 1.36 | -6.24% | 51.1% | 21 |
| 2018 | PORTFOLIO | -5.62% | -7.76% | 14.28% | -0.68 | -0.95 | -0.53 | -14.76% | 51.7% | 24 |
| 2019 | PORTFOLIO | +24.84% | +23.19% | 11.18% | 1.89 | 2.69 | 2.65 | -8.74% | 57.5% | 22 |
| 2020 | PORTFOLIO | +16.02% | +13.84% | 10.21% | 1.16 | 1.53 | 2.13 | -6.49% | 53.8% | 23 |
| 2021 | PORTFOLIO | +32.91% | +30.49% | 14.04% | 2.03 | 2.62 | 3.52 | -8.65% | 61.3% | 23 |
| 2022 | PORTFOLIO | +8.05% | +5.71% | 11.36% | 0.33 | 0.50 | 0.63 | -9.03% | 53.9% | 23 |
| 2023 | PORTFOLIO | +14.35% | +12.86% | 13.97% | 0.78 | 1.36 | 1.54 | -8.33% | 52.3% | 22 |
| 2024 | PORTFOLIO | +30.21% | +27.62% | 16.97% | 1.51 | 2.01 | 1.89 | -14.58% | 55.3% | 22 |
| 2025 | PORTFOLIO | +37.13% | +34.13% | 15.46% | 2.08 | 2.85 | 4.64 | -7.35% | 57.1% | 23 |
| 2026 | PORTFOLIO | +14.59% | +13.54% | 18.05% | 0.64 | 0.83 | 0.92 | -14.70% | 56.6% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +62.57% | +30.58% | -20.76% | 28.77% | 2.07 | 144d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -10.13% | -8.81% | -19.58% | 12.22% | -1.28 | 817d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | +28.42% | +6.63% | -13.18% | 20.14% | 1.26 | 36d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +4.71% | -6.25% | -6.01% | 12.67% | 0.33 | 94d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | +5.71% | -4.65% | -9.03% | 11.36% | 0.32 | 245d | PASS |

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
   - Automated lookahead test status: **`PASS`** (`lookahead_bias_detected`: `False`) across `8,000` daily bars.
   - Weekend bars dropped from unified calendar: `145`.

2. **Actual Executed Regime & Allocation Engine**:
   - Multi-asset preset runs rule-based 2D regime classification + `FourQuadrantMacroEngine` (Q1~Q4 7-sleeve risk parity, calm contango vol water-fill with drawdown guard `rolling_drawdown < 0.08`).
   - Note: `MarketRegimeDetector` GMM, `REGIME_OPTIMIZER_BLENDS`, `QUADRANT_SLEEVE_BUDGETS`, and `optimize_multi_model_blend` are **not invoked** inside `Historical30YrBacktester`.
   - Rebalance frequency: `24` bars (`682` actual logged rebalance events); configured target volatility: `12.0%`.

3. **Execution Frictions, Financing & Known Bias Disclosures**:
   - Market friction parameters sourced from `multi_asset_registry.py` / `MARKET_COST_REGISTRY` (STT, brokerage fee, dynamic half-spread, square-root + 3/2 capacity impact).
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=1244.2`).
   - Base currency: `KRW`, cash-rate basis: `KRW_SHORT_RATE`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
