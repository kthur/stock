"""
scripts/run_next4_cash_corr_factor_vrp_ab.py — Item 4: Idle-Cash Sweep, Stock-Bond Correlation Regime,
Style Factor ETF Integration & VRP Risk-Off Filter (SHADOW_ONLY, 1.5x Cost Stress).

Four isolated, strictly T-1 causal A/B modules (zero production default mutations):
  4A. Satellite Idle-Cash Sweep (`SAT_BASE 23.3%`, `HARD10 21.7%`, `HARD10_VOL_MATCHED 30.2%`):
      Exact baseline `rf` deduction + `0.000e+00` recon check before sweeping into:
      `CASH_RF`, `KRW_CD91`, `SHY_KRW (10bps)`, `SHY50_GOLD50_KRW (12bps)`, `CORE_DYNLEV (15bps)`,
      and `FACTOR_IV_KRW (2013-07~2026-08, 12bps)`.
  4B. Stock-Bond Correlation Regime Switching (1996-01 ~ 2026-08, 1.5x):
      Causal `252d` & `504d` rolling `corr(SP500, TLT)` (+ optional `TIP-IEF` inflation trend).
      In positive stock-bond correlation regimes (`corr > +0.10` or `+0.20`), re-routes defensive
      bond sleeve (`TLT`) into `SHY`, `GOLD+TIP`, or `LF_TSMOM`. Highlights `2008`, `2020`, `2022`.
  4C. Style Factor ETF (`QUAL/VLUE/MTUM/USMV` real FDR, KRW-converted) integrated with
      `TRI_50_15_35` (`2013-07 ~ 2026-08`, `1.5x` cost):
      `CORE_100`, `CORE80_FAC20`, `TRI_50_15_35_HARD10_VM`, `QUAD_40_15_15_30`.
  4D. VRP (`VIX - RV21`) & `VIX/VIX3M` Term-Structure Option-Free Risk-Off Filter:
      Strictly lagged `T-1`. Reduces risky exposure to `0.65x`/`0.50x` (parking in causal `rf`)
      when `VRP < 0` (realized > implied panic) or `VIX/VIX3M > 1.05` (backwardation).

Outputs: benchmarks/next4_cash_corr_factor_vrp_ab.json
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
    _load_shared_stock_panel,
    _load_verified_core_configs,
    _series_metrics,
)
from scripts.run_slsqp_tax22_loso_and_aftertax import AuditedSLSQPBacktester
from src.risk.barbell_drift_trim import smooth_score_panel_ema
from src.risk.carry_and_factor_sleeve import compute_factor_etf_sleeve_weights

CACHE_30Y = REPO_ROOT / "data" / "cache" / "historical_30yr"
FACTOR_CACHE_DIR = REPO_ROOT / "data" / "cache" / "factor_etf_experiment"
OUT_JSON = BENCH_DIR / "next4_cash_corr_factor_vrp_ab.json"


def _load_panel_close(name: str, dates: pd.DatetimeIndex) -> pd.Series:
    df = pd.read_parquet(CACHE_30Y / f"{name}_panel.parquet").sort_index()
    df.index = pd.to_datetime(df.index).normalize()
    s = pd.to_numeric(df["Close"], errors="coerce").mask(lambda x: x <= 0.0, np.nan)
    s = s[~s.index.duplicated(keep="last")].reindex(dates).ffill()
    return s


def _load_factor_px() -> pd.DataFrame:
    cols = {}
    for sym in ("QUAL", "VLUE", "MTUM", "USMV"):
        p = FACTOR_CACHE_DIR / f"{sym}.parquet"
        if p.exists():
            df = pd.read_parquet(p)
            c = "Adj Close" if "Adj Close" in df.columns else "Close"
            s = pd.to_numeric(df[c], errors="coerce").mask(lambda x: x <= 0.0, np.nan).dropna()
            s.index = pd.to_datetime(s.index).normalize()
            cols[sym] = s[~s.index.duplicated(keep="last")].sort_index()
    return pd.DataFrame(cols).dropna().sort_index() if len(cols) == 4 else pd.DataFrame()


def _sim_weights_series(px_df: pd.DataFrame, w_df: pd.DataFrame, rf_daily: pd.Series, *, rebal_days: int = 21, rt_cost_bps: float = 12.0) -> pd.Series:
    idx = px_df.index
    rets = px_df.pct_change(fill_method=None).fillna(0.0).clip(-0.30, 0.30)
    rf = rf_daily.reindex(idx).fillna(0.02 / 252.0).to_numpy(dtype=np.float64)
    ex = rets.sub(rf, axis=0).to_numpy(dtype=np.float64)
    wm = w_df.reindex(idx).fillna(0.0).to_numpy(dtype=np.float64)
    cw = np.zeros(px_df.shape[1], dtype=np.float64)
    out = np.zeros(len(idx), dtype=np.float64)
    for i in range(len(idx)):
        r = rf[i] + float(np.dot(cw, ex[i]))
        if i >= 260 and (i % rebal_days == 0):
            tgt = wm[i]
            turn = 0.5 * float(np.sum(np.abs(tgt - cw)))
            r -= turn * 2.0 * (rt_cost_bps / 10_000.0)
            cw = tgt
        out[i] = float(np.clip(r, -0.50, 0.50))
    return pd.Series(out, index=idx)


def _sweep_cash(sat_ret: pd.Series, cash_w: pd.Series, rf_used: pd.Series, sweep_ret: pd.Series, rt_cost_bps: float) -> pd.Series:
    idx = sat_ret.index.intersection(sweep_ret.index)
    r = sat_ret.loc[idx]
    cw = cash_w.reindex(idx).ffill().fillna(0.0).clip(0.0, 1.0)
    rf = rf_used.reindex(idx).ffill().fillna(0.02 / 252.0)
    sr = sweep_ret.loc[idx].fillna(rf)
    # Charge turnover cost whenever idle cash weight changes
    dcw = cw.diff().abs().fillna(0.0)
    fric = dcw * (rt_cost_bps / 10_000.0)
    return (r - cw * rf + cw * sr - fric).clip(lower=-0.95)


def main() -> int:
    t0 = time.monotonic()
    print("\n=== ITEM 4: CASH SWEEP, STOCK-BOND CORR REGIME, FACTOR INTEGRATION & VRP FILTER ===", flush=True)

    mac = pd.read_parquet(CACHE_30Y / "macro_extended_series.parquet").sort_index()
    mac.index = pd.to_datetime(mac.index).normalize()
    dates = mac.index

    usdkrw = pd.to_numeric(mac["usdkrw"], errors="coerce").mask(lambda x: x <= 0.0, np.nan).ffill()
    fx_r = usdkrw.pct_change(fill_method=None).fillna(0.0).clip(-0.15, 0.15)
    kdf = pd.read_parquet(CACHE_30Y / "krw_cd91_fred.parquet")
    kdf["date_available"] = pd.to_datetime(kdf["date_available"])
    kr_rf_d = (pd.to_numeric(kdf.sort_values("date_available").set_index("date_available")["krw_cd91"], errors="coerce") / 100.0).clip(0.0, 0.30).reindex(dates, method="ffill").fillna(0.03).shift(1).fillna(0.03) / 252.0
    us_rf_d = (pd.to_numeric(mac["us3m"], errors="coerce").reindex(dates).ffill().fillna(2.5) / 100.0).clip(0.0, 0.25).shift(1).fillna(0.025) / 252.0

    # Load real 30Y Core & LF_TSMOM
    cfgs = _load_verified_core_configs()
    bt_core = _build_core_backtester(cfgs["KRW_TR_DYNLEV"], dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0, total_friction_multiplier=1.5)
    core_15 = pd.Series(bt_core.run_simulation().daily_returns).sort_index()
    core_15.index = pd.to_datetime(core_15.index).normalize()
    lf_15 = _build_lf_tsmom_from_helper(dates, cost_mult=1.5)

    # Real asset prices (USD -> KRW where needed)
    sp_r = _load_panel_close("sp500", dates).pct_change(fill_method=None).fillna(0.0).clip(-0.20, 0.20)
    tlt_r = _load_panel_close("tlt", dates).pct_change(fill_method=None).fillna(0.0).clip(-0.15, 0.15)
    ief_r = _load_panel_close("ief", dates).pct_change(fill_method=None).fillna(0.0).clip(-0.10, 0.10)
    shy_r = _load_panel_close("shy", dates).pct_change(fill_method=None).fillna(0.0).clip(-0.05, 0.05)
    tip_r = _load_panel_close("tip", dates).pct_change(fill_method=None).fillna(0.0).clip(-0.10, 0.10)
    gld_r = _load_panel_close("gold", dates).pct_change(fill_method=None).fillna(0.0).clip(-0.15, 0.15)
    sp_krw = (1.0 + sp_r) * (1.0 + fx_r) - 1.0
    tlt_krw = (1.0 + tlt_r) * (1.0 + fx_r) - 1.0
    shy_krw = (1.0 + shy_r) * (1.0 + fx_r) - 1.0
    tip_krw = (1.0 + tip_r) * (1.0 + fx_r) - 1.0
    gld_krw = (1.0 + gld_r) * (1.0 + fx_r) - 1.0

    # Real Factor ETFs (KRW-converted)
    fac_df = _load_factor_px()
    fac_krw_ret = pd.Series(dtype=np.float64)
    if not fac_df.empty:
        w_iv = compute_factor_etf_sleeve_weights(fac_df, mom_tilt_weight=0.0)
        fac_usd_ret = _sim_weights_series(fac_df, w_iv, us_rf_d, rebal_days=21, rt_cost_bps=18.0)  # 1.5x of 12bps
        fac_krw_ret = ((1.0 + fac_usd_ret) * (1.0 + fx_r.reindex(fac_usd_ret.index).fillna(0.0)) - 1.0).clip(lower=-0.95)

    # Load Satellite returns & telemetry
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

    rb, cb, rfb = tel_b["_r15"], tel_b["_cash_w"].clip(0.0, 1.0), tel_b["_rf_used"]
    rh, ch, rfh = tel_h["_r15"], tel_h["_cash_w"].clip(0.0, 1.0), tel_h["_rf_used"]
    vol_scale = float(rb.std(ddof=1)) / max(1e-8, float(rh.std(ddof=1)))
    rfh_al = rfh.reindex(rh.index).ffill().fillna(0.02 / 252.0)
    rh_vm = (rfh_al + vol_scale * (rh - rfh_al)).clip(lower=-0.95)
    # Exact cash fraction of vol-matched portfolio: held cash + freed exposure
    ch_vm = (1.0 - vol_scale * (1.0 - ch)).clip(0.0, 1.0)

    # --- 4A: Idle-Cash Sweep ---
    print("\n  [4A] Satellite Idle-Cash Sweep (with 0.000e+00 recon check)", flush=True)
    recon_err = float((_sweep_cash(rb, cb, rfb, rfb, 0.0) - rb).abs().max())
    assert recon_err < 1e-12, f"Cash sweep recon error {recon_err}"
    shy_gld_krw = 0.50 * shy_krw + 0.50 * (0.50 * gld_krw + 0.50 * tip_krw)
    res_4a: Dict[str, Any] = {"recon_max_abs_diff": recon_err}
    for sat_lbl, sr, cw, rfu in (
        ("SAT_BASE", rb, cb, rfb),
        ("HARD10_RAW", rh, ch, rfh),
        ("HARD10_VOLMATCH", rh_vm, ch_vm, rfh),
    ):
        print(f"    {sat_lbl} (avg cash = {float(cw.mean())*100:.1f}%):", flush=True)
        d_sat: Dict[str, Any] = {"avg_cash_pct": round(float(cw.mean()) * 100.0, 2)}
        for sw_lbl, sw_r, cost_bps in (
            ("CASH_RF_BASE", rfu, 0.0),
            ("KRW_CD91", kr_rf_d, 0.0),
            ("SHY_KRW_15BP", shy_krw, 15.0),
            ("SHY50_GOLDTIP50_18BP", shy_gld_krw, 18.0),
            ("CORE_DYNLEV_22BP", core_15, 22.5),
            ("FACTOR_IV_KRW_18BP", fac_krw_ret, 18.0),
        ):
            if sw_r.empty:
                continue
            r_sw = _sweep_cash(sr, cw, rfu, sw_r, cost_bps)
            base_al = sr.reindex(r_sw.index)
            m = _series_metrics(r_sw)
            dsr = _paired_dsr(r_sw, base_al) if sw_lbl != "CASH_RF_BASE" else {}
            d_sat[sw_lbl] = {"metrics_15x": m, "dsr_vs_cash": dsr}
            print(
                f"      {sw_lbl:22s} | {m['cagr_pct']:5.2f}% / Vol {m['ann_vol_pct']:5.2f}% / SR {m['sharpe']:.2f} / MDD {m['mdd_pct']:6.2f}% "
                f"| p={dsr.get('prob_diff_gt_0', float('nan')):.3f}",
                flush=True,
            )
        res_4a[sat_lbl] = d_sat

    # --- 4B: Stock-Bond Correlation Regime Switching ---
    print("\n  [4B] Stock-Bond Correlation Regime Switching (30Y, 1.5x)", flush=True)
    corr252 = sp_r.rolling(252, min_periods=120).corr(tlt_r).shift(1).fillna(-0.2)
    corr504 = sp_r.rolling(504, min_periods=180).corr(tlt_r).shift(1).fillna(-0.2)
    tip_ief_rel = (1.0 + tip_r).cumprod() / (1.0 + ief_r).cumprod().replace(0.0, np.nan)
    tip_ief_z = ((tip_ief_rel - tip_ief_rel.rolling(252, min_periods=60).mean()) / tip_ief_rel.rolling(252, min_periods=60).std().replace(0.0, np.nan)).shift(1).fillna(0.0)

    # Static 60/40 (KRW unhedged, 1.5x quarterly drift friction approx)
    b6040_static = (0.60 * sp_krw + 0.40 * tlt_krw).loc[core_15.index]
    sw_fee = 0.0018  # 18bps one-way 1.5x regime switch cost
    res_4b: Dict[str, Any] = {"bb6040_static": _series_metrics(b6040_static)}
    print(f"    {'BB6040_STATIC_KRW':26s} | {res_4b['bb6040_static']['cagr_pct']:5.2f}% / Vol {res_4b['bb6040_static']['ann_vol_pct']:5.2f}% / SR {res_4b['bb6040_static']['sharpe']:.2f} / MDD {res_4b['bb6040_static']['mdd_pct']:6.2f}% | 22:{res_4b['bb6040_static']['hike_2022']:+.2f}%", flush=True)

    for lbl, cond_s, alt_r in (
        ("CORR252_GT_010_TO_SHY", corr252 > 0.10, shy_krw),
        ("CORR252_GT_010_TO_GLDTIP", corr252 > 0.10, 0.50 * gld_krw + 0.50 * tip_krw),
        ("CORR252_GT_010_TO_TSMOM", corr252 > 0.10, lf_15),
        ("CORR504_GT_005_TO_GLDTIP", corr504 > 0.05, 0.50 * gld_krw + 0.50 * tip_krw),
        ("CORR252_AND_TIPIEF_TO_GLD", (corr252 > 0.05) & (tip_ief_z > 0.3), 0.50 * gld_krw + 0.50 * shy_krw),
    ):
        flag = cond_s.reindex(core_15.index).fillna(False).astype(float)
        sw_cost = flag.diff().abs().fillna(0.0) * 0.40 * sw_fee
        def_r = (1.0 - flag) * tlt_krw.reindex(core_15.index).fillna(0.0) + flag * alt_r.reindex(core_15.index).fillna(0.0)
        port_r = (0.60 * sp_krw.reindex(core_15.index).fillna(0.0) + 0.40 * def_r - sw_cost).clip(lower=-0.95)
        m = _series_metrics(port_r)
        dsr = _block_bootstrap_sharpe_diff_ci(
            port_r.to_numpy(dtype=np.float64), b6040_static.to_numpy(dtype=np.float64),
            rf_daily=kr_rf_d.reindex(core_15.index).fillna(0.03 / 252.0).to_numpy(dtype=np.float64),
            n_boot=2000, block_len=21, seed=42,
        )
        res_4b[lbl] = {"metrics_15x": m, "active_pct": round(float(flag.mean()) * 100.0, 1), "switches": int(flag.diff().abs().sum()), "dsr_vs_static": dsr}
        print(
            f"    {lbl:26s} | {m['cagr_pct']:5.2f}% / Vol {m['ann_vol_pct']:5.2f}% / SR {m['sharpe']:.2f} / MDD {m['mdd_pct']:6.2f}% "
            f"| 08:{m['gfc_2008']:+5.1f}% 22:{m['hike_2022']:+5.1f}% | act={flag.mean()*100:4.1f}% p={dsr['prob_diff_gt_0']:.3f}",
            flush=True,
        )

    # Also test switching 15% of Core_KRW_TR_DYNLEV into GOLD/TSMOM during positive corr
    flag_c = (corr252 > 0.10).reindex(core_15.index).fillna(False).astype(float)
    core_corr_sw = (core_15 * (1.0 - 0.15 * flag_c) + 0.15 * flag_c * lf_15.reindex(core_15.index).fillna(0.0) - flag_c.diff().abs().fillna(0.0) * 0.15 * sw_fee).clip(lower=-0.95)
    dsr_cc = _block_bootstrap_sharpe_diff_ci(
        core_corr_sw.to_numpy(dtype=np.float64), core_15.to_numpy(dtype=np.float64),
        rf_daily=kr_rf_d.reindex(core_15.index).fillna(0.03 / 252.0).to_numpy(dtype=np.float64),
        n_boot=2000, block_len=21, seed=42,
    )
    res_4b["CORE_DYNLEV_BASE"] = _series_metrics(core_15)
    res_4b["CORE_DYNLEV_CORR252_TSMOM15"] = {"metrics_15x": _series_metrics(core_corr_sw), "dsr_vs_core": dsr_cc}
    print(
        f"    {'CORE_DYNLEV_CORR252_TSM15':26s} | {res_4b['CORE_DYNLEV_CORR252_TSMOM15']['metrics_15x']['cagr_pct']:5.2f}% vs {res_4b['CORE_DYNLEV_BASE']['cagr_pct']:5.2f}% "
        f"| SR {res_4b['CORE_DYNLEV_CORR252_TSMOM15']['metrics_15x']['sharpe']:.2f} vs {res_4b['CORE_DYNLEV_BASE']['sharpe']:.2f} | p={dsr_cc['prob_diff_gt_0']:.3f}",
        flush=True,
    )

    # --- 4C: Style Factor ETF Integration (`2013-07 ~ 2026-08`) ---
    print("\n  [4C] Style Factor ETFs x TRI_50_15_35 Integration (KRW, 1.5x)", flush=True)
    res_4c: Dict[str, Any] = {}
    if not fac_krw_ret.empty:
        ov = core_15.index.intersection(lf_15.index).intersection(rh_vm.index).intersection(fac_krw_ret.index)
        c_ov, l_ov, s_ov, f_ov = core_15.loc[ov], lf_15.loc[ov], rh_vm.loc[ov], fac_krw_ret.loc[ov]
        rf_ov = kr_rf_d.reindex(ov).fillna(0.03 / 252.0).to_numpy(dtype=np.float64)
        tri_ref = _blend_3way(c_ov, l_ov, s_ov, 0.50, 0.15, 0.35)
        for lbl, ser in (
            ("CORE_100", c_ov),
            ("CORE80_FAC20_KRW", 0.80 * c_ov + 0.20 * f_ov),
            ("TRI_50_15_35_HARD10_VM", tri_ref),
            ("QUAD_40_15_15_30", 0.40 * c_ov + 0.15 * l_ov + 0.15 * f_ov + 0.30 * s_ov),
            ("QUAD_45_10_15_30", 0.45 * c_ov + 0.10 * l_ov + 0.15 * f_ov + 0.30 * s_ov),
        ):
            m = _series_metrics(ser)
            dsr_t = _block_bootstrap_sharpe_diff_ci(ser.to_numpy(dtype=np.float64), tri_ref.to_numpy(dtype=np.float64), rf_daily=rf_ov, n_boot=2000, block_len=21, seed=42) if lbl != "TRI_50_15_35_HARD10_VM" else {}
            res_4c[lbl] = {"metrics_15x": m, "dsr_vs_tri": dsr_t}
            print(
                f"    {lbl:24s} | {m['cagr_pct']:5.2f}% / Vol {m['ann_vol_pct']:5.2f}% / SR {m['sharpe']:.2f} / MDD {m['mdd_pct']:6.2f}% "
                f"| 22:{m['hike_2022']:+5.1f}% | p>TRI={dsr_t.get('prob_diff_gt_0', float('nan')):.3f}",
                flush=True,
            )

    # --- 4D: VRP (`VIX - RV21`) & `VIX/VIX3M` Option-Free Risk-Off Filter ---
    print("\n  [4D] VRP (`VIX - RV21`) & `VIX/VIX3M` Risk-Off Exposure Filter (1.5x)", flush=True)
    vix = pd.to_numeric(mac["vix"], errors="coerce").reindex(dates).ffill().shift(1)
    vix3m = pd.to_numeric(mac["vix3m"], errors="coerce").reindex(dates).ffill().shift(1)
    rv21 = (sp_r.rolling(21, min_periods=15).std() * math.sqrt(252.0) * 100.0).shift(1)
    vrp = vix - rv21
    vix_term = (vix / vix3m.replace(0.0, np.nan))
    res_4d: Dict[str, Any] = {}

    def _eval_vrp(target_lbl: str, ret_s: pd.Series, rf_s: pd.Series, cond_s: pd.Series, cut_scale: float, filt_lbl: str) -> None:
        idx = ret_s.index.intersection(cond_s.index)
        r = ret_s.loc[idx]
        rf = rf_s.reindex(idx).fillna(0.025 / 252.0)
        fl = cond_s.loc[idx].fillna(False).astype(float)
        sc = 1.0 - (1.0 - cut_scale) * fl
        # Charge 15bps round-trip / 2 per switch on cut portion
        sw_c = sc.diff().abs().fillna(0.0) * 0.0015
        rf_filt = (rf + sc * (r - rf) - sw_c).clip(lower=-0.95)
        m_b, m_f = _series_metrics(r), _series_metrics(rf_filt)
        dsr = _block_bootstrap_sharpe_diff_ci(
            rf_filt.to_numpy(dtype=np.float64), r.to_numpy(dtype=np.float64),
            rf_daily=rf.to_numpy(dtype=np.float64), n_boot=2000, block_len=21, seed=42,
        )
        key = f"{target_lbl}__{filt_lbl}"
        res_4d[key] = {
            "base": m_b, "filtered": m_f, "active_pct": round(float(fl.mean()) * 100.0, 1),
            "dsr_vs_base": dsr,
        }
        print(
            f"    {key:36s} | {m_f['cagr_pct']:5.2f}% vs {m_b['cagr_pct']:5.2f}% | SR {m_f['sharpe']:.2f} vs {m_b['sharpe']:.2f} "
            f"| MDD {m_f['mdd_pct']:6.2f}% vs {m_b['mdd_pct']:6.2f}% | act={fl.mean()*100:4.1f}% p={dsr['prob_diff_gt_0']:.3f}",
            flush=True,
        )

    tri_full = _blend_3way(core_15, lf_15, rh_vm, 0.50, 0.15, 0.35)
    for t_lbl, t_ser, t_rf in (
        ("CORE_DYNLEV", core_15, kr_rf_d),
        ("SAT_HARD10_VM", rh_vm, rfh),
        ("TRI_50_15_35_VM", tri_full, kr_rf_d),
    ):
        _eval_vrp(t_lbl, t_ser, t_rf, vrp < 0.0, 0.65, "VRP_LT0_CUT65")
        _eval_vrp(t_lbl, t_ser, t_rf, vrp < -3.0, 0.50, "VRP_LTm3_CUT50")
        v3_valid = vix_term.dropna()
        _eval_vrp(t_lbl, t_ser.loc[t_ser.index >= v3_valid.index.min()], t_rf, vix_term.reindex(v3_valid.index) > 1.05, 0.60, "VIXTERM_GT105_CUT60")

    out = {
        "experiment": "NEXT4_CASH_SWEEP_CORR_REGIME_FACTOR_VRP_AB",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "part_4a_cash_sweep": res_4a,
        "part_4b_stock_bond_corr": res_4b,
        "part_4c_factor_integration": res_4c,
        "part_4d_vrp_term_filter": res_4d,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
