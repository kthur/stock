import math
import numpy as np
import pandas as pd
import pytest

from src.analysis.portfolio_optimizer import (
    calculate_cash_inclusive_correlation_weights,
    compute_cross_asset_correlation_metrics_from_returns,
    compute_cross_asset_correlation_state,
)
from src.analysis.regime_detector import MarketRegimeDetector
from src.backtest.multi_asset_engine import FourQuadrantMacroEngine, MultiAssetPortfolioEngine
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator


def _make_ohlcv_df(prices: np.ndarray, start: str = "2023-01-02") -> pd.DataFrame:
    dates = pd.bdate_range(start=start, periods=len(prices))
    return pd.DataFrame(
        {
            "Open": prices * 0.999,
            "High": prices * 1.005,
            "Low": prices * 0.995,
            "Close": prices,
            "Volume": np.full(len(prices), 1_000_000.0),
        },
        index=dates,
    )


def test_cash_wins_when_risky_assets_trail_risk_free_rate() -> None:
    """Cash must capture up to 100% weight when expected returns fail the Cash rate hurdle."""
    mu = np.array([0.025, 0.030, 0.015], dtype=np.float64)
    vols = np.array([0.18, 0.16, 0.12], dtype=np.float64)
    corr = np.array(
        [
            [1.0, 0.55, 0.30],
            [0.55, 1.0, 0.35],
            [0.30, 0.35, 1.0],
        ],
        dtype=np.float64,
    )
    cov_ann = corr * np.outer(vols, vols)

    w_risky, cash_w, diag = calculate_cash_inclusive_correlation_weights(
        expected_returns=mu,
        cov_annual=cov_ann,
        risk_free_rate=0.052,
        min_risky_floor=0.0,
    )
    assert np.allclose(w_risky, 0.0)
    assert cash_w == pytest.approx(1.0, abs=1e-9)
    assert diag["cash_weight"] == pytest.approx(1.0, abs=1e-9)


def test_cross_asset_correlation_favors_uncorrelated_diversifiers_and_contagion_cash() -> None:
    """Low/negatively correlated Gold & Bonds out-rank a redundant correlated stock; high AR raises Cash."""
    # Assets: [EQ_CORE, EQ_DUP, GOLD_DIV, BOND_DIV]
    mu = np.array([0.11, 0.10, 0.105, 0.075], dtype=np.float64)
    vols = np.array([0.18, 0.18, 0.17, 0.10], dtype=np.float64)
    corr = np.array(
        [
            [1.00, 0.90, -0.05, -0.25],
            [0.90, 1.00, 0.05, -0.15],
            [-0.05, 0.05, 1.00, 0.15],
            [-0.25, -0.15, 0.15, 1.00],
        ],
        dtype=np.float64,
    )
    cov_ann = corr * np.outer(vols, vols)

    w_low_ar, cash_low_ar, diag_low = calculate_cash_inclusive_correlation_weights(
        expected_returns=mu,
        cov_annual=cov_ann,
        risk_free_rate=0.02,
        max_gross_leverage=1.0,
        absorption_ratio=0.40,
        min_risky_floor=0.0,
    )
    # Negatively/lowly correlated Gold beats redundant duplicate Equity despite comparable expected return
    assert w_low_ar[2] > w_low_ar[1]
    assert diag_low["diversification_ratio"] > 1.25
    assert np.isfinite(cash_low_ar)
    assert abs(float(np.sum(w_low_ar)) + cash_low_ar - 1.0) < 1e-6

    # Systemic correlation spike (AR = 0.90) with weak excess Sharpe should lift Cash allocation
    mu_weak = np.array([0.060, 0.055, 0.058, 0.050], dtype=np.float64)
    w_calm, cash_calm, _ = calculate_cash_inclusive_correlation_weights(
        expected_returns=mu_weak,
        cov_annual=cov_ann,
        risk_free_rate=0.035,
        max_gross_leverage=1.0,
        absorption_ratio=0.42,
        min_risky_floor=0.0,
    )
    w_spike, cash_spike, _ = calculate_cash_inclusive_correlation_weights(
        expected_returns=mu_weak,
        cov_annual=cov_ann,
        risk_free_rate=0.035,
        max_gross_leverage=1.0,
        absorption_ratio=0.90,
        min_risky_floor=0.0,
    )
    assert cash_spike > cash_calm
    assert float(np.sum(w_spike)) < float(np.sum(w_calm))


