"""
src/pipeline/allocation_shadow_stage.py — Isolated SHADOW_ONLY Stage for NOVEL_ASSET_CLASS_PLUS.

Layer 10 (`pipeline`) module. Computes strictly causal (T-1) target weights for
`NOVEL_ASSET_CLASS_PLUS` (1.0x Long-Only, 12 ETFs), validates every ticket against
`OMSSafetyGatekeeper.resolve_asset_policy`, runs fail-closed FX checks via
`validate_order_fx_record`, and persists shadow state in an isolated SQLite DB
(`book_id="novel_asset_class_plus_shadow"`) — NEVER touching `trade_logs.db` or live brokers.
"""

from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_30yr_pipeline import HistoricalDataPipeline
from src.data_layer.multi_asset_registry import (
    SPECS_BY_KEY,
    get_universe_preset,
)
from src.execution.fx_validation import validate_order_fx_record
from src.execution.oms_safety_gates import OMSSafetyGatekeeper
from src.utils.currency_display import DEFAULT_USDKRW_RATE, convert_to_usd_and_krw

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent.parent

DEFAULT_BOOK_ID = "novel_asset_class_plus_shadow"
ALLOWED_SHADOW_MODES = frozenset({"SHADOW_ONLY", "DRY_RUN"})
DEFAULT_SHADOW_DB_PATH = ROOT / "data" / "shadow" / "novel_allocation_shadow.db"
DEFAULT_SHADOW_SNAPSHOT_PATH = ROOT / "benchmarks" / "allocation_ablation" / "novel_plus_shadow_latest.json"


