"""Verification suite for Multi-Horizon [5, 10, 20, 60, 120]d Long-Term Compounding Architecture (R1-R5)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.ai.ml_strategy_adapters import SurgeStrategyAdapter, VCPMLStrategyAdapter
from src.ai.prediction_model import (
    DEFAULT_SURGE_HORIZONS,
    SURGE_HORIZON_THRESHOLDS,
    regularize_multi_horizon_monotonicity,
)
from src.ai.vcp_ml_predictor import SURGE_HORIZONS, VCPSurgePredictor
from src.backtest.historical_stock_universe_backtester import (
    BacktestSimulationResult,
    HistoricalStockUniverseBacktester,
)
from src.backtest.historical_stock_universe_pipeline import HistoricalStockUniversePipeline
from src.config import MARKET_COST_REGISTRY, TradingConfig
from src.execution.turnover_optimizer import TurnoverOptimizer, _GLOBAL_MARKET_COST_BPS
from src.pipeline.predictor import PipelinePredictor
from src.risk.portfolio_allocator import (
    MULTI_HORIZON_TARGETS as PA_HORIZON_TARGETS,
    PortfolioAllocator as CorePortfolioAllocator,
    REGIME_HORIZON_WEIGHTS as PA_REGIME_WEIGHTS,
    blend_multi_horizon_returns_df,
    get_regime_horizon_weights as pa_get_regime_horizon_weights,
    parse_target_horizon as pa_parse_target_horizon,
    resolve_effective_horizon_days,
)
from src.risk.position_sizing import PortfolioAllocator as SizingPortfolioAllocator
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator


def _make_ohlcv(seed: int = 42, n: int = 260, drift: float = 0.0008, vol: float = 0.016) -> pd.DataFrame:
    rng = np.random.RandomState(seed)
    dates = pd.bdate_range("2023-01-02", periods=n)
    rets = rng.normal(drift, vol, size=n)
    close = 100.0 * np.cumprod(1.0 + rets)
    high = close * (1.0 + np.abs(rng.normal(0.006, 0.003, size=n)))
    low = close * (1.0 - np.abs(rng.normal(0.006, 0.003, size=n)))
    open_px = close * (1.0 + rng.normal(0.0, 0.003, size=n))
    volume = rng.randint(200_000, 1_200_000, size=n).astype(float)
    return pd.DataFrame(
        {"Open": open_px, "High": high, "Low": low, "Close": close, "Volume": volume},
        index=dates,
    )


class TestR1MultiHorizonEnsemble:
    def test_regime_horizon_weights_and_resolution(self):
        assert EnsembleScoringEngine.MULTI_HORIZON_TARGETS == (5, 10, 20, 30, 60, 120, 200)
        for regime, hw in EnsembleScoringEngine.REGIME_HORIZON_WEIGHTS.items():
            assert set(hw.keys()) == {5, 10, 20, 30, 60, 120, 200}, f"Bad keys for {regime}"
            assert abs(sum(hw.values()) - 1.0) < 1e-6, f"Weights do not sum to 1.0 for {regime}"

        assert EnsembleScoringEngine.parse_target_horizon(None) is None
        assert EnsembleScoringEngine.parse_target_horizon("20d") == 20
        assert EnsembleScoringEngine.parse_target_horizon(60) == 60

        eff_bull = EnsembleScoringEngine.resolve_effective_horizon(None, "BULL_LOW_VOL")
        eff_crisis = EnsembleScoringEngine.resolve_effective_horizon(None, "CRISIS")
        assert eff_bull > eff_crisis > 5.0
        assert EnsembleScoringEngine.resolve_effective_horizon(20, "BULL_LOW_VOL") == 20.0

    def test_multi_horizon_blending_vs_explicit_horizon_and_gates(self):
        engine = EnsembleScoringEngine()
        # Sym A has strong 60d/120d compounding alpha; Sym B has high 5d/10d pop but weak 60d/120d.
        reg_df = pd.DataFrame(
            {
                "symbol": ["SYMA", "SYMB", "DIST"],
                "expected_return_5d": [0.005, 0.030, 0.035],
                "expected_return_10d": [0.012, 0.032, 0.036],
                "expected_return_20d": [0.025, 0.025, 0.038],
                "expected_return_60d": [0.110, 0.012, 0.120],
                "expected_return_120d": [0.220, 0.005, 0.230],
            }
        )
        surge_df = pd.DataFrame(
            {
                "symbol": ["SYMA", "SYMB", "DIST"],
                "surge_1d": [0.04, 0.07, 0.05],
                "surge_3d": [0.06, 0.10, 0.07],
                "surge_5d": [0.08, 0.14, 0.09],
                "surge_10d": [0.12, 0.15, 0.12],
                "surge_20d": [0.18, 0.16, 0.15],
                "surge_60d": [0.35, 0.17, 0.25],
                "surge_120d": [0.48, 0.18, 0.30],
            }
        )
        fundamentals_df = pd.DataFrame(
            {
                "symbol": ["SYMA", "SYMB", "DIST"],
                "roe": [0.18, 0.12, -0.25],
                "operating_margin": [0.22, 0.10, -0.30],
            }
        )

        # Held symbol triggers Retention Hysteresis vs new entry
        res_multi_bull = engine.calculate_ensemble_score(
            regime="BULL_LOW_VOL",
            reg_df=reg_df,
            surge_df=surge_df,
            target_horizon=None,
            held_symbols={"SYMA"},
            fundamentals_df=fundamentals_df,
        )
        assert not res_multi_bull.empty
        assert res_multi_bull.attrs.get("effective_horizon_days", 0.0) > 25.0
        assert "roe" in res_multi_bull.columns and "operating_margin" in res_multi_bull.columns

        by_sym = res_multi_bull.set_index("symbol")
        assert by_sym.loc["SYMA", "ensemble_score"] > by_sym.loc["SYMB", "ensemble_score"]
        assert by_sym.loc["DIST", "ensemble_score"] < by_sym.loc["SYMA", "ensemble_score"]

        # Explicit legacy 20d mode locks effective horizon cleanly to 20.0d
        res_explicit_20 = engine.calculate_ensemble_score(
            regime="BULL_LOW_VOL",
            reg_df=reg_df,
            surge_df=surge_df,
            target_horizon=20,
            fundamentals_df=fundamentals_df,
        )
        assert res_explicit_20.attrs.get("effective_horizon_days") == 20.0

        # Crisis horizon compresses below Bull horizon
        res_crisis = engine.calculate_ensemble_score(
            regime="CRISIS",
            reg_df=reg_df,
            surge_df=surge_df,
            target_horizon=None,
            fundamentals_df=fundamentals_df,
        )
        assert res_crisis.attrs["effective_horizon_days"] < res_multi_bull.attrs["effective_horizon_days"]

        # PipelinePredictor forwards target_horizon=None properly
        pred = PipelinePredictor()
        out_pipe = pred.calculate_regime_ensemble(
            engine,
            "BULL_LOW_VOL",
            {"regression": reg_df, "surge": surge_df},
            target_horizon=None,
        )
        assert not out_pipe.empty and out_pipe.attrs.get("effective_horizon_days", 0.0) > 25.0

    def test_f4_30d_200d_dispersion_scaling_and_tier_balance(self):
        engine = EnsembleScoringEngine()
        # Verify 200d compounders remain discriminated across top decile without saturating at 1.0
        n = 20
        reg_df = pd.DataFrame(
            {
                "symbol": [f"CMP_{i:02d}" for i in range(n)],
                "market": ["SP500"] * n,
                "volatility_20d": np.linspace(0.012, 0.032, n),
                "expected_return_5d": np.full(n, 0.005),
                "expected_return_10d": np.full(n, 0.010),
                "expected_return_20d": np.linspace(0.01, 0.08, n),
                "expected_return_30d": np.linspace(0.02, 0.14, n),
                "expected_return_60d": np.linspace(0.04, 0.28, n),
                "expected_return_120d": np.linspace(0.06, 0.45, n),
                "expected_return_200d": np.linspace(0.08, 0.85, n),
            }
        )
        hw = engine.get_regime_horizon_weights("BULL_LOW_VOL")
        blended, found_h = engine._blend_multi_horizon_regression(reg_df, hw)
        assert 30 in found_h and 200 in found_h
        assert blended is not None and blended.notna().all()
        assert blended.iloc[-1] > blended.iloc[-2] > blended.iloc[-3]
        assert blended.iloc[-1] < 0.9999

        # Zero-return neutrality under heteroskedastic volatility_20d
        zero_df = reg_df.copy()
        for h in (5, 10, 20, 30, 60, 120, 200):
            zero_df[f"expected_return_{h}d"] = 0.0
        zero_blended, _ = engine._blend_multi_horizon_regression(zero_df, hw)
        assert zero_blended is not None
        np.testing.assert_allclose(zero_blended.to_numpy(dtype=float), 0.50, atol=1e-9)

        # Tier balance restoration in Bull / Sideways
        tw_bull = engine.get_regime_adaptive_tier_weights("BULL_LOW_VOL")
        tw_side = engine.get_regime_adaptive_tier_weights("SIDEWAYS_LOW_VOL")
        assert tw_bull["slow"] >= 0.32 and tw_bull["fast"] >= 0.25
        assert tw_side["slow"] >= 0.32
        assert abs(sum(tw_bull.values()) - 1.0) < 1e-8
        assert abs(sum(tw_side.values()) - 1.0) < 1e-8


class TestR1MultiHorizonAllocators:
    def test_portfolio_allocators_blend_and_stay_unlevered(self):
        assert PA_HORIZON_TARGETS == (5, 10, 20, 60, 120)
        assert abs(sum(pa_get_regime_horizon_weights("BULL_LOW_VOL").values()) - 1.0) < 1e-6
        assert pa_parse_target_horizon(None) is None
        assert pa_parse_target_horizon("10d") == 10
        assert resolve_effective_horizon_days(None, "BULL_LOW_VOL") > resolve_effective_horizon_days(None, "CRISIS")

        pa_core = CorePortfolioAllocator(target_horizon=None)
        assert isinstance(pa_core.target_horizon, int) and pa_core.target_horizon == 39
        assert pa_core.get_effective_horizon("BULL_LOW_VOL") > pa_core.get_effective_horizon("CRISIS")
        pa_fixed = CorePortfolioAllocator(target_horizon=20)
        assert pa_fixed.get_effective_horizon("BULL_LOW_VOL") == 20.0

        preds_df = pd.DataFrame(
            {
                "symbol": ["AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "005930", "000660"],
                "expected_return_5d": [0.008, 0.010, 0.015, 0.009, 0.011, 0.012, 0.007, 0.006],
                "expected_return_10d": [0.018, 0.020, 0.032, 0.019, 0.022, 0.024, 0.015, 0.014],
                "expected_return_20d": [0.032, 0.035, 0.060, 0.034, 0.040, 0.044, 0.028, 0.026],
                "expected_return_60d": [0.080, 0.095, 0.150, 0.085, 0.098, 0.110, 0.065, 0.060],
                "expected_return_120d": [0.140, 0.175, 0.280, 0.150, 0.180, 0.195, 0.110, 0.105],
                "ensemble_score": [0.72, 0.78, 0.88, 0.74, 0.80, 0.82, 0.69, 0.66],
                "market": ["SP500", "NASDAQ", "NASDAQ", "NASDAQ", "NASDAQ", "NASDAQ", "KOSPI", "KOSPI"],
                "sector": ["Technology", "Technology", "Technology", "Communication", "Consumer Discretionary", "Communication", "Technology", "Technology"],
            }
        )
        blended, used_horizons = blend_multi_horizon_returns_df(preds_df, regime="BULL_LOW_VOL")
        assert blended is not None and len(used_horizons) == 5
        assert np.all(np.isfinite(blended)) and np.all(blended > 0.0)

        prices = {sym: _make_ohlcv(seed=10 + i) for i, sym in enumerate(preds_df["symbol"])}

        pa_sizing = SizingPortfolioAllocator(
            max_single_position=0.15,
            max_total_allocation=0.95,
            max_sector_exposure=0.60,
            target_horizon=None,
        )
        w_sizing = pa_sizing.allocate(preds_df, prices, total_portfolio_value=100_000_000.0)
        assert isinstance(w_sizing, pd.DataFrame) and not w_sizing.empty
        assert 0.0 < float(w_sizing["weight"].sum()) <= 1.0 + 1e-6
        assert float(w_sizing["weight"].max()) <= 0.15 + 1e-6

        upa = UnifiedPortfolioAllocator(
            target_volatility=0.12,
            max_single_weight=0.20,
            max_sector_weight=0.60,
            default_max_total_allocation=1.0,
            target_horizon=None,
            enable_dynamic_regime_leverage=False,
        )
        w_upa = upa.allocate(preds_df, prices, total_portfolio_value=100_000_000.0, regime="BULL_LOW_VOL")
        if isinstance(w_upa, pd.DataFrame):
            assert not w_upa.empty
            weights_list = w_upa["weight"].astype(float).tolist()
        elif isinstance(w_upa, dict) and "weights" in w_upa and isinstance(w_upa["weights"], dict):
            weights_list = [float(x) for x in w_upa["weights"].values()]
        else:
            weights_list = [float(v.get("weight", 0.0) if isinstance(v, dict) else v) for k, v in w_upa.items() if k in preds_df["symbol"].values]
        assert len(weights_list) > 0
        assert sum(weights_list) <= 1.0 + 1e-6
        assert all(w <= 0.20 + 1e-6 for w in weights_list)


class TestR2SurgeAndVCPSevenHorizons:
    def test_surge_horizons_thresholds_and_monotonicity(self):
        expected = [1, 3, 5, 10, 20, 60, 120]
        assert DEFAULT_SURGE_HORIZONS == expected
        assert SURGE_HORIZONS == expected
        assert set(SURGE_HORIZON_THRESHOLDS.keys()) == set(expected)

        df_inv = pd.DataFrame(
            {
                "symbol": ["AAA", "BBB"],
                "surge_1d": [0.40, 0.15],
                "surge_3d": [0.20, 0.12],
                "surge_5d": [0.35, 0.20],
                "surge_10d": [0.18, 0.10],
                "surge_20d": [0.42, 0.30],
                "surge_60d": [0.25, 0.28],
                "surge_120d": [0.50, 0.12],
            }
        )
        out = regularize_multi_horizon_monotonicity(df_inv)
        cols = [f"surge_{h}d" for h in expected]
        for idx in range(len(out)):
            vals = [float(out.iloc[idx][c]) for c in cols]
            assert vals == sorted(vals), f"Monotonicity violated in row {idx}: {vals}"

    def test_vcp_short_series_and_heuristic_fallback(self, tmp_path):
        predictor = VCPSurgePredictor(model_dir=str(tmp_path))
        predictor.models = {}
        predictor.lgb_models = {}
        predictor.cat_models = {}

        # Series shorter than full 120d lookahead + 200d feature warmup (e.g. 240 bars)
        # must still retain valid shorter-horizon samples under any(...) instead of dropping all rows.
        prices_dict = {
            "SHORT": _make_ohlcv(seed=7, n=240, drift=0.0012),
            "LONG": _make_ohlcv(seed=8, n=360, drift=0.0010),
        }
        univ = pd.DataFrame({"symbol": ["SHORT", "LONG"], "market": ["SP500", "SP500"]})
        feats_short = predictor._windowed_vcp_features(prices_dict["SHORT"], step=10)
        assert not feats_short.empty
        assert any(feats_short.get(f"surge_{h}d") is not None and feats_short[f"surge_{h}d"].notna().any() for h in SURGE_HORIZONS)
        feats_long = predictor._windowed_vcp_features(prices_dict["LONG"], step=10)
        assert not feats_long.empty

        res = predictor.predict(prices_dict, indicator_df=None, universe=univ)
        assert not res.empty
        for h in SURGE_HORIZONS:
            col = f"vcp_{h}d"
            assert col in res.columns
            assert ((res[col] >= 0.0) & (res[col] <= 1.0)).all()
        cols = [f"vcp_{h}d" for h in SURGE_HORIZONS]
        for idx in range(len(res)):
            vals = [float(res.iloc[idx][c]) for c in cols]
            assert vals == sorted(vals), f"VCP heuristic monotonicity violated: {vals}"

    def test_strategy_adapters_multi_horizon_blend(self):
        class _DummySurgeModel:
            def predict_all(self, prices_dict, indicator_df=None, **kwargs):
                return (
                    pd.DataFrame({"symbol": ["AAA"], "expected_return": [0.04]}),
                    pd.DataFrame(
                        {
                            "symbol": ["AAA"],
                            "surge_1d": [0.05],
                            "surge_3d": [0.07],
                            "surge_5d": [0.10],
                            "surge_10d": [0.14],
                            "surge_20d": [0.22],
                            "surge_60d": [0.32],
                            "surge_120d": [0.45],
                        }
                    ),
                )

            def predict(self, prices_dict, indicator_df=None, universe=None):
                return self.predict_all(prices_dict, indicator_df=indicator_df)

        class _DummyVCPModel:
            def predict(self, prices_dict, indicator_df=None, universe=None):
                return pd.DataFrame(
                    {
                        "symbol": ["AAA"],
                        "vcp_1d": [0.04],
                        "vcp_3d": [0.06],
                        "vcp_5d": [0.11],
                        "vcp_10d": [0.15],
                        "vcp_20d": [0.24],
                        "vcp_60d": [0.35],
                        "vcp_120d": [0.46],
                    }
                )

        df_surge = SurgeStrategyAdapter(model_instance=_DummySurgeModel()).compute_scores({"AAA": _make_ohlcv()})
        assert not df_surge.empty
        s_col = "surge_score" if "surge_score" in df_surge.columns else "score"
        assert np.isfinite(float(df_surge.iloc[0][s_col]))
        assert float(df_surge.iloc[0][s_col]) > 0.15

        df_vcp = VCPMLStrategyAdapter(model_instance=_DummyVCPModel()).compute_scores({"AAA": _make_ohlcv()})
        assert not df_vcp.empty
        v_col = "vcp_score" if "vcp_score" in df_vcp.columns else ("vcp_ml_score" if "vcp_ml_score" in df_vcp.columns else "score")
        assert np.isfinite(float(df_vcp.iloc[0][v_col]))
        assert float(df_vcp.iloc[0][v_col]) > 0.15


class TestR3R4ConfigAndGlobalBacktester:
    def test_config_train_start_date_2006(self):
        assert TradingConfig().train_start_date == "2006-01-01"

    def test_turnover_optimizer_18_global_markets(self):
        assert len(MARKET_COST_REGISTRY) == 18
        opt = TurnoverOptimizer()
        for mkt in MARKET_COST_REGISTRY.keys():
            bps = opt.resolve_cost_bps("TEST_SYM", market=mkt)
            thresh = opt.resolve_threshold(mkt)
            assert bps > 0.0, f"Invalid bps for {mkt}: {bps}"
            assert thresh > 0.0, f"Invalid threshold for {mkt}: {thresh}"
        assert set(MARKET_COST_REGISTRY.keys()).issubset(set(_GLOBAL_MARKET_COST_BPS.keys()))

    def test_strict_pit_global_markets_zero_synthetic_and_multi_horizon_eval(self):
        pipeline = HistoricalStockUniversePipeline(strict_pit=True)
        panel = pipeline.load_30year_stock_universe_panel(
            start_date="2020-01-01",
            end_date="2021-12-31",
            markets=list(MARKET_COST_REGISTRY.keys()),
            symbols_per_market=15,
        )
        assert pipeline._synthetic_price_rows == 0
        assert pipeline._synthetic_fundamental_rows == 0
        assert len(panel.symbols) >= 15
        assert {"SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ"}.issubset(set(panel.market_map.values()))

        backtester = HistoricalStockUniverseBacktester(pipeline=pipeline, strict_pit=True)
        dates = pd.bdate_range("2020-01-01", periods=300)
        daily_ret = pd.Series(0.0012, index=dates)
        equity = pd.Series(100_000_000.0 * np.cumprod(1.0 + daily_ret.values), index=dates)
        sim = BacktestSimulationResult(
            summary={},
            annual_distribution=pd.DataFrame(),
            crisis_breakdown=pd.DataFrame(),
            weights_history=pd.DataFrame(),
            daily_curve=pd.DataFrame({"equity": equity, "daily_return": daily_ret}),
            equity_curve=equity,
            daily_returns=daily_ret,
            gross_returns=daily_ret,
            gross_equity_curve=equity,
            turnover_series=pd.Series(0.0, index=dates),
            friction_series=pd.Series(0.0, index=dates),
            friction_bps_series=pd.Series(0.0, index=dates),
            rebalance_records=[],
            metrics={},
        )
        mh = backtester.compute_multi_horizon_evaluation(sim)
        for key in ("rolling_5d", "rolling_10d", "rolling_20d", "rolling_60d", "rolling_120d", "rolling_252d"):
            assert key in mh["horizons"], f"Missing {key} in multi_horizon_evaluation"
            assert "max_drawdown_pct" in mh["horizons"][key]
            assert np.isfinite(float(mh["horizons"][key]["realized_cagr_pct"]))

    def test_allocate_portfolio_post_cap_enforced_with_turnover_optimizer(self):
        pipeline = HistoricalStockUniversePipeline(strict_pit=True)
        bt = HistoricalStockUniverseBacktester(
            pipeline=pipeline,
            max_stock_weight=0.05,
            max_sector_weight=0.25,
            max_adv_participation=0.015,
            strict_pit=True,
        )
        panel = pipeline.load_30year_stock_universe_panel(
            start_date="2020-01-01",
            end_date="2022-12-31",
            markets=["SP500", "NASDAQ", "KOSPI"],
            symbols_per_market=15,
        )
        snap_date = panel.dates[-1]
        snap = panel.get_cross_section(snap_date)
        scores = {str(sym): float(val) for sym, val in zip(snap.index, np.linspace(0.4, 0.95, len(snap)))}
        exec_w, target_w, _, _ = bt.allocate_portfolio(
            date=snap_date,
            current_weights={},
            alphas=scores,
            regime="BULL_LOW_VOL",
            panel=panel,
        )
        for w in (exec_w, target_w):
            if w:
                assert max(w.values()) <= 0.05 + 1e-6
                assert sum(w.values()) <= 1.00 + 1e-6
                sec_totals = {}
                for sym, val in w.items():
                    sec = panel.sector_map.get(sym, "Industrials")
                    sec_totals[sec] = sec_totals.get(sec, 0.0) + val
                assert max(sec_totals.values()) <= 0.25 + 1e-6
