"""V12 Next-Priority Offline Runner (docs/PORTFOLIO_RETURN_IMPROVEMENT_V11.md §7.2, SHADOW_ONLY).

Executes the runnable offline priorities without fabricating missing data:
  - --stage audit       : local_data_audit_v12.json (8 ETFs, 5 FX, 11 eval delisted, 008400 anomaly & STRICT_76 exclusion, DB counts)
  - --stage ci78        : strategy_trials_complete.csv (fills all 78 missing bootstrap CIs in strategy_trials_v7.csv
                          with recomputed point-estimate parity <= 0.01bp & finite checks, incremental saves)
  - --stage capacity216 : capacity_actual.csv (exact 162 baseline keys) + capacity_defer_cap_54.csv (separate 54 defer_cap
                          largest_remainder_1bp rows, 0 cap breaches check, incremental saves)
  - --stage all         : runs audit -> ci78 -> capacity216 sequentially (safe for <= 3 GB free RAM)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import sys
import time
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement import v5_followthrough as v5  # noqa: E402
from scripts.research_return_improvement import v6_followthrough as v6ft  # noqa: E402
from scripts.research_return_improvement import v7_followthrough as v7  # noqa: E402
from scripts.research_return_improvement import v6_strategy_review as v6  # noqa: E402
from scripts.research_return_improvement.config import ExperimentConfig  # noqa: E402

DEFAULT_SCHEDULE = v7.DEFAULT_SCHEDULE
DEFAULT_REVIEW_DIR = v7.DEFAULT_REVIEW_DIR
DEFAULT_V7_TRIALS = ROOT / "docs" / "reports" / "strategy_trials_v7.csv"

REQUIRED_ETFS = ("EWT", "EWS", "CNYA", "EWC", "EWZ", "QQQ", "EWJ", "069500.KS")
REQUIRED_SPOT_FX = ("TWD", "SGD", "CNY", "CAD", "BRL")
EVAL_MISSING_DELISTED_11 = ("NEW", "BSC", "CC", "LEH", "WB", "WM", "038530", "TMA", "BBI", "001720", "GTAT")


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _exact_symbol_matches(parquet_names: List[str], symbols: tuple[str, ...]) -> Dict[str, List[str]]:
    hits: Dict[str, List[str]] = {}
    for sym in symbols:
        sym_base = sym.split(".")[0].upper()
        matched = []
        for fn in parquet_names:
            stem = Path(fn).stem.upper()
            parts = stem.split("_", 1)
            code = parts[1] if len(parts) == 2 else stem
            if code == sym_base or code == sym.upper():
                matched.append(fn)
        hits[sym] = matched
    return hits


def run_local_data_audit(out_dir: Path, *, strict_76_symbols: Optional_Set_Str = None) -> Dict[str, Any]:
    """Audits local caches & DBs honestly for ETF 8, FX 5, eval delisted 11, 008400 anomaly."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pdir = ROOT / "data" / "cache" / "stock_universe_30yr"
    parquet_names = sorted(p.name for p in pdir.glob("*.parquet")) if pdir.exists() else []
    data_files = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "data").rglob("*") if p.is_file()) if (ROOT / "data").exists() else []

    etf_hits = {
        s: [f for f in data_files if s.split(".")[0].upper() in Path(f).stem.upper().split("_")]
        for s in REQUIRED_ETFS
    }
    fx_hits = {
        c: [f for f in data_files if c in Path(f).stem.upper().split("_")]
        for c in REQUIRED_SPOT_FX
    }
    delisted_hits = _exact_symbol_matches(parquet_names, EVAL_MISSING_DELISTED_11)
    wmt_note = [n for n in parquet_names if n.upper().startswith("SP500_WM")]

    p_008400 = pdir / "KOSPI_008400.parquet"
    anomaly_008400: Dict[str, Any] = {"exists": p_008400.exists()}
    if p_008400.exists():
        df84 = pd.read_parquet(p_008400)
        col_c = "Close" if "Close" in df84.columns else "close"
        anomaly_008400.update({
            "rows": int(len(df84)),
            "start": str(df84.index.min()),
            "end": str(df84.index.max()),
            "min_close": float(df84[col_c].min()),
            "max_close": float(df84[col_c].max()),
            "has_extreme_outlier_gt_1m": bool(float(df84[col_c].max()) > 1_000_000.0),
        })

    if strict_76_symbols is None:
        pipe = v5.HistoricalStockUniversePipeline(
            indicators_db_path=v5.INDICATORS_DB, cache_dir=v5.CACHE_DIR_STOCK, use_cache=True, strict_pit=True,
        )
        panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(v5.CORE_5), symbols_per_market=35)
        strict_syms = set(panel.symbols)
    else:
        strict_syms = set(strict_76_symbols)
    anomaly_008400["in_strict_76"] = "008400" in strict_syms

    db_counts: Dict[str, Dict[str, Any]] = {}
    for rel_db in ("market_indicators.db", "stock_prices.db", "trade_logs.db", "scratch/recovery-sp500-indicators.db"):
        db_p = ROOT / rel_db
        if not db_p.exists():
            continue
        con = sqlite3.connect(str(db_p))
        info: Dict[str, Any] = {"size_bytes": int(db_p.stat().st_size), "tables": {}}
        for t in ("stock_prices", "global_indicators", "stock_fundamentals", "fundamental_cache_meta"):
            try:
                info["tables"][t] = int(con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])  # nosec B608
            except Exception:
                pass
        con.close()
        db_counts[rel_db] = info

    report = {
        "strict_76_count": len(strict_syms),
        "total_stock_parquets": len(parquet_names),
        "etf_8_local_hits": etf_hits,
        "etf_8_present_count": sum(1 for v in etf_hits.values() if v),
        "spot_fx_5_local_hits": fx_hits,
        "spot_fx_5_present_count": sum(1 for v in fx_hits.values() if v),
        "eval_delisted_11_exact_hits": delisted_hits,
        "eval_delisted_11_present_count": sum(1 for v in delisted_hits.values() if v),
        "wm_vs_wmt_disambiguation": wmt_note,
        "anomaly_008400": anomaly_008400,
        "local_dbs": db_counts,
        "data_status": {
            "etf_8": "BLOCKED_ABSENT_LOCAL" if all(not v for v in etf_hits.values()) else "PARTIAL",
            "spot_fx_5": "BLOCKED_ABSENT_LOCAL" if all(not v for v in fx_hits.values()) else "PARTIAL",
            "eval_delisted_11": "BLOCKED_ABSENT_LOCAL" if all(not v for v in delisted_hits.values()) else "PARTIAL",
            "quarantine_008400": "VERIFIED_EXCLUDED_FROM_STRICT_76" if not anomaly_008400["in_strict_76"] else "FAIL_LEAKED",
        },
    }
    (out_dir / "local_data_audit_v12.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


Optional_Set_Str = Any


def _raw_cagr(ser: pd.Series, s: str = "2006-01-01", e: str = "2025-12-31") -> float:
    sub = ser.loc[(ser.index >= s) & (ser.index <= e)].to_numpy(float)
    return float((np.exp(252.0 * np.mean(np.log1p(sub))) - 1.0) * 100.0) if len(sub) else float("nan")


def _load_shared_context() -> Dict[str, Any]:
    schedule = v5._load_purged_schedule(DEFAULT_SCHEDULE)
    catalog = v5.build_strategy_provenance_table()
    drop_non_rule = {r["strategy_key"] for r in catalog if r["stock_bt_implementation_type"] != "RULE_BASED_FACTOR"}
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
    arrays = v5.build_stock_panel_calendar_and_delisting_arrays(panel, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True)
    vols = v5._compute_vols(panel, arrays["symbols"], calendar)
    bt_stock = v5.HistoricalStockUniverseBacktester(
        pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
        markets=list(v5.CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
    )
    bt_stock._panel = panel
    cfgs = {c.candidate_id: c for c in v5.make_experiment_configs(v3_fixes=True)}
    return {
        "schedule": schedule,
        "drop_non_rule": drop_non_rule,
        "ma": ma,
        "panel": panel,
        "calendar": calendar,
        "arrays": arrays,
        "vols": vols,
        "bt_stock": bt_stock,
        "cfg_a00": cfgs["EXP_A_00_BASE"],
        "cfg_c": cfgs["EXP_C_NO_REDISTRIB_INCOMPLETE"],
        "factor_cache": {},
    }


def run_ci78_complete(ctx: Dict[str, Any], out_dir: Path) -> Dict[str, Any]:
    """V11 §7.2 item 2: fill all 78 missing bootstrap CIs in strategy_trials_v7.csv with parity <= 0.01bp checks."""
    df_t = pd.read_csv(DEFAULT_V7_TRIALS)
    scenarios = [("base", 1.0, 0), ("cost", 1.5, 0), ("delay", 1.0, 1), ("combined", 1.5, 1)]
    for c, _, _ in scenarios:
        df_t[f"{c}_recomputed_vs_r3_bp"] = np.nan
        df_t[f"{c}_point_diff_bp"] = np.nan
        df_t[f"{c}_ci_finite"] = pd.NA
    annual_df = pd.read_csv(DEFAULT_REVIEW_DIR / "annual.csv")
    breadth = v5.local_breadth(ctx["panel"], list(ctx["calendar"][ctx["calendar"].year >= 2006]))
    rsl_r3 = v5.audit._SelectiveLazyAlphaResolver(
        ctx["panel"], ctx["bt_stock"], ctx["factor_cache"], ctx["schedule"],
        extra_drop_fn=lambda dt, reg: ctx["drop_non_rule"],
    )
    r3_rets: Dict[str, pd.Series] = {}
    r3_cagrs: Dict[str, float] = {}
    for case, cost, lag in scenarios:
        rr, _ = v5.run_unified_experiment(
            v5.study._with_stress(ctx["cfg_c"], fric_mult=cost, extra_lag=lag),
            ctx["ma"], ctx["panel"], ctx["bt_stock"], ctx["arrays"], ctx["vols"], rsl_r3,
        )
        r3_rets[case] = rr.daily_returns
        r3_cagrs[case] = _raw_cagr(rr.daily_returns)

    computed = 0
    max_point_diff_bp = 0.0
    parity_failures: List[str] = []
    nonfinite_cis: List[str] = []

    for idx, row in df_t.iterrows():
        need_cases = [c for c, _, _ in scenarios if str(row.get(f"{c}_ci_source")) == "not_computed"]
        if not need_cases:
            for c, _, _ in scenarios:
                lo, hi = row.get(f"{c}_low_pp"), row.get(f"{c}_high_pp")
                df_t.at[idx, f"{c}_ci_finite"] = bool(pd.notna(lo) and pd.notna(hi) and math.isfinite(float(lo)) and math.isfinite(float(hi)))
            continue
        sk = str(row["strategy"])
        grp = str(row["group"])
        if grp == "RISK_CONTROL_LOO" and sk == "ALL_3_RISK":
            extra_drop: Set[str] = set(v6ft.ACTIVE_3_RISK)
            sc_map = None
        elif grp.endswith("_LOO"):
            extra_drop = {sk}
            sc_map = None
        else:
            extra_drop = set()
            sc_map = v6.market_scales(breadth, annual_df, {sk})
        rsl_x = v5.audit._SelectiveLazyAlphaResolver(
            ctx["panel"], ctx["bt_stock"], ctx["factor_cache"], ctx["schedule"],
            extra_drop_fn=lambda dt, reg, _d=extra_drop: ctx["drop_non_rule"] | _d,
            local_scales=sc_map,
        )
        for case, cost, lag in scenarios:
            if case not in need_cases:
                lo, hi = row.get(f"{case}_low_pp"), row.get(f"{case}_high_pp")
                df_t.at[idx, f"{case}_ci_finite"] = bool(pd.notna(lo) and pd.notna(hi) and math.isfinite(float(lo)) and math.isfinite(float(hi)))
                continue
            rx, _ = v5.run_unified_experiment(
                v5.study._with_stress(ctx["cfg_c"], fric_mult=cost, extra_lag=lag),
                ctx["ma"], ctx["panel"], ctx["bt_stock"], ctx["arrays"], ctx["vols"], rsl_x,
            )
            ci = v5._circular_block_bootstrap_ci(rx.daily_returns, r3_rets[case])
            recomp_bp = (_raw_cagr(rx.daily_returns) - r3_cagrs[case]) * 100.0
            orig_bp = float(row[f"{case}_vs_r3_bp"])
            pdiff = abs(recomp_bp - orig_bp)
            lo = ci.get("ci_low_pp")
            hi = ci.get("ci_high_pp")
            is_fin = bool(lo is not None and hi is not None and math.isfinite(float(lo)) and math.isfinite(float(hi)))
            df_t.at[idx, f"{case}_low_pp"] = lo
            df_t.at[idx, f"{case}_high_pp"] = hi
            df_t.at[idx, f"{case}_ci_source"] = "v12_complete_replay"
            df_t.at[idx, f"{case}_recomputed_vs_r3_bp"] = round(recomp_bp, 4)
            df_t.at[idx, f"{case}_point_diff_bp"] = round(pdiff, 4)
            df_t.at[idx, f"{case}_ci_finite"] = is_fin
            max_point_diff_bp = max(max_point_diff_bp, pdiff)
            if pdiff > 0.01:
                parity_failures.append(f"{row['experiment']}/{case}:diff={pdiff:.4f}bp")
            if not is_fin:
                nonfinite_cis.append(f"{row['experiment']}/{case}")
            computed += 1
        df_t.to_csv(out_dir / "strategy_trials_complete.csv", index=False)
        print(f"  [V12-CI78] {row['experiment']} filled={len(need_cases)} ({computed}/78) max_pdiff={max_point_diff_bp:.4f}bp", flush=True)

    df_t.to_csv(out_dir / "strategy_trials_complete.csv", index=False)
    total_computed = int(sum((df_t[f"{c}_ci_source"] != "not_computed").sum() for c, _, _ in scenarios))
    total_finite = int(sum(df_t[f"{c}_ci_finite"].fillna(False).astype(bool).sum() for c, _, _ in scenarios))
    return {
        "filled_cis": computed,
        "total_computed": total_computed,
        "total_expected": 112,
        "total_finite": total_finite,
        "max_point_diff_bp": round(max_point_diff_bp, 4),
        "parity_failures_gt_001bp": parity_failures,
        "nonfinite_cis": nonfinite_cis,
        "status": "PASS" if (computed == 78 and total_computed == 112 and total_finite == 112 and not parity_failures) else "FAIL",
    }


def run_capacity_162_plus_54(ctx: Dict[str, Any], out_dir: Path) -> Dict[str, Any]:
    """V11 §7.2 item 1: exact 162-row capacity_actual.csv + separate 54-row capacity_defer_cap_54.csv."""
    rsl_r3 = v5.audit._SelectiveLazyAlphaResolver(
        ctx["panel"], ctx["bt_stock"], ctx["factor_cache"], ctx["schedule"],
        extra_drop_fn=lambda dt, reg: ctx["drop_non_rule"],
    )
    rows_162: List[Dict[str, Any]] = []
    rows_54: List[Dict[str, Any]] = []
    total_cap_breaches = 0
    cell_i = 0
    caps = (10_000_000.0, 100_000_000.0, 1_000_000_000.0)
    offs = (0, 4, 8)
    lags = (0, 1, 2)
    costs = (1.0, 1.5)
    total_cells = len(caps) * len(offs) * len(lags) * len(costs)

    for cap in caps:
        for off in offs:
            for lag in lags:
                for cost in costs:
                    cell_i += 1
                    ca_cfg = ExperimentConfig(**{**ctx["cfg_a00"].to_dict(), "initial_capital_krw": cap, "rebalance_offset_bars": off, "extra_exec_lag_bars": lag, "total_friction_multiplier": cost})
                    cc_cfg = ExperimentConfig(**{**ctx["cfg_c"].to_dict(), "initial_capital_krw": cap, "rebalance_offset_bars": off, "extra_exec_lag_bars": lag, "total_friction_multiplier": cost})
                    ra, ta = v5.run_unified_experiment(ca_cfg, ctx["ma"], ctx["panel"], ctx["bt_stock"], ctx["arrays"], ctx["vols"], None)
                    rr, tr = v5.run_unified_experiment(cc_cfg, ctx["ma"], ctx["panel"], ctx["bt_stock"], ctx["arrays"], ctx["vols"], rsl_r3, rd_mode="both")
                    rc, tc = v5.run_unified_experiment(cc_cfg, ctx["ma"], ctx["panel"], ctx["bt_stock"], ctx["arrays"], ctx["vols"], rsl_r3, rd_mode="confirm_b1_same")
                    rd, td = v5.run_unified_experiment(
                        cc_cfg, ctx["ma"], ctx["panel"], ctx["bt_stock"], ctx["arrays"], ctx["vols"], rsl_r3,
                        rd_mode="confirm_b1_same", b1_defer_cap_eq_to_prev=True, b1_defer_cap_rounding="largest_remainder_1bp",
                        capture_risk_decisions=True,
                    )
                    eva = v5.study.evaluate_simulation(ra, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
                    evr = v5.study.evaluate_simulation(rr, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
                    evc = v5.study.evaluate_simulation(rc, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
                    evd = v5.study.evaluate_simulation(rd, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
                    a_cagr = eva["eval_2006_2025"]["cagr_252_pct_raw"]
                    r_cagr = evr["eval_2006_2025"]["cagr_252_pct_raw"]
                    c_cagr = evc["eval_2006_2025"]["cagr_252_pct_raw"]
                    for m_name, res_m, ev_m, tx_m in (("A00", ra, eva, ta), ("R3", rr, evr, tr), ("confirm_b1_same", rc, evc, tc)):
                        st_m = ev_m["eval_2006_2025"]
                        aa, bb = v5.audit._aligned_eval(res_m.daily_returns, ra.daily_returns)
                        wa = int(((1 + aa).groupby(aa.index.year).prod() > (1 + bb).groupby(bb.index.year).prod()).sum()) if m_name != "A00" else 0
                        rows_162.append({
                            "capital_krw": int(cap), "offset": off, "extra_lag": lag, "friction_mult": cost,
                            "model": m_name,
                            "cagr_2006_2025_pct": round(st_m["cagr_252_pct_raw"], 4),
                            "delta_vs_a00_bp": round((st_m["cagr_252_pct_raw"] - a_cagr) * 100.0, 2),
                            "delta_vs_r3_bp": round((st_m["cagr_252_pct_raw"] - r_cagr) * 100.0, 2),
                            "vol_pct": round(st_m["ann_vol_pct_raw"], 4),
                            "mdd_pct": round(st_m["mdd_pct_raw"], 4),
                            "wins_vs_a00": wa,
                            "ytd_2026_pct": ev_m["ytd_2026"]["total_net_return_pct"],
                            "crises_passed": f"{ev_m['crises_passed']}/{ev_m['crises_total']}",
                            "pnl_diff_krw": tx_m["pnl_attribution_check_diff_krw"],
                        })
                    st_d = evd["eval_2006_2025"]
                    aa_d, bb_d = v5.audit._aligned_eval(rd.daily_returns, ra.daily_returns)
                    wa_d = int(((1 + aa_d).groupby(aa_d.index.year).prod() > (1 + bb_d).groupby(bb_d.index.year).prod()).sum())
                    decs_d = [d for d in (td.get("risk_decisions") or []) if not d["is_crisis"] and "2006-01-01" <= d["date"] <= "2025-12-31" and d.get("b1_defer_capped")]
                    breaches_d = sum(1 for d in decs_d if (float(d["exec_eq_exact"]) - float(d["prev_eq_exact"])) * 10_000.0 > 1e-9)
                    total_cap_breaches += breaches_d
                    rows_54.append({
                        "capital_krw": int(cap), "offset": off, "extra_lag": lag, "friction_mult": cost,
                        "model": "confirm_b1_same_defer_cap_lr1bp",
                        "cagr_2006_2025_pct": round(st_d["cagr_252_pct_raw"], 4),
                        "delta_vs_a00_bp": round((st_d["cagr_252_pct_raw"] - a_cagr) * 100.0, 2),
                        "delta_vs_r3_bp": round((st_d["cagr_252_pct_raw"] - r_cagr) * 100.0, 2),
                        "delta_vs_uncapped_bp": round((st_d["cagr_252_pct_raw"] - c_cagr) * 100.0, 2),
                        "vol_pct": round(st_d["ann_vol_pct_raw"], 4),
                        "mdd_pct": round(st_d["mdd_pct_raw"], 4),
                        "wins_vs_a00": wa_d,
                        "ytd_2026_pct": evd["ytd_2026"]["total_net_return_pct"],
                        "crises_passed": f"{evd['crises_passed']}/{evd['crises_total']}",
                        "n_cap": len(decs_d),
                        "cap_breaches": breaches_d,
                        "pnl_diff_krw": td["pnl_attribution_check_diff_krw"],
                    })
                    pd.DataFrame(rows_162).to_csv(out_dir / "capacity_actual.csv", index=False)
                    pd.DataFrame(rows_54).to_csv(out_dir / "capacity_defer_cap_54.csv", index=False)
                    print(f"  [V12-CAP] {cell_i}/{total_cells} cap={int(cap)} off={off} lag={lag} cost={cost} R3={r_cagr:.2f}% dConf={round((c_cagr-r_cagr)*100,2):+.1f}bp dCap={round((st_d['cagr_252_pct_raw']-r_cagr)*100,2):+.1f}bp br={breaches_d}", flush=True)

    df_162 = pd.DataFrame(rows_162)
    df_54 = pd.DataFrame(rows_54)
    exp_162 = {(int(cap), off, lag, cost, m) for cap in caps for off in offs for lag in lags for cost in costs for m in ("A00", "R3", "confirm_b1_same")}
    act_162 = [(int(r.capital_krw), int(r.offset), int(r.extra_lag), float(r.friction_mult), str(r.model)) for r in df_162.itertuples(index=False)]
    keys_ok = (len(act_162) == 162 and len(set(act_162)) == 162 and set(act_162) == exp_162)
    r3_sub = df_162[df_162["model"] == "R3"]
    conf_sub = df_162[df_162["model"] == "confirm_b1_same"]
    return {
        "rows_162": len(df_162),
        "rows_54": len(df_54),
        "keys_162_ok": bool(keys_ok),
        "total_cap_breaches_54": int(total_cap_breaches),
        "r3_beats_a00_54": f"{int((r3_sub['delta_vs_a00_bp'] > 0).sum())}/54",
        "confirm_beats_r3_54": f"{int((conf_sub['delta_vs_r3_bp'] > 0).sum())}/54",
        "defer_cap_beats_r3_54": f"{int((df_54['delta_vs_r3_bp'] > 0).sum())}/54",
        "defer_cap_beats_uncapped_54": f"{int((df_54['delta_vs_uncapped_bp'] > 0).sum())}/54",
        "max_abs_pnl_diff_krw": float(max(df_162["pnl_diff_krw"].abs().max(), df_54["pnl_diff_krw"].abs().max())),
        "status": "PASS" if (keys_ok and len(df_54) == 54 and total_cap_breaches == 0) else "FAIL",
    }


def main() -> None:
    warnings.filterwarnings("ignore")
    ap = argparse.ArgumentParser(description="V12 next-priority offline verification runner (SHADOW_ONLY)")
    ap.add_argument("--stage", choices=("audit", "ci78", "capacity216", "all"), default="all")
    ap.add_argument("--out-dir", type=Path, default=None)
    args = ap.parse_args()

    t0 = time.time()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out_dir or (ROOT / "scratch" / "return_improvement_v12" / f"priority_{stamp}")
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[V12-PRIO] stage={args.stage} out={out_dir}", flush=True)

    summary: Dict[str, Any] = {
        "shadow_only": True,
        "live_promotion_blocked": True,
        "stage": args.stage,
        "execution_status": {},
        "data_status": {},
        "acceptance_status": {
            "live_promotion": "BLOCKED",
            "b1_defer_cap_eq_to_prev_blanket": "REJECTED_DO_NOT_PROMOTE",
        },
    }

    ctx: Optional[Dict[str, Any]] = None
    if args.stage in ("ci78", "capacity216", "all"):
        ctx = _load_shared_context()

    if args.stage in ("audit", "all"):
        s_syms = set(ctx["panel"].symbols) if ctx is not None else None
        r_aud = run_local_data_audit(out_dir, strict_76_symbols=s_syms)
        summary["local_data_audit"] = r_aud
        summary["data_status"].update(r_aud["data_status"])
        summary["execution_status"]["local_data_audit"] = "PASS"
        print(f"  [V12-AUDIT] etf8={r_aud['etf_8_present_count']}/8 fx5={r_aud['spot_fx_5_present_count']}/5 delist11={r_aud['eval_delisted_11_present_count']}/11 008400_in_76={r_aud['anomaly_008400']['in_strict_76']}", flush=True)

    if args.stage in ("ci78", "all") and ctx is not None:
        r_ci = run_ci78_complete(ctx, out_dir)
        summary["ci78"] = r_ci
        summary["execution_status"]["strategy_trials_complete_78_cis"] = r_ci["status"]
        print(f"  [V12-CI78-DONE] {r_ci}", flush=True)

    if args.stage in ("capacity216", "all") and ctx is not None:
        r_cap = run_capacity_162_plus_54(ctx, out_dir)
        summary["capacity216"] = r_cap
        summary["execution_status"]["capacity_actual_162_plus_54"] = r_cap["status"]
        print(f"  [V12-CAP-DONE] {r_cap}", flush=True)

    summary["elapsed_sec"] = round(time.time() - t0, 1)
    (out_dir / "v12_priority_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "schedule_sha256": file_sha256(DEFAULT_SCHEDULE),
        "annual_rules_sha256": file_sha256(DEFAULT_REVIEW_DIR / "annual.csv"),
        "v7_trials_sha256": file_sha256(DEFAULT_V7_TRIALS),
        "artifacts": {p.name: file_sha256(p) for p in sorted(out_dir.iterdir()) if p.is_file()},
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V12-PRIO] DONE in {summary['elapsed_sec']}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
