"""Tests for ensemble prediction history + outcome backfill (P0-2 fix)."""

from pathlib import Path

import pandas as pd
import pytest

from src.data_layer.indicator_storage import MarketIndicatorStorage


def _make_storage(tmp_dir):
    return MarketIndicatorStorage(db_path=str(Path(tmp_dir) / "test_indicators.db"))


def test_save_and_get_ensemble_history(tmp_path):
    storage = _make_storage(str(tmp_path))
    df = pd.DataFrame([
        {"symbol": "AAA", "ensemble_score": 0.9, "ensemble_expected_return": 18.0,
         "reg_score": 0.8, "surge_score": 0.7, "ll_score": 0.6,
         "vcp_rule_score": 0.5, "vcp_ml_score": 0.5, "lstm_score": 0.4,
         "stat_arb_score": 0.4, "sector_score": 0.4, "rim_score": 0.4,
         "event_score": 0.4, "mq_score": 0.4, "iv_skew_score": 0.4,
         "order_flow_score": 0.4, "reversal_score": 0.4, "arm_score": 0.4,
         "card_score": 0.4, "latr_score": 0.4, "inst_foreign_sector_score": 0.4},
        {"symbol": "BBB", "ensemble_score": 0.5, "ensemble_expected_return": 10.0,
         "reg_score": 0.3, "surge_score": 0.2, "ll_score": 0.1,
         "vcp_rule_score": 0.1, "vcp_ml_score": 0.1, "lstm_score": 0.1,
         "stat_arb_score": 0.1, "sector_score": 0.1, "rim_score": 0.1,
         "event_score": 0.1, "mq_score": 0.1, "iv_skew_score": 0.1,
         "order_flow_score": 0.1, "reversal_score": 0.1, "arm_score": 0.1,
         "card_score": 0.1, "latr_score": 0.1, "inst_foreign_sector_score": 0.1},
    ])
    storage.save_ensemble_predictions(df, "2026-07-01")

    hist = storage.get_ensemble_predictions_history(days=365)
    assert hist is not None and len(hist) == 2
    assert "vcp_rule_score" in hist.columns
    assert "arm_score" in hist.columns
    assert "inst_foreign_sector_score" in hist.columns
    assert "outcome_return" in hist.columns
    assert hist[hist["symbol"] == "AAA"]["ensemble_score"].iloc[0] == pytest.approx(0.9)


def test_update_ensemble_outcomes(tmp_path):
    storage = _make_storage(str(tmp_path))
    df = pd.DataFrame([
        {"symbol": "005930", "ensemble_score": 0.9, "ensemble_expected_return": 18.0,
         "reg_score": 0.8, "surge_score": 0.7, "ll_score": 0.6,
         "vcp_rule_score": 0.5, "vcp_ml_score": 0.5, "lstm_score": 0.4,
         "stat_arb_score": 0.4, "sector_score": 0.4, "rim_score": 0.4,
         "event_score": 0.4, "mq_score": 0.4, "iv_skew_score": 0.4,
         "order_flow_score": 0.4, "reversal_score": 0.4, "arm_score": 0.4,
         "card_score": 0.4, "latr_score": 0.4, "inst_foreign_sector_score": 0.4},
    ])
    storage.save_ensemble_predictions(df, "2026-06-01")

    # 25 business days of Close-only prices starting on pred_dt (2026-06-01):
    # Causal fallback entry is t+1 Close (idx[1] = 101.0); 20d exit is post_closes[20] = 121.0
    idx = pd.bdate_range("2026-06-01", periods=25)
    closes = pd.Series([100.0 + i for i in range(len(idx))], index=idx, name="Close")
    px = pd.DataFrame({"Close": closes.values}, index=idx)
    px.index.name = "date"

    def fake_get_prices(symbol, start_date=None, end_date=None):
        return px

    updated = storage.update_ensemble_outcomes(prices_getter=fake_get_prices, horizon=20, days=365)
    assert updated in (1, 2)

    hist = storage.get_ensemble_predictions_history(days=365)
    row = hist[hist["symbol"] == "005930"].iloc[0]

    # Causal t+1 Close entry 101.0, 20d exit 121.0 -> (121/101 - 1)
    assert row["outcome_return"] == pytest.approx(121.0 / 101.0 - 1.0)
    assert row["outcome_label"] == 1

    # Second call should be a no-op (already filled for 1d/5d/20d, 60d/120d not yet available)
    updated2 = storage.update_ensemble_outcomes(prices_getter=fake_get_prices, horizon=20, days=365)
    assert updated2 == 0


