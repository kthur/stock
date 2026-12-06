"""Tier 1: Feature Coverage E2E tests (>=20 tests, >=5 per feature area F1-F4)."""

from __future__ import annotations

import math
from typing import Dict

import numpy as np
import pandas as pd
import pytest

from scripts.verify_dual_tree_parity import DualTreeParityVerifier
from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.ai.factor_orthogonalizer import FactorOrthogonalizerEngine
from src.ai.score_normalizer import CrossSectionalScoreNormalizer
from src.analysis.regime_detector import MarketRegimeDetector
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_stock_universe_backtester import (
    HistoricalStockUniverseBacktester,
    apply_gatheral_impact_and_adv_cap,
    is_statutory_filing_accessible,
)
from src.execution.oms_engine import ExecutionOMSEngine
from src.execution.turnover_optimizer import TurnoverOptimizer
from src.risk.dynamic_regime_leverage_allocator import DynamicRegimeLeverageAllocator
from src.risk.risk_manager import CrisisDetector, CrisisLevel, PortfolioCircuitBreaker, RiskManager
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator

from .conftest import (
    PROJECT_ROOT,
    make_30yr_panels,
    make_macro_indicator_df,
    make_multi_stock_panel,
    make_strategy_scores_and_prices,
)


# ==============================================================================
# F1: Long-Term Return Improvement & Capital Utilization (5 tests)
# ==============================================================================


def test_f1_stock_universe_backtester_positive_compounding_and_net_lt_gross() -> None:
    panel = make_multi_stock_panel(n_days=220, drift_annual=0.35, vol_annual=0.10, seed=101)
    bt = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        rebalance_freq_days=10,
        strict_pit=True,
    )
    bt._panel = panel

    result = bt.run_backtest()
    assert result.total_turnover > 0.0
    assert result.total_friction_bps > 0.0
    assert result.final_equity > result.initial_capital
    assert result.total_net_return_pct > 0.0
    assert result.cagr_pct > 0.0
    assert result.total_net_return_pct < result.total_gross_return_pct


def test_f1_30yr_backtester_multi_market_positive_compounding() -> None:
    panels = make_30yr_panels(n_days=180, drift_annual=0.28, vol_annual=0.11, seed=202)
    bt = Historical30YrBacktester(
        start_date=str(panels["SP500"].index[0].date()),
        end_date=str(panels["SP500"].index[-1].date()),
        rebalance_freq_days=20,
    )
    bt._panels = panels
    bt._prepare_matrices()

    result = bt.run_simulation()
    assert result.total_turnover > 0.0
    assert result.total_friction_bps > 0.0
    assert result.final_equity > result.initial_capital
    assert result.total_net_return_pct > 0.0
    assert result.cagr_pct > 0.0
    assert result.total_net_return_pct < result.total_gross_return_pct


def test_f1_ensemble_scoring_ranking_and_held_symbol_friction_advantage() -> None:
    scores_df, prices_dict, _ = make_strategy_scores_and_prices(n_days=80, seed=33)
    # Create an identical-alpha twin pair in SP500 to test held_symbols friction discount
    twin_base = scores_df[scores_df["symbol"] == "JPM"].iloc[0].to_dict()
    twin_held = dict(twin_base, symbol="TWIN_H")
    twin_new = dict(twin_base, symbol="TWIN_N")
    prices_dict["TWIN_H"] = prices_dict["JPM"].copy()
    prices_dict["TWIN_N"] = prices_dict["JPM"].copy()
    test_df = pd.concat([scores_df, pd.DataFrame([twin_held, twin_new])], ignore_index=True)

    engine = EnsembleScoringEngine(config=None)
    out = engine.calculate_ensemble_score(
        regime="BULL_LOW_VOL",
        scores_df=test_df,
        prices_dict=prices_dict,
        held_symbols={"TWIN_H"},
    )
    assert not out.empty
    assert {"symbol", "ensemble_score", "ensemble_expected_return", "net_expected_return"}.issubset(out.columns)
    assert np.all(np.isfinite(out["ensemble_score"].to_numpy(dtype=float)))
    assert np.all((out["ensemble_score"] >= 0.0) & (out["ensemble_score"] <= 1.0))

    # Sorted descending by ensemble_expected_return
    exp_rets = out["ensemble_expected_return"].to_numpy(dtype=float)
    assert np.all(np.diff(exp_rets) <= 1e-9)

    held_net = float(out.loc[out["symbol"] == "TWIN_H", "net_expected_return"].iloc[0])
    new_net = float(out.loc[out["symbol"] == "TWIN_N", "net_expected_return"].iloc[0])
    assert held_net > new_net


