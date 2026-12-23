"""V6 Follow-Through Suite (§5.1):
- P0: Halt -> resume -> partial fill -> cancel remainder execution proof
- P1: 2021-05..09 single-strategy restoration counterfactual loss attribution (2021-05-10, 2021-07-15, 2021-08-18)
- P1: Active 12 stock-selection strategies (LOO drop + purged annual 0.8) & 3 risk controls (17/21/22) across 4 stresses
- Robustness: Leave-one-year-out (LOYO) R3 vs A00 (2006-2025) & renormalization weight-shift audit

Strictly non-destructive: writes into a fresh scratch/return_improvement_v6/followthrough_<stamp>/ directory.
SHADOW_ONLY=True; no production weights, live orders, or quarantined benchmarks touched.
"""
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

from scripts.research_return_improvement import v5_followthrough as v5
from scripts.research_return_improvement import v6_strategy_review as v6
from scripts.research_return_improvement.config import ExperimentConfig, file_sha256
from scripts.research_return_improvement.week6_replay import (
    IndependentPaperBroker,
    reconcile_oms_vs_broker,
)
from src.execution.oms_engine import ExecutionOMSEngine

ACTIVE_12_SELECTION: Tuple[str, ...] = (
    "vcp_rule",
    "stat_arb",
    "sector_rotation",
    "rim_valuation",
    "mq_factor",
    "short_term_reversal",
    "card_factor",
    "accruals_quality",
    "cross_asset_spillover",
    "range_expansion_breakout",
    "dual_correction",
    "overnight_gap_reversal",
)
ACTIVE_3_RISK: Tuple[str, ...] = ("latr_factor", "factor_neutralized", "vol_target")
KEY_2021_DECISIONS: Tuple[Tuple[str, str], ...] = (
    ("2021-05-10", "2021-05-13"),
    ("2021-07-15", "2021-07-20"),
    ("2021-08-18", "2021-08-23"),
)
DEFAULT_SCHEDULE = ROOT / "scratch" / "return_improvement_v3" / "v3_baseline_20261223" / "v3_summary.json"
DEFAULT_REVIEW_DIR = ROOT / "scratch" / "return_improvement_v6" / "review_c8975d45"


def classify_target_diff(
    sel_targets: Dict[str, float],
    res_targets: Dict[str, float],
    stock_set: Set[str],
    tol: float = 1e-6,
) -> Dict[str, Any]:
    """Distinguishes rank/membership change from weight-only change between two target dicts."""
    s_pos = {s for s, w in sel_targets.items() if s in stock_set and float(w) > tol}
    r_pos = {s for s, w in res_targets.items() if s in stock_set and float(w) > tol}
    added = sorted(r_pos - s_pos)
    dropped = sorted(s_pos - r_pos)
    w_diffs = [
        abs(float(res_targets.get(s, 0.0)) - float(sel_targets.get(s, 0.0)))
        for s in (s_pos | r_pos)
    ]
    max_w_diff = max(w_diffs) if w_diffs else 0.0
    if added or dropped:
        kind = "RANK_SELECTION_CHANGE"
    elif max_w_diff > tol:
        kind = "WEIGHT_ONLY_CHANGE"
    else:
        kind = "NO_CHANGE"
    return {
        "change_kind": kind,
        "added_tickers": ",".join(added),
        "dropped_tickers": ",".join(dropped),
        "max_weight_diff_pct": round(max_w_diff * 100.0, 4),
    }


def compute_loyo_table(cand_ret: pd.Series, base_ret: pd.Series) -> pd.DataFrame:
    """Leave-one-year-out annualized CAGR delta (2006-2025) between matched daily series."""
    c, b = v5.audit._aligned_eval(cand_ret, base_ret)
    rows: List[Dict[str, Any]] = []
    for yr in range(2006, 2026):
        mask = c.index.year != yr
        cm, bm = c[mask], b[mask]
        n = len(cm)
        cagr_c = ((float(np.prod(1.0 + cm.to_numpy(dtype=np.float64)))) ** (252.0 / n) - 1.0) * 100.0
        cagr_b = ((float(np.prod(1.0 + bm.to_numpy(dtype=np.float64)))) ** (252.0 / n) - 1.0) * 100.0
        rows.append({
            "dropped_year": yr,
            "n_bars": int(n),
            "r3_cagr_pct": round(cagr_c, 4),
            "a00_cagr_pct": round(cagr_b, 4),
            "delta_r3_minus_a00_pp": round(cagr_c - cagr_b, 4),
        })
    return pd.DataFrame(rows)


