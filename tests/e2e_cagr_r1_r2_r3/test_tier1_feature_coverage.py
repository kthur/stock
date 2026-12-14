"""Tier 1: Requirement-Driven Feature Coverage E2E Tests (E2E-F1..E2E-F5, 25 test functions / 32 items)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.ai.prediction_model import OnDevicePredictionModel
from src.analysis.coverage_analyzer import StrategyCoverageAnalyzer
from src.analysis.regime_detector import MarketRegimeDetector
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_30yr_pipeline import HistoricalDataPipeline
from src.backtest.historical_stock_universe_backtester import (
    HistoricalStockUniverseBacktester,
    compute_cross_sectional_factor_scores,
)
from src.backtest.historical_stock_universe_pipeline import (
    HistoricalStockUniversePipeline,
    align_fundamentals_causally,
)
from src.data_layer.earnings_data import compute_regulatory_filing_lag
from src.data_layer.indicator_storage import MarketIndicatorStorage
from src.persistence.database import StockPriceDB
from src.pipeline.prediction_reporter import (
    save_ensemble_predictions_report,
    save_strategy_predictions_report,
)
from src.risk.risk_manager import CrisisDetector
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator
from scripts.verify_30year_backtest import verify_backtest_results

from .conftest import (
    CORE_5_MARKETS,
    PROJECT_ROOT,
    assert_cagr_gate,
    get_baseline_stock_universe_targets,
    get_baseline_taa_targets,
    get_stock_universe_summary_path,
    get_taa_summary_path,
    load_normalized_benchmark_metrics,
    make_30yr_panels,
    make_macro_indicator_df,
    make_multi_stock_panel,
    make_strategy_scores_and_prices,
    require_post_m1_causality,
    run_isolated_phase_benchmark,
)


# ==============================================================================
# E2E-F1: R1 30Y Stock Universe Benchmark & Improvement Gate (5 tests)
# ==============================================================================


def test_f1_stock_universe_baseline_schema_and_kpi_gate() -> None:
    summary_path = get_stock_universe_summary_path()
    assert summary_path.is_file(), f"Missing summary artifact: {summary_path}"
    norm = load_normalized_benchmark_metrics(summary_path)

    raw = json.loads(summary_path.read_text(encoding="utf-8"))
    meta = raw.get("metadata", {})
    rm = meta.get("return_multiplier", 1.0)
    assert not isinstance(rm, bool) and isinstance(rm, (int, float)) and float(rm) == 1.0
    assert type(norm["synthetic_rows"]) is int and norm["synthetic_rows"] == 0
    assert meta.get("pnl_basis") == "begin_of_day_holdings"
    assert norm["universe_symbols"] == 106
    assert norm["registry_symbols"] == 106

    inv = raw.get("institutional_invariants", {})
    assert inv.get("single_stock_cap_breaches") == 0
    assert inv.get("single_sector_cap_breaches") == 0
    assert inv.get("adv_cap_breaches") == 0

    crises = raw.get("historical_crises", [])
    assert len(crises) == 5
    assert all(c.get("status") == "PASS" for c in crises)

    assert norm["total_net_return_pct"] < norm["total_gross_return_pct"]
    assert norm["total_friction_bps"] > 0.0

    base_cagr, base_net_ret = get_baseline_stock_universe_targets()
    assert_cagr_gate(norm["cagr_pct"], norm["total_net_return_pct"], base_cagr, base_net_ret)


def test_f1_stock_universe_annual_and_crisis_artifact_continuity() -> None:
    summary_dir = get_stock_universe_summary_path().parent
    annual_csv = summary_dir / "backtest_30year_stock_universe_annual.csv"
    crisis_csv = summary_dir / "backtest_30year_stock_universe_crisis.csv"
    assert annual_csv.is_file() and crisis_csv.is_file()

    ann = pd.read_csv(annual_csv)
    assert len(ann) == 31
    assert list(ann["year"].astype(int)) == list(range(1996, 2027))
    assert np.all(np.isfinite(ann["net_return_pct"].to_numpy(dtype=float)))
    assert np.all(ann["net_return_pct"].to_numpy(dtype=float) <= ann["gross_return_pct"].to_numpy(dtype=float) + 1e-6)

    cri = pd.read_csv(crisis_csv)
    assert len(cri) == 5
    assert set(cri["crisis_id"]) == {
        "1997_ASIAN_CRISIS",
        "2000_DOTCOM_CRASH",
        "2008_GFC",
        "2020_COVID_SHOCK",
        "2022_INFLATION_RATE_HIKE",
    }
    assert (cri["status"] == "PASS").all()
    assert (cri["outperformed_benchmark"].astype(bool)).all()


def test_f1_stock_universe_multi_horizon_compounding_and_net_lt_gross(tmp_path: Path) -> None:
    panel = make_multi_stock_panel(n_days=220, drift_annual=0.35, vol_annual=0.10, seed=101)
    bt = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        rebalance_freq_days=10,
        strict_pit=True,
    )
    bt._panel = panel
    result = bt.run_backtest(horizon_weights={20: 0.30, 60: 0.40, 120: 0.30})

    assert result.total_turnover > 0.0
    assert result.total_friction_bps > 0.0
    assert result.final_equity > result.initial_capital
    assert result.total_net_return_pct > 0.0
    assert result.cagr_pct > 0.0
    assert result.total_net_return_pct < result.total_gross_return_pct

    bt.export_artifacts(result, result_dir=tmp_path)
    exported = json.loads((tmp_path / "backtest_30year_stock_universe_summary.json").read_text(encoding="utf-8"))
    synth = exported["metadata"]["synthetic_rows"]
    assert type(synth) is int and synth == 0
    rm_exp = exported["metadata"]["return_multiplier"]
    assert not isinstance(rm_exp, bool) and isinstance(rm_exp, (int, float)) and float(rm_exp) == 1.0


def test_f1_ensemble_long_horizon_scoring_and_held_friction_advantage() -> None:
    scores_df, prices_dict, _ = make_strategy_scores_and_prices(n_days=80, seed=33)
    twin_base = scores_df[scores_df["symbol"] == "JPM"].iloc[0].to_dict()
    twin_held = dict(twin_base, symbol="TWIN_H")
    twin_new = dict(twin_base, symbol="TWIN_N")
    prices_dict["TWIN_H"] = prices_dict["JPM"].copy()
    prices_dict["TWIN_N"] = prices_dict["JPM"].copy()
    test_df = pd.concat([scores_df, pd.DataFrame([twin_held, twin_new])], ignore_index=True)

    engine = EnsembleScoringEngine(config=None)
    out = engine.calculate_ensemble_score(
        regime="BULL_LOW_VOL",
        scores_df=test_df,
        prices_dict=prices_dict,
        held_symbols={"TWIN_H"},
    )
    assert not out.empty
    assert {"symbol", "ensemble_score", "ensemble_expected_return", "net_expected_return"}.issubset(out.columns)
    assert np.all(np.isfinite(out["ensemble_score"].to_numpy(dtype=float)))
    assert np.all((out["ensemble_score"] >= 0.0) & (out["ensemble_score"] <= 1.0))

    held_net = float(out.loc[out["symbol"] == "TWIN_H", "net_expected_return"].iloc[0])
    new_net = float(out.loc[out["symbol"] == "TWIN_N", "net_expected_return"].iloc[0])
    assert held_net > new_net


def test_f1_unified_portfolio_allocator_budget_and_lot_constraints() -> None:
    scores_df, prices_dict, sector_map = make_strategy_scores_and_prices(n_days=80, seed=44)
    engine = EnsembleScoringEngine(config=None)
    ens_df = engine.calculate_ensemble_score(
        regime="BULL_LOW_VOL",
        scores_df=scores_df,
        prices_dict=prices_dict,
    )

    allocator = UnifiedPortfolioAllocator(
        target_volatility=0.12,
        max_single_weight=0.10,
        max_sector_weight=0.25,
        default_max_total_allocation=1.0,
    )
    alloc_df = allocator.allocate(
        predictions_df=ens_df,
        prices_dict=prices_dict,
        total_portfolio_value=100_000_000.0,
        regime="BULL_LOW_VOL",
        sector_map=sector_map,
        top_n=20,
    )
    assert not alloc_df.empty
    weights = alloc_df["weight"].to_numpy(dtype=float)
    assert np.all(weights >= -1e-9)
    assert np.all(weights <= 0.10 + 1e-6)
    assert float(np.sum(weights)) <= 1.0 + 1e-6
    assert float(np.sum(weights)) > 0.50

    sector_sums: Dict[str, float] = {}
    for row in alloc_df.itertuples():
        sec = sector_map.get(str(row.symbol), "General")
        sector_sums[sec] = sector_sums.get(sec, 0.0) + float(row.weight)
    assert all(w <= 0.25 + 1e-6 for w in sector_sums.values())
    assert (alloc_df["shares"] >= 0).all()
    assert ((alloc_df["shares"] % alloc_df["lot_size"]) == 0).all()


# ==============================================================================
# E2E-F2: R1 5-Market TAA Benchmark & Improvement Gate (5 tests)
# ==============================================================================


def test_f2_taa_baseline_schema_and_kpi_gate() -> None:
    taa_path = get_taa_summary_path()
    assert taa_path.is_file(), f"Missing TAA summary: {taa_path}"
    norm = load_normalized_benchmark_metrics(taa_path)

    raw = json.loads(taa_path.read_text(encoding="utf-8"))
    assert len(raw.get("annual_distribution", [])) == 31
    crises = raw.get("historical_crises", [])
    assert len(crises) == 5
    assert all(bool(c.get("pass_flag")) for c in crises)

    assert norm["total_net_return_pct"] < norm["total_gross_return_pct"]
    assert norm["total_friction_bps"] > 0.0

    assert type(norm["synthetic_rows"]) is int and norm["synthetic_rows"] == 0
    rm_taa = norm["return_multiplier"]
    assert not isinstance(rm_taa, bool) and isinstance(rm_taa, (int, float)) and float(rm_taa) == 1.0

    if not os.environ.get("E2E_TAA_SUMMARY_JSON"):
        after_metrics_path = PROJECT_ROOT / "benchmarks" / "comparison" / "after_metrics.json"
        after_raw = json.loads(after_metrics_path.read_text(encoding="utf-8"))
        taa_synth = after_raw["historical_30yr"]["synthetic_rows"]
        assert type(taa_synth) is int and taa_synth == 0

    base_cagr, base_net_ret = get_baseline_taa_targets()
    assert_cagr_gate(norm["cagr_pct"], norm["total_net_return_pct"], base_cagr, base_net_ret)


def test_f2_taa_annual_and_crisis_csv_schema_completeness() -> None:
    taa_dir = get_taa_summary_path().parent
    annual_csv = taa_dir / "backtest_30year_annual_distribution.csv"
    crisis_csv = taa_dir / "backtest_30year_crisis_breakdown.csv"
    assert annual_csv.is_file() and crisis_csv.is_file()

    ann = pd.read_csv(annual_csv)
    assert len(ann) == 31
    assert list(ann["year"].astype(int)) == list(range(1996, 2027))
    assert np.all(np.isfinite(ann["net_return_pct"].to_numpy(dtype=float)))

    cri = pd.read_csv(crisis_csv)
    assert len(cri) == 5
    assert (cri["pass_flag"].astype(bool)).all()


def test_f2_taa_multi_market_positive_compounding_and_artifact_export(tmp_path: Path) -> None:
    panels = make_30yr_panels(n_days=180, drift_annual=0.28, vol_annual=0.11, seed=202)
    bt = Historical30YrBacktester(
        start_date=str(panels["SP500"].index[0].date()),
        end_date=str(panels["SP500"].index[-1].date()),
        rebalance_freq_days=20,
    )
    bt._panels = panels
    bt._prepare_matrices()

    result = bt.run_simulation()
    assert result.total_turnover > 0.0
    assert result.total_friction_bps > 0.0
    assert result.final_equity > result.initial_capital
    assert result.total_net_return_pct < result.total_gross_return_pct

    bt.export_artifacts(result, result_dir=str(tmp_path))
    assert (tmp_path / "backtest_30year_summary.json").is_file()
    assert (tmp_path / "backtest_30year_annual_distribution.csv").is_file()
    assert (tmp_path / "backtest_30year_crisis_breakdown.csv").is_file()
    _, summary_dict = verify_backtest_results(result_dir=tmp_path, strict=True)
    failed_ids = {c["check_id"] for c in summary_dict.get("checks", []) if not c.get("passed")}
    assert failed_ids <= {"JSON-META-TIMELINE"}, f"Unexpected verification failures: {failed_ids}"


def test_f2_taa_30yr_parquet_caches_available_and_5_markets_covered() -> None:
    cache_dir = PROJECT_ROOT / "trading_system" / "data" / "cache" / "historical_30yr"
    for m in CORE_5_MARKETS:
        assert (cache_dir / f"{m.lower()}_panel.parquet").is_file()
    assert (cache_dir / "macro_series.parquet").is_file()

    pipeline = HistoricalDataPipeline(cache_dir=str(cache_dir), auto_download=False, use_cache=True)
    panels = pipeline.load_30year_panel(start_date="2020-01-01", end_date="2020-06-30")
    assert set(panels.keys()) == set(CORE_5_MARKETS)
    for m in CORE_5_MARKETS:
        df = panels[m]
        assert not df.empty
        assert np.all(np.isfinite(df["Close"].to_numpy(dtype=float)))


def test_f2_taa_signal_to_execution_t_plus_1_no_lookahead() -> None:
    panels_a = make_30yr_panels(n_days=160, seed=303)
    panels_b = make_30yr_panels(n_days=160, seed=303)
    cutoff = panels_a["SP500"].index[100]

    for m in CORE_5_MARKETS:
        df_mut = panels_b[m].copy()
        df_mut.loc[df_mut.index >= cutoff, "Close"] *= 2.5
        df_mut.loc[df_mut.index >= cutoff, "Open"] *= 2.5
        df_mut.loc[df_mut.index >= cutoff, "High"] *= 2.5
        df_mut.loc[df_mut.index >= cutoff, "Low"] *= 2.5
        panels_b[m] = df_mut

    def _run(p) -> pd.Series:
        bt = Historical30YrBacktester(
            start_date=str(p["SP500"].index[0].date()),
            end_date=str(p["SP500"].index[-1].date()),
            rebalance_freq_days=20,
        )
        bt._panels = p
        bt._prepare_matrices()
        res = bt.run_simulation()
        return res.equity_curve

    eq_a = _run(panels_a)
    eq_b = _run(panels_b)
    pre_idx = eq_a.index[eq_a.index < cutoff]
    pd.testing.assert_series_equal(eq_a.loc[pre_idx], eq_b.loc[pre_idx], atol=1e-6, rtol=1e-9)


# ==============================================================================
# E2E-F3: R1 Phase Benchmarks (src.*-Coupled) & Desync Audit (5 functions / 12 items)
# ==============================================================================


def test_f3_phase119_gat_latency_determinism_parity() -> None:
    from trading_system.scripts.benchmark_phase119_gat_latency_determinism import (
        run_cross_backend_numerical_parity,
    )

    parity = run_cross_backend_numerical_parity()
    assert parity.get("torch_available", True) is not False
    for scenario, seed_map in parity.items():
        if scenario == "torch_available":
            continue
        for seed_key, metrics in seed_map.items():
            cos_1s = metrics["horizons"]["1s"]["cosine_similarity"]
            assert cos_1s >= 0.999999, f"GAT cross-backend parity drift in {scenario}/{seed_key}: {cos_1s}"


@pytest.mark.parametrize("phase", [116, 117, 118, 119, 120, 121, 122, 123])
def test_f3_phase116_to_123_src_coupled_isolated_smoke(phase: int, tmp_path: Path) -> None:
    out = run_isolated_phase_benchmark(phase=phase, sandbox_dir=tmp_path)
    sandbox = out["sandbox_root"]
    if out["return_value"] is not None:
        assert isinstance(out["return_value"], dict)
    json_outputs = list(sandbox.rglob(f"*phase{phase}*.json"))
    assert len(json_outputs) >= 1, f"Phase {phase} produced no JSON report inside isolated sandbox"


def test_f3_quarantined_benchmarks_30year_metadata_invariants() -> None:
    status_path = PROJECT_ROOT / "benchmarks" / "30year" / "status.json"
    summary_path = PROJECT_ROOT / "benchmarks" / "30year" / "stock_universe_summary.json"
    status = json.loads(status_path.read_text(encoding="utf-8"))
    summary = json.loads(summary_path.read_text(encoding="utf-8"))

    assert status.get("status") == "QUARANTINED"
    assert status.get("verified") is False
    assert status.get("quarantined") is True
    assert status.get("official_benchmark") is None
    assert status.get("return_provenance") == "archived_post_hoc_annual_scaling"
    assert type(status.get("synthetic_rows")) is int and status.get("synthetic_rows") == 0
    assert summary["metadata"].get("verification_status") == "QUARANTINED"


def test_f3_unscaled_comparison_delta_vs_baseline_positive() -> None:
    base_path = PROJECT_ROOT / "benchmarks" / "comparison" / "baseline_metrics.json"
    after_path = PROJECT_ROOT / "benchmarks" / "comparison" / "after_metrics.json"
    b = json.loads(base_path.read_text(encoding="utf-8"))["stock_universe"]
    a = json.loads(after_path.read_text(encoding="utf-8"))["stock_universe"]

    assert a["cagr_pct"] > b["cagr_pct"]
    assert a["total_net_return_pct"] > b["total_net_return_pct"]
    assert a["sharpe_ratio"] > b["sharpe_ratio"]
    assert a["sortino_ratio"] > b["sortino_ratio"]
    assert a["calmar_ratio"] > b["calmar_ratio"]
    assert a["max_drawdown_pct"] >= b["max_drawdown_pct"]
    assert type(a["synthetic_rows"]) is int and a["synthetic_rows"] == 0


def test_f3_result_desync_detection_documented_audit() -> None:
    bench_status = json.loads((PROJECT_ROOT / "benchmarks" / "30year" / "status.json").read_text(encoding="utf-8"))
    res_status = json.loads((PROJECT_ROOT / "trading_system" / "result" / "status.json").read_text(encoding="utf-8"))

    assert bench_status["status"] == "QUARANTINED"
    assert bench_status["official_benchmark"] is None
    assert res_status["status"] in ("VERIFIED", "QUARANTINED")
    assert res_status["release"] == bench_status["release"]


# ==============================================================================
# E2E-F4: R2 Production Pipeline Reproducibility & Non-Regression (5 tests)
# ==============================================================================


def test_f4_r2_pipeline_offline_causal_full_inference_smoke(
    isolated_env: Dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import run_pipeline as rp

    monkeypatch.chdir(isolated_env["root"])
    monkeypatch.setenv("SKIP_TRAINING", "1")
    monkeypatch.delenv("SKIP_INFERENCE", raising=False)
    monkeypatch.setenv("INFERENCE_TARGET", "KOSPI,SP500")
    monkeypatch.setenv("PRESEED_MODE", "false")
    monkeypatch.setenv("DOWNLOAD_DB_FROM_GITHUB", "false")

    dates = pd.bdate_range("2025-01-02", periods=80)
    rng = np.random.default_rng(42)
    symbols = ["005930", "000660", "AAPL", "MSFT"]
    markets = {"005930": "KOSPI", "000660": "KOSPI", "AAPL": "SP500", "MSFT": "SP500"}
    universe_df = pd.DataFrame(
        [
            {"symbol": s, "name": s, "market": markets[s], "sector": "Technology", "shares_outstanding": 1e8}
            for s in symbols
        ]
    )
    prices_dict = {}
    for s in symbols:
        base = 70000.0 if markets[s] == "KOSPI" else 180.0
        closes = base * np.cumprod(1.0 + rng.normal(0.0005, 0.012, size=len(dates)))
        prices_dict[s] = pd.DataFrame(
            {
                "Open": closes * 0.998,
                "High": closes * 1.01,
                "Low": closes * 0.99,
                "Close": closes,
                "Volume": np.full(len(dates), 5_000_000.0),
            },
            index=dates,
        )

    indicator_df = make_macro_indicator_df(n_days=len(dates), bear_tail=False, vix_tail=16.0)
    indicator_df.index = dates
    indicator_df["usdkrw"] = 1350.0
    indicator_df["kr10y"] = 3.3
    indicator_df["wti"] = 74.0
    indicator_df["gold"] = 2300.0
    indicator_df["sp500"] = np.linspace(5000.0, 5200.0, len(dates))
    indicator_df["kospi"] = np.linspace(2500.0, 2650.0, len(dates))

    reg_df = pd.DataFrame(
        {
            "symbol": symbols,
            "market": [markets[s] for s in symbols],
            1: [0.002, 0.001, 0.003, 0.002],
            5: [0.010, 0.008, 0.015, 0.012],
            10: [0.020, 0.015, 0.025, 0.020],
            20: [0.035, 0.025, 0.045, 0.030],
            60: [0.060, 0.040, 0.080, 0.055],
            120: [0.090, 0.060, 0.120, 0.085],
        }
    )
    surge_df = pd.DataFrame(
        {
            "symbol": symbols,
            "surge_1d": [0.1, 0.1, 0.2, 0.1],
            "surge_3d": [0.2, 0.1, 0.3, 0.2],
            "surge_5d": [0.3, 0.2, 0.4, 0.3],
            "surge_20d": [0.4, 0.3, 0.5, 0.4],
        }
    )
    ll_df = pd.DataFrame({"symbol": symbols, "lead_lag_score": [0.55, 0.50, 0.65, 0.60], "ll_score": [0.55, 0.50, 0.65, 0.60]})
    fake_summary = {"vix": 16.0, "us10y": 4.0, "kr10y": 3.3, "usdkrw": 1350.0, "wti": 74.0, "gold": 2300.0, "sp500": 5200.0, "kospi": 2650.0}

    _orig_load = CrisisDetector.load_state
    _orig_save = CrisisDetector.save_state
    crisis_path = str(isolated_env["crisis_state_path"])

    with (
        patch.object(CrisisDetector, "load_state", lambda self, file_path=None: _orig_load(self, crisis_path)),
        patch.object(CrisisDetector, "save_state", lambda self, file_path=None: _orig_save(self, crisis_path)),
        patch.object(rp.GlobalMarketClient, "get_summary", return_value=fake_summary),
        patch.object(rp.MarketIndicatorStorage, "get_universe", return_value=universe_df),
        patch.object(rp, "fetch_indicator_history", return_value=indicator_df),
        patch.object(rp, "_get_excluded_krx_symbols", return_value=set()),
        patch.object(rp, "prefetch_prices_batch", return_value=len(symbols)),
        patch.object(rp, "fetch_data_fdr", side_effect=lambda sym, *a, **kw: prices_dict[sym].copy()),
        patch.object(rp, "fetch_and_store_fundamentals_batch", return_value=None),
        patch.object(rp.OnDevicePredictionModel, "load_models", return_value=None),
        patch.object(rp.OnDevicePredictionModel, "load_surge_models", return_value=None),
        patch.object(rp.OnDevicePredictionModel, "load_lead_lag", return_value=None),
        patch.object(rp.OnDevicePredictionModel, "predict_all", return_value=(reg_df.copy(), surge_df.copy())),
        patch.object(rp.OnDevicePredictionModel, "predict_lead_lag", return_value=ll_df.copy()),
        patch.object(rp.VCPSurgePredictor, "load_models", return_value=None),
        patch.object(rp.VCPSurgePredictor, "predict", return_value=pd.DataFrame({"symbol": symbols, "vcp_ml_score": [0.5] * 4})),
        patch("generate_report.main", return_value=None),
    ):
        res_df, msg = rp.execute_prediction_pipeline()

    assert isinstance(res_df, pd.DataFrame) and not res_df.empty
    assert isinstance(msg, str) and len(msg) > 0

    result_dir = isolated_env["output_result_dir"]
    for artifact in (
        "pipeline_result.txt",
        "pipeline_result.csv",
        "pipeline_result.jsonl",
        "ensemble_predictions.txt",
        "strategy_data_coverage_report.txt",
        "portfolio_allocation.txt",
    ):
        fp = result_dir / artifact
        assert fp.is_file() and fp.stat().st_size > 0, f"Missing/empty output artifact: {fp}"

    storage = MarketIndicatorStorage(db_path=str(isolated_env["db_path"]))
    try:
        with storage._connect() as conn:
            row = conn.execute("SELECT status FROM pipeline_run_history ORDER BY start_time DESC LIMIT 1").fetchone()
            assert row is not None and row[0] == "SUCCESS"
            ens_cnt = conn.execute("SELECT COUNT(*) FROM ensemble_predictions").fetchone()[0]
            hist_cnt = conn.execute("SELECT COUNT(*) FROM ensemble_prediction_history").fetchone()[0]
            assert ens_cnt >= len(symbols)
            assert hist_cnt >= len(symbols)
    finally:
        storage.close()


def test_f4_r2_dual_tree_parity_strict_388() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "verify_dual_tree_parity.py"),
            "--check",
            "--strict",
            "--min-files",
            "388",
            "--json",
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Dual-tree parity failed: {proc.stderr}"
    payload = json.loads(proc.stdout)
    assert payload["passed"] is True
    assert payload["mismatched_count"] == 0
    assert payload["identical_count"] >= 388


def test_f4_r2_prediction_reporter_multi_market_partitioning(tmp_path: Path) -> None:
    universe = pd.DataFrame(
        [
            {"symbol": "AAPL", "name": "Apple", "market": "SP500"},
            {"symbol": "005930", "name": "Samsung", "market": "KOSPI"},
        ]
    )
    df_strat = pd.DataFrame([{"symbol": "AAPL", "mq_score": 0.82}, {"symbol": "005930", "mq_score": 0.74}])
    out_main = save_strategy_predictions_report(
        df_strat=df_strat,
        score_col="mq_score",
        title="MQ Factor",
        output_filename="mq_factor_predictions.txt",
        result_dir=str(tmp_path),
        universe=universe,
    )
    assert out_main is not None and Path(out_main).is_file()
    assert (tmp_path / "mq_factor_predictions_SP500.txt").is_file()
    assert (tmp_path / "mq_factor_predictions_KOSPI.txt").is_file()

    ens_df = pd.DataFrame(
        [
            {"symbol": "AAPL", "ensemble_score": 0.81, "ensemble_expected_return": 0.04},
            {"symbol": "005930", "ensemble_score": 0.73, "ensemble_expected_return": 0.03},
        ]
    )
    ens_main = save_ensemble_predictions_report(
        df_ensemble=ens_df,
        result_dir=str(tmp_path),
        universe=universe,
    )
    assert ens_main is not None and Path(ens_main).is_file()


def test_f4_r2_coverage_analyzer_respects_nan_sparse_hygiene() -> None:
    raw_scores = pd.DataFrame(
        {
            "symbol": ["AAPL", "MSFT", "005930", "000660"],
            "reg_score": [0.7, 0.6, 0.5, 0.4],
            "vcp_rule_score": [0.85, np.nan, np.nan, np.nan],
        }
    )
    ens_df = pd.DataFrame({"symbol": ["AAPL", "MSFT", "005930", "000660"], "ensemble_score": [0.7, 0.6, 0.5, 0.4]})
    analyzer = StrategyCoverageAnalyzer(strategies=["regression", "vcp_rule"])
    stats = analyzer.analyze_coverage(ensemble_df=ens_df, raw_scores=raw_scores)

    assert stats["total_symbols"] == 4
    assert stats["strategies"]["regression"]["coverage_pct"] == 100.0
    assert stats["strategies"]["vcp_rule"]["valid_count"] == 1
    assert stats["strategies"]["vcp_rule"]["coverage_pct"] == 25.0
    rep = analyzer.generate_coverage_report(stats, date_str="2026-01-01")
    assert "vcp_rule" in rep


def test_f4_r2_regime_detector_and_crisis_gate_deterministic() -> None:
    macro_bull = make_macro_indicator_df(n_days=120, bear_tail=False, vix_tail=14.0, seed=7)
    macro_bear = make_macro_indicator_df(n_days=120, bear_tail=True, vix_tail=36.0, seed=7)

    det = MarketRegimeDetector()
    r_bull = det.predict_2d_regime(macro_bull)
    r_bear = det.predict_2d_regime(macro_bear)

    assert abs(sum(float(v) for k, v in r_bull["regime_probs"].items() if k.startswith("p_")) - 1.0) < 1e-4
    assert abs(sum(float(v) for k, v in r_bear["regime_probs"].items() if k.startswith("p_")) - 1.0) < 1e-4
    assert abs(sum(float(v) for v in r_bull["regime_2d_probs"].values()) - 1.0) < 1e-4

    cd_bull = CrisisDetector()
    cd_bull.evaluate(vix=14.0, dd=0.0)
    cd_bear = CrisisDetector()
    cd_bear.evaluate(vix=36.0, dd=-0.12)
    assert cd_bull.get_smooth_crisis_position_multiplier() > cd_bear.get_smooth_crisis_position_multiplier()


# ==============================================================================
# E2E-F5: R3 Data Integrity & Zero Look-Ahead Enforcement (5 tests)
# ==============================================================================


def test_f5_r3_statutory_filing_lag_and_zero_future_leakage() -> None:
    assert compute_regulatory_filing_lag("2025-03-31", "quarterly", is_krx=True) == "2025-05-15"
    assert compute_regulatory_filing_lag("2025-12-31", "annual", is_krx=True) == "2026-03-31"
    assert compute_regulatory_filing_lag("2025-03-31", "quarterly", is_krx=False) == "2025-05-10"
    assert compute_regulatory_filing_lag("2025-12-31", "annual", is_krx=False) == "2026-03-01"

    dates = pd.bdate_range("2025-01-01", periods=90)
    prices = pd.DataFrame({"close": np.linspace(100.0, 120.0, len(dates))}, index=dates)
    funds = pd.DataFrame(
        [
            {"date": "2024-12-31", "revenue": 1e9, "net_income": 1e8, "eps": 2.0, "book_value": 5e8},
            {"date": "2025-03-31", "revenue": 2e9, "net_income": 2e8, "eps": 4.0, "book_value": 6e8},
        ]
    )
    aligned = align_fundamentals_causally(prices, funds, is_krx=False)
    pre_10k = aligned.loc[aligned.index < pd.Timestamp("2025-03-01"), "revenue"]
    assert pre_10k.isna().all()
    post_10k = aligned.loc[aligned.index >= pd.Timestamp("2025-03-02"), "revenue"]
    assert (post_10k == 1e9).all()


def test_f5_r3_wcom_and_tma_withdrawal_windows_opaque() -> None:
    panel = make_multi_stock_panel(n_days=120, start_date="2002-02-01", seed=77)
    wcom_df = panel.price_tensor["AAPL"].copy()
    wcom_df["roe"] = 0.25
    wcom_df["operating_margin"] = 0.20
    panel.price_tensor["WCOM"] = wcom_df
    panel.symbols.append("WCOM")
    panel.market_map["WCOM"] = "NASDAQ"
    panel.sector_map["WCOM"] = "Technology"
    panel.adv_matrix["WCOM"] = panel.adv_matrix["AAPL"]
    panel.delisting_registry["WCOM"] = panel.delisting_registry["AAPL"]

    bt = HistoricalStockUniverseBacktester(strict_pit=True)
    withdrawn_day = pd.Timestamp("2002-06-25")
    if withdrawn_day not in wcom_df.index:
        withdrawn_day = wcom_df.index[wcom_df.index >= pd.Timestamp("2002-06-25")][0]

    scores_with = bt.compute_alpha_scores(withdrawn_day, "BULL_LOW_VOL", panel=panel)
    panel_no_fund = make_multi_stock_panel(n_days=120, start_date="2002-02-01", seed=77)
    wcom_tech = wcom_df.copy()
    wcom_tech["roe"] = np.nan
    wcom_tech["operating_margin"] = np.nan
    panel_no_fund.price_tensor["WCOM"] = wcom_tech
    panel_no_fund.symbols.append("WCOM")
    panel_no_fund.market_map["WCOM"] = "NASDAQ"
    panel_no_fund.sector_map["WCOM"] = "Technology"
    panel_no_fund.adv_matrix["WCOM"] = panel_no_fund.adv_matrix["AAPL"]
    panel_no_fund.delisting_registry["WCOM"] = panel_no_fund.delisting_registry["AAPL"]

    scores_tech_only = bt.compute_alpha_scores(withdrawn_day, "BULL_LOW_VOL", panel=panel_no_fund)
    assert scores_with["WCOM"] == pytest.approx(scores_tech_only["WCOM"], abs=1e-9)

    # Also verify TMA withdrawal window (2008-03-07..2008-03-11) & restatement (2008-03-12)
    tma_dates = pd.to_datetime(["2008-03-06", "2008-03-07", "2008-03-10", "2008-03-12"])
    tma_daily = pd.DataFrame(
        {
            "close": [10.0, 9.0, 8.0, 8.5],
            "roe": [0.18, 0.18, 0.18, 0.22],
            "operating_margin": [0.14, 0.14, 0.14, 0.16],
            "date_available": ["2008-02-20", "2008-02-20", "2008-02-20", "2008-03-12"],
        },
        index=tma_dates,
    )
    from src.backtest.historical_stock_universe_pipeline import _mask_withdrawn_fundamentals

    tma_masked = _mask_withdrawn_fundamentals("TMA", tma_daily)
    assert tma_masked.loc[pd.Timestamp("2008-03-06"), "roe"] == pytest.approx(0.18)
    assert pd.isna(tma_masked.loc[pd.Timestamp("2008-03-07"), "roe"])
    assert pd.isna(tma_masked.loc[pd.Timestamp("2008-03-10"), "operating_margin"])
    assert tma_masked.loc[pd.Timestamp("2008-03-12"), "roe"] == pytest.approx(0.22)


def test_f5_r3_native_int_synthetic_rows_zero_and_strict_pit_fail_closed(tmp_path: Path) -> None:
    empty_cache = tmp_path / "empty_parquet_cache"
    empty_cache.mkdir()
    pipe = HistoricalStockUniversePipeline(cache_dir=str(empty_cache), strict_pit=True)
    meta = pipe.universe.get_listing_metadata("AAPL")
    assert meta is not None
    with pytest.raises(FileNotFoundError):
        pipe._load_stock_history("AAPL", meta, "2020-01-01", "2020-06-30")
    bt_empty = HistoricalStockUniverseBacktester(pipeline=pipe, strict_pit=True, symbols_per_market=5)
    empty_panel = bt_empty.load_panel()
    assert len(empty_panel.symbols) == 0
    assert pipe.get_synthetic_row_count() == 0

    panel = make_multi_stock_panel(n_days=120, seed=19)
    bt = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        strict_pit=True,
    )
    bt._panel = panel
    res = bt.run_backtest()
    bt.export_artifacts(res, result_dir=tmp_path)
    summary = json.loads((tmp_path / "backtest_30year_stock_universe_summary.json").read_text(encoding="utf-8"))
    synth = summary["metadata"]["synthetic_rows"]
    assert type(synth) is int and synth == 0


def test_f5_r3_no_temporal_bfill_in_stock_universe_and_pipeline(tmp_path: Path) -> None:
    panel_a = make_multi_stock_panel(n_days=120, seed=88)
    panel_b = make_multi_stock_panel(n_days=120, seed=88)
    cutoff = panel_a.dates[80]

    for sym, df in panel_b.price_tensor.items():
        df_mut = df.copy()
        df_mut.loc[df_mut.index >= cutoff, "close"] *= 3.0
        df_mut.loc[df_mut.index >= cutoff, "volume"] *= 0.2
        panel_b.price_tensor[sym] = df_mut

    f_a = compute_cross_sectional_factor_scores(panel_a, date=cutoff)
    f_b = compute_cross_sectional_factor_scores(panel_b, date=cutoff)
    pd.testing.assert_frame_equal(f_a, f_b)

    model = OnDevicePredictionModel(model_dir=str(tmp_path))
    df_px_a = panel_a.price_tensor["AAPL"].rename(
        columns={"open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"}
    )
    df_px_b = panel_b.price_tensor["AAPL"].rename(
        columns={"open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"}
    )
    feat_a = model._create_features(df_px_a.copy(), indicator_df=None, is_krx_symbol=False)
    feat_b = model._create_features(df_px_b.copy(), indicator_df=None, is_krx_symbol=False)
    pre_mask = feat_a.index < cutoff
    pd.testing.assert_frame_equal(feat_a.loc[pre_mask], feat_b.loc[pre_mask])

    if require_post_m1_causality():
        for rel in (
            "src/backtest/historical_30yr_pipeline.py",
            "src/backtest/historical_30yr_backtester.py",
        ):
            src_text = (PROJECT_ROOT / rel).read_text(encoding="utf-8")
            assert ".bfill(" not in src_text, f"Temporal .bfill() still present in {rel}"


def test_f5_r3_outcome_backfill_causal_isolation(isolated_env: Dict[str, Path]) -> None:
    storage = MarketIndicatorStorage(db_path=str(isolated_env["db_path"]))
    price_db = StockPriceDB(db_path=str(isolated_env["stock_price_db_path"]))
    try:
        dates = pd.bdate_range("2025-01-02", periods=140)
        closes = np.linspace(100.0, 140.0, len(dates))
        opens = closes * 0.99
        px_df = pd.DataFrame(
            {
                "Open": opens,
                "High": closes * 1.01,
                "Low": opens * 0.99,
                "Close": closes,
                "Volume": np.full(len(dates), 100_000.0),
            },
            index=dates,
        )
        price_db.update_prices_batch({"AAPL": px_df}, bypass_validation=True)

        pred_date = str(dates[5].date())
        ens_df = pd.DataFrame([{"symbol": "AAPL", "reg_score": 0.8, "ensemble_score": 0.8}])
        storage.save_ensemble_predictions(ens_df, date_str=pred_date)

        updated = storage.update_ensemble_outcomes(
            prices_getter=price_db.get_prices,
            horizon=20,
            min_date=pred_date,
        )
        assert updated >= 1

        with storage._connect() as conn:
            row = conn.execute(
                "SELECT actual_return_1d, actual_return_5d, actual_return_20d, actual_return_60d, actual_return_120d "
                "FROM ensemble_prediction_history WHERE symbol='AAPL' AND date=?",
                (pred_date,),
            ).fetchone()
        assert row is not None
        ret_1d, ret_5d, ret_20d, ret_60d, ret_120d = row
        assert ret_1d is not None and ret_5d is not None and ret_20d is not None
        expected_1d = float(closes[6] / opens[6] - 1.0)
        assert float(ret_1d) == pytest.approx(expected_1d, rel=1e-5)
        if require_post_m1_causality():
            assert ret_60d is not None and ret_120d is not None
    finally:
        price_db.close()
        storage.close()