def test_f1_unified_portfolio_allocator_budget_stock_and_sector_caps() -> None:
    scores_df, prices_dict, sector_map = make_strategy_scores_and_prices(n_days=80, seed=44)
    engine = EnsembleScoringEngine(config=None)
    ens_df = engine.calculate_ensemble_score(
        regime="BULL_LOW_VOL",
        scores_df=scores_df,
        prices_dict=prices_dict,
    )

    allocator = UnifiedPortfolioAllocator(
        target_volatility=0.12,
        max_single_weight=0.10,
        max_sector_weight=0.25,
        default_max_total_allocation=1.0,
    )
    alloc_df = allocator.allocate(
        predictions_df=ens_df,
        prices_dict=prices_dict,
        total_portfolio_value=100_000_000.0,
        regime="BULL_LOW_VOL",
        sector_map=sector_map,
        top_n=20,
    )
    assert not alloc_df.empty
    assert len(alloc_df) <= 20
    weights = alloc_df["weight"].to_numpy(dtype=float)
    assert np.all(weights >= -1e-9)
    assert np.all(weights <= 0.10 + 1e-6)
    assert float(np.sum(weights)) <= 1.0 + 1e-6
    assert float(np.sum(weights)) > 0.50

    sector_sums: Dict[str, float] = {}
    for row in alloc_df.itertuples():
        sec = sector_map.get(str(row.symbol), "General")
        sector_sums[sec] = sector_sums.get(sec, 0.0) + float(row.weight)
    assert all(w <= 0.25 + 1e-6 for w in sector_sums.values())
    assert (alloc_df["shares"] >= 0).all()
    assert ((alloc_df["shares"] % alloc_df["lot_size"]) == 0).all()


def test_f1_turnover_optimizer_preserve_budget_inside_leland_bands() -> None:
    opt = TurnoverOptimizer(turnover_threshold_pct=0.05)
    current = {"AAPL": 0.100, "MSFT": 0.100, "NVDA": 0.100, "JPM": 0.100, "005930": 0.400}
    # Tiny drift inside Leland band for AAPL/MSFT, large outside-band drift for NVDA/JPM
    target = {"AAPL": 0.103, "MSFT": 0.098, "NVDA": 0.180, "JPM": 0.019, "005930": 0.400}
    vols = {s: 0.018 for s in current}
    mkt_map = {"AAPL": "NASDAQ", "MSFT": "NASDAQ", "NVDA": "NASDAQ", "JPM": "SP500", "005930": "KOSPI"}

    res = opt.optimize_allocations(
        current_holdings=current,
        target_allocations=target,
        total_capital=100_000_000.0,
        use_leland_bands=True,
        rebalance_mode="boundary",
        volatilities=vols,
        market_map=mkt_map,
        preserve_budget=True,
        max_stock_weight=0.50,
    )
    assert res["AAPL"]["action"] == "HOLD"
    assert res["MSFT"]["action"] == "HOLD"
    assert res["NVDA"]["action"] == "BUY"
    assert res["JPM"]["action"] == "SELL"

    raw_sum = sum(target.values())
    final_sum = sum(v["target_weight"] for v in res.values())
    assert final_sum == pytest.approx(raw_sum, abs=1e-4)


# ==============================================================================
# F2: Risk Metric Non-Degradation & Regime/Crisis Defense (5 tests)
# ==============================================================================


