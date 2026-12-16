"""Tests for multi-country global Stock Universe expansion and causal FX conversion."""

from __future__ import annotations

from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from src.backtest.historical_stock_universe_backtester import (
    HistoricalStockUniverseBacktester,
    _resolve_causal_fx_rate,
    _resolve_causal_fx_to_usd,
    compute_cross_sectional_factor_scores,
)
from src.backtest.historical_stock_universe_pipeline import (
    FX_USD_TICKER_SPEC,
    GLOBAL_MARKETS,
    HistoricalStockUniversePipeline,
    MultiStockPanel,
    PointInTimeStockUniverse,
    StockListingMetadata,
    TARGET_MARKETS,
    _DEFAULT_CACHE_DIR,
    get_symbol_currency,
)


def _make_multicurrency_panel() -> MultiStockPanel:
    dates = pd.bdate_range("2024-01-02", periods=30)
    # 1 USD = 1000 KRW -> rises +10% to 1100 on last day; 1 JPY = 10 KRW -> falls -10% to 9 KRW
    usdkrw = np.full(len(dates), 1000.0)
    usdkrw[-1] = 1100.0
    jpykrw = np.full(len(dates), 10.0)
    jpykrw[-1] = 9.0
    fx_df = pd.DataFrame(
        {
            "USD": np.ones(len(dates)),
            "KRW": 1.0 / usdkrw,
            "JPY": jpykrw / usdkrw,
        },
        index=dates,
    )

    syms = ["AAPL", "7203.T", "005930"]
    meta_specs = [
        ("AAPL", "SP500", "Technology", "USD"),
        ("7203.T", "JAPAN_TSE", "Consumer Discretionary", "JPY"),
        ("005930", "KOSPI", "Technology", "KRW"),
    ]
    prices = {
        "AAPL": pd.DataFrame(
            {"open": 100.0, "high": 102.0, "low": 99.0, "close": 100.0, "volume": 1e6},
            index=dates,
        ),
        "7203.T": pd.DataFrame(
            {"open": 1000.0, "high": 1020.0, "low": 990.0, "close": 1000.0, "volume": 1e6},
            index=dates,
        ),
        "005930": pd.DataFrame(
            {"open": 50000.0, "high": 51000.0, "low": 49500.0, "close": 50000.0, "volume": 1e6},
            index=dates,
        ),
    }
    reg = {
        s: StockListingMetadata(
            symbol=s, name=s, market=m, sector=sec, listing_date=dates[0], currency=ccy,
        )
        for s, m, sec, ccy in meta_specs
    }
    return MultiStockPanel(
        dates=dates,
        symbols=syms,
        price_tensor=prices,
        adv_matrix=pd.DataFrame({"AAPL": 1e8, "7203.T": 1e9, "005930": 5e10}, index=dates),
        sector_map={s: sec for s, _, sec, _ in meta_specs},
        market_map={s: m for s, m, _, _ in meta_specs},
        fundamentals_panel={},
        delisting_registry=reg,
        currency_map={s: ccy for s, _, _, ccy in meta_specs},
        fx_matrix=fx_df,
    )


def test_global_universe_registers_multiple_countries_and_currencies() -> None:
    universe = PointInTimeStockUniverse()
    core = set(universe.get_core_symbols())
    all_syms = set(universe.get_all_symbols())
    assert len(core) == 106
    assert len(all_syms) >= 220

    expected_markets = {
        "JAPAN_TSE": ("7203.T", "JPY"),
        "EUROPE_STOXX": ("SAP.DE", "EUR"),
        "HKEX": ("0700.HK", "HKD"),
        "CHINA_SSE": ("600519.SS", "CNY"),
        "CHINA_SZSE": ("300750.SZ", "CNY"),
        "TAIWAN_TWSE": ("2330.TW", "TWD"),
        "INDIA_NSE": ("RELIANCE.NS", "INR"),
        "AUSTRALIA_ASX": ("BHP.AX", "AUD"),
        "CANADA_TSX": ("RY.TO", "CAD"),
        "SINGAPORE_SGX": ("D05.SI", "SGD"),
        "BRAZIL_B3": ("VALE3.SA", "BRL"),
        "VIETNAM_HOSE": ("VCB.VN", "VND"),
    }
    for mkt, (sample_sym, exp_ccy) in expected_markets.items():
        syms_m = universe.get_all_symbols(mkt)
        assert sample_sym in syms_m, f"{sample_sym} missing from {mkt}"
        meta = universe.get_listing_metadata(sample_sym)
        assert meta is not None and meta.currency == exp_ccy

    # Multi-currency Europe checks
    assert get_symbol_currency("AZN.L", "EUROPE_STOXX") == "GBP"
    assert get_symbol_currency("NESN.SW", "EUROPE_STOXX") == "CHF"
    assert get_symbol_currency("SAP.DE", "EUROPE_STOXX") == "EUR"
    assert universe.get_listing_metadata("AZN.L").currency == "GBP"
    assert universe.get_listing_metadata("NESN.SW").currency == "CHF"


