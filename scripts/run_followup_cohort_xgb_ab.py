"""
scripts/run_followup_cohort_xgb_ab.py — Isolated `SHADOW_ONLY` A/B Harness for:
  1. Satellite Staggered Cohort Tranching (`n_cohorts` in `{1, 2, 4}`) with asymmetric de-risk flush.
  2. `XGBRanker(rank:pairwise)` (float target) + `CatBoostRanker(YetiRank)` blend under
     `SLSQP_TAX22_HARD10` churn suppression (re-testing Exp 3A's `SR 1.20` model where P1 churn hurt).

Fails closed honestly with `BLOCKED_MISSING_LOCAL_CACHE` when gitignored `data/cache/` is absent.
Outputs: `benchmarks/followup_cohort_xgb_ab.json`
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.risk.barbell_drift_trim import blend_staggered_satellite_cohorts

CACHE_DIR = ROOT / "data" / "cache"
OOS_EXP1_PATH = CACHE_DIR / "nextgen_exp1_oos.parquet"
SP500_PANEL_PATH = CACHE_DIR / "historical_30yr" / "sp500_panel.parquet"
OUT_JSON = ROOT / "benchmarks" / "followup_cohort_xgb_ab.json"


def _make_tranched_slsqp_cls(base_cls: type) -> type:
    """Extend `AuditedSLSQPBacktester` with staggered Satellite cohort tranching."""

    class TranchedSLSQPBacktester(base_cls):  # type: ignore[valid-type, misc]
        def __init__(self, *args, sat_cohorts: int = 1, crisis_flush_ratio: float = 0.50, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            self.sat_cohorts = max(1, int(sat_cohorts))
            self.crisis_flush_ratio = float(crisis_flush_ratio)
            self._cohort_hist: List[Dict[str, float]] = []

        def allocate_portfolio(self, *args, **kwargs):
            tgt_w, exec_w, turnover, f_bps = super().allocate_portfolio(*args, **kwargs)
            if self.sat_cohorts <= 1:
                return tgt_w, exec_w, turnover, f_bps
            cur_w = kwargs.get("current_weights") or {}
            avg_w, self._cohort_hist = blend_staggered_satellite_cohorts(
                self._cohort_hist,
                exec_w,
                n_cohorts=self.sat_cohorts,
                crisis_derisk_flush_ratio=self.crisis_flush_ratio,
            )
            all_k = set(cur_w.keys()) | set(avg_w.keys())
            new_turn = 0.5 * sum(abs(avg_w.get(k, 0.0) - cur_w.get(k, 0.0)) for k in all_k)
            scale = (new_turn / turnover) if turnover > 1e-9 else 0.0
            return tgt_w, avg_w, new_turn, float(f_bps) * min(1.0, max(0.0, scale))

    return TranchedSLSQPBacktester


def run_ab(*, n_boot: int = 2000, out_json: Path = OUT_JSON) -> Dict[str, Any]:
    required = [OOS_EXP1_PATH, SP500_PANEL_PATH]
    missing = [str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p) for p in required if not p.exists()]
    if missing:
        payload: Dict[str, Any] = {
            "experiment": "FOLLOWUP_SATELLITE_COHORT_TRANCHING_AND_XGB_PAIRWISE_SLSQP_AB",
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "status": "BLOCKED_MISSING_LOCAL_CACHE",
            "promotion_status": "SHADOW_ONLY",
            "live_promotion": "BLOCKED",
            "missing_files": missing,
            "note": (
                "Run on host with gitignored data/cache/ populated to execute 1.5x cost-stress "
                "cohort (1/2/4) and XGBRanker(rank:pairwise) under SLSQP_TAX22_HARD10. Zero fabricated data."
            ),
        }
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[COHORT_XGB_AB] BLOCKED_MISSING_LOCAL_CACHE: {missing}")
        return payload

    t0 = time.monotonic()
    from scripts.run_longterm_return_opt_ab import (
        MARKETS_5,
        OOS_START,
        VOL_CAPS_35,
        _build_score_map,
        _paired_dsr,
        _run_sat_with_telemetry,
    )
    from scripts.run_return_ceiling_boost_1_2_3 import SAT_END, SAT_START_FULL, _load_shared_stock_panel
    from scripts.run_slsqp_tax22_loso_and_aftertax import AuditedSLSQPBacktester
    from src.risk.barbell_drift_trim import smooth_score_panel_ema

    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    oos = pd.read_parquet(OOS_EXP1_PATH)
    oos["date"] = pd.to_datetime(oos["date"])
    oos["z_base20_ema05_ssot"] = smooth_score_panel_ema(oos, "z_base20", alpha=0.50)
    dts_ema, mps_ema = _build_score_map(oos, "z_base20_ema05_ssot")

    has_xgb_col = "z_xgb20" in oos.columns
    if has_xgb_col:
        oos["z_cat_xgb_50_50"] = 0.50 * oos["z_base20"] + 0.50 * oos["z_xgb20"]
        oos["z_cat_xgb_ema05"] = smooth_score_panel_ema(oos, "z_cat_xgb_50_50", alpha=0.50)
        dts_cx, mps_cx = _build_score_map(oos, "z_cat_xgb_ema05")
    else:
        dts_cx, mps_cx = dts_ema, mps_ema

    bt_cls = _make_tranched_slsqp_cls(AuditedSLSQPBacktester)
    shared_cache: Dict[str, Any] = {}
    eng_cache: Dict[pd.Timestamp, Dict[str, float]] = {}

    variants: List[Tuple[str, Dict[str, Any]]] = [
        ("CAT_EMA05_HARD10_C1", dict(blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, sat_cohorts=1)),
        ("CAT_EMA05_HARD10_C2", dict(blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, sat_cohorts=2)),
        ("CAT_EMA05_HARD10_C4", dict(blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, sat_cohorts=4)),
    ]
    if has_xgb_col:
        variants.extend([
            ("CAT_XGB_EMA05_HARD10_C1", dict(blend_ml_dates=dts_cx, blend_ml_maps=mps_cx, sat_cohorts=1)),
            ("CAT_XGB_EMA05_HARD10_C2", dict(blend_ml_dates=dts_cx, blend_ml_maps=mps_cx, sat_cohorts=2)),
        ])

    results: Dict[str, Any] = {}
    r15_map: Dict[str, pd.Series] = {}
    for lbl, kw in variants:
        bt = bt_cls(
            pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
            initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
            top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
            regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
            force_rankpct=True, blend_ml_weight=0.35, krx_mode="none", krx_weight=0.0,
            slsqp_cost_scale=1.0, slsqp_tax_rate=0.22, cap_mode="strict_hard10",
            engine_score_cache=eng_cache, shared_cache=shared_cache,
            **kw,
        )
        bt._panel = panel
        r = _run_sat_with_telemetry(bt, start_date=OOS_START, end_date=SAT_END)
        r15_map[lbl] = r["_r15"]
        results[lbl] = {
            "cagr_1_5x_pct": r["metrics_15"]["cagr_pct"],
            "sharpe_1_5x": r["metrics_15"]["sharpe"],
            "mdd_pct": r["metrics_15"]["mdd_pct"],
            "turnover_ann": r["turnover_ann"],
            "total_friction_bps": r["total_friction_bps"],
        }

    base_r = r15_map["CAT_EMA05_HARD10_C1"]
    for lbl in results:
        if lbl != "CAT_EMA05_HARD10_C1":
            results[lbl]["dsr_1_5x_vs_c1"] = _paired_dsr(r15_map[lbl], base_r, n_boot=n_boot)

    payload = {
        "experiment": "FOLLOWUP_SATELLITE_COHORT_TRANCHING_AND_XGB_PAIRWISE_SLSQP_AB",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "COMPLETED",
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "xgb_col_present_in_oos": bool(has_xgb_col),
        "n_boot": int(n_boot),
        "results": results,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[COHORT_XGB_AB] COMPLETED in {payload['elapsed_sec']}s -> {out_json}", flush=True)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Satellite cohort tranching & XGB pairwise SLSQP A/B")
    parser.add_argument("--n-boot", type=int, default=2000)
    parser.add_argument("--out-json", default=str(OUT_JSON))
    args = parser.parse_args()
    run_ab(n_boot=args.n_boot, out_json=Path(args.out_json))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
