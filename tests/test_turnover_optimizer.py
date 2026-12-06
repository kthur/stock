"""
Unit Tests for TurnoverOptimizer (V6-29)
"""
from src.execution.turnover_optimizer import TurnoverOptimizer


def test_v6_29_full_liquidation_bypasses_turnover_hysteresis():
    """
    V6-29: When raw_target_weight is 0.0 and current_weight > 0.0,
    the position must be sold (action = 'SELL', target_weight = 0.0),
    even if weight_delta is below the 5% turnover threshold.
    """
    opt = TurnoverOptimizer(turnover_threshold_pct=0.05, min_rebalance_delta_krw=50000.0)
    
    current_holdings = {"005930.KS": 0.04}  # 4% holding (< 5% threshold)
    target_allocations = {"005930.KS": 0.00}  # drop from target portfolio
    
    res = opt.optimize_allocations(
        current_holdings=current_holdings,
        target_allocations=target_allocations,
        total_capital=100000000.0
    )
    
    assert "005930.KS" in res
    sym_res = res["005930.KS"]
    assert sym_res["action"] == "SELL"
    assert sym_res["target_weight"] == 0.00
    assert sym_res["delta_amount"] == 4000000.0


def test_v6_29_fresh_entry_bypasses_turnover_hysteresis():
    """
    V6-29: When current_weight is 0.0 and raw_target_weight > 0.0,
    the new position must be initiated (action = 'BUY', target_weight = raw_w),
    even if target_weight is below the 5% turnover threshold.
    """
    opt = TurnoverOptimizer(turnover_threshold_pct=0.05, min_rebalance_delta_krw=50000.0)
    
    current_holdings = {"005930.KS": 0.00}  # not held currently
    target_allocations = {"005930.KS": 0.03}  # 3% target weight (< 5% threshold)
    
    res = opt.optimize_allocations(
        current_holdings=current_holdings,
        target_allocations=target_allocations,
        total_capital=100000000.0
    )
    
    assert "005930.KS" in res
    sym_res = res["005930.KS"]
    assert sym_res["action"] == "BUY"
    assert sym_res["target_weight"] == 0.03
    assert sym_res["delta_amount"] == 3000000.0


def test_turnover_hysteresis_small_rebalance_hold():
    """
    Verify that an existing position with a minor rebalance adjustment (e.g. 10% -> 12%)
    below the 5% threshold is held at current weight (action = 'HOLD').
    """
    opt = TurnoverOptimizer(turnover_threshold_pct=0.05, min_rebalance_delta_krw=50000.0)
    
    current_holdings = {"005930.KS": 0.10}
    target_allocations = {"005930.KS": 0.12}  # delta = 2% < 5%
    
    res = opt.optimize_allocations(
        current_holdings=current_holdings,
        target_allocations=target_allocations,
        total_capital=100000000.0
    )
    
    assert res["005930.KS"]["action"] == "HOLD"
    assert res["005930.KS"]["target_weight"] == 0.10
    assert res["005930.KS"]["delta_amount"] == 0.0


def test_turnover_hysteresis_large_rebalance_trade():
    """
    Verify that an existing position with a large rebalance adjustment (e.g. 10% -> 20%)
    above the 5% threshold is rebalanced (action = 'BUY').
    """
    opt = TurnoverOptimizer(turnover_threshold_pct=0.05, min_rebalance_delta_krw=50000.0)
    
    current_holdings = {"005930.KS": 0.10}
    target_allocations = {"005930.KS": 0.20}  # delta = 10% > 5%
    
    res = opt.optimize_allocations(
        current_holdings=current_holdings,
        target_allocations=target_allocations,
        total_capital=100000000.0
    )
    
    assert res["005930.KS"]["action"] == "BUY"
    assert res["005930.KS"]["target_weight"] == 0.20
    assert res["005930.KS"]["delta_amount"] == 10000000.0


def test_market_adaptive_threshold_resolution():
    """
    F-R3.3: Verify resolve_threshold accurately identifies US vs KRX assets
    and assigns theta_US = 0.025 and theta_KRX = 0.045.
    """
    opt = TurnoverOptimizer()
    # US symbols & markets
    assert opt.resolve_threshold("SP500") == 0.025
    assert opt.resolve_threshold("NASDAQ") == 0.025
    assert opt.resolve_threshold("RUSSELL2000") == 0.025
    assert opt.resolve_threshold("AAPL", currency="USD") == 0.025
    assert opt.resolve_threshold("MSFT") == 0.025

    # KRX symbols & markets
    assert opt.resolve_threshold("KOSPI") == 0.045
    assert opt.resolve_threshold("KOSDAQ") == 0.045
    assert opt.resolve_threshold("005930") == 0.045
    assert opt.resolve_threshold("005930.KS") == 0.045
    assert opt.resolve_threshold("091990.KQ") == 0.045

    # Market map override
    market_map = {"CUSTOM_SYM": "US", "KR_SYM": "KRX"}
    assert opt.resolve_threshold("CUSTOM_SYM", market_map=market_map) == 0.025
    assert opt.resolve_threshold("KR_SYM", market_map=market_map) == 0.045

    # Custom thresholds in init
    custom_opt = TurnoverOptimizer(market_thresholds={"US": 0.03, "KRX": 0.06})
    assert custom_opt.resolve_threshold("SP500") == 0.03
    assert custom_opt.resolve_threshold("KOSPI") == 0.06


