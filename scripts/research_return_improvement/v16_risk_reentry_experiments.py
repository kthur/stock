"""V16 R3 Risk Re-entry & US-54 SEC PIT Fundamental Ablation (SHADOW_ONLY).

Runs non-destructive single-ledger experiments on the exact clean V11-V14 engine:
  1. Risk Re-entry Matrix (8 variants x 4 stresses: base, cost, delay, combined):
     - A00 (`none`), R3 (`both`), confirm_b1_same (V8 benchmark)
     - confirm_b1_same_macro (`MACRO_DEFER_B1`: defer B1 only when VIX<24 & breadth>=0.50)
     - both_fast_thrust (`FAST_THRUST_REENTRY`: snap cohorts up post-risk-down if dEq>5%, VIX<22, breadth>=0.55)
     - both_fast_vix (`FAST_VIX_REENTRY`: snap cohorts up post-risk-down if dEq>3%, VIX<20)
     - both_uncond_snap5 (`UNCOND_SNAP_UP_5PCT`: pure symmetry ablation, dEq>5%)
     - both_ewma1_rec (`EWMA_ALPHA_1_RECOVERY`: isolate EWMA90 lag vs 2-cohort lag)
     - comb_macro_thrust (`COMBINED_MACRO_DEFER_THRUST`: confirm_b1_same + MACRO_DEFER_B1 + FAST_THRUST_REENTRY)
  2. US-54 SEC EDGAR XBRL PIT Fundamental Ablation (R3, 4 stresses):
     - Compares baseline `0.12/0.10` constant panel ROE/OM vs causal SEC `filed`-date PIT ROE/OM
       (`date_available <= bar_date`, keeping pre-XBRL & KR-22 untouched where real filings are absent!).

Writes ONLY under `scratch/return_improvement_v16/reentry_pit_<stamp>/`.
"""
from __future__ import annotations

import json
import sys
import time
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement import v5_followthrough as v5  # noqa: E402

DEFAULT_SCHEDULE = ROOT / "scratch" / "return_improvement_v3" / "v3_baseline_20261223" / "v3_summary.json"
SEC_ANNUAL_PIT = ROOT / "scratch" / "return_improvement_v16" / "recovered_sec_pit" / "sec_us54_annual_pit.parquet"

SCENARIOS: Tuple[Tuple[str, float, int], ...] = (
    ("base", 1.0, 0),
    ("cost", 1.5, 0),
    ("delay", 1.0, 1),
    ("combined", 1.5, 1),
)

VARIANTS: Tuple[Tuple[str, str, str], ...] = (
    # (label, rd_mode, reentry_policy)
    ("R3_both", "both", "NONE"),
    ("V8_confirm_b1_same", "confirm_b1_same", "NONE"),
    ("V16_macro_defer_b1", "confirm_b1_same", "MACRO_DEFER_B1"),
    ("V16_fast_thrust", "both", "FAST_THRUST_REENTRY"),
    ("V16_fast_vix", "both", "FAST_VIX_REENTRY"),
    ("V16_uncond_snap5", "both", "UNCOND_SNAP_UP_5PCT"),
    ("V16_ewma1_recovery", "both", "EWMA_ALPHA_1_RECOVERY"),
    ("V16_comb_macro_thrust", "confirm_b1_same", "COMBINED_MACRO_DEFER_THRUST"),
)


def _apply_sec_pit_overlay(panel: Any, sec_df: pd.DataFrame) -> Dict[str, Any]:
    """Returns shallow-patched panel copy (price_tensor DataFrames copied) with strictly causal SEC PIT ROE/OM."""
    import copy

    patched_pt = {}
    stats = {"symbols_patched": 0, "roe_cells_changed": 0, "om_cells_changed": 0}
    grouped = {str(s): g.sort_values(["date_available", "period_end"]) for s, g in sec_df.groupby("symbol")}
    for sym, df in panel.price_tensor.items():
        if sym not in grouped or df is None or df.empty:
            patched_pt[sym] = df
            continue
        ndf = df.copy()
        g = grouped[sym].copy()
        g["dt"] = pd.to_datetime(g["date_available"])
        idx = pd.to_datetime(ndf.index)
        idx_df = pd.DataFrame({"dt": idx}, index=ndf.index).sort_values("dt")
        changed_any = False
        for src_col, dst_candidates, stat_k in (
            ("roe_pit", ("roe",), "roe_cells_changed"),
            ("op_margin_pit", ("operating_margin", "op_margin"), "om_cells_changed"),
        ):
            dst_col = next((c for c in dst_candidates if c in ndf.columns), None)
            if dst_col is None or src_col not in g.columns:
                continue
            sub = g[["dt", src_col]].dropna().drop_duplicates(subset=["dt"], keep="last").sort_values("dt")
            if sub.empty:
                continue
            # Clip extreme filing artifacts strictly matching realistic institutional ratio bounds
            sub[src_col] = sub[src_col].astype(float).clip(-2.0, 2.0)
            merged = pd.merge_asof(idx_df, sub, on="dt", direction="backward")
            vals = pd.Series(merged[src_col].to_numpy(float), index=idx_df.index).reindex(ndf.index)
            mask = vals.notna()
            if mask.any():
                old = pd.to_numeric(ndf[dst_col], errors="coerce")
                diff_cnt = int((mask & (old - vals).abs().gt(1e-6)).sum())
                if diff_cnt > 0:
                    ndf.loc[mask, dst_col] = vals.loc[mask]
                    stats[stat_k] += diff_cnt
                    changed_any = True
        if changed_any:
            stats["symbols_patched"] += 1
        patched_pt[sym] = ndf
    new_panel = copy.copy(panel)
    new_panel.price_tensor = patched_pt
    return {"panel": new_panel, "stats": stats}


