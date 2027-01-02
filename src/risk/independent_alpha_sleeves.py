"""
src/risk/independent_alpha_sleeves.py — Orthogonal Secondary Alpha Sleeves (P5 PIT & US/KRX Split).

Pure Layer 6 (`risk`) module (`SHADOW_ONLY`, opt-in; NEVER modifies `BASE20_FEATURES` or default
`ENABLE_PROXY_STRATEGIES=false` / `weight=0.0` settings).

Motivation (from Next-Gen Exp 1 & 2, 2026-12-28):
  - Merging 39 macro features into `BASE20_FEATURES` cut Rank IC in half (`0.0337 -> 0.0182`).
  - Keeping orthogonal signals (SEC Form 4 insider buys, DART/SEC filing NLP sentiment,
    `sue_sur_decay`, `KRX_VALUEUP_PIT`) as *separate* cross-sectional rank sleeves preserves
    orthogonality and allows fail-closed exclusion whenever real PIT data is missing.
  - `US_CAT35_KRX_RESID35` (`19.70% / SR 1.15 / MDD -18.37%`) splits US ML ranking from KRX
    residual momentum cleanly by market instead of forcing a single pooled model.
"""

from __future__ import annotations

import math
import sqlite3
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple

import pandas as pd


def _is_krx_symbol(symbol: str) -> bool:
    s = str(symbol).strip().upper()
    return s.isdigit() or s.endswith((".KS", ".KQ"))


def _cross_sectional_rank_pct(scores: Mapping[str, float]) -> Dict[str, float]:
    clean = {
        str(k).strip().upper(): float(v)
        for k, v in scores.items()
        if v is not None and math.isfinite(float(v))
    }
    if not clean:
        return {}
    if len(clean) == 1:
        only_k = next(iter(clean))
        return {only_k: 0.5}
    ser = pd.Series(clean, dtype=float)
    ranked = ser.rank(method="average", pct=True)
    return {str(k): float(v) for k, v in ranked.items()}


def load_causal_insider_sleeve_scores(
    parquet_path: Path,
    as_of_date: str,
    *,
    lookback_days: int = 90,
) -> Tuple[Dict[str, float], str]:
    """Load strictly PIT (`date_available <= as_of_date`) net insider purchase intensity scores.

    Returns `(scores, status)`. Never falls back to OHLCV momentum when missing.
    """
    if not parquet_path.exists():
        return {}, "UNAVAILABLE_NO_INSIDER_PARQUET"
    try:
        df = pd.read_parquet(parquet_path)
    except Exception:
        return {}, "UNAVAILABLE_READ_ERROR"
    if df.empty or "symbol" not in df.columns:
        return {}, "UNAVAILABLE_EMPTY"
    dt_col = next((c for c in ("date_available", "filing_date", "rcept_dt", "transaction_date") if c in df.columns), None)
    if dt_col is None:
        return {}, "UNAVAILABLE_NO_PIT_DATE"

    as_ts = pd.Timestamp(as_of_date).normalize()
    cutoff_ts = as_ts - pd.Timedelta(days=max(1, int(lookback_days)))
    work = df.copy()
    work["_dt"] = pd.to_datetime(work[dt_col], errors="coerce").dt.normalize()
    work = work[(work["_dt"] <= as_ts) & (work["_dt"] >= cutoff_ts)]
    if work.empty:
        return {}, "UNAVAILABLE_NO_RECENT_FILINGS"

    val_col = next(
        (c for c in ("signed_value", "net_shares", "shares_delta", "sp_stock_lmp_irds_cnt", "value_usd") if c in work.columns),
        None,
    )
    code_col = next((c for c in ("trans_code", "transaction_code", "trans_type", "side", "tx_type") if c in work.columns), None)
    if val_col is not None:
        vals = pd.to_numeric(work[val_col], errors="coerce").fillna(0.0)
        if code_col is not None and val_col == "value_usd":
            codes = work[code_col].astype(str).str.strip().str.upper()
            sign = codes.map(lambda c: 1.0 if c in ("P", "BUY", "B") else (-1.0 if c in ("S", "SELL") else 0.0))
            vals = vals * sign
    elif code_col is not None:
        codes = work[code_col].astype(str).str.strip().str.upper()
        vals = codes.map(lambda c: 1.0 if c in ("P", "BUY", "B") else (-1.0 if c in ("S", "SELL") else 0.0))
    else:
        return {}, "UNAVAILABLE_NO_SIGNAL_COL"

    work["_sym"] = work["symbol"].astype(str).str.strip().str.upper()
    work["_sig"] = vals
    # Simple exponential decay weighting (45d half-life) strictly causal
    age_days = (as_ts - work["_dt"]).dt.days.clip(lower=0).astype(float)
    work["_w_sig"] = work["_sig"] * (0.5 ** (age_days / 45.0))
    agg = work.groupby("_sym")["_w_sig"].sum()
    out = {str(k): float(v) for k, v in agg.items() if math.isfinite(float(v)) and abs(float(v)) > 0.0}
    return (out, "OK") if out else ({}, "UNAVAILABLE_ZERO_NET_ACTIVITY")