def test_f2_crisis_detector_step_up_monotonic_multiplier_and_recovery_ramp() -> None:
    cd = CrisisDetector()

    lvl_none = cd.evaluate(vix=14.0, dd=0.0)
    m_none = cd.get_smooth_crisis_position_multiplier()
    assert lvl_none == CrisisLevel.NONE

    lvl_active = cd.evaluate(vix=32.0, dd=0.07)
    m_active = cd.get_smooth_crisis_position_multiplier()
    assert lvl_active in (CrisisLevel.ACTIVE, CrisisLevel.SEVERE)

    lvl_severe = cd.evaluate(vix=46.0, dd=0.16)
    m_severe = cd.get_smooth_crisis_position_multiplier()
    assert lvl_severe == CrisisLevel.SEVERE

    assert m_none > m_active >= m_severe
    assert 0.15 <= m_severe <= 1.0

    # Recovery: 3 consecutive calm days activate smooth linear recovery ramp rather than immediate 0.0 cash
    cd.evaluate(vix=15.0, dd=0.01)
    cd.evaluate(vix=14.8, dd=0.01)
    cd.evaluate(vix=14.5, dd=0.0)
    assert cd.is_recovery is True
    cash_day_rec1 = cd.get_crisis_cash_target()
    cd.evaluate(vix=14.2, dd=0.0)
    cash_day_rec2 = cd.get_crisis_cash_target()
    assert cash_day_rec1 > 0.0
    assert cash_day_rec2 <= cash_day_rec1


def test_f2_risk_manager_position_sizing_vix_crisis_scaling() -> None:
    rm_calm = RiskManager(portfolio_value=100_000_000.0)
    rm_calm.crisis_detector.evaluate(vix=14.0, dd=0.0)
    qty_calm = rm_calm.calculate_position_sizing(
        symbol="AAPL",
        entry_price=100.0,
        stop_loss_price=95.0,
        win_rate=0.60,
        win_loss_ratio=2.0,
        vix=14.0,
        atr=1.5,
    )

    rm_stress = RiskManager(portfolio_value=100_000_000.0)
    rm_stress.crisis_detector.evaluate(vix=33.0, dd=-0.08)
    qty_stress = rm_stress.calculate_position_sizing(
        symbol="AAPL",
        entry_price=100.0,
        stop_loss_price=95.0,
        win_rate=0.60,
        win_loss_ratio=2.0,
        vix=33.0,
        atr=1.5,
    )

    assert qty_calm > 0
    assert 0 <= qty_stress < qty_calm


def test_f2_stock_universe_classify_2d_regime_and_crisis_exposure_scaling() -> None:
    calm_panel = make_multi_stock_panel(n_days=140, drift_annual=0.25, vol_annual=0.10, seed=55)
    bt = HistoricalStockUniverseBacktester(strict_pit=True)
    bt._panel = calm_panel
    regime_calm, is_crisis_calm, macro_calm = bt.classify_2d_regime(calm_panel.dates[-1], panel=calm_panel)
    assert is_crisis_calm is False
    assert "BULL" in regime_calm or "SIDEWAYS" in regime_calm
    assert set(macro_calm.keys()) >= {"ret_20d", "vol_20d", "is_crisis"}

    _, calm_w, _, _ = bt.allocate_portfolio(
        date=calm_panel.dates[-1],
        regime=regime_calm,
        is_crisis=is_crisis_calm,
        panel=calm_panel,
    )
    calm_sum = sum(calm_w.values())
    assert calm_sum > 0.30

    crisis_panel = make_multi_stock_panel(
        n_days=140,
        drift_annual=0.10,
        vol_annual=0.12,
        crisis_window=(110, 138),
        seed=56,
    )
    regime_crisis, is_crisis_flag, _ = bt.classify_2d_regime(crisis_panel.dates[-1], panel=crisis_panel)
    assert is_crisis_flag is True
    assert regime_crisis == "CRISIS"

    _, exec_w, _, _ = bt.allocate_portfolio(
        date=crisis_panel.dates[-1],
        regime=regime_crisis,
        is_crisis=is_crisis_flag,
        panel=crisis_panel,
    )
    crisis_sum = sum(exec_w.values())
    assert 0.0 <= crisis_sum <= 0.25
    assert crisis_sum < calm_sum


