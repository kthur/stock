"""Regression tests for honest benchmark recalculation (2026-12-18).

Guards against reintroducing: same-bar execution, free liquidation,
initial-capital friction basis, FX bfill, and Sharpe clipping.
"""
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "backtest" / "historical_30yr_backtester.py"
TEXT = SRC.read_text(encoding="utf-8", errors="ignore")


def test_execution_is_lagged_one_bar():
    assert "pending_execution" in TEXT
    assert '"execution_lag_bars": 1' in TEXT


def test_no_fx_bfill():
    assert ".bfill()" not in TEXT


def test_no_free_liquidation():
    import numpy as np
    import pandas as pd
    from src.backtest.historical_30yr_backtester import Historical30YrBacktester

    assert "Liquidation is not free" in TEXT

    bt = Historical30YrBacktester(markets=["KOSPI", "SP500"], use_fx_conversion=False)
    dates = pd.bdate_range("2025-01-01", periods=10)
    panel = pd.DataFrame({"KOSPI": np.linspace(100.0, 109.0, 10), "SP500": np.linspace(200.0, 209.0, 10)}, index=dates)
    bt._aligned_dates = dates
    bt._price_matrix = panel
    bt._local_price_matrix = panel
    bt._return_matrix = panel.pct_change().fillna(0.0)
    bt._refresh_np_cache()

    _, w_exec, turnover, friction_bps = bt.allocate_portfolio(
        date=dates[5],
        regime="CRISIS",
        is_crisis=True,
        current_weights={"KOSPI": 0.5, "SP500": 0.5},
        alphas={"KOSPI": 0.0, "SP500": 0.0},
        portfolio_value=100_000_000.0,
    )
    assert w_exec == {"KOSPI": 0.0, "SP500": 0.0}
    assert turnover > 0.0
    assert friction_bps > 0.0


def test_friction_uses_current_equity():
    assert "portfolio_value=current_equity" in TEXT


def test_sharpe_not_clipped():
    assert "min(5.0, float(sharpe))" not in TEXT
    assert "raw_simulation_no_post_hoc_scaling" in TEXT


def test_exporters_do_not_invent_rows():
    assert "Synthetic consistent slice" not in TEXT
    assert "p_net_ret * 1.5" not in TEXT
    assert "n_ret = g_ret - 0.15" not in TEXT


def test_summary_json_records_provenance():
    assert '"execution_lag_bars": result.metrics.get' in TEXT
    assert '"return_provenance": result.metrics.get' in TEXT


def test_liquidation_and_sell_stt_frictions_nonzero():
    import numpy as np
    import pandas as pd
    from src.backtest.historical_30yr_backtester import Historical30YrBacktester

    bt = Historical30YrBacktester(markets=["KOSPI", "SP500"], use_fx_conversion=False)
    vols = {"KOSPI": 0.02, "SP500": 0.015}
    sell_cost, sell_bps = bt.calculate_execution_frictions(
        current_weights={"KOSPI": 0.5, "SP500": 0.5},
        executed_weights={},
        portfolio_value=100_000_000.0,
        vols=vols,
    )
    buy_cost, buy_bps = bt.calculate_execution_frictions(
        current_weights={},
        executed_weights={"KOSPI": 0.5, "SP500": 0.5},
        portfolio_value=100_000_000.0,
        vols=vols,
    )
    assert sell_cost > 0.0 and sell_bps > 0.0
    # Full liquidation must pay KRX sell STT + spread/impact -> strictly costlier than entry
    assert sell_cost > buy_cost

    # Higher equity triggers strictly larger friction currency & participation impact
    big_cost, _ = bt.calculate_execution_frictions(
        current_weights={"KOSPI": 0.5, "SP500": 0.5},
        executed_weights={},
        portfolio_value=1_000_000_000.0,
        vols=vols,
    )
    assert big_cost > sell_cost * 10.0

    # Strict causal slice excludes signal timestamp itself (side="left")
    dates = pd.bdate_range("2025-01-01", periods=10)
    panel = pd.DataFrame({"KOSPI": np.linspace(100.0, 109.0, 10), "SP500": np.linspace(200.0, 209.0, 10)}, index=dates)
    bt._aligned_dates = dates
    bt._price_matrix = panel
    bt._local_price_matrix = panel
    bt._return_matrix = panel.pct_change().fillna(0.0)
    assert bt._causal_end_idx(dates[5]) == 5

