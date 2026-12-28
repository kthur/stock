"""Unit tests for causal CatBoostRanker(base20) daily shadow scorer."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.pipeline.nextgen_ranker_scorer import BASE20_FEATURES, score_latest_base20_catboost
from src.pipeline.nextgen_shadow_stage import TSMOM_PANEL_FILES, run_nextgen_shadow_snapshot


def _seed_stock_universe(univ_dir: Path, n_syms: int = 20, n_bars: int = 360) -> None:
    univ_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(42)
    idx = pd.bdate_range("2023-01-02", periods=n_bars)
    for i in range(n_syms):
        drift = 0.0008 if i < n_syms // 2 else -0.0002
        ret = drift + rng.normal(0.0, 0.015, size=n_bars)
        close = 100.0 * np.cumprod(1.0 + ret)
        df = pd.DataFrame({
            "open": close * (1.0 + rng.normal(0.0, 0.002, size=n_bars)),
            "high": close * (1.0 + np.abs(rng.normal(0.005, 0.004, size=n_bars))),
            "low": close * (1.0 - np.abs(rng.normal(0.005, 0.004, size=n_bars))),
            "close": close,
            "volume": rng.integers(100_000, 1_000_000, size=n_bars).astype(float),
        }, index=idx)
        df.to_parquet(univ_dir / f"SP500_SYM{i:02d}.parquet")


def test_scorer_fails_closed_when_insufficient_symbols(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    res = score_latest_base20_catboost(
        universe_dir=empty_dir,
        stock_prices_db=tmp_path / "none.db",
        macro_path=tmp_path / "no_macro.parquet",
        scores_path=tmp_path / "scores.parquet",
        model_path=tmp_path / "m.cbm",
        scaler_path=tmp_path / "s.joblib",
        meta_path=tmp_path / "meta.json",
    )
    assert res["status"] == "UNAVAILABLE"
    assert res["n_scored"] == 0
    assert not (tmp_path / "scores.parquet").exists()


def test_scorer_purges_forward_horizon_reuses_cache_and_feeds_shadow(tmp_path: Path) -> None:
    pytest.importorskip("catboost")
    univ_dir = tmp_path / "univ"
    _seed_stock_universe(univ_dir, n_syms=20, n_bars=420)
    sh_dir = tmp_path / "shadow"
    scores_p = sh_dir / "scores.parquet"
    model_p = sh_dir / "model.cbm"
    scaler_p = sh_dir / "scaler.joblib"
    meta_p = sh_dir / "meta.json"

    res1 = score_latest_base20_catboost(
        as_of_date="2024-06-28",
        universe_dir=univ_dir,
        macro_path=tmp_path / "no_macro.parquet",
        scores_path=scores_p,
        model_path=model_p,
        scaler_path=scaler_p,
        meta_path=meta_p,
        min_train_rows=100,
        iterations=20,
    )
    assert res1["status"] == "FRESH"
    assert res1["retrained"] is True
    assert res1["n_scored"] == 20
    assert pd.Timestamp(res1["max_train_fwd_end_date"]) < pd.Timestamp(res1["as_of_date"])
    assert len(BASE20_FEATURES) == 20
    assert scores_p.exists()

    # Second run within 30 days MUST reuse cached model (retrained=False)
    res2 = score_latest_base20_catboost(
        as_of_date="2024-07-10",
        max_model_age_days=30,
        universe_dir=univ_dir,
        macro_path=tmp_path / "no_macro.parquet",
        scores_path=scores_p,
        model_path=model_p,
        scaler_path=scaler_p,
        meta_path=meta_p,
        min_train_rows=100,
        iterations=20,
    )
    assert res2["status"] == "FRESH"
    assert res2["retrained"] is False
    assert res2["n_scored"] == 20

    # Shadow stage reads the fresh score parquet cleanly and reports FRESH
    h30 = tmp_path / "h30"
    h30.mkdir()
    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2023-01-02", periods=400)
    for fname in TSMOM_PANEL_FILES[:5]:
        px = 100.0 * np.cumprod(1.0 + 0.0005 + rng.normal(0.0, 0.01, size=400))
        pd.DataFrame({"Close": px}, index=idx).to_parquet(h30 / fname)

    snap = run_nextgen_shadow_snapshot(
        mode="DRY_RUN",
        as_of_date=res2["as_of_date"],
        db_path=tmp_path / "s.db",
        snapshot_path=tmp_path / "s.json",
        cache_30y_dir=h30,
        oos_cache_path=scores_p,
        krw_cd91_path=tmp_path / "no_cd91.parquet",
    )
    assert snap["books"][0]["ml_status"] == "FRESH"
    assert snap["books"][0]["ml_staleness_days"] == 0
    assert snap["books"][0]["sat_ema_count"] == 20
