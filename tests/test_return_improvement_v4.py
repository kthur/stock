"""Regression checks for the post-v3 research review. Never contact a broker."""
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from scripts.research_return_improvement import run_v3
from scripts.research_return_improvement.config import ExperimentConfig
from scripts.research_return_improvement.strategy_regime import fit_annual_tilts, rank_ic, summarize
from scripts.research_return_improvement.unified_ledger import (
    _adaptive_fraction,
    _basket_return,
    _fill_pnl_and_marks,
    _pair_swaps,
)
from scripts.research_return_improvement.week6_replay import replay_saved_targets_60d


def test_sold_lots_realize_cash_and_never_reappear():
    before = np.array([1.0, 0.8, 0.0, 0.9, 0.0, 0.5, 0.0])
    after = np.array([0.0, 0.3, 0.4, 0.0, 0.3, -0.1, 0.0])
    gap = np.full(7, 0.10)
    intraday = np.full(7, 0.05)
    pnl, marks = _fill_pnl_and_marks(
        before, after, np.full(7, 0.155), gap, intraday,
        np.array([True, True, True, False, False, True, False]),
    )
    assert pnl == pytest.approx([0.10, 0.3 * 0.155 + 0.5 * 0.10, 0.02, 0.9 * 0.155, 0, 0.045, 0])
    assert marks == pytest.approx([0, 0.3 * 1.155, 0.4 * 1.05, 0, 0.3, -0.105, 0])
    assert np.all(marks[after == 0] == 0)


def test_basket_entry_uses_no_previous_close_gap_and_no_future_bar():
    returns = np.array([[0.7], [0.10], [0.03], [999.0]])
    assert _basket_return(returns, np.array([0.02]), 1, 2, 0) == pytest.approx(1.02 * 1.03 - 1)
    assert _basket_return(returns, np.zeros(1), 1, 2, 0) == pytest.approx(0.03)
    assert _adaptive_fraction([0.04, 0.05], 0.5) == 0
    assert _adaptive_fraction([0.04, 0.05, 0.06], 0.5) == 0.5
    assert _adaptive_fraction([-0.03, 0.02, 0.02], 0.5) == 0.25
    assert _adaptive_fraction([-0.01] * 24, 0.5) == 0
    assert _adaptive_fraction([-0.01] * 24 + [0.01] * 24, 0.5) == 0.5


def test_pair_swap_preserves_bucket_budget_and_held_limit():
    requested = {"tech": {"X": 0.03}, "finance": {"X": 0.02}, "energy": {"Y": 0.01}}
    targets = {"X": 0.05, "Y": 0.01}
    holdings = {"A": 0.012, "B": 0.02, "C": 0.10}
    previous = {"tech": {"A": 0.012}, "finance": {"B": 0.02}, "other": {"C": 0.10}}
    count = _pair_swaps(targets, requested, holdings, previous,
                        {"A": 0.8, "B": 0.9, "C": 0.99, "X": 0.4, "Y": 0.2}, {"B"}, 0.16, 0.0027)
    assert count == 1
    assert targets == pytest.approx({"A": 0.012, "X": 0.02, "Y": 0.01})
    assert requested["tech"] == {"A": 0.012}
    assert requested["finance"] == {"X": 0.02}
    assert "C" not in targets


def test_rank_ic_uses_pairwise_ranks_and_rejects_constant_signals():
    x = pd.DataFrame({"a": [3, 2, 1, np.nan, 4, 5], "b": [0] * 6, "c": [1, 2, 3, 4, np.nan, np.nan]})
    y = pd.Series([3, 2, 1, 2, 4, 5])
    ic = rank_ic(x, y)
    assert ic["a"] == pytest.approx(1)
    assert pd.isna(ic.b) and pd.isna(ic.c)


