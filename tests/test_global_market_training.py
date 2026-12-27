"""Regression tests for dynamic Top-20 global market training, loading, and workflow alignment."""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd
import yaml

from src.ai.prediction_model import OnDevicePredictionModel
from src.ai.vcp_ml_predictor import VCPSurgePredictor

ROOT = Path(__file__).resolve().parents[1]


def test_vcp_model_stem_parser_supports_underscored_global_markets():
    assert VCPSurgePredictor._parse_vcp_model_stem("vcp_surge_JAPAN_TSE_20d", "vcp_surge_") == ("JAPAN_TSE", 20)
    assert VCPSurgePredictor._parse_vcp_model_stem("lgb_vcp_surge_china_sse_5d", "lgb_vcp_surge_") == ("CHINA_SSE", 5)
    assert VCPSurgePredictor._parse_vcp_model_stem("cat_vcp_surge_SP500_60d", "cat_vcp_surge_") == ("SP500", 60)
    assert VCPSurgePredictor._parse_vcp_model_stem("vcp_surge_invalid", "vcp_surge_") is None


def test_prediction_model_compute_lead_lag_selects_global_market_leaders(tmp_path, caplog):
    model = OnDevicePredictionModel(model_dir=str(tmp_path))
    dates = pd.date_range("2025-01-01", periods=40, freq="B")
    rng = np.random.default_rng(42)
    rows = []
    for sym, mkt, cap in [("7203.T", "JAPAN_TSE", 300.0), ("6758.T", "JAPAN_TSE", 150.0), ("RELIANCE.NS", "INDIA_NSE", 250.0)]:
        rets = rng.normal(0.0, 0.015, size=len(dates))
        close = 100.0 * np.cumprod(1.0 + rets)
        for d, c, r in zip(dates, close, rets):
            rows.append({"date": d, "symbol": sym, "Close": c, "ret_1d": r, "market_cap": cap})
    df_train = pd.DataFrame(rows)
    sym_to_mkt = {"7203.T": "JAPAN_TSE", "6758.T": "JAPAN_TSE", "RELIANCE.NS": "INDIA_NSE"}
    with caplog.at_level("INFO"):
        model.compute_lead_lag(df_train, symbol_to_market=sym_to_mkt)
    assert "Selecting up to 20 leaders per market across 2 markets (['INDIA_NSE', 'JAPAN_TSE'])" in caplog.text
    assert "Selected 3 market-segmented leaders." in caplog.text


def test_run_pipeline_and_vcp_have_no_core5_training_gate():
    rp_src = (ROOT / "src" / "run_pipeline.py").read_text(encoding="utf-8")
    assert "train_intl_by_market" in rp_src
    assert "active_req_markets" in rp_src
    assert "if market not in MARKETS:" not in (ROOT / "src" / "ai" / "vcp_ml_predictor.py").read_text(encoding="utf-8")


def test_training_and_hpo_workflows_default_to_all_20_markets():
    for wf_name in ("training.yml", "weekly_hpo.yml"):
        wf_path = ROOT / ".github" / "workflows" / wf_name
        data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        # In PyYAML, 'on' parses as boolean True
        on_block = data.get(True) or data.get("on")
        tm = on_block["workflow_dispatch"]["inputs"]["target_market"]
        assert tm["default"] == "ALL", f"{wf_name} default should be ALL"
        assert "JAPAN_TSE" in tm["options"] and "VIETNAM_HOSE" in tm["options"]
        set_matrix_step = next(
            s for s in data["jobs"]["setup-matrix"]["steps"] if s.get("id") == "set-matrix"
        )
        assert set_matrix_step["with"]["default_target"] == "ALL"
