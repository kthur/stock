"""
scripts/run_p6_breadth_and_tr_audit.py — Priority 6 Global Large-Cap Breadth, TR Gap Audit & IS Summary.

1. Audits cached 15 free TR ETFs (`data/cache/tr_etf_experiment/`) vs price indices (`historical_30yr/`).
2. Fetches liquid global large-cap equities (JP/EU/TW/US-additional) via `FinanceDataReader` into
   isolated `data/cache/stock_universe_global_largecap/` (never mutating frozen `stock_universe_30yr/`),
   then runs a strict purged `CatBoostRanker(base20)` Rank IC & Top-Decile breadth comparison:
   `BASE_89 (US+KRX)` vs `GLOBAL_LARGECAP_EXPANDED`.
3. Reports honest `ImplementationShortfallTracker` status (`NO_LIVE_FILLS_PRIOR_1_0` until VTS/live fills arrive)
   and `G3` vendor drop-in adapter readiness (`paid_delisted_ohlcv_vendor=false`).

Outputs: benchmarks/p6_breadth_and_tr_audit.json
"""

from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.data_layer.vendor_pit_adapter import audit_tr_vs_price_dividend_gap
from src.execution.implementation_shortfall_tracker import ImplementationShortfallTracker
from src.pipeline.nextgen_ranker_scorer import BASE20_FEATURES, _compute_symbol_base20_features

BASE_UNI_DIR = REPO_ROOT / "data" / "cache" / "stock_universe_30yr"
GLOBAL_DIR = REPO_ROOT / "data" / "cache" / "stock_universe_global_largecap"
HIST_DIR = REPO_ROOT / "data" / "cache" / "historical_30yr"
TR_DIR = REPO_ROOT / "data" / "cache" / "tr_etf_experiment"
OUT_JSON = REPO_ROOT / "benchmarks" / "p6_breadth_and_tr_audit.json"

# Liquid global large-cap tickers across JP, TW, EU, and additional US S&P 500 leaders
GLOBAL_EXTRA_TICKERS: Tuple[Tuple[str, str], ...] = (
    # Japan TSE large caps
    ("JAPAN_TSE", "7203.T"), ("JAPAN_TSE", "6758.T"), ("JAPAN_TSE", "9984.T"), ("JAPAN_TSE", "8306.T"),
    ("JAPAN_TSE", "6861.T"), ("JAPAN_TSE", "8035.T"), ("JAPAN_TSE", "9432.T"), ("JAPAN_TSE", "4063.T"),
    ("JAPAN_TSE", "6501.T"), ("JAPAN_TSE", "7974.T"),
    # Taiwan TWSE large caps
    ("TAIWAN_TWSE", "2330.TW"), ("TAIWAN_TWSE", "2317.TW"), ("TAIWAN_TWSE", "2454.TW"), ("TAIWAN_TWSE", "2308.TW"),
    ("TAIWAN_TWSE", "2881.TW"), ("TAIWAN_TWSE", "2882.TW"), ("TAIWAN_TWSE", "2412.TW"), ("TAIWAN_TWSE", "3711.TW"),
    # Europe large caps
    ("EUROPE_STOXX", "ASML.AS"), ("EUROPE_STOXX", "MC.PA"), ("EUROPE_STOXX", "SAP.DE"), ("EUROPE_STOXX", "SIE.DE"),
    ("EUROPE_STOXX", "NESN.SW"), ("EUROPE_STOXX", "NOVO-B.CO"), ("EUROPE_STOXX", "AZN.L"), ("EUROPE_STOXX", "OR.PA"),
    ("EUROPE_STOXX", "TTE.PA"), ("EUROPE_STOXX", "AIR.PA"),
    # Additional US liquid S&P500 / NDX large caps
    ("SP500", "COST"), ("SP500", "HD"), ("SP500", "MA"), ("SP500", "V"), ("SP500", "AVGO"),
    ("SP500", "LLY"), ("SP500", "PG"), ("SP500", "MRK"), ("SP500", "PEP"), ("SP500", "ABBV"),
    ("SP500", "TMO"), ("SP500", "ACN"), ("SP500", "ADBE"), ("SP500", "CRM"), ("SP500", "LIN"),
)


