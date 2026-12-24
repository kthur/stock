"""V8 Follow-through Pipeline (docs/PORTFOLIO_RETURN_IMPROVEMENT_V8.md, SHADOW_ONLY).

Generates non-destructive offline artifacts under `scratch/return_improvement_v8/followthrough_<stamp>/`:
  1. order_gate_replay.csv & account_reconciliation.csv      (V8 §3.1-3.2, 11 real SQLite OMS cases + dual-account)
  2. source_inventory.csv                                     (V8 §3.3-3.4, dynamic disk scan for 8 ETFs + 5 FX + 117 stocks)
  3. paired_risk_paths.csv & risk_event_path.csv              (V8 §4.1-4.2 & §5.3: confirm_b1_same, matched exposure)
  4. market_state_trace.csv                                   (V8 §6.1: guarded_annual_scales edge-case traces)
  5. capacity_replay.csv & strategy_lineage.csv               (V8 §8.1 & §8.3: strict A00 guard & deterministic signal_id)
  6. Optional --fill-78-cis -> strategy_trials_complete.csv   (V8 §8.2)
  7. manifest.json & v8_followthrough_summary.json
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
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement import v5_followthrough as v5  # noqa: E402
from scripts.research_return_improvement import v7_followthrough as v7  # noqa: E402
from scripts.research_return_improvement.week6_replay import (  # noqa: E402
    IndependentPaperBroker,
    reconcile_oms_vs_broker,
)
from src.execution.oms_engine import ExecutionOMSEngine  # noqa: E402
from src.pipeline.portfolio_oms_stage import run_portfolio_and_oms_stage  # noqa: E402

DEFAULT_SCHEDULE = v7.DEFAULT_SCHEDULE
DEFAULT_REVIEW_DIR = v7.DEFAULT_REVIEW_DIR
DEFAULT_V5_DIR = v7.DEFAULT_V5_DIR


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_v8_11case_oms_replay(out_dir: Path) -> Dict[str, Any]:
    """V8 §3.1: Execute all 11 real SQLite ExecutionOMSEngine + run_portfolio_and_oms_stage boundary cases."""
    tmp_dir = out_dir / "oms_v8_sqlite"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    as_of_str = "2026-12-24T15:30:00+09:00"
    fresh_meta = {
        "currency_pair": "USDKRW",
        "rate": 1350.0,
        "quote_unit": 1.0,
        "observed_at": "2026-12-23T00:00:00Z",
        "received_at": "2026-12-23T01:00:00Z",
        "source": "USDKRW=X",
        "is_fallback": False,
    }
    cases = [
        ("fresh", "DEFAULT_ACCOUNT", [], 1350.0, dict(fresh_meta), {}, 1, False),
        ("stale", "DEFAULT_ACCOUNT", [], 1350.0, {**fresh_meta, "observed_at": "2026-11-01T00:00:00Z", "received_at": "2026-11-01T01:00:00Z"}, {}, 0, False),
        ("future", "DEFAULT_ACCOUNT", [], 1350.0, {**fresh_meta, "observed_at": "2099-01-01T00:00:00Z", "received_at": "2099-01-01T01:00:00Z"}, {}, 0, False),
        ("no_timestamp", "DEFAULT_ACCOUNT", [], 1350.0, {**fresh_meta, "observed_at": None, "received_at": None}, {}, 0, False),
        ("pair_mismatch", "DEFAULT_ACCOUNT", [], 1350.0, {**fresh_meta, "currency_pair": "EURKRW"}, {}, 0, False),
        ("late_received", "DEFAULT_ACCOUNT", [], 1350.0, {**fresh_meta, "received_at": "2099-01-01T01:00:00Z"}, {}, 0, False),
        ("fallback", "DEFAULT_ACCOUNT", [], 1380.0, {**fresh_meta, "rate": 1380.0, "source": "REPORT_FALLBACK_DEFAULT", "is_fallback": True}, {}, 0, False),
        ("fallback_held_usd", "DEFAULT_ACCOUNT", [("DEFAULT_ACCOUNT", "AAPL", 1, 190.0, "USD", "SP500")], 1380.0, {**fresh_meta, "rate": 1380.0, "source": "REPORT_FALLBACK_DEFAULT", "is_fallback": True}, {}, 0, False),
        ("jpy_missing", "DEFAULT_ACCOUNT", [("DEFAULT_ACCOUNT", "7203.T", 1, 2500.0, "JPY", "JAPAN_TSE")], 1350.0, dict(fresh_meta), {}, 0, False),
        ("account_not_default", "TEST_B", [("TEST_B", "AAPL", 1, 190.0, "USD", "SP500"), ("DEFAULT_ACCOUNT", "AAPL", 9, 190.0, "USD", "SP500")], 1350.0, dict(fresh_meta), {}, 1, True),
        ("stale_per_pick", "DEFAULT_ACCOUNT", [], 1350.0, dict(fresh_meta), {"fx_rate": 1350.0, "fx_observed_at": "2026-10-01T00:00:00Z", "fx_received_at": "2026-10-01T01:00:00Z", "fx_currency_pair": "USDKRW", "fx_source": "PICK_FEED", "fx_is_fallback": False}, 0, False),
    ]

    rows: List[Dict[str, Any]] = []
    all_ok = True
    for cid, acct, opens, fx_rep, fx_meta, pick_extra, exp_plans, check_acct_isolation in cases:
        db_p = tmp_dir / f"{cid}.db"
        if db_p.exists():
            db_p.unlink()
        oms = ExecutionOMSEngine(db_path=str(db_p), initial_capital=100_000_000.0, account_id=acct)
        for o_acct, o_sym, o_qty, o_px, o_ccy, o_mkt in opens:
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
        cfg = SimpleNamespace(portfolio_capital_krw=100_000_000.0, max_gross_leverage=1.45, account_id=acct, as_of=as_of_str)
        ens_df = pd.DataFrame([
            {"symbol": "AAPL", "market": "SP500", "currency": "USD", "close_price": 200.0, "portfolio_weight": 0.04, "ensemble_expected_return": 0.05, **pick_extra},
        ])
        infer_dict = {
            "AAPL": pd.DataFrame({"Close": [199.0, 200.0]}),
            "7203.T": pd.DataFrame({"Close": [2480.0, 2500.0]}),
        }
        fake_alloc = MagicMock()
        fake_alloc.allocate.return_value = pd.DataFrame([{"symbol": "AAPL", "weight": 0.04}])
        elig_out: List[Dict[str, Any]] = []
        with (
            patch("src.risk.unified_portfolio_allocator.UnifiedPortfolioAllocator", return_value=fake_alloc),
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
            )
        conn = oms._get_conn()
        try:
            plan_rows = conn.execute("SELECT symbol, quantity, account_id FROM order_plans").fetchall()
            skip_fx_cnt = int(conn.execute("SELECT COUNT(*) FROM oms_gate_audit_logs WHERE status='SKIPPED_FX'").fetchone()[0])
            dup_oid = int(conn.execute("SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM order_plans").fetchone()[0])
        finally:
            conn.close()
        plan_cnt = len(plan_rows)
        acct_ok = True
        if check_acct_isolation and plan_cnt == 1:
            # Target ~4,000,000 / (200 * 1350) = 14 shares. TEST_B holds 1 -> BUY 13! (DEFAULT_ACCOUNT holds 9 -> would be 5!)
            acct_ok = (str(plan_rows[0][2]) == "TEST_B" and int(plan_rows[0][1]) == 13)
        ok_case = (plan_cnt == exp_plans) and acct_ok and (dup_oid == 0)
        all_ok = all_ok and ok_case
        rows.append({
            "case_id": cid,
            "account_id": acct,
            "expected_plans": exp_plans,
            "actual_plans": plan_cnt,
            "plan_detail": ";".join(f"{r[0]}:q={r[1]}:{r[2]}" for r in plan_rows),
            "skipped_fx_audit_rows": skip_fx_cnt,
            "dup_order_ids": dup_oid,
            "eligibility_summary": ";".join(f"{e['symbol']}={e['reason']}" for e in elig_out),
            "account_isolation_ok": bool(acct_ok),
            "case_ok": bool(ok_case),
        })
    pd.DataFrame(rows).to_csv(out_dir / "order_gate_replay.csv", index=False)

    # Account reconciliation + restart idempotency proof (dual-account DB)
    db_rec = tmp_dir / "dual_acct_rec.db"
    if db_rec.exists():
        db_rec.unlink()
    oms_b = ExecutionOMSEngine(db_path=str(db_rec), initial_capital=20_000_000.0, account_id="TEST_B")
    broker_b = IndependentPaperBroker(initial_cash_krw=20_000_000.0)
    pb = oms_b.generate_order_plan(
        [{"symbol": "AAPL", "market": "SP500", "currency": "USD", "fx_meta": fresh_meta, "close_price": 100.0, "adv": 1e10}],
        {"AAPL": 0.05},
        total_capital=20_000_000.0, available_cash=20_000_000.0,
        usdkrw_rate=1350.0, usdkrw_meta=fresh_meta, require_valid_fx_rate=True,
        use_leland_buffer=False, as_of=as_of_str, account_id="TEST_B",
    )
    qb = int(pb[0]["quantity"])
    fb = round(qb * 100.0 * 1350.0 * 0.0005, 2)
    oms_b.record_execution(pb[0]["order_id"], "AAPL", 100.0, 100.0, qb, account_id="TEST_B", fill_id="V8_B_1", side="BUY", executed_at="2026-12-24T15:31:00+09:00", fee=fb, fx_rate=1350.0, currency="USD")
    broker_b.apply_fill(fill_id="V8_B_1", symbol="AAPL", side="BUY", qty=qb, price=100.0, fx_rate=1350.0, fee_krw=fb)
    # Restart & replay duplicate fill_id
    oms_b2 = ExecutionOMSEngine(db_path=str(db_rec), initial_capital=20_000_000.0, account_id="TEST_B")
    oms_b2.record_execution(pb[0]["order_id"], "AAPL", 100.0, 100.0, qb, account_id="TEST_B", fill_id="V8_B_1", side="BUY", executed_at="2026-12-24T15:32:00+09:00", fee=fb, fx_rate=1350.0, currency="USD")
    broker_b.apply_fill(fill_id="V8_B_1", symbol="AAPL", side="BUY", qty=qb, price=100.0, fx_rate=1350.0, fee_krw=fb)
    rec = reconcile_oms_vs_broker(
        oms_b2, broker_b, {"AAPL": 100.0}, {"AAPL": 1350.0, "USD": 1350.0},
        as_of="2026-12-24T15:40:00+09:00", account_id="TEST_B", currency_map={"AAPL": "USD"},
    )
    snap_def = oms_b2.get_account_holdings_snapshot(account_id="DEFAULT_ACCOUNT", as_of="2026-12-24T15:40:00+09:00")
    snap_b = oms_b2.get_account_holdings_snapshot(account_id="TEST_B", prices={"AAPL": 100.0}, fx_rates={"AAPL": 1350.0, "USD": 1350.0}, as_of="2026-12-24T15:40:00+09:00")
    rec_rows = [{
        "account_id": "TEST_B",
        "test_b_qty": int(snap_b["holdings"]["AAPL"]["quantity"]),
        "default_acct_holdings_count": len(snap_def["holdings"]),
        "reconciliation_passed": bool(rec.get("reconciliation_passed")),
        "unexplained_diff_krw": float(rec.get("unexplained_diff_krw", -1.0)),
        "qty_mismatches": len(rec.get("qty_mismatches", [])),
        "nav_reliable": bool(snap_b.get("nav_reliable", False)),
    }]
    pd.DataFrame(rec_rows).to_csv(out_dir / "account_reconciliation.csv", index=False)
    rec_ok = bool(
        rec.get("reconciliation_passed") is True
        and abs(float(rec.get("unexplained_diff_krw", 99.0))) <= 1.0
        and len(rec.get("qty_mismatches", [])) == 0
        and len(snap_def["holdings"]) == 0
        and int(snap_b["holdings"]["AAPL"]["quantity"]) == qb
    )
    return {"cases_11_ok": bool(all_ok), "reconciliation_ok": rec_ok, "cases_count": len(rows)}


def run_dynamic_source_inventory(panel: Any, v5_dir: Path, out_dir: Path) -> Dict[str, Any]:
    """V8 §3.3: Dynamically scan local cache paths for 8 ETFs & 5 FX pairs (never hardcoded status!)."""
    search_dirs = [ROOT / "data" / "cache", ROOT / "data"]
    all_files: List[Path] = []
    for sd in search_dirs:
        if sd.exists():
            all_files.extend([p for p in sd.rglob("*") if p.is_file() and p.suffix.lower() in {".parquet", ".csv"}])

    rows: List[Dict[str, Any]] = []
    for sig, ccy_idx, etf, ccy_etf in v7.UNMAPPED_8_ETFS:
        key_clean = etf.replace(".KS", "").lower()
        hits = [p for p in all_files if key_clean in p.stem.lower() and (etf.lower() == p.stem.lower() or f"_{key_clean}" in p.stem.lower() or p.stem.lower().startswith(f"{key_clean}_"))]
        rows.append({
            "entity_type": "ETF_PROXY",
            "symbol": etf,
            "signal_ref": f"{sig}({ccy_idx}->{ccy_etf})",
            "search_paths": ";".join(str(sd.relative_to(ROOT)) for sd in search_dirs),
            "files_found": len(hits),
            "sample_path": str(hits[0].relative_to(ROOT)) if hits else "",
            "date_min": "",
            "date_max": "",
            "rows": 0,
            "dup_dates": 0,
            "sha256": file_sha256(hits[0]) if hits else "",
            "status": "FOUND_NEEDS_AUDIT" if hits else "NOT_FOUND_ON_DISK",
        })
    for ccy in v7.MISSING_5_FX:
        hits = [p for p in all_files if f"{ccy.lower()}krw" in p.stem.lower() or f"{ccy.lower()}=x" in p.stem.lower()]
        rows.append({
            "entity_type": "SPOT_FX",
            "symbol": f"{ccy}KRW",
            "signal_ref": ccy,
            "search_paths": ";".join(str(sd.relative_to(ROOT)) for sd in search_dirs),
            "files_found": len(hits),
            "sample_path": str(hits[0].relative_to(ROOT)) if hits else "",
            "date_min": "",
            "date_max": "",
            "rows": 0,
            "dup_dates": 0,
            "sha256": file_sha256(hits[0]) if hits else "",
            "status": "FOUND_NEEDS_AUDIT" if hits else "NOT_FOUND_ON_DISK",
        })
    # Include 008400 anomaly quarantine entry
    pq_008400 = v5.CACHE_DIR_STOCK / "KOSPI_008400.parquet"
    if pq_008400.exists():
        df0 = pd.read_parquet(pq_008400)
        c0 = pd.to_numeric(df0["close"] if "close" in df0.columns else df0["Close"], errors="coerce")
        rows.append({
            "entity_type": "STOCK_ANOMALY",
            "symbol": "008400",
            "signal_ref": "KOSPI",
            "search_paths": str(v5.CACHE_DIR_STOCK.relative_to(ROOT)),
            "files_found": 1,
            "sample_path": str(pq_008400.relative_to(ROOT)),
            "date_min": str(pd.Timestamp(df0.index.min()).date()),
            "date_max": str(pd.Timestamp(df0.index.max()).date()),
            "rows": len(df0),
            "dup_dates": int(df0.index.duplicated().sum()),
            "sha256": file_sha256(pq_008400),
            "status": f"QUARANTINED_CAP_GE_9999999_ROWS={int((c0 >= 9_999_999.0).sum())}",
        })
    pd.DataFrame(rows).to_csv(out_dir / "source_inventory.csv", index=False)
    return {
        "strict_76": len(panel.symbols),
        "external_13_found": sum(1 for r in rows if r["entity_type"] in ("ETF_PROXY", "SPOT_FX") and r["files_found"] > 0),
        "external_13_missing": sum(1 for r in rows if r["entity_type"] in ("ETF_PROXY", "SPOT_FX") and r["files_found"] == 0),
    }


def run_market_state_trace_checks(out_dir: Path) -> Dict[str, Any]:
    """V8 §6.1: 3-day boundary probe of guarded_annual_scales for corrupt timestamps, holiday repeat, year roll."""
    rules = pd.DataFrame([{"strategy": "mq_factor", "year": 2022, "market": "KOSPI", "local_trend": "SIDEWAYS", "discount": True},
                          {"strategy": "mq_factor", "year": 2023, "market": "KOSPI", "local_trend": "SIDEWAYS", "discount": True}])
    scenarios = {
        "normal_2_sessions": [
            ("2022-01-03", "2021-12-30", "SIDEWAYS", 10, False),
            ("2022-01-04", "2022-01-03", "SIDEWAYS", 10, False),
        ],
        "middle_unknown": [
            ("2022-01-03", "2021-12-30", "SIDEWAYS", 10, False),
            ("2022-01-04", "2022-01-03", "UNKNOWN", 3, False),
            ("2022-01-05", "2022-01-04", "SIDEWAYS", 10, False),
        ],
        "middle_missing_asof": [
            ("2022-01-03", "2021-12-30", "SIDEWAYS", 10, False),
            ("2022-01-04", None, "SIDEWAYS", 10, False),
            ("2022-01-05", "2022-01-04", "SIDEWAYS", 10, False),
        ],
        "middle_same_as_date": [
            ("2022-01-03", "2021-12-30", "SIDEWAYS", 10, False),
            ("2022-01-04", "2022-01-04", "SIDEWAYS", 10, False),
            ("2022-01-05", "2022-01-04", "SIDEWAYS", 10, False),
        ],
        "middle_backwards_asof": [
            ("2022-01-03", "2021-12-30", "SIDEWAYS", 10, False),
            ("2022-01-04", "2021-12-20", "SIDEWAYS", 10, False),
            ("2022-01-05", "2022-01-04", "SIDEWAYS", 10, False),
        ],
        "middle_future_asof": [
            ("2022-01-03", "2021-12-30", "SIDEWAYS", 10, False),
            ("2022-01-04", "2022-01-10", "SIDEWAYS", 10, False),
            ("2022-01-05", "2022-01-04", "SIDEWAYS", 10, False),
        ],
        "holiday_repeat_holds_not_advances": [
            ("2022-01-03", "2021-12-30", "SIDEWAYS", 10, False),
            ("2022-01-04", "2021-12-30", "SIDEWAYS", 10, False),
        ],
        "year_roll_resets_streak": [
            ("2022-12-30", "2022-12-29", "SIDEWAYS", 10, False),
            ("2023-01-02", "2022-12-30", "SIDEWAYS", 10, False),
        ],
    }
    expected_last_discounted = {
        "normal_2_sessions": True,
        "middle_unknown": False,
        "middle_missing_asof": False,
        "middle_same_as_date": False,
        "middle_backwards_asof": False,
        "middle_future_asof": False,
        "holiday_repeat_holds_not_advances": False,
        "year_roll_resets_streak": False,
    }
    rows: List[Dict[str, Any]] = []
    all_ok = True
    for name, items in scenarios.items():
        br = pd.DataFrame([
            {"date": d, "market": "KOSPI", "local_asof": la, "local_trend": tr, "n_symbols": n, "unstable": u}
            for d, la, tr, n, u in items
        ])
        out = v7.guarded_annual_scales(br, rules, "mq_factor", factor=0.8, confirm_bars=2, skip_unstable=True, reset_on_unknown=True)
        last_dt = items[-1][0]
        got = (last_dt, "KOSPI") in out
        ok = (got == expected_last_discounted[name])
        all_ok = all_ok and ok
        rows.append({"scenario": name, "last_date": last_dt, "expected_discounted": expected_last_discounted[name], "actual_discounted": got, "ok": ok})
    out_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out_dir / "market_state_trace.csv", index=False)
    return {"all_ok": bool(all_ok), "scenarios": len(rows)}


def run_v8_risk_paths_and_reentry(
    cfg_a00: Any,
    cfg_c: Any,
    ma: Any,
    panel: Any,
    bt_stock: Any,
    arrays: Any,
    vols: Any,
    rsl_r3: Any,
    out_dir: Path,
) -> Dict[str, Any]:
    """V8 §4.1-4.2 & §5.3: Evaluate confirm_b1_same (primary hypothesis) vs both/confirm_2/confirm_same with matched exposure."""
    scenarios = [("base", 1.0, 0), ("cost", 1.5, 0), ("delay", 1.0, 1), ("combined", 1.5, 1)]
    modes = ("both", "confirm_b1_same", "confirm_b1", "confirm_2", "confirm_same")
    a00_rets: Dict[str, pd.Series] = {}
    for case, cost, lag in scenarios:
        ra, _ = v5.run_unified_experiment(v5.study._with_stress(cfg_a00, fric_mult=cost, extra_lag=lag), ma, panel, bt_stock, arrays, vols, None)
        a00_rets[case] = ra.daily_returns

    both_rets: Dict[str, pd.Series] = {}
    path_rows: List[Dict[str, Any]] = []
    ev_rows: List[Dict[str, Any]] = []
    for m_name in modes:
        for case, cost, lag in scenarios:
            cap = (case == "base") and (m_name in ("both", "confirm_b1_same", "confirm_2"))
            rx, tx = v5.run_unified_experiment(
                v5.study._with_stress(cfg_c, fric_mult=cost, extra_lag=lag),
                ma, panel, bt_stock, arrays, vols, rsl_r3,
                rd_mode=m_name,
                capture_risk_decisions=cap,
                capture_daily_eq_weights=cap,
            )
            if m_name == "both":
                both_rets[case] = rx.daily_returns
            ref = both_rets[case]
            evx = v5.study.evaluate_simulation(rx, crisis_policy=v5.DEFAULT_4Q_CRISIS_POLICY)
            st = evx["eval_2006_2025"]
            w36_a, _ = v5.audit._worst_36m_excess_pp(rx.daily_returns, a00_rets[case])
            cr, rr = v5.audit._aligned_eval(rx.daily_returns, ref)
            wb = int(((1 + cr).groupby(cr.index.year).prod() > (1 + rr).groupby(rr.index.year).prod()).sum()) if m_name != "both" else 0
            ci = v5._circular_block_bootstrap_ci(rx.daily_returns, ref) if m_name != "both" else {}
            path_rows.append({
                "rd_mode": m_name,
                "case": case,
                "cagr_2006_2025_pct": round(st["cagr_252_pct_raw"], 4),
                "cagr_2006_2020_pct": v5.study._slice_cagr(rx.daily_returns.index, rx.daily_returns, "2006-01-01", "2020-12-31"),
                "cagr_2021_2025_pct": v5.study._slice_cagr(rx.daily_returns.index, rx.daily_returns, "2021-01-01", "2025-12-31"),
                "ytd_2026_pct": evx["ytd_2026"]["total_net_return_pct"],
                "sharpe": round(st["sharpe_raw"], 4),
                "vol_pct": round(st["ann_vol_pct_raw"], 4),
                "mdd_pct": round(st["mdd_pct_raw"], 4),
                "worst36_vs_a00_pp": w36_a,
                "friction_bps_eval": round(st["friction_bps"], 2),
                "delta_vs_both_bp": round((st["cagr_252_pct_raw"] - float(v5.study._slice_cagr(ref.index, ref, "2006-01-01", "2025-12-31"))) * 100.0, 2),
                "wins_vs_both": wb,
                "boot95_low_pp": ci.get("ci_low_pp"),
                "boot95_high_pp": ci.get("ci_high_pp"),
                "crises_passed": f"{evx['crises_passed']}/{evx['crises_total']}",
                "pnl_diff_krw": tx["pnl_attribution_check_diff_krw"],
            })
            if cap:
                eq_df = pd.DataFrame(tx["daily_eq_weights"] or []).sort_values("bar_idx")
                by_bar = {int(r.bar_idx): r for r in eq_df.itertuples(index=False)}
                max_bar = int(eq_df["bar_idx"].max()) if not eq_df.empty else 0
                crisis_bars = sorted({int(r.bar_idx) for r in eq_df.itertuples(index=False) if bool(r.is_irregular_crisis_bar)} | {int(d["bar_idx"]) for d in (tx["risk_decisions"] or []) if d["is_crisis"]})
                for d in (tx["risk_decisions"] or []):
                    if not ("2021-01-01" <= str(d["date"]) <= "2025-12-31"):
                        continue
                    if not (d["any_applied"] or d["rd_b1_deferred"] or d["rd_b2_deferred"]):
                        continue
                    bi = int(d["bar_idx"])
                    ref_eq = float(d.get("prev_eq_exact", d["prev_eq"]))
                    rec_v_20, rec_v_60, rec_v_bar = False, False, None
                    filled_next_cut = False
                    r_next = by_bar.get(bi + 1)
                    if r_next is not None and bool(r_next.filled_today) and float(r_next.virtual_eq_w) < ref_eq - 0.01:
                        filled_next_cut = True
                    for off in range(1, min(65, max_bar - bi) + 1):
                        rr_b = by_bar.get(bi + off)
                        if rr_b is not None and float(rr_b.virtual_eq_w) >= ref_eq - 0.01:
                            rec_v_bar = off
                            rec_v_20 = off <= 20
                            rec_v_60 = off <= 60
                            break
                    new_cr = any(bi < cb <= bi + 65 for cb in crisis_bars)
                    ev_rows.append({
                        "rd_mode": m_name,
                        "date": d["date"],
                        "is_crisis": bool(d["is_crisis"]),
                        "rd_b1_applied": bool(d["rd_b1_applied"]),
                        "rd_b1_deferred": bool(d["rd_b1_deferred"]),
                        "rd_b1_confirmed": bool(d["rd_b1_confirmed"]),
                        "rd_b1_same_trigger": bool(d.get("rd_b1_same_trigger", False)),
                        "rd_b1_reasons": str(d.get("rd_b1_reasons", "")),
                        "rd_b1_gap_bars": d.get("rd_b1_gap_bars"),
                        "rd_b2_applied": bool(d["rd_b2_applied"]),
                        "prev_eq_virtual": round(ref_eq, 6),
                        "filled_next_cut_gt1pp": bool(filled_next_cut),
                        "virtual_rec_bar": rec_v_bar,
                        "virtual_rec_20b": bool(rec_v_20),
                        "virtual_rec_60b": bool(rec_v_60),
                        "new_crisis_in_65b": bool(new_cr),
                    })
        print(f"  [V8-RD] {m_name}: base={path_rows[-4]['cagr_2006_2025_pct']:.4f}% Δ={path_rows[-4]['delta_vs_both_bp']:+.2f}bp recent={path_rows[-4]['cagr_2021_2025_pct']:.4f}% delay_Δ={path_rows[-2]['delta_vs_both_bp']:+.2f}bp", flush=True)
    pd.DataFrame(path_rows).to_csv(out_dir / "paired_risk_paths.csv", index=False)
    pd.DataFrame(ev_rows).to_csv(out_dir / "risk_event_path.csv", index=False)
    return {"paired_rows": len(path_rows), "event_rows": len(ev_rows)}


def main() -> None:
    t0 = time.time()
    warnings.filterwarnings("ignore", category=RuntimeWarning, message="Mean of empty slice")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, default=None)
    cli.add_argument("--schedule", type=Path, default=DEFAULT_SCHEDULE)
    cli.add_argument("--review-dir", type=Path, default=DEFAULT_REVIEW_DIR)
    cli.add_argument("--v5-dir", type=Path, default=DEFAULT_V5_DIR)
    cli.add_argument("--skip-risk-paths", action="store_true")
    cli.add_argument("--fill-78-cis", action="store_true")
    args = cli.parse_args()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out if args.out is not None else (ROOT / "scratch" / "return_improvement_v8" / f"followthrough_{stamp}")
    out_dir.mkdir(parents=True, exist_ok=False)
    print(f"[V8-FT] Output directory: {out_dir}", flush=True)

    print("[1/5] §3.1 11-case real SQLite OMS + dual-account reconciliation...", flush=True)
    oms_sum = run_v8_11case_oms_replay(out_dir)
    if not (oms_sum["cases_11_ok"] and oms_sum["reconciliation_ok"]):
        raise RuntimeError(f"V8 11-case OMS replay failed: {oms_sum}")
    print(f"  PASS: 11/11 cases OK, reconciliation_ok={oms_sum['reconciliation_ok']}", flush=True)

    print("[2/5] §6.1 Market state trace boundary checks...", flush=True)
    ms_sum = run_market_state_trace_checks(out_dir)
    if not ms_sum["all_ok"]:
        raise RuntimeError(f"Market state trace check failed: {ms_sum}")
    print(f"  PASS: {ms_sum['scenarios']}/{ms_sum['scenarios']} market state traces OK", flush=True)

    schedule = v5._load_purged_schedule(args.schedule)
    catalog = v5.build_strategy_provenance_table()
    drop_non_rule = {r["strategy_key"] for r in catalog if r["stock_bt_implementation_type"] != "RULE_BASED_FACTOR"}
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
    cfg_c = cfgs["EXP_C_NO_REDISTRIB_INCOMPLETE"]
    factor_cache: Dict[str, pd.DataFrame] = {}
    rsl_r3 = v5.audit._SelectiveLazyAlphaResolver(panel, bt_stock, factor_cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule)

    print("[3/5] §3.3 Dynamic disk source inventory...", flush=True)
    inv_sum = run_dynamic_source_inventory(panel, args.v5_dir, out_dir)
    print(f"  strict={inv_sum['strict_76']} ext13_found={inv_sum['external_13_found']} ext13_missing={inv_sum['external_13_missing']}", flush=True)

    summary: Dict[str, Any] = {
        "shadow_only": True,
        "live_promotion_blocked": True,
        "ma_synthetic_rows": int(ma.get_synthetic_row_count()),
        "stock_synthetic_rows": int(pipe.get_synthetic_row_count()),
        "schedule_sha256": file_sha256(args.schedule),
        "annual_rules_sha256": file_sha256(args.review_dir / "annual.csv"),
        "oms_11case": oms_sum,
        "market_state_trace": ms_sum,
        "source_inventory": inv_sum,
    }

    if not args.skip_risk_paths:
        print("[4/5] §4.1-4.2 & §5.3 Risk paths (confirm_b1_same primary hypothesis) & matched reentry...", flush=True)
        rd_sum = run_v8_risk_paths_and_reentry(cfg_a00, cfg_c, ma, panel, bt_stock, arrays, vols, rsl_r3, out_dir)
        summary["risk_paths"] = rd_sum

    if args.fill_78_cis:
        print("[4b/5] §8.2 Filling 78 missing bootstrap CIs...", flush=True)
        breadth = v5.local_breadth(panel, list(calendar[calendar.year >= 2006]))
        ci_sum = v7.fill_missing_78_cis(cfg_c, ma, panel, bt_stock, arrays, vols, factor_cache, schedule, drop_non_rule, breadth, annual_df, out_dir)
        summary["ci_completion"] = ci_sum

    print("[5/5] §8.1 & §8.3 Strict capacity grid & deterministic signal lineage...", flush=True)
    cap_lin = v7.build_capacity_grid_and_signal_lineage(args.v5_dir, out_dir)
    if (out_dir / "capacity_grid.csv").exists():
        (out_dir / "capacity_grid.csv").rename(out_dir / "capacity_replay.csv")
    if (out_dir / "signal_lineage.csv").exists():
        (out_dir / "signal_lineage.csv").rename(out_dir / "strategy_lineage.csv")
    summary.update(cap_lin)

    summary["elapsed_sec"] = round(time.time() - t0, 1)
    (out_dir / "v8_followthrough_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "schedule_sha256": file_sha256(args.schedule),
        "annual_rules_sha256": file_sha256(args.review_dir / "annual.csv"),
        "artifacts": {p.name: file_sha256(p) for p in sorted(out_dir.iterdir()) if p.is_file()},
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V8-FT] DONE in {summary['elapsed_sec']}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
