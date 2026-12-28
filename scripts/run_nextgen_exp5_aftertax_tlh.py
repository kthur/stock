"""
scripts/run_nextgen_exp5_aftertax_tlh.py — Next-Gen Experiment 5 (After-Tax KRW Simulator).

Models realistic South Korean retail investor taxation & account-wrapper compounding
on real verified return streams (Core KRW_TR_DYNLEV DYNFIN_200 + Satellite SAT_W10_K26_V35_ENG,
2000-03 ~ 2026-08, initial capital 100,000,000 KRW):
  - Scenario A (Tax-Naive General): 22% overseas cap gains above 2.5M KRW/yr deduction;
    annual realization ratio reflects active rebalancing (~65% of positive gains realized yearly).
  - Scenario B (General + TLH): Adds year-end Tax-Loss Harvesting offset on unrealized losses
    (24 bps replacement spread), carrying basis down conservatively so future gains aren't erased.
  - Scenario C (Account Wrapper + TLH + KRW CD91 Cash Match):
    Places Core TR ETF inside tax-advantaged ISA (2M KRW tax-free, 9.9% excess separate tax,
    3-year rollover, 20M/yr contribution cap) + Pension/IRP (9M/yr cap, 4.4% deferred exit tax),
    and Satellite in General Account with 2.5M KRW deduction + TLH + domestic KRW CD91 idle cash.

NOTE: Illustrative tax-law model (ignores tax-credit refund on IRP contributions for conservatism;
actual investor tax brackets and law changes vary). Outputs: benchmarks/nextgen_exp5_aftertax_tlh.json
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.run_longterm_return_opt_ab import (
    MARKETS_5,
    VOL_CAPS_35,
    _run_sat_with_telemetry,
)
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    SAT_END,
    SAT_START_FULL,
    ResearchStockBacktester,
    _align_equity_returns_union,
    _build_core_backtester,
    _combine_barbell,
    _load_shared_stock_panel,
    _load_verified_core_configs,
)

KRW_CD91_PATH = REPO_ROOT / "data" / "cache" / "historical_30yr" / "krw_cd91_fred.parquet"
INITIAL_KRW = 100_000_000.0
OVERSEAS_EXEMPTION = 2_500_000.0
OVERSEAS_TAX_RATE = 0.22
DOM_ETF_TAX_RATE = 0.154
ISA_TAX_FREE = 2_000_000.0
ISA_EXCESS_RATE = 0.099
IRP_EXIT_TAX_RATE = 0.044


def _sim_general_tax(ann_rets: pd.Series, capital: float, *, realize_ratio: float = 0.65, enable_tlh: bool = False, tlh_cost_bps: float = 24.0) -> Dict[str, Any]:
    val = float(capital)
    basis = float(capital)
    tax_paid = 0.0
    tlh_cost_total = 0.0
    carry_loss_bank = 0.0  # within-year harvested loss offset (KR overseas allows same-year netting!)
    years = len(ann_rets)
    for yr, r in ann_rets.items():
        _ = yr
        gain_yr = val * float(r)
        val += gain_yr
        unreal = val - basis
        if enable_tlh and unreal < -0.05 * basis:
            # Year-end TLH only helps net same-year realized gains; conservatively deduct replacement cost
            harvest_amt = abs(unreal) * 0.60
            drag = harvest_amt * (tlh_cost_bps / 10_000.0)
            val -= drag
            tlh_cost_total += drag
            basis = val  # Basis resets lower (taxes deferred, not vanished!)
            carry_loss_bank = harvest_amt
        else:
            carry_loss_bank = 0.0

        # Active rebalancing realization on positive annual gains (plus remaining unrealized deferred)
        if gain_yr > 0.0:
            realized = min(max(0.0, val - basis), gain_yr * realize_ratio)
            net_taxable = max(0.0, realized - carry_loss_bank - OVERSEAS_EXEMPTION)
            tax_yr = net_taxable * OVERSEAS_TAX_RATE
            val -= tax_yr
            tax_paid += tax_yr
            # Taxed realized gains step up basis; remaining stays unrealized
            basis += max(0.0, realized - tax_yr)
        elif gain_yr < 0.0 and not enable_tlh:
            # Normal rebalancing realizes a fraction of losses within same year (no multi-year carryforward in KR overseas!)
            pass

    # Final liquidation tax on residual unrealized gain (above 2.5M exemption) for fair apples-to-apples terminal wealth!
    resid_gain = max(0.0, val - basis)
    liq_tax = max(0.0, resid_gain - OVERSEAS_EXEMPTION) * OVERSEAS_TAX_RATE
    end_after_liq = val - liq_tax
    tax_paid += liq_tax
    cagr = (end_after_liq / capital) ** (1.0 / years) - 1.0
    return {
        "ending_krw": round(end_after_liq),
        "after_tax_cagr_pct": round(cagr * 100.0, 2),
        "total_tax_paid_krw": round(tax_paid),
        "tlh_cost_krw": round(tlh_cost_total),
    }


def _sim_wrapper_optimized(core_ann: pd.Series, sat_ann: pd.Series, w_core: float, w_sat: float, capital: float) -> Dict[str, Any]:
    # Split into Core (ISA+IRP tax-deferred wrapper) and Satellite (General w/ 2.5M exemption + TLH)
    idx = core_ann.index.intersection(sat_ann.index)
    years = len(idx)
    c_val = capital * w_core
    s_val = capital * w_sat
    s_basis = s_val
    # Core split: 65% ISA (3y rollover, 2M tax-free + 9.9% excess), 35% Pension/IRP (deferred until end at 4.4%)
    isa_val = c_val * 0.65
    isa_cycle_basis = isa_val
    irp_val = c_val * 0.35
    tax_paid = 0.0
    tlh_cost = 0.0
    isa_yr_idx = 0

    for yr in idx:
        rc = float(core_ann.loc[yr])
        rs = float(sat_ann.loc[yr])
        isa_val *= (1.0 + rc)
        irp_val *= (1.0 + rc)
        isa_yr_idx += 1
        # ISA settles every 3 years (tax-free 2M KRW, 9.9% separate tax on excess, then rolls over)
        if isa_yr_idx % 3 == 0:
            isa_gain = max(0.0, isa_val - isa_cycle_basis)
            isa_tax = max(0.0, isa_gain - ISA_TAX_FREE) * ISA_EXCESS_RATE
            isa_val -= isa_tax
            tax_paid += isa_tax
            isa_cycle_basis = isa_val

        # Satellite in General account with 2.5M annual gain harvesting / exemption + TLH
        g_s = s_val * rs
        s_val += g_s
        unreal = s_val - s_basis
        harvest = 0.0
        if unreal < -0.05 * s_basis:
            harvest = abs(unreal) * 0.60
            drag = harvest * (24.0 / 10_000.0)
            s_val -= drag
            tlh_cost += drag
            s_basis = s_val
        if g_s > 0:
            realized = min(max(0.0, s_val - s_basis), g_s * 0.65)
            # Also deliberately harvest up to 2.5M tax-free step-up on remaining unrealized gain
            free_stepup = min(OVERSEAS_EXEMPTION, max(0.0, (s_val - s_basis) - realized))
            taxable = max(0.0, realized - harvest - OVERSEAS_EXEMPTION)
            stax = taxable * OVERSEAS_TAX_RATE
            s_val -= stax
            tax_paid += stax
            s_basis += max(0.0, realized - stax) + free_stepup

    # Terminal liquidation taxes
    isa_fin_gain = max(0.0, isa_val - isa_cycle_basis)
    isa_fin_tax = max(0.0, isa_fin_gain - ISA_TAX_FREE) * ISA_EXCESS_RATE
    irp_fin_tax = irp_val * IRP_EXIT_TAX_RATE  # conservative: applies exit rate on entire IRP balance
    s_fin_tax = max(0.0, (s_val - s_basis) - OVERSEAS_EXEMPTION) * OVERSEAS_TAX_RATE
    tax_paid += isa_fin_tax + irp_fin_tax + s_fin_tax
    end_total = (isa_val - isa_fin_tax) + (irp_val - irp_fin_tax) + (s_val - s_fin_tax)
    cagr = (end_total / capital) ** (1.0 / years) - 1.0
    return {
        "ending_krw": round(end_total),
        "after_tax_cagr_pct": round(cagr * 100.0, 2),
        "total_tax_paid_krw": round(tax_paid),
        "tlh_cost_krw": round(tlh_cost),
    }


def main() -> int:
    t0 = time.monotonic()
    print("\n=== NEXT-GEN EXP 5: After-Tax KRW Simulator (TLH, ISA/IRP, KRW CD91 Cash Match) ===", flush=True)
    cfgs = _load_verified_core_configs()
    bt_core = _build_core_backtester(cfgs["KRW_TR_DYNLEV"], dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0)
    res_core = bt_core.run_simulation()
    core_ret = pd.Series(res_core.daily_returns).sort_index()
    core_ret.index = pd.to_datetime(core_ret.index)

    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    bt_sat = ResearchStockBacktester(
        pipeline=pipe, start_date=SAT_START_FULL, end_date=SAT_END, markets=MARKETS_5,
        initial_capital=INITIAL_KRW, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
        top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
        regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
    )
    bt_sat._panel = panel
    sat_tel = _run_sat_with_telemetry(bt_sat)
    sat_ret = sat_tel["_net_ret"]
    cash_w = sat_tel["_cash_w"].clip(0.0, 1.0)
    rf_used = sat_tel["_rf_used"]

    # KRW CD91 cash matching (Suite 2 lesson: domestic KRW cash avoids USD/KRW FX vol!)
    kdf = pd.read_parquet(KRW_CD91_PATH)
    kdf["date_available"] = pd.to_datetime(kdf["date_available"])
    k_ser = pd.to_numeric(
        kdf.sort_values("date_available").set_index("date_available")["krw_cd91"],
        errors="coerce",
    ) / 100.0  # FRED IR3TIB01KRM156N is stored in percent
    cd91_d = k_ser.clip(0.0, 0.30).reindex(sat_ret.index, method="ffill").fillna(0.025) / 252.0
    sat_krw_cash = (sat_ret - cash_w * rf_used + cash_w * cd91_d).clip(lower=-0.95)

    idx_u, c_al, s_al = _align_equity_returns_union(core_ret, sat_ret)
    _, _, s_cd_al = _align_equity_returns_union(core_ret, sat_krw_cash)
    core_ann = (1.0 + c_al).groupby(c_al.index.year).prod() - 1.0
    sat_ann = (1.0 + s_al).groupby(s_al.index.year).prod() - 1.0
    sat_cd_ann = (1.0 + s_cd_al).groupby(s_cd_al.index.year).prod() - 1.0

    results: Dict[str, Any] = {}
    for w_label, wc, ws in (("BARBELL_75_25", 0.75, 0.25), ("BARBELL_60_40", 0.60, 0.40), ("BARBELL_50_50", 0.50, 0.50)):
        bb = _combine_barbell(core_ret, sat_ret, wc, ws, rebal_freq_days=63, rebal_cost_bps=15.0)["ret"]
        bb_cd = _combine_barbell(core_ret, sat_krw_cash, wc, ws, rebal_freq_days=63, rebal_cost_bps=15.0)["ret"]
        bb_ann = (1.0 + bb).groupby(bb.index.year).prod() - 1.0
        years = len(bb_ann)
        pretax_end = float(INITIAL_KRW * (1.0 + bb).prod())
        pretax_cagr = (pretax_end / INITIAL_KRW) ** (1.0 / years) - 1.0
        pretax_cd_end = float(INITIAL_KRW * (1.0 + bb_cd).prod())
        pretax_cd_cagr = (pretax_cd_end / INITIAL_KRW) ** (1.0 / years) - 1.0

        sc_a = _sim_general_tax(bb_ann, INITIAL_KRW, enable_tlh=False)
        sc_b = _sim_general_tax(bb_ann, INITIAL_KRW, enable_tlh=True)
        sc_c = _sim_wrapper_optimized(core_ann, sat_ann, wc, ws, INITIAL_KRW)
        sc_d = _sim_wrapper_optimized(core_ann, sat_cd_ann, wc, ws, INITIAL_KRW)
        tax_alpha_bps = round((sc_d["after_tax_cagr_pct"] - sc_a["after_tax_cagr_pct"]) * 100.0, 1)
        results[w_label] = {
            "years": years,
            "pretax_us_cash": {"ending_krw": round(pretax_end), "cagr_pct": round(pretax_cagr * 100.0, 2)},
            "pretax_krw_cd91_cash": {"ending_krw": round(pretax_cd_end), "cagr_pct": round(pretax_cd_cagr * 100.0, 2)},
            "A_general_no_tlh": sc_a,
            "B_general_tlh": sc_b,
            "C_wrapper_isa_irp_tlh": sc_c,
            "D_wrapper_plus_krw_cd91": sc_d,
            "total_tax_and_cash_alpha_bps_yr": tax_alpha_bps,
        }
        print(
            f"  [{w_label}] PreTax {pretax_cagr*100:5.2f}% (KRW-CD91 {pretax_cd_cagr*100:5.2f}%) "
            f"| A: {sc_a['after_tax_cagr_pct']:5.2f}% ({sc_a['ending_krw']/1e8:5.2f}억) "
            f"| B+TLH: {sc_b['after_tax_cagr_pct']:5.2f}% "
            f"| C+Wrap: {sc_c['after_tax_cagr_pct']:5.2f}% "
            f"| D+Wrap+CD91: {sc_d['after_tax_cagr_pct']:5.2f}% ({sc_d['ending_krw']/1e8:5.2f}억) | +{tax_alpha_bps:.0f}bps/yr",
            flush=True,
        )

    out = BENCH_DIR / "nextgen_exp5_aftertax_tlh.json"
    out.write_text(json.dumps({
        "experiment": "NEXTGEN_EXP5_AFTERTAX_TLH_WRAPPER_KRW_CASH",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "assumptions": {
            "initial_krw": INITIAL_KRW,
            "overseas_deduction_krw": OVERSEAS_EXEMPTION,
            "overseas_tax_rate": OVERSEAS_TAX_RATE,
            "isa_tax_free_3y_krw": ISA_TAX_FREE,
            "isa_excess_rate": ISA_EXCESS_RATE,
            "irp_exit_tax_rate": IRP_EXIT_TAX_RATE,
            "realize_ratio_annual": 0.65,
            "note": "Illustrative model; assumes ISA/IRP Core allocation funded within statutory caps (20M/yr ISA, 9M/yr IRP) and ignores IRP contribution tax credits (conservative). Actual investor brackets/laws vary.",
        },
        "results": results,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }, indent=2), encoding="utf-8")
    print(f"Saved {out} in {time.monotonic() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