def _fetch_global_extra() -> Dict[str, Any]:
    import FinanceDataReader as fdr

    GLOBAL_DIR.mkdir(parents=True, exist_ok=True)
    fetched: List[str] = []
    skipped: Dict[str, str] = {}
    for mkt, ticker in GLOBAL_EXTRA_TICKERS:
        safe = ticker.replace(".", "_").replace("-", "_")
        out_p = GLOBAL_DIR / f"{mkt}_{safe}.parquet"
        if out_p.exists():
            fetched.append(f"{mkt}:{ticker}")
            continue
        try:
            df = fdr.DataReader(ticker, "2010-01-01", "2026-08-31")
            if df is None or len(df) < 500:
                skipped[ticker] = f"TOO_SHORT:{0 if df is None else len(df)}"
                continue
            df.to_parquet(out_p)
            fetched.append(f"{mkt}:{ticker}")
        except Exception as exc:
            skipped[ticker] = f"{type(exc).__name__}"
    return {"fetched_count": len(fetched), "skipped_count": len(skipped), "skipped_sample": dict(list(skipped.items())[:10])}


def _eval_base20_breadth_ic(frames: List[Tuple[str, bool, pd.DataFrame]], *, start_oos: str = "2018-01-01") -> Dict[str, Any]:
    import catboost as cb
    from sklearn.preprocessing import StandardScaler

    end_ts = pd.Timestamp("2026-08-31")
    per_sym = []
    date_counts: Dict[pd.Timestamp, int] = {}
    for sym, is_krx, df in frames:
        feat = _compute_symbol_base20_features(df, sym, is_krx=is_krx, end_ts=end_ts)
        if feat.empty:
            continue
        feat = feat[feat["date"] >= pd.Timestamp("2012-01-01")].copy()
        if len(feat) < 300:
            continue
        per_sym.append(feat)
        for dt in feat["date"]:
            date_counts[dt] = date_counts.get(dt, 0) + 1
    valid_dates = sorted(dt for dt, cnt in date_counts.items() if cnt >= 25)
    if len(valid_dates) < 120:
        return {"status": "INSUFFICIENT_DATES"}
    sample_dates = valid_dates[::5]
    grid = pd.DataFrame({"date": pd.DatetimeIndex(sample_dates)})
    rows = []
    for raw in per_sym:
        al = pd.merge_asof(grid, raw, on="date", direction="backward", tolerance=pd.Timedelta(days=4))
        rows.append(al)
    full = pd.concat(rows, ignore_index=True).dropna(subset=["close_loc", "mom_12_1", "px_sma200", "vol_20d"]).sort_values(["symbol", "date"]).reset_index(drop=True)
    fwd_map = {sample_dates[k]: sample_dates[k + 4] for k in range(len(sample_dates) - 4)}
    full["fwd_ret"] = full.groupby("symbol")["close_loc"].shift(-4) / full["close_loc"] - 1.0
    full["fwd_end_date"] = full["date"].map(fwd_map)
    full["target"] = (full["fwd_ret"] / (full["vol_20d"] * math.sqrt(20.0))).clip(-20.0, 20.0)
    full = full.dropna(subset=["fwd_ret", "fwd_end_date", "target"]).sort_values(["date", "symbol"]).reset_index(drop=True)

    feat_cols = list(BASE20_FEATURES)
    oos_parts = []
    for yr in (2018, 2020, 2022, 2024):
        ts = pd.Timestamp(f"{yr}-01-01")
        te_end = pd.Timestamp(f"{yr + 2}-01-01")
        tr = full[full["fwd_end_date"] < ts].copy()
        te = full[(full["date"] >= ts) & (full["date"] < te_end)].copy()
        if len(tr) < 1500 or len(te) < 300:
            continue
        assert pd.Timestamp(tr["fwd_end_date"].max()) < ts
        tr = tr[tr.groupby("date")["symbol"].transform("count") >= 25].sort_values(["date", "symbol"]).reset_index(drop=True)
        sc = StandardScaler()
        x_tr = np.nan_to_num(sc.fit_transform(tr[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)), 0.0)
        x_te = np.nan_to_num(sc.transform(te[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)), 0.0)
        y_tr = tr["target"].to_numpy(dtype=np.float64)
        d_tr = tr["date"].to_numpy()
        gids = pd.factorize(d_tr, sort=True)[0].astype(np.int32)
        pct = pd.Series(y_tr).groupby(pd.Series(d_tr), sort=True).rank(pct=True).to_numpy(dtype=np.float64)
        y_cb = np.floor(np.nan_to_num(pct, nan=0.5) * 5).clip(0, 4).astype(np.float64) / 4.0
        mdl = cb.CatBoostRanker(iterations=120, depth=4, learning_rate=0.05, loss_function="YetiRank", random_seed=42, thread_count=4, verbose=False)
        mdl.fit(cb.Pool(pd.DataFrame(x_tr, columns=feat_cols), y_cb, group_id=gids), verbose=False)
        t_out = te[["date", "symbol", "fwd_ret"]].copy()
        t_out["pred"] = mdl.predict(pd.DataFrame(x_te, columns=feat_cols))
        oos_parts.append(t_out)

    if not oos_parts:
        return {"status": "NO_OOS_FOLDS"}
    oos = pd.concat(oos_parts, ignore_index=True)
    ics, spreads, widths = [], [], []
    for _, grp in oos.groupby("date"):
        if len(grp) < 25:
            continue
        c = grp["pred"].corr(grp["fwd_ret"], method="spearman")
        if np.isfinite(c):
            ics.append(float(c))
        q_hi = grp["pred"].quantile(0.90)
        q_lo = grp["pred"].quantile(0.10)
        spreads.append(float(grp.loc[grp["pred"] >= q_hi, "fwd_ret"].mean() - grp.loc[grp["pred"] <= q_lo, "fwd_ret"].mean()))
        widths.append(len(grp))
    ic_m = float(np.mean(ics)) if ics else 0.0
    ic_sd = float(np.std(ics)) if len(ics) > 1 else 1.0
    return {
        "n_symbols": len(per_sym),
        "oos_dates": len(ics),
        "median_cross_section": int(np.median(widths)) if widths else 0,
        "rank_ic_20d": round(ic_m, 4),
        "icir_20d": round(ic_m / max(1e-6, ic_sd), 4),
        "top_bot_decile_spread_20d_pct": round(float(np.mean(spreads)) * 100.0, 3) if spreads else None,
        "note": "Local-currency forward returns (FX-neutral cross-sectional breadth test; survivorship caveat applies).",
    }


