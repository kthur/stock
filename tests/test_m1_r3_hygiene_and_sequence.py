"""Milestone M1 verification tests for F1 (R3 Data Integrity & Outcome Causalization),
F2 (Signal Missingness & Sparse Hygiene), and F3 (ML Long-Horizon Features, LSTM Alignment,
and MultiHorizonSequenceForecaster wiring).
"""

import logging
import os
import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from src.ai.feature_engineering import ALPHA_FEATURES, fit_scaler
from src.ai.lstm_predictor import DEFAULT_LSTM_FEATURES, LSTMPredictor
from src.ai.multi_horizon_sequence_forecaster import MultiHorizonSequenceForecaster
from src.ai.prediction_model import OnDevicePredictionModel, RANK_FEATURES
from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.analysis.coverage_analyzer import StrategyCoverageAnalyzer
from src.data_layer.earnings_data import _fetch_fundamentals_network
from src.pipeline.strategy_executor import (
    AlphaStrategyExecutor,
    PipelineStrategyContext,
    StrategySpec,
)
from src.run_pipeline import _prepare_lagged_fundamentals_df


def _make_ohlcv(n_days: int = 180, start: str = "2024-01-01", seed: int = 42, drift: float = 0.0008) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, periods=n_days)
    rets = rng.normal(drift, 0.015, n_days)
    close = 100.0 * np.cumprod(1.0 + rets)
    open_p = close * (1.0 + rng.normal(0.0, 0.003, n_days))
    high = np.maximum(open_p, close) * (1.0 + np.abs(rng.normal(0.0, 0.006, n_days)))
    low = np.minimum(open_p, close) * (1.0 - np.abs(rng.normal(0.0, 0.006, n_days)))
    volume = rng.integers(100_000, 1_000_000, size=n_days).astype(float)
    return pd.DataFrame(
        {"Open": open_p, "High": high, "Low": low, "Close": close, "Volume": volume},
        index=dates,
    )


def _make_indicators(dates: pd.DatetimeIndex) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    return pd.DataFrame(
        {
            "vix_change": rng.normal(0.0, 1.5, len(dates)),
            "us10y": 4.2 + rng.normal(0.0, 0.05, len(dates)),
            "usdkrw_change": rng.normal(0.0, 0.3, len(dates)),
            "sp500_change": rng.normal(0.05, 0.8, len(dates)),
            "dxy_change": rng.normal(0.0, 0.2, len(dates)),
            "wti_change": rng.normal(0.0, 1.0, len(dates)),
            "kospi_change": rng.normal(0.04, 0.9, len(dates)),
            "kosdaq_change": rng.normal(0.04, 1.1, len(dates)),
            "put_call_ratio": np.full(len(dates), 0.85),
            "ktb_spread": np.full(len(dates), 0.35),
        },
        index=dates,
    )


# ─────────────────────────────────────────────────────────────────────────────
# F1: PIT Lagged Fundamentals & has_fundamental Placeholder Guard
# ─────────────────────────────────────────────────────────────────────────────


