"""Black-box acceptance and regression tests for M1 long-term return improvements (2026-12-31)."""
from __future__ import annotations

import math
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from src.risk import unified_portfolio_allocator as upa_mod
from src.risk.asset_location_tax_optimizer import (
    IRP_MAX_RISKY_SHARE,
    simulate_after_tax_portfolio,
)
from src.risk.cost_aware_optimizer import optimize_cost_aware_weights
from src.risk.tsmom_cta_sleeve import (
    DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
    compute_conditional_ls_tsmom_weights,
    compute_tsmom_sleeve_weights,
)
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator


def _make_tsmom_panel(n_bars: int = 340, seed: int = 7) -> tuple[pd.DataFrame, pd.Series, pd.Series, pd.Series]:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2022-01-03", periods=n_bars)
    cols = ["A_STRONG_UP", "B_MILD_UP", "C_FLAT", "D_MILD_DN", "E_STRONG_DN"]
    drifts = np.array([0.0022, 0.0005, 0.0000, -0.0005, -0.0020], dtype=np.float64)
    rets = drifts[None, :] + rng.normal(0.0, 0.010, size=(n_bars, len(cols)))
    px = pd.DataFrame(100.0 * np.cumprod(1.0 + rets, axis=0), index=idx, columns=cols)
    vix = pd.Series(16.0, index=idx)
    vix3m = pd.Series(19.0, index=idx)
    vix.iloc[-30:] = 32.0
    eq_bench = pd.Series(100.0 * np.cumprod(1.0 + rng.normal(0.0003, 0.01, size=n_bars)), index=idx)
    return px, vix, vix3m, eq_bench


def _make_krx_price_df(
    idx: pd.DatetimeIndex,
    rets: np.ndarray,
    start_px: float = 50_000.0,
) -> pd.DataFrame:
    close = start_px * np.cumprod(1.0 + np.asarray(rets, dtype=np.float64))
    return pd.DataFrame(
        {
            "Open": close * 0.999,
            "High": close * 1.005,
            "Low": close * 0.995,
            "Close": close,
            "Volume": np.full(len(idx), 1_000_000.0),
        },
        index=idx,
    )


def _make_mixed_alloc_universe(n_bars: int = 90) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    idx = pd.bdate_range("2025-01-02", periods=n_bars)
    rng = np.random.default_rng(42)
    rows = []
    prices: dict[str, pd.DataFrame] = {}
    for i in range(6):
        sym = f"US{i:02d}"
        rets = 0.0010 + rng.normal(0.0, 0.006, size=n_bars)
        df_px = _make_krx_price_df(idx, rets, start_px=120.0 + i)
        prices[sym] = df_px
        rows.append(
            {
                "symbol": sym,
                "market": "SP500",
                "currency": "USD",
                "sector": f"SEC_{i % 3}",
                "ensemble_expected_return": 18.0 - 0.5 * i,
                "ensemble_score": 0.90 - 0.04 * i,
                "reg_score": 0.85 - 0.04 * i,
                "close": float(df_px["Close"].iloc[-1]),
                "adv": 50_000_000.0,
            }
        )
    for i in range(6):
        sym = f"{5930 + i:06d}"
        rets = 0.0008 + rng.normal(0.0, 0.045, size=n_bars)
        df_px = _make_krx_price_df(idx, rets, start_px=50_000.0 + 1000.0 * i)
        prices[sym] = df_px
        rows.append(
            {
                "symbol": sym,
                "market": "KOSPI",
                "currency": "KRW",
                "sector": f"KR_SEC_{i % 3}",
                "ensemble_expected_return": 15.0 - 0.5 * i,
                "ensemble_score": 0.80 - 0.04 * i,
                "close": float(df_px["Close"].iloc[-1]),
                "adv": 20_000_000_000.0,
            }
        )
    return pd.DataFrame(rows), prices


# =============================================================================
# Track 1: TSMOM continuous_tanh + trend_z_scale + causality
# =============================================================================


