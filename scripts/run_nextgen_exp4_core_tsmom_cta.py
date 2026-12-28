"""
scripts/run_nextgen_exp4_core_tsmom_cta.py — Next-Gen Experiment 4 (SHADOW_ONLY).

Tests adding a strictly causal volatility-scaled Time-Series Momentum (TSMOM / CTA proxy)
trend sleeve onto Core `KRW_TR_DYNLEV` (+ `financing_hurdle_spread_bps=200.0`):
  - Uses 14 real cached liquid futures-proxy panels (1996 ~ 2026-08):
    equities (sp500, nasdaq, europe_stoxx, japan_tse), bonds (tlt, ief, tip),
    commodities (gold, silver, copper, commodity_dbc), FX (dxy_usd, fx_eur, fx_jpy).
  - Causal blended 1m/3m/12m sign trend (T-1 lagged), inverse-vol weighted (target 10% vol).
  - Explicit futures friction (15 bps RT, 22.5 bps at 1.5x stress) + 25 bps/yr repo on shorts.
  - Compares 100/0 Core vs 90/10, 85/15, 80/20, 75/25 (both Long/Flat and Long/Short TSMOM),
    plus 2008 / 2020 Q1 / 2022 crisis alpha and G2 1.5x cost stress vs AA_STATIC!

Outputs: benchmarks/nextgen_exp4_core_tsmom_cta.json
"""

from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Tuple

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
    _series_metrics,
)

CACHE_30Y = REPO_ROOT / "data" / "cache" / "historical_30yr"
TSMOM_FILES = [
    "sp500_panel.parquet", "nasdaq_panel.parquet", "europe_stoxx_panel.parquet", "japan_tse_panel.parquet",
    "tlt_panel.parquet", "ief_panel.parquet", "tip_panel.parquet",
    "gold_panel.parquet", "silver_panel.parquet", "copper_panel.parquet", "commodity_dbc_panel.parquet",
    "dxy_usd_panel.parquet", "fx_eur_panel.parquet", "fx_jpy_panel.parquet",
]


