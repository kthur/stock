"""Regression tests for V6 follow-through:
- Live portfolio_oms_stage.py passes non_tradable_symbols & suppresses forced sale / trailing stop for unpriced/halted/missing-FX holdings
- End-to-end halt -> resume -> partial fill -> cancel remainder proof
- Target diff classification (RANK_SELECTION_CHANGE vs WEIGHT_ONLY_CHANGE) and LOYO calculation
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

from scripts.research_return_improvement.v6_followthrough import (
    classify_target_diff,
    compute_loyo_table,
    run_halt_resume_partial_proof,
)


def test_classify_target_diff_and_loyo() -> None:
    stocks = {"AAPL", "MSFT", "NVDA"}
    assert classify_target_diff({"AAPL": 0.05}, {"AAPL": 0.05}, stocks)["change_kind"] == "NO_CHANGE"
    w_only = classify_target_diff({"AAPL": 0.05, "MSFT": 0.05}, {"AAPL": 0.06, "MSFT": 0.04}, stocks)
    assert w_only["change_kind"] == "WEIGHT_ONLY_CHANGE"
    assert w_only["max_weight_diff_pct"] == 1.0
    r_chg = classify_target_diff({"AAPL": 0.05, "MSFT": 0.05}, {"AAPL": 0.05, "NVDA": 0.05}, stocks)
    assert r_chg["change_kind"] == "RANK_SELECTION_CHANGE"
    assert r_chg["added_tickers"] == "NVDA"
    assert r_chg["dropped_tickers"] == "MSFT"

    dates = pd.bdate_range("2006-01-02", "2025-12-31")
    cand = pd.Series(0.0005, index=dates)
    base = pd.Series(0.0004, index=dates)
    loyo = compute_loyo_table(cand, base)
    assert len(loyo) == 20
    assert (loyo["delta_r3_minus_a00_pp"] > 0).all()


def test_halt_resume_partial_fill_cancel_proof(tmp_path: Path) -> None:
    proof = run_halt_resume_partial_proof(tmp_path / "hrp")
    assert proof["all_ok"] is True
    assert proof["replay_halt_stale_days"] == 2
    assert proof["replay_blocked_fills"] == 0
    assert proof["halt_day_orders_generated"] == 0
    assert proof["resume_cancel_status"] == "PARTIALLY_FILLED_CANCELLED"
    assert proof["reconcile_passed"] is True
    assert proof["reconcile_diff_krw"] == 0.0
    assert proof["reconcile_qty_mismatches"] == 0


def test_portfolio_oms_stage_passes_non_tradable_and_blocks_forced_sale(tmp_path: Path) -> None:
    from src.pipeline.portfolio_oms_stage import run_portfolio_and_oms_stage

    cfg = SimpleNamespace(
        portfolio_capital_krw=100_000_000.0,
        max_gross_leverage=1.45,
        account_id="LIVE_TEST_ACC",
    )
    ens_df = pd.DataFrame([
        {"symbol": "AAPL", "market": "SP500", "currency": "USD", "close_price": 200.0, "portfolio_weight": 0.04, "ensemble_expected_return": 0.05},
        {"symbol": "MSFT", "market": "SP500", "currency": "USD", "close_price": 300.0, "portfolio_weight": 0.04, "ensemble_expected_return": 0.04},
        {"symbol": "BAD_PX", "market": "SP500", "currency": "USD", "close_price": np.nan, "portfolio_weight": 0.03, "ensemble_expected_return": 0.03},
        {"symbol": "THIRD_FX_HOLD", "market": "JAPAN_TSE", "currency": "JPY", "close_price": 100.0, "portfolio_weight": 0.0, "ensemble_expected_return": 0.01},
    ])
    infer_dict = {
        "AAPL": pd.DataFrame({"Close": [199.0, 200.0]}),
        "MSFT": pd.DataFrame({"Close": [299.0, 300.0]}),
        "NORM_EXIT": pd.DataFrame({"Close": [50_000.0, 50_000.0]}),
        "HALTED_HOLD": pd.DataFrame({"Close": [10_000.0, np.nan]}),
        "THIRD_FX_HOLD": pd.DataFrame({"Close": [100.0, 100.0]}),
    }
    captured: dict = {}

    class _FakeOMS:
        account_id = "LIVE_TEST_ACC"

        def __init__(self, **_kw):
            pass

        def get_account_holdings_snapshot(self, **_kw):
            return {
                "ok": True,
                "nav": 100_000_000.0,
                "available_cash": 50_000_000.0,
                "as_of": "2026-12-23 15:30:00",
                "holdings": {
                    "NORM_EXIT": {"weight": 0.02, "shares": 40, "current_price": 50_000.0},
                    "HALTED_HOLD": {"weight": 0.02, "shares": 100, "current_price": 10_000.0},
                    "THIRD_FX_HOLD": {"weight": 0.01, "shares": 10, "current_price": 100.0},
                },
            }

        def get_current_holdings_from_db(self):
            return {}

        def get_current_holdings_details_from_db(self):
            return {
                "NORM_EXIT": {"weight": 0.02, "shares": 40, "current_price": 50_000.0},
                "HALTED_HOLD": {"weight": 0.02, "shares": 100, "current_price": 10_000.0},
                "THIRD_FX_HOLD": {"weight": 0.01, "shares": 10, "current_price": 100.0},
            }

        def generate_order_plan(self, top_picks_dicts, weight_dict, **kw):
            captured["top_picks"] = list(top_picks_dicts)
            captured["non_tradable"] = set(kw.get("non_tradable_symbols") or ())
            return []

        def calculate_trailing_stop_plan(self, current_holdings, **_kw):
            captured["trailing_syms"] = set(current_holdings.keys())
            return []

    fake_alloc = MagicMock()
    fake_alloc.allocate.return_value = pd.DataFrame([
        {"symbol": "AAPL", "weight": 0.04},
        {"symbol": "MSFT", "weight": 0.04},
        {"symbol": "BAD_PX", "weight": 0.03},
    ])
    fake_db = tmp_path / "trade_logs.db"
    fake_db.write_bytes(b"")

    with (
        patch("src.execution.oms_engine.ExecutionOMSEngine", _FakeOMS),
        patch("src.risk.unified_portfolio_allocator.UnifiedPortfolioAllocator", return_value=fake_alloc),
        patch("src.pipeline.portfolio_oms_stage.MarketRegimeDetector") as mock_det,
    ):
        mock_det.return_value.classify_4q_macro_regime.return_value = {"dominant_quadrant": "Q1"}
        run_portfolio_and_oms_stage(
            ensemble_df_merged=ens_df,
            infer_data_dict=infer_dict,
            cfg=cfg,
            usdkrw_report=1350.0,
            current_2d_regime="BULL_LOW_VOL",
            current_2d_regime_probs={},
            max_alloc=1.0,
            _trade_db_path=str(fake_db),
            crisis_lvl=None,
            indicator_infer=pd.DataFrame(),
            strict_order_fx=False,
        )

    assert "HALTED_HOLD" in captured["non_tradable"]
    assert "BAD_PX" in captured["non_tradable"]
    assert "THIRD_FX_HOLD" in captured["non_tradable"]
    assert "NORM_EXIT" not in captured["non_tradable"]
    pick_syms = {p["symbol"] for p in captured["top_picks"]}
    assert "NORM_EXIT" in pick_syms
    assert "HALTED_HOLD" not in pick_syms
    assert "HALTED_HOLD" not in captured["trailing_syms"]
    assert "THIRD_FX_HOLD" not in captured["trailing_syms"]
    assert "NORM_EXIT" in captured["trailing_syms"]