def test_track1_tsmom_default_sign_backward_compatibility() -> None:
    px, vix, vix3m, eq_b = _make_tsmom_panel()

    w_def = compute_tsmom_sleeve_weights(px, allow_short=True)
    w_sig = compute_tsmom_sleeve_weights(px, allow_short=True, signal_mode="sign", trend_z_scale=1.0)
    np.testing.assert_allclose(w_def.to_numpy(), w_sig.to_numpy(), atol=1e-12)

    c_def = compute_conditional_ls_tsmom_weights(
        px,
        vix=vix,
        vix3m=vix3m,
        equity_benchmark=eq_b,
        lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
        rebal_ema_alpha=0.50,
    )
    c_sig = compute_conditional_ls_tsmom_weights(
        px,
        vix=vix,
        vix3m=vix3m,
        equity_benchmark=eq_b,
        lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
        rebal_ema_alpha=0.50,
        signal_mode="sign",
        trend_z_scale=1.0,
    )
    np.testing.assert_allclose(c_def["weights"].to_numpy(), c_sig["weights"].to_numpy(), atol=1e-12)
    np.testing.assert_allclose(c_def["weights_lf"].to_numpy(), c_sig["weights_lf"].to_numpy(), atol=1e-12)
    np.testing.assert_allclose(c_def["weights_ls"].to_numpy(), c_sig["weights_ls"].to_numpy(), atol=1e-12)


def test_track1_tsmom_continuous_tanh_monotonic_and_forwarded() -> None:
    # Construct identical volatility assets (ann vol ~0.048 > min_valid_vol=0.02) with strictly ordered trend strengths
    idx = pd.bdate_range("2022-01-03", periods=320)
    rng = np.random.default_rng(123)
    noise = rng.normal(0.0, 0.003, size=len(idx))
    drifts = {"WEAK_POS": 0.0008, "MOD_POS": 0.0018, "STRONG_POS": 0.0035, "MOD_NEG": -0.0018, "STRONG_NEG": -0.0035}
    px = pd.DataFrame({k: 100.0 * np.cumprod(1.0 + d + noise) for k, d in drifts.items()}, index=idx)

    w_ls = compute_tsmom_sleeve_weights(
        px,
        allow_short=True,
        lookback_weights=((63, 1.0),),
        signal_mode="continuous_tanh",
        trend_z_scale=1.0,
        max_gross_leverage=5.0,
    )
    last_ls = w_ls.iloc[-1]
    assert np.all(np.isfinite(last_ls.to_numpy()))
    # Smoothly monotonic with trend z-score
    assert 0.0 < float(last_ls["WEAK_POS"]) < float(last_ls["MOD_POS"]) < float(last_ls["STRONG_POS"])
    assert float(last_ls["STRONG_NEG"]) < float(last_ls["MOD_NEG"]) < 0.0

    # Larger trend_z_scale compresses tanh(z / scale), smaller expands toward +-1
    w_tight = compute_tsmom_sleeve_weights(
        px, allow_short=True, lookback_weights=((63, 1.0),), signal_mode="continuous_tanh", trend_z_scale=0.5, max_gross_leverage=5.0
    )
    w_wide = compute_tsmom_sleeve_weights(
        px, allow_short=True, lookback_weights=((63, 1.0),), signal_mode="continuous_tanh", trend_z_scale=2.0, max_gross_leverage=5.0
    )
    assert float(w_tight.iloc[-1]["WEAK_POS"]) > float(last_ls["WEAK_POS"]) > float(w_wide.iloc[-1]["WEAK_POS"])

    # allow_short=False clips negative signals to [0, 1] -> non-negative weights
    w_lf = compute_tsmom_sleeve_weights(
        px, allow_short=False, lookback_weights=((63, 0.35), (252, 0.65)), signal_mode="continuous_tanh", trend_z_scale=1.2
    )
    assert float(w_lf.min().min()) >= 0.0
    assert float(w_lf.iloc[-1]["STRONG_NEG"]) == 0.0

    # compute_conditional_ls_tsmom_weights forwards signal_mode and trend_z_scale to BOTH w_lf and w_ls
    vix = pd.Series(15.0, index=idx)
    vix3m = pd.Series(18.0, index=idx)
    vix.iloc[-15:] = 30.0
    cond = compute_conditional_ls_tsmom_weights(
        px,
        vix=vix,
        vix3m=vix3m,
        lookback_weights=((63, 0.35), (252, 0.65)),
        signal_mode="continuous_tanh",
        trend_z_scale=1.2,
    )
    w_ls_ref = compute_tsmom_sleeve_weights(
        px, allow_short=True, lookback_weights=((63, 0.35), (252, 0.65)), signal_mode="continuous_tanh", trend_z_scale=1.2
    )
    np.testing.assert_allclose(cond["weights_lf"].to_numpy(), w_lf.to_numpy(), atol=1e-12)
    np.testing.assert_allclose(cond["weights_ls"].to_numpy(), w_ls_ref.to_numpy(), atol=1e-12)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"signal_mode": "invalid"},
        {"signal_mode": ""},
        {"signal_mode": "TANH"},
        {"signal_mode": 123},
        {"trend_z_scale": 0.0},
        {"trend_z_scale": -0.5},
        {"trend_z_scale": float("nan")},
        {"trend_z_scale": float("inf")},
        {"trend_z_scale": float("-inf")},
        {"trend_z_scale": True},
        {"trend_z_scale": False},
    ],
)
def test_track1_tsmom_validation_rejects_invalid_params(kwargs: dict) -> None:
    px, vix, vix3m, _ = _make_tsmom_panel(n_bars=120)
    with pytest.raises(ValueError):
        compute_tsmom_sleeve_weights(px, **kwargs)
    with pytest.raises(ValueError):
        compute_conditional_ls_tsmom_weights(px, vix=vix, vix3m=vix3m, **kwargs)


