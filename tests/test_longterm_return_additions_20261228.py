"""Unit, causality, and regression tests for 2026-12-28 long-term return additions (`SHADOW_ONLY`)."""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts.export_nextgen_engine_scores import export_engine_scores, _parse_ensemble_txt
from src.data_layer.multi_asset_registry import (
    OPTIN_UNCORRELATED_RESEARCH_KEYS,
    get_legacy_multi_asset_markets,
    get_universe_preset,
    validate_registry_integrity,
)
from src.execution.futures_stack_router import (
    FUTURES_STACK_SPECS,
    build_futures_stack_plan,
    select_front_contract,
)
from src.risk.asset_location_tax_optimizer import (
    SleeveTaxProfile,
    TaxLotEntry,
    check_comprehensive_income_shield,
    net_same_currency_rebalance_fx,
    plan_overseas_surrogate_tlh,
    select_tax_lots_specific_id,
)
from src.risk.carry_and_factor_sleeve import (
    compute_commodity_term_structure_weights,
    compute_vol_targeted_trend_crypto_weights,
)
from src.risk.distress_filter import (
    compute_altman_z_score,
    evaluate_corporate_distress,
    filter_distressed_universe_scores,
)
from src.risk.independent_alpha_sleeves import (
    blend_independent_secondary_sleeves,
    blend_us_krx_split_satellite_scores,
    load_causal_filing_sentiment_scores,
    load_causal_insider_sleeve_scores,
)
from src.risk.tsmom_cta_sleeve import compute_conditional_ls_tsmom_weights


# 1. Engine score exporter fixes
def test_engine_exporter_percentage_scale_and_date_clamp(tmp_path: Path) -> None:
    txt = tmp_path / "ensemble_predictions.txt"
    txt.write_text(
        "=== Dynamic Multi-Strategy Ensemble ===\n"
        "Date: 2026-08-28 09:00 KST\n"
        "--- Top Recommendations ---\n"
        "Rank Symbol    Name              Ens Score   Exp Ret(20D)\n"
        "1    AAA       Alpha Inc             80.0%        12.00%\n"
        "2    BBB       Beta Corp             50.0%         4.50%\n"
        "3    CCC       Gamma Low              0.8%        -1.20%\n",
        encoding="utf-8",
    )
    scores = _parse_ensemble_txt(txt)
    assert math.isclose(scores["AAA"], 0.80, rel_tol=1e-9)
    assert math.isclose(scores["BBB"], 0.50, rel_tol=1e-9)
    assert math.isclose(scores["CCC"], 0.008, rel_tol=1e-9)
    assert scores["AAA"] > scores["BBB"] > scores["CCC"]

    # Create sp500_panel ending 2026-08-28 while requesting KST 2026-12-28
    cache_30y = tmp_path / "historical_30yr"
    cache_30y.mkdir()
    sp = pd.DataFrame({"Close": [5000.0, 5050.0]}, index=pd.to_datetime(["2026-08-27", "2026-08-28"]))
    sp.to_parquet(cache_30y / "sp500_panel.parquet")

    out_pq = tmp_path / "nextgen_engine_scores.parquet"
    res = export_engine_scores(
        as_of_date="2026-12-28",
        ensemble_txt=txt,
        pipeline_csv=tmp_path / "missing.csv",
        indicator_db=tmp_path / "missing.db",
        out_parquet=out_pq,
        result_dir=tmp_path,
        cache_30y_dir=cache_30y,
    )
    assert res["status"] == "OK"
    assert res["as_of_date"] == "2026-08-28"
    assert res["date_basis"] == "clamped_to_sp500_panel_max"
    assert res["n_exported"] == 3
    df = pd.read_parquet(out_pq)
    assert str(pd.Timestamp(df["date"].max()).date()) == "2026-08-28"


def test_engine_exporter_per_market_fallback(tmp_path: Path) -> None:
    mkt_txt = tmp_path / "ensemble_predictions_KRX.txt"
    mkt_txt.write_text(
        "Date: 2026-10-01\n"
        "--- Top Recommendations ---\n"
        "1    005930    Samsung               72.5%         5.00%\n",
        encoding="utf-8",
    )
    res = export_engine_scores(
        as_of_date="2026-10-01",
        ensemble_txt=tmp_path / "ensemble_predictions.txt",
        pipeline_csv=tmp_path / "pipeline_result.csv",
        indicator_db=tmp_path / "missing.db",
        out_parquet=tmp_path / "out.parquet",
        result_dir=tmp_path,
        cache_30y_dir=None,
    )
    assert res["status"] == "OK"
    assert res["source"] == "ensemble_predictions_*.txt"
    assert res["n_exported"] == 1


