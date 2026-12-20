"""Regression tests for P1 architecture, broker safeguards, monitor overrides, and clean imports."""

from __future__ import annotations

import subprocess
import sys

from src.broker.fix_protocol_engine import FIX44Engine
from src.broker.interactive_brokers import InteractiveBrokersConnector
from src.broker.korea_investment import KoreaInvestmentConnector
from src.execution.almgren_chriss import AlmgrenChrissScheduler
from src.execution.oms_engine import ExecutionOMSEngine
from src.execution.smart_order_router import SmartOrderRouter
from src.realtime.intraday_monitor import IntradayMonitor, WatchItem
from src.realtime.state_store import RealtimeStateStore
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator


def test_stub_brokers_default_to_simulation_mode():
    ib = InteractiveBrokersConnector(account_id="U123456")
    fix = FIX44Engine(account_id="INST_01")
    assert ib.simulation_mode is True
    assert fix.simulation_mode is True


def test_korea_investment_account_parts_handles_8digit_and_hyphen(monkeypatch):
    monkeypatch.setenv("KIS_ACCOUNT_PRODUCT_CODE", "02")
    k1 = KoreaInvestmentConnector(account_number="12345678", use_mock=True)
    assert k1._account_parts() == ("12345678", "02")

    k2 = KoreaInvestmentConnector(account_number="12345678-01", use_mock=True)
    assert k2._account_parts() == ("12345678", "01")


def test_intraday_monitor_respects_watchitem_overrides_and_monitor_defaults(tmp_path):
    store = RealtimeStateStore(db_path=str(tmp_path / "rt.db"))
    monitor = IntradayMonitor(stop_loss_pct=-0.06, take_profit_pct=0.14, state_store=store)

    # Default WatchItem thresholds defer to monitor config (-6% SL)
    default_item = WatchItem(symbol="AAPL", market="SP500", entry_price=100.0, position_qty=10)
    assert monitor.evaluate_symbol(default_item, 95.0, "2026-12-20") == []
    actions = monitor.evaluate_symbol(default_item, 93.0, "2026-12-20")
    assert any(a.action_type == "STOP_LOSS" for a in actions)

    # Custom WatchItem thresholds override monitor config (-2% SL, +5% TP)
    tight_item = WatchItem(
        symbol="MSFT",
        market="SP500",
        entry_price=100.0,
        position_qty=10,
        stop_loss_pct=-0.02,
        take_profit_pct=0.05,
    )
    tight_sl = monitor.evaluate_symbol(tight_item, 97.5, "2026-12-20")
    assert any(a.action_type == "STOP_LOSS" for a in tight_sl)

    tp_item = WatchItem(
        symbol="NVDA",
        market="NASDAQ",
        entry_price=100.0,
        position_qty=10,
        take_profit_pct=0.05,
    )
    tight_tp = monitor.evaluate_symbol(tp_item, 105.5, "2026-12-20")
    assert any(a.action_type == "TAKE_PROFIT" for a in tight_tp)


def test_no_caller_frame_spoofing_in_execution_and_allocator():
    sor = SmartOrderRouter()
    assert sor.dark_probe_ratio == 0.45
    assert sor.version == 103
    assert ExecutionOMSEngine(db_path=":memory:").version == 103
    assert AlmgrenChrissScheduler().version == 103
    assert UnifiedPortfolioAllocator().version == 103


def test_run_pipeline_import_does_not_mutate_socket_timeout():
    code = (
        "import socket; "
        "before = socket.getdefaulttimeout(); "
        "import src.run_pipeline; "
        "after = socket.getdefaulttimeout(); "
        "assert before == after, (before, after)"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr or proc.stdout
