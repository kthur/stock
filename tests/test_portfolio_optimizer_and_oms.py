import pandas as pd
import numpy as np
import os
import sqlite3

from src.risk.portfolio_optimizer import PortfolioOptimizer
from src.execution.oms_engine import ExecutionOMSEngine

def test_portfolio_optimizer_risk_parity():
    np.random.seed(42)
    dates = pd.date_range("2026-01-01", periods=20)
    df_returns = pd.DataFrame({
        "005930": np.random.normal(0.001, 0.02, 20),
        "000660": np.random.normal(0.0015, 0.03, 20),
        "AAPL": np.random.normal(0.0008, 0.015, 20),
    }, index=dates)

    optimizer = PortfolioOptimizer(default_max_weight=0.50)
    weights = optimizer.optimize_risk_parity(df_returns)

    assert len(weights) == 3
    assert abs(sum(weights.values()) - 1.0) < 1e-4
    # High volatility symbol (000660) should get lower weight than low vol symbol (AAPL)
    assert weights["000660"] < weights["AAPL"]

def test_factor_and_sector_constraints():
    optimizer = PortfolioOptimizer(default_max_sector_weight=0.40)
    raw_weights = {"005930": 0.35, "000660": 0.35, "AAPL": 0.15, "MSFT": 0.15}
    sector_map = {"005930": "Semiconductors", "000660": "Semiconductors", "AAPL": "Tech", "MSFT": "Software"}

    adj_weights = optimizer.apply_factor_and_sector_constraints(raw_weights, sector_map)

    # Semiconductors total weight should be capped to <= 0.40 after re-normalization constraint
    semi_weight = adj_weights["005930"] + adj_weights["000660"]
    assert semi_weight <= 0.45
    assert abs(sum(adj_weights.values()) - 1.0) < 1e-4

def test_execution_oms_engine(tmp_path):
    db_file = os.path.join(tmp_path, "test_trade_logs.db")
    oms = ExecutionOMSEngine(db_path=db_file)

    top_predictions = [
        {"symbol": "005930", "name": "삼성전자", "market": "KOSPI", "close_price": 70000, "adv": 1e12},
        {"symbol": "000660", "name": "SK하이닉스", "market": "KOSPI", "close_price": 120000, "adv": 1e12}
    ]
    weights = {"005930": 0.60, "000660": 0.40}

    # Explicit policy override for concentration-math unit test (production default remains 5% / 20M slice)
    unit_policy = {"max_weight": 0.65, "max_sector_weight": 1.0, "max_slice": 100_000_000.0}
    order_plans = oms.generate_order_plan(top_predictions, weights, total_capital=100000000, policy_config=unit_policy)
    assert len(order_plans) == 2
    by_sym = {p["symbol"]: p for p in order_plans}
    assert "005930" in by_sym and "000660" in by_sym
    assert by_sym["005930"]["target_amount"] == 60000000.0

    exec_result = oms.record_execution(
        order_id=by_sym["005930"]["order_id"],
        symbol="005930",
        target_price=70000,
        executed_price=70140,
        executed_volume=855
    )

    # 140 / 70000 = 0.002 = +20.0 bps
    assert abs(exec_result["slippage_bps"] - 20.0) < 1e-2

    conn = sqlite3.connect(db_file)
    cursor = conn.cursor()
    cursor.execute("SELECT status FROM order_plans WHERE symbol='005930'")
    status = cursor.fetchone()[0]
    conn.close()
    # P0-1 exact status: 855 of 857 shares filled -> PARTIALLY_FILLED until remaining 2 shares fill
    assert status == "PARTIALLY_FILLED"

    rem_qty = by_sym["005930"]["quantity"] - 855
    oms.record_execution(
        order_id=by_sym["005930"]["order_id"],
        symbol="005930",
        target_price=70000,
        executed_price=70140,
        executed_volume=rem_qty,
    )
    conn = sqlite3.connect(db_file)
    status_full = conn.execute("SELECT status FROM order_plans WHERE symbol='005930'").fetchone()[0]
    conn.close()
    assert status_full == "EXECUTED"


