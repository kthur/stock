"""Regression tests for swarm alpha / TSMOM / tax-optimizer fixes (2026-12-30)."""
from __future__ import annotations

import math
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from src.risk.asset_location_tax_optimizer import (
    OVERSEAS_EXEMPTION_KRW,
    OVERSEAS_TAX_RATE,
    TaxLotEntry,
    plan_annual_gain_harvesting,
    plan_annual_tax_gain_harvest,
    simulate_after_tax_portfolio,
)
from src.risk.independent_alpha_sleeves import load_causal_filing_sentiment_scores
from src.risk.tsmom_cta_sleeve import (
    DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
    DEFAULT_TSMOM_LOOKBACK_WEIGHTS,
    compute_conditional_ls_tsmom_weights,
    compute_tsmom_sleeve_weights,
)
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator


def _make_price_df(
    n_bars: int,
    *,
    start_px: float,
    drift: float,
    vol: float,
    seed: int,
    start_date: str = "2025-01-02",
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start_date, periods=n_bars)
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
        index=idx,
    )


def _make_mixed_vol_universe() -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    rows = []
    prices: dict[str, pd.DataFrame] = {}
    # 6 low-vol US names (daily vol ~0.006 -> ann ~0.095 -> cap up to 0.14)
    # 6 high-vol KRX names (daily vol ~0.060 -> ann ~0.95 -> cap down to 0.054)
    for i in range(6):
        sym = f"US{i:02d}"
        px = _make_price_df(90, start_px=150.0, drift=0.0012, vol=0.006, seed=100 + i)
        prices[sym] = px
        rows.append({
            "symbol": sym,
            "market": "SP500",
            "currency": "USD",
            "sector": f"SEC_{i % 3}",
            "ensemble_expected_return": 18.0 - 0.5 * i,
            "ensemble_score": 0.90 - 0.05 * i,
            "reg_score": 0.85 - 0.06 * i,
            "close": float(px["Close"].iloc[-1]),
            "adv": 50_000_000.0,
        })
    for i in range(6):
        sym = f"{5930 + i:06d}"
        px = _make_price_df(90, start_px=50_000.0, drift=0.0010, vol=0.060, seed=200 + i)
        prices[sym] = px
        rows.append({
            "symbol": sym,
            "market": "KOSPI",
            "currency": "KRW",
            "sector": f"KR_SEC_{i % 3}",
            "ensemble_expected_return": 16.0 - 0.5 * i,
            "ensemble_score": 0.80 - 0.05 * i,
            "close": float(px["Close"].iloc[-1]),
            "adv": 20_000_000_000.0,
        })
    return pd.DataFrame(rows), prices


def test_vol_scaled_slsqp_cap_and_mixed_ema_scores() -> None:
    df, prices = _make_mixed_vol_universe()
    cfg_off = SimpleNamespace(
        enable_causal_ema_scores=True,
        enable_us_krx_split_scoring=True,
        enable_cost_aware_slsqp=True,
        enable_vol_scaled_slsqp_cap=False,
        slsqp_tax_rate=0.22,
        slsqp_hard_cap=0.10,
        slsqp_cost_scale=1.0,
        slsqp_risk_aversion=4.0,
        satellite_ema_alpha=0.50,
    )
    alloc_off = UnifiedPortfolioAllocator(target_volatility=0.35, max_single_weight=0.20, config=cfg_off)
    res_off = alloc_off.allocate(
        df, prices_dict=prices, total_portfolio_value=100_000_000.0, regime="BULL_LOW_VOL", top_n=12
    )
    assert res_off.attrs["slsqp_applied"] is True
    assert res_off.attrs["vol_scaled_slsqp_cap_applied"] is False
    assert float(res_off["weight"].max()) <= 0.10 + 1e-6

    # Mixed US + KRX ema_scores MUST contain KRX symbols as well as US symbols
    ema_scores = res_off.attrs["ema_scores"]
    for i in range(6):
        assert f"US{i:02d}" in ema_scores
        assert f"{5930 + i:06d}" in ema_scores

    # Vol-scaled cap enabled via config: high-vol KRX name is capped sharply down (~0.054),
    # while exact upper_bounds passed to SLSQP follow clip(cap * (0.28/max(sigma,0.10))**0.5, 0.05, 0.14)
    from unittest.mock import patch

    from src.risk import unified_portfolio_allocator as upa_mod

    captured: dict[str, np.ndarray] = {}
    orig_opt = upa_mod.optimize_cost_aware_weights

    def _spy_opt(alpha, cov, *args, **kwargs):
        captured["diag_sigma"] = np.sqrt(np.diag(cov))
        captured["upper_bounds"] = np.asarray(kwargs["upper_bounds"], dtype=np.float64)
        return orig_opt(alpha, cov, *args, **kwargs)

    cfg_on = SimpleNamespace(**{**cfg_off.__dict__, "enable_vol_scaled_slsqp_cap": True})
    alloc_on = UnifiedPortfolioAllocator(target_volatility=0.35, max_single_weight=0.20, config=cfg_on)
    with patch.object(upa_mod, "optimize_cost_aware_weights", side_effect=_spy_opt):
        res_on = alloc_on.allocate(
            df, prices_dict=prices, total_portfolio_value=100_000_000.0, regime="BULL_LOW_VOL", top_n=12
        )
    assert res_on.attrs["slsqp_applied"] is True
    assert res_on.attrs["vol_scaled_slsqp_cap_applied"] is True
    expected_ub = np.clip(0.10 * (0.28 / np.maximum(captured["diag_sigma"], 0.10)) ** 0.50, 0.05, 0.14)
    np.testing.assert_allclose(captured["upper_bounds"], expected_ub, atol=1e-12)
    assert float(expected_ub.max()) > 0.135  # low-vol US names unlock up to 0.14
    assert float(expected_ub.min()) < 0.065  # high-vol KRX names tightened toward 0.05
    assert float(res_on["weight"].max()) <= 0.14 + 1e-6
    kr_max_off = float(res_off.loc[~res_off["symbol"].str.startswith("US"), "weight"].max())
    kr_max_on = float(res_on.loc[~res_on["symbol"].str.startswith("US"), "weight"].max())
    assert kr_max_on < kr_max_off - 0.03
    assert kr_max_on < 0.065