class TestF1DataIntegrity:
    def test_prepare_lagged_fundamentals_df_blocks_unfiled_future_records(self):
        """Empty post-lag slice must return empty DataFrame (never leak future unfiled rows)."""
        class _FakeStorage:
            def get_all_fundamentals(self, syms):
                # Q4 2025 annual (Dec 31): KRX needs +90d (2026-03-31), US needs +60d (2026-03-01)
                return pd.DataFrame([
                    {
                        "symbol": "005930",
                        "date": "2025-12-31",
                        "revenue": 1e12,
                        "operating_income": 1e11,
                        "net_income": 8e10,
                        "book_value": 5e12,
                        "shares_outstanding": 1e8,
                    },
                    {
                        "symbol": "AAPL",
                        "date": "2025-12-31",
                        "revenue": 1e11,
                        "operating_income": 2e10,
                        "net_income": 1.5e10,
                        "book_value": 6e10,
                        "shares_outstanding": 1e9,
                    },
                ])

        storage = _FakeStorage()
        # Cutoff 2026-02-15: neither KRX (90d -> Mar 31) nor US (60d -> Mar 01) has filed!
        res_before = _prepare_lagged_fundamentals_df(storage, ["005930", "AAPL"], "2026-02-15")
        assert res_before.empty

        # Cutoff 2026-03-10: under conservative 90d default SEC/KRX annual lag (-> Mar 31), neither is filed yet
        res_mid = _prepare_lagged_fundamentals_df(storage, ["005930", "AAPL"], "2026-03-10")
        assert res_mid.empty

        # Cutoff 2026-04-01: both are filed
        res_after = _prepare_lagged_fundamentals_df(storage, ["005930", "AAPL"], "2026-04-01")
        assert set(res_after["symbol"]) == {"005930", "AAPL"}

    def test_prepare_lagged_fundamentals_df_handles_tz_aware_dates(self):
        class _TzStorage:
            def get_all_fundamentals(self, syms):
                return pd.DataFrame([{
                    "symbol": "AAPL",
                    "date": pd.Timestamp("2025-09-30", tz="UTC"),
                    "date_available": pd.Timestamp("2025-11-10", tz="UTC"),
                    "revenue": 1e9,
                    "operating_income": 1e8,
                    "net_income": 8e7,
                    "book_value": 2e9,
                    "shares_outstanding": 1e7,
                }])

        res = _prepare_lagged_fundamentals_df(_TzStorage(), ["AAPL"], "2025-12-01")
        assert len(res) == 1
        assert res["symbol"].iloc[0] == "AAPL"

    def test_earnings_data_emits_nan_for_missing_statement_fields(self):
        """Missing income statement / balance sheet lines must yield np.nan (not 0.0)."""
        fake_ticker = MagicMock()
        # Income statement has ONLY Net Income — no Total Revenue, no Operating Income, no EPS
        dates = pd.to_datetime(["2025-09-30", "2025-06-30"])
        fake_ticker.quarterly_income_stmt = pd.DataFrame(
            {dates[0]: [100.0], dates[1]: [90.0]},
            index=["Net Income"],
        )
        fake_ticker.quarterly_cash_flow = pd.DataFrame()
        fake_ticker.cash_flow = pd.DataFrame()
        fake_ticker.quarterly_balance_sheet = pd.DataFrame()
        fake_ticker.balance_sheet = pd.DataFrame()
        fake_ticker.info = {}
        fake_ticker.fast_info = None

        with patch("src.data_layer.earnings_data.yf.Ticker", return_value=fake_ticker), \
             patch("src.data_layer.earnings_data.get_global_rate_limiter") as mock_rl:
            mock_rl.return_value.wait.return_value = None
            df_out = _fetch_fundamentals_network("TEST")

        assert not df_out.empty
        assert df_out["revenue"].isna().all()
        assert df_out["eps"].isna().all()
        assert df_out["book_value"].isna().all()
        assert df_out["operating_margin"].isna().all()

    def test_merge_fundamentals_zero_revenue_placeholder_marks_has_fundamental_zero(self, tmp_path):
        """revenue=0.0 or NaN placeholders in DB/cache must produce has_fundamental == 0.0."""
        model = OnDevicePredictionModel(model_dir=str(tmp_path))
        df_px = _make_ohlcv(100, start="2024-01-01")

        fund_zero_cache = {
            "ZERO_REV": pd.DataFrame([{
                "date": "2023-09-30",
                "revenue": 0.0,
                "operating_income": 0.0,
                "net_income": 0.0,
                "eps": 0.0,
                "dividend_per_share": 0.0,
                "book_value": 0.0,
            }]),
            "REAL_REV": pd.DataFrame([{
                "date": "2023-09-30",
                "revenue": 5e9,
                "operating_income": 5e8,
                "net_income": 4e8,
                "eps": 2.5,
                "dividend_per_share": 0.5,
                "book_value": 1e10,
            }]),
        }

        m_zero = model.merge_fundamentals("ZERO_REV", df_px, fundamentals_cache=fund_zero_cache)
        assert (m_zero["has_fundamental"] == 0.0).all()

        m_real = model.merge_fundamentals("REAL_REV", df_px, fundamentals_cache=fund_zero_cache)
        assert (m_real["has_fundamental"] == 1.0).all()

    def test_merge_fundamentals_sql_null_object_columns_and_mixed_dates(self, tmp_path):
        """Regression (CANADA_TSX Daily Pipeline): SQLite NULL eps/revenue/dividend_per_share
        arrive as Python None (object dtype) and must not raise TypeError during growth calc
        or silently drop every symbol before predict_all().
        """
        from src.data_layer.indicator_storage import MarketIndicatorStorage

        storage = MarketIndicatorStorage(str(tmp_path / "ind.db"))
        try:
            with storage._connect() as conn:
                # 6 symbols with NULL eps & dividend_per_share + mixed date formats / NULL date_available
                for sym in ("RY", "TD", "ENB", "CNQ", "CP", "CNR"):
                    conn.execute(
                        "INSERT INTO stock_fundamentals (symbol, date, revenue, operating_income, net_income, eps, dividend_per_share, date_available) "
                        "VALUES (?, '2025-06-30', 1e9, 2e8, 1.5e8, NULL, NULL, '2025-08-14')",
                        (sym,),
                    )
                    conn.execute(
                        "INSERT INTO stock_fundamentals (symbol, date, revenue, operating_income, net_income, eps, dividend_per_share, date_available) "
                        "VALUES (?, '2025-09-30 00:00:00', 1.1e9, 2.2e8, 1.6e8, NULL, NULL, NULL)",
                        (sym,),
                    )
                # 1 symbol with all-NULL revenue and eps across 2 rows
                conn.execute(
                    "INSERT INTO stock_fundamentals (symbol, date, revenue, operating_income, net_income, eps, dividend_per_share, date_available) "
                    "VALUES ('BNS', '2025-06-30', NULL, NULL, NULL, NULL, NULL, '2025-08-14')"
                )
                conn.execute(
                    "INSERT INTO stock_fundamentals (symbol, date, revenue, operating_income, net_income, eps, dividend_per_share, date_available) "
                    "VALUES ('BNS', '2025-09-30', NULL, NULL, NULL, NULL, NULL, '2025-11-14')"
                )
                conn.commit()

            syms = ["RY", "TD", "ENB", "CNQ", "CP", "CNR", "BNS"]
            all_f = storage.get_all_fundamentals(syms)
            assert all_f["eps"].dtype == object
            fund_cache = {s: g for s, g in all_f.groupby("symbol")}

            model = OnDevicePredictionModel(model_dir=str(tmp_path / "models"))
            px_dict = {}
            for i, sym in enumerate(syms):
                df_px = _make_ohlcv(120, start="2025-07-01", seed=100 + i)
                merged = model.merge_fundamentals(sym, df_px, storage=storage, fundamentals_cache=fund_cache)
                assert len(merged) == 120
                assert merged["eps"].isna().all(), f"{sym} eps should stay NaN under PIT NULL schema"
                assert (merged["eps_growth_1y"] == 0.0).all()
                if sym == "BNS":
                    assert (merged["has_fundamental"] == 0.0).all()
                    assert merged["revenue"].isna().all()
                else:
                    assert (merged["has_fundamental"].iloc[-1] == 1.0)
                px_dict[sym] = merged

            mkt_map = {s: "canada_tsx" for s in syms}
            res_df, _ = model.predict_all(px_dict, indicator_df=None, symbol_to_market=mkt_map, storage=storage, fundamentals_cache=fund_cache)
            assert not res_df.empty
            assert set(res_df["symbol"]) == set(syms)
        finally:
            storage.close()

    def test_batch_compute_inference_features_logs_skipped_short_bars(self, tmp_path, caplog):
        """Symbols with 30-64 bars are skipped by _create_features and must be logged as WARNING."""
        model = OnDevicePredictionModel(model_dir=str(tmp_path / "models"))
        px_dict = {
            "SHORT1": _make_ohlcv(45, start="2025-09-01", seed=1),
            "SHORT2": _make_ohlcv(60, start="2025-09-01", seed=2),
            "OK1": _make_ohlcv(100, start="2025-07-01", seed=3),
            "OK2": _make_ohlcv(100, start="2025-07-01", seed=4),
        }
        mkt_map = {s: "canada_tsx" for s in px_dict}
        with caplog.at_level(logging.WARNING):
            res_df, _ = model.predict_all(px_dict, indicator_df=None, symbol_to_market=mkt_map)

        assert set(res_df["symbol"]) == {"OK1", "OK2"}
        assert any("short<65d=2" in rec.message for rec in caplog.records)