def test_update_ensemble_outcomes_causal_open_entry_and_60d_120d_backfill(tmp_path):
    storage = _make_storage(str(tmp_path))
    df = pd.DataFrame([
        {"symbol": "AAPL", "ensemble_score": 0.88, "ensemble_expected_return": 12.0,
         "reg_score": 0.8, "surge_score": 0.7, "ll_score": 0.6},
    ])
    storage.save_ensemble_predictions(df, "2026-01-02")

    # Start with 25 days post-prediction (enough for 1d, 5d, 20d, NOT 60d/120d)
    idx_all = pd.bdate_range("2026-01-02", periods=130)
    opens = pd.Series([200.0 + i * 0.5 for i in range(len(idx_all))], index=idx_all)
    closes = pd.Series([201.0 + i * 0.5 for i in range(len(idx_all))], index=idx_all)
    px_full = pd.DataFrame({"Open": opens.values, "Close": closes.values}, index=idx_all)
    px_full.index.name = "date"

    px_short = px_full.iloc[:26]
    updated_short = storage.update_ensemble_outcomes(
        prices_getter=lambda s, start_date=None: px_short, horizon=20, days=500
    )
    assert updated_short >= 1

    with storage._connect() as conn:
        r_short = conn.execute(
            "SELECT outcome_return, actual_return_1d, actual_return_20d, actual_return_60d, actual_return_120d "
            "FROM ensemble_prediction_history WHERE symbol = 'AAPL'"
        ).fetchone()
    # Entry is t+1 Open = opens[1] = 200.5; h=1 exit is Close[t+1] = closes[1] = 201.5; h=20 exit is Close[t+20] = closes[20] = 211.0
    assert r_short[1] == pytest.approx(201.5 / 200.5 - 1.0)
    assert r_short[2] == pytest.approx(211.0 / 200.5 - 1.0)
    assert r_short[0] == pytest.approx(211.0 / 200.5 - 1.0)
    assert r_short[3] is None
    assert r_short[4] is None

    # Idempotent when prices haven't grown
    assert storage.update_ensemble_outcomes(
        prices_getter=lambda s, start_date=None: px_short, horizon=20, days=500
    ) == 0

    # Once 130 bars exist, 60d and 120d are backfilled without altering 1d/20d
    updated_long = storage.update_ensemble_outcomes(
        prices_getter=lambda s, start_date=None: px_full, horizon=20, days=500
    )
    assert updated_long == 1
    with storage._connect() as conn:
        r_long = conn.execute(
            "SELECT actual_return_1d, actual_return_20d, actual_return_60d, actual_return_120d "
            "FROM ensemble_prediction_history WHERE symbol = 'AAPL'"
        ).fetchone()
    assert r_long[0] == pytest.approx(201.5 / 200.5 - 1.0)
    assert r_long[1] == pytest.approx(211.0 / 200.5 - 1.0)
    assert r_long[2] == pytest.approx(closes.iloc[60] / 200.5 - 1.0)
    assert r_long[3] == pytest.approx(closes.iloc[120] / 200.5 - 1.0)

    summary = storage.get_outcome_performance_summary(days=500)
    assert summary["evaluated_60d"] == 1
    assert summary["evaluated_120d"] == 1
    assert summary["hit_rate_120d"] == 100.0

    # No future price bars -> must NOT fall back to <= pred_dt
    storage.save_ensemble_predictions(
        pd.DataFrame([{"symbol": "MSFT", "ensemble_score": 0.7}]),
        "2026-08-01",
    )
    px_prior = px_full.loc[px_full.index <= pd.Timestamp("2026-08-01")]
    assert storage.update_ensemble_outcomes(
        prices_getter=lambda s, start_date=None: px_prior, horizon=20, days=500
    ) == 0


def test_update_ensemble_outcomes_filters_by_date_with_shared_run_id(tmp_path):
    """When two rows share (run_id, symbol) across different dates, AND date = ? scopes updates per date."""
    storage = _make_storage(str(tmp_path))
    # Recreate ensemble_prediction_history without PK restriction to simulate legacy/unconstrained table
    with storage._connect() as conn:
        conn.execute("DROP TABLE ensemble_prediction_history")
        conn.execute("""
            CREATE TABLE ensemble_prediction_history (
                run_id TEXT NOT NULL,
                date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                ensemble_score REAL,
                ensemble_expected_return REAL,
                outcome_return REAL,
                actual_return_1d REAL,
                hit_1d INTEGER,
                actual_return_5d REAL,
                hit_5d INTEGER,
                actual_return_20d REAL,
                hit_20d INTEGER,
                actual_return_60d REAL,
                hit_60d INTEGER,
                actual_return_120d REAL,
                hit_120d INTEGER
            )
        """)
        conn.execute(
            "INSERT INTO ensemble_prediction_history (run_id, date, symbol, ensemble_score) VALUES (?, ?, ?, ?)",
            ("shared_run", "2026-06-01", "AAPL", 0.8),
        )
        conn.execute(
            "INSERT INTO ensemble_prediction_history (run_id, date, symbol, ensemble_score) VALUES (?, ?, ?, ?)",
            ("shared_run", "2026-06-15", "AAPL", 0.8),
        )
        conn.commit()

    idx = pd.bdate_range("2026-06-01", periods=40)
    # idx[0]=2026-06-01 (rising through idx[10]=2026-06-15), falling from idx[11] onward.
    # Open = prior Close so causal t+1 Open entry has distinct positive (06-01) vs negative (06-15) returns.
    closes = pd.Series(
        [100.0 * (1.03 ** i) if i <= 10 else 100.0 * (1.03 ** 10) * (0.98 ** (i - 10)) for i in range(len(idx))],
        index=idx,
    )
    opens = closes.shift(1).bfill()
    px = pd.DataFrame({"Open": opens.values, "Close": closes.values}, index=idx)
    px.index.name = "date"

    updated = storage.update_ensemble_outcomes(
        prices_getter=lambda s, start_date=None: px, horizon=20, days=500
    )
    assert updated == 2

    with storage._connect() as conn:
        rows = conn.execute(
            "SELECT date, actual_return_1d, actual_return_20d FROM ensemble_prediction_history "
            "WHERE run_id = 'shared_run' AND symbol = 'AAPL' ORDER BY date"
        ).fetchall()
    assert len(rows) == 2
    assert rows[0][1] > 0.0 and rows[0][2] > 0.0  # 2026-06-01 entry had rising prices
    assert rows[1][1] < 0.0 and rows[1][2] < 0.0  # 2026-06-15 entry had falling prices

