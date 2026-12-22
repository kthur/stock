"""End-to-end reproducible runner for Follow-Up Code Review P0-4, P1-1..P1-3, P2 Exp A/B/C, and corrected W6."""
from __future__ import annotations

import json
import os
import sys
import time
import warnings
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore", category=RuntimeWarning, message="Mean of empty slice")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["HISTORICAL_OFFLINE"] = "1"
os.environ["STOCK_PRICE_FRESHNESS_DAYS"] = "none"

from scripts.research_return_improvement.config import (
    CORE_5,
    ExperimentConfig,
    build_strategy_provenance_table,
    capture_run_manifest,
)
from scripts.research_return_improvement.eval_utils import evaluate_simulation
from scripts.research_return_improvement.unified_ledger import (
    build_causal_wf_pruning_schedule_purged20,
    build_stock_panel_calendar_and_delisting_arrays,
    find_first_diverging_date,
    make_experiment_configs,
    run_unified_experiment,
)
from scripts.research_return_improvement.week6_replay import (
    replay_saved_targets_60d,
    run_fault_injection_checks,
)
from src.analysis.historical_30yr_analytics import DEFAULT_4Q_CRISIS_POLICY
from src.backtest.historical_30yr_backtester import (
    Historical30YrBacktester,
    MARKET_CURRENCY_MAP,
)
from src.backtest.historical_30yr_pipeline import HistoricalDataPipeline
from src.backtest.historical_stock_universe_backtester import (
    HistoricalStockUniverseBacktester,
    compute_cross_sectional_factor_scores,
)
from src.backtest.historical_stock_universe_pipeline import HistoricalStockUniversePipeline
from src.backtest.multi_asset_engine import asset_to_sleeve

OUT_DIR = ROOT / "scratch" / "return_improvement_v2"
OUT_DIR.mkdir(parents=True, exist_ok=True)


class _LazyAlphaResolver:
    """Strictly causal alpha cache resolver supporting exact strategy drop schedules."""

    def __init__(
        self,
        panel: Any,
        bt_stock: HistoricalStockUniverseBacktester,
        factor_cache: Dict[str, pd.DataFrame],
        wf_schedule: Optional[Dict[int, Set[str]]] = None,
        fixed_drops: Optional[Set[str]] = None,
    ) -> None:
        self.panel = panel
        self.bt_stock = bt_stock
        self.factor_cache = factor_cache
        self.wf_schedule = wf_schedule
        self.fixed_drops = fixed_drops
        self._patched_by_drops: Dict[Tuple[str, ...], HistoricalStockUniverseBacktester] = {}
        self._alpha_cache: Dict[Tuple[str, str], Dict[str, float]] = {}

    def warm(self, dates_needed: List[pd.Timestamp], regime_by_date: Dict[pd.Timestamp, str]) -> None:
        for dt in dates_needed:
            self.get(dt, regime_by_date.get(dt, "BULL_LOW_VOL"))

    def get(self, dt: pd.Timestamp, regime: str) -> Dict[str, float]:
        from scripts.research_return_improvement.alpha_cache import patch_backtester_alpha_with_cache

        dt_ts = pd.Timestamp(dt)
        d_str = dt_ts.strftime("%Y-%m-%d")
        key = (d_str, str(regime))
        if key in self._alpha_cache:
            return self._alpha_cache[key]

        c_key = f"{d_str}_None"
        if c_key not in self.factor_cache:
            active_syms = self.panel.get_active_symbols(dt_ts)
            if not active_syms:
                self._alpha_cache[key] = {}
                return {}
            self.factor_cache[c_key] = compute_cross_sectional_factor_scores(
                self.panel, dt_ts, symbols=active_syms, target_horizon=None, horizon_weights=None
            )

        drops = (
            self.fixed_drops
            if self.fixed_drops is not None
            else (self.wf_schedule.get(int(dt_ts.year), set()) if self.wf_schedule is not None else set())
        )
        d_key = tuple(sorted(drops))
        if d_key not in self._patched_by_drops:
            bt_tmp = HistoricalStockUniverseBacktester(
                pipeline=self.bt_stock.pipeline, start_date="1996-01-01", end_date="2026-08-31",
                rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
                markets=list(CORE_5), symbols_per_market=35,
                enable_multi_asset_portable_alpha=False,
            )
            bt_tmp._panel = self.panel
            patch_backtester_alpha_with_cache(bt_tmp, self.factor_cache, drop_strategies=drops)
            self._patched_by_drops[d_key] = bt_tmp

        scores = self._patched_by_drops[d_key].compute_alpha_scores(dt_ts, regime, panel=self.panel)
        self._alpha_cache[key] = scores
        return scores


