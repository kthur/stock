"""
tests/test_multi_asset_return_improvements_20261226.py — Regression Suite for Multi-Asset Long-Term Return Improvements.
"""

from __future__ import annotations

import numpy as np
import pytest

from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.multi_asset_engine import MultiAssetPortfolioEngine


def test_multi_asset_defaults_and_explicit_overrides() -> None:
    bt_usd = Historical30YrBacktester(markets="MULTI_ASSET", base_currency="USD")
    assert bt_usd.enable_multi_asset_engine is True
    assert bt_usd.enable_dynamic_fx_hedge is False  # USDKRW hedge must not fire by default in USD base
    assert bt_usd.vol_parity_exp == pytest.approx(0.0)
    assert bt_usd.damp_rel_drift_bypass == pytest.approx(0.50)
    assert bt_usd.multi_asset_engine.cash_corr_blend == pytest.approx(1.0)
    assert bt_usd.multi_asset_engine.cash_corr_gamma == pytest.approx(1.2)
    assert bt_usd.multi_asset_engine.safe_cash_max_deploy == pytest.approx(0.68)

    bt_nofx = Historical30YrBacktester(markets="MULTI_ASSET", base_currency="KRW", use_fx_conversion=False)
    assert bt_nofx.enable_dynamic_fx_hedge is False  # Never apply swap-carry drag without FX conversion

    bt_krw = Historical30YrBacktester(markets="MULTI_ASSET", base_currency="KRW", use_fx_conversion=True)
    assert bt_krw.enable_dynamic_fx_hedge is True

    # Explicit overrides stay respected
    bt_ovr = Historical30YrBacktester(
        markets="MULTI_ASSET",
        base_currency="USD",
        enable_dynamic_fx_hedge=True,
        vol_parity_exp=0.60,
        damp_rel_drift_bypass=0.0,
    )
    assert bt_ovr.enable_dynamic_fx_hedge is True
    assert bt_ovr.vol_parity_exp == pytest.approx(0.60)
    assert bt_ovr.damp_rel_drift_bypass == pytest.approx(0.0)

    # Legacy Base18 equity-only defaults remain untouched
    bt18 = Historical30YrBacktester(markets="GLOBAL", base_currency="KRW")
    assert bt18.enable_multi_asset_engine is False
    assert bt18.enable_dynamic_fx_hedge is False
    assert bt18.vol_parity_exp == pytest.approx(0.30)
    assert bt18.damp_rel_drift_bypass == pytest.approx(0.0)


def test_multi_asset_engine_defaults() -> None:
    ma = MultiAssetPortfolioEngine()
    assert ma.cash_corr_blend == pytest.approx(1.0)
    assert ma.cash_corr_gamma == pytest.approx(1.2)
    assert ma.include_credit_in_cash_corr_solver is False
    assert ma.safe_cash_max_deploy == pytest.approx(0.68)


