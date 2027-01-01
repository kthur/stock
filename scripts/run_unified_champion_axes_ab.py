"""
scripts/run_unified_champion_axes_ab.py — Milestone 1 Unexplored Axes A/B Screening (`SHADOW_ONLY`).

Screens Axes 1, 2a, 2b, 3a, 3b, and 4 on the exact same real-cache evaluation grid as
`scripts/run_unified_champion_return_ab.py`:
  - `5,197` common trading days (`2006-01-03 ~ 2026-08-31`)
  - `1.5x` native cost stress
  - `cash_etf` Core (`BASE_D050` & `SLSQP_COST_1_0X`)
  - Dynamic KRW RF (`krw_rf_all`), quarterly static rebalance (`rebal_days=63`, `15.0 bps * 1.5`)
  - Moving-block bootstrap DSR (`n_boot=2000`, `block_len=21`, `seed=42`)
  - 20Y after-tax compounding (`100m`, `300m`, `1b` KRW, `realization_ratio=0.35`)

Does NOT mutate `src/`, `tests/`, or `benchmarks/unified_champion_return_ab.json`.
Outputs: `benchmarks/unified_champion_axes_ab.json`
"""

from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.evaluate_phase3_promotion_gates import _block_bootstrap_sharpe_diff_ci
from scripts.run_followup_us_krx_resid_slsqp_ab import (
    TSMOM_FILES,
    _simulate_tsmom_returns_from_weights,
)
from scripts.run_longterm_return_opt_ab import (
    MARKETS_5,
    OOS_START,
    VOL_CAPS_35,
    _build_score_map,
    _run_sat_with_telemetry,
)
from scripts.run_next3_core_slsqp_cost_opt_ab import _run_suite_variant
from scripts.run_nextgen_exp6_combo_ablation import (
    ControlledComboBacktester,
    _precompute_krx_alpha_caches,
)
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    SAT_END,
    SAT_START_FULL,
    _load_shared_stock_panel,
    _load_verified_core_configs,
)
from scripts.run_slsqp_tax22_loso_and_aftertax import AuditedSLSQPBacktester
from scripts.run_unified_champion_return_ab import (
    CREDIT_FILES,
    KRW_CD91_PATH,
    MACRO_EXT_PATH,
    OOS_EXP1_PATH,
    SECTOR_FILES,
    _apply_honest_cd91_cash_sweep,
    _blend_static_rebal,
    _load_close_panel,
    _make_followup_backtester_cls,
    _metrics,
)
from src.risk.asset_location_tax_optimizer import (
    IRP_ANNUAL_CONTRIB_CAP_KRW,
    IRP_EXIT_TAX_RATE,
    IRP_MAX_RISKY_SHARE,
    ISA_ANNUAL_CONTRIB_CAP_KRW,
    ISA_EXCESS_TAX_RATE,
    ISA_LIFETIME_CONTRIB_CAP_KRW,
    ISA_TAX_FREE_KRW,
    OVERSEAS_EXEMPTION_KRW,
    OVERSEAS_TAX_RATE,
    simulate_after_tax_portfolio,
)
from src.risk.barbell_drift_trim import smooth_score_panel_ema
from src.risk.cost_aware_optimizer import optimize_cost_aware_weights
from src.risk.tsmom_cta_sleeve import (
    DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
    DEFAULT_TSMOM_LOOKBACK_WEIGHTS,
    compute_conditional_ls_tsmom_weights,
    compute_tsmom_sleeve_weights,
)

OUT_JSON = BENCH_DIR / "unified_champion_axes_ab.json"

# Exact 64b9bc40 champion floors (SPEC.md §1 & §4)
CHAMP_64B9_CAGR = 17.48
CHAMP_64B9_VOL = 12.54
CHAMP_64B9_SHARPE = 1.15
CHAMP_64B9_MDD = -14.31
CHAMP_64B9_CALMAR = 1.22
CHAMP_64B9_AFTERTAX_ENDING = {
    "100m": 1_911_996_907,
    "300m": 5_300_159_885,
    "1b": 16_144_605_224,
}


def _gate3_vol_cap(w_sat: float) -> float:
    return max(0.05, math.floor((0.05 / max(float(w_sat), 0.01)) * 10_000.0) / 10_000.0)


def _make_axes_backtester_cls(base_cls: type) -> type:
    """Extend UnifiedM2FollowupSLSQPBacktester to support tunable `vol_scaled_ref` (Axis 3b)."""
    m2_cls = _make_followup_backtester_cls(base_cls)

    class AxesScreeningSLSQPBacktester(m2_cls):  # type: ignore[valid-type, misc]
        def __init__(self, *args, vol_scaled_ref: float = 0.28, **kwargs) -> None:
            if (
                isinstance(vol_scaled_ref, bool)
                or not math.isfinite(float(vol_scaled_ref))
                or not (0.10 <= float(vol_scaled_ref) <= 1.0)
            ):
                raise ValueError(f"vol_scaled_ref must be finite in [0.10, 1.0], got {vol_scaled_ref!r}")
            super().__init__(*args, **kwargs)
            self.vol_scaled_ref = float(vol_scaled_ref)

        def allocate_portfolio(self, *args, **kwargs):
            if abs(self.vol_scaled_ref - 0.28) < 1e-12 or self.cap_mode != "vol_scaled_hard10":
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

            ub = np.clip(0.10 * (self.vol_scaled_ref / np.maximum(vols, 0.10)) ** 0.50, 0.05, self.vol_scaled_max_cap)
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

    return AxesScreeningSLSQPBacktester