def _summarize_market_funnel(panel: Any) -> Dict[str, Any]:
    """Explains 117 manifest vs 106 core vs 76 strict-PIT stock funnel (P1-1 §6.2)."""
    manifest_path = ROOT / "scratch" / "return_improvement_study" / "week4" / "stock_cache_manifest.csv"
    out: Dict[str, Any] = {
        "strict_pit_panel_symbols": len(panel.symbols),
        "strict_pit_by_market": {},
        "manifest_summary": None,
    }
    for s in panel.symbols:
        m = panel.market_map.get(s, "UNKNOWN")
        out["strict_pit_by_market"][m] = out["strict_pit_by_market"].get(m, 0) + 1
    if manifest_path.is_file():
        mdf = pd.read_csv(manifest_path)
        uniq = mdf.drop_duplicates(subset=["symbol"]) if "symbol" in mdf.columns else mdf
        status_col = "status" if "status" in uniq.columns else ("pit_status" if "pit_status" in uniq.columns else None)
        out["manifest_summary"] = {
            "total_rows": int(len(mdf)),
            "unique_symbols": int(len(uniq)),
            "by_status": uniq[status_col].value_counts(dropna=False).to_dict() if status_col else {},
            "delisted_total": int(uniq["delisting_date"].notna().sum()) if "delisting_date" in uniq.columns else None,
        }
    return out


def _with_stress(cfg: ExperimentConfig, *, fric_mult: float = 1.0, extra_lag: int = 0) -> ExperimentConfig:
    return ExperimentConfig(
        candidate_id=cfg.candidate_id,
        baseline_id=cfg.baseline_id,
        substitution_fraction=cfg.substitution_fraction,
        eligible_buckets=cfg.eligible_buckets,
        pruning_schedule_id=cfg.pruning_schedule_id,
        no_delay_risk_only=cfg.no_delay_risk_only,
        rebalance_rule=cfg.rebalance_rule,
        execution_lag=cfg.execution_lag,
        extra_exec_lag_bars=extra_lag,
        cost_policy_id=cfg.cost_policy_id,
        total_friction_multiplier=fric_mult,
        slippage_multiplier=cfg.slippage_multiplier,
        enable_net_gain_replacement_hurdle=cfg.enable_net_gain_replacement_hurdle,
        replacement_horizon_days=cfg.replacement_horizon_days,
        drop_incomplete_without_redistribute=cfg.drop_incomplete_without_redistribute,
        min_ticker_history_bars=cfg.min_ticker_history_bars,
        shadow_only=True,
    )


