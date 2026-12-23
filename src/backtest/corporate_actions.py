"""Unified corporate-action and delisting settlement helper shared across backtesters and research ledgers."""
from __future__ import annotations

import math
from typing import Any, Dict, Optional

import pandas as pd


def resolve_delisting_settlement(
    symbol: str,
    meta: Any,
    panel: Any,
    prior_date: pd.Timestamp,
) -> Dict[str, Any]:
    """
    Computes exact delisting settlement multiplier and cash availability status.
    Handles:
    - Stock-for-stock mergers using unadjusted close exchange ratio (NO blanket cap at 1.0!)
    - Explicit `recovery_rate` (bankruptcy=0.0, partial recovery, or cash acquisition >= 0.0)
    - Explicit `terminal_loss_pct` (e.g. -0.40 -> multiplier 0.60, NEVER silently 0.0!)
    - Delayed settlement receivable status (`settlement_lag_days > 0`)
    """
    if meta is None:
        return {
            "symbol": symbol,
            "multiplier": 0.0,
            "event_type": "BANKRUPTCY_NO_METADATA",
            "settlement_status": "IMMEDIATE_CASH",
            "settlement_lag_days": 0,
        }

    lag_days = int(getattr(meta, "settlement_lag_days", 0) or 0)
    s_status = "DELAYED_RECEIVABLE" if lag_days > 0 else "IMMEDIATE_CASH"

    merger_acq = getattr(meta, "merger_acquirer", None)
    if merger_acq is not None:
        def _raw_close(ticker: str, date: pd.Timestamp, *, exact: bool) -> float:
            frame = panel.price_tensor.get(ticker) if panel is not None else None
            if frame is None or "unadjusted_close" not in frame:
                raise ValueError(f"{symbol} merger requires unadjusted close for {ticker}")
            closes = frame.loc[frame.index == date if exact else frame.index <= date, "unadjusted_close"]
            close = float(closes.iloc[-1]) if not closes.empty else float("nan")
            if not math.isfinite(close) or close <= 0.0:
                raise ValueError(f"{symbol} merger lacks a valid unadjusted close for {ticker} at {date.date()}")
            return close

        target_close = _raw_close(symbol, prior_date, exact=False)
        acquirer_close = _raw_close(merger_acq, meta.delisting_date, exact=True)
        mult = float(meta.merger_share_ratio) * acquirer_close / target_close
        return {
            "symbol": symbol,
            "multiplier": max(0.0, mult),
            "event_type": "MERGER_STOCK_EXCHANGE",
            "acquirer": str(merger_acq),
            "settlement_status": s_status,
            "settlement_lag_days": lag_days,
        }

    rec_attr = getattr(meta, "recovery_rate", None)
    if rec_attr is not None:
        rec_f = float(rec_attr)
        if math.isfinite(rec_f) and rec_f >= 0.0:
            ev_t = "CASH_ACQUISITION" if rec_f > 1.0 else ("PARTIAL_RECOVERY" if rec_f > 0.0 else "BANKRUPTCY")
            return {
                "symbol": symbol,
                "multiplier": rec_f,
                "event_type": ev_t,
                "settlement_status": s_status,
                "settlement_lag_days": lag_days,
            }

    loss_attr = getattr(meta, "terminal_loss_pct", None)
    if loss_attr is not None:
        loss_f = float(loss_attr)
        if math.isfinite(loss_f):
            mult = max(0.0, 1.0 + loss_f)
            ev_t = "CASH_ACQUISITION" if mult > 1.0 else ("PARTIAL_RECOVERY" if mult > 0.0 else "BANKRUPTCY")
            return {
                "symbol": symbol,
                "multiplier": mult,
                "event_type": ev_t,
                "settlement_status": s_status,
                "settlement_lag_days": lag_days,
            }

    return {
        "symbol": symbol,
        "multiplier": 0.0,
        "event_type": "BANKRUPTCY_DEFAULT_ZERO",
        "settlement_status": s_status,
        "settlement_lag_days": lag_days,
    }


def resolve_delisting_value_multiplier(
    symbol: str,
    meta: Any,
    panel: Any,
    prior_date: pd.Timestamp,
) -> float:
    """Backward-compatible scalar wrapper returning only the delisting value multiplier."""
    return float(resolve_delisting_settlement(symbol, meta, panel, prior_date)["multiplier"])
