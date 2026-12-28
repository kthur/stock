"""
scripts/run_item2_global_largecap_normalized_ab.py — Item 2 Re-Test (SHADOW_ONLY).

Tests whether P6's global large-cap IC dilution (`+0.0323 -> +0.0163`) was caused by mixing
unnormalized local-currency returns across JP/TW/EU/US/KRX. Compares 6 purged OOS
`CatBoostRanker(base20)` variants (`2018-01 ~ 2026-08`, `fwd_end_date < test_start`):
  A. `BASE_89_LOCAL`                (P6 reference)
  B. `BASE_89_KRW_FX`               (US+KRX converted to common KRW)
  C. `GLOBAL_133_LOCAL_POOL`        (naive P6 pooling reference)
  D. `GLOBAL_133_KRW_FX_POOL`       (all 133 stocks converted to causal KRW via real FDR FX)
  E. `GLOBAL_133_WITHIN_MKT_Z`      (features & target z-scored strictly within each market on each date!)
  F. `GLOBAL_133_KRW_FX_WITHIN_MKT_Z` (KRW conversion + within-market normalization)

Also reports per-market (`US`, `KRX`, `JP`, `TW`, `EU`) Rank IC breakdown.
Outputs: benchmarks/item2_global_largecap_normalized_ab.json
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

from src.pipeline.nextgen_ranker_scorer import BASE20_FEATURES, _compute_symbol_base20_features

BASE_UNI_DIR = REPO_ROOT / "data" / "cache" / "stock_universe_30yr"
GLOBAL_DIR = REPO_ROOT / "data" / "cache" / "stock_universe_global_largecap"
FX_CACHE_DIR = REPO_ROOT / "data" / "cache" / "fx_global_largecap"
OUT_JSON = REPO_ROOT / "benchmarks" / "item2_global_largecap_normalized_ab.json"


def _zscore_series(s: pd.Series) -> pd.Series:
    a = pd.to_numeric(s, errors="coerce").to_numpy(dtype=np.float64)
    m = np.isfinite(a)
    if int(np.sum(m)) < 2:
        return pd.Series(0.0, index=s.index)
    mu = float(np.mean(a[m]))
    sd = float(np.std(a[m]))
    if not math.isfinite(sd) or sd <= 1e-12:
        return pd.Series(0.0, index=s.index)
    out = np.where(m, (a - mu) / sd, 0.0)
    return pd.Series(out, index=s.index)


def _fetch_fx_to_krw() -> Dict[str, pd.Series]:
    """Fetch real free FX pairs via FinanceDataReader and construct `<CCY>_KRW` series."""
    import FinanceDataReader as fdr

    FX_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    specs = {
        "USD_KRW": ("USD/KRW", False),
        "USD_JPY": ("USD/JPY", False),
        "EUR_USD": ("EUR/USD", False),
        "USD_CHF": ("USD/CHF", False),
        "USD_DKK": ("USD/DKK", False),
        "USD_TWD": ("USD/TWD", False),
        "GBP_USD": ("GBPUSD=X", False),
    }
    raw: Dict[str, pd.Series] = {}
    for key, (ticker, _) in specs.items():
        p = FX_CACHE_DIR / f"{key}.parquet"
        df = None
        if p.exists():
            try:
                df = pd.read_parquet(p)
            except Exception:
                df = None
        if df is None or df.empty:
            try:
                df = fdr.DataReader(ticker, "2010-01-01", "2026-08-31")
                if df is not None and not df.empty:
                    df.to_parquet(p)
            except Exception as exc:
                print(f"  [FX SKIP] {key} ({ticker}): {type(exc).__name__}", flush=True)
                continue
        c = pd.to_numeric(df["Close"], errors="coerce").mask(lambda x: x <= 0.0, np.nan).dropna()
        c.index = pd.to_datetime(c.index).normalize()
        raw[key] = c[~c.index.duplicated(keep="last")].sort_index()

    usdkrw = raw.get("USD_KRW")
    if usdkrw is None:
        return {}
    out: Dict[str, pd.Series] = {"KRW": pd.Series(1.0, index=usdkrw.index), "USD": usdkrw}
    if "USD_JPY" in raw:
        out["JPY"] = (usdkrw / raw["USD_JPY"].reindex(usdkrw.index).ffill()).dropna()
    if "EUR_USD" in raw:
        out["EUR"] = (usdkrw * raw["EUR_USD"].reindex(usdkrw.index).ffill()).dropna()
    if "USD_CHF" in raw:
        out["CHF"] = (usdkrw / raw["USD_CHF"].reindex(usdkrw.index).ffill()).dropna()
    if "USD_DKK" in raw:
        out["DKK"] = (usdkrw / raw["USD_DKK"].reindex(usdkrw.index).ffill()).dropna()
    if "USD_TWD" in raw:
        out["TWD"] = (usdkrw / raw["USD_TWD"].reindex(usdkrw.index).ffill()).dropna()
    if "GBP_USD" in raw:
        out["GBP"] = (usdkrw * raw["GBP_USD"].reindex(usdkrw.index).ffill()).dropna()
    return out


def _infer_market_and_ccy(stem: str) -> Tuple[str, str]:
    su = stem.upper()
    if su.startswith("KOSPI_") or su.startswith("KOSDAQ_"):
        return "KRX", "KRW"
    if su.startswith("JAPAN_TSE_"):
        return "JP", "JPY"
    if su.startswith("TAIWAN_TWSE_"):
        return "TW", "TWD"
    if su.startswith("EUROPE_STOXX_"):
        if "_SW" in su:
            return "EU", "CHF"
        if "_CO" in su:
            return "EU", "DKK"
        if "_L" in su:
            return "EU", "GBP"
        return "EU", "EUR"
    return "US", "USD"


def _load_frames(include_global: bool) -> List[Tuple[str, str, str, pd.DataFrame]]:
    items: List[Tuple[str, str, str, pd.DataFrame]] = []
    for p in sorted(BASE_UNI_DIR.glob("*.parquet")):
        stem = p.stem
        if stem.upper().startswith("FX_") or "fx_rates" in stem.lower():
            continue
        mkt, ccy = _infer_market_and_ccy(stem)
        try:
            items.append((stem, mkt, ccy, pd.read_parquet(p)))
        except Exception:
            continue
    if include_global:
        for p in sorted(GLOBAL_DIR.glob("*.parquet")):
            stem = p.stem
            mkt, ccy = _infer_market_and_ccy(stem)
            try:
                items.append((stem, mkt, ccy, pd.read_parquet(p)))
            except Exception:
                continue
    return items


def _eval_config(
    name: str,
    frames: List[Tuple[str, str, str, pd.DataFrame]],
    fx_to_krw: Dict[str, pd.Series],
    *,
    use_krw_fx: bool,
    within_mkt_z: bool,
) -> Dict[str, Any]:
    import catboost as cb
    from sklearn.preprocessing import StandardScaler

    end_ts = pd.Timestamp("2026-08-31")
    per_sym = []
    date_counts: Dict[pd.Timestamp, int] = {}
    for sym, mkt, ccy, df in frames:
        if use_krw_fx and ccy not in fx_to_krw:
            continue
        feat = _compute_symbol_base20_features(df, sym, is_krx=(mkt == "KRX"), end_ts=end_ts)
        if feat.empty:
            continue
        feat = feat[feat["date"] >= pd.Timestamp("2012-01-01")].copy()
        if len(feat) < 300:
            continue
        feat["market_grp"] = mkt
        feat["ccy"] = ccy
        per_sym.append(feat)
        for dt in feat["date"]:
            date_counts[dt] = date_counts.get(dt, 0) + 1

    valid_dates = sorted(dt for dt, cnt in date_counts.items() if cnt >= 25)
    sample_dates = valid_dates[::5]
    grid = pd.DataFrame({"date": pd.DatetimeIndex(sample_dates)})
    rows = []
    for raw in per_sym:
        al = pd.merge_asof(grid, raw, on="date", direction="backward", tolerance=pd.Timedelta(days=4))
        if use_krw_fx:
            ccy = str(raw["ccy"].iloc[0])
            fx_s = fx_to_krw[ccy].rename("fx_krw").reset_index()
            fx_s.columns = ["date", "fx_krw"]
            al = pd.merge_asof(al.sort_values("date"), fx_s.sort_values("date"), on="date", direction="backward")
            al["px_tgt"] = al["close_loc"] * al["fx_krw"].ffill()
            al = al.drop(columns=["fx_krw"])
        else:
            al["px_tgt"] = al["close_loc"]
        rows.append(al)

    full = pd.concat(rows, ignore_index=True).dropna(subset=["px_tgt", "mom_12_1", "px_sma200", "vol_20d"]).sort_values(["symbol", "date"]).reset_index(drop=True)
    fwd_map = {sample_dates[k]: sample_dates[k + 4] for k in range(len(sample_dates) - 4)}
    full["fwd_ret"] = full.groupby("symbol")["px_tgt"].shift(-4) / full["px_tgt"] - 1.0
    full["fwd_end_date"] = full["date"].map(fwd_map)
    full["raw_target"] = (full["fwd_ret"] / (full["vol_20d"] * math.sqrt(20.0))).clip(-20.0, 20.0)
    full = full.dropna(subset=["fwd_ret", "fwd_end_date", "raw_target"]).sort_values(["date", "symbol"]).reset_index(drop=True)

    feat_cols = list(BASE20_FEATURES)
    if within_mkt_z:
        # Strictly same-date, within-market cross-sectional z-score (removes country/FX/rate regime offsets!)
        grp_keys = ["date", "market_grp"]
        for fc in feat_cols:
            full[fc] = full.groupby(grp_keys)[fc].transform(_zscore_series)
        full["target"] = full.groupby(grp_keys)["raw_target"].transform(_zscore_series)
    else:
        full["target"] = full["raw_target"]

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
        t_out = te[["date", "symbol", "market_grp", "fwd_ret", "target"]].copy()
        t_out["pred"] = mdl.predict(pd.DataFrame(x_te, columns=feat_cols))
        oos_parts.append(t_out)

    oos = pd.concat(oos_parts, ignore_index=True)
    ics, spreads, widths = [], [], []
    for _, grp in oos.groupby("date"):
        if len(grp) < 25:
            continue
        c = grp["pred"].corr(grp["fwd_ret"], method="spearman")
        if np.isfinite(c):
            ics.append(float(c))
        qh, ql = grp["pred"].quantile(0.90), grp["pred"].quantile(0.10)
        spreads.append(float(grp.loc[grp["pred"] >= qh, "fwd_ret"].mean() - grp.loc[grp["pred"] <= ql, "fwd_ret"].mean()))
        widths.append(len(grp))

    per_mkt_ic: Dict[str, float] = {}
    for mkt, sub_m in oos.groupby("market_grp"):
        m_ics = []
        for _, g in sub_m.groupby("date"):
            if len(g) >= 6:
                c = g["pred"].corr(g["fwd_ret"], method="spearman")
                if np.isfinite(c):
                    m_ics.append(float(c))
        if m_ics:
            per_mkt_ic[str(mkt)] = round(float(np.mean(m_ics)), 4)

    ic_m = float(np.mean(ics)) if ics else 0.0
    ic_sd = float(np.std(ics)) if len(ics) > 1 else 1.0
    return {
        "config": name,
        "n_symbols": len(per_sym),
        "oos_dates": len(ics),
        "median_cross_section": int(np.median(widths)) if widths else 0,
        "rank_ic_20d": round(ic_m, 4),
        "icir_20d": round(ic_m / max(1e-6, ic_sd), 4),
        "top_bot_decile_spread_20d_pct": round(float(np.mean(spreads)) * 100.0, 3) if spreads else None,
        "per_market_rank_ic": per_mkt_ic,
    }


def main() -> int:
    t0 = time.monotonic()
    print("\n=== ITEM 2: Global Large-Cap Normalized Re-Test (FX-KRW & Within-Market Z-Score) ===", flush=True)
    fx_map = _fetch_fx_to_krw()
    print(f"  FX-to-KRW currencies ready: {sorted(fx_map.keys())}", flush=True)
    base_frames = _load_frames(include_global=False)
    glob_frames = _load_frames(include_global=True)

    configs = [
        ("A_BASE_89_LOCAL", base_frames, False, False),
        ("B_BASE_89_KRW_FX", base_frames, True, False),
        ("C_GLOBAL_133_LOCAL_POOL", glob_frames, False, False),
        ("D_GLOBAL_133_KRW_FX_POOL", glob_frames, True, False),
        ("E_GLOBAL_133_WITHIN_MKT_Z", glob_frames, False, True),
        ("F_GLOBAL_133_KRW_FX_WITHIN_MKT_Z", glob_frames, True, True),
    ]
    rows = []
    for name, frms, ufx, wmz in configs:
        r = _eval_config(name, frms, fx_map, use_krw_fx=ufx, within_mkt_z=wmz)
        rows.append(r)
        print(
            f"  [{name:32s}] N={r['n_symbols']:3d} IC={r['rank_ic_20d']:+.4f} ICIR={r['icir_20d']:+.4f} "
            f"Spread={r['top_bot_decile_spread_20d_pct']:+.3f}% | mkts={r['per_market_rank_ic']}",
            flush=True,
        )

    out = {
        "experiment": "ITEM_2_GLOBAL_LARGECAP_FX_AND_WITHIN_MKT_Z_AB",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "fx_currencies_loaded": sorted(fx_map.keys()),
        "results": rows,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_JSON} ({out['elapsed_sec']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