def main() -> int:
    t0 = time.perf_counter()
    print("[1/6] Loading real 46-asset & 76-stock strict-PIT caches (HISTORICAL_OFFLINE=1, synthetic_rows=0)...")
    pipe_ma = HistoricalDataPipeline(use_cache=True, auto_download=False)
    stock_pipe = HistoricalStockUniversePipeline(
        indicators_db_path=ROOT / "scratch" / "recovery-sp500-indicators.db",
        cache_dir=ROOT / "data" / "cache" / "stock_universe_30yr",
        use_cache=True,
        strict_pit=True,
    )
    panel = stock_pipe.load_30year_stock_universe_panel(
        start_date="1996-01-01", end_date="2026-08-31", markets=list(CORE_5), symbols_per_market=35,
    )
    assert pipe_ma.get_synthetic_row_count() == 0 and stock_pipe.get_synthetic_row_count() == 0

    bt_stock = HistoricalStockUniverseBacktester(
        pipeline=stock_pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
        markets=list(CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
    )
    bt_stock._panel = panel

    bt_ref = Historical30YrBacktester(data_pipeline=pipe_ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    bt_ref.load_data()
    bt_ref._refresh_np_cache()
    ma_dates = bt_ref._aligned_dates
    stock_arrays = build_stock_panel_calendar_and_delisting_arrays(panel, ma_dates, base_currency="KRW")
    stk_syms = stock_arrays["symbols"]
    close_local_df = panel.get_close_matrix()[stk_syms]
    stock_vols_df = close_local_df.pct_change(fill_method=None).rolling(20, min_periods=5).std().mul(np.sqrt(252.0)).shift(1).reindex(ma_dates).fillna(0.25)

    rebal_4q_dates = []
    regime_by_date: Dict[pd.Timestamp, str] = {}
    last_b = -999
    for i in range(1, len(ma_dates)):
        if (last_b < 0 and i >= 20) or (last_b >= 0 and i - last_b >= 12):
            dt = ma_dates[i]
            reg, _, _ = bt_ref.classify_2d_regime(dt)
            rebal_4q_dates.append(dt)
            regime_by_date[dt] = reg
            last_b = i

    print("[2/6] Building exact 20-trading-day purged walk-forward schedule & warming factor cache...")
    stk_rebal_dates = [panel.dates[k] for k in range(25, len(panel.dates), 10)]
    factor_cache: Dict[str, pd.DataFrame] = {}
    wf_res = build_causal_wf_pruning_schedule_purged20(panel, stk_rebal_dates, factor_cache, eval_calendar=ma_dates)
    res_wf = _LazyAlphaResolver(panel, bt_stock, factor_cache, wf_schedule=wf_res["wf_schedule"])
    res_wf.warm(rebal_4q_dates, regime_by_date)

    configs = make_experiment_configs()
    manifest = capture_run_manifest(
        repo_root=ROOT,
        command="python -m scripts.research_return_improvement.run_all",
        input_paths=[
            ROOT / "scratch" / "recovery-sp500-indicators.db",
            ROOT / "data" / "cache" / "stock_universe_30yr",
        ],
        configs=configs,
        calendar_info={"bars": int(len(ma_dates)), "start": str(ma_dates[0].date()), "end": str(ma_dates[-1].date())},
    )

    print("[3/6] Reconciling W3 legacy cohort vs W5 EWMA90 cohort (0.2112%p gap investigation)...")
    cfg_nodelay = next(c for c in configs if c.candidate_id == "EXP_A_10_NODELAY_0")
    res_w5_nd, _ = run_unified_experiment(cfg_nodelay, pipe_ma, panel, bt_stock, stock_arrays, stock_vols_df, None, legacy_w3_cohort=False)
    res_w3_nd, _ = run_unified_experiment(cfg_nodelay, pipe_ma, panel, bt_stock, stock_arrays, stock_vols_df, None, legacy_w3_cohort=True)
    ev_w5_nd = evaluate_simulation(res_w5_nd, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    ev_w3_nd = evaluate_simulation(res_w3_nd, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    w3_w5_diff = {
        "w5_ewma90_eval_cagr_pct": ev_w5_nd["eval_2006_2025"]["cagr_252_pct"],
        "w3_no_ewma_thrust08_eval_cagr_pct": ev_w3_nd["eval_2006_2025"]["cagr_252_pct"],
        "diff_pp": round(ev_w3_nd["eval_2006_2025"]["cagr_252_pct_raw"] - ev_w5_nd["eval_2006_2025"]["cagr_252_pct_raw"], 4),
        "first_divergence": find_first_diverging_date(res_w3_nd, res_w5_nd),
        "root_causes": [
            "W3 used thrust_delta=0.08 vs W5 thrust_delta=0.10",
            "W3 skipped ewma_smooth_alpha=0.90 smoothing inside cohort blend vs W5 applied ewma_smooth_alpha=0.90",
            "W3 re-ran custom hysteresis + Leland on risk-down bars vs W5 overwrote equity trims directly to raw_target",
        ],
    }
    print(f"  W3 vs W5 diff={w3_w5_diff['diff_pp']:+.4f}%p, first_date={w3_w5_diff['first_divergence'].get('first_date')}")

    print("[4/6] Running Experiments A (2x2), B (Net-Gain Hurdle), C (No-Redistrib Incomplete) + uniform 1.5x/+1d lag stresses...")
    cfg_base = configs[0]
    res_base, tel_base = run_unified_experiment(cfg_base, pipe_ma, panel, bt_stock, stock_arrays, stock_vols_df, None, capture_daily_targets=True)
    ev_base = evaluate_simulation(res_base, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    ev_base_s15 = evaluate_simulation(run_unified_experiment(_with_stress(cfg_base, fric_mult=1.5), pipe_ma, panel, bt_stock, stock_arrays, stock_vols_df, None)[0], crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    ev_base_l1 = evaluate_simulation(run_unified_experiment(_with_stress(cfg_base, extra_lag=1), pipe_ma, panel, bt_stock, stock_arrays, stock_vols_df, None)[0], crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    ev_base_b = evaluate_simulation(run_unified_experiment(_with_stress(cfg_base, fric_mult=1.5, extra_lag=1), pipe_ma, panel, bt_stock, stock_arrays, stock_vols_df, None)[0], crisis_policy=DEFAULT_4Q_CRISIS_POLICY)

    table_rows: List[Dict[str, Any]] = []
    details_by_id: Dict[str, Any] = {}
    saved_targets_by_id: Dict[str, Dict[str, Dict[str, float]]] = {"EXP_A_00_BASE": tel_base["daily_targets_saved"]}
    held_counts_cand: Dict[str, int] = {}

    for cfg in configs:
        is_base = cfg.candidate_id == "EXP_A_00_BASE"
        ar = None if cfg.substitution_fraction <= 1e-6 else res_wf
        if is_base:
            res_c, tel_c, ev_c = res_base, tel_base, ev_base
            ev_s15, ev_l1, ev_b = ev_base_s15, ev_base_l1, ev_base_b
            verdict = "BASELINE"
            vs_info = {"eval_cagr_delta_pp": 0.0, "wins_out_of_20": 0, "checks": {}}
        else:
            res_c, tel_c = run_unified_experiment(
                cfg, pipe_ma, panel, bt_stock, stock_arrays, stock_vols_df, ar,
                capture_daily_targets=(cfg.candidate_id == "EXP_A_11_NODELAY_50"),
            )
            if tel_c.get("daily_targets_saved") is not None:
                saved_targets_by_id[cfg.candidate_id] = tel_c["daily_targets_saved"]
            if cfg.candidate_id == "EXP_A_11_NODELAY_50":
                held_counts_cand = tel_c["held_sym_counts"]
            ev_s15 = evaluate_simulation(run_unified_experiment(_with_stress(cfg, fric_mult=1.5), pipe_ma, panel, bt_stock, stock_arrays, stock_vols_df, ar)[0], baseline_eval=ev_base_s15, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
            ev_l1 = evaluate_simulation(run_unified_experiment(_with_stress(cfg, extra_lag=1), pipe_ma, panel, bt_stock, stock_arrays, stock_vols_df, ar)[0], baseline_eval=ev_base_l1, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
            ev_b = evaluate_simulation(run_unified_experiment(_with_stress(cfg, fric_mult=1.5, extra_lag=1), pipe_ma, panel, bt_stock, stock_arrays, stock_vols_df, ar)[0], baseline_eval=ev_base_b, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
            ev_c = evaluate_simulation(
                res_c, baseline_eval=ev_base, stress_15x_eval=ev_s15, stress_lag1_eval=ev_l1, stress_both_eval=ev_b,
                base_stress_15x=ev_base_s15, base_stress_lag1=ev_base_l1, base_stress_both=ev_base_b,
                crisis_policy=DEFAULT_4Q_CRISIS_POLICY,
            )
            vs_info = ev_c["vs_baseline"]
            verdict = "PASS_SHADOW_CANDIDATE" if vs_info["checks"]["full_section4_pass"] else "REJECT"

        f = ev_c["full"]
        e = ev_c["eval_2006_2025"]
        c2022 = next((r for r in ev_c["crises"] if r["crisis_id"] == "2022_INFLATION_RATE_HIKE"), {})
        row = {
            "candidate_id": cfg.candidate_id,
            "config_hash": cfg.config_hash(),
            "no_delay_risk_only": cfg.no_delay_risk_only,
            "subst_fraction": cfg.substitution_fraction,
            "avg_stock_weight": tel_c["avg_stock_weight_sum"],
            "full_cagr_252_pct": f["cagr_252_pct"],
            "full_cagr_cal_pct": f["cagr_cal_pct"],
            "full_sharpe": f["sharpe"],
            "full_mdd_pct": f["mdd_pct"],
            "full_ann_turnover": f["ann_turnover"],
            "full_friction_bps": f["friction_bps"],
            "eval_cagr_252_pct": e["cagr_252_pct"],
            "eval_delta_pp": vs_info["eval_cagr_delta_pp"],
            "eval_sharpe": e["sharpe"],
            "eval_mdd_pct": e["mdd_pct"],
            "eval_vol_pct": e["ann_vol_pct"],
            "wins_of_20": vs_info["wins_out_of_20"],
            "ytd_2026_pct": ev_c["ytd_2026"]["total_net_return_pct"],
            "crises_passed": f"{ev_c['crises_passed']}/{ev_c['crises_total']}",
            "crisis_2022_recovery_days": c2022.get("recovery_days"),
            "crisis_2022_recovery_date": c2022.get("recovery_date"),
            "stress_15x_eval_cagr": ev_s15["eval_2006_2025"]["cagr_252_pct"],
            "stress_lag1_eval_cagr": ev_l1["eval_2006_2025"]["cagr_252_pct"],
            "stress_both_eval_cagr": ev_b["eval_2006_2025"]["cagr_252_pct"],
            "delisting_events": tel_c["delisting_events_count"],
            "verdict": verdict,
        }
        table_rows.append(row)
        details_by_id[cfg.candidate_id] = {
            "checks": vs_info["checks"],
            "pnl_attribution_krw": tel_c["pnl_attribution_krw"],
            "pnl_attribution_check_diff_krw": tel_c["pnl_attribution_check_diff_krw"],
            "capacity": tel_c["capacity"],
            "crises": ev_c["crises"],
        }
        print(
            f"  {cfg.candidate_id}: eval={e['cagr_252_pct']:.2f}% ({vs_info['eval_cagr_delta_pp']:+.4f}%p), "
            f"vol={e['ann_vol_pct']:.2f}%, sh={e['sharpe']:.3f}, mdd={e['mdd_pct']:.2f}%, "
            f"wins={vs_info['wins_out_of_20']}/20, crises={row['crises_passed']}, 2026={row['ytd_2026_pct']:+.2f}%, "
            f"s15={row['stress_15x_eval_cagr']:.2f}%, both={row['stress_both_eval_cagr']:.2f}% => {verdict}"
        )

    pd.DataFrame(table_rows).to_csv(OUT_DIR / "experiments_abc_comparison.csv", index=False)

    print("[5/6] Running Corrected Week 6 Replay (exact W5 targets, execution_logs, independent broker, fault injection, day-11 rollback)...")
    dates_60 = list(ma_dates[-60:])
    price_lookup: Dict[str, Dict[str, float]] = {}
    fx_lookup: Dict[str, Dict[str, float]] = {}
    asset_meta: Dict[str, Dict[str, Any]] = {}
    ma_cols = list(bt_ref._active_markets())
    ma_loc_mat = bt_ref._local_price_matrix if bt_ref._local_price_matrix is not None else bt_ref._price_matrix
    fx_arr_usd = bt_ref._ext_macro_arrays.get("usdkrw") if bt_ref._ext_macro_arrays else None
    stk_fx_mat = panel.get_fx_rate_matrix(base_currency="KRW") if panel.fx_matrix is not None else None

    for m in ma_cols:
        ccy_m = MARKET_CURRENCY_MAP.get(m, "USD")
        sl = asset_to_sleeve(m)
        asset_meta[m] = {
            "market": m, "currency": ccy_m, "sector": sl,
            "asset_class": sl, "is_safe_haven": sl in ("RATES_SHORT", "RATES_LONG", "RATES_TIPS", "GOLD_METALS", "FX_USD", "COMMODITY"),
        }
    for s in stk_syms:
        ccy_s = panel.get_symbol_currency(s)
        asset_meta[s] = {
            "market": panel.market_map.get(s, "SP500"), "currency": ccy_s,
            "sector": panel.sector_map.get(s, "Unknown"), "asset_class": "EQUITY", "is_safe_haven": False,
        }

    for dt in dates_60:
        ds = dt.strftime("%Y-%m-%d")
        pos_m = int(np.searchsorted(ma_dates, dt, side="left"))
        usd_krw = float(fx_arr_usd[min(pos_m, len(fx_arr_usd) - 1)]) if fx_arr_usd is not None else 1350.0
        px_d: Dict[str, float] = {}
        fx_d: Dict[str, float] = {"USD": usd_krw, "KRW": 1.0}
        for m in ma_cols:
            if m in ma_loc_mat.columns and dt in ma_loc_mat.index:
                v = float(ma_loc_mat.at[dt, m])
                if np.isfinite(v) and v > 0:
                    px_d[m] = v
            fx_d[m] = 1.0 if MARKET_CURRENCY_MAP.get(m, "USD") == "KRW" else usd_krw
        for s in stk_syms:
            if s in close_local_df.columns and dt in close_local_df.index:
                v = float(close_local_df.at[dt, s])
                if np.isfinite(v) and v > 0:
                    px_d[s] = v
            if panel.get_symbol_currency(s) == "KRW":
                fx_d[s] = 1.0
            elif stk_fx_mat is not None and s in stk_fx_mat.columns and dt in stk_fx_mat.index and np.isfinite(float(stk_fx_mat.at[dt, s])):
                fx_d[s] = float(stk_fx_mat.at[dt, s])
            else:
                fx_d[s] = usd_krw
        price_lookup[ds] = px_d
        fx_lookup[ds] = fx_d

    cfg_cand = next(c for c in configs if c.candidate_id == "EXP_A_11_NODELAY_50")
    w6_base = replay_saved_targets_60d(
        label="BASE_W6", cfg=cfg_base, saved_targets_by_date=saved_targets_by_id["EXP_A_00_BASE"],
        dates_window=dates_60, price_lookup=price_lookup, fx_lookup=fx_lookup, asset_meta=asset_meta,
        db_path=OUT_DIR / "w6_base_oms.db",
    )
    w6_cand = replay_saved_targets_60d(
        label="CAND_W6", cfg=cfg_cand, saved_targets_by_date=saved_targets_by_id["EXP_A_11_NODELAY_50"],
        dates_window=dates_60, price_lookup=price_lookup, fx_lookup=fx_lookup, asset_meta=asset_meta,
        db_path=OUT_DIR / "w6_cand_oms.db",
    )
    w6_fault_rb = replay_saved_targets_60d(
        label="CAND_DAY11_RB", cfg=cfg_cand, saved_targets_by_date=saved_targets_by_id["EXP_A_11_NODELAY_50"],
        dates_window=dates_60[:15], price_lookup=price_lookup, fx_lookup=fx_lookup, asset_meta=asset_meta,
        db_path=OUT_DIR / "w6_rollback_oms.db", inject_fault_on_day=10,
        fallback_targets_by_date=saved_targets_by_id["EXP_A_00_BASE"],
    )
    # Confirm day-10 candidate NAV was PRESERVED (never overwritten with baseline!)
    day10_preserved = bool(abs(w6_fault_rb["day10_nav_before_fault_krw"] - w6_cand["daily_rows"][9]["broker_nav_krw"]) < 1e-4)
    fault_tests = run_fault_injection_checks(OUT_DIR)

    # Save reconciliation CSV
    w6_rows_csv = []
    for rb, rc in zip(w6_base["daily_rows"], w6_cand["daily_rows"]):
        w6_rows_csv.append({
            "date": rb["date"],
            "base_nav_krw": rb["broker_nav_krw"],
            "base_cash_krw": rb["broker_cash_krw"],
            "base_roll5_l1_te": rb["rolling_5d_l1_te"],
            "base_diff_krw": rb["unexplained_diff_krw"],
            "cand_nav_krw": rc["broker_nav_krw"],
            "cand_cash_krw": rc["broker_cash_krw"],
            "cand_roll5_l1_te": rc["rolling_5d_l1_te"],
            "cand_diff_krw": rc["unexplained_diff_krw"],
        })
    pd.DataFrame(w6_rows_csv).to_csv(OUT_DIR / "w6_daily_reconciliation_v2.csv", index=False)

    print("[6/6] Saving full report JSON, provenance, purge diagnostics, and funnel...")
    provenance = build_strategy_provenance_table(
        factor_valid_rates=wf_res["factor_valid_rates"],
    )
    final_report = {
        "manifest": manifest,
        "w3_vs_w5_reconciliation": w3_w5_diff,
        "fx_missing_days_by_ccy": stock_arrays["fx_missing_days_by_ccy"],
        "market_funnel": _summarize_market_funnel(panel),
        "purge_20_trading_days_diag": wf_res["wf_diag"],
        "strategy_provenance_44": provenance,
        "top_held_stocks_exp_a_11": sorted(held_counts_cand.items(), key=lambda x: -x[1])[:15],
        "comparison_table": table_rows,
        "details_by_candidate": details_by_id,
        "week6_replay": {
            "window": f"{dates_60[0].date()} ~ {dates_60[-1].date()}",
            "base": {k: v for k, v in w6_base.items() if k != "daily_rows"},
            "cand": {k: v for k, v in w6_cand.items() if k != "daily_rows"},
            "day11_fault_rollback": {
                "day10_candidate_nav_preserved": day10_preserved,
                "day10_nav_before_fault_krw": w6_fault_rb["day10_nav_before_fault_krw"],
                "day10_nav_cand_ref_krw": w6_cand["daily_rows"][9]["broker_nav_krw"],
                "day11_cancelled_pending": w6_fault_rb["day11_cancelled_pending"],
            },
            "fault_injection_checks": fault_tests,
        },
        "elapsed_sec": round(time.perf_counter() - t0, 1),
    }
    (OUT_DIR / "return_improvement_v2_report.json").write_text(json.dumps(final_report, indent=2) + "\n", encoding="utf-8")
    print(
        f"DONE in {final_report['elapsed_sec']:.1f}s! "
        f"W6 BASE fills={w6_base['execution_logs_rows']} diff={w6_base['max_unexplained_diff_krw']} | "
        f"CAND fills={w6_cand['execution_logs_rows']} diff={w6_cand['max_unexplained_diff_krw']} | "
        f"day10_preserved={day10_preserved} | all_faults_caught={fault_tests['all_faults_caught']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
