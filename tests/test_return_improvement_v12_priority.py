"""Tests for V12 next-priority hardening:
  1. market_data_loader.fetch_market_indicators captures real UTC `usdkrw_received_at`
     ONLY on actual live network fetches and leaves cached rows unset (never fabricates `now()`).
  2. Local data audit verifies 008400 outlier & exclusion from STRICT_76, and distinguishes SP500_WMT from WM.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pandas as pd

from scripts.research_return_improvement.v12_priority_runner import (
    _exact_symbol_matches,
    run_local_data_audit,
)
from src.pipeline import market_data_loader as mdl


def test_usdkrw_received_at_live_vs_cache_honesty() -> None:
    idx = pd.to_datetime(["2026-12-23", "2026-12-24"])
    fx_df = pd.DataFrame({"Open": [1350.0, 1355.0], "High": [1352.0, 1358.0], "Low": [1348.0, 1351.0], "Close": [1350.0, 1355.0], "Volume": [0, 0]}, index=idx)

    # Case A: Cache-only (freshness_days=-1, no network fetch) -> usdkrw_received_at MUST NOT be populated!
    class _CacheDB:
        def get_prices(self, ticker: str, start_date: str | None = None) -> pd.DataFrame:
            return fx_df.copy() if ticker == "USDKRW=X" else pd.DataFrame()

        def needs_update(self, *_a, **_kw) -> bool:
            return False

        def update_prices(self, *_a, **_kw) -> None:
            pass

    def _boom(*_a, **_kw):
        raise RuntimeError("offline")

    with (
        patch.dict(mdl._INDICATOR_TICKERS, {"USDKRW=X": "usdkrw_change"}, clear=True),
        patch.dict(mdl._ECOS_ONLY_TICKERS, {}, clear=True),
        patch.object(mdl, "_download_indicator_network", side_effect=_boom),
    ):
        df_cached = mdl.fetch_indicator_history("2026-12-01", price_db=_CacheDB(), freshness_days=-1)
    assert "usdkrw_raw" in df_cached.columns
    assert ("usdkrw_received_at" not in df_cached.columns) or df_cached["usdkrw_received_at"].isna().all()

    # Case B: Actual live network fetch -> usdkrw_received_at MUST carry real UTC ISO timestamp!
    def _live(ticker: str, *_a, **_kw) -> pd.DataFrame:
        return fx_df.copy() if ticker == "USDKRW=X" else pd.DataFrame()

    with (
        patch.dict(mdl._INDICATOR_TICKERS, {"USDKRW=X": "usdkrw_change"}, clear=True),
        patch.dict(mdl._ECOS_ONLY_TICKERS, {}, clear=True),
        patch.object(mdl, "_download_indicator_network", side_effect=_live),
    ):
        df_live = mdl.fetch_indicator_history("2026-12-01", price_db=None, freshness_days=0)
    assert "usdkrw_received_at" in df_live.columns
    vals = df_live["usdkrw_received_at"].dropna().tolist()
    assert len(vals) == 2 and all(isinstance(v, str) and v.endswith("Z") for v in vals)


def test_local_data_audit_wm_vs_wmt_and_008400_quarantine(tmp_path: Path) -> None:
    hits = _exact_symbol_matches(["SP500_WMT.parquet", "SP500_LEH.parquet"], ("WM", "LEH"))
    assert hits["WM"] == []
    assert hits["LEH"] == ["SP500_LEH.parquet"]

    rep = run_local_data_audit(tmp_path / "audit", strict_76_symbols={"005930", "AAPL"})
    assert rep["anomaly_008400"]["in_strict_76"] is False
    if rep["anomaly_008400"]["exists"]:
        assert rep["anomaly_008400"]["has_extreme_outlier_gt_1m"] is True
    assert rep["etf_8_present_count"] == 0
    assert rep["spot_fx_5_present_count"] == 0
    assert rep["eval_delisted_11_present_count"] == 0
