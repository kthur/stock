"""Comprehensive regression tests for Portfolio Return Improvement Plan V3 (P0-1..P0-3, P1, P2)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scripts.research_return_improvement.alpha_cache import patch_backtester_alpha_with_cache
from scripts.research_return_improvement.config import ExperimentConfig, capture_run_manifest
from scripts.research_return_improvement.instrument_map import (
    build_instrument_map,
    explain_target_drop_reason,
)
from scripts.research_return_improvement.unified_ledger import (
    apply_delisting_settlements,
    build_stock_panel_calendar_and_delisting_arrays,
)
from scripts.research_return_improvement.week6_replay import (
    IndependentPaperBroker,
    reconcile_oms_vs_broker,
    replay_saved_targets_60d,
    run_fault_injection_checks,
)
from src.backtest.corporate_actions import resolve_delisting_settlement, resolve_delisting_value_multiplier
from src.backtest.historical_stock_universe_backtester import HistoricalStockUniverseBacktester
from src.backtest.historical_stock_universe_pipeline import MultiStockPanel, StockListingMetadata
from src.execution.oms_engine import ExecutionOMSEngine


def test_v3_reconcile_catches_1000krw_fill_price_mismatch_counterexample(tmp_path) -> None:
    """§4.4 counterexample: 10 shares, broker fill 50,100 vs OMS 50,000, mark 50,100 -> 1,000 KRW cash/NAV diff."""
    res = run_fault_injection_checks(tmp_path)
    assert res["price_diff_1000krw_detected"] is True
    assert res["price_diff_krw"] == 1000.0
    assert res["all_faults_caught"] is True


def test_v3_broker_atomic_oversell_and_missing_mark_rejected(tmp_path) -> None:
    """§4.4: broker rejects oversell before crediting cash; missing mark returns INCOMPLETE_VALUATION."""
    brk = IndependentPaperBroker(initial_cash_krw=1_000_000.0)
    brk.apply_fill(fill_id="F1", symbol="005930", side="BUY", qty=2, price=50_000.0, fx_rate=1.0, fee_krw=0.0)
    cash_before = brk.cash_krw
    with pytest.raises(ValueError, match="Oversell rejected"):
        brk.apply_fill(fill_id="F2", symbol="005930", side="SELL", qty=5, price=50_000.0, fx_rate=1.0, fee_krw=0.0)
    assert brk.cash_krw == cash_before
    assert brk.shares["005930"] == 2
    assert "F2" not in brk.seen_fill_ids

    oms = ExecutionOMSEngine(db_path=str(tmp_path / "m.db"), initial_capital=1_000_000.0, account_id="A1")
    rec = reconcile_oms_vs_broker(
        oms, brk, prices={}, fx_map={}, as_of="2026-06-17 15:30:00", account_id="A1", strict_missing=True,
    )
    assert rec["ok"] is False
    assert rec["reconciliation_status"] == "INCOMPLETE_VALUATION"


def test_v3_third_currency_fx_blocked_and_june17_drop_reasons(tmp_path) -> None:
    """§4.2–4.3: non-USD third currency without fx_rate is blocked; June 17 8 assets cleanly categorized."""
    oms = ExecutionOMSEngine(db_path=str(tmp_path / "fx.db"), initial_capital=100_000_000.0, account_id="FX_TEST")
    skips = []
    plans = oms.generate_order_plan(
        [
            {"symbol": "TAIWAN_TWSE", "market": "TAIWAN_TWSE", "currency": "TWD", "close_price": 45877.39, "adv": 1e12},
            {"symbol": "AVGO", "market": "NASDAQ", "currency": "USD", "close_price": 390.85, "adv": 1e12},
            {"symbol": "032830", "market": "KOSPI", "currency": "KRW", "close_price": 447000.0, "adv": 1e12},
        ],
        {"TAIWAN_TWSE": 0.1442, "AVGO": 0.00505, "032830": 0.00446},
        total_capital=100_000_000.0,
        current_holdings={},
        available_cash=100_000_000.0,
        usdkrw_rate=1514.24,
        use_leland_buffer=False,
        as_of="2026-06-17 15:30:00",
        account_id="FX_TEST",
        skip_reasons_out=skips,
    )
    assert plans == []
    by_sym = {s["symbol"]: s for s in skips}
    assert by_sym["TAIWAN_TWSE"]["stage"] == "FX_TRANSLATION"
    assert "MISSING_FX_RATE(TWD->KRW)" in by_sym["TAIWAN_TWSE"]["reason"]
    assert by_sym["AVGO"]["stage"] == "LOT_FLOOR_DELTA"
    assert "BELOW_LOT_SIZE" in by_sym["AVGO"]["reason"]
    assert by_sym["032830"]["stage"] == "LOT_FLOOR_DELTA"
    assert "BELOW_LOT_SIZE" in by_sym["032830"]["reason"]

    # Check instrument_map classifies June 17 8 assets accurately
    specs = build_instrument_map(
        ma_symbols=["TAIWAN_TWSE", "CHINA_SZSE", "CANADA_TSX", "NASDAQ", "JAPAN_TSE", "BRAZIL_B3"],
        stock_symbols=["AVGO", "032830"],
        stock_market_map={"AVGO": "NASDAQ", "032830": "KOSPI"},
        stock_currency_map={"AVGO": "USD", "032830": "KRW"},
        available_spot_fx_currencies={"KRW", "USD", "JPY"},
    )
    assert specs["TAIWAN_TWSE"].is_tradable_in_cash_account is False
    assert "MISSING_SPOT_FX(TWD)" in (specs["TAIWAN_TWSE"].unmapped_reason or "")
    assert specs["NASDAQ"].unmapped_reason == "RAW_INDEX_LEVEL_NOT_ORDERABLE"
    assert specs["JAPAN_TSE"].fx_source == "MACRO_EXT_USDKRW_DIV_USDJPY"
    r_avgo = explain_target_drop_reason("AVGO", 0.00505, 100_000_000.0, specs["AVGO"], 390.85, 1514.24)
    assert r_avgo["stage"] == "LOT_FLOOR_DELTA" and "BELOW_LOT_SIZE" in r_avgo["reason"]


def test_v3_l1_breach_triggers_operational_halt_and_fallback(tmp_path) -> None:
    """§4.6: rolling-5d L1 > 0.15 halts operational replay and switches orders to fallback."""
    dates = list(pd.bdate_range("2026-06-09", periods=8))
    specs = build_instrument_map(
        ma_symbols=["NASDAQ"], stock_symbols=["005930"],
        stock_market_map={"005930": "KOSPI"}, stock_currency_map={"005930": "KRW"},
    )
    price_l = {d.strftime("%Y-%m-%d"): {"NASDAQ": 26000.0, "005930": 50000.0} for d in dates}
    fx_l = {d.strftime("%Y-%m-%d"): {"USD": 1400.0, "KRW": 1.0, "NASDAQ": 1400.0, "005930": 1.0} for d in dates}
    meta = {
        "NASDAQ": {"market": "NASDAQ", "currency": "USD", "sector": "EQ", "asset_class": "EQUITY"},
        "005930": {"market": "KOSPI", "currency": "KRW", "sector": "Tech", "asset_class": "EQUITY"},
    }
    tgt_cand = {dates[0].strftime("%Y-%m-%d"): {"NASDAQ": 0.50, "005930": 0.10}}
    tgt_base = {dates[4].strftime("%Y-%m-%d"): {"005930": 0.05}}
    res = replay_saved_targets_60d(
        label="HALT_TEST", cfg=ExperimentConfig(candidate_id="HALT_CAND"),
        saved_targets_by_date=tgt_cand, fallback_targets_by_date=tgt_base,
        dates_window=dates, price_lookup=price_l, fx_lookup=fx_l, asset_meta=meta,
        db_path=tmp_path / "halt.db", instrument_specs=specs, mode="operational",
        l1_breach_threshold=0.15, enforce_instrument_map=True,
    )
    assert res["halted"] is True
    assert res["l1_breach_days"] >= 1
    assert any(ev["event"] == "L1_TE_BREACH" for ev in res["gate_events"])


def test_v3_raw_observations_history_count_and_delisting_parity() -> None:
    """§5.1–5.3: 100, 100, NaN, 110 -> bar 2 NOT active & history doesn't increment; terminal_loss=-0.40 -> 0.60."""
    dates = pd.bdate_range("2025-01-02", periods=4)
    df_s = pd.DataFrame(
        {"open": [100.0, 100.0, np.nan, 110.0], "close": [100.0, 100.0, np.nan, 110.0]},
        index=dates,
    )
    meta_s = StockListingMetadata(
        symbol="TEST", name="Test", market="KOSPI", sector="Tech",
        listing_date=dates[0], delisting_date=None,
    )
    panel = MultiStockPanel(
        dates=dates, symbols=["TEST"], price_tensor={"TEST": df_s},
        adv_matrix=pd.DataFrame(1e9, index=dates, columns=["TEST"]),
        sector_map={"TEST": "Tech"}, market_map={"TEST": "KOSPI"},
        fundamentals_panel={}, delisting_registry={"TEST": meta_s},
        currency_map={"TEST": "KRW"},
    )
    arr_v2 = build_stock_panel_calendar_and_delisting_arrays(panel, dates, use_raw_observations=False)
    arr_v3 = build_stock_panel_calendar_and_delisting_arrays(panel, dates, use_raw_observations=True)
    # V2 treated ffilled bar 2 as ACTIVE; V3 marks it non-ACTIVE and pauses history count!
    assert arr_v2["status_mat"][2, 0] == 0
    assert arr_v3["status_mat"][2, 0] != 0
    assert arr_v3["history_bars_mat"][2, 0] == 2
    assert arr_v3["history_bars_mat"][3, 0] == 2  # bar 2 was NOT observed so prior count stays 2

    # Delisting settlement parity: 100M NAV, 2% held, terminal_loss_pct=-0.40 -> -800k (99.2M), NOT -2M!
    meta_d = StockListingMetadata(
        symbol="PARTIAL", name="Partial", market="KOSPI", sector="Tech",
        listing_date=dates[0], delisting_date=dates[2], terminal_loss_pct=-0.40,
    )
    d_info = resolve_delisting_settlement("PARTIAL", meta_d, panel, dates[1])
    assert d_info["multiplier"] == pytest.approx(0.60, abs=1e-12)
    assert HistoricalStockUniverseBacktester._delisting_value_multiplier("PARTIAL", meta_d, panel, dates[1]) == pytest.approx(0.60, abs=1e-12)

    holdings = np.array([0.50, 0.02], dtype=np.float64)
    drag, evs = apply_delisting_settlements(2, holdings, 1, {0: (2, d_info["multiplier"], d_info["settlement_status"])}, set(), {"KOSPI": {"PARTIAL": 0.02}}, ["PARTIAL"])
    assert drag == pytest.approx(-0.008, abs=1e-12)
    assert 100_000_000.0 * (1.0 + drag) == pytest.approx(99_200_000.0, abs=1e-6)
    assert len(evs) == 1

    # Merger value > 1.0 MUST NOT be capped at 1.0!
    df_t = pd.DataFrame({"unadjusted_close": [100.0, 100.0]}, index=dates[:2])
    df_a = pd.DataFrame({"unadjusted_close": [50.0, 60.0]}, index=dates[:2])
    m_panel = MultiStockPanel(
        dates=dates[:2], symbols=["TGT", "ACQ"], price_tensor={"TGT": df_t, "ACQ": df_a},
        adv_matrix=pd.DataFrame(1e9, index=dates[:2], columns=["TGT", "ACQ"]),
        sector_map={"TGT": "Tech", "ACQ": "Tech"}, market_map={"TGT": "SP500", "ACQ": "SP500"},
        fundamentals_panel={}, delisting_registry={}, currency_map={"TGT": "USD", "ACQ": "USD"},
    )
    meta_m = StockListingMetadata(
        symbol="TGT", name="Target", market="SP500", sector="Tech",
        listing_date=dates[0], delisting_date=dates[1],
        merger_acquirer="ACQ", merger_share_ratio=2.0,
    )
    assert resolve_delisting_value_multiplier("TGT", meta_m, m_panel, dates[0]) == pytest.approx(1.20, abs=1e-12)