def test_annual_scales_exclude_future_proxy_crisis_and_thin_markets():
    calendar = pd.bdate_range("2014-01-01", "2022-01-31")
    dates = pd.bdate_range("2016-02-01", "2020-10-01", freq="20B")
    frame = pd.DataFrame({"signal_date": dates, "realized_date": dates + pd.Timedelta(days=14),
                          "market": "SP500", "regime": "BULL_LOW_VOL",
                          "mq_factor": 0.5, "vcp_rule": -0.5, "surge": 0.9})
    key = (2021, "SP500", "BULL_LOW_VOL")
    base = fit_annual_tilts(frame, calendar)[key]
    assert base == pytest.approx({"mq_factor": 1.2, "vcp_rule": 0.8})
    future = frame.assign(signal_date=pd.bdate_range("2020-12-15", periods=len(frame)),
                          realized_date=pd.Timestamp("2021-09-01"), mq_factor=-1.0)
    combined = pd.concat([frame, future, frame.assign(regime="CRISIS", market="NASDAQ"),
                          frame.head(23).assign(market="KOSDAQ")], ignore_index=True)
    weights = fit_annual_tilts(combined, calendar)
    assert weights[key] == base
    assert (2021, "NASDAQ", "CRISIS") not in weights
    assert (2021, "KOSDAQ", "BULL_LOW_VOL") not in weights
    with pytest.raises(ValueError):
        fit_annual_tilts(pd.concat([frame, frame]), calendar)


def test_equal_market_summary_counts_dates_not_symbols():
    df = pd.DataFrame({"signal_date": pd.to_datetime(["2023-01-01"] * 2 + ["2023-01-11"]),
                       "realized_date": pd.to_datetime(["2023-01-10"] * 2 + ["2023-01-20"]),
                       "market": ["A", "B", "A"], "regime": "BULL_LOW_VOL",
                       "observed": [5, 20, 5], "eligible": 20, "mq_factor": [1.0, -1.0, 1.0]})
    row = summarize(df).iloc[0]
    assert row.dates == 2 and row.mean_ic == pytest.approx(0.5)


def test_research_provenance_requires_a_factor_scan():
    from scripts.research_return_improvement.config import build_strategy_provenance_table

    assert all(r["stock_bt_called"] is None for r in build_strategy_provenance_table())
    rows = {r["strategy_key"]: r for r in build_strategy_provenance_table({"surge": 0.0})}
    assert rows["surge"]["stock_bt_called"] and rows["surge"]["live_model_called"] is None
    assert rows["vcp_rule"]["stock_bt_column_registered"] and not rows["vcp_rule"]["stock_bt_called"]


def test_comparison_matches_stress_and_only_removes_active_columns_after_warmup(tmp_path):
    from scripts.research_return_improvement.strategy_regime import compare_strategies

    dates = pd.bdate_range("2005-01-01", periods=12)
    panel = SimpleNamespace(get_close_matrix=lambda: pd.DataFrame({"S": 1.0}, index=dates), dates=dates)
    pipe = SimpleNamespace(get_synthetic_row_count=lambda: 0)
    calls = []
    schedule = {year: {"surge"} if year >= 2006 else set() for year in range(1996, 2027)}

    def resolver(*args, wf_schedule, **kwargs):
        assert not wf_schedule[2005]
        return SimpleNamespace(signal_keys=set(), nonzero_weight_counts={"mq_factor": 1, "surge": 0},
                               drops=wf_schedule[2006])

    def run(cfg, ma, p, bt, arr, vols, model):
        calls.append((cfg.total_friction_multiplier, cfg.extra_exec_lag_bars, model.drops if model else None))
        return SimpleNamespace(daily_returns=pd.Series(0.0, index=dates)), {"pnl_attribution_check_diff_krw": 0}

    stats = dict(cagr_252_pct_raw=0, sharpe_raw=0, mdd_pct_raw=0, ann_vol_pct_raw=0, friction_bps=0)
    study = SimpleNamespace(
        build_stock_panel_calendar_and_delisting_arrays=lambda *a, **kw: {"symbols": ["S"]},
        HistoricalStockUniverseBacktester=lambda **kw: SimpleNamespace(),
        build_causal_wf_pruning_schedule_purged20=lambda *a, **kw: {"wf_schedule": schedule},
        _LazyAlphaResolverV3=resolver, make_experiment_configs=run_v3.make_experiment_configs,
        _with_stress=run_v3._with_stress, _slice_cagr=run_v3._slice_cagr, DEFAULT_4Q_CRISIS_POLICY={},
        run_unified_experiment=run, evaluate_simulation=lambda *a, **kw: {"eval_2006_2025": stats, "crises_passed": 0},
    )
    (tmp_path / "annual_tilts.csv").write_text("year")
    compare_strategies(study, tmp_path, pipe, pipe, panel, dates, {}, None, ablate=True)
    assert [c[:2] for c in calls[:12]] == [(x, y) for x, y in [(1, 0), (1.5, 0), (1, 1), (1.5, 1)] for _ in range(3)]
    assert len(calls) == 14 and calls[-1][2] == {"mq_factor", "surge"}
    assert schedule[2006] == {"surge"}
    bad = tmp_path / "short.json"
    bad.write_text(json.dumps({"purge_20_trading_days_diag": {"2006": {"actual_purge_gap_trading_days": 19}}}))
    with pytest.raises(ValueError, match="Insufficient purge"):
        compare_strategies(study, tmp_path, pipe, pipe, panel, dates, {}, bad)


