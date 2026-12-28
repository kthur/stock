"""
scripts/run_next3_core_slsqp_cost_opt_ab.py — Item 3: 30-Year Core SLSQP Cost-Aware Optimization & Drift Bypass A/B.

Subclasses `Historical30YrBacktester` (zero mutation to frozen production file!) to compare
cost-retention & drift-bypass mechanisms across ALL 3 verified Core suites under native `1.5x`
cost stress vs `AA_STATIC` (G2 bootstrap, `n_boot=2000`, `block_len=21`, dynamic daily `rf`):
  1. `BASE_D050`      : default (`damp_rel_drift_bypass=0.50`, `suppress_bypass_in_calm=False`)
  2. `DAMP_0_80`      : heavily damps `REL_DRIFT_50_BYPASS` (0.80)
  3. `DAMP_0_90`      : nearly removes `REL_DRIFT_50_BYPASS` (0.90)
  4. `SUPPRESS_CALM`  : `suppress_bypass_in_calm=True`
  5. `FISTA_L1_1_0`   : existing `convex_l1_lambda=1.0` proximal L1 solver
  6. `SLSQP_COST_0_5X`: exact split-variable smooth SLSQP (`optimize_cost_aware_weights`, `cost_scale=0.5`)
  7. `SLSQP_COST_1_0X`: exact split-variable smooth SLSQP (`cost_scale=1.0`)
  8. `SLSQP_COST_2_0X`: exact split-variable smooth SLSQP (`cost_scale=2.0`)

Outputs: benchmarks/next3_core_slsqp_cost_opt_ab.json
"""

from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.evaluate_phase3_promotion_gates import (
    _block_bootstrap_sharpe_diff_ci,
    _build_aa_static_returns,
)
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    _build_core_backtester,
    _load_verified_core_configs,
)
from src.backtest.historical_30yr_backtester import (
    Historical30YrBacktester,
    INDEX_FUTURES_EXCHANGE_FEE_RATE,
    INDEX_FUTURES_STT_EXEMPT_MARKETS,
)
from src.risk.cost_aware_optimizer import optimize_cost_aware_weights

OUT_JSON = BENCH_DIR / "next3_core_slsqp_cost_opt_ab.json"


