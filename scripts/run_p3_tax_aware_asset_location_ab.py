"""
scripts/run_p3_tax_aware_asset_location_ab.py — Priority 3 Precision After-Tax & Asset Location A/B.

Fixes Exp 5's drift confound by cleanly decomposing:
  1. Pure tax-wrapper alpha (`annual_rebalance_weights=True`, identical constant weights!)
  2. Annual 2.5M KRW Gain Harvesting alpha
  3. Same-year TLH (strictly capped at taxable gain; zero multi-year carryforward!)
  4. Annual statutory contribution caps (`ISA 20M/yr`, `IRP 9M/yr`) across 100M / 300M / 1B KRW tiers
  5. Domestic KRW CD91 cash-matching alpha

Outputs: benchmarks/p3_tax_aware_asset_location_ab.json
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.run_longterm_return_opt_ab import MARKETS_5, VOL_CAPS_35, _run_sat_with_telemetry
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    SAT_END,
    SAT_START_FULL,
    ResearchStockBacktester,
    _align_equity_returns_union,
    _build_core_backtester,
    _load_shared_stock_panel,
    _load_verified_core_configs,
)
from src.risk.asset_location_tax_optimizer import (
    SleeveTaxProfile,
    optimize_asset_location,
    simulate_after_tax_portfolio,
)

KRW_CD91_PATH = REPO_ROOT / "data" / "cache" / "historical_30yr" / "krw_cd91_fred.parquet"
OUT_JSON = BENCH_DIR / "p3_tax_aware_asset_location_ab.json"


def main() -> int:
    t0 = time.monotonic()
    print("\n=== PRIORITY 3: Precision Korean Tax-Aware, Gain Harvest, Same-Year TLH & Asset Location ===", flush=True)
    cfgs = _load_verified_core_configs()
    bt_core = _build_core_backtester(cfgs["KRW_TR_DYNLEV"], dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0)
    core_ret = pd.Series(bt_core.run_simulation().daily_returns).sort_index()
    core_ret.index = pd.to_datetime(core_ret.index)

    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    bt_sat = ResearchStockBacktester(
        pipeline=pipe, start_date=SAT_START_FULL, end_date=SAT_END, markets=MARKETS_5,
        initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
        top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
        regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
    )
    bt_sat._panel = panel
    tel = _run_sat_with_telemetry(bt_sat)
    sat_ret = tel["_net_ret"]
    cash_w = tel["_cash_w"].clip(0.0, 1.0)
    rf_used = tel["_rf_used"]

    kdf = pd.read_parquet(KRW_CD91_PATH)
    kdf["date_available"] = pd.to_datetime(kdf["date_available"])
    k_ser = pd.to_numeric(kdf.sort_values("date_available").set_index("date_available")["krw_cd91"], errors="coerce") / 100.0
    cd91_d = k_ser.clip(0.0, 0.30).reindex(sat_ret.index, method="ffill").fillna(0.025) / 252.0
    sat_cd91 = (sat_ret - cash_w * rf_used + cash_w * cd91_d).clip(lower=-0.95)

    _, c_al, s_al = _align_equity_returns_union(core_ret, sat_ret)
    _, _, s_cd_al = _align_equity_returns_union(core_ret, sat_cd91)
    core_ann = ((1.0 + c_al).groupby(c_al.index.year).prod() - 1.0).tolist()
    sat_ann = ((1.0 + s_al).groupby(s_al.index.year).prod() - 1.0).tolist()
    sat_cd_ann = ((1.0 + s_cd_al).groupby(s_cd_al.index.year).prod() - 1.0).tolist()

    # Sample optimal asset location plans across three capital tiers
    profiles = [
        SleeveTaxProfile("CORE_MULTI_ASSET", 0.60, 0.135, 0.45, expected_dividend_yield=0.015, prefers_direct_us=False, irp_eligible=True),
        SleeveTaxProfile("SAT_EQUITY_ALPHA", 0.40, 0.185, 0.75, expected_dividend_yield=0.010, prefers_direct_us=True, irp_eligible=False),
    ]
    location_plans = {
        f"cap_{int(cap/1e8)}eok": optimize_asset_location(profiles, cap, isa_capacity_krw=min(cap * 0.4, 100_000_000.0), irp_capacity_krw=min(cap * 0.25, 45_000_000.0)).__dict__
        for cap in (100_000_000.0, 300_000_000.0, 1_000_000_000.0)
    }

    sim_results: List[Dict[str, Any]] = []
    for cap_label, cap in (("100M_KRW", 100_000_000.0), ("300M_KRW", 300_000_000.0), ("1B_KRW", 1_000_000_000.0)):
        print(f"\n  [{cap_label} — BB_60_40 drift-free annual rebalance]", flush=True)
        for label, s_data, kw in [
            ("A_GENERAL_NAIVE", sat_ann, dict(mode="GENERAL_NAIVE", annual_rebalance_weights=True)),
            ("B_GEN_GAIN_HARVEST_2_5M", sat_ann, dict(mode="GENERAL_GAIN_HARVEST", annual_rebalance_weights=True)),
            ("C_GEN_GH_SAMEYR_TLH", sat_ann, dict(mode="GENERAL_GH_PLUS_SAMEYEAR_TLH", annual_rebalance_weights=True)),
            ("D_WRAPPER_REBAL_NO_CAP", sat_ann, dict(mode="WRAPPER_CONTROLLED", annual_rebalance_weights=True, enforce_contrib_caps=False)),
            ("E_WRAPPER_REBAL_CAPPED", sat_ann, dict(mode="WRAPPER_CONTROLLED", annual_rebalance_weights=True, enforce_contrib_caps=True)),
            ("F_WRAPPER_CAPPED_CD91", sat_cd_ann, dict(mode="WRAPPER_CONTROLLED", annual_rebalance_weights=True, enforce_contrib_caps=True)),
            ("G_EXP5_DRIFT_REF_CD91", sat_cd_ann, dict(mode="WRAPPER_CONTROLLED", annual_rebalance_weights=False, enforce_contrib_caps=False)),
        ]:
            r = simulate_after_tax_portfolio(
                {"core": core_ann, "sat": s_data},
                {"core": 0.60, "sat": 0.40},
                initial_capital_krw=cap,
                **kw,
            )
            r["capital_tier"] = cap_label
            r["scenario"] = label
            sim_results.append(r)
            print(
                f"    {label:24s} | CAGR {r['after_tax_cagr_pct']:5.2f}% | End {r['ending_krw']/1e8:6.2f}억 "
                f"| Tax {r['total_tax_paid_krw']/1e8:5.2f}억 | GH {r['gain_harvested_krw']/1e6:5.1f}M",
                flush=True,
            )

    out = {
        "experiment": "PRIORITY_3_PRECISION_AFTER_TAX_AND_ASSET_LOCATION",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "tax_assumptions": {
            "overseas_cap_gains_rate": 0.22,
            "overseas_annual_exemption_krw": 2_500_000,
            "multi_year_loss_carryforward": False,
            "isa_3y_tax_free_krw": 2_000_000,
            "isa_excess_rate": 0.099,
            "isa_annual_cap_krw": 20_000_000,
            "irp_annual_cap_krw": 9_000_000,
            "irp_exit_tax_rate": 0.044,
        },
        "asset_location_plans": location_plans,
        "simulations": sim_results,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
