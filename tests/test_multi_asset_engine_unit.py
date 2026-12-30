import math
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.analysis.historical_30yr_analytics import Historical30YrAnalytics
from src.analysis.regime_detector import MarketRegimeDetector
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_30yr_pipeline import (
    ASSET_CLASS_MAP,
    CORE_MULTI_ASSET_MARKETS,
    GLOBAL_MARKETS,
    HISTORICAL_CRISIS_PERIODS,
    MULTI_ASSET_MARKETS,
    HistoricalDataPipeline,
)
from src.backtest.historical_stock_universe_backtester import HistoricalStockUniverseBacktester
from src.backtest.multi_asset_engine import FourQuadrantMacroEngine, MultiAssetPortfolioEngine
from src.config import MARKET_COST_REGISTRY, MULTI_ASSET_COST_REGISTRY
from src.execution.oms_engine import ExecutionOMSEngine
from src.execution.smart_order_router import SmartOrderRouter
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator


CACHE_DIR = PROJECT_ROOT / "data" / "cache" / "historical_30yr"


def _is_offline_mode() -> bool:
    return os.getenv("HISTORICAL_OFFLINE", "").lower() in ("1", "true", "yes")


def _offline_missing_cache(markets=None, require_macro_ext: bool = False) -> bool:
    if not _is_offline_mode():
        return False
    prov_path = CACHE_DIR / "cache_provenance.json"
    prov: dict = {}
    if prov_path.exists():
        try:
            import json
            prov = json.loads(prov_path.read_text(encoding="utf-8"))
        except Exception:
            prov = {}
    mkt_syn = prov.get("market_synthetic_rows") or {}
    if require_macro_ext and (
        not (CACHE_DIR / "macro_extended_series.parquet").exists()
        or int(prov.get("macro_synthetic_rows", 0) or 0) > 0
    ):
        return True
    if markets:
        if int(prov.get("panel_total_synthetic_rows", 0) or 0) > 0:
            return True
        for m in markets:
            if not (CACHE_DIR / f"{m.lower()}_panel.parquet").exists() or int(mkt_syn.get(m, 0) or 0) > 0:
                return True
    return False


@pytest.fixture(scope="module")
def multi_asset_backtester_and_result():
    if _offline_missing_cache(MULTI_ASSET_MARKETS, require_macro_ext=True):
        pytest.skip("HISTORICAL_OFFLINE=1 and local 46-market parquet cache is unavailable")
    prev_fresh = os.environ.get("STOCK_PRICE_FRESHNESS_DAYS")
    os.environ["STOCK_PRICE_FRESHNESS_DAYS"] = "none"
    try:
        bt = Historical30YrBacktester(
            start_date="1996-01-01",
            end_date="2026-08-31",
            rebalance_freq_days=24,
            base_currency="KRW",
            markets="MULTI_ASSET",
            max_gross_leverage=1.45,
            enable_dynamic_fx_hedge=True,
        )
        res = bt.run_simulation()
        yield bt, res
    finally:
        if prev_fresh is None:
            os.environ.pop("STOCK_PRICE_FRESHNESS_DAYS", None)
        else:
            os.environ["STOCK_PRICE_FRESHNESS_DAYS"] = prev_fresh


def test_46_market_panel_integrity_and_zero_synthetics(multi_asset_backtester_and_result):
    bt, _ = multi_asset_backtester_and_result
    assert len(GLOBAL_MARKETS) == 18
    assert len(MARKET_COST_REGISTRY) == 18
    assert len(MULTI_ASSET_COST_REGISTRY) == 28
    assert len(CORE_MULTI_ASSET_MARKETS) == 33
    assert len(MULTI_ASSET_MARKETS) == 46
    for m in MULTI_ASSET_MARKETS:
        assert m in ASSET_CLASS_MAP

    pipe = HistoricalDataPipeline()
    panel_dict = pipe.load_multi_asset_30year_panel(start_date="1996-01-01", end_date="2026-08-31")
    assert len(panel_dict) == 46
    integrity = pipe.validate_causal_integrity(panel_dict)
    assert integrity["passed"] is True, f"Integrity errors: {integrity.get('errors')}"
    assert pipe.get_synthetic_row_count() == 0
    assert bt.data_pipeline.get_synthetic_row_count() == 0