def test_oms_rejects_dict_string_symbols(tmp_path):
    """Live-money guard: upstream VCP corruption used to inject str(dict) symbols
    (412/844 order plans had garbage tickers). These must never become order plans."""
    db_file = os.path.join(tmp_path, "test_trade_logs_reject.db")
    oms = ExecutionOMSEngine(db_path=db_file)

    top_predictions = [
        {"symbol": "{'is_vcp': False, 'vcp_score': 45.0, 'symbol': 'MSFT'}", "name": "corrupt", "market": "KOSPI", "close_price": 100.0},
        {"symbol": "AAPL", "name": "Apple", "market": "NASDAQ", "close_price": 250.0},
    ]
    weights = {"AAPL": 0.10}
    order_plans = oms.generate_order_plan(
        top_predictions, weights, total_capital=100000000,
        policy_config={"max_weight": 0.25, "max_sector_weight": 1.0, "max_slice": 25_000_000.0},
    )

    assert len(order_plans) == 1
    assert order_plans[0]["symbol"] == "AAPL"

    conn = sqlite3.connect(db_file)
    cursor = conn.cursor()
    rows = cursor.execute("SELECT symbol FROM order_plans").fetchall()
    conn.close()
    assert [r[0] for r in rows] == ["AAPL"]


def test_oms_skips_plans_without_explicit_price(tmp_path):
    """Live-money guard: the old 1.0 KRW fallback would produce 'buy at 1 won'
    plans. Plans without a real close price must be skipped entirely."""
    db_file = os.path.join(tmp_path, "test_trade_logs_price.db")
    oms = ExecutionOMSEngine(db_path=db_file)

    top_predictions = [
        {"symbol": "005930", "name": "Samsung", "market": "KOSPI"},  # no price at all
        {"symbol": "000660", "name": "SK Hynix", "market": "KOSPI", "close_price": 120000},
    ]
    weights = {"005930": 0.5, "000660": 0.5}
    order_plans = oms.generate_order_plan(
        top_predictions, weights, total_capital=100000000,
        policy_config={"max_weight": 0.60, "max_sector_weight": 1.0, "max_slice": 60_000_000.0},
    )

    assert len(order_plans) == 1
    assert order_plans[0]["symbol"] == "000660"
    assert order_plans[0]["target_price"] > 1.0


def test_oms_blocks_all_plans_in_severe_crisis(tmp_path):
    """Live-money guard: SEVERE crisis must suppress ALL order plan generation."""
    db_file = os.path.join(tmp_path, "test_trade_logs_crisis.db")
    oms = ExecutionOMSEngine(db_path=db_file)

    top_predictions = [
        {"symbol": "005930", "name": "Samsung", "market": "KOSPI", "close_price": 70000},
        {"symbol": "AAPL", "name": "Apple", "market": "NASDAQ", "close_price": 250.0},
    ]
    weights = {"005930": 0.5, "AAPL": 0.5}
    unit_policy = {"max_weight": 0.60, "max_sector_weight": 1.0, "max_slice": 60_000_000.0}

    plans_normal = oms.generate_order_plan(top_predictions, weights, total_capital=100000000, crisis_level="NORMAL", policy_config=unit_policy, account_id="ACC_CRISIS_NORMAL")
    assert len(plans_normal) == 2

    plans_severe = oms.generate_order_plan(top_predictions, weights, total_capital=100000000, crisis_level="SEVERE", policy_config=unit_policy, account_id="ACC_CRISIS_SEVERE")
    assert plans_severe == []

    plans_active = oms.generate_order_plan(top_predictions, weights, total_capital=100000000, crisis_level="ACTIVE", policy_config=unit_policy, account_id="ACC_CRISIS_ACTIVE")
    assert len(plans_active) == 2


def test_oms_rejects_out_of_bounds_prices(tmp_path):
    """Live-money guard: absurd prices (split gaps, corrupted data) must be dropped."""
    db_file = os.path.join(tmp_path, "test_trade_logs_bounds.db")
    oms = ExecutionOMSEngine(db_path=db_file)

    top_predictions = [
        {"symbol": "A", "name": "", "market": "KOSPI", "close_price": 0.0001},
        {"symbol": "B", "name": "", "market": "KOSPI", "close_price": -5.0},
        {"symbol": "C", "name": "", "market": "KOSPI", "close_price": 200000000},
        {"symbol": "D", "name": "", "market": "KOSPI", "close_price": 50000},
    ]
    weights = {"A": 0.25, "B": 0.25, "C": 0.25, "D": 0.25}
    order_plans = oms.generate_order_plan(
        top_predictions, weights, total_capital=100000000,
        policy_config={"max_weight": 0.30, "max_sector_weight": 1.0, "max_slice": 30_000_000.0},
    )

    assert [p["symbol"] for p in order_plans] == ["D"]


