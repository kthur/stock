"""Unit tests for isolated parallel Next-Gen SHADOW_ONLY logger."""

from __future__ import annotations

import math
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.pipeline.nextgen_shadow_stage import (
    TSMOM_PANEL_FILES,
    run_nextgen_shadow_snapshot,
)


def _seed_synthetic_30y_cache(cache_dir: Path, n_bars: int = 320) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(11)
    idx = pd.bdate_range("2024-01-02", periods=n_bars)
    for i, fname in enumerate(TSMOM_PANEL_FILES[:6]):
        drift = 0.0012 if i < 4 else -0.0012
        px = 100.0 * np.cumprod(1.0 + drift + rng.normal(0.0, 0.008, size=n_bars))
        pd.DataFrame({"Close": px}, index=idx).to_parquet(cache_dir / fname)


def _seed_cd91(path: Path) -> None:
    pd.DataFrame({
        "observation_date": pd.to_datetime(["2025-01-01", "2025-02-01"]),
        "date_available": pd.to_datetime(["2025-02-15", "2025-03-15"]),
        "krw_cd91": [3.50, 3.25],  # percent units matching FRED IR3TIB01KRM156N
    }).to_parquet(path, index=False)


def test_nextgen_shadow_blocks_non_shadow_modes(tmp_path: Path) -> None:
    with pytest.raises(PermissionError):
        run_nextgen_shadow_snapshot(mode="LIVE", db_path=tmp_path / "x.db", snapshot_path=tmp_path / "x.json")
    with pytest.raises(PermissionError):
        run_nextgen_shadow_snapshot(mode="PAPER", db_path=tmp_path / "x.db", snapshot_path=tmp_path / "x.json")


def test_nextgen_shadow_idempotency_ema_drift_and_cd91_units(tmp_path: Path) -> None:
    cache_dir = tmp_path / "h30"
    _seed_synthetic_30y_cache(cache_dir)
    cd91_path = tmp_path / "cd91.parquet"
    _seed_cd91(cd91_path)
    db_path = tmp_path / "nextgen_shadow.db"
    snap_path = tmp_path / "latest.json"

    # Day 1 run
    s1 = run_nextgen_shadow_snapshot(
        mode="SHADOW_ONLY",
        as_of_date="2025-03-10",
        db_path=db_path,
        snapshot_path=snap_path,
        cache_30y_dir=cache_dir,
        oos_cache_path=tmp_path / "missing_oos.parquet",
        krw_cd91_path=cd91_path,
        ml_scores_override={"AAPL": 0.80, "MSFT": 0.20},
        ml_source_date_override="2025-03-10",
        prev_sat_weights={"AAPL": 0.135, "MSFT": 0.095},
    )
    assert s1["live_orders_submitted"] == 0
    assert s1["live_promotion"] == "BLOCKED"
    # FRED 3.50% (date_available 2025-02-15 <= 2025-03-10) -> decimal 0.035
    assert math.isclose(s1["krw_cd91_decimal"], 0.035, abs_tol=1e-6)
    tri_d1 = s1["books"][0]
    bb_d1 = s1["books"][1]
    assert tri_d1["ml_status"] == "FRESH"
    assert tri_d1["observed_shadow_days"] == 1
    # LF_TSMOM never shorts and respects 1.80x gross cap
    assert all(v >= 0.0 for v in tri_d1["tsmom_weights"].values())
    assert tri_d1["tsmom_gross_weight"] <= 1.80 + 1e-6
    assert bb_d1["tsmom_gross_weight"] == 0.0
    # DAILY_1_20X_TO_1_00X drift trim fires strictly on AAPL (0.135 > 0.12 -> sell 0.035)
    assert math.isclose(tri_d1["drift_trim_orders"]["AAPL"], 0.035, abs_tol=1e-6)
    assert "MSFT" not in tri_d1["drift_trim_orders"]

    # Same-day re-run must stay idempotent (still 1 distinct day)
    s1_dup = run_nextgen_shadow_snapshot(
        mode="SHADOW_ONLY",
        as_of_date="2025-03-10",
        db_path=db_path,
        snapshot_path=snap_path,
        cache_30y_dir=cache_dir,
        oos_cache_path=tmp_path / "missing_oos.parquet",
        krw_cd91_path=cd91_path,
        ml_scores_override={"AAPL": 0.80, "MSFT": 0.20},
        ml_source_date_override="2025-03-10",
    )
    assert s1_dup["books"][0]["observed_shadow_days"] == 1

    # Day 2 run advances causal EMA: 0.5 * 0.40 + 0.5 * 0.80 = 0.60, and uses 3.25% CD91
    s2 = run_nextgen_shadow_snapshot(
        mode="SHADOW_ONLY",
        as_of_date="2025-03-20",
        db_path=db_path,
        snapshot_path=snap_path,
        cache_30y_dir=cache_dir,
        oos_cache_path=tmp_path / "missing_oos.parquet",
        krw_cd91_path=cd91_path,
        ml_scores_override={"AAPL": 0.40, "MSFT": 0.60},
        ml_source_date_override="2025-03-20",
    )
    assert math.isclose(s2["krw_cd91_decimal"], 0.0325, abs_tol=1e-6)
    assert s2["books"][0]["observed_shadow_days"] == 2
    conn = sqlite3.connect(str(db_path))
    try:
        ema_aapl = conn.execute(
            "SELECT ema_score FROM shadow_nextgen_ema_state WHERE book_id=? AND as_of_date=? AND symbol=?",
            ("tri_50_15_35_ema05_shadow", "2025-03-20", "AAPL"),
        ).fetchone()[0]
        assert math.isclose(float(ema_aapl), 0.60, abs_tol=1e-12)
    finally:
        conn.close()


def test_nextgen_shadow_flags_stale_ml_honestly(tmp_path: Path) -> None:
    cache_dir = tmp_path / "h30"
    _seed_synthetic_30y_cache(cache_dir)
    oos_path = tmp_path / "stale_oos.parquet"
    pd.DataFrame({
        "date": pd.to_datetime(["2024-12-01", "2024-12-01"]),
        "symbol": ["AAPL", "MSFT"],
        "z_base20": [1.0, -1.0],
    }).to_parquet(oos_path, index=False)

    snap = run_nextgen_shadow_snapshot(
        mode="DRY_RUN",
        as_of_date="2025-03-20",
        db_path=tmp_path / "s.db",
        snapshot_path=tmp_path / "s.json",
        cache_30y_dir=cache_dir,
        oos_cache_path=oos_path,
        krw_cd91_path=tmp_path / "none.parquet",
    )
    assert snap["books"][0]["ml_status"] == "STALE_FALLBACK_REQUIRED"
    assert snap["books"][0]["ml_staleness_days"] > 14
    assert snap["books"][0]["blended_preview_count"] == 0

    # Future ML override (> as_of_date) must be ignored strictly (no lookahead)
    snap_fut = run_nextgen_shadow_snapshot(
        mode="DRY_RUN",
        as_of_date="2025-03-20",
        db_path=tmp_path / "s2.db",
        snapshot_path=tmp_path / "s2.json",
        cache_30y_dir=cache_dir,
        oos_cache_path=oos_path,
        krw_cd91_path=tmp_path / "none.parquet",
        ml_scores_override={"AAPL": 99.0},
        ml_source_date_override="2025-03-25",
    )
    assert snap_fut["books"][0]["ml_source_date"] == "2024-12-01"
    assert snap_fut["books"][0]["ml_status"] == "STALE_FALLBACK_REQUIRED"
