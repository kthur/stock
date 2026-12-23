"""V5 Follow-Through Suite (P0 data/exec, P1 true R1 counterfactual & 6 single-strategy rules, P2 27-cell grid).

Strictly non-destructive: writes all outputs into a fresh directory under scratch/return_improvement_v5/.
No synthetic OHLCV, no fabricated proxy ETF/FX prices, no fabricated timestamps, shadow_only=True.
"""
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
from scripts.research_return_improvement import v4_audit_and_experiments as audit
from scripts.research_return_improvement.config import (
    CORE_5,
    ExperimentConfig,
    build_strategy_provenance_table,
    file_sha256,
)
from scripts.research_return_improvement.instrument_map import (
    INDEX_TO_DOCUMENTED_ETF_PROXY,
    build_instrument_map,
)
from scripts.research_return_improvement.market_adaptation import (
    SINGLE_STRATEGY_LOCAL_RULES,
    local_breadth,
    single_strategy_local_adjustments,
)
from scripts.research_return_improvement.strategy_observations import score_frames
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
from src.backtest.historical_30yr_backtester import (
    Historical30YrBacktester,
    MARKET_CURRENCY_MAP,
)
from src.backtest.historical_30yr_pipeline import HistoricalDataPipeline
from src.backtest.historical_stock_universe_backtester import (
    HistoricalStockUniverseBacktester,
)
from src.backtest.historical_stock_universe_pipeline import (
    HistoricalStockUniversePipeline,
    MultiStockPanel,
    _mask_withdrawn_fundamentals,
    align_fundamentals_causally,
    is_krx_market,
)
from src.backtest.multi_asset_engine import asset_to_sleeve
from src.execution.oms_safety_gates import OMSSafetyGatekeeper

MANIFEST_PATH = ROOT / "scratch" / "return_improvement_study" / "week4" / "stock_cache_manifest.csv"
CACHE_DIR_STOCK = ROOT / "data" / "cache" / "stock_universe_30yr"
INDICATORS_DB = ROOT / "scratch" / "recovery-sp500-indicators.db"

SINGLE_STRAT_ORDER: Tuple[str, ...] = (
    "vcp_rule",
    "range_expansion_breakout",
    "mq_factor",
    "stat_arb",
    "short_term_reversal",
    "dual_correction",
)

DUP_GROUPS: Dict[str, Tuple[str, ...]] = {
    "G1_BREAKOUT": ("vcp_rule", "vcp_ml", "range_expansion_breakout"),
    "G2_MEAN_REV": ("stat_arb", "short_term_reversal", "dual_correction"),
    "G3_EARNINGS_EVENT": ("event_driven", "arm_factor", "earnings_tone_drift", "sue_sur_decay"),
    "G4_FLOW": ("order_flow", "inst_foreign_sector", "stealth_accumulation", "sentiment_divergence"),
}

SIGNAL_CONTRACT_COLS: Tuple[str, ...] = (
    "strategy_key",
    "model_version",
    "source_kind",
    "market",
    "symbol",
    "available_at",
    "decision_at",
    "first_fill_at",
    "label_end_at",
    "global_regime",
    "local_asof",
    "local_trend",
    "raw_score",
    "weight_before",
    "weight_after",
    "reason",
)


def _load_purged_schedule(schedule_path: Path) -> Dict[int, Set[str]]:
    raw = json.loads(schedule_path.read_text(encoding="utf-8"))["purge_20_trading_days_diag"]
    schedule: Dict[int, Set[str]] = {}
    for y in range(2006, 2027):
        rec = raw[str(y)]
        gap = int(rec.get("actual_purge_gap_trading_days") or 0)
        if gap < 20:
            raise ValueError(f"Insufficient purge gap for {y}: {gap}")
        schedule[y] = set(rec["drops"])
    return schedule


