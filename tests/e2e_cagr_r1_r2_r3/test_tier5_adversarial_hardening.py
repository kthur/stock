"""Tier 5: White-Box Adversarial Hardening E2E Tests (T5-1..T5-19)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

import generate_report
from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.ai.meta_ensemble_learner import MetaEnsembleLearner, STRATEGY_SCORE_COLS
from src.ai.prediction_model import OnDevicePredictionModel
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_30yr_pipeline import CaseInsensitiveDict, HistoricalDataPipeline
from src.data_layer.indicator_storage import MarketIndicatorStorage
from src.execution.oms_engine import ExecutionOMSEngine
from src.risk.position_sizing import PortfolioAllocator
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator

from .conftest import PROJECT_ROOT, make_macro_indicator_df


# ==============================================================================
# T5-1 & T5-2: Quarantine Provenance Guards & Substring Badge Trap
# ==============================================================================


def _make_valid_unscaled_summary(cagr_pct: float = 12.34) -> Dict[str, Any]:
    return {
        "metadata": {
            "official_benchmark": "stock_universe",
            "verification_status": "PASSED",
            "return_multiplier": 1.0,
            "return_provenance": "unscaled",
            "synthetic_rows": 0,
            "universe_symbols": 106,
            "registry_symbols": 106,
            "quarantined": False,
        },
        "portfolio_overall": {
            "cagr_pct": cagr_pct,
            "total_net_return_pct": 3342.85,
            "max_drawdown_pct": -12.81,
        },
    }


def test_t5_01_generate_report_rejects_archived_provenance_and_quarantine_across_all_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T5-1: build_30year_benchmark_dashboard_html must reject archived provenance or quarantine on any nested dict."""
    monkeypatch.setattr(generate_report, "OFFICIAL_30YEAR_BENCHMARK_PATH", tmp_path / "nonexistent.json")
    summary_file = tmp_path / "stock_universe_summary.json"

    cases = [
        ("payload_provenance", 99.99, lambda d: d.update(return_provenance="archived_post_hoc_annual_scaling")),
        (
            "overall_provenance_mixed_case",
            88.88,
            lambda d: d["portfolio_overall"].update(return_provenance="Archived_Post_Hoc_Annual_Scaling"),
        ),
        ("meta_quarantined_flag", 77.77, lambda d: d["metadata"].update(quarantined=True)),
        ("payload_quarantined_flag", 76.54, lambda d: d.update(quarantined=True)),
        ("meta_status_quarantined", 66.66, lambda d: d["metadata"].update(status="QUARANTINED")),
        ("payload_status_quarantined", 65.43, lambda d: d.update(status="quarantined")),
        ("overall_quarantined_flag", 64.32, lambda d: d["portfolio_overall"].update(quarantined=True)),
        ("overall_status_quarantined", 63.21, lambda d: d["portfolio_overall"].update(status="QUARANTINED")),
    ]
    for label, cagr_val, mutator in cases:
        payload = _make_valid_unscaled_summary(cagr_pct=cagr_val)
        mutator(payload)
        summary_file.write_text(json.dumps(payload), encoding="utf-8")
        html = generate_report.build_30year_benchmark_dashboard_html(tmp_path)
        assert "UNVERIFIED" in html, f"{label} unexpectedly bypassed quarantine"
        assert f"Net CAGR: {cagr_val:.2f}%" not in html, f"{label} leaked forged CAGR"
        assert f"{cagr_val:.2f}%" not in html, f"{label} leaked numeric CAGR"

    # Positive control: cleanly unscaled summary renders VERIFIED without UNVERIFIED
    control = _make_valid_unscaled_summary(cagr_pct=12.34)
    summary_file.write_text(json.dumps(control), encoding="utf-8")
    html_ok = generate_report.build_30year_benchmark_dashboard_html(tmp_path)
    assert "VERIFIED" in html_ok
    assert "UNVERIFIED" not in html_ok
    assert "Net CAGR: 12.34%" in html_ok