class CoreSLSQPCostAwareBacktester(Historical30YrBacktester):
    """Applies exact asymmetric split-variable SLSQP cost optimization in non-crisis regimes."""

    def __init__(self, *args, slsqp_cost_scale: float = 1.0, slsqp_risk_aversion: float = 4.0, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.slsqp_cost_scale = float(slsqp_cost_scale)
        self.slsqp_risk_aversion = float(slsqp_risk_aversion)
        self.slsqp_calls = 0
        self.slsqp_success = 0

    def allocate_portfolio(self, *args, **kwargs):
        w_tgt, w_exec, turnover, f_bps = super().allocate_portfolio(*args, **kwargs)
        if self.slsqp_cost_scale <= 0.0:
            return w_tgt, w_exec, turnover, f_bps
        current_weights = kwargs.get("current_weights") or (args[2] if len(args) > 2 else {})
        as_of_dt = kwargs.get("date") if "date" in kwargs else (args[0] if len(args) > 0 else None)
        port_val = kwargs.get("portfolio_value")
        if not current_weights or as_of_dt is None:
            return w_tgt, w_exec, turnover, f_bps

        if bool(kwargs.get("is_crisis", False)):
            return w_tgt, w_exec, turnover, f_bps
        reg_name = str(kwargs.get("regime", ""))
        if "CRISIS" in reg_name.upper() or "BEAR_HIGH" in reg_name.upper():
            return w_tgt, w_exec, turnover, f_bps

        active_set = set(self._active_markets())
        markets = sorted({m for m in (set(w_tgt.keys()) | set(current_weights.keys())) if m in active_set})
        if len(markets) < 2:
            return w_tgt, w_exec, turnover, f_bps

        wp = np.array([float(current_weights.get(m, 0.0)) for m in markets], dtype=np.float64)
        wt = np.array([float(w_tgt.get(m, 0.0)) for m in markets], dtype=np.float64)
        if float(np.sum(np.abs(wt - wp))) < 1e-4:
            return w_tgt, w_exec, turnover, f_bps

        cov_np, vols_np, cov_mkts = self.compute_covariance_matrix(pd.Timestamp(as_of_dt))
        cov_idx = {m: idx_c for idx_c, m in enumerate(cov_mkts)}
        n_m = len(markets)
        cov_ann = np.zeros((n_m, n_m), dtype=np.float64)
        for i, mi in enumerate(markets):
            ci = cov_idx.get(mi)
            if ci is None:
                cov_ann[i, i] = 0.15 ** 2
                continue
            for j, mj in enumerate(markets):
                cj = cov_idx.get(mj)
                if cj is not None:
                    cov_ann[i, j] = float(cov_np[ci, cj]) * 252.0
        cov_ann = 0.5 * (cov_ann + cov_ann.T)
        # Floor tiny diagonal variances for numerical conditioning
        for i in range(n_m):
            if cov_ann[i, i] < 1e-5:
                cov_ann[i, i] = float(vols_np[cov_idx[markets[i]]] ** 2) if markets[i] in cov_idx else 0.15 ** 2

        lam = max(0.5, self.slsqp_risk_aversion)
        alpha = lam * (cov_ann @ wt)

        def_fc = {"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0004, "is_krx": 0.0}
        c_mult = float(self.total_friction_multiplier) if self.total_friction_multiplier > 0.0 else 1.0
        buy_c = np.zeros(len(markets), dtype=np.float64)
        sell_c = np.zeros(len(markets), dtype=np.float64)
        for i, m in enumerate(markets):
            fc = self.MARKET_FRICTION_CONFIG.get(m, def_fc)
            stt = INDEX_FUTURES_EXCHANGE_FEE_RATE if (self.futures_exempt_index_stt and m in INDEX_FUTURES_STT_EXEMPT_MARKETS) else float(fc["sell_stt_rate"])
            fee = float(fc["brokerage_fee_rate"])
            spr = 0.5 * float(fc["base_spread_rate"]) * (0.65 if (self.execution_vehicle_mode == "futures_repo" and fc.get("is_krx", 0.0) == 0.0) else 1.0)
            buy_c[i] = c_mult * (fee + spr)
            sell_c[i] = c_mult * (fee + spr + stt)

        lb = np.minimum(0.0, np.minimum(wp, wt))
        ub = np.maximum(0.0, np.maximum(wp, wt))
        net_tgt = float(np.sum(wt))
        net_lo = min(net_tgt, float(np.sum(wp))) - 0.05
        net_hi = max(net_tgt, float(np.sum(wp))) + 0.05
        gross_cap = min(max(float(self.max_gross_leverage), float(np.sum(np.abs(wt)))), 1.85) if self.max_gross_leverage > 1.01 else 1.00

        # Annualize one-off rebalance cost appropriately (~12 rebalances/yr on 24d horizon)
        eff_cost_scale = self.slsqp_cost_scale * (252.0 / max(10.0, float(self.rebalance_freq_days)))
        self.slsqp_calls += 1
        sol = optimize_cost_aware_weights(
            alpha=alpha, cov=cov_ann, prev_weights=wp,
            buy_cost_dec=buy_c, sell_cost_dec=sell_c,
            risk_aversion=lam, cost_scale=eff_cost_scale,
            lower_bounds=lb, upper_bounds=ub,
            target_sum_bounds=(net_lo, net_hi),
            cost_multiplier=1.0, max_iter=120,
        )
        if not bool(sol.get("success", False)):
            return w_tgt, w_exec, turnover, f_bps
        self.slsqp_success += 1
        w_sol = np.asarray(sol["weights"], dtype=np.float64)
        # Drop tiny micro-trades (< 30 bps) inside calm regimes
        w_sol = np.where((np.abs(w_sol - wp) < 0.003) & (np.abs(wt) > 1e-6), wp, w_sol)
        gross_sol = float(np.sum(np.abs(w_sol)))
        if gross_sol > gross_cap and gross_sol > 1e-8:
            w_sol = w_sol * (gross_cap / gross_sol)

        w_new = {m: 0.0 for m in set(w_exec.keys()) | set(markets)}
        for i, m in enumerate(markets):
            w_new[m] = round(float(w_sol[i]), 4)
        # Ensure strict leverage cap after rounding
        tot_g = sum(abs(v) for v in w_new.values())
        if tot_g > gross_cap and tot_g > 1e-6:
            sc = gross_cap / tot_g
            w_new = {m: math.trunc(v * sc * 10_000.0) / 10_000.0 for m, v in w_new.items()}

        new_turn = 0.5 * sum(abs(w_new.get(m, 0.0) - float(current_weights.get(m, 0.0))) for m in w_new)
        vols_dict = {m: float(math.sqrt(max(1e-6, cov_ann[i, i]))) for i, m in enumerate(markets)}
        _, new_fbps = self.calculate_execution_frictions(
            current_weights=current_weights, executed_weights=w_new,
            portfolio_value=port_val if port_val else self.initial_capital,
            vols=vols_dict,
        )
        return w_tgt, w_new, new_turn, new_fbps


def _run_suite_variant(cfg: Dict[str, Any], variant: str) -> Dict[str, Any]:
    extra: Dict[str, Any] = {"total_friction_multiplier": 1.5}
    use_slsqp = False
    slsqp_scale = 0.0
    if variant == "BASE_D050":
        extra["damp_rel_drift_bypass"] = 0.50
    elif variant == "DAMP_0_80":
        extra["damp_rel_drift_bypass"] = 0.80
    elif variant == "DAMP_0_90":
        extra["damp_rel_drift_bypass"] = 0.90
    elif variant == "SUPPRESS_CALM":
        extra["suppress_bypass_in_calm"] = True
    elif variant == "FISTA_L1_1_0":
        extra["convex_l1_lambda"] = 1.0
    elif variant.startswith("SLSQP_COST_"):
        use_slsqp = True
        slsqp_scale = float(variant.replace("SLSQP_COST_", "").replace("X", "").replace("_", "."))
    else:
        raise ValueError(f"Unknown variant: {variant}")

    if "KRW_TR_DYNLEV" in cfg.get("_name", ""):
        extra["dynamic_financing_leverage"] = True
        extra["financing_hurdle_spread_bps"] = 200.0

    if use_slsqp:
        import inspect
        from src.backtest.historical_30yr_backtester import Historical30YrBacktester as _H30
        from src.backtest.multi_asset_engine import MultiAssetPortfolioEngine as _MA
        merged = {k: v for k, v in cfg.items() if not k.startswith("_")}
        merged.update(extra)
        sig_bt = set(inspect.signature(_H30.__init__).parameters) - {"self"}
        sig_ma = set(inspect.signature(_MA.__init__).parameters) - {"self"}
        bt_kw = {k: v for k, v in merged.items() if k in sig_bt}
        ma_kw = {k: v for k, v in merged.items() if k not in sig_bt and k in sig_ma}
        bt = CoreSLSQPCostAwareBacktester(**bt_kw, slsqp_cost_scale=slsqp_scale, slsqp_risk_aversion=4.0)
        if ma_kw and getattr(bt, "multi_asset_engine", None) is not None:
            for mk, mv in ma_kw.items():
                setattr(bt.multi_asset_engine, mk, mv)
        bt.load_data()
    else:
        bt = _build_core_backtester(cfg, **extra)

    res = bt.run_simulation()
    ret = pd.Series(res.daily_returns).sort_index()
    ret.index = pd.to_datetime(ret.index)
    m = res.metrics or {}
    aa, aa_fric_bps = _build_aa_static_returns(bt, cost_mult=1.5)
    idx = ret.index.intersection(aa.index)
    r_arr = ret.loc[idx].to_numpy(dtype=np.float64)
    a_arr = aa.loc[idx].to_numpy(dtype=np.float64)
    # Match exact dynamic daily rf basis (`krw_cd91` for KRW suites, `us3m` for USD suites)
    ext = getattr(bt, "_ext_macro_arrays", {}) or {}
    bt_dates = getattr(bt, "_np_dates", None)
    rf_arr = np.full(len(idx), 0.025 / 252.0, dtype=np.float64)
    if bt_dates is not None and len(bt_dates) > 0:
        rf_key = "krw_cd91" if str(bt.base_currency).upper() == "KRW" else "us3m"
        if rf_key in ext:
            s_rf = pd.Series(ext[rf_key], index=pd.to_datetime(bt_dates)).ffill().shift(1) / 100.0 / 252.0
            rf_arr = s_rf.reindex(idx).ffill().fillna(0.025 / 252.0).clip(0.0, 0.30 / 252.0).to_numpy(dtype=np.float64)

    m2007 = idx >= pd.Timestamp("2007-01-01")
    dsr_full = _block_bootstrap_sharpe_diff_ci(r_arr, a_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42)
    dsr_2007 = _block_bootstrap_sharpe_diff_ci(r_arr[m2007], a_arr[m2007], rf_daily=rf_arr[m2007], n_boot=2000, block_len=21, seed=42)

    ny = len(ret) / 252.0
    ny07 = int(m2007.sum()) / 252.0
    cagr07 = (float(np.prod(1.0 + r_arr[m2007])) ** (1.0 / ny07) - 1.0) * 100.0
    fric_bps = float(m.get("total_friction_bps") or res.friction_bps_series.sum())
    fin_bps = float(m.get("total_financing_bps", 0.0))
    ann_turn = float(m.get("annualized_turnover") or (res.turnover_series.sum() / max(0.01, ny)))
    out: Dict[str, Any] = {
        "cagr_15x_pct": round(float(res.cagr_pct), 2),
        "since_2007_cagr_15x_pct": round(cagr07, 2),
        "ann_vol_pct": round(float(res.annualized_volatility_pct), 2),
        "sharpe_15x": round(float(res.sharpe_ratio), 2),
        "mdd_pct": round(float(res.max_drawdown_pct), 2),
        "annualized_turnover": round(ann_turn, 2),
        "rebalance_events": len(res.rebalance_records),
        "friction_15x_bps": round(fric_bps, 1),
        "aa_static_15x_friction_bps": round(float(aa_fric_bps), 1),
        "financing_bps": round(fin_bps, 1),
        "total_drag_bps": round(fric_bps + fin_bps, 1),
        "years": round(ny, 2),
        "vs_aa_static_full": dsr_full,
        "vs_aa_static_2007": dsr_2007,
        "_ret": ret,
        "_rf": pd.Series(rf_arr, index=idx),
    }
    if use_slsqp:
        out["slsqp_calls"] = bt.slsqp_calls
        out["slsqp_success_pct"] = round(100.0 * bt.slsqp_success / max(1, bt.slsqp_calls), 1)
    return out


def main() -> int:
    t0 = time.monotonic()
    print("\n=== ITEM 3: 30-YEAR CORE SLSQP COST-AWARE & DRIFT BYPASS A/B (1.5x COST) ===", flush=True)
    cfgs = _load_verified_core_configs()
    variants = (
        "BASE_D050",
        "DAMP_0_80",
        "DAMP_0_90",
        "SUPPRESS_CALM",
        "FISTA_L1_1_0",
        "SLSQP_COST_0_5X",
        "SLSQP_COST_1_0X",
        "SLSQP_COST_2_0X",
    )
    all_suites: Dict[str, Any] = {}
    for suite_name in ("USD_1X", "KRW_1_45X", "KRW_TR_DYNLEV"):
        print(f"\n  [SUITE: {suite_name}]", flush=True)
        cfg = dict(cfgs[suite_name])
        cfg["_name"] = suite_name
        suite_res: Dict[str, Any] = {}
        ref_ret: pd.Series | None = None
        ref_rf: pd.Series | None = None
        for v in variants:
            try:
                r = _run_suite_variant(cfg, v)
            except Exception as exc:
                print(f"    [ERR {v}] {type(exc).__name__}: {exc}", flush=True)
                suite_res[v] = {"error": f"{type(exc).__name__}: {exc}"}
                continue
            cur_ret = r.pop("_ret")
            cur_rf = r.pop("_rf")
            if v == "BASE_D050":
                ref_ret, ref_rf = cur_ret, cur_rf
                r["vs_base_full"] = {}
            elif ref_ret is not None and ref_rf is not None:
                idx = cur_ret.index.intersection(ref_ret.index)
                r["vs_base_full"] = _block_bootstrap_sharpe_diff_ci(
                    cur_ret.loc[idx].to_numpy(dtype=np.float64),
                    ref_ret.loc[idx].to_numpy(dtype=np.float64),
                    rf_daily=ref_rf.reindex(idx).fillna(0.025 / 252.0).to_numpy(dtype=np.float64),
                    n_boot=2000, block_len=21, seed=42,
                )
            suite_res[v] = r
            slsqp_note = f" | calls={r['slsqp_calls']} ok={r['slsqp_success_pct']:.0f}%" if "slsqp_success_pct" in r else ""
            print(
                f"    {v:16s} | 1.5x {r['cagr_15x_pct']:5.2f}% (07:{r['since_2007_cagr_15x_pct']:5.2f}%) "
                f"| SR {r['sharpe_15x']:.2f} MDD {r['mdd_pct']:6.2f}% | Turn {r['annualized_turnover']:4.2f}x "
                f"| Fric {r['friction_15x_bps']:6.1f} Fin {r['financing_bps']:5.1f} "
                f"| G2 p={r['vs_aa_static_full']['prob_diff_gt_0']:.3f}(07:{r['vs_aa_static_2007']['prob_diff_gt_0']:.3f}) "
                f"| p>base={r['vs_base_full'].get('prob_diff_gt_0', float('nan')):.3f}{slsqp_note}",
                flush=True,
            )
        all_suites[suite_name] = suite_res

    out = {
        "experiment": "NEXT3_CORE_SLSQP_COST_OPT_AND_DRIFT_BYPASS_AB",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "suites": all_suites,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