def simulate_after_tax_portfolio_axes(
    sleeve_annual_returns: Mapping[str, List[float]],
    target_weights: Mapping[str, float],
    *,
    initial_capital_krw: float = 100_000_000.0,
    realization_ratio: float = 0.35,
    annual_rebalance_weights: bool = True,
    rebal_cost_bps_rt: float = 15.0,
    gain_harvest_bps_rt: float = 16.0,
    tlh_cost_bps_rt: float = 24.0,
    isa_initial_share: float = 0.40,
    irp_initial_share: float = 0.20,
    enforce_contrib_caps: bool = True,
    asset_location_rule: str = "F_LOC_SAT_CORE_TSMOM_IRP7030",
    irp_risky_sleeves: Tuple[str, ...] = ("sat",),
    shelter_priority_order: Tuple[str, ...] = ("sat", "core", "tsmom"),
    irp_max_risky_share: float = IRP_MAX_RISKY_SHARE,
    mig_lot_selection: str = "min_gain_first",
    fair_rebalance_cgt: Optional[bool] = None,
) -> Dict[str, Any]:
    """Standalone M1 simulator mirroring `src/risk/asset_location_tax_optimizer.py` lines 514-797.

    Supports both:
      - `F_LOC_SAT_FIRST_IRP7030` + `mig_lot_selection="pro_rata"` (exact parity with `src/`)
      - `F_LOC_SAT_CORE_TSMOM_IRP7030` with:
          * Separate `irp_risky_sleeves=("sat",)` vs `shelter_priority_order=("sat", "core", "tsmom")`
            so `defensive_keys` is `("core", "tsmom")` (no 30% IRP cash dump!).
          * Sequential priority fill (`sat -> core -> tsmom`) in ISA (and IRP safe quota).
          * `mig_lot_selection` in `("pro_rata", "min_gain_first")` preserving
            `gen_basis == sum(gen_s_basis.values())` across every migration/rebalance step.
          * Explicit `fair_rebalance_cgt` flag (defaulting to `not (loc_rule == "F_LOC_SAT_FIRST_IRP7030" and mig_mode == "pro_rata")`)
            so rebalance CGT accounting can be compared apples-to-apples across location rules.
    """
    loc_rule = str(asset_location_rule).strip().upper()
    if loc_rule not in ("F_LOC_SAT_FIRST_IRP7030", "F_LOC_SAT_CORE_TSMOM_IRP7030"):
        raise ValueError(f"Unsupported asset_location_rule: {asset_location_rule!r}")
    mig_mode = str(mig_lot_selection).strip().lower()
    if mig_mode not in ("pro_rata", "min_gain_first"):
        raise ValueError(f"Unsupported mig_lot_selection: {mig_lot_selection!r}")
    use_fair_reb_cgt = (
        bool(fair_rebalance_cgt)
        if fair_rebalance_cgt is not None
        else not (loc_rule == "F_LOC_SAT_FIRST_IRP7030" and mig_mode == "pro_rata")
    )

    risky_lim = float(irp_max_risky_share)
    keys = [k for k, w in target_weights.items() if w > 0.0 and k in sleeve_annual_returns]
    if len(keys) < 2:
        raise ValueError("Need >= 2 sleeves for multi-sleeve location simulator.")
    n_years = min(len(sleeve_annual_returns[k]) for k in keys)
    w_sum = sum(float(target_weights[k]) for k in keys)
    norm_w = {k: float(target_weights[k]) / w_sum for k in keys}

    tax_paid = 0.0
    fric_paid = 0.0
    gh_used_krw = 0.0
    tlh_used_krw = 0.0
    fair_reb_realized_total = 0.0
    max_basis_mismatch_krw = 0.0

    def _scale_sleeve_map(s_map: Dict[str, float], ratio: float) -> None:
        r_safe = max(0.0, float(ratio))
        for k in s_map:
            s_map[k] *= r_safe

    def _harvest_same_year_tlh_from_sleeves(
        s_val: Dict[str, float],
        s_basis: Dict[str, float],
        realized_gain: float,
    ) -> Tuple[float, float]:
        need = float(realized_gain) - OVERSEAS_EXEMPTION_KRW
        if need <= 1.0:
            return 0.0, 0.0
        cost_rate = float(tlh_cost_bps_rt) / 10_000.0
        losers = [
            (k, s_basis[k] - s_val[k])
            for k in s_val
            if s_val[k] > 0.0 and (s_basis[k] - s_val[k]) > 1.0
        ]
        if not losers:
            return 0.0, 0.0
        losers.sort(key=lambda item: item[1] / max(1.0, s_val[item[0]]), reverse=True)
        tot_offset = 0.0
        tot_cost = 0.0
        rem_need = need
        for k, loss_k in losers:
            if rem_need <= 1.0:
                break
            take_loss = min(rem_need, loss_k)
            notional_k = s_val[k] * (take_loss / max(1e-12, loss_k))
            cost_k = notional_k * cost_rate
            if take_loss * OVERSEAS_TAX_RATE <= cost_k:
                continue
            s_val[k] = max(0.0, s_val[k] - cost_k)
            s_basis[k] = max(0.0, s_basis[k] - take_loss)
            tot_offset += take_loss
            tot_cost += cost_k
            rem_need -= take_loss
        return tot_offset, tot_cost

    def _step_up_sleeve_bases(s_val: Dict[str, float], s_basis: Dict[str, float], delta: float) -> None:
        d = float(delta)
        if d <= 0.0:
            return
        pos_unr = {k: max(0.0, s_val[k] - s_basis[k]) for k in s_val}
        tot_pos = sum(pos_unr.values())
        if tot_pos > 0.0:
            for k, u in pos_unr.items():
                if u > 0.0:
                    s_basis[k] += d * (u / tot_pos)
        else:
            tot_v = sum(max(0.0, v) for v in s_val.values())
            if tot_v > 0.0:
                for k, v in s_val.items():
                    if v > 0.0:
                        s_basis[k] += d * (v / tot_v)

    cap = float(initial_capital_krw)
    if enforce_contrib_caps:
        irp_val = min(cap * float(irp_initial_share), IRP_ANNUAL_CONTRIB_CAP_KRW)
        isa_val = min(cap * float(isa_initial_share), ISA_ANNUAL_CONTRIB_CAP_KRW)
    else:
        irp_val = cap * float(irp_initial_share)
        isa_val = cap * float(isa_initial_share)
    isa_cum_contrib = isa_val
    irp_cum_years = 1
    gen_val = max(0.0, cap - irp_val - isa_val)
    gen_basis = gen_val
    isa_basis = isa_val

    r_set = {str(s).strip().lower() for s in irp_risky_sleeves}
    priority_keys = [k for k in keys if k.lower() in r_set]
    defensive_keys = [k for k in keys if k not in priority_keys]

    ord_raw = [str(s).strip().lower() for s in shelter_priority_order]
    ordered_keys = [k for ok in ord_raw for k in keys if k.lower() == ok]
    for k in keys:
        if k not in ordered_keys:
            ordered_keys.append(k)
    ordered_def_keys = [k for k in ordered_keys if k in defensive_keys]

    def _loc_targets(
        irp_t: float, isa_t: float, gen_t: float
    ) -> Tuple[Dict[str, float], Dict[str, float], Dict[str, float], float]:
        tot_t = max(0.0, irp_t) + max(0.0, isa_t) + max(0.0, gen_t)
        if tot_t <= 0.0:
            z = {k: 0.0 for k in keys}
            return dict(z), dict(z), dict(z), 0.0
        desired_tot = {k: tot_t * norm_w[k] for k in keys}

        if loc_rule == "F_LOC_SAT_FIRST_IRP7030":
            irp_alloc = {k: 0.0 for k in keys}
            des_pri_sum = sum(desired_tot[k] for k in priority_keys)
            irp_pri_take = min(des_pri_sum, max(0.0, irp_t) * risky_lim)
            if des_pri_sum > 0.0 and irp_pri_take > 0.0:
                for k in priority_keys:
                    irp_alloc[k] = irp_pri_take * (desired_tot[k] / des_pri_sum)
            irp_safe_rem = max(0.0, max(0.0, irp_t) - sum(irp_alloc[k] for k in priority_keys))
            des_def_sum = sum(desired_tot[k] for k in defensive_keys)
            irp_cash_rem = 0.0
            if irp_safe_rem > 0.0:
                if des_def_sum > 0.0:
                    for k in defensive_keys:
                        irp_alloc[k] = irp_safe_rem * (desired_tot[k] / des_def_sum)
                else:
                    irp_cash_rem = irp_safe_rem

            isa_alloc = {k: 0.0 for k in keys}
            rem_pri = {k: max(0.0, desired_tot[k] - irp_alloc[k]) for k in priority_keys}
            rem_pri_sum = sum(rem_pri.values())
            isa_pri_take = min(max(0.0, isa_t), rem_pri_sum)
            if rem_pri_sum > 0.0 and isa_pri_take > 0.0:
                for k in priority_keys:
                    isa_alloc[k] = isa_pri_take * (rem_pri[k] / rem_pri_sum)
            isa_rem = max(0.0, max(0.0, isa_t) - sum(isa_alloc[k] for k in priority_keys))
            if isa_rem > 0.0:
                rem_def = {k: max(0.0, desired_tot[k] - irp_alloc[k]) for k in defensive_keys}
                rem_def_sum = sum(rem_def.values())
                if rem_def_sum > 1e-12:
                    for k in defensive_keys:
                        isa_alloc[k] = isa_rem * (rem_def[k] / rem_def_sum)
                else:
                    w_def_sum = sum(norm_w[k] for k in defensive_keys)
                    if w_def_sum > 0.0:
                        for k in defensive_keys:
                            isa_alloc[k] = isa_rem * (norm_w[k] / w_def_sum)
                    else:
                        for k in keys:
                            isa_alloc[k] += isa_rem * norm_w[k]
        else:
            # F_LOC_SAT_CORE_TSMOM_IRP7030:
            # 1. Separate irp_risky_sleeves=("sat",) from shelter_priority_order=("sat","core","tsmom")
            # 2. Sequential priority fill in IRP safe quota (`core` -> `tsmom`) and ISA (`sat` -> `core` -> `tsmom`)
            irp_alloc = {k: 0.0 for k in keys}
            des_pri_sum = sum(desired_tot[k] for k in priority_keys)
            irp_pri_take = min(des_pri_sum, max(0.0, irp_t) * risky_lim)
            if des_pri_sum > 0.0 and irp_pri_take > 0.0:
                for k in priority_keys:
                    irp_alloc[k] = irp_pri_take * (desired_tot[k] / des_pri_sum)
            irp_safe_rem = max(0.0, max(0.0, irp_t) - sum(irp_alloc[k] for k in priority_keys))
            irp_cash_rem = 0.0
            if irp_safe_rem > 0.0:
                if ordered_def_keys:
                    rem_safe = irp_safe_rem
                    for k in ordered_def_keys:
                        if rem_safe <= 0.0:
                            break
                        take = min(rem_safe, desired_tot[k])
                        irp_alloc[k] += take
                        rem_safe -= take
                    if rem_safe > 1e-12:
                        w_def_sum = sum(norm_w[k] for k in ordered_def_keys)
                        for k in ordered_def_keys:
                            irp_alloc[k] += rem_safe * (norm_w[k] / max(1e-12, w_def_sum))
                else:
                    irp_cash_rem = irp_safe_rem

            isa_alloc = {k: 0.0 for k in keys}
            isa_rem = max(0.0, isa_t)
            for k in ordered_keys:
                if isa_rem <= 0.0:
                    break
                unsat_k = max(0.0, desired_tot[k] - irp_alloc[k])
                take = min(isa_rem, unsat_k)
                isa_alloc[k] += take
                isa_rem -= take
            if isa_rem > 1e-12:
                if ordered_def_keys:
                    w_def_sum = sum(norm_w[k] for k in ordered_def_keys)
                    for k in ordered_def_keys:
                        isa_alloc[k] += isa_rem * (norm_w[k] / max(1e-12, w_def_sum))
                else:
                    for k in keys:
                        isa_alloc[k] += isa_rem * norm_w[k]

        gen_alloc = {k: 0.0 for k in keys}
        if gen_t > 0.0:
            rem_gen = {k: max(0.0, desired_tot[k] - irp_alloc[k] - isa_alloc[k]) for k in keys}
            rem_gen_sum = sum(rem_gen.values())
            if rem_gen_sum > 1e-12:
                for k in keys:
                    gen_alloc[k] = gen_t * (rem_gen[k] / rem_gen_sum)
            else:
                for k in keys:
                    gen_alloc[k] = gen_t * norm_w[k]

        return irp_alloc, isa_alloc, gen_alloc, irp_cash_rem

    def _migrate_from_gen(
        amount: float,
        s_val: Dict[str, float],
        s_basis: Dict[str, float],
    ) -> float:
        """Sell `amount` from GENERAL_OVERSEAS and return signed realized gain/loss.

        Preserves `sum(s_val) == gen_val_after` and `sum(s_basis) == gen_basis_after` identically.
        """
        nonlocal gen_val, gen_basis
        take_tot = min(max(0.0, float(amount)), gen_val)
        if take_tot <= 0.0:
            return 0.0
        if mig_mode == "pro_rata":
            g_pre = gen_val
            b_pre = gen_basis
            gr = max(0.0, (g_pre - b_pre) / max(1.0, g_pre))
            real_mig = take_tot * gr
            gen_val = max(0.0, g_pre - take_tot)
            gen_basis = max(0.0, b_pre - take_tot * (1.0 - gr))
            if g_pre > 0.0:
                _scale_sleeve_map(s_val, gen_val / g_pre)
            if b_pre > 0.0:
                _scale_sleeve_map(s_basis, gen_basis / b_pre)
            else:
                _scale_sleeve_map(s_basis, 0.0)
            return real_mig

        # Specific-ID sleeve-level `min_gain_first`: sell lowest gain-ratio sleeves first
        rem = take_tot
        realized_net = 0.0
        sleeves_sorted = sorted(
            [k for k in keys if s_val[k] > 1e-12],
            key=lambda k: ((s_val[k] - s_basis[k]) / max(1e-12, s_val[k]), k),
        )
        for k in sleeves_sorted:
            if rem <= 1e-12:
                break
            avail = s_val[k]
            sell_k = min(rem, avail)
            frac = sell_k / max(1e-12, avail)
            basis_removed = s_basis[k] * frac
            realized_net += sell_k - basis_removed
            s_val[k] = max(0.0, avail - sell_k)
            s_basis[k] = max(0.0, s_basis[k] - basis_removed)
            rem -= sell_k
        gen_val = sum(s_val.values())
        gen_basis = sum(s_basis.values())
        return realized_net

    def _rebalance_gen_to_target(
        s_val: Dict[str, float],
        s_basis: Dict[str, float],
        tgt_val: Dict[str, float],
    ) -> float:
        """Rebalance GENERAL_OVERSEAS sleeves to `tgt_val`.

        When `use_fair_reb_cgt` is False, mirrors `src/` pro-rata basis transfer.
        When `use_fair_reb_cgt` is True, charges fair overseas CGT realization on net
        forced sleeve sales (`s_val[k] > tgt_val[k]`) using `(s_val[k] - s_basis[k]) / s_val[k]`
        and steps up basis of newly bought sleeves to their purchase cost (`d`).
        """
        nonlocal gen_basis
        if not use_fair_reb_cgt:
            released_basis = 0.0
            sold_cash = 0.0
            for k in keys:
                tgt = tgt_val[k]
                if s_val[k] > tgt:
                    frac = (s_val[k] - tgt) / max(1e-12, s_val[k])
                    released_basis += s_basis[k] * frac
                    s_basis[k] -= s_basis[k] * frac
                    sold_cash += s_val[k] - tgt
                    s_val[k] = tgt
            if sold_cash > 0.0:
                deficits = {k: max(0.0, tgt_val[k] - s_val[k]) for k in keys}
                tot_def = sum(deficits.values())
                if tot_def > 0.0:
                    for k, d in deficits.items():
                        if d > 0.0:
                            s_val[k] = tgt_val[k]
                            s_basis[k] += released_basis * (d / tot_def)
            for k in keys:
                s_val[k] = tgt_val[k]
            return 0.0

        # Fair CGT accounting: forced sales realize sleeve-level gain/loss, purchases take market basis
        realized_reb = 0.0
        sold_cash = 0.0
        for k in keys:
            tgt = tgt_val[k]
            if s_val[k] > tgt:
                sold_amt = s_val[k] - tgt
                gain_ratio_k = (s_val[k] - s_basis[k]) / max(1e-12, s_val[k])
                basis_removed = sold_amt * (1.0 - gain_ratio_k)
                realized_reb += sold_amt * gain_ratio_k
                s_basis[k] = max(0.0, s_basis[k] - basis_removed)
                s_val[k] = tgt
                sold_cash += sold_amt
        if sold_cash > 0.0:
            deficits = {k: max(0.0, tgt_val[k] - s_val[k]) for k in keys}
            tot_def = sum(deficits.values())
            if tot_def > 0.0:
                scale_buy = sold_cash / tot_def
                for k, d in deficits.items():
                    if d > 0.0:
                        bought = d * scale_buy
                        s_val[k] = tgt_val[k]
                        s_basis[k] += bought
        for k in keys:
            s_val[k] = tgt_val[k]
        gen_basis = sum(s_basis.values())
        return realized_reb

    irp_s_val, isa_s_val, gen_s_val, irp_cash = _loc_targets(irp_val, isa_val, gen_val)
    gen_s_basis = dict(gen_s_val)

    for t in range(n_years):
        mig_irp = 0.0
        mig_isa = 0.0
        irp_val_pre_mig = irp_val
        isa_val_pre_mig = isa_val
        extra_realized_mig = 0.0
        extra_realized_reb = 0.0

        if enforce_contrib_caps and t > 0 and gen_val > 0.0:
            if irp_cum_years < 10:
                mig_irp = min(gen_val, IRP_ANNUAL_CONTRIB_CAP_KRW)
                extra_realized_mig += _migrate_from_gen(mig_irp, gen_s_val, gen_s_basis)
                irp_val += mig_irp
                irp_cum_years += 1
            isa_room = max(0.0, min(ISA_ANNUAL_CONTRIB_CAP_KRW, ISA_LIFETIME_CONTRIB_CAP_KRW - isa_cum_contrib))
            if isa_room > 0.0 and gen_val > 0.0:
                mig_isa = min(gen_val, isa_room)
                extra_realized_mig += _migrate_from_gen(mig_isa, gen_s_val, gen_s_basis)
                isa_val += mig_isa
                isa_basis += mig_isa
                isa_cum_contrib += mig_isa

        max_basis_mismatch_krw = max(max_basis_mismatch_krw, abs(gen_basis - sum(gen_s_basis.values())))

        if t > 0:
            irp_tgt, isa_tgt, gen_tgt, irp_cash_tgt = _loc_targets(irp_val, isa_val, gen_val)

            if annual_rebalance_weights or mig_irp > 0.0:
                if irp_val_pre_mig > 0.0 and irp_val > 0.0:
                    w_pre = {k: irp_s_val[k] / irp_val_pre_mig for k in keys}
                    w_post = {k: irp_tgt[k] / irp_val for k in keys}
                    w_c_pre = irp_cash / irp_val_pre_mig
                    w_c_post = irp_cash_tgt / irp_val
                    turn_irp = 0.5 * (sum(abs(w_pre[k] - w_post[k]) for k in keys) + abs(w_c_pre - w_c_post))
                    reb_irp = turn_irp * 2.0 * (float(rebal_cost_bps_rt) / 10_000.0)
                    rc_irp = irp_val * reb_irp
                    irp_val = max(0.0, irp_val - rc_irp)
                    fric_paid += rc_irp
                    irp_s_val = {k: irp_tgt[k] * (1.0 - reb_irp) for k in keys}
                    irp_cash = irp_cash_tgt * (1.0 - reb_irp)
                else:
                    irp_s_val = dict(irp_tgt)
                    irp_cash = irp_cash_tgt
            elif irp_val > 0.0:
                irp_risky_val = sum(irp_s_val[k] for k in priority_keys)
                if irp_risky_val > irp_val * risky_lim + 1e-9:
                    w_pre = {k: irp_s_val[k] / irp_val for k in keys}
                    w_c_pre = irp_cash / irp_val
                    target_risky = irp_val * risky_lim
                    excess_risky = irp_risky_val - target_risky
                    irp_capped = dict(irp_s_val)
                    scale_r = target_risky / max(1e-12, irp_risky_val)
                    for k in priority_keys:
                        irp_capped[k] = irp_s_val[k] * scale_r
                    irp_cash_cap = irp_cash
                    def_cur_sum = sum(irp_s_val[k] for k in defensive_keys)
                    if def_cur_sum > 0.0:
                        for k in defensive_keys:
                            irp_capped[k] += excess_risky * (irp_s_val[k] / def_cur_sum)
                    elif defensive_keys:
                        w_def_sum = sum(norm_w[k] for k in defensive_keys)
                        for k in defensive_keys:
                            irp_capped[k] += excess_risky * (norm_w[k] / max(1e-12, w_def_sum))
                    else:
                        irp_cash_cap += excess_risky
                    w_post = {k: irp_capped[k] / irp_val for k in keys}
                    w_c_post = irp_cash_cap / irp_val
                    turn_irp = 0.5 * (sum(abs(w_pre[k] - w_post[k]) for k in keys) + abs(w_c_pre - w_c_post))
                    reb_irp = turn_irp * 2.0 * (float(rebal_cost_bps_rt) / 10_000.0)
                    rc_irp = irp_val * reb_irp
                    irp_val = max(0.0, irp_val - rc_irp)
                    fric_paid += rc_irp
                    irp_s_val = {k: irp_capped[k] * (1.0 - reb_irp) for k in keys}
                    irp_cash = irp_cash_cap * (1.0 - reb_irp)

            if annual_rebalance_weights or mig_isa > 0.0:
                if isa_val_pre_mig > 0.0 and isa_val > 0.0:
                    w_pre = {k: isa_s_val[k] / isa_val_pre_mig for k in keys}
                    w_post = {k: isa_tgt[k] / isa_val for k in keys}
                    turn_isa = 0.5 * sum(abs(w_pre[k] - w_post[k]) for k in keys)
                    reb_isa = turn_isa * 2.0 * (float(rebal_cost_bps_rt) / 10_000.0)
                    rc_isa = isa_val * reb_isa
                    isa_val = max(0.0, isa_val - rc_isa)
                    fric_paid += rc_isa
                    isa_s_val = {k: isa_tgt[k] * (1.0 - reb_isa) for k in keys}
                else:
                    isa_s_val = dict(isa_tgt)

            if annual_rebalance_weights and gen_val > 0.0:
                w_pre = {k: gen_s_val[k] / gen_val for k in keys}
                w_post = {k: gen_tgt[k] / gen_val for k in keys}
                turn_gen = 0.5 * sum(abs(w_pre[k] - w_post[k]) for k in keys)
                reb_gen = turn_gen * 2.0 * (float(rebal_cost_bps_rt) / 10_000.0)
                extra_realized_reb = _rebalance_gen_to_target(gen_s_val, gen_s_basis, gen_tgt)
                fair_reb_realized_total += extra_realized_reb
                rc_gen = gen_val * reb_gen
                gen_val = max(0.0, gen_val - rc_gen)
                fric_paid += rc_gen
                _scale_sleeve_map(gen_s_val, 1.0 - reb_gen)

        max_basis_mismatch_krw = max(max_basis_mismatch_krw, abs(gen_basis - sum(gen_s_basis.values())))

        gen_start = gen_val
        for k in keys:
            rk = float(sleeve_annual_returns[k][t])
            irp_s_val[k] = max(0.0, irp_s_val[k] * (1.0 + rk))
            isa_s_val[k] = max(0.0, isa_s_val[k] * (1.0 + rk))
            gen_s_val[k] = max(0.0, gen_s_val[k] * (1.0 + rk))
        irp_val = sum(irp_s_val.values()) + irp_cash
        isa_val = sum(isa_s_val.values())
        gen_val = sum(gen_s_val.values())
        gen_gain_yr = gen_val - gen_start

        if (t + 1) % 3 == 0:
            ig = max(0.0, isa_val - isa_basis)
            itax = max(0.0, ig - ISA_TAX_FREE_KRW) * ISA_EXCESS_TAX_RATE
            isa_val_before = isa_val
            isa_val = max(0.0, isa_val - itax)
            if isa_val_before > 0.0:
                _scale_sleeve_map(isa_s_val, isa_val / isa_val_before)
            tax_paid += itax
            isa_basis = isa_val

        gen_unr = max(0.0, gen_val - gen_basis)
        gen_real_turnover = min(gen_unr, max(0.0, gen_gain_yr) * float(realization_ratio))
        if not use_fair_reb_cgt:
            gen_real = max(0.0, gen_real_turnover + extra_realized_mig)
        else:
            # Signed same-year netting across turnover, migration, and fair rebalance realizations
            gen_real = max(0.0, gen_real_turnover + extra_realized_mig + extra_realized_reb)

        gen_tlh_offset = 0.0
        if gen_real > OVERSEAS_EXEMPTION_KRW and gen_val > 0.0:
            gen_tlh_offset, gen_tlh_cost = _harvest_same_year_tlh_from_sleeves(gen_s_val, gen_s_basis, gen_real)
            if gen_tlh_offset > 0.0:
                gen_val = max(0.0, gen_val - gen_tlh_cost)
                gen_basis = max(0.0, gen_basis - gen_tlh_offset)
                fric_paid += gen_tlh_cost
                tlh_used_krw += gen_tlh_offset
        if gen_real > 0.0:
            gtax = max(0.0, gen_real - gen_tlh_offset - OVERSEAS_EXEMPTION_KRW) * OVERSEAS_TAX_RATE
            gen_unr_post_tlh = max(0.0, gen_val - gen_basis)
            gen_val_before_tax = gen_val
            gen_val = max(0.0, gen_val - gtax)
            if gen_val_before_tax > 0.0:
                _scale_sleeve_map(gen_s_val, gen_val / gen_val_before_tax)
            tax_paid += gtax
            if not use_fair_reb_cgt:
                gen_step_real = max(0.0, min(gen_unr_post_tlh, gen_real - gtax))
            else:
                # Fair rebalance already stepped up `gen_s_basis`; only annual turnover realization steps up remaining lots
                gen_step_real = max(0.0, min(gen_unr_post_tlh, gen_real_turnover - gtax))
            gen_basis += gen_step_real
            _step_up_sleeve_bases(gen_s_val, gen_s_basis, gen_step_real)

        rem_ex = max(0.0, OVERSEAS_EXEMPTION_KRW - gen_real)
        rem_unr = max(0.0, gen_val - gen_basis)
        if rem_ex > 0.0 and rem_unr > 0.0 and gen_val > 0.0:
            step = min(rem_ex, rem_unr)
            cost = min(gen_val, step / max(0.20, min(0.95, rem_unr / max(1.0, gen_val)))) * (float(gain_harvest_bps_rt) / 10_000.0)
            if step * OVERSEAS_TAX_RATE > cost:
                gen_val_before_gh = gen_val
                gen_val -= cost
                if gen_val_before_gh > 0.0:
                    _scale_sleeve_map(gen_s_val, gen_val / gen_val_before_gh)
                fric_paid += cost
                gen_basis += step
                _step_up_sleeve_bases(gen_s_val, gen_s_basis, step)
                gh_used_krw += step

        max_basis_mismatch_krw = max(max_basis_mismatch_krw, abs(gen_basis - sum(gen_s_basis.values())))

    isa_fin = max(0.0, max(0.0, isa_val - isa_basis) - ISA_TAX_FREE_KRW) * ISA_EXCESS_TAX_RATE
    irp_fin = max(0.0, irp_val) * IRP_EXIT_TAX_RATE
    gen_fin = max(0.0, max(0.0, gen_val - gen_basis) - OVERSEAS_EXEMPTION_KRW) * OVERSEAS_TAX_RATE
    tax_paid += isa_fin + irp_fin + gen_fin
    end_val = (isa_val - isa_fin) + (irp_val - irp_fin) + (gen_val - gen_fin)
    cagr = (max(1.0, end_val) / float(initial_capital_krw)) ** (1.0 / n_years) - 1.0
    if not math.isfinite(cagr):
        cagr = -1.0
    return {
        "mode": "WRAPPER_CONTROLLED",
        "years": int(n_years),
        "annual_rebalance_weights": bool(annual_rebalance_weights),
        "enforce_contrib_caps": bool(enforce_contrib_caps),
        "asset_location_rule": loc_rule,
        "mig_lot_selection": mig_mode,
        "fair_rebalance_cgt": bool(use_fair_reb_cgt),
        "ending_krw": round(end_val),
        "after_tax_cagr_pct": round(cagr * 100.0, 2),
        "total_tax_paid_krw": round(tax_paid),
        "extra_friction_krw": round(fric_paid),
        "gain_harvested_krw": round(gh_used_krw),
        "tlh_harvested_krw": round(tlh_used_krw),
        "fair_reb_realized_total_krw": round(fair_reb_realized_total),
        "max_gen_basis_mismatch_krw": round(max_basis_mismatch_krw, 6),
    }


