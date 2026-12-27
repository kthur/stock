"""v5 audit regression tests. Uses only synthetic unit inputs and local model directories."""
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from scripts.research_return_improvement import v4_audit_and_experiments as v4
from scripts.research_return_improvement.market_adaptation import local_adjustments, local_breadth
from scripts.research_return_improvement.strategy_observations import factor_valid_rates, measure_ic, summarize_ic
from scripts.research_return_improvement.v5_strategy_review import write_reports
from src.ai import prediction_model as pm


def test_missing_timestamps_are_unverified_not_zero():
    frame = v4.build_strategy_observations_audit({}, {})
    assert len(frame) == 44 and frame.timestamp_invariant_violations.isna().all()
    assert frame.timestamp_status.eq("UNVERIFIED").all()
    evidence = pd.DataFrame([
        ["surge", "2024-01-02T08:00:00+09:00", "2024-01-01T23:00:00Z", "2024-01-02T00:00:00Z"],
        ["surge", "2024-01-01", "2024-01-01T23:00:00Z", None],
        ["vcp_rule", "2024-01-02T01:00:00Z", "2024-01-02T00:00:00Z", "2024-01-02T01:00:00Z"],
        ["vcp_rule", "2024-01-02T00:00:00Z", "2024-01-02T01:00:00Z", "2024-01-02T01:00:00Z"],
        ["lstm", None, None, None],
    ], columns=["strategy_key", "available_at", "decision_at", "first_fill_at"])
    rows = v4.build_strategy_observations_audit({}, {}, evidence).set_index("strategy_key")
    assert rows.loc["surge", "timestamp_status"] == "PARTIAL"
    assert rows.loc["surge", "timestamp_checked"] == 1
    assert rows.loc["vcp_rule", "timestamp_invariant_violations"] == 2
    assert rows.loc["vcp_rule", "timestamp_status"] == "FAIL"
    assert pd.isna(rows.loc["lstm", "timestamp_invariant_violations"])


def test_risk_windows_start_after_signal_and_do_not_spill_into_2026():
    dates = pd.bdate_range(end="2025-12-31", periods=6).append(pd.bdate_range("2026-01-02", periods=80))
    base = SimpleNamespace(daily_returns=pd.Series(0.0, index=dates))
    alt = SimpleNamespace(daily_returns=base.daily_returns.copy())
    alt.daily_returns.iloc[[0, 5, 6]] = [1.0, 0.05, 0.9]
    event = {"date": str(dates[0].date()), "prev_eq": 0.3, "new_eq": 0.4, "regime": "CRISIS", "is_crisis": True}
    row = v4._compute_r1_event_audit(base, alt, [event]).iloc[0]
    assert row.a10_minus_a00_5d_pp == pytest.approx(5.0) and not row.target_reduced
    assert pd.isna(row.a10_minus_a00_20d_pp) and pd.isna(row.a10_minus_a00_60d_pp)


def test_36m_never_fills_missing_baseline():
    dates = pd.date_range("2006-01-01", periods=36, freq="MS")
    cand = pd.Series(0.0, index=dates)
    baseline = pd.Series(1.05 ** (1 / 12) - 1, index=dates)
    assert v4._worst_36m_excess_pp(cand, baseline) == (-5.0, "2008-12")
    with pytest.raises(ValueError):
        v4._worst_36m_excess_pp(cand, baseline.iloc[:-1])
    baseline.iloc[10] = np.nan
    with pytest.raises(ValueError):
        v4._worst_36m_excess_pp(cand, baseline)


def _panel(dates):
    symbols = list("ABCDE")
    return SimpleNamespace(
        symbols=symbols, market_map=dict.fromkeys(symbols, "KOSPI"), get_active_symbols=lambda dt: symbols,
        price_tensor={sym: pd.DataFrame({"close": np.arange(len(dates)) + 10.0 + i, "open": 100.0}, index=dates)
                      for i, sym in enumerate(symbols)},
    )