def load_causal_filing_sentiment_scores(
    db_path: Path,
    as_of_date: str,
    *,
    lookback_days: int = 120,
) -> Tuple[Dict[str, float], str]:
    """Load strictly PIT (`date_available <= as_of_date`) NLP filing sentiment from isolated SQLite cache."""
    if not db_path.exists():
        return {}, "UNAVAILABLE_NO_SENTIMENT_DB"
    as_str = str(pd.Timestamp(as_of_date).date())
    cutoff_str = str((pd.Timestamp(as_of_date) - pd.Timedelta(days=max(1, int(lookback_days)))).date())
    try:
        conn = sqlite3.connect(str(db_path))
        try:
            tbl = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='filing_sentiment_cache'"
            ).fetchone()
            if tbl is None:
                return {}, "UNAVAILABLE_NO_TABLE"
            cols = {str(r[1]) for r in conn.execute("PRAGMA table_info('filing_sentiment_cache')").fetchall()}
            dt_col = next((c for c in ("date_available", "filing_date", "as_of_date") if c in cols), None)
            sc_col = next((c for c in ("composite_sentiment_score", "sentiment_score", "net_sentiment", "score") if c in cols), None)
            if dt_col is None or sc_col is None or "symbol" not in cols:
                return {}, "UNAVAILABLE_BAD_SCHEMA"
            _sentiment_queries = {
                ("composite_sentiment_score", "date_available"): (
                    "SELECT symbol, composite_sentiment_score, date_available FROM filing_sentiment_cache "
                    "WHERE substr(date_available, 1, 10) <= ? AND substr(date_available, 1, 10) >= ? AND composite_sentiment_score IS NOT NULL"
                ),
                ("composite_sentiment_score", "filing_date"): (
                    "SELECT symbol, composite_sentiment_score, filing_date FROM filing_sentiment_cache "
                    "WHERE substr(filing_date, 1, 10) <= ? AND substr(filing_date, 1, 10) >= ? AND composite_sentiment_score IS NOT NULL"
                ),
                ("composite_sentiment_score", "as_of_date"): (
                    "SELECT symbol, composite_sentiment_score, as_of_date FROM filing_sentiment_cache "
                    "WHERE substr(as_of_date, 1, 10) <= ? AND substr(as_of_date, 1, 10) >= ? AND composite_sentiment_score IS NOT NULL"
                ),
                ("sentiment_score", "date_available"): (
                    "SELECT symbol, sentiment_score, date_available FROM filing_sentiment_cache "
                    "WHERE substr(date_available, 1, 10) <= ? AND substr(date_available, 1, 10) >= ? AND sentiment_score IS NOT NULL"
                ),
                ("sentiment_score", "filing_date"): (
                    "SELECT symbol, sentiment_score, filing_date FROM filing_sentiment_cache "
                    "WHERE substr(filing_date, 1, 10) <= ? AND substr(filing_date, 1, 10) >= ? AND sentiment_score IS NOT NULL"
                ),
                ("sentiment_score", "as_of_date"): (
                    "SELECT symbol, sentiment_score, as_of_date FROM filing_sentiment_cache "
                    "WHERE substr(as_of_date, 1, 10) <= ? AND substr(as_of_date, 1, 10) >= ? AND sentiment_score IS NOT NULL"
                ),
                ("net_sentiment", "date_available"): (
                    "SELECT symbol, net_sentiment, date_available FROM filing_sentiment_cache "
                    "WHERE substr(date_available, 1, 10) <= ? AND substr(date_available, 1, 10) >= ? AND net_sentiment IS NOT NULL"
                ),
                ("net_sentiment", "filing_date"): (
                    "SELECT symbol, net_sentiment, filing_date FROM filing_sentiment_cache "
                    "WHERE substr(filing_date, 1, 10) <= ? AND substr(filing_date, 1, 10) >= ? AND net_sentiment IS NOT NULL"
                ),
                ("net_sentiment", "as_of_date"): (
                    "SELECT symbol, net_sentiment, as_of_date FROM filing_sentiment_cache "
                    "WHERE substr(as_of_date, 1, 10) <= ? AND substr(as_of_date, 1, 10) >= ? AND net_sentiment IS NOT NULL"
                ),
                ("score", "date_available"): (
                    "SELECT symbol, score, date_available FROM filing_sentiment_cache "
                    "WHERE substr(date_available, 1, 10) <= ? AND substr(date_available, 1, 10) >= ? AND score IS NOT NULL"
                ),
                ("score", "filing_date"): (
                    "SELECT symbol, score, filing_date FROM filing_sentiment_cache "
                    "WHERE substr(filing_date, 1, 10) <= ? AND substr(filing_date, 1, 10) >= ? AND score IS NOT NULL"
                ),
                ("score", "as_of_date"): (
                    "SELECT symbol, score, as_of_date FROM filing_sentiment_cache "
                    "WHERE substr(as_of_date, 1, 10) <= ? AND substr(as_of_date, 1, 10) >= ? AND score IS NOT NULL"
                ),
            }
            query_sql = _sentiment_queries.get((sc_col, dt_col))
            if query_sql is None:
                return {}, "UNAVAILABLE_BAD_SCHEMA"
            rows = conn.execute(query_sql, (as_str, cutoff_str)).fetchall()
        finally:
            conn.close()
    except Exception:
        return {}, "UNAVAILABLE_READ_ERROR"

    if not rows:
        return {}, "UNAVAILABLE_NO_RECENT_FILINGS"

    as_ts = pd.Timestamp(as_str)
    num_sum: Dict[str, float] = {}
    den_sum: Dict[str, float] = {}
    for sym, sc, dt in rows:
        try:
            fsc = float(sc)
            if not math.isfinite(fsc):
                continue
            age = max(0, (as_ts - pd.Timestamp(str(dt)[:10])).days)
            w = 0.5 ** (age / 45.0)
            s_u = str(sym).strip().upper()
            num_sum[s_u] = num_sum.get(s_u, 0.0) + w * fsc
            den_sum[s_u] = den_sum.get(s_u, 0.0) + w
        except Exception:
            continue
    out = {s: num_sum[s] / den_sum[s] for s in num_sum if den_sum.get(s, 0.0) > 0.0}
    return (out, "OK") if out else ({}, "UNAVAILABLE_EMPTY_SCORES")


