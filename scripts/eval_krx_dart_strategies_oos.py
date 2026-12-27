"""
scripts/eval_krx_dart_strategies_oos.py — Strict PIT OOS Evaluation of DART-Backed Quarantined Strategies.

Evaluates ONLY genuinely OpenDART-backed signals on KRX cached stocks (2017-01 ~ 2026-08):
  - sue_sur_decay (real quarterly revenue/net_income seasonal YoY SUE/SUR + 4Q exp decay; NO price fallback)
  - fcf_velocity  (real quarterly de-cumulated OCF - CapEx / floored EV velocity & accel; NO price fallback)
  - fcf_yield_lvl (control: static TTM FCF / floored EV)
  - insider_buying (real OpenDART major_shareholders_exec rcept_dt < t net buying; NO CMF fallback)
  - earnings_tone_drift: explicitly checked & reported STILL_BLOCKED_NO_TRANSCRIPTS (0 filing_sentiment_cache rows)

Compares Top-10 long-only (KRX 28bps sell incl. 18bps STT + 12bps buy, 1.0x & 1.5x stress),
Top-vs-Bottom spread, Rank IC/ICIR, Hit15%, correlation vs 12-1m momentum, and paired
block-bootstrap dSR CI vs KRX_EW_UNIV and KRX_MOM_12_1.

Never enables ENABLE_PROXY_STRATEGIES=true and never mutates production strategy weights.
"""

from __future__ import annotations

import json
import math
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.evaluate_phase3_promotion_gates import _block_bootstrap_sharpe_diff_ci

DB_PATH = REPO_ROOT / "market_indicators.db"
INSIDER_PATH = REPO_ROOT / "data" / "cache" / "dart_pit" / "krx_insider_filings.parquet"
PRICE_DIR = REPO_ROOT / "data" / "cache" / "stock_universe_30yr"
BENCH_DIR = REPO_ROOT / "benchmarks"

EVAL_START = "2017-01-01"
EVAL_END = "2026-08-31"
REBAL_DAYS = 21  # ~monthly non-overlapping
TOP_K = 10
KRX_SELL_COST = 0.0028  # 18 bps STT + 10 bps brokerage/spread
KRX_BUY_COST = 0.0012   # 12 bps brokerage/spread
DECAY_LAMBDA = math.log(2.0) / 2.0  # 2-quarter half-life matching sue_sur_decay.py


