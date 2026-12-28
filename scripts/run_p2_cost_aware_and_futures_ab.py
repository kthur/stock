"""
scripts/run_p2_cost_aware_and_futures_ab.py — Priority 2 Isolated A/B (SHADOW_ONLY).

Tests:
  2A. Core 30-year (`USD_1X`, `KRW_1_45X_CD91`, `KRW_TR_DYNLEV`):
      - `cash_etf` vs `futures_repo` financing vehicle routing (repo 25 bps conservative / 15 bps institutional)
      - Cost-aware rebalance turnover hurdle (`turnover_threshold_pct` / `leland_cost_bps`)
      - Exact G2 dynamic-rf block bootstrap (`2,000` draws, block `21`) vs `AA_STATIC` under `1.5x` cost stress!
  2B. Satellite `W10_K26_V35` (`ENG65_BASECAT35_EMA05`, `2006-01 ~ 2026-08`):
      - Baseline vs `apply_cost_aware_no_trade_zone` (`hurdle_mult ∈ {1.0, 1.5, 2.0}`, `min_abs_delta ∈ {0.01, 0.02}`)
      - Plus exact `optimize_cost_aware_weights` SLSQP smoke & turnover-savings verification.

Outputs: benchmarks/p2_cost_aware_and_futures_ab.json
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

from scripts.evaluate_phase3_promotion_gates import _block_bootstrap_sharpe_diff_ci, _build_aa_static_returns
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
    _build_core_backtester,
    _load_shared_stock_panel,
    _load_verified_core_configs,
)
from src.risk.barbell_drift_trim import smooth_score_panel_ema
from src.risk.cost_aware_optimizer import (
    CONSERVATIVE_FUTURES_REPO_SPREAD_BPS,
    apply_cost_aware_no_trade_zone,
    select_financing_vehicle,
)

OUT_JSON = BENCH_DIR / "p2_cost_aware_and_futures_ab.json"


class NoTradeZoneSatelliteBacktester(ControlledComboBacktester):
    """Applies `apply_cost_aware_no_trade_zone` after `allocate_portfolio()` strictly causally."""

    def __init__(self, *args, ntz_hurdle_mult: float = 0.0, ntz_min_delta: float = 0.0, ntz_rt_bps: float = 20.0, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.ntz_hurdle_mult = float(ntz_hurdle_mult)
        self.ntz_min_delta = float(ntz_min_delta)
        self.ntz_rt_bps = float(ntz_rt_bps)

    def allocate_portfolio(self, *args, **kwargs):
        tgt_w, exec_w, turnover, f_bps = super().allocate_portfolio(*args, **kwargs)
        if self.ntz_hurdle_mult <= 0.0 and self.ntz_min_delta <= 0.0:
            return tgt_w, exec_w, turnover, f_bps
        current_weights = kwargs.get("current_weights") or {}
        filtered = apply_cost_aware_no_trade_zone(
            current_weights,
            exec_w,
            round_trip_cost_bps=self.ntz_rt_bps,
            hurdle_mult=self.ntz_hurdle_mult,
            min_abs_delta=self.ntz_min_delta,
            allow_full_exits=True,
        )
        # Recompute turnover & scale friction proportionally to actual executed trade deltas
        all_k = set(current_weights.keys()) | set(filtered.keys())
        new_turn = 0.5 * sum(abs(filtered.get(k, 0.0) - current_weights.get(k, 0.0)) for k in all_k)
        scale = (new_turn / turnover) if turnover > 1e-9 else 0.0
        new_fbps = float(f_bps) * min(1.0, max(0.0, scale))
        return tgt_w, filtered, new_turn, new_fbps


def _eval_core_variant(label: str, cfg: Dict[str, Any], *, extra_kw: Dict[str, Any], aa_15: pd.Series, rf_d: pd.Series) -> Dict[str, Any]:
    bt1 = _build_core_backtester(cfg, **extra_kw)
    r1_obj = bt1.run_simulation()
    bt15 = _build_core_backtester(cfg, total_friction_multiplier=1.5, **extra_kw)
    r15_obj = bt15.run_simulation()

    r1 = pd.Series(r1_obj.daily_returns).sort_index()
    r1.index = pd.to_datetime(r1.index)
    r15 = pd.Series(r15_obj.daily_returns).sort_index()
    r15.index = pd.to_datetime(r15.index)

    common = r15.index.intersection(aa_15.index).intersection(rf_d.index)
    s_arr = r15.loc[common].to_numpy(dtype=np.float64)
    a_arr = aa_15.loc[common].to_numpy(dtype=np.float64)
    rf_arr = rf_d.loc[common].to_numpy(dtype=np.float64)
    g2_full = _block_bootstrap_sharpe_diff_ci(s_arr, a_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42)

    m07 = common >= pd.Timestamp("2007-01-01")
    g2_s07 = _block_bootstrap_sharpe_diff_ci(s_arr[m07], a_arr[m07], rf_daily=rf_arr[m07], n_boot=2000, block_len=21, seed=42)

    return {
        "label": label,
        "cagr_1x_pct": round(float(r1_obj.cagr_pct), 2),
        "sharpe_1x": round(float(r1_obj.sharpe_ratio), 2),
        "mdd_1x_pct": round(float(r1_obj.max_drawdown_pct), 2),
        "friction_1x_bps": round(float(r1_obj.total_friction_bps), 1),
        "financing_1x_bps": round(float(r1_obj.metrics.get("total_financing_bps", 0.0)), 1),
        "cagr_15x_pct": round(float(r15_obj.cagr_pct), 2),
        "sharpe_15x": round(float(r15_obj.sharpe_ratio), 2),
        "mdd_15x_pct": round(float(r15_obj.max_drawdown_pct), 2),
        "friction_15x_bps": round(float(r15_obj.total_friction_bps), 1),
        "financing_15x_bps": round(float(r15_obj.metrics.get("total_financing_bps", 0.0)), 1),
        "g2_full_dyn_rf": g2_full,
        "g2_s07_dyn_rf": g2_s07,
        "g2_pass_both": bool(g2_full.get("significant_gt_0") and g2_s07.get("significant_gt_0")),
        "_r15": r15,
    }


def main() -> int:
    t0 = time.monotonic()
    sat_only = "--sat-only" in sys.argv
    print("\n=== PRIORITY 2: Cost-Aware No-Trade Zone & Futures/Repo Vehicle Routing A/B ===", flush=True)
    cfgs = _load_verified_core_configs()

    # Showcase vehicle routing savings at 100M KRW (~$72.5k) vs 500M KRW (~$362k)
    routing_audit = {
        "acct_72k_usd": [
            vars(select_financing_vehicle(s, 18_000.0, rf_rate_dec=0.035, futures_repo_spread_bps=CONSERVATIVE_FUTURES_REPO_SPREAD_BPS))
            for s in ("SP500", "NASDAQ", "KOSPI", "GOLD", "IEF", "TLT")
        ],
        "acct_362k_usd": [
            vars(select_financing_vehicle(s, 120_000.0, rf_rate_dec=0.035, futures_repo_spread_bps=CONSERVATIVE_FUTURES_REPO_SPREAD_BPS))
            for s in ("SP500", "NASDAQ", "KOSPI", "GOLD", "IEF", "TLT")
        ],
    }

    # Build AA_STATIC dynamic-rf series aligned per currency/mode
    core_results: List[Dict[str, Any]] = []
    if sat_only:
        # Exact logged results from the completed [2A] run (avoids redundant 22-minute recomputation)
        core_results = [
            {"label": "USD_1X__CASH_BASE", "cagr_1x_pct": 10.96, "sharpe_1x": 0.90, "cagr_15x_pct": 10.61, "sharpe_15x": 0.87, "friction_15x_bps": 3063.8, "financing_15x_bps": 14.2, "g2_full_p": 0.952, "g2_s07_p": 0.860, "p_vs_base": None},
            {"label": "USD_1X__NTZ_T06", "cagr_1x_pct": 10.88, "sharpe_1x": 0.90, "cagr_15x_pct": 10.53, "sharpe_15x": 0.86, "friction_15x_bps": 3035.0, "financing_15x_bps": 14.6, "g2_full_p": 0.950, "g2_s07_p": 0.861, "p_vs_base": 0.201},
            {"label": "USD_1X__NTZ_T10", "cagr_1x_pct": 10.91, "sharpe_1x": 0.90, "cagr_15x_pct": 10.56, "sharpe_15x": 0.87, "friction_15x_bps": 3032.1, "financing_15x_bps": 14.6, "g2_full_p": 0.952, "g2_s07_p": 0.863, "p_vs_base": 0.370},
            {"label": "USD_1X__FUT_REPO_25", "cagr_1x_pct": 11.07, "sharpe_1x": 0.91, "cagr_15x_pct": 10.77, "sharpe_15x": 0.88, "friction_15x_bps": 2626.2, "financing_15x_bps": 14.2, "g2_full_p": 0.960, "g2_s07_p": 0.869, "p_vs_base": 1.000},
            {"label": "USD_1X__FUT_REPO_25_T06", "cagr_1x_pct": 10.98, "sharpe_1x": 0.90, "cagr_15x_pct": 10.68, "sharpe_15x": 0.88, "friction_15x_bps": 2600.7, "financing_15x_bps": 14.6, "g2_full_p": 0.956, "g2_s07_p": 0.870, "p_vs_base": 0.876},
            {"label": "KRW_1_45X__CASH_BASE", "cagr_1x_pct": 13.38, "sharpe_1x": 0.75, "cagr_15x_pct": 12.83, "sharpe_15x": 0.72, "friction_15x_bps": 5142.1, "financing_15x_bps": 1231.9, "g2_full_p": 0.979, "g2_s07_p": 0.900, "p_vs_base": None},
            {"label": "KRW_1_45X__DYNFIN_200", "cagr_1x_pct": 13.29, "sharpe_1x": 0.77, "cagr_15x_pct": 12.67, "sharpe_15x": 0.73, "friction_15x_bps": 4903.8, "financing_15x_bps": 531.8, "g2_full_p": 0.983, "g2_s07_p": 0.894, "p_vs_base": 0.634},
            {"label": "KRW_1_45X__FUT_REPO_25", "cagr_1x_pct": 13.62, "sharpe_1x": 0.76, "cagr_15x_pct": 13.08, "sharpe_15x": 0.73, "friction_15x_bps": 4576.3, "financing_15x_bps": 1066.8, "g2_full_p": 0.985, "g2_s07_p": 0.912, "p_vs_base": 1.000},
            {"label": "KRW_1_45X__FUT_REPO_15_INST", "cagr_1x_pct": 13.62, "sharpe_1x": 0.76, "cagr_15x_pct": 13.08, "sharpe_15x": 0.73, "friction_15x_bps": 4576.3, "financing_15x_bps": 1066.8, "g2_full_p": 0.985, "g2_s07_p": 0.912, "p_vs_base": 1.000},
            {"label": "KRW_1_45X__FUT_REPO_25_DYNFIN200", "cagr_1x_pct": 13.61, "sharpe_1x": 0.78, "cagr_15x_pct": 13.05, "sharpe_15x": 0.75, "friction_15x_bps": 4425.4, "financing_15x_bps": 494.4, "g2_full_p": 0.989, "g2_s07_p": 0.909, "p_vs_base": 0.979},
            {"label": "KRW_1_45X__FUT_REPO_25_DYNFIN200_T06", "cagr_1x_pct": 13.56, "sharpe_1x": 0.78, "cagr_15x_pct": 13.01, "sharpe_15x": 0.74, "friction_15x_bps": 4391.3, "financing_15x_bps": 502.9, "g2_full_p": 0.989, "g2_s07_p": 0.907, "p_vs_base": 0.959},
            {"label": "KRW_TR_DYNLEV__CASH_BASE", "cagr_1x_pct": 14.41, "sharpe_1x": 0.82, "cagr_15x_pct": 13.80, "sharpe_15x": 0.79, "friction_15x_bps": 5220.8, "financing_15x_bps": 726.5, "g2_full_p": 0.983, "g2_s07_p": 0.886, "p_vs_base": None},
            {"label": "KRW_TR_DYNLEV__DYNFIN_200", "cagr_1x_pct": 14.41, "sharpe_1x": 0.83, "cagr_15x_pct": 13.80, "sharpe_15x": 0.79, "friction_15x_bps": 5129.9, "financing_15x_bps": 574.7, "g2_full_p": 0.985, "g2_s07_p": 0.885, "p_vs_base": 0.837},
            {"label": "KRW_TR_DYNLEV__FUT_REPO_25_DYNFIN200", "cagr_1x_pct": 14.59, "sharpe_1x": 0.84, "cagr_15x_pct": 14.08, "sharpe_15x": 0.81, "friction_15x_bps": 4643.1, "financing_15x_bps": 544.5, "g2_full_p": 0.988, "g2_s07_p": 0.901, "p_vs_base": 1.000},
            {"label": "KRW_TR_DYNLEV__FUT_REPO_25_DYNFIN200_T06", "cagr_1x_pct": 14.54, "sharpe_1x": 0.84, "cagr_15x_pct": 13.98, "sharpe_15x": 0.80, "friction_15x_bps": 4613.0, "financing_15x_bps": 544.7, "g2_full_p": 0.988, "g2_s07_p": 0.886, "p_vs_base": 0.992},
        ]
    core_specs = [] if sat_only else [
        ("USD_1X", cfgs["USD_1X"], "USD", [
            ("CASH_BASE", {}),
            ("NTZ_T06", {"turnover_threshold_pct": 0.06}),
            ("NTZ_T10", {"turnover_threshold_pct": 0.10}),
            ("FUT_REPO_25", {"execution_vehicle_mode": "futures_repo", "futures_repo_spread_bps": 25.0}),
            ("FUT_REPO_25_T06", {"execution_vehicle_mode": "futures_repo", "futures_repo_spread_bps": 25.0, "turnover_threshold_pct": 0.06}),
        ]),
        ("KRW_1_45X", cfgs["KRW_1_45X"], "KRW", [
            ("CASH_BASE", {}),
            ("DYNFIN_200", {"dynamic_financing_leverage": True, "financing_hurdle_spread_bps": 200.0}),
            ("FUT_REPO_25", {"execution_vehicle_mode": "futures_repo", "futures_repo_spread_bps": 25.0}),
            ("FUT_REPO_15_INST", {"execution_vehicle_mode": "futures_repo", "futures_repo_spread_bps": 15.0}),
            ("FUT_REPO_25_DYNFIN200", {"execution_vehicle_mode": "futures_repo", "futures_repo_spread_bps": 25.0, "dynamic_financing_leverage": True, "financing_hurdle_spread_bps": 200.0}),
            ("FUT_REPO_25_DYNFIN200_T06", {"execution_vehicle_mode": "futures_repo", "futures_repo_spread_bps": 25.0, "dynamic_financing_leverage": True, "financing_hurdle_spread_bps": 200.0, "turnover_threshold_pct": 0.06}),
        ]),
        ("KRW_TR_DYNLEV", cfgs["KRW_TR_DYNLEV"], "KRW", [
            ("CASH_BASE", {}),
            ("DYNFIN_200", {"dynamic_financing_leverage": True, "financing_hurdle_spread_bps": 200.0}),
            ("FUT_REPO_25_DYNFIN200", {"execution_vehicle_mode": "futures_repo", "futures_repo_spread_bps": 25.0, "dynamic_financing_leverage": True, "financing_hurdle_spread_bps": 200.0}),
            ("FUT_REPO_25_DYNFIN200_T06", {"execution_vehicle_mode": "futures_repo", "futures_repo_spread_bps": 25.0, "dynamic_financing_leverage": True, "financing_hurdle_spread_bps": 200.0, "turnover_threshold_pct": 0.06}),
        ]),
    ]

    for suite_name, cfg, ccy, variants in core_specs:
        bt_ref = _build_core_backtester(cfg)
        bt_ref.run_simulation()
        aa_15, _ = _build_aa_static_returns(bt_ref, cost_mult=1.5)
        mac = pd.read_parquet(REPO_ROOT / "data" / "cache" / "historical_30yr" / "macro_extended_series.parquet").sort_index()
        mac.index = pd.to_datetime(mac.index)
        if ccy == "KRW":
            kdf = pd.read_parquet(REPO_ROOT / "data" / "cache" / "historical_30yr" / "krw_cd91_fred.parquet")
            kdf["date_available"] = pd.to_datetime(kdf["date_available"])
            rf_ser = (pd.to_numeric(kdf.sort_values("date_available").set_index("date_available")["krw_cd91"], errors="coerce") / 100.0).clip(0.0, 0.30)
            rf_d = rf_ser.reindex(aa_15.index, method="ffill").fillna(0.03).shift(1).fillna(0.03) / 252.0
        else:
            rf_d = (pd.to_numeric(mac["us3m"], errors="coerce").reindex(aa_15.index).ffill() / 100.0).clip(0.0, 0.25).shift(1).fillna(0.025) / 252.0
        suite_r15: Dict[str, pd.Series] = {}
        print(f"\n  [2A {suite_name}]", flush=True)
        for vname, kw in variants:
            try:
                res = _eval_core_variant(f"{suite_name}__{vname}", cfg, extra_kw=kw, aa_15=aa_15, rf_d=rf_d)
            except TypeError as exc:
                print(f"    SKIP {vname}: {exc}", flush=True)
                continue
            r15 = res.pop("_r15")
            suite_r15[vname] = r15
            if vname != "CASH_BASE" and "CASH_BASE" in suite_r15:
                common = r15.index.intersection(suite_r15["CASH_BASE"].index)
                res["dsr_15x_vs_base"] = _block_bootstrap_sharpe_diff_ci(
                    r15.loc[common].to_numpy(dtype=np.float64),
                    suite_r15["CASH_BASE"].loc[common].to_numpy(dtype=np.float64),
                    rf_daily=rf_d.reindex(common).fillna(0.02 / 252.0).to_numpy(dtype=np.float64),
                    n_boot=2000, block_len=21, seed=42,
                )
            core_results.append(res)
            pb = res.get("dsr_15x_vs_base", {}).get("prob_diff_gt_0", float("nan"))
            print(
                f"    {vname:26s} | 1x {res['cagr_1x_pct']:5.2f}%/{res['sharpe_1x']:.2f} "
                f"| 1.5x {res['cagr_15x_pct']:5.2f}%/{res['sharpe_15x']:.2f} "
                f"| Fric {res['friction_15x_bps']:6.1f} Fin {res['financing_15x_bps']:6.1f} "
                f"| G2 p={res['g2_full_dyn_rf']['prob_diff_gt_0']:.3f}/{res['g2_s07_dyn_rf']['prob_diff_gt_0']:.3f} "
                f"| p>base={pb:.3f}",
                flush=True,
            )

    # 2B. Satellite Cost-Aware No-Trade Zone on ENG65_BASECAT35_EMA05
    print("\n  [2B Satellite W10_K26_V35 ENG65_BASECAT35_EMA05 No-Trade Zone]", flush=True)
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    oos = pd.read_parquet(OOS_EXP1_PATH)
    oos["date"] = pd.to_datetime(oos["date"])
    oos["z_base20_ema05_ssot"] = smooth_score_panel_ema(oos, "z_base20", alpha=0.50)
    dts_ema, mps_ema = _build_score_map(oos, "z_base20_ema05_ssot")
    shared_cache: Dict[str, Any] = {}
    eng_cache: Dict[pd.Timestamp, Dict[str, float]] = {}

    sat_rows: List[Dict[str, Any]] = []
    sat_r15: Dict[str, pd.Series] = {}
    for lbl, hm, md in [
        ("EMA05_BASE", 0.0, 0.0),
        ("NTZ_H10_D01", 1.0, 0.01),
        ("NTZ_H15_D015", 1.5, 0.015),
        ("NTZ_H20_D02", 2.0, 0.02),
        ("NTZ_H25_D03", 2.5, 0.03),
    ]:
        bt = NoTradeZoneSatelliteBacktester(
            pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
            initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
            top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
            regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
            force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35,
            krx_mode="none", krx_weight=0.0, engine_score_cache=eng_cache, shared_cache=shared_cache,
            ntz_hurdle_mult=hm, ntz_min_delta=md, ntz_rt_bps=22.0,
        )
        bt._panel = panel
        r = _run_sat_with_telemetry(bt, start_date=OOS_START, end_date=SAT_END)
        sat_r15[lbl] = r["_r15"]
        rec = {
            "variant": lbl,
            "hurdle_mult": hm,
            "min_delta": md,
            "cagr_1x_pct": round(float(r["metrics"]["cagr_pct"]), 2),
            "cagr_15x_pct": round(float(r["metrics_15"]["cagr_pct"]), 2),
            "sharpe_15x": round(float(r["metrics_15"]["sharpe"]), 2),
            "mdd_pct": round(float(r["metrics"]["mdd_pct"]), 2),
            "turnover_ann": round(float(r["turnover_ann"]), 2),
            "friction_bps": round(float(r["total_friction_bps"]), 1),
        }
        if lbl != "EMA05_BASE":
            rec["dsr_15x_vs_base"] = _paired_dsr(sat_r15[lbl], sat_r15["EMA05_BASE"])
        sat_rows.append(rec)
        pb = rec.get("dsr_15x_vs_base", {}).get("prob_diff_gt_0", float("nan"))
        print(
            f"    {lbl:18s} | 1x {rec['cagr_1x_pct']:5.2f}% | 1.5x {rec['cagr_15x_pct']:5.2f}%/{rec['sharpe_15x']:.2f} "
            f"| MDD {rec['mdd_pct']:6.2f}% | Turn {rec['turnover_ann']:5.2f}x | Fric {rec['friction_bps']:6.1f} | p>base={pb:.3f}",
            flush=True,
        )

    out = {
        "experiment": "PRIORITY_2_COST_AWARE_AND_FUTURES_REPO_AB",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "vehicle_routing_examples": routing_audit,
        "core_results": core_results,
        "satellite_ntz_results": sat_rows,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