def test_conditional_ls_tsmom_lookback_weights_and_rebal_ema() -> None:
    rng = np.random.default_rng(19)
    idx = pd.bdate_range("2020-01-01", periods=360)
    cols = ["A", "B", "C", "D", "E"]
    rets = rng.normal(-0.002, 0.006, size=(len(idx), len(cols)))
    # Sharp recent bounce (20 bars) so 21d is POSITIVE while 63d and 252d remain NEGATIVE
    rets[-20:, :] = 0.005
    px = pd.DataFrame(100.0 * np.cumprod(1.0 + rets, axis=0), index=idx, columns=cols)
    vix = pd.Series(16.0, index=idx)
    vix3m = pd.Series(19.0, index=idx)
    vix.iloc[-25:-1] = 35.0

    assert DEFAULT_COND_LS_LOOKBACK_WEIGHTS == ((63, 0.35), (252, 0.65))
    assert DEFAULT_TSMOM_LOOKBACK_WEIGHTS == ((21, 0.20), (63, 0.30), (252, 0.50))

    res_def = compute_conditional_ls_tsmom_weights(px, vix=vix, vix3m=vix3m, vix_ratio_threshold=1.05)
    res_63 = compute_conditional_ls_tsmom_weights(
        px,
        vix=vix,
        vix3m=vix3m,
        vix_ratio_threshold=1.05,
        lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
    )
    w_lf_63 = compute_tsmom_sleeve_weights(px, allow_short=False, lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS)
    np.testing.assert_allclose(res_63["weights_lf"].to_numpy(), w_lf_63.to_numpy(), atol=1e-12)
    assert not np.allclose(res_def["weights"].iloc[-1].to_numpy(), res_63["weights"].iloc[-1].to_numpy())

    res_ema = compute_conditional_ls_tsmom_weights(
        px,
        vix=vix,
        vix3m=vix3m,
        vix_ratio_threshold=1.05,
        lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
        rebal_ema_alpha=0.50,
    )
    raw_turn = float(np.abs(res_63["weights"].diff()).sum(axis=1).sum())
    ema_turn = float(np.abs(res_ema["weights"].diff()).sum(axis=1).sum())
    assert ema_turn < raw_turn

    # Strict causality with rebal_ema_alpha=0.50
    px_pert = px.copy()
    px_pert.iloc[-1] *= 4.0
    vix_pert = vix.copy()
    vix_pert.iloc[-1] = 99.0
    res_ema_pert = compute_conditional_ls_tsmom_weights(
        px_pert,
        vix=vix_pert,
        vix3m=vix3m,
        vix_ratio_threshold=1.05,
        lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
        rebal_ema_alpha=0.50,
    )
    np.testing.assert_allclose(res_ema["weights"].iloc[-1].to_numpy(), res_ema_pert["weights"].iloc[-1].to_numpy(), atol=1e-12)

    with pytest.raises(ValueError):
        compute_conditional_ls_tsmom_weights(px, rebal_ema_alpha=0.0)


def test_gain_harvest_negative_ytd_loss_expands_headroom() -> None:
    lots = [
        TaxLotEntry("L1", "QQQ", "GENERAL_OVERSEAS", 10.0, 200_000.0, 700_000.0, "2022-01-01"),
    ]
    # -1.0M YTD realized loss + 2.5M exemption -> 3.5M free gain-harvest room
    gh1 = plan_annual_gain_harvesting(lots, ytd_realized_gain_krw=-1_000_000.0)
    assert len(gh1) == 1
    assert math.isclose(float(gh1[0]["harvested_gain_krw"]), 3_500_000.0, abs_tol=5.0)

    gh2 = plan_annual_tax_gain_harvest(lots, ytd_realized_gain_krw=-1_000_000.0)
    assert math.isclose(float(gh2["harvested_gain_krw"]), 3_500_000.0, abs_tol=5.0)


