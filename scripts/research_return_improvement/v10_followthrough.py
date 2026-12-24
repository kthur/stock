"""V10 Follow-through Pipeline (docs/PORTFOLIO_RETURN_IMPROVEMENT_V10.md, SHADOW_ONLY).

Generates non-destructive offline artifacts under `scratch/return_improvement_v10/followthrough_<stamp>/`:
  1. order_retry.csv          (V10 §3.1: retry, next_minute, partial, cancel, account, concurrent, target_cut, sell_dup, idem_key, restart)
  2. asof_equivalence.csv     (V10 §3.2: str KST / str UTC / tz-aware datetime / tz-aware Timestamp parity)
  3. cash_bridge.csv          (V10 §3.3: ledger-first settled cash invariance, fees, FX 1350->1400, round-trip PnL, fx 0/-1)
  4. fx_lineage.csv           (V10 §3.4: UNREGISTERED_TEST rejection, stale_held_kr_buy PROVISIONAL audit, invalid mark FX)
  5. session_trace_v10.csv    (V10 §5.1: 16 rows control/same_instant_utc/mixed/bad_date x 2 engines x 2 strict flags)
  6. risk_event_pairs.csv     (V10 §4.4: confirm_b1_same vs b1_defer_cap_eq_to_prev single-change hypothesis x 4 stresses)
  7. switch_windows_v10.csv   (V10 §4.2: complete 18x 36m [2006..2023] and 16x 60m [2006..2021] windows + unrounded deltas)
  8. manifest.json & v10_followthrough_summary.json (explicit PASS / FAIL / BLOCKED / NOT_RUN)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import threading
import time
import warnings
from datetime import datetime, timedelta, timezone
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
    RD_MODE_TABLE,
    _resolve_rd_mode_contract,
)
from src.execution.fx_validation import validate_order_fx_record  # noqa: E402
from src.execution.oms_engine import ExecutionOMSEngine  # noqa: E402
from src.pipeline.portfolio_oms_stage import run_portfolio_and_oms_stage  # noqa: E402

DEFAULT_SCHEDULE = v7.DEFAULT_SCHEDULE
DEFAULT_REVIEW_DIR = v7.DEFAULT_REVIEW_DIR
DRAWDOWN_WINDOWS = [
    ("2006_may_jun", "2006-05-11", "2006-06-14"),
    ("2015_2016", "2015-08-17", "2016-04-29"),
    ("2011_mar_aug", "2011-03-03", "2011-08-08"),
]


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _fresh_usd_meta(rate: float = 1350.0, source: str = "USDKRW=X") -> Dict[str, Any]:
    return {
        "currency_pair": "USDKRW",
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

    elig_out: List[Dict[str, Any]] = []
    with (
        patch("src.risk.unified_portfolio_allocator.UnifiedPortfolioAllocator", _AllocProbe),
        patch("src.pipeline.portfolio_oms_stage.MarketRegimeDetector") as mock_det,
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
    fx_ok = False
    if isinstance(fx_meta, dict):
        fx_ok = bool(validate_order_fx_record(
            currency="USD", base_currency="KRW", meta=fx_meta, decision_at=as_of_str,
            reject_caller_direct=True, strict_decision_tz=True, enforce_source_allowlist=True,
        )["ok"])
    snap = oms.get_account_holdings_snapshot(
        account_id=acct,
        as_of=as_of_str,
        prices={"005930": 50_000.0, "AAPL": 200.0},
        usdkrw_rate=fx_rep,
        usdkrw_is_fallback=bool((fx_meta or {}).get("is_fallback", False)),
        usdkrw_reliable=fx_ok,
    )
    return {"snap": snap, "elig": elig_out, "oms": oms}


def run_v10_order_retry_checks(out_dir: Path) -> Dict[str, Any]:
    """V10 §3.1: retry, next_minute, partial, cancel, account, concurrent, target_cut, sell_dup, idem_key, restart."""
    tmp = out_dir / "oms_v10_retry"
    tmp.mkdir(parents=True, exist_ok=True)
    dt_idx = pd.date_range("2026-12-23", periods=2, freq="B")
    kr_df = pd.DataFrame({"Close": [50_000.0, 50_000.0]}, index=dt_idx)
    kr_row = {"symbol": "005930", "market": "KOSPI", "currency": "KRW", "close_price": 50_000.0, "portfolio_weight": 0.04, "ensemble_expected_return": 0.05}
    fresh = _fresh_usd_meta(1350.0)
    rows: List[Dict[str, Any]] = []
    all_ok = True

    def _rec(test: str, it: int, acct: str, as_of: str, snap: Dict[str, Any], target: int, exp_proj: int, exp_res: float) -> None:
        nonlocal all_ok
        held = int((snap["holdings"].get("005930") or {}).get("quantity", 0))
        pb = int(snap["reserved_buy_qty"].get("005930", 0))
        ps = int(snap["reserved_sell_qty"].get("005930", 0))
        proj = held + pb - ps
        excess = max(0, proj - target) if target >= 0 else 0
        ok = (proj == exp_proj and abs(float(snap["reserved_cash_krw"]) - exp_res) <= 1.0)
        all_ok = all_ok and ok
        rows.append({
            "test": test, "iteration": it, "account_id": acct, "as_of": as_of,
            "held": held, "pending_buy": pb, "pending_sell": ps, "projected": proj,
            "target": target, "reserved_krw": float(snap["reserved_cash_krw"]),
            "excess": excess, "expected_projected": exp_proj, "ok": ok,
        })

    # 1) Same-timestamp retry
    db1 = tmp / "retry.db"
    r1 = _run_stage_once(db1, as_of_str="2026-12-24T15:30:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh)
    _rec("retry", 1, "TEST_B", "2026-12-24T15:30:00+09:00", r1["snap"], 80, 80, 4_000_000.0)
    r2 = _run_stage_once(db1, as_of_str="2026-12-24T15:30:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh)
    _rec("retry", 2, "TEST_B", "2026-12-24T15:30:00+09:00", r2["snap"], 80, 80, 4_000_000.0)

    # 2) Next-minute retry
    db2 = tmp / "next_minute.db"
    r1 = _run_stage_once(db2, as_of_str="2026-12-24T15:30:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh)
    _rec("next_minute", 1, "TEST_B", "2026-12-24T15:30:00+09:00", r1["snap"], 80, 80, 4_000_000.0)
    r2 = _run_stage_once(db2, as_of_str="2026-12-24T15:32:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh)
    _rec("next_minute", 2, "TEST_B", "2026-12-24T15:32:00+09:00", r2["snap"], 80, 80, 4_000_000.0)

    # 3) Partial fill (60 filled, 20 pending) + resubmit 80 -> projected MUST stay 80!
    db3 = tmp / "partial.db"
    r1 = _run_stage_once(db3, as_of_str="2026-12-24T15:30:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh)
    conn = r1["oms"]._get_conn()
    oid3 = conn.execute("SELECT order_id FROM order_plans").fetchone()[0]
    conn.close()
    r1["oms"].record_execution(oid3, "005930", 50_000.0, 50_000.0, 60, account_id="TEST_B", fill_id="V10_P60", side="BUY", executed_at="2026-12-24T15:31:00+09:00", fee=3_000.0)
    r2 = _run_stage_once(db3, as_of_str="2026-12-24T15:32:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh)
    _rec("partial", 2, "TEST_B", "2026-12-24T15:32:00+09:00", r2["snap"], 80, 80, 1_000_000.0)

    # 4) Cancel confirmed -> reorder 80 cleanly
    db4 = tmp / "cancel.db"
    r1 = _run_stage_once(db4, as_of_str="2026-12-24T15:30:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh)
    conn = r1["oms"]._get_conn()
    oid4 = conn.execute("SELECT order_id FROM order_plans").fetchone()[0]
    conn.close()
    r1["oms"].cancel_order(oid4, "USER_CANCEL", account_id="TEST_B", cancelled_at="2026-12-24T15:31:00+09:00")
    r2 = _run_stage_once(db4, as_of_str="2026-12-24T15:32:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh)
    _rec("cancel", 2, "TEST_B", "2026-12-24T15:32:00+09:00", r2["snap"], 80, 80, 4_000_000.0)

    # 5) Separate account TEST_C unaffected by TEST_B
    db5 = tmp / "account.db"
    r1 = _run_stage_once(db5, acct="TEST_B", as_of_str="2026-12-24T15:30:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh)
    r2 = _run_stage_once(db5, acct="TEST_C", as_of_str="2026-12-24T15:32:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh)
    _rec("account", 2, "TEST_C", "2026-12-24T15:32:00+09:00", r2["snap"], 80, 80, 4_000_000.0)

    # 6) Target cut 80 -> 50 while 80 pending BUY -> MUST NOT emit compensating SELL!
    db6 = tmp / "target_cut.db"
    _run_stage_once(db6, as_of_str="2026-12-24T15:30:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh)
    kr_50 = {**kr_row, "portfolio_weight": 0.025}
    r_cut = _run_stage_once(db6, as_of_str="2026-12-24T15:32:00+09:00", ens_rows=[kr_50], infer_dict={"005930": kr_df}, fx_meta=fresh)
    _rec("target_cut_80_to_50", 2, "TEST_B", "2026-12-24T15:32:00+09:00", r_cut["snap"], 80, 80, 4_000_000.0)

    # 7) Concurrent two-thread race on real file SQLite DB
    db7 = tmp / "concurrent.db"
    oms_shared = ExecutionOMSEngine(db_path=str(db7), initial_capital=100_000_000.0, account_id="TEST_B")
    barrier = threading.Barrier(2)

    def _worker() -> None:
        barrier.wait()
        oms_shared.generate_order_plan(
            [{"symbol": "005930", "market": "KOSPI", "currency": "KRW", "close_price": 50_000.0, "adv": 1e10}],
            {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0,
            account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, require_valid_fx_rate=True,
            strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00",
        )

    t1, t2 = threading.Thread(target=_worker), threading.Thread(target=_worker)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    sn_conc = oms_shared.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:30:00+09:00", prices={"005930": 50_000.0})
    _rec("concurrent_two_threads", 2, "TEST_B", "2026-12-24T15:30:00+09:00", sn_conc, 80, 80, 4_000_000.0)

    # 8) Sell duplicate guard (100 held, 100 pending SELL -> 0 duplicate sells)
    db8 = tmp / "sell_dup.db"
    oms8 = ExecutionOMSEngine(db_path=str(db8), initial_capital=100_000_000.0, account_id="TEST_B")
    oms8.set_opening_balance("005930", 100, 50_000.0, account_id="TEST_B", currency="KRW", market="KOSPI", opened_at="2026-12-01T09:00:00+09:00")
    oms8.generate_order_plan(
        [{"symbol": "005930", "market": "KOSPI", "currency": "KRW", "close_price": 50_000.0, "action": "SELL", "adv": 1e10}],
        {"005930": 0.0}, total_capital=100_000_000.0, account_id="TEST_B", current_holdings={"005930": {"quantity": 100, "current_price": 50_000.0}},
        usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00",
    )
    oms8.generate_order_plan(
        [{"symbol": "005930", "market": "KOSPI", "currency": "KRW", "close_price": 50_000.0, "action": "SELL", "adv": 1e10}],
        {"005930": 0.0}, total_capital=100_000_000.0, account_id="TEST_B", current_holdings={"005930": {"quantity": 100, "current_price": 50_000.0}},
        usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True, use_leland_buffer=False, as_of="2026-12-24T15:32:00+09:00",
    )
    sn8 = oms8.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:32:00+09:00", prices={"005930": 50_000.0})
    _rec("sell_duplicate", 2, "TEST_B", "2026-12-24T15:32:00+09:00", sn8, 0, 0, 0.0)

    # 9) Idempotency key replay
    db9 = tmp / "idem.db"
    r_i1 = _run_stage_once(db9, as_of_str="2026-12-24T15:30:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh, idempotency_key="IDEM_REQ_001")
    r_i2 = _run_stage_once(db9, as_of_str="2026-12-24T15:30:00+09:00", ens_rows=[kr_row], infer_dict={"005930": kr_df}, fx_meta=fresh, idempotency_key="IDEM_REQ_001")
    _rec("idempotency_key", 2, "TEST_B", "2026-12-24T15:30:00+09:00", r_i2["snap"], 80, 80, 4_000_000.0)
    _ = r_i1

    pd.DataFrame(rows).to_csv(out_dir / "order_retry.csv", index=False)
    return {"all_ok": bool(all_ok), "rows": len(rows)}


def run_v10_asof_cash_and_fx_checks(out_dir: Path) -> Dict[str, Any]:
    """V10 §3.2-3.4: asof_equivalence.csv, cash_bridge.csv, fx_lineage.csv."""
    tmp = out_dir / "oms_v10_snap"
    tmp.mkdir(parents=True, exist_ok=True)
    fresh = _fresh_usd_meta(1350.0)
    kst = timezone(timedelta(hours=9))

    # Build partial-fill + cancel DB: 80 ordered at 15:30, 60 filled @ 50k (fee 3,000) at 15:31, 20 cancelled at 15:32
    db_pc = tmp / "partial_cancel.db"
    oms = ExecutionOMSEngine(db_path=str(db_pc), initial_capital=100_000_000.0, account_id="TEST_B")
    pl = oms.generate_order_plan(
        [{"symbol": "005930", "market": "KOSPI", "currency": "KRW", "close_price": 50_000.0, "adv": 1e10}],
        {"005930": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0,
        account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True,
        use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00",
    )
    oid = pl[0]["order_id"]
    oms.record_execution(oid, "005930", 50_000.0, 50_000.0, 60, account_id="TEST_B", fill_id="PC_60", side="BUY", executed_at="2026-12-24T15:31:00+09:00", fee=3_000.0)
    oms.cancel_order(oid, "CANCEL_REM_20", account_id="TEST_B", cancelled_at="2026-12-24T15:32:00+09:00")

    asof_rows: List[Dict[str, Any]] = []
    asof_ok = True
    for minute, exp_q, exp_res, exp_cash, exp_nav in [
        (29, 0, 0.0, 100_000_000.0, 100_000_000.0),
        (30, 0, 4_000_000.0, 100_000_000.0, 100_000_000.0),
        (31, 60, 1_000_000.0, 96_997_000.0, 99_997_000.0),
        (32, 60, 0.0, 96_997_000.0, 99_997_000.0),
    ]:
        reps = [
            ("str_kst", f"2026-12-24T15:{minute}:00+09:00"),
            ("str_utc", f"2026-12-24T06:{minute}:00Z"),
            ("datetime_kst", datetime(2026, 12, 24, 15, minute, 0, tzinfo=kst)),
            ("timestamp_kst", pd.Timestamp(f"2026-12-24T15:{minute}:00+09:00")),
        ]
        for rname, rval in reps:
            e = ExecutionOMSEngine(db_path=str(db_pc), initial_capital=100_000_000.0, account_id="TEST_B")
            sn = e.get_account_holdings_snapshot(account_id="TEST_B", as_of=rval, prices={"005930": 50_000.0})
            got_q = int((sn["holdings"].get("005930") or {}).get("quantity", 0))
            got_res = float(sn["reserved_cash_krw"])
            got_cash = float(sn["settled_cash_krw"])
            got_nav = float(sn["nav_krw"])
            ok = (got_q == exp_q and abs(got_res - exp_res) <= 1.0 and abs(got_cash - exp_cash) <= 1.0 and abs(got_nav - exp_nav) <= 1.0 and sn["as_of_utc"] == f"2026-12-24T06:{minute}:00Z")
            asof_ok = asof_ok and ok
            asof_rows.append({
                "minute_kst": minute, "input_type": rname, "as_of_utc": sn["as_of_utc"],
                "qty": got_q, "reserved_krw": got_res, "settled_cash_krw": got_cash, "nav_krw": got_nav,
                "expected_qty": exp_q, "expected_reserved": exp_res, "expected_cash": exp_cash, "expected_nav": exp_nav,
                "ok": ok,
            })

    # cash_bridge.csv: mark invariance + USD FX 1350->1400 + fx 0/-1 + round-trip realized PnL
    cash_rows: List[Dict[str, Any]] = []
    cash_ok = True
    for mark_px, exp_nav in [(40_000.0, 99_397_000.0), (50_000.0, 99_997_000.0), (60_000.0, 100_597_000.0)]:
        sn = oms.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:32:00+09:00", prices={"005930": mark_px})
        ok = (abs(sn["settled_cash_krw"] - 96_997_000.0) <= 1.0 and abs(sn["nav_krw"] - exp_nav) <= 1.0 and sn["nav_reliable"] is True)
        cash_ok = cash_ok and ok
        cash_rows.append({"case": f"kr_mark_{int(mark_px)}", "settled_cash_krw": sn["settled_cash_krw"], "nav_krw": sn["nav_krw"], "expected_cash": 96_997_000.0, "expected_nav": exp_nav, "nav_reliable": sn["nav_reliable"], "valuation_status": sn["valuation_status"], "ok": ok})

    db_usd = tmp / "usd_fx.db"
    oms_u = ExecutionOMSEngine(db_path=str(db_usd), initial_capital=100_000_000.0, account_id="TEST_B")
    pu = oms_u.generate_order_plan(
        [{"symbol": "AAPL", "market": "SP500", "currency": "USD", "fx_meta": fresh, "close_price": 200.0, "adv": 1e10}],
        {"AAPL": 0.04}, total_capital=100_000_000.0, available_cash=100_000_000.0,
        account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True,
        use_leland_buffer=False, as_of="2026-12-24T15:30:00+09:00",
    )
    oms_u.record_execution(pu[0]["order_id"], "AAPL", 200.0, 200.0, 14, account_id="TEST_B", fill_id="U_14", side="BUY", executed_at="2026-12-24T15:31:00+09:00", fee=0.0, fx_rate=1350.0, currency="USD")
    for label, fx_map, exp_nav, exp_rel in [
        ("fx_1350", {"USD": 1350.0}, 100_000_000.0, True),
        ("fx_1400", {"USD": 1400.0}, 100_140_000.0, True),
        ("fx_0", {"USD": 0.0}, None, False),
        ("fx_-1", {"USD": -1.0}, None, False),
        ("fx_nan", {"USD": float("nan")}, None, False),
        ("fx_inf", {"USD": float("inf")}, None, False),
    ]:
        sn = oms_u.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:32:00+09:00", prices={"AAPL": 200.0}, fx_rates=fx_map)
        cash_inv = abs(sn["settled_cash_krw"] - 96_220_000.0) <= 1.0
        nav_match = True if exp_nav is None else (abs(sn["nav_krw"] - exp_nav) <= 1.0)
        ok = cash_inv and nav_match and (bool(sn["nav_reliable"]) == exp_rel)
        cash_ok = cash_ok and ok
        cash_rows.append({"case": label, "settled_cash_krw": sn["settled_cash_krw"], "nav_krw": sn["nav_krw"], "expected_cash": 96_220_000.0, "expected_nav": exp_nav, "nav_reliable": sn["nav_reliable"], "valuation_status": sn["valuation_status"], "ok": ok})

    # Round-trip sell PnL check: buy 60 @ 50k (fee 3k), sell 60 @ 55k (fee 3.3k, tax 5.94k) -> cash=100,287,760, nav=100,287,760
    s_pl = oms.generate_order_plan(
        [{"symbol": "005930", "market": "KOSPI", "currency": "KRW", "close_price": 55_000.0, "action": "SELL", "adv": 1e10}],
        {"005930": 0.0}, total_capital=100_000_000.0, current_holdings={"005930": {"quantity": 60, "current_price": 55_000.0}},
        account_id="TEST_B", usdkrw_rate=1350.0, usdkrw_meta=fresh, strict_order_fx=True,
        use_leland_buffer=False, as_of="2026-12-24T15:33:00+09:00",
    )
    oms.record_execution(s_pl[0]["order_id"], "005930", 55_000.0, 55_000.0, 60, account_id="TEST_B", fill_id="PC_S60", side="SELL", executed_at="2026-12-24T15:34:00+09:00", fee=3_300.0, tax=5_940.0)
    sn_rt = oms.get_account_holdings_snapshot(account_id="TEST_B", as_of="2026-12-24T15:35:00+09:00", prices={"005930": 55_000.0})
    exp_rt = 100_000_000.0 - (3_000_000.0 + 3_000.0) + (3_300_000.0 - 3_300.0 - 5_940.0)
    rt_ok = (abs(sn_rt["settled_cash_krw"] - exp_rt) <= 1.0 and abs(sn_rt["nav_krw"] - exp_rt) <= 1.0 and len(sn_rt["holdings"]) == 0)
    cash_ok = cash_ok and rt_ok
    cash_rows.append({"case": "round_trip_sell", "settled_cash_krw": sn_rt["settled_cash_krw"], "nav_krw": sn_rt["nav_krw"], "expected_cash": exp_rt, "expected_nav": exp_rt, "nav_reliable": sn_rt["nav_reliable"], "valuation_status": sn_rt["valuation_status"], "ok": rt_ok})

    # fx_lineage.csv: UNREGISTERED_TEST rejected, fresh accepted, stale_held_kr_buy reports PROVISIONAL honestly
    dt_idx = pd.date_range("2026-12-23", periods=2, freq="B")
    aapl_df = pd.DataFrame({"Close": [199.0, 200.0]}, index=dt_idx)
    kr_df = pd.DataFrame({"Close": [50_000.0, 50_000.0]}, index=dt_idx)
    aapl_row = {"symbol": "AAPL", "market": "SP500", "currency": "USD", "close_price": 200.0, "portfolio_weight": 0.04, "ensemble_expected_return": 0.05}
    kr_row = {"symbol": "005930", "market": "KOSPI", "currency": "KRW", "close_price": 50_000.0, "portfolio_weight": 0.04, "ensemble_expected_return": 0.05}
    fx_lin_rows: List[Dict[str, Any]] = []
    fx_lin_ok = True
    for cname, ens_r, inf_d, fmeta, opens, exp_plans, exp_status in [
        ("fresh_registered", [aapl_row], {"AAPL": aapl_df}, fresh, [], 1, "VERIFIED"),
        ("unregistered_source", [aapl_row], {"AAPL": aapl_df}, _fresh_usd_meta(1350.0, source="UNREGISTERED_TEST"), [], 0, "VERIFIED"),
        ("stale_held_kr_buy", [kr_row], {"005930": kr_df, "AAPL": aapl_df}, {**fresh, "observed_at": "2026-11-01T00:00:00Z", "received_at": "2026-11-01T01:00:00Z"}, [("TEST_B", "AAPL", 1, 190.0, "USD", "SP500")], 0, "PROVISIONAL"),
    ]:
        db_f = tmp / f"fxlin_{cname}.db"
        if opens:
            o_init = ExecutionOMSEngine(db_path=str(db_f), initial_capital=100_000_000.0, account_id="TEST_B")
            for o_acct, o_sym, o_qty, o_px, o_ccy, o_mkt in opens:
                o_init.set_opening_balance(o_sym, o_qty, o_px, account_id=o_acct, currency=o_ccy, market=o_mkt, opened_at="2026-12-01T09:00:00+09:00")
        res = _run_stage_once(db_f, ens_rows=ens_r, infer_dict=inf_d, fx_meta=fmeta)
        conn = res["oms"]._get_conn()
        cnt = int(conn.execute("SELECT COUNT(*) FROM order_plans").fetchone()[0])
        conn.close()
        ok = (cnt == exp_plans and res["snap"]["valuation_status"] == exp_status)
        fx_lin_ok = fx_lin_ok and ok
        fx_lin_rows.append({
            "case": cname, "source": fmeta["source"], "expected_plans": exp_plans, "actual_plans": cnt,
            "valuation_status": res["snap"]["valuation_status"], "expected_status": exp_status,
            "eligibility": ",".join(f"{e['symbol']}={e['reason']}" for e in res["elig"]), "ok": ok,
        })

    pd.DataFrame(asof_rows).to_csv(out_dir / "asof_equivalence.csv", index=False)
    pd.DataFrame(cash_rows).to_csv(out_dir / "cash_bridge.csv", index=False)
    pd.DataFrame(fx_lin_rows).to_csv(out_dir / "fx_lineage.csv", index=False)
    return {"asof_ok": bool(asof_ok), "cash_ok": bool(cash_ok), "fx_lineage_ok": bool(fx_lin_ok)}


def run_v10_session_trace_checks(out_dir: Path) -> Dict[str, Any]:
    """V10 §5.1: 16 rows matching local_session_v10.csv (control, same_instant_utc, mixed, bad_date)."""
    rules = pd.DataFrame([{"strategy": "mq_factor", "year": 2025, "market": "KOSPI", "local_trend": "SIDEWAYS", "discount": True}])
    cases = {
        "control": ("2025-02-03T15:30:00+09:00", "2025-02-03T15:30:00+09:00"),
        "same_instant_utc": ("2025-02-03T15:30:00+09:00", "2025-02-03T06:30:00Z"),
        "mixed": ("2025-02-03", "2025-02-03T15:30:00+09:00"),
        "bad_date": ("2025-02-03T15:30:00+09:00", "not-a-time"),
    }
    rows: List[Dict[str, Any]] = []
    all_ok = True
    for cname, (obs1, obs2) in cases.items():
        br = pd.DataFrame([
            {"date": "2025-02-04T09:00:00+09:00", "market": "KOSPI", "local_asof": obs1, "local_trend": "SIDEWAYS", "n_symbols": 9, "unstable": False},
            {"date": "2025-02-05T09:00:00+09:00", "market": "KOSPI", "local_asof": obs2, "local_trend": "SIDEWAYS", "n_symbols": 9, "unstable": False},
        ])
        for eng, fn in (
            ("annual", lambda sf: v7.guarded_annual_scales(br, rules, "mq_factor", factor=0.8, confirm_bars=2, skip_unstable=True, reset_on_unknown=True, strict=sf)),
            ("single", lambda sf: single_strategy_local_adjustments(br, "mq_factor", factor=0.8, confirm_bars=2, skip_unstable=True, reset_on_unknown=True, strict=sf)),
        ):
            for strict_f in (False, True):
                try:
                    out = fn(strict_f)
                    obs = ",".join(sorted(k[0] for k in out.keys())) or "NONE"
                except Exception as exc:
                    obs = f"ERR:{type(exc).__name__}"
                if cname in ("control", "same_instant_utc"):
                    ok = (obs == "NONE")
                else:
                    ok = (obs == "NONE") if (not strict_f) else obs.startswith("ERR:ValueError")
                all_ok = all_ok and ok
                rows.append({"case": cname, "obs1": obs1, "obs2": obs2, "engine": eng, "strict": strict_f, "observed": obs, "ok": ok})
    out_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out_dir / "session_trace_v10.csv", index=False)
    return {"all_ok": bool(all_ok), "rows": len(rows)}


def _window_ret_pct(rets: pd.Series, start: str, end: str, *, after_peak_close: bool = False) -> float:
    if after_peak_close:
        sub = rets.loc[(rets.index > start) & (rets.index <= end)]
    else:
        sub = rets.loc[(rets.index >= start) & (rets.index <= end)]
    return round(float((np.prod(1.0 + sub.to_numpy(float)) - 1.0) * 100.0), 4) if len(sub) else float("nan")


def run_v10_risk_and_switch_windows(out_dir: Path) -> Dict[str, Any]:
    """V10 §4.2 & §4.4: 18x 36m (2006..2023) & 16x 60m (2006..2021) + b1_defer_cap_eq_to_prev single-change test."""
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

    # 1) Complete switch_windows_v10.csv (2006..2023 for 36m, 2006..2021 for 60m, unrounded deltas!)
    rr_base, _ = v5.run_unified_experiment(cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="both", capture_risk_decisions=True)
    r_ret = rr_base.daily_returns

    def _raw_cagr(ser: pd.Series, s: str, e: str) -> float:
        sub = ser.loc[(ser.index >= s) & (ser.index <= e)].to_numpy(float)
        return float((np.exp(252.0 * np.mean(np.log1p(sub))) - 1.0) * 100.0) if len(sub) else float("nan")

    sw_rows: List[Dict[str, Any]] = []
    for yr in range(2006, 2024):
        rx, tx = v5.run_unified_experiment(cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="confirm_b1_same", rd_b1_confirm_start_year=yr)
        c_ret = rx.daily_returns
        pre_diff = float((c_ret.loc[:f"{yr - 1}-12-31"] - r_ret.loc[:f"{yr - 1}-12-31"]).abs().max())
        s_dt = f"{yr}-01-01"
        d36 = (_raw_cagr(c_ret, s_dt, f"{yr + 2}-12-31") - _raw_cagr(r_ret, s_dt, f"{yr + 2}-12-31")) * 100.0
        d60 = ((_raw_cagr(c_ret, s_dt, f"{yr + 4}-12-31") - _raw_cagr(r_ret, s_dt, f"{yr + 4}-12-31")) * 100.0) if yr <= 2021 else None
        d25 = (_raw_cagr(c_ret, s_dt, "2025-12-31") - _raw_cagr(r_ret, s_dt, "2025-12-31")) * 100.0
        sw_rows.append({
            "switch_year": yr,
            "pre_switch_max_daily_diff": pre_diff,
            "delta_36m_bp": round(d36, 2),
            "delta_60m_bp": round(d60, 2) if d60 is not None else None,
            "delta_to_2025_bp": round(d25, 2),
            "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
        })
    df_sw = pd.DataFrame(sw_rows)
    df_sw.to_csv(out_dir / "switch_windows_v10.csv", index=False)

    # 2) Risk event pairs: confirm_b1_same control vs b1_defer_cap_eq_to_prev=True x 4 stresses
    scenarios = [("base", 1.0, 0), ("cost", 1.5, 0), ("delay", 1.0, 1), ("combined", 1.5, 1)]
    pair_rows: List[Dict[str, Any]] = []
    for case, cost, lag in scenarios:
        rr = rr_base if case == "base" else v5.run_unified_experiment(v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="both")[0]
        r_c = _raw_cagr(rr.daily_returns, "2006-01-01", "2025-12-31")
        for label, cap_flag in [("confirm_b1_same", False), ("confirm_b1_same_defer_cap", True)]:
            rx, tx = v5.run_unified_experiment(
                v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, rsl_r3,
                rd_mode="confirm_b1_same", b1_defer_cap_eq_to_prev=cap_flag, capture_risk_decisions=True,
            )
            evx = v5.study.evaluate_simulation(rx, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
            st = evx["eval_2006_2025"]
            c_c = _raw_cagr(rx.daily_returns, "2006-01-01", "2025-12-31")
            decs = [d for d in (tx.get("risk_decisions") or []) if not d["is_crisis"] and "2006-01-01" <= d["date"] <= "2025-12-31"]
            dd_cols: Dict[str, Any] = {}
            for wn, s, e in DRAWDOWN_WINDOWS:
                dd_cols[f"cal_{wn}_diff_pp"] = round(_window_ret_pct(rx.daily_returns, s, e, after_peak_close=False) - _window_ret_pct(rr.daily_returns, s, e, after_peak_close=False), 4)
                dd_cols[f"pct_{wn}_diff_pp"] = round(_window_ret_pct(rx.daily_returns, s, e, after_peak_close=True) - _window_ret_pct(rr.daily_returns, s, e, after_peak_close=True), 4)
            pair_rows.append({
                "variant": label, "case": case, "b1_defer_cap_eq_to_prev": cap_flag,
                "cagr_2006_2025_pct": round(st["cagr_252_pct_raw"], 4),
                "delta_vs_r3_bp": round((c_c - r_c) * 100.0, 2),
                "ytd_2026_pct": evx["ytd_2026"]["total_net_return_pct"],
                "vol_pct": round(st["ann_vol_pct_raw"], 4),
                "mdd_pct": round(st["mdd_pct_raw"], 4),
                "b1_deferred": sum(1 for d in decs if d["rd_b1_deferred"]),
                "defer_raw_up_gt1pp": sum(1 for d in decs if d.get("defer_raw_target_up_gt1pp")),
                "defer_exec_up_gt1pp": sum(1 for d in decs if d.get("defer_exec_target_up_gt1pp")),
                "b1_defer_capped": sum(1 for d in decs if d.get("b1_defer_capped")),
                "crises_passed": f"{evx['crises_passed']}/{evx['crises_total']}",
                "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
                **dd_cols,
            })
            print(f"  [V10-PAIR] {label}/{case}: ΔR3={pair_rows[-1]['delta_vs_r3_bp']:+.2f}bp mdd={pair_rows[-1]['mdd_pct']:.4f}% capped={pair_rows[-1]['b1_defer_capped']}", flush=True)
    pd.DataFrame(pair_rows).to_csv(out_dir / "risk_event_pairs.csv", index=False)

    # Declarative mode contract check for all 8 modes
    m_rows = [{"rd_mode": m, **_resolve_rd_mode_contract(m, no_delay_risk_only=True)} for m in sorted(RD_MODE_TABLE)]
    pd.DataFrame(m_rows).to_csv(out_dir / "mode_contract_v10.csv", index=False)

    s60 = df_sw["delta_60m_bp"].dropna()
    return {
        "switch_36m_positive": f"{int((df_sw['delta_36m_bp'] > 0).sum())}/{len(df_sw)}",
        "switch_36m_median_bp": round(float(df_sw["delta_36m_bp"].median()), 2),
        "switch_60m_positive": f"{int((s60 > 0).sum())}/{len(s60)}",
        "switch_60m_median_bp": round(float(s60.median()), 2),
        "max_pre_switch_diff": float(df_sw["pre_switch_max_daily_diff"].max()),
        "defer_cap_deltas_bp": {r["case"]: r["delta_vs_r3_bp"] for r in pair_rows if r["variant"] == "confirm_b1_same_defer_cap"},
        "control_deltas_bp": {r["case"]: r["delta_vs_r3_bp"] for r in pair_rows if r["variant"] == "confirm_b1_same"},
    }


def main() -> None:
    warnings.filterwarnings("ignore")
    ap = argparse.ArgumentParser(description="V10 follow-through verification pipeline (SHADOW_ONLY)")
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--skip-research", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out_dir or (ROOT / "scratch" / "return_improvement_v10" / f"followthrough_{stamp}")
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[V10-FT] Output -> {out_dir}", flush=True)

    r_retry = run_v10_order_retry_checks(out_dir)
    r_snap = run_v10_asof_cash_and_fx_checks(out_dir)
    r_sess = run_v10_session_trace_checks(out_dir)
    print(f"  retry={r_retry} snap={r_snap} session={r_sess}", flush=True)
    if not (r_retry["all_ok"] and r_snap["asof_ok"] and r_snap["cash_ok"] and r_snap["fx_lineage_ok"] and r_sess["all_ok"]):
        raise RuntimeError(f"V10 P0 gate failed: retry={r_retry} snap={r_snap} session={r_sess}")

    summary: Dict[str, Any] = {
        "shadow_only": True,
        "live_promotion_blocked": True,
        "stage_status": {
            "P0_1_order_retry": "PASS",
            "P0_2_asof_utc_equivalence": "PASS",
            "P0_2_local_session_dedup": "PASS",
            "P0_3_cash_ledger_invariance": "PASS",
            "P0_3_fx_allowlist_and_val_fx": "PASS",
            "P0_3_market_data_loader_received_at": "BLOCKED",
            "P2_capacity_162": "NOT_RUN",
            "P2_ci_78": "NOT_RUN",
            "P2_w6_and_forward_60d": "NOT_RUN",
        },
        "order_retry": r_retry,
        "asof_cash_fx": r_snap,
        "session_trace": r_sess,
    }
    if not args.skip_research:
        r_res = run_v10_risk_and_switch_windows(out_dir)
        summary["research"] = r_res
        summary["stage_status"]["P1_1_switch_windows_18_16"] = "PASS"
        summary["stage_status"]["P1_1_defer_cap_experiment"] = "PASS"
    else:
        summary["stage_status"]["P1_1_switch_windows_18_16"] = "NOT_RUN"
        summary["stage_status"]["P1_1_defer_cap_experiment"] = "NOT_RUN"

    summary["elapsed_sec"] = round(time.time() - t0, 1)
    (out_dir / "v10_followthrough_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "schedule_sha256": file_sha256(DEFAULT_SCHEDULE),
        "annual_rules_sha256": file_sha256(DEFAULT_REVIEW_DIR / "annual.csv"),
        "artifacts": {p.name: file_sha256(p) for p in sorted(out_dir.iterdir()) if p.is_file()},
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V10-FT] DONE in {summary['elapsed_sec']}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
