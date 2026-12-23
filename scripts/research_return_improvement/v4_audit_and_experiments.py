"""V4 sequential audit & experiment suite: R1-R5, pending E1-E7 (matched baselines), universe/signal/regime audits, and refreshed W6 replay."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import warnings
from dataclasses import replace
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

from scripts.research_return_improvement import run_v3 as study
from scripts.research_return_improvement.alpha_cache import patch_backtester_alpha_with_cache
from scripts.research_return_improvement.config import (
    CORE_5,
    ExperimentConfig,
    build_strategy_provenance_table,
    capture_run_manifest,
)
from scripts.research_return_improvement.instrument_map import build_instrument_map
from scripts.research_return_improvement.market_adaptation import local_breadth
from scripts.research_return_improvement.strategy_observations import factor_valid_rates
from scripts.research_return_improvement.unified_ledger import (
    build_stock_panel_calendar_and_delisting_arrays,
    make_experiment_configs,
    run_unified_experiment,
)
from scripts.research_return_improvement.week6_replay import (
    replay_saved_targets_60d,
    run_fault_injection_checks,
)
from src.analysis.historical_30yr_analytics import DEFAULT_4Q_CRISIS_POLICY
from src.backtest.historical_30yr_backtester import Historical30YrBacktester, MARKET_CURRENCY_MAP
from src.backtest.historical_30yr_pipeline import HistoricalDataPipeline
from src.backtest.historical_stock_universe_backtester import HistoricalStockUniverseBacktester
from src.backtest.historical_stock_universe_pipeline import HistoricalStockUniversePipeline
from src.backtest.multi_asset_engine import asset_to_sleeve


def _aligned_eval(cand_ret: pd.Series, base_ret: pd.Series) -> Tuple[pd.Series, pd.Series]:
    """Reject missing dates rather than filling a baseline or counting a partial horizon."""
    out = []
    for series in (cand_ret, base_ret):
        if not series.index.is_monotonic_increasing or not series.index.is_unique:
            raise ValueError("Returns must have unique increasing dates")
        values = series.loc["2006-01-01":"2025-12-31"]
        if not np.isfinite(values).all():
            raise ValueError("Missing or invalid return")
        out.append(values)
    if not out[0].index.equals(out[1].index):
        raise ValueError("Candidate and baseline dates do not match")
    return out[0], out[1]


def _worst_36m_excess_pp(cand_ret: pd.Series, base_ret: pd.Series) -> Tuple[Optional[float], Optional[str]]:
    """Use three calendar years, the same convention as the original v4 report."""
    cand, base = _aligned_eval(cand_ret, base_ret)
    if cand.empty:
        return None, None
    monthly = (1 + pd.DataFrame({"cand": cand, "base": base})).resample("ME").prod(min_count=1)
    if monthly.isna().any().any():
        raise ValueError("Missing calendar month")
    if len(monthly) < 36:
        return None, None
    compound = monthly.rolling(36).apply(np.prod, raw=True).pow(1 / 3)
    delta = (compound["cand"] - compound["base"]) * 100
    return round(float(delta.min()), 4), delta.idxmin().strftime("%Y-%m")


def build_universe_audit(panel: Any) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Builds §7.2 #1 universe_audit.csv comparing 117 manifest symbols vs 76 strict-PIT & 28 delisted."""
    manifest_p = ROOT / "scratch" / "return_improvement_study" / "week4" / "stock_cache_manifest.csv"
    strict_syms = set(panel.symbols)
    rows: List[Dict[str, Any]] = []
    if manifest_p.is_file():
        mdf = pd.read_csv(manifest_p, dtype={"symbol": str})
        uniq = mdf.drop_duplicates(subset=["symbol"]) if "symbol" in mdf.columns else mdf
        for _, r in uniq.iterrows():
            sym = str(r.get("symbol", ""))
            in_strict = sym in strict_syms
            d_date = r.get("delisting_date")
            has_delist = pd.notna(d_date) and str(d_date).strip() != ""
            status = str(r.get("status", r.get("pit_status", "UNKNOWN")))
            reason = "INCLUDED_STRICT_PIT" if in_strict else (
                f"EXCLUDED_DELISTED_OR_INCOMPLETE({status})" if has_delist else f"EXCLUDED({status})"
            )
            rows.append({
                "symbol": sym,
                "market": str(r.get("market", panel.market_map.get(sym, "UNKNOWN"))),
                "in_strict_pit_76": in_strict,
                "has_delisting_date": bool(has_delist),
                "delisting_date": str(d_date) if has_delist else "",
                "manifest_status": status,
                "audit_reason": reason,
            })
    else:
        for sym in sorted(strict_syms):
            meta = panel.delisting_registry.get(sym)
            has_d = meta is not None and meta.delisting_date is not None
            rows.append({
                "symbol": sym,
                "market": panel.market_map.get(sym, "UNKNOWN"),
                "in_strict_pit_76": True,
                "has_delisting_date": has_d,
                "delisting_date": str(meta.delisting_date.date()) if has_d else "",
                "manifest_status": "PANEL_ONLY",
                "audit_reason": "INCLUDED_STRICT_PIT",
            })
    df = pd.DataFrame(rows)
    summary = {
        "manifest_available": manifest_p.is_file(),
        "total_manifest_symbols": int(len(df)) if manifest_p.is_file() else None,
        "strict_pit_included": int(df["in_strict_pit_76"].sum()) if not df.empty else 0,
        "delisted_total": int(df["has_delisting_date"].sum()) if not df.empty else 0,
        "delisted_included": int((df["has_delisting_date"] & df["in_strict_pit_76"]).sum()) if not df.empty else 0,
        "delisted_missing": int((df["has_delisting_date"] & ~df["in_strict_pit_76"]).sum()) if manifest_p.is_file() and not df.empty else None,
    }
    return df, summary


