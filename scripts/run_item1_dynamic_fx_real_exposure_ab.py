"""
scripts/run_item1_dynamic_fx_real_exposure_ab.py — Item 1 Validation (SHADOW_ONLY).

Validates the new `bb_60_0_40_ema05_ntz_dynfx_shadow` profile using **ACTUAL causal daily USD
exposure** extracted from `KRW_TR_DYNLEV`'s rebalance execution records (fixing P4's fixed `0.70`
assumption!) paired with `NTZ_H10_D01` on `ENG65_BASECAT35_EMA05` (`1.5x` cost stress).

Outputs: benchmarks/item1_dynamic_fx_real_exposure_ab.json
"""

from __future__ import annotations

import json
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

from scripts.evaluate_phase3_promotion_gates import _block_bootstrap_sharpe_diff_ci
from scripts.run_longterm_return_opt_ab import (
    MARKETS_5,
    OOS_START,
    VOL_CAPS_35,
    _build_score_map,
    _run_sat_with_telemetry,
)
from scripts.run_nextgen_exp6_combo_ablation import ControlledComboBacktester, OOS_EXP1_PATH, _blend_3way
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
from src.data_layer.currency_utils import MARKET_CURRENCY_MAP
from src.risk.barbell_drift_trim import smooth_score_panel_ema
from src.risk.carry_and_factor_sleeve import compute_causal_fx_hedge_budget

CACHE_30Y = REPO_ROOT / "data" / "cache" / "historical_30yr"
OUT_JSON = BENCH_DIR / "item1_dynamic_fx_real_exposure_ab.json"


def _extract_actual_usd_exposure_series(
    dates: pd.DatetimeIndex,
    rebalance_records: list[dict[str, Any]],
) -> pd.Series:
    """Build strictly causal (`shift(1)`) actual daily USD-denominated gross weight from rebalance logs."""
    usd_by_dt: Dict[pd.Timestamp, float] = {}
    for rec in rebalance_records or []:
        dt_raw = rec.get("execution_date") or rec.get("date")
        if dt_raw is None:
            continue
        weights = rec.get("target_weights") or rec.get("new_weights") or rec.get("weights") or {}
        if not isinstance(weights, dict) or not weights:
            continue
        usd_w = 0.0
        for mkt, wv in weights.items():
            ccy = MARKET_CURRENCY_MAP.get(str(mkt).upper(), "USD")
            if ccy == "USD":
                try:
                    wf = float(wv)
                    if np.isfinite(wf) and wf > 0.0:
                        usd_w += wf
                except (ValueError, TypeError):
                    continue
        usd_by_dt[pd.Timestamp(dt_raw).normalize()] = min(1.5, max(0.0, usd_w))

    if not usd_by_dt:
        return pd.Series(np.nan, index=dates, name="actual_usd_exposure")
    s_raw = pd.Series(usd_by_dt).sort_index()
    # Reindex ffill across daily bars, then lag by 1 bar (`shift(1)`) for strict causality
    s_al = s_raw.reindex(dates.normalize(), method="ffill").fillna(0.0).shift(1).fillna(0.0)
    s_al.index = dates
    s_al.name = "actual_usd_exposure"
    return s_al


def _apply_dynamic_exposure_hedge(
    krw_ret: pd.Series,
    usdkrw: pd.Series,
    us3m_pct: pd.Series,
    kr_pct: pd.Series,
    hedge_ratio: pd.Series,
    usd_exp: pd.Series,
    *,
    hedge_cost_bps_rt: float = 6.0,
) -> pd.Series:
    idx = krw_ret.index.sort_values()
    rp = pd.to_numeric(krw_ret, errors="coerce").reindex(idx).fillna(0.0)
    fx = pd.to_numeric(usdkrw, errors="coerce").reindex(idx).ffill().mask(lambda x: x <= 0.0, np.nan)
    fx_ret = fx.pct_change(fill_method=None).fillna(0.0).clip(-0.20, 0.20)
    r_us = (pd.to_numeric(us3m_pct, errors="coerce").reindex(idx).ffill().shift(1) / 100.0).fillna(0.03) / 252.0
    r_kr = (pd.to_numeric(kr_pct, errors="coerce").reindex(idx).ffill().shift(1) / 100.0).fillna(0.03) / 252.0
    w_h = (
        pd.to_numeric(hedge_ratio, errors="coerce").reindex(idx).ffill().fillna(0.0).clip(0.0, 1.0)
        * pd.to_numeric(usd_exp, errors="coerce").reindex(idx).ffill().fillna(0.0).clip(0.0, 1.5)
    )
    dw = w_h.diff().abs().fillna(0.0)
    cost = dw * (float(hedge_cost_bps_rt) / 20_000.0)
    return (rp + w_h * ((r_kr - r_us) - fx_ret) - cost).clip(lower=-0.95)


