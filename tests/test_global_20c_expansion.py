"""Unit and causality tests for Global 20-Country Sovereign Bond, Equity, and FX Carry expansion."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.multi_asset_engine import MultiAssetPortfolioEngine
from src.data_layer.currency_utils import MARKET_CURRENCY_MAP
from src.data_layer.global_20c_builder import (
    GLOBAL_20C_CACHE_DIR,
    OUT_FX_PATH,
    OUT_SHORT_RATES_PATH,
    par_bond_monthly_total_return,
)
from src.data_layer.multi_asset_registry import (
    GLOBAL_20C_BOND_KEYS,
    GLOBAL_20C_EQUITY_KEYS,
    GLOBAL_20C_FX_CARRY_KEYS,
    SPECS_BY_KEY,
    get_defensive_symbols,
    get_legacy_core_multi_asset_markets,
    get_legacy_global_markets,
    get_legacy_multi_asset_markets,
    get_universe_preset,
    validate_registry_integrity,
)


def test_global_20c_ssot_and_legacy_invariance() -> None:
    res = validate_registry_integrity()
    assert res["passed"] is True, res["errors"]

    assert len(get_legacy_global_markets()) == 18
    assert len(get_legacy_core_multi_asset_markets()) == 33
    assert len(get_legacy_multi_asset_markets()) == 46
    assert len(GLOBAL_20C_BOND_KEYS) == 22
    assert len(GLOBAL_20C_EQUITY_KEYS) == 12
    assert len(GLOBAL_20C_FX_CARRY_KEYS) == 13

    assert len(get_universe_preset("GLOBAL_20C_PLUS_BONDS")) == 67
    assert len(get_universe_preset("GLOBAL_20C_BONDS_EQ")) == 78
    assert len(get_universe_preset("GLOBAL_20C_MULTI_ASSET")) == 88

    def_syms = set(get_defensive_symbols())
    for k in (*GLOBAL_20C_BOND_KEYS, *GLOBAL_20C_EQUITY_KEYS, *GLOBAL_20C_FX_CARRY_KEYS):
        spec = SPECS_BY_KEY[k]
        assert spec.is_legacy_multi_asset is False
        assert spec.is_live_defensive is False
        assert k in MARKET_CURRENCY_MAP
        assert MARKET_CURRENCY_MAP[k] == spec.currency
        if spec.execution_ticker:
            assert spec.execution_ticker not in def_syms


def test_par_bond_monthly_total_return_edge_cases() -> None:
    # Flat yield: total return equals exact coupon carry y / 12
    r_flat = par_bond_monthly_total_return(4.8, 4.8, dt_years=1.0 / 12.0, maturity=10.0)
    assert math.isclose(r_flat, 0.048 / 12.0, rel_tol=1e-9, abs_tol=1e-12)

    # Zero yield target: smooth limit P = 1 + T*y0, no division by zero
    r_zero = par_bond_monthly_total_return(1.0, 0.0, dt_years=1.0 / 12.0, maturity=10.0)
    assert math.isfinite(r_zero) and r_zero > 0.09

    # Negative yield rally (DE/CH/JP 2019 regime)
    r_neg = par_bond_monthly_total_return(-0.2, -0.5, dt_years=1.0 / 12.0, maturity=10.0)
    assert math.isfinite(r_neg) and r_neg > 0.025

    # Rising yields lose price value
    r_up = par_bond_monthly_total_return(4.0, 5.0, dt_years=1.0 / 12.0, maturity=10.0)
    assert -0.085 < r_up < -0.065


def test_global_20c_fx_cache_no_backfill_and_currency_coverage() -> None:
    if not OUT_FX_PATH.exists() or not OUT_SHORT_RATES_PATH.exists():
        pytest.skip("global_20c cache not built")
    fx = pd.read_parquet(OUT_FX_PATH)
    sr = pd.read_parquet(OUT_SHORT_RATES_PATH)
    assert len(fx.columns) >= 24
    assert len(sr.columns) >= 17

    # Zero .bfill() before true inception dates
    assert fx.loc[fx.index < pd.Timestamp("1999-01-04"), "EUR"].isna().all()
    assert fx.loc[fx.index < pd.Timestamp("2003-12-01"), "PLN"].isna().all()
    assert fx.loc[fx.index < pd.Timestamp("2001-06-28"), "IDR"].isna().all()


def test_fx_carry_scoring_self_currency_and_crisis_guard() -> None:
    eng = MultiAssetPortfolioEngine(enable_global_20c_expansion=True, max_gross_leverage=1.0)
    up = np.linspace(100.0, 118.0, 260)
    mkts = ["SP500", "FX_CARRY_EUR", "FX_CARRY_MXN", "FX_CARRY_JPY"]
    cov = np.eye(len(mkts)) * (0.08 ** 2 / 252.0)
    vols = np.full(len(mkts), 0.08)
    p_map = {m: up for m in mkts}
    started = {m: True for m in mkts}
    q_calm = {
        "dominant_quadrant": "Q1_GOLDILOCKS",
        "quadrant_probs": {"Q1_GOLDILOCKS": 0.8, "Q2_REFLATION": 0.1, "Q3_STAGFLATION": 0.05, "Q4_DEFLATION_BUST": 0.05},
        "growth_z": 0.8, "inflation_z": 0.0, "rate_shock_z": 0.0, "stress_z": 0.0, "us3m_rate": 0.03,
    }
    w_calm, _ = eng.allocate_multi_asset(
        markets=mkts, p_valid_map=p_map, loc_valid_map=p_map, started_map=started,
        cov=cov, ann_vols=vols, quadrant_state=q_calm, alphas={m: 0.0 for m in mkts},
        friction_config={}, liquidity_caps={m: 0.07 for m in mkts},
        is_crisis=False, rolling_drawdown=0.0, current_weights={},
        equity_core_weights={"SP500": 0.50},
        short_rates_latest={"USD": 0.03, "EUR": 0.02, "MXN": 0.09, "JPY": 0.001},
        base_currency="USD",
    )
    # MXN (positive carry + trend) enters; JPY (deep negative carry in calm regime) stays 0
    assert w_calm.get("FX_CARRY_MXN", 0.0) > 0.0
    assert w_calm.get("FX_CARRY_JPY", 0.0) == 0.0

    # Crisis blocks EM carry (MXN) while permitting safe-haven JPY on upward trend
    w_crisis, _ = eng.allocate_multi_asset(
        markets=mkts, p_valid_map=p_map, loc_valid_map=p_map, started_map=started,
        cov=cov, ann_vols=vols, quadrant_state={**q_calm, "stress_z": 2.0}, alphas={m: 0.0 for m in mkts},
        friction_config={}, liquidity_caps={m: 0.07 for m in mkts},
        is_crisis=True, rolling_drawdown=0.0, current_weights={},
        equity_core_weights={},
        short_rates_latest={"USD": 0.03, "EUR": 0.02, "MXN": 0.09, "JPY": 0.001},
        base_currency="USD",
    )
    assert w_crisis.get("FX_CARRY_MXN", 0.0) == 0.0
    assert w_crisis.get("FX_CARRY_JPY", 0.0) > 0.0


def test_global_20c_backtester_feature_isolation_flags() -> None:
    bt_leg = Historical30YrBacktester(markets="MULTI_ASSET", base_currency="USD", max_gross_leverage=1.0)
    assert bt_leg._is_global_20c is False
    assert bt_leg.multi_asset_engine.enable_global_20c_expansion is False
    assert bt_leg.fx_carry_haircut_bps_dm == 0.0
    assert bt_leg.fx_carry_haircut_bps_em == 0.0
    assert bt_leg.use_monthly_cov_for_step_bonds is False
    assert bt_leg.monthly_cov_vol_scale_mode == "raw"
    assert bt_leg.unfunded_fx_carry_overlay is False

    bt_g20 = Historical30YrBacktester(markets="GLOBAL_20C_MULTI_ASSET", base_currency="KRW", max_gross_leverage=1.45)
    assert bt_g20._is_global_20c is True
    assert bt_g20._enable_extended_sector_overlay is False
    assert bt_g20._use_extended_caps is True
    assert bt_g20.multi_asset_engine.enable_global_20c_expansion is True
    assert bt_g20.fx_carry_haircut_bps_dm == 35.0
    assert bt_g20.fx_carry_haircut_bps_em == 75.0
    assert bt_g20.use_monthly_cov_for_step_bonds is True
    assert bt_g20.monthly_cov_vol_scale_mode == "horizon_matched"
    assert bt_g20.unfunded_fx_carry_overlay is False
    assert len(bt_g20.markets) == 88


def test_global_20c_data_quality_regressions() -> None:
    if not OUT_FX_PATH.exists():
        pytest.skip("global_20c cache not built")
    # Bond panel upgrades & glitch cleaning
    assert SPECS_BY_KEY["BOND_DE_10Y"].tickers == ("IS0L.DE",)
    assert SPECS_BY_KEY["BOND_CA_10Y"].tickers == ("ZFM.TO",)
    assert SPECS_BY_KEY["BOND_BR_INFL"].tickers == ("IB5M11.SA",)

    de_df = pd.read_parquet(GLOBAL_20C_CACHE_DIR / "bond_de_10y_panel.parquet")
    ca_df = pd.read_parquet(GLOBAL_20C_CACHE_DIR / "bond_ca_10y_panel.parquet")
    sg_df = pd.read_parquet(GLOBAL_20C_CACHE_DIR / "bond_sg_10y_panel.parquet")
    in_df = pd.read_parquet(GLOBAL_20C_CACHE_DIR / "bond_in_10y_panel.parquet")
    br_df = pd.read_parquet(GLOBAL_20C_CACHE_DIR / "bond_br_infl_panel.parquet")
    assert ca_df["Close"].pct_change().dropna().std() * math.sqrt(252.0) < 0.07
    assert sg_df.index.min() >= pd.Timestamp("2015-05-01")
    assert sg_df["Close"].pct_change().dropna().abs().max() < 0.05
    assert in_df["Close"].pct_change().dropna().abs().max() < 0.10
    in_nz = np.flatnonzero(in_df["Close"].pct_change().fillna(0.0).abs().to_numpy() > 1e-10)
    assert len(in_nz) > 20
    in_max_gap = max((in_df.index[in_nz[i + 1]] - in_df.index[in_nz[i]]).days for i in range(len(in_nz) - 1))
    assert in_max_gap <= 45, f"BOND_IN_10Y has unexpected {in_max_gap}d freeze gap"
    assert br_df["Close"].pct_change().dropna().abs().max() < 0.12
    assert de_df["Close"].pct_change().dropna().abs().max() < 0.06

    # FX glitch cleaning (VND 2010 & IDR 2013 vendor spikes removed; real FRED crises preserved)
    fx = pd.read_parquet(OUT_FX_PATH)
    assert fx["VND"].pct_change(fill_method=None).dropna().abs().max() < 0.11
    assert fx["IDR"].pct_change(fill_method=None).dropna().abs().max() < 0.12
    assert fx["CHF"].pct_change(fill_method=None).dropna().max() > 0.12  # SNB 2015-01-15 preserved

    # Exact calendar day-count in monthly FRED bond TR (no 1/12 floor overcount)
    mtr = pd.read_parquet(GLOBAL_20C_CACHE_DIR / "fred_bond_monthly_tr.parquet")
    g_de = mtr[(mtr["bond_key"] == "BOND_DE_10Y") & (mtr["observation_date"] >= "2000-01-01")].sort_values("observation_date")
    span_yrs = (g_de["observation_date"].max() - g_de["observation_date"].min()).days / 365.25
    assert abs(g_de["dt_years"].iloc[1:].sum() / span_yrs - 1.0) < 1e-4


def test_four_quadrant_breadth_includes_eq_20c_indices() -> None:
    from src.backtest.multi_asset_engine import FourQuadrantMacroEngine

    n = 150
    up = np.linspace(100.0, 140.0, n)
    down = np.linspace(140.0, 100.0, n)
    cols = ("SP500", "EQ_DE_DAX", "EQ_GB_FTSE", "EQ_FR_CAC")
    px = np.column_stack([down, up, up, up])
    q_state = FourQuadrantMacroEngine.classify(n, px, cols, {})
    assert q_state["equity_breadth"] == pytest.approx(0.75, abs=1e-4)


def test_waterfill_enforces_em_bond_and_fx_sleeve_caps() -> None:
    # Direct unit test of _apply_diversified_vol_waterfill with multi-asset EM_BOND and FX sleeves
    # whose individual liquidity caps sum well above Step 4b's sleeve caps (0.12 and 0.20).
    w_in = {
        "SP500": 0.40,
        "BOND_PL_10Y": 0.04,
        "BOND_MX_10Y": 0.04,
        "BOND_IN_10Y": 0.03,
        "FX_CARRY_MXN": 0.06,
        "FX_CARRY_BRL": 0.06,
        "FX_CARRY_ZAR": 0.06,
    }
    liq_caps = {
        "SP500": 0.80,
        "BOND_PL_10Y": 0.10,
        "BOND_MX_10Y": 0.10,
        "BOND_IN_10Y": 0.10,
        "FX_CARRY_MXN": 0.12,
        "FX_CARRY_BRL": 0.12,
        "FX_CARRY_ZAR": 0.12,
    }
    slv_caps = {"EM_BOND": 0.12, "FX": 0.20}
    w_out = MultiAssetPortfolioEngine._apply_diversified_vol_waterfill(
        weights=w_in,
        ex_ante_vol=0.06,
        target_vol=0.14,
        vrp_contango_mult=1.20,
        max_gross_leverage=1.45,
        liquidity_caps=liq_caps,
        sleeve_caps=slv_caps,
    )
    em_sum = w_out["BOND_PL_10Y"] + w_out["BOND_MX_10Y"] + w_out["BOND_IN_10Y"]
    fx_sum = w_out["FX_CARRY_MXN"] + w_out["FX_CARRY_BRL"] + w_out["FX_CARRY_ZAR"]
    assert em_sum <= 0.12 + 1e-12
    assert fx_sum <= 0.20 + 1e-12
    # Remaining budget flows into uncapped SP500 rather than leaking into EM_BOND or FX
    assert w_out["SP500"] > w_in["SP500"]

    # Pre-existing excess over sleeve caps must also be trimmed cleanly (no silent leak past cap)
    w_over = {
        "SP500": 0.50,
        "BOND_PL_10Y": 0.08,
        "BOND_MX_10Y": 0.08,
        "FX_CARRY_MXN": 0.12,
        "FX_CARRY_BRL": 0.12,
    }
    liq_over = {**liq_caps, "SP500": 1.20}
    w_trimmed_no_expand = MultiAssetPortfolioEngine._apply_diversified_vol_waterfill(
        weights=w_over,
        ex_ante_vol=0.15,
        target_vol=0.14,
        vrp_contango_mult=1.0,
        max_gross_leverage=1.45,
        liquidity_caps=liq_over,
        sleeve_caps=slv_caps,
    )
    assert w_trimmed_no_expand["BOND_PL_10Y"] + w_trimmed_no_expand["BOND_MX_10Y"] == pytest.approx(0.12, abs=1e-12)
    assert w_trimmed_no_expand["FX_CARRY_MXN"] + w_trimmed_no_expand["FX_CARRY_BRL"] == pytest.approx(0.20, abs=1e-12)
    assert sum(w_trimmed_no_expand.values()) == pytest.approx(0.82, abs=1e-12)

    # Pre-existing excess + calm expansion: scale budget must use POST-trim gross (0.82), not stale 0.90
    w_trimmed_expand = MultiAssetPortfolioEngine._apply_diversified_vol_waterfill(
        weights=w_over,
        ex_ante_vol=0.06,
        target_vol=0.14,
        vrp_contango_mult=1.0,
        max_gross_leverage=1.45,
        liquidity_caps=liq_over,
        max_scale=1.38,
        sleeve_caps=slv_caps,
    )
    assert w_trimmed_expand["BOND_PL_10Y"] + w_trimmed_expand["BOND_MX_10Y"] == pytest.approx(0.12, abs=1e-12)
    assert w_trimmed_expand["FX_CARRY_MXN"] + w_trimmed_expand["FX_CARRY_BRL"] == pytest.approx(0.20, abs=1e-12)
    assert sum(w_trimmed_expand.values()) == pytest.approx(0.82 * 1.38, abs=1e-12)

    # Short FX weight stays untouched while positive FX sleeve is capped and gross scales from post-trim abs sum (0.75)
    w_short_fx = {"SP500": 0.50, "FX_CARRY_JPY": -0.05, "FX_CARRY_MXN": 0.12, "FX_CARRY_BRL": 0.12}
    w_short_fx_out = MultiAssetPortfolioEngine._apply_diversified_vol_waterfill(
        weights=w_short_fx,
        ex_ante_vol=0.06,
        target_vol=0.14,
        vrp_contango_mult=1.0,
        max_gross_leverage=1.45,
        liquidity_caps={"SP500": 1.0, "FX_CARRY_JPY": 0.10, "FX_CARRY_MXN": 0.15, "FX_CARRY_BRL": 0.15},
        max_scale=1.38,
        sleeve_caps={"FX": 0.20},
    )
    assert w_short_fx_out["FX_CARRY_JPY"] == pytest.approx(-0.05, abs=1e-12)
    assert w_short_fx_out["FX_CARRY_MXN"] + w_short_fx_out["FX_CARRY_BRL"] == pytest.approx(0.20, abs=1e-12)
    assert sum(abs(v) for v in w_short_fx_out.values()) == pytest.approx(0.75 * 1.38, abs=1e-12)

    # Sequential >8-asset cap convergence: 12 tight assets plus uncapped SP500 must still reach target_gross
    w_seq = {f"A{i}": 0.01 * (i + 1) for i in range(12)}
    liq_seq = {f"A{i}": w_seq[f"A{i}"] + 0.0005 * (12 - i) for i in range(12)}
    w_seq["SP500"] = 0.20
    liq_seq["SP500"] = 1.0
    w_seq_out = MultiAssetPortfolioEngine._apply_diversified_vol_waterfill(
        weights=w_seq,
        ex_ante_vol=0.05,
        target_vol=0.15,
        vrp_contango_mult=1.2,
        max_gross_leverage=1.45,
        liquidity_caps=liq_seq,
        max_scale=1.38,
        sleeve_caps=slv_caps,
    )
    assert sum(w_seq_out.values()) == pytest.approx(min(1.45, sum(w_seq.values()) * 1.38), abs=1e-6)

    # End-to-end allocate_multi_asset check in GLOBAL_20C calm low-vol leveraged regime (non-vacuous)
    eng = MultiAssetPortfolioEngine(enable_global_20c_expansion=True, max_gross_leverage=1.45, target_multi_asset_vol=0.16)
    up = 100.0 * np.exp(np.linspace(0.0, 0.20, 260))
    mkts = ["SP500", "BOND_PL_10Y", "BOND_MX_10Y", "BOND_IN_10Y", "FX_CARRY_MXN", "FX_CARRY_BRL", "FX_CARRY_ZAR"]
    cov = np.diag([0.10**2, 0.06**2, 0.06**2, 0.06**2, 0.06**2, 0.06**2, 0.06**2]) / 252.0
    vols = np.array([0.10, 0.06, 0.06, 0.06, 0.06, 0.06, 0.06])
    q_calm = {
        "dominant_quadrant": "Q1_GOLDILOCKS",
        "quadrant_probs": {"Q1_GOLDILOCKS": 0.80, "Q2_REFLATION": 0.10, "Q3_STAGFLATION": 0.05, "Q4_DEFLATION_BUST": 0.05},
        "growth_z": 0.9, "inflation_z": 0.0, "rate_shock_z": -0.2, "stress_z": 0.0, "us3m_rate": 0.02,
        "vix_term_ratio": 1.15, "vix_level": 12.0,
    }
    w_alloc, _ = eng.allocate_multi_asset(
        markets=mkts, p_valid_map={m: up for m in mkts}, loc_valid_map={m: up for m in mkts},
        started_map={m: True for m in mkts}, cov=cov, ann_vols=vols, quadrant_state=q_calm,
        alphas={m: 0.0 for m in mkts}, friction_config={},
        liquidity_caps={m: 0.45 if m == "SP500" else 0.12 for m in mkts},
        is_crisis=False, rolling_drawdown=0.0, current_weights={},
        equity_core_weights={"SP500": 0.50},
        short_rates_latest={"USD": 0.02, "MXN": 0.10, "BRL": 0.12, "ZAR": 0.08},
        base_currency="USD",
    )
    em_alloc = sum(max(0.0, w_alloc.get(m, 0.0)) for m in ("BOND_PL_10Y", "BOND_MX_10Y", "BOND_IN_10Y"))
    fx_alloc = sum(max(0.0, w_alloc.get(m, 0.0)) for m in ("FX_CARRY_MXN", "FX_CARRY_BRL", "FX_CARRY_ZAR"))
    assert 0.0 < em_alloc <= 0.12 + 1e-12
    assert 0.0 < fx_alloc <= 0.20 + 1e-12

    # Regression: SECTOR_ENERGY inside equity_core_weights maps to EQUITY_BOOK (not CMDTY) during water-fill
    mkts_se = ["SP500", "SECTOR_ENERGY", "COMMODITY_DBC", "GOLD"]
    cov_se = np.diag([0.10**2, 0.12**2, 0.12**2, 0.10**2]) / 252.0
    vols_se = np.array([0.10, 0.12, 0.12, 0.10])
    q_ref = {
        "dominant_quadrant": "Q2_REFLATION",
        "quadrant_probs": {"Q1_GOLDILOCKS": 0.25, "Q2_REFLATION": 0.65, "Q3_STAGFLATION": 0.05, "Q4_DEFLATION_BUST": 0.05},
        "growth_z": 0.8, "inflation_z": 0.6, "rate_shock_z": 0.0, "stress_z": 0.0, "us3m_rate": 0.02,
        "vix_term_ratio": 1.15, "vix_level": 12.0,
    }
    captured_map: dict[str, str] = {}
    orig_wf = eng._apply_diversified_vol_waterfill

    def _spy_wf(*args, **kwargs):
        captured_map.update(kwargs.get("asset_sleeve_map") or {})
        return orig_wf(*args, **kwargs)

    eng._apply_diversified_vol_waterfill = _spy_wf
    eng.allocate_multi_asset(
        markets=mkts_se, p_valid_map={m: up for m in mkts_se}, loc_valid_map={m: up for m in mkts_se},
        started_map={m: True for m in mkts_se}, cov=cov_se, ann_vols=vols_se, quadrant_state=q_ref,
        alphas={m: 0.0 for m in mkts_se}, friction_config={},
        liquidity_caps={"SP500": 0.50, "SECTOR_ENERGY": 0.30, "COMMODITY_DBC": 0.30, "GOLD": 0.30},
        is_crisis=False, rolling_drawdown=0.0, current_weights={},
        equity_core_weights={"SP500": 0.45, "SECTOR_ENERGY": 0.25},
        short_rates_latest={"USD": 0.02},
        base_currency="USD",
    )
    assert captured_map.get("SECTOR_ENERGY") == "EQUITY_BOOK"
    assert captured_map.get("COMMODITY_DBC") == "CMDTY"


def test_per_currency_swap_cost_sum_brl_jpy_usd_long_and_short(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Asserts exact per-currency FX-hedge swap_cost_sum inside Historical30YrBacktester.run_simulation()."""
    krw_dir = tmp_path / "data" / "cache" / "historical_30yr"
    krw_dir.mkdir(parents=True, exist_ok=True)
    dates = pd.bdate_range("2025-01-02", periods=6)
    krw_rate_pct = 3.0
    pd.DataFrame({"date_available": [dates[0]], "krw_cd91": [krw_rate_pct]}).to_parquet(krw_dir / "krw_cd91_fred.parquet")
    import src.backtest.historical_30yr_backtester as _h30_mod
    monkeypatch.setattr(_h30_mod, "TRADING_SYSTEM_DIR", tmp_path)
    monkeypatch.chdir(tmp_path)

    r_brl_pct, r_jpy_pct, r_usd_pct = 12.0, 0.1, 5.0
    r_krw = krw_rate_pct / 100.0
    hedge_ratio = 0.60
    base_cost_bps = 40.0
    base_cost_dec = base_cost_bps / 10_000.0
    short_borrow_bps = 50.0

    # Flat local prices; non-zero FX move on bar 2 (index 2) to verify fx_pnl and swap_cost_sum together
    flat_px = pd.DataFrame({"Close": np.full(len(dates), 100.0)}, index=dates)
    fx_df = pd.DataFrame(
        {
            "USD": np.ones(len(dates)),
            "KRW": np.full(len(dates), 1.0 / 1300.0),
            "BRL": np.array([0.20, 0.20, 0.20 * 1.01, 0.20 * 1.01, 0.20 * 1.01, 0.20 * 1.01]),
            "JPY": np.array([0.007, 0.007, 0.007 * 0.99, 0.007 * 0.99, 0.007 * 0.99, 0.007 * 0.99]),
        },
        index=dates,
    )
    sr_df = pd.DataFrame(
        {
            "BRL": np.full(len(dates), r_brl_pct),
            "JPY": np.full(len(dates), r_jpy_pct),
            "USD": np.full(len(dates), r_usd_pct),
        },
        index=dates,
    )
    ext_df = pd.DataFrame({"us3m": np.full(len(dates), r_usd_pct)}, index=dates)

    def _run_weights(
        target_w: dict[str, float],
        *,
        markets: list[str] | None = None,
        fx_override: pd.DataFrame | None = None,
        sr_override: pd.DataFrame | None = None,
    ) -> float:
        bt = Historical30YrBacktester(
            start_date=str(dates[0].date()),
            end_date=str(dates[-1].date()),
            markets=markets or ["BOND_BR_INFL", "BOND_JP_10Y", "TLT"],
            base_currency="KRW",
            use_fx_conversion=True,
            enable_dynamic_fx_hedge=True,
            enable_dynamic_rf=True,
            fx_hedge_cost_bps_annual=base_cost_bps,
            short_borrow_bps=short_borrow_bps,
            max_gross_leverage=1.0,
            enable_multi_asset_engine=True,
            rebalance_freq_days=100,
        )
        assert bt._is_global_20c is True
        assert bt._is_dynamic_fx_hedge_active() is True
        bt._panels = {m: flat_px.copy() for m in bt.markets}
        bt._fx_frame = (fx_override if fx_override is not None else fx_df).copy()
        bt._short_rates_df = (sr_override if sr_override is not None else sr_df).copy()
        bt._ext_macro_df = ext_df.copy()
        bt._prepare_matrices()

        def _fixed_alloc(date, regime, is_crisis, current_weights, alphas, portfolio_value, cohort_blend_fn=None):
            bt._last_quadrant_telemetry = {"fx_hedge_ratio": hedge_ratio}
            return dict(target_w), dict(target_w), 0.0, 0.0

        monkeypatch.setattr(bt, "allocate_portfolio", _fixed_alloc)
        res = bt.run_simulation()
        # Bar 1 decides target_w; bar 2 (second entry in daily_returns) applies target_w and FX hedge
        return float(pd.Series(res.daily_returns).sort_index().iloc[1])

    # Case 1: Long BRL / JPY / USD simultaneously (gross = 1.0, cash = 0.0, debt = 0.0)
    w_long = {"BOND_BR_INFL": 0.30, "BOND_JP_10Y": 0.30, "TLT": 0.40}
    ret_long = _run_weights(w_long)
    fx_r_brl, fx_r_jpy, fx_r_usd = 0.01, -0.01, 0.0
    unhedged_long = 0.30 * fx_r_brl + 0.30 * fx_r_jpy + 0.40 * fx_r_usd
    fx_pnl_long = -hedge_ratio * unhedged_long
    exp_swap_long = (
        (0.30 * (r_brl_pct / 100.0 - r_krw) + 0.30 * base_cost_dec)
        + (0.30 * 0.0 + 0.30 * base_cost_dec)  # JPY receives zero phantom positive carry
        + (0.40 * (r_usd_pct / 100.0 - r_krw) + 0.40 * base_cost_dec)
    ) * hedge_ratio / 252.0
    assert ret_long == pytest.approx(unhedged_long + fx_pnl_long - exp_swap_long, rel=0.0, abs=1e-12)

    # Confirm JPY had zero phantom carry vs if BRL-style formula had not floored JPY
    unfloored_swap_long = (
        (0.30 * (r_brl_pct / 100.0 - r_krw) + 0.30 * base_cost_dec)
        + (0.30 * (r_jpy_pct / 100.0 - r_krw) + 0.30 * base_cost_dec)
        + (0.40 * (r_usd_pct / 100.0 - r_krw) + 0.40 * base_cost_dec)
    ) * hedge_ratio / 252.0
    assert exp_swap_long > unfloored_swap_long + 1e-5

    # Case 2: Short BRL / JPY / USD simultaneously (strict conservative floor on every currency)
    # - Short BRL (-0.20, r_BRL > r_KRW): zero phantom carry credit (pays base_cost only)
    # - Short JPY (-0.20, r_JPY < r_KRW): pays (r_KRW - r_JPY) + base_cost
    # - Short USD (-0.20, r_USD > r_KRW): zero phantom carry credit (pays base_cost only)
    w_short = {"BOND_BR_INFL": -0.20, "BOND_JP_10Y": -0.20, "TLT": -0.20}
    ret_short = _run_weights(w_short)
    unhedged_short = -0.20 * fx_r_brl - 0.20 * fx_r_jpy - 0.20 * fx_r_usd
    fx_pnl_short = -hedge_ratio * unhedged_short
    exp_swap_short = (
        (0.0 + 0.20 * base_cost_dec)
        + (0.20 * (r_krw - r_jpy_pct / 100.0) + 0.20 * base_cost_dec)
        + (0.0 + 0.20 * base_cost_dec)
    ) * hedge_ratio / 252.0
    exp_cash_short = (1.0 - 0.60) * (r_krw / 252.0)
    exp_borrow_short = 0.60 * ((short_borrow_bps / 10_000.0) / 252.0)
    assert ret_short == pytest.approx(unhedged_short + fx_pnl_short - exp_swap_short + exp_cash_short - exp_borrow_short, rel=0.0, abs=1e-12)

    # Case 3: Negative JPY short rate (-0.5%) + moving KRW (+2% vs USD) + short FX_CARRY_JPY (must NOT be double-hedged)
    krw_move = 1.02
    fx_df_mv = fx_df.copy()
    fx_df_mv["KRW"] = np.array([1.0 / 1300.0, 1.0 / 1300.0, (1.0 / 1300.0) * krw_move, (1.0 / 1300.0) * krw_move, (1.0 / 1300.0) * krw_move, (1.0 / 1300.0) * krw_move])
    sr_df_neg = sr_df.copy()
    sr_df_neg["JPY"] = -0.5
    w_case3 = {"BOND_BR_INFL": -0.20, "BOND_JP_10Y": -0.20, "TLT": -0.20, "FX_CARRY_JPY": -0.10}
    ret_case3 = _run_weights(
        w_case3,
        markets=["BOND_BR_INFL", "BOND_JP_10Y", "TLT", "FX_CARRY_JPY"],
        fx_override=fx_df_mv,
        sr_override=sr_df_neg,
    )
    fx_r3_brl = (1.01 / krw_move) - 1.0
    fx_r3_jpy = (0.99 / krw_move) - 1.0
    fx_r3_usd = (1.00 / krw_move) - 1.0
    unhedged3 = -0.20 * fx_r3_brl - 0.20 * fx_r3_jpy - 0.20 * fx_r3_usd - 0.10 * fx_r3_jpy
    hedged_non_fx3 = -0.20 * fx_r3_brl - 0.20 * fx_r3_jpy - 0.20 * fx_r3_usd  # FX_CARRY_JPY excluded
    fx_pnl3 = -hedge_ratio * hedged_non_fx3
    exp_swap3 = (
        (0.0 + 0.20 * base_cost_dec)
        + (0.20 * (r_krw - (-0.005)) + 0.20 * base_cost_dec)
        + (0.0 + 0.20 * base_cost_dec)
    ) * hedge_ratio / 252.0
    exp_cash3 = (1.0 - 0.70) * (r_krw / 252.0)
    exp_borrow3 = 0.70 * ((short_borrow_bps / 10_000.0) / 252.0)
    assert ret_case3 == pytest.approx(unhedged3 + fx_pnl3 - exp_swap3 + exp_cash3 - exp_borrow3, rel=0.0, abs=1e-12)