def test_track1_tsmom_continuous_tanh_causality_perturbation_invariance() -> None:
    px, vix, vix3m, eq_b = _make_tsmom_panel(n_bars=340, seed=19)
    cut_pos = 310

    w_base = compute_tsmom_sleeve_weights(
        px, allow_short=True, lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS, signal_mode="continuous_tanh", trend_z_scale=0.8
    )
    c_base = compute_conditional_ls_tsmom_weights(
        px,
        vix=vix,
        vix3m=vix3m,
        equity_benchmark=eq_b,
        lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
        rebal_ema_alpha=0.50,
        signal_mode="continuous_tanh",
        trend_z_scale=0.8,
    )

    px_pert = px.copy()
    px_pert.iloc[cut_pos:] *= 3.5
    vix_pert = vix.copy()
    vix_pert.iloc[cut_pos:] = 95.0
    eq_pert = eq_b.copy()
    eq_pert.iloc[cut_pos:] *= 0.25

    w_pert = compute_tsmom_sleeve_weights(
        px_pert, allow_short=True, lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS, signal_mode="continuous_tanh", trend_z_scale=0.8
    )
    c_pert = compute_conditional_ls_tsmom_weights(
        px_pert,
        vix=vix_pert,
        vix3m=vix3m,
        equity_benchmark=eq_pert,
        lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
        rebal_ema_alpha=0.50,
        signal_mode="continuous_tanh",
        trend_z_scale=0.8,
    )

    # At day `t = cut_pos`, perturbing prices/VIX/equity on day `t..end` MUST yield 0.0 diff for all bars <= cut_pos
    assert float(np.max(np.abs(w_base.iloc[: cut_pos + 1].to_numpy() - w_pert.iloc[: cut_pos + 1].to_numpy()))) <= 1e-12
    assert float(np.max(np.abs(c_base["weights"].iloc[: cut_pos + 1].to_numpy() - c_pert["weights"].iloc[: cut_pos + 1].to_numpy()))) <= 1e-12


# =============================================================================
# Track 2: cost_aware_optimizer loss-harvest + KRX resid momentum + vol cap
# =============================================================================


