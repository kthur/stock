"""Tests for Strategy 38+ Production Integration and Invariant Preservation.

Validates:
1. Strategy 38 (CrossMarketMicroMomentumEngine) execution across KRX and US equities.
2. Strict score bounds [0.05, 0.95] and zero NaN guarantees.
3. Database schema creation, legacy table migration, and score persistence in MarketIndicatorStorage.
4. Factor suppression cluster mappings and regime-adaptive suppression penalties.
5. Invariant preservation: CANONICAL_37_STRATEGIES remains length 37 while extended mappings cover 38+.
6. Prediction reporter formatting for Strategy 38+ columns and fallbacks.
7. AlphaStrategyExecutor and EnsembleScoringEngine integration with 1.0000 weight normalization.
"""

import os
import sqlite3
import tempfile
import numpy as np
import pandas as pd
import pytest

from src.core.cross_market_micro_momentum import (
    CrossMarketMicroMomentumEngine,
    compute_cross_market_micro_momentum_scores,
    compute_ohlcv_ofi_proxy,
)
from src.data_layer.indicator_storage import MarketIndicatorStorage
from src.ai.factor_suppression import RegimeFactorSuppressionEngine
from src.ai.ensemble_weight_registry import CANONICAL_37_STRATEGIES
from src.backtest.historical_stock_universe_backtester import (
    CANONICAL_37_COLUMNS,
    CANONICAL_38_COLUMNS,
    CANONICAL_44_COLUMNS,
)
from src.pipeline.prediction_reporter import PredictionReporter
from src.pipeline.strategy_executor import AlphaStrategyExecutor
from src.ai.ensemble_scorer import EnsembleScoringEngine


def _generate_synthetic_bars(days: int = 30, seed: int = 42, drift: float = 0.002) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rets = rng.normal(drift, 0.015, days)
    prices = 100.0 * np.exp(np.cumsum(rets))
    highs = prices * (1.0 + np.abs(rng.normal(0, 0.005, days)))
    lows = prices * (1.0 - np.abs(rng.normal(0, 0.005, days)))
    opens = prices * (1.0 + rng.normal(0, 0.003, days))
    volumes = rng.integers(50_000, 1_000_000, days).astype(float)
    dates = pd.date_range("2026-01-01", periods=days, freq="B")
    return pd.DataFrame({
        "Open": opens,
        "High": highs,
        "Low": lows,
        "Close": prices,
        "Volume": volumes,
    }, index=dates)


class TestStrategy38CoreEngine:
    """Verifies Strategy 38 CrossMarketMicroMomentumEngine math and contracts."""

    def test_krx_and_us_scoring(self):
        engine = CrossMarketMicroMomentumEngine()
        prices_dict = {
            "005930": _generate_synthetic_bars(20, seed=10, drift=0.005),
            "000660": _generate_synthetic_bars(20, seed=11, drift=-0.005),
            "NVDA": _generate_synthetic_bars(20, seed=12, drift=0.01),
            "AAPL": _generate_synthetic_bars(20, seed=13, drift=0.001),
            "SPY": _generate_synthetic_bars(20, seed=14, drift=0.002),
        }
        indicators_df = pd.DataFrame({
            "date": pd.date_range("2026-01-01", periods=20, freq="B"),
            "SOX": [3000 + i * 10 for i in range(20)],
            "SP500": [5000 + i * 5 for i in range(20)],
            "VIX": [15.0] * 20,
        })
        res = engine.compute_scores(prices_dict=prices_dict, indicators_df=indicators_df)
        assert isinstance(res, pd.DataFrame)
        assert "symbol" in res.columns
        assert "cross_market_micro_mom_score" in res.columns
        assert len(res) == len(prices_dict)

        scores = res["cross_market_micro_mom_score"].values
        assert np.all(scores >= 0.05), f"Scores below 0.05: {scores[scores < 0.05]}"
        assert np.all(scores <= 0.95), f"Scores above 0.95: {scores[scores > 0.95]}"
        assert not np.isnan(scores).any(), "NaNs detected in scores"

    def test_score_bounds_and_flatline_fallback(self):
        engine = CrossMarketMicroMomentumEngine()
        # Flatline stock with zero volume
        flat_df = pd.DataFrame({
            "Open": [100.0] * 25,
            "High": [100.0] * 25,
            "Low": [100.0] * 25,
            "Close": [100.0] * 25,
            "Volume": [0.0] * 25,
        })
        prices_dict = {"FLAT_STOCK": flat_df}
        res = engine.compute_scores(prices_dict)
        score = res["cross_market_micro_mom_score"].iloc[0]
        assert 0.05 <= score <= 0.95
        assert np.isclose(score, 0.50, atol=0.05)

    def test_ohlcv_ofi_proxy_computation(self):
        proxy = compute_ohlcv_ofi_proxy(
            open_price=102.0,
            prev_close=100.0,
            volume=150000.0,
            volume_sma20=100000.0,
        )
        assert isinstance(proxy, float)
        assert not np.isnan(proxy)
        assert -10.0 <= proxy <= 10.0