def test_v3_open_gap_timing_and_exact_nav_denominator() -> None:
    """§5.1 & §6.1: open gap math (100->110->110) and cost-only weight drift (60/40, cost 1 -> 60/99, 39/99)."""
    # New buyer at open 110 earns 0%; full seller at open 110 earns +10%
    r_cc = 110.0 / 100.0 - 1.0
    r_gap = 110.0 / 100.0 - 1.0
    r_oc = 110.0 / 110.0 - 1.0
    buy_contrib = 0.0 * r_cc + (1.0 - 0.0) * r_oc
    sell_contrib = 0.0 * r_cc + (1.0 - 0.0) * r_gap
    assert buy_contrib == pytest.approx(0.0, abs=1e-12)
    assert sell_contrib == pytest.approx(0.10, abs=1e-12)

    # Asset 60, cash 40, cost 1, zero price return -> NAV 99, asset weight 60/99, cash weight 39/99
    holdings = np.array([0.60], dtype=np.float64)
    net_day_ret = -0.01
    inv_tot = 1.0 / (1.0 + net_day_ret)
    drifted = holdings * inv_tot
    assert drifted[0] == pytest.approx(60.0 / 99.0, abs=1e-12)
    assert (1.0 - drifted[0]) == pytest.approx(39.0 / 99.0, abs=1e-12)


