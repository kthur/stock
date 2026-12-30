# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)

**Generated At**: 2026-12-30 08:11:23 KST  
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
| 2 | **Final Net Equity** | $2,107,751.42 (2,908,696,963.90 KRW) | Realized after frictions & financing |
| 3 | **Total Gross Return** | +3566.50% | Pre-friction portfolio return |
| 4 | **Total Net Return** | +2808.70% | Net return (frictions & financing deducted) |
| 5 | **CAGR** | 11.20% | Compound Annual Growth Rate |
| 6 | **Annualized Volatility** | 9.73% | Sample Bessel ddof=1 (Target: 12.0%) |
| 7 | **Sharpe Ratio** | 0.93 | Risk-Free Hurdle $r_f = 2.0\%$ |
| 8 | **Sortino Ratio** | 1.13 | Downside deviation below MAR |
| 9 | **Calmar Ratio** | 0.52 | $\text{CAGR} / |\text{MDD}|$ |
| 10 | **Maximum Drawdown (MDD)** | -21.69% | Peak-to-trough historical drawdown |
| 11 | **Win Rate** | 59.70% | Percentage of profitable days |
| 12 | **Profit Factor** | 1.23 | Gross profits / Gross losses |
| 13 | **Total Turnover** | 71.44x | Cumulative portfolio turnover |
| 14 | **Annualized Turnover** | 2.25x/yr | Annual turnover |
| 15 | **Total Friction & Drag** | 2300.5 bps | STT, SEC, half-spread, and impact |
| 16 | **Total Financing / Borrow Cost** | 15.0 bps | Margin borrow & short borrow drag |
| 17 | **Slippage Measurement** | Not separately measured (model est. 920.2 bps) | Implementation shortfall |
| 18 | **Daily VaR (95%)** | 1.00% | Historical 95% Value-at-Risk |
| 19 | **Daily CVaR (95%)** | 1.52% | Expected Shortfall (Tail Risk) |
| 20 | **Total Rebalance Events** | 681 | Actual logged events (freq=24d) |

### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)

| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |
|---|---:|---:|---:|---:|---:|
| `full_period` (Full Period) | 8,000 | 11.20% | 9.73% | 0.93 | -21.69% |
| `ex_1997` (Ex-1997 (IMF Excluded)) | 7,739 | 10.91% | 9.65% | 0.91 | -21.69% |
| `since_2000` (2000-01-01 ~ End) | 6,956 | 9.49% | 9.71% | 0.78 | -21.69% |
| `since_2007` (2007-01-01 ~ End) | 5,131 | 9.40% | 9.67% | 0.77 | -21.69% |
| `since_2018` (2018-07-01 ~ End) | 2,131 | 10.82% | 9.71% | 0.90 | -12.12% |

---

## 2. 31-Year Annual Performance Distribution (1996–2026)

| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |
|---|---|---|---|---|---|---|---|---|---|---|
| 1996 | PORTFOLIO | +13.78% | +13.70% | 1.89% | 6.19 | 3.32 | 7.50 | -1.83% | 96.2% | 21 |
| 1997 | PORTFOLIO | +21.36% | +20.83% | 11.72% | 1.61 | 1.65 | 2.00 | -10.41% | 62.8% | 21 |
| 1998 | PORTFOLIO | +21.58% | +21.15% | 4.98% | 3.84 | 3.60 | 6.72 | -3.15% | 80.8% | 22 |
| 1999 | PORTFOLIO | +44.07% | +43.17% | 14.84% | 2.77 | 4.55 | 5.17 | -8.35% | 59.0% | 22 |
| 2000 | PORTFOLIO | -4.95% | -6.40% | 16.56% | -0.51 | -0.61 | -0.32 | -20.03% | 50.8% | 24 |
| 2001 | PORTFOLIO | -2.15% | -2.67% | 4.02% | -1.16 | -1.75 | -0.58 | -4.59% | 51.7% | 23 |
| 2002 | PORTFOLIO | +4.12% | +3.47% | 6.56% | 0.22 | 0.30 | 0.36 | -9.75% | 55.9% | 23 |
| 2003 | PORTFOLIO | +23.08% | +22.45% | 7.95% | 2.57 | 3.73 | 3.72 | -6.04% | 59.4% | 21 |
| 2004 | PORTFOLIO | +9.20% | +8.57% | 9.37% | 0.70 | 0.95 | 0.65 | -13.11% | 55.3% | 22 |
| 2005 | PORTFOLIO | +20.83% | +20.42% | 7.90% | 2.33 | 3.12 | 2.97 | -6.88% | 61.1% | 22 |
| 2006 | PORTFOLIO | +30.61% | +29.87% | 11.31% | 2.46 | 3.12 | 1.93 | -15.46% | 60.4% | 21 |
| 2007 | PORTFOLIO | +34.47% | +33.36% | 12.89% | 2.43 | 3.03 | 4.64 | -7.19% | 63.6% | 22 |
| 2008 | PORTFOLIO | -4.02% | -4.79% | 11.80% | -0.58 | -0.84 | -0.32 | -15.09% | 51.5% | 22 |
| 2009 | PORTFOLIO | +11.73% | +9.37% | 11.32% | 0.65 | 0.99 | 1.28 | -7.31% | 52.5% | 23 |
| 2010 | PORTFOLIO | +10.41% | +9.57% | 8.50% | 0.89 | 1.05 | 1.22 | -7.87% | 60.9% | 22 |
| 2011 | PORTFOLIO | +4.54% | +3.90% | 9.89% | 0.19 | 0.24 | 0.56 | -6.92% | 54.6% | 23 |
| 2012 | PORTFOLIO | +7.78% | +7.49% | 6.12% | 0.90 | 1.37 | 1.46 | -5.15% | 52.9% | 21 |
| 2013 | PORTFOLIO | +28.68% | +28.23% | 9.68% | 2.71 | 3.75 | 3.39 | -8.32% | 60.9% | 22 |
| 2014 | PORTFOLIO | +14.05% | +13.68% | 9.17% | 1.27 | 1.49 | 2.27 | -6.01% | 62.5% | 22 |
| 2015 | PORTFOLIO | -10.28% | -11.40% | 10.80% | -1.24 | -1.26 | -0.59 | -19.47% | 52.9% | 22 |
| 2016 | PORTFOLIO | +0.38% | -0.46% | 6.42% | -0.38 | -0.49 | -0.10 | -4.70% | 55.9% | 23 |
| 2017 | PORTFOLIO | +20.93% | +20.43% | 7.32% | 2.52 | 3.20 | 6.07 | -3.37% | 58.5% | 21 |
| 2018 | PORTFOLIO | -8.50% | -9.66% | 9.35% | -1.25 | -1.54 | -0.62 | -15.51% | 51.7% | 24 |
| 2019 | PORTFOLIO | +14.27% | +13.80% | 5.03% | 2.35 | 3.46 | 4.80 | -2.87% | 62.5% | 22 |
| 2020 | PORTFOLIO | +11.91% | +10.77% | 7.42% | 1.18 | 1.37 | 1.98 | -5.44% | 63.4% | 23 |
| 2021 | PORTFOLIO | +15.90% | +15.07% | 8.61% | 1.52 | 2.10 | 4.09 | -3.69% | 57.9% | 23 |
| 2022 | PORTFOLIO | +1.06% | -0.83% | 8.86% | -0.32 | -0.43 | -0.11 | -7.57% | 55.4% | 23 |
| 2023 | PORTFOLIO | +11.36% | +10.43% | 8.68% | 0.97 | 1.43 | 1.15 | -9.06% | 56.1% | 22 |
| 2024 | PORTFOLIO | +11.35% | +10.49% | 11.00% | 0.77 | 0.99 | 1.07 | -9.84% | 58.8% | 22 |
| 2025 | PORTFOLIO | +25.13% | +24.02% | 9.01% | 2.44 | 2.94 | 3.23 | -7.43% | 60.9% | 23 |
| 2026 | PORTFOLIO | +21.03% | +20.43% | 17.67% | 1.04 | 1.30 | 1.81 | -11.27% | 65.9% | 14 |