def test_causal_4q_macro_strictly_t_minus_1(multi_asset_backtester_and_result):
    bt, _ = multi_asset_backtester_and_result
    dates = bt._aligned_dates
    assert dates is not None and len(dates) > 500
    probe_idx = len(dates) // 2
    probe_date = pd.Timestamp(dates[probe_idx])

    orig_prices = bt._np_local_prices.copy()
    orig_macro = {k: (v.copy() if v is not None else None) for k, v in bt._ext_macro_arrays.items()}

    q_before = bt.classify_4q_regime(probe_date)
    cov_before, vols_before, _ = bt.compute_covariance_matrix(probe_date)

    # Mutate all prices and macro series on or after probe_idx with catastrophic future shocks
    bt._np_local_prices = bt._np_local_prices.copy()
    bt._np_local_prices[probe_idx:, :] = 999999.0
    bt._ext_macro_arrays = {k: (v.copy() if v is not None else None) for k, v in bt._ext_macro_arrays.items()}
    for k, arr in bt._ext_macro_arrays.items():
        if arr is not None:
            arr[probe_idx:] = -12345.0

    try:
        q_after = bt.classify_4q_regime(probe_date)
        cov_after, vols_after, _ = bt.compute_covariance_matrix(probe_date)
    finally:
        bt._np_local_prices = orig_prices
        bt._ext_macro_arrays = orig_macro

    assert q_before == q_after
    np.testing.assert_allclose(cov_before, cov_after, rtol=0, atol=1e-12)
    np.testing.assert_allclose(vols_before, vols_after, rtol=0, atol=1e-12)


def test_4q_macro_regime_2008_bust_vs_2022_stagflation_and_bull_guard(multi_asset_backtester_and_result):
    bt, _ = multi_asset_backtester_and_result
    dates = bt._aligned_dates

    idx_2008 = int(dates.searchsorted(pd.Timestamp("2008-10-15")))
    q_2008 = bt.classify_4q_regime(pd.Timestamp(dates[idx_2008]))
    assert q_2008["stress_z"] > 0.8
    assert q_2008["dominant_quadrant"] in ("Q4_DEFLATION_BUST", "Q3_STAGFLATION")

    idx_2022 = int(dates.searchsorted(pd.Timestamp("2022-06-15")))
    q_2022 = bt.classify_4q_regime(pd.Timestamp(dates[idx_2022]))
    assert q_2022["inflation_z"] > 0.25 or q_2022["rate_shock_z"] > 0.35

    # MarketRegimeDetector inverted curve bull guard (e.g. 2023-24 expansion)
    n = 120
    df_ind = pd.DataFrame({
        "sp500": np.linspace(4000, 4800, n),
        "sp500_change": np.full(n, 0.20),
        "kospi": np.linspace(2400, 2650, n),
        "kospi_change": np.full(n, 0.12),
        "vix_raw": np.full(n, 14.5),
        "us10y": np.full(n, 4.10),
        "us3m": np.full(n, 5.30),  # inverted curve while equity bull continues
        "wti_change": np.full(n, 0.02),
        "dxy": np.full(n, 102.0),
    })
    det = MarketRegimeDetector()
    live_q = det.classify_4q_macro_regime(df_ind)
    assert live_q["dominant_quadrant"] in ("Q1_GOLDILOCKS", "Q2_REFLATION")
    assert math.isclose(sum(live_q["quadrant_probs"].values()), 1.0, abs_tol=1e-4)
    assert live_q["yield_curve_10y3m"] < 0.0


