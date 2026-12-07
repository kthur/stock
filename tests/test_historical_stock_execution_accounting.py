"""Regression tests for the 30-year execution and accounting loop."""

from unittest.mock import Mock

import pandas as pd
import pytest

from src.backtest.historical_stock_universe_backtester import HistoricalStockUniverseBacktester
from src.backtest.historical_stock_universe_pipeline import MultiStockPanel, StockListingMetadata


def _run(prices, *, delisted=None, allocation=None, stop_loss=0.0):
    dates = pd.bdate_range("2024-01-02", periods=len(next(iter(prices.values()))))
    frames = {
        symbol: pd.DataFrame({"close": values}, index=dates).dropna()
        for symbol, values in prices.items()
    }
    registry = {}
    if delisted:
        registry[delisted] = StockListingMetadata(
            symbol=delisted, name=delisted, market="SP500", sector="Industrials",
            listing_date=dates[0], delisting_date=dates[-1], terminal_loss_pct=-0.5,
        )
    panel = MultiStockPanel(
        dates=dates, symbols=list(prices), price_tensor=frames,
        adv_matrix=pd.DataFrame(1e9, index=dates, columns=list(prices)),
        sector_map={}, market_map={}, fundamentals_panel={}, delisting_registry=registry,
    )
    engine = HistoricalStockUniverseBacktester(
        pipeline=Mock(get_synthetic_row_count=lambda: 0),
        start_date=str(dates[0].date()), end_date=str(dates[-1].date()),
        stop_loss_pct=stop_loss, trailing_stop_pct=0.0, risk_free_rate=0.0, strict_pit=False,
    )
    engine._panel = panel
    engine.classify_2d_regime = Mock(return_value=("BEAR_LOW_VOL", False, {}))
    engine.allocate_portfolio = Mock(return_value=({}, allocation, sum(allocation.values()), 0.0))
    return engine.run_backtest(), dates


def test_holdings_drift_and_delisting_reconcile_to_equity():
    result, dates = _run(
        {"A": [100, 100, 120, 120, None], "B": [100, 100, 100, 110, 110]},
        delisted="A", allocation={"A": 0.4, "B": 0.4},
    )
    assert result.equity_curve.loc[dates[-2]] == pytest.approx(112e6)
    assert result.equity_curve.iloc[-1] == pytest.approx(88e6)
    assert result.daily_returns.iloc[-1] == pytest.approx(-24 / 112)
    assert result.equity_curve.pct_change().dropna().tolist() == pytest.approx(result.daily_returns.tolist())


def test_stop_executes_at_next_available_close_and_includes_gap_pnl():
    result, dates = _run(
        {"A": [100, 100, 90, None, 80, 120], "B": [100, 100, 100, 100, 100, 100]},
        allocation={"A": 0.4}, stop_loss=0.06,
    )
    assert result.turnover_series.loc[dates[2]] == 0.0
    assert result.turnover_series.loc[dates[3]] == 0.0
    assert result.friction_series.loc[dates[4]] > 0.0
    assert result.equity_curve.loc[dates[4]] == pytest.approx(92e6 - result.friction_series.loc[dates[4]])
    assert result.daily_returns.iloc[-1] == pytest.approx(0.0)


def test_rebalance_reserves_fees_and_does_not_fill_without_a_close():
    dates = pd.bdate_range("2024-01-02", periods=2)
    panel = MultiStockPanel(
        dates=dates, symbols=["A", "B"],
        price_tensor={
            "A": pd.DataFrame({"close": [100.0, 100.0]}, index=dates),
            "B": pd.DataFrame({"close": [100.0]}, index=dates[:1]),
        },
        adv_matrix=pd.DataFrame(1e9, index=dates, columns=["A", "B"]),
        sector_map={"A": "Industrials", "B": "Utilities"},
        market_map={}, fundamentals_panel={}, delisting_registry={},
    )
    engine = HistoricalStockUniverseBacktester(
        pipeline=Mock(), strict_pit=False, max_stock_weight=1.0, max_sector_weight=1.0,
    )
    weights, _, fees_bps = engine._execute_rebalance_orders(
        target_weights={"A": 1.0}, current_weights={"B": 0.2},
        date=dates[-1], portfolio_value=1e8, panel=panel, locked_symbols=set(), cash_limit=8e7,
    )
    assert weights["B"] == pytest.approx(0.2)
    assert fees_bps > 0.0
    assert weights["A"] < 0.8
    assert weights["A"] + weights["B"] + fees_bps / 1e4 <= 1.0 + 1e-10


def test_stock_merger_values_share_consideration_at_effective_close():
    dates = pd.to_datetime(["2008-05-29", "2008-05-30", "2008-06-02"])
    meta = StockListingMetadata(
        symbol="BSC", name="Bear Stearns", market="SP500", sector="Financials",
        listing_date=dates[0], delisting_date=dates[1],
        merger_acquirer="JPM", merger_share_ratio=0.21753,
    )
    panel = Mock(price_tensor={
        "BSC": pd.DataFrame({"unadjusted_close": [10.0, 1.0]}, index=dates[:2]),
        "JPM": pd.DataFrame({"unadjusted_close": [42.0, 45.0, 100.0]}, index=dates),
    })
    settle = HistoricalStockUniverseBacktester._delisting_value_multiplier
    assert settle("BSC", meta, panel, dates[0]) == pytest.approx(0.21753 * 45 / 10)
    panel.price_tensor["JPM"] = panel.price_tensor["JPM"].drop(index=dates[1])
    with pytest.raises(ValueError, match="valid unadjusted close"):
        settle("BSC", meta, panel, dates[0])


def test_pit_filing_availability_and_older_amendment():
    from src.backtest.historical_stock_universe_pipeline import align_fundamentals_causally

    dates = pd.date_range("2008-04-01", "2008-08-06", freq="D")
    prices = pd.DataFrame({"close": 100.0, "revenue": 999.0}, index=dates)
    statements = pd.DataFrame({
        "date": ["2007-12-31", "2008-03-31", "2007-12-31", "2008-03-31"],
        "date_available": ["2008-04-03", "2008-05-03", "2008-06-03", "2008-08-03"],
        "filed_at": ["2008-04-02T17:00:00", "2008-05-02T17:00:00", "2008-06-02T17:00:00", "2008-08-02T17:00:00"],
        "revenue": [10.0, 20.0, 15.0, 22.0],
    })
    result = align_fundamentals_causally(prices, statements)
    assert pd.isna(result.at[pd.Timestamp("2008-04-02"), "revenue"])
    assert result.at[pd.Timestamp("2008-04-03"), "revenue"] == 10.0
    assert result.at[pd.Timestamp("2008-06-03"), "revenue"] == 20.0
    assert result.at[pd.Timestamp("2008-08-03"), "revenue"] == 22.0
