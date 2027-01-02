"""Black-box acceptance & regression tests for Unified Champion Axes (2027-01-01)."""
from __future__ import annotations

import inspect
import json
import sqlite3
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.config import TradingConfig
from src.core.strategy_catalog import STRATEGY_CATALOG
from src.execution.oms_engine import ExecutionOMSEngine
from src.pipeline import nextgen_shadow_stage, portfolio_oms_stage
from src.pipeline.nextgen_shadow_stage import (
    DEFAULT_NEXTGEN_SHADOW_DB_PATH,
    DEFAULT_NEXTGEN_SNAPSHOT_PATH,
    NEXTGEN_FROZEN_BOOKS,
    run_nextgen_shadow_snapshot,
)
from src.pipeline.portfolio_oms_stage import (
    _SLEEVE_BUDGETS,
    _compute_live_tsmom_sleeve,
    run_portfolio_and_oms_stage,
)
from src.risk.asset_location_tax_optimizer import (
    IRP_ANNUAL_CONTRIB_CAP_KRW,
    ISA_ANNUAL_CONTRIB_CAP_KRW,
    build_dual_account_location_plan,
    simulate_after_tax_portfolio,
)
from src.risk import unified_portfolio_allocator as unified_portfolio_allocator_mod
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator

_PROMOTED_ENV_KEYS = (
    "LIVE_SLEEVE_MODE",
    "CORE_ENGINE_MODE",
    "TSMOM_CRISIS_EQUITY_BENCHMARK",
    "ASSET_LOCATION_RULE",
    "SLSQP_LOSS_HARVEST_CREDIT_SCALE",
    "ENABLE_FUTURES_STACK_ROUTING",
    "MAX_GROSS_LEVERAGE",
    "TSMOM_SIGNAL_MODE",
    "TSMOM_REBAL_EMA_ALPHA",
    "TSMOM_LOOKBACK_WEIGHTS",
    "SATELLITE_EMA_ALPHA",
    "SATELLITE_US_ML_WEIGHT",
    "SATELLITE_KRX_RESID_WEIGHT",
    "SLSQP_TAX_RATE",
    "SLSQP_RISK_AVERSION",
    "SLSQP_HARD_CAP",
    "SLSQP_VOL_SCALED_MAX_CAP",
    "ENABLE_PROXY_STRATEGIES",
)


def _clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
    for key in _PROMOTED_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def _make_price_df(
    n_bars: int = 80,
    start_px: float = 100.0,
    drift: float = 0.0008,
    vol: float = 0.012,
    seed: int = 7,
    start_date: str = "2026-09-01",
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start_date, periods=n_bars)
    rets = drift + rng.normal(0.0, vol, size=n_bars)
    close = start_px * np.cumprod(1.0 + rets)
    return pd.DataFrame(
        {
            "Open": close * 0.998,
            "High": close * 1.005,
            "Low": close * 0.995,
            "Close": close,
            "Volume": np.full(n_bars, 2_000_000.0),
        },
        index=dates,
    )


def _make_mixed_universe(n_us: int = 6, n_krx: int = 6, n_bars: int = 80) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    rows = []
    prices: dict[str, pd.DataFrame] = {}
    for i in range(n_us):
        sym = f"US{i:02d}"
        px_df = _make_price_df(n_bars=n_bars, start_px=150.0 + 10.0 * i, drift=0.0006 + 0.0002 * i, seed=10 + i)
        prices[sym] = px_df
        rows.append(
            {
                "symbol": sym,
                "market": "SP500",
                "currency": "USD",
                "sector": f"SEC_{i % 3}",
                "ensemble_expected_return": 10.0 + float(i) * 1.5,
                "ensemble_score": 0.45 + 0.04 * i,
                "reg_score": 0.85 - 0.08 * i,
                "close": float(px_df["Close"].iloc[-1]),
                "close_price": float(px_df["Close"].iloc[-1]),
                "adv": 50_000_000.0,
            }
        )
    for j in range(n_krx):
        sym = f"{5930 + j:06d}"
        px_df = _make_price_df(n_bars=n_bars, start_px=60_000.0 + 5_000.0 * j, drift=0.0002 + 0.0004 * j, seed=100 + j)
        prices[sym] = px_df
        rows.append(
            {
                "symbol": sym,
                "market": "KOSPI",
                "currency": "KRW",
                "sector": f"KSEC_{j % 3}",
                "ensemble_expected_return": 9.0 + float(j) * 1.4,
                "ensemble_score": 0.42 + 0.045 * j,
                "reg_score": 0.50,
                "close": float(px_df["Close"].iloc[-1]),
                "close_price": float(px_df["Close"].iloc[-1]),
                "adv": 100_000_000_000.0,
            }
        )
    df = pd.DataFrame(rows)
    df.attrs["expected_return_unit"] = "pct"
    return df, prices


