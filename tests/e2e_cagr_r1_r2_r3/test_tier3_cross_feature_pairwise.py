"""Tier 3: Cross-Feature Pairwise Combination E2E Tests (E2E-F1..E2E-F5, 6 tests)."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_stock_universe_backtester import HistoricalStockUniverseBacktester
from src.data_layer.indicator_storage import MarketIndicatorStorage
from src.persistence.database import StockPriceDB
from src.risk.risk_manager import CrisisDetector
from scripts.verify_30year_stock_universe_backtest import StockUniverse30YearVerifier
from scripts.verify_dual_tree_parity import DualTreeParityVerifier
import src.generate_report as generate_report

from .conftest import (
    PROJECT_ROOT,
    make_30yr_panels,
    make_macro_indicator_df,
    make_multi_stock_panel,
    run_isolated_phase_benchmark,
)


def test_pair_f1_f2_stock_universe_rebalance_cadence_horizon_coupling_and_export(tmp_path: Path) -> None:
    """Pair F1 x F2: Multi-horizon stock-universe export + TAA cadence/vol-budget parity."""
    panel = make_multi_stock_panel(n_days=200, drift_annual=0.25, vol_annual=0.12, seed=41)
    for idx, hw in enumerate(({20: 0.30, 60: 0.40, 120: 0.30}, {20: 0.15, 60: 0.35, 120: 0.50})):
        sub_dir = tmp_path / f"su_{idx}"
        bt = HistoricalStockUniverseBacktester(
            start_date=str(panel.dates[0].date()),
            end_date=str(panel.dates[-1].date()),
            rebalance_freq_days=10,
            strict_pit=True,
        )
        bt._panel = panel
        res = bt.run_backtest(horizon_weights=hw)
        assert int(res.summary["single_stock_cap_breaches"]) == 0
        assert int(res.summary["single_sector_cap_breaches"]) == 0
        assert int(res.summary["adv_cap_breaches"]) == 0
        assert res.total_net_return_pct < res.total_gross_return_pct
        bt.export_artifacts(res, result_dir=sub_dir)
        summary = json.loads((sub_dir / "backtest_30year_stock_universe_summary.json").read_text(encoding="utf-8"))
        assert type(summary["metadata"]["synthetic_rows"]) is int and summary["metadata"]["synthetic_rows"] == 0
        assert pd.read_csv(sub_dir / "backtest_30year_stock_universe_crisis.csv").shape[0] == 5

    panels = make_30yr_panels(n_days=220, seed=42)
    for freq, tvol in ((10, 0.12), (24, 0.16)):
        taa_dir = tmp_path / f"taa_{freq}_{tvol}"
        bt_taa = Historical30YrBacktester(
            start_date=str(panels["SP500"].index[0].date()),
            end_date=str(panels["SP500"].index[-1].date()),
            rebalance_freq_days=freq,
            target_volatility=tvol,
        )
        bt_taa._panels = panels
        bt_taa._prepare_matrices()
        res_taa = bt_taa.run_simulation()
        assert res_taa.total_net_return_pct < res_taa.total_gross_return_pct
        bt_taa.export_artifacts(res_taa, result_dir=str(taa_dir))
        assert (taa_dir / "backtest_30year_summary.json").is_file()


def test_pair_f1_f3_stop_loss_true_drawdown_delisting_redeployment() -> None:
    """Pair F1 x F3: True monotonically decaying post-stop drawdown + delisting + redeployment."""
    panel = make_multi_stock_panel(
        n_days=140,
        drift_annual=0.22,
        vol_annual=0.10,
        delist_symbol_idx=1,
        delist_day_idx=95,
        terminal_loss_pct=-1.0,
        seed=64,
    )
    sym_drop = panel.symbols[0]
    df_drop = panel.price_tensor[sym_drop].copy()
    decay_len = len(df_drop) - 85
    decay_curve = 0.85 ** np.arange(1, decay_len + 1)
    for col in ("close", "open", "high", "low"):
        col_idx = df_drop.columns.get_loc(col)
        df_drop.iloc[85:, col_idx] = df_drop.iloc[85:, col_idx].to_numpy(dtype=float) * decay_curve
    panel.price_tensor[sym_drop] = df_drop

    bt = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        rebalance_freq_days=10,
        stop_loss_pct=0.06,
        strict_pit=True,
    )
    bt._panel = panel
    res = bt.run_backtest()

    bt_nostop = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        rebalance_freq_days=10,
        stop_loss_pct=0.0,
        strict_pit=True,
    )
    bt_nostop._panel = panel
    res_nostop = bt_nostop.run_backtest()

    assert any(r["bar_index"] < 85 and sym_drop in r["holdings"] for r in res.rebalance_records)
    assert res.final_equity > res_nostop.final_equity
    assert res.max_drawdown_pct >= res_nostop.max_drawdown_pct
    assert res.total_friction_bps > 0.0
    assert res.total_net_return_pct < res.total_gross_return_pct
    assert math.isfinite(res.sharpe_ratio)
    last_rebal = res.rebalance_records[-1]
    assert last_rebal["num_holdings"] > 0
    assert panel.symbols[1] not in last_rebal["holdings"]


def test_pair_f3_f4_phase_benchmarks_and_dual_tree_parity_non_interference(tmp_path: Path) -> None:
    """Pair F3 x F4: Isolated phase122/123 benchmarks preserve dual-tree parity and quarantine."""
    run_isolated_phase_benchmark(122, tmp_path)
    run_isolated_phase_benchmark(123, tmp_path)

    verifier = DualTreeParityVerifier(
        src_dir=PROJECT_ROOT / "src",
        target_dir=PROJECT_ROOT / "trading_system" / "src",
        file_pattern="*.py",
        strict_mode=True,
        min_files=388,
    )
    parity = verifier.verify()
    assert parity.status == "PASS"
    assert parity.mismatch_count == 0
    assert parity.identical_files >= 388

    q_html = generate_report.build_30year_benchmark_dashboard_html(
        result_dir=PROJECT_ROOT / "benchmarks" / "30year"
    )
    assert "UNVERIFIED" in q_html


def test_pair_f4_f5_pipeline_oms_allocator_macro_regime_and_lagged_fundamentals(
    isolated_env: Dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pair F4 x F5: Real EnsembleScoringEngine + UPA + ExecutionOMSEngine + PIT lagged fundamentals."""
    import src.run_pipeline as rp

    monkeypatch.chdir(isolated_env["root"])
    monkeypatch.setenv("SKIP_TRAINING", "1")
    monkeypatch.delenv("SKIP_INFERENCE", raising=False)
    monkeypatch.setenv("INFERENCE_TARGET", "KOSPI,SP500")
    monkeypatch.setenv("PRESEED_MODE", "false")
    monkeypatch.setenv("DOWNLOAD_DB_FROM_GITHUB", "false")

    dates = pd.bdate_range("2025-01-02", periods=80)
    rng = np.random.default_rng(77)
    symbols = ["005930", "000660", "AAPL", "MSFT"]
    markets = {"005930": "KOSPI", "000660": "KOSPI", "AAPL": "SP500", "MSFT": "SP500"}
    universe_df = pd.DataFrame(
        [{"symbol": s, "name": s, "market": markets[s], "sector": "Technology", "shares_outstanding": 1e8} for s in symbols]
    )
    prices_dict = {}
    for s in symbols:
        base = 70000.0 if markets[s] == "KOSPI" else 180.0
        closes = base * np.cumprod(1.0 + rng.normal(-0.001, 0.015, size=len(dates)))
        prices_dict[s] = pd.DataFrame(
            {"Open": closes * 0.998, "High": closes * 1.01, "Low": closes * 0.99, "Close": closes, "Volume": np.full(len(dates), 5e6)},
            index=dates,
        )

    # Seed isolated MarketIndicatorStorage with valid past filing + unfiled future filing
    storage = MarketIndicatorStorage(db_path=str(isolated_env["db_path"]))
    with storage._connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO stock_fundamentals "
            "(symbol, date, revenue, operating_income, net_income, eps, shares_outstanding, dividend_per_share, book_value, bps, total_debt, cash_equivalents) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("AAPL", "2024-09-30", 9e10, 2e10, 1.5e10, 1.5, 1e8, 0.0, 5e10, 500.0, 1e10, 1e10),
        )
        conn.execute(
            "INSERT OR REPLACE INTO stock_fundamentals "
            "(symbol, date, revenue, operating_income, net_income, eps, shares_outstanding, dividend_per_share, book_value, bps, total_debt, cash_equivalents) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("MSFT", "2099-12-31", 9e12, 3e12, 2e12, 50.0, 1e8, 0.0, 8e12, 80000.0, 0.0, 1e12),
        )
        conn.commit()
    lagged_df = rp._prepare_lagged_fundamentals_df(storage, symbols, str(dates[-1].date()))
    assert set(lagged_df["symbol"]) == {"AAPL"}
    storage.close()

    ind_bear = make_macro_indicator_df(n_days=len(dates), bear_tail=True, vix_tail=32.0)
    ind_bear.index = dates
    ind_bear["usdkrw"] = 1410.0
    ind_bear["kr10y"] = 3.4
    ind_bear["wti"] = 72.0
    ind_bear["gold"] = 2350.0
    ind_bear["sp500"] = np.linspace(5000.0, 4600.0, len(dates))
    ind_bear["kospi"] = np.linspace(2600.0, 2400.0, len(dates))

    reg_df = pd.DataFrame(
        {"symbol": symbols, "market": [markets[s] for s in symbols], 1: [0.002] * 4, 5: [0.01] * 4, 10: [0.02] * 4, 20: [0.04, 0.03, 0.05, 0.02], 60: [0.07] * 4, 120: [0.10] * 4}
    )
    surge_df = pd.DataFrame({"symbol": symbols, "surge_1d": [0.1] * 4, "surge_3d": [0.2] * 4, "surge_5d": [0.3] * 4, "surge_20d": [0.4] * 4})
    ll_df = pd.DataFrame({"symbol": symbols, "lead_lag_score": [0.6, 0.55, 0.7, 0.5], "ll_score": [0.6, 0.55, 0.7, 0.5]})

    _orig_load = CrisisDetector.load_state
    _orig_save = CrisisDetector.save_state
    crisis_path = str(isolated_env["crisis_state_path"])

    with (
        patch.object(CrisisDetector, "load_state", lambda self, file_path=None: _orig_load(self, crisis_path)),
        patch.object(CrisisDetector, "save_state", lambda self, file_path=None: _orig_save(self, crisis_path)),
        patch.object(rp.GlobalMarketClient, "get_summary", return_value={"vix": 32.0, "usdkrw": 1410.0}),
        patch.object(rp.MarketIndicatorStorage, "get_universe", return_value=universe_df),
        patch.object(rp, "fetch_indicator_history", return_value=ind_bear),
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
        patch("src.generate_report.main", return_value=None),
    ):
        res_df, _ = rp.execute_prediction_pipeline()

    assert not res_df.empty
    cov_report = (isolated_env["output_result_dir"] / "strategy_data_coverage_report.txt").read_text(encoding="utf-8")
    assert "Strategy Data Coverage" in cov_report
    alloc_report = (isolated_env["output_result_dir"] / "portfolio_allocation.txt").read_text(encoding="utf-8")
    assert len(alloc_report.strip()) > 0
    assert isolated_env["trade_logs_db_path"].is_file()