def test_multi_asset_financing_and_fx_hedge_deductions(multi_asset_backtester_and_result):
    bt, res = multi_asset_backtester_and_result
    m = res.metrics
    assert bt.data_pipeline.get_synthetic_row_count() == 0
    assert float(m.get("total_financing_bps", 0.0)) > 100.0
    assert m["total_net_return_pct"] < m["total_gross_return_pct"]
    assert m["cagr_pct"] > 11.5
    assert m["sharpe_ratio"] >= 0.65
    assert m["calmar_ratio"] >= 0.45

    # Verify crisis protection (2008 positive and 2022 neutralized via CTA Bond Short)
    r_2008 = res.daily_returns.loc["2008-09-01":"2009-03-31"]
    assert ((1.0 + r_2008).prod() - 1.0) > 0.08
    r_2022 = res.daily_returns.loc["2022-01-01":"2022-12-31"]
    assert ((1.0 + r_2022).prod() - 1.0) > -0.02

    # Verify CTA Rate-Shock Bond Short positions executed & bounded by gross leverage
    short_bars = [
        rec for rec in res.rebalance_records
        if any(v < -1e-4 for v in rec["weights"].values())
    ]
    assert len(short_bars) >= 10
    for rec in res.rebalance_records:
        gross_rec = sum(abs(v) for v in rec["weights"].values())
        assert gross_rec <= bt.max_gross_leverage + 1e-3

    # Verify Dynamic FX Hedge fires strictly on extreme post-crisis overshoot reversal, zero on flat noise
    eng = MultiAssetPortfolioEngine(enable_dynamic_fx_hedge=True)
    flat_fx = np.linspace(1300.0, 1320.0, 300)
    assert eng.compute_dynamic_fx_hedge_ratio({"stress_z": 0.1}, False, len(flat_fx), flat_fx) == 0.0

    overshoot_fx = np.concatenate([
        np.full(240, 1000.0),
        np.linspace(1000.0, 1800.0, 20),
        np.linspace(1780.0, 1500.0, 40),
    ])
    h_val = eng.compute_dynamic_fx_hedge_ratio({"stress_z": 0.3}, False, len(overshoot_fx), overshoot_fx)
    assert h_val >= 0.60


@pytest.mark.skipif(
    _offline_missing_cache(MULTI_ASSET_MARKETS, require_macro_ext=True),
    reason="HISTORICAL_OFFLINE=1 and local 46-market parquet cache is unavailable",
)
def test_parameter_stability_plateau():
    prev_fresh = os.environ.get("STOCK_PRICE_FRESHNESS_DAYS")
    os.environ["STOCK_PRICE_FRESHNESS_DAYS"] = "none"
    try:
        grid = [
            dict(rebalance_freq_days=18, target_multi_asset_vol=0.135),
            dict(rebalance_freq_days=24, target_multi_asset_vol=0.120),
            dict(rebalance_freq_days=24, target_multi_asset_vol=0.150),
            dict(rebalance_freq_days=30, target_multi_asset_vol=0.135),
        ]
        cagrs = []
        sharpes = []
        for kw in grid:
            bt = Historical30YrBacktester(
                start_date="1996-01-01",
                end_date="2026-08-31",
                base_currency="KRW",
                markets="MULTI_ASSET",
                max_gross_leverage=1.45,
                enable_dynamic_fx_hedge=True,
                **kw,
            )
            res = bt.run_simulation()
            cagrs.append(float(res.metrics["cagr_pct"]))
            sharpes.append(float(res.metrics["sharpe_ratio"]))

        # Entire parameter plateau must remain strongly positive and well above Base18 (9.09%)
        assert min(cagrs) > 11.0, f"Unstable parameter dip in CAGR plateau: {cagrs}"
        assert min(sharpes) >= 0.64, f"Unstable Sharpe plateau: {sharpes}"
        assert max(cagrs) - min(cagrs) < 2.0
    finally:
        if prev_fresh is None:
            os.environ.pop("STOCK_PRICE_FRESHNESS_DAYS", None)
        else:
            os.environ["STOCK_PRICE_FRESHNESS_DAYS"] = prev_fresh


