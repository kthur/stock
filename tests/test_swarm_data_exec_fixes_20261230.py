"""Regression tests for swarm P0/P2 data & execution-cost fixes (2026-12-30)."""
from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from src.data_layer import earnings_data
from src.data_layer.symbol_utils import _MARKET_SUFFIX_MAP, format_canonical_yf_symbol
from src.execution.futures_stack_router import (
    build_futures_stack_plan,
    simulate_capital_efficient_stack_returns,
)
from src.execution.smart_order_router import SmartOrderRouter
from src.pipeline import market_data_loader


def test_symbol_utils_ssot_and_rp_ref_mock_compat() -> None:
    assert market_data_loader._MARKET_SUFFIX_MAP is _MARKET_SUFFIX_MAP
    assert market_data_loader.format_canonical_yf_symbol("2330", "TAIWAN_TWSE") == "2330.TW"
    assert market_data_loader.format_canonical_yf_symbol("BRK.B", "SP500") == "BRK-B"
    assert market_data_loader.format_canonical_yf_symbol("700", "HKEX") == "0700.HK"
    assert market_data_loader.format_canonical_yf_symbol("005930", "KOSPI") == "005930.KS"
    # Unknown non-empty market must NOT silently append .KS to bare digits
    assert format_canonical_yf_symbol("2330", "UNKNOWN_MKT") == "2330"

    # Verify @patch("src.run_pipeline._MARKET_SUFFIX_MAP", ...) still overrides market_data_loader
    import src.run_pipeline  # noqa: F401

    custom_map = dict(_MARKET_SUFFIX_MAP, TEST_MKT=".XX")
    with patch("src.run_pipeline._MARKET_SUFFIX_MAP", custom_map):
        assert market_data_loader.format_canonical_yf_symbol("ABC", "TEST_MKT") == "ABC.XX"


@pytest.mark.parametrize(
    ("symbol", "market", "expected"),
    [
        ("2330", "TAIWAN_TWSE", "2330.TW"),
        ("2330.TW", "TAIWAN_TWSE", "2330.TW"),
        ("2330.TW", None, "2330.TW"),
        ("600519", "CHINA_SSE", "600519.SS"),
        ("000001", "CHINA_SZSE", "000001.SZ"),
        ("7203.T", "JAPAN_TSE", "7203.T"),
        ("7203.T", None, "7203.T"),
        ("0700.HK", "HKEX", "0700.HK"),
        ("700", "HKEX", "0700.HK"),
        ("VOD.L", "UK_LSE", "VOD.L"),
        ("VOD.L", None, "VOD.L"),
        ("MC", "FRANCE_CAC", "MC.PA"),
        ("VNM", "VIETNAM_HOSE", "VNM.VN"),
        ("RY", "CANADA_TSX", "RY.TO"),
        ("BRK.B", "SP500", "BRK-B"),
        ("BRK.B", "NASDAQ", "BRK-B"),
        ("005930", "KOSPI", "005930.KS"),
        ("068270", "KOSDAQ", "068270.KQ"),
        ("005930.KS", "KOSPI", "005930.KS"),
        ("AAPL", "SP500", "AAPL"),
        ("MSFT", "NASDAQ", "MSFT"),
    ],
)
def test_yf_ticker_global_markets(symbol: str, market: str | None, expected: str) -> None:
    assert earnings_data._yf_ticker(symbol, market) == expected


@pytest.mark.parametrize(
    ("symbol", "market", "expected_yf", "expect_dart"),
    [
        ("2330", "TAIWAN_TWSE", "2330.TW", False),
        ("2330.TW", None, "2330.TW", False),
        ("600519", "CHINA_SSE", "600519.SS", False),
        ("000001", "CHINA_SZSE", "000001.SZ", False),
        ("7203.T", None, "7203.T", False),
        ("0700.HK", None, "0700.HK", False),
        ("VOD.L", None, "VOD.L", False),
        ("MC", "FRANCE_CAC", "MC.PA", False),
        ("VNM", "VIETNAM_HOSE", "VNM.VN", False),
        ("RY", "CANADA_TSX", "RY.TO", False),
        ("BRK.B", "SP500", "BRK-B", False),
        ("005930", "KOSPI", "005930.KS", True),
        ("068270", "KOSDAQ", "068270.KQ", True),
        ("005930.KS", None, "005930.KS", True),
        ("005930", None, "005930.KS", True),
    ],
)
def test_fetch_fundamentals_is_kr_gate(
    symbol: str,
    market: str | None,
    expected_yf: str,
    expect_dart: bool,
) -> None:
    mock_dart = MagicMock()
    dart_df = pd.DataFrame({"revenue": [1.0]})
    mock_dart.fetch_fundamentals.return_value = dart_df
    yf_df = pd.DataFrame({"revenue": [2.0]})

    with (
        patch.object(earnings_data, "_get_global_dart_fetcher", return_value=mock_dart),
        patch.object(earnings_data, "_fetch_fundamentals_network", return_value=yf_df) as mock_net,
    ):
        res = earnings_data.fetch_fundamentals(symbol, market=market)

    if expect_dart:
        mock_dart.fetch_fundamentals.assert_called_once()
        mock_net.assert_not_called()
        assert res is dart_df
    else:
        mock_dart.fetch_fundamentals.assert_not_called()
        mock_net.assert_called_once_with(expected_yf)
        assert res is yf_df


