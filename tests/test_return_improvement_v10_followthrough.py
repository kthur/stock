"""Regression & integration tests for V10 fixes (docs/PORTFOLIO_RETURN_IMPROVEMENT_V10.md).

Covers:
  - §3.1 Order retry / open-reservation netting (retry, next_minute, partial, cancel, account,
         target_cut_80_to_50, concurrent 2 threads, sell_duplicate, idempotency_key)
  - §3.2 Snapshot UTC equivalence across str KST, str UTC, tz-aware datetime, tz-aware Timestamp
  - §3.3 Ledger-first settled cash invariance (40k/50k/60k, fee 3,000, USD FX 1350->1400,
         round-trip PnL) and invalid valuation FX (0/-1/NaN/inf) -> nav_reliable=False
  - §3.4 FX source allowlist rejects UNREGISTERED_TEST; stale_held_kr_buy reports PROVISIONAL
  - §5.1 Local session equivalence (KST/UTC same instant, mixed naive/aware, unparseable date)
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from scripts.research_return_improvement.v10_followthrough import (
    run_v10_asof_cash_and_fx_checks,
    run_v10_order_retry_checks,
    run_v10_session_trace_checks,
)
from src.execution.fx_validation import validate_order_fx_record


def test_v10_order_retry_and_concurrency_zero_excess(tmp_path: Path) -> None:
    res = run_v10_order_retry_checks(tmp_path / "retry")
    assert res["all_ok"] is True
    df = pd.read_csv(tmp_path / "retry" / "order_retry.csv")
    assert int(df["excess"].sum()) == 0
    assert df["ok"].all()


def test_v10_asof_utc_cash_bridge_and_fx_allowlist(tmp_path: Path) -> None:
    res = run_v10_asof_cash_and_fx_checks(tmp_path / "snap")
    assert res["asof_ok"] is True
    assert res["cash_ok"] is True
    assert res["fx_lineage_ok"] is True
    df_cash = pd.read_csv(tmp_path / "snap" / "cash_bridge.csv").set_index("case")
    assert float(df_cash.loc["kr_mark_40000", "settled_cash_krw"]) == 96_997_000.0
    assert float(df_cash.loc["kr_mark_60000", "settled_cash_krw"]) == 96_997_000.0
    assert float(df_cash.loc["fx_1400", "nav_krw"]) == 100_140_000.0
    assert bool(df_cash.loc["fx_0", "nav_reliable"]) is False
    assert bool(df_cash.loc["fx_-1", "nav_reliable"]) is False

    # Direct validator allowlist check
    bad = validate_order_fx_record(
        currency="USD",
        meta={
            "currency_pair": "USDKRW",
            "rate": 1350.0,
            "quote_unit": 1.0,
            "observed_at": "2026-12-23T00:00:00Z",
            "received_at": "2026-12-23T01:00:00Z",
            "source": "UNREGISTERED_TEST",
            "is_fallback": False,
        },
        decision_at="2026-12-24T15:30:00+09:00",
        reject_caller_direct=True,
        strict_decision_tz=True,
        enforce_source_allowlist=True,
    )
    assert bad["ok"] is False and "DISALLOWED_FX_SOURCE" in bad["reason"]


def test_v10_local_session_utc_and_corrupt_inputs(tmp_path: Path) -> None:
    res = run_v10_session_trace_checks(tmp_path / "sess")
    assert res["all_ok"] is True
    assert res["rows"] == 16
    df = pd.read_csv(tmp_path / "sess" / "session_trace_v10.csv")
    same_u = df[df["case"] == "same_instant_utc"]
    assert set(same_u["observed"]) == {"NONE"}
    mixed_ns = df[(df["case"] == "mixed") & (~df["strict"])]
    assert set(mixed_ns["observed"]) == {"NONE"}
    bad_ns = df[(df["case"] == "bad_date") & (~df["strict"])]
    assert set(bad_ns["observed"]) == {"NONE"}
