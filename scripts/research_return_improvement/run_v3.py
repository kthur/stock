"""End-to-end V3 reproducible runner: staged P0-2/P0-3 fixes, P1 E1-E7, P2 44-strategy probe, and W6 A00/A11/C replay."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import warnings
from datetime import datetime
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

from scripts.research_return_improvement.alpha_cache import patch_backtester_alpha_with_cache
from scripts.research_return_improvement.config import (
    CORE_5,
    ExperimentConfig,
    build_strategy_provenance_table,
    capture_run_manifest,
)
from scripts.research_return_improvement.eval_utils import compute_window_metrics, evaluate_simulation
from scripts.research_return_improvement.instrument_map import build_instrument_map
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
    CANONICAL_37_COLUMNS,
    COL_TO_STRATEGY_MAP,
    HistoricalStockUniverseBacktester,
    compute_cross_sectional_factor_scores,
)
from src.backtest.historical_stock_universe_pipeline import (
    HistoricalStockUniversePipeline,
    MultiStockPanel,
)
from src.backtest.multi_asset_engine import asset_to_sleeve
from src.execution.oms_safety_gates import OMSSafetyGatekeeper


class _LazyAlphaResolverV3:
    """Strictly causal alpha cache resolver tracking per-strategy non-zero weight events."""

    def __init__(
        self,
        panel: Any,
        bt_stock: HistoricalStockUniverseBacktester,
        factor_cache: Dict[str, pd.DataFrame],
        wf_schedule: Optional[Dict[int, Set[str]]] = None,
        *,
        tilts: Optional[Dict[Tuple[int, str, str], Dict[str, float]]] = None,
    ) -> None:
        self.panel = panel
        self.bt_stock = bt_stock
        self.factor_cache = factor_cache
        self.wf_schedule = wf_schedule
        self._patched_by_drops: Dict[Tuple[str, ...], HistoricalStockUniverseBacktester] = {}
        self._alpha_cache: Dict[Tuple[str, str], Dict[str, float]] = {}
        self.tilts = tilts
        self.record_signals = False
        self.signal_keys: Set[Tuple[str, str]] = set()
        self.weight_audit: Dict[Tuple[str, str], Set[str]] = {}

    @property
    def nonzero_weight_counts(self) -> Dict[str, int]:
        return {name: sum(name in self.weight_audit.get(k, set()) for k in self.signal_keys)
                for name in COL_TO_STRATEGY_MAP.values()}

    def warm(self, dates_needed: List[pd.Timestamp], regime_by_date: Dict[pd.Timestamp, str]) -> None:
        for dt in dates_needed:
            self.get(dt, regime_by_date.get(dt, "BULL_LOW_VOL"))

    def get(self, dt: pd.Timestamp, regime: str) -> Dict[str, float]:
        dt_ts = pd.Timestamp(dt)
        d_str = dt_ts.strftime("%Y-%m-%d")
        key = (d_str, str(regime))
        # Record actual C decisions (including cache hits), never warm-up or stress runs.
        if self.record_signals and 2006 <= dt_ts.year <= 2025:
            self.signal_keys.add(key)
        if key in self._alpha_cache:
            return self._alpha_cache[key]

        drops = self.wf_schedule.get(int(dt_ts.year), set()) if self.wf_schedule is not None else set()
        d_key = tuple(sorted(drops))
        if d_key not in self._patched_by_drops:
            bt_tmp = HistoricalStockUniverseBacktester(
                pipeline=self.bt_stock.pipeline, start_date="1996-01-01", end_date="2026-08-31",
                rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
                markets=list(CORE_5), symbols_per_market=35,
                enable_multi_asset_portable_alpha=False,
            )
            bt_tmp._panel = self.panel
            patch_backtester_alpha_with_cache(
                bt_tmp, self.factor_cache, drop_strategies=drops, tilts=self.tilts,
                weight_audit=self.weight_audit,
            )
            self._patched_by_drops[d_key] = bt_tmp

        scores = self._patched_by_drops[d_key].compute_alpha_scores(dt_ts, regime, panel=self.panel)
        self._alpha_cache[key] = scores
        return scores


def _run_lookahead_perturbation_probe(panel: MultiStockPanel, probe_date: pd.Timestamp) -> Dict[str, str]:
    """Perturbs ALL prices strictly AFTER probe_date and checks each factor stays unchanged."""
    syms = panel.get_active_symbols(probe_date)
    if not syms:
        return {}
    base_df = compute_cross_sectional_factor_scores(panel, probe_date, symbols=syms, target_horizon=None, horizon_weights=None)
    if base_df is None or base_df.empty:
        return {}

    # Deep-copy price frames with future dates (> probe_date) heavily perturbed (x10 / +50%)
    pert_tensor: Dict[str, pd.DataFrame] = {}
    for sym, df in panel.price_tensor.items():
        d_copy = df.copy()
        fut_mask = d_copy.index > probe_date
        if fut_mask.any():
            for col in ("open", "high", "low", "close"):
                if col in d_copy.columns:
                    d_copy.loc[fut_mask, col] = pd.to_numeric(d_copy.loc[fut_mask, col], errors="coerce") * 10.0
            if "volume" in d_copy.columns:
                d_copy.loc[fut_mask, "volume"] = pd.to_numeric(d_copy.loc[fut_mask, "volume"], errors="coerce") * 5.0
        pert_tensor[sym] = d_copy

    pert_panel = MultiStockPanel(
        dates=panel.dates,
        symbols=panel.symbols,
        price_tensor=pert_tensor,
        adv_matrix=panel.adv_matrix,
        sector_map=panel.sector_map,
        market_map=panel.market_map,
        fundamentals_panel=panel.fundamentals_panel,
        delisting_registry=panel.delisting_registry,
        fx_matrix=panel.fx_matrix,
        currency_map=panel.currency_map,
    )
    pert_df = compute_cross_sectional_factor_scores(pert_panel, probe_date, symbols=syms, target_horizon=None, horizon_weights=None)
    statuses: Dict[str, str] = {}
    if pert_df is None or pert_df.empty:
        return statuses
    base_i = base_df.set_index("symbol")
    pert_i = pert_df.set_index("symbol")
    if not base_i.index.is_unique or not pert_i.index.is_unique or set(base_i.index) != set(pert_i.index):
        return {key: "FAIL(symbol_set)" for key in COL_TO_STRATEGY_MAP.values()}
    pert_i = pert_i.reindex(base_i.index)
    for col in CANONICAL_37_COLUMNS:
        if col not in base_i.columns or col not in pert_i.columns:
            continue
        sk = COL_TO_STRATEGY_MAP.get(col, col.replace("_score", ""))
        a = pd.to_numeric(base_i[col], errors="coerce").to_numpy(dtype=np.float64)
        b = pd.to_numeric(pert_i[col], errors="coerce").to_numpy(dtype=np.float64)
        na_same = np.array_equal(np.isnan(a), np.isnan(b))
        both_ok = np.isfinite(a) & np.isfinite(b)
        max_d = float(np.max(np.abs(a[both_ok] - b[both_ok]))) if both_ok.any() else 0.0
        if not na_same or np.isinf(a).any() or np.isinf(b).any() or max_d > 1e-10:
            statuses[sk] = f"FAIL(max_diff={max_d:.2e})"
        elif not any((df.index > probe_date).any() for df in panel.price_tensor.values()):
            statuses[sk] = "NO_FUTURE_DATA"
        elif both_ok.sum() < 2 or np.ptp(a[both_ok]) <= 1e-10:
            statuses[sk] = "NO_VARIATION"
        else:
            statuses[sk] = "PASS"
    return statuses


def _slice_cagr(dates: pd.DatetimeIndex, rets: pd.Series, s: str, e: str) -> Optional[float]:
    m = (dates >= pd.Timestamp(s)) & (dates <= pd.Timestamp(e))
    sub = rets.loc[m]
    if len(sub) < 5:
        return None
    return compute_window_metrics(sub.index, sub.to_numpy(dtype=np.float64)).get("cagr_252_pct")


def _with_stress(cfg: ExperimentConfig, *, fric_mult: float = 1.0, extra_lag: int = 0) -> ExperimentConfig:
    kw = cfg.to_dict()
    kw["eligible_buckets"] = tuple(kw["eligible_buckets"])
    kw["total_friction_multiplier"] = fric_mult
    kw["extra_exec_lag_bars"] = extra_lag
    return ExperimentConfig(**kw)


def _with_override(cfg: ExperimentConfig, **overrides: Any) -> ExperimentConfig:
    kw = cfg.to_dict()
    kw["eligible_buckets"] = tuple(kw["eligible_buckets"])
    kw.update(overrides)
    return ExperimentConfig(**kw)


def _build_sub_period_pnl_diff(pnl_cand: List[Dict[str, Any]], pnl_base: List[Dict[str, Any]], s: str, e: str) -> Dict[str, Any]:
    dc = pd.DataFrame(pnl_cand).set_index("date")
    db = pd.DataFrame(pnl_base).set_index("date")
    idx = [d for d in dc.index if s <= d <= e and d in db.index]
    if not idx:
        return {}
    c0 = float(dc.loc[idx[0], "eq_open"])
    b0 = float(db.loc[idx[0], "eq_open"])
    cols = ("ma_ret", "stk_ret", "fx_hedge_ret", "cash_ret", "borrow_drag", "friction_drag", "delist_drag")
    out: Dict[str, Any] = {"window": f"{s}~{e}"}
    tot = 0.0
    for col in cols:
        vc = float((dc.loc[idx, "eq_open"] * dc.loc[idx, col]).sum()) / max(1.0, c0) * 100.0
        vb = float((db.loc[idx, "eq_open"] * db.loc[idx, col]).sum()) / max(1.0, b0) * 100.0
        diff = vc - vb
        out[col] = round(diff, 4)
        tot += diff
    out["sum_diff_pp"] = round(tot, 4)
    return out


def _effective_n_from_counts(held_counts: Dict[str, int]) -> float:
    vals = np.array([float(v) for v in held_counts.values() if v > 0], dtype=np.float64)
    if vals.size == 0:
        return 0.0
    w = vals / np.sum(vals)
    return float(1.0 / np.sum(w * w))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default=datetime.now().strftime("%Y%m%d_%H%M%S"))
    args = parser.parse_args()

    t0 = time.perf_counter()
    # Non-destructive versioned output directory (preserves scratch/return_improvement_v2/!)
    out_dir = ROOT / "scratch" / "return_improvement_v3" / str(args.run_id)
    if Path(args.run_id).name != args.run_id or args.run_id in {"", ".", ".."}:
        parser.error("Use a new run name without directory components")
    out_dir.mkdir(parents=True, exist_ok=False)
    print(f"=== V3 Full Verification Run -> {out_dir} ===")

    print("[1/8] Checking synthetic rows & loading cached 46-asset + 76-stock panels...")
    pipe_ma = HistoricalDataPipeline(use_cache=True, auto_download=False)
    synth_ma_pre = pipe_ma.get_synthetic_row_count() if hasattr(pipe_ma, "get_synthetic_row_count") else 0
    stock_pipe = HistoricalStockUniversePipeline(
        indicators_db_path=ROOT / "scratch" / "recovery-sp500-indicators.db",
        cache_dir=ROOT / "data" / "cache" / "stock_universe_30yr",
        use_cache=True,
        strict_pit=True,
    )
    synth_stk_pre = stock_pipe.get_synthetic_row_count() if hasattr(stock_pipe, "get_synthetic_row_count") else 0
    panel = stock_pipe.load_30year_stock_universe_panel(
        start_date="1996-01-01", end_date="2026-08-31", markets=list(CORE_5), symbols_per_market=35,
    )
    synth_ma_post = pipe_ma.get_synthetic_row_count()
    synth_stk_post = stock_pipe.get_synthetic_row_count()
    assert synth_ma_pre == 0 and synth_stk_pre == 0 and synth_ma_post == 0 and synth_stk_post == 0

    bt_stock = HistoricalStockUniverseBacktester(
        pipeline=stock_pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
        markets=list(CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
    )
    bt_stock._panel = panel

    bt_ref = Historical30YrBacktester(data_pipeline=pipe_ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    bt_ref.load_data()
    synth_ma_post = pipe_ma.get_synthetic_row_count()
    if synth_ma_post:
        raise ValueError("Synthetic multi-asset input")
    bt_ref._refresh_np_cache()
    ma_dates = bt_ref._aligned_dates
    ma_cols = list(bt_ref._active_markets())

    stock_arrays_v2 = build_stock_panel_calendar_and_delisting_arrays(
        panel, ma_dates, base_currency="KRW", use_raw_observations=False, use_unified_delisting=False,
    )
    stock_arrays_v3 = build_stock_panel_calendar_and_delisting_arrays(
        panel, ma_dates, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
    )
    stk_syms = stock_arrays_v3["symbols"]
    close_local_df = panel.get_close_matrix()[stk_syms]
    stock_vols_df = close_local_df.pct_change(fill_method=None).rolling(20, min_periods=5).std().mul(np.sqrt(252.0)).shift(1).reindex(ma_dates).fillna(0.25)

    # Raw observation audit (§5.2)
    raw_active_v2 = int(np.sum(stock_arrays_v2["status_mat"] == 0))
    raw_active_v3 = int(np.sum(stock_arrays_v3["status_mat"] == 0))
    raw_obs_audit = {
        "v2_active_cells": raw_active_v2,
        "v3_raw_positive_active_cells": raw_active_v3,
        "ffill_non_raw_cells_removed": raw_active_v2 - raw_active_v3,
        "v2_hist_ge252_but_v3_raw_lt252": int(np.sum(
            (stock_arrays_v2["status_mat"] == 0)
            & (stock_arrays_v2["history_bars_mat"] >= 252)
            & (stock_arrays_v3["history_bars_mat"] < 252)
        )),
    }
    print(f"  Raw obs audit: {raw_obs_audit}")

    rebal_4q_dates: List[pd.Timestamp] = []
    regime_by_date: Dict[pd.Timestamp, str] = {}
    last_b = -999
    for i in range(1, len(ma_dates)):
        if (last_b < 0 and i >= 20) or (last_b >= 0 and i - last_b >= 12):
            dt = ma_dates[i]
            reg, _, _ = bt_ref.classify_2d_regime(dt)
            rebal_4q_dates.append(dt)
            regime_by_date[dt] = reg
            last_b = i

    print("[2/8] Building purged walk-forward schedule & warming factor cache...")
    stk_rebal_dates = [panel.dates[k] for k in range(25, len(panel.dates), 10)]
    factor_cache: Dict[str, pd.DataFrame] = {}
    wf_res = build_causal_wf_pruning_schedule_purged20(panel, stk_rebal_dates, factor_cache, eval_calendar=ma_dates)
    res_wf = _LazyAlphaResolverV3(panel, bt_stock, factor_cache, wf_schedule=wf_res["wf_schedule"])
    res_wf.warm(rebal_4q_dates, regime_by_date)

    print("[3/8] Running future-perturbation lookahead probe across computable strategies...")
    probe_dt = ma_dates[min(len(ma_dates) - 200, int(len(ma_dates) * 0.85))]
    lookahead_statuses = _run_lookahead_perturbation_probe(panel, probe_dt)
    la_pass = sum(1 for v in lookahead_statuses.values() if v == "PASS")
    la_fail = sum(1 for v in lookahead_statuses.values() if v.startswith("FAIL"))
    print(f"  Lookahead probe on {probe_dt.date()}: PASS={la_pass}, FAIL={la_fail}, TOTAL={len(lookahead_statuses)}")

    print("[4/8] Running staged ablation (V2 -> open gap -> raw obs -> lock -> delist/NAV -> per-order friction)...")
    v2_cfgs = make_experiment_configs(v3_fixes=False)
    v3_cfgs = make_experiment_configs(v3_fixes=True)
    v2_map = {c.candidate_id: c for c in v2_cfgs}
    v3_map = {c.candidate_id: c for c in v3_cfgs}

    stages = [
        ("S0_V2_REPRO", {}, stock_arrays_v2),
        ("S1_OPEN_GAP_ONLY", {"use_open_gap_timing": True}, stock_arrays_v3),
        ("S2_PLUS_RAW_OBS", {"use_open_gap_timing": True, "use_raw_tradable_and_history": True}, stock_arrays_v3),
        ("S3_PLUS_LOCK_UNTRADABLE", {"use_open_gap_timing": True, "use_raw_tradable_and_history": True, "lock_untradable_holdings": True}, stock_arrays_v3),
        ("S4_PLUS_DELIST_NAV", {"use_open_gap_timing": True, "use_raw_tradable_and_history": True, "lock_untradable_holdings": True, "use_unified_delisting_and_nav": True}, stock_arrays_v3),
        ("S5_V3_ALL_FIXES", {"use_open_gap_timing": True, "use_raw_tradable_and_history": True, "lock_untradable_holdings": True, "use_unified_delisting_and_nav": True, "use_per_order_post_scale_friction": True}, stock_arrays_v3),
    ]
    staged_rows: List[Dict[str, Any]] = []
    for cid in ("EXP_A_00_BASE", "EXP_A_11_NODELAY_50", "EXP_C_NO_REDISTRIB_INCOMPLETE"):
        ar = None if cid == "EXP_A_00_BASE" else res_wf
        ref_res = None
        ref_cagr = None
        for st_name, st_kw, st_arr in stages:
            st_cfg = _with_override(v2_map[cid], **st_kw)
            res_s, tel_s = run_unified_experiment(st_cfg, pipe_ma, panel, bt_stock, st_arr, stock_vols_df, ar)
            ev_s = evaluate_simulation(res_s, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
            c_ev = ev_s["eval_2006_2025"]["cagr_252_pct_raw"]
            div_info = find_first_diverging_date(ref_res, res_s) if ref_res is not None else {"first_date": None, "diff_bps_on_first": 0.0}
            if ref_res is None:
                ref_res = res_s
                ref_cagr = c_ev
            staged_rows.append({
                "candidate_id": cid,
                "stage": st_name,
                "eval_cagr_252_pct": round(c_ev, 4),
                "delta_vs_v2_pp": round(c_ev - ref_cagr, 4),
                "eval_sharpe": ev_s["eval_2006_2025"]["sharpe"],
                "eval_mdd_pct": ev_s["eval_2006_2025"]["mdd_pct"],
                "eval_vol_pct": ev_s["eval_2006_2025"]["ann_vol_pct"],
                "ytd_2026_pct": ev_s["ytd_2026"]["total_net_return_pct"],
                "first_diff_vs_v2": div_info.get("first_date"),
                "first_diff_bps": div_info.get("diff_bps_on_first"),
                "stock_fill_rate": tel_s["capacity"].get("stock_fill_rate"),
            })
            print(f"  {cid} | {st_name}: eval={c_ev:.4f}% (Δv2={c_ev - ref_cagr:+.4f}%p) first={div_info.get('first_date')}")
    pd.DataFrame(staged_rows).to_csv(out_dir / "staged_diff.csv", index=False)

    print("[5/8] Running full V3 baseline comparison (A00, A10, A01, A11, B, C) + stresses...")
    cfg_base = v3_map["EXP_A_00_BASE"]
    res_base, tel_base = run_unified_experiment(
        cfg_base, pipe_ma, panel, bt_stock, stock_arrays_v3, stock_vols_df, None,
        capture_daily_targets=True, capture_pnl_series=True,
    )
    ev_base = evaluate_simulation(res_base, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    ev_base_s15 = evaluate_simulation(run_unified_experiment(_with_stress(cfg_base, fric_mult=1.5), pipe_ma, panel, bt_stock, stock_arrays_v3, stock_vols_df, None)[0], crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    ev_base_l1 = evaluate_simulation(run_unified_experiment(_with_stress(cfg_base, extra_lag=1), pipe_ma, panel, bt_stock, stock_arrays_v3, stock_vols_df, None)[0], crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    ev_base_b = evaluate_simulation(run_unified_experiment(_with_stress(cfg_base, fric_mult=1.5, extra_lag=1), pipe_ma, panel, bt_stock, stock_arrays_v3, stock_vols_df, None)[0], crisis_policy=DEFAULT_4Q_CRISIS_POLICY)

    comp_rows: List[Dict[str, Any]] = []
    saved_targets: Dict[str, Dict[str, Dict[str, float]]] = {"EXP_A_00_BASE": tel_base["daily_targets_saved"]}
    daily_nav_map: Dict[str, pd.Series] = {"EXP_A_00_BASE": res_base.equity_curve}
    pnl_attr_rows: List[Dict[str, Any]] = []
    sub_events_c: List[Dict[str, Any]] = []
    ev_by_id: Dict[str, Dict[str, Any]] = {"EXP_A_00_BASE": ev_base}
    res_by_id: Dict[str, Any] = {"EXP_A_00_BASE": res_base}

    for cfg in v3_cfgs:
        cid = cfg.candidate_id
        ar = None if cfg.substitution_fraction <= 1e-6 else res_wf
        if cid == "EXP_A_00_BASE":
            res_c, tel_c, ev_c = res_base, tel_base, ev_base
            ev_s15, ev_l1, ev_b = ev_base_s15, ev_base_l1, ev_base_b
            verdict = "BASELINE"
            vs_info = {"eval_cagr_delta_pp": 0.0, "wins_out_of_20": 0, "checks": {}}
        else:
            cap_tgt = cid in ("EXP_A_11_NODELAY_50", "EXP_C_NO_REDISTRIB_INCOMPLETE")
            res_wf.record_signals = cid == "EXP_C_NO_REDISTRIB_INCOMPLETE"
            res_c, tel_c = run_unified_experiment(
                cfg, pipe_ma, panel, bt_stock, stock_arrays_v3, stock_vols_df, ar,
                capture_daily_targets=cap_tgt,
                capture_substitution_ledger=(cid == "EXP_C_NO_REDISTRIB_INCOMPLETE"),
                capture_risk_down_events=(cid == "EXP_C_NO_REDISTRIB_INCOMPLETE"),
                capture_pnl_series=(cid in ("EXP_A_11_NODELAY_50", "EXP_C_NO_REDISTRIB_INCOMPLETE")),
            )
            res_wf.record_signals = False
            if tel_c.get("daily_targets_saved") is not None:
                saved_targets[cid] = tel_c["daily_targets_saved"]
            if tel_c.get("substitution_events") is not None:
                sub_events_c = tel_c["substitution_events"]
            daily_nav_map[cid] = res_c.equity_curve
            ev_s15 = evaluate_simulation(run_unified_experiment(_with_stress(cfg, fric_mult=1.5), pipe_ma, panel, bt_stock, stock_arrays_v3, stock_vols_df, ar)[0], baseline_eval=ev_base_s15, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
            ev_l1 = evaluate_simulation(run_unified_experiment(_with_stress(cfg, extra_lag=1), pipe_ma, panel, bt_stock, stock_arrays_v3, stock_vols_df, ar)[0], baseline_eval=ev_base_l1, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
            ev_b = evaluate_simulation(run_unified_experiment(_with_stress(cfg, fric_mult=1.5, extra_lag=1), pipe_ma, panel, bt_stock, stock_arrays_v3, stock_vols_df, ar)[0], baseline_eval=ev_base_b, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
            ev_c = evaluate_simulation(
                res_c, baseline_eval=ev_base, stress_15x_eval=ev_s15, stress_lag1_eval=ev_l1, stress_both_eval=ev_b,
                base_stress_15x=ev_base_s15, base_stress_lag1=ev_base_l1, base_stress_both=ev_base_b,
                crisis_policy=DEFAULT_4Q_CRISIS_POLICY,
            )
            ev_by_id[cid] = ev_c
            res_by_id[cid] = res_c
            vs_info = ev_c["vs_baseline"]
            verdict = "PASS_SHADOW_CANDIDATE" if vs_info["checks"]["full_section4_pass"] else "REJECT"

            if cid in ("EXP_A_11_NODELAY_50", "EXP_C_NO_REDISTRIB_INCOMPLETE") and tel_c.get("daily_pnl_rows"):
                for s_w, e_w in (("2021-01-01", "2025-12-31"), ("2023-01-01", "2025-12-31"), ("2025-01-01", "2025-12-31"), ("2026-01-01", "2026-08-31"), ("2026-04-01", "2026-06-30")):
                    row_pa = _build_sub_period_pnl_diff(tel_c["daily_pnl_rows"], tel_base["daily_pnl_rows"], s_w, e_w)
                    if row_pa:
                        row_pa["comparison"] = f"{cid} - A00"
                        pnl_attr_rows.append(row_pa)

        e = ev_c["eval_2006_2025"]
        f = ev_c["full"]
        c2022 = next((r for r in ev_c["crises"] if r["crisis_id"] == "2022_INFLATION_RATE_HIKE"), {})
        ret_s = res_c.daily_returns
        comp_rows.append({
            "candidate_id": cid,
            "config_hash": cfg.config_hash(),
            "avg_stock_weight": tel_c["avg_stock_weight_sum"],
            "eval_cagr_252_pct": e["cagr_252_pct"],
            "eval_delta_pp": vs_info["eval_cagr_delta_pp"],
            "eval_sharpe": e["sharpe"],
            "eval_mdd_pct": e["mdd_pct"],
            "eval_vol_pct": e["ann_vol_pct"],
            "wins_of_20": vs_info["wins_out_of_20"],
            "cagr_2006_2010": _slice_cagr(ret_s.index, ret_s, "2006-01-01", "2010-12-31"),
            "cagr_2011_2015": _slice_cagr(ret_s.index, ret_s, "2011-01-01", "2015-12-31"),
            "cagr_2016_2020": _slice_cagr(ret_s.index, ret_s, "2016-01-01", "2020-12-31"),
            "cagr_2021_2025": _slice_cagr(ret_s.index, ret_s, "2021-01-01", "2025-12-31"),
            "ytd_2026_pct": ev_c["ytd_2026"]["total_net_return_pct"],
            "full_cagr_252_pct": f["cagr_252_pct"],
            "full_ann_turnover": f["ann_turnover"],
            "full_friction_bps": f["friction_bps"],
            "crises_passed": f"{ev_c['crises_passed']}/{ev_c['crises_total']}",
            "crisis_2022_recovery_days": c2022.get("recovery_days"),
            "stress_15x_eval_cagr": ev_s15["eval_2006_2025"]["cagr_252_pct"],
            "stress_lag1_eval_cagr": ev_l1["eval_2006_2025"]["cagr_252_pct"],
            "stress_both_eval_cagr": ev_b["eval_2006_2025"]["cagr_252_pct"],
            "stock_fill_rate": tel_c["capacity"].get("stock_fill_rate"),
            "unfilled_buy_krw": tel_c["capacity"].get("unfilled_buy_notional_krw"),
            "unfilled_sell_krw": tel_c["capacity"].get("unfilled_sell_notional_krw"),
            "pnl_check_diff_krw": tel_c["pnl_attribution_check_diff_krw"],
            "verdict": verdict,
        })
        print(f"  V3 {cid}: eval={e['cagr_252_pct']:.4f}% ({vs_info['eval_cagr_delta_pp']:+.4f}%p) sh={e['sharpe']:.4f} mdd={e['mdd_pct']:.2f}% vol={e['ann_vol_pct']:.2f}% wins={vs_info['wins_out_of_20']}/20 2026={ev_c['ytd_2026']['total_net_return_pct']:+.2f}% => {verdict}")

    pd.DataFrame(comp_rows).to_csv(out_dir / "comparison.csv", index=False)
    pd.DataFrame(daily_nav_map).to_csv(out_dir / "daily_nav.csv")
    pd.DataFrame(pnl_attr_rows).to_csv(out_dir / "pnl_attribution_v3.csv", index=False)
    (out_dir / "targets.json").write_text(json.dumps(saved_targets, indent=1), encoding="utf-8")

    # Bucket-level substitution PnL ledger (§3.3 / E1)
    if sub_events_c:
        sdf = pd.DataFrame(sub_events_c)
        sdf.to_csv(out_dir / "substitution_pnl_events.csv", index=False)
        sub_agg = sdf.groupby("bucket", as_index=False).agg(
            episodes=("bucket", "count"),
            avg_basket_ret_pct=("basket_ret_pct", "mean"),
            avg_etf_ret_pct=("etf_ret_pct", "mean"),
            avg_net_excess_pct=("net_excess_pct", "mean"),
            total_net_excess_krw=("net_excess_krw", "sum"),
        )
        sub_agg.to_csv(out_dir / "substitution_pnl.csv", index=False)

    print("[6/8] Running P1 Experiments (E1..E7) on V3 baseline...")
    cfg_c = v3_map["EXP_C_NO_REDISTRIB_INCOMPLETE"]
    cfg_a10 = v3_map["EXP_A_10_NODELAY_0"]
    p1_specs: List[Tuple[str, str, ExperimentConfig, Optional[Any]]] = [
        # E1: bucket scope (against A10 no-delay base)
        ("E1", "E1_NONE", _with_override(cfg_c, candidate_id="E1_NONE", e1_bucket_mode="NONE", substitution_fraction=0.0), None),
        ("E1", "E1_CORE_5_ONLY", _with_override(cfg_c, candidate_id="E1_CORE_5_ONLY", e1_bucket_mode="CORE_5"), res_wf),
        ("E1", "E1_SECTORS_6_ONLY", _with_override(cfg_c, candidate_id="E1_SECTORS_6_ONLY", e1_bucket_mode="SECTORS_6"), res_wf),
        ("E1", "E1_BOTH", _with_override(cfg_c, candidate_id="E1_BOTH", e1_bucket_mode="BOTH"), res_wf),
        # E2: substitution fraction & adaptive confidence
        ("E2", "E2_FIXED_25", _with_override(cfg_c, candidate_id="E2_FIXED_25", substitution_fraction=0.25), res_wf),
        ("E2", "E2_FIXED_50", _with_override(cfg_c, candidate_id="E2_FIXED_50", substitution_fraction=0.50), res_wf),
        ("E2", "E2_ADAPTIVE_50", _with_override(cfg_c, candidate_id="E2_ADAPTIVE_50", substitution_fraction=0.50, e2_adaptive_subst=True), res_wf),
        # E3: replacement hurdles B0/B1/B2
        ("E3", "E3_B0_LEGACY", _with_override(cfg_c, candidate_id="E3_B0_LEGACY", e3_hurdle_mode="B0"), res_wf),
        ("E3", "E3_B1_PAIR_SWAP", _with_override(cfg_c, candidate_id="E3_B1_PAIR_SWAP", e3_hurdle_mode="B1"), res_wf),
        ("E3", "E3_B2_3WAY_NET", _with_override(cfg_c, candidate_id="E3_B2_3WAY_NET", e3_hurdle_mode="B2"), res_wf),
        # E4: stock weighting schemes
        ("E4", "E4_POW15", _with_override(cfg_c, candidate_id="E4_POW15", e4_weight_scheme="POW15"), res_wf),
        ("E4", "E4_LINEAR", _with_override(cfg_c, candidate_id="E4_LINEAR", e4_weight_scheme="LINEAR"), res_wf),
        ("E4", "E4_EQUAL", _with_override(cfg_c, candidate_id="E4_EQUAL", e4_weight_scheme="EQUAL"), res_wf),
        # E5: post-risk-down re-entry speed (on BOTH A10 and C)
        ("E5", "E5_A10_BASE", _with_override(cfg_a10, candidate_id="E5_A10_BASE", e5_reentry_mode="BASE"), None),
        ("E5", "E5_A10_HALF_STEP", _with_override(cfg_a10, candidate_id="E5_A10_HALF_STEP", e5_reentry_mode="HALF_STEP"), None),
        ("E5", "E5_A10_BREADTH_VOL", _with_override(cfg_a10, candidate_id="E5_A10_BREADTH_VOL", e5_reentry_mode="BREADTH_VOL_CONFIRM"), None),
        ("E5", "E5_C_HALF_STEP", _with_override(cfg_c, candidate_id="E5_C_HALF_STEP", e5_reentry_mode="HALF_STEP"), res_wf),
        ("E5", "E5_C_BREADTH_VOL", _with_override(cfg_c, candidate_id="E5_C_BREADTH_VOL", e5_reentry_mode="BREADTH_VOL_CONFIRM"), res_wf),
        # E6: cash / FX hedge / leverage
        ("E6a", "E6A_CASH_ZERO", _with_override(cfg_c, candidate_id="E6A_CASH_ZERO", e6_cash_mode="ZERO"), res_wf),
        ("E6a", "E6A_CASH_DYNAMIC_RF", _with_override(cfg_c, candidate_id="E6A_CASH_DYNAMIC_RF", e6_cash_mode="DYNAMIC_RF"), res_wf),
        ("E6a", "E6A_CASH_SHORT_ETF", _with_override(cfg_c, candidate_id="E6A_CASH_SHORT_ETF", e6_cash_mode="SHORT_ETF_PROXY"), res_wf),
        ("E6b", "E6B_FX_UNHEDGED", _with_override(cfg_c, candidate_id="E6B_FX_UNHEDGED", e6_fx_hedge_mode="UNHEDGED"), res_wf),
        ("E6b", "E6B_FX_FIXED_50", _with_override(cfg_c, candidate_id="E6B_FX_FIXED_50", e6_fx_hedge_mode="FIXED_50"), res_wf),
        ("E6b", "E6B_FX_DYNAMIC", _with_override(cfg_c, candidate_id="E6B_FX_DYNAMIC", e6_fx_hedge_mode="DYNAMIC"), res_wf),
        ("E6c", "E6C_LEV_100", _with_override(cfg_c, candidate_id="E6C_LEV_100", max_gross_leverage=1.00), res_wf),
        ("E6c", "E6C_LEV_145", _with_override(cfg_c, candidate_id="E6C_LEV_145", max_gross_leverage=1.45), res_wf),
        # E7: timing offsets, lag 0/1/2, capital scale
        ("E7", "E7_OFFSET_0", _with_override(cfg_c, candidate_id="E7_OFFSET_0", rebalance_offset_bars=0), res_wf),
        ("E7", "E7_OFFSET_4", _with_override(cfg_c, candidate_id="E7_OFFSET_4", rebalance_offset_bars=4), res_wf),
        ("E7", "E7_OFFSET_8", _with_override(cfg_c, candidate_id="E7_OFFSET_8", rebalance_offset_bars=8), res_wf),
        ("E7", "E7_EXTRA_LAG_0", _with_override(cfg_c, candidate_id="E7_EXTRA_LAG_0", extra_exec_lag_bars=0), res_wf),
        ("E7", "E7_EXTRA_LAG_1", _with_override(cfg_c, candidate_id="E7_EXTRA_LAG_1", extra_exec_lag_bars=1), res_wf),
        ("E7", "E7_EXTRA_LAG_2", _with_override(cfg_c, candidate_id="E7_EXTRA_LAG_2", extra_exec_lag_bars=2), res_wf),
        ("E7", "E7_CAP_10M", _with_override(cfg_c, candidate_id="E7_CAP_10M", initial_capital_krw=10_000_000.0), res_wf),
        ("E7", "E7_CAP_100M", _with_override(cfg_c, candidate_id="E7_CAP_100M", initial_capital_krw=100_000_000.0), res_wf),
        ("E7", "E7_CAP_1B", _with_override(cfg_c, candidate_id="E7_CAP_1B", initial_capital_krw=1_000_000_000.0), res_wf),
    ]
    p1_rows: List[Dict[str, Any]] = []
    ev_a10_ref = ev_by_id["EXP_A_10_NODELAY_0"]
    matched = {(cfg_base.initial_capital_krw, 0, 0): (ev_base, ev_a10_ref)}
    for grp, eid, ecfg, ear in p1_specs:
        r_e, t_e = run_unified_experiment(
            ecfg, pipe_ma, panel, bt_stock, stock_arrays_v3, stock_vols_df, ear,
            capture_risk_down_events=(grp == "E5"),
        )
        # E7 must compare the same capital, trading delay and rebalance grid.
        spec = (ecfg.initial_capital_krw, ecfg.extra_exec_lag_bars, ecfg.rebalance_offset_bars)
        if spec not in matched:
            controls = []
            for ctrl in (cfg_base, cfg_a10):
                aligned = _with_override(ctrl, initial_capital_krw=spec[0], extra_exec_lag_bars=spec[1],
                                         rebalance_offset_bars=spec[2])
                control, _ = run_unified_experiment(
                    aligned, pipe_ma, panel, bt_stock, stock_arrays_v3, stock_vols_df, None,
                )
                controls.append(evaluate_simulation(control, crisis_policy=DEFAULT_4Q_CRISIS_POLICY))
            matched[spec] = (controls[0], controls[1])
        a00, a10 = matched[spec]
        ev_e = evaluate_simulation(r_e, baseline_eval=a00, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
        ee = ev_e["eval_2006_2025"]
        c22 = next((x for x in ev_e["crises"] if x["crisis_id"] == "2022_INFLATION_RATE_HIKE"), {})
        p1_rows.append({
            "group": grp,
            "experiment_id": eid,
            "avg_stock_weight": t_e["avg_stock_weight_sum"],
            "eval_cagr_252_pct": ee["cagr_252_pct"],
            "delta_vs_a00_pp": ev_e["vs_baseline"]["eval_cagr_delta_pp"],
            "delta_vs_a10_pp": round(ee["cagr_252_pct_raw"] - a10["eval_2006_2025"]["cagr_252_pct_raw"], 4),
            "matched_a00_pct": a00["eval_2006_2025"]["cagr_252_pct"],
            "matched_a10_pct": a10["eval_2006_2025"]["cagr_252_pct"],
            "adaptive_observations": sum(t_e["adaptive_observations"].values()),
            "adaptive_full": t_e["adaptive_choices"]["full"],
            "adaptive_half": t_e["adaptive_choices"]["half"],
            "eval_sharpe": ee["sharpe"],
            "eval_mdd_pct": ee["mdd_pct"],
            "eval_vol_pct": ee["ann_vol_pct"],
            "wins_of_20": ev_e["vs_baseline"]["wins_out_of_20"],
            "cagr_2021_2025": _slice_cagr(r_e.daily_returns.index, r_e.daily_returns, "2021-01-01", "2025-12-31"),
            "ytd_2026_pct": ev_e["ytd_2026"]["total_net_return_pct"],
            "crises_passed": f"{ev_e['crises_passed']}/{ev_e['crises_total']}",
            "crisis_2022_recovery_days": c22.get("recovery_days"),
            "effective_n": round(_effective_n_from_counts(t_e["held_sym_counts"]), 2),
            "hurdle_skipped": t_e["capacity"].get("hurdle_skipped_entries"),
            "stock_fill_rate": t_e["capacity"].get("stock_fill_rate"),
            "full_friction_bps": ev_e["full"]["friction_bps"],
        })
        print(f"  [{grp}] {eid}: eval={ee['cagr_252_pct']:.4f}% (ΔA00={ev_e['vs_baseline']['eval_cagr_delta_pp']:+.4f}%p) sh={ee['sharpe']:.4f} mdd={ee['mdd_pct']:.2f}% 2021-25={p1_rows[-1]['cagr_2021_2025']}% 2026={ev_e['ytd_2026']['total_net_return_pct']:+.2f}%")
    pd.DataFrame(p1_rows).to_csv(out_dir / "p1_experiments.csv", index=False)

    print("[7/8] Running W6 60-day Replay for A00, A11, C (instrument map, real ADV, JPY FX, halt & rollback)...")
    dates_60 = list(ma_dates[-60:])
    ma_loc_mat = bt_ref._local_price_matrix if bt_ref._local_price_matrix is not None else bt_ref._price_matrix
    fx_arr_usd = bt_ref._ext_macro_arrays.get("usdkrw") if bt_ref._ext_macro_arrays else None
    fx_arr_usdjpy = bt_ref._ext_macro_arrays.get("usdjpy") if bt_ref._ext_macro_arrays else None
    stk_fx_mat = panel.get_fx_rate_matrix(base_currency="KRW") if panel.fx_matrix is not None else None

    inst_specs = build_instrument_map(
        ma_symbols=ma_cols,
        stock_symbols=stk_syms,
        stock_market_map=panel.market_map,
        stock_currency_map={s: panel.get_symbol_currency(s) for s in stk_syms},
        available_spot_fx_currencies={"KRW", "USD", "JPY"} if fx_arr_usdjpy is not None else {"KRW", "USD"},
    )
    pd.DataFrame([sp.to_dict() for sp in inst_specs.values()]).to_csv(out_dir / "instrument_map.csv", index=False)

    price_lookup: Dict[str, Dict[str, float]] = {}
    fx_lookup: Dict[str, Dict[str, float]] = {}
    adv_lookup: Dict[str, Dict[str, float]] = {}
    asset_meta: Dict[str, Dict[str, Any]] = {}
    for m in ma_cols:
        ccy_m = MARKET_CURRENCY_MAP.get(m, "USD")
        sl = asset_to_sleeve(m)
        asset_meta[m] = {
            "market": m, "currency": ccy_m, "sector": sl, "asset_class": sl,
            "is_safe_haven": sl in ("RATES_SHORT", "RATES_LONG", "RATES_TIPS", "GOLD_METALS", "FX_USD", "COMMODITY"),
        }
    for s in stk_syms:
        ccy_s = panel.get_symbol_currency(s)
        asset_meta[s] = {
            "market": panel.market_map.get(s, "SP500"), "currency": ccy_s,
            "sector": panel.sector_map.get(s, "Unknown"), "asset_class": "EQUITY", "is_safe_haven": False,
        }

    # Prior observed turnover in the instrument's quote currency. No unlimited
    # fallback for unmapped indices or an ETF without volume history.
    proxy_adv = {}
    for market in ma_cols:
        spec = inst_specs.get(market)
        if spec is None or not spec.is_tradable_in_cash_account:
            continue
        path = Path(pipe_ma.cache_dir) / f"{market.lower()}_panel.parquet"
        if not path.is_file():
            continue
        df = pd.read_parquet(path)
        if not {"close", "volume"} <= set(df) or not isinstance(df.index, pd.DatetimeIndex):
            continue
        turnover = df["close"] * df["volume"]
        proxy_adv[market] = turnover[turnover.gt(0)].sort_index().rolling(20, min_periods=5).mean()

    for dt in dates_60:
        ds = dt.strftime("%Y-%m-%d")
        pos_m = int(np.searchsorted(ma_dates, dt, side="left"))
        if fx_arr_usd is None or pos_m >= len(fx_arr_usd):
            raise ValueError(f"No USD/KRW observation for W6 on {ds}")
        usd_krw = float(fx_arr_usd[pos_m])
        if not np.isfinite(usd_krw) or usd_krw <= 0:
            raise ValueError(f"Invalid USD/KRW observation for W6 on {ds}")
        jpy_krw: Optional[float] = None
        if fx_arr_usdjpy is not None:
            uj = float(fx_arr_usdjpy[min(pos_m, len(fx_arr_usdjpy) - 1)])
            if np.isfinite(uj) and uj > 10.0:
                jpy_krw = usd_krw / uj
        px_d: Dict[str, float] = {}
        fx_d: Dict[str, float] = {"USD": usd_krw, "KRW": 1.0}
        adv_d: Dict[str, float] = {}
        for m in ma_cols:
            if m in proxy_adv:
                previous = proxy_adv[m].loc[proxy_adv[m].index < dt].dropna()
                if not previous.empty and dt in proxy_adv[m].index:
                    adv_d[m] = float(previous.iloc[-1])
            if m in ma_loc_mat.columns and dt in ma_loc_mat.index:
                v = float(ma_loc_mat.at[dt, m])
                if np.isfinite(v) and v > 0:
                    px_d[m] = v
            ccy_m = MARKET_CURRENCY_MAP.get(m, "USD")
            if ccy_m == "KRW":
                fx_d[m] = 1.0
            elif ccy_m == "USD":
                fx_d[m] = usd_krw
            elif ccy_m == "JPY" and jpy_krw is not None:
                fx_d[m] = jpy_krw
            # Third currencies without real spot FX are intentionally omitted (never substituted with USD/KRW!)
        for s in stk_syms:
            pt_s = panel.price_tensor.get(s)
            if pt_s is not None and dt in pt_s.index and "close" in pt_s.columns:
                v = float(pd.to_numeric(pt_s.at[dt, "close"], errors="coerce"))
                if np.isfinite(v) and v > 0:
                    px_d[s] = v
            if pt_s is not None and "adv_20d" in pt_s.columns:
                a_sub = pd.to_numeric(pt_s.loc[pt_s.index < dt, "adv_20d"], errors="coerce").dropna()
                if not a_sub.empty and float(a_sub.iloc[-1]) > 0.0:
                    adv_d[s] = float(a_sub.iloc[-1])
            ccy_s = panel.get_symbol_currency(s)
            if ccy_s == "KRW":
                fx_d[s] = 1.0
            elif stk_fx_mat is not None and s in stk_fx_mat.columns and dt in stk_fx_mat.index and np.isfinite(float(stk_fx_mat.at[dt, s])):
                fx_d[s] = float(stk_fx_mat.at[dt, s])
            elif ccy_s == "USD":
                fx_d[s] = usd_krw
        price_lookup[ds] = px_d
        fx_lookup[ds] = fx_d
        adv_lookup[ds] = adv_d

    # Legacy diagnostic replay on A11 to capture exact June 17 8-asset waterfall!
    w6_a11_legacy_diag = replay_saved_targets_60d(
        label="A11_LEGACY_DIAG", cfg=v3_map["EXP_A_11_NODELAY_50"],
        saved_targets_by_date=saved_targets["EXP_A_11_NODELAY_50"],
        dates_window=dates_60[:15], price_lookup=price_lookup, fx_lookup=fx_lookup, asset_meta=asset_meta,
        db_path=out_dir / "w6_a11_legacy_diag.db", instrument_specs=inst_specs,
        mode="diagnostic", enforce_instrument_map=False, legacy_fx_mode=True,
    )
    pd.DataFrame(w6_a11_legacy_diag["waterfall_rows"]).to_csv(out_dir / "target_to_fill_legacy_diag.csv", index=False)

    # V3 Operational & Diagnostic replays for A00, A11, C
    w6_results: Dict[str, Any] = {}
    all_gate_events: List[Dict[str, Any]] = []
    all_waterfalls: List[Dict[str, Any]] = []
    for short_lbl, cid in (("A00", "EXP_A_00_BASE"), ("A11", "EXP_A_11_NODELAY_50"), ("C", "EXP_C_NO_REDISTRIB_INCOMPLETE")):
        r_op = replay_saved_targets_60d(
            label=f"{short_lbl}_OP", cfg=v3_map[cid], saved_targets_by_date=saved_targets[cid],
            dates_window=dates_60, price_lookup=price_lookup, fx_lookup=fx_lookup, asset_meta=asset_meta,
            db_path=out_dir / f"w6_{short_lbl.lower()}_op.db",
            instrument_specs=inst_specs, adv_lookup=adv_lookup,
            mode="operational", enforce_instrument_map=True, legacy_fx_mode=False,
            policy_override=OMSSafetyGatekeeper.DEFAULT_POLICY,
            fallback_targets_by_date=saved_targets["EXP_A_00_BASE"] if short_lbl != "A00" else None,
            fallback_halted_on=w6_results.get("A00_operational", {}).get("halt_date"),
        )
        r_dg = replay_saved_targets_60d(
            label=f"{short_lbl}_DIAG", cfg=v3_map[cid], saved_targets_by_date=saved_targets[cid],
            dates_window=dates_60, price_lookup=price_lookup, fx_lookup=fx_lookup, asset_meta=asset_meta,
            db_path=out_dir / f"w6_{short_lbl.lower()}_diag.db",
            instrument_specs=inst_specs, adv_lookup=adv_lookup,
            mode="diagnostic", enforce_instrument_map=True, legacy_fx_mode=False,
            policy_override=OMSSafetyGatekeeper.DEFAULT_POLICY,
        )
        w6_results[f"{short_lbl}_operational"] = {k: v for k, v in r_op.items() if k not in ("daily_rows", "waterfall_rows", "gate_events")}
        w6_results[f"{short_lbl}_diagnostic"] = {k: v for k, v in r_dg.items() if k not in ("daily_rows", "waterfall_rows", "gate_events")}
        for ge in r_op["gate_events"]:
            all_gate_events.append({"account": f"{short_lbl}_OP", **ge})
        for wf_r in r_dg["waterfall_rows"]:
            all_waterfalls.append({"account": f"{short_lbl}_DIAG", **wf_r})
        if short_lbl == "C":
            pd.DataFrame(r_op["daily_rows"]).to_csv(out_dir / "daily_reconciliation.csv", index=False)
        print(
            f"  W6 {short_lbl} OP: fills={r_op['execution_logs_rows']} cash={r_op['avg_cash_pct']}% "
            f"max_diff={r_op['max_unexplained_diff_krw']} l1_breach_days={r_op['l1_breach_days']} "
            f"halted={r_op['halted']}({r_op['halt_date']}) | gate_audit_rows={r_op['gate_audit_logs_rows']}"
        )

    pd.DataFrame(all_gate_events).to_csv(out_dir / "gate_events.csv", index=False)
    pd.DataFrame(all_waterfalls).to_csv(out_dir / "target_to_fill.csv", index=False)

    # Enhanced Day-11 rollback test (1 PENDING + 1 PARTIALLY_FILLED)
    w6_rb = replay_saved_targets_60d(
        label="C_DAY11_RB", cfg=v3_map["EXP_C_NO_REDISTRIB_INCOMPLETE"],
        saved_targets_by_date=saved_targets["EXP_C_NO_REDISTRIB_INCOMPLETE"],
        dates_window=dates_60[:15], price_lookup=price_lookup, fx_lookup=fx_lookup, asset_meta=asset_meta,
        db_path=out_dir / "w6_c_rollback.db", instrument_specs=inst_specs, adv_lookup=adv_lookup,
        # Isolated rollback probe: the regular L1 halt is tested separately above.
        inject_fault_on_day=10, fallback_targets_by_date=saved_targets["EXP_A_00_BASE"],
        l1_breach_threshold=float("inf"),
        mode="operational", enforce_instrument_map=True, legacy_fx_mode=False,
    )
    fault_checks = run_fault_injection_checks(out_dir)
    print(f"  Day-11 RB: cancelled={w6_rb['day11_cancelled_pending']} partial_filled={w6_rb['day11_partial_filled_qty']} partial_cancelled={w6_rb['day11_partial_cancelled_qty']} max_diff={w6_rb['max_unexplained_diff_krw']}")
    print(f"  Fault checks (incl 1,000 KRW counterexample): {fault_checks}")

    print("[8/8] Saving strategy provenance (44), expanded manifest, and v3_summary.json...")
    prov_rows = build_strategy_provenance_table(
        factor_valid_rates=wf_res["factor_valid_rates"],
        nonzero_weight_counts=res_wf.nonzero_weight_counts,
        lookahead_statuses=lookahead_statuses,
    )
    for row in prov_rows:
        row["weight_event_scope"] = "C_signal_2006_2025"
        row["signal_dates"] = len(res_wf.signal_keys)
    pd.DataFrame(prov_rows).to_csv(out_dir / "strategy_provenance.csv", index=False)

    synth_ma_end = pipe_ma.get_synthetic_row_count()
    synth_stk_end = stock_pipe.get_synthetic_row_count()
    assert synth_ma_end == 0 and synth_stk_end == 0

    manifest = capture_run_manifest(
        repo_root=ROOT,
        command=f"python -m scripts.research_return_improvement.run_v3 --run-id {args.run_id}",
        input_paths=[
            ROOT / "scratch" / "recovery-sp500-indicators.db",
            ROOT / "data" / "cache" / "stock_universe_30yr",
            ROOT / "data" / "cache" / "historical_30yr",
        ],
        configs=v3_cfgs,
        calendar_info={"bars": int(len(ma_dates)), "start": str(ma_dates[0].date()), "end": str(ma_dates[-1].date())},
        extra_metadata={
            "synthetic_row_checks": {
                "ma_pre": synth_ma_pre, "ma_post": synth_ma_post, "ma_end": synth_ma_end,
                "stock_pre": synth_stk_pre, "stock_post": synth_stk_post, "stock_end": synth_stk_end,
            },
            "raw_observation_audit": raw_obs_audit,
        },
    )
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    summary = {
        "run_id": str(args.run_id),
        "output_dir": str(out_dir.relative_to(ROOT)).replace("\\", "/"),
        "elapsed_sec": round(time.perf_counter() - t0, 1),
        "synthetic_row_checks": manifest["synthetic_row_checks"],
        "input_file_count": manifest["input_file_count"],
        "input_manifest_sha256": manifest["input_manifest_sha256"],
        "raw_observation_audit": raw_obs_audit,
        "lookahead_probe": {"probe_date": str(probe_dt.date()), "passed": la_pass, "failed": la_fail, "total": len(lookahead_statuses)},
        "staged_diff": staged_rows,
        "comparison_v3": comp_rows,
        "pnl_attribution_v3": pnl_attr_rows,
        "p1_experiments": p1_rows,
        "w6_replay": w6_results,
        "day11_fault_rollback": {
            "cancelled_pending": w6_rb["day11_cancelled_pending"],
            "partial_filled_qty": w6_rb["day11_partial_filled_qty"],
            "partial_cancelled_qty": w6_rb["day11_partial_cancelled_qty"],
            "max_unexplained_diff_krw": w6_rb["max_unexplained_diff_krw"],
        },
        "fault_injection_checks": fault_checks,
        "purge_20_trading_days_diag": wf_res["wf_diag"],
    }
    (out_dir / "v3_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"=== V3 COMPLETE in {summary['elapsed_sec']:.1f}s -> {out_dir / 'v3_summary.json'} ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
