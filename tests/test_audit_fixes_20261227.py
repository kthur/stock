"""Regression test suite verifying all 2026-12-27 audit fixes and S1-S8 modules."""

from __future__ import annotations

import datetime
import os
import numpy as np
import pandas as pd
import pytest


def test_ex_p0_1_trade_executor_blocks_buy_under_kill_switch_even_force_liquidate(monkeypatch):
    from src.realtime.trade_executor import TradeExecutor

    monkeypatch.setenv("KILL_SWITCH", "1")
    te = TradeExecutor(dry_run=True)
    res_buy = te.execute(
        symbol="AAPL", market="SP500", action="BUY", quantity=10, price=150.0, force_liquidate=True
    )
    assert res_buy.executed is False
    assert "kill switch" in res_buy.message.lower()

    res_sell = te.execute(
        symbol="AAPL", market="SP500", action="SELL", quantity=10, price=150.0, force_liquidate=True
    )
    assert "kill switch" not in res_sell.message.lower()


def test_ex_p0_3_ls_and_legacy_kis_kill_switch_and_korean_side(monkeypatch):
    from src.broker.ls_broker_connector import LSBrokerConnector
    from src.broker.korea_investment import KoreaInvestmentConnector

    # Fail-closed when live mode lacks valid credentials
    with pytest.raises(RuntimeError, match="LS_APP_KEY"):
        LSBrokerConnector(account_number="", app_key="YOUR_KEY", app_secret="YOUR_SECRET", simulation_mode=False)

    # Kill-switch blocks BUY on both connectors
    monkeypatch.setenv("KILL_SWITCH", "1")
    ls = LSBrokerConnector(simulation_mode=True)
    with pytest.raises(RuntimeError, match="KILL_SWITCH"):
        ls.place_order(symbol="005930", side="BUY", price=70000.0, quantity=1)

    kis = KoreaInvestmentConnector()
    kis.simulation_mode = True
    with pytest.raises(RuntimeError, match="KILL_SWITCH"):
        kis.place_order(code="005930", quantity=1, price=70000.0, order_type="매수")


def test_ex_p0_4_trading_agent_fail_closed_no_magic_constants():
    from src.realtime import trading_agent as ta

    assert ta.SELL_TAX_RATE == pytest.approx(0.0015)
    agent = ta.TradingAgent.__new__(ta.TradingAgent)
    agent.config = type("Cfg", (), {"db_path": ":memory:"})()
    agent._connect_db = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down"))
    assert agent._get_current_price("005930") is None
    assert agent._get_vix_index() is None


def test_ex_p1_3_kill_switch_env_paths(monkeypatch, tmp_path):
    from src.execution import kill_switch as ks

    ks_file = tmp_path / "custom_ks"
    sf_file = tmp_path / "custom_state.json"
    monkeypatch.setenv("KILL_SWITCH_PATH", str(ks_file))
    monkeypatch.setenv("KILL_SWITCH_STATE_FILE", str(sf_file))
    monkeypatch.delenv("KILL_SWITCH", raising=False)
    ks.engage("unit test")
    try:
        assert ks_file.exists()
        assert sf_file.exists()
        assert ks.is_kill_switch_active() is True
    finally:
        ks.disengage()


def test_st_p0_1_class_level_quarantine_and_overnight_gap():
    from src.ai.ensemble_scorer import EnsembleScoringEngine

    # Direct class attributes must zero out all 16 proxy strategies + overnight_gap_reversal
    for tbl in (EnsembleScoringEngine.REGIME_WEIGHTS, EnsembleScoringEngine.REGIME_2D_WEIGHTS):
        for reg_k, w_map in tbl.items():
            for q in EnsembleScoringEngine.ALL_QUARANTINED_STRATEGIES:
                assert w_map.get(q, 0.0) == 0.0, f"{q} leaked in class table {reg_k}"

    eff_2d = EnsembleScoringEngine.get_effective_regime_2d_weights(enable_proxy=False)
    for reg_k, w_map in eff_2d.items():
        for q in EnsembleScoringEngine.ALL_QUARANTINED_STRATEGIES:
            assert w_map.get(q, 0.0) == 0.0

    # VIX override and get_base_weights must preserve quarantine
    eng = EnsembleScoringEngine()
    bw = eng.get_base_weights(regime="RECOVERY", vix_val=38.0, is_recovery=True)
    for q in eng.ALL_QUARANTINED_STRATEGIES:
        assert bw.get(q, 0.0) == 0.0