def test_track2_cost_aware_loss_harvest_zero_scale_backward_compatible() -> None:
    alpha = np.array([0.12, 0.12, 0.12], dtype=np.float64)
    cov = np.diag([0.04, 0.04, 0.04])
    wp = np.array([0.40, 0.40, 0.20], dtype=np.float64)
    cb = np.array([0.001, 0.001, 0.001], dtype=np.float64)
    cs = np.array([0.002, 0.002, 0.002], dtype=np.float64)
    g_signed = np.array([-0.35, 0.0, 0.35], dtype=np.float64)

    sol_clip = optimize_cost_aware_weights(
        alpha,
        cov,
        wp,
        cb,
        cs,
        unrealized_gain_frac=np.maximum(0.0, g_signed),
        tax_rate=0.22,
        target_sum_bounds=(0.60, 0.60),
    )
    sol_zero = optimize_cost_aware_weights(
        alpha,
        cov,
        wp,
        cb,
        cs,
        unrealized_gain_frac=g_signed,
        tax_rate=0.22,
        loss_harvest_credit_scale=0.0,
        target_sum_bounds=(0.60, 0.60),
    )
    for key in ("weights", "buys", "sells"):
        np.testing.assert_allclose(sol_clip[key], sol_zero[key], atol=1e-12)
    assert math.isclose(float(sol_clip["est_tax_drag_dec"]), float(sol_zero["est_tax_drag_dec"]), abs_tol=1e-12)
    assert float(sol_zero["est_tax_drag_dec"]) >= 0.0


def test_track2_cost_aware_loss_harvest_prefers_losers_and_prevents_cycling() -> None:
    # Symmetric alpha/risk/costs; must trim 0.30 of gross weight to satisfy target_sum=0.60
    alpha = np.array([0.10, 0.10, 0.10], dtype=np.float64)
    cov = np.diag([0.04, 0.04, 0.04])
    wp = np.array([0.30, 0.30, 0.30], dtype=np.float64)
    cb = np.array([0.0010, 0.0010, 0.0010], dtype=np.float64)
    cs = np.array([0.0020, 0.0020, 0.0020], dtype=np.float64)
    g_signed = np.array([-0.40, 0.0, 0.40], dtype=np.float64)

    sol = optimize_cost_aware_weights(
        alpha,
        cov,
        wp,
        cb,
        cs,
        unrealized_gain_frac=g_signed,
        tax_rate=0.22,
        loss_harvest_credit_scale=1.0,
        target_sum_bounds=(0.60, 0.60),
    )
    assert sol["success"] is True
    sells = np.asarray(sol["sells"], dtype=np.float64)
    buys = np.asarray(sol["buys"], dtype=np.float64)
    # Loser trimmed strictly more than flat asset, which is trimmed more than winner
    assert sells[0] > sells[1] + 1e-4
    assert sells[1] > sells[2] + 1e-4
    assert float(sol["est_tax_drag_dec"]) >= 0.0
    # Strict no buy-sell cycling (d_pos * d_neg == 0)
    assert np.all(buys * sells <= 1e-12)

    # Even with extreme loss (-1.0) and high tax_rate (0.80), 0.10 * cs floor keeps eff_cs > 0 and cycle-free
    sol_extreme = optimize_cost_aware_weights(
        alpha,
        cov,
        wp,
        cb,
        cs,
        unrealized_gain_frac=np.array([-1.0, 0.0, 0.5]),
        tax_rate=0.80,
        loss_harvest_credit_scale=1.0,
        target_sum_bounds=(0.60, 0.60),
    )
    assert sol_extreme["success"] is True
    assert np.all(np.asarray(sol_extreme["buys"]) * np.asarray(sol_extreme["sells"]) <= 1e-12)
    assert float(sol_extreme["est_tax_drag_dec"]) >= 0.0


@pytest.mark.parametrize("bad_scale", [True, False, float("nan"), float("inf"), float("-inf"), -0.01, 1.01])
def test_track2_cost_aware_loss_harvest_validation(bad_scale: object) -> None:
    alpha = np.array([0.10, 0.10], dtype=np.float64)
    cov = np.eye(2) * 0.04
    wp = np.array([0.5, 0.5], dtype=np.float64)
    cb = np.array([0.001, 0.001], dtype=np.float64)
    cs = np.array([0.002, 0.002], dtype=np.float64)
    with pytest.raises(ValueError):
        optimize_cost_aware_weights(alpha, cov, wp, cb, cs, loss_harvest_credit_scale=bad_scale)  # type: ignore[arg-type]


