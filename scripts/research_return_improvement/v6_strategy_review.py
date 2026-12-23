"""Offline v6: matched entry delays and trailing evidence by strategy, market and local state."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.research_return_improvement import v5_followthrough as v5
from scripts.research_return_improvement.strategy_observations import score_frames

DIMS = ["strategy", "market", "local_trend"]
HORIZONS = {"fast": 5, "medium": 10, "slow": 20}
# Keep risk controls separate from stock selection. No changes to production weights.
RISK = {"latr_factor", "factor_neutralized", "vol_target", "vpin_toxicity", "macro_stress_spillover"}


def paired_ic(frame, early, late):
    """Use identical names for both entry dates. Constant returns/scores produce no observation."""
    y = pd.concat([early, late], axis=1).reindex(frame.index).replace([np.inf, -np.inf], np.nan)
    x = frame.replace([np.inf, -np.inf], np.nan).where(y.notna().all(axis=1), axis=0)
    good = x.notna()
    rx = x.rank()
    dx = rx - rx.mean()
    values = []
    for i in (0, 1):
        ry = pd.DataFrame(np.broadcast_to(y.iloc[:, i].to_numpy()[:, None], x.shape),
                          index=x.index, columns=x.columns).where(good).rank()
        dy = ry - ry.mean()
        den = np.sqrt(dx.pow(2).sum() * dy.pow(2).sum())
        values.append(((dx * dy).sum() / den.where(den > 0)).where(good.sum() >= 5))
    return pd.DataFrame({"ic1": values[0], "ic2": values[1], "names": good.sum()}).dropna()


def observations(panel, bt, cache, decisions, weights, breadth, calendar, tiers):
    local = breadth.set_index(["date", "market"], verify_integrity=True)
    prices = {s: panel.price_tensor[s] for s in panel.symbols}
    close = pd.DataFrame({s: p["close"] for s, p in prices.items()}, index=calendar)
    opens = pd.DataFrame({s: p.get("open", np.nan) for s, p in prices.items()}, index=calendar)
    ok = close.gt(0) & np.isfinite(close)
    entry = opens.where(ok & opens.gt(0) & np.isfinite(opens))
    enough = ok & (ok.cumsum().shift(1, fill_value=0) >= 252)
    rows = []
    for day, regime, scores in score_frames(panel, bt, cache, decisions):
        i = calendar.get_loc(pd.Timestamp(day))
        scores = scores.loc[enough.iloc[i].reindex(scores.index, fill_value=False)]
        source = weights[day, regime][0]
        for market, x in scores.groupby(pd.Series(panel.market_map).reindex(scores.index)):
            state = local.at[(day, market), "local_trend"]
            if state == "UNKNOWN" or len(x) < 5:
                continue
            for h in sorted(set(tiers.values())):
                if i + h >= len(calendar) or calendar[i + h].year > 2025:
                    continue
                features = x[[k for k in x if tiers[k] == h]]
                last = close.iloc[i + h].where(ok.iloc[i + h])
                obs = paired_ic(features, last / entry.iloc[i + 1] - 1, last / entry.iloc[i + 2] - 1)
                if obs.empty:
                    continue
                obs["strategy"] = obs.index
                obs["active"] = source.loc[x.index, obs.index].gt(1e-12).any(axis=0)
                rows.append(obs.assign(date=day, market=market, local_trend=state,
                                       realized=str(calendar[i + h].date()), horizon=h))
    return pd.concat(rows, ignore_index=True)


def annual_rules(obs, calendar, eligible):
    """Lock each year before it starts. Require weak rankings at both entry times."""
    rows = []
    for year in range(2006, 2027):
        first = calendar.searchsorted(pd.Timestamp(year, 1, 1))
        if first < 20 or first == len(calendar):
            continue
        cutoff = str(calendar[first - 20].date())
        train = obs[obs.strategy.isin(eligible) & (obs.realized < cutoff)].copy()
        if train.empty:
            continue
        train["yr"] = train.date.str[:4]
        stats = train.groupby(DIMS).agg(n=("ic1", "size"), years=("yr", "nunique"), ic1=("ic1", "mean"),
                                        ic2=("ic2", "mean"), last_exit=("realized", "max"))
        stats["discount"] = ((stats.n >= 30) & (stats.years >= 4) & (stats.ic1 < 0) & (stats.ic2 < 0))
        rows.append(stats.reset_index().assign(year=year, cutoff=cutoff))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=DIMS + ["year", "discount"])


def market_scales(breadth, rules, allowed):
    if rules.duplicated(DIMS + ["year"]).any() or breadth.duplicated(["date", "market"]).any():
        raise ValueError("Duplicate rule or market")
    chosen = rules[rules.discount.eq(True) & rules.strategy.isin(allowed)]
    states = breadth[breadth.local_trend.isin(["BULL", "BEAR", "SIDEWAYS"]) & (breadth.n_symbols >= 5)].copy()
    age = (pd.to_datetime(states.date) - pd.to_datetime(states.local_asof)).dt.days
    if age.isna().any() or (age <= 0).any():
        raise ValueError("Local state must be known before decision")
    states["year"] = states.date.str[:4].astype(int)
    rows = states[age <= 7].merge(chosen, on=["year", "market", "local_trend"])
    result = {}
    for row in rows.itertuples():
        result.setdefault((row.date, row.market), {})[row.strategy] = 0.8
    return result


def report_grid(obs, catalog):
    groups = obs.groupby(DIMS)
    full = groups.agg(n=("ic1", "size"), years=("date", lambda s: s.str[:4].nunique()),
                      avg_names=("names", "mean"), ic1=("ic1", "mean"), ic2=("ic2", "mean"))
    for label, mask in [("early", obs.realized < "2021"), ("recent", obs.date >= "2021"), ("active", obs.active)]:
        means = obs[mask].groupby(DIMS).agg(n=("ic1", "size"), ic1=("ic1", "mean"), ic2=("ic2", "mean"))
        full = full.join(means.add_prefix(label + "_"))
    keys = [r["strategy_key"] for r in catalog]
    index = pd.MultiIndex.from_product([keys, v5.CORE_5, ["BULL", "SIDEWAYS", "BEAR"]], names=DIMS)
    data = full.reindex(index).reset_index()
    for field in ("n", "years", "early_n", "recent_n", "active_n"):
        data[field] = data[field].fillna(0).astype(int)
    data.insert(0, "id", data.strategy.map({k: i for i, k in enumerate(keys, 1)}))
    data["horizon"] = data.strategy.map({r["strategy_key"]: HORIZONS[r["tier"]] for r in catalog})
    data["source"] = data.strategy.map({r["strategy_key"]: r["stock_bt_implementation_type"] for r in catalog})
    return data


def confirmation_table(breadth, weights, prior):
    """Compare archived counts with current-session counts on the baseline R3 decision set."""
    rows = []
    reference = prior[prior.case == "base"].set_index(["strategy_key", "confirm_bars"], verify_integrity=True)
    for strategy in v5.SINGLE_STRAT_ORDER:
        active = weights[weights.strategy == strategy]
        pairs = pd.MultiIndex.from_frame(active[["date", "market"]])
        for confirm in (1, 2):
            old = reference.loc[strategy, confirm]
            discounts = v5.single_strategy_local_adjustments(breadth, strategy, confirm_bars=confirm)
            n, switches = v5._count_state_switches(breadth, strategy, confirm)
            eligible = active[pairs.isin(list(discounts))]
            rows.append(dict(
                strategy=strategy, confirm=confirm, old_discounted_calendar_rows=int(old.n_discounted_obs),
                old_switches=int(old.n_state_switches), unique_sessions=n, session_switches=switches,
                active_dates=active.date.nunique(), active_market_dates=len(active),
                discount_market_dates=len(eligible), discount_dates=eligible.date.nunique(),
            ))
    return pd.DataFrame(rows)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--schedule", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--stress", action="store_true")
    cli.add_argument("--v5-single", type=Path, help="Archived v5 single-strategy CSV for confirmation and overlap audit")
    args = cli.parse_args()
    dest = args.out
    dest.mkdir(parents=True, exist_ok=False)
    schedule = v5._load_purged_schedule(args.schedule)
    catalog = v5.build_strategy_provenance_table()
    tiers = {r["strategy_key"]: HORIZONS[r["tier"]] for r in catalog}
    drop = {r["strategy_key"] for r in catalog if r["stock_bt_implementation_type"] != "RULE_BASED_FACTOR"}
    eligible = set(tiers) - drop - RISK
    ma = v5.HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = v5.HistoricalStockUniversePipeline(indicators_db_path=v5.INDICATORS_DB, cache_dir=v5.CACHE_DIR_STOCK,
                                             use_cache=True, strict_pit=True)
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31",
                                                  markets=list(v5.CORE_5), symbols_per_market=35)
    ref = v5.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45,
                                     enable_dynamic_fx_hedge=True)
    ref.load_data()
    ref._refresh_np_cache()
    calendar = ref._aligned_dates
    arrays = v5.build_stock_panel_calendar_and_delisting_arrays(
        panel, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
    )
    vols = v5._compute_vols(panel, arrays["symbols"], calendar)
    bt = v5.HistoricalStockUniverseBacktester(pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
                                             rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
                                             markets=list(v5.CORE_5), symbols_per_market=35,
                                             enable_multi_asset_portable_alpha=False)
    bt._panel = panel
    cfg = next(c for c in v5.make_experiment_configs(v3_fixes=True)
               if c.candidate_id == "EXP_C_NO_REDISTRIB_INCOMPLETE")
    breadth = v5.local_breadth(panel, list(calendar[calendar.year >= 2006]))
    cache, coefficients, resolvers, scores, returns = {}, {}, {}, [], {}
    rules = pd.DataFrame(columns=DIMS + ["year", "discount"])
    cases = [("base", 1, 0)]
    if args.stress:
        cases += [("delay", 1, 1), ("cost", 1.5, 0), ("combined", 1.5, 1)]
    for case, cost, lag in cases:
        for name in ("R3", "six", "selection"):
            if name not in resolvers:
                scales = None if name == "R3" else market_scales(
                    breadth, rules, set(v5.SINGLE_STRAT_ORDER) if name == "six" else eligible)
                coefficients[name] = {}
                resolvers[name] = v5.audit._SelectiveLazyAlphaResolver(
                    panel, bt, cache, schedule, extra_drop_fn=lambda dt, reg: drop, local_scales=scales,
                    score_weight_audit=coefficients[name],
                )
            res, tel = v5.run_unified_experiment(
                v5.study._with_stress(cfg, fric_mult=cost, extra_lag=lag), ma, panel, bt, arrays, vols,
                resolvers[name], capture_daily_targets=True,
            )
            diff = tel["pnl_attribution_check_diff_krw"]
            if not np.isfinite(diff) or abs(diff) > 1 or ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
                raise ValueError("Simulation failed accounting or data checks")
            ev = v5.study.evaluate_simulation(res, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
            st = ev["eval_2006_2025"]
            returns[case + "_" + name] = res.daily_returns
            if name == "R3":
                ref_ret = res.daily_returns
                ref_stats = st
                ref_targets = tel["daily_targets_saved"]
            cand, base = v5.audit._aligned_eval(res.daily_returns, ref_ret)
            wins = ((1 + cand).groupby(cand.index.year).prod() > (1 + base).groupby(base.index.year).prod())
            worst, end = v5.audit._worst_36m_excess_pp(cand, base)
            targets = tel["daily_targets_saved"]
            dates = [d for d in sorted(set(targets) | set(ref_targets)) if "2006" <= d < "2026"]
            changes = sum(any(abs(targets.get(d, {}).get(s, 0) - ref_targets.get(d, {}).get(s, 0)) > 1e-5
                              for s in panel.symbols) for d in dates)
            scores.append(dict(
                case=case, name=name, cagr=st["cagr_252_pct_raw"], sharpe=st["sharpe_raw"],
                mdd=st["mdd_pct_raw"], vol=st["ann_vol_pct_raw"], cost_bp=st["friction_bps"],
                turnover=st["ann_turnover"], recent=v5.study._slice_cagr(
                    cand.index, cand, "2021-01-01", "2025-12-31"),
                delta_r3_bp=(st["cagr_252_pct_raw"] - ref_stats["cagr_252_pct_raw"]) * 100,
                wins_r3=int(wins.sum()), worst36_r3_pp=worst, worst36_end=end if name != "R3" else "",
                changed_dates=changes, union_dates=len(dates), crises=ev["crises_passed"], diff_krw=diff,
                **(v5._circular_block_bootstrap_ci(cand, base) if name != "R3" else {}),
            ))
            print(case, name, scores[-1]["cagr"], "changed", changes, flush=True)
            pd.DataFrame(scores).to_csv(dest / "strategy_scenarios_v6.csv", index=False, float_format="%.8f")
            pd.DataFrame(returns).to_csv(dest / "returns.csv")
            if case == "base":
                decisions = sorted(k for k in coefficients[name] if "2006" <= k[0] < "2026")
                traces = []
                for key in decisions:
                    before, after = coefficients[name][key]
                    for mkt, group in before.groupby(pd.Series(panel.market_map).reindex(before.index)):
                        b, a = group.mean(), after.loc[group.index].mean()
                        traces.extend((key[0], key[1], mkt, sk, b[sk], a[sk]) for sk in b.index
                                      if b[sk] > 0 or a[sk] > 0)
                pd.DataFrame(traces, columns=["date", "regime", "market", "strategy", "before", "after"]).to_csv(
                    dest / f"weights_{name}.csv", index=False)
                if name == "R3":
                    obs = observations(panel, bt, cache, decisions, coefficients[name], breadth, calendar, tiers)
                    obs.to_csv(dest / "paired.csv", index=False)
                    report_grid(obs, catalog).to_csv(dest / "strategy_local_v6.csv", index=False, float_format="%.8f")
                    rules = annual_rules(obs, calendar, eligible)
                    rules.to_csv(dest / "annual.csv", index=False)
                    if args.v5_single:
                        weights = pd.read_csv(dest / "weights_R3.csv")
                        confirmation_table(breadth, weights, pd.read_csv(args.v5_single)).to_csv(
                            dest / "strategy_confirmation_v6.csv", index=False)
                        v5._compute_group_overlap(panel, bt, cache, decisions).to_csv(
                            dest / "strategy_overlap_v6.csv", index=False)
                        v5._build_signal_contract_sample(panel, bt, cache, breadth, schedule, decisions, calendar).to_csv(
                            dest / "contract.csv", index=False)
                    print(len(decisions), "signals", len(obs), "paired", rules.discount.sum(), "discounts", flush=True)
    (dest / "manifest.json").write_text(json.dumps({
        "shadow_only": True, "schedule_sha256": v5.file_sha256(args.schedule), "stocks": len(panel.symbols),
        "excluded": sorted(drop), "selection": sorted(eligible), "stress": args.stress,
        "v5_single_sha256": v5.file_sha256(args.v5_single) if args.v5_single else None,
        "files": {p.name: v5.file_sha256(p) for p in dest.glob("*.csv")},
    }, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
