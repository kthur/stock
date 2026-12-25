"""
quilt_analytics.py — Novel Investor Periodic Table (Quilt) & Rotation Analytics.

Layer 5 (`analysis`) module. Computes:
- Calendar-year total returns matrix and ranked periodic table rows
- Cross-year rank persistence (Spearman autocorrelation, Winner/Loser next-year avg rank)
- Cross-sectional dispersion (Best - Worst, Median, Std Dev)
- Annually rebalanced Novel Investor fixed Asset Allocation benchmark (`AA_PORTFOLIO`)
- Multi-window & strategy vs baseline comparison summaries (USD and KRW)
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.data_layer.multi_asset_registry import NOVEL_AA_BENCHMARK_WEIGHTS


def compute_annual_returns_matrix(
    price_matrix: pd.DataFrame,
    *,
    min_obs_days_per_year: int = 120,
    include_partial_latest_year: bool = True,
) -> Tuple[pd.DataFrame, Dict[int, bool]]:
    """
    Converts a daily Close (total-return) price matrix into a calendar-year % return matrix.
    Uses strict chronological compounding within each year anchored to the prior year-end Close.

    Returns:
        (annual_returns_pct_df, is_partial_year_map)
        Index = calendar year (int), Columns = asset keys, Values = % return (e.g. 12.34).
    """
    if price_matrix is None or price_matrix.empty:
        return pd.DataFrame(), {}

    df = price_matrix.copy()
    df.index = pd.to_datetime(df.index)
    df = df.sort_index()
    # Daily simple returns per asset preserving leading NaNs before asset inception
    rets = df.pct_change(fill_method=None).replace([np.inf, -np.inf], np.nan)
    years = sorted(set(df.index.year.tolist()))
    latest_year = years[-1] if years else None

    rows: Dict[int, Dict[str, float]] = {}
    partial_map: Dict[int, bool] = {}

    for yr in years:
        sub_r = rets.loc[rets.index.year == yr]
        sub_p = df.loc[df.index.year == yr]
        if sub_p.empty:
            continue
        is_partial = bool(yr == latest_year and len(sub_p) < 240)
        if is_partial and not include_partial_latest_year:
            continue
        if not is_partial and len(sub_p) < min_obs_days_per_year:
            continue
        yr_vals: Dict[str, float] = {}
        for col in df.columns:
            s_col = sub_r[col].dropna()
            if len(s_col) < (20 if is_partial else min(min_obs_days_per_year, 100)):
                yr_vals[col] = np.nan
                continue
            comp = float(np.prod(1.0 + s_col.to_numpy(dtype=np.float64)) - 1.0)
            yr_vals[col] = round(comp * 100.0, 2) if math.isfinite(comp) else np.nan
        if any(np.isfinite(v) for v in yr_vals.values()):
            rows[int(yr)] = yr_vals
            partial_map[int(yr)] = is_partial

    if not rows:
        return pd.DataFrame(), {}
    out = pd.DataFrame.from_dict(rows, orient="index")
    out.index.name = "year"
    return out, partial_map


def compute_annually_rebalanced_benchmark(
    price_matrix: pd.DataFrame,
    weights: Optional[Dict[str, float]] = None,
    *,
    name: str = "AA_PORTFOLIO",
    rebalance_cost_bps: float = 0.0,
) -> pd.Series:
    """
    Computes a strictly causal annually rebalanced composite total-return index
    (default: Novel Investor AA_PORTFOLIO = LC 15 / EAFE 15 / SC 10 / EM 10 / REIT 10 / AGG 40).
    Re-normalizes cleanly over started assets when pre-inception legs are absent.
    """
    w_map = dict(weights or NOVEL_AA_BENCHMARK_WEIGHTS)
    cols = [k for k in w_map if k in price_matrix.columns]
    if not cols or price_matrix.empty:
        return pd.Series(dtype=np.float64, name=name)

    df = price_matrix[cols].sort_index().copy()
    rets = df.pct_change(fill_method=None).replace([np.inf, -np.inf], np.nan)
    idx = df.index
    n = len(idx)
    if n == 0:
        return pd.Series(dtype=np.float64, name=name)

    eq = np.ones(n, dtype=np.float64)
    cur_w: Dict[str, float] = {}
    prev_year: Optional[int] = None
    cost_rate = max(0.0, float(rebalance_cost_bps)) / 10_000.0

    for i in range(n):
        yr = int(idx[i].year)
        if i == 0 or yr != prev_year:
            # Determine started assets strictly up to i-1 (for i>0) or finite at i=0
            avail = [
                c for c in cols
                if (i == 0 and np.isfinite(df[c].iloc[0])) or (i > 0 and np.isfinite(df[c].iloc[i - 1]))
            ]
            if avail:
                raw_sum = sum(w_map[c] for c in avail)
                tgt_w = {c: w_map[c] / raw_sum for c in avail} if raw_sum > 0 else {}
            else:
                tgt_w = {}
            if i > 0 and cur_w and tgt_w and cost_rate > 0.0:
                to = 0.5 * sum(abs(tgt_w.get(c, 0.0) - cur_w.get(c, 0.0)) for c in cols)
                eq[i] = eq[i - 1] * max(0.0, 1.0 - to * cost_rate)
            elif i > 0:
                eq[i] = eq[i - 1]
            cur_w = dict(tgt_w)
            prev_year = yr
        else:
            eq[i] = eq[i - 1]

        if i > 0 and cur_w:
            port_r = 0.0
            grown: Dict[str, float] = {}
            for c, w_c in cur_w.items():
                r_c = rets[c].iloc[i]
                rc_val = float(r_c) if np.isfinite(r_c) else 0.0
                port_r += w_c * rc_val
                grown[c] = w_c * (1.0 + rc_val)
            eq[i] = eq[i] * (1.0 + port_r)
            tot_g = sum(grown.values())
            if tot_g > 1e-12:
                cur_w = {c: v / tot_g for c, v in grown.items()}

    return pd.Series(eq * 100.0, index=idx, name=name)


def build_periodic_table(
    annual_returns_pct: pd.DataFrame,
    *,
    is_partial_year: Optional[Dict[int, bool]] = None,
    labels: Optional[Dict[str, str]] = None,
    benchmark_cols: Tuple[str, ...] = ("AA_PORTFOLIO", "SP500"),
) -> Dict[str, Any]:
    """
    Transforms an annual returns matrix (years x assets) into a Novel Investor
    ranked periodic table structure + summary statistics + rank persistence analytics.
    """
    if annual_returns_pct is None or annual_returns_pct.empty:
        return {
            "years": [],
            "columns_by_year": {},
            "summary_by_asset": {},
            "persistence": {},
            "dispersion_by_year": {},
        }

    lbls = labels or {}
    bm_set = set(benchmark_cols)
    years = [int(y) for y in annual_returns_pct.index.tolist()]
    columns_by_year: Dict[str, List[Dict[str, Any]]] = {}
    ranks_by_year: Dict[int, Dict[str, int]] = {}
    dispersion_by_year: Dict[str, Dict[str, float]] = {}

    for yr in years:
        row = annual_returns_pct.loc[yr]
        entries: List[Tuple[str, float]] = []
        for col, val in row.items():
            if val is not None and np.isfinite(val):
                entries.append((str(col), float(val)))
        # Sort descending by return, deterministic tie-breaker by key name
        entries.sort(key=lambda kv: (-kv[1], kv[0]))

        ranked_list: List[Dict[str, Any]] = []
        non_bm_vals = [v for k, v in entries if k not in bm_set]
        yr_rank_map: Dict[str, int] = {}
        for rank_idx, (col, val) in enumerate(entries, start=1):
            ranked_list.append({
                "rank": rank_idx,
                "key": col,
                "label": lbls.get(col, col),
                "return_pct": round(val, 2),
                "is_benchmark": col in bm_set,
            })
            if col not in bm_set:
                yr_rank_map[col] = rank_idx
        columns_by_year[str(yr)] = ranked_list
        ranks_by_year[yr] = yr_rank_map

        if non_bm_vals:
            dispersion_by_year[str(yr)] = {
                "best_pct": round(max(non_bm_vals), 2),
                "worst_pct": round(min(non_bm_vals), 2),
                "spread_pct": round(max(non_bm_vals) - min(non_bm_vals), 2),
                "median_pct": round(float(np.median(non_bm_vals)), 2),
                "std_pct": round(float(np.std(non_bm_vals, ddof=1)) if len(non_bm_vals) > 1 else 0.0, 2),
                "n_assets": len(non_bm_vals),
            }

    # Per-asset multi-year summary (Ann., Best, Worst, Median, Std, Positive %)
    full_years = [yr for yr in years if not (is_partial_year or {}).get(yr, False)]
    summary_by_asset: Dict[str, Dict[str, Any]] = {}
    for col in annual_returns_pct.columns:
        s_full = annual_returns_pct.loc[full_years, col].dropna().to_numpy(dtype=np.float64) if full_years else np.empty(0)
        if len(s_full) == 0:
            s_full = annual_returns_pct[col].dropna().to_numpy(dtype=np.float64)
        if len(s_full) == 0:
            continue
        factors = 1.0 + s_full / 100.0
        pos_factors = np.clip(factors, 1e-6, None)
        ann_cagr = (float(np.prod(pos_factors)) ** (1.0 / len(pos_factors)) - 1.0) * 100.0
        summary_by_asset[str(col)] = {
            "label": lbls.get(str(col), str(col)),
            "n_years": int(len(s_full)),
            "ann_return_pct": round(ann_cagr, 2),
            "best_pct": round(float(np.max(s_full)), 2),
            "worst_pct": round(float(np.min(s_full)), 2),
            "median_pct": round(float(np.median(s_full)), 2),
            "std_pct": round(float(np.std(s_full, ddof=1)) if len(s_full) > 1 else 0.0, 2),
            "positive_pct": round(float(np.mean(s_full > 0.0) * 100.0), 1),
            "is_benchmark": str(col) in bm_set,
        }

    # Cross-year rank persistence (Spearman autocorrelation between consecutive full years)
    spearman_vals: List[float] = []
    winner_next_ranks: List[float] = []
    loser_next_ranks: List[float] = []
    for i in range(len(full_years) - 1):
        y0, y1 = full_years[i], full_years[i + 1]
        r0 = ranks_by_year.get(y0, {})
        r1 = ranks_by_year.get(y1, {})
        common = sorted(set(r0.keys()) & set(r1.keys()))
        if len(common) >= 4:
            a = np.array([r0[k] for k in common], dtype=np.float64)
            b = np.array([r1[k] for k in common], dtype=np.float64)
            if np.std(a) > 1e-8 and np.std(b) > 1e-8:
                corr = float(np.corrcoef(a, b)[0, 1])
                if math.isfinite(corr):
                    spearman_vals.append(corr)
            top_k = min(common, key=lambda k: r0[k])
            bot_k = max(common, key=lambda k: r0[k])
            # Re-rank within common set for comparability
            sorted_y1 = sorted(common, key=lambda k: r1[k])
            winner_next_ranks.append(float(sorted_y1.index(top_k) + 1))
            loser_next_ranks.append(float(sorted_y1.index(bot_k) + 1))

    persistence = {
        "n_transitions": len(spearman_vals),
        "avg_rank_autocorr": round(float(np.mean(spearman_vals)), 3) if spearman_vals else None,
        "winner_next_avg_rank": round(float(np.mean(winner_next_ranks)), 2) if winner_next_ranks else None,
        "loser_next_avg_rank": round(float(np.mean(loser_next_ranks)), 2) if loser_next_ranks else None,
        "interpretation": (
            "PERSISTENT" if (spearman_vals and np.mean(spearman_vals) > 0.12)
            else ("MEAN_REVERTING" if (spearman_vals and np.mean(spearman_vals) < -0.12) else "ROTATIONAL_CHURN")
        ),
    }

    return {
        "years": years,
        "is_partial_year": {str(k): bool(v) for k, v in (is_partial_year or {}).items()},
        "columns_by_year": columns_by_year,
        "summary_by_asset": summary_by_asset,
        "persistence": persistence,
        "dispersion_by_year": dispersion_by_year,
    }


def compute_equity_series_metrics(eq: pd.Series, risk_free_rate: float = 0.02) -> Dict[str, Any]:
    """Computes standard honest unscaled CAGR/Vol/Sharpe/Sortino/Calmar/MDD from an equity series."""
    if eq is None or len(eq) < 30:
        return {}
    s = pd.to_numeric(eq, errors="coerce").dropna()
    if len(s) < 30 or float(s.iloc[0]) <= 0:
        return {}
    rets = s.pct_change().dropna().to_numpy(dtype=np.float64)
    rets = rets[np.isfinite(rets)]
    if len(rets) < 20:
        return {}
    years = max(1e-6, (s.index[-1] - s.index[0]).days / 365.25)
    cagr = (float(s.iloc[-1]) / float(s.iloc[0])) ** (1.0 / years) - 1.0
    vol = float(np.std(rets, ddof=1) * math.sqrt(252.0))
    rf_d = risk_free_rate / 252.0
    excess = rets - rf_d
    sharpe = (float(np.mean(excess)) * 252.0 / vol) if vol > 1e-8 else 0.0
    downside = rets[rets < rf_d] - rf_d
    down_std = float(np.sqrt(np.mean(downside ** 2)) * math.sqrt(252.0)) if len(downside) > 0 else 0.0
    sortino = (float(np.mean(excess)) * 252.0 / down_std) if down_std > 1e-8 else 0.0
    peak = s.cummax()
    dd = s / peak - 1.0
    mdd = float(dd.min())
    calmar = (cagr / abs(mdd)) if abs(mdd) > 1e-8 else 0.0
    return {
        "start_date": str(s.index[0].date()),
        "end_date": str(s.index[-1].date()),
        "obs_days": int(len(s)),
        "cagr_pct": round(cagr * 100.0, 2),
        "ann_vol_pct": round(vol * 100.0, 2),
        "sharpe": round(sharpe, 2),
        "sortino": round(sortino, 2),
        "calmar": round(calmar, 2),
        "mdd_pct": round(mdd * 100.0, 2),
        "total_return_pct": round((float(s.iloc[-1]) / float(s.iloc[0]) - 1.0) * 100.0, 2),
        "return_multiplier": 1.0,
    }
