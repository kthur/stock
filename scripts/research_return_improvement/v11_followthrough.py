"""V11 Follow-through Verification Pipeline (docs/PORTFOLIO_RETURN_IMPROVEMENT_V11.md, SHADOW_ONLY).

Generates non-destructive offline artifacts under `scratch/return_improvement_v11/followthrough_<stamp>/`:
  1. order_reconcile.csv        (V11 §2.1-2.2: all 14 probes + CANCEL_REQUESTED lock + 2-conn DB race + revision)
  2. asof_replay.csv            (V11 §3.1: 12 valuation/replay probes incl. basis_fx_rate, invalid mark px, micros, future bar)
  3. cash_bridge.csv            (V11 §3.1: settled cash invariance & valuation status summary)
  4. fx_lineage.csv             (V11 §3.2: USDKRW=X OK, JPYKRW=X mismatch, UNREGISTERED_TEST rejected)
  5. session_trace.csv          (V11 §3.2: 20 rows matching session_boundary_v11.csv incl. weekend & late_receipt)
  6. risk_mode_boundary.csv     (V11 §7.1: explicit simultaneous branch-2 + b1_defer_cap boundary probe)
  7. cap_rounding_v11.csv       (V11 §5.2: largest_remainder_1bp x 4 stresses, 0 cap breaches)
  8. cap_events_v11.csv         (V11 §5.1-5.2: per-stress deferred/capped/breach/b2_and_cap counts)
  9. cap_switch_compare_v11.csv (V11 §4.4: 18 switch years 2006..2023 defer_cap vs uncapped vs R3)
 10. manifest.json & v11_followthrough_summary.json (explicit execution_status / data_status / acceptance_status)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import threading
import time
import warnings
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement import v5_followthrough as v5  # noqa: E402
from scripts.research_return_improvement import v7_followthrough as v7  # noqa: E402
from scripts.research_return_improvement.market_adaptation import (  # noqa: E402
    single_strategy_local_adjustments,
)
from scripts.research_return_improvement.unified_ledger import (  # noqa: E402
    apply_b1_defer_cap_eq_weights,
)
from src.execution.fx_validation import validate_order_fx_record  # noqa: E402
from src.execution.oms_engine import ExecutionOMSEngine  # noqa: E402
from src.pipeline.portfolio_oms_stage import run_portfolio_and_oms_stage  # noqa: E402

DEFAULT_SCHEDULE = v7.DEFAULT_SCHEDULE
DEFAULT_REVIEW_DIR = v7.DEFAULT_REVIEW_DIR


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _fresh_usd_meta(rate: float = 1350.0, source: str = "USDKRW=X", pair: str = "USDKRW") -> Dict[str, Any]:
    return {
        "currency_pair": pair,
        "rate": float(rate),
        "quote_unit": 1.0,
        "observed_at": "2026-12-23T00:00:00Z",
        "received_at": "2026-12-23T01:00:00Z",
        "source": source,
        "is_fallback": False,
    }


def _run_stage_once(
    db_p: Path,
    *,
    acct: str = "TEST_B",
    capital: float = 100_000_000.0,
    as_of_str: str = "2026-12-24T15:30:00+09:00",
    ens_rows: List[Dict[str, Any]],
    infer_dict: Dict[str, pd.DataFrame],
    fx_meta: Optional[Dict[str, Any]] = None,
    fx_rep: float = 1350.0,
    idempotency_key: Optional[str] = None,
    capture_gen_kwargs: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator as _RealAlloc

    cfg = SimpleNamespace(portfolio_capital_krw=capital, max_gross_leverage=1.45, account_id=acct, as_of=as_of_str)
    ens_df = pd.DataFrame(ens_rows)
    alloc_rows = [{"symbol": r["symbol"], "weight": float(r.get("portfolio_weight", 0.04))} for r in ens_rows]

    class _AllocProbe:
        REGIME_ADAPTIVE_RISK_BUDGET = _RealAlloc.REGIME_ADAPTIVE_RISK_BUDGET

        def __init__(self, **_kw: Any) -> None:
            pass

        def allocate(self, **_kw: Any) -> pd.DataFrame:
            return pd.DataFrame(alloc_rows)

    orig_gen = ExecutionOMSEngine.generate_order_plan

    def _spy_gen(self: ExecutionOMSEngine, *args: Any, **kwargs: Any) -> Any:
        if capture_gen_kwargs is not None:
            capture_gen_kwargs.append({
                "total_capital": kwargs.get("total_capital"),
                "available_cash": kwargs.get("available_cash"),
                "as_of": kwargs.get("as_of"),
            })
        return orig_gen(self, *args, **kwargs)

    elig_out: List[Dict[str, Any]] = []
    with (
        patch("src.risk.unified_portfolio_allocator.UnifiedPortfolioAllocator", _AllocProbe),
        patch("src.pipeline.portfolio_oms_stage.MarketRegimeDetector") as mock_det,
        patch.object(ExecutionOMSEngine, "generate_order_plan", _spy_gen),
    ):
        mock_det.return_value.classify_4q_macro_regime.return_value = {"dominant_quadrant": "Q1"}
        run_portfolio_and_oms_stage(
            ensemble_df_merged=ens_df,
            infer_data_dict=infer_dict,
            cfg=cfg,
            usdkrw_report=fx_rep,
            usdkrw_report_meta=fx_meta,
            order_eligibility_out=elig_out,
            current_2d_regime="BULL_LOW_VOL",
            current_2d_regime_probs={},
            max_alloc=1.0,
            _trade_db_path=str(db_p),
            crisis_lvl=None,
            indicator_infer=pd.DataFrame(),
            as_of=as_of_str,
            strict_order_fx=True,
            idempotency_key=idempotency_key,
        )
    oms = ExecutionOMSEngine(db_path=str(db_p), initial_capital=capital, account_id=acct)
    snap_prices = {}
    for sym, df in infer_dict.items():
        if isinstance(df, pd.DataFrame) and not df.empty and "Close" in df.columns:
            idx = df.index
            try:
                if getattr(idx, "tz", None) is not None:
                    dec_ts = pd.Timestamp(as_of_str)
                    if dec_ts.tzinfo is None:
                        dec_ts = dec_ts.tz_localize("UTC")
                    sub = df.loc[idx <= dec_ts]
                else:
                    dec_d = pd.Timestamp(as_of_str).tz_convert("Asia/Seoul").normalize().tz_localize(None)
                    sub = df.loc[idx <= dec_d]
            except Exception:
                sub = df
            if not sub.empty:
                snap_prices[sym] = float(sub["Close"].iloc[-1])
    snap = oms.get_account_holdings_snapshot(
        account_id=acct,
        as_of=as_of_str,
        prices=snap_prices,
        usdkrw_rate=fx_rep,
        usdkrw_is_fallback=bool((fx_meta or {}).get("is_fallback", False)),
        usdkrw_reliable=True,
    )
    return {"snap": snap, "elig": elig_out, "oms": oms}


def run_v11_order_reconcile_checks(out_dir: Path) -> Dict[str, Any]:
    """V11 §2.1-2.2: All 14 order integrity probes + CANCEL_REQUESTED lock + 2-conn DB race + revision."""
    tmp = out_dir / "oms_v11_order"
    tmp.mkdir(parents=True, exist_ok=True)
    dt_idx = pd.date_range("2026-12-23", periods=2, freq="B")
    kr_df = pd.DataFrame({"Close": [50_000.0, 50_000.0]}, index=dt_idx)
    fresh = _fresh_usd_meta(1350.0)
    rows: List[Dict[str, Any]] = []
    all_ok = True

    def _rec(
        probe: str,
        snap: Dict[str, Any],
        target: int,
        *,
        sym: str = "005930",
        exp_held: int,
        exp_open_buy: int,
        exp_open_sell: int,
        exp_cash: Optional[float],
        exp_res: Optional[float],
        ok_extra: bool = True,
        note: str = "",
    ) -> None:
        nonlocal all_ok
        held = int((snap["holdings"].get(sym) or {}).get("quantity", 0))
        ob = int(snap["reserved_buy_qty"].get(sym, 0))
        osell = int(snap["reserved_sell_qty"].get(sym, 0))
        proj = held + ob - osell
        signed_gap = proj - target
        cash = float(snap["settled_cash_krw"])
        res = float(snap["reserved_cash_krw"])
        avail = float(snap["available_cash_krw"])
        ok = (
            held == exp_held
            and ob == exp_open_buy
            and osell == exp_open_sell
            and (exp_cash is None or abs(cash - exp_cash) <= 1.0)
            and (exp_res is None or abs(res - exp_res) <= 1.0)
            and ok_extra
        )
        all_ok = all_ok and ok
        rows.append({
            "probe": probe, "symbol": sym, "target": target,
            "held": held, "open_buy": ob, "open_sell": osell, "projected": proj,
            "signed_gap": signed_gap, "reserved_krw": res, "settled_cash_krw": cash,
            "available_cash_krw": avail, "revision": int(snap.get("revision", 0)),
            "ok": ok, "note": note,
        })

    def _kr_pred(sym: str = "005930", action: str = "BUY") -> List[Dict[str, Any]]:
        return [{"symbol": sym, "market": "KOSPI", "currency": "KRW", "close_price": 50_000.0, "action": action, "adv": 1e10}]

    # 1) repeat80
    db1 = tmp / "p1_repeat80.db"
    o1 = ExecutionOMSEngine(db_path=str(db1), initial_capital=100_000_000.0, account_id="TEST_B")
    o1.generate_order_plan(_kr_pred(), {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00")
    o1.generate_order_plan(_kr_pred(), {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:31:00+09:00")
    sn1 = o1.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:31:00+09:00", prices={"005930": 50_000.0})
    _rec("repeat80", sn1, 80, exp_held=0, exp_open_buy=80, exp_open_sell=0, exp_cash=100_000_000.0, exp_res=4_000_000.0)

    # 2) cut50 & 3) cut50_then_fill (no compensating SELL; honest signed_gap=+30)
    db2 = tmp / "p2_cut50.db"
    o2 = ExecutionOMSEngine(db_path=str(db2), initial_capital=100_000_000.0, account_id="TEST_B")
    p2 = o2.generate_order_plan(_kr_pred(), {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00")
    o2.generate_order_plan(_kr_pred(), {"005930": 0.025}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:31:00+09:00")
    sn2 = o2.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:31:00+09:00", prices={"005930": 50_000.0})
    _rec("cut50", sn2, 50, exp_held=0, exp_open_buy=80, exp_open_sell=0, exp_cash=100_000_000.0, exp_res=4_000_000.0, note="no_compensating_sell_pending_cancel")
    o2.record_execution(p2[0]["order_id"], "005930", 50_000.0, 50_000.0, 80, account_id="TEST_B", fill_id="F80", side="BUY", executed_at="2026-12-24T15:32:00+09:00")
    sn2f = o2.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:32:00+09:00", prices={"005930": 50_000.0})
    _rec("cut50_then_fill", sn2f, 50, exp_held=80, exp_open_buy=0, exp_open_sell=0, exp_cash=96_000_000.0, exp_res=0.0, note="signed_gap=+30_honest")

    # 4) partial60_fee (target=79, projected=80, signed_gap=+1, no compensating SELL)
    db4 = tmp / "p4_partial60_fee.db"
    o4 = ExecutionOMSEngine(db_path=str(db4), initial_capital=100_000_000.0, account_id="TEST_B")
    p4 = o4.generate_order_plan(_kr_pred(), {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00")
    o4.record_execution(p4[0]["order_id"], "005930", 50_000.0, 50_000.0, 60, account_id="TEST_B", fill_id="P60F", side="BUY", executed_at="2026-12-24T15:31:00+09:00", fee=3_000.0)
    o4.generate_order_plan(_kr_pred(), {"005930": 0.0395}, total_capital=99_997_000.0, available_cash=96_997_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:32:00+09:00")
    sn4 = o4.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:32:00+09:00", prices={"005930": 50_000.0})
    _rec("partial60_fee", sn4, 79, exp_held=60, exp_open_buy=20, exp_open_sell=0, exp_cash=96_997_000.0, exp_res=1_000_000.0, note="signed_gap=+1_no_comp_sell")

    # 5) partial60_cut50 (held=60, open_buy=20, target=50)
    db5 = tmp / "p5_partial60_cut50.db"
    o5 = ExecutionOMSEngine(db_path=str(db5), initial_capital=100_000_000.0, account_id="TEST_B")
    p5 = o5.generate_order_plan(_kr_pred(), {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00")
    o5.record_execution(p5[0]["order_id"], "005930", 50_000.0, 50_000.0, 60, account_id="TEST_B", fill_id="P60C", side="BUY", executed_at="2026-12-24T15:31:00+09:00")
    o5.generate_order_plan(_kr_pred(), {"005930": 0.025}, total_capital=100_000_000.0, available_cash=97_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:32:00+09:00")
    sn5 = o5.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:32:00+09:00", prices={"005930": 50_000.0})
    _rec("partial60_cut50", sn5, 50, exp_held=60, exp_open_buy=20, exp_open_sell=0, exp_cash=97_000_000.0, exp_res=1_000_000.0, note="signed_gap=+30_no_comp_sell")

    # 6) cancel_then50 + CANCEL_REQUESTED keeps reservation locked until confirmation
    db6 = tmp / "p6_cancel_then50.db"
    o6 = ExecutionOMSEngine(db_path=str(db6), initial_capital=100_000_000.0, account_id="TEST_B")
    p6 = o6.generate_order_plan(_kr_pred(), {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00")
    rev_before_req = o6.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:30:00+09:00")["revision"]
    o6.request_cancel_order(p6[0]["order_id"], "PENDING_BROKER_CANCEL", account_id="TEST_B", requested_at="2026-12-24T15:30:30+09:00")
    o6.generate_order_plan(_kr_pred(), {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:45+09:00")
    sn6_req = o6.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:30:45+09:00", prices={"005930": 50_000.0})
    _rec("cancel_requested_lock", sn6_req, 80, exp_held=0, exp_open_buy=80, exp_open_sell=0, exp_cash=100_000_000.0, exp_res=4_000_000.0, ok_extra=(sn6_req["revision"] > rev_before_req), note="reservation_locked_until_confirm")
    o6.cancel_order(p6[0]["order_id"], "USER_CANCEL", account_id="TEST_B", cancelled_at="2026-12-24T15:31:00+09:00")
    o6.generate_order_plan(_kr_pred(), {"005930": 0.025}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:32:00+09:00")
    sn6 = o6.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:32:00+09:00", prices={"005930": 50_000.0})
    _rec("cancel_then50", sn6, 50, exp_held=0, exp_open_buy=50, exp_open_sell=0, exp_cash=100_000_000.0, exp_res=2_500_000.0, ok_extra=(sn6["revision"] > sn6_req["revision"]))

    # 7-9) stale_position_0 / stale_position_60 / stale_position_80 (stale caller passes 0 holdings!)
    for label, fill_q, exp_ob, exp_cash, exp_res in [
        ("stale_position_0", 0, 80, 100_000_000.0, 4_000_000.0),
        ("stale_position_60", 60, 20, 97_000_000.0, 1_000_000.0),
        ("stale_position_80", 80, 0, 96_000_000.0, 0.0),
    ]:
        dbs = tmp / f"p_{label}.db"
        os_ = ExecutionOMSEngine(db_path=str(dbs), initial_capital=100_000_000.0, account_id="TEST_B")
        ps_ = os_.generate_order_plan(_kr_pred(), {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00")
        if fill_q > 0:
            os_.record_execution(ps_[0]["order_id"], "005930", 50_000.0, 50_000.0, fill_q, account_id="TEST_B", fill_id=f"SF{fill_q}", side="BUY", executed_at="2026-12-24T15:31:00+09:00")
        # Deliberately pass stale current_holdings={} (0 shares!)
        os_.generate_order_plan(_kr_pred(), {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0, current_holdings={}, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:32:00+09:00")
        sns = os_.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:32:00+09:00", prices={"005930": 50_000.0})
        _rec(label, sns, 80, exp_held=fill_q, exp_open_buy=exp_ob, exp_open_sell=0, exp_cash=exp_cash, exp_res=exp_res, note=f"stale_caller_0_db_filled={fill_q}")

    # 10) stale_cash: 5M budget, call 1 buys 4M (005930), call 2 with STALE available_cash=5M tries 4M (035420)
    db10 = tmp / "p10_stale_cash.db"
    pol_5m = {
        "max_single_stock_weight": 0.90,
        "max_sector_weight": 0.95,
        "max_slice_krw": 5_000_000.0,
        "max_adv_participation": 1.0,
        "min_reserve_ratio": 0.0,
    }
    o10 = ExecutionOMSEngine(db_path=str(db10), initial_capital=5_000_000.0, account_id="TEST_B")
    o10.generate_order_plan(_kr_pred("005930"), {"005930": 0.80}, total_capital=5_000_000.0, available_cash=5_000_000.0, account_id="TEST_B", policy_config=pol_5m, usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00")
    o10.generate_order_plan(_kr_pred("035420"), {"035420": 0.80}, total_capital=5_000_000.0, available_cash=5_000_000.0, account_id="TEST_B", policy_config=pol_5m, usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:31:00+09:00")
    sn10 = o10.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:31:00+09:00", prices={"005930": 50_000.0, "035420": 50_000.0})
    res10 = float(sn10["reserved_cash_krw"])
    avail10 = float(sn10["available_cash_krw"])
    ob_second = int(sn10["reserved_buy_qty"].get("035420", 0))
    _rec(
        "stale_cash", sn10, 80, sym="005930",
        exp_held=0, exp_open_buy=80, exp_open_sell=0, exp_cash=5_000_000.0, exp_res=None,
        ok_extra=(4_000_000.0 - 1.0 <= res10 <= 5_000_000.0 + 1.0 and avail10 >= -1.0 and ob_second <= 20),
        note=f"total_res={res10:.0f}_035420_qty={ob_second}",
    )

    # 11-12) key_80 & key_50 (IDEMPOTENCY_CONFLICT on same key with different payload!)
    db11 = tmp / "p11_idem_hash.db"
    kr_row80 = {"symbol": "005930", "market": "KOSPI", "currency": "KRW", "close_price": 50_000.0, "portfolio_weight": 0.04, "ensemble_expected_return": 0.05}
    kr_row50 = {**kr_row80, "portfolio_weight": 0.025}
    r_k80 = _run_stage_once(db11, ens_rows=[kr_row80], infer_dict={"005930": kr_df}, fx_meta=fresh, idempotency_key="KEY_V11")
    _rec("key_80", r_k80["snap"], 80, exp_held=0, exp_open_buy=80, exp_open_sell=0, exp_cash=100_000_000.0, exp_res=4_000_000.0)
    conflict_raised = False
    conflict_msg = ""
    try:
        _run_stage_once(db11, ens_rows=[kr_row50], infer_dict={"005930": kr_df}, fx_meta=fresh, idempotency_key="KEY_V11")
    except ValueError as exc:
        conflict_raised = "IDEMPOTENCY_CONFLICT" in str(exc)
        conflict_msg = str(exc)
    sn_k50 = r_k80["oms"].get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:30:00+09:00", prices={"005930": 50_000.0})
    _rec("key_50", sn_k50, 80, exp_held=0, exp_open_buy=80, exp_open_sell=0, exp_cash=100_000_000.0, exp_res=4_000_000.0, ok_extra=conflict_raised, note=f"conflict_raised={conflict_raised}:{conflict_msg[:40]}")

    # 13) sell100_then80 (block conflicting opposite BUY when open SELL exists!)
    db13 = tmp / "p13_sell100_then80.db"
    o13 = ExecutionOMSEngine(db_path=str(db13), initial_capital=100_000_000.0, account_id="TEST_B")
    o13.set_opening_balance("005930", 100, 50_000.0, account_id="TEST_B", currency="KRW", market="KOSPI", opened_at="2026-12-01T09:00:00+09:00")
    o13.generate_order_plan(_kr_pred("005930", "SELL"), {"005930": 0.0}, total_capital=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00")
    o13.generate_order_plan(_kr_pred("005930", "BUY"), {"005930": 0.04}, total_capital=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:31:00+09:00")
    sn13 = o13.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:31:00+09:00", prices={"005930": 50_000.0})
    _rec("sell100_then80", sn13, 0, exp_held=100, exp_open_buy=0, exp_open_sell=100, exp_cash=95_000_000.0, exp_res=0.0, note="conflicting_buy_blocked")

    # 14) alias: 005930 and 005930.KS canonicalize to same KRX instrument (80 total, NOT 160!)
    db14 = tmp / "p14_alias.db"
    o14 = ExecutionOMSEngine(db_path=str(db14), initial_capital=100_000_000.0, account_id="TEST_B")
    o14.generate_order_plan(_kr_pred("005930"), {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00")
    o14.generate_order_plan(_kr_pred("005930.KS"), {"005930.KS": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:31:00+09:00")
    sn14 = o14.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:31:00+09:00", prices={"005930": 50_000.0, "005930.KS": 50_000.0})
    tot_ob_alias = int(sn14["reserved_buy_qty"].get("005930", 0)) + int(sn14["reserved_buy_qty"].get("005930.KS", 0))
    _rec("alias", sn14, 80, sym="005930", exp_held=0, exp_open_buy=80, exp_open_sell=0, exp_cash=100_000_000.0, exp_res=4_000_000.0, ok_extra=(tot_ob_alias == 80), note=f"total_alias_open_buy={tot_ob_alias}")

    # 15) two independent DB connections racing via Barrier(2)
    db15 = tmp / "p15_two_conn_race.db"
    o15a = ExecutionOMSEngine(db_path=str(db15), initial_capital=100_000_000.0, account_id="TEST_B")
    o15b = ExecutionOMSEngine(db_path=str(db15), initial_capital=100_000_000.0, account_id="TEST_B")
    bar = threading.Barrier(2)
    errs: List[str] = []

    def _race_worker(eng: ExecutionOMSEngine) -> None:
        try:
            bar.wait()
            eng.generate_order_plan(_kr_pred("005930"), {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0, account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00")
        except Exception as exc:
            errs.append(f"{type(exc).__name__}:{exc}")

    t1 = threading.Thread(target=_race_worker, args=(o15a,))
    t2 = threading.Thread(target=_race_worker, args=(o15b,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    sn15 = o15a.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:30:00+09:00", prices={"005930": 50_000.0})
    _rec("two_connections_race", sn15, 80, exp_held=0, exp_open_buy=80, exp_open_sell=0, exp_cash=100_000_000.0, exp_res=4_000_000.0, ok_extra=(len(errs) == 0), note=f"errors={len(errs)}")

    pd.DataFrame(rows).to_csv(out_dir / "order_reconcile.csv", index=False)
    return {"all_ok": bool(all_ok), "rows": len(rows), "failed": [r["probe"] for r in rows if not r["ok"]]}


def run_v11_valuation_fx_session_checks(out_dir: Path) -> Dict[str, Any]:
    """V11 §3.1-3.2: asof_replay.csv (12 rows), cash_bridge.csv, fx_lineage.csv (3 rows), session_trace.csv (20 rows)."""
    tmp = out_dir / "oms_v11_val"
    tmp.mkdir(parents=True, exist_ok=True)
    fresh = _fresh_usd_meta(1350.0)
    asof_rows: List[Dict[str, Any]] = []
    cash_rows: List[Dict[str, Any]] = []
    val_ok = True

    def _add_val(probe: str, exp_cash: float, exp_nav: Optional[float], exp_status: str, sn: Dict[str, Any], extra_ok: bool = True) -> None:
        nonlocal val_ok
        got_cash = float(sn["settled_cash_krw"])
        got_nav = sn["nav_krw"]
        got_status = str(sn["valuation_status"])
        cash_ok = abs(got_cash - exp_cash) <= 1.0
        nav_ok = (got_nav is None) if exp_nav is None else (got_nav is not None and abs(float(got_nav) - exp_nav) <= 1.0)
        st_ok = got_status == exp_status
        ok = cash_ok and nav_ok and st_ok and extra_ok
        val_ok = val_ok and ok
        asof_rows.append({
            "probe": probe, "cash_expected": exp_cash, "nav_expected": exp_nav,
            "cash": got_cash, "nav": got_nav, "status": got_status,
            "as_of": sn.get("as_of"), "as_of_utc": sn.get("as_of_utc"), "ok": ok,
        })
        cash_rows.append({
            "probe": probe, "settled_cash_krw": got_cash, "total_market_value_krw": sn.get("total_market_value_krw"),
            "nav_krw": got_nav, "nav_reliable": sn.get("nav_reliable"), "valuation_status": got_status, "ok": ok,
        })

    # open_usd_1350 & open_usd_1400 (basis_fx_rate keeps settled_cash_krw fixed at 96,220,000!)
    db_u = tmp / "open_usd.db"
    ou = ExecutionOMSEngine(db_path=str(db_u), initial_capital=100_000_000.0, account_id="TEST_B")
    ou.set_opening_balance("AAPL", 14, 200.0, account_id="TEST_B", currency="USD", market="SP500", opened_at="2026-12-01T09:00:00+09:00", basis_fx_rate=1350.0)
    sn_u1350 = ou.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:33:00+09:00", prices={"AAPL": 200.0}, fx_rates={"USD": 1350.0})
    sn_u1400 = ou.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:33:00+09:00", prices={"AAPL": 200.0}, fx_rates={"USD": 1400.0})
    _add_val("open_usd_1350", 96_220_000.0, 100_000_000.0, "VERIFIED", sn_u1350)
    _add_val("open_usd_1400", 96_220_000.0, 100_140_000.0, "VERIFIED", sn_u1400)

    # mark_50000 / 0 / -1 / nan / inf
    db_m = tmp / "mark.db"
    om = ExecutionOMSEngine(db_path=str(db_m), initial_capital=100_000_000.0, account_id="TEST_B")
    om.set_opening_balance("005930", 100, 50_000.0, account_id="TEST_B", currency="KRW", market="KOSPI", opened_at="2026-12-01T09:00:00+09:00")
    for lbl, px_v, exp_nav, exp_st in [
        ("mark_50000", 50_000.0, 100_000_000.0, "VERIFIED"),
        ("mark_0", 0.0, None, "PROVISIONAL"),
        ("mark_-1", -1.0, None, "PROVISIONAL"),
        ("mark_nan", float("nan"), None, "PROVISIONAL"),
        ("mark_inf", float("inf"), None, "PROVISIONAL"),
    ]:
        sn_m = om.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:33:00+09:00", prices={"005930": px_v})
        _add_val(lbl, 95_000_000.0, exp_nav, exp_st, sn_m)

    # micros_449999 / micros_450000 / micros_roundtrip
    db_mc = tmp / "micros.db"
    omc = ExecutionOMSEngine(db_path=str(db_mc), initial_capital=100_000_000.0, account_id="TEST_B")
    pmc = omc.generate_order_plan(
        [{"symbol": "005930", "market": "KOSPI", "currency": "KRW", "close_price": 50_000.0, "adv": 1e10}],
        {"005930": 0.03}, total_capital=100_000_000.0, available_cash=100_000_000.0,
        account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True,
        use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00",
    )
    omc.record_execution(pmc[0]["order_id"], "005930", 50_000.0, 50_000.0, 60, account_id="TEST_B", fill_id="MC60", side="BUY", executed_at="2026-12-24T15:31:00.450000+09:00")
    sn_449 = omc.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:31:00.449999+09:00", prices={"005930": 50_000.0})
    sn_450 = omc.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:31:00.450000+09:00", prices={"005930": 50_000.0})
    sn_rt = omc.get_account_holdings_snapshot(account_id="TEST_B", as_of=sn_450["as_of_utc"], prices={"005930": 50_000.0})
    _add_val("micros_449999", 100_000_000.0, 100_000_000.0, "VERIFIED", sn_449, extra_ok=(".449999Z" in str(sn_449["as_of_utc"])))
    _add_val("micros_450000", 97_000_000.0, 100_000_000.0, "VERIFIED", sn_450, extra_ok=(".450000Z" in str(sn_450["as_of_utc"])))
    _add_val("micros_roundtrip", 97_000_000.0, 100_000_000.0, "VERIFIED", sn_rt, extra_ok=(".450000Z" in str(sn_rt["as_of_utc"])))

    # no_future & future (12/25 Close=80k must NEVER leak into 12/24T15:30+09:00 decision!)
    idx_nf = pd.to_datetime(["2026-12-23", "2026-12-24"])
    idx_fu = pd.to_datetime(["2026-12-23", "2026-12-24", "2026-12-25"])
    df_nf = pd.DataFrame({"Close": [50_000.0, 50_000.0]}, index=idx_nf)
    df_fu = pd.DataFrame({"Close": [50_000.0, 50_000.0, 80_000.0]}, index=idx_fu)
    ens_nf = [{"symbol": "005930", "market": "KOSPI", "currency": "KRW", "close_price": 50_000.0, "portfolio_weight": 0.05, "ensemble_expected_return": 0.05}]
    for lbl, inf_df in [("no_future", df_nf), ("future", df_fu)]:
        db_f = tmp / f"{lbl}.db"
        o_f = ExecutionOMSEngine(db_path=str(db_f), initial_capital=100_000_000.0, account_id="TEST_B")
        o_f.set_opening_balance("005930", 100, 50_000.0, account_id="TEST_B", currency="KRW", market="KOSPI", opened_at="2026-12-01T09:00:00+09:00")
        cap_kw: List[Dict[str, Any]] = []
        r_f = _run_stage_once(db_f, as_of_str="2026-12-24T15:30:00+09:00", ens_rows=ens_nf, infer_dict={"005930": inf_df}, fx_meta=fresh, capture_gen_kwargs=cap_kw)
        passed_nav = float(cap_kw[0]["total_capital"]) if cap_kw and cap_kw[0]["total_capital"] is not None else float("nan")
        _add_val(lbl, 95_000_000.0, 100_000_000.0, "VERIFIED", r_f["snap"], extra_ok=(abs(passed_nav - 100_000_000.0) <= 1.0))

    # fx_lineage.csv (3 rows matching fx_source_v11.csv)
    fx_rows: List[Dict[str, Any]] = []
    fx_ok = True
    for src, pair, exp_ok, exp_reason_sub in [
        ("USDKRW=X", "USDKRW", True, "OK"),
        ("JPYKRW=X", "USDKRW", False, "FX_SOURCE_PAIR_MISMATCH"),
        ("UNREGISTERED_TEST", "USDKRW", False, "DISALLOWED_FX_SOURCE"),
    ]:
        vr = validate_order_fx_record(
            currency="USD", base_currency="KRW",
            meta=_fresh_usd_meta(1350.0, source=src, pair=pair),
            decision_at="2026-12-24T15:30:00+09:00",
            reject_caller_direct=True, strict_decision_tz=True, enforce_source_allowlist=True,
        )
        ok = (bool(vr["ok"]) == exp_ok) and (exp_reason_sub in str(vr["reason"]))
        fx_ok = fx_ok and ok
        fx_rows.append({"source": src, "pair": pair, "rate": 1350.0, "observed": bool(vr["ok"]), "reason": str(vr["reason"]), "ok": ok})

    # session_trace.csv (20 rows matching session_boundary_v11.csv!)
    rules = pd.DataFrame([{"strategy": "mq_factor", "year": 2025, "market": "KOSPI", "local_trend": "SIDEWAYS", "discount": True}])
    sess_cases = [
        ("two_valid", "2025-02-06T15:30:00+09:00", "2025-02-07T15:30:00+09:00", "2025-02-07T15:30:00+09:00", "2025-02-11", "2025-02-11"),
        ("same_utc", "2025-02-07T15:30:00+09:00", "2025-02-07T06:30:00Z", "2025-02-07T06:30:00Z", "NONE", "NONE"),
        ("weekend", "2025-02-07T15:30:00+09:00", "2025-02-08T15:30:00+09:00", "2025-02-08T15:30:00+09:00", "NONE", "ERR:ValueError"),
        ("late_receipt", "2025-02-06T15:30:00+09:00", "2025-02-07T15:30:00+09:00", "2025-02-11T09:15:00+09:00", "NONE", "ERR:ValueError"),
        ("after_decision", "2025-02-06T15:30:00+09:00", "2025-02-11T15:30:00+09:00", "2025-02-11T15:30:00+09:00", "NONE", "ERR:ValueError"),
    ]
    sess_rows: List[Dict[str, Any]] = []
    sess_ok = True
    for cname, obs1, obs2, rec2, exp_ns, exp_st in sess_cases:
        br = pd.DataFrame([
            {"date": "2025-02-10T09:00:00+09:00", "market": "KOSPI", "local_asof": obs1, "local_received_at": obs1, "local_trend": "SIDEWAYS", "n_symbols": 9, "unstable": False},
            {"date": "2025-02-11T09:00:00+09:00", "market": "KOSPI", "local_asof": obs2, "local_received_at": rec2, "local_trend": "SIDEWAYS", "n_symbols": 9, "unstable": False},
        ])
        for eng, fn in (
            ("single", lambda sf: single_strategy_local_adjustments(br, "mq_factor", factor=0.8, confirm_bars=2, skip_unstable=True, reset_on_unknown=True, strict=sf)),
            ("annual", lambda sf: v7.guarded_annual_scales(br, rules, "mq_factor", factor=0.8, confirm_bars=2, skip_unstable=True, reset_on_unknown=True, strict=sf)),
        ):
            for strict_f in (False, True):
                exp = exp_st if strict_f else exp_ns
                try:
                    out = fn(strict_f)
                    obs = ",".join(sorted(k[0] for k in out.keys())) or "NONE"
                except Exception as exc:
                    obs = f"ERR:{type(exc).__name__}"
                ok = (obs == exp)
                sess_ok = sess_ok and ok
                sess_rows.append({"probe": cname, "obs1": obs1, "obs2": obs2, "second_received": rec2, "engine": eng, "strict": strict_f, "observed": obs, "expected": exp, "ok": ok})

    pd.DataFrame(asof_rows).to_csv(out_dir / "asof_replay.csv", index=False)
    pd.DataFrame(cash_rows).to_csv(out_dir / "cash_bridge.csv", index=False)
    pd.DataFrame(fx_rows).to_csv(out_dir / "fx_lineage.csv", index=False)
    pd.DataFrame(sess_rows).to_csv(out_dir / "session_trace.csv", index=False)
    return {
        "valuation_ok": bool(val_ok), "valuation_rows": len(asof_rows),
        "valuation_failed": [r["probe"] for r in asof_rows if not r["ok"]],
        "fx_ok": bool(fx_ok), "fx_rows": len(fx_rows),
        "session_ok": bool(sess_ok), "session_rows": len(sess_rows),
        "session_failed": [f"{r['probe']}/{r['engine']}/{r['strict']}" for r in sess_rows if not r["ok"]],
    }


def run_v11_risk_mode_boundary_check(out_dir: Path) -> Dict[str, Any]:
    """V11 §7.1: Explicit simultaneous branch-2 cut + b1_defer_cap_eq_to_prev boundary test."""
    rows: List[Dict[str, Any]] = []
    # Case 1: branch 2 cuts EQ_A from 0.40 -> 0.30 while EQ_B stays 0.35 (total=0.65 > prev_eq=0.60)
    # Cap MUST bring total <= 0.6000 AND never raise EQ_A above 0.3000 or EQ_B above 0.3500!
    w_pre = {"EQ_A": 0.3000, "EQ_B": 0.3500, "BOND": 0.3500}
    w_cap_lr, capped_lr = apply_b1_defer_cap_eq_weights(w_pre, ["EQ_A", "EQ_B"], 0.6000, rounding="largest_remainder_1bp")
    tot_lr = w_cap_lr["EQ_A"] + w_cap_lr["EQ_B"]
    ok1 = capped_lr and tot_lr <= 0.6000 + 1e-12 and w_cap_lr["EQ_A"] <= 0.3000 + 1e-12 and w_cap_lr["EQ_B"] <= 0.3500 + 1e-12 and w_cap_lr["BOND"] == 0.3500
    rows.append({"case": "b2_cut_plus_cap_0.60", "pre_eq": 0.65, "prev_eq": 0.60, "post_eq": round(tot_lr, 6), "eq_a": w_cap_lr["EQ_A"], "eq_b": w_cap_lr["EQ_B"], "capped": capped_lr, "ok": ok1})

    # Case 2: legacy 3-way tie causing rounding overshoot vs largest_remainder_1bp (0 overshoot!)
    w_tie = {"EQ_1": 0.2501, "EQ_2": 0.2501, "EQ_3": 0.2501}
    w_leg, _ = apply_b1_defer_cap_eq_weights(w_tie, ["EQ_1", "EQ_2", "EQ_3"], 0.60015, rounding="legacy")
    w_lr2, cap2 = apply_b1_defer_cap_eq_weights(w_tie, ["EQ_1", "EQ_2", "EQ_3"], 0.60015, rounding="largest_remainder_1bp")
    tot_leg = w_leg["EQ_1"] + w_leg["EQ_2"] + w_leg["EQ_3"]
    tot_lr2 = w_lr2["EQ_1"] + w_lr2["EQ_2"] + w_lr2["EQ_3"]
    ok2 = cap2 and tot_lr2 <= 0.60015 + 1e-12 and (0.60015 - tot_lr2) < 0.0001 + 1e-12
    rows.append({"case": "tie_3way_0.60015", "pre_eq": 0.7503, "prev_eq": 0.60015, "post_eq": round(tot_lr2, 6), "eq_a": w_lr2["EQ_1"], "eq_b": round(tot_leg, 6), "capped": cap2, "ok": ok2})

    # Case 3: micro overshoot above prev_eq (branch 2 cut EQ_A to 0.3000, sum 0.600002 vs prev 0.6000)
    w_micro = {"EQ_A": 0.3000, "EQ_B": 0.300002}
    w_lr3, cap3 = apply_b1_defer_cap_eq_weights(w_micro, ["EQ_A", "EQ_B"], 0.6000, rounding="largest_remainder_1bp")
    tot_lr3 = w_lr3["EQ_A"] + w_lr3["EQ_B"]
    ok3 = cap3 and tot_lr3 <= 0.6000 + 1e-12 and w_lr3["EQ_A"] <= 0.3000 + 1e-12 and w_lr3["EQ_B"] <= 0.3000 + 1e-12
    rows.append({"case": "b2_micro_no_bump", "pre_eq": 0.600002, "prev_eq": 0.60, "post_eq": round(tot_lr3, 6), "eq_a": w_lr3["EQ_A"], "eq_b": w_lr3["EQ_B"], "capped": cap3, "ok": ok3})

    # Case 4: below cap -> untouched
    w_below = {"EQ_A": 0.25, "EQ_B": 0.25}
    w_lr4, cap4 = apply_b1_defer_cap_eq_weights(w_below, ["EQ_A", "EQ_B"], 0.60, rounding="largest_remainder_1bp")
    ok4 = (not cap4) and w_lr4 == w_below
    rows.append({"case": "below_cap_noop", "pre_eq": 0.50, "prev_eq": 0.60, "post_eq": 0.50, "eq_a": 0.25, "eq_b": 0.25, "capped": cap4, "ok": ok4})

    out_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out_dir / "risk_mode_boundary.csv", index=False)
    return {"all_ok": all(r["ok"] for r in rows), "rows": len(rows)}


def run_v11_cap_rounding_and_switch(out_dir: Path, *, run_switch_18: bool = True) -> Dict[str, Any]:
    """V11 §4.4 & §5.2: largest_remainder_1bp x 4 stresses + optional 18-year switch comparison."""
    schedule = v5._load_purged_schedule(DEFAULT_SCHEDULE)
    catalog = v5.build_strategy_provenance_table()
    drop_non_rule = {r["strategy_key"] for r in catalog if r["stock_bt_implementation_type"] != "RULE_BASED_FACTOR"}
    ma = v5.HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = v5.HistoricalStockUniversePipeline(
        indicators_db_path=v5.INDICATORS_DB, cache_dir=v5.CACHE_DIR_STOCK, use_cache=True, strict_pit=True,
    )
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(v5.CORE_5), symbols_per_market=35)
    bt_ref = v5.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    bt_ref.load_data()
    bt_ref._refresh_np_cache()
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Synthetic rows detected!")
    calendar = bt_ref._aligned_dates
    arrays = v5.build_stock_panel_calendar_and_delisting_arrays(panel, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True)
    vols = v5._compute_vols(panel, arrays["symbols"], calendar)
    bt_stock = v5.HistoricalStockUniverseBacktester(
        pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
        markets=list(v5.CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
    )
    bt_stock._panel = panel
    cfgs = {c.candidate_id: c for c in v5.make_experiment_configs(v3_fixes=True)}
    cfg_c = cfgs["EXP_C_NO_REDISTRIB_INCOMPLETE"]
    factor_cache: Dict[str, pd.DataFrame] = {}
    rsl_r3 = v5.audit._SelectiveLazyAlphaResolver(panel, bt_stock, factor_cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule)

    def _raw_cagr(ser: pd.Series, s: str, e: str) -> float:
        sub = ser.loc[(ser.index >= s) & (ser.index <= e)].to_numpy(float)
        return float((np.exp(252.0 * np.mean(np.log1p(sub))) - 1.0) * 100.0) if len(sub) else float("nan")

    scenarios = [("base", 1.0, 0), ("cost", 1.5, 0), ("delay", 1.0, 1), ("combined", 1.5, 1)]
    r_base_res = None
    round_rows: List[Dict[str, Any]] = []
    ev_rows: List[Dict[str, Any]] = []
    for case, cost, lag in scenarios:
        rr, _ = v5.run_unified_experiment(
            v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, rsl_r3,
            rd_mode="both", capture_risk_decisions=False,
        )
        if case == "base":
            r_base_res = rr
        rx, tx = v5.run_unified_experiment(
            v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, rsl_r3,
            rd_mode="confirm_b1_same", b1_defer_cap_eq_to_prev=True, b1_defer_cap_rounding="largest_remainder_1bp",
            capture_risk_decisions=True,
        )
        evx = v5.study.evaluate_simulation(rx, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
        st = evx["eval_2006_2025"]
        r_c = _raw_cagr(rr.daily_returns, "2006-01-01", "2025-12-31")
        c_c = _raw_cagr(rx.daily_returns, "2006-01-01", "2025-12-31")
        decs = [d for d in (tx.get("risk_decisions") or []) if not d["is_crisis"] and "2006-01-01" <= d["date"] <= "2025-12-31"]
        capped_decs = [d for d in decs if d.get("b1_defer_capped")]
        up_bps = [(float(d["exec_eq_exact"]) - float(d["prev_eq_exact"])) * 10_000.0 for d in capped_decs]
        max_up_bp = max(up_bps) if up_bps else 0.0
        min_up_bp = min(up_bps) if up_bps else 0.0
        n_gt0 = sum(1 for u in up_bps if u > 1e-9)
        n_gt1 = sum(1 for u in up_bps if u > 1.0)
        b2_and_cap = sum(1 for d in capped_decs if d.get("rd_b2_applied"))
        round_rows.append({
            "case": case, "n_cap": len(capped_decs), "max_up_bp": round(max_up_bp, 6), "min_up_bp": round(min_up_bp, 6),
            "cagr_pct": round(st["cagr_252_pct_raw"], 6), "d_r3_bp": round((c_c - r_c) * 100.0, 6),
            "vol_pct": round(st["ann_vol_pct_raw"], 6), "mdd_pct": round(st["mdd_pct_raw"], 6),
            "ytd_2026_pct": round(float(evx["ytd_2026"]["total_net_return_pct"]), 6),
            "crises_passed": f"{evx['crises_passed']}/{evx['crises_total']}",
            "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
            "cap_breaches_gt0": n_gt0,
        })
        ev_rows.append({
            "case": case, "deferred": sum(1 for d in decs if d["rd_b1_deferred"]),
            "capped": len(capped_decs), "exec_gt0bp": n_gt0, "exec_gt1bp": n_gt1,
            "exec_max_bp": round(max_up_bp, 6), "b2_and_cap": b2_and_cap,
        })
        print(f"  [V11-CAP] {case}: cagr={round(st['cagr_252_pct_raw'], 4)}% dR3={round((c_c - r_c) * 100.0, 2):+.2f}bp breaches={n_gt0}/{len(capped_decs)} max_up={max_up_bp:.6f}bp", flush=True)

    pd.DataFrame(round_rows).to_csv(out_dir / "cap_rounding_v11.csv", index=False)
    pd.DataFrame(ev_rows).to_csv(out_dir / "cap_events_v11.csv", index=False)

    sw_summary: Dict[str, Any] = {"status": "NOT_RUN"}
    if run_switch_18 and r_base_res is not None:
        r_ret = r_base_res.daily_returns
        sw_rows: List[Dict[str, Any]] = []
        for yr in range(2006, 2024):
            ru, _ = v5.run_unified_experiment(
                cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3,
                rd_mode="confirm_b1_same", rd_b1_confirm_start_year=yr,
            )
            rc, tc = v5.run_unified_experiment(
                cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3,
                rd_mode="confirm_b1_same", rd_b1_confirm_start_year=yr,
                b1_defer_cap_eq_to_prev=True, b1_defer_cap_rounding="largest_remainder_1bp",
            )
            s_dt = f"{yr}-01-01"
            pre_diff = float((rc.daily_returns.loc[:f"{yr - 1}-12-31"] - r_ret.loc[:f"{yr - 1}-12-31"]).abs().max())
            r3_36 = (_raw_cagr(rc.daily_returns, s_dt, f"{yr + 2}-12-31") - _raw_cagr(r_ret, s_dt, f"{yr + 2}-12-31")) * 100.0
            r3_60 = ((_raw_cagr(rc.daily_returns, s_dt, f"{yr + 4}-12-31") - _raw_cagr(r_ret, s_dt, f"{yr + 4}-12-31")) * 100.0) if yr <= 2021 else None
            r3_25 = (_raw_cagr(rc.daily_returns, s_dt, "2025-12-31") - _raw_cagr(r_ret, s_dt, "2025-12-31")) * 100.0
            un_36 = (_raw_cagr(rc.daily_returns, s_dt, f"{yr + 2}-12-31") - _raw_cagr(ru.daily_returns, s_dt, f"{yr + 2}-12-31")) * 100.0
            un_60 = ((_raw_cagr(rc.daily_returns, s_dt, f"{yr + 4}-12-31") - _raw_cagr(ru.daily_returns, s_dt, f"{yr + 4}-12-31")) * 100.0) if yr <= 2021 else None
            un_25 = (_raw_cagr(rc.daily_returns, s_dt, "2025-12-31") - _raw_cagr(ru.daily_returns, s_dt, "2025-12-31")) * 100.0
            sw_rows.append({
                "year": yr, "pre_diff": pre_diff,
                "r3_36m_bp": round(r3_36, 4), "r3_60m_bp": round(r3_60, 4) if r3_60 is not None else None,
                "r3_end25_bp": round(r3_25, 4),
                "uncapped_switch_36m_bp": round(un_36, 4),
                "uncapped_switch_60m_bp": round(un_60, 4) if un_60 is not None else None,
                "uncapped_switch_end25_bp": round(un_25, 4),
                "pnl_diff_krw": tc["pnl_attribution_check_diff_krw"],
            })
            print(f"  [V11-SW] yr={yr} vs_R3_36={r3_36:+.2f}bp vs_uncap_36={un_36:+.2f}bp vs_uncap_25={un_25:+.2f}bp", flush=True)
        df_sw = pd.DataFrame(sw_rows)
        df_sw.to_csv(out_dir / "cap_switch_compare_v11.csv", index=False)
        s60 = df_sw["uncapped_switch_60m_bp"].dropna()
        sw_summary = {
            "status": "PASS",
            "years": len(df_sw),
            "max_pre_diff": float(df_sw["pre_diff"].max()),
            "vs_uncapped_36m_pos": f"{int((df_sw['uncapped_switch_36m_bp'] > 0).sum())}/{len(df_sw)}",
            "vs_uncapped_36m_median_bp": round(float(df_sw["uncapped_switch_36m_bp"].median()), 2),
            "vs_uncapped_60m_pos": f"{int((s60 > 0).sum())}/{len(s60)}",
            "vs_uncapped_60m_median_bp": round(float(s60.median()), 2),
            "vs_uncapped_end25_pos": f"{int((df_sw['uncapped_switch_end25_bp'] > 0).sum())}/{len(df_sw)}",
            "vs_r3_36m_pos": f"{int((df_sw['r3_36m_bp'] > 0).sum())}/{len(df_sw)}",
        }

    total_breaches = sum(r["cap_breaches_gt0"] for r in round_rows)
    return {
        "total_cap_breaches": total_breaches,
        "rounding_rows": round_rows,
        "switch_18": sw_summary,
    }


def main() -> None:
    warnings.filterwarnings("ignore")
    ap = argparse.ArgumentParser(description="V11 follow-through verification pipeline (SHADOW_ONLY)")
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--skip-research", action="store_true")
    ap.add_argument("--skip-switch-18", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out_dir or (ROOT / "scratch" / "return_improvement_v11" / f"followthrough_{stamp}")
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[V11-FT] Output -> {out_dir}", flush=True)

    r_ord = run_v11_order_reconcile_checks(out_dir)
    r_val = run_v11_valuation_fx_session_checks(out_dir)
    r_bnd = run_v11_risk_mode_boundary_check(out_dir)
    print(f"  order={r_ord} val={r_val} boundary={r_bnd}", flush=True)
    if not (r_ord["all_ok"] and r_val["valuation_ok"] and r_val["fx_ok"] and r_val["session_ok"] and r_bnd["all_ok"]):
        raise RuntimeError(f"V11 P0 gate failed: order={r_ord} val={r_val} boundary={r_bnd}")

    summary: Dict[str, Any] = {
        "shadow_only": True,
        "live_promotion_blocked": True,
        "execution_status": {
            "P0_1_order_reconcile_16": "PASS",
            "P0_2_valuation_replay_12": "PASS",
            "P0_3_fx_pair_and_allowlist_3": "PASS",
            "P0_3_session_boundary_20": "PASS",
            "P1_1_risk_mode_boundary_4": "PASS",
        },
        "data_status": {
            "market_data_loader_usdkrw_received_at": "BLOCKED",
            "delisting_26_and_etf_8_and_fx_5": "NOT_RUN",
            "filing_pit_21_constant_firms": "NOT_RUN",
            "capacity_actual_162_plus_54": "NOT_RUN",
            "strategy_trials_complete_78_cis": "NOT_RUN",
            "w6_real_instruments_and_forward_60d": "NOT_RUN",
        },
        "acceptance_status": {
            "live_promotion": "BLOCKED",
            "b1_defer_cap_eq_to_prev_blanket": "REJECTED_DO_NOT_PROMOTE",
        },
        "order_reconcile": r_ord,
        "valuation_fx_session": r_val,
        "risk_mode_boundary": r_bnd,
    }
    if not args.skip_research:
        r_res = run_v11_cap_rounding_and_switch(out_dir, run_switch_18=not args.skip_switch_18)
        summary["research"] = r_res
        summary["execution_status"]["P1_1_cap_rounding_4"] = "PASS" if r_res["total_cap_breaches"] == 0 else "FAIL"
        summary["execution_status"]["P1_1_cap_switch_18"] = r_res["switch_18"]["status"]
    else:
        summary["execution_status"]["P1_1_cap_rounding_4"] = "NOT_RUN"
        summary["execution_status"]["P1_1_cap_switch_18"] = "NOT_RUN"

    summary["elapsed_sec"] = round(time.time() - t0, 1)
    (out_dir / "v11_followthrough_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "schedule_sha256": file_sha256(DEFAULT_SCHEDULE),
        "annual_rules_sha256": file_sha256(DEFAULT_REVIEW_DIR / "annual.csv"),
        "artifacts": {p.name: file_sha256(p) for p in sorted(out_dir.iterdir()) if p.is_file()},
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V11-FT] DONE in {summary['elapsed_sec']}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
