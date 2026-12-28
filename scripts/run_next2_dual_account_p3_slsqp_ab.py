"""
scripts/run_next2_dual_account_p3_slsqp_ab.py — Item 2: Dual-Account Optimization (P3 Wrappers x SLSQP_TAX22).

Integrates Korean statutory tax wrappers (`ISA`: 20M/yr, 100M lifetime, 3y 2M free + 9.9%;
`IRP`: 9M/yr, 10yr=90M cap, 4.4% exit, legal 70% risky / 30% safe rule; `GENERAL_OVERSEAS`:
22% over 2.5M exemption, NO multi-year carryforward, annual 2.5M gain harvesting) with
`SAT_BASE` (`ENG65_BASECAT35_EMA05`) vs `SLSQP_TAX22_HARD10` (both RAW and VOL_MATCHED!)
across 100M / 300M / 1B KRW capital tiers (`2006-01 ~ 2026-08`, `1.5x` cost stress).

Tests:
  - `A_SINGLE_GEN_BASE`       : 100% General Overseas, uniform `SAT_BASE`
  - `B_SINGLE_GEN_SLSQP`      : 100% General Overseas, uniform `SLSQP_TAX22_HARD10`
  - `C_UNIFORM_WRAP_BASE`     : IRP+ISA+GEN pro-rata `BB_60_40`, uniform `SAT_BASE` (naive P3)
  - `D_UNIFORM_WRAP_SLSQP`    : IRP+ISA+GEN pro-rata `BB_60_40`, uniform `SLSQP_TAX22_HARD10`
  - `E_DUAL_BASE_WRAP_SLSQP_GEN`: Tax-theory split — `SAT_BASE` in wrappers, `HARD10` in taxable
  - `F_LOC_SAT_FIRST_IRP7030` : True Asset Location — highest-return/tax-drag `SAT` fills ISA &
                                IRP risky bucket (70% cap; 30% IRP forced to Core/Bond!), `CORE` spills to taxable
  - `G_LOC_SAT_BASE_IRP7030`  : Same Asset Location using `SAT_BASE` in wrappers + `HARD10` in taxable
  Plus: `VOL_MATCHED_HARD10` sensitivity, `REALIZATION_RATIO` stress (`TurnMap 0.80/0.35` vs `Cons 0.65/0.50`),
  and `-2%p/yr` survivorship haircut check.

Outputs: benchmarks/next2_dual_account_p3_slsqp_ab.json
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
    _run_sat_with_telemetry,
)
from scripts.run_nextgen_exp6_combo_ablation import (
    ControlledComboBacktester,
    OOS_EXP1_PATH,
    _build_lf_tsmom_from_helper,
)
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    SAT_END,
    SAT_START_FULL,
    _build_core_backtester,
    _load_shared_stock_panel,
    _load_verified_core_configs,
)
from scripts.run_slsqp_tax22_loso_and_aftertax import AuditedSLSQPBacktester
from src.risk.asset_location_tax_optimizer import (
    IRP_ANNUAL_CONTRIB_CAP_KRW,
    IRP_EXIT_TAX_RATE,
    ISA_ANNUAL_CONTRIB_CAP_KRW,
    ISA_EXCESS_TAX_RATE,
    ISA_LIFETIME_CONTRIB_CAP_KRW,
    ISA_TAX_FREE_KRW,
    OVERSEAS_EXEMPTION_KRW,
    OVERSEAS_TAX_RATE,
)
from src.risk.barbell_drift_trim import smooth_score_panel_ema

OUT_JSON = BENCH_DIR / "next2_dual_account_p3_slsqp_ab.json"
DOMESTIC_ETF_TAX_RATE = 0.154


def _to_annual(ret_d: pd.Series) -> pd.Series:
    r = ret_d.dropna().sort_index()
    return (1.0 + r).groupby(r.index.year).prod() - 1.0


def _sim_dual_account(
    core_ann: List[float],
    sat_base_ann: List[float],
    sat_slsqp_ann: List[float],
    *,
    initial_capital_krw: float,
    strategy: str,
    target_sat_w: float = 0.40,
    real_core: float = 0.30,
    real_base: float = 0.80,
    real_slsqp: float = 0.35,
    rebal_cost_bps_rt: float = 15.0,
    gain_harvest_bps_rt: float = 16.0,
    sat_haircut_ann: float = 0.0,
) -> Dict[str, Any]:
    """Simulate exact Korean multi-account tax & statutory cap compounding (drift-controlled total weights)."""
    n_years = min(len(core_ann), len(sat_base_ann), len(sat_slsqp_ann))
    cap = float(initial_capital_krw)
    c_arr = [float(x) for x in core_ann[:n_years]]
    b_arr = [float(x) - sat_haircut_ann for x in sat_base_ann[:n_years]]
    h_arr = [float(x) - sat_haircut_ann for x in sat_slsqp_ann[:n_years]]

    tax_paid = 0.0
    fric_paid = 0.0
    gh_used = 0.0

    # Determine per-account starting balances
    use_wrappers = strategy not in ("A_SINGLE_GEN_BASE", "B_SINGLE_GEN_SLSQP")
    if use_wrappers:
        irp_val = min(cap * 0.15, IRP_ANNUAL_CONTRIB_CAP_KRW)
        isa_val = min(cap * 0.35, ISA_ANNUAL_CONTRIB_CAP_KRW)
        irp_yrs = 1
        isa_cum = isa_val
    else:
        irp_val = 0.0
        isa_val = 0.0
        irp_yrs = 10
        isa_cum = ISA_LIFETIME_CONTRIB_CAP_KRW

    gen_val = max(0.0, cap - irp_val - isa_val)
    gen_basis = gen_val
    isa_basis = isa_val

    for t in range(n_years):
        # 1. Annual migration from General into tax-advantaged wrappers within statutory caps
        extra_mig_realized = 0.0
        if use_wrappers and t > 0 and gen_val > 0.0:
            if irp_yrs < 10:
                mig = min(gen_val, IRP_ANNUAL_CONTRIB_CAP_KRW)
                gr = max(0.0, (gen_val - gen_basis) / max(1.0, gen_val))
                extra_mig_realized += mig * gr
                gen_val -= mig
                gen_basis = max(0.0, gen_basis - mig * (1.0 - gr))
                irp_val += mig
                irp_yrs += 1
            isa_room = max(0.0, min(ISA_ANNUAL_CONTRIB_CAP_KRW, ISA_LIFETIME_CONTRIB_CAP_KRW - isa_cum))
            if isa_room > 0.0 and gen_val > 0.0:
                mig = min(gen_val, isa_room)
                gr = max(0.0, (gen_val - gen_basis) / max(1.0, gen_val))
                extra_mig_realized += mig * gr
                gen_val -= mig
                gen_basis = max(0.0, gen_basis - mig * (1.0 - gr))
                isa_val += mig
                isa_basis += mig
                isa_cum += mig

        tot_pre = irp_val + isa_val + gen_val
        desired_sat = tot_pre * target_sat_w

        # 2. Assign total-portfolio Core vs SAT sleeves across accounts
        if strategy == "A_SINGLE_GEN_BASE":
            irp_c = irp_s = isa_c = isa_s = 0.0
            gen_c, gen_s = gen_val * (1.0 - target_sat_w), gen_val * target_sat_w
            r_wrap_sat, r_gen_sat = b_arr[t], b_arr[t]
            real_gen_sat = real_base
        elif strategy == "B_SINGLE_GEN_SLSQP":
            irp_c = irp_s = isa_c = isa_s = 0.0
            gen_c, gen_s = gen_val * (1.0 - target_sat_w), gen_val * target_sat_w
            r_wrap_sat, r_gen_sat = h_arr[t], h_arr[t]
            real_gen_sat = real_slsqp
        elif strategy == "C_UNIFORM_WRAP_BASE":
            irp_c, irp_s = irp_val * (1.0 - target_sat_w), irp_val * target_sat_w
            isa_c, isa_s = isa_val * (1.0 - target_sat_w), isa_val * target_sat_w
            gen_c, gen_s = gen_val * (1.0 - target_sat_w), gen_val * target_sat_w
            r_wrap_sat, r_gen_sat = b_arr[t], b_arr[t]
            real_gen_sat = real_base
        elif strategy == "D_UNIFORM_WRAP_SLSQP":
            irp_c, irp_s = irp_val * (1.0 - target_sat_w), irp_val * target_sat_w
            isa_c, isa_s = isa_val * (1.0 - target_sat_w), isa_val * target_sat_w
            gen_c, gen_s = gen_val * (1.0 - target_sat_w), gen_val * target_sat_w
            r_wrap_sat, r_gen_sat = h_arr[t], h_arr[t]
            real_gen_sat = real_slsqp
        elif strategy == "E_DUAL_BASE_WRAP_SLSQP_GEN":
            irp_c, irp_s = irp_val * (1.0 - target_sat_w), irp_val * target_sat_w
            isa_c, isa_s = isa_val * (1.0 - target_sat_w), isa_val * target_sat_w
            gen_c, gen_s = gen_val * (1.0 - target_sat_w), gen_val * target_sat_w
            r_wrap_sat, r_gen_sat = b_arr[t], h_arr[t]
            real_gen_sat = real_slsqp
        elif strategy in ("F_LOC_SAT_FIRST_IRP7030", "G_LOC_SAT_BASE_IRP7030"):
            # True Asset Location: keep TOTAL portfolio weights exactly (1-target_sat_w) Core / target_sat_w SAT,
            # while filling ISA (100% eligible) & IRP (legal 70% risky cap, 30% forced Core!) with SAT FIRST!
            irp_s = min(desired_sat, irp_val * 0.70)
            irp_c = irp_val - irp_s
            rem_sat = max(0.0, desired_sat - irp_s)
            isa_s = min(rem_sat, isa_val)
            isa_c = isa_val - isa_s
            rem_sat = max(0.0, rem_sat - isa_s)
            gen_s = min(rem_sat, gen_val)
            gen_c = max(0.0, gen_val - gen_s)
            r_wrap_sat = h_arr[t] if strategy == "F_LOC_SAT_FIRST_IRP7030" else b_arr[t]
            r_gen_sat = h_arr[t]
            real_gen_sat = real_slsqp
        else:
            raise ValueError(f"Unknown strategy: {strategy}")

        # 3. Apply annual returns (with small annual cross-sleeve rebalance friction ~ drift)
        rc_reb = rebal_cost_bps_rt / 10_000.0
        # Approximate portfolio annual cross-sleeve turnover (Core vs SAT drift ~ |r_c - r_s| * w*(1-w))
        ann_reb_drag = abs(c_arr[t] - r_gen_sat) * target_sat_w * (1.0 - target_sat_w) * 2.0 * rc_reb

        irp_end = irp_c * (1.0 + c_arr[t]) + irp_s * (1.0 + r_wrap_sat)
        isa_end = isa_c * (1.0 + c_arr[t]) + isa_s * (1.0 + r_wrap_sat)
        gen_gain_c = gen_c * c_arr[t]
        gen_gain_s = gen_s * r_gen_sat
        gen_end = gen_val + gen_gain_c + gen_gain_s

        fric_yr = (irp_end + isa_end + gen_end) * ann_reb_drag
        irp_val = max(0.0, irp_end * (1.0 - ann_reb_drag))
        isa_val = max(0.0, isa_end * (1.0 - ann_reb_drag))
        gen_val = max(0.0, gen_end * (1.0 - ann_reb_drag))
        fric_paid += fric_yr

        # 4. ISA 3-year settlement (2M free, 9.9% excess)
        if use_wrappers and (t + 1) % 3 == 0:
            ig = max(0.0, isa_val - isa_basis)
            itax = max(0.0, ig - ISA_TAX_FREE_KRW) * ISA_EXCESS_TAX_RATE
            isa_val -= itax
            tax_paid += itax
            isa_basis = isa_val

        # 5. General account taxation: Core (domestic ETF 15.4% realized proxy? Here overseas/KRX blended at 22% w/ 2.5M exemption)
        # Note: treat gen_c as domestic ETF (15.4% on realized gain) only in Location strategies for honesty?
        # Keep uniform OVERSEAS 22% on SAT & CORE in all strategies for apples-to-apples tax comparability!
        gen_unr = max(0.0, gen_val - gen_basis)
        gen_real_core = max(0.0, gen_gain_c) * real_core
        gen_real_sat = max(0.0, gen_gain_s) * real_gen_sat
        gen_real_tot = min(gen_unr, gen_real_core + gen_real_sat) + extra_mig_realized
        if gen_real_tot > 0.0:
            gtax = max(0.0, gen_real_tot - OVERSEAS_EXEMPTION_KRW) * OVERSEAS_TAX_RATE
            gen_val = max(0.0, gen_val - gtax)
            tax_paid += gtax
            gen_basis += max(0.0, min(gen_unr, gen_real_tot - gtax))

        # Deliberate annual 2.5M free gain harvesting inside General account
        rem_ex = max(0.0, OVERSEAS_EXEMPTION_KRW - gen_real_tot)
        rem_unr = max(0.0, gen_val - gen_basis)
        if rem_ex > 0.0 and rem_unr > 0.0:
            step = min(rem_ex, rem_unr)
            notional = min(gen_val, step / max(0.20, min(0.95, rem_unr / max(1.0, gen_val))))
            gh_cost = notional * (gain_harvest_bps_rt / 10_000.0)
            if step * OVERSEAS_TAX_RATE > gh_cost:
                gen_val -= gh_cost
                fric_paid += gh_cost
                gen_basis += step
                gh_used += step

    # Terminal liquidation taxes
    isa_fin = max(0.0, max(0.0, isa_val - isa_basis) - ISA_TAX_FREE_KRW) * ISA_EXCESS_TAX_RATE if use_wrappers else 0.0
    irp_fin = max(0.0, irp_val) * IRP_EXIT_TAX_RATE if use_wrappers else 0.0
    gen_fin = max(0.0, max(0.0, gen_val - gen_basis) - OVERSEAS_EXEMPTION_KRW) * OVERSEAS_TAX_RATE
    tax_paid += isa_fin + irp_fin + gen_fin
    end_val = (isa_val - isa_fin) + (irp_val - irp_fin) + (gen_val - gen_fin)
    cagr = (max(1.0, end_val) / cap) ** (1.0 / n_years) - 1.0
    return {
        "strategy": strategy,
        "years": n_years,
        "ending_eok": round(end_val / 1e8, 2),
        "after_tax_cagr_pct": round(cagr * 100.0, 2) if math.isfinite(cagr) else -100.0,
        "tax_paid_eok": round(tax_paid / 1e8, 2),
        "friction_eok": round(fric_paid / 1e8, 3),
        "gh_used_m": round(gh_used / 1e6, 1),
    }


def main() -> int:
    t0 = time.monotonic()
    print("\n=== ITEM 2: DUAL-ACCOUNT OPTIMIZATION (P3 WRAPPERS x SLSQP_TAX22, 1.5x COST) ===", flush=True)
    cfgs = _load_verified_core_configs()
    bt_core = _build_core_backtester(cfgs["KRW_TR_DYNLEV"], dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0, total_friction_multiplier=1.5)
    core_15 = pd.Series(bt_core.run_simulation().daily_returns).sort_index()
    core_15.index = pd.to_datetime(core_15.index)
    lf_15 = _build_lf_tsmom_from_helper(core_15.index, cost_mult=1.5)

    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    oos = pd.read_parquet(OOS_EXP1_PATH)
    oos["date"] = pd.to_datetime(oos["date"])
    oos["z_base20_ema05_ssot"] = smooth_score_panel_ema(oos, "z_base20", alpha=0.50)
    dts_ema, mps_ema = _build_score_map(oos, "z_base20_ema05_ssot")
    sc: Dict[str, Any] = {}
    ec: Dict[pd.Timestamp, Dict[str, float]] = {}

    kw = dict(
        pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
        initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
        top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
        regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
        force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35,
        krx_mode="none", krx_weight=0.0, engine_score_cache=ec, shared_cache=sc,
    )
    bt_b = ControlledComboBacktester(**kw)
    bt_b._panel = panel
    tel_b = _run_sat_with_telemetry(bt_b, start_date=OOS_START, end_date=SAT_END)
    bt_h = AuditedSLSQPBacktester(**kw, slsqp_cost_scale=1.0, slsqp_tax_rate=0.22, cap_mode="strict_hard10")
    bt_h._panel = panel
    tel_h = _run_sat_with_telemetry(bt_h, start_date=OOS_START, end_date=SAT_END)

    rb = tel_b["_r15"]
    rh = tel_h["_r15"]
    rf_d = tel_b["_rf_used"]
    # Also construct exact Vol-Matched HARD10 (`ann_vol` == `SAT_BASE`)
    vol_b = float(rb.std(ddof=1) * np.sqrt(252.0))
    vol_h = float(rh.std(ddof=1) * np.sqrt(252.0))
    vol_scale = vol_b / max(1e-6, vol_h)
    rf_al = rf_d.reindex(rh.index).ffill().fillna(0.02 / 252.0)
    rh_vm = (rf_al + vol_scale * (rh - rf_al)).clip(lower=-0.95)

    # Align common dates across Core, LF, SAT (2006-01 ~ 2026-08)
    idx = core_15.index.intersection(lf_15.index).intersection(rb.index).intersection(rh.index)
    # Build defensive composite Core+LF (50/15 normalized for TRI_50_15_35)
    core_def_tri = (0.50 * core_15.loc[idx] + 0.15 * lf_15.loc[idx]) / 0.65
    core_ann_bb = _to_annual(core_15.loc[idx]).tolist()
    core_ann_tri = _to_annual(core_def_tri).tolist()
    sat_b_ann = _to_annual(rb.loc[idx]).tolist()
    sat_h_ann = _to_annual(rh.loc[idx]).tolist()
    sat_vm_ann = _to_annual(rh_vm.loc[idx]).tolist()

    strategies = (
        "A_SINGLE_GEN_BASE",
        "B_SINGLE_GEN_SLSQP",
        "C_UNIFORM_WRAP_BASE",
        "D_UNIFORM_WRAP_SLSQP",
        "E_DUAL_BASE_WRAP_SLSQP_GEN",
        "F_LOC_SAT_FIRST_IRP7030",
        "G_LOC_SAT_BASE_IRP7030",
    )

    all_tables: Dict[str, Any] = {}
    for suite_name, c_ann, s_h, w_sat, r_base, r_slsqp, hc in [
        ("BB6040_RAW_TURNMAP", core_ann_bb, sat_h_ann, 0.40, 0.80, 0.35, 0.0),
        ("BB6040_VOLMATCH_TURNMAP", core_ann_bb, sat_vm_ann, 0.40, 0.80, 0.35, 0.0),
        ("BB6040_VOLMATCH_CONSERVATIVE", core_ann_bb, sat_vm_ann, 0.40, 0.65, 0.50, 0.0),
        ("BB6040_VOLMATCH_HAIRCUT2PP", core_ann_bb, sat_vm_ann, 0.40, 0.80, 0.35, 0.02),
        ("TRI501535_VOLMATCH_TURNMAP", core_ann_tri, sat_vm_ann, 0.35, 0.80, 0.35, 0.0),
    ]:
        print(f"\n  [{suite_name}]", flush=True)
        suite_out: Dict[str, List[Dict[str, Any]]] = {}
        for cap_lbl, cap_v in (("100M", 100_000_000.0), ("300M", 300_000_000.0), ("1B", 1_000_000_000.0)):
            rows = []
            for st in strategies:
                r = _sim_dual_account(
                    c_ann, sat_b_ann, s_h,
                    initial_capital_krw=cap_v, strategy=st, target_sat_w=w_sat,
                    real_core=0.30, real_base=r_base, real_slsqp=r_slsqp, sat_haircut_ann=hc,
                )
                rows.append(r)
            suite_out[cap_lbl] = rows
            base_cagr = rows[0]["after_tax_cagr_pct"]
            best = max(rows, key=lambda x: x["after_tax_cagr_pct"])
            print(
                f"    {cap_lbl:4s} | A:{rows[0]['after_tax_cagr_pct']:5.2f}%({rows[0]['ending_eok']:5.2f}억) "
                f"B:{rows[1]['after_tax_cagr_pct']:5.2f}% C:{rows[2]['after_tax_cagr_pct']:5.2f}% "
                f"D:{rows[3]['after_tax_cagr_pct']:5.2f}% E:{rows[4]['after_tax_cagr_pct']:5.2f}% "
                f"F:{rows[5]['after_tax_cagr_pct']:5.2f}%({rows[5]['ending_eok']:5.2f}억) "
                f"G:{rows[6]['after_tax_cagr_pct']:5.2f}% | Best={best['strategy']} (+{best['after_tax_cagr_pct']-base_cagr:.2f}%p)",
                flush=True,
            )
        all_tables[suite_name] = suite_out

    out = {
        "experiment": "NEXT2_DUAL_ACCOUNT_P3_WRAPPERS_X_SLSQP_TAX22",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "window": f"{idx.min().date()} ~ {idx.max().date()} ({len(core_ann_bb)} yrs)",
        "vol_match_scale": round(vol_scale, 4),
        "tax_assumptions": {
            "overseas_rate": OVERSEAS_TAX_RATE,
            "domestic_etf_rate_note": DOMESTIC_ETF_TAX_RATE,
            "exemption_krw": OVERSEAS_EXEMPTION_KRW,
            "isa_annual_cap_krw": ISA_ANNUAL_CONTRIB_CAP_KRW,
            "isa_lifetime_cap_krw": ISA_LIFETIME_CONTRIB_CAP_KRW,
            "isa_3y_free_krw": ISA_TAX_FREE_KRW,
            "isa_excess_rate": ISA_EXCESS_TAX_RATE,
            "irp_annual_cap_krw": IRP_ANNUAL_CONTRIB_CAP_KRW,
            "irp_max_risky_share": 0.70,
            "irp_exit_tax_rate": IRP_EXIT_TAX_RATE,
        },
        "tables": all_tables,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