# 2. Futures & return-stacking router
def test_futures_stack_router_margin_and_rollover() -> None:
    sched = select_front_contract(FUTURES_STACK_SPECS["SP500"], date(2026, 3, 15))
    # March 2026 3rd Friday is 2026-03-20, roll 8d prior is 2026-03-12 -> rolls to June M26
    assert sched["contract_code"] == "MESM26"

    plan = build_futures_stack_plan(
        target_weights={"SP500": 0.90, "IEF": 0.55},
        reference_prices={"SP500": 6000.0, "IEF": 95.0},
        nav_krw=300_000_000.0,
        usdkrw=1400.0,
        as_of=date(2026, 1, 10),
        margin_buffer_mult=2.5,
    )
    assert plan["mode"] == "SHADOW_ONLY"
    assert plan["live_orders_submitted"] == 0
    assert plan["collateral_ok"] is True
    assert plan["est_annual_drag_savings_bps"] > 0.0
    assert len(plan["futures_orders"]) == 2

    with pytest.raises(ValueError, match="usdkrw"):
        build_futures_stack_plan(
            {"SP500": 0.5}, {"SP500": 6000.0}, nav_krw=100_000_000.0, usdkrw=0.0, as_of=date(2026, 1, 10)
        )


# 3. Specific-ID tax lots, surrogate TLH, 20M income shield & FX netting
def test_tax_lots_tlh_income_shield_and_fx_netting() -> None:
    lots = [
        TaxLotEntry("L1", "SPY", "GENERAL_OVERSEAS", 10.0, 400_000.0, 600_000.0, "2023-01-01"),  # +2M gain
        TaxLotEntry("L2", "SPY", "GENERAL_OVERSEAS", 10.0, 700_000.0, 600_000.0, "2025-01-01"),  # -1M loss
        TaxLotEntry("L3", "TLT", "GENERAL_OVERSEAS", 50.0, 140_000.0, 100_000.0, "2024-06-01"),  # -2M loss
    ]
    r_fifo = select_tax_lots_specific_id(lots, "SPY", 10.0, method="FIFO")
    r_min = select_tax_lots_specific_id(lots, "SPY", 10.0, method="MIN_TAX")
    assert r_fifo["realized_gain_krw"] == 2_000_000
    assert r_min["realized_gain_krw"] == -1_000_000

    tlh = plan_overseas_surrogate_tlh(lots, ytd_realized_gain_krw=4_500_000.0)
    # Taxable above 2.5M exemption = 2.0M KRW; capped strictly at 2.0M KRW
    assert tlh["taxable_gain_before_tlh_krw"] == 2_000_000
    assert tlh["harvested_loss_total_krw"] == 2_000_000
    assert tlh["net_tax_alpha_krw"] > 0
    assert all(o["wash_sale_rule_applies"] is False for o in tlh["orders"])

    shield = check_comprehensive_income_shield(
        18_000_000.0,
        [SleeveTaxProfile("HIGH_DIV", 1.0, 0.08, 0.2, expected_dividend_yield=0.05, prefers_direct_us=False)],
        100_000_000.0,
    )
    assert shield["exceeds_threshold"] is True
    assert shield["excess_krw"] == 3_000_000

    fx = net_same_currency_rebalance_fx(
        {"SPY": -10_000_000.0, "QQQ": 10_000_000.0, "069500.KS": 5_000_000.0},
        {"SPY": "USD", "QQQ": "USD", "069500.KS": "KRW"},
        base_currency="KRW",
        fx_spread_bps_one_way=5.0,
    )
    assert fx["gross_fx_without_netting_krw"] == 20_000_000
    assert fx["net_fx_required_krw"] == 0
    assert fx["fx_cost_saved_krw"] == 10_000


