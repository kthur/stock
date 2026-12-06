"""Tier 2: Boundary & Corner Case E2E tests (>=20 tests, >=5 per feature area F1-F4)."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd
import pytest

from scripts.verify_30year_stock_universe_backtest import verify_stock_universe_backtest_results
from scripts.verify_dual_tree_parity import DualTreeParityVerifier
from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.ai.factor_orthogonalizer import FactorOrthogonalizerEngine
from src.ai.score_normalizer import CrossSectionalScoreNormalizer
from src.analysis.regime_detector import MarketRegimeDetector
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_stock_universe_backtester import HistoricalStockUniverseBacktester
from src.execution.oms_engine import ExecutionOMSEngine, OrderPlanList
from src.execution.turnover_optimizer import TurnoverOptimizer
from src.risk.dynamic_regime_leverage_allocator import DynamicRegimeLeverageAllocator
from src.risk.portfolio_allocator import PortfolioAllocator
from src.risk.risk_manager import CrisisDetector, CrisisLevel, RiskManager
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator

from .conftest import (
    PROJECT_ROOT,
    make_30yr_panels,
    make_multi_stock_panel,
    make_strategy_scores_and_prices,
)


# ==============================================================================
# F1 Boundaries: Empty, Negative/Zero, Zero-Capital, Instant Bypass, Fallback (5)
# ==============================================================================


def test_f1_boundary_empty_dataframes_across_pipeline_components() -> None:
    norm = CrossSectionalScoreNormalizer()
    assert norm.normalize_scores(pd.DataFrame(), ["s1"]).empty

    orth = FactorOrthogonalizerEngine()
    assert orth.orthogonalize(pd.DataFrame(), ["s1", "s2"]).empty

    alloc = UnifiedPortfolioAllocator()
    assert alloc.allocate(pd.DataFrame(), {}).empty

    ens = EnsembleScoringEngine(config=None)
    ens_empty = ens.calculate_ensemble_score(regime="BULL_LOW_VOL", scores_df=pd.DataFrame())
    assert ens_empty.empty

    oms = ExecutionOMSEngine(db_path=":memory:")
    plans = oms.generate_order_plan([], {})
    assert isinstance(plans, list) and len(plans) == 0


def test_f1_boundary_negative_and_zero_expected_returns() -> None:
    lev_alloc = DynamicRegimeLeverageAllocator()
    cov = np.eye(3) * 0.04
    neg_mu = np.array([-0.03, -0.05, 0.0])
    weights, w_cash = lev_alloc.compute_fractional_kelly_weights(neg_mu, cov, leverage=1.0)
    assert np.allclose(weights, 0.0, atol=1e-12)
    assert float(w_cash) == pytest.approx(1.0, abs=1e-9)

    scores_df, prices_dict, _ = make_strategy_scores_and_prices(n_days=70, seed=13)
    for col in ("reg_score", "surge_score", "ll_score", "vcp_score", "vcp_ml_score", "lstm_score"):
        scores_df[col] = -0.20

    ens = EnsembleScoringEngine(config=None)
    out = ens.calculate_ensemble_score(
        regime="BEAR_HIGH_VOL",
        scores_df=scores_df,
        prices_dict=prices_dict,
        version=101,
    )
    assert not out.empty
    # version >= 101 allows negative ensemble_expected_return down to -50.0
    assert (out["ensemble_expected_return"] >= -50.0 - 1e-6).all()
    assert np.all(np.isfinite(out["ensemble_expected_return"].to_numpy(dtype=float)))


def test_f1_boundary_zero_capital_in_turnover_and_oms() -> None:
    opt = TurnoverOptimizer()
    res = opt.optimize_allocations(
        current_holdings={"AAPL": 0.4},
        target_allocations={"AAPL": 0.2, "MSFT": 0.5},
        total_capital=0.0,
    )
    assert res["AAPL"]["delta_amount"] == 0.0
    assert res["MSFT"]["delta_amount"] == 0.0

    oms = ExecutionOMSEngine(db_path=":memory:")
    preds = [
        {"symbol": "AAPL", "market": "NASDAQ", "close_price": 180.0, "adv": 1.0e9, "volatility_20d": 0.20},
        {"symbol": "005930", "market": "KOSPI", "close_price": 70000.0, "adv": 1.0e11, "volatility_20d": 0.20},
    ]
    plans = oms.generate_order_plan(
        top_predictions=preds,
        portfolio_weights={"AAPL": 0.25, "005930": 0.25},
        total_capital=0.0,
        crisis_level="NORMAL",
        use_leland_buffer=False,
    )
    buy_plans = [p for p in plans if "BUY" in str(p.get("action", "")).upper()]
    assert len(buy_plans) == 0


def test_f1_boundary_leland_instant_bypass_triggers() -> None:
    opt = TurnoverOptimizer(turnover_threshold_pct=0.05, min_rebalance_delta_krw=50_000.0)
    # 1) Fresh entry: 0 -> 0.05; 2) Full exit: 0.05 -> 0; 3) Severe drift: 0.04 -> 0.08 (>= 50% relative)
    current = {"NEW_BUY": 0.0, "FULL_EXIT": 0.05, "SEVERE_DRIFT": 0.04, "STEADY": 0.10}
    target = {"NEW_BUY": 0.05, "FULL_EXIT": 0.0, "SEVERE_DRIFT": 0.08, "STEADY": 0.101}
    vols = {s: 0.02 for s in current}
    mkts = {s: "NASDAQ" for s in current}

    res = opt.optimize_allocations(
        current_holdings=current,
        target_allocations=target,
        total_capital=100_000_000.0,
        use_leland_bands=True,
        rebalance_mode="boundary",
        volatilities=vols,
        market_map=mkts,
        preserve_budget=False,
        max_stock_weight=0.50,
    )
    assert res["NEW_BUY"]["action"] == "BUY"
    assert res["NEW_BUY"]["target_weight"] == pytest.approx(0.05, abs=1e-6)
    assert res["FULL_EXIT"]["action"] == "SELL"
    assert res["FULL_EXIT"]["target_weight"] == pytest.approx(0.0, abs=1e-6)
    assert res["SEVERE_DRIFT"]["action"] == "BUY"
    assert res["STEADY"]["action"] == "HOLD"


def test_f1_boundary_allocator_insufficient_price_history_heuristic_fallback() -> None:
    scores_df, prices_dict, sector_map = make_strategy_scores_and_prices(n_days=70, seed=17)
    ens = EnsembleScoringEngine(config=None).calculate_ensemble_score(
        regime="BULL_LOW_VOL",
        scores_df=scores_df,
        prices_dict=prices_dict,
    )
    # Provide only 1 valid symbol in prices_dict (< 2 required for covariance)
    only_one = {"AAPL": prices_dict["AAPL"]}
    alloc = UnifiedPortfolioAllocator(default_max_total_allocation=1.0)
    out = alloc.allocate(
        predictions_df=ens,
        prices_dict=only_one,
        total_portfolio_value=100_000_000.0,
        regime="BULL_LOW_VOL",
        sector_map=sector_map,
        top_n=15,
    )
    assert not out.empty
    assert len(out) <= 10
    assert float(out["weight"].sum()) == pytest.approx(1.0, abs=1e-4)
    assert np.all(np.isfinite(out["weight"].to_numpy(dtype=float)))


# ==============================================================================
# F2 Boundaries: Extreme/NaN VIX, Crisis Shocks, Ceilings, Short/Small Samples (5)
# ==============================================================================


def test_f2_boundary_extreme_and_nan_vix_failsafe() -> None:
    cd_nan = CrisisDetector()
    lvl_nan = cd_nan.evaluate(vix=float("nan"))
    assert lvl_nan != CrisisLevel.NONE
    assert lvl_nan in (CrisisLevel.WATCH, CrisisLevel.ACTIVE, CrisisLevel.SEVERE)

    cd_ext = CrisisDetector()
    lvl_ext = cd_ext.evaluate(vix=80.0, dd=-0.20)
    assert lvl_ext == CrisisLevel.SEVERE

    rm = RiskManager(portfolio_value=100_000_000.0)
    rm.crisis_detector.evaluate(vix=80.0, dd=-0.20)
    qty = rm.calculate_position_sizing(
        symbol="AAPL",
        entry_price=150.0,
        stop_loss_price=140.0,
        win_rate=0.60,
        win_loss_ratio=2.0,
        vix=80.0,
        atr=3.0,
    )
    assert qty == 0


def test_f2_boundary_crisis_volatility_shock_30yr_and_universe() -> None:
    # 30-year index backtester covering a 2020_COVID_SHOCK-style date window
    panels = make_30yr_panels(
        n_days=140,
        start_date="2019-11-01",
        crisis_window=(65, 95),
        seed=2020,
    )
    bt30 = Historical30YrBacktester(
        start_date=str(panels["SP500"].index[0].date()),
        end_date=str(panels["SP500"].index[-1].date()),
        rebalance_freq_days=10,
    )
    bt30._panels = panels
    bt30._prepare_matrices()
    res30 = bt30.run_simulation()
    assert math.isfinite(res30.sharpe_ratio)
    assert -100.0 <= res30.max_drawdown_pct <= 0.0
    assert any(r["is_crisis"] for r in res30.rebalance_records)

    # Stock universe backtester with crisis window
    panel_su = make_multi_stock_panel(
        n_days=140,
        start_date="2019-11-01",
        crisis_window=(75, 105),
        seed=2008,
    )
    bt_su = HistoricalStockUniverseBacktester(
        start_date=str(panel_su.dates[0].date()),
        end_date=str(panel_su.dates[-1].date()),
        rebalance_freq_days=10,
        strict_pit=True,
    )
    bt_su._panel = panel_su
    res_su = bt_su.run_backtest()
    assert math.isfinite(res_su.sharpe_ratio)
    assert -100.0 <= res_su.max_drawdown_pct <= 0.0
    assert any(r["is_crisis"] for r in res_su.rebalance_records)


def test_f2_boundary_crisis_allocation_ceilings() -> None:
    scores_df, prices_dict, sector_map = make_strategy_scores_and_prices(n_days=70, seed=31)
    ens_df = EnsembleScoringEngine(config=None).calculate_ensemble_score(
        regime="CRISIS",
        scores_df=scores_df,
        prices_dict=prices_dict,
    )
    alloc = UnifiedPortfolioAllocator(
        max_single_weight=0.10,
        max_sector_weight=0.25,
        default_max_total_allocation=1.0,
    )
    out = alloc.allocate(
        predictions_df=ens_df,
        prices_dict=prices_dict,
        total_portfolio_value=100_000_000.0,
        regime="CRISIS",
        sector_map=sector_map,
        top_n=20,
    )
    assert float(out["weight"].sum()) <= 0.15 + 1e-6

    # phase198 route returns 0.0 weights on CRISIS
    alpha_vec = pd.Series(
        ens_df["ensemble_expected_return"].to_numpy(dtype=float),
        index=ens_df["symbol"].tolist(),
    )
    res_198 = alloc.allocate_portfolio_phase198(alpha_vector=alpha_vec, regime="CRISIS")
    assert sum(abs(v) for v in res_198.target_weights.values()) == pytest.approx(0.0, abs=1e-9)
    assert res_198.net_leverage == pytest.approx(0.0, abs=1e-9)


def test_f2_boundary_regime_detector_empty_and_short_df_fallback() -> None:
    det = MarketRegimeDetector()
    res_empty = det.predict_2d_regime(pd.DataFrame())
    assert res_empty["combo_label"] in {
        "BEAR_LOW_VOL",
        "BEAR_HIGH_VOL",
        "SIDEWAYS_LOW_VOL",
        "SIDEWAYS_HIGH_VOL",
        "BULL_LOW_VOL",
        "BULL_HIGH_VOL",
    }

    short_df = pd.DataFrame(
        {"sp500_change": np.linspace(-0.5, 0.5, 10), "vix": np.full(10, 22.0)},
        index=pd.bdate_range("2024-01-01", periods=10),
    )
    res_short = det.predict_2d_regime(short_df)
    assert res_short["combo_label"] in {
        "BEAR_LOW_VOL",
        "BEAR_HIGH_VOL",
        "SIDEWAYS_LOW_VOL",
        "SIDEWAYS_HIGH_VOL",
        "BULL_LOW_VOL",
        "BULL_HIGH_VOL",
    }


def test_f2_boundary_evt_cvar_insufficient_samples_fallback() -> None:
    pa = PortfolioAllocator()
    evt_res = pa.estimate_evt_cvar(np.array([-0.02, 0.01, -0.01]))
    assert isinstance(evt_res, dict)
    assert "cvar" in evt_res
    assert math.isfinite(float(evt_res["cvar"]))


# ==============================================================================
# F3 Boundaries: ADV/Crowding, Saturation, Blacklist, Gates, Verifier Reject (5)
# ==============================================================================


def test_f3_boundary_oms_adv_cap_and_crowding_shock_throttle() -> None:
    oms = ExecutionOMSEngine(db_path=":memory:")
    # Use 50M ADV with realistic daily vol (0.015) so Gate 7.3 passes and 1.5% ADV cap binds: 0.015 * 50M = 750,000
    preds = [
        {
            "symbol": "005930",
            "market": "KOSPI",
            "close_price": 1000.0,
            "adv": 50_000_000.0,
            "volatility_20d": 0.015,
            "expected_return": 0.20,
        }
    ]
    plans_normal = oms.generate_order_plan(
        top_predictions=preds,
        portfolio_weights={"005930": 0.02},  # raw 2,000,000 KRW -> capped to 1.5% ADV = 750,000 KRW
        total_capital=100_000_000.0,
        max_adv_ratio=0.015,
        use_leland_buffer=False,
    )
    assert len(plans_normal) == 1
    assert plans_normal[0]["target_amount"] <= 750_000.0 + 1e-6

    # Crowding shock z=3.5 >= 3.0 -> throttles max_adv_participation to 0.005 -> <= 250,000 KRW
    plans_crowd = oms.generate_order_plan(
        top_predictions=preds,
        portfolio_weights={"005930": 0.02},
        total_capital=100_000_000.0,
        max_adv_ratio=0.015,
        crowding_shock_z=3.5,
        use_leland_buffer=False,
    )
    assert oms.is_factor_crowding_throttled is True
    assert len(plans_crowd) == 1
    assert plans_crowd[0]["target_amount"] <= 250_000.0 + 1e-6
    assert "TWAP" in str(plans_crowd[0]["execution_strategy"]).upper()


def test_f3_boundary_stock_and_sector_cap_saturation_and_redistribution() -> None:
    # Panel where first 8 stocks are Technology and remaining 12 are Financials/Healthcare/Industrials
    panel = make_multi_stock_panel(n_days=120, drift_annual=0.25, vol_annual=0.10, seed=40)
    for i in range(8):
        panel.sector_map[panel.symbols[i]] = "Technology"

    bt = HistoricalStockUniverseBacktester(
        max_stock_weight=0.05,
        max_sector_weight=0.25,
        top_k=20,
        strict_pit=True,
    )
    bt._panel = panel
    alphas = {sym: float(20 - idx) for idx, sym in enumerate(panel.symbols)}
    _, exec_w, _, _ = bt.allocate_portfolio(
        date=panel.dates[-1],
        alphas=alphas,
        regime="BULL_LOW_VOL",
        is_crisis=False,
        panel=panel,
        mkt_above_sma=True,
    )
    assert exec_w
    assert all(w <= 0.05 + 1e-6 for w in exec_w.values())
    sec_sums: Dict[str, float] = {}
    for s, w in exec_w.items():
        sec = panel.sector_map[s]
        sec_sums[sec] = sec_sums.get(sec, 0.0) + w
    assert all(tot <= 0.25 + 1e-6 for tot in sec_sums.values())
    # Must diversify beyond Technology rather than leaving rest unused
    assert len(sec_sums) >= 2


def test_f3_boundary_ensemble_blacklist_zero_volume_and_preferred_zeroing() -> None:
    scores_df, prices_dict, _ = make_strategy_scores_and_prices(n_days=70, seed=41)
    # Mark one blacklisted, one zero-volume, and add a Korean preferred stock (ends with 5)
    black_sym = "AAPL"
    zero_vol_sym = "MSFT"
    scores_df.loc[scores_df["symbol"] == zero_vol_sym, "volume"] = 0.0
    pref_row = dict(scores_df[scores_df["symbol"] == "005930"].iloc[0].to_dict(), symbol="005935")
    prices_dict["005935"] = prices_dict["005930"].copy()
    test_df = pd.concat([scores_df, pd.DataFrame([pref_row])], ignore_index=True)

    ens = EnsembleScoringEngine(config=None)
    out = ens.calculate_ensemble_score(
        regime="BULL_LOW_VOL",
        scores_df=test_df,
        prices_dict=prices_dict,
        sentiment_blacklist={black_sym},
    )
    for blocked in (black_sym, zero_vol_sym, "005935"):
        row = out.loc[out["symbol"] == blocked]
        assert not row.empty
        assert float(row["ensemble_score"].iloc[0]) == pytest.approx(0.0, abs=1e-9)
        assert float(row["ensemble_expected_return"].iloc[0]) == pytest.approx(0.0, abs=1e-9)


def test_f3_boundary_oms_gate11_low_irr_rejection_and_kill_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    oms = ExecutionOMSEngine(db_path=":memory:")
    preds = [
        {"symbol": "AAPL", "market": "NASDAQ", "close_price": 180.0, "adv": 1.0e9, "volatility_20d": 0.20},
        {"symbol": "MSFT", "market": "NASDAQ", "close_price": 320.0, "adv": 1.0e9, "volatility_20d": 0.20},
    ]
    weights = {"AAPL": 0.05, "MSFT": 0.05}

    # Gate 11 low-IRR rejection (pure factor risk, zero idiosyncratic variance -> IRR=0.0 < 0.70)
    b_loadings = np.array([[1.0], [1.0]], dtype=float)
    omega_f = np.array([[0.04]], dtype=float)
    d_idio = np.array([0.0, 0.0], dtype=float)
    rejected = oms.generate_order_plan(
        top_predictions=preds,
        portfolio_weights=weights,
        total_capital=100_000_000.0,
        use_leland_buffer=False,
        B_loadings=b_loadings,
        Omega_F=omega_f,
        D_idio=d_idio,
    )
    assert isinstance(rejected, OrderPlanList) and len(rejected) == 0

    # Kill switch via env var (zero repo file mutation)
    monkeypatch.setenv("KILL_SWITCH", "1")
    blocked_ks = oms.generate_order_plan(
        top_predictions=preds,
        portfolio_weights=weights,
        total_capital=100_000_000.0,
        use_leland_buffer=False,
    )
    assert isinstance(blocked_ks, OrderPlanList) and len(blocked_ks) == 0


def test_f3_boundary_verifier_mutation_rejection(tmp_path: Path) -> None:
    src_dir = PROJECT_ROOT / "benchmarks" / "30year"
    required = [
        "quant_benchmark_30year_stock_universe_report.md",
        "backtest_30year_stock_universe_summary.json",
        "backtest_30year_stock_universe_annual.csv",
        "backtest_30year_stock_universe_crisis.csv",
    ]
    for fname in required:
        shutil.copy2(src_dir / fname, tmp_path / fname)

    # First verify clean copy passes
    passed_clean, _ = verify_stock_universe_backtest_results(result_dir=tmp_path, strict=True)
    assert passed_clean is True

    # Mutate synthetic_rows=1 and net >= gross -> must strictly FAIL
    summary_path = tmp_path / "backtest_30year_stock_universe_summary.json"
    with open(summary_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["metadata"]["synthetic_rows"] = 1
    data["portfolio_overall"]["total_net_return_pct"] = data["portfolio_overall"]["total_gross_return_pct"] + 10.0
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

    passed_mut, report_mut = verify_stock_universe_backtest_results(result_dir=tmp_path, strict=True)
    assert passed_mut is False
    assert report_mut["failed_checks"] >= 1


# ==============================================================================
# F4 Boundaries: SEVERE OMS, Parity Fail Detection, Normalizer/Orthogonalizer, Daily Rebal (5)
# ==============================================================================


def test_f4_boundary_oms_severe_crisis_blocks_buy_allows_sell() -> None:
    oms = ExecutionOMSEngine(db_path=":memory:")
    preds = [
        {"symbol": "AAPL", "market": "NASDAQ", "close_price": 180.0, "adv": 1.0e9, "volatility_20d": 0.20, "change_pct": 0.01},
        {"symbol": "MSFT", "market": "NASDAQ", "close_price": 320.0, "adv": 1.0e9, "volatility_20d": 0.20, "change_pct": 0.01},
    ]
    # AAPL held at 0.20 -> target 0.0 (SELL liquidation); MSFT held at 0.0 -> target 0.10 (BUY blocked)
    plans = oms.generate_order_plan(
        top_predictions=preds,
        portfolio_weights={"MSFT": 0.10},
        current_holdings={"AAPL": 0.20},
        total_capital=100_000_000.0,
        crisis_level="SEVERE",
        regime_label="CRISIS",
        use_leland_buffer=False,
    )
    buy_syms = [p["symbol"] for p in plans if p.get("action") == "BUY"]
    sell_syms = [p["symbol"] for p in plans if p.get("action") == "SELL"]
    assert "MSFT" not in buy_syms
    assert "AAPL" in sell_syms


def test_f4_boundary_dual_tree_parity_detects_mismatch_and_missing_file(tmp_path: Path) -> None:
    src_tree = tmp_path / "src"
    tgt_tree = tmp_path / "trading_system" / "src"
    src_tree.mkdir(parents=True)
    tgt_tree.mkdir(parents=True)

    (src_tree / "mod_a.py").write_text("x = 1\n", encoding="utf-8")
    (tgt_tree / "mod_a.py").write_text("x = 2\n", encoding="utf-8")  # content mismatch
    (src_tree / "mod_b.py").write_text("y = 1\n", encoding="utf-8")  # missing in target
    (src_tree / "mod_c.py").write_text("z = 3\n", encoding="utf-8")  # >=2 files avoids single-tree proxy heuristic
    (tgt_tree / "mod_c.py").write_text("z = 3\n", encoding="utf-8")

    verifier = DualTreeParityVerifier(
        src_dir=src_tree,
        target_dir=tgt_tree,
        file_pattern="*.py",
        strict_mode=True,
        min_files=1,
    )
    res = verifier.verify()
    assert res.status == "FAIL"
    assert res.mismatch_count == 1
    assert res.only_in_source_count == 1


def test_f4_boundary_normalizer_single_row_zero_std_and_sparse_zeros() -> None:
    norm = CrossSectionalScoreNormalizer(method="winsorized_zscore", min_symbols_per_market=4)

    # Single row -> 0.50
    df_one = pd.DataFrame({"symbol": ["AAPL"], "market": ["NASDAQ"], "s1": [12.3]})
    out_one = norm.normalize_scores(df_one, ["s1"])
    assert float(out_one.loc[0, "s1"]) == pytest.approx(0.50, abs=1e-9)

    # Constant zero-std column -> 0.50
    df_const = pd.DataFrame({"symbol": [f"S{i}" for i in range(6)], "market": ["SP500"] * 6, "s1": [5.0] * 6})
    out_const = norm.normalize_scores(df_const, ["s1"])
    assert np.allclose(out_const["s1"].to_numpy(dtype=float), 0.50, atol=1e-9)

    # Sparse exact-zero isolation (>= 20% exact zeros in non-negative scores)
    df_sparse = pd.DataFrame(
        {
            "symbol": [f"Z{i}" for i in range(10)],
            "market": ["SP500"] * 10,
            "s1": [0.0, 0.0, 0.0, 0.0, 0.0, 0.1, 0.2, 0.4, 0.8, 1.0],
        }
    )
    out_sparse = norm.normalize_scores(df_sparse, ["s1"])
    assert np.allclose(out_sparse.loc[:4, "s1"].to_numpy(dtype=float), 0.50, atol=1e-9)
    assert (out_sparse.loc[5:, "s1"] >= 0.52 - 1e-9).all()
    assert (out_sparse.loc[5:, "s1"] <= 0.995 + 1e-9).all()


def test_f4_boundary_orthogonalizer_singular_constant_column_isolation() -> None:
    rng = np.random.default_rng(79)
    df = pd.DataFrame(
        {
            "symbol": [f"S{i}" for i in range(15)],
            "market": ["SP500"] * 15,
            "sector": ["Technology"] * 15,
            "const_col": np.full(15, 0.5),
            "f1": rng.uniform(0.1, 0.9, size=15),
            "f2": rng.uniform(0.1, 0.9, size=15),
        }
    )
    orth = FactorOrthogonalizerEngine()
    out = orth.orthogonalize(df, strategy_cols=["const_col", "f1", "f2"])
    assert np.all(np.isfinite(out[["const_col", "f1", "f2"]].to_numpy(dtype=float)))
    assert np.allclose(out["const_col"].to_numpy(dtype=float), 0.5, atol=1e-9)


def test_f4_boundary_stock_universe_max_weight_and_daily_rebalance_freq_1() -> None:
    panel = make_multi_stock_panel(n_days=90, drift_annual=0.20, vol_annual=0.10, seed=52)
    bt = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        max_stock_weight=0.03,
        max_sector_weight=0.25,
        rebalance_freq_days=1,
        strict_pit=True,
    )
    bt._panel = panel
    res = bt.run_backtest()
    assert res.metrics["total_rebalances"] >= 20
    assert res.metrics["single_stock_cap_breaches"] == 0
    assert res.metrics["single_stock_max_observed_weight"] <= 0.03 + 1e-9