def main() -> int:
    t0 = time.monotonic()
    print("\n=== PRIORITY 6: TR Dividend Gap Audit, Global Large-Cap Breadth & IS Tracker ===", flush=True)
    tr_audit = audit_tr_vs_price_dividend_gap(HIST_DIR, TR_DIR)
    print(f"  [6A TR Audit] n_pairs={tr_audit['n_pairs']} median_gap={tr_audit['median_gap_pp_yr']}pp/yr", flush=True)

    fetch_stats = _fetch_global_extra()
    print(f"  [6B Global Fetch] {fetch_stats}", flush=True)

    base_frames: List[Tuple[str, bool, pd.DataFrame]] = []
    for p in sorted(BASE_UNI_DIR.glob("*.parquet")):
        stem = p.stem
        mkt, sym = stem.split("_", 1) if "_" in stem else ("SP500", stem)
        if mkt.upper() == "FX" or "fx_rates" in stem:
            continue
        is_krx = mkt.upper() in ("KOSPI", "KOSDAQ")
        try:
            base_frames.append((sym, is_krx, pd.read_parquet(p)))
        except Exception:
            continue

    extra_frames: List[Tuple[str, bool, pd.DataFrame]] = []
    for p in sorted(GLOBAL_DIR.glob("*.parquet")):
        stem = p.stem
        try:
            extra_frames.append((stem, False, pd.read_parquet(p)))
        except Exception:
            continue

    res_base = _eval_base20_breadth_ic(base_frames)
    res_exp = _eval_base20_breadth_ic(base_frames + extra_frames)
    print(f"  [6B BASE_89]  {res_base}", flush=True)
    print(f"  [6B GLOBAL+]  {res_exp}", flush=True)

    is_tracker = ImplementationShortfallTracker()
    is_summary = is_tracker.get_cost_multiplier_summary()
    print(f"  [6C IS Tracker] {is_summary}", flush=True)

    out = {
        "experiment": "PRIORITY_6_GLOBAL_BREADTH_TR_GAP_AND_IS_TRACKER",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "paid_delisted_ohlcv_vendor": False,
        "tr_vs_price_audit": tr_audit,
        "global_fetch_stats": fetch_stats,
        "breadth_comparison_2018_2026": {
            "BASE_89_US_KRX": res_base,
            "GLOBAL_LARGECAP_EXPANDED": res_exp,
        },
        "implementation_shortfall_tracker": is_summary,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
