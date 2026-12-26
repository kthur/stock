# Stock Trading System

> **Version**: v186+ (Single-Root `src/`, Phase 0/1/2 Hardened — 2026-12-26)  
> **Full Historical Archive**: [docs/AGENTS_FULL_ARCHIVE_20261226.md](file:///d:/Finance/code/stock/docs/AGENTS_FULL_ARCHIVE_20261226.md) (302 KB; slimmed here so agent context stays complete)  
> **Diagnostic & Remediation Log**: [docs/SYSTEM_DIAGNOSTIC_REPORT_20261226.md](file:///d:/Finance/code/stock/docs/SYSTEM_DIAGNOSTIC_REPORT_20261226.md)  
> **Promotion Status**: `SHADOW_ONLY` / `live_promotion=BLOCKED` (see [benchmarks/phase3_promotion_gates.json](file:///d:/Finance/code/stock/benchmarks/phase3_promotion_gates.json))

## Current Verified Baselines (Post-Phase-0, Raw Unscaled `1.0×`, `8,000` Weekday Bars)

| Benchmark | Currency / Lev / Capital | Full CAGR | `ex_1997` | `since_2000` | `since_2007` | Vol | Sharpe | MDD |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `benchmarks/30year_multi_asset_usd1x/` | USD `1.00×` / `$72,464` | **9.70%** | 9.47% | 8.72% | 7.39% | 9.03% | **0.85** | -15.80%* |
| `benchmarks/30year_multi_asset_nofx/` | Local No-FX `1.00×` / 1억원 | **9.47%** | 9.24% | 8.44% | 7.29% | 8.98% | **0.83** | -17.51% |
| `benchmarks/30year_multi_asset/` | KRW `1.45×` / 1억원 | **12.52%** | 10.27% | 9.84% | 10.43% | 15.00% | **0.73** | -23.12% |
| `benchmarks/30year_honest/` | Equity TAA 18 mkts `1.00×` | **9.09%** | — | — | — | 12.68% | **0.59** | -22.50% |

\* `freq=24` MDD `-15.80%` is a local window outlier across `freq ∈ [18, 21, 24, 27, 30, 36]` (neighboring MDDs `-18.26% ~ -23.48%`; see [benchmarks/phase1_robustness_audit.json](file:///d:/Finance/code/stock/benchmarks/phase1_robustness_audit.json)).  
**KRW Short Rate**: Real FRED `IR3TIB01KRM156N` (Korea 3M Interbank/CD91, 1991–2026, causally lagged `month_end + 15d`) cached at `data/cache/historical_30yr/krw_cd91_fred.parquet` and wired into `historical_30yr_backtester.py`.

> **Quarantined Legacy Numbers — DO NOT CITE**: Post-hoc scaled legacy `benchmarks/30year/` outputs are physically isolated under `benchmarks/archived_quarantined/30year/`. `benchmarks/30year/status.json` is a `QUARANTINED` tombstone only.

## Core Architecture & SSOT Contracts

- **Single-Root `src/`** (0 package SCCs, 0 upward layer violations — enforced by `tests/test_architecture_boundaries.py`).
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

## External Blockers (Do Not Fabricate)

- `DART_API_KEY` not set (KR 22 PIT filings blocked).
- Paid delisted OHLCV vendor data (CRSP/Sharadar/Norgate) unavailable.
- Real KIS VTS/Prod credentials (`KIS_APP_KEY`, `KIS_APP_SECRET`, `KIS_ACCOUNT_NO`) required for live API reconciliation.
- Forward 60-trading-day frozen shadow (`V16_macro_defer_b1` + 2-stage `SELL->BUY`) pending calendar time.
- Live Dashboard: https://kthur.github.io/stock/ | Docs Index: [docs/README.md](file:///d:/Finance/code/stock/docs/README.md)