def _build_tsmom_returns(
    dates: pd.DatetimeIndex,
    *,
    allow_short: bool = True,
    target_vol: float = 0.12,
    cost_mult: float = 1.0,
    rebal_days: int = 21,
) -> Tuple[pd.Series, float, float]:
    # Load close prices & USD/KRW FX for strict base-currency matching
    mac = pd.read_parquet(CACHE_30Y / "macro_extended_series.parquet").sort_index()
    mac.index = pd.to_datetime(mac.index)
    usdkrw_r = pd.to_numeric(mac["usdkrw"], errors="coerce").reindex(dates).ffill().pct_change(fill_method=None).fillna(0.0)

    closes: Dict[str, pd.Series] = {}
    for fname in TSMOM_FILES:
        p = CACHE_30Y / fname
        if not p.exists():
            continue
        df = pd.read_parquet(p).sort_index()
        df.index = pd.to_datetime(df.index)
        c = pd.to_numeric(df["Close"], errors="coerce").mask(lambda x: x <= 0, np.nan).reindex(dates).ffill()
        if c.notna().sum() >= 500:
            closes[fname.replace("_panel.parquet", "")] = c

    px_df = pd.DataFrame(closes, index=dates)
    rets_loc_raw = px_df.pct_change(fill_method=None)
    rets_loc = rets_loc_raw.fillna(0.0).clip(-0.30, 0.30)
    # Futures/FX excess return approx: local return minus USD rf (for unfunded futures) + KRW FX impact on cash?
    # Keep funded conservative cash-collateralized futures return in KRW: r_krw = (1+r_loc)*(1+fx)-1?
    # Better: unfunded excess return r_loc - r_rf_usd (cash earns KRW/USD rf separately inside Core blend) ->
    # simply model fully-collateralized KRW return = r_loc + rf_us_cash_drag=0 (unfunded excess + KRW short rate!)
    us3m_s = (pd.to_numeric(mac["us3m"], errors="coerce").reindex(dates).ffill() / 100.0).clip(0.0, 0.25).shift(1).fillna(0.025) / 252.0
    krw_cd_p = CACHE_30Y / "krw_cd91_fred.parquet"
    if krw_cd_p.exists():
        kdf = pd.read_parquet(krw_cd_p)
        kdf["date_available"] = pd.to_datetime(kdf["date_available"])
        k_ser = pd.to_numeric(
            kdf.sort_values("date_available").set_index("date_available")["krw_cd91"],
            errors="coerce",
        ) / 100.0  # FRED IR3TIB01KRM156N is stored in percent (e.g. 5.83 = 5.83%)
        ks = k_ser.clip(0.0, 0.30).reindex(dates, method="ffill").fillna(0.03) / 252.0
    else:
        ks = us3m_s
    # Note: commodity/equity/bond futures excess return = r_loc - us3m (already FX-neutral margin), then add KRW cash yield (cd91)
    excess_r = rets_loc.sub(us3m_s, axis=0)
    vol60 = rets_loc_raw.rolling(60, min_periods=30).std().shift(1) * math.sqrt(252.0)

    # Strictly causal T-1 1m/3m/12m blended trend signal
    s1 = np.sign(px_df.shift(1) / px_df.shift(22) - 1.0)
    s3 = np.sign(px_df.shift(1) / px_df.shift(64) - 1.0)
    s12 = np.sign(px_df.shift(1) / px_df.shift(253) - 1.0)
    sig = 0.20 * s1 + 0.30 * s3 + 0.50 * s12
    if not allow_short:
        sig = sig.clip(lower=0.0)
    sig = sig.where(px_df.shift(1).notna() & rets_loc_raw.shift(1).notna(), np.nan)

    # Monthly rebalance with inverse-vol sizing capped to 2.0x gross notional
    cols = list(px_df.columns)
    n_b = len(dates)
    cur_w = np.zeros(len(cols), dtype=np.float64)
    out = np.zeros(n_b, dtype=np.float64)
    tot_fric_bps = 0.0
    tot_repo_bps = 0.0
    rt_cost_bps = 15.0 * cost_mult
    short_repo_daily = (25.0 * cost_mult / 10_000.0) / 252.0
    ex_mat = excess_r.to_numpy(dtype=np.float64)
    sig_mat = sig.fillna(0.0).to_numpy(dtype=np.float64)
    vol_mat = vol60.to_numpy(dtype=np.float64)
    ks_arr = ks.to_numpy(dtype=np.float64)
    _ = usdkrw_r  # Margin currency is KRW CD91 collateral

    for i in range(n_b):
        # Funded futures collateralized at KRW CD91 + excess futures return
        port_ex = float(np.dot(cur_w, ex_mat[i]))
        short_gross = float(np.sum(np.abs(np.minimum(cur_w, 0.0))))
        repo_drag = short_gross * short_repo_daily
        tot_repo_bps += repo_drag * 10_000.0
        r_day = ks_arr[i] + port_ex - repo_drag
        if i >= 260 and (i % rebal_days == 0):
            valid = np.isfinite(vol_mat[i]) & (vol_mat[i] > 0.02)
            n_v = int(np.sum(valid))
            tgt_w = np.zeros(len(cols), dtype=np.float64)
            if n_v >= 4:
                raw = np.zeros(len(cols), dtype=np.float64)
                # Equal risk budget per active contract, scaled to target_vol / sqrt(n_v/2) conservative diversification
                raw[valid] = sig_mat[i, valid] * (target_vol / np.maximum(vol_mat[i, valid], 0.04)) / n_v * math.sqrt(min(n_v, 6))
                gross = float(np.sum(np.abs(raw)))
                if gross > 1.80:
                    raw *= 1.80 / gross
                tgt_w = raw
            turn = 0.5 * float(np.sum(np.abs(tgt_w - cur_w)))
            drag = turn * 2.0 * (rt_cost_bps / 10_000.0)
            tot_fric_bps += drag * 10_000.0
            r_day -= drag
            cur_w = tgt_w
        out[i] = np.clip(r_day, -0.50, 0.50)

    return pd.Series(out, index=dates), round(tot_fric_bps, 1), round(tot_repo_bps, 1)


def _blend_series(core_r: pd.Series, cta_r: pd.Series, w_core: float, w_cta: float, cost_bps_rt: float = 15.0) -> pd.Series:
    idx = core_r.index.intersection(cta_r.index)
    rc = core_r.loc[idx].to_numpy(dtype=np.float64)
    rt = cta_r.loc[idx].to_numpy(dtype=np.float64)
    wc, wt = w_core, w_cta
    out = np.empty(len(idx), dtype=np.float64)
    for i in range(len(idx)):
        rp = wc * rc[i] + wt * rt[i]
        vc, vt = wc * (1.0 + rc[i]), wt * (1.0 + rt[i])
        tot = vc + vt
        wcd, wtd = (vc / tot, vt / tot) if tot > 0 else (w_core, w_cta)
        if i > 0 and (i % 63 == 0):
            turn = 0.5 * (abs(wcd - w_core) + abs(wtd - w_cta))
            rp -= turn * 2.0 * (cost_bps_rt / 10_000.0)
            wc, wt = w_core, w_cta
        else:
            wc, wt = wcd, wtd
        out[i] = rp
    return pd.Series(out, index=idx)