def blend_independent_secondary_sleeves(
    primary_scores: Mapping[str, float],
    secondary_sleeves: Mapping[str, Mapping[str, float]],
    secondary_weights: Optional[Mapping[str, float]] = None,
    *,
    max_total_secondary_weight: float = 0.25,
) -> Dict[str, object]:
    """Blend orthogonal secondary rank sleeves with primary alpha without polluting `BASE20_FEATURES`.

    Missing symbols inside a secondary sleeve receive neutral `0.50` *only* when that sleeve itself
    is live, or are dropped completely (`0.0` weight) if the whole sleeve is empty (fail-closed).
    """
    prim_rank = _cross_sectional_rank_pct(primary_scores)
    if not prim_rank:
        return {"scores": {}, "active_sleeves": [], "effective_secondary_weight": 0.0, "status": "EMPTY_PRIMARY"}

    raw_w = secondary_weights or {k: 1.0 / max(1, len(secondary_sleeves)) for k in secondary_sleeves}
    active_ranks: Dict[str, Dict[str, float]] = {}
    active_w: Dict[str, float] = {}
    for name, s_map in secondary_sleeves.items():
        w = max(0.0, float(raw_w.get(name, 0.0)))
        if w <= 0.0 or not s_map:
            continue
        r = _cross_sectional_rank_pct(s_map)
        if len(r) >= 2:
            active_ranks[name] = r
            active_w[name] = w

    if not active_ranks:
        return {
            "scores": dict(prim_rank),
            "active_sleeves": [],
            "effective_secondary_weight": 0.0,
            "status": "PRIMARY_ONLY_NO_LIVE_SECONDARY",
        }

    cap = min(0.50, max(0.0, float(max_total_secondary_weight)))
    tot_req_w = sum(active_w.values())
    eff_sec_w = min(tot_req_w, cap)
    scale = eff_sec_w / max(1e-12, tot_req_w)
    norm_w = {k: v * scale for k, v in active_w.items()}
    prim_w = 1.0 - eff_sec_w

    blended: Dict[str, float] = {}
    for sym, p_val in prim_rank.items():
        sec_part = 0.0
        for name, w_eff in norm_w.items():
            # Neutral 0.50 only for symbols absent from a live orthogonal sleeve
            sec_part += w_eff * active_ranks[name].get(sym, 0.50)
        blended[sym] = prim_w * p_val + sec_part

    return {
        "scores": blended,
        "active_sleeves": sorted(active_ranks.keys()),
        "sleeve_weights": {k: round(v, 4) for k, v in sorted(norm_w.items())},
        "effective_secondary_weight": round(eff_sec_w, 4),
        "status": "BLENDED",
    }


