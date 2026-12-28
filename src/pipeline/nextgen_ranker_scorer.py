"""
src/pipeline/nextgen_ranker_scorer.py — Causal Daily CatBoostRanker(base20) Scorer for Shadow Books.

Produces strictly purged walk-forward predictions matching Next-Gen Exp 1 & Exp 6
(`ENG65_BASECAT35_EMA05`, 20 base OHLCV features, `CatBoostRanker(loss_function='YetiRank')`,
`StandardScaler` fit strictly on training rows with `fwd_end_date < as_of_date`).

Design guarantees:
  - Writes ONLY to `data/shadow/nextgen_base20_scores.parquet` (plus cached `.cbm`/`.joblib`/`_meta.json`).
    NEVER mutates frozen research artifact `data/cache/nextgen_exp1_oos.parquet`.
  - Supports local 30-year parquet universe (`data/cache/stock_universe_30yr/*.parquet`) and
    CI `stock_prices.db` fallback (only when `allow_stock_db=True`).
  - Fails closed (`status='UNAVAILABLE'`) if CatBoost is missing or real history is insufficient;
    never fabricates predictions or neutral fills.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent.parent

DEFAULT_STOCK_UNIVERSE_DIR = ROOT / "data" / "cache" / "stock_universe_30yr"
DEFAULT_STOCK_PRICES_DB = ROOT / "stock_prices.db"
DEFAULT_MACRO_PATH = ROOT / "data" / "cache" / "historical_30yr" / "macro_extended_series.parquet"
DEFAULT_SHADOW_DIR = ROOT / "data" / "shadow"
DEFAULT_SCORES_PATH = DEFAULT_SHADOW_DIR / "nextgen_base20_scores.parquet"
DEFAULT_MODEL_PATH = DEFAULT_SHADOW_DIR / "nextgen_base20_catboost.cbm"
DEFAULT_SCALER_PATH = DEFAULT_SHADOW_DIR / "nextgen_base20_scaler.joblib"
DEFAULT_META_PATH = DEFAULT_SHADOW_DIR / "nextgen_base20_meta.json"

BASE20_FEATURES: Tuple[str, ...] = (
    "ret_1d", "ret_5d", "ret_10d", "ret_20d", "ret_60d", "ret_120d", "mom_12_1",
    "vol_20d", "vol_60d", "vol_ratio", "px_sma20", "px_sma60", "px_sma200",
    "dd_52w", "pos_52w", "atr14_pct", "rsi14", "vol_surge", "intraday_range", "skew_20d",
)


def _compute_symbol_base20_features(
    df: pd.DataFrame,
    symbol: str,
    *,
    is_krx: bool,
    end_ts: pd.Timestamp,
) -> pd.DataFrame:
    """Compute exact causal 20-feature frame matching Next-Gen Exp 1."""
    if df is None or df.empty:
        return pd.DataFrame()
    work = df.copy()
    work.columns = [str(col).lower() for col in work.columns]
    if "date" in work.columns:
        work["date"] = pd.to_datetime(work["date"])
        work = work.set_index("date")
    else:
        work.index = pd.to_datetime(work.index)
    work = work.sort_index()
    work = work[~work.index.duplicated(keep="last")]
    work = work.loc[work.index <= end_ts]
    if "close" not in work.columns or len(work) < 280:
        return pd.DataFrame()

    c = pd.to_numeric(work["close"], errors="coerce").mask(lambda x: x <= 0.0, np.nan)
    if int(c.notna().sum()) < 280:
        return pd.DataFrame()
    h = pd.to_numeric(work["high"], errors="coerce").mask(c.isna(), np.nan) if "high" in work.columns else c
    low = pd.to_numeric(work["low"], errors="coerce").mask(c.isna(), np.nan) if "low" in work.columns else c
    v = pd.to_numeric(work["volume"], errors="coerce").fillna(0.0) if "volume" in work.columns else pd.Series(0.0, index=work.index)

    r1 = c.pct_change(fill_method=None)
    vol20 = r1.rolling(20, min_periods=15).std().replace(0.0, np.nan)
    vol60 = r1.rolling(60, min_periods=40).std().replace(0.0, np.nan)
    sma20 = c.rolling(20, min_periods=15).mean()
    sma60 = c.rolling(60, min_periods=40).mean()
    sma200 = c.rolling(200, min_periods=150).mean()
    hi252 = c.rolling(252, min_periods=120).max()
    lo252 = c.rolling(252, min_periods=120).min()
    tr = pd.concat([(h - low).abs(), (h - c.shift(1)).abs(), (low - c.shift(1)).abs()], axis=1).max(axis=1)
    delta = c.diff()
    gain = delta.clip(lower=0.0).rolling(14, min_periods=10).mean()
    loss = (-delta.clip(upper=0.0)).rolling(14, min_periods=10).mean().replace(0.0, np.nan)
    rsi14 = 100.0 - 100.0 / (1.0 + gain / loss)
    vol_ma20 = v.rolling(20, min_periods=10).mean().replace(0.0, np.nan)

    out = pd.DataFrame({
        "date": work.index.normalize(),
        "symbol": str(symbol),
        "is_krx": 1 if is_krx else 0,
        "close_loc": c.to_numpy(dtype=np.float64),
        "ret_1d": r1.to_numpy(dtype=np.float64),
        "ret_5d": c.pct_change(5, fill_method=None).to_numpy(dtype=np.float64),
        "ret_10d": c.pct_change(10, fill_method=None).to_numpy(dtype=np.float64),
        "ret_20d": c.pct_change(20, fill_method=None).to_numpy(dtype=np.float64),
        "ret_60d": c.pct_change(60, fill_method=None).to_numpy(dtype=np.float64),
        "ret_120d": c.pct_change(120, fill_method=None).to_numpy(dtype=np.float64),
        "mom_12_1": (c.shift(21) / c.shift(252) - 1.0).to_numpy(dtype=np.float64),
        "vol_20d": vol20.to_numpy(dtype=np.float64),
        "vol_60d": vol60.to_numpy(dtype=np.float64),
        "vol_ratio": (vol20 / vol60).to_numpy(dtype=np.float64),
        "px_sma20": (c / sma20 - 1.0).to_numpy(dtype=np.float64),
        "px_sma60": (c / sma60 - 1.0).to_numpy(dtype=np.float64),
        "px_sma200": (c / sma200 - 1.0).to_numpy(dtype=np.float64),
        "dd_52w": (c / hi252 - 1.0).to_numpy(dtype=np.float64),
        "pos_52w": ((c - lo252) / (hi252 - lo252).replace(0.0, np.nan)).to_numpy(dtype=np.float64),
        "atr14_pct": (tr.rolling(14, min_periods=10).mean() / c).to_numpy(dtype=np.float64),
        "rsi14": rsi14.to_numpy(dtype=np.float64),
        "vol_surge": (v / vol_ma20).clip(0.0, 10.0).to_numpy(dtype=np.float64),
        "intraday_range": ((h - low) / c).to_numpy(dtype=np.float64),
        "skew_20d": r1.rolling(20, min_periods=15).skew().to_numpy(dtype=np.float64),
    }).dropna(subset=["close_loc"]).sort_values("date")
    return out


def _load_raw_symbol_frames(
    *,
    universe_dir: Path,
    stock_prices_db: Path,
    allow_stock_db: bool,
) -> Tuple[List[Tuple[str, bool, pd.DataFrame]], str]:
    frames: List[Tuple[str, bool, pd.DataFrame]] = []
    if universe_dir.exists():
        parquets = sorted(universe_dir.glob("*.parquet"))
        if parquets:
            for p in parquets:
                stem = p.stem
                if "_" in stem:
                    mkt_tag, sym = stem.split("_", 1)
                else:
                    mkt_tag, sym = "SP500", stem
                is_krx = mkt_tag.upper() in ("KOSPI", "KOSDAQ")
                if is_krx:
                    sym = sym.zfill(6)
                try:
                    df = pd.read_parquet(p)
                except Exception:
                    continue
                frames.append((sym, is_krx, df))
            if frames:
                return frames, "stock_universe_30yr"

    if allow_stock_db and stock_prices_db.exists():
        conn = sqlite3.connect(str(stock_prices_db))
        try:
            tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "stock_prices" in tbls:
                all_df = pd.read_sql(
                    "SELECT symbol, date, open, high, low, close, volume FROM stock_prices ORDER BY symbol, date",
                    conn,
                )
                for sym, sub in all_df.groupby("symbol", sort=True):
                    sym_s = str(sym)
                    is_krx = (sym_s.isdigit() and len(sym_s) == 6) or sym_s.endswith((".KS", ".KQ"))
                    frames.append((sym_s, is_krx, sub.drop(columns=["symbol"])))
                if frames:
                    return frames, "stock_prices_db"
        finally:
            conn.close()
    return [], "none"


def _load_causal_usdkrw_series(macro_path: Path, end_ts: pd.Timestamp) -> Optional[pd.Series]:
    if not macro_path.exists():
        return None
    try:
        m = pd.read_parquet(macro_path).sort_index()
        m.index = pd.to_datetime(m.index).normalize()
        if "usdkrw" not in m.columns:
            return None
        fx = pd.to_numeric(m["usdkrw"], errors="coerce").mask(lambda x: x <= 0.0, np.nan).dropna()
        fx = fx.loc[fx.index <= end_ts]
        return fx if not fx.empty else None
    except Exception:
        return None


def _build_base20_panel(
    frames: List[Tuple[str, bool, pd.DataFrame]],
    *,
    end_ts: pd.Timestamp,
    sample_step: int = 5,
    macro_path: Path = DEFAULT_MACRO_PATH,
) -> Tuple[pd.DataFrame, pd.DataFrame, List[pd.Timestamp], str]:
    """Return `(train_grid_df, latest_inference_df, sample_dates, target_ccy)`."""
    fx_s = _load_causal_usdkrw_series(macro_path, end_ts)
    target_ccy = "KRW" if fx_s is not None else "LOCAL"

    per_sym: List[pd.DataFrame] = []
    date_counts: Dict[pd.Timestamp, int] = {}
    for sym, is_krx, df in frames:
        feat_df = _compute_symbol_base20_features(df, sym, is_krx=is_krx, end_ts=end_ts)
        if feat_df.empty:
            continue
        per_sym.append(feat_df)
        for dt in feat_df["date"]:
            date_counts[dt] = date_counts.get(dt, 0) + 1

    if not per_sym:
        return pd.DataFrame(), pd.DataFrame(), [], target_ccy

    valid_dates = sorted(dt for dt, cnt in date_counts.items() if cnt >= 15)
    if len(valid_dates) < 60:
        return pd.DataFrame(), pd.DataFrame(), [], target_ccy

    sample_dates = valid_dates[::sample_step]
    grid_df = pd.DataFrame({"date": pd.DatetimeIndex(sample_dates)})
    latest_dt = pd.Timestamp(valid_dates[-1])

    train_rows: List[pd.DataFrame] = []
    latest_rows: List[pd.DataFrame] = []
    fx_df = fx_s.rename("usdkrw").reset_index().rename(columns={"index": "date"}) if fx_s is not None else None
    if fx_df is not None:
        fx_df.columns = ["date", "usdkrw"]
        fx_df = fx_df.sort_values("date")

    for raw in per_sym:
        al = pd.merge_asof(grid_df, raw, on="date", direction="backward", tolerance=pd.Timedelta(days=4))
        if fx_df is not None and int(raw["is_krx"].iloc[0]) == 0:
            al = pd.merge_asof(al.sort_values("date"), fx_df, on="date", direction="backward")
            al["close_target"] = al["close_loc"] * al["usdkrw"].ffill()
            al = al.drop(columns=["usdkrw"])
        else:
            al["close_target"] = al["close_loc"]
        train_rows.append(al.drop(columns=["close_loc"]))

        last_row = raw.iloc[-1:]
        if (latest_dt - pd.Timestamp(last_row["date"].iloc[0])).days <= 5:
            lr = last_row.copy()
            lr["date"] = latest_dt
            latest_rows.append(lr.drop(columns=["close_loc"]))

    train_df = (
        pd.concat(train_rows, ignore_index=True)
        .dropna(subset=["close_target", "mom_12_1", "px_sma200", "vol_20d"])
        .sort_values(["date", "symbol"])
        .reset_index(drop=True)
    )
    latest_df = (
        pd.concat(latest_rows, ignore_index=True)
        .dropna(subset=["mom_12_1", "px_sma200", "vol_20d"])
        .sort_values("symbol")
        .reset_index(drop=True)
        if latest_rows
        else pd.DataFrame()
    )
    return train_df, latest_df, sample_dates, target_ccy


def _build_quintile_labels(dates_arr: np.ndarray, y_vals: np.ndarray, n_bins: int = 5) -> Tuple[np.ndarray, np.ndarray]:
    y_arr = np.nan_to_num(np.asarray(y_vals, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    d_ser = pd.Series(dates_arr)
    group_ids = pd.factorize(dates_arr, sort=True)[0].astype(np.int32)
    pct_rank = pd.Series(y_arr).groupby(d_ser, sort=True).rank(pct=True, method="average").to_numpy(dtype=np.float64)
    y_int = np.floor(np.nan_to_num(pct_rank, nan=0.5) * n_bins).clip(0, n_bins - 1).astype(np.int32)
    y_cb = y_int.astype(np.float64) / float(n_bins - 1)
    return group_ids, y_cb


def _cs_zscore(vals: np.ndarray) -> np.ndarray:
    a = np.nan_to_num(np.asarray(vals, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    if len(a) < 2:
        return np.zeros_like(a)
    sd = float(np.std(a))
    if not math.isfinite(sd) or sd <= 1e-12:
        return np.zeros_like(a)
    return (a - float(np.mean(a))) / sd


def score_latest_base20_catboost(
    *,
    as_of_date: Optional[str] = None,
    retrain: bool = False,
    max_model_age_days: int = 30,
    universe_dir: Path = DEFAULT_STOCK_UNIVERSE_DIR,
    stock_prices_db: Path = DEFAULT_STOCK_PRICES_DB,
    macro_path: Path = DEFAULT_MACRO_PATH,
    scores_path: Path = DEFAULT_SCORES_PATH,
    model_path: Path = DEFAULT_MODEL_PATH,
    scaler_path: Path = DEFAULT_SCALER_PATH,
    meta_path: Path = DEFAULT_META_PATH,
    allow_stock_db: bool = False,
    h_steps: int = 4,
    sample_step: int = 5,
    min_train_rows: int = 1500,
    iterations: int = 150,
) -> Dict[str, Any]:
    """Train (if stale/missing) and score the latest causal `CatBoostRanker(base20)` snapshot.

    Returns dict with keys: `status`, `source`, `as_of_date`, `trained_as_of_date`,
    `retrained`, `scores` (`Dict[str, float]`), `n_scored`, `scores_path`.
    Never fabricates scores when CatBoost or sufficient real OHLCV history is absent.
    """
    try:
        import catboost as cb  # noqa: PLC0415
        import joblib  # noqa: PLC0415
        from sklearn.preprocessing import StandardScaler  # noqa: PLC0415
    except ImportError as exc:
        logger.warning("[NEXTGEN RANKER] Optional dependency missing (%s); ML refresh unavailable.", exc)
        return {"status": "UNAVAILABLE", "reason": f"MISSING_DEPENDENCY:{exc}", "scores": {}, "n_scored": 0}

    frames, source_name = _load_raw_symbol_frames(
        universe_dir=universe_dir,
        stock_prices_db=stock_prices_db,
        allow_stock_db=allow_stock_db,
    )
    if len(frames) < 15:
        logger.warning("[NEXTGEN RANKER] Insufficient symbols (%d from %s).", len(frames), source_name)
        return {"status": "UNAVAILABLE", "reason": f"INSUFFICIENT_SYMBOLS:{len(frames)}", "scores": {}, "n_scored": 0}

    end_ts = pd.Timestamp(as_of_date).normalize() if as_of_date else pd.Timestamp("2099-12-31")
    train_grid, latest_df, sample_dates, target_ccy = _build_base20_panel(
        frames,
        end_ts=end_ts,
        sample_step=sample_step,
        macro_path=macro_path,
    )
    if latest_df.empty or len(sample_dates) <= h_steps + 2:
        return {"status": "UNAVAILABLE", "reason": "INSUFFICIENT_PANEL_HISTORY", "scores": {}, "n_scored": 0}

    eff_as_of_ts = pd.Timestamp(latest_df["date"].iloc[0]).normalize()
    eff_as_of_str = str(eff_as_of_ts.date())

    # Decide whether cached model can be reused (strictly trained <= eff_as_of_ts!)
    need_train = bool(retrain or not model_path.exists() or not scaler_path.exists() or not meta_path.exists())
    meta: Dict[str, Any] = {}
    if not need_train:
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            tr_dt = pd.Timestamp(meta["trained_as_of_date"]).normalize()
            age_d = int((eff_as_of_ts - tr_dt).days)
            if (
                meta.get("feature_cols") != list(BASE20_FEATURES)
                or tr_dt > eff_as_of_ts
                or age_d > int(max_model_age_days)
            ):
                need_train = True
        except Exception:
            need_train = True

    feat_cols = list(BASE20_FEATURES)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    scores_path.parent.mkdir(parents=True, exist_ok=True)

    retrained = False
    if need_train:
        h_days = int(h_steps) * int(sample_step)
        fwd_map = {sample_dates[k]: sample_dates[k + h_steps] for k in range(len(sample_dates) - h_steps)}
        df = train_grid.sort_values(["symbol", "date"]).copy()
        df["fwd_ret"] = df.groupby("symbol")["close_target"].shift(-h_steps) / df["close_target"] - 1.0
        df["fwd_end_date"] = df["date"].map(fwd_map)
        df["target"] = (df["fwd_ret"] / (df["vol_20d"] * math.sqrt(h_days))).clip(
            -5.0 * math.sqrt(h_days), 5.0 * math.sqrt(h_days)
        )
        # Strict causal purge: training forward horizon MUST finish strictly BEFORE eff_as_of_ts
        tr = df.dropna(subset=["fwd_ret", "fwd_end_date", "target"])
        tr = tr[tr["fwd_end_date"] < eff_as_of_ts]
        tr = tr[tr.groupby("date")["symbol"].transform("count") >= 15]
        tr = tr.sort_values(["date", "symbol"]).reset_index(drop=True)
        if len(tr) < int(min_train_rows):
            return {
                "status": "UNAVAILABLE",
                "reason": f"INSUFFICIENT_TRAIN_ROWS:{len(tr)}",
                "scores": {},
                "n_scored": 0,
            }
        assert pd.Timestamp(tr["fwd_end_date"].max()) < eff_as_of_ts

        scaler = StandardScaler()
        x_tr_raw = tr[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)
        x_tr = pd.DataFrame(np.nan_to_num(scaler.fit_transform(x_tr_raw), 0.0), columns=feat_cols)
        y_tr = tr["target"].to_numpy(dtype=np.float64)
        gids, y_cb = _build_quintile_labels(tr["date"].to_numpy(), y_tr, n_bins=5)
        max_dt = tr["date"].max()
        age_d = (max_dt - tr["date"]).dt.days.clip(lower=0).to_numpy(dtype=np.float64)
        sw = np.where(y_tr > 0.05, 1.50, 1.0) * np.maximum(0.50, np.exp(-np.log(2.0) * age_d / 756.0))
        row_gw = pd.Series(sw).groupby(pd.Series(tr["date"].to_numpy()), sort=True).transform("mean").to_numpy(dtype=np.float64)

        model = cb.CatBoostRanker(
            iterations=int(iterations),
            depth=4,
            learning_rate=0.05,
            loss_function="YetiRank",
            random_seed=42,
            thread_count=4,
            verbose=False,
        )
        model.fit(cb.Pool(x_tr, y_cb, group_id=gids, group_weight=row_gw), verbose=False)
        model.save_model(str(model_path))
        joblib.dump(scaler, str(scaler_path))
        meta = {
            "trained_as_of_date": eff_as_of_str,
            "max_train_fwd_end_date": str(pd.Timestamp(tr["fwd_end_date"].max()).date()),
            "n_train_rows": int(len(tr)),
            "n_train_symbols": int(tr["symbol"].nunique()),
            "source": source_name,
            "target_ccy": target_ccy,
            "feature_cols": feat_cols,
            "iterations": int(iterations),
            "h_steps": int(h_steps),
            "sample_step": int(sample_step),
        }
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        retrained = True
    else:
        model = cb.CatBoostRanker()
        model.load_model(str(model_path))
        scaler = joblib.load(str(scaler_path))

    x_te_raw = latest_df[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)
    x_te = pd.DataFrame(np.nan_to_num(scaler.transform(x_te_raw), 0.0), columns=feat_cols)
    preds = model.predict(x_te)
    z_preds = _cs_zscore(preds)
    syms = latest_df["symbol"].astype(str).tolist()
    score_map = {s: round(float(z), 6) for s, z in zip(syms, z_preds) if math.isfinite(float(z))}

    # Append/deduplicate rolling daily score ledger (never touches frozen Exp 1 OOS parquet)
    new_df = pd.DataFrame({
        "date": [eff_as_of_ts] * len(score_map),
        "symbol": list(score_map.keys()),
        "z_base20": list(score_map.values()),
    })
    if scores_path.exists():
        try:
            old_df = pd.read_parquet(scores_path)
            old_df["date"] = pd.to_datetime(old_df["date"]).dt.normalize()
            merged = (
                pd.concat([old_df[["date", "symbol", "z_base20"]], new_df], ignore_index=True)
                .drop_duplicates(subset=["date", "symbol"], keep="last")
                .sort_values(["date", "symbol"])
                .reset_index(drop=True)
            )
        except Exception:
            merged = new_df
    else:
        merged = new_df
    merged.to_parquet(scores_path, index=False)

    logger.info(
        "[NEXTGEN RANKER] source=%s ccy=%s as_of=%s retrained=%s scored=%d trained_at=%s",
        source_name, target_ccy, eff_as_of_str, retrained, len(score_map), meta.get("trained_as_of_date"),
    )
    return {
        "status": "FRESH",
        "source": source_name,
        "target_ccy": target_ccy,
        "as_of_date": eff_as_of_str,
        "trained_as_of_date": meta.get("trained_as_of_date"),
        "max_train_fwd_end_date": meta.get("max_train_fwd_end_date"),
        "retrained": retrained,
        "scores": score_map,
        "n_scored": len(score_map),
        "scores_path": str(scores_path),
    }