def test_fx_hedge_telemetry_and_state_consistent_when_inactive(monkeypatch: pytest.MonkeyPatch) -> None:
    """When base_currency != 'KRW' or use_fx_conversion=False, compute_dynamic_fx_hedge_ratio must not run and telemetry stays 0.0."""
    import pandas as pd

    dates = pd.bdate_range("2020-01-01", periods=320)
    fx_path = np.concatenate([
        np.full(240, 1000.0),
        np.linspace(1000.0, 1600.0, 30),
        np.linspace(1580.0, 1300.0, 50),
    ])
    sp_df = pd.DataFrame({"Close": np.linspace(100.0, 150.0, len(dates))}, index=dates)
    kr_df = pd.DataFrame({"Close": np.linspace(2000.0, 3000.0, len(dates))}, index=dates)
    gld_df = pd.DataFrame({"Close": np.linspace(100.0, 130.0, len(dates))}, index=dates)
    fx_df = pd.DataFrame({"USD": np.ones(len(dates)), "KRW": 1.0 / fx_path}, index=dates)
    macro_df = pd.DataFrame(
        {
            "usdkrw": fx_path,
            "us3m": np.full(len(dates), 5.0),
            "us10y": np.full(len(dates), 4.0),
            "vix": np.full(len(dates), 16.0),
            "wti": np.full(len(dates), 70.0),
            "dxy": np.full(len(dates), 100.0),
        },
        index=dates,
    )

    calls = {"count": 0}
    orig_fn = MultiAssetPortfolioEngine.compute_dynamic_fx_hedge_ratio

    def _spy(self, macro_state, is_crisis, end_idx, usdkrw_arr):
        calls["count"] += 1
        return orig_fn(self, macro_state, is_crisis, end_idx, usdkrw_arr)

    monkeypatch.setattr(MultiAssetPortfolioEngine, "compute_dynamic_fx_hedge_ratio", _spy)

    for base_ccy, use_fx in (("KRW", False), ("USD", True)):
        bt = Historical30YrBacktester(
            start_date=str(dates[0].date()),
            end_date=str(dates[-1].date()),
            markets=["SP500", "KOSPI", "GOLD"],
            base_currency=base_ccy,
            use_fx_conversion=use_fx,
            enable_dynamic_fx_hedge=True,
            max_gross_leverage=1.0,
            enable_multi_asset_engine=True,
        )
        bt._panels = {"SP500": sp_df.copy(), "KOSPI": kr_df.copy(), "GOLD": gld_df.copy()}
        bt._ext_macro_df = macro_df.copy()
        bt._fx_frame = fx_df.copy() if use_fx else None
        bt._prepare_matrices()
        assert bt._is_dynamic_fx_hedge_active() is False
        bt.run_simulation()
        assert bt._last_quadrant_telemetry.get("fx_hedge_ratio") == 0.0
    assert calls["count"] == 0


def test_credit_excluded_from_cash_corr_solver_by_default() -> None:
    """Default include_credit_in_cash_corr_solver=False keeps CREDIT_* at 0.0 in non-crisis solver while opt-in True restores it."""
    mkts = ["SP500", "GOLD", "IEF", "CREDIT_HY", "CREDIT_IG", "CREDIT_EM"]
    idx = np.arange(280, dtype=np.float64)
    p_map = {
        "SP500": 100.0 * np.exp(0.0005 * idx),
        "GOLD": 100.0 * np.exp(0.0003 * idx),
        "IEF": 100.0 * np.exp(0.0002 * idx),
        "CREDIT_HY": 100.0 * np.exp(0.0004 * idx),
        "CREDIT_IG": 100.0 * np.exp(0.0003 * idx),
        "CREDIT_EM": 100.0 * np.exp(0.0004 * idx),
    }
    cov = np.diag([0.16 ** 2, 0.14 ** 2, 0.07 ** 2, 0.08 ** 2, 0.06 ** 2, 0.09 ** 2]) / 252.0
    vols = np.array([0.16, 0.14, 0.07, 0.08, 0.06, 0.09])
    q_state = {
        "quadrant_probs": {"Q1_GOLDILOCKS": 0.70, "Q2_REFLATION": 0.15, "Q3_STAGFLATION": 0.05, "Q4_DEFLATION_BUST": 0.10},
        "growth_z": 0.8,
        "inflation_z": 0.0,
        "rate_shock_z": -0.2,
        "stress_z": 0.0,
        "us3m_rate": 0.02,
        "corr_eq_bond_60d": -0.30,
        "vix_term_ratio": 1.10,
        "vix_level": 14.0,
    }
    kwargs = dict(
        markets=mkts,
        p_valid_map=p_map,
        loc_valid_map=p_map,
        started_map={m: True for m in mkts},
        cov=cov,
        ann_vols=vols,
        quadrant_state=q_state,
        alphas={m: 0.0 for m in mkts},
        friction_config={},
        liquidity_caps={m: 0.45 for m in mkts},
        is_crisis=False,
        rolling_drawdown=0.0,
        current_weights={},
        equity_core_weights={"SP500": 0.80},
    )
    w_def, _ = MultiAssetPortfolioEngine().allocate_multi_asset(**kwargs)
    assert w_def["CREDIT_HY"] == 0.0
    assert w_def["CREDIT_IG"] == 0.0
    assert w_def["CREDIT_EM"] == 0.0
    assert w_def["SP500"] > 0.0

    w_opt, _ = MultiAssetPortfolioEngine(include_credit_in_cash_corr_solver=True).allocate_multi_asset(**kwargs)
    assert (w_opt["CREDIT_HY"] + w_opt["CREDIT_IG"] + w_opt["CREDIT_EM"]) > 0.0


