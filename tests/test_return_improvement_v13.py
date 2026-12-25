"""Unit tests for V13 filing coverage classification and purged replacement-cost calibration."""
from __future__ import annotations

import pytest

from scripts.research_return_improvement.v13_fundamentals_and_replacement import (
    classify_filing_record,
    estimate_round_trip_swap_cost_bps,
    fit_and_predict_purged_excess_bps,
)


def test_classify_filing_record() -> None:
    assert classify_filing_record(db_rows=0, db_nz_rev=0, db_nz_ni=0, db_nz_bv=0) == "ABSENT_IN_RECOVERY_DB"
    assert classify_filing_record(db_rows=5, db_nz_rev=4, db_nz_ni=4, db_nz_bv=0) == "PRESENT_ZERO_BOOK_VALUE"
    assert classify_filing_record(db_rows=5, db_nz_rev=0, db_nz_ni=4, db_nz_bv=4) == "PRESENT_PARTIAL_ZEROS_NO_FILING_DATE"
    assert classify_filing_record(db_rows=9, db_nz_rev=8, db_nz_ni=8, db_nz_bv=8) == "PRESENT_2021_PLUS_NO_FILING_DATE"


def test_estimate_round_trip_swap_cost_bps_scaling() -> None:
    # KOSPI base: brokerage 1.5*2 + sell_stt 18 + half_spread 3*2 = 27.0 bps + impact
    c_kr_1 = estimate_round_trip_swap_cost_bps("KOSPI", order_notional_krw=0.0, adv_old_krw=1e12, adv_new_krw=1e12, cost_mult=1.0)
    c_kr_15 = estimate_round_trip_swap_cost_bps("KOSPI", order_notional_krw=0.0, adv_old_krw=1e12, adv_new_krw=1e12, cost_mult=1.5)
    assert c_kr_1 == pytest.approx(27.0, abs=1e-6)
    assert c_kr_15 == pytest.approx(40.5, abs=1e-6)
    # SP500 base: brokerage 0.5*2 + sell_stt 0.278 + half_spread 1*2 = 3.278 bps
    c_us_1 = estimate_round_trip_swap_cost_bps("SP500", order_notional_krw=0.0, adv_old_krw=1e12, adv_new_krw=1e12, cost_mult=1.0)
    assert c_us_1 == pytest.approx(3.278, abs=1e-6)


def test_purged_calibration_blocks_future_and_insufficient_samples() -> None:
    # Fewer than 30 eligible completed swaps -> uncalibrated (None)
    short_pool = [(b, 0.1, 10.0) for b in range(25)]
    pred_s, n_s = fit_and_predict_purged_excess_bps(short_pool, sig_bar=50, score_delta=0.2, min_obs=30)
    assert pred_s is None and n_s == 25

    # Future pairs (end_bar >= sig_bar) MUST be excluded completely!
    past = [(b, float(b % 5) * 0.1, float(b % 5) * 20.0) for b in range(30)]
    future_poison = [(100, 0.5, 999999.0) for _ in range(10)]
    boundary_poison = [(50, 0.5, 999999.0)]  # end_bar == sig_bar MUST also be purged!
    pred_p, n_p = fit_and_predict_purged_excess_bps(past + future_poison + boundary_poison, sig_bar=50, score_delta=0.4, min_obs=30)
    assert n_p == 30
    assert pred_p == pytest.approx(80.0, abs=0.5)
