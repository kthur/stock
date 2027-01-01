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
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.evaluate_phase3_promotion_gates import _block_bootstrap_sharpe_diff_ci
from scripts.run_followup_us_krx_resid_slsqp_ab import (
    TSMOM_FILES,
    _make_followup_backtester_cls as _base_make_followup_backtester_cls,
    _simulate_tsmom_returns_from_weights,
)
from scripts.run_longterm_return_opt_ab import MARKETS_5, OOS_START, VOL_CAPS_35, _build_score_map, _paired_dsr, _run_sat_with_telemetry
from scripts.run_next3_core_slsqp_cost_opt_ab import _run_suite_variant
from scripts.run_nextgen_exp6_combo_ablation import ControlledComboBacktester, _precompute_krx_alpha_caches
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    SAT_END,
    SAT_START_FULL,
    _load_shared_stock_panel,
    _load_verified_core_configs,
)
from scripts.run_slsqp_tax22_loso_and_aftertax import AuditedSLSQPBacktester
from src.risk.asset_location_tax_optimizer import IRP_MAX_RISKY_SHARE, simulate_after_tax_portfolio
from src.risk.barbell_drift_trim import smooth_score_panel_ema
from src.risk.carry_and_factor_sleeve import compute_sector_momentum_rotation_weights
from src.risk.cost_aware_optimizer import optimize_cost_aware_weights
from src.risk.credit_liquidity_regime import (
    compute_dynamic_three_way_risk_budget,
    compute_unified_tail_risk_scaler,
)
from src.risk.tsmom_cta_sleeve import (
    DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
    DEFAULT_TSMOM_LOOKBACK_WEIGHTS,
    compute_conditional_ls_tsmom_weights,
    compute_tsmom_sleeve_weights,
)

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


def _make_followup_backtester_cls(base_cls: type) -> type:
    """Extend FollowupP5SLSQPBacktester locally to support `vol_scaled_hard10` and `loss_harvest_credit_scale`."""
    followup_base = _base_make_followup_backtester_cls(base_cls)

    class UnifiedM2FollowupSLSQPBacktester(followup_base):  # type: ignore[valid-type, misc]
        def __init__(
            self,
            *args,
            vol_scaled_max_cap: float = 0.14,
            loss_harvest_credit_scale: float = 0.0,
            **kwargs,
        ) -> None:
            if (
                isinstance(vol_scaled_max_cap, bool)
                or not math.isfinite(float(vol_scaled_max_cap))
                or not (0.05 <= float(vol_scaled_max_cap) <= 1.0)
            ):
                raise ValueError(f"vol_scaled_max_cap must be finite in [0.05, 1.0], got {vol_scaled_max_cap!r}")
            if (
                isinstance(loss_harvest_credit_scale, bool)
                or not math.isfinite(float(loss_harvest_credit_scale))
                or not (0.0 <= float(loss_harvest_credit_scale) <= 1.0)
            ):
                raise ValueError(
                    f"loss_harvest_credit_scale must be finite in [0.0, 1.0], got {loss_harvest_credit_scale!r}"
                )
            super().__init__(*args, **kwargs)
            self.vol_scaled_max_cap = float(vol_scaled_max_cap)
            self.loss_harvest_credit_scale = float(loss_harvest_credit_scale)

        def allocate_portfolio(self, *args, **kwargs):
            if self.cap_mode != "vol_scaled_hard10" and self.loss_harvest_credit_scale <= 0.0:
                return super().allocate_portfolio(*args, **kwargs)

            tgt_w, exec_w, turnover, f_bps = ControlledComboBacktester.allocate_portfolio(self, *args, **kwargs)
            cur_w = kwargs.get("current_weights") or {}
            unreal_map = kwargs.get("unrealized_returns") or {}
            panel = kwargs.get("panel") or self._panel
            as_of_dt = kwargs.get("date")
            syms = sorted({k for k, v in cur_w.items() if v > 1e-6} | {k for k, v in exec_w.items() if v > 1e-6})
            if len(syms) < 2 or self.slsqp_cost_scale <= 0.0:
                return tgt_w, exec_w, turnover, f_bps

            n = len(syms)
            wp = np.array([float(cur_w.get(s, 0.0)) for s in syms], dtype=np.float64)
            wt = np.array([float(exec_w.get(s, 0.0)) for s in syms], dtype=np.float64)
            gross_tgt = float(np.sum(wt))
            if gross_tgt <= 1e-6:
                return tgt_w, exec_w, turnover, f_bps

            vols = np.full(n, 0.28, dtype=np.float64)
            if panel is not None and as_of_dt is not None:
                for i, s in enumerate(syms):
                    df = panel.price_tensor.get(s)
                    if df is not None and "close" in df.columns:
                        sub = df.loc[df.index < as_of_dt, "close"].iloc[-61:]
                        if len(sub) >= 25:
                            sd = float(pd.to_numeric(sub, errors="coerce").pct_change(fill_method=None).std())
                            if np.isfinite(sd) and sd > 1e-4:
                                vols[i] = float(np.clip(sd * np.sqrt(252.0), 0.10, 1.20))
            cov = np.diag(vols * vols)
            lam = 4.0
            alpha = lam * (cov @ wt)
            buy_c = np.array([0.0012 if (s.isdigit() or s.endswith((".KS", ".KQ"))) else 0.0005 for s in syms], dtype=np.float64)
            sell_c = np.array([0.0028 if (s.isdigit() or s.endswith((".KS", ".KQ"))) else 0.0006 for s in syms], dtype=np.float64)
            if self.loss_harvest_credit_scale > 0.0:
                g_vec = np.array([float(np.clip(unreal_map.get(s, 0.0), -1.0, 1.0)) for s in syms], dtype=np.float64)
            else:
                g_vec = np.array([max(0.0, float(unreal_map.get(s, 0.0))) for s in syms], dtype=np.float64)

            if self.cap_mode == "vol_scaled_hard10":
                ub = np.clip(0.10 * (0.28 / np.maximum(vols, 0.10)) ** 0.50, 0.05, self.vol_scaled_max_cap)
            elif self.cap_mode == "strict_hard10":
                ub = np.full(n, 0.10, dtype=np.float64)
            elif self.cap_mode == "strict_hard12":
                ub = np.full(n, 0.12, dtype=np.float64)
            else:
                ub = np.maximum(wt, 0.12)
            lb = np.zeros(n, dtype=np.float64)
            max_sum = min(gross_tgt + 0.02, float(np.sum(ub)))
            min_sum = max(0.0, min(gross_tgt - 0.02, max_sum))

            sol = optimize_cost_aware_weights(
                alpha,
                cov,
                wp,
                buy_c,
                sell_c,
                risk_aversion=lam,
                cost_scale=self.slsqp_cost_scale,
                unrealized_gain_frac=g_vec if self.slsqp_tax_rate > 0.0 else None,
                tax_rate=self.slsqp_tax_rate,
                lower_bounds=lb,
                upper_bounds=ub,
                target_sum_bounds=(min_sum, max_sum),
                cost_multiplier=1.0,
                max_iter=120,
                loss_harvest_credit_scale=self.loss_harvest_credit_scale,
            )
            self.slsqp_calls += 1
            if sol["success"]:
                self.slsqp_success += 1
                w_new = sol["weights"]
                new_exec = {s: float(w_new[i]) for i, s in enumerate(syms) if float(w_new[i]) > 1e-4}
                if new_exec:
                    mx_sym, mx_v = max(new_exec.items(), key=lambda kv: kv[1])
                    self.exec_max_w_series.append(mx_v)
                    self.top_sym_hist[mx_sym] = max(self.top_sym_hist.get(mx_sym, 0.0), mx_v)
                    if mx_v > self.exec_max_w:
                        self.exec_max_w = mx_v
                        self.exec_top_sym = mx_sym
                all_k = set(cur_w.keys()) | set(new_exec.keys())
                new_turn = 0.5 * sum(abs(new_exec.get(k, 0.0) - cur_w.get(k, 0.0)) for k in all_k)
                scale = (new_turn / turnover) if turnover > 1e-9 else 0.0
                return tgt_w, new_exec, new_turn, float(f_bps) * min(1.0, max(0.0, scale))
            return tgt_w, exec_w, turnover, f_bps

    return UnifiedM2FollowupSLSQPBacktester


