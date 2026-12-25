"""V17 Validation Suite for `V16_macro_defer_b1` (SHADOW_ONLY).

Executes 3 pre-registered validation checks on the exact clean V11-V16 unified ledger:
  1. 18 Switch Years (`2006..2023`): R3 (`both`) runs up to `yr-1`, switches to
     `V16_macro_defer_b1` (`rd_b1_confirm_start_year=yr`). Checks `max_pre_diff == 0.0`,
     36m (`2006..2023`), 60m (`2006..2021`), and to-2025 cumulative annualized vs `R3` & `A00`.
  2. 18 Capacity Cells (`10M / 100M / 1B` KRW x `lag=0/1/2` x `cost=1.0x/1.5x`):
     Compares `V16_macro_defer_b1` vs `R3` (`both`) AND vs `A00` (`none`).
  3. SEC US-54 PIT Reanchored Baseline (4 stresses: `base`, `cost`, `delay`, `combined`):
     Tests whether `V16_macro_defer_b1` STILL improves on `R3` once real SEC EDGAR `filed`-date
     fundamentals replace US hardcoded `0.12/0.10` constants!

Writes ONLY under `scratch/return_improvement_v17/macro_defer_val_<stamp>/`.
"""
from __future__ import annotations

import json
import sys
import time
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement import v5_followthrough as v5  # noqa: E402
from scripts.research_return_improvement.v16_risk_reentry_experiments import _apply_sec_pit_overlay  # noqa: E402

DEFAULT_SCHEDULE = ROOT / "scratch" / "return_improvement_v3" / "v3_baseline_20261223" / "v3_summary.json"
SEC_ANNUAL_PIT = ROOT / "scratch" / "return_improvement_v16" / "recovered_sec_pit" / "sec_us54_annual_pit.parquet"

CAPITALS: Tuple[float, ...] = (10_000_000.0, 100_000_000.0, 1_000_000_000.0)
LAGS: Tuple[int, ...] = (0, 1, 2)
COSTS: Tuple[float, ...] = (1.0, 1.5)
SCENARIOS_4: Tuple[Tuple[str, float, int], ...] = (
    ("base", 1.0, 0),
    ("cost", 1.5, 0),
    ("delay", 1.0, 1),
    ("combined", 1.5, 1),
)


def _cagr_slice(ser: pd.Series, start: str, end: str) -> Optional[float]:
    sub = ser.loc[(ser.index >= start) & (ser.index <= end)].to_numpy(float)
    if len(sub) < 20:
        return None
    return float((np.exp(252.0 * np.mean(np.log1p(np.clip(sub, -0.99, None)))) - 1.0) * 100.0)