@pytest.mark.parametrize("bench_key", ["KOSPI", "^KS11", "069500.KS"])
def test_track2_krx_resid_momentum_causal_beta_vol_and_alignment(bench_key: str) -> None:
    n_bars = 80
    idx = pd.bdate_range("2025-01-02", periods=n_bars)
    rng = np.random.default_rng(77)
    r_mkt = 0.003 + rng.normal(0.0, 0.012, size=n_bars)
    # High-beta stock (beta=2.0) with POSITIVE idiosyncratic alpha; low-beta stock (beta=0.4) with NEGATIVE alpha
    eps_hi = 0.0015 + rng.normal(0.0, 0.003, size=n_bars)
    eps_lo = -0.0010 + rng.normal(0.0, 0.003, size=n_bars)
    r_hi = 2.0 * r_mkt + eps_hi
    r_lo = 0.4 * r_mkt + eps_lo

    prices = {
        bench_key: _make_krx_price_df(idx, r_mkt, start_px=2500.0),
        "005930": _make_krx_price_df(idx, r_hi, start_px=60_000.0),
        "000660": _make_krx_price_df(idx, r_lo, start_px=120_000.0),
    }

    res = UnifiedPortfolioAllocator._compute_causal_krx_resid_momentum(["005930", "000660"], prices, lookback=60)
    assert set(res.keys()) == {"005930", "000660"}
    assert res["005930"] > 0.5  # strongly positive residual momentum after removing 2.0 * r_mkt
    assert res["000660"] < 0.0  # negative residual momentum after removing 0.4 * r_mkt
    assert res["005930"] > res["000660"]

    # T perturbation invariance: adding/perturbing future unaligned bar `T+1` on stock after benchmark cutoff
    # must leave overlapping-date residual momentum identical (max_abs_diff <= 1e-12)
    extra_idx = idx.append(pd.DatetimeIndex([idx[-1] + pd.offsets.BDay(1)]))
    df_hi_extra = prices["005930"].reindex(extra_idx)
    df_hi_extra.iloc[-1] = df_hi_extra.iloc[-2] * 5.0
    prices_extra = {**prices, "005930": df_hi_extra}
    res_extra = UnifiedPortfolioAllocator._compute_causal_krx_resid_momentum(["005930", "000660"], prices_extra, lookback=60)
    assert math.isclose(res["005930"], res_extra["005930"], abs_tol=1e-12)
    assert math.isclose(res["000660"], res_extra["000660"], abs_tol=1e-12)


def test_track2_krx_resid_momentum_misaligned_degenerate_and_fallback() -> None:
    idx = pd.bdate_range("2025-01-02", periods=75)
    rng = np.random.default_rng(91)
    r_mkt = 0.001 + rng.normal(0.0, 0.010, size=len(idx))
    r_stk = 1.2 * r_mkt + 0.0005 + rng.normal(0.0, 0.004, size=len(idx))

    # Misaligned dates (drop 3 interior dates from stock) -> >= 60 aligned bars still succeeds cleanly
    df_mkt = _make_krx_price_df(idx, r_mkt, start_px=2500.0)
    df_stk = _make_krx_price_df(idx, r_stk, start_px=50_000.0).drop(idx[[10, 25, 40]])
    res_mis = UnifiedPortfolioAllocator._compute_causal_krx_resid_momentum(["005930"], {"KOSPI": df_mkt, "005930": df_stk}, lookback=60)
    assert "005930" in res_mis and math.isfinite(res_mis["005930"])

    # Degenerate benchmark variance (var <= 1e-12): constant benchmark -> beta=1.0 guard, finite result
    df_flat_mkt = _make_krx_price_df(idx, np.zeros(len(idx)), start_px=2500.0)
    res_flat_mkt = UnifiedPortfolioAllocator._compute_causal_krx_resid_momentum(
        ["005930"], {"KOSPI": df_flat_mkt, "005930": df_stk}, lookback=60
    )
    assert "005930" in res_flat_mkt and math.isfinite(res_flat_mkt["005930"])

    # Degenerate stock vol (vol <= 1e-8): constant stock price -> finite fallback, no Inf/NaN
    df_flat_stk = _make_krx_price_df(idx, np.zeros(len(idx)), start_px=50_000.0)
    res_flat_stk = UnifiedPortfolioAllocator._compute_causal_krx_resid_momentum(
        ["005930"], {"KOSPI": df_mkt, "005930": df_flat_stk}, lookback=60
    )
    assert "005930" in res_flat_stk and math.isfinite(res_flat_stk["005930"])

    # Fallback on 20..59 aligned bars -> matches mean-subtraction path (r_val - mkt_mean)
    idx_short = pd.bdate_range("2025-01-02", periods=35)
    df_mkt_s = _make_krx_price_df(idx_short, r_mkt[:35], start_px=2500.0)
    df_stk_s = _make_krx_price_df(idx_short, r_stk[:35], start_px=50_000.0)
    res_short = UnifiedPortfolioAllocator._compute_causal_krx_resid_momentum(
        ["005930"], {"KOSPI": df_mkt_s, "005930": df_stk_s}, lookback=60
    )
    exp_stk = float(df_stk_s["Close"].iloc[-1] / df_stk_s["Close"].iloc[0] - 1.0)
    exp_mkt = float(df_mkt_s["Close"].iloc[-1] / df_mkt_s["Close"].iloc[0] - 1.0)
    assert res_short["005930"] == pytest.approx(exp_stk - exp_mkt, abs=1e-9)

    # < 20 bars -> fails closed returning {}
    idx_tiny = pd.bdate_range("2025-01-02", periods=15)
    res_tiny = UnifiedPortfolioAllocator._compute_causal_krx_resid_momentum(
        ["005930"],
        {"KOSPI": _make_krx_price_df(idx_tiny, r_mkt[:15]), "005930": _make_krx_price_df(idx_tiny, r_stk[:15])},
        lookback=60,
    )
    assert res_tiny == {}


