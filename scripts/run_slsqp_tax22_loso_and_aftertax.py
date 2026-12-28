"""
scripts/run_slsqp_tax22_loso_and_aftertax.py — Rigorous Audit of `SAT_SLSQP_TAX22` (SHADOW_ONLY).

Checks whether `SAT_SLSQP_TAX22_CAP12`'s +2.94%p edge (`19.35% -> 22.29%`, `Turn 12.52x -> 4.15x`)
is a robust "let winners run + tax deferral" effect or fragile single-winner concentration:
  1. **Tax-Rate Sensitivity & True Hard-Cap Audit** (`FULL_89`, `1.5x` cost stress):
     `SAT_BASE`, `TAX00_CAP12`, `TAX05_CAP12`, `TAX10_CAP12`, `TAX15_CAP12`,
     `TAX22_CAP12` (`ub=max(wt, 0.12)`), `TAX22_HARD12` (`ub=0.12` strict, forces trims past 12%!),
     plus `subperiod` split (`2006-2015` vs `2016-2026`) and top-10 max weight audit.
  2. **LOSO (Leave-Winners-Out) Stress** (`DROP_009150`, `DROP_ALNY`, `DROP_086520`, `DROP_028300`,
     `DROP_TOP4_WINNERS`) comparing `SAT_BASE` vs `TAX22_CAP12` vs `TAX22_HARD12` (and `TRI_50_15_35`!).
  3. **Controlled After-Tax Compounding (`100M / 300M / 1B KRW`, `20.6 yrs`)**:
     Shows BOTH equal-realization control (`0.65`) AND turnover-mapped realization
     (`min(0.90, max(0.25, turn_ann / 15.0))`) with terminal liquidation tax for apples-to-apples wealth.

Outputs: benchmarks/slsqp_tax22_loso_and_aftertax.json
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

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
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    SAT_END,
    SAT_START_FULL,
    _build_core_backtester,
    _clone_panel_without_symbols,
    _load_shared_stock_panel,
    _load_verified_core_configs,
    _series_metrics,
)
from src.backtest.historical_stock_universe_backtester import MultiStockPanel
from src.risk.asset_location_tax_optimizer import simulate_after_tax_portfolio
from src.risk.barbell_drift_trim import smooth_score_panel_ema
from src.risk.cost_aware_optimizer import optimize_cost_aware_weights

CACHE_30Y = REPO_ROOT / "data" / "cache" / "historical_30yr"
OUT_JSON = BENCH_DIR / "slsqp_tax22_loso_and_aftertax.json"


class AuditedSLSQPBacktester(ControlledComboBacktester):
    """SLSQP cost+tax optimizer supporting `strict_hard_cap` (clamps even existing winners!)."""

    def __init__(
        self,
        *args,
        slsqp_cost_scale: float = 1.0,
        slsqp_tax_rate: float = 0.0,
        cap_mode: str = "soft_wt12",  # "soft_wt12" | "strict_hard12" | "strict_hard10"
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.slsqp_cost_scale = float(slsqp_cost_scale)
        self.slsqp_tax_rate = float(slsqp_tax_rate)
        self.cap_mode = str(cap_mode)
        self.slsqp_calls = 0
        self.slsqp_success = 0
        self.exec_max_w = 0.0
        self.exec_top_sym = ""
        self.exec_max_w_series: List[float] = []
        self.top_sym_hist: Dict[str, float] = {}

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
        g_pos = np.array([max(0.0, float(unreal_map.get(s, 0.0))) for s in syms], dtype=np.float64)

        if self.cap_mode == "strict_hard10":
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
            unrealized_gain_frac=g_pos if self.slsqp_tax_rate > 0.0 else None,
            tax_rate=self.slsqp_tax_rate,
            lower_bounds=lb,
            upper_bounds=ub,
            target_sum_bounds=(min_sum, max_sum),
            cost_multiplier=1.0,
            max_iter=120,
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


def _filter_panel_symbols(panel: MultiStockPanel, drop_syms: Sequence[str]) -> MultiStockPanel:
    return _clone_panel_without_symbols(panel, list(drop_syms)) if drop_syms else panel


def _subperiod_cagr_sr(r: pd.Series, start: str, end: str, rf_ann: float = 0.02) -> Tuple[float, float]:
    s = r.loc[(r.index >= start) & (r.index <= end)].dropna()
    if len(s) < 60:
        return float("nan"), float("nan")
    ny = len(s) / 252.0
    cagr = (float((1.0 + s).prod()) ** (1.0 / ny) - 1.0) * 100.0
    ex = s - rf_ann / 252.0
    sr = float(ex.mean() / (float(s.std(ddof=1)) + 1e-12) * np.sqrt(252.0))
    return round(cagr, 2), round(sr, 2)


def _run_one(
    pipe: Any,
    panel: MultiStockPanel,
    dts_ema: List[pd.Timestamp],
    mps_ema: List[Dict[str, float]],
    shared_cache: Dict[str, Any],
    eng_cache: Dict[pd.Timestamp, Dict[str, float]],
    *,
    mode: str,
    tax_rate: float = 0.0,
    cap_mode: str = "soft_wt12",
) -> Tuple[Dict[str, Any], pd.Series]:
    kw = dict(
        pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
        initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
        top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
        regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
        force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35,
        krx_mode="none", krx_weight=0.0, engine_score_cache=eng_cache, shared_cache=shared_cache,
    )
    if mode == "BASE":
        bt: ControlledComboBacktester = ControlledComboBacktester(**kw)
    else:
        bt = AuditedSLSQPBacktester(**kw, slsqp_cost_scale=1.0, slsqp_tax_rate=tax_rate, cap_mode=cap_mode)
    bt._panel = panel
    res = _run_sat_with_telemetry(bt, start_date=OOS_START, end_date=SAT_END)
    r15: pd.Series = res["_r15"]
    c1, sr1 = _subperiod_cagr_sr(r15, "2006-01-01", "2015-12-31")
    c2, sr2 = _subperiod_cagr_sr(r15, "2016-01-01", "2026-08-31")
    info: Dict[str, Any] = {
        "cagr_1x_pct": round(float(res["metrics"]["cagr_pct"]), 2),
        "cagr_15x_pct": round(float(res["metrics_15"]["cagr_pct"]), 2),
        "sharpe_15x": round(float(res["metrics_15"]["sharpe"]), 2),
        "mdd_pct": round(float(res["metrics"]["mdd_pct"]), 2),
        "turnover_ann": round(float(res["turnover_ann"]), 2),
        "friction_bps": round(float(r_f := res["total_friction_bps"]), 1),
        "sub_06_15": {"cagr_15x": c1, "sr_15x": sr1},
        "sub_16_26": {"cagr_15x": c2, "sr_15x": sr2},
    }
    _ = r_f
    if isinstance(bt, AuditedSLSQPBacktester):
        info["slsqp_success_pct"] = round(100.0 * bt.slsqp_success / max(1, bt.slsqp_calls), 1)
        info["exec_max_w_pct"] = round(bt.exec_max_w * 100.0, 2)
        info["exec_p99_w_pct"] = round(float(np.quantile(bt.exec_max_w_series, 0.99)) * 100.0, 2) if bt.exec_max_w_series else 0.0
        info["exec_top_sym"] = bt.exec_top_sym
        info["top5_max_w_syms"] = {k: round(v * 100.0, 2) for k, v in sorted(bt.top_sym_hist.items(), key=lambda kv: -kv[1])[:5]}
    return info, r15


def main() -> int:
    t0 = time.monotonic()
    print("\n=== AUDIT: SAT_SLSQP_TAX22 Sensitivity, Hard-Cap, LOSO & After-Tax ===", flush=True)
    pipe, full_panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    oos = pd.read_parquet(OOS_EXP1_PATH)
    oos["date"] = pd.to_datetime(oos["date"])
    oos["z_base20_ema05_ssot"] = smooth_score_panel_ema(oos, "z_base20", alpha=0.50)
    dts_ema, mps_ema = _build_score_map(oos, "z_base20_ema05_ssot")

    shared_full: Dict[str, Any] = {}
    eng_full: Dict[pd.Timestamp, Dict[str, float]] = {}

    # Part 1: Tax-rate sweep & TRUE hard-cap audit on FULL_89
    print("\n  [PART 1: FULL_89 Tax-Rate Sensitivity & True Hard-Cap]", flush=True)
    p1_rows: List[Dict[str, Any]] = []
    p1_r15: Dict[str, pd.Series] = {}
    for lbl, mode, tr, cm in [
        ("SAT_BASE", "BASE", 0.0, "soft_wt12"),
        ("SLSQP_TAX00_CAP12", "SLSQP", 0.00, "soft_wt12"),
        ("SLSQP_TAX05_CAP12", "SLSQP", 0.05, "soft_wt12"),
        ("SLSQP_TAX10_CAP12", "SLSQP", 0.10, "soft_wt12"),
        ("SLSQP_TAX15_CAP12", "SLSQP", 0.15, "soft_wt12"),
        ("SLSQP_TAX22_CAP12", "SLSQP", 0.22, "soft_wt12"),
        ("SLSQP_TAX22_HARD12", "SLSQP", 0.22, "strict_hard12"),
        ("SLSQP_TAX22_HARD10", "SLSQP", 0.22, "strict_hard10"),
    ]:
        info, r15 = _run_one(pipe, full_panel, dts_ema, mps_ema, shared_full, eng_full, mode=mode, tax_rate=tr, cap_mode=cm)
        info["variant"] = lbl
        p1_r15[lbl] = r15
        if lbl != "SAT_BASE":
            info["dsr_vs_base"] = _paired_dsr(r15, p1_r15["SAT_BASE"])
        p1_rows.append(info)
        pb = info.get("dsr_vs_base", {}).get("prob_diff_gt_0", float("nan"))
        mx = info.get("exec_max_w_pct", float("nan"))
        print(
            f"    {lbl:20s} | 1.5x {info['cagr_15x_pct']:5.2f}%/{info['sharpe_15x']:.2f} MDD {info['mdd_pct']:6.2f}% "
            f"| Turn {info['turnover_ann']:5.2f}x Fric {info['friction_bps']:6.1f} | MaxW {mx:5.1f}% "
            f"| 06-15:{info['sub_06_15']['cagr_15x']:5.1f}%({info['sub_06_15']['sr_15x']:.2f}) "
            f"16-26:{info['sub_16_26']['cagr_15x']:5.1f}%({info['sub_16_26']['sr_15x']:.2f}) | p>base={pb:.3f}",
            flush=True,
        )

    # Part 2: LOSO (Leave-Winners-Out) Stress!
    print("\n  [PART 2: Leave-Winners-Out (LOSO) Stress — Fresh Cache per Drop!]", flush=True)
    loso_rows: List[Dict[str, Any]] = []
    loso_r15_map: Dict[str, Dict[str, pd.Series]] = {}
    for scen, drops in [
        ("FULL_89", ()),
        ("DROP_009150", ("009150",)),
        ("DROP_ALNY", ("ALNY",)),
        ("DROP_086520", ("086520",)),
        ("DROP_028300", ("028300",)),
        ("DROP_TOP4_WINNERS", ("009150", "ALNY", "086520", "028300")),
    ]:
        p_sub = _filter_panel_symbols(full_panel, drops)
        sc_cache: Dict[str, Any] = {}
        ec_cache: Dict[pd.Timestamp, Dict[str, float]] = {}
        s_r15: Dict[str, pd.Series] = {}
        s_entry: Dict[str, Any] = {"scenario": scen, "dropped": list(drops), "variants": {}}
        for lbl, mode, tr, cm in [
            ("SAT_BASE", "BASE", 0.0, "soft_wt12"),
            ("SLSQP_TAX22_CAP12", "SLSQP", 0.22, "soft_wt12"),
            ("SLSQP_TAX22_HARD12", "SLSQP", 0.22, "strict_hard12"),
        ]:
            if scen == "FULL_89":
                info = next(x for x in p1_rows if x["variant"] == lbl)
                r15 = p1_r15[lbl]
            else:
                info, r15 = _run_one(pipe, p_sub, dts_ema, mps_ema, sc_cache, ec_cache, mode=mode, tax_rate=tr, cap_mode=cm)
            s_r15[lbl] = r15
            entry_v = dict(info)
            if lbl != "SAT_BASE":
                entry_v["dsr_vs_base_in_scen"] = _paired_dsr(r15, s_r15["SAT_BASE"])
            s_entry["variants"][lbl] = entry_v
        loso_r15_map[scen] = s_r15
        loso_rows.append(s_entry)
        vb = s_entry["variants"]["SAT_BASE"]
        vc = s_entry["variants"]["SLSQP_TAX22_CAP12"]
        vh = s_entry["variants"]["SLSQP_TAX22_HARD12"]
        print(
            f"    {scen:18s} | BASE {vb['cagr_15x_pct']:5.2f}%/{vb['sharpe_15x']:.2f} "
            f"| CAP12 {vc['cagr_15x_pct']:5.2f}%/{vc['sharpe_15x']:.2f} (p={vc['dsr_vs_base_in_scen']['prob_diff_gt_0']:.3f}, dCAGR={vc['cagr_15x_pct']-vb['cagr_15x_pct']:+.2f}) "
            f"| HARD12 {vh['cagr_15x_pct']:5.2f}%/{vh['sharpe_15x']:.2f} (p={vh['dsr_vs_base_in_scen']['prob_diff_gt_0']:.3f}, dCAGR={vh['cagr_15x_pct']-vb['cagr_15x_pct']:+.2f})",
            flush=True,
        )

    # Part 3: TRI_50_15_35 under DROP_TOP4_WINNERS & Controlled After-Tax Compounding
    print("\n  [PART 3: TRI_50_15_35 DROP_TOP4 + Controlled After-Tax (20.6 yrs)]", flush=True)
    cfgs = _load_verified_core_configs()
    bt_core = _build_core_backtester(cfgs["KRW_TR_DYNLEV"], dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0, total_friction_multiplier=1.5)
    core_15 = pd.Series(bt_core.run_simulation().daily_returns).sort_index()
    core_15.index = pd.to_datetime(core_15.index)
    cta_15 = _build_lf_tsmom_from_helper(core_15.index, cost_mult=1.5)
    kdf = pd.read_parquet(CACHE_30Y / "krw_cd91_fred.parquet")
    kdf["date_available"] = pd.to_datetime(kdf["date_available"])
    kr_rf_d = (pd.to_numeric(kdf.sort_values("date_available").set_index("date_available")["krw_cd91"], errors="coerce") / 100.0).clip(0.0, 0.30).reindex(core_15.index, method="ffill").fillna(0.03).shift(1).fillna(0.03) / 252.0

    tri_loso: List[Dict[str, Any]] = []
    for scen in ("FULL_89", "DROP_TOP4_WINNERS"):
        tb = _blend_3way(core_15, cta_15, loso_r15_map[scen]["SAT_BASE"], 0.50, 0.15, 0.35, rebal_freq_days=63, rebal_cost_bps_rt=22.5)
        for lbl in ("SAT_BASE", "SLSQP_TAX22_CAP12", "SLSQP_TAX22_HARD12"):
            ts_ser = _blend_3way(core_15, cta_15, loso_r15_map[scen][lbl], 0.50, 0.15, 0.35, rebal_freq_days=63, rebal_cost_bps_rt=22.5)
            m = _series_metrics(ts_ser)
            dsr = _block_bootstrap_sharpe_diff_ci(
                ts_ser.to_numpy(dtype=np.float64), tb.to_numpy(dtype=np.float64),
                rf_daily=kr_rf_d.reindex(ts_ser.index).fillna(0.03 / 252.0).to_numpy(dtype=np.float64),
                n_boot=2000, block_len=21, seed=42,
            ) if lbl != "SAT_BASE" else None
            tri_loso.append({"scenario": scen, "variant": lbl, "metrics_15x": m, "dsr_vs_base": dsr})
            pb = dsr["prob_diff_gt_0"] if dsr else float("nan")
            print(f"    TRI {scen:18s} {lbl:20s} | {m['cagr_pct']:5.2f}% Vol {m['ann_vol_pct']:5.2f}% SR {m['sharpe']:.2f} MDD {m['mdd_pct']:6.2f}% | p>base={pb:.3f}", flush=True)

    # After-tax comparison on FULL_89 AND DROP_TOP4_WINNERS (standalone Satellite, General 22% w/ 2.5M exemption!)
    tax_rows: List[Dict[str, Any]] = []
    for scen in ("FULL_89", "DROP_TOP4_WINNERS"):
        for lbl, real_est in (("SAT_BASE", 0.80), ("SLSQP_TAX22_CAP12", 0.35), ("SLSQP_TAX22_HARD12", 0.35)):
            ann_s = ((1.0 + loso_r15_map[scen][lbl]).groupby(loso_r15_map[scen][lbl].index.year).prod() - 1.0).tolist()
            for cap_lbl, cap in (("100M_KRW", 100_000_000.0), ("1B_KRW", 1_000_000_000.0)):
                r_eq = simulate_after_tax_portfolio({"sat": ann_s}, {"sat": 1.0}, initial_capital_krw=cap, mode="GENERAL_NAIVE", realization_ratio=0.65)
                r_tm = simulate_after_tax_portfolio({"sat": ann_s}, {"sat": 1.0}, initial_capital_krw=cap, mode="GENERAL_NAIVE", realization_ratio=real_est)
                tax_rows.append({
                    "scenario": scen, "variant": lbl, "capital": cap_lbl,
                    "equal_realization_65": r_eq, "turnover_mapped_realization_ratio": real_est, "turnover_mapped": r_tm,
                })
                if cap_lbl == "100M_KRW":
                    print(
                        f"    AFTER-TAX {scen:18s} {lbl:20s} (1억) | Eq65%: {r_eq['after_tax_cagr_pct']:5.2f}% ({r_eq['ending_krw']/1e8:5.2f}억) "
                        f"| TurnMap({real_est:.2f}): {r_tm['after_tax_cagr_pct']:5.2f}% ({r_tm['ending_krw']/1e8:5.2f}억)",
                        flush=True,
                    )

    out = {
        "experiment": "SLSQP_TAX22_LOSO_HARDCAP_AND_AFTERTAX_AUDIT",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "part1_tax_rate_and_hardcap": p1_rows,
        "part2_loso": loso_rows,
        "part3_tri_loso": tri_loso,
        "part3_after_tax": tax_rows,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
