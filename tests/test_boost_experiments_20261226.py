"""Focused unit & edge-case tests for Boost Experiments 1 and 3 opt-in flags."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from src.analysis.portfolio_optimizer import calculate_cash_inclusive_correlation_weights
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.multi_asset_engine import MultiAssetPortfolioEngine


def test_cost_aware_cash_corr_solver_penalizes_unheld_high_cost_and_deducts_turnover() -> None:
    cov_ann = np.diag([0.16 ** 2, 0.16 ** 2])
    mu = np.array([0.10, 0.10])
    # Asset 0: low cost (4 bps RT), Asset 1: high cost (100 bps RT), neither held
    w_off, _, d_off = calculate_cash_inclusive_correlation_weights(
        expected_returns=mu, cov_annual=cov_ann, risk_free_rate=0.02,
        enable_cost_aware=False,
    )
    w_on, _, d_on = calculate_cash_inclusive_correlation_weights(
        expected_returns=mu, cov_annual=cov_ann, risk_free_rate=0.02,
        enable_cost_aware=True, prev_weights=np.array([0.0, 0.0]),
        asset_rt_costs=np.array([0.0004, 0.0100]),
        cost_aware_horizon_years=0.25, cost_aware_penalty_mult=1.0,
    )
    assert w_off[0] == pytest.approx(w_off[1], rel=1e-9)
    assert w_on[0] > w_on[1]
    assert d_on["est_turn_cost_ann_1x"] > 0.0
    assert d_off["est_turn_cost_ann_1x"] == 0.0

    # Holding Asset 1 removes its entry penalty (sunk-cost hysteresis)
    w_held1, _, _ = calculate_cash_inclusive_correlation_weights(
        expected_returns=mu, cov_annual=cov_ann, risk_free_rate=0.02,
        enable_cost_aware=True, prev_weights=np.array([0.0, 0.50]),
        asset_rt_costs=np.array([0.0004, 0.0100]),
        cost_aware_horizon_years=0.25, cost_aware_penalty_mult=1.0,
    )
    assert w_held1[1] > w_on[1]

    # High turnover cost can shrink leveraged k_star vs non-cost-aware
    w_lev_off, _, d_loff = calculate_cash_inclusive_correlation_weights(
        expected_returns=np.array([0.11, 0.11]), cov_annual=np.diag([0.10 ** 2, 0.10 ** 2]),
        risk_free_rate=0.02, borrow_spread_dec=0.0075, max_gross_leverage=1.45,
        target_vol=0.14, cash_gamma=1.2, enable_cost_aware=False,
    )
    w_lev_on, _, d_lon = calculate_cash_inclusive_correlation_weights(
        expected_returns=np.array([0.11, 0.11]), cov_annual=np.diag([0.10 ** 2, 0.10 ** 2]),
        risk_free_rate=0.02, borrow_spread_dec=0.0075, max_gross_leverage=1.45,
        target_vol=0.14, cash_gamma=1.2, enable_cost_aware=True,
        prev_weights=np.array([0.0, 0.0]), asset_rt_costs=np.array([0.015, 0.015]),
        cost_aware_horizon_years=0.25, cost_aware_penalty_mult=2.0,
    )
    assert d_lon["k_star"] < d_loff["k_star"]
    assert float(np.sum(w_lev_on)) < float(np.sum(w_lev_off))


def test_futures_repo_borrow_spread_consistency_and_roll_cost() -> None:
    bt_def = Historical30YrBacktester(markets="MULTI_ASSET", base_currency="KRW", execution_vehicle_mode="futures_repo")
    assert bt_def.multi_asset_engine.borrow_spread_bps == pytest.approx(15.0)
    assert bt_def.futures_borrow_spread_bps == pytest.approx(15.0)

    bt_custom = Historical30YrBacktester(
        markets="MULTI_ASSET", base_currency="KRW", execution_vehicle_mode="futures_repo",
        futures_borrow_spread_bps=18.0, futures_roll_cost_bps_annual=12.0, futures_short_borrow_bps=25.0,
    )
    assert bt_custom.multi_asset_engine.borrow_spread_bps == pytest.approx(18.0)
    assert bt_custom.multi_asset_engine.futures_roll_cost_bps_annual == pytest.approx(12.0)
    assert bt_custom.multi_asset_engine.veh_spread_mult == pytest.approx(0.65)

    # Synthetic verification that roll cost deducts exact annual bps on non-cash gross exposure
    dates = pd.bdate_range("2020-01-01", periods=280)
    sp = pd.DataFrame({"Close": np.linspace(100.0, 140.0, len(dates))}, index=dates)
    gld = pd.DataFrame({"Close": np.linspace(100.0, 120.0, len(dates))}, index=dates)
    macro = pd.DataFrame({"usdkrw": np.full(len(dates), 1200.0), "us3m": np.full(len(dates), 2.0), "us10y": np.full(len(dates), 3.0), "vix": np.full(len(dates), 15.0), "wti": np.full(len(dates), 60.0), "dxy": np.full(len(dates), 95.0)}, index=dates)
    fx = pd.DataFrame({"USD": np.ones(len(dates)), "KRW": np.full(len(dates), 1.0 / 1200.0)}, index=dates)

    def _run_v(roll_bps: float, on_gross: bool) -> dict:
        bt = Historical30YrBacktester(
            start_date=str(dates[0].date()), end_date=str(dates[-1].date()),
            markets=["SP500", "GOLD"], base_currency="USD", use_fx_conversion=True,
            max_gross_leverage=1.0, execution_vehicle_mode="futures_repo",
            futures_borrow_spread_bps=15.0, futures_roll_cost_bps_annual=roll_bps,
            futures_financing_on_gross=on_gross,
        )
        bt._panels = {"SP500": sp.copy(), "GOLD": gld.copy()}
        bt._ext_macro_df = macro.copy()
        bt._fx_frame = fx.copy()
        bt._prepare_matrices()
        return bt.run_simulation().metrics

    m0 = _run_v(0.0, False)
    m10 = _run_v(10.0, False)
    mg = _run_v(10.0, True)
    assert m0["eff_borrow_spread_bps"] == pytest.approx(15.0)
    assert m0["total_futures_roll_bps"] == pytest.approx(0.0)
    expected_roll = m10["avg_funded_gross"] * 10.0 * (279.0 / 252.0)
    assert m10["total_futures_roll_bps"] == pytest.approx(expected_roll, abs=0.2)
    assert mg["total_funding_debt_bps"] > m10["total_funding_debt_bps"]


def test_monthly_cov_for_step_bonds_recovers_corr_handles_gaps_and_is_causal() -> None:
    rng = np.random.default_rng(7)
    dates = pd.bdate_range("2018-01-01", "2024-12-31")
    n = len(dates)
    # Daily equity returns ~16% vol
    eq_r = rng.normal(0.0003, 0.16 / math.sqrt(252.0), size=n)
    eq_px = 100.0 * np.cumprod(1.0 + eq_r)

    # Monthly-step bond with true -0.75 monthly correlation to eq_r, realized on ~15th of M+1
    # Plus a gapped bond (BOND_MX_10Y style: jumps only every 3 months!)
    bond_r_fr = np.zeros(n, dtype=np.float64)
    bond_r_mx = np.zeros(n, dtype=np.float64)
    ym = dates.year * 12 + dates.month
    uniq_ym = np.unique(ym)
    prev_oe = -1
    prev_mx_oe = -1
    for m_i, m_val in enumerate(uniq_ym):
        oe = int(np.where(ym == m_val)[0][-1])
        nxt_bars = np.where((ym == m_val + 1) & (dates.day >= 15))[0]
        if len(nxt_bars) == 0:
            prev_oe = oe
            continue
        jb = int(nxt_bars[0])
        if prev_oe >= 0:
            eq_m = eq_px[oe] / eq_px[prev_oe] - 1.0
            span = max(1, oe - prev_oe)
            noise = rng.normal(0.0, 0.005 * math.sqrt(span / 21.0))
            bond_r_fr[jb] = -0.35 * eq_m + noise
            if m_i % 3 == 0:
                if prev_mx_oe >= 0:
                    eq_3m = eq_px[oe] / eq_px[prev_mx_oe] - 1.0
                    span_mx = max(1, oe - prev_mx_oe)
                    noise_mx = rng.normal(0.0, 0.012 * math.sqrt(span_mx / 21.0))
                    bond_r_mx[jb] = -0.40 * eq_3m + noise_mx
                prev_mx_oe = oe
        prev_oe = oe
        if prev_mx_oe < 0:
            prev_mx_oe = oe

    fr_px = 100.0 * np.cumprod(1.0 + bond_r_fr)
    mx_px = 100.0 * np.cumprod(1.0 + bond_r_mx)
    mkts = ["SP500", "BOND_FR_10Y", "BOND_MX_10Y"]
    panels = {
        "SP500": pd.DataFrame({"Close": eq_px}, index=dates),
        "BOND_FR_10Y": pd.DataFrame({"Close": fr_px}, index=dates),
        "BOND_MX_10Y": pd.DataFrame({"Close": mx_px}, index=dates),
    }

    cut_dt = pd.Timestamp("2023-06-15")
    bt_d = Historical30YrBacktester(markets=mkts, base_currency="USD", use_fx_conversion=False, use_monthly_cov_for_step_bonds=False)
    bt_d._panels = {k: v.copy() for k, v in panels.items()}
    bt_d._prepare_matrices()
    bt_d._refresh_np_cache()
    cov_d, _, _ = bt_d.compute_covariance_matrix(cut_dt)

    bt_m = Historical30YrBacktester(markets=mkts, base_currency="USD", use_fx_conversion=False, use_monthly_cov_for_step_bonds=True)
    bt_m._panels = {k: v.copy() for k, v in panels.items()}
    bt_m._prepare_matrices()
    bt_m._refresh_np_cache()
    cov_m, vol_m, _ = bt_m.compute_covariance_matrix(cut_dt)

    def _corr(cm: np.ndarray, a: int, b: int) -> float:
        return float(cm[a, b] / math.sqrt(max(1e-18, cm[a, a] * cm[b, b])))

    # Daily cov misses the negative equity-bond correlation; monthly cov recovers it for BOTH FR and gapped MX!
    assert abs(_corr(cov_d, 0, 1)) < 0.35
    assert _corr(cov_m, 0, 1) < -0.45
    assert _corr(cov_m, 0, 2) < -0.35
    # Gap-normalized MX annual vol stays realistic (not blown up by 3-month jumps)
    assert 0.04 <= vol_m[2] <= 0.18
    # Strict PSD
    assert float(np.min(np.linalg.eigvalsh(cov_m))) > 0.0

    # Strict causality: shock strictly on dates >= cut_dt must leave cov_m bit-for-bit identical
    panels_sh = {k: v.copy() for k, v in panels.items()}
    for k in panels_sh:
        panels_sh[k].loc[panels_sh[k].index >= cut_dt, "Close"] *= 3.0
    bt_sh = Historical30YrBacktester(markets=mkts, base_currency="USD", use_fx_conversion=False, use_monthly_cov_for_step_bonds=True)
    bt_sh._panels = panels_sh
    bt_sh._prepare_matrices()
    bt_sh._refresh_np_cache()
    cov_sh, _, _ = bt_sh.compute_covariance_matrix(cut_dt)
    np.testing.assert_allclose(cov_m, cov_sh, rtol=1e-12, atol=1e-15)


def test_unfunded_fx_carry_overlay_no_crowding_and_excess_return_accounting() -> None:
    mkts = ["SP500", "GOLD", "FX_CARRY_MXN", "FX_CARRY_BRL", "FX_CARRY_JPY"]
    up = np.linspace(100.0, 125.0, 260)
    cov = np.diag([0.14 ** 2, 0.12 ** 2, 0.10 ** 2, 0.12 ** 2, 0.09 ** 2]) / 252.0
    vols = np.array([0.14, 0.12, 0.10, 0.12, 0.09])
    q_calm = {
        "dominant_quadrant": "Q1_GOLDILOCKS",
        "quadrant_probs": {"Q1_GOLDILOCKS": 0.8, "Q2_REFLATION": 0.1, "Q3_STAGFLATION": 0.05, "Q4_DEFLATION_BUST": 0.05},
        "growth_z": 0.8, "inflation_z": 0.0, "rate_shock_z": 0.0, "stress_z": 0.0, "us3m_rate": 0.03,
    }
    common_kw = dict(
        markets=mkts, p_valid_map={m: up for m in mkts}, loc_valid_map={m: up for m in mkts},
        started_map={m: True for m in mkts}, cov=cov, ann_vols=vols, quadrant_state=q_calm,
        alphas={m: 0.0 for m in mkts}, friction_config={}, liquidity_caps={m: 0.50 if m in ("SP500", "GOLD") else 0.15 for m in mkts},
        is_crisis=False, rolling_drawdown=0.0, current_weights={},
        equity_core_weights={"SP500": 0.80},
        short_rates_latest={"USD": 0.03, "MXN": 0.10, "BRL": 0.11, "JPY": 0.001},
        base_currency="USD",
    )
    eng_funded = MultiAssetPortfolioEngine(enable_global_20c_expansion=True, max_gross_leverage=1.0, unfunded_fx_carry_overlay=False)
    w_f, _ = eng_funded.allocate_multi_asset(**common_kw)

    eng_ov = MultiAssetPortfolioEngine(
        enable_global_20c_expansion=True, max_gross_leverage=1.0,
        unfunded_fx_carry_overlay=True, fx_overlay_vol_budget=0.03, fx_overlay_max_gross=0.25,
    )
    w_ov, tel_ov = eng_ov.allocate_multi_asset(**common_kw)

    funded_sum_ov = sum(v for k, v in w_ov.items() if not k.startswith("FX_CARRY_"))
    fx_sum_ov = sum(abs(v) for k, v in w_ov.items() if k.startswith("FX_CARRY_"))
    assert funded_sum_ov <= 1.0 + 1e-9
    assert funded_sum_ov >= sum(v for k, v in w_f.items() if not k.startswith("FX_CARRY_")) - 1e-6
    assert 0.0 < fx_sum_ov <= 0.25 + 1e-9
    assert tel_ov["fx_overlay_gross"] == pytest.approx(fx_sum_ov, abs=1e-3)
    assert tel_ov["fx_overlay_ex_ante_vol"] <= 0.03 * 1.15 + 1e-3
    assert w_ov["FX_CARRY_JPY"] == 0.0  # Negative carry excluded in calm regime

    # Crisis caps FX overlay at 50% of max_gross and only permits safe-haven JPY
    w_cr, tel_cr = eng_ov.allocate_multi_asset(**{**common_kw, "quadrant_state": {**q_calm, "stress_z": 2.0}, "is_crisis": True, "equity_core_weights": {}})
    assert w_cr["FX_CARRY_MXN"] == 0.0
    assert w_cr["FX_CARRY_BRL"] == 0.0
    assert 0.0 < w_cr["FX_CARRY_JPY"] <= 0.125 + 1e-6
    assert tel_cr["fx_overlay_gross"] <= 0.125 + 1e-4


def test_unfunded_fx_zero_carry_excess_return_flat_equity() -> None:
    """Holding unfunded FX_CARRY_EUR when r_EUR == r_USD and FX is flat (with 0 haircut) earns exact r_USD cash return (no double-counting!)."""
    dates = pd.bdate_range("2020-01-01", periods=280)
    rf_ann = 0.04
    mm_px = 100.0 * ((1.0 + rf_ann / 252.0) ** np.arange(len(dates)))
    sp_px = 100.0 * ((1.0 + rf_ann / 252.0) ** np.arange(len(dates)))
    bt = Historical30YrBacktester(
        start_date=str(dates[0].date()), end_date=str(dates[-1].date()),
        markets=["SP500", "FX_CARRY_EUR"], base_currency="USD", use_fx_conversion=True,
        max_gross_leverage=1.0, risk_free_rate=rf_ann, enable_dynamic_rf=False,
        unfunded_fx_carry_overlay=True, fx_overlay_max_gross=0.25, fx_overlay_margin_frac=0.0,
        fx_carry_haircut_bps_dm=0.0, fx_carry_haircut_bps_em=0.0,
    )
    bt._panels = {
        "SP500": pd.DataFrame({"Close": sp_px}, index=dates),
        "FX_CARRY_EUR": pd.DataFrame({"Close": mm_px}, index=dates),
    }
    bt._fx_frame = pd.DataFrame({"USD": np.ones(len(dates)), "EUR": np.ones(len(dates))}, index=dates)
    bt._short_rates_df = pd.DataFrame({"USD": np.full(len(dates), 4.0), "EUR": np.full(len(dates), 4.0)}, index=dates)
    bt._ext_macro_df = pd.DataFrame({"usdkrw": np.full(len(dates), 1200.0), "us3m": np.full(len(dates), 4.0), "us10y": np.full(len(dates), 4.0), "vix": np.full(len(dates), 15.0), "wti": np.full(len(dates), 60.0), "dxy": np.full(len(dates), 95.0)}, index=dates)
    bt._prepare_matrices()
    res = bt.run_simulation()
    # Daily return should never double-count 4% RF interest (max net return <= 4.1% ann)
    assert res.cagr_pct <= 4.2
    assert res.metrics["total_funding_debt_bps"] == pytest.approx(0.0)


def test_cost_aware_solver_no_double_count_on_unheld_entry() -> None:
    """Unheld asset entry cost must be deducted EXACTLY ONCE from p_ex_mu_1x_gross."""
    cov_ann = np.diag([0.12 ** 2, 0.12 ** 2])
    mu = np.array([0.10, 0.10])
    rf = 0.02
    rt_costs = np.array([0.0100, 0.0100])  # 100 bps RT -> 50 bps one-way
    # With horizon=0.50 yr, mult=1.0, k_init=1.0 -> exact amortized entry drag = 0.005 / 0.5 = 0.0100
    w_on, _, d_on = calculate_cash_inclusive_correlation_weights(
        expected_returns=mu,
        cov_annual=cov_ann,
        risk_free_rate=rf,
        max_gross_leverage=1.0,
        cash_gamma=1.0,
        enable_cost_aware=True,
        prev_weights=np.array([0.0, 0.0]),
        asset_rt_costs=rt_costs,
        cost_aware_horizon_years=0.50,
        cost_aware_penalty_mult=1.0,
    )
    assert float(np.sum(w_on)) == pytest.approx(1.0, abs=1e-9)
    assert d_on["p_ex_mu_1x_gross"] == pytest.approx(0.08, abs=1e-6)
    assert d_on["est_turn_cost_ann_1x"] == pytest.approx(0.01, abs=1e-6)
    assert d_on["p_ex_mu_1x_net"] == pytest.approx(0.07, abs=1e-6)  # NOT 0.06 (double-counted)


def test_futures_stt_exemption_and_fx_carry_no_futures_roll_charge() -> None:
    bt_keep = Historical30YrBacktester(
        markets=["KOSPI", "EQ_GB_FTSE", "VIETNAM_HOSE"],
        base_currency="KRW",
        execution_vehicle_mode="futures_repo",
        futures_exempt_index_stt=False,
    )
    bt_ex = Historical30YrBacktester(
        markets=["KOSPI", "EQ_GB_FTSE", "VIETNAM_HOSE"],
        base_currency="KRW",
        execution_vehicle_mode="futures_repo",
        futures_exempt_index_stt=True,
    )
    vols = {"KOSPI": 0.20, "EQ_GB_FTSE": 0.16, "VIETNAM_HOSE": 0.22}
    _, bps_keep_kr = bt_keep.calculate_execution_frictions({"KOSPI": 0.20}, {"KOSPI": 0.0}, 100_000_000.0, vols)
    _, bps_ex_kr = bt_ex.calculate_execution_frictions({"KOSPI": 0.20}, {"KOSPI": 0.0}, 100_000_000.0, vols)
    assert bps_keep_kr - bps_ex_kr == pytest.approx(0.20 * (18.0 - 0.2), abs=0.5)

    _, bps_keep_uk = bt_keep.calculate_execution_frictions({"EQ_GB_FTSE": 0.20}, {"EQ_GB_FTSE": 0.0}, 100_000_000.0, vols)
    _, bps_ex_uk = bt_ex.calculate_execution_frictions({"EQ_GB_FTSE": 0.20}, {"EQ_GB_FTSE": 0.0}, 100_000_000.0, vols)
    assert bps_keep_uk - bps_ex_uk == pytest.approx(0.20 * (50.0 - 0.2), abs=0.5)

    # Cash-only restricted market retains statutory STT
    _, bps_keep_vn = bt_keep.calculate_execution_frictions({"VIETNAM_HOSE": 0.20}, {"VIETNAM_HOSE": 0.0}, 100_000_000.0, vols)
    _, bps_ex_vn = bt_ex.calculate_execution_frictions({"VIETNAM_HOSE": 0.20}, {"VIETNAM_HOSE": 0.0}, 100_000_000.0, vols)
    assert bps_keep_vn == pytest.approx(bps_ex_vn, abs=1e-9)

    # Funded FX_CARRY deposit must NOT incur futures_roll_cost_bps_annual
    dates = pd.bdate_range("2020-01-01", periods=260)
    up = 100.0 * (1.0 + 0.06 / 252.0) ** np.arange(len(dates))
    flat_dn = 100.0 * (1.0 - 0.01 / 252.0) ** np.arange(len(dates))
    bt_fx = Historical30YrBacktester(
        start_date=str(dates[0].date()), end_date=str(dates[-1].date()),
        markets=["SP500", "FX_CARRY_MXN"], base_currency="USD", use_fx_conversion=True,
        max_gross_leverage=1.0, execution_vehicle_mode="futures_repo",
        futures_roll_cost_bps_annual=20.0, unfunded_fx_carry_overlay=False,
        fx_carry_haircut_bps_dm=0.0, fx_carry_haircut_bps_em=0.0,
    )
    bt_fx._panels = {
        "SP500": pd.DataFrame({"Close": flat_dn}, index=dates),
        "FX_CARRY_MXN": pd.DataFrame({"Close": up}, index=dates),
    }
    bt_fx._fx_frame = pd.DataFrame({"USD": np.ones(len(dates)), "MXN": np.ones(len(dates))}, index=dates)
    bt_fx._short_rates_df = pd.DataFrame({"USD": np.full(len(dates), 1.0), "MXN": np.full(len(dates), 7.0)}, index=dates)
    bt_fx._ext_macro_df = pd.DataFrame({"usdkrw": np.full(len(dates), 1200.0), "us3m": np.full(len(dates), 1.0), "us10y": np.full(len(dates), 2.0), "vix": np.full(len(dates), 15.0), "wti": np.full(len(dates), 60.0), "dxy": np.full(len(dates), 95.0)}, index=dates)
    bt_fx._prepare_matrices()
    res_fx = bt_fx.run_simulation()
    assert res_fx.metrics["total_futures_roll_bps"] == pytest.approx(0.0, abs=1e-6)


def test_monthly_cov_horizon_matched_bimonthly_chaining_and_transition() -> None:
    rng = np.random.default_rng(19)
    dates = pd.bdate_range("2018-01-01", "2024-12-31")
    n = len(dates)
    # Daily peer bond with high vol early (2018-2023) and calm vol in final 120 bars (ratio < 0.7)
    peer_r = rng.normal(0.0001, 0.14 / math.sqrt(252.0), size=n)
    peer_r[-120:] = rng.normal(0.0001, 0.05 / math.sqrt(252.0), size=120)
    peer_px = 100.0 * np.cumprod(1.0 + peer_r)

    # BOND_FR_10Y (monthly, alphabetically BEFORE BOND_MX_10Y) and BOND_MX_10Y (bi-monthly!)
    # share common factor so true correlation > 0.75.
    fr_r = np.zeros(n, dtype=np.float64)
    mx_r = np.zeros(n, dtype=np.float64)
    ym = dates.year * 12 + dates.month
    uniq_ym = np.unique(ym)
    prev_oe = -1
    prev_mx_oe = -1
    for m_i, m_val in enumerate(uniq_ym):
        oe = int(np.where(ym == m_val)[0][-1])
        nxt_bars = np.where((ym == m_val + 1) & (dates.day >= 15))[0]
        if len(nxt_bars) == 0:
            prev_oe = oe
            continue
        jb = int(nxt_bars[0])
        if prev_oe >= 0:
            p_m = peer_px[oe] / peer_px[prev_oe] - 1.0
            fr_r[jb] = 0.85 * p_m + rng.normal(0.0, 0.004)
            if m_i % 2 == 0:
                if prev_mx_oe >= 0:
                    p_2m = peer_px[oe] / peer_px[prev_mx_oe] - 1.0
                    mx_r[jb] = 0.85 * p_2m + rng.normal(0.0, 0.006)
                prev_mx_oe = oe
        prev_oe = oe
        if prev_mx_oe < 0:
            prev_mx_oe = oe

    fr_px = 100.0 * np.cumprod(1.0 + fr_r)
    mx_px = 100.0 * np.cumprod(1.0 + mx_r)
    # Add a 10-bar daily-ETF transition cluster right at the tail of BOND_FR_10Y (<25% of 120d window)
    fr_px_tr = fr_px.copy()
    fr_px_tr[-10:] = fr_px_tr[-11] * np.cumprod(1.0 + rng.normal(0.0, 0.005, size=10))

    mkts = ["BOND_DE_10Y", "BOND_FR_10Y", "BOND_MX_10Y"]
    panels = {
        "BOND_DE_10Y": pd.DataFrame({"Close": peer_px}, index=dates),
        "BOND_FR_10Y": pd.DataFrame({"Close": fr_px_tr}, index=dates),
        "BOND_MX_10Y": pd.DataFrame({"Close": mx_px}, index=dates),
    }

    bt_raw = Historical30YrBacktester(
        markets=mkts, base_currency="USD", use_fx_conversion=False,
        use_monthly_cov_for_step_bonds=True, monthly_cov_vol_scale_mode="raw",
    )
    bt_raw._panels = {k: v.copy() for k, v in panels.items()}
    bt_raw._prepare_matrices()
    bt_raw._refresh_np_cache()
    cov_raw, vol_raw, _ = bt_raw.compute_covariance_matrix(pd.Timestamp("2024-12-30"))

    bt_hm = Historical30YrBacktester(
        markets=mkts, base_currency="USD", use_fx_conversion=False,
        use_monthly_cov_for_step_bonds=True, monthly_cov_vol_scale_mode="horizon_matched",
    )
    bt_hm._panels = {k: v.copy() for k, v in panels.items()}
    bt_hm._prepare_matrices()
    bt_hm._refresh_np_cache()
    cov_hm, vol_hm, _ = bt_hm.compute_covariance_matrix(pd.Timestamp("2024-12-30"))

    # Even though BOND_FR_10Y is monthly and alphabetically before bi-monthly BOND_MX_10Y,
    # chaining recovers strong positive cross-bond correlation!
    rho_fr_mx = float(cov_raw[1, 2] / math.sqrt(max(1e-18, cov_raw[1, 1] * cov_raw[2, 2])))
    assert rho_fr_mx > 0.55
    # Horizon-matched mode scales down 36m bond vol to match calm 60d peer vol
    assert vol_hm[1] < vol_raw[1] * 0.70
    assert vol_hm[2] < vol_raw[2] * 0.70


def test_unfunded_fx_matched_funded_vol_preserves_risk_budget() -> None:
    mkts = ["SP500", "GOLD", "FX_CARRY_MXN", "FX_CARRY_BRL"]
    up = np.linspace(100.0, 128.0, 260)
    cov = np.diag([0.14 ** 2, 0.12 ** 2, 0.12 ** 2, 0.14 ** 2]) / 252.0
    vols = np.array([0.14, 0.12, 0.12, 0.14])
    q_calm = {
        "dominant_quadrant": "Q1_GOLDILOCKS",
        "quadrant_probs": {"Q1_GOLDILOCKS": 0.8, "Q2_REFLATION": 0.1, "Q3_STAGFLATION": 0.05, "Q4_DEFLATION_BUST": 0.05},
        "growth_z": 0.8, "inflation_z": 0.0, "rate_shock_z": 0.0, "stress_z": 0.0, "us3m_rate": 0.03,
    }
    common_kw = dict(
        markets=mkts, p_valid_map={m: up for m in mkts}, loc_valid_map={m: up for m in mkts},
        started_map={m: True for m in mkts}, cov=cov, ann_vols=vols, quadrant_state=q_calm,
        alphas={m: 0.0 for m in mkts}, friction_config={},
        liquidity_caps={m: 0.50 if m in ("SP500", "GOLD") else 0.15 for m in mkts},
        is_crisis=False, rolling_drawdown=0.0, current_weights={},
        equity_core_weights={"SP500": 0.80},
        short_rates_latest={"USD": 0.03, "MXN": 0.10, "BRL": 0.11},
        base_currency="USD",
    )
    eng_add = MultiAssetPortfolioEngine(
        enable_global_20c_expansion=True, max_gross_leverage=1.0,
        unfunded_fx_carry_overlay=True, fx_overlay_vol_budget=0.03, fx_overlay_max_gross=0.25,
        fx_overlay_vol_target_mode="additive",
    )
    w_add, t_add = eng_add.allocate_multi_asset(**common_kw)

    eng_mv = MultiAssetPortfolioEngine(
        enable_global_20c_expansion=True, max_gross_leverage=1.0,
        unfunded_fx_carry_overlay=True, fx_overlay_vol_budget=0.03, fx_overlay_max_gross=0.25,
        fx_overlay_vol_target_mode="matched_funded_vol",
    )
    w_mv, t_mv = eng_mv.allocate_multi_asset(**common_kw)

    assert t_add["ex_ante_vol_1x"] > t_add["funded_vol_pre_fx"]
    assert t_mv["ex_ante_vol_1x"] <= t_mv["funded_vol_pre_fx"] + 1e-4
    assert t_mv["fx_overlay_gross"] > 0.0
    assert t_mv["funded_gross"] < t_add["funded_gross"]
    assert sum(abs(v) for k, v in w_mv.items() if k.startswith("FX_CARRY_")) == pytest.approx(t_mv["fx_overlay_gross"], abs=1e-3)
    assert sum(abs(v) for k, v in w_mv.items() if not k.startswith("FX_CARRY_")) == pytest.approx(t_mv["funded_gross"], abs=1e-3)


def test_sor_vehicle_alignment_and_gross_financing_metrics() -> None:
    """SmartOrderRouter exposes conservative 25 bps default vs 15 bps backtest ref; backtester reports gross repo bps."""
    from src.execution.smart_order_router import SmartOrderRouter

    sor = SmartOrderRouter()
    vr_def = sor.select_optimal_execution_vehicle("SPY", market="SP500", order_notional_usd=100_000.0)
    assert vr_def["estimated_borrow_spread_bps"] == 25.0
    assert vr_def["reference_backtest_repo_spread_bps"] == 15.0
    assert vr_def["financing_basis"] == "GROSS_NOTIONAL_REPO"
    assert vr_def["exempt_index_stt"] is True

    vr_inst = sor.select_optimal_execution_vehicle(
        "SPY",
        market="SP500",
        order_notional_usd=100_000.0,
        repo_spread_bps=sor.INSTITUTIONAL_FUTURES_REPO_SPREAD_BPS,
        gross_financing_mode=False,
    )
    assert vr_inst["estimated_borrow_spread_bps"] == 15.0
    assert vr_inst["estimated_annual_savings_bps"] == pytest.approx(54.0)
    assert vr_inst["financing_basis"] == "DEBT_ONLY_REPO"

    dates = pd.bdate_range("2020-01-01", periods=280)
    sp = pd.DataFrame({"Close": np.linspace(100.0, 130.0, len(dates))}, index=dates)
    gld = pd.DataFrame({"Close": np.linspace(100.0, 115.0, len(dates))}, index=dates)

    def _run_veh(on_gross: bool):
        bt = Historical30YrBacktester(
            start_date=str(dates[0].date()),
            end_date=str(dates[-1].date()),
            markets=["SP500", "GOLD"],
            base_currency="USD",
            use_fx_conversion=False,
            max_gross_leverage=1.0,
            execution_vehicle_mode="futures_repo",
            futures_borrow_spread_bps=15.0,
            futures_exempt_index_stt=True,
            futures_financing_on_gross=on_gross,
            enable_multi_asset_engine=True,
        )
        bt._panels = {"SP500": sp.copy(), "GOLD": gld.copy()}
        bt._prepare_matrices()
        return bt.run_simulation()

    r_debt = _run_veh(False)
    r_gross = _run_veh(True)
    assert r_debt.metrics["futures_financing_basis"] == "DEBT_ONLY"
    assert r_debt.metrics["futures_exempt_index_stt"] is True
    assert r_debt.metrics["estimated_gross_notional_repo_spread_bps"] >= 0.0
    assert r_gross.metrics["futures_financing_basis"] == "GROSS_NOTIONAL"
    assert r_gross.metrics["total_funding_debt_bps"] >= r_debt.metrics["total_funding_debt_bps"]
    assert r_gross.metrics["total_funding_debt_bps"] == pytest.approx(
        r_gross.metrics["estimated_gross_notional_repo_spread_bps"], abs=0.2
    )