def _circular_block_bootstrap_ci(
    cand_ret: pd.Series,
    base_ret: pd.Series,
    *,
    n_draws: int = 10_000,
    block_months: int = 12,
    seed: int = 736,
) -> Dict[str, Optional[float]]:
    """Circular 12-month block bootstrap on matched daily excess returns (2006-2025, seed=736)."""
    c, b = audit._aligned_eval(cand_ret, base_ret)
    months = [
        (c_grp.to_numpy(dtype=np.float64), b_grp.to_numpy(dtype=np.float64))
        for (_, c_grp), (_, b_grp) in zip(
            c.groupby(c.index.to_period("M")),
            b.groupby(b.index.to_period("M")),
            strict=True,
        )
    ]
    n_m = len(months)
    if n_m < block_months:
        return {"ci_low_pp": None, "ci_high_pp": None, "median_pp": None, "n_draws": 0}
    m_days = np.array([len(x[0]) for x in months], dtype=np.int64)
    m_log_c = np.array([np.sum(np.log1p(x[0])) for x in months], dtype=np.float64)
    m_log_b = np.array([np.sum(np.log1p(x[1])) for x in months], dtype=np.float64)
    # Precompute circular 12-month block sums
    blk_days = np.array([sum(m_days[(s + k) % n_m] for k in range(block_months)) for s in range(n_m)], dtype=np.float64)
    blk_lc = np.array([sum(m_log_c[(s + k) % n_m] for k in range(block_months)) for s in range(n_m)], dtype=np.float64)
    blk_lb = np.array([sum(m_log_b[(s + k) % n_m] for k in range(block_months)) for s in range(n_m)], dtype=np.float64)
    n_pick = max(1, n_m // block_months)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n_m, size=(n_draws, n_pick))
    tot_d = blk_days[idx].sum(axis=1)
    cagr_c = (np.exp(blk_lc[idx].sum(axis=1) * (252.0 / tot_d)) - 1.0) * 100.0
    cagr_b = (np.exp(blk_lb[idx].sum(axis=1) * (252.0 / tot_d)) - 1.0) * 100.0
    diff = cagr_c - cagr_b
    q025, q50, q975 = np.percentile(diff, [2.5, 50.0, 97.5])
    return {
        "ci_low_pp": round(float(q025), 4),
        "median_pp": round(float(q50), 4),
        "ci_high_pp": round(float(q975), 4),
        "n_draws": int(n_draws),
    }


def _audit_missing_41(panel_76: MultiStockPanel, pipe: HistoricalStockUniversePipeline) -> pd.DataFrame:
    """Audits all 41 symbols excluded from strict-76 without inventing any missing prices."""
    mdf = pd.read_csv(MANIFEST_PATH, dtype={"symbol": str}).drop_duplicates(subset=["symbol"])
    strict_set = set(panel_76.symbols)
    rows: List[Dict[str, Any]] = []
    for r in mdf.itertuples():
        sym = str(r.symbol)
        if sym in strict_set:
            continue
        mkt = str(r.market)
        pq = CACHE_DIR_STOCK / f"{mkt}_{sym}.parquet"
        meta = pipe.universe.get_listing_metadata(sym)
        pq_exists = pq.is_file()
        pq_rows = 0
        pq_start = ""
        pq_end = ""
        anomaly_note = ""
        if pq_exists:
            df = pd.read_parquet(pq)
            pq_rows = int(len(df))
            if not df.empty:
                pq_start = str(df.index.min().date())
                pq_end = str(df.index.max().date())
                if "close" in df.columns:
                    c_max = float(pd.to_numeric(df["close"], errors="coerce").max())
                    c_min = float(pd.to_numeric(df["close"], errors="coerce").min())
                    if c_max >= 5_000_000.0:
                        anomaly_note = f"EXTREME_ADJ_CLOSE_MAX={c_max:.0f}_MIN={c_min:.0f}"
        d_date = "" if pd.isna(r.delisting_date) else str(r.delisting_date)
        reason = (
            "PARTIAL_POST_LISTING_REAL_PARQUET_EXISTS_START_AFTER_LISTING"
            if pq_exists
            else "NO_LOCAL_PARQUET_DB_UNVERIFIED"
        )
        rows.append({
            "symbol": sym,
            "market": mkt,
            "manifest_status": str(r.status),
            "manifest_source": str(r.source),
            "parquet_exists": pq_exists,
            "parquet_rows": pq_rows,
            "parquet_start": pq_start,
            "parquet_end": pq_end,
            "listing_date": "" if pd.isna(r.listing_date) else str(r.listing_date),
            "delisting_date": d_date,
            "is_delisted": bool(d_date),
            "delisting_reason": str(meta.delisting_reason or "") if meta else "",
            "registry_terminal_loss_pct": float(meta.terminal_loss_pct) if (meta and d_date) else None,
            "audit_reason": reason,
            "data_quality_note": anomaly_note,
        })
    return pd.DataFrame(rows).sort_values(["parquet_exists", "is_delisted", "market", "symbol"], ascending=[False, False, True, True])


def _build_expanded_real_panel(
    panel_76: MultiStockPanel,
    pipe: HistoricalStockUniversePipeline,
    missing_41_df: pd.DataFrame,
    *,
    start_date: str = "1996-01-01",
    end_date: str = "2026-08-31",
) -> Tuple[MultiStockPanel, List[str]]:
    """Adds ONLY the 15 real PARTIAL_POST_LISTING parquets with ZERO synthetic backfill."""
    req_start = pd.Timestamp(start_date)
    req_end = pd.Timestamp(end_date)
    price_tensor = {k: v.copy() for k, v in panel_76.price_tensor.items()}
    sector_map = dict(panel_76.sector_map)
    market_map = dict(panel_76.market_map)
    currency_map = dict(panel_76.currency_map)
    fund_panel = dict(panel_76.fundamentals_panel)
    delisting_reg = dict(panel_76.delisting_registry)
    added: List[str] = []

    partial_rows = missing_41_df[missing_41_df["parquet_exists"] &
                                 missing_41_df["manifest_status"].eq("PARTIAL_POST_LISTING")]
    for r in partial_rows.itertuples():
        sym = str(r.symbol)
        mkt = str(r.market)
        pq = CACHE_DIR_STOCK / f"{mkt}_{sym}.parquet"
        meta = pipe.universe.get_listing_metadata(sym)
        if meta is None or not pq.is_file():
            continue
        raw_df = pd.read_parquet(pq)
        raw_df = raw_df.sort_index()
        stock_end = min(req_end, meta.delisting_date) if meta.delisting_date is not None else req_end
        df_slice = raw_df[(raw_df.index >= max(req_start, meta.listing_date)) & (raw_df.index <= stock_end)].copy()
        if df_slice.empty:
            continue
        fund_df = pipe._load_stock_fundamentals(sym, meta)
        df_slice = align_fundamentals_causally(df_slice, fund_df, is_krx=is_krx_market(meta.market))
        df_slice = _mask_withdrawn_fundamentals(sym, pipe._compute_vectorized_features(df_slice, meta))
        price_tensor[sym] = df_slice
        sector_map[sym] = meta.sector
        market_map[sym] = meta.market
        currency_map[sym] = str(meta.currency or "KRW").upper()
        fund_panel[sym] = fund_df
        delisting_reg[sym] = meta
        added.append(sym)

    all_syms = sorted(price_tensor.keys())
    master_dates = panel_76.dates
    adv_dict = {
        s: (price_tensor[s]["adv_20d"] if "adv_20d" in price_tensor[s].columns else pd.Series(1e7, index=price_tensor[s].index))
        for s in all_syms
    }
    adv_df = pd.DataFrame(adv_dict, index=master_dates).ffill().fillna(1e6).clip(lower=100.0)
    for sym in all_syms:
        meta = delisting_reg.get(sym)
        if meta is not None and sym in adv_df.columns:
            active_mask = master_dates >= meta.listing_date
            if meta.delisting_date is not None:
                active_mask = active_mask & (master_dates < meta.delisting_date)
            # Also zero-out pre-real-cache dates so partial stocks have NO backfilled ADV
            first_obs = price_tensor[sym].index.min()
            active_mask = active_mask & (master_dates >= first_obs)
            adv_df.loc[~active_mask, sym] = 100.0

    panel_91 = MultiStockPanel(
        dates=master_dates,
        symbols=all_syms,
        price_tensor=price_tensor,
        adv_matrix=adv_df,
        sector_map=sector_map,
        market_map=market_map,
        fundamentals_panel=fund_panel,
        delisting_registry=delisting_reg,
        currency_map=currency_map,
        fx_matrix=panel_76.fx_matrix,
    )
    return panel_91, sorted(added)


def _missing_delisted_haircut_table(missing_41_df: pd.DataFrame) -> pd.DataFrame:
    """Analytical scenario table ONLY (not recovered prices) for the 26 unavailable delisted stocks."""
    unavail = missing_41_df[(~missing_41_df["parquet_exists"]) & (missing_41_df["is_delisted"])].copy()
    unavail["delist_year"] = pd.to_datetime(unavail["delisting_date"], errors="coerce").dt.year
    in_eval = unavail[(unavail["delist_year"] >= 2006) & (unavail["delist_year"] <= 2025)]
    n_eval = int(len(in_eval))
    by_year = in_eval.groupby("delist_year")["symbol"].apply(lambda s: ",".join(sorted(s))).to_dict()
    rows: List[Dict[str, Any]] = []
    for avg_w_pct in (0.5, 1.0, 2.0, 5.0):
        # Analytical full-loss (-100%) per delisted name during 2006-2025: annualized drag approx
        cum_factor = (1.0 - avg_w_pct / 100.0) ** n_eval
        ann_drag_pp = (cum_factor ** (1.0 / 20.0) - 1.0) * 100.0
        rows.append({
            "scenario_label": f"SCENARIO_ONLY_UNAVAILABLE_DELISTED_W{avg_w_pct:.1f}PCT",
            "unavailable_delisted_total": int(len(unavail)),
            "unavailable_delisted_2006_2025": n_eval,
            "assumed_weight_per_name_pct": avg_w_pct,
            "assumed_terminal_loss_pct": -100.0,
            "approx_20y_cum_drag_pct": round((cum_factor - 1.0) * 100.0, 4),
            "approx_ann_cagr_drag_pp": round(ann_drag_pp, 4),
            "eval_events_by_year": json.dumps(by_year, ensure_ascii=False),
            "note": "ANALYTICAL_SCENARIO_ONLY_NOT_RECOVERED_PRICES",
        })
    return pd.DataFrame(rows)


def _compute_vols(panel: MultiStockPanel, symbols: List[str], calendar: pd.DatetimeIndex) -> pd.DataFrame:
    close = panel.get_close_matrix()[symbols]
    return (
        close.pct_change(fill_method=None)
        .rolling(20, min_periods=5)
        .std()
        .mul(np.sqrt(252.0))
        .shift(1)
        .reindex(calendar)
        .fillna(0.25)
    )


def _build_w6_lookups(
    bt_ref: Historical30YrBacktester,
    pipe_ma: HistoricalDataPipeline,
    panel: MultiStockPanel,
    ma_dates: pd.DatetimeIndex,
    dates_60: List[pd.Timestamp],
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    ma_cols = list(bt_ref._active_markets())
    stk_syms = list(panel.symbols)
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

    proxy_adv: Dict[str, pd.Series] = {}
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

    price_lookup: Dict[str, Dict[str, float]] = {}
    fx_lookup: Dict[str, Dict[str, float]] = {}
    adv_lookup: Dict[str, Dict[str, float]] = {}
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
                prev_a = proxy_adv[m].loc[proxy_adv[m].index < dt].dropna()
                if not prev_a.empty and dt in proxy_adv[m].index:
                    adv_d[m] = float(prev_a.iloc[-1])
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
    return inst_specs, asset_meta, price_lookup, fx_lookup, adv_lookup


def _build_execution_gap_plan(
    waterfall_c: pd.DataFrame,
    waterfall_r3: pd.DataFrame,
    inst_specs: Dict[str, Any],
    ref_date: str = "2026-06-17",
) -> pd.DataFrame:
    c_day = waterfall_c[(waterfall_c["date"] == ref_date) & (waterfall_c["stage"] != "FILLED") & (waterfall_c["signal_weight"] > 0)].copy()
    r3_map = waterfall_r3[waterfall_r3["date"] == ref_date].set_index("symbol")["signal_weight"].to_dict()
    rows: List[Dict[str, Any]] = []
    for r in c_day.itertuples():
        spec = inst_specs.get(r.symbol)
        ccy = str(r.currency)
        proxy = INDEX_TO_DOCUMENTED_ETF_PROXY.get(r.symbol) or (spec.documented_proxy_ticker if spec else None) or ""
        fx_src = spec.fx_source if spec else "UNKNOWN"
        if r.stage == "INSTRUMENT_MAP":
            need_fx = f"SPOT_FX_{ccy}KRW" if fx_src == "MISSING_SPOT_FX" else "FX_ALREADY_AVAILABLE"
            remediation = f"WIRE_ETF_PROXY({proxy})_AND_{need_fx}" if proxy else f"DEDICATED_INSTRUMENT_AND_{need_fx}"
            data_status = "BLOCKED_NO_LOCAL_ETF_OR_FX_PARQUET"
        elif r.stage == "LOT_FLOOR_DELTA":
            remediation = "CAPITAL_SCALE_OR_FRACTIONAL_VENUE_OR_CONCENTRATED_BUCKET"
            data_status = "BELOW_1_LOT_AT_100M_KRW"
        else:
            remediation = f"CHECK_{r.stage}"
            data_status = str(r.reason)
        rows.append({
            "ref_date": ref_date,
            "symbol": r.symbol,
            "stage": r.stage,
            "reason": r.reason,
            "currency": ccy,
            "fx_source": fx_src,
            "c_target_weight_pct": round(float(r.signal_weight) * 100.0, 4),
            "c_target_krw": round(float(r.signal_krw), 0),
            "r3_target_weight_pct": round(float(r3_map.get(r.symbol, 0.0)) * 100.0, 4),
            "documented_proxy_ticker": proxy,
            "remediation_action": remediation,
            "current_data_status": data_status,
        })
    return pd.DataFrame(rows).sort_values(["stage", "c_target_weight_pct"], ascending=[True, False])


def _risk_components(twin_pct: float, delta_pp: float) -> Dict[str, float]:
    """Split signed path differences by direction AND sign of the comparison return."""
    weak = twin_pct < 0
    return {
        "avoided_loss": max(delta_pp, 0.0) if weak else 0.0,
        "extra_loss": min(delta_pp, 0.0) if weak else 0.0,
        "missed_rebound": min(delta_pp, 0.0) if not weak else 0.0,
        "extra_gain": max(delta_pp, 0.0) if not weak else 0.0,
    }


def _run_r1_true_counterfactual(
    cfg_a10: ExperimentConfig,
    pipe_ma: HistoricalDataPipeline,
    panel_76: MultiStockPanel,
    bt_stock_76: HistoricalStockUniverseBacktester,
    arrays_76: Dict[str, Any],
    vols_76: pd.DataFrame,
    *,
    event_dates: Optional[Set[str]] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
    """True R1 counterfactual: clone simulation and suppress ONLY that single bar's fast-cut."""
    res_a10, tel_a10 = run_unified_experiment(
        cfg_a10, pipe_ma, panel_76, bt_stock_76, arrays_76, vols_76, None,
        capture_risk_down_events=True, capture_daily_eq_weights=True,
    )
    events = [e for e in (tel_a10.get("risk_down_events") or []) if 2006 <= int(str(e["date"])[:4]) <= 2025]
    if event_dates is not None:
        events = [e for e in events if e["date"] in event_dates]
        if not events or {e["date"] for e in events} != event_dates:
            raise ValueError("Requested R1 event not on the A10 decision calendar")
    a10_ret = res_a10.daily_returns.to_numpy(dtype=np.float64)
    a10_fric = res_a10.friction_bps_series.to_numpy(dtype=np.float64)
    a10_eqw = {int(x["bar_idx"]): (str(x["date"]), float(x["held_eq_w"]), bool(x["filled_today"]))
               for x in (tel_a10.get("daily_eq_weights") or [])}
    ret_idx = res_a10.daily_returns.index

    rows: List[Dict[str, Any]] = []
    for ev in events:
        bi = int(ev["bar_idx"])
        ts = pd.Timestamp(ev["date"])
        pos = int(ret_idx.searchsorted(ts, side="right"))  # strictly AFTER signal close
        stop_b = min(len(res_a10.equity_curve) - 1, bi + 65)
        res_tw, _ = run_unified_experiment(
            cfg_a10, pipe_ma, panel_76, bt_stock_76, arrays_76, vols_76, None,
            suppress_risk_down_bars={bi}, stop_after_bar=stop_b,
        )
        tw_ret = res_tw.daily_returns.to_numpy(dtype=np.float64)
        tw_fric = res_tw.friction_bps_series.to_numpy(dtype=np.float64)
        if (ts not in ret_idx or pos != bi or not res_tw.daily_returns.index.equals(ret_idx[:len(tw_ret)])
                or not np.array_equal(a10_ret[:pos], tw_ret[:pos])
                or not np.array_equal(a10_fric[:pos], tw_fric[:pos])):
            raise ValueError(f"R1 baseline and replay differ before the intervention on {ts}")

        is_actual_red = bool(ev["new_eq"] < ev["prev_eq"])
        row: Dict[str, Any] = {
            "date": ev["date"],
            "year": int(str(ev["date"])[:4]),
            "bar_idx": bi,
            "regime": ev["regime"],
            "is_crisis": bool(ev["is_crisis"]),
            "triggered_rd": bool(ev.get("triggered_rd", False)),
            "cohort_risk_down": bool(ev.get("cohort_risk_down", False)),
            "actual_reduction": is_actual_red,
            "in_2021_2025": 2021 <= int(str(ev["date"])[:4]) <= 2025,
            "prev_eq": ev["prev_eq"],
            "new_eq": ev["new_eq"],
            "eq_delta": round(float(ev["new_eq"]) - float(ev["prev_eq"]), 4),
            "vix": ev["vix"],
            "breadth": ev["breadth"],
        }
        for h in (5, 20, 60):
            end_i = pos + h
            if end_i <= min(len(a10_ret), len(tw_ret)) and ret_idx[end_i - 1].year <= 2025:
                r_a10 = (float(np.prod(1.0 + a10_ret[pos:end_i])) - 1.0) * 100.0
                r_tw = (float(np.prod(1.0 + tw_ret[pos:end_i])) - 1.0) * 100.0
                diff_pp = r_a10 - r_tw
                extra_bps = float(np.sum(a10_fric[pos:end_i]) - np.sum(tw_fric[pos:end_i]))
                row[f"a10_{h}d_pct"] = round(r_a10, 4)
                row[f"twin_no_cut_{h}d_pct"] = round(r_tw, 4)
                row[f"causal_diff_{h}d_pp"] = round(diff_pp, 4)
                for field, value in _risk_components(r_tw, diff_pp).items():
                    row[f"{field}_{h}d_pp"] = round(value, 4)
                row[f"extra_fric_{h}d_bps"] = round(extra_bps, 2)
            else:
                for col in (f"a10_{h}d_pct", f"twin_no_cut_{h}d_pct", f"causal_diff_{h}d_pp",
                            f"avoided_loss_{h}d_pp", f"missed_rebound_{h}d_pp", f"extra_fric_{h}d_bps",
                            f"extra_loss_{h}d_pp", f"extra_gain_{h}d_pp"):
                    row[col] = None

        # First re-buy & full restoration dates on A10 actual equity weight trajectory
        first_rebuy = ""
        days_rebuy = None
        full_restore = ""
        days_restore = None
        if is_actual_red:
            prev_target = float(ev["prev_eq"])
            for k in range(bi + 2, stop_b + 1):
                cur_x = a10_eqw.get(k)
                prv_x = a10_eqw.get(k - 1)
                if cur_x is None or prv_x is None or cur_x[0] >= "2026":
                    continue
                if not first_rebuy and cur_x[2] and cur_x[1] > prv_x[1] + 0.01:
                    first_rebuy = cur_x[0]
                    days_rebuy = k - bi
                if not full_restore and cur_x[1] >= prev_target - 0.01:
                    full_restore = cur_x[0]
                    days_restore = k - bi
        row["first_rebuy_date"] = first_rebuy
        row["days_to_first_rebuy"] = days_rebuy
        row["full_restore_date"] = full_restore
        row["days_to_full_restore"] = days_restore
        rows.append(row)

    df = pd.DataFrame(rows)
    def _grp_stats(lbl: str, sub: pd.DataFrame) -> Dict[str, Any]:
        out: Dict[str, Any] = {"group": lbl, "n_events": int(len(sub))}
        for h in (5, 20, 60):
            cd = sub[f"causal_diff_{h}d_pp"].dropna() if len(sub) else pd.Series(dtype=float)
            al = sub[f"avoided_loss_{h}d_pp"].dropna() if len(sub) else pd.Series(dtype=float)
            mr = sub[f"missed_rebound_{h}d_pp"].dropna() if len(sub) else pd.Series(dtype=float)
            ef = sub[f"extra_fric_{h}d_bps"].dropna() if len(sub) else pd.Series(dtype=float)
            out[f"mean_causal_{h}d_pp"] = round(float(cd.mean()), 4) if len(cd) else None
            out[f"complete_{h}d"] = len(cd)
            for field in ("extra_loss", "extra_gain"):
                col = f"{field}_{h}d_pp"
                out[f"sum_{col}"] = round(float(sub[col].sum()), 4) if len(cd) else None
            out[f"sum_avoided_loss_{h}d_pp"] = round(float(al.sum()), 4) if len(al) else None
            out[f"sum_missed_rebound_{h}d_pp"] = round(float(mr.sum()), 4) if len(mr) else None
            out[f"win_rate_{h}d_pct"] = round(float((cd > 0).mean() * 100.0), 1) if len(cd) else None
            out[f"mean_extra_fric_{h}d_bps"] = round(float(ef.mean()), 2) if len(ef) else None
        out["median_days_rebuy"] = float(sub["days_to_first_rebuy"].dropna().median()) if sub["days_to_first_rebuy"].notna().any() else None
        out["median_days_restore"] = float(sub["days_to_full_restore"].dropna().median()) if sub["days_to_full_restore"].notna().any() else None
        return out

    summary_df = pd.DataFrame([
        _grp_stats("ALL_EVENTS", df),
        _grp_stats("ACTUAL_REDUCTIONS", df[df["actual_reduction"]]),
        _grp_stats("NON_REDUCTIONS", df[~df["actual_reduction"]]),
        _grp_stats("CRISIS_FLAGGED", df[df["is_crisis"]]),
        _grp_stats("NON_CRISIS_REDUCTIONS", df[df["actual_reduction"] & (~df["is_crisis"])]),
        _grp_stats("RECENT_2021_2025_ALL", df[df["in_2021_2025"]]),
        _grp_stats("RECENT_2021_2025_REDUCTIONS", df[df["in_2021_2025"] & df["actual_reduction"]]),
        _grp_stats("RECENT_NON_CRISIS_REDUCTIONS", df[df.in_2021_2025 & df.actual_reduction & ~df.is_crisis]),
    ])
    ev_a10 = study.evaluate_simulation(res_a10, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    return df, summary_df, {"a10_eval_cagr_pct": ev_a10["eval_2006_2025"]["cagr_252_pct"]}


def _top_overlap(pair: pd.DataFrame, k: int) -> Tuple[float, float]:
    """Expected overlap under independent tie breaks, plus excess over random selection."""
    n = len(pair)
    if not 0 < k < n:
        return np.nan, np.nan
    # Fractional membership makes boundary ties invariant to symbol order.
    x = pair.to_numpy(dtype=float)
    limit = np.partition(x, n - k, axis=0)[n - k]
    above, tied = x > limit, x == limit
    membership = above + tied * ((k - above.sum(axis=0)) / tied.sum(axis=0))
    overlap = float(membership[:, 0] @ membership[:, 1]) / k * 100
    return overlap, overlap - 100 * k / n


def _compute_group_overlap(
    panel: MultiStockPanel,
    bt: HistoricalStockUniverseBacktester,
    cache: Dict[str, pd.DataFrame],
    signal_keys: List[Tuple[str, str]],
) -> pd.DataFrame:
    """Computes pairwise top-5 and top-25% overlap across V5 §7.2 #4 duplicate strategy groups."""
    markets = pd.Series(panel.market_map)
    acc: Dict[Tuple[str, str, str, str], List[Tuple[float, ...]]] = {}
    for _, _, frame in score_frames(panel, bt, cache, signal_keys):
        for market, x in frame.groupby(markets.reindex(frame.index)):
            if market not in CORE_5 or len(x) < 5:
                continue
            for gname, members in DUP_GROUPS.items():
                avail = [m for m in members if m in x.columns and x[m].notna().sum() >= 5 and x[m].nunique() > 1]
                for i in range(len(avail)):
                    for j in range(i + 1, len(avail)):
                        s1, s2 = avail[i], avail[j]
                        pair = x[[s1, s2]].dropna()
                        if len(pair) < 5 or pair[s1].nunique() <= 1 or pair[s2].nunique() <= 1:
                            continue
                        ov5, excess5 = _top_overlap(pair, 5)
                        ovq, excessq = _top_overlap(pair, max(2, int(round(len(pair) * 0.25))))
                        sp = float(pair[s1].rank().corr(pair[s2].rank()))
                        if np.isfinite(sp):
                            acc.setdefault((gname, str(market), s1, s2), []).append((ov5, ovq, sp, excess5, excessq))
    rows: List[Dict[str, Any]] = []
    for (gname, mkt, s1, s2), vals in sorted(acc.items()):
        arr = np.asarray(vals, dtype=np.float64)
        usable = np.isfinite(arr[:, 0])
        rows.append({
            "group": gname,
            "market": mkt,
            "strategy_a": s1,
            "strategy_b": s2,
            "n_dates": int(len(arr)),
            "top5_dates": int(usable.sum()),
            "top5_overlap_pct": round(float(arr[usable, 0].mean()), 2) if usable.any() else None,
            "top5_excess_pp": round(float(arr[usable, 3].mean()), 2) if usable.any() else None,
            "top25pct_excess_pp": round(float(arr[:, 4].mean()), 2),
            "top25pct_overlap_pct": round(float(arr[:, 1].mean()), 2),
            "mean_spearman": round(float(arr[:, 2].mean()), 4),
        })
    return pd.DataFrame(rows)


def _build_signal_contract_sample(
    panel: MultiStockPanel,
    bt: HistoricalStockUniverseBacktester,
    cache: Dict[str, pd.DataFrame],
    breadth: pd.DataFrame,
    schedule: Dict[int, Set[str]],
    signal_keys: List[Tuple[str, str]],
    calendar: pd.DatetimeIndex,
) -> pd.DataFrame:
    """Emits the exact 16-column V5 §7.2 #1 signal contract sample WITHOUT fabricated timestamps."""
    catalog = build_strategy_provenance_table()
    prov = {r["strategy_key"]: r["stock_bt_implementation_type"] for r in catalog}
    proxies = {s for s, source in prov.items() if source == "BACKTEST_PRICE_VOL_PROXY"}
    horizons = {r["strategy_key"]: {"fast": 5, "medium": 10, "slow": 20}[r["tier"]] for r in catalog}
    b_map = breadth.set_index(["date", "market"]).to_dict("index")
    recent_keys = sorted(signal_keys)[-8:]  # latest 8 decision dates in 2025
    target_strats = list(prov)
    scale_maps = {s: single_strategy_local_adjustments(breadth, s, factor=0.8, confirm_bars=1) for s in SINGLE_STRAT_ORDER}
    # Reuse the scoring path. Each adjusted column describes its own independent trial.
    traces: Dict[str, Dict] = {s: {} for s in (*SINGLE_STRAT_ORDER, "R3")}
    for name, trace in traces.items():
        resolver = audit._SelectiveLazyAlphaResolver(
            panel, bt, cache, schedule, extra_drop_fn=lambda dt, reg: proxies,
            local_scales=scale_maps.get(name), score_weight_audit=trace,
        )
        for day, regime in recent_keys:
            resolver.get(pd.Timestamp(day), regime)
    rows: List[Dict[str, Any]] = []
    for day, regime, frame in score_frames(panel, bt, cache, recent_keys):
        dt = pd.Timestamp(day)
        pos = int(calendar.get_loc(dt))
        drops = schedule.get(dt.year, set())
        for mkt in CORE_5:
            syms_m = [s for s in frame.index if panel.market_map.get(s) == mkt]
            if not syms_m:
                continue
            sym = sorted(syms_m)[0]
            b_row = b_map.get((day, mkt), {})
            l_asof = str(b_row.get("local_asof") or "")
            l_trend = str(b_row.get("local_trend") or "UNKNOWN")
            for sk in target_strats:
                raw_v = frame.at[sym, sk] if sk in frame.columns else np.nan
                raw_ok = bool(pd.notna(raw_v) and np.isfinite(float(raw_v)))
                h = horizons[sk]
                label_end = ""
                if pos + h < len(calendar):
                    exit_day = calendar[pos + h]
                    exit_price = panel.price_tensor[sym]["close"].get(exit_day, np.nan)
                    if pd.notna(exit_price) and np.isfinite(exit_price) and exit_price > 0:
                        label_end = str(exit_day.date())
                trial = sk if sk in scale_maps else "R3"
                pair = traces[trial].get((day, str(regime).upper()))
                if pair is None:
                    raise ValueError(f"Missing score weight trace for {day} {trial}")
                w_before, w_after = (float(x.at[sym, sk]) if sk in x else 0.0 for x in pair)
                if sk in proxies:
                    reason = "R3_PROXY_EXCLUDED"
                elif sk in drops:
                    reason = "EXCLUDED_WF_SCHEDULE"
                elif w_before == 0:
                    reason = "NO_WEIGHT"
                elif sk in scale_maps and (day, mkt) in scale_maps[sk]:
                    reason = "LOCAL_DISCOUNT_0.8"
                else:
                    reason = "NO_DISCOUNT"
                reason += f"|TRIAL_{trial}|UNVERIFIED_AVAILABLE_AT_AND_FIRST_FILL|LABEL_END_DIAG_{h}D"
                if not raw_ok:
                    reason = f"RAW_SCORE_MISSING|{reason}"
                rows.append({
                    "strategy_key": sk,
                    "model_version": "R3_SINGLE_SCORE_WEIGHT_V6",
                    "source_kind": prov.get(sk, "UNKNOWN"),
                    "market": mkt,
                    "symbol": sym,
                    "available_at": "",   # intentionally blank: raw vendor timestamps absent
                    "decision_at": day,
                    "first_fill_at": "",  # intentionally blank: no live OMS fill timestamp
                    "label_end_at": label_end,
                    "global_regime": regime,
                    "local_asof": l_asof,
                    "local_trend": l_trend,
                    "raw_score": round(float(raw_v), 6) if raw_ok else None,
                    "weight_before": w_before,
                    "weight_after": w_after,
                    "reason": reason,
                })
    df = pd.DataFrame(rows, columns=list(SIGNAL_CONTRACT_COLS))
    return df


def _count_state_switches(breadth: pd.DataFrame, strategy_key: str, confirm_bars: int) -> Tuple[int, int]:
    """Count discounted distinct sessions and state changes, not calendar duplicates or missing days."""
    b_eval = breadth[breadth["date"].str[:4].astype(int).between(2006, 2025)]
    sc = single_strategy_local_adjustments(b_eval, strategy_key, factor=0.8, confirm_bars=confirm_bars)
    switches = discounted = 0
    for mkt, grp in b_eval.sort_values("date").groupby("market"):
        prev_on = False
        last = None
        for r in grp.itertuples():
            if (r.local_trend not in {"BULL", "BEAR", "SIDEWAYS"} or pd.isna(r.n_symbols)
                    or r.n_symbols < 5 or pd.isna(r.local_asof) or last == r.local_asof
                    or pd.Timestamp(r.date) - pd.Timestamp(r.local_asof) > pd.Timedelta(days=7)):
                continue
            last = r.local_asof
            cur_on = (r.date, mkt) in sc
            discounted += int(cur_on)
            if cur_on != prev_on:
                switches += 1
                prev_on = cur_on
    return discounted, switches


def main() -> None:
    t0 = time.time()
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, default=None)
    cli.add_argument(
        "--schedule",
        type=Path,
        default=ROOT / "scratch" / "return_improvement_v3" / "v3_baseline_20261223" / "v3_summary.json",
    )
    cli.add_argument("--skip-grid", action="store_true")
    cli.add_argument("--skip-r1", action="store_true")
    cli.add_argument("--skip-single", action="store_true")
    cli.add_argument("--skip-p0-data", action="store_true")
    cli.add_argument("--skip-w6", action="store_true")
    args = cli.parse_args()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out if args.out is not None else (ROOT / "scratch" / "return_improvement_v5" / f"followthrough_{stamp}")
    out_dir.mkdir(parents=True, exist_ok=False)
    print(f"[V5-FT] Output directory: {out_dir}", flush=True)

    schedule = _load_purged_schedule(args.schedule)
    drop_proxies = {
        r["strategy_key"]
        for r in build_strategy_provenance_table()
        if r["stock_bt_implementation_type"] == "BACKTEST_PRICE_VOL_PROXY"
    }

    ma = HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = HistoricalStockUniversePipeline(
        indicators_db_path=INDICATORS_DB,
        cache_dir=CACHE_DIR_STOCK,
        use_cache=True,
        strict_pit=True,
    )
    panel_76 = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(CORE_5), symbols_per_market=35)
    bt_ref = Historical30YrBacktester(
        data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True,
    )
    bt_ref.load_data()
    bt_ref._refresh_np_cache()
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Synthetic rows detected in base strict-76 load!")
    calendar = bt_ref._aligned_dates
    arrays_76 = build_stock_panel_calendar_and_delisting_arrays(
        panel_76, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
    )
    vols_76 = _compute_vols(panel_76, arrays_76["symbols"], calendar)
    bt_stock_76 = HistoricalStockUniverseBacktester(
        pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW", markets=list(CORE_5),
        symbols_per_market=35, enable_multi_asset_portable_alpha=False,
    )
    bt_stock_76._panel = panel_76

    cfgs = {c.candidate_id: c for c in make_experiment_configs(v3_fixes=True)}
    cfg_a00 = cfgs["EXP_A_00_BASE"]
    cfg_a10 = cfgs["EXP_A_10_NODELAY_0"]
    cfg_a11 = cfgs["EXP_A_11_NODELAY_50"]
    cfg_c = cfgs["EXP_C_NO_REDISTRIB_INCOMPLETE"]

    factor_cache_76: Dict[str, pd.DataFrame] = {}
    res_c_resolver = study._LazyAlphaResolverV3(panel_76, bt_stock_76, factor_cache_76, wf_schedule=schedule)
    res_r3_resolver = audit._SelectiveLazyAlphaResolver(
        panel_76, bt_stock_76, factor_cache_76, schedule, extra_drop_fn=lambda dt, reg: drop_proxies,
    )

    summary: Dict[str, Any] = {
        "shadow_only": True,
        "live_promotion_blocked": True,
        "schedule_path": str(args.schedule),
        "schedule_sha256": file_sha256(args.schedule),
        "strict_76_count": len(panel_76.symbols),
        "ma_synthetic_rows": int(ma.get_synthetic_row_count()),
        "stock_synthetic_rows": int(pipe.get_synthetic_row_count()),
    }

    # --- Base A00 / C / R3 runs (reused across sections) ---
    print("[1/6] Running base A00, C, R3 (capturing W6 targets & C signal keys)...", flush=True)
    res_a00_b, tel_a00_b = run_unified_experiment(
        cfg_a00, ma, panel_76, bt_stock_76, arrays_76, vols_76, None, capture_daily_targets=True,
    )
    ev_a00_b = study.evaluate_simulation(res_a00_b, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    res_c_resolver.record_signals = True
    res_c_b, tel_c_b = run_unified_experiment(
        cfg_c, ma, panel_76, bt_stock_76, arrays_76, vols_76, res_c_resolver, capture_daily_targets=True,
    )
    res_c_resolver.record_signals = False
    c_signal_keys = sorted(res_c_resolver.signal_keys)
    ev_c_b = study.evaluate_simulation(res_c_b, baseline_eval=ev_a00_b, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    res_r3_b, tel_r3_b = run_unified_experiment(
        cfg_c, ma, panel_76, bt_stock_76, arrays_76, vols_76, res_r3_resolver, capture_daily_targets=True,
    )
    ev_r3_b = study.evaluate_simulation(res_r3_b, baseline_eval=ev_a00_b, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
    print(
        f"  Base 76: A00={ev_a00_b['eval_2006_2025']['cagr_252_pct']:.4f}% "
        f"C={ev_c_b['eval_2006_2025']['cagr_252_pct']:.4f}% "
        f"R3={ev_r3_b['eval_2006_2025']['cagr_252_pct']:.4f}% "
        f"signals={len(c_signal_keys)}",
        flush=True,
    )
    summary["base_76"] = {
        "A00_cagr_pct": ev_a00_b["eval_2006_2025"]["cagr_252_pct"],
        "C_cagr_pct": ev_c_b["eval_2006_2025"]["cagr_252_pct"],
        "R3_cagr_pct": ev_r3_b["eval_2006_2025"]["cagr_252_pct"],
        "c_signal_dates": len(c_signal_keys),
    }

    # --- P0 Data: Missing 41 audit + 76 vs 91 real parquets + 008400 recovery sensitivity ---
    if not args.skip_p0_data:
        print("[2/6] P0 Data: Auditing 41 excluded stocks & testing 91 real parquets + 008400 recovery...", flush=True)
        missing_41_df = _audit_missing_41(panel_76, pipe)
        missing_41_df.to_csv(out_dir / "missing_41_audit.csv", index=False)
        haircut_df = _missing_delisted_haircut_table(missing_41_df)
        haircut_df.to_csv(out_dir / "missing_delisted_haircut_sensitivity.csv", index=False)

        panel_91, added_15 = _build_expanded_real_panel(panel_76, pipe, missing_41_df)
        assert ma.get_synthetic_row_count() == 0 and pipe.get_synthetic_row_count() == 0
        vols_91 = _compute_vols(panel_91, panel_91.symbols, calendar)
        bt_stock_91 = HistoricalStockUniverseBacktester(
            pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
            rebalance_freq_days=10, strict_pit=True, base_currency="KRW", markets=list(CORE_5),
            symbols_per_market=35, enable_multi_asset_portable_alpha=False,
        )
        bt_stock_91._panel = panel_91
        # SEPARATE factor cache for 91-stock universe (cross-section ranks differ!)
        factor_cache_91: Dict[str, pd.DataFrame] = {}
        res_c_91 = study._LazyAlphaResolverV3(panel_91, bt_stock_91, factor_cache_91, wf_schedule=schedule)
        res_r3_91 = audit._SelectiveLazyAlphaResolver(
            panel_91, bt_stock_91, factor_cache_91, schedule, extra_drop_fn=lambda dt, reg: drop_proxies,
        )

        sens_rows: List[Dict[str, Any]] = []
        for nm, ev_x, tel_x, res_x in (
            ("A00", ev_a00_b, tel_a00_b, res_a00_b),
            ("C", ev_c_b, tel_c_b, res_c_b),
            ("R3", ev_r3_b, tel_r3_b, res_r3_b),
        ):
            st = ev_x["eval_2006_2025"]
            sens_rows.append({
                "universe": "STRICT_76",
                "n_symbols": len(panel_76.symbols),
                "rec_008400": None,
                "model": nm,
                "cagr_pct": st["cagr_252_pct"],
                "delta_vs_a00_pp": round(st["cagr_252_pct_raw"] - ev_a00_b["eval_2006_2025"]["cagr_252_pct_raw"], 4),
                "sharpe": st["sharpe"],
                "mdd_pct": st["mdd_pct"],
                "vol_pct": st["ann_vol_pct"],
                "wins_of_20": ev_x.get("vs_baseline", {}).get("wins_out_of_20", 0),
                "recent_2021_2025": study._slice_cagr(res_x.daily_returns.index, res_x.daily_returns, "2021-01-01", "2025-12-31"),
                "ytd_2026_pct": ev_x["ytd_2026"]["total_net_return_pct"],
                "crises_passed": f"{ev_x['crises_passed']}/{ev_x['crises_total']}",
                "stock_weight_pct": round(tel_x["avg_stock_weight_sum"] * 100.0, 2),
                "delist_events": tel_x["delisting_events_count"],
                "held_008400_bars": tel_x["held_sym_counts"].get("008400", 0),
                "held_091990_bars": tel_x["held_sym_counts"].get("091990", 0),
                "pnl_diff_krw": tel_x["pnl_attribution_check_diff_krw"],
            })

        base_008400 = panel_91.delisting_registry.get("008400")
        ev_a00_91 = None
        for rec in (0.0, 0.2, 0.5):
            if base_008400 is not None:
                panel_91.delisting_registry["008400"] = replace(base_008400, terminal_loss_pct=(rec - 1.0))
            arrays_91 = build_stock_panel_calendar_and_delisting_arrays(
                panel_91, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
            )
            if ev_a00_91 is None:
                res_a00_91, tel_a00_91 = run_unified_experiment(cfg_a00, ma, panel_91, bt_stock_91, arrays_91, vols_91, None)
                ev_a00_91 = study.evaluate_simulation(res_a00_91, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
                st = ev_a00_91["eval_2006_2025"]
                sens_rows.append({
                    "universe": "REAL_PARQUET_91", "n_symbols": len(panel_91.symbols), "rec_008400": rec,
                    "model": "A00", "cagr_pct": st["cagr_252_pct"], "delta_vs_a00_pp": 0.0,
                    "sharpe": st["sharpe"], "mdd_pct": st["mdd_pct"], "vol_pct": st["ann_vol_pct"],
                    "wins_of_20": 0,
                    "recent_2021_2025": study._slice_cagr(res_a00_91.daily_returns.index, res_a00_91.daily_returns, "2021-01-01", "2025-12-31"),
                    "ytd_2026_pct": ev_a00_91["ytd_2026"]["total_net_return_pct"],
                    "crises_passed": f"{ev_a00_91['crises_passed']}/{ev_a00_91['crises_total']}",
                    "stock_weight_pct": round(tel_a00_91["avg_stock_weight_sum"] * 100.0, 2),
                    "delist_events": tel_a00_91["delisting_events_count"],
                    "held_008400_bars": 0, "held_091990_bars": 0,
                    "pnl_diff_krw": tel_a00_91["pnl_attribution_check_diff_krw"],
                })
            for nm, res_obj in (("C", res_c_91), ("R3", res_r3_91)):
                rx, tx = run_unified_experiment(cfg_c, ma, panel_91, bt_stock_91, arrays_91, vols_91, res_obj)
                evx = study.evaluate_simulation(rx, baseline_eval=ev_a00_91, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
                st = evx["eval_2006_2025"]
                sens_rows.append({
                    "universe": "REAL_PARQUET_91", "n_symbols": len(panel_91.symbols), "rec_008400": rec,
                    "model": nm, "cagr_pct": st["cagr_252_pct"],
                    "delta_vs_a00_pp": round(st["cagr_252_pct_raw"] - ev_a00_91["eval_2006_2025"]["cagr_252_pct_raw"], 4),
                    "sharpe": st["sharpe"], "mdd_pct": st["mdd_pct"], "vol_pct": st["ann_vol_pct"],
                    "wins_of_20": evx["vs_baseline"]["wins_out_of_20"],
                    "recent_2021_2025": study._slice_cagr(rx.daily_returns.index, rx.daily_returns, "2021-01-01", "2025-12-31"),
                    "ytd_2026_pct": evx["ytd_2026"]["total_net_return_pct"],
                    "crises_passed": f"{evx['crises_passed']}/{evx['crises_total']}",
                    "stock_weight_pct": round(tx["avg_stock_weight_sum"] * 100.0, 2),
                    "delist_events": tx["delisting_events_count"],
                    "held_008400_bars": tx["held_sym_counts"].get("008400", 0),
                    "held_091990_bars": tx["held_sym_counts"].get("091990", 0),
                    "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
                })
                print(
                    f"  91 rec={rec:.1f} {nm}: cagr={st['cagr_252_pct']:.4f}% "
                    f"held_008400={tx['held_sym_counts'].get('008400', 0)} delist={tx['delisting_events_count']}",
                    flush=True,
                )
        pd.DataFrame(sens_rows).to_csv(out_dir / "delisting_sensitivity.csv", index=False)
        summary["p0_data"] = {
            "excluded_41_count": int(len(missing_41_df)),
            "partial_real_parquet_added": len(added_15),
            "unavailable_no_cache": int((~missing_41_df["parquet_exists"]).sum()),
            "added_symbols": added_15,
        }

    # --- P0 Execution: W6 60-day replay with order_id linkage + remediation CSV ---
    if not args.skip_w6:
        print("[3/6] P0 Exec: Running W6 60-day replay (A00/A11/C/R3) with order_id linkage...", flush=True)
        res_a11_b, tel_a11_b = run_unified_experiment(
            cfg_a11, ma, panel_76, bt_stock_76, arrays_76, vols_76, res_c_resolver, capture_daily_targets=True,
        )
        _ = res_a11_b
        dates_60 = list(calendar[-60:])
        inst_specs, asset_meta, price_lookup, fx_lookup, adv_lookup = _build_w6_lookups(
            bt_ref, ma, panel_76, calendar, dates_60,
        )
        saved_tgts = {
            "A00": tel_a00_b["daily_targets_saved"],
            "A11": tel_a11_b["daily_targets_saved"],
            "C": tel_c_b["daily_targets_saved"],
            "R3": tel_r3_b["daily_targets_saved"],
        }
        cfg_map = {"A00": cfg_a00, "A11": cfg_a11, "C": cfg_c, "R3": cfg_c}
        w6_summary: Dict[str, Any] = {}
        all_gate_events: List[Dict[str, Any]] = []
        all_bridge: List[Dict[str, Any]] = []
        all_recon: List[Dict[str, Any]] = []
        wf_c_diag = pd.DataFrame()
        wf_r3_diag = pd.DataFrame()
        for nm in ("A00", "A11", "C", "R3"):
            r_op = replay_saved_targets_60d(
                label=f"{nm}_OP", cfg=cfg_map[nm], saved_targets_by_date=saved_tgts[nm],
                dates_window=dates_60, price_lookup=price_lookup, fx_lookup=fx_lookup, asset_meta=asset_meta,
                db_path=out_dir / f"w6_{nm.lower()}_op.db",
                instrument_specs=inst_specs, adv_lookup=adv_lookup,
                mode="operational", enforce_instrument_map=True, legacy_fx_mode=False,
                policy_override=OMSSafetyGatekeeper.DEFAULT_POLICY,
                fallback_targets_by_date=saved_tgts["A00"] if nm != "A00" else None,
                fallback_halted_on=w6_summary.get("A00_operational", {}).get("halt_date"),
            )
            r_dg = replay_saved_targets_60d(
                label=f"{nm}_DIAG", cfg=cfg_map[nm], saved_targets_by_date=saved_tgts[nm],
                dates_window=dates_60, price_lookup=price_lookup, fx_lookup=fx_lookup, asset_meta=asset_meta,
                db_path=out_dir / f"w6_{nm.lower()}_diag.db",
                instrument_specs=inst_specs, adv_lookup=adv_lookup,
                mode="diagnostic", enforce_instrument_map=True, legacy_fx_mode=False,
                policy_override=OMSSafetyGatekeeper.DEFAULT_POLICY,
            )
            w6_summary[f"{nm}_operational"] = {k: v for k, v in r_op.items() if k not in ("daily_rows", "waterfall_rows", "gate_events")}
            w6_summary[f"{nm}_diagnostic"] = {k: v for k, v in r_dg.items() if k not in ("daily_rows", "waterfall_rows", "gate_events")}
            for ge in r_op["gate_events"]:
                all_gate_events.append({"account": f"{nm}_OP", **ge})
            for br in r_op["waterfall_rows"]:
                all_bridge.append({"account": f"{nm}_OP", **br})
            for br in r_dg["waterfall_rows"]:
                all_bridge.append({"account": f"{nm}_DIAG", **br})
            for dr in r_op["daily_rows"]:
                all_recon.append({"account": f"{nm}_OP", **dr})
            for dr in r_dg["daily_rows"]:
                all_recon.append({"account": f"{nm}_DIAG", **dr})
            if nm == "C":
                wf_c_diag = pd.DataFrame(r_dg["waterfall_rows"])
            elif nm == "R3":
                wf_r3_diag = pd.DataFrame(r_dg["waterfall_rows"])
            print(
                f"  W6 {nm} OP: fills={r_op['execution_logs_rows']} diag_fills={r_dg['execution_logs_rows']} "
                f"cash={r_op['avg_cash_pct']}% halt={r_op['halt_date']} breach={r_op['l1_breach_days']} "
                f"maxDiff={r_op['max_unexplained_diff_krw']} qtyMis={r_op['total_qty_mismatches']}",
                flush=True,
            )
        pd.DataFrame(all_gate_events).to_csv(out_dir / "gate_events.csv", index=False)
        pd.DataFrame(all_bridge).to_csv(out_dir / "all_allocation_bridge.csv", index=False)
        pd.DataFrame(all_recon).to_csv(out_dir / "all_daily_reconciliation.csv", index=False)
        plan_df = _build_execution_gap_plan(wf_c_diag, wf_r3_diag, inst_specs)
        plan_df.to_csv(out_dir / "execution_gap_remediation_plan.csv", index=False)
        fi_dir = out_dir / "fault_checks"
        fi_dir.mkdir(exist_ok=True)
        fi_res = run_fault_injection_checks(fi_dir)
        w6_summary["fault_injection"] = fi_res
        (out_dir / "w6_summary.json").write_text(json.dumps(w6_summary, indent=2, ensure_ascii=False), encoding="utf-8")
        summary["p0_exec"] = {
            "fault_all_caught": fi_res["all_faults_caught"],
            "remediation_rows": int(len(plan_df)),
            "bridge_has_order_id": "order_id" in all_bridge[0] if all_bridge else False,
            "gate_has_order_id": "order_id" in all_gate_events[0] if all_gate_events else False,
        }

    # --- P1 Risk: True Counterfactual R1 ---
    if not args.skip_r1:
        print("[4/6] P1 Risk: Running true counterfactual R1 on A10 risk-down events...", flush=True)
        r1_df, r1_sum, r1_meta = _run_r1_true_counterfactual(cfg_a10, ma, panel_76, bt_stock_76, arrays_76, vols_76)
        r1_df.to_csv(out_dir / "r1_counterfactual_events.csv", index=False)
        r1_sum.to_csv(out_dir / "r1_counterfactual_summary.csv", index=False)
        print(f"  R1 done: events={len(r1_df)} actual_red={int(r1_df['actual_reduction'].sum())} crisis={int(r1_df['is_crisis'].sum())}", flush=True)
        summary["p1_r1"] = {**r1_meta, "n_events": int(len(r1_df)), "n_actual_reductions": int(r1_df["actual_reduction"].sum())}

    # --- P1 Stock Selection: 6 single-strategy rules x confirm_bars (1, 2) x 4 stress + bootstrap + overlap + contract ---
    breadth = local_breadth(panel_76, list(calendar[calendar.year >= 2006]))
    breadth.to_csv(out_dir / "breadth.csv", index=False)

    if not args.skip_single:
        print("[5/6] P1 Single-strategy local adaptation (6 rules x confirm 1/2 x 4 stress)...", flush=True)
        scenarios = [("base", 1.0, 0), ("cost", 1.5, 0), ("delay", 1.0, 1), ("combined", 1.5, 1)]
        base_rets: Dict[str, pd.Series] = {}
        r3_rets: Dict[str, pd.Series] = {}
        base_cagrs: Dict[str, float] = {}
        r3_cagrs: Dict[str, float] = {}
        single_rows: List[Dict[str, Any]] = []

        for case, cost, lag in scenarios:
            if case == "base":
                ra, _ = res_a00_b, tel_a00_b
                rr, _ = res_r3_b, tel_r3_b
                eva, evr = ev_a00_b, ev_r3_b
            else:
                ra, _ = run_unified_experiment(study._with_stress(cfg_a00, fric_mult=cost, extra_lag=lag), ma, panel_76, bt_stock_76, arrays_76, vols_76, None)
                rr, _ = run_unified_experiment(study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag), ma, panel_76, bt_stock_76, arrays_76, vols_76, res_r3_resolver)
                eva = study.evaluate_simulation(ra, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
                evr = study.evaluate_simulation(rr, baseline_eval=eva, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
            base_rets[case] = ra.daily_returns
            r3_rets[case] = rr.daily_returns
            base_cagrs[case] = eva["eval_2006_2025"]["cagr_252_pct_raw"]
            r3_cagrs[case] = evr["eval_2006_2025"]["cagr_252_pct_raw"]

        for sk in SINGLE_STRAT_ORDER:
            for cb in (1, 2):
                scales = single_strategy_local_adjustments(breadth, sk, factor=0.8, confirm_bars=cb)
                n_disc, n_sw = _count_state_switches(breadth, sk, cb)
                trace: Dict = {}
                resolver_sk = audit._SelectiveLazyAlphaResolver(
                    panel_76, bt_stock_76, factor_cache_76, schedule,
                    extra_drop_fn=lambda dt, reg: drop_proxies,
                    local_scales=scales, score_weight_audit=trace,
                )
                for case, cost, lag in scenarios:
                    rx, tx = run_unified_experiment(
                        study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag),
                        ma, panel_76, bt_stock_76, arrays_76, vols_76, resolver_sk,
                    )
                    evx = study.evaluate_simulation(rx, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
                    st = evx["eval_2006_2025"]
                    cand_a, ref_a = audit._aligned_eval(rx.daily_returns, base_rets[case])
                    cand_r, ref_r = audit._aligned_eval(rx.daily_returns, r3_rets[case])
                    w_a = int(((1 + cand_a).groupby(cand_a.index.year).prod() > (1 + ref_a).groupby(ref_a.index.year).prod()).sum())
                    w_r = int(((1 + cand_r).groupby(cand_r.index.year).prod() > (1 + ref_r).groupby(ref_r.index.year).prod()).sum())
                    w36_a, w36_a_end = audit._worst_36m_excess_pp(rx.daily_returns, base_rets[case])
                    w36_r, w36_r_end = audit._worst_36m_excess_pp(rx.daily_returns, r3_rets[case])
                    ci_r = _circular_block_bootstrap_ci(rx.daily_returns, r3_rets[case]) if case == "base" else {}
                    ci_a = _circular_block_bootstrap_ci(rx.daily_returns, base_rets[case]) if case == "base" else {}
                    decision_keys = {(e["signal_date"], str(e["regime"]).upper()) for e in rx.rebalance_records
                                     if not e["is_crisis"] and "2006" <= e["signal_date"] < "2026"}
                    affected = set()
                    for key in decision_keys:
                        if key in trace:
                            before, after = trace[key]
                            if sk in before:
                                affected.update((key[0], panel_76.market_map[sym])
                                                for sym in before.index[before[sk] - after[sk] > 1e-12])
                    single_rows.append({
                        "strategy_key": sk,
                        "rule_basis": SINGLE_STRATEGY_LOCAL_RULES[sk]["basis"],
                        "confirm_bars": cb,
                        "n_discounted_obs": n_disc,
                        "n_state_switches": n_sw,
                        "n_signal_dates": len(decision_keys),
                        "n_effective_discount_dates": len({d for d, m in affected}),
                        "n_effective_discount_market_dates": len(affected),
                        "case": case,
                        "cagr_pct": round(st["cagr_252_pct_raw"], 4),
                        "sharpe": round(st["sharpe_raw"], 4),
                        "mdd_pct": round(st["mdd_pct_raw"], 4),
                        "vol_pct": round(st["ann_vol_pct_raw"], 4),
                        "recent_2021_2025": study._slice_cagr(rx.daily_returns.index, rx.daily_returns, "2021-01-01", "2025-12-31"),
                        "ytd_2026_pct": evx["ytd_2026"]["total_net_return_pct"],
                        "cost_bp_eval": round(st["friction_bps"], 2),
                        "delta_vs_r3_pp": round(st["cagr_252_pct_raw"] - r3_cagrs[case], 4),
                        "delta_vs_a00_pp": round(st["cagr_252_pct_raw"] - base_cagrs[case], 4),
                        "wins_vs_r3": w_r,
                        "wins_vs_a00": w_a,
                        "worst36_vs_r3_pp": w36_r,
                        "worst36_vs_r3_end": w36_r_end,
                        "worst36_vs_a00_pp": w36_a,
                        "worst36_vs_a00_end": w36_a_end,
                        "boot95_vs_r3_low_pp": ci_r.get("ci_low_pp"),
                        "boot95_vs_r3_med_pp": ci_r.get("median_pp"),
                        "boot95_vs_r3_high_pp": ci_r.get("ci_high_pp"),
                        "boot95_vs_a00_low_pp": ci_a.get("ci_low_pp"),
                        "boot95_vs_a00_high_pp": ci_a.get("ci_high_pp"),
                        "crises_passed": f"{evx['crises_passed']}/{evx['crises_total']}",
                        "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
                    })
                print(
                    f"  {sk} cb={cb} (disc={n_disc}, sw={n_sw}): "
                    f"base_ΔR3={single_rows[-4]['delta_vs_r3_pp']:+.4f}%p "
                    f"delay_ΔR3={single_rows[-2]['delta_vs_r3_pp']:+.4f}%p "
                    f"w36_A00={single_rows[-4]['worst36_vs_a00_pp']}",
                    flush=True,
                )
        pd.DataFrame(single_rows).to_csv(out_dir / "single_strategy_local_v5.csv", index=False)

        overlap_df = _compute_group_overlap(panel_76, bt_stock_76, factor_cache_76, c_signal_keys)
        overlap_df.to_csv(out_dir / "group_overlap_v5.csv", index=False)
        contract_df = _build_signal_contract_sample(
            panel_76, bt_stock_76, factor_cache_76, breadth, schedule, c_signal_keys, calendar,
        )
        contract_df.to_csv(out_dir / "signal_contract_sample.csv", index=False)
        summary["p1_single"] = {
            "single_rows": len(single_rows),
            "r3_base_cagr_pct": round(r3_cagrs["base"], 4),
            "r3_delay_cagr_pct": round(r3_cagrs["delay"], 4),
            "overlap_rows": int(len(overlap_df)),
            "contract_rows": int(len(contract_df)),
            "contract_cols": list(contract_df.columns),
        }

    # --- P2 Revalidation: Full 27-cell offset x lag x capital grid x (A00, C, R3) ---
    if not args.skip_grid:
        print("[6/6] P2 Revalidation: Running 27-cell offset x lag x capital grid (81 matched runs)...", flush=True)
        grid_rows: List[Dict[str, Any]] = []
        for off in (0, 4, 8):
            for lag in (0, 1, 2):
                for cap in (10_000_000.0, 100_000_000.0, 1_000_000_000.0):
                    def _ov(base_c: ExperimentConfig) -> ExperimentConfig:
                        return replace(
                            base_c,
                            rebalance_offset_bars=off,
                            extra_exec_lag_bars=lag,
                            initial_capital_krw=cap,
                        )
                    if off == 0 and lag == 0 and cap == 100_000_000.0:
                        r_a, t_a, ev_a = res_a00_b, tel_a00_b, ev_a00_b
                        r_c, t_c, ev_c = res_c_b, tel_c_b, ev_c_b
                        r_r, t_r, ev_r = res_r3_b, tel_r3_b, ev_r3_b
                    else:
                        r_a, t_a = run_unified_experiment(_ov(cfg_a00), ma, panel_76, bt_stock_76, arrays_76, vols_76, None)
                        ev_a = study.evaluate_simulation(r_a, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
                        r_c, t_c = run_unified_experiment(_ov(cfg_c), ma, panel_76, bt_stock_76, arrays_76, vols_76, res_c_resolver)
                        ev_c = study.evaluate_simulation(r_c, baseline_eval=ev_a, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
                        r_r, t_r = run_unified_experiment(_ov(cfg_c), ma, panel_76, bt_stock_76, arrays_76, vols_76, res_r3_resolver)
                        ev_r = study.evaluate_simulation(r_r, baseline_eval=ev_a, crisis_policy=DEFAULT_4Q_CRISIS_POLICY)
                    ca = ev_a["eval_2006_2025"]["cagr_252_pct_raw"]
                    cr = ev_r["eval_2006_2025"]["cagr_252_pct_raw"]
                    for nm, rx, tx, evx in (("A00", r_a, t_a, ev_a), ("C", r_c, t_c, ev_c), ("R3", r_r, t_r, ev_r)):
                        st = evx["eval_2006_2025"]
                        c22 = next((x for x in evx["crises"] if x["crisis_id"] == "2022_INFLATION_RATE_HIKE"), {})
                        w36, w36_end = audit._worst_36m_excess_pp(rx.daily_returns, r_a.daily_returns)
                        cand_a, ref_a = audit._aligned_eval(rx.daily_returns, r_a.daily_returns)
                        wins_a = int(((1 + cand_a).groupby(cand_a.index.year).prod() > (1 + ref_a).groupby(ref_a.index.year).prod()).sum())
                        grid_rows.append({
                            "offset": off,
                            "extra_lag": lag,
                            "capital_krw": int(cap),
                            "model": nm,
                            "cagr_pct": round(st["cagr_252_pct_raw"], 4),
                            "delta_vs_a00_pp": round(st["cagr_252_pct_raw"] - ca, 4),
                            "delta_vs_r3_pp": round(st["cagr_252_pct_raw"] - cr, 4),
                            "sharpe": round(st["sharpe_raw"], 4),
                            "mdd_pct": round(st["mdd_pct_raw"], 4),
                            "vol_pct": round(st["ann_vol_pct_raw"], 4),
                            "wins_vs_a00": wins_a,
                            "recent_2021_2025": study._slice_cagr(rx.daily_returns.index, rx.daily_returns, "2021-01-01", "2025-12-31"),
                            "ytd_2026_pct": evx["ytd_2026"]["total_net_return_pct"],
                            "worst36_vs_a00_pp": w36,
                            "worst36_vs_a00_end": w36_end if nm != "A00" else None,
                            "crises_passed": f"{evx['crises_passed']}/{evx['crises_total']}",
                            "crisis_2022_rec_days": c22.get("recovery_days"),
                            "friction_bps_eval": round(st["friction_bps"], 2),
                            "stock_weight_pct": round(tx["avg_stock_weight_sum"] * 100.0, 2),
                            "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
                        })
                    print(
                        f"  grid off={off} lag={lag} cap={int(cap):>10}: "
                        f"A00={ca:.2f}% C={ev_c['eval_2006_2025']['cagr_252_pct']:.2f}% R3={cr:.2f}%",
                        flush=True,
                    )
        grid_df = pd.DataFrame(grid_rows)
        grid_df.to_csv(out_dir / "grid_27cell_v5.csv", index=False)
        r3_grid = grid_df[grid_df["model"] == "R3"]
        c_grid = grid_df[grid_df["model"] == "C"]
        summary["p2_grid"] = {
            "total_rows": int(len(grid_df)),
            "r3_cells_delta_gt_050": int((r3_grid["delta_vs_a00_pp"] >= 0.50).sum()),
            "r3_cells_wins_ge_12": int((r3_grid["wins_vs_a00"] >= 12).sum()),
            "r3_cells_crises_5_5": int((r3_grid["crises_passed"] == "5/5").sum()),
            "r3_min_delta_pp": round(float(r3_grid["delta_vs_a00_pp"].min()), 4),
            "r3_med_delta_pp": round(float(r3_grid["delta_vs_a00_pp"].median()), 4),
            "r3_max_delta_pp": round(float(r3_grid["delta_vs_a00_pp"].max()), 4),
            "c_min_delta_pp": round(float(c_grid["delta_vs_a00_pp"].min()), 4),
            "c_med_delta_pp": round(float(c_grid["delta_vs_a00_pp"].median()), 4),
            "c_max_delta_pp": round(float(c_grid["delta_vs_a00_pp"].max()), 4),
        }

    elapsed = round(time.time() - t0, 1)
    summary["elapsed_sec"] = elapsed
    summary["ma_synthetic_rows_final"] = int(ma.get_synthetic_row_count())
    summary["stock_synthetic_rows_final"] = int(pipe.get_synthetic_row_count())
    (out_dir / "v5_followthrough_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    # Manifest of all generated artifacts with SHA-256
    manifest: Dict[str, Any] = {
        "schedule_sha256": file_sha256(args.schedule),
        "stock_cache_manifest_sha256": file_sha256(MANIFEST_PATH),
        "artifacts": {p.name: file_sha256(p) for p in sorted(out_dir.iterdir()) if p.is_file()},
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V5-FT] DONE in {elapsed}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
