"""
src/risk/distress_filter.py — PIT NULL-Safe Corporate Distress & Bankruptcy Tail-Risk Filter.

Pure Layer 6 (`risk`) module (`SHADOW_ONLY`, opt-in). Screens out severe bankruptcy/dilution
tail risks (`-50% ~ -100%`) using strictly Point-In-Time (`date_available <= as_of_date`) metrics
while NEVER coercing SQL `NULL` / `NaN` fundamentals to `0.0`.

Signals evaluated (only when underlying PIT field is actually present and finite):
  1. Altman Z-score (`< 1.81` distress zone) when WC, TA, RE, EBIT, MVE, TL, Sales are all supplied
  2. Negative book equity (`book_equity <= 0`)
  3. Consecutive operating losses (`operating_income_history` last `k` quarters all `< 0`)
  4. Heavy equity dilution (`shares_yoy_change > 0.15`, e.g., distressed CB/rights offerings)
  5. Elevated leverage (`net_debt_to_equity > 3.0`)

Fail-safe missingness contract:
  - Missing fields contribute `0` flags and are explicitly listed in `missing_fields` (never zero-filled!).
  - Flags a symbol `EXCLUDE_DISTRESS` when `altman_z < 1.81` OR `risk_flag_count >= min_flags_to_exclude`.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence


def _finite(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        fv = float(val)
    except (TypeError, ValueError):
        return None
    return fv if math.isfinite(fv) else None


def compute_altman_z_score(fundamentals: Mapping[str, Any]) -> Optional[float]:
    """Compute classic manufacturing Altman Z-score strictly when all 7 real fields are present."""
    wc = _finite(fundamentals.get("working_capital"))
    ta = _finite(fundamentals.get("total_assets"))
    re = _finite(fundamentals.get("retained_earnings"))
    ebit = _finite(fundamentals.get("ebit"))
    mve = _finite(fundamentals.get("market_cap"))
    tl = _finite(fundamentals.get("total_liabilities"))
    sales = _finite(fundamentals.get("revenue"))

    if any(x is None for x in (wc, ta, re, ebit, mve, tl, sales)):
        return None
    if ta <= 0.0 or tl <= 0.0:
        return None
    return (
        1.2 * (wc / ta)
        + 1.4 * (re / ta)
        + 3.3 * (ebit / ta)
        + 0.6 * (mve / tl)
        + 1.0 * (sales / ta)
    )


def evaluate_corporate_distress(
    fundamentals: Mapping[str, Any],
    *,
    as_of_date: Optional[str] = None,
    altman_distress_threshold: float = 1.81,
    max_shares_dilution_yoy: float = 0.15,
    max_net_debt_to_equity: float = 3.0,
    min_consecutive_loss_quarters: int = 3,
    min_flags_to_exclude: int = 2,
) -> Dict[str, Any]:
    """Evaluate PIT distress flags for a single symbol without `NaN -> 0.0` coercion."""
    date_avail = fundamentals.get("date_available")
    if as_of_date is not None and date_avail is not None:
        if str(date_avail)[:10] > str(as_of_date)[:10]:
            return {
                "status": "SKIPPED_FUTURE_FILING",
                "exclude": False,
                "risk_flag_count": 0,
                "flags": [],
                "altman_z": None,
                "missing_fields": ["pit_compliant_filing"],
            }

    flags: List[str] = []
    missing: List[str] = []

    z = compute_altman_z_score(fundamentals)
    if z is None:
        missing.append("altman_z_inputs")
    elif z < float(altman_distress_threshold):
        flags.append("ALTMAN_Z_DISTRESS")

    bv = _finite(fundamentals.get("book_equity", fundamentals.get("book_value")))
    if bv is None:
        missing.append("book_equity")
    elif bv <= 0.0:
        flags.append("NEGATIVE_BOOK_EQUITY")

    op_hist: Optional[Sequence[Any]] = fundamentals.get("operating_income_history")  # oldest -> newest
    if op_hist is None or len(op_hist) < int(min_consecutive_loss_quarters):
        missing.append("operating_income_history")
    else:
        tail_vals = [_finite(x) for x in op_hist[-int(min_consecutive_loss_quarters):]]
        if all(x is not None for x in tail_vals) and all(float(x) < 0.0 for x in tail_vals if x is not None):
            flags.append("CONSECUTIVE_OPERATING_LOSS")

    sh_now = _finite(fundamentals.get("shares_outstanding"))
    sh_prev = _finite(fundamentals.get("shares_outstanding_1y_ago"))
    if sh_now is None or sh_prev is None or sh_prev <= 0.0:
        missing.append("shares_yoy_dilution")
    elif (sh_now / sh_prev - 1.0) > float(max_shares_dilution_yoy):
        flags.append("HEAVY_SHARE_DILUTION")

    total_debt = _finite(fundamentals.get("total_debt"))
    cash = _finite(fundamentals.get("cash_equivalents"))
    if total_debt is None or cash is None or bv is None or bv <= 0.0:
        missing.append("net_debt_to_equity")
    else:
        nd_eq = (total_debt - cash) / bv
        if nd_eq > float(max_net_debt_to_equity):
            flags.append("HIGH_NET_DEBT_TO_EQUITY")

    altman_hit = "ALTMAN_Z_DISTRESS" in flags
    exclude = bool(altman_hit or len(flags) >= int(min_flags_to_exclude))
    return {
        "status": "EXCLUDE_DISTRESS" if exclude else ("INSUFFICIENT_DATA" if len(missing) >= 4 else "PASS"),
        "exclude": exclude,
        "risk_flag_count": len(flags),
        "flags": flags,
        "altman_z": round(z, 3) if z is not None else None,
        "missing_fields": missing,
    }


def filter_distressed_universe_scores(
    scores: Mapping[str, float],
    fundamentals_by_symbol: Mapping[str, Mapping[str, Any]],
    *,
    as_of_date: Optional[str] = None,
    min_flags_to_exclude: int = 2,
) -> Dict[str, Any]:
    """Drop flagged distressed symbols from a candidate score dict without mutating inputs."""
    kept: Dict[str, float] = {}
    excluded: Dict[str, Dict[str, Any]] = {}
    for sym, sc in scores.items():
        fund = fundamentals_by_symbol.get(sym)
        if fund is None:
            kept[sym] = float(sc)
            continue
        verdict = evaluate_corporate_distress(
            fund,
            as_of_date=as_of_date,
            min_flags_to_exclude=min_flags_to_exclude,
        )
        if verdict["exclude"]:
            excluded[sym] = verdict
        else:
            kept[sym] = float(sc)
    return {
        "kept_scores": kept,
        "excluded": excluded,
        "kept_count": len(kept),
        "excluded_count": len(excluded),
    }
