"""Offline strategy diagnostics. Labels are observations, never live orders or weights."""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.research_return_improvement.config import CORE_5
from src.backtest.historical_stock_universe_backtester import (
    CANONICAL_37_COLUMNS,
    COL_TO_STRATEGY_MAP,
    compute_cross_sectional_factor_scores,
)

REGIMES = frozenset(f"{trend}_{level}_VOL" for trend in ("BULL", "SIDEWAYS", "BEAR")
                    for level in ("HIGH", "LOW"))


def rank_ic(scores: pd.DataFrame, returns: pd.Series, minimum: int = 5) -> pd.Series:
    """Spearman IC on the intersection for each factor, including tied ranks."""
    x = scores.replace([np.inf, -np.inf], np.nan)
    y = returns.reindex(x.index).replace([np.inf, -np.inf], np.nan)
    x = x.where(y.notna(), axis=0)
    valid = x.notna()
    ry = pd.DataFrame(np.broadcast_to(y.to_numpy()[:, None], x.shape),
                      columns=x.columns, index=x.index).where(valid).rank()
    rx = x.rank()
    dx = rx - rx.mean()
    dy = ry - ry.mean()
    norm = np.sqrt(dx.pow(2).sum() * dy.pow(2).sum())
    return ((dx * dy).sum() / norm.where(norm > 0)).where(valid.sum() >= minimum)


def make_observations(panel, reference, *, stride: int = 10, horizon: int = 10) -> pd.DataFrame:
    """Rank inside each market. No forward fill at signal, entry or exit."""
    dates = reference._aligned_dates
    cols = list(CANONICAL_37_COLUMNS)
    close = pd.DataFrame({s: panel.price_tensor[s]["close"] for s in panel.symbols}, index=dates)
    opens = pd.DataFrame({s: panel.price_tensor[s].get("open", np.nan) for s in panel.symbols}, index=dates)
    seen = np.isfinite(close) & (close > 0)
    eligible = seen & (seen.cumsum().shift(1, fill_value=0) >= 252)
    target = close.where(seen).shift(-horizon) / opens.where(opens > 0).shift(-1) - 1.0
    target = target.where(seen.shift(-1, fill_value=False))
    out = []
    for i in range(25, len(dates) - horizon, stride):
        dt = dates[i]
        valid = eligible.iloc[i]
        active = [s for s in panel.get_active_symbols(dt) if valid.get(s, False)]
        if len(active) < 5:
            continue
        regime, crisis, _ = reference.classify_2d_regime(dt)
        df = compute_cross_sectional_factor_scores(panel, dt, symbols=active,
                                                  target_horizon=None, horizon_weights=None)
        if df is None or df.empty:
            continue
        df = df.set_index("symbol").reindex(columns=cols)
        for market, local in df.groupby(pd.Series(panel.market_map).reindex(df.index)):
            if len(local) < 5:
                continue
            y = target.iloc[i].reindex(local.index)
            ic = rank_ic(local, y)
            out.append({
                "signal_date": dt, "realized_date": dates[i + horizon],
                "market": market, "regime": "CRISIS" if crisis else regime,
                "eligible": len(local), "observed": int(y.notna().sum()),
                **{COL_TO_STRATEGY_MAP.get(k, k.removesuffix("_score")): v for k, v in ic.items()},
            })
    if not out:
        raise ValueError("No usable strategy observations")
    return pd.DataFrame(out)


def summarize(observations: pd.DataFrame, *, by_market: bool = False) -> pd.DataFrame:
    """Average available market ICs per signal date before counting independent dates."""
    frame = observations.loc[(observations.signal_date >= "2006-01-01")
                             & (observations.realized_date < "2026-01-01")].copy()
    ids = ["signal_date", "realized_date", "regime"]
    if by_market:
        ids.append("market")
    scores = frame.drop(columns=["eligible", "observed"] + ([] if by_market else ["market"]))
    daily = scores.groupby(ids).mean().reset_index().melt(id_vars=ids, var_name="strategy", value_name="ic")
    daily["early"] = daily.ic.where(daily.realized_date < "2021-01-01")
    daily["recent"] = daily.ic.where(daily.signal_date >= "2021-01-01")
    group = (["market"] if by_market else []) + ["strategy", "regime"]
    return daily.groupby(group).agg(
        dates=("ic", "count"), mean_ic=("ic", "mean"),
        early_n=("early", "count"), early_ic=("early", "mean"),
        recent_n=("recent", "count"), recent_ic=("recent", "mean"),
    ).reset_index()