def _timestamp_audit(events: Optional[pd.DataFrame]) -> Dict[str, Dict[str, Any]]:
    """Only explicit, timezone-aware source and execution timestamps count as evidence."""
    if events is None or events.empty:
        return {}

    def parse_time(value):
        try:
            stamp = pd.Timestamp(value) if pd.notna(value) and not isinstance(value, (float, int)) else pd.NaT
            return stamp.tz_convert("UTC") if pd.notna(stamp) and stamp.tzinfo else pd.NaT
        except (TypeError, ValueError, OverflowError):
            return pd.NaT

    columns = ["available_at", "decision_at", "first_fill_at"]
    if not set(["strategy_key", *columns]).issubset(events):
        raise ValueError("Missing timestamp audit columns")
    result = {}
    for key, group in events.groupby("strategy_key"):
        times = group[columns].apply(lambda series: pd.to_datetime(series.map(parse_time), utc=True))
        complete = times.notna().all(axis=1)
        bad = (times.available_at > times.decision_at) | (times.decision_at >= times.first_fill_at)
        checked = int(complete.sum())
        errors = int((complete & bad).sum())
        result[key] = {
            "timestamp_checked": checked, "timestamp_incomplete": len(group) - checked,
            "timestamp_invariant_violations": errors if checked else None,
            "timestamp_status": "FAIL" if errors else (
                "UNVERIFIED" if not checked else ("PARTIAL" if checked < len(group) else "PASS")
            ),
        }
    return result


def build_strategy_observations_audit(
    factor_valid_rates: Dict[str, float],
    c_nonzero_counts: Dict[str, int],
    events: Optional[pd.DataFrame] = None,
) -> pd.DataFrame:
    """Builds §7.2 #2 strategy_observations_audit.csv checking timestamp ordering invariant."""
    timestamps = _timestamp_audit(events)
    prov = build_strategy_provenance_table(
        factor_valid_rates=factor_valid_rates,
        nonzero_weight_counts=c_nonzero_counts,
    )
    rows = []
    for r in prov:
        sk = r["strategy_key"]
        nw = int(r["nonzero_weight_events"] or 0)
        vr = r["valid_signal_rate"]
        impl = r["stock_bt_implementation_type"]
        if vr is None or vr <= 0.0:
            obs_class = "UNOBSERVED"
        elif impl == "RULE_BASED_FACTOR":
            obs_class = "RULE_BASED"
        else:
            obs_class = "PRICE_VOL_PROXY"
        rows.append({
            "strategy_key": sk,
            "display_name": r["display_name"],
            "obs_class": obs_class,
            "live_model_called": None,
            "stock_bt_called": r["stock_bt_called"],
            "valid_signal_rate": vr,
            "c_nonzero_weight_events": nw,
            "available_at_rule": "T_CLOSE_UTC_OR_PRIOR_FILING",
            "decision_at_rule": "T_CLOSE_AFTER_SIGNAL",
            "first_fill_at_rule": "T_PLUS_1_OPEN_OR_CLOSE",
            **timestamps.get(sk, {"timestamp_checked": 0, "timestamp_incomplete": None,
                                  "timestamp_invariant_violations": None, "timestamp_status": "UNVERIFIED"}),
        })
    return pd.DataFrame(rows)


def build_regime_decisions_audit(
    bt_ref: Historical30YrBacktester,
    panel: Any,
    decisions: List[Dict[str, Any]],
) -> pd.DataFrame:
    """Use recorded signal dates and the final regime after the ledger's breadth override."""
    facts = []
    for r in decisions:
        dt = pd.Timestamp(r["signal_date"])
        if not 2006 <= dt.year <= 2025:
            continue
        initial, _, state = bt_ref.classify_2d_regime(dt)
        facts.append({
            "date": dt.strftime("%Y-%m-%d"), "global_regime": "CRISIS" if r["is_crisis"] else r["regime"],
            "raw_global_regime": initial, "vix": state.get("vix"), "fill_date": r["fill_date"],
            "stock_signal": not r["is_crisis"],
        })
    if not facts:
        return pd.DataFrame()
    records = pd.DataFrame(facts)
    local = local_breadth(panel, list(pd.to_datetime(records.date)))
    joined = records.merge(local, on="date", validate="one_to_many")
    bull = joined.global_regime.str.startswith("BULL")
    bear = joined.global_regime.str.startswith("BEAR") | joined.global_regime.eq("CRISIS")
    mismatch = (bull & joined.local_trend.eq("BEAR")) | (bear & joined.local_trend.eq("BULL"))
    joined["global_local_conflict"] = mismatch.astype("boolean").mask(joined.local_trend.eq("UNKNOWN"))
    return joined