def test_live_defensive_sleeve_and_oms_safe_haven_bypass():
    eng = MultiAssetPortfolioEngine()
    idx = pd.bdate_range("2025-01-01", periods=280)
    etf_prices = {
        "GLD": pd.DataFrame({"Close": np.linspace(180.0, 240.0, len(idx))}, index=idx),
        "IEF": pd.DataFrame({"Close": np.linspace(92.0, 99.0, len(idx))}, index=idx),
        "DBC": pd.DataFrame({"Close": np.linspace(22.0, 26.5, len(idx))}, index=idx),
        "TLT": pd.DataFrame({"Close": np.linspace(100.0, 86.0, len(idx))}, index=idx),  # downtrend filtered out
    }
    q_state = {
        "dominant_quadrant": "Q4_DEFLATION_BUST",
        "quadrant_probs": {"Q1_GOLDILOCKS": 0.05, "Q2_REFLATION": 0.05, "Q3_STAGFLATION": 0.20, "Q4_DEFLATION_BUST": 0.70},
        "growth_z": -1.5,
        "inflation_z": 0.4,
        "rate_shock_z": -0.5,
        "stress_z": 1.6,
        "us3m_rate": 0.04,
    }
    allocs, fx_h, sh_w = eng.build_live_defensive_allocations(
        quadrant_state=q_state,
        current_equity_weight_sum=0.0,
        regime_2d="CRISIS",
        etf_prices=etf_prices,
        usdkrw_series=np.linspace(1350.0, 1420.0, len(idx)),
    )
    syms = {a["symbol"] for a in allocs}
    assert "GLD" in syms and "IEF" in syms
    assert "TLT" not in syms  # Falling TLT excluded by causal trend check
    assert 0.20 <= sh_w <= 0.56  # Respects <=55% Crisis safe-haven risk cap (+ rounding margin)

    # Verify ExecutionOMSEngine blocks risky equity under SEVERE crisis while executing is_safe_haven ETFs
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = os.path.join(tmpdir, "test_trade_logs.db")
        oms = ExecutionOMSEngine(db_path=db_file, lot_size_krx=1)
        preds = [
            {
                "symbol": "AAPL",
                "market": "SP500",
                "currency": "USD",
                "action": "BUY",
                "expected_return": 0.12,
                "expected_return_unit": "decimal",
                "close": 200.0,
                "close_price": 200.0,
                "volatility_20d": 0.02,
                "adv": 5_000_000_000.0,
            },
            next(a for a in allocs if a["symbol"] == "GLD"),
        ]
        w_dict = {"AAPL": 0.10, "GLD": next(a["portfolio_weight"] for a in allocs if a["symbol"] == "GLD")}
        plans = oms.generate_order_plan(
            top_predictions=preds,
            portfolio_weights=w_dict,
            total_capital=100_000_000.0,
            crisis_level="SEVERE",
            regime_label="CRISIS",
            usdkrw_rate=1400.0,
        )
        plan_syms = {p["symbol"] for p in plans}
        assert "AAPL" not in plan_syms
        assert "GLD" in plan_syms


def test_stock_universe_causal_tbill_cash_opt_in():
    bt_default = HistoricalStockUniverseBacktester(enable_causal_tbill_cash=False)
    assert bt_default._causal_us3m_series is None

    if _offline_missing_cache(require_macro_ext=True):
        pytest.skip("HISTORICAL_OFFLINE=1 and local macro_extended_series.parquet cache is unavailable")

    bt_tbill = HistoricalStockUniverseBacktester(enable_causal_tbill_cash=True)
    assert bt_tbill._causal_us3m_series is not None
    assert len(bt_tbill._causal_us3m_series.dropna()) > 5000
    assert bt_tbill._causal_us3m_series.dropna().min() >= 0.0
    assert bt_tbill._causal_us3m_series.dropna().max() <= 0.15


def test_leland_cap_unlock_and_signed_short_buffers():
    alloc = UnifiedPortfolioAllocator(target_volatility=0.12, leland_cost_bps=20.0)
    alloc.enable_dynamic_regime_leverage = True
    target = np.array([0.45, 0.45, 0.45, 0.25], dtype=float)
    current = np.array([0.44, 0.44, 0.44, 0.24], dtype=float)
    vols = np.full(4, 0.12)
    realized = alloc.apply_leland_no_trade_buffers(
        target_weights=target,
        current_weights=current,
        volatilities=vols,
        max_total_allocation=1.60,
        leverage=1.60,
    )
    # Must honor 1.60x explicit cap instead of silently truncating at legacy 1.25x
    assert 1.50 <= float(np.sum(realized)) <= 1.60 + 1e-6

    # Signed short weights (CTA bond short) bounded cleanly by gross sum(|w|) <= 1.45
    t_short = np.array([0.60, 0.50, -0.25, -0.20], dtype=float)
    c_short = np.array([0.58, 0.52, -0.22, 0.0], dtype=float)
    r_short = alloc.apply_leland_no_trade_buffers(
        target_weights=t_short,
        current_weights=c_short,
        volatilities=vols,
        max_total_allocation=1.45,
        leverage=1.55,
    )
    assert r_short[2] < 0.0 and r_short[3] < 0.0
    assert float(np.sum(np.abs(r_short))) <= 1.45 + 1e-6