def main() -> None:
    warnings.filterwarnings("ignore")
    t0 = time.time()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = ROOT / "scratch" / "return_improvement_v17" / f"macro_defer_val_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[V17 MACRO_DEFER VAL] Output -> {out_dir}", flush=True)

    ma = v5.HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = v5.HistoricalStockUniversePipeline(
        indicators_db_path=v5.INDICATORS_DB, cache_dir=v5.CACHE_DIR_STOCK, use_cache=True, strict_pit=True,
    )
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(v5.CORE_5), symbols_per_market=35)
    bt_ref = v5.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    bt_ref.load_data()
    bt_ref._refresh_np_cache()
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Synthetic rows detected!")
    calendar = bt_ref._aligned_dates
    arrays = v5.build_stock_panel_calendar_and_delisting_arrays(
        panel, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
    )
    vols = v5._compute_vols(panel, arrays["symbols"], calendar)
    bt_stock = v5.HistoricalStockUniverseBacktester(
        pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
        markets=list(v5.CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
    )
    bt_stock._panel = panel

    schedule = v5._load_purged_schedule(DEFAULT_SCHEDULE)
    catalog = v5.build_strategy_provenance_table()
    drop_non_rule = {r["strategy_key"] for r in catalog if r["stock_bt_implementation_type"] != "RULE_BASED_FACTOR"}
    factor_cache: Dict[str, pd.DataFrame] = {}
    rsl_r3 = v5.audit._SelectiveLazyAlphaResolver(
        panel, bt_stock, factor_cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule,
    )

    cfgs = {c.candidate_id: c for c in v5.make_experiment_configs(v3_fixes=True)}
    cfg_a00 = cfgs["EXP_A_00_BASE"]
    cfg_r3 = cfgs["EXP_C_NO_REDISTRIB_INCOMPLETE"]

    # Part 1: 18 Switch Years (2006..2023)
    print("[1/3] Running 18 switch years (2006..2023) for V16_macro_defer_b1 vs R3...", flush=True)
    r_r3_base, _ = v5.run_unified_experiment(cfg_r3, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="both", reentry_policy="NONE")
    r_a00_base, _ = v5.run_unified_experiment(cfg_a00, ma, panel, bt_stock, arrays, vols, None, rd_mode="none", reentry_policy="NONE")
    ref_r3 = r_r3_base.daily_returns
    ref_a00 = r_a00_base.daily_returns

    sw_rows: List[Dict[str, Any]] = []
    max_pre_diff = 0.0
    for yr in range(2006, 2024):
        rx, tx = v5.run_unified_experiment(
            cfg_r3, ma, panel, bt_stock, arrays, vols, rsl_r3,
            rd_mode="confirm_b1_same", rd_b1_confirm_start_year=yr, reentry_policy="MACRO_DEFER_B1",
        )
        ser = rx.daily_returns
        pre = (ser.loc[ser.index < f"{yr}-01-01"] - ref_r3.loc[ref_r3.index < f"{yr}-01-01"]).abs().max()
        pre_v = float(pre) if pd.notna(pre) else 0.0
        max_pre_diff = max(max_pre_diff, pre_v)
        c36_m = _cagr_slice(ser, f"{yr}-01-01", f"{yr+2}-12-31")
        c36_r = _cagr_slice(ref_r3, f"{yr}-01-01", f"{yr+2}-12-31")
        c60_m = _cagr_slice(ser, f"{yr}-01-01", f"{yr+4}-12-31") if yr <= 2021 else None
        c60_r = _cagr_slice(ref_r3, f"{yr}-01-01", f"{yr+4}-12-31") if yr <= 2021 else None
        c25_m = _cagr_slice(ser, f"{yr}-01-01", "2025-12-31")
        c25_r = _cagr_slice(ref_r3, f"{yr}-01-01", "2025-12-31")
        c25_a = _cagr_slice(ref_a00, f"{yr}-01-01", "2025-12-31")
        sw_rows.append({
            "switch_year": yr,
            "max_pre_diff": round(pre_v, 10),
            "d36_vs_r3_bp": round((c36_m - c36_r) * 100.0, 2) if (c36_m is not None and c36_r is not None) else None,
            "d60_vs_r3_bp": round((c60_m - c60_r) * 100.0, 2) if (c60_m is not None and c60_r is not None) else None,
            "dto25_vs_r3_bp": round((c25_m - c25_r) * 100.0, 2) if (c25_m is not None and c25_r is not None) else None,
            "dto25_vs_a00_bp": round((c25_m - c25_a) * 100.0, 2) if (c25_m is not None and c25_a is not None) else None,
            "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
        })
    sw_df = pd.DataFrame(sw_rows)
    sw_df.to_csv(out_dir / "switch_18_macro_defer_b1.csv", index=False)
    d36_vals = sw_df["d36_vs_r3_bp"].dropna()
    d60_vals = sw_df["d60_vs_r3_bp"].dropna()
    d25_vals = sw_df["dto25_vs_r3_bp"].dropna()
    sw_sum = {
        "max_pre_diff": max_pre_diff,
        "pos_36m": int((d36_vals > 0).sum()), "n_36m": int(len(d36_vals)), "med_36m_bp": round(float(d36_vals.median()), 2),
        "pos_60m": int((d60_vals > 0).sum()), "n_60m": int(len(d60_vals)), "med_60m_bp": round(float(d60_vals.median()), 2),
        "pos_to25": int((d25_vals > 0).sum()), "n_to25": int(len(d25_vals)), "med_to25_bp": round(float(d25_vals.median()), 2),
        "pos_to25_vs_a00": int((sw_df["dto25_vs_a00_bp"].dropna() > 0).sum()),
    }
    print(f"  Switch-18: max_pre_diff={max_pre_diff} | 36m {sw_sum['pos_36m']}/{sw_sum['n_36m']} (med {sw_sum['med_36m_bp']:+.2f}bp) | 60m {sw_sum['pos_60m']}/{sw_sum['n_60m']} (med {sw_sum['med_60m_bp']:+.2f}bp) | to25 {sw_sum['pos_to25']}/{sw_sum['n_to25']} (med {sw_sum['med_to25_bp']:+.2f}bp)", flush=True)

    # Part 2: 18 Capacity Cells (3 capitals x 3 lags x 2 costs)
    print("[2/3] Running 18 capacity cells (10M/100M/1B x lag=0/1/2 x cost=1.0/1.5)...", flush=True)
    from dataclasses import replace
    cap_rows: List[Dict[str, Any]] = []
    for cap_krw in CAPITALS:
        for lag in LAGS:
            for cost in COSTS:
                ca = replace(v5.study._with_stress(cfg_a00, fric_mult=cost, extra_lag=lag), initial_capital_krw=cap_krw)
                cr = replace(v5.study._with_stress(cfg_r3, fric_mult=cost, extra_lag=lag), initial_capital_krw=cap_krw)
                ra, _ = v5.run_unified_experiment(ca, ma, panel, bt_stock, arrays, vols, None, rd_mode="none", reentry_policy="NONE")
                rr, _ = v5.run_unified_experiment(cr, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="both", reentry_policy="NONE")
                rm, tm = v5.run_unified_experiment(cr, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="confirm_b1_same", reentry_policy="MACRO_DEFER_B1")
                ea = v5.study.evaluate_simulation(ra, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)["eval_2006_2025"]
                er = v5.study.evaluate_simulation(rr, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)["eval_2006_2025"]
                evm = v5.study.evaluate_simulation(rm, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
                em = evm["eval_2006_2025"]
                cm_s, ca_s = v5.audit._aligned_eval(rm.daily_returns, ra.daily_returns)
                cm_r, cr_s = v5.audit._aligned_eval(rm.daily_returns, rr.daily_returns)
                w_vs_a00 = int(((1 + cm_s).groupby(cm_s.index.year).prod() > (1 + ca_s).groupby(ca_s.index.year).prod()).sum())
                w_vs_r3 = int(((1 + cm_r).groupby(cm_r.index.year).prod() > (1 + cr_s).groupby(cr_s.index.year).prod()).sum())
                cap_rows.append({
                    "capital_krw": int(cap_krw), "lag": lag, "cost": cost,
                    "a00_cagr_pct": round(ea["cagr_252_pct_raw"], 4),
                    "r3_cagr_pct": round(er["cagr_252_pct_raw"], 4),
                    "macro_defer_cagr_pct": round(em["cagr_252_pct_raw"], 4),
                    "d_vs_r3_bp": round((em["cagr_252_pct_raw"] - er["cagr_252_pct_raw"]) * 100.0, 2),
                    "d_vs_a00_bp": round((em["cagr_252_pct_raw"] - ea["cagr_252_pct_raw"]) * 100.0, 2),
                    "wins_vs_r3": w_vs_r3,
                    "wins_vs_a00": w_vs_a00,
                    "macro_defer_sharpe": round(em["sharpe_raw"], 4),
                    "macro_defer_mdd_pct": round(em["mdd_pct_raw"], 4),
                    "crises_passed": f"{evm['crises_passed']}/{evm['crises_total']}",
                    "pnl_diff_krw": tm["pnl_attribution_check_diff_krw"],
                })
    cap_df = pd.DataFrame(cap_rows)
    cap_df.to_csv(out_dir / "capacity_18_macro_defer_b1.csv", index=False)
    cap_sum = {
        "cells": len(cap_df),
        "beats_r3": int((cap_df["d_vs_r3_bp"] > 0).sum()),
        "beats_a00": int((cap_df["d_vs_a00_bp"] > 0).sum()),
        "wins_a00_ge12": int((cap_df["wins_vs_a00"] >= 12).sum()),
        "med_d_vs_r3_bp": round(float(cap_df["d_vs_r3_bp"].median()), 2),
        "min_d_vs_r3_bp": round(float(cap_df["d_vs_r3_bp"].min()), 2),
        "max_d_vs_r3_bp": round(float(cap_df["d_vs_r3_bp"].max()), 2),
    }
    print(f"  Capacity-18: beats_R3={cap_sum['beats_r3']}/18 (med {cap_sum['med_d_vs_r3_bp']:+.2f}bp) | beats_A00={cap_sum['beats_a00']}/18 | wins_A00>=12={cap_sum['wins_a00_ge12']}/18", flush=True)

    # Part 3: SEC US-54 PIT Reanchored Baseline comparison (4 stresses)
    pit_rows: List[Dict[str, Any]] = []
    if SEC_ANNUAL_PIT.is_file():
        print("[3/3] Running V16_macro_defer_b1 vs R3 ON TOP of SEC US-54 PIT fundamentals (4 stresses)...", flush=True)
        sec_df = pd.read_parquet(SEC_ANNUAL_PIT)
        patched = _apply_sec_pit_overlay(panel, sec_df)
        panel_pit = patched["panel"]
        bt_stock_pit = v5.HistoricalStockUniverseBacktester(
            pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
            rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
            markets=list(v5.CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
        )
        bt_stock_pit._panel = panel_pit
        arrays_pit = v5.build_stock_panel_calendar_and_delisting_arrays(
            panel_pit, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
        )
        rsl_pit = v5.audit._SelectiveLazyAlphaResolver(
            panel_pit, bt_stock_pit, {}, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule,
        )
        for case, cost, lag in SCENARIOS_4:
            cp = v5.study._with_stress(cfg_r3, fric_mult=cost, extra_lag=lag)
            rp_r3, _ = v5.run_unified_experiment(cp, ma, panel_pit, bt_stock_pit, arrays_pit, vols, rsl_pit, rd_mode="both", reentry_policy="NONE")
            rp_md, tp_md = v5.run_unified_experiment(cp, ma, panel_pit, bt_stock_pit, arrays_pit, vols, rsl_pit, rd_mode="confirm_b1_same", reentry_policy="MACRO_DEFER_B1")
            ep_r3 = v5.study.evaluate_simulation(rp_r3, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)["eval_2006_2025"]
            ev_md = v5.study.evaluate_simulation(rp_md, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
            ep_md = ev_md["eval_2006_2025"]
            ci = v5._circular_block_bootstrap_ci(rp_md.daily_returns, rp_r3.daily_returns)
            cm_p, cr_p = v5.audit._aligned_eval(rp_md.daily_returns, rp_r3.daily_returns)
            w_p = int(((1 + cm_p).groupby(cm_p.index.year).prod() > (1 + cr_p).groupby(cr_p.index.year).prod()).sum())
            pit_rows.append({
                "case": case,
                "r3_pit_cagr_pct": round(ep_r3["cagr_252_pct_raw"], 4),
                "md_pit_cagr_pct": round(ep_md["cagr_252_pct_raw"], 4),
                "d_md_vs_r3_pit_bp": round((ep_md["cagr_252_pct_raw"] - ep_r3["cagr_252_pct_raw"]) * 100.0, 2),
                "wins_vs_r3_pit": w_p,
                "md_pit_21_25_pct": v5.study._slice_cagr(rp_md.daily_returns.index, rp_md.daily_returns, "2021-01-01", "2025-12-31"),
                "md_pit_sharpe": round(ep_md["sharpe_raw"], 4),
                "md_pit_mdd_pct": round(ep_md["mdd_pct_raw"], 4),
                "boot95_low_pp": ci.get("ci_low_pp"),
                "boot95_high_pp": ci.get("ci_high_pp"),
                "crises_passed": f"{ev_md['crises_passed']}/{ev_md['crises_total']}",
                "pnl_diff_krw": tp_md["pnl_attribution_check_diff_krw"],
            })
            print(f"  PIT {case:8s}: R3={ep_r3['cagr_252_pct_raw']:.4f}% vs MD={ep_md['cagr_252_pct_raw']:.4f}% ({pit_rows[-1]['d_md_vs_r3_pit_bp']:+.2f}bp, {w_p}/20 wins)", flush=True)
        pd.DataFrame(pit_rows).to_csv(out_dir / "sec_pit_macro_defer_4stress.csv", index=False)

    summary = {
        "elapsed_sec": round(time.time() - t0, 1),
        "switch_18": sw_sum,
        "capacity_18": cap_sum,
        "sec_pit_4stress": pit_rows,
        "shadow_only": True,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V17 MACRO_DEFER VAL DONE] in {summary['elapsed_sec']}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
