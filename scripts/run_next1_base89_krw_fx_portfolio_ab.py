"""
scripts/run_next1_base89_krw_fx_portfolio_ab.py — Item 1: BASE_89_KRW_FX Real Portfolio A/B (SHADOW_ONLY).

Tests whether Item 2's Rank IC lift (`A_BASE_89_LOCAL +0.0332` -> `B_BASE_89_KRW_FX +0.0404`,
Top-Bot Spread `+0.187% -> +0.592%`) translates into real `1.5x` cost-stress portfolio alpha
over 2006-01 ~ 2026-08 (purged expanding walk-forward folds, `fwd_end_date < test_start`),
with strict anti-USD-tilt controls:
  1. `A_LOCAL`            : local-currency features & local-currency 20d vol-scaled target (paired baseline)
  2. `B_KRW_TGT`          : exact Item 2 spec — local features & KRW-converted target
  3. `C_KRW_FEAT_TGT`     : both features & target computed in KRW
  4. `D_KRW_TGT_WITHIN_Z` : `B_KRW_TGT` predictions z-scored within US and within KRX separately
                            (eliminates USD/KRW regime tilting across markets!)

Evaluates every variant through:
  - Rank IC / ICIR / Top-Bot Decile Spread (overall + US + KRX)
  - `SAT_BASE` (`ENG65_CAT35_EMA05`, `1.5x` cost) + `US/KRX` weight audit + FX-stripped return check
  - `SAT_SLSQP_TAX22_HARD10` (`1.5x` cost)
  - `TRI_50_15_35` (`Core DYNFIN_200` + `LF_TSMOM` + `Sat`, `1.5x` cost)
  - Subperiods (`2006-2015` vs `2016-2026`), `KRW` weak vs strong year split, block bootstrap (2,000 / 21)

Outputs: benchmarks/next1_base89_krw_fx_portfolio_ab.json
"""

from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.evaluate_phase3_promotion_gates import _block_bootstrap_sharpe_diff_ci
from scripts.run_longterm_return_opt_ab import (
    MARKETS_5,
    OOS_START,
    VOL_CAPS_35,
    _build_score_map,
    _paired_dsr,
    _run_sat_with_telemetry,
)
from scripts.run_nextgen_exp6_combo_ablation import (
    ControlledComboBacktester,
    _blend_3way,
    _build_lf_tsmom_from_helper,
)
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    SAT_END,
    SAT_START_FULL,
    _build_core_backtester,
    _load_shared_stock_panel,
    _load_verified_core_configs,
    _series_metrics,
)
from scripts.run_slsqp_tax22_loso_and_aftertax import AuditedSLSQPBacktester
from src.pipeline.nextgen_ranker_scorer import BASE20_FEATURES, _compute_symbol_base20_features
from src.risk.barbell_drift_trim import smooth_score_panel_ema

CACHE_30Y = REPO_ROOT / "data" / "cache" / "historical_30yr"
BASE_UNI_DIR = REPO_ROOT / "data" / "cache" / "stock_universe_30yr"
OUT_JSON = BENCH_DIR / "next1_base89_krw_fx_portfolio_ab.json"


def _zscore_arr(vals: np.ndarray) -> np.ndarray:
    a = np.asarray(vals, dtype=np.float64)
    m = np.isfinite(a)
    if int(np.sum(m)) < 2:
        return np.zeros_like(a)
    mu = float(np.mean(a[m]))
    sd = float(np.std(a[m]))
    if not math.isfinite(sd) or sd <= 1e-12:
        return np.zeros_like(a)
    return np.where(m, (a - mu) / sd, 0.0)


def _load_usdkrw_series() -> pd.Series:
    mac = pd.read_parquet(CACHE_30Y / "macro_extended_series.parquet").sort_index()
    mac.index = pd.to_datetime(mac.index).normalize()
    s = pd.to_numeric(mac["usdkrw"], errors="coerce").mask(lambda x: x <= 0.0, np.nan).dropna()
    return s[~s.index.duplicated(keep="last")].sort_index()


