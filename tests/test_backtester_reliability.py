"""Tests for empirical regime hurdle slicing, annual non-fabrication, and AUM capacity audit."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from src.backtest.historical_stock_universe_backtester import (
    BacktestSimulationResult,
    HistoricalStockUniverseBacktester,
)


def _make_backtester_stub(risk_free_rate: float = 0.02, max_deployable_aum_krw: float | None = None) -> HistoricalStockUniverseBacktester:
    bt = HistoricalStockUniverseBacktester.__new__(HistoricalStockUniverseBacktester)
    bt.risk_free_rate = risk_free_rate
    bt.max_stock_weight = 0.05
    bt.max_sector_weight = 0.25
    bt.max_adv_participation = 0.015
    bt.rebalance_freq_days = 10
    bt.synthetic_rows = 0
    bt.max_deployable_aum_krw = max_deployable_aum_krw
    bt.TARGET_MARKETS = ["SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ"]
    bt.start_date = "2020-01-01"
    bt.end_date = "2022-12-31"
    return bt


def _make_sim_result(daily_returns: pd.Series, daily_regimes: pd.Series | None = None) -> BacktestSimulationResult:
    equity = 100_000_000.0 * (1.0 + daily_returns).cumprod()
    dc = pd.DataFrame({"net_equity": equity, "net_return": daily_returns})
    if daily_regimes is not None:
        dc["regime"] = daily_regimes
    return BacktestSimulationResult(
        summary={"active_win_rate": 70.0},
        annual_distribution=pd.DataFrame(),
        crisis_breakdown=pd.DataFrame(),
        weights_history=pd.DataFrame(),
        daily_curve=dc,
        equity_curve=equity,
        daily_returns=daily_returns,
        gross_returns=daily_returns + 0.0001,
        gross_equity_curve=equity * 1.01,
        turnover_series=pd.Series(0.05, index=daily_returns.index),
        friction_series=pd.Series(1000.0, index=daily_returns.index),
        friction_bps_series=pd.Series(1.0, index=daily_returns.index),
        rebalance_records=[],
        metrics={},
        initial_capital=100_000_000.0,
        final_equity=float(equity.iloc[-1]),
    )


def test_regime_hurdle_matrix_computes_empirical_slices_and_detects_fail() -> None:
    bt = _make_backtester_stub()
    dates = pd.bdate_range("2020-01-01", periods=100)
    rets = pd.Series(
        [0.0020] * 60 + [-0.0030] * 25 + [0.0002] * 15,
        index=dates,
    )
    regs = pd.Series(
        ["BULL_LOW_VOL"] * 60 + ["BEAR_HIGH_VOL"] * 25 + ["SIDEWAYS_LOW_VOL"] * 15,
        index=dates,
    )
    res = _make_sim_result(rets, regs)
    rhm = bt._build_regime_hurdle_matrix(res)

    assert rhm["metrics_source"] == "empirical_regime_slices"
    bull = rhm["regimes"]["BULL_LOW_VOL"]
    bear = rhm["regimes"]["BEAR_HIGH_VOL"]
    side = rhm["regimes"]["SIDEWAYS_LOW_VOL"]
    panic = rhm["regimes"]["PANIC_CRISIS"]

    assert bull["metrics_source"] == "empirical_regime_slices"
    assert bull["observed_days"] == 60
    assert math.isclose(bull["historical_dwell_pct"], 60.0, abs_tol=0.01)
    assert bull["realized_cagr_pct"] > 50.0
    assert bull["status"] == "PASS"

    # Negative return regime MUST fail its positive hurdle instead of hardcoding PASS
    assert bear["observed_days"] == 25
    assert bear["realized_cagr_pct"] < 0.0
    assert bear["status"] == "FAIL"

    # Low positive return below 25% hurdle with < min_sample (20) days MUST report INSUFFICIENT_SAMPLE (never PASS)
    assert side["observed_days"] == 15
    assert side["realized_cagr_pct"] is None
    assert side["status"] == "INSUFFICIENT_SAMPLE"

    # Unobserved regime must mark 0 observed days
    assert panic["observed_days"] == 0
    assert panic["metrics_source"] == "unobserved_regime_fallback"
    assert panic["status"] == "NO_DATA"


def test_regime_hurdle_matrix_without_regime_tags_reports_no_data_honestly() -> None:
    bt = _make_backtester_stub()
    mock_res = BacktestSimulationResult(
        summary={},
        annual_distribution=pd.DataFrame(),
        crisis_breakdown=pd.DataFrame(),
        weights_history=pd.DataFrame(),
        daily_curve=pd.DataFrame(),
        equity_curve=pd.Series(dtype=float),
        daily_returns=pd.Series(np.full(50, 0.001)),
        gross_returns=pd.Series(np.full(50, 0.0011)),
        gross_equity_curve=pd.Series(dtype=float),
        turnover_series=pd.Series(dtype=float),
        friction_series=pd.Series(dtype=float),
        friction_bps_series=pd.Series(dtype=float),
        rebalance_records=[],
        metrics={},
    )
    rhm = bt._build_regime_hurdle_matrix(mock_res)
    assert rhm["metrics_source"] == "no_regime_tags"
    assert rhm["regime_tags_available"] is False
    assert rhm["regimes"]["BULL_LOW_VOL"]["status"] == "NO_DATA"
    assert rhm["regimes"]["BULL_LOW_VOL"]["realized_cagr_pct"] is None
    assert rhm["regimes"]["BULL_LOW_VOL"]["observed_days"] == 0
    assert rhm["BULL_LOW_VOL"] == rhm["regimes"]["BULL_LOW_VOL"]


def test_annual_distribution_does_not_fabricate_unsimulated_years() -> None:
    bt = _make_backtester_stub()
    dates = pd.bdate_range("2020-01-02", "2021-12-31")
    net_rets = pd.Series(0.0005, index=dates)
    gross_rets = pd.Series(0.0006, index=dates)
    eq = 100_000_000.0 * (1.0 + net_rets).cumprod()
    df_ann = bt._build_annual_distribution_df(eq, net_rets, gross_rets, rebalance_records=[])
    assert df_ann["year"].tolist() == [2020, 2021]
    assert all(df_ann["net_return_pct"] < df_ann["gross_return_pct"])


def test_compute_performance_metrics_includes_capacity_audit() -> None:
    bt = _make_backtester_stub(max_deployable_aum_krw=50_000_000_000.0)
    bt._panel = None
    dates = pd.bdate_range("2021-01-04", periods=30)
    net_rets = pd.Series(0.001, index=dates)
    gross_rets = pd.Series(0.0012, index=dates)
    eq = pd.Series(100_000_000.0 * (1.0 + net_rets).cumprod().to_numpy(), index=dates)
    geq = pd.Series(100_000_000.0 * (1.0 + gross_rets).cumprod().to_numpy(), index=dates)
    rebals = [
        {
            "date": dates[0].strftime("%Y-%m-%d"),
            "holdings": {"AAPL": 0.05},
            "adv_participation_rate": 0.015,
            "universe_daily_adv_capacity_krw": 1_000_000_000.0,
        }
    ]
    metrics = bt._compute_performance_metrics(
        equity_curve=eq,
        gross_equity_curve=geq,
        net_returns=net_rets,
        gross_returns=gross_rets,
        turnover_series=pd.Series(0.1, index=dates),
        friction_bps_series=pd.Series(2.0, index=dates),
        rebalance_records=rebals,
    )
    audit = metrics["capacity_audit"]
    assert audit["max_deployable_aum_krw"] == 50_000_000_000.0
    assert audit["median_universe_daily_adv_capacity_krw"] == 1_000_000_000.0
    assert audit["capacity_constrained_rebalances"] == 1
    assert audit["peak_equity_to_daily_adv_capacity_ratio"] > 0.0