def test_local_breadth_uses_prior_local_observations_only_and_final_ledger_regime():
    dates = pd.bdate_range("2020-01-02", periods=260)
    panel = _panel(dates)
    for bars in panel.price_tensor.values():
        bars.loc[dates[[30, 220]], "close"] = np.nan
    day = dates[221]
    local = local_breadth(panel, [dates[200], day])
    thin, valid = list(local[local.market == "KOSPI"].itertuples())
    assert thin.local_trend == "UNKNOWN"
    assert valid.local_asof == str(dates[219].date()) and valid.local_breadth_200d == 1
    for bars in panel.price_tensor.values():
        bars.loc[day:, "close"] = 0.01
    pd.testing.assert_frame_equal(local_breadth(panel, [dates[200], day]), local)
    book = [{"signal_date": day, "fill_date": dates[222], "regime": "BEAR_HIGH_VOL", "is_crisis": False}]
    ref = SimpleNamespace(classify_2d_regime=lambda dt: ("BULL_LOW_VOL", False, {"vix": 18}))
    audit = v4.build_regime_decisions_audit(ref, panel, book)
    assert audit.global_local_conflict.sum() == 1 and audit.global_local_conflict.isna().sum() == 4
    assert audit.global_regime.eq("BEAR_HIGH_VOL").all()


def test_local_discounts_are_relative_and_do_not_target_unknown_markets():
    dates = pd.bdate_range("2020-01-02", periods=260)
    frame = local_breadth(_panel(dates), [dates[-1]])
    key = str(dates[-1].date()), "KOSPI"
    assert local_adjustments(frame, "trend") == {}
    rev = local_adjustments(frame, "both")
    assert set(rev) == {key} and rev[key]["stat_arb"] == 0.8 and "mq_factor" not in rev[key]
    frame.loc[frame.market == "KOSPI", "local_trend"] = "SIDEWAYS"
    assert local_adjustments(frame, "trend")[key]["mq_factor"] == 0.8
    frame["local_asof"] = frame.date
    with pytest.raises(ValueError):
        local_adjustments(frame, "both")


def test_measurement_uses_actual_score_mix_and_skips_missing_future_prices():
    dates = pd.bdate_range("2019-05-02", periods=300)
    panel = _panel(dates)
    day = dates[255]
    key = str(day.date())
    bt = SimpleNamespace(REGIME_HORIZON_WEIGHTS={"SIDEWAYS_LOW_VOL": {20: 1.0}})
    raw = pd.DataFrame({"symbol": list("ABCDE"), "reg_score": np.arange(5), "surge_score": 0.5})
    cache = {key + "_W20:1.0": raw}
    keys = [(key, "SIDEWAYS_LOW_VOL")]
    rates = factor_valid_rates(panel, bt, cache, keys)
    assert rates == {"regression": 1.0, "surge": 0.0}
    panel.price_tensor["A"].loc[dates[265], "close"] = np.nan
    signals = pd.DataFrame(keys, columns=["date", "regime"])
    frame = measure_ic(panel, bt, cache, signals, local_breadth(panel, [day]), dates)
    assert frame.horizon.to_list() == [5, 10, 20]
    assert frame.observed.to_list() == [5, 4, 5]
    assert pd.isna(frame.regression.iloc[1]) and frame.regression.iloc[0] == pytest.approx(1.0)
    assert frame.surge.isna().all()
    assert summarize_ic(frame).n.sum() == 2


def test_model_splits_purge_suspensions_and_short_panels():
    dates = pd.bdate_range("2020-01-01", periods=300)
    df = pd.DataFrame({"date": dates, "label_end_at_5d": dates.to_series().shift(-5).to_numpy()})
    splitter = pm.DateAwareTimeSeriesSplit(n_splits=5, gap=20)
    first_tr, first_va = list(splitter.split(df))[0]
    df.loc[first_tr[-1], "label_end_at_5d"] = dates[first_va[0]]
    ends = pm._label_ends(df, 5)
    train, valid = pm._model_splits(df, splitter, ends)[0]
    assert first_tr[-1] not in train and max(ends[train]) < dates[valid[0]]
    assert pm._model_splits(df.iloc[:6], splitter, None) == []
    assert pm._model_splits(df.drop(columns="date"), splitter, None) == []
    ends[5] = dates[100]
    ends[101] = dates[200]
    ends[90] = dates[240]
    blend, cal, _ = pm._surge_oof_masks(dates.to_numpy(), 5, ends)
    assert not blend[5] and not cal[101]
    lstm_train, _ = pm._lstm_validation_indices(dates.to_numpy(), 5, ends)
    assert 90 not in lstm_train