def test_track2_allocator_vol_scaled_max_cap_and_loss_harvest_wiring() -> None:
    df, prices = _make_mixed_alloc_universe()
    cfg_base = SimpleNamespace(
        enable_causal_ema_scores=True,
        enable_us_krx_split_scoring=True,
        enable_cost_aware_slsqp=True,
        enable_vol_scaled_slsqp_cap=True,
        slsqp_tax_rate=0.22,
        slsqp_hard_cap=0.10,
        slsqp_cost_scale=1.0,
        slsqp_risk_aversion=4.0,
        satellite_ema_alpha=0.50,
    )
    alloc = UnifiedPortfolioAllocator(target_volatility=0.35, max_single_weight=0.20, config=cfg_base)

    # With vol_scaled_max_cap=0.1111, max weight stays <= 0.1111 (so 0.45 * w <= 0.05)
    res_cap = alloc.allocate(
        df,
        prices_dict=prices,
        total_portfolio_value=100_000_000.0,
        regime="BULL_LOW_VOL",
        top_n=12,
        vol_scaled_max_cap=0.1111,
    )
    assert res_cap.attrs["slsqp_applied"] is True
    assert res_cap.attrs["vol_scaled_slsqp_cap_applied"] is True
    assert float(res_cap["weight"].max()) <= 0.1111 + 1e-6
    assert 0.45 * float(res_cap["weight"].max()) <= 0.05 + 1e-6

    # Invalid vol_scaled_max_cap rejected
    for bad_cap in (0.04, 1.05, float("nan"), True):
        with pytest.raises(ValueError):
            alloc.allocate(
                df,
                prices_dict=prices,
                total_portfolio_value=100_000_000.0,
                regime="BULL_LOW_VOL",
                top_n=12,
                vol_scaled_max_cap=bad_cap,
            )

    # loss_harvest_credit_scale=0.0 passes clipped >= 0 unrealized_gain_frac; > 0 passes signed [-1, 1]
    holdings = {
        "US00": {"shares": 100, "current_price": 70.0, "entry_price": 100.0, "unrealized_return": -0.30, "market_value": 10_000_000.0},
        "US01": {"shares": 100, "current_price": 100.0, "entry_price": 100.0, "unrealized_return": 0.00, "market_value": 10_000_000.0},
        "US02": {"shares": 100, "current_price": 135.0, "entry_price": 100.0, "unrealized_return": 0.35, "market_value": 10_000_000.0},
    }
    seen: list[dict] = []
    orig_opt = upa_mod.optimize_cost_aware_weights

    def _capture(*args, **kwargs):
        seen.append(
            {
                "unrealized_gain_frac": np.asarray(kwargs["unrealized_gain_frac"], dtype=np.float64).copy(),
                "loss_harvest_credit_scale": kwargs.get("loss_harvest_credit_scale", 0.0),
            }
        )
        return orig_opt(*args, **kwargs)

    with patch.object(upa_mod, "optimize_cost_aware_weights", side_effect=_capture):
        alloc.allocate(
            df,
            prices_dict=prices,
            total_portfolio_value=100_000_000.0,
            regime="BULL_LOW_VOL",
            current_holdings=holdings,
            top_n=12,
            loss_harvest_credit_scale=0.0,
        )
        alloc.allocate(
            df,
            prices_dict=prices,
            total_portfolio_value=100_000_000.0,
            regime="BULL_LOW_VOL",
            current_holdings=holdings,
            top_n=12,
            loss_harvest_credit_scale=0.75,
        )
    assert len(seen) == 2
    assert float(seen[0]["unrealized_gain_frac"].min()) >= 0.0
    assert float(seen[1]["unrealized_gain_frac"].min()) == pytest.approx(-0.30, abs=1e-9)
    assert float(seen[1]["loss_harvest_credit_scale"]) == pytest.approx(0.75, abs=1e-9)


