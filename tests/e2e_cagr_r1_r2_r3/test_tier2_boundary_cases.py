"""Tier 2: Boundary Value Analysis & Fail-Closed Error Path E2E Tests (E2E-F1..E2E-F5, 25 tests)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Dict
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.ai.prediction_model import OnDevicePredictionModel
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_30yr_pipeline import HistoricalDataPipeline
from src.backtest.historical_stock_universe_backtester import (
    HistoricalStockUniverseBacktester,
    apply_gatheral_impact_and_adv_cap,
    is_statutory_filing_accessible,
)
from src.backtest.historical_stock_universe_pipeline import _mask_withdrawn_fundamentals
from src.data_layer.earnings_data import compute_regulatory_filing_lag
from src.data_layer.indicator_storage import MarketIndicatorStorage
from src.pipeline.prediction_reporter import save_strategy_predictions_report
from src.pipeline.strategy_executor import AlphaStrategyExecutor, PipelineStrategyContext, StrategySpec
from src.risk.risk_manager import CrisisDetector
from scripts.verify_30year_backtest import verify_backtest_results
from scripts.verify_30year_stock_universe_backtest import StockUniverse30YearVerifier
import src.generate_report as generate_report

from .conftest import (
    PROJECT_ROOT,
    assert_cagr_gate,
    load_normalized_benchmark_metrics,
    make_30yr_panels,
    make_macro_indicator_df,
    make_multi_stock_panel,
    run_isolated_phase_benchmark,
)


# ==============================================================================
# E2E-F1: Stock Universe Benchmark Boundaries (5 tests)
# ==============================================================================


def test_f1_bva_cli_rejects_incomplete_cache_and_missing_before_engine(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import compare_30year_execution_baselines as cmp_cli

    empty_cache = tmp_path / "empty_cache"
    empty_cache.mkdir()
    out_dir = tmp_path / "out"

    with pytest.raises(SystemExit) as exc_empty:
        cmp_cli.main(
            ["--cache-dir", str(empty_cache), "--output-dir", str(out_dir), "--only", "after_10d"]
        )
    assert exc_empty.value.code == 2
    captured = capsys.readouterr()
    assert "Backtest blocked" in (captured.err + captured.out)

    with pytest.raises(SystemExit) as exc_missing:
        cmp_cli.main(["--output-dir", str(out_dir)])
    assert exc_missing.value.code == 2


def test_f1_bva_verifier_structural_suites_pass_unscaled() -> None:
    result_dir = PROJECT_ROOT / "benchmarks" / "comparison" / "stock_universe_after_m3"
    verifier = StockUniverse30YearVerifier(result_dir=result_dir, strict=True)
    verifier.verify_file_existence()
    summary_data, annual_df, crisis_df, _ = verifier.verify_schema_integrity()
    verifier.verify_annual_distribution(annual_df)
    verifier.verify_crisis_coverage(crisis_df)
    verifier.verify_portfolio_constraints(summary_data)
    verifier.verify_causality_and_bias_guards(summary_data)

    failed = [c for c in verifier.checks if not c.passed]
    assert len(verifier.checks) >= 20
    assert failed == [], f"Structural/causality checks failed: {failed}"


def test_f1_bva_adv_participation_and_gatheral_impact_caps() -> None:
    # Zero ADV -> fail-closed 0 execution
    exec_z, part_z, imp_z = apply_gatheral_impact_and_adv_cap(1_000_000.0, adv_20d_krw=0.0)
    assert (exec_z, part_z, imp_z) == (0.0, 0.0, 0.0)

    # Zero order -> zero impact
    exec_0, part_0, imp_0 = apply_gatheral_impact_and_adv_cap(0.0, adv_20d_krw=1e9)
    assert (exec_0, part_0, imp_0) == (0.0, 0.0, 0.0)

    # Oversized order clamped to exact 1.5% ADV cap with 3/2 Gatheral impact
    exec_c, part_c, imp_c = apply_gatheral_impact_and_adv_cap(
        target_delta_krw=100_000_000.0,
        adv_20d_krw=1_000_000_000.0,
        annual_vol=0.25,
        max_adv_participation=0.015,
        kappa=1.50,
    )
    assert exec_c == pytest.approx(15_000_000.0, rel=1e-9)
    assert part_c == pytest.approx(0.015, rel=1e-9)
    assert imp_c == pytest.approx(1.50 * 0.25 * (0.015 ** 1.5) * 15_000_000.0, rel=1e-9)


def test_f1_bva_cagr_gate_boundary_rejects_regression_and_exact_tie_under_m4() -> None:
    # Non-regression allows exact tie
    assert_cagr_gate(11.79, 3342.85, 11.79, 3342.85, require_improvement=False)

    # Non-regression rejects drop
    with pytest.raises(AssertionError):
        assert_cagr_gate(11.78, 3342.85, 11.79, 3342.85, require_improvement=False)

    # M4 strict improvement rejects exact tie
    with pytest.raises(AssertionError):
        assert_cagr_gate(11.79, 3342.85, 11.79, 3342.85, require_improvement=True)

    # M4 strict improvement accepts strictly higher CAGR & Net Return
    assert_cagr_gate(12.10, 3500.00, 11.79, 3342.85, require_improvement=True)


def test_f1_bva_stock_universe_short_panel_below_warmup_boundary() -> None:
    panel = make_multi_stock_panel(n_days=15, drift_annual=0.10, vol_annual=0.12, seed=5)
    bt = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        rebalance_freq_days=10,
        strict_pit=True,
    )
    bt._panel = panel
    res = bt.run_backtest()
    assert np.isfinite(res.final_equity) and res.final_equity > 0.0
    assert res.total_net_return_pct <= res.total_gross_return_pct + 1e-9


# ==============================================================================
# E2E-F2: 5-Market TAA Benchmark Boundaries (5 tests)
# ==============================================================================


def test_f2_bva_taa_offline_flag_prevents_network_when_cache_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
    empty_cache = tmp_path / "empty_taa_cache"
    empty_cache.mkdir()
    pipe = HistoricalDataPipeline(cache_dir=str(empty_cache), auto_download=True, use_cache=False)

    with (
        patch("yfinance.download", side_effect=AssertionError("Network yf.download must not be called offline")),
        patch("FinanceDataReader.DataReader", side_effect=AssertionError("Network fdr must not be called offline")),
    ):
        df = pipe._fetch_ohlcv_with_fallbacks(["^GSPC"], "2020-01-01", "2020-03-31")
    assert not df.empty


def test_f2_bva_taa_verifier_rejects_missing_artifact_or_broken_mdd(tmp_path: Path) -> None:
    panels = make_30yr_panels(n_days=180, seed=404)
    bt = Historical30YrBacktester(
        start_date=str(panels["SP500"].index[0].date()),
        end_date=str(panels["SP500"].index[-1].date()),
        rebalance_freq_days=20,
    )
    bt._panels = panels
    bt._prepare_matrices()
    res = bt.run_simulation()
    bt.export_artifacts(res, result_dir=str(tmp_path))

    _, summary_ok = verify_backtest_results(result_dir=tmp_path, strict=True)
    failed_ok = {c["check_id"] for c in summary_ok.get("checks", []) if not c.get("passed")}
    assert failed_ok <= {"JSON-META-TIMELINE"}

    # Corrupt MDD to impossible positive value
    sum_path = tmp_path / "backtest_30year_summary.json"
    payload = json.loads(sum_path.read_text(encoding="utf-8"))
    payload["portfolio_overall"]["max_drawdown_pct"] = 5.0
    sum_path.write_text(json.dumps(payload), encoding="utf-8")

    passed_bad, summary_bad = verify_backtest_results(result_dir=tmp_path, strict=True)
    assert passed_bad is False
    failed_bad = {c["check_id"] for c in summary_bad.get("checks", []) if not c.get("passed")}
    assert "STAT-MDD-BOUNDS" in failed_bad


def test_f2_bva_taa_short_window_rebalance_boundary(tmp_path: Path) -> None:
    panels = make_30yr_panels(n_days=40, seed=505)
    bt = Historical30YrBacktester(
        start_date=str(panels["SP500"].index[0].date()),
        end_date=str(panels["SP500"].index[-1].date()),
        rebalance_freq_days=24,
    )
    bt._panels = panels
    bt._prepare_matrices()
    res = bt.run_simulation()
    assert np.isfinite(res.final_equity) and res.final_equity > 0.0
    assert res.total_net_return_pct <= res.total_gross_return_pct + 1e-9
    bt.export_artifacts(res, result_dir=str(tmp_path))
    sum_path = tmp_path / "backtest_30year_summary.json"
    assert sum_path.is_file()
    norm_ok = load_normalized_benchmark_metrics(sum_path)
    assert type(norm_ok["synthetic_rows"]) is int and norm_ok["synthetic_rows"] == 0

    # Fail-closed BVA: missing synthetic_rows must surface as None (never masked as 0)
    stripped_payload = json.loads(sum_path.read_text(encoding="utf-8"))
    stripped_payload["metadata"].pop("synthetic_rows", None)
    stripped_path = tmp_path / "stripped_summary.json"
    stripped_path.write_text(json.dumps(stripped_payload), encoding="utf-8")
    norm_missing = load_normalized_benchmark_metrics(stripped_path)
    assert norm_missing["synthetic_rows"] is None


def test_f2_bva_taa_high_volatility_crisis_shock_dampens_exposure() -> None:
    panels_crisis = make_30yr_panels(n_days=160, drift_annual=0.14, vol_annual=0.14, crisis_window=(90, 130), seed=606)
    bt = Historical30YrBacktester(
        start_date=str(panels_crisis["SP500"].index[0].date()),
        end_date=str(panels_crisis["SP500"].index[-1].date()),
        rebalance_freq_days=10,
        target_volatility=0.12,
    )
    bt._panels = panels_crisis
    bt._prepare_matrices()
    res = bt.run_simulation()
    assert np.isfinite(res.sharpe_ratio)
    assert -100.0 <= res.max_drawdown_pct <= 0.0
    assert res.final_equity > 0.0


def test_f2_bva_taa_rebalance_cadence_turnover_and_friction_ordering() -> None:
    panels = make_30yr_panels(n_days=200, drift_annual=0.20, vol_annual=0.15, seed=707)

    def _run(freq: int):
        bt = Historical30YrBacktester(
            start_date=str(panels["SP500"].index[0].date()),
            end_date=str(panels["SP500"].index[-1].date()),
            rebalance_freq_days=freq,
        )
        bt._panels = panels
        bt._prepare_matrices()
        return bt.run_simulation()

    fast_res = _run(10)
    slow_res = _run(60)
    assert fast_res.total_turnover >= slow_res.total_turnover
    assert fast_res.total_friction_bps >= slow_res.total_friction_bps
    assert fast_res.total_net_return_pct < fast_res.total_gross_return_pct


# ==============================================================================
# E2E-F3: Phase Benchmarks & Quarantine/Desync Boundaries (5 tests)
# ==============================================================================


def test_f3_bva_quarantined_dashboard_never_renders_104_pct() -> None:
    html_out = generate_report.build_30year_benchmark_dashboard_html(
        result_dir=PROJECT_ROOT / "benchmarks" / "30year"
    )
    assert "UNVERIFIED" in html_out
    assert "104.49" not in html_out


def test_f3_bva_dashboard_rejects_bool_synthetic_rows_and_multiplier_gt_1(tmp_path: Path) -> None:
    base_payload = {
        "metadata": {
            "official_benchmark": "stock_universe",
            "verification_status": "PASSED",
            "return_multiplier": 1.0,
            "synthetic_rows": 0,
            "universe_symbols": 106,
            "registry_symbols": 106,
            "total_trading_days": 8000,
            "simulation_period": "1996-01-01 ~ 2026-08-31",
            "benchmark_name": "Equal-Weight",
            "benchmark_cagr_pct": 8.0,
            "benchmark_mdd_pct": -35.0,
        },
        "portfolio_overall": {
            "final_equity": 3442845516.6,
            "cagr_pct": 11.79,
            "total_net_return_pct": 3342.85,
            "total_gross_return_pct": 4232.12,
            "max_drawdown_pct": -12.81,
            "sharpe_ratio": 1.18,
            "sortino_ratio": 1.54,
            "calmar_ratio": 0.92,
            "win_rate_pct": 58.38,
            "profit_factor": 1.32,
            "annualized_volatility_pct": 8.0,
        },
        "historical_crises": [],
        "annual_distribution": [],
    }

    summary_file = tmp_path / "stock_universe_summary.json"

    # (a) bool synthetic_rows=False must be rejected (not treated as int 0)
    p_bool = json.loads(json.dumps(base_payload))
    p_bool["metadata"]["synthetic_rows"] = False
    summary_file.write_text(json.dumps(p_bool), encoding="utf-8")
    assert "UNVERIFIED" in generate_report.build_30year_benchmark_dashboard_html(result_dir=tmp_path)

    # (b) return_multiplier != 1.0 must be rejected
    p_mult = json.loads(json.dumps(base_payload))
    p_mult["metadata"]["return_multiplier"] = 1.5
    summary_file.write_text(json.dumps(p_mult), encoding="utf-8")
    assert "UNVERIFIED" in generate_report.build_30year_benchmark_dashboard_html(result_dir=tmp_path)

    # (c) universe_symbols != registry_symbols must be rejected
    p_cov = json.loads(json.dumps(base_payload))
    p_cov["metadata"]["registry_symbols"] = 90
    summary_file.write_text(json.dumps(p_cov), encoding="utf-8")
    assert "UNVERIFIED" in generate_report.build_30year_benchmark_dashboard_html(result_dir=tmp_path)

    # (d) return_provenance == "archived_post_hoc_annual_scaling" must be rejected even if all other fields are forged
    p_prov = json.loads(json.dumps(base_payload))
    p_prov["metadata"]["return_provenance"] = "archived_post_hoc_annual_scaling"
    summary_file.write_text(json.dumps(p_prov), encoding="utf-8")
    assert "UNVERIFIED" in generate_report.build_30year_benchmark_dashboard_html(result_dir=tmp_path)

    # (e) Valid unscaled PASSED summary renders exact CAGR and not UNVERIFIED
    summary_file.write_text(json.dumps(base_payload), encoding="utf-8")
    html_ok = generate_report.build_30year_benchmark_dashboard_html(result_dir=tmp_path)
    assert "UNVERIFIED" not in html_ok
    assert "11.79" in html_ok


def test_f3_bva_phase119_determinism_across_repeated_seeds() -> None:
    from src.ai.temporal_gat_lead_lag_forecaster import (
        NUM_CANONICAL_NODES,
        TemporalGATConfig,
        TemporalGATLeadLagForecaster,
    )

    rng = np.random.RandomState(119)
    ret = rng.randn(60, NUM_CANONICAL_NODES) * 0.01
    f1 = TemporalGATLeadLagForecaster(config=TemporalGATConfig(use_torch=False, seed=119))
    f2 = TemporalGATLeadLagForecaster(config=TemporalGATConfig(use_torch=False, seed=119))

    d1 = f1.predict_drift(input_tensor=ret).horizons["1s"].expected_drift_bps
    d2 = f2.predict_drift(input_tensor=ret).horizons["1s"].expected_drift_bps
    cos_sim = float(np.dot(d1, d2) / (np.linalg.norm(d1) * np.linalg.norm(d2) + 1e-12))
    assert cos_sim >= 0.999999


def test_f3_bva_phase122_123_isolated_dir_writes_zero_repo_files(tmp_path: Path) -> None:
    watched_dirs = [PROJECT_ROOT / "reports", PROJECT_ROOT  / "reports"]
    before = {
        str(p): p.stat().st_mtime_ns
        for d in watched_dirs
        if d.exists()
        for p in d.rglob("*")
        if p.is_file()
    }
    run_isolated_phase_benchmark(122, tmp_path)
    run_isolated_phase_benchmark(123, tmp_path)
    after = {
        str(p): p.stat().st_mtime_ns
        for d in watched_dirs
        if d.exists()
        for p in d.rglob("*")
        if p.is_file()
    }
    assert before == after


def test_f3_bva_benchmark_comparison_metrics_consistent_with_summary_json() -> None:
    after_m = json.loads((PROJECT_ROOT / "benchmarks" / "comparison" / "after_metrics.json").read_text(encoding="utf-8"))["stock_universe"]
    summary_m = json.loads(
        (PROJECT_ROOT / "benchmarks" / "comparison" / "stock_universe_after_m3" / "backtest_30year_stock_universe_summary.json").read_text(encoding="utf-8")
    )["portfolio_overall"]
    for k in ("cagr_pct", "total_net_return_pct", "sharpe_ratio", "sortino_ratio", "max_drawdown_pct"):
        assert after_m[k] == pytest.approx(summary_m[k], abs=1e-6)


# ==============================================================================
# E2E-F4: Production Pipeline & Reporter Boundaries (5 tests)
# ==============================================================================


def test_f4_bva_pipeline_empty_inference_fails_loudly_and_logs_failed(
    isolated_env: Dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import src.run_pipeline as rp

    monkeypatch.chdir(isolated_env["root"])
    monkeypatch.setenv("SKIP_TRAINING", "1")
    monkeypatch.delenv("SKIP_INFERENCE", raising=False)
    monkeypatch.setenv("INFERENCE_TARGET", "SP500")
    monkeypatch.setenv("PRESEED_MODE", "false")
    monkeypatch.setenv("DOWNLOAD_DB_FROM_GITHUB", "false")

    universe_df = pd.DataFrame([{"symbol": "AAPL", "name": "Apple", "market": "SP500", "sector": "Technology", "shares_outstanding": 1e8}])
    short_df = pd.DataFrame({"Open": [100.0] * 10, "High": [101.0] * 10, "Low": [99.0] * 10, "Close": [100.0] * 10, "Volume": [1e6] * 10}, index=pd.bdate_range("2025-01-02", periods=10))
    ind_df = make_macro_indicator_df(n_days=80)

    _orig_load = CrisisDetector.load_state
    _orig_save = CrisisDetector.save_state
    crisis_path = str(isolated_env["crisis_state_path"])

    with (
        patch.object(CrisisDetector, "load_state", lambda self, file_path=None: _orig_load(self, crisis_path)),
        patch.object(CrisisDetector, "save_state", lambda self, file_path=None: _orig_save(self, crisis_path)),
        patch.object(rp.GlobalMarketClient, "get_summary", return_value={"vix": 16.0}),
        patch.object(rp.MarketIndicatorStorage, "get_universe", return_value=universe_df),
        patch.object(rp, "fetch_indicator_history", return_value=ind_df),
        patch.object(rp, "_get_excluded_krx_symbols", return_value=set()),
        patch.object(rp, "prefetch_prices_batch", return_value=0),
        patch.object(rp, "fetch_data_fdr", return_value=short_df),
        patch.object(rp, "fetch_and_store_fundamentals_batch", return_value=None),
        patch.object(rp.OnDevicePredictionModel, "load_models", return_value=None),
        patch.object(rp.OnDevicePredictionModel, "load_surge_models", return_value=None),
        patch.object(rp.OnDevicePredictionModel, "load_lead_lag", return_value=None),
        patch.object(rp.OnDevicePredictionModel, "predict_all", return_value=(pd.DataFrame(), pd.DataFrame())),
        patch.object(rp.VCPSurgePredictor, "load_models", return_value=None),
        patch("src.generate_report.main", return_value=None),
    ):
        with pytest.raises(RuntimeError, match="NO predictions"):
            rp.execute_prediction_pipeline()

    storage = MarketIndicatorStorage(db_path=str(isolated_env["db_path"]))
    try:
        with storage._connect() as conn:
            row = conn.execute("SELECT status FROM pipeline_run_history ORDER BY start_time DESC LIMIT 1").fetchone()
            assert row is not None and row[0] == "FAILED"
    finally:
        storage.close()


def test_f4_bva_pipeline_skip_inference_early_exit_writes_no_stale_predictions(
    isolated_env: Dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import src.run_pipeline as rp

    monkeypatch.chdir(isolated_env["root"])
    monkeypatch.setenv("SKIP_TRAINING", "True")
    monkeypatch.setenv("SKIP_INFERENCE", "True")
    monkeypatch.setenv("DEBUG_MODE", "True")
    monkeypatch.setenv("PRESEED_MODE", "false")
    monkeypatch.setenv("DOWNLOAD_DB_FROM_GITHUB", "false")

    universe_df = pd.DataFrame([{"symbol": "AAPL", "name": "Apple", "market": "SP500", "sector": "Technology"}])
    ind_df = make_macro_indicator_df(n_days=80)
    mock_model = MagicMock()
    mock_model.model_dir = str(isolated_env["models_dir"])
    mock_model.ALL_FEATURES = []
    mock_model.models = {"sp500": {"5d": object()}}
    mock_model.surge_models = {}
    mock_vcp = MagicMock()
    mock_vcp.models = {}
    mock_vcp.lgb_models = {}
    mock_cache = MagicMock()
    mock_cache.validate_cache_health.return_value = {"valid_models_count": 1, "stale_models_count": 0, "corrupted_models_count": 0, "is_fully_ready": True}

    _orig_load = CrisisDetector.load_state
    _orig_save = CrisisDetector.save_state
    crisis_path = str(isolated_env["crisis_state_path"])

    with (
        patch.object(CrisisDetector, "load_state", lambda self, file_path=None: _orig_load(self, crisis_path)),
        patch.object(CrisisDetector, "save_state", lambda self, file_path=None: _orig_save(self, crisis_path)),
        patch.object(rp.GlobalMarketClient, "get_summary", return_value={"vix": 15.0}),
        patch.object(rp.MarketIndicatorStorage, "get_universe", return_value=universe_df),
        patch.object(rp, "fetch_indicator_history", return_value=ind_df),
        patch.object(rp, "_get_excluded_krx_symbols", return_value=set()),
        patch.object(rp, "prefetch_prices_batch", return_value=0),
        patch.object(rp, "fetch_data_fdr", return_value=pd.DataFrame()),
        patch.object(rp, "OnDevicePredictionModel", return_value=mock_model),
        patch.object(rp, "VCPSurgePredictor", return_value=mock_vcp),
        patch("src.ai.model_cache.ModelCacheManager.get_instance", return_value=mock_cache),
    ):
        res_df, msg = rp.execute_prediction_pipeline()

    assert isinstance(res_df, pd.DataFrame) and res_df.empty
    assert "skip-inference" in msg.lower()
    assert not (isolated_env["output_result_dir"] / "ensemble_predictions.txt").exists()


def test_f4_bva_ensemble_scorer_empty_and_all_nan_inputs_graceful() -> None:
    engine = EnsembleScoringEngine(config=None)
    empty_out = engine.calculate_ensemble_score(regime="SIDEWAYS_LOW_VOL", scores_df=pd.DataFrame(), prices_dict={})
    assert isinstance(empty_out, pd.DataFrame) and empty_out.empty

    nan_df = pd.DataFrame(
        {
            "symbol": ["AAPL", "MSFT", "005930"],
            "market": ["SP500", "SP500", "KOSPI"],
            "close": [150.0, 220.0, 60000.0],
            "reg_score": [np.nan, np.nan, np.nan],
            "mq_score": [np.nan, np.nan, np.nan],
        }
    )
    nan_out = engine.calculate_ensemble_score(regime="SIDEWAYS_LOW_VOL", scores_df=nan_df, prices_dict={})
    assert len(nan_out) == 3
    assert np.all(np.isfinite(nan_out["ensemble_score"].to_numpy(dtype=float)))


def test_f4_bva_strategy_executor_missing_data_preserves_nan_no_tanh_masking(tmp_path: Path) -> None:
    def _sparse(ctx):
        return pd.DataFrame({"symbol": ["AAPL", "MSFT"], "mq_score": [0.78, np.nan]})

    def _boom(ctx):
        raise ValueError("Missing data")

    specs = [
        StrategySpec("mq_factor", "MQ", _sparse, "mq_score", "MQ", "mq.txt"),
        StrategySpec("iv_skew", "IV", _boom, "iv_skew_score", "IV", "iv.txt"),
    ]
    universe = pd.DataFrame(
        {
            "symbol": ["AAPL", "MSFT", "NVDA"],
            "name": ["Apple", "Microsoft", "NVIDIA"],
            "market": ["NASDAQ"] * 3,
        }
    )
    dates = pd.bdate_range("2025-01-02", periods=30)
    prices = {
        s: pd.DataFrame({"Close": np.linspace(100.0, 120.0, 30)}, index=dates)
        for s in ("AAPL", "MSFT", "NVDA")
    }
    ctx = PipelineStrategyContext(universe=universe, infer_data_dict=prices, cfg=None, result_dir=str(tmp_path))
    res = AlphaStrategyExecutor(specs=specs).execute_all(ctx, fallback_on_error=False)

    mq_df = res.get("mq_factor")
    assert pd.isna(mq_df.loc[mq_df["symbol"] == "MSFT", "mq_score"].iloc[0])
    assert "NVDA" not in set(mq_df["symbol"])
    assert res.get("iv_skew").empty
    assert "iv_skew" in res.errors


def test_f4_bva_prediction_reporter_all_nan_scores_and_empty_df_boundary(tmp_path: Path) -> None:
    assert save_strategy_predictions_report(
        df_strat=pd.DataFrame(),
        score_col="mq_score",
        title="Empty",
        output_filename="empty.txt",
        result_dir=str(tmp_path),
    ) is None
    assert not (tmp_path / "empty.txt").exists()

    all_nan = pd.DataFrame({"symbol": ["AAPL", "MSFT"], "market": ["SP500", "SP500"], "mq_score": [np.nan, np.nan]})
    out_path = save_strategy_predictions_report(
        df_strat=all_nan,
        score_col="mq_score",
        title="AllNaN",
        output_filename="all_nan.txt",
        result_dir=str(tmp_path),
    )
    assert out_path is not None and Path(out_path).is_file()


# ==============================================================================
# E2E-F5: R3 Data Integrity & Causality Boundaries (5 tests)
# ==============================================================================


def test_f5_bva_filing_lag_krx_vs_us_quarterly_vs_annual_exact_days() -> None:
    # Exact day before vs day of accessibility
    assert is_statutory_filing_accessible("2025-03-31", "2025-05-14", market="KOSPI", is_annual=False) is False
    assert is_statutory_filing_accessible("2025-03-31", "2025-05-15", market="KOSPI", is_annual=False) is True

    assert is_statutory_filing_accessible("2025-12-31", "2026-03-30", market="KOSDAQ", is_annual=True) is False
    assert is_statutory_filing_accessible("2025-12-31", "2026-03-31", market="KOSDAQ", is_annual=True) is True

    assert is_statutory_filing_accessible("2025-03-31", "2025-05-09", market="SP500", is_annual=False) is False
    assert is_statutory_filing_accessible("2025-03-31", "2025-05-10", market="SP500", is_annual=False) is True

    assert is_statutory_filing_accessible("2025-12-31", "2026-02-28", market="NASDAQ", is_annual=True) is False
    assert is_statutory_filing_accessible("2025-12-31", "2026-03-01", market="NASDAQ", is_annual=True) is True
    assert compute_regulatory_filing_lag("2025-12-31", "quarterly", is_krx=True) == "2026-03-31"


def test_f5_bva_placeholder_zero_revenue_sets_has_fundamental_zero(tmp_path: Path) -> None:
    model = OnDevicePredictionModel(model_dir=str(tmp_path))
    dates = pd.bdate_range("2024-01-02", periods=60)
    df_px = pd.DataFrame(
        {
            "Open": np.linspace(100.0, 110.0, len(dates)),
            "High": np.linspace(101.0, 111.0, len(dates)),
            "Low": np.linspace(99.0, 109.0, len(dates)),
            "Close": np.linspace(100.0, 110.0, len(dates)),
            "Volume": np.full(len(dates), 1e5),
        },
        index=dates,
    )
    cache = {
        "ZERO_REV": pd.DataFrame([{"date": "2023-09-30", "revenue": 0.0, "operating_income": 0.0, "net_income": 0.0, "eps": 0.0, "book_value": 0.0}]),
        "REAL_REV": pd.DataFrame([{"date": "2023-09-30", "revenue": 5e9, "operating_income": 5e8, "net_income": 4e8, "eps": 2.0, "book_value": 1e10}]),
    }
    m_zero = model.merge_fundamentals("ZERO_REV", df_px, fundamentals_cache=cache)
    m_real = model.merge_fundamentals("REAL_REV", df_px, fundamentals_cache=cache)
    assert (m_zero["has_fundamental"] == 0.0).all()
    assert (m_real["has_fundamental"] == 1.0).all()


def test_f5_bva_all_future_filings_returns_empty_not_leaked() -> None:
    import src.run_pipeline as rp

    class _FutureStorage:
        def get_all_fundamentals(self, syms):
            return pd.DataFrame(
                [
                    {"symbol": "005930", "date": "2025-12-31", "revenue": 1e12, "operating_income": 1e11, "net_income": 8e10, "book_value": 5e12, "shares_outstanding": 1e8},
                    {"symbol": "AAPL", "date": "2025-12-31", "revenue": 1e11, "operating_income": 2e10, "net_income": 1.5e10, "book_value": 6e10, "shares_outstanding": 1e9},
                ]
            )

    res_early = rp._prepare_lagged_fundamentals_df(_FutureStorage(), ["005930", "AAPL"], "2026-02-15")
    assert res_early.empty


def test_f5_bva_capital_conservation_bankruptcy_and_merger_settlement() -> None:
    panel = make_multi_stock_panel(
        n_days=140,
        drift_annual=0.18,
        vol_annual=0.10,
        delist_symbol_idx=0,
        delist_day_idx=75,
        terminal_loss_pct=-1.0,
        seed=91,
    )
    merger_target = panel.symbols[4]
    merger_acquirer = panel.symbols[5]
    for s in (merger_target, merger_acquirer):
        df_s = panel.price_tensor[s].copy()
        df_s["unadjusted_close"] = df_s["close"].to_numpy(dtype=float)
        panel.price_tensor[s] = df_s
    panel.delisting_registry[merger_target].delisting_date = panel.dates[90]
    panel.delisting_registry[merger_target].delisting_reason = "MERGER"
    panel.delisting_registry[merger_target].terminal_loss_pct = 0.0
    panel.delisting_registry[merger_target].merger_acquirer = merger_acquirer
    panel.delisting_registry[merger_target].merger_share_ratio = 0.5

    bt = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        rebalance_freq_days=10,
        strict_pit=True,
    )
    bt._panel = panel
    res = bt.run_backtest()

    dc = res.daily_curve
    assert (dc["net_equity"] <= dc["gross_equity"] + 1e-6).all()
    assert res.total_net_return_pct < res.total_gross_return_pct
    assert res.total_friction_bps > 0.0
    assert int(res.summary["single_stock_cap_breaches"]) == 0
    assert int(res.summary["single_sector_cap_breaches"]) == 0
    assert int(res.summary["adv_cap_breaches"]) == 0

    pct_diff = dc["net_equity"].pct_change().dropna()
    np.testing.assert_allclose(pct_diff.to_numpy(dtype=float), dc["net_return"].iloc[1:].to_numpy(dtype=float), atol=1e-9)


def test_f5_bva_wcom_pre_withdrawal_vs_withdrawal_boundary_day() -> None:
    dates = pd.to_datetime(["2002-06-24", "2002-06-25", "2002-06-26"])
    daily = pd.DataFrame(
        {
            "close": [1.0, 0.8, 0.5],
            "roe": [0.15, 0.15, 0.15],
            "operating_margin": [0.12, 0.12, 0.12],
            "date_available": ["2002-05-10", "2002-05-10", "2002-05-10"],
        },
        index=dates,
    )
    masked = _mask_withdrawn_fundamentals("WCOM", daily)
    assert masked.loc[pd.Timestamp("2002-06-24"), "roe"] == pytest.approx(0.15)
    assert pd.isna(masked.loc[pd.Timestamp("2002-06-25"), "roe"])
    assert pd.isna(masked.loc[pd.Timestamp("2002-06-26"), "operating_margin"])
