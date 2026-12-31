"""Adversarial, causality-perturbation, and solver-boundary probes for M1/M2 (2026-12-29)."""
from __future__ import annotations

import math
import sqlite3
from pathlib import Path
from typing import Any, Dict, Tuple

import numpy as np
import pandas as pd
import pytest

from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_30yr_pipeline import CaseInsensitiveDict, HistoricalDataPipeline
from src.backtest.multi_asset_engine import MultiAssetPortfolioEngine
from src.config import TradingConfig
from src.pipeline.portfolio_oms_stage import run_portfolio_and_oms_stage
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator


def _make_price_df(
    dates: pd.DatetimeIndex,
    start_px: float = 100.0,
    drift: float = 0.0008,
    vol: float = 0.012,
    seed: int = 7,
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rets = drift + rng.normal(0.0, vol, size=len(dates))
    close = start_px * np.cumprod(1.0 + rets)
    return pd.DataFrame(
        {
            "Open": close * 0.998,
            "High": close * 1.005,
            "Low": close * 0.995,
            "Close": close,
            "Volume": np.full(len(dates), 2_000_000.0),
        },
        index=dates,
    )


def _make_mixed_universe(
    *,
    n_us: int = 6,
    n_krx: int = 6,
    dates: pd.DatetimeIndex | None = None,
    n_bars: int = 80,
    start_date: str = "2026-06-01",
    vol: float = 0.012,
    drift_base: float = 0.0006,
    adv_us: float = 5e11,
    adv_krx: float = 1e12,
    single_sector: bool = False,
) -> Tuple[pd.DataFrame, Dict[str, pd.DataFrame]]:
    if dates is None:
        dates = pd.bdate_range(start_date, periods=n_bars)
    rows = []
    prices: Dict[str, pd.DataFrame] = {}

    for i in range(n_us):
        sym = f"US{i:02d}"
        px_df = _make_price_df(dates, start_px=150.0 + 10.0 * i, drift=drift_base + 0.0002 * i, vol=vol, seed=10 + i)
        prices[sym] = px_df
        rows.append(
            {
                "symbol": sym,
                "market": "SP500",
                "currency": "USD",
                "sector": "TECH" if single_sector else f"US_SEC_{i % 3}",
                "ensemble_expected_return": 12.0 + 1.2 * i,
                "ensemble_score": 0.45 + 0.04 * i,
                "reg_score": 0.85 - 0.06 * i,
                "close": float(px_df["Close"].iloc[-1]),
                "close_price": float(px_df["Close"].iloc[-1]),
                "adv": adv_us,
            }
        )

    for j in range(n_krx):
        sym = f"{5930 + j:06d}"
        px_df = _make_price_df(dates, start_px=60_000.0 + 5_000.0 * j, drift=drift_base + 0.0003 * j, vol=vol, seed=100 + j)
        prices[sym] = px_df
        rows.append(
            {
                "symbol": sym,
                "market": "KOSPI",
                "currency": "KRW",
                "sector": "TECH" if single_sector else f"KR_SEC_{j % 3}",
                "ensemble_expected_return": 11.0 + 1.3 * j,
                "ensemble_score": 0.42 + 0.045 * j,
                "reg_score": 0.50,
                "close": float(px_df["Close"].iloc[-1]),
                "close_price": float(px_df["Close"].iloc[-1]),
                "adv": adv_krx,
            }
        )

    df = pd.DataFrame(rows)
    df.attrs["expected_return_unit"] = "pct"
    return df, prices


def _build_30y_cache(cache_dir: Path, *, future_shock: bool = False, cut_date: str = "2026-12-22") -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    dates = pd.bdate_range("2025-01-01", "2026-12-30")
    cut_ts = pd.Timestamp(cut_date)
    for idx_f, fname in enumerate(
        ("sp500_panel.parquet", "tlt_panel.parquet", "ief_panel.parquet", "gold_panel.parquet")
    ):
        rng = np.random.default_rng(50 + idx_f)
        close = 100.0 * np.cumprod(1.0 + 0.0005 + rng.normal(0.0, 0.01, size=len(dates)))
        if future_shock:
            close[dates > cut_ts] *= 0.15 if idx_f % 2 == 0 else 4.0
        pd.DataFrame({"Close": close}, index=dates).to_parquet(cache_dir / fname)

    vix = np.full(len(dates), 15.0)
    vix3m = np.full(len(dates), 18.0)
    vix[dates <= cut_ts] = 28.0
    vix3m[dates <= cut_ts] = 22.0
    if future_shock:
        vix[dates > cut_ts] = 85.0
        vix3m[dates > cut_ts] = 20.0
    pd.DataFrame({"vix": vix, "vix3m": vix3m}, index=dates).to_parquet(cache_dir / "macro_extended_series.parquet")

    pd.DataFrame(
        {
            "observation_date": ["2026-10-31", "2026-11-30", "2026-12-22"],
            "date_available": ["2026-11-15", "2026-12-15", "2026-12-23"],
            "krw_cd91": [3.25, 2.95, 19.99 if future_shock else 2.95],
        }
    ).to_parquet(cache_dir / "krw_cd91_fred.parquet")


def test_oms_stage_future_infer_data_dict_causality(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Perturbing bars strictly after as_of_date in infer_data_dict MUST NOT alter allocations."""
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
    as_of = "2026-12-22 15:30:00"
    cut_ts = pd.Timestamp("2026-12-22")

    dates_full = pd.bdate_range("2026-06-01", "2026-12-30")
    df_base, prices_a = _make_mixed_universe(n_us=6, n_krx=6, dates=dates_full)
    # Fix snapshot close_price on df_base to the causal 2026-12-22 close
    for idx_r, row_r in df_base.iterrows():
        sym = str(row_r["symbol"])
        c_asof = float(prices_a[sym].loc[prices_a[sym].index <= cut_ts, "Close"].iloc[-1])
        df_base.at[idx_r, "close"] = c_asof
        df_base.at[idx_r, "close_price"] = c_asof

    prices_b: Dict[str, pd.DataFrame] = {}
    for i, (sym, px_df) in enumerate(prices_a.items()):
        mod = px_df.copy()
        mod.loc[mod.index > cut_ts, "Close"] *= (0.20 if i % 2 == 0 else 5.0)
        prices_b[sym] = mod

    cfg = TradingConfig()
    cfg.cache_30y_dir = str(tmp_path / "empty_cache")

    ens_a, alloc_a, *_ = run_portfolio_and_oms_stage(
        cfg=cfg,
        ensemble_df_merged=df_base.copy(),
        infer_data_dict=prices_a,
        indicator_infer=pd.DataFrame(),
        current_2d_regime="BULL_LOW_VOL",
        current_2d_regime_probs=None,
        max_alloc=1.0,
        crisis_lvl="NORMAL",
        usdkrw_report=1350.0,
        _trade_db_path=str(tmp_path / "a.db"),
        as_of=as_of,
        strict_order_fx=False,
    )
    ens_b, alloc_b, *_ = run_portfolio_and_oms_stage(
        cfg=cfg,
        ensemble_df_merged=df_base.copy(),
        infer_data_dict=prices_b,
        indicator_infer=pd.DataFrame(),
        current_2d_regime="BULL_LOW_VOL",
        current_2d_regime_probs=None,
        max_alloc=1.0,
        crisis_lvl="NORMAL",
        usdkrw_report=1350.0,
        _trade_db_path=str(tmp_path / "b.db"),
        as_of=as_of,
        strict_order_fx=False,
    )

    wa = dict(zip(alloc_a["symbol"], alloc_a["weight"]))
    wb = dict(zip(alloc_b["symbol"], alloc_b["weight"]))
    assert set(wa) == set(wb)
    for sym in wa:
        assert wa[sym] == pytest.approx(wb[sym], abs=1e-12), f"Future prices leaked into weight[{sym}]"
    pa = dict(zip(ens_a["symbol"], ens_a["portfolio_weight"]))
    pb = dict(zip(ens_b["symbol"], ens_b["portfolio_weight"]))
    for sym in pa:
        assert pa[sym] == pytest.approx(pb[sym], abs=1e-12), f"Future prices leaked into portfolio_weight[{sym}]"


def test_oms_stage_future_indicator_infer_causality(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Perturbing rows strictly after as_of_date in indicator_infer MUST NOT alter weights or 4Q/3D state."""
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
    as_of = "2026-12-22 15:30:00"
    cut_ts = pd.Timestamp("2026-12-22")

    dates_px = pd.bdate_range("2026-06-01", "2026-12-22")
    df_u, prices = _make_mixed_universe(n_us=8, n_krx=0, dates=dates_px, vol=0.008, drift_base=0.0004)
    df_u["ensemble_expected_return"] = np.linspace(5.0, 7.1, len(df_u))

    ind_dates = pd.bdate_range("2025-01-01", "2026-12-30")
    ind_a = pd.DataFrame({"us3m": 1.0, "vix_raw": 15.0, "hy_spread": 3.5, "usdkrw": 1350.0}, index=ind_dates)
    ind_b = ind_a.copy()
    fut_mask = ind_b.index > cut_ts
    ind_b.loc[fut_mask, "us3m"] = 14.5
    ind_b.loc[fut_mask, "vix_raw"] = 75.0
    ind_b.loc[fut_mask, "hy_spread"] = 12.0
    ind_b.loc[fut_mask, "usdkrw"] = 1900.0

    cfg = TradingConfig()
    cfg.cache_30y_dir = str(tmp_path / "empty_cache")

    _, alloc_a, q4_a, fx_a, sh_a, _ = run_portfolio_and_oms_stage(
        cfg=cfg,
        ensemble_df_merged=df_u.copy(),
        infer_data_dict=dict(prices),
        indicator_infer=ind_a,
        current_2d_regime="BULL_LOW_VOL",
        current_2d_regime_probs=None,
        max_alloc=1.0,
        crisis_lvl="NORMAL",
        usdkrw_report=1350.0,
        _trade_db_path=str(tmp_path / "ia.db"),
        as_of=as_of,
        strict_order_fx=False,
    )
    _, alloc_b, q4_b, fx_b, sh_b, _ = run_portfolio_and_oms_stage(
        cfg=cfg,
        ensemble_df_merged=df_u.copy(),
        infer_data_dict=dict(prices),
        indicator_infer=ind_b,
        current_2d_regime="BULL_LOW_VOL",
        current_2d_regime_probs=None,
        max_alloc=1.0,
        crisis_lvl="NORMAL",
        usdkrw_report=1350.0,
        _trade_db_path=str(tmp_path / "ib.db"),
        as_of=as_of,
        strict_order_fx=False,
    )

    wa = dict(zip(alloc_a["symbol"], alloc_a["weight"]))
    wb = dict(zip(alloc_b["symbol"], alloc_b["weight"]))
    for sym in wa:
        assert wa[sym] == pytest.approx(wb[sym], abs=1e-12)
    assert q4_a == q4_b
    assert fx_a == pytest.approx(fx_b, abs=1e-12)
    assert sh_a == pytest.approx(sh_b, abs=1e-12)


def test_oms_stage_future_parquet_cd91_and_ema_db_causality(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Future rows in 30y parquets, macro_extended, krw_cd91_fred, and EMA DB (date >= as_of) must not leak."""
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
    as_of = "2026-12-22 15:30:00"
    dates_px = pd.bdate_range("2026-06-01", "2026-12-22")
    df_u, prices = _make_mixed_universe(n_us=5, n_krx=5, dates=dates_px)

    cache_a = tmp_path / "cache_a"
    cache_b = tmp_path / "cache_b"
    _build_30y_cache(cache_a, future_shock=False)
    _build_30y_cache(cache_b, future_shock=True)

    db_a = tmp_path / "oms_a.db"
    db_b = tmp_path / "oms_b.db"
    # Seed same-day and future EMA rows into db_b; only strictly prior (< 2026-12-22) may be loaded
    conn = sqlite3.connect(str(db_b))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS portfolio_ema_score_state "
        "(account_id TEXT NOT NULL, as_of_date TEXT NOT NULL, symbol TEXT NOT NULL, ema_score REAL NOT NULL, "
        "PRIMARY KEY (account_id, as_of_date, symbol))"
    )
    conn.execute("INSERT INTO portfolio_ema_score_state VALUES ('DEFAULT_ACCOUNT', '2026-12-22', 'US00', 888.0)")
    conn.execute("INSERT INTO portfolio_ema_score_state VALUES ('DEFAULT_ACCOUNT', '2026-12-23', 'US00', 999.0)")
    conn.commit()
    conn.close()

    cfg_a = TradingConfig()
    cfg_a.cache_30y_dir = str(cache_a)
    cfg_b = TradingConfig()
    cfg_b.cache_30y_dir = str(cache_b)

    _, alloc_a, *_ = run_portfolio_and_oms_stage(
        cfg=cfg_a,
        ensemble_df_merged=df_u.copy(),
        infer_data_dict=dict(prices),
        indicator_infer=pd.DataFrame(),
        current_2d_regime="BULL_LOW_VOL",
        current_2d_regime_probs=None,
        max_alloc=1.0,
        crisis_lvl="NORMAL",
        usdkrw_report=1350.0,
        _trade_db_path=str(db_a),
        as_of=as_of,
        strict_order_fx=False,
    )
    _, alloc_b, *_ = run_portfolio_and_oms_stage(
        cfg=cfg_b,
        ensemble_df_merged=df_u.copy(),
        infer_data_dict=dict(prices),
        indicator_infer=pd.DataFrame(),
        current_2d_regime="BULL_LOW_VOL",
        current_2d_regime_probs=None,
        max_alloc=1.0,
        crisis_lvl="NORMAL",
        usdkrw_report=1350.0,
        _trade_db_path=str(db_b),
        as_of=as_of,
        strict_order_fx=False,
    )

    wa = dict(zip(alloc_a["symbol"], alloc_a["weight"]))
    wb = dict(zip(alloc_b["symbol"], alloc_b["weight"]))
    assert wa == pytest.approx(wb, abs=1e-12)
    assert alloc_a.attrs["ema_scores"] == pytest.approx(alloc_b.attrs["ema_scores"], abs=1e-12)
    assert alloc_a.attrs["multi_sleeve_plan"]["tsmom_target_weights"] == alloc_b.attrs["multi_sleeve_plan"]["tsmom_target_weights"]
    assert alloc_a.attrs["multi_sleeve_plan"]["cd91_cash_sweep"] == alloc_b.attrs["multi_sleeve_plan"]["cd91_cash_sweep"]
    assert alloc_b.attrs["multi_sleeve_plan"]["cd91_cash_sweep"]["rate_decimal"] == pytest.approx(0.0295)


@pytest.mark.parametrize(("n_syms", "single_sector"), [(1, False), (2, False), (5, False), (5, True)])
def test_slsqp_small_universe_feasibility_clamp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, n_syms: int, single_sector: bool
) -> None:
    """len(valid_symbols) == 1, 2, 5 with slsqp_hard_cap=0.10 and target_sum >= 0.95 must clamp cleanly."""
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    cfg = TradingConfig()
    cfg.enable_vol_scaled_slsqp_cap = False
    cfg.slsqp_hard_cap = 0.10

    df, prices = _make_mixed_universe(
        n_us=n_syms, n_krx=0, n_bars=80, vol=0.005, drift_base=0.0020, adv_us=5e11, single_sector=single_sector
    )
    df["ensemble_expected_return"] = 20.0 + np.arange(n_syms, dtype=float)
    alloc = UnifiedPortfolioAllocator(target_volatility=0.25, max_single_weight=0.50, max_sector_weight=0.35 if single_sector else 1.0, config=cfg)

    res = alloc.allocate(df, prices_dict=prices, total_portfolio_value=1_000_000.0, regime="BULL_LOW_VOL", top_n=10)
    assert not res.empty
    assert len(res) == n_syms
    assert np.all(np.isfinite(res["weight"].to_numpy(dtype=float)))
    if n_syms >= 2:
        assert res.attrs["slsqp_applied"] is True
        assert res.attrs["slsqp_converged"] is True
        assert float(res["weight"].max()) <= 0.10 + 1e-6
        max_possible = 0.35 if single_sector else min(1.0, 0.10 * n_syms)
        assert float(res["weight"].sum()) <= max_possible + 1e-6
    else:
        assert res.attrs["slsqp_applied"] is False
        assert float(res["weight"].sum()) <= 0.50 + 1e-6


def test_crisis_regime_dict_vs_string_skips_slsqp(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """CRISIS >= 0.50 (string or dict) skips SLSQP; BULL=0.80 / CRISIS=0.10 runs SLSQP."""
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    cfg = TradingConfig()
    df, prices = _make_mixed_universe(n_us=5, n_krx=5, n_bars=80)
    alloc = UnifiedPortfolioAllocator(target_volatility=0.12, max_single_weight=0.20, config=cfg)

    res_crisis_str = alloc.allocate(df, prices_dict=prices, total_portfolio_value=100_000_000.0, regime="CRISIS", top_n=10)
    res_crisis_dict = alloc.allocate(
        df, prices_dict=prices, total_portfolio_value=100_000_000.0, regime={"CRISIS": 0.60, "BULL": 0.40}, top_n=10
    )
    res_crisis_tie = alloc.allocate(
        df, prices_dict=prices, total_portfolio_value=100_000_000.0, regime={"BULL_LOW_VOL": 0.50, "CRISIS": 0.50}, top_n=10
    )
    res_bull_dict = alloc.allocate(
        df, prices_dict=prices, total_portfolio_value=100_000_000.0, regime={"BULL": 0.80, "CRISIS": 0.10}, top_n=10
    )

    assert res_crisis_str.attrs["slsqp_applied"] is False
    assert res_crisis_dict.attrs["slsqp_applied"] is False
    assert res_crisis_tie.attrs["slsqp_applied"] is False
    assert res_bull_dict.attrs["slsqp_applied"] is True
    assert float(res_crisis_str["weight"].sum()) <= 0.15 + 1e-6
    assert float(res_crisis_dict["weight"].sum()) <= 0.49 + 1e-6


def test_legacy_config_none_and_decimal_return_unit_preservation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """config=None keeps legacy path untouched; TradingConfig preserves decimal*100 % return units."""
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    df, prices = _make_mixed_universe(n_us=5, n_krx=5, n_bars=80)
    expected_pct_sorted = np.sort(df["ensemble_expected_return"].to_numpy(dtype=float))

    alloc_legacy = UnifiedPortfolioAllocator(target_volatility=0.12, max_single_weight=0.20, config=None)
    res_leg = alloc_legacy.allocate(df, prices_dict=prices, total_portfolio_value=100_000_000.0, regime="BULL_LOW_VOL", top_n=10)
    assert res_leg.attrs["slsqp_applied"] is False
    assert res_leg.attrs["ema_applied"] is False
    assert res_leg.attrs["us_krx_split_applied"] is False
    assert "_blended_rank_score" not in res_leg.columns
    assert np.allclose(np.sort(res_leg["predicted_return"].to_numpy(dtype=float)), expected_pct_sorted, atol=1e-9)

    # Decimal expected return input (no attrs['expected_return_unit']) must stay in % (11..20), never corrupted by (0,1] ranks
    df_dec = df.copy()
    df_dec.attrs = {}
    df_dec["ensemble_expected_return"] = df_dec["ensemble_expected_return"] / 100.0
    cfg = TradingConfig()
    alloc_cfg = UnifiedPortfolioAllocator(target_volatility=0.12, max_single_weight=0.20, config=cfg)
    res_cfg = alloc_cfg.allocate(df_dec, prices_dict=prices, total_portfolio_value=100_000_000.0, regime="BULL_LOW_VOL", top_n=10)
    assert res_cfg.attrs["predicted_return_unit"] == "pct"
    assert float(res_cfg["predicted_return"].min()) > 5.0
    assert float(res_cfg["predicted_return"].max()) < 30.0


@pytest.mark.parametrize(
    ("field_name", "bad_val"),
    [
        ("satellite_ema_alpha", 0.0),
        ("satellite_ema_alpha", math.nan),
        ("max_gross_leverage", 1.50),
        ("max_gross_leverage", math.inf),
        ("drift_trim_trigger_mult", 0.90),
    ],
)
def test_trading_config_invalid_bounds_raise_value_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, field_name: str, bad_val: Any
) -> None:
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    cfg = TradingConfig()
    setattr(cfg, field_name, bad_val)
    with pytest.raises(ValueError):
        cfg.validate()


def test_kill_switch_active_tri_champ_blocks_buys_and_caps_equity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Active KILL_SWITCH with TRI_RET_40_15_45 blocks BUY plans fail-closed and keeps equity weights <= 0.05."""
    monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
    monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
    ks_file = tmp_path / "KILL_SWITCH"
    ks_file.write_text("ACTIVE", encoding="utf-8")
    monkeypatch.setenv("KILL_SWITCH_PATH", str(ks_file))

    cfg = TradingConfig()
    cfg.cache_30y_dir = str(tmp_path / "empty_cache")
    df, prices = _make_mixed_universe(n_us=5, n_krx=5, n_bars=60)
    trade_db = tmp_path / "ks.db"

    ens_out, alloc_out, *_ = run_portfolio_and_oms_stage(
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
    assert float(ens_out["portfolio_weight"].max()) <= 0.05 + 1e-9
    assert alloc_out.attrs["multi_sleeve_plan"]["live_sleeve_mode"] == "TRI_RET_40_15_45"
    conn = sqlite3.connect(str(trade_db))
    try:
        buy_cnt = conn.execute("SELECT COUNT(*) FROM order_plans WHERE action = 'BUY'").fetchone()[0]
    finally:
        conn.close()
    assert buy_cnt == 0


def test_backtester_missing_tr_dir_fallback_and_1x_dynlev_noop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Missing TR directory falls back to raw local prices; dynamic_financing_leverage=True is a no-op at 1.0x."""
    import src.backtest.historical_30yr_backtester as bt_mod

    monkeypatch.setattr(bt_mod, "TRADING_SYSTEM_DIR", tmp_path)
    dates = pd.bdate_range("2020-01-01", periods=80)
    panels = CaseInsensitiveDict(
        {
            "SP500": pd.DataFrame({"Close": np.linspace(100.0, 120.0, len(dates))}, index=dates),
            "KOSPI": pd.DataFrame({"Close": np.linspace(2000.0, 2300.0, len(dates))}, index=dates),
        }
    )
    dp = HistoricalDataPipeline(cache_dir=str(tmp_path / "hist_cache"), use_cache=False, auto_download=False)

    bt_tr = Historical30YrBacktester(
        data_pipeline=dp, start_date="2020-01-01", end_date="2020-04-30",
        markets=["SP500", "KOSPI"], use_fx_conversion=False, use_tr_etf_splice=True,
    )
    bt_tr._panels = panels
    bt_tr._prepare_matrices()

    bt_raw = Historical30YrBacktester(
        data_pipeline=dp, start_date="2020-01-01", end_date="2020-04-30",
        markets=["SP500", "KOSPI"], use_fx_conversion=False, use_tr_etf_splice=False,
    )
    bt_raw._panels = panels
    bt_raw._prepare_matrices()
    pd.testing.assert_frame_equal(bt_tr._local_price_matrix, bt_raw._local_price_matrix)

    # 1.0x dynamic_financing_leverage=True vs False no-op check
    rng = np.random.default_rng(11)
    mkts = ["SP500", "NASDAQ", "KOSPI", "GOLD", "IEF", "TLT"]
    p_map, l_map, rets = {}, {}, []
    for m in mkts:
        r = 0.0006 + 0.01 * rng.standard_normal(260)
        p = 100.0 * np.cumprod(1.0 + r)
        p_map[m] = p
        l_map[m] = p
        rets.append(r)
    cov = np.cov(np.column_stack(rets), rowvar=False)
    ann_v = np.sqrt(np.diag(cov) * 252.0)
    q_state = {
        "quadrant_probs": {"Q1_GOLDILOCKS": 0.75, "Q2_REFLATION": 0.15, "Q3_STAGFLATION": 0.05, "Q4_DEFLATION": 0.05},
        "growth_z": 0.8, "inflation_z": 0.0, "rate_shock_z": -0.2, "stress_z": -0.3,
        "us3m_rate": 0.02, "vix_level": 14.0, "vix_term_ratio": 1.08, "dominant_quadrant": "Q1_GOLDILOCKS",
    }
    eng_on = MultiAssetPortfolioEngine(max_gross_leverage=1.0, dynamic_financing_leverage=True)
    eng_off = MultiAssetPortfolioEngine(max_gross_leverage=1.0, dynamic_financing_leverage=False)
    w_on, _ = eng_on.allocate_multi_asset(
        markets=mkts, p_valid_map=p_map, loc_valid_map=l_map, started_map={m: True for m in mkts},
        cov=cov, ann_vols=ann_v, quadrant_state=q_state, alphas={m: 0.5 for m in mkts},
        friction_config=Historical30YrBacktester.MARKET_FRICTION_CONFIG,
        liquidity_caps={m: 0.45 for m in mkts}, is_crisis=False, rolling_drawdown=0.0,
        equity_core_weights={"SP500": 0.4, "NASDAQ": 0.3, "KOSPI": 0.15}, base_currency="KRW",
        effective_borrow_rf_dec=0.12,
    )
    w_off, _ = eng_off.allocate_multi_asset(
        markets=mkts, p_valid_map=p_map, loc_valid_map=l_map, started_map={m: True for m in mkts},
        cov=cov, ann_vols=ann_v, quadrant_state=q_state, alphas={m: 0.5 for m in mkts},
        friction_config=Historical30YrBacktester.MARKET_FRICTION_CONFIG,
        liquidity_caps={m: 0.45 for m in mkts}, is_crisis=False, rolling_drawdown=0.0,
        equity_core_weights={"SP500": 0.4, "NASDAQ": 0.3, "KOSPI": 0.15}, base_currency="KRW",
        effective_borrow_rf_dec=0.12,
    )
    assert w_on == pytest.approx(w_off, abs=1e-12)
    assert sum(abs(v) for v in w_on.values()) <= 1.0001
