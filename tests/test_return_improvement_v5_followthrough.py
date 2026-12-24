"""Regression tests for V5 follow-through: 6 single-strategy rules, confirm_bars=2 hysteresis,
order_id linkage in W6 replay, R1 counterfactual ledger hook, and 16-col signal contract.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts.research_return_improvement.config import ExperimentConfig
from scripts.research_return_improvement.market_adaptation import (
    SINGLE_STRATEGY_LOCAL_RULES,
    single_strategy_local_adjustments,
)
from scripts.research_return_improvement.unified_ledger import (
    build_stock_panel_calendar_and_delisting_arrays,
    make_experiment_configs,
    run_unified_experiment,
)
from scripts.research_return_improvement.v5_followthrough import SIGNAL_CONTRACT_COLS
from scripts.research_return_improvement.week6_replay import replay_saved_targets_60d
from src.backtest.historical_30yr_pipeline import HistoricalDataPipeline
from src.backtest.historical_stock_universe_backtester import HistoricalStockUniverseBacktester
from src.backtest.historical_stock_universe_pipeline import HistoricalStockUniversePipeline


def _make_breadth(trends: list[str], market: str = "KOSPI", start: str = "2020-01-06") -> pd.DataFrame:
    rows = []
    cur = pd.Timestamp(start)
    for t in trends:
        prev = cur - pd.tseries.offsets.BDay(1)
        rows.append({
            "date": cur.strftime("%Y-%m-%d"),
            "market": market,
            "local_asof": prev.strftime("%Y-%m-%d"),
            "local_breadth_200d": 0.6 if t == "BULL" else (0.2 if t == "BEAR" else (0.45 if t == "SIDEWAYS" else np.nan)),
            "local_trend": t,
            "n_symbols": 10 if t != "UNKNOWN" else 2,
        })
        cur += pd.tseries.offsets.BDay(1)
    return pd.DataFrame(rows)


def test_single_strategy_local_rules_all_six_strategies() -> None:
    assert set(SINGLE_STRATEGY_LOCAL_RULES.keys()) == {
        "vcp_rule",
        "range_expansion_breakout",
        "mq_factor",
        "stat_arb",
        "short_term_reversal",
        "dual_correction",
    }
    df = _make_breadth(["BULL", "SIDEWAYS", "BEAR", "UNKNOWN"])
    dates = df["date"].tolist()

    for trend_strat in ("vcp_rule", "range_expansion_breakout"):
        sc = single_strategy_local_adjustments(df, trend_strat, factor=0.8, confirm_bars=1)
        assert (dates[0], "KOSPI") not in sc  # BULL
        assert sc[(dates[1], "KOSPI")] == {trend_strat: 0.8}  # SIDEWAYS
        assert sc[(dates[2], "KOSPI")] == {trend_strat: 0.8}  # BEAR
        assert (dates[3], "KOSPI") not in sc  # UNKNOWN ignored

    sc_mq = single_strategy_local_adjustments(df, "mq_factor", factor=0.8, confirm_bars=1)
    assert set(sc_mq.keys()) == {(dates[1], "KOSPI")}  # SIDEWAYS only

    sc_sa = single_strategy_local_adjustments(df, "stat_arb", factor=0.8, confirm_bars=1)
    assert set(sc_sa.keys()) == {(dates[0], "KOSPI"), (dates[2], "KOSPI")}  # non-SIDEWAYS

    for bear_strat in ("short_term_reversal", "dual_correction"):
        sc_b = single_strategy_local_adjustments(df, bear_strat, factor=0.8, confirm_bars=1)
        assert set(sc_b.keys()) == {(dates[2], "KOSPI")}  # BEAR only


def test_single_strategy_confirm_bars_2_symmetric_hysteresis() -> None:
    # Single-bar flip must NOT enter discount; two consecutive BEAR bars enter;
    # single BULL bar does NOT exit; two consecutive BULL bars exit.
    trends = ["BULL", "BEAR", "BULL", "BEAR", "BEAR", "UNKNOWN", "BULL", "BULL"]
    df = _make_breadth(trends)
    dates = df["date"].tolist()
    sc = single_strategy_local_adjustments(df, "dual_correction", factor=0.8, confirm_bars=2)
    assert (dates[0], "KOSPI") not in sc  # BULL
    assert (dates[1], "KOSPI") not in sc  # 1st BEAR -> not yet confirmed
    assert (dates[2], "KOSPI") not in sc  # back to BULL -> streak reset
    assert (dates[3], "KOSPI") not in sc  # 1st BEAR again
    assert sc[(dates[4], "KOSPI")] == {"dual_correction": 0.8}  # 2nd consecutive BEAR -> ON
    assert (dates[5], "KOSPI") not in sc  # UNKNOWN skipped without resetting state
    assert sc[(dates[6], "KOSPI")] == {"dual_correction": 0.8}  # 1st BULL -> still ON (symmetric!)
    assert (dates[7], "KOSPI") not in sc  # 2nd consecutive BULL -> OFF


def test_single_strategy_guards_invalid_factor_duplicate_and_lookahead() -> None:
    df = _make_breadth(["BULL", "BEAR"])
    with pytest.raises(ValueError, match="Unsupported"):
        single_strategy_local_adjustments(df, "nonexistent")
    with pytest.raises(ValueError, match="out of"):
        single_strategy_local_adjustments(df, "vcp_rule", factor=0.5)
    with pytest.raises(ValueError, match="Duplicate"):
        single_strategy_local_adjustments(pd.concat([df, df.iloc[[0]]]), "vcp_rule")
    bad = df.copy()
    bad.loc[0, "local_asof"] = bad.loc[0, "date"]
    with pytest.raises(ValueError, match="before"):
        single_strategy_local_adjustments(bad, "vcp_rule")
    # Stale observation (> 7 days old, weekday session) is skipped
    stale = df.copy()
    stale.loc[1, "local_asof"] = (pd.Timestamp(stale.loc[1, "date"]) - pd.tseries.offsets.BDay(10)).strftime("%Y-%m-%d")
    sc_stale = single_strategy_local_adjustments(stale, "vcp_rule", confirm_bars=1)
    assert (stale.loc[1, "date"], "KOSPI") not in sc_stale


def test_w6_replay_links_order_id_to_bridge_and_gate_events(tmp_path: Path) -> None:
    dates = pd.bdate_range("2026-06-09", periods=15)
    d_strs = [d.strftime("%Y-%m-%d") for d in dates]
    cfg = ExperimentConfig(candidate_id="TEST_OID_LINK", shadow_only=True)
    # Intentionally force L1 breach on day 5+ with high target weight so gate_events fire
    saved_targets = {d_strs[0]: {"005930": 0.05}, d_strs[2]: {"005930": 0.50}}
    price_lookup = {d: {"005930": 50_000.0, "000660": 100_000.0} for d in d_strs}
    fx_lookup = {d: {"005930": 1.0, "000660": 1.0, "KRW": 1.0, "USD": 1350.0} for d in d_strs}
    asset_meta = {
        "005930": {"market": "KOSPI", "currency": "KRW", "sector": "IT", "asset_class": "EQUITY", "is_safe_haven": False},
        "000660": {"market": "KOSPI", "currency": "KRW", "sector": "IT", "asset_class": "EQUITY", "is_safe_haven": False},
    }
    res = replay_saved_targets_60d(
        label="OID_TEST",
        cfg=cfg,
        saved_targets_by_date=saved_targets,
        dates_window=list(dates),
        price_lookup=price_lookup,
        fx_lookup=fx_lookup,
        asset_meta=asset_meta,
        db_path=tmp_path / "oid_test.db",
        initial_capital_krw=10_000_000.0,
        inject_fault_on_day=10,
        mode="operational",
        l1_breach_threshold=999.0,
        enforce_instrument_map=False,
    )
    assert res["waterfall_rows"]
    first_fill = next(r for r in res["waterfall_rows"] if r["stage"] == "FILLED")
    assert first_fill["order_id"]
    assert first_fill["fill_id"]
    assert res["gate_events"]
    fault_ev = next(e for e in res["gate_events"] if e["event"] == "FAULT_HALT_ROLLBACK")
    assert "order_id" in fault_ev
    assert fault_ev["account_id"] == "PAPER_OID_TEST"
    assert res["max_unexplained_diff_krw"] <= 1.0
    assert res["total_qty_mismatches"] == 0


def test_unified_ledger_suppress_rd_and_stop_after_bar_parity() -> None:
    ma = HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = HistoricalStockUniversePipeline(
        indicators_db_path=Path("scratch/recovery-sp500-indicators.db"),
        cache_dir=Path("data/cache/stock_universe_30yr"),
        use_cache=True,
        strict_pit=True,
    )
    if not Path("data/cache/stock_universe_30yr/SP500_AAPL.parquet").is_file():
        pytest.skip("Local 30yr cache unavailable")
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=["SP500"], symbols_per_market=5)
    bt_stock = HistoricalStockUniverseBacktester(
        pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
        markets=["SP500"], symbols_per_market=5, enable_multi_asset_portable_alpha=False,
    )
    bt_stock._panel = panel
    cfg_a10 = next(c for c in make_experiment_configs(v3_fixes=True) if c.candidate_id == "EXP_A_10_NODELAY_0")
    from src.backtest.historical_30yr_backtester import Historical30YrBacktester
    ref = Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    ref.load_data()
    ref._refresh_np_cache()
    arrays = build_stock_panel_calendar_and_delisting_arrays(
        panel, ref._aligned_dates, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
    )
    res_full, tel_full = run_unified_experiment(
        cfg_a10, ma, panel, bt_stock, arrays, None, None,
        capture_risk_down_events=True, capture_daily_eq_weights=True, stop_after_bar=3500,
    )
    assert len(res_full.equity_curve) == 3501
    assert len(res_full.daily_returns) == 3500
    assert tel_full["daily_eq_weights"]
    # Parity check: empty suppress set matches None identically
    res_eq, _ = run_unified_experiment(
        cfg_a10, ma, panel, bt_stock, arrays, None, None,
        suppress_risk_down_bars=set(), stop_after_bar=3500,
    )
    pd.testing.assert_series_equal(res_full.daily_returns, res_eq.daily_returns)
    # Suppressing an actual triggered_rd event must match length cleanly
    rd_ev = next((e for e in (tel_full["risk_down_events"] or []) if e["triggered_rd"]), None)
    if rd_ev is not None:
        bi = int(rd_ev["bar_idx"])
        res_tw, _ = run_unified_experiment(
            cfg_a10, ma, panel, bt_stock, arrays, None, None,
            suppress_risk_down_bars={bi}, stop_after_bar=min(3500, bi + 20),
        )
        assert len(res_tw.daily_returns) == min(3500, bi + 20)
        # Strictly before the event bar, returns MUST be bit-identical
        pre_eq = res_full.daily_returns.iloc[:bi]
        pd.testing.assert_series_equal(pre_eq, res_tw.daily_returns.iloc[:bi])


def test_signal_contract_16_columns_exact_spec() -> None:
    expected = (
        "strategy_key", "model_version", "source_kind", "market", "symbol",
        "available_at", "decision_at", "first_fill_at", "label_end_at",
        "global_regime", "local_asof", "local_trend", "raw_score",
        "weight_before", "weight_after", "reason",
    )
    assert SIGNAL_CONTRACT_COLS == expected
