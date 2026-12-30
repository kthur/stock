"""
tests/test_core_30yr_return_defaults.py — Unit tests for M1 Core 30-Year Defaults & TR/DynLev Integration.
"""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path
from typing import Any, Dict

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import scripts.run_30year_historical_backtest as runner
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_30yr_pipeline import CaseInsensitiveDict, HistoricalDataPipeline
from src.backtest.multi_asset_engine import MultiAssetPortfolioEngine


def test_backtester_and_runner_defaults() -> None:
    """Historical30YrBacktester and run_30year_backtest default use_tr_etf_splice & dynamic_financing_leverage to True."""
    bt = Historical30YrBacktester(markets=["MULTI_ASSET"])
    assert bt.use_tr_etf_splice is True
    assert bt.dynamic_financing_leverage is True
    assert bt.multi_asset_engine.dynamic_financing_leverage is True
    # Preserved Phase 0-3 invariants
    assert bt.enable_cost_aware_solver is False
    assert bt.vol_parity_exp == pytest.approx(0.0)
    assert bt.damp_rel_drift_bypass == pytest.approx(0.50)

    sig = inspect.signature(runner.run_30year_backtest)
    assert sig.parameters["use_tr_etf_splice"].default is True
    assert sig.parameters["dynamic_financing_leverage"].default is True


def test_backtester_explicit_false_overrides_honored() -> None:
    """Explicit use_tr_etf_splice=False / dynamic_financing_leverage=False remain 100% honored."""
    bt = Historical30YrBacktester(
        markets=["MULTI_ASSET"],
        use_tr_etf_splice=False,
        dynamic_financing_leverage=False,
    )
    assert bt.use_tr_etf_splice is False
    assert bt.dynamic_financing_leverage is False
    assert bt.multi_asset_engine.dynamic_financing_leverage is False


def test_cli_argparse_tr_and_dynlev_defaults_and_negations(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """CLI defaults to True and supports --no-tr-etf-splice / --no-dynamic-financing-leverage and positive flags."""
    captured: Dict[str, Any] = {}

    def _fake_run(**kwargs: Any) -> int:
        captured.clear()
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(runner, "run_30year_backtest", _fake_run)

    # 1. Default invocation
    monkeypatch.setattr(sys, "argv", ["run_30year_historical_backtest.py", "--output-dir", str(tmp_path)])
    assert runner.main() == 0
    assert captured["use_tr_etf_splice"] is True
    assert captured["dynamic_financing_leverage"] is True

    # 2. Explicit --no-* negation flags
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_30year_historical_backtest.py",
            "--output-dir",
            str(tmp_path),
            "--no-tr-etf-splice",
            "--no-dynamic-financing-leverage",
        ],
    )
    assert runner.main() == 0
    assert captured["use_tr_etf_splice"] is False
    assert captured["dynamic_financing_leverage"] is False

    # 3. Explicit positive flags
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_30year_historical_backtest.py",
            "--output-dir",
            str(tmp_path),
            "--use-tr-etf-splice",
            "--dynamic-financing-leverage",
        ],
    )
    assert runner.main() == 0
    assert captured["use_tr_etf_splice"] is True
    assert captured["dynamic_financing_leverage"] is True


