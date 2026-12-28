"""
scripts/run_p1_base20_ranker_horizon_ab.py — Priority 1 Controlled A/B (SHADOW_ONLY).

Strictly fixes features to `BASE20_FEATURES` (NO macro expansion, honoring Exp 1 lesson)
and tests:
  1. `CatBoostRanker(YetiRank)` 20d / 40d / 60d single horizons
  2. `XGBRanker(rank:pairwise)` float Sharpe target at 20d / 40d
  3. 50/50 Cross-Sectional z-score blend of `CatBoostRanker + XGBRanker`
  4. Multi-horizon (`20d+40d`, `20d+40d+60d`) ensembles with causal EMA (`alpha=0.50` / `0.35`)

Uses exact Exp 6 `W10_K26_V35` harness, `fwd_end_date < test_start` strict purge,
`1.5x` cost stress, and `2,000` block bootstrap `delta_SR` vs `ENGINE_RAW`,
`ENGINE_RANKPCT_ONLY`, and `ENG65_CAT20_EMA05`.
Outputs: benchmarks/p1_base20_ranker_horizon_ab.json
"""

from __future__ import annotations

import json
import math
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

from scripts.run_longterm_return_opt_ab import (
    MARKETS_5,
    OOS_START,
    VOL_CAPS_35,
    _build_score_map,
    _paired_dsr,
    _run_sat_with_telemetry,
)
from scripts.run_nextgen_exp1_ranker_macro import _build_enriched_panel
from scripts.run_nextgen_exp6_combo_ablation import ControlledComboBacktester
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    MISSING_US_DELISTED_PARQUETS,
    SAT_END,
    SAT_START_FULL,
    _load_shared_stock_panel,
)
from src.pipeline.nextgen_ranker_scorer import BASE20_FEATURES
from src.risk.barbell_drift_trim import smooth_score_panel_ema

CACHE_PATH = REPO_ROOT / "data" / "cache" / "p1_base20_ranker_horizon_oos.parquet"
OUT_JSON = BENCH_DIR / "p1_base20_ranker_horizon_ab.json"