# 4. Independent P5 secondary sleeves & US/KRX split
def test_independent_secondary_sleeves_fail_closed_and_split(tmp_path: Path) -> None:
    ins, ins_st = load_causal_insider_sleeve_scores(tmp_path / "none.parquet", "2026-10-01")
    sent, sent_st = load_causal_filing_sentiment_scores(tmp_path / "none.db", "2026-10-01")
    assert ins == {} and ins_st.startswith("UNAVAILABLE")
    assert sent == {} and sent_st.startswith("UNAVAILABLE")

    res_empty = blend_independent_secondary_sleeves(
        {"AAPL": 0.9, "MSFT": 0.5, "005930.KS": 0.7},
        {"insider": ins, "sentiment": sent},
        max_total_secondary_weight=0.20,
    )
    assert res_empty["status"] == "PRIMARY_ONLY_NO_LIVE_SECONDARY"
    assert res_empty["effective_secondary_weight"] == 0.0

    # Future filings must be excluded strictly
    pq = tmp_path / "insider.parquet"
    pd.DataFrame({
        "symbol": ["AAPL", "MSFT", "NVDA"],
        "date_available": ["2026-09-20", "2026-09-25", "2026-12-31"],
        "signed_value": [100_000.0, -50_000.0, 999_999.0],
    }).to_parquet(pq)
    ins2, st2 = load_causal_insider_sleeve_scores(pq, "2026-10-01")
    assert st2 == "OK" and "NVDA" not in ins2 and ins2["AAPL"] > ins2["MSFT"]

    split = blend_us_krx_split_satellite_scores(
        {"AAPL": 0.8, "MSFT": 0.2, "005930.KS": 0.4, "000660.KS": 0.9},
        us_ml_scores={"AAPL": 0.9, "MSFT": 0.1, "005930.KS": 1.0},  # KRX entry ignored by US ranker
        krx_resid_mom_scores={"005930.KS": 0.9, "000660.KS": 0.1, "AAPL": 0.0},
    )
    assert set(split.keys()) == {"AAPL", "MSFT", "005930.KS", "000660.KS"}
    assert split["AAPL"] > split["MSFT"]


# 5. Conditional LS TSMOM crisis mode (strict causality)
def test_conditional_ls_tsmom_strict_causality() -> None:
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2020-01-01", periods=320)
    cols = ["A", "B", "C", "D", "E"]
    rets = rng.normal(0.0002, 0.012, size=(len(idx), len(cols)))
    rets[-80:, 0:3] -= 0.006  # downtrend so short signals trigger
    px = pd.DataFrame(100.0 * np.cumprod(1.0 + rets, axis=0), index=idx, columns=cols)
    vix = pd.Series(16.0, index=idx)
    vix3m = pd.Series(19.0, index=idx)
    vix.iloc[-20:-1] = 32.0  # backwardation VIX/VIX3M > 1.05 strictly before final bar

    res = compute_conditional_ls_tsmom_weights(px, vix=vix, vix3m=vix3m, vix_ratio_threshold=1.05)
    assert (res["weights"].iloc[:290].to_numpy() >= -1e-12).all()  # calm period is long-flat
    assert bool(res["crisis_active"].iloc[-1]) is True
    assert float(res["weights"].iloc[-1].min()) < 0.0  # shorts activate during crisis

    # Perturb bar i close and VIX -> bar i weights MUST NOT change
    px_pert = px.copy()
    px_pert.iloc[-1] = px_pert.iloc[-1] * 5.0
    vix_pert = vix.copy()
    vix_pert.iloc[-1] = 99.0
    res_pert = compute_conditional_ls_tsmom_weights(px_pert, vix=vix_pert, vix3m=vix3m, vix_ratio_threshold=1.05)
    np.testing.assert_allclose(
        res["weights"].iloc[-1].to_numpy(),
        res_pert["weights"].iloc[-1].to_numpy(),
        atol=1e-12,
    )


