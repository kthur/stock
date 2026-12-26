"""
tests/test_phase0_fixes_20261226.py — Regression Suite for Phase 0 Safety & Honesty Fixes.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.analysis.historical_30yr_analytics import Historical30YrAnalytics
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.execution import kill_switch
from src.execution.oms_engine import ExecutionOMSEngine
from src.execution.oms_safety_gates import OMSSafetyGatekeeper

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_analytics_honest_slippage_lookahead_financing_and_trade_count(tmp_path: Path) -> None:
    analytics = Historical30YrAnalytics(risk_free_rate=0.02)
    dates = pd.bdate_range("1996-01-01", "2026-08-31")
    rng = np.random.default_rng(7)
    gross_ret = pd.Series(rng.normal(0.0005, 0.008, len(dates)), index=dates)
    net_ret = gross_ret - 0.0001
    gross_eq = (1.0 + gross_ret).cumprod() * 100_000_000.0
    net_eq = (1.0 + net_ret).cumprod() * 100_000_000.0
    rebal = [{"date": "1996-02-01"}, {"date": "1996-05-01"}, {"date": "2020-03-10"}]

    sim = {
        "equity_curve": net_eq,
        "gross_equity_curve": gross_eq,
        "daily_returns": net_ret,
        "gross_returns": gross_ret,
        "turnover_series": pd.Series(0.02, index=dates),
        "friction_bps_series": pd.Series(1.0, index=dates),
        "market_returns": pd.DataFrame({"SP500": net_ret}, index=dates),
        "rebalance_records": rebal,
        "initial_capital": 100_000_000.0,
        "total_financing_bps": 1084.0,
        "cash_rate_basis": "US_3M_PROXY_NO_KRW_SHORT_RATE",
        "weekend_bars_dropped": 144,
    }
    summary, annual_df, crisis_df = analytics.analyze_simulation_result(
        sim,
        start_date="1996-01-01",
        end_date="2026-08-31",
        rebalance_freq_days=24,
        target_volatility=0.12,
    )
    assert summary["portfolio_overall"]["total_slippage_bps"] is None
    assert summary["portfolio_overall"]["slippage_source"] == "not_separately_measured"
    assert summary["portfolio_overall"]["total_financing_bps"] == 1084.0
    assert summary["metadata"]["lookahead_check_status"] == "NOT_RUN"
    assert summary["metadata"]["lookahead_bias_detected"] is None
    assert summary["metadata"]["weekend_bars_dropped"] == 144
    assert int(annual_df["trade_count"].sum()) == len(rebal)
    assert set(("full_period", "ex_1997", "since_2000", "since_2007", "since_2018")).issubset(
        summary["parallel_period_baselines"].keys()
    )

    md_path = analytics.export_markdown_report(summary, annual_df, crisis_df, tmp_path / "rep.md")
    md_text = md_path.read_text(encoding="utf-8")
    assert "Lookahead bias detected flag: `False`" not in md_text
    assert "`NOT_RUN`" in md_text
    assert "1084.0" in md_text
    assert "Not separately measured" in md_text
    assert "GMM 10-feature" not in md_text
    assert "Fisher-Rao barycenter" not in md_text
    assert "Ex-1997" in md_text


def test_multi_asset_drawdown_guard_and_vol_ceiling_fixed() -> None:
    src_text = (REPO_ROOT / "src" / "backtest" / "multi_asset_engine.py").read_text(encoding="utf-8")
    assert "and rolling_drawdown < 0.08" in src_text
    assert "and rolling_drawdown > -0.08" not in src_text
    assert "if w_tgt[mk] > w_base_m and free_room <= 0.02:" not in src_text


def test_backtester_drops_weekend_bars_and_gross_crisis_check() -> None:
    idx = pd.to_datetime(["2020-01-03", "2020-01-04", "2020-01-06", "2020-01-07"])  # includes Saturday
    df_p = pd.DataFrame({"Close": [100.0, 100.0, 101.0, 102.0]}, index=idx)
    bt = Historical30YrBacktester(markets=["SP500"], base_currency="KRW")
    bt._panels = {"SP500": df_p}
    bt._fx_frame = pd.DataFrame()
    bt._prepare_matrices()
    assert bt._weekend_bars_dropped == 1
    assert all(d.dayofweek < 5 for d in bt._aligned_dates)

    bt_src = (REPO_ROOT / "src" / "backtest" / "historical_30yr_backtester.py").read_text(encoding="utf-8")
    assert "sum(abs(v) for v in current_holdings.values()) > 0.05" in bt_src
    assert '1_000_000_000_000.0 if self.base_currency == "KRW" else 1_000_000_000.0' in bt_src


def test_shadow_allocation_blocks_missing_exec_ticker_price(tmp_path: Path) -> None:
    from src.backtest.historical_30yr_pipeline import HistoricalDataPipeline
    from src.data_layer.multi_asset_registry import get_universe_preset
    from src.pipeline.allocation_shadow_stage import run_novel_shadow_allocation

    real_cache = REPO_ROOT / "data" / "cache" / "historical_30yr"
    req_keys = get_universe_preset("NOVEL_ASSET_CLASS_PLUS")
    prov_path = real_cache / "cache_provenance.json"
    real_missing = (
        any(not (real_cache / f"{m.lower()}_panel.parquet").exists() for m in req_keys)
        or not (real_cache / "macro_extended_series.parquet").exists()
    )
    if not real_missing and prov_path.exists():
        try:
            _prov = json.loads(prov_path.read_text(encoding="utf-8"))
            _msyn = _prov.get("market_synthetic_rows") or {}
            if (
                int(_prov.get("macro_synthetic_rows", 0) or 0) > 0
                or int(_prov.get("panel_total_synthetic_rows", 0) or 0) > 0
                or any(int(_msyn.get(m, 0) or 0) > 0 for m in req_keys)
            ):
                real_missing = True
        except Exception:
            pass

    shadow_pipe = None
    if real_missing:
        fix_dir = tmp_path / "shadow_cache_fixture"
        fix_dir.mkdir(parents=True, exist_ok=True)
        idx = pd.bdate_range("2007-05-01", "2026-08-31")
        n = len(idx)
        macro_df = pd.DataFrame(
            {
                "vix": np.full(n, 18.0),
                "us10y": np.full(n, 3.8),
                "usdkrw": np.full(n, 1320.0),
                "wti": np.full(n, 70.0),
                "sox": np.linspace(1500.0, 4500.0, n),
                "vix_change": np.zeros(n),
                "us10y_change": np.zeros(n),
                "usdkrw_change": np.zeros(n),
                "wti_change": np.zeros(n),
                "sox_change": np.full(n, 0.0005),
                "VIX": np.full(n, 18.0),
                "US10Y": np.full(n, 3.8),
                "USDKRW": np.full(n, 1320.0),
                "WTI": np.full(n, 70.0),
                "SOX": np.linspace(1500.0, 4500.0, n),
                "us3m": np.full(n, 4.0),
                "us5y": np.full(n, 3.9),
                "us30y": np.full(n, 4.2),
                "dxy": np.full(n, 102.0),
                "copper": np.full(n, 4.0),
                "gold_macro": np.full(n, 2200.0),
                "tips_fund": np.full(n, 108.0),
                "nom_bond_fund": np.full(n, 98.0),
                "vix3m": np.full(n, 20.0),
                "yield_curve_10y3m": np.full(n, -0.2),
                "yield_curve_10y5y": np.full(n, -0.1),
                "copper_gold_ratio": np.full(n, 1.8),
                "tips_nom_ratio": np.full(n, 110.2),
                "vix_term_ratio": np.full(n, 1.11),
            },
            index=idx,
        )
        macro_df.to_parquet(fix_dir / "macro_series.parquet")
        macro_df.to_parquet(fix_dir / "macro_extended_series.parquet")
        for i_k, m_key in enumerate(req_keys):
            rng = np.random.default_rng(100 + i_k)
            rets = rng.normal(0.0004, 0.009, size=n)
            closes = 100.0 * np.cumprod(1.0 + rets)
            pdf = pd.DataFrame(
                {
                    "Open": closes * 0.999,
                    "High": closes * 1.005,
                    "Low": closes * 0.995,
                    "Close": closes,
                    "Volume": np.full(n, 1_000_000.0),
                    "open": closes * 0.999,
                    "high": closes * 1.005,
                    "low": closes * 0.995,
                    "close": closes,
                    "volume": np.full(n, 1_000_000.0),
                    "return_1d": rets,
                    "return_5d": pd.Series(closes, index=idx).pct_change(5).fillna(0.0).to_numpy(),
                    "return_20d": pd.Series(closes, index=idx).pct_change(20).fillna(0.0).to_numpy(),
                    "vix": macro_df["vix"].to_numpy(),
                    "us10y": macro_df["us10y"].to_numpy(),
                    "usdkrw": macro_df["usdkrw"].to_numpy(),
                    "wti": macro_df["wti"].to_numpy(),
                    "sox": macro_df["sox"].to_numpy(),
                },
                index=idx,
            )
            pdf["close_lag1"] = pdf["Close"].shift(1).bfill()
            pdf["open_lag1"] = pdf["Open"].shift(1).bfill()
            pdf["high_lag1"] = pdf["High"].shift(1).bfill()
            pdf["low_lag1"] = pdf["Low"].shift(1).bfill()
            pdf["volume_lag1"] = pdf["Volume"].shift(1).bfill()
            pdf["return_lag1"] = pdf["return_1d"].shift(1).fillna(0.0)
            pdf["return_5d_lag1"] = pdf["return_5d"].shift(1).fillna(0.0)
            pdf["return_20d_lag1"] = pdf["return_20d"].shift(1).fillna(0.0)
            pdf["volatility_20d_lag1"] = pdf["return_lag1"].rolling(20, min_periods=5).std().fillna(0.12) * np.sqrt(252.0)
            pdf["momentum_20d_lag1"] = pdf["return_20d_lag1"]
            pdf.to_parquet(fix_dir / f"{m_key.lower()}_panel.parquet")
        (fix_dir / "cache_provenance.json").write_text(
            json.dumps(
                {
                    "macro_synthetic_rows": 0,
                    "panel_synthetic_rows": 0,
                    "panel_total_synthetic_rows": 0,
                    "market_synthetic_rows": {m: 0 for m in req_keys},
                }
            ),
            encoding="utf-8",
        )
        shadow_pipe = HistoricalDataPipeline(cache_dir=str(fix_dir), use_cache=True, auto_download=False)

    snap_path = tmp_path / "snap.json"
    db_path = tmp_path / "shadow.db"
    snap = run_novel_shadow_allocation(
        preset="NOVEL_ASSET_CLASS_PLUS",
        mode="SHADOW_ONLY",
        db_path=db_path,
        snapshot_path=snap_path,
        pipe=shadow_pipe,
        allow_download=False,
    )
    by_sym = {t["symbol"]: t for t in snap["tickets"]}
    assert by_sym["SPY"]["close_price_usd"] is None
    assert by_sym["SPY"]["price_source"] == "UNAVAILABLE_EXECUTION_TICKER_PRICE"
    assert by_sym["SPY"]["signal_series_level"] is not None
    if by_sym["SPY"]["delta_weight"] > 0.005:
        assert by_sym["SPY"]["action"] == "BLOCKED"
        assert by_sym["SPY"]["order_status"] == "ORDER_BLOCKED_MISSING_EXEC_PRICE"

    snap2 = run_novel_shadow_allocation(
        preset="NOVEL_ASSET_CLASS_PLUS",
        mode="SHADOW_ONLY",
        db_path=tmp_path / "shadow2.db",
        snapshot_path=tmp_path / "snap2.json",
        pipe=shadow_pipe,
        allow_download=False,
        exec_prices={"SPY": 650.25},
    )
    by_sym2 = {t["symbol"]: t for t in snap2["tickets"]}
    assert by_sym2["SPY"]["close_price_usd"] == 650.25
    assert by_sym2["SPY"]["price_source"] == "EXEC_PRICE_OVERRIDE"
    assert by_sym2["SPY"]["action"] != "BLOCKED"


def test_gate4_unit_fix_and_unverified_fail_closed_and_gate8_honest() -> None:
    gk = OMSSafetyGatekeeper()
    # Normal +0.5% percent-scale move must NOT be rejected as +/-30% limit lock
    assert gk.check_circuit_breaker_gate("005930", 0.5) is True
    assert gk.check_circuit_breaker_gate("005930", 0.298) is False
    assert gk.check_circuit_breaker_gate("005930", -0.30) is False
    assert gk.check_circuit_breaker_gate("005930", 29.8) is False
    assert gk.check_circuit_breaker_gate("005930", 0.5, is_decimal=True) is False
    assert gk.check_circuit_breaker_gate("005930", 0.5, is_decimal=False) is True

    # Missing ADV must fail Gate 6
    res_no_adv = gk.evaluate_12_safety_gates(
        {"symbol": "005930", "price": 70000.0, "quantity": 10, "weight": 0.02, "action": "BUY"},
        context={"total_equity": 100_000_000.0, "available_cash": 100_000_000.0},
    )
    assert res_no_adv["all_passed"] is False
    assert 6 in res_no_adv["failed_gates"]
    assert "adv" in res_no_adv["unverified_inputs"]

    # Explicit fail_closed_unverified rejects missing telemetry
    res_strict = gk.evaluate_12_safety_gates(
        {"symbol": "005930", "price": 70000.0, "quantity": 10, "weight": 0.02, "adv": 1_000_000.0, "action": "BUY"},
        context={"total_equity": 100_000_000.0, "available_cash": 100_000_000.0, "fail_closed_unverified": True},
    )
    assert res_strict["all_passed"] is False
    assert res_strict["unverified_inputs_rejected"] is True
    assert any(r.startswith("UNVERIFIED_TELEMETRY:") for r in res_strict["rejection_reasons"])

    # Gate 8 never fabricates DISPATCHED without placing an order
    prop = gk.dispatch_synthetic_inverse_hedge(market="US", hedge_ratio=0.20)
    assert prop["dispatched"] is False
    assert prop["status"] == "PROPOSED_NOT_DISPATCHED"
    assert prop["ticker"] == "PSQ"


def test_kill_switch_state_path_and_force_liquidate_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "trading_system" not in str(kill_switch.KILL_SWITCH_FILE)
    assert "trading_system" not in str(kill_switch.STATE_FILE)
    ks_state_path = REPO_ROOT / "kill_switch_state.json"
    if ks_state_path.is_file():
        ks_state = json.loads(ks_state_path.read_text(encoding="utf-8"))
        assert "trading_system" not in ks_state.get("file", "")

    monkeypatch.setenv("KILL_SWITCH", "1")
    assert kill_switch.is_order_blocked(side="BUY", force_liquidate=False) is True
    assert kill_switch.is_order_blocked(side="BUY", force_liquidate=True) is True
    assert kill_switch.is_order_blocked(side="SELL", force_liquidate=False) is True
    assert kill_switch.is_order_blocked(side="SELL", force_liquidate=True) is False


def test_oms_safe_haven_allowlist_no_upsize_unique_ids_and_unpriced_fx(tmp_path: Path) -> None:
    db_path = str(tmp_path / "oms_phase0.db")
    oms = ExecutionOMSEngine(db_path=db_path, initial_capital=100_000_000.0)

    # Spoofed is_safe_haven=True on an arbitrary equity (NVDA) must be rejected in SEVERE crisis
    plans_spoof = oms.generate_order_plan(
        top_predictions=[
            {
                "symbol": "NVDA",
                "market": "NASDAQ",
                "asset_class": "EQUITY_DM",
                "is_safe_haven": True,
                "close_price": 150.0,
                "action": "BUY",
                "adv_shares": 50_000_000.0,
            }
        ],
        portfolio_weights={"NVDA": 0.03},
        total_capital=100_000_000.0,
        crisis_level="SEVERE",
        regime_label="CRISIS",
        use_leland_buffer=False,
    )
    assert plans_spoof == []

    # Real SSOT safe-haven (BIL) with sub-1% weight must NOT be upsized to 1%
    plans_sh = oms.generate_order_plan(
        top_predictions=[
            {
                "symbol": "BIL",
                "market": "SP500",
                "asset_class": "RATES_SHORT",
                "is_safe_haven": True,
                "close_price": 91.5,
                "action": "BUY",
                "adv_shares": 10_000_000.0,
            }
        ],
        portfolio_weights={"BIL": 0.004},
        total_capital=100_000_000.0,
        crisis_level="SEVERE",
        regime_label="CRISIS",
        exposure_scaled=True,
        use_leland_buffer=False,
        usdkrw_rate=1380.0,
    )
    assert len(plans_sh) == 1
    assert plans_sh[0]["target_weight"] <= 0.004 + 1e-6

    # Call 2 increases target to 0.008 so netting leaves a positive delta; must get unique UUID order_id
    plans_sh2 = oms.generate_order_plan(
        top_predictions=[
            {
                "symbol": "BIL",
                "market": "SP500",
                "asset_class": "RATES_SHORT",
                "is_safe_haven": True,
                "close_price": 91.5,
                "action": "BUY",
                "adv_shares": 10_000_000.0,
            }
        ],
        portfolio_weights={"BIL": 0.008},
        total_capital=100_000_000.0,
        crisis_level="SEVERE",
        regime_label="CRISIS",
        exposure_scaled=True,
        use_leland_buffer=False,
        usdkrw_rate=1380.0,
    )
    assert len(plans_sh2) == 1
    assert plans_sh2[0]["order_id"] != plans_sh[0]["order_id"]

    # log_fill enforces UTC + idempotency
    res1 = oms.log_fill(
        order_id=plans_sh[0]["order_id"],
        symbol="BIL",
        side="BUY",
        fill_price=91.5,
        fill_quantity=1,
        expected_price=91.5,
        slippage_bps=0.0,
        market="SP500",
        fill_id="F_UNIQ_1",
        fx_rate=1380.0,
        currency="USD",
    )
    res2 = oms.log_fill(
        order_id=plans_sh[0]["order_id"],
        symbol="BIL",
        side="BUY",
        fill_price=91.5,
        fill_quantity=1,
        expected_price=91.5,
        slippage_bps=0.0,
        market="SP500",
        fill_id="F_UNIQ_1",
        fx_rate=1380.0,
        currency="USD",
    )
    assert res1["duplicate"] is False
    assert res2["duplicate"] is True

    # Unpriced non-KRW/non-USD historical fill (JPY without fx_rate) must fail closed
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO order_plans (order_id, symbol, name, market, action, target_weight, target_amount, target_price, quantity, execution_strategy, slice_count, sleeve_type, status, created_at, account_id, currency, fx_rate) "
        "VALUES ('ORD_JPY_BAD', '7203.T', 'Toyota', 'JP', 'BUY', 0.01, 100000, 2500, 10, 'DIRECT', 1, 'FAST', 'PENDING', '2026-01-01 00:00:00', 'DEFAULT_ACCOUNT', 'JPY', NULL)"
    )
    conn.commit()
    conn.close()
    with pytest.raises(ValueError, match="Unpriced FX"):
        oms.generate_order_plan(
            top_predictions=[{"symbol": "005930", "market": "KOSPI", "close_price": 70000.0, "action": "BUY", "adv_shares": 10_000_000.0}],
            portfolio_weights={"005930": 0.02},
            total_capital=100_000_000.0,
            use_leland_buffer=False,
        )


def test_kill_switch_oms_force_liquidate_blocks_buy_permits_sell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    oms = ExecutionOMSEngine(db_path=str(tmp_path / "ks_oms.db"), initial_capital=100_000_000.0)
    monkeypatch.setenv("KILL_SWITCH", "1")

    blocked = oms.generate_order_plan(
        top_predictions=[{"symbol": "005930", "market": "KOSPI", "close_price": 70000.0, "action": "BUY", "adv_shares": 10_000_000.0}],
        portfolio_weights={"005930": 0.02},
        force_liquidate=True,
        use_leland_buffer=False,
    )
    assert blocked == []

    allowed_sell = oms.generate_order_plan(
        top_predictions=[{"symbol": "005930", "market": "KOSPI", "close_price": 70000.0, "action": "SELL", "adv_shares": 10_000_000.0}],
        portfolio_weights={"005930": 0.0},
        current_holdings={"005930": 0.02},
        force_liquidate=True,
        use_leland_buffer=False,
    )
    assert len(allowed_sell) == 1
    assert allowed_sell[0]["action"] == "SELL"


def test_quarantined_benchmark_archived_and_legacy_calibrator_disabled() -> None:
    tomb = json.loads((REPO_ROOT / "benchmarks" / "30year" / "status.json").read_text(encoding="utf-8"))
    assert tomb["status"] == "QUARANTINED"
    assert tomb["verified"] is False
    assert "metrics" not in tomb
    assert (REPO_ROOT / "benchmarks" / "archived_quarantined" / "30year" / "status.json").is_file()
    assert not (REPO_ROOT / "benchmarks" / "30year" / "report.md").exists()

    rp_src = (REPO_ROOT / "src" / "run_pipeline.py").read_text(encoding="utf-8")
    assert rp_src.count('ENABLE_LEGACY_ISOTONIC_CALIBRATION", "false"') >= 2