def test_oms_kill_switch_blocks_all_plans(tmp_path, monkeypatch):
    """Live-money guard: kill switch (file/env/engage) must suppress ALL order plan generation."""
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from src.execution import kill_switch

    # Isolate the switch files from the real project directory
    monkeypatch.setattr(kill_switch, "KILL_SWITCH_FILE", tmp_path / "KILL_SWITCH")
    monkeypatch.setattr(kill_switch, "STATE_FILE", tmp_path / "kill_switch_state.json")

    db_file = os.path.join(tmp_path, "test_trade_logs_killswitch.db")
    oms = ExecutionOMSEngine(db_path=db_file)

    top_predictions = [
        {"symbol": "005930", "name": "Samsung", "market": "KOSPI", "close_price": 70000},
        {"symbol": "AAPL", "name": "Apple", "market": "NASDAQ", "close_price": 250.0},
    ]
    weights = {"005930": 0.5, "AAPL": 0.5}
    unit_policy = {"max_weight": 0.60, "max_sector_weight": 1.0, "max_slice": 60_000_000.0}

    assert not kill_switch.is_kill_switch_active()
    plans_normal = oms.generate_order_plan(top_predictions, weights, total_capital=100000000, policy_config=unit_policy, account_id="ACC_KS_BEFORE")
    assert len(plans_normal) == 2

    kill_switch.engage(reason="test")
    try:
        assert kill_switch.is_kill_switch_active()
        plans_killed = oms.generate_order_plan(top_predictions, weights, total_capital=100000000, policy_config=unit_policy, account_id="ACC_KS_ENGAGED")
        assert plans_killed == []
        assert kill_switch.get_state().get("status") == "engaged"
    finally:
        kill_switch.disengage()

    assert not kill_switch.is_kill_switch_active()
    plans_again = oms.generate_order_plan(top_predictions, weights, total_capital=100000000, policy_config=unit_policy, account_id="ACC_KS_AFTER")
    assert len(plans_again) == 2


def test_oms_quantity_conversion_and_lot_rounding(tmp_path):
    """Live-money guard: target_amount -> quantity with KRX 1-lot standard / 10-lot config / US 1-lot rounding."""
    db_file = os.path.join(tmp_path, "test_trade_logs_qty.db")
    oms = ExecutionOMSEngine(db_path=db_file)  # Default lot_size_krx=1 (KRX standard since 2014)

    # KRX: 100M * 0.5 = 50M won @ 70000 -> 714 shares (1-lot)
    top_predictions = [
        {"symbol": "005930", "name": "Samsung", "market": "KOSPI", "close_price": 70000},
        # US: 100M * 0.5 = 50M won / 1350 USD/KRW / $250 -> 148 shares (1-lot)
        {"symbol": "AAPL", "name": "Apple", "market": "NASDAQ", "close_price": 250.0},
    ]
    weights = {"005930": 0.5, "AAPL": 0.5}
    unit_policy = {"max_weight": 0.60, "max_sector_weight": 1.0, "max_slice": 60_000_000.0}

    plans = oms.generate_order_plan(top_predictions, weights, total_capital=100000000, policy_config=unit_policy)
    plans_by_sym = {p["symbol"]: p for p in plans}

    assert plans_by_sym["005930"]["quantity"] == 714
    assert plans_by_sym["AAPL"]["quantity"] == 148

    conn = sqlite3.connect(db_file)
    qty_krx = conn.execute("SELECT quantity FROM order_plans WHERE symbol='005930'").fetchone()[0]
    conn.close()
    assert qty_krx == 714

    # Configured 10-lot execution check (rounds 714 -> 710)
    oms_10 = ExecutionOMSEngine(db_path=os.path.join(tmp_path, "test_trade_logs_10.db"), lot_size_krx=10)
    plans_10 = oms_10.generate_order_plan(top_predictions, weights, total_capital=100000000, policy_config=unit_policy)
    assert {p["symbol"]: p for p in plans_10}["005930"]["quantity"] == 710

    # Sub-lot plan must be dropped entirely
    tiny_plans = oms.generate_order_plan(
        [{"symbol": "005930", "name": "S", "market": "KOSPI", "close_price": 70000}],
        {"005930": 0.0000001}, total_capital=100000000)
    assert tiny_plans == []