def test_futures_repo_vehicle_vs_cash_etf_and_vrp_macro_signals(multi_asset_backtester_and_result):
    bt_cash, res_cash = multi_asset_backtester_and_result
    prev_fresh = os.environ.get("STOCK_PRICE_FRESHNESS_DAYS")
    os.environ["STOCK_PRICE_FRESHNESS_DAYS"] = "none"
    try:
        bt_repo = Historical30YrBacktester(
            start_date="1996-01-01",
            end_date="2026-08-31",
            rebalance_freq_days=24,
            base_currency="KRW",
            markets="MULTI_ASSET",
            max_gross_leverage=1.60,
            enable_dynamic_fx_hedge=True,
            execution_vehicle_mode="futures_repo",
        )
        res_repo = bt_repo.run_simulation()
    finally:
        if prev_fresh is None:
            os.environ.pop("STOCK_PRICE_FRESHNESS_DAYS", None)
        else:
            os.environ["STOCK_PRICE_FRESHNESS_DAYS"] = prev_fresh

    assert bt_repo.data_pipeline.get_synthetic_row_count() == 0
    assert res_repo.metrics["cagr_pct"] >= res_cash.metrics["cagr_pct"]
    assert res_repo.metrics["total_friction_bps"] < res_cash.metrics["total_friction_bps"]

    # Check causal extended telemetry keys in classify_4q_regime
    q_mid = bt_cash.classify_4q_regime(pd.Timestamp("2022-06-15"))
    for k in ("corr_eq_bond_60d", "vix_term_ratio", "breadth_thrust_10d", "fx_ppp_z"):
        assert k in q_mid and math.isfinite(float(q_mid[k]))


def test_live_bull_overlay_and_q3_inverse_tbf_cta_oms():
    eng = MultiAssetPortfolioEngine(max_gross_leverage=1.45)
    idx = pd.bdate_range("2025-01-01", periods=280)
    etf_prices = {
        "GLD": pd.DataFrame({"Close": np.linspace(190.0, 260.0, len(idx))}, index=idx),
        "DBC": pd.DataFrame({"Close": np.linspace(22.0, 27.0, len(idx))}, index=idx),
        "TLT": pd.DataFrame({"Close": np.linspace(108.0, 82.0, len(idx))}, index=idx),
        "TBF": pd.DataFrame({"Close": np.linspace(18.0, 24.5, len(idx))}, index=idx),
        "XLE": pd.DataFrame({"Close": np.linspace(75.0, 102.0, len(idx))}, index=idx),
        "XLK": pd.DataFrame({"Close": np.linspace(180.0, 245.0, len(idx))}, index=idx),
        "HYG": pd.DataFrame({"Close": np.linspace(76.0, 83.0, len(idx))}, index=idx),
    }
    # 1. Strong-Bull Satellite Overlay (free_room=0 -> still adds satellite diversify up to leverage budget)
    q_bull = {
        "dominant_quadrant": "Q1_GOLDILOCKS",
        "growth_z": 1.2, "inflation_z": 0.1, "rate_shock_z": -0.1, "stress_z": 0.1,
        "us3m_rate": 0.03, "vix_term_ratio": 1.12,
    }
    bull_allocs, _, bull_w = eng.build_live_defensive_allocations(
        quadrant_state=q_bull,
        current_equity_weight_sum=1.00,
        regime_2d="BULL_LOW_VOL",
        etf_prices=etf_prices,
        allow_bull_overlay=True,
        max_gross_leverage=1.45,
    )
    assert len(bull_allocs) >= 2 and 0.15 <= bull_w <= 0.36
    assert any(a["symbol"] == "GLD" for a in bull_allocs)

    # 2. Q3 Stagflation Rate-Hike Shock triggers TBF Inverse Treasury CTA Hedge and bypasses SEVERE OMS Gate 4
    q_q3 = {
        "dominant_quadrant": "Q3_STAGFLATION",
        "growth_z": -0.3, "inflation_z": 1.1, "rate_shock_z": 1.2, "stress_z": 0.6,
        "us3m_rate": 0.045, "vix_term_ratio": 0.98,
    }
    q3_allocs, _, _ = eng.build_live_defensive_allocations(
        quadrant_state=q_q3,
        current_equity_weight_sum=0.30,
        regime_2d="BEAR_HIGH_VOL",
        etf_prices=etf_prices,
        enable_cta_inverse_hedge=True,
    )
    tbf_item = next((a for a in q3_allocs if a["symbol"] == "TBF"), None)
    assert tbf_item is not None and tbf_item["is_safe_haven"] is True
    with tempfile.TemporaryDirectory() as tmpdir:
        oms = ExecutionOMSEngine(db_path=os.path.join(tmpdir, "oms_tbf.db"), lot_size_krx=1)
        plans = oms.generate_order_plan(
            top_predictions=[tbf_item],
            portfolio_weights={"TBF": tbf_item["portfolio_weight"]},
            total_capital=100_000_000.0,
            crisis_level="SEVERE",
            regime_label="CRISIS",
            usdkrw_rate=1400.0,
        )
        assert any(p["symbol"] == "TBF" for p in plans)


