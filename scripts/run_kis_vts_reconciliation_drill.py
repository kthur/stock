"""
scripts/run_kis_vts_reconciliation_drill.py — G4 KIS OpenAPI 5-Step Reconciliation Drill.

Executes a 5-step safety & reconciliation verification against Korea Investment & Securities:
  1. OAUTH_TOKEN: connect() token acquisition & fail-closed guard on missing live credentials.
  2. ORDER_SUBMIT_AND_CANCEL: conservative 1-share limit order submit + cancel verification.
  3. KILL_SWITCH_GUARD: scoped temporary KILL_SWITCH blocks BUY, permits SELL(force_liquidate=True).
  4. RESTART_RECONCILIATION: fresh MultiBrokerManager.reconcile_active_broker() delta check.
  5. SAVE_REPORT: emits benchmarks/g4_vts_drill_report.json with explicit SIMULATION_DRY_RUN vs LIVE_VTS mode.

Usage:
  .venv\\Scripts\\python.exe scripts\\run_kis_vts_reconciliation_drill.py --dry-run-sim
  .venv\\Scripts\\python.exe scripts\\run_kis_vts_reconciliation_drill.py --symbol 005930 --price 50000
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.broker.kis_broker_connector import KISBrokerConnector
from src.broker.multi_broker_manager import MultiBrokerManager
from src.execution import kill_switch as ks_mod


def _step(name: str, passed: bool, detail: str) -> Dict[str, Any]:
    return {"step": name, "passed": bool(passed), "detail": detail}


def run_drill(dry_run_sim: bool, symbol: str, price: float | None, use_mock: bool = True) -> Dict[str, Any]:
    steps: List[Dict[str, Any]] = []
    mode = "SIMULATION_DRY_RUN" if dry_run_sim else ("LIVE_VTS" if use_mock else "LIVE_PROD")

    # Fail-closed guard when NOT in dry-run simulation
    if not dry_run_sim:
        missing = [k for k in ("KIS_APP_KEY", "KIS_APP_SECRET", "KIS_ACCOUNT_NO") if not os.getenv(k, "").strip()]
        if missing:
            steps.append(_step("OAUTH_TOKEN", False, f"Missing required credentials: {missing}"))
            return {
                "generated_by": "scripts/run_kis_vts_reconciliation_drill.py",
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "mode": mode,
                "live_reconciliation_verified": False,
                "all_steps_passed": False,
                "steps": steps,
            }

    mbm = MultiBrokerManager(brokers={})
    kis = mbm.enable_live_kis_adapter(
        account_number=os.getenv("KIS_ACCOUNT_NO") or ("12345678-01" if dry_run_sim else ""),
        app_key=os.getenv("KIS_APP_KEY") or None,
        app_secret=os.getenv("KIS_APP_SECRET") or None,
        use_mock=use_mock,
        simulation_mode=dry_run_sim,
    )

    # Step 1: OAuth token + fail-closed check
    fc_check = KISBrokerConnector(account_number="", app_key="", app_secret="", simulation_mode=False)
    fc_ok = fc_check.connect() is False
    conn_ok = bool(kis.connect())
    steps.append(_step("OAUTH_TOKEN", conn_ok and fc_ok, f"connect={conn_ok}, fail_closed_no_creds={fc_ok}"))

    # Resolve conservative limit price inside KIS ±3% sanity guard (2.0% below live/sim quote)
    eff_price = float(price) if (price is not None and price > 0) else 0.0
    if eff_price <= 0.0:
        try:
            q_info = mbm.get_stock_quote(symbol) or {}
            mkt_px = float(q_info.get("current_price") or q_info.get("price") or q_info.get("close") or 0.0)
            if mkt_px > 0:
                eff_price = round(mkt_px * 0.98, -2) if mkt_px >= 10_000 else round(mkt_px * 0.98)
        except Exception:
            eff_price = 0.0
    if eff_price <= 0.0:
        eff_price = 82_500.0 if dry_run_sim else 0.0

    # Step 2: Conservative 1-share limit order submit + cancel
    order_id = ""
    cancel_ok = False
    try:
        res_ord = kis.place_order(symbol=symbol, side="BUY", order_type="LIMIT", price=eff_price, quantity=1)
        order_id = str(res_ord.get("order_id", "")) if isinstance(res_ord, dict) else ""
        ord_ok = bool(res_ord.get("success", False)) if isinstance(res_ord, dict) else bool(order_id)
        if order_id:
            res_c = kis.cancel_order(order_id)
            cancel_ok = bool(res_c.get("success", res_c)) if isinstance(res_c, dict) else bool(res_c)
        steps.append(_step("ORDER_SUBMIT_AND_CANCEL", ord_ok and cancel_ok, f"symbol={symbol}, price={eff_price}, order_id={order_id}, cancelled={cancel_ok}"))
    except Exception as exc:
        steps.append(_step("ORDER_SUBMIT_AND_CANCEL", False, f"{type(exc).__name__}: {exc}"))

    # Step 3: Scoped Kill Switch guard (never touches real KILL_SWITCH file!)
    orig_ks_path = ks_mod.KILL_SWITCH_FILE if hasattr(ks_mod, "KILL_SWITCH_FILE") else None
    orig_state_path = getattr(ks_mod, "KILL_SWITCH_STATE_FILE", None)
    orig_env_ks = os.environ.get("KILL_SWITCH_PATH")
    try:
        with tempfile.TemporaryDirectory() as td:
            tmp_ks = Path(td) / "KILL_SWITCH_DRILL"
            tmp_ks.write_text("DRILL", encoding="utf-8")
            os.environ["KILL_SWITCH_PATH"] = str(tmp_ks)
            if orig_ks_path is not None:
                ks_mod.KILL_SWITCH_FILE = tmp_ks
            if orig_state_path is not None:
                ks_mod.KILL_SWITCH_STATE_FILE = Path(td) / "ks_state.json"
            buy_res = kis.place_order(symbol=symbol, side="BUY", order_type="LIMIT", price=eff_price, quantity=1)
            buy_blocked = isinstance(buy_res, dict) and buy_res.get("status") == "BLOCKED_KILL_SWITCH"
            sell_fl_allowed = not ks_mod.is_order_blocked(side="SELL", force_liquidate=True)
            steps.append(_step("KILL_SWITCH_GUARD", buy_blocked and sell_fl_allowed, f"buy_blocked={buy_blocked}, sell_force_liquidate_allowed={sell_fl_allowed}"))
    except Exception as exc:
        steps.append(_step("KILL_SWITCH_GUARD", False, f"{type(exc).__name__}: {exc}"))
    finally:
        if orig_env_ks is None:
            os.environ.pop("KILL_SWITCH_PATH", None)
        else:
            os.environ["KILL_SWITCH_PATH"] = orig_env_ks
        if orig_ks_path is not None:
            ks_mod.KILL_SWITCH_FILE = orig_ks_path
        if orig_state_path is not None:
            ks_mod.KILL_SWITCH_STATE_FILE = orig_state_path

    # Step 4: Restart reconciliation check
    acct_pre = mbm.get_active_broker().get_account_info()
    internal_cash = float(acct_pre.get("balance") or acct_pre.get("cash_balance") or 0.0)
    mbm2 = MultiBrokerManager(brokers={})
    kis2 = mbm2.enable_live_kis_adapter(
        account_number=os.getenv("KIS_ACCOUNT_NO") or ("12345678-01" if dry_run_sim else ""),
        app_key=os.getenv("KIS_APP_KEY") or None,
        app_secret=os.getenv("KIS_APP_SECRET") or None,
        use_mock=use_mock,
        simulation_mode=dry_run_sim,
    )
    kis2.connect()
    rec = mbm2.reconcile_active_broker(internal_cash=internal_cash, internal_positions={})
    rec_ok = rec.get("status") == "OK" and abs(float(rec.get("cash_delta", 999.0))) <= 1.0
    steps.append(_step("RESTART_RECONCILIATION", rec_ok, f"status={rec.get('status')}, cash_delta={rec.get('cash_delta')}"))

    all_ok = all(s["passed"] for s in steps)
    return {
        "generated_by": "scripts/run_kis_vts_reconciliation_drill.py",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "live_reconciliation_verified": bool(all_ok and (not dry_run_sim)),
        "all_steps_passed": bool(all_ok),
        "steps": steps,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="KIS VTS 5-step reconciliation & kill-switch drill")
    parser.add_argument("--dry-run-sim", action="store_true", help="Run offline simulation dry-run (never marks live verified)")
    parser.add_argument("--symbol", default="005930", help="KRX ticker for 1-share limit order drill")
    parser.add_argument("--price", type=float, default=None, help="Conservative limit price (default: 2%% below live/sim quote inside ±3%% sanity guard)")
    parser.add_argument("--prod", action="store_true", help="Target production URL (default VTS mock URL)")
    args = parser.parse_args()

    rep = run_drill(dry_run_sim=bool(args.dry_run_sim), symbol=args.symbol, price=args.price, use_mock=not bool(args.prod))
    out_path = REPO_ROOT / "benchmarks" / "g4_vts_drill_report.json"
    out_path.write_text(json.dumps(rep, indent=2), encoding="utf-8")
    print(json.dumps(rep, indent=2))
    print(f"Saved: {out_path}")
    return 0 if rep["all_steps_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