def test_pair_f4_f5_outcome_backfill_and_macro_stock_integrity_offline(
    isolated_env: Dict[str, Path],
    tmp_path: Path,
) -> None:
    """Pair F4 x F5: Causal outcome backfill + offline macro_stock_integrity CLI."""
    storage = MarketIndicatorStorage(db_path=str(isolated_env["db_path"]))
    price_db = StockPriceDB(db_path=str(isolated_env["stock_price_db_path"]))
    try:
        dates = pd.bdate_range("2025-02-03", periods=40)
        closes = np.linspace(50.0, 70.0, len(dates))
        opens = closes * 0.995
        px_df = pd.DataFrame(
            {"Open": opens, "High": closes * 1.01, "Low": opens * 0.99, "Close": closes, "Volume": np.full(len(dates), 2e5)},
            index=dates,
        )
        price_db.update_prices_batch({"MSFT": px_df}, bypass_validation=True)
        pred_date = str(dates[2].date())
        storage.save_ensemble_predictions(pd.DataFrame([{"symbol": "MSFT", "reg_score": 0.75, "ensemble_score": 0.75}]), date_str=pred_date)
        assert storage.update_ensemble_outcomes(prices_getter=price_db.get_prices, horizon=20, min_date=pred_date) >= 1
    finally:
        price_db.close()
        storage.close()

    macro_out = tmp_path / "macro_integrity_out"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "verify_macro_stock_integrity.py"),
            "--offline",
            "--sample-size",
            "2",
            "--output-dir",
            str(macro_out),
        ],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"verify_macro_stock_integrity failed:\n{proc.stdout}\n{proc.stderr}"
    report = json.loads((macro_out / "verification_report.json").read_text(encoding="utf-8"))
    assert report["overall_status"] in ("PASS", "WARN")
    assert type(report["synthetic_rows"]) is int and report["synthetic_rows"] == 0