def run_halt_resume_partial_proof(tmp_dir: Path) -> Dict[str, Any]:
    """Proves Day0 fill -> Day1-2 halt (no forced sell, stale_valuation) -> Day3 resume partial fill + cancel."""
    tmp_dir.mkdir(parents=True, exist_ok=True)
    db_path = tmp_dir / "halt_resume_partial.db"
    if db_path.exists():
        db_path.unlink()
    dates = list(pd.bdate_range("2026-07-01", periods=4))
    d0, d1, d2, d3 = [str(t.date()) for t in dates]
    prices = {d0: {"AAPL": 100.0}, d1: {"AAPL": np.nan}, d2: {"AAPL": np.nan}, d3: {"AAPL": 105.0}}
    fx_rates = {d: {"AAPL": 1300.0, "USD": 1300.0} for d in (d0, d1, d2, d3)}
    adv = {d0: {"AAPL": 1e10}, d1: {"AAPL": np.nan}, d2: {"AAPL": np.nan}, d3: {"AAPL": 1e10}}
    meta = {"AAPL": {"market": "SP500", "currency": "USD", "asset_class": "EQUITY", "sector": "IT"}}

    # Days 0-2 via replay_saved_targets_60d to confirm blocked holding stays untouched with stale_valuation
    rep = v5.replay_saved_targets_60d(
        label="HALT_RESUME_P0",
        cfg=ExperimentConfig(candidate_id="HALT_RESUME_P0", shadow_only=True),
        saved_targets_by_date={d0: {"AAPL": 0.04}, d1: {}, d2: {}, d3: {}},
        dates_window=dates,
        price_lookup=prices,
        fx_lookup=fx_rates,
        adv_lookup=adv,
        enforce_instrument_map=False,
        asset_meta=meta,
        db_path=db_path,
        mode="diagnostic",
    )
    wf_df = pd.DataFrame(rep["waterfall_rows"])
    wf_df.to_csv(tmp_dir / "halt_resume_replay_bridge.csv", index=False)

    # Separate explicit Day3 resume partial-fill (50%) + cancel remainder proof on fresh OMS + broker
    db_p = tmp_dir / "resume_partial.db"
    if db_p.exists():
        db_p.unlink()
    acct = "RESUME_PARTIAL_ACC"
    oms = ExecutionOMSEngine(db_path=str(db_p), initial_capital=10_000_000.0, account_id=acct)
    broker = IndependentPaperBroker(initial_cash_krw=10_000_000.0)
    # Day 0: buy AAPL
    p_buy = oms.generate_order_plan(
        [{"symbol": "AAPL", "market": "SP500", "currency": "USD", "fx_rate": 1300.0, "close_price": 100.0, "adv": 1e10}],
        {"AAPL": 0.04}, total_capital=10_000_000.0, available_cash=10_000_000.0,
        use_leland_buffer=False, as_of=f"{d0} 15:30:00", account_id=acct,
    )
    qty0 = int(p_buy[0]["quantity"])
    fee0 = round(qty0 * 100.0 * 1300.0 * 0.0005, 2)
    oms.record_execution(
        p_buy[0]["order_id"], "AAPL", 100.0, 100.0, qty0, account_id=acct,
        fill_id="HRP_BUY_1", side="BUY", executed_at=f"{d0} 15:30:00", fee=fee0, fx_rate=1300.0, currency="USD",
    )
    broker.apply_fill(fill_id="HRP_BUY_1", symbol="AAPL", side="BUY", qty=qty0, price=100.0, fx_rate=1300.0, fee_krw=fee0)

    # Day 1: halted -> non_tradable_symbols blocks forced sell
    p_halt = oms.generate_order_plan(
        [], {}, total_capital=10_000_000.0, available_cash=broker.cash_krw,
        current_holdings={"AAPL": {"weight": 0.04, "shares": qty0, "current_price": 100.0}},
        non_tradable_symbols={"AAPL"}, use_leland_buffer=False, as_of=f"{d1} 15:30:00", account_id=acct,
    )
    # Day 3: resumed at 105.0 -> explicit sell plan, partial fill half, cancel remainder
    p_sell = oms.generate_order_plan(
        [{"symbol": "AAPL", "market": "SP500", "currency": "USD", "fx_rate": 1300.0, "close_price": 105.0, "adv": 1e10, "action": "SELL", "portfolio_weight": 0.0}],
        {"AAPL": 0.0}, total_capital=10_000_000.0, available_cash=broker.cash_krw,
        current_holdings={"AAPL": {"weight": 0.04, "shares": qty0, "current_price": 105.0}},
        use_leland_buffer=False, as_of=f"{d3} 15:30:00", account_id=acct,
    )
    oid_s = p_sell[0]["order_id"]
    q_sell_tot = int(p_sell[0]["quantity"])
    q_part = max(1, q_sell_tot // 2)
    fee_s = round(q_part * 105.0 * 1300.0 * 0.0005, 2)
    oms.record_execution(
        oid_s, "AAPL", 105.0, 105.0, q_part, account_id=acct,
        fill_id="HRP_SELL_PART", side="SELL", executed_at=f"{d3} 15:30:00", fee=fee_s, fx_rate=1300.0, currency="USD",
    )
    broker.apply_fill(fill_id="HRP_SELL_PART", symbol="AAPL", side="SELL", qty=q_part, price=105.0, fx_rate=1300.0, fee_krw=fee_s)
    c_res = oms.cancel_order(oid_s, reason="RESUME_PARTIAL_CANCEL_REMAINDER", account_id=acct)
    rec = reconcile_oms_vs_broker(
        oms, broker, {"AAPL": 105.0}, {"AAPL": 1300.0, "USD": 1300.0},
        as_of=f"{d3} 15:35:00", account_id=acct, currency_map={"AAPL": "USD"},
    )
    snap = oms.get_account_holdings_snapshot(account_id=acct, prices={"AAPL": 105.0}, fx_rates={"AAPL": 1300.0, "USD": 1300.0})
    proof = {
        "replay_halt_stale_days": int(wf_df["stale_valuation"].sum()),
        "replay_total_fills": int(rep["total_fills"]),
        "replay_blocked_fills": int(wf_df[(wf_df["stage"].isin(["PRICE_CHECK", "LIQUIDITY", "FX_TRANSLATION"])) & (wf_df["filled_delta_qty"] != 0)].shape[0]),
        "replay_max_diff_krw": float(rep["max_unexplained_diff_krw"]),
        "halt_day_orders_generated": len(p_halt),
        "resume_sell_order_qty": q_sell_tot,
        "resume_partial_filled_qty": q_part,
        "resume_cancel_status": c_res.get("status"),
        "remaining_shares_after_cancel": int(snap["holdings"]["AAPL"]["quantity"]),
        "reserved_buy_qty_remaining": snap.get("reserved_buy_qty", {}),
        "reconcile_passed": bool(rec.get("reconciliation_passed")),
        "reconcile_diff_krw": float(rec.get("unexplained_diff_krw", -1.0)),
        "reconcile_qty_mismatches": len(rec.get("qty_mismatches", [])),
        "all_ok": bool(
            rep["total_fills"] == 2
            and int(wf_df["stale_valuation"].sum()) == 2
            and len(p_halt) == 0
            and c_res.get("status") == "PARTIALLY_FILLED_CANCELLED"
            and int(snap["holdings"]["AAPL"]["quantity"]) == qty0 - q_part
            and rec.get("reconciliation_passed") is True
            and abs(float(rec.get("unexplained_diff_krw", 99.0))) <= 1.0
            and len(rec.get("qty_mismatches", [])) == 0
        ),
    }
    (tmp_dir / "halt_resume_partial_proof.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    return proof


def _pnl_component_diff_krw(
    cand_rows: List[Dict[str, Any]],
    ref_rows: List[Dict[str, Any]],
    start_dt: str,
    end_dt: str,
    base_krw: float = 100_000_000.0,
) -> Dict[str, float]:
    """Exact KRW PnL component diff over [start_dt, end_dt] indexed to identical start capital."""
    c_df = pd.DataFrame(cand_rows).set_index("date").loc[start_dt:end_dt]
    r_df = pd.DataFrame(ref_rows).set_index("date").loc[start_dt:end_dt]
    if c_df.empty or not c_df.index.equals(r_df.index):
        raise ValueError(f"Mismatched PnL series for {start_dt}..{end_dt}")
    cols = ("ma_ret", "stk_ret", "fx_hedge_ret", "cash_ret", "borrow_drag", "friction_drag", "delist_drag")
    out: Dict[str, float] = {}
    c_nav = base_krw * np.concatenate(([1.0], np.cumprod(1.0 + c_df["net_ret"].to_numpy(dtype=np.float64))[:-1]))
    r_nav = base_krw * np.concatenate(([1.0], np.cumprod(1.0 + r_df["net_ret"].to_numpy(dtype=np.float64))[:-1]))
    for col in cols:
        c_sum = float(np.sum(c_nav * c_df[col].to_numpy(dtype=np.float64)))
        r_sum = float(np.sum(r_nav * r_df[col].to_numpy(dtype=np.float64)))
        out[f"{col}_diff_krw"] = round(c_sum - r_sum, 2)
    c_tot = base_krw * (float(np.prod(1.0 + c_df["net_ret"].to_numpy(dtype=np.float64))) - 1.0)
    r_tot = base_krw * (float(np.prod(1.0 + r_df["net_ret"].to_numpy(dtype=np.float64))) - 1.0)
    tot_diff = c_tot - r_tot
    comp_sum = sum(out.values())
    out["total_diff_krw"] = round(tot_diff, 2)
    out["recon_residual_krw"] = round(tot_diff - comp_sum, 2)
    return out


def _copy_scales_without(
    scales: Dict[Tuple[str, str], Dict[str, float]],
    strategy: str,
    *,
    only_date: Optional[str] = None,
    date_range: Optional[Tuple[str, str]] = None,
) -> Dict[Tuple[str, str], Dict[str, float]]:
    out: Dict[Tuple[str, str], Dict[str, float]] = {}
    for (dt_s, mkt), mp in scales.items():
        in_scope = (only_date is not None and dt_s == only_date) or (
            date_range is not None and date_range[0] <= dt_s <= date_range[1]
        )
        if in_scope and strategy in mp:
            trimmed = {k: v for k, v in mp.items() if k != strategy}
            if trimmed:
                out[(dt_s, mkt)] = trimmed
        else:
            out[(dt_s, mkt)] = dict(mp)
    return out


def _run_2021_loss_attribution(
    cfg_c: ExperimentConfig,
    ma: Any,
    panel: Any,
    bt_stock: Any,
    arrays: Any,
    vols: Any,
    cache: Dict[str, pd.DataFrame],
    schedule: Dict[int, Set[str]],
    drop_non_rule: Set[str],
    sel_scales: Dict[Tuple[str, str], Dict[str, float]],
    calendar: pd.DatetimeIndex,
    res_r3_b: Any,
    tel_r3_b: Dict[str, Any],
    dest: Path,
) -> Dict[str, Any]:
    """Counterfactual single-strategy restoration on 2021-05..09 & the 3 key decision dates."""
    stop_2021 = int(calendar.searchsorted(pd.Timestamp("2021-09-30"), side="right")) - 1
    rsl_sel = v5.audit._SelectiveLazyAlphaResolver(
        panel, bt_stock, cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule, local_scales=sel_scales,
    )
    res_sel, tel_sel = v5.run_unified_experiment(
        cfg_c, ma, panel, bt_stock, arrays, vols, rsl_sel,
        capture_pnl_series=True, capture_daily_targets=True, stop_after_bar=stop_2021,
    )
    sel_l = np.log1p(res_sel.daily_returns.loc["2021-05-01":"2021-09-30"])
    r3_l = np.log1p(res_r3_b.daily_returns.loc["2021-05-01":"2021-09-30"])
    full_2021_logdiff_bp = float((sel_l - r3_l).sum() * 10_000.0)

    # Full-window 2021-05..09 one-strategy-restored
    stock_set = set(panel.symbols)
    win_strats = sorted({
        sk for (ds, _), mp in sel_scales.items()
        if "2021-05-01" <= ds <= "2021-09-30"
        for sk in mp
    })
    win_rows: List[Dict[str, Any]] = []
    # Baseline R3 vs selection PnL diff
    win_rows.append({
        "scope": "2021-05_09_FULL",
        "decision_date": "ALL",
        "worst_day": "ALL",
        "restored_strategy": "ALL_TO_R3",
        "logdiff_vs_sel_bp": round(-full_2021_logdiff_bp, 4),
        "change_kind": "FULL_BENCHMARK",
        "added_tickers": "",
        "dropped_tickers": "",
        "max_weight_diff_pct": None,
        **_pnl_component_diff_krw(tel_r3_b["daily_pnl_rows"], tel_sel["daily_pnl_rows"], "2021-05-01", "2021-09-30"),
    })
    for sk in win_strats:
        sc_rest = _copy_scales_without(sel_scales, sk, date_range=("2021-05-01", "2021-09-30"))
        rsl_r = v5.audit._SelectiveLazyAlphaResolver(
            panel, bt_stock, cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule, local_scales=sc_rest,
        )
        rr, tr = v5.run_unified_experiment(
            cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r,
            capture_pnl_series=True, capture_daily_targets=True, stop_after_bar=stop_2021,
        )
        ld_bp = float((np.log1p(rr.daily_returns.loc["2021-05-01":"2021-09-30"]) - sel_l).sum() * 10_000.0)
        win_rows.append({
            "scope": "2021-05_09_FULL",
            "decision_date": "ALL",
            "worst_day": "ALL",
            "restored_strategy": sk,
            "logdiff_vs_sel_bp": round(ld_bp, 4),
            "change_kind": "WINDOW_MULTI_DATE",
            "added_tickers": "",
            "dropped_tickers": "",
            "max_weight_diff_pct": None,
            **_pnl_component_diff_krw(tr["daily_pnl_rows"], tel_sel["daily_pnl_rows"], "2021-05-01", "2021-09-30"),
        })

    # Per-date single-strategy counterfactual on the 3 worst-day preceding decisions
    ev_rows: List[Dict[str, Any]] = []
    sel_targets = tel_sel["daily_targets_saved"]
    sorted_t_dates = sorted(sel_targets.keys())
    for dec_dt, worst_dt in KEY_2021_DECISIONS:
        dec_ts = pd.Timestamp(dec_dt)
        dec_bar = int(calendar.searchsorted(dec_ts))
        # Next rebalance date after dec_dt (fill date of dec_dt is dec_bar + 1)
        fill_dt = calendar[dec_bar + 1].strftime("%Y-%m-%d")
        later_fills = [d for d in sorted_t_dates if d > fill_dt]
        end_win = (pd.Timestamp(later_fills[0]) - pd.Timedelta(days=1)).strftime("%Y-%m-%d") if later_fills else "2021-09-30"
        end_bar = min(stop_2021, int(calendar.searchsorted(pd.Timestamp(end_win), side="right")) - 1)
        end_dt = calendar[end_bar].strftime("%Y-%m-%d")

        # Which strategies are actually discounted on dec_dt?
        active_disc = sorted({sk for (ds, _), mp in sel_scales.items() if ds == dec_dt for sk in mp})
        pre_pos = int(res_sel.daily_returns.index.searchsorted(dec_ts, side="right"))  # strictly before fill_dt
        for sk in active_disc:
            sc_one = _copy_scales_without(sel_scales, sk, only_date=dec_dt)
            rsl_o = v5.audit._SelectiveLazyAlphaResolver(
                panel, bt_stock, cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule, local_scales=sc_one,
            )
            ro, to = v5.run_unified_experiment(
                cfg_c, ma, panel, bt_stock, arrays, vols, rsl_o,
                capture_pnl_series=True, capture_daily_targets=True, stop_after_bar=end_bar,
            )
            if not np.array_equal(
                res_sel.daily_returns.to_numpy()[:pre_pos],
                ro.daily_returns.to_numpy()[:pre_pos],
            ):
                raise ValueError(f"Pre-decision divergence on {dec_dt} restoring {sk}")
            tgt_cmp = classify_target_diff(
                sel_targets.get(fill_dt, {}), to["daily_targets_saved"].get(fill_dt, {}), stock_set,
            )
            ld_win = float((np.log1p(ro.daily_returns.loc[fill_dt:end_dt]) - np.log1p(res_sel.daily_returns.loc[fill_dt:end_dt])).sum() * 10_000.0)
            wd_bp = float((np.log1p(ro.daily_returns.loc[worst_dt]) - np.log1p(res_sel.daily_returns.loc[worst_dt])) * 10_000.0) if worst_dt in ro.daily_returns.index else None
            ev_rows.append({
                "scope": "SINGLE_DECISION",
                "decision_date": dec_dt,
                "fill_date": fill_dt,
                "end_date": end_dt,
                "worst_day": worst_dt,
                "restored_strategy": sk,
                "worst_day_diff_vs_sel_bp": round(wd_bp, 4) if wd_bp is not None else None,
                "logdiff_vs_sel_bp": round(ld_win, 4),
                **tgt_cmp,
                **_pnl_component_diff_krw(to["daily_pnl_rows"], tel_sel["daily_pnl_rows"], fill_dt, end_dt),
            })

    pd.DataFrame(win_rows).to_csv(dest / "loss_attr_2021_05_09_summary.csv", index=False)
    pd.DataFrame(ev_rows).to_csv(dest / "loss_attr_2021_05_09_events.csv", index=False)
    return {
        "full_2021_05_09_logdiff_bp": round(full_2021_logdiff_bp, 2),
        "window_restored_strategies": len(win_strats),
        "single_decision_rows": len(ev_rows),
        "rank_changes": sum(1 for r in ev_rows if r["change_kind"] == "RANK_SELECTION_CHANGE"),
        "weight_only_changes": sum(1 for r in ev_rows if r["change_kind"] == "WEIGHT_ONLY_CHANGE"),
        "max_recon_residual_krw": max(
            [abs(float(r["recon_residual_krw"])) for r in (win_rows + ev_rows)] or [0.0]
        ),
    }


def summarize_shift_breakdown(
    coeff_dict: Dict[Tuple[str, str], Tuple[pd.DataFrame, pd.DataFrame]],
    target_strategy: str,
) -> Dict[str, Any]:
    """V7 §4.3: separate discounted strategy's self-decrease from peer-strategy increases."""
    self_dec_pp: List[float] = []
    peer_max_row_pp: List[float] = []
    peer_all_nz_pp: List[float] = []
    best_peer = ("", "", "", 0.0)
    n_days = 0
    n_sym_days = 0
    for key, (before, after) in coeff_dict.items():
        if not ("2006" <= key[0] < "2026"):
            continue
        diff = (after - before) * 100.0
        if target_strategy in diff.columns:
            self_col = diff[target_strategy].to_numpy(dtype=np.float64)
            s_neg = -self_col[self_col < -1e-8]
            if len(s_neg):
                n_days += 1
                n_sym_days += int(len(s_neg))
                self_dec_pp.extend(s_neg.tolist())
            peer_df = diff.drop(columns=[target_strategy])
        else:
            peer_df = diff
        if peer_df.empty:
            continue
        p_mat = peer_df.to_numpy(dtype=np.float64)
        p_nz = np.abs(p_mat)[np.abs(p_mat) > 1e-8]
        if len(p_nz):
            peer_all_nz_pp.extend(p_nz.tolist())
        row_max = np.max(p_mat, axis=1)
        pos_mask = row_max > 1e-8
        if np.any(pos_mask):
            peer_max_row_pp.extend(row_max[pos_mask].tolist())
            ri = int(np.argmax(row_max))
            val = float(row_max[ri])
            if val > best_peer[3]:
                ci = int(np.argmax(p_mat[ri]))
                best_peer = (key[0], str(peer_df.index[ri]), str(peer_df.columns[ci]), val)
    return {
        "days": int(n_days),
        "symbol_days": int(n_sym_days),
        "self_max_decrease_pp": round(float(max(self_dec_pp)), 4) if self_dec_pp else 0.0,
        "peer_max_increase_pp": round(float(max(peer_max_row_pp)), 4) if peer_max_row_pp else 0.0,
        "peer_p95_increase_pp": round(float(np.percentile(peer_max_row_pp, 95)), 4) if peer_max_row_pp else 0.0,
        "peer_mean_nz_pp": round(float(np.mean(peer_all_nz_pp)), 4) if peer_all_nz_pp else 0.0,
        "peer_example_date": best_peer[0],
        "peer_example_symbol": best_peer[1],
        "peer_example_strategy": best_peer[2],
    }


def _summarize_renorm_shifts(
    coeff_dict: Dict[Tuple[str, str], Tuple[pd.DataFrame, pd.DataFrame]],
    target_strategy: Optional[str] = None,
) -> Tuple[float, float]:
    """Computes (max_peer_shift_pp, mean_nonzero_peer_shift_pp) excluding target_strategy when supplied."""
    if target_strategy is not None:
        bd = summarize_shift_breakdown(coeff_dict, target_strategy)
        return float(bd["peer_max_increase_pp"]), float(bd["peer_mean_nz_pp"])
    shifts: List[float] = []
    for key, (before, after) in coeff_dict.items():
        if not ("2006" <= key[0] < "2026"):
            continue
        diff = (after - before).abs().to_numpy(dtype=np.float64)
        nz = diff[diff > 1e-8]
        if len(nz):
            shifts.extend((nz * 100.0).tolist())
    if not shifts:
        return 0.0, 0.0
    return round(float(max(shifts)), 4), round(float(np.mean(shifts)), 4)


def main() -> None:
    t0 = time.time()
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, default=None)
    cli.add_argument("--schedule", type=Path, default=DEFAULT_SCHEDULE)
    cli.add_argument("--review-dir", type=Path, default=DEFAULT_REVIEW_DIR)
    cli.add_argument("--skip-12plus3", action="store_true")
    cli.add_argument("--skip-2021", action="store_true")
    args = cli.parse_args()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out if args.out is not None else (ROOT / "scratch" / "return_improvement_v6" / f"followthrough_{stamp}")
    out_dir.mkdir(parents=True, exist_ok=False)
    print(f"[V6-FT] Output directory: {out_dir}", flush=True)

    # P0: Halt -> resume -> partial fill -> cancel proof
    print("[1/4] P0 Halt->Resume->Partial-Fill->Cancel proof...", flush=True)
    hr_proof = run_halt_resume_partial_proof(out_dir / "halt_resume_proof")
    if not hr_proof["all_ok"]:
        raise RuntimeError(f"Halt-resume-partial proof failed: {hr_proof}")
    print(f"  Halt-resume proof PASS: {hr_proof}", flush=True)

    schedule = v5._load_purged_schedule(args.schedule)
    catalog = v5.build_strategy_provenance_table()
    drop_non_rule = {r["strategy_key"] for r in catalog if r["stock_bt_implementation_type"] != "RULE_BASED_FACTOR"}
    eligible = {r["strategy_key"] for r in catalog} - drop_non_rule - v6.RISK
    annual_df = pd.read_csv(args.review_dir / "annual.csv")

    ma = v5.HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = v5.HistoricalStockUniversePipeline(
        indicators_db_path=v5.INDICATORS_DB, cache_dir=v5.CACHE_DIR_STOCK, use_cache=True, strict_pit=True,
    )
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(v5.CORE_5), symbols_per_market=35)
    bt_ref = v5.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    bt_ref.load_data()
    bt_ref._refresh_np_cache()
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Synthetic rows detected")
    calendar = bt_ref._aligned_dates
    arrays = v5.build_stock_panel_calendar_and_delisting_arrays(
        panel, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
    )
    vols = v5._compute_vols(panel, arrays["symbols"], calendar)
    bt_stock = v5.HistoricalStockUniverseBacktester(
        pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
        markets=list(v5.CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
    )
    bt_stock._panel = panel
    cfgs = {c.candidate_id: c for c in v5.make_experiment_configs(v3_fixes=True)}
    cfg_a00 = cfgs["EXP_A_00_BASE"]
    cfg_c = cfgs["EXP_C_NO_REDISTRIB_INCOMPLETE"]

    factor_cache: Dict[str, pd.DataFrame] = {}
    breadth = v5.local_breadth(panel, list(calendar[calendar.year >= 2006]))
    sel_scales = v6.market_scales(breadth, annual_df, eligible)

    # Base A00 & R3 across 4 stress scenarios
    scenarios = [("base", 1.0, 0), ("cost", 1.5, 0), ("delay", 1.0, 1), ("combined", 1.5, 1)]
    rsl_r3 = v5.audit._SelectiveLazyAlphaResolver(
        panel, bt_stock, factor_cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule,
    )
    base_rets: Dict[str, pd.Series] = {}
    r3_rets: Dict[str, pd.Series] = {}
    base_cagrs: Dict[str, float] = {}
    r3_cagrs: Dict[str, float] = {}
    res_r3_b = None
    tel_r3_b = None
    print("[2/4] Running A00 & R3 baselines (4 stresses) + LOYO...", flush=True)
    for case, cost, lag in scenarios:
        ra, _ = v5.run_unified_experiment(v5.study._with_stress(cfg_a00, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, None)
        rr, tr = v5.run_unified_experiment(
            v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, rsl_r3,
            capture_pnl_series=(case == "base"),
        )
        eva = v5.study.evaluate_simulation(ra, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
        evr = v5.study.evaluate_simulation(rr, baseline_eval=eva, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
        base_rets[case] = ra.daily_returns
        r3_rets[case] = rr.daily_returns
        base_cagrs[case] = eva["eval_2006_2025"]["cagr_252_pct_raw"]
        r3_cagrs[case] = evr["eval_2006_2025"]["cagr_252_pct_raw"]
        if case == "base":
            res_r3_b, tel_r3_b = rr, tr
    loyo_df = compute_loyo_table(r3_rets["base"], base_rets["base"])
    loyo_df.to_csv(out_dir / "loyo_r3_vs_a00.csv", index=False)
    print(
        f"  R3 base={r3_cagrs['base']:.4f}% A00 base={base_cagrs['base']:.4f}% "
        f"LOYO min Δ={loyo_df['delta_r3_minus_a00_pp'].min():+.4f}%p (yr={int(loyo_df.loc[loyo_df['delta_r3_minus_a00_pp'].idxmin(), 'dropped_year'])})",
        flush=True,
    )

    summary: Dict[str, Any] = {
        "shadow_only": True,
        "live_promotion_blocked": True,
        "schedule_sha256": file_sha256(args.schedule),
        "annual_rules_sha256": file_sha256(args.review_dir / "annual.csv"),
        "halt_resume_partial_proof": hr_proof,
        "r3_base_cagr_pct": round(r3_cagrs["base"], 4),
        "a00_base_cagr_pct": round(base_cagrs["base"], 4),
        "loyo_min_delta_pp": round(float(loyo_df["delta_r3_minus_a00_pp"].min()), 4),
        "loyo_max_delta_pp": round(float(loyo_df["delta_r3_minus_a00_pp"].max()), 4),
    }

    # P1: 2021-05..09 counterfactual loss attribution
    if not args.skip_2021:
        print("[3/4] P1 2021-05..09 counterfactual single-strategy restoration...", flush=True)
        attr_sum = _run_2021_loss_attribution(
            cfg_c, ma, panel, bt_stock, arrays, vols, factor_cache, schedule, drop_non_rule, sel_scales,
            calendar, res_r3_b, tel_r3_b, out_dir,
        )
        summary["loss_attr_2021_05_09"] = attr_sum
        print(f"  2021-05..09 attribution done: {attr_sum}", flush=True)

    # P1: Active 12 selection (LOO drop + purged annual 0.8) + 3 risk-control (LOO drop + all3)
    if not args.skip_12plus3:
        print("[4/4] P1 Active 12 selection + 3 risk controls (LOO drop & annual 0.8 x 4 stresses)...", flush=True)
        specs: List[Tuple[str, str, str, Set[str], Optional[Dict[Tuple[str, str], Dict[str, float]]]]] = []
        for sk in ACTIVE_12_SELECTION:
            specs.append(("SELECTION_LOO", sk, f"DROP_{sk}", {sk}, None))
            sc_sk = v6.market_scales(breadth, annual_df, {sk})
            if sc_sk:
                specs.append(("SELECTION_ANNUAL_08", sk, f"ANN08_{sk}", set(), sc_sk))
        for sk in ACTIVE_3_RISK:
            specs.append(("RISK_CONTROL_LOO", sk, f"RISK_DROP_{sk}", {sk}, None))
        specs.append(("RISK_CONTROL_LOO", "ALL_3_RISK", "RISK_DROP_ALL_3", set(ACTIVE_3_RISK), None))

        rows: List[Dict[str, Any]] = []
        for grp, sk, label, extra_drop, sc_map in specs:
            coeff_audit: Optional[Dict[Tuple[str, str], Tuple[pd.DataFrame, pd.DataFrame]]] = {} if sc_map else None
            rsl_x = v5.audit._SelectiveLazyAlphaResolver(
                panel, bt_stock, factor_cache, schedule,
                extra_drop_fn=lambda dt, reg, _d=extra_drop: drop_non_rule | _d,
                local_scales=sc_map,
                score_weight_audit=coeff_audit,
            )
            max_shift_pp, mean_shift_pp = 0.0, 0.0
            for case, cost, lag in scenarios:
                rx, tx = v5.run_unified_experiment(
                    v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag),
                    ma, panel, bt_stock, arrays, vols, rsl_x,
                )
                if case == "base" and coeff_audit is not None:
                    max_shift_pp, mean_shift_pp = _summarize_renorm_shifts(coeff_audit, target_strategy=sk)
                evx = v5.study.evaluate_simulation(rx, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
                st = evx["eval_2006_2025"]
                ca, ra_s = v5.audit._aligned_eval(rx.daily_returns, base_rets[case])
                cr, rr_s = v5.audit._aligned_eval(rx.daily_returns, r3_rets[case])
                wa = int(((1 + ca).groupby(ca.index.year).prod() > (1 + ra_s).groupby(ra_s.index.year).prod()).sum())
                wr = int(((1 + cr).groupby(cr.index.year).prod() > (1 + rr_s).groupby(rr_s.index.year).prod()).sum())
                w36_a, _ = v5.audit._worst_36m_excess_pp(rx.daily_returns, base_rets[case])
                w36_r, w36_r_end = v5.audit._worst_36m_excess_pp(rx.daily_returns, r3_rets[case])
                ci_r = v5._circular_block_bootstrap_ci(rx.daily_returns, r3_rets[case]) if case == "base" else {}
                rows.append({
                    "group": grp,
                    "strategy_key": sk,
                    "experiment": label,
                    "case": case,
                    "cagr_pct": round(st["cagr_252_pct_raw"], 4),
                    "sharpe": round(st["sharpe_raw"], 4),
                    "mdd_pct": round(st["mdd_pct_raw"], 4),
                    "vol_pct": round(st["ann_vol_pct_raw"], 4),
                    "recent_2021_2025": v5.study._slice_cagr(rx.daily_returns.index, rx.daily_returns, "2021-01-01", "2025-12-31"),
                    "ytd_2026_pct": evx["ytd_2026"]["total_net_return_pct"],
                    "cost_bp_eval": round(st["friction_bps"], 2),
                    "delta_vs_r3_bp": round((st["cagr_252_pct_raw"] - r3_cagrs[case]) * 100.0, 2),
                    "delta_vs_a00_pp": round(st["cagr_252_pct_raw"] - base_cagrs[case], 4),
                    "wins_vs_r3": wr,
                    "wins_vs_a00": wa,
                    "worst36_vs_r3_pp": w36_r,
                    "worst36_vs_r3_end": w36_r_end,
                    "worst36_vs_a00_pp": w36_a,
                    "boot95_vs_r3_low_pp": ci_r.get("ci_low_pp"),
                    "boot95_vs_r3_high_pp": ci_r.get("ci_high_pp"),
                    "renorm_max_shift_pp": max_shift_pp if (sc_map and case == "base") else None,
                    "renorm_mean_shift_pp": mean_shift_pp if (sc_map and case == "base") else None,
                    "crises_passed": f"{evx['crises_passed']}/{evx['crises_total']}",
                    "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
                })
            print(
                f"  [{grp}] {label}: base_ΔR3={rows[-4]['delta_vs_r3_bp']:+.2f}bp "
                f"cost_ΔR3={rows[-3]['delta_vs_r3_bp']:+.2f}bp "
                f"delay_ΔR3={rows[-2]['delta_vs_r3_bp']:+.2f}bp "
                f"comb_ΔR3={rows[-1]['delta_vs_r3_bp']:+.2f}bp",
                flush=True,
            )
            pd.DataFrame(rows).to_csv(out_dir / "individual_12plus3_v6.csv", index=False)
        summary["individual_rows"] = len(rows)

    elapsed = round(time.time() - t0, 1)
    summary["elapsed_sec"] = elapsed
    summary["ma_synthetic_rows"] = int(ma.get_synthetic_row_count())
    summary["stock_synthetic_rows"] = int(pipe.get_synthetic_row_count())
    (out_dir / "v6_followthrough_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "schedule_sha256": file_sha256(args.schedule),
        "annual_rules_sha256": file_sha256(args.review_dir / "annual.csv"),
        "artifacts": {p.name: file_sha256(p) for p in sorted(out_dir.iterdir()) if p.is_file()},
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V6-FT] DONE in {elapsed}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