def fit_annual_tilts(observations: pd.DataFrame, calendar: pd.DatetimeIndex) -> dict:
    """Freeze each year's market-specific adjustments before that year starts.

    Only rule-based research factors are eligible. No extrapolation to crisis,
    missing or thin strata. Output scales model weights, not gross exposure.
    """
    from scripts.research_return_improvement.config import build_strategy_provenance_table

    rules = [r["strategy_key"] for r in build_strategy_provenance_table()
             if r["stock_bt_implementation_type"] == "RULE_BASED_FACTOR" and r["strategy_key"] in observations]
    if not calendar.is_monotonic_increasing or not calendar.is_unique:
        raise ValueError("Expected sorted, unique trading dates")
    if observations.duplicated(["signal_date", "market"]).any():
        raise ValueError("Only one observation per market and signal date")
    if not (observations.signal_date < observations.realized_date).all():
        raise ValueError("Labels must mature after each signal")
    tilts = {}
    for year in sorted(set(calendar.year)):
        if year < 2006:
            continue
        first = int(calendar.searchsorted(pd.Timestamp(year, 1, 1)))
        if first < 20:
            continue
        sample = observations.loc[
            (observations.realized_date < calendar[first - 20])
            & (observations.signal_date >= pd.Timestamp(year - 8, 1, 1))
            & observations.regime.isin(REGIMES)
        ]
        for (market, regime), frame in sample.groupby(["market", "regime"]):
            if len(frame) < 24:
                continue
            valid = frame[rules].where(np.isfinite(frame[rules]))
            n = valid.count()
            years = valid.notna().groupby(frame.signal_date.dt.year).any().sum()
            ok = (n >= 24) & (years >= 3)
            if ok.any():
                # Sparse samples shrink towards the existing, non-adaptive weight.
                shift = (2 * valid.mean() * n / (n + 48)).clip(-0.20, 0.20)
                tilts[(year, market, regime)] = (1.0 + shift[ok]).to_dict()
    return tilts