def main() -> int:
    t0 = time.monotonic()
    print("\n=== NEXT-GEN EXP 4: Core LEGACY46 + TSMOM/CTA Sleeve + DYNFIN_200 ===", flush=True)
    cfgs = _load_verified_core_configs()
    bt_c = _build_core_backtester(cfgs["KRW_TR_DYNLEV"], dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0)
    res_c = bt_c.run_simulation()
    bt_c15 = _build_core_backtester(cfgs["KRW_TR_DYNLEV"], dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0, total_friction_multiplier=1.5)
    res_c15 = bt_c15.run_simulation()
    core_1 = pd.Series(res_c.daily_returns).sort_index()
    core_1.index = pd.to_datetime(core_1.index)
    core_15 = pd.Series(res_c15.daily_returns).sort_index()
    core_15.index = pd.to_datetime(core_15.index)
    aa_15, _ = _build_aa_static_returns(bt_c, cost_mult=1.5)

    dates = core_1.index
    ts_ls_1, f_ls, repo_ls = _build_tsmom_returns(dates, allow_short=True, target_vol=0.12, cost_mult=1.0)
    ts_ls_15, _, _ = _build_tsmom_returns(dates, allow_short=True, target_vol=0.12, cost_mult=1.5)
    ts_lf_1, f_lf, repo_lf = _build_tsmom_returns(dates, allow_short=False, target_vol=0.12, cost_mult=1.0)
    ts_lf_15, _, _ = _build_tsmom_returns(dates, allow_short=False, target_vol=0.12, cost_mult=1.5)

    for nm, sr, fb, rb in [("TSMOM_LONG_SHORT", ts_ls_1, f_ls, repo_ls), ("TSMOM_LONG_FLAT", ts_lf_1, f_lf, repo_lf)]:
        m = _series_metrics(sr)
        corr = float(np.corrcoef(core_1.to_numpy(), sr.to_numpy())[0, 1])
        print(f"  [Standalone {nm:17s}] CAGR {m['cagr_pct']:5.2f}% Vol {m['ann_vol_pct']:5.2f}% SR {m['sharpe']:.2f} MDD {m['mdd_pct']:6.2f}% | 2008={m['gfc_2008']} 2022={m['hike_2022']} | corr={corr:+.3f} | Fric={fb} Repo={rb}", flush=True)

    combos = [
        ("CORE_DYNFIN200_100_0", 1.0, 0.0, ts_ls_1, ts_ls_15),
        ("LS_90_10", 0.90, 0.10, ts_ls_1, ts_ls_15),
        ("LS_85_15", 0.85, 0.15, ts_ls_1, ts_ls_15),
        ("LS_80_20", 0.80, 0.20, ts_ls_1, ts_ls_15),
        ("LS_75_25", 0.75, 0.25, ts_ls_1, ts_ls_15),
        ("LF_85_15", 0.85, 0.15, ts_lf_1, ts_lf_15),
        ("LF_80_20", 0.80, 0.20, ts_lf_1, ts_lf_15),
    ]
    out_map: Dict[str, Any] = {}
    for lbl, wc, wt, t1, t15 in combos:
        b1 = core_1 if wt == 0 else _blend_series(core_1, t1, wc, wt, 15.0)
        b15 = core_15 if wt == 0 else _blend_series(core_15, t15, wc, wt, 22.5)
        m1 = _series_metrics(b1)
        m15 = _series_metrics(b15)
        ci_base = _block_bootstrap_sharpe_diff_ci(b15.to_numpy(), core_15.reindex(b15.index).fillna(0.0).to_numpy(), rf_daily=0.02 / 252.0) if wt > 0 else {}
        ci_aa = _block_bootstrap_sharpe_diff_ci(b15.to_numpy(), aa_15.reindex(b15.index).fillna(0.0).to_numpy(), rf_daily=0.02 / 252.0)
        out_map[lbl] = {
            "cagr_1x_pct": m1["cagr_pct"], "vol_1x_pct": m1["ann_vol_pct"], "sharpe_1x": m1["sharpe"],
            "mdd_pct": m1["mdd_pct"], "gfc_2008": m1["gfc_2008"], "covid_2020_q1": m1["covid_2020_q1"], "hike_2022": m1["hike_2022"],
            "cagr_1_5x_pct": m15["cagr_pct"], "sharpe_1_5x": m15["sharpe"],
            "dsr_1_5x_vs_core": ci_base, "g2_vs_aa_static_1_5x_static_rf": ci_aa,
        }
        pb = f"{ci_base['prob_diff_gt_0']:.3f}" if ci_base else "  -  "
        print(f"  [{lbl:20s}] 1x {m1['cagr_pct']:5.2f}% Vol {m1['ann_vol_pct']:5.2f}% SR {m1['sharpe']:.2f} MDD {m1['mdd_pct']:6.2f}% | 1.5x {m15['cagr_pct']:5.2f}% SR {m15['sharpe']:.2f} | 2022={m1['hike_2022']:+5.1f}% | p>CORE {pb} | p>AA {ci_aa['prob_diff_gt_0']:.3f} (sig={ci_aa['significant_gt_0']})", flush=True)

    # Also test vol-matched leverage upside if LS_80_20 cuts vol vs CORE_100_0
    m_core = out_map["CORE_DYNFIN200_100_0"]
    m_ls80 = out_map["LS_80_20"]
    vol_match_info: Dict[str, Any] = {}
    if m_ls80["vol_1x_pct"] < m_core["vol_1x_pct"] - 0.5:
        lev_scale = min(1.35, m_core["vol_1x_pct"] / max(1.0, m_ls80["vol_1x_pct"]))
        b1_raw = _blend_series(core_1, ts_ls_1, 0.80, 0.20, 15.0)
        b15_raw = _blend_series(core_15, ts_ls_15, 0.80, 0.20, 22.5)
        # Charge realistic KRW CD91 + 50bps repo spread on borrowed slice (lev_scale - 1)
        kdf = pd.read_parquet(CACHE_30Y / "krw_cd91_fred.parquet")
        kdf["date_available"] = pd.to_datetime(kdf["date_available"])
        k_ser = pd.to_numeric(
            kdf.sort_values("date_available").set_index("date_available")["krw_cd91"],
            errors="coerce",
        ) / 100.0  # FRED IR3TIB01KRM156N is stored in percent
        cd_d = (k_ser.clip(0.0, 0.30).reindex(b1_raw.index, method="ffill").fillna(0.03) + 0.005) / 252.0
        vm_1 = (lev_scale * b1_raw - (lev_scale - 1.0) * cd_d).clip(lower=-0.95)
        vm_15 = (lev_scale * b15_raw - (lev_scale - 1.0) * (cd_d + 0.0025 / 252.0)).clip(lower=-0.95)
        mm1 = _series_metrics(vm_1)
        mm15 = _series_metrics(vm_15)
        ci_vm = _block_bootstrap_sharpe_diff_ci(vm_15.to_numpy(), core_15.reindex(vm_15.index).fillna(0.0).to_numpy(), rf_daily=0.02 / 252.0)
        vol_match_info = {
            "lev_scale": round(lev_scale, 3), "cagr_1x_pct": mm1["cagr_pct"], "vol_1x_pct": mm1["ann_vol_pct"],
            "sharpe_1x": mm1["sharpe"], "mdd_pct": mm1["mdd_pct"], "cagr_1_5x_pct": mm15["cagr_pct"],
            "dsr_1_5x_vs_core": ci_vm,
        }
        print(f"  [VOL_MATCHED LS_80_20 x{lev_scale:.2f}] 1x {mm1['cagr_pct']:5.2f}% Vol {mm1['ann_vol_pct']:5.2f}% SR {mm1['sharpe']:.2f} MDD {mm1['mdd_pct']:6.2f}% | 1.5x {mm15['cagr_pct']:5.2f}% | p>CORE {ci_vm['prob_diff_gt_0']:.3f}", flush=True)

    out = BENCH_DIR / "nextgen_exp4_core_tsmom_cta.json"
    out.write_text(json.dumps({
        "experiment": "NEXTGEN_EXP4_CORE_TSMOM_CTA_DYNFIN200",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "tsmom_assets_count": len(TSMOM_FILES),
        "standalone": {
            "TSMOM_LONG_SHORT": {**_series_metrics(ts_ls_1), "friction_bps": f_ls, "repo_bps": repo_ls},
            "TSMOM_LONG_FLAT": {**_series_metrics(ts_lf_1), "friction_bps": f_lf, "repo_bps": repo_lf},
        },
        "blends": out_map,
        "vol_matched_ls_80_20": vol_match_info,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }, indent=2), encoding="utf-8")
    print(f"Saved {out} in {time.monotonic() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