def _infer_symbol_from_stem(stem: str) -> Tuple[str, bool]:
    su = stem.upper()
    if su.startswith("KOSPI_") or su.startswith("KOSDAQ_"):
        return stem.split("_", 1)[1], True
    return stem, False


def _build_base89_panel_features(usdkrw: pd.Series, *, use_krw_for_features: bool) -> pd.DataFrame:
    """Build causal 5-day sampled BASE20 panel over `stock_universe_30yr` (2000-01 ~ 2026-08)."""
    end_ts = pd.Timestamp(SAT_END)
    fx_df = usdkrw.rename("usdkrw").reset_index()
    fx_df.columns = ["date", "usdkrw"]
    fx_df = fx_df.sort_values("date")

    per_sym: List[pd.DataFrame] = []
    date_counts: Dict[pd.Timestamp, int] = {}
    for p in sorted(BASE_UNI_DIR.glob("*.parquet")):
        stem = p.stem
        if stem.upper().startswith("FX_") or "fx_rates" in stem.lower():
            continue
        sym, is_krx = _infer_symbol_from_stem(stem)
        try:
            raw_df = pd.read_parquet(p)
        except Exception:
            continue
        if raw_df is None or raw_df.empty:
            continue
        df = raw_df.copy()
        df.index = pd.to_datetime(df.index).normalize()
        df = df[~df.index.duplicated(keep="last")].sort_index()

        # Sanitize negative legacy adjusted closes (e.g., 000660 2000-2002)
        c_col = "Close" if "Close" in df.columns else ("close" if "close" in df.columns else None)
        if c_col is not None:
            df[c_col] = pd.to_numeric(df[c_col], errors="coerce").mask(lambda x: x <= 0.0, np.nan)
        if use_krw_for_features and not is_krx and c_col is not None:
            fx_al = usdkrw.reindex(df.index, method="ffill")
            for col in ("Open", "High", "Low", "Close", "Adj Close", "open", "high", "low", "close"):
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors="coerce") * fx_al

        feat = _compute_symbol_base20_features(df, sym, is_krx=is_krx, end_ts=end_ts)
        if feat.empty:
            continue
        feat = feat[feat["date"] >= pd.Timestamp("2000-01-01")].copy()
        if len(feat) < 250:
            continue
        feat["is_krx_flag"] = 1 if is_krx else 0
        per_sym.append(feat)
        for dt in feat["date"]:
            date_counts[dt] = date_counts.get(dt, 0) + 1

    valid_dates = sorted(dt for dt, cnt in date_counts.items() if cnt >= 25)
    sample_dates = valid_dates[::5]
    grid = pd.DataFrame({"date": pd.DatetimeIndex(sample_dates)})
    rows: List[pd.DataFrame] = []
    for raw in per_sym:
        al = pd.merge_asof(grid, raw.sort_values("date"), on="date", direction="backward", tolerance=pd.Timedelta(days=4))
        al = pd.merge_asof(al.sort_values("date"), fx_df, on="date", direction="backward")
        is_krx = int(raw["is_krx_flag"].iloc[0]) == 1
        # If features were already converted to KRW for US, close_loc is already in KRW
        if use_krw_for_features or is_krx:
            al["px_krw"] = al["close_loc"]
            al["px_loc"] = al["close_loc"] / al["usdkrw"].ffill() if (not is_krx) else al["close_loc"]
        else:
            al["px_loc"] = al["close_loc"]
            al["px_krw"] = al["close_loc"] * al["usdkrw"].ffill()
        al = al.drop(columns=["usdkrw"])
        rows.append(al)

    full = (
        pd.concat(rows, ignore_index=True)
        .dropna(subset=["px_loc", "px_krw", "mom_12_1", "px_sma200", "vol_20d"])
        .sort_values(["symbol", "date"])
        .reset_index(drop=True)
    )
    fwd_map = {sample_dates[k]: sample_dates[k + 4] for k in range(len(sample_dates) - 4)}
    full["fwd_ret_loc"] = full.groupby("symbol")["px_loc"].shift(-4) / full["px_loc"] - 1.0
    full["fwd_ret_krw"] = full.groupby("symbol")["px_krw"].shift(-4) / full["px_krw"] - 1.0
    full["fwd_end_date"] = full["date"].map(fwd_map)
    full = full.dropna(subset=["fwd_ret_loc", "fwd_ret_krw", "fwd_end_date"]).sort_values(["date", "symbol"]).reset_index(drop=True)
    return full


