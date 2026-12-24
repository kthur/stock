"""V9 Follow-through Pipeline (docs/PORTFOLIO_RETURN_IMPROVEMENT_V9.md, SHADOW_ONLY).

Generates non-destructive, offline-reproducible artifacts under a fresh
`scratch/return_improvement_v9/followthrough_<stamp>/` directory:
  1. account_cash_replay.csv   (V9 §2.1: 20M/1B/0-cash/1M-cash/20M-cash NAV & cash parity)
  2. fx_lifecycle.csv          (V9 §2.2-2.3: 23 FX/account boundary cases + 8 JPY/USD PIT replay cases)
  3. session_trace.csv         (V9 §5.1: unified 16-row state-machine parity across both engines)
  4. mode_contract.csv         (V9 §3.4: declarative RD_MODE_TABLE contract + real branch activation)
  5. paired_events.csv         (V9 §3.2-3.3 & §4.1-4.3: corrected confirm_b1_same, switch_2006, 3 DD windows)
  6. switch_windows.csv        (V9 §4.3: multi-year policy switching 2006..2022, 36m & 60m outcomes)
  7. Optional --run-capacity-162 -> capacity_actual.csv (162 rows: A00/R3/confirm_b1_same x 54)
  8. Optional --fill-78-cis      -> strategy_trials_complete.csv (112/112 CIs)
  9. manifest.json & v9_followthrough_summary.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import warnings
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import patch

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement import v5_followthrough as v5  # noqa: E402
from scripts.research_return_improvement import v7_followthrough as v7  # noqa: E402
from scripts.research_return_improvement.config import ExperimentConfig  # noqa: E402
from scripts.research_return_improvement.market_adaptation import (  # noqa: E402
    single_strategy_local_adjustments,
)
from scripts.research_return_improvement.unified_ledger import (  # noqa: E402
    RD_MODE_TABLE,
    _resolve_rd_mode_contract,
)
from src.execution.oms_engine import ExecutionOMSEngine  # noqa: E402
from src.pipeline.portfolio_oms_stage import run_portfolio_and_oms_stage  # noqa: E402

DEFAULT_SCHEDULE = v7.DEFAULT_SCHEDULE
DEFAULT_REVIEW_DIR = v7.DEFAULT_REVIEW_DIR
DEFAULT_V5_DIR = v7.DEFAULT_V5_DIR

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


def _fresh_usd_meta(rate: float = 1350.0) -> Dict[str, Any]:
    return {
        "currency_pair": "USDKRW",
        "rate": float(rate),
        "quote_unit": 1.0,
        "observed_at": "2026-12-23T00:00:00Z",
        "received_at": "2026-12-23T01:00:00Z",
        "source": "USDKRW=X",
        "is_fallback": False,
    }


def _fresh_jpy_meta(rate_per_100: float = 900.0) -> Dict[str, Any]:
    return {
        "currency_pair": "JPYKRW",
        "rate": float(rate_per_100),
        "quote_unit": 100.0,
        "observed_at": "2026-12-23T00:00:00Z",
        "received_at": "2026-12-23T01:00:00Z",
        "source": "JPYKRW=X",
        "is_fallback": False,
    }


def _run_stage_case(
    tmp_dir: Path,
    case_id: str,
    *,
    capital: float = 100_000_000.0,
    acct: str = "TEST_B",
    as_of_str: Any = "2026-12-24T15:30:00+09:00",
    ens_rows: List[Dict[str, Any]],
    infer_dict: Dict[str, pd.DataFrame],
    fx_rep: Any = 1350.0,
    fx_meta: Optional[Dict[str, Any]] = None,
    opens: Optional[List[Tuple[str, str, int, float, str, str]]] = None,
    create_db: bool = True,
    strict_order_fx: bool = True,
) -> Dict[str, Any]:
    db_p = tmp_dir / f"{case_id}.db"
    if db_p.exists():
        db_p.unlink()
    if create_db:
        oms = ExecutionOMSEngine(db_path=str(db_p), initial_capital=capital, account_id=acct)
        for o_acct, o_sym, o_qty, o_px, o_ccy, o_mkt in (opens or []):
            conn = oms._get_conn()
            try:
                conn.execute(
                    """
                    INSERT INTO opening_positions (account_id, symbol, quantity, avg_cost, currency, market, sleeve_type, opened_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'CORE', '2026-12-01 09:00:00')
                    """,
                    (o_acct, o_sym, o_qty, o_px, o_ccy, o_mkt),
                )
                conn.commit()
            finally:
                conn.close()
    cfg = SimpleNamespace(portfolio_capital_krw=capital, max_gross_leverage=1.45, account_id=acct, as_of=as_of_str)
    ens_df = pd.DataFrame(ens_rows)
    alloc_rows = [{"symbol": r["symbol"], "weight": float(r.get("portfolio_weight", 0.04))} for r in ens_rows]
    captured: Dict[str, Any] = {}

    from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator as _RealAlloc

    class _AllocProbe:
        REGIME_ADAPTIVE_RISK_BUDGET = _RealAlloc.REGIME_ADAPTIVE_RISK_BUDGET

        def __init__(self, **_kw: Any) -> None:
            pass

        def allocate(self, **kw: Any) -> pd.DataFrame:
            captured["alloc_nav"] = float(kw.get("total_portfolio_value", -1.0))
            return pd.DataFrame(alloc_rows)

    orig_gen = ExecutionOMSEngine.generate_order_plan

    def _spy_gen(self: ExecutionOMSEngine, *a: Any, **kw: Any) -> Any:
        captured["plan_nav"] = kw.get("total_capital")
        captured["avail_cash"] = kw.get("available_cash")
        return orig_gen(self, *a, **kw)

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
            strict_order_fx=strict_order_fx,
        )

    plan_rows: List[Tuple[Any, ...]] = []
    snap_info: Dict[str, Any] = {}
    if db_p.exists():
        chk_oms = ExecutionOMSEngine(db_path=str(db_p), initial_capital=capital, account_id=acct)
        from src.execution.fx_validation import validate_order_fx_record as _vfx_chk
        _fx_chk_ok = False
        if isinstance(fx_meta, dict):
            _fx_chk_ok = bool(_vfx_chk(
                currency="USD", base_currency="KRW", meta=fx_meta,
                decision_at=as_of_str, reject_caller_direct=strict_order_fx,
                strict_decision_tz=strict_order_fx, enforce_source_allowlist=strict_order_fx,
            )["ok"])
        snap_info = chk_oms.get_account_holdings_snapshot(
            account_id=acct,
            as_of=as_of_str,
            usdkrw_rate=float(fx_rep) if isinstance(fx_rep, (int, float)) else 0.0,
            usdkrw_is_fallback=bool((fx_meta or {}).get("is_fallback", False)),
            usdkrw_reliable=_fx_chk_ok,
        )
        conn = chk_oms._get_conn()
        try:
            plan_rows = conn.execute("SELECT symbol, quantity, account_id, target_price, action FROM order_plans").fetchall()
        finally:
            conn.close()
    return {
        "case_id": case_id,
        "capital": capital,
        "alloc_nav": captured.get("alloc_nav"),
        "plan_nav": captured.get("plan_nav"),
        "avail_cash": captured.get("avail_cash"),
        "snap_nav": snap_info.get("nav_krw"),
        "snap_cash": snap_info.get("cash_krw"),
        "snap_reserved": snap_info.get("reserved_cash_krw"),
        "snap_avail_cash": snap_info.get("available_cash_krw"),
        "snap_nav_reliable": snap_info.get("nav_reliable"),
        "valuation_status": snap_info.get("valuation_status"),
        "eligibility": ",".join(f"{e['symbol']}={e['reason']}" for e in elig_out),
        "plans_count": len(plan_rows),
        "plan_detail": ",".join(f"{r[0]}:{r[1]}:{r[2]}" for r in plan_rows),
        "plan_rows": plan_rows,
    }


def run_v9_account_and_fx_checks(out_dir: Path) -> Dict[str, Any]:
    """V9 §2.1-2.3: 23 boundary cases + account/cash parity table + 8 currency/PIT replay rows."""
    tmp_dir = out_dir / "oms_v9_sqlite"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    fresh = _fresh_usd_meta(1350.0)
    stale_dt_idx = pd.date_range("2010-01-01", periods=2, freq="B")
    fresh_dt_idx = pd.date_range("2026-12-23", periods=2, freq="B")
    aapl_df = pd.DataFrame({"Close": [199.0, 200.0]}, index=fresh_dt_idx)
    kr_df = pd.DataFrame({"Close": [50_000.0, 50_000.0]}, index=fresh_dt_idx)
    halt_df = pd.DataFrame({"Close": [100_000.0, 100_000.0], "halted": [True, True]}, index=fresh_dt_idx)
    jpy_df = pd.DataFrame({"Close": [2490.0, 2500.0]}, index=fresh_dt_idx)
    aapl_row = {"symbol": "AAPL", "market": "SP500", "currency": "USD", "close_price": 200.0, "portfolio_weight": 0.04, "ensemble_expected_return": 0.05}
    kr_row = {"symbol": "005930", "market": "KOSPI", "currency": "KRW", "close_price": 50_000.0, "portfolio_weight": 0.04, "ensemble_expected_return": 0.05}

    specs = [
        ("fresh", dict(ens_rows=[aapl_row], infer_dict={"AAPL": aapl_df}, fx_meta=fresh), 1, 14),
        ("no_meta", dict(ens_rows=[aapl_row], infer_dict={"AAPL": aapl_df}, fx_meta=None), 0, None),
        ("direct_no_ts", dict(ens_rows=[aapl_row], infer_dict={"AAPL": aapl_df}, fx_meta={"currency_pair": "USDKRW", "rate": 1350.0, "source": "CALLER_DIRECT", "is_fallback": False}), 0, None),
        ("no_source", dict(ens_rows=[aapl_row], infer_dict={"AAPL": aapl_df}, fx_meta={**fresh, "source": ""}), 0, None),
        ("missing_receipt", dict(ens_rows=[aapl_row], infer_dict={"AAPL": aapl_df}, fx_meta={**fresh, "received_at": None}), 0, None),
        ("fallback", dict(ens_rows=[aapl_row], infer_dict={"AAPL": aapl_df}, fx_rep=1380.0, fx_meta={**fresh, "rate": 1380.0, "source": "REPORT_FALLBACK_DEFAULT", "is_fallback": True}), 0, None),
        ("fallback_bare_pick", dict(ens_rows=[{**aapl_row, "fx_rate": 1350.0}], infer_dict={"AAPL": aapl_df}, fx_rep=1380.0, fx_meta={**fresh, "rate": 1380.0, "source": "REPORT_FALLBACK_DEFAULT", "is_fallback": True}), 0, None),
        ("fresh_bare_pick_1", dict(ens_rows=[{**aapl_row, "fx_rate": 1.0}], infer_dict={"AAPL": aapl_df}, fx_meta=fresh), 0, None),
        ("fallback_held_kr_buy", dict(ens_rows=[kr_row], infer_dict={"005930": kr_df, "AAPL": aapl_df}, fx_rep=1380.0, fx_meta={**fresh, "rate": 1380.0, "source": "REPORT_FALLBACK_DEFAULT", "is_fallback": True}, opens=[("TEST_B", "AAPL", 1, 190.0, "USD", "SP500")]), 0, None),
        ("stale_held_kr_buy", dict(ens_rows=[kr_row], infer_dict={"005930": kr_df, "AAPL": aapl_df}, fx_rep=1350.0, fx_meta={**fresh, "observed_at": "2026-11-01T00:00:00Z", "received_at": "2026-11-01T01:00:00Z"}, opens=[("TEST_B", "AAPL", 1, 190.0, "USD", "SP500")]), 0, None),
        ("fresh_held_kr_buy", dict(ens_rows=[kr_row], infer_dict={"005930": kr_df, "AAPL": aapl_df}, fx_meta=fresh, opens=[("TEST_B", "AAPL", 1, 190.0, "USD", "SP500")]), 2, None),
        ("jpy_held_kr_buy", dict(ens_rows=[kr_row], infer_dict={"005930": kr_df, "7203.T": jpy_df}, fx_meta=fresh, opens=[("TEST_B", "7203.T", 1, 2500.0, "JPY", "JAPAN_TSE")]), 0, None),
        ("cap_20m", dict(capital=20_000_000.0, ens_rows=[aapl_row], infer_dict={"AAPL": aapl_df}, fx_meta=fresh), 1, 2),
        ("cap_1b", dict(capital=1_000_000_000.0, ens_rows=[aapl_row], infer_dict={"AAPL": aapl_df}, fx_meta=fresh), 1, 148),
        ("old_close", dict(ens_rows=[aapl_row], infer_dict={"AAPL": pd.DataFrame({"Close": [199.0, 200.0]}, index=stale_dt_idx)}, fx_meta=fresh), 0, None),
        ("inactive", dict(ens_rows=[{**aapl_row, "session_open": False}], infer_dict={"AAPL": aapl_df}, fx_meta=fresh), 0, None),
        ("future_kst_naive", dict(as_of_str="2026-12-24 15:30:00", ens_rows=[aapl_row], infer_dict={"AAPL": aapl_df}, fx_meta={**fresh, "received_at": "2026-12-24T07:00:00Z"}), 0, None),
        ("future_kst_aware", dict(as_of_str="2026-12-24T15:30:00+09:00", ens_rows=[aapl_row], infer_dict={"AAPL": aapl_df}, fx_meta={**fresh, "received_at": "2026-12-24T07:00:00Z"}), 0, None),
        ("unknown_ccy", dict(ens_rows=[{**aapl_row, "currency": "XYZ", "fx_rate": 1350.0}], infer_dict={"AAPL": aapl_df}, fx_meta=fresh), 0, None),
        ("fresh_no_snapshot", dict(ens_rows=[aapl_row], infer_dict={"AAPL": aapl_df}, fx_meta=fresh, create_db=False), 1, 14),
        ("cash_zero_held_kr", dict(ens_rows=[kr_row], infer_dict={"005930": kr_df, "000660": halt_df}, fx_meta=fresh, opens=[("TEST_B", "000660", 1000, 100_000.0, "KRW", "KOSPI")]), 0, None),
        ("cash_low_held_kr", dict(ens_rows=[kr_row], infer_dict={"005930": kr_df, "000660": halt_df}, fx_meta=fresh, opens=[("TEST_B", "000660", 990, 100_000.0, "KRW", "KOSPI")]), 0, 20),
        ("cash_high_held_kr", dict(ens_rows=[kr_row], infer_dict={"005930": kr_df, "000660": halt_df}, fx_meta=fresh, opens=[("TEST_B", "000660", 800, 100_000.0, "KRW", "KOSPI")]), 1, 80),
    ]

    fx_rows: List[Dict[str, Any]] = []
    acct_rows: List[Dict[str, Any]] = []
    all_23_ok = True
    acct_ids_keep = {"cap_20m", "cap_1b", "cash_zero_held_kr", "cash_low_held_kr", "cash_high_held_kr", "fresh_no_snapshot"}
    for cid, kw, exp_cnt, exp_qty in specs:
        res = _run_stage_case(tmp_dir, cid, **kw)
        cnt_ok = (res["plans_count"] == exp_cnt)
        if cid == "cash_low_held_kr":
            # V9 §2.1: cap at 20 shares (<= 1M KRW) OR hold/reject entire 4M buy order when cash is insufficient.
            cnt_ok = res["plans_count"] in (0, 1)
        qty_ok = True
        if exp_qty is not None and res["plan_rows"]:
            got_q = int(res["plan_rows"][0][1])
            qty_ok = (got_q <= exp_qty) if cid in ("cap_20m", "cap_1b", "cash_low_held_kr") else (got_q == exp_qty)
            if cid == "cap_20m":
                qty_ok = (got_q == 2)
            elif cid == "cap_1b":
                qty_ok = (got_q == 148)
        nav_ok = True
        if res["alloc_nav"] is not None and res["plan_nav"] is not None:
            nav_ok = abs(float(res["alloc_nav"]) - float(res["plan_nav"])) <= 1e-6
        cash_ok = True
        if cid == "cash_zero_held_kr":
            cash_ok = (res["avail_cash"] == 0.0 and res["plans_count"] == 0)
        elif cid == "cash_low_held_kr":
            cash_ok = (res["avail_cash"] == 1_000_000.0) and (
                res["plans_count"] == 0
                or float(res["plan_rows"][0][1]) * float(res["plan_rows"][0][3]) <= 1_000_000.0 + 1e-6
            )
        case_ok = bool(cnt_ok and qty_ok and nav_ok and cash_ok)
        all_23_ok = all_23_ok and case_ok
        rec_out = {
            "record_type": "BOUNDARY_23",
            "case_id": cid,
            "capital": res["capital"],
            "alloc_nav": res["alloc_nav"],
            "plan_nav": res["plan_nav"],
            "avail_cash": res["avail_cash"],
            "snap_cash": res["snap_cash"],
            "snap_reserved": res["snap_reserved"],
            "nav_reliable": res["snap_nav_reliable"],
            "valuation_status": res["valuation_status"],
            "eligibility": res["eligibility"],
            "expected_plans": exp_cnt,
            "actual_plans": res["plans_count"],
            "expected_qty": exp_qty,
            "plan_detail": res["plan_detail"],
            "nav_parity_ok": nav_ok,
            "cash_ok": cash_ok,
            "case_ok": case_ok,
        }
        fx_rows.append(rec_out)
        if cid in acct_ids_keep:
            acct_rows.append(rec_out)

    # V9 §2.3: 8-row JPY / USD currency & point-in-time replay proof (with restart & omitted fill currency inheritance!)
    pit_ok = True
    jpy_meta = _fresh_jpy_meta(900.0)
    replay_specs = [
        ("7203.T", "JAPAN_TSE", "JPY", 9.0, jpy_meta, 2500.0, 0.0225, 100, 2_250_000.0),
        ("AAPL", "SP500", "USD", 1350.0, fresh, 200.0, 0.0378, 14, 3_780_000.0),
    ]
    for sym, mkt, ccy, fx_unit, fmeta, px, wt, exp_q, exp_notional in replay_specs:
        db_r = tmp_dir / f"pit_{sym.replace('.', '_')}.db"
        if db_r.exists():
            db_r.unlink()
        oms = ExecutionOMSEngine(db_path=str(db_r), initial_capital=100_000_000.0, account_id="TEST_B")
        plans = oms.generate_order_plan(
            [{"symbol": sym, "market": mkt, "currency": ccy, "fx_meta": fmeta, "close_price": px, "adv": 1e10}],
            {sym: wt},
            total_capital=100_000_000.0,
            available_cash=100_000_000.0,
            account_id="TEST_B",
            usdkrw_rate=1350.0,
            usdkrw_meta=fresh,
            require_valid_fx_rate=True,
            strict_order_fx=True,
            use_leland_buffer=False,
            as_of="2026-12-24T15:30:00+09:00",
        )
        assert len(plans) == 1
        oid = plans[0]["order_id"]
        pq = int(plans[0]["quantity"])
        fx_rates_val = {"JPY": 9.0, "USD": 1350.0}
        phases = [
            ("past_while_open", "2026-12-01T09:00:00+09:00", 0.0, 0, "", 0.0),
            ("at_order", "2026-12-24T15:30:00+09:00", exp_notional, 0, "", 0.0),
        ]
        for ph, ao, exp_res, exp_h, exp_hccy, exp_mv in phases:
            e2 = ExecutionOMSEngine(db_path=str(db_r), initial_capital=100_000_000.0, account_id="TEST_B")
            sn = e2.get_account_holdings_snapshot(account_id="TEST_B", as_of=ao, prices={sym: px}, fx_rates=fx_rates_val, usdkrw_rate=1350.0)
            h_item = sn["holdings"].get(sym, {})
            got_res = float(sn["reserved_cash_krw"])
            got_h = int(h_item.get("quantity", 0))
            got_ccy = str(h_item.get("currency", ""))
            got_mv = float(h_item.get("market_value_krw") or 0.0)
            ok = (pq == exp_q and abs(got_res - exp_res) <= 1.0 and got_h == exp_h and got_ccy == exp_hccy and abs(got_mv - exp_mv) <= 1.0 and bool(sn["nav_reliable"]))
            pit_ok = pit_ok and ok
            fx_rows.append({
                "record_type": "CURRENCY_PIT_8", "case_id": f"{sym}:{ph}", "capital": 100_000_000.0,
                "alloc_nav": 100_000_000.0, "plan_nav": 100_000_000.0, "avail_cash": sn["available_cash_krw"],
                "snap_cash": sn["cash_krw"], "snap_reserved": got_res, "nav_reliable": sn["nav_reliable"],
                "valuation_status": sn["valuation_status"], "eligibility": f"held={got_h},ccy={got_ccy},mv={got_mv:.1f}",
                "expected_plans": 1, "actual_plans": len(plans), "expected_qty": exp_q, "plan_detail": f"{sym}:{pq}:TEST_B",
                "nav_parity_ok": True, "cash_ok": abs(got_res - exp_res) <= 1.0, "case_ok": ok,
            })
        # Record fill WITHOUT passing currency/fx_rate -> must inherit from order_plans (never overwrite JPY -> KRW)!
        oms.record_execution(oid, sym, px, px, pq, account_id="TEST_B", fill_id=f"PIT_{sym}_1", side="BUY", executed_at="2026-12-24T15:31:00+09:00")
        for ph, ao, exp_res, exp_h, exp_hccy, exp_mv in [
            ("at_order_after_fill", "2026-12-24T15:30:00+09:00", exp_notional, 0, "", 0.0),
            ("after_fill", "2026-12-24T15:40:00+09:00", 0.0, exp_q, ccy, exp_notional),
        ]:
            e3 = ExecutionOMSEngine(db_path=str(db_r), initial_capital=100_000_000.0, account_id="TEST_B")
            sn = e3.get_account_holdings_snapshot(account_id="TEST_B", as_of=ao, prices={sym: px}, fx_rates=fx_rates_val, usdkrw_rate=1350.0)
            h_item = sn["holdings"].get(sym, {})
            got_res = float(sn["reserved_cash_krw"])
            got_h = int(h_item.get("quantity", 0))
            got_ccy = str(h_item.get("currency", ""))
            got_mv = float(h_item.get("market_value_krw") or 0.0)
            ok = (pq == exp_q and abs(got_res - exp_res) <= 1.0 and got_h == exp_h and got_ccy == exp_hccy and abs(got_mv - exp_mv) <= 1.0 and bool(sn["nav_reliable"]))
            pit_ok = pit_ok and ok
            fx_rows.append({
                "record_type": "CURRENCY_PIT_8", "case_id": f"{sym}:{ph}", "capital": 100_000_000.0,
                "alloc_nav": 100_000_000.0, "plan_nav": 100_000_000.0, "avail_cash": sn["available_cash_krw"],
                "snap_cash": sn["cash_krw"], "snap_reserved": got_res, "nav_reliable": sn["nav_reliable"],
                "valuation_status": sn["valuation_status"], "eligibility": f"held={got_h},ccy={got_ccy},mv={got_mv:.1f}",
                "expected_plans": 1, "actual_plans": len(plans), "expected_qty": exp_q, "plan_detail": f"{sym}:{pq}:TEST_B",
                "nav_parity_ok": True, "cash_ok": abs(got_res - exp_res) <= 1.0, "case_ok": ok,
            })

    pd.DataFrame(acct_rows).to_csv(out_dir / "account_cash_replay.csv", index=False)
    pd.DataFrame(fx_rows).to_csv(out_dir / "fx_lifecycle.csv", index=False)
    return {"boundary_23_ok": bool(all_23_ok), "currency_pit_8_ok": bool(pit_ok), "account_rows": len(acct_rows), "fx_rows": len(fx_rows)}


def run_v9_session_trace_checks(out_dir: Path) -> Dict[str, Any]:
    """V9 §5.1: 16-row parity check comparing guarded_annual_scales and single_strategy_local_adjustments."""
    rules = pd.DataFrame([{"strategy": "mq_factor", "year": 2025, "market": "KOSPI", "local_trend": "SIDEWAYS", "discount": True}])
    cases = {
        "normal": [("2025-02-04", "2025-02-03", "SIDEWAYS", 9, False), ("2025-02-05", "2025-02-04", "SIDEWAYS", 9, False), ("2025-02-06", "2025-02-05", "SIDEWAYS", 9, False), ("2025-02-07", "2025-02-06", "SIDEWAYS", 9, False)],
        "missing": [("2025-02-04", "2025-02-03", "SIDEWAYS", 9, False), ("2025-02-05", None, "SIDEWAYS", 9, False), ("2025-02-06", "2025-02-05", "SIDEWAYS", 9, False), ("2025-02-07", "2025-02-06", "SIDEWAYS", 9, False)],
        "backward": [("2025-02-04", "2025-02-03", "SIDEWAYS", 9, False), ("2025-02-05", "2025-01-31", "SIDEWAYS", 9, False), ("2025-02-06", "2025-02-05", "SIDEWAYS", 9, False), ("2025-02-07", "2025-02-06", "SIDEWAYS", 9, False)],
        "duplicate_date": [("2025-02-04", "2025-02-03", "SIDEWAYS", 9, False), ("2025-02-04", "2025-02-02", "SIDEWAYS", 9, False)],
        "holiday": [("2025-02-04", "2025-02-03", "SIDEWAYS", 9, False), ("2025-02-05", "2025-02-03", "SIDEWAYS", 9, False), ("2025-02-06", "2025-02-05", "SIDEWAYS", 9, False), ("2025-02-07", "2025-02-06", "SIDEWAYS", 9, False)],
        "two_records_one_day": [("2025-02-04", "2025-02-03 10:00", "SIDEWAYS", 9, False), ("2025-02-05", "2025-02-03 15:00", "SIDEWAYS", 9, False), ("2025-02-06", "2025-02-04", "SIDEWAYS", 9, False), ("2025-02-07", "2025-02-05", "SIDEWAYS", 9, False)],
        "future": [("2025-02-04", "2025-02-03", "SIDEWAYS", 9, False), ("2025-02-05", "2025-02-10", "SIDEWAYS", 9, False), ("2025-02-06", "2025-02-05", "SIDEWAYS", 9, False), ("2025-02-07", "2025-02-06", "SIDEWAYS", 9, False)],
        "active_unstable_exit": [("2025-02-04", "2025-02-03", "SIDEWAYS", 9, False), ("2025-02-05", "2025-02-04", "SIDEWAYS", 9, False), ("2025-02-06", "2025-02-05", "BULL", 9, True), ("2025-02-07", "2025-02-06", "BULL", 9, True)],
    }
    expected_non_strict = {
        "normal": "2025-02-05,2025-02-06,2025-02-07",
        "missing": "2025-02-07",
        "backward": "2025-02-07",
        "duplicate_date": "ERR:Duplicate local market observation",
        "holiday": "2025-02-06,2025-02-07",
        "two_records_one_day": "2025-02-06,2025-02-07",
        "future": "2025-02-07",
        "active_unstable_exit": "2025-02-05,2025-02-06",
    }
    expected_strict = {
        **expected_non_strict,
        "missing": "ERR:Local session must be known before the signal",
        "backward": "ERR:Local session moved backwards",
        "future": "ERR:Local session must be known before the signal",
    }
    rows: List[Dict[str, Any]] = []
    all_ok = True
    for cname, items in cases.items():
        br = pd.DataFrame([{"date": d, "market": "KOSPI", "local_asof": la, "local_trend": tr, "n_symbols": n, "unstable": u} for d, la, tr, n, u in items])
        for eng, fn in (
            ("annual", lambda strict_f: v7.guarded_annual_scales(br, rules, "mq_factor", factor=0.8, confirm_bars=2, skip_unstable=True, reset_on_unknown=True, strict=strict_f)),
            ("single", lambda strict_f: single_strategy_local_adjustments(br, "mq_factor", factor=0.8, confirm_bars=2, skip_unstable=True, reset_on_unknown=True, strict=strict_f)),
        ):
            def _run(sf: bool) -> str:
                try:
                    out = fn(sf)
                    return ",".join(sorted(k[0] for k in out.keys()))
                except ValueError as exc:
                    return f"ERR:{exc}"

            ns_res = _run(False)
            st_res = _run(True)
            ok = (ns_res == expected_non_strict[cname] and st_res == expected_strict[cname])
            all_ok = all_ok and ok
            rows.append({"case": cname, "engine": eng, "result_non_strict": ns_res, "result_strict": st_res, "ok": ok})
    out_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out_dir / "session_trace.csv", index=False)
    return {"all_ok": bool(all_ok), "rows": len(rows)}


def _friction_decomp_bp(cand_pnl: List[Dict[str, Any]], ref_pnl: List[Dict[str, Any]], start: str = "2006-01-01", end: str = "2025-12-31") -> Dict[str, float]:
    dc = pd.DataFrame(cand_pnl)
    dr = pd.DataFrame(ref_pnl)
    dc = dc[(dc["date"] >= start) & (dc["date"] <= end)].set_index("date")
    dr = dr[(dr["date"] >= start) & (dr["date"] <= end)].set_index("date")
    idx = dc.index.intersection(dr.index)
    dc, dr = dc.loc[idx], dr.loc[idx]
    c_net = (np.exp(252.0 * np.mean(np.log1p(dc["net_ret"].to_numpy(float)))) - 1.0) * 100.0
    r_net = (np.exp(252.0 * np.mean(np.log1p(dr["net_ret"].to_numpy(float)))) - 1.0) * 100.0
    c_pre = (np.exp(252.0 * np.mean(np.log1p((dc["net_ret"] - dc["friction_drag"]).to_numpy(float)))) - 1.0) * 100.0
    r_pre = (np.exp(252.0 * np.mean(np.log1p((dr["net_ret"] - dr["friction_drag"]).to_numpy(float)))) - 1.0) * 100.0
    net_bp = (c_net - r_net) * 100.0
    pre_bp = (c_pre - r_pre) * 100.0
    return {
        "net_delta_bp": round(float(net_bp), 2),
        "pre_friction_delta_bp": round(float(pre_bp), 2),
        "friction_effect_bp": round(float(net_bp - pre_bp), 2),
    }


def _window_ret_pct(rets: pd.Series, start: str, end: str) -> float:
    sub = rets.loc[(rets.index >= start) & (rets.index <= end)]
    return round(float((np.prod(1.0 + sub.to_numpy(float)) - 1.0) * 100.0), 4) if len(sub) else float("nan")


def run_v9_mode_contract_and_paired_events(
    cfg_a00: ExperimentConfig,
    cfg_c: ExperimentConfig,
    ma: Any,
    panel: Any,
    bt_stock: Any,
    arrays: Any,
    vols: Any,
    rsl_r3: Any,
    out_dir: Path,
) -> Dict[str, Any]:
    """V9 §3.2-3.4 & §4.1-4.3: mode_contract.csv + paired_events.csv (corrected confirm_b1_same & switch_2006)."""
    contract_rows: List[Dict[str, Any]] = []
    for mode_name in sorted(RD_MODE_TABLE):
        ct = _resolve_rd_mode_contract(mode_name, no_delay_risk_only=True)
        contract_rows.append({
            "rd_mode": ct["rd_mode"],
            "b1_action": ct["b1_action"],
            "b1_require_same": ct["b1_require_same"],
            "b2_action": ct["b2_action"],
            "priority_order": ">".join(ct["priority_order"]),
        })

    # Parity check: R3 none vs no_delay_risk_only=False
    cfg_r3_std = ExperimentConfig(**{**cfg_c.to_dict(), "no_delay_risk_only": False})
    r_std, _ = v5.run_unified_experiment(cfg_r3_std, ma, panel, bt_stock, arrays, vols, rsl_r3)
    r_none, _ = v5.run_unified_experiment(cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="none")
    parity_max_diff = float((r_std.daily_returns - r_none.daily_returns).abs().max())
    if parity_max_diff > 1e-12:
        raise ValueError(f"R3 none parity violated: {parity_max_diff}")

    scenarios = [("base", 1.0, 0), ("cost", 1.5, 0), ("delay", 1.0, 1), ("combined", 1.5, 1)]
    r3_cache: Dict[str, Tuple[Any, Dict[str, Any]]] = {}
    a00_cache: Dict[str, Any] = {}
    for case, cost, lag in scenarios:
        a00_cache[case], _ = v5.run_unified_experiment(v5.study._with_stress(cfg_a00, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, None)
        r3_cache[case] = v5.run_unified_experiment(
            v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, rsl_r3,
            rd_mode="both", capture_risk_decisions=True, capture_pnl_series=True,
        )

    runs_spec = [
        ("confirm_b1_same", "confirm_b1_same", None, scenarios),
        ("switch_2006", "confirm_b1_same", 2006, scenarios),
        ("confirm_b1_mixed", "confirm_b1", None, [("base", 1.0, 0)]),
    ]
    paired_rows: List[Dict[str, Any]] = []
    for label, mode_n, start_yr, sc_list in runs_spec:
        for case, cost, lag in sc_list:
            rr, tr = r3_cache[case]
            ra = a00_cache[case]
            rx, tx = v5.run_unified_experiment(
                v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, rsl_r3,
                rd_mode=mode_n, rd_b1_confirm_start_year=start_yr, capture_risk_decisions=True, capture_pnl_series=True,
            )
            evx = v5.study.evaluate_simulation(rx, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
            st = evx["eval_2006_2025"]
            ca, r3a = v5.audit._aligned_eval(rx.daily_returns, rr.daily_returns)
            wins_r3 = int(((1 + ca).groupby(ca.index.year).prod() > (1 + r3a).groupby(r3a.index.year).prod()).sum())
            caa, aaa = v5.audit._aligned_eval(rx.daily_returns, ra.daily_returns)
            wins_a00 = int(((1 + caa).groupby(caa.index.year).prod() > (1 + aaa).groupby(aaa.index.year).prod()).sum())
            ci = v5._circular_block_bootstrap_ci(rx.daily_returns, rr.daily_returns)
            decomp = _friction_decomp_bp(tx["daily_pnl_rows"], tr["daily_pnl_rows"])
            decs = [d for d in (tx.get("risk_decisions") or []) if not d["is_crisis"] and "2006-01-01" <= d["date"] <= "2025-12-31"]
            b2_sig = sum(1 for d in decs if d["rd_branch_exec_eq"])
            b2_app = sum(1 for d in decs if d["rd_branch_exec_eq"] and d["rd_b2_applied"])
            same_day_defer_and_b2 = sum(1 for d in decs if d["rd_b1_deferred"] and d["rd_b2_applied"])
            defer_cnt = sum(1 for d in decs if d["rd_b1_deferred"])
            defer_up_1pp = sum(1 for d in decs if d.get("defer_new_target_up_gt1pp"))
            pre2006_diff = float((rx.daily_returns.loc[:"2005-12-31"] - rr.daily_returns.loc[:"2005-12-31"]).abs().max())
            dd_info = {f"dd_{wn}_diff_pp": round(_window_ret_pct(rx.daily_returns, s, e) - _window_ret_pct(rr.daily_returns, s, e), 4) for wn, s, e in DRAWDOWN_WINDOWS}
            if b2_sig > 0 and b2_app == 0:
                raise ValueError(f"{label}/{case}: branch 2 had {b2_sig} signals but 0 activations!")
            paired_rows.append({
                "variant": label,
                "rd_mode": mode_n,
                "b1_confirm_start_year": start_yr,
                "case": case,
                "cagr_2006_2025_pct": round(st["cagr_252_pct_raw"], 4),
                "cagr_2021_2025_pct": v5.study._slice_cagr(rx.daily_returns.index, rx.daily_returns, "2021-01-01", "2025-12-31"),
                "ytd_2026_pct": evx["ytd_2026"]["total_net_return_pct"],
                "sharpe": round(st["sharpe_raw"], 4),
                "vol_pct": round(st["ann_vol_pct_raw"], 4),
                "mdd_pct": round(st["mdd_pct_raw"], 4),
                "delta_vs_r3_bp": decomp["net_delta_bp"],
                "pre_friction_delta_bp": decomp["pre_friction_delta_bp"],
                "friction_effect_bp": decomp["friction_effect_bp"],
                "wins_vs_r3": wins_r3,
                "wins_vs_a00": wins_a00,
                "boot95_low_pp": ci["ci_low_pp"],
                "boot95_high_pp": ci["ci_high_pp"],
                "b2_applied": b2_app,
                "b2_signals": b2_sig,
                "same_day_defer_and_b2": same_day_defer_and_b2,
                "b1_deferred": defer_cnt,
                "defer_new_target_up_gt1pp": defer_up_1pp,
                "pre2006_max_daily_diff": pre2006_diff,
                "crises_passed": f"{evx['crises_passed']}/{evx['crises_total']}",
                "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
                **dd_info,
            })
            print(f"  [V9-PAIRED] {label}/{case}: ΔR3={decomp['net_delta_bp']:+.2f}bp (pre={decomp['pre_friction_delta_bp']:+.2f}, fric={decomp['friction_effect_bp']:+.2f}) b2={b2_app}/{b2_sig}", flush=True)

    # Also log R3 baseline activation counts in mode_contract.csv
    r3_decs = [d for d in (r3_cache["base"][1].get("risk_decisions") or []) if not d["is_crisis"] and "2006-01-01" <= d["date"] <= "2025-12-31"]
    r3_b2_sig = sum(1 for d in r3_decs if d["rd_branch_exec_eq"])
    r3_b2_app = sum(1 for d in r3_decs if d["rd_branch_exec_eq"] and d["rd_b2_applied"])
    cbs_base = next(r for r in paired_rows if r["variant"] == "confirm_b1_same" and r["case"] == "base")
    for cr in contract_rows:
        if cr["rd_mode"] == "both":
            cr["eval_base_b2_applied"] = r3_b2_app
            cr["eval_base_b2_signals"] = r3_b2_sig
        elif cr["rd_mode"] == "confirm_b1_same":
            cr["eval_base_b2_applied"] = cbs_base["b2_applied"]
            cr["eval_base_b2_signals"] = cbs_base["b2_signals"]
        else:
            cr["eval_base_b2_applied"] = None
            cr["eval_base_b2_signals"] = None

    pd.DataFrame(contract_rows).to_csv(out_dir / "mode_contract.csv", index=False)
    pd.DataFrame(paired_rows).to_csv(out_dir / "paired_events.csv", index=False)
    return {
        "r3_none_parity_max_diff": parity_max_diff,
        "paired_rows": len(paired_rows),
        "r3_base_b2": f"{r3_b2_app}/{r3_b2_sig}",
        "confirm_b1_same_base_b2": f"{cbs_base['b2_applied']}/{cbs_base['b2_signals']}",
        "confirm_b1_same_deltas_bp": {r["case"]: r["delta_vs_r3_bp"] for r in paired_rows if r["variant"] == "confirm_b1_same"},
        "switch_2006_deltas_bp": {r["case"]: r["delta_vs_r3_bp"] for r in paired_rows if r["variant"] == "switch_2006"},
    }


def run_v9_switch_windows(
    cfg_c: ExperimentConfig,
    ma: Any,
    panel: Any,
    bt_stock: Any,
    arrays: Any,
    vols: Any,
    rsl_r3: Any,
    out_dir: Path,
) -> Dict[str, Any]:
    """V9 §4.3: Multi-year switch_YYYY (2006..2022) measuring 36m/60m/to-2025 excess vs R3 from identical pre-switch state."""
    rr, _ = v5.run_unified_experiment(cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="both")
    r_ret = rr.daily_returns
    rows: List[Dict[str, Any]] = []
    for yr in range(2006, 2023):
        rx, tx = v5.run_unified_experiment(
            cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3,
            rd_mode="confirm_b1_same", rd_b1_confirm_start_year=yr,
        )
        c_ret = rx.daily_returns
        pre_end = f"{yr - 1}-12-31"
        pre_diff = float((c_ret.loc[:pre_end] - r_ret.loc[:pre_end]).abs().max())
        s_dt = f"{yr}-01-01"
        e36 = f"{yr + 2}-12-31"
        c36_c = v5.study._slice_cagr(c_ret.index, c_ret, s_dt, e36)
        c36_r = v5.study._slice_cagr(r_ret.index, r_ret, s_dt, e36)
        c60_c = v5.study._slice_cagr(c_ret.index, c_ret, s_dt, f"{yr + 4}-12-31") if yr <= 2020 else None
        c60_r = v5.study._slice_cagr(r_ret.index, r_ret, s_dt, f"{yr + 4}-12-31") if yr <= 2020 else None
        cp_c = v5.study._slice_cagr(c_ret.index, c_ret, s_dt, "2025-12-31")
        cp_r = v5.study._slice_cagr(r_ret.index, r_ret, s_dt, "2025-12-31")
        rows.append({
            "switch_year": yr,
            "pre_switch_max_daily_diff": pre_diff,
            "delta_36m_bp": round((c36_c - c36_r) * 100.0, 2),
            "cagr_36m_cand_pct": c36_c,
            "cagr_36m_r3_pct": c36_r,
            "delta_60m_bp": round((c60_c - c60_r) * 100.0, 2) if (c60_c is not None and c60_r is not None) else None,
            "cagr_to_2025_cand_pct": cp_c,
            "cagr_to_2025_r3_pct": cp_r,
            "delta_to_2025_bp": round((cp_c - cp_r) * 100.0, 2),
            "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
        })
    df_sw = pd.DataFrame(rows)
    df_sw.to_csv(out_dir / "switch_windows.csv", index=False)
    pos_36 = int((df_sw["delta_36m_bp"] > 0).sum())
    s60 = df_sw["delta_60m_bp"].dropna()
    pos_60 = int((s60 > 0).sum())
    pos_25 = int((df_sw["delta_to_2025_bp"] > 0).sum())
    return {
        "years": len(df_sw),
        "positive_36m": f"{pos_36}/{len(df_sw)}",
        "positive_60m": f"{pos_60}/{len(s60)}",
        "positive_to_2025": f"{pos_25}/{len(df_sw)}",
        "median_36m_bp": round(float(df_sw["delta_36m_bp"].median()), 2),
        "median_60m_bp": round(float(s60.median()), 2) if len(s60) else None,
        "worst_36m_year": int(df_sw.loc[df_sw["delta_36m_bp"].idxmin(), "switch_year"]),
        "worst_36m_bp": float(df_sw["delta_36m_bp"].min()),
        "best_36m_year": int(df_sw.loc[df_sw["delta_36m_bp"].idxmax(), "switch_year"]),
        "best_36m_bp": float(df_sw["delta_36m_bp"].max()),
        "max_pre_switch_diff": float(df_sw["pre_switch_max_daily_diff"].max()),
    }


def run_v9_capacity_actual_162(
    cfg_a00: ExperimentConfig,
    cfg_c: ExperimentConfig,
    ma: Any,
    panel: Any,
    bt_stock: Any,
    arrays: Any,
    vols: Any,
    rsl_r3: Any,
    out_dir: Path,
) -> Dict[str, Any]:
    """V9 §5.3: 162-row actual capacity grid (A00/R3/confirm_b1_same x 3 caps x 3 offsets x 3 lags x 2 costs)."""
    rows: List[Dict[str, Any]] = []
    for cap in (10_000_000.0, 100_000_000.0, 1_000_000_000.0):
        for off in (0, 4, 8):
            for lag in (0, 1, 2):
                for cost in (1.0, 1.5):
                    ca_cfg = ExperimentConfig(**{**cfg_a00.to_dict(), "initial_capital_krw": cap, "rebalance_offset_bars": off, "extra_exec_lag_bars": lag, "total_friction_multiplier": cost})
                    cc_cfg = ExperimentConfig(**{**cfg_c.to_dict(), "initial_capital_krw": cap, "rebalance_offset_bars": off, "extra_exec_lag_bars": lag, "total_friction_multiplier": cost})
                    ra, _ = v5.run_unified_experiment(ca_cfg, ma, panel, bt_stock, arrays, vols, None)
                    rr, _ = v5.run_unified_experiment(cc_cfg, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="both")
                    rc, _ = v5.run_unified_experiment(cc_cfg, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="confirm_b1_same")
                    eva = v5.study.evaluate_simulation(ra, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
                    evr = v5.study.evaluate_simulation(rr, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
                    evc = v5.study.evaluate_simulation(rc, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
                    a_cagr = eva["eval_2006_2025"]["cagr_252_pct_raw"]
                    r_cagr = evr["eval_2006_2025"]["cagr_252_pct_raw"]
                    for m_name, res_m, ev_m in (("A00", ra, eva), ("R3", rr, evr), ("confirm_b1_same", rc, evc)):
                        st_m = ev_m["eval_2006_2025"]
                        aa, bb = v5.audit._aligned_eval(res_m.daily_returns, ra.daily_returns)
                        wa = int(((1 + aa).groupby(aa.index.year).prod() > (1 + bb).groupby(bb.index.year).prod()).sum()) if m_name != "A00" else 0
                        rows.append({
                            "capital_krw": int(cap), "offset": off, "extra_lag": lag, "friction_mult": cost,
                            "model": m_name,
                            "cagr_2006_2025_pct": round(st_m["cagr_252_pct_raw"], 4),
                            "delta_vs_a00_bp": round((st_m["cagr_252_pct_raw"] - a_cagr) * 100.0, 2),
                            "delta_vs_r3_bp": round((st_m["cagr_252_pct_raw"] - r_cagr) * 100.0, 2),
                            "vol_pct": round(st_m["ann_vol_pct_raw"], 4),
                            "mdd_pct": round(st_m["mdd_pct_raw"], 4),
                            "wins_vs_a00": wa,
                            "ytd_2026_pct": ev_m["ytd_2026"]["total_net_return_pct"],
                            "crises_passed": f"{ev_m['crises_passed']}/{ev_m['crises_total']}",
                        })
    df_cap = pd.DataFrame(rows)
    expected_keys = {
        (int(cap), off, lag, cost, m_n)
        for cap in (10_000_000.0, 100_000_000.0, 1_000_000_000.0)
        for off in (0, 4, 8)
        for lag in (0, 1, 2)
        for cost in (1.0, 1.5)
        for m_n in ("A00", "R3", "confirm_b1_same")
    }
    actual_keys_list = [
        (int(r.capital_krw), int(r.offset), int(r.extra_lag), float(r.friction_mult), str(r.model))
        for r in df_cap.itertuples(index=False)
    ]
    if len(actual_keys_list) != len(set(actual_keys_list)):
        raise ValueError("Duplicate keys detected in capacity_actual.csv")
    if set(actual_keys_list) != expected_keys:
        raise ValueError(f"Capacity key mismatch: missing={len(expected_keys - set(actual_keys_list))}, extra={len(set(actual_keys_list) - expected_keys)}")
    df_cap.to_csv(out_dir / "capacity_actual.csv", index=False)
    return {"rows": len(df_cap)}


def main() -> None:
    warnings.filterwarnings("ignore")
    ap = argparse.ArgumentParser(description="V9 follow-through verification pipeline (SHADOW_ONLY)")
    ap.add_argument("--schedule", type=Path, default=DEFAULT_SCHEDULE)
    ap.add_argument("--review-dir", type=Path, default=DEFAULT_REVIEW_DIR)
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--skip-risk-paths", action="store_true")
    ap.add_argument("--skip-switch-windows", action="store_true")
    ap.add_argument("--run-capacity-162", action="store_true")
    ap.add_argument("--fill-78-cis", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out_dir or (ROOT / "scratch" / "return_improvement_v9" / f"followthrough_{stamp}")
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[V9-FT] Writing non-destructive artifacts to {out_dir}", flush=True)

    print("[1/5] §2.1-2.3 Account/cash parity (23 cases) & JPY/USD PIT replay (8 rows)...", flush=True)
    fx_sum = run_v9_account_and_fx_checks(out_dir)
    print(f"  boundary_23_ok={fx_sum['boundary_23_ok']} currency_pit_8_ok={fx_sum['currency_pit_8_ok']}", flush=True)
    if not (fx_sum["boundary_23_ok"] and fx_sum["currency_pit_8_ok"]):
        raise RuntimeError(f"V9 P0 OMS/FX check failed: {fx_sum}")

    print("[2/5] §5.1 Unified session-dedup state machine checks (16 rows)...", flush=True)
    ms_sum = run_v9_session_trace_checks(out_dir)
    print(f"  session_trace_ok={ms_sum['all_ok']} rows={ms_sum['rows']}", flush=True)
    if not ms_sum["all_ok"]:
        raise RuntimeError(f"V9 session trace check failed: {ms_sum}")

    summary: Dict[str, Any] = {
        "shadow_only": True,
        "live_promotion_blocked": True,
        "v8_confirm_b1_same_4of4_withdrawn": True,
        "schedule_sha256": file_sha256(args.schedule),
        "annual_rules_sha256": file_sha256(args.review_dir / "annual.csv"),
        "account_and_fx": fx_sum,
        "session_trace": ms_sum,
    }

    if not args.skip_risk_paths or not args.skip_switch_windows or args.run_capacity_162 or args.fill_78_cis:
        schedule = v5._load_purged_schedule(args.schedule)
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
        rsl_r3 = v5.audit._SelectiveLazyAlphaResolver(panel, bt_stock, factor_cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule)
        summary["ma_synthetic_rows"] = int(ma.get_synthetic_row_count())
        summary["stock_synthetic_rows"] = int(pipe.get_synthetic_row_count())
        summary["strict_76"] = len(panel.symbols)

        if not args.skip_risk_paths:
            print("[3/5] §3.2-3.4 Mode contract & paired corrected confirm_b1_same / switch_2006...", flush=True)
            summary["paired_events"] = run_v9_mode_contract_and_paired_events(cfg_a00, cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3, out_dir)

        if not args.skip_switch_windows:
            print("[4/5] §4.3 Multi-year switch_windows (2006..2022)...", flush=True)
            summary["switch_windows"] = run_v9_switch_windows(cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3, out_dir)

        if args.run_capacity_162:
            print("[5a/5] §5.3 Running actual 162-row capacity grid...", flush=True)
            summary["capacity_162"] = run_v9_capacity_actual_162(cfg_a00, cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3, out_dir)

        if args.fill_78_cis:
            print("[5b/5] §5.3 Filling 78 missing bootstrap CIs...", flush=True)
            annual_df = pd.read_csv(args.review_dir / "annual.csv")
            breadth = v5.local_breadth(panel, list(calendar[calendar.year >= 2006]))
            summary["ci_completion"] = v7.fill_missing_78_cis(cfg_c, ma, panel, bt_stock, arrays, vols, factor_cache, schedule, drop_non_rule, breadth, annual_df, out_dir)

    summary["elapsed_sec"] = round(time.time() - t0, 1)
    (out_dir / "v9_followthrough_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "schedule_sha256": file_sha256(args.schedule),
        "annual_rules_sha256": file_sha256(args.review_dir / "annual.csv"),
        "artifacts": {p.name: file_sha256(p) for p in sorted(out_dir.iterdir()) if p.is_file()},
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V9-FT] DONE in {summary['elapsed_sec']}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