def test_tax_basis_step_up_exact_algebra_preserved() -> None:
    # Single year: 100M -> 200M, 100% realized.
    # Tax = (100M - 2.5M) * 0.22 = 21.45M. Ending value = 200M - 21.45M = 178.55M.
    # If basis were stepped up to 200M instead of (100M - 21.45M), resid tax would misbehave;
    # exact step-up leaves 0 remaining unrealized gain after paying tax from proceeds.
    res = simulate_after_tax_portfolio(
        {"a": [1.00]},
        {"a": 1.0},
        initial_capital_krw=100_000_000.0,
        mode="GENERAL_NAIVE",
        realization_ratio=1.0,
        annual_rebalance_weights=False,
    )
    expected_tax = (100_000_000.0 - OVERSEAS_EXEMPTION_KRW) * OVERSEAS_TAX_RATE
    assert res["total_tax_paid_krw"] == pytest.approx(expected_tax, abs=2.0)
    assert res["ending_krw"] == pytest.approx(200_000_000.0 - expected_tax, abs=2.0)


def test_same_year_tlh_and_wrapper_prefee_friction() -> None:
    # Multi-sleeve year: winner +50%, loser -30% -> net +10% on 100M (realized = 6.5M > 2.5M)
    # Loser holds 15M unrealized loss -> same-year TLH harvests 4.0M to eliminate taxable gain.
    rets = {"WIN": [0.50], "LOSE": [-0.30]}
    w = {"WIN": 0.5, "LOSE": 0.5}
    r_gh = simulate_after_tax_portfolio(
        rets, w, initial_capital_krw=100_000_000.0, mode="GENERAL_GAIN_HARVEST", realization_ratio=0.65
    )
    r_tlh = simulate_after_tax_portfolio(
        rets, w, initial_capital_krw=100_000_000.0, mode="GENERAL_GH_PLUS_SAMEYEAR_TLH", realization_ratio=0.65
    )
    assert float(r_gh["tlh_harvested_krw"]) == 0.0
    assert float(r_tlh["tlh_harvested_krw"]) > 3_900_000.0
    assert float(r_tlh["total_tax_paid_krw"]) < float(r_gh["total_tax_paid_krw"])

    # WRAPPER_CONTROLLED with 200M initial capital keeps capital in GENERAL_OVERSEAS:
    # verifies both same-year TLH firing and exact pre-fee rebalance friction.
    r_wrap = simulate_after_tax_portfolio(
        rets,
        w,
        initial_capital_krw=200_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.65,
        enforce_contrib_caps=True,
        rebal_cost_bps_rt=20.0,
    )
    assert float(r_wrap["tlh_harvested_krw"]) > 0.0
    # Pre-fee total = 200M * 1.10 = 220M; drifted weights = [75/110, 35/110]; turn = 20/110
    turn = 20.0 / 110.0
    expected_rebal_fric = 220_000_000.0 * turn * 2.0 * (20.0 / 10_000.0)
    assert float(r_wrap["extra_friction_krw"]) >= expected_rebal_fric - 2.0

    # Zero-return dispersion check on exact pre-fee friction (no TLH/GH triggered)
    r_wrap_loss = simulate_after_tax_portfolio(
        {"WIN": [0.0], "LOSE": [-0.40]},
        w,
        initial_capital_krw=200_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.65,
        enforce_contrib_caps=True,
        rebal_cost_bps_rt=20.0,
    )
    pre_tot = 200_000_000.0 * 0.80
    turn_l = 0.5 * (abs(0.5 / 0.8 - 0.5) + abs(0.3 / 0.8 - 0.5))
    exact_pre_fee_fric = pre_tot * turn_l * 2.0 * (20.0 / 10_000.0)
    assert r_wrap_loss["extra_friction_krw"] == pytest.approx(exact_pre_fee_fric, abs=2.0)


def test_filing_sentiment_composite_sentiment_score_schema(tmp_path: Path) -> None:
    db = tmp_path / "market_indicators.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        """
        CREATE TABLE filing_sentiment_cache (
            symbol TEXT NOT NULL,
            filing_date TEXT NOT NULL,
            filing_id TEXT NOT NULL,
            composite_sentiment_score REAL,
            PRIMARY KEY (symbol, filing_id)
        )
        """
    )
    conn.executemany(
        "INSERT INTO filing_sentiment_cache VALUES (?, ?, ?, ?)",
        [
            ("AAPL", "2026-09-20", "f1", 0.75),
            ("MSFT", "2026-09-25", "f2", -0.25),
            ("NVDA", "2026-12-31", "f3", 0.99),  # future date MUST be excluded
        ],
    )
    conn.commit()
    conn.close()

    scores, status = load_causal_filing_sentiment_scores(db, "2026-10-01")
    assert status == "OK"
    assert scores["AAPL"] == pytest.approx(0.75, abs=1e-9)
    assert scores["MSFT"] == pytest.approx(-0.25, abs=1e-9)
    assert "NVDA" not in scores