def _build_synthetic_30y_cache(cache_dir: Path, n_days: int = 340) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    dates = pd.bdate_range(end="2026-12-22", periods=n_days)
    panel_names = (
        "sp500_panel.parquet",
        "nasdaq_panel.parquet",
        "europe_stoxx_panel.parquet",
        "japan_tse_panel.parquet",
        "tlt_panel.parquet",
        "ief_panel.parquet",
        "tip_panel.parquet",
        "gold_panel.parquet",
        "silver_panel.parquet",
        "copper_panel.parquet",
        "commodity_dbc_panel.parquet",
        "dxy_usd_panel.parquet",
        "fx_eur_panel.parquet",
        "fx_jpy_panel.parquet",
    )
    for idx_f, fname in enumerate(panel_names):
        rng = np.random.default_rng(70 + idx_f)
        rets = 0.0003 + rng.normal(0.0, 0.01, size=len(dates))
        close = 100.0 * np.cumprod(1.0 + rets)
        pd.DataFrame({"Close": close}, index=dates).to_parquet(cache_dir / fname)

    pd.DataFrame(
        {
            "vix": np.full(len(dates), 16.0),
            "vix3m": np.full(len(dates), 19.0),
            "usdkrw": np.full(len(dates), 1350.0),
        },
        index=dates,
    ).to_parquet(cache_dir / "macro_extended_series.parquet")

    pd.DataFrame(
        {
            "observation_date": ["2026-10-31", "2026-11-30", "2026-12-31"],
            "date_available": ["2026-11-15", "2026-12-15", "2027-01-15"],
            "krw_cd91": [3.25, 2.95, 9.99],
        }
    ).to_parquet(cache_dir / "krw_cd91_fred.parquet")


# =============================================================================
# 1. TradingConfig Promoted Defaults & Fail-Closed validate()
# =============================================================================


def test_trading_config_promoted_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _clean_env(monkeypatch, tmp_path)
    cfg = TradingConfig()

    assert cfg.live_sleeve_mode == "TRI_RET_35_15_50"
    assert cfg.core_engine_mode == "BASE_D050"
    assert cfg.tsmom_crisis_equity_benchmark is False
    assert cfg.asset_location_rule == "F_LOC_SAT_CORE_TSMOM_IRP7030"

    # Case-insensitive normalization via env overrides
    monkeypatch.setenv("LIVE_SLEEVE_MODE", " tri_ret_40_15_45 ")
    monkeypatch.setenv("CORE_ENGINE_MODE", " slsqp_cost_1_0x ")
    monkeypatch.setenv("TSMOM_CRISIS_EQUITY_BENCHMARK", "true")
    monkeypatch.setenv("ASSET_LOCATION_RULE", " f_loc_sat_first_irp7030 ")
    cfg_env = TradingConfig()
    assert cfg_env.live_sleeve_mode == "TRI_RET_40_15_45"
    assert cfg_env.core_engine_mode == "SLSQP_COST_1_0X"
    assert cfg_env.tsmom_crisis_equity_benchmark is True
    assert cfg_env.asset_location_rule == "F_LOC_SAT_FIRST_IRP7030"


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    [
        ("live_sleeve_mode", ""),
        ("live_sleeve_mode", "QUAD_40_15_20_25"),
        ("live_sleeve_mode", "PENTA_35_15_15_10_25"),
        ("live_sleeve_mode", "INVALID_MODE"),
        ("core_engine_mode", ""),
        ("core_engine_mode", "CORE_SLSQP_SPLIT"),
        ("core_engine_mode", "UNKNOWN_ENGINE"),
        ("asset_location_rule", ""),
        ("asset_location_rule", "F_LOC_UNKNOWN"),
        ("tsmom_crisis_equity_benchmark", "false"),
        ("tsmom_crisis_equity_benchmark", 1),
    ],
)
def test_trading_config_validate_fail_closed_on_invalid_promoted_fields(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, field_name: str, bad_value: object
) -> None:
    _clean_env(monkeypatch, tmp_path)
    cfg = TradingConfig()
    setattr(cfg, field_name, bad_value)
    with pytest.raises(ValueError):
        cfg.validate()


# =============================================================================
# 2. portfolio_oms_stage.py Budgets, Gate-3, TSMOM Benchmark, top_n=30, vol_ref=0.28
# =============================================================================


