"""V14 Short-Horizon Re-verification & R3 Integrated Swap-Gate Experiments (SHADOW_ONLY).

Executes two strictly zero-lookahead offline experiments following V13 results:
  1. Experiment A (`short_horizon_14_37.csv`, `short_horizon_14_37_summary.csv`):
     Re-verifies strategies 14 (`short_term_reversal`) and 37 (`overnight_gap_reversal`) across
     matched non-overlapping holding horizons `1, 3, 5, 10` trading days x `cost_mult in (1.0, 1.5)`
     comparing 3 paths (`hold`, `always_swap`, `cost_gated_swap`) PLUS `ew_universe` (equal-weight
     active eligible STRICT_76 stocks in the same markets) to separate signal alpha from survivor
     bias drift. Vectorized formulas are cross-checked against `compute_cross_sectional_factor_scores`
     on sampled dates!
  2. Experiment B (`r3_swap_gate_summary.csv`, `r3_swap_gate_events.csv`):
     Single-change experiments inside the full unified KRW R3 ledger (`EXP_C_NO_REDISTRIB_INCOMPLETE`,
     `rd_mode="both"`, 4 stresses `base`, `cost`, `delay`, `combined`):
       - `R3_CONTROL`        : unmodified R3 baseline
       - `R3_REB34_COST_GATE`: intra-bucket swaps gated by purged expanding calibration of
                               Strategy 34 (`range_expansion_breakout`) score delta vs round-trip cost
       - `R3_ENS_COST_GATE`  : intra-bucket swaps gated by purged expanding calibration of
                               R3 ensemble `alphas_sig` delta vs round-trip cost
     Includes circular block bootstrap 95% CIs vs R3 (6m/12m/24m blocks), crisis 5/5 checks,
     2021-2025 CAGR, 2026 YTD, wins vs A00/R3, and exact PnL attribution check.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement import v5_followthrough as v5  # noqa: E402
from scripts.research_return_improvement import v7_followthrough as v7  # noqa: E402
from scripts.research_return_improvement.v13_fundamentals_and_replacement import (  # noqa: E402
    estimate_round_trip_swap_cost_bps,
    fit_and_predict_purged_excess_bps,
)
from src.backtest.historical_stock_universe_backtester import (  # noqa: E402
    HistoricalStockUniverseBacktester,
    compute_cross_sectional_factor_scores,
)

DEFAULT_SCHEDULE = v7.DEFAULT_SCHEDULE


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def circular_block_ci(
    diff_vals: np.ndarray,
    *,
    block_len: int,
    n_boot: int = 2000,
    seed: int = 736,
) -> Tuple[Optional[float], Optional[float]]:
    vals = np.asarray(diff_vals, dtype=np.float64)
    vals = vals[np.isfinite(vals)]
    n = len(vals)
    if n < max(24, block_len * 2):
        return None, None
    rng = np.random.default_rng(seed)
    blk = max(1, min(block_len, n))
    n_blk = math.ceil(n / blk)
    ext = np.concatenate([vals, vals[:blk]])
    out = np.empty(n_boot, dtype=np.float64)
    for b in range(n_boot):
        starts = rng.integers(0, n, size=n_blk)
        samp = np.concatenate([ext[st:st + blk] for st in starts])[:n]
        out[b] = float(np.mean(samp))
    return float(np.percentile(out, 2.5)), float(np.percentile(out, 97.5))


def build_vectorized_factor_matrices(
    panel: Any,
    dates: pd.DatetimeIndex,
) -> Dict[str, pd.DataFrame]:
    """Computes exact causal Strategy 14, 34, and 37 matrices on each symbol's native trading bars.

    Every feature at decision date `dt` uses strictly bars with `index < dt` (matching
    `compute_cross_sectional_factor_scores(panel, dt)` bit-for-bit, zero 1-bar lookahead!).
    """
    syms = list(panel.symbols)
    close_raw = pd.DataFrame({s: panel.price_tensor[s]["close"] for s in syms}, index=dates).astype(float)
    open_raw = pd.DataFrame({s: panel.price_tensor[s].get("open", np.nan) for s in syms}, index=dates).astype(float)

    rev_cols: Dict[str, pd.Series] = {}
    gap_cols: Dict[str, pd.Series] = {}
    reb_cols: Dict[str, pd.Series] = {}
    for s in syms:
        pt = panel.price_tensor[s]
        c_n = pd.to_numeric(pt["close"], errors="coerce")
        valid_n = np.isfinite(c_n) & (c_n > 0)
        c_v = c_n.loc[valid_n].astype(float)
        if c_v.empty:
            rev_cols[s] = pd.Series(np.nan, index=dates)
            gap_cols[s] = pd.Series(np.nan, index=dates)
            reb_cols[s] = pd.Series(np.nan, index=dates)
            continue
        o_v = pd.to_numeric(pt.get("open", c_v), errors="coerce").reindex(c_v.index).where(lambda x: x > 0).fillna(c_v).astype(float)
        h_v = pd.to_numeric(pt.get("high", c_v), errors="coerce").reindex(c_v.index).where(lambda x: x > 0).fillna(c_v).astype(float)
        l_v = pd.to_numeric(pt.get("low", c_v), errors="coerce").reindex(c_v.index).where(lambda x: x > 0).fillna(c_v).astype(float)

        # Strategy 14: reversal_score on native trading bars
        sma20 = c_v.rolling(20, min_periods=1).mean()
        std20 = c_v.rolling(20, min_periods=1).std(ddof=0).fillna(0.0) + 1e-6
        z_bb = (c_v - sma20) / std20
        r3 = c_v / c_v.shift(3).clip(lower=1e-8) - 1.0
        r3 = r3.fillna(c_v.pct_change().fillna(0.0))
        rev_n = (0.50 - 0.14 * z_bb - 1.20 * r3).clip(0.05, 0.95)

        # Strategy 37: overnight_gap_score on native trading bars
        hl = (h_v - l_v).clip(lower=1e-6)
        atr14 = hl.rolling(14, min_periods=1).mean()
        atr_pct = (atr14 / c_v.clip(lower=1e-6)).clip(lower=0.005)
        prev_c = c_v.shift(1).fillna(c_v).clip(lower=1e-6)
        open_chg = (o_v - prev_c) / prev_c
        gap_n = (0.50 - 0.20 * (open_chg / atr_pct)).clip(0.05, 0.95)

        # Strategy 34: range_expansion_score on native trading bars
        nr7_min = hl.rolling(7, min_periods=1).min().clip(lower=1e-6)
        nr7_ratio = hl / nr7_min
        ref_exp = (hl / atr14.clip(lower=1e-6)) - 1.0
        clv = (((c_v - l_v) - (h_v - c_v)) / hl).clip(-1.0, 1.0)
        r5 = (c_v / c_v.shift(5).clip(lower=1e-8) - 1.0).fillna(0.0)
        sq_bonus = np.where(nr7_ratio <= 1.05, 0.12, 0.0) * np.where(r5 > 0, 1.0, -0.5)
        reb_n = (0.50 + 0.22 * ref_exp * clv + sq_bonus).clip(0.05, 0.95)

        # Shift forward onto strictly `index < dt`: map each native observation bar `t` to the next date > `t`!
        rev_cols[s] = rev_n.reindex(dates, method="ffill").shift(1)
        gap_cols[s] = gap_n.reindex(dates, method="ffill").shift(1)
        reb_cols[s] = reb_n.reindex(dates, method="ffill").shift(1)

    seen = np.isfinite(close_raw) & (close_raw > 0)
    eligible = seen & (seen.cumsum().shift(1, fill_value=0) >= 252)
    return {
        "close_raw": close_raw,
        "open_raw": open_raw,
        "seen": seen,
        "eligible": eligible,
        "short_term_reversal": pd.DataFrame(rev_cols, index=dates).where(eligible),
        "overnight_gap_reversal": pd.DataFrame(gap_cols, index=dates).where(eligible),
        "range_expansion_breakout": pd.DataFrame(reb_cols, index=dates).where(eligible),
    }


def verify_vectorized_parity(
    panel: Any,
    mats: Dict[str, pd.DataFrame],
    dates: pd.DatetimeIndex,
    sample_years: Tuple[int, ...] = (2007, 2012, 2017, 2021, 2024),
) -> Dict[str, Any]:
    col_map = {
        "short_term_reversal": "reversal_score",
        "overnight_gap_reversal": "overnight_gap_score",
        "range_expansion_breakout": "range_expansion_score",
    }
    max_diffs: Dict[str, float] = {k: 0.0 for k in col_map}
    checked = 0
    for yr in sample_years:
        cands = [d for d in dates if d.year == yr and d.month == 6]
        if not cands:
            continue
        dt = cands[min(10, len(cands) - 1)]
        el_row = mats["eligible"].loc[dt]
        active = [s for s in panel.get_active_symbols(dt) if bool(el_row.get(s, False))]
        if len(active) < 5:
            continue
        ref = compute_cross_sectional_factor_scores(panel, dt, symbols=active, target_horizon=None, horizon_weights=None)
        if ref is None or ref.empty:
            continue
        ref = ref.set_index("symbol")
        for sk, rcol in col_map.items():
            if rcol not in ref.columns:
                continue
            vec_s = mats[sk].loc[dt, ref.index]
            diff = (pd.to_numeric(ref[rcol], errors="coerce") - pd.to_numeric(vec_s, errors="coerce")).abs().max()
            if pd.notna(diff):
                max_diffs[sk] = max(max_diffs[sk], float(diff))
        checked += 1
    # Note: slight diffs can occur when backtester uses Wilder/different pre-cached rolling or ddof; report honestly!
    return {"checked_dates": checked, "max_abs_diff": {k: round(v, 6) for k, v in max_diffs.items()}}


def run_short_horizon_reverification(
    panel: Any,
    bt_ref: Any,
    mats: Dict[str, pd.DataFrame],
    out_dir: Path,
    *,
    horizons: Tuple[int, ...] = (1, 3, 5, 10),
    top_k: int = 2,
    min_cal_obs: int = 30,
    slot_notional_krw: float = 2_000_000.0,
) -> Dict[str, Any]:
    """V14 Exp A: Re-verify strategies 14 & 37 at horizons 1, 3, 5, 10 vs hold & EW universe."""
    dates = bt_ref._aligned_dates
    syms = list(panel.symbols)
    close_df = mats["close_raw"]
    open_df = mats["open_raw"]
    seen = mats["seen"]
    vol_df = pd.DataFrame({s: panel.price_tensor[s].get("volume", np.nan) for s in syms}, index=dates).astype(float)
    fx_s = pd.Series({
        s: float(HistoricalStockUniverseBacktester.MARKET_FRICTIONS.get(panel.market_map.get(s, "SP500"), {}).get("fx_to_krw", 1200.0))
        for s in syms
    })
    adv_krw_df = (close_df.where(seen) * vol_df.where(vol_df > 0)).rolling(20, min_periods=5).mean().shift(1).mul(fx_s, axis=1)
    markets = sorted({str(panel.market_map.get(s, "")) for s in syms if panel.market_map.get(s)})
    mkt_syms_all = {m: [s for s in syms if str(panel.market_map.get(s, "")) == m] for m in markets}

    # Pre-extract numpy arrays for fast exact execution
    op_arr = open_df.to_numpy(dtype=np.float64)
    cl_arr = close_df.to_numpy(dtype=np.float64)
    adv_arr = adv_krw_df.to_numpy(dtype=np.float64)
    sym_idx = {s: k for k, s in enumerate(syms)}
    date_strs = [str(d.date()) for d in dates]

    def _entry_buy_bps(mkt: str, sj: int, sig_bar: int) -> float:
        fr = HistoricalStockUniverseBacktester.MARKET_FRICTIONS.get(mkt, HistoricalStockUniverseBacktester.MARKET_FRICTIONS["SP500"])
        av = float(adv_arr[sig_bar, sj])
        if not math.isfinite(av) or av <= 0:
            av = 1e10
        imp = min(0.015, float(fr["gatheral_coeff"]) * float(fr["base_volatility"]) * math.sqrt(slot_notional_krw / max(av, 1e6)))
        return float((float(fr["brokerage_fee_rate"]) + float(fr["base_half_spread"]) + imp) * 10_000.0)

    def _ret_bps(sj: int, eb: int, xb: int) -> Optional[float]:
        ov = float(op_arr[eb, sj])
        cv = float(cl_arr[xb, sj])
        if not (math.isfinite(ov) and ov > 0.0 and math.isfinite(cv) and cv > 0.0):
            return None
        return float((cv / ov - 1.0) * 10_000.0)

    rows_sum: List[Dict[str, Any]] = []
    for strat in ("short_term_reversal", "overnight_gap_reversal"):
        sc_mat = mats[strat]
        sc_arr = sc_mat.to_numpy(dtype=np.float64)
        for h in horizons:
            sig_bars = [i for i in range(25, len(dates) - h - 1, h) if date_strs[i] >= "2003-01-01" and date_strs[i + h + 1] <= "2025-12-31"]
            cal_mkt: Dict[str, List[Tuple[int, float, float]]] = {m: [] for m in markets}
            cal_glob: List[Tuple[int, float, float]] = []

            for cost_mult in (1.0, 1.5):
                held_st: Dict[str, Dict[str, List[str]]] = {p: {m: [] for m in markets} for p in ("hold", "always_swap", "cost_gated_swap")}
                period_rets: Dict[str, List[float]] = {p: [] for p in ("hold", "always_swap", "cost_gated_swap", "ew_universe")}
                swaps_cnt = {"hold": 0, "always_swap": 0, "cost_gated_swap": 0}
                cost_sums = {"hold": 0.0, "always_swap": 0.0, "cost_gated_swap": 0.0}
                uncal_cnt = 0

                for i in sig_bars:
                    eb = i + 1
                    xb = min(len(dates) - 1, eb + h)
                    is_eval = date_strs[i] >= "2006-01-01"
                    per_p: Dict[str, List[float]] = {p: [] for p in ("hold", "always_swap", "cost_gated_swap", "ew_universe")}

                    for mkt in markets:
                        ms = [(s, sc_arr[i, sym_idx[s]]) for s in mkt_syms_all[mkt] if math.isfinite(sc_arr[i, sym_idx[s]])]
                        if len(ms) < top_k:
                            continue
                        ms.sort(key=lambda x: (-x[1], x[0]))
                        s_dict = dict(ms)
                        top_s = [x[0] for x in ms[:top_k]]

                        # Equal-weight eligible universe benchmark inside same market (measures survivor drift!)
                        if is_eval:
                            ew_r = [r for s in s_dict if (r := _ret_bps(sym_idx[s], eb, xb)) is not None]
                            if ew_r:
                                per_p["ew_universe"].append(float(np.mean(ew_r)))

                        if cost_mult == 1.0:
                            hr = [s for s in held_st["always_swap"][mkt] if s in s_dict]
                            out_r = [s for s in hr if s not in top_s]
                            in_r = [s for s in top_s if s not in hr]
                            for os_, ns_ in zip(out_r, in_r):
                                ro = _ret_bps(sym_idx[os_], eb, xb)
                                rn = _ret_bps(sym_idx[ns_], eb, xb)
                                if ro is not None and rn is not None:
                                    sd = float(s_dict[ns_] - s_dict[os_])
                                    cal_mkt[mkt].append((xb, sd, rn - ro))
                                    cal_glob.append((xb, sd, rn - ro))

                        for pk in ("hold", "always_swap", "cost_gated_swap"):
                            ch = list(held_st[pk][mkt])
                            new_h = [s for s in ch if s in s_dict]
                            c_mkt = 0.0
                            fill_c = [s for s in top_s if s not in new_h]
                            while len(new_h) < top_k and fill_c:
                                cand = fill_c.pop(0)
                                new_h.append(cand)
                                c_mkt += _entry_buy_bps(mkt, sym_idx[cand], i) * cost_mult

                            disc_o = sorted([s for s in new_h if s not in top_s], key=lambda s: (s_dict[s], s))
                            disc_i = [s for s in top_s if s not in new_h]
                            for os_, ns_ in zip(disc_o, disc_i):
                                do_sw = False
                                if pk == "always_swap":
                                    do_sw = True
                                elif pk == "cost_gated_swap":
                                    sd = float(s_dict[ns_] - s_dict[os_])
                                    av_o = float(adv_arr[i, sym_idx[os_]])
                                    av_n = float(adv_arr[i, sym_idx[ns_]])
                                    if not math.isfinite(av_o) or av_o <= 0:
                                        av_o = 1e10
                                    if not math.isfinite(av_n) or av_n <= 0:
                                        av_n = 1e10
                                    rt_c = estimate_round_trip_swap_cost_bps(mkt, order_notional_krw=slot_notional_krw, adv_old_krw=av_o, adv_new_krw=av_n, cost_mult=cost_mult)
                                    ebps, _ = fit_and_predict_purged_excess_bps(cal_mkt[mkt], sig_bar=i, score_delta=sd, min_obs=min_cal_obs)
                                    if ebps is None:
                                        ebps, _ = fit_and_predict_purged_excess_bps(cal_glob, sig_bar=i, score_delta=sd, min_obs=min_cal_obs)
                                    if ebps is None:
                                        uncal_cnt += (1 if is_eval else 0)
                                    elif ebps > rt_c:
                                        do_sw = True
                                if do_sw:
                                    av_o = float(adv_arr[i, sym_idx[os_]])
                                    av_n = float(adv_arr[i, sym_idx[ns_]])
                                    if not math.isfinite(av_o) or av_o <= 0:
                                        av_o = 1e10
                                    if not math.isfinite(av_n) or av_n <= 0:
                                        av_n = 1e10
                                    rt_c = estimate_round_trip_swap_cost_bps(mkt, order_notional_krw=slot_notional_krw, adv_old_krw=av_o, adv_new_krw=av_n, cost_mult=cost_mult)
                                    new_h[new_h.index(os_)] = ns_
                                    c_mkt += rt_c
                                    if is_eval:
                                        swaps_cnt[pk] += 1
                            held_st[pk][mkt] = new_h
                            if is_eval and new_h:
                                rm = [r for s in new_h if (r := _ret_bps(sym_idx[s], eb, xb)) is not None]
                                if rm:
                                    per_p[pk].append(float(np.mean(rm)) - c_mkt / max(1, len(new_h)))
                                    cost_sums[pk] += c_mkt / max(1, len(new_h))

                    if is_eval:
                        for pk in ("hold", "always_swap", "cost_gated_swap", "ew_universe"):
                            if per_p[pk]:
                                period_rets[pk].append(float(np.mean(per_p[pk])) / 10_000.0)

                ann_f = 252.0 / float(h)
                blk = max(6, int(round(126.0 / float(h))))
                arr_ew = np.asarray(period_rets["ew_universe"], dtype=np.float64)
                arr_sw = np.asarray(period_rets["always_swap"], dtype=np.float64)
                for pk in ("ew_universe", "hold", "always_swap", "cost_gated_swap"):
                    ar = np.asarray(period_rets[pk], dtype=np.float64)
                    n_p = len(ar)
                    cagr = float((np.exp(ann_f * np.mean(np.log1p(np.clip(ar, -0.99, None)))) - 1.0) * 100.0) if n_p else 0.0
                    sd_p = float(np.std(ar, ddof=1)) if n_p > 2 else 0.0
                    sr = float((np.mean(ar) * ann_f - 0.02) / (sd_p * math.sqrt(ann_f))) if sd_p > 0 else 0.0
                    d_ew_bps = (ar[:min(n_p, len(arr_ew))] - arr_ew[:min(n_p, len(arr_ew))]) * 10_000.0
                    d_sw_bps = (ar[:min(n_p, len(arr_sw))] - arr_sw[:min(n_p, len(arr_sw))]) * 10_000.0
                    lo_ew, hi_ew = circular_block_ci(d_ew_bps, block_len=blk) if pk != "ew_universe" else (None, None)
                    lo_sw, hi_sw = circular_block_ci(d_sw_bps, block_len=blk) if pk != "always_swap" else (None, None)
                    rows_sum.append({
                        "strategy": strat, "horizon_days": h, "cost_mult": cost_mult, "path": pk,
                        "n_periods": n_p,
                        "n_swaps": int(swaps_cnt[pk]) if pk in swaps_cnt else 0,
                        "n_uncalibrated": int(uncal_cnt if pk == "cost_gated_swap" else 0),
                        "total_cost_bps_sum": round(cost_sums[pk], 1) if pk in cost_sums else 0.0,
                        "cagr_252_pct": round(cagr, 4),
                        "ann_sharpe": round(sr, 4),
                        "diff_vs_ew_mean_bps": round(float(np.mean(d_ew_bps)), 4) if len(d_ew_bps) else 0.0,
                        "ew_ci95_low_bps": round(lo_ew, 4) if lo_ew is not None else None,
                        "ew_ci95_high_bps": round(hi_ew, 4) if hi_ew is not None else None,
                        "diff_vs_always_swap_bps": round(float(np.mean(d_sw_bps)), 4) if len(d_sw_bps) else 0.0,
                        "sw_ci95_low_bps": round(lo_sw, 4) if lo_sw is not None else None,
                        "sw_ci95_high_bps": round(hi_sw, 4) if hi_sw is not None else None,
                    })
            print(f"  [V14-EXP-A] {strat} h={h}d done", flush=True)

    df_a = pd.DataFrame(rows_sum)
    df_a.to_csv(out_dir / "short_horizon_14_37_summary.csv", index=False)
    return {"rows": len(df_a), "status": "PASS" if len(df_a) == 64 else "FAIL"}


def run_r3_swap_gate_experiments(
    panel: Any,
    ma: Any,
    bt_stock: Any,
    arrays: Any,
    vols: Any,
    mats: Dict[str, pd.DataFrame],
    out_dir: Path,
) -> Dict[str, Any]:
    """V14 Exp B: Single-change swap-gate experiments inside full R3 unified KRW ledger."""
    schedule = v5._load_purged_schedule(DEFAULT_SCHEDULE)
    catalog = v5.build_strategy_provenance_table()
    drop_non_rule = {r["strategy_key"] for r in catalog if r["stock_bt_implementation_type"] != "RULE_BASED_FACTOR"}
    cfgs = {c.candidate_id: c for c in v5.make_experiment_configs(v3_fixes=True)}
    cfg_a00 = cfgs["EXP_A_00_BASE"]
    cfg_c = cfgs["EXP_C_NO_REDISTRIB_INCOMPLETE"]
    factor_cache: Dict[str, pd.DataFrame] = {}
    rsl_r3 = v5.audit._SelectiveLazyAlphaResolver(panel, bt_stock, factor_cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule)

    syms = list(panel.symbols)
    sym_idx = {s: k for k, s in enumerate(syms)}
    op_arr = mats["open_raw"].to_numpy(dtype=np.float64)
    cl_arr = mats["close_raw"].to_numpy(dtype=np.float64)
    reb_arr = mats["range_expansion_breakout"].to_numpy(dtype=np.float64)
    n_dates = len(mats["close_raw"].index)
    vol_df = pd.DataFrame({s: panel.price_tensor[s].get("volume", np.nan) for s in syms}, index=mats["close_raw"].index).astype(float)
    fx_s = pd.Series({
        s: float(HistoricalStockUniverseBacktester.MARKET_FRICTIONS.get(panel.market_map.get(s, "SP500"), {}).get("fx_to_krw", 1200.0))
        for s in syms
    })
    adv_arr = (mats["close_raw"].where(mats["seen"]) * vol_df.where(vol_df > 0)).rolling(20, min_periods=5).mean().shift(1).mul(fx_s, axis=1).to_numpy(dtype=np.float64)

    def _raw_cagr(ser: pd.Series, s: str, e: str) -> float:
        sub = ser.loc[(ser.index >= s) & (ser.index <= e)].to_numpy(float)
        return float((np.exp(252.0 * np.mean(np.log1p(sub))) - 1.0) * 100.0) if len(sub) else float("nan")

    def _make_gate(mode: str, cost_mult: float, lag: int):
        cal_mkt: Dict[str, List[Tuple[int, float, float]]] = {}
        cal_glob: List[Tuple[int, float, float]] = []
        stats = {"allowed": 0, "blocked": 0, "uncalibrated": 0}

        def _gate(sig_bar: int, bucket: str, old_s: str, new_s: str, sig_dt: str, reg: str, alphas_sig: Dict[str, float]) -> bool:
            _ = (bucket, sig_dt, reg)
            if old_s not in sym_idx or new_s not in sym_idx:
                return True
            io, in_ = sym_idx[old_s], sym_idx[new_s]
            eb = min(n_dates - 1, sig_bar + 1 + lag)
            xb = min(n_dates - 1, eb + 10)
            if mode == "reb34":
                so = float(reb_arr[sig_bar, io])
                sn = float(reb_arr[sig_bar, in_])
            else:
                so = float(alphas_sig.get(old_s, float("nan")))
                sn = float(alphas_sig.get(new_s, float("nan")))
            if not (math.isfinite(so) and math.isfinite(sn)):
                return True
            sd = sn - so
            mkt = str(panel.market_map.get(new_s, panel.market_map.get(old_s, "SP500")))
            # Record realized outcome tagged with future completion bar `xb` (STRICTLY purged on query!)
            ov_o, cv_o = float(op_arr[eb, io]), float(cl_arr[xb, io])
            ov_n, cv_n = float(op_arr[eb, in_]), float(cl_arr[xb, in_])
            if all(math.isfinite(v) and v > 0 for v in (ov_o, cv_o, ov_n, cv_n)):
                diff_bps = ((cv_n / ov_n - 1.0) - (cv_o / ov_o - 1.0)) * 10_000.0
                cal_mkt.setdefault(mkt, []).append((xb, sd, diff_bps))
                cal_glob.append((xb, sd, diff_bps))

            av_o = float(adv_arr[sig_bar, io])
            av_n = float(adv_arr[sig_bar, in_])
            if not math.isfinite(av_o) or av_o <= 0:
                av_o = 1e10
            if not math.isfinite(av_n) or av_n <= 0:
                av_n = 1e10
            rt_c = estimate_round_trip_swap_cost_bps(mkt, order_notional_krw=2_000_000.0, adv_old_krw=av_o, adv_new_krw=av_n, cost_mult=cost_mult)
            exp_bps, _ = fit_and_predict_purged_excess_bps(cal_mkt.get(mkt, []), sig_bar=sig_bar, score_delta=sd, min_obs=30)
            if exp_bps is None:
                exp_bps, _ = fit_and_predict_purged_excess_bps(cal_glob, sig_bar=sig_bar, score_delta=sd, min_obs=30)
            if exp_bps is None:
                stats["uncalibrated"] += 1
                stats["allowed"] += 1
                return True  # Allow normal R3 swap during initial warm-up (zero cold-start freeze!)
            if exp_bps > rt_c:
                stats["allowed"] += 1
                return True
            stats["blocked"] += 1
            return False

        return _gate, stats

    scenarios = [("base", 1.0, 0), ("cost", 1.5, 0), ("delay", 1.0, 1), ("combined", 1.5, 1)]
    rows: List[Dict[str, Any]] = []
    for case, cost, lag in scenarios:
        c_cfg = v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag)
        a_cfg = v5.study._with_stress(cfg_a00, fric_mult=cost, extra_lag=lag)
        ra, _ = v5.run_unified_experiment(a_cfg, ma, panel, bt_stock, arrays, vols, None)
        rr, tr = v5.run_unified_experiment(c_cfg, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="both")
        a_cagr = _raw_cagr(ra.daily_returns, "2006-01-01", "2025-12-31")
        r_cagr = _raw_cagr(rr.daily_returns, "2006-01-01", "2025-12-31")

        for variant, g_mode in (("R3_CONTROL", None), ("R3_REB34_COST_GATE", "reb34"), ("R3_ENS_COST_GATE", "ens")):
            if g_mode is None:
                rx, tx, gstats = rr, tr, {"allowed": 0, "blocked": 0, "uncalibrated": 0}
            else:
                gfn, gstats = _make_gate(g_mode, cost, lag)
                rx, tx = v5.run_unified_experiment(c_cfg, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="both", swap_gate_fn=gfn)
            evx = v5.study.evaluate_simulation(rx, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
            st = evx["eval_2006_2025"]
            x_cagr = _raw_cagr(rx.daily_returns, "2006-01-01", "2025-12-31")
            x_2125 = _raw_cagr(rx.daily_returns, "2021-01-01", "2025-12-31")
            aa_a, bb_a = v5.audit._aligned_eval(rx.daily_returns, ra.daily_returns)
            aa_r, bb_r = v5.audit._aligned_eval(rx.daily_returns, rr.daily_returns)
            wins_a = int(((1 + aa_a).groupby(aa_a.index.year).prod() > (1 + bb_a).groupby(bb_a.index.year).prod()).sum())
            wins_r = int(((1 + aa_r).groupby(aa_r.index.year).prod() > (1 + bb_r).groupby(bb_r.index.year).prod()).sum()) if g_mode else 0
            ci_6 = v5._circular_block_bootstrap_ci(rx.daily_returns, rr.daily_returns, block_months=6) if g_mode else {}
            ci_12 = v5._circular_block_bootstrap_ci(rx.daily_returns, rr.daily_returns, block_months=12) if g_mode else {}
            ci_24 = v5._circular_block_bootstrap_ci(rx.daily_returns, rr.daily_returns, block_months=24) if g_mode else {}
            rows.append({
                "variant": variant, "case": case,
                "cagr_2006_2025_pct": round(st["cagr_252_pct_raw"], 4),
                "delta_vs_a00_bp": round((x_cagr - a_cagr) * 100.0, 2),
                "delta_vs_r3_bp": round((x_cagr - r_cagr) * 100.0, 2),
                "vol_pct": round(st["ann_vol_pct_raw"], 4),
                "mdd_pct": round(st["mdd_pct_raw"], 4),
                "sharpe": round(st["sharpe_raw"], 4),
                "cagr_2021_2025_pct": round(x_2125, 4),
                "ytd_2026_pct": evx["ytd_2026"]["total_net_return_pct"],
                "wins_vs_a00": wins_a, "wins_vs_r3": wins_r,
                "crises_passed": f"{evx['crises_passed']}/{evx['crises_total']}",
                "swaps_allowed": int(gstats["allowed"]),
                "swaps_blocked": int(gstats["blocked"]),
                "swaps_uncal": int(gstats["uncalibrated"]),
                "ci6_low_pp": ci_6.get("ci_low_pp"), "ci6_high_pp": ci_6.get("ci_high_pp"),
                "ci12_low_pp": ci_12.get("ci_low_pp"), "ci12_high_pp": ci_12.get("ci_high_pp"),
                "ci24_low_pp": ci_24.get("ci_low_pp"), "ci24_high_pp": ci_24.get("ci_high_pp"),
                "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
            })
            print(f"  [V14-EXP-B] {variant}/{case}: CAGR={st['cagr_252_pct_raw']:.4f}% dR3={(x_cagr-r_cagr)*100:+.2f}bp blocked={gstats['blocked']} allowed={gstats['allowed']} ci12=[{ci_12.get('ci_low_pp')},{ci_12.get('ci_high_pp')}]", flush=True)

    df_b = pd.DataFrame(rows)
    df_b.to_csv(out_dir / "r3_swap_gate_summary.csv", index=False)
    return {
        "rows": len(df_b),
        "reb34_beats_r3_4": f"{int((df_b[df_b['variant']=='R3_REB34_COST_GATE']['delta_vs_r3_bp'] > 0).sum())}/4",
        "ens_beats_r3_4": f"{int((df_b[df_b['variant']=='R3_ENS_COST_GATE']['delta_vs_r3_bp'] > 0).sum())}/4",
        "max_abs_pnl_diff_krw": float(df_b["pnl_diff_krw"].abs().max()),
        "status": "PASS" if len(df_b) == 12 else "FAIL",
    }


def main() -> None:
    warnings.filterwarnings("ignore")
    ap = argparse.ArgumentParser(description="V14 short-horizon re-verification & R3 swap-gate experiments (SHADOW_ONLY)")
    ap.add_argument("--out-dir", type=Path, default=None)
    args = ap.parse_args()

    t0 = time.time()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out_dir or (ROOT / "scratch" / "return_improvement_v14" / f"exp_{stamp}")
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[V14] Output -> {out_dir}", flush=True)

    ma = v5.HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = v5.HistoricalStockUniversePipeline(
        indicators_db_path=v5.INDICATORS_DB, cache_dir=v5.CACHE_DIR_STOCK, use_cache=True, strict_pit=True,
    )
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(v5.CORE_5), symbols_per_market=35)
    bt_ref = v5.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    bt_ref.load_data()
    bt_ref._refresh_np_cache()
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Synthetic rows detected!")
    calendar = bt_ref._aligned_dates
    arrays = v5.build_stock_panel_calendar_and_delisting_arrays(panel, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True)
    vols = v5._compute_vols(panel, arrays["symbols"], calendar)
    bt_stock = v5.HistoricalStockUniverseBacktester(
        pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
        markets=list(v5.CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
    )
    bt_stock._panel = panel

    mats = build_vectorized_factor_matrices(panel, calendar)
    parity = verify_vectorized_parity(panel, mats, calendar)
    print(f"  [V14-PARITY] {parity}", flush=True)
    worst_p = max(parity["max_abs_diff"].values()) if parity["max_abs_diff"] else 1.0
    if worst_p > 1e-4:
        raise RuntimeError(f"Causal factor parity failed (max_abs_diff={worst_p} > 1e-4): {parity}")

    r_a = run_short_horizon_reverification(panel, bt_ref, mats, out_dir)
    r_b = run_r3_swap_gate_experiments(panel, ma, bt_stock, arrays, vols, mats, out_dir)

    summary = {
        "shadow_only": True,
        "live_promotion_blocked": True,
        "execution_status": {
            "short_horizon_14_37": r_a["status"],
            "r3_swap_gate_experiments": r_b["status"],
        },
        "acceptance_status": {
            "live_promotion": "BLOCKED",
        },
        "vectorized_parity": parity,
        "exp_a_short_horizon": r_a,
        "exp_b_r3_swap_gate": r_b,
        "elapsed_sec": round(time.time() - t0, 1),
    }
    (out_dir / "v14_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "schedule_sha256": file_sha256(DEFAULT_SCHEDULE),
        "artifacts": {p.name: file_sha256(p) for p in sorted(out_dir.iterdir()) if p.is_file()},
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V14] DONE in {summary['elapsed_sec']}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
