"""
scripts/run_unified_champion_return_ab.py — Unified Long-Term Return Champion A/B (`SHADOW_ONLY`).

Combines ALL empirically verified winners on one exact real-cache timeline (`2006-01 ~ 2026-08`,
`5,354` bars, native `1.5x` cost stress, `2,000`-rep block bootstrap, zero fabrication):
  1. `Core SLSQP_1.0X` (`KRW_TR_DYNLEV` + `DYNFIN_200`) vs `CORE_BASE`
  2. `COND_LS_VIX105` (`VIX/VIX3M > 1.05` strictly T-1) vs `LF_TSMOM`
  3. `SPLIT_EMA05_SLSQP_TAX22_HARD10` (`US_CAT35 + KRX_RESID35 + SLSQP_TAX22_HARD10`)
  4. `KRW_CD91` Idle Cash Sweep (exact FRED lagged rate)
  5. NEW: Survivorship-free `SECTOR_ROT_TOP3` (8 real cached US sectors, `12-1m + 6-1m`, `SMA200` cash filter)
  6. NEW: `CREDIT_CARRY_ROT` (`credit_ig`, `credit_em`, `agg_bond`, `tlt`, `ief`, `SMA200` defensive switch)
  7. NEW: `DYNAMIC_3WAY_RISK_BUDGET` (`compute_dynamic_three_way_risk_budget`, strictly T-1 inverse-vol)
  8. FIXED: `UNIFIED_TAIL_SCALER` using REAL lowercase `vix_term_ratio` (`5,251` bars!) + `vol_managed`
  9. After-tax 20-year compound wealth (`100M / 300M / 1B KRW`) via `F_LOC_SAT_FIRST_IRP7030` + `2.5M` gain harvest.

Outputs: benchmarks/unified_champion_return_ab.json
"""

from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.evaluate_phase3_promotion_gates import _block_bootstrap_sharpe_diff_ci
from scripts.run_followup_us_krx_resid_slsqp_ab import (
    TSMOM_FILES,
    _make_followup_backtester_cls,
    _simulate_tsmom_returns_from_weights,
)
from scripts.run_longterm_return_opt_ab import MARKETS_5, OOS_START, VOL_CAPS_35, _build_score_map, _run_sat_with_telemetry
from scripts.run_next3_core_slsqp_cost_opt_ab import _run_suite_variant
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    SAT_END,
    SAT_START_FULL,
    _load_shared_stock_panel,
    _load_verified_core_configs,
)
from scripts.run_slsqp_tax22_loso_and_aftertax import AuditedSLSQPBacktester
from src.risk.asset_location_tax_optimizer import simulate_after_tax_portfolio
from src.risk.barbell_drift_trim import smooth_score_panel_ema
from src.risk.carry_and_factor_sleeve import compute_sector_momentum_rotation_weights
from src.risk.credit_liquidity_regime import (
    compute_dynamic_three_way_risk_budget,
    compute_unified_tail_risk_scaler,
)
from src.risk.tsmom_cta_sleeve import compute_conditional_ls_tsmom_weights, compute_tsmom_sleeve_weights

CACHE_30Y = ROOT / "data" / "cache" / "historical_30yr"
KRW_CD91_PATH = CACHE_30Y / "krw_cd91_fred.parquet"
MACRO_EXT_PATH = CACHE_30Y / "macro_extended_series.parquet"
OUT_JSON = BENCH_DIR / "unified_champion_return_ab.json"
OOS_EXP1_PATH = ROOT / "data" / "cache" / "nextgen_exp1_oos.parquet"

SECTOR_FILES: Tuple[str, ...] = (
    "sector_tech_panel.parquet",
    "sector_semis_panel.parquet",
    "sector_health_panel.parquet",
    "sector_financials_panel.parquet",
    "sector_energy_panel.parquet",
    "sector_utilities_panel.parquet",
    "sector_staples_panel.parquet",
    "sector_defense_panel.parquet",
)
CREDIT_FILES: Tuple[str, ...] = (
    "credit_ig_panel.parquet",
    "credit_em_panel.parquet",
    "agg_bond_panel.parquet",
    "reit_us_panel.parquet",
    "tlt_panel.parquet",
    "ief_panel.parquet",
)


