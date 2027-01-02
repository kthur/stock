# Stock Trading System

> **Version**: v186+ (Single-Root `src/`, Phase 0/1/2 Hardened & Arch Refactored `aa36b526` — 2027-01-02)  
> **Full Historical Archive**: [docs/AGENTS_FULL_ARCHIVE_20261226.md](file:///d:/Finance/code/stock/docs/AGENTS_FULL_ARCHIVE_20261226.md) (302 KB; slimmed here so agent context stays complete)  
> **Diagnostic & Remediation Log**: [docs/SYSTEM_DIAGNOSTIC_REPORT_20261226.md](file:///d:/Finance/code/stock/docs/SYSTEM_DIAGNOSTIC_REPORT_20261226.md)  
> **Promotion Status**: `SHADOW_ONLY` / `live_promotion=BLOCKED` (see [benchmarks/phase3_promotion_gates.json](file:///d:/Finance/code/stock/benchmarks/phase3_promotion_gates.json))

## Current Verified Baselines (Raw Unscaled `1.0×`, `8,000` Weekday Bars, `lookahead_check_status=PASS` 9/9 Cuts)

| Benchmark | Currency / Lev / Capital | Full CAGR | `ex_1997` | `since_2000` | `since_2007` | Vol | Sharpe | MDD |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `benchmarks/30year_multi_asset_usd1x/` | USD `1.00×` / `$72,464` | **11.38%** | — | — | — | 9.77% | **0.95** | -19.16%* |
| `benchmarks/30year_multi_asset_nofx/` | Local No-FX `1.00×` / 1억원 | **11.20%** | — | — | — | 9.73% | **0.93** | -21.69% |
| `benchmarks/30year_multi_asset/` | KRW `1.45×` / 1억원 (CD91) | **14.41%** | — | — | — | 15.38% | **0.82** | -20.75% |
| `benchmarks/30year_honest/` | Equity TAA 18 mkts `1.00×` | **9.09%** | — | — | — | 12.68% | **0.59** | -22.50% |

\* Official `G2` (`benchmarks/phase3_promotion_gates.json`): `USD_1X` `full p=0.9125 / since_2007 p=0.786` (`FAIL`), `KRW_1_45X_CD91` `full p=0.983 (dyn_rf) / since_2007 p=0.8865` (`FAIL`); `live_promotion=BLOCKED`. Current promoted Shadow book (`0f71b22c`, `benchmarks/unified_champion_axes_ab.json`, `5,197` bars, `1.5×`): `A2B_TRI_35_15_50_COREBASE_VIXONLY_CAP1000` = **18.29% / Vol 12.49% / SR 1.21 / MDD -13.07%** (20Y `FAIR_CGT` after-tax: `100M 21.03억 / 300M 57.54억 / 1B 170.88억`). *(Prior `longterm_return_enhancements_ab.json` `a2` return-stacking numbers overstated CAGR by ~1.0–1.2%p due to omitted `excess_lev * rf_lag` in `futures_stack_router.py`, fixed 2027-01-02.)* `multi_asset_engine.py` defaults `cash_corr_blend=1.00`, `cash_corr_gamma=1.2`, `include_credit_in_cash_corr_solver=False`, `safe_cash_max_deploy=0.68`; `historical_30yr_backtester.py` defaults `vol_parity_exp=0.0`, `damp_rel_drift_bypass=0.50`, `_is_dynamic_fx_hedge_active()` KRW+FX guard, strict leverage-cap scaling/skip guard, and full `rebalance_log` friction/crisis reconciliation.  
**KRW Short Rate**: Real FRED `IR3TIB01KRM156N` (Korea 3M Interbank/CD91, 1991–2026, causally lagged `month_end + 15d`) cached at `data/cache/historical_30yr/krw_cd91_fred.parquet` and wired into `historical_30yr_backtester.py`.  
**Primary Shadow Candidate**: **`LEGACY46` (`MULTI_ASSET`)** (confirmed dominant over `GLOBAL_20C` across clean TR ETF `2011–2026` / `2015–2026` comparisons in `benchmarks/boost_exp2b_v2.json`). `GLOBAL_20C` remains research-only (`SHADOW_ONLY`) with defaults `use_monthly_cov_for_step_bonds=True`, `monthly_cov_vol_scale_mode="horizon_matched"`, `unfunded_fx_carry_overlay=False`, and `BOND_IN_10Y` (`LTGILTBEES.NS`) spliced strictly from `2019-06-20` (removing the `167d` thin-market freeze). Execution-cost modeling aligns `SmartOrderRouter` conservative `25.0 bps` futures-repo default with backtest reference `15.0 bps` (`INSTITUTIONAL_FUTURES_REPO_SPREAD_BPS`), `exempt_index_stt`, and `GROSS_NOTIONAL` financing reporting (`estimated_gross_notional_repo_spread_bps`).

> **Quarantined Legacy Numbers — DO NOT CITE**: Post-hoc scaled legacy `benchmarks/30year/` outputs are physically isolated under `benchmarks/archived_quarantined/30year/`. `benchmarks/30year/status.json` is a `QUARANTINED` tombstone only.

## Core Architecture & SSOT Contracts

- **Single-Root `src/`** (`484` Python files across `18` subpackages; **0 package SCCs, 0 upward layer violations, 0 intra-package file 2-cycles** — enforced by `tests/test_architecture_boundaries.py`, 8 AST/contract tests).
  - **PEP 562 Lazy Exports**: 13/13 barrel packages (`ai`, `analysis`, `broker`, `core`, `data_layer`, `execution`, `notification`, `persistence`, `pipeline`, `reporting`, `risk`, `strategy`, `utils`) use uniform lazy exports (9 refactored packages cold import **26.05s → 0.86s**; 15 stale `__all__` entries removed). `src/backtest/` and `src/feature_store/` declare `__init__.py`.
  - **Modularization & Isolation (`aa36b526`)**: 9 historical phase compat/wrapper modules (71.5k LOC) isolated under `src/{ai,core,risk}/_compat/`; shared horizon & tail-covariance helpers extracted to `src/risk/allocator_math.py`; `src/persistence/data_validator.py` delegates one-way to `src/persistence/price_adjuster.py`; `src/report_multipage.py` split (4,211L → 239L facade) into `src/reporting/multipage_{catalog,styles,chrome,market}.py` (with `get_ssot_catalog_sync_report()`); `torch`/SB3 mock fallback extracted from `src/__init__.py` (276L → 47L) to `src/utils/torch_fallback.py` (`BYPASS_TORCH=1` only); `src/demos/` relocated to `scripts/demos/`.
  - **Cycle-Breaking Hooks**: `_lob_phase_wrappers.register_lob_engine_cls()`, `_upa_phase_wrappers.register_upa_cls()`, and `factor_suppression.register_ensemble_symbol_resolver()` eliminate all remaining intra-package circular imports.
- **Strategy Catalog SSOT**: `src/core/strategy_catalog.py` registers 44 strategies (`STRATEGY_ALPHA_HALF_LIVES` derived from `get_strategy_alpha_half_lives()`).
  - **Alpha Hygiene (Phase 1)**: 16 unbacked/proxy/buggy strategies (`iv_skew`, `inst_foreign_sector`, `sentiment`, `microstructure`, `short_squeeze`, `gamma_squeeze`, `insider_buying`, `darkpool`, `earnings_tone_drift`, `cross_market_micro_momentum`, `stealth_accumulation`, `vpin_toxicity`, `macro_stress_spillover`, `sue_sur_decay`, `sentiment_divergence`, `fcf_velocity`) are **quarantined to `weight=0.0`** by default unless `ENABLE_PROXY_STRATEGIES=true`.
- **Fundamentals PIT Schema**: `src/data_layer/indicator_storage.py` enforces nullable SQL `NULL` (no `0.0` coercion) + append-only `stock_fundamentals_history` restatement versioning. `earnings_data.py` defaults SEC filing lags to conservative `45d/90d` (`is_large_accelerated=True` -> `40d/60d`), scales OCF consistently, and avoids broadcasting snapshot values onto past quarters.
- **ML & Forecaster Hygiene**: `prediction_model.py` defaults `use_ranking_objective=False`, never substitutes `close * volume_ma20` as market cap, disables legacy `calibrators.pkl` by default (`ENABLE_LEGACY_ISOTONIC_CALIBRATION=false`), and trains `MultiHorizonSequenceForecaster` with `purge_gap = max(horizons)` and a **train-only** `StandardScaler` (`mh_scaler_{mkt}.joblib`).
- **Risk / Optimization Math (Phase 2)**:
  - `src/risk/portfolio_allocator.py`: Hosking-Wallis GPD MoM fallback with `N/n_u`; marginal daily `estimate_evt_cvar` no longer divides `(1 - confidence)` by Extremal Index `theta`.
  - `src/analysis/portfolio_optimizer.py`: Black-Litterman median magnitude check + removes `/ eff_horizon` Omega overconfidence; Ledoit-Wolf (2004) 4th-moment shrinkage when `returns_matrix` is supplied.
  - `src/risk/risk_manager.py`: rolling Z-score macro risk (cold-start anchors only `<20` samples); single crisis deflation in `calculate_position_sizing`.
  - `src/analysis/regime_detector.py`: fail-neutral (`1` = `SIDEWAYS`), causal trailing 252d median volatility (excludes current bar), compounded returns, `.dropna()` guards.
- **Execution OMS & Real Broker vs Simulators**:
  - `src/execution/oms_safety_gates.py` / `oms_engine.py`: 12 fail-closed safety gates, SSOT safe-haven allowlist, UUID `order_id` + strict `INSERT`, unpriced FX fail-closed, `force_liquidate=True` SELL-only override under active `KILL_SWITCH` (`D:\Finance\code\stock\KILL_SWITCH`).
  - **Real REST/WS Connectors** (`LIVE_REST_BROKER_MODULES`): `kis_broker_connector.py` (wired into `MultiBrokerManager.enable_live_kis_adapter()` as `BrokerType.KIS_OPENAPI`, fail-closed without credentials + kill-switch enforced; `reconcile_active_broker()` hook) and `ls_broker_connector.py`.
  - **Research Simulators Only** (`SIMULATOR_ONLY_BROKER_MODULES`, `IS_SIMULATOR_ONLY = True`): `ebpf_xdp_order_router`, `pcie_dma_trading_engine`, `sub_nano_dma_broker_gateway`, `kernel_bypass_transport`, `kernel_bypass_routing_gateway`, `synthetic_dark_pool`, `simulated_broker`. Never use in LIVE mode.

## Key Commands & Verification

```powershell
# Core regression & architecture checks
.venv\Scripts\python.exe -m pytest tests/test_phase0_fixes_20261226.py tests/test_phase1_fixes_20261226.py tests/test_architecture_boundaries.py tests/test_multi_asset_ssot_and_quilt.py -v

# Rebalance-frequency robustness audit
.venv\Scripts\python.exe scripts\audit_phase1_robustness.py

# Phase 3 real lookahead perturbation test & promotion gate evaluation (G1-G6)
.venv\Scripts\python.exe scripts\check_lookahead_perturbation.py
.venv\Scripts\python.exe scripts\evaluate_phase3_promotion_gates.py

# Independent 30-year artifact verifier (strict rejects NOT_RUN lookahead)
.venv\Scripts\python.exe scripts\verify_30year_backtest.py --result-dir benchmarks\30year_multi_asset
```

## Recent `SHADOW_ONLY` Long-Term Return Additions (Opt-In, 2026-12-28)

- **Execution & Tax/FX**: `src/execution/futures_stack_router.py` (CME/KRX mini futures + rollover + margin buffer + `NTSX`/`RSSB`/`GDE` fallback), `src/risk/asset_location_tax_optimizer.py` (Specific-ID tax lots, Korean no-wash-sale surrogate TLH, `20M KRW` income shield, same-currency FX netting, cash-flow-directed no-sell rebalancing).
- **Alpha / Macro / Risk**: `src/risk/independent_alpha_sleeves.py` (PIT P5 insider/NLP + `pykrx` flow loaders + `US_CAT35_KRX_RESID35` split), `src/data_layer/krx_investor_flow_fetcher.py` + `scripts/collect_krx_flow_daily.py`, `src/data_layer/fred_client.py` (`WTREGEN`, `RRPONTSYD`, `BAMLH0A0HYM2`, `BAMLC0A0CM`, `NFCI`, `DFII10`, `T10YIE`), `src/risk/credit_liquidity_regime.py` (causal stress throttle + dynamic 3-way inverse-vol risk budget), `src/risk/tsmom_cta_sleeve.py` (`compute_conditional_ls_tsmom_weights`), `src/risk/barbell_drift_trim.py` (`blend_staggered_satellite_cohorts`), `src/risk/earnings_event_window.py` (pre-earnings blackout + causal PEAD), `src/risk/distress_filter.py` (PIT `NULL`-safe Altman Z/distress filter), `OPTIN_UNCORRELATED_RESEARCH` (`BKLN`, `STIP`, `IGF`, `IBIT`, `ETHA`), and 6th parallel shadow book `tri_50_15_35_condls_split_slsqp_shadow`.
- **Isolated A/B Harnesses & 2026-12-29 Parity/Enhancement Additions** (`SHADOW_ONLY`, [RETURN_ENHANCEMENTS_AND_GHA_CACHE_SYNC_20261229.md](file:///d:/Finance/code/stock/docs/RETURN_ENHANCEMENTS_AND_GHA_CACHE_SYNC_20261229.md)):
  - GHA cache parity: `.github/workflows/daily_pipeline.yml` adds `krx-investor-flow` artifact upload + optional `sp500_panel.parquet` cache restore; `scripts/sync_gha_cache.py` audits/syncs artifacts; `tests/test_eight_return_additions_20261228.py` & `tests/test_longterm_return_additions_20261228.py` fixed for CI/local parity.
  - Completed real-cache A/B (`1.5×`, `2,000`-rep bootstrap): `SPLIT_EMA05_SLSQP_TAX22_HARD10` (`22.73% / SR 1.20 / MDD -18.85%`), `COND_LS_VIX105` (`8.94% / SR 0.81 / MDD -13.90%`, `TRI 15.93%/1.10`), Return Stacking (`KRW_1_45X`: `cash_etf_margin 11.01%/0.58 → futures_repo 12.28%/0.66 → embedded 12.49%/0.67`). Unified frontier (`benchmarks/unified_champion_return_ab.json`, `5,197` bars): `TRI_OLD 15.36%/1.03` → `TRI_CHAMP_50_15_35 16.52%/1.07` (20Y after-tax `100M: 9.61억→15.33억`, `1B: 92.98억→127.15억`) → `TRI_RET_40_15_45 17.55%/1.14` (`p>OLD_TRI=0.970`) → `BB_RET_50_50 19.29%/1.14`. Rejected: Cohort `C2/C4` (`p=0.017~0.020`), Adaptive No-Trade Band, standalone `SECTOR_ROT_TOP3`/`CREDIT_CARRY_ROT`, `TRI_DYN_3WAY_RISKBUDGET`.
  - Opt-in helpers added: `compute_vol_scaled_trend_no_trade_band`, `simulate_capital_efficient_stack_returns`, `compute_unified_tail_risk_scaler`, `compute_credit_carry_rotation_weights`, `plan_annual_tax_gain_harvest`, `select_income_shield_etf_substitution`, `compute_roll_optimized_commodity_proxy_weights`, `compute_sector_momentum_rotation_weights`, `compute_pit_quality_profitability_scores`, `build_regional_independent_rankings`.

## External Blockers (Do Not Fabricate)

- **OpenDART (`DART_API_KEY`)**: local `.env` verified (`benchmarks/phase3_promotion_gates.json`: `dart_api_key_present: true`); KR DART PIT backfill active for 36 cached KRX names.
- Paid delisted OHLCV vendor data (CRSP/Sharadar/Norgate) unavailable (`paid_delisted_ohlcv_vendor=false`, 15 US delisted parquets missing).
- Commodity front/deferred futures curves, analyst consensus revisions, and live `pykrx` / KRX investor flow history pending external collection runs.
- Real KIS VTS/Prod credentials (`KIS_APP_KEY`, `KIS_APP_SECRET`, `KIS_ACCOUNT_NO`) required for live API reconciliation (`G4`).
- Forward 60-trading-day frozen shadow (`G5`, 6 parallel books in `nextgen_shadow.db`) pending calendar time.
- Live Dashboard: https://kthur.github.io/stock/ | Docs Index: [docs/README.md](file:///d:/Finance/code/stock/docs/README.md)
