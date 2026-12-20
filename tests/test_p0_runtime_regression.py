"""Regression tests for P0 runtime, import, shadowing, and lint fixes."""

from __future__ import annotations

import sqlite3
import threading

import numpy as np

from src.data_layer.earnings_data import (
    _FALLBACK_WRITE_LOCK,
    invalidate_cache_for_symbols,
)
from src.execution.adaptive_iceberg_pegged_router import (
    AdaptiveIcebergConfig,
    AdaptiveIcebergPeggedRouter,
    RepegTriggerReason,
    RouterOrderStatus,
)
from src.execution.pipeline_daemon_supervisor import PipelineDaemonSupervisor
from src.execution.rl_execution_agent import (
    DistributionalSAC85QuantileAgent,
    ExecutionState,
    Phase191ExecutionActionResult,
    _Phase191ExecutionActionStrResult,
)


def test_adaptive_router_paused_toxicity_recovery_no_name_error():
    cfg = AdaptiveIcebergConfig(
        symbol="AAPL",
        tick_size=0.01,
        hawkes_critical_threshold=0.80,
        hawkes_recovery_threshold=0.40,
        throttle_cooldown_ms=0.0,
        repeg_throttle_us=0.0,
    )
    router = AdaptiveIcebergPeggedRouter(config=cfg)
    parent = router.submit_pegged_order(
        symbol="AAPL",
        side="BUY",
        total_quantity=200.0,
        best_bid=100.00,
        best_ask=100.02,
    )
    assert parent.status == RouterOrderStatus.ACTIVE

    # Critical toxicity pauses order
    router.on_quote_update(
        symbol="AAPL",
        best_bid=100.00,
        best_ask=100.02,
        timestamp_ns=1_000_000_000,
        hawkes_toxicity=0.95,
    )
    assert parent.status == RouterOrderStatus.PAUSED

    # Low toxicity recovers PAUSED -> ACTIVE using RepegAction + TOXICITY_RECOVERY
    actions = router.on_quote_update(
        symbol="AAPL",
        best_bid=100.00,
        best_ask=100.02,
        timestamp_ns=2_000_000_000,
        hawkes_toxicity=0.10,
    )
    assert parent.status == RouterOrderStatus.ACTIVE
    assert any(a.reason == RepegTriggerReason.TOXICITY_RECOVERY for a in actions)


def test_pipeline_daemon_supervisor_market_open_fallback_no_name_error(tmp_path):
    sup = PipelineDaemonSupervisor(
        capital=10_000_000.0,
        db_path=str(tmp_path / "trades.db"),
        state_file=str(tmp_path / "state.json"),
        dry_run=True,
    )
    candidates = [
        {"symbol": "AAPL", "market": "SP500", "score": 0.9, "price": 150.0, "sector": "Tech"},
        {"symbol": "MSFT", "market": "SP500", "score": 0.8, "price": 300.0, "sector": "Tech"},
    ]
    report = sup.run_market_open_phase(candidates=candidates)
    assert report is not None


def test_invalidate_cache_for_symbols_fallback_lock():
    class _FallbackStorage:
        def __init__(self):
            self.conn = sqlite3.connect(":memory:")
            self.conn.execute("CREATE TABLE fundamental_cache_meta (symbol TEXT PRIMARY KEY)")
            self.conn.executemany(
                "INSERT INTO fundamental_cache_meta (symbol) VALUES (?)",
                [("AAPL",), ("MSFT",), ("NVDA",)],
            )
            self.conn.commit()

        def _connect(self):
            return self.conn

    assert isinstance(_FALLBACK_WRITE_LOCK, type(threading.Lock()))
    storage = _FallbackStorage()
    deleted = invalidate_cache_for_symbols(storage, ["AAPL", "NVDA"])
    assert deleted == 2


def test_rl_agent_phase191_result_not_shadowed():
    res_obj = Phase191ExecutionActionResult(
        action_name="LIT_PASSIVE",
        slice_ratio=0.5,
        routing_simplex=np.array([0.7, 0.3]),
    )
    assert res_obj.action_name == "LIT_PASSIVE"
    assert isinstance(_Phase191ExecutionActionStrResult("TWAP"), str)

    agent = DistributionalSAC85QuantileAgent()
    out = agent.evaluate_execution_action_phase191(ExecutionState())
    assert out is not None