def test_st_p0_2_index_rebalance_not_always_active():
    from src.core.index_rebalance import IndexRebalanceEngine

    eng = IndexRebalanceEngine()
    # April 15 is strictly outside T-15..T+5 of Feb/May/Aug/Nov MSCI, Jun/Dec KOSPI200, Mar/Jun/Sep/Dec SP500
    apr = eng.is_near_rebalance_window(datetime.date(2026, 4, 15))
    assert apr["in_window"] is False
    # June 5 is pre-rebalance for KOSPI200 2nd Friday (June 12, 2026)
    jun = eng.is_near_rebalance_window(datetime.date(2026, 6, 5))
    assert jun["in_window"] is True


def test_st_p1_2_correlation_monitor_and_conformal_ssot():
    from src.ai.correlation_monitor import ALL_CATALOG_STRATEGIES
    from src.ai.conformal_prediction_calibrator import ConformalPredictionCalibrator
    from src.core.strategy_catalog import STRATEGY_CATALOG

    expected = [e.key for e in STRATEGY_CATALOG]
    assert len(expected) == 44
    assert ALL_CATALOG_STRATEGIES == expected
    assert ConformalPredictionCalibrator.STRATEGIES_44 == expected


def test_rk_p0_2_four_quadrant_ssot_adapter_neutral_on_empty():
    from src.backtest.multi_asset_engine import FourQuadrantMacroEngine

    res = FourQuadrantMacroEngine.classify_from_dataframe(None)
    assert res["is_fail_neutral"] is True
    assert res["quadrant_probs"]["Q1_GOLDILOCKS"] == pytest.approx(0.25)
    assert res["quadrant_probs"]["Q4_DEFLATION_BUST"] == pytest.approx(0.25)


def test_rk_p0_3_fx_hedging_engine_145x_and_multicurrency():
    from src.risk.dynamic_fx_hedging_engine import DynamicFXHedgingEngine, FXMacroInput

    eng = DynamicFXHedgingEngine(max_gross_leverage=1.45, separate_hedge_notional_from_gross=True)
    assert eng.is_us_asset("AAPL") is True
    assert eng.is_us_asset("005930.KS") is False
    assert eng.is_us_asset("SAP.DE") is False
    assert eng.is_us_asset("7203.T") is False
    assert eng.infer_asset_currency("SAP.DE") == "EUR"
    assert eng.infer_asset_currency("7203.T") == "JPY"
    assert eng.infer_asset_currency("AZN.L") == "GBP"

    macro = FXMacroInput(
        usdkrw_spot=1380.0,
        us_rate=0.04,
        kr_rate=0.03,
        regime_label="SIDEWAYS_LOW_VOL",
        fx_volatility_20d=0.08,
    )
    res = eng.evaluate_portfolio_fx_hedge(
        portfolio_capital_krw=100_000_000.0,
        portfolio_allocations={"SPY": 0.90, "QQQ": 0.55},  # 1.45x gross equity!
        macro_input=macro,
        available_cash_krw=30_000_000.0,
    )
    assert res.hedge_ratio > 0.0  # must NOT collapse to 0.0 at 1.45x spot leverage!


def test_rk_p1_3_crisis_detector_no_zero_pollution_and_severe_blocks():
    from src.risk.risk_manager import CrisisDetector, RiskManager, CrisisLevel

    cd = CrisisDetector()
    cd.evaluate(vix=18.0, dd=0.0, usdkrw=None, oil=None, tnx=None, dxy=None)
    assert len(cd._usdkrw_history) == 0
    assert len(cd._oil_history) == 0

    rm = RiskManager(portfolio_value=100_000_000.0)
    rm.crisis_detector.crisis_level = CrisisLevel.SEVERE
    # Even with win_rate=0 and vix=15, SEVERE MUST block new buys unconditionally!
    assert rm.calculate_position_sizing("005930", 70000.0, 66000.0, win_rate=0.0, win_loss_ratio=0.0, vix=15.0) == 0


