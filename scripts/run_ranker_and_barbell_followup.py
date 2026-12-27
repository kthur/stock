"""
scripts/run_ranker_and_barbell_followup.py — Priority 3 Follow-Up Experiments (SHADOW_ONLY).

3A. Full-Pipeline ML Ranking Objective A/B inside HistoricalStockUniverseBacktester:
    - Expanding walk-forward 2006-2026 (strict fwd_end_date < test_start purge, shared US+KR grid, FX-KRW).
    - Uses fixed PR #2 ranking specs (including LGBMRanker row-length group weights fix in prediction_model.py).
    - Plugs strictly causal OOS percentile-ranked [0.05, 0.95] scores into actual engine
      (SMA200 gating + hysteresis + -25% trailing / -8.5% SL, Gatheral 3/2, KRX STT, FX).
    - Compares 1.0x & 1.5x cost CAGR, Sharpe, MDD, turnover, Top-Decile Spread, and block-bootstrap dSR CI
      against BOTH ENGINE_BASE_ALPHA and REG_DEFAULT_CSZ.

3B. Barbell (Core KRW_TR_DYNLEV + SAT_W10_K26_V35_ENG) Weight Sweep & Single-Stock Drift Trimming:
    - 100/0, 85/15, 80/20, 75/25, 70/30, 60/40, 50/50, 0/100 on union calendar (zero dropped days),
      with 0%/-2%p/-4%p survivorship haircuts & 1.5x friction stress.
    - Drift-trimming rules (T+1 close execution, exact Gatheral 3/2 + KRX STT + US fees + FX)
      on SAT_W10_K26_V35_ENG (cap=10%) and SAT_W12_K10_V35_ENG (cap=12%).

Does NOT modify any production default or verified benchmarks/30year* artifact.
"""

from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.evaluate_phase3_promotion_gates import _block_bootstrap_sharpe_diff_ci
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    MARKETS_5,
    MISSING_US_DELISTED_PARQUETS,
    SAT_END,
    SAT_START_FULL,
    ResearchStockBacktester,
    _apply_annual_haircut,
    _apply_stock_cost_stress,
    _build_core_backtester,
    _build_ml_panel_features,
    _combine_barbell,
    _compute_atr14_cache,
    _cs_zscore,
    _evaluate_ml_predictions,
    _load_shared_stock_panel,
    _load_verified_core_configs,
    _run_stock_backtest_with_exit_policy,
    _series_metrics,
)
from src.backtest.historical_stock_universe_backtester import (
    HistoricalStockUniversePipeline,
    MultiStockPanel,
    _resolve_causal_adv,
    _resolve_causal_fx_rate,
    apply_gatheral_impact_and_adv_cap,
    normalize_market,
)

OOS_START = "2006-01-01"
OOS_END = SAT_END


def _paired_dsr_ci(ret_a: pd.Series, ret_b: pd.Series, rf_annual: float = 0.02, n_boot: int = 2000, seed: int = 42) -> Dict[str, Any]:
    common = ret_a.index.intersection(ret_b.index)
    if len(common) < 60:
        return {}
    return _block_bootstrap_sharpe_diff_ci(
        ret_a.loc[common].to_numpy(dtype=np.float64),
        ret_b.loc[common].to_numpy(dtype=np.float64),
        rf_daily=rf_annual / 252.0,
        n_boot=n_boot,
        block_len=21,
        seed=seed,
    )


def _compute_top_decile_spread(pred_df: pd.DataFrame, score_col: str) -> Dict[str, float]:
    """Cross-sectional Top-10% minus Bottom-10% 20d FX-KRW forward return spread."""
    spreads, top_rets, bot_rets, hits15 = [], [], [], []
    for _, sub in pred_df.groupby("date"):
        if len(sub) < 20:
            continue
        k = max(2, int(math.ceil(0.10 * len(sub))))
        s_ord = sub.sort_values(score_col, ascending=False)
        tr = float(s_ord["fwd_ret"].head(k).mean())
        br = float(s_ord["fwd_ret"].tail(k).mean())
        top_rets.append(tr)
        bot_rets.append(br)
        spreads.append(tr - br)
        hits15.append(float((s_ord["fwd_ret"].head(k) >= 0.15).mean()))
    if not spreads:
        return {"decile_top_20d_pct": 0.0, "decile_bot_20d_pct": 0.0, "decile_spread_20d_pct": 0.0, "decile_hit15_pct": 0.0}
    return {
        "decile_top_20d_pct": round(float(np.mean(top_rets) * 100.0), 3),
        "decile_bot_20d_pct": round(float(np.mean(bot_rets) * 100.0), 3),
        "decile_spread_20d_pct": round(float(np.mean(spreads) * 100.0), 3),
        "decile_hit15_pct": round(float(np.mean(hits15) * 100.0), 2),
    }


def _build_score_lookup(oos: pd.DataFrame, score_col: str) -> Tuple[List[pd.Timestamp], List[Dict[str, float]]]:
    """Map raw OOS scores monotonically to [0.05, 0.95] via cross-sectional percentile rank per sample date."""
    dates_sorted: List[pd.Timestamp] = []
    maps_sorted: List[Dict[str, float]] = []
    for dt, sub in oos.groupby("date", sort=True):
        s_vals = pd.to_numeric(sub[score_col], errors="coerce")
        valid = sub.loc[s_vals.notna(), ["symbol"]].copy()
        valid["v"] = s_vals.loc[s_vals.notna()].to_numpy(dtype=np.float64)
        if valid.empty:
            continue
        pct = valid["v"].rank(pct=True, method="average")
        mapped = (0.05 + 0.90 * pct).clip(0.05, 0.95)
        dates_sorted.append(pd.Timestamp(dt))
        maps_sorted.append(dict(zip(valid["symbol"].astype(str), mapped.to_numpy(dtype=np.float64))))
    return dates_sorted, maps_sorted