def test_audit_counts_only_unique_eval_signals_including_cache_hits():
    resolver = run_v3._LazyAlphaResolverV3(None, None, {})
    for date in ("2005-12-01", "2012-01-02", "2026-01-01"):
        key = (date, "BULL_LOW_VOL")
        resolver._alpha_cache[key] = {"X": 0.6}
        resolver.weight_audit[key] = {"mq_factor"}
        resolver.get(pd.Timestamp(date), key[1])
    assert resolver.nonzero_weight_counts["mq_factor"] == 0
    resolver.record_signals = True
    for key in list(resolver._alpha_cache) * 2:
        resolver.get(pd.Timestamp(key[0]), key[1])
    assert resolver.nonzero_weight_counts["mq_factor"] == 1
    assert resolver.nonzero_weight_counts["surge"] == 0


def test_empty_or_uninformative_probe_never_passes(monkeypatch):
    dates = pd.bdate_range("2024-01-01", periods=2)
    panel = SimpleNamespace(get_active_symbols=lambda _: ["A", "B"],
                            price_tensor={"A": pd.DataFrame({"close": [1.0, 2.0]}, index=dates)},
                            dates=dates, symbols=["A", "B"], adv_matrix=None, sector_map={},
                            market_map={}, fundamentals_panel={}, delisting_registry={}, fx_matrix=None,
                            currency_map={})
    monkeypatch.setattr(run_v3, "MultiStockPanel", SimpleNamespace)
    monkeypatch.setattr(run_v3, "compute_cross_sectional_factor_scores", lambda *a, **kw: pd.DataFrame(
        {"symbol": ["A", "B"], "reg_score": [np.nan, np.nan], "surge_score": [0.5, 0.5]}))
    probe = run_v3._run_lookahead_perturbation_probe(panel, dates[0])
    assert probe["surge"] == probe["regression"] == "NO_VARIATION"


@pytest.mark.parametrize("fallback", [None, "same", "halted"])
def test_failed_baseline_or_missing_fallback_cannot_resume_orders(tmp_path, fallback):
    dates = list(pd.bdate_range("2026-01-02", periods=8))
    keys = [d.strftime("%Y-%m-%d") for d in dates]
    targets = {keys[0]: {"X": 0.50}, keys[-1]: {"Y": 0.02}}
    restore = targets if fallback == "same" else ({keys[-1]: {"Y": 0.01}} if fallback else None)
    result = replay_saved_targets_60d(
        label="TEST", cfg=ExperimentConfig(candidate_id="TEST"), saved_targets_by_date=targets,
        dates_window=dates, price_lookup={k: {"X": 5000.0, "Y": 10000.0} for k in keys},
        fx_lookup={k: {"X": 1.0, "Y": 1.0} for k in keys},
        asset_meta={s: {"market": "KOSPI", "currency": "KRW"} for s in ("X", "Y")},
        db_path=tmp_path / "ops.db", adv_lookup={keys[0]: {}, keys[-1]: {"Y": 1e10}},
        fallback_targets_by_date=restore, fallback_halted_on=keys[4] if fallback == "halted" else None,
    )
    assert result["halt_date"] == keys[4]
    assert result["frozen_all_orders"] is True
    assert result["total_fills"] == 0
    assert result["waterfall_rows"][0]["reason"] == "MISSING_ADV"
    assert not result["daily_rows"][-1]["is_rebalance"]


def test_lstm_holdout_never_shrinks_embargo_or_splits_symbols_on_a_date():
    from src.ai.prediction_model import _lstm_validation_indices

    dates = np.tile(pd.bdate_range("2024-01-01", periods=30).to_numpy(), 3)
    train, valid = _lstm_validation_indices(dates, 5)
    assert len(train) == 19 * 3 and len(valid) == 6 * 3
    assert dates[train].max() == dates[18] and dates[valid].min() == dates[24]
    assert all(len(ix) == 0 for ix in _lstm_validation_indices(dates, 24))
    assert all(len(ix) == 0 for ix in _lstm_validation_indices(None, 5))


