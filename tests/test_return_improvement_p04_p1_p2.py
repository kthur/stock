"""Unit & CI regression tests for tracked return-improvement research framework (P0-4, P1-1..P1-3, P2)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scripts.research_return_improvement.config import (
    ExperimentConfig,
    build_strategy_provenance_table,
)
from scripts.research_return_improvement.unified_ledger import (
    allocate_stock_weights_in_bucket,
    apply_delisting_settlements,
)
from scripts.research_return_improvement.week6_replay import run_fault_injection_checks
from src.backtest.historical_stock_universe_pipeline import MultiStockPanel, StockListingMetadata


def test_p11_delisting_terminal_loss_applies_once_with_no_duplicate() -> None:
    """Review §6.2: 100M NAV with 2% position delisting at 0% recovery -> 98M, 0 weight, 0 repeat loss."""
    holdings = np.array([0.50, 0.02], dtype=np.float64)  # [1 MA asset, 1 stock]
    delist_map = {0: (5, 0.0)}  # col_j=0 delists at bar 5 with 0% recovery
    settled = set()
    bkts = {"SP500": {"DEAD": 0.02}}

    drag5, evs5 = apply_delisting_settlements(5, holdings, 1, delist_map, settled, bkts, ["DEAD"])
    assert drag5 == pytest.approx(-0.02, abs=1e-12)
    assert holdings[1] == 0.0
    assert "DEAD" not in bkts["SP500"]
    assert len(evs5) == 1
    assert 100_000_000.0 * (1.0 + drag5) == pytest.approx(98_000_000.0, abs=1e-6)

    # Calling again on bar 5 or 6 produces 0.0 drag (no duplicate loss)
    drag_dup, evs_dup = apply_delisting_settlements(5, holdings, 1, delist_map, settled, bkts, ["DEAD"])
    assert drag_dup == 0.0 and evs_dup == []


def test_p04_fault_injection_catches_missed_fill_2krw_fee_dup_and_partial_cancel(tmp_path) -> None:
    """Review §5.2: fault injection must actually detect missed fill, 2 KRW fee drop, dup fill, partial cancel."""
    res = run_fault_injection_checks(tmp_path)
    assert res["missed_fill_detected"] is True
    assert res["fee_drop_2krw_detected"] is True
    assert res["fee_drop_diff_krw"] == 2.0
    assert res["duplicate_fill_idempotent"] is True
    assert res["partial_fill_cancel_ok"] is True
    assert res["all_faults_caught"] is True


def test_p2_exp_c_drops_incomplete_ticker_without_redistributing() -> None:
    """Review §9 Exp C: incomplete ticker's intended share stays in ETF shortfall (not given to peers)."""
    dates = pd.bdate_range("2025-01-02", periods=10)
    panel = MultiStockPanel(
        dates=dates,
        symbols=["AAA", "BBB", "CCC", "DDD"],
        price_tensor={},
        adv_matrix=pd.DataFrame(1e9, index=dates, columns=["AAA", "BBB", "CCC", "DDD"]),
        sector_map={"AAA": "Tech", "BBB": "Tech", "CCC": "Tech", "DDD": "Tech"},
        market_map={"AAA": "SP500", "BBB": "SP500", "CCC": "SP500", "DDD": "SP500"},
        fundamentals_panel={},
        delisting_registry={
            s: StockListingMetadata(symbol=s, name=s, market="SP500", sector="Tech", listing_date=pd.Timestamp("2000-01-01"), delisting_date=None)
            for s in ["AAA", "BBB", "CCC", "DDD"]
        },
        currency_map={s: "USD" for s in ["AAA", "BBB", "CCC", "DDD"]},
    )
    alphas = {"AAA": 0.90, "BBB": 0.85, "CCC": 0.80, "DDD": 0.70}
    w_full, sf_full = allocate_stock_weights_in_bucket(
        alphas, "SP500", 0.10, dates[-1], panel, {}, drop_incomplete_without_redistribute=False,
    )
    w_drop, sf_drop = allocate_stock_weights_in_bucket(
        alphas, "SP500", 0.10, dates[-1], panel, {},
        drop_incomplete_without_redistribute=True, history_ok_syms={"BBB", "CCC", "DDD"},
    )
    assert "AAA" in w_full and "AAA" not in w_drop
    # Peers' weights MUST NOT increase to absorb AAA's shortfall; shortfall increases by exactly AAA's share
    assert w_drop["BBB"] == pytest.approx(w_full["BBB"], abs=1e-5)
    assert (sf_drop - sf_full) == pytest.approx(w_full["AAA"], abs=1e-4)


def test_config_immutability_and_44_strategy_provenance() -> None:
    cfg = ExperimentConfig(candidate_id="TEST_CAND")
    assert cfg.shadow_only is True
    assert len(cfg.config_hash()) == 16
    with pytest.raises(Exception):
        cfg.substitution_fraction = 0.5  # type: ignore[misc]

    prov = build_strategy_provenance_table()
    assert len(prov) == 44
    types = {r["stock_bt_implementation_type"] for r in prov}
    assert "BACKTEST_PRICE_VOL_PROXY" in types
    assert "RULE_BASED_FACTOR" in types
    assert all(r["lookahead_check_status"] == "NOT_RUN" for r in prov)