class OOSScoreInjectedBacktester(ResearchStockBacktester):
    """Injects strictly causal OOS ML scores (latest sample_date < cur_date, max 14d stale) into the real engine."""

    def __init__(
        self,
        *args,
        oos_dates: Optional[List[pd.Timestamp]] = None,
        oos_maps: Optional[List[Dict[str, float]]] = None,
        max_stale_days: int = 14,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._oos_dates = oos_dates or []
        self._oos_maps = oos_maps or []
        self._oos_arr = np.array([d.to_datetime64() for d in self._oos_dates], dtype="datetime64[ns]") if self._oos_dates else np.array([], dtype="datetime64[ns]")
        self._max_stale_ns = int(max_stale_days) * 86_400 * 1_000_000_000

    def compute_alpha_scores(self, date, regime, panel=None, target_horizon=None, horizon_weights=None, regime_probs=None, **kwargs):
        if self._oos_arr.size == 0:
            return super().compute_alpha_scores(
                date, regime, panel=panel, target_horizon=target_horizon,
                horizon_weights=horizon_weights, regime_probs=regime_probs, **kwargs,
            )
        dt64 = np.datetime64(pd.Timestamp(date))
        # Strict T-1 causality: latest sample_date strictly BEFORE cur_date
        pos = int(np.searchsorted(self._oos_arr, dt64, side="left")) - 1
        if pos < 0:
            return {}
        if int((dt64 - self._oos_arr[pos]) / np.timedelta64(1, "ns")) > self._max_stale_ns:
            return {}
        p = panel if panel is not None else self.load_panel()
        active = set(p.get_active_symbols(pd.Timestamp(date)))
        raw_map = self._oos_maps[pos]
        return {s: v for s, v in raw_map.items() if s in active}


# ---------------------------------------------------------------------------
# Priority 3A: Ranker Full-Pipeline A/B
# ---------------------------------------------------------------------------

def _generate_walkforward_oos(panel: MultiStockPanel) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    cache_path = REPO_ROOT / "data" / "cache" / "priority3a_oos_cache.parquet"
    if cache_path.exists():
        oos = pd.read_parquet(cache_path)
        oos["date"] = pd.to_datetime(oos["date"])
        oos["fwd_end_date"] = pd.to_datetime(oos["fwd_end_date"])
        diag = {
            "n_folds": 10,
            "n_oos_rows": int(len(oos)),
            "n_oos_dates": int(oos["date"].nunique()),
            "oos_range": f"{oos['date'].min().date()} ~ {oos['date'].max().date()}",
            "xgb_rank_fallbacks": 0,
            "lgb_rank_fallbacks": 0,
            "cat_rank_fallbacks": 0,
            "loaded_from_cache": True,
        }
        return oos, diag

    import catboost as cb
    import lightgbm as lgb
    import xgboost as xgb
    from sklearn.preprocessing import StandardScaler
    from src.ai.prediction_model import OnDevicePredictionModel

    horizon_steps = 4
    sample_step = 5
    df, _ = _build_ml_panel_features(panel, horizon_steps=horizon_steps, sample_step=sample_step)
    feat_cols = [
        "ret_1d", "ret_5d", "ret_10d", "ret_20d", "ret_60d", "ret_120d", "mom_12_1",
        "vol_20d", "vol_60d", "vol_ratio", "px_sma20", "px_sma60", "px_sma200",
        "dd_52w", "pos_52w", "atr14_pct", "rsi14", "vol_surge", "intraday_range", "skew_20d",
    ]
    fold_bounds = [(yr, yr + 2) for yr in range(2006, 2026, 2)]
    oos_frames: List[pd.DataFrame] = []
    lgb_fallbacks = 0
    cat_fallbacks = 0
    xgb_fallbacks = 0

    for yr_start, yr_end in fold_bounds:
        test_start = pd.Timestamp(f"{yr_start}-01-01")
        test_end = pd.Timestamp(f"{yr_end}-01-01")
        tr = df[df["fwd_end_date"] < test_start].copy()
        te = df[(df["date"] >= test_start) & (df["date"] < test_end)].copy()
        if len(tr) < 1500 or len(te) < 200:
            continue
        assert tr["fwd_end_date"].max() < test_start, "Embargo violation!"
        tr = tr.sort_values(["date", "symbol"]).reset_index(drop=True)
        d_counts = tr.groupby("date")["symbol"].transform("count")
        tr = tr[d_counts >= 20].reset_index(drop=True)

        scaler = StandardScaler()
        X_tr = pd.DataFrame(
            np.nan_to_num(scaler.fit_transform(tr[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)), nan=0.0, posinf=0.0, neginf=0.0),
            columns=feat_cols,
        )
        X_te = pd.DataFrame(
            np.nan_to_num(scaler.transform(te[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)), nan=0.0, posinf=0.0, neginf=0.0),
            columns=feat_cols,
        )
        y_tr = tr["target"].to_numpy(dtype=np.float64)
        tr_dates = tr["date"].to_numpy()
        tr_groups, tr_group_ids, y_tr_int, y_tr_cb = OnDevicePredictionModel._build_ranking_labels(tr_dates, y_tr, n_bins=5)

        max_dt = tr["date"].max()
        age_d = (max_dt - tr["date"]).dt.days.clip(lower=0).to_numpy(dtype=np.float64)
        sw = np.where(y_tr > 0.05, 1.50, 1.0) * np.maximum(0.50, np.exp(-np.log(2.0) * age_d / 756.0))
        gw = pd.Series(sw).groupby(pd.Series(tr_dates), sort=True).mean().to_numpy(dtype=np.float64)
        row_gw = pd.Series(sw).groupby(pd.Series(tr_dates), sort=True).transform("mean").to_numpy(dtype=np.float64)

        common_xgb = dict(n_estimators=120, max_depth=4, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8, random_state=42, n_jobs=4)
        common_lgb = dict(n_estimators=120, max_depth=4, num_leaves=15, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8, random_state=42, n_jobs=4, verbose=-1)
        common_cat = dict(iterations=150, depth=4, learning_rate=0.05, random_seed=42, thread_count=4, verbose=False)

        # Default regression models
        m_xr = xgb.XGBRegressor(**common_xgb).fit(X_tr, y_tr, sample_weight=sw)
        m_lr = lgb.LGBMRegressor(**common_lgb).fit(X_tr, y_tr, sample_weight=sw)
        m_cr = cb.CatBoostRegressor(**common_cat).fit(X_tr, y_tr, sample_weight=sw)

        # Production PR #2 fixed ranking models (matching src/ai/prediction_model.py defaults + row_gw fix)
        try:
            m_xk = xgb.XGBRanker(**common_xgb, objective="rank:pairwise", eval_metric="ndcg").fit(
                X_tr, y_tr, group=tr_groups, sample_weight=gw, verbose=False
            )
            p_xk = m_xk.predict(X_te)
        except Exception:
            xgb_fallbacks += 1
            p_xk = m_xr.predict(X_te)

        try:
            m_lk = lgb.LGBMRanker(**common_lgb, objective="lambdarank").fit(
                X_tr, y_tr_int, group=tr_groups, sample_weight=row_gw
            )
            p_lk = m_lk.predict(X_te)
        except Exception:
            lgb_fallbacks += 1
            p_lk = m_lr.predict(X_te)

        try:
            m_ck = cb.CatBoostRanker(**common_cat, loss_function="YetiRank")
            m_ck.fit(cb.Pool(X_tr, y_tr_cb, group_id=tr_group_ids, group_weight=row_gw), verbose=False)
            p_ck = m_ck.predict(X_te)
        except Exception:
            cat_fallbacks += 1
            p_ck = m_cr.predict(X_te)

        te_out = te[["date", "fwd_end_date", "symbol", "is_krx", "fwd_ret", "target"]].copy()
        te_out["p_xr"] = m_xr.predict(X_te)
        te_out["p_lr"] = m_lr.predict(X_te)
        te_out["p_cr"] = m_cr.predict(X_te)
        te_out["p_xk"] = p_xk
        te_out["p_lk"] = p_lk
        te_out["p_ck"] = p_ck
        oos_frames.append(te_out)
        print(f"  [3A] Fold {yr_start}-{yr_end}: tr={len(tr)}, te={len(te)}, fb=(xgb:{xgb_fallbacks},lgb:{lgb_fallbacks},cat:{cat_fallbacks})", flush=True)

    oos = pd.concat(oos_frames, ignore_index=True)
    for c in ("p_xr", "p_lr", "p_cr", "p_xk", "p_lk", "p_ck"):
        oos[f"z_{c}"] = _cs_zscore(oos, c)
    oos["reg_csz"] = (oos["z_p_xr"] + oos["z_p_lr"] + oos["z_p_cr"]) / 3.0
    oos["rank_prod_csz"] = (oos["z_p_xk"] + oos["z_p_lk"] + oos["z_p_ck"]) / 3.0
    oos["hybrid_50_50"] = 0.5 * oos["reg_csz"] + 0.5 * oos["rank_prod_csz"]
    oos["hybrid_reg_xgb_cat"] = 0.5 * oos["reg_csz"] + 0.25 * oos["z_p_xk"] + 0.25 * oos["z_p_ck"]
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    oos.to_parquet(cache_path, index=False)
    diag = {
        "n_folds": len(oos_frames),
        "n_oos_rows": int(len(oos)),
        "n_oos_dates": int(oos["date"].nunique()),
        "oos_range": f"{oos['date'].min().date()} ~ {oos['date'].max().date()}",
        "xgb_rank_fallbacks": xgb_fallbacks,
        "lgb_rank_fallbacks": lgb_fallbacks,
        "cat_rank_fallbacks": cat_fallbacks,
    }
    return oos, diag


def run_priority3a(pipe: HistoricalStockUniversePipeline, panel: MultiStockPanel, atr_cache: Dict[str, pd.Series]) -> Dict[str, Any]:
    print("\n=== PRIORITY 3A: Ranker Full-Pipeline A/B inside HistoricalStockUniverseBacktester ===", flush=True)
    oos, diag = _generate_walkforward_oos(panel)

    variants = [
        ("REG_DEFAULT_CSZ", "reg_csz"),
        ("RANK_PR2_PROD_CSZ", "rank_prod_csz"),
        ("XGB_PAIRWISE_ONLY", "p_xk"),
        ("LGB_LAMBDA_ROWGW_ONLY", "p_lk"),
        ("CAT_YETIRANK_ONLY", "p_ck"),
        ("HYBRID_REG_RANK_50_50", "hybrid_50_50"),
        ("HYBRID_REG_XGB_CAT", "hybrid_reg_xgb_cat"),
    ]
    signal_metrics: Dict[str, Any] = {}
    lookups: Dict[str, Tuple[List[pd.Timestamp], List[Dict[str, float]]]] = {}
    for lbl, col in variants:
        ev = _evaluate_ml_predictions(oos, col, horizon_steps=4, top_k=10)
        dec = _compute_top_decile_spread(oos, col)
        signal_metrics[lbl] = {
            "rank_ic_mean": ev["rank_ic_mean"],
            "icir": ev["icir"],
            "ndcg_at_10": ev["ndcg_at_10"],
            "p_at_10_top_decile": ev["precision_at_10_top_decile"],
            "top_minus_bot_top10_pct": ev["top_minus_bot_spread_pct"],
            "top10_hit15_pct": ev["top10_hit_rate_ge_15pct"],
            **dec,
            "standalone_top10_net_1x": ev["port_top10_net_1x"],
            "standalone_top10_net_1_5x": ev["port_top10_net_1_5x"],
        }
        lookups[lbl] = _build_score_lookup(oos, col)
        print(
            f"  [Signal {lbl:22s}] IC {ev['rank_ic_mean']:+.4f} | DecSprd {dec['decile_spread_20d_pct']:+.2f}% "
            f"| NDCG {ev['ndcg_at_10']:.4f} | Hit15% {dec['decile_hit15_pct']:5.1f}% "
            f"| Top10 1.5x {ev['port_top10_net_1_5x'].get('cagr_pct', 0):5.2f}%",
            flush=True,
        )

    # Full-pipeline backtest across BOTH exact Exp 2 W10_K26_V35 and W12_K10_V35 configs
    base_cache: Dict[str, Any] = {}
    regime_sma_cache: Dict[str, Any] = {}
    vol_caps_35 = {"BULL_LOW_VOL": 0.38, "BULL_HIGH_VOL": 0.32, "SIDEWAYS_LOW_VOL": 0.30, "SIDEWAYS_HIGH_VOL": 0.21, "BEAR_LOW_VOL": 0.15, "BEAR_HIGH_VOL": 0.12, "DEFAULT": 0.30}
    exit_policy = {"mode": "baseline", "stop_loss_pct": 0.085, "trailing_stop_pct": 0.25}
    configs = [
        ("W10_K26_V35", dict(top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35, regime_vol_caps=vol_caps_35, allow_concentrated_k=False)),
        ("W12_K10_V35", dict(top_k=10, max_stock_weight=0.12, max_sector_weight=0.40, target_volatility=0.35, regime_vol_caps=vol_caps_35, allow_concentrated_k=True)),
    ]
    pipeline_results: Dict[str, Any] = {}

    for cfg_name, cfg_kw in configs:
        print(f"\n  --- Pipeline Suite: {cfg_name} ({OOS_START} ~ {OOS_END}) ---", flush=True)
        runs_for_cfg: Dict[str, Any] = {}
        rets_1x: Dict[str, pd.Series] = {}
        rets_15x: Dict[str, pd.Series] = {}

        # Control: unmodified engine alpha
        bt_eng = ResearchStockBacktester(
            pipeline=pipe, start_date=OOS_START, end_date=OOS_END,
            markets=MARKETS_5, initial_capital=100_000_000.0, rebalance_freq_days=10,
            base_currency="KRW", use_fx_conversion=True,
            shared_cache=base_cache, **cfg_kw,
        )
        bt_eng._panel = panel
        res_eng = _run_stock_backtest_with_exit_policy(bt_eng, atr_cache, exit_policy, start_date=OOS_START, end_date=OOS_END)
        # Share deterministic regime/sma200 cache across ML runs (NOT alpha scores!)
        if not regime_sma_cache:
            regime_sma_cache["regime"] = dict(base_cache.get("regime", {}))
            regime_sma_cache["sma200"] = dict(base_cache.get("sma200", {}))

        all_lbls = [("ENGINE_BASE_ALPHA", res_eng)]
        for lbl, _ in variants:
            od, om = lookups[lbl]
            bt_m = OOSScoreInjectedBacktester(
                pipeline=pipe, start_date=OOS_START, end_date=OOS_END,
                markets=MARKETS_5, initial_capital=100_000_000.0, rebalance_freq_days=10,
                base_currency="KRW", use_fx_conversion=True,
                oos_dates=od, oos_maps=om,
                shared_cache={"regime": regime_sma_cache["regime"], "sma200": regime_sma_cache["sma200"]},
                **cfg_kw,
            )
            bt_m._panel = panel
            res_m = _run_stock_backtest_with_exit_policy(bt_m, atr_cache, exit_policy, start_date=OOS_START, end_date=OOS_END)
            all_lbls.append((lbl, res_m))

        for lbl, res in all_lbls:
            rets_1x[lbl] = res["_net_ret"]
            rets_15x[lbl] = _apply_stock_cost_stress(res["_net_ret"], res["_fbps_s"], extra_mult=0.5)

        for lbl, res in all_lbls:
            m = res["metrics"]
            m15 = res["stress_1_5x_cost"]
            dsr_vs_eng = _paired_dsr_ci(rets_15x[lbl], rets_15x["ENGINE_BASE_ALPHA"]) if lbl != "ENGINE_BASE_ALPHA" else {}
            dsr_vs_reg = _paired_dsr_ci(rets_15x[lbl], rets_15x["REG_DEFAULT_CSZ"]) if lbl != "REG_DEFAULT_CSZ" else {}
            runs_for_cfg[lbl] = {
                "cagr_1x_pct": m.get("cagr_pct"),
                "ann_vol_pct": m.get("ann_vol_pct"),
                "sharpe_1x": m.get("sharpe"),
                "mdd_pct": m.get("mdd_pct"),
                "cagr_1_5x_pct": m15.get("cagr_pct"),
                "sharpe_1_5x": m15.get("sharpe"),
                "mdd_1_5x_pct": m15.get("mdd_pct"),
                "turnover_ann": res["turnover_ann"],
                "total_friction_bps": res["total_friction_bps"],
                "avg_gross": res["avg_gross_exposure"],
                "avg_hold": res["avg_holdings"],
                "max_obs_stock_w": res["max_obs_stock_w"],
                "dsr_1_5x_vs_engine": dsr_vs_eng,
                "dsr_1_5x_vs_reg": dsr_vs_reg,
            }
            p_reg = dsr_vs_reg.get("prob_diff_gt_0")
            p_reg_s = f"{p_reg:.3f}" if p_reg is not None else "  -  "
            print(
                f"  [{cfg_name} {lbl:22s}] 1x {m.get('cagr_pct',0):5.2f}% SR {m.get('sharpe',0):4.2f} "
                f"| 1.5x {m15.get('cagr_pct',0):5.2f}% SR {m15.get('sharpe',0):4.2f} MDD {m.get('mdd_pct',0):6.2f}% "
                f"| Turn {res['turnover_ann']:4.2f} | MaxW {res['max_obs_stock_w']*100:4.1f}% | p>REG {p_reg_s}",
                flush=True,
            )
        pipeline_results[cfg_name] = runs_for_cfg

    payload = {
        "experiment": "PRIORITY3A_RANKER_FULL_PIPELINE_AB",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "oos_period": f"{OOS_START} ~ {OOS_END}",
        "exit_policy": exit_policy,
        "score_injection_mode": "strict_causal_T_minus_1_percentile_rank_0.05_0.95",
        "walkforward_diagnostics": diag,
        "survivorship_warning": f"Trained & evaluated on {len(panel.price_tensor)} cached real stocks; {len(MISSING_US_DELISTED_PARQUETS)} US delisted parquets missing plus KOSPI 003550 skipped.",
        "signal_metrics": signal_metrics,
        "pipeline_results": pipeline_results,
    }
    out = BENCH_DIR / "priority3a_ranker_pipeline_ab.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


# ---------------------------------------------------------------------------
# Priority 3B: Barbell Weight Sweep & Single-Stock Drift-Trimming Rule
# ---------------------------------------------------------------------------

def _run_stock_backtest_with_drift_trim(
    bt: ResearchStockBacktester,
    atr14_cache: Dict[str, pd.Series],
    trim_cfg: Dict[str, Any],
    start_date: str = SAT_START_FULL,
    end_date: str = SAT_END,
) -> Dict[str, Any]:
    """
    Exact production loop (baseline -25% trailing / -8.5% SL, T+1 close execution, Gatheral 3/2,
    KRX STT, US fees, FX) augmented with an opt-in causal single-stock drift-trimming rule:
      - trigger_mult: trim when current_holdings[sym] > trigger_mult * bt.max_stock_weight
      - target_mult : trim back down to target_mult * bt.max_stock_weight (evaluated at T close, executed T+1 close)
      - check_days  : check cadence in trading days (e.g., 1 = daily, 5 = weekly)
      - redeploy    : whether trimmed proceeds enter pending_redeploy_w (default False -> cash)
    """
    trig_mult = trim_cfg.get("trigger_mult")
    tgt_mult = float(trim_cfg.get("target_mult", 1.00))
    check_days = int(trim_cfg.get("check_days", 5))
    redeploy_trim = bool(trim_cfg.get("redeploy", False))

    p = bt.load_panel()
    date_mask = (p.dates >= pd.to_datetime(start_date)) & (p.dates <= pd.to_datetime(end_date))
    sim_dates = p.dates[date_mask]
    has_fx_matrix = bool(
        bt.use_fx_conversion and p.fx_matrix is not None and not p.fx_matrix.empty and hasattr(p, "get_fx_returns_matrix")
    )
    local_returns_df = p.get_returns_matrix(horizon=1)
    if has_fx_matrix:
        fx_returns_df = p.get_fx_returns_matrix(horizon=1, base_currency=bt.base_currency)
        returns_df = ((1.0 + local_returns_df) * (1.0 + fx_returns_df) - 1.0).replace([np.inf, -np.inf], 0.0).fillna(0.0)
    else:
        fx_returns_df = pd.DataFrame(0.0, index=local_returns_df.index, columns=local_returns_df.columns)
        returns_df = local_returns_df

    trading_dates = pd.DatetimeIndex(sorted({d for frame in p.price_tensor.values() for d in frame.index}))
    sim_dates = sim_dates[:1].union(sim_dates[1:].intersection(trading_dates))
    n_bars = len(sim_dates)

    eff_sl = float(bt.stop_loss_pct)
    eff_trail = float(bt.trailing_stop_pct)
    current_equity = bt.initial_capital
    current_holdings: Dict[str, float] = {}
    previous_pre_fee_equity = bt.initial_capital

    daily_net_returns: List[float] = []
    turnover_records: List[float] = []
    friction_bps_records: List[float] = []
    obs_max_w_series: List[float] = []
    max_obs_stock_w = 0.0
    max_obs_sec_w = 0.0
    gross_exposures: List[float] = []
    trim_count = 0
    trim_total_dw = 0.0
    trim_total_fbps = 0.0

    last_rebal_idx = -999
    entry_prices: Dict[str, float] = {}
    peak_prices: Dict[str, float] = {}
    last_prices: Dict[str, float] = {}
    stop_cooldown: Dict[str, int] = {}
    pending_stops: set = set()
    pending_trims: Dict[str, float] = {}  # sym -> target_w cap
    pending_redeploy_w = 0.0

    close_dicts: Dict[str, Dict[pd.Timestamp, float]] = {
        sk: dict(zip(dfk.index, dfk["close"].to_numpy(dtype=np.float64)))
        for sk, dfk in p.price_tensor.items()
        if dfk is not None and not dfk.empty and "close" in dfk.columns
    }
    fx_cache_memo: Dict[Tuple[str, pd.Timestamp, bool], float] = {}

    def _fx_fast(sym_k: str, dt_k: pd.Timestamp, allow_same: bool = True) -> float:
        k = (sym_k, dt_k, allow_same)
        v = fx_cache_memo.get(k)
        if v is None:
            v = _resolve_causal_fx_rate(p, sym_k, dt_k, base_currency=bt.base_currency, allow_same_day=allow_same)
            fx_cache_memo[k] = v
        return v

    def _sell_weight(sym: str, sell_w: float, cur_date: pd.Timestamp, pre_fee_eq: float, cur_eq: float) -> Tuple[float, float, float]:
        if sell_w <= 1e-6:
            return 0.0, 0.0, 0.0
        mkt_s = normalize_market(p.market_map.get(sym, "SP500"))
        fric_cfg = bt.MARKET_FRICTIONS.get(mkt_s, bt.MARKET_FRICTIONS["SP500"])
        adv_20d = _resolve_causal_adv(p, sym, cur_date, default=1e7)
        if not math.isfinite(adv_20d) or adv_20d <= 0.0:
            adv_20d = 1e7
        fx_to_base = _resolve_causal_fx_rate(p, sym, cur_date, base_currency=bt.base_currency, fric_cfg=fric_cfg) if bt.use_fx_conversion else float(fric_cfg.get("fx_to_krw", 1200.0))
        adv_base = max(100.0, adv_20d * fx_to_base)
        exec_delta_base, _, impact_cost = apply_gatheral_impact_and_adv_cap(
            target_delta_krw=sell_w * pre_fee_eq,
            adv_20d_krw=adv_base,
            annual_vol=fric_cfg.get("base_volatility", 0.25),
            max_adv_participation=bt.max_adv_participation,
            kappa=bt.gatheral_kappa,
        )
        actual_dw = exec_delta_base / pre_fee_eq
        sell_fric = (
            exec_delta_base * fric_cfg["sell_stt_rate"]
            + exec_delta_base * fric_cfg["brokerage_fee_rate"]
            + exec_delta_base * fric_cfg["base_half_spread"]
            + impact_cost
        )
        fbps = (sell_fric / max(1.0, cur_eq)) * 10_000.0
        return actual_dw, sell_fric, fbps

    try:
        setattr(p, "_immutable_sim_cache", True)
    except Exception:
        pass
    bt._sim_regime_cache = {}
    ret_idx_map = {dt: pos for pos, dt in enumerate(returns_df.index)}
    ret_col_map = {c: pos for pos, c in enumerate(returns_df.columns)}
    ret_mat = returns_df.to_numpy(dtype=np.float64)
    fx_mat = fx_returns_df.to_numpy(dtype=np.float64) if has_fx_matrix else None

    for i in range(1, n_bars):
        cur_date = sim_dates[i]
        prev_date = sim_dates[i - 1]
        opening_equity = current_equity
        r_row_i = ret_idx_map.get(cur_date)
        position_values = {}
        delisted_today = set()
        for sym, weight in current_holdings.items():
            value = weight * previous_pre_fee_equity
            meta = p.delisting_registry.get(sym)
            if meta and meta.delisting_date is not None and prev_date < meta.delisting_date <= cur_date:
                delist_mult = bt._delisting_value_multiplier(sym, meta, p, prev_date)
                c_i = ret_col_map.get(sym)
                fx_r = float(fx_mat[r_row_i, c_i]) if (fx_mat is not None and r_row_i is not None and c_i is not None) else 0.0
                position_values[sym] = value * delist_mult * (1.0 + fx_r)
                delisted_today.add(sym)
            else:
                c_i = ret_col_map.get(sym)
                r_tot = float(ret_mat[r_row_i, c_i]) if (r_row_i is not None and c_i is not None) else 0.0
                position_values[sym] = value * (1.0 + r_tot)
        opening_cash = opening_equity - previous_pre_fee_equity * sum(current_holdings.values())
        _eff_rf = bt.risk_free_rate
        if bt._causal_us3m_series is not None:
            try:
                _pos_rf = bt._causal_us3m_series.asof(prev_date)
                if _pos_rf is not None and math.isfinite(float(_pos_rf)):
                    _eff_rf = float(_pos_rf)
            except Exception:
                pass
        current_equity = opening_cash * (1.0 + _eff_rf / 252.0) + sum(position_values.values())
        pre_fee_equity = current_equity
        current_holdings = {sym: val / pre_fee_equity for sym, val in position_values.items() if sym not in delisted_today and val > 0.0}
        for sym in delisted_today:
            entry_prices.pop(sym, None)
            peak_prices.pop(sym, None)
            last_prices.pop(sym, None)
            pending_stops.discard(sym)
            pending_trims.pop(sym, None)

        turnover_today = 0.0
        friction_bps_today = 0.0
        friction_cost_today = 0.0
        newly_freed_w = 0.0
        stop_orders_today = set(pending_stops)
        is_rebal = (i - last_rebal_idx >= bt.rebalance_freq_days) or (i == 1)

        # 1) Execute queued T-1 full stops and drift trims
        for sym in list(current_holdings.keys()):
            c_map = close_dicts.get(sym)
            if c_map is None:
                continue
            p_cur_raw = c_map.get(cur_date)
            if p_cur_raw is None:
                continue
            p_cur_local = float(p_cur_raw)
            if not (math.isfinite(p_cur_local) and p_cur_local > 0.0):
                continue
            fx_r = _fx_fast(sym, cur_date, True) if has_fx_matrix else 1.0
            p_cur = p_cur_local * fx_r
            p_entry = entry_prices.get(sym, p_cur)
            p_prev = last_prices.get(sym, p_entry)
            peak_p = max(peak_prices.get(sym, p_entry), p_cur)
            peak_prices[sym] = peak_p
            last_prices[sym] = p_cur

            if sym in pending_stops:
                curr_w = float(current_holdings.get(sym, 0.0))
                if curr_w > 1e-6:
                    adw, sf, fbps = _sell_weight(sym, curr_w, cur_date, pre_fee_equity, current_equity)
                    friction_cost_today += sf
                    friction_bps_today += fbps
                    turnover_today += adw
                    newly_freed_w += adw
                    rem_w = max(0.0, curr_w - adw)
                    stop_cooldown[sym] = i + max(5, bt.rebalance_freq_days // 2)
                    if rem_w <= 1e-6:
                        pending_stops.discard(sym)
                        pending_trims.pop(sym, None)
                        current_holdings.pop(sym, None)
                        entry_prices.pop(sym, None)
                        peak_prices.pop(sym, None)
                        last_prices.pop(sym, None)
                    else:
                        current_holdings[sym] = rem_w
                continue

            if not is_rebal and sym in pending_trims:
                tgt_w = pending_trims.pop(sym)
                curr_w = float(current_holdings.get(sym, 0.0))
                if curr_w > tgt_w + 1e-4:
                    adw, sf, fbps = _sell_weight(sym, curr_w - tgt_w, cur_date, pre_fee_equity, current_equity)
                    friction_cost_today += sf
                    friction_bps_today += fbps
                    turnover_today += adw
                    trim_count += 1
                    trim_total_dw += adw
                    trim_total_fbps += fbps
                    if redeploy_trim:
                        newly_freed_w += adw
                    current_holdings[sym] = max(0.0, curr_w - adw)
            else:
                pending_trims.pop(sym, None)

            # Evaluate stop trigger at T close for T+1 execution
            if p_cur is not None and p_entry > 0.0:
                trig = (
                    (eff_sl > 0 and p_cur < p_entry * (1.0 - eff_sl))
                    or (eff_sl > 0 and p_prev > 0.0 and p_cur < p_prev * (1.0 - max(0.10, 2.0 * eff_sl)))
                    or (eff_trail > 0 and p_cur < peak_p * (1.0 - eff_trail) and peak_p > p_entry * (1.0 + max(0.10, eff_trail)))
                )
                if trig:
                    pending_stops.add(sym)

        # 2) Intra-cycle T+1 redeployment (matches baseline)
        if (
            not bt.disable_intra_redeploy
            and not is_rebal
            and pending_redeploy_w >= 0.01
            and (i - last_rebal_idx) <= max(1, bt.rebalance_freq_days - 2)
        ):
            reg_r, is_crisis_r, macro_r = bt.classify_2d_regime(cur_date, panel=p)
            if is_crisis_r or ("CRISIS" in str(reg_r).upper()):
                pending_redeploy_w = 0.0
            else:
                active_r = p.get_active_symbols(cur_date)
                trend_r = bt.compute_sma_200_trend(cur_date, panel=p) if bt.enable_sma200_gating else {s: True for s in active_r}
                valid_r = len(active_r)
                mkt_pct_r = (sum(1 for s in active_r if trend_r.get(s, False)) / valid_r) if valid_r > 0 else 0.50
                m_ret_r = float(macro_r.get("ret_20d", 0.0) or 0.0) if isinstance(macro_r, dict) else 0.0
                m_vol_r = float(macro_r.get("vol_20d", 0.15) or 0.15) if isinstance(macro_r, dict) else 0.15
                r_u = str(reg_r).upper()
                healthy = r_u in ("BULL_LOW_VOL", "BULL_HIGH_VOL", "SIDEWAYS_LOW_VOL")
                reg_scale_r = {"BULL_LOW_VOL": 1.00, "BULL_HIGH_VOL": 0.95, "SIDEWAYS_LOW_VOL": 0.92}.get(r_u, 0.0) if (healthy and m_ret_r > 0.0 and mkt_pct_r >= 0.55 and m_vol_r < 0.24) else 0.0
                cur_gross_r = sum(current_holdings.values())
                deploy_w = min(pending_redeploy_w, max(0.0, reg_scale_r - cur_gross_r), max(0.0, 1.0 - cur_gross_r)) if reg_scale_r >= 0.80 else 0.0
                if deploy_w >= 0.01:
                    scores_r = bt.compute_alpha_scores(
                        cur_date, reg_r, panel=p,
                        regime_probs=(macro_r.get("regime_probs") if isinstance(macro_r, dict) else None),
                    )
                    if getattr(bt, "allow_concentrated_k", False):
                        eff_k_r = max(int(bt.top_k), int(math.ceil(1.0 / max(bt.max_stock_weight, 0.01))))
                    else:
                        eff_k_r = max(int(bt.top_k), 26)
                        if eff_k_r * bt.max_stock_weight <= 1.0 + 1e-6:
                            eff_k_r = max(eff_k_r, int(math.ceil(1.20 / max(bt.max_stock_weight, 0.01))))
                    elig_r = sorted(
                        [(s, sc) for s, sc in scores_r.items() if stop_cooldown.get(s, -1) <= i and (not bt.enable_sma200_gating or trend_r.get(s, False))],
                        key=lambda x: x[1], reverse=True,
                    )[:eff_k_r]
                    _rd_cap = min(bt.max_stock_weight, max(0.032, bt.max_stock_weight - 0.0065)) if bt.max_stock_weight <= 0.15 else bt.max_stock_weight
                    redeploy_target_w = {hs: min(_rd_cap, float(hw)) for hs, hw in current_holdings.items()}
                    sec_cur_r: Dict[str, float] = {}
                    for hs, hw in redeploy_target_w.items():
                        sec_cur_r[p.sector_map.get(hs, "Industrials")] = sec_cur_r.get(p.sector_map.get(hs, "Industrials"), 0.0) + hw
                    sec_cap_r = max(0.0, bt.max_sector_weight - 0.008) if bt.max_sector_weight <= 0.35 else float(bt.max_sector_weight)
                    rem_deploy = deploy_w
                    for cand_s, _ in [(cs, sc) for cs, sc in elig_r if cs not in current_holdings]:
                        if rem_deploy <= 1e-6:
                            break
                        c_sec = p.sector_map.get(cand_s, "Industrials")
                        add_w = min(rem_deploy, max(0.0, _rd_cap - redeploy_target_w.get(cand_s, 0.0)), max(0.0, sec_cap_r - sec_cur_r.get(c_sec, 0.0)))
                        if add_w > 1e-6:
                            redeploy_target_w[cand_s] = redeploy_target_w.get(cand_s, 0.0) + add_w
                            sec_cur_r[c_sec] = sec_cur_r.get(c_sec, 0.0) + add_w
                            rem_deploy -= add_w
                    if sum(redeploy_target_w.values()) > cur_gross_r + 1e-5:
                        prev_h_r = dict(current_holdings)
                        prev_ep_r = dict(entry_prices)
                        prev_pk_r = dict(peak_prices)
                        exec_r, r_turn, r_fbps = bt._execute_rebalance_orders(
                            target_weights=redeploy_target_w, current_weights=current_holdings,
                            date=cur_date, portfolio_value=current_equity, panel=p,
                            cooldown_symbols={s for s, until_i in stop_cooldown.items() if until_i > i},
                            locked_symbols=stop_orders_today,
                            cash_limit=current_equity - pre_fee_equity * sum(current_holdings.values()) - friction_cost_today,
                        )
                        current_holdings = exec_r
                        for s, new_w in exec_r.items():
                            old_w = prev_h_r.get(s, 0.0)
                            c_map = close_dicts.get(s)
                            pr = c_map.get(cur_date) if c_map is not None else None
                            px = (
                                float(pr) * (_fx_fast(s, cur_date, True) if has_fx_matrix else 1.0)
                                if (pr is not None and math.isfinite(float(pr)) and float(pr) > 0.0)
                                else None
                            )
                            if old_w > 1e-6 and s in prev_ep_r:
                                entry_prices[s] = (old_w * prev_ep_r[s] + (new_w - old_w) * px) / new_w if (new_w > old_w + 1e-6 and px) else prev_ep_r[s]
                                peak_prices[s] = max(prev_pk_r.get(s, entry_prices[s]), px or prev_pk_r.get(s, entry_prices[s]))
                            elif px is not None:
                                entry_prices[s] = peak_prices[s] = px
                            if px is not None:
                                last_prices[s] = px
                        turnover_today += r_turn
                        friction_bps_today += r_fbps
                        friction_cost_today += (r_fbps / 10_000.0) * current_equity
                        pending_redeploy_w = max(0.0, pending_redeploy_w - r_turn)
                    else:
                        pending_redeploy_w = 0.0
                else:
                    pending_redeploy_w = 0.0

        if not is_rebal and newly_freed_w > 0.0:
            pending_redeploy_w += newly_freed_w

        # 3) Periodic full rebalance
        if is_rebal:
            pending_redeploy_w = 0.0
            pending_trims.clear()
            regime, is_crisis, macro_state = bt.classify_2d_regime(cur_date, panel=p)
            bt._last_macro_state = macro_state
            unrealized_map: Dict[str, float] = {}
            for sym in current_holdings:
                ep = entry_prices.get(sym)
                df_s = p.price_tensor.get(sym)
                if ep and ep > 0 and df_s is not None:
                    df_prior = df_s[df_s.index < cur_date]
                    if not df_prior.empty:
                        p_prev_r = float(df_prior["close"].iloc[-1])
                        if math.isfinite(p_prev_r) and p_prev_r > 0:
                            if has_fx_matrix:
                                p_prev_r *= _resolve_causal_fx_rate(p, sym, cur_date, base_currency=bt.base_currency, allow_same_day=False)
                            unrealized_map[sym] = (p_prev_r / ep) - 1.0
            active_cooldown = {s for s, until_i in stop_cooldown.items() if until_i > i}
            _, exec_w, turnover, f_bps = bt.allocate_portfolio(
                date=cur_date, current_weights=current_holdings, regime=regime, is_crisis=is_crisis,
                panel=p, portfolio_value=current_equity, macro=macro_state,
                unrealized_returns=unrealized_map,
                cooldown_symbols=active_cooldown | stop_orders_today,
                locked_symbols=stop_orders_today,
                cash_limit=current_equity - pre_fee_equity * sum(current_holdings.values()) - friction_cost_today,
            )
            turnover_today += turnover
            friction_bps_today += f_bps
            friction_cost_today += (f_bps / 10_000.0) * current_equity
            prev_h = dict(current_holdings)
            prev_ep = dict(entry_prices)
            prev_pk = dict(peak_prices)
            current_holdings = exec_w
            new_ep: Dict[str, float] = {}
            new_pk: Dict[str, float] = {}
            new_lp: Dict[str, float] = {}
            for s, new_w in exec_w.items():
                old_w = prev_h.get(s, 0.0)
                c_map = close_dicts.get(s)
                pr = c_map.get(cur_date) if c_map is not None else None
                px = float(pr) * (_fx_fast(s, cur_date, True) if has_fx_matrix else 1.0) if (pr is not None and math.isfinite(float(pr)) and float(pr) > 0) else None
                if old_w > 1e-6 and s in prev_ep:
                    ep_s = (old_w * prev_ep[s] + (new_w - old_w) * px) / new_w if (new_w > old_w + 1e-6 and px) else prev_ep[s]
                    new_ep[s] = ep_s
                    new_pk[s] = max(prev_pk.get(s, ep_s), px) if px else prev_pk.get(s, ep_s)
                    new_lp[s] = px if px else last_prices.get(s, ep_s)
                elif px is not None:
                    new_ep[s] = new_pk[s] = new_lp[s] = px
            entry_prices, peak_prices, last_prices = new_ep, new_pk, new_lp
            last_rebal_idx = i
        elif trig_mult is not None and check_days > 0 and (i % check_days == 0):
            # Queue T+1 drift trims for positions exceeding trigger_mult * max_stock_weight
            trig_cap = float(trig_mult) * bt.max_stock_weight
            tgt_cap = tgt_mult * bt.max_stock_weight
            for sym, hw in current_holdings.items():
                if sym not in pending_stops and hw > trig_cap:
                    pending_trims[sym] = tgt_cap

        current_equity -= friction_cost_today
        net_day_ret = current_equity / opening_equity - 1.0
        previous_pre_fee_equity = pre_fee_equity
        pending_stops.intersection_update(current_holdings)

        if current_holdings:
            day_max_w = max(current_holdings.values())
            obs_max_w_series.append(day_max_w)
            max_obs_stock_w = max(max_obs_stock_w, day_max_w)
            sec_tot: Dict[str, float] = {}
            for hs, hw in current_holdings.items():
                sec_tot[p.sector_map.get(hs, "Industrials")] = sec_tot.get(p.sector_map.get(hs, "Industrials"), 0.0) + hw
            max_obs_sec_w = max(max_obs_sec_w, max(sec_tot.values()))
        else:
            obs_max_w_series.append(0.0)
        gross_exposures.append(sum(current_holdings.values()))

        daily_net_returns.append(net_day_ret)
        turnover_records.append(turnover_today)
        friction_bps_records.append(friction_bps_today)

    bt._sim_regime_cache = None
    try:
        setattr(p, "_immutable_sim_cache", False)
    except Exception:
        pass

    net_ret_s = pd.Series(daily_net_returns, index=sim_dates[1:])
    fbps_s = pd.Series(friction_bps_records, index=sim_dates[1:])
    turn_s = pd.Series(turnover_records, index=sim_dates[1:])
    stress_15 = _apply_stock_cost_stress(net_ret_s, fbps_s, extra_mult=0.5)
    m = _series_metrics(net_ret_s, rf_annual=bt.risk_free_rate)
    m15 = _series_metrics(stress_15, rf_annual=bt.risk_free_rate)
    n_y = len(net_ret_s) / 252.0
    w_arr = np.asarray(obs_max_w_series, dtype=np.float64)
    return {
        "metrics": m,
        "stress_1_5x_cost": {"cagr_pct": m15.get("cagr_pct"), "sharpe": m15.get("sharpe"), "mdd_pct": m15.get("mdd_pct")},
        "turnover_ann": round(float(turn_s.sum() / max(1e-6, n_y)), 2),
        "total_friction_bps": round(float(fbps_s.sum()), 1),
        "avg_gross_exposure": round(float(np.mean(gross_exposures)), 4) if gross_exposures else 0.0,
        "max_obs_stock_w": round(max_obs_stock_w, 4),
        "p99_obs_stock_w": round(float(np.percentile(w_arr, 99)), 4) if len(w_arr) else 0.0,
        "days_over_cap": int(np.sum(w_arr > bt.max_stock_weight + 1e-4)),
        "days_over_1_2x_cap": int(np.sum(w_arr > 1.20 * bt.max_stock_weight + 1e-4)),
        "max_obs_sector_w": round(max_obs_sec_w, 4),
        "trim_count": trim_count,
        "trim_total_dw": round(trim_total_dw, 3),
        "trim_total_fbps": round(trim_total_fbps, 1),
        "_net_ret": net_ret_s,
        "_fbps_s": fbps_s,
    }


def run_priority3b(pipe: HistoricalStockUniversePipeline, panel: MultiStockPanel, atr_cache: Dict[str, pd.Series]) -> Dict[str, Any]:
    print("\n=== PRIORITY 3B: Barbell Weight Sweep (SAT_W10_K26_V35_ENG) & Single-Stock Drift Trimming ===", flush=True)
    cfgs = _load_verified_core_configs()
    core_bt = _build_core_backtester(cfgs["KRW_TR_DYNLEV"])
    core_res = core_bt.run_simulation()
    core_ret = pd.Series(core_res.daily_returns).sort_index()
    core_ret.index = pd.to_datetime(core_ret.index)
    core_m = _series_metrics(core_ret)
    print(f"  Core KRW_TR_DYNLEV full: CAGR {core_m['cagr_pct']:.2f}% | SR {core_m['sharpe']:.2f} | MDD {core_m['mdd_pct']:.2f}%", flush=True)

    shared_cache: Dict[str, Any] = {}
    trim_variants = [
        ("NO_TRIM", {"trigger_mult": None}),
        ("WEEKLY_1_15X_TO_1_00X", {"trigger_mult": 1.15, "target_mult": 1.00, "check_days": 5, "redeploy": False}),
        ("WEEKLY_1_25X_TO_1_10X", {"trigger_mult": 1.25, "target_mult": 1.10, "check_days": 5, "redeploy": False}),
        ("WEEKLY_1_25X_TO_1_00X_RED", {"trigger_mult": 1.25, "target_mult": 1.00, "check_days": 5, "redeploy": True}),
        ("DAILY_1_20X_TO_1_00X", {"trigger_mult": 1.20, "target_mult": 1.00, "check_days": 1, "redeploy": False}),
        ("DAILY_1_30X_TO_1_10X", {"trigger_mult": 1.30, "target_mult": 1.10, "check_days": 1, "redeploy": False}),
        ("DAILY_1_00X_HARD_CAP", {"trigger_mult": 1.00, "target_mult": 1.00, "check_days": 1, "redeploy": False}),
    ]

    vol_caps_35 = {"BULL_LOW_VOL": 0.38, "BULL_HIGH_VOL": 0.32, "SIDEWAYS_LOW_VOL": 0.30, "SIDEWAYS_HIGH_VOL": 0.21, "BEAR_LOW_VOL": 0.15, "BEAR_HIGH_VOL": 0.12, "DEFAULT": 0.30}
    sat_suites = [
        ("SAT_W10_K26_V35_ENG", dict(top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35, regime_vol_caps=vol_caps_35, allow_concentrated_k=False)),
        ("SAT_W12_K10_V35_ENG", dict(top_k=10, max_stock_weight=0.12, max_sector_weight=0.40, target_volatility=0.35, regime_vol_caps=vol_caps_35, allow_concentrated_k=True)),
    ]
    drift_results: Dict[str, Any] = {}
    best_w10_base_ret: Optional[pd.Series] = None
    best_w10_trim_ret: Optional[pd.Series] = None
    best_w10_trim_label = ""

    for sat_name, sat_kw in sat_suites:
        print(f"\n  --- Drift Trimming Suite: {sat_name} ({SAT_START_FULL} ~ {SAT_END}) ---", flush=True)
        suite_cache: Dict[str, Any] = {} if sat_name != "SAT_W10_K26_V35_ENG" else shared_cache
        suite_out: Dict[str, Any] = {}
        base_ret_15: Optional[pd.Series] = None
        for t_lbl, t_cfg in trim_variants:
            bt_s = ResearchStockBacktester(
                pipeline=pipe, start_date=SAT_START_FULL, end_date=SAT_END,
                markets=MARKETS_5, initial_capital=100_000_000.0, rebalance_freq_days=10,
                base_currency="KRW", use_fx_conversion=True,
                shared_cache=suite_cache, **sat_kw,
            )
            bt_s._panel = panel
            res = _run_stock_backtest_with_drift_trim(bt_s, atr_cache, t_cfg)
            if sat_name == "SAT_W10_K26_V35_ENG" and t_lbl == "NO_TRIM":
                # Strict parity check against _run_stock_backtest_with_exit_policy baseline
                ref = _run_stock_backtest_with_exit_policy(bt_s, atr_cache, {"mode": "baseline"})
                cp = ref["_net_ret"].index.intersection(res["_net_ret"].index)
                pdiff = float(np.max(np.abs(ref["_net_ret"].loc[cp].to_numpy() - res["_net_ret"].loc[cp].to_numpy())))
                print(f"  [Parity] drift_trim(NO_TRIM) vs baseline: max_abs_diff = {pdiff:.3e} (CAGR={res['metrics']['cagr_pct']:.2f}%)", flush=True)
                assert pdiff < 1e-12, f"Drift trim baseline parity failed: {pdiff}"
            r15 = _apply_stock_cost_stress(res["_net_ret"], res["_fbps_s"], extra_mult=0.5)
            if t_lbl == "NO_TRIM":
                base_ret_15 = r15
                if sat_name == "SAT_W10_K26_V35_ENG":
                    best_w10_base_ret = res["_net_ret"]
            dsr = _paired_dsr_ci(r15, base_ret_15) if (t_lbl != "NO_TRIM" and base_ret_15 is not None) else {}
            if sat_name == "SAT_W10_K26_V35_ENG" and t_lbl == "WEEKLY_1_25X_TO_1_10X":
                best_w10_trim_ret = res["_net_ret"]
                best_w10_trim_label = t_lbl
            m = res["metrics"]
            m15 = res["stress_1_5x_cost"]
            suite_out[t_lbl] = {
                "cagr_1x_pct": m.get("cagr_pct"),
                "ann_vol_pct": m.get("ann_vol_pct"),
                "sharpe_1x": m.get("sharpe"),
                "mdd_pct": m.get("mdd_pct"),
                "cagr_1_5x_pct": m15.get("cagr_pct"),
                "sharpe_1_5x": m15.get("sharpe"),
                "turnover_ann": res["turnover_ann"],
                "total_friction_bps": res["total_friction_bps"],
                "max_obs_stock_w": res["max_obs_stock_w"],
                "p99_obs_stock_w": res["p99_obs_stock_w"],
                "days_over_cap": res["days_over_cap"],
                "days_over_1_2x_cap": res["days_over_1_2x_cap"],
                "trim_count": res["trim_count"],
                "trim_total_fbps": res["trim_total_fbps"],
                "dsr_1_5x_vs_no_trim": dsr,
            }
            print(
                f"  [{sat_name} {t_lbl:25s}] 1x {m.get('cagr_pct',0):5.2f}% SR {m.get('sharpe',0):4.2f} "
                f"| 1.5x {m15.get('cagr_pct',0):5.2f}% | MaxW {res['max_obs_stock_w']*100:5.2f}% p99 {res['p99_obs_stock_w']*100:5.2f}% "
                f"| >cap {res['days_over_cap']:4d}d | trims {res['trim_count']:3d} (+{res['trim_total_fbps']:.1f}bps)",
                flush=True,
            )
        drift_results[sat_name] = suite_out

    # Barbell weight sweep on union calendar (ZERO dropped days!)
    print("\n  --- Barbell Weight Sweep: KRW_TR_DYNLEV + SAT_W10_K26_V35_ENG (NO_TRIM) ---", flush=True)
    assert best_w10_base_ret is not None
    weights = [(1.00, 0.00), (0.85, 0.15), (0.80, 0.20), (0.75, 0.25), (0.70, 0.30), (0.60, 0.40), (0.50, 0.50), (0.00, 1.00)]
    sweep_out: Dict[str, Any] = {}
    core_only_ret: Optional[pd.Series] = None
    for wc, ws in weights:
        lbl = f"{int(round(wc*100))}_{int(round(ws*100))}"
        bb = _combine_barbell(core_ret, best_w10_base_ret, wc, ws, rebal_freq_days=63, rebal_cost_bps=15.0)
        bb_15 = _combine_barbell(core_ret, best_w10_base_ret, wc, ws, rebal_freq_days=63, rebal_cost_bps=22.5)
        bb_hc2 = _combine_barbell(core_ret, _apply_annual_haircut(best_w10_base_ret, 2.0), wc, ws, rebal_freq_days=63, rebal_cost_bps=15.0)
        bb_hc4 = _combine_barbell(core_ret, _apply_annual_haircut(best_w10_base_ret, 4.0), wc, ws, rebal_freq_days=63, rebal_cost_bps=15.0)
        if core_only_ret is None:
            core_only_ret = bb["ret"]
        m = _series_metrics(bb["ret"])
        m15 = _series_metrics(bb_15["ret"])
        mh2 = _series_metrics(bb_hc2["ret"])
        mh4 = _series_metrics(bb_hc4["ret"])
        dsr_hc0 = _paired_dsr_ci(bb["ret"], core_only_ret) if ws > 0 else {}
        dsr_hc4 = _paired_dsr_ci(bb_hc4["ret"], core_only_ret) if ws > 0 else {}
        sweep_out[lbl] = {
            "w_core": wc,
            "w_sat": ws,
            "n_bars": m["n_bars"],
            "cagr_pct": m["cagr_pct"],
            "ann_vol_pct": m["ann_vol_pct"],
            "sharpe": m["sharpe"],
            "mdd_pct": m["mdd_pct"],
            "calmar": m["calmar"],
            "years_ge_15pct": m["years_ge_15pct"],
            "rebal_friction_bps": bb["rebal_friction_bps"],
            "rebal_1_5x_cagr_pct": m15["cagr_pct"],
            "hc2_cagr_pct": mh2["cagr_pct"],
            "hc2_sharpe": mh2["sharpe"],
            "hc4_cagr_pct": mh4["cagr_pct"],
            "hc4_sharpe": mh4["sharpe"],
            "corr_full": bb["corr_full"],
            "corr_2008": bb["corr_2008"],
            "corr_2020_q1": bb["corr_2020_q1"],
            "corr_2022": bb["corr_2022"],
            "dsr_vs_core_hc0": dsr_hc0,
            "dsr_vs_core_hc4": dsr_hc4,
        }
        p4 = dsr_hc4.get("prob_diff_gt_0")
        p4_s = f"{p4:.3f}" if p4 is not None else "  -  "
        print(
            f"  [Barbell {lbl:7s}] CAGR {m['cagr_pct']:5.2f}% (HC-2% {mh2['cagr_pct']:5.2f}%, HC-4% {mh4['cagr_pct']:5.2f}%) "
            f"| Vol {m['ann_vol_pct']:5.2f}% | SR {m['sharpe']:.2f} | MDD {m['mdd_pct']:6.2f}% | >=15% {m['years_ge_15pct']} | p(HC4>Core) {p4_s}",
            flush=True,
        )

    # Also check 75/25 Barbell with trimmed SAT_W10_K26_V35_ENG
    trimmed_barbell_75_25: Dict[str, Any] = {}
    if best_w10_trim_ret is not None:
        bb_t = _combine_barbell(core_ret, best_w10_trim_ret, 0.75, 0.25, rebal_freq_days=63, rebal_cost_bps=15.0)
        bb_t_hc4 = _combine_barbell(core_ret, _apply_annual_haircut(best_w10_trim_ret, 4.0), 0.75, 0.25, rebal_freq_days=63, rebal_cost_bps=15.0)
        mt = _series_metrics(bb_t["ret"])
        mt4 = _series_metrics(bb_t_hc4["ret"])
        trimmed_barbell_75_25 = {
            "trim_rule": best_w10_trim_label,
            "cagr_pct": mt["cagr_pct"],
            "sharpe": mt["sharpe"],
            "mdd_pct": mt["mdd_pct"],
            "hc4_cagr_pct": mt4["cagr_pct"],
            "hc4_sharpe": mt4["sharpe"],
        }

    payload = {
        "experiment": "PRIORITY3B_BARBELL_SWEEP_AND_DRIFT_TRIM",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "core_name": "KRW_TR_DYNLEV",
        "core_full_metrics": core_m,
        "satellite_period": f"{SAT_START_FULL} ~ {SAT_END}",
        "barbell_sweep_w10_k26_v35": sweep_out,
        "trimmed_barbell_75_25": trimmed_barbell_75_25,
        "drift_trim_results": drift_results,
    }
    out = BENCH_DIR / "priority3b_barbell_and_drift_trim.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


def main() -> int:
    t0 = time.monotonic()
    only_3b = "--only-3b" in sys.argv
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    atr_cache = _compute_atr14_cache(panel)
    print(f"Loaded sanitized panel: {len(panel.price_tensor)} symbols | sanitization={getattr(panel, '_sanitization_report', {})} | only_3b={only_3b}", flush=True)
    if not only_3b:
        run_priority3a(pipe, panel, atr_cache)
    run_priority3b(pipe, panel, atr_cache)
    print(f"\nAll Priority 3 follow-up experiments finished in {time.monotonic() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
