"""Tier 4: Real-World Workload Scenario E2E Tests (S1..S6, 3 fast + 3 @pytest.mark.slow)."""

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

from src.analysis.regime_detector import MarketRegimeDetector
from src.backtest.historical_stock_universe_backtester import compute_cross_sectional_factor_scores
from src.backtest.historical_stock_universe_pipeline import _mask_withdrawn_fundamentals
from src.data_layer.earnings_data import compute_regulatory_filing_lag
from src.data_layer.indicator_storage import MarketIndicatorStorage
from src.risk.risk_manager import CrisisDetector
from scripts.verify_dual_tree_parity import DualTreeParityVerifier
import generate_report

from .conftest import (
    CORE_5_MARKETS,
    PROJECT_ROOT,
    assert_cagr_gate,
    get_baseline_stock_universe_targets,
    get_baseline_taa_targets,
    load_normalized_benchmark_metrics,
    make_macro_indicator_df,
    make_multi_stock_panel,
    run_isolated_phase_benchmark,
)


def _run_seeded_offline_pipeline(
    sandbox: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> pd.DataFrame:
    import run_pipeline as rp

    db_path = sandbox / "market_indicators.db"
    price_db_path = sandbox / "stock_prices.db"
    trade_db_path = sandbox / "trade_logs.db"
    result_dir = sandbox / "result"
    result_dir.mkdir(parents=True, exist_ok=True)
    crisis_path = str(sandbox / "crisis_state.json")

    monkeypatch.chdir(sandbox)
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("STOCK_PRICE_DB_PATH", str(price_db_path))
    monkeypatch.setenv("TRADE_LOGS_DB_PATH", str(trade_db_path))
    monkeypatch.setenv("OUTPUT_RESULT_DIR", str(result_dir))
    monkeypatch.setenv("SKIP_TRAINING", "1")
    monkeypatch.delenv("SKIP_INFERENCE", raising=False)
    monkeypatch.setenv("INFERENCE_TARGET", "KOSPI,SP500")
    monkeypatch.setenv("PRESEED_MODE", "false")
    monkeypatch.setenv("DOWNLOAD_DB_FROM_GITHUB", "false")

    dates = pd.bdate_range("2025-01-02", periods=80)
    rng = np.random.default_rng(1234)
    symbols = ["005930", "000660", "AAPL", "MSFT"]
    markets = {"005930": "KOSPI", "000660": "KOSPI", "AAPL": "SP500", "MSFT": "SP500"}
    universe_df = pd.DataFrame(
        [{"symbol": s, "name": s, "market": markets[s], "sector": "Technology", "shares_outstanding": 1e8} for s in symbols]
    )
    prices_dict = {}
    for s in symbols:
        base = 70000.0 if markets[s] == "KOSPI" else 180.0
        closes = base * np.cumprod(1.0 + rng.normal(0.0005, 0.012, size=len(dates)))
        prices_dict[s] = pd.DataFrame(
            {"Open": closes * 0.998, "High": closes * 1.01, "Low": closes * 0.99, "Close": closes, "Volume": np.full(len(dates), 5e6)},
            index=dates,
        )

    ind_df = make_macro_indicator_df(n_days=len(dates), bear_tail=False, vix_tail=16.0, seed=12)
    ind_df.index = dates
    ind_df["usdkrw"] = 1345.0
    ind_df["kr10y"] = 3.3
    ind_df["wti"] = 74.0
    ind_df["gold"] = 2300.0
    ind_df["sp500"] = np.linspace(5000.0, 5200.0, len(dates))
    ind_df["kospi"] = np.linspace(2500.0, 2650.0, len(dates))

    reg_df = pd.DataFrame(
        {"symbol": symbols, "market": [markets[s] for s in symbols], 1: [0.002] * 4, 5: [0.01] * 4, 10: [0.02] * 4, 20: [0.04, 0.03, 0.05, 0.02], 60: [0.07] * 4, 120: [0.10] * 4}
    )
    surge_df = pd.DataFrame({"symbol": symbols, "surge_1d": [0.1] * 4, "surge_3d": [0.2] * 4, "surge_5d": [0.3] * 4, "surge_20d": [0.4] * 4})
    ll_df = pd.DataFrame({"symbol": symbols, "lead_lag_score": [0.6, 0.55, 0.7, 0.5], "ll_score": [0.6, 0.55, 0.7, 0.5]})

    _orig_load = CrisisDetector.load_state
    _orig_save = CrisisDetector.save_state

    with (
        patch.object(CrisisDetector, "load_state", lambda self, file_path=None: _orig_load(self, crisis_path)),
        patch.object(CrisisDetector, "save_state", lambda self, file_path=None: _orig_save(self, crisis_path)),
        patch.object(rp.GlobalMarketClient, "get_summary", return_value={"vix": 16.0, "usdkrw": 1345.0}),
        patch.object(rp.MarketIndicatorStorage, "get_universe", return_value=universe_df),
        patch.object(rp, "fetch_indicator_history", return_value=ind_df),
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
        res_df, _ = rp.execute_prediction_pipeline()

    storage = MarketIndicatorStorage(db_path=str(db_path))
    try:
        with storage._connect() as conn:
            row = conn.execute("SELECT status FROM pipeline_run_history ORDER BY start_time DESC LIMIT 1").fetchone()
            assert row is not None and row[0] == "SUCCESS"
    finally:
        storage.close()
    return res_df


def test_s1_offline_daily_production_pipeline_end_to_end_determinism(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S1: Repeated isolated offline production pipeline runs yield identical ensemble rankings."""
    res_1 = _run_seeded_offline_pipeline(tmp_path / "run_1", monkeypatch)
    res_2 = _run_seeded_offline_pipeline(tmp_path / "run_2", monkeypatch)

    assert not res_1.empty and not res_2.empty
    s1 = res_1.sort_values("symbol").reset_index(drop=True)
    s2 = res_2.sort_values("symbol").reset_index(drop=True)
    assert list(s1["symbol"]) == list(s2["symbol"])
    for col in ("ensemble_score", "ensemble_expected_return"):
        if col in s1.columns and col in s2.columns:
            np.testing.assert_allclose(s1[col].to_numpy(dtype=float), s2[col].to_numpy(dtype=float), atol=1e-6)


def test_s2_adversarial_lookahead_and_quarantine_protection_workflow() -> None:
    """S2: Governance & causality stress workflow (quarantine HTML rejection + future mutation invariance + WCOM)."""
    html_out = generate_report.build_30year_benchmark_dashboard_html(
        result_dir=PROJECT_ROOT / "benchmarks" / "30year"
    )
    assert "UNVERIFIED" in html_out
    assert "104.49" not in html_out

    panel_a = make_multi_stock_panel(n_days=120, seed=55)
    panel_b = make_multi_stock_panel(n_days=120, seed=55)
    cutoff = panel_a.dates[75]
    for sym, df in panel_b.price_tensor.items():
        df_m = df.copy()
        df_m.loc[df_m.index >= cutoff, "close"] *= 4.0
        panel_b.price_tensor[sym] = df_m

    f_a = compute_cross_sectional_factor_scores(panel_a, date=cutoff)
    f_b = compute_cross_sectional_factor_scores(panel_b, date=cutoff)
    pd.testing.assert_frame_equal(f_a, f_b)

    macro_a = make_macro_indicator_df(n_days=120, bear_tail=False, vix_tail=15.0, seed=9)
    macro_b = macro_a.copy()
    det = MarketRegimeDetector()
    r1 = det.predict_2d_regime(macro_a.iloc[:80])
    macro_b.iloc[80:, macro_b.columns.get_loc("vix")] = 65.0
    r2 = det.predict_2d_regime(macro_b.iloc[:80])
    assert r1["combo_label"] == r2["combo_label"]

    assert compute_regulatory_filing_lag("2025-12-31", "annual", is_krx=True) == "2026-03-31"
    wcom_df = pd.DataFrame({"roe": [0.2, 0.2], "date_available": ["2002-05-10", "2002-05-10"]}, index=pd.to_datetime(["2002-06-24", "2002-06-25"]))
    masked = _mask_withdrawn_fundamentals("WCOM", wcom_df)
    assert pd.isna(masked.loc[pd.Timestamp("2002-06-25"), "roe"])


def test_s3_all_src_coupled_phase_benchmarks_zero_repo_mutation_gate(tmp_path: Path) -> None:
    """S3: Execute all 9 src.*-coupled benchmark_phase scripts isolated and assert zero repo mutation & parity."""
    watched_dirs = [
        PROJECT_ROOT / "reports",
        PROJECT_ROOT / "trading_system" / "reports",
        PROJECT_ROOT / "scripts",
    ]
    before = {
        str(p): p.stat().st_mtime_ns
        for d in watched_dirs
        if d.exists()
        for p in d.rglob("*")
        if p.is_file()
    }

    for phase in range(116, 124):
        out = run_isolated_phase_benchmark(phase=phase, sandbox_dir=tmp_path)
        assert len(list(out["sandbox_root"].rglob(f"*phase{phase}*.json"))) >= 1

    proc119 = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "trading_system" / "scripts" / "benchmark_phase119_gat_latency_determinism.py")],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc119.returncode == 0
    assert "CROSS-BACKEND NUMERICAL PARITY" in proc119.stdout

    after = {
        str(p): p.stat().st_mtime_ns
        for d in watched_dirs
        if d.exists()
        for p in d.rglob("*")
        if p.is_file()
    }
    assert before == after

    parity = DualTreeParityVerifier(
        src_dir=PROJECT_ROOT / "src",
        target_dir=PROJECT_ROOT / "trading_system" / "src",
        file_pattern="*.py",
        strict_mode=True,
        min_files=388,
    ).verify()
    assert parity.status == "PASS"
    assert parity.mismatch_count == 0


@pytest.mark.slow
def test_s4_taa_full_30yr_subprocess_with_verify_e2e(tmp_path: Path) -> None:
    """S4 (@slow): Full 30-year 5-market TAA CLI subprocess with --verify (24/24 PASS) & CAGR gate."""
    out_dir = tmp_path / "taa_30yr_out"
    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "run_30year_historical_backtest.py"),
            "--output-dir",
            str(out_dir),
            "--verify",
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert proc.returncode == 0, f"TAA 30yr failed:\n{proc.stdout}\n{proc.stderr}"
    assert "[PASS] ALL VERIFICATION ASSERTIONS PASSED" in proc.stdout

    for fname in (
        "backtest_30year_summary.json",
        "backtest_30year_annual_distribution.csv",
        "backtest_30year_crisis_breakdown.csv",
        "quant_benchmark_30year_backtest_report.md",
    ):
        assert (out_dir / fname).is_file(), f"Missing TAA artifact: {fname}"

    raw = json.loads((out_dir / "backtest_30year_summary.json").read_text(encoding="utf-8"))
    assert raw["metadata"]["total_trading_days"] >= 8089
    assert len(raw["metadata"]["markets"]) == 18
    norm = load_normalized_benchmark_metrics(out_dir / "backtest_30year_summary.json")
    assert type(norm["synthetic_rows"]) is int and norm["synthetic_rows"] == 0
    rm_taa = norm["return_multiplier"]
    assert not isinstance(rm_taa, bool) and isinstance(rm_taa, (int, float)) and float(rm_taa) == 1.0
    assert norm["total_net_return_pct"] < norm["total_gross_return_pct"]
    assert norm["max_drawdown_pct"] >= -40.0

    base_cagr, base_net_ret = get_baseline_taa_targets()
    assert_cagr_gate(norm["cagr_pct"], norm["total_net_return_pct"], base_cagr, base_net_ret)


@pytest.mark.slow
def test_s5_stock_universe_full_30yr_unscaled_subprocess_e2e(tmp_path: Path) -> None:
    """S5 (@slow): Full 30-year unscaled strict-PIT 106-symbol subprocess via compare_30year_execution_baselines.py."""
    out_dir = tmp_path / "su_30yr_out"
    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "compare_30year_execution_baselines.py"),
            "--only",
            "after_10d",
            "--output-dir",
            str(out_dir),
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=420,
        check=False,
    )
    assert proc.returncode == 0, f"Stock Universe 30yr failed:\n{proc.stdout}\n{proc.stderr}"

    comp = json.loads((out_dir / "comparison.json").read_text(encoding="utf-8"))
    assert not isinstance(comp["return_multiplier"], bool) and comp["return_multiplier"] == 1.0
    assert type(comp["synthetic_rows"]) is int and comp["synthetic_rows"] == 0
    assert len(comp["symbols"]) == 106
    assert set(comp["markets"]) == set(CORE_5_MARKETS)

    raw_su = json.loads((out_dir / "after_10d" / "backtest_30year_stock_universe_summary.json").read_text(encoding="utf-8"))
    assert raw_su["metadata"]["total_trading_days"] == 8000

    curve = pd.read_csv(out_dir / "after_10d" / "daily_curve.csv")
    assert len(curve) == 8001
    assert str(curve["date"].iloc[0])[:10] == "1996-01-01"
    assert curve["net_return"].iloc[0] == pytest.approx(0.0, abs=1e-12)
    np.testing.assert_allclose(
        curve["net_equity"].pct_change().dropna().to_numpy(dtype=float),
        curve["net_return"].iloc[1:].to_numpy(dtype=float),
        atol=1e-9,
    )
    assert (curve["net_equity"] <= curve["gross_equity"] + 1e-6).all()

    norm = load_normalized_benchmark_metrics(out_dir / "after_10d" / "backtest_30year_stock_universe_summary.json")
    assert norm["max_drawdown_pct"] >= -15.0
    assert norm["sharpe_ratio"] >= 1.0

    base_cagr, base_net_ret = get_baseline_stock_universe_targets()
    assert_cagr_gate(norm["cagr_pct"], norm["total_net_return_pct"], base_cagr, base_net_ret)


@pytest.mark.slow
def test_s6_live_db_market_data_integrity_diagnostic_suite() -> None:
    """S6 (@slow): Live SQLite DB verification via scripts/verify_market_data_integrity.py."""
    proc = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "scripts" / "verify_market_data_integrity.py")],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, f"verify_market_data_integrity failed:\n{proc.stdout}\n{proc.stderr}"
    assert "ALL VERIFICATIONS PASSED" in proc.stdout