def test_f2_dynamic_regime_leverage_allocator_contraction_borrow_cost_and_beta_clamp() -> None:
    alloc = DynamicRegimeLeverageAllocator(max_bull_leverage=1.85, borrowing_spread_bps=60.0)
    lev_bull = float(alloc.compute_regime_compounding_leverage(regime="BULL_LOW_VOL", trend_50d=0.06, vol_20d=0.12, contango_lock=True))
    lev_bear = float(alloc.compute_regime_compounding_leverage(regime="BEAR_HIGH_VOL", trend_50d=-0.08, vol_20d=0.30))
    lev_crisis = float(alloc.compute_regime_compounding_leverage(regime="CRISIS", trend_50d=-0.15, vol_20d=0.45))

    assert lev_bull > 1.0
    assert lev_bear <= 0.30
    assert lev_crisis <= 0.20

    assert alloc.calculate_borrowing_cost_drag(1.0) == 0.0
    assert alloc.calculate_borrowing_cost_drag(0.5) == 0.0
    expected_drag = (lev_bull - 1.0) * (60.0 / 10_000.0)
    assert alloc.calculate_borrowing_cost_drag(lev_bull) == pytest.approx(expected_drag, rel=1e-6)

    n = 10
    rng = np.random.default_rng(77)
    raw = rng.normal(0.0, 0.015, size=(60, n))
    cov = np.cov(raw, rowvar=False) + np.eye(n) * 1e-4
    mu = np.linspace(0.05, 0.20, n)
    betas = np.linspace(1.1, 1.5, n)
    weights, w_cash = alloc.compute_fractional_kelly_weights(
        predicted_returns=mu,
        cov_matrix=cov,
        leverage=lev_bull,
        max_single_stock=0.15,
        max_sector_exposure=0.50,
        asset_betas=betas,
    )
    assert float(np.sum(weights)) > 0.0
    assert float(np.sum(weights * betas)) <= 1.0 + 1e-5
    assert w_cash >= 0.0


def test_f2_circuit_breaker_latch_and_finite_risk_metrics() -> None:
    cb = PortfolioCircuitBreaker(max_drawdown=-0.15)
    assert cb.update_and_check(100.0) is False
    assert cb.update_and_check(90.0) is False
    assert cb.update_and_check(84.0) is True  # -16% <= -15%
    assert cb.is_tripped is True
    # Must stay latched even after equity recovers
    assert cb.update_and_check(110.0) is True

    panel = make_multi_stock_panel(n_days=140, drift_annual=0.15, vol_annual=0.15, seed=88)
    bt = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        strict_pit=True,
    )
    bt._panel = panel
    res = bt.run_backtest()
    assert math.isfinite(res.sharpe_ratio)
    assert math.isfinite(res.sortino_ratio)
    assert math.isfinite(res.calmar_ratio)
    assert -100.0 <= res.max_drawdown_pct <= 0.0


# ==============================================================================
# F3: Causal & Point-in-Time Integrity, Friction & Risk Constraints (5 tests)
# ==============================================================================