---

## 3. Historical Regime Crisis Stress Testing Breakdown

Performance during the 5 major macroeconomic market downturns across the 30-year horizon:

| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |
|---|---|---|---|---|---|---|---|---|---|
| `1997_ASIAN_CRISIS` | 1997 Asian Financial Crisis (IMF) | 1997-07-01 ~ 1998-12-31 | +28.59% | +3.14% | -10.41% | 8.49% | 3.00 | 113d | PASS |
| `2000_DOTCOM_CRASH` | 2000 Dot-com Bubble Crash | 2000-03-01 ~ 2002-10-31 | -10.12% | -13.66% | -20.03% | 10.57% | -1.48 | 906d | PASS |
| `2008_GFC` | 2008 Global Financial Crisis (GFC) | 2007-10-01 ~ 2009-03-31 | -4.72% | -25.08% | -15.09% | 11.54% | -0.68 | 286d | PASS |
| `2020_COVID_SHOCK` | 2020 COVID-19 Shock | 2020-02-01 ~ 2020-04-30 | +2.27% | -7.10% | -5.44% | 10.05% | 0.17 | 89d | PASS |
| `2022_INFLATION_RATE_HIKE` | 2022 Inflation & Rate-Hike Bear Market | 2022-01-01 ~ 2022-12-31 | -0.83% | -7.55% | -7.57% | 8.86% | -0.33 | 268d | PASS |

---

## 4. Granular Market Benchmark Attribution

| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |
|---|---|---|---|---|
| **SP500** | 10.07% | 18.67% | 0.43 | -55.50% |
| **NASDAQ** | 11.27% | 24.07% | 0.38 | -77.93% |
| **RUSSELL2000** | 8.46% | 22.84% | 0.28 | -59.04% |
| **KOSPI** | 7.75% | 26.30% | 0.22 | -71.63% |
| **KOSDAQ** | -0.83% | 27.48% | -0.10 | -90.78% |
| **CHINA_SSE** | 5.67% | 22.43% | 0.16 | -71.29% |
| **CHINA_SZSE** | 4.04% | 26.01% | 0.08 | -70.98% |
| **JAPAN_TSE** | 5.23% | 22.74% | 0.14 | -64.33% |
| **INDIA_NSE** | 10.32% | 20.06% | 0.41 | -59.86% |
| **INDIA_BSE** | 10.04% | 21.76% | 0.37 | -60.91% |
| **EUROPE_STOXX** | 8.00% | 22.11% | 0.27 | -72.68% |
| **VIETNAM_HOSE** | 10.68% | 21.32% | 0.41 | -47.67% |
| **TAIWAN_TWSE** | 8.21% | 21.26% | 0.29 | -64.60% |
| **AUSTRALIA_ASX** | 8.69% | 15.51% | 0.43 | -48.65% |
| **BRAZIL_B3** | 12.32% | 29.26% | 0.35 | -65.04% |
| **HKEX** | 6.05% | 24.48% | 0.17 | -64.08% |
| **SINGAPORE_SGX** | 6.41% | 18.13% | 0.24 | -66.86% |
| **CANADA_TSX** | 8.92% | 16.60% | 0.42 | -48.59% |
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
   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps=15.0`).
   - Base currency: `KRW`, cash-rate basis: `KRW_SHORT_RATE`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.
   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.

---

*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*
