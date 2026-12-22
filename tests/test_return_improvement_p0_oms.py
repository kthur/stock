"""Regression tests for Follow-Up Code Review P0-1 (OMS Ledger) and P0-2 (Crisis & 12-Gate Enforcement)."""

from __future__ import annotations

import sqlite3
from unittest.mock import patch

import pytest

from src.execution.oms_engine import ExecutionOMSEngine
from src.pipeline.portfolio_oms_stage import run_portfolio_and_oms_stage


def _seed_order(
    oms: ExecutionOMSEngine,
    order_id: str,
    symbol: str,
    action: str,
    qty: int,
    price: float,
    *,
    account_id: str = "DEFAULT_ACCOUNT",
    market: str = "KOSPI",
    status: str = "PENDING",
    target_weight: float = 0.05,
    created_at: str = "2026-06-09 09:00:00",
) -> None:
    conn = oms._get_conn()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO order_plans
            (order_id, symbol, name, market, action, target_weight, target_amount, target_price,
             quantity, execution_strategy, slice_count, sleeve_type, status, created_at, account_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'DIRECT', 1, 'CORE', ?, ?, ?)
            """,
            (
                order_id,
                symbol,
                symbol,
                market,
                action,
                target_weight,
                qty * price,
                price,
                qty,
                status,
                created_at,
                account_id,
            ),
        )
        conn.commit()
    finally:
        if oms.db_path != ":memory:":
            conn.close()


class TestP01HoldingsLedgerSeparation:
    """Review §2: order plans and executed holdings must remain strictly separated."""

    def test_pending_buy_not_counted_as_held(self, tmp_path):
        oms = ExecutionOMSEngine(db_path=str(tmp_path / "oms.db"))
        _seed_order(oms, "ORD_PEND", "005930", "BUY", 100, 50_000.0, status="PENDING")
        snap = oms.get_account_holdings_snapshot(
            prices={"005930": 50_000.0}, nav=100_000_000.0, as_of="2026-06-10 15:30:00"
        )
        assert snap["ok"] is True
        assert "005930" not in snap["holdings"]
        assert snap["reserved_buy_qty"]["005930"] == 100
        assert oms.get_current_holdings_from_db(prices={"005930": 50_000.0}, nav=100_000_000.0) == {}
        assert oms.get_current_holdings_details_from_db(prices={"005930": 50_000.0}, nav=100_000_000.0) == {}

    def test_buy_100_then_sell_40_leaves_60_and_recomputes_weight(self, tmp_path):
        oms = ExecutionOMSEngine(db_path=str(tmp_path / "oms.db"))
        _seed_order(oms, "ORD_B100", "005930", "BUY", 100, 50_000.0, target_weight=0.05)
        oms.record_execution(
            "ORD_B100", "005930", 50_000.0, 50_000.0, 100,
            fill_id="F1", executed_at="2026-06-09 10:00:00",
        )
        _seed_order(oms, "ORD_S40", "005930", "SELL", 40, 60_000.0, target_weight=0.03)
        oms.record_execution(
            "ORD_S40", "005930", 60_000.0, 60_000.0, 40,
            fill_id="F2", executed_at="2026-06-10 10:00:00",
        )
        snap = oms.get_account_holdings_snapshot(
            prices={"005930": 60_000.0}, nav=100_000_000.0, as_of="2026-06-15 15:30:00"
        )
        assert snap["holdings"]["005930"]["quantity"] == 60
        assert snap["holdings"]["005930"]["weight"] == pytest.approx((60 * 60_000.0) / 100_000_000.0, rel=1e-5)
        assert snap["holdings"]["005930"]["days_held"] == 6  # as_of minus first_fill_at, never wall-clock

        w_map = oms.get_current_holdings_from_db(
            prices={"005930": 60_000.0}, nav=100_000_000.0, as_of="2026-06-15 15:30:00"
        )
        d_map = oms.get_current_holdings_details_from_db(
            prices={"005930": 60_000.0}, nav=100_000_000.0, as_of="2026-06-15 15:30:00"
        )
        assert w_map["005930"] == pytest.approx(0.036, rel=1e-5)
        assert d_map["005930"]["quantity"] == 60

        # Target 60 shares -> 0 orders; target 75 shares -> 15-share BUY
        pred = [{"symbol": "005930", "market": "KOSPI", "close_price": 60_000.0}]
        no_ord = oms.generate_order_plan(
            pred, {"005930": (60 * 60_000.0) / 100_000_000.0},
            total_capital=100_000_000.0, current_holdings=d_map, use_leland_buffer=False,
        )
        assert no_ord == []

        buy_15 = oms.generate_order_plan(
            pred, {"005930": (75 * 60_000.0) / 100_000_000.0},
            total_capital=100_000_000.0, current_holdings=d_map, use_leland_buffer=False,
        )
        assert len(buy_15) == 1
        assert buy_15[0]["action"] == "BUY"
        assert buy_15[0]["quantity"] == 15

    def test_partial_fills_exact_status_and_cancel_remainder(self, tmp_path):
        db = tmp_path / "oms_partial.db"
        oms = ExecutionOMSEngine(db_path=str(db))
        # 5 ordered / 1 filled must stay PARTIALLY_FILLED (old <98% and rem > 5 bug fixed)
        _seed_order(oms, "ORD_5", "AAPL", "BUY", 5, 200.0, market="NASDAQ")
        res5 = oms.record_execution("ORD_5", "AAPL", 200.0, 200.0, 1, fill_id="A1", executed_at="2026-06-09 10:00:00")
        assert res5["status"] == "PARTIALLY_FILLED"

        # 100 ordered / 50 filled -> 50 held, 50 reserved
        _seed_order(oms, "ORD_100", "MSFT", "BUY", 100, 300.0, market="NASDAQ")
        res100 = oms.record_execution("ORD_100", "MSFT", 300.0, 300.0, 50, fill_id="M1", executed_at="2026-06-09 10:00:00")
        assert res100["status"] == "PARTIALLY_FILLED"

        snap = oms.get_account_holdings_snapshot(nav=100_000_000.0)
        assert snap["holdings"]["AAPL"]["quantity"] == 1
        assert snap["reserved_buy_qty"]["AAPL"] == 4
        assert snap["holdings"]["MSFT"]["quantity"] == 50
        assert snap["reserved_buy_qty"]["MSFT"] == 50

        # Cancel remaining 50 of MSFT; keep 50 held and release reservation
        cancel_res = oms.cancel_order("ORD_100", reason="EOD_EXPIRE")
        assert cancel_res["status"] == "PARTIALLY_FILLED_CANCELLED"
        assert cancel_res["cancelled_qty"] == 50
        snap_after = oms.get_account_holdings_snapshot(nav=100_000_000.0)
        assert snap_after["holdings"]["MSFT"]["quantity"] == 50
        assert "MSFT" not in snap_after["reserved_buy_qty"]

        # Restart from disk -> exact state preserved
        oms_reloaded = ExecutionOMSEngine(db_path=str(db))
        snap_reload = oms_reloaded.get_account_holdings_snapshot(nav=100_000_000.0)
        assert snap_reload["holdings"]["AAPL"]["quantity"] == 1
        assert snap_reload["holdings"]["MSFT"]["quantity"] == 50

    def test_idempotency_validation_multi_account_same_ts_and_full_sell(self, tmp_path):
        oms = ExecutionOMSEngine(db_path=str(tmp_path / "oms_edge.db"))
        _seed_order(oms, "ORD_A1", "AAPL", "BUY", 15, 200.0, account_id="ACC_1", market="NASDAQ", created_at="2026-06-09 09:30:00")
        _seed_order(oms, "ORD_A2", "AAPL", "BUY", 20, 200.0, account_id="ACC_2", market="NASDAQ", created_at="2026-06-09 09:30:00")

        r1 = oms.record_execution("ORD_A1", "AAPL", 200.0, 200.0, 15, account_id="ACC_1", fill_id="DUP1", executed_at="2026-06-09 10:00:00")
        r1_dup = oms.record_execution("ORD_A1", "AAPL", 200.0, 200.0, 15, account_id="ACC_1", fill_id="DUP1", executed_at="2026-06-09 10:00:00")
        assert r1["duplicate"] is False
        assert r1_dup["duplicate"] is True

        # Same fill_id across different account is independent
        r2 = oms.record_execution("ORD_A2", "AAPL", 200.0, 200.0, 20, account_id="ACC_2", fill_id="DUP1", executed_at="2026-06-09 10:00:00")
        assert r2["duplicate"] is False

        # Validation failures: unknown order, wrong symbol, wrong side, non-positive qty, overfill
        with pytest.raises(ValueError, match="Unknown order_id"):
            oms.record_execution("NO_SUCH", "AAPL", 200.0, 200.0, 1)
        with pytest.raises(ValueError, match="Symbol mismatch"):
            oms.record_execution("ORD_A1", "MSFT", 200.0, 200.0, 1, account_id="ACC_1")
        with pytest.raises(ValueError, match="Side mismatch"):
            oms.record_execution("ORD_A1", "AAPL", 200.0, 200.0, 1, account_id="ACC_1", side="SELL")
        with pytest.raises(ValueError, match="Overfill"):
            oms.record_execution("ORD_A1", "AAPL", 200.0, 200.0, 1, account_id="ACC_1", fill_id="OVER1")

        # Review §5.2 AAPL path: buy 15 -> sell 6 -> 9 held; then sell 9 -> 0 held
        _seed_order(oms, "ORD_S6", "AAPL", "SELL", 6, 205.0, account_id="ACC_1", market="NASDAQ")
        oms.record_execution("ORD_S6", "AAPL", 205.0, 205.0, 6, account_id="ACC_1", fill_id="S6", executed_at="2026-06-23 10:00:00")
        assert oms.get_account_holdings_snapshot(account_id="ACC_1")["holdings"]["AAPL"]["quantity"] == 9
        assert oms.get_account_holdings_snapshot(account_id="ACC_2")["holdings"]["AAPL"]["quantity"] == 20

        _seed_order(oms, "ORD_S9", "AAPL", "SELL", 9, 210.0, account_id="ACC_1", market="NASDAQ")
        oms.record_execution("ORD_S9", "AAPL", 210.0, 210.0, 9, account_id="ACC_1", fill_id="S9", executed_at="2026-07-07 10:00:00")
        assert "AAPL" not in oms.get_account_holdings_snapshot(account_id="ACC_1")["holdings"]
        assert oms.get_account_holdings_snapshot(account_id="ACC_2")["holdings"]["AAPL"]["quantity"] == 20

    def test_same_timestamp_two_fills_and_fail_closed_on_db_error(self, tmp_path):
        db = tmp_path / "oms_fail.db"
        oms = ExecutionOMSEngine(db_path=str(db))
        _seed_order(oms, "ORD_T1", "005930", "BUY", 10, 50_000.0)
        _seed_order(oms, "ORD_T2", "005930", "BUY", 5, 52_000.0)
        oms.record_execution("ORD_T1", "005930", 50_000.0, 50_000.0, 10, fill_id="T1", executed_at="2026-06-09 10:00:00")
        oms.record_execution("ORD_T2", "005930", 52_000.0, 52_000.0, 5, fill_id="T2", executed_at="2026-06-09 10:00:00")
        snap = oms.get_account_holdings_snapshot()
        assert snap["holdings"]["005930"]["quantity"] == 15

        # Fail-closed when DB query raises
        with patch.object(oms, "_get_conn", side_effect=sqlite3.OperationalError("db locked")):
            bad_snap = oms.get_account_holdings_snapshot()
        assert bad_snap["ok"] is False
        assert "db locked" in bad_snap["error"]


class TestP02CrisisGatingAndPreSaveSafetyGates:
    """Review §3: SEVERE entry block decoupled from exposure_scaled + per-tranche 12-gate enforcement."""

    def test_severe_blocks_equity_buy_even_when_crisis_already_applied(self, tmp_path):
        oms = ExecutionOMSEngine(db_path=str(tmp_path / "oms_sev.db"))
        preds = [{
            "symbol": "005930",
            "market": "KOSPI",
            "close_price": 50_000.0,
            "target_price": 50_000.0,
            "expected_return": 0.05,
            "short_term_reversal": 0.0,  # Key-only existence must NOT bypass SEVERE
        }]
        plans = oms.generate_order_plan(
            preds, {"005930": 0.04},
            total_capital=100_000_000.0,
            crisis_level="SEVERE",
            use_leland_buffer=False,
            crisis_already_applied=True,
        )
        assert plans == []

    def test_severe_allows_sell_liquidation_and_safe_haven_within_cap(self, tmp_path):
        oms = ExecutionOMSEngine(db_path=str(tmp_path / "oms_sh.db"))
        preds = [
            {"symbol": "005930", "market": "KOSPI", "close_price": 50_000.0},
            {"symbol": "GLD", "market": "SP500", "close_price": 200.0, "asset_class": "SAFE_HAVEN_GOLD", "is_safe_haven": True},
        ]
        plans = oms.generate_order_plan(
            preds,
            {"005930": 0.0, "GLD": 0.04},
            total_capital=100_000_000.0,
            crisis_level="SEVERE",
            current_holdings={"005930": {"quantity": 100, "current_price": 50_000.0, "weight": 0.05}},
            use_leland_buffer=False,
            crisis_already_applied=True,
        )
        by_sym = {p["symbol"]: p for p in plans}
        assert by_sym["005930"]["action"] == "SELL"
        assert by_sym["005930"]["quantity"] == 100
        assert by_sym["GLD"]["action"] == "BUY"

    def test_normal_7pct_and_stale_quote_and_high_vpin_buy_rejected_and_audited(self, tmp_path):
        db = tmp_path / "oms_gates.db"
        oms = ExecutionOMSEngine(db_path=str(db))
        preds = [
            {"symbol": "005930", "market": "KOSPI", "close_price": 50_000.0, "quote_age_ms": 800.0},
            {"symbol": "000660", "market": "KOSPI", "close_price": 100_000.0, "vpin": 0.95},
        ]
        plans = oms.generate_order_plan(
            preds, {"005930": 0.07, "000660": 0.03}, total_capital=100_000_000.0, use_leland_buffer=False
        )
        assert plans == []
        conn = sqlite3.connect(str(db))
        audits = conn.execute("SELECT symbol, status, failed_gates FROM oms_gate_audit_logs").fetchall()
        pending = conn.execute("SELECT count(*) FROM order_plans WHERE status = 'PENDING'").fetchone()[0]
        conn.close()
        assert pending == 0
        assert len(audits) == 2

    def test_sequential_cash_reservation_approves_only_one_of_two_600k_buys_on_1m_cash(self, tmp_path):
        oms = ExecutionOMSEngine(db_path=str(tmp_path / "oms_cash.db"))
        preds = [
            {"symbol": "005930", "market": "KOSPI", "close_price": 50_000.0},
            {"symbol": "000660", "market": "KOSPI", "close_price": 50_000.0},
        ]
        plans = oms.generate_order_plan(
            preds,
            {"005930": 0.006, "000660": 0.006},
            total_capital=100_000_000.0,
            available_cash=1_000_000.0,
            use_leland_buffer=False,
        )
        assert len(plans) == 1
        assert plans[0]["order_amount"] <= 1_000_000.0

    def test_allocator_exception_does_not_emit_5pct_fallback_buys(self, tmp_path):
        import pandas as pd

        class _DummyConfig:
            DB_DIR = str(tmp_path)
            DATA_DIR = str(tmp_path)
            initial_capital = 100_000_000.0
            max_single_weight = 0.04
            max_gross_leverage = 1.0

        class _ExplodingAlloc:
            def __init__(self, **kwargs):
                pass

            def allocate(self, **kwargs):
                raise RuntimeError("boom allocator")

        df_ens = pd.DataFrame([
            {"symbol": "005930", "market": "KOSPI", "close_price": 50_000.0, "ensemble_score": 1.0, "expected_return": 0.05},
            {"symbol": "000660", "market": "KOSPI", "close_price": 100_000.0, "ensemble_score": 0.9, "expected_return": 0.04},
        ])
        with patch("src.risk.unified_portfolio_allocator.UnifiedPortfolioAllocator", _ExplodingAlloc):
            res = run_portfolio_and_oms_stage(
                cfg=_DummyConfig(),
                ensemble_df_merged=df_ens,
                infer_data_dict={},
                indicator_infer=None,
                current_2d_regime="BULL_LOW_VOL",
                current_2d_regime_probs=None,
                max_alloc=0.04,
                crisis_lvl="NORMAL",
                usdkrw_report=1350.0,
                _trade_db_path=str(tmp_path / "oms_stage.db"),
            )
        plans = res[5]
        assert plans == []