# ─────────────────────────────────────────────────────────────────────────────
# F2: Signal Missingness & Sparse Hygiene
# ─────────────────────────────────────────────────────────────────────────────


class TestF2SignalHygiene:
    def test_strategy_executor_preserves_nan_and_skips_momentum_fallback(self, tmp_path):
        """With fallback_on_error=False, missing symbols & NaNs must NOT become 5d-tanh or 0.50."""
        def sparse_strat(ctx):
            return pd.DataFrame({
                "symbol": ["SYM_A", "SYM_B"],
                "sparse_score": [0.85, np.nan],
            })

        def all_nan_strat(ctx):
            return pd.DataFrame({
                "symbol": ["SYM_A", "SYM_B"],
                "all_nan_score": [np.nan, np.nan],
            })

        def failing_strat(ctx):
            raise RuntimeError("boom")

        specs = [
            StrategySpec("sparse", "Sparse", sparse_strat, "sparse_score", "Sparse", "sparse.txt"),
            StrategySpec("allnan", "AllNaN", all_nan_strat, "all_nan_score", "AllNaN", "allnan.txt"),
            StrategySpec("fail", "Fail", failing_strat, "fail_score", "Fail", "fail.txt"),
        ]
        universe = pd.DataFrame({
            "symbol": ["SYM_A", "SYM_B", "SYM_C"],
            "name": ["A", "B", "C"],
            "market": ["SP500", "SP500", "SP500"],
        })
        prices = {s: _make_ohlcv(40, seed=i) for i, s in enumerate(["SYM_A", "SYM_B", "SYM_C"])}
        ctx = PipelineStrategyContext(
            universe=universe, infer_data_dict=prices, cfg=None, result_dir=str(tmp_path)
        )
        res = AlphaStrategyExecutor(specs=specs).execute_all(ctx, fallback_on_error=False)

        sp_df = res.get("sparse")
        assert sp_df["sparse_score"].dtype == np.float64
        assert sp_df.loc[sp_df["symbol"] == "SYM_A", "sparse_score"].iloc[0] == pytest.approx(0.85)
        assert pd.isna(sp_df.loc[sp_df["symbol"] == "SYM_B", "sparse_score"].iloc[0])
        assert "SYM_C" not in set(sp_df["symbol"])

        # All-NaN strategy stays all-NaN and does NOT write a bogus report file
        an_df = res.get("allnan")
        assert an_df["all_nan_score"].isna().all()
        assert not (tmp_path / "allnan.txt").exists()

        # Failing strategy returns empty DataFrame
        assert res.get("fail").empty

    def test_nan_sparse_strategies_flow_cleanly_through_ensemble_and_coverage_analyzer(self):
        """NaN sparse strategies get zero weight in EnsembleScoringEngine & true coverage in StrategyCoverageAnalyzer."""
        scorer = EnsembleScoringEngine()
        reg_df = pd.DataFrame({
            "symbol": ["A", "B", "C", "D"],
            "market": ["SP500"] * 4,
            "expected_return": [0.05, 0.03, -0.01, 0.02],
            "close": [100.0, 100.0, 100.0, 100.0],
        })
        vcp_rule_df = pd.DataFrame({
            "symbol": ["A", "B", "C", "D"],
            "vcp_rule_score": [0.85, np.nan, np.nan, np.nan],
        })
        stat_arb_df = pd.DataFrame({
            "symbol": ["A", "B", "C", "D"],
            "stat_arb_score": [np.nan, 0.72, np.nan, np.nan],
        })
        ens = scorer.calculate_ensemble_score(
            regime="BULL_LOW_VOL",
            regression_df=reg_df,
            vcp_rule_df=vcp_rule_df,
            stat_arb_df=stat_arb_df,
        )
        assert not ens.empty
        assert np.all(np.isfinite(ens["ensemble_score"].values))
        assert hasattr(scorer, "raw_scores")
        assert pd.isna(scorer.raw_scores.loc[scorer.raw_scores["symbol"] == "C", "vcp_rule_score"].iloc[0])

        cov = StrategyCoverageAnalyzer().analyze_coverage(ens, raw_scores=scorer.raw_scores)
        cov_map = cov.get("strategies", {})
        if "vcp_rule" in cov_map:
            assert cov_map["vcp_rule"]["coverage_pct"] == pytest.approx(25.0)
        if "stat_arb" in cov_map:
            assert cov_map["stat_arb"]["coverage_pct"] == pytest.approx(25.0)

    def test_run_pipeline_f1_f2_configuration_flags(self):
        """Verify pipeline stage sets fallback_on_error=False, days=240, and no 0.50 sparse backfill."""
        rp_parts = [Path("src/run_pipeline.py").read_text(encoding="utf-8")]
        ers_path = Path("src/pipeline/ensemble_risk_stage.py")
        if ers_path.exists():
            rp_parts.append(ers_path.read_text(encoding="utf-8"))
        rp_src = "\n".join(rp_parts)
        assert "_strat_executor.execute_all(_strat_ctx, fallback_on_error=False)" in rp_src
        assert "days=240" in rp_src
        # No 0.50 fallback in lines around sparse strategy alignment
        m = re.search(r"# ── M1: Strategy Defect.*?# Strategy Execution Health Gate", rp_src, re.S)
        assert m is not None
        block = m.group(0)
        assert "0.50" not in block