def test_f3_stock_universe_lookahead_invariance() -> None:
    panel_a = make_multi_stock_panel(n_days=150, seed=91)
    panel_b = make_multi_stock_panel(n_days=150, seed=91)

    split_idx = 100
    t_date = panel_a.dates[split_idx]

    # Corrupt all bars >= T in panel_b
    for sym, df in panel_b.price_tensor.items():
        df_mut = df.copy()
        mask = df_mut.index >= t_date
        df_mut.loc[mask, "close"] = df_mut.loc[mask, "close"] * 3.5
        df_mut.loc[mask, "high"] = df_mut.loc[mask, "high"] * 4.0
        df_mut.loc[mask, "low"] = df_mut.loc[mask, "low"] * 0.2
        df_mut.loc[mask, "volume"] = 10.0
        panel_b.price_tensor[sym] = df_mut

    bt = HistoricalStockUniverseBacktester(strict_pit=True)

    reg_a, crisis_a, macro_a = bt.classify_2d_regime(t_date, panel=panel_a)
    reg_b, crisis_b, macro_b = bt.classify_2d_regime(t_date, panel=panel_b)
    assert reg_a == reg_b
    assert crisis_a == crisis_b
    assert macro_a == macro_b

    alpha_a = bt.compute_alpha_scores(t_date, reg_a, panel=panel_a)
    alpha_b = bt.compute_alpha_scores(t_date, reg_b, panel=panel_b)
    assert set(alpha_a.keys()) == set(alpha_b.keys())
    for sym in alpha_a:
        assert alpha_a[sym] == pytest.approx(alpha_b[sym], abs=1e-12)

    tgt_a, exec_a, turn_a, fric_a = bt.allocate_portfolio(t_date, regime=reg_a, is_crisis=crisis_a, panel=panel_a)
    tgt_b, exec_b, turn_b, fric_b = bt.allocate_portfolio(t_date, regime=reg_b, is_crisis=crisis_b, panel=panel_b)
    assert tgt_a == pytest.approx(tgt_b, abs=1e-12)
    assert exec_a == pytest.approx(exec_b, abs=1e-12)
    assert turn_a == pytest.approx(turn_b, abs=1e-12)
    assert fric_a == pytest.approx(fric_b, abs=1e-12)


def test_f3_statutory_filing_lag_boundaries() -> None:
    # KRX quarterly: 45d; annual: 90d
    assert is_statutory_filing_accessible("2024-03-31", "2024-05-14", market="KOSPI", is_annual=False) is False  # 44d
    assert is_statutory_filing_accessible("2024-03-31", "2024-05-15", market="KOSPI", is_annual=False) is True   # 45d
    assert is_statutory_filing_accessible("2023-12-31", "2024-03-29", market="KOSDAQ", is_annual=True) is False  # 89d
    assert is_statutory_filing_accessible("2023-12-31", "2024-03-30", market="KOSDAQ", is_annual=True) is True   # 90d

    # US SEC 10-Q: 40d; 10-K: 60d
    assert is_statutory_filing_accessible("2024-03-31", "2024-05-09", market="SP500", is_annual=False) is False  # 39d
    assert is_statutory_filing_accessible("2024-03-31", "2024-05-10", market="SP500", is_annual=False) is True   # 40d
    assert is_statutory_filing_accessible("2023-12-31", "2024-02-28", market="NASDAQ", is_annual=True) is False  # 59d
    assert is_statutory_filing_accessible("2023-12-31", "2024-02-29", market="NASDAQ", is_annual=True) is True   # 60d


def test_f3_mid_simulation_delisting_exclusion_and_terminal_loss() -> None:
    delist_idx = 95
    panel_clean = make_multi_stock_panel(n_days=140, drift_annual=0.20, vol_annual=0.10, seed=12)
    panel_delist = make_multi_stock_panel(
        n_days=140,
        drift_annual=0.20,
        vol_annual=0.10,
        seed=12,
        delist_symbol_idx=0,  # AAPL (highest alpha tilt so it is guaranteed held)
        delist_day_idx=delist_idx,
        terminal_loss_pct=-1.0,
    )
    delist_sym = panel_delist.symbols[0]
    delist_dt = panel_delist.dates[delist_idx]

    assert delist_sym in panel_delist.get_active_symbols(panel_delist.dates[delist_idx - 1])
    assert delist_sym not in panel_delist.get_active_symbols(delist_dt)

    bt_clean = HistoricalStockUniverseBacktester(
        start_date=str(panel_clean.dates[0].date()),
        end_date=str(panel_clean.dates[-1].date()),
        rebalance_freq_days=10,
        strict_pit=True,
    )
    bt_clean._panel = panel_clean
    res_clean = bt_clean.run_backtest()

    bt_delist = HistoricalStockUniverseBacktester(
        start_date=str(panel_delist.dates[0].date()),
        end_date=str(panel_delist.dates[-1].date()),
        rebalance_freq_days=10,
        strict_pit=True,
    )
    bt_delist._panel = panel_delist
    res_delist = bt_delist.run_backtest()

    assert res_delist.final_equity < res_clean.final_equity
    for rec in res_delist.rebalance_records:
        if pd.to_datetime(rec["date"]) >= delist_dt:
            assert delist_sym not in rec["holdings"]


