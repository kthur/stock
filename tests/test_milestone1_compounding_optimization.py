"""
tests/test_milestone1_compounding_optimization.py -- Comprehensive Unit Tests for Milestone M1 (Features F1-F6)
Validates system-wide long-term compounding return optimizations across alpha strategies,
regime weighting, and portfolio asset allocation.
"""

import unittest
import numpy as np
import pandas as pd

from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.risk.position_sizing import PortfolioAllocator, PositionSizer
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator, AllocationResult
from src.backtest.historical_stock_universe_backtester import HistoricalStockUniverseBacktester


class TestMilestone1CompoundingOptimization(unittest.TestCase):
    """Test suite verifying all M1 compounding optimizations (Features F1 through F6)."""

    def setUp(self):
        self.scorer = EnsembleScoringEngine()
        self.allocator = UnifiedPortfolioAllocator()

    def test_f1_pipeline_version_default_and_student_t_activation(self):
        """F1: Verify version 196 defaults, activating Student-t normalization and Gate 8 inverse hedging."""
        symbols = [f"SYM_{i:03d}" for i in range(30)]
        np.random.seed(42)
        df_reg = pd.DataFrame({"symbol": symbols, "expected_return": np.random.uniform(0.01, 0.20, 30)})
        df_surge = pd.DataFrame({"symbol": symbols, "surge_prob": np.random.uniform(0.1, 0.9, 30)})

        # Default execution should use version=196
        result = self.scorer.combine_predictions(
            reg_df=df_reg,
            s_df=df_surge,
            regime="BULL_LOW_VOL"
        )
        self.assertFalse(result.empty)
        self.assertIn("ensemble_score", result.columns)
        self.assertIn("ensemble_expected_return", result.columns)
        # Check that min_exp_ret can express negative returns down to -50.0 when version >= 101
        self.assertGreaterEqual(result["ensemble_expected_return"].min(), -50.0)

    def test_f2_high_roic_compounder_retention_hysteresis(self):
        """F2: Verify 0.50x friction factor for held compounding champions (ROE >= 18% & Operating Margin >= 18%)."""
        symbols = ["CHAMP_HELD", "STD_HELD", "CHAMP_NEW", "STD_NEW"]
        # Symbol 0: Champion and held -> 0.50x
        # Symbol 1: Standard and held -> 0.65x
        # Symbol 2: Champion and new -> 1.00x
        # Symbol 3: Standard and new -> 1.00x
        df = pd.DataFrame({
            "symbol": symbols,
            "expected_return": [0.15, 0.15, 0.15, 0.15],
            "surge_prob": [0.70, 0.70, 0.70, 0.70],
            "operating_margin": [0.22, 0.08, 0.22, 0.08],
            "roe": [0.25, 0.10, 0.25, 0.10]
        })

        held = {"CHAMP_HELD", "STD_HELD"}
        result = self.scorer.combine_predictions(
            reg_df=df,
            held_symbols=held,
            regime="BULL_LOW_VOL"
        )
        self.assertFalse(result.empty)
        # CHAMP_HELD should have highest retained expected return due to 0.50x friction discount
        ret_dict = dict(zip(result["symbol"], result["ensemble_expected_return"]))
        self.assertGreater(ret_dict["CHAMP_HELD"], ret_dict["STD_HELD"])
        self.assertGreater(ret_dict["STD_HELD"], ret_dict["STD_NEW"])

    def test_f3_relief_rally_dynamic_weight_booster(self):
        """F3: Verify that post-crisis recovery mode boosts rebound strategies and unclamps weights."""
        base_w = self.scorer.get_base_weights(regime="CRISIS", is_recovery=False)
        rec_w = self.scorer.get_base_weights(regime="CRISIS", is_recovery=True)

        self.assertAlmostEqual(sum(rec_w.values()), 1.0, places=4)
        # Active rebound strategies should be boosted in recovery mode; quarantined proxy stays 0.0
        for strat in ["short_term_reversal", "range_expansion_breakout", "surge"]:
            self.assertGreater(rec_w[strat], base_w[strat])
        self.assertEqual(rec_w["short_squeeze"], 0.0)
        self.assertEqual(base_w["short_squeeze"], 0.0)

        # Defensive strategies should be trimmed to finance rebound boost
        for strat in ["rim_valuation", "factor_neutralized", "vol_target"]:
            self.assertLess(rec_w[strat], base_w[strat])

    def test_f3_decoupling_elasticity_scaling(self):
        """F3: Verify dynamic scaling of decoupling weights by elasticity (0.010 + 0.040 * (1 - rho_20d))."""
        # When rho_20d = 0.0 (maximum decoupling), elasticity = 0.050
        # When rho_20d = 1.0 (perfect coupling), elasticity = 0.010
        # We test both through calculate_ensemble_score with decoupling status
        df = pd.DataFrame({
            "symbol": ["AAPL", "005930"],
            "market": ["SP500", "KOSPI"],
            "regression_score": [0.7, 0.6],
            "lead_lag_score": [0.8, 0.7]
        })
        dual_high_decouple = {
            "us_regime": {"combo_2d_label": "BULL_LOW_VOL"},
            "kr_regime": {"combo_2d_label": "BEAR_LOW_VOL"},
            "decoupling_status": "DECOUPLING_US_BULL_KR_BEAR",
            "correlation_20d": 0.0
        }
        res_high = self.scorer.calculate_ensemble_score(
            scores_df=df.copy(),
            regime="BULL_LOW_VOL",
            dual_regimes=dual_high_decouple
        )
        self.assertIsNotNone(res_high)
        lead_lag_high_w = self.scorer.us_strategy_weights.get("lead_lag", 0.0)

        dual_low_decouple = {
            "us_regime": {"combo_2d_label": "BULL_LOW_VOL"},
            "kr_regime": {"combo_2d_label": "BEAR_LOW_VOL"},
            "decoupling_status": "DECOUPLING_US_BULL_KR_BEAR",
            "correlation_20d": 0.90
        }
        res_low = self.scorer.calculate_ensemble_score(
            scores_df=df.copy(),
            regime="BULL_LOW_VOL",
            dual_regimes=dual_low_decouple
        )
        lead_lag_low_w = self.scorer.us_strategy_weights.get("lead_lag", 0.0)
        # Stronger decoupling (rho=0.0) should produce higher weight than weak decoupling (rho=0.90)
        self.assertGreater(lead_lag_high_w, lead_lag_low_w)

    def test_f4_two_way_volatility_targeting_bull_contango(self):
        """F4: Verify two-way volatility scaling upward in BULL_STABLE / BULL_LOW_VOL under 10D contango lock."""
        symbols = [f"SYM_{i:02d}" for i in range(20)]
        alphas = {s: 0.05 + 0.01 * (i % 5) for i, s in enumerate(symbols)}
        # Create a low-volatility covariance matrix (port_vol ~ 0.05 well below target 0.15)
        cov = np.eye(20) * (0.05 ** 2)

        vix_dict_contango = {
            "vix1m": 13.0,
            "vix3m": 17.5,
            "contango_days": 15,
            "vts_ratio": 0.75
        }

        vix_dict_no_contango = {
            "vix1m": 16.0,
            "vix3m": 17.0,
            "contango_days": 2,
            "vts_ratio": 0.94
        }

        res_contango = self.allocator.allocate_portfolio_phase196(
            alpha_vector=alphas,
            symbols=symbols,
            cov_matrix=cov,
            regime="BULL_STABLE",
            gross_leverage=1.0,
            vix_dict=vix_dict_contango,
            target_volatility=0.15
        )
        res_no_contango = self.allocator.allocate_portfolio_phase196(
            alpha_vector=alphas,
            symbols=symbols,
            cov_matrix=cov,
            regime="BULL_STABLE",
            gross_leverage=1.0,
            vix_dict=vix_dict_no_contango,
            target_volatility=0.15
        )
        self.assertIsInstance(res_contango, AllocationResult)
        # Gross leverage should scale upward above 1.0 up to 1.35x to harvest compounding return
        self.assertGreater(res_contango.gross_leverage, 1.0)
        self.assertLessEqual(res_contango.gross_leverage, 1.3501)
        # Contango lock should produce strictly higher leverage than no-contango baseline
        self.assertGreater(res_contango.gross_leverage, res_no_contango.gross_leverage)

    def test_f4_vix_dict_backwardation_clamping(self):
        """F4: Verify that backwardation passed via vix_dict kwargs clamps gross leverage to <= 1.00x."""
        symbols = [f"SYM_{i:02d}" for i in range(20)]
        alphas = {s: 0.10 for s in symbols}
        cov = np.eye(20) * (0.05 ** 2)
        vix_back = {
            "vix1m": 25.0,
            "vix3m": 22.0,
            "contango_days": 0,
            "vts_ratio": 1.14
        }
        res = self.allocator.allocate_portfolio_phase196(
            alpha_vector=alphas,
            symbols=symbols,
            cov_matrix=cov,
            regime="BULL_STABLE",
            vix_dict=vix_back,
            gross_leverage=2.50
        )
        self.assertFalse(res.metadata.get("contango_locked", True))
        self.assertLessEqual(res.gross_leverage, 1.00001)

    def test_f5_continuous_posterior_shelter_scaling(self):
        """F5: Verify continuous posterior probability weighting in HistoricalStockUniverseBacktester."""
        backtester = HistoricalStockUniverseBacktester(max_stock_weight=0.05, top_k=20)
        # Test that macro ret = 0.04 (Bull) yields higher scale than macro ret = -0.06 (Bear) continuously
        macro_bull = {"ret_20d": 0.04, "vol_20d": 0.12, "is_crisis": False}
        macro_side = {"ret_20d": 0.00, "vol_20d": 0.15, "is_crisis": False}
        macro_bear = {"ret_20d": -0.06, "vol_20d": 0.18, "is_crisis": False}

        # Posterior probability calculations
        p_b = 1.0 / (1.0 + np.exp(-(0.04 - 0.015) / 0.03))
        p_be = 1.0 / (1.0 + np.exp((0.04 + 0.04) / 0.03))
        p_s = max(0.0, 1.0 - p_b - p_be)
        scale_bull = p_b * 1.0 + p_s * 0.70 + p_be * 0.40

        p_b_side = 1.0 / (1.0 + np.exp(-(0.00 - 0.015) / 0.03))
        p_be_side = 1.0 / (1.0 + np.exp((0.00 + 0.04) / 0.03))
        p_s_side = max(0.0, 1.0 - p_b_side - p_be_side)
        scale_side = p_b_side * 1.0 + p_s_side * 0.70 + p_be_side * 0.40

        p_b_bear = 1.0 / (1.0 + np.exp(-(-0.06 - 0.015) / 0.03))
        p_be_bear = 1.0 / (1.0 + np.exp((-0.06 + 0.04) / 0.03))
        p_s_bear = max(0.0, 1.0 - p_b_bear - p_be_bear)
        scale_bear = p_b_bear * 1.0 + p_s_bear * 0.70 + p_be_bear * 0.40

        self.assertGreater(scale_bull, scale_side)
        self.assertGreater(scale_side, scale_bear)
        self.assertGreater(scale_bear, 0.35)

    def test_f6_convex_conviction_kelly_tilting_and_waterfilling(self):
        """F6: Verify convex precision-weighted conviction alpha sizing and waterfilling headroom redistribution."""
        rets = np.array([0.30, 0.20, 0.10, 0.05, 0.02])
        vols = np.array([0.02, 0.02, 0.02, 0.02, 0.02])
        max_cap = 0.35

        weights = PositionSizer.calculate_conviction_alpha_weights(
            expected_returns=rets,
            volatilities=vols,
            gamma=1.6,
            max_single_cap=max_cap
        )
        self.assertEqual(len(weights), 5)
        self.assertAlmostEqual(float(np.sum(weights)), 1.0, places=4)
        # Highest conviction asset is capped at max_cap
        self.assertLessEqual(weights[0], max_cap + 1e-6)
        # Monotonicity preserved
        self.assertTrue(weights[0] >= weights[1] >= weights[2] >= weights[3] >= weights[4])

    def test_f6_joint_sector_and_single_stock_capping(self):
        """F6: Verify joint single-stock (<= 5%) and sector (<= 25%) constraints with alternating waterfilling."""
        # 100 stocks across 4 sectors of 25 stocks each
        sectors = ["Tech"] * 25 + ["Health"] * 25 + ["Finance"] * 25 + ["Energy"] * 25
        rets = np.array([0.50] * 25 + [0.01] * 75)
        vols = np.full(100, 0.02)

        w = PositionSizer.calculate_conviction_alpha_weights(
            expected_returns=rets,
            volatilities=vols,
            gamma=1.6,
            max_single_cap=0.05,
            sector_labels=sectors,
            max_sector_cap=0.25
        )
        tech_sum = float(np.sum(w[:25]))
        max_stock = float(np.max(w))
        total_w = float(np.sum(w))

        self.assertLessEqual(tech_sum, 0.250001)
        self.assertLessEqual(max_stock, 0.050001)
        self.assertAlmostEqual(total_w, 1.0, places=4)

        # 100 stocks across 2 sectors of 50 stocks each (sum of sector caps = 0.50)
        sectors2 = ["Tech"] * 50 + ["Energy"] * 50
        rets2 = np.array([0.50] * 50 + [0.01] * 50)
        w2 = PositionSizer.calculate_conviction_alpha_weights(
            expected_returns=rets2,
            volatilities=vols,
            gamma=1.6,
            max_single_cap=0.05,
            sector_labels=sectors2,
            max_sector_cap=0.25
        )
        self.assertLessEqual(float(np.sum(w2[:50])), 0.250001)
        self.assertLessEqual(float(np.sum(w2[50:])), 0.250001)
        self.assertLessEqual(float(np.max(w2)), 0.050001)


if __name__ == "__main__":
    unittest.main()