def _norm_cdf(x: float) -> float:
    if not math.isfinite(x):
        return 0.50
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _audit_db() -> Dict[str, Any]:
    conn = sqlite3.connect(str(DB_PATH))
    n_rows = int(conn.execute("SELECT COUNT(*) FROM stock_fundamentals").fetchone()[0])
    n_syms = int(conn.execute("SELECT COUNT(DISTINCT symbol) FROM stock_fundamentals").fetchone()[0])
    n_hist = int(conn.execute("SELECT COUNT(*) FROM stock_fundamentals_history").fetchone()[0])
    n_sent = int(conn.execute("SELECT COUNT(*) FROM filing_sentiment_cache").fetchone()[0])
    d_min, d_max = conn.execute("SELECT MIN(date), MAX(date) FROM stock_fundamentals").fetchone()
    bad_pit = int(conn.execute("SELECT COUNT(*) FROM stock_fundamentals WHERE date_available < date").fetchone()[0])
    q_cnt = int(conn.execute("SELECT COUNT(*) FROM stock_fundamentals WHERE period_type = 'quarterly'").fetchone()[0])
    a_cnt = int(conn.execute("SELECT COUNT(*) FROM stock_fundamentals WHERE period_type = 'annual'").fetchone()[0])
    cols = ("revenue", "operating_income", "net_income", "eps", "shares_outstanding", "book_value", "bps", "total_debt", "cash_equivalents", "operating_cash_flow", "capex", "free_cash_flow")
    null_counts: Dict[str, int] = {}
    zero_counts: Dict[str, int] = {}
    for c in cols:
        null_counts[c] = int(conn.execute(f"SELECT COUNT(*) FROM stock_fundamentals WHERE {c} IS NULL").fetchone()[0])
        zero_counts[c] = int(conn.execute(f"SELECT COUNT(*) FROM stock_fundamentals WHERE {c} = 0.0").fetchone()[0])
    # Filing lag distribution
    lag_df = pd.read_sql("SELECT date, filing_date, date_available, period_type FROM stock_fundamentals WHERE filing_date IS NOT NULL", conn)
    med_lag_q = None
    med_lag_fy = None
    if not lag_df.empty:
        lag_df["lag_d"] = (pd.to_datetime(lag_df["filing_date"]) - pd.to_datetime(lag_df["date"])).dt.days
        q_lags = lag_df.loc[lag_df["date"].str.endswith(("03-31", "06-30", "09-30")), "lag_d"]
        fy_lags = lag_df.loc[lag_df["date"].str.endswith("12-31"), "lag_d"]
        med_lag_q = float(q_lags.median()) if not q_lags.empty else None
        med_lag_fy = float(fy_lags.median()) if not fy_lags.empty else None
    conn.close()
    return {
        "stock_fundamentals_rows": n_rows,
        "distinct_symbols": n_syms,
        "history_rows": n_hist,
        "filing_sentiment_cache_rows": n_sent,
        "date_range": f"{d_min} ~ {d_max}",
        "quarterly_rows": q_cnt,
        "annual_only_rows": a_cnt,
        "pit_violations_avail_lt_period": bad_pit,
        "median_filing_lag_q1_q3_days": med_lag_q,
        "median_filing_lag_q4_fy_days": med_lag_fy,
        "null_counts": null_counts,
        "exact_zero_counts": zero_counts,
    }


def _load_krx_prices() -> Dict[str, pd.Series]:
    prices: Dict[str, pd.Series] = {}
    for p in sorted(PRICE_DIR.glob("KOS*_*.parquet")):
        code = p.stem.split("_", 1)[1].zfill(6)
        df = pd.read_parquet(p)
        c_col = "close" if "close" in df.columns else ("Close" if "Close" in df.columns else None)
        if c_col is None:
            continue
        s = pd.to_numeric(df[c_col], errors="coerce")
        s = s.mask(s <= 0.0, np.nan).dropna().sort_index()
        s.index = pd.to_datetime(s.index)
        if len(s) >= 250:
            prices[code] = s
    return prices


def _load_pit_fundamentals() -> pd.DataFrame:
    conn = sqlite3.connect(str(DB_PATH))
    df = pd.read_sql("SELECT * FROM stock_fundamentals ORDER BY symbol, date", conn)
    conn.close()
    df["date"] = pd.to_datetime(df["date"])
    df["date_available"] = pd.to_datetime(df["date_available"])
    return df


def _load_insider_df() -> pd.DataFrame:
    if not INSIDER_PATH.exists():
        return pd.DataFrame()
    df = pd.read_parquet(INSIDER_PATH)
    df["symbol"] = df["symbol"].astype(str).str.zfill(6)
    df["rcept_dt"] = pd.to_datetime(df["rcept_dt"], errors="coerce")
    df["irds_cnt"] = pd.to_numeric(df["sp_stock_lmp_irds_cnt"], errors="coerce")
    df["irds_rate"] = pd.to_numeric(df["sp_stock_lmp_irds_rate"], errors="coerce")
    return df.dropna(subset=["rcept_dt"]).sort_values("rcept_dt").reset_index(drop=True)