def test_f3_gatheral_impact_and_adv_participation_cap() -> None:
    adv_20d_krw = 1_000_000_000.0
    target_delta = 50_000_000.0  # 5% of ADV -> must be capped to 1.5% = 15,000,000
    exec_delta, part_rate, impact = apply_gatheral_impact_and_adv_cap(
        target_delta_krw=target_delta,
        adv_20d_krw=adv_20d_krw,
        annual_vol=0.25,
        max_adv_participation=0.015,
        kappa=1.50,
    )
    assert exec_delta == pytest.approx(15_000_000.0, rel=1e-9)
    assert part_rate == pytest.approx(0.015, rel=1e-9)
    expected_impact = 1.50 * 0.25 * (0.015 ** 1.5) * 15_000_000.0
    assert impact == pytest.approx(expected_impact, rel=1e-9)


def test_f3_backtest_zero_cap_breaches_and_zero_synthetic_rows() -> None:
    panel = make_multi_stock_panel(n_days=150, drift_annual=0.22, vol_annual=0.12, seed=65)
    bt = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        max_stock_weight=0.05,
        max_sector_weight=0.25,
        max_adv_participation=0.015,
        strict_pit=True,
    )
    bt._panel = panel
    res = bt.run_backtest()
    m = res.metrics

    assert type(bt.synthetic_rows) is int and bt.synthetic_rows == 0
    assert m["single_stock_cap_breaches"] == 0
    assert m["single_sector_cap_breaches"] == 0
    assert m["adv_cap_breaches"] == 0
    assert m["single_stock_max_observed_weight"] <= 0.05 + 1e-9
    assert m["single_sector_max_observed_weight"] <= 0.25 + 1e-9
    assert m["max_adv_participation_observed"] <= 0.015 + 1e-9


# ==============================================================================
# F4: Production Pipeline Integration & Dual-Tree Parity (5 tests)
# ==============================================================================


def test_f4_market_regime_detector_2d_and_dual_market_contracts() -> None:
    macro_bull = make_macro_indicator_df(n_days=120, bear_tail=False, vix_tail=14.0)
    detector = MarketRegimeDetector(n_regimes=3, rolling_window=20)
    detector.train(macro_bull)

    res_2d = detector.predict_2d_regime(macro_bull)
    assert set(res_2d.keys()) >= {"direction_code", "direction_label", "volatility_label", "combo_label"}
    assert res_2d["combo_label"] in {
        "BEAR_LOW_VOL",
        "BEAR_HIGH_VOL",
        "SIDEWAYS_LOW_VOL",
        "SIDEWAYS_HIGH_VOL",
        "BULL_LOW_VOL",
        "BULL_HIGH_VOL",
    }

    dual = detector.predict_dual_market_regime(macro_bull)
    assert set(dual.keys()) >= {"us_regime", "kr_regime", "decoupling_status", "correlation_20d"}
    assert math.isfinite(float(dual["correlation_20d"]))


def test_f4_cross_sectional_score_normalizer_bounds_and_nan_preservation() -> None:
    rng = np.random.default_rng(19)
    df = pd.DataFrame(
        {
            "symbol": [f"S{i}" for i in range(20)],
            "market": ["SP500"] * 10 + ["KOSPI"] * 10,
            "s1": rng.normal(0.0, 1.0, size=20),
            "s2": rng.uniform(10.0, 90.0, size=20),
        }
    )
    df.loc[2, "s1"] = np.nan
    df.loc[15, "s2"] = np.nan

    for method in ("winsorized_zscore", "percentile_rank"):
        norm = CrossSectionalScoreNormalizer(method=method, min_symbols_per_market=5)
        out = norm.normalize_scores(df, strategy_cols=["s1", "s2"], market_col="market")
        assert np.isnan(out.loc[2, "s1"])
        assert np.isnan(out.loc[15, "s2"])
        valid_s1 = out["s1"].dropna()
        valid_s2 = out["s2"].dropna()
        assert (valid_s1 >= 0.005 - 1e-9).all() and (valid_s1 <= 0.995 + 1e-9).all()
        assert (valid_s2 >= 0.005 - 1e-9).all() and (valid_s2 <= 0.995 + 1e-9).all()


