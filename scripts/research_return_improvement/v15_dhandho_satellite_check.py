"""V15 Dhandho-Style Small-Sleeve Asymmetric Surge Satellite Check (SHADOW_ONLY).

Tests whether carving out 5% or 10% of portfolio NAV into high-surge-candidate stocks
(`surge`, `short_squeeze`, `gamma_squeeze`, `vcp_rule`, `range_expansion_breakout`)
with strict asymmetric stop-loss / take-profit rules raises total net CAGR/Sharpe
when blended with `A00` (95/5 or 90/10) and `R3` (95/5 or 90/10).

Strict realism & zero lookahead:
  - Scores come directly from `compute_cross_sectional_factor_scores(panel, dt)` (`index < dt`).
  - Entry at next-day `Open[sig_bar + 1]` on raw observed bars only (`>= 252` prior obs).
  - Conservative intrabar exit: gap-down open <= stop fills at `Open`; same-bar stop+target
    assumes stop hits first; gap-up open >= target fills at `Open`.
  - Exact statutory round-trip friction from `MARKET_FRICTIONS` + Gatheral sqrt impact (1.0x & 1.5x).
  - Compares against passive `EW_STRICT76` over identical non-overlapping windows to expose
    survivor-bias drift!
"""
from __future__ import annotations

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
from src.backtest.historical_stock_universe_backtester import (  # noqa: E402
    HistoricalStockUniverseBacktester,
    compute_cross_sectional_factor_scores,
)

REVIEW_100M_DIR = ROOT / "scratch" / "return_improvement_v11" / "review_ba736c79"
CAND_STRATS: Tuple[Tuple[str, str], ...] = (
    ("surge", "surge_score"),
    ("short_squeeze", "short_squeeze_score"),
    ("gamma_squeeze", "gamma_squeeze_score"),
    ("vcp_rule", "vcp_rule_score"),
    ("range_expansion_breakout", "range_expansion_score"),
)
EXIT_PROFILES: Tuple[Tuple[str, Optional[float], Optional[float], int], ...] = (
    ("SL5_TP15_H10", -0.05, 0.15, 10),
    ("NO_SL_H10", None, None, 10),
    ("SL5_TP25_H20", -0.05, 0.25, 20),
    ("SL7_TP25_H20", -0.07, 0.25, 20),
)


def _sim_trade(
    op_a: np.ndarray,
    hi_a: np.ndarray,
    lo_a: np.ndarray,
    cl_a: np.ndarray,
    eb: int,
    max_hold: int,
    stop_pct: Optional[float],
    tp_pct: Optional[float],
) -> Optional[Tuple[float, int, str]]:
    """Simulates single long trade entering at Open[eb] with conservative gap/intrabar exit."""
    n = len(cl_a)
    if eb >= n:
        return None
    entry = float(op_a[eb])
    if not (math.isfinite(entry) and entry > 0.0):
        return None
    stop_px = entry * (1.0 + stop_pct) if stop_pct is not None else -1.0
    tp_px = entry * (1.0 + tp_pct) if tp_pct is not None else float("inf")
    last_bar = min(n - 1, eb + max_hold - 1)
    for b in range(eb, last_bar + 1):
        ob, hb, lb, cb = float(op_a[b]), float(hi_a[b]), float(lo_a[b]), float(cl_a[b])
        if not (math.isfinite(cb) and cb > 0.0):
            continue
        # Day-open gap checks (skip stop check against entry open itself on bar eb!)
        if b > eb and math.isfinite(ob) and ob > 0.0:
            if stop_pct is not None and ob <= stop_px:
                return (ob / entry - 1.0), b, "GAP_STOP"
            if tp_pct is not None and ob >= tp_px:
                return (ob / entry - 1.0), b, "GAP_TP"
        # Conservative intrabar check: stop BEFORE target if both touched on same bar
        if stop_pct is not None and math.isfinite(lb) and lb > 0.0 and lb <= stop_px:
            return (stop_px / entry - 1.0), b, "STOP"
        if tp_pct is not None and math.isfinite(hb) and hb > 0.0 and hb >= tp_px:
            return (tp_px / entry - 1.0), b, "TP"
    # Time exit at last valid close <= last_bar
    for b in range(last_bar, eb - 1, -1):
        cb = float(cl_a[b])
        if math.isfinite(cb) and cb > 0.0:
            return (cb / entry - 1.0), b, "TIME"
    return None


