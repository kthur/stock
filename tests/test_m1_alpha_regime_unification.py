"""
tests/test_m1_alpha_regime_unification.py — Milestone 1 (Gen 3) Interface & Behavior Tests

Covers M1 Interface Contracts (PROJECT.md:58-61, SCOPE.md:24-27):
1. compute_cross_sectional_factor_scores & compute_alpha_scores:
   - Strict causality (T-1 / signal_lag_days >= 1 future-mutation invariance)
   - Full 44-factor coverage (CANONICAL_37_COLUMNS / STRATEGY_TO_COL_MAP)
   - Multi-horizon weighting (horizon_weights) & run_backtest(horizon_weights=...) forwarding
   - No ret1 pd.Series TypeError on 90-day panel
2. classify_2d_regime(..., return_posterior=True) & classify_2d_regime_posterior():
   - sum(regime_probs.values()) == 1.0 and 0.0 <= crisis_mult <= 1.0
   - Keys compatible with EnsembleScoringEngine.REGIME_2D_WEIGHTS & REGIME_ADAPTIVE_RISK_BUDGET
   - Backward-compatible default return_posterior=False returning (regime, is_crisis_bool, macro_state)
   - Unbiased active-symbol market aggregation (not alphabetical p.symbols[:20])
   - Bear breadth < 0.45 cap
   - 0.0 cash shelter at sub-20% breadth / deep bear (even when is_recovery=True)
   - No sub-SMA-200 backfill below 25% breadth
   - Kinematic is_recovery activation when mkt_pct >= 0.20
3. MarketRegimeDetector.predict_2d_regime_probabilities & run_pipeline.py current_regime_probs:
   - 7-state posterior normalization & predict_2d_regime integration
   - Continuous posterior max_alloc scaling with p_bull / p_sideways / p_bear keys
4. FactorOrthogonalizerEngine ridge_epsilon > 1e-3 support without breaking default 1e-6 behavior.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TRADING_SYSTEM_DIR = PROJECT_ROOT 
for p in (str(PROJECT_ROOT), str(TRADING_SYSTEM_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from src.ai.ensemble_scorer import EnsembleScoringEngine  # noqa: E402
from src.ai.factor_orthogonalizer import FactorOrthogonalizerEngine  # noqa: E402
from src.analysis.regime_detector import MarketRegimeDetector  # noqa: E402
from src.backtest.historical_stock_universe_backtester import (  # noqa: E402
    CANONICAL_37_COLUMNS,
    HistoricalStockUniverseBacktester,
    STRATEGY_TO_COL_MAP,
    compute_cross_sectional_factor_scores,
)
from src.backtest.historical_stock_universe_pipeline import (  # noqa: E402
    MultiStockPanel,
    StockListingMetadata,
)
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator  # noqa: E402


def _make_panel(
    n_days: int = 140,
    start_date: str = "2020-01-01",
    seed: int = 101,
    drift_annual: float = 0.20,
    vol_annual: float = 0.14,
    extra_tail_returns: Optional[Dict[str, np.ndarray]] = None,
    custom_specs: Optional[List[Tuple[str, str, str, float]]] = None,
) -> MultiStockPanel:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start=start_date, periods=n_days)
    specs = custom_specs or [
        ("AAPL", "NASDAQ", "Technology", 150.0),
        ("MSFT", "NASDAQ", "Technology", 220.0),
        ("NVDA", "NASDAQ", "Technology", 120.0),
        ("AMZN", "NASDAQ", "Consumer", 130.0),
        ("JPM", "SP500", "Financials", 110.0),
        ("BAC", "SP500", "Financials", 35.0),
        ("UNH", "SP500", "Healthcare", 320.0),
        ("JNJ", "SP500", "Healthcare", 145.0),
        ("CAT", "RUSSELL2000", "Industrials", 180.0),
        ("DE", "RUSSELL2000", "Consumer", 210.0),
        ("FITB", "RUSSELL2000", "Financials", 30.0),
        ("EXEL", "RUSSELL2000", "Healthcare", 24.0),
        ("005930", "KOSPI", "Technology", 60000.0),
        ("000660", "KOSPI", "Technology", 95000.0),
        ("105560", "KOSPI", "Financials", 52000.0),
        ("005380", "KOSPI", "Industrials", 170000.0),
        ("068270", "KOSDAQ", "Healthcare", 180000.0),
        ("247540", "KOSDAQ", "Consumer", 110000.0),
        ("035720", "KOSDAQ", "Consumer", 45000.0),
        ("196170", "KOSDAQ", "Industrials", 55000.0),
    ]

    symbols = [s[0] for s in specs]
    market_map = {s[0]: s[1] for s in specs}
    sector_map = {s[0]: s[2] for s in specs}

    daily_mu = drift_annual / 252.0
    daily_sig = vol_annual / np.sqrt(252.0)
    mkt_factor = rng.normal(daily_mu, daily_sig * 0.5, size=n_days)

    price_tensor: Dict[str, pd.DataFrame] = {}
    adv_cols: Dict[str, np.ndarray] = {}
    delisting_registry: Dict[str, StockListingMetadata] = {}
    fundamentals_panel: Dict[str, pd.DataFrame] = {}

    for idx_sym, (sym, mkt, sec, p0) in enumerate(specs):
        tilt = (len(specs) - idx_sym) * 0.0002
        if extra_tail_returns is not None and sym in extra_tail_returns:
            rets = np.asarray(extra_tail_returns[sym], dtype=float).copy()
        else:
            rets = mkt_factor + rng.normal(tilt, daily_sig * 0.65, size=n_days)
        rets[0] = 0.0
        closes = np.maximum(1.0, p0 * np.cumprod(1.0 + rets))
        opens = closes * (1.0 + rng.normal(0.0, 0.0015, size=n_days))
        highs = np.maximum(opens, closes) * (1.0 + np.abs(rng.normal(0.004, 0.002, size=n_days)))
        lows = np.minimum(opens, closes) * (1.0 - np.abs(rng.normal(0.004, 0.002, size=n_days)))
        adv_val = 1.0e10
        vols = np.maximum(1000.0, adv_val / closes)

        price_tensor[sym] = pd.DataFrame(
            {
                "open": opens,
                "high": highs,
                "low": lows,
                "close": closes,
                "volume": vols,
                "adv_20d": np.full(n_days, adv_val, dtype=float),
                "volatility_20d": (
                    pd.Series(rets).rolling(20, min_periods=1).std().fillna(daily_sig).to_numpy()
                    * np.sqrt(252.0)
                ),
                "roe": np.full(n_days, 0.10 + 0.006 * (len(specs) - idx_sym)),
                "operating_margin": np.full(n_days, 0.08 + 0.004 * (len(specs) - idx_sym)),
                "pb": np.full(n_days, 1.5 + 0.05 * idx_sym),
                "pe": np.full(n_days, 12.0 + 0.5 * idx_sym),
                "dividend_yield": np.full(n_days, 0.02),
            },
            index=dates,
        )
        adv_cols[sym] = np.full(n_days, adv_val, dtype=float)
        delisting_registry[sym] = StockListingMetadata(
            symbol=sym,
            name=sym,
            market=mkt,
            sector=sec,
            listing_date=dates[0] - pd.Timedelta(days=365),
            currency="KRW" if mkt in ("KOSPI", "KOSDAQ") else "USD",
            investable=True,
        )
        fundamentals_panel[sym] = pd.DataFrame(
            {"roe": [0.14], "operating_margin": [0.11]},
            index=[dates[0]],
        )

    return MultiStockPanel(
        dates=dates,
        symbols=symbols,
        price_tensor=price_tensor,
        adv_matrix=pd.DataFrame(adv_cols, index=dates),
        sector_map=sector_map,
        market_map=market_map,
        fundamentals_panel=fundamentals_panel,
        delisting_registry=delisting_registry,
    )


class TestM1AlphaFactorUnification(unittest.TestCase):
    def test_90day_panel_no_ret1_typeerror_and_44_factor_coverage(self) -> None:
        panel = _make_panel(n_days=90, seed=707)
        as_of = panel.dates[-1]
        df_factors = compute_cross_sectional_factor_scores(panel, as_of)

        self.assertFalse(df_factors.empty)
        self.assertEqual(len(df_factors), len(panel.symbols))
        self.assertEqual(len(CANONICAL_37_COLUMNS), 44)
        self.assertEqual(len(STRATEGY_TO_COL_MAP), 44)
        for col in CANONICAL_37_COLUMNS:
            self.assertIn(col, df_factors.columns, f"Missing factor column: {col}")
            if col != "sue_sur_decay_score":
                vals = df_factors[col].dropna()
                self.assertGreater(len(vals), 0, f"Factor {col} produced all NaNs on 90d panel")
                self.assertTrue(np.all(np.isfinite(vals.to_numpy(dtype=float))))

        bt = HistoricalStockUniverseBacktester(strict_pit=True)
        scores = bt.compute_alpha_scores(as_of, "BULL_LOW_VOL", panel=panel)
        self.assertEqual(set(scores.keys()), set(panel.symbols))
        for val in scores.values():
            self.assertTrue(np.isfinite(val))
            self.assertGreaterEqual(val, 0.0)
            self.assertLessEqual(val, 1.0)

    def test_strict_causality_future_mutation_invariance(self) -> None:
        panel_a = _make_panel(n_days=150, seed=42)
        panel_b = _make_panel(n_days=150, seed=42)
        t_date = panel_a.dates[100]

        for sym, df in panel_b.price_tensor.items():
            df_mut = df.copy()
            mask = df_mut.index >= t_date
            df_mut.loc[mask, "close"] = df_mut.loc[mask, "close"] * 12.34 + 500.0
            df_mut.loc[mask, "high"] = df_mut.loc[mask, "high"] * 15.0 + 600.0
            df_mut.loc[mask, "low"] = df_mut.loc[mask, "low"] * 0.1
            df_mut.loc[mask, "volume"] = 123.0
            df_mut.loc[mask, "volatility_20d"] = 0.99
            df_mut.loc[mask, "roe"] = -0.50
            df_mut.loc[mask, "operating_margin"] = -0.40
            panel_b.price_tensor[sym] = df_mut

        f_a = compute_cross_sectional_factor_scores(panel_a, t_date).set_index("symbol")
        f_b = compute_cross_sectional_factor_scores(panel_b, t_date).set_index("symbol")
        for col in CANONICAL_37_COLUMNS:
            diff = (f_a[col] - f_b[col]).abs().max(skipna=True)
            if pd.notna(diff):
                self.assertLess(float(diff), 1e-12, f"Lookahead detected in {col}: max diff={diff}")

        bt = HistoricalStockUniverseBacktester(strict_pit=True)
        a_a = bt.compute_alpha_scores(t_date, "SIDEWAYS_LOW_VOL", panel=panel_a)
        a_b = bt.compute_alpha_scores(t_date, "SIDEWAYS_LOW_VOL", panel=panel_b)
        self.assertEqual(set(a_a.keys()), set(a_b.keys()))
        for sym in a_a:
            self.assertAlmostEqual(a_a[sym], a_b[sym], places=12)

        reg_a, probs_a, cm_a = bt.classify_2d_regime(t_date, panel=panel_a, return_posterior=True)
        reg_b, probs_b, cm_b = bt.classify_2d_regime(t_date, panel=panel_b, return_posterior=True)
        self.assertEqual(reg_a, reg_b)
        self.assertAlmostEqual(cm_a, cm_b, places=12)
        for k in probs_a:
            self.assertAlmostEqual(probs_a[k], probs_b[k], places=12)

    def test_allocate_portfolio_adv_strict_causality_and_nan_fallback(self) -> None:
        panel_base = _make_panel(n_days=150, drift_annual=0.22, vol_annual=0.14, seed=42)
        t_date = panel_base.dates[120]
        bt = HistoricalStockUniverseBacktester(strict_pit=True, top_k=20)

        tw0, ew0, turn0, fric0 = bt.allocate_portfolio(
            t_date, regime="BULL_LOW_VOL", is_crisis=False, panel=panel_base
        )
        self.assertGreater(sum(tw0.values()), 0.1, "Test requires active non-cash allocation")
        self.assertGreater(sum(ew0.values()), 0.1, "Test requires active executed allocation")

        for mode in ("mul_shift", "nan", "neg"):
            panel_mut = _make_panel(n_days=150, drift_annual=0.22, vol_annual=0.14, seed=42)
            for sym, df in panel_mut.price_tensor.items():
                df_mut = df.copy()
                p_mask = df_mut.index >= t_date
                df_mut.loc[p_mask, "close"] = df_mut.loc[p_mask, "close"] * 12.34 + 500.0
                df_mut.loc[p_mask, "volume"] = 123.0
                df_mut.loc[p_mask, "adv_20d"] = np.nan if mode == "nan" else -999.0
                panel_mut.price_tensor[sym] = df_mut

            adv_mask = panel_mut.adv_matrix.index >= t_date
            if mode == "mul_shift":
                panel_mut.adv_matrix.loc[adv_mask, :] = (
                    panel_mut.adv_matrix.loc[adv_mask, :] * 999.0 + 12345.0
                )
            elif mode == "nan":
                panel_mut.adv_matrix.loc[adv_mask, :] = np.nan
            else:
                panel_mut.adv_matrix.loc[adv_mask, :] = -999.0

            tw1, ew1, turn1, fric1 = bt.allocate_portfolio(
                t_date, regime="BULL_LOW_VOL", is_crisis=False, panel=panel_mut
            )
            self.assertEqual(set(tw0.keys()), set(tw1.keys()), f"mode={mode}")
            self.assertEqual(set(ew0.keys()), set(ew1.keys()), f"mode={mode}")
            for sym in set(tw0) | set(tw1):
                self.assertAlmostEqual(tw0.get(sym, 0.0), tw1.get(sym, 0.0), places=12)
            for sym in set(ew0) | set(ew1):
                self.assertAlmostEqual(ew0.get(sym, 0.0), ew1.get(sym, 0.0), places=12)
            self.assertAlmostEqual(turn0, turn1, places=12)
            self.assertAlmostEqual(fric0, fric1, places=12)

        # NaN / non-positive ADV must fall back to 1e7 * fx_to_krw (not clamp to 100.0 KRW)
        panel_nan = _make_panel(n_days=150, drift_annual=0.22, vol_annual=0.14, seed=42)
        panel_nan.adv_matrix.loc[:, :] = np.nan
        panel_1e7 = _make_panel(n_days=150, drift_annual=0.22, vol_annual=0.14, seed=42)
        panel_1e7.adv_matrix.loc[:, :] = 1e7

        _, ew_nan, turn_nan, fric_nan = bt.allocate_portfolio(
            t_date, regime="BULL_LOW_VOL", is_crisis=False, panel=panel_nan
        )
        _, ew_1e7, turn_1e7, fric_1e7 = bt.allocate_portfolio(
            t_date, regime="BULL_LOW_VOL", is_crisis=False, panel=panel_1e7
        )
        self.assertGreater(sum(ew_nan.values()), 0.1)
        self.assertEqual(set(ew_nan.keys()), set(ew_1e7.keys()))
        for sym in set(ew_nan) | set(ew_1e7):
            self.assertAlmostEqual(ew_nan.get(sym, 0.0), ew_1e7.get(sym, 0.0), places=12)
        self.assertAlmostEqual(turn_nan, turn_1e7, places=12)
        self.assertAlmostEqual(fric_nan, fric_1e7, places=12)

        # Non-positive ADV (-999.0) must also fall back to 1e7 * fx_to_krw
        panel_neg = _make_panel(n_days=150, drift_annual=0.22, vol_annual=0.14, seed=42)
        panel_neg.adv_matrix.loc[:, :] = -999.0
        _, ew_neg, turn_neg, fric_neg = bt.allocate_portfolio(
            t_date, regime="BULL_LOW_VOL", is_crisis=False, panel=panel_neg
        )
        for sym in set(ew_neg) | set(ew_1e7):
            self.assertAlmostEqual(ew_neg.get(sym, 0.0), ew_1e7.get(sym, 0.0), places=12)
        self.assertAlmostEqual(turn_neg, turn_1e7, places=12)
        self.assertAlmostEqual(fric_neg, fric_1e7, places=12)

    def test_multi_horizon_weights_and_run_backtest_forwarding(self) -> None:
        panel = _make_panel(n_days=160, drift_annual=0.18, vol_annual=0.15, seed=88)
        as_of = panel.dates[-1]
        bt = HistoricalStockUniverseBacktester(
            start_date=str(panel.dates[0].date()),
            end_date=str(panel.dates[-1].date()),
            rebalance_freq_days=10,
            strict_pit=True,
        )
        bt._panel = panel

        s_short = bt.compute_alpha_scores(
            as_of, "BULL_LOW_VOL", panel=panel, horizon_weights={5: 0.70, 10: 0.30}
        )
        s_long = bt.compute_alpha_scores(
            as_of, "BULL_LOW_VOL", panel=panel, horizon_weights={60: 0.50, 120: 0.50}
        )
        max_diff = max(abs(s_short[k] - s_long[k]) for k in s_short)
        self.assertGreater(max_diff, 1e-5)

        captured_hw: List[Any] = []
        orig_alloc = bt.allocate_portfolio

        def _spy_alloc(*args: Any, **kwargs: Any) -> Any:
            captured_hw.append(kwargs.get("horizon_weights"))
            return orig_alloc(*args, **kwargs)

        bt.allocate_portfolio = _spy_alloc  # type: ignore[method-assign]
        custom_hw = {20: 0.20, 60: 0.50, 120: 0.30}
        res = bt.run_backtest(
            start_date=str(panel.dates[100].date()),
            end_date=str(panel.dates[-1].date()),
            horizon_weights=custom_hw,
        )
        self.assertGreater(len(captured_hw), 0)
        self.assertTrue(all(hw == custom_hw for hw in captured_hw))
        self.assertTrue(np.isfinite(res.cagr_pct))


class TestM1RegimePosteriorAndSafetyGuards(unittest.TestCase):
    def test_posterior_contract_keys_and_backward_compat(self) -> None:
        panel = _make_panel(n_days=160, drift_annual=0.22, vol_annual=0.12, seed=19)
        bt = HistoricalStockUniverseBacktester(strict_pit=True)
        as_of = panel.dates[-1]

        res_legacy = bt.classify_2d_regime(as_of, panel=panel)
        self.assertEqual(len(res_legacy), 3)
        reg_l, is_crisis_l, macro_l = res_legacy
        self.assertIsInstance(reg_l, str)
        self.assertIsInstance(is_crisis_l, bool)
        self.assertIsInstance(macro_l, dict)
        self.assertIn("regime_probs", macro_l)
        self.assertIn("crisis_mult", macro_l)

        reg_p, probs_p, cm_p = bt.classify_2d_regime(as_of, panel=panel, return_posterior=True)
        reg_p2, probs_p2, cm_p2 = bt.classify_2d_regime_posterior(as_of, panel=panel)
        self.assertEqual(reg_p, reg_l)
        self.assertEqual(reg_p, reg_p2)
        self.assertAlmostEqual(cm_p, cm_p2, places=8)
        self.assertEqual(probs_p, probs_p2)

        self.assertAlmostEqual(sum(probs_p.values()), 1.0, places=6)
        self.assertGreaterEqual(cm_p, 0.0)
        self.assertLessEqual(cm_p, 1.0)
        expected_keys = set(EnsembleScoringEngine.REGIME_2D_WEIGHTS.keys())
        budget_keys = set(UnifiedPortfolioAllocator.REGIME_ADAPTIVE_RISK_BUDGET.keys())
        self.assertEqual(set(probs_p.keys()), expected_keys)
        self.assertTrue(set(probs_p.keys()).issubset(budget_keys))

    def test_unbiased_active_symbol_aggregation_vs_first_20(self) -> None:
        # Construct 25 symbols: first 20 alphabetically (AAA_00..AAA_19) in SP500 are flat/negative;
        # remaining 5 symbols (ZZZ_00..ZZZ_04) in KOSPI have strong rally.
        # Unbiased market-stratified aggregation weights SP500 and KOSPI equally (not symbols[:20]).
        n_days = 120
        specs: List[Tuple[str, str, str, float]] = []
        tail_rets: Dict[str, np.ndarray] = {}
        for i in range(20):
            sym = f"AAA_{i:02d}"
            specs.append((sym, "SP500", "Financials", 100.0))
            arr = np.full(n_days, -0.0015, dtype=float)
            arr[-30:] = -0.0025
            tail_rets[sym] = arr
        for i in range(5):
            sym = f"ZZZ_{i:02d}"
            specs.append((sym, "KOSPI", "Technology", 100.0))
            arr = np.full(n_days, 0.0035, dtype=float)
            arr[-30:] = 0.0055
            tail_rets[sym] = arr

        panel_fwd = _make_panel(n_days=n_days, seed=7, extra_tail_returns=tail_rets, custom_specs=specs)
        panel_rev = _make_panel(
            n_days=n_days,
            seed=7,
            extra_tail_returns=tail_rets,
            custom_specs=list(reversed(specs)),
        )
        bt = HistoricalStockUniverseBacktester(strict_pit=True)
        d = panel_fwd.dates[-1]

        reg_f, probs_f, cm_f = bt.classify_2d_regime(d, panel=panel_fwd, return_posterior=True)
        reg_r, probs_r, cm_r = bt.classify_2d_regime(d, panel=panel_rev, return_posterior=True)
        _, _, macro_f = bt.classify_2d_regime(d, panel=panel_fwd)

        # Order permutation invariance proves p.symbols[:20] bias is gone
        self.assertEqual(reg_f, reg_r)
        self.assertAlmostEqual(cm_f, cm_r, places=8)
        for k in probs_f:
            self.assertAlmostEqual(probs_f[k], probs_r[k], places=8)
        # All 5 ZZZ symbols are above SMA200 out of 25 -> mkt_breadth == 0.20 (not 0.0 from AAA[:20])
        self.assertAlmostEqual(macro_f["mkt_breadth"], 0.20, places=4)

    def test_bear_breadth_cap_cash_shelter_backfill_and_kinematic_recovery(self) -> None:
        # Scenario A: Bear breadth < 0.45 with not is_recovery -> p_bull capped and exposure <= 0.35
        n_days = 230
        specs = [
            (f"SYM_{i:02d}", ("SP500", "NASDAQ", "KOSPI", "KOSDAQ", "RUSSELL2000")[i % 5],
             ("Technology", "Financials", "Healthcare", "Industrials", "Consumer")[i % 5], 100.0)
            for i in range(25)
        ]
        # 20 symbols in downtrend (below SMA200), 5 symbols in uptrend -> breadth = 0.20 (<0.45)
        # Mild recent bounce (+0.02 in last 5d) without triggering V-rebound (dd_improve < 0.02)
        rets_map: Dict[str, np.ndarray] = {}
        for i, (sym, _, _, _) in enumerate(specs):
            arr = np.full(n_days, -0.0020 if i < 20 else 0.0025, dtype=float)
            arr[-10:] = 0.0010
            rets_map[sym] = arr
        panel_bear = _make_panel(n_days=n_days, seed=11, extra_tail_returns=rets_map, custom_specs=specs)
        bt = HistoricalStockUniverseBacktester(strict_pit=True, top_k=20)
        d = panel_bear.dates[-1]

        reg_b, probs_b, _ = bt.classify_2d_regime(d, panel=panel_bear, return_posterior=True)
        _, is_c_b, macro_b = bt.classify_2d_regime(d, panel=panel_bear)
        self.assertFalse(macro_b["is_recovery"])
        self.assertLess(macro_b["mkt_breadth"], 0.45)
        p_bull_tot = probs_b["BULL_LOW_VOL"] + probs_b["BULL_HIGH_VOL"]
        self.assertLessEqual(p_bull_tot, 0.15 * (macro_b["mkt_breadth"] / 0.45) + 1e-4)
        self.assertNotIn("BULL", reg_b)

        # Scenario B: Extreme sub-20% breadth bounce (3/25 = 12% above SMA200) WITH kinematic recovery
        # Must stay in 0.00 cash shelter and NOT be labeled BULL_HIGH_VOL or backfill falling knives
        rets_sub20: Dict[str, np.ndarray] = {}
        rng = np.random.default_rng(123)
        for i, (sym, _, _, _) in enumerate(specs):
            arr = np.full(n_days, -0.0035 if i < 22 else 0.0040, dtype=float)
            # Volatile crash then sharp 5d rebound (triggers is_recovery via dd_improve & vol_drop / ret_3d)
            arr[-35:-6] = -0.0060 + rng.normal(0.0, 0.025, size=29)
            arr[-6:] = 0.022
            rets_sub20[sym] = arr
        panel_sub20 = _make_panel(n_days=n_days, seed=12, extra_tail_returns=rets_sub20, custom_specs=specs)
        d_s20 = panel_sub20.dates[-1]
        reg_s20, is_c_s20, macro_s20 = bt.classify_2d_regime(d_s20, panel=panel_sub20)
        self.assertTrue(macro_s20["is_recovery"])
        self.assertLess(macro_s20["mkt_breadth"], 0.20)
        self.assertNotIn("BULL", reg_s20)

        tw_s20, ew_s20, _, _ = bt.allocate_portfolio(
            d_s20, regime=reg_s20, is_crisis=is_c_s20, panel=panel_sub20, macro=macro_s20
        )
        self.assertEqual(sum(tw_s20.values()), 0.0)
        self.assertEqual(sum(ew_s20.values()), 0.0)

        # Scenario C: 20% <= breadth < 25% (e.g. 6/25 = 24%) with is_recovery=True ->
        # positive exposure allowed, but NO sub-SMA-200 falling knife backfill!
        rets_24: Dict[str, np.ndarray] = {}
        for i, (sym, _, _, _) in enumerate(specs):
            arr = np.full(n_days, -0.0035 if i < 19 else 0.0045, dtype=float)
            arr[-35:-6] = -0.0060 + rng.normal(0.0, 0.025, size=29)
            arr[-6:] = 0.022
            rets_24[sym] = arr
        panel_24 = _make_panel(n_days=n_days, seed=13, extra_tail_returns=rets_24, custom_specs=specs)
        d_24 = panel_24.dates[-1]
        reg_24, is_c_24, macro_24 = bt.classify_2d_regime(d_24, panel=panel_24)
        self.assertTrue(macro_24["is_recovery"])
        self.assertGreaterEqual(macro_24["mkt_breadth"], 0.20)
        self.assertLess(macro_24["mkt_breadth"], 0.25)

        tw_24, _, _, _ = bt.allocate_portfolio(
            d_24, regime=reg_24, is_crisis=is_c_24, panel=panel_24, macro=macro_24
        )
        trend_24 = bt.compute_sma_200_trend(d_24, panel=panel_24)
        if not is_c_24:
            self.assertGreater(sum(tw_24.values()), 0.0)
        backfilled = [sym for sym in tw_24 if not trend_24.get(sym, False)]
        self.assertEqual(backfilled, [], f"Sub-SMA200 falling knives backfilled at <25% breadth: {backfilled}")

        # Scenario D: Healthy recovery >= 30% breadth (8/25 = 32%) -> kinematic recovery positive exposure
        rets_32: Dict[str, np.ndarray] = {}
        for i, (sym, _, _, _) in enumerate(specs):
            arr = np.full(n_days, -0.0035 if i < 17 else 0.0045, dtype=float)
            arr[-35:-6] = -0.0060 + rng.normal(0.0, 0.025, size=29)
            arr[-6:] = 0.022
            rets_32[sym] = arr
        panel_32 = _make_panel(n_days=n_days, seed=14, extra_tail_returns=rets_32, custom_specs=specs)
        d_32 = panel_32.dates[-1]
        reg_32, is_c_32, macro_32 = bt.classify_2d_regime(d_32, panel=panel_32)
        self.assertTrue(macro_32["is_recovery"])
        self.assertGreaterEqual(macro_32["mkt_breadth"], 0.25)
        tw_32, _, _, _ = bt.allocate_portfolio(
            d_32, regime=reg_32, is_crisis=is_c_32, panel=panel_32, macro=macro_32
        )
        self.assertGreater(sum(tw_32.values()), 0.0)

    def test_continuous_45_58_breadth_ramp_and_sustained_high_vol_classification(self) -> None:
        # 1. Sustained vol_20d >= 0.20 (even when vol_60d is higher so vol_ratio < 1.10)
        # must NOT be classified as *_LOW_VOL.
        n_days = 140
        specs = [
            (f"VSYM_{i:02d}", ("SP500", "NASDAQ", "KOSPI", "KOSDAQ", "RUSSELL2000")[i % 5],
             ("Technology", "Financials", "Healthcare", "Industrials", "Consumer")[i % 5], 100.0)
            for i in range(25)
        ]
        rng = np.random.default_rng(55)
        common_v = rng.normal(0.0010, 0.022, size=n_days)
        common_v[-22:] = rng.normal(0.0015, 0.015, size=22)  # ~24% market vol (< 35% earlier vol)
        rets_v: Dict[str, np.ndarray] = {}
        for i, (sym, _, _, _) in enumerate(specs):
            rets_v[sym] = common_v + rng.normal(0.0, 0.002, size=n_days)
        panel_v = _make_panel(n_days=n_days, seed=55, extra_tail_returns=rets_v, custom_specs=specs)
        bt = HistoricalStockUniverseBacktester(strict_pit=True, top_k=20)
        reg_v, probs_v, _ = bt.classify_2d_regime(panel_v.dates[-1], panel=panel_v, return_posterior=True)
        p_hv = probs_v["BULL_HIGH_VOL"] + probs_v["SIDEWAYS_HIGH_VOL"] + probs_v["BEAR_HIGH_VOL"]
        self.assertGreater(p_hv, 0.45, f"Sustained vol >= 0.20 misclassified as low-vol: {reg_v}, {probs_v}")

        # 2. Smooth 45% -> 58% breadth ramp: 48% breadth (12/25) should be ramped (<= 0.55), not jump to 0.90+,
        # and BEAR_LOW_VOL must respect <= 0.40 unlevered ceiling.
        rets_48: Dict[str, np.ndarray] = {}
        for i, (sym, _, _, _) in enumerate(specs):
            rets_48[sym] = np.full(n_days, 0.0018 if i < 12 else -0.0018, dtype=float)
        panel_48 = _make_panel(n_days=n_days, seed=56, extra_tail_returns=rets_48, custom_specs=specs)
        d_48 = panel_48.dates[-1]
        tw_48, _, _, _ = bt.allocate_portfolio(
            d_48,
            regime="BULL_LOW_VOL",
            is_crisis=False,
            panel=panel_48,
            macro={"ret_20d": 0.02, "vol_20d": 0.12, "is_recovery": False},
        )
        self.assertLessEqual(sum(tw_48.values()), 0.55)

        tw_bear, _, _, _ = bt.allocate_portfolio(
            d_48,
            regime="BEAR_LOW_VOL",
            is_crisis=False,
            panel=panel_48,
            macro={
                "ret_20d": -0.03,
                "vol_20d": 0.12,
                "is_recovery": False,
                "regime_probs": {"BEAR_LOW_VOL": 1.0},
            },
            mkt_above_sma=True,
        )
        self.assertLessEqual(sum(tw_bear.values()), 0.40 + 1e-6)


class TestM1ProductionRegimeAndOrthogonalizerContracts(unittest.TestCase):
    def test_market_regime_detector_2d_probabilities_and_run_pipeline_wiring(self) -> None:
        rng = np.random.default_rng(7)
        n_days = 120
        dates = pd.bdate_range("2023-01-02", periods=n_days)
        ind_df = pd.DataFrame(
            {
                "sp500_change": rng.normal(0.20, 0.45, size=n_days),
                "kospi_change": rng.normal(0.15, 0.55, size=n_days),
                "vix": np.full(n_days, 16.5),
                "vix_raw": np.full(n_days, 16.5),
            },
            index=dates,
        )
        det = MarketRegimeDetector(n_regimes=3, rolling_window=20, enable_hysteresis=False)
        det.train(ind_df)
        info = det.predict_2d_regime(ind_df)
        self.assertIn("regime_probs", info)
        self.assertIn("regime_2d_probs", info)

        probs_1d = info["regime_probs"]
        self.assertTrue(any(k in probs_1d for k in ("p_bull", "BULL", "bull", 2)))
        probs_2d = det.predict_2d_regime_probabilities(ind_df)
        self.assertEqual(probs_2d, info["regime_2d_probs"])
        self.assertAlmostEqual(sum(probs_2d.values()), 1.0, places=6)
        self.assertEqual(set(probs_2d.keys()), set(EnsembleScoringEngine.REGIME_2D_WEIGHTS.keys()))

        # Verify src/run_pipeline.py handles p_bull / p_sideways / p_bear continuous scaling
        rp_path = PROJECT_ROOT / "src" / "run_pipeline.py"
        if not rp_path.exists():
            rp_path = TRADING_SYSTEM_DIR / "run_pipeline.py"
        rp_text = rp_path.read_text(encoding="utf-8", errors="ignore")
        self.assertIn("current_regime_probs = regime_2d_info.get('regime_probs')", rp_text)
        self.assertIn("current_2d_regime_probs = regime_2d_info.get('regime_2d_probs')", rp_text)
        self.assertIn("'p_bull'", rp_text)
        self.assertIn("'p_sideways'", rp_text)
        self.assertIn("'p_bear'", rp_text)

    def test_factor_orthogonalizer_ridge_epsilon_gt_1e3_and_default_1e6(self) -> None:
        rng = np.random.default_rng(99)
        n_sym = 80
        cols = [f"f_{i}" for i in range(10)]
        latent = rng.normal(0.0, 1.0, size=n_sym)
        data: Dict[str, Any] = {"symbol": [f"S_{i:03d}" for i in range(n_sym)]}
        for c in cols:
            raw = 0.85 * latent + 0.35 * rng.normal(0.0, 1.0, size=n_sym)
            data[c] = 1.0 / (1.0 + np.exp(-raw))
        df = pd.DataFrame(data)

        eng_default = FactorOrthogonalizerEngine(default_method="pca_zca", cov_method="oas")
        self.assertAlmostEqual(eng_default.ridge_epsilon, 1e-6, places=12)
        out_def = eng_default.orthogonalize(df, cols, method="pca_zca", preserve_top_k=2, cov_method="oas")
        X_def = out_def[cols].to_numpy(dtype=float)
        self.assertTrue(np.all(np.isfinite(X_def)))
        self.assertTrue(np.all((X_def >= 0.0) & (X_def <= 1.0)))

        eng_1e3 = FactorOrthogonalizerEngine(default_method="pca_zca", ridge_epsilon=1e-3, cov_method="oas")
        eng_050 = FactorOrthogonalizerEngine(default_method="pca_zca", ridge_epsilon=0.50, cov_method="oas")
        out_1e3 = eng_1e3.orthogonalize(df, cols, method="pca_zca", preserve_top_k=2, cov_method="oas")
        out_050 = eng_050.orthogonalize(df, cols, method="pca_zca", preserve_top_k=2, cov_method="oas")

        diff = np.max(np.abs(out_050[cols].to_numpy(dtype=float) - out_1e3[cols].to_numpy(dtype=float)))
        self.assertGreater(float(diff), 1e-3, "ridge_epsilon=0.50 must not be silently clipped to 1e-3")


if __name__ == "__main__":
    unittest.main()