def test_market_adaptive_hysteresis_dampens_krx_differently_than_us():
    """
    F-R3.3: A 3.5% position delta is greater than theta_US (0.025), so US asset rebalances.
    The same 3.5% position delta is less than theta_KRX (0.045), so KRX asset is held (HOLD).
    """
    opt = TurnoverOptimizer()

    current_holdings = {
        "SP500": 0.20,
        "KOSPI": 0.20,
    }
    target_allocations = {
        "SP500": 0.235,  # delta = 3.5% > 2.5% -> Rebalance
        "KOSPI": 0.235,  # delta = 3.5% < 4.5% -> HOLD
    }

    res = opt.optimize_allocations(
        current_holdings=current_holdings,
        target_allocations=target_allocations,
        total_capital=100000000.0
    )

    assert res["KOSPI"]["action"] == "HOLD"
    assert res["KOSPI"]["target_weight"] == 0.20

    assert res["SP500"]["action"] in ("BUY", "SELL")
    assert res["SP500"]["target_weight"] > 0.20


def test_winner_hysteresis_relaxation():
    """
    Verify winner hysteresis: for winning positions (unrealized_return >= +8%),
    threshold is relaxed by +25% to allow compounding winners to run without trimming.
    """
    opt = TurnoverOptimizer()
    current_holdings = {"AAPL": 0.10}
    # Raw target delta = 0.028 (normal US threshold theta_US = 0.025)
    target_allocations = {"AAPL": 0.128}

    # Without unrealized return: delta 0.028 > 0.025 -> triggers rebalancing
    res_normal = opt.optimize_allocations(
        current_holdings=current_holdings,
        target_allocations=target_allocations,
        total_capital=100000000.0,
    )
    assert res_normal["AAPL"]["action"] == "BUY"

    # With unrealized return >= +8%: threshold relaxed to 0.025 * 1.25 = 0.03125
    # Since delta 0.028 < 0.03125, it should be held as HOLD
    res_winner = opt.optimize_allocations(
        current_holdings=current_holdings,
        target_allocations=target_allocations,
        total_capital=100000000.0,
        unrealized_returns={"AAPL": 0.15},
    )
    assert res_winner["AAPL"]["action"] == "HOLD"
    assert res_winner["AAPL"]["target_weight"] == 0.10


def test_boundary_execution_with_leland_bands():
    """
    Verify boundary execution cleanly cooperates with Leland dynamic buffer bands.
    When current weight breaches band, boundary mode rebalances to boundary L_i or U_i.
    """
    opt = TurnoverOptimizer()
    current_holdings = {"NVDA": 0.15}
    target_allocations = {"NVDA": 0.08}
    leland_bands = {"NVDA": (0.07, 0.09)}  # [L_i, U_i]

    # Current weight 0.15 breaches U_i (0.09) -> boundary mode sells down to U_i (0.09)
    res = opt.optimize_allocations(
        current_holdings=current_holdings,
        target_allocations=target_allocations,
        total_capital=100000000.0,
        leland_bands=leland_bands,
        rebalance_mode="boundary",
    )
    assert res["NVDA"]["action"] == "SELL"
    assert abs(res["NVDA"]["target_weight"] - 0.09) < 1e-4


def test_preserve_budget_negative_drift_does_not_starve_fresh_buy():
    """
    When HOLD positions stay slightly above target inside Leland bands (creating negative
    budget_drift = raw_sum - cur_sum < 0), preserve_budget=True must distribute the excess
    across overweight/held positions rather than starving a fresh BUY below its raw target.
    """
    opt = TurnoverOptimizer()
    current_holdings = {f"H{i}": 0.05 for i in range(19)}
    target_allocations = {f"H{i}": 0.049 for i in range(19)}
    target_allocations["NEW_BUY"] = 0.05

    res = opt.optimize_allocations(
        current_holdings=current_holdings,
        target_allocations=target_allocations,
        total_capital=100_000_000.0,
        use_leland_bands=True,
        rebalance_mode="boundary",
        volatilities={k: 0.02 for k in target_allocations},
        market_map={k: "SP500" for k in target_allocations},
        preserve_budget=True,
        max_stock_weight=0.05,
    )

    raw_sum = sum(target_allocations.values())
    assert abs(sum(v["target_weight"] for v in res.values()) - raw_sum) < 1e-4
    # NEW_BUY must NOT absorb the entire -0.019 drift alone (0.05 - 0.019 = 0.031)
    assert res["NEW_BUY"]["target_weight"] > 0.045
    assert res["NEW_BUY"]["action"] == "BUY"


def test_preserve_budget_positive_drift_excludes_full_exit_sell():
    """
    When a full-exit SELL (target_weight=0.0) coexists with a capped BUY (0.05) and
    HOLDs inside Leland bands (creating positive budget_drift = raw_sum - cur_sum > 0),
    active_syms must not trap on the 0.0 SELL and leak cash instead of filling HOLD headroom.
    """
    opt = TurnoverOptimizer(turnover_threshold_pct=0.05)
    current_holdings = {**{f"H{i}": 0.049 for i in range(18)}, "S0": 0.05, "B0": 0.0}
    target_allocations = {**{f"H{i}": 0.05 for i in range(18)}, "S0": 0.0, "B0": 0.05}

    res = opt.optimize_allocations(
        current_holdings=current_holdings,
        target_allocations=target_allocations,
        total_capital=100_000_000.0,
        use_leland_bands=True,
        rebalance_mode="boundary",
        volatilities={k: 0.02 for k in current_holdings},
        market_map={k: "SP500" for k in current_holdings},
        max_stock_weight=0.05,
    )

    assert res["S0"]["target_weight"] == 0.0
    assert res["B0"]["target_weight"] <= 0.05 + 1e-9
    assert abs(sum(v["target_weight"] for v in res.values()) - 0.95) < 1e-4





