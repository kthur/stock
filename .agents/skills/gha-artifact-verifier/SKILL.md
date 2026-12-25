---
name: gha-artifact-verifier
description: Verifies GitHub Action pipeline outputs for core and Top 20 global markets across 37+ verified strategy files (44 registered strategies in SSOT), ensemble predictions, and GitHub Pages deployment.
---

# GHA Artifact Verifier Skill

Use this skill whenever validating GitHub Actions daily batch pipeline outputs (`result/`), merged prediction artifacts (`src/merge_predictions.py`), or the deployed static dashboard (`gh-pages/index.html`, built by `src/generate_report.py` / `src/reporting/`).

## 1. Scope & Architecture (Single-Root `src/`)

- **Workflows**: `.github/workflows/daily_pipeline.yml` (Top 20 global markets matrix + Pages deploy), `training.yml`, `preseed.yml`, `weekly_hpo.yml`, `realtime_monitor.yml`, `ci.yml` (`trading_system/` and `dual_tree_parity.yml` are retired).
- **Merge Script**: Single-root `src/merge_predictions.py` (do NOT look for root `merge_predictions.py`).
- **Verifier Script**: `scripts/verify_gha_artifacts.py`.
  - **`MARKETS` checked by `verify_gha_artifacts.py`**: `["SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ"]` (5 core markets; `KONEX` is not a separate matrix target here, while `daily_pipeline.yml` extends matrix runs up to Top 20 global markets).
  - **`STRATEGIES` checked by `verify_gha_artifacts.py`**: `37` canonical strategies (`regression` through `overnight_gap_reversal`), with `files_map` / `check_funcs` also supporting `#38` `cross_market_micro_momentum`; full pipeline SSOT in `src/core/strategy_catalog.py` / `src/pipeline/strategy_executor.py` registers **44 strategies** (`#1–#44`, adding `#39–#44`: `stealth_accumulation`, `vpin_toxicity`, `macro_stress_spillover`, `sue_sur_decay`, `sentiment_divergence`, `fcf_velocity`).

## 2. Verification Commands

Run inside `.venv` on Windows or Linux runners:

```powershell
# Standard verification report
.venv\Scripts\python scripts/verify_gha_artifacts.py --result-dir result --gh-pages-dir gh-pages

# Strict CI gate + JSON / Markdown step summary
.venv\Scripts\python scripts/verify_gha_artifacts.py --result-dir result --gh-pages-dir gh-pages --strict --step-summary
.venv\Scripts\python scripts/verify_gha_artifacts.py --result-dir result --gh-pages-dir gh-pages --json
```

## 3. What Passes Validation (`scripts/verify_gha_artifacts.py`)

1. **Market Coverage (`MARKETS`, 5 Core Markets)**:
   - For each market (`SP500`, `NASDAQ`, `RUSSELL2000`, `KOSPI`, `KOSDAQ`), resolves per-market files (e.g. `pipeline_result_<MARKET>.txt` or fallback `pipeline_result.txt`).
   - Validates non-empty entries (`>= MIN_ITEMS_PER_STRATEGY`) and **non-zero** prediction values (`check_regression`, `check_surge`, `check_vcp`, `check_vcp_ml`, `check_lead_lag`, `check_generic_strategy`).
2. **Dynamic Ensemble (`ensemble_predictions.txt`)**:
   - Verifies multi-market coverage and non-zero recommendation count.
3. **GitHub Pages Dashboard (`gh-pages/index.html`)**:
   - Checks generated HTML exists, contains valid strategy panels, and is ready for `gh-pages` deployment (7-page static report, USD-primary / KRW-secondary formatting).
4. **Honest Benchmark Sanity (Track 4)**:
   - Ensure displayed 30-year metrics source unscaled artifacts (`benchmarks/30year_honest/backtest_30year_summary.json` / `benchmarks/30year_multi_asset/backtest_30year_summary.json` / `benchmarks/comparison/after_metrics.json`) rather than quarantined post-hoc scaled `benchmarks/30year/status.json` (`QUARANTINED`, `verified: false`).

## 4. Failure Triage

- **Missing or `0.0%` strategy outputs**: Check `result/strategy_data_coverage_report.txt` and `logs/pipeline.log*`, then verify per-market outputs from `src/merge_predictions.py` / `src/pipeline/prediction_reporter.py`.
- **`gh-pages/` missing or incomplete**: Re-run `.venv\Scripts\python -m src.generate_report` (delegates to `src/reporting/` & `src/report_multipage.py`).
- **Benchmark mismatch**: Confirm no workflow reads quarantined `benchmarks/30year/status.json`; run `.venv\Scripts\python -m pytest tests/test_benchmark_honesty_regression.py -v` (verifies `benchmarks/30year_honest/`, `30year_multi_asset/` `13.46%` CAGR, and quarantined `benchmarks/30year/status.json`).