def test_explicit_fx_hedge_does_not_charge_phantom_swap_drag_without_fx_or_non_krw() -> None:
    """Explicit enable_dynamic_fx_hedge=True must not deduct phantom swap carry when use_fx_conversion=False or base_currency!='KRW'."""
    import pandas as pd

    dates = pd.bdate_range("2020-01-01", periods=320)
    # Construct USD/KRW overshoot reversal pattern so compute_dynamic_fx_hedge_ratio fires > 0.55
    fx_path = np.concatenate([
        np.full(240, 1000.0),
        np.linspace(1000.0, 1600.0, 30),
        np.linspace(1580.0, 1300.0, 50),
    ])
    # Include KOSPI (KRW) alongside SP500 (USD) so is_foreign_non_fx is True in BOTH KRW and USD bases.
    sp_df = pd.DataFrame({"Close": np.linspace(100.0, 150.0, len(dates))}, index=dates)
    kr_df = pd.DataFrame({"Close": np.linspace(2000.0, 3000.0, len(dates))}, index=dates)
    gld_df = pd.DataFrame({"Close": np.linspace(100.0, 130.0, len(dates))}, index=dates)
    fx_df = pd.DataFrame({"USD": np.ones(len(dates)), "KRW": 1.0 / fx_path}, index=dates)
    macro_df = pd.DataFrame(
        {
            "usdkrw": fx_path,
            "us3m": np.full(len(dates), 5.0),  # High US carry so swap_drag_annual > 0
            "us10y": np.full(len(dates), 4.0),
            "vix": np.full(len(dates), 16.0),
            "wti": np.full(len(dates), 70.0),
            "dxy": np.full(len(dates), 100.0),
        },
        index=dates,
    )

    def _run(base_ccy: str, use_fx: bool, hedge: bool) -> float:
        bt = Historical30YrBacktester(
            start_date=str(dates[0].date()),
            end_date=str(dates[-1].date()),
            markets=["SP500", "KOSPI", "GOLD"],
            base_currency=base_ccy,
            use_fx_conversion=use_fx,
            enable_dynamic_fx_hedge=hedge,
            max_gross_leverage=1.0,
            enable_multi_asset_engine=True,
        )
        bt._panels = {"SP500": sp_df.copy(), "KOSPI": kr_df.copy(), "GOLD": gld_df.copy()}
        bt._ext_macro_df = macro_df.copy()
        bt._fx_frame = fx_df.copy() if use_fx else None
        bt._prepare_matrices()
        res = bt.run_simulation()
        return float(res.final_equity)

    # Confirm the FX hedge trigger fires (> 0.55) on the constructed path
    assert MultiAssetPortfolioEngine(enable_dynamic_fx_hedge=True).compute_dynamic_fx_hedge_ratio(
        {"us3m_rate": 0.05}, False, len(fx_path), fx_path
    ) >= 0.55

    # Without FX conversion (KRW no-FX) or in USD base, equity must match hedge=False exactly (zero phantom carry drag)
    assert _run("KRW", False, True) == pytest.approx(_run("KRW", False, False), rel=1e-12)
    assert _run("USD", True, True) == pytest.approx(_run("USD", True, False), rel=1e-12)