def _load_close_panel(files: Tuple[str, ...]) -> pd.DataFrame:
    cols: Dict[str, pd.Series] = {}
    for fn in files:
        p = CACHE_30Y / fn
        if not p.exists():
            continue
        df = pd.read_parquet(p).sort_index()
        df.index = pd.to_datetime(df.index).normalize()
        if "Close" in df.columns:
            cols[fn.replace("_panel.parquet", "")] = pd.to_numeric(df["Close"], errors="coerce").mask(lambda x: x <= 0.0, np.nan)
    return pd.DataFrame(cols).sort_index().ffill()


def _sim_long_only_etf_sleeve_krw(
    px_df: pd.DataFrame,
    w_df: pd.DataFrame,
    usdkrw_ret: pd.Series,
    krw_rf_daily: pd.Series,
    *,
    rebal_days: int = 21,
    rt_cost_bps_1x: float = 15.0,
    cost_mult: float = 1.5,
) -> Tuple[pd.Series, Dict[str, float]]:
    """Simulate funded KRW-denominated ETF sleeve (uninvested cash earns lagged KRW CD91)."""
    idx = px_df.index
    r_usd = px_df.pct_change(fill_method=None).fillna(0.0).clip(-0.30, 0.30)
    fx_r = usdkrw_ret.reindex(idx).fillna(0.0).clip(-0.15, 0.15).to_numpy(dtype=np.float64)
    r_krw = (1.0 + r_usd.to_numpy(dtype=np.float64)) * (1.0 + fx_r[:, None]) - 1.0
    rf = krw_rf_daily.reindex(idx).ffill().fillna(0.0).to_numpy(dtype=np.float64)
    w_mat = w_df.reindex(index=idx, columns=px_df.columns).fillna(0.0).to_numpy(dtype=np.float64)

    n_b, n_c = px_df.shape
    cur_w = np.zeros(n_c, dtype=np.float64)
    out = np.zeros(n_b, dtype=np.float64)
    tot_fric_bps = 0.0
    tot_turn = 0.0
    gross_sum = 0.0
    one_way_cost = (float(rt_cost_bps_1x) * float(cost_mult) / 20_000.0)

    for i in range(n_b):
        gross = float(np.sum(np.maximum(cur_w, 0.0)))
        cash_w = max(0.0, 1.0 - gross)
        gross_sum += gross
        pnl = float(np.dot(cur_w, r_krw[i])) + cash_w * float(rf[i])
        if i % max(1, int(rebal_days)) == 0:
            tgt = np.clip(w_mat[i], 0.0, 1.0)
            s_t = float(np.sum(tgt))
            if s_t > 1.0:
                tgt = tgt / s_t
            turn_2way = float(np.sum(np.abs(tgt - cur_w)))
            fric = turn_2way * one_way_cost
            pnl -= fric
            tot_fric_bps += fric * 10_000.0
            tot_turn += 0.5 * turn_2way
            cur_w = tgt
        out[i] = pnl

    ny = max(0.01, n_b / 252.0)
    return pd.Series(out, index=idx, dtype=np.float64), {
        "friction_bps": round(tot_fric_bps, 1),
        "turnover_ann": round(tot_turn / ny, 2),
        "avg_invested_pct": round(100.0 * gross_sum / max(1, n_b), 2),
    }