def _train_purged_oos(full: pd.DataFrame, *, use_krw_target: bool, label: str) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    import catboost as cb
    from sklearn.preprocessing import StandardScaler

    feat_cols = list(BASE20_FEATURES)
    df = full.copy()
    fwd_col = "fwd_ret_krw" if use_krw_target else "fwd_ret_loc"
    df["target"] = (df[fwd_col] / (df["vol_20d"] * math.sqrt(20.0))).clip(-20.0, 20.0)
    df = df.dropna(subset=["target"]).sort_values(["date", "symbol"]).reset_index(drop=True)

    oos_parts: List[pd.DataFrame] = []
    # Expanding 2-year walk-forward OOS folds: 2006 ~ 2026
    for yr in range(2006, 2027, 2):
        ts = pd.Timestamp(f"{yr}-01-01")
        te_end = pd.Timestamp(f"{yr + 2}-01-01")
        tr = df[df["fwd_end_date"] < ts].copy()
        te = df[(df["date"] >= ts) & (df["date"] < te_end)].copy()
        if len(tr) < 1500 or len(te) < 100:
            continue
        assert pd.Timestamp(tr["fwd_end_date"].max()) < ts
        tr = tr[tr.groupby("date")["symbol"].transform("count") >= 25].sort_values(["date", "symbol"]).reset_index(drop=True)
        sc = StandardScaler()
        x_tr = np.nan_to_num(sc.fit_transform(tr[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)), 0.0)
        x_te = np.nan_to_num(sc.transform(te[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)), 0.0)
        y_tr = tr["target"].to_numpy(dtype=np.float64)
        d_tr = tr["date"].to_numpy()
        gids = pd.factorize(d_tr, sort=True)[0].astype(np.int32)
        pct = pd.Series(y_tr).groupby(pd.Series(d_tr), sort=True).rank(pct=True).to_numpy(dtype=np.float64)
        y_cb = np.floor(np.nan_to_num(pct, nan=0.5) * 5).clip(0, 4).astype(np.float64) / 4.0
        mdl = cb.CatBoostRanker(iterations=120, depth=4, learning_rate=0.05, loss_function="YetiRank", random_seed=42, thread_count=4, verbose=False)
        mdl.fit(cb.Pool(pd.DataFrame(x_tr, columns=feat_cols), y_cb, group_id=gids), verbose=False)
        t_out = te[["date", "symbol", "is_krx_flag", "fwd_ret_loc", "fwd_ret_krw"]].copy()
        t_out["raw_pred"] = mdl.predict(pd.DataFrame(x_te, columns=feat_cols))
        oos_parts.append(t_out)

    oos = pd.concat(oos_parts, ignore_index=True).sort_values(["date", "symbol"]).reset_index(drop=True)
    # Cross-sectional z-score per date (matches `z_base20` convention)
    oos["z_score"] = oos.groupby("date")["raw_pred"].transform(lambda s: pd.Series(_zscore_arr(s.to_numpy()), index=s.index))
    stats = _oos_ic_stats(oos, "z_score", "fwd_ret_krw")
    stats_loc = _oos_ic_stats(oos, "z_score", "fwd_ret_loc")
    print(
        f"  [OOS {label:18s}] dates={stats['oos_dates']} syms={oos['symbol'].nunique()} | "
        f"KRW IC={stats['rank_ic_20d']:+.4f} (ICIR {stats['icir_20d']:+.4f}, Spr {stats['top_bot_spread_pct']:+.3f}%) | "
        f"LOC IC={stats_loc['rank_ic_20d']:+.4f} | US={stats['us_ic']:+.4f} KRX={stats['krx_ic']:+.4f}",
        flush=True,
    )
    return oos, {"eval_krw_ret": stats, "eval_loc_ret": stats_loc}