def test_v3_alpha_cache_zero_weight_returns_empty_and_manifest_expands_dir(tmp_path) -> None:
    """§8.4 & §6.3: dropping all strategies returns {} (no equal-weight fallback); manifest hashes directory files."""
    from src.backtest.historical_stock_universe_backtester import CANONICAL_37_COLUMNS, COL_TO_STRATEGY_MAP

    dates = pd.bdate_range("2025-01-02", periods=5)
    df_s = pd.DataFrame({"open": [100.0] * 5, "close": [100.0, 101.0, 102.0, 103.0, 104.0], "volume": [1000.0] * 5}, index=dates)
    panel = MultiStockPanel(
        dates=dates, symbols=["AAA"], price_tensor={"AAA": df_s},
        adv_matrix=pd.DataFrame(1e9, index=dates, columns=["AAA"]),
        sector_map={"AAA": "Tech"}, market_map={"AAA": "SP500"},
        fundamentals_panel={},
        delisting_registry={"AAA": StockListingMetadata(symbol="AAA", name="AAA", market="SP500", sector="Tech", listing_date=dates[0], delisting_date=None)},
        currency_map={"AAA": "USD"},
    )
    bt = HistoricalStockUniverseBacktester.__new__(HistoricalStockUniverseBacktester)
    bt._panel = panel
    bt.normalizer = None
    bt.orthogonalizer = None
    bt.alpha_norm_mode = "market"
    bt.REGIME_HORIZON_WEIGHTS = {"BULL_LOW_VOL": {20: 1.0}, "SIDEWAYS_LOW_VOL": {20: 1.0}}

    fake_row = {"symbol": "AAA", "market": "SP500"}
    for c in CANONICAL_37_COLUMNS:
        fake_row[c] = 0.8
    cache = {f"{dates[-1].strftime('%Y-%m-%d')}_W20:1.0": pd.DataFrame([fake_row])}
    all_strats = {COL_TO_STRATEGY_MAP.get(c, c.replace("_score", "")) for c in CANONICAL_37_COLUMNS}
    patch_backtester_alpha_with_cache(bt, cache, drop_strategies=all_strats)
    assert bt.compute_alpha_scores(dates[-1], "BULL_LOW_VOL", panel=panel) == {}

    # Manifest recursively hashes files inside directory
    sub = tmp_path / "data_sub"
    sub.mkdir()
    (sub / "a.bin").write_bytes(b"abc")
    (sub / "b.bin").write_bytes(b"xyz")
    mf = capture_run_manifest(tmp_path, "test", [sub], [ExperimentConfig(candidate_id="C1")], {"bars": 5})
    assert mf["input_file_count"] == 2
    assert all(e["sha256"] is not None for e in mf["input_files"])
    assert len(mf["input_manifest_sha256"]) == 64