def test_fx_return_compounding_and_backtest_accounting() -> None:
    panel = _make_multicurrency_panel()
    krw_rets = panel.get_returns_matrix(horizon=1, base_currency="KRW")
    last_dt = panel.dates[-1]
    assert krw_rets.at[last_dt, "AAPL"] == pytest.approx(0.10, abs=1e-12)
    assert krw_rets.at[last_dt, "7203.T"] == pytest.approx(-0.10, abs=1e-12)
    assert krw_rets.at[last_dt, "005930"] == pytest.approx(0.0, abs=1e-12)

    # Non-KRW base currency (USD): USD/USD = 0%, JPY/USD goes (9/1100)/(10/1000) - 1 = 9/11 - 1
    usd_rets = panel.get_returns_matrix(horizon=1, base_currency="USD")
    assert usd_rets.at[last_dt, "AAPL"] == pytest.approx(0.0, abs=1e-12)
    assert usd_rets.at[last_dt, "7203.T"] == pytest.approx(9.0 / 11.0 - 1.0, abs=1e-12)
    assert usd_rets.at[last_dt, "005930"] == pytest.approx(1000.0 / 1100.0 - 1.0, abs=1e-12)

    # Full backtest holding 50% AAPL (USD) + 50% 005930 (KRW) in KRW -> +5% FX gain on final day
    bt = HistoricalStockUniverseBacktester(
        pipeline=Mock(get_synthetic_row_count=lambda: 0),
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        stop_loss_pct=0.0,
        trailing_stop_pct=0.0,
        risk_free_rate=0.0,
        strict_pit=False,
        base_currency="KRW",
        use_fx_conversion=True,
    )
    bt._panel = panel
    bt.classify_2d_regime = Mock(return_value=("BULL_LOW_VOL", False, {}))
    bt.allocate_portfolio = Mock(return_value=({}, {"AAPL": 0.5, "005930": 0.5}, 1.0, 0.0))
    res = bt.run_backtest()
    assert res.summary["fx_conversion_enabled"] is True
    assert res.daily_returns.iloc[-1] == pytest.approx(0.05, abs=1e-12)
    assert res.summary["fx_return_contribution_pct"] == pytest.approx(5.0, abs=1e-6)
    assert res.summary["local_equity_return_pct"] == pytest.approx(0.0, abs=1e-6)


def test_causal_fx_rate_blocks_future_leakage() -> None:
    panel = _make_multicurrency_panel()
    dates = panel.dates
    query_dt = dates[-2]
    # Mutate future FX on dates[-1] (also mutate dates[-2] for factor/execution strictly < query_dt)
    rate_before = _resolve_causal_fx_rate(panel, "AAPL", query_dt, base_currency="KRW")
    panel.fx_matrix.loc[dates[-2:], "KRW"] = 1.0 / 2500.0
    rate_after = _resolve_causal_fx_rate(panel, "AAPL", query_dt, base_currency="KRW")
    assert rate_before == pytest.approx(1000.0, abs=1e-9)
    assert rate_after == pytest.approx(1000.0, abs=1e-9)

    usd_before = _resolve_causal_fx_to_usd(panel, "JPY", dates[-1])
    panel.fx_matrix.loc[dates[-1], "JPY"] = 0.05
    usd_after = _resolve_causal_fx_to_usd(panel, "JPY", dates[-1])
    assert usd_before == usd_after


def test_currency_invariance_of_size_and_amihud_factors() -> None:
    dates = pd.bdate_range("2024-01-02", periods=30)
    fx_df = pd.DataFrame({"USD": 1.0, "KRW": 1.0 / 1300.0}, index=dates)
    # Identical economic firm quoted in USD ($100 * 1e6 vol, shares=1e8 -> mcap $10B) vs KRW (x1300)
    bar_usd = pd.DataFrame({
        "open": 100.0, "high": 102.0, "low": 98.0, "close": np.linspace(95.0, 105.0, len(dates)),
        "volume": 1e6, "market_cap": 1e10,
    }, index=dates)
    bar_krw = pd.DataFrame({
        "open": 130000.0, "high": 132600.0, "low": 127400.0, "close": np.linspace(95.0, 105.0, len(dates)) * 1300.0,
        "volume": 1e6, "market_cap": 1e10 * 1300.0,
    }, index=dates)
    reg = {
        "FIRM_USD": StockListingMetadata("FIRM_USD", "FIRM_USD", "SP500", "Technology", dates[0], currency="USD"),
        "FIRM_KRW": StockListingMetadata("FIRM_KRW", "FIRM_KRW", "KOSPI", "Technology", dates[0], currency="KRW"),
    }
    panel = MultiStockPanel(
        dates=dates,
        symbols=["FIRM_USD", "FIRM_KRW"],
        price_tensor={"FIRM_USD": bar_usd, "FIRM_KRW": bar_krw},
        adv_matrix=pd.DataFrame({"FIRM_USD": 1e8, "FIRM_KRW": 1.3e11}, index=dates),
        sector_map={"FIRM_USD": "Technology", "FIRM_KRW": "Technology"},
        market_map={"FIRM_USD": "SP500", "FIRM_KRW": "KOSPI"},
        fundamentals_panel={},
        delisting_registry=reg,
        currency_map={"FIRM_USD": "USD", "FIRM_KRW": "KRW"},
        fx_matrix=fx_df,
    )
    scores_df = compute_cross_sectional_factor_scores(panel, dates[-1]).set_index("symbol")
    assert scores_df.at["FIRM_USD", "factor_neutralized_score"] == pytest.approx(
        scores_df.at["FIRM_KRW", "factor_neutralized_score"], abs=1e-9
    )
    assert scores_df.at["FIRM_USD", "microstructure_score"] == pytest.approx(
        scores_df.at["FIRM_KRW", "microstructure_score"], abs=1e-9
    )


