"""
tests/test_m3_backtest_turnover_multi_horizon.py — Milestone M3 Verification Suite

Covers:
1. compute_multi_horizon_evaluation() across rolling_5d/10d/20d/60d/120d/252d,
   intra-window max_drawdown_pct, dual placement, and adversarial edge cases.
2. TurnoverOptimizer 18-market cost/threshold/alias coverage, short-ticker & suffix
   non-misclassification, multi-currency delta, and optional max_stock_weight cap.
3. HistoricalStockUniversePipeline & HistoricalStockUniverseBacktester 18-market support,
   strict_pit=True zero-synthetic offline execution, truthful synthetic_rows propagation,
   TurnoverOptimizer wiring in allocate_portfolio(), and cap/crisis enforcement.
4. Multi-horizon [5, 10, 20, 60, 120]-day alpha blending, causal invariance,
   evaluate_cadences_and_frictions(), and root CLI script execution.
"""

from __future__ import annotations

import math
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any, Dict

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TRADING_SYSTEM_DIR = PROJECT_ROOT / "trading_system"
for p in (str(PROJECT_ROOT), str(TRADING_SYSTEM_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from src.config import MARKET_COST_REGISTRY
from src.execution.turnover_optimizer import TurnoverOptimizer
from src.backtest.historical_stock_universe_pipeline import (
    GLOBAL_MARKETS,
    HistoricalStockUniversePipeline,
    StockListingMetadata,
    TARGET_MARKETS,
    get_market_currency,
    normalize_market,
)
from src.backtest.historical_stock_universe_backtester import (
    BacktestSimulationResult,
    HistoricalStockUniverseBacktester,
)


def _make_mock_result(daily_returns: pd.Series, max_drawdown_pct: float = -5.0) -> BacktestSimulationResult:
    return BacktestSimulationResult(
        summary={"active_win_rate": 80.0},
        annual_distribution=pd.DataFrame(),
        crisis_breakdown=pd.DataFrame(),
        weights_history=pd.DataFrame(),
        daily_curve=pd.DataFrame(),
        equity_curve=pd.Series(dtype=float),
        daily_returns=daily_returns,
        gross_returns=daily_returns,
        gross_equity_curve=pd.Series(dtype=float),
        turnover_series=pd.Series(dtype=float),
        friction_series=pd.Series(dtype=float),
        friction_bps_series=pd.Series(dtype=float),
        rebalance_records=[],
        metrics={},
        initial_capital=100_000_000.0,
        final_equity=150_000_000.0,
        cagr_pct=28.0,
        sharpe_ratio=2.4,
        sortino_ratio=3.2,
        calmar_ratio=3.0,
        max_drawdown_pct=max_drawdown_pct,
        annualized_volatility_pct=10.0,
        win_rate_pct=65.0,
        profit_factor=1.8,
        total_gross_return_pct=55.0,
        total_net_return_pct=50.0,
        total_turnover=12.0,
        annualized_turnover=1.5,
        total_friction_bps=250.0,
    )


class TestM3ComputeMultiHorizonEvaluation(unittest.TestCase):
    def setUp(self) -> None:
        self.bt = HistoricalStockUniverseBacktester.__new__(HistoricalStockUniverseBacktester)
        self.bt.risk_free_rate = 0.02

    def test_all_six_horizons_present_dual_placed_and_mdd_from_returns(self) -> None:
        rng = np.random.RandomState(42)
        daily = pd.Series(rng.normal(0.0012, 0.01, 320))
        res = _make_mock_result(daily)
        mhe = self.bt.compute_multi_horizon_evaluation(res)

        expected_keys = [
            "rolling_5d",
            "rolling_10d",
            "rolling_20d",
            "rolling_60d",
            "rolling_120d",
            "rolling_252d",
        ]
        for k in expected_keys:
            self.assertIn(k, mhe["horizons"])
            self.assertIn(k, mhe)
            self.assertEqual(mhe[k], mhe["horizons"][k])
            h_data = mhe["horizons"][k]
            self.assertIn("max_drawdown_pct", h_data)
            self.assertTrue(math.isfinite(h_data["max_drawdown_pct"]))
            self.assertLessEqual(h_data["max_drawdown_pct"], 0.0)
            self.assertGreaterEqual(h_data["max_drawdown_pct"], -100.0)
            self.assertTrue(math.isfinite(h_data["realized_cagr_pct"]))

        self.assertEqual(self.bt._build_multi_horizon_evaluation(res), mhe)

    def test_wipeout_and_below_zero_bases_do_not_produce_nan_complex_or_pass(self) -> None:
        for val in (-1.0, -1.5):
            daily = pd.Series(np.full(260, val, dtype=float))
            res = _make_mock_result(daily)
            mhe = self.bt.compute_multi_horizon_evaluation(res)
            for k in ("rolling_5d", "rolling_10d", "rolling_20d", "rolling_60d", "rolling_120d", "rolling_252d"):
                h_data = mhe["horizons"][k]
                self.assertIsInstance(h_data["realized_cagr_pct"], float)
                self.assertTrue(math.isfinite(h_data["realized_cagr_pct"]))
                self.assertEqual(h_data["realized_cagr_pct"], -100.0)
                self.assertEqual(h_data["min_cagr_pct"], -100.0)
                self.assertEqual(h_data["max_drawdown_pct"], -100.0)
                self.assertEqual(h_data["status"], "FAIL")

    def test_extreme_burst_overflow_and_inf_inputs_sanitized(self) -> None:
        arr = np.full(260, 0.50, dtype=float)
        arr[3] = np.inf
        arr[7] = -np.inf
        arr[12] = np.nan
        res = _make_mock_result(pd.Series(arr))
        mhe = self.bt.compute_multi_horizon_evaluation(res)

        for k in ("rolling_5d", "rolling_10d", "rolling_20d", "rolling_60d", "rolling_120d", "rolling_252d"):
            h_data = mhe["horizons"][k]
            for metric in ("realized_cagr_pct", "median_cagr_pct", "min_cagr_pct", "max_cagr_pct", "max_drawdown_pct"):
                self.assertTrue(math.isfinite(h_data[metric]), f"{k}.{metric} not finite: {h_data[metric]}")

    def test_short_series_and_all_nan_fallback(self) -> None:
        short_res = _make_mock_result(pd.Series([0.01, -0.02, 0.005]), max_drawdown_pct=-3.4)
        mhe_short = self.bt.compute_multi_horizon_evaluation(short_res)
        for k in ("rolling_5d", "rolling_10d", "rolling_20d", "rolling_60d", "rolling_120d", "rolling_252d"):
            self.assertEqual(mhe_short["horizons"][k]["max_drawdown_pct"], -3.4)

        nan_res = _make_mock_result(pd.Series([np.nan] * 30), max_drawdown_pct=-4.2)
        mhe_nan = self.bt.compute_multi_horizon_evaluation(nan_res)
        self.assertEqual(mhe_nan["horizons"]["rolling_5d"]["max_drawdown_pct"], -4.2)
        self.assertEqual(mhe_nan["horizons"]["rolling_60d"]["status"], "PASS")


class TestM3TurnoverOptimizer18Markets(unittest.TestCase):
    def setUp(self) -> None:
        self.opt = TurnoverOptimizer()

    def test_all_18_markets_and_aliases_supported(self) -> None:
        for mkt in MARKET_COST_REGISTRY:
            self.assertIn(mkt, self.opt.MARKET_COST_BPS)
            self.assertIn(mkt, self.opt.market_thresholds)
            cost = self.opt.resolve_cost_bps("TEST_SYM", market=mkt)
            self.assertGreater(cost, 0.0)

        # Exact legacy 5-market values
        self.assertEqual(self.opt.resolve_cost_bps("005930", market="KOSPI"), 25.0)
        self.assertEqual(self.opt.resolve_cost_bps("247540", market="KOSDAQ"), 35.0)
        self.assertEqual(self.opt.resolve_cost_bps("AAPL", market="SP500"), 5.0)
        self.assertEqual(self.opt.resolve_cost_bps("MSFT", market="NASDAQ"), 7.0)
        self.assertEqual(self.opt.resolve_cost_bps("SAIA", market="RUSSELL2000"), 16.0)

        # International aliases
        for alias in (
            "KRX", "US", "S&P500", "NYSE", "AMEX", "RUSSELL",
            "CHINA", "SSE", "SZSE", "JAPAN", "TSE", "NIKKEI", "TOPIX",
            "INDIA", "NSE", "BSE", "EUROPE", "STOXX", "VIETNAM", "HOSE",
            "TAIWAN", "TWSE", "AUSTRALIA", "ASX", "BRAZIL", "B3",
            "HKEX", "HONGKONG", "SINGAPORE", "SGX", "CANADA", "TSX",
        ):
            self.assertIn(alias, self.opt.MARKET_COST_BPS)
            self.assertIn(alias, self.opt.market_thresholds)

    def test_short_ticker_and_suffix_not_misclassified_as_us(self) -> None:
        mmap = {"RY": "CANADA_TSX", "BHP": "AUSTRALIA_ASX", "D05": "SINGAPORE_SGX"}
        self.assertNotEqual(self.opt.resolve_threshold("RY", market_map=mmap), 0.025)
        self.assertNotEqual(self.opt.resolve_threshold("BHP", market_map=mmap), 0.025)
        self.assertNotEqual(self.opt.resolve_threshold("D05", market_map=mmap), 0.025)

        self.assertEqual(self.opt.resolve_cost_bps("RY", market=mmap["RY"]), 9.0)
        self.assertEqual(self.opt.resolve_cost_bps("BHP", market=mmap["BHP"]), 10.0)
        self.assertEqual(self.opt.resolve_cost_bps("D05", market=mmap["D05"]), 11.0)

        # Suffixed 5-char European tickers without market_map must not hit US heuristic
        self.assertEqual(self.opt.resolve_cost_bps("MC.PA"), 20.0)
        self.assertEqual(self.opt.resolve_cost_bps("AZN.L"), 20.0)
        self.assertAlmostEqual(self.opt.resolve_threshold("MC.PA"), self.opt.market_thresholds["EUROPE_STOXX"])
        self.assertAlmostEqual(self.opt.resolve_threshold("AZN.L"), self.opt.market_thresholds["EUROPE_STOXX"])

    def test_optional_max_stock_weight_cap_and_backward_compat(self) -> None:
        # With max_stock_weight=0.05, Leland upper band U_i > 0.05 must still clamp <= 0.05
        res_capped = self.opt.optimize_allocations(
            current_holdings={"AAPL": 0.12},
            target_allocations={"AAPL": 0.05},
            total_capital=100_000_000.0,
            use_leland_bands=True,
            rebalance_mode="boundary",
            unrealized_returns={"AAPL": 0.25},
            preserve_budget=False,
            max_stock_weight=0.05,
        )
        self.assertLessEqual(res_capped["AAPL"]["target_weight"], 0.05 + 1e-9)

        # Without max_stock_weight, test_d28-style portfolio budget preservation stays > 0.20
        res_legacy = self.opt.optimize_allocations(
            current_holdings={"A": 0.20, "B": 0.20, "C": 0.20, "D": 0.20, "E": 0.20},
            target_allocations={"A": 0.28, "B": 0.17, "C": 0.20, "D": 0.20, "E": 0.15},
            total_capital=100_000_000.0,
        )
        self.assertAlmostEqual(sum(d["target_weight"] for d in res_legacy.values()), 1.0, places=4)
        self.assertGreater(res_legacy["A"]["target_weight"], 0.25)

    def test_currency_delta_mapping_for_international_currencies(self) -> None:
        # 10M JPY portfolio: 5000 JPY min delta -> 0.05% weight delta on 10M = 5000 JPY; 0.04% = 4000 JPY < 5000 -> HOLD
        res_jpy = self.opt.optimize_allocations(
            current_holdings={"7203.T": 0.10},
            target_allocations={"7203.T": 0.14},
            total_capital=10_000_000.0,
            currency="JPY",
        )
        self.assertEqual(res_jpy["7203.T"]["action"], "BUY")


class TestM3PipelineAndBacktester18MarketStrictPIT(unittest.TestCase):
    def test_pipeline_18_market_strict_pit_zero_synthetic_and_skips_missing(self) -> None:
        pipe = HistoricalStockUniversePipeline(strict_pit=True)
        # Register an uncached international symbol; strict_pit must skip it cleanly while keeping cached symbols
        pipe.universe.register_symbol(
            StockListingMetadata(
                symbol="MISSING_JP_TEST.T",
                name="Missing Test Co",
                market="JAPAN_TSE",
                sector="Consumer Discretionary",
                listing_date=pd.to_datetime("2000-01-01"),
                currency="JPY",
            )
        )
        panel = pipe.load_30year_stock_universe_panel(
            start_date="1996-01-01",
            end_date="2026-08-31",
            markets=GLOBAL_MARKETS,
            symbols_per_market=1000,
        )
        synth = pipe.get_synthetic_row_count()
        self.assertIs(type(synth), int)
        self.assertEqual(synth, 0)
        self.assertGreaterEqual(len(panel.symbols), 106)
        core_loaded = [s for s in panel.symbols if panel.market_map.get(s) in TARGET_MARKETS]
        self.assertEqual(len(core_loaded), 106)
        self.assertNotIn("MISSING_JP_TEST.T", panel.symbols)
        self.assertEqual(panel.symbols, list(panel.price_tensor.keys()))
        self.assertEqual(get_market_currency("JAPAN_TSE"), "JPY")
        self.assertEqual(normalize_market("KRX"), "KOSPI")

    def test_backtester_18_market_frictions_and_truthful_synthetic_rows(self) -> None:
        for mkt in MARKET_COST_REGISTRY:
            self.assertIn(mkt, HistoricalStockUniverseBacktester.MARKET_FRICTIONS)

        # Default strict_pit=True when pipeline=None
        bt_default = HistoricalStockUniverseBacktester(start_date="2023-01-01", end_date="2023-06-30")
        self.assertTrue(bt_default.strict_pit)
        res = bt_default.run_backtest()
        self.assertIs(type(bt_default.synthetic_rows), int)
        self.assertEqual(bt_default.synthetic_rows, 0)
        self.assertLessEqual(res.total_net_return_pct, res.total_gross_return_pct)

        # Truthful propagation when a pipeline reports non-zero synthetic rows
        class _SyntheticProbePipeline(HistoricalStockUniversePipeline):
            def get_synthetic_row_count(self) -> int:
                return 42

        bt_probe = HistoricalStockUniverseBacktester(
            pipeline=_SyntheticProbePipeline(strict_pit=True),
            start_date="2023-01-01",
            end_date="2023-03-31",
        )
        bt_probe.run_backtest()
        self.assertEqual(bt_probe.synthetic_rows, 42)

    def test_turnover_optimizer_wired_in_allocate_portfolio_and_caps(self) -> None:
        bt = HistoricalStockUniverseBacktester(
            start_date="2022-01-01",
            end_date="2023-12-31",
            rebalance_freq_days=10,
        )
        panel = bt.load_panel()
        eval_date = pd.Timestamp("2023-03-15")

        calls: list[Dict[str, Any]] = []
        orig_opt = bt.turnover_optimizer.optimize_allocations

        def _spy_opt(*args: Any, **kwargs: Any) -> Dict[str, Dict[str, Any]]:
            calls.append(dict(kwargs))
            res = orig_opt(*args, **kwargs)
            # Adversarially inflate first symbol to test post-optimization cap clamping
            for k in list(res.keys())[:1]:
                res[k]["target_weight"] = 0.20
            return res

        bt.turnover_optimizer.optimize_allocations = _spy_opt  # type: ignore[method-assign]

        curr = {s: 0.04 for s in panel.symbols[:10]}
        targ_w, exec_w, turnover, fric_bps = bt.allocate_portfolio(
            date=eval_date,
            current_weights=curr,
            regime="BULL_LOW_VOL",
            is_crisis=False,
            panel=panel,
            portfolio_value=100_000_000.0,
            macro={"ret_20d": 0.04, "vol_20d": 0.12},
            mkt_above_sma=True,
        )

        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0]["use_leland_bands"], True)
        self.assertIs(calls[0]["preserve_budget"], True)
        self.assertEqual(calls[0]["max_stock_weight"], bt.max_stock_weight)
        # Daily volatility units (not annualized)
        for v in calls[0]["volatilities"].values():
            self.assertLessEqual(v, 0.15)

        # Caps strictly enforced
        for w in targ_w.values():
            self.assertLessEqual(w, 0.05 + 1e-6)
        for w in exec_w.values():
            self.assertLessEqual(w, 0.05 + 1e-6)
        self.assertLessEqual(sum(targ_w.values()), 1.00 + 1e-6)
        self.assertLessEqual(sum(exec_w.values()), 1.00 + 1e-6)

        sec_totals: Dict[str, float] = {}
        for s, w in exec_w.items():
            sec = panel.sector_map.get(s, "Industrials")
            sec_totals[sec] = sec_totals.get(sec, 0.0) + w
        for tot in sec_totals.values():
            self.assertLessEqual(tot, 0.25 + 1e-6)

        # Crisis liquidation must exit target to {} and reduce executed exposure (within 1.5% ADV cap)
        targ_c, exec_c, _, _ = bt.allocate_portfolio(
            date=eval_date,
            current_weights=curr,
            regime="CRISIS",
            is_crisis=True,
            panel=panel,
            portfolio_value=100_000_000.0,
            macro={"ret_20d": -0.25, "vol_20d": 0.45},
        )
        self.assertEqual(targ_c, {})
        self.assertLess(sum(exec_c.values()), sum(curr.values()))
        for s, w in exec_c.items():
            self.assertLess(w, curr[s])

        # Within 1.5% ADV (smaller capital), crisis liquidation exits completely to {}
        targ_c2, exec_c2, _, _ = bt.allocate_portfolio(
            date=eval_date,
            current_weights=curr,
            regime="CRISIS",
            is_crisis=True,
            panel=panel,
            portfolio_value=10_000_000.0,
            macro={"ret_20d": -0.25, "vol_20d": 0.45},
        )
        self.assertEqual(targ_c2, {})
        self.assertEqual(exec_c2, {})


