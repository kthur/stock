"""Unit, causality, and integration tests for the 8 follow-up return additions (2026-12-28)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.run_followup_cohort_xgb_ab import run_ab as run_cohort_xgb_ab
from src.data_layer.fred_client import FRED_SERIES_MAP
from src.data_layer.krx_investor_flow_fetcher import _normalize_krx_ticker, fetch_krx_symbol_investor_flows
from src.pipeline.nextgen_shadow_stage import NEXTGEN_FROZEN_BOOKS
from src.risk.asset_location_tax_optimizer import plan_cash_flow_directed_rebalance
from src.risk.barbell_drift_trim import blend_staggered_satellite_cohorts
from src.risk.credit_liquidity_regime import (
    compute_credit_liquidity_stress,
    compute_dynamic_three_way_risk_budget,
)
from src.risk.earnings_event_window import (
    apply_earnings_blackout_to_targets,
    classify_earnings_event_windows,
)
from src.risk.independent_alpha_sleeves import load_causal_krx_flow_sleeve_scores


# 1. Cash-flow-directed no-sell rebalancing
def test_cash_flow_directed_rebalance_avoids_sells() -> None:
    res = plan_cash_flow_directed_rebalance(
        current_values_krw={"core": 55_000_000.0, "lf_tsmom": 15_000_000.0, "sat": 30_000_000.0},
        target_weights={"core": 0.50, "lf_tsmom": 0.15, "sat": 0.35},
        new_cash_krw=10_000_000.0,
        estimated_sell_tax_and_cost_bps=35.0,
    )
    # Post total = 110M -> targets = 55M, 16.5M, 38.5M -> zero sells needed!
    assert res["residual_sell_orders_krw"] == {}
    assert res["buy_orders_krw"]["sat"] == 8_500_000
    assert res["buy_orders_krw"]["lf_tsmom"] == 1_500_000
    assert res["sells_avoided_krw"] == 5_000_000
    assert res["est_sell_drag_saved_krw"] > 0


# 2. pykrx investor flow fetcher & causal loader
def test_krx_flow_fetcher_and_causal_loader(tmp_path: Path) -> None:
    assert _normalize_krx_ticker("005930.KS") == "005930"
    assert _normalize_krx_ticker("5930") == "005930"

    # Works deterministically both on CI (no pykrx) and local hosts with live pykrx
    f_res = fetch_krx_symbol_investor_flows(["005930"], start_date="2026-10-01", end_date="2026-10-14", out_parquet=tmp_path / "f.parquet")
    assert f_res["status"] in ("OK", "UNAVAILABLE_NO_PYKRX", "UNAVAILABLE_EMPTY_RESPONSE")
    if f_res["status"] == "OK":
        assert f_res["rows_added"] > 0
    else:
        assert f_res["rows_added"] == 0

    pq = tmp_path / "krx_investor_flows.parquet"
    pd.DataFrame({
        "trade_date": pd.to_datetime(["2026-10-01", "2026-10-01", "2026-10-15"]),
        "date_available": pd.to_datetime(["2026-10-02", "2026-10-02", "2026-10-16"]),
        "symbol": ["005930", "000660", "035420"],
        "inst_net_krw": [1e10, -2e10, 9e10],
        "foreign_net_krw": [3e10, -1e10, 9e10],
    }).to_parquet(pq)
    sc, st = load_causal_krx_flow_sleeve_scores(pq, "2026-10-10")
    assert st == "OK"
    assert "035420" not in sc  # future PIT filing excluded strictly
    assert sc["005930"] > sc["000660"]


# 3 & 5. FRED series expansion + causal credit/liquidity stress + dynamic 3-way risk budget
def test_fred_credit_series_and_dynamic_risk_budget() -> None:
    for sid in ("WTREGEN", "RRPONTSYD", "BAMLH0A0HYM2", "BAMLC0A0CM", "NFCI", "DFII10", "T10YIE"):
        assert sid in FRED_SERIES_MAP

    idx = pd.bdate_range("2022-01-01", periods=320)
    empty_cr = compute_credit_liquidity_stress(idx, max_leverage=1.45, min_leverage=1.00)
    assert empty_cr["status"] == "UNAVAILABLE_NO_MACRO_DATA"
    assert float(empty_cr["recommended_max_leverage"].iloc[-1]) == 1.45

    hy = pd.Series(np.linspace(3.0, 3.2, len(idx)), index=idx)
    hy.iloc[-40:-1] = np.linspace(3.2, 7.5, 39)  # widening credit spread strictly before bar -1
    nfci = pd.Series(np.linspace(-0.4, -0.3, len(idx)), index=idx)
    nfci.iloc[-40:-1] = np.linspace(-0.3, 1.2, 39)
    cr = compute_credit_liquidity_stress(idx, hy_oas_pct=hy, nfci=nfci, max_leverage=1.45, min_leverage=1.00)
    assert cr["status"] == "OK"
    assert float(cr["recommended_max_leverage"].iloc[-1]) < 1.20

    # Strict T-1 causality: perturbing final bar HY OAS must NOT affect final bar leverage
    hy_pert = hy.copy()
    hy_pert.iloc[-1] = 25.0
    cr_pert = compute_credit_liquidity_stress(idx, hy_oas_pct=hy_pert, nfci=nfci, max_leverage=1.45, min_leverage=1.00)
    assert math.isclose(
        float(cr["recommended_max_leverage"].iloc[-1]),
        float(cr_pert["recommended_max_leverage"].iloc[-1]),
        abs_tol=1e-12,
    )

    rng = np.random.default_rng(1)
    s_ret = {
        "core": pd.Series(rng.normal(0.0, 0.01, len(idx)), index=idx),
        "lf_tsmom": pd.Series(rng.normal(0.0, 0.005, len(idx)), index=idx),
        "sat": pd.Series(rng.normal(0.0, 0.02, len(idx)), index=idx),
    }
    rb_calm = compute_dynamic_three_way_risk_budget(s_ret, stress_z_latest=0.0)
    rb_stress = compute_dynamic_three_way_risk_budget(s_ret, stress_z_latest=2.0)
    assert math.isclose(sum(rb_calm["weights"].values()), 1.0, abs_tol=1e-5)
    assert math.isclose(sum(rb_stress["weights"].values()), 1.0, abs_tol=1e-5)
    assert rb_stress["weights"]["lf_tsmom"] > rb_calm["weights"]["lf_tsmom"]


# 4. 6th, 7th & 8th parallel shadow books registered in nextgen_shadow_stage.py
def test_sixth_shadow_book_registered() -> None:
    book_ids = [b["book_id"] for b in NEXTGEN_FROZEN_BOOKS]
    assert len(book_ids) == 8
    assert "tri_50_15_35_condls_split_slsqp_shadow" in book_ids
    assert "tri_ret_40_15_45_champ_shadow" in book_ids
    assert "tri_ret_35_15_50_next_champ_shadow" in book_ids


# 6. Satellite staggered cohorts + A/B harness fail-closed check
def test_satellite_staggered_cohorts_and_ab_gate(tmp_path: Path, monkeypatch) -> None:
    w1, h1 = blend_staggered_satellite_cohorts([], {"AAPL": 0.40, "MSFT": 0.40}, n_cohorts=4)
    assert w1 == {"AAPL": 0.40, "MSFT": 0.40}
    w2, h2 = blend_staggered_satellite_cohorts(h1, {"AAPL": 0.40, "NVDA": 0.40}, n_cohorts=4)
    assert math.isclose(w2["MSFT"], 0.20) and math.isclose(w2["NVDA"], 0.20)
    # Sharp de-risk flush (>50% drop in gross) clears slow cohort lag immediately
    w_flush, h_flush = blend_staggered_satellite_cohorts(h2, {"AAPL": 0.10}, n_cohorts=4, crisis_derisk_flush_ratio=0.50)
    assert w_flush == {"AAPL": 0.10}
    assert len(h_flush) == 4 and all(x == {"AAPL": 0.10} for x in h_flush)

    # Simulate missing cache deterministically so unit test verifies fail-closed gate on all hosts
    monkeypatch.setattr("scripts.run_followup_cohort_xgb_ab.OOS_EXP1_PATH", tmp_path / "missing_oos.parquet")
    out_tmp = tmp_path / "cohort_xgb.json"
    res = run_cohort_xgb_ab(out_json=out_tmp)
    assert res["status"] == "BLOCKED_MISSING_LOCAL_CACHE"
    assert res["live_promotion"] == "BLOCKED"


# 7. Causal earnings blackout & PEAD window
def test_earnings_blackout_and_causal_pead() -> None:
    ev = pd.DataFrame([
        {"symbol": "UPCOMING", "announcement_date": "2026-10-12", "surprise_z": 9.9, "post_gap_ret": 0.30},
        {"symbol": "PAST_BEAT", "announcement_date": "2026-10-05", "surprise_z": 2.0, "post_gap_ret": 0.08},
        {"symbol": "STALE", "announcement_date": "2026-08-01", "surprise_z": 3.0, "post_gap_ret": 0.10},
    ])
    res = classify_earnings_event_windows(ev, "2026-10-10", pre_blackout_days=3, post_drift_days=20)
    assert res["status"] == "OK"
    assert res["blackout_symbols"] == ["UPCOMING"]
    assert "UPCOMING" not in res["pead_scores"]  # future surprise strictly ignored!
    assert "STALE" not in res["pead_scores"]
    assert res["pead_scores"]["PAST_BEAT"] > 0.0

    adj = apply_earnings_blackout_to_targets(
        {"UPCOMING": 0.05, "NEW_PRE": 0.0, "OK": 0.05},
        {"UPCOMING": 0.12, "NEW_PRE": 0.08, "OK": 0.10},
        res["blackout_symbols"] + ["NEW_PRE"],
    )
    assert adj["UPCOMING"] == 0.05  # add blocked
    assert "NEW_PRE" not in adj     # new entry blocked
    assert adj["OK"] == 0.10
