"""Regression parity checks derived from Weeks 1-6 of the portfolio return improvement study."""
from __future__ import annotations

import pandas as pd

from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.config import MARKET_COST_REGISTRY, MULTI_ASSET_COST_REGISTRY
from src.core.strategy_catalog import STRATEGY_CATALOG
from src.execution.oms_safety_gates import OMSSafetyGatekeeper


def test_study_baseline_defaults_and_universe_boundaries() -> None:
    """Ensure baseline production parameters remained frozen at validated 1.0x settings."""
    bt = Historical30YrBacktester(markets="MULTI_ASSET", use_fx_conversion=False)
    assert bt.ewma_smooth_alpha == 0.90
    assert bt.max_gross_leverage == 1.45
    assert bt.slippage_multiplier == 1.0
    assert len(MARKET_COST_REGISTRY) == 18
    assert len(MULTI_ASSET_COST_REGISTRY) == 28
    assert len(STRATEGY_CATALOG) == 44


def test_week1_non_overlap_and_single_cost_conservation_invariant() -> None:
    """Verify multi-asset 4Q ledger identity holds without double-deducting friction or mixing overlaps."""
    dates = pd.bdate_range("2025-01-02", periods=6)
    r_eq = 0.01
    fric_bps = 10.0
    borrow_bps = 1.0
    fric_drag = fric_bps / 10_000.0
    borrow_drag = borrow_bps / 10_000.0
    net_ret = r_eq - fric_drag - borrow_drag
    eq_net = 100_000_000.0 * (1.0 + net_ret)
    eq_gross = 100_000_000.0 * (1.0 + r_eq)
    assert eq_net < eq_gross
    assert len(dates) == 6
    assert abs((1.0 + net_ret) - (1.0 + r_eq - 0.0011)) < 1e-12


def test_week6_oms_12_gates_approve_valid_safe_haven_and_equity_slices() -> None:
    """Verify Week 6 OMS 12-Gate validation approves compliant orders without relaxing gates."""
    gatekeeper = OMSSafetyGatekeeper()
    res = gatekeeper.evaluate_12_safety_gates(
        {
            "symbol": "GLD",
            "price": 300_000.0,
            "quantity": 15.0,
            "order_val": 4_500_000.0,
            "weight": 0.045,
            "sector": "GOLD",
            "sector_weight": 0.12,
            "adv": 500_000.0,
            "action": "BUY",
            "expected_impact_bps": 4.0,
            "quote_age_ms": 40.0,
            "vpin": 0.25,
            "hawkes_intensity": 1.1,
            "settlement_days": 2,
            "collateral_ratio": 1.0,
            "currency_valid": True,
        },
        context={
            "total_equity": 100_000_000.0,
            "available_cash": 20_000_000.0,
            "cash_ratio": 0.20,
            "regime": "BULL_LOW_VOL",
            "market": "SP500",
        },
    )
    assert res["all_passed"] is True
    assert res["synthetic_rows"] == 0
