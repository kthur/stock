"""
scripts/run_p4_carry_factors_fx_ab.py — Priority 4 Isolated A/B (SHADOW_ONLY).

Tests three orthogonal long-term return/robustness sleeves using real data only:
  4A. Bond Curve / Real-Rate / FX-Rate-Diff Carry (`compute_bond_curve_carry_weights`)
      alone and blended with `LF_TSMOM` inside `Core + LF + SAT` (`1.5x` cost stress).
      Also audits commodity roll-yield availability honestly (`UNAVAILABLE_NO_CURVE_DATA`).
  4B. Global Style Factor ETF Sleeve (`QUAL, VLUE, MTUM, USMV, SCHD, IWD, IWF` via `FinanceDataReader`)
      cached under `data/cache/factor_etf_experiment/` (strictly isolated, never overwrites 30yr cache!).
  4C. Dynamic USD/KRW FX Hedge Budget (`Carry + trailing 5y log-FX z-score + VIX crisis release`)
      vs unhedged vs static 50% hedge on `KRW_1_45X_CD91` & `KRW_TR_DYNLEV` — inspecting
      KRW strength cycles (`2003-2007`, `2009-2012`, `2017`) AND crisis cycles (`1997`, `2008`, `2020`, `2022`).

Outputs: benchmarks/p4_carry_factors_fx_ab.json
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

from scripts.evaluate_phase3_promotion_gates import _block_bootstrap_sharpe_diff_ci
from scripts.run_nextgen_exp6_combo_ablation import _build_lf_tsmom_from_helper
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    _build_core_backtester,
    _load_verified_core_configs,
    _series_metrics,
)
from src.risk.carry_and_factor_sleeve import (
    apply_fx_hedge_overlay_to_krw_returns,
    compute_bond_curve_carry_weights,
    compute_causal_fx_hedge_budget,
    compute_commodity_roll_yield_carry,
    compute_factor_etf_sleeve_weights,
)

CACHE_30Y = REPO_ROOT / "data" / "cache" / "historical_30yr"
FACTOR_CACHE_DIR = REPO_ROOT / "data" / "cache" / "factor_etf_experiment"
OUT_JSON = BENCH_DIR / "p4_carry_factors_fx_ab.json"
FACTOR_ETFS = ("QUAL", "VLUE", "MTUM", "USMV", "SCHD", "IWD", "IWF", "SPY")


def _load_or_fetch_factor_etfs() -> Dict[str, pd.Series]:
    import FinanceDataReader as fdr

    FACTOR_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out: Dict[str, pd.Series] = {}
    for sym in FACTOR_ETFS:
        p = FACTOR_CACHE_DIR / f"{sym}.parquet"
        df = None
        if p.exists():
            try:
                df = pd.read_parquet(p)
            except Exception:
                df = None
        if df is None or df.empty:
            try:
                df = fdr.DataReader(sym, "2000-01-01", "2026-08-31")
                if df is not None and not df.empty:
                    df.to_parquet(p)
            except Exception as exc:
                print(f"    [FDR SKIP] {sym}: {exc}", flush=True)
                continue
        col = "Adj Close" if "Adj Close" in df.columns else ("Close" if "Close" in df.columns else None)
        if col is None:
            continue
        s = pd.to_numeric(df[col], errors="coerce").mask(lambda x: x <= 0.0, np.nan).dropna()
        s.index = pd.to_datetime(s.index).normalize()
        s = s[~s.index.duplicated(keep="last")].sort_index()
        if len(s) >= 500:
            out[sym] = s
    return out


def _sim_weights_series(
    px_df: pd.DataFrame,
    w_df: pd.DataFrame,
    rf_daily: pd.Series,
    *,
    rebal_days: int = 21,
    rt_cost_bps: float = 15.0,
) -> pd.Series:
    idx = px_df.index
    rets = px_df.pct_change(fill_method=None).fillna(0.0).clip(-0.30, 0.30)
    rf = rf_daily.reindex(idx).fillna(0.02 / 252.0).to_numpy(dtype=np.float64)
    ex_mat = rets.sub(rf, axis=0).to_numpy(dtype=np.float64)
    w_mat = w_df.reindex(idx).fillna(0.0).to_numpy(dtype=np.float64)
    cur_w = np.zeros(px_df.shape[1], dtype=np.float64)
    out = np.zeros(len(idx), dtype=np.float64)
    for i in range(len(idx)):
        r_day = rf[i] + float(np.dot(cur_w, ex_mat[i]))
        if i >= 260 and (i % rebal_days == 0):
            tgt = w_mat[i]
            turn = 0.5 * float(np.sum(np.abs(tgt - cur_w)))
            r_day -= turn * 2.0 * (rt_cost_bps / 10_000.0)
            cur_w = tgt
        out[i] = np.clip(r_day, -0.50, 0.50)
    return pd.Series(out, index=idx)


def main() -> int:
    t0 = time.monotonic()
    print("\n=== PRIORITY 4: Curve Carry, Style Factor ETFs & Dynamic FX Hedge Budget A/B ===", flush=True)
    mac = pd.read_parquet(CACHE_30Y / "macro_extended_series.parquet").sort_index()
    mac.index = pd.to_datetime(mac.index)
    dates = mac.index

    kdf = pd.read_parquet(CACHE_30Y / "krw_cd91_fred.parquet")
    kdf["date_available"] = pd.to_datetime(kdf["date_available"])
    kr_pct = pd.to_numeric(kdf.sort_values("date_available").set_index("date_available")["krw_cd91"], errors="coerce")
    kr_pct_al = kr_pct.reindex(dates, method="ffill")
    kr_rf_d = (kr_pct_al.fillna(3.0) / 100.0).clip(0.0, 0.30).shift(1).fillna(0.03) / 252.0
    us_rf_d = (pd.to_numeric(mac["us3m"], errors="coerce").reindex(dates).ffill().fillna(2.5) / 100.0).clip(0.0, 0.25).shift(1).fillna(0.025) / 252.0

    # 4A. Bond/FX Curve Carry vs LF_TSMOM
    _, comm_ry_mode = compute_commodity_roll_yield_carry(None, None)
    print(f"  [4A] Commodity front/deferred curve status: {comm_ry_mode}", flush=True)
    carry_cols = {}
    for k, fn in (("tlt", "tlt_panel.parquet"), ("ief", "ief_panel.parquet"), ("tip", "tip_panel.parquet"), ("dxy_usd", "dxy_usd_panel.parquet")):
        d = pd.read_parquet(CACHE_30Y / fn).sort_index()
        d.index = pd.to_datetime(d.index)
        carry_cols[k] = pd.to_numeric(d["Close"], errors="coerce").mask(lambda x: x <= 0.0, np.nan).reindex(dates).ffill()
    carry_px = pd.DataFrame(carry_cols, index=dates)
    bond_vol = carry_px.pct_change(fill_method=None).rolling(60, min_periods=30).std().shift(1) * math.sqrt(252.0)
    w_carry = compute_bond_curve_carry_weights(
        dates,
        us3m_pct=mac["us3m"],
        us10y_pct=mac["us10y"],
        us5y_pct=mac["us5y"],
        tips_nom_ratio=mac["tips_nom_ratio"],
        krw_cd91_pct=kr_pct_al,
        bond_vol_ann=bond_vol,
        target_vol=0.08,
        max_gross=1.20,
    )
    r_carry_15 = _sim_weights_series(carry_px, w_carry, kr_rf_d, rebal_days=21, rt_cost_bps=22.5)
    r_tsmom_15 = _build_lf_tsmom_from_helper(dates, cost_mult=1.5)
    r_tc_blend_15 = 0.70 * r_tsmom_15 + 0.30 * r_carry_15

    cfgs = _load_verified_core_configs()
    bt_dyn = _build_core_backtester(cfgs["KRW_TR_DYNLEV"], dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0, total_friction_multiplier=1.5)
    core_dyn_15 = pd.Series(bt_dyn.run_simulation().daily_returns).sort_index()
    core_dyn_15.index = pd.to_datetime(core_dyn_15.index)

    common_4a = core_dyn_15.index.intersection(r_tsmom_15.index).intersection(r_carry_15.index)
    m_carry = _series_metrics(r_carry_15.loc[common_4a])
    m_tsmom = _series_metrics(r_tsmom_15.loc[common_4a])
    m_tc = _series_metrics(r_tc_blend_15.loc[common_4a])
    c_plus_ts = 0.80 * core_dyn_15.loc[common_4a] + 0.20 * r_tsmom_15.loc[common_4a]
    c_plus_tc = 0.80 * core_dyn_15.loc[common_4a] + 0.20 * r_tc_blend_15.loc[common_4a]
    dsr_tc = _block_bootstrap_sharpe_diff_ci(
        c_plus_tc.to_numpy(dtype=np.float64),
        c_plus_ts.to_numpy(dtype=np.float64),
        rf_daily=kr_rf_d.reindex(common_4a).fillna(0.03 / 252.0).to_numpy(dtype=np.float64),
        n_boot=2000, block_len=21, seed=42,
    )
    print(f"    CARRY_ALONE(1.5x): {m_carry['cagr_pct']}% / Vol {m_carry['ann_vol_pct']}% / SR {m_carry['sharpe']} / MDD {m_carry['mdd_pct']}%", flush=True)
    print(f"    TSMOM_ALONE(1.5x): {m_tsmom['cagr_pct']}% / Vol {m_tsmom['ann_vol_pct']}% / SR {m_tsmom['sharpe']} / MDD {m_tsmom['mdd_pct']}%", flush=True)
    print(f"    TSMOM70+C30(1.5x): {m_tc['cagr_pct']}% / Vol {m_tc['ann_vol_pct']}% / SR {m_tc['sharpe']} / MDD {m_tc['mdd_pct']}%", flush=True)
    print(f"    CORE80+TC20 vs CORE80+TS20: dSR={dsr_tc['sharpe_diff_point']:+.4f} p={dsr_tc['prob_diff_gt_0']:.3f} sig={dsr_tc['significant_gt_0']}", flush=True)

    # 4B. Real Global Style Factor ETFs via FinanceDataReader
    print("\n  [4B Global Style Factor ETFs (FDR)]", flush=True)
    fac_map = _load_or_fetch_factor_etfs()
    fac_summary: Dict[str, Any] = {"fetched_tickers": sorted(fac_map.keys())}
    if all(k in fac_map for k in ("QUAL", "VLUE", "MTUM", "USMV", "SPY")):
        fac_df = pd.DataFrame({k: fac_map[k] for k in ("QUAL", "VLUE", "MTUM", "USMV")}).dropna().sort_index()
        spy_s = fac_map["SPY"].reindex(fac_df.index).ffill()
        spy_r = spy_s.pct_change(fill_method=None).fillna(0.0)
        us_rf_f = us_rf_d.reindex(fac_df.index).ffill().fillna(0.02 / 252.0)
        w_iv = compute_factor_etf_sleeve_weights(fac_df, mom_tilt_weight=0.0)
        w_ivm = compute_factor_etf_sleeve_weights(fac_df, mom_tilt_weight=0.35)
        r_iv = _sim_weights_series(fac_df, w_iv, us_rf_f, rebal_days=21, rt_cost_bps=12.0)
        r_ivm = _sim_weights_series(fac_df, w_ivm, us_rf_f, rebal_days=21, rt_cost_bps=12.0)
        # Blend 80% Core_USD + 20% Factor ETFs over overlap!
        bt_u = _build_core_backtester(cfgs["USD_1X"], total_friction_multiplier=1.5)
        core_u = pd.Series(bt_u.run_simulation().daily_returns).sort_index()
        core_u.index = pd.to_datetime(core_u.index)
        ov = core_u.index.intersection(r_iv.index)
        b_iv = 0.80 * core_u.loc[ov] + 0.20 * r_iv.loc[ov]
        b_ivm = 0.80 * core_u.loc[ov] + 0.20 * r_ivm.loc[ov]
        dsr_fac = _block_bootstrap_sharpe_diff_ci(
            b_iv.to_numpy(dtype=np.float64), core_u.loc[ov].to_numpy(dtype=np.float64),
            rf_daily=us_rf_d.reindex(ov).fillna(0.02 / 252.0).to_numpy(dtype=np.float64),
            n_boot=2000, block_len=21, seed=42,
        )
        fac_summary.update({
            "window": f"{fac_df.index[0].date()} ~ {fac_df.index[-1].date()}",
            "spy_tr": _series_metrics(spy_r.loc[ov]),
            "factor_invvol": _series_metrics(r_iv.loc[ov]),
            "factor_invvol_mom35": _series_metrics(r_ivm.loc[ov]),
            "core_usd_15x_overlap": _series_metrics(core_u.loc[ov]),
            "core80_factor20_invvol": _series_metrics(b_iv),
            "core80_factor20_mom35": _series_metrics(b_ivm),
            "dsr_core80_factor20_vs_core": dsr_fac,
        })
        print(f"    Overlap {fac_summary['window']} | SPY {_series_metrics(spy_r.loc[ov])['cagr_pct']}%/SR {_series_metrics(spy_r.loc[ov])['sharpe']}", flush=True)
        print(f"    FACTOR_IV: {_series_metrics(r_iv.loc[ov])['cagr_pct']}%/SR {_series_metrics(r_iv.loc[ov])['sharpe']} | CORE_USD: {_series_metrics(core_u.loc[ov])['cagr_pct']}%/SR {_series_metrics(core_u.loc[ov])['sharpe']}", flush=True)
        print(f"    CORE80+FAC20: {_series_metrics(b_iv)['cagr_pct']}%/SR {_series_metrics(b_iv)['sharpe']} (p>CORE={dsr_fac['prob_diff_gt_0']:.3f})", flush=True)
    else:
        fac_summary["status"] = "INSUFFICIENT_FETCHED_FACTOR_ETFS"

    # 4C. Dynamic FX Hedge Budget on KRW_1_45X & KRW_TR_DYNLEV
    print("\n  [4C Dynamic USD/KRW FX Hedge Budget (Carry + 5Y Z-score + VIX Crisis Release)]", flush=True)
    h_dyn = compute_causal_fx_hedge_budget(mac["usdkrw"], mac["us3m"], kr_pct_al, mac["vix"])
    h_static50 = pd.Series(0.50, index=dates)
    fx_results: List[Dict[str, Any]] = []
    sub_windows = {
        "full": ("1996-01-01", "2026-08-31"),
        "krw_strong_03_07": ("2003-01-01", "2007-10-31"),
        "krw_strong_09_12": ("2009-03-01", "2012-12-31"),
        "crisis_2008": ("2008-01-01", "2008-12-31"),
        "crisis_2022": ("2022-01-01", "2022-12-31"),
    }
    for cname in ("KRW_1_45X", "KRW_TR_DYNLEV"):
        bt = _build_core_backtester(cfgs[cname], total_friction_multiplier=1.5)
        r_unh = pd.Series(bt.run_simulation().daily_returns).sort_index()
        r_unh.index = pd.to_datetime(r_unh.index)
        r_s50 = apply_fx_hedge_overlay_to_krw_returns(r_unh, mac["usdkrw"], mac["us3m"], kr_pct_al, h_static50, usd_exposure_frac=0.70)["hedged_returns"]
        r_dhd = apply_fx_hedge_overlay_to_krw_returns(r_unh, mac["usdkrw"], mac["us3m"], kr_pct_al, h_dyn, usd_exposure_frac=0.70)["hedged_returns"]
        for mode_lbl, ser in (("UNHEDGED", r_unh), ("STATIC_50PCT_HEDGE", r_s50), ("DYNAMIC_CARRY_PPP_VIX", r_dhd)):
            win_stats = {}
            for wk, (ws, we) in sub_windows.items():
                sw = ser.loc[(ser.index >= ws) & (ser.index <= we)]
                win_stats[wk] = round(float(((1.0 + sw).prod() - 1.0) * 100.0), 2) if len(sw) > 5 else None
            m = _series_metrics(ser)
            dsr = _block_bootstrap_sharpe_diff_ci(
                ser.to_numpy(dtype=np.float64), r_unh.to_numpy(dtype=np.float64),
                rf_daily=kr_rf_d.reindex(ser.index).fillna(0.03 / 252.0).to_numpy(dtype=np.float64),
                n_boot=2000, block_len=21, seed=42,
            ) if mode_lbl != "UNHEDGED" else None
            fx_results.append({
                "core": cname, "hedge_mode": mode_lbl,
                "metrics_15x": m, "avg_hedge_ratio": round(float(h_dyn.reindex(ser.index).mean()), 3) if "DYNAMIC" in mode_lbl else (0.5 if "50" in mode_lbl else 0.0),
                "subperiod_cum_pct": win_stats, "dsr_vs_unhedged": dsr,
            })
            p_u = dsr["prob_diff_gt_0"] if dsr else float("nan")
            print(
                f"    {cname:14s} {mode_lbl:22s} | {m['cagr_pct']:5.2f}% Vol {m['ann_vol_pct']:5.2f}% SR {m['sharpe']:.2f} MDD {m['mdd_pct']:6.2f}% "
                f"| 03-07:{win_stats['krw_strong_03_07']:+6.1f}% 09-12:{win_stats['krw_strong_09_12']:+6.1f}% 08:{win_stats['crisis_2008']:+5.1f}% 22:{win_stats['crisis_2022']:+5.1f}% | p>unh={p_u:.3f}",
                flush=True,
            )

    out = {
        "experiment": "PRIORITY_4_CURVE_CARRY_FACTOR_ETFS_FX_HEDGE_AB",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "commodity_roll_yield_status": comm_ry_mode,
        "curve_carry_4a": {
            "carry_alone_15x": m_carry,
            "tsmom_alone_15x": m_tsmom,
            "tsmom70_carry30_15x": m_tc,
            "core80_tc20_vs_core80_ts20_dsr": dsr_tc,
        },
        "style_factor_etfs_4b": fac_summary,
        "dynamic_fx_hedge_4c": fx_results,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
