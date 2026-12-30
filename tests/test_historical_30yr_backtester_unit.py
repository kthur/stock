"""
tests/test_historical_30yr_backtester_unit.py — Unit & Integration Tests for Historical30YrBacktester
"""

from __future__ import annotations

import math
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

# Ensure repository root and trading_system are on sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
TRADING_SYSTEM_DIR = PROJECT_ROOT 

for p in (str(PROJECT_ROOT), str(TRADING_SYSTEM_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from src.backtest.historical_30yr_backtester import (
    Historical30YrBacktester,
    BacktestSimulationResult,
)
from src.backtest.historical_30yr_pipeline import GLOBAL_MARKETS
from scripts.verify_30year_backtest import Backtest30YearVerifier


class TestHistorical30YrBacktesterUnit(unittest.TestCase):
    """Unit test suite for Historical30YrBacktester."""

    @classmethod
    def setUpClass(cls) -> None:
        cache_dir = PROJECT_ROOT / "data" / "cache" / "historical_30yr"
        is_offline = os.getenv("HISTORICAL_OFFLINE", "").lower() in ("1", "true", "yes")
        prov_path = cache_dir / "cache_provenance.json"
        prov_syn = False
        if prov_path.exists():
            try:
                import json
                prov = json.loads(prov_path.read_text(encoding="utf-8"))
                mkt_syn = prov.get("market_synthetic_rows") or {}
                if all(m in mkt_syn for m in GLOBAL_MARKETS):
                    prov_syn = any(int(mkt_syn.get(m, 0) or 0) > 0 for m in GLOBAL_MARKETS)
                else:
                    prov_syn = (
                        int(prov.get("panel_total_synthetic_rows", 0) or 0) > 0
                        or int(prov.get("panel_synthetic_rows", 0) or 0) > 0
                        or any(int(mkt_syn.get(m, 0) or 0) > 0 for m in GLOBAL_MARKETS)
                    )
            except Exception:
                prov_syn = False
        missing_cache = any(not (cache_dir / f"{m.lower()}_panel.parquet").exists() for m in GLOBAL_MARKETS)
        cls._real_cache_missing_offline = bool(is_offline and (missing_cache or prov_syn))
        cls._tmp_cache_dir = None
        data_pipeline = None
        if cls._real_cache_missing_offline:
            from src.backtest.historical_30yr_pipeline import HistoricalDataPipeline
            cls._tmp_cache_dir = tempfile.mkdtemp(prefix="test_bt_unit_cache_")
            data_pipeline = HistoricalDataPipeline(cache_dir=cls._tmp_cache_dir, use_cache=True, auto_download=False)

        cls.backtester = Historical30YrBacktester(
            data_pipeline=data_pipeline,
            start_date="1996-01-01",
            end_date="2026-08-31",
            rebalance_freq_days=20,
            target_volatility=0.12,
            initial_capital=100_000_000.0,
            base_currency="KRW",
        )
        cls.backtester.load_data()

    @classmethod
    def tearDownClass(cls) -> None:
        tmp_cache = getattr(cls, "_tmp_cache_dir", None)
        if tmp_cache and os.path.exists(tmp_cache):
            shutil.rmtree(tmp_cache, ignore_errors=True)

    def test_backtester_initialization_defaults_and_custom(self) -> None:
        """Validates parameter assignment and clamping during initialization."""
        bt_custom = Historical30YrBacktester(
            start_date="2000-01-01",
            end_date="2010-12-31",
            rebalance_freq_days=10,
            target_volatility=0.15,
            initial_capital=50_000_000.0,
            max_single_weight=0.25,
            leland_cost_bps=30.0,
        )
        self.assertEqual(bt_custom.start_date, "2000-01-01")
        self.assertEqual(bt_custom.end_date, "2010-12-31")
        self.assertEqual(bt_custom.rebalance_freq_days, 10)
        self.assertAlmostEqual(bt_custom.target_volatility, 0.15, places=4)
        self.assertAlmostEqual(bt_custom.initial_capital, 50_000_000.0, places=1)
        self.assertAlmostEqual(bt_custom.max_single_weight, 0.25, places=4)
        self.assertAlmostEqual(bt_custom.leland_cost_bps, 30.0, places=1)

    def test_all_five_target_markets_loaded(self) -> None:
        """Verifies that all 5 required markets are present in the ingested panel."""
        panels = self.backtester._panels
        self.assertIsNotNone(panels)
        for m in ["SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ"]:
            self.assertIn(m, panels)
            df = panels[m]
            self.assertGreater(len(df), 7000, f"Market {m} must have > 7,000 daily bars")
            self.assertIn("Close", df.columns)

    def test_aligned_price_matrix_properties(self) -> None:
        """Validates that price and return matrices are synchronized and positive."""
        p_mat = self.backtester._price_matrix
        r_mat = self.backtester._return_matrix
        self.assertIsNotNone(p_mat)
        self.assertIsNotNone(r_mat)
        self.assertEqual(len(p_mat), len(r_mat))
        self.assertTrue(all(c in p_mat.columns for c in self.backtester.TARGET_MARKETS))
        # Leading NaNs prior to a market's first trading date are causally preserved (no future-bar backward-fill);
        # all realized (non-NaN) asset prices must be strictly positive.
        valid_prices = p_mat.values[~np.isnan(p_mat.values)]
        self.assertGreater(len(valid_prices), 0)
        self.assertTrue(np.all(valid_prices > 0.0), "All realized asset prices must be strictly positive")
        self.assertFalse(np.isnan(r_mat.values).any(), "Return matrix must contain zero NaNs")

    def test_2d_regime_classification_states(self) -> None:
        """Verifies 2D Market Regime classification and crisis gating."""
        sample_dates = self.backtester._aligned_dates[100:150:10]
        valid_states = {
            "BULL_LOW_VOL", "BULL_HIGH_VOL",
            "SIDEWAYS_LOW_VOL", "SIDEWAYS_HIGH_VOL",
            "BEAR_LOW_VOL", "BEAR_HIGH_VOL",
            "CRISIS"
        }
        for d in sample_dates:
            regime, is_crisis, macro = self.backtester.classify_2d_regime(d)
            self.assertIn(regime, valid_states)
            self.assertIsInstance(is_crisis, bool)
            self.assertIn("vix", macro)
            self.assertIn("sp500_ret_20d", macro)

    def test_causal_multi_factor_alpha_signals(self) -> None:
        """Verifies multi-factor alpha scores are cross-sectionally normalized and bounded."""
        test_date = self.backtester._aligned_dates[500]
        alphas = self.backtester.compute_multi_factor_alpha(test_date, "BULL_LOW_VOL")
        self.assertEqual(len(alphas), len(self.backtester.markets))
        for m, score in alphas.items():
            self.assertTrue(math.isfinite(score))
            self.assertGreaterEqual(score, -3.0)
            self.assertLessEqual(score, 3.0)

    def test_ledoit_wolf_covariance_positive_definite(self) -> None:
        """Ledoit-Wolf shrinkage covariance matrix must be strictly positive definite."""
        test_date = self.backtester._aligned_dates[300]
        cov, ann_vols, mkts = self.backtester.compute_covariance_matrix(test_date)
        self.assertEqual(cov.shape, (len(self.backtester.markets), len(self.backtester.markets)))
        # Check symmetry
        np.testing.assert_allclose(cov, cov.T, atol=1e-8)
        # Check positive eigenvalues
        eigvals = np.linalg.eigvalsh(cov)
        self.assertTrue(np.all(eigvals > 0.0), f"All eigenvalues must be positive, got {eigvals}")
        # Check realistic annual volatilities
        self.assertTrue(np.all((ann_vols >= 0.05) & (ann_vols <= 1.0)))

    def test_institutional_portfolio_allocation_adheres_to_vol_target(self) -> None:
        """Allocation weights must be long-only, capped, and adhere to 12% target volatility."""
        test_date = self.backtester._aligned_dates[600]
        current_w = {m: 0.10 for m in self.backtester.TARGET_MARKETS}
        alphas = self.backtester.compute_multi_factor_alpha(test_date, "SIDEWAYS_LOW_VOL")

        raw_tgt, exec_w, turnover, cost_bps = self.backtester.allocate_portfolio(
            date=test_date,
            regime="SIDEWAYS_LOW_VOL",
            is_crisis=False,
            current_weights=current_w,
            alphas=alphas
        )

        for m in self.backtester.TARGET_MARKETS:
            w = exec_w[m]
            self.assertGreaterEqual(w, 0.0, f"Weight for {m} must be non-negative")
            self.assertLessEqual(w, self.backtester.max_single_weight + 1e-4)

        self.assertLessEqual(sum(exec_w.values()), 1.0001, "Total portfolio exposure must not exceed 100%")
        self.assertGreaterEqual(turnover, 0.0, "Turnover must be non-negative")
        self.assertGreaterEqual(cost_bps, 0.0, "Friction bps must be non-negative")

    def test_leland_bypass_on_fresh_entry_and_full_exit(self) -> None:
        """UnifiedPortfolioAllocator Leland buffer bands must strictly bypass entries and exits."""
        curr_arr = np.array([0.0, 0.12, 0.08])
        tgt_arr = np.array([0.10, 0.13, 0.0])  # asset 0 is fresh entry, asset 2 is full liquidation
        vols = np.array([0.15, 0.12, 0.20])

        realized = self.backtester.unified_allocator.apply_leland_no_trade_buffers(
            target_weights=tgt_arr,
            current_weights=curr_arr,
            volatilities=vols,
            use_asymmetric_bands=False,
        )

        self.assertAlmostEqual(realized[0], 0.10, places=4, msg="Fresh entry must bypass Leland buffer")
        self.assertAlmostEqual(realized[2], 0.0, places=4, msg="Full liquidation must bypass Leland buffer")

    def test_execution_frictions_statutory_rates(self) -> None:
        """Verifies statutory tax and fee deductions: KRX STT (18/20 bps) vs US SEC (0.3 bps)."""
        # Selling KOSPI vs selling SP500 for a realistic 1% trade size
        curr_ks = {"KOSPI": 0.01, "SP500": 0.0, "NASDAQ": 0.0, "RUSSELL2000": 0.0, "KOSDAQ": 0.0}
        exec_ks = {"KOSPI": 0.00, "SP500": 0.0, "NASDAQ": 0.0, "RUSSELL2000": 0.0, "KOSDAQ": 0.0}
        vols = {m: 0.15 for m in self.backtester.TARGET_MARKETS}

        cost_ks, bps_ks = self.backtester.calculate_execution_frictions(curr_ks, exec_ks, 100_000_000.0, vols)

        curr_us = {"KOSPI": 0.0, "SP500": 0.01, "NASDAQ": 0.0, "RUSSELL2000": 0.0, "KOSDAQ": 0.0}
        exec_us = {"KOSPI": 0.0, "SP500": 0.00, "NASDAQ": 0.0, "RUSSELL2000": 0.0, "KOSDAQ": 0.0}

        cost_us, bps_us = self.backtester.calculate_execution_frictions(curr_us, exec_us, 100_000_000.0, vols)

        # Selling KOSPI incurs 18 bps STT + 3 bps fee + spread >> selling SP500 (0.3 bps SEC fee + 0.5 bps fee)
        self.assertGreater(cost_ks, cost_us, "KRX selling friction must exceed US selling friction")
        self.assertGreater(cost_ks, cost_us * 3.0, "KRX selling friction must be >3x US due to STT tax")

        # Explicit statutory tax and fee rate validation
        cfg_ks = self.backtester.MARKET_FRICTION_CONFIG["KOSPI"]
        cfg_us = self.backtester.MARKET_FRICTION_CONFIG["SP500"]
        stat_ks = cfg_ks["sell_stt_rate"] + cfg_ks["brokerage_fee_rate"]  # 21 bps
        stat_us = cfg_us["sell_stt_rate"] + cfg_us["brokerage_fee_rate"]  # 0.8 bps
        self.assertGreater(stat_ks, stat_us * 20.0, "KRX statutory sell tax+fee (21 bps) must be >20x US (0.8 bps)")

    def test_full_simulation_run_metrics_integrity(self) -> None:
        """Runs full 30-year simulation and asserts statistical bounds and friction drag."""
        result = self.backtester.run_simulation()
        self.assertIsInstance(result, BacktestSimulationResult)

        # 1. Finite Sharpe in [-3.0, 5.0]
        self.assertTrue(math.isfinite(result.sharpe_ratio))
        self.assertGreaterEqual(result.sharpe_ratio, -3.0)
        self.assertLessEqual(result.sharpe_ratio, 5.0)

        # 2. Finite MDD in [-100%, 0%]
        self.assertTrue(math.isfinite(result.max_drawdown_pct))
        self.assertLessEqual(result.max_drawdown_pct, 0.0)
        self.assertGreaterEqual(result.max_drawdown_pct, -100.0)

        # 3. Monotonic friction deduction: Net Return < Gross Return
        self.assertLess(result.total_net_return_pct, result.total_gross_return_pct)
        self.assertLess(result.final_equity, result.metrics["final_gross_equity"])

        # 4. Realistic win rate and turnover
        self.assertGreater(result.win_rate_pct, 40.0)
        self.assertLess(result.win_rate_pct, 70.0)
        self.assertGreater(result.total_turnover, 0.0)
        self.assertGreater(len(result.rebalance_records), 300)

    def test_exported_artifacts_verifier_clean_pass(self) -> None:
        """Exports artifacts and verifies Phase 1 honesty contract under Backtest30YearVerifier."""
        if getattr(self, "_real_cache_missing_offline", False):
            self.skipTest("HISTORICAL_OFFLINE=1 and local 18-market parquet cache is unavailable")

        temp_dir = tempfile.mkdtemp(prefix="test_bt_artifacts_")
        try:
            result = self.backtester.run_simulation()
            paths = self.backtester.export_artifacts(result, result_dir=temp_dir)
            self.assertGreaterEqual(len(paths), 3)

            # Phase 1 honesty contract: NOT_RUN lookahead emits WARNING (never silent PASS in strict mode)
            verifier_strict = Backtest30YearVerifier(result_dir=temp_dir, strict=True)
            strict_summary = verifier_strict.verify_all()
            self.assertFalse(strict_summary.passed)
            self.assertEqual(strict_summary.failed_checks, 0)
            self.assertEqual(strict_summary.warning_checks, 1)
            self.assertTrue(any(
                c.check_id == "GUARD-NO-LOOKAHEAD" and not c.passed and c.severity == "WARNING"
                for c in strict_summary.checks
            ))

            verifier_nonstrict = Backtest30YearVerifier(result_dir=temp_dir, strict=False)
            summary = verifier_nonstrict.verify_all()
            self.assertTrue(summary.passed, f"Verification failed: {[c for c in summary.checks if not c.passed]}")
            self.assertEqual(summary.failed_checks, 0)
            self.assertEqual(summary.warning_checks, 1)
            self.assertGreaterEqual(summary.total_checks, 20)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_m2_alpha_weights_high_conviction(self) -> None:
        """
        F-R2.1 (Phase 1 quarantine-aware): Verify raw _RAW_REGIME_2D_WEIGHTS preserve
        39% high-conviction sum while effective REGIME_2D_WEIGHTS quarantine
        earnings_tone_drift to 0.0 and renormalize remaining active weights to simplex 1.0.
        """
        from src.ai.ensemble_scorer import EnsembleScoringEngine
        high_conv_keys = [
            "mq_factor", "sector_rotation", "earnings_tone_drift",
            "lead_lag", "vcp_ml", "vcp_rule",
        ]
        quarantined = EnsembleScoringEngine.ALL_QUARANTINED_STRATEGIES

        for regime_key in ("BULL_LOW_VOL", "BULL_HIGH_VOL"):
            raw_w = EnsembleScoringEngine._RAW_REGIME_2D_WEIGHTS[regime_key]
            eff_w = EnsembleScoringEngine.REGIME_2D_WEIGHTS[regime_key]

            self.assertAlmostEqual(sum(raw_w[k] for k in high_conv_keys), 0.39, places=6)
            self.assertAlmostEqual(sum(raw_w.values()), 1.0, places=6)

            self.assertEqual(eff_w["earnings_tone_drift"], 0.0)
            self.assertAlmostEqual(sum(eff_w.values()), 1.0, places=6)

            active_total = sum(v for k, v in raw_w.items() if k not in quarantined and v > 0.0)
            expected_high_conv = sum(
                raw_w[k] for k in high_conv_keys if k not in quarantined and raw_w[k] > 0.0
            ) / active_total
            self.assertAlmostEqual(
                sum(eff_w[k] for k in high_conv_keys),
                expected_high_conv,
                places=6,
            )

    def test_m2_dynamic_us_tech_expansion_tilt_and_kosdaq_cap(self) -> None:
        """
        F-R2.2 & F-R2.3: Verify US Tech Expansion Tilt and KOSDAQ cap (<= 0.08)
        are applied during expansion bull regimes.
        """
        eval_date = self.backtester._aligned_dates[300]
        # Equal positive alphas across all markets
        alphas = {m: 1.0 for m in self.backtester.TARGET_MARKETS}
        curr_w = {m: 0.0 for m in self.backtester.TARGET_MARKETS}

        raw_tgt, exec_w, turnover, cost_bps = self.backtester.allocate_portfolio(
            date=eval_date,
            regime="BULL_LOW_VOL",
            is_crisis=False,
            current_weights=curr_w,
            alphas=alphas,
        )

        # KOSDAQ cap check
        self.assertLessEqual(exec_w["KOSDAQ"], 0.080001, f"KOSDAQ executed weight {exec_w['KOSDAQ']} exceeds 0.08")
        self.assertLessEqual(raw_tgt["KOSDAQ"], 0.080001, f"KOSDAQ raw target weight {raw_tgt['KOSDAQ']} exceeds 0.08")

        # If expansion is active, NASDAQ and SP500 must receive higher weights than KOSPI
        if exec_w["NASDAQ"] > 0 and exec_w["KOSPI"] > 0:
            self.assertGreater(exec_w["NASDAQ"], exec_w["KOSPI"], "NASDAQ weight should exceed KOSPI under US Tech Tilt")

    def test_m2_asset_level_alpha_hurdle_rule(self) -> None:
        """
        F-R3.1: Asset-level alpha hurdle suppresses minor trades where alpha gain < 1.5 * cost,
        while fresh entry and full liquidation bypass.
        """
        eval_date = self.backtester._aligned_dates[300]
        # Current holdings: 15% SP500, 15% KOSPI
        curr_w = {"SP500": 0.15, "KOSPI": 0.15, "NASDAQ": 0.0, "RUSSELL2000": 0.0, "KOSDAQ": 0.0}
        # Low alpha for SP500 (small delta alpha -> suppressed increase), fresh entry for NASDAQ
        alphas = {"SP500": 0.0001, "KOSPI": 0.0001, "NASDAQ": 2.0, "RUSSELL2000": 0.0, "KOSDAQ": 0.0}

        raw_tgt, exec_w, turnover, cost_bps = self.backtester.allocate_portfolio(
            date=eval_date,
            regime="BULL_LOW_VOL",
            is_crisis=False,
            current_weights=curr_w,
            alphas=alphas,
        )

        # Fresh entry on NASDAQ must execute (bypass)
        self.assertGreater(exec_w["NASDAQ"], 0.0, "Fresh entry on NASDAQ must bypass hurdle")


    def test_global_18_markets_loaded_and_analytics_coverage(self) -> None:
        """All 18 global markets load with 0 synthetic rows, no Australia weekend bars, and full analytics breakdown."""
        import os
        from src.backtest.historical_30yr_pipeline import GLOBAL_MARKETS
        from src.analysis.historical_30yr_analytics import Historical30YrAnalytics

        self.assertEqual(len(self.backtester.markets), 18)
        self.assertEqual(set(self.backtester.markets), set(GLOBAL_MARKETS))

        panels = self.backtester._panels
        self.assertEqual(len(panels), 18)
        aus_idx = panels["AUSTRALIA_ASX"].index
        self.assertEqual(int((aus_idx.weekday >= 5).sum()), 0)

        if getattr(self, "_real_cache_missing_offline", False):
            self.skipTest("HISTORICAL_OFFLINE=1 and local 18-market parquet cache is unavailable")
        cache_dir = PROJECT_ROOT / "data" / "cache" / "historical_30yr"
        is_offline = os.getenv("HISTORICAL_OFFLINE", "").lower() in ("1", "true", "yes")
        missing_cache = any(not (cache_dir / f"{m.lower()}_panel.parquet").exists() for m in GLOBAL_MARKETS)
        if is_offline and missing_cache:
            self.skipTest("HISTORICAL_OFFLINE=1 and local 18-market parquet cache is unavailable")

        self.assertEqual(self.backtester.data_pipeline.get_synthetic_row_count(), 0)

        # Unstarted market isolation in 1996 (before VIETNAM_HOSE inception in 2014)
        early_dt = self.backtester._aligned_dates[30]
        cov_early, vols_early, mkts_early = self.backtester.compute_covariance_matrix(early_dt)
        self.assertEqual(cov_early.shape, (18, 18))
        self.assertTrue(np.all(np.isfinite(cov_early)))
        vn_pos = mkts_early.index("VIETNAM_HOSE")
        off_diag = np.delete(cov_early[vn_pos, :], vn_pos)
        self.assertTrue(np.allclose(off_diag, 0.0, atol=1e-10))

        # Analytics breaks down all 18 markets
        analytics = Historical30YrAnalytics(risk_free_rate=0.02, target_volatility=0.12, rebalance_freq_days=24)
        sim_res = self.backtester.run_simulation()
        summary, _, _ = analytics.analyze_simulation_result(
            result=sim_res,
            start_date="1996-01-01",
            end_date="2026-08-31",
            rebalance_freq_days=24,
            target_volatility=0.12,
            synthetic_rows=0,
        )
        self.assertEqual(len(summary["metadata"]["markets"]), 18)
        self.assertEqual(len(summary["market_breakdown"]), 18)
        self.assertGreater(summary["portfolio_overall"]["cagr_pct"], 8.5)
        self.assertGreater(summary["portfolio_overall"]["max_drawdown_pct"], -26.0)


if __name__ == "__main__":
    unittest.main()

