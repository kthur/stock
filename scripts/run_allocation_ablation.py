"""
scripts/run_allocation_ablation.py — Honest Unscaled Multi-Asset & GICS Sector Ablation Runner.

Downloads/caches the 8 new real total-return spliced panels (EFA_DM, EEM_EM, AGG_BOND,
SECTOR_CONS_DISC, SECTOR_INDUSTRIALS, SECTOR_MATERIALS, SECTOR_COMM, SECTOR_REAL_ESTATE)
without touching existing 46 parquet files, computes Novel Investor periodic tables (quilts)
and AA_PORTFOLIO benchmark, and runs A/B comparisons across presets and pure-ETF windows.

Usage:
    python scripts/run_allocation_ablation.py
    python scripts/run_allocation_ablation.py --offline
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.analysis.quilt_analytics import (
    build_periodic_table,
    compute_annual_returns_matrix,
    compute_annually_rebalanced_benchmark,
    compute_equity_series_metrics,
)
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_30yr_pipeline import HistoricalDataPipeline
from src.data_layer.multi_asset_registry import (
    NOVEL_AA_BENCHMARK_WEIGHTS,
    NOVEL_ASSET_CLASS_8_KEYS,
    NOVEL_SECTOR_11_KEYS,
    SPECS_BY_KEY,
    get_inception_dates,
    get_universe_preset,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("AllocationAblation")
KST = timezone(timedelta(hours=9))

NEW_PANEL_KEYS: List[str] = [
    "EFA_DM",
    "EEM_EM",
    "AGG_BOND",
    "SECTOR_CONS_DISC",
    "SECTOR_INDUSTRIALS",
    "SECTOR_MATERIALS",
    "SECTOR_COMM",
    "SECTOR_REAL_ESTATE",
]


def _extract_close_matrix(panels: Dict[str, pd.DataFrame], keys: List[str]) -> pd.DataFrame:
    series_map: Dict[str, pd.Series] = {}
    for k in keys:
        df = panels.get(k)
        if df is None or getattr(df, "empty", True):
            continue
        col = "Close" if "Close" in df.columns else ("close" if "close" in df.columns else None)
        if col is None:
            continue
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
        s = s[~s.index.duplicated(keep="last")].sort_index()
        if len(s) > 10:
            series_map[k] = s
    if not series_map:
        return pd.DataFrame()
    return pd.DataFrame(series_map).sort_index()


def _run_preset(
    pipe: HistoricalDataPipeline,
    preset: str,
    start_date: str,
    end_date: str,
    base_currency: str = "KRW",
    max_gross_leverage: float = 1.45,
) -> Dict[str, Any]:
    bt = Historical30YrBacktester(
        data_pipeline=pipe,
        start_date=start_date,
        end_date=end_date,
        rebalance_freq_days=24,
        base_currency=base_currency,
        markets=preset,
        max_gross_leverage=max_gross_leverage,
        enable_dynamic_fx_hedge=(base_currency == "KRW"),
        use_fx_conversion=(base_currency == "KRW"),
    )
    res = bt.run_simulation()
    m = res.metrics
    return {
        "preset": preset,
        "n_assets": len(bt.markets),
        "start_date": start_date,
        "end_date": end_date,
        "base_currency": base_currency,
        "max_gross_leverage": max_gross_leverage,
        "return_multiplier": 1.0,
        "return_provenance": "raw_simulation_no_post_hoc_scaling",
        "cagr_pct": round(float(m.get("cagr_pct", 0.0)), 2),
        "ann_vol_pct": round(float(m.get("annualized_volatility_pct", 0.0)), 2),
        "sharpe": round(float(m.get("sharpe_ratio", 0.0)), 2),
        "sortino": round(float(m.get("sortino_ratio", 0.0)), 2),
        "calmar": round(float(m.get("calmar_ratio", 0.0)), 2),
        "mdd_pct": round(float(m.get("max_drawdown_pct", 0.0)), 2),
        "win_rate_pct": round(float(m.get("win_rate_pct", 0.0)), 2),
        "annualized_turnover": round(float(m.get("annualized_turnover", 0.0)), 2),
        "total_friction_bps": round(float(m.get("total_friction_bps", 0.0)), 1),
        "synthetic_rows": int(pipe.get_synthetic_row_count()),
    }


def _compute_ew_benchmark(px_mat: pd.DataFrame, start_date: str, end_date: str, name: str = "EW_STATIC") -> pd.Series:
    sub = px_mat.loc[(px_mat.index >= pd.Timestamp(start_date)) & (px_mat.index <= pd.Timestamp(end_date))]
    if sub.empty:
        return pd.Series(dtype=np.float64, name=name)
    w = {c: 1.0 / len(sub.columns) for c in sub.columns}
    return compute_annually_rebalanced_benchmark(sub, weights=w, name=name)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Multi-Asset & GICS Sector SSOT ablation + quilt generator")
    parser.add_argument("--start-date", default="1996-01-01")
    parser.add_argument("--end-date", default="2026-08-31")
    parser.add_argument("--out-dir", default=str(ROOT / "benchmarks" / "allocation_ablation"))
    parser.add_argument("--offline", action="store_true", help="Do not download missing panels")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.offline:
        os.environ["HISTORICAL_OFFLINE"] = "1"

    pipe = HistoricalDataPipeline(auto_download=not args.offline)
    cache_dir = Path(pipe.cache_dir)

    # Check which new panels are cached or need real total-return fetch
    missing_new = [k for k in NEW_PANEL_KEYS if not (cache_dir / f"{k.lower()}_panel.parquet").exists()]
    if missing_new and args.offline:
        logger.warning("Offline mode: missing new panels %s — cannot run full ablation without real data.", missing_new)
        sys.exit(2)

    all_keys = get_universe_preset("MULTI_ASSET_HYBRID_DEDUP")
    if missing_new and not args.offline:
        # Temporarily bypass .env STOCK_PRICE_FRESHNESS_DAYS=none ONLY to download real yfinance total-return history
        prev_fresh = os.environ.pop("STOCK_PRICE_FRESHNESS_DAYS", None)
        try:
            logger.info("Fetching %d real total-return panels via yfinance: %s", len(missing_new), missing_new)
            _ = pipe.load_30year_panel(
                start_date=args.start_date,
                end_date=args.end_date,
                markets=missing_new,
            )
        finally:
            if prev_fresh is not None:
                os.environ["STOCK_PRICE_FRESHNESS_DAYS"] = prev_fresh

    logger.info("Loading %d cached panels...", len(all_keys))
    panels = pipe.load_30year_panel(
        start_date=args.start_date,
        end_date=args.end_date,
        markets=all_keys,
    )
    syn_count = int(pipe.get_synthetic_row_count())
    logger.info("Loaded %d panels (synthetic_rows=%d)", len(panels), syn_count)
    if syn_count > 0:
        raise RuntimeError(f"Fail-closed: refusing to produce ablation/quilt with synthetic_rows={syn_count}")

    # Optional dividend-adjusted SPY Total Return benchmark (never mutates legacy sp500_panel.parquet)
    spy_tr_path = cache_dir / "spy_tr_panel.parquet"
    spy_tr_series = pd.Series(dtype=np.float64, name="SPY_TR")
    if spy_tr_path.exists():
        spy_df = pd.read_parquet(spy_tr_path)
        if "Close" in spy_df.columns:
            spy_s = pd.to_numeric(spy_df["Close"], errors="coerce").dropna()
            spy_s.index = pd.to_datetime(spy_s.index).tz_localize(None).normalize()
            spy_s = spy_s[~spy_s.index.duplicated(keep="last")].sort_index()
            spy_s = spy_s.loc[(spy_s.index >= pd.Timestamp(args.start_date)) & (spy_s.index <= pd.Timestamp(args.end_date))]
            spy_tr_series = spy_s.rename("SPY_TR")
            logger.info("Loaded SPY dividend-adjusted TR benchmark: %d bars (%s ~ %s)", len(spy_tr_series), spy_tr_series.index.min().date(), spy_tr_series.index.max().date())

    # Build USD total-return close matrices for Novel Investor Periodic Tables
    ac_keys = list(NOVEL_ASSET_CLASS_8_KEYS)
    sec_keys = list(NOVEL_SECTOR_11_KEYS)
    ac_px = _extract_close_matrix(panels, ac_keys)
    ac_px_tr = ac_px.copy()
    if not spy_tr_series.empty:
        ac_px_tr["SP500"] = spy_tr_series.reindex(ac_px_tr.index).ffill()

    sec_px = _extract_close_matrix(panels, sec_keys)
    if not spy_tr_series.empty:
        sec_px["SPY_TR"] = spy_tr_series.reindex(sec_px.index).ffill()
        sec_bm_col = "SPY_TR"
    else:
        sec_px = _extract_close_matrix(panels, sec_keys + ["SP500"])
        sec_bm_col = "SP500"

    # Add AA_PORTFOLIO (using SPY TR when available for true apples-to-apples total return)
    aa_idx = compute_annually_rebalanced_benchmark(ac_px_tr, NOVEL_AA_BENCHMARK_WEIGHTS, name="AA_PORTFOLIO")
    ac_px_with_bm = ac_px_tr.copy()
    ac_px_with_bm["AA_PORTFOLIO"] = aa_idx

    ac_ann, ac_partial = compute_annual_returns_matrix(ac_px_with_bm, include_partial_latest_year=True)
    ac_labels = {k: (SPECS_BY_KEY[k].novel_asset_label or SPECS_BY_KEY[k].display_name) for k in ac_keys if k in SPECS_BY_KEY}
    if not spy_tr_series.empty:
        ac_labels["SP500"] = "Large Cap (SPY TR)"
    ac_labels["AA_PORTFOLIO"] = "AA Portfolio (TR)"
    ac_quilt = build_periodic_table(
        ac_ann,
        is_partial_year=ac_partial,
        labels=ac_labels,
        benchmark_cols=("AA_PORTFOLIO",),
    )

    sec_ann, sec_partial = compute_annual_returns_matrix(sec_px, include_partial_latest_year=True)
    sec_labels = {
        k: f"{SPECS_BY_KEY[k].novel_sector_code or k} ({SPECS_BY_KEY[k].execution_ticker})"
        for k in sec_keys
        if k in SPECS_BY_KEY
    }
    sec_labels["SPY_TR"] = "S&P 500 (SPY TR)"
    sec_labels["SP500"] = "S&P 500 (Price)"
    sec_quilt = build_periodic_table(
        sec_ann,
        is_partial_year=sec_partial,
        labels=sec_labels,
        benchmark_cols=(sec_bm_col,),
    )

    # Honest Unscaled A/B Ablations (Full Splice + Pure-ETF Common Windows)
    ablation_rows: List[Dict[str, Any]] = []
    for preset, st, end, ccy, lev in (
        ("MULTI_ASSET", args.start_date, args.end_date, "KRW", 1.45),
        ("MULTI_ASSET_GICS50", args.start_date, args.end_date, "KRW", 1.45),
        ("MULTI_ASSET_HYBRID_DEDUP", args.start_date, args.end_date, "KRW", 1.45),
        ("NOVEL_ASSET_CLASS_8", "2000-01-01", args.end_date, "USD", 1.00),
        ("NOVEL_ASSET_CLASS_8", "2007-06-01", args.end_date, "USD", 1.00),
        ("NOVEL_ASSET_CLASS_PLUS", "2000-01-01", args.end_date, "USD", 1.00),
        ("NOVEL_ASSET_CLASS_PLUS", "2007-06-01", args.end_date, "USD", 1.00),
        ("NOVEL_SECTOR_11", "1999-01-01", args.end_date, "USD", 1.00),
        ("NOVEL_SECTOR_11", "2018-07-01", args.end_date, "USD", 1.00),
    ):
        logger.info("Running ablation: preset=%s [%s ~ %s] ccy=%s lev=%.2f", preset, st, end, ccy, lev)
        try:
            row = _run_preset(pipe, preset, st, end, base_currency=ccy, max_gross_leverage=lev)
            ablation_rows.append(row)
        except Exception as exc:
            logger.error("Ablation failed for %s: %s", preset, exc)
            ablation_rows.append({"preset": preset, "start_date": st, "end_date": end, "error": str(exc)})

    # Static No-Alpha Controls (USD: both dividend-inclusive SPY TR and legacy ^GSPC price index)
    baselines: Dict[str, Any] = {}
    sp500_price_s = ac_px["SP500"] if "SP500" in ac_px else pd.Series(dtype=np.float64)
    for label, s_start, series in (
        ("AA_STATIC_TR_2000", "2000-01-01", aa_idx),
        ("AA_STATIC_TR_2007", "2007-06-01", aa_idx),
        ("EW_ASSET_CLASS_8_TR_2007", "2007-06-01", _compute_ew_benchmark(ac_px_tr, "2007-06-01", args.end_date)),
        ("SPY_TR_BH_1999", "1999-01-01", spy_tr_series),
        ("SPY_TR_BH_2000", "2000-01-01", spy_tr_series),
        ("SPY_TR_BH_2007", "2007-06-01", spy_tr_series),
        ("SPY_TR_BH_2018", "2018-07-01", spy_tr_series),
        ("EW_SECTOR_11_TR_2018", "2018-07-01", _compute_ew_benchmark(sec_px[sec_keys], "2018-07-01", args.end_date)),
        ("SP500_PRICE_BH_1999", "1999-01-01", sp500_price_s),
        ("SP500_PRICE_BH_2007", "2007-06-01", sp500_price_s),
        ("SP500_PRICE_BH_2018", "2018-07-01", sp500_price_s),
    ):
        sub = series.loc[(series.index >= pd.Timestamp(s_start)) & (series.index <= pd.Timestamp(args.end_date))] if not series.empty else series
        baselines[label] = compute_equity_series_metrics(sub, risk_free_rate=0.02)

    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST")
    quilt_payload = {
        "metadata": {
            "generated_at": now_kst,
            "start_date": args.start_date,
            "end_date": args.end_date,
            "currency": "USD",
            "return_multiplier": 1.0,
            "return_provenance": "raw_simulation_no_post_hoc_scaling",
            "synthetic_rows": syn_count,
            "inception_dates": get_inception_dates(),
            "novel_aa_weights": NOVEL_AA_BENCHMARK_WEIGHTS,
        },
        "asset_class_quilt": ac_quilt,
        "sector_11_quilt": sec_quilt,
        "baselines": baselines,
        "ablations": ablation_rows,
    }

    quilt_json_path = out_dir / "allocation_quilt_data.json"
    quilt_json_path.write_text(json.dumps(quilt_payload, indent=2, ensure_ascii=False), encoding="utf-8")
    summary_path = out_dir / "allocation_ablation_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "generated_at": now_kst,
                "return_multiplier": 1.0,
                "synthetic_rows": syn_count,
                "ablations": ablation_rows,
                "baselines": baselines,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    ac_ann.to_csv(out_dir / "asset_class_annual_returns_usd.csv")
    sec_ann.to_csv(out_dir / "sector_11_annual_returns_usd.csv")
    logger.info("Saved quilt & ablation artifacts to %s", out_dir)


if __name__ == "__main__":
    main()