def _compute_sue_sur_pit(q_hist: pd.DataFrame) -> Tuple[Optional[float], Optional[float]]:
    """Strict PIT seasonal YoY surprise (4Q decay kernel) on quarterly net_income and revenue."""
    if len(q_hist) < 5:
        return None, None
    ni = pd.to_numeric(q_hist["net_income"], errors="coerce").to_numpy(dtype=np.float64)
    rev = pd.to_numeric(q_hist["revenue"], errors="coerce").to_numpy(dtype=np.float64)

    def _kernel_z(arr: np.ndarray) -> Optional[float]:
        # Compute seasonal YoY differences arr[k] - arr[k-4]
        diffs: List[float] = []
        bases: List[float] = []
        for k in range(4, len(arr)):
            if np.isfinite(arr[k]) and np.isfinite(arr[k - 4]):
                diffs.append(float(arr[k] - arr[k - 4]))
                bases.append(max(1.0, abs(float(arr[k - 4]))))
        if not diffs:
            return None
        sues: List[float] = []
        for idx in range(len(diffs)):
            if idx >= 3:
                hist_d = np.asarray(diffs[max(0, idx - 8):idx], dtype=np.float64)
                sd = float(np.std(hist_d, ddof=1)) if len(hist_d) >= 2 else 0.0
                if sd > 1e-6:
                    z = float(np.clip(diffs[idx] / sd, -4.0, 4.0))
                else:
                    z = float(np.clip(diffs[idx] / bases[idx] * 4.0, -4.0, 4.0))
            else:
                z = float(np.clip(diffs[idx] / bases[idx] * 4.0, -4.0, 4.0))
            sues.append(z)
        recent = list(reversed(sues[-4:]))  # newest first
        wts = [math.exp(-DECAY_LAMBDA * k) for k in range(len(recent))]
        return float(np.average(recent, weights=wts))

    return _kernel_z(ni), _kernel_z(rev)


def _compute_fcf_pit(q_hist: pd.DataFrame, prev_close: float) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """Return (fcf_yield_ttm, fcf_velocity, fcf_accel) using floored EV >= 0.20 * mcap."""
    if len(q_hist) < 4 or not (math.isfinite(prev_close) and prev_close > 0):
        return None, None, None
    sh_s = pd.to_numeric(q_hist["shares_outstanding"], errors="coerce").dropna()
    if sh_s.empty or float(sh_s.iloc[-1]) <= 0:
        return None, None, None
    shares = float(sh_s.iloc[-1])
    mcap = max(1e6, prev_close * shares)
    debt_s = pd.to_numeric(q_hist["total_debt"], errors="coerce").dropna()
    cash_s = pd.to_numeric(q_hist["cash_equivalents"], errors="coerce").dropna()
    debt = float(debt_s.iloc[-1]) if not debt_s.empty else 0.0
    cash = float(cash_s.iloc[-1]) if not cash_s.empty else 0.0
    floored_ev = max(mcap + debt - cash, 0.20 * mcap, 1e6)

    fcf_s = pd.to_numeric(q_hist["free_cash_flow"], errors="coerce")
    fcf_ttm = fcf_s.rolling(4, min_periods=4).sum().dropna()
    if fcf_ttm.empty:
        return None, None, None
    y_vals = (fcf_ttm / floored_ev).clip(-2.0, 2.0).to_numpy(dtype=np.float64)
    y0 = float(y_vals[-1])
    if len(y_vals) >= 3:
        v0 = float(y_vals[-1] - y_vals[-2])
        v1 = float(y_vals[-2] - y_vals[-3])
        a0 = float(v0 - v1)
        return y0, v0, a0
    if len(y_vals) >= 2:
        v0 = float(y_vals[-1] - y_vals[-2])
        return y0, v0, 0.5 * v0
    return y0, None, None