def _rt_cost_frac(mkt: str, order_krw: float, adv_krw: float, cost_mult: float) -> float:
    fr = HistoricalStockUniverseBacktester.MARKET_FRICTIONS.get(
        mkt, HistoricalStockUniverseBacktester.MARKET_FRICTIONS["SP500"],
    )
    av = adv_krw if (math.isfinite(adv_krw) and adv_krw > 0) else 1e10
    imp = min(0.015, float(fr["gatheral_coeff"]) * float(fr["base_volatility"]) * math.sqrt(order_krw / max(av, 1e6)))
    one_side = float(fr["brokerage_fee_rate"]) + float(fr["base_half_spread"]) + imp
    return (2.0 * one_side + float(fr["sell_stt_rate"])) * float(cost_mult)


def _blend_daily(
    core_ser: pd.Series,
    sat_daily_ser: pd.Series,
    sat_w: float,
) -> Dict[str, float]:
    comb = (1.0 - sat_w) * core_ser + sat_w * sat_daily_ser.reindex(core_ser.index).fillna(0.0)
    s20 = comb.loc[comb.index <= "2025-12-31"].to_numpy(float)
    s21 = comb.loc[(comb.index >= "2021-01-01") & (comb.index <= "2025-12-31")].to_numpy(float)
    s26 = comb.loc[comb.index >= "2026-01-01"].to_numpy(float)
    cagr = float((np.exp(252.0 * np.mean(np.log1p(np.clip(s20, -0.99, None)))) - 1.0) * 100.0)
    vol = float(np.std(s20, ddof=1) * np.sqrt(252.0) * 100.0)
    sr = float((np.mean(s20) * 252.0 - 0.02) / (np.std(s20, ddof=1) * np.sqrt(252.0))) if np.std(s20, ddof=1) > 0 else 0.0
    eq = np.cumprod(np.concatenate([[1.0], 1.0 + s20]))
    mdd = float(np.min(eq / np.maximum.accumulate(eq) - 1.0) * 100.0)
    c21 = float((np.exp(252.0 * np.mean(np.log1p(np.clip(s21, -0.99, None)))) - 1.0) * 100.0)
    y26 = float((np.prod(1.0 + s26) - 1.0) * 100.0) if len(s26) else 0.0
    return {"cagr": cagr, "vol": vol, "sharpe": sr, "mdd": mdd, "c21": c21, "y26": y26}