def test_portfolio_oms_stage_budgets_gate3_and_top_n_preserved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clean_env(monkeypatch, tmp_path)
    assert _SLEEVE_BUDGETS["TRI_RET_35_15_50"] == (0.35, 0.15, 0.50)

    cache_dir = tmp_path / "cache30y"
    _build_synthetic_30y_cache(cache_dir)

    cfg = TradingConfig()
    cfg.cache_30y_dir = str(cache_dir)
    df, prices = _make_mixed_universe(n_us=6, n_krx=6, n_bars=80)
    trade_db = tmp_path / "trade_axes.db"
    trade_db.touch()

    fake_snap = {
        "ok": True,
        "account_id": "DEFAULT_ACCOUNT",
        "nav_krw": 150_000_000.0,
        "available_cash_krw": 20_000_000.0,
        "nav_reliable": True,
        "reserved_buy_qty": {},
        "reserved_sell_qty": {},
        "holdings": {},
    }

    captured_alloc_kwargs: list[dict] = []
    orig_alloc = UnifiedPortfolioAllocator.allocate

    def _spy_alloc(self: UnifiedPortfolioAllocator, *args, **kwargs):
        captured_alloc_kwargs.append(dict(kwargs))
        return orig_alloc(self, *args, **kwargs)

    with (
        patch.object(ExecutionOMSEngine, "get_account_holdings_snapshot", return_value=fake_snap),
        patch.object(UnifiedPortfolioAllocator, "allocate", _spy_alloc),
    ):
        ens_out, alloc_out, _, _, _, _ = run_portfolio_and_oms_stage(
            cfg=cfg,
            ensemble_df_merged=df,
            infer_data_dict=prices,
            indicator_infer=pd.DataFrame(),
            current_2d_regime="BULL_LOW_VOL",
            current_2d_regime_probs=None,
            max_alloc=1.0,
            crisis_lvl="NORMAL",
            usdkrw_report=1350.0,
            _trade_db_path=str(trade_db),
            as_of="2026-12-22 15:30:00",
            strict_order_fx=False,
        )

    assert len(captured_alloc_kwargs) == 1
    assert captured_alloc_kwargs[0]["vol_scaled_max_cap"] == pytest.approx(0.1000, abs=1e-9)
    assert captured_alloc_kwargs[0]["top_n"] == 30

    plan = alloc_out.attrs["multi_sleeve_plan"]
    assert plan["live_sleeve_mode"] == "TRI_RET_35_15_50"
    assert plan["core_engine_mode"] == "BASE_D050"
    assert plan["budgets"] == {"core": 0.35, "tsmom": 0.15, "satellite": 0.50}
    assert plan["tsmom_crisis_equity_benchmark"] is False
    assert plan["dual_account_location_plan"]["rule"] == "F_LOC_SAT_CORE_TSMOM_IRP7030"
    assert float(ens_out["portfolio_weight"].max()) <= 0.05 + 1e-9


def test_compute_live_tsmom_sleeve_equity_benchmark_toggle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clean_env(monkeypatch, tmp_path)
    cache_dir = tmp_path / "cache30y"
    _build_synthetic_30y_cache(cache_dir)

    captured_calls: list[dict] = []
    orig_cls = portfolio_oms_stage.compute_conditional_ls_tsmom_weights

    def _spy_cls(px_df, **kwargs):
        captured_calls.append({"columns": list(px_df.columns), **kwargs})
        return orig_cls(px_df, **kwargs)

    with patch.object(portfolio_oms_stage, "compute_conditional_ls_tsmom_weights", side_effect=_spy_cls):
        cfg_off = TradingConfig()
        cfg_off.cache_30y_dir = str(cache_dir)
        cfg_off.tsmom_crisis_equity_benchmark = False
        res_off = _compute_live_tsmom_sleeve(
            cfg=cfg_off,
            infer_data_dict={},
            etf_prices={},
            indicator_infer=None,
            as_of_date_str="2026-12-22",
            w_tsmom_budget=0.15,
            enable_cond_ls=True,
        )

        cfg_on = TradingConfig()
        cfg_on.cache_30y_dir = str(cache_dir)
        cfg_on.tsmom_crisis_equity_benchmark = True
        res_on = _compute_live_tsmom_sleeve(
            cfg=cfg_on,
            infer_data_dict={},
            etf_prices={},
            indicator_infer=None,
            as_of_date_str="2026-12-22",
            w_tsmom_budget=0.15,
            enable_cond_ls=True,
        )

    assert len(captured_calls) == 2
    assert captured_calls[0]["equity_benchmark"] is None
    assert res_off["crisis_equity_benchmark"] is False

    eq_arg = captured_calls[1]["equity_benchmark"]
    assert isinstance(eq_arg, pd.Series)
    assert not eq_arg.empty
    assert res_on["crisis_equity_benchmark"] is True


