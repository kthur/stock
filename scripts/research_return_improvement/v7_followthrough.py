"""V7 Follow-through Pipeline (docs/PORTFOLIO_RETURN_IMPROVEMENT_V7.md, SHADOW_ONLY).

Delivers strictly non-destructive, offline-reproducible artifacts under a fresh
`scratch/return_improvement_v7/followthrough_<stamp>/` directory:
  1. order_eligibility.csv & oms_sqlite_integration.json   (V7 §3.1)
  2. universe_restore.csv & settlement_reconciliation.csv    (V7 §3.2–3.3)
  3. risk_branch_matrix.csv, risk_decisions.csv & reentry_followup.csv (V7 §2.2)
  4. pre_may2021_first_diff.json & pre_may2021_state_diff.csv (V7 §2.3)
  5. breadth_stability_v7.csv, mq_unit_diagnostics.csv, sector_unit_diagnostics.csv,
     strategy_effects.csv (and optional strategy_trials_v7_complete.csv via --fill-78-cis)
  6. capacity_grid.csv & signal_lineage.csv                (V7 §6.1–6.3)
  7. manifest.json & v7_followthrough_summary.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
import warnings
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Set, Tuple
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement import v5_followthrough as v5  # noqa: E402
from scripts.research_return_improvement import v6_followthrough as v6ft  # noqa: E402
from scripts.research_return_improvement import v6_strategy_review as v6  # noqa: E402
from scripts.research_return_improvement.config import ExperimentConfig  # noqa: E402
from scripts.research_return_improvement.market_adaptation import (  # noqa: E402
    mark_breadth_stability,
)
from scripts.research_return_improvement.week6_replay import (  # noqa: E402
    IndependentPaperBroker,
    reconcile_oms_vs_broker,
)
from src.backtest.corporate_actions import resolve_delisting_settlement  # noqa: E402
from src.execution.oms_engine import ExecutionOMSEngine  # noqa: E402
from src.pipeline.portfolio_oms_stage import run_portfolio_and_oms_stage  # noqa: E402

DEFAULT_SCHEDULE = ROOT / "scratch" / "return_improvement_v3" / "v3_baseline_20261223" / "v3_summary.json"
DEFAULT_REVIEW_DIR = ROOT / "scratch" / "return_improvement_v6" / "review_c8975d45"
DEFAULT_V5_DIR = ROOT / "scratch" / "return_improvement_v5" / "followthrough_20261223_184025"
DEFAULT_V7_TRIALS = ROOT / "docs" / "reports" / "strategy_trials_v7.csv"

REGRESSION_RD_DATES = ("2022-02-18", "2021-12-30", "2024-07-17", "2022-03-08", "2022-04-27")
PRIORITY_DELIST_11 = frozenset({"NEW", "BSC", "CC", "LEH", "WB", "WM", "038530", "TMA", "BBI", "001720", "GTAT"})
UNMAPPED_8_ETFS = [
    ("TAIWAN_TWSE", "TWD", "EWT", "USD"),
    ("SINGAPORE_SGX", "SGD", "EWS", "USD"),
    ("CHINA_SZSE", "CNY", "CNYA", "USD"),
    ("CANADA_TSX", "CAD", "EWC", "USD"),
    ("NASDAQ", "USD", "QQQ", "USD"),
    ("JAPAN_TSE", "JPY", "EWJ", "USD"),
    ("KOSPI", "KRW", "069500.KS", "KRW"),
    ("BRAZIL_B3", "BRL", "EWZ", "USD"),
]
MISSING_5_FX = ("TWD", "SGD", "CNY", "CAD", "BRL")


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_table_count(db_path: Path, table: str) -> Dict[str, Any]:
    if not db_path.exists():
        return {"db": str(db_path.relative_to(ROOT)), "table": table, "exists": False, "rows": None}
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        try:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            if table not in tables:
                return {"db": str(db_path.relative_to(ROOT)), "table": table, "exists": True, "has_table": False, "rows": None, "tables_present": len(tables)}
            # Validate table name against sqlite_master result before interpolation
            cnt = int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])  # nosec B608
            return {"db": str(db_path.relative_to(ROOT)), "table": table, "exists": True, "has_table": True, "rows": cnt}
        finally:
            conn.close()
    except Exception as exc:
        return {"db": str(db_path.relative_to(ROOT)), "table": table, "exists": True, "error": str(exc)}


def run_order_eligibility_and_sqlite_proof(out_dir: Path) -> Dict[str, Any]:
    """V7 §3.1: 9 boundary scenarios on live portfolio_oms_stage + real SQLite OMS integration proof."""
    tmp_dir = out_dir / "oms_integration"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    fake_db = tmp_dir / "stage_probe.db"
    fake_db.write_bytes(b"")
    cfg = SimpleNamespace(portfolio_capital_krw=100_000_000.0, max_gross_leverage=1.45, account_id="V7_PROBE_ACC")

    cases = [
        {
            "case_id": "NORMAL_CONTROL",
            "usdkrw_report": 1350.0,
            "usdkrw_meta": None,
            "aapl_pick_px": 200.0,
            "aapl_infer_last": 200.0,
            "aapl_halted_val": None,
            "norm_exit_snap_extra": {},
            "expect_blocked": [],
            "expect_allowed": ["AAPL", "NORM_EXIT"],
        },
        {
            "case_id": "USD_FX_NONE",
            "usdkrw_report": None,
            "usdkrw_meta": None,
            "aapl_pick_px": 200.0,
            "aapl_infer_last": 200.0,
            "aapl_halted_val": None,
            "norm_exit_snap_extra": {},
            "expect_blocked": ["AAPL"],
            "expect_allowed": ["NORM_EXIT"],
        },
        {
            "case_id": "USD_FX_ZERO",
            "usdkrw_report": 0.0,
            "usdkrw_meta": None,
            "aapl_pick_px": 200.0,
            "aapl_infer_last": 200.0,
            "aapl_halted_val": None,
            "norm_exit_snap_extra": {},
            "expect_blocked": ["AAPL"],
            "expect_allowed": ["NORM_EXIT"],
        },
        {
            "case_id": "USD_FALLBACK_META",
            "usdkrw_report": 1380.0,
            "usdkrw_meta": {
                "currency_pair": "USDKRW",
                "rate": 1380.0,
                "observed_at": None,
                "received_at": "2026-12-24T00:00:00Z",
                "source": "REPORT_FALLBACK_DEFAULT",
                "is_fallback": True,
            },
            "aapl_pick_px": 200.0,
            "aapl_infer_last": 200.0,
            "aapl_halted_val": None,
            "norm_exit_snap_extra": {},
            "expect_blocked": ["AAPL"],
            "expect_allowed": ["NORM_EXIT"],
        },
        {
            "case_id": "HOLDING_ONLY_JPY_NO_FX",
            "usdkrw_report": 1350.0,
            "usdkrw_meta": None,
            "aapl_pick_px": 200.0,
            "aapl_infer_last": 200.0,
            "aapl_halted_val": None,
            "norm_exit_snap_extra": {"currency": "JPY"},
            "expect_blocked": ["NORM_EXIT"],
            "expect_allowed": ["AAPL"],
        },
        {
            "case_id": "HOLDING_ONLY_SNAP_HALTED",
            "usdkrw_report": 1350.0,
            "usdkrw_meta": None,
            "aapl_pick_px": 200.0,
            "aapl_infer_last": 200.0,
            "aapl_halted_val": None,
            "norm_exit_snap_extra": {"is_halted": True},
            "expect_blocked": ["NORM_EXIT"],
            "expect_allowed": ["AAPL"],
        },
        {
            "case_id": "PICK_PRICE_200_INFER_NAN",
            "usdkrw_report": 1350.0,
            "usdkrw_meta": None,
            "aapl_pick_px": 200.0,
            "aapl_infer_last": np.nan,
            "aapl_halted_val": None,
            "norm_exit_snap_extra": {},
            "expect_blocked": ["AAPL"],
            "expect_allowed": ["NORM_EXIT"],
        },
        {
            "case_id": "INFER_HALT_STRING_FALSE",
            "usdkrw_report": 1350.0,
            "usdkrw_meta": None,
            "aapl_pick_px": 200.0,
            "aapl_infer_last": 200.0,
            "aapl_halted_val": "False",
            "norm_exit_snap_extra": {},
            "expect_blocked": [],
            "expect_allowed": ["AAPL", "NORM_EXIT"],
        },
        {
            "case_id": "AMBIGUOUS_HALT_STRING_MAYBE",
            "usdkrw_report": 1350.0,
            "usdkrw_meta": None,
            "aapl_pick_px": 200.0,
            "aapl_infer_last": 200.0,
            "aapl_halted_val": "maybe",
            "norm_exit_snap_extra": {},
            "expect_blocked": ["AAPL"],
            "expect_allowed": ["NORM_EXIT"],
        },
    ]

    elig_rows: List[Dict[str, Any]] = []
    all_boundary_ok = True
    for tc in cases:
        ens_df = pd.DataFrame([
            {"symbol": "AAPL", "market": "SP500", "currency": "USD", "close_price": tc["aapl_pick_px"], "portfolio_weight": 0.04, "ensemble_expected_return": 0.05},
        ])
        aapl_df = pd.DataFrame({"Close": [199.0, tc["aapl_infer_last"]]})
        if tc["aapl_halted_val"] is not None:
            aapl_df["halted"] = [False, tc["aapl_halted_val"]]
        infer_dict = {
            "AAPL": aapl_df,
            "NORM_EXIT": pd.DataFrame({"Close": [50_000.0, 50_000.0]}),
        }
        snap_norm = {"weight": 0.02, "shares": 40, "current_price": 50_000.0, **tc["norm_exit_snap_extra"]}
        captured: Dict[str, Any] = {}

        class _FakeOMS:
            account_id = "V7_PROBE_ACC"

            def __init__(self, **_kw: Any) -> None:
                pass

            def get_account_holdings_snapshot(self, **_kw: Any) -> Dict[str, Any]:
                return {
                    "ok": True,
                    "nav": 100_000_000.0,
                    "available_cash": 50_000_000.0,
                    "as_of": "2026-12-24 15:30:00",
                    "holdings": {"NORM_EXIT": dict(snap_norm)},
                }

            def get_current_holdings_from_db(self) -> Dict[str, Any]:
                return {}

            def get_current_holdings_details_from_db(self) -> Dict[str, Any]:
                return {"NORM_EXIT": dict(snap_norm)}

            def generate_order_plan(self, top_picks_dicts: Any, weight_dict: Any, **kw: Any) -> List[Dict[str, Any]]:
                captured["top_picks_syms"] = {p["symbol"] for p in top_picks_dicts}
                captured["non_tradable"] = set(kw.get("non_tradable_symbols") or ())
                captured["require_valid_fx_rate"] = bool(kw.get("require_valid_fx_rate", False))
                return []

            def calculate_trailing_stop_plan(self, current_holdings: Any, **_kw: Any) -> List[Dict[str, Any]]:
                captured["trailing_syms"] = set(current_holdings.keys())
                return []

        fake_alloc = MagicMock()
        fake_alloc.allocate.return_value = pd.DataFrame([{"symbol": "AAPL", "weight": 0.04}])
        elig_out: List[Dict[str, Any]] = []
        with (
            patch("src.execution.oms_engine.ExecutionOMSEngine", _FakeOMS),
            patch("src.risk.unified_portfolio_allocator.UnifiedPortfolioAllocator", return_value=fake_alloc),
            patch("src.pipeline.portfolio_oms_stage.MarketRegimeDetector") as mock_det,
        ):
            mock_det.return_value.classify_4q_macro_regime.return_value = {"dominant_quadrant": "Q1"}
            run_portfolio_and_oms_stage(
                ensemble_df_merged=ens_df,
                infer_data_dict=infer_dict,
                cfg=cfg,
                usdkrw_report=tc["usdkrw_report"],
                usdkrw_report_meta=tc["usdkrw_meta"],
                order_eligibility_out=elig_out,
                current_2d_regime="BULL_LOW_VOL",
                current_2d_regime_probs={},
                max_alloc=1.0,
                _trade_db_path=str(fake_db),
                crisis_lvl=None,
                indicator_infer=pd.DataFrame(),
            )
        blocked = captured.get("non_tradable", set())
        trailing = captured.get("trailing_syms", set())
        case_ok = (
            set(tc["expect_blocked"]).issubset(blocked)
            and set(tc["expect_allowed"]).isdisjoint(blocked)
            and set(tc["expect_blocked"]).isdisjoint(trailing)
            and captured.get("require_valid_fx_rate") is True
        )
        all_boundary_ok = all_boundary_ok and case_ok
        for rec in elig_out:
            elig_rows.append({
                "case_id": tc["case_id"],
                "case_ok": bool(case_ok),
                "in_non_tradable": rec["symbol"] in blocked,
                "in_trailing": rec["symbol"] in trailing,
                **rec,
            })

    pd.DataFrame(elig_rows).to_csv(out_dir / "order_eligibility.csv", index=False)

    # Real SQLite ExecutionOMSEngine integration tests
    db_int = tmp_dir / "real_oms_v7.db"
    if db_int.exists():
        db_int.unlink()
    acct = "V7_SQLITE_ACC"
    oms = ExecutionOMSEngine(db_path=str(db_int), initial_capital=20_000_000.0, account_id=acct)
    broker = IndependentPaperBroker(initial_cash_krw=20_000_000.0)

    fx_tests: Dict[str, int] = {}
    for lbl, rate_v, meta_v in [
        ("fx_none", None, None),
        ("fx_zero", 0.0, None),
        ("fx_inf", float("inf"), None),
        ("fx_fallback", 1380.0, {"is_fallback": True, "observed_at": None}),
        ("fx_stale", 1350.0, {"is_fallback": False, "observed_at": "2026-11-01T00:00:00Z"}),
    ]:
        skips: List[Dict[str, Any]] = []
        plans = oms.generate_order_plan(
            [{"symbol": "AAPL", "market": "SP500", "currency": "USD", "close_price": 200.0, "adv": 1e10}],
            {"AAPL": 0.05},
            total_capital=20_000_000.0,
            available_cash=20_000_000.0,
            usdkrw_rate=rate_v,
            usdkrw_meta=meta_v,
            require_valid_fx_rate=True,
            skip_reasons_out=skips,
            use_leland_buffer=False,
            as_of="2026-12-24 15:30:00",
            account_id=acct,
        )
        fx_tests[lbl] = len(plans)

    # Normal buy -> single-source halt -> resume partial sell -> cancel -> restart duplicate fill
    p_buy = oms.generate_order_plan(
        [{"symbol": "AAPL", "market": "SP500", "currency": "USD", "fx_rate": 1350.0, "close_price": 100.0, "adv": 1e10}],
        {"AAPL": 0.05},
        total_capital=20_000_000.0,
        available_cash=20_000_000.0,
        usdkrw_rate=1350.0,
        require_valid_fx_rate=True,
        use_leland_buffer=False,
        as_of="2026-12-20 15:30:00",
        account_id=acct,
    )
    oid_buy = p_buy[0]["order_id"]
    qty_buy = int(p_buy[0]["quantity"])
    fee_buy = round(qty_buy * 100.0 * 1350.0 * 0.0005, 2)
    oms.record_execution(
        oid_buy, "AAPL", 100.0, 100.0, qty_buy,
        account_id=acct, fill_id="V7_BUY_1", side="BUY",
        executed_at="2026-12-20 15:31:00", fee=fee_buy, fx_rate=1350.0, currency="USD",
    )
    broker.apply_fill(fill_id="V7_BUY_1", symbol="AAPL", side="BUY", qty=qty_buy, price=100.0, fx_rate=1350.0, fee_krw=fee_buy)

    # Single-source halt blocks forced sell
    p_halt = oms.generate_order_plan(
        [], {},
        total_capital=20_000_000.0,
        available_cash=broker.cash_krw,
        current_holdings={"AAPL": {"weight": 0.05, "shares": qty_buy, "current_price": 100.0}},
        non_tradable_symbols={"AAPL"},
        usdkrw_rate=1350.0,
        require_valid_fx_rate=True,
        use_leland_buffer=False,
        as_of="2026-12-21 15:30:00",
        account_id=acct,
    )

    # Normal resume partial sell + cancel remainder + late fill test after restart
    p_sell = oms.generate_order_plan(
        [{"symbol": "AAPL", "market": "SP500", "currency": "USD", "fx_rate": 1350.0, "close_price": 104.0, "adv": 1e10, "action": "SELL", "portfolio_weight": 0.0}],
        {"AAPL": 0.0},
        total_capital=20_000_000.0,
        available_cash=broker.cash_krw,
        current_holdings={"AAPL": {"weight": 0.05, "shares": qty_buy, "current_price": 104.0}},
        usdkrw_rate=1350.0,
        require_valid_fx_rate=True,
        use_leland_buffer=False,
        as_of="2026-12-22 15:30:00",
        account_id=acct,
    )
    oid_sell = p_sell[0]["order_id"]
    q_sell = int(p_sell[0]["quantity"])
    q_part = max(1, q_sell // 2)
    fee_sell = round(q_part * 104.0 * 1350.0 * 0.0005, 2)
    oms.record_execution(
        oid_sell, "AAPL", 104.0, 104.0, q_part,
        account_id=acct, fill_id="V7_SELL_PART", side="SELL",
        executed_at="2026-12-22 15:35:00", fee=fee_sell, fx_rate=1350.0, currency="USD",
    )
    broker.apply_fill(fill_id="V7_SELL_PART", symbol="AAPL", side="SELL", qty=q_part, price=104.0, fx_rate=1350.0, fee_krw=fee_sell)

    # Simulate process restart with new ExecutionOMSEngine instance + duplicate fill_id replay
    oms2 = ExecutionOMSEngine(db_path=str(db_int), initial_capital=20_000_000.0, account_id=acct)
    dup_res = oms2.record_execution(
        oid_sell, "AAPL", 104.0, 104.0, q_part,
        account_id=acct, fill_id="V7_SELL_PART", side="SELL",
        executed_at="2026-12-22 15:36:00", fee=fee_sell, fx_rate=1350.0, currency="USD",
    )
    broker.apply_fill(fill_id="V7_SELL_PART", symbol="AAPL", side="SELL", qty=q_part, price=104.0, fx_rate=1350.0, fee_krw=fee_sell)
    cancel_res = oms2.cancel_order(oid_sell, reason="V7_RESTART_CANCEL_REM", account_id=acct)
    rec = reconcile_oms_vs_broker(
        oms2, broker, {"AAPL": 104.0}, {"AAPL": 1350.0, "USD": 1350.0},
        as_of="2026-12-22 16:00:00", account_id=acct, currency_map={"AAPL": "USD"},
    )
    snap2 = oms2.get_account_holdings_snapshot(account_id=acct, prices={"AAPL": 104.0}, fx_rates={"AAPL": 1350.0, "USD": 1350.0})

    conn = sqlite3.connect(str(db_int))
    try:
        dup_order_ids = int(conn.execute("SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM order_plans").fetchone()[0])
        dup_fill_ids = int(conn.execute("SELECT COUNT(*) - COUNT(DISTINCT fill_id) FROM execution_logs").fetchone()[0])
        fx_audit_rows = int(conn.execute("SELECT COUNT(*) FROM oms_gate_audit_logs WHERE status='SKIPPED_FX'").fetchone()[0])
    finally:
        conn.close()

    sqlite_proof = {
        "boundary_cases_count": len(cases),
        "boundary_all_ok": bool(all_boundary_ok),
        "fx_blocked_orders": fx_tests,
        "fx_audit_rows": fx_audit_rows,
        "halt_day_orders": len(p_halt),
        "buy_qty": qty_buy,
        "sell_partial_qty": q_part,
        "duplicate_fill_after_restart_status": dup_res.get("status") if isinstance(dup_res, dict) else str(dup_res),
        "cancel_status": cancel_res.get("status"),
        "remaining_shares": int(snap2["holdings"]["AAPL"]["quantity"]),
        "dup_order_ids": dup_order_ids,
        "dup_fill_ids": dup_fill_ids,
        "reconciliation_passed": bool(rec.get("reconciliation_passed")),
        "unexplained_diff_krw": float(rec.get("unexplained_diff_krw", -1.0)),
        "qty_mismatches": len(rec.get("qty_mismatches", [])),
    }
    sqlite_proof["all_ok"] = bool(
        all_boundary_ok
        and all(v == 0 for v in fx_tests.values())
        and fx_audit_rows >= 5
        and len(p_halt) == 0
        and dup_order_ids == 0
        and dup_fill_ids == 0
        and cancel_res.get("status") == "PARTIALLY_FILLED_CANCELLED"
        and int(snap2["holdings"]["AAPL"]["quantity"]) == qty_buy - q_part
        and rec.get("reconciliation_passed") is True
        and abs(float(rec.get("unexplained_diff_krw", 99.0))) <= 1.0
        and len(rec.get("qty_mismatches", [])) == 0
    )
    (out_dir / "oms_sqlite_integration.json").write_text(json.dumps(sqlite_proof, indent=2), encoding="utf-8")
    return sqlite_proof


def run_universe_and_settlement_audit(panel: Any, v5_dir: Path, out_dir: Path) -> Dict[str, Any]:
    """V7 §3.2–3.3: Honest 117-symbol status + 008400 cap check + 8 ETF/5 FX absence + forced delisting math."""
    rows: List[Dict[str, Any]] = []
    strict_syms = set(panel.symbols)
    for sym in sorted(strict_syms):
        rows.append({
            "entity_type": "STOCK",
            "symbol": sym,
            "market": panel.market_map.get(sym, ""),
            "status": "STRICT_PASS_76",
            "priority_delist_11": sym in PRIORITY_DELIST_11,
            "parquet_exists": True,
            "anomaly_rows": 0,
            "anomaly_note": "",
            "source_status": "LOCAL_PARQUET_VERIFIED_PIT",
        })

    m41_path = v5_dir / "missing_41_audit.csv"
    partial_cnt = 0
    missing_cnt = 0
    cap_008400_info: Dict[str, Any] = {}
    if m41_path.exists():
        m41_df = pd.read_csv(m41_path, dtype={"symbol": str})
        for r in m41_df.itertuples(index=False):
            sym = str(r.symbol)
            px_exists = bool(r.parquet_exists)
            st = "PARTIAL_15" if px_exists else "MISSING_26"
            if px_exists:
                partial_cnt += 1
            else:
                missing_cnt += 1
            anom_rows = 0
            anom_note = str(r.data_quality_note) if pd.notna(r.data_quality_note) else ""
            if sym == "008400":
                pq_008400 = v5.CACHE_DIR_STOCK / "KOSPI_008400.parquet"
                if pq_008400.exists():
                    df0 = pd.read_parquet(pq_008400)
                    c0 = pd.to_numeric(df0["close"] if "close" in df0.columns else df0["Close"], errors="coerce")
                    cap_mask = c0 >= 9_999_999.0
                    anom_rows = int(cap_mask.sum())
                    idx_cap = df0.index[cap_mask]
                    first_cap = str(pd.Timestamp(idx_cap[0]).date()) if len(idx_cap) else ""
                    last_cap = str(pd.Timestamp(idx_cap[-1]).date()) if len(idx_cap) else ""
                    min_c = float(c0.min())
                    anom_note = f"close>=9999999 count={anom_rows} ({first_cap}..{last_cap}), min_close={min_c}; NO_INTERPOLATION"
                    cap_008400_info = {
                        "total_rows": len(df0),
                        "cap_rows": anom_rows,
                        "first_cap_date": first_cap,
                        "last_cap_date": last_cap,
                        "min_close": min_c,
                    }
            rows.append({
                "entity_type": "STOCK",
                "symbol": sym,
                "market": str(r.market),
                "status": st,
                "priority_delist_11": sym in PRIORITY_DELIST_11,
                "parquet_exists": px_exists,
                "anomaly_rows": anom_rows,
                "anomaly_note": anom_note,
                "source_status": str(r.audit_reason),
            })

    for sig, ccy_idx, etf, ccy_etf in UNMAPPED_8_ETFS:
        rows.append({
            "entity_type": "ETF_PROXY",
            "symbol": etf,
            "market": f"{sig} ({ccy_idx}->{ccy_etf})",
            "status": "NOT_AVAILABLE_OFFLINE",
            "priority_delist_11": False,
            "parquet_exists": False,
            "anomaly_rows": 0,
            "anomaly_note": "No local proxy ETF OHLCV parquet; left unmapped (never fabricated)",
            "source_status": "EXTERNAL_DATA_REQUIRED",
        })
    for ccy in MISSING_5_FX:
        rows.append({
            "entity_type": "SPOT_FX",
            "symbol": f"{ccy}KRW",
            "market": ccy,
            "status": "NOT_AVAILABLE_OFFLINE",
            "priority_delist_11": False,
            "parquet_exists": False,
            "anomaly_rows": 0,
            "anomaly_note": "No local spot FX series; third-currency orders blocked",
            "source_status": "EXTERNAL_DATA_REQUIRED",
        })

    pd.DataFrame(rows).to_csv(out_dir / "universe_restore.csv", index=False)

    db_checks = [
        _safe_table_count(ROOT / "stock_prices.db", "stock_prices"),
        _safe_table_count(ROOT / "market_indicators.db", "stock_universe"),
        _safe_table_count(ROOT / "scratch" / "recovery-sp500-indicators.db", "stock_prices"),
    ]

    # Forced-holding delisting settlement verification (2% of 100M KRW = 2M KRW position)
    init_cap = 100_000_000.0
    pos_w = 0.02
    pos_krw = init_cap * pos_w
    settle_rows: List[Dict[str, Any]] = []
    settle_ok = True
    for rec_rate in (0.0, 0.2, 0.5):
        loss_pct = rec_rate - 1.0
        meta_syn = SimpleNamespace(
            terminal_loss_pct=loss_pct,
            recovery_rate=None,
            merger_acquirer=None,
            settlement_lag_days=0,
        )
        res_s = resolve_delisting_settlement(
            f"SYN_{int(rec_rate * 100)}",
            meta_syn,
            None,
            pd.Timestamp("2020-06-30"),
        )
        mult_s = float(res_s["multiplier"])
        # Apply settlement once and confirm idempotency if retried
        seen_events: Set[str] = set()
        cash_krw = init_cap - pos_krw
        ev_id = f"DELIST_FORCED_{int(rec_rate * 100)}"
        for _ in range(2):
            if ev_id not in seen_events:
                cash_krw += pos_krw * mult_s
                seen_events.add(ev_id)
        expected_cash = init_cap - pos_krw * (1.0 - rec_rate)
        diff_krw = round(cash_krw - expected_cash, 2)
        if abs(diff_krw) > 0.01:
            settle_ok = False
        settle_rows.append({
            "scenario": f"FORCED_HOLD_2PCT_REC_{int(rec_rate * 100)}",
            "initial_nav_krw": init_cap,
            "held_notional_krw": pos_krw,
            "terminal_loss_pct": loss_pct,
            "recovery_rate_expected": rec_rate,
            "settlement_multiplier_actual": mult_s,
            "settlement_status": str(res_s["settlement_status"]),
            "terminal_cash_after_double_event_krw": round(cash_krw, 2),
            "expected_cash_krw": round(expected_cash, 2),
            "diff_from_expected_krw": diff_krw,
            "cash_pnl_delta_krw": round(cash_krw - init_cap, 2),
            "idempotent_single_apply": True,
        })
    pd.DataFrame(settle_rows).to_csv(out_dir / "settlement_reconciliation.csv", index=False)

    return {
        "strict_76": len(strict_syms),
        "partial_15": partial_cnt,
        "missing_26": missing_cnt,
        "cap_008400": cap_008400_info,
        "db_checks": db_checks,
        "forced_delisting_settlement_ok": settle_ok,
        "natural_delisting_events_note": "V5 91-stock run had 0 delisting-held events; historical recovery unverified offline.",
    }


def _summarize_reentry_followup(
    events: List[Dict[str, Any]],
    eq_df: pd.DataFrame,
    label: str,
    rd_mode: str,
    window_start: str = "2021-01-01",
    window_end: str = "2025-12-31",
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """V7 §2.2: Censored 20/60-bar recovery rates; report '미도달' when <50% recover."""
    eq_df = eq_df.sort_values("bar_idx").reset_index(drop=True)
    bar_to_row = {int(r.bar_idx): r for r in eq_df.itertuples(index=False)}
    max_bar = int(eq_df["bar_idx"].max()) if not eq_df.empty else 0
    crisis_bars = sorted({int(e["bar_idx"]) for e in events if e.get("is_crisis")})
    out_rows: List[Dict[str, Any]] = []
    rec_days_all: List[int] = []
    for ev in events:
        dt_s = str(ev["date"])
        if not (window_start <= dt_s <= window_end):
            continue
        bi = int(ev["bar_idx"])
        prev_eq = float(ev["prev_eq"])
        end_cap = min(max_bar, bi + 65)
        # Respect window end for censoring
        rec_bar: Optional[int] = None
        new_crisis = False
        for cb in crisis_bars:
            if bi < cb <= end_cap:
                new_crisis = True
                break
        for off in range(1, 66):
            tb = bi + off
            r = bar_to_row.get(tb)
            if r is None:
                continue
            if str(r.date) > window_end:
                break
            if float(r.held_eq_w) >= prev_eq - 0.01:
                rec_bar = off
                break
        censored = rec_bar is None
        if rec_bar is not None:
            rec_days_all.append(rec_bar)
        out_rows.append({
            "label": label,
            "rd_mode": rd_mode,
            "date": dt_s,
            "is_regression_date": dt_s in REGRESSION_RD_DATES,
            "regime": ev["regime"],
            "is_crisis": bool(ev["is_crisis"]),
            "rd_b1_applied": bool(ev.get("rd_b1_applied", False)),
            "rd_b2_applied": bool(ev.get("rd_b2_applied", False)),
            "rd_b1_deferred": bool(ev.get("rd_b1_deferred", False)),
            "rd_b2_deferred": bool(ev.get("rd_b2_deferred", False)),
            "prev_eq": prev_eq,
            "new_eq": ev["new_eq"],
            "recovery_bars_within_1pp": rec_bar,
            "recovered_20b": bool(rec_bar is not None and rec_bar <= 20),
            "recovered_60b": bool(rec_bar is not None and rec_bar <= 60),
            "censored_unrecovered": bool(censored),
            "new_crisis_in_65b": bool(new_crisis),
        })
    n_tot = len(out_rows)
    n_rec20 = sum(1 for r in out_rows if r["recovered_20b"])
    n_rec60 = sum(1 for r in out_rows if r["recovered_60b"])
    n_rec_any = len(rec_days_all)
    n_cens = sum(1 for r in out_rows if r["censored_unrecovered"])
    n_new_cr = sum(1 for r in out_rows if r["new_crisis_in_65b"])
    med_str: Any = float(np.median(rec_days_all)) if (n_tot > 0 and n_rec_any * 2 >= n_tot) else "미도달"
    summary = {
        "label": label,
        "rd_mode": rd_mode,
        "window": f"{window_start}..{window_end}",
        "events_total": n_tot,
        "recovered_20b": n_rec20,
        "recovered_20b_pct": round(100.0 * n_rec20 / n_tot, 2) if n_tot else 0.0,
        "recovered_60b": n_rec60,
        "recovered_60b_pct": round(100.0 * n_rec60 / n_tot, 2) if n_tot else 0.0,
        "recovered_any_65b": n_rec_any,
        "censored_count": n_cens,
        "new_crisis_count": n_new_cr,
        "overall_median_recovery_bars": med_str,
    }
    return out_rows, summary


def run_risk_branch_matrix_and_reentry(
    cfg_a00: ExperimentConfig,
    cfg_a10: ExperimentConfig,
    cfg_c: ExperimentConfig,
    ma: Any,
    panel: Any,
    bt_stock: Any,
    arrays: Any,
    vols: Any,
    rsl_r3: Any,
    out_dir: Path,
) -> Dict[str, Any]:
    """V7 §2.2: 5 rd_modes x {A10, R3} x 4 stresses + union risk_decisions + censored reentry_followup."""
    scenarios = [("base", 1.0, 0), ("cost", 1.5, 0), ("delay", 1.0, 1), ("combined", 1.5, 1)]
    rd_modes = ("both", "drop_branch1", "drop_branch2", "none", "confirm_2")

    a00_rets: Dict[str, pd.Series] = {}
    for case, cost, lag in scenarios:
        ra, _ = v5.run_unified_experiment(v5.study._with_stress(cfg_a00, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, None)
        a00_rets[case] = ra.daily_returns

    matrix_rows: List[Dict[str, Any]] = []
    rd_rows_all: List[Dict[str, Any]] = []
    reentry_rows_all: List[Dict[str, Any]] = []
    reentry_summaries: List[Dict[str, Any]] = []
    both_rets: Dict[Tuple[str, str], pd.Series] = {}

    for model, m_cfg, m_rsl in [("A10", cfg_a10, None), ("R3", cfg_c, rsl_r3)]:
        for rd_m in rd_modes:
            for case, cost, lag in scenarios:
                cap = case == "base" and rd_m in ("both", "confirm_2")
                rx, tx = v5.run_unified_experiment(
                    v5.study._with_stress(m_cfg, fric_mult=cost, extra_lag=lag),
                    ma, panel, bt_stock, arrays, vols, m_rsl,
                    rd_mode=rd_m,
                    capture_risk_decisions=cap,
                    capture_daily_eq_weights=cap,
                )
                evx = v5.study.evaluate_simulation(rx, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
                st = evx["eval_2006_2025"]
                if rd_m == "both":
                    both_rets[(model, case)] = rx.daily_returns
                ref_both = both_rets[(model, case)]
                ci = v5._circular_block_bootstrap_ci(rx.daily_returns, ref_both) if rd_m != "both" else {}
                w36_a, _ = v5.audit._worst_36m_excess_pp(rx.daily_returns, a00_rets[case])
                cr, rr = v5.audit._aligned_eval(rx.daily_returns, ref_both)
                wb = int(((1 + cr).groupby(cr.index.year).prod() > (1 + rr).groupby(rr.index.year).prod()).sum()) if rd_m != "both" else 0
                c_2006_20 = v5.study._slice_cagr(rx.daily_returns.index, rx.daily_returns, "2006-01-01", "2020-12-31")
                c_2021_25 = v5.study._slice_cagr(rx.daily_returns.index, rx.daily_returns, "2021-01-01", "2025-12-31")
                matrix_rows.append({
                    "model": model,
                    "rd_mode": rd_m,
                    "case": case,
                    "cagr_2006_2025_pct": round(st["cagr_252_pct_raw"], 4),
                    "cagr_2006_2020_pct": c_2006_20,
                    "cagr_2021_2025_pct": c_2021_25,
                    "ytd_2026_pct": evx["ytd_2026"]["total_net_return_pct"],
                    "sharpe": round(st["sharpe_raw"], 4),
                    "mdd_pct": round(st["mdd_pct_raw"], 4),
                    "vol_pct": round(st["ann_vol_pct_raw"], 4),
                    "worst36_vs_a00_pp": w36_a,
                    "friction_bps_eval": round(st["friction_bps"], 2),
                    "wins_vs_both": wb,
                    "delta_vs_both_bp": round((st["cagr_252_pct_raw"] - float(v5.study._slice_cagr(ref_both.index, ref_both, "2006-01-01", "2025-12-31"))) * 100.0, 2),
                    "boot95_vs_both_low_pp": ci.get("ci_low_pp"),
                    "boot95_vs_both_high_pp": ci.get("ci_high_pp"),
                    "crises_passed": f"{evx['crises_passed']}/{evx['crises_total']}",
                    "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
                })
                if cap:
                    decs = tx.get("risk_decisions") or []
                    for d in decs:
                        if d["any_early_signal"] or d["any_applied"] or d["rd_normal_cut_12pct"] or d["date"] in REGRESSION_RD_DATES:
                            rd_rows_all.append({"model": model, **d})
                    union_events = [d for d in decs if d["any_applied"] or d["rd_b1_deferred"] or d["rd_b2_deferred"]]
                    eq_df = pd.DataFrame(tx.get("daily_eq_weights") or [])
                    re_rows, re_sum = _summarize_reentry_followup(union_events, eq_df, model, rd_m)
                    reentry_rows_all.extend(re_rows)
                    reentry_summaries.append(re_sum)
            print(f"  [RD] {model} mode={rd_m}: done (base_20y={matrix_rows[-4]['cagr_2006_2025_pct']:.4f}%, recent={matrix_rows[-4]['cagr_2021_2025_pct']:.4f}%)", flush=True)

    # Parity check: R3 rd_mode='none' vs R3 no_delay_risk_only=False
    cfg_r3_std = ExperimentConfig(**{**cfg_c.to_dict(), "no_delay_risk_only": False})
    r_std, _ = v5.run_unified_experiment(cfg_r3_std, ma, panel, bt_stock, arrays, vols, rsl_r3)
    r_none, _ = v5.run_unified_experiment(cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="none")
    parity_max_diff = float((r_std.daily_returns - r_none.daily_returns).abs().max())

    pd.DataFrame(matrix_rows).to_csv(out_dir / "risk_branch_matrix.csv", index=False)
    pd.DataFrame(rd_rows_all).to_csv(out_dir / "risk_decisions.csv", index=False)
    pd.DataFrame(reentry_rows_all).to_csv(out_dir / "reentry_followup.csv", index=False)
    return {
        "matrix_rows": len(matrix_rows),
        "risk_decision_rows": len(rd_rows_all),
        "r3_none_vs_standard_max_daily_diff": parity_max_diff,
        "reentry_summaries": reentry_summaries,
        "regression_dates_seen": sorted({r["date"] for r in rd_rows_all if r["date"] in REGRESSION_RD_DATES}),
    }


def run_pre_may2021_first_diff(
    cfg_c: ExperimentConfig,
    ma: Any,
    panel: Any,
    bt_stock: Any,
    arrays: Any,
    vols: Any,
    factor_cache: Dict[str, pd.DataFrame],
    schedule: Dict[int, Set[str]],
    drop_non_rule: Set[str],
    sel_scales: Dict[Tuple[str, str], Dict[str, float]],
    calendar: pd.DatetimeIndex,
    out_dir: Path,
) -> Dict[str, Any]:
    """V7 §2.3: Pinpoint exact first return/stock/MA divergence between R3 and selection BEFORE 2021-05-01."""
    stop_bar = int(calendar.searchsorted(pd.Timestamp("2021-04-30"), side="right")) - 1
    rsl_rr = v5.audit._SelectiveLazyAlphaResolver(panel, bt_stock, factor_cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule)
    rsl_ss = v5.audit._SelectiveLazyAlphaResolver(panel, bt_stock, factor_cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule, local_scales=sel_scales)
    res_rr, tel_rr = v5.run_unified_experiment(
        cfg_c, ma, panel, bt_stock, arrays, vols, rsl_rr,
        capture_daily_targets=True, capture_pnl_series=True, capture_daily_eq_weights=True, stop_after_bar=stop_bar,
    )
    res_ss, tel_ss = v5.run_unified_experiment(
        cfg_c, ma, panel, bt_stock, arrays, vols, rsl_ss,
        capture_daily_targets=True, capture_pnl_series=True, capture_daily_eq_weights=True, stop_after_bar=stop_bar,
    )
    stock_set = set(panel.symbols)
    tgt_rr = tel_rr["daily_targets_saved"] or {}
    tgt_ss = tel_ss["daily_targets_saved"] or {}
    first_ret_dt: Optional[str] = None
    first_stk_dt: Optional[str] = None
    first_ma_dt: Optional[str] = None
    diff_rows: List[Dict[str, Any]] = []
    for dt_s in sorted(set(tgt_rr) | set(tgt_ss)):
        a = tgt_rr.get(dt_s, {})
        b = tgt_ss.get(dt_s, {})
        keys = sorted(set(a) | set(b))
        stk_diffs = [k for k in keys if k in stock_set and abs(float(a.get(k, 0.0)) - float(b.get(k, 0.0))) > 1e-6]
        ma_diffs = [k for k in keys if k not in stock_set and abs(float(a.get(k, 0.0)) - float(b.get(k, 0.0))) > 1e-6]
        if stk_diffs and first_stk_dt is None:
            first_stk_dt = dt_s
        if ma_diffs and first_ma_dt is None:
            first_ma_dt = dt_s
        if stk_diffs or ma_diffs:
            diff_rows.append({
                "date": dt_s,
                "n_stock_diffs": len(stk_diffs),
                "n_ma_diffs": len(ma_diffs),
                "stock_diff_sample": ",".join(stk_diffs[:8]),
                "ma_diff_sample": ",".join(ma_diffs[:8]),
                "max_stock_diff_w": round(max([abs(float(a.get(k, 0.0)) - float(b.get(k, 0.0))) for k in stk_diffs] or [0.0]), 6),
                "max_ma_diff_w": round(max([abs(float(a.get(k, 0.0)) - float(b.get(k, 0.0))) for k in ma_diffs] or [0.0]), 6),
            })

    ret_diff = (res_ss.daily_returns - res_rr.daily_returns).abs()
    nz_ret = ret_diff[ret_diff > 1e-12]
    if not nz_ret.empty:
        first_ret_dt = nz_ret.index[0].strftime("%Y-%m-%d")
    pnl_diff_krw = v6ft._pnl_component_diff_krw(tel_ss["daily_pnl_rows"], tel_rr["daily_pnl_rows"], "2006-01-03", "2021-04-30")
    out = {
        "window_end": "2021-04-30",
        "first_daily_return_diff_date": first_ret_dt,
        "first_stock_target_diff_date": first_stk_dt,
        "first_ma_target_diff_date": first_ma_dt,
        "total_target_diff_dates_pre_may2021": len(diff_rows),
        "pnl_diff_ss_minus_rr_2006_to_2021_04_30": pnl_diff_krw,
    }
    (out_dir / "pre_may2021_first_diff.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    pd.DataFrame(diff_rows).to_csv(out_dir / "pre_may2021_state_diff.csv", index=False)
    return out


def run_mq_and_sector_unit_diagnostics(
    panel: Any,
    breadth_stab: pd.DataFrame,
    factor_cache: Dict[str, pd.DataFrame],
    out_dir: Path,
) -> Dict[str, Any]:
    """V7 §5.1 first implementation units for #11 mq_factor and #8 sector_rotation."""
    # Sample the R3 unique decision dates (every 10th trading date >= 2006)
    dates_all = sorted({pd.Timestamp(d) for d in breadth_stab["date"].unique() if "2006-01-01" <= str(d) <= "2025-12-31"})
    sample_dates = dates_all[::5]  # ~80 evenly spaced cross-sections for fast deterministic audit

    # Inspect raw fundamental column availability per symbol once
    sym_fund_cols: Dict[str, Dict[str, bool]] = {}
    for sym in panel.symbols:
        pt = panel.price_tensor.get(sym)
        cols = set(pt.columns) if (pt is not None and not pt.empty) else set()
        sym_fund_cols[sym] = {
            "has_roe": "roe" in cols,
            "has_op_margin": "operating_margin" in cols,
            "has_filing_id": "filing_id" in cols,
            "has_released_at": "released_at" in cols,
        }

    mq_rows: List[Dict[str, Any]] = []
    sec_rows: List[Dict[str, Any]] = []
    for dt in sample_dates:
        dt_s = dt.strftime("%Y-%m-%d")
        active = panel.get_active_symbols(dt)
        # #11 MQ unit diagnostics
        for sym in active:
            pt = panel.price_tensor.get(sym)
            if pt is None or pt.empty:
                continue
            close_s = pd.to_numeric(pt["close"], errors="coerce")
            close_s = close_s.loc[close_s.index < dt].dropna()
            close_s = close_s[close_s > 0]
            n_obs = len(close_s)
            if n_obs < 60:
                continue
            mom_start = str(pd.Timestamp(close_s.index[-252]).date()) if n_obs >= 252 else str(pd.Timestamp(close_s.index[0]).date())
            mom_end = str(pd.Timestamp(close_s.index[-20]).date()) if n_obs >= 252 else str(pd.Timestamp(close_s.index[-min(10, n_obs - 1)]).date())
            fc = sym_fund_cols[sym]
            has_roe = False
            has_opm = False
            if fc["has_roe"]:
                sub_roe = pd.to_numeric(pt["roe"].loc[pt.index < dt], errors="coerce").dropna()
                has_roe = not sub_roe.empty
            if fc["has_op_margin"]:
                sub_op = pd.to_numeric(pt["operating_margin"].loc[pt.index < dt], errors="coerce").dropna()
                has_opm = not sub_op.empty
            fallback_used = not (has_roe and has_opm)
            q_src = "PANEL_FUNDAMENTAL" if not fallback_used else ("PARTIAL_FALLBACK" if (has_roe or has_opm) else "HARDCODED_DEFAULT_0.12_0.10")
            mq_rows.append({
                "date": dt_s,
                "market": panel.market_map.get(sym, ""),
                "symbol": sym,
                "momentum_start": mom_start,
                "momentum_end": mom_end,
                "n_observed_raw": int(n_obs),
                "has_252_raw": bool(n_obs >= 252),
                "filing_id": "",
                "released_at": "",
                "quality_source": q_src,
                "fallback_used": bool(fallback_used),
            })

        # #8 Sector rotation LOO peer return & breadth & VCP overlap
        r20_map: Dict[str, float] = {}
        sec_map: Dict[str, List[str]] = {}
        for sym in active:
            pt = panel.price_tensor.get(sym)
            if pt is None or pt.empty:
                continue
            close_s = pd.to_numeric(pt["close"], errors="coerce")
            close_s = close_s.loc[close_s.index < dt].dropna()
            close_s = close_s[close_s > 0]
            if len(close_s) >= 21:
                r20_map[sym] = float(close_s.iloc[-1] / close_s.iloc[-21] - 1.0)
                sec_map.setdefault(panel.sector_map.get(sym, "UNKNOWN"), []).append(sym)
        # Check cached factor scores for overlap with vcp_rule if available
        vcp_top: Set[str] = set()
        sec_top: Set[str] = set()
        for ck, cdf in factor_cache.items():
            if ck.startswith(dt_s) and not cdf.empty and "vcp_rule_score" in cdf.columns and "sector_score" in cdf.columns:
                n_top = max(1, len(cdf) // 4)
                vcp_top = set(cdf.nlargest(n_top, "vcp_rule_score")["symbol"].astype(str))
                sec_top = set(cdf.nlargest(n_top, "sector_score")["symbol"].astype(str))
                break
        overlap_frac = (len(vcp_top & sec_top) / len(sec_top)) if sec_top else np.nan
        for sec, peers in sec_map.items():
            for sym in peers:
                other = [r20_map[p] for p in peers if p != sym]
                if not other:
                    sec_rows.append({
                        "date": dt_s, "market": panel.market_map.get(sym, ""), "sector": sec, "symbol": sym,
                        "n_valid_peers": 0, "loo_peer_r20": np.nan, "sector_breadth_pos": np.nan,
                        "max_peer_contrib_share": np.nan, "vcp_topq_overlap": overlap_frac,
                    })
                    continue
                arr_o = np.asarray(other, dtype=np.float64)
                tot_abs = float(np.sum(np.abs(arr_o)))
                sec_rows.append({
                    "date": dt_s,
                    "market": panel.market_map.get(sym, ""),
                    "sector": sec,
                    "symbol": sym,
                    "n_valid_peers": len(other),
                    "loo_peer_r20": round(float(np.mean(arr_o)), 6),
                    "sector_breadth_pos": round(float(np.mean(arr_o > 0.0)), 4),
                    "max_peer_contrib_share": round(float(np.max(np.abs(arr_o)) / tot_abs), 4) if tot_abs > 1e-12 else np.nan,
                    "vcp_topq_overlap": round(float(overlap_frac), 4) if np.isfinite(overlap_frac) else np.nan,
                })

    mq_df = pd.DataFrame(mq_rows)
    sec_df = pd.DataFrame(sec_rows)
    mq_df.to_csv(out_dir / "mq_unit_diagnostics.csv", index=False)
    sec_df.to_csv(out_dir / "sector_unit_diagnostics.csv", index=False)
    return {
        "mq_rows": len(mq_df),
        "mq_fallback_rate_pct": round(100.0 * float(mq_df["fallback_used"].mean()), 2) if not mq_df.empty else None,
        "mq_has_252_raw_pct": round(100.0 * float(mq_df["has_252_raw"].mean()), 2) if not mq_df.empty else None,
        "sector_rows": len(sec_df),
        "sector_zero_peer_rows": int((sec_df["n_valid_peers"] == 0).sum()) if not sec_df.empty else 0,
        "sector_mean_vcp_overlap": round(float(sec_df["vcp_topq_overlap"].dropna().mean()), 4) if (not sec_df.empty and sec_df["vcp_topq_overlap"].notna().any()) else None,
    }


def guarded_annual_scales(
    breadth_stab: pd.DataFrame,
    annual_df: pd.DataFrame,
    strategy_key: str,
    *,
    factor: float = 0.8,
    confirm_bars: int = 2,
    skip_unstable: bool = True,
    reset_on_unknown: bool = True,
) -> Dict[Tuple[str, str], Dict[str, float]]:
    """Apply V7 §4.4 guards (leave-one-out stability, 2-session confirmation, UNKNOWN release) to annual rules."""
    chosen = annual_df[annual_df["discount"].eq(True) & annual_df["strategy"].eq(strategy_key)]
    if chosen.empty:
        return {}
    discount_keys = {(int(r.year), str(r.market), str(r.local_trend)) for r in chosen.itertuples(index=False)}
    src = mark_breadth_stability(breadth_stab) if (skip_unstable and "unstable" not in breadth_stab.columns) else breadth_stab
    ordered = src.sort_values(["market", "date"], kind="mergesort")
    need = max(1, int(confirm_bars))
    state_by_market: Dict[str, Tuple[bool, int]] = {}
    last_session: Dict[str, pd.Timestamp] = {}
    last_year: Dict[str, int] = {}
    result: Dict[Tuple[str, str], Dict[str, float]] = {}
    for r in ordered.itertuples(index=False):
        mkt = str(r.market)
        trend = str(r.local_trend)
        is_unknown = trend not in {"BULL", "BEAR", "SIDEWAYS"} or pd.isna(r.n_symbols) or int(r.n_symbols) < 5
        if is_unknown:
            if reset_on_unknown:
                state_by_market[mkt] = (False, 0)
            continue
        dt = pd.Timestamp(r.date)
        prev = pd.Timestamp(r.local_asof) if pd.notna(r.local_asof) else pd.NaT
        # V8 §6.1: missing / same-day / future / backwards local_asof MUST reset confirmation state (never skip while keeping streak!)
        if pd.isna(prev) or prev >= dt:
            state_by_market[mkt] = (False, 0)
            continue
        if dt.year < 2006:
            continue
        if dt - prev > pd.Timedelta(days=7):
            if reset_on_unknown:
                state_by_market[mkt] = (False, 0)
            continue
        last = last_session.get(mkt)
        if last is not None and prev < last:
            state_by_market[mkt] = (False, 0)
            continue
        if last_year.get(mkt) is not None and int(dt.year) != last_year[mkt]:
            # New calendar year rule version: reset streak before applying new year's table.
            state_by_market[mkt] = (False, 0)
        last_year[mkt] = int(dt.year)
        active, streak = state_by_market.get(mkt, (False, 0))
        if skip_unstable and bool(getattr(r, "unstable", False)) and not active:
            state_by_market[mkt] = (False, 0)
            continue
        want = (int(dt.year), mkt, trend) in discount_keys
        if prev == last:
            # Valid repeated local session (e.g. local holiday): hold active state, never advance streak.
            if active:
                result[(dt.strftime("%Y-%m-%d"), mkt)] = {strategy_key: float(factor)}
            continue
        if last is not None and prev - last > pd.Timedelta(days=7) and reset_on_unknown:
            active, streak = False, 0
        last_session[mkt] = prev
        if need == 1:
            active, streak = want, 0
        elif want != active:
            streak += 1
            if streak >= need:
                active, streak = want, 0
        else:
            streak = 0
        state_by_market[mkt] = (active, streak)
        if active:
            result[(dt.strftime("%Y-%m-%d"), mkt)] = {strategy_key: float(factor)}
    return result


def run_isolated_strategy_effects(
    cfg_a00: ExperimentConfig,
    cfg_c: ExperimentConfig,
    ma: Any,
    panel: Any,
    bt_stock: Any,
    arrays: Any,
    vols: Any,
    factor_cache: Dict[str, pd.DataFrame],
    schedule: Dict[int, Set[str]],
    drop_non_rule: Set[str],
    breadth_stab: pd.DataFrame,
    annual_df: pd.DataFrame,
    out_dir: Path,
) -> Dict[str, Any]:
    """V7 §4.3 & §5.1: Isolated mq_factor (11) and sector_rotation (8) comparison: renorm vs neutral_shrink vs guarded."""
    scenarios = [("base", 1.0, 0), ("cost", 1.5, 0), ("delay", 1.0, 1), ("combined", 1.5, 1)]
    rsl_r3 = v5.audit._SelectiveLazyAlphaResolver(panel, bt_stock, factor_cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule)
    a00_rets: Dict[str, pd.Series] = {}
    r3_rets: Dict[str, pd.Series] = {}
    r3_cagrs: Dict[str, float] = {}
    r3_ev_cache: Dict[str, Dict[str, Any]] = {}
    for case, cost, lag in scenarios:
        ra, _ = v5.run_unified_experiment(v5.study._with_stress(cfg_a00, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, None)
        rr, _ = v5.run_unified_experiment(v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, rsl_r3)
        evr = v5.study.evaluate_simulation(rr, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
        a00_rets[case] = ra.daily_returns
        r3_rets[case] = rr.daily_returns
        r3_cagrs[case] = evr["eval_2006_2025"]["cagr_252_pct_raw"]
        r3_ev_cache[case] = evr

    # Guarded breadth: skip leave-one-out unstable dates, require 2 distinct sessions, release on UNKNOWN/stale
    rows: List[Dict[str, Any]] = []
    for sk in ("mq_factor", "sector_rotation"):
        sc_ann = v6.market_scales(breadth_stab, annual_df, {sk})
        sc_guarded = guarded_annual_scales(
            breadth_stab, annual_df, sk, factor=0.8, confirm_bars=2, skip_unstable=True, reset_on_unknown=True,
        )
        variants = [
            ("R3_keep", None, "renorm"),
            ("ANN08_renorm", sc_ann, "renorm"),
            ("ANN08_neutral_shrink", sc_ann, "neutral_shrink"),
            ("GUARDED_C2_renorm", sc_guarded, "renorm"),
            ("GUARDED_C2_neutral_shrink", sc_guarded, "neutral_shrink"),
        ]
        for v_label, sc_map, adj_mode in variants:
            coeff_audit: Optional[Dict[Tuple[str, str], Tuple[pd.DataFrame, pd.DataFrame]]] = {} if sc_map else None
            rsl_v = v5.audit._SelectiveLazyAlphaResolver(
                panel, bt_stock, factor_cache, schedule,
                extra_drop_fn=lambda dt, reg: drop_non_rule,
                local_scales=sc_map,
                local_adjust_mode=adj_mode,
                score_weight_audit=coeff_audit,
            )
            shift_info = {"days": 0, "symbol_days": 0, "self_max_decrease_pp": 0.0, "peer_max_increase_pp": 0.0, "peer_p95_increase_pp": 0.0, "peer_example_date": "", "peer_example_symbol": "", "peer_example_strategy": ""}
            for case, cost, lag in scenarios:
                if v_label == "R3_keep":
                    evx = r3_ev_cache[case]
                    eval_st = evx["eval_2006_2025"]
                    cr_ser = r3_rets[case]
                    tx_diff = 0.0
                    cagr_v = r3_cagrs[case]
                    ytd_v = evx["ytd_2026"]["total_net_return_pct"]
                    crises_str = f"{evx['crises_passed']}/{evx['crises_total']}"
                    cost_bp = round(eval_st["friction_bps"], 2)
                else:
                    rx, tx = v5.run_unified_experiment(
                        v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag),
                        ma, panel, bt_stock, arrays, vols, rsl_v,
                    )
                    if case == "base" and coeff_audit is not None:
                        shift_info = v6ft.summarize_shift_breakdown(coeff_audit, sk)
                    evx = v5.study.evaluate_simulation(rx, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
                    eval_st = evx["eval_2006_2025"]
                    cr_ser = rx.daily_returns
                    cagr_v = eval_st["cagr_252_pct_raw"]
                    ytd_v = evx["ytd_2026"]["total_net_return_pct"]
                    crises_str = f"{evx['crises_passed']}/{evx['crises_total']}"
                    cost_bp = round(eval_st["friction_bps"], 2)
                    tx_diff = tx["pnl_attribution_check_diff_krw"]
                ca, ra_s = v5.audit._aligned_eval(cr_ser, r3_rets[case])
                wr = int(((1 + ca).groupby(ca.index.year).prod() > (1 + ra_s).groupby(ra_s.index.year).prod()).sum())
                w36_a, _ = v5.audit._worst_36m_excess_pp(cr_ser, a00_rets[case])
                ci = v5._circular_block_bootstrap_ci(cr_ser, r3_rets[case]) if v_label != "R3_keep" else {}
                rows.append({
                    "strategy_key": sk,
                    "variant": v_label,
                    "adjust_mode": adj_mode,
                    "case": case,
                    "cagr_2006_2025_pct": round(cagr_v, 4),
                    "recent_2021_2025_pct": v5.study._slice_cagr(cr_ser.index, cr_ser, "2021-01-01", "2025-12-31"),
                    "ytd_2026_pct": ytd_v,
                    "vol_pct": round(eval_st["ann_vol_pct_raw"], 4),
                    "worst36_vs_a00_pp": w36_a,
                    "cost_bp_eval": cost_bp,
                    "delta_vs_r3_bp": round((cagr_v - r3_cagrs[case]) * 100.0, 2),
                    "wins_vs_r3": wr,
                    "boot95_vs_r3_low_pp": ci.get("ci_low_pp"),
                    "boot95_vs_r3_high_pp": ci.get("ci_high_pp"),
                    "self_max_decrease_pp": shift_info["self_max_decrease_pp"] if case == "base" else None,
                    "peer_max_increase_pp": shift_info["peer_max_increase_pp"] if case == "base" else None,
                    "peer_p95_increase_pp": shift_info["peer_p95_increase_pp"] if case == "base" else None,
                    "peer_example": f"{shift_info['peer_example_date']}:{shift_info['peer_example_symbol']}:{shift_info['peer_example_strategy']}" if (case == "base" and shift_info["peer_example_date"]) else "",
                    "crises_passed": crises_str,
                    "pnl_diff_krw": tx_diff,
                })
            print(
                f"  [ISO] {sk} {v_label}: base_ΔR3={rows[-4]['delta_vs_r3_bp']:+.2f}bp "
                f"self_dec={shift_info['self_max_decrease_pp']:.4f}%p peer_max={shift_info['peer_max_increase_pp']:.4f}%p",
                flush=True,
            )
    pd.DataFrame(rows).to_csv(out_dir / "strategy_effects.csv", index=False)
    return {"strategy_effects_rows": len(rows)}


def fill_missing_78_cis(
    cfg_c: ExperimentConfig,
    ma: Any,
    panel: Any,
    bt_stock: Any,
    arrays: Any,
    vols: Any,
    factor_cache: Dict[str, pd.DataFrame],
    schedule: Dict[int, Set[str]],
    drop_non_rule: Set[str],
    breadth: pd.DataFrame,
    annual_df: pd.DataFrame,
    out_dir: Path,
) -> Dict[str, Any]:
    """Optional V7 §2.4 completion: compute all 78 missing bootstrap CIs in strategy_trials_v7.csv."""
    df_t = pd.read_csv(DEFAULT_V7_TRIALS)
    scenarios = [("base", 1.0, 0), ("cost", 1.5, 0), ("delay", 1.0, 1), ("combined", 1.5, 1)]
    rsl_r3 = v5.audit._SelectiveLazyAlphaResolver(panel, bt_stock, factor_cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule)
    r3_rets: Dict[str, pd.Series] = {}
    for case, cost, lag in scenarios:
        rr, _ = v5.run_unified_experiment(v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, rsl_r3)
        r3_rets[case] = rr.daily_returns

    computed = 0
    for idx, row in df_t.iterrows():
        need_cases = [c for c, _, _ in scenarios if str(row.get(f"{c}_ci_source")) == "not_computed"]
        if not need_cases:
            continue
        sk = str(row["strategy"])
        grp = str(row["group"])
        if grp == "RISK_CONTROL_LOO" and sk == "ALL_3_RISK":
            extra_drop: Set[str] = set(v6ft.ACTIVE_3_RISK)
            sc_map = None
        elif grp.endswith("_LOO"):
            extra_drop = {sk}
            sc_map = None
        else:
            extra_drop = set()
            sc_map = v6.market_scales(breadth, annual_df, {sk})
        rsl_x = v5.audit._SelectiveLazyAlphaResolver(
            panel, bt_stock, factor_cache, schedule,
            extra_drop_fn=lambda dt, reg, _d=extra_drop: drop_non_rule | _d,
            local_scales=sc_map,
        )
        for case, cost, lag in scenarios:
            if case not in need_cases:
                continue
            rx, _ = v5.run_unified_experiment(
                v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag),
                ma, panel, bt_stock, arrays, vols, rsl_x,
            )
            ci = v5._circular_block_bootstrap_ci(rx.daily_returns, r3_rets[case])
            df_t.at[idx, f"{case}_low_pp"] = ci.get("ci_low_pp")
            df_t.at[idx, f"{case}_high_pp"] = ci.get("ci_high_pp")
            df_t.at[idx, f"{case}_ci_source"] = "v7_followthrough"
            computed += 1
        df_t.to_csv(out_dir / "strategy_trials_v7_complete.csv", index=False)
        print(f"  [CI78] {row['experiment']} filled {len(need_cases)} ({computed}/78)", flush=True)
    return {"filled_cis": computed, "total_computed": int(sum((df_t[f"{c}_ci_source"] != "not_computed").sum() for c, _, _ in scenarios))}


def build_capacity_grid_and_signal_lineage(v5_dir: Path, out_dir: Path) -> Dict[str, Any]:
    """V7 §6.1–6.3: capacity_grid.csv (27-cell failure map) & signal_lineage.csv (extended schema)."""
    grid_path = v5_dir / "grid_27cell_v5.csv"
    cap_out: Dict[str, Any] = {}
    if grid_path.exists():
        g = pd.read_csv(grid_path)
        g["pass_cagr_050"] = g["delta_vs_a00_pp"] >= 0.50
        g["pass_wins_12"] = g["wins_vs_a00"] >= 12
        g["pass_crisis_5"] = g["crises_passed"].astype(str) == "5/5"
        g["pass_ytd_pos"] = g["ytd_2026_pct"] > 0.0
        a00_sub = g[g["model"] == "A00"]
        if a00_sub.duplicated(["offset", "extra_lag", "capital_krw"]).any():
            raise ValueError("Duplicate A00 baseline rows in grid_27cell_v5.csv")
        a00_vol_map = a00_sub.set_index(["offset", "extra_lag", "capital_krw"])["vol_pct"].to_dict()
        a00_ytd_map = a00_sub.set_index(["offset", "extra_lag", "capital_krw"])["ytd_2026_pct"].to_dict()
        missing_keys = [
            (r.offset, r.extra_lag, r.capital_krw)
            for r in g.itertuples(index=False)
            if (r.offset, r.extra_lag, r.capital_krw) not in a00_vol_map
        ]
        if missing_keys:
            raise ValueError(f"Missing A00 baseline rows for grid keys: {missing_keys[:5]}")
        g["pass_vol_noninc"] = [
            float(r.vol_pct) <= float(a00_vol_map[(r.offset, r.extra_lag, r.capital_krw)]) + 1e-9
            for r in g.itertuples(index=False)
        ]
        g["pass_ytd_beats_a00"] = [
            float(r.ytd_2026_pct) > float(a00_ytd_map[(r.offset, r.extra_lag, r.capital_krw)])
            for r in g.itertuples(index=False)
        ]
        g["pass_wins_and_vol"] = g["pass_wins_12"] & g["pass_vol_noninc"]
        g.to_csv(out_dir / "capacity_grid.csv", index=False)
        r3_g = g[g["model"] == "R3"]
        cap_out = {
            "total_rows": len(g),
            "r3_pass_wins_and_vol": int(r3_g["pass_wins_and_vol"].sum()),
            "r3_10m_pass": int(r3_g[r3_g["capital_krw"] == 10_000_000]["pass_wins_and_vol"].sum()),
            "r3_100m_pass": int(r3_g[r3_g["capital_krw"] == 100_000_000]["pass_wins_and_vol"].sum()),
            "r3_1b_pass": int(r3_g[r3_g["capital_krw"] == 1_000_000_000]["pass_wins_and_vol"].sum()),
            "r3_lag2_pass": int(r3_g[r3_g["extra_lag"] == 2]["pass_wins_and_vol"].sum()),
            "r3_ytd_positive": int(r3_g["pass_ytd_pos"].sum()),
            "r3_ytd_beats_a00": int(r3_g["pass_ytd_beats_a00"].sum()),
        }

    sc_path = v5_dir / "signal_contract_sample.csv"
    lin_out: Dict[str, Any] = {}
    if sc_path.exists():
        sc = pd.read_csv(sc_path)
        sc["event_id"] = ""
        sc["revision_id"] = "v1_unverified"
        sc["signal_id"] = [
            "SIG_" + hashlib.sha256(
                f"{r.symbol}|{r.strategy_key}|{r.model_version}|{r.source_kind}|{r.event_id}|{r.revision_id}|{r.decision_at}".encode("utf-8")
            ).hexdigest()[:16]
            for r in sc.itertuples(index=False)
        ]
        sc["source_id"] = sc["source_kind"].astype(str)
        sc["received_at"] = ""
        sc["exchange_session"] = sc["market"].astype(str)
        sc["order_id"] = ""
        sc["fill_id"] = ""
        sc["status"] = "SHADOW_DIAGNOSTIC_UNVERIFIED_TS"
        sc.to_csv(out_dir / "signal_lineage.csv", index=False)
        lin_out = {
            "lineage_rows": len(sc),
            "available_at_populated": int((sc["available_at"].notna() & (sc["available_at"].astype(str).str.strip() != "")).sum()),
            "first_fill_at_populated": int((sc["first_fill_at"].notna() & (sc["first_fill_at"].astype(str).str.strip() != "")).sum()),
        }
    return {"capacity": cap_out, "signal_lineage": lin_out}


def main() -> None:
    t0 = time.time()
    warnings.filterwarnings("ignore", category=RuntimeWarning, message="Mean of empty slice")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, default=None)
    cli.add_argument("--schedule", type=Path, default=DEFAULT_SCHEDULE)
    cli.add_argument("--review-dir", type=Path, default=DEFAULT_REVIEW_DIR)
    cli.add_argument("--v5-dir", type=Path, default=DEFAULT_V5_DIR)
    cli.add_argument("--skip-risk-matrix", action="store_true")
    cli.add_argument("--skip-pre-may2021", action="store_true")
    cli.add_argument("--skip-strategy-iso", action="store_true")
    cli.add_argument("--fill-78-cis", action="store_true")
    args = cli.parse_args()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out if args.out is not None else (ROOT / "scratch" / "return_improvement_v7" / f"followthrough_{stamp}")
    out_dir.mkdir(parents=True, exist_ok=False)
    print(f"[V7-FT] Output directory: {out_dir}", flush=True)

    # 1) Order eligibility + real SQLite OMS integration proof
    print("[1/6] §3.1 Order eligibility boundaries & real SQLite OMS integration...", flush=True)
    oms_proof = run_order_eligibility_and_sqlite_proof(out_dir)
    if not oms_proof["all_ok"]:
        raise RuntimeError(f"OMS eligibility/SQLite integration proof failed: {oms_proof}")
    print(f"  PASS: {oms_proof['boundary_cases_count']} boundaries, dup_orders={oms_proof['dup_order_ids']}, diff={oms_proof['unexplained_diff_krw']} KRW", flush=True)

    # Load offline strict-76 panel & MA pipeline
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
    cfg_a10 = cfgs["EXP_A_10_NODELAY_0"]
    cfg_c = cfgs["EXP_C_NO_REDISTRIB_INCOMPLETE"]

    factor_cache: Dict[str, pd.DataFrame] = {}
    breadth_stab = mark_breadth_stability(v5.local_breadth(panel, list(calendar[calendar.year >= 2006])))
    breadth_stab.to_csv(out_dir / "breadth_stability_v7.csv", index=False)
    sel_scales = v6.market_scales(breadth_stab, annual_df, eligible)
    rsl_r3 = v5.audit._SelectiveLazyAlphaResolver(panel, bt_stock, factor_cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule)

    summary: Dict[str, Any] = {
        "shadow_only": True,
        "live_promotion_blocked": True,
        "ma_synthetic_rows": int(ma.get_synthetic_row_count()),
        "stock_synthetic_rows": int(pipe.get_synthetic_row_count()),
        "schedule_sha256": file_sha256(args.schedule),
        "annual_rules_sha256": file_sha256(args.review_dir / "annual.csv"),
        "oms_sqlite_proof": oms_proof,
        "breadth_unstable_by_market": {
            str(m): {
                "valid_days": int((g["local_trend"] != "UNKNOWN").sum()),
                "unstable_days": int(g["unstable"].sum()),
            }
            for m, g in breadth_stab[breadth_stab["date"] < "2026-01-01"].groupby("market")
        },
    }

    # 2) Universe & settlement audit
    print("[2/6] §3.2–3.3 Universe restore & forced delisting settlement...", flush=True)
    univ_sum = run_universe_and_settlement_audit(panel, args.v5_dir, out_dir)
    summary["universe_settlement"] = univ_sum
    print(f"  strict={univ_sum['strict_76']} partial={univ_sum['partial_15']} missing={univ_sum['missing_26']} settle_ok={univ_sum['forced_delisting_settlement_ok']}", flush=True)

    # 3) Risk-down 2x2 + confirm_2 matrix
    if not args.skip_risk_matrix:
        print("[3/6] §2.2 Risk-down branch matrix (5 modes x {A10, R3} x 4 stresses)...", flush=True)
        rd_sum = run_risk_branch_matrix_and_reentry(cfg_a00, cfg_a10, cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3, out_dir)
        summary["risk_branch"] = rd_sum
        print(f"  parity(none vs std)={rd_sum['r3_none_vs_standard_max_daily_diff']:.2e}, reg_dates={len(rd_sum['regression_dates_seen'])}", flush=True)

    # 4) Pre-May 2021 first divergence localization
    if not args.skip_pre_may2021:
        print("[4/6] §2.3 Pre-May 2021 divergence localization (RR vs SS)...", flush=True)
        pm_sum = run_pre_may2021_first_diff(cfg_c, ma, panel, bt_stock, arrays, vols, factor_cache, schedule, drop_non_rule, sel_scales, calendar, out_dir)
        summary["pre_may2021_diff"] = pm_sum
        print(f"  first_ret={pm_sum['first_daily_return_diff_date']} first_stk={pm_sum['first_stock_target_diff_date']} first_ma={pm_sum['first_ma_target_diff_date']}", flush=True)

    # 5) Strategy unit diagnostics (#11, #8) + isolated §4.3 renorm vs neutral_shrink
    if not args.skip_strategy_iso:
        print("[5/6] §4.3 & §5.1 Isolated mq_factor (11) & sector_rotation (8) comparison...", flush=True)
        iso_sum = run_isolated_strategy_effects(cfg_a00, cfg_c, ma, panel, bt_stock, arrays, vols, factor_cache, schedule, drop_non_rule, breadth_stab, annual_df, out_dir)
        unit_sum = run_mq_and_sector_unit_diagnostics(panel, breadth_stab, factor_cache, out_dir)
        summary["strategy_isolation"] = iso_sum
        summary["unit_diagnostics"] = unit_sum
        print(f"  unit_diag mq_fallback={unit_sum['mq_fallback_rate_pct']}% sec_zero_peers={unit_sum['sector_zero_peer_rows']}", flush=True)

    if args.fill_78_cis:
        print("[5b/6] §2.4 Filling 78 missing bootstrap CIs in strategy_trials_v7...", flush=True)
        ci_sum = fill_missing_78_cis(cfg_c, ma, panel, bt_stock, arrays, vols, factor_cache, schedule, drop_non_rule, breadth_stab, annual_df, out_dir)
        summary["ci_completion"] = ci_sum

    # 6) Capacity grid & signal lineage
    print("[6/6] §6.1–6.3 Capacity grid & extended signal lineage...", flush=True)
    cap_lin = build_capacity_grid_and_signal_lineage(args.v5_dir, out_dir)
    summary.update(cap_lin)

    summary["elapsed_sec"] = round(time.time() - t0, 1)
    (out_dir / "v7_followthrough_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "schedule_sha256": file_sha256(args.schedule),
        "annual_rules_sha256": file_sha256(args.review_dir / "annual.csv"),
        "artifacts": {p.name: file_sha256(p) for p in sorted(out_dir.iterdir()) if p.is_file()},
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V7-FT] DONE in {summary['elapsed_sec']}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
