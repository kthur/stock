"""Black-box acceptance & integration tests for M3 default wiring & advisories (2026-12-31)."""
from __future__ import annotations

import hashlib
import inspect
import json
import sqlite3
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.ai.prediction_model import OnDevicePredictionModel
from src.config import TradingConfig
from src.execution.oms_engine import ExecutionOMSEngine
from src.pipeline.nextgen_shadow_stage import (
    DEFAULT_NEXTGEN_SHADOW_DB_PATH,
    DEFAULT_NEXTGEN_SNAPSHOT_PATH,
    NEXTGEN_FROZEN_BOOKS,
    run_nextgen_shadow_snapshot,
)
from src.pipeline.portfolio_oms_stage import run_portfolio_and_oms_stage
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator

ROOT = Path(__file__).resolve().parent.parent


def _sha256_or_none(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def _build_synthetic_30y_cache(cache_dir: Path) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    dates = pd.bdate_range("2025-01-01", "2026-12-30")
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
        rng = np.random.default_rng(50 + idx_f)
        rets = 0.0004 + rng.normal(0.0, 0.01, size=len(dates))
        close = 100.0 * np.cumprod(1.0 + rets)
        pd.DataFrame({"Close": close}, index=dates).to_parquet(cache_dir / fname)

    vix = np.full(len(dates), 15.0)
    vix3m = np.full(len(dates), 18.0)
    pd.DataFrame({"vix": vix, "vix3m": vix3m, "usdkrw": np.full(len(dates), 1350.0)}, index=dates).to_parquet(
        cache_dir / "macro_extended_series.parquet"
    )
    pd.DataFrame(
        {
            "observation_date": ["2026-10-31", "2026-11-30", "2026-12-31"],
            "date_available": ["2026-11-15", "2026-12-15", "2027-01-15"],
            "krw_cd91": [3.25, 2.95, 9.99],
        }
    ).to_parquet(cache_dir / "krw_cd91_fred.parquet")


# =============================================================================
# 1. TradingConfig defaults, env overrides & fail-closed validate()
# =============================================================================


def test_m3_trading_config_defaults_and_phase0_3_hygiene(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    for k in (
        "LIVE_SLEEVE_MODE",
        "MAX_GROSS_LEVERAGE",
        "ENABLE_FUTURES_STACK_ROUTING",
        "TSMOM_SIGNAL_MODE",
        "TSMOM_TREND_Z_SCALE",
        "SLSQP_LOSS_HARVEST_CREDIT_SCALE",
        "SLSQP_VOL_SCALED_MAX_CAP",
        "ENABLE_PROXY_STRATEGIES",
    ):
        monkeypatch.delenv(k, raising=False)

    cfg = TradingConfig()
    assert cfg.live_sleeve_mode == "TRI_RET_35_15_50"
    assert cfg.core_engine_mode == "BASE_D050"
    assert cfg.tsmom_crisis_equity_benchmark is False
    assert cfg.asset_location_rule == "F_LOC_SAT_CORE_TSMOM_IRP7030"
    assert cfg.max_gross_leverage == pytest.approx(1.00)
    assert cfg.enable_futures_stack_routing is False
    assert cfg.tsmom_signal_mode == "sign"
    assert cfg.tsmom_trend_z_scale == pytest.approx(1.0)
    assert cfg.slsqp_loss_harvest_credit_scale == pytest.approx(0.0)
    assert cfg.slsqp_vol_scaled_max_cap == pytest.approx(0.14)

    # Phase 0-3 integrity defaults preserved
    scorer = EnsembleScoringEngine()
    assert scorer.enable_proxy_strategies is False
    pm = OnDevicePredictionModel(model_dir=str(tmp_path / "models"), config=cfg)
    assert getattr(pm, "_ranking_mode", False) is False
    assert "kwargs.get('use_ranking_objective', False)" in inspect.getsource(OnDevicePredictionModel)

    # Env overrides
    monkeypatch.setenv("LIVE_SLEEVE_MODE", "tri_champ_50_15_35")
    monkeypatch.setenv("TSMOM_SIGNAL_MODE", "continuous_tanh")
    monkeypatch.setenv("TSMOM_TREND_Z_SCALE", "1.5")
    monkeypatch.setenv("SLSQP_LOSS_HARVEST_CREDIT_SCALE", "0.5")
    monkeypatch.setenv("SLSQP_VOL_SCALED_MAX_CAP", "0.1111")
    cfg_env = TradingConfig()
    assert cfg_env.live_sleeve_mode == "TRI_CHAMP_50_15_35"
    assert cfg_env.tsmom_signal_mode == "continuous_tanh"
    assert cfg_env.tsmom_trend_z_scale == pytest.approx(1.5)
    assert cfg_env.slsqp_loss_harvest_credit_scale == pytest.approx(0.5)
    assert cfg_env.slsqp_vol_scaled_max_cap == pytest.approx(0.1111)


@pytest.mark.parametrize(
    ("field_name", "bad_val"),
    [
        ("tsmom_signal_mode", "invalid"),
        ("tsmom_signal_mode", ""),
        ("tsmom_trend_z_scale", 0.0),
        ("tsmom_trend_z_scale", -0.5),
        ("tsmom_trend_z_scale", float("nan")),
        ("tsmom_trend_z_scale", float("inf")),
        ("slsqp_loss_harvest_credit_scale", -0.01),
        ("slsqp_loss_harvest_credit_scale", 1.01),
        ("slsqp_loss_harvest_credit_scale", float("nan")),
        ("slsqp_vol_scaled_max_cap", 0.04),
        ("slsqp_vol_scaled_max_cap", 1.05),
        ("slsqp_vol_scaled_max_cap", float("nan")),
    ],
)
def test_m3_trading_config_validate_rejects_invalid_bounds(monkeypatch, tmp_path, field_name: str, bad_val) -> None:
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    cfg = TradingConfig()
    setattr(cfg, field_name, bad_val)
    with pytest.raises(ValueError):
        cfg.validate()


# =============================================================================
# 2. Multi-sleeve Gate-3, [0.050, 0.054] drift band, & Advisory Wiring
# =============================================================================


def test_m3_tri_ret_40_15_45_gate3_cap_and_advisories(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
    cache_dir = tmp_path / "cache30y"
    _build_synthetic_30y_cache(cache_dir)

    cfg = TradingConfig()
    cfg.cache_30y_dir = str(cache_dir)
    cfg.ytd_realized_gain_krw = 10_000_000.0
    cfg.projected_general_interest_div_krw = 24_000_000.0

    df, prices = _make_mixed_universe(n_us=6, n_krx=6, n_bars=80)
    trade_db = tmp_path / "trade_m3.db"
    trade_db.touch()

    fake_snap = {
        "ok": True,
        "account_id": "DEFAULT_ACCOUNT",
        "nav_krw": 150_000_000.0,
        "available_cash_krw": 15_000_000.0,
        "nav_reliable": True,
        "reserved_buy_qty": {},
        "reserved_sell_qty": {},
        "holdings": {
            "QQQ": {
                "symbol": "QQQ",
                "currency": "USD",
                "quantity": 100.0,
                "entry_price": 500.0,
                "current_price": 350.0,
                "market_value_krw": 47_250_000.0,
            },
        },
    }

    captured_alloc_kwargs: list[dict] = []
    orig_alloc = UnifiedPortfolioAllocator.allocate

    def _spy_alloc(self, *args, **kwargs):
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
    assert float(captured_alloc_kwargs[0]["vol_scaled_max_cap"]) <= 0.1111 + 1e-9

    plan = alloc_out.attrs["multi_sleeve_plan"]
    assert plan["live_sleeve_mode"] == "TRI_RET_35_15_50"
    assert plan["budgets"] == {"core": 0.35, "tsmom": 0.15, "satellite": 0.50}
    assert plan["total_planned_gross_weight"] <= 1.00 + 1e-6
    assert float(ens_out["portfolio_weight"].max()) <= 0.05 + 1e-6

    # Advisories wired cleanly into multi_sleeve_plan
    loc_plan = plan["dual_account_location_plan"]
    assert loc_plan["rule"] == "F_LOC_SAT_CORE_TSMOM_IRP7030"
    assert float(loc_plan["irp_risky_pct"]) <= 70.0 + 1e-6
    assert float(loc_plan["target_weights"]["sat"]) == pytest.approx(0.50, abs=1e-4)

    tlh_adv = plan["same_year_tlh_advisory"]
    assert tlh_adv["execution_mode"] == "ADVISORY_ONLY"
    assert tlh_adv["harvested_loss_total_krw"] > 0

    # OMS Gate 3 passed with zero policy override
    conn = sqlite3.connect(str(trade_db))
    try:
        orders = conn.execute("SELECT symbol, target_weight, status FROM order_plans").fetchall()
        gate3_rejects = conn.execute(
            "SELECT COUNT(*) FROM oms_gate_audit_logs WHERE failed_gates LIKE '%GATE_3%'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert len(orders) >= 1
    assert gate3_rejects == 0
    assert all(float(w) <= 0.05 + 1e-9 for _, w, _ in orders)


def test_m3_held_drift_050_054_band_caps_increases_without_forced_sell(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
    cfg = TradingConfig()
    cfg.cache_30y_dir = str(tmp_path / "empty_cache")
    cfg.enable_daily_drift_trim = True
    cfg.enable_cd91_idle_cash_sweep = False

    df, prices = _make_mixed_universe(n_us=6, n_krx=6, n_bars=80)
    trade_db = tmp_path / "drift_band.db"
    trade_db.touch()

    # US00 held at 0.052: inside [0.050, 0.054] (< 1.20 * (0.45 * 0.10) = 0.054)
    us00_px = float(prices["US00"]["Close"].iloc[-1])
    us00_qty = int(0.052 * 100_000_000.0 / (us00_px * 1350.0) + 1e-9)
    snap = {
        "ok": True,
        "account_id": "DEFAULT_ACCOUNT",
        "nav_krw": 100_000_000.0,
        "available_cash_krw": 20_000_000.0,
        "cash_krw": 20_000_000.0,
        "nav_unreliable": False,
        "holdings": {
            "US00": {
                "symbol": "US00",
                "quantity": us00_qty,
                "entry_price": 150.0,
                "current_price": us00_px,
                "weight": 0.052,
                "currency": "USD",
                "market": "SP500",
            }
        },
    }

    orig_alloc = UnifiedPortfolioAllocator.allocate
    orig_gen = ExecutionOMSEngine.generate_order_plan

    def _run_case(injected_raw_wt: float, suffix: str) -> tuple[dict[str, float], list[tuple], int]:
        captured_w: dict[str, float] = {}
        db_p = tmp_path / f"drift_band_{suffix}.db"
        db_p.touch()

        def _spy_alloc(self, *args, **kwargs):
            res = orig_alloc(self, *args, **kwargs).copy()
            mask = res["symbol"] == "US00"
            if "weight" in res.columns:
                res.loc[mask, "weight"] = injected_raw_wt
            res.loc[mask, "portfolio_weight"] = injected_raw_wt
            return res

        def _spy_gen(self, picks, w_dict, *args, **kwargs):
            captured_w.update(w_dict)
            return orig_gen(self, picks, w_dict, *args, **kwargs)

        with (
            patch.object(ExecutionOMSEngine, "get_account_holdings_snapshot", return_value=snap),
            patch.object(UnifiedPortfolioAllocator, "allocate", _spy_alloc),
            patch.object(ExecutionOMSEngine, "generate_order_plan", _spy_gen),
        ):
            run_portfolio_and_oms_stage(
                cfg=cfg,
                ensemble_df_merged=df.copy(),
                infer_data_dict=prices,
                indicator_infer=pd.DataFrame(),
                current_2d_regime="BULL_LOW_VOL",
                current_2d_regime_probs=None,
                max_alloc=1.0,
                crisis_lvl="NORMAL",
                usdkrw_report=1350.0,
                _trade_db_path=str(db_p),
                as_of="2026-12-22 15:30:00",
                strict_order_fx=False,
            )

        conn = sqlite3.connect(str(db_p))
        try:
            us00_orders = conn.execute("SELECT action, target_weight FROM order_plans WHERE symbol = 'US00'").fetchall()
            g3 = conn.execute("SELECT COUNT(*) FROM oms_gate_audit_logs WHERE failed_gates LIKE '%GATE_3%'").fetchone()[0]
        finally:
            conn.close()
        return captured_w, us00_orders, int(g3)

    # Case A: allocator proposes an increase (0.15 * 0.45 = 0.0675 > 0.052) -> capped <= 0.05
    w_inc, orders_inc, g3_inc = _run_case(0.15, "inc")
    assert w_inc["US00"] <= 0.05 + 1e-9
    assert g3_inc == 0

    # Case B: allocator holds US00 at 0.052 (0.052 / 0.50 = 0.104) -> no forced premature SELL
    w_hold, orders_hold, g3_hold = _run_case(0.052 / 0.50, "hold")
    assert g3_hold == 0
    assert not any(str(side).upper() == "SELL" for side, _ in orders_hold)
    assert w_hold["US00"] == pytest.approx(0.052, abs=1e-4)


# =============================================================================
# 3. Shadow Book & DRY_RUN in tmp_path
# =============================================================================


def test_m3_seventh_shadow_book_dry_run_isolated_tmp_path(tmp_path: Path) -> None:
    book_ids = [b["book_id"] for b in NEXTGEN_FROZEN_BOOKS]
    assert len(book_ids) == 8
    expected_books = {
        "tri_50_15_35_ema05_shadow",
        "bb_60_0_40_ema05_shadow",
        "bb_60_0_40_ema05_ntz_dynfx_shadow",
        "tri_50_15_35_ema05_slsqp_tax22_shadow",
        "tri_50_15_35_ema05_core_slsqp_tax22_shadow",
        "tri_50_15_35_condls_split_slsqp_shadow",
        "tri_ret_40_15_45_champ_shadow",
        "tri_ret_35_15_50_next_champ_shadow",
    }
    assert set(book_ids) == expected_books

    pre_snap_hash = _sha256_or_none(DEFAULT_NEXTGEN_SNAPSHOT_PATH)
    pre_db_hash = _sha256_or_none(DEFAULT_NEXTGEN_SHADOW_DB_PATH)

    cache_dir = tmp_path / "cache30y"
    _build_synthetic_30y_cache(cache_dir)

    oos_dates = pd.bdate_range("2026-11-02", "2026-12-22")
    oos_rows = []
    for dt in oos_dates:
        for i in range(6):
            oos_rows.append(
                {
                    "date": dt,
                    "symbol": f"SYM{i:02d}",
                    "is_krx": i >= 3,
                    "fwd_ret": 0.01,
                    "z_base20": 0.5 - 0.15 * i,
                    "z_base20_ema05": 0.5 - 0.15 * i,
                }
            )
    oos_path = tmp_path / "oos.parquet"
    pd.DataFrame(oos_rows).to_parquet(oos_path)

    tmp_db = tmp_path / "nextgen_shadow.db"
    tmp_snap = tmp_path / "nextgen_shadow_latest.json"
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
    )

    assert snap["mode"] == "DRY_RUN"
    assert snap["promotion_status"] == "SHADOW_ONLY"
    assert snap["live_promotion"] == "BLOCKED"
    assert snap["live_orders_submitted"] == 0
    assert len(snap["books"]) == 8
    b7 = next(b for b in snap["books"] if b["book_id"] == "tri_ret_40_15_45_champ_shadow")
    assert b7["weights"] == {"core": 0.40, "lf_tsmom": 0.15, "sat": 0.45}
    b8 = next(b for b in snap["books"] if b["book_id"] == "tri_ret_35_15_50_next_champ_shadow")
    assert b8["weights"] == {"core": 0.35, "lf_tsmom": 0.15, "sat": 0.50}
    assert tmp_db.exists()
    assert tmp_snap.exists()

    # Tracked production shadow artifacts must remain completely untouched
    assert _sha256_or_none(DEFAULT_NEXTGEN_SNAPSHOT_PATH) == pre_snap_hash
    assert _sha256_or_none(DEFAULT_NEXTGEN_SHADOW_DB_PATH) == pre_db_hash


# =============================================================================
# 4. R1 / R2 Guardrail Verification
# =============================================================================


def test_m3_r1_r2_governance_guardrails_preserved() -> None:
    gates_path = ROOT / "benchmarks" / "phase3_promotion_gates.json"
    assert gates_path.exists()
    gates_data = json.loads(gates_path.read_text(encoding="utf-8"))
    assert gates_data["live_promotion"] == "BLOCKED"

    if DEFAULT_NEXTGEN_SNAPSHOT_PATH.exists():
        snap_data = json.loads(DEFAULT_NEXTGEN_SNAPSHOT_PATH.read_text(encoding="utf-8"))
        assert snap_data["promotion_status"] == "SHADOW_ONLY"
        assert snap_data["live_promotion"] == "BLOCKED"