def _oos_ic_stats(oos: pd.DataFrame, score_col: str, ret_col: str) -> Dict[str, Any]:
    ics, spreads, us_ics, krx_ics = [], [], [], []
    for _, grp in oos.groupby("date"):
        if len(grp) < 25:
            continue
        c = grp[score_col].corr(grp[ret_col], method="spearman")
        if np.isfinite(c):
            ics.append(float(c))
        qh, ql = grp[score_col].quantile(0.90), grp[score_col].quantile(0.10)
        spreads.append(float(grp.loc[grp[score_col] >= qh, ret_col].mean() - grp.loc[grp[score_col] <= ql, ret_col].mean()))
        g_us = grp[grp["is_krx_flag"] == 0]
        g_kr = grp[grp["is_krx_flag"] == 1]
        if len(g_us) >= 10:
            cu = g_us[score_col].corr(g_us[ret_col], method="spearman")
            if np.isfinite(cu):
                us_ics.append(float(cu))
        if len(g_kr) >= 10:
            ck = g_kr[score_col].corr(g_kr[ret_col], method="spearman")
            if np.isfinite(ck):
                krx_ics.append(float(ck))
    mu = float(np.mean(ics)) if ics else 0.0
    sd = float(np.std(ics, ddof=1)) if len(ics) > 1 else 1e-12
    return {
        "oos_dates": len(ics),
        "rank_ic_20d": round(mu, 4),
        "icir_20d": round(mu / max(sd, 1e-12), 4),
        "top_bot_spread_pct": round(float(np.mean(spreads)) * 100.0, 3) if spreads else 0.0,
        "us_ic": round(float(np.mean(us_ics)), 4) if us_ics else 0.0,
        "krx_ic": round(float(np.mean(krx_ics)), 4) if krx_ics else 0.0,
    }


class WeightAuditSLSQPBacktester(AuditedSLSQPBacktester):
    """Records executed US vs KRX gross weights on every rebalance date."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.us_w_hist: List[float] = []
        self.krx_w_hist: List[float] = []

    def allocate_portfolio(self, *args, **kwargs):
        tgt_w, exec_w, turnover, f_bps = super().allocate_portfolio(*args, **kwargs)
        us_w = sum(v for k, v in exec_w.items() if v > 0.0 and not (k.isdigit() or k.endswith((".KS", ".KQ"))))
        kr_w = sum(v for k, v in exec_w.items() if v > 0.0 and (k.isdigit() or k.endswith((".KS", ".KQ"))))
        self.us_w_hist.append(float(us_w))
        self.krx_w_hist.append(float(kr_w))
        return tgt_w, exec_w, turnover, f_bps


class WeightAuditBaseBacktester(ControlledComboBacktester):
    """Records executed US vs KRX gross weights on every rebalance date (base path)."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.us_w_hist: List[float] = []
        self.krx_w_hist: List[float] = []

    def allocate_portfolio(self, *args, **kwargs):
        tgt_w, exec_w, turnover, f_bps = super().allocate_portfolio(*args, **kwargs)
        us_w = sum(v for k, v in exec_w.items() if v > 0.0 and not (k.isdigit() or k.endswith((".KS", ".KQ"))))
        kr_w = sum(v for k, v in exec_w.items() if v > 0.0 and (k.isdigit() or k.endswith((".KS", ".KQ"))))
        self.us_w_hist.append(float(us_w))
        self.krx_w_hist.append(float(kr_w))
        return tgt_w, exec_w, turnover, f_bps