def test_runner_opt_defaults_alignment_with_lookahead_report(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """_opt_defaults in run_30year_historical_backtest.py aligns with True defaults and detects False mismatch."""

    class _FakeBT:
        def __init__(self, **kwargs: Any) -> None:
            self.start_date = kwargs.get("start_date", "1996-01-01")
            self.end_date = kwargs.get("end_date", "2026-08-31")
            self.initial_capital = float(kwargs.get("initial_capital", 72464.0))
            self.target_volatility = float(kwargs.get("target_volatility", 0.12))
            self.rebalance_freq_days = int(kwargs.get("rebalance_freq_days", 24))
            self.rebalance_offset = 0
            self.base_currency = str(kwargs.get("base_currency", "USD")).upper()
            self.use_fx_conversion = bool(kwargs.get("use_fx_conversion", True))
            self.markets = list(kwargs.get("markets") or ["MULTI_ASSET"])
            self.max_gross_leverage = float(kwargs.get("max_gross_leverage") or 1.0)
            self.execution_vehicle_mode = str(kwargs.get("execution_vehicle_mode", "cash_etf"))
            self.enable_dynamic_fx_hedge = False
            self.vol_parity_exp = 0.0
            self.damp_rel_drift_bypass = 0.5
            self.total_friction_multiplier = 1.0
            self.slippage_multiplier = 1.0
            self.use_tr_etf_splice = bool(kwargs.get("use_tr_etf_splice", True))
            self.staggered_signal_only = bool(kwargs.get("staggered_signal_only", False))
            self.dynamic_financing_leverage = bool(kwargs.get("dynamic_financing_leverage", True))
            self.financing_hurdle_spread_bps = float(kwargs.get("financing_hurdle_spread_bps", 100.0))
            self.cost_efficiency_k = float(kwargs.get("cost_efficiency_k", 130.0))
            self.multi_asset_engine = MultiAssetPortfolioEngine()
            self.data_pipeline = type("DP", (), {"get_synthetic_row_count": lambda _s: 0})()

        def run_simulation(self) -> Dict[str, Any]:
            return {"ok": True}

    class _FakeAnalytics:
        def __init__(self, **_kw: Any) -> None:
            pass

        def analyze_simulation_result(self, **_kw: Any):
            summary = {
                "metadata": {"lookahead_check_status": "NOT_RUN", "lookahead_bias_detected": None},
                "portfolio_overall": {"cagr_pct": 11.38, "sharpe_ratio": 0.95, "max_drawdown_pct": -19.16},
            }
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
        "use_tr_etf_splice": True,
        "dynamic_financing_leverage": True,
    }
    base_metrics = {"base_cagr_pct": 11.38, "base_sharpe": 0.95, "base_mdd_pct": -19.16, "all_cuts_passed": True}
    la_rep = tmp_path / "la.json"
    la_rep.write_text(json.dumps({"modes": {"USD_1X": {**base_metrics, "config": valid_cfg}}}), encoding="utf-8")

    # Matching default True/True -> PASS
    runner.run_30year_backtest(
        output_dir=tmp_path,
        capital=72464.0,
        base_currency="USD",
        markets=["MULTI_ASSET"],
        max_gross_leverage=1.0,
        lookahead_report=la_rep,
        lookahead_mode="USD_1X",
    )
    meta_ok = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))["metadata"]
    assert meta_ok["lookahead_check_status"] == "PASS"
    assert meta_ok["lookahead_config_verified"] is True

    # Mismatched explicit False -> NOT_RUN
    runner.run_30year_backtest(
        output_dir=tmp_path,
        capital=72464.0,
        base_currency="USD",
        markets=["MULTI_ASSET"],
        max_gross_leverage=1.0,
        lookahead_report=la_rep,
        lookahead_mode="USD_1X",
        use_tr_etf_splice=False,
    )
    meta_mismatch = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))["metadata"]
    assert meta_mismatch["lookahead_check_status"] == "NOT_RUN"


