import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.config import TradingConfig
from src.execution.oms_engine import ExecutionOMSEngine
from src.execution.turnover_optimizer import TurnoverOptimizer, compute_asymmetric_leland_bands
from src.risk.portfolio_allocator import PortfolioAllocator
from src.risk.position_sizing import PortfolioAllocator as PositionSizingPortfolioAllocator
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator


def _make_prices(symbols, seed=7, n_days=90):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2024-01-01", periods=n_days, freq="B")
    out = {}
    for idx, sym in enumerate(symbols):
        rets = 0.0008 + rng.normal(0.0, 0.012 + 0.002 * idx, size=n_days)
        px = 100.0 * np.cumprod(1.0 + rets)
        out[sym] = pd.DataFrame({"Close": px}, index=dates)
    return out


class TestM3F7AllocationContracts:
    def test_f71_sub_100bps_v196_cross_section_no_100x_blowup(self):
        """M2->M3 unit contract: < 100 bps pct predictions must NOT be inflated 100x."""
        symbols = ["AAPL", "MSFT", "NVDA", "005930.KS"]
        prices = _make_prices(symbols, seed=11)
        df_preds = pd.DataFrame({
            "symbol": symbols,
            "market": ["NASDAQ", "NASDAQ", "NASDAQ", "KOSPI"],
            "ensemble_expected_return": [0.42, 0.31, 0.213, 0.15],
            "expected_excess_return_bps": [42.0, 31.0, 21.3, 15.0],
        })
        df_preds.attrs["expected_return_unit"] = "pct"
        df_preds.attrs["ensemble_version"] = 196

        alloc = UnifiedPortfolioAllocator(config=TradingConfig())
        res = alloc.allocate(
            predictions_df=df_preds,
            prices_dict=prices,
            total_portfolio_value=100_000_000.0,
            regime="CRISIS",
            top_n=4,
        )
        assert not res.empty
        assert res.attrs.get("predicted_return_unit") == "pct"
        out_map = dict(zip(res["symbol"], res["predicted_return"]))
        assert out_map["AAPL"] == pytest.approx(0.42, abs=1e-6)
        assert out_map["NVDA"] == pytest.approx(0.213, abs=1e-6)
        assert out_map["005930.KS"] == pytest.approx(0.15, abs=1e-6)

    def test_f71_200d_over_100pct_no_rank_inversion(self):
        """200d decimal (> 1.0) vs pct (> 100.0) must preserve monotonic ranking without inversion."""
        symbols = ["A1", "A2", "A3", "A4"]
        prices = _make_prices(symbols, seed=22)

        df_dec = pd.DataFrame({
            "symbol": symbols,
            "market": ["SP500"] * 4,
            "ensemble_expected_return": [1.20, 0.95, 0.50, 0.25],
        })
        df_dec.attrs["expected_return_unit"] = "decimal"

        df_pct = pd.DataFrame({
            "symbol": symbols,
            "market": ["SP500"] * 4,
            "ensemble_expected_return": [120.0, 95.0, 50.0, 25.0],
            "expected_excess_return_bps": [12000.0, 9500.0, 5000.0, 2500.0],
        })
        df_pct.attrs["expected_return_unit"] = "pct"

        alloc = UnifiedPortfolioAllocator()
        res_dec = alloc.allocate(df_dec, prices, total_portfolio_value=100_000_000.0, regime="BULL_LOW_VOL", top_n=4)
        res_pct = alloc.allocate(df_pct, prices, total_portfolio_value=100_000_000.0, regime="BULL_LOW_VOL", top_n=4)

        dec_map = dict(zip(res_dec["symbol"], res_dec["predicted_return"]))
        pct_map = dict(zip(res_pct["symbol"], res_pct["predicted_return"]))
        assert dec_map["A1"] > dec_map["A2"] > dec_map["A3"] > dec_map["A4"]
        assert dec_map["A1"] == pytest.approx(120.0, abs=1e-6)
        assert dec_map["A2"] == pytest.approx(95.0, abs=1e-6)
        for s in symbols:
            assert pct_map[s] == pytest.approx(dec_map[s], abs=1e-6)

    def test_f71_oms_explicit_unit_contract_sub_50bps(self, tmp_path):
        """OMS Gate 7.3 must distinguish 0.25% (pct) from 0.25 (25% decimal) using expected_return_unit."""
        db_path = str(tmp_path / "oms_unit_test.db")
        cfg = TradingConfig()
        oms = ExecutionOMSEngine(db_path=db_path, config=cfg)

        # 0.08% (8 bps) net alpha on a small-cap KRX stock (< 1B ADV -> 20 bps safety margin) must be blocked when unit='pct'
        preds_pct = [{
            "symbol": "005930.KS",
            "market": "KOSPI",
            "ensemble_expected_return": 0.08,
            "expected_return_unit": "pct",
            "close_price": 70000.0,
            "adv": 500_000_000.0,
            "action": "BUY",
        }]
        plans_pct = oms.generate_order_plan(preds_pct, {"005930.KS": 0.05}, total_capital=100_000_000.0)
        assert len(plans_pct) == 0

        # Same numeric 0.08 with explicit expected_return_unit='decimal' (8.0%) passes the hurdle
        preds_dec = [{
            "symbol": "005930.KS",
            "market": "KOSPI",
            "ensemble_expected_return": 0.08,
            "expected_return_unit": "decimal",
            "close_price": 70000.0,
            "adv": 500_000_000.0,
            "action": "BUY",
        }]
        plans_dec = oms.generate_order_plan(preds_dec, {"005930.KS": 0.05}, total_capital=100_000_000.0)
        assert len(plans_dec) == 1

    def test_f72_trading_config_threading_ensemble_and_allocator(self, monkeypatch):
        """TradingConfig & MARKET_COSTS_JSON overrides flow through EnsembleScoringEngine, UnifiedPortfolioAllocator & PortfolioAllocator."""
        override = {
            "JAPAN_TSE": {"stt": 0.0020, "brokerage": 0.0015, "spread_bps": 0.0030, "order_size": 100_000.0, "impact_coeff": 1.0},
            "NASDAQ": {"stt": 0.0005, "brokerage": 0.0010, "spread_bps": 0.0040},
        }
        monkeypatch.setenv("MARKET_COSTS_JSON", json.dumps(override))
        cfg = TradingConfig()

        assert cfg.get_order_size("JAPAN_TSE") == pytest.approx(100_000.0)
        assert cfg.get_market_impact_coeff("JAPAN_TSE") == pytest.approx(1.0)
        # NASDAQ one-way cost: (0.5 * 0.0005 + 0.0010 + 0.5 * 0.0040) * 10000 = 32.5 bps
        assert cfg.get_one_way_cost_bps("NASDAQ") == pytest.approx(32.5)

        u_alloc = UnifiedPortfolioAllocator(config=cfg)
        assert u_alloc.resolve_market_cost_bps(market="NASDAQ", config=cfg) == pytest.approx(32.5)
        # Legacy classmethod with config=None preserves 7.0 bps default
        assert UnifiedPortfolioAllocator.resolve_market_cost_bps(market="NASDAQ", config=None) == pytest.approx(7.0)

        p_alloc_cfg = PortfolioAllocator(config=cfg)
        p_alloc_default = PortfolioAllocator()
        c_cfg = p_alloc_cfg.estimate_transaction_cost_rate("AAPL", target_weight=0.05, market="NASDAQ", is_sell=True)
        c_def = p_alloc_default.estimate_transaction_cost_rate("AAPL", target_weight=0.05, market="NASDAQ", is_sell=True)
        assert c_cfg > c_def

        # EnsembleScoringEngine threads TradingConfig into international market friction
        ens = EnsembleScoringEngine(config=cfg)
        assert ens.config is cfg
        assert "0.40% spread" in ens.get_regime_reasoning_summary("BULL_LOW_VOL")

    def test_f73_vol_budget_reconciliation_and_mixed_posterior(self):
        """Reconcile TARGET_VOLS_PHASE198 vs REGIME_ADAPTIVE_RISK_BUDGET and mixed posterior precedence."""
        rb = UnifiedPortfolioAllocator.REGIME_ADAPTIVE_RISK_BUDGET
        assert rb["SIDEWAYS_LOW_VOL"]["target_vol"] > rb["SIDEWAYS_HIGH_VOL"]["target_vol"]

        blended = UnifiedPortfolioAllocator.resolve_regime_risk_budget(
            regime={"BULL_LOW_VOL": 0.50, "CRISIS": 0.50},
            vol_budget_mode="regime_adaptive",
        )
        assert blended["target_vol"] == pytest.approx(0.5 * 0.22 + 0.5 * 0.05)
        assert blended["max_exposure"] == pytest.approx(0.5 * 1.00 + 0.5 * 0.15)

        p198 = UnifiedPortfolioAllocator.resolve_regime_risk_budget(
            regime="BULL_LOW_VOL",
            vol_budget_mode="phase198",
        )
        assert p198["target_vol"] == pytest.approx(UnifiedPortfolioAllocator.TARGET_VOLS_PHASE198["BULL_LOW_VOL"])

        expl = UnifiedPortfolioAllocator.resolve_regime_risk_budget(
            regime="BULL_LOW_VOL",
            vol_budget_mode="explicit",
            default_target_vol=0.11,
        )
        assert expl["target_vol"] == pytest.approx(0.11)

        # Mixed regime_budget_already_applied=True must NOT let Bull Kelly override max_exposure=0.575 to 1.0
        symbols = ["AAPL", "MSFT", "NVDA"]
        prices = _make_prices(symbols, seed=33)
        rets = pd.DataFrame({s: prices[s]["Close"].pct_change().dropna() for s in symbols})
        cov = rets.cov().to_numpy()
        alloc = UnifiedPortfolioAllocator(
            target_volatility=blended["target_vol"],
            default_max_total_allocation=blended["max_exposure"],
            regime_budget_already_applied=True,
        )
        w_scaled, eff_alloc = alloc.apply_target_volatility_scaling(
            np.array([0.4, 0.3, 0.3]),
            cov,
            regime={"BULL_LOW_VOL": 0.50, "CRISIS": 0.50},
            expected_returns=np.array([0.50, 0.45, 0.40]),
            returns_are_percentage=False,
        )
        assert eff_alloc <= blended["max_exposure"] + 1e-6
        assert float(np.sum(w_scaled)) <= blended["max_exposure"] + 1e-6

    def test_f74_position_sizing_config_and_predicted_return_unit_propagation(self, monkeypatch):
        """position_sizing.PortfolioAllocator honors TradingConfig and propagates predicted_return_unit."""
        override = {
            "NASDAQ": {"stt": 0.0020, "brokerage": 0.0020, "spread_bps": 0.0100},
        }
        monkeypatch.setenv("MARKET_COSTS_JSON", json.dumps(override))
        cfg = TradingConfig()

        symbols = ["AAPL", "MSFT"]
        prices = _make_prices(symbols, seed=41)
        df_pct = pd.DataFrame({
            "symbol": symbols,
            "market": ["NASDAQ", "NASDAQ"],
            "ensemble_expected_return": [0.42, 0.31],
            "expected_excess_return_bps": [42.0, 31.0],
        })
        df_pct.attrs["expected_return_unit"] = "pct"

        ps_cfg = PositionSizingPortfolioAllocator(target_horizon=None, max_total_allocation=0.95, config=cfg)
        res_pct = ps_cfg.allocate(df_pct, prices, total_portfolio_value=100_000_000.0, use_kelly=True)
        assert not res_pct.empty
        assert res_pct.attrs.get("predicted_return_unit") == "pct"
        ret_map = dict(zip(res_pct["symbol"], res_pct["predicted_return"]))
        assert ret_map["AAPL"] == pytest.approx(0.42, abs=1e-6)

        # Single-horizon non-net path honors cfg.get_one_way_cost_bps when config is set
        df_single = pd.DataFrame({
            "symbol": symbols,
            "market": ["NASDAQ", "NASDAQ"],
            10: [0.08, 0.06],
        })
        df_single.attrs["expected_return_unit"] = "decimal"
        ps_def = PositionSizingPortfolioAllocator(target_horizon=10, config=None)
        ps_ovr = PositionSizingPortfolioAllocator(target_horizon=10, config=cfg)
        res_def = ps_def.allocate(df_single, prices, total_portfolio_value=100_000_000.0)
        res_ovr = ps_ovr.allocate(df_single, prices, total_portfolio_value=100_000_000.0)
        assert res_def.attrs.get("predicted_return_unit") == "decimal"
        assert res_ovr.attrs.get("predicted_return_unit") == "decimal"
        assert float(res_ovr["net_return"].iloc[0]) < float(res_def["net_return"].iloc[0])

        # Decimal > 1.0 (e.g. 200d 120%) propagates predicted_return_unit="decimal"
        df_big_dec = pd.DataFrame({
            "symbol": symbols,
            "market": ["NASDAQ", "NASDAQ"],
            "ensemble_expected_return": [1.20, 0.85],
        })
        df_big_dec.attrs["expected_return_unit"] = "decimal"
        res_big = ps_cfg.allocate(df_big_dec, prices, total_portfolio_value=100_000_000.0)
        assert res_big.attrs.get("predicted_return_unit") == "decimal"
        assert dict(zip(res_big["symbol"], res_big["predicted_return"]))["AAPL"] == pytest.approx(1.20, abs=1e-6)

    def test_f75_turnover_optimizer_trading_config_threading(self, monkeypatch):
        """TurnoverOptimizer delegates resolve_cost_bps to TradingConfig when provided and preserves legacy defaults when None."""
        override = {
            "NASDAQ": {"stt": 0.0005, "brokerage": 0.0010, "spread_bps": 0.0040},
        }
        monkeypatch.setenv("MARKET_COSTS_JSON", json.dumps(override))
        cfg = TradingConfig()

        opt_default = TurnoverOptimizer()
        opt_cfg = TurnoverOptimizer(config=cfg)

        assert opt_default.resolve_cost_bps("AAPL", market="NASDAQ") == pytest.approx(7.0)
        assert opt_default.resolve_cost_bps("091990.KQ") == pytest.approx(35.0)
        assert opt_default.resolve_cost_bps("005930.KS") == pytest.approx(25.0)
        assert opt_cfg.resolve_cost_bps("AAPL", market="NASDAQ") == pytest.approx(32.5)

        bands_def = opt_default.compute_leland_bands(
            {"AAPL": 0.10},
            volatilities={"AAPL": 0.025},
            market_map={"AAPL": "NASDAQ"},
        )
        bands_cfg = opt_cfg.compute_leland_bands(
            {"AAPL": 0.10},
            volatilities={"AAPL": 0.025},
            market_map={"AAPL": "NASDAQ"},
        )
        assert (bands_cfg["AAPL"][2] - bands_cfg["AAPL"][0]) > (bands_def["AAPL"][2] - bands_def["AAPL"][0])

        asym = compute_asymmetric_leland_bands(target_weight=0.05, pnl_ratio=0.02, config=cfg)
        assert asym["upper"] > asym["lower"]