def test_surge_masks_purge_full_dates_and_quantiles_use_only_training():
    from src.ai.prediction_model import _surge_fold_labels, _surge_oof_masks

    dates = np.tile(np.arange(36), 2)
    weight, calibrate, tune = _surge_oof_masks(dates, 3)
    assert set(dates[weight]) == set(range(9))
    assert set(dates[calibrate]) == set(range(12, 21))
    assert set(dates[tune]) == set(range(24, 36))
    values = pd.Series(np.arange(20, dtype=float))
    train, valid = np.arange(10), np.arange(10, 20)
    initial, future = _surge_fold_labels(values, values, train, valid)
    values.iloc[valid] = -1000.0
    again, changed = _surge_fold_labels(values, values, train, valid)
    assert initial.equals(again) and initial.sum() == 1
    assert future.sum() == 10 and changed.sum() == 0


def test_surge_fit_keeps_validation_out_of_class_weights_and_early_stopping(tmp_path, monkeypatch):
    from src.ai import prediction_model as pm

    model = pm.OnDevicePredictionModel(model_dir=str(tmp_path))
    model.ALL_FEATURES = ["feature"]
    model.surge_horizons = [5]
    monkeypatch.setattr(model, "_load_market_params", lambda _: {"surge_xgb": {"scale_pos_weight": 20}})
    fits = []

    class Estimator:
        def __init__(self, **params):
            self.params = params

        def fit(self, x, y, **kwargs):
            assert "eval_set" not in kwargs and "early_stopping_rounds" not in self.params
            ratio = min(20.0, (len(y) - y.sum()) / y.sum())
            assert self.params["scale_pos_weight"] == pytest.approx(ratio)
            fits.append((len(x), ratio))
            return self

        def predict_proba(self, x):
            score = np.where(x.feature.to_numpy() % 3, 0.3, 0.7)
            return np.column_stack([1 - score, score])

    for module, name in [(pm.xgb, "XGBClassifier"), (pm.lgb, "LGBMClassifier"), (pm.cb, "CatBoostClassifier")]:
        monkeypatch.setattr(module, name, Estimator)
    idx = np.arange(620)
    frame = pd.DataFrame({"date": pd.bdate_range("2020-01-01", periods=len(idx)), "feature": idx,
                          "raw_surge_target_5d": ((idx % 4 == 0) & ((idx < 120) | (idx >= 220))).astype(int)})
    model.train_surge(frame, save_after=False)
    metrics = model.validation_metrics["surge"]["sp500"][5]
    assert len(fits) == 18 and fits[0][1] != fits[-1][1]
    assert metrics["n_folds"] == 5 and metrics["n_auc_folds"] == 4
    assert metrics["calibration_status"] == "OOF_DISJOINT_DATE_SPLIT"
    assert np.isfinite(metrics["oof_brier_score"])
    # Retraining without enough dates must not leave an obsolete calibration in use.
    assert "5" in model.ensemble_weights["calibration"]["sp500"]
    model.train_surge(frame.iloc[:100], save_after=False)
    assert "5" not in model.ensemble_weights["calibration"]["sp500"]


def test_sector_credit_rates_etfs_use_broad_etf_policy_and_equity_stays_5pct():
    from src.execution.oms_safety_gates import OMSSafetyGatekeeper

    for ac in ("SECTOR", "CREDIT", "RATES"):
        pol = OMSSafetyGatekeeper.resolve_asset_policy(asset_class=ac, is_safe_haven=False)
        assert pol["asset_bucket"] == "BROAD_ETF"
        assert pol["max_weight"] == pytest.approx(0.15)
    eq_pol = OMSSafetyGatekeeper.resolve_asset_policy(asset_class="EQUITY", is_safe_haven=False)
    assert eq_pol["asset_bucket"] == "EQUITY"
    assert eq_pol["max_weight"] == pytest.approx(0.05)


def test_regression_oof_mae_and_surge_diagnostic_brier_status_enforced():
    from pathlib import Path

    src = Path("src/ai/prediction_model.py").read_text(encoding="utf-8")
    assert "fold_mae_xgb.append" in src
    assert "model_xgb.predict(X_eval)" not in src
    assert "OOF_WALK_FORWARD" in src
    assert "DIAGNOSTIC_ON_THRESHOLD_TUNING_SPLIT" in src
    assert "label_end_at_column_present" in src

