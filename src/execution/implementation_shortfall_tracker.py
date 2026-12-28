"""
src/execution/implementation_shortfall_tracker.py — Perold (1988) Implementation Shortfall Feedback Loop.

Pure Layer 7 (`execution`) module (zero upward imports, zero pseudo-math):
  Decomposes live/paper execution cost vs decision price honestly into:
    - `delay_cost_bps`       : side * (arrival_price - decision_price) / decision_price * 1e4
    - `execution_cost_bps`   : side * (fill_vwap - arrival_price) / decision_price * 1e4
    - `fee_tax_bps`          : explicit commission + STT + SEC + FX spread in bps of decision notional
    - `opportunity_cost_bps` : side * (close_price - decision_price) / decision_price * unfilled_frac * 1e4
    - `total_is_bps`         : sum of all four components

Persists events idempotently to SQLite (`implementation_shortfall_events`) and computes a
Bayesian-shrunk cost scaling multiplier (`[0.5, 3.0]`) to calibrate `cost_aware_optimizer`
and eliminate live-vs-backtest slippage drift.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_IS_DB_PATH = ROOT / "data" / "shadow" / "implementation_shortfall.db"


@dataclass(frozen=True)
class ISDecomposition:
    order_id: str
    symbol: str
    market: str
    side: str  # BUY | SELL
    filled_frac: float
    delay_cost_bps: float
    execution_cost_bps: float
    fee_tax_bps: float
    opportunity_cost_bps: float
    total_is_bps: float
    modeled_cost_bps: float


def compute_implementation_shortfall(
    *,
    order_id: str,
    symbol: str,
    market: str,
    side: str,
    target_qty: float,
    filled_qty: float,
    decision_price: float,
    arrival_price: float,
    fill_vwap: float,
    close_price: float,
    explicit_fees_value: float = 0.0,
    modeled_cost_bps: float = 10.0,
) -> ISDecomposition:
    """Compute signed Perold (1988) Implementation Shortfall decomposition in bps."""
    side_u = str(side).upper().strip()
    if side_u not in ("BUY", "SELL"):
        raise ValueError(f"side must be BUY or SELL, got {side!r}")
    sgn = 1.0 if side_u == "BUY" else -1.0
    t_qty = float(target_qty)
    f_qty = max(0.0, min(t_qty, float(filled_qty)))
    d_px = float(decision_price)
    if not (math.isfinite(t_qty) and t_qty > 0.0 and math.isfinite(d_px) and d_px > 0.0):
        raise ValueError("target_qty and decision_price must be positive finite numbers.")

    fill_frac = f_qty / t_qty
    unfill_frac = 1.0 - fill_frac
    notional = t_qty * d_px

    delay_bps = sgn * ((float(arrival_price) - d_px) / d_px) * 10_000.0 * fill_frac
    exec_bps = sgn * ((float(fill_vwap) - float(arrival_price)) / d_px) * 10_000.0 * fill_frac
    fee_bps = (max(0.0, float(explicit_fees_value)) / notional) * 10_000.0
    opp_bps = sgn * ((float(close_price) - d_px) / d_px) * 10_000.0 * unfill_frac
    tot_bps = delay_bps + exec_bps + fee_bps + opp_bps

    return ISDecomposition(
        order_id=str(order_id),
        symbol=str(symbol).upper().strip(),
        market=str(market).upper().strip(),
        side=side_u,
        filled_frac=round(fill_frac, 6),
        delay_cost_bps=round(delay_bps, 4),
        execution_cost_bps=round(exec_bps, 4),
        fee_tax_bps=round(fee_bps, 4),
        opportunity_cost_bps=round(opp_bps, 4),
        total_is_bps=round(tot_bps, 4),
        modeled_cost_bps=round(max(0.0, float(modeled_cost_bps)), 4),
    )


class ImplementationShortfallTracker:
    """SQLite-persisted rolling IS tracker with Bayesian shrinkage cost multiplier."""

    def __init__(self, db_path: Path = DEFAULT_IS_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS implementation_shortfall_events (
                    order_id TEXT PRIMARY KEY,
                    recorded_at TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    market TEXT NOT NULL,
                    side TEXT NOT NULL,
                    filled_frac REAL NOT NULL,
                    delay_cost_bps REAL NOT NULL,
                    execution_cost_bps REAL NOT NULL,
                    fee_tax_bps REAL NOT NULL,
                    opportunity_cost_bps REAL NOT NULL,
                    total_is_bps REAL NOT NULL,
                    modeled_cost_bps REAL NOT NULL
                )
                """
            )
            conn.commit()
        finally:
            conn.close()

    def record(self, decomp: ISDecomposition, *, recorded_at: Optional[str] = None) -> bool:
        """Insert idempotently by `order_id`; returns True if newly inserted."""
        ts = recorded_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn = sqlite3.connect(str(self.db_path))
        try:
            cur = conn.execute(
                "INSERT OR IGNORE INTO implementation_shortfall_events "
                "(order_id, recorded_at, symbol, market, side, filled_frac, "
                "delay_cost_bps, execution_cost_bps, fee_tax_bps, opportunity_cost_bps, "
                "total_is_bps, modeled_cost_bps) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    decomp.order_id, ts, decomp.symbol, decomp.market, decomp.side,
                    decomp.filled_frac, decomp.delay_cost_bps, decomp.execution_cost_bps,
                    decomp.fee_tax_bps, decomp.opportunity_cost_bps, decomp.total_is_bps,
                    decomp.modeled_cost_bps,
                ),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    def get_cost_multiplier_summary(
        self,
        *,
        market: Optional[str] = None,
        prior_strength: float = 20.0,
        min_mult: float = 0.50,
        max_mult: float = 3.00,
        max_events: int = 200,
    ) -> Dict[str, object]:
        """Return Bayesian-shrunk `realized_IS / modeled_cost` multiplier (safe `1.0` when empty)."""
        conn = sqlite3.connect(str(self.db_path))
        try:
            if market:
                rows: List[tuple] = conn.execute(
                    "SELECT total_is_bps, modeled_cost_bps, delay_cost_bps, execution_cost_bps, "
                    "fee_tax_bps, opportunity_cost_bps FROM implementation_shortfall_events "
                    "WHERE market = ? ORDER BY recorded_at DESC LIMIT ?",
                    (str(market).upper().strip(), int(max_events)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT total_is_bps, modeled_cost_bps, delay_cost_bps, execution_cost_bps, "
                    "fee_tax_bps, opportunity_cost_bps FROM implementation_shortfall_events "
                    "ORDER BY recorded_at DESC LIMIT ?",
                    (int(max_events),),
                ).fetchall()
        finally:
            conn.close()

        n = len(rows)
        if n == 0:
            return {
                "market": (market or "ALL").upper(),
                "sample_count": 0,
                "mean_total_is_bps": None,
                "mean_modeled_bps": None,
                "cost_multiplier": 1.0,
                "status": "NO_LIVE_FILLS_PRIOR_1_0",
            }
        tot_real = sum(float(r[0]) for r in rows)
        tot_mod = sum(max(1.0, float(r[1])) for r in rows)
        mean_real = tot_real / n
        mean_mod = tot_mod / n
        raw_ratio = max(0.0, tot_real / max(1.0, tot_mod))
        w = n / (n + max(1.0, float(prior_strength)))
        shrunk = max(float(min_mult), min(float(max_mult), w * raw_ratio + (1.0 - w) * 1.0))
        return {
            "market": (market or "ALL").upper(),
            "sample_count": n,
            "mean_total_is_bps": round(mean_real, 2),
            "mean_modeled_bps": round(mean_mod, 2),
            "mean_delay_bps": round(sum(float(r[2]) for r in rows) / n, 2),
            "mean_exec_bps": round(sum(float(r[3]) for r in rows) / n, 2),
            "mean_fee_tax_bps": round(sum(float(r[4]) for r in rows) / n, 2),
            "mean_opp_bps": round(sum(float(r[5]) for r in rows) / n, 2),
            "raw_ratio": round(raw_ratio, 4),
            "cost_multiplier": round(shrunk, 4),
            "status": "CALIBRATED" if n >= 20 else "SHRINKAGE_WARMUP",
        }