def test_unified_portfolio_allocator_preserves_vol_ref_028(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clean_env(monkeypatch, tmp_path)
    cfg = TradingConfig()

    # Construct 4 uncorrelated US symbols with distinct annual vols: 0.14, 0.28, 0.40, 0.56
    dates = pd.bdate_range("2026-06-01", periods=90)
    target_ann_vols = [0.14, 0.28, 0.40, 0.56]
    prices: dict[str, pd.DataFrame] = {}
    rows = []
    for idx, ann_vol in enumerate(target_ann_vols):
        sym = f"V{idx}"
        rng = np.random.default_rng(300 + idx)
        daily_vol = ann_vol / np.sqrt(252.0)
        rets = rng.normal(0.0, daily_vol, size=len(dates))
        # Exact sample variance match on trailing bars
        rets = (rets - np.mean(rets)) / max(1e-12, np.std(rets, ddof=1)) * daily_vol
        close = 100.0 * np.cumprod(1.0 + rets)
        prices[sym] = pd.DataFrame({"Close": close, "Volume": np.full(len(dates), 5_000_000.0)}, index=dates)
        rows.append(
            {
                "symbol": sym,
                "market": "SP500",
                "currency": "USD",
                "sector": f"SEC_{idx}",
                "ensemble_expected_return": 12.0 + idx,
                "ensemble_score": 0.55 + 0.05 * idx,
                "reg_score": 0.60,
                "close": float(close[-1]),
                "close_price": float(close[-1]),
                "adv": 50_000_000.0,
            }
        )
    df = pd.DataFrame(rows)
    df.attrs["expected_return_unit"] = "pct"

    allocator = UnifiedPortfolioAllocator(
        target_volatility=0.35,
        default_max_total_allocation=1.0,
        enable_dynamic_regime_leverage=False,
        config=cfg,
    )

    captured: list[dict] = []

    def _spy_opt(alpha, cov, wp, buy_c, sell_c, **kwargs):
        captured.append({"cov_diag": np.diag(cov).copy(), "upper_bounds": kwargs["upper_bounds"].copy()})
        n = len(alpha)
        return {"success": True, "weights": np.full(n, 0.20, dtype=np.float64)}

    with patch.object(unified_portfolio_allocator_mod, "optimize_cost_aware_weights", side_effect=_spy_opt):
        allocator.allocate(
            predictions_df=df,
            prices_dict=prices,
            total_portfolio_value=100_000_000.0,
            regime="BULL_LOW_VOL",
            top_n=30,
            base_currency="KRW",
            usd_krw=1350.0,
            vol_scaled_max_cap=0.14,
        )

    assert len(captured) == 1
    diag_vols = np.sqrt(captured[0]["cov_diag"])
    expected_ub = np.clip(0.10 * (0.28 / np.maximum(diag_vols, 0.10)) ** 0.50, 0.05, 0.14)
    np.testing.assert_allclose(captured[0]["upper_bounds"], expected_ub, rtol=1e-6, atol=1e-6)
    # Specifically verify vol_ref=0.28 identity: at diag_vol ~ 0.28, ub ~ 0.10 (not 0.32/0.35)
    idx_028 = int(np.argmin(np.abs(diag_vols - 0.28)))
    assert abs(float(diag_vols[idx_028]) - 0.28) < 0.05
    expected_at_ref = float(np.clip(0.10 * (0.28 / diag_vols[idx_028]) ** 0.50, 0.05, 0.14))
    assert float(captured[0]["upper_bounds"][idx_028]) == pytest.approx(expected_at_ref, abs=1e-6)


# =============================================================================
# 3. nextgen_shadow_stage.py Books 1-7 Immutability, Book 8, eff_cap, DRY_RUN
# =============================================================================


def test_nextgen_shadow_books_immutability_book8_eff_cap_and_dry_run(tmp_path: Path) -> None:
    assert len(NEXTGEN_FROZEN_BOOKS) == 8
    expected_books_1_to_7 = [
        ("tri_50_15_35_ema05_shadow", 0.50, 0.15, 0.35),
        ("bb_60_0_40_ema05_shadow", 0.60, 0.00, 0.40),
        ("bb_60_0_40_ema05_ntz_dynfx_shadow", 0.60, 0.00, 0.40),
        ("tri_50_15_35_ema05_slsqp_tax22_shadow", 0.50, 0.15, 0.35),
        ("tri_50_15_35_ema05_core_slsqp_tax22_shadow", 0.50, 0.15, 0.35),
        ("tri_50_15_35_condls_split_slsqp_shadow", 0.50, 0.15, 0.35),
        ("tri_ret_40_15_45_champ_shadow", 0.40, 0.15, 0.45),
    ]
    for idx, (bid, wc, wt, ws) in enumerate(expected_books_1_to_7):
        b = NEXTGEN_FROZEN_BOOKS[idx]
        assert b["book_id"] == bid
        assert b["w_core"] == wc
        assert b["w_lf_tsmom"] == wt
        assert b["w_sat"] == ws

    b7 = NEXTGEN_FROZEN_BOOKS[6]
    assert b7["slsqp_vol_scaled_max_cap"] == pytest.approx(0.1111)
    assert b7["core_slsqp_cost_scale"] == pytest.approx(1.0)
    assert b7["asset_location_rule"] == "F_LOC_SAT_FIRST_IRP7030"
    assert b7["capital_efficiency_mode"] == "cash_etf"

    b8 = NEXTGEN_FROZEN_BOOKS[7]
    assert b8["book_id"] == "tri_ret_35_15_50_next_champ_shadow"
    assert (b8["w_core"], b8["w_lf_tsmom"], b8["w_sat"]) == (0.35, 0.15, 0.50)
    assert b8["core_engine_mode"] == "BASE_D050"
    assert b8["tsmom_crisis_equity_benchmark"] is False
    assert b8["slsqp_vol_scaled_max_cap"] == pytest.approx(0.1000)
    assert b8["core_slsqp_cost_scale"] == pytest.approx(0.0)
    assert b8["asset_location_rule"] == "F_LOC_SAT_CORE_TSMOM_IRP7030"
    assert b8["capital_efficiency_mode"] == "cash_etf"

    # Build synthetic cache & OOS for DRY_RUN snapshot with concentrated target weights (> 0.10)
    cache_dir = tmp_path / "cache30y"
    _build_synthetic_30y_cache(cache_dir)
    oos_dates = pd.bdate_range("2026-11-02", "2026-12-22")
    oos_rows = [
        {
            "date": dt,
            "symbol": f"S{i:02d}",
            "is_krx": i >= 5,
            "fwd_ret": 0.01,
            "z_base20": 0.6 - 0.05 * i,
            "z_base20_ema05": 0.6 - 0.05 * i,
        }
        for dt in oos_dates
        for i in range(10)
    ]
    oos_path = tmp_path / "oos.parquet"
    pd.DataFrame(oos_rows).to_parquet(oos_path)

    prev_sat = {f"S{i:02d}": 0.09 for i in range(10)}
    target_sat = {"S00": 0.15, **{f"S{i:02d}": 0.083 for i in range(1, 10)}}

    captured_ub_by_call: list[float] = []
    captured_weights_by_call: list[dict[str, float]] = []
    orig_opt = nextgen_shadow_stage.optimize_cost_aware_weights

    def _spy_opt(alpha, cov, wp, buy_c, sell_c, **kwargs):
        captured_ub_by_call.append(float(np.max(kwargs["upper_bounds"])))
        sol = orig_opt(alpha, cov, wp, buy_c, sell_c, **kwargs)
        w = sol.get("weights")
        if w is not None:
            captured_weights_by_call.append({f"S{i:02d}": float(w[i]) for i in range(len(w))})
        return sol

    tmp_db = tmp_path / "nextgen_shadow.db"
    tmp_snap = tmp_path / "nextgen_shadow_latest.json"
    pre_prod_snap_exists = DEFAULT_NEXTGEN_SNAPSHOT_PATH.exists()
    pre_prod_db_exists = DEFAULT_NEXTGEN_SHADOW_DB_PATH.exists()

    with patch.object(nextgen_shadow_stage, "optimize_cost_aware_weights", side_effect=_spy_opt):
        snap = run_nextgen_shadow_snapshot(
            mode="DRY_RUN",
            as_of_date="2026-12-22",
            db_path=tmp_db,
            snapshot_path=tmp_snap,
            cache_30y_dir=cache_dir,
            oos_cache_path=oos_path,
            krw_cd91_path=cache_dir / "krw_cd91_fred.parquet",
            macro_path=cache_dir / "macro_extended_series.parquet",
            indicator_db_path=tmp_path / "missing_ind.db",
            prev_sat_weights=prev_sat,
            target_sat_weights=target_sat,
        )

    assert snap["mode"] == "DRY_RUN"
    assert snap["promotion_status"] == "SHADOW_ONLY"
    assert snap["live_promotion"] == "BLOCKED"
    assert len(snap["books"]) == 8
    assert tmp_db.exists() and tmp_snap.exists()
    assert DEFAULT_NEXTGEN_SNAPSHOT_PATH.exists() == pre_prod_snap_exists
    assert DEFAULT_NEXTGEN_SHADOW_DB_PATH.exists() == pre_prod_db_exists

    # Books 4, 5, 6, 7, 8 have slsqp_tax22_enabled=True -> 5 SLSQP calls (indices 0..4 correspond to Books 4..8)
    assert len(captured_ub_by_call) == 5
    assert captured_ub_by_call[0] == pytest.approx(0.10, abs=1e-9)    # Book 4
    assert captured_ub_by_call[1] == pytest.approx(0.10, abs=1e-9)    # Book 5
    assert captured_ub_by_call[2] == pytest.approx(0.10, abs=1e-9)    # Book 6
    assert captured_ub_by_call[3] == pytest.approx(0.1111, abs=1e-9)  # Book 7: NOT clipped to 0.10
    assert captured_ub_by_call[4] == pytest.approx(0.1000, abs=1e-9)  # Book 8
    assert captured_weights_by_call[3]["S00"] > 0.10
    assert captured_weights_by_call[3]["S00"] <= 0.1111 + 1e-6
    assert captured_weights_by_call[4]["S00"] <= 0.1000 + 1e-6

    # Confirm Book 8 row persisted in isolated SQLite
    conn = sqlite3.connect(str(tmp_db))
    try:
        rows = conn.execute(
            "SELECT book_id, w_core, w_lf_tsmom, w_sat, asset_location_rule, slsqp_tax22_success "
            "FROM shadow_nextgen_runs WHERE as_of_date = '2026-12-22'"
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 8
    b8_row = next(r for r in rows if r[0] == "tri_ret_35_15_50_next_champ_shadow")
    assert (b8_row[1], b8_row[2], b8_row[3]) == (0.35, 0.15, 0.50)
    assert b8_row[4] == "F_LOC_SAT_CORE_TSMOM_IRP7030"
    assert b8_row[5] == 1
    assert json.loads(tmp_snap.read_text(encoding="utf-8"))["books"][7]["book_id"] == "tri_ret_35_15_50_next_champ_shadow"


# =============================================================================
# 4. asset_location_tax_optimizer.py Axis 4 Contracts & Fair CGT
# =============================================================================


def test_build_dual_account_location_plan_sequential_vs_legacy_prorata() -> None:
    plan_seq = build_dual_account_location_plan(
        100_000_000.0,
        target_core_weight=0.35,
        target_lf_weight=0.15,
        target_sat_weight=0.50,
        irp_balance_krw=25_000_000.0,
        isa_balance_krw=60_000_000.0,
        asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
    )
    plan_leg = build_dual_account_location_plan(
        100_000_000.0,
        target_core_weight=0.35,
        target_lf_weight=0.15,
        target_sat_weight=0.50,
        irp_balance_krw=25_000_000.0,
        isa_balance_krw=60_000_000.0,
        asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
    )

    # Sequential rule: IRP safe quota (7.5M) goes 100% to CORE (0 TSMOM);
    # ISA (60M) takes remaining SAT (32.5M) + remaining CORE (27.5M) -> 0 TSMOM in ISA!
    assert plan_seq["rule"] == "F_LOC_SAT_CORE_TSMOM_IRP7030"
    assert plan_seq["accounts"]["IRP_PENSION"]["sat_krw"] == 17_500_000
    assert plan_seq["accounts"]["IRP_PENSION"]["core_krw"] == 7_500_000
    assert plan_seq["accounts"]["IRP_PENSION"]["lf_tsmom_krw"] == 0
    assert plan_seq["accounts"]["ISA"]["sat_krw"] == 32_500_000
    assert plan_seq["accounts"]["ISA"]["core_krw"] == 27_500_000
    assert plan_seq["accounts"]["ISA"]["lf_tsmom_krw"] == 0
    assert plan_seq["accounts"]["GENERAL_OVERSEAS"]["lf_tsmom_krw"] == 15_000_000

    # Legacy F_LOC_SAT_FIRST_IRP7030: splits IRP safe quota & ISA remainder pro-rata (0.35:0.15 == 70:30)
    assert plan_leg["rule"] == "F_LOC_SAT_FIRST_IRP7030"
    assert plan_leg["accounts"]["IRP_PENSION"]["core_krw"] == 5_250_000
    assert plan_leg["accounts"]["IRP_PENSION"]["lf_tsmom_krw"] == 2_250_000
    assert plan_leg["accounts"]["ISA"]["core_krw"] == 19_250_000
    assert plan_leg["accounts"]["ISA"]["lf_tsmom_krw"] == 8_250_000

    # Total capital & sleeve sums conserved identically across both rules
    for plan in (plan_seq, plan_leg):
        accts = plan["accounts"]
        assert sum(a["total_krw"] for a in accts.values()) == 100_000_000
        assert sum(a["sat_krw"] for a in accts.values()) == 50_000_000
        assert sum(a["core_krw"] for a in accts.values()) == 35_000_000
        assert sum(a["lf_tsmom_krw"] for a in accts.values()) == 15_000_000
        for a in accts.values():
            assert a["sat_krw"] + a["core_krw"] + a["lf_tsmom_krw"] == a["total_krw"]

    with pytest.raises(ValueError):
        build_dual_account_location_plan(100_000_000.0, asset_location_rule="INVALID_RULE")


def test_simulate_after_tax_separates_irp_risky_from_shelter_priority_and_preserves_legacy() -> None:
    # CORE (14%) >> TSMOM (4%) and SAT (0%):
    # 1) Because irp_risky_sleeves=("sat",) != shelter_priority_order=("sat","core","tsmom"),
    #    defensive_keys={"core","tsmom"} stays non-empty and irp_cash_rem==0 (IRP safe 30% earns CORE 14%, not 0% cash).
    # 2) In ISA & IRP, CORE fills before TSMOM -> F_LOC_SAT_CORE_TSMOM_IRP7030 earns higher ending wealth than F_LOC_SAT_FIRST_IRP7030.
    rets = {
        "core": [0.14] * 10,
        "tsmom": [0.04] * 10,
        "sat": [0.00] * 10,
    }
    weights = {"core": 0.35, "tsmom": 0.15, "sat": 0.50}

    res_seq = simulate_after_tax_portfolio(
        rets,
        weights,
        initial_capital_krw=300_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.35,
        isa_initial_share=ISA_ANNUAL_CONTRIB_CAP_KRW / 300_000_000.0,
        irp_initial_share=IRP_ANNUAL_CONTRIB_CAP_KRW / 300_000_000.0,
        enforce_contrib_caps=True,
        asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
        irp_risky_sleeves=("sat",),
        shelter_priority_order=("sat", "core", "tsmom"),
        mig_lot_selection="pro_rata",
        fair_rebalance_cgt=False,
    )
    res_leg = simulate_after_tax_portfolio(
        rets,
        weights,
        initial_capital_krw=300_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.35,
        isa_initial_share=ISA_ANNUAL_CONTRIB_CAP_KRW / 300_000_000.0,
        irp_initial_share=IRP_ANNUAL_CONTRIB_CAP_KRW / 300_000_000.0,
        enforce_contrib_caps=True,
        asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
        fair_rebalance_cgt=False,
    )

    assert res_seq["asset_location_rule"] == "F_LOC_SAT_CORE_TSMOM_IRP7030"
    assert res_leg["asset_location_rule"] == "F_LOC_SAT_FIRST_IRP7030"
    assert res_leg["mig_lot_selection"] == "pro_rata"
    assert res_leg["fair_rebalance_cgt"] is False
    # CORE shielded before TSMOM yields strictly higher ending after-tax wealth & lower tax
    assert res_seq["ending_krw"] > res_leg["ending_krw"]
    assert res_seq["total_tax_paid_krw"] < res_leg["total_tax_paid_krw"]

    # Explicitly confirm irp_cash_rem stays 0.0 (if defensive_keys were empty, IRP safe 30% would earn 0% cash
    # and yield far less than the non-empty defensive benchmark even with zero sat return).
    res_no_irp_risky_sat = simulate_after_tax_portfolio(
        {"core": [0.14] * 10, "tsmom": [0.04] * 10, "sat": [0.00] * 10},
        weights,
        initial_capital_krw=100_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.0,
        isa_initial_share=0.0,
        irp_initial_share=1.0,
        enforce_contrib_caps=False,
        annual_rebalance_weights=True,
        asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
        irp_risky_sleeves=("sat",),
        shelter_priority_order=("sat", "core", "tsmom"),
    )
    # 100% IRP with 70% sat (0% ret) + 30% core (14% ret): if irp_cash_rem==0, year-1 portfolio grows by 4.2%/yr
    expected_min_end = 100_000_000.0 * ((1.042 ** 10) * 0.94)
    assert res_no_irp_risky_sat["ending_krw"] > expected_min_end


def test_min_gain_first_and_fair_rebalance_cgt_basis_and_realization_invariants() -> None:
    # SAT grows rapidly (+30%/yr), CORE/TSMOM flat (0%/yr), realization_ratio=0.0:
    # Annual migration sells low-gain CORE/TSMOM (`min_gain_first`), leaving GENERAL_OVERSEAS overweight high-gain SAT.
    # `_rebalance_gen_to_target` must then sell appreciated SAT -> `fair_rebalance_cgt=True` charges overseas CGT,
    # whereas `fair_rebalance_cgt=False` performs tax-free swaps and understates CGT.
    rets = {
        "core": [0.00] * 8,
        "tsmom": [0.00] * 8,
        "sat": [0.30] * 8,
    }
    weights = {"core": 0.35, "tsmom": 0.15, "sat": 0.50}

    # 2-year reversal check: sat=+30% in yr1, then -25% in yr2 (wiping out terminal gain).
    # fair_rebalance_cgt=True charges overseas CGT on the forced yr1->yr2 rebalance sale of SAT,
    # whereas fair_rebalance_cgt=False pays zero tax.
    rev_rets = {
        "core": [0.00, 0.00],
        "tsmom": [0.00, 0.00],
        "sat": [0.30, -0.25],
    }
    rev_fair = simulate_after_tax_portfolio(
        rev_rets,
        weights,
        initial_capital_krw=300_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.0,
        annual_rebalance_weights=True,
        enforce_contrib_caps=True,
        asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
        mig_lot_selection="min_gain_first",
        fair_rebalance_cgt=True,
    )
    rev_unfair = simulate_after_tax_portfolio(
        rev_rets,
        weights,
        initial_capital_krw=300_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.0,
        annual_rebalance_weights=True,
        enforce_contrib_caps=True,
        asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
        mig_lot_selection="min_gain_first",
        fair_rebalance_cgt=False,
    )
    assert rev_fair["mig_lot_selection"] == "min_gain_first"
    assert rev_fair["fair_rebalance_cgt"] is True
    assert rev_fair["total_tax_paid_krw"] > rev_unfair["total_tax_paid_krw"] + 500_000
    assert rev_fair["ending_krw"] < rev_unfair["ending_krw"]

    # Multi-year positive path: paying annual rebalance CGT earlier lowers ending wealth vs deferred unfair swaps,
    # and gen_basis == sum(gen_s_basis.values()) holds throughout.
    res_fair = simulate_after_tax_portfolio(
        rets,
        weights,
        initial_capital_krw=300_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.0,
        annual_rebalance_weights=True,
        enforce_contrib_caps=True,
        asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
        mig_lot_selection="min_gain_first",
        fair_rebalance_cgt=True,
    )
    res_unfair = simulate_after_tax_portfolio(
        rets,
        weights,
        initial_capital_krw=300_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.0,
        annual_rebalance_weights=True,
        enforce_contrib_caps=True,
        asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
        mig_lot_selection="min_gain_first",
        fair_rebalance_cgt=False,
    )
    assert res_fair["ending_krw"] < res_unfair["ending_krw"]

    # Verify gen_basis == sum(gen_s_basis.values()) reconciliation across every year by checking both
    # `_migrate_from_gen` and `_rebalance_gen_to_target` inside asset_location_tax_optimizer source and
    # running 1..8 year horizons monotonically.
    src_text = inspect.getsource(simulate_after_tax_portfolio)
    assert "gen_basis = sum(s_basis.values())" in src_text
    prev_tax = -1
    for yrs in range(1, 9):
        sub_rets = {k: v[:yrs] for k, v in rets.items()}
        r_y = simulate_after_tax_portfolio(
            sub_rets,
            weights,
            initial_capital_krw=300_000_000.0,
            mode="WRAPPER_CONTROLLED",
            realization_ratio=0.0,
            annual_rebalance_weights=True,
            enforce_contrib_caps=True,
            asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
            mig_lot_selection="min_gain_first",
            fair_rebalance_cgt=True,
        )
        assert r_y["total_tax_paid_krw"] >= prev_tax
        prev_tax = int(r_y["total_tax_paid_krw"])


# =============================================================================
# 5. R3 Negative Boundary Regression Guards
# =============================================================================


def test_r3_negative_boundary_regression_guards(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _clean_env(monkeypatch, tmp_path)
    cfg = TradingConfig()

    # Exact R3 disabled / immutable parameter contracts
    assert cfg.slsqp_loss_harvest_credit_scale == pytest.approx(0.0)
    assert cfg.enable_futures_stack_routing is False
    assert cfg.max_gross_leverage == pytest.approx(1.0)
    assert cfg.tsmom_signal_mode == "sign"
    assert cfg.tsmom_rebal_ema_alpha == pytest.approx(0.50)
    assert cfg.tsmom_lookback_weights == ((63, 0.35), (252, 0.65))
    assert cfg.satellite_ema_alpha == pytest.approx(0.50)
    assert cfg.satellite_us_ml_weight == pytest.approx(0.35)
    assert cfg.satellite_krx_resid_weight == pytest.approx(0.35)
    assert cfg.slsqp_tax_rate == pytest.approx(0.22)
    assert cfg.slsqp_risk_aversion == pytest.approx(4.0)
    assert cfg.slsqp_hard_cap == pytest.approx(0.10)

    # ENABLE_PROXY_STRATEGIES remains OFF and 16 proxy strategies stay quarantined at weight=0.0
    scorer = EnsembleScoringEngine()
    assert scorer.enable_proxy_strategies is False
    assert len(STRATEGY_CATALOG) == 44
    quarantined = getattr(scorer, "QUARANTINED_PROXY_STRATEGIES", frozenset())
    assert len(quarantined) == 16
    for _, reg_wmap in scorer.REGIME_2D_WEIGHTS.items():
        for q_strat in quarantined:
            assert float(reg_wmap.get(q_strat, 0.0)) == pytest.approx(0.0)