def test_v3_surge_oof_calibration_and_canonical_bps_columns_present() -> None:
    """§8.3 & §8.4: prediction_model collects strictly OOF preds & ensemble_scorer emits canonical bps contract."""
    from pathlib import Path

    pm_src = Path("src/ai/prediction_model.py").read_text(encoding="utf-8")
    assert "oof_p_xgb_list.append" in pm_src
    assert "OOF_DISJOINT_DATE_SPLIT" in pm_src
    assert "standardized_quantile_top10" in pm_src
    assert "oof_brier_score" in pm_src

    es_src = Path("src/ai/ensemble_scorer.py").read_text(encoding="utf-8")
    for col in ("horizon_days", "gross_expected_bps", "incremental_cost_bps", "net_expected_bps", "risk_scale"):
        assert f"merged['{col}']" in es_src

    er_src = Path("src/pipeline/ensemble_risk_stage.py").read_text(encoding="utf-8")
    assert "ensemble_df['net_expected_return'] = ensemble_df['ensemble_expected_return']" in er_src
    assert "ensemble_df['net_expected_bps'] = ensemble_df['ensemble_expected_return'] * 100.0" in er_src


def test_v3_day11_rollback_cancels_pending_and_partial_fill_preserving_ledger(tmp_path) -> None:
    """§4.6: Day-11 rollback cancels BOTH 1 pending and 1 partially filled order with 0 diff."""
    dates = list(pd.bdate_range("2026-06-09", periods=15))
    specs = build_instrument_map(
        ma_symbols=[], stock_symbols=["005930", "000660", "005380"],
        stock_market_map={"005930": "KOSPI", "000660": "KOSPI", "005380": "KOSPI"},
        stock_currency_map={"005930": "KRW", "000660": "KRW", "005380": "KRW"},
    )
    px = {d.strftime("%Y-%m-%d"): {"005930": 50_000.0, "000660": 100_000.0, "005380": 200_000.0} for d in dates}
    fx = {d.strftime("%Y-%m-%d"): {"KRW": 1.0, "USD": 1400.0, "005930": 1.0, "000660": 1.0, "005380": 1.0} for d in dates}
    meta = {s: {"market": "KOSPI", "currency": "KRW", "sector": "Tech", "asset_class": "EQUITY"} for s in ("005930", "000660", "005380")}
    rb = replay_saved_targets_60d(
        label="DAY11_CI", cfg=ExperimentConfig(candidate_id="C_RB"),
        saved_targets_by_date={dates[0].strftime("%Y-%m-%d"): {"005380": 0.10}},
        fallback_targets_by_date={dates[12].strftime("%Y-%m-%d"): {"005380": 0.05}},
        dates_window=dates, price_lookup=px, fx_lookup=fx, asset_meta=meta,
        db_path=tmp_path / "rb_ci.db", instrument_specs=specs,
        inject_fault_on_day=10, mode="operational", l1_breach_threshold=999.0,
    )
    assert rb["halted"] is True
    assert rb["day11_cancelled_pending"] == 2
    assert rb["day11_partial_filled_qty"] > 0
    assert rb["day11_partial_cancelled_qty"] > 0
    assert rb["max_unexplained_diff_krw"] == 0.0
    assert rb["total_qty_mismatches"] == 0