def test_stock_universe_portable_alpha_opt_in_and_base18_invariance():
    bt_default = HistoricalStockUniverseBacktester(enable_multi_asset_portable_alpha=False)
    assert bt_default.enable_multi_asset_portable_alpha is False
    bt_pa = HistoricalStockUniverseBacktester(enable_multi_asset_portable_alpha=True, portable_alpha_max_leverage=1.45)
    assert bt_pa.enable_multi_asset_portable_alpha is True and bt_pa.portable_alpha_max_leverage == 1.45

    if _offline_missing_cache(GLOBAL_MARKETS):
        pytest.skip("HISTORICAL_OFFLINE=1 and local 18-market parquet cache is unavailable")

    prev_fresh = os.environ.get("STOCK_PRICE_FRESHNESS_DAYS")
    os.environ["STOCK_PRICE_FRESHNESS_DAYS"] = "none"
    try:
        bt18 = Historical30YrBacktester(
            start_date="1996-01-01",
            end_date="2026-08-31",
            rebalance_freq_days=24,
            base_currency="KRW",
            use_fx_conversion=True,
            markets=None,
            use_tr_etf_splice=False,
        )
        res18 = bt18.run_simulation()
        assert bt18.data_pipeline.get_synthetic_row_count() == 0
        # [BT-P1-4] Updated from pre-Phase-0 9.09%/-22.50% (8,132 bars incl. 145 weekend bars)
        # to honest weekday-only Base18 baseline (7,987 bars, zero synthetic rows).
        assert abs(float(res18.metrics["cagr_pct"]) - 8.31) < 0.05
        assert abs(float(res18.metrics["max_drawdown_pct"]) - (-29.16)) < 0.15
    finally:
        if prev_fresh is None:
            os.environ.pop("STOCK_PRICE_FRESHNESS_DAYS", None)
        else:
            os.environ["STOCK_PRICE_FRESHNESS_DAYS"] = prev_fresh


def test_phase_a_b_c_cyclical_fx_and_sor_vehicle_routing():
    # Phase A/B: cyclical KRW appreciation trend hedge activates under low US carry without triggering on upward USD trend
    eng = MultiAssetPortfolioEngine(enable_dynamic_fx_hedge=True)
    downtrend_fx = np.linspace(1210.0, 1045.0, 160)
    h_down = eng.compute_dynamic_fx_hedge_ratio({"us3m_rate": 0.020, "fx_ppp_z": 0.0}, False, len(downtrend_fx), downtrend_fx)
    assert 0.45 <= h_down <= 0.65

    # Phase C: SmartOrderRouter cost-optimal CME Futures-Repo vs Cash ETF & KRX Spot selection
    sor = SmartOrderRouter()
    vr_spy = sor.select_optimal_execution_vehicle("SPY", market="SP500", order_notional_usd=100_000.0, prefer_futures_repo=True)
    assert vr_spy["vehicle_type"] == "CME_FUTURES_REPO"
    assert vr_spy["contract"] == "CME_ES"
    assert vr_spy["estimated_borrow_spread_bps"] == 25.0
    assert vr_spy["estimated_annual_savings_bps"] > 30.0

    vr_krx = sor.select_optimal_execution_vehicle("005930.KS", market="KOSPI", order_notional_usd=100_000.0)
    assert vr_krx["vehicle_type"] == "KRX_SPOT"