def test_t5_02_verified_badge_never_matches_unverified_substring(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T5-2: Enforce explicit non-UNVERIFIED guard since 'VERIFIED' is a substring of 'UNVERIFIED'."""
    assert "VERIFIED" in "UNVERIFIED"
    archived_dir = PROJECT_ROOT / "benchmarks" / "30year"
    archived_html = generate_report.build_30year_benchmark_dashboard_html(archived_dir)
    assert "UNVERIFIED" in archived_html
    assert "104.49%" not in archived_html

    # Clean unscaled fixture with legacy missing-horizons must pass strict VERIFIED & not-UNVERIFIED check
    monkeypatch.setattr(generate_report, "OFFICIAL_30YEAR_BENCHMARK_PATH", tmp_path / "nonexistent.json")
    clean_legacy = _make_valid_unscaled_summary(cagr_pct=12.34)
    (tmp_path / "stock_universe_summary.json").write_text(json.dumps(clean_legacy), encoding="utf-8")
    html_clean = generate_report.build_30year_benchmark_dashboard_html(tmp_path)
    assert "VERIFIED" in html_clean
    assert "UNVERIFIED" not in html_clean
    assert "Net CAGR: 12.34%" in html_clean

    # Verify the schema consumer test file enforces `"UNVERIFIED" not in html`
    schema_test_src = (PROJECT_ROOT / "tests" / "test_adversarial_schema_consumers_m1_2.py").read_text(encoding="utf-8")
    assert 'assert "UNVERIFIED" not in html' in schema_test_src


# ==============================================================================
# T5-3: Position Sizing Unit Consistency & Empty-Return Attrs
# ==============================================================================


def test_t5_03_position_sizing_unit_propagation_empty_and_bare_pct_consistency() -> None:
    """T5-3: PortfolioAllocator propagates predicted_return_unit on empty paths and normalizes bare >1.0 pct consistently."""
    pa = PortfolioAllocator(kelly_fraction=0.05, max_single_position=0.50)
    dates = pd.bdate_range("2025-01-02", periods=40)
    prices = {
        sym: pd.DataFrame(
            {"Close": np.linspace(100.0, 120.0, len(dates)), "Volume": np.full(len(dates), 100_000_000.0)},
            index=dates,
        )
        for sym in ("AAPL", "MSFT")
    }

    # Empty path 1: no numeric horizons
    no_num_df = pd.DataFrame({"symbol": ["AAPL"], "reg_score": [0.5]})
    out_empty1 = pa.allocate(no_num_df, prices)
    assert out_empty1.empty
    assert out_empty1.attrs.get("predicted_return_unit") == "decimal"

    no_num_pct = pd.DataFrame({"symbol": ["AAPL"], "reg_score": [0.5]})
    no_num_pct.attrs["expected_return_unit"] = "pct"
    out_empty1_pct = pa.allocate(no_num_pct, prices)
    assert out_empty1_pct.empty
    assert out_empty1_pct.attrs.get("predicted_return_unit") == "pct"

    # Empty path 2: all negative expected returns -> empty records
    neg_dec_df = pd.DataFrame({"symbol": ["AAPL", "MSFT"], 20: [-0.15, -0.05]})
    out_empty_dec = pa.allocate(neg_dec_df, prices)
    assert out_empty_dec.empty
    assert out_empty_dec.attrs.get("predicted_return_unit") == "decimal"

    neg_pct_df = pd.DataFrame({"symbol": ["AAPL", "MSFT"], 20: [-1.5, -0.5]})
    out_empty2 = pa.allocate(neg_pct_df, prices)
    assert out_empty2.empty
    assert out_empty2.attrs.get("predicted_return_unit") == "pct"

    # Bare single-horizon [5.0, 1.5] vs explicit attrs="pct" (horizon 20 -> is_net=True)
    df_bare_20 = pd.DataFrame({"symbol": ["AAPL", "MSFT"], 20: [5.0, 1.5]})
    df_pct_20 = pd.DataFrame({"symbol": ["AAPL", "MSFT"], 20: [5.0, 1.5]})
    df_pct_20.attrs["expected_return_unit"] = "pct"

    res_bare_20 = pa.allocate(df_bare_20, prices)
    res_pct_20 = pa.allocate(df_pct_20, prices)
    assert res_bare_20.attrs.get("predicted_return_unit") == "pct"
    assert res_pct_20.attrs.get("predicted_return_unit") == "pct"
    assert np.allclose(res_bare_20["raw_score"].to_numpy(), res_pct_20["raw_score"].to_numpy(), rtol=1e-9, atol=1e-9)
    assert np.allclose(res_bare_20["weight"].to_numpy(), res_pct_20["weight"].to_numpy(), rtol=1e-9, atol=1e-9)
    assert float(res_bare_20["raw_score"].max()) < 20.0  # ~9.45, not ~944.91

    # Non-20 single horizon (is_net=False cost deduction path): bare [5.0, 1.5] vs explicit attrs="pct"
    pa_10 = PortfolioAllocator(kelly_fraction=0.05, max_single_position=0.50, target_horizon=10)
    df_bare_10 = pd.DataFrame({"symbol": ["AAPL", "MSFT"], 10: [5.0, 1.5]})
    df_pct_10 = pd.DataFrame({"symbol": ["AAPL", "MSFT"], 10: [5.0, 1.5]})
    df_pct_10.attrs["expected_return_unit"] = "pct"

    res_bare_10 = pa_10.allocate(df_bare_10, prices)
    res_pct_10 = pa_10.allocate(df_pct_10, prices)
    assert res_bare_10.attrs.get("predicted_return_unit") == "pct"
    assert np.allclose(res_bare_10["net_return"].to_numpy(), res_pct_10["net_return"].to_numpy(), rtol=1e-9, atol=1e-9)
    assert np.allclose(res_bare_10["raw_score"].to_numpy(), res_pct_10["raw_score"].to_numpy(), rtol=1e-9, atol=1e-9)


# ==============================================================================
# T5-4: 30Y Backtester Leading-NaN & Bar-0 Counterfactual Invariance
# ==============================================================================


def test_t5_04_30yr_backtester_leading_nan_no_t1_lookahead_and_bar0_safety() -> None:
    """T5-4: Unstarted market bars remain NaN (never backfilled from t>=1), and Bar-0/Bar-1 indicators are invariant to t=1 closes."""
    dates_sp = pd.bdate_range("1996-01-02", periods=45)
    dates_kr = pd.bdate_range("1996-01-03", periods=44)
    t0 = dates_sp[0]
    t1 = dates_sp[1]

    def _build_panels(kospi_t1_close: float) -> CaseInsensitiveDict:
        panels = CaseInsensitiveDict()
        for m in ("SP500", "NASDAQ", "RUSSELL2000"):
            c = np.linspace(100.0, 120.0, len(dates_sp))
            panels[m] = pd.DataFrame(
                {"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6, "vix": 18.0},
                index=dates_sp,
            )
        for m in ("KOSPI", "KOSDAQ"):
            c = np.linspace(kospi_t1_close, kospi_t1_close * 1.15, len(dates_kr))
            panels[m] = pd.DataFrame(
                {"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6},
                index=dates_kr,
            )
        return panels

    bt_a = Historical30YrBacktester(start_date="1996-01-02", end_date=str(dates_sp[-1].date()))
    bt_a._panels = _build_panels(500.0)
    bt_a._prepare_matrices()

    bt_b = Historical30YrBacktester(start_date="1996-01-02", end_date=str(dates_sp[-1].date()))
    bt_b._panels = _build_panels(999.0)
    bt_b._prepare_matrices()

    assert bt_a._price_matrix is not None and bt_a._return_matrix is not None
    assert bt_b._price_matrix is not None and bt_b._return_matrix is not None

    # Leading unstarted bar t0 must remain NaN for KOSPI and KOSDAQ (never seeded from t1 close)
    assert pd.isna(bt_a._price_matrix.loc[t0, "KOSPI"])
    assert pd.isna(bt_a._price_matrix.loc[t0, "KOSDAQ"])
    assert pd.isna(bt_b._price_matrix.loc[t0, "KOSPI"])
    assert pd.isna(bt_b._price_matrix.loc[t0, "KOSDAQ"])

    # Daily return on unstarted t0 and first-bar t1 must be 0.0
    assert float(bt_a._return_matrix.loc[t0, "KOSPI"]) == 0.0
    assert float(bt_a._return_matrix.loc[t1, "KOSPI"]) == 0.0

    # At t1 (using data strictly < t1, i.e., t0), all indicator & allocation paths must be NaN-safe and invariant to t1 KOSPI close
    trends_a = bt_a.compute_sma_200_trend(t1)
    trends_b = bt_b.compute_sma_200_trend(t1)
    assert trends_a["KOSPI"] is False and trends_a["KOSDAQ"] is False
    assert trends_a == trends_b

    mom_a = bt_a.compute_12m1m_momentum(t1)
    mom_b = bt_b.compute_12m1m_momentum(t1)
    assert mom_a["KOSPI"] == 0.0 and mom_a == mom_b

    reg_a, crisis_a, _ = bt_a.classify_2d_regime(t1)
    reg_b, crisis_b, _ = bt_b.classify_2d_regime(t1)
    assert (reg_a, crisis_a) == (reg_b, crisis_b)

    alpha_a = bt_a.compute_multi_factor_alpha(t1, reg_a)
    alpha_b = bt_b.compute_multi_factor_alpha(t1, reg_b)
    assert alpha_a == alpha_b

    _, exec_a, _, _ = bt_a.allocate_portfolio(t1, reg_a, crisis_a, {m: 0.0 for m in bt_a.TARGET_MARKETS}, alpha_a)
    _, exec_b, _, _ = bt_b.allocate_portfolio(t1, reg_b, crisis_b, {m: 0.0 for m in bt_b.TARGET_MARKETS}, alpha_b)
    assert exec_a == exec_b

    sim_a = bt_a.run_simulation()
    sim_b = bt_b.run_simulation()
    assert float(sim_a.equity_curve.loc[t0]) == pytest.approx(float(sim_b.equity_curve.loc[t0]), rel=1e-12)
    assert float(sim_a.equity_curve.loc[t1]) == pytest.approx(float(sim_b.equity_curve.loc[t1]), rel=1e-12)


# ==============================================================================
# T5-5: 30Y Pipeline Parquet Cache Provenance Persistence
# ==============================================================================


def test_t5_05_30yr_pipeline_parquet_cache_preserves_synthetic_rows_provenance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T5-5: Parquet cache reloads under HISTORICAL_OFFLINE=1 must preserve synthetic_rows provenance via sidecar."""
    monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
    cache_dir = tmp_path / "cache_30yr"
    cache_dir.mkdir()

    pipe1 = HistoricalDataPipeline(cache_dir=str(cache_dir), auto_download=False, use_cache=True)
    panels1 = pipe1.load_30year_panel(start_date="2020-01-01", end_date="2020-03-31")
    syn1 = pipe1.get_synthetic_row_count()
    assert len(panels1) == 5
    assert syn1 > 0
    assert (cache_dir / "cache_provenance.json").is_file()

    # Fresh pipeline instance loading from cached parquets (force_refresh=False)
    pipe2 = HistoricalDataPipeline(cache_dir=str(cache_dir), auto_download=False, use_cache=True)
    panels2 = pipe2.load_30year_panel(start_date="2020-01-01", end_date="2020-03-31", force_refresh=False)
    assert len(panels2) == 5
    assert pipe2.get_synthetic_row_count() == syn1

    # Macro cache reload also preserves macro synthetic_rows
    pipe3 = HistoricalDataPipeline(cache_dir=str(cache_dir), auto_download=False, use_cache=True)
    macro_df = pipe3.load_macro_series(start_date="2020-01-01", end_date="2020-03-31", force_refresh=False)
    assert not macro_df.empty
    assert pipe3.get_synthetic_row_count() > 0


# ==============================================================================
# T5-6: Quarantine & Result Status Synchronization Invariants
# ==============================================================================


def test_t5_06_quarantine_and_result_status_sync_invariants() -> None:
    """T5-6: benchmarks/30year/ remains QUARANTINED and trading_system/result/status.json never claims VERIFIED for it."""
    b_status = json.loads((PROJECT_ROOT / "benchmarks" / "30year" / "status.json").read_text(encoding="utf-8"))
    b_summary = json.loads((PROJECT_ROOT / "benchmarks" / "30year" / "stock_universe_summary.json").read_text(encoding="utf-8"))
    assert b_status.get("status") == "QUARANTINED"
    assert b_status.get("verified") is False
    assert b_status.get("quarantined") is True
    assert b_status.get("official_benchmark") is None
    assert b_status.get("return_provenance") == "archived_post_hoc_annual_scaling"
    assert b_summary["metadata"].get("verification_status") == "QUARANTINED"
    assert b_summary["metadata"].get("return_provenance") == "archived_post_hoc_annual_scaling"

    for rel_path in (
        PROJECT_ROOT / "trading_system" / "result" / "status.json",
        PROJECT_ROOT / "trading_system" / "result" / "30year" / "status.json",
    ):
        assert rel_path.is_file(), f"Missing status file: {rel_path}"
        r_status = json.loads(rel_path.read_text(encoding="utf-8"))
        assert r_status.get("status") == "QUARANTINED"
        assert r_status.get("verified") is False
        assert r_status.get("quarantined") is True
        assert r_status.get("return_provenance") == "archived_post_hoc_annual_scaling"

    for html_path in (
        PROJECT_ROOT / "gh-pages" / "index.html",
        PROJECT_ROOT / "trading_system" / "gh-pages" / "index.html",
    ):
        assert html_path.is_file(), f"Missing dashboard HTML file: {html_path}"
        html_text = html_path.read_text(encoding="utf-8")
        assert "30-Year Quantitative Benchmark" in html_text, f"Missing benchmark section in {html_path}"
        assert "UNVERIFIED" in html_text, f"Missing UNVERIFIED quarantine badge in {html_path}"
        assert "공식 30년 벤치마크 재구축 중 (Unverified)" in html_text, (
            f"Missing quarantine banner text in {html_path}"
        )
        assert "VERIFIED" not in html_text.replace("UNVERIFIED", ""), (
            f"Unexpected VERIFIED badge in {html_path}"
        )
        assert "104.49" not in html_text, f"Quarantined 104.49% figure leaked into {html_path}"
        assert "7,292,455,121" not in html_text, f"Quarantined multiplier leaked into {html_path}"


# ==============================================================================
# T5-7: OMS Per-Prediction Return Scale Isolation (No Batch Bleed)
# ==============================================================================


def test_t5_07_oms_per_item_return_scale_no_batch_bleed(tmp_path: Path) -> None:
    """T5-7: A pct-unit sibling in the same batch must never cause a bare decimal item's expected_return to be divided by 100."""
    oms = ExecutionOMSEngine(db_path=str(tmp_path / "oms_t5_7.db"))
    p_alone = [
        {"symbol": "005930.KS", "market": "KOSPI", "close_price": 70_000.0, "expected_return": 0.05},
    ]
    p_mixed = [
        {"symbol": "005930.KS", "market": "KOSPI", "close_price": 70_000.0, "expected_return": 0.05},
        {
            "symbol": "000660.KS",
            "market": "KOSPI",
            "close_price": 150_000.0,
            "expected_return": 5.0,
            "expected_return_unit": "pct",
        },
    ]
    orders_alone = oms.generate_order_plan(p_alone, {"005930.KS": 0.50})
    orders_mixed = oms.generate_order_plan(p_mixed, {"005930.KS": 0.25, "000660.KS": 0.25})
    assert [o["symbol"] for o in orders_alone] == ["005930.KS"]
    assert set(o["symbol"] for o in orders_mixed) == {"005930.KS", "000660.KS"}

    # Also exercise Leland Alpha Hurdle path (rebalance with trade_delta < 0.10) in mixed batch
    p_rebal_mixed = [
        {
            "symbol": "005930.KS",
            "market": "KOSPI",
            "close_price": 70_000.0,
            "expected_return": 0.05,
            "predicted_return": 0.05,
            "volatility_20d": 0.02,
        },
        {
            "symbol": "000660.KS",
            "market": "KOSPI",
            "close_price": 150_000.0,
            "expected_return": 5.0,
            "predicted_return": 5.0,
            "expected_return_unit": "pct",
            "volatility_20d": 0.02,
        },
    ]
    rebal_orders = oms.generate_order_plan(
        p_rebal_mixed,
        {"005930.KS": 0.23, "000660.KS": 0.23},
        current_holdings={"005930.KS": 0.15, "000660.KS": 0.15},
        use_leland_buffer=True,
    )
    assert set(o["symbol"] for o in rebal_orders) == {"005930.KS", "000660.KS"}


# ==============================================================================
# T5-8: EnsembleScorer Sub-2% Unit Attr & Dual US/KR Regime Propagation
# ==============================================================================


def test_t5_08_ensemble_scorer_sub2pct_unit_attr_and_dual_regime_weights() -> None:
    """T5-8: Explicit expected_return_unit='pct' must scale sub-2% returns, and us_regime/kr_regime must not collapse when regime=None."""
    engine = EnsembleScoringEngine(config=None)

    # (a) Sub-2% pct vs equivalent decimal across both N=3 (single-horizon fallback) and N=6 (multi-horizon blend)
    for syms, vals_pct in [
        (["A", "B", "C"], [0.5, 1.0, 1.8]),
        (["A", "B", "C", "D", "E", "F"], [0.3, 0.6, 0.9, 1.2, 1.5, 1.9]),
    ]:
        df_pct = pd.DataFrame({"symbol": syms, "expected_return_20d": vals_pct})
        df_pct.attrs["expected_return_unit"] = "pct"
        df_dec = pd.DataFrame({"symbol": syms, "expected_return_20d": [v / 100.0 for v in vals_pct]})
        df_dec.attrs["expected_return_unit"] = "decimal"

        norm_pct = engine._normalize_return_column_to_fraction(
            df_pct["expected_return_20d"], horizon=20, df=df_pct
        )
        norm_dec = engine._normalize_return_column_to_fraction(
            df_dec["expected_return_20d"], horizon=20, df=df_dec
        )
        assert np.allclose(norm_pct.to_numpy(), norm_dec.to_numpy(), atol=1e-12)

        res_pct = EnsembleScoringEngine(config=None).calculate_ensemble_score(reg_df=df_pct, regime="BULL_LOW_VOL")
        res_dec = EnsembleScoringEngine(config=None).calculate_ensemble_score(reg_df=df_dec, regime="BULL_LOW_VOL")
        res_pct_sorted = res_pct.sort_values("symbol").reset_index(drop=True)
        res_dec_sorted = res_dec.sort_values("symbol").reset_index(drop=True)
        assert np.allclose(res_pct_sorted["reg_score"].to_numpy(), res_dec_sorted["reg_score"].to_numpy(), atol=1e-9)
        assert np.allclose(res_pct_sorted["ensemble_score"].to_numpy(), res_dec_sorted["ensemble_score"].to_numpy(), atol=1e-9)

    # (b) len >= 5 with regime=None and distinct us_regime / kr_regime must produce distinct ensemble scores
    mixed_df = pd.DataFrame(
        {
            "symbol": ["AAPL", "MSFT", "GOOG", "005930", "000660", "035420"],
            "market": ["SP500", "SP500", "SP500", "KOSPI", "KOSPI", "KOSPI"],
            "reg_score": [0.92, 0.70, 0.25, 0.88, 0.52, 0.18],
            "short_term_reversal_score": [0.12, 0.45, 0.88, 0.15, 0.62, 0.90],
            "vol_target_score": [0.18, 0.55, 0.85, 0.10, 0.68, 0.92],
            "mq_score": [0.89, 0.64, 0.20, 0.84, 0.48, 0.15],
        }
    )
    out_crisis = engine.calculate_ensemble_score(
        scores_df=mixed_df.copy(), regime=None, us_regime="CRISIS", kr_regime="CRISIS"
    ).sort_values("symbol").reset_index(drop=True)
    out_bull = engine.calculate_ensemble_score(
        scores_df=mixed_df.copy(), regime=None, us_regime="BULL_HIGH_VOL", kr_regime="BULL_HIGH_VOL"
    ).sort_values("symbol").reset_index(drop=True)
    max_diff_sym = float(np.max(np.abs(out_crisis["ensemble_score"].to_numpy() - out_bull["ensemble_score"].to_numpy())))
    assert max_diff_sym > 1e-4

    # Asymmetric dual-market check: flipping US-only regime changes US scores while KR-only regime keeps US base intact
    out_us_crisis_kr_bull = engine.calculate_ensemble_score(
        scores_df=mixed_df.copy(), regime=None, us_regime="CRISIS", kr_regime="BULL_LOW_VOL"
    ).sort_values("symbol").reset_index(drop=True)
    out_us_bull_kr_crisis = engine.calculate_ensemble_score(
        scores_df=mixed_df.copy(), regime=None, us_regime="BULL_LOW_VOL", kr_regime="CRISIS"
    ).sort_values("symbol").reset_index(drop=True)
    max_diff_asym = float(
        np.max(np.abs(out_us_crisis_kr_bull["ensemble_score"].to_numpy() - out_us_bull_kr_crisis["ensemble_score"].to_numpy()))
    )
    assert max_diff_asym > 1e-4


# ==============================================================================
# T5-9: MetaEnsembleLearner LightGBM Sidecar Persistence Round-Trip
# ==============================================================================


@pytest.mark.parametrize("learner_type", ["lgbm", "blended"])
def test_t5_09_meta_ensemble_learner_persists_lgbm_and_blended_roundtrip(
    tmp_path: Path,
    learner_type: str,
) -> None:
    """T5-9: save_model()/load_model() must persist and restore learner_type and _lgbm_model identically."""
    rng = np.random.default_rng(7)
    n = 120
    train_df = pd.DataFrame({col: rng.uniform(0.1, 0.9, n) for col in STRATEGY_SCORE_COLS})
    # Introduce sparse NaNs to exercise native LightGBM NaN splits
    train_df.loc[::5, "mq_score"] = np.nan
    train_df["date"] = np.repeat(pd.bdate_range("2024-01-02", periods=12), 10)
    y = (
        0.06 * train_df["reg_score"].fillna(0.5)
        - 0.04 * train_df["surge_score"].fillna(0.5)
        + 0.03 * np.sin(train_df["vcp_ml_score"].fillna(0.5) * np.pi)
        + rng.normal(0.0, 0.005, n)
    ).to_numpy(dtype=np.float64)

    model_dir = tmp_path / f"meta_{learner_type}"
    model_dir.mkdir()
    mel = MetaEnsembleLearner(model_dir=model_dir, learner_type=learner_type)
    mel.fit(train_df, y)
    assert mel.is_fitted
    assert mel._lgbm_model is not None

    sample = train_df.iloc[:15].copy()
    pred_before = mel.predict(sample)
    bps_before = mel.predict_excess_return_bps(sample)

    # Fresh instance initialized with default 'ridge' must still restore saved learner_type & _lgbm_model
    mel_reloaded = MetaEnsembleLearner(model_dir=model_dir, learner_type="ridge")
    assert mel_reloaded.is_fitted
    assert mel_reloaded.learner_type == learner_type
    assert mel_reloaded._lgbm_model is not None

    pred_after = mel_reloaded.predict(sample)
    bps_after = mel_reloaded.predict_excess_return_bps(sample)
    assert np.allclose(pred_before, pred_after, atol=1e-12, rtol=1e-12)
    assert np.allclose(bps_before, bps_after, atol=1e-12, rtol=1e-12)


# ==============================================================================
# T5-10: PredictionModel Mixed Missing-Fundamental NaN Preservation
# ==============================================================================


def test_t5_10_prediction_model_preserves_nan_fundamentals_on_mixed_zero_rows() -> None:
    """T5-10: Rows with missing/zero revenue in a mixed frame without pre-existing has_fundamental must keep NaN fundamentals."""
    model = OnDevicePredictionModel()
    dates = pd.bdate_range("2025-01-02", periods=75)
    df = pd.DataFrame(
        {
            "Open": np.linspace(100.0, 120.0, 75),
            "High": np.linspace(101.0, 121.0, 75),
            "Low": np.linspace(99.0, 119.0, 75),
            "Close": np.linspace(100.0, 120.0, 75),
            "Volume": np.full(75, 1_000_000.0),
            "revenue": [1_000_000_000.0] * 73 + [0.0, np.nan],
            "operating_income": [200_000_000.0] * 73 + [np.nan, np.nan],
            "net_income": [150_000_000.0] * 73 + [np.nan, np.nan],
            "eps": [5.0] * 73 + [np.nan, np.nan],
            "market": "SP500",
        },
        index=dates,
    )
    assert "has_fundamental" not in df.columns

    feats = model._create_features(df, is_krx_symbol=False)
    assert not feats.empty
    assert float(feats.iloc[-3]["has_fundamental"]) == 1.0
    assert float(feats.iloc[-3]["operating_margin"]) == pytest.approx(0.20, rel=1e-6)

    missing_tail = feats.iloc[-2:]
    assert (missing_tail["has_fundamental"] == 0.0).all()
    fund_check_cols = [
        "operating_margin",
        "net_profit_margin",
        "eps_yield",
        "revenue_to_market_cap",
        "operating_income",
        "net_income",
        "eps",
    ]
    for col in fund_check_cols:
        assert col in missing_tail.columns
        assert missing_tail[col].isna().all(), f"Expected NaN for {col} on has_fundamental==0.0 rows"


# ==============================================================================
# T5-11: IndicatorStorage Duplicate Timestamp Deduplication
# ==============================================================================


def test_t5_11_update_ensemble_outcomes_handles_duplicate_timestamps(tmp_path: Path) -> None:
    """T5-11: Duplicate timestamps in price history must be deduplicated (keep='last') without ValueError."""
    storage = MarketIndicatorStorage(db_path=str(tmp_path / "ind_t5_11.db"))
    try:
        ens_df = pd.DataFrame(
            [{"symbol": "AAPL", "ensemble_score": 0.80, "rank": 1, "regime": "BULL_LOW_VOL", "model_version": "v1"}]
        )
        storage.save_ensemble_predictions(ens_df, date_str="2025-01-02")

        dup_dates = pd.to_datetime(["2025-01-02", "2025-01-03", "2025-01-03", "2025-01-06", "2025-01-07"])
        px_dup = pd.DataFrame(
            {
                "Open": [100.0, 101.0, 102.0, 103.0, 104.0],
                "Close": [100.0, 102.0, 103.0, 104.0, 105.0],
            },
            index=dup_dates,
        )

        updated = storage.update_ensemble_outcomes(
            lambda sym, start_date=None: px_dup,
            horizon=1,
            min_date="2025-01-01",
        )
        assert updated >= 1
        with storage._connect() as conn:
            row = conn.execute(
                "SELECT outcome_return, actual_return_1d FROM ensemble_prediction_history WHERE symbol = ?",
                ("AAPL",),
            ).fetchone()
        assert row is not None
        assert np.isfinite(float(row[0]))
        # keep='last' at 2025-01-03 yields Open=102.0, Close=103.0 -> 103/102 - 1
        assert float(row[1]) == pytest.approx(103.0 / 102.0 - 1.0, rel=1e-9)
    finally:
        storage.close()


# ==============================================================================
# T5-12: EnsembleScorer Per-Market Regime Isolation & regime=None Scaling
# ==============================================================================


def test_t5_12_ensemble_scorer_dual_regime_isolation_and_none_regime_bps() -> None:
    """T5-12: regime=None with us_regime/kr_regime must never fall back to 'NONE' bps and must isolate US vs KR regimes."""
    mixed_df = pd.DataFrame(
        {
            "symbol": ["AAPL", "MSFT", "GOOG", "005930", "000660", "035420"],
            "market": ["SP500", "SP500", "SP500", "KOSPI", "KOSPI", "KOSPI"],
            "reg_score": [0.92, 0.70, 0.25, 0.88, 0.52, 0.18],
            "short_term_reversal_score": [0.12, 0.45, 0.88, 0.15, 0.62, 0.90],
            "vol_target_score": [0.18, 0.55, 0.85, 0.10, 0.68, 0.92],
            "mq_score": [0.89, 0.64, 0.20, 0.84, 0.48, 0.15],
        }
    )

    # (a) regime=None + both CRISIS must match explicit regime="CRISIS" identically
    r_explicit = EnsembleScoringEngine(config=None).combine_predictions(
        scores_df=mixed_df.copy(), regime="CRISIS", us_regime=None, kr_regime=None
    ).sort_values("symbol").reset_index(drop=True)
    r_none_both = EnsembleScoringEngine(config=None).combine_predictions(
        scores_df=mixed_df.copy(), regime=None, us_regime="CRISIS", kr_regime="CRISIS"
    ).sort_values("symbol").reset_index(drop=True)
    assert np.allclose(r_explicit["ensemble_score"].to_numpy(), r_none_both["ensemble_score"].to_numpy(), atol=1e-12)
    assert np.allclose(
        r_explicit["ensemble_expected_return"].to_numpy(),
        r_none_both["ensemble_expected_return"].to_numpy(),
        atol=1e-12,
    )

    # (b) len < 5 path with multi-horizon columns: regime=None + both CRISIS must match explicit regime="CRISIS"
    small_mh = pd.DataFrame(
        {
            "symbol": ["AAPL", "005930"],
            "market": ["SP500", "KOSPI"],
            "expected_return_5d": [0.03, 0.02],
            "expected_return_200d": [0.25, 0.12],
        }
    )
    sm_explicit = EnsembleScoringEngine(config=None).combine_predictions(
        reg_df=small_mh.copy(), regime="CRISIS", us_regime=None, kr_regime=None
    ).sort_values("symbol").reset_index(drop=True)
    sm_none_both = EnsembleScoringEngine(config=None).combine_predictions(
        reg_df=small_mh.copy(), regime=None, us_regime="CRISIS", kr_regime="CRISIS"
    ).sort_values("symbol").reset_index(drop=True)
    assert np.allclose(sm_explicit["ensemble_score"].to_numpy(), sm_none_both["ensemble_score"].to_numpy(), atol=1e-12)
    assert np.allclose(
        sm_explicit["ensemble_expected_return"].to_numpy(),
        sm_none_both["ensemble_expected_return"].to_numpy(),
        atol=1e-12,
    )

    # (c) Flipping kr_regime while regime=None, us_regime=None must leave US scores & expected returns untouched
    r_kr_crisis = EnsembleScoringEngine(config=None).combine_predictions(
        scores_df=mixed_df.copy(), regime=None, us_regime=None, kr_regime="CRISIS"
    ).sort_values("symbol").reset_index(drop=True)
    r_kr_bull = EnsembleScoringEngine(config=None).combine_predictions(
        scores_df=mixed_df.copy(), regime=None, us_regime=None, kr_regime="BULL_LOW_VOL"
    ).sort_values("symbol").reset_index(drop=True)

    us_mask = r_kr_crisis["market"] == "SP500"
    kr_mask = r_kr_crisis["market"] == "KOSPI"
    assert np.allclose(
        r_kr_crisis.loc[us_mask, "ensemble_score"].to_numpy(),
        r_kr_bull.loc[us_mask, "ensemble_score"].to_numpy(),
        atol=1e-12,
    )
    assert np.allclose(
        r_kr_crisis.loc[us_mask, "ensemble_expected_return"].to_numpy(),
        r_kr_bull.loc[us_mask, "ensemble_expected_return"].to_numpy(),
        atol=1e-12,
    )
    assert float(
        np.max(
            np.abs(
                r_kr_crisis.loc[kr_mask, "ensemble_expected_return"].to_numpy()
                - r_kr_bull.loc[kr_mask, "ensemble_expected_return"].to_numpy()
            )
        )
    ) > 0.1


# ==============================================================================
# T5-13: MetaEnsembleLearner fit(..., learner_type=...) Override & Persistence
# ==============================================================================


@pytest.mark.parametrize("fit_learner", ["lgbm", "blended"])
def test_t5_13_meta_ensemble_learner_fit_learner_type_override_persistence(
    tmp_path: Path,
    fit_learner: str,
) -> None:
    """T5-13: fit(..., learner_type='lgbm'|'blended') on a 'ridge' instance must activate, persist, and reload learner_type."""
    rng = np.random.default_rng(19)
    n = 120
    train_df = pd.DataFrame({col: rng.uniform(0.1, 0.9, n) for col in STRATEGY_SCORE_COLS})
    train_df.loc[::6, "mq_score"] = np.nan
    train_df["date"] = np.repeat(pd.bdate_range("2024-02-01", periods=12), 10)
    y = (
        0.05 * train_df["reg_score"].fillna(0.5)
        + 0.04 * np.sin(train_df["vcp_ml_score"].fillna(0.5) * np.pi)
        + rng.normal(0.0, 0.004, n)
    ).to_numpy(dtype=np.float64)
    sample = train_df.iloc[:12].copy()

    dir_override = tmp_path / f"override_{fit_learner}"
    dir_override.mkdir()
    mel_override = MetaEnsembleLearner(model_dir=dir_override, learner_type="ridge")
    mel_override.fit(train_df, y, learner_type=fit_learner)
    assert mel_override.is_fitted
    assert mel_override.learner_type == fit_learner
    assert mel_override._lgbm_model is not None

    dir_direct = tmp_path / f"direct_{fit_learner}"
    dir_direct.mkdir()
    mel_direct = MetaEnsembleLearner(model_dir=dir_direct, learner_type=fit_learner)
    mel_direct.fit(train_df, y)
    assert np.allclose(mel_override.predict(sample), mel_direct.predict(sample), atol=1e-12, rtol=1e-12)

    saved_meta = json.loads((dir_override / "meta_ensemble_ridge.json").read_text(encoding="utf-8"))
    assert saved_meta["learner_type"] == fit_learner
    assert saved_meta["lgbm_model_file"] == "meta_ensemble_ridge_lgbm.pkl"

    mel_reloaded = MetaEnsembleLearner(model_dir=dir_override, learner_type="ridge")
    assert mel_reloaded.is_fitted
    assert mel_reloaded.learner_type == fit_learner
    assert mel_reloaded._lgbm_model is not None
    assert np.allclose(mel_override.predict(sample), mel_reloaded.predict(sample), atol=1e-12, rtol=1e-12)

    # Refitting back to 'ridge' must clear _lgbm_model and remove stale sidecar
    mel_override.fit(train_df, y, learner_type="ridge")
    assert mel_override.learner_type == "ridge"
    assert mel_override._lgbm_model is None
    assert not (dir_override / "meta_ensemble_ridge_lgbm.pkl").exists()


# ==============================================================================
# T5-14: PositionSizing Negative-Dominated Bare Percentage Return Unit Detection
# ==============================================================================


def test_t5_14_position_sizing_negative_dominated_bare_pct_returns() -> None:
    """T5-14: Bare negative-dominated pct returns [-5.0, 0.8] must be detected as 'pct' without 100x Kelly inflation."""
    pa = PortfolioAllocator(kelly_fraction=0.05, max_single_position=0.50, target_horizon=10)
    dates = pd.bdate_range("2025-01-02", periods=40)
    prices = {
        sym: pd.DataFrame(
            {"Close": np.linspace(100.0, 120.0, len(dates)), "Volume": np.full(len(dates), 100_000_000.0)},
            index=dates,
        )
        for sym in ("AAPL", "MSFT")
    }

    bare_neg_pct = pd.DataFrame({"symbol": ["AAPL", "MSFT"], 10: [-5.0, 0.8]})
    explicit_pct = pd.DataFrame({"symbol": ["AAPL", "MSFT"], 10: [-5.0, 0.8]})
    explicit_pct.attrs["expected_return_unit"] = "pct"

    res_bare = pa.allocate(bare_neg_pct, prices)
    res_pct = pa.allocate(explicit_pct, prices)
    assert res_bare.attrs.get("predicted_return_unit") == "pct"
    assert len(res_bare) == 1
    assert np.allclose(res_bare["raw_score"].to_numpy(), res_pct["raw_score"].to_numpy(), rtol=1e-12, atol=1e-12)
    assert np.allclose(res_bare["net_return"].to_numpy(), res_pct["net_return"].to_numpy(), rtol=1e-12, atol=1e-12)
    assert float(res_bare["raw_score"].max()) < 10.0

    # Control: bare true decimal [-0.05, 0.02] must remain 'decimal'
    bare_dec = pd.DataFrame({"symbol": ["AAPL", "MSFT"], 10: [-0.05, 0.02]})
    res_dec = pa.allocate(bare_dec, prices)
    assert res_dec.attrs.get("predicted_return_unit") == "decimal"


# ==============================================================================
# T5-15: 30Y Backtester Unstarted-Market Alpha Isolation & Zero Allocation
# ==============================================================================


def test_t5_15_30yr_backtester_unstarted_market_zero_allocation_without_sma200() -> None:
    """T5-15: Unstarted markets with all-NaN history must stay 0.0 in alpha z-scoring and receive 0.0 allocation even with enable_sma200_gating=False."""
    dates_sp = pd.bdate_range("1996-01-02", periods=45)
    dates_kr = pd.bdate_range("1996-02-09", periods=17)
    probe_dt = dates_sp[26]
    assert probe_dt < dates_kr[0]

    panels = CaseInsensitiveDict()
    for m in ("SP500", "NASDAQ", "RUSSELL2000"):
        c = np.linspace(120.0, 95.0, len(dates_sp))
        panels[m] = pd.DataFrame(
            {"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6, "vix": 18.0},
            index=dates_sp,
        )
    for m in ("KOSPI", "KOSDAQ"):
        c = np.linspace(500.0, 560.0, len(dates_kr))
        panels[m] = pd.DataFrame(
            {"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6},
            index=dates_kr,
        )

    bt = Historical30YrBacktester(
        start_date="1996-01-02",
        end_date=str(dates_sp[-1].date()),
        enable_sma200_gating=False,
    )
    bt._panels = panels
    bt._prepare_matrices()

    assert bt._price_matrix is not None
    sub_before = bt._price_matrix.loc[bt._aligned_dates[bt._aligned_dates < probe_dt]]
    assert sub_before["KOSPI"].dropna().empty
    assert sub_before["KOSDAQ"].dropna().empty

    reg, is_crisis, _ = bt.classify_2d_regime(probe_dt)
    alphas = bt.compute_multi_factor_alpha(probe_dt, reg)
    assert alphas["KOSPI"] == 0.0
    assert alphas["KOSDAQ"] == 0.0
    us_alpha_sum = sum(alphas[m] for m in ("SP500", "NASDAQ", "RUSSELL2000"))
    assert abs(us_alpha_sum) < 1e-6

    w_tgt, w_exe, _, _ = bt.allocate_portfolio(
        probe_dt, reg, is_crisis, {m: 0.0 for m in bt.TARGET_MARKETS}, alphas
    )
    assert w_tgt["KOSPI"] == 0.0
    assert w_tgt["KOSDAQ"] == 0.0
    assert w_exe["KOSPI"] == 0.0
    assert w_exe["KOSDAQ"] == 0.0


# ==============================================================================
# T5-16: EnsembleScorer KR Cost Amortization, KR-Only Isolation & Legacy <196
# ==============================================================================


def test_t5_16_ensemble_scorer_kr_cost_amortization_and_kr_only_regime_isolation() -> None:
    """T5-16: Isolate KR cost amortization from us_regime, KR-only calculate_ensemble_score(regime=None), and version<196."""
    mixed_scores = pd.DataFrame(
        {
            "symbol": ["AAPL", "MSFT", "GOOG", "AMZN", "META", "005930", "000660", "035420", "051910", "005380"],
            "market": ["SP500"] * 5 + ["KOSPI"] * 5,
            "reg_score": [0.92, 0.78, 0.60, 0.35, 0.18, 0.90, 0.72, 0.54, 0.32, 0.15],
            "short_term_reversal_score": [0.12, 0.30, 0.45, 0.75, 0.88, 0.15, 0.35, 0.58, 0.78, 0.92],
            "vol_target_score": [0.18, 0.36, 0.55, 0.70, 0.85, 0.10, 0.40, 0.62, 0.80, 0.90],
            "mq_score": [0.89, 0.74, 0.58, 0.32, 0.20, 0.86, 0.68, 0.50, 0.28, 0.14],
            "close": [150.0, 300.0, 140.0, 175.0, 480.0, 70_000.0, 120_000.0, 200_000.0, 350_000.0, 240_000.0],
            "volume": [5_000_000.0] * 5 + [1_000_000.0] * 5,
        }
    )

    # (a) Mixed DF with non-zero microstructure friction: flipping us_regime with regime=None, kr_regime='CRISIS'
    # must NOT leak into KR cost_amortization or KR scores/expected returns
    res_us_bull = (
        EnsembleScoringEngine(config=None)
        .calculate_ensemble_score(
            regime=None,
            us_regime="BULL_LOW_VOL",
            kr_regime="CRISIS",
            scores_df=mixed_scores.copy(),
            version=196,
        )
        .sort_values("symbol")
        .reset_index(drop=True)
    )
    res_us_crisis = (
        EnsembleScoringEngine(config=None)
        .calculate_ensemble_score(
            regime=None,
            us_regime="CRISIS",
            kr_regime="CRISIS",
            scores_df=mixed_scores.copy(),
            version=196,
        )
        .sort_values("symbol")
        .reset_index(drop=True)
    )

    kr_mask = res_us_bull["market"] == "KOSPI"
    us_mask = res_us_bull["market"] == "SP500"
    assert np.allclose(
        res_us_bull.loc[kr_mask, "ensemble_score"].to_numpy(),
        res_us_crisis.loc[kr_mask, "ensemble_score"].to_numpy(),
        atol=1e-12,
    )
    assert np.allclose(
        res_us_bull.loc[kr_mask, "ensemble_expected_return"].to_numpy(),
        res_us_crisis.loc[kr_mask, "ensemble_expected_return"].to_numpy(),
        atol=1e-12,
    )
    assert float(
        np.max(
            np.abs(
                res_us_bull.loc[us_mask, "ensemble_expected_return"].to_numpy()
                - res_us_crisis.loc[us_mask, "ensemble_expected_return"].to_numpy()
            )
        )
    ) > 0.1

    # (b) KR-only multi-horizon calculate_ensemble_score(kr_df, regime=None, kr_regime='CRISIS') == regime='CRISIS'
    kr_mh = pd.DataFrame(
        {
            "symbol": ["005930", "000660", "035420", "051910", "005380"],
            "market": ["KOSPI"] * 5,
            "expected_return_5d": [0.025, 0.015, 0.005, -0.01, -0.02],
            "expected_return_200d": [0.22, 0.14, 0.08, 0.01, -0.04],
            "close": [70_000.0, 120_000.0, 200_000.0, 350_000.0, 240_000.0],
            "volume": [1_000_000.0] * 5,
        }
    )
    kr_srg = pd.DataFrame(
        {
            "symbol": kr_mh["symbol"],
            "market": kr_mh["market"],
            "surge_prob_5d": [0.82, 0.65, 0.48, 0.28, 0.18],
            "surge_prob_20d": [0.78, 0.62, 0.45, 0.30, 0.20],
        }
    )
    kr_rim = pd.DataFrame(
        {
            "symbol": kr_mh["symbol"],
            "market": kr_mh["market"],
            "rim_score": [0.88, 0.72, 0.58, 0.42, 0.25],
        }
    )

    kr_none = (
        EnsembleScoringEngine(config=None)
        .calculate_ensemble_score(
            regime=None,
            kr_regime="CRISIS",
            regression_df=kr_mh.copy(),
            surge_df=kr_srg.copy(),
            rim_df=kr_rim.copy(),
            version=196,
        )
        .sort_values("symbol")
        .reset_index(drop=True)
    )
    kr_explicit = (
        EnsembleScoringEngine(config=None)
        .calculate_ensemble_score(
            regime="CRISIS",
            kr_regime="CRISIS",
            regression_df=kr_mh.copy(),
            surge_df=kr_srg.copy(),
            rim_df=kr_rim.copy(),
            version=196,
        )
        .sort_values("symbol")
        .reset_index(drop=True)
    )

    assert kr_none.attrs["effective_horizon_days"] == pytest.approx(
        kr_explicit.attrs["effective_horizon_days"], abs=1e-9
    )
    assert kr_none.attrs["effective_horizon_days"] < 60.0
    assert np.allclose(kr_none["ensemble_score"].to_numpy(), kr_explicit["ensemble_score"].to_numpy(), atol=1e-12)
    assert np.allclose(
        kr_none["ensemble_expected_return"].to_numpy(),
        kr_explicit["ensemble_expected_return"].to_numpy(),
        atol=1e-12,
    )

    # (c) Legacy version < 196 (v=111 & v=49) with regime=None matches explicit regime='CRISIS'
    rng = np.random.default_rng(77)
    n_leg = 30
    leg_df = pd.DataFrame(
        {
            "symbol": [f"S{i:03d}" for i in range(n_leg)],
            "market": ["SP500"] * n_leg,
            "reg_score": rng.uniform(0.15, 0.85, n_leg),
            "mq_score": rng.uniform(0.15, 0.85, n_leg),
            "close": np.full(n_leg, 100.0),
            "volume": np.full(n_leg, 2_000_000.0),
        }
    )
    for leg_ver in (49, 111):
        leg_none = (
            EnsembleScoringEngine(config=None)
            .combine_predictions(
                scores_df=leg_df.copy(), regime=None, us_regime="CRISIS", kr_regime="CRISIS", version=leg_ver
            )
            .sort_values("symbol")
            .reset_index(drop=True)
        )
        leg_expl = (
            EnsembleScoringEngine(config=None)
            .combine_predictions(scores_df=leg_df.copy(), regime="CRISIS", version=leg_ver)
            .sort_values("symbol")
            .reset_index(drop=True)
        )
        assert np.allclose(leg_none["ensemble_score"].to_numpy(), leg_expl["ensemble_score"].to_numpy(), atol=1e-12)
        assert np.allclose(
            leg_none["ensemble_expected_return"].to_numpy(),
            leg_expl["ensemble_expected_return"].to_numpy(),
            atol=1e-12,
        )


# ==============================================================================
# T5-17: PositionSizing Canceling Multi-Horizon Bare Pct & ticker+market Schema
# ==============================================================================


def test_t5_17_position_sizing_canceling_multi_horizon_bare_pct_and_ticker_market() -> None:
    """T5-17: Multi-horizon pct returns canceling into [-1, 1] must still detect 'pct' and support ticker+market."""
    pa = PortfolioAllocator(kelly_fraction=0.05, max_single_position=0.50, target_horizon=None)
    dates = pd.bdate_range("2025-01-02", periods=40)
    prices = {
        sym: pd.DataFrame(
            {"Close": np.linspace(100.0, 120.0, len(dates)), "Volume": np.full(len(dates), 100_000_000.0)},
            index=dates,
        )
        for sym in ("AAPL", "MSFT", "005930")
    }

    # (a) Bare multi-horizon numeric cols {5: -2.0, 20: 1.5} cancel in blend (+0.333 <= 1.0)
    bare_mh = pd.DataFrame({"symbol": ["AAPL", "MSFT"], 5: [-2.0, -2.0], 20: [1.5, 1.4]})
    explicit_mh = bare_mh.copy()
    explicit_mh.attrs["expected_return_unit"] = "pct"

    res_bare = pa.allocate(bare_mh, prices)
    res_pct = pa.allocate(explicit_mh, prices)
    assert res_bare.attrs.get("predicted_return_unit") == "pct"
    assert len(res_bare) == 2
    assert np.allclose(res_bare["raw_score"].to_numpy(), res_pct["raw_score"].to_numpy(), rtol=1e-12, atol=1e-12)
    assert np.allclose(res_bare["net_return"].to_numpy(), res_pct["net_return"].to_numpy(), rtol=1e-12, atol=1e-12)
    assert float(res_bare["raw_score"].max()) < 10.0

    # Also test expected_return_{h}d column names
    bare_mh_named = pd.DataFrame(
        {"symbol": ["AAPL", "MSFT"], "expected_return_5d": [-2.0, -2.0], "expected_return_20d": [1.5, 1.4]}
    )
    res_named = pa.allocate(bare_mh_named, prices)
    assert res_named.attrs.get("predicted_return_unit") == "pct"
    assert np.allclose(res_named["raw_score"].to_numpy(), res_pct["raw_score"].to_numpy(), rtol=1e-12, atol=1e-12)

    # Control: bare true decimal multi-horizon returns remain 'decimal'
    bare_dec = pd.DataFrame({"symbol": ["AAPL", "MSFT"], 5: [-0.02, -0.02], 20: [0.015, 0.014]})
    res_dec = pa.allocate(bare_dec, prices)
    assert res_dec.attrs.get("predicted_return_unit") == "decimal"

    # (b) ticker + market column compatibility without KeyError
    ticker_df = pd.DataFrame(
        {"ticker": ["AAPL", "005930"], "market": ["SP500", "KOSPI"], 20: [0.05, 0.04]}
    )
    res_ticker = pa.allocate(ticker_df, prices)
    assert len(res_ticker) == 2
    assert set(res_ticker["symbol"]) == {"AAPL", "005930"}
    assert dict(zip(res_ticker["symbol"], res_ticker["market"])) == {"AAPL": "SP500", "005930": "KOSPI"}


# ==============================================================================
# T5-18: UnifiedPortfolioAllocator Multi-Horizon Bare Pct & ticker+market Schema
# ==============================================================================


def test_t5_18_unified_allocator_canceling_multi_horizon_pct_and_ticker_schema() -> None:
    """T5-18: UnifiedPortfolioAllocator handles canceling multi-horizon bare pct returns and ticker+market inputs."""
    rng = np.random.default_rng(18)
    dates = pd.bdate_range("2025-01-02", periods=80)
    syms = ("AAPL", "MSFT", "GOOG", "AMZN")
    prices = {}
    for idx, sym in enumerate(syms):
        rets = 0.001 + rng.normal(0.0, 0.015 + 0.003 * idx, size=len(dates))
        close = 100.0 * np.cumprod(1.0 + rets)
        prices[sym] = pd.DataFrame(
            {"Close": close, "Volume": np.full(len(dates), 100_000_000.0)},
            index=dates,
        )

    ua = UnifiedPortfolioAllocator(enable_dynamic_regime_leverage=True)

    # (a) Canceling bare multi-horizon pct returns on BOTH numeric and named columns
    bare_num = pd.DataFrame(
        {"symbol": list(syms), 5: [-2.0, -2.0, -2.0, -2.0], 20: [1.5, 1.4, 1.35, 1.3]}
    )
    bare_named = pd.DataFrame(
        {
            "symbol": list(syms),
            "expected_return_5d": [-2.0, -2.0, -2.0, -2.0],
            "expected_return_20d": [1.5, 1.4, 1.35, 1.3],
        }
    )
    explicit_pct = bare_num.copy()
    explicit_pct.attrs["expected_return_unit"] = "pct"

    # Main covariance path (>1 valid cov symbols)
    res_num = ua.allocate(bare_num, prices, regime="BULL_LOW_VOL", top_n=4).sort_values("symbol").reset_index(drop=True)
    res_named = ua.allocate(bare_named, prices, regime="BULL_LOW_VOL", top_n=4).sort_values("symbol").reset_index(drop=True)
    res_expl = ua.allocate(explicit_pct, prices, regime="BULL_LOW_VOL", top_n=4).sort_values("symbol").reset_index(drop=True)

    assert "expected_return_unit" not in bare_num.attrs
    assert "expected_return_unit" not in bare_named.attrs
    assert res_num.attrs.get("predicted_return_unit") == "pct"
    assert res_named.attrs.get("predicted_return_unit") == "pct"
    assert float(res_num["predicted_return"].max()) < 1.0
    assert np.allclose(res_num["predicted_return"].to_numpy(), res_expl["predicted_return"].to_numpy(), rtol=0.0, atol=1e-12)
    assert np.allclose(res_named["predicted_return"].to_numpy(), res_expl["predicted_return"].to_numpy(), rtol=0.0, atol=1e-12)
    assert np.allclose(res_num["weight"].to_numpy(), res_expl["weight"].to_numpy(), rtol=0.0, atol=1e-12)
    assert np.allclose(res_named["weight"].to_numpy(), res_expl["weight"].to_numpy(), rtol=0.0, atol=1e-12)

    # <2-symbol heuristic fallback path
    prices_fb = {"AAPL": prices["AAPL"]}
    fb_num = ua.allocate(bare_num.iloc[:2].copy(), prices_fb, regime="BULL_LOW_VOL", top_n=2).sort_values("symbol").reset_index(drop=True)
    fb_named = ua.allocate(bare_named.iloc[:2].copy(), prices_fb, regime="BULL_LOW_VOL", top_n=2).sort_values("symbol").reset_index(drop=True)
    fb_expl_in = bare_num.iloc[:2].copy()
    fb_expl_in.attrs["expected_return_unit"] = "pct"
    fb_expl = ua.allocate(fb_expl_in, prices_fb, regime="BULL_LOW_VOL", top_n=2).sort_values("symbol").reset_index(drop=True)

    assert float(fb_num["predicted_return"].max()) < 1.0
    assert np.allclose(fb_num["predicted_return"].to_numpy(), fb_expl["predicted_return"].to_numpy(), rtol=0.0, atol=1e-12)
    assert np.allclose(fb_named["predicted_return"].to_numpy(), fb_expl["predicted_return"].to_numpy(), rtol=0.0, atol=1e-12)
    assert np.allclose(fb_num["weight"].to_numpy(), fb_expl["weight"].to_numpy(), rtol=0.0, atol=1e-12)
    assert np.allclose(fb_named["weight"].to_numpy(), fb_expl["weight"].to_numpy(), rtol=0.0, atol=1e-12)

    # Decimal control in (-1, 1) stays decimal (not divided by 100 again)
    bare_dec = pd.DataFrame(
        {"symbol": list(syms), 5: [-0.02, -0.02, -0.02, -0.02], 20: [0.015, 0.014, 0.0135, 0.013]}
    )
    explicit_dec = bare_dec.copy()
    explicit_dec.attrs["expected_return_unit"] = "decimal"
    res_dec = ua.allocate(bare_dec, prices, regime="BULL_LOW_VOL", top_n=4).sort_values("symbol").reset_index(drop=True)
    res_dec_expl = ua.allocate(explicit_dec, prices, regime="BULL_LOW_VOL", top_n=4).sort_values("symbol").reset_index(drop=True)
    assert np.allclose(res_dec["predicted_return"].to_numpy(), res_dec_expl["predicted_return"].to_numpy(), rtol=0.0, atol=1e-12)
    assert np.allclose(res_dec["weight"].to_numpy(), res_dec_expl["weight"].to_numpy(), rtol=0.0, atol=1e-12)
    assert np.allclose(res_dec["predicted_return"].to_numpy(), res_expl["predicted_return"].to_numpy(), rtol=0.0, atol=1e-12)

    # (b) ticker + market schema compatibility without KeyError or caller mutation
    ticker_df = pd.DataFrame({"ticker": ["AAPL", "MSFT"], "market": ["SP500", "SP500"], 20: [0.05, 0.04]})
    res_ticker = ua.allocate(ticker_df, prices, regime="BULL_LOW_VOL", top_n=2)
    assert "symbol" not in ticker_df.columns
    assert len(res_ticker) == 2
    assert set(res_ticker["symbol"]) == {"AAPL", "MSFT"}
    assert dict(zip(res_ticker["symbol"], res_ticker["market"])) == {"AAPL": "SP500", "MSFT": "SP500"}

    res_ticker_fb = ua.allocate(ticker_df, prices_fb, regime="BULL_LOW_VOL", top_n=2)
    assert len(res_ticker_fb) == 2
    assert set(res_ticker_fb["symbol"]) == {"AAPL", "MSFT"}


# ==============================================================================
# T5-19: run_pipeline Dashboard Copy Guard & OUTPUT_RESULT_DIR Isolation
# ==============================================================================


def test_t5_19_run_pipeline_dashboard_copy_guard_and_output_dir_isolation(
    isolated_env: Dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T5-19: Mocked generate_report.main or OUTPUT_RESULT_DIR-isolated run_pipeline never clobbers repo gh-pages/index.html."""
    import run_pipeline as rp
    from src.risk.risk_manager import CrisisDetector

    def _run_offline_pipeline(gen_report_side_effect: Any) -> None:
        monkeypatch.chdir(isolated_env["root"])
        monkeypatch.setenv("SKIP_TRAINING", "1")
        monkeypatch.delenv("SKIP_INFERENCE", raising=False)
        monkeypatch.setenv("INFERENCE_TARGET", "KOSPI,SP500")
        monkeypatch.setenv("PRESEED_MODE", "false")
        monkeypatch.setenv("DOWNLOAD_DB_FROM_GITHUB", "false")

        dates = pd.bdate_range("2025-01-02", periods=80)
        rng = np.random.default_rng(19)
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
        ll_df = pd.DataFrame(
            {"symbol": symbols, "lead_lag_score": [0.55, 0.50, 0.65, 0.60], "ll_score": [0.55, 0.50, 0.65, 0.60]}
        )
        fake_summary = {
            "vix": 16.0,
            "us10y": 4.0,
            "kr10y": 3.3,
            "usdkrw": 1350.0,
            "wti": 74.0,
            "gold": 2300.0,
            "sp500": 5200.0,
            "kospi": 2650.0,
        }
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
            patch.object(
                rp.VCPSurgePredictor,
                "predict",
                return_value=pd.DataFrame({"symbol": symbols, "vcp_ml_score": [0.5] * 4}),
            ),
            patch("generate_report.main", side_effect=gen_report_side_effect),
        ):
            res_df, _ = rp.execute_prediction_pipeline()
            assert isinstance(res_df, pd.DataFrame) and not res_df.empty

    # (1) OUTPUT_RESULT_DIR isolation: even when generate_report.main genuinely writes HTML,
    #     run_pipeline redirects --out outside repo and never mutates repo gh-pages/.
    repo_root_html = PROJECT_ROOT / "gh-pages" / "index.html"
    repo_ts_html = PROJECT_ROOT / "trading_system" / "gh-pages" / "index.html"
    pre_repo_sigs = {
        p: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
        for p in (repo_root_html, repo_ts_html)
    }

    captured_outs = []

    def _writing_report(args_list=None):
        idx = args_list.index("--out")
        out_p = Path(args_list[idx + 1])
        captured_outs.append(out_p.resolve())
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text("<html>ISOLATED_UNVERIFIED</html>", encoding="utf-8")

    _run_offline_pipeline(_writing_report)
    expected_iso_html = (isolated_env["output_result_dir"].parent / "gh-pages" / "index.html").resolve()
    assert captured_outs == [expected_iso_html]
    assert expected_iso_html.read_text(encoding="utf-8") == "<html>ISOLATED_UNVERIFIED</html>"
    for p, pre_sig in pre_repo_sigs.items():
        post_sig = (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
        assert post_sig == pre_sig, f"Isolated OUTPUT_RESULT_DIR run mutated {p}"

    # (2) Default-mode copy guard (using sandboxed rp.__file__ inside tmp_path):
    #     Mocked generate_report.main (no-op) must NOT copy stale trading_system/gh-pages/index.html over gh-pages/index.html.
    sandbox_root = isolated_env["root"] / "sandbox_repo"
    sandbox_ts = sandbox_root / "trading_system"
    (sandbox_ts / "result").mkdir(parents=True, exist_ok=True)
    (sandbox_ts / "gh-pages").mkdir(parents=True, exist_ok=True)
    (sandbox_root / "gh-pages").mkdir(parents=True, exist_ok=True)
    sandbox_ts_html = sandbox_ts / "gh-pages" / "index.html"
    sandbox_root_html = sandbox_root / "gh-pages" / "index.html"
    sandbox_ts_html.write_text("<html>STALE_104.49_VERIFIED</html>", encoding="utf-8")
    sandbox_root_html.write_text("<html>UNVERIFIED_QUARANTINE</html>", encoding="utf-8")

    monkeypatch.delenv("OUTPUT_RESULT_DIR", raising=False)
    monkeypatch.setattr(rp, "__file__", str(sandbox_ts / "run_pipeline.py"))

    _run_offline_pipeline(lambda args_list=None: None)
    assert sandbox_root_html.read_text(encoding="utf-8") == "<html>UNVERIFIED_QUARANTINE</html>"

    # (3) Positive control: when generate_report.main actually updates target HTML in default mode,
    #     it IS synced to root gh-pages/index.html.
    def _updating_report(args_list=None):
        idx = args_list.index("--out")
        out_p = Path(args_list[idx + 1])
        out_p.write_text("<html>FRESH_UNVERIFIED_UPDATE</html>", encoding="utf-8")

    _run_offline_pipeline(_updating_report)
    assert sandbox_root_html.read_text(encoding="utf-8") == "<html>FRESH_UNVERIFIED_UPDATE</html>"

    for p, pre_sig in pre_repo_sigs.items():
        post_sig = (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
        assert post_sig == pre_sig, f"Sandboxed run mutated repo file {p}"
