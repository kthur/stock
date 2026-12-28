"""
scripts/run_safe_a_pure_fx_hedge_ab.py — Safe Item A: Pure FX Hedge Ablation (NO Double Hedging).

Isolates `KRW_TR_DYNLEV`'s internal `enable_dynamic_fx_hedge` from our Layer-6
`compute_causal_fx_hedge_budget` (Carry + 5Y trailing USD/KRW z-score + VIX crisis release)
using **ACTUAL causal daily USD exposure** (`shift(1)`):
  1. `PURE_UNHEDGED`             (`enable_dynamic_fx_hedge=False`, NO overlay)
  2. `INTERNAL_ENGINE_HEDGE`     (`enable_dynamic_fx_hedge=True`, existing repo default)
  3. `PURE_PLUS_STATIC_50PCT`    (`enable_dynamic_fx_hedge=False` + static 50% overlay on actual USD)
  4. `PURE_PLUS_CARRY_PPP_VIX`   (`enable_dynamic_fx_hedge=False` + causal Carry+5Y-Z+VIX on actual USD)

Also runs the exact same clean 4-way test on `KRW_1_45X` (`1.5x` cost stress, `2,000` block bootstrap).
Outputs: benchmarks/safe_a_pure_fx_hedge_ab.json
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.evaluate_phase3_promotion_gates import _block_bootstrap_sharpe_diff_ci
from scripts.run_item1_dynamic_fx_real_exposure_ab import (
    _apply_dynamic_exposure_hedge,
    _extract_actual_usd_exposure_series,
)
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    _build_core_backtester,
    _load_verified_core_configs,
    _series_metrics,
)
from src.risk.carry_and_factor_sleeve import compute_causal_fx_hedge_budget

CACHE_30Y = REPO_ROOT / "data" / "cache" / "historical_30yr"
OUT_JSON = BENCH_DIR / "safe_a_pure_fx_hedge_ab.json"
SUB_WINS = {
    "krw_strong_03_07": ("2003-01-01", "2007-10-31"),
    "krw_strong_09_12": ("2009-03-01", "2012-12-31"),
    "krw_strong_17": ("2017-01-01", "2017-12-31"),
    "crisis_2008": ("2008-01-01", "2008-12-31"),
    "crisis_2022": ("2022-01-01", "2022-12-31"),
}


def _eval_suite(name: str, cfg: Dict[str, Any], mac: pd.DataFrame, kr_pct_raw: pd.Series, *, extra_kw: Dict[str, Any]) -> Dict[str, Any]:
    bt_off = _build_core_backtester(cfg, enable_dynamic_fx_hedge=False, total_friction_multiplier=1.5, **extra_kw)
    res_off = bt_off.run_simulation()
    bt_on = _build_core_backtester(cfg, enable_dynamic_fx_hedge=True, total_friction_multiplier=1.5, **extra_kw)
    res_on = bt_on.run_simulation()

    r_off = pd.Series(res_off.daily_returns).sort_index()
    r_off.index = pd.to_datetime(r_off.index)
    r_on = pd.Series(res_on.daily_returns).sort_index()
    r_on.index = pd.to_datetime(r_on.index)

    max_h_off = max((float(r.get("fx_hedge_ratio", 0.0) or 0.0) for r in res_off.rebalance_records), default=0.0)
    max_h_on = max((float(r.get("fx_hedge_ratio", 0.0) or 0.0) for r in res_on.rebalance_records), default=0.0)
    mean_h_on = float(np.mean([float(r.get("fx_hedge_ratio", 0.0) or 0.0) for r in res_on.rebalance_records])) if res_on.rebalance_records else 0.0

    kr_pct = kr_pct_raw.reindex(r_off.index, method="ffill")
    kr_rf_d = (kr_pct.fillna(3.0) / 100.0).clip(0.0, 0.30).shift(1).fillna(0.03) / 252.0
    act_usd = _extract_actual_usd_exposure_series(r_off.index, res_off.rebalance_records)
    h_dyn = compute_causal_fx_hedge_budget(mac["usdkrw"], mac["us3m"], kr_pct, mac["vix"])

    r_stat50 = _apply_dynamic_exposure_hedge(r_off, mac["usdkrw"], mac["us3m"], kr_pct, pd.Series(0.50, index=r_off.index), act_usd)
    r_dyn = _apply_dynamic_exposure_hedge(r_off, mac["usdkrw"], mac["us3m"], kr_pct, h_dyn, act_usd)

    print(
        f"\n  [{name}] max_internal_h(OFF)={max_h_off:.4f} | max/mean_internal_h(ON)={max_h_on:.4f}/{mean_h_on:.4f} "
        f"| mean_actual_usd={act_usd.mean():.4f} | mean_dyn_h={h_dyn.mean():.4f}",
        flush=True,
    )
    rows: List[Dict[str, Any]] = []
    for lbl, ser in (
        ("PURE_UNHEDGED", r_off),
        ("INTERNAL_ENGINE_HEDGE", r_on),
        ("PURE_PLUS_STATIC_50PCT", r_stat50),
        ("PURE_PLUS_CARRY_PPP_VIX", r_dyn),
    ):
        cm = ser.index.intersection(r_off.index).intersection(r_on.index)
        m = _series_metrics(ser.loc[cm])
        sp = {wk: round(float(((1.0 + ser.loc[(ser.index >= s) & (ser.index <= e)]).prod() - 1.0) * 100.0), 2) for wk, (s, e) in SUB_WINS.items()}
        rfd = kr_rf_d.reindex(cm).fillna(0.03 / 252.0).to_numpy(dtype=np.float64)
        dsr_off = _block_bootstrap_sharpe_diff_ci(ser.loc[cm].to_numpy(dtype=np.float64), r_off.loc[cm].to_numpy(dtype=np.float64), rf_daily=rfd, n_boot=2000, block_len=21, seed=42) if lbl != "PURE_UNHEDGED" else None
        dsr_on = _block_bootstrap_sharpe_diff_ci(ser.loc[cm].to_numpy(dtype=np.float64), r_on.loc[cm].to_numpy(dtype=np.float64), rf_daily=rfd, n_boot=2000, block_len=21, seed=42) if lbl != "INTERNAL_ENGINE_HEDGE" else None
        rows.append({
            "mode": lbl,
            "metrics_15x": m,
            "subperiods_cum_pct": sp,
            "dsr_vs_pure_unhedged": dsr_off,
            "dsr_vs_internal_hedge": dsr_on,
        })
        p_off = dsr_off["prob_diff_gt_0"] if dsr_off else float("nan")
        p_on = dsr_on["prob_diff_gt_0"] if dsr_on else float("nan")
        print(
            f"    {lbl:24s} | {m['cagr_pct']:5.2f}% Vol {m['ann_vol_pct']:5.2f}% SR {m['sharpe']:.2f} MDD {m['mdd_pct']:6.2f}% "
            f"| 03-07:{sp['krw_strong_03_07']:+6.1f}% 09-12:{sp['krw_strong_09_12']:+6.1f}% 17:{sp['krw_strong_17']:+5.1f}% 08:{sp['crisis_2008']:+5.1f}% 22:{sp['crisis_2022']:+5.1f}% "
            f"| p>unh={p_off:.3f} p>int={p_on:.3f}",
            flush=True,
        )
    return {
        "suite": name,
        "max_internal_fx_hedge_when_off": round(max_h_off, 6),
        "max_internal_fx_hedge_when_on": round(max_h_on, 6),
        "mean_internal_fx_hedge_when_on": round(mean_h_on, 6),
        "mean_actual_usd_exposure": round(float(act_usd.mean()), 4),
        "mean_causal_dyn_hedge_ratio": round(float(h_dyn.mean()), 4),
        "results": rows,
    }


def main() -> int:
    t0 = time.monotonic()
    print("\n=== SAFE ITEM A: Pure FX Hedge Ablation (Zero Double-Hedging) ===", flush=True)
    cfgs = _load_verified_core_configs()
    mac = pd.read_parquet(CACHE_30Y / "macro_extended_series.parquet").sort_index()
    mac.index = pd.to_datetime(mac.index)
    kdf = pd.read_parquet(CACHE_30Y / "krw_cd91_fred.parquet")
    kdf["date_available"] = pd.to_datetime(kdf["date_available"])
    kr_pct_raw = pd.to_numeric(kdf.sort_values("date_available").set_index("date_available")["krw_cd91"], errors="coerce")

    suites = [
        _eval_suite("KRW_TR_DYNLEV_DYNFIN200", cfgs["KRW_TR_DYNLEV"], mac, kr_pct_raw, extra_kw=dict(dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0)),
        _eval_suite("KRW_1_45X_CD91", cfgs["KRW_1_45X"], mac, kr_pct_raw, extra_kw={}),
    ]
    out = {
        "experiment": "SAFE_ITEM_A_PURE_FX_HEDGE_ABLATION",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "suites": suites,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
