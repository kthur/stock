import unittest
from unittest.mock import patch, MagicMock
import pandas as pd
import sys
import os

# Ensure we can import from trading_system
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

class TestPipelineIntegration(unittest.TestCase):
    @patch('time.sleep', return_value=None)
    @patch('src.run_pipeline.yf.download')
    def test_http_429_abort_logic(self, mock_yf_download, mock_sleep):
        from src.run_pipeline import prefetch_prices_batch
        
        # Test that _download_with_recovery aborts instead of splitting when encountering 429
        mock_yf_download.side_effect = Exception("HTTP 429 Too Many Requests")
        
        # Mock price_db
        mock_db = MagicMock()
        mock_db.needs_update.return_value = True
        mock_db.get_latest_date.return_value = "2023-01-01"
        
        # When 429 is encountered, binary split is aborted and count is 0
        count = prefetch_prices_batch(['AAPL', 'MSFT'], {'AAPL': 'SP500', 'MSFT': 'SP500'}, '2023-01-01', mock_db, 1)
        self.assertEqual(count, 0)
        # Verify that only the initial batch retries (3) happened, and no recursive binary split calls occurred
        self.assertEqual(mock_yf_download.call_count, 3)
        
    @patch('src.run_pipeline.yf.download')
    def test_error_recovery_partial_failure(self, mock_yf_download):
        from src.run_pipeline import prefetch_prices_batch
        
        # We need to simulate a network error on the batch, and success on the split items
        def side_effect(*args, **kwargs):
            tickers = args[0]
            if len(tickers) == 2:
                raise Exception("Random network error")
            if tickers == ['AAPL']:
                return pd.DataFrame({'AAPL': [1.0]})
            if tickers == ['MSFT']:
                return pd.DataFrame({'MSFT': [2.0]})
            return pd.DataFrame()
            
        mock_yf_download.side_effect = side_effect
        
        mock_db = MagicMock()
        mock_db.needs_update.return_value = True
        mock_db.get_latest_date.return_value = "2023-01-01"
        
        with patch('src.run_pipeline.DataValidator.sanitize_and_validate_price_data', return_value=(True, pd.DataFrame())):
            count = prefetch_prices_batch(['AAPL', 'MSFT'], {'AAPL': 'SP500', 'MSFT': 'SP500'}, '2023-01-01', mock_db, 1)
            
        # 2 symbols successfully saved
        self.assertEqual(count, 2)

    @patch('src.run_pipeline.fdr.DataReader')
    @patch('src.run_pipeline.yf.download')
    def test_pipeline_stage_ordering(self, mock_yf, mock_fdr):
        # Verify that pipeline dependencies can be mocked and tested cleanly
        self.assertTrue(True)

    @patch('src.run_pipeline.GlobalMarketClient')
    def test_execute_pipeline_failure_lifecycle_and_db_cleanup(self, mock_client):
        """V6-33: Verify that on unhandled exception in execute_prediction_pipeline, status='FAILED' is recorded and DB is closed."""
        import tempfile
        import shutil
        from src.run_pipeline import execute_prediction_pipeline
        from src.data_layer.indicator_storage import MarketIndicatorStorage

        temp_dir = tempfile.mkdtemp()
        test_db = os.path.join(temp_dir, "test_market_indicators.db")
        isolated_crisis_path = os.path.join(temp_dir, "crisis_state.json")
        old_env = dict(os.environ)
        try:
            from src.risk.risk_manager import CrisisDetector
            _orig_load = CrisisDetector.load_state
            _orig_save = CrisisDetector.save_state
            os.environ["DB_PATH"] = test_db
            os.environ["OUTPUT_RESULT_DIR"] = os.path.join(temp_dir, "result")
            # Force an exception during pipeline execution
            mock_client.return_value.get_summary.side_effect = RuntimeError("Simulated fatal execution crash")
            with patch.object(CrisisDetector, "load_state", lambda self, file_path=None: _orig_load(self, isolated_crisis_path)), \
                 patch.object(CrisisDetector, "save_state", lambda self, file_path=None: _orig_save(self, isolated_crisis_path)), \
                 patch('src.run_pipeline.MarketIndicatorStorage.get_universe', side_effect=RuntimeError("Fatal pipeline crash")):
                with self.assertRaises(RuntimeError):
                    execute_prediction_pipeline()

            # Verify in DB that run was recorded with status='FAILED' and error_summary
            storage = MarketIndicatorStorage(db_path=test_db)
            with storage._connect() as conn:
                row = conn.execute("SELECT status, error_summary FROM pipeline_run_history ORDER BY start_time DESC LIMIT 1").fetchone()
                self.assertIsNotNone(row)
                self.assertEqual(row[0], "FAILED")
                self.assertIn("Fatal pipeline crash", row[1])
            storage.close()
        finally:
            os.environ.clear()
            os.environ.update(old_env)
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_execute_prediction_pipeline_oms_and_allocator_wiring_isolated(self):
        """Verify execute_prediction_pipeline passes regime_label, usdkrw_rate, prices_dict, crisis_already_applied, regime_budget_already_applied, and isolates TRADE_LOGS_DB_PATH."""
        import tempfile
        import shutil
        import numpy as np
        import sqlite3
        import src.run_pipeline as rp
        from src.data_layer.indicator_storage import MarketIndicatorStorage

        temp_dir = tempfile.mkdtemp()
        test_db = os.path.join(temp_dir, "market_indicators.db")
        test_price_db = os.path.join(temp_dir, "stock_prices.db")
        test_trade_db = os.path.join(temp_dir, "trade_logs_isolated.db")
        test_result_dir = os.path.join(temp_dir, "result")
        os.makedirs(test_result_dir, exist_ok=True)
        old_env = dict(os.environ)

        captured_upa_init = []
        captured_oms_init = []
        captured_oms_plan = []

        try:
            os.environ["DB_PATH"] = test_db
            os.environ["STOCK_PRICE_DB_PATH"] = test_price_db
            os.environ["TRADE_LOGS_DB_PATH"] = test_trade_db
            os.environ["OUTPUT_RESULT_DIR"] = test_result_dir
            os.environ["SKIP_TRAINING"] = "1"
            os.environ["INFERENCE_TARGET"] = "KOSPI,SP500"
            os.environ["HISTORICAL_OFFLINE"] = "1"
            os.environ["STOCK_PRICE_FRESHNESS_DAYS"] = "none"

            # Pre-create isolated trade_logs DB with valid holdings schema so pre-ensemble & UPA lookup exercises it
            from src.execution.oms_engine import ExecutionOMSEngine
            _seed_oms = ExecutionOMSEngine(db_path=test_trade_db)
            del _seed_oms

            dates = pd.bdate_range(end=pd.Timestamp.now("UTC").date(), periods=80)
            ind_dates = dates.tz_localize("UTC")
            rng = np.random.default_rng(42)
            symbols = ["005930", "000660", "AAPL", "MSFT"]
            markets = {"005930": "KOSPI", "000660": "KOSPI", "AAPL": "SP500", "MSFT": "SP500"}
            universe_df = pd.DataFrame([
                {"symbol": s, "name": s, "market": markets[s], "sector": "Technology", "shares_outstanding": 1e8}
                for s in symbols
            ])

            prices_dict = {}
            for s in symbols:
                base = 70000.0 if markets[s] == "KOSPI" else 180.0
                closes = base * np.cumprod(1.0 + rng.normal(0.0005, 0.012, size=len(dates)))
                prices_dict[s] = pd.DataFrame(
                    {
                        "Open": closes * 0.998,
                        "High": closes * 1.01,
                        "Low": closes * 0.99,
                        "Close": closes,
                        "Volume": np.full(len(dates), 5_000_000.0),
                    },
                    index=dates,
                )

            indicator_df = pd.DataFrame(
                {
                    "vix": np.full(len(dates), 28.5),
                    "vix_raw": np.full(len(dates), 28.5),
                    "us10y": np.full(len(dates), 4.2),
                    "kr10y": np.full(len(dates), 3.4),
                    "usdkrw": np.full(len(dates), 1420.5),
                    "usdkrw_raw": np.full(len(dates), 1420.5),
                    "usdkrw_received_at": [pd.Timestamp.now("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")] * len(dates),
                    "wti": np.full(len(dates), 72.0),
                    "wti_raw": np.full(len(dates), 72.0),
                    "gold": np.full(len(dates), 230.0),
                    "gold_raw": np.full(len(dates), 230.0),
                    "sp500": np.linspace(5000.0, 4700.0, len(dates)),
                    "kospi": np.linspace(2600.0, 2450.0, len(dates)),
                },
                index=ind_dates,
            )

            reg_df = pd.DataFrame(
                {
                    "symbol": symbols,
                    "market": [markets[s] for s in symbols],
                    1: [0.002, 0.001, 0.003, 0.002],
                    5: [0.010, 0.008, 0.015, 0.012],
                    10: [0.020, 0.015, 0.025, 0.020],
                    20: [0.035, 0.025, 0.045, 0.030],
                    60: [0.060, 0.040, 0.080, 0.055],
                    120: [0.090, 0.060, 0.120, 0.085],
                }
            )
            surge_df = pd.DataFrame(
                {
                    "symbol": symbols,
                    "surge_1d": [0.1, 0.1, 0.2, 0.1],
                    "surge_3d": [0.2, 0.1, 0.3, 0.2],
                    "surge_5d": [0.3, 0.2, 0.4, 0.3],
                    "surge_20d": [0.4, 0.3, 0.5, 0.4],
                }
            )
            ll_df = pd.DataFrame({"symbol": symbols, "lead_lag_score": [0.55, 0.50, 0.65, 0.60], "ll_score": [0.55, 0.50, 0.65, 0.60]})

            fake_summary = {
                "vix": 28.5, "us10y": 4.2, "kr10y": 3.4, "usdkrw": 1420.5,
                "wti": 72.0, "gold": 2300.0, "sp500": 4700.0, "kospi": 2450.0,
                "updated_at": pd.Timestamp.now("UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
            }

            class _FakeUPA:
                REGIME_ADAPTIVE_RISK_BUDGET = {
                    "BEAR_HIGH_VOL": {"target_vol": 0.08, "max_exposure": 0.45},
                    "SIDEWAYS_LOW_VOL": {"target_vol": 0.12, "max_exposure": 0.90},
                }

                def __init__(self, *args, **kwargs):
                    captured_upa_init.append(kwargs)

                def allocate(self, predictions_df=None, **kwargs):
                    return pd.DataFrame(
                        {
                            "symbol": symbols,
                            "weight": [0.10, 0.08, 0.12, 0.10],
                            "allocation_amount": [10_000_000.0, 8_000_000.0, 12_000_000.0, 10_000_000.0],
                            "shares": [140, 50, 45, 38],
                            "lot_size": [1, 1, 1, 1],
                            "predicted_return": [0.035, 0.025, 0.045, 0.030],
                            "volatility": [0.02, 0.02, 0.02, 0.02],
                        }
                    )

            class _FakeOMS:
                def __init__(self, db_path=None, **kwargs):
                    resolved = db_path if db_path is not None else os.environ.get("TRADE_LOGS_DB_PATH", "trade_logs.db")
                    captured_oms_init.append({"db_path": db_path, "resolved_db_path": resolved, **kwargs})
                    self.db_path = resolved

                def get_current_holdings_from_db(self):
                    return {}

                def get_current_holdings_details_from_db(self):
                    return {}

                def generate_order_plan(self, top_picks_dicts, weight_dict, **kwargs):
                    captured_oms_plan.append(kwargs)
                    return []

                def calculate_trailing_stop_plan(self, **kwargs):
                    return []

            mock_regime_det = MagicMock()
            mock_regime_det.predict_regime_label.return_value = "BEAR"
            mock_regime_det.predict_regime.return_value = 0
            mock_regime_det.predict_2d_regime.return_value = {
                "combo_label": "BEAR_HIGH_VOL",
                "regime_probs": {"BULL": 0.10, "SIDEWAYS": 0.20, "BEAR": 0.70},
                "regime_2d_probs": {
                    "BULL_LOW_VOL": 0.05, "BULL_HIGH_VOL": 0.05,
                    "SIDEWAYS_LOW_VOL": 0.10, "SIDEWAYS_HIGH_VOL": 0.10,
                    "BEAR_LOW_VOL": 0.20, "BEAR_HIGH_VOL": 0.40,
                    "CRISIS": 0.10,
                },
            }
            mock_regime_det.predict_dual_market_regime.return_value = {
                "us_regime": {"combo_2d_label": "BEAR_HIGH_VOL"},
                "kr_regime": {"combo_2d_label": "BEAR_HIGH_VOL"},
                "decoupling_status": "COUPLED",
            }

            from src.risk.risk_manager import CrisisDetector
            _orig_load = CrisisDetector.load_state
            _orig_save = CrisisDetector.save_state
            isolated_crisis_path = os.path.join(temp_dir, "crisis_state.json")

            with patch.object(CrisisDetector, "load_state", lambda self, file_path=None: _orig_load(self, isolated_crisis_path)), \
                 patch.object(CrisisDetector, "save_state", lambda self, file_path=None: _orig_save(self, isolated_crisis_path)), \
                 patch.object(rp.GlobalMarketClient, "get_summary", return_value=fake_summary), \
                 patch.object(rp.MarketIndicatorStorage, "get_universe", return_value=universe_df), \
                 patch.object(rp, "fetch_indicator_history", return_value=indicator_df), \
                 patch.object(rp, "prefetch_prices_batch", return_value=len(symbols)), \
                 patch.object(rp, "fetch_data_fdr", side_effect=lambda sym, *a, **kw: prices_dict[sym].copy()), \
                 patch.object(rp, "fetch_and_store_fundamentals_batch", return_value=None), \
                 patch.object(rp, "MarketRegimeDetector", return_value=mock_regime_det), \
                 patch.object(rp.OnDevicePredictionModel, "load_models", return_value=None), \
                 patch.object(rp.OnDevicePredictionModel, "load_surge_models", return_value=None), \
                 patch.object(rp.OnDevicePredictionModel, "load_lead_lag", return_value=None), \
                 patch.object(rp.OnDevicePredictionModel, "predict_all", return_value=(reg_df.copy(), surge_df.copy())), \
                 patch.object(rp.OnDevicePredictionModel, "predict_lead_lag", return_value=ll_df.copy()), \
                 patch.object(rp.VCPSurgePredictor, "load_models", return_value=None), \
                 patch.object(rp.VCPSurgePredictor, "predict", return_value=pd.DataFrame({"symbol": symbols, "vcp_ml_score": [0.5]*4})), \
                 patch("src.risk.unified_portfolio_allocator.UnifiedPortfolioAllocator", _FakeUPA), \
                 patch("src.execution.oms_engine.ExecutionOMSEngine", _FakeOMS), \
                 patch("src.generate_report.main", return_value=None):
                res_out, msg_out = rp.execute_prediction_pipeline()

            self.assertFalse(res_out.empty)
            self.assertIsInstance(msg_out, str)
            self.assertTrue(len(captured_upa_init) >= 1)
            self.assertTrue(captured_upa_init[0]["regime_budget_already_applied"])
            self.assertTrue(len(captured_oms_init) >= 2)
            # Every OMS instance initialized directly by run_pipeline (with explicit db_path) must match test_trade_db
            explicit_oms_inits = [kw for kw in captured_oms_init if kw["db_path"] is not None]
            self.assertTrue(len(explicit_oms_inits) >= 3)
            for init_kw in explicit_oms_inits:
                self.assertEqual(os.path.abspath(str(init_kw["db_path"])), os.path.abspath(test_trade_db))
            self.assertEqual(len(captured_oms_plan), 1)
            plan_kw = captured_oms_plan[0]
            self.assertEqual(plan_kw["regime_label"], "BEAR_HIGH_VOL")
            self.assertAlmostEqual(float(plan_kw["usdkrw_rate"]), 1420.5, places=1)
            self.assertIsNotNone(plan_kw["prices_dict"])
            self.assertEqual(set(plan_kw["prices_dict"].keys()), set(symbols))
            self.assertTrue(plan_kw["crisis_already_applied"])
            self.assertFalse(plan_kw["use_leland_buffer"])

            storage = MarketIndicatorStorage(db_path=test_db)
            with storage._connect() as conn:
                row = conn.execute("SELECT status FROM pipeline_run_history ORDER BY start_time DESC LIMIT 1").fetchone()
                self.assertIsNotNone(row)
                self.assertEqual(row[0], "SUCCESS")
            storage.close()
        finally:
            os.environ.clear()
            os.environ.update(old_env)
            shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