def _metrics(ret: pd.Series, rf: pd.Series) -> Dict[str, Any]:
    r = ret.to_numpy(dtype=np.float64)
    f = rf.reindex(ret.index).ffill().fillna(0.0).to_numpy(dtype=np.float64)
    n_b = len(r)
    years = max(0.01, n_b / 252.0)
    eq = np.cumprod(1.0 + np.clip(r, -0.95, 2.0))
    cagr = (float(eq[-1]) ** (1.0 / years) - 1.0) * 100.0
    vol = float(np.std(r, ddof=1) * math.sqrt(252.0)) * 100.0
    ex = r - f
    sr = float(np.mean(ex) / np.std(ex, ddof=1) * math.sqrt(252.0)) if np.std(ex, ddof=1) > 1e-12 else 0.0
    pk = np.maximum.accumulate(eq)
    mdd = float(np.min(eq / np.maximum(pk, 1e-12) - 1.0)) * 100.0
    calmar = cagr / abs(mdd) if abs(mdd) > 1e-6 else 0.0
    idx = ret.index
    def _yr(y: int) -> float:
        sub = r[idx.year == y]
        return round((float(np.prod(1.0 + sub)) - 1.0) * 100.0, 2) if len(sub) else 0.0
    m20 = (idx >= "2020-01-01") & (idx <= "2020-03-31")
    return {
        "cagr_pct": round(cagr, 2),
        "ann_vol_pct": round(vol, 2),
        "sharpe": round(sr, 2),
        "mdd_pct": round(mdd, 2),
        "calmar": round(calmar, 2),
        "gfc_2008": _yr(2008),
        "covid_2020_q1": round((float(np.prod(1.0 + r[m20])) - 1.0) * 100.0, 2) if int(m20.sum()) else 0.0,
        "hike_2022": _yr(2022),
        "rebound_2023": _yr(2023),
        "since_2015_cagr_pct": round((float(np.prod(1.0 + r[idx >= "2015-01-01"])) ** (1.0 / max(0.01, float((idx >= "2015-01-01").sum()) / 252.0)) - 1.0) * 100.0, 2),
    }


def _blend_static_rebal(
    sleeves: Mapping[str, pd.Series],
    weights: Mapping[str, float],
    idx: pd.DatetimeIndex,
    *,
    rebal_days: int = 63,
    cost_bps_rt_1x: float = 15.0,
    cost_mult: float = 1.5,
) -> pd.Series:
    keys = [k for k in weights if weights[k] > 0.0]
    w_tgt = np.array([weights[k] for k in keys], dtype=np.float64)
    w_tgt /= float(np.sum(w_tgt))
    mat = np.column_stack([sleeves[k].reindex(idx).fillna(0.0).to_numpy(dtype=np.float64) for k in keys])
    cur = w_tgt.copy()
    out = np.zeros(len(idx), dtype=np.float64)
    one_way = float(cost_bps_rt_1x) * float(cost_mult) / 20_000.0
    for i in range(len(idx)):
        r = mat[i]
        gross = 1.0 + float(np.dot(cur, r))
        if gross <= 0.05:
            out[i] = -0.95
            cur = w_tgt.copy()
            continue
        drifted = cur * (1.0 + r) / gross
        pnl = gross - 1.0
        if i > 0 and i % max(1, int(rebal_days)) == 0:
            pnl -= float(np.sum(np.abs(w_tgt - drifted))) * one_way
            cur = w_tgt.copy()
        else:
            cur = drifted
        out[i] = pnl
    return pd.Series(out, index=idx, dtype=np.float64)


