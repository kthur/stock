"""Compare independent local strategy discounts against the same proxy-free stock book."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.research_return_improvement import v4_audit_and_experiments as audit
from scripts.research_return_improvement.config import CORE_5, build_strategy_provenance_table, file_sha256
from scripts.research_return_improvement.market_adaptation import local_adjustments, local_breadth
from scripts.research_return_improvement.strategy_observations import measure_ic, summarize_ic


def write_reports(dest, local, signals, cases, returns):
    """Export the market IC grid and performance against like-for-like comparators."""
    catalog = build_strategy_provenance_table()
    ids = {r["strategy_key"]: i for i, r in enumerate(catalog, 1)}
    sources = {r["strategy_key"]: r["stock_bt_implementation_type"] for r in catalog}
    active = signals.active.fillna("").str.split(",").explode().value_counts()
    table = local.copy()
    table.insert(0, "id", table.strategy.map(ids))
    table["source"] = table.strategy.map(sources)
    table["c_signal_dates"] = table.strategy.map(active).fillna(0).astype(int)
    if set(table.strategy) != set(ids) or table.duplicated(["strategy", "market", "local_trend", "horizon"]).any():
        raise ValueError("Incomplete or duplicate strategy grid")
    table.sort_values(["id", "market", "horizon", "local_trend"]).to_csv(
        dest / "strategy_local_v5.csv", index=False, float_format="%.8f", lineterminator="\n",
    )
    scores = cases.set_index(["case", "name"], verify_integrity=True).cagr
    rows = []
    for row in cases.to_dict("records"):
        case, name = row["case"], row["name"]
        for ref in ("A00", "R3"):
            cand, base = audit._aligned_eval(returns[f"{case}_{name}"], returns[f"{case}_{ref}"])
            year = (1 + cand).groupby(cand.index.year).prod()
            benchmark = (1 + base).groupby(base.index.year).prod()
            worst, end = audit._worst_36m_excess_pp(cand, base)
            key = ref.lower()
            row[f"delta_vs_{key}_pp"] = row["cagr"] - scores.loc[case, ref]
            row[f"wins_vs_{key}"] = int((year > benchmark).sum())
            row[f"worst36_vs_{key}_pp"] = worst
            row[f"worst36_vs_{key}_end"] = end if name != ref else None
        rows.append(row)
    pd.DataFrame(rows).to_csv(dest / "strategy_scenarios_v5.csv", index=False, float_format="%.8f", lineterminator="\n")


def run_replays(dest, ma, pipe, panel, bt, arrays, vols, schedule, breadth, *, stress=False):
    study = audit.study
    cfg = audit.make_experiment_configs(v3_fixes=True)
    c = next(c for c in cfg if c.candidate_id == "EXP_C_NO_REDISTRIB_INCOMPLETE")
    base = next(c for c in cfg if c.candidate_id == "EXP_A_00_BASE")
    drop = {r["strategy_key"] for r in build_strategy_provenance_table()
            if r["stock_bt_implementation_type"] == "BACKTEST_PRICE_VOL_PROXY"}
    cache = {}
    resolvers = {"A00": None, "C": study._LazyAlphaResolverV3(panel, bt, cache, wf_schedule=schedule)}
    for mode in ["R3", "trend", "reversion", "both"]:
        scales = None if mode == "R3" else local_adjustments(breadth, mode)
        resolvers[mode] = audit._SelectiveLazyAlphaResolver(
            panel, bt, cache, schedule, extra_drop_fn=lambda dt, reg: drop, local_scales=scales,
        )
    scenarios = [("base", 1.0, 0)]
    if stress:
        scenarios += [("cost", 1.5, 0), ("delay", 1.0, 1), ("combined", 1.5, 1)]
    rows, daily = [], {}
    for case, cost, lag in scenarios:
        for name, resolver in resolvers.items():
            if name == "C":
                resolver.record_signals = case == "base"
            params = study._with_stress(base if name == "A00" else c, fric_mult=cost, extra_lag=lag)
            res, tel = audit.run_unified_experiment(params, ma, panel, bt, arrays, vols, resolver)
            ev = study.evaluate_simulation(res, crisis_policy=audit.DEFAULT_4Q_CRISIS_POLICY)
            stats = ev["eval_2006_2025"]
            daily[f"{case}_{name}"] = res.daily_returns
            if name == "C" and case == "base":
                pd.DataFrame([{"date": dt, "regime": reg,
                               "active": ",".join(sorted(resolver.weight_audit.get((dt, reg), set())))}
                              for dt, reg in sorted(resolver.signal_keys)]).to_csv(dest / "signals.csv", index=False)
            diff = tel["pnl_attribution_check_diff_krw"]
            if not np.isfinite(diff) or abs(diff) > 1 or ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
                raise ValueError(f"Unverified simulation: {name}/{case}")
            rows.append({
                "case": case, "name": name, "cagr": stats["cagr_252_pct_raw"],
                "sharpe": stats["sharpe_raw"], "mdd": stats["mdd_pct_raw"], "vol": stats["ann_vol_pct_raw"],
                "turnover": stats["ann_turnover"], "cost_bp": stats["friction_bps"],
                "recent": study._slice_cagr(res.daily_returns.index, res.daily_returns, "2021-01-01", "2025-12-31"),
                "ytd": ev["ytd_2026"]["total_net_return_pct"], "crises": ev["crises_passed"],
                "stock_pct": tel["avg_stock_weight_sum"] * 100, "diff_krw": diff,
            })
            print(case, name, stats["cagr_252_pct"], rows[-1]["recent"], flush=True)
            pd.DataFrame(rows).to_csv(dest / "scenarios.csv", index=False)
        pd.DataFrame(daily).to_csv(dest / "returns.csv")
    return cache


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--schedule", type=Path, required=True, help="V3 summary with stored purged annual exclusions")
    cli.add_argument("--stress", action="store_true", help="Include 1.5x friction and one extra execution bar")
    args = cli.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    raw = json.loads(args.schedule.read_text(encoding="utf-8"))["purge_20_trading_days_diag"]
    schedule = {}
    for y in range(2006, 2027):
        rec = raw[str(y)]
        if (rec.get("actual_purge_gap_trading_days") or 0) < 20:
            raise ValueError(f"Insufficient purge for {y}")
        schedule[y] = set(rec["drops"])
    ma = audit.HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = audit.HistoricalStockUniversePipeline(
        indicators_db_path=audit.ROOT / "scratch/recovery-sp500-indicators.db",
        cache_dir=audit.ROOT / "data/cache/stock_universe_30yr", use_cache=True, strict_pit=True,
    )
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(CORE_5), symbols_per_market=35)
    ref = audit.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45,
                                        enable_dynamic_fx_hedge=True)
    ref.load_data()
    ref._refresh_np_cache()
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Synthetic inputs")
    calendar = ref._aligned_dates
    arrays = audit.build_stock_panel_calendar_and_delisting_arrays(
        panel, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
    )
    close = panel.get_close_matrix()[arrays["symbols"]]
    vols = (close.pct_change(fill_method=None).rolling(20, min_periods=5).std()
            .mul(np.sqrt(252.0)).shift(1).reindex(calendar).fillna(0.25))
    bt = audit.HistoricalStockUniverseBacktester(
        pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW", markets=list(CORE_5),
        symbols_per_market=35, enable_multi_asset_portable_alpha=False,
    )
    bt._panel = panel
    breadth = local_breadth(panel, list(calendar[calendar.year >= 2006]))
    breadth.to_csv(args.out / "breadth.csv", index=False)
    cache = run_replays(args.out, ma, pipe, panel, bt, arrays, vols, schedule, breadth, stress=args.stress)
    signals = pd.read_csv(args.out / "signals.csv")
    measured = measure_ic(panel, bt, cache, signals, breadth, calendar)
    measured.to_csv(args.out / "measured.csv", index=False)
    local = summarize_ic(measured)
    local.to_csv(args.out / "by_local.csv", index=False)
    write_reports(args.out, local, signals, pd.read_csv(args.out / "scenarios.csv"),
                  pd.read_csv(args.out / "returns.csv", index_col=0, parse_dates=True))
    (args.out / "review.json").write_text(json.dumps({
        "shadow_only": True, "stress": args.stress, "schedule_sha256": file_sha256(args.schedule),
        "symbols": sorted(panel.symbols), "breadth_sha256": file_sha256(args.out / "breadth.csv"),
        "returns_sha256": file_sha256(args.out / "returns.csv"),
    }, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
