"""Unit tests for PR #1 (fixed TP removal + -25% trailing / -8.5% SL) and PR #2 (ranking objective fixes)."""

from __future__ import annotations

from src.ai import prediction_model as pm
from src.config import TradingConfig
from src.realtime.intraday_monitor import IntradayMonitor, WatchItem
from src.realtime.state_store import RealtimeStateStore
from src.risk.risk_manager import RiskManager

cb = pm.cb
lgb = pm.lgb
xgb = pm.xgb


def test_trading_config_exit_defaults_and_env_overrides(monkeypatch):
    monkeypatch.delenv("REALTIME_STOP_LOSS_PCT", raising=False)
    monkeypatch.delenv("REALTIME_TAKE_PROFIT_PCT", raising=False)
    monkeypatch.delenv("REALTIME_TRAILING_STOP_PCT", raising=False)
    cfg = TradingConfig()
    assert cfg.realtime_stop_loss_pct == -0.085
    assert cfg.realtime_take_profit_pct is None
    assert cfg.realtime_trailing_stop_pct == -0.25

    monkeypatch.setenv("REALTIME_TAKE_PROFIT_PCT", "0.20")
    monkeypatch.setenv("REALTIME_TRAILING_STOP_PCT", "none")
    cfg2 = TradingConfig()
    assert cfg2.realtime_take_profit_pct == 0.20
    assert cfg2.realtime_trailing_stop_pct is None

    monkeypatch.setenv("REALTIME_TAKE_PROFIT_PCT", "off")
    cfg3 = TradingConfig()
    assert cfg3.realtime_take_profit_pct is None


def test_risk_manager_no_fixed_tp_and_ratio_trailing_stop():
    rm = RiskManager(portfolio_value=1_000_000)
    assert rm.default_stop_loss_pct == 0.085
    assert rm.default_take_profit_pct is None
    assert rm.default_trailing_stop_pct == 0.25

    # Fixed +15% TP is disabled by default
    assert rm.check_take_profit("AAPL", current_price=115.0, entry_price=100.0) is False
    assert rm.check_take_profit("AAPL", current_price=150.0, entry_price=100.0) is False

    # Explicit TP still works when opted in
    rm_tp = RiskManager(portfolio_value=1_000_000, default_take_profit_pct=0.15)
    assert rm_tp.check_take_profit("AAPL", current_price=114.9, entry_price=100.0) is False
    assert rm_tp.check_take_profit("AAPL", current_price=115.0, entry_price=100.0) is True

    # -25% peak-to-trough trailing stop
    assert rm.check_ratio_trailing_stop("AAPL", current_price=120.0, highest_price=150.0) is False  # -20%
    assert rm.check_ratio_trailing_stop("AAPL", current_price=112.5, highest_price=150.0) is True   # -25%
    assert rm.check_ratio_trailing_stop("AAPL", current_price=100.0, highest_price=150.0) is True   # -33%


def test_intraday_monitor_disabled_tp_and_trailing_stop(tmp_path):
    store = RealtimeStateStore(db_path=str(tmp_path / "rt.db"))
    monitor = IntradayMonitor(
        stop_loss_pct=-0.085,
        take_profit_pct=None,
        trailing_stop_pct=-0.25,
        state_store=store,
    )
    item = WatchItem(symbol="NVDA", market="NASDAQ", entry_price=100.0, position_qty=10)

    # Surge +40% does not trigger fixed TP
    assert monitor.evaluate_symbol(item, 140.0, "2026-12-28") == []
    # Pullback -20% from peak (140 -> 112) does not trigger -25% trailing stop
    assert monitor.evaluate_symbol(item, 112.0, "2026-12-28") == []
    # Pullback -26% from peak (140 -> 103.6) triggers STOP_LOSS (TRAILING_STOP)
    actions = monitor.evaluate_symbol(item, 103.6, "2026-12-28")
    assert len(actions) == 1
    assert actions[0].action_type == "STOP_LOSS"
    assert "트레일링" in actions[0].reason

    # Explicit WatchItem override still fires TAKE_PROFIT
    override_item = WatchItem(
        symbol="MSFT", market="SP500", entry_price=100.0, position_qty=10, take_profit_pct=0.10
    )
    tp_actions = monitor.evaluate_symbol(override_item, 111.0, "2026-12-28")
    assert any(a.action_type == "TAKE_PROFIT" for a in tp_actions)


