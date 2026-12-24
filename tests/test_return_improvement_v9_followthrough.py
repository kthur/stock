"""Regression & integration tests for V9 fixes (docs/PORTFOLIO_RETURN_IMPROVEMENT_V9.md).

Covers:
  - §2.1 Account NAV/cash parity (20M/1B/0-cash/1M-cash/20M-cash)
  - §2.2 All 23 strict order-FX & account boundary cases (bare fx_rate=1 rejected, CALLER_DIRECT rejected,
         unknown ISO currency rejected, naive decision_at rejected, stale infer close rejected, fallback held USD blocks KRW BUY)
  - §2.3 All 8 currency & point-in-time replay cases (7203.T JPY 2,250,000 KRW, Dec 1 = 0, 15:30 post-fill preserved,
         omitted fill currency inherits order_plans.currency)
  - §3.4 Declarative RD_MODE_TABLE contract (confirm_b1 & confirm_b1_same activate branch 2 immediately!)
  - §5.1 Shared session-dedup state machine across guarded_annual_scales and single_strategy_local_adjustments
         (intraday 10:00/15:00 dedup, duplicate session rejection, strict=True/False parity)
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from scripts.research_return_improvement.unified_ledger import (
    RD_MODE_TABLE,
    _resolve_rd_mode_contract,
)
from scripts.research_return_improvement.v9_followthrough import (
    run_v9_account_and_fx_checks,
    run_v9_session_trace_checks,
)
from src.execution.fx_validation import validate_order_fx_record


def test_v9_strict_fx_validator_contracts() -> None:
    dec_aware = "2026-12-24T15:30:00+09:00"
    ok_meta = {
        "currency_pair": "USDKRW",
        "rate": 1350.0,
        "quote_unit": 1.0,
        "observed_at": "2026-12-23T00:00:00Z",
        "received_at": "2026-12-23T01:00:00Z",
        "source": "USDKRW=X",
        "is_fallback": False,
    }
    assert validate_order_fx_record(
        currency="USD", meta=ok_meta, decision_at=dec_aware,
        reject_caller_direct=True, strict_decision_tz=True, reference_rate=1350.0,
    )["ok"] is True

    assert "UNSUPPORTED_CURRENCY" in validate_order_fx_record(
        currency="XYZ", meta=ok_meta, decision_at=dec_aware,
        reject_caller_direct=True, strict_decision_tz=True,
    )["reason"]
    assert "MISSING_OR_DIRECT_FX_SOURCE" in validate_order_fx_record(
        currency="USD", meta={**ok_meta, "source": "CALLER_DIRECT"}, decision_at=dec_aware,
        reject_caller_direct=True, strict_decision_tz=True,
    )["reason"]
    assert "MISSING_OR_DIRECT_FX_SOURCE" in validate_order_fx_record(
        currency="USD", meta={**ok_meta, "source": ""}, decision_at=dec_aware,
        reject_caller_direct=True, strict_decision_tz=True,
    )["reason"]
    assert "FX_SANITY_DEVIATION" in validate_order_fx_record(
        currency="USD", meta={**ok_meta, "rate": 1.0}, decision_at=dec_aware,
        reject_caller_direct=True, strict_decision_tz=True, reference_rate=1350.0,
    )["reason"]
    assert "DECISION_TZ_UNKNOWN" in validate_order_fx_record(
        currency="USD", meta=ok_meta, decision_at="2026-12-24 15:30:00",
        reject_caller_direct=True, strict_decision_tz=True,
    )["reason"]
    # 07:00Z == 16:00+09:00 > 15:30+09:00 (06:30Z)
    assert "FX_FUTURE_RECEIVED" in validate_order_fx_record(
        currency="USD", meta={**ok_meta, "received_at": "2026-12-24T07:00:00Z"}, decision_at=dec_aware,
        reject_caller_direct=True, strict_decision_tz=True,
    )["reason"]


def test_v9_all_23_boundary_and_8_currency_pit_cases(tmp_path: Path) -> None:
    res = run_v9_account_and_fx_checks(tmp_path / "v9_oms")
    assert res["boundary_23_ok"] is True
    assert res["currency_pit_8_ok"] is True
    df_fx = pd.read_csv(tmp_path / "v9_oms" / "fx_lifecycle.csv")
    pit = df_fx[df_fx["record_type"] == "CURRENCY_PIT_8"].set_index("case_id")
    assert len(pit) == 8
    assert float(pit.loc["7203.T:past_while_open", "snap_reserved"]) == 0.0
    assert float(pit.loc["7203.T:at_order", "snap_reserved"]) == 2_250_000.0
    assert float(pit.loc["7203.T:at_order_after_fill", "snap_reserved"]) == 2_250_000.0
    assert "ccy=JPY" in str(pit.loc["7203.T:after_fill", "eligibility"])
    assert "mv=2250000.0" in str(pit.loc["7203.T:after_fill", "eligibility"])
    assert float(pit.loc["AAPL:past_while_open", "snap_reserved"]) == 0.0
    assert float(pit.loc["AAPL:at_order_after_fill", "snap_reserved"]) == 3_780_000.0


def test_v9_rd_mode_table_declarative_contract() -> None:
    assert set(RD_MODE_TABLE.keys()) == {
        "both", "drop_branch1", "drop_branch2", "none",
        "confirm_2", "confirm_b1", "confirm_b1_same", "confirm_same",
    }
    # V9 §3.1 fix: confirm_b1 and confirm_b1_same MUST have b2_action == "immediate"
    for m in ("confirm_b1", "confirm_b1_same"):
        c = _resolve_rd_mode_contract(m, no_delay_risk_only=True)
        assert c["b1_action"] == "confirm"
        assert c["b2_action"] == "immediate"
    assert _resolve_rd_mode_contract("confirm_b1_same", no_delay_risk_only=True)["b1_require_same"] is True
    assert _resolve_rd_mode_contract("confirm_b1", no_delay_risk_only=True)["b1_require_same"] is False
    # Priority overrides
    c_off = _resolve_rd_mode_contract("confirm_b1_same", no_delay_risk_only=False)
    assert c_off["b1_action"] == "off" and c_off["b2_action"] == "off"
    c_leg = _resolve_rd_mode_contract("confirm_b1_same", no_delay_risk_only=True, legacy_w3_cohort=True)
    assert c_leg["b2_action"] == "off"
    with pytest.raises(ValueError, match="Unsupported rd_mode"):
        _resolve_rd_mode_contract("invalid_mode", no_delay_risk_only=True)


def test_v9_unified_session_trace_16_rows(tmp_path: Path) -> None:
    res = run_v9_session_trace_checks(tmp_path / "v9_ms")
    assert res["all_ok"] is True
    assert res["rows"] == 16
    df = pd.read_csv(tmp_path / "v9_ms" / "session_trace.csv")
    two = df[df["case"] == "two_records_one_day"]
    assert set(two["result_non_strict"]) == {"2025-02-06,2025-02-07"}
    assert set(two["result_strict"]) == {"2025-02-06,2025-02-07"}