def test_cross_asset_correlation_state_and_regime_detector_outputs() -> None:
    """FourQuadrantMacroEngine and MarketRegimeDetector expose accurate cross-asset correlations."""
    rng = np.random.default_rng(7)
    n = 120
    eq_shocks = rng.normal(0.0005, 0.012, size=n)
    bond_shocks = -0.65 * eq_shocks + rng.normal(0.0002, 0.005, size=n)
    gold_shocks = rng.normal(0.0004, 0.010, size=n)
    cmdty_shocks = 0.45 * eq_shocks + rng.normal(0.0003, 0.012, size=n)

    p_eq = 100.0 * np.cumprod(1.0 + eq_shocks)
    p_bd = 100.0 * np.cumprod(1.0 + bond_shocks)
    p_gd = 100.0 * np.cumprod(1.0 + gold_shocks)
    p_cm = 100.0 * np.cumprod(1.0 + cmdty_shocks)

    state = compute_cross_asset_correlation_state(
        sleeve_groups={
            "EQUITY": ["SP500"],
            "RATES": ["IEF"],
            "GOLD": ["GOLD"],
            "CMDTY": ["COMMODITY_DBC"],
        },
        p_valid_map={"SP500": p_eq, "IEF": p_bd, "GOLD": p_gd, "COMMODITY_DBC": p_cm},
        started_map={"SP500": True, "IEF": True, "GOLD": True, "COMMODITY_DBC": True},
        lookback=60,
    )
    assert state["corr_eq_bond"] < -0.40
    assert state["corr_eq_cmdty"] > 0.15
    assert -0.50 <= state["corr_eq_gold"] <= 0.50

    cols = ("SP500", "IEF", "GOLD", "COMMODITY_DBC", "KOSPI")
    mat = np.column_stack([p_eq, p_bd, p_gd, p_cm, p_eq * 1.1])
    # Causal T-1 check: changing future rows after bar 100 must not alter bar 100 classify() output
    mat_future_mutated = mat.copy()
    mat_future_mutated[100:, :] = 9999.0
    macro_a = {
        "vix": np.full(n, 16.0),
        "usdkrw": np.full(n, 1300.0),
        "us10y": np.full(n, 3.8),
        "wti": p_cm,
        "us3m": np.full(n, 3.5),
    }
    macro_b = {k: v.copy() for k, v in macro_a.items()}
    macro_b["vix"][100:] = 90.0
    q_a = FourQuadrantMacroEngine.classify(
        end_idx=100,
        np_local_prices=mat,
        cols=cols,
        macro_arrays=macro_a,
    )
    q_b = FourQuadrantMacroEngine.classify(
        end_idx=100,
        np_local_prices=mat_future_mutated,
        cols=cols,
        macro_arrays=macro_b,
    )
    assert q_a == q_b
    assert q_a["corr_eq_bond_60d"] < -0.40
    assert "corr_eq_cmdty_60d" in q_a and "corr_eq_gold_60d" in q_a and "mean_cross_corr" in q_a

    # Live MarketRegimeDetector correlation enrichment
    ind_df = pd.DataFrame(
        {
            "sp500_change": eq_shocks * 100.0,
            "us10y": 4.0 - np.cumsum(bond_shocks * 10.0),
            "wti_change": cmdty_shocks * 100.0,
            "gold_change": gold_shocks * 100.0,
            "us3m": np.full(n, 3.8),
            "vix": np.full(n, 17.0),
            "dxy": np.full(n, 102.0),
        }
    )
    det = MarketRegimeDetector()
    live_q = det.classify_4q_macro_regime(ind_df)
    assert live_q["corr_eq_bond_60d"] < -0.35
    assert live_q["corr_eq_cmdty_60d"] > 0.15
    assert -0.50 <= live_q["mean_cross_corr"] <= 0.95

    ret_mat = np.column_stack([eq_shocks, bond_shocks, gold_shocks, cmdty_shocks])
    cc_ret = compute_cross_asset_correlation_metrics_from_returns(ret_mat, lookback=60)
    assert cc_ret["n_assets"] == 4.0
    assert 0.20 <= cc_ret["absorption_ratio"] <= 0.98


