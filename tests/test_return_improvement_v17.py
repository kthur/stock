"""Regression tests for V17 KRX delisted code fixes, OpenDART blocker honesty, and V17 artifacts."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from src.backtest.historical_stock_universe_pipeline import PointInTimeStockUniverse

ROOT = Path(__file__).resolve().parents[1]


def test_krx_delisted_metadata_fixes_001310_and_removes_misclassified_codes() -> None:
    reg = PointInTimeStockUniverse()
    # Verified: 001310 = 풍림산업 (delisted 2012-05-18), reference-only (not investable)
    m_pr = reg.get_listing_metadata("001310")
    assert m_pr is not None
    assert m_pr.name == "풍림산업"
    assert m_pr.investable is False
    assert str(m_pr.delisting_date.date()) == "2012-05-18"
    assert "001310" not in reg.get_all_symbols()
    # Verified: 001720 is 신영증권 (active), 038530 survived as 케이바이오랩스 (active)
    assert reg.get_listing_metadata("001720") is None
    assert reg.get_listing_metadata("038530") is None


def test_dart_fetcher_honestly_blocks_without_key() -> None:
    env = {k: v for k, v in os.environ.items() if k != "DART_API_KEY"}
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "scripts.research_return_improvement.v17_fetch_kr_dart_pit"],
        cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=30, check=False,
    )
    assert proc.returncode == 0
    assert "BLOCKED_MISSING_DART_API_KEY" in proc.stdout
    sm_path = ROOT / "scratch" / "return_improvement_v17" / "recovered_dart_pit" / "dart_recovery_summary.json"
    assert sm_path.is_file()
    sm = json.loads(sm_path.read_text(encoding="utf-8"))
    assert sm["status"] == "BLOCKED_MISSING_DART_API_KEY"
    assert sm["kr_target_count"] == 22


def test_w6_real_60d_reconciliation_if_present() -> None:
    cands = sorted((ROOT / "scratch" / "return_improvement_v17").glob("w6_real_60d_*/w6_real_60d_summary.csv"))
    if not cands:
        pytest.skip("Local V17 W6 real 60d CSV not present")
    df = pd.read_csv(cands[-1])
    assert len(df) == 4
    assert (df["max_bal_diff_krw"].abs() <= 1.0).all()
    assert (df["total_qty_mismatches"] == 0).all()


def test_macro_defer_switch_18_pre_diff_zero_if_present() -> None:
    cands = sorted((ROOT / "scratch" / "return_improvement_v17").glob("macro_defer_val_*/switch_18_macro_defer_b1.csv"))
    if not cands:
        pytest.skip("Local V17 switch-18 CSV not present")
    df = pd.read_csv(cands[-1])
    assert len(df) == 18
    assert (df["max_pre_diff"].abs() == 0.0).all()


def test_oms_full_liquidation_with_db_authoritative_holdings(tmp_path: Path) -> None:
    from src.execution.oms_engine import ExecutionOMSEngine

    oms = ExecutionOMSEngine(db_path=str(tmp_path / "liq.db"), initial_capital=10_000_000.0, account_id="LIQ_ACC")
    buy_plans = oms.generate_order_plan(
        [{"symbol": "AAPL", "market": "SP500", "currency": "USD", "fx_rate": 1400.0, "close_price": 200.0, "adv": 1e12}],
        {"AAPL": 0.04},
        total_capital=10_000_000.0, available_cash=10_000_000.0,
        as_of="2026-06-17 15:25:00", account_id="LIQ_ACC", use_leland_buffer=False, usdkrw_rate=1400.0,
    )
    assert len(buy_plans) == 1 and buy_plans[0]["action"] == "BUY"
    qty = int(buy_plans[0]["quantity"])
    oms.record_execution(
        buy_plans[0]["order_id"], "AAPL", 200.0, 200.0, qty,
        account_id="LIQ_ACC", fill_id="F1", side="BUY", executed_at="2026-06-17 15:26:00",
        fx_rate=1400.0, currency="USD",
    )
    # Rely on DB-authoritative holdings (`current_holdings=None`) and set target_weight=0.0!
    sell_plans = oms.generate_order_plan(
        [{"symbol": "AAPL", "market": "SP500", "currency": "USD", "fx_rate": 1400.0, "close_price": 200.0, "adv": 1e12}],
        {"AAPL": 0.0},
        total_capital=10_000_000.0, available_cash=9_000_000.0,
        as_of="2026-08-06 15:25:00", account_id="LIQ_ACC", use_leland_buffer=False, usdkrw_rate=1400.0,
    )
    assert len(sell_plans) == 1
    assert sell_plans[0]["action"] == "SELL"
    assert int(sell_plans[0]["quantity"]) == qty