def test_f4_factor_orthogonalizer_correlation_reduction_and_nan_restoration() -> None:
    rng = np.random.default_rng(23)
    base = rng.normal(0.5, 0.15, size=30)
    df = pd.DataFrame(
        {
            "symbol": [f"S{i}" for i in range(30)],
            "market": ["SP500"] * 15 + ["KOSPI"] * 15,
            "sector": ["Technology", "Financials", "Healthcare"] * 10,
            "f1": np.clip(base + rng.normal(0.0, 0.01, size=30), 0.01, 0.99),
            "f2": np.clip(base + rng.normal(0.0, 0.01, size=30), 0.01, 0.99),
            "f3": np.clip(base * 0.95 + rng.normal(0.0, 0.015, size=30), 0.01, 0.99),
        }
    )
    df.loc[4, "f2"] = np.nan
    df.loc[20, "f3"] = np.nan

    cols = ["f1", "f2", "f3"]
    corr_before = df[cols].corr().abs().values
    mean_off_before = (corr_before.sum() - len(cols)) / (len(cols) * (len(cols) - 1))

    orth = FactorOrthogonalizerEngine(default_method="pca_symmetric", preserve_consensus_pc1=False, preserve_top_k=0)
    out = orth.orthogonalize(df, strategy_cols=cols)

    assert np.isnan(out.loc[4, "f2"])
    assert np.isnan(out.loc[20, "f3"])
    valid_vals = out[cols].dropna().to_numpy(dtype=float)
    assert np.all((valid_vals >= 0.0 - 1e-9) & (valid_vals <= 1.0 + 1e-9))

    corr_after = out[cols].corr().abs().values
    mean_off_after = (corr_after.sum() - len(cols)) / (len(cols) * (len(cols) - 1))
    assert mean_off_after < mean_off_before


def test_f4_execution_oms_order_plan_krx_tick_and_sqlite_persistence() -> None:
    oms = ExecutionOMSEngine(db_path=":memory:", lot_size_krx=1)
    # KRX price 60,123 falls in [50,000, 200,000) -> 100 KRW tick
    assert oms.round_to_tick_size(60123.0, market="KOSPI") % 100 == 0

    preds = [
        {
            "symbol": "005930",
            "market": "KOSPI",
            "close_price": 60123.0,
            "adv": 5.0e11,
            "volatility_20d": 0.22,
            "expected_return": 0.08,
        },
        {
            "symbol": "AAPL",
            "market": "NASDAQ",
            "close_price": 185.37,
            "adv": 5.0e9,
            "volatility_20d": 0.20,
            "expected_return": 0.07,
        },
    ]
    weights = {"005930": 0.05, "AAPL": 0.05}
    plans = oms.generate_order_plan(
        top_predictions=preds,
        portfolio_weights=weights,
        total_capital=100_000_000.0,
        crisis_level="NORMAL",
        regime_label="BULL_LOW_VOL",
        use_leland_buffer=False,
    )
    assert len(plans) == 2
    krx_plan = next(p for p in plans if p["symbol"] == "005930")
    assert krx_plan["action"] == "BUY"
    assert krx_plan["target_price"] % 100 == 0
    assert krx_plan["quantity"] >= 1

    cnt = oms._get_conn().execute("SELECT COUNT(*) FROM order_plans").fetchone()[0]
    assert cnt == 2


def test_f4_dual_tree_parity_verifier_programmatic_pass() -> None:
    verifier = DualTreeParityVerifier(
        src_dir=PROJECT_ROOT / "src",
        target_dir=PROJECT_ROOT / "trading_system" / "src",
        file_pattern="*.py",
        strict_mode=True,
        min_files=378,
    )
    res = verifier.verify()
    assert res.status == "PASS"
    assert res.mismatch_count == 0
    assert res.only_in_source_count == 0
    assert res.identical_files >= 378