def test_multi_asset_engine_cash_correlation_competition_and_live_safety() -> None:
    """
    Verifies MultiAssetPortfolioEngine responds to Cash rates & cross-asset correlations,
    reports explicit cash_weight & correlation telemetry, and never emits bogus CASH broker orders.
    """
    rng = np.random.default_rng(19)
    n = 280
    r_sp = rng.normal(0.0002, 0.011, size=n)
    r_ief = -0.35 * r_sp + rng.normal(0.0003, 0.005, size=n)
    r_gld = -0.10 * r_sp + rng.normal(0.0005, 0.009, size=n)
    r_dbc = 0.25 * r_sp + rng.normal(0.0003, 0.010, size=n)
    rets = np.column_stack([r_sp, r_ief, r_gld, r_dbc])
    cov = np.cov(rets, rowvar=False)
    ann_vols = np.std(rets, axis=0, ddof=1) * math.sqrt(252.0)

    markets = ["SP500", "IEF", "GOLD", "COMMODITY_DBC"]
    p_map = {m: 100.0 * np.cumprod(1.0 + rets[:, idx]) for idx, m in enumerate(markets)}
    started = {m: True for m in markets}
    fric = {m: {"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0003, "base_spread_rate": 0.0003} for m in markets}
    caps = {m: 0.45 for m in markets}

    eng = MultiAssetPortfolioEngine(max_gross_leverage=1.45, enable_dynamic_fx_hedge=False)
    q_low_rf = {
        "dominant_quadrant": "Q1_GOLDILOCKS",
        "quadrant_probs": {"Q1_GOLDILOCKS": 0.55, "Q2_REFLATION": 0.20, "Q3_STAGFLATION": 0.10, "Q4_DEFLATION_BUST": 0.15},
        "growth_z": 0.30,
        "inflation_z": 0.10,
        "rate_shock_z": -0.20,
        "stress_z": 0.05,
        "us3m_rate": 0.005,
        "corr_eq_bond_60d": -0.35,
        "vix_term_ratio": 1.06,
        "vix_level": 15.0,
        "yc_chg_20d": 0.0,
    }
    q_high_rf = dict(q_low_rf, us3m_rate=0.065)

    w_low, tel_low = eng.allocate_multi_asset(
        markets=markets, p_valid_map=p_map, loc_valid_map=p_map, started_map=started,
        cov=cov, ann_vols=ann_vols, quadrant_state=q_low_rf,
        alphas={m: 0.2 for m in markets}, friction_config=fric, liquidity_caps=caps,
        is_crisis=False, rolling_drawdown=0.0, equity_core_weights={"SP500": 0.70},
    )
    w_high, tel_high = eng.allocate_multi_asset(
        markets=markets, p_valid_map=p_map, loc_valid_map=p_map, started_map=started,
        cov=cov, ann_vols=ann_vols, quadrant_state=q_high_rf,
        alphas={m: 0.2 for m in markets}, friction_config=fric, liquidity_caps=caps,
        is_crisis=False, rolling_drawdown=0.0, equity_core_weights={"SP500": 0.70},
    )
    for k in ("cash_weight", "corr_eq_bond", "corr_eq_cmdty", "corr_eq_gold", "mean_cross_corr", "absorption_ratio"):
        assert k in tel_low and math.isfinite(float(tel_low[k]))
    assert tel_high["cash_weight"] >= tel_low["cash_weight"]
    assert sum(w_high.values()) <= sum(w_low.values()) + 1e-6

    # Live defensive allocations must never invent a fake CASH symbol
    etf_prices = {
        "GLD": _make_ohlcv_df(p_map["GOLD"]),
        "IEF": _make_ohlcv_df(p_map["IEF"]),
        "DBC": _make_ohlcv_df(p_map["COMMODITY_DBC"]),
    }
    allocs, _, safe_tot = eng.build_live_defensive_allocations(
        quadrant_state=q_low_rf,
        current_equity_weight_sum=0.50,
        regime_2d="SIDEWAYS_LOW_VOL",
        etf_prices=etf_prices,
        allow_bull_overlay=True,
    )
    assert all(rec["symbol"] != "CASH" for rec in allocs)
    assert 0.0 <= safe_tot <= 0.50


def test_unified_allocator_explicit_cash_asset_opt_in_and_crisis_invariant() -> None:
    """UnifiedPortfolioAllocator supports include_cash_asset=True while keeping CRISIS cash >= 0.85."""
    rng = np.random.default_rng(101)
    n = 120
    dates = pd.bdate_range("2024-01-02", periods=n)
    r_a = rng.normal(0.00015, 0.015, size=n)
    r_b = 0.75 * r_a + rng.normal(0.00010, 0.012, size=n)
    r_c = -0.25 * r_a + rng.normal(0.00015, 0.008, size=n)
    prices_dict = {
        "AAA": pd.DataFrame({"Close": 100.0 * np.cumprod(1.0 + r_a)}, index=dates),
        "BBB": pd.DataFrame({"Close": 100.0 * np.cumprod(1.0 + r_b)}, index=dates),
        "CCC": pd.DataFrame({"Close": 100.0 * np.cumprod(1.0 + r_c)}, index=dates),
    }
    preds_df = pd.DataFrame(
        {
            "symbol": ["AAA", "BBB", "CCC"],
            "market": ["SP500", "SP500", "SP500"],
            "predicted_return": [0.006, 0.005, 0.006],  # ~4% annualized return
            "predicted_return_unit": ["decimal", "decimal", "decimal"],
            "close": [float(prices_dict[s]["Close"].iloc[-1]) for s in ("AAA", "BBB", "CCC")],
            "adv": [1e8, 1e8, 1e8],
        }
    )

    alloc = UnifiedPortfolioAllocator(target_volatility=0.14, max_single_weight=0.50)
    res_low_rf = alloc.allocate(
        predictions_df=preds_df, prices_dict=prices_dict, total_portfolio_value=100_000.0,
        regime="BULL_LOW_VOL", base_currency="USD", include_cash_asset=True, risk_free_rate=0.005,
        returns_are_percentage=False,
    )
    res_high_rf = alloc.allocate(
        predictions_df=preds_df, prices_dict=prices_dict, total_portfolio_value=100_000.0,
        regime="BULL_LOW_VOL", base_currency="USD", include_cash_asset=True, risk_free_rate=0.075,
        returns_are_percentage=False,
    )
    assert "CASH" not in set(res_high_rf["symbol"].astype(str))
    assert res_high_rf.attrs["include_cash_asset"] is True
    assert isinstance(res_high_rf.attrs["cross_asset_corr_metrics"], dict)
    assert res_high_rf.attrs["cash_asset_weight"] > res_low_rf.attrs["cash_asset_weight"]
    assert float(res_high_rf["weight"].sum()) < float(res_low_rf["weight"].sum())

    # CRISIS buffer contract (>= 0.85 Cash) must strictly hold even with include_cash_asset=True
    res_crisis = alloc.allocate(
        predictions_df=preds_df, prices_dict=prices_dict, total_portfolio_value=100_000.0,
        regime="CRISIS", base_currency="USD", include_cash_asset=True, risk_free_rate=0.01,
        returns_are_percentage=False,
    )
    assert float(res_crisis.attrs["cash_buffer_weight"]) >= 0.85