def test_rk_p1_4_nelson_siegel_normal_curve_not_crisis():
    from src.analysis.macro_yield_curve import NelsonSiegelYieldCurveEngine

    eng = NelsonSiegelYieldCurveEngine()
    res = eng.predict_macro_regime_transition({"3m": 3.0, "2y": 3.5, "5y": 3.9, "10y": 4.3, "30y": 4.6}, previous_slope=None)
    assert res["macro_regime"] != "CRISIS_BEAR_STEEPENING"


def test_dm_p1_3_purged_kfold_forward_overlap():
    from src.ai.purged_cv import PurgedKFold

    idx = pd.date_range("2025-01-01", periods=100, freq="B")
    # 10-day forward labels: sample i overlaps samples i+1 .. i+10
    event_times = pd.Series([idx[min(i + 10, 99)] for i in range(100)], index=idx)
    pkf = PurgedKFold(n_splits=5, pct_embargo=0.0)
    for tr_idx, te_idx in pkf.split(np.zeros((100, 2)), event_times=event_times):
        te_start = event_times.index[te_idx].min()
        te_end = event_times.iloc[te_idx].max()
        for i in tr_idx:
            assert (event_times.index[i] > te_end) or (event_times.iloc[i] < te_start)


def test_dm_p1_5_dart_clean_amount_returns_nan():
    from src.data_layer.dart_fundamental_fetcher import _clean_amount

    assert np.isnan(_clean_amount(None))
    assert np.isnan(_clean_amount("N/A"))
    assert np.isnan(_clean_amount("-"))
    assert _clean_amount("1,234.5") == pytest.approx(1234.5)


def test_dm_p1_6_survivorship_auditor_fails_at_zero_coverage():
    from src.analysis.survivorship_bias_auditor import SurvivorshipBiasAuditor

    aud = SurvivorshipBiasAuditor(min_delisted_coverage=0.80)
    res = aud.audit_universe_membership(
        pit_snapshots={"2020-01-01": {"AAPL", "MSFT"}},
        known_delisted_symbols={"LEH", "ENRN"},
    )
    assert res.delisting_coverage_rate == 0.0
    assert res.is_audit_passed is False


def test_s2_smart_order_router_krx_index_futures_and_eu_jp():
    from src.execution.smart_order_router import SmartOrderRouter

    sor = SmartOrderRouter()
    r_ks = sor.select_optimal_execution_vehicle("KOSPI", market="KOSPI", order_notional_usd=50_000.0)
    assert r_ks["vehicle_type"] == "KRX_FUTURES_STT_EXEMPT"
    assert r_ks["exempt_index_stt"] is True

    r_eu = sor.select_optimal_execution_vehicle("EUROPE_STOXX", market="EUROPE_STOXX", order_notional_usd=50_000.0)
    assert r_eu["contract"] == "EUREX_FESX"

    r_jp = sor.select_optimal_execution_vehicle("JAPAN_TSE", market="JAPAN_TSE", order_notional_usd=50_000.0)
    assert r_jp["contract"] == "OSE_NK225"

    # Single KRW stock stays KRX_SPOT (not STT-exempt!)
    r_ss = sor.select_optimal_execution_vehicle("005930.KS", market="KOSPI", order_notional_usd=50_000.0)
    assert r_ss["vehicle_type"] == "KRX_SPOT"
    assert r_ss["exempt_index_stt"] is False


def test_s3_total_return_backward_ratio_splice_continuous():
    from src.data_layer.total_return import TotalReturnEngine

    tre = TotalReturnEngine()
    d_idx = pd.date_range("2020-01-01", periods=5, freq="B")
    d_etf = pd.date_range("2020-01-03", periods=4, freq="B")
    legacy = pd.Series([100.0, 102.0, 104.0, 103.0, 105.0], index=d_idx)
    etf = pd.Series([20.0, 21.0, 22.0, 23.0], index=d_etf)
    spliced = tre.backward_ratio_splice(legacy, etf)
    # Pre-overlap return preserved exactly
    assert spliced.loc[d_idx[1]] / spliced.loc[d_idx[0]] == pytest.approx(1.02)
    # Overlap join is strictly continuous
    assert spliced.loc[d_idx[2]] == pytest.approx(20.0)
    assert spliced.loc[d_idx[3]] / spliced.loc[d_idx[2]] == pytest.approx(21.0 / 20.0)