def _compute_insider_pit(ins_sub: pd.DataFrame) -> Optional[float]:
    """90-day trailing real executive net buying score from OpenDART major_shareholders_exec."""
    if ins_sub.empty:
        return 0.0  # No disclosure in trailing 90d = neutral 0 net buying (distinct from missing data)
    high_roles = ("대표이사", "최대주주", "회장", "부회장", "사장", "CEO")
    net_wt = 0.0
    buy_reporters = set()
    for r in ins_sub.itertuples(index=False):
        cnt = r.irds_cnt
        rate = r.irds_rate if (r.irds_rate is not None and math.isfinite(float(r.irds_rate))) else 0.0
        if cnt is None or not math.isfinite(float(cnt)) or float(cnt) == 0.0:
            continue
        role_txt = f"{getattr(r, 'isu_exctv_ofcps', '')} {getattr(r, 'isu_main_shrholdr', '')}"
        role_mult = 1.5 if any(h in role_txt for h in high_roles) else 1.0
        sign = 1.0 if float(cnt) > 0 else -1.0
        # Combine direction + clipped share-rate magnitude to prevent 1-share noise or extreme block deals dominating
        mag = 1.0 + min(3.0, abs(float(rate)) * 20.0)
        net_wt += sign * role_mult * mag
        if sign > 0:
            buy_reporters.add(str(getattr(r, "repror", "")))
    if len(buy_reporters) >= 2:
        net_wt += 0.5 * (len(buy_reporters) - 1)
    return float(net_wt)


