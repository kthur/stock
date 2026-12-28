"""
scripts/run_nextgen_exp1_ranker_macro.py — Next-Gen Experiment 1 (SHADOW_ONLY).

Tests adding strictly causal macro/cross-asset interaction features (from real cached
macro_extended_series.parquet), market/sector-neutralized residual momentum, multi-horizon
(20d + 40d + 60d) CatBoostRanker(YetiRank), and causal EMA prediction smoothing inside
HistoricalStockUniverseBacktester (W10_K26_V35, 2006-01 ~ 2026-08, 1.5x cost stress).

Compares against BOTH ENGINE_RAW and prior ENG65_CAT35 (cached priority3a_oos_cache.parquet).
Outputs: benchmarks/nextgen_exp1_ranker_macro.json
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

from scripts.run_longterm_return_opt_ab import (
    MARKETS_5,
    OOS_START,
    VOL_CAPS_35,
    TunableStockBacktester,
    _build_score_map,
    _paired_dsr,
    _run_sat_with_telemetry,
)
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    MISSING_US_DELISTED_PARQUETS,
    SAT_END,
    SAT_START_FULL,
    _cs_zscore,
    _load_shared_stock_panel,
)
from src.backtest.historical_stock_universe_backtester import (
    MultiStockPanel,
    _resolve_causal_fx_rate,
    normalize_market,
)

MACRO_PATH = REPO_ROOT / "data" / "cache" / "historical_30yr" / "macro_extended_series.parquet"
SP500_PATH = REPO_ROOT / "data" / "cache" / "historical_30yr" / "sp500_panel.parquet"
KOSPI_PATH = REPO_ROOT / "data" / "cache" / "historical_30yr" / "kospi_panel.parquet"


def _load_causal_macro_features() -> pd.DataFrame:
    m = pd.read_parquet(MACRO_PATH).sort_index()
    m.index = pd.to_datetime(m.index)
    sp = pd.read_parquet(SP500_PATH).sort_index()
    sp.index = pd.to_datetime(sp.index)
    sp_c = pd.to_numeric(sp["Close"], errors="coerce").reindex(m.index).ffill()
    sox = pd.to_numeric(m["sox"], errors="coerce").ffill()
    vix = pd.to_numeric(m["vix"], errors="coerce").ffill()
    dxy = pd.to_numeric(m["dxy"], errors="coerce").ffill()
    usdkrw = pd.to_numeric(m["usdkrw"], errors="coerce").ffill()
    cg = pd.to_numeric(m["copper_gold_ratio"], errors="coerce").ffill()
    yc = pd.to_numeric(m["yield_curve_10y3m"], errors="coerce").ffill()
    vterm = pd.to_numeric(m["vix_term_ratio"], errors="coerce").ffill()
    tips_nom = pd.to_numeric(m["tips_nom_ratio"], errors="coerce").ffill()

    # Strictly lag by 1 trading day (shift(1)) so features are known prior to bar t open/close
    out = pd.DataFrame({
        "date": m.index,
        "mac_vix_z": ((vix - vix.rolling(120, min_periods=40).mean()) / vix.rolling(120, min_periods=40).std().replace(0, np.nan)).shift(1),
        "mac_vix_chg20": vix.pct_change(20, fill_method=None).shift(1),
        "mac_vix_term": vterm.shift(1),
        "mac_yc_10y3m": yc.shift(1),
        "mac_dxy_ret20": dxy.pct_change(20, fill_method=None).shift(1),
        "mac_usdkrw_ret20": usdkrw.pct_change(20, fill_method=None).shift(1),
        "mac_cg_ret20": cg.pct_change(20, fill_method=None).shift(1),
        "mac_sox_spy_rel20": (sox.pct_change(20, fill_method=None) - sp_c.pct_change(20, fill_method=None)).shift(1),
        "mac_tips_nom_ret20": tips_nom.pct_change(20, fill_method=None).shift(1),
    }).reset_index(drop=True)
    return out


def _build_enriched_panel(panel: MultiStockPanel, sample_step: int = 5) -> Tuple[pd.DataFrame, List[pd.Timestamp]]:
    sym_dates = {
        sym: df.index[pd.to_numeric(df["close"], errors="coerce") > 0.0]
        for sym, df in panel.price_tensor.items()
        if df is not None and len(df) >= 280 and "close" in df.columns
    }
    all_syms = sorted(sym_dates.keys())
    date_counts: Dict[pd.Timestamp, int] = {}
    first_seen: List[pd.Timestamp] = []
    for s in all_syms:
        ix = sym_dates[s]
        if len(ix) == 0:
            continue
        first_seen.append(pd.Timestamp(ix[0]))
        for d in ix:
            ts = pd.Timestamp(d)
            date_counts[ts] = date_counts.get(ts, 0) + 1
    fs_arr = np.sort(np.array(first_seen, dtype="datetime64[ns]"))
    shared = []
    for d in sorted(date_counts.keys()):
        if d < pd.Timestamp(SAT_START_FULL) or d > pd.Timestamp(SAT_END):
            continue
        n_act = int(np.searchsorted(fs_arr, np.datetime64(d), side="right"))
        if n_act >= 20 and date_counts[d] >= max(20, int(0.55 * n_act)):
            shared.append(d)
    sample_dates = shared[::sample_step]
    grid_df = pd.DataFrame({"date": pd.DatetimeIndex(sample_dates)})
    has_fx = bool(panel.fx_matrix is not None and not panel.fx_matrix.empty)

    # Load market benchmarks for causal residual momentum (beta removed!)
    sp_df = pd.read_parquet(SP500_PATH).sort_index()
    sp_df.index = pd.to_datetime(sp_df.index)
    kp_df = pd.read_parquet(KOSPI_PATH).sort_index()
    kp_df.index = pd.to_datetime(kp_df.index)
    sp_r1 = pd.to_numeric(sp_df["Close"], errors="coerce").pct_change(fill_method=None)
    kp_r1 = pd.to_numeric(kp_df["Close"], errors="coerce").pct_change(fill_method=None)
    sp_r20 = pd.to_numeric(sp_df["Close"], errors="coerce").pct_change(20, fill_method=None)
    kp_r20 = pd.to_numeric(kp_df["Close"], errors="coerce").pct_change(20, fill_method=None)
    sp_r60 = pd.to_numeric(sp_df["Close"], errors="coerce").pct_change(60, fill_method=None)
    kp_r60 = pd.to_numeric(kp_df["Close"], errors="coerce").pct_change(60, fill_method=None)

    rows = []
    for sym in all_syms:
        df = panel.price_tensor[sym]
        c = pd.to_numeric(df["close"], errors="coerce").mask(lambda x: x <= 0.0, np.nan)
        if c.notna().sum() < 280:
            continue
        h = pd.to_numeric(df["high"], errors="coerce").mask(c.isna(), np.nan) if "high" in df.columns else c
        low = pd.to_numeric(df["low"], errors="coerce").mask(c.isna(), np.nan) if "low" in df.columns else c
        v = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0) if "volume" in df.columns else pd.Series(0.0, index=df.index)
        r1 = c.pct_change(fill_method=None)
        vol20 = r1.rolling(20, min_periods=15).std().replace(0.0, np.nan)
        vol60 = r1.rolling(60, min_periods=40).std().replace(0.0, np.nan)
        sma20, sma60, sma200 = c.rolling(20, min_periods=15).mean(), c.rolling(60, min_periods=40).mean(), c.rolling(200, min_periods=150).mean()
        hi252, lo252 = c.rolling(252, min_periods=120).max(), c.rolling(252, min_periods=120).min()
        tr = pd.concat([(h - low).abs(), (h - c.shift(1)).abs(), (low - c.shift(1)).abs()], axis=1).max(axis=1)
        delta = c.diff()
        gain = delta.clip(lower=0.0).rolling(14, min_periods=10).mean()
        loss = (-delta.clip(upper=0.0)).rolling(14, min_periods=10).mean().replace(0.0, np.nan)
        rsi14 = 100.0 - 100.0 / (1.0 + gain / loss)
        vol_ma20 = v.rolling(20, min_periods=10).mean().replace(0.0, np.nan)

        mkt = normalize_market(panel.market_map.get(sym, "SP500"))
        is_krx = 1 if mkt in ("KOSPI", "KOSDAQ") else 0
        m_r1 = (kp_r1 if is_krx else sp_r1).reindex(df.index).ffill()
        m_r20 = (kp_r20 if is_krx else sp_r20).reindex(df.index).ffill()
        m_r60 = (kp_r60 if is_krx else sp_r60).reindex(df.index).ffill()
        cov_60 = r1.rolling(60, min_periods=40).cov(m_r1)
        var_m60 = m_r1.rolling(60, min_periods=40).var().replace(0.0, np.nan)
        beta_60 = (cov_60 / var_m60).clip(-0.5, 3.0).fillna(1.0)
        ret20 = c.pct_change(20, fill_method=None)
        ret60 = c.pct_change(60, fill_method=None)
        resid_mom60 = (ret60 - beta_60 * m_r60) / (vol60 * math.sqrt(60.0))
        rel_ret20 = ret20 - m_r20
        sec = str(panel.sector_map.get(sym, "Industrials"))

        raw = pd.DataFrame({
            "date": pd.to_datetime(df.index), "symbol": sym, "sector": sec, "is_krx": is_krx,
            "close_loc": c.to_numpy(dtype=np.float64),
            "ret_1d": r1.to_numpy(dtype=np.float64),
            "ret_5d": c.pct_change(5, fill_method=None).to_numpy(dtype=np.float64),
            "ret_10d": c.pct_change(10, fill_method=None).to_numpy(dtype=np.float64),
            "ret_20d": ret20.to_numpy(dtype=np.float64),
            "ret_60d": ret60.to_numpy(dtype=np.float64),
            "ret_120d": c.pct_change(120, fill_method=None).to_numpy(dtype=np.float64),
            "mom_12_1": (c.shift(21) / c.shift(252) - 1.0).to_numpy(dtype=np.float64),
            "vol_20d": vol20.to_numpy(dtype=np.float64),
            "vol_60d": vol60.to_numpy(dtype=np.float64),
            "vol_ratio": (vol20 / vol60).to_numpy(dtype=np.float64),
            "px_sma20": (c / sma20 - 1.0).to_numpy(dtype=np.float64),
            "px_sma60": (c / sma60 - 1.0).to_numpy(dtype=np.float64),
            "px_sma200": (c / sma200 - 1.0).to_numpy(dtype=np.float64),
            "dd_52w": (c / hi252 - 1.0).to_numpy(dtype=np.float64),
            "pos_52w": ((c - lo252) / (hi252 - lo252).replace(0.0, np.nan)).to_numpy(dtype=np.float64),
            "atr14_pct": (tr.rolling(14, min_periods=10).mean() / c).to_numpy(dtype=np.float64),
            "rsi14": rsi14.to_numpy(dtype=np.float64),
            "vol_surge": (v / vol_ma20).clip(0.0, 10.0).to_numpy(dtype=np.float64),
            "intraday_range": ((h - low) / c).to_numpy(dtype=np.float64),
            "skew_20d": r1.rolling(20, min_periods=15).skew().to_numpy(dtype=np.float64),
            "resid_mom60": resid_mom60.clip(-5.0, 5.0).to_numpy(dtype=np.float64),
            "rel_ret20_mkt": rel_ret20.to_numpy(dtype=np.float64),
            "beta_60": beta_60.to_numpy(dtype=np.float64),
        }).dropna(subset=["close_loc"]).sort_values("date")

        al = pd.merge_asof(grid_df, raw, on="date", direction="backward", tolerance=pd.Timedelta(days=4))
        if has_fx:
            fx_vals = np.array([
                _resolve_causal_fx_rate(panel, sym, pd.Timestamp(dt), base_currency="KRW", allow_same_day=True)
                for dt in al["date"]
            ], dtype=np.float64)
            al["close_krw"] = al["close_loc"].to_numpy(dtype=np.float64) * fx_vals
        else:
            al["close_krw"] = al["close_loc"].to_numpy(dtype=np.float64)
        rows.append(al.drop(columns=["close_loc"]))

    full = pd.concat(rows, ignore_index=True).dropna(subset=["close_krw", "mom_12_1", "px_sma200", "vol_20d"]).sort_values(["date", "symbol"]).reset_index(drop=True)
    # Merge strictly lagged macro features
    mac = _load_causal_macro_features()
    full = pd.merge_asof(full.sort_values("date"), mac.sort_values("date"), on="date", direction="backward")
    # Cross-sectional sector/market neutralized residual momentum z-scores (strictly same-date cross-section, zero lookahead)
    full["sec_rel_ret20"] = full["ret_20d"] - full.groupby(["date", "sector"])["ret_20d"].transform("mean")
    full["mkt_rel_mom12_1"] = full["mom_12_1"] - full.groupby(["date", "is_krx"])["mom_12_1"].transform("mean")
    full["sec_rel_vol20"] = full["vol_20d"] - full.groupby(["date", "sector"])["vol_20d"].transform("mean")
    # Macro x stock interaction features
    full["ix_vix_x_beta"] = full["mac_vix_z"].fillna(0.0) * full["beta_60"].fillna(1.0)
    full["ix_yc_x_mom"] = full["mac_yc_10y3m"].fillna(0.0) * full["resid_mom60"].fillna(0.0)
    full["ix_cg_x_rel20"] = full["mac_cg_ret20"].fillna(0.0) * full["rel_ret20_mkt"].fillna(0.0)
    full["ix_krw_x_is_krx"] = full["mac_usdkrw_ret20"].fillna(0.0) * full["is_krx"].astype(float)
    return full.sort_values(["date", "symbol"]).reset_index(drop=True), sample_dates


def _ema_smooth_scores(oos: pd.DataFrame, col: str, alpha: float) -> pd.Series:
    """Strictly causal per-symbol EMA smoothing over consecutive sample dates."""
    s = oos[["date", "symbol", col]].sort_values(["symbol", "date"]).copy()
    sm = s.groupby("symbol")[col].transform(lambda x: x.ewm(alpha=alpha, adjust=False).mean())
    return sm.reindex(oos.index)


def _train_cat_oos(full: pd.DataFrame, sample_dates: List[pd.Timestamp], feat_cols: List[str], h_steps: int, sample_step: int = 5) -> pd.DataFrame:
    import catboost as cb
    from sklearn.preprocessing import StandardScaler
    from src.ai.prediction_model import OnDevicePredictionModel

    h_days = h_steps * sample_step
    fwd_map = {sample_dates[k]: sample_dates[k + h_steps] for k in range(len(sample_dates) - h_steps)}
    df = full.sort_values(["symbol", "date"]).copy()
    df["fwd_ret"] = df.groupby("symbol")["close_krw"].shift(-h_steps) / df["close_krw"] - 1.0
    df["fwd_end_date"] = df["date"].map(fwd_map)
    df["target"] = (df["fwd_ret"] / (df["vol_20d"] * math.sqrt(h_days))).clip(-5.0 * math.sqrt(h_days), 5.0 * math.sqrt(h_days))
    df = df.dropna(subset=["fwd_ret", "fwd_end_date", "target"]).sort_values(["date", "symbol"]).reset_index(drop=True)

    oos_list: List[pd.DataFrame] = []
    for yr in range(2006, 2026, 2):
        ts = pd.Timestamp(f"{yr}-01-01")
        te_end = pd.Timestamp(f"{yr + 2}-01-01")
        tr = df[df["fwd_end_date"] < ts].copy()
        te = df[(df["date"] >= ts) & (df["date"] < te_end)].copy()
        if len(tr) < 1500 or len(te) < 200:
            continue
        assert tr["fwd_end_date"].max() < ts
        tr = tr[tr.groupby("date")["symbol"].transform("count") >= 20].sort_values(["date", "symbol"]).reset_index(drop=True)
        sc = StandardScaler()
        X_tr = pd.DataFrame(np.nan_to_num(sc.fit_transform(tr[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)), 0.0), columns=feat_cols)
        X_te = pd.DataFrame(np.nan_to_num(sc.transform(te[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)), 0.0), columns=feat_cols)
        y_tr = tr["target"].to_numpy(dtype=np.float64)
        _, gids, _, y_cb = OnDevicePredictionModel._build_ranking_labels(tr["date"].to_numpy(), y_tr, n_bins=5)
        max_dt = tr["date"].max()
        age_d = (max_dt - tr["date"]).dt.days.clip(lower=0).to_numpy(dtype=np.float64)
        sw = np.where(y_tr > 0.05, 1.50, 1.0) * np.maximum(0.50, np.exp(-np.log(2.0) * age_d / 756.0))
        row_gw = pd.Series(sw).groupby(pd.Series(tr["date"].to_numpy()), sort=True).transform("mean").to_numpy(dtype=np.float64)
        m = cb.CatBoostRanker(iterations=150, depth=4, learning_rate=0.05, loss_function="YetiRank", random_seed=42, thread_count=4, verbose=False)
        m.fit(cb.Pool(X_tr, y_cb, group_id=gids, group_weight=row_gw), verbose=False)
        te_o = te[["date", "symbol", "is_krx", "fwd_ret"]].copy()
        te_o["pred"] = m.predict(X_te)
        oos_list.append(te_o)
    out = pd.concat(oos_list, ignore_index=True)
    out["z_pred"] = _cs_zscore(out, "pred")
    return out


def main() -> int:
    t0 = time.monotonic()
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    full, sample_dates = _build_enriched_panel(panel, sample_step=5)
    base_feats = [
        "ret_1d", "ret_5d", "ret_10d", "ret_20d", "ret_60d", "ret_120d", "mom_12_1",
        "vol_20d", "vol_60d", "vol_ratio", "px_sma20", "px_sma60", "px_sma200",
        "dd_52w", "pos_52w", "atr14_pct", "rsi14", "vol_surge", "intraday_range", "skew_20d",
    ]
    ext_feats = base_feats + [
        "resid_mom60", "rel_ret20_mkt", "sec_rel_ret20", "mkt_rel_mom12_1", "sec_rel_vol20", "beta_60",
        "mac_vix_z", "mac_vix_chg20", "mac_vix_term", "mac_yc_10y3m", "mac_dxy_ret20",
        "mac_usdkrw_ret20", "mac_cg_ret20", "mac_sox_spy_rel20", "mac_tips_nom_ret20",
        "ix_vix_x_beta", "ix_yc_x_mom", "ix_cg_x_rel20", "ix_krw_x_is_krx",
    ]
    print(f"Enriched panel: {len(full)} rows, {full['symbol'].nunique()} syms, base={len(base_feats)} ext={len(ext_feats)} feats", flush=True)

    # Train base 20d (control), enriched 20d/40d/60d
    o_base20 = _train_cat_oos(full, sample_dates, base_feats, h_steps=4)
    o_ext20 = _train_cat_oos(full, sample_dates, ext_feats, h_steps=4)
    o_ext40 = _train_cat_oos(full, sample_dates, ext_feats, h_steps=8)
    o_ext60 = _train_cat_oos(full, sample_dates, ext_feats, h_steps=12)

    # Build aligned multi-horizon blend & EMA smoothing
    merged = o_base20[["date", "symbol", "is_krx", "fwd_ret", "z_pred"]].rename(columns={"z_pred": "z_base20"})
    merged = merged.merge(o_ext20[["date", "symbol", "z_pred"]].rename(columns={"z_pred": "z_ext20"}), on=["date", "symbol"], how="left")
    merged = merged.merge(o_ext40[["date", "symbol", "z_pred"]].rename(columns={"z_pred": "z_ext40"}), on=["date", "symbol"], how="left")
    merged = merged.merge(o_ext60[["date", "symbol", "z_pred"]].rename(columns={"z_pred": "z_ext60"}), on=["date", "symbol"], how="left")
    merged["z_ext_mh"] = merged[["z_ext20", "z_ext40", "z_ext60"]].mean(axis=1, skipna=True)
    merged["z_ext_mh_ema05"] = _ema_smooth_scores(merged, "z_ext_mh", alpha=0.50)
    merged["z_ext_mh_ema03"] = _ema_smooth_scores(merged, "z_ext_mh", alpha=0.30)
    merged["z_base20_ema05"] = _ema_smooth_scores(merged, "z_base20", alpha=0.50)

    # Signal IC diagnostics
    from scipy.stats import spearmanr
    sig_diag: Dict[str, Any] = {}
    for col in ("z_base20", "z_ext20", "z_ext40", "z_ext60", "z_ext_mh", "z_ext_mh_ema05", "z_ext_mh_ema03"):
        ics = []
        for _, sub in merged.dropna(subset=[col, "fwd_ret"]).groupby("date"):
            if len(sub) >= 20 and sub[col].std() > 1e-9:
                ic, _ = spearmanr(sub["fwd_ret"], sub[col])
                if math.isfinite(ic):
                    ics.append(float(ic))
        sig_diag[col] = {"rank_ic_vs_20d": round(float(np.mean(ics)), 4) if ics else 0.0, "n_dates": len(ics)}
        print(f"  [Signal {col:16s}] IC(vs 20d)={sig_diag[col]['rank_ic_vs_20d']:+.4f}", flush=True)

    # Full-pipeline A/B inside W10_K26_V35 (2006-01 ~ 2026-08)
    shared_cache: Dict[str, Any] = {}
    eng_cache: Dict[pd.Timestamp, Dict[str, float]] = {}
    variants = [
        ("ENGINE_RAW", None, 0.0),
        ("ENG65_BASECAT35", "z_base20", 0.35),
        ("ENG65_BASECAT35_EMA05", "z_base20_ema05", 0.35),
        ("ENG65_EXT20_35", "z_ext20", 0.35),
        ("ENG65_EXT_MH_35", "z_ext_mh", 0.35),
        ("ENG65_EXT_MH_EMA05_35", "z_ext_mh_ema05", 0.35),
        ("ENG65_EXT_MH_EMA03_35", "z_ext_mh_ema03", 0.35),
    ]
    res_map: Dict[str, Any] = {}
    r15_map: Dict[str, pd.Series] = {}
    for lbl, col, w_ml in variants:
        dts, mps = _build_score_map(merged, col) if col else ([], [])
        bt = TunableStockBacktester(
            pipeline=pipe, start_date=OOS_START, end_date=SAT_END,
            markets=MARKETS_5, initial_capital=100_000_000.0, rebalance_freq_days=10,
            base_currency="KRW", use_fx_conversion=True,
            top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
            regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
            blend_ml_dates=dts, blend_ml_maps=mps, blend_ml_weight=w_ml,
            engine_score_cache=eng_cache, shared_cache=shared_cache,
        )
        bt._panel = panel
        r = _run_sat_with_telemetry(bt, start_date=OOS_START, end_date=SAT_END)
        r15_map[lbl] = r["_r15"]
        res_map[lbl] = {
            "cagr_1x_pct": r["metrics"]["cagr_pct"], "sharpe_1x": r["metrics"]["sharpe"],
            "mdd_pct": r["metrics"]["mdd_pct"], "cagr_1_5x_pct": r["metrics_15"]["cagr_pct"],
            "sharpe_1_5x": r["metrics_15"]["sharpe"], "turnover_ann": r["turnover_ann"],
            "total_friction_bps": r["total_friction_bps"],
        }

    for lbl in res_map:
        d_eng = _paired_dsr(r15_map[lbl], r15_map["ENGINE_RAW"]) if lbl != "ENGINE_RAW" else {}
        d_b35 = _paired_dsr(r15_map[lbl], r15_map["ENG65_BASECAT35"]) if lbl != "ENG65_BASECAT35" else {}
        res_map[lbl]["dsr_1_5x_vs_engine"] = d_eng
        res_map[lbl]["dsr_1_5x_vs_basecat35"] = d_b35
        v = res_map[lbl]
        pe = f"{d_eng['prob_diff_gt_0']:.3f}" if d_eng else "  -  "
        pb = f"{d_b35['prob_diff_gt_0']:.3f}" if d_b35 else "  -  "
        print(
            f"  [EXP1 {lbl:22s}] 1x {v['cagr_1x_pct']:5.2f}% SR {v['sharpe_1x']:.2f} "
            f"| 1.5x {v['cagr_1_5x_pct']:5.2f}% SR {v['sharpe_1_5x']:.2f} | MDD {v['mdd_pct']:6.2f}% "
            f"| Turn {v['turnover_ann']:5.2f}x | p>ENG {pe} | p>BASE35 {pb}",
            flush=True,
        )

    out = BENCH_DIR / "nextgen_exp1_ranker_macro.json"
    out.write_text(json.dumps({
        "experiment": "NEXTGEN_EXP1_MACRO_RESID_MH_EMA_RANKER",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "survivorship_warning": f"{len(panel.price_tensor)} cached stocks; {len(MISSING_US_DELISTED_PARQUETS)} US delisted parquets missing.",
        "n_base_feats": len(base_feats),
        "n_ext_feats": len(ext_feats),
        "signal_ic_diagnostics": sig_diag,
        "pipeline_results": res_map,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }, indent=2), encoding="utf-8")
    # Save enriched OOS scores locally for reuse by Exp 2/3
    merged.to_parquet(REPO_ROOT / "data" / "cache" / "nextgen_exp1_oos.parquet", index=False)
    print(f"Saved {out} in {time.monotonic() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