# ─────────────────────────────────────────────────────────────────────────────
# F3: LSTM Alignment, Single Scheduler, Causal Features, & MH Forecaster
# ─────────────────────────────────────────────────────────────────────────────


class TestF3MLSequenceAndFeatures:
    def test_lstm_single_scheduler_does_not_overwrite_plateau_decay(self):
        """ReduceLROnPlateau LR decay must persist when validation split is present."""
        import torch

        rng = np.random.default_rng(123)
        X = rng.normal(0.0, 1.0, size=(60, 10, 4)).astype(np.float32)
        y = np.ones((60, 1), dtype=np.float32) * 0.5

        pred = LSTMPredictor(sequence_length=10, input_size=4, hidden_size=8, epochs=12, lr=0.01)

        # Spy on optimizer LR across epochs via ReduceLROnPlateau
        lrs_seen = []
        orig_step = torch.optim.Adam.step

        def _spy_step(opt_self, *args, **kwargs):
            lrs_seen.append(opt_self.param_groups[0]["lr"])
            return orig_step(opt_self, *args, **kwargs)

        with patch.object(torch.optim.Adam, "step", _spy_step):
            pred.train_model(X, y, val_split=0.2)

        assert pred.is_trained
        # With val_split > 0, only ReduceLROnPlateau runs; LR must be monotonically non-increasing
        # (never jumped back up by CosineAnnealingLR).
        assert all(lrs_seen[i] >= lrs_seen[i + 1] - 1e-12 for i in range(len(lrs_seen) - 1))

    def test_lstm_prepare_sequences_dropna_target_and_latest_only_and_checkpoint_meta(self, tmp_path):
        dates = pd.bdate_range("2025-01-01", periods=45)
        df = _make_ohlcv(45, start="2025-01-01")
        df["symbol"] = "AAPL"
        df["date"] = dates
        df["ret_1d"] = df["Close"].pct_change().fillna(0.0)
        df["target_20d"] = np.concatenate([np.full(25, 0.05), np.full(20, np.nan)])

        X_drop, y_drop, idx_drop = LSTMPredictor.prepare_multivariate_sequences(
            df, "target_20d", seq_len=10, features=["ret_1d", "mfi_14"], dropna_target=True
        )
        # Only rows 9..24 (16 windows) have non-NaN target_20d
        assert len(X_drop) == 16
        assert X_drop.shape[2] == 2  # ret_1d + auto-computed mfi_14

        X_latest, _, _ = LSTMPredictor.prepare_multivariate_sequences(
            df, "target_20d", seq_len=10, features=["ret_1d", "mfi_14"], latest_only=True
        )
        assert X_latest.shape == (1, 10, 2)

        lstm = LSTMPredictor(sequence_length=10, input_size=2, hidden_size=8, epochs=2, output_size=1)
        lstm.train_model(X_drop, y_drop, feature_names=["ret_1d", "mfi_14"])
        ckpt = tmp_path / "lstm_meta.pt"
        lstm.save_model(str(ckpt))

        loaded = LSTMPredictor(sequence_length=10)
        loaded.load_model(str(ckpt))
        assert loaded.is_trained
        assert loaded.feature_names == ["ret_1d", "mfi_14"]
        assert loaded.input_size == 2
        assert loaded.output_size == 1

    def test_multi_horizon_sequence_forecaster_fit_save_load_and_summary_guard(self, tmp_path):
        rng = np.random.default_rng(42)
        n = 160
        d = 16
        X = rng.normal(0.0, 1.0, size=(n, d)).astype(np.float32)
        true_w = rng.normal(0.0, 0.25, size=(d,)).astype(np.float32)
        base_sig = X @ true_w
        targets = {
            5: base_sig + rng.normal(0.0, 0.05, n).astype(np.float32),
            20: 1.5 * base_sig + rng.normal(0.0, 0.08, n).astype(np.float32),
            60: 2.0 * base_sig + rng.normal(0.0, 0.12, n).astype(np.float32),
        }

        # Notice horizon 1 is intentionally omitted to verify summary_metrics KeyError guard!
        forecaster = MultiHorizonSequenceForecaster(
            d_model=d, hidden_dim=32, horizons=(5, 20, 60), use_torch=True, target_coverage=0.80
        )
        pre_out = forecaster.predict(X[-30:], mc_passes=1, apply_conformal=False)
        assert pre_out.summary_metrics["mean_1d_return"] == 0.0
        pre_loss = forecaster.compute_pinball_loss(
            {h: np.column_stack([pre_out.predictions[h]["p10"], pre_out.predictions[h]["p50"], pre_out.predictions[h]["p90"]]) for h in (5, 20, 60)},
            {h: targets[h][-30:] for h in (5, 20, 60)},
        )

        fit_metrics = forecaster.fit(X, targets, epochs=25, lr=5e-3, val_split=0.20)
        assert forecaster.is_trained
        assert fit_metrics["n_train"] > 0 and fit_metrics["n_val"] > 0

        post_out = forecaster.predict(X[-30:], mc_passes=3, apply_conformal=True)
        post_loss = forecaster.compute_pinball_loss(
            {h: np.column_stack([post_out.conformal_intervals[h]["p10"], post_out.conformal_intervals[h]["p50"], post_out.conformal_intervals[h]["p90"]]) for h in (5, 20, 60)},
            {h: targets[h][-30:] for h in (5, 20, 60)},
        )
        assert post_loss[20] < pre_loss[20]

        save_p = tmp_path / "mh_test.pt"
        forecaster.save_model(str(save_p))
        reloaded = MultiHorizonSequenceForecaster(d_model=d, hidden_dim=32, horizons=(5, 20, 60), use_torch=True)
        reloaded.load_model(str(save_p))
        assert reloaded.is_trained
        assert reloaded.calibrator.q_hat == forecaster.calibrator.q_hat

    def test_prediction_model_unified_8d_lstm_mh_wiring_and_zero_mismatch_warnings(self, tmp_path, caplog):
        """Full roundtrip train -> _predict_regression & predict_lstm with zero dimension mismatch warnings."""
        prices = {
            "AAPL": _make_ohlcv(260, seed=1, drift=0.001),
            "MSFT": _make_ohlcv(260, seed=2, drift=0.0007),
            "GOOG": _make_ohlcv(260, seed=3, drift=0.0005),
        }
        ind_df = _make_indicators(prices["AAPL"].index)
        model = OnDevicePredictionModel(model_dir=str(tmp_path))
        df_train = model.prepare_training_data(prices, indicator_df=ind_df)

        assert all(f in df_train.columns for f in ALPHA_FEATURES)
        assert all(f in df_train.columns for f in RANK_FEATURES)
        assert "mfi_14" in df_train.columns
        assert len(model.ALL_FEATURES) == 79

        model.train(df_train, market="sp500", save_after=True, n_jobs=1)

        # Verify unified 8D LSTM trained across horizons & non-degenerate weights
        assert 20 in model.lstm_models.get("sp500", {})
        assert model.lstm_models["sp500"][20].input_size == len(DEFAULT_LSTM_FEATURES) == 8
        assert model.lstm_models["sp500"][20].feature_names == list(DEFAULT_LSTM_FEATURES)
        w200 = model.ensemble_weights["regression"]["sp500"].get("200", {})
        if w200:
            assert w200.get("lstm", 0.0) <= 0.35 + 1e-6 or model.validation_metrics["regression"]["sp500"][200]["lstm"]["mse"] >= 0.05

        # Verify MultiHorizonSequenceForecaster saved & reloaded cleanly
        assert (tmp_path / "mh_forecaster_sp500.pt").exists()
        reloaded = OnDevicePredictionModel(model_dir=str(tmp_path))
        assert "sp500" in reloaded.sequence_forecasters
        assert reloaded.sequence_forecasters["sp500"].is_trained

        with caplog.at_level(logging.WARNING):
            res_df, surge_df = reloaded.predict_all(prices, indicator_df=ind_df)
            lstm_df = reloaded.predict_lstm(prices, horizons=(20, 60, 120), indicator_df=ind_df)

        mismatch_logs = [r.message for r in caplog.records if "LSTM feature dimension mismatch" in r.message]
        assert mismatch_logs == [], f"Unexpected dimension mismatch warnings: {mismatch_logs}"

        # Schema preserved on res_df while quantile attrs populated
        assert list(res_df.columns) == ["symbol", *reloaded.horizons]
        assert not reloaded.last_quantile_forecasts.empty
        assert "sequence_quantiles" in res_df.attrs and not res_df.attrs["sequence_quantiles"].empty

        # Multi-horizon predict_lstm outputs bounded [0.05, 0.95] + diagnostic cols
        assert set(lstm_df["symbol"]) == {"AAPL", "MSFT", "GOOG"}
        assert (lstm_df["lstm_score"] >= 0.05).all() and (lstm_df["lstm_score"] <= 0.95).all()
        assert {"lstm_20d", "lstm_60d", "lstm_120d"}.issubset(lstm_df.columns)

        # AlphaStrategyExecutor._eval_lstm passes horizons=(20, 60, 120) and indicator_df
        universe = pd.DataFrame({"symbol": ["AAPL", "MSFT", "GOOG"], "market": ["SP500"] * 3})
        ctx = PipelineStrategyContext(
            universe=universe,
            infer_data_dict=prices,
            indicator_infer=ind_df,
            model=reloaded,
            cfg=None,
            result_dir=str(tmp_path),
        )
        lstm_spec = [s for s in AlphaStrategyExecutor().specs if s.key == "lstm"][0]
        eval_out = lstm_spec.evaluator(ctx)
        assert {"lstm_20d", "lstm_60d", "lstm_120d"}.issubset(eval_out.columns)

    def test_causal_relative_ranks_no_future_leakage_and_legacy_66_scaler_compat(self, tmp_path):
        """Mutating dates >= t must not alter features < t; legacy 66-col scaler must not crash."""
        prices_a = {
            "AAPL": _make_ohlcv(160, start="2024-01-01", seed=10),
            "MSFT": _make_ohlcv(160, start="2024-01-01", seed=11),
            "GOOG": _make_ohlcv(160, start="2024-01-01", seed=12),
        }
        prices_b = {k: v.copy() for k, v in prices_a.items()}
        cutoff_idx = 120
        cutoff_dt = prices_a["AAPL"].index[cutoff_idx]
        # Corrupt all future bars >= cutoff_dt by 10x
        for sym in prices_b:
            prices_b[sym].loc[prices_b[sym].index >= cutoff_dt, ["Open", "High", "Low", "Close"]] *= 10.0

        m = OnDevicePredictionModel(model_dir=str(tmp_path))
        df_a = m.prepare_training_data(prices_a)
        df_b = m.prepare_training_data(prices_b)

        past_a = df_a[df_a["date"] < cutoff_dt].sort_values(["date", "symbol"]).reset_index(drop=True)
        past_b = df_b[df_b["date"] < cutoff_dt].sort_values(["date", "symbol"]).reset_index(drop=True)
        assert len(past_a) == len(past_b) > 0
        for col in [*ALPHA_FEATURES, *RANK_FEATURES, "mfi_14"]:
            np.testing.assert_allclose(past_a[col].values, past_b[col].values, atol=1e-6)

        # Legacy 66-feature scaler compatibility guard
        legacy_66 = [c for c in m.ALL_FEATURES if c not in ALPHA_FEATURES and c not in RANK_FEATURES]
        assert len(legacy_66) == 66
        legacy_scaler = fit_scaler(df_a[legacy_66], legacy_66, str(tmp_path), "sp500", 20)
        assert len(legacy_scaler.feature_names_in_) == 66

        # _safe_apply_scaler & predict_current must succeed with 66-feature scaler on 79-col frame
        scaled_df = m._safe_apply_scaler(df_a.iloc[:5], legacy_scaler)
        assert list(scaled_df.columns) == m.ALL_FEATURES
        preds_cur = m.predict_current(prices_a["AAPL"], market="sp500")
        assert set(preds_cur.keys()) == set(m.horizons)