def _passes_sec4_pretax(m: Mapping[str, Any]) -> bool:
    dsr_core = m.get("dsr_vs_core_base", {})
    dsr_old = m.get("dsr_vs_old_tri", {})
    dsr_ch = m.get("dsr_vs_champ_64b9bc40", {})
    return bool(
        float(m["cagr_pct"]) > CHAMP_64B9_CAGR
        and float(m["sharpe"]) >= CHAMP_64B9_SHARPE
        and float(m["mdd_pct"]) >= CHAMP_64B9_MDD
        and bool(dsr_core.get("significant_gt_0", False))
        and float(dsr_old.get("prob_diff_gt_0", 0.0)) > 0.85
        and float(dsr_ch.get("sharpe_diff_point", -1.0)) >= 0.0
    )


def _beats_risk_adj(cand_m: Mapping[str, Any], ref_m: Mapping[str, Any]) -> bool:
    return bool(
        (
            float(cand_m["cagr_pct"]) > float(ref_m["cagr_pct"])
            and float(cand_m["sharpe"]) >= float(ref_m["sharpe"])
            and float(cand_m["mdd_pct"]) >= float(ref_m["mdd_pct"])
        )
        or (
            float(cand_m["sharpe"]) > float(ref_m["sharpe"])
            and float(cand_m["mdd_pct"]) >= float(ref_m["mdd_pct"])
            and float(cand_m["calmar"]) >= float(ref_m["calmar"])
        )
    )


