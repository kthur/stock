"""V3 Week 6 Replay: independent cash/fill reconciliation, instrument mapping, alert-halt & rollback."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from scripts.research_return_improvement.config import ExperimentConfig
from scripts.research_return_improvement.instrument_map import (
    InstrumentSpec,
    explain_target_drop_reason,
)
from src.execution.oms_engine import ExecutionOMSEngine


class IndependentPaperBroker:
    """
    Independent cash + share-quantity broker ledger (V3 P0-1 §4.4).
    - Atomic sell-quantity validation BEFORE crediting proceeds (prevents naked cash credit).
    - Tracks missing/stale mark prices & FX rates explicitly (never silently substitutes 0 or 1.0).
    - Supports independent cash equation:
      end_cash = initial_cash + net_flows + sum(sell_notional_krw) - sum(buy_notional_krw) - fees - tax + interest - financing
    """

    def __init__(self, initial_cash_krw: float) -> None:
        self.initial_cash_krw: float = float(initial_cash_krw)
        self.cash_krw: float = float(initial_cash_krw)
        self.net_cash_flows_krw: float = 0.0
        self.interest_krw: float = 0.0
        self.financing_cost_krw: float = 0.0
        self.shares: Dict[str, int] = {}
        self.buy_notional_krw: float = 0.0
        self.sell_notional_krw: float = 0.0
        self.total_fees_krw: float = 0.0
        self.total_tax_krw: float = 0.0
        self.fill_count: int = 0
        self.seen_fill_ids: set = set()
        self.last_valid_price: Dict[str, Tuple[float, str]] = {}
        self.last_valid_fx: Dict[str, Tuple[float, str]] = {}
        self.valuation_warnings: List[Dict[str, Any]] = []

    def apply_fill(
        self,
        *,
        fill_id: str,
        symbol: str,
        side: str,
        qty: int,
        price: float,
        fx_rate: float,
        fee_krw: float = 0.0,
        tax_krw: float = 0.0,
        multiplier: float = 1.0,
        allow_short: bool = False,
    ) -> bool:
        if fill_id in self.seen_fill_ids:
            return False
        q_i = int(qty)
        if q_i <= 0 or not math.isfinite(float(price)) or float(price) <= 0.0:
            raise ValueError(f"Invalid fill qty/price for {symbol}: qty={qty}, price={price}")
        if not math.isfinite(float(fx_rate)) or float(fx_rate) <= 0.0:
            raise ValueError(f"Invalid fill fx_rate for {symbol}: fx_rate={fx_rate}")
        side_u = side.upper().strip()
        if side_u not in ("BUY", "SELL"):
            raise ValueError(f"Unsupported side for {symbol}: {side}")
        # Atomic share-quantity check BEFORE mutating cash or seen_fill_ids
        if side_u == "SELL" and not allow_short:
            held = int(self.shares.get(symbol, 0))
            if q_i > held:
                raise ValueError(
                    f"Oversell rejected atomically for {symbol}: sell_qty={q_i} > held={held}"
                )
        notional_krw = float(q_i) * float(price) * float(multiplier) * float(fx_rate)
        fee_f = float(fee_krw)
        tax_f = float(tax_krw)
        if side_u == "BUY":
            self.cash_krw -= (notional_krw + fee_f + tax_f)
            self.buy_notional_krw += notional_krw
            self.shares[symbol] = self.shares.get(symbol, 0) + q_i
        else:
            self.cash_krw += (notional_krw - fee_f - tax_f)
            self.sell_notional_krw += notional_krw
            rem = self.shares.get(symbol, 0) - q_i
            if rem == 0:
                self.shares.pop(symbol, None)
            else:
                self.shares[symbol] = rem
        self.seen_fill_ids.add(fill_id)
        self.total_fees_krw += fee_f
        self.total_tax_krw += tax_f
        self.fill_count += 1
        return True

    def mark_to_market(
        self,
        prices: Dict[str, float],
        fx_map: Dict[str, float],
        *,
        as_of: str = "",
        currency_map: Optional[Dict[str, str]] = None,
        strict_missing: bool = False,
    ) -> Dict[str, Any]:
        """Marks positions explicitly tracking stale/missing prices & FX (never 0 or 1.0 silently)."""
        mv = 0.0
        incomplete = False
        warnings_today: List[Dict[str, Any]] = []
        ccy_map = currency_map or {}
        for s, q in sorted(self.shares.items()):
            if q == 0:
                continue
            raw_px = prices.get(s)
            px_ts = as_of
            if raw_px is not None and math.isfinite(float(raw_px)) and float(raw_px) > 0.0:
                px_use = float(raw_px)
                self.last_valid_price[s] = (px_use, as_of)
            elif s in self.last_valid_price and not strict_missing:
                px_use, px_ts = self.last_valid_price[s]
                warnings_today.append({"symbol": s, "issue": "STALE_MARK_PRICE", "as_of": as_of, "last_ts": px_ts, "price_used": px_use})
            else:
                incomplete = True
                warnings_today.append({"symbol": s, "issue": "MISSING_MARK_PRICE", "as_of": as_of})
                px_use = 0.0
            ccy_s = str(ccy_map.get(s, "KRW" if s not in fx_map else "")).upper()
            raw_fx = 1.0 if ccy_s == "KRW" else fx_map.get(s)
            if raw_fx is not None and math.isfinite(float(raw_fx)) and float(raw_fx) > 0.0:
                fx_use = float(raw_fx)
                self.last_valid_fx[s] = (fx_use, as_of)
            elif s in self.last_valid_fx and not strict_missing:
                fx_use, fx_ts = self.last_valid_fx[s]
                warnings_today.append({"symbol": s, "issue": "STALE_MARK_FX", "as_of": as_of, "last_ts": fx_ts, "fx_used": fx_use})
            else:
                incomplete = True
                warnings_today.append({"symbol": s, "issue": "MISSING_MARK_FX", "as_of": as_of})
                fx_use = 0.0
            mv += float(q) * px_use * fx_use
        self.valuation_warnings.extend(warnings_today)
        return {
            "nav_krw": self.cash_krw + mv,
            "market_value_krw": mv,
            "cash_krw": self.cash_krw,
            "valuation_complete": not incomplete,
            "warnings": warnings_today,
        }

    def mark_to_market_nav(self, prices: Dict[str, float], fx_map: Dict[str, float]) -> float:
        return float(self.mark_to_market(prices, fx_map)["nav_krw"])


def reconcile_oms_vs_broker(
    oms: ExecutionOMSEngine,
    broker: IndependentPaperBroker,
    prices: Dict[str, float],
    fx_map: Dict[str, float],
    as_of: str,
    account_id: str = "PAPER_W6",
    fee_rate_bps: float = 0.0,
    *,
    currency_map: Optional[Dict[str, str]] = None,
    strict_missing: bool = False,
) -> Dict[str, Any]:
    """
    Independent cash, notional, fee/tax, quantity, MV, and NAV reconciliation (V3 P0-1 §4.4).
    - Filters OMS execution_logs strictly by `account_id` and `executed_at <= as_of`.
    - Deduplicates by `fill_id` when present.
    - Independently reconstructs OMS cash from initial_cash + net_flows + SELL notional - BUY notional - fees - tax.
    - Reports component-level diffs separately so offsetting bugs CANNOT cancel out!
    """
    _ = fee_rate_bps
    mtm_b = broker.mark_to_market(prices, fx_map, as_of=as_of, currency_map=currency_map, strict_missing=strict_missing)
    if not mtm_b["valuation_complete"]:
        return {
            "ok": False,
            "reconciliation_status": "INCOMPLETE_VALUATION",
            "error": "MISSING_PRICE_OR_FX_FOR_MARK",
            "warnings": mtm_b["warnings"],
            "unexplained_diff_krw": float("inf"),
            "qty_mismatches": [],
        }
    broker_nav = float(mtm_b["nav_krw"])
    broker_mv = float(mtm_b["market_value_krw"])
    snap = oms.get_account_holdings_snapshot(
        account_id=account_id,
        prices=prices,
        fx_rates=fx_map,
        nav=max(1.0, broker_nav),
        as_of=as_of,
        include_unverified_legacy=False,
    )
    if not snap["ok"]:
        return {
            "ok": False,
            "reconciliation_status": "SNAPSHOT_FAILED",
            "error": snap["error"],
            "unexplained_diff_krw": float("inf"),
            "qty_mismatches": [],
        }

    qty_mismatches: List[Dict[str, Any]] = []
    all_syms = set(broker.shares.keys()) | set(snap["holdings"].keys())
    oms_mv_krw = 0.0
    for s in sorted(all_syms):
        bq = int(broker.shares.get(s, 0))
        oq = int(snap["holdings"].get(s, {}).get("quantity", 0))
        if bq != oq:
            qty_mismatches.append({"symbol": s, "broker_qty": bq, "oms_qty": oq})
        px_s = float(prices.get(s, broker.last_valid_price.get(s, (0.0, ""))[0]))
        fx_s = float(fx_map.get(s, broker.last_valid_fx.get(s, (1.0, ""))[0]))
        oms_mv_krw += float(oq) * px_s * fx_s

    # Independently derive OMS cash, notional, fees, and taxes strictly from execution_logs <= as_of
    as_of_norm = str(as_of).split(".")[0].replace("Z", "")
    conn = oms._get_conn()
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(execution_logs)").fetchall()]
        has_fx = "fx_rate" in cols
        has_mult = "multiplier" in cols
        sel_fx = "COALESCE(fx_rate, 1.0)" if has_fx else "1.0"
        sel_mult = "COALESCE(multiplier, 1.0)" if has_mult else "1.0"
        rows = conn.execute(
            f"""
            SELECT execution_id, fill_id, symbol, side, executed_volume, executed_price,
                   COALESCE(fee, 0.0), COALESCE(tax, 0.0), {sel_fx}, {sel_mult}, executed_at
            FROM execution_logs
            WHERE account_id = ? AND executed_at <= ?
            ORDER BY executed_at ASC, execution_id ASC
            """,
            (account_id, as_of_norm),
        ).fetchall()
    finally:
        if oms.db_path != ":memory:":
            conn.close()

    seen_oms_fills: set = set()
    oms_buy_notional = 0.0
    oms_sell_notional = 0.0
    oms_fee_sum = 0.0
    oms_tax_sum = 0.0
    for exec_id, fid, sym, side, qty, px, fee_v, tax_v, fx_v, mult_v, _exec_at in rows:
        dedup_k = f"FID:{fid}" if fid is not None else f"EID:{exec_id}"
        if dedup_k in seen_oms_fills:
            continue
        seen_oms_fills.add(dedup_k)
        # If legacy execution_logs row stored default fx=1.0 for a foreign symbol, prefer fx_map ONLY if fx_v missing?
        # No: explicit stored fx_v prevents masking FX mismatches!
        notional = float(qty) * float(px) * float(mult_v or 1.0) * float(fx_v or 1.0)
        if str(side or "BUY").upper().startswith("BUY"):
            oms_buy_notional += notional
        else:
            oms_sell_notional += notional
        oms_fee_sum += float(fee_v or 0.0)
        oms_tax_sum += float(tax_v or 0.0)

    oms_cash_krw = (
        broker.initial_cash_krw
        + broker.net_cash_flows_krw
        + broker.interest_krw
        - broker.financing_cost_krw
        + oms_sell_notional
        - oms_buy_notional
        - oms_fee_sum
        - oms_tax_sum
    )
    oms_nav_krw = oms_cash_krw + oms_mv_krw

    buy_notional_diff = abs(oms_buy_notional - broker.buy_notional_krw)
    sell_notional_diff = abs(oms_sell_notional - broker.sell_notional_krw)
    cash_diff = abs(oms_cash_krw - broker.cash_krw)
    mv_diff = abs(oms_mv_krw - broker_mv)
    fee_diff = abs(oms_fee_sum - broker.total_fees_krw)
    tax_diff = abs(oms_tax_sum - broker.total_tax_krw)
    nav_diff = abs(oms_nav_krw - broker_nav)
    unexplained_diff = max(buy_notional_diff, sell_notional_diff, cash_diff, mv_diff, fee_diff, tax_diff, nav_diff)
    passed = (len(qty_mismatches) == 0) and (unexplained_diff <= 1.0)

    return {
        "ok": True,
        "reconciliation_passed": passed,
        "reconciliation_status": "PASS" if passed else "FAIL",
        "broker_nav_krw": round(broker_nav, 2),
        "oms_nav_krw": round(oms_nav_krw, 2),
        "broker_cash_krw": round(broker.cash_krw, 2),
        "oms_cash_krw": round(oms_cash_krw, 2),
        "broker_mv_krw": round(broker_mv, 2),
        "oms_mv_krw": round(oms_mv_krw, 2),
        "oms_buy_notional_krw": round(oms_buy_notional, 2),
        "broker_buy_notional_krw": round(broker.buy_notional_krw, 2),
        "oms_sell_notional_krw": round(oms_sell_notional, 2),
        "broker_sell_notional_krw": round(broker.sell_notional_krw, 2),
        "oms_fees_tax_krw": round(oms_fee_sum + oms_tax_sum, 2),
        "broker_fees_tax_krw": round(broker.total_fees_krw + broker.total_tax_krw, 2),
        "component_diffs_krw": {
            "buy_notional_diff": round(buy_notional_diff, 4),
            "sell_notional_diff": round(sell_notional_diff, 4),
            "cash_diff": round(cash_diff, 4),
            "mv_diff": round(mv_diff, 4),
            "fee_diff": round(fee_diff, 4),
            "tax_diff": round(tax_diff, 4),
            "nav_diff": round(nav_diff, 4),
        },
        "qty_mismatches": qty_mismatches,
        "unexplained_diff_krw": round(unexplained_diff, 4),
        "valuation_warnings": mtm_b["warnings"],
    }


def _cancel_all_open_orders_ids(oms: ExecutionOMSEngine, account_id: str, reason: str) -> List[str]:
    conn = oms._get_conn()
    try:
        p_ids = [
            str(r[0])
            for r in conn.execute(
                "SELECT order_id FROM order_plans WHERE status IN ('PENDING','PARTIALLY_FILLED') AND account_id = ?",
                (account_id,),
            ).fetchall()
        ]
    finally:
        if oms.db_path != ":memory:":
            conn.close()
    for pid in p_ids:
        oms.cancel_order(pid, reason=reason, account_id=account_id)
    return p_ids


def _cancel_all_open_orders(oms: ExecutionOMSEngine, account_id: str, reason: str) -> int:
    return len(_cancel_all_open_orders_ids(oms, account_id, reason))


def replay_saved_targets_60d(
    *,
    label: str,
    cfg: ExperimentConfig,
    saved_targets_by_date: Dict[str, Dict[str, float]],
    dates_window: List[pd.Timestamp],
    price_lookup: Dict[str, Dict[str, float]],
    fx_lookup: Dict[str, Dict[str, float]],
    asset_meta: Dict[str, Dict[str, Any]],
    db_path: Path,
    initial_capital_krw: float = 100_000_000.0,
    fee_bps_one_way: float = 5.0,
    krx_sell_tax_bps: float = 18.0,
    inject_fault_on_day: Optional[int] = None,
    fallback_targets_by_date: Optional[Dict[str, Dict[str, float]]] = None,
    fallback_halted_on: Optional[str] = None,
    instrument_specs: Optional[Dict[str, InstrumentSpec]] = None,
    adv_lookup: Optional[Dict[str, Dict[str, float]]] = None,
    policy_override: Optional[Dict[str, Any]] = None,
    mode: str = "operational",  # operational (halts on breach) | diagnostic (records halt date & continues)
    l1_breach_threshold: float = 0.15,
    enforce_instrument_map: bool = True,
    legacy_fx_mode: bool = False,
) -> Dict[str, Any]:
    """
    V3 W6 replay with:
    - Exact signal -> mapped -> policy -> lot-floor -> fill -> EOD waterfall per symbol
    - Real observable ADV lookup (when supplied)
    - Explicit FX validation (never silently applying USD/KRW to third currencies in v3 mode)
    - Real alert-driven halt & rollback on 1 policy breach, >1 KRW reconciliation diff, or rolling-5d L1 > 0.15
    - Day-11 fault injection with BOTH 1 pending order AND 1 partially filled order
    """
    if mode not in {"operational", "diagnostic"}:
        raise ValueError("Unknown replay mode")
    if db_path.exists():
        raise FileExistsError(f"Replay needs a fresh database: {db_path}")
    account_id = f"PAPER_{label}"
    oms = ExecutionOMSEngine(db_path=str(db_path), initial_capital=initial_capital_krw, account_id=account_id)
    broker = IndependentPaperBroker(initial_cash_krw=initial_capital_krw)
    policy_w6 = dict(policy_override) if policy_override is not None else {
        "policy_version": "W6_SHADOW_V2",
        "max_single_stock_weight": 0.20,
        "max_broad_etf_weight": 0.25,
        "max_safe_haven_weight": 0.35,
        "max_sector_weight": 0.35,
        "max_slice_krw": max(25_000_000.0, 0.35 * initial_capital_krw),
        "max_adv_participation": 0.05,
        "min_reserve_ratio": 0.0,
    }
    ccy_map = {s: str(m.get("currency", "KRW")).upper() for s, m in asset_meta.items()}
    daily_rows: List[Dict[str, Any]] = []
    waterfall_rows: List[Dict[str, Any]] = []
    gate_events: List[Dict[str, Any]] = []
    l1_history: List[float] = []
    last_target: Dict[str, float] = {}
    last_tradable_target: Dict[str, float] = {}
    halted_to_baseline = False
    frozen_all_orders = False
    halt_reason: Optional[str] = None
    halt_date: Optional[str] = None
    first_l1_breach_date: Optional[str] = None
    l1_breach_days = 0
    day10_nav_before_fault: Optional[float] = None
    day11_cancelled_pending = 0
    day11_partial_filled_qty = 0
    day11_partial_cancelled_qty = 0
    total_fills = 0
    max_bal_diff = 0.0
    total_qty_mismatches = 0
    fill_seq = 0

    for day_idx, dt in enumerate(dates_window):
        d_str = dt.strftime("%Y-%m-%d")
        as_of_str = f"{d_str} 15:30:00"
        # Invalid observations behave like missing quotes throughout valuation and execution.
        prices = {k: v for k, v in price_lookup.get(d_str, {}).items()
                  if v is not None and math.isfinite(float(v)) and float(v) > 0}
        fx_map = {k: v for k, v in fx_lookup.get(d_str, {}).items()
                  if v is not None and math.isfinite(float(v)) and float(v) > 0}
        adv_today = adv_lookup.get(d_str, {}) if adv_lookup is not None else {}
        mtm_pre = broker.mark_to_market(prices, fx_map, as_of=as_of_str, currency_map=ccy_map)
        broker_nav = float(mtm_pre["nav_krw"])

        # Enhanced day-11 fault injection: seed 1 PENDING order AND 1 PARTIALLY FILLED order
        if inject_fault_on_day is not None and day_idx == inject_fault_on_day and not halted_to_baseline:
            day10_nav_before_fault = daily_rows[-1]["broker_nav_krw"] if daily_rows else broker_nav
            tradable_px_syms = [
                s for s, p in sorted(prices.items())
                if p > 0 and ccy_map.get(s, "KRW") in ("KRW", "USD")
                and (instrument_specs is None or (s in instrument_specs and instrument_specs[s].is_tradable_in_cash_account))
                and p * float(fx_map.get(s, 1.0)) * 2.0 < broker.cash_krw * 0.10
            ]
            if not tradable_px_syms:
                tradable_px_syms = [s for s, p in sorted(prices.items()) if p > 0 and ccy_map.get(s, "KRW") in ("KRW", "USD")]
            if tradable_px_syms:
                s_pend = tradable_px_syms[0]
                fx_p = 1.0 if ccy_map.get(s_pend, "KRW") == "KRW" else float(fx_map.get(s_pend, fx_map.get("USD", 1350.0)))
                oms.generate_order_plan(
                    [{"symbol": s_pend, "market": asset_meta.get(s_pend, {}).get("market", "SP500"), "currency": ccy_map.get(s_pend, "USD"), "fx_rate": fx_p, "close_price": prices[s_pend], "adv": float(adv_today.get(s_pend, 1e12))}],
                    {s_pend: 0.02},
                    total_capital=broker_nav,
                    available_cash=max(0.0, broker.cash_krw),
                    as_of=as_of_str,
                    account_id=account_id,
                    policy_config=policy_w6,
                    use_leland_buffer=False,
                    usdkrw_rate=float(fx_map.get("USD", 1350.0)),
                )
            if len(tradable_px_syms) >= 2:
                s_part = tradable_px_syms[1]
                fx_pt = 1.0 if ccy_map.get(s_part, "KRW") == "KRW" else float(fx_map.get(s_part, fx_map.get("USD", 1350.0)))
                cur_w_pt = (int(broker.shares.get(s_part, 0)) * prices[s_part] * fx_pt) / max(1.0, broker_nav)
                p_part = oms.generate_order_plan(
                    [{"symbol": s_part, "market": asset_meta.get(s_part, {}).get("market", "SP500"), "currency": ccy_map.get(s_part, "USD"), "fx_rate": fx_pt, "close_price": prices[s_part], "adv": float(adv_today.get(s_part, 1e12))}],
                    {s_part: min(0.95, cur_w_pt + 0.03)},
                    total_capital=broker_nav,
                    available_cash=max(0.0, broker.cash_krw),
                    as_of=as_of_str,
                    account_id=account_id,
                    policy_config=policy_w6,
                    use_leland_buffer=False,
                    usdkrw_rate=float(fx_map.get("USD", 1350.0)),
                )
                if p_part and str(p_part[0].get("action", "BUY")).upper() == "BUY" and int(p_part[0].get("quantity", 0)) >= 2:
                    oid_pt = p_part[0]["order_id"]
                    q_tot = int(p_part[0]["quantity"])
                    q_fill = max(1, q_tot // 2)
                    px_pt = float(p_part[0]["target_price"])
                    fee_pt = round(q_fill * px_pt * fx_pt * (fee_bps_one_way / 10_000.0), 2)
                    fill_seq += 1
                    fid_pt = f"{label}_PART_{fill_seq:06d}"
                    oms.record_execution(
                        oid_pt, s_part, px_pt, px_pt, q_fill,
                        account_id=account_id, fill_id=fid_pt, side="BUY",
                        executed_at=as_of_str, fee=fee_pt, tax=0.0,
                        fx_rate=fx_pt, currency=ccy_map.get(s_part, "USD"),
                    )
                    broker.apply_fill(
                        fill_id=fid_pt, symbol=s_part, side="BUY", qty=q_fill,
                        price=px_pt, fx_rate=fx_pt, fee_krw=fee_pt, tax_krw=0.0,
                    )
                    total_fills += 1
                    day11_partial_filled_qty = q_fill
                    day11_partial_cancelled_qty = q_tot - q_fill
            cancelled_ids = _cancel_all_open_orders_ids(oms, account_id, "DAY11_FAULT_HALT_ROLLBACK")
            day11_cancelled_pending = len(cancelled_ids)
            halted_to_baseline = True
            halt_reason = "DAY11_INJECTED_FAULT"
            halt_date = d_str
            gate_events.append({
                "date": d_str, "event": "FAULT_HALT_ROLLBACK", "reason": halt_reason,
                "account_id": account_id, "order_id": ",".join(cancelled_ids),
                "cancelled_orders": day11_cancelled_pending, "partial_filled_qty": day11_partial_filled_qty,
            })
            # Re-sync NAV after partial fill before continuing
            broker_nav = float(broker.mark_to_market(prices, fx_map, as_of=as_of_str, currency_map=ccy_map)["nav_krw"])

        # Only consume a reference halt after that day's close. A previously
        # halted baseline cannot be a destination for new candidate orders.
        if (mode == "operational" and halted_to_baseline and not frozen_all_orders
                and fallback_halted_on and d_str > fallback_halted_on):
            frozen_all_orders = True
            cancelled_ids = _cancel_all_open_orders_ids(oms, account_id, "BASELINE_UNAVAILABLE")
            gate_events.append({
                "date": d_str, "event": "BASELINE_UNAVAILABLE", "reason": fallback_halted_on,
                "account_id": account_id, "order_id": ",".join(cancelled_ids),
                "cancelled_orders": len(cancelled_ids), "partial_filled_qty": 0,
            })
        src_targets = (
            fallback_targets_by_date
            if (halted_to_baseline and fallback_targets_by_date is not None and mode == "operational")
            else saved_targets_by_date
        )
        is_rebal = (d_str in src_targets) and not frozen_all_orders
        if is_rebal:
            last_target = dict(src_targets[d_str])
            snap_pre = oms.get_account_holdings_snapshot(
                account_id=account_id, prices=prices, fx_rates=fx_map,
                nav=max(1.0, broker_nav), as_of=as_of_str, include_unverified_legacy=False,
            )
            preds: List[Dict[str, Any]] = []
            mapped_targets: Dict[str, float] = {}
            skip_reasons: List[Dict[str, Any]] = []
            pre_dropped: Dict[str, Dict[str, Any]] = {}
            all_target_syms = sorted(set(last_target.keys()) | set(snap_pre["holdings"].keys()))
            for sym in all_target_syms:
                tgt_w = float(last_target.get(sym, 0.0))
                spec = instrument_specs.get(sym) if instrument_specs is not None else None
                meta = asset_meta.get(sym, {})
                ccy_s = spec.quote_currency if spec is not None else str(meta.get("currency", "USD")).upper()
                px = prices.get(sym)
                if legacy_fx_mode:
                    fx_val: Optional[float] = 1.0 if ccy_s == "KRW" else float(fx_map.get("USD", 1350.0))
                else:
                    fx_val = 1.0 if ccy_s == "KRW" else fx_map.get(sym)
                if enforce_instrument_map and instrument_specs is not None and spec is None:
                    pre_dropped[sym] = {"stage": "INSTRUMENT_MAP", "reason": "UNKNOWN_INSTRUMENT"}
                    continue
                if enforce_instrument_map and spec is not None and not spec.is_tradable_in_cash_account:
                    if tgt_w > 0.0 or sym in snap_pre["holdings"]:
                        info = explain_target_drop_reason(sym, tgt_w, broker_nav, spec, px, fx_val, legacy_mode=False)
                        pre_dropped[sym] = info
                    continue
                if px is None or not math.isfinite(float(px)) or float(px) <= 0.0:
                    pre_dropped[sym] = {"stage": "PRICE_CHECK", "reason": "MISSING_PRICE"}
                    continue
                if ccy_s != "KRW" and (fx_val is None or not math.isfinite(fx_val) or fx_val <= 0.0) and not legacy_fx_mode:
                    pre_dropped[sym] = {"stage": "FX_TRANSLATION", "reason": f"MISSING_FX_RATE({ccy_s}->KRW)"}
                    continue
                adv_val_s = float(adv_today.get(sym) or 0.0) if adv_lookup is not None else 1e12
                if not math.isfinite(adv_val_s) or adv_val_s <= 0.0:
                    pre_dropped[sym] = {"stage": "LIQUIDITY", "reason": "MISSING_ADV"}
                    continue
                mapped_targets[sym] = tgt_w
                preds.append({
                    "symbol": sym,
                    "market": meta.get("market", "SP500"),
                    "currency": ccy_s,
                    "fx_rate": float(fx_val) if fx_val is not None else None,
                    "sector": meta.get("sector", meta.get("market", "MULTI_ASSET")),
                    "asset_class": meta.get("asset_class", ""),
                    "is_safe_haven": bool(meta.get("is_safe_haven", False)),
                    "close_price": float(px),
                    "adv": adv_val_s,
                })
            last_tradable_target = {k: v for k, v in mapped_targets.items() if v > 0.0}
            plans = oms.generate_order_plan(
                preds,
                mapped_targets,
                total_capital=max(1.0, broker_nav),
                current_holdings=snap_pre["holdings"],
                non_tradable_symbols=set(pre_dropped),
                available_cash=max(0.0, broker.cash_krw),
                use_leland_buffer=False,
                as_of=as_of_str,
                account_id=account_id,
                policy_config=policy_w6,
                usdkrw_rate=float(fx_map.get("USD", 1350.0)),
                enforce_12_safety_gates=True,
                require_explicit_non_usd_fx=(not legacy_fx_mode),
                skip_reasons_out=skip_reasons,
            )
            skip_by_sym = {r["symbol"]: r for r in skip_reasons}
            order_id_by_sym: Dict[str, str] = {
                str(r["symbol"]): str(r["order_id"]) for r in skip_reasons if r.get("order_id")
            }
            for p_o in plans:
                if p_o.get("order_id"):
                    order_id_by_sym[str(p_o["symbol"])] = str(p_o["order_id"])
            fill_id_by_sym: Dict[str, str] = {}
            filled_by_sym: Dict[str, Tuple[int, float, float]] = {}

            for p in plans:
                oid = p["order_id"]
                sym = p["symbol"]
                if sym in pre_dropped:
                    raise ValueError(f"Blocked symbol in execution plan: {d_str} {sym}")
                act = str(p["action"]).upper()
                side = "BUY" if act.startswith("BUY") else "SELL"
                qty = int(p.get("quantity", 0) or 0)
                px = float(p.get("target_price", 0.0) or 0.0)
                if qty <= 0 or px <= 0.0:
                    continue
                ccy_s = str(p.get("currency") or ccy_map.get(sym, "USD")).upper()
                fx_s = 1.0 if ccy_s == "KRW" else float(p.get("fx_rate") or fx_map.get(sym, fx_map.get("USD", 1350.0)))
                notional_krw = qty * px * fx_s
                fee_krw = round(notional_krw * (fee_bps_one_way / 10_000.0), 2)
                tax_krw = round(notional_krw * (krx_sell_tax_bps / 10_000.0), 2) if (side == "SELL" and ccy_s == "KRW") else 0.0
                fill_seq += 1
                fid = f"{label}_F{fill_seq:06d}"
                if side == "BUY" and (notional_krw + fee_krw + tax_krw) > broker.cash_krw:
                    max_q = int(max(0.0, broker.cash_krw) / max(1.0, px * fx_s * (1.0 + fee_bps_one_way / 10_000.0)))
                    if max_q <= 0:
                        oms.cancel_order(oid, reason="BROKER_INSUFFICIENT_CASH", account_id=account_id)
                        skip_by_sym[sym] = {"stage": "CASH_CHECK", "reason": "BROKER_INSUFFICIENT_CASH"}
                        continue
                    qty = max_q
                    notional_krw = qty * px * fx_s
                    fee_krw = round(notional_krw * (fee_bps_one_way / 10_000.0), 2)
                    oms.record_execution(
                        oid, sym, px, px, qty, account_id=account_id, fill_id=fid,
                        side=side, executed_at=as_of_str, fee=fee_krw, tax=tax_krw,
                        fx_rate=fx_s, currency=ccy_s,
                    )
                    oms.cancel_order(oid, reason="PARTIAL_CASH_CAP", account_id=account_id)
                else:
                    oms.record_execution(
                        oid, sym, px, px, qty, account_id=account_id, fill_id=fid,
                        side=side, executed_at=as_of_str, fee=fee_krw, tax=tax_krw,
                        fx_rate=fx_s, currency=ccy_s,
                    )
                broker.apply_fill(
                    fill_id=fid, symbol=sym, side=side, qty=qty, price=px,
                    fx_rate=fx_s, fee_krw=fee_krw, tax_krw=tax_krw,
                )
                filled_by_sym[sym] = (qty if side == "BUY" else -qty, px, fx_s)
                fill_id_by_sym[sym] = fid
                total_fills += 1

            # Record full target -> mapped -> order -> fill -> EOD waterfall (cause-accounted!)
            for sym in all_target_syms:
                sig_w = float(last_target.get(sym, 0.0))
                map_w = float(mapped_targets.get(sym, 0.0))
                sig_krw = sig_w * broker_nav
                map_krw = map_w * broker_nav
                held_q_after = int(broker.shares.get(sym, 0))
                spec = instrument_specs.get(sym) if instrument_specs is not None else None
                ccy_s = spec.quote_currency if spec is not None else ccy_map.get(sym, "USD")
                px_eod = prices.get(sym)
                fx_eod = 1.0 if ccy_s == "KRW" else (float(fx_map.get("USD", 1350.0)) if legacy_fx_mode else fx_map.get(sym))
                # Stale marks may value a holding, never authorize a trade.
                mark_px = broker.last_valid_price.get(sym, (0.0, ""))[0]
                mark_fx = broker.last_valid_fx.get(sym, (0.0, ""))[0]
                fresh_px = px_eod is not None and math.isfinite(float(px_eod)) and px_eod > 0
                fresh_fx = fx_eod is not None and math.isfinite(float(fx_eod)) and fx_eod > 0
                held_krw_after = held_q_after * float(px_eod if fresh_px else mark_px) * float(fx_eod if fresh_fx else mark_fx)
                if sym in pre_dropped:
                    stage = pre_dropped[sym]["stage"]
                    reason = pre_dropped[sym]["reason"]
                elif sym in skip_by_sym:
                    stage = skip_by_sym[sym]["stage"]
                    reason = skip_by_sym[sym]["reason"]
                elif sym in filled_by_sym:
                    stage = "FILLED"
                    reason = "OK"
                else:
                    stage = "NO_CHANGE"
                    reason = "ZERO_DELTA"
                waterfall_rows.append({
                    "date": d_str,
                    "order_id": order_id_by_sym.get(sym, ""),
                    "fill_id": fill_id_by_sym.get(sym, ""),
                    "symbol": sym,
                    "currency": ccy_s,
                    "signal_weight": round(sig_w, 6),
                    "signal_krw": round(sig_krw, 2),
                    "mapped_weight": round(map_w, 6),
                    "mapped_krw": round(map_krw, 2),
                    "filled_delta_qty": int(filled_by_sym[sym][0]) if sym in filled_by_sym else 0,
                    "eod_qty": held_q_after,
                    "stale_valuation": bool(held_q_after and not (fresh_px and fresh_fx)),
                    "eod_krw": round(held_krw_after, 2),
                    "signed_diff_krw": round(held_krw_after - sig_krw, 2),
                    "price_used": round(float(px_eod), 4) if px_eod is not None else None,
                    "fx_used": round(float(fx_eod), 4) if fx_eod is not None else None,
                    "stage": stage,
                    "reason": reason,
                })

        # Independent EOD reconciliation EVERY day
        rec = reconcile_oms_vs_broker(oms, broker, prices, fx_map, as_of=as_of_str, account_id=account_id, currency_map=ccy_map)
        u_diff = float(rec.get("unexplained_diff_krw", 0.0))
        max_bal_diff = max(max_bal_diff, u_diff if math.isfinite(u_diff) else 0.0)
        q_mis = len(rec.get("qty_mismatches", []))
        total_qty_mismatches += q_mis
        mtm_nav = float(rec.get("broker_nav_krw", broker_nav))
        mtm_weights: Dict[str, float] = {}
        for s, q in broker.shares.items():
            if q > 0:
                px_u = float(prices.get(s, broker.last_valid_price.get(s, (0.0, ""))[0]))
                fx_u = float(fx_map.get(s, broker.last_valid_fx.get(s, (1.0, ""))[0]))
                mtm_weights[s] = (q * px_u * fx_u) / max(1.0, mtm_nav)

        all_k = set(last_target.keys()) | set(mtm_weights.keys())
        l1_te = sum(abs(float(last_target.get(k, 0.0)) - float(mtm_weights.get(k, 0.0))) for k in all_k)
        all_kt = set(last_tradable_target.keys()) | set(mtm_weights.keys())
        l1_te_tradable = sum(abs(float(last_tradable_target.get(k, 0.0)) - float(mtm_weights.get(k, 0.0))) for k in all_kt)
        l1_history.append(l1_te)
        roll5_l1 = float(np.mean(l1_history[-5:]))

        # Operational alert/halt enforcement (§4.6)
        if not rec.get("ok", False) or q_mis > 0 or not math.isfinite(u_diff) or u_diff > 1.0:
            c_ids_rec: List[str] = []
            if not frozen_all_orders and mode == "operational":
                c_ids_rec = _cancel_all_open_orders_ids(oms, account_id, "RECONCILIATION_FAILURE_FREEZE")
                frozen_all_orders = True
                halt_reason = f"RECONCILIATION_FAILURE(diff={u_diff:.4f})"
                halt_date = d_str
            gate_events.append({
                "date": d_str, "event": "RECONCILIATION_FAIL_FREEZE",
                "reason": f"diff={u_diff:.4f},qty_mis={q_mis}",
                "account_id": account_id, "order_id": ",".join(c_ids_rec),
                "cancelled_orders": len(c_ids_rec), "partial_filled_qty": 0,
            })
        if len(l1_history) >= 5 and roll5_l1 > l1_breach_threshold:
            l1_breach_days += 1
            if first_l1_breach_date is None:
                first_l1_breach_date = d_str
            c_ids_l1: List[str] = []
            if not halted_to_baseline and not frozen_all_orders and mode == "operational":
                c_ids_l1 = _cancel_all_open_orders_ids(oms, account_id, "ROLL5_L1_BREACH_HALT")
                halted_to_baseline = True
                if not fallback_targets_by_date or fallback_targets_by_date is saved_targets_by_date:
                    frozen_all_orders = True
                halt_reason = f"ROLL5_L1_BREACH({roll5_l1:.4f})"
                halt_date = d_str
            gate_events.append({
                "date": d_str, "event": "L1_TE_BREACH",
                "reason": f"roll5_l1={roll5_l1:.4f}>{l1_breach_threshold:.2f}",
                "account_id": account_id, "order_id": ",".join(c_ids_l1),
                "cancelled_orders": len(c_ids_l1), "partial_filled_qty": 0,
            })

        daily_rows.append({
            "date": d_str,
            "is_rebalance": is_rebal,
            "halted_to_baseline": halted_to_baseline,
            "frozen_all_orders": frozen_all_orders,
            "broker_nav_krw": round(mtm_nav, 2),
            "broker_cash_krw": round(broker.cash_krw, 2),
            "cash_pct": round(100.0 * broker.cash_krw / max(1.0, mtm_nav), 2),
            "l1_tracking_error": round(l1_te, 4),
            "l1_tracking_error_tradable": round(l1_te_tradable, 4),
            "rolling_5d_l1_te": round(roll5_l1, 4),
            "unexplained_diff_krw": rec.get("unexplained_diff_krw"),
            "qty_mismatches": q_mis,
            "reconciliation_status": rec.get("reconciliation_status", "UNKNOWN"),
        })

    conn = oms._get_conn()
    try:
        exec_log_rows = int(conn.execute("SELECT count(*) FROM execution_logs WHERE account_id = ?", (account_id,)).fetchone()[0])
        gate_audit_rows = int(conn.execute("SELECT count(*) FROM oms_gate_audit_logs").fetchone()[0])
    finally:
        if oms.db_path != ":memory:":
            conn.close()

    return {
        "label": label,
        "mode": mode,
        "config_id": cfg.candidate_id,
        "config_hash": cfg.config_hash(),
        "adoption_mode": "SHADOW_ONLY_KEEP_PRODUCTION_BASELINE",
        "trading_days": len(dates_window),
        "total_fills": total_fills,
        "execution_logs_rows": exec_log_rows,
        "gate_audit_logs_rows": gate_audit_rows,
        "final_nav_krw": daily_rows[-1]["broker_nav_krw"] if daily_rows else initial_capital_krw,
        "cum_return_pct": round((daily_rows[-1]["broker_nav_krw"] / initial_capital_krw - 1.0) * 100.0, 4) if daily_rows else 0.0,
        "avg_cash_pct": round(float(np.mean([r["cash_pct"] for r in daily_rows])), 2) if daily_rows else 100.0,
        "max_unexplained_diff_krw": round(max_bal_diff, 4),
        "total_qty_mismatches": total_qty_mismatches,
        "max_rolling_5d_l1_te": round(max((r["rolling_5d_l1_te"] for r in daily_rows), default=0.0), 4),
        "l1_breach_days": l1_breach_days,
        "first_l1_breach_date": first_l1_breach_date,
        "halted": bool(halted_to_baseline or frozen_all_orders),
        "frozen_all_orders": frozen_all_orders,
        "policy_version": policy_w6.get("policy_version"),
        "halt_date": halt_date,
        "halt_reason": halt_reason,
        "day10_nav_before_fault_krw": day10_nav_before_fault,
        "day11_cancelled_pending": day11_cancelled_pending,
        "day11_partial_filled_qty": day11_partial_filled_qty,
        "day11_partial_cancelled_qty": day11_partial_cancelled_qty,
        "daily_rows": daily_rows,
        "waterfall_rows": waterfall_rows,
        "gate_events": gate_events,
    }


def run_fault_injection_checks(tmp_dir: Path) -> Dict[str, Any]:
    """
    Injects missed fill, 2 KRW fee drop, 1,000 KRW fill-price mismatch (Section 4.4 counterexample),
    duplicate fill_id, and partial fill + cancel — confirming each anomaly is caught!
    """
    db = tmp_dir / "fault_inject.db"
    if db.exists():
        db.unlink()
    oms = ExecutionOMSEngine(db_path=str(db), initial_capital=10_000_000.0, account_id="FAULT_ACC")
    broker = IndependentPaperBroker(initial_cash_krw=10_000_000.0)
    px = {"005930": 50_000.0}
    fx = {"005930": 1.0}
    plans = oms.generate_order_plan(
        [{"symbol": "005930", "market": "KOSPI", "close_price": 50_000.0, "adv": 1e12}],
        {"005930": 0.05},
        total_capital=10_000_000.0,
        available_cash=10_000_000.0,
        use_leland_buffer=False,
        as_of="2026-06-09 09:00:00",
        account_id="FAULT_ACC",
    )
    oid = plans[0]["order_id"]
    qty = int(plans[0]["quantity"])

    # 1) Missed fill (broker applies fill, OMS does not)
    broker.apply_fill(fill_id="FI_1", symbol="005930", side="BUY", qty=qty, price=50_000.0, fx_rate=1.0, fee_krw=100.0)
    r_miss = reconcile_oms_vs_broker(oms, broker, px, fx, "2026-06-09 15:30:00", account_id="FAULT_ACC")
    missed_fill_detected = (len(r_miss["qty_mismatches"]) > 0 and r_miss["unexplained_diff_krw"] > 1.0 and r_miss["reconciliation_passed"] is False)

    # 2) Record fill in OMS with 2 KRW fee drop (98 vs 100 KRW)
    oms.record_execution(oid, "005930", 50_000.0, 50_000.0, qty, account_id="FAULT_ACC", fill_id="FI_1", fee=98.0, executed_at="2026-06-09 10:00:00")
    r_fee = reconcile_oms_vs_broker(oms, broker, px, fx, "2026-06-09 15:30:00", account_id="FAULT_ACC")
    fee_drop_2krw_detected = (r_fee["unexplained_diff_krw"] == 2.0 and r_fee["reconciliation_passed"] is False)

    # 3) Duplicate fill_id rejected / idempotent
    dup_res = oms.record_execution(oid, "005930", 50_000.0, 50_000.0, qty, account_id="FAULT_ACC", fill_id="FI_1", fee=98.0, executed_at="2026-06-09 10:00:00")
    dup_fill_caught = bool(dup_res.get("duplicate") is True)

    # 4) Section 4.4 counterexample: 10 shares, broker fill 50,100 vs OMS fill 50,000, mark 50,100 -> 1,000 KRW diff!
    db_px = tmp_dir / "fault_px_diff.db"
    if db_px.exists():
        db_px.unlink()
    oms_px = ExecutionOMSEngine(db_path=str(db_px), initial_capital=10_000_000.0, account_id="PX_DIFF_ACC")
    brk_px = IndependentPaperBroker(initial_cash_krw=10_000_000.0)
    pl_px = oms_px.generate_order_plan(
        [{"symbol": "005930", "market": "KOSPI", "close_price": 50_000.0, "adv": 1e12}],
        {"005930": 0.05},
        total_capital=10_000_000.0,
        available_cash=10_000_000.0,
        use_leland_buffer=False,
        as_of="2026-06-09 09:00:00",
        account_id="PX_DIFF_ACC",
    )
    oms_px.record_execution(pl_px[0]["order_id"], "005930", 50_000.0, 50_000.0, 10, account_id="PX_DIFF_ACC", fill_id="PX_1", fee=100.0, executed_at="2026-06-09 10:00:00")
    brk_px.apply_fill(fill_id="PX_1", symbol="005930", side="BUY", qty=10, price=50_100.0, fx_rate=1.0, fee_krw=100.0)
    r_px = reconcile_oms_vs_broker(oms_px, brk_px, {"005930": 50_100.0}, {"005930": 1.0}, "2026-06-09 15:30:00", account_id="PX_DIFF_ACC")
    price_diff_1000krw_detected = (
        r_px["unexplained_diff_krw"] == 1000.0
        and r_px["component_diffs_krw"]["cash_diff"] == 1000.0
        and r_px["component_diffs_krw"]["nav_diff"] == 1000.0
        and r_px["reconciliation_passed"] is False
    )

    # 5) Partial fill + cancel remainder
    p2 = oms.generate_order_plan(
        [{"symbol": "000660", "market": "KOSPI", "close_price": 100_000.0, "adv": 1e12}],
        {"000660": 0.04},
        total_capital=10_000_000.0,
        available_cash=9_000_000.0,
        use_leland_buffer=False,
        as_of="2026-06-10 09:00:00",
        account_id="FAULT_ACC",
    )
    oid2 = p2[0]["order_id"]
    oms.record_execution(oid2, "000660", 100_000.0, 100_000.0, 1, account_id="FAULT_ACC", fill_id="FI_2", executed_at="2026-06-10 10:00:00")
    c2 = oms.cancel_order(oid2, reason="INJECTED_CANCEL", account_id="FAULT_ACC")
    snap2 = oms.get_account_holdings_snapshot(account_id="FAULT_ACC")
    partial_cancel_ok = (c2["status"] == "PARTIALLY_FILLED_CANCELLED" and snap2["holdings"]["000660"]["quantity"] == 1 and "000660" not in snap2["reserved_buy_qty"])

    return {
        "missed_fill_detected": missed_fill_detected,
        "fee_drop_2krw_detected": fee_drop_2krw_detected,
        "fee_drop_diff_krw": r_fee["unexplained_diff_krw"],
        "price_diff_1000krw_detected": price_diff_1000krw_detected,
        "price_diff_krw": r_px["unexplained_diff_krw"],
        "duplicate_fill_idempotent": dup_fill_caught,
        "partial_fill_cancel_ok": partial_cancel_ok,
        "all_faults_caught": bool(
            missed_fill_detected
            and fee_drop_2krw_detected
            and price_diff_1000krw_detected
            and dup_fill_caught
            and partial_cancel_ok
        ),
    }