def test_live_defensive_allocations_respects_reverted_safe_cash_max_deploy() -> None:
    """Default safe_cash_max_deploy=0.68 must bound non-crisis live safe-haven deployment to <= 68% of free room."""
    import pandas as pd

    ma = MultiAssetPortfolioEngine()
    ma_90 = MultiAssetPortfolioEngine(safe_cash_max_deploy=0.90)
    idx = pd.bdate_range("2024-01-01", periods=280)
    etf_prices_4 = {
        "GLD": pd.DataFrame({"Close": np.linspace(180.0, 260.0, len(idx))}, index=idx),
        "IEF": pd.DataFrame({"Close": np.linspace(90.0, 108.0, len(idx))}, index=idx),
        "TLT": pd.DataFrame({"Close": np.linspace(90.0, 112.0, len(idx))}, index=idx),
        "SHY": pd.DataFrame({"Close": np.linspace(80.0, 86.0, len(idx))}, index=idx),
    }
    q_state = {
        "dominant_quadrant": "Q1_GOLDILOCKS",
        "growth_z": 0.0,
        "inflation_z": 0.1,
        "rate_shock_z": -0.3,
        "stress_z": 0.2,
        "us3m_rate": 0.01,
        "corr_eq_bond_60d": -0.80,  # Pushes sh_frac > 0.85 if safe_cash_max_deploy were 0.90
    }
    _, _, safe_w_def = ma.build_live_defensive_allocations(
        quadrant_state=q_state,
        current_equity_weight_sum=0.0,
        regime_2d="SIDEWAYS_LOW_VOL",
        etf_prices=etf_prices_4,
        allow_bull_overlay=False,
    )
    _, _, safe_w_90 = ma_90.build_live_defensive_allocations(
        quadrant_state=q_state,
        current_equity_weight_sum=0.0,
        regime_2d="SIDEWAYS_LOW_VOL",
        etf_prices=etf_prices_4,
        allow_bull_overlay=False,
    )
    assert safe_w_90 > 0.70
    assert safe_w_def <= 0.68 + 0.001


def test_bull_high_vol_blend_scoped_to_multi_asset_only() -> None:
    eq_mkts = ["SP500", "NASDAQ"]
    # High-vol leader (NASDAQ) vs lower-vol laggard (SP500)
    cov = np.diag([0.12 ** 2 / 252.0, 0.30 ** 2 / 252.0])
    vols = np.array([0.12, 0.30])
    scores = {"SP500": 0.2, "NASDAQ": 0.8}
    loc_map = {"SP500": np.linspace(100.0, 120.0, 260), "NASDAQ": np.linspace(100.0, 150.0, 260)}

    bt_ma = Historical30YrBacktester(markets="MULTI_ASSET", base_currency="USD")
    w_ma_bhv, _ = bt_ma._compute_equity_core_weights(
        eq_markets=eq_mkts, eq_cov=cov, eq_vols=vols,
        eff_regime="BULL_HIGH_VOL", is_expansion=True, trending=eq_mkts,
        scores=scores, loc_valid_map=loc_map, alphas={"SP500": 0.0, "NASDAQ": 0.0},
        current_weights={}, max_exp=1.0, eff_max_single=0.90,
        is_crisis=False, eq_is_multi=False,
    )
    w_ma_shv, _ = bt_ma._compute_equity_core_weights(
        eq_markets=eq_mkts, eq_cov=cov, eq_vols=vols,
        eff_regime="SIDEWAYS_HIGH_VOL", is_expansion=False, trending=eq_mkts,
        scores=scores, loc_valid_map=loc_map, alphas={"SP500": 0.0, "NASDAQ": 0.0},
        current_weights={}, max_exp=1.0, eff_max_single=0.90,
        is_crisis=False, eq_is_multi=False,
    )
    # Multi-asset BULL_HIGH_VOL keeps full conviction weights (0.80 NASDAQ)
    assert w_ma_bhv["NASDAQ"] > w_ma_shv["NASDAQ"]
    assert w_ma_bhv["NASDAQ"] == pytest.approx(0.80, abs=1e-4)

    # Legacy Base18 keeps min-var/inv-vol blend in BULL_HIGH_VOL for invariance
    bt18 = Historical30YrBacktester(markets="GLOBAL", base_currency="KRW")
    w18_bhv, _ = bt18._compute_equity_core_weights(
        eq_markets=eq_mkts, eq_cov=cov, eq_vols=vols,
        eff_regime="BULL_HIGH_VOL", is_expansion=True, trending=eq_mkts,
        scores=scores, loc_valid_map=loc_map, alphas={"SP500": 0.0, "NASDAQ": 0.0},
        current_weights={}, max_exp=1.0, eff_max_single=0.90,
        is_crisis=False, eq_is_multi=False,
    )
    assert w18_bhv["NASDAQ"] < 0.70