def test_reports_use_the_matched_stress_and_keep_inactive_strategies(tmp_path):
    keys = [r["strategy_key"] for r in v4.build_strategy_provenance_table()]
    grid = pd.DataFrame({"strategy": keys, "market": "KOSPI", "local_trend": "BULL", "horizon": 5})
    signals = pd.DataFrame({"active": ["surge,regression", "surge"]})
    daily = pd.DataFrame(index=pd.date_range("2006-01-01", periods=36, freq="MS"))
    cases = []
    for case, cagr in (("base", 5.0), ("delay", -2.0)):
        for name, value in (("R3", cagr), ("A00", 0.0)):
            daily[f"{case}_{name}"] = (1 + value / 100) ** (1 / 12) - 1
            cases.append({"case": case, "name": name, "cagr": value})
    write_reports(tmp_path, grid, signals, pd.DataFrame(cases), daily)
    table = pd.read_csv(tmp_path / "strategy_local_v5.csv")
    assert table.c_signal_dates.tolist()[:3] == [1, 2, 0]
    rows = pd.read_csv(tmp_path / "strategy_scenarios_v5.csv")
    assert rows.wins_vs_a00.tolist() == [3, 0, 0, 0]
    assert rows.worst36_vs_r3_pp.tolist() == [0, -5, 0, 2]
    assert rows.delta_vs_r3_pp.tolist() == [0, -5, 0, 2]


def test_targets_record_symbol_exit_sessions(tmp_path):
    model = pm.OnDevicePredictionModel(model_dir=str(tmp_path))
    model.horizons, model.surge_horizons = [5], [3, 5]
    dates = pd.bdate_range("2024-01-02", periods=16).delete([3, 4, 5])
    values = pd.DataFrame({"Open": 100.0, "Close": np.arange(len(dates)) + 100}, index=dates)
    data = model._create_targets(values)
    assert data.label_end_at_3d.iloc[0] == dates[3]
    assert data.label_end_at_5d.iloc[0] == dates[5]
    assert data.label_end_at_5d.tail(5).isna().all()
    assert not set(model.ALL_FEATURES) & {"label_end_at_3d", "label_end_at_5d"}


@pytest.mark.parametrize("ranking", [False, True])
def test_regression_does_not_optimize_on_validation_rows(tmp_path, monkeypatch, ranking):
    model = pm.OnDevicePredictionModel(model_dir=str(tmp_path))
    model.ALL_FEATURES = ["x"]
    model.horizons = [5]
    monkeypatch.setattr(model, "_load_market_params", lambda _: {})
    monkeypatch.setattr(model, "_prepare_lstm_data", lambda *a, **kw: (np.array([]), np.array([]), np.array([])))
    fits = []

    class Dummy:
        def __init__(self, **params):
            self.params = params

        def fit(self, x, y, **kwargs):
            fits.append((len(y), set(kwargs), set(self.params)))
            return self

        def predict(self, x):
            return np.zeros(len(x))

    for module, cls in [(pm.xgb, "XGBRegressor"), (pm.xgb, "XGBRanker"), (pm.lgb, "LGBMRegressor"),
                        (pm.lgb, "LGBMRanker"), (pm.cb, "CatBoostRegressor"), (pm.cb, "CatBoostRanker")]:
        monkeypatch.setattr(module, cls, Dummy)
    dates = pd.bdate_range("2020-01-02", periods=620)
    frame = pd.DataFrame({"x": np.arange(620), "target_5d": np.arange(620) % 3, "date": dates,
                          "label_end_at_5d": dates + pd.Timedelta(days=12)})
    model.train(frame, use_ranking_objective=ranking, n_jobs=1, save_after=False)
    metrics = model.validation_metrics["regression"]["sp500"][5]
    assert metrics["n_folds"] == 5 and metrics["xgb"]["mae"] > 0
    assert len(fits) == 18 and sum(n == 620 for n, _, _ in fits) == 3
    for _, kwargs, params in fits:
        assert not ({"callbacks", "eval_set", "eval_group"} & kwargs)
        assert "early_stopping_rounds" not in params
