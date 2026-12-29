"""Unit, causality, and parity tests for 2026-12-29 GHA cache & long-term return additions."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.export_nextgen_engine_scores import export_engine_scores
from scripts.sync_gha_cache import GHA_ARTIFACT_SPECS, audit_local_cache_parity, sync_gha_artifacts
from src.execution.futures_stack_router import simulate_capital_efficient_stack_returns
from src.risk.asset_location_tax_optimizer import (
    TaxLotEntry,
    plan_annual_tax_gain_harvest,
    select_income_shield_etf_substitution,
)
from src.risk.carry_and_factor_sleeve import (
    compute_roll_optimized_commodity_proxy_weights,
    compute_sector_momentum_rotation_weights,
)
from src.risk.cost_aware_optimizer import compute_vol_scaled_trend_no_trade_band
from src.risk.credit_liquidity_regime import (
    compute_credit_carry_rotation_weights,
    compute_unified_tail_risk_scaler,
)
from src.risk.independent_alpha_sleeves import (
    build_regional_independent_rankings,
    compute_pit_quality_profitability_scores,
)


def test_sync_gha_cache_audit_and_missing_gh_fail_closed(tmp_path: Path) -> None:
    report = audit_local_cache_parity(tmp_path)
    assert report["parity_ready"] is False
    assert len(report["missing_required_for_gha_parity"]) > 0
    names = {s.artifact_name for s in GHA_ARTIFACT_SPECS}
    assert "krx-investor-flow" in names
    assert "nextgen-shadow-allocation" in names

    # Check export_engine_scores reports cache_30y_sp500_present honestly when absent
    res = export_engine_scores(
        as_of_date="2026-12-29",
        ensemble_txt=tmp_path / "missing.txt",
        pipeline_csv=tmp_path / "missing.csv",
        indicator_db=tmp_path / "missing.db",
        out_parquet=tmp_path / "out.parquet",
        result_dir=tmp_path,
        cache_30y_dir=tmp_path / "missing_30y",
    )
    assert res["status"] == "UNAVAILABLE"
    assert res["cache_30y_sp500_present"] is False

    # Validate sync_gha_artifacts never crashes when gh missing
    sr = sync_gha_artifacts(repo_root=tmp_path, dry_run=True)
    assert sr["status"] in ("UNAVAILABLE_NO_GH_CLI", "UNAVAILABLE_NO_SUCCESSFUL_RUN", "DRY_RUN")


def test_vol_scaled_trend_no_trade_band_behavior() -> None:
    cur = {"A": 0.30, "B": 0.30, "C": 0.10}
    tgt = {"A": 0.275, "B": 0.275, "C": 0.0}  # -0.025 trim on A & B; full exit on C
    res = compute_vol_scaled_trend_no_trade_band(
        cur,
        tgt,
        asset_vols_ann={"A": 0.15, "B": 0.15, "C": 0.15},
        asset_trend_scores={"A": 0.20, "B": -0.20, "C": -0.30},
        base_band=0.02,
        uptrend_trim_mult=1.60,  # band=0.032 -> delays trimming A
        downtrend_add_mult=1.30,
        allow_full_exits=True,
    )
    assert math.isclose(res["A"], 0.30, abs_tol=1e-9)  # uptrend winner held
    assert math.isclose(res["B"], 0.275, abs_tol=1e-9)  # downtrend trimmed
    assert "C" not in res  # full exit never trapped


def test_unified_tail_risk_scaler_and_credit_rotation_strictly_causal() -> None:
    idx = pd.bdate_range("2022-01-01", periods=120)
    rng = np.random.default_rng(7)
    ret = pd.Series(rng.normal(0.0, 0.01, len(idx)), index=idx)
    vr = pd.Series(np.linspace(0.90, 0.98, len(idx)), index=idx)
    cz = pd.Series(np.linspace(-0.2, 0.3, len(idx)), index=idx)
    cz.iloc[-10:-1] = 2.0

    r1 = compute_unified_tail_risk_scaler(idx, portfolio_returns=ret, vix_ratio=vr, credit_stress_z=cz)
    # Perturb contemporaneous bar -1 heavily -> must NOT affect final bar scale
    ret_p = ret.copy()
    vr_p = vr.copy()
    cz_p = cz.copy()
    ret_p.iloc[-1] = -0.25
    vr_p.iloc[-1] = 2.50
    cz_p.iloc[-1] = 9.0
    r2 = compute_unified_tail_risk_scaler(idx, portfolio_returns=ret_p, vix_ratio=vr_p, credit_stress_z=cz_p)
    assert r1["status"] == "OK"
    assert math.isclose(float(r1["scale"].iloc[-1]), float(r2["scale"].iloc[-1]), abs_tol=1e-12)
    assert float(r1["scale"].iloc[-1]) < 0.70

    rot1 = compute_credit_carry_rotation_weights(idx, credit_stress_z=cz, base_credit_weight=0.25)
    rot2 = compute_credit_carry_rotation_weights(idx, credit_stress_z=cz_p, base_credit_weight=0.25)
    assert math.isclose(float(rot1["credit_weight"].iloc[-1]), float(rot2["credit_weight"].iloc[-1]), abs_tol=1e-12)
    assert math.isclose(float(rot1["credit_weight"].iloc[-1] + rot1["treasury_weight"].iloc[-1]), 1.0, abs_tol=1e-12)


def test_capital_efficient_stack_comparison() -> None:
    idx = pd.bdate_range("2020-01-01", periods=504)
    rng = np.random.default_rng(11)
    unfunded = pd.Series(rng.normal(0.0004, 0.01, len(idx)), index=idx)
    lev = pd.Series(1.45, index=idx)
    rf = pd.Series(0.03 / 252.0, index=idx)

    c_res = simulate_capital_efficient_stack_returns(unfunded, lev, rf, mode="cash_etf_margin", cost_mult=1.5)
    f_res = simulate_capital_efficient_stack_returns(unfunded, lev, rf, mode="futures_repo", cost_mult=1.5)
    e_res = simulate_capital_efficient_stack_returns(unfunded, lev, rf, mode="embedded_return_stack", cost_mult=1.5)
    assert f_res["buffer_breach_days"] == 0
    assert e_res["cagr_pct"] > c_res["cagr_pct"]  # lower drag beats cash margin borrowing


def test_tax_gain_harvest_and_income_shield() -> None:
    lots = [
        TaxLotEntry("L1", "QQQ", "GENERAL_OVERSEAS", 10.0, 400_000.0, 700_000.0, "2023-01-01"),
        TaxLotEntry("L2", "SPY", "GENERAL_OVERSEAS", 10.0, 500_000.0, 520_000.0, "2024-01-01"),
    ]
    gh = plan_annual_tax_gain_harvest(lots, ytd_realized_gain_krw=0.0, round_trip_cost_bps=16.0)
    assert gh["harvested_gain_krw"] == 2_500_000
    assert gh["net_alpha_krw"] > 500_000
    assert gh["orders"][0]["symbol"] == "QQQ"  # highest gain ratio selected first

    sh = select_income_shield_etf_substitution(
        26_000_000.0,
        {"SCHD": 300_000_000.0, "SPY": 200_000_000.0},
        {"SCHD": 0.036, "SPY": 0.013},
    )
    assert sh["exceeds_threshold"] is True
    assert sh["est_annual_tax_saved_krw"] > 0
    assert sh["substitutions"][0]["from_symbol"] == "SCHD"


def test_commodity_proxy_pit_quality_and_regional_isolation() -> None:
    idx = pd.bdate_range("2022-01-01", periods=260)
    px = pd.DataFrame({
        "PDBC": np.linspace(10.0, 15.0, len(idx)),
        "DBC": np.linspace(20.0, 12.0, len(idx)),
    }, index=idx)
    res = compute_roll_optimized_commodity_proxy_weights(px, trend_sma=100, vol_lookback=40)
    assert res["status"] == "OK_ETF_PROXY"
    assert float(res["weights"]["PDBC"].iloc[-1]) > 0.99
    assert float(res["weights"]["DBC"].iloc[-1]) == 0.0

    fdf = pd.DataFrame({
        "symbol": ["AAPL", "MSFT", "BAD_NULL", "FUTURE"],
        "date_available": ["2026-01-10", "2026-01-10", "2026-01-10", "2026-06-01"],
        "gp_over_assets": [0.40, 0.30, np.nan, 0.99],
        "roic": [0.35, 0.25, np.nan, 0.99],
        "fcf_yield": [0.05, 0.06, 0.01, 0.99],
    })
    q_sc, q_st = compute_pit_quality_profitability_scores(fdf, "2026-03-01", min_valid_factors=2)
    assert q_st == "OK"
    assert "BAD_NULL" not in q_sc  # NULL-safe: <2 valid factors excluded
    assert "FUTURE" not in q_sc    # strictly PIT
    assert q_sc["AAPL"] > q_sc["MSFT"]

    reg = build_regional_independent_rankings(
        {"US": {"AAPL": 2.0, "MSFT": 1.0}, "KRX": {"005930": 10.0, "000660": 5.0}, "JP": {"7203": 1.0}},
        excluded_markets=("JP",),
    )
    assert set(reg.keys()) == {"US", "KRX"}
    assert reg["US"]["AAPL"] == 1.0
    assert reg["KRX"]["005930"] == 1.0


def test_sector_momentum_rotation_strictly_causal() -> None:
    idx = pd.bdate_range("2022-01-01", periods=320)
    px = pd.DataFrame({
        "TECH": np.linspace(100.0, 220.0, len(idx)),
        "SEMI": np.linspace(100.0, 190.0, len(idx)),
        "UTIL": np.linspace(100.0, 130.0, len(idx)),
        "ENER": np.linspace(150.0, 90.0, len(idx)),
    }, index=idx)
    res1 = compute_sector_momentum_rotation_weights(px, top_k=2, trend_sma=100, vol_lookback=40, max_gross=1.0)
    assert res1["status"] == "OK"
    w1 = res1["weights"]
    assert float(w1["ENER"].iloc[-1]) == 0.0
    assert float(w1["TECH"].iloc[-1]) > 0.0 and float(w1["SEMI"].iloc[-1]) > 0.0
    assert math.isclose(float(w1.iloc[-1].sum()), 1.0, abs_tol=1e-9)

    # Strict T-1 causality: huge spike on final bar must NOT alter final bar weights
    px_pert = px.copy()
    px_pert.iloc[-1, 3] = 5000.0  # ENER spikes at t
    res2 = compute_sector_momentum_rotation_weights(px_pert, top_k=2, trend_sma=100, vol_lookback=40, max_gross=1.0)
    assert math.isclose(float(res1["weights"]["ENER"].iloc[-1]), float(res2["weights"]["ENER"].iloc[-1]), abs_tol=1e-12)