def test_rebalance_log_reconciles_friction_and_logs_crisis_rotations() -> None:
    """rebalance_log must log intra-period crisis rotations, non-zero friction_cost, signal/exec dates, and cap-safe rounded weights."""
    import pandas as pd

    dates = pd.bdate_range("2020-01-01", periods=320)
    # Sharp equity selloff + VIX spike between scheduled rebalance bars to trigger intra-period crisis rotation
    sp = np.concatenate([
        np.linspace(100.0, 140.0, 200),
        np.linspace(140.0, 88.0, 20),
        np.linspace(89.0, 110.0, 100),
    ])
    vix = np.concatenate([
        np.full(200, 14.0),
        np.full(20, 48.0),
        np.full(100, 18.0),
    ])
    # Include 6 assets (> 5) so is_multi_global is True and intra-period crisis rotation branch executes
    mkts = ["SP500", "NASDAQ", "KOSPI", "GOLD", "IEF", "SHY"]
    panels = {
        "SP500": pd.DataFrame({"Close": sp}, index=dates),
        "NASDAQ": pd.DataFrame({"Close": sp * 1.1}, index=dates),
        "KOSPI": pd.DataFrame({"Close": sp * 20.0}, index=dates),
        "GOLD": pd.DataFrame({"Close": np.linspace(100.0, 145.0, len(dates))}, index=dates),
        "IEF": pd.DataFrame({"Close": np.linspace(100.0, 115.0, len(dates))}, index=dates),
        "SHY": pd.DataFrame({"Close": np.linspace(100.0, 104.0, len(dates))}, index=dates),
    }
    macro_df = pd.DataFrame(
        {
            "usdkrw": np.full(len(dates), 1200.0),
            "us3m": np.full(len(dates), 2.0),
            "us10y": np.full(len(dates), 2.5),
            "vix": vix,
            "wti": np.full(len(dates), 65.0),
            "dxy": np.full(len(dates), 98.0),
        },
        index=dates,
    )
    bt = Historical30YrBacktester(
        start_date=str(dates[0].date()),
        end_date=str(dates[-1].date()),
        markets=mkts,
        base_currency="USD",
        use_fx_conversion=True,
        max_gross_leverage=1.0,
        enable_multi_asset_engine=True,
    )
    bt._panels = panels
    bt._ext_macro_df = macro_df
    bt._fx_frame = pd.DataFrame({"USD": np.ones(len(dates)), "KRW": np.full(len(dates), 1.0 / 1200.0)}, index=dates)
    bt._prepare_matrices()
    res = bt.run_simulation()

    assert len(res.rebalance_records) > 0
    for rec in res.rebalance_records:
        if rec["execution_date"] is not None:
            assert rec["execution_date"] > rec["signal_date"]
        assert rec["fx_hedge_ratio"] == 0.0
        assert sum(abs(v) for v in rec["weights"].values()) <= 1.0 + 1e-12
        if rec["friction_bps"] > 0.0:
            assert rec["friction_cost"] > 0.0
        assert rec["trigger"] in ("scheduled", "intra_period_crisis_rotation", "intra_period_crisis_exit")

    executed_recs = [r for r in res.rebalance_records if r["execution_bar_index"] < len(dates)]
    log_bps = sum(float(r["friction_bps"]) for r in executed_recs)
    ser_bps = float(res.friction_bps_series.sum())
    assert abs(log_bps - ser_bps) < 0.5, f"log_bps={log_bps} vs ser_bps={ser_bps}"