def _fx_regime_split(ret: pd.Series, fx_ret: pd.Series) -> Dict[str, Any]:
    common = ret.index.intersection(fx_ret.index)
    r = ret.loc[common]
    fr = fx_ret.loc[common]
    ann_r = (1.0 + r).groupby(r.index.year).prod() - 1.0
    ann_fx = (1.0 + fr).groupby(fr.index.year).prod() - 1.0
    wk_yrs = ann_fx[ann_fx > 0.0].index
    st_yrs = ann_fx[ann_fx <= 0.0].index
    return {
        "krw_weak_years_mean_pct": round(float(ann_r.loc[wk_yrs].mean()) * 100.0, 2) if len(wk_yrs) else None,
        "krw_weak_years_n": int(len(wk_yrs)),
        "krw_strong_years_mean_pct": round(float(ann_r.loc[st_yrs].mean()) * 100.0, 2) if len(st_yrs) else None,
        "krw_strong_years_n": int(len(st_yrs)),
    }


def _sub_cagr_sr(ret: pd.Series, start: str, end: str, rf_ann: float = 0.02) -> Dict[str, float]:
    r = ret.loc[(ret.index >= start) & (ret.index <= end)].dropna()
    ny = len(r) / 252.0
    cagr = (float((1.0 + r).prod()) ** (1.0 / ny) - 1.0) * 100.0
    sr = float((r - rf_ann / 252.0).mean() / (float(r.std(ddof=1)) + 1e-12) * np.sqrt(252.0))
    return {"cagr_pct": round(cagr, 2), "sharpe": round(sr, 2)}