class TestDatabaseSchemaAndPersistence:
    """Verifies MarketIndicatorStorage schema, migration, and persistence for Strategy 38+."""

    def test_schema_and_columns_exist(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            db_path = os.path.join(tmp_dir, "test_market_indicators.db")
            storage = MarketIndicatorStorage(db_path=db_path)

            expected_cols = [
                'cross_market_micro_mom_score',
                'stealth_accumulation_score',
                'vpin_toxicity_score',
                'macro_stress_spillover_score',
                'sue_sur_decay_score',
                'sentiment_divergence_score',
                'fcf_velocity_score',
            ]

            with storage._connect() as conn:
                info_ens = {r[1] for r in conn.execute("PRAGMA table_info(ensemble_predictions)").fetchall()}
                for col in expected_cols:
                    assert col in info_ens, f"Column {col} missing from ensemble_predictions"

                info_hist = {r[1] for r in conn.execute("PRAGMA table_info(ensemble_prediction_history)").fetchall()}
                for col in expected_cols:
                    assert col in info_hist, f"Column {col} missing from ensemble_prediction_history"
            storage.close()

    def test_save_and_retrieve_ensemble_predictions(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            db_path = os.path.join(tmp_dir, "test_market_indicators.db")
            storage = MarketIndicatorStorage(db_path=db_path)

            pred_data = {
                'symbol': ['005930', 'AAPL'],
                'ensemble_score': [0.75, 0.82],
                'ensemble_expected_return': [0.035, 0.042],
                'cross_market_micro_mom_score': [0.72, 0.80],
                'stealth_accumulation_score': [0.68, 0.74],
                'vpin_toxicity_score': [0.45, 0.38],
                'macro_stress_spillover_score': [0.55, 0.52],
                'sue_sur_decay_score': [0.65, 0.70],
                'sentiment_divergence_score': [0.60, 0.64],
                'fcf_velocity_score': [0.71, 0.77],
            }
            df = pd.DataFrame(pred_data)
            date_str = "2026-11-23"

            storage.save_ensemble_predictions(df, date_str)

            with storage._connect() as conn:
                cur = conn.cursor()
                rows = cur.execute(
                    "SELECT symbol, cross_market_micro_mom_score, stealth_accumulation_score, fcf_velocity_score "
                    "FROM ensemble_predictions WHERE date = ? ORDER BY symbol", (date_str,)
                ).fetchall()
                assert len(rows) == 2
                assert rows[0][0] == '005930'
                assert np.isclose(rows[0][1], 0.72)
                assert np.isclose(rows[0][2], 0.68)
                assert np.isclose(rows[0][3], 0.71)
                assert rows[1][0] == 'AAPL'
                assert np.isclose(rows[1][1], 0.80)

            # Test save_ensemble_history
            storage.save_ensemble_history("run_test_001", df, date_str)
            with storage._connect() as conn:
                cur = conn.cursor()
                hist_rows = cur.execute(
                    "SELECT symbol, cross_market_micro_mom_score, vpin_toxicity_score "
                    "FROM ensemble_prediction_history WHERE run_id = ?", ("run_test_001",)
                ).fetchall()
                assert len(hist_rows) == 2
                assert hist_rows[0][0] == '005930'
                assert np.isclose(hist_rows[0][1], 0.72)
                assert np.isclose(hist_rows[0][2], 0.45)
            storage.close()

    def test_legacy_schema_migration(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            db_path = os.path.join(tmp_dir, "legacy_indicators.db")
            # Create a mock legacy database lacking the new columns
            conn = sqlite3.connect(db_path)
            conn.execute('''
                CREATE TABLE ensemble_predictions (
                    date TEXT,
                    symbol TEXT,
                    ensemble_score REAL,
                    ensemble_expected_return REAL,
                    overnight_gap_score REAL,
                    PRIMARY KEY (date, symbol)
                )
            ''')
            conn.commit()
            conn.close()

            # Now instantiate MarketIndicatorStorage pointing to the legacy db
            storage = MarketIndicatorStorage(db_path=db_path)

            # Verify that migration automatically executed ALTER TABLE ADD COLUMN
            with storage._connect() as conn:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(ensemble_predictions)").fetchall()}
                for c in [
                    'cross_market_micro_mom_score', 'stealth_accumulation_score',
                    'vpin_toxicity_score', 'macro_stress_spillover_score',
                    'sue_sur_decay_score', 'sentiment_divergence_score',
                    'fcf_velocity_score'
                ]:
                    assert c in cols, f"Migrated table missing column {c}"
            storage.close()


class TestFactorSuppressionClustering:
    """Verifies CLUSTER_MAP registration and factor suppression behavior."""

    def test_cluster_map_contains_strategies38_plus(self):
        cluster_map = RegimeFactorSuppressionEngine.CLUSTER_MAP

        assert 'cross_market_micro_momentum' in cluster_map['MOMENTUM']
        assert 'sue_sur_decay' in cluster_map['MOMENTUM']
        assert 'fcf_velocity' in cluster_map['VALUATION']
        assert 'stealth_accumulation' in cluster_map['FLOW_MICRO']
        assert 'vpin_toxicity' in cluster_map['FLOW_MICRO']
        assert 'macro_stress_spillover' in cluster_map['FLOW_MICRO']
        assert 'sentiment_divergence' in cluster_map['FLOW_MICRO']

    def test_strategy_to_cluster_mapping(self):
        strat_to_cluster = RegimeFactorSuppressionEngine.STRATEGY_TO_CLUSTER

        assert strat_to_cluster.get('cross_market_micro_momentum') == 'MOMENTUM'
        assert strat_to_cluster.get('sue_sur_decay') == 'MOMENTUM'
        assert strat_to_cluster.get('fcf_velocity') == 'VALUATION'
        assert strat_to_cluster.get('stealth_accumulation') == 'FLOW_MICRO'
        assert strat_to_cluster.get('vpin_toxicity') == 'FLOW_MICRO'
        assert strat_to_cluster.get('macro_stress_spillover') == 'FLOW_MICRO'
        assert strat_to_cluster.get('sentiment_divergence') == 'FLOW_MICRO'

    def test_factor_suppression_penalty_execution(self):
        engine = RegimeFactorSuppressionEngine()
        base_weights = {
            'cross_market_micro_momentum': 0.03,
            'sue_sur_decay': 0.02,
            'fcf_velocity': 0.03,
            'stealth_accumulation': 0.02,
            'regression': 0.10,
        }
        corr = pd.DataFrame(
            np.eye(len(base_weights)),
            index=list(base_weights.keys()),
            columns=list(base_weights.keys())
        )
        suppressed = engine.suppress_weights(
            base_weights=base_weights,
            corr_matrix=corr,
            regime_label="BEAR",
        )
        assert isinstance(suppressed, dict)
        assert len(suppressed) == len(base_weights)
        assert np.isclose(sum(suppressed.values()), 1.0, atol=1e-5)


class TestInvariantsAndExtendedMappings:
    """Verifies that canonical 37 invariants remain untouched while 38+ are cleanly accessible."""

    def test_canonical_37_invariant_preserved(self):
        assert len(CANONICAL_37_STRATEGIES) == 37, (
            f"CANONICAL_37_STRATEGIES must strictly have length 37, got {len(CANONICAL_37_STRATEGIES)}"
        )
        assert len(CANONICAL_44_COLUMNS) == 44

    def test_extended_columns_contract(self):
        assert len(CANONICAL_44_COLUMNS) == 44
        expected_38_to_44 = [
            'cross_market_micro_mom_score',
            'stealth_accumulation_score',
            'vpin_toxicity_score',
            'macro_stress_spillover_score',
            'sue_sur_decay_score',
            'sentiment_divergence_score',
            'fcf_velocity_score',
        ]
        for col in expected_38_to_44:
            assert col in CANONICAL_44_COLUMNS
        assert CANONICAL_44_COLUMNS[37] == 'cross_market_micro_mom_score'

    def test_strategy_executor_spec_coverage(self):
        assert 'cross_market_micro_momentum' in AlphaStrategyExecutor.STRATEGY_SCORE_COLUMNS
        assert AlphaStrategyExecutor.STRATEGY_SCORE_COLUMNS['cross_market_micro_momentum'] == 'cross_market_micro_mom_score'
        for k in ['stealth_accumulation', 'vpin_toxicity', 'macro_stress_spillover', 'sue_sur_decay', 'sentiment_divergence', 'fcf_velocity']:
            assert k in AlphaStrategyExecutor.STRATEGY_SCORE_COLUMNS

    def test_ensemble_regime_weights_sum_to_one(self):
        for regime, weights in EnsembleScoringEngine.REGIME_2D_WEIGHTS.items():
            total = sum(weights.values())
            assert np.isclose(total, 1.0, atol=1e-5), f"Regime {regime} weights sum to {total} != 1.0"
            assert 'cross_market_micro_momentum' in weights


class TestPredictionReporterIntegration:
    """Verifies prediction reporter output formatting for Strategy 38+."""

    def test_save_ensemble_predictions_report_includes_strategy38_plus(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            reporter = PredictionReporter(result_dir=tmp_dir)

            df = pd.DataFrame({
                'symbol': ['005930', 'AAPL'],
                'name': ['삼성전자', 'Apple'],
                'market': ['KOSPI', 'SP500'],
                'ensemble_score': [0.85, 0.88],
                'net_expected_return': [0.045, 0.050],
                'cross_market_micro_mom_score': [0.75, 0.80],
                'stealth_accumulation_score': [0.70, 0.72],
                'vpin_toxicity_score': [0.40, 0.35],
                'macro_stress_spillover_score': [0.50, 0.48],
                'sue_sur_decay_score': [0.65, 0.68],
                'sentiment_divergence_score': [0.62, 0.66],
                'fcf_velocity_score': [0.72, 0.76],
            })

            reporter.save_ensemble_predictions_report(
                ensemble_df=df,
                output_filename="test_ensemble_report.txt",
                title="Institutional Ensemble Predictions Test",
                score_col="ensemble_score",
                exp_ret_col="net_expected_return",
            )

            report_path = os.path.join(tmp_dir, "test_ensemble_report.txt")
            assert os.path.exists(report_path)

            with open(report_path, "r", encoding="utf-8") as f:
                content = f.read()

            # Verify presence of strategy column headers
            assert "MicroMom" in content
            assert "Stealth" in content
            assert "VPIN" in content
            assert "Stress" in content
            assert "SUESUR" in content
            assert "SentDiv" in content
            assert "FCFVel" in content