# ─────────────────────────────────────────────────────────────────────────────
# M1 Iteration 2 Regression Tests (Challenger Findings 1-6 + Residual Guards)
# ─────────────────────────────────────────────────────────────────────────────


class TestM1Iteration2Remediation:
    def test_prepare_lagged_fundamentals_mixed_tz_seoul_no_shift_and_partial_nan(self):
        """Mixed UTC + Asia/Seoul + naive dates and partial-NaN date_available must not crash or shift -9h."""
        class _MixedStorage:
            def get_all_fundamentals(self, syms):
                return pd.DataFrame([
                    {
                        "symbol": "005930",
                        "date": pd.Timestamp("2025-09-30", tz="Asia/Seoul"),
                        "date_available": pd.Timestamp("2025-11-15", tz="Asia/Seoul"),
                        "revenue": 1e12,
                        "operating_income": 1e11,
                        "net_income": 8e10,
                        "book_value": 5e12,
                        "shares_outstanding": 1e8,
                    },
                    {
                        "symbol": "AAPL",
                        "date": pd.Timestamp("2025-09-30", tz="UTC"),
                        "date_available": "2025-11-10",
                        "revenue": 1e11,
                        "operating_income": 2e10,
                        "net_income": 1.5e10,
                        "book_value": 6e10,
                        "shares_outstanding": 1e9,
                    },
                    {
                        "symbol": "NVDA",
                        "date": "2025-09-30",
                        "date_available": np.nan,
                        "revenue": 5e10,
                        "operating_income": 2e10,
                        "net_income": 1.5e10,
                        "book_value": 3e10,
                        "shares_outstanding": 1e9,
                    },
                ])

        storage = _MixedStorage()
        # At 2025-11-14: Asia/Seoul midnight 2025-11-15 must NOT have shifted to 2025-11-14 15:00
        res_before_seoul = _prepare_lagged_fundamentals_df(storage, ["005930", "AAPL", "NVDA"], "2025-11-14")
        # NVDA (2025-09-30 + 40d = 2025-11-09) and AAPL (2025-11-10) are available; 005930 is blocked
        assert set(res_before_seoul["symbol"]) == {"AAPL", "NVDA"}

        # At 2025-11-15: all three are available and 005930 date_available stays 2025-11-15 00:00:00
        res_on_seoul = _prepare_lagged_fundamentals_df(storage, ["005930", "AAPL", "NVDA"], "2025-11-15")
        assert set(res_on_seoul["symbol"]) == {"005930", "AAPL", "NVDA"}
        seoul_avail = res_on_seoul.loc[res_on_seoul["symbol"] == "005930", "date_available"].iloc[0]
        assert pd.Timestamp(seoul_avail) == pd.Timestamp("2025-11-15 00:00:00")

    def test_direct_create_features_zero_revenue_sets_has_fundamental_zero(self, tmp_path):
        """Direct _create_features with revenue=0.0 must set has_fundamental=0.0."""
        model = OnDevicePredictionModel(model_dir=str(tmp_path))
        df_px = _make_ohlcv(90, start="2024-01-01")
        df_px["revenue"] = 0.0
        df_px["operating_income"] = 0.0
        df_px["net_income"] = 0.0
        df_px["dividend_per_share"] = 0.0
        df_px["shares_outstanding"] = 1_000_000.0
        df_px["floating_shares"] = 800_000.0

        feat_df = model._create_features(df_px)
        assert not feat_df.empty
        assert (feat_df["has_fundamental"] == 0.0).all()

    def test_predict_lead_lag_fallback_flag_and_upstream_pipeline_nan_hygiene(self, tmp_path):
        """fallback_on_error=False yields empty/sparse results; fallback_on_error=True preserves V6 1d fallback."""
        model = OnDevicePredictionModel(model_dir=str(tmp_path))
        model.lead_lag_matrix = {}
        model.lead_lag_models = {}
        prices = {
            "AAPL": _make_ohlcv(30, seed=1),
            "MSFT": _make_ohlcv(30, seed=2),
        }

        res_strict = model.predict_lead_lag(prices, fallback_on_error=False)
        assert res_strict.empty

        res_v6 = model.predict_lead_lag(prices)  # default fallback_on_error=True
        assert len(res_v6) == 2
        assert np.all(np.isfinite(res_v6["ll_score"].values))

        # Verify run_pipeline + pipeline stages removed synthetic VCP 50.0 loop, calls fallback_on_error=False,
        # and filters NaNs before lead_lag_predictions*.txt output
        rp_parts = [Path("src/run_pipeline.py").read_text(encoding="utf-8")]
        for _sub in ("ensemble_risk_stage.py", "core_predictions_writer.py"):
            _p = Path("src/pipeline") / _sub
            if _p.exists():
                rp_parts.append(_p.read_text(encoding="utf-8"))
        rp_src = "\n".join(rp_parts)
        assert "_vcp_seen" not in rp_src
        assert "fallback_on_error=False" in rp_src
        ll_block = re.search(r"# 10d\. Run lead-lag inference.*?# 10e\. Run Statistical Arbitrage", rp_src, re.S)
        assert ll_block is not None
        assert "0.50" not in ll_block.group(0)
        assert "_ll_valid_df" in rp_src

    def test_train_without_mfi14_col_resolves_8d_lstm_zero_mismatch_warnings(self, tmp_path, caplog):
        """train() with mfi_14 dropped from df_train must persist 8D feature_names matching input_size=8."""
        prices = {
            "AAPL": _make_ohlcv(260, seed=21, drift=0.001),
            "MSFT": _make_ohlcv(260, seed=22, drift=0.0008),
        }
        ind_df = _make_indicators(prices["AAPL"].index)
        model = OnDevicePredictionModel(model_dir=str(tmp_path))
        df_train = model.prepare_training_data(prices, indicator_df=ind_df)
        assert "mfi_14" in df_train.columns
        df_no_mfi = df_train.drop(columns=["mfi_14"])

        model.horizons = [20]
        model.train(df_no_mfi, market="sp500", save_after=False, n_jobs=1)

        lstm_m = model.lstm_models["sp500"][20]
        assert lstm_m.input_size == 8
        assert lstm_m.feature_names == list(DEFAULT_LSTM_FEATURES)
        assert len(lstm_m.feature_names) == 8

        with caplog.at_level(logging.WARNING):
            lstm_out = model.predict_lstm(prices, horizons=(20,), indicator_df=ind_df)
        mismatch_logs = [r.message for r in caplog.records if "LSTM feature dimension mismatch" in r.message]
        assert mismatch_logs == []
        assert not lstm_out.empty

    def test_wf_w_lstm_capped_at_035_when_n_lstm_va_ge_30(self, tmp_path):
        """w_lstm <= 0.35 cap must apply even when use_wf=True and n_lstm_va >= 30."""
        prices = {
            "AAPL": _make_ohlcv(340, seed=31, drift=0.001),
            "MSFT": _make_ohlcv(340, seed=32, drift=0.0007),
            "GOOG": _make_ohlcv(340, seed=33, drift=0.0005),
        }
        ind_df = _make_indicators(prices["AAPL"].index)
        model = OnDevicePredictionModel(model_dir=str(tmp_path))
        df_train = model.prepare_training_data(prices, indicator_df=ind_df)
        model.horizons = [20]

        from sklearn.metrics import mean_squared_error as _real_mse

        # Force LSTM validation MSE to 0.0 (floored to 0.05) while tree WF MSE >= 0.8
        def _biased_mse(y_true, y_pred, *args, **kwargs):
            val = float(_real_mse(y_true, y_pred, *args, **kwargs))
            # Detect single-holdout LSTM eval vs WF folds via array length or call order
            if getattr(_biased_mse, "in_lstm", False):
                return 0.0
            return max(val, 0.8)

        orig_lstm_predict = LSTMPredictor.predict

        def _spy_lstm_predict(self_lstm, X_in, *args, **kwargs):
            _biased_mse.in_lstm = True
            try:
                return orig_lstm_predict(self_lstm, X_in, *args, **kwargs)
            finally:
                _biased_mse.in_lstm = False

        # Ensure _biased_mse resets right after mse_lstm is computed
        def _wrap_mse(y_true, y_pred, *args, **kwargs):
            if getattr(_biased_mse, "last_was_lstm", False):
                _biased_mse.last_was_lstm = False
                return 0.0
            return max(float(_real_mse(y_true, y_pred, *args, **kwargs)), 0.8)

        def _mark_lstm_predict(self_lstm, X_in, *args, **kwargs):
            _biased_mse.last_was_lstm = True
            return orig_lstm_predict(self_lstm, X_in, *args, **kwargs)

        with patch("sklearn.metrics.mean_squared_error", side_effect=_wrap_mse), \
             patch("src.ai.prediction_model.mean_squared_error", side_effect=_wrap_mse, create=True), \
             patch.object(LSTMPredictor, "predict", _mark_lstm_predict):
            model.train(df_train, market="sp500", save_after=False, n_jobs=1)

        assert model.validation_metrics["regression"]["sp500"][20]["n_folds"] > 0
        w = model.ensemble_weights["regression"]["sp500"]["20"]
        assert w["lstm"] <= 0.35 + 1e-9
        assert sum(w.values()) == pytest.approx(1.0, abs=1e-6)

    def test_safe_apply_scaler_legacy_66_missing_column_no_warning_or_mutation(self, tmp_path, caplog):
        """_safe_apply_scaler must handle missing columns on legacy 66-col scalers without fit_transform mutation."""
        prices = {
            "AAPL": _make_ohlcv(120, start="2024-01-01", seed=41),
            "MSFT": _make_ohlcv(120, start="2024-01-01", seed=42),
        }
        m = OnDevicePredictionModel(model_dir=str(tmp_path))
        df_a = m.prepare_training_data(prices)
        legacy_66 = [c for c in m.ALL_FEATURES if c not in ALPHA_FEATURES and c not in RANK_FEATURES]
        assert len(legacy_66) == 66

        legacy_scaler = fit_scaler(df_a[legacy_66], legacy_66, str(tmp_path), "sp500", 20)
        mean_before = legacy_scaler.mean_.copy()

        df_missing_one = df_a.drop(columns=[legacy_66[0]]).copy()
        with caplog.at_level(logging.WARNING):
            scaled_df = m._safe_apply_scaler(df_missing_one, legacy_scaler)
            scaled_with_non_feat = m._safe_apply_scaler(df_missing_one, legacy_scaler, preserve_non_features=True)

        fail_logs = [r.message for r in caplog.records if "Failed to apply scaling" in r.message]
        assert fail_logs == []
        np.testing.assert_allclose(legacy_scaler.mean_, mean_before)
        assert list(scaled_df.columns) == m.ALL_FEATURES
        assert {"symbol", "date", "Close"}.issubset(scaled_with_non_feat.columns)
        assert all(c in scaled_with_non_feat.columns for c in m.ALL_FEATURES)

        # Also verify legacy scaler without feature_names_in_ attribute
        scaler_no_names = fit_scaler(df_a[legacy_66], legacy_66, str(tmp_path), "sp500", 20)
        delattr(scaler_no_names, "feature_names_in_")
        with caplog.at_level(logging.WARNING):
            scaled_no_names = m._safe_apply_scaler(df_missing_one, scaler_no_names)
        assert [r.message for r in caplog.records if "Failed to apply scaling" in r.message] == []
        assert list(scaled_no_names.columns) == m.ALL_FEATURES

    def test_train_constant_target_catboost_guard(self, tmp_path):
        """train() with constant target_20d must not crash CatBoostRegressor.fit."""
        prices = {
            "AAPL": _make_ohlcv(260, seed=51, drift=0.001),
            "MSFT": _make_ohlcv(260, seed=52, drift=0.0007),
        }
        ind_df = _make_indicators(prices["AAPL"].index)
        model = OnDevicePredictionModel(model_dir=str(tmp_path))
        df_train = model.prepare_training_data(prices, indicator_df=ind_df)
        df_train["target_20d"] = 0.05  # Degenerate constant target
        model.horizons = [20]

        model.train(df_train, market="sp500", save_after=False, n_jobs=1)
        assert 20 in model.validation_metrics["regression"]["sp500"]
        assert model.validation_metrics["regression"]["sp500"][20]["cat"]["mae"] is None

    def test_async_fetch_fundamentals_preserves_nan_eps_growth_1y(self):
        """async_fetch_fundamentals must preserve np.nan for eps_growth_1y when < 5 quarters exist and clip outliers."""
        import asyncio
        from src.data_layer.earnings_data import async_fetch_fundamentals

        # 3 quarterly periods -> pct_change(4) is all NaN (must NOT be filled with 0.0)
        payload = {
            "quoteSummary": {
                "result": [
                    {
                        "incomeStatementHistoryQuarterly": {
                            "incomeStatementHistory": [
                                {
                                    "endDate": {"fmt": "2025-09-30"},
                                    "totalRevenue": {"raw": 1e9},
                                    "operatingIncome": {"raw": 2e8},
                                    "netIncome": {"raw": 1.5e8},
                                    "basicEps": {"raw": 1.2},
                                },
                                {
                                    "endDate": {"fmt": "2025-06-30"},
                                    "totalRevenue": {"raw": 9e8},
                                    "operatingIncome": {"raw": 1.8e8},
                                    "netIncome": {"raw": 1.2e8},
                                    "basicEps": {"raw": 1.1},
                                },
                                {
                                    "endDate": {"fmt": "2025-03-31"},
                                    "totalRevenue": {"raw": 8e8},
                                    "operatingIncome": {"raw": 1.5e8},
                                    "netIncome": {"raw": 1.0e8},
                                    "basicEps": {"raw": 1.0},
                                },
                            ]
                        },
                        "balanceSheetHistoryQuarterly": {
                            "balanceSheetStatements": [
                                {"endDate": {"fmt": "2025-09-30"}, "totalStockholderEquity": {"raw": 5e9}},
                                {"endDate": {"fmt": "2025-06-30"}, "totalStockholderEquity": {"raw": 4.8e9}},
                                {"endDate": {"fmt": "2025-03-31"}, "totalStockholderEquity": {"raw": 4.6e9}},
                            ]
                        },
                        "defaultKeyStatistics": {"sharesOutstanding": {"raw": 1e8}},
                        "summaryDetail": {"dividendRate": {"raw": 1.0}},
                    }
                ]
            }
        }

        class _FakeResp:
            status = 200
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def json(self): return payload

        class _FakeSession:
            def get(self, *args, **kwargs):
                return _FakeResp()

        async def _run():
            return await async_fetch_fundamentals("AAPL", "SP500", session=_FakeSession())

        with patch("src.data_layer.earnings_data.get_global_rate_limiter") as mock_rl:
            mock_rl.return_value.async_wait = AsyncMock(return_value=None)
            df_out = asyncio.run(_run())

        assert df_out is not None and not df_out.empty
        assert df_out["eps_growth_1y"].isna().all()

        # Also verify >= 5 quarters clips extreme eps_growth_1y outliers to [-10.0, 10.0]
        payload_5q = {
            "quoteSummary": {
                "result": [
                    {
                        "incomeStatementHistoryQuarterly": {
                            "incomeStatementHistory": [
                                {"endDate": {"fmt": "2025-09-30"}, "totalRevenue": {"raw": 2e9}, "operatingIncome": {"raw": 5e8}, "netIncome": {"raw": 4e8}, "basicEps": {"raw": 50.0}},
                                {"endDate": {"fmt": "2025-06-30"}, "totalRevenue": {"raw": 1e9}, "operatingIncome": {"raw": 2e8}, "netIncome": {"raw": 1.5e8}, "basicEps": {"raw": 1.0}},
                                {"endDate": {"fmt": "2025-03-31"}, "totalRevenue": {"raw": 9e8}, "operatingIncome": {"raw": 1.8e8}, "netIncome": {"raw": 1.2e8}, "basicEps": {"raw": 1.0}},
                                {"endDate": {"fmt": "2024-12-31"}, "totalRevenue": {"raw": 8e8}, "operatingIncome": {"raw": 1.5e8}, "netIncome": {"raw": 1.0e8}, "basicEps": {"raw": 1.0}},
                                {"endDate": {"fmt": "2024-09-30"}, "totalRevenue": {"raw": 7e8}, "operatingIncome": {"raw": 1.0e8}, "netIncome": {"raw": 0.5e8}, "basicEps": {"raw": 0.5}},
                            ]
                        },
                        "balanceSheetHistoryQuarterly": {
                            "balanceSheetStatements": [
                                {"endDate": {"fmt": "2025-09-30"}, "totalStockholderEquity": {"raw": 5e9}},
                            ]
                        },
                        "defaultKeyStatistics": {"sharesOutstanding": {"raw": 1e8}},
                        "summaryDetail": {"dividendRate": {"raw": 1.0}},
                    }
                ]
            }
        }

        class _FakeResp5:
            status = 200
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def json(self): return payload_5q

        class _FakeSession5:
            def get(self, *args, **kwargs):
                return _FakeResp5()

        async def _run5():
            return await async_fetch_fundamentals("AAPL", session=_FakeSession5())

        with patch("src.data_layer.earnings_data.get_global_rate_limiter") as mock_rl:
            mock_rl.return_value.async_wait = AsyncMock(return_value=None)
            df_out5 = asyncio.run(_run5())

        assert df_out5 is not None and len(df_out5) == 5
        assert df_out5["eps_growth_1y"].iloc[:4].isna().all()
        assert df_out5["eps_growth_1y"].iloc[4] == pytest.approx(10.0)