def test_pair_f1_f4_f5_strict_pit_export_to_dashboard_and_verifier(tmp_path: Path) -> None:
    """Pair F1 x F4 x F5: Strict-PIT backtest export -> StockUniverse30YearVerifier structural + Dashboard HTML."""
    panel = make_multi_stock_panel(n_days=220, drift_annual=0.25, vol_annual=0.11, seed=85)
    bt = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        rebalance_freq_days=10,
        strict_pit=True,
    )
    bt._panel = panel
    res = bt.run_backtest()
    bt.export_artifacts(res, result_dir=tmp_path)

    sum_path = tmp_path / "backtest_30year_stock_universe_summary.json"
    payload = json.loads(sum_path.read_text(encoding="utf-8"))
    payload["metadata"]["official_benchmark"] = "stock_universe"
    payload["metadata"]["verification_status"] = "PASSED"
    (tmp_path / "stock_universe_summary.json").write_text(json.dumps(payload), encoding="utf-8")

    # Partial universe (20/106) must be rejected by Dashboard HTML as UNVERIFIED
    html_partial = generate_report.build_30year_benchmark_dashboard_html(result_dir=tmp_path)
    assert "UNVERIFIED" in html_partial

    verifier = StockUniverse30YearVerifier(result_dir=tmp_path, strict=True)
    verifier.verify_file_existence()
    summary_data, _, _, _ = verifier.verify_schema_integrity()
    verifier.verify_portfolio_constraints(summary_data)
    verifier.verify_causality_and_bias_guards(summary_data)
    failed_ids = {c.check_id for c in verifier.checks if not c.passed}
    assert failed_ids == {"GUARD-UNIVERSE-COVERAGE"}, f"Unexpected failures: {failed_ids}"

    # Full 106/106 unscaled artifact renders VERIFIED dashboard HTML
    full_dir = tmp_path / "full_dashboard"
    full_dir.mkdir(parents=True, exist_ok=True)
    full_src = (
        PROJECT_ROOT
        / "benchmarks"
        / "comparison"
        / "stock_universe_after_m3"
        / "backtest_30year_stock_universe_summary.json"
    )
    full_payload = json.loads(full_src.read_text(encoding="utf-8"))
    full_payload["metadata"]["official_benchmark"] = "stock_universe"
    full_payload["metadata"]["verification_status"] = "PASSED"
    full_payload["metadata"].setdefault("return_multiplier", 1.0)
    (full_dir / "stock_universe_summary.json").write_text(json.dumps(full_payload), encoding="utf-8")

    html_full = generate_report.build_30year_benchmark_dashboard_html(result_dir=full_dir)
    assert "UNVERIFIED" not in html_full
    assert f"{full_payload['portfolio_overall']['cagr_pct']:.2f}" in html_full
