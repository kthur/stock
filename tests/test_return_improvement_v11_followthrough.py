"""Regression & integration tests for V11 fixes (docs/PORTFOLIO_RETURN_IMPROVEMENT_V11.md).

Covers:
  - §2.1-2.2 All 14 order integrity probes + CANCEL_REQUESTED reservation lock + 2-connection race
  - §3.1 opening_positions.basis_fx_rate invariance, invalid mark prices (0/-1/NaN/inf -> PROVISIONAL/None),
          microsecond as_of_utc round-trip, future OHLCV bar exclusion at stage boundary
  - §3.2 FX source pair mismatch (JPYKRW=X for USDKRW -> FX_SOURCE_PAIR_MISMATCH)
  - §3.2 Session boundary (20 rows incl. weekend rejection & late_receipt rejection)
  - §5.2 & §7.1 Sum-preserving largest_remainder_1bp cap rounding & simultaneous branch-2 boundary
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from scripts.research_return_improvement.v11_followthrough import (
    run_v11_order_reconcile_checks,
    run_v11_risk_mode_boundary_check,
    run_v11_valuation_fx_session_checks,
)
from src.execution.fx_validation import validate_order_fx_record


def test_v11_order_reconcile_16_probes(tmp_path: Path) -> None:
    res = run_v11_order_reconcile_checks(tmp_path / "ord")
    assert res["all_ok"] is True, f"Failed probes: {res['failed']}"
    assert res["rows"] == 16
    df = pd.read_csv(tmp_path / "ord" / "order_reconcile.csv").set_index("probe")
    assert int(df.loc["stale_position_60", "projected"]) == 80
    assert int(df.loc["stale_position_80", "projected"]) == 80
    assert float(df.loc["stale_cash", "reserved_krw"]) <= 5_000_000.0 + 1.0
    assert int(df.loc["sell100_then80", "open_buy"]) == 0
    assert int(df.loc["alias", "open_buy"]) == 80
    assert int(df.loc["cancel_requested_lock", "open_buy"]) == 80
    assert float(df.loc["cancel_requested_lock", "reserved_krw"]) == 4_000_000.0
    assert int(df.loc["two_connections_race", "open_buy"]) == 80
    assert bool(df.loc["key_50", "ok"]) is True


def test_v11_valuation_micros_future_fx_pair_and_sessions(tmp_path: Path) -> None:
    res = run_v11_valuation_fx_session_checks(tmp_path / "val")
    assert res["valuation_ok"] is True, f"Val failed: {res['valuation_failed']}"
    assert res["valuation_rows"] == 12
    assert res["fx_ok"] is True
    assert res["fx_rows"] == 3
    assert res["session_ok"] is True, f"Session failed: {res['session_failed']}"
    assert res["session_rows"] == 20

    df_val = pd.read_csv(tmp_path / "val" / "asof_replay.csv").set_index("probe")
    assert float(df_val.loc["open_usd_1400", "cash"]) == 96_220_000.0
    assert float(df_val.loc["open_usd_1400", "nav"]) == 100_140_000.0
    for mp in ("mark_0", "mark_-1", "mark_nan", "mark_inf"):
        assert str(df_val.loc[mp, "status"]) == "PROVISIONAL"
        assert pd.isna(df_val.loc[mp, "nav"])
    assert float(df_val.loc["micros_roundtrip", "cash"]) == 97_000_000.0
    assert ".450000Z" in str(df_val.loc["micros_roundtrip", "as_of_utc"])
    assert float(df_val.loc["future", "nav"]) == 100_000_000.0

    # Direct FX pair mismatch test
    bad = validate_order_fx_record(
        currency="USD",
        base_currency="KRW",
        meta={
            "currency_pair": "USDKRW",
            "rate": 1350.0,
            "quote_unit": 1.0,
            "observed_at": "2026-12-23T00:00:00Z",
            "received_at": "2026-12-23T01:00:00Z",
            "source": "JPYKRW=X",
            "is_fallback": False,
        },
        decision_at="2026-12-24T15:30:00+09:00",
        reject_caller_direct=True,
        strict_decision_tz=True,
        enforce_source_allowlist=True,
    )
    assert bad["ok"] is False and "FX_SOURCE_PAIR_MISMATCH" in str(bad["reason"])


def test_v11_risk_mode_boundary_and_largest_remainder_cap(tmp_path: Path) -> None:
    res = run_v11_risk_mode_boundary_check(tmp_path / "bnd")
    assert res["all_ok"] is True
    assert res["rows"] == 4