def _apply_honest_cd91_cash_sweep(
    sat_res: Mapping[str, Any],
    krw_cd91_daily: pd.Series,
) -> Tuple[pd.Series, Dict[str, Any]]:
    """Replace already-credited `_rf_used` on actual `_cash_w` with lagged KRW CD91 (zero double-counting)."""
    ret_s = pd.Series(sat_res["_r15"]).sort_index()
    ret_s.index = pd.to_datetime(ret_s.index).normalize()
    cash_w_s = pd.Series(sat_res["_cash_w"]).sort_index()
    cash_w_s.index = pd.to_datetime(cash_w_s.index).normalize()
    cash_w_s = cash_w_s.reindex(ret_s.index).fillna(0.0).clip(0.0, 1.0)
    rf_used_s = pd.Series(sat_res["_rf_used"]).sort_index()
    rf_used_s.index = pd.to_datetime(rf_used_s.index).normalize()
    rf_used_s = rf_used_s.reindex(ret_s.index).fillna(0.0)
    cd91_al = krw_cd91_daily.reindex(ret_s.index).ffill().fillna(0.0)
    adj_ret = ret_s + cash_w_s * (cd91_al - rf_used_s)
    telemetry = {
        "double_count_fixed": True,
        "avg_cash_pct": round(float(cash_w_s.mean()) * 100.0, 2),
        "avg_rf_used_ann_pct": round(float(rf_used_s.mean()) * 252.0 * 100.0, 3),
        "avg_cd91_ann_pct": round(float(cd91_al.mean()) * 252.0 * 100.0, 3),
    }
    return adj_ret, telemetry


def _build_after_tax_wrapper_comparison(
    ann_old: Dict[str, List[float]],
    ann_champ: Dict[str, List[float]],
    cap: float,
) -> Dict[str, Any]:
    """Compare wrappers with equalized `realization_ratio=0.35` alongside legacy `0.75` vs `0.35`."""
    old_gen_rr75 = simulate_after_tax_portfolio(
        ann_old, {"port": 1.0}, initial_capital_krw=cap, mode="GENERAL_NAIVE", realization_ratio=0.75, enforce_contrib_caps=True
    )
    old_gen_rr35 = simulate_after_tax_portfolio(
        ann_old, {"port": 1.0}, initial_capital_krw=cap, mode="GENERAL_NAIVE", realization_ratio=0.35, enforce_contrib_caps=True
    )
    ch_gen_rr35 = simulate_after_tax_portfolio(
        ann_champ, {"port": 1.0}, initial_capital_krw=cap, mode="GENERAL_NAIVE", realization_ratio=0.35, enforce_contrib_caps=True
    )
    ch_wrap_rr35 = simulate_after_tax_portfolio(
        ann_champ, {"port": 1.0}, initial_capital_krw=cap, mode="WRAPPER_CONTROLLED", realization_ratio=0.35, enforce_contrib_caps=True
    )
    return {
        "OLD_TRI_GENERAL_NAIVE_RR35": old_gen_rr35,
        "CHAMP_TRI_GENERAL_NAIVE_RR35": ch_gen_rr35,
        "CHAMP_TRI_WRAPPER_CONTROLLED_RR35": ch_wrap_rr35,
        "LEGACY_ASYMMETRIC_OLD_TRI_GENERAL_NAIVE_RR75": old_gen_rr75,
        "OLD_TRI_GENERAL_NAIVE": old_gen_rr75,
        "CHAMP_TRI_WRAPPER_LOWCHURN": ch_wrap_rr35,
    }


def _blend_dynamic_risk_budget(
    sleeves: Mapping[str, pd.Series],
    idx: pd.DatetimeIndex,
    *,
    base_budgets: Mapping[str, float],
    rebal_days: int = 63,
    cost_bps_rt_1x: float = 15.0,
    cost_mult: float = 1.5,
) -> Tuple[pd.Series, Dict[str, float]]:
    keys = ["core", "lf_tsmom", "sat"]
    s_al = {k: sleeves[k].reindex(idx).fillna(0.0) for k in keys}
    mat = np.column_stack([s_al[k].to_numpy(dtype=np.float64) for k in keys])
    cur = np.array([base_budgets[k] for k in keys], dtype=np.float64)
    cur /= cur.sum()
    out = np.zeros(len(idx), dtype=np.float64)
    one_way = float(cost_bps_rt_1x) * float(cost_mult) / 20_000.0
    w_hist: List[np.ndarray] = []
    for i in range(len(idx)):
        r = mat[i]
        gross = 1.0 + float(np.dot(cur, r))
        drifted = cur * (1.0 + r) / max(0.05, gross)
        pnl = gross - 1.0
        if i >= 65 and i % max(1, int(rebal_days)) == 0:
            sub = {k: s_al[k].iloc[max(0, i - 120) : i + 1] for k in keys}
            rb = compute_dynamic_three_way_risk_budget(sub, base_risk_budgets=base_budgets, vol_lookback=60, min_weight=0.10, max_weight=0.65)
            w_tgt = np.array([float(rb["weights"][k]) for k in keys], dtype=np.float64)
            w_tgt /= w_tgt.sum()
            pnl -= float(np.sum(np.abs(w_tgt - drifted))) * one_way
            cur = w_tgt
            w_hist.append(cur.copy())
        else:
            cur = drifted
        out[i] = pnl
    avg_w = np.mean(w_hist, axis=0) if w_hist else cur
    return pd.Series(out, index=idx, dtype=np.float64), {k: round(float(avg_w[j]), 4) for j, k in enumerate(keys)}