def test_missing_tr_parquet_graceful_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Missing data/cache/tr_etf_experiment/*_tr.parquet fails safe and retains local synthetic prices."""
    import src.backtest.historical_30yr_backtester as bt_mod

    dates = pd.bdate_range("2020-01-01", periods=80)
    sp_df = pd.DataFrame({"Close": np.linspace(100.0, 125.0, len(dates))}, index=dates)
    ks_df = pd.DataFrame({"Close": np.linspace(2000.0, 2200.0, len(dates))}, index=dates)
    panels = CaseInsensitiveDict({"SP500": sp_df, "KOSPI": ks_df})

    monkeypatch.setattr(bt_mod, "TRADING_SYSTEM_DIR", tmp_path)
    dp = HistoricalDataPipeline(cache_dir=str(tmp_path / "hist_cache"), use_cache=False, auto_download=False)

    bt_tr = Historical30YrBacktester(
        data_pipeline=dp,
        start_date="2020-01-01",
        end_date="2020-04-30",
        markets=["SP500", "KOSPI"],
        use_fx_conversion=False,
        use_tr_etf_splice=True,
    )
    bt_tr._panels = panels
    bt_tr._prepare_matrices()

    bt_no_tr = Historical30YrBacktester(
        data_pipeline=dp,
        start_date="2020-01-01",
        end_date="2020-04-30",
        markets=["SP500", "KOSPI"],
        use_fx_conversion=False,
        use_tr_etf_splice=False,
    )
    bt_no_tr._panels = panels
    bt_no_tr._prepare_matrices()

    pd.testing.assert_frame_equal(bt_tr._local_price_matrix, bt_no_tr._local_price_matrix)
    pd.testing.assert_frame_equal(bt_tr._price_matrix, bt_no_tr._price_matrix)
    pd.testing.assert_frame_equal(bt_tr._return_matrix, bt_no_tr._return_matrix)


def test_dynamic_financing_leverage_noop_at_1x_and_throttles_high_cd91() -> None:
    """dynamic_financing_leverage=True is a strict no-op at 1.0x and throttles >1.0x under high CD91 rates."""
    rng = np.random.default_rng(42)
    n_bars = 300
    markets = ["SP500", "NASDAQ", "KOSPI", "GOLD", "IEF", "TLT", "COMMODITY_DBC"]
    # Positive uptrending prices so multi-asset engine sees positive momentum
    p_valid_map: Dict[str, np.ndarray] = {}
    loc_valid_map: Dict[str, np.ndarray] = {}
    ret_cols = []
    for i, m in enumerate(markets):
        drift = 0.0007 if m in ("SP500", "NASDAQ", "GOLD", "IEF") else 0.0004
        vol = 0.011 if m in ("SP500", "NASDAQ") else 0.007
        r = drift + vol * rng.standard_normal(n_bars)
        p = 100.0 * np.cumprod(1.0 + r)
        p_valid_map[m] = p
        loc_valid_map[m] = p
        ret_cols.append(r)

    ret_mat = np.column_stack(ret_cols)
    cov = np.cov(ret_mat, rowvar=False)
    ann_vols = np.sqrt(np.diag(cov) * 252.0)
    started_map = {m: True for m in markets}
    alphas = {m: 0.5 for m in markets}
    friction_cfg = Historical30YrBacktester.MARKET_FRICTION_CONFIG
    liq_caps = {m: 0.45 for m in markets}
    eq_core = {"SP500": 0.40, "NASDAQ": 0.30, "KOSPI": 0.15}
    q_state = {
        "quadrant_probs": {"Q1_GOLDILOCKS": 0.70, "Q2_REFLATION": 0.15, "Q3_STAGFLATION": 0.10, "Q4_DEFLATION": 0.05},
        "growth_z": 0.80,
        "inflation_z": 0.05,
        "rate_shock_z": -0.20,
        "stress_z": -0.30,
        "us3m_rate": 0.02,
        "vix_level": 13.5,
        "vix_term_ratio": 1.08,
        "dominant_quadrant": "Q1_GOLDILOCKS",
    }

    # 1. At max_gross_leverage=1.0, dynamic_financing_leverage=True must equal False identically
    eng_1x_on = MultiAssetPortfolioEngine(max_gross_leverage=1.0, dynamic_financing_leverage=True)
    eng_1x_off = MultiAssetPortfolioEngine(max_gross_leverage=1.0, dynamic_financing_leverage=False)
    w_on, _ = eng_1x_on.allocate_multi_asset(
        markets=markets, p_valid_map=p_valid_map, loc_valid_map=loc_valid_map, started_map=started_map,
        cov=cov, ann_vols=ann_vols, quadrant_state=q_state, alphas=alphas,
        friction_config=friction_cfg, liquidity_caps=liq_caps, is_crisis=False,
        rolling_drawdown=0.0, equity_core_weights=eq_core, base_currency="USD",
        effective_borrow_rf_dec=0.10,
    )
    w_off, _ = eng_1x_off.allocate_multi_asset(
        markets=markets, p_valid_map=p_valid_map, loc_valid_map=loc_valid_map, started_map=started_map,
        cov=cov, ann_vols=ann_vols, quadrant_state=q_state, alphas=alphas,
        friction_config=friction_cfg, liquidity_caps=liq_caps, is_crisis=False,
        rolling_drawdown=0.0, equity_core_weights=eq_core, base_currency="USD",
        effective_borrow_rf_dec=0.10,
    )
    assert w_on == pytest.approx(w_off, abs=1e-12)
    assert sum(abs(v) for v in w_on.values()) <= 1.0001

    # 2. At max_gross_leverage=1.45, high CD91 rate (10%) throttles gross leverage to <= 1.00x,
    # while low rate (1.5%) allows bounded leverage <= 1.45x
    eng_lev = MultiAssetPortfolioEngine(
        max_gross_leverage=1.45,
        dynamic_financing_leverage=True,
        financing_hurdle_spread_bps=100.0,
    )
    w_low_rf, _ = eng_lev.allocate_multi_asset(
        markets=markets, p_valid_map=p_valid_map, loc_valid_map=loc_valid_map, started_map=started_map,
        cov=cov, ann_vols=ann_vols, quadrant_state=q_state, alphas=alphas,
        friction_config=friction_cfg, liquidity_caps=liq_caps, is_crisis=False,
        rolling_drawdown=0.0, equity_core_weights=eq_core, base_currency="KRW",
        effective_borrow_rf_dec=0.015,
    )
    w_high_rf, _ = eng_lev.allocate_multi_asset(
        markets=markets, p_valid_map=p_valid_map, loc_valid_map=loc_valid_map, started_map=started_map,
        cov=cov, ann_vols=ann_vols, quadrant_state=q_state, alphas=alphas,
        friction_config=friction_cfg, liquidity_caps=liq_caps, is_crisis=False,
        rolling_drawdown=0.0, equity_core_weights=eq_core, base_currency="KRW",
        effective_borrow_rf_dec=0.10,
    )
    gross_low = sum(abs(v) for v in w_low_rf.values())
    gross_high = sum(abs(v) for v in w_high_rf.values())
    assert gross_high <= 1.0001
    assert gross_low <= 1.4501
    assert gross_low >= gross_high