def _eval_signal(
    panel_df: pd.DataFrame,
    sig_col: str,
    top_k: int = TOP_K,
    ew_ret_by_date: Optional[Dict[pd.Timestamp, float]] = None,
) -> Dict[str, Any]:
    dates = sorted(panel_df["date"].unique())
    ics, spreads, top_r, bot_r, hit15 = [], [], [], [], []
    p_dates, p_gross, p_net1, p_net15 = [], [], [], []
    prev_syms: set = set()
    total_turn = 0.0
    total_cost_bps = 0.0

    for d in dates:
        sub = panel_df[(panel_df["date"] == d) & panel_df[sig_col].notna() & panel_df["fwd_ret"].notna()]
        if len(sub) < 12:
            continue
        yt = sub["fwd_ret"].to_numpy(dtype=np.float64)
        yp = sub[sig_col].to_numpy(dtype=np.float64)
        if np.std(yp) > 1e-9 and np.std(yt) > 1e-9:
            ic, _ = spearmanr(yt, yp)
            if math.isfinite(ic):
                ics.append(float(ic))
        k_eff = min(top_k, max(3, len(sub) // 3))
        ord_s = sub.sort_values(sig_col, ascending=False)
        top_df = ord_s.head(k_eff)
        bot_df = ord_s.tail(k_eff)
        tr = float(top_df["fwd_ret"].mean())
        br = float(bot_df["fwd_ret"].mean())
        top_r.append(tr)
        bot_r.append(br)
        spreads.append(tr - br)
        hit15.append(float((top_df["fwd_ret"] >= 0.15).mean()))

        new_syms = set(top_df["symbol"].tolist())
        # Turnover cost using exact KRX STT 18bps + brokerage/spread
        n_sell = len(prev_syms - new_syms)
        n_buy = len(new_syms - prev_syms)
        cost_1x = (n_sell / k_eff) * KRX_SELL_COST + (n_buy / k_eff) * KRX_BUY_COST
        total_turn += 0.5 * (n_sell + n_buy) / k_eff
        total_cost_bps += cost_1x * 10_000.0
        p_dates.append(pd.Timestamp(d))
        p_gross.append(tr)
        p_net1.append(tr - cost_1x)
        p_net15.append(tr - 1.5 * cost_1x)
        prev_syms = new_syms

    ppy = 252.0 / REBAL_DAYS
    def _stats(arr: List[float]) -> Dict[str, Any]:
        a = np.asarray(arr, dtype=np.float64)
        if len(a) < 10:
            return {}
        n_y = len(a) / ppy
        eq = np.cumprod(1.0 + np.clip(a, -0.95, 5.0))
        cagr = (float(eq[-1]) ** (1.0 / n_y) - 1.0) * 100.0
        vol = float(np.std(a, ddof=1) * math.sqrt(ppy) * 100.0)
        sh = ((float(np.mean(a)) - 0.02 / ppy) / (float(np.std(a, ddof=1)) + 1e-12)) * math.sqrt(ppy)
        pk = np.maximum.accumulate(eq)
        mdd = float(np.min((eq - pk) / pk) * 100.0)
        return {"cagr_pct": round(cagr, 2), "ann_vol_pct": round(vol, 2), "sharpe": round(sh, 2), "mdd_pct": round(mdd, 2)}

    ic_arr = np.asarray(ics, dtype=np.float64)
    n_y = len(p_dates) / ppy if p_dates else 1.0
    out = {
        "n_periods": len(p_dates),
        "avg_coverage": round(float(panel_df[sig_col].notna().groupby(panel_df["date"]).sum().mean()), 1),
        "rank_ic_mean": round(float(np.mean(ic_arr)), 4) if len(ic_arr) else 0.0,
        "icir": round(float(np.mean(ic_arr) / (np.std(ic_arr, ddof=1) + 1e-9)), 3) if len(ic_arr) > 1 else 0.0,
        "top_minus_bot_21d_pct": round(float(np.mean(spreads) * 100.0), 3) if spreads else 0.0,
        "top_hit15_pct": round(float(np.mean(hit15) * 100.0), 2) if hit15 else 0.0,
        "turnover_ann": round(total_turn / max(1e-6, n_y), 2),
        "total_friction_bps": round(total_cost_bps, 1),
        "port_gross": _stats(p_gross),
        "port_net_1x": _stats(p_net1),
        "port_net_1_5x": _stats(p_net15),
        "_ret_15_s": pd.Series(p_net15, index=pd.DatetimeIndex(p_dates)),
    }
    return out


def _period_bootstrap_dsr(ret_a: pd.Series, ret_b: pd.Series, n_boot: int = 2000) -> Dict[str, Any]:
    common = ret_a.index.intersection(ret_b.index)
    if len(common) < 20:
        return {}
    # Note: monthly (21d) returns -> block_len=3 (~quarter), scale Sharpe manually using 12/252 conversion
    # Reuse _block_bootstrap_sharpe_diff_ci scaled by sqrt(12 / 252) for proper annualized reporting
    res = _block_bootstrap_sharpe_diff_ci(
        ret_a.loc[common].to_numpy(dtype=np.float64),
        ret_b.loc[common].to_numpy(dtype=np.float64),
        rf_daily=0.02 / 12.0,
        n_boot=n_boot,
        block_len=3,
        seed=42,
    )
    sc = math.sqrt(12.0 / 252.0)
    return {
        "n_obs": res["n_obs"],
        "sharpe_diff_point": round(res["sharpe_diff_point"] * sc, 4),
        "ci_95_low": round(res["ci_95_low"] * sc, 4),
        "ci_95_high": round(res["ci_95_high"] * sc, 4),
        "prob_diff_gt_0": res["prob_diff_gt_0"],
        "significant_gt_0": res["significant_gt_0"],
    }


def main() -> int:
    db_audit = _audit_db()
    print("=== DB PIT AUDIT ===", flush=True)
    print(json.dumps(db_audit, indent=2), flush=True)

    prices = _load_krx_prices()
    fund_df = _load_pit_fundamentals()
    ins_df = _load_insider_df()
    # Restrict evaluation to symbols present in both prices and DART fundamentals (plus insider)
    fund_syms = sorted(set(fund_df["symbol"].astype(str).str.zfill(6)) & set(prices.keys()))
    print(f"Prices={len(prices)} KRX syms | DART fund∩price={len(fund_syms)} syms | insider rows={len(ins_df)}", flush=True)

    # Shared KRX trading calendar using Samsung 005930 (all KRX stocks share identical KRX calendar)
    cal = prices["005930"].loc[(prices["005930"].index >= EVAL_START) & (prices["005930"].index <= EVAL_END)].index
    reb_dates = cal[::REBAL_DAYS]
    fund_by_sym = {s: g[g["period_type"] == "quarterly"].sort_values("date").reset_index(drop=True) for s, g in fund_df.groupby(fund_df["symbol"].astype(str).str.zfill(6))}
    ins_by_sym = {s: g for s, g in ins_df.groupby("symbol")} if not ins_df.empty else {}
    # Strictly restrict insider scoring to dates covered by OpenDART major_shareholders_exec API window
    ins_min_dt = pd.Timestamp(ins_df["rcept_dt"].min()) if not ins_df.empty else pd.Timestamp.max
    ins_max_dt = pd.Timestamp(ins_df["rcept_dt"].max()) if not ins_df.empty else pd.Timestamp.min
    ins_eff_start = ins_min_dt + pd.Timedelta(days=30) if not ins_df.empty else pd.Timestamp.max

    rows: List[Dict[str, Any]] = []
    for idx in range(len(reb_dates) - 1):
        dt = reb_dates[idx]
        dt_next = reb_dates[idx + 1]
        ins_start = dt - pd.Timedelta(days=90)
        for sym in fund_syms:
            ps = prices[sym]
            ps_prev = ps.loc[ps.index < dt]
            if len(ps_prev) < 60:
                continue
            p0 = float(ps.asof(dt)) if dt >= ps.index[0] else np.nan
            p1 = float(ps.asof(dt_next)) if dt_next >= ps.index[0] else np.nan
            # Ensure stock was actually trading near dt and dt_next (avoid stale delisted forward fill)
            if not (math.isfinite(p0) and math.isfinite(p1) and p0 > 0):
                continue
            if (dt - ps.index[ps.index <= dt][-1]).days > 7:
                continue
            fwd_ret = (p1 / p0) - 1.0
            # Momentum 12-1m strictly causal (< dt)
            mom_12_1 = np.nan
            if len(ps_prev) >= 253:
                mom_12_1 = float(ps_prev.iloc[-21] / ps_prev.iloc[-252] - 1.0)
            prev_close = float(ps_prev.iloc[-1])

            # Strict PIT filter: date_available < dt (zero lookahead!)
            qf = fund_by_sym.get(sym)
            sue_raw = sur_raw = fcf_y = fcf_v = fcf_a = None
            if qf is not None and not qf.empty:
                qh = qf[qf["date_available"] < dt]
                if not qh.empty:
                    sue_raw, sur_raw = _compute_sue_sur_pit(qh)
                    fcf_y, fcf_v, fcf_a = _compute_fcf_pit(qh, prev_close)

            # Strict PIT insider filter: ONLY inside real OpenDART API window (NaN outside!)
            ins_raw: Optional[float] = None
            if ins_eff_start <= dt <= ins_max_dt:
                idf = ins_by_sym.get(sym)
                if idf is not None and not idf.empty:
                    sub_i = idf[(idf["rcept_dt"] >= ins_start) & (idf["rcept_dt"] < dt)]
                    ins_raw = _compute_insider_pit(sub_i)
                else:
                    ins_raw = 0.0

            rows.append({
                "date": dt,
                "symbol": sym,
                "fwd_ret": fwd_ret,
                "mom_12_1": mom_12_1,
                "sue_raw": sue_raw,
                "sur_raw": sur_raw,
                "fcf_yield": fcf_y,
                "fcf_vel": fcf_v,
                "fcf_acc": fcf_a,
                "insider_raw": ins_raw,
            })

    panel_df = pd.DataFrame(rows)
    # Cross-sectional score normalization per date [0.05, 0.95] matching engine contracts
    def _cs_rank(col: str) -> pd.Series:
        return panel_df.groupby("date")[col].rank(pct=True, method="average")

    def _cs_z(col: str) -> pd.Series:
        g = panel_df.groupby("date")[col]
        return ((panel_df[col] - g.transform("mean")) / g.transform("std").replace(0.0, np.nan)).clip(-3.0, 3.0)

    r_sue = _cs_rank("sue_raw")
    r_sur = _cs_rank("sur_raw")
    panel_df["sue_sur_decay"] = np.where(r_sue.notna() | r_sur.notna(), 0.05 + 0.90 * (0.55 * r_sue.fillna(r_sur) + 0.45 * r_sur.fillna(r_sue)), np.nan)

    zv = _cs_z("fcf_vel")
    za = _cs_z("fcf_acc")
    panel_df["fcf_velocity"] = np.where(zv.notna(), (0.65 * zv + 0.35 * za.fillna(0.0)).apply(_norm_cdf).clip(0.05, 0.95), np.nan)
    panel_df["fcf_yield_lvl"] = np.where(panel_df["fcf_yield"].notna(), 0.05 + 0.90 * _cs_rank("fcf_yield"), np.nan)
    panel_df["insider_buying"] = np.where(panel_df["insider_raw"].notna(), 0.05 + 0.90 * _cs_rank("insider_raw"), np.nan)
    panel_df["mom_12_1_sc"] = np.where(panel_df["mom_12_1"].notna(), 0.05 + 0.90 * _cs_rank("mom_12_1"), np.nan)

    # Combined DART factor & MOM+DART incremental blends
    panel_df["dart_combo_eq"] = panel_df[["sue_sur_decay", "fcf_velocity", "insider_buying"]].mean(axis=1, skipna=True)
    panel_df["mom_plus_sue"] = 0.70 * panel_df["mom_12_1_sc"] + 0.30 * panel_df["sue_sur_decay"].fillna(0.50)
    panel_df["mom_plus_fcf_v"] = 0.70 * panel_df["mom_12_1_sc"] + 0.30 * panel_df["fcf_velocity"].fillna(0.50)
    panel_df["mom_plus_fcf_y"] = 0.70 * panel_df["mom_12_1_sc"] + 0.30 * panel_df["fcf_yield_lvl"].fillna(0.50)
    panel_df["mom_plus_insider"] = 0.70 * panel_df["mom_12_1_sc"] + 0.30 * panel_df["insider_buying"].fillna(0.50)
    panel_df["mom_plus_dart"] = 0.60 * panel_df["mom_12_1_sc"] + 0.40 * panel_df["dart_combo_eq"].fillna(0.50)

    # Equal-weight KRX universe benchmark on exact same dates
    ew_s = panel_df.groupby("date")["fwd_ret"].mean()
    ppy = 252.0 / REBAL_DAYS
    ew_eq = (1.0 + ew_s).cumprod()
    ew_ny = len(ew_s) / ppy
    ew_cagr = (float(ew_eq.iloc[-1]) ** (1.0 / ew_ny) - 1.0) * 100.0
    ew_vol = float(ew_s.std(ddof=1) * math.sqrt(ppy) * 100.0)
    ew_sh = ((float(ew_s.mean()) - 0.02 / ppy) / (float(ew_s.std(ddof=1)) + 1e-12)) * math.sqrt(ppy)
    ew_mdd = float(((ew_eq - ew_eq.cummax()) / ew_eq.cummax()).min() * 100.0)
    ew_metrics = {"n_periods": int(len(ew_s)), "cagr_pct": round(ew_cagr, 2), "ann_vol_pct": round(ew_vol, 2), "sharpe": round(ew_sh, 2), "mdd_pct": round(ew_mdd, 2)}
    print(f"\n[KRX_EW_UNIV      ] {ew_metrics}", flush=True)

    # Evaluate signals
    sig_cols = [
        "mom_12_1_sc", "sue_sur_decay", "fcf_velocity", "fcf_yield_lvl",
        "insider_buying", "dart_combo_eq",
        "mom_plus_sue", "mom_plus_fcf_v", "mom_plus_fcf_y", "mom_plus_insider", "mom_plus_dart",
    ]
    eval_map: Dict[str, Any] = {}
    ret_map: Dict[str, pd.Series] = {}
    for sc in sig_cols:
        ev = _eval_signal(panel_df, sc, top_k=TOP_K)
        ret_map[sc] = ev.pop("_ret_15_s")
        # Correlation vs momentum
        if sc == "mom_12_1_sc":
            ev["corr_vs_mom12_1"] = 1.0
        else:
            valid_c = panel_df[[sc, "mom_12_1_sc"]].dropna()
            ev["corr_vs_mom12_1"] = round(float(valid_c[sc].corr(valid_c["mom_12_1_sc"])), 3) if len(valid_c) > 30 else None
        eval_map[sc] = ev

    mom_ret = ret_map["mom_12_1_sc"]
    for sc, ev in eval_map.items():
        ev["dsr_1_5x_vs_ew"] = _period_bootstrap_dsr(ret_map[sc], ew_s)
        ev["dsr_1_5x_vs_mom"] = _period_bootstrap_dsr(ret_map[sc], mom_ret) if sc != "mom_12_1_sc" else {}
        p1 = ev["port_net_1x"]
        p15 = ev["port_net_1_5x"]
        pew = ev["dsr_1_5x_vs_ew"].get("prob_diff_gt_0", 0.0)
        pmom = ev["dsr_1_5x_vs_mom"].get("prob_diff_gt_0")
        pmom_s = f"{pmom:.3f}" if pmom is not None else "  -  "
        print(
            f"[{sc:17s}] cov={ev['avg_coverage']:4.1f} IC={ev['rank_ic_mean']:+.4f} Sprd={ev['top_minus_bot_21d_pct']:+.2f}% "
            f"| 1x {p1.get('cagr_pct',0):5.2f}% SR {p1.get('sharpe',0):4.2f} | 1.5x {p15.get('cagr_pct',0):5.2f}% SR {p15.get('sharpe',0):4.2f} "
            f"| corrM={ev['corr_vs_mom12_1']} | p>EW={pew:.3f} p>MOM={pmom_s}",
            flush=True,
        )

    # Honest engine-gap check for earnings_tone_drift & insider_buying raw class
    payload = {
        "experiment": "PRIORITY2_KRX_DART_PIT_STRATEGY_RECOVERY_AB",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "eval_period": f"{EVAL_START} ~ {EVAL_END} (21d non-overlapping, KRX Top-{TOP_K}, STT 18bps + 10/12bps)",
        "survivorship_warning": (
            f"Evaluated on {len(fund_syms)} cached KRX stocks with live OpenDART PIT filings "
            "(KOSDAQ_091990 included through 2023-12; KOSPI_008400 delisted 2009 pre-XBRL era; "
            "no paid KRX delisted OHLCV vendor). Compare deltas vs KRX_EW_UNIV and KRX_MOM_12_1."
        ),
        "db_pit_audit": db_audit,
        "insider_parquet_rows": int(len(ins_df)),
        "insider_date_range": f"{ins_df['rcept_dt'].min().date()} ~ {ins_df['rcept_dt'].max().date()}" if not ins_df.empty else "",
        "krx_ew_univ": ew_metrics,
        "strategy_status_notes": {
            "sue_sur_decay": "REAL_DART_PIT_TESTED (code gap: src/core/sue_sur_decay.py reads historical_eps/roe/earnings_growth, not DB revenue/net_income directly, and falls back to price momentum when missing)",
            "fcf_velocity": "REAL_DART_PIT_TESTED (code gap: src/data_layer/dart_fundamental_fetcher.py uses finstate() without CF statement so operating_cash_flow=NaN; backfill script uses finstate_all() de-cumulated CF)",
            "insider_buying": "INSUFFICIENT_HISTORY_API_WINDOW (OpenDART major_shareholders_exec / elestock.json only returns ~2y window 2024-12-30 ~ 2026-12-22; code gap: src/core/insider_buying.py parses Korean report_nm strings like '장내매수', not numeric sp_stock_lmp_irds_cnt)",
            "earnings_tone_drift": "STILL_BLOCKED_NO_TRANSCRIPTS (filing_sentiment_cache=0 rows; price/EPS-growth fallbacks are proxies and were NOT evaluated as genuine NLP tone drift)",
        },
        "results": eval_map,
    }
    out = BENCH_DIR / "priority2_krx_dart_strategy_ab.json"
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