def blend_us_krx_split_satellite_scores(
    engine_scores: Mapping[str, float],
    *,
    us_ml_scores: Optional[Mapping[str, float]] = None,
    krx_resid_mom_scores: Optional[Mapping[str, float]] = None,
    krx_valueup_scores: Optional[Mapping[str, float]] = None,
    us_ml_weight: float = 0.35,
    krx_resid_weight: float = 0.35,
    krx_valueup_weight: float = 0.0,
) -> Dict[str, float]:
    """Combine `US_CAT35` + `KRX_RESID35` (and optional `KRX_VALUEUP_PIT`) cleanly per market.

    Honors Next-Gen Exp 2 (`US_CAT35_KRX_RESID35`: `19.70% / SR 1.15 / MDD -18.37%`) by never
    applying US ML rankings directly to KRX stocks or pooling mismatched regimes.
    """
    eng_rank = _cross_sectional_rank_pct(engine_scores)
    if not eng_rank:
        return {}
    us_syms = {s for s in eng_rank if not _is_krx_symbol(s)}
    kr_syms = {s for s in eng_rank if _is_krx_symbol(s)}

    us_ml_r = _cross_sectional_rank_pct({k: v for k, v in (us_ml_scores or {}).items() if not _is_krx_symbol(k)})
    kr_res_r = _cross_sectional_rank_pct({k: v for k, v in (krx_resid_mom_scores or {}).items() if _is_krx_symbol(k)})
    kr_val_r = _cross_sectional_rank_pct({k: v for k, v in (krx_valueup_scores or {}).items() if _is_krx_symbol(k)})

    out: Dict[str, float] = {}
    wm = min(1.0, max(0.0, float(us_ml_weight)))
    wr = min(1.0, max(0.0, float(krx_resid_weight)))
    wv = min(1.0 - wr, max(0.0, float(krx_valueup_weight))) if (wr + float(krx_valueup_weight)) > 1.0 else max(0.0, float(krx_valueup_weight))

    for sym in us_syms:
        if us_ml_r and sym in us_ml_r:
            out[sym] = (1.0 - wm) * eng_rank[sym] + wm * us_ml_r[sym]
        else:
            out[sym] = eng_rank[sym]

    for sym in kr_syms:
        w_base = 1.0
        val = 0.0
        if kr_res_r and sym in kr_res_r:
            val += wr * kr_res_r[sym]
            w_base -= wr
        if kr_val_r and sym in kr_val_r and wv > 0.0:
            val += wv * kr_val_r[sym]
            w_base -= wv
        out[sym] = w_base * eng_rank[sym] + val
    return out


def load_causal_krx_flow_sleeve_scores(
    parquet_path: Path,
    as_of_date: str,
    *,
    lookback_days: int = 20,
    half_life_days: float = 10.0,
) -> Tuple[Dict[str, float], str]:
    """Load strictly PIT (`date_available <= as_of_date`) KRX institutional+foreign net buy scores.

    Computes exponentially decayed cumulative net buying (`inst_net_krw + foreign_net_krw`)
    normalized by symbol-level median absolute flow scale (no lookahead, no OHLCV fallback).
    """
    if not parquet_path.exists():
        return {}, "UNAVAILABLE_NO_KRX_FLOW_PARQUET"
    try:
        df = pd.read_parquet(parquet_path)
    except Exception:
        return {}, "UNAVAILABLE_READ_ERROR"
    if df.empty or "symbol" not in df.columns or "date_available" not in df.columns:
        return {}, "UNAVAILABLE_BAD_SCHEMA"
    if "inst_net_krw" not in df.columns and "foreign_net_krw" not in df.columns:
        return {}, "UNAVAILABLE_NO_FLOW_COLS"

    as_ts = pd.Timestamp(as_of_date).normalize()
    cutoff_ts = as_ts - pd.Timedelta(days=max(1, int(lookback_days)))
    work = df.copy()
    work["_dt"] = pd.to_datetime(work["date_available"], errors="coerce").dt.normalize()
    work = work[(work["_dt"] <= as_ts) & (work["_dt"] >= cutoff_ts)]
    if work.empty:
        return {}, "UNAVAILABLE_NO_RECENT_FLOWS"

    inst = pd.to_numeric(work["inst_net_krw"], errors="coerce").fillna(0.0) if "inst_net_krw" in work.columns else 0.0
    frgn = pd.to_numeric(work["foreign_net_krw"], errors="coerce").fillna(0.0) if "foreign_net_krw" in work.columns else 0.0
    work["_net"] = inst + frgn
    work["_sym"] = work["symbol"].astype(str).str.strip().str.upper()
    age = (as_ts - work["_dt"]).dt.days.clip(lower=0).astype(float)
    hl = max(1.0, float(half_life_days))
    work["_w"] = 0.5 ** (age / hl)
    work["_wnet"] = work["_net"] * work["_w"]

    out: Dict[str, float] = {}
    for sym, grp in work.groupby("_sym"):
        scale = float(grp["_net"].abs().mean())
        if scale <= 0.0 or not math.isfinite(scale):
            continue
        score = float(grp["_wnet"].sum() / (scale * float(grp["_w"].sum())))
        if math.isfinite(score):
            out[str(sym)] = round(score, 6)
    return (out, "OK") if out else ({}, "UNAVAILABLE_ZERO_FLOWS")