def main() -> int:
    t0 = time.monotonic()
    print("\n=== ITEM 1: Actual Daily USD-Exposure Dynamic FX Hedge + NTZ_H10_D01 Shadow Book ===", flush=True)
    cfgs = _load_verified_core_configs()
    bt_core = _build_core_backtester(
        cfgs["KRW_TR_DYNLEV"],
        dynamic_financing_leverage=True,
        financing_hurdle_spread_bps=200.0,
        total_friction_multiplier=1.5,
    )
    res_core = bt_core.run_simulation()
    core_15 = pd.Series(res_core.daily_returns).sort_index()
    core_15.index = pd.to_datetime(core_15.index)

    mac = pd.read_parquet(CACHE_30Y / "macro_extended_series.parquet").sort_index()
    mac.index = pd.to_datetime(mac.index)
    kdf = pd.read_parquet(CACHE_30Y / "krw_cd91_fred.parquet")
    kdf["date_available"] = pd.to_datetime(kdf["date_available"])
    kr_pct = pd.to_numeric(kdf.sort_values("date_available").set_index("date_available")["krw_cd91"], errors="coerce").reindex(core_15.index, method="ffill")
    kr_rf_d = (kr_pct.fillna(3.0) / 100.0).clip(0.0, 0.30).shift(1).fillna(0.03) / 252.0

    # Extract REAL daily USD exposure from rebalance logs (honestly fall back to fixed check reporting if absent)
    act_usd = _extract_actual_usd_exposure_series(core_15.index, res_core.rebalance_records)
    has_real_usd = bool(act_usd.notna().any() and float(act_usd.mean()) > 0.05)
    sample_keys = sorted(res_core.rebalance_records[0].keys()) if res_core.rebalance_records else []
    print(
        f"  Actual USD exposure extracted: has_real={has_real_usd}, "
        f"mean={act_usd.mean() if has_real_usd else None}, rec_keys={sample_keys[:12]}",
        flush=True,
    )

    h_dyn = compute_causal_fx_hedge_budget(mac["usdkrw"], mac["us3m"], kr_pct, mac["vix"])
    core_fix70 = _apply_dynamic_exposure_hedge(
        core_15, mac["usdkrw"], mac["us3m"], kr_pct, h_dyn, pd.Series(0.70, index=core_15.index)
    )
    core_actual = (
        _apply_dynamic_exposure_hedge(core_15, mac["usdkrw"], mac["us3m"], kr_pct, h_dyn, act_usd)
        if has_real_usd
        else core_fix70
    )
    core_stat50 = _apply_dynamic_exposure_hedge(
        core_15, mac["usdkrw"], mac["us3m"], kr_pct, pd.Series(0.50, index=core_15.index),
        act_usd if has_real_usd else pd.Series(0.70, index=core_15.index),
    )

    sub_wins = {
        "krw_strong_03_07": ("2003-01-01", "2007-10-31"),
        "krw_strong_09_12": ("2009-03-01", "2012-12-31"),
        "crisis_2008": ("2008-01-01", "2008-12-31"),
        "crisis_2022": ("2022-01-01", "2022-12-31"),
    }
    core_fx_rows = []
    for lbl, ser in (
        ("CORE_UNHEDGED_15X", core_15),
        ("CORE_STATIC50_15X", core_stat50),
        ("CORE_DYNFX_FIXED70_15X", core_fix70),
        ("CORE_DYNFX_ACTUAL_USD_15X", core_actual),
    ):
        m = _series_metrics(ser)
        sp = {wk: round(float(((1.0 + ser.loc[(ser.index >= s) & (ser.index <= e)]).prod() - 1.0) * 100.0), 2) for wk, (s, e) in sub_wins.items()}
        dsr = _block_bootstrap_sharpe_diff_ci(
            ser.to_numpy(dtype=np.float64), core_15.to_numpy(dtype=np.float64),
            rf_daily=kr_rf_d.reindex(ser.index).fillna(0.03 / 252.0).to_numpy(dtype=np.float64),
            n_boot=2000, block_len=21, seed=42,
        ) if lbl != "CORE_UNHEDGED_15X" else None
        core_fx_rows.append({"mode": lbl, "metrics_15x": m, "subperiods": sp, "dsr_vs_unhedged": dsr})
        pu = dsr["prob_diff_gt_0"] if dsr else float("nan")
        print(
            f"  [{lbl:26s}] {m['cagr_pct']:5.2f}% Vol {m['ann_vol_pct']:5.2f}% SR {m['sharpe']:.2f} MDD {m['mdd_pct']:6.2f}% "
            f"| 09-12:{sp['krw_strong_09_12']:+6.1f}% 08:{sp['crisis_2008']:+5.1f}% 22:{sp['crisis_2022']:+5.1f}% | p>unh={pu:.3f}",
            flush=True,
        )

    # Combined 60/40 frontier: existing BB_60_0_40_EMA05 vs new BB_60_0_40_EMA05_NTZ10_DYNFX
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    oos = pd.read_parquet(OOS_EXP1_PATH)
    oos["date"] = pd.to_datetime(oos["date"])
    oos["z_base20_ema05_ssot"] = smooth_score_panel_ema(oos, "z_base20", alpha=0.50)
    dts_ema, mps_ema = _build_score_map(oos, "z_base20_ema05_ssot")
    shared_cache: Dict[str, Any] = {}
    eng_cache: Dict[pd.Timestamp, Dict[str, float]] = {}

    bt_sat_base = ControlledComboBacktester(
        pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
        initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
        top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
        regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
        force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35,
        krx_mode="none", krx_weight=0.0, engine_score_cache=eng_cache, shared_cache=shared_cache,
    )
    bt_sat_base._panel = panel
    res_sb = _run_sat_with_telemetry(bt_sat_base, start_date=OOS_START, end_date=SAT_END)

    bt_sat_ntz = NoTradeZoneSatelliteBacktester(
        pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
        initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
        top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
        regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
        force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35,
        krx_mode="none", krx_weight=0.0, engine_score_cache=eng_cache, shared_cache=shared_cache,
        ntz_hurdle_mult=1.0, ntz_min_delta=0.01, ntz_rt_bps=22.0,
    )
    bt_sat_ntz._panel = panel
    res_sn = _run_sat_with_telemetry(bt_sat_ntz, start_date=OOS_START, end_date=SAT_END)

    zero_cta = pd.Series(0.0, index=core_15.index)
    bb_base = _blend_3way(core_15, zero_cta, res_sb["_r15"], 0.60, 0.0, 0.40, rebal_freq_days=63, rebal_cost_bps_rt=22.5)
    bb_ntz_only = _blend_3way(core_15, zero_cta, res_sn["_r15"], 0.60, 0.0, 0.40, rebal_freq_days=63, rebal_cost_bps_rt=22.5)
    bb_ntz_fx = _blend_3way(core_actual, zero_cta, res_sn["_r15"], 0.60, 0.0, 0.40, rebal_freq_days=63, rebal_cost_bps_rt=22.5)

    bb_rows = []
    for lbl, ser, sat_turn, sat_fric in (
        ("BB_60_0_40_EMA05_BASE", bb_base, res_sb["turnover_ann"], res_sb["total_friction_bps"]),
        ("BB_60_0_40_EMA05_NTZ10", bb_ntz_only, res_sn["turnover_ann"], res_sn["total_friction_bps"]),
        ("BB_60_0_40_EMA05_NTZ10_DYNFX", bb_ntz_fx, res_sn["turnover_ann"], res_sn["total_friction_bps"]),
    ):
        m = _series_metrics(ser)
        dsr = _block_bootstrap_sharpe_diff_ci(
            ser.to_numpy(dtype=np.float64), bb_base.to_numpy(dtype=np.float64),
            rf_daily=kr_rf_d.reindex(ser.index).fillna(0.03 / 252.0).to_numpy(dtype=np.float64),
            n_boot=2000, block_len=21, seed=42,
        ) if lbl != "BB_60_0_40_EMA05_BASE" else None
        bb_rows.append({"book": lbl, "metrics_15x": m, "sat_turnover_ann": round(float(sat_turn), 2), "sat_friction_bps": round(float(sat_fric), 1), "dsr_vs_base": dsr})
        pb = dsr["prob_diff_gt_0"] if dsr else float("nan")
        print(
            f"  [BB {lbl:28s}] {m['cagr_pct']:5.2f}% Vol {m['ann_vol_pct']:5.2f}% SR {m['sharpe']:.2f} MDD {m['mdd_pct']:6.2f}% "
            f"| SatTurn {sat_turn:5.2f}x Fric {sat_fric:6.1f} | p>base={pb:.3f}",
            flush=True,
        )

    out = {
        "experiment": "ITEM_1_ACTUAL_USD_EXPOSURE_DYNFX_AND_NTZ_SHADOW_BOOK",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "has_real_daily_usd_exposure": has_real_usd,
        "mean_actual_usd_exposure": round(float(act_usd.mean()), 4) if has_real_usd else None,
        "p10_p50_p90_usd_exposure": [round(float(x), 4) for x in act_usd.quantile([0.1, 0.5, 0.9]).tolist()] if has_real_usd else None,
        "rebalance_record_sample_keys": sample_keys,
        "core_fx_hedge_ab_15x": core_fx_rows,
        "bb_60_0_40_combo_15x": bb_rows,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
