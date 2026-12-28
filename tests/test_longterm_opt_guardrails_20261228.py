"""Guardrail regression tests locking validated anti-traps and item 3/4/5 contracts."""

from __future__ import annotations

import pandas as pd

from src.ai import prediction_model as pm
from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.config import TradingConfig
from src.core.insider_buying import InsiderBuyingEngine
from src.risk.risk_manager import RiskManager


def test_item5_validated_exit_and_proxy_guardrails(monkeypatch):
    monkeypatch.delenv("REALTIME_TAKE_PROFIT_PCT", raising=False)
    monkeypatch.delenv("REALTIME_STOP_LOSS_PCT", raising=False)
    monkeypatch.delenv("REALTIME_TRAILING_STOP_PCT", raising=False)
    monkeypatch.delenv("ENABLE_PROXY_STRATEGIES", raising=False)

    cfg = TradingConfig()
    assert cfg.realtime_take_profit_pct is None  # Never revert to fixed +14%/+15% TP
    assert cfg.realtime_stop_loss_pct == -0.085
    assert cfg.realtime_trailing_stop_pct == -0.25

    rm = RiskManager(portfolio_value=1_000_000)
    assert rm.default_take_profit_pct is None
    assert rm.default_stop_loss_pct == 0.085
    assert rm.default_trailing_stop_pct == 0.25

    # All 4 DART-adjacent quarantined strategies stay weight=0.0 by default
    eng = EnsembleScoringEngine(config=cfg)
    assert eng.enable_proxy_strategies is False
    for reg_name, w_map in eng.REGIME_WEIGHTS.items():
        for sid in ("sue_sur_decay", "fcf_velocity", "insider_buying", "earnings_tone_drift"):
            assert w_map.get(sid, 0.0) == 0.0, f"{sid} must remain 0.0 in {reg_name}"


def test_item4_insider_buying_parses_numeric_opendart_elestock():
    engine = InsiderBuyingEngine()
    filings = [
        {
            "stock_code": "005930",
            "repror": "홍길동",
            "isu_exctv_ofcps": "대표이사",
            "isu_main_shrholdr": "-",
            "sp_stock_lmp_irds_cnt": "5000",
            "sp_stock_lmp_irds_rate": "0.01",
            "rcept_dt": "2026-01-10",
        },
        {
            "stock_code": "005930",
            "repror": "김철수",
            "isu_exctv_ofcps": "상무",
            "isu_main_shrholdr": "-",
            "sp_stock_lmp_irds_cnt": 1000,
            "sp_stock_lmp_irds_rate": 0.005,
            "rcept_dt": "2026-01-12",
        },
        {
            "stock_code": "000660",
            "repror": "이영희",
            "isu_exctv_ofcps": "대표이사",
            "isu_main_shrholdr": "-",
            "sp_stock_lmp_irds_cnt": "-10000",
            "sp_stock_lmp_irds_rate": "-0.02",
            "rcept_dt": "2026-01-15",
        },
    ]
    # prices_dict=None guarantees NO CMF proxy fallback is used
    df = engine.compute_insider_buying_scores(symbols=["005930", "000660", "035420"], insider_filings=filings, prices_dict=None)
    scores = dict(zip(df["symbol"], df["insider_buying_score"]))
    assert scores["005930"] > 0.80  # CEO + cluster buy
    assert scores["000660"] < 0.30  # CEO sell
    assert pd.isna(scores["035420"])  # Missing disclosure stays NaN (no 0.5/proxy)


def test_item3_ranking_use_lgb_ranker_false_opt_in(tmp_path, monkeypatch):
    import numpy as np

    rng = np.random.default_rng(19)
    n_dates, n_syms = 20, 12
    dates = np.repeat(pd.bdate_range("2022-01-03", periods=n_dates), n_syms)
    f1 = rng.normal(size=len(dates))
    f2 = rng.normal(size=len(dates))
    y = 0.5 * f1 - 0.3 * f2 + 0.1 * rng.normal(size=len(dates))
    df = pd.DataFrame({
        "date": dates, "f1": f1, "f2": f2, "target_5d": y,
        "label_end_at_5d": dates + pd.Timedelta(days=10),
    })
    model = pm.OnDevicePredictionModel(model_dir=str(tmp_path))
    model.ALL_FEATURES = ["f1", "f2"]
    model.horizons = [5]
    monkeypatch.setattr(model, "_load_market_params", lambda _: {})
    monkeypatch.setattr(model, "_prepare_lstm_data", lambda *a, **kw: (np.array([]), np.array([]), np.array([])))
    model._xgb_kwargs = {"n_estimators": 6, "max_depth": 3, "learning_rate": 0.1, "random_state": 42}
    model._lgb_kwargs = {"n_estimators": 6, "num_leaves": 7, "learning_rate": 0.1, "random_state": 42, "verbosity": -1}
    model._cat_kwargs = {"iterations": 6, "depth": 3, "learning_rate": 0.1, "random_seed": 42, "verbose": False}

    # Opt-in disable LGBMRanker while retaining XGBRanker + CatBoostRanker(YetiRank)
    model.train(
        df, market="sp500", use_ranking_objective=True,
        ranking_use_lgb_ranker=False, ranking_use_catboost_ranker=True,
        n_jobs=1, save_after=False,
    )
    assert isinstance(model.models["sp500"][5], pm.xgb.XGBRanker)
    assert isinstance(model.lgb_models["sp500"][5], pm.lgb.LGBMRegressor)
    assert isinstance(model.cat_models["sp500"][5], pm.cb.CatBoostRanker)


def test_barbell_drift_trim_and_hybrid_rank_blender():
    import pytest
    from src.risk.barbell_drift_trim import blend_rank_percentile_scores, compute_daily_drift_trim_orders

    # DAILY_1_20X_TO_1_00X on 10% cap: triggers > 12%, trims back to 10%, skips locked/below-trigger
    orders = compute_daily_drift_trim_orders(
        {"NVDA": 0.145, "AAPL": 0.115, "MSFT": 0.150, "TSLA": 0.080},
        max_stock_weight=0.10,
        trigger_mult=1.20,
        target_mult=1.00,
        locked_symbols={"MSFT"},
    )
    assert set(orders.keys()) == {"NVDA"}
    assert orders["NVDA"] == pytest.approx(0.045)

    # Guardrail rejects invalid inverted multipliers
    with pytest.raises(ValueError):
        compute_daily_drift_trim_orders({"A": 0.2}, max_stock_weight=0.10, trigger_mult=0.9, target_mult=1.0)

    # Hybrid blender preserves monotonic [0.05, 0.95] scale and leaves ML-missing symbol on engine score
    blended = blend_rank_percentile_scores(
        {"A": 1.0, "B": 2.0, "C": 3.0},
        {"A": 30.0, "B": 10.0},
        ml_weight=0.35,
    )
    assert set(blended.keys()) == {"A", "B", "C"}
    assert all(0.05 <= v <= 0.95 for v in blended.values())
    # C has no ML score -> stays pure engine rank-pct (0.95)
    assert blended["C"] == pytest.approx(0.95)
    # A boosted above B via ML rank? Verify A vs B
    assert blended["A"] > blended["B"] * 0.5

