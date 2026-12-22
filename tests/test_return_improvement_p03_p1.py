"""Regression tests for Follow-Up Code Review P0-3, P1-1 (causal FX), and P1-2 (total friction stress)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_stock_universe_backtester import (
    HistoricalStockUniverseBacktester,
    _resolve_causal_fx_to_usd,
)
from src.backtest.historical_stock_universe_pipeline import MultiStockPanel


def test_p11_causal_fx_does_not_peek_forward_at_inception() -> None:
    """Review §6.1: mutating 2025-01-03 FX must never change 2025-01-02 lookup."""
    dates = pd.DatetimeIndex(["2025-01-02", "2025-01-03"])
    panel_a = MultiStockPanel(
        dates=dates,
        symbols=["AAPL"],
        price_tensor={},
        adv_matrix=pd.DataFrame({"AAPL": [1e9, 1e9]}, index=dates),
        sector_map={"AAPL": "Tech"},
        market_map={"AAPL": "SP500"},
        fundamentals_panel={},
        delisting_registry={},
        currency_map={"AAPL": "USD"},
        fx_matrix=pd.DataFrame({"USD": [1.0, 1.0], "KRW": [np.nan, 1.0 / 1250.0]}, index=dates),
    )
    panel_b = MultiStockPanel(
        dates=dates,
        symbols=["AAPL"],
        price_tensor={},
        adv_matrix=pd.DataFrame({"AAPL": [1e9, 1e9]}, index=dates),
        sector_map={"AAPL": "Tech"},
        market_map={"AAPL": "SP500"},
        fundamentals_panel={},
        delisting_registry={},
        currency_map={"AAPL": "USD"},
        fx_matrix=pd.DataFrame({"USD": [1.0, 1.0], "KRW": [np.nan, 1.0 / 1500.0]}, index=dates),
    )
    # Strict causal lookup on 2025-01-02 has no prior KRW quote -> must return None (not 1/1250 or 1/1500)
    assert _resolve_causal_fx_to_usd(panel_a, "KRW", pd.Timestamp("2025-01-02"), allow_same_day=True) is None
    assert _resolve_causal_fx_to_usd(panel_b, "KRW", pd.Timestamp("2025-01-02"), allow_same_day=True) is None
    # On 2025-01-03 with allow_same_day=True, exact day observation is returned
    assert _resolve_causal_fx_to_usd(panel_a, "KRW", pd.Timestamp("2025-01-03"), allow_same_day=True) == pytest.approx(1.0 / 1250.0)
    assert _resolve_causal_fx_to_usd(panel_b, "KRW", pd.Timestamp("2025-01-03"), allow_same_day=True) == pytest.approx(1.0 / 1500.0)

    # Panel get_fx_rate_series must NOT bfill inception NaN
    fx_ser_a = panel_a.get_fx_rate_series("USD", "KRW")
    fx_ser_b = panel_b.get_fx_rate_series("USD", "KRW")
    assert pd.isna(fx_ser_a.loc["2025-01-02"])
    assert pd.isna(fx_ser_b.loc["2025-01-02"])
    assert fx_ser_a.loc["2025-01-03"] == pytest.approx(1250.0)
    assert fx_ser_b.loc["2025-01-03"] == pytest.approx(1500.0)


def test_p12_total_friction_multiplier_scales_uniformly_to_exact_1_5x() -> None:
    """Review §7.1: total_friction_multiplier=1.5 scales tax+brokerage+spread+impact uniformly by 1.5x."""
    bt_base = Historical30YrBacktester(slippage_multiplier=1.0, total_friction_multiplier=1.0)
    bt_slip = Historical30YrBacktester(slippage_multiplier=1.5, total_friction_multiplier=1.0)
    bt_tot = Historical30YrBacktester(slippage_multiplier=1.0, total_friction_multiplier=1.5)

    _, bps_sp_base = bt_base.calculate_execution_frictions({"SP500": 0.0}, {"SP500": 0.10}, 100_000_000.0, {"SP500": 0.0126})
    _, bps_sp_slip = bt_slip.calculate_execution_frictions({"SP500": 0.0}, {"SP500": 0.10}, 100_000_000.0, {"SP500": 0.0126})
    _, bps_sp_tot = bt_tot.calculate_execution_frictions({"SP500": 0.0}, {"SP500": 0.10}, 100_000_000.0, {"SP500": 0.0126})
    assert bps_sp_tot == pytest.approx(bps_sp_base * 1.5, rel=1e-9)
    assert bps_sp_slip < bps_sp_tot  # slippage_multiplier only hits spread/congestion

    _, bps_kr_base = bt_base.calculate_execution_frictions({"KOSPI": 0.10}, {"KOSPI": 0.0}, 100_000_000.0, {"KOSPI": 0.0126})
    _, bps_kr_tot = bt_tot.calculate_execution_frictions({"KOSPI": 0.10}, {"KOSPI": 0.0}, 100_000_000.0, {"KOSPI": 0.0126})
    assert bps_kr_tot == pytest.approx(bps_kr_base * 1.5, rel=1e-9)


def test_p03_stock_backtester_annual_and_regime_no_fabrication() -> None:
    """Review §4.3: no 25.8%/125bp annual fallback and no 10.10%/PASS regime stub."""
    bt = HistoricalStockUniverseBacktester(strict_pit=True)
    idx = pd.bdate_range("2024-01-02", periods=30)
    rets = pd.Series(np.full(len(idx), 0.001), index=idx)
    eq = (1.0 + rets).cumprod() * 100_000_000.0
    ann = bt._build_annual_distribution_df(eq, rets, rets, rebalance_records=[])
    assert list(ann["year"]) == [2024]  # Observed years only (no invented 1996..2026)
    row = ann.iloc[0]
    assert row["friction_bps"] == 0.0  # Zero trades -> 0.0, never 125.0
    assert row["net_return_pct"] == row["gross_return_pct"]  # No forced -0.05%p

    class _DummyRes:
        daily_returns = rets
        max_drawdown_pct = 0.0
        regime_series = None
        summary = {}

    reg_mat = bt._build_regime_hurdle_matrix(_DummyRes())
    assert reg_mat["regime_count"] == 8
    assert len(reg_mat["regimes"]) == 8
    for rk, rv in reg_mat["regimes"].items():
        assert rv["status"] == "NO_DATA", f"{rk} must be NO_DATA when regime tags are absent"
        assert rv["realized_cagr_pct"] is None

    mhe = bt.compute_multi_horizon_evaluation(_DummyRes())
    assert mhe["rolling_252d"]["status"] == "NO_DATA"
    assert mhe["rolling_252d"]["realized_cagr_pct"] is None