QUALITY_FACTOR_COLUMNS: Tuple[str, ...] = ("gp_over_assets", "roic", "fcf_yield", "gross_margin")


def compute_pit_quality_profitability_scores(
    fundamentals_df: pd.DataFrame,
    as_of_date: str,
    *,
    factor_cols: Tuple[str, ...] = QUALITY_FACTOR_COLUMNS,
    min_valid_factors: int = 2,
) -> Tuple[Dict[str, float], str]:
    """Strictly PIT (`date_available <= as_of_date`), NULL-safe Quality/Profitability cross-sectional rank.

    Never coerces missing fundamentals to `0.0`: each stock requires `>= min_valid_factors`
    finite values across `factor_cols`. Averages per-factor percentile ranks strictly inside
    the active PIT snapshot.
    """
    if fundamentals_df is None or fundamentals_df.empty:
        return {}, "UNAVAILABLE_EMPTY_FUNDAMENTALS"
    if "symbol" not in fundamentals_df.columns or "date_available" not in fundamentals_df.columns:
        return {}, "UNAVAILABLE_BAD_SCHEMA"
    present_cols = [c for c in factor_cols if c in fundamentals_df.columns]
    if not present_cols:
        return {}, "UNAVAILABLE_NO_QUALITY_COLS"

    as_ts = pd.Timestamp(as_of_date).normalize()
    work = fundamentals_df.copy()
    work["_dt"] = pd.to_datetime(work["date_available"], errors="coerce").dt.normalize()
    work = work[work["_dt"] <= as_ts].sort_values("_dt")
    if work.empty:
        return {}, "UNAVAILABLE_NO_PIT_ROWS"

    latest = work.drop_duplicates(subset=["symbol"], keep="last").set_index("symbol")
    rank_cols: Dict[str, pd.Series] = {}
    for col in present_cols:
        vals = pd.to_numeric(latest[col], errors="coerce")
        if int(vals.notna().sum()) >= 2:
            rank_cols[col] = vals.rank(method="average", pct=True)
    if not rank_cols:
        return {}, "UNAVAILABLE_INSUFFICIENT_COVERAGE"

    rdf = pd.DataFrame(rank_cols, index=latest.index)
    valid_cnt = rdf.notna().sum(axis=1)
    avg_score = rdf.mean(axis=1, skipna=True)
    out: Dict[str, float] = {}
    for sym, cnt, sc in zip(rdf.index, valid_cnt, avg_score):
        if int(cnt) >= int(min_valid_factors) and pd.notna(sc) and math.isfinite(float(sc)):
            out[str(sym).strip().upper()] = round(float(sc), 6)
    return (out, "OK") if out else ({}, "UNAVAILABLE_BELOW_MIN_FACTORS")


def build_regional_independent_rankings(
    scores_by_market: Mapping[str, Mapping[str, float]],
    *,
    excluded_markets: Tuple[str, ...] = (),
) -> Dict[str, Dict[str, float]]:
    """Normalize rankings independently inside each market (`US`, `KRX`, `EU`, `TW`, `JP`).

    Prevents negative-IC regional regimes (e.g., `JP` in item2 audit) from contaminating
    `US` or `KRX` cross-sectional rankings when pooling globally.
    """
    excl = {str(m).strip().upper() for m in excluded_markets}
    out: Dict[str, Dict[str, float]] = {}
    for mkt, raw_scores in scores_by_market.items():
        mkt_u = str(mkt).strip().upper()
        if mkt_u in excl:
            continue
        ranked = _cross_sectional_rank_pct(raw_scores)
        if ranked:
            out[mkt_u] = ranked
    return out