# 6. Extra registry assets, commodity curve carry, crypto sleeve & NULL-safe distress filter
def test_registry_extra_assets_and_carry_crypto_distress() -> None:
    assert validate_registry_integrity()["passed"] is True
    assert len(get_legacy_multi_asset_markets()) == 46
    assert get_universe_preset("OPTIN_UNCORRELATED_RESEARCH") == list(OPTIN_UNCORRELATED_RESEARCH_KEYS)
    assert len(OPTIN_UNCORRELATED_RESEARCH_KEYS) == 5

    empty_w, empty_mode = compute_commodity_term_structure_weights()
    assert empty_w.empty and empty_mode == "UNAVAILABLE_NO_CURVE_DATA"

    idx = pd.bdate_range("2022-01-01", periods=260)
    front = pd.DataFrame({"CL": np.linspace(80.0, 90.0, len(idx)), "NG": np.linspace(3.0, 2.5, len(idx))}, index=idx)
    defr = pd.DataFrame({"CL": np.linspace(76.0, 84.0, len(idx)), "NG": np.linspace(3.4, 2.9, len(idx))}, index=idx)
    cw, cmode = compute_commodity_term_structure_weights(front, defr)
    assert cmode == "REAL_CURVE" and cw.iloc[-1]["CL"] > 0.0 and cw.iloc[-1]["NG"] < 0.0

    crypto_px = pd.DataFrame({"IBIT": np.linspace(40.0, 20.0, 260)}, index=idx)
    cr_w = compute_vol_targeted_trend_crypto_weights(crypto_px, max_single_weight=0.05, max_total_weight=0.05)
    assert float(cr_w.iloc[-1, 0]) == 0.0  # below 200d SMA -> 0%
    crypto_up = pd.DataFrame({"IBIT": np.linspace(20.0, 60.0, 260)}, index=idx)
    cr_w_up = compute_vol_targeted_trend_crypto_weights(crypto_up, max_single_weight=0.05, max_total_weight=0.05)
    assert 0.0 < float(cr_w_up.iloc[-1, 0]) <= 0.05

    # NULL-safe distress filter (missing fields never coerced to 0.0 -> never false Altman distress)
    assert compute_altman_z_score({"revenue": 100.0}) is None
    res_null = evaluate_corporate_distress({"date_available": "2026-01-01"})
    assert res_null["exclude"] is False and res_null["status"] == "INSUFFICIENT_DATA"

    res_bad = evaluate_corporate_distress({
        "date_available": "2026-01-01",
        "book_equity": -50.0,
        "operating_income_history": [-10.0, -15.0, -20.0],
        "shares_outstanding": 130.0,
        "shares_outstanding_1y_ago": 100.0,
    }, as_of_date="2026-06-01")
    assert res_bad["exclude"] is True and res_bad["risk_flag_count"] == 3

    filt = filter_distressed_universe_scores(
        {"SAFE": 0.8, "BUST": 0.9},
        {"BUST": {"date_available": "2026-01-01", "book_equity": -1.0, "operating_income_history": [-5, -5, -5]}},
        as_of_date="2026-06-01",
    )
    assert list(filt["kept_scores"].keys()) == ["SAFE"]
    assert "BUST" in filt["excluded"]


# 7. Follow-up A/B script helpers & fail-closed gate
def test_followup_ab_script_helpers_and_fail_closed_gate(tmp_path: Path, monkeypatch) -> None:
    from scripts.run_followup_us_krx_resid_slsqp_ab import (
        _load_p5_secondary_for_date,
        _simulate_tsmom_returns_from_weights,
        run_ab,
    )

    idx = pd.bdate_range("2022-01-01", periods=300)
    rng = np.random.default_rng(42)
    px = pd.DataFrame(
        100.0 * np.cumprod(1.0 + rng.normal(0.0003, 0.01, size=(len(idx), 4)), axis=0),
        index=idx,
        columns=["A", "B", "C", "D"],
    )
    w = pd.DataFrame(-0.15, index=idx, columns=px.columns)
    us3m = pd.Series(0.03 / 252.0, index=idx)
    kr_rf = pd.Series(0.035 / 252.0, index=idx)
    sr, tel = _simulate_tsmom_returns_from_weights(px, w, us3m, kr_rf, cost_mult=1.5, rebal_days=21, warmup_bars=260)
    assert len(sr) == len(idx)
    assert np.isfinite(sr.to_numpy()).all()
    assert tel["short_repo_bps"] > 0.0
    assert tel["friction_bps"] > 0.0
    assert tel["short_active_pct"] > 0.0

    sec, st = _load_p5_secondary_for_date(
        "2026-10-01",
        us_insider_path=tmp_path / "missing_us.parquet",
        krx_insider_path=tmp_path / "missing_kr.parquet",
        sentiment_db_path=tmp_path / "missing_sent.db",
    )
    assert sec == {}
    assert "UNAVAILABLE" in st["insider"] and "UNAVAILABLE" in st["filing_sentiment"]

    # Simulate missing cache deterministically so unit test verifies fail-closed gate on all hosts
    monkeypatch.setattr("scripts.run_followup_us_krx_resid_slsqp_ab.OOS_EXP1_PATH", tmp_path / "missing_oos.parquet")
    out_tmp = tmp_path / "followup.json"
    res = run_ab(out_json=out_tmp)
    assert res["status"] == "BLOCKED_MISSING_LOCAL_CACHE"
    assert res["live_promotion"] == "BLOCKED"
    assert out_tmp.exists()
