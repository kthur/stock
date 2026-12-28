"""
scripts/run_slsqp_tax22_exposure_control.py — Exposure- & Volatility-Matched Control Audit.

Answers the final skeptical question on `SLSQP_TAX22_HARD10` (`22.58%/SR 1.18` vs `SAT_BASE 19.35%/SR 1.12`):
  Does the outperformance come from staying more invested / running higher volatility,
  or genuinely from lower-churn winner retention (`alpha` per unit of risk/exposure)?

Tests (`FULL_89`, `2006-01 ~ 2026-08`, `1.5x` cost stress, `2,000` block bootstrap):
  - Exact daily `gross_exposure`, `cash_weight`, `ann_vol_pct`, `turnover_ann`, `friction_bps`
  - **Vol-Matched**: scales `HARD10` (with causal `rf` cash) to match `SAT_BASE`'s exact `ann_vol_pct`
  - **Exposure-Matched**: scales `HARD10` to match `SAT_BASE`'s exact `avg_gross_exposure`
  - **Subperiod Vol/Exposure Decomposition**: `2006-2015` vs `2016-2026`
  - **CAGR per unit AvgGross** & **Sharpe / Excess-Return per unit Vol**

Outputs: benchmarks/slsqp_tax22_exposure_control.json
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.run_longterm_return_opt_ab import (
    MARKETS_5,
    OOS_START,
    VOL_CAPS_35,
    _build_score_map,
    _paired_dsr,
    _run_sat_with_telemetry,
)
from scripts.run_nextgen_exp6_combo_ablation import ControlledComboBacktester, OOS_EXP1_PATH
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    SAT_END,
    SAT_START_FULL,
    _load_shared_stock_panel,
    _series_metrics,
)
from scripts.run_slsqp_tax22_loso_and_aftertax import AuditedSLSQPBacktester
from src.risk.barbell_drift_trim import smooth_score_panel_ema

OUT_JSON = BENCH_DIR / "slsqp_tax22_exposure_control.json"


def _scale_with_rf(ret: pd.Series, rf_d: pd.Series, scale: float) -> pd.Series:
    rf_al = rf_d.reindex(ret.index).ffill().fillna(0.02 / 252.0)
    return (rf_al + float(scale) * (ret - rf_al)).clip(lower=-0.95)


def _sub_stats(ret: pd.Series, gross_s: pd.Series, start: str, end: str, rf_ann: float = 0.02) -> Dict[str, Any]:
    m = (ret.index >= start) & (ret.index <= end)
    r = ret.loc[m].dropna()
    g = gross_s.reindex(r.index).dropna()
    ny = len(r) / 252.0
    cagr = (float((1.0 + r).prod()) ** (1.0 / ny) - 1.0) * 100.0
    vol = float(r.std(ddof=1) * np.sqrt(252.0) * 100.0)
    ex = r - rf_ann / 252.0
    sr = float(ex.mean() / (float(r.std(ddof=1)) + 1e-12) * np.sqrt(252.0))
    return {
        "cagr_15x_pct": round(cagr, 2),
        "ann_vol_pct": round(vol, 2),
        "sharpe_15x": round(sr, 2),
        "avg_gross_pct": round(float(g.mean()) * 100.0, 2) if len(g) else None,
        "cagr_per_gross": round(cagr / max(0.01, float(g.mean())), 2) if len(g) else None,
    }


def main() -> int:
    t0 = time.monotonic()
    print("\n=== EXPOSURE & VOLATILITY CONTROL AUDIT: SAT_BASE vs SLSQP_TAX22_HARD10 ===", flush=True)
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    oos = pd.read_parquet(OOS_EXP1_PATH)
    oos["date"] = pd.to_datetime(oos["date"])
    oos["z_base20_ema05_ssot"] = smooth_score_panel_ema(oos, "z_base20", alpha=0.50)
    dts_ema, mps_ema = _build_score_map(oos, "z_base20_ema05_ssot")
    sc: Dict[str, Any] = {}
    ec: Dict[pd.Timestamp, Dict[str, float]] = {}

    kw = dict(
        pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
        initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
        top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
        regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
        force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35,
        krx_mode="none", krx_weight=0.0, engine_score_cache=ec, shared_cache=sc,
    )
    bt_b = ControlledComboBacktester(**kw)
    bt_b._panel = panel
    res_b = _run_sat_with_telemetry(bt_b, start_date=OOS_START, end_date=SAT_END)

    bt_h = AuditedSLSQPBacktester(**kw, slsqp_cost_scale=1.0, slsqp_tax_rate=0.22, cap_mode="strict_hard10")
    bt_h._panel = panel
    res_h = _run_sat_with_telemetry(bt_h, start_date=OOS_START, end_date=SAT_END)

    rb: pd.Series = res_b["_r15"]
    rh: pd.Series = res_h["_r15"]
    rf_d: pd.Series = res_b["_rf_used"]
    gb: pd.Series = 1.0 - res_b["_cash_w"].clip(0.0, 1.0)
    gh: pd.Series = 1.0 - res_h["_cash_w"].clip(0.0, 1.0)

    mb = _series_metrics(rb)
    mh = _series_metrics(rh)
    vol_scale = float(mb["ann_vol_pct"]) / max(0.01, float(mh["ann_vol_pct"]))
    exp_scale = float(gb.mean()) / max(0.01, float(gh.mean()))

    rh_vol_matched = _scale_with_rf(rh, rf_d, vol_scale)
    rh_exp_matched = _scale_with_rf(rh, rf_d, exp_scale)
    m_vm = _series_metrics(rh_vol_matched)
    m_em = _series_metrics(rh_exp_matched)

    dsr_raw = _paired_dsr(rh, rb)
    dsr_vm = _paired_dsr(rh_vol_matched, rb)
    dsr_em = _paired_dsr(rh_exp_matched, rb)

    summary = {
        "SAT_BASE": {
            "metrics_15x": mb,
            "avg_gross_pct": round(float(gb.mean()) * 100.0, 2),
            "avg_cash_pct": round(float(res_b["_cash_w"].mean()) * 100.0, 2),
            "cagr_per_avg_gross": round(float(mb["cagr_pct"]) / max(0.01, float(gb.mean())), 2),
            "turnover_ann": round(float(res_b["turnover_ann"]), 2),
            "friction_bps": round(float(res_b["total_friction_bps"]), 1),
            "sub_06_15": _sub_stats(rb, gb, "2006-01-01", "2015-12-31"),
            "sub_16_26": _sub_stats(rb, gb, "2016-01-01", "2026-08-31"),
        },
        "SLSQP_TAX22_HARD10_RAW": {
            "metrics_15x": mh,
            "avg_gross_pct": round(float(gh.mean()) * 100.0, 2),
            "avg_cash_pct": round(float(res_h["_cash_w"].mean()) * 100.0, 2),
            "cagr_per_avg_gross": round(float(mh["cagr_pct"]) / max(0.01, float(gh.mean())), 2),
            "turnover_ann": round(float(res_h["turnover_ann"]), 2),
            "friction_bps": round(float(res_h["total_friction_bps"]), 1),
            "sub_06_15": _sub_stats(rh, gh, "2006-01-01", "2015-12-31"),
            "sub_16_26": _sub_stats(rh, gh, "2016-01-01", "2026-08-31"),
            "dsr_vs_base": dsr_raw,
        },
        "SLSQP_TAX22_HARD10_VOL_MATCHED": {
            "scale_factor": round(vol_scale, 4),
            "metrics_15x": m_vm,
            "sub_06_15": _sub_stats(rh_vol_matched, gh * vol_scale, "2006-01-01", "2015-12-31"),
            "sub_16_26": _sub_stats(rh_vol_matched, gh * vol_scale, "2016-01-01", "2026-08-31"),
            "dsr_vs_base": dsr_vm,
        },
        "SLSQP_TAX22_HARD10_EXPOSURE_MATCHED": {
            "scale_factor": round(exp_scale, 4),
            "metrics_15x": m_em,
            "sub_06_15": _sub_stats(rh_exp_matched, gh * exp_scale, "2006-01-01", "2015-12-31"),
            "sub_16_26": _sub_stats(rh_exp_matched, gh * exp_scale, "2016-01-01", "2026-08-31"),
            "dsr_vs_base": dsr_em,
        },
    }

    for k, v in summary.items():
        m = v["metrics_15x"]
        ag = v.get("avg_gross_pct", round(float(gh.mean()) * 100.0 * v.get("scale_factor", 1.0), 2))
        pv = v.get("dsr_vs_base", {}).get("prob_diff_gt_0", float("nan"))
        print(
            f"  [{k:35s}] 1.5x {m['cagr_pct']:5.2f}% Vol {m['ann_vol_pct']:5.2f}% SR {m['sharpe']:.2f} MDD {m['mdd_pct']:6.2f}% "
            f"| AvgGross {ag:5.1f}% | 06-15:{v['sub_06_15']['cagr_15x_pct']:5.1f}%({v['sub_06_15']['sharpe_15x']:.2f}) "
            f"16-26:{v['sub_16_26']['cagr_15x_pct']:5.1f}%({v['sub_16_26']['sharpe_15x']:.2f}) | p>base={pv:.3f}",
            flush=True,
        )

    out = {
        "experiment": "SLSQP_TAX22_HARD10_EXPOSURE_AND_VOL_CONTROL",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "summary": summary,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