def test_real_global_cache_loads_zero_synthetic_when_present() -> None:
    fx_cache = _DEFAULT_CACHE_DIR / "fx_rates_30yr.parquet"
    if not fx_cache.is_file():
        pytest.skip("Global Parquet cache not populated locally")
    pipe = HistoricalStockUniversePipeline(strict_pit=True)
    panel = pipe.load_30year_stock_universe_panel(
        start_date="2020-01-01",
        end_date="2024-12-31",
        markets=GLOBAL_MARKETS,
        symbols_per_market=1000,
    )
    assert pipe.get_synthetic_row_count() == 0
    assert panel.fx_matrix is not None and not panel.fx_matrix.empty
    for ccy in FX_USD_TICKER_SPEC:
        assert ccy in panel.fx_matrix.columns
    assert set(TARGET_MARKETS).issubset(set(panel.market_map.values()))
    for intl in ("JAPAN_TSE", "EUROPE_STOXX", "HKEX", "CHINA_SSE", "TAIWAN_TWSE", "INDIA_NSE"):
        assert intl in set(panel.market_map.values())
    assert len(pipe.universe.get_all_symbols("INDIA_NSE")) >= 25


def test_cost_aware_alpha_hurdle_and_turnover_defaults() -> None:
    bt = HistoricalStockUniverseBacktester()
    assert bt.turnover_threshold_pct == pytest.approx(0.040)
    assert bt.leland_gamma == pytest.approx(2.4)
    assert bt.enable_cost_aware_alpha is True
    assert bt.turnover_optimizer.gamma == pytest.approx(2.4)

    mock_panel = Mock(
        market_map={
            "US_NEW": "SP500",
            "KR_NEW": "KOSPI",
            "TW_NEW": "TAIWAN_TWSE",
            "TW_HELD_UP": "TAIWAN_TWSE",
            "TW_HELD_DN": "TAIWAN_TWSE",
        }
    )
    raw_scores = {
        "US_NEW": 0.60,
        "KR_NEW": 0.60,
        "TW_NEW": 0.60,
        "TW_HELD_UP": 0.60,
        "TW_HELD_DN": 0.60,
    }
    trend_dict = {
        "US_NEW": True,
        "KR_NEW": True,
        "TW_NEW": True,
        "TW_HELD_UP": True,
        "TW_HELD_DN": False,
    }
    rank_scores = bt._build_cost_aware_rank_scores(
        raw_scores, {"TW_HELD_UP": 0.04, "TW_HELD_DN": 0.04}, trend_dict, mock_panel
    )

    # Low-cost US entry incurs zero rank hurdle; high-STT EM entries pay steeper rank hurdles
    assert rank_scores["US_NEW"] == pytest.approx(0.60, abs=1e-9)
    assert rank_scores["TW_NEW"] < rank_scores["KR_NEW"] < rank_scores["US_NEW"]
    assert 0.0 <= rank_scores["TW_NEW"] <= 1.0
    # Held position receives persistence uplift ONLY when above SMA200 trend filter
    assert rank_scores["TW_HELD_UP"] > 0.625
    assert rank_scores["TW_HELD_DN"] == pytest.approx(0.60, abs=1e-9)

    bt_off = HistoricalStockUniverseBacktester(enable_cost_aware_alpha=False)
    rank_off = bt_off._build_cost_aware_rank_scores(
        raw_scores, {"TW_HELD_UP": 0.04, "TW_HELD_DN": 0.04}, trend_dict, mock_panel
    )
    assert rank_off["US_NEW"] == pytest.approx(0.60, abs=1e-9)
    assert rank_off["TW_NEW"] == pytest.approx(0.60, abs=1e-9)
    assert rank_off["TW_HELD_UP"] == pytest.approx(0.625, abs=1e-9)
    assert rank_off["TW_HELD_DN"] == pytest.approx(0.60, abs=1e-9)
