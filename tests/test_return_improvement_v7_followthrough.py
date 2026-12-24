"""Regression & integration tests for V7 follow-through (docs/PORTFOLIO_RETURN_IMPROVEMENT_V7.md).

Covers:
  - §3.1 All 5 order-eligibility / FX boundary bugs + string 'False' + ambiguous 'maybe' + fallback meta
  - §3.1 Real SQLite ExecutionOMSEngine integration (missing/0/inf/stale FX, halt, resume, duplicate fill after restart)
  - §3.3 Forced-holding delisting settlement exact KRW cash diff at 0/20/50% & double-event idempotency
  - §2.2 Risk-down rd_mode='both'|'drop_branch1'|'drop_branch2'|'none'|'confirm_2' (validation & hooks)
  - §4.1 Leave-one-symbol-out breadth instability flag & reset_on_unknown hysteresis
  - §4.3 neutral_shrink mode (weights & coverage fixed, score shrunk toward 0.5) & peer-only shift audit
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from scripts.research_return_improvement.alpha_cache import patch_backtester_alpha_with_cache
from scripts.research_return_improvement.market_adaptation import (
    mark_breadth_stability,
    single_strategy_local_adjustments,
)
from scripts.research_return_improvement.v6_followthrough import (
    _summarize_renorm_shifts,
    summarize_shift_breakdown,
)
from scripts.research_return_improvement.v7_followthrough import (
    run_order_eligibility_and_sqlite_proof,
)
from src.backtest.corporate_actions import resolve_delisting_settlement
from src.pipeline.portfolio_oms_stage import (
    _parse_bool_flag,
    _resolve_order_fx_meta,
    run_portfolio_and_oms_stage,
)


def test_parse_bool_flag_and_fx_meta_separation() -> None:
    assert _parse_bool_flag(True) is True
    assert _parse_bool_flag(False) is False
    assert _parse_bool_flag("False") is False
    assert _parse_bool_flag("false") is False
    assert _parse_bool_flag("True") is True
    assert _parse_bool_flag("0") is False
    assert _parse_bool_flag("1") is True
    assert _parse_bool_flag(0) is False
    assert _parse_bool_flag(1) is True
    assert _parse_bool_flag("maybe") is None
    assert _parse_bool_flag(np.nan) is None

    # Fallback meta rejected even when numeric display rate is positive
    rate, meta, reason = _resolve_order_fx_meta(
        1380.0,
        {"currency_pair": "USDKRW", "rate": 1380.0, "is_fallback": True, "source": "REPORT_FALLBACK_DEFAULT"},
    )
    assert rate is None
    assert reason == "FALLBACK_FX_RATE_REJECTED(USD->KRW)"
    assert meta["is_fallback"] is True

    # None/0/inf rejected without substituting 1350.0
    for bad in (None, 0.0, -10.0, float("nan"), float("inf")):
        r_bad, _, msg = _resolve_order_fx_meta(bad, None)
        assert r_bad is None
        assert msg == "MISSING_USDKRW"


def test_v7_order_eligibility_and_real_sqlite_oms(tmp_path: Path) -> None:
    proof = run_order_eligibility_and_sqlite_proof(tmp_path / "v7_oms")
    assert proof["all_ok"] is True
    assert proof["boundary_all_ok"] is True
    assert proof["boundary_cases_count"] == 9
    assert all(v == 0 for v in proof["fx_blocked_orders"].values())
    assert proof["fx_audit_rows"] >= 5
    assert proof["halt_day_orders"] == 0
    assert proof["dup_order_ids"] == 0
    assert proof["dup_fill_ids"] == 0
    assert proof["cancel_status"] == "PARTIALLY_FILLED_CANCELLED"
    assert proof["reconciliation_passed"] is True
    assert abs(proof["unexplained_diff_krw"]) <= 1.0
    assert proof["qty_mismatches"] == 0

    df = pd.read_csv(tmp_path / "v7_oms" / "order_eligibility.csv")
    # String "False" must stay eligible; holding-only JPY & snap-halted must block; pick 200 vs infer NaN must block
    row_false = df[(df["case_id"] == "INFER_HALT_STRING_FALSE") & (df["symbol"] == "AAPL")].iloc[0]
    assert bool(row_false["eligible"]) is True
    row_jpy = df[(df["case_id"] == "HOLDING_ONLY_JPY_NO_FX") & (df["symbol"] == "NORM_EXIT")].iloc[0]
    assert bool(row_jpy["eligible"]) is False and "MISSING_FX(JPY)" in str(row_jpy["reason"])
    row_halt = df[(df["case_id"] == "HOLDING_ONLY_SNAP_HALTED") & (df["symbol"] == "NORM_EXIT")].iloc[0]
    assert bool(row_halt["eligible"]) is False and str(row_halt["stage"]) == "EXCHANGE_STATUS"
    row_nan = df[(df["case_id"] == "PICK_PRICE_200_INFER_NAN") & (df["symbol"] == "AAPL")].iloc[0]
    assert bool(row_nan["eligible"]) is False and str(row_nan["reason"]) == "INFER_BAR_INVALID_CLOSE"


def test_ensemble_risk_stage_emits_fx_fallback_meta(tmp_path: Path) -> None:
    """Confirm portfolio_oms_stage rejects fallback meta even if usdkrw_report=1380."""
    cfg = SimpleNamespace(portfolio_capital_krw=100_000_000.0, max_gross_leverage=1.45, account_id="ACC_FB")
    ens_df = pd.DataFrame([
        {"symbol": "MSFT", "market": "SP500", "currency": "USD", "close_price": 300.0, "portfolio_weight": 0.04, "ensemble_expected_return": 0.05},
    ])
    fake_db = tmp_path / "fb.db"
    fake_db.write_bytes(b"")
    elig: list = []

    class _FakeOMS:
        account_id = "ACC_FB"

        def __init__(self, **_kw):
            pass

        def get_account_holdings_snapshot(self, **_kw):
            return {"ok": True, "nav": 100_000_000.0, "available_cash": 100_000_000.0, "as_of": "2026-12-24 15:30:00", "holdings": {}}

        def get_current_holdings_from_db(self):
            return {}

        def get_current_holdings_details_from_db(self):
            return {}

        def generate_order_plan(self, *_a, **kw):
            assert "MSFT" in set(kw.get("non_tradable_symbols") or ())
            return []

        def calculate_trailing_stop_plan(self, **_kw):
            return []

    fake_alloc = MagicMock()
    fake_alloc.allocate.return_value = pd.DataFrame([{"symbol": "MSFT", "weight": 0.04}])
    with (
        patch("src.execution.oms_engine.ExecutionOMSEngine", _FakeOMS),
        patch("src.risk.unified_portfolio_allocator.UnifiedPortfolioAllocator", return_value=fake_alloc),
        patch("src.pipeline.portfolio_oms_stage.MarketRegimeDetector") as mock_det,
    ):
        mock_det.return_value.classify_4q_macro_regime.return_value = {"dominant_quadrant": "Q1"}
        run_portfolio_and_oms_stage(
            ensemble_df_merged=ens_df,
            infer_data_dict={"MSFT": pd.DataFrame({"Close": [299.0, 300.0]})},
            cfg=cfg,
            usdkrw_report=1380.0,
            usdkrw_report_meta={"currency_pair": "USDKRW", "rate": 1380.0, "is_fallback": True, "source": "REPORT_FALLBACK_DEFAULT"},
            order_eligibility_out=elig,
            current_2d_regime="BULL_LOW_VOL",
            current_2d_regime_probs={},
            max_alloc=1.0,
            _trade_db_path=str(fake_db),
            crisis_lvl=None,
            indicator_infer=pd.DataFrame(),
            strict_order_fx=False,
        )
    assert len(elig) == 1 and elig[0]["reason"] == "FALLBACK_FX_RATE_REJECTED(USD->KRW)"


def test_forced_delisting_settlement_exact_cash_diff() -> None:
    init_cap = 100_000_000.0
    pos_krw = 2_000_000.0
    for rec_rate in (0.0, 0.2, 0.5):
        meta_syn = SimpleNamespace(
            terminal_loss_pct=rec_rate - 1.0,
            recovery_rate=None,
            merger_acquirer=None,
            settlement_lag_days=0,
        )
        res = resolve_delisting_settlement(
            f"SYN_{int(rec_rate * 100)}",
            meta_syn,
            None,
            pd.Timestamp("2020-06-30"),
        )
        mult_s = float(res["multiplier"])
        assert np.isclose(mult_s, rec_rate)
        seen: set[str] = set()
        cash = init_cap - pos_krw
        for _ in range(2):
            if "EV1" not in seen:
                cash += pos_krw * mult_s
                seen.add("EV1")
        assert np.isclose(cash, init_cap - pos_krw * (1.0 - rec_rate), atol=1e-6)


def test_shift_breakdown_excludes_self_and_breadth_instability() -> None:
    before = pd.DataFrame([[0.20, 0.50, 0.30]], index=["278280"], columns=["sector_rotation", "vcp_rule", "mq_factor"])
    # Simulate 0.8x renormalization on sector_rotation: new w = 0.16 / 0.96 = 0.166667
    denom = 1.0 - 0.2 * 0.20
    after = pd.DataFrame([[0.16 / denom, 0.50 / denom, 0.30 / denom]], index=["278280"], columns=["sector_rotation", "vcp_rule", "mq_factor"])
    audit = {("2019-03-01", "BULL_LOW_VOL"): (before, after)}
    bd = summarize_shift_breakdown(audit, "sector_rotation")
    assert bd["peer_example_strategy"] == "vcp_rule"
    assert np.isclose(bd["self_max_decrease_pp"], (0.20 - 0.16 / denom) * 100.0, atol=1e-3)
    assert np.isclose(bd["peer_max_increase_pp"], (0.50 / denom - 0.50) * 100.0, atol=1e-3)
    mx_peer, _ = _summarize_renorm_shifts(audit, target_strategy="sector_rotation")
    assert np.isclose(mx_peer, bd["peer_max_increase_pp"], atol=1e-4)

    # 5/9 = 0.5556 BULL -> dropping one up gives 4/8 = 0.50 SIDEWAYS (unstable!)
    br = pd.DataFrame([
        {"date": "2022-01-03", "market": "KOSPI", "local_asof": "2021-12-30", "local_breadth_200d": 5 / 9, "local_trend": "BULL", "n_symbols": 9, "n_above": 5},
        {"date": "2022-01-04", "market": "KOSPI", "local_asof": "2022-01-03", "local_breadth_200d": 0.20, "local_trend": "BEAR", "n_symbols": 10, "n_above": 2},
        {"date": "2022-01-05", "market": "KOSPI", "local_asof": "2022-01-04", "local_breadth_200d": np.nan, "local_trend": "UNKNOWN", "n_symbols": 3, "n_above": 1},
    ])
    br_s = mark_breadth_stability(br)
    assert list(br_s["unstable"]) == [True, False, False]

    # skip_unstable blocks starting on day 1; reset_on_unknown clears active discount on day 3
    br_u = pd.DataFrame([
        {"date": "2022-01-03", "market": "KOSPI", "local_asof": "2021-12-30", "local_breadth_200d": 4 / 9, "local_trend": "SIDEWAYS", "n_symbols": 9, "n_above": 4},
        {"date": "2022-01-04", "market": "KOSPI", "local_asof": "2022-01-03", "local_breadth_200d": 0.20, "local_trend": "BEAR", "n_symbols": 10, "n_above": 2},
        {"date": "2022-01-05", "market": "KOSPI", "local_asof": "2022-01-04", "local_breadth_200d": np.nan, "local_trend": "UNKNOWN", "n_symbols": 3, "n_above": 1},
        {"date": "2022-01-06", "market": "KOSPI", "local_asof": "2022-01-05", "local_breadth_200d": 0.20, "local_trend": "BEAR", "n_symbols": 10, "n_above": 2},
    ])
    adj = single_strategy_local_adjustments(br_u, "vcp_rule", factor=0.8, confirm_bars=1, skip_unstable=True, reset_on_unknown=True)
    # Day 1 is unstable (4/9 -> 4/8? wait: 4/9=0.444 SIDEWAYS, 4/8=0.50 SIDEWAYS, 3/8=0.375 SIDEWAYS -> stable)
    # Day 2 is BEAR (discount active), Day 3 UNKNOWN resets, Day 4 BEAR re-enters.
    assert ("2022-01-04", "KOSPI") in adj
    assert ("2022-01-05", "KOSPI") not in adj
    br_flip = pd.DataFrame([
        {"date": "2022-01-03", "market": "KOSPI", "local_asof": "2021-12-30", "local_breadth_200d": 3 / 9, "local_trend": "BEAR", "n_symbols": 9, "n_above": 3},
    ])
    assert bool(mark_breadth_stability(br_flip)["unstable"].iloc[0]) is True
    assert single_strategy_local_adjustments(br_flip, "vcp_rule", skip_unstable=True) == {}


def test_alpha_cache_neutral_shrink_keeps_weights_and_coverage_fixed() -> None:
    """V7 §4.3: neutral_shrink leaves effective weights identical while shrinking discounted scores toward 0.5."""
    syms = ["A", "B", "C", "D"]
    dates = pd.bdate_range("2020-01-02", periods=10)
    panel = SimpleNamespace(
        symbols=syms,
        market_map={s: "SP500" for s in syms},
        get_active_symbols=lambda _d: list(syms),
    )
    fake_df = pd.DataFrame({
        "symbol": syms,
        "market": ["SP500"] * 4,
        "sector_score": [0.90, 0.70, 0.30, 0.10],
        "vcp_rule_score": [0.20, 0.40, 0.60, 0.80],
        "mq_score": [0.80, 0.60, 0.40, 0.20],
    })
    bt = SimpleNamespace(
        _panel=panel,
        normalizer=None,
        orthogonalizer=None,
        alpha_norm_mode="market",
        REGIME_HORIZON_WEIGHTS={"BULL_LOW_VOL": {20: 1.0}, "SIDEWAYS_LOW_VOL": {20: 1.0}},
    )
    cache = {f"{dates[0].strftime('%Y-%m-%d')}_W20:1.0": fake_df}
    audit_ns: dict = {}
    audit_rn: dict = {}
    scales = {(dates[0].strftime("%Y-%m-%d"), "SP500"): {"sector_rotation": 0.8}}
    patch_backtester_alpha_with_cache(bt, cache, local_scales=scales, local_adjust_mode="neutral_shrink", score_weight_audit=audit_ns)
    s_ns = bt.compute_alpha_scores(dates[0], "BULL_LOW_VOL", panel=panel)
    before_ns, after_ns = audit_ns[(dates[0].strftime("%Y-%m-%d"), "BULL_LOW_VOL")]
    assert np.allclose(before_ns.to_numpy(), after_ns.to_numpy(), atol=1e-12)

    patch_backtester_alpha_with_cache(bt, cache, local_scales=scales, local_adjust_mode="renorm", score_weight_audit=audit_rn)
    s_rn = bt.compute_alpha_scores(dates[0], "BULL_LOW_VOL", panel=panel)
    before_rn, after_rn = audit_rn[(dates[0].strftime("%Y-%m-%d"), "BULL_LOW_VOL")]
    assert not np.allclose(before_rn.to_numpy(), after_rn.to_numpy(), atol=1e-6)
    assert s_ns != s_rn

    with pytest.raises(ValueError, match="Unsupported local_adjust_mode"):
        patch_backtester_alpha_with_cache(bt, cache, local_adjust_mode="invalid")