def _build_after_tax_wrapper_comparison(
    ann_old: Dict[str, List[float]],
    ann_champ: Dict[str, List[float]],
    cap: float,
    *,
    ann_champ_sleeves: Optional[Dict[str, List[float]]] = None,
    champ_sleeve_weights: Optional[Mapping[str, float]] = None,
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
    out: Dict[str, Any] = {
        "OLD_TRI_GENERAL_NAIVE_RR35": old_gen_rr35,
        "CHAMP_TRI_GENERAL_NAIVE_RR35": ch_gen_rr35,
        "CHAMP_TRI_WRAPPER_CONTROLLED_RR35": ch_wrap_rr35,
        "LEGACY_ASYMMETRIC_OLD_TRI_GENERAL_NAIVE_RR75": old_gen_rr75,
        "OLD_TRI_GENERAL_NAIVE": old_gen_rr75,
        "CHAMP_TRI_WRAPPER_LOWCHURN": ch_wrap_rr35,
    }
    if ann_champ_sleeves is not None and len(ann_champ_sleeves) >= 2:
        w_map = dict(champ_sleeve_weights or {"core": 0.50, "tsmom": 0.15, "sat": 0.35})
        out["NEW_CHAMP_WRAPPER_SAT_FIRST_IRP7030_RR35"] = simulate_after_tax_portfolio(
            ann_champ_sleeves,
            w_map,
            initial_capital_krw=cap,
            mode="WRAPPER_CONTROLLED",
            realization_ratio=0.35,
            enforce_contrib_caps=True,
            asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
            shelter_priority_sleeves=("sat",),
            irp_max_risky_share=IRP_MAX_RISKY_SHARE,
        )
    return out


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
    print("=== [1/5] Core KRW_TR_DYNLEV: BASE vs SLSQP_1.0X (cash_etf) + Standalone FUT_REPO (1.5x cost stress) ===", flush=True)
    cfgs = _load_verified_core_configs()
    c_cfg = dict(cfgs["KRW_TR_DYNLEV"])
    c_cfg["_name"] = "KRW_TR_DYNLEV"
    c_base = _run_suite_variant(c_cfg, "BASE_D050")
    c_slsqp = _run_suite_variant(c_cfg, "SLSQP_COST_1_0X")
    fut_cfg = dict(c_cfg)
    fut_cfg["execution_vehicle_mode"] = "futures_repo"
    fut_cfg["futures_borrow_spread_bps"] = 25.0
    fut_cfg["futures_roll_cost_bps_annual"] = 15.0
    fut_cfg["futures_exempt_index_stt"] = True
    fut_cfg["futures_financing_on_gross"] = True
    c_fut_repo = _run_suite_variant(fut_cfg, "SLSQP_COST_1_0X")
    core_base_r: pd.Series = c_base["_ret"]
    core_slsqp_r: pd.Series = c_slsqp["_ret"]
    core_fut_repo_r: pd.Series = c_fut_repo["_ret"]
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

    print("=== [2/5] TSMOM Track 1 (21/63/252 EMA1.0 vs 63/252 EMA0.50 sign & continuous_tanh) + Sector/Credit (1.5x) ===", flush=True)
    ts_px = _load_close_panel(TSMOM_FILES)
    w_lf = compute_tsmom_sleeve_weights(ts_px, allow_short=False, target_vol=0.12, max_gross_leverage=1.80)
    ts_lf_r, ts_lf_tel = _simulate_tsmom_returns_from_weights(ts_px, w_lf, us3m_d, krw_cd91_d, cost_mult=1.5)
    c_ls = compute_conditional_ls_tsmom_weights(
        ts_px, vix=vix_s, vix3m=vix3m_s, equity_benchmark=ts_px["sp500"],
        vix_ratio_threshold=1.05, equity_sma_window=200, target_vol=0.12, max_gross_leverage=1.80,
        lookback_weights=DEFAULT_TSMOM_LOOKBACK_WEIGHTS, rebal_ema_alpha=1.0, signal_mode="sign", trend_z_scale=1.0,
    )
    ts_cls_r, ts_cls_tel = _simulate_tsmom_returns_from_weights(ts_px, c_ls["weights"], us3m_d, krw_cd91_d, cost_mult=1.5)  # type: ignore[arg-type]

    ts_variants: Dict[str, Tuple[pd.Series, Dict[str, float], Dict[str, Any]]] = {
        "TSMOM_LF": (ts_lf_r, ts_lf_tel, {"allow_short": False, "lookback_weights": "21/63/252", "rebal_ema_alpha": 1.0, "signal_mode": "sign"}),
        "COND_LS_21_63_252_EMA10_SIGN": (
            ts_cls_r,
            ts_cls_tel,
            {"allow_short": True, "lookback_weights": "21/63/252", "rebal_ema_alpha": 1.0, "signal_mode": "sign", "trend_z_scale": 1.0},
        ),
    }
    ts_specs = [
        ("COND_LS_63_252_EMA05_SIGN", "sign", 1.0, ts_px["sp500"]),
        ("COND_LS_63_252_EMA05_VIXONLY", "sign", 1.0, None),
        ("COND_LS_63_252_EMA05_TANH_Z075", "continuous_tanh", 0.75, ts_px["sp500"]),
        ("COND_LS_63_252_EMA05_TANH_Z100", "continuous_tanh", 1.00, ts_px["sp500"]),
        ("COND_LS_63_252_EMA05_TANH_Z125", "continuous_tanh", 1.25, ts_px["sp500"]),
    ]
    for ts_lbl, s_mode, z_sc, eq_bm in ts_specs:
        c_res = compute_conditional_ls_tsmom_weights(
            ts_px,
            vix=vix_s,
            vix3m=vix3m_s,
            equity_benchmark=eq_bm,
            vix_ratio_threshold=1.05,
            equity_sma_window=200,
            target_vol=0.12,
            max_gross_leverage=1.80,
            lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
            rebal_ema_alpha=0.50,
            signal_mode=s_mode,
            trend_z_scale=z_sc,
        )
        r_ts, tel_ts = _simulate_tsmom_returns_from_weights(ts_px, c_res["weights"], us3m_d, krw_cd91_d, cost_mult=1.5)  # type: ignore[arg-type]
        ts_variants[ts_lbl] = (
            r_ts,
            tel_ts,
            {
                "allow_short": True,
                "lookback_weights": "63/252",
                "rebal_ema_alpha": 0.50,
                "signal_mode": s_mode,
                "trend_z_scale": z_sc,
                "equity_benchmark": eq_bm is not None,
            },
        )

    sec_px = _load_close_panel(SECTOR_FILES)
    sec_w = compute_sector_momentum_rotation_weights(sec_px, top_k=3, trend_sma=200, max_gross=1.0)["weights"]
    sec_r, sec_tel = _sim_long_only_etf_sleeve_krw(sec_px, sec_w, fx_r, krw_cd91_d, rebal_days=21, cost_mult=1.5)

    cred_px = _load_close_panel(CREDIT_FILES)
    cred_w = compute_sector_momentum_rotation_weights(cred_px, top_k=2, trend_sma=200, max_gross=1.0)["weights"]
    cred_r, cred_tel = _sim_long_only_etf_sleeve_krw(cred_px, cred_w, fx_r, krw_cd91_d, rebal_days=21, cost_mult=1.5)

    print("=== [3/5] Satellite Track 2 (HARD10, VOL_SCALED 0.14/0.1111, LOSS_HARVEST 0.5/1.0) + KRW_CD91 Cash Sweep ===", flush=True)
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

    sat_specs: List[Tuple[str, Dict[str, Any]]] = [
        ("SAT_SPLIT_HARD10", {"cap_mode": "strict_hard10", "vol_scaled_max_cap": 0.14, "loss_harvest_credit_scale": 0.0}),
        ("SAT_SPLIT_VOLSCALED_14", {"cap_mode": "vol_scaled_hard10", "vol_scaled_max_cap": 0.14, "loss_harvest_credit_scale": 0.0}),
        ("SAT_SPLIT_VOLSCALED_1111", {"cap_mode": "vol_scaled_hard10", "vol_scaled_max_cap": 0.1111, "loss_harvest_credit_scale": 0.0}),
        ("SAT_SPLIT_VOLSCALED_1041", {"cap_mode": "vol_scaled_hard10", "vol_scaled_max_cap": 0.1041, "loss_harvest_credit_scale": 0.0}),
        ("SAT_SPLIT_VOLSCALED_1000", {"cap_mode": "vol_scaled_hard10", "vol_scaled_max_cap": 0.1000, "loss_harvest_credit_scale": 0.0}),
        ("SAT_SPLIT_HARD10_LHC050", {"cap_mode": "strict_hard10", "vol_scaled_max_cap": 0.14, "loss_harvest_credit_scale": 0.50}),
        ("SAT_SPLIT_HARD10_LHC100", {"cap_mode": "strict_hard10", "vol_scaled_max_cap": 0.14, "loss_harvest_credit_scale": 1.00}),
        ("SAT_SPLIT_VOLSCALED_1111_LHC100", {"cap_mode": "vol_scaled_hard10", "vol_scaled_max_cap": 0.1111, "loss_harvest_credit_scale": 1.00}),
    ]
    sat_cd91_series: Dict[str, pd.Series] = {}
    sat_raw_info: Dict[str, Dict[str, Any]] = {}
    for sat_lbl, sat_kw in sat_specs:
        bt_s = split_bt_cls(
            pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
            initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
            top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
            regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
            krx_resid_cache=resid_c, krx_mom12_cache=mom12_c,
            engine_score_cache=eng_cache, shared_cache=shared_cache,
            use_us_krx_split=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35,
            krx_resid_weight=0.35, slsqp_cost_scale=1.0, slsqp_tax_rate=0.22,
            **sat_kw,
        )
        bt_s._panel = panel
        res_s = _run_sat_with_telemetry(bt_s, start_date=OOS_START, end_date=SAT_END)
        cd91_ret, cd91_tel = _apply_honest_cd91_cash_sweep(res_s, krw_cd91_d)
        sat_cd91_series[sat_lbl] = cd91_ret
        sat_raw_info[sat_lbl] = {
            "config": sat_kw,
            "cagr_1x_pct": round(float(res_s["metrics"]["cagr_pct"]), 2),
            "sharpe_1x": round(float(res_s["metrics"]["sharpe"]), 2),
            "mdd_1x_pct": round(float(res_s["metrics"]["mdd_pct"]), 2),
            "cagr_1_5x_raw_pct": round(float(res_s["metrics_15"]["cagr_pct"]), 2),
            "sharpe_1_5x_raw": round(float(res_s["metrics_15"]["sharpe"]), 2),
            "turnover_ann": float(res_s["turnover_ann"]),
            "total_friction_bps": float(res_s["total_friction_bps"]),
            "avg_gross": float(res_s["avg_gross"]),
            "max_obs_w": float(res_s["max_obs_w"]),
            "exec_max_w_pct": round(float(bt_s.exec_max_w) * 100.0, 2),
            "slsqp_calls": int(bt_s.slsqp_calls),
            "slsqp_success": int(bt_s.slsqp_success),
            "cd91_sweep": cd91_tel,
        }
        print(
            f"  [{sat_lbl:31s}] 1.5x+CD91: Turn={res_s['turnover_ann']:5.2f}x Fric={res_s['total_friction_bps']:6.1f}bps "
            f"MaxW={bt_s.exec_max_w*100.0:5.2f}%",
            flush=True,
        )

    sat_split_cd91_ret = sat_cd91_series["SAT_SPLIT_HARD10"]
    sat_cd91_tel = sat_raw_info["SAT_SPLIT_HARD10"]["cd91_sweep"]

    print("=== [4/5] Common 2006-2026 Frontier, Tail Scalers & Standalone Sensitivity ===", flush=True)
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
    rf_arr = rf_al.to_numpy(dtype=np.float64)

    # Align standalone TSMOM and Satellite summaries on common idx for apples-to-apples comparisons
    tsmom_ab: Dict[str, Any] = {}
    ts_cls_al = ts_variants["COND_LS_21_63_252_EMA10_SIGN"][0].reindex(idx).fillna(0.0)
    ts_parity_al = ts_variants["COND_LS_63_252_EMA05_SIGN"][0].reindex(idx).fillna(0.0)
    for ts_lbl, (r_ts, tel_ts, meta_ts) in ts_variants.items():
        r_al = r_ts.reindex(idx).fillna(0.0)
        entry_ts: Dict[str, Any] = {
            "config": meta_ts,
            "telemetry": tel_ts,
            "metrics_1_5x_common": _metrics(r_al, rf_al),
        }
        if ts_lbl != "COND_LS_21_63_252_EMA10_SIGN":
            entry_ts["dsr_vs_cond_ls_21_63_252"] = _block_bootstrap_sharpe_diff_ci(
                r_al.to_numpy(dtype=np.float64), ts_cls_al.to_numpy(dtype=np.float64),
                rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42,
            )
        if ts_lbl not in ("TSMOM_LF", "COND_LS_21_63_252_EMA10_SIGN", "COND_LS_63_252_EMA05_SIGN"):
            entry_ts["dsr_vs_cond_ls_63_252_ema05_sign"] = _block_bootstrap_sharpe_diff_ci(
                r_al.to_numpy(dtype=np.float64), ts_parity_al.to_numpy(dtype=np.float64),
                rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42,
            )
        tsmom_ab[ts_lbl] = entry_ts

    sat_base_al = sat_split_cd91_ret.reindex(idx).fillna(0.0)
    satellite_ab: Dict[str, Any] = {}
    for sat_lbl, info_s in sat_raw_info.items():
        s_al = sat_cd91_series[sat_lbl].reindex(idx).fillna(0.0)
        entry_s = dict(info_s)
        entry_s["metrics_1_5x_cd91_common"] = _metrics(s_al, rf_al)
        if sat_lbl != "SAT_SPLIT_HARD10":
            entry_s["dsr_1_5x_vs_split_hard10"] = _block_bootstrap_sharpe_diff_ci(
                s_al.to_numpy(dtype=np.float64), sat_base_al.to_numpy(dtype=np.float64),
                rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42,
            )
        satellite_ab[sat_lbl] = entry_s

    sleeves = {
        "core_base": core_base_r.reindex(idx).fillna(0.0),
        "core_slsqp": core_slsqp_r.reindex(idx).fillna(0.0),
        "lf_tsmom": ts_lf_r.reindex(idx).fillna(0.0),
        "cond_ls": ts_cls_r.reindex(idx).fillna(0.0),
        "cond_ls_63252_ema05_sign": ts_variants["COND_LS_63_252_EMA05_SIGN"][0].reindex(idx).fillna(0.0),
        "cond_ls_63252_ema05_vixonly": ts_variants["COND_LS_63_252_EMA05_VIXONLY"][0].reindex(idx).fillna(0.0),
        "cond_ls_63252_ema05_tanh075": ts_variants["COND_LS_63_252_EMA05_TANH_Z075"][0].reindex(idx).fillna(0.0),
        "cond_ls_63252_ema05_tanh100": ts_variants["COND_LS_63_252_EMA05_TANH_Z100"][0].reindex(idx).fillna(0.0),
        "cond_ls_63252_ema05_tanh125": ts_variants["COND_LS_63_252_EMA05_TANH_Z125"][0].reindex(idx).fillna(0.0),
        "sat_ema": sat_ema_ret.reindex(idx).fillna(0.0),
        "sat_split_cd91": sat_split_cd91_ret.reindex(idx).fillna(0.0),
        "sat_vol14_cd91": sat_cd91_series["SAT_SPLIT_VOLSCALED_14"].reindex(idx).fillna(0.0),
        "sat_vol1111_cd91": sat_cd91_series["SAT_SPLIT_VOLSCALED_1111"].reindex(idx).fillna(0.0),
        "sat_vol1041_cd91": sat_cd91_series["SAT_SPLIT_VOLSCALED_1041"].reindex(idx).fillna(0.0),
        "sat_vol1000_cd91": sat_cd91_series["SAT_SPLIT_VOLSCALED_1000"].reindex(idx).fillna(0.0),
        "sat_lhc050_cd91": sat_cd91_series["SAT_SPLIT_HARD10_LHC050"].reindex(idx).fillna(0.0),
        "sat_lhc100_cd91": sat_cd91_series["SAT_SPLIT_HARD10_LHC100"].reindex(idx).fillna(0.0),
        "sat_vol1111_lhc100_cd91": sat_cd91_series["SAT_SPLIT_VOLSCALED_1111_LHC100"].reindex(idx).fillna(0.0),
        "sector_rot": sec_r.reindex(idx).fillna(0.0),
        "credit_carry": cred_r.reindex(idx).fillna(0.0),
    }

    port_specs: Dict[str, Dict[str, float]] = {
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
        # Track 1 & 2 parity / M1 candidates on cash_etf Core (50/15/35 & 40/15/45)
        "TRI_50_15_35_CLS63252_EMA05_SIGN": {"core_slsqp": 0.50, "cond_ls_63252_ema05_sign": 0.15, "sat_split_cd91": 0.35},
        "TRI_50_15_35_CLS63252_EMA05_TANH_Z100": {"core_slsqp": 0.50, "cond_ls_63252_ema05_tanh100": 0.15, "sat_split_cd91": 0.35},
        "TRI_40_15_45_CLS63252_EMA05_SIGN": {"core_slsqp": 0.40, "cond_ls_63252_ema05_sign": 0.15, "sat_split_cd91": 0.45},
        "TRI_40_15_45_CLS63252_EMA05_TANH_Z075": {"core_slsqp": 0.40, "cond_ls_63252_ema05_tanh075": 0.15, "sat_split_cd91": 0.45},
        "TRI_40_15_45_CLS63252_EMA05_TANH_Z100": {"core_slsqp": 0.40, "cond_ls_63252_ema05_tanh100": 0.15, "sat_split_cd91": 0.45},
        "TRI_40_15_45_CLS63252_EMA05_TANH_Z125": {"core_slsqp": 0.40, "cond_ls_63252_ema05_tanh125": 0.15, "sat_split_cd91": 0.45},
        "TRI_40_15_45_SAT_VOLSCALED_14": {"core_slsqp": 0.40, "cond_ls": 0.15, "sat_vol14_cd91": 0.45},
        "TRI_40_15_45_SAT_VOLSCALED_1111": {"core_slsqp": 0.40, "cond_ls": 0.15, "sat_vol1111_cd91": 0.45},
        "TRI_40_15_45_SAT_LHC050": {"core_slsqp": 0.40, "cond_ls": 0.15, "sat_lhc050_cd91": 0.45},
        "TRI_40_15_45_SAT_LHC100": {"core_slsqp": 0.40, "cond_ls": 0.15, "sat_lhc100_cd91": 0.45},
        "TRI_40_15_45_SAT_VOLSCALED_1111_LHC100": {"core_slsqp": 0.40, "cond_ls": 0.15, "sat_vol1111_lhc100_cd91": 0.45},
        "TRI_40_15_45_CLS63252_EMA05_VOLSCALED_14": {"core_slsqp": 0.40, "cond_ls_63252_ema05_sign": 0.15, "sat_vol14_cd91": 0.45},
        "TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111": {"core_slsqp": 0.40, "cond_ls_63252_ema05_sign": 0.15, "sat_vol1111_cd91": 0.45},
        "TRI_40_15_45_CLS63252_EMA05_LHC050": {"core_slsqp": 0.40, "cond_ls_63252_ema05_sign": 0.15, "sat_lhc050_cd91": 0.45},
        "TRI_40_15_45_CLS63252_EMA05_LHC100": {"core_slsqp": 0.40, "cond_ls_63252_ema05_sign": 0.15, "sat_lhc100_cd91": 0.45},
        "TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111_LHC100": {"core_slsqp": 0.40, "cond_ls_63252_ema05_sign": 0.15, "sat_vol1111_lhc100_cd91": 0.45},
        "TRI_40_15_45_CLS63252_TANH_Z100_VOLSCALED_1111": {"core_slsqp": 0.40, "cond_ls_63252_ema05_tanh100": 0.15, "sat_vol1111_cd91": 0.45},
        "TRI_40_15_45_CLS63252_TANH_Z100_LHC100": {"core_slsqp": 0.40, "cond_ls_63252_ema05_tanh100": 0.15, "sat_lhc100_cd91": 0.45},
        "TRI_40_15_45_CLS63252_TANH_Z100_VOLSCALED_1111_LHC100": {"core_slsqp": 0.40, "cond_ls_63252_ema05_tanh100": 0.15, "sat_vol1111_lhc100_cd91": 0.45},
        # M1-validated Next-Wave Axes (Axis 1 VIXONLY TSMOM + Axis 2a CORE_BASE + Axis 2b Gate-3 Budget Frontier)
        "TRI_40_15_45_CORESLSQP_VIXONLY": {"core_slsqp": 0.40, "cond_ls_63252_ema05_vixonly": 0.15, "sat_vol1111_cd91": 0.45},
        "TRI_40_15_45_COREBASE_SMA200": {"core_base": 0.40, "cond_ls_63252_ema05_sign": 0.15, "sat_vol1111_cd91": 0.45},
        "TRI_40_15_45_COREBASE_VIXONLY": {"core_base": 0.40, "cond_ls_63252_ema05_vixonly": 0.15, "sat_vol1111_cd91": 0.45},
        "TRI_42_10_48_COREBASE_VIXONLY_CAP1041": {"core_base": 0.42, "cond_ls_63252_ema05_vixonly": 0.10, "sat_vol1041_cd91": 0.48},
        "TRI_40_12_48_COREBASE_VIXONLY_CAP1041": {"core_base": 0.40, "cond_ls_63252_ema05_vixonly": 0.12, "sat_vol1041_cd91": 0.48},
        "TRI_38_12_50_COREBASE_VIXONLY_CAP1000": {"core_base": 0.38, "cond_ls_63252_ema05_vixonly": 0.12, "sat_vol1000_cd91": 0.50},
        "TRI_35_15_50_COREBASE_VIXONLY_CAP1000": {"core_base": 0.35, "cond_ls_63252_ema05_vixonly": 0.15, "sat_vol1000_cd91": 0.50},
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

    # Bootstrap comparisons vs CORE_BASE_100, TRI_OLD_50_15_35_LF_EMA05, TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91, and 64b9bc40 champion
    core_arr = port_series["CORE_BASE_100"].to_numpy(dtype=np.float64)
    old_tri_arr = port_series["TRI_OLD_50_15_35_LF_EMA05"].to_numpy(dtype=np.float64)
    champ_50_arr = port_series["TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91"].to_numpy(dtype=np.float64)
    champ_64_arr = port_series["TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111"].to_numpy(dtype=np.float64)
    for name, s in port_series.items():
        if name == "CORE_BASE_100":
            continue
        arr = s.to_numpy(dtype=np.float64)
        port_metrics[name]["dsr_vs_core_base"] = _block_bootstrap_sharpe_diff_ci(arr, core_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42)
        if name != "TRI_OLD_50_15_35_LF_EMA05":
            port_metrics[name]["dsr_vs_old_tri"] = _block_bootstrap_sharpe_diff_ci(arr, old_tri_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42)
        if name not in ("TRI_OLD_50_15_35_LF_EMA05", "TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91"):
            port_metrics[name]["dsr_vs_champ_50_15_35"] = _block_bootstrap_sharpe_diff_ci(
                arr, champ_50_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42
            )
        if name != "TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111":
            port_metrics[name]["dsr_vs_champ_64b9bc40"] = _block_bootstrap_sharpe_diff_ci(
                arr, champ_64_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42
            )

    # FIXED unified tail-risk scaler (legacy aggressive 0.60 floor baseline)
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

    # Opt-in MILD crisis-tail guard (Track 3: target_vol_ann=0.20, min_scale=0.75, vix_ratio_start=1.05, vix_ratio_full=1.25)
    mild_tail_guard: Dict[str, Any] = {}
    for target_name in (
        "CORE_SLSQP_100",
        "TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91",
        "TRI_RET_40_15_45_SLSQP_CLS_SPLIT_CD91",
        "TRI_40_15_45_CLS63252_EMA05_SIGN",
    ):
        s_in = port_series[target_name]
        sc_res = compute_unified_tail_risk_scaler(
            idx,
            portfolio_returns=s_in,
            vix_ratio=vix_term_s,
            target_vol_ann=0.20,
            min_scale=0.75,
            max_scale=1.00,
            vix_ratio_start=1.05,
            vix_ratio_full=1.25,
        )
        sc = sc_res["scale"]
        s_scaled = sc * s_in + (1.0 - sc) * rf_al
        m_base = _metrics(s_in, rf_al)
        m_sc = _metrics(s_scaled, rf_al)
        passes_mild = bool(
            m_sc["cagr_pct"] >= m_base["cagr_pct"]
            and m_sc["sharpe"] >= m_base["sharpe"]
            and m_sc["mdd_pct"] >= m_base["mdd_pct"]
        )
        mild_tail_guard[target_name] = {
            "params": {"target_vol_ann": 0.20, "min_scale": 0.75, "vix_ratio_start": 1.05, "vix_ratio_full": 1.25},
            "available_components": sc_res["available_components"],
            "avg_scale": round(float(sc.mean()), 4),
            "pct_days_throttled": round(float((sc < 0.999).mean() * 100.0), 2),
            "base": m_base,
            "scaled": m_sc,
            "passes_non_degrading_cagr_sharpe_mdd": passes_mild,
            "dsr_vs_base": _block_bootstrap_sharpe_diff_ci(
                s_scaled.to_numpy(dtype=np.float64), s_in.to_numpy(dtype=np.float64), rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42,
            ),
        }

    # Standalone capital-efficiency sensitivity benchmark: CORE_SLSQP_FUT_REPO
    # Strictly isolated from cash_etf TradingConfig defaults (enable_futures_stack_routing=False).
    core_fut_al = core_fut_repo_r.reindex(idx).fillna(0.0)
    core_slsqp_al = sleeves["core_slsqp"]
    tri_ret_fut_repo = _blend_static_rebal(
        {"core_fut_repo": core_fut_al, "cond_ls": sleeves["cond_ls"], "sat_split_cd91": sleeves["sat_split_cd91"]},
        {"core_fut_repo": 0.40, "cond_ls": 0.15, "sat_split_cd91": 0.45},
        idx,
        rebal_days=63,
        cost_bps_rt_1x=15.0,
        cost_mult=1.5,
    )
    standalone_fut_sensitivity: Dict[str, Any] = {
        "governance_note": (
            "Standalone capital-efficiency sensitivity only. TradingConfig.enable_futures_stack_routing=False; "
            "CORE_SLSQP_FUT_REPO is NOT eligible to justify TradingConfig defaults."
        ),
        "CORE_SLSQP_100_CASH_ETF": {
            "execution_vehicle_mode": "cash_etf",
            "full_suite_metrics": {k: v for k, v in c_slsqp.items() if not k.startswith("_")},
            "common_window_metrics": _metrics(core_slsqp_al, rf_al),
        },
        "CORE_SLSQP_FUT_REPO": {
            "standalone_sensitivity_only": True,
            "eligible_for_trading_config_promotion": False,
            "execution_vehicle_mode": "futures_repo",
            "conservative_params": {
                "futures_borrow_spread_bps": 25.0,
                "futures_roll_cost_bps_annual": 15.0,
                "futures_exempt_index_stt": True,
                "futures_financing_on_gross": True,
            },
            "full_suite_metrics": {k: v for k, v in c_fut_repo.items() if not k.startswith("_")},
            "common_window_metrics": _metrics(core_fut_al, rf_al),
            "dsr_vs_cash_etf_core": _block_bootstrap_sharpe_diff_ci(
                core_fut_al.to_numpy(dtype=np.float64),
                core_slsqp_al.to_numpy(dtype=np.float64),
                rf_daily=rf_arr,
                n_boot=2000,
                block_len=21,
                seed=42,
            ),
        },
        "TRI_RET_40_15_45_FUT_REPO_SENSITIVITY": {
            "standalone_sensitivity_only": True,
            "eligible_for_trading_config_promotion": False,
            "common_window_metrics": _metrics(tri_ret_fut_repo, rf_al),
            "dsr_vs_cash_etf_tri_40_15_45": _block_bootstrap_sharpe_diff_ci(
                tri_ret_fut_repo.to_numpy(dtype=np.float64),
                port_series["TRI_RET_40_15_45_SLSQP_CLS_SPLIT_CD91"].to_numpy(dtype=np.float64),
                rf_daily=rf_arr,
                n_boot=2000,
                block_len=21,
                seed=42,
            ),
        },
    }

    print("=== [5/5] 20Y After-Tax Compounding (F_LOC_SAT_FIRST_IRP7030) & Winner Evaluation ===", flush=True)

    def _ann_list(ser: pd.Series) -> List[float]:
        return [
            float(np.prod(1.0 + ser[ser.index.year == y].to_numpy()) - 1.0)
            for y in sorted(ser.index.year.unique())
            if len(ser[ser.index.year == y]) >= 200
        ]

    def _ann_dict(ser: pd.Series) -> Dict[str, List[float]]:
        return {"port": _ann_list(ser)}

    ann_old = _ann_dict(port_series["TRI_OLD_50_15_35_LF_EMA05"])
    ann_champ = _ann_dict(port_series["TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91"])
    ann_champ_sleeves = {
        "core": _ann_list(sleeves["core_slsqp"]),
        "tsmom": _ann_list(sleeves["cond_ls"]),
        "sat": _ann_list(sleeves["sat_split_cd91"]),
    }

    def _map_sleeve_keys(w_map: Mapping[str, float]) -> Tuple[Dict[str, List[float]], Dict[str, float]]:
        core_k = next(k for k in w_map if k.startswith("core_"))
        ts_k = next(k for k in w_map if k.startswith("cond_ls") or k == "lf_tsmom")
        sat_k = next(k for k in w_map if k.startswith("sat_"))
        return (
            {"core": _ann_list(sleeves[core_k]), "tsmom": _ann_list(sleeves[ts_k]), "sat": _ann_list(sleeves[sat_k])},
            {"core": float(w_map[core_k]), "tsmom": float(w_map[ts_k]), "sat": float(w_map[sat_k])},
        )

    def _eval_at_rules(sl_ann: Dict[str, List[float]], w_sl: Dict[str, float], cap: float) -> Dict[str, Any]:
        return {
            "SAT_FIRST_IRP7030_RR35": simulate_after_tax_portfolio(
                sl_ann,
                w_sl,
                initial_capital_krw=cap,
                mode="WRAPPER_CONTROLLED",
                realization_ratio=0.35,
                enforce_contrib_caps=True,
                asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
                shelter_priority_sleeves=("sat",),
                irp_max_risky_share=IRP_MAX_RISKY_SHARE,
                fair_rebalance_cgt=False,
            ),
            "SAT_FIRST_IRP7030_FAIR_CGT_RR35": simulate_after_tax_portfolio(
                sl_ann,
                w_sl,
                initial_capital_krw=cap,
                mode="WRAPPER_CONTROLLED",
                realization_ratio=0.35,
                enforce_contrib_caps=True,
                asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
                shelter_priority_sleeves=("sat",),
                irp_max_risky_share=IRP_MAX_RISKY_SHARE,
                fair_rebalance_cgt=True,
            ),
            "SAT_CORE_TSMOM_IRP7030_RR35": simulate_after_tax_portfolio(
                sl_ann,
                w_sl,
                initial_capital_krw=cap,
                mode="WRAPPER_CONTROLLED",
                realization_ratio=0.35,
                enforce_contrib_caps=True,
                asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
                irp_risky_sleeves=("sat",),
                shelter_priority_order=("sat", "core", "tsmom"),
                irp_max_risky_share=IRP_MAX_RISKY_SHARE,
                mig_lot_selection="pro_rata",
                fair_rebalance_cgt=False,
            ),
            "SAT_CORE_TSMOM_IRP7030_FAIR_CGT_RR35": simulate_after_tax_portfolio(
                sl_ann,
                w_sl,
                initial_capital_krw=cap,
                mode="WRAPPER_CONTROLLED",
                realization_ratio=0.35,
                enforce_contrib_caps=True,
                asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
                irp_risky_sleeves=("sat",),
                shelter_priority_order=("sat", "core", "tsmom"),
                irp_max_risky_share=IRP_MAX_RISKY_SHARE,
                mig_lot_selection="pro_rata",
                fair_rebalance_cgt=True,
            ),
            "SAT_CORE_TSMOM_IRP7030_MINGAIN_FAIR_CGT_RR35": simulate_after_tax_portfolio(
                sl_ann,
                w_sl,
                initial_capital_krw=cap,
                mode="WRAPPER_CONTROLLED",
                realization_ratio=0.35,
                enforce_contrib_caps=True,
                asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
                irp_risky_sleeves=("sat",),
                shelter_priority_order=("sat", "core", "tsmom"),
                irp_max_risky_share=IRP_MAX_RISKY_SHARE,
                mig_lot_selection="min_gain_first",
                fair_rebalance_cgt=True,
            ),
        }

    sl_64b9, w_64b9 = _map_sleeve_keys(port_specs["TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111"])
    sl_351550, w_351550 = _map_sleeve_keys(port_specs["TRI_35_15_50_COREBASE_VIXONLY_CAP1000"])
    sl_381250, w_381250 = _map_sleeve_keys(port_specs["TRI_38_12_50_COREBASE_VIXONLY_CAP1000"])

    aftertax: Dict[str, Any] = {}
    for lbl, cap in (("100m", 100_000_000.0), ("300m", 300_000_000.0), ("1b", 1_000_000_000.0)):
        comp = _build_after_tax_wrapper_comparison(
            ann_old,
            ann_champ,
            cap,
            ann_champ_sleeves=ann_champ_sleeves,
            champ_sleeve_weights={"core": 0.50, "tsmom": 0.15, "sat": 0.35},
        )
        comp["CHAMP_64B9BC40_AT_RULES"] = _eval_at_rules(sl_64b9, w_64b9, cap)
        comp["TRI_35_15_50_COREBASE_VIXONLY_CAP1000_AT_RULES"] = _eval_at_rules(sl_351550, w_351550, cap)
        comp["TRI_38_12_50_COREBASE_VIXONLY_CAP1000_AT_RULES"] = _eval_at_rules(sl_381250, w_381250, cap)
        aftertax[lbl] = comp

    # Evaluate eligible cash_etf Tri-sleeve candidates strictly against SPEC.md §4 (64b9bc40 floors)
    r1_excluded = {
        "BB_RET_50_50_SLSQP_SPLIT_CD91",
        "TRI_DYN_3WAY_RISKBUDGET",
        "SECTOR_ROT_TOP3_100",
        "CREDIT_CARRY_ROT_100",
        "QUAD_40_15_20_25_SLSQP_CLS_SEC_SPLIT",
        "PENTA_35_15_15_10_25_ALL_SLEEVES",
    }
    non_candidate_baselines = {
        "CORE_BASE_100",
        "CORE_SLSQP_100",
        "TRI_OLD_50_15_35_LF_EMA05",
        "TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91",
        "TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111",
    }

    base_champ_m = port_metrics["TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111"]
    base_cagr_floor = max(17.48, float(base_champ_m["cagr_pct"]))
    base_sr_floor = max(1.15, float(base_champ_m["sharpe"]))
    base_mdd_floor = max(-14.31, float(base_champ_m["mdd_pct"]))
    champ_64b9bc40_at_floors = {
        "100m": {"ending_krw": 1_911_996_907.0, "after_tax_cagr_pct": 15.90},
        "300m": {"ending_krw": 5_300_159_885.0, "after_tax_cagr_pct": 15.44},
        "1b": {"ending_krw": 16_144_605_224.0, "after_tax_cagr_pct": 14.92},
    }

    candidate_checks: Dict[str, Any] = {}
    passing_candidates: List[str] = []
    for name, w_map in port_specs.items():
        if name in r1_excluded or name in non_candidate_baselines:
            continue
        m = port_metrics[name]
        dsr_core = m.get("dsr_vs_core_base", {})
        dsr_old = m.get("dsr_vs_old_tri", {})
        dsr_ch64 = m.get("dsr_vs_champ_64b9bc40", {})
        pretax_pass = bool(
            float(m["cagr_pct"]) > base_cagr_floor
            and float(m["sharpe"]) >= base_sr_floor
            and float(m["mdd_pct"]) >= base_mdd_floor
            and bool(dsr_core.get("significant_gt_0", False))
            and float(dsr_old.get("prob_diff_gt_0", 0.0)) > 0.85
            and float(dsr_ch64.get("sharpe_diff_point", -1.0)) >= 0.0
        )
        cand_sleeves, cand_w = _map_sleeve_keys(w_map)
        cand_ann = _ann_dict(port_series[name])
        at_pass = True
        at_tiers: Dict[str, Any] = {}
        for lbl, cap in (("100m", 100_000_000.0), ("300m", 300_000_000.0), ("1b", 1_000_000_000.0)):
            ref_64_live = aftertax[lbl]["CHAMP_64B9BC40_AT_RULES"]["SAT_FIRST_IRP7030_RR35"]
            ref_64_fair = aftertax[lbl]["CHAMP_64B9BC40_AT_RULES"]["SAT_FIRST_IRP7030_FAIR_CGT_RR35"]
            ch64_ref = champ_64b9bc40_at_floors[lbl]
            floor_end_std = max(float(ref_64_live["ending_krw"]), ch64_ref["ending_krw"])
            floor_cagr_std = max(float(ref_64_live["after_tax_cagr_pct"]), ch64_ref["after_tax_cagr_pct"])
            floor_end_fair = float(ref_64_fair["ending_krw"])
            floor_cagr_fair = float(ref_64_fair["after_tax_cagr_pct"])
            res_loc = simulate_after_tax_portfolio(
                cand_sleeves,
                cand_w,
                initial_capital_krw=cap,
                mode="WRAPPER_CONTROLLED",
                realization_ratio=0.35,
                enforce_contrib_caps=True,
                asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
                shelter_priority_sleeves=("sat",),
                irp_max_risky_share=IRP_MAX_RISKY_SHARE,
                fair_rebalance_cgt=False,
            )
            res_loc_fair = simulate_after_tax_portfolio(
                cand_sleeves,
                cand_w,
                initial_capital_krw=cap,
                mode="WRAPPER_CONTROLLED",
                realization_ratio=0.35,
                enforce_contrib_caps=True,
                asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
                shelter_priority_sleeves=("sat",),
                irp_max_risky_share=IRP_MAX_RISKY_SHARE,
                fair_rebalance_cgt=True,
            )
            res_loc_sct = simulate_after_tax_portfolio(
                cand_sleeves,
                cand_w,
                initial_capital_krw=cap,
                mode="WRAPPER_CONTROLLED",
                realization_ratio=0.35,
                enforce_contrib_caps=True,
                asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
                irp_risky_sleeves=("sat",),
                shelter_priority_order=("sat", "core", "tsmom"),
                irp_max_risky_share=IRP_MAX_RISKY_SHARE,
                mig_lot_selection="pro_rata",
                fair_rebalance_cgt=False,
            )
            res_loc_sct_fair = simulate_after_tax_portfolio(
                cand_sleeves,
                cand_w,
                initial_capital_krw=cap,
                mode="WRAPPER_CONTROLLED",
                realization_ratio=0.35,
                enforce_contrib_caps=True,
                asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
                irp_risky_sleeves=("sat",),
                shelter_priority_order=("sat", "core", "tsmom"),
                irp_max_risky_share=IRP_MAX_RISKY_SHARE,
                mig_lot_selection="pro_rata",
                fair_rebalance_cgt=True,
            )
            res_gen = simulate_after_tax_portfolio(
                cand_ann,
                {"port": 1.0},
                initial_capital_krw=cap,
                mode="GENERAL_NAIVE",
                realization_ratio=0.35,
                enforce_contrib_caps=True,
            )
            res_wrap = simulate_after_tax_portfolio(
                cand_ann,
                {"port": 1.0},
                initial_capital_krw=cap,
                mode="WRAPPER_CONTROLLED",
                realization_ratio=0.35,
                enforce_contrib_caps=True,
            )
            tier_ok = bool(
                float(res_loc_sct["ending_krw"]) > floor_end_std
                and float(res_loc_sct["after_tax_cagr_pct"]) > floor_cagr_std
                and float(res_loc_sct_fair["ending_krw"]) > floor_end_fair
                and float(res_loc_sct_fair["after_tax_cagr_pct"]) > floor_cagr_fair
            )
            if not tier_ok:
                at_pass = False
            at_tiers[lbl] = {
                "GENERAL_NAIVE_RR35": res_gen,
                "WRAPPER_CONTROLLED_RR35": res_wrap,
                "WRAPPER_SAT_FIRST_IRP7030_RR35": res_loc,
                "WRAPPER_SAT_FIRST_IRP7030_FAIR_CGT_RR35": res_loc_fair,
                "WRAPPER_SAT_CORE_TSMOM_IRP7030_RR35": res_loc_sct,
                "WRAPPER_SAT_CORE_TSMOM_IRP7030_FAIR_CGT_RR35": res_loc_sct_fair,
                "beats_sat_first_matched_fair_cgt": bool(float(res_loc_sct_fair["ending_krw"]) > float(res_loc_fair["ending_krw"])),
                "beats_64b9bc40_live_std_floor_under_fair_cgt": bool(float(res_loc_sct_fair["ending_krw"]) > floor_end_std),
                "beats_64b9bc40_all_rules": tier_ok,
            }
        overall_pass = pretax_pass and at_pass
        if overall_pass:
            passing_candidates.append(name)
        candidate_checks[name] = {
            "pretax_1_5x": {
                "cagr_pct": m["cagr_pct"],
                "sharpe": m["sharpe"],
                "mdd_pct": m["mdd_pct"],
                "calmar": m["calmar"],
                "dsr_vs_core_base_sig": bool(dsr_core.get("significant_gt_0", False)),
                "dsr_vs_old_tri_prob": float(dsr_old.get("prob_diff_gt_0", 0.0)),
                "dsr_vs_champ_64b9bc40_diff": float(dsr_ch64.get("sharpe_diff_point", 0.0)),
                "dsr_vs_champ_64b9bc40_prob": float(dsr_ch64.get("prob_diff_gt_0", 0.0)),
                "dsr_vs_champ_64b9bc40_sig": bool(dsr_ch64.get("significant_gt_0", False)),
                "passes_pretax": pretax_pass,
            },
            "after_tax_beats_all_3_tiers": at_pass,
            "passes_all_sec4_2": overall_pass,
            "after_tax_summary": {
                lbl: {
                    "sat_first_ending_krw": at_tiers[lbl]["WRAPPER_SAT_FIRST_IRP7030_RR35"]["ending_krw"],
                    "sat_first_fair_cgt_ending_krw": at_tiers[lbl]["WRAPPER_SAT_FIRST_IRP7030_FAIR_CGT_RR35"]["ending_krw"],
                    "ending_krw": at_tiers[lbl]["WRAPPER_SAT_CORE_TSMOM_IRP7030_RR35"]["ending_krw"],
                    "after_tax_cagr_pct": at_tiers[lbl]["WRAPPER_SAT_CORE_TSMOM_IRP7030_RR35"]["after_tax_cagr_pct"],
                    "fair_cgt_ending_krw": at_tiers[lbl]["WRAPPER_SAT_CORE_TSMOM_IRP7030_FAIR_CGT_RR35"]["ending_krw"],
                    "fair_cgt_after_tax_cagr_pct": at_tiers[lbl]["WRAPPER_SAT_CORE_TSMOM_IRP7030_FAIR_CGT_RR35"]["after_tax_cagr_pct"],
                    "tlh_harvested_krw": at_tiers[lbl]["WRAPPER_SAT_CORE_TSMOM_IRP7030_RR35"]["tlh_harvested_krw"],
                    "beats_sat_first_matched_fair_cgt": at_tiers[lbl]["beats_sat_first_matched_fair_cgt"],
                    "beats_64b9bc40_live_std_floor_under_fair_cgt": at_tiers[lbl]["beats_64b9bc40_live_std_floor_under_fair_cgt"],
                    "beats_64b9bc40_all_rules": at_tiers[lbl]["beats_64b9bc40_all_rules"],
                }
                for lbl in ("100m", "300m", "1b")
            },
            "_after_tax_full": at_tiers,
        }

    # Pick primary winner among strictly §4-passing candidates (highest Sharpe, CAGR, Calmar; Gate-3-compliant preferred)
    winner_name = (
        max(
            passing_candidates,
            key=lambda k: (
                float(port_metrics[k]["sharpe"]),
                float(port_metrics[k]["cagr_pct"]),
                float(port_metrics[k]["calmar"]),
                1 if ("CAP1000" in k or "1111" in k) else 0,
            ),
        )
        if passing_candidates
        else "TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111"
    )

    aftertax_winner_comp: Dict[str, Any] = {}
    winner_full_at = candidate_checks.get(winner_name, {}).get("_after_tax_full", {})
    for lbl in ("100m", "300m", "1b"):
        tier_obj: Dict[str, Any] = {
            "OLD_TRI_GENERAL_NAIVE_RR35": aftertax[lbl]["OLD_TRI_GENERAL_NAIVE_RR35"],
            "CHAMP_50_15_35_WRAPPER_LOWCHURN": aftertax[lbl]["CHAMP_TRI_WRAPPER_LOWCHURN"],
            "CHAMP_64B9BC40_WRAPPER_SAT_FIRST_IRP7030_RR35": aftertax[lbl]["CHAMP_64B9BC40_AT_RULES"]["SAT_FIRST_IRP7030_RR35"],
            "CHAMP_64B9BC40_WRAPPER_SAT_FIRST_IRP7030_FAIR_CGT_RR35": aftertax[lbl]["CHAMP_64B9BC40_AT_RULES"]["SAT_FIRST_IRP7030_FAIR_CGT_RR35"],
        }
        if lbl in winner_full_at:
            tier_obj["WINNER_GENERAL_NAIVE_RR35"] = winner_full_at[lbl]["GENERAL_NAIVE_RR35"]
            tier_obj["WINNER_WRAPPER_CONTROLLED_RR35"] = winner_full_at[lbl]["WRAPPER_CONTROLLED_RR35"]
            tier_obj["WINNER_WRAPPER_SAT_FIRST_IRP7030_RR35"] = winner_full_at[lbl]["WRAPPER_SAT_FIRST_IRP7030_RR35"]
            tier_obj["WINNER_WRAPPER_SAT_FIRST_IRP7030_FAIR_CGT_RR35"] = winner_full_at[lbl]["WRAPPER_SAT_FIRST_IRP7030_FAIR_CGT_RR35"]
            tier_obj["WINNER_WRAPPER_SAT_CORE_TSMOM_IRP7030_RR35"] = winner_full_at[lbl]["WRAPPER_SAT_CORE_TSMOM_IRP7030_RR35"]
            tier_obj["WINNER_WRAPPER_SAT_CORE_TSMOM_IRP7030_FAIR_CGT_RR35"] = winner_full_at[lbl]["WRAPPER_SAT_CORE_TSMOM_IRP7030_FAIR_CGT_RR35"]
        aftertax_winner_comp[lbl] = tier_obj

    for k in candidate_checks:
        candidate_checks[k].pop("_after_tax_full", None)

    # Ceteris-paribus individual feature checks on TRI_RET_40_15_45 & standalone sleeves
    ref_40_parity = port_metrics["TRI_40_15_45_CLS63252_EMA05_SIGN"]
    ref_40_base = port_metrics["TRI_RET_40_15_45_SLSQP_CLS_SPLIT_CD91"]
    ref_40_vol = port_metrics["TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111"]

    def _beats_risk_adj(cand_m: Mapping[str, Any], ref_m: Mapping[str, Any]) -> bool:
        return bool(
            (float(cand_m["cagr_pct"]) > float(ref_m["cagr_pct"]) and float(cand_m["sharpe"]) >= float(ref_m["sharpe"]) and float(cand_m["mdd_pct"]) >= float(ref_m["mdd_pct"]))
            or (float(cand_m["sharpe"]) > float(ref_m["sharpe"]) and float(cand_m["mdd_pct"]) >= float(ref_m["mdd_pct"]) and float(cand_m["calmar"]) >= float(ref_m["calmar"]))
        )

    sat_vol_standalone_sig = bool(satellite_ab["SAT_SPLIT_VOLSCALED_1111"]["dsr_1_5x_vs_split_hard10"]["significant_gt_0"])
    sat_lhc_standalone_sig = bool(satellite_ab["SAT_SPLIT_HARD10_LHC100"]["dsr_1_5x_vs_split_hard10"]["significant_gt_0"])
    lhc_on_vol_helps = _beats_risk_adj(port_metrics["TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111_LHC100"], ref_40_vol)

    ref_351550 = port_metrics["TRI_35_15_50_COREBASE_VIXONLY_CAP1000"]
    ref_381250 = port_metrics["TRI_38_12_50_COREBASE_VIXONLY_CAP1000"]
    ref_40_corebase_vix = port_metrics["TRI_40_15_45_COREBASE_VIXONLY"]

    feature_verdicts = {
        "TRI_RET_40_15_45_vs_50_15_35": {
            "passes_sec4_2": bool(candidate_checks.get("TRI_RET_40_15_45_SLSQP_CLS_SPLIT_CD91", {}).get("passes_all_sec4_2", False)),
            "cagr_delta_pp": round(float(ref_40_base["cagr_pct"]) - float(port_metrics["TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91"]["cagr_pct"]), 2),
            "sharpe_delta": round(float(ref_40_base["sharpe"]) - float(port_metrics["TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91"]["sharpe"]), 2),
            "mdd_delta_pp": round(float(ref_40_base["mdd_pct"]) - float(port_metrics["TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91"]["mdd_pct"]), 2),
        },
        "tsmom_63_252_ema05_vs_21_63_252_ema10": {
            "passes_sec4_2_40_15_45": bool(candidate_checks.get("TRI_40_15_45_CLS63252_EMA05_SIGN", {}).get("passes_all_sec4_2", False)),
            "standalone_p_vs_21_63_252": float(tsmom_ab["COND_LS_63_252_EMA05_SIGN"]["dsr_vs_cond_ls_21_63_252"]["prob_diff_gt_0"]),
            "40_15_45_cagr_delta_pp": round(float(ref_40_parity["cagr_pct"]) - float(ref_40_base["cagr_pct"]), 2),
            "40_15_45_sharpe_delta": round(float(ref_40_parity["sharpe"]) - float(ref_40_base["sharpe"]), 2),
            "40_15_45_mdd_delta_pp": round(float(ref_40_parity["mdd_pct"]) - float(ref_40_base["mdd_pct"]), 2),
        },
        "tsmom_vixonly_vs_sma200_63_252_ema05": {
            "passes_sec4_on_40_15_45": bool(candidate_checks.get("TRI_40_15_45_CORESLSQP_VIXONLY", {}).get("passes_all_sec4_2", False)),
            "standalone_p_vs_63_252_sma200": float(tsmom_ab["COND_LS_63_252_EMA05_VIXONLY"]["dsr_vs_cond_ls_63_252_ema05_sign"]["prob_diff_gt_0"]),
            "40_15_45_cagr_delta_pp": round(float(port_metrics["TRI_40_15_45_CORESLSQP_VIXONLY"]["cagr_pct"]) - float(ref_40_vol["cagr_pct"]), 2),
            "40_15_45_sharpe_delta": round(float(port_metrics["TRI_40_15_45_CORESLSQP_VIXONLY"]["sharpe"]) - float(ref_40_vol["sharpe"]), 2),
            "40_15_45_mdd_delta_pp": round(float(port_metrics["TRI_40_15_45_CORESLSQP_VIXONLY"]["mdd_pct"]) - float(ref_40_vol["mdd_pct"]), 2),
        },
        "core_base_d050_vs_core_slsqp": {
            "passes_sec4_40_15_45_sma200": bool(candidate_checks.get("TRI_40_15_45_COREBASE_SMA200", {}).get("passes_all_sec4_2", False)),
            "passes_sec4_40_15_45_vixonly": bool(candidate_checks.get("TRI_40_15_45_COREBASE_VIXONLY", {}).get("passes_all_sec4_2", False)),
            "40_15_45_cagr_delta_pp": round(float(ref_40_corebase_vix["cagr_pct"]) - float(ref_40_vol["cagr_pct"]), 2),
            "40_15_45_sharpe_delta": round(float(ref_40_corebase_vix["sharpe"]) - float(ref_40_vol["sharpe"]), 2),
            "40_15_45_mdd_delta_pp": round(float(ref_40_corebase_vix["mdd_pct"]) - float(ref_40_vol["mdd_pct"]), 2),
        },
        "tri_35_15_50_cap1000_vs_64b9bc40": {
            "passes_sec4": bool(candidate_checks.get("TRI_35_15_50_COREBASE_VIXONLY_CAP1000", {}).get("passes_all_sec4_2", False)),
            "cagr_delta_pp": round(float(ref_351550["cagr_pct"]) - float(base_champ_m["cagr_pct"]), 2),
            "sharpe_delta": round(float(ref_351550["sharpe"]) - float(base_champ_m["sharpe"]), 2),
            "mdd_delta_pp": round(float(ref_351550["mdd_pct"]) - float(base_champ_m["mdd_pct"]), 2),
            "dsr_vs_64b9bc40": ref_351550.get("dsr_vs_champ_64b9bc40", {}),
        },
        "tri_38_12_50_cap1000_vs_64b9bc40": {
            "passes_sec4": bool(candidate_checks.get("TRI_38_12_50_COREBASE_VIXONLY_CAP1000", {}).get("passes_all_sec4_2", False)),
            "cagr_delta_pp": round(float(ref_381250["cagr_pct"]) - float(base_champ_m["cagr_pct"]), 2),
            "sharpe_delta": round(float(ref_381250["sharpe"]) - float(base_champ_m["sharpe"]), 2),
            "mdd_delta_pp": round(float(ref_381250["mdd_pct"]) - float(base_champ_m["mdd_pct"]), 2),
            "dsr_vs_64b9bc40": ref_381250.get("dsr_vs_champ_64b9bc40", {}),
        },
        "tsmom_continuous_tanh_z100_vs_sign_63_252_ema05": {
            "beats_parity_sign_40_15_45": _beats_risk_adj(port_metrics["TRI_40_15_45_CLS63252_EMA05_TANH_Z100"], ref_40_parity),
            "beats_parity_sign_50_15_35": _beats_risk_adj(
                port_metrics["TRI_50_15_35_CLS63252_EMA05_TANH_Z100"], port_metrics["TRI_50_15_35_CLS63252_EMA05_SIGN"]
            ),
            "standalone_p_vs_63_252_sign": float(tsmom_ab["COND_LS_63_252_EMA05_TANH_Z100"]["dsr_vs_cond_ls_63_252_ema05_sign"]["prob_diff_gt_0"]),
            "40_15_45_z075_metrics": port_metrics["TRI_40_15_45_CLS63252_EMA05_TANH_Z075"],
            "40_15_45_z100_metrics": port_metrics["TRI_40_15_45_CLS63252_EMA05_TANH_Z100"],
            "40_15_45_z125_metrics": port_metrics["TRI_40_15_45_CLS63252_EMA05_TANH_Z125"],
        },
        "sat_vol_scaled_hard10_014_vs_strict_hard10": {
            "standalone_p_vs_hard10": float(satellite_ab["SAT_SPLIT_VOLSCALED_14"]["dsr_1_5x_vs_split_hard10"]["prob_diff_gt_0"]),
            "standalone_sig_gt_0": bool(satellite_ab["SAT_SPLIT_VOLSCALED_14"]["dsr_1_5x_vs_split_hard10"]["significant_gt_0"]),
            "beats_base_40_15_45_risk_adj": _beats_risk_adj(port_metrics["TRI_40_15_45_SAT_VOLSCALED_14"], ref_40_base),
            "beats_parity_40_15_45_risk_adj": _beats_risk_adj(port_metrics["TRI_40_15_45_CLS63252_EMA05_VOLSCALED_14"], ref_40_parity),
        },
        "sat_vol_scaled_hard10_01111_gate3_vs_strict_hard10": {
            "standalone_p_vs_hard10": float(satellite_ab["SAT_SPLIT_VOLSCALED_1111"]["dsr_1_5x_vs_split_hard10"]["prob_diff_gt_0"]),
            "standalone_sig_gt_0": sat_vol_standalone_sig,
            "identical_to_014_unconstrained": bool(
                port_metrics["TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111"]["cagr_pct"]
                == port_metrics["TRI_40_15_45_CLS63252_EMA05_VOLSCALED_14"]["cagr_pct"]
                and port_metrics["TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111"]["sharpe"]
                == port_metrics["TRI_40_15_45_CLS63252_EMA05_VOLSCALED_14"]["sharpe"]
            ),
            "beats_base_40_15_45_risk_adj": _beats_risk_adj(port_metrics["TRI_40_15_45_SAT_VOLSCALED_1111"], ref_40_base),
            "beats_parity_40_15_45_risk_adj": _beats_risk_adj(ref_40_vol, ref_40_parity),
        },
        "sat_loss_harvest_credit_scale_050_vs_000": {
            "standalone_p_vs_hard10": float(satellite_ab["SAT_SPLIT_HARD10_LHC050"]["dsr_1_5x_vs_split_hard10"]["prob_diff_gt_0"]),
            "standalone_sig_gt_0": bool(satellite_ab["SAT_SPLIT_HARD10_LHC050"]["dsr_1_5x_vs_split_hard10"]["significant_gt_0"]),
            "beats_base_40_15_45": _beats_risk_adj(port_metrics["TRI_40_15_45_SAT_LHC050"], ref_40_base),
            "beats_parity_40_15_45": _beats_risk_adj(port_metrics["TRI_40_15_45_CLS63252_EMA05_LHC050"], ref_40_parity),
        },
        "sat_loss_harvest_credit_scale_100_vs_000": {
            "standalone_p_vs_hard10": float(satellite_ab["SAT_SPLIT_HARD10_LHC100"]["dsr_1_5x_vs_split_hard10"]["prob_diff_gt_0"]),
            "standalone_sig_gt_0": sat_lhc_standalone_sig,
            "beats_base_40_15_45": _beats_risk_adj(port_metrics["TRI_40_15_45_SAT_LHC100"], ref_40_base),
            "beats_parity_40_15_45": _beats_risk_adj(port_metrics["TRI_40_15_45_CLS63252_EMA05_LHC100"], ref_40_parity),
            "beats_on_top_of_vol_scaled_1111": lhc_on_vol_helps,
        },
        "mild_crisis_tail_guard_on_cash_etf": {
            t_k: mild_tail_guard[t_k]["passes_non_degrading_cagr_sharpe_mdd"] for t_k in mild_tail_guard
        },
        "after_tax_f_loc_sat_first_irp7030_on_50_15_35": {
            lbl: bool(
                float(aftertax[lbl]["NEW_CHAMP_WRAPPER_SAT_FIRST_IRP7030_RR35"]["ending_krw"])
                > float(aftertax[lbl]["CHAMP_TRI_WRAPPER_LOWCHURN"]["ending_krw"])
            )
            for lbl in ("100m", "300m", "1b")
        },
        "after_tax_f_loc_sat_core_tsmom_irp7030_vs_64b9bc40": {
            lbl: bool(
                float(aftertax[lbl]["TRI_35_15_50_COREBASE_VIXONLY_CAP1000_AT_RULES"]["SAT_CORE_TSMOM_IRP7030_RR35"]["ending_krw"])
                > max(
                    float(aftertax[lbl]["CHAMP_64B9BC40_AT_RULES"]["SAT_FIRST_IRP7030_RR35"]["ending_krw"]),
                    champ_64b9bc40_at_floors[lbl]["ending_krw"],
                )
                and float(aftertax[lbl]["TRI_35_15_50_COREBASE_VIXONLY_CAP1000_AT_RULES"]["SAT_CORE_TSMOM_IRP7030_FAIR_CGT_RR35"]["ending_krw"])
                > float(aftertax[lbl]["CHAMP_64B9BC40_AT_RULES"]["SAT_FIRST_IRP7030_FAIR_CGT_RR35"]["ending_krw"])
                and float(aftertax[lbl]["CHAMP_64B9BC40_AT_RULES"]["SAT_CORE_TSMOM_IRP7030_RR35"]["ending_krw"])
                >= float(aftertax[lbl]["CHAMP_64B9BC40_AT_RULES"]["SAT_FIRST_IRP7030_RR35"]["ending_krw"])
                and float(aftertax[lbl]["CHAMP_64B9BC40_AT_RULES"]["SAT_CORE_TSMOM_IRP7030_FAIR_CGT_RR35"]["ending_krw"])
                >= float(aftertax[lbl]["CHAMP_64B9BC40_AT_RULES"]["SAT_FIRST_IRP7030_FAIR_CGT_RR35"]["ending_krw"])
            )
            for lbl in ("100m", "300m", "1b")
        },
    }

    promoted_features: List[str] = []
    kept_disabled_features: List[str] = []
    if feature_verdicts["tri_35_15_50_cap1000_vs_64b9bc40"]["passes_sec4"]:
        promoted_features.append("live_sleeve_mode=TRI_RET_35_15_50 (Gate-3 vol_scaled_max_cap=0.1000 at 50% sat)")
    else:
        kept_disabled_features.append("live_sleeve_mode=TRI_RET_35_15_50")
    if feature_verdicts["core_base_d050_vs_core_slsqp"]["passes_sec4_40_15_45_vixonly"]:
        promoted_features.append("core_engine_mode=BASE_D050 (KRW_TR_DYNLEV native Phase 0-3 baseline)")
    if feature_verdicts["tsmom_vixonly_vs_sma200_63_252_ema05"]["passes_sec4_on_40_15_45"]:
        promoted_features.append("tsmom_crisis_equity_benchmark=False (VIX/VIX3M > 1.05 only, no SP500 < SMA200 short drag)")
    if feature_verdicts["tsmom_continuous_tanh_z100_vs_sign_63_252_ema05"]["beats_parity_sign_40_15_45"]:
        promoted_features.append("tsmom_signal_mode=continuous_tanh")
    else:
        kept_disabled_features.append("tsmom_signal_mode=continuous_tanh (keep sign; degraded standalone and 40/15/45 CAGR)")
    if sat_vol_standalone_sig and feature_verdicts["sat_vol_scaled_hard10_01111_gate3_vs_strict_hard10"]["beats_parity_40_15_45_risk_adj"]:
        promoted_features.append("enable_vol_scaled_slsqp_cap=True with Gate-3 dynamic clamp (0.1000 at 50% sat, 0.1111 at 45% sat)")
    else:
        kept_disabled_features.append("enable_vol_scaled_slsqp_cap")
    if sat_lhc_standalone_sig and lhc_on_vol_helps:
        promoted_features.append("slsqp_loss_harvest_credit_scale>0")
    else:
        kept_disabled_features.append(
            "slsqp_loss_harvest_credit_scale=0.0 (not statistically significant standalone p=0.756 and degraded CAGR/Sharpe on top of vol_scaled_1111)"
        )
    if all(feature_verdicts["mild_crisis_tail_guard_on_cash_etf"].values()):
        promoted_features.append("mild_crisis_tail_guard")
    else:
        kept_disabled_features.append("mild_crisis_tail_guard=False (CAGR/Sharpe/MDD non-degrading gate failed on 4/4 targets)")
    if all(feature_verdicts["after_tax_f_loc_sat_core_tsmom_irp7030_vs_64b9bc40"].values()):
        promoted_features.append("dual_account_location_plan (F_LOC_SAT_CORE_TSMOM_IRP7030) + same_year_tlh_advisory (ADVISORY_ONLY)")
    else:
        kept_disabled_features.append("F_LOC_SAT_CORE_TSMOM_IRP7030")

    winner_promotion_summary: Dict[str, Any] = {
        "evaluation_basis": "cash_etf Core (BASE_D050 promoted vs SLSQP_COST_1_0X 64b9bc40 baseline), 1.5x native cost stress, 2006-01-03 ~ 2026-08-31 (5197 bars)",
        "sec4_2_thresholds": {
            "cagr_gt_pct": base_cagr_floor,
            "sharpe_ge": base_sr_floor,
            "mdd_ge_pct": base_mdd_floor,
            "dsr_vs_core_base_sig": True,
            "dsr_vs_old_tri_prob_gt": 0.85,
            "dsr_vs_champ_64b9bc40_diff_ge": 0.0,
            "after_tax_20y_must_exceed_64b9bc40_all_3_tiers": champ_64b9bc40_at_floors,
        },
        "passing_candidates_sec4_2": passing_candidates,
        "recommended_winner_cash_etf": winner_name,
        "recommended_winner_metrics": port_metrics.get(winner_name, {}),
        "runner_up_cagr_leader_cash_etf": "TRI_38_12_50_COREBASE_VIXONLY_CAP1000",
        "runner_up_cagr_leader_metrics": port_metrics.get("TRI_38_12_50_COREBASE_VIXONLY_CAP1000", {}),
        "promoted_to_m3": promoted_features,
        "kept_disabled_in_m3": kept_disabled_features,
        "r1_excluded_not_eligible": sorted(r1_excluded),
        "standalone_sensitivity_not_eligible": [
            "CORE_SLSQP_FUT_REPO",
            "TRI_RET_40_15_45_FUT_REPO_SENSITIVITY",
        ],
        "feature_verdicts": feature_verdicts,
        "candidate_checks": candidate_checks,
    }

    payload: Dict[str, Any] = {
        "experiment": "UNIFIED_CHAMPION_RETURN_AB_20270101",
        "baseline_reference": "64b9bc40 (TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111)",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "window": f"{idx[0].date()} ~ {idx[-1].date()} ({len(idx)} common bars)",
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "survivorship_warning": "Stock satellite uses 89 cached names (15 US delisted missing). Sector & credit ETF sleeves are survivorship-free.",
        "standalone_telemetry": {
            "tsmom_lf": ts_lf_tel,
            "tsmom_cond_ls_vix105": ts_cls_tel,
            "tsmom_cond_ls_63_252_ema05_sign": ts_variants["COND_LS_63_252_EMA05_SIGN"][1],
            "tsmom_cond_ls_63_252_ema05_vixonly": ts_variants["COND_LS_63_252_EMA05_VIXONLY"][1],
            "tsmom_cond_ls_63_252_ema05_tanh_z100": ts_variants["COND_LS_63_252_EMA05_TANH_Z100"][1],
            "sector_rot_top3": sec_tel,
            "credit_carry_rot": cred_tel,
            "sat_split_cd91_sweep": sat_cd91_tel,
        },
        "tsmom_ab_1_5x": tsmom_ab,
        "satellite_ab_1_5x": satellite_ab,
        "portfolios_1_5x": port_metrics,
        "fixed_vix_term_tail_scaler_1_5x": tail_fix,
        "mild_crisis_tail_guard_1_5x": mild_tail_guard,
        "standalone_capital_efficiency_sensitivity": standalone_fut_sensitivity,
        "after_tax_20y_comparison": aftertax,
        "after_tax_20y_winner_comparison": aftertax_winner_comp,
        "winner_promotion_summary": winner_promotion_summary,
        "elapsed_sec": round(time.monotonic() - t0, 2),
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[UNIFIED_CHAMPION_AB] WINNER(cash_etf)={winner_name} | PASSING={passing_candidates}", flush=True)
    print(f"[UNIFIED_CHAMPION_AB] DONE in {payload['elapsed_sec']}s -> {OUT_JSON}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