# =============================================================================
# Track 4: Multi-sleeve F_LOC_SAT_FIRST_IRP7030 after-tax wrapper simulator
# =============================================================================


def test_track4_after_tax_location_backward_compatibility() -> None:
    rets = {"core": [0.09] * 10, "tsmom": [0.06] * 10, "sat": [0.18] * 10}
    w = {"core": 0.40, "tsmom": 0.15, "sat": 0.45}
    base = simulate_after_tax_portfolio(
        rets, w, initial_capital_krw=300_000_000.0, mode="WRAPPER_CONTROLLED", realization_ratio=0.35
    )
    explicit_empty = simulate_after_tax_portfolio(
        rets,
        w,
        initial_capital_krw=300_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.35,
        asset_location_rule="",
    )
    for k in ("ending_krw", "after_tax_cagr_pct", "total_tax_paid_krw", "extra_friction_krw", "gain_harvested_krw", "tlh_harvested_krw"):
        assert base[k] == explicit_empty[k]


def test_track4_after_tax_sat_first_irp7030_shelter_priority_and_saturation() -> None:
    # 300M KRW: high-return `sat` sheltered in IRP (<=70%) + ISA first beats naive uniform wrapper mix
    rets_300m = {"core": [0.08] * 15, "tsmom": [0.06] * 15, "sat": [0.22] * 15}
    w = {"core": 0.40, "tsmom": 0.15, "sat": 0.45}
    r_uniform = simulate_after_tax_portfolio(
        rets_300m,
        w,
        initial_capital_krw=300_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.35,
    )
    r_loc = simulate_after_tax_portfolio(
        rets_300m,
        w,
        initial_capital_krw=300_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.35,
        asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
        shelter_priority_sleeves=("sat",),
        irp_max_risky_share=IRP_MAX_RISKY_SHARE,
    )
    assert r_loc["asset_location_rule"] == "F_LOC_SAT_FIRST_IRP7030"
    assert float(r_loc["ending_krw"]) > float(r_uniform["ending_krw"])
    assert float(r_loc["after_tax_cagr_pct"]) > float(r_uniform["after_tax_cagr_pct"])
    assert float(r_loc["total_tax_paid_krw"]) < float(r_uniform["total_tax_paid_krw"])

    # 100M KRW tier: IRP + ISA saturate completely (`gen_val -> 0`) within ~5 years with no negative weights
    r_100m = simulate_after_tax_portfolio(
        {"core": [0.08, 0.04, 0.10] * 5, "tsmom": [0.05, 0.12, -0.04] * 5, "sat": [0.20, -0.10, 0.25] * 5},
        w,
        initial_capital_krw=100_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.35,
        enforce_contrib_caps=True,
        asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
    )
    assert float(r_100m["ending_krw"]) > 100_000_000.0
    assert math.isfinite(float(r_100m["after_tax_cagr_pct"]))
    assert float(r_100m["total_tax_paid_krw"]) >= 0.0
    assert float(r_100m["extra_friction_krw"]) >= 0.0