def test_lookahead_report_attachment_rejects_mismatched_config(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """--lookahead-report must refuse PASS stamping if config mismatches, file is missing, or only one flag is passed."""
    import json
    import pandas as pd

    from scripts import run_30year_historical_backtest as runner

    class _FakeBT:
        def __init__(self, **kw) -> None:
            self.start_date = kw.get("start_date", "1996-01-01")
            self.end_date = kw.get("end_date", "2026-08-31")
            self.initial_capital = float(kw.get("capital", kw.get("initial_capital", 100.0)))
            self.target_volatility = float(kw.get("target_volatility", 0.12))
            self.rebalance_freq_days = int(kw.get("rebalance_freq_days", 24))
            self.rebalance_offset = 0
            self.base_currency = str(kw.get("base_currency", "USD")).upper()
            self.use_fx_conversion = bool(kw.get("use_fx_conversion", True))
            self.markets = list(kw.get("markets") or ["MULTI_ASSET"])
            self.max_gross_leverage = float(kw.get("max_gross_leverage") or 1.0)
            self.execution_vehicle_mode = str(kw.get("execution_vehicle_mode", "cash_etf"))
            self.enable_dynamic_fx_hedge = False
            self.vol_parity_exp = 0.0
            self.damp_rel_drift_bypass = 0.5
            self.total_friction_multiplier = 1.0
            self.slippage_multiplier = 1.0
            self.multi_asset_engine = MultiAssetPortfolioEngine()
            self.data_pipeline = type("DP", (), {"get_synthetic_row_count": lambda _s: 0})()

        def run_simulation(self):
            return {"ok": True}

    class _FakeAnalytics:
        def __init__(self, **_kw) -> None:
            self.last_summary = None

        def analyze_simulation_result(self, **_kw):
            summary = {
                "metadata": {"lookahead_check_status": "NOT_RUN", "lookahead_bias_detected": None},
                "portfolio_overall": {"cagr_pct": 10.82, "sharpe_ratio": 0.89, "max_drawdown_pct": -18.13},
            }
            self.last_summary = summary
            return summary, pd.DataFrame(), pd.DataFrame()

        def export_all_artifacts(self, summary_payload, annual_df, crisis_df, output_dir):
            out = tmp_path / "summary.json"
            out.write_text(json.dumps(summary_payload), encoding="utf-8")
            return {"summary": str(out)}

    monkeypatch.setattr(runner, "Historical30YrBacktester", _FakeBT)
    monkeypatch.setattr(runner, "Historical30YrAnalytics", _FakeAnalytics)
    monkeypatch.setattr(runner, "print_executive_summary_table", lambda _s: None)

    valid_cfg = {
        "start_date": "1996-01-01",
        "end_date": "2026-08-31",
        "initial_capital": 72464.0,
        "target_volatility": 0.12,
        "rebalance_freq_days": 24,
        "rebalance_offset": 0,
        "base_currency": "USD",
        "use_fx_conversion": True,
        "markets": ["MULTI_ASSET"],
        "max_gross_leverage": 1.0,
        "execution_vehicle_mode": "cash_etf",
        "enable_dynamic_fx_hedge": False,
        "vol_parity_exp": 0.0,
        "damp_rel_drift_bypass": 0.5,
        "cash_corr_blend": 1.0,
        "cash_corr_gamma": 1.2,
        "include_credit_in_cash_corr_solver": False,
        "safe_cash_max_deploy": 0.68,
        "total_friction_multiplier": 1.0,
        "slippage_multiplier": 1.0,
    }
    base_metrics = {"base_cagr_pct": 10.82, "base_sharpe": 0.89, "base_mdd_pct": -18.13, "all_cuts_passed": True}

    # 1. Mismatched config (different rebalance_freq_days) must stay NOT_RUN even with identical metrics
    bad_rep = tmp_path / "bad_la.json"
    bad_cfg = {**valid_cfg, "rebalance_freq_days": 30}
    bad_rep.write_text(json.dumps({"modes": {"USD_1X": {**base_metrics, "config": bad_cfg}}}), encoding="utf-8")
    runner.run_30year_backtest(
        output_dir=tmp_path, capital=72464.0, base_currency="USD", markets=["MULTI_ASSET"],
        max_gross_leverage=1.0, lookahead_report=bad_rep, lookahead_mode="USD_1X",
    )
    meta_bad = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))["metadata"]
    assert meta_bad["lookahead_check_status"] == "NOT_RUN"
    assert meta_bad["lookahead_bias_detected"] is None

    # 2. Missing config block must stay NOT_RUN
    nocfg_rep = tmp_path / "nocfg_la.json"
    nocfg_rep.write_text(json.dumps({"modes": {"USD_1X": base_metrics}}), encoding="utf-8")
    runner.run_30year_backtest(
        output_dir=tmp_path, capital=72464.0, base_currency="USD", markets=["MULTI_ASSET"],
        max_gross_leverage=1.0, lookahead_report=nocfg_rep, lookahead_mode="USD_1X",
    )
    meta_nocfg = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))["metadata"]
    assert meta_nocfg["lookahead_check_status"] == "NOT_RUN"

    # 3. Exact matching config + metrics attaches PASS and lookahead_config_verified=True
    good_rep = tmp_path / "good_la.json"
    good_rep.write_text(json.dumps({"modes": {"USD_1X": {**base_metrics, "config": valid_cfg}}}), encoding="utf-8")
    runner.run_30year_backtest(
        output_dir=tmp_path, capital=72464.0, base_currency="USD", markets=["MULTI_ASSET"],
        max_gross_leverage=1.0, lookahead_report=good_rep, lookahead_mode="USD_1X",
    )
    meta_good = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))["metadata"]
    assert meta_good["lookahead_check_status"] == "PASS"
    assert meta_good["lookahead_bias_detected"] is False
    assert meta_good["lookahead_config_verified"] is True


def test_apply_extra_cost_stress_uses_friction_bps_series() -> None:
    """G2 extra cost stress must deduct on exact execution bars from friction_bps_series (including crisis bars)."""
    import pandas as pd

    from scripts.evaluate_phase3_promotion_gates import _apply_extra_cost_stress

    idx = pd.bdate_range("2020-01-01", periods=4)
    res = type(
        "Res",
        (),
        {
            "daily_returns": pd.Series([0.01, -0.02, 0.005, 0.002], index=idx),
            "friction_bps_series": pd.Series([0.0, 40.0, 100.0, 0.0], index=idx),
            # Deliberately omit idx[2] (e.g. crisis rotation) and put wrong decision date idx[0]
            "rebalance_records": [{"date": str(idx[0].date()), "friction_bps": 40.0}],
        },
    )()
    stressed = _apply_extra_cost_stress(res, extra_mult=0.5)
    assert stressed.loc[idx[0]] == pytest.approx(0.01)
    assert stressed.loc[idx[1]] == pytest.approx(-0.02 - 0.0020)
    assert stressed.loc[idx[2]] == pytest.approx(0.005 - 0.0050)
    assert stressed.loc[idx[3]] == pytest.approx(0.002)