def compare_strategies(study, dest, ma, pipe, panel, calendar, tilts, prior: Path | None,
                       *, ablate: bool = False) -> None:
    """Shadow only. Replay the same C book with and without the IC scale."""
    import json
    from dataclasses import replace

    from scripts.research_return_improvement.config import build_strategy_provenance_table, file_sha256

    arrays = study.build_stock_panel_calendar_and_delisting_arrays(
        panel, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
    )
    close = panel.get_close_matrix()[arrays["symbols"]]
    vols = (close.pct_change(fill_method=None).rolling(20, min_periods=5).std()
            .mul(np.sqrt(252.0)).shift(1).reindex(calendar).fillna(0.25))
    backtester = study.HistoricalStockUniverseBacktester(
        pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
        markets=list(CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
    )
    backtester._panel = panel
    cache = {}
    if prior is None:
        schedule = study.build_causal_wf_pruning_schedule_purged20(
            panel, list(panel.dates[25::10]), cache, eval_calendar=calendar,
        )["wf_schedule"]
    else:
        records = json.loads(prior.read_text(encoding="utf-8"))["purge_20_trading_days_diag"]
        schedule = {}
        for year in range(2006, 2027):
            record = records[str(year)]
            if (record.get("actual_purge_gap_trading_days") or 0) < 20:
                raise ValueError(f"Insufficient purge for {year}")
            schedule[year] = set(record["drops"])
    base = study._LazyAlphaResolverV3(panel, backtester, cache, wf_schedule=schedule)
    adaptive = study._LazyAlphaResolverV3(panel, backtester, cache, wf_schedule=schedule, tilts=tilts)
    configs = {c.candidate_id: c for c in study.make_experiment_configs(v3_fixes=True)}
    c = configs["EXP_C_NO_REDISTRIB_INCOMPLETE"]
    plans = {"A00": (configs["EXP_A_00_BASE"], None), "C": (c, base),
             "C_REGIME": (replace(c, candidate_id="C_REGIME"), adaptive)}
    rows, daily = [], {}
    for case, mult, lag in [("base", 1.0, 0), ("cost", 1.5, 0), ("delay", 1.0, 1), ("both", 1.5, 1)]:
        for name, (cfg, resolver) in plans.items():
            if resolver is not None:
                resolver.record_signals = case == "base"
            cfg = study._with_stress(cfg, fric_mult=mult, extra_lag=lag)
            result, telemetry = study.run_unified_experiment(cfg, ma, panel, backtester, arrays, vols, resolver)
            e = study.evaluate_simulation(result, crisis_policy=study.DEFAULT_4Q_CRISIS_POLICY)
            stats = e["eval_2006_2025"]
            rows.append({"scenario": case, "strategy": name, "config_hash": cfg.config_hash(),
                         "cagr": stats["cagr_252_pct_raw"], "sharpe": stats["sharpe_raw"],
                         "mdd": stats["mdd_pct_raw"], "vol": stats["ann_vol_pct_raw"],
                         "crises": e["crises_passed"], "pnl_diff": telemetry["pnl_attribution_check_diff_krw"]})
            daily[f"{case}_{name}"] = result.daily_returns
        pd.DataFrame(rows).to_csv(dest / "comparison.csv", index=False)
        pd.DataFrame(daily).to_csv(dest / "daily_returns.csv")
    pd.DataFrame({"C": base.nonzero_weight_counts, "C_REGIME": adaptive.nonzero_weight_counts}).to_csv(
        dest / "signal_counts.csv", index_label="strategy",
    )
    if ablate:
        proxies = {r["strategy_key"] for r in build_strategy_provenance_table()
                   if r["stock_bt_implementation_type"] == "BACKTEST_PRICE_VOL_PROXY"}
        exclusions = {"all_proxies": proxies}
        exclusions.update({k: {k} for k, n in base.nonzero_weight_counts.items() if n > 0})
        leave_one_out = []
        for name, drop in exclusions.items():
            # Keep the original warmup and annual pruning fixed. Rebuild factor normalization,
            # allocation, order costs and positions for every counterfactual.
            alternate = {year: old | drop if year >= 2006 else old for year, old in schedule.items()}
            resolver = study._LazyAlphaResolverV3(panel, backtester, cache, wf_schedule=alternate)
            result, telemetry = study.run_unified_experiment(c, ma, panel, backtester, arrays, vols, resolver)
            e = study.evaluate_simulation(result, crisis_policy=study.DEFAULT_4Q_CRISIS_POLICY)
            stats = e["eval_2006_2025"]
            leave_one_out.append({
                "removed": name, "cagr": stats["cagr_252_pct_raw"],
                "recent": study._slice_cagr(result.daily_returns.index, result.daily_returns,
                                            "2021-01-01", "2025-12-31"),
                "sharpe": stats["sharpe_raw"], "mdd": stats["mdd_pct_raw"],
                "friction_bp": stats["friction_bps"], "crises": e["crises_passed"],
                "diff": telemetry["pnl_attribution_check_diff_krw"],
            })
            pd.DataFrame(leave_one_out).to_csv(dest / "ablation.csv", index=False)
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Unexpected synthetic input")
    (dest / "comparison_manifest.json").write_text(json.dumps({
        "shadow_only": True, "ablation": ablate, "schedule_source": str(prior) if prior else "recomputed",
        "schedule_sha256": file_sha256(prior) if prior else None,
        "annual_tilts_sha256": file_sha256(dest / "annual_tilts.csv"),
        "signal_dates": len(base.signal_keys), "drops": {str(y): sorted(v) for y, v in schedule.items()},
    }, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compare", action="store_true", help="Also replay A00, C and C_REGIME, including stresses")
    parser.add_argument("--ablate", action="store_true", help="Replay C omitting each active factor and all proxies")
    parser.add_argument("--schedule", type=Path, help="Optional saved v3_summary.json with annual exclusions")
    args = parser.parse_args()
    if (args.schedule or args.ablate) and not args.compare:
        parser.error("--schedule and --ablate require --compare")
    dest = args.out
    dest.mkdir(parents=True, exist_ok=False)
    from scripts.research_return_improvement import run_v3 as study

    ma = study.HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = study.HistoricalStockUniversePipeline(
        indicators_db_path=study.ROOT / "scratch/recovery-sp500-indicators.db",
        cache_dir=study.ROOT / "data/cache/stock_universe_30yr", use_cache=True, strict_pit=True,
    )
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31",
                                                 markets=list(CORE_5), symbols_per_market=35)
    ref = study.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET",
                                         max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    ref.load_data()
    ref._refresh_np_cache()
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Synthetic inputs are not allowed")
    obs = make_observations(panel, ref)
    obs.to_csv(dest / "observations.csv", index=False)
    summarize(obs).to_csv(dest / "by_regime.csv", index=False)
    summarize(obs, by_market=True).to_csv(dest / "by_market.csv", index=False)
    tilts = fit_annual_tilts(obs, ref._aligned_dates)
    pd.DataFrame([{"year": y, "market": m, "regime": r, "strategy": k, "multiplier": v}
                  for (y, m, r), row in tilts.items() for k, v in row.items()]).to_csv(
        dest / "annual_tilts.csv", index=False,
    )
    print(f"{len(panel.symbols)} stocks, {len(obs)} market dates -> {dest}")
    if args.compare:
        compare_strategies(study, dest, ma, pipe, panel, ref._aligned_dates, tilts, args.schedule,
                           ablate=args.ablate)


if __name__ == "__main__":
    main()