def main() -> None:
    warnings.filterwarnings("ignore")
    t0 = time.time()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = ROOT / "scratch" / "return_improvement_v15" / f"dhandho_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[DHANDHO] Output -> {out_dir}", flush=True)

    # Load verified core daily series (100M KRW, 1.0x cost)
    def _load_core(fn: str) -> pd.Series:
        df = pd.read_csv(REVIEW_100M_DIR / fn)
        s = pd.Series(df["net_ret"].to_numpy(float), index=pd.to_datetime(df["date"]))
        return s.loc[(s.index >= "2006-01-01") & (s.index <= "2026-08-31")]

    core_a00 = _load_core("base_a00_d.csv")
    core_r3 = _load_core("base_r3_d.csv")
    base_a00 = _blend_daily(core_a00, core_a00, 0.0)
    base_r3 = _blend_daily(core_r3, core_r3, 0.0)

    ma = v5.HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = v5.HistoricalStockUniversePipeline(
        indicators_db_path=v5.INDICATORS_DB, cache_dir=v5.CACHE_DIR_STOCK, use_cache=True, strict_pit=True,
    )
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(v5.CORE_5), symbols_per_market=35)
    bt_ref = v5.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    bt_ref.load_data()
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Synthetic rows detected!")
    dates = bt_ref._aligned_dates
    syms = list(panel.symbols)
    close_df = pd.DataFrame({s: panel.price_tensor[s]["close"] for s in syms}, index=dates).astype(float)
    open_df = pd.DataFrame({s: panel.price_tensor[s].get("open", np.nan) for s in syms}, index=dates).astype(float)
    high_df = pd.DataFrame({s: panel.price_tensor[s].get("high", np.nan) for s in syms}, index=dates).astype(float)
    low_df = pd.DataFrame({s: panel.price_tensor[s].get("low", np.nan) for s in syms}, index=dates).astype(float)
    vol_df = pd.DataFrame({s: panel.price_tensor[s].get("volume", np.nan) for s in syms}, index=dates).astype(float)
    seen = np.isfinite(close_df) & (close_df > 0)
    eligible = seen & (seen.cumsum().shift(1, fill_value=0) >= 252)
    fx_s = pd.Series({
        s: float(HistoricalStockUniverseBacktester.MARKET_FRICTIONS.get(panel.market_map.get(s, "SP500"), {}).get("fx_to_krw", 1200.0))
        for s in syms
    })
    adv_df = (close_df.where(seen) * vol_df.where(vol_df > 0)).rolling(20, min_periods=5).mean().shift(1).mul(fx_s, axis=1)

    op_np = {s: open_df[s].to_numpy(float) for s in syms}
    hi_np = {s: high_df[s].to_numpy(float) for s in syms}
    lo_np = {s: low_df[s].to_numpy(float) for s in syms}
    cl_np = {s: close_df[s].to_numpy(float) for s in syms}
    adv_np = {s: adv_df[s].to_numpy(float) for s in syms}

    # Precompute exact backtester factor scores every 10 trading days (2006-01-01 .. 2026-08-31)
    sig_bars_10 = [i for i in range(25, len(dates) - 2) if "2006-01-01" <= str(dates[i].date()) <= "2026-08-20"][::10]
    scores_by_bar: Dict[int, pd.DataFrame] = {}
    for i in sig_bars_10:
        dt = dates[i]
        act = [s for s in panel.get_active_symbols(dt) if bool(eligible.iloc[i].get(s, False))]
        if len(act) < 5:
            continue
        sc = compute_cross_sectional_factor_scores(panel, dt, symbols=act, target_horizon=None, horizon_weights=None)
        if sc is not None and not sc.empty:
            scores_by_bar[i] = sc.set_index("symbol")
    print(f"  Scored {len(scores_by_bar)} exact backtester cross-sections", flush=True)

    # Simulate EW_STRICT76 benchmark for h=10 and h=20 (non-overlapping)
    ew_series: Dict[int, pd.Series] = {}
    for h in (10, 20):
        bars_h = sig_bars_10 if h == 10 else sig_bars_10[::2]
        daily_ew = pd.Series(0.0, index=core_a00.index)
        for i in bars_h:
            if i not in scores_by_bar:
                continue
            eb = i + 1
            rets = []
            for s in scores_by_bar[i].index:
                tr = _sim_trade(op_np[s], hi_np[s], lo_np[s], cl_np[s], eb, h, None, None)
                if tr is not None:
                    rets.append(tr[0])
            if rets:
                per_r = float(np.mean(rets))
                xb = min(len(dates) - 1, eb + h - 1)
                span = daily_ew.index[(daily_ew.index >= dates[eb]) & (daily_ew.index <= dates[xb])]
                if len(span):
                    # Distribute compounded period return evenly across span trading days (exact product match!)
                    daily_ew.loc[span] = math.expm1(math.log1p(max(-0.99, per_r)) / len(span))
        ew_series[h] = daily_ew

    # Evaluate each strategy x exit profile x cost_mult (global top-K=2 & top-K=5 picks — concentrated Dhandho!)
    rows: List[Dict[str, Any]] = []
    top_k = 3  # Concentrated 3-stock Dhandho surge satellite (each ~1.67M KRW at 5% of 100M NAV)
    order_krw = 5_000_000.0 / top_k

    for st_key, col in CAND_STRATS:
        for prof_name, sl_p, tp_p, mh in EXIT_PROFILES:
            bars_h = sig_bars_10 if mh == 10 else sig_bars_10[::2]
            ew_stat = _blend_daily(core_a00, ew_series[mh], 1.0)
            for cost_mult in (1.0, 1.5):
                trade_rets: List[float] = []
                exits_cnt: Dict[str, int] = {}
                sat_daily = pd.Series(0.0, index=core_a00.index)
                for i in bars_h:
                    if i not in scores_by_bar or col not in scores_by_bar[i].columns:
                        continue
                    sc_ser = pd.to_numeric(scores_by_bar[i][col], errors="coerce").dropna()
                    if len(sc_ser) < top_k:
                        continue
                    picks = list(sc_ser.sort_values(ascending=False, kind="mergesort").index[:top_k])
                    eb = i + 1
                    # Track daily mark of satellite tranche conservatively by attributing each exited trade
                    # evenly over its exact holding span (idle cash after early stop/TP earns 0%).
                    slot_log = pd.Series(0.0, index=core_a00.index)
                    w_slot = 1.0 / float(top_k)
                    for s in picks:
                        tr = _sim_trade(op_np[s], hi_np[s], lo_np[s], cl_np[s], eb, mh, sl_p, tp_p)
                        if tr is None:
                            continue
                        g_ret, xb, why = tr
                        mkt = str(panel.market_map.get(s, "SP500"))
                        c_f = _rt_cost_frac(mkt, order_krw, float(adv_np[s][i]), cost_mult)
                        n_ret = g_ret - c_f
                        trade_rets.append(n_ret)
                        exits_cnt[why] = exits_cnt.get(why, 0) + 1
                        span = sat_daily.index[(sat_daily.index >= dates[eb]) & (sat_daily.index <= dates[xb])]
                        if len(span):
                            slot_log.loc[span] += w_slot * (math.expm1(math.log1p(max(-0.99, n_ret)) / len(span)))
                    sat_daily += slot_log

                tr_arr = np.asarray(trade_rets, dtype=float)
                wins = tr_arr[tr_arr > 0]
                losses = tr_arr[tr_arr <= 0]
                wr = float((tr_arr > 0).mean() * 100.0) if len(tr_arr) else 0.0
                avg_w = float(wins.mean() * 100.0) if len(wins) else 0.0
                avg_l = float(losses.mean() * 100.0) if len(losses) else 0.0
                payoff = abs(avg_w / avg_l) if avg_l < 0 else float("nan")
                exp_bps = float(tr_arr.mean() * 10_000.0) if len(tr_arr) else 0.0
                worst_pct = float(tr_arr.min() * 100.0) if len(tr_arr) else 0.0
                sat_only = _blend_daily(core_a00, sat_daily, 1.0)
                b_a95 = _blend_daily(core_a00, sat_daily, 0.05)
                b_a90 = _blend_daily(core_a00, sat_daily, 0.10)
                b_r95 = _blend_daily(core_r3, sat_daily, 0.05)
                b_r90 = _blend_daily(core_r3, sat_daily, 0.10)
                rows.append({
                    "strategy": st_key, "profile": prof_name, "cost_mult": cost_mult, "max_hold": mh,
                    "trades": len(tr_arr), "win_rate_pct": round(wr, 2),
                    "avg_win_pct": round(avg_w, 2), "avg_loss_pct": round(avg_l, 2),
                    "payoff_ratio": round(payoff, 2) if math.isfinite(payoff) else None,
                    "expectancy_bps": round(exp_bps, 2), "worst_trade_pct": round(worst_pct, 2),
                    "gap_stops": exits_cnt.get("GAP_STOP", 0), "stops": exits_cnt.get("STOP", 0),
                    "tps": exits_cnt.get("TP", 0) + exits_cnt.get("GAP_TP", 0),
                    "sat_cagr_pct": round(sat_only["cagr"], 2), "sat_sharpe": round(sat_only["sharpe"], 4),
                    "sat_mdd_pct": round(sat_only["mdd"], 2),
                    "ew_cagr_pct": round(ew_stat["cagr"], 2),
                    "sat_vs_ew_pp": round(sat_only["cagr"] - ew_stat["cagr"], 2),
                    "a00_95_5_d_bp": round((b_a95["cagr"] - base_a00["cagr"]) * 100.0, 2),
                    "a00_90_10_d_bp": round((b_a90["cagr"] - base_a00["cagr"]) * 100.0, 2),
                    "r3_95_5_d_bp": round((b_r95["cagr"] - base_r3["cagr"]) * 100.0, 2),
                    "r3_90_10_d_bp": round((b_r90["cagr"] - base_r3["cagr"]) * 100.0, 2),
                    "r3_90_10_mdd_pct": round(b_r90["mdd"], 2),
                    "r3_90_10_c21_d_bp": round((b_r90["c21"] - base_r3["c21"]) * 100.0, 2),
                    "r3_90_10_y26_pct": round(b_r90["y26"], 2),
                })

    df = pd.DataFrame(rows)
    df.to_csv(out_dir / "dhandho_satellite_results.csv", index=False)
    print(f"=== BASELINES (100M KRW, 1.0x) ===")
    print(f"  A00: CAGR={base_a00['cagr']:.2f}% Sharpe={base_a00['sharpe']:.4f} MDD={base_a00['mdd']:.2f}% 21-25={base_a00['c21']:.2f}% 26*={base_a00['y26']:.2f}%")
    print(f"  R3 : CAGR={base_r3['cagr']:.2f}% Sharpe={base_r3['sharpe']:.4f} MDD={base_r3['mdd']:.2f}% 21-25={base_r3['c21']:.2f}% 26*={base_r3['y26']:.2f}%")
    print("=== RESULTS (cost_mult=1.0) ===")
    c1 = df[df["cost_mult"] == 1.0].sort_values("sat_vs_ew_pp", ascending=False)
    cols_show = ["strategy", "profile", "win_rate_pct", "payoff_ratio", "expectancy_bps", "worst_trade_pct", "sat_cagr_pct", "ew_cagr_pct", "sat_vs_ew_pp", "r3_95_5_d_bp", "r3_90_10_d_bp", "r3_90_10_c21_d_bp"]
    print(c1[cols_show].to_string(index=False))
    print("=== RESULTS (cost_mult=1.5) ===")
    c15 = df[df["cost_mult"] == 1.5].sort_values("sat_vs_ew_pp", ascending=False)
    print(c15[cols_show].to_string(index=False))
    (out_dir / "summary.json").write_text(json.dumps({"elapsed_sec": round(time.time() - t0, 1), "rows": len(df), "base_a00": base_a00, "base_r3": base_r3}, indent=2), encoding="utf-8")
    print(f"[DHANDHO] DONE in {round(time.time() - t0, 1)}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