class TestM3MultiHorizonAlphaAndCadences(unittest.TestCase):
    def test_multi_horizon_alpha_blending_and_causality(self) -> None:
        bt = HistoricalStockUniverseBacktester(start_date="2020-01-01", end_date="2023-12-31")
        panel = bt.load_panel()
        eval_date = pd.Timestamp("2022-06-15")

        s_unified = bt.compute_alpha_scores(eval_date, "BULL_LOW_VOL", panel=panel)
        s_5d = bt.compute_alpha_scores(eval_date, "BULL_LOW_VOL", panel=panel, target_horizon=5)
        s_120d = bt.compute_alpha_scores(eval_date, "BULL_LOW_VOL", panel=panel, target_horizon=120)

        self.assertGreater(len(s_unified), 0)
        self.assertEqual(set(s_unified.keys()), set(s_5d.keys()))
        self.assertEqual(set(s_unified.keys()), set(s_120d.keys()))
        # Different horizon signals must differentiate scores
        diffs = [abs(s_5d[k] - s_120d[k]) for k in s_unified]
        self.assertGreater(max(diffs), 1e-6)

    def test_evaluate_cadences_and_frictions_offline(self) -> None:
        bt = HistoricalStockUniverseBacktester(
            start_date="2022-01-01",
            end_date="2023-12-31",
            rebalance_freq_days=10,
        )
        report = bt.evaluate_cadences_and_frictions(
            cadences=[5, 10, 20, 60, 120],
            start_date="2022-01-01",
            end_date="2023-12-31",
        )
        self.assertIn(report["optimal_cadence_days"], [5, 10, 20, 60, 120])
        self.assertEqual(bt.rebalance_freq_days, 10)  # state restored

        for c in (5, 10, 20, 60, 120):
            key = f"{c}d"
            self.assertIn(key, report["unified_by_cadence"])
            self.assertIn(key, report["per_horizon_comparison"])
            entry = report["unified_by_cadence"][key]
            self.assertEqual(entry["synthetic_rows"], 0)
            self.assertLessEqual(entry["total_net_return_pct"], entry["total_gross_return_pct"])
            self.assertEqual(entry["institutional_invariants"]["single_stock_cap_breaches"], 0)
            self.assertEqual(entry["institutional_invariants"]["single_sector_cap_breaches"], 0)
            self.assertEqual(entry["institutional_invariants"]["adv_cap_breaches"], 0)
            mhe = entry["multi_horizon_evaluation"]
            for h_key in ("rolling_5d", "rolling_10d", "rolling_20d", "rolling_60d", "rolling_120d", "rolling_252d"):
                self.assertIn(h_key, mhe["horizons"])
                self.assertIn("max_drawdown_pct", mhe["horizons"][h_key])

    def test_evaluate_cadences_enforces_baseline_mdd_14_first_with_18_fallback(self) -> None:
        bt = HistoricalStockUniverseBacktester.__new__(HistoricalStockUniverseBacktester)
        bt.rebalance_freq_days = 10
        bt._panel = object()
        bt.start_date = "2020-01-01"
        bt.end_date = "2021-12-31"
        bt.risk_free_rate = 0.02
        bt.synthetic_rows = 0

        def _fake_result(cagr: float, mdd: float) -> BacktestSimulationResult:
            r = _make_mock_result(pd.Series([0.001] * 300), max_drawdown_pct=mdd)
            r.cagr_pct = cagr
            r.sharpe_ratio = 1.1
            r.total_net_return_pct = 50.0
            r.total_gross_return_pct = 55.0
            r.summary = {
                "active_win_rate_pct": 70.0,
                "single_stock_cap_breaches": 0,
                "single_sector_cap_breaches": 0,
                "adv_cap_breaches": 0,
            }
            return r

        # Scenario 1: 5d has higher CAGR (10.79%) but MDD -15.57% (fails -14.00% baseline, passes -18.00%);
        # 10d has 9.96% CAGR and MDD -13.98% (passes -14.00% baseline) -> 10d must be selected.
        def _run_mixed(start_date=None, end_date=None, target_horizon=None):
            if bt.rebalance_freq_days == 5:
                return _fake_result(10.79, -15.57)
            return _fake_result(9.96, -13.98)

        bt.run_backtest = _run_mixed  # type: ignore[method-assign]
        rep1 = bt.evaluate_cadences_and_frictions(cadences=[5, 10], panel=bt._panel)
        self.assertEqual(rep1["optimal_cadence_days"], 10)
        self.assertEqual(rep1["selection_tier"], "baseline_mdd_-14.00pct")
        self.assertEqual(rep1["highest_cagr_master_hurdle_cadence_days"], 5)
        self.assertFalse(rep1["unified_by_cadence"]["5d"]["baseline_mdd_compliant"])
        self.assertTrue(rep1["unified_by_cadence"]["5d"]["master_hurdle_compliant"])
        self.assertFalse(rep1["unified_by_cadence"]["5d"]["guardrail_compliant"])
        self.assertTrue(rep1["unified_by_cadence"]["10d"]["baseline_mdd_compliant"])
        self.assertTrue(rep1["unified_by_cadence"]["10d"]["master_hurdle_compliant"])
        self.assertTrue(rep1["unified_by_cadence"]["10d"]["guardrail_compliant"])

        # Scenario 2: None satisfy -14.00%, both satisfy -18.00% -> fallback to -18.00% highest CAGR (5d).
        def _run_master_only(start_date=None, end_date=None, target_horizon=None):
            if bt.rebalance_freq_days == 5:
                return _fake_result(10.79, -15.57)
            return _fake_result(9.96, -14.50)

        bt.run_backtest = _run_master_only  # type: ignore[method-assign]
        rep2 = bt.evaluate_cadences_and_frictions(cadences=[5, 10], panel=bt._panel)
        self.assertEqual(rep2["optimal_cadence_days"], 5)
        self.assertEqual(rep2["selection_tier"], "master_hurdle_-18.00pct_fallback")

    def test_cli_root_script_help_exits_zero(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "scripts" / "run_30year_stock_universe_backtest.py"), "--help"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("--cadence-comparison", proc.stdout)
        self.assertIn("--strict-pit", proc.stdout)


if __name__ == "__main__":
    unittest.main()
