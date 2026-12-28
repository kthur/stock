"""
scripts/eval_krx_breadth_expansion.py — Isolated Breadth Expansion Test (KRX ~36 vs ~120 Liquid Stocks).

Downloads real OHLCV via FinanceDataReader into isolated data/cache/stock_universe_krx_expanded/
(NEVER modifies verified data/cache/stock_universe_30yr/).
Tests whether expanding active KRX universe breadth raises signal selectivity (Top-Decile Spread,
IC, excess CAGR/Sharpe vs EW_UNIV under 1.5x KRX STT cost stress).

NOTE: Uses current FDR listings (survivorship bias present; paid_delisted_ohlcv_vendor remains False).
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
from scipy.stats import spearmanr

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

EXP_DIR = REPO_ROOT / "data" / "cache" / "stock_universe_krx_expanded"
BASE_DIR = REPO_ROOT / "data" / "cache" / "stock_universe_30yr"
BENCH_DIR = REPO_ROOT / "benchmarks"
START_DATE = "2015-01-01"
END_DATE = "2026-08-31"
KRX_SELL = 0.0028
KRX_BUY = 0.0012


def _fetch_expanded_universe(target_n: int = 120) -> Dict[str, pd.Series]:
    import FinanceDataReader as fdr

    EXP_DIR.mkdir(parents=True, exist_ok=True)
    # Seed with existing 36 cached KRX symbols first so expanded strictly contains baseline
    prices: Dict[str, pd.Series] = {}
    for p in sorted(BASE_DIR.glob("KOS*_*.parquet")):
        code = p.stem.split("_", 1)[1].zfill(6)
        if code == "008400":
            continue
        df = pd.read_parquet(p)
        c = pd.to_numeric(df["close"], errors="coerce").mask(lambda x: x <= 0, np.nan).dropna().sort_index()
        c.index = pd.to_datetime(c.index)
        c = c.loc[(c.index >= START_DATE) & (c.index <= END_DATE)]
        if len(c) >= 500:
            prices[code] = c

    need = max(0, target_n - len(prices))
    if need > 0:
        # Check already-downloaded expanded parquets first
        for p in sorted(EXP_DIR.glob("*.parquet")):
            code = p.stem.zfill(6)
            if code in prices:
                continue
            df = pd.read_parquet(p)
            c_col = "Close" if "Close" in df.columns else "close"
            c = pd.to_numeric(df[c_col], errors="coerce").mask(lambda x: x <= 0, np.nan).dropna().sort_index()
            c.index = pd.to_datetime(c.index)
            c = c.loc[(c.index >= START_DATE) & (c.index <= END_DATE)]
            if len(c) >= 500:
                prices[code] = c
            if len(prices) >= target_n:
                break

    if len(prices) < target_n:
        try:
            listing = fdr.StockListing("KRX")
            if "Marcap" in listing.columns:
                listing = listing.sort_values("Marcap", ascending=False)
            elif "Amount" in listing.columns:
                listing = listing.sort_values("Amount", ascending=False)
            code_col = "Code" if "Code" in listing.columns else "Symbol"
            for raw_code in listing[code_col].astype(str):
                if len(prices) >= target_n:
                    break
                code = raw_code.zfill(6)
                if not code.isdigit() or code in prices:
                    continue
                # Skip preferred shares (last digit != 0)
                if not code.endswith("0"):
                    continue
                try:
                    df = fdr.DataReader(code, START_DATE, END_DATE)
                    time.sleep(0.05)
                    if df is None or df.empty or "Close" not in df.columns:
                        continue
                    c = pd.to_numeric(df["Close"], errors="coerce").mask(lambda x: x <= 0, np.nan).dropna().sort_index()
                    c.index = pd.to_datetime(c.index)
                    if len(c) >= 1200:
                        df.to_parquet(EXP_DIR / f"{code}.parquet")
                        prices[code] = c
                except Exception:
                    continue
        except Exception as e:
            print(f"FDR listing fetch failed: {e}", flush=True)
    return prices


def _eval_pool(label: str, prices: Dict[str, pd.Series], top_k: int = 10) -> Dict[str, Any]:
    cal = prices["005930"].loc[(prices["005930"].index >= "2017-01-01") & (prices["005930"].index <= END_DATE)].index
    reb = cal[::21]
    ics, spreads, top_15_r, ew_r = [], [], [], []
    prev_syms: set = set()
    for i in range(len(reb) - 1):
        dt, dt_n = reb[i], reb[i + 1]
        rows = []
        for sym, ps in prices.items():
            ps_p = ps.loc[ps.index < dt]
            if len(ps_p) < 253 or dt_n > ps.index[-1]:
                continue
            p0, p1 = float(ps.asof(dt)), float(ps.asof(dt_n))
            if not (math.isfinite(p0) and math.isfinite(p1) and p0 > 0):
                continue
            if (dt - ps.index[ps.index <= dt][-1]).days > 7:
                continue
            mom = float(ps_p.iloc[-21] / ps_p.iloc[-252] - 1.0)
            rows.append((sym, mom, p1 / p0 - 1.0))
        if len(rows) < 20:
            continue
        df = pd.DataFrame(rows, columns=["sym", "mom", "ret"])
        ic, _ = spearmanr(df["mom"], df["ret"])
        if math.isfinite(ic):
            ics.append(float(ic))
        df_s = df.sort_values("mom", ascending=False)
        top_df = df_s.head(top_k)
        bot_df = df_s.tail(top_k)
        spreads.append(float(top_df["ret"].mean() - bot_df["ret"].mean()))
        ew_r.append(float(df["ret"].mean()))
        new_s = set(top_df["sym"].tolist())
        cost_15 = 1.5 * ((len(prev_syms - new_s) / top_k) * KRX_SELL + (len(new_s - prev_syms) / top_k) * KRX_BUY)
        top_15_r.append(float(top_df["ret"].mean()) - cost_15)
        prev_syms = new_s

    ppy = 252.0 / 21.0
    def _st(arr: List[float]) -> Dict[str, float]:
        a = np.asarray(arr, dtype=np.float64)
        ny = len(a) / ppy
        eq = np.cumprod(1.0 + np.clip(a, -0.95, 5.0))
        cagr = (float(eq[-1]) ** (1.0 / ny) - 1.0) * 100.0
        vol = float(np.std(a, ddof=1) * math.sqrt(ppy) * 100.0)
        sh = ((float(np.mean(a)) - 0.02 / ppy) / (float(np.std(a, ddof=1)) + 1e-12)) * math.sqrt(ppy)
        pk = np.maximum.accumulate(eq)
        mdd = float(np.min((eq - pk) / pk) * 100.0)
        return {"cagr_pct": round(cagr, 2), "vol_pct": round(vol, 2), "sharpe": round(sh, 2), "mdd_pct": round(mdd, 2)}

    m_top = _st(top_15_r)
    m_ew = _st(ew_r)
    return {
        "label": label,
        "n_symbols": len(prices),
        "n_periods": len(ew_r),
        "rank_ic": round(float(np.mean(ics)), 4),
        "top_minus_bot_21d_pct": round(float(np.mean(spreads) * 100.0), 3),
        "top10_net_1_5x": m_top,
        "ew_univ": m_ew,
        "excess_cagr_over_ew_pct": round(m_top["cagr_pct"] - m_ew["cagr_pct"], 2),
        "excess_sharpe_over_ew": round(m_top["sharpe"] - m_ew["sharpe"], 2),
    }


def main() -> int:
    base_syms = {}
    for p in sorted(BASE_DIR.glob("KOS*_*.parquet")):
        code = p.stem.split("_", 1)[1].zfill(6)
        if code == "008400":
            continue
        df = pd.read_parquet(p)
        c = pd.to_numeric(df["close"], errors="coerce").mask(lambda x: x <= 0, np.nan).dropna().sort_index()
        c.index = pd.to_datetime(c.index)
        c = c.loc[(c.index >= START_DATE) & (c.index <= END_DATE)]
        if len(c) >= 500:
            base_syms[code] = c

    exp_syms = _fetch_expanded_universe(target_n=120)
    r_base = _eval_pool("KRX_BASE_36", base_syms, top_k=10)
    r_exp = _eval_pool(f"KRX_EXPANDED_{len(exp_syms)}", exp_syms, top_k=10)
    print(json.dumps(r_base, indent=2), flush=True)
    print(json.dumps(r_exp, indent=2), flush=True)
    out = BENCH_DIR / "krx_breadth_expansion_ab.json"
    out.write_text(json.dumps({
        "experiment": "ITEM4_KRX_BREADTH_EXPANSION_AB",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "survivorship_warning": "Current FDR KRX listings only (paid_delisted_ohlcv_vendor remains False).",
        "base": r_base,
        "expanded": r_exp,
    }, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
