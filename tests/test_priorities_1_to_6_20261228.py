"""Unit tests for Priorities 1–6 modules (causality, constraints, tax math, fail-closed safety)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.data_layer.filing_nlp_pipeline import compute_pit_tone_drift, score_disclosure_text, upsert_filing_sentiment_rows
from src.data_layer.sec_form4_fetcher import parse_form4_xml
from src.data_layer.vendor_pit_adapter import validate_and_normalize_vendor_pit
from src.execution.implementation_shortfall_tracker import (
    ImplementationShortfallTracker,
    compute_implementation_shortfall,
)
from src.pipeline.nextgen_shadow_stage import run_nextgen_shadow_snapshot
from src.risk.asset_location_tax_optimizer import (
    SleeveTaxProfile,
    TaxLotEntry,
    build_dual_account_location_plan,
    optimize_asset_location,
    plan_annual_gain_harvesting,
    plan_same_year_tlh,
    simulate_after_tax_portfolio,
)
from src.risk.carry_and_factor_sleeve import (
    apply_fx_hedge_overlay_to_krw_returns,
    compute_bond_curve_carry_weights,
    compute_causal_fx_hedge_budget,
    compute_commodity_roll_yield_carry,
    compute_factor_etf_sleeve_weights,
)
from src.risk.cost_aware_optimizer import (
    apply_cost_aware_no_trade_zone,
    optimize_cost_aware_weights,
    select_financing_vehicle,
)


# ---- P1: nextgen_shadow_stage engine_scores + blended preview ----
def test_nextgen_shadow_stage_populates_blended_preview_from_parquet(tmp_path: Path) -> None:
    cache_dir = tmp_path / "hist"
    cache_dir.mkdir()
    idx = pd.bdate_range("2024-01-01", periods=340)
    rng = np.random.default_rng(1)
    for nm in ("sp500", "nasdaq", "europe_stoxx", "japan_tse", "tlt", "gold"):
        px = 100.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.01, size=len(idx)))
        pd.DataFrame({"Close": px}, index=idx).to_parquet(cache_dir / f"{nm}_panel.parquet")

    as_of = str(idx[-1].date())
    oos_p = tmp_path / "ml.parquet"
    pd.DataFrame({
        "date": [idx[-1]] * 4,
        "symbol": ["AAPL", "MSFT", "005930", "000660"],
        "z_base20": [1.2, 0.5, -0.3, -1.1],
    }).to_parquet(oos_p)
    eng_p = tmp_path / "eng.parquet"
    pd.DataFrame({
        "date": [idx[-1], idx[-1], idx[-1], idx[-1], idx[-1] + pd.Timedelta(days=5)],
        "symbol": ["AAPL", "MSFT", "005930", "000660", "FUTURE_SYM"],
        "engine_score": [0.8, 0.6, 0.2, 0.1, 99.0],
    }).to_parquet(eng_p)

    snap = run_nextgen_shadow_snapshot(
        mode="SHADOW_ONLY",
        as_of_date=as_of,
        db_path=tmp_path / "ng.db",
        snapshot_path=tmp_path / "snap.json",
        cache_30y_dir=cache_dir,
        oos_cache_path=oos_p,
        engine_scores_path=eng_p,
        indicator_db_path=tmp_path / "absent.db",
    )
    assert snap["live_orders_submitted"] == 0
    b0 = snap["books"][0]
    assert b0["engine_status"] == "FRESH"
    assert b0["blended_preview_count"] == 4
    assert all(x["symbol"] != "FUTURE_SYM" for x in b0["top_blended_symbols"])

    # Verify 3rd parallel book (`bb_60_0_40_ema05_ntz_dynfx_shadow`) applies NTZ & handles missing macro gracefully
    snap_ntz = run_nextgen_shadow_snapshot(
        mode="SHADOW_ONLY",
        as_of_date=as_of,
        db_path=tmp_path / "ng.db",
        snapshot_path=tmp_path / "snap2.json",
        cache_30y_dir=cache_dir,
        oos_cache_path=oos_p,
        engine_scores_path=eng_p,
        indicator_db_path=tmp_path / "absent.db",
        prev_sat_weights={"AAPL": 0.10, "MSFT": 0.10},
        target_sat_weights={"AAPL": 0.104, "MSFT": 0.16, "005930": 0.08},
        usd_exposure_frac_override=0.65,
    )
    b_ntz = [b for b in snap_ntz["books"] if b["book_id"] == "bb_60_0_40_ema05_ntz_dynfx_shadow"][0]
    assert b_ntz["ntz_enabled"] is True
    assert b_ntz["ntz_filtered_count"] == 3

    b_slsqp = [b for b in snap_ntz["books"] if b["book_id"] == "tri_50_15_35_ema05_slsqp_tax22_shadow"][0]
    assert b_slsqp["slsqp_tax22_enabled"] is True
    assert b_slsqp["slsqp_tax22_success"] is True
    assert b_slsqp["slsqp_tax22_count"] >= 2

    # Verify 5th parallel book (`tri_50_15_35_ema05_core_slsqp_tax22_shadow`) + CD91 sweep + dual-account planner
    b_5 = [b for b in snap_ntz["books"] if b["book_id"] == "tri_50_15_35_ema05_core_slsqp_tax22_shadow"][0]
    assert b_5["core_slsqp_cost_scale"] == 1.0
    assert b_5["cd91_idle_cash_sweep_enabled"] is True
    assert b_5["asset_location_rule"] == "F_LOC_SAT_FIRST_IRP7030"
    assert b_5["slsqp_tax22_success"] is True
    assert math.isclose(float(b_5["idle_cash_frac_est"]), 0.80, abs_tol=1e-4)
    assert "steady_100m" in snap_ntz["dual_account_location_plans"]
    assert "year1_100m" in snap_ntz["dual_account_location_plans"]


# ---- P2: Cost-aware optimizer & futures-repo routing ----
def test_cost_aware_optimizer_respects_no_trade_and_constraints() -> None:
    alpha = np.array([0.0005, 0.0001, -0.0001])
    cov = np.diag([0.04, 0.04, 0.04])
    wp = np.array([0.40, 0.30, 0.30])
    # Huge transaction cost should freeze portfolio at previous weights
    res_high = optimize_cost_aware_weights(
        alpha, cov, wp,
        buy_cost_dec=np.full(3, 0.05), sell_cost_dec=np.full(3, 0.05),
        risk_aversion=2.0, target_sum_bounds=(1.0, 1.0),
    )
    np.testing.assert_allclose(res_high["weights"], wp, atol=1e-6)
    assert res_high["turnover_one_way"] < 1e-6

    # Zero cost shifts weight toward highest alpha asset
    res_low = optimize_cost_aware_weights(
        np.array([0.12, 0.02, 0.01]), cov, wp,
        buy_cost_dec=np.zeros(3), sell_cost_dec=np.zeros(3),
        risk_aversion=2.0, target_sum_bounds=(1.0, 1.0),
    )
    assert res_low["weights"][0] > wp[0]
    assert math.isclose(float(np.sum(res_low["weights"])), 1.0, abs_tol=1e-6)


def test_no_trade_zone_and_vehicle_routing() -> None:
    kept = apply_cost_aware_no_trade_zone(
        {"AAPL": 0.10, "MSFT": 0.10, "EXIT": 0.05},
        {"AAPL": 0.104, "MSFT": 0.18, "EXIT": 0.0},
        round_trip_cost_bps=20.0, hurdle_mult=1.5, min_abs_delta=0.01, allow_full_exits=True,
    )
    assert math.isclose(kept["AAPL"], 0.10, abs_tol=1e-12)
    assert math.isclose(kept["MSFT"], 0.18, abs_tol=1e-12)
    assert "EXIT" not in kept

    # Below min notional fails closed to cash_etf
    ch_small = select_financing_vehicle("SP500", 5_000.0, rf_rate_dec=0.035)
    assert ch_small.vehicle == "cash_etf"
    ch_big = select_financing_vehicle("SP500", 100_000.0, rf_rate_dec=0.035, cash_borrow_spread_bps=100.0, futures_repo_spread_bps=25.0)
    assert ch_big.vehicle == "futures_repo"
    assert ch_big.savings_bps_ann > 0.0


# ---- P3: Korean Tax-Aware Gain Harvesting, Same-Year TLH & Asset Location ----
def test_korean_gain_harvest_and_same_year_tlh_rules() -> None:
    lots = [
        TaxLotEntry("L1", "SPY", "GENERAL_OVERSEAS", 10.0, 400_000.0, 700_000.0, "2022-01-01"),
        TaxLotEntry("L2", "BAD", "GENERAL_OVERSEAS", 10.0, 500_000.0, 300_000.0, "2024-01-01"),
    ]
    # Gain harvest uses remaining 2.5M exemption (3.0M unrealized -> harvest 2.5M)
    gh = plan_annual_gain_harvesting(lots, ytd_realized_gain_krw=0.0)
    assert len(gh) == 1
    assert math.isclose(float(gh[0]["harvested_gain_krw"]), 2_500_000.0, abs_tol=5.0)

    # Same-year TLH returns EMPTY if YTD gain <= 2.5M exemption (prevents wasting friction on expiring KR losses!)
    assert plan_same_year_tlh(lots, ytd_realized_gain_krw=2_000_000.0) == []
    # Caps strictly at ytd_gain - 2.5M = 1.0M
    tlh = plan_same_year_tlh(lots, ytd_realized_gain_krw=3_500_000.0)
    assert len(tlh) == 1
    assert math.isclose(float(tlh[0]["harvested_loss_krw"]), 1_000_000.0, abs_tol=5.0)


def test_asset_location_and_controlled_tax_sim() -> None:
    profs = [
        SleeveTaxProfile("HIGH_DRAG_CORE", 0.6, 0.12, 0.8, 0.02, prefers_direct_us=False, irp_eligible=True),
        SleeveTaxProfile("LOW_DRAG_SAT", 0.4, 0.12, 0.2, 0.0, prefers_direct_us=True, irp_eligible=False),
    ]
    plan = optimize_asset_location(profs, 100_000_000.0, isa_capacity_krw=20_000_000.0, irp_capacity_krw=9_000_000.0)
    assert plan.account_totals_krw["IRP_PENSION"] == 9_000_000.0
    assert plan.account_totals_krw["ISA"] == 20_000_000.0
    assert math.isclose(sum(plan.account_totals_krw.values()), 100_000_000.0, abs_tol=1.0)

    r_naive = simulate_after_tax_portfolio({"c": [0.10] * 10}, {"c": 1.0}, mode="GENERAL_NAIVE")
    r_wrap = simulate_after_tax_portfolio({"c": [0.10] * 10}, {"c": 1.0}, mode="WRAPPER_CONTROLLED", enforce_contrib_caps=True)
    assert r_wrap["after_tax_cagr_pct"] > r_naive["after_tax_cagr_pct"]


def test_build_dual_account_location_plan_enforces_irp7030_and_conservation() -> None:
    for cap in (100_000_000.0, 300_000_000.0, 1_000_000_000.0):
        pl = build_dual_account_location_plan(cap)
        accts = pl["accounts"]
        tot_sum = sum(a["total_krw"] for a in accts.values())
        assert math.isclose(tot_sum, cap, abs_tol=5.0)
        assert float(pl["irp_risky_pct"]) <= 70.0 + 1e-6
        sat_sum = sum(a["sat_krw"] for a in accts.values())
        assert math.isclose(sat_sum, cap * 0.35, abs_tol=5.0)
        assert pl["cash_sweep_rule"] == "KRW_CD91"
        # Tax-sheltered SAT must fill IRP 70% + ISA before spilling to GENERAL
        assert accts["IRP_PENSION"]["sat_krw"] <= accts["IRP_PENSION"]["total_krw"] * 0.70 + 1.0
    p100 = build_dual_account_location_plan(100_000_000.0)
    assert float(p100["sat_in_tax_shelter_pct"]) == 100.0
    p1y = build_dual_account_location_plan(100_000_000.0, isa_balance_krw=20_000_000.0, irp_balance_krw=9_000_000.0)
    assert p1y["accounts"]["IRP_PENSION"]["sat_krw"] == 6_300_000
    assert p1y["accounts"]["ISA"]["sat_krw"] == 20_000_000
    assert p1y["accounts"]["GENERAL_OVERSEAS"]["sat_krw"] == 8_700_000


# ---- P4: Carry, Factor ETFs & Dynamic FX Hedge Budget causality ----
def test_carry_factor_and_fx_hedge_are_strictly_causal() -> None:
    idx = pd.bdate_range("2018-01-01", periods=400)
    rng = np.random.default_rng(3)
    usdkrw = pd.Series(1200.0 * np.cumprod(1.0 + rng.normal(0.0, 0.005, len(idx))), index=idx)
    us3m = pd.Series(3.0, index=idx)
    kr3m = pd.Series(3.5, index=idx)
    us10y = pd.Series(4.5, index=idx)
    vix = pd.Series(16.0, index=idx)

    # Commodity roll-yield honest empty return without curve data
    empty_df, mode = compute_commodity_roll_yield_carry(None, None)
    assert empty_df.empty and mode == "UNAVAILABLE_NO_CURVE_DATA"

    # Perturbing day 350 MUST NOT change weights or hedge ratio on day 350
    w_c1 = compute_bond_curve_carry_weights(idx, us3m_pct=us3m, us10y_pct=us10y, krw_cd91_pct=kr3m)
    us10y_p = us10y.copy()
    us10y_p.iloc[350] = 20.0
    w_c2 = compute_bond_curve_carry_weights(idx, us3m_pct=us3m, us10y_pct=us10y_p, krw_cd91_pct=kr3m)
    np.testing.assert_allclose(w_c1.iloc[:351].to_numpy(), w_c2.iloc[:351].to_numpy(), atol=0.0, rtol=0.0)

    h1 = compute_causal_fx_hedge_budget(usdkrw, us3m, kr3m, vix)
    vix_p = vix.copy()
    vix_p.iloc[350] = 80.0
    h2 = compute_causal_fx_hedge_budget(usdkrw, us3m, kr3m, vix_p)
    np.testing.assert_allclose(h1.iloc[:351].to_numpy(), h2.iloc[:351].to_numpy(), atol=0.0, rtol=0.0)
    # High VIX on bar 350 DOES lower hedge on bar 351!
    assert float(h2.iloc[351]) < float(h1.iloc[351])

    px_fac = pd.DataFrame({"QUAL": 100.0 * np.cumprod(1.0 + rng.normal(0.0004, 0.01, len(idx))), "VLUE": 100.0 * np.cumprod(1.0 + rng.normal(0.0003, 0.012, len(idx)))}, index=idx)
    wf = compute_factor_etf_sleeve_weights(px_fac, mom_tilt_weight=0.35)
    assert float(wf.sum(axis=1).max()) <= 1.0 + 1e-12

    ov = apply_fx_hedge_overlay_to_krw_returns(pd.Series(0.001, index=idx), usdkrw, us3m, kr3m, h1)
    assert len(ov["hedged_returns"]) == len(idx)


# ---- P5: SEC Form 4 XML parser & Filing NLP pipeline ----
def test_parse_form4_xml_filters_open_market_only() -> None:
    xml = """<?xml version="1.0"?>
    <ownershipDocument>
      <reportingOwner>
        <reportingOwnerId><rptOwnerName>Jane Doe</rptOwnerName></reportingOwnerId>
        <reportingOwnerRelationship>
          <isDirector>1</isDirector><isOfficer>1</isOfficer><isTenPercentOwner>0</isTenPercentOwner>
          <officerTitle>Chief Executive Officer</officerTitle>
        </reportingOwnerRelationship>
      </reportingOwner>
      <nonDerivativeTable>
        <nonDerivativeTransaction>
          <transactionDate><value>2026-05-01</value></transactionDate>
          <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>1000</value></transactionShares>
            <transactionPricePerShare><value>150.50</value></transactionPricePerShare>
            <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode>
          </transactionAmounts>
        </nonDerivativeTransaction>
        <nonDerivativeTransaction>
          <transactionDate><value>2026-05-01</value></transactionDate>
          <transactionCoding><transactionCode>M</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>5000</value></transactionShares>
            <transactionPricePerShare><value>0</value></transactionPricePerShare>
            <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode>
          </transactionAmounts>
        </nonDerivativeTransaction>
      </nonDerivativeTable>
    </ownershipDocument>"""
    rows = parse_form4_xml(xml, symbol="AAPL", cik="0000320193", accession_number="0001-26-000001", filing_date="2026-05-03")
    assert len(rows) == 1
    assert rows[0]["trans_type"] == "BUY"
    assert rows[0]["insider_role"] == "CEO"
    assert rows[0]["date_available"] == "2026-05-03"
    assert math.isclose(rows[0]["value_usd"], 150_500.0, abs_tol=1e-6)


def test_filing_nlp_pipeline_strict_pit_and_no_proxy(tmp_path: Path) -> None:
    tone_p, surp_p, conf_p = score_disclosure_text("Record revenue beat and dividend increase; share repurchase", lang="EN")
    assert tone_p > 0.5 and surp_p > 0.2 and conf_p > 0.5
    tone_k, _, _ = score_disclosure_text("유상증자 및 전환사채 발행 결정", lang="KR")
    assert tone_k < -0.5

    db = tmp_path / "ind.db"
    n1 = upsert_filing_sentiment_rows([
        {"symbol": "AAPL", "filing_date": "2026-01-10", "filing_id": "F1", "filing_tone_score": -0.2, "catalyst_surprise_score": 0.4, "confidence_score": 0.6, "source_type": "SEC_8-K"},
        {"symbol": "AAPL", "filing_date": "2026-05-10", "filing_id": "F2", "filing_tone_score": 0.8, "catalyst_surprise_score": 0.6, "confidence_score": 0.8, "source_type": "SEC_8-K"},
    ], db_path=db)
    assert n1 == 2
    assert upsert_filing_sentiment_rows([
        {"symbol": "AAPL", "filing_date": "2026-05-10", "filing_id": "F2", "filing_tone_score": 0.8, "catalyst_surprise_score": 0.6, "confidence_score": 0.8, "source_type": "SEC_8-K"},
    ], db_path=db) == 0
    # Strict PIT: prior to F2 filing date, only F1 exists (< min_filings=2 -> None!)
    assert compute_pit_tone_drift("AAPL", "2026-05-09", db_path=db) is None
    drift = compute_pit_tone_drift("AAPL", "2026-05-15", db_path=db)
    assert drift is not None and drift > 0.5
    assert compute_pit_tone_drift("MISSING", "2026-05-15", db_path=db) is None


# ---- P6: Vendor PIT adapter & Implementation Shortfall Tracker ----
def test_vendor_pit_adapter_fails_closed_on_bad_data(tmp_path: Path) -> None:
    bad_p = tmp_path / "bad.csv"
    bad_p.write_text("date,symbol,open,high,low,close,volume\n2024-01-01,LEH,10,11,9,-1,100\n", encoding="utf-8")
    with pytest.raises(ValueError):
        validate_and_normalize_vendor_pit(bad_p, vendor_name="CRSP")

    ok_p = tmp_path / "ok.csv"
    ok_p.write_text(
        "date,symbol,open,high,low,close,volume,total_return_index,is_delisted,delist_date,delist_return\n"
        "2024-01-02,ABC,10,11,9,10.5,1000,10.5,True,2024-01-03,-0.95\n",
        encoding="utf-8",
    )
    rep = validate_and_normalize_vendor_pit(ok_p, vendor_name="SHARADAR", output_dir=tmp_path / "out")
    assert rep.validation_passed and rep.delisted_symbols == 1 and rep.has_total_return


def test_implementation_shortfall_decomposition_and_shrinkage(tmp_path: Path) -> None:
    # BUY: decision=100, arrival=100.10 (+10bp delay), fill=100.25 (+15bp exec), fee=5bp, 100% filled
    d_buy = compute_implementation_shortfall(
        order_id="O1", symbol="SPY", market="SP500", side="BUY",
        target_qty=100.0, filled_qty=100.0, decision_price=100.0, arrival_price=100.10,
        fill_vwap=100.25, close_price=100.50, explicit_fees_value=5.0, modeled_cost_bps=15.0,
    )
    assert math.isclose(d_buy.delay_cost_bps, 10.0, abs_tol=1e-4)
    assert math.isclose(d_buy.execution_cost_bps, 15.0, abs_tol=1e-4)
    assert math.isclose(d_buy.fee_tax_bps, 5.0, abs_tol=1e-4)
    assert math.isclose(d_buy.total_is_bps, 30.0, abs_tol=1e-4)

    trk = ImplementationShortfallTracker(db_path=tmp_path / "is.db")
    assert trk.get_cost_multiplier_summary()["cost_multiplier"] == 1.0
    assert trk.record(d_buy) is True
    assert trk.record(d_buy) is False  # idempotent
    sm = trk.get_cost_multiplier_summary(market="SP500", prior_strength=9.0)
    # raw_ratio = 30/15 = 2.0; shrunk = (1/10)*2.0 + (9/10)*1.0 = 1.1
    assert math.isclose(float(sm["cost_multiplier"]), 1.1, abs_tol=1e-3)


def test_export_nextgen_engine_scores_parses_ensemble_txt(tmp_path: Path) -> None:
    from scripts.export_nextgen_engine_scores import export_engine_scores

    ens = tmp_path / "ensemble_predictions.txt"
    ens.write_text(
        "=== Ensemble Predictions ===\n"
        "--- Top Recommendations ---\n"
        "Rank Symbol    Name              Ens Score   Exp Ret(20D)\n"
        "--------------------------------------------------------------------------------\n"
        "1    AAPL      Apple Inc.            84.2%        5.12%\n"
        "2    005930    Samsung Elec.         71.5%        3.40%\n",
        encoding="utf-8",
    )
    out_p = tmp_path / "eng_out.parquet"
    res = export_engine_scores(
        as_of_date="2026-12-28",
        ensemble_txt=ens,
        pipeline_csv=tmp_path / "none.csv",
        indicator_db=tmp_path / "none.db",
        out_parquet=out_p,
    )
    assert res["status"] == "OK" and res["n_exported"] == 2
    df = pd.read_parquet(out_p)
    assert set(df["symbol"].tolist()) == {"AAPL", "005930"}
    assert math.isclose(float(df.loc[df["symbol"] == "AAPL", "engine_score"].iloc[0]), 0.842, abs_tol=1e-6)

    # Empty inputs fail honestly without fabricating rows
    res_empty = export_engine_scores(
        as_of_date="2026-12-28",
        ensemble_txt=tmp_path / "miss.txt",
        pipeline_csv=tmp_path / "miss.csv",
        indicator_db=tmp_path / "miss.db",
        out_parquet=tmp_path / "never.parquet",
    )
    assert res_empty["status"] == "UNAVAILABLE" and not (tmp_path / "never.parquet").exists()