def test_sor_krx_index_etfs_and_savings_bps_scaling() -> None:
    sor = SmartOrderRouter()

    # Known KRX index / sovereign bond ETFs qualify for STT-exempt futures routing
    for etf_sym, mkt, expected_contract in [
        ("069500.KS", "KOSPI", "KRX_KS200"),
        ("069500.KS", None, "KRX_KS200"),
        ("069500", "KOSPI", "KRX_KS200"),
        ("102110.KS", "KOSPI", "KRX_KS200"),
        ("278530.KS", "KOSPI", "KRX_KS200"),
        ("148070.KS", "KTB_10Y", "KRX_KTB10"),
        ("148070.KS", None, "KRX_KTB10"),
    ]:
        r = sor.select_optimal_execution_vehicle(etf_sym, market=mkt, order_notional_usd=50_000.0)
        assert r["vehicle_type"] == "KRX_FUTURES_STT_EXEMPT"
        assert r["contract"] == expected_contract
        assert r["exempt_index_stt"] is True

    # Single KRW stocks stay KRX_SPOT with exempt_index_stt=False
    for single_sym, mkt in [("005930.KS", "KOSPI"), ("035720.KQ", "KOSDAQ"), ("005930", "KOSPI")]:
        r = sor.select_optimal_execution_vehicle(single_sym, market=mkt, order_notional_usd=50_000.0)
        assert r["vehicle_type"] == "KRX_SPOT"
        assert r["exempt_index_stt"] is False

    # Disabling prefer_futures_repo or exempt_index_stt keeps ETF on spot
    r_no_fut = sor.select_optimal_execution_vehicle("069500.KS", market="KOSPI", prefer_futures_repo=False)
    assert r_no_fut["vehicle_type"] == "KRX_SPOT"
    assert r_no_fut["exempt_index_stt"] is False
    r_no_stt = sor.select_optimal_execution_vehicle("069500.KS", market="KOSPI", exempt_index_stt=False)
    assert r_no_stt["vehicle_type"] == "KRX_SPOT"
    assert r_no_stt["exempt_index_stt"] is False

    # Apples-to-apples savings_bps scaling in GROSS_NOTIONAL_REPO mode
    r_145 = sor.select_optimal_execution_vehicle("SPY", market="SP500", order_notional_usd=100_000.0, gross_leverage=1.45)
    assert r_145["estimated_roll_per_debt_bps"] == pytest.approx(6.0 * 1.45 / 0.45, abs=0.01)
    assert r_145["estimated_annual_savings_bps"] == pytest.approx(75.0 - (25.0 + 6.0 * 1.45 / 0.45), abs=0.01)

    r_120 = sor.select_optimal_execution_vehicle("SPY", market="SP500", order_notional_usd=100_000.0, gross_leverage=1.20)
    assert r_120["estimated_annual_savings_bps"] == pytest.approx(75.0 - (25.0 + 6.0 * 1.20 / 0.20), abs=0.01)
    assert r_120["estimated_annual_savings_bps"] < r_145["estimated_annual_savings_bps"]

    r_100 = sor.select_optimal_execution_vehicle("SPY", market="SP500", order_notional_usd=100_000.0, gross_leverage=1.0)
    assert r_100["estimated_roll_per_debt_bps"] == 0.0
    assert r_100["estimated_annual_savings_bps"] == 0.0

    # DEBT_ONLY_REPO legacy contract preserved
    r_debt = sor.select_optimal_execution_vehicle(
        "SPY",
        market="SP500",
        order_notional_usd=100_000.0,
        repo_spread_bps=sor.INSTITUTIONAL_FUTURES_REPO_SPREAD_BPS,
        gross_financing_mode=False,
    )
    assert r_debt["estimated_annual_savings_bps"] == pytest.approx(54.0)


def test_futures_stack_router_no_roll_cost_when_unlevered() -> None:
    plan_1x = build_futures_stack_plan(
        target_weights={"SP500": 0.60, "IEF": 0.40},
        reference_prices={"SP500": 6000.0, "IEF": 95.0},
        nav_krw=300_000_000.0,
        usdkrw=1400.0,
        as_of=date(2026, 1, 10),
    )
    assert plan_1x["total_gross_weight"] == pytest.approx(1.0)
    assert plan_1x["est_futures_stack_drag_bps_yr"] == 0.0
    assert plan_1x["est_annual_drag_savings_bps"] == 0.0

    plan_lev = build_futures_stack_plan(
        target_weights={"SP500": 0.90, "IEF": 0.55},
        reference_prices={"SP500": 6000.0, "IEF": 95.0},
        nav_krw=300_000_000.0,
        usdkrw=1400.0,
        as_of=date(2026, 1, 10),
    )
    assert plan_lev["est_futures_stack_drag_bps_yr"] > 0.0

    idx = pd.bdate_range("2025-01-01", periods=252)
    rp = pd.Series(0.0003, index=idx)
    rf = pd.Series(0.03 / 252.0, index=idx)

    sim_1x = simulate_capital_efficient_stack_returns(
        rp, pd.Series(1.0, index=idx), rf, mode="futures_repo", roll_bps_yr=15.0, cost_mult=1.0
    )
    assert sim_1x["total_drag_bps"] == 0.0
    assert sim_1x["returns"].iloc[10] == pytest.approx(rp.iloc[10] + rf.iloc[9])

    sim_sub = simulate_capital_efficient_stack_returns(
        rp, pd.Series(0.8, index=idx), rf, mode="futures_repo", roll_bps_yr=15.0, cost_mult=1.0
    )
    assert sim_sub["total_drag_bps"] == 0.0

    sim_lev = simulate_capital_efficient_stack_returns(
        rp, pd.Series(1.45, index=idx), rf, mode="futures_repo", roll_bps_yr=15.0, repo_spread_bps_yr=25.0, cost_mult=1.0
    )
    expected_ann_bps = 0.45 * 25.0 + 1.45 * 15.0
    assert sim_lev["total_drag_bps"] == pytest.approx(expected_ann_bps, abs=0.1)