def test_track4_after_tax_irp7030_cap_drift_rebal_friction_and_tlh() -> None:
    # 1) Verify IRP risky share <= irp_max_risky_share (0.70) strictly:
    # All capital in IRP (`irp_initial_share=1.0`, `isa_initial_share=0.0`, `enforce_contrib_caps=False`),
    # target sat=0.90, core=0.10. Under irp_max_risky_share=0.70, sat inside IRP cannot exceed 70%
    # (so 30% stays in core, yielding strictly lower year-0 return than irp_max_risky_share=1.0 when sat > core).
    rets_1y = {"core": [0.00], "sat": [0.50]}
    r_cap70 = simulate_after_tax_portfolio(
        rets_1y,
        {"core": 0.10, "sat": 0.90},
        initial_capital_krw=100_000_000.0,
        mode="WRAPPER_CONTROLLED",
        isa_initial_share=0.0,
        irp_initial_share=1.0,
        enforce_contrib_caps=False,
        asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
        shelter_priority_sleeves=("sat",),
        irp_max_risky_share=0.70,
    )
    r_cap100 = simulate_after_tax_portfolio(
        rets_1y,
        {"core": 0.10, "sat": 0.90},
        initial_capital_krw=100_000_000.0,
        mode="WRAPPER_CONTROLLED",
        isa_initial_share=0.0,
        irp_initial_share=1.0,
        enforce_contrib_caps=False,
        asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
        shelter_priority_sleeves=("sat",),
        irp_max_risky_share=1.00,
    )
    # 70% * 0.50 = +35% -> 135M pre-exit-tax vs 90% * 0.50 = +45% -> 145M
    assert float(r_cap70["ending_krw"]) == pytest.approx(135_000_000.0 * (1.0 - 0.044), abs=10.0)
    assert float(r_cap70["ending_krw"]) < float(r_cap100["ending_krw"])

    # 2) annual_rebalance_weights=False: year-0 surge (+100% sat) pushes IRP sat weight above 0.70 ->
    # IRP drift cap trims sat back to <= 0.70 before year-1 -50% crash, protecting IRP vs uncapped drift.
    rets_drift = {"core": [0.00, 0.00], "sat": [1.00, -0.50]}
    r_drift_70 = simulate_after_tax_portfolio(
        rets_drift,
        {"core": 0.30, "sat": 0.70},
        initial_capital_krw=100_000_000.0,
        mode="WRAPPER_CONTROLLED",
        annual_rebalance_weights=False,
        rebal_cost_bps_rt=20.0,
        isa_initial_share=0.0,
        irp_initial_share=1.0,
        enforce_contrib_caps=False,
        asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
        shelter_priority_sleeves=("sat",),
        irp_max_risky_share=0.70,
    )
    r_drift_100 = simulate_after_tax_portfolio(
        rets_drift,
        {"core": 0.30, "sat": 0.70},
        initial_capital_krw=100_000_000.0,
        mode="WRAPPER_CONTROLLED",
        annual_rebalance_weights=False,
        rebal_cost_bps_rt=20.0,
        isa_initial_share=0.0,
        irp_initial_share=1.0,
        enforce_contrib_caps=False,
        asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
        shelter_priority_sleeves=("sat",),
        irp_max_risky_share=1.00,
    )
    # Without cap, year-1 sat crashes from 140M -> 70M (total 100M); with 70% cap, sat trimmed to 119M -> 59.5M + 51M core = 110.5M
    assert float(r_drift_70["ending_krw"]) > float(r_drift_100["ending_krw"]) + 5_000_000.0

    # 3) Per-account rebalance friction > 0 when annual_rebalance_weights=True and sleeves diverge,
    # plus same-year TLH executes inside GENERAL_OVERSEAS on multi-sleeve volatile years with gen_val > 0
    r_tlh = simulate_after_tax_portfolio(
        {"core": [0.40, 0.12], "tsmom": [-0.30, 0.10], "sat": [0.50, 0.15]},
        {"core": 0.40, "tsmom": 0.15, "sat": 0.45},
        initial_capital_krw=400_000_000.0,
        mode="WRAPPER_CONTROLLED",
        realization_ratio=0.65,
        annual_rebalance_weights=True,
        rebal_cost_bps_rt=20.0,
        enforce_contrib_caps=True,
        asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
    )
    assert float(r_tlh["extra_friction_krw"]) > 0.0
    assert float(r_tlh["tlh_harvested_krw"]) > 0.0
