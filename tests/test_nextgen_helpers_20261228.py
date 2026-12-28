"""Unit tests for validated Next-Gen opt-in helpers (Exp 1 EMA smoothing & Exp 4 TSMOM/CTA)."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from src.risk.barbell_drift_trim import apply_causal_ema_smoothing, smooth_score_panel_ema
from src.risk.tsmom_cta_sleeve import blend_core_and_cta_series, compute_tsmom_sleeve_weights


def test_apply_causal_ema_smoothing_exact_and_edge_cases() -> None:
    prev = {"AAPL": 0.40, "MSFT": 0.80, "OLD": 0.50}
    cur = {"AAPL": 0.60, "MSFT": 0.20, "NEW": 0.70, "BAD": float("nan")}
    res = apply_causal_ema_smoothing(cur, prev, alpha=0.50)
    assert math.isclose(res["AAPL"], 0.50, abs_tol=1e-12)
    assert math.isclose(res["MSFT"], 0.50, abs_tol=1e-12)
    # New symbol initializes at current score; dropped/non-finite omitted.
    assert math.isclose(res["NEW"], 0.70, abs_tol=1e-12)
    assert "OLD" not in res
    assert "BAD" not in res

    # alpha = 1.0 returns exact current finite scores
    ident = apply_causal_ema_smoothing({"A": 0.3, "B": 0.9}, prev_ema_scores={"A": 0.99}, alpha=1.0)
    assert ident == {"A": 0.3, "B": 0.9}

    with pytest.raises(ValueError):
        apply_causal_ema_smoothing({"A": 0.5}, alpha=0.0)
    with pytest.raises(ValueError):
        apply_causal_ema_smoothing({"A": 0.5}, alpha=1.2)


def test_smooth_score_panel_ema_is_strictly_causal() -> None:
    df = pd.DataFrame({
        "date": pd.to_datetime(["2024-01-01", "2024-01-08", "2024-01-15", "2024-01-01", "2024-01-08"]),
        "symbol": ["A", "A", "A", "B", "B"],
        "score": [0.2, 0.6, 0.4, 0.8, 0.2],
    })
    s_orig = smooth_score_panel_ema(df, "score", alpha=0.50)
    assert math.isclose(s_orig.iloc[0], 0.2, abs_tol=1e-12)
    assert math.isclose(s_orig.iloc[1], 0.4, abs_tol=1e-12)
    assert math.isclose(s_orig.iloc[2], 0.4, abs_tol=1e-12)
    assert math.isclose(s_orig.iloc[3], 0.8, abs_tol=1e-12)
    assert math.isclose(s_orig.iloc[4], 0.5, abs_tol=1e-12)

    # Perturbing future observation must not alter earlier rows
    df_pert = df.copy()
    df_pert.loc[2, "score"] = 999.0
    s_pert = smooth_score_panel_ema(df_pert, "score", alpha=0.50)
    assert math.isclose(s_pert.iloc[0], s_orig.iloc[0], abs_tol=1e-12)
    assert math.isclose(s_pert.iloc[1], s_orig.iloc[1], abs_tol=1e-12)


def _make_synthetic_close_panel(n_bars: int = 340) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2020-01-01", periods=n_bars)
    data = {}
    # 3 uptrends, 2 downtrends, 1 late-listing asset with leading NaNs
    drifts = [0.0012, 0.0010, 0.0008, -0.0012, -0.0010, 0.0015]
    for i, drift in enumerate(drifts):
        r = drift + rng.normal(0.0, 0.008, size=n_bars)
        px = 100.0 * np.cumprod(1.0 + r)
        if i == 5:
            px[:300] = np.nan
        data[f"ASSET_{i}"] = px
    return pd.DataFrame(data, index=idx)


def test_compute_tsmom_sleeve_weights_causality_and_constraints() -> None:
    px = _make_synthetic_close_panel()
    w_lf = compute_tsmom_sleeve_weights(px, allow_short=False, max_gross_leverage=1.80)
    w_ls = compute_tsmom_sleeve_weights(px, allow_short=True, max_gross_leverage=1.80)

    # Default Long/Flat never shorts
    assert float(w_lf.to_numpy().min()) >= -1e-12
    # Long/Short does take negative positions on downtrending assets
    assert float(w_ls.to_numpy().min()) < -0.01
    # Gross leverage cap respected everywhere
    assert float(w_lf.abs().sum(axis=1).max()) <= 1.80 + 1e-12
    assert float(w_ls.abs().sum(axis=1).max()) <= 1.80 + 1e-12
    # Late-listing asset stays strictly zero before lookback fills
    assert float(w_ls["ASSET_5"].iloc[:310].abs().max()) == 0.0
    # Warm-up bars stay zero
    assert float(w_ls.iloc[:253].abs().to_numpy().max()) == 0.0

    # Strict T-1 causality: corrupting close price on bar 320 must not change weights on bar 320
    px_pert = px.copy()
    px_pert.iloc[320, 0] = px_pert.iloc[320, 0] * 50.0
    w_ls_pert = compute_tsmom_sleeve_weights(px_pert, allow_short=True, max_gross_leverage=1.80)
    np.testing.assert_allclose(w_ls_pert.iloc[:321].to_numpy(), w_ls.iloc[:321].to_numpy(), atol=0.0, rtol=0.0)


def test_blend_core_and_cta_series_conservation_and_cost() -> None:
    idx = pd.bdate_range("2022-01-03", periods=150)
    core = pd.Series(0.001, index=idx)
    cta = pd.Series(-0.0005, index=idx)

    # Pure Core parity
    res_core = blend_core_and_cta_series(core, cta, w_core=1.0, w_cta=0.0, rebal_freq_days=63)
    np.testing.assert_allclose(res_core["ret"].to_numpy(), core.to_numpy(), atol=0.0, rtol=0.0)

    # Blended weights always sum to 1.0 and rebalancing charges positive cost
    res_zero_cost = blend_core_and_cta_series(core, cta, w_core=0.80, w_cta=0.20, rebal_freq_days=63, rebal_cost_bps_rt=0.0)
    res_with_cost = blend_core_and_cta_series(core, cta, w_core=0.80, w_cta=0.20, rebal_freq_days=63, rebal_cost_bps_rt=15.0)
    np.testing.assert_allclose((res_with_cost["w_core"] + res_with_cost["w_cta"]).to_numpy(), 1.0, atol=1e-12)
    assert float(res_with_cost["ret"].iloc[63]) < float(res_zero_cost["ret"].iloc[63])
    assert float(res_with_cost["ret"].iloc[126]) < float(res_zero_cost["ret"].iloc[126])