def test_real_rankers_fit_without_fallback_and_csz_helpers(tmp_path, monkeypatch):
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(7)
    n_dates, n_syms = 20, 12
    dates = np.repeat(pd.bdate_range("2022-01-03", periods=n_dates), n_syms)
    f1 = rng.normal(size=len(dates))
    f2 = rng.normal(size=len(dates))
    y = 0.4 * f1 - 0.2 * f2 + 0.1 * rng.normal(size=len(dates))
    df = pd.DataFrame(
        {
            "date": dates,
            "f1": f1,
            "f2": f2,
            "target_5d": y,
            "label_end_at_5d": dates + pd.Timedelta(days=10),
        }
    )

    model = pm.OnDevicePredictionModel(model_dir=str(tmp_path))
    model.ALL_FEATURES = ["f1", "f2"]
    model.horizons = [5]
    monkeypatch.setattr(model, "_load_market_params", lambda _: {})
    monkeypatch.setattr(model, "_prepare_lstm_data", lambda *a, **kw: (np.array([]), np.array([]), np.array([])))
    model._xgb_kwargs = {"n_estimators": 8, "max_depth": 3, "learning_rate": 0.1, "random_state": 42}
    model._lgb_kwargs = {"n_estimators": 8, "num_leaves": 7, "learning_rate": 0.1, "random_state": 42, "verbosity": -1}
    model._cat_kwargs = {"iterations": 8, "depth": 3, "learning_rate": 0.1, "random_seed": 42, "verbose": False}

    # 1) Default stays regression
    model.train(df, market="sp500", use_ranking_objective=False, n_jobs=1, save_after=False)
    assert isinstance(model.models["sp500"][5], xgb.XGBRegressor)
    assert isinstance(model.lgb_models["sp500"][5], lgb.LGBMRegressor)
    assert isinstance(model.cat_models["sp500"][5], cb.CatBoostRegressor)
    assert model._is_ranker_model(model.models["sp500"][5]) is False

    # 2) Opt-in ranking trains real XGBRanker + LGBMRanker (int grades) + CatBoostRanker (YetiRank)
    model.train(
        df,
        market="sp500",
        use_ranking_objective=True,
        ranking_xgb_objective="rank:pairwise",
        ranking_use_catboost_ranker=True,
        ranking_catboost_loss="YetiRank",
        n_jobs=1,
        save_after=False,
    )
    assert isinstance(model.models["sp500"][5], xgb.XGBRanker)
    assert isinstance(model.lgb_models["sp500"][5], lgb.LGBMRanker)
    assert isinstance(model.cat_models["sp500"][5], cb.CatBoostRanker)
    assert model._is_ranker_model(model.models["sp500"][5]) is True
    assert model._is_ranker_model(model.lgb_models["sp500"][5]) is True
    assert model._is_ranker_model(model.cat_models["sp500"][5]) is True

    # 3) Option to keep CatBoost as regressor while fixing XGB/LGB rankers
    model.train(
        df,
        market="sp500",
        use_ranking_objective=True,
        ranking_use_catboost_ranker=False,
        n_jobs=1,
        save_after=False,
    )
    assert isinstance(model.models["sp500"][5], xgb.XGBRanker)
    assert isinstance(model.lgb_models["sp500"][5], lgb.LGBMRanker)
    assert isinstance(model.cat_models["sp500"][5], cb.CatBoostRegressor)

    # 4) CSZ alignment helper
    import numpy as np
    z = model._csz_align_array(np.array([1.0, 2.0, 3.0, 4.0]))
    assert abs(float(np.mean(z))) < 1e-12
    assert abs(float(np.std(z)) - 1.0) < 1e-12
    assert np.all(model._csz_align_array(np.array([5.0, 5.0, 5.0])) == 0.0)


def test_ranker_walkforward_fold_path_uses_row_length_group_weights(tmp_path, monkeypatch):
    """Regression test: LightGBM LGBMRanker rejects group-length sample_weight in CV folds."""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(123)
    n_dates, n_syms = 60, 10  # 600 rows -> triggers 5-fold DateAwareTimeSeriesSplit
    dates = np.repeat(pd.bdate_range("2021-01-04", periods=n_dates), n_syms)
    f1 = rng.normal(size=len(dates))
    f2 = rng.normal(size=len(dates))
    y = 0.5 * f1 - 0.3 * f2 + 0.1 * rng.normal(size=len(dates))
    df = pd.DataFrame(
        {
            "date": dates,
            "f1": f1,
            "f2": f2,
            "target_5d": y,
            "label_end_at_5d": dates + pd.Timedelta(days=10),
        }
    )

    model = pm.OnDevicePredictionModel(model_dir=str(tmp_path))
    model.ALL_FEATURES = ["f1", "f2"]
    model.horizons = [5]
    monkeypatch.setattr(model, "_load_market_params", lambda _: {})
    monkeypatch.setattr(model, "_prepare_lstm_data", lambda *a, **kw: (np.array([]), np.array([]), np.array([])))
    model._xgb_kwargs = {"n_estimators": 6, "max_depth": 3, "learning_rate": 0.1, "random_state": 42}
    model._lgb_kwargs = {"n_estimators": 6, "num_leaves": 7, "learning_rate": 0.1, "random_state": 42, "verbosity": -1}
    model._cat_kwargs = {"iterations": 6, "depth": 3, "learning_rate": 0.1, "random_seed": 42, "verbose": False}

    # Verify LGBMRanker fits cleanly inside folds (no fallback warning/crash to LGBMRegressor)
    warnings_seen: list[str] = []
    orig_warn = pm.logger.warning
    monkeypatch.setattr(pm.logger, "warning", lambda msg, *a, **kw: (warnings_seen.append(str(msg)), orig_warn(msg, *a, **kw)))

    model.train(
        df,
        market="sp500",
        use_ranking_objective=True,
        ranking_xgb_objective="rank:pairwise",
        ranking_use_catboost_ranker=True,
        ranking_catboost_loss="YetiRank",
        n_jobs=1,
        save_after=False,
    )
    assert isinstance(model.models["sp500"][5], xgb.XGBRanker)
    assert isinstance(model.lgb_models["sp500"][5], lgb.LGBMRanker)
    assert isinstance(model.cat_models["sp500"][5], cb.CatBoostRanker)
    assert not any("LGBMRanker fold failed" in w for w in warnings_seen), warnings_seen
    assert not any("CatBoostRanker fold failed" in w for w in warnings_seen), warnings_seen
    assert not any("XGBRanker fold failed" in w for w in warnings_seen), warnings_seen