def _zscore_arr(vals: np.ndarray) -> np.ndarray:
    a = np.nan_to_num(np.asarray(vals, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    if len(a) < 2:
        return np.zeros_like(a)
    sd = float(np.std(a))
    if not math.isfinite(sd) or sd <= 1e-12:
        return np.zeros_like(a)
    return (a - float(np.mean(a))) / sd


def _train_model_oos(
    full: pd.DataFrame,
    sample_dates: List[pd.Timestamp],
    feat_cols: List[str],
    *,
    model_kind: str,  # "cat_yetirank" | "xgb_pairwise"
    h_steps: int,
    sample_step: int = 5,
) -> pd.DataFrame:
    import catboost as cb
    import xgboost as xgb
    from sklearn.preprocessing import StandardScaler

    h_days = int(h_steps) * int(sample_step)
    fwd_map = {sample_dates[k]: sample_dates[k + h_steps] for k in range(len(sample_dates) - h_steps)}
    df = full.sort_values(["symbol", "date"]).copy()
    df["fwd_ret"] = df.groupby("symbol")["close_krw"].shift(-h_steps) / df["close_krw"] - 1.0
    df["fwd_end_date"] = df["date"].map(fwd_map)
    df["target"] = (df["fwd_ret"] / (df["vol_20d"] * math.sqrt(h_days))).clip(
        -5.0 * math.sqrt(h_days), 5.0 * math.sqrt(h_days)
    )
    df = df.dropna(subset=["fwd_ret", "fwd_end_date", "target"]).sort_values(["date", "symbol"]).reset_index(drop=True)

    oos_parts: List[pd.DataFrame] = []
    for yr in range(2006, 2026, 2):
        ts = pd.Timestamp(f"{yr}-01-01")
        te_end = pd.Timestamp(f"{yr + 2}-01-01")
        tr = df[df["fwd_end_date"] < ts].copy()
        te = df[(df["date"] >= ts) & (df["date"] < te_end)].copy()
        if len(tr) < 1500 or len(te) < 200:
            continue
        assert pd.Timestamp(tr["fwd_end_date"].max()) < ts
        tr = tr[tr.groupby("date")["symbol"].transform("count") >= 20].sort_values(["date", "symbol"]).reset_index(drop=True)
        te = te.sort_values(["date", "symbol"]).reset_index(drop=True)

        sc = StandardScaler()
        x_tr = np.nan_to_num(sc.fit_transform(tr[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)), 0.0)
        x_te = np.nan_to_num(sc.transform(te[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)), 0.0)
        y_tr = tr["target"].to_numpy(dtype=np.float64)
        d_tr = tr["date"].to_numpy()
        gids, group_sizes = np.unique(d_tr, return_counts=True)
        gid_codes = pd.factorize(d_tr, sort=True)[0].astype(np.int32)
        _ = gids

        max_dt = tr["date"].max()
        age_d = (max_dt - tr["date"]).dt.days.clip(lower=0).to_numpy(dtype=np.float64)
        sw = np.where(y_tr > 0.05, 1.50, 1.0) * np.maximum(0.50, np.exp(-np.log(2.0) * age_d / 756.0))
        row_gw = pd.Series(sw).groupby(pd.Series(d_tr), sort=True).transform("mean").to_numpy(dtype=np.float64)
        grp_gw = pd.Series(sw).groupby(pd.Series(d_tr), sort=True).mean().to_numpy(dtype=np.float64)

        if model_kind == "cat_yetirank":
            pct = pd.Series(y_tr).groupby(pd.Series(d_tr), sort=True).rank(pct=True, method="average").to_numpy(dtype=np.float64)
            y_cb = np.floor(np.nan_to_num(pct, nan=0.5) * 5).clip(0, 4).astype(np.int32).astype(np.float64) / 4.0
            mdl = cb.CatBoostRanker(
                iterations=150,
                depth=4,
                learning_rate=0.05,
                loss_function="YetiRank",
                random_seed=42,
                thread_count=4,
                verbose=False,
            )
            mdl.fit(
                cb.Pool(pd.DataFrame(x_tr, columns=feat_cols), y_cb, group_id=gid_codes, group_weight=row_gw),
                verbose=False,
            )
            pred = mdl.predict(pd.DataFrame(x_te, columns=feat_cols))
        elif model_kind == "xgb_pairwise":
            # Shift target non-negative per group? XGB rank:pairwise works cleanly with float targets directly
            mdl = xgb.XGBRanker(
                objective="rank:pairwise",
                n_estimators=160,
                max_depth=4,
                learning_rate=0.05,
                subsample=0.80,
                colsample_bytree=0.80,
                reg_alpha=0.5,
                reg_lambda=2.0,
                random_state=42,
                n_jobs=4,
                tree_method="hist",
            )
            mdl.fit(x_tr, y_tr, group=group_sizes, sample_weight=grp_gw)
            pred = mdl.predict(x_te)
        else:
            raise ValueError(f"Unknown model_kind: {model_kind}")

        out_te = te[["date", "symbol"]].copy()
        out_te["raw_pred"] = np.asarray(pred, dtype=np.float64)
        out_te["z_pred"] = out_te.groupby("date")["raw_pred"].transform(lambda s: _zscore_arr(s.to_numpy(dtype=np.float64)))
        oos_parts.append(out_te[["date", "symbol", "z_pred"]])

    return pd.concat(oos_parts, ignore_index=True).sort_values(["date", "symbol"]).reset_index(drop=True)


def _rank_ic(oos: pd.DataFrame, col: str, fwd_col: str = "fwd_ret_20") -> float:
    ics = []
    for _, grp in oos.groupby("date"):
        sub = grp[[col, fwd_col]].dropna()
        if len(sub) >= 20:
            c = sub[col].corr(sub[fwd_col], method="spearman")
            if np.isfinite(c):
                ics.append(float(c))
    return float(np.mean(ics)) if ics else float("nan")


def main() -> int:
    t0 = time.monotonic()
    print("\n=== PRIORITY 1: Base20 Fixed CatBoost+XGBRanker & Multi-Horizon (20/40/60d) A/B ===", flush=True)
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    feat_cols = list(BASE20_FEATURES)

    if CACHE_PATH.exists():
        print(f"  Loading cached OOS scores: {CACHE_PATH}", flush=True)
        oos = pd.read_parquet(CACHE_PATH)
    else:
        print("  Building panel & running purged walk-forward training (2006~2026)...", flush=True)
        full, sample_dates = _build_enriched_panel(panel, sample_step=5)
        # Attach forward 20d return strictly for IC diagnostics
        d_df = full[["date", "symbol", "close_krw"]].sort_values(["symbol", "date"]).copy()
        d_df["fwd_ret_20"] = d_df.groupby("symbol")["close_krw"].shift(-4) / d_df["close_krw"] - 1.0
        oos_base = d_df[d_df["date"] >= pd.Timestamp(OOS_START)][["date", "symbol", "fwd_ret_20"]].copy()

        runs = (
            ("z_cat20", "cat_yetirank", 4),
            ("z_cat40", "cat_yetirank", 8),
            ("z_cat60", "cat_yetirank", 12),
            ("z_xgb20", "xgb_pairwise", 4),
            ("z_xgb40", "xgb_pairwise", 8),
        )
        oos = oos_base.sort_values(["date", "symbol"]).reset_index(drop=True)
        for col_name, kind, h_steps in runs:
            t_m = time.monotonic()
            part = _train_model_oos(full, sample_dates, feat_cols, model_kind=kind, h_steps=h_steps, sample_step=5)
            part = part.rename(columns={"z_pred": col_name})
            oos = oos.merge(part, on=["date", "symbol"], how="left")
            print(f"    trained {col_name} ({kind}, h={h_steps*5}d) rows={len(part)} ic20={_rank_ic(oos, col_name):+.4f} ({time.monotonic()-t_m:.1f}s)", flush=True)

        oos.to_parquet(CACHE_PATH, index=False)

    # Construct strictly cross-sectional standardized blends & causal EMA smoothings
    def _add_blend(name: str, cols_weights: List[tuple[str, float]]) -> None:
        acc = pd.Series(0.0, index=oos.index)
        wsum = sum(w for _, w in cols_weights)
        for c, w in cols_weights:
            acc = acc + (w / wsum) * oos[c].fillna(0.0)
        oos[name] = acc.groupby(oos["date"]).transform(lambda s: _zscore_arr(s.to_numpy(dtype=np.float64)))

    _add_blend("z_cat20_xgb20", [("z_cat20", 0.5), ("z_xgb20", 0.5)])
    _add_blend("z_cat_mh20_40", [("z_cat20", 0.5), ("z_cat40", 0.5)])
    _add_blend("z_cat_mh20_40_60", [("z_cat20", 0.45), ("z_cat40", 0.35), ("z_cat60", 0.20)])
    _add_blend("z_ens_cx_20_40", [("z_cat20", 0.30), ("z_xgb20", 0.25), ("z_cat40", 0.25), ("z_xgb40", 0.20)])
    _add_blend("z_ens_cx_20_40_60", [("z_cat20", 0.25), ("z_xgb20", 0.20), ("z_cat40", 0.20), ("z_xgb40", 0.15), ("z_cat60", 0.20)])

    for base_col in ("z_cat20", "z_xgb20", "z_cat20_xgb20", "z_cat40", "z_cat60", "z_cat_mh20_40", "z_cat_mh20_40_60", "z_ens_cx_20_40", "z_ens_cx_20_40_60"):
        oos[f"{base_col}_ema05"] = smooth_score_panel_ema(oos, base_col, alpha=0.50)
    oos["z_ens_cx_20_40_ema035"] = smooth_score_panel_ema(oos, "z_ens_cx_20_40", alpha=0.35)
    oos["z_cat_mh20_40_ema035"] = smooth_score_panel_ema(oos, "z_cat_mh20_40", alpha=0.35)

    ic_diag = {c: round(_rank_ic(oos, c), 4) for c in [
        "z_cat20", "z_cat40", "z_cat60", "z_xgb20", "z_xgb40",
        "z_cat20_xgb20", "z_cat_mh20_40", "z_cat_mh20_40_60", "z_ens_cx_20_40",
        "z_cat20_ema05", "z_cat20_xgb20_ema05", "z_ens_cx_20_40_ema05", "z_ens_cx_20_40_ema035",
    ]}
    print("  Signal Rank IC (vs 20d):", ic_diag, flush=True)

    # Exact Exp 6 backtest ladder (bit-parity with ControlledComboBacktester)
    shared_cache: Dict[str, Any] = {}
    eng_cache: Dict[pd.Timestamp, Dict[str, float]] = {}
    variants = [
        ("ENGINE_RAW", None, 0.0, False),
        ("ENGINE_RANKPCT_ONLY", None, 0.0, True),
        ("ENG65_CAT20_EMA05", "z_cat20_ema05", 0.35, True),
        ("ENG65_XGB20_EMA05", "z_xgb20_ema05", 0.35, True),
        ("ENG65_CAT20_XGB20_EMA05", "z_cat20_xgb20_ema05", 0.35, True),
        ("ENG65_CAT40_EMA05", "z_cat40_ema05", 0.35, True),
        ("ENG65_CAT60_EMA05", "z_cat60_ema05", 0.35, True),
        ("ENG65_CAT_MH20_40_EMA05", "z_cat_mh20_40_ema05", 0.35, True),
        ("ENG65_CAT_MH20_40_EMA035", "z_cat_mh20_40_ema035", 0.35, True),
        ("ENG65_CAT_MH20_40_60_EMA05", "z_cat_mh20_40_60_ema05", 0.35, True),
        ("ENG65_ENS_CX_20_40_EMA05", "z_ens_cx_20_40_ema05", 0.35, True),
        ("ENG65_ENS_CX_20_40_EMA035", "z_ens_cx_20_40_ema035", 0.35, True),
        ("ENG65_ENS_CX_20_40_60_EMA05", "z_ens_cx_20_40_60_ema05", 0.35, True),
    ]

    rets_15x: Dict[str, pd.Series] = {}
    rows: List[Dict[str, Any]] = []
    for label, col_name, ml_w, use_rankpct in variants:
        if col_name is not None:
            dts, mps = _build_score_map(oos, col_name)
        else:
            dts, mps = [], []
        bt = ControlledComboBacktester(
            pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
            initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
            top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
            regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
            force_rankpct=use_rankpct,
            blend_ml_dates=dts, blend_ml_maps=mps, blend_ml_weight=ml_w,
            krx_mode="none", krx_weight=0.0,
            engine_score_cache=eng_cache, shared_cache=shared_cache,
        )
        bt._panel = panel
        res = _run_sat_with_telemetry(bt, start_date=OOS_START, end_date=SAT_END)
        r15 = res["_r15"]
        rets_15x[label] = r15
        row: Dict[str, Any] = {
            "variant": label,
            "cagr_1x_pct": round(float(res["metrics"]["cagr_pct"]), 2),
            "sharpe_1x": round(float(res["metrics"]["sharpe"]), 2),
            "cagr_15x_pct": round(float(res["metrics_15"]["cagr_pct"]), 2),
            "sharpe_15x": round(float(res["metrics_15"]["sharpe"]), 2),
            "mdd_pct": round(float(res["metrics"]["mdd_pct"]), 2),
            "turnover_ann": round(float(res["turnover_ann"]), 2),
            "friction_bps": round(float(res["total_friction_bps"]), 1),
        }
        rows.append(row)

    for row in rows:
        lbl = row["variant"]
        if lbl != "ENGINE_RAW":
            row["dsr_vs_raw"] = _paired_dsr(rets_15x[lbl], rets_15x["ENGINE_RAW"])
        if lbl != "ENGINE_RANKPCT_ONLY":
            row["dsr_vs_pct"] = _paired_dsr(rets_15x[lbl], rets_15x["ENGINE_RANKPCT_ONLY"])
        if lbl != "ENG65_CAT20_EMA05":
            row["dsr_vs_cat20_ema05"] = _paired_dsr(rets_15x[lbl], rets_15x["ENG65_CAT20_EMA05"])
        p_raw = row.get("dsr_vs_raw", {}).get("prob_diff_gt_0", float("nan"))
        p_cat = row.get("dsr_vs_cat20_ema05", {}).get("prob_diff_gt_0", float("nan"))
        print(
            f"  [{lbl:28s}] 1x {row['cagr_1x_pct']:5.2f}%/{row['sharpe_1x']:.2f} "
            f"| 1.5x {row['cagr_15x_pct']:5.2f}%/{row['sharpe_15x']:.2f} "
            f"| MDD {row['mdd_pct']:6.2f}% | Turn {row['turnover_ann']:5.2f}x | Fric {row['friction_bps']:7.1f} "
            f"| p>RAW {p_raw:.3f} | p>CAT20 {p_cat:.3f}",
            flush=True,
        )

    out = {
        "experiment": "PRIORITY_1_BASE20_RANKER_AND_MULTI_HORIZON_AB",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "survivorship_note": f"Missing {len(MISSING_US_DELISTED_PARQUETS)} US delisted parquets; local 89 cached equities.",
        "feature_set": feat_cols,
        "signal_rank_ic_20d": ic_diag,
        "results": rows,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
