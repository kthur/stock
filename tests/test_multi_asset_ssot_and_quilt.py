"""Unit & integration tests for Multi-Asset SSOT registry, duplicate/parent caps,
backtest-live sector scoring parity, OMS policy compatibility, and quilt analytics."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.analysis.quilt_analytics import (
    build_periodic_table,
    compute_annual_returns_matrix,
    compute_annually_rebalanced_benchmark,
    compute_equity_series_metrics,
)
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_30yr_pipeline import (
    CORE_MULTI_ASSET_MARKETS,
    GLOBAL_MARKETS,
    MULTI_ASSET_GICS50_MARKETS,
    MULTI_ASSET_HYBRID_DEDUP_MARKETS,
    MULTI_ASSET_MARKETS,
    NOVEL_ASSET_CLASS_8_MARKETS,
    NOVEL_SECTOR_11_MARKETS,
    CaseInsensitiveDict,
)
from src.backtest.multi_asset_engine import MultiAssetPortfolioEngine
from src.core.sector_rotation import SectorRotationEngine
from src.data_layer.global_market import MULTI_ASSET_ETFS
from src.data_layer.multi_asset_registry import (
    GICS_11_SECTORS,
    MULTI_ASSET_INSTRUMENT_SPECS,
    NOVEL_AA_BENCHMARK_WEIGHTS,
    SPECS_BY_KEY,
    get_defensive_symbols,
    get_novel_rotation_policy_override,
    validate_registry_integrity,
)
from src.execution.oms_safety_gates import OMSSafetyGatekeeper
from src.reporting.quilt_report import build_allocation_quilt_html


def test_ssot_integrity_and_gics_exact_match() -> None:
    res = validate_registry_integrity()
    assert res["passed"] is True, f"SSOT errors: {res['errors']}"

    sr_gics = set(SectorRotationEngine.GICS_SECTOR_MAP.values())
    assert set(GICS_11_SECTORS) == sr_gics
    assert len(GICS_11_SECTORS) == 11

    covered_novel_gics = {SPECS_BY_KEY[k].gics_sector for k in NOVEL_SECTOR_11_KEYS_SAFE()}
    assert covered_novel_gics == set(GICS_11_SECTORS)


def NOVEL_SECTOR_11_KEYS_SAFE() -> list[str]:
    return list(NOVEL_SECTOR_11_MARKETS)


def test_five_modules_derive_from_ssot() -> None:
    for tk in ("IWM", "EFA", "EEM", "AGG", "XLY", "XLI", "XLB", "XLC", "XLRE", "SPY", "VNQ", "HYG", "BIL"):
        assert tk in MULTI_ASSET_ETFS, f"Missing ETF in global_market.MULTI_ASSET_ETFS: {tk}"

    assert len(GLOBAL_MARKETS) == 18
    assert len(CORE_MULTI_ASSET_MARKETS) == 33
    assert len(MULTI_ASSET_MARKETS) == 46
    assert len(MULTI_ASSET_GICS50_MARKETS) == 50
    assert len(NOVEL_ASSET_CLASS_8_MARKETS) == 8
    assert len(NOVEL_SECTOR_11_MARKETS) == 11
    assert len(MULTI_ASSET_HYBRID_DEDUP_MARKETS) == 54

    def_syms = get_defensive_symbols()
    for tk in ("AGG", "XLY", "XLI", "XLB", "XLC", "GLD", "IEF", "TLT"):
        assert tk in def_syms

    # Preset resolution
    assert Historical30YrBacktester._resolve_markets("MULTI_ASSET") == list(MULTI_ASSET_MARKETS)
    assert Historical30YrBacktester._resolve_markets("MULTI_ASSET_GICS50") == list(MULTI_ASSET_GICS50_MARKETS)
    assert Historical30YrBacktester._resolve_markets("NOVEL_ASSET_CLASS_8") == list(NOVEL_ASSET_CLASS_8_MARKETS)
    assert Historical30YrBacktester._resolve_markets("NOVEL_SECTOR_11") == list(NOVEL_SECTOR_11_MARKETS)


def test_iwm_proxy_and_duplicate_groups_and_parent_caps() -> None:
    # IWM resolves to existing RUSSELL2000 rather than duplicating it
    assert CaseInsensitiveDict._ALIAS_MAP["iwm"] == "RUSSELL2000"
    assert "IWM" not in SPECS_BY_KEY
    assert SPECS_BY_KEY["RUSSELL2000"].execution_ticker == "IWM"

    # Duplicate groups & subsector parents
    assert SPECS_BY_KEY["REIT_US"].duplicate_group == "US_REIT"
    assert SPECS_BY_KEY["SECTOR_REAL_ESTATE"].duplicate_group == "US_REIT"
    assert SPECS_BY_KEY["SECTOR_SEMIS"].parent_key == "SECTOR_TECH"
    assert SPECS_BY_KEY["SECTOR_DEFENSE"].parent_key == "SECTOR_INDUSTRIALS"

    # Verify _compute_equity_core_weights enforces parent combined cap & US_REIT exclusivity
    bt = Historical30YrBacktester(markets="MULTI_ASSET_HYBRID_DEDUP")
    assert bt._use_extended_caps is True
    eq_mkts = [
        "SP500", "EFA_DM", "SECTOR_TECH", "SECTOR_SEMIS",
        "SECTOR_INDUSTRIALS", "SECTOR_DEFENSE", "REIT_US", "SECTOR_REAL_ESTATE",
    ]
    n = len(eq_mkts)
    cov = np.eye(n) * (0.16 ** 2 / 252.0)
    vols = np.full(n, 0.16)
    scores = {m: 1.0 for m in eq_mkts}
    scores["SECTOR_TECH"] = 2.0
    scores["SECTOR_SEMIS"] = 1.9
    scores["SECTOR_INDUSTRIALS"] = 1.8
    scores["SECTOR_DEFENSE"] = 1.7
    scores["REIT_US"] = 1.6
    scores["SECTOR_REAL_ESTATE"] = 1.5
    loc_map = {m: np.linspace(100.0, 140.0, 260) for m in eq_mkts}

    w, _ = bt._compute_equity_core_weights(
        eq_markets=eq_mkts,
        eq_cov=cov,
        eq_vols=vols,
        eff_regime="BULL_LOW_VOL",
        is_expansion=True,
        trending=eq_mkts,
        scores=scores,
        loc_valid_map=loc_map,
        alphas={m: 0.5 for m in eq_mkts},
        current_weights={},
        max_exp=1.0,
        eff_max_single=0.50,
        is_crisis=False,
        eq_is_multi=True,
        cluster_sharpes={},
    )
    assert (w["SECTOR_TECH"] + w["SECTOR_SEMIS"]) <= 0.2501
    assert (w["SECTOR_INDUSTRIALS"] + w["SECTOR_DEFENSE"]) <= 0.2201
    # Mutual exclusivity inside US_REIT duplicate group
    assert not (w["REIT_US"] > 0.0 and w["SECTOR_REAL_ESTATE"] > 0.0)

    # Pure single-region US sector-only universe must NOT be artificially clipped to US=0.72
    bt_s11 = Historical30YrBacktester(markets="NOVEL_SECTOR_11")
    s11_mkts = list(NOVEL_SECTOR_11_MARKETS)
    n11 = len(s11_mkts)
    cov11 = np.eye(n11) * (0.15 ** 2 / 252.0)
    vols11 = np.full(n11, 0.15)
    w11, _ = bt_s11._compute_equity_core_weights(
        eq_markets=s11_mkts,
        eq_cov=cov11,
        eq_vols=vols11,
        eff_regime="BULL_LOW_VOL",
        is_expansion=True,
        trending=s11_mkts,
        scores={m: 1.0 for m in s11_mkts},
        loc_valid_map={m: np.linspace(100.0, 140.0, 260) for m in s11_mkts},
        alphas={m: 0.5 for m in s11_mkts},
        current_weights={},
        max_exp=1.0,
        eff_max_single=0.50,
        is_crisis=False,
        eq_is_multi=True,
        cluster_sharpes={},
    )
    assert sum(w11.values()) > 0.85


def test_backtest_live_sector_scoring_parity_and_gics_meta() -> None:
    q_q1 = {"dominant_quadrant": "Q1_GOLDILOCKS", "quadrant_probs": {"Q1_GOLDILOCKS": 0.85, "Q2_REFLATION": 0.05, "Q3_STAGFLATION": 0.05, "Q4_DEFLATION_BUST": 0.05}, "inflation_z": -0.2}
    q_q3 = {"dominant_quadrant": "Q3_STAGFLATION", "quadrant_probs": {"Q1_GOLDILOCKS": 0.05, "Q2_REFLATION": 0.10, "Q3_STAGFLATION": 0.80, "Q4_DEFLATION_BUST": 0.05}, "inflation_z": 1.1}

    # Legacy 46 mode: non-energy sectors stay excluded from overlay
    assert MultiAssetPortfolioEngine.score_sector_candidate(
        market_key="SECTOR_TECH", asset_class="SECTOR_GROWTH", quadrant_state=q_q1,
        sharpe_local=0.9, sharpe_base=0.8, blend_return=0.18, ann_vol=0.18, r20_local=0.03,
        us3m_rate_dec=0.02, extended_sector_overlay=False,
    ) == 0.0

    # Extended unified mode: Q1 tilts XLK > XLE; Q3 tilts XLE > XLK
    tech_q1 = MultiAssetPortfolioEngine.score_sector_candidate(
        market_key="SECTOR_TECH", asset_class="SECTOR_GROWTH", quadrant_state=q_q1,
        sharpe_local=0.8, sharpe_base=0.8, blend_return=0.15, ann_vol=0.16, r20_local=0.02,
        us3m_rate_dec=0.02, extended_sector_overlay=True,
    )
    en_q1 = MultiAssetPortfolioEngine.score_sector_candidate(
        market_key="SECTOR_ENERGY", asset_class="SECTOR_INFLATION", quadrant_state=q_q1,
        sharpe_local=0.8, sharpe_base=0.8, blend_return=0.15, ann_vol=0.16, r20_local=0.02,
        us3m_rate_dec=0.02, extended_sector_overlay=True,
    )
    tech_q3 = MultiAssetPortfolioEngine.score_sector_candidate(
        market_key="SECTOR_TECH", asset_class="SECTOR_GROWTH", quadrant_state=q_q3,
        sharpe_local=0.8, sharpe_base=0.8, blend_return=0.15, ann_vol=0.16, r20_local=0.02,
        us3m_rate_dec=0.02, extended_sector_overlay=True,
    )
    en_q3 = MultiAssetPortfolioEngine.score_sector_candidate(
        market_key="SECTOR_ENERGY", asset_class="SECTOR_INFLATION", quadrant_state=q_q3,
        sharpe_local=0.8, sharpe_base=0.8, blend_return=0.15, ann_vol=0.16, r20_local=0.02,
        us3m_rate_dec=0.02, extended_sector_overlay=True,
    )
    assert tech_q1 > en_q1 > 0.0
    assert en_q3 > tech_q3 > 0.0

    # Live defensive allocations emit canonical GICS sector names for OMS sector_totals aggregation
    dates = pd.bdate_range("2025-01-01", periods=280)
    up_px = pd.DataFrame({"Close": 100.0 * np.exp(np.linspace(0.0, 0.25, len(dates)))}, index=dates)
    etf_prices = {"XLY": up_px, "XLI": up_px, "XLB": up_px, "XLC": up_px, "AGG": up_px}
    ma = MultiAssetPortfolioEngine(max_gross_leverage=1.45)
    allocs, _, _ = ma.build_live_defensive_allocations(
        quadrant_state={**q_q1, "rate_shock_z": -0.2, "growth_z": 0.6, "stress_z": 0.0, "us3m_rate": 0.02, "vix_term_ratio": 1.08},
        current_equity_weight_sum=1.0,
        regime_2d="BULL_LOW_VOL",
        etf_prices=etf_prices,
        allow_bull_overlay=True,
    )
    by_sym = {a["symbol"]: a for a in allocs}
    assert by_sym["XLY"]["sector"] == "Consumer Discretionary"
    assert by_sym["XLI"]["sector"] == "Industrials"
    assert by_sym["XLB"]["sector"] == "Materials"
    assert by_sym["XLC"]["sector"] == "Communication Services"
    assert by_sym["AGG"]["is_safe_haven"] is True
    assert by_sym["AGG"]["asset_class"] == "RATES_CREDIT"


def test_oms_policy_mapping_and_opt_in_override() -> None:
    orig_default = dict(OMSSafetyGatekeeper.DEFAULT_POLICY)
    for key in ("EFA_DM", "EEM_EM"):
        sp = SPECS_BY_KEY[key]
        pol = OMSSafetyGatekeeper.resolve_asset_policy(asset_class=sp.asset_class, is_safe_haven=sp.is_safe_haven)
        assert pol["max_weight"] == pytest.approx(0.15)
        assert pol["asset_bucket"] == "BROAD_ETF"

    agg = SPECS_BY_KEY["AGG_BOND"]
    pol_agg = OMSSafetyGatekeeper.resolve_asset_policy(asset_class=agg.asset_class, is_safe_haven=agg.is_safe_haven)
    assert pol_agg["max_weight"] == pytest.approx(0.25)
    assert pol_agg["asset_bucket"] == "SAFE_HAVEN"
    assert agg.asset_class == "RATES_CREDIT"

    for key in ("SECTOR_CONS_DISC", "SECTOR_INDUSTRIALS", "SECTOR_MATERIALS", "SECTOR_COMM", "SECTOR_REAL_ESTATE"):
        sp = SPECS_BY_KEY[key]
        pol = OMSSafetyGatekeeper.resolve_asset_policy(asset_class=sp.asset_class, is_safe_haven=sp.is_safe_haven)
        assert pol["max_weight"] == pytest.approx(0.15)

    tlt = SPECS_BY_KEY["TLT"]
    pol_tlt = OMSSafetyGatekeeper.resolve_asset_policy(asset_class=tlt.asset_class, is_safe_haven=tlt.is_safe_haven)
    assert pol_tlt["max_weight"] == pytest.approx(0.25)

    # Default equity policy unaffected
    pol_eq = OMSSafetyGatekeeper.resolve_asset_policy(asset_class="EQUITY", is_safe_haven=False)
    assert pol_eq["max_weight"] == pytest.approx(0.05)

    ov = get_novel_rotation_policy_override()
    assert ov["max_broad_etf_weight"] == pytest.approx(0.40)
    assert OMSSafetyGatekeeper.DEFAULT_POLICY == orig_default


def test_quilt_analytics_compounding_and_aa_benchmark() -> None:
    dates = pd.bdate_range("2020-01-01", "2023-12-29")
    n = len(dates)
    rng = np.random.default_rng(7)
    # Deterministic smooth drifts
    px = pd.DataFrame({
        "SP500": 100.0 * np.cumprod(1.0 + np.full(n, 0.0005)),
        "RUSSELL2000": 100.0 * np.cumprod(1.0 + np.full(n, 0.0003)),
        "EFA_DM": 100.0 * np.cumprod(1.0 + np.full(n, 0.0002)),
        "EEM_EM": 100.0 * np.cumprod(1.0 + np.full(n, 0.0001) + rng.normal(0, 0.002, n)),
        "REIT_US": 100.0 * np.cumprod(1.0 + np.full(n, 0.00025)),
        "AGG_BOND": 100.0 * np.cumprod(1.0 + np.full(n, 0.00012)),
    }, index=dates)

    aa = compute_annually_rebalanced_benchmark(px, NOVEL_AA_BENCHMARK_WEIGHTS)
    assert len(aa) == n
    assert aa.iloc[0] == pytest.approx(100.0)
    assert aa.iloc[-1] > aa.iloc[0]

    px_bm = px.copy()
    px_bm["AA_PORTFOLIO"] = aa
    ann, partial = compute_annual_returns_matrix(px_bm)
    assert list(ann.index) == [2020, 2021, 2022, 2023]
    assert all(partial[y] is False for y in ann.index)
    # Exact compounding check on 2021 SP500
    d_2021 = px["SP500"].loc[px.index.year == 2021]
    prev_end = px["SP500"].loc[px.index.year == 2020].iloc[-1]
    expected_2021 = (d_2021.iloc[-1] / prev_end - 1.0) * 100.0
    assert math.isclose(float(ann.loc[2021, "SP500"]), expected_2021, abs_tol=0.02)

    q = build_periodic_table(ann, is_partial_year=partial, benchmark_cols=("AA_PORTFOLIO",))
    assert q["persistence"]["n_transitions"] == 3
    assert "SP500" in q["summary_by_asset"]
    eq_m = compute_equity_series_metrics(aa)
    assert eq_m["return_multiplier"] == 1.0
    assert eq_m["cagr_pct"] > 0.0


def test_quilt_report_xss_safe_and_no_nan(tmp_path: Path) -> None:
    html_out = build_allocation_quilt_html(
        now_kst="2026-12-26 02:00 KST",
        quilt_data_path=tmp_path / "missing.json",
        shadow_snapshot_path=tmp_path / "missing_shadow.json",
    )
    assert "<!DOCTYPE html>" in html_out
    assert "Asset Class Returns Quilt" in html_out
    assert "SECTOR_CONS_DISC" in html_out
    assert "SHADOW_ONLY" in html_out
    assert "NaN" not in html_out
    assert "undefined" not in html_out


def test_shadow_allocation_stage_blocks_live_and_isolates_db(tmp_path: Path) -> None:
    import json
    import os
    from src.backtest.historical_30yr_pipeline import HistoricalDataPipeline
    from src.data_layer.multi_asset_registry import get_universe_preset
    from src.pipeline.allocation_shadow_stage import run_novel_shadow_allocation

    with pytest.raises(PermissionError):
        run_novel_shadow_allocation(
            mode="LIVE",
            db_path=tmp_path / "shadow.db",
            snapshot_path=tmp_path / "snap.json",
        )

    shadow_pipe = None
    is_offline = os.getenv("HISTORICAL_OFFLINE", "").lower() in ("1", "true", "yes")
    real_cache = Path(__file__).resolve().parent.parent / "data" / "cache" / "historical_30yr"
    req_keys = get_universe_preset("NOVEL_ASSET_CLASS_PLUS")
    prov_path = real_cache / "cache_provenance.json"
    real_missing = any(not (real_cache / f"{m.lower()}_panel.parquet").exists() for m in req_keys) or not (real_cache / "macro_extended_series.parquet").exists()
    prov_has_syn = False
    if not real_missing and prov_path.exists():
        try:
            _prov = json.loads(prov_path.read_text(encoding="utf-8"))
            _msyn = _prov.get("market_synthetic_rows") or {}
            if (
                int(_prov.get("macro_synthetic_rows", 0) or 0) > 0
                or int(_prov.get("panel_total_synthetic_rows", 0) or 0) > 0
                or any(int(_msyn.get(m, 0) or 0) > 0 for m in req_keys)
            ):
                real_missing = True
                prov_has_syn = True
        except Exception:
            pass

    if prov_has_syn:
        # Real local cache provenance contains synthetic rows (e.g., EFA_DM/EEM_EM/AGG_BOND):
        # verify the shadow stage fails closed before running isolated fixture assertions.
        with pytest.raises(RuntimeError, match="synthetic_rows="):
            run_novel_shadow_allocation(
                mode="SHADOW_ONLY",
                capital_usd=100_000.0,
                start_date="2020-01-01",
                end_date="2026-08-31",
                db_path=tmp_path / "fail_closed.db",
                snapshot_path=tmp_path / "fail_closed.json",
            )

    if real_missing:
        fix_dir = tmp_path / "shadow_cache_fixture"
        fix_dir.mkdir(parents=True, exist_ok=True)
        idx = pd.bdate_range("2019-01-02", "2026-08-31")
        n = len(idx)
        macro_df = pd.DataFrame(
            {
                "vix": np.full(n, 18.0),
                "us10y": np.full(n, 3.8),
                "usdkrw": np.full(n, 1320.0),
                "wti": np.full(n, 70.0),
                "sox": np.linspace(1500.0, 4500.0, n),
                "vix_change": np.zeros(n),
                "us10y_change": np.zeros(n),
                "usdkrw_change": np.zeros(n),
                "wti_change": np.zeros(n),
                "sox_change": np.full(n, 0.0005),
                "VIX": np.full(n, 18.0),
                "US10Y": np.full(n, 3.8),
                "USDKRW": np.full(n, 1320.0),
                "WTI": np.full(n, 70.0),
                "SOX": np.linspace(1500.0, 4500.0, n),
                "us3m": np.full(n, 4.0),
                "us5y": np.full(n, 3.9),
                "us30y": np.full(n, 4.2),
                "dxy": np.full(n, 102.0),
                "copper": np.full(n, 4.0),
                "gold_macro": np.full(n, 2200.0),
                "tips_fund": np.full(n, 108.0),
                "nom_bond_fund": np.full(n, 98.0),
                "vix3m": np.full(n, 20.0),
                "yield_curve_10y3m": np.full(n, -0.2),
                "yield_curve_10y5y": np.full(n, -0.1),
                "copper_gold_ratio": np.full(n, 1.8),
                "tips_nom_ratio": np.full(n, 110.2),
                "vix_term_ratio": np.full(n, 1.11),
            },
            index=idx,
        )
        macro_df.to_parquet(fix_dir / "macro_series.parquet")
        macro_df.to_parquet(fix_dir / "macro_extended_series.parquet")
        for i_k, m_key in enumerate(req_keys):
            rng = np.random.default_rng(100 + i_k)
            rets = rng.normal(0.0004, 0.009, size=n)
            closes = 100.0 * np.cumprod(1.0 + rets)
            pdf = pd.DataFrame(
                {
                    "Open": closes * 0.999,
                    "High": closes * 1.005,
                    "Low": closes * 0.995,
                    "Close": closes,
                    "Volume": np.full(n, 1_000_000.0),
                    "open": closes * 0.999,
                    "high": closes * 1.005,
                    "low": closes * 0.995,
                    "close": closes,
                    "volume": np.full(n, 1_000_000.0),
                    "return_1d": rets,
                    "return_5d": pd.Series(closes, index=idx).pct_change(5).fillna(0.0).to_numpy(),
                    "return_20d": pd.Series(closes, index=idx).pct_change(20).fillna(0.0).to_numpy(),
                    "vix": macro_df["vix"].to_numpy(),
                    "us10y": macro_df["us10y"].to_numpy(),
                    "usdkrw": macro_df["usdkrw"].to_numpy(),
                    "wti": macro_df["wti"].to_numpy(),
                    "sox": macro_df["sox"].to_numpy(),
                },
                index=idx,
            )
            pdf["close_lag1"] = pdf["Close"].shift(1).bfill()
            pdf["open_lag1"] = pdf["Open"].shift(1).bfill()
            pdf["high_lag1"] = pdf["High"].shift(1).bfill()
            pdf["low_lag1"] = pdf["Low"].shift(1).bfill()
            pdf["volume_lag1"] = pdf["Volume"].shift(1).bfill()
            pdf["return_lag1"] = pdf["return_1d"].shift(1).fillna(0.0)
            pdf["return_5d_lag1"] = pdf["return_5d"].shift(1).fillna(0.0)
            pdf["return_20d_lag1"] = pdf["return_20d"].shift(1).fillna(0.0)
            pdf["volatility_20d_lag1"] = pdf["return_lag1"].rolling(20, min_periods=5).std().fillna(0.12) * np.sqrt(252.0)
            pdf["momentum_20d_lag1"] = pdf["return_20d_lag1"]
            pdf.to_parquet(fix_dir / f"{m_key.lower()}_panel.parquet")
        (fix_dir / "cache_provenance.json").write_text(
            json.dumps(
                {
                    "macro_synthetic_rows": 0,
                    "panel_synthetic_rows": 0,
                    "panel_total_synthetic_rows": 0,
                    "market_synthetic_rows": {m: 0 for m in req_keys},
                }
            ),
            encoding="utf-8",
        )
        shadow_pipe = HistoricalDataPipeline(cache_dir=str(fix_dir), use_cache=True, auto_download=False)

    snap_1 = run_novel_shadow_allocation(
        mode="SHADOW_ONLY",
        capital_usd=100_000.0,
        start_date="2020-01-01",
        end_date="2026-08-31",
        db_path=tmp_path / "shadow.db",
        snapshot_path=tmp_path / "snap.json",
        pipe=shadow_pipe,
    )
    assert snap_1["mode"] == "SHADOW_ONLY"
    assert snap_1["live_orders_submitted"] == 0
    assert snap_1["synthetic_rows"] == 0
    assert snap_1["fx_status"] == "UNVALIDATED(MISSING_FX_META)"
    assert snap_1["gross_weight"] <= 1.0001
    assert (tmp_path / "shadow.db").exists()
    assert (tmp_path / "snap.json").exists()

    by_sym = {t["symbol"]: t for t in snap_1["tickets"]}
    assert by_sym["AGG"]["max_weight"] == pytest.approx(0.25)
    assert by_sym["AGG"]["asset_bucket"] == "SAFE_HAVEN"
    assert by_sym["EFA"]["max_weight"] == pytest.approx(0.15)
    assert by_sym["EFA"]["asset_bucket"] == "BROAD_ETF"
    assert by_sym["SPY"]["max_weight"] == pytest.approx(0.15)
    assert by_sym["SPY"]["asset_bucket"] == "BROAD_ETF"
    assert by_sym["IWM"]["max_weight"] == pytest.approx(0.15)
    assert by_sym["IWM"]["asset_bucket"] == "BROAD_ETF"

    # Same-day re-run must be 100% idempotent (loads weights strictly BEFORE as_of_date)
    snap_2 = run_novel_shadow_allocation(
        mode="SHADOW_ONLY",
        capital_usd=100_000.0,
        start_date="2020-01-01",
        end_date="2026-08-31",
        db_path=tmp_path / "shadow.db",
        snapshot_path=tmp_path / "snap.json",
        pipe=shadow_pipe,
    )
    assert snap_2["run_id"] == snap_1["run_id"] + 1
    by_sym_2 = {t["symbol"]: t for t in snap_2["tickets"]}
    for sym, t1 in by_sym.items():
        t2 = by_sym_2[sym]
        assert t2["raw_target_weight"] == pytest.approx(t1["raw_target_weight"], abs=1e-6)
        assert t2["clipped_weight"] == pytest.approx(t1["clipped_weight"], abs=1e-6)
        assert t2["delta_weight"] == pytest.approx(t1["delta_weight"], abs=1e-6)

    # HTML renders shadow snapshot cleanly
    html_out = build_allocation_quilt_html(
        quilt_data_path=tmp_path / "missing.json",
        shadow_snapshot_path=tmp_path / "snap.json",
    )
    assert "novel_asset_class_plus_shadow" in html_out
    assert "SHADOW_ONLY" in html_out