def test_s8_meta_labeler_expected_net_alpha_gate():
    from src.ai.meta_labeler import MetaLabeler

    ml = MetaLabeler()
    out = ml.gate_expected_net_alpha(
        expected_win_bps=np.array([400.0, 100.0, 400.0]),
        expected_loss_bps=np.array([200.0, 200.0, 200.0]),
        round_trip_cost_bps=np.array([20.0, 20.0, 20.0]),
        p_win=np.array([0.60, 0.50, 0.60]),
        conformal_interval_width_bps=np.array([800.0, 800.0, 3000.0]),
        cost_mult=2.0,
        max_width_bps=2500.0,
        base_width_bps=800.0,
    )
    assert bool(out["allow"][0]) is True
    assert bool(out["allow"][1]) is False
    assert bool(out["allow"][2]) is False  # rejected for extreme uncertainty width
    assert out["size_scale"][0] == pytest.approx(1.0)


def test_ex_p0_5_oms_two_stage_sell_then_buy_cash_sync(tmp_path):
    from src.execution.oms_engine import ExecutionOMSEngine

    oms = ExecutionOMSEngine(db_path=str(tmp_path / "oms_test.db"))
    submitted: list[tuple[str, int]] = []

    def _mock_submit(op):
        submitted.append((op["action"], int(op["execution_stage"])))
        if op["action"] == "SELL":
            return {"filled": True, "filled_quantity": op["quantity"], "filled_price": 100.0, "net_proceeds_krw": 1_000_000.0}
        return {"filled": True, "filled_quantity": op["quantity"], "filled_price": 100.0}

    plans = [
        {"order_id": "buy1", "symbol": "AAA", "action": "BUY", "quantity": 8000, "target_price": 100.0, "currency": "KRW"},
        {"order_id": "buy2", "symbol": "BBB", "action": "BUY", "quantity": 5000, "target_price": 100.0, "currency": "KRW"},
        {"order_id": "sell1", "symbol": "CCC", "action": "SELL", "quantity": 10000, "target_price": 100.0, "currency": "KRW"},
    ]
    res = oms.execute_two_stage_orders(plans, submit_fn=_mock_submit, initial_cash_krw=100_000.0)
    # Stage 1 SELL must run first, unlocking 1,000,000 -> total 1,100,000 KRW.
    # buy1 needs 800,000 (passes, leaves 300,000). buy2 needs 500,000 (blocked!).
    assert submitted[0] == ("SELL", 1)
    assert submitted[1] == ("BUY", 2)
    assert len(submitted) == 2
    assert res["confirmed_sell_proceeds_krw"] == pytest.approx(1_000_000.0)
    assert res["ending_available_cash_krw"] == pytest.approx(300_000.0)
    assert res["cash_violations"] == 0
    assert res["stage2_buys"][1]["status"] == "SKIPPED_INSUFFICIENT_SETTLED_CASH"


def test_bt_p0_3_krw_cd91_cache_percent_units_and_causal():
    import os
    from pathlib import Path

    p = Path(__file__).resolve().parent.parent / "data" / "cache" / "historical_30yr" / "krw_cd91_fred.parquet"
    if not p.exists() and (
        os.getenv("CI", "").lower() in ("1", "true")
        or os.getenv("HISTORICAL_OFFLINE", "").lower() in ("1", "true", "yes")
    ):
        pytest.skip("FRED KRW CD91 cache is gitignored and absent in CI/offline environment")
    assert p.exists(), "FRED KRW CD91 cache must exist"
    df = pd.read_parquet(p)
    assert len(df) >= 400
    assert (pd.to_datetime(df["date_available"]) > pd.to_datetime(df["observation_date"])).all()
    # FRED IR3TIB01KRM156N must be stored in PERCENT units (e.g. 0.5..25.0), NOT decimal (0.03)!
    med = float(df["krw_cd91"].median())
    assert 1.0 <= med <= 10.0, f"Unexpected krw_cd91 median {med}; expected percent units"
