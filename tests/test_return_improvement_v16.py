"""Regression & integrity tests for V16 data recovery, real-instrument mapping, and R3 re-entry hooks."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from scripts.research_return_improvement.instrument_map import INDEX_TO_DOCUMENTED_ETF_PROXY
from scripts.research_return_improvement.unified_ledger import run_unified_experiment

ROOT = Path(__file__).resolve().parents[1]
REC_DATA = ROOT / "scratch" / "return_improvement_v16" / "recovered_data"
REC_SEC = ROOT / "scratch" / "return_improvement_v16" / "recovered_sec_pit"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def test_unified_ledger_exposes_default_none_reentry_policy() -> None:
    import inspect

    sig = inspect.signature(run_unified_experiment)
    assert "reentry_policy" in sig.parameters
    assert sig.parameters["reentry_policy"].default == "NONE"


def test_recovered_etf_and_fx_manifest_integrity() -> None:
    mf_path = REC_DATA / "market_data_recovery_manifest.json"
    if not mf_path.is_file():
        pytest.skip("Local V16 recovered market data manifest not present")
    mf = json.loads(mf_path.read_text(encoding="utf-8"))
    unique_expected = set(INDEX_TO_DOCUMENTED_ETF_PROXY.values())
    assert mf["etf_ok"] == len(unique_expected) == 17
    ok_etfs = [r for r in mf["etf_rows"] if r.get("status") == "OK"]
    assert {r["ticker"] for r in ok_etfs} == unique_expected
    for row in ok_etfs:
        p = ROOT / row["path"]
        assert p.is_file()
        assert _sha256(p) == row["sha256"]
        df = pd.read_parquet(p)
        assert not df.empty and (df["close"] > 0).all()

    fx_ok = {r["ticker"]: r for r in mf["fx_rows"] if r.get("status") == "OK"}
    for req_fx in ("TWDKRW=X", "SGDKRW=X", "CADKRW=X", "CNY=X", "BRL=X", "KRW=X", "JPYKRW=X"):
        assert req_fx in fx_ok
        p = ROOT / fx_ok[req_fx]["path"]
        assert _sha256(p) == fx_ok[req_fx]["sha256"]


def test_recovered_sec_us54_pit_strict_causality_and_predecessors() -> None:
    sum_path = REC_SEC / "sec_recovery_summary.json"
    ann_path = REC_SEC / "sec_us54_annual_pit.parquet"
    if not (sum_path.is_file() and ann_path.is_file()):
        pytest.skip("Local V16 SEC PIT recovery artifacts not present")
    sm = json.loads(sum_path.read_text(encoding="utf-8"))
    assert sm["us_target_count"] == 54
    assert sm["us_ok_count"] == 54
    assert sm["us_with_pre2021_facts"] == 54
    assert sm["prev_absent_us_recovered"] == 12
    assert _sha256(ann_path) == sm["artifacts_sha256"]["sec_us54_annual_pit.parquet"]

    df = pd.read_parquet(ann_path)
    assert len(df["symbol"].unique()) == 54
    assert (pd.to_datetime(df["date_available"]) > pd.to_datetime(df["filed_date"])).all()
    assert (pd.to_datetime(df["filed_date"]) >= pd.to_datetime(df["period_end"])).all()
    # Verify predecessor CIK merge gave full pre-2021 annual PIT rows to all 4 reorganized companies
    for sym in ("XOM", "DIS", "GOOGL", "AVGO"):
        sub = df[df["symbol"] == sym]
        assert (sub["date_available"] < "2021-01-01").any(), f"Missing pre-2021 SEC PIT for {sym}"


def test_w6_2026_06_17_real_instrument_conversion() -> None:
    candidates = sorted((ROOT / "scratch" / "return_improvement_v16").glob("w6_real_instrument_*/fixed_2026_06_17_real_vs_legacy.csv"))
    if not candidates:
        pytest.skip("Local V16 W6 real-instrument CSV not present")
    df = pd.read_csv(candidates[-1])
    assert len(df) == 8
    idx_rows = df[df["signal_asset_id"].isin(["TAIWAN_TWSE", "CHINA_SZSE", "CANADA_TSX", "NASDAQ", "JAPAN_TSE", "BRAZIL_B3"])]
    assert (idx_rows["stage"] == "OK").all()
    assert (idx_rows["floored_qty"] >= 1).all()
    stk_rows = df[df["signal_asset_id"].isin(["AVGO", "032830"])]
    assert (stk_rows["stage"] == "LOT_FLOOR_DELTA").all()
    assert (stk_rows["floored_qty"] == 0).all()
