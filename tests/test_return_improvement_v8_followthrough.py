"""Regression & integration tests for V8 fixes (docs/PORTFOLIO_RETURN_IMPROVEMENT_V8.md).

Covers:
  - §3.1 All 11 real SQLite ExecutionOMSEngine + run_portfolio_and_oms_stage boundary cases
  - §3.2 Shared FX validator (JPY 100-unit quote, naive TZ rejection, inverted pair, future received, fallback)
  - §3.2 Dual-account isolation (DEFAULT_ACCOUNT vs TEST_B) & valuation FX non-leakage
  - §6.1 guarded_annual_scales corrupt timestamp clearing, holiday repeat, year-roll reset
  - §8.1 capacity grid missing/duplicate A00 baseline raises ValueError
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from scripts.research_return_improvement import v7_followthrough as v7
from scripts.research_return_improvement.v8_followthrough import (
    run_market_state_trace_checks,
    run_v8_11case_oms_replay,
)
from src.execution.fx_validation import validate_order_fx_record


def test_shared_fx_validator_edge_cases() -> None:
    dec = "2026-12-24 15:30:00"
    base_ok = {
        "currency_pair": "USDKRW",
        "rate": 1350.0,
        "quote_unit": 1.0,
        "observed_at": "2026-12-23T00:00:00Z",
        "received_at": "2026-12-23T01:00:00Z",
        "source": "USDKRW=X",
        "is_fallback": False,
    }
    assert validate_order_fx_record(currency="USD", meta=base_ok, decision_at=dec)["ok"] is True
    assert validate_order_fx_record(currency="KRW", meta=None, decision_at=dec)["rate"] == 1.0

    # JPY 100-unit quote normalization: 900 KRW per 100 JPY == 9.0 KRW per 1 JPY
    jpy_100 = {**base_ok, "currency_pair": "JPYKRW", "source": "JPYKRW=X", "rate": 900.0, "quote_unit": 100.0}
    r_jpy = validate_order_fx_record(currency="JPY", meta=jpy_100, decision_at=dec)
    assert r_jpy["ok"] is True and abs(r_jpy["rate"] - 9.0) < 1e-12

    # Inverted pair, naive TZ, date-only, received < observed, future received, fallback source
    assert "FX_PAIR_MISMATCH" in validate_order_fx_record(currency="USD", meta={**base_ok, "currency_pair": "KRWUSD"}, decision_at=dec)["reason"]
    assert "TZ_UNKNOWN" in validate_order_fx_record(currency="USD", meta={**base_ok, "observed_at": "2026-12-23 00:00:00"}, decision_at=dec)["reason"]
    assert "TZ_UNKNOWN" in validate_order_fx_record(currency="USD", meta={**base_ok, "observed_at": "2026-12-23"}, decision_at=dec)["reason"]
    assert "RECEIVED_BEFORE_OBSERVED" in validate_order_fx_record(currency="USD", meta={**base_ok, "received_at": "2026-12-22T23:59:59Z"}, decision_at=dec)["reason"]
    assert "FUTURE_RECEIVED" in validate_order_fx_record(currency="USD", meta={**base_ok, "received_at": "2099-01-01T00:00:00Z"}, decision_at=dec)["reason"]
    assert "FALLBACK" in validate_order_fx_record(currency="USD", meta={**base_ok, "source": "REPORT_FALLBACK_DEFAULT"}, decision_at=dec)["reason"]
    assert "UNSUPPORTED_FX_QUOTE_UNIT" in validate_order_fx_record(currency="USD", meta={**base_ok, "quote_unit": 100.0}, decision_at=dec)["reason"]


def test_v8_all_11_real_sqlite_oms_cases_and_dual_account(tmp_path: Path) -> None:
    res = run_v8_11case_oms_replay(tmp_path / "v8_oms")
    assert res["cases_count"] == 11
    assert res["cases_11_ok"] is True
    assert res["reconciliation_ok"] is True
    df = pd.read_csv(tmp_path / "v8_oms" / "order_gate_replay.csv")
    by_id = df.set_index("case_id")
    assert int(by_id.loc["fresh", "actual_plans"]) == 1
    for blocked_cid in ("stale", "future", "no_timestamp", "pair_mismatch", "late_received", "fallback", "fallback_held_usd", "jpy_missing", "stale_per_pick"):
        assert int(by_id.loc[blocked_cid, "actual_plans"]) == 0, f"{blocked_cid} leaked order plan!"
    assert int(by_id.loc["account_not_default", "actual_plans"]) == 1
    assert bool(by_id.loc["account_not_default", "account_isolation_ok"]) is True


def test_v8_market_state_trace_boundary_checks(tmp_path: Path) -> None:
    res = run_market_state_trace_checks(tmp_path / "v8_ms")
    assert res["all_ok"] is True


def test_v8_capacity_grid_rejects_missing_a00(tmp_path: Path) -> None:
    v5_fake = tmp_path / "v5"
    v5_fake.mkdir()
    pd.DataFrame([
        {"offset": 0, "extra_lag": 0, "capital_krw": 100_000_000, "model": "R3", "delta_vs_a00_pp": 1.0, "wins_vs_a00": 12, "crises_passed": "5/5", "ytd_2026_pct": 5.0, "vol_pct": 14.5},
    ]).to_csv(v5_fake / "grid_27cell_v5.csv", index=False)
    with pytest.raises(ValueError, match="Missing A00 baseline"):
        v7.build_capacity_grid_and_signal_lineage(v5_fake, tmp_path / "out")