def main() -> None:
    warnings.filterwarnings("ignore")
    t0 = time.time()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = ROOT / "scratch" / "return_improvement_v16" / f"reentry_pit_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[V16 REENTRY+PIT] Output -> {out_dir}", flush=True)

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

    print("[1/2] Running A00 baseline + 8 risk re-entry variants x 4 stresses...", flush=True)
    a00_rets: Dict[str, pd.Series] = {}
    a00_rows: List[Dict[str, Any]] = []
    for case, cost, lag in SCENARIOS:
        ra, ta = v5.run_unified_experiment(
            v5.study._with_stress(cfg_a00, fric_mult=cost, extra_lag=lag),
            ma, panel, bt_stock, arrays, vols, None,
        )
        a00_rets[case] = ra.daily_returns
        eva = v5.study.evaluate_simulation(ra, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
        sa = eva["eval_2006_2025"]
        a00_rows.append({
            "label": "A00_base", "rd_mode": "none", "reentry_policy": "NONE", "case": case,
            "cagr_2006_2025_pct": round(sa["cagr_252_pct_raw"], 4),
            "cagr_2006_2020_pct": v5.study._slice_cagr(ra.daily_returns.index, ra.daily_returns, "2006-01-01", "2020-12-31"),
            "cagr_2021_2025_pct": v5.study._slice_cagr(ra.daily_returns.index, ra.daily_returns, "2021-01-01", "2025-12-31"),
            "ytd_2026_pct": eva["ytd_2026"]["total_net_return_pct"],
            "sharpe": round(sa["sharpe_raw"], 4), "vol_pct": round(sa["ann_vol_pct_raw"], 4),
            "mdd_pct": round(sa["mdd_pct_raw"], 4), "worst36_vs_a00_pp": 0.0,
            "friction_bps_eval": round(sa["friction_bps"], 2),
            "delta_vs_r3_bp": None, "wins_vs_r3": None,
            "boot95_low_pp": None, "boot95_high_pp": None,
            "crises_passed": f"{eva['crises_passed']}/{eva['crises_total']}",
            "pnl_diff_krw": ta["pnl_attribution_check_diff_krw"],
        })

    r3_rets: Dict[str, pd.Series] = {}
    rows: List[Dict[str, Any]] = list(a00_rows)
    for label, rd_m, re_pol in VARIANTS:
        for case, cost, lag in SCENARIOS:
            rx, tx = v5.run_unified_experiment(
                v5.study._with_stress(cfg_r3, fric_mult=cost, extra_lag=lag),
                ma, panel, bt_stock, arrays, vols, rsl_r3,
                rd_mode=rd_m, reentry_policy=re_pol,
            )
            if label == "R3_both":
                r3_rets[case] = rx.daily_returns
            ref = r3_rets[case]
            evx = v5.study.evaluate_simulation(rx, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
            sx = evx["eval_2006_2025"]
            w36_a, _ = v5.audit._worst_36m_excess_pp(rx.daily_returns, a00_rets[case])
            cr, rr = v5.audit._aligned_eval(rx.daily_returns, ref)
            wb = int(((1 + cr).groupby(cr.index.year).prod() > (1 + rr).groupby(rr.index.year).prod()).sum()) if label != "R3_both" else 0
            ci = v5._circular_block_bootstrap_ci(rx.daily_returns, ref) if label != "R3_both" else {}
            ref_cagr = float(v5.study._slice_cagr(ref.index, ref, "2006-01-01", "2025-12-31"))
            rows.append({
                "label": label, "rd_mode": rd_m, "reentry_policy": re_pol, "case": case,
                "cagr_2006_2025_pct": round(sx["cagr_252_pct_raw"], 4),
                "cagr_2006_2020_pct": v5.study._slice_cagr(rx.daily_returns.index, rx.daily_returns, "2006-01-01", "2020-12-31"),
                "cagr_2021_2025_pct": v5.study._slice_cagr(rx.daily_returns.index, rx.daily_returns, "2021-01-01", "2025-12-31"),
                "ytd_2026_pct": evx["ytd_2026"]["total_net_return_pct"],
                "sharpe": round(sx["sharpe_raw"], 4), "vol_pct": round(sx["ann_vol_pct_raw"], 4),
                "mdd_pct": round(sx["mdd_pct_raw"], 4), "worst36_vs_a00_pp": w36_a,
                "friction_bps_eval": round(sx["friction_bps"], 2),
                "delta_vs_r3_bp": round((sx["cagr_252_pct_raw"] - ref_cagr) * 100.0, 2),
                "wins_vs_r3": wb,
                "boot95_low_pp": ci.get("ci_low_pp"),
                "boot95_high_pp": ci.get("ci_high_pp"),
                "crises_passed": f"{evx['crises_passed']}/{evx['crises_total']}",
                "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
            })
        b_row = [r for r in rows if r["label"] == label and r["case"] == "base"][0]
        print(
            f"  {label:24s} base: CAGR={b_row['cagr_2006_2025_pct']:.4f}% dR3={b_row['delta_vs_r3_bp']:+6.2f}bp "
            f"21-25={b_row['cagr_2021_2025_pct']:.2f}% 26*={b_row['ytd_2026_pct']:.2f}% "
            f"SR={b_row['sharpe']:.4f} Vol={b_row['vol_pct']:.2f}% MDD={b_row['mdd_pct']:.2f}%",
            flush=True,
        )

    df_re = pd.DataFrame(rows)
    df_re.to_csv(out_dir / "reentry_matrix_v16.csv", index=False)

    # 2. US-54 SEC EDGAR XBRL PIT Fundamentals Ablation on R3
    pit_rows: List[Dict[str, Any]] = []
    pit_stats: Dict[str, Any] = {"available": False}
    if SEC_ANNUAL_PIT.is_file():
        print("[2/2] Running US-54 SEC EDGAR PIT fundamental overlay ablation on R3...", flush=True)
        sec_df = pd.read_parquet(SEC_ANNUAL_PIT)
        patched = _apply_sec_pit_overlay(panel, sec_df)
        panel_pit = patched["panel"]
        pit_stats = {"available": True, **patched["stats"]}
        bt_stock_pit = v5.HistoricalStockUniverseBacktester(
            pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
            rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
            markets=list(v5.CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
        )
        bt_stock_pit._panel = panel_pit
        arrays_pit = v5.build_stock_panel_calendar_and_delisting_arrays(
            panel_pit, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
        )
        factor_cache_pit: Dict[str, pd.DataFrame] = {}
        rsl_pit = v5.audit._SelectiveLazyAlphaResolver(
            panel_pit, bt_stock_pit, factor_cache_pit, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule,
        )
        for case, cost, lag in SCENARIOS:
            rp, tp = v5.run_unified_experiment(
                v5.study._with_stress(cfg_r3, fric_mult=cost, extra_lag=lag),
                ma, panel_pit, bt_stock_pit, arrays_pit, vols, rsl_pit,
                rd_mode="both", reentry_policy="NONE",
            )
            evp = v5.study.evaluate_simulation(rp, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
            sp = evp["eval_2006_2025"]
            ref = r3_rets[case]
            ref_cagr = float(v5.study._slice_cagr(ref.index, ref, "2006-01-01", "2025-12-31"))
            ci = v5._circular_block_bootstrap_ci(rp.daily_returns, ref)
            pit_rows.append({
                "label": "R3_SEC_US54_PIT", "case": case,
                "cagr_2006_2025_pct": round(sp["cagr_252_pct_raw"], 4),
                "cagr_2006_2020_pct": v5.study._slice_cagr(rp.daily_returns.index, rp.daily_returns, "2006-01-01", "2020-12-31"),
                "cagr_2021_2025_pct": v5.study._slice_cagr(rp.daily_returns.index, rp.daily_returns, "2021-01-01", "2025-12-31"),
                "ytd_2026_pct": evp["ytd_2026"]["total_net_return_pct"],
                "sharpe": round(sp["sharpe_raw"], 4), "vol_pct": round(sp["ann_vol_pct_raw"], 4),
                "mdd_pct": round(sp["mdd_pct_raw"], 4),
                "delta_vs_r3_bp": round((sp["cagr_252_pct_raw"] - ref_cagr) * 100.0, 2),
                "boot95_low_pp": ci.get("ci_low_pp"),
                "boot95_high_pp": ci.get("ci_high_pp"),
                "crises_passed": f"{evp['crises_passed']}/{evp['crises_total']}",
                "pnl_diff_krw": tp["pnl_attribution_check_diff_krw"],
            })
        pd.DataFrame(pit_rows).to_csv(out_dir / "sec_pit_overlay_ablation.csv", index=False)
        for pr in pit_rows:
            print(f"  PIT {pr['case']:8s}: CAGR={pr['cagr_2006_2025_pct']:.4f}% dR3={pr['delta_vs_r3_bp']:+6.2f}bp CI=[{pr['boot95_low_pp']},{pr['boot95_high_pp']}]", flush=True)

    summary = {
        "elapsed_sec": round(time.time() - t0, 1),
        "reentry_rows": len(rows),
        "pit_overlay_stats": pit_stats,
        "pit_ablation_rows": pit_rows,
        "shadow_only": True,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V16 REENTRY+PIT DONE] in {summary['elapsed_sec']}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