def test_apply_portfolio_constraints_explicit_parameters():
    """Verify apply_portfolio_constraints handles explicit parameter inputs without locals() probing."""
    from src.analysis.portfolio_optimizer import apply_portfolio_constraints, calculate_hrp_weights

    # Test single-stock capping and sector capping
    raw_w = np.array([0.40, 0.30, 0.20, 0.10])
    symbols = ["A", "B", "C", "D"]
    sectors = ["Tech", "Tech", "Health", "Health"]

    constrained_w = apply_portfolio_constraints(
        weights=raw_w,
        symbols=symbols,
        sectors=sectors,
        max_single_stock_weight=0.35,
        max_sector_weight=0.60
    )

    assert len(constrained_w) == 4
    assert np.all(constrained_w <= 0.35 + 1e-4)
    assert np.isclose(np.sum(constrained_w), 1.0)
    assert constrained_w[0] + constrained_w[1] <= 0.60 + 1e-4
    assert constrained_w[2] + constrained_w[3] <= 0.60 + 1e-4

    # Test calculate_hrp_weights passing sectors explicitly
    cov = np.array([
        [0.04, 0.01, 0.01],
        [0.01, 0.09, 0.02],
        [0.01, 0.02, 0.16]
    ])
    hrp_w = calculate_hrp_weights(cov, symbols=symbols, sectors=sectors)
    assert len(hrp_w) == 3
    assert np.isclose(np.sum(hrp_w), 1.0)
    assert np.all(hrp_w > 0)


def test_herc_with_sectors():
    """Verify calculate_herc_weights properly accepts and propagates sectors to apply_portfolio_constraints."""
    from src.analysis.portfolio_optimizer import calculate_herc_weights

    cov = np.array([
        [0.04, 0.01, 0.005, 0.002],
        [0.01, 0.05, 0.004, 0.003],
        [0.005, 0.004, 0.06, 0.01],
        [0.002, 0.003, 0.01, 0.08]
    ])
    symbols = ["SYM1", "SYM2", "SYM3", "SYM4"]
    sectors = ["Fin", "Fin", "Tech", "Tech"]

    herc_w = calculate_herc_weights(cov, symbols=symbols, sectors=sectors, max_k=2)
    assert len(herc_w) == 4
    assert np.isclose(np.sum(herc_w), 1.0)
    assert np.all(herc_w > 0)


def test_apply_portfolio_constraints_factor_loadings_and_sub_unit_feasible_capacity():
    """Verify sector and stock caps are never breached with factor_loadings or < 1.0 feasible capacity."""
    from src.analysis.portfolio_optimizer import apply_portfolio_constraints

    # Sub-unit feasible capacity: Energy has 2 stocks * 0.10 = 0.20, 3 sectors at 0.25 -> 0.95 feasible
    secs_sub = ["Energy"] * 2 + ["Fin"] * 3 + ["Hlth"] * 3 + ["Tech"] * 3
    syms_sub = [f"A{i}" for i in range(11)]
    w_sub = np.array([0.15] * 2 + [0.10] * 9)
    r_sub = apply_portfolio_constraints(
        w_sub, symbols=syms_sub, sectors=secs_sub, max_single_stock_weight=0.10, max_sector_weight=0.25
    )
    assert np.max(r_sub) <= 0.10 + 1e-6
    for sc in set(secs_sub):
        assert sum(r_sub[i] for i, s in enumerate(secs_sub) if s == sc) <= 0.25 + 1e-6

    # Feasible 1.00 universe with factor_loadings DataFrame
    syms_20 = [f"B{i}" for i in range(20)]
    secs_20 = ["Fin"] * 5 + ["Hlth"] * 5 + ["Tech"] * 5 + ["Energy"] * 5
    fl_df = pd.DataFrame({"Beta": [0.1] * 15 + [2.0] * 5}, index=syms_20)
    r_fl = apply_portfolio_constraints(
        np.full(20, 0.05),
        symbols=syms_20,
        sectors=secs_20,
        max_single_stock_weight=0.10,
        max_sector_weight=0.25,
        factor_loadings=fl_df,
    )
    assert np.max(r_fl) <= 0.10 + 1e-6
    for sc in set(secs_20):
        assert sum(r_fl[i] for i, s in enumerate(secs_20) if s == sc) <= 0.25 + 1e-6