def main() -> int:
    t0 = time.monotonic()
    print("=== [1/6] Core KRW_TR_DYNLEV (BASE_D050 & SLSQP_COST_1_0X, cash_etf) + Macro/CD91 ===", flush=True)
    cfgs = _load_verified_core_configs()
    c_cfg = dict(cfgs["KRW_TR_DYNLEV"])
    c_cfg["_name"] = "KRW_TR_DYNLEV"
    c_base = _run_suite_variant(c_cfg, "BASE_D050")
    c_slsqp = _run_suite_variant(c_cfg, "SLSQP_COST_1_0X")
    core_base_r: pd.Series = c_base["_ret"]
    core_slsqp_r: pd.Series = c_slsqp["_ret"]
    krw_rf_all: pd.Series = c_base["_rf"]

    mdf = pd.read_parquet(MACRO_EXT_PATH).sort_index()
    mdf.index = pd.to_datetime(mdf.index).normalize()
    vix_s = pd.to_numeric(mdf["vix"], errors="coerce")
    vix3m_s = pd.to_numeric(mdf["vix3m"], errors="coerce")
    us3m_d = (pd.to_numeric(mdf["us3m"], errors="coerce").ffill().shift(1) / 100.0 / 252.0).clip(0.0, 0.30 / 252.0)

    kdf = pd.read_parquet(KRW_CD91_PATH)
    kdf["date_available"] = pd.to_datetime(kdf["date_available"]).dt.normalize()
    k_ser = pd.to_numeric(kdf.sort_values("date_available").set_index("date_available")["krw_cd91"], errors="coerce") / 100.0 / 252.0
    krw_cd91_d = k_ser.reindex(mdf.index, method="ffill").fillna(0.025 / 252.0).clip(0.0, 0.30 / 252.0)

    sec_idx = _load_close_panel(SECTOR_FILES).index
    cred_idx = _load_close_panel(CREDIT_FILES).index

    print("=== [2/6] Axis 1 TSMOM Screening (LF, COND_LS SMA200+VIX, COND_LS VIXONLY, LF 63/252 EMA05) ===", flush=True)
    ts_px = _load_close_panel(TSMOM_FILES)
    w_lf = compute_tsmom_sleeve_weights(ts_px, allow_short=False, target_vol=0.12, max_gross_leverage=1.80)
    ts_lf_r, ts_lf_tel = _simulate_tsmom_returns_from_weights(ts_px, w_lf, us3m_d, krw_cd91_d, cost_mult=1.5)

    c_ls_63252_sma = compute_conditional_ls_tsmom_weights(
        ts_px,
        vix=vix_s,
        vix3m=vix3m_s,
        equity_benchmark=ts_px["sp500"],
        vix_ratio_threshold=1.05,
        equity_sma_window=200,
        target_vol=0.12,
        max_gross_leverage=1.80,
        lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
        rebal_ema_alpha=0.50,
        signal_mode="sign",
        trend_z_scale=1.0,
    )
    ts_63252_sma_r, ts_63252_sma_tel = _simulate_tsmom_returns_from_weights(
        ts_px, c_ls_63252_sma["weights"], us3m_d, krw_cd91_d, cost_mult=1.5  # type: ignore[arg-type]
    )

    c_ls_vixonly = compute_conditional_ls_tsmom_weights(
        ts_px,
        vix=vix_s,
        vix3m=vix3m_s,
        equity_benchmark=None,
        vix_ratio_threshold=1.05,
        equity_sma_window=200,
        target_vol=0.12,
        max_gross_leverage=1.80,
        lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
        rebal_ema_alpha=0.50,
        signal_mode="sign",
        trend_z_scale=1.0,
    )
    ts_vixonly_r, ts_vixonly_tel = _simulate_tsmom_returns_from_weights(
        ts_px, c_ls_vixonly["weights"], us3m_d, krw_cd91_d, cost_mult=1.5  # type: ignore[arg-type]
    )

    c_lf_63252 = compute_conditional_ls_tsmom_weights(
        ts_px,
        vix=None,
        vix3m=None,
        equity_benchmark=None,
        vix_ratio_threshold=1.05,
        equity_sma_window=200,
        target_vol=0.12,
        max_gross_leverage=1.80,
        lookback_weights=DEFAULT_COND_LS_LOOKBACK_WEIGHTS,
        rebal_ema_alpha=0.50,
        signal_mode="sign",
        trend_z_scale=1.0,
    )
    ts_lf63252_r, ts_lf63252_tel = _simulate_tsmom_returns_from_weights(
        ts_px, c_lf_63252["weights"], us3m_d, krw_cd91_d, cost_mult=1.5  # type: ignore[arg-type]
    )

    ts_variants: Dict[str, Tuple[pd.Series, Dict[str, float], Dict[str, Any]]] = {
        "TSMOM_LF_21_63_252_EMA10": (
            ts_lf_r,
            ts_lf_tel,
            {"allow_short": False, "lookback_weights": "21/63/252", "rebal_ema_alpha": 1.0, "signal_mode": "sign", "equity_benchmark": False},
        ),
        "COND_LS_63_252_EMA05_SIGN_SMA200": (
            ts_63252_sma_r,
            ts_63252_sma_tel,
            {"allow_short": True, "lookback_weights": "63/252", "rebal_ema_alpha": 0.50, "signal_mode": "sign", "equity_benchmark": True, "vix_ratio_threshold": 1.05},
        ),
        "COND_LS_63_252_EMA05_VIXONLY": (
            ts_vixonly_r,
            ts_vixonly_tel,
            {"allow_short": True, "lookback_weights": "63/252", "rebal_ema_alpha": 0.50, "signal_mode": "sign", "equity_benchmark": False, "vix_ratio_threshold": 1.05},
        ),
        "TSMOM_LF_63_252_EMA05": (
            ts_lf63252_r,
            ts_lf63252_tel,
            {"allow_short": False, "lookback_weights": "63/252", "rebal_ema_alpha": 0.50, "signal_mode": "sign", "equity_benchmark": False},
        ),
    }

    print("=== [3/6] Satellite Stock Panel Load + Axis 2b / 3a / 3b Screening ===", flush=True)
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    resid_c, mom12_c = _precompute_krx_alpha_caches(panel)
    oos = pd.read_parquet(OOS_EXP1_PATH)
    oos["date"] = pd.to_datetime(oos["date"])
    oos["z_base20_ema05_ssot"] = smooth_score_panel_ema(oos, "z_base20", alpha=0.50)
    dts_ema, mps_ema = _build_score_map(oos, "z_base20_ema05_ssot")

    axes_bt_cls = _make_axes_backtester_cls(AuditedSLSQPBacktester)
    shared_cache: Dict[str, Any] = {}
    eng_cache: Dict[pd.Timestamp, Dict[str, float]] = {}

    def _run_sat_variant(
        lbl: str,
        *,
        use_split: bool = True,
        cap_mode: str = "vol_scaled_hard10",
        vol_scaled_max_cap: float = 0.1111,
        vol_scaled_ref: float = 0.28,
        allow_concentrated_k: bool = False,
        top_k: int = 12,
    ) -> Tuple[pd.Series, Dict[str, Any]]:
        bt = axes_bt_cls(
            pipeline=pipe,
            start_date=OOS_START,
            end_date=SAT_END,
            markets=MARKETS_5,
            initial_capital=100_000_000.0,
            rebalance_freq_days=10,
            base_currency="KRW",
            use_fx_conversion=True,
            top_k=top_k,
            max_stock_weight=0.10,
            max_sector_weight=0.35,
            target_volatility=0.35,
            regime_vol_caps=VOL_CAPS_35,
            allow_concentrated_k=allow_concentrated_k,
            krx_resid_cache=resid_c,
            krx_mom12_cache=mom12_c,
            engine_score_cache=eng_cache,
            shared_cache=shared_cache,
            use_us_krx_split=use_split,
            blend_ml_dates=dts_ema,
            blend_ml_maps=mps_ema,
            blend_ml_weight=0.35,
            krx_mode="none",
            krx_weight=0.0,
            krx_resid_weight=0.35 if use_split else 0.0,
            slsqp_cost_scale=1.0 if use_split else 0.0,
            slsqp_tax_rate=0.22 if use_split else 0.0,
            cap_mode=cap_mode,
            vol_scaled_max_cap=vol_scaled_max_cap,
            vol_scaled_ref=vol_scaled_ref,
            loss_harvest_credit_scale=0.0,
        )
        bt._panel = panel
        res_s = _run_sat_with_telemetry(bt, start_date=OOS_START, end_date=SAT_END)
        if use_split:
            cd91_ret, cd91_tel = _apply_honest_cd91_cash_sweep(res_s, krw_cd91_d)
        else:
            cd91_ret = pd.Series(res_s["_r15"]).sort_index()
            cd91_ret.index = pd.to_datetime(cd91_ret.index).normalize()
            cd91_tel = {"double_count_fixed": False}
        info = {
            "config": {
                "use_us_krx_split": use_split,
                "cap_mode": cap_mode,
                "vol_scaled_max_cap": vol_scaled_max_cap,
                "vol_scaled_ref": vol_scaled_ref,
                "allow_concentrated_k": allow_concentrated_k,
                "top_k": top_k,
            },
            "cagr_1x_pct": round(float(res_s["metrics"]["cagr_pct"]), 2),
            "sharpe_1x": round(float(res_s["metrics"]["sharpe"]), 2),
            "mdd_1x_pct": round(float(res_s["metrics"]["mdd_pct"]), 2),
            "cagr_1_5x_raw_pct": round(float(res_s["metrics_15"]["cagr_pct"]), 2),
            "sharpe_1_5x_raw": round(float(res_s["metrics_15"]["sharpe"]), 2),
            "turnover_ann": float(res_s["turnover_ann"]),
            "total_friction_bps": float(res_s["total_friction_bps"]),
            "avg_gross": float(res_s["avg_gross"]),
            "max_obs_w": float(res_s["max_obs_w"]),
            "exec_max_w_pct": round(float(bt.exec_max_w) * 100.0, 2),
            "slsqp_calls": int(bt.slsqp_calls),
            "slsqp_success": int(bt.slsqp_success),
            "cd91_sweep": cd91_tel,
        }
        print(
            f"  [{lbl:36s}] 1.5x_raw={info['cagr_1_5x_raw_pct']:5.2f}% SR={info['sharpe_1_5x_raw']:.2f} "
            f"Gross={info['avg_gross']:.4f} Turn={info['turnover_ann']:5.2f}x MaxW={info['exec_max_w_pct']:5.2f}%",
            flush=True,
        )
        return cd91_ret, info

    sat_series: Dict[str, pd.Series] = {}
    sat_info: Dict[str, Dict[str, Any]] = {}

    sat_series["SAT_EMA05_LEGACY"], sat_info["SAT_EMA05_LEGACY"] = _run_sat_variant(
        "SAT_EMA05_LEGACY", use_split=False, cap_mode="soft_wt12", vol_scaled_max_cap=0.14
    )
    sat_series["SAT_VOLSCALED_1111"], sat_info["SAT_VOLSCALED_1111"] = _run_sat_variant(
        "SAT_VOLSCALED_1111", vol_scaled_max_cap=0.1111
    )
    # Axis 2b Gate-3 caps for w_sat=0.50 (0.1000) and w_sat=0.48 (0.1041)
    sat_series["SAT_VOLSCALED_1000"], sat_info["SAT_VOLSCALED_1000"] = _run_sat_variant(
        "SAT_VOLSCALED_1000", vol_scaled_max_cap=0.1000
    )
    sat_series["SAT_VOLSCALED_1041"], sat_info["SAT_VOLSCALED_1041"] = _run_sat_variant(
        "SAT_VOLSCALED_1041", vol_scaled_max_cap=0.1041
    )
    # Axis 3a: allow_concentrated_k=True (top_k in [12, 14, 16])
    for tk in (12, 14, 16):
        k_lbl = f"SAT_VOLSCALED_1111_CONC_K{tk}"
        sat_series[k_lbl], sat_info[k_lbl] = _run_sat_variant(
            k_lbl, vol_scaled_max_cap=0.1111, allow_concentrated_k=True, top_k=tk
        )
    # Axis 3b: vol_ref in [0.30, 0.32, 0.35] (allow_concentrated_k=False)
    for vref in (0.30, 0.32, 0.35):
        v_lbl = f"SAT_VOLSCALED_1111_REF{int(round(vref * 100))}"
        sat_series[v_lbl], sat_info[v_lbl] = _run_sat_variant(
            v_lbl, vol_scaled_max_cap=0.1111, vol_scaled_ref=vref
        )

    # Exact 5,197-bar common index matching run_unified_champion_return_ab.py
    idx = (
        core_base_r.index
        .intersection(core_slsqp_r.index)
        .intersection(ts_lf_r.index)
        .intersection(ts_63252_sma_r.index)
        .intersection(sat_series["SAT_EMA05_LEGACY"].index)
        .intersection(sat_series["SAT_VOLSCALED_1111"].index)
        .intersection(sec_idx)
        .intersection(cred_idx)
    ).sort_values()

    assert len(idx) == 5197, f"Expected 5197 common bars, got {len(idx)}"
    assert str(idx[0].date()) == "2006-01-03" and str(idx[-1].date()) == "2026-08-31", (
        f"Window mismatch: {idx[0].date()} ~ {idx[-1].date()}"
    )

    rf_al = krw_rf_all.reindex(idx).ffill().fillna(0.025 / 252.0)
    rf_arr = rf_al.to_numpy(dtype=np.float64)

    # Check whether any Axis 3a or Axis 3b variant beats SAT_VOLSCALED_1111 risk-adjusted
    sat_1111_al = sat_series["SAT_VOLSCALED_1111"].reindex(idx).fillna(0.0)
    sat_1111_m = _metrics(sat_1111_al, rf_al)

    def _sat_common_summary(lbl: str) -> Dict[str, Any]:
        s_al = sat_series[lbl].reindex(idx).fillna(0.0)
        entry = dict(sat_info[lbl])
        entry["metrics_1_5x_cd91_common"] = _metrics(s_al, rf_al)
        if lbl != "SAT_VOLSCALED_1111":
            entry["dsr_1_5x_vs_volscaled_1111"] = _block_bootstrap_sharpe_diff_ci(
                s_al.to_numpy(dtype=np.float64),
                sat_1111_al.to_numpy(dtype=np.float64),
                rf_daily=rf_arr,
                n_boot=2000,
                block_len=21,
                seed=42,
            )
        return entry

    satellite_ab: Dict[str, Any] = {lbl: _sat_common_summary(lbl) for lbl in sat_series}

    a3a_best_lbl: Optional[str] = None
    a3a_winners = [
        lbl
        for lbl in ("SAT_VOLSCALED_1111_CONC_K12", "SAT_VOLSCALED_1111_CONC_K14", "SAT_VOLSCALED_1111_CONC_K16")
        if _beats_risk_adj(satellite_ab[lbl]["metrics_1_5x_cd91_common"], sat_1111_m)
    ]
    if a3a_winners:
        a3a_best_lbl = max(
            a3a_winners,
            key=lambda k: (
                float(satellite_ab[k]["metrics_1_5x_cd91_common"]["sharpe"]),
                float(satellite_ab[k]["metrics_1_5x_cd91_common"]["cagr_pct"]),
            ),
        )
        best_k = int(sat_info[a3a_best_lbl]["config"]["top_k"])
        print(f"  [Axis 3a] Winning concentrated K={best_k} -> screening 3a+3b & 3a+2b Gate-3 caps...", flush=True)
        for vref in (0.30, 0.32, 0.35):
            lbl_3ab = f"SAT_VOLSCALED_1111_CONC_K{best_k}_REF{int(round(vref * 100))}"
            sat_series[lbl_3ab], sat_info[lbl_3ab] = _run_sat_variant(
                lbl_3ab, vol_scaled_max_cap=0.1111, vol_scaled_ref=vref, allow_concentrated_k=True, top_k=best_k
            )
            satellite_ab[lbl_3ab] = _sat_common_summary(lbl_3ab)
        for cap_v, cap_tag in ((0.1000, "1000"), (0.1041, "1041")):
            lbl_2b3a = f"SAT_VOLSCALED_{cap_tag}_CONC_K{best_k}"
            sat_series[lbl_2b3a], sat_info[lbl_2b3a] = _run_sat_variant(
                lbl_2b3a, vol_scaled_max_cap=cap_v, vol_scaled_ref=0.28, allow_concentrated_k=True, top_k=best_k
            )
            satellite_ab[lbl_2b3a] = _sat_common_summary(lbl_2b3a)

    a3b_best_lbl: Optional[str] = None
    a3b_winners = [
        lbl
        for lbl in ("SAT_VOLSCALED_1111_REF30", "SAT_VOLSCALED_1111_REF32", "SAT_VOLSCALED_1111_REF35")
        if _beats_risk_adj(satellite_ab[lbl]["metrics_1_5x_cd91_common"], sat_1111_m)
    ]
    if a3b_winners:
        a3b_best_lbl = max(
            a3b_winners,
            key=lambda k: (
                float(satellite_ab[k]["metrics_1_5x_cd91_common"]["sharpe"]),
                float(satellite_ab[k]["metrics_1_5x_cd91_common"]["cagr_pct"]),
            ),
        )
        best_ref = float(sat_info[a3b_best_lbl]["config"]["vol_scaled_ref"])
        ref_tag = int(round(best_ref * 100))
        print(f"  [Axis 3b] Winning vol_ref={best_ref:.2f} -> screening 3b+2b Gate-3 caps...", flush=True)
        for cap_v, cap_tag in ((0.1000, "1000"), (0.1041, "1041")):
            lbl_2b3b = f"SAT_VOLSCALED_{cap_tag}_REF{ref_tag}"
            sat_series[lbl_2b3b], sat_info[lbl_2b3b] = _run_sat_variant(
                lbl_2b3b, vol_scaled_max_cap=cap_v, vol_scaled_ref=best_ref, allow_concentrated_k=False, top_k=12
            )
            satellite_ab[lbl_2b3b] = _sat_common_summary(lbl_2b3b)
        if a3a_best_lbl is not None:
            best_k = int(sat_info[a3a_best_lbl]["config"]["top_k"])
            for cap_v, cap_tag in ((0.1000, "1000"), (0.1041, "1041")):
                lbl_2b3ab = f"SAT_VOLSCALED_{cap_tag}_CONC_K{best_k}_REF{ref_tag}"
                sat_series[lbl_2b3ab], sat_info[lbl_2b3ab] = _run_sat_variant(
                    lbl_2b3ab, vol_scaled_max_cap=cap_v, vol_scaled_ref=best_ref, allow_concentrated_k=True, top_k=best_k
                )
                satellite_ab[lbl_2b3ab] = _sat_common_summary(lbl_2b3ab)

    print("=== [4/6] Common 5,197-Bar Portfolios, Parity Assert & DSR Evaluation ===", flush=True)
    tsmom_ab: Dict[str, Any] = {}
    ts_sma_al = ts_variants["COND_LS_63_252_EMA05_SIGN_SMA200"][0].reindex(idx).fillna(0.0)
    ts_lf_al = ts_variants["TSMOM_LF_21_63_252_EMA10"][0].reindex(idx).fillna(0.0)
    for ts_lbl, (r_ts, tel_ts, meta_ts) in ts_variants.items():
        r_al = r_ts.reindex(idx).fillna(0.0)
        e_ts: Dict[str, Any] = {
            "config": meta_ts,
            "telemetry": tel_ts,
            "metrics_1_5x_common": _metrics(r_al, rf_al),
        }
        if ts_lbl != "COND_LS_63_252_EMA05_SIGN_SMA200":
            e_ts["dsr_vs_cond_ls_63_252_sma200"] = _block_bootstrap_sharpe_diff_ci(
                r_al.to_numpy(dtype=np.float64), ts_sma_al.to_numpy(dtype=np.float64), rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42
            )
        if ts_lbl != "TSMOM_LF_21_63_252_EMA10":
            e_ts["dsr_vs_tsmom_lf"] = _block_bootstrap_sharpe_diff_ci(
                r_al.to_numpy(dtype=np.float64), ts_lf_al.to_numpy(dtype=np.float64), rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42
            )
        tsmom_ab[ts_lbl] = e_ts

    sleeves: Dict[str, pd.Series] = {
        "core_base": core_base_r.reindex(idx).fillna(0.0),
        "core_slsqp": core_slsqp_r.reindex(idx).fillna(0.0),
        "ts_lf": ts_lf_r.reindex(idx).fillna(0.0),
        "ts_63252_sma200": ts_63252_sma_r.reindex(idx).fillna(0.0),
        "ts_63252_vixonly": ts_vixonly_r.reindex(idx).fillna(0.0),
        "ts_lf_63252_ema05": ts_lf63252_r.reindex(idx).fillna(0.0),
    }
    for s_lbl, s_ser in sat_series.items():
        sleeves[s_lbl] = s_ser.reindex(idx).fillna(0.0)

    port_specs: Dict[str, Dict[str, float]] = {
        "CORE_BASE_100": {"core_base": 1.0},
        "CORE_SLSQP_100": {"core_slsqp": 1.0},
        "TRI_OLD_50_15_35_LF_EMA05": {"core_base": 0.50, "ts_lf": 0.15, "SAT_EMA05_LEGACY": 0.35},
        "TRI_CHAMP_64B9BC40": {"core_slsqp": 0.40, "ts_63252_sma200": 0.15, "SAT_VOLSCALED_1111": 0.45},
        # Axis 1: TSMOM crisis-short decoupling (ceteris paribus on 40/15/45 + core_slsqp)
        "A1_TRI_40_15_45_CORESLSQP_VIXONLY": {"core_slsqp": 0.40, "ts_63252_vixonly": 0.15, "SAT_VOLSCALED_1111": 0.45},
        "A1_TRI_40_15_45_CORESLSQP_LF63252": {"core_slsqp": 0.40, "ts_lf_63252_ema05": 0.15, "SAT_VOLSCALED_1111": 0.45},
        # Axis 2a: Core Engine parity (`core_base` replacing `core_slsqp` at 40/15/45)
        "A2A_TRI_40_15_45_COREBASE_SMA200": {"core_base": 0.40, "ts_63252_sma200": 0.15, "SAT_VOLSCALED_1111": 0.45},
        "A2A_TRI_40_15_45_COREBASE_VIXONLY": {"core_base": 0.40, "ts_63252_vixonly": 0.15, "SAT_VOLSCALED_1111": 0.45},
        "A2A_TRI_40_15_45_COREBASE_LF63252": {"core_base": 0.40, "ts_lf_63252_ema05": 0.15, "SAT_VOLSCALED_1111": 0.45},
        # Axis 2b: Nearby 3-way cash_etf budget frontier (core_base + VIXONLY + Gate-3 cap)
        "A2B_TRI_38_12_50_COREBASE_VIXONLY_CAP1000": {"core_base": 0.38, "ts_63252_vixonly": 0.12, "SAT_VOLSCALED_1000": 0.50},
        "A2B_TRI_40_12_48_COREBASE_VIXONLY_CAP1041": {"core_base": 0.40, "ts_63252_vixonly": 0.12, "SAT_VOLSCALED_1041": 0.48},
        "A2B_TRI_42_10_48_COREBASE_VIXONLY_CAP1041": {"core_base": 0.42, "ts_63252_vixonly": 0.10, "SAT_VOLSCALED_1041": 0.48},
        "A2B_TRI_35_15_50_COREBASE_VIXONLY_CAP1000": {"core_base": 0.35, "ts_63252_vixonly": 0.15, "SAT_VOLSCALED_1000": 0.50},
        # Axis 3a: allow_concentrated_k=True (top_k in 12, 14, 16)
        "A3A_CETPAR_40_15_45_K12": {"core_slsqp": 0.40, "ts_63252_sma200": 0.15, "SAT_VOLSCALED_1111_CONC_K12": 0.45},
        "A3A_CETPAR_40_15_45_K14": {"core_slsqp": 0.40, "ts_63252_sma200": 0.15, "SAT_VOLSCALED_1111_CONC_K14": 0.45},
        "A3A_CETPAR_40_15_45_K16": {"core_slsqp": 0.40, "ts_63252_sma200": 0.15, "SAT_VOLSCALED_1111_CONC_K16": 0.45},
        "A3A_TRI_40_15_45_COREBASE_VIXONLY_K12": {"core_base": 0.40, "ts_63252_vixonly": 0.15, "SAT_VOLSCALED_1111_CONC_K12": 0.45},
        "A3A_TRI_40_15_45_COREBASE_VIXONLY_K14": {"core_base": 0.40, "ts_63252_vixonly": 0.15, "SAT_VOLSCALED_1111_CONC_K14": 0.45},
        "A3A_TRI_40_15_45_COREBASE_VIXONLY_K16": {"core_base": 0.40, "ts_63252_vixonly": 0.15, "SAT_VOLSCALED_1111_CONC_K16": 0.45},
        # Axis 3b: vol_ref in (0.30, 0.32, 0.35)
        "A3B_CETPAR_40_15_45_REF30": {"core_slsqp": 0.40, "ts_63252_sma200": 0.15, "SAT_VOLSCALED_1111_REF30": 0.45},
        "A3B_CETPAR_40_15_45_REF32": {"core_slsqp": 0.40, "ts_63252_sma200": 0.15, "SAT_VOLSCALED_1111_REF32": 0.45},
        "A3B_CETPAR_40_15_45_REF35": {"core_slsqp": 0.40, "ts_63252_sma200": 0.15, "SAT_VOLSCALED_1111_REF35": 0.45},
        "A3B_TRI_40_15_45_COREBASE_VIXONLY_REF30": {"core_base": 0.40, "ts_63252_vixonly": 0.15, "SAT_VOLSCALED_1111_REF30": 0.45},
        "A3B_TRI_40_15_45_COREBASE_VIXONLY_REF32": {"core_base": 0.40, "ts_63252_vixonly": 0.15, "SAT_VOLSCALED_1111_REF32": 0.45},
        "A3B_TRI_40_15_45_COREBASE_VIXONLY_REF35": {"core_base": 0.40, "ts_63252_vixonly": 0.15, "SAT_VOLSCALED_1111_REF35": 0.45},
    }

    if a3a_best_lbl is not None:
        best_k = int(sat_info[a3a_best_lbl]["config"]["top_k"])
        for vref in (0.30, 0.32, 0.35):
            r_tag = int(round(vref * 100))
            port_specs[f"COMB_40_15_45_COREBASE_VIXONLY_K{best_k}_REF{r_tag}"] = {
                "core_base": 0.40,
                "ts_63252_vixonly": 0.15,
                f"SAT_VOLSCALED_1111_CONC_K{best_k}_REF{r_tag}": 0.45,
            }
        for p_lbl, wc, wt, ws, cap_tag in (
            (f"COMB_38_12_50_COREBASE_VIXONLY_K{best_k}_CAP1000", 0.38, 0.12, 0.50, "1000"),
            (f"COMB_40_12_48_COREBASE_VIXONLY_K{best_k}_CAP1041", 0.40, 0.12, 0.48, "1041"),
            (f"COMB_42_10_48_COREBASE_VIXONLY_K{best_k}_CAP1041", 0.42, 0.10, 0.48, "1041"),
            (f"COMB_35_15_50_COREBASE_VIXONLY_K{best_k}_CAP1000", 0.35, 0.15, 0.50, "1000"),
        ):
            port_specs[p_lbl] = {
                "core_base": wc,
                "ts_63252_vixonly": wt,
                f"SAT_VOLSCALED_{cap_tag}_CONC_K{best_k}": ws,
            }

    if a3b_best_lbl is not None:
        best_ref = float(sat_info[a3b_best_lbl]["config"]["vol_scaled_ref"])
        r_tag = int(round(best_ref * 100))
        for p_lbl, wc, wt, ws, cap_tag in (
            (f"COMB_38_12_50_COREBASE_VIXONLY_REF{r_tag}_CAP1000", 0.38, 0.12, 0.50, "1000"),
            (f"COMB_40_12_48_COREBASE_VIXONLY_REF{r_tag}_CAP1041", 0.40, 0.12, 0.48, "1041"),
            (f"COMB_42_10_48_COREBASE_VIXONLY_REF{r_tag}_CAP1041", 0.42, 0.10, 0.48, "1041"),
            (f"COMB_35_15_50_COREBASE_VIXONLY_REF{r_tag}_CAP1000", 0.35, 0.15, 0.50, "1000"),
        ):
            port_specs[p_lbl] = {
                "core_base": wc,
                "ts_63252_vixonly": wt,
                f"SAT_VOLSCALED_{cap_tag}_REF{r_tag}": ws,
            }
        if a3a_best_lbl is not None:
            best_k = int(sat_info[a3a_best_lbl]["config"]["top_k"])
            for p_lbl, wc, wt, ws, cap_tag in (
                (f"COMB_38_12_50_COREBASE_VIXONLY_K{best_k}_REF{r_tag}_CAP1000", 0.38, 0.12, 0.50, "1000"),
                (f"COMB_40_12_48_COREBASE_VIXONLY_K{best_k}_REF{r_tag}_CAP1041", 0.40, 0.12, 0.48, "1041"),
                (f"COMB_42_10_48_COREBASE_VIXONLY_K{best_k}_REF{r_tag}_CAP1041", 0.42, 0.10, 0.48, "1041"),
                (f"COMB_35_15_50_COREBASE_VIXONLY_K{best_k}_REF{r_tag}_CAP1000", 0.35, 0.15, 0.50, "1000"),
            ):
                port_specs[p_lbl] = {
                    "core_base": wc,
                    "ts_63252_vixonly": wt,
                    f"SAT_VOLSCALED_{cap_tag}_CONC_K{best_k}_REF{r_tag}": ws,
                }

    # Verify Gate-3 compliance for all portfolios in port_specs
    for p_name, w_map in port_specs.items():
        sat_keys = [k for k in w_map if k.startswith("SAT_VOLSCALED_")]
        for sk in sat_keys:
            w_sat = float(w_map[sk])
            vcap = float(sat_info[sk]["config"]["vol_scaled_max_cap"])
            assert w_sat * vcap <= 0.05 + 1e-6, f"Gate-3 violation on {p_name}: {w_sat} * {vcap} > 0.05"

    port_series: Dict[str, pd.Series] = {}
    port_metrics: Dict[str, Any] = {}
    for name, w_map in port_specs.items():
        s = _blend_static_rebal(sleeves, w_map, idx, rebal_days=63, cost_bps_rt_1x=15.0, cost_mult=1.5)
        port_series[name] = s
        port_metrics[name] = _metrics(s, rf_al)

    # Assert exact parity with 64b9bc40 champion
    ch64 = port_metrics["TRI_CHAMP_64B9BC40"]
    assert ch64["cagr_pct"] == CHAMP_64B9_CAGR, f"Champion CAGR parity mismatch: {ch64['cagr_pct']} != {CHAMP_64B9_CAGR}"
    assert ch64["ann_vol_pct"] == CHAMP_64B9_VOL, f"Champion Vol parity mismatch: {ch64['ann_vol_pct']} != {CHAMP_64B9_VOL}"
    assert ch64["sharpe"] == CHAMP_64B9_SHARPE, f"Champion Sharpe parity mismatch: {ch64['sharpe']} != {CHAMP_64B9_SHARPE}"
    assert ch64["mdd_pct"] == CHAMP_64B9_MDD, f"Champion MDD parity mismatch: {ch64['mdd_pct']} != {CHAMP_64B9_MDD}"
    assert ch64["calmar"] == CHAMP_64B9_CALMAR, f"Champion Calmar parity mismatch: {ch64['calmar']} != {CHAMP_64B9_CALMAR}"
    print(
        f"  [PARITY OK] TRI_CHAMP_64B9BC40: {ch64['cagr_pct']:.2f}% / {ch64['ann_vol_pct']:.2f}% / "
        f"SR {ch64['sharpe']:.2f} / MDD {ch64['mdd_pct']:.2f}% / Calmar {ch64['calmar']:.2f}",
        flush=True,
    )

    core_arr = port_series["CORE_BASE_100"].to_numpy(dtype=np.float64)
    old_tri_arr = port_series["TRI_OLD_50_15_35_LF_EMA05"].to_numpy(dtype=np.float64)
    champ_64_arr = port_series["TRI_CHAMP_64B9BC40"].to_numpy(dtype=np.float64)

    for name, s in port_series.items():
        arr = s.to_numpy(dtype=np.float64)
        if name != "CORE_BASE_100":
            port_metrics[name]["dsr_vs_core_base"] = _block_bootstrap_sharpe_diff_ci(
                arr, core_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42
            )
        if name != "TRI_OLD_50_15_35_LF_EMA05":
            port_metrics[name]["dsr_vs_old_tri"] = _block_bootstrap_sharpe_diff_ci(
                arr, old_tri_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42
            )
        if name != "TRI_CHAMP_64B9BC40":
            port_metrics[name]["dsr_vs_champ_64b9bc40"] = _block_bootstrap_sharpe_diff_ci(
                arr, champ_64_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42
            )

    baselines = {"CORE_BASE_100", "CORE_SLSQP_100", "TRI_OLD_50_15_35_LF_EMA05", "TRI_CHAMP_64B9BC40"}
    passing_pretax: List[str] = []
    for name in port_specs:
        if name in baselines:
            port_metrics[name]["passes_sec4_pretax"] = False
            continue
        ok_pt = _passes_sec4_pretax(port_metrics[name])
        port_metrics[name]["passes_sec4_pretax"] = ok_pt
        if ok_pt:
            passing_pretax.append(name)

    passing_pretax.sort(
        key=lambda k: (
            float(port_metrics[k]["sharpe"]),
            float(port_metrics[k]["cagr_pct"]),
            float(port_metrics[k]["calmar"]),
        ),
        reverse=True,
    )

    print("=== [5/6] Axis 4 After-Tax 20Y Screening (F_LOC_SAT_FIRST_IRP7030 vs F_LOC_SAT_CORE_TSMOM_IRP7030) ===", flush=True)

    def _ann_list(ser: pd.Series) -> List[float]:
        return [
            float(np.prod(1.0 + ser[ser.index.year == y].to_numpy()) - 1.0)
            for y in sorted(ser.index.year.unique())
            if len(ser[ser.index.year == y]) >= 200
        ]

    def _extract_sleeves_and_w(w_map: Mapping[str, float]) -> Tuple[Dict[str, List[float]], Dict[str, float]]:
        ck = next(k for k in w_map if k.startswith("core_"))
        tk = next(k for k in w_map if k.startswith("ts_"))
        sk = next(k for k in w_map if k.startswith("SAT_"))
        return (
            {"core": _ann_list(sleeves[ck]), "tsmom": _ann_list(sleeves[tk]), "sat": _ann_list(sleeves[sk])},
            {"core": float(w_map[ck]), "tsmom": float(w_map[tk]), "sat": float(w_map[sk])},
        )

    # Assert exact parity with `src/risk/asset_location_tax_optimizer.py` on 64b9bc40 champion
    ch64_sleeves, ch64_w = _extract_sleeves_and_w(port_specs["TRI_CHAMP_64B9BC40"])
    src_64b9_ending: Dict[str, int] = {}
    src_64b9_fair_ending: Dict[str, int] = {}
    for lbl, cap in (("100m", 100_000_000.0), ("300m", 300_000_000.0), ("1b", 1_000_000_000.0)):
        ref_src = simulate_after_tax_portfolio(
            ch64_sleeves,
            ch64_w,
            initial_capital_krw=cap,
            mode="WRAPPER_CONTROLLED",
            realization_ratio=0.35,
            enforce_contrib_caps=True,
            asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
            shelter_priority_sleeves=("sat",),
            irp_max_risky_share=IRP_MAX_RISKY_SHARE,
            fair_rebalance_cgt=False,
        )
        ref_axes = simulate_after_tax_portfolio_axes(
            ch64_sleeves,
            ch64_w,
            initial_capital_krw=cap,
            realization_ratio=0.35,
            enforce_contrib_caps=True,
            asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
            irp_risky_sleeves=("sat",),
            shelter_priority_order=("sat",),
            irp_max_risky_share=IRP_MAX_RISKY_SHARE,
            mig_lot_selection="pro_rata",
            fair_rebalance_cgt=False,
        )
        ref_src_fair = simulate_after_tax_portfolio(
            ch64_sleeves,
            ch64_w,
            initial_capital_krw=cap,
            mode="WRAPPER_CONTROLLED",
            realization_ratio=0.35,
            enforce_contrib_caps=True,
            asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
            shelter_priority_sleeves=("sat",),
            irp_max_risky_share=IRP_MAX_RISKY_SHARE,
            fair_rebalance_cgt=True,
        )
        ref_axes_fair = simulate_after_tax_portfolio_axes(
            ch64_sleeves,
            ch64_w,
            initial_capital_krw=cap,
            realization_ratio=0.35,
            enforce_contrib_caps=True,
            asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
            irp_risky_sleeves=("sat",),
            shelter_priority_order=("sat",),
            irp_max_risky_share=IRP_MAX_RISKY_SHARE,
            mig_lot_selection="pro_rata",
            fair_rebalance_cgt=True,
        )
        src_64b9_ending[lbl] = int(ref_src["ending_krw"])
        src_64b9_fair_ending[lbl] = int(ref_src_fair["ending_krw"])
        rel_diff = abs(int(ref_src["ending_krw"]) - CHAMP_64B9_AFTERTAX_ENDING[lbl]) / CHAMP_64B9_AFTERTAX_ENDING[lbl]
        assert rel_diff < 1e-4, (
            f"64b9bc40 after-tax parity drift > 1bps ({lbl}): {ref_src['ending_krw']} vs {CHAMP_64B9_AFTERTAX_ENDING[lbl]}"
        )
        assert ref_axes["ending_krw"] == ref_src["ending_krw"], (
            f"Simulator parity mismatch ({lbl}): {ref_axes['ending_krw']} != {ref_src['ending_krw']}"
        )
        assert ref_axes_fair["ending_krw"] == ref_src_fair["ending_krw"], (
            f"Simulator fair-CGT parity mismatch ({lbl}): {ref_axes_fair['ending_krw']} != {ref_src_fair['ending_krw']}"
        )
    print(
        f"  [PARITY OK] src F_LOC_SAT_FIRST_IRP7030 == axes simulator: "
        f"[{src_64b9_ending['100m']:,}; {src_64b9_ending['300m']:,}; {src_64b9_ending['1b']:,}] "
        f"(vs JSON snapshot [1,911,996,907; 5,300,159,885; 16,144,605,224])",
        flush=True,
    )

    # Evaluate Axis 4 on 64b9bc40 champion and all pre-tax M1 passing candidates
    at_targets: List[str] = ["TRI_CHAMP_64B9BC40"]
    for cand_k in passing_pretax:
        if cand_k not in at_targets:
            at_targets.append(cand_k)
    if "A2A_TRI_40_15_45_COREBASE_VIXONLY" not in at_targets:
        at_targets.append("A2A_TRI_40_15_45_COREBASE_VIXONLY")

    aftertax_screening: Dict[str, Any] = {}
    for p_name in at_targets:
        sl_ann, w_sl = _extract_sleeves_and_w(port_specs[p_name])
        tiers: Dict[str, Any] = {}
        rule_pass = {
            "F_LOC_SAT_FIRST_IRP7030_PRO_RATA": True,
            "F_LOC_SAT_FIRST_IRP7030_FAIR_CGT": True,
            "F_LOC_SAT_CORE_TSMOM_IRP7030_PRO_RATA": True,
            "F_LOC_SAT_CORE_TSMOM_IRP7030_FAIR_CGT": True,
            "F_LOC_SAT_CORE_TSMOM_IRP7030_MIN_GAIN_FIRST": True,
        }
        for lbl, cap in (("100m", 100_000_000.0), ("300m", 300_000_000.0), ("1b", 1_000_000_000.0)):
            r_old_rule = simulate_after_tax_portfolio_axes(
                sl_ann,
                w_sl,
                initial_capital_krw=cap,
                realization_ratio=0.35,
                asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
                irp_risky_sleeves=("sat",),
                shelter_priority_order=("sat",),
                mig_lot_selection="pro_rata",
                fair_rebalance_cgt=False,
            )
            r_old_fair = simulate_after_tax_portfolio_axes(
                sl_ann,
                w_sl,
                initial_capital_krw=cap,
                realization_ratio=0.35,
                asset_location_rule="F_LOC_SAT_FIRST_IRP7030",
                irp_risky_sleeves=("sat",),
                shelter_priority_order=("sat",),
                mig_lot_selection="pro_rata",
                fair_rebalance_cgt=True,
            )
            r_new_prorata = simulate_after_tax_portfolio_axes(
                sl_ann,
                w_sl,
                initial_capital_krw=cap,
                realization_ratio=0.35,
                asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
                irp_risky_sleeves=("sat",),
                shelter_priority_order=("sat", "core", "tsmom"),
                mig_lot_selection="pro_rata",
                fair_rebalance_cgt=False,
            )
            r_new_fair = simulate_after_tax_portfolio_axes(
                sl_ann,
                w_sl,
                initial_capital_krw=cap,
                realization_ratio=0.35,
                asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
                irp_risky_sleeves=("sat",),
                shelter_priority_order=("sat", "core", "tsmom"),
                mig_lot_selection="pro_rata",
                fair_rebalance_cgt=True,
            )
            r_new_mingain = simulate_after_tax_portfolio_axes(
                sl_ann,
                w_sl,
                initial_capital_krw=cap,
                realization_ratio=0.35,
                asset_location_rule="F_LOC_SAT_CORE_TSMOM_IRP7030",
                irp_risky_sleeves=("sat",),
                shelter_priority_order=("sat", "core", "tsmom"),
                mig_lot_selection="min_gain_first",
                fair_rebalance_cgt=True,
            )
            for tag, res_chk in (("old_fair", r_old_fair), ("new_fair", r_new_fair), ("new_mingain", r_new_mingain)):
                assert res_chk["max_gen_basis_mismatch_krw"] < 1e-2, (
                    f"gen_basis invariant broken on {p_name} {lbl} ({tag}): {res_chk['max_gen_basis_mismatch_krw']}"
                )
            floor_krw = max(CHAMP_64B9_AFTERTAX_ENDING[lbl], src_64b9_ending[lbl])
            floor_fair_krw = src_64b9_fair_ending[lbl]
            if r_old_rule["ending_krw"] <= floor_krw:
                rule_pass["F_LOC_SAT_FIRST_IRP7030_PRO_RATA"] = False
            if r_old_fair["ending_krw"] <= floor_fair_krw:
                rule_pass["F_LOC_SAT_FIRST_IRP7030_FAIR_CGT"] = False
            if r_new_prorata["ending_krw"] <= floor_krw:
                rule_pass["F_LOC_SAT_CORE_TSMOM_IRP7030_PRO_RATA"] = False
            if r_new_fair["ending_krw"] <= floor_fair_krw:
                rule_pass["F_LOC_SAT_CORE_TSMOM_IRP7030_FAIR_CGT"] = False
            if r_new_mingain["ending_krw"] <= floor_fair_krw:
                rule_pass["F_LOC_SAT_CORE_TSMOM_IRP7030_MIN_GAIN_FIRST"] = False
            tiers[lbl] = {
                "champ_64b9bc40_floor_krw": floor_krw,
                "champ_64b9bc40_fair_cgt_floor_krw": floor_fair_krw,
                "F_LOC_SAT_FIRST_IRP7030_PRO_RATA": r_old_rule,
                "F_LOC_SAT_FIRST_IRP7030_FAIR_CGT": r_old_fair,
                "F_LOC_SAT_CORE_TSMOM_IRP7030_PRO_RATA": r_new_prorata,
                "F_LOC_SAT_CORE_TSMOM_IRP7030_FAIR_CGT": r_new_fair,
                "F_LOC_SAT_CORE_TSMOM_IRP7030_MIN_GAIN_FIRST": r_new_mingain,
            }
        aftertax_screening[p_name] = {
            "weights": w_sl,
            "tiers": tiers,
            "beats_64b9bc40_all_3_tiers": rule_pass,
        }

    # Evaluate every pre-tax passing candidate with full Axis 4 winner check
    all_passing_sec4: List[str] = [
        p_name
        for p_name in passing_pretax
        if p_name in aftertax_screening and any(aftertax_screening[p_name]["beats_64b9bc40_all_3_tiers"].values())
    ]

    print("=== [6/6] Axis Verdicts & Output Artifact ===", flush=True)
    axis_verdicts = {
        "axis_1_tsmom_vixonly_vs_sma200": {
            "standalone_sma200": tsmom_ab["COND_LS_63_252_EMA05_SIGN_SMA200"]["metrics_1_5x_common"],
            "standalone_vixonly": tsmom_ab["COND_LS_63_252_EMA05_VIXONLY"]["metrics_1_5x_common"],
            "standalone_lf_63252_ema05": tsmom_ab["TSMOM_LF_63_252_EMA05"]["metrics_1_5x_common"],
            "standalone_dsr_vixonly_vs_sma200": tsmom_ab["COND_LS_63_252_EMA05_VIXONLY"]["dsr_vs_cond_ls_63_252_sma200"],
            "tri_40_15_45_champ": port_metrics["TRI_CHAMP_64B9BC40"],
            "tri_40_15_45_coreslsqp_vixonly": port_metrics["A1_TRI_40_15_45_CORESLSQP_VIXONLY"],
            "tri_40_15_45_coreslsqp_lf63252": port_metrics["A1_TRI_40_15_45_CORESLSQP_LF63252"],
            "passes_sec4_pretax_with_coreslsqp": port_metrics["A1_TRI_40_15_45_CORESLSQP_VIXONLY"]["passes_sec4_pretax"],
        },
        "axis_2a_core_base_parity": {
            "core_base_100": port_metrics["CORE_BASE_100"],
            "core_slsqp_100": port_metrics["CORE_SLSQP_100"],
            "tri_40_15_45_corebase_sma200": port_metrics["A2A_TRI_40_15_45_COREBASE_SMA200"],
            "tri_40_15_45_corebase_vixonly": port_metrics["A2A_TRI_40_15_45_COREBASE_VIXONLY"],
            "passes_sec4_pretax_corebase_sma200": port_metrics["A2A_TRI_40_15_45_COREBASE_SMA200"]["passes_sec4_pretax"],
            "passes_sec4_pretax_corebase_vixonly": port_metrics["A2A_TRI_40_15_45_COREBASE_VIXONLY"]["passes_sec4_pretax"],
        },
        "axis_2b_3way_budget_frontier_gate3": {
            lbl: port_metrics[lbl]
            for lbl in (
                "A2B_TRI_38_12_50_COREBASE_VIXONLY_CAP1000",
                "A2B_TRI_40_12_48_COREBASE_VIXONLY_CAP1041",
                "A2B_TRI_42_10_48_COREBASE_VIXONLY_CAP1041",
                "A2B_TRI_35_15_50_COREBASE_VIXONLY_CAP1000",
            )
        },
        "axis_3a_concentrated_k": {
            "winning_standalone_k": a3a_best_lbl,
            "cetpar_k12_passes": port_metrics["A3A_CETPAR_40_15_45_K12"]["passes_sec4_pretax"],
            "cetpar_k14_passes": port_metrics["A3A_CETPAR_40_15_45_K14"]["passes_sec4_pretax"],
            "cetpar_k16_passes": port_metrics["A3A_CETPAR_40_15_45_K16"]["passes_sec4_pretax"],
            "corebase_vixonly_k12_passes": port_metrics["A3A_TRI_40_15_45_COREBASE_VIXONLY_K12"]["passes_sec4_pretax"],
            "corebase_vixonly_k14_passes": port_metrics["A3A_TRI_40_15_45_COREBASE_VIXONLY_K14"]["passes_sec4_pretax"],
            "corebase_vixonly_k16_passes": port_metrics["A3A_TRI_40_15_45_COREBASE_VIXONLY_K16"]["passes_sec4_pretax"],
        },
        "axis_3b_vol_scaled_ref": {
            "winning_standalone_ref": a3b_best_lbl,
            "cetpar_ref30_passes": port_metrics["A3B_CETPAR_40_15_45_REF30"]["passes_sec4_pretax"],
            "cetpar_ref32_passes": port_metrics["A3B_CETPAR_40_15_45_REF32"]["passes_sec4_pretax"],
            "cetpar_ref35_passes": port_metrics["A3B_CETPAR_40_15_45_REF35"]["passes_sec4_pretax"],
            "corebase_vixonly_ref30_passes": port_metrics["A3B_TRI_40_15_45_COREBASE_VIXONLY_REF30"]["passes_sec4_pretax"],
            "corebase_vixonly_ref32_passes": port_metrics["A3B_TRI_40_15_45_COREBASE_VIXONLY_REF32"]["passes_sec4_pretax"],
            "corebase_vixonly_ref35_passes": port_metrics["A3B_TRI_40_15_45_COREBASE_VIXONLY_REF35"]["passes_sec4_pretax"],
        },
        "axis_4_aftertax_location": {
            k: v["beats_64b9bc40_all_3_tiers"] for k, v in aftertax_screening.items()
        },
    }

    payload: Dict[str, Any] = {
        "experiment": "UNIFIED_CHAMPION_AXES_AB_20270101",
        "baseline_reference": "64b9bc40 (TRI_40_15_45_CLS63252_EMA05_VOLSCALED_1111)",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "window": f"{idx[0].date()} ~ {idx[-1].date()} ({len(idx)} common bars)",
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "parity_verified": {
            "common_bars": len(idx),
            "tri_champ_64b9bc40": {
                "cagr_pct": ch64["cagr_pct"],
                "ann_vol_pct": ch64["ann_vol_pct"],
                "sharpe": ch64["sharpe"],
                "mdd_pct": ch64["mdd_pct"],
                "calmar": ch64["calmar"],
            },
            "aftertax_64b9bc40_ending_krw": {
                lbl: aftertax_screening["TRI_CHAMP_64B9BC40"]["tiers"][lbl]["F_LOC_SAT_FIRST_IRP7030_PRO_RATA"]["ending_krw"]
                for lbl in ("100m", "300m", "1b")
            },
            "aftertax_64b9bc40_fair_cgt_ending_krw": {
                lbl: aftertax_screening["TRI_CHAMP_64B9BC40"]["tiers"][lbl]["F_LOC_SAT_FIRST_IRP7030_FAIR_CGT"]["ending_krw"]
                for lbl in ("100m", "300m", "1b")
            },
        },
        "sec4_hurdles": {
            "cagr_gt_pct": CHAMP_64B9_CAGR,
            "sharpe_ge": CHAMP_64B9_SHARPE,
            "mdd_ge_pct": CHAMP_64B9_MDD,
            "dsr_vs_core_base_sig": True,
            "dsr_vs_old_tri_prob_gt": 0.85,
            "aftertax_ending_gt_krw": CHAMP_64B9_AFTERTAX_ENDING,
        },
        "tsmom_ab_1_5x": tsmom_ab,
        "satellite_ab_1_5x": satellite_ab,
        "portfolios_1_5x": port_metrics,
        "after_tax_20y_screening": aftertax_screening,
        "passing_pretax_sec4": passing_pretax,
        "passing_all_sec4": all_passing_sec4,
        "top_pretax_candidate": passing_pretax[0] if passing_pretax else "TRI_CHAMP_64B9BC40",
        "axis_verdicts": axis_verdicts,
        "elapsed_sec": round(time.monotonic() - t0, 2),
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[AXES_AB] PASSING_PRETAX={passing_pretax}", flush=True)
    print(f"[AXES_AB] PASSING_ALL_SEC4={all_passing_sec4}", flush=True)
    print(f"[AXES_AB] DONE in {payload['elapsed_sec']}s -> {OUT_JSON}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