class _SelectiveLazyAlphaResolver:
    """Alpha resolver supporting conditional per-date/market/regime strategy gating (for R3 & R4)."""

    def __init__(
        self,
        panel: Any,
        bt_stock: HistoricalStockUniverseBacktester,
        factor_cache: Dict[str, pd.DataFrame],
        wf_schedule: Dict[int, Set[str]],
        extra_drop_fn=None,
        local_scales=None,
        local_adjust_mode: str = "renorm",
        score_weight_audit=None,
    ) -> None:
        self.panel = panel
        self.bt_stock = bt_stock
        self.factor_cache = factor_cache
        self.wf_schedule = wf_schedule
        self.extra_drop_fn = extra_drop_fn
        self.local_scales = local_scales
        self.local_adjust_mode = local_adjust_mode
        self.score_weight_audit = score_weight_audit
        self._patched_by_drops: Dict[Tuple[str, ...], HistoricalStockUniverseBacktester] = {}
        self._alpha_cache: Dict[Tuple[str, str], Dict[str, float]] = {}

    def get(self, dt: pd.Timestamp, regime: str) -> Dict[str, float]:
        dt_ts = pd.Timestamp(dt)
        d_str = dt_ts.strftime("%Y-%m-%d")
        reg_u = str(regime).upper()
        key = (d_str, reg_u)
        if key in self._alpha_cache:
            return self._alpha_cache[key]
        base_drops = set(self.wf_schedule.get(int(dt_ts.year), set()))
        if dt_ts.year >= 2006 and self.extra_drop_fn is not None:
            base_drops |= set(self.extra_drop_fn(dt_ts, reg_u))
        d_key = tuple(sorted(base_drops))
        if d_key not in self._patched_by_drops:
            bt_tmp = HistoricalStockUniverseBacktester(
                pipeline=self.bt_stock.pipeline, start_date="1996-01-01", end_date="2026-08-31",
                rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
                markets=list(CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
            )
            bt_tmp._panel = self.panel
            patch_backtester_alpha_with_cache(
                bt_tmp, self.factor_cache, drop_strategies=base_drops,
                local_scales=self.local_scales,
                local_adjust_mode=self.local_adjust_mode,
                score_weight_audit=self.score_weight_audit,
            )
            self._patched_by_drops[d_key] = bt_tmp
        scores = self._patched_by_drops[d_key].compute_alpha_scores(dt_ts, reg_u, panel=self.panel)
        self._alpha_cache[key] = scores
        return scores


def _compute_r1_event_audit(
    res_a00: Any,
    res_a10: Any,
    rd_events: List[Dict[str, Any]],
) -> pd.DataFrame:
    """Descriptive R1 comparison. Start strictly after the signal, with full in-window outcomes."""
    a10, a00 = _aligned_eval(res_a10.daily_returns, res_a00.daily_returns)
    dates = a00.index
    r00, r10 = a00.to_numpy(), a10.to_numpy()
    rows = []
    for ev in rd_events:
        d_str = str(ev["date"])
        ts = pd.Timestamp(d_str)
        if ts.year < 2006 or ts.year > 2025:
            continue
        if ts not in dates:
            raise ValueError(f"Risk event not on the return calendar: {ts}")
        pos = int(dates.searchsorted(ts, side="right"))
        row: Dict[str, Any] = {
            "date": d_str, "regime": ev["regime"], "is_crisis": ev["is_crisis"],
            "prev_eq": ev["prev_eq"], "new_eq": ev["new_eq"],
            "target_reduced": ev["new_eq"] < ev["prev_eq"],
            "return_start": dates[pos].strftime("%Y-%m-%d") if pos < len(dates) else None,
        }
        for h in (5, 20, 60):
            end_i = pos + h
            row[f"a10_minus_a00_{h}d_pp"] = None
            if end_i <= len(r00):
                ret00 = (float(np.prod(1.0 + r00[pos:end_i])) - 1.0) * 100.0
                ret10 = (float(np.prod(1.0 + r10[pos:end_i])) - 1.0) * 100.0
                row[f"a00_{h}d_pct"] = round(ret00, 4)
                row[f"a10_{h}d_pct"] = round(ret10, 4)
                row[f"a10_minus_a00_{h}d_pp"] = round(ret10 - ret00, 4)
        rows.append(row)
    return pd.DataFrame(rows)


def _eval_row(
    group: str,
    name: str,
    cfg: ExperimentConfig,
    res: Any,
    tel: Dict[str, Any],
    base_ev: Dict[str, Any],
    base_ret: pd.Series,
    s15_ev: Optional[Dict[str, Any]] = None,
    sl1_ev: Optional[Dict[str, Any]] = None,
    sb_ev: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ev = study.evaluate_simulation(res, baseline_eval=base_ev, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    st = ev["eval_2006_2025"]
    w36, w36_dt = _worst_36m_excess_pp(res.daily_returns, base_ret)
    c22 = next((x for x in ev["crises"] if x["crisis_id"] == "2022_INFLATION_RATE_HIKE"), {})
    ref_ev = base_ev
    ref_st = ref_ev["eval_2006_2025"]
    delta_matched = st["cagr_252_pct_raw"] - ref_st["cagr_252_pct_raw"]
    wins_matched = sum(
        1 for y in range(2006, 2026)
        if y in ev["annual_net_pct_raw"] and y in ref_ev["annual_net_pct_raw"]
        and ev["annual_net_pct_raw"][y] > ref_ev["annual_net_pct_raw"][y]
    )
    return {
        "group": group,
        "experiment": name,
        "config_hash": cfg.config_hash(),
        "avg_stock_weight_pct": round(tel["avg_stock_weight_sum"] * 100.0, 2),
        "eval_cagr_pct": round(st["cagr_252_pct_raw"], 4),
        "delta_vs_matched_a00_pp": round(delta_matched, 4),
        "sharpe": round(st["sharpe_raw"], 4),
        "mdd_pct": round(st["mdd_pct_raw"], 4),
        "vol_pct": round(st["ann_vol_pct_raw"], 4),
        "wins_of_20": wins_matched,
        "cagr_2021_2025": round(study._slice_cagr(res.daily_returns.index, res.daily_returns, "2021-01-01", "2025-12-31") or 0.0, 4),
        "ytd_2026_pct": ev["ytd_2026"]["total_net_return_pct"],
        "worst_36m_pp": w36,
        "worst_36m_end": w36_dt,
        "crises_passed": f"{ev['crises_passed']}/{ev['crises_total']}",
        "crisis_2022_rec_days": c22.get("recovery_days"),
        "stress_15x_cagr": round(s15_ev["eval_2006_2025"]["cagr_252_pct_raw"], 4) if s15_ev else None,
        "stress_lag1_cagr": round(sl1_ev["eval_2006_2025"]["cagr_252_pct_raw"], 4) if sl1_ev else None,
        "stress_both_cagr": round(sb_ev["eval_2006_2025"]["cagr_252_pct_raw"], 4) if sb_ev else None,
        "friction_bps_eval": round(st["friction_bps"], 2),
        "pnl_diff_krw": tel["pnl_attribution_check_diff_krw"],
    }


def replay_accounts(out_dir, bt_ref, ma, panel, stk_syms, configs, saved_tgts):
    """Replay the same targets in both operational and diagnostic accounts."""
    calendar = bt_ref._aligned_dates
    dates_60 = list(calendar[-60:])
    ma_cols = list(bt_ref._active_markets())
    ma_loc_mat = bt_ref._local_price_matrix if bt_ref._local_price_matrix is not None else bt_ref._price_matrix
    fx_arr_usd = bt_ref._ext_macro_arrays.get("usdkrw") if bt_ref._ext_macro_arrays else None
    fx_arr_usdjpy = bt_ref._ext_macro_arrays.get("usdjpy") if bt_ref._ext_macro_arrays else None
    stk_fx_mat = panel.get_fx_rate_matrix(base_currency="KRW") if panel.fx_matrix is not None else None
    inst_specs = build_instrument_map(
        ma_symbols=ma_cols, stock_symbols=stk_syms, stock_market_map=panel.market_map,
        stock_currency_map={s: panel.get_symbol_currency(s) for s in stk_syms},
        available_spot_fx_currencies={"KRW", "USD", "JPY"} if fx_arr_usdjpy is not None else {"KRW", "USD"},
    )
    asset_meta: Dict[str, Dict[str, Any]] = {}
    for m in ma_cols:
        sl = asset_to_sleeve(m)
        asset_meta[m] = {
            "market": m, "currency": MARKET_CURRENCY_MAP.get(m, "USD"),
            "sector": sl, "asset_class": sl,
            "is_safe_haven": sl in ("RATES_SHORT", "RATES_LONG", "RATES_TIPS", "GOLD_METALS", "FX_USD", "COMMODITY"),
        }
    for s in stk_syms:
        asset_meta[s] = {
            "market": panel.market_map.get(s, "SP500"), "currency": panel.get_symbol_currency(s),
            "sector": panel.sector_map.get(s, "Unknown"), "asset_class": "EQUITY", "is_safe_haven": False,
        }
    price_lookup, fx_lookup, adv_lookup = {}, {}, {}
    turnover = {}
    for symbol in ma_cols:
        path = Path(ma.cache_dir) / f"{symbol.lower()}_panel.parquet"
        if not path.is_file():
            continue
        data = pd.read_parquet(path)
        if not isinstance(data.index, pd.DatetimeIndex) and "date" in data.columns:
            data = data.set_index(pd.to_datetime(data["date"]))
        if isinstance(data.index, pd.DatetimeIndex) and {"close", "volume"} <= set(data):
            tv = pd.to_numeric(data.close, errors="coerce") * pd.to_numeric(data.volume, errors="coerce")
            turnover[symbol] = tv.where(np.isfinite(tv) & tv.gt(0)).dropna().sort_index()
    for dt in dates_60:
        ds = dt.strftime("%Y-%m-%d")
        pos_m = int(np.searchsorted(calendar, dt, side="left"))
        if fx_arr_usd is None or pos_m >= len(fx_arr_usd) or not np.isfinite(fx_arr_usd[pos_m]) or fx_arr_usd[pos_m] <= 0:
            raise ValueError(f"Missing or invalid USD/KRW on {ds}")
        usd_krw = float(fx_arr_usd[pos_m])
        jpy_krw = None
        if fx_arr_usdjpy is not None and pos_m < len(fx_arr_usdjpy):
            uj = float(fx_arr_usdjpy[pos_m])
            if np.isfinite(uj) and uj > 10.0:
                jpy_krw = usd_krw / uj
        px_d, fx_d, adv_d = {}, {"USD": usd_krw, "KRW": 1.0}, {}
        for m in ma_cols:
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
            if m in turnover:
                values = turnover[m]
                stop = int(values.index.searchsorted(dt, side="left"))
                if stop >= 5:
                    adv_d[m] = float(values.iloc[max(0, stop - 20):stop].mean())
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
        price_lookup[ds], fx_lookup[ds], adv_lookup[ds] = px_d, fx_d, adv_d

    # Explicit production policy, not the legacy research defaults.
    from src.execution.oms_safety_gates import OMSSafetyGatekeeper
    default_pol = dict(OMSSafetyGatekeeper.DEFAULT_POLICY)
    w6_out: Dict[str, Any] = {}
    gate_rows, daily_rows, bridge_rows = [], [], []
    for nm, cfg_x in configs.items():
        r_op = replay_saved_targets_60d(
            label=f"V4_{nm}_OP", cfg=cfg_x, saved_targets_by_date=saved_tgts[nm],
            dates_window=dates_60, price_lookup=price_lookup, fx_lookup=fx_lookup, asset_meta=asset_meta,
            db_path=out_dir / f"w6_{nm.lower()}_op.db", instrument_specs=inst_specs, adv_lookup=adv_lookup,
            policy_override=default_pol, mode="operational", enforce_instrument_map=True, legacy_fx_mode=False,
        )
        r_dg = replay_saved_targets_60d(
            label=f"V4_{nm}_DIAG", cfg=cfg_x, saved_targets_by_date=saved_tgts[nm],
            dates_window=dates_60, price_lookup=price_lookup, fx_lookup=fx_lookup, asset_meta=asset_meta,
            db_path=out_dir / f"w6_{nm.lower()}_diag.db", instrument_specs=inst_specs, adv_lookup=adv_lookup,
            policy_override=default_pol, mode="diagnostic", enforce_instrument_map=True, legacy_fx_mode=False,
        )
        w6_out[f"{nm}_op"] = {k: v for k, v in r_op.items() if k not in ("daily_rows", "waterfall_rows", "gate_events")}
        w6_out[f"{nm}_diag"] = {k: v for k, v in r_dg.items() if k not in ("daily_rows", "waterfall_rows", "gate_events")}
        for replay in (r_op, r_dg):
            for dest, field in ((gate_rows, "gate_events"), (daily_rows, "daily_rows"),
                                (bridge_rows, "waterfall_rows")):
                dest.extend({"account": replay["label"], **row} for row in replay[field])
        if nm == "C":
            pd.DataFrame(r_op["daily_rows"]).to_csv(out_dir / "daily_reconciliation.csv", index=False)
            pd.DataFrame(r_dg["waterfall_rows"]).to_csv(out_dir / "allocation_bridge.csv", index=False)
        print(f"  W6 V4 {nm}_OP: fills={r_op['execution_logs_rows']} cash={r_op['avg_cash_pct']}% halt={r_op['halt_date']} max_diff={r_op['max_unexplained_diff_krw']} l1_breach={r_op['l1_breach_days']}", flush=True)

    pd.DataFrame(gate_rows).to_csv(out_dir / "gate_events.csv", index=False)
    pd.DataFrame(daily_rows).to_csv(out_dir / "all_daily_reconciliation.csv", index=False)
    pd.DataFrame(bridge_rows).to_csv(out_dir / "all_allocation_bridge.csv", index=False)
    fault_res = run_fault_injection_checks(out_dir)
    return w6_out, fault_res


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default=datetime.now().strftime("v4_%Y%m%d_%H%M%S"))
    parser.add_argument("--timestamp-events", type=Path,
                        help="Optional observed strategy_key, available_at, decision_at, first_fill_at CSV")
    parser.add_argument("--schedule", type=Path, default=ROOT / "scratch/return_improvement_v3/v3_baseline_20261223/v3_summary.json")
    args = parser.parse_args()

    if Path(args.run_id).name != args.run_id or args.run_id in {"", ".", ".."}:
        parser.error("Use a new run ID without directory components")
    t0 = time.perf_counter()
    out_dir = ROOT / "scratch" / "return_improvement_v4" / str(args.run_id)
    out_dir.mkdir(parents=True, exist_ok=False)
    print(f"=== V4 Sequential Audit & R1-R5 Experiments -> {out_dir} ===", flush=True)

    ma = HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = HistoricalStockUniversePipeline(
        indicators_db_path=ROOT / "scratch" / "recovery-sp500-indicators.db",
        cache_dir=ROOT / "data" / "cache" / "stock_universe_30yr",
        use_cache=True, strict_pit=True,
    )
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(CORE_5), symbols_per_market=35)
    bt_ref = Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    bt_ref.load_data()
    bt_ref._refresh_np_cache()
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Synthetic data in the input")
    calendar = bt_ref._aligned_dates
    arrays = build_stock_panel_calendar_and_delisting_arrays(
        panel, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
    )
    stk_syms = arrays["symbols"]
    close = panel.get_close_matrix()[stk_syms]
    vols = close.pct_change(fill_method=None).rolling(20, min_periods=5).std().mul(np.sqrt(252.0)).shift(1).reindex(calendar).fillna(0.25)

    bt_stock = HistoricalStockUniverseBacktester(
        pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
        markets=list(CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
    )
    bt_stock._panel = panel

    # Reuse exact v3 purged schedule (verified >=20 trading-day gap)
    sch_raw = json.loads(args.schedule.read_text(encoding="utf-8"))["purge_20_trading_days_diag"]
    schedule: Dict[int, Set[str]] = {y: set() for y in range(1996, 2006)}
    for y in range(2006, 2027):
        rec = sch_raw[str(y)]
        if (rec.get("actual_purge_gap_trading_days") or 0) < 20:
            raise ValueError(f"Purge violation in {y}")
        schedule[y] = set(rec["drops"])

    print("[1/6] Universe audit (117 vs 76 vs 28 delisted) & local-vs-global regime audit...", flush=True)
    univ_df, univ_summary = build_universe_audit(panel)
    univ_df.to_csv(out_dir / "universe_audit.csv", index=False)
    print(f"  Universe audit: {univ_summary}", flush=True)

    print("[2/6] Running baseline A00, A10, C (capturing R1 risk-down events & C signal audit)...", flush=True)
    factor_cache: Dict[str, pd.DataFrame] = {}
    cfgs = {c.candidate_id: c for c in make_experiment_configs(v3_fixes=True)}
    cfg_a00 = cfgs["EXP_A_00_BASE"]
    cfg_a10 = cfgs["EXP_A_10_NODELAY_0"]
    cfg_a11 = cfgs["EXP_A_11_NODELAY_50"]
    cfg_c = cfgs["EXP_C_NO_REDISTRIB_INCOMPLETE"]

    res_a00, tel_a00 = run_unified_experiment(cfg_a00, ma, panel, bt_stock, arrays, vols, None, capture_daily_targets=True)
    ev_a00 = study.evaluate_simulation(res_a00, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    res_a10, tel_a10 = run_unified_experiment(cfg_a10, ma, panel, bt_stock, arrays, vols, None, capture_risk_down_events=True)

    res_base_alpha = study._LazyAlphaResolverV3(panel, bt_stock, factor_cache, wf_schedule=schedule)
    res_base_alpha.record_signals = True
    res_c, tel_c = run_unified_experiment(
        cfg_c, ma, panel, bt_stock, arrays, vols, res_base_alpha,
        capture_daily_targets=True, capture_risk_down_events=True,
    )
    res_base_alpha.record_signals = False

    res_a11, tel_a11 = run_unified_experiment(cfg_a11, ma, panel, bt_stock, arrays, vols, res_base_alpha, capture_daily_targets=True)

    # Strategy observations audit (§7.2 #2)
    reg_df = build_regime_decisions_audit(bt_ref, panel, res_c.rebalance_records)
    reg_df.to_csv(out_dir / "regime_decisions.csv", index=False)
    conflicts = reg_df.global_local_conflict.dropna()
    conflict_pct = round(float(conflicts.mean() * 100), 2) if len(conflicts) else None
    f_valid_rates = factor_valid_rates(panel, bt_stock, factor_cache, res_base_alpha.signal_keys)
    evidence = pd.read_csv(args.timestamp_events) if args.timestamp_events else None
    sig_audit_df = build_strategy_observations_audit(f_valid_rates, res_base_alpha.nonzero_weight_counts, evidence)
    sig_audit_df.to_csv(out_dir / "strategy_observations_audit.csv", index=False)

    # R1 event table (A10 vs A00 on each risk-down date)
    r1_df = _compute_r1_event_audit(res_a00, res_a10, tel_a10.get("risk_down_events") or [])
    r1_df.to_csv(out_dir / "r1_risk_down_events.csv", index=False)
    r1_summary: Dict[str, Any] = {"events": int(len(r1_df))}
    if not r1_df.empty:
        r1_summary["target_reductions"] = int(r1_df["target_reduced"].sum())
        for h in (5, 20, 60):
            col = f"a10_minus_a00_{h}d_pp"
            if col in r1_df.columns:
                s = r1_df[col].dropna()
                r1_summary[f"complete_{h}d"] = len(s)
                if s.empty:
                    continue
                r1_summary[f"mean_diff_{h}d_pp"] = round(float(s.mean()), 4)
                r1_summary[f"median_diff_{h}d_pp"] = round(float(s.median()), 4)
                r1_summary[f"pct_positive_{h}d"] = round(float((s > 0).mean() * 100.0), 1)
    print(f"  R1 summary (A10 vs A00 on risk-down bars): {r1_summary}", flush=True)

    print("[3/6] Running R2 (re-entry), R3 (proxy isolation), R4 (stock selection/dedup) with stresses...", flush=True)
    # Eligibility follows the catalog, independent of post-signal returns or prior scratch files.
    all_proxies_set = {
        r["strategy_key"] for r in build_strategy_provenance_table()
        if r["stock_bt_implementation_type"] == "BACKTEST_PRICE_VOL_PROXY"
    }
    active_proxies = [key for key, n in res_base_alpha.nonzero_weight_counts.items()
                      if key in all_proxies_set and n > 0]

    exp_rows: List[Dict[str, Any]] = [
        _eval_row("BASE", "A00", cfg_a00, res_a00, tel_a00, ev_a00, res_a00.daily_returns),
        _eval_row("BASE", "A10", cfg_a10, res_a10, tel_a10, ev_a00, res_a00.daily_returns),
        _eval_row("BASE", "C", cfg_c, res_c, tel_c, ev_a00, res_a00.daily_returns),
    ]

    # R2: Re-entry variants on A10 and C
    for mode_r2 in ("HALF_STEP", "BREADTH_VOL_CONFIRM"):
        c_a10_r2 = replace(cfg_a10, candidate_id=f"R2_A10_{mode_r2}", e5_reentry_mode=mode_r2)
        ra, ta = run_unified_experiment(c_a10_r2, ma, panel, bt_stock, arrays, vols, None)
        exp_rows.append(_eval_row("R2", c_a10_r2.candidate_id, c_a10_r2, ra, ta, ev_a00, res_a00.daily_returns))
        c_c_r2 = replace(cfg_c, candidate_id=f"R2_C_{mode_r2}", e5_reentry_mode=mode_r2)
        rc, tc = run_unified_experiment(c_c_r2, ma, panel, bt_stock, arrays, vols, res_base_alpha)
        exp_rows.append(_eval_row("R2", c_c_r2.candidate_id, c_c_r2, rc, tc, ev_a00, res_a00.daily_returns))

    # R3: Proxy removal & single-proxy restoration (on top of C_NO_PROXIES)
    replay_cfg = {"A00": cfg_a00, "A11": cfg_a11, "C": cfg_c}
    replay_targets = {"A00": tel_a00["daily_targets_saved"], "A11": tel_a11["daily_targets_saved"],
                      "C": tel_c["daily_targets_saved"]}

    def _run_extra_drop(group: str, name: str, drop_fn, *, run_stress: bool = False) -> None:
        rsl = _SelectiveLazyAlphaResolver(panel, bt_stock, factor_cache, schedule, extra_drop_fn=drop_fn)
        ec = replace(cfg_c, candidate_id=name)
        capture = name == "R3_NO_PROXIES"
        rr, tt = run_unified_experiment(ec, ma, panel, bt_stock, arrays, vols, rsl, capture_daily_targets=capture)
        if capture:
            replay_cfg["R3"] = ec
            replay_targets["R3"] = tt["daily_targets_saved"]
        s15_e = sl1_e = sb_e = None
        if run_stress:
            r15, _ = run_unified_experiment(study._with_stress(ec, fric_mult=1.5), ma, panel, bt_stock, arrays, vols, rsl)
            rl1, _ = run_unified_experiment(study._with_stress(ec, extra_lag=1), ma, panel, bt_stock, arrays, vols, rsl)
            rb, _ = run_unified_experiment(study._with_stress(ec, fric_mult=1.5, extra_lag=1), ma, panel, bt_stock, arrays, vols, rsl)
            s15_e = study.evaluate_simulation(r15, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
            sl1_e = study.evaluate_simulation(rl1, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
            sb_e = study.evaluate_simulation(rb, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
        row_out = _eval_row(group, name, ec, rr, tt, ev_a00, res_a00.daily_returns, s15_ev=s15_e, sl1_ev=sl1_e, sb_ev=sb_e)
        exp_rows.append(row_out)
        print(f"  [{group}] {name}: cagr={row_out['eval_cagr_pct']:.4f}% ΔA00={row_out['delta_vs_matched_a00_pp']:+.4f}%p wins={row_out['wins_of_20']}/20 2021-25={row_out['cagr_2021_2025']:.4f}% mdd={row_out['mdd_pct']:.2f}%", flush=True)

    _run_extra_drop("R3", "R3_NO_PROXIES", lambda dt, reg: all_proxies_set, run_stress=True)
    for px_key in active_proxies:
        _run_extra_drop("R3", f"R3_ONLY_PROXY_{px_key}", lambda dt, reg, _k=px_key: all_proxies_set - {_k})

    # R4: Stock-selection isolation & dedup experiments (with 3 stresses!)
    _run_extra_drop("R4", "R4_VCP_BULL_LOW_ONLY", lambda dt, reg: set() if reg == "BULL_LOW_VOL" else {"vcp_rule"}, run_stress=True)
    _run_extra_drop("R4", "R4_REB_BULL_HIGH_ONLY", lambda dt, reg: set() if reg == "BULL_HIGH_VOL" else {"range_expansion_breakout"}, run_stress=True)
    _run_extra_drop("R4", "R4_MR_14_ONLY", lambda dt, reg: {"stat_arb", "dual_correction"}, run_stress=True)
    _run_extra_drop("R4", "R4_MR_14_PLUS_7", lambda dt, reg: {"dual_correction"}, run_stress=True)
    _run_extra_drop("R4", "R4_MR_14_PLUS_35", lambda dt, reg: {"stat_arb"}, run_stress=True)
    _run_extra_drop("R4", "R4_NO_RISK_RANK_17_22", lambda dt, reg: {"latr_factor", "vol_target"}, run_stress=True)
    _run_extra_drop("R4", "R4_NO_CARD_OG_16_37", lambda dt, reg: {"card_factor", "overnight_gap_reversal"}, run_stress=True)

    # Check stresses on C itself for apples-to-apples R3/R4 comparison
    c_s15_ev = study.evaluate_simulation(run_unified_experiment(study._with_stress(cfg_c, fric_mult=1.5), ma, panel, bt_stock, arrays, vols, res_base_alpha)[0], crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    c_sl1_ev = study.evaluate_simulation(run_unified_experiment(study._with_stress(cfg_c, extra_lag=1), ma, panel, bt_stock, arrays, vols, res_base_alpha)[0], crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    c_sb_ev = study.evaluate_simulation(run_unified_experiment(study._with_stress(cfg_c, fric_mult=1.5, extra_lag=1), ma, panel, bt_stock, arrays, vols, res_base_alpha)[0], crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    a00_s15_ev = study.evaluate_simulation(run_unified_experiment(study._with_stress(cfg_a00, fric_mult=1.5), ma, panel, bt_stock, arrays, vols, None)[0], crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    a00_sl1_ev = study.evaluate_simulation(run_unified_experiment(study._with_stress(cfg_a00, extra_lag=1), ma, panel, bt_stock, arrays, vols, None)[0], crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    a00_sb_ev = study.evaluate_simulation(run_unified_experiment(study._with_stress(cfg_a00, fric_mult=1.5, extra_lag=1), ma, panel, bt_stock, arrays, vols, None)[0], crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    exp_rows[0]["stress_15x_cagr"] = round(a00_s15_ev["eval_2006_2025"]["cagr_252_pct_raw"], 4)
    exp_rows[0]["stress_lag1_cagr"] = round(a00_sl1_ev["eval_2006_2025"]["cagr_252_pct_raw"], 4)
    exp_rows[0]["stress_both_cagr"] = round(a00_sb_ev["eval_2006_2025"]["cagr_252_pct_raw"], 4)
    exp_rows[2]["stress_15x_cagr"] = round(c_s15_ev["eval_2006_2025"]["cagr_252_pct_raw"], 4)
    exp_rows[2]["stress_lag1_cagr"] = round(c_sl1_ev["eval_2006_2025"]["cagr_252_pct_raw"], 4)
    exp_rows[2]["stress_both_cagr"] = round(c_sb_ev["eval_2006_2025"]["cagr_252_pct_raw"], 4)

    print("[4/6] Re-running pending E1/E4/E6/E7 (R5) with MATCHED A00 baselines on v4 ledger...", flush=True)
    pending_specs = [
        ("E1", "E1_CORE_5_ONLY", replace(cfg_c, candidate_id="E1_CORE_5_ONLY", e1_bucket_mode="CORE_5"), res_base_alpha, ev_a00),
        ("E1", "E1_SECTORS_6_ONLY", replace(cfg_c, candidate_id="E1_SECTORS_6_ONLY", e1_bucket_mode="SECTORS_6"), res_base_alpha, ev_a00),
        ("E4", "E4_LINEAR", replace(cfg_c, candidate_id="E4_LINEAR", e4_weight_scheme="LINEAR"), res_base_alpha, ev_a00),
        ("E4", "E4_EQUAL", replace(cfg_c, candidate_id="E4_EQUAL", e4_weight_scheme="EQUAL"), res_base_alpha, ev_a00),
        ("E6a", "E6A_CASH_ZERO", replace(cfg_c, candidate_id="E6A_CASH_ZERO", e6_cash_mode="ZERO"), res_base_alpha, ev_a00),
        ("E6a", "E6A_CASH_SHORT_ETF", replace(cfg_c, candidate_id="E6A_CASH_SHORT_ETF", e6_cash_mode="SHORT_ETF_PROXY"), res_base_alpha, ev_a00),
        ("E6b", "E6B_FX_UNHEDGED", replace(cfg_c, candidate_id="E6B_FX_UNHEDGED", e6_fx_hedge_mode="UNHEDGED"), res_base_alpha, ev_a00),
        ("E6b", "E6B_FX_FIXED_50", replace(cfg_c, candidate_id="E6B_FX_FIXED_50", e6_fx_hedge_mode="FIXED_50"), res_base_alpha, ev_a00),
        ("E6c", "E6C_LEV_100", replace(cfg_c, candidate_id="E6C_LEV_100", max_gross_leverage=1.00), res_base_alpha, ev_a00),
    ]
    for grp, nm, ec, rsl, ref_ev in pending_specs:
        rr, tt = run_unified_experiment(ec, ma, panel, bt_stock, arrays, vols, rsl)
        row_out = _eval_row(grp, nm, ec, rr, tt, ref_ev, res_a00.daily_returns)
        exp_rows.append(row_out)
        print(f"  [{grp}] {nm}: cagr={row_out['eval_cagr_pct']:.4f}% ΔA00={row_out['delta_vs_matched_a00_pp']:+.4f}%p wins={row_out['wins_of_20']}/20 mdd={row_out['mdd_pct']:.2f}%", flush=True)

    # E7 matched-baseline runs (offsets 0/4/8, extra lag 0/1/2, capital 10M/100M/1B)
    for off in (0, 4, 8):
        a00_m = replace(cfg_a00, candidate_id=f"A00_OFF_{off}", rebalance_offset_bars=off)
        c_m = replace(cfg_c, candidate_id=f"E7_OFF_{off}", rebalance_offset_bars=off)
        ra, _ = run_unified_experiment(a00_m, ma, panel, bt_stock, arrays, vols, None)
        ea = study.evaluate_simulation(ra, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
        rc, tc = run_unified_experiment(c_m, ma, panel, bt_stock, arrays, vols, res_base_alpha)
        exp_rows.append(_eval_row("E7_OFFSET", c_m.candidate_id, c_m, rc, tc, ea, ra.daily_returns))
    for lag in (1, 2):
        a00_m = replace(cfg_a00, candidate_id=f"A00_LAG_{lag}", extra_exec_lag_bars=lag)
        c_m = replace(cfg_c, candidate_id=f"E7_LAG_{lag}", extra_exec_lag_bars=lag)
        ra, _ = run_unified_experiment(a00_m, ma, panel, bt_stock, arrays, vols, None)
        ea = study.evaluate_simulation(ra, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
        rc, tc = run_unified_experiment(c_m, ma, panel, bt_stock, arrays, vols, res_base_alpha)
        exp_rows.append(_eval_row("E7_LAG", c_m.candidate_id, c_m, rc, tc, ea, ra.daily_returns))
    for cap in (10_000_000.0, 100_000_000.0, 1_000_000_000.0):
        lbl = f"{int(cap // 1_000_000)}M"
        a00_m = replace(cfg_a00, candidate_id=f"A00_CAP_{lbl}", initial_capital_krw=cap)
        c_m = replace(cfg_c, candidate_id=f"E7_CAP_{lbl}", initial_capital_krw=cap)
        ra, _ = run_unified_experiment(a00_m, ma, panel, bt_stock, arrays, vols, None)
        ea = study.evaluate_simulation(ra, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
        rc, tc = run_unified_experiment(c_m, ma, panel, bt_stock, arrays, vols, res_base_alpha)
        exp_rows.append(_eval_row("E7_CAP", c_m.candidate_id, c_m, rc, tc, ea, ra.daily_returns))

    exp_df = pd.DataFrame(exp_rows)
    exp_df.to_csv(out_dir / "v4_experiments.csv", index=False)

    print("[5/6] Re-running W6 60-day Replay (with BROAD_ETF fix for SECTOR/CREDIT/RATES!) + allocation_bridge...", flush=True)
    w6_out, fault_res = replay_accounts(
        out_dir, bt_ref, ma, panel, stk_syms, replay_cfg, replay_targets,
    )

    print("[6/6] Saving manifest & v4_summary.json...", flush=True)
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Synthetic data in the results")
    manifest = capture_run_manifest(
        repo_root=ROOT,
        command=(f"python -m scripts.research_return_improvement.v4_audit_and_experiments --run-id {args.run_id} "
                 f'--schedule "{args.schedule}"' + (f' --timestamp-events "{args.timestamp_events}"' if args.timestamp_events else "")),
        input_paths=[
            args.schedule,
            *([args.timestamp_events] if args.timestamp_events else []),
            ROOT / "scratch/return_improvement_study/week4/stock_cache_manifest.csv",
            ROOT / "scratch" / "recovery-sp500-indicators.db",
            ROOT / "data" / "cache" / "stock_universe_30yr",
            ROOT / "data" / "cache" / "historical_30yr",
        ],
        configs=[cfg_a00, cfg_a10, cfg_a11, cfg_c],
        calendar_info={"bars": int(len(calendar)), "start": str(calendar[0].date()), "end": str(calendar[-1].date())},
    )
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    summary = {
        "run_id": str(args.run_id),
        "elapsed_sec": round(time.perf_counter() - t0, 1),
        "input_file_count": manifest["input_file_count"],
        "universe_audit": univ_summary,
        "global_local_regime_conflict_pct": conflict_pct,
        "regime_observations": int(len(reg_df)),
        "regime_unknown": int(reg_df.global_local_conflict.isna().sum()),
        "timestamp_status_counts": sig_audit_df.timestamp_status.value_counts().to_dict(),
        "experiment_rows": len(exp_rows),
        "r1_risk_down_summary": r1_summary,
        "active_proxies_in_c": active_proxies,
        "experiments": exp_rows,
        "w6_replay": w6_out,
        "fault_injection_checks": fault_res,
    }
    (out_dir / "v4_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"=== V4 COMPLETE in {summary['elapsed_sec']:.1f}s -> {out_dir / 'v4_summary.json'} ===", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