def main() -> int:
    t0 = time.monotonic()
    print("\n=== ITEM 1: BASE_89_KRW_FX REAL PORTFOLIO A/B (2006-01 ~ 2026-08, 1.5x COST) ===", flush=True)
    usdkrw = _load_usdkrw_series()
    fx_ret_d = usdkrw.pct_change(fill_method=None).fillna(0.0).clip(-0.15, 0.15)

    print("  [1/3] Building causal BASE_89 feature panels (local vs KRW features)...", flush=True)
    panel_loc = _build_base89_panel_features(usdkrw, use_krw_for_features=False)
    panel_krw_f = _build_base89_panel_features(usdkrw, use_krw_for_features=True)

    print("  [2/3] Training strictly purged expanding OOS CatBoostRanker(base20)...", flush=True)
    oos_a, ic_a = _train_purged_oos(panel_loc, use_krw_target=False, label="A_LOCAL")
    oos_b, ic_b = _train_purged_oos(panel_loc, use_krw_target=True, label="B_KRW_TGT")
    oos_c, ic_c = _train_purged_oos(panel_krw_f, use_krw_target=True, label="C_KRW_FEAT_TGT")

    # Anti-USD-tilt control: z-score B's raw predictions strictly within US and within KRX
    oos_d = oos_b.copy()
    oos_d["z_score"] = oos_d.groupby(["date", "is_krx_flag"])["raw_pred"].transform(
        lambda s: pd.Series(_zscore_arr(s.to_numpy()), index=s.index)
    )
    ic_d = {"eval_krw_ret": _oos_ic_stats(oos_d, "z_score", "fwd_ret_krw"), "eval_loc_ret": _oos_ic_stats(oos_d, "z_score", "fwd_ret_loc")}
    print(
        f"  [OOS {'D_KRW_TGT_WITHIN_Z':18s}] dates={ic_d['eval_krw_ret']['oos_dates']} | "
        f"KRW IC={ic_d['eval_krw_ret']['rank_ic_20d']:+.4f} (ICIR {ic_d['eval_krw_ret']['icir_20d']:+.4f}, Spr {ic_d['eval_krw_ret']['top_bot_spread_pct']:+.3f}%) | "
        f"US={ic_d['eval_krw_ret']['us_ic']:+.4f} KRX={ic_d['eval_krw_ret']['krx_ic']:+.4f}",
        flush=True,
    )

    print("  [3/3] Running real 1.5x backtests (SAT_BASE, SLSQP_TAX22_HARD10, TRI_50_15_35)...", flush=True)
    pipe, stock_panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    cfgs = _load_verified_core_configs()
    bt_core = _build_core_backtester(cfgs["KRW_TR_DYNLEV"], dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0, total_friction_multiplier=1.5)
    core_15 = pd.Series(bt_core.run_simulation().daily_returns).sort_index()
    core_15.index = pd.to_datetime(core_15.index)
    lf_15 = _build_lf_tsmom_from_helper(core_15.index, cost_mult=1.5)

    kdf = pd.read_parquet(CACHE_30Y / "krw_cd91_fred.parquet")
    kdf["date_available"] = pd.to_datetime(kdf["date_available"])
    kr_rf_d = (pd.to_numeric(kdf.sort_values("date_available").set_index("date_available")["krw_cd91"], errors="coerce") / 100.0).clip(0.0, 0.30).reindex(core_15.index, method="ffill").fillna(0.03) / 252.0

    sc: Dict[str, Any] = {}
    ec: Dict[pd.Timestamp, Dict[str, float]] = {}

    variants = [
        ("A_LOCAL", oos_a, ic_a),
        ("B_KRW_TGT", oos_b, ic_b),
        ("C_KRW_FEAT_TGT", oos_c, ic_c),
        ("D_KRW_TGT_WITHIN_Z", oos_d, ic_d),
    ]
    results: Dict[str, Any] = {}
    ref_sat_base: pd.Series | None = None
    ref_sat_slsqp: pd.Series | None = None
    ref_tri_base: pd.Series | None = None
    ref_tri_slsqp: pd.Series | None = None

    for name, oos_df, ic_info in variants:
        od = oos_df.copy()
        od["ema05"] = smooth_score_panel_ema(od, "z_score", alpha=0.50)
        dts, mps = _build_score_map(od, "ema05")

        kw = dict(
            pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
            initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
            top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
            regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
            force_rankpct=True, blend_ml_dates=dts, blend_ml_maps=mps, blend_ml_weight=0.35,
            krx_mode="none", krx_weight=0.0, engine_score_cache=ec, shared_cache=sc,
        )
        bt_b = WeightAuditBaseBacktester(**kw)
        bt_b._panel = stock_panel
        tel_b = _run_sat_with_telemetry(bt_b, start_date=OOS_START, end_date=SAT_END)

        bt_h = WeightAuditSLSQPBacktester(**kw, slsqp_cost_scale=1.0, slsqp_tax_rate=0.22, cap_mode="strict_hard10")
        bt_h._panel = stock_panel
        tel_h = _run_sat_with_telemetry(bt_h, start_date=OOS_START, end_date=SAT_END)

        rb = tel_b["_r15"]
        rh = tel_h["_r15"]
        avg_us_b = float(np.mean(bt_b.us_w_hist)) if bt_b.us_w_hist else 0.0
        avg_kr_b = float(np.mean(bt_b.krx_w_hist)) if bt_b.krx_w_hist else 0.0
        avg_us_h = float(np.mean(bt_h.us_w_hist)) if bt_h.us_w_hist else 0.0
        avg_kr_h = float(np.mean(bt_h.krx_w_hist)) if bt_h.krx_w_hist else 0.0

        # Strip constant average USD spot return (conservative FX-neutralized check)
        fx_al = fx_ret_d.reindex(rb.index).fillna(0.0)
        rb_fxh = (rb - avg_us_b * fx_al).clip(lower=-0.95)
        rh_fxh = (rh - avg_us_h * fx_al).clip(lower=-0.95)

        tri_b = _blend_3way(core_15, lf_15, rb, 0.50, 0.15, 0.35)
        tri_h = _blend_3way(core_15, lf_15, rh, 0.50, 0.15, 0.35)

        if ref_sat_base is None:
            ref_sat_base, ref_sat_slsqp, ref_tri_base, ref_tri_slsqp = rb, rh, tri_b, tri_h

        dsr_sb = _paired_dsr(rb, ref_sat_base) if name != "A_LOCAL" else {}
        dsr_sh = _paired_dsr(rh, ref_sat_slsqp) if name != "A_LOCAL" else {}
        rf_t = kr_rf_d.reindex(tri_b.index).fillna(0.03 / 252.0).to_numpy(dtype=np.float64)
        dsr_tb = _block_bootstrap_sharpe_diff_ci(tri_b.to_numpy(dtype=np.float64), ref_tri_base.to_numpy(dtype=np.float64), rf_daily=rf_t, n_boot=2000, block_len=21, seed=42) if name != "A_LOCAL" else {}
        dsr_th = _block_bootstrap_sharpe_diff_ci(tri_h.to_numpy(dtype=np.float64), ref_tri_slsqp.to_numpy(dtype=np.float64), rf_daily=rf_t, n_boot=2000, block_len=21, seed=42) if name != "A_LOCAL" else {}

        mb, mh = _series_metrics(rb), _series_metrics(rh)
        mbf, mhf = _series_metrics(rb_fxh), _series_metrics(rh_fxh)
        mtb, mth = _series_metrics(tri_b), _series_metrics(tri_h)

        print(
            f"  [{name:18s}] SAT_BASE {mb['cagr_pct']:5.2f}%/SR {mb['sharpe']:.2f}/MDD {mb['mdd_pct']:6.2f}% "
            f"(US {avg_us_b*100:4.1f}% KRX {avg_kr_b*100:4.1f}% | FX-strip {mbf['cagr_pct']:5.2f}%/SR {mbf['sharpe']:.2f}) "
            f"| HARD10 {mh['cagr_pct']:5.2f}%/SR {mh['sharpe']:.2f}/MDD {mh['mdd_pct']:6.2f}% "
            f"(FX-strip {mhf['cagr_pct']:5.2f}%) | TRI_H {mth['cagr_pct']:5.2f}%/SR {mth['sharpe']:.2f} "
            f"| p_sb={dsr_sb.get('prob_diff_gt_0', float('nan')):.3f} p_sh={dsr_sh.get('prob_diff_gt_0', float('nan')):.3f}",
            flush=True,
        )
        results[name] = {
            "ic_stats": ic_info,
            "sat_base": {
                "metrics_15x": mb,
                "fx_stripped_15x": mbf,
                "avg_us_weight_pct": round(avg_us_b * 100.0, 2),
                "avg_krx_weight_pct": round(avg_kr_b * 100.0, 2),
                "turnover_ann": round(float(tel_b["turnover_ann"]), 2),
                "friction_bps": round(float(tel_b["total_friction_bps"]), 1),
                "sub_06_15": _sub_cagr_sr(rb, "2006-01-01", "2015-12-31"),
                "sub_16_26": _sub_cagr_sr(rb, "2016-01-01", "2026-08-31"),
                "fx_regime_split": _fx_regime_split(rb, fx_ret_d),
                "dsr_vs_a_local": dsr_sb,
            },
            "sat_slsqp_tax22_hard10": {
                "metrics_15x": mh,
                "fx_stripped_15x": mhf,
                "avg_us_weight_pct": round(avg_us_h * 100.0, 2),
                "avg_krx_weight_pct": round(avg_kr_h * 100.0, 2),
                "turnover_ann": round(float(tel_h["turnover_ann"]), 2),
                "friction_bps": round(float(tel_h["total_friction_bps"]), 1),
                "sub_06_15": _sub_cagr_sr(rh, "2006-01-01", "2015-12-31"),
                "sub_16_26": _sub_cagr_sr(rh, "2016-01-01", "2026-08-31"),
                "fx_regime_split": _fx_regime_split(rh, fx_ret_d),
                "dsr_vs_a_local": dsr_sh,
            },
            "tri_50_15_35_base": {"metrics_15x": mtb, "dsr_vs_a_local": dsr_tb},
            "tri_50_15_35_hard10": {"metrics_15x": mth, "dsr_vs_a_local": dsr_th},
        }

    out = {
        "experiment": "NEXT1_BASE_89_KRW_FX_REAL_PORTFOLIO_AB",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "survivorship_warning": "89 cached real stocks; 15 US delisted parquets missing.",
        "results": results,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