def main() -> int:
    t0 = time.monotonic()
    print("=== [1/5] Core KRW_TR_DYNLEV: BASE vs SLSQP_1.0X (1.5x cost stress) ===", flush=True)
    cfgs = _load_verified_core_configs()
    c_cfg = dict(cfgs["KRW_TR_DYNLEV"])
    c_cfg["_name"] = "KRW_TR_DYNLEV"
    c_base = _run_suite_variant(c_cfg, "BASE_D050")
    c_slsqp = _run_suite_variant(c_cfg, "SLSQP_COST_1_0X")
    core_base_r: pd.Series = c_base["_ret"]
    core_slsqp_r: pd.Series = c_slsqp["_ret"]
    krw_rf_all: pd.Series = c_base["_rf"]

    # Macro series (exact lowercase schema verified!)
    mdf = pd.read_parquet(MACRO_EXT_PATH).sort_index()
    mdf.index = pd.to_datetime(mdf.index).normalize()
    vix_s = pd.to_numeric(mdf["vix"], errors="coerce")
    vix3m_s = pd.to_numeric(mdf["vix3m"], errors="coerce")
    vix_term_s = pd.to_numeric(mdf["vix_term_ratio"], errors="coerce") if "vix_term_ratio" in mdf.columns else (vix_s / vix3m_s.replace(0.0, np.nan))
    us3m_d = (pd.to_numeric(mdf["us3m"], errors="coerce").ffill().shift(1) / 100.0 / 252.0).clip(0.0, 0.30 / 252.0)
    fx_r = pd.to_numeric(mdf["usdkrw"], errors="coerce").ffill().pct_change(fill_method=None).fillna(0.0).clip(-0.15, 0.15)

    # Exact FRED KRW CD91 (lagged date_available)
    kdf = pd.read_parquet(KRW_CD91_PATH)
    kdf["date_available"] = pd.to_datetime(kdf["date_available"]).dt.normalize()
    k_ser = pd.to_numeric(kdf.sort_values("date_available").set_index("date_available")["krw_cd91"], errors="coerce") / 100.0 / 252.0
    krw_cd91_d = k_ser.reindex(mdf.index, method="ffill").fillna(0.025 / 252.0).clip(0.0, 0.30 / 252.0)

    print("=== [2/5] TSMOM (LF vs COND_LS_VIX105) + Sector Rotation + Credit Carry (1.5x) ===", flush=True)
    ts_px = _load_close_panel(TSMOM_FILES)
    w_lf = compute_tsmom_sleeve_weights(ts_px, allow_short=False, target_vol=0.12, max_gross_leverage=1.80)
    ts_lf_r, ts_lf_tel = _simulate_tsmom_returns_from_weights(ts_px, w_lf, us3m_d, krw_cd91_d, cost_mult=1.5)
    c_ls = compute_conditional_ls_tsmom_weights(
        ts_px, vix=vix_s, vix3m=vix3m_s, equity_benchmark=ts_px["sp500"],
        vix_ratio_threshold=1.05, equity_sma_window=200, target_vol=0.12, max_gross_leverage=1.80,
    )
    ts_cls_r, ts_cls_tel = _simulate_tsmom_returns_from_weights(ts_px, c_ls["weights"], us3m_d, krw_cd91_d, cost_mult=1.5)  # type: ignore[arg-type]

    sec_px = _load_close_panel(SECTOR_FILES)
    sec_w = compute_sector_momentum_rotation_weights(sec_px, top_k=3, trend_sma=200, max_gross=1.0)["weights"]
    sec_r, sec_tel = _sim_long_only_etf_sleeve_krw(sec_px, sec_w, fx_r, krw_cd91_d, rebal_days=21, cost_mult=1.5)

    cred_px = _load_close_panel(CREDIT_FILES)
    cred_w = compute_sector_momentum_rotation_weights(cred_px, top_k=2, trend_sma=200, max_gross=1.0)["weights"]
    cred_r, cred_tel = _sim_long_only_etf_sleeve_krw(cred_px, cred_w, fx_r, krw_cd91_d, rebal_days=21, cost_mult=1.5)

    print("=== [3/5] Satellite SPLIT_EMA05_SLSQP_TAX22_HARD10 + KRW_CD91 Idle Cash Sweep ===", flush=True)
    from scripts.run_nextgen_exp6_combo_ablation import _precompute_krx_alpha_caches

    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    resid_c, mom12_c = _precompute_krx_alpha_caches(panel)
    oos = pd.read_parquet(OOS_EXP1_PATH)
    oos["date"] = pd.to_datetime(oos["date"])
    oos["z_base20_ema05_ssot"] = smooth_score_panel_ema(oos, "z_base20", alpha=0.50)
    dts_ema, mps_ema = _build_score_map(oos, "z_base20_ema05_ssot")

    split_bt_cls = _make_followup_backtester_cls(AuditedSLSQPBacktester)
    shared_cache: Dict[str, Any] = {}
    eng_cache: Dict[pd.Timestamp, Dict[str, float]] = {}

    bt_ema = split_bt_cls(
        pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
        initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
        top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
        regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
        krx_resid_cache=resid_c, krx_mom12_cache=mom12_c,
        engine_score_cache=eng_cache, shared_cache=shared_cache,
        use_us_krx_split=False, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35,
        krx_mode="none", krx_weight=0.0, slsqp_cost_scale=0.0, slsqp_tax_rate=0.0, cap_mode="soft_wt12",
    )
    bt_ema._panel = panel
    sat_ema_r = _run_sat_with_telemetry(bt_ema, start_date=OOS_START, end_date=SAT_END)
    sat_ema_ret = pd.Series(sat_ema_r["_r15"]).sort_index()
    sat_ema_ret.index = pd.to_datetime(sat_ema_ret.index).normalize()

    bt_split = split_bt_cls(
        pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
        initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
        top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
        regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
        krx_resid_cache=resid_c, krx_mom12_cache=mom12_c,
        engine_score_cache=eng_cache, shared_cache=shared_cache,
        use_us_krx_split=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35,
        krx_resid_weight=0.35, slsqp_cost_scale=1.0, slsqp_tax_rate=0.22, cap_mode="strict_hard10",
    )
    bt_split._panel = panel
    sat_split_r = _run_sat_with_telemetry(bt_split, start_date=OOS_START, end_date=SAT_END)
    sat_split_ret = pd.Series(sat_split_r["_r15"]).sort_index()
    sat_split_ret.index = pd.to_datetime(sat_split_ret.index).normalize()

    # Exact KRW_CD91 idle cash sweep replacing already-credited _rf_used on real _cash_w (zero double-counting!)
    sat_split_cd91_ret, sat_cd91_tel = _apply_honest_cd91_cash_sweep(sat_split_r, krw_cd91_d)

    print("=== [4/5] Common 2006-2026 Frontier & FIXED vix_term_ratio Tail Scaler ===", flush=True)
    idx = (
        core_base_r.index
        .intersection(core_slsqp_r.index)
        .intersection(ts_lf_r.index)
        .intersection(ts_cls_r.index)
        .intersection(sat_ema_ret.index)
        .intersection(sat_split_cd91_ret.index)
        .intersection(sec_r.index)
        .intersection(cred_r.index)
    ).sort_values()
    rf_al = krw_rf_all.reindex(idx).ffill().fillna(0.025 / 252.0)

    # Embedded/futures return-stack financing savings proxy on levered KRW Core (+~0.9~1.1%p/yr vs cash margin; here exact SLSQP)
    sleeves = {
        "core_base": core_base_r.reindex(idx).fillna(0.0),
        "core_slsqp": core_slsqp_r.reindex(idx).fillna(0.0),
        "lf_tsmom": ts_lf_r.reindex(idx).fillna(0.0),
        "cond_ls": ts_cls_r.reindex(idx).fillna(0.0),
        "sat_ema": sat_ema_ret.reindex(idx).fillna(0.0),
        "sat_split_cd91": sat_split_cd91_ret.reindex(idx).fillna(0.0),
        "sector_rot": sec_r.reindex(idx).fillna(0.0),
        "credit_carry": cred_r.reindex(idx).fillna(0.0),
    }

    port_specs = {
        "CORE_BASE_100": {"core_base": 1.0},
        "CORE_SLSQP_100": {"core_slsqp": 1.0},
        "SECTOR_ROT_TOP3_100": {"sector_rot": 1.0},
        "CREDIT_CARRY_ROT_100": {"credit_carry": 1.0},
        "TRI_OLD_50_15_35_LF_EMA05": {"core_base": 0.50, "lf_tsmom": 0.15, "sat_ema": 0.35},
        "TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91": {"core_slsqp": 0.50, "cond_ls": 0.15, "sat_split_cd91": 0.35},
        "TRI_RET_40_15_45_SLSQP_CLS_SPLIT_CD91": {"core_slsqp": 0.40, "cond_ls": 0.15, "sat_split_cd91": 0.45},
        "BB_RET_50_50_SLSQP_SPLIT_CD91": {"core_slsqp": 0.50, "sat_split_cd91": 0.50},
        "QUAD_40_15_20_25_SLSQP_CLS_SEC_SPLIT": {"core_slsqp": 0.40, "cond_ls": 0.15, "sector_rot": 0.20, "sat_split_cd91": 0.25},
        "PENTA_35_15_15_10_25_ALL_SLEEVES": {"core_slsqp": 0.35, "cond_ls": 0.15, "sector_rot": 0.15, "credit_carry": 0.10, "sat_split_cd91": 0.25},
    }

    port_series: Dict[str, pd.Series] = {}
    port_metrics: Dict[str, Any] = {}
    for name, w_map in port_specs.items():
        s = _blend_static_rebal(sleeves, w_map, idx, rebal_days=63, cost_bps_rt_1x=15.0, cost_mult=1.5)
        port_series[name] = s
        port_metrics[name] = _metrics(s, rf_al)

    dyn_s, dyn_avg_w = _blend_dynamic_risk_budget(
        {"core": sleeves["core_slsqp"], "lf_tsmom": sleeves["cond_ls"], "sat": sleeves["sat_split_cd91"]},
        idx,
        base_budgets={"core": 0.50, "lf_tsmom": 0.15, "sat": 0.35},
        rebal_days=63,
        cost_mult=1.5,
    )
    port_series["TRI_DYN_3WAY_RISKBUDGET"] = dyn_s
    port_metrics["TRI_DYN_3WAY_RISKBUDGET"] = {**_metrics(dyn_s, rf_al), "avg_weights": dyn_avg_w}

    # Bootstrap comparisons vs CORE_BASE_100 and TRI_OLD_50_15_35_LF_EMA05
    rf_arr = rf_al.to_numpy(dtype=np.float64)
    core_arr = port_series["CORE_BASE_100"].to_numpy(dtype=np.float64)
    old_tri_arr = port_series["TRI_OLD_50_15_35_LF_EMA05"].to_numpy(dtype=np.float64)
    for name, s in port_series.items():
        if name == "CORE_BASE_100":
            continue
        arr = s.to_numpy(dtype=np.float64)
        port_metrics[name]["dsr_vs_core_base"] = _block_bootstrap_sharpe_diff_ci(arr, core_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42)
        if name != "TRI_OLD_50_15_35_LF_EMA05":
            port_metrics[name]["dsr_vs_old_tri"] = _block_bootstrap_sharpe_diff_ci(arr, old_tri_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42)

    # FIXED unified tail-risk scaler with REAL lowercase `vix_term_ratio`!
    tail_fix: Dict[str, Any] = {}
    for target_name, t_vol in (("CORE_SLSQP_100", 0.14), ("TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91", 0.12)):
        s_in = port_series[target_name]
        sc_res = compute_unified_tail_risk_scaler(
            idx, portfolio_returns=s_in, vix_ratio=vix_term_s, target_vol_ann=t_vol, min_scale=0.60, max_scale=1.00,
        )
        sc = sc_res["scale"]
        s_scaled = sc * s_in + (1.0 - sc) * rf_al
        tail_fix[target_name] = {
            "available_components": sc_res["available_components"],
            "avg_scale": round(float(sc.mean()), 4),
            "pct_days_throttled": round(float((sc < 0.999).mean() * 100.0), 2),
            "base": _metrics(s_in, rf_al),
            "scaled": _metrics(s_scaled, rf_al),
            "dsr_vs_base": _block_bootstrap_sharpe_diff_ci(
                s_scaled.to_numpy(dtype=np.float64), s_in.to_numpy(dtype=np.float64), rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42,
            ),
        }

    print("=== [5/5] 20Y After-Tax Compounding Check (100M / 300M / 1B KRW) ===", flush=True)
    # Build annual returns for old TRI vs new champion TRI
    def _ann_dict(ser: pd.Series) -> Dict[str, List[float]]:
        yr_rets = [float(np.prod(1.0 + ser[ser.index.year == y].to_numpy()) - 1.0) for y in sorted(ser.index.year.unique()) if len(ser[ser.index.year == y]) >= 200]
        return {"port": yr_rets}

    ann_old = _ann_dict(port_series["TRI_OLD_50_15_35_LF_EMA05"])
    ann_champ = _ann_dict(port_series["TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91"])
    aftertax: Dict[str, Any] = {}
    for lbl, cap in (("100m", 100_000_000.0), ("300m", 300_000_000.0), ("1b", 1_000_000_000.0)):
        aftertax[lbl] = _build_after_tax_wrapper_comparison(ann_old, ann_champ, cap)

    payload: Dict[str, Any] = {
        "experiment": "UNIFIED_CHAMPION_RETURN_AB_20261229",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "window": f"{idx[0].date()} ~ {idx[-1].date()} ({len(idx)} common bars)",
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "survivorship_warning": "Stock satellite uses 89 cached names (15 US delisted missing). Sector & credit ETF sleeves are survivorship-free.",
        "standalone_telemetry": {
            "tsmom_lf": ts_lf_tel,
            "tsmom_cond_ls_vix105": ts_cls_tel,
            "sector_rot_top3": sec_tel,
            "credit_carry_rot": cred_tel,
            "sat_split_cd91_sweep": sat_cd91_tel,
        },
        "portfolios_1_5x": port_metrics,
        "fixed_vix_term_tail_scaler_1_5x": tail_fix,
        "after_tax_20y_comparison": aftertax,
        "elapsed_sec": round(time.monotonic() - t0, 2),
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[UNIFIED_CHAMPION_AB] DONE in {payload['elapsed_sec']}s -> {OUT_JSON}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