def _init_shadow_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS shadow_runs (
            run_id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_id TEXT NOT NULL,
            mode TEXT NOT NULL,
            as_of_date TEXT NOT NULL,
            generated_at TEXT NOT NULL,
            preset TEXT NOT NULL,
            capital_usd REAL NOT NULL,
            dominant_quadrant TEXT,
            corr_eq_bond REAL,
            gross_weight REAL NOT NULL,
            cash_weight REAL NOT NULL,
            policy_version TEXT NOT NULL,
            fx_status TEXT NOT NULL,
            fx_rate_memo REAL,
            synthetic_rows INTEGER NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS shadow_target_weights (
            run_id INTEGER NOT NULL,
            book_id TEXT NOT NULL,
            market_key TEXT NOT NULL,
            symbol TEXT NOT NULL,
            asset_class TEXT NOT NULL,
            sector TEXT,
            asset_bucket TEXT NOT NULL,
            max_weight REAL NOT NULL,
            raw_target_weight REAL NOT NULL,
            clipped_weight REAL NOT NULL,
            prev_clipped_weight REAL NOT NULL,
            delta_weight REAL NOT NULL,
            close_price_usd REAL,
            target_usd REAL NOT NULL,
            target_krw_memo REAL NOT NULL,
            action TEXT NOT NULL,
            FOREIGN KEY (run_id) REFERENCES shadow_runs(run_id)
        )
        """
    )
    conn.commit()


def _load_prev_weights(
    conn: sqlite3.Connection,
    book_id: str,
    *,
    before_as_of_date: Optional[str] = None,
) -> Dict[str, float]:
    """Load latest prior weights strictly BEFORE `before_as_of_date` for same-day idempotency."""
    if before_as_of_date:
        row = conn.execute(
            "SELECT run_id FROM shadow_runs WHERE book_id = ? AND as_of_date < ? ORDER BY run_id DESC LIMIT 1",
            (book_id, before_as_of_date),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT run_id FROM shadow_runs WHERE book_id = ? ORDER BY run_id DESC LIMIT 1",
            (book_id,),
        ).fetchone()
    if row is None:
        return {}
    rows = conn.execute(
        "SELECT market_key, clipped_weight FROM shadow_target_weights WHERE run_id = ? AND book_id = ?",
        (int(row[0]), book_id),
    ).fetchall()
    return {str(k): float(w) for k, w in rows}


def run_novel_shadow_allocation(
    *,
    preset: str = "NOVEL_ASSET_CLASS_PLUS",
    book_id: str = DEFAULT_BOOK_ID,
    mode: str = "SHADOW_ONLY",
    capital_usd: float = 100_000.0,
    start_date: str = "2007-06-01",
    end_date: Optional[str] = None,
    db_path: Optional[Path] = None,
    snapshot_path: Optional[Path] = None,
    fx_meta: Optional[Dict[str, Any]] = None,
    decision_at: Optional[datetime] = None,
    policy_override: Optional[Dict[str, Any]] = None,
    pipe: Optional[HistoricalDataPipeline] = None,
    allow_download: bool = False,
    exec_prices: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Executes a causal SHADOW_ONLY target allocation run and logs tickets to an isolated SQLite DB.
    Raises PermissionError if `mode` is not in {'SHADOW_ONLY', 'DRY_RUN'}.
    """
    eff_mode = str(mode or "").strip().upper()
    if eff_mode not in ALLOWED_SHADOW_MODES:
        raise PermissionError(
            f"Refusing non-shadow mode={eff_mode!r}; allowed={sorted(ALLOWED_SHADOW_MODES)}. "
            "Promote through PAPER review before any LIVE execution."
        )
    if not math.isfinite(float(capital_usd)) or float(capital_usd) <= 0.0:
        raise ValueError(f"capital_usd must be positive and finite, got {capital_usd!r}")

    eff_end = end_date or "2026-08-31"
    eff_db = Path(db_path or os.environ.get("ALLOCATION_SHADOW_DB_PATH", str(DEFAULT_SHADOW_DB_PATH)))
    eff_db.parent.mkdir(parents=True, exist_ok=True)
    eff_snap = Path(snapshot_path) if snapshot_path is not None else DEFAULT_SHADOW_SNAPSHOT_PATH
    eff_snap.parent.mkdir(parents=True, exist_ok=True)

    # Strict FX validation (fail-closed for order eligibility; memo-only rate for display)
    eff_dec_at = decision_at or datetime.now(timezone.utc)
    if isinstance(fx_meta, dict):
        fx_res = validate_order_fx_record(
            currency="USD",
            base_currency="KRW",
            meta=fx_meta,
            decision_at=eff_dec_at,
            max_age_days=7.0,
            require_timestamps=True,
        )
        if fx_res["ok"]:
            fx_status = "VALIDATED"
            fx_rate_memo = float(fx_res["rate"])
        else:
            fx_status = f"UNVALIDATED({fx_res['reason']})"
            fx_rate_memo = DEFAULT_USDKRW_RATE
    else:
        fx_status = "UNVALIDATED(MISSING_FX_META)"
        fx_rate_memo = DEFAULT_USDKRW_RATE

    # Load real total-return panels (fail-closed on synthetic rows)
    data_pipe = pipe or HistoricalDataPipeline(auto_download=bool(allow_download))
    req_keys = get_universe_preset(preset)
    prev_fresh: Optional[str] = None
    if allow_download and os.environ.get("STOCK_PRICE_FRESHNESS_DAYS", "").lower() == "none":
        prev_fresh = os.environ.pop("STOCK_PRICE_FRESHNESS_DAYS", None)
    try:
        panels = data_pipe.load_30year_panel(start_date=start_date, end_date=eff_end, markets=req_keys)
    finally:
        if prev_fresh is not None:
            os.environ["STOCK_PRICE_FRESHNESS_DAYS"] = prev_fresh
    syn_count = int(data_pipe.get_synthetic_row_count())
    if syn_count > 0:
        raise RuntimeError(f"Fail-closed: refusing SHADOW allocation with synthetic_rows={syn_count}")

    # Evaluate causal T-1 allocation via existing Historical30YrBacktester & MultiAssetPortfolioEngine
    bt = Historical30YrBacktester(
        data_pipeline=data_pipe,
        start_date=start_date,
        end_date=eff_end,
        rebalance_freq_days=24,
        base_currency="USD",
        markets=preset,
        max_gross_leverage=1.00,
        enable_dynamic_fx_hedge=False,
        use_fx_conversion=False,
    )
    bt.load_data()
    if bt._aligned_dates is None or len(bt._aligned_dates) < 30:
        raise RuntimeError("Insufficient aligned historical bars for shadow allocation")

    as_of_ts = pd.Timestamp(bt._aligned_dates[-1])
    as_of_date = str(as_of_ts.date())

    # Load latest prior weights from isolated shadow DB for delta computation
    conn = sqlite3.connect(str(eff_db))
    try:
        _init_shadow_db(conn)
        prev_w_map = _load_prev_weights(conn, book_id, before_as_of_date=as_of_date)

        regime_2d, is_crisis, _ = bt.classify_2d_regime(as_of_ts)
        raw_tgt, _, _, _ = bt.allocate_portfolio(
            date=as_of_ts,
            regime=regime_2d,
            is_crisis=is_crisis,
            current_weights=prev_w_map,
            alphas={m: 0.0 for m in req_keys},
            portfolio_value=float(capital_usd),
        )
        q_state = bt.classify_4q_regime(as_of_ts)
        dom_q = str(q_state.get("dominant_quadrant", "Q1_GOLDILOCKS"))
        corr_eb = float(q_state.get("corr_eq_bond_60d", 0.0))

        # Apply OMSSafetyGatekeeper.resolve_asset_policy to every ticket (respects AGG=25%, INDEX/SECTOR=15%, Safe-Haven=25%)
        exec_px_override = exec_prices or {}
        tickets: List[Dict[str, Any]] = []
        policy_version = OMSSafetyGatekeeper.POLICY_VERSION
        for key in req_keys:
            spec = SPECS_BY_KEY[key]
            sym = spec.execution_ticker or key
            pol = OMSSafetyGatekeeper.resolve_asset_policy(
                asset_class=spec.oms_asset_class,
                is_safe_haven=spec.is_safe_haven,
                policy_override=policy_override,
            )
            policy_version = str(pol["policy_version"])
            max_w = float(pol["max_weight"])
            raw_w = max(0.0, float(raw_tgt.get(key, 0.0)))
            clipped_w = min(raw_w, max_w)
            prev_w = float(prev_w_map.get(key, 0.0))
            delta_w = round(clipped_w - prev_w, 4)

            # Signal panel close is preserved separately for audit; NEVER stamp an index/spliced
            # level onto an execution ETF ticker (Phase 0 safety fix).
            signal_series_level: Optional[float] = None
            df_p = panels.get(key)
            if df_p is not None and not getattr(df_p, "empty", True) and "Close" in df_p.columns:
                c_s = pd.to_numeric(df_p["Close"], errors="coerce").dropna()
                if not c_s.empty and math.isfinite(float(c_s.iloc[-1])):
                    signal_series_level = round(float(c_s.iloc[-1]), 4)

            close_px: Optional[float] = None
            price_source = "UNAVAILABLE_EXECUTION_TICKER_PRICE"
            raw_exec_px = exec_px_override.get(sym, exec_px_override.get(key))
            if raw_exec_px is not None:
                try:
                    fp = float(raw_exec_px)
                    if math.isfinite(fp) and fp > 0.0:
                        close_px = round(fp, 4)
                        price_source = "EXEC_PRICE_OVERRIDE"
                except (TypeError, ValueError):
                    pass
            elif spec.execution_ticker is None and signal_series_level is not None and signal_series_level > 0.0:
                close_px = signal_series_level
                price_source = "DIRECT_PANEL_MATCH"
            elif allow_download and spec.execution_ticker:
                try:
                    import yfinance as yf  # noqa: PLC0415
                    hist_etf = yf.download(spec.execution_ticker, period="5d", progress=False, auto_adjust=False, timeout=10)
                    if hist_etf is not None and not hist_etf.empty and "Close" in hist_etf.columns:
                        c_etf = hist_etf["Close"]
                        if hasattr(c_etf, "iloc") and getattr(c_etf, "ndim", 1) == 2:
                            c_etf = c_etf.iloc[:, 0]
                        c_etf = pd.to_numeric(c_etf, errors="coerce").dropna()
                        if not c_etf.empty and math.isfinite(float(c_etf.iloc[-1])) and float(c_etf.iloc[-1]) > 0.0:
                            close_px = round(float(c_etf.iloc[-1]), 4)
                            price_source = "YFINANCE_EXECUTION_TICKER"
                except Exception as _yf_px_e:
                    logger.warning("[SHADOW ALLOCATION] Failed fetching execution ticker price for %s: %s", sym, _yf_px_e)

            tgt_usd = float(capital_usd) * clipped_w
            u_val, k_val = convert_to_usd_and_krw(tgt_usd, src_currency="USD", fx_rate=fx_rate_memo)
            if delta_w > 0.005:
                action = "BUY" if close_px is not None else "BLOCKED"
            elif delta_w < -0.005:
                action = "SELL" if close_px is not None else "BLOCKED"
            else:
                action = "HOLD"
            order_status = "ORDER_ELIGIBLE_SHADOW" if (close_px is not None and action in ("BUY", "SELL")) else (
                "ORDER_BLOCKED_MISSING_EXEC_PRICE" if close_px is None and action == "BLOCKED" else "NO_TRADE"
            )

            tickets.append({
                "market_key": key,
                "symbol": sym,
                "display_name": spec.novel_asset_label or spec.display_name,
                "asset_class": spec.oms_asset_class,
                "sector": str(spec.gics_sector or ""),
                "asset_bucket": str(pol["asset_bucket"]),
                "is_safe_haven": bool(spec.is_safe_haven),
                "max_weight": round(max_w, 4),
                "raw_target_weight": round(raw_w, 4),
                "clipped_weight": round(clipped_w, 4),
                "clipped_excess_weight": round(max(0.0, raw_w - clipped_w), 4),
                "prev_clipped_weight": round(prev_w, 4),
                "delta_weight": delta_w,
                "close_price_usd": close_px,
                "price_source": price_source,
                "signal_series_level": signal_series_level,
                "order_status": order_status,
                "target_usd": round(float(u_val or 0.0), 2),
                "target_krw_memo": round(float(k_val or 0.0), 0),
                "action": action,
                "was_clipped": bool(raw_w > max_w + 1e-6),
            })

        gross_w = round(sum(t["clipped_weight"] for t in tickets), 4)
        clipped_excess_total = round(sum(t["clipped_excess_weight"] for t in tickets), 4)
        blocked_exec_price_count = sum(1 for t in tickets if t["order_status"] == "ORDER_BLOCKED_MISSING_EXEC_PRICE")
        cash_w = round(max(0.0, 1.0 - gross_w), 4)
        now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST")

        cur = conn.execute(
            """
            INSERT INTO shadow_runs (
                book_id, mode, as_of_date, generated_at, preset, capital_usd,
                dominant_quadrant, corr_eq_bond, gross_weight, cash_weight,
                policy_version, fx_status, fx_rate_memo, synthetic_rows
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                book_id, eff_mode, as_of_date, now_kst, preset, float(capital_usd),
                dom_q, corr_eb, gross_w, cash_w,
                policy_version, fx_status, float(fx_rate_memo), syn_count,
            ),
        )
        run_id = int(cur.lastrowid or 0)
        conn.executemany(
            """
            INSERT INTO shadow_target_weights (
                run_id, book_id, market_key, symbol, asset_class, sector,
                asset_bucket, max_weight, raw_target_weight, clipped_weight,
                prev_clipped_weight, delta_weight, close_price_usd, target_usd,
                target_krw_memo, action
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    run_id, book_id, t["market_key"], t["symbol"], t["asset_class"], t["sector"],
                    t["asset_bucket"], t["max_weight"], t["raw_target_weight"], t["clipped_weight"],
                    t["prev_clipped_weight"], t["delta_weight"], t["close_price_usd"],
                    t["target_usd"], t["target_krw_memo"], t["action"],
                )
                for t in tickets
            ],
        )
        conn.commit()
    finally:
        conn.close()

    snapshot = {
        "run_id": run_id,
        "book_id": book_id,
        "mode": eff_mode,
        "live_orders_submitted": 0,
        "preset": preset,
        "as_of_date": as_of_date,
        "generated_at": now_kst,
        "capital_usd": float(capital_usd),
        "dominant_quadrant": dom_q,
        "regime_2d": str(regime_2d),
        "corr_eq_bond_60d": round(corr_eb, 4),
        "gross_weight": gross_w,
        "clipped_excess_weight": clipped_excess_total,
        "blocked_missing_exec_price_count": blocked_exec_price_count,
        "cash_weight": cash_w,
        "policy_version": policy_version,
        "fx_status": fx_status,
        "fx_rate_memo": round(float(fx_rate_memo), 2),
        "synthetic_rows": syn_count,
        "shadow_db_path": str(eff_db),
        "tickets": sorted(tickets, key=lambda x: (-x["clipped_weight"], x["symbol"])),
    }
    eff_snap.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info(
        "[SHADOW ALLOCATION] book=%s mode=%s as_of=%s Q=%s gross=%.2f%% cash=%.2f%% fx=%s run_id=%d",
        book_id, eff_mode, as_of_date, dom_q, gross_w * 100.0, cash_w * 100.0, fx_status, run_id,
    )
    return snapshot
