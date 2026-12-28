"""
scripts/run_safe_c_tri_ntz_and_slsqp_ab.py — Safe Item C: TRI_50_15_35 NTZ & SLSQP Cost-Aware A/B.

Isolated `SHADOW_ONLY` evaluation (zero default mutations):
  - **C1**: `TRI_50_15_35_EMA05` (`Core DYNFIN_200` + `LF_TSMOM` + `Sat EMA05`) with `BASE` vs
    `NTZ_H10_D01` (`1.5x` cost stress, turnover, friction, MDD, crisis windows, `delta_SR`).
  - **C2**: `optimize_cost_aware_weights()` exact convex SLSQP solver (`src/risk/cost_aware_optimizer.py`)
    tested directly inside `Satellite W10_K26_V35` (`ENG65_BASECAT35_EMA05`, `2006-01 ~ 2026-08`):
      1. `SAT_BASE`           (exact Exp 6 parity)
      2. `SAT_NTZ_H10_D01`    (P2 heuristic no-trade filter)
      3. `SAT_SLSQP_COST`     (SLSQP convex cost penalty `cost_scale=1.0`, `tax_rate=0.0`)
      4. `SAT_SLSQP_COST_TAX` (SLSQP convex cost + 22% unrealized gain tax penalty)

Outputs: benchmarks/safe_c_tri_ntz_and_slsqp_ab.json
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
    OOS_EXP1_PATH,
    _blend_3way,
    _build_lf_tsmom_from_helper,
)
from scripts.run_p2_cost_aware_and_futures_ab import NoTradeZoneSatelliteBacktester
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    SAT_END,
    SAT_START_FULL,
    _build_core_backtester,
    _load_shared_stock_panel,
    _load_verified_core_configs,
    _series_metrics,
)
from src.risk.barbell_drift_trim import smooth_score_panel_ema
from src.risk.cost_aware_optimizer import optimize_cost_aware_weights

CACHE_30Y = REPO_ROOT / "data" / "cache" / "historical_30yr"
OUT_JSON = BENCH_DIR / "safe_c_tri_ntz_and_slsqp_ab.json"


class SLSQPCostAwareSatelliteBacktester(ControlledComboBacktester):
    """Applies `optimize_cost_aware_weights` around target weights keeping gross budget exact."""

    def __init__(self, *args, slsqp_cost_scale: float = 1.0, slsqp_tax_rate: float = 0.0, slsqp_hard_cap: float | None = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.slsqp_cost_scale = float(slsqp_cost_scale)
        self.slsqp_tax_rate = float(slsqp_tax_rate)
        self.slsqp_hard_cap = float(slsqp_hard_cap) if slsqp_hard_cap is not None else None
        self.slsqp_calls = 0
        self.slsqp_success = 0
        self.max_exec_w = 0.0
        self.top_exec_sym = ""

    def allocate_portfolio(self, *args, **kwargs):
        tgt_w, exec_w, turnover, f_bps = super().allocate_portfolio(*args, **kwargs)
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

        # Causal annualized volatility diagonal approximation for fast, stable SLSQP tracking error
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
        # Invert target weights into implied expected alpha vector `alpha = lam * Sigma @ w_target`
        alpha = lam * (cov @ wt)
        # Statutory asymmetric costs: KRX sell STT 18 bps + 10 bps fee/spread; US ~10 bps round-trip
        buy_c = np.array([0.0012 if (s.isdigit() or s.endswith((".KS", ".KQ"))) else 0.0005 for s in syms], dtype=np.float64)
        sell_c = np.array([0.0028 if (s.isdigit() or s.endswith((".KS", ".KQ"))) else 0.0006 for s in syms], dtype=np.float64)
        g_pos = np.array([max(0.0, float(unreal_map.get(s, 0.0))) for s in syms], dtype=np.float64)
        if self.slsqp_hard_cap is not None:
            ub = np.maximum(wt, self.slsqp_hard_cap)
        else:
            ub = np.maximum(wp, np.maximum(wt, float(self.max_stock_weight)))
        lb = np.zeros(n, dtype=np.float64)

        sol = optimize_cost_aware_weights(
            alpha,
            cov,
            wp,
            buy_c,
            sell_c,
            risk_aversion=lam,
            cost_scale=self.slsqp_cost_scale,
            unrealized_gain_frac=g_pos if self.slsqp_tax_rate > 0.0 else None,
            tax_rate=self.slsqp_tax_rate,
            lower_bounds=lb,
            upper_bounds=ub,
            target_sum_bounds=(max(0.0, gross_tgt - 0.02), min(1.0, gross_tgt + 0.02)),
            cost_multiplier=1.0,
            max_iter=120,
        )
        self.slsqp_calls += 1
        if sol["success"]:
            self.slsqp_success += 1
            w_new = sol["weights"]
            new_exec = {s: float(w_new[i]) for i, s in enumerate(syms) if float(w_new[i]) > 1e-4}
            for s, wv in new_exec.items():
                if wv > self.max_exec_w:
                    self.max_exec_w = wv
                    self.top_exec_sym = s
            all_k = set(cur_w.keys()) | set(new_exec.keys())
            new_turn = 0.5 * sum(abs(new_exec.get(k, 0.0) - cur_w.get(k, 0.0)) for k in all_k)
            scale = (new_turn / turnover) if turnover > 1e-9 else 0.0
            return tgt_w, new_exec, new_turn, float(f_bps) * min(1.0, max(0.0, scale))
        return tgt_w, exec_w, turnover, f_bps


def main() -> int:
    t0 = time.monotonic()
    print("\n=== SAFE ITEM C: TRI_50_15_35 NTZ & SLSQP Cost-Aware Optimizer A/B ===", flush=True)
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    oos = pd.read_parquet(OOS_EXP1_PATH)
    oos["date"] = pd.to_datetime(oos["date"])
    oos["z_base20_ema05_ssot"] = smooth_score_panel_ema(oos, "z_base20", alpha=0.50)
    dts_ema, mps_ema = _build_score_map(oos, "z_base20_ema05_ssot")
    shared_cache: Dict[str, Any] = {}
    eng_cache: Dict[pd.Timestamp, Dict[str, float]] = {}
    common_kw = dict(
        pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
        initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
        top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
        regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
        force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35,
        krx_mode="none", krx_weight=0.0, engine_score_cache=eng_cache, shared_cache=shared_cache,
    )

    sat_specs = [
        ("SAT_BASE", ControlledComboBacktester(**common_kw)),
        ("SAT_NTZ_H10_D01", NoTradeZoneSatelliteBacktester(**common_kw, ntz_hurdle_mult=1.0, ntz_min_delta=0.01, ntz_rt_bps=22.0)),
        ("SAT_SLSQP_COST", SLSQPCostAwareSatelliteBacktester(**common_kw, slsqp_cost_scale=1.0, slsqp_tax_rate=0.0, slsqp_hard_cap=0.12)),
        ("SAT_SLSQP_TAX22_UNC", SLSQPCostAwareSatelliteBacktester(**common_kw, slsqp_cost_scale=1.0, slsqp_tax_rate=0.22, slsqp_hard_cap=None)),
        ("SAT_SLSQP_TAX22_CAP12", SLSQPCostAwareSatelliteBacktester(**common_kw, slsqp_cost_scale=1.0, slsqp_tax_rate=0.22, slsqp_hard_cap=0.12)),
        ("SAT_SLSQP_TAX22_CAP15", SLSQPCostAwareSatelliteBacktester(**common_kw, slsqp_cost_scale=1.0, slsqp_tax_rate=0.22, slsqp_hard_cap=0.15)),
    ]

    sat_rows: List[Dict[str, Any]] = []
    sat_r15: Dict[str, pd.Series] = {}
    for lbl, bt in sat_specs:
        ts = time.monotonic()
        bt._panel = panel
        r = _run_sat_with_telemetry(bt, start_date=OOS_START, end_date=SAT_END)
        sat_r15[lbl] = r["_r15"]
        rec: Dict[str, Any] = {
            "variant": lbl,
            "cagr_1x_pct": round(float(r["metrics"]["cagr_pct"]), 2),
            "cagr_15x_pct": round(float(r["metrics_15"]["cagr_pct"]), 2),
            "sharpe_15x": round(float(r["metrics_15"]["sharpe"]), 2),
            "mdd_pct": round(float(r["metrics"]["mdd_pct"]), 2),
            "turnover_ann": round(float(r["turnover_ann"]), 2),
            "friction_bps": round(float(r["total_friction_bps"]), 1),
            "max_obs_w_pct": round(float(r.get("max_obs_weight", 0.0)) * 100.0, 2),
            "elapsed_sec": round(time.monotonic() - ts, 1),
        }
        if isinstance(bt, SLSQPCostAwareSatelliteBacktester):
            rec["slsqp_calls"] = bt.slsqp_calls
            rec["slsqp_success_pct"] = round(100.0 * bt.slsqp_success / max(1, bt.slsqp_calls), 1)
            rec["max_exec_w_pct"] = round(bt.max_exec_w * 100.0, 2)
            rec["top_exec_sym"] = bt.top_exec_sym
        if lbl != "SAT_BASE":
            rec["dsr_15x_vs_base"] = _paired_dsr(sat_r15[lbl], sat_r15["SAT_BASE"])
        sat_rows.append(rec)
        pb = rec.get("dsr_15x_vs_base", {}).get("prob_diff_gt_0", float("nan"))
        mx = rec.get("max_exec_w_pct", rec["max_obs_w_pct"])
        tp = rec.get("top_exec_sym", "-")
        ok = rec.get("slsqp_success_pct", float("nan"))
        print(
            f"  [C2 {lbl:22s}] 1.5x {rec['cagr_15x_pct']:5.2f}%/{rec['sharpe_15x']:.2f} MDD {rec['mdd_pct']:6.2f}% "
            f"| Turn {rec['turnover_ann']:5.2f}x Fric {rec['friction_bps']:6.1f} | MaxW {mx:5.1f}% ({tp}) ok={ok:.1f}% | p>base={pb:.3f} ({rec['elapsed_sec']}s)",
            flush=True,
        )

    # C1: TRI_50_15_35_EMA05 comparison (BASE vs NTZ_H10_D01 vs SLSQP_COST vs SLSQP_COST_TAX)
    cfgs = _load_verified_core_configs()
    bt_core = _build_core_backtester(cfgs["KRW_TR_DYNLEV"], dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0, total_friction_multiplier=1.5)
    core_15 = pd.Series(bt_core.run_simulation().daily_returns).sort_index()
    core_15.index = pd.to_datetime(core_15.index)
    cta_15 = _build_lf_tsmom_from_helper(core_15.index, cost_mult=1.5)
    kdf = pd.read_parquet(CACHE_30Y / "krw_cd91_fred.parquet")
    kdf["date_available"] = pd.to_datetime(kdf["date_available"])
    kr_rf_d = (pd.to_numeric(kdf.sort_values("date_available").set_index("date_available")["krw_cd91"], errors="coerce") / 100.0).clip(0.0, 0.30).reindex(core_15.index, method="ffill").fillna(0.03).shift(1).fillna(0.03) / 252.0

    tri_rows: List[Dict[str, Any]] = []
    tri_base = _blend_3way(core_15, cta_15, sat_r15["SAT_BASE"], 0.50, 0.15, 0.35, rebal_freq_days=63, rebal_cost_bps_rt=22.5)
    for lbl in ("SAT_BASE", "SAT_NTZ_H10_D01", "SAT_SLSQP_COST", "SAT_SLSQP_TAX22_UNC", "SAT_SLSQP_TAX22_CAP12", "SAT_SLSQP_TAX22_CAP15"):
        tri_s = _blend_3way(core_15, cta_15, sat_r15[lbl], 0.50, 0.15, 0.35, rebal_freq_days=63, rebal_cost_bps_rt=22.5)
        m = _series_metrics(tri_s)
        dsr = _block_bootstrap_sharpe_diff_ci(
            tri_s.to_numpy(dtype=np.float64), tri_base.to_numpy(dtype=np.float64),
            rf_daily=kr_rf_d.reindex(tri_s.index).fillna(0.03 / 252.0).to_numpy(dtype=np.float64),
            n_boot=2000, block_len=21, seed=42,
        ) if lbl != "SAT_BASE" else None
        tri_rows.append({"tri_book": f"TRI_50_15_35__{lbl}", "metrics_15x": m, "dsr_vs_tri_base": dsr})
        pb = dsr["prob_diff_gt_0"] if dsr else float("nan")
        print(
            f"  [C1 TRI__{lbl:22s}] 1.5x {m['cagr_pct']:5.2f}% Vol {m['ann_vol_pct']:5.2f}% SR {m['sharpe']:.2f} MDD {m['mdd_pct']:6.2f}% "
            f"| 08:{m['gfc_2008']:+5.1f}% 20Q1:{m['covid_2020_q1']:+5.1f}% 22:{m['hike_2022']:+5.1f}% | p>base={pb:.3f}",
            flush=True,
        )

    out = {
        "experiment": "SAFE_ITEM_C_TRI_NTZ_AND_SLSQP_COST_AWARE_AB",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "satellite_c2_15x": sat_rows,
        "tri_50_15_35_c1_15x": tri_rows,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