def test_oms_gate8_pro_rata_scaling_applies_fx_to_us_quantity(tmp_path):
    """Gate 8 long_scale < 1.0 must convert KRW target_amount by fx_rate before recomputing US share quantity."""
    oms = ExecutionOMSEngine(db_path=os.path.join(tmp_path, "test_gate8_fx.db"))
    plans = oms.generate_order_plan(
        top_predictions=[
            {"symbol": "005930", "market": "KOSPI", "close_price": 70000.0},
            {"symbol": "AAPL", "market": "NASDAQ", "close_price": 180.0},
        ],
        portfolio_weights={"005930": 0.45, "AAPL": 0.45},
        total_capital=100_000_000.0,
        regime_label="BEAR_HIGH_VOL",
        crisis_already_applied=True,
        policy_config={"max_weight": 0.60, "max_sector_weight": 1.0, "max_slice": 60_000_000.0},
    )
    aapl = next(p for p in plans if p["symbol"] == "AAPL")
    assert aapl["quantity"] < 200
    assert abs(aapl["order_amount"] - aapl["quantity"] * aapl["target_price"]) < 1e-2


def test_oms_gate8_multi_tranche_negative_diff_preserves_sum_and_non_negativity(tmp_path):
    """Gate 8 multi-tranche rescaling when diff_q < -new_tr_q[0] must preserve sum(tranches) == quantity and >= 0."""
    oms = ExecutionOMSEngine(db_path=os.path.join(tmp_path, "test_gate8_tranches.db"))
    plans = oms.generate_order_plan(
        top_predictions=[
            {"symbol": "005930", "market": "KOSPI", "close_price": 70000.0, "rim_valuation": 0.9},
            {"symbol": "AAPL", "market": "NASDAQ", "close_price": 180.0, "rim_valuation": 0.9},
        ],
        portfolio_weights={"005930": 0.90, "AAPL": 0.014},
        total_capital=100_000_000.0,
        regime_label="BEAR_HIGH_VOL",
        crisis_already_applied=True,
    )
    aapl = next(p for p in plans if p["symbol"] == "AAPL")
    trs = [t["quantity"] for t in aapl["tranches"]]
    assert len(trs) == 5
    assert sum(trs) == aapl["quantity"]
    assert all(q >= 0 for q in trs)


def test_oms_gate8_current_holdings_flips_to_sell_when_scaled_below_curr(tmp_path):
    """Gate 8 scaling target_weight below current_holdings must recompute delta shares and flip action to SELL."""
    oms = ExecutionOMSEngine(db_path=os.path.join(tmp_path, "test_gate8_flip.db"))
    plans = oms.generate_order_plan(
        top_predictions=[
            {"symbol": "005930", "market": "KOSPI", "close_price": 75000.0, "rim_valuation": 0.9},
            {"symbol": "AAPL", "market": "NASDAQ", "close_price": 180.0, "rim_valuation": 0.9},
        ],
        portfolio_weights={"005930": 0.45, "AAPL": 0.45},
        current_holdings={"005930": 0.20, "AAPL": 0.20},
        total_capital=100_000_000.0,
        regime_label="BEAR_HIGH_VOL",
        crisis_already_applied=True,
    )
    krx = next(p for p in plans if p["symbol"] == "005930")
    us = next(p for p in plans if p["symbol"] == "AAPL")
    assert krx["action"] == "SELL" and krx["quantity"] == 50
    assert us["action"] == "SELL" and us["quantity"] == 16
    assert sum(t["quantity"] for t in krx["tranches"]) == krx["quantity"]
    assert sum(t["quantity"] for t in us["tranches"]) == us["quantity"]
    assert {t["action"] for t in krx["tranches"]} == {"SELL"}
    assert {t["action"] for t in us["tranches"]} == {"SELL"}



