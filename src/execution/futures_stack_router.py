"""
src/execution/futures_stack_router.py — Futures & Return-Stacking Execution Planner (`SHADOW_ONLY`).

Pure Layer 7 (`execution`) module. Translates target asset-class exposures (e.g. `1.45x` levered Core)
into concrete, margin-buffered futures or capital-efficient ETF orders instead of expensive cash-margin
borrowing. Never submits live orders and never imports live brokers.

Covers:
  - CME Micro E-mini / E-mini futures (`MES`, `MNQ`, `MGC`, `10Y`/`ZN`, `2Y`/`ZT`, `M6E`, `M6J`)
  - KRX Mini KOSPI200 (`MKS200`) & 10Y KTB (`KTB10F`)
  - Capital-efficient return-stacking ETF fallbacks (`NTSX`, `RSSB`, `GDE`) for retail accounts
  - Explicit quarterly/bimonthly rollover calendar (`roll_days_before_expiry`)
  - Margin buffer guard (cash collateral >= `initial_margin * margin_buffer_mult`)
  - Repo/roll cost comparison vs cash-ETF margin borrowing (`25 bps` conservative repo + `15 bps/yr` roll)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Mapping, Tuple


CONSERVATIVE_REPO_SPREAD_BPS: float = 25.0
CONSERVATIVE_ROLL_BPS_YR: float = 15.0
CASH_MARGIN_SPREAD_BPS: float = 75.0
IMM_MONTH_CODES: Tuple[Tuple[int, str], ...] = ((3, "H"), (6, "M"), (9, "U"), (12, "Z"))
COMEX_GOLD_MONTH_CODES: Tuple[Tuple[int, str], ...] = (
    (2, "G"), (4, "J"), (6, "M"), (8, "Q"), (10, "V"), (12, "Z"),
)


@dataclass(frozen=True)
class FuturesContractSpec:
    sleeve_key: str
    root_symbol: str
    exchange: str
    currency: str
    multiplier: float
    initial_margin_pct: float
    maint_margin_pct: float
    round_trip_fee_bps: float
    annual_roll_bps: float
    month_schedule: Tuple[Tuple[int, str], ...] = IMM_MONTH_CODES
    roll_days_before_expiry: int = 8
    fallback_etf: str = ""
    return_stack_etf: str = ""


FUTURES_STACK_SPECS: Dict[str, FuturesContractSpec] = {
    "SP500": FuturesContractSpec(
        sleeve_key="SP500",
        root_symbol="MES",
        exchange="CME",
        currency="USD",
        multiplier=5.0,
        initial_margin_pct=0.06,
        maint_margin_pct=0.055,
        round_trip_fee_bps=1.2,
        annual_roll_bps=12.0,
        fallback_etf="SPY",
        return_stack_etf="NTSX",
    ),
    "NASDAQ": FuturesContractSpec(
        sleeve_key="NASDAQ",
        root_symbol="MNQ",
        exchange="CME",
        currency="USD",
        multiplier=2.0,
        initial_margin_pct=0.075,
        maint_margin_pct=0.068,
        round_trip_fee_bps=1.2,
        annual_roll_bps=12.0,
        fallback_etf="QQQ",
        return_stack_etf="NTSX",
    ),
    "KOSPI": FuturesContractSpec(
        sleeve_key="KOSPI",
        root_symbol="MKS200",
        exchange="KRX",
        currency="KRW",
        multiplier=50_000.0,
        initial_margin_pct=0.10,
        maint_margin_pct=0.067,
        round_trip_fee_bps=1.5,
        annual_roll_bps=10.0,
        fallback_etf="069500.KS",
        return_stack_etf="069500.KS",
    ),
    "IEF": FuturesContractSpec(
        sleeve_key="IEF",
        root_symbol="ZN",
        exchange="CBOT",
        currency="USD",
        multiplier=1_000.0,
        initial_margin_pct=0.025,
        maint_margin_pct=0.022,
        round_trip_fee_bps=0.8,
        annual_roll_bps=8.0,
        fallback_etf="IEF",
        return_stack_etf="NTSX",
    ),
    "TLT": FuturesContractSpec(
        sleeve_key="TLT",
        root_symbol="ZB",
        exchange="CBOT",
        currency="USD",
        multiplier=1_000.0,
        initial_margin_pct=0.04,
        maint_margin_pct=0.036,
        round_trip_fee_bps=0.9,
        annual_roll_bps=10.0,
        fallback_etf="TLT",
        return_stack_etf="RSSB",
    ),
    "KTB_10Y": FuturesContractSpec(
        sleeve_key="KTB_10Y",
        root_symbol="KTB10F",
        exchange="KRX",
        currency="KRW",
        multiplier=1_000_000.0,
        initial_margin_pct=0.025,
        maint_margin_pct=0.017,
        round_trip_fee_bps=0.6,
        annual_roll_bps=8.0,
        fallback_etf="148070.KS",
        return_stack_etf="148070.KS",
    ),
    "GOLD": FuturesContractSpec(
        sleeve_key="GOLD",
        root_symbol="MGC",
        exchange="COMEX",
        currency="USD",
        multiplier=10.0,
        initial_margin_pct=0.055,
        maint_margin_pct=0.05,
        round_trip_fee_bps=1.8,
        annual_roll_bps=15.0,
        month_schedule=COMEX_GOLD_MONTH_CODES,
        fallback_etf="GLD",
        return_stack_etf="GDE",
    ),
}


def _third_friday(year: int, month: int) -> date:
    first = date(year, month, 1)
    # weekday(): Mon=0 .. Fri=4
    days_to_fri = (4 - first.weekday()) % 7
    return first + timedelta(days=days_to_fri + 14)


def select_front_contract(
    spec: FuturesContractSpec,
    as_of: date,
) -> Dict[str, object]:
    """Select active futures contract code and roll flag using strictly calendar rules."""
    for year_offset in (0, 1):
        yr = as_of.year + year_offset
        for mo, code in spec.month_schedule:
            expiry = _third_friday(yr, mo)
            roll_date = expiry - timedelta(days=max(1, int(spec.roll_days_before_expiry)))
            if as_of < roll_date:
                yy = str(yr)[-2:]
                days_to_roll = (roll_date - as_of).days
                return {
                    "contract_code": f"{spec.root_symbol}{code}{yy}",
                    "expiry_date": expiry.isoformat(),
                    "roll_date": roll_date.isoformat(),
                    "days_to_roll": int(days_to_roll),
                    "roll_required": bool(days_to_roll <= 3),
                }
    # Unreachable for non-empty schedule
    raise RuntimeError(f"Could not resolve front contract for {spec.root_symbol}")


def build_futures_stack_plan(
    target_weights: Mapping[str, float],
    reference_prices: Mapping[str, float],
    *,
    nav_krw: float,
    usdkrw: float,
    as_of: date,
    margin_buffer_mult: float = 2.5,
    collateral_yield_krw_pct: float = 2.91,
    repo_spread_bps: float = CONSERVATIVE_REPO_SPREAD_BPS,
    cash_margin_spread_bps: float = CASH_MARGIN_SPREAD_BPS,
    prefer_return_stack_etf: bool = False,
) -> Dict[str, object]:
    """Build a margin-checked, SHADOW_ONLY futures vs cash-ETF execution plan.

    Parameters
    ----------
    target_weights : mapping of sleeve_key -> signed target weight (gross can exceed 1.0)
    reference_prices : mapping of sleeve_key -> underlying index/price level in contract currency
    nav_krw : total portfolio equity in KRW
    usdkrw : current USD/KRW FX rate (fail-closed if <= 0 when USD sleeves present)
    margin_buffer_mult : collateral requirement multiplier over exchange initial margin
    """
    if nav_krw <= 0.0:
        raise ValueError("nav_krw must be positive.")
    if margin_buffer_mult < 1.0:
        raise ValueError("margin_buffer_mult must be >= 1.0.")

    has_usd = any(
        abs(float(w)) > 1e-8 and k in FUTURES_STACK_SPECS and FUTURES_STACK_SPECS[k].currency == "USD"
        for k, w in target_weights.items()
    )
    if has_usd and (not math.isfinite(usdkrw) or usdkrw <= 0.0):
        raise ValueError("Valid positive usdkrw required for USD futures sleeves.")

    orders: List[Dict[str, object]] = []
    etf_residuals: List[Dict[str, object]] = []
    total_init_margin_krw = 0.0
    total_gross_weight = 0.0
    futures_gross_weight = 0.0
    weighted_roll_bps = 0.0

    for sleeve_key, raw_w in sorted(target_weights.items()):
        w = float(raw_w)
        if not math.isfinite(w) or abs(w) <= 1e-6:
            continue
        total_gross_weight += abs(w)
        notional_krw = w * float(nav_krw)
        spec = FUTURES_STACK_SPECS.get(sleeve_key)
        px = float(reference_prices.get(sleeve_key, 0.0))

        if spec is None or prefer_return_stack_etf or not math.isfinite(px) or px <= 0.0:
            etf_ticker = spec.return_stack_etf if (spec and prefer_return_stack_etf) else (spec.fallback_etf if spec else sleeve_key)
            etf_residuals.append({
                "sleeve_key": sleeve_key,
                "vehicle": "RETURN_STACK_ETF" if (spec and prefer_return_stack_etf) else "CASH_ETF_FALLBACK",
                "ticker": etf_ticker,
                "target_weight": round(w, 6),
                "target_notional_krw": round(notional_krw),
                "reason": "etf_preferred" if (spec and prefer_return_stack_etf) else ("missing_spec" if spec is None else "missing_price"),
            })
            continue

        fx = float(usdkrw) if spec.currency == "USD" else 1.0
        contract_notional_krw = px * spec.multiplier * fx
        if contract_notional_krw <= 0.0:
            continue

        # Round toward zero for conservative margin/leverage compliance
        signed_contracts = int(math.trunc(notional_krw / contract_notional_krw))
        if signed_contracts == 0:
            etf_residuals.append({
                "sleeve_key": sleeve_key,
                "vehicle": "CASH_ETF_ODD_LOT",
                "ticker": spec.fallback_etf or sleeve_key,
                "target_weight": round(w, 6),
                "target_notional_krw": round(notional_krw),
                "reason": "below_1_contract",
            })
            continue

        executed_notional_krw = signed_contracts * contract_notional_krw
        residual_krw = notional_krw - executed_notional_krw
        init_margin_krw = abs(executed_notional_krw) * spec.initial_margin_pct
        maint_margin_krw = abs(executed_notional_krw) * spec.maint_margin_pct
        total_init_margin_krw += init_margin_krw
        futures_gross_weight += abs(executed_notional_krw) / float(nav_krw)
        weighted_roll_bps += (abs(executed_notional_krw) / float(nav_krw)) * spec.annual_roll_bps
        sched = select_front_contract(spec, as_of)

        orders.append({
            "mode": "SHADOW_ONLY",
            "sleeve_key": sleeve_key,
            "vehicle": "FUTURES",
            "exchange": spec.exchange,
            "contract_code": sched["contract_code"],
            "side": "BUY" if signed_contracts > 0 else "SELL",
            "contracts": abs(signed_contracts),
            "signed_contracts": signed_contracts,
            "currency": spec.currency,
            "contract_notional_krw": round(contract_notional_krw),
            "executed_notional_krw": round(executed_notional_krw),
            "residual_krw": round(residual_krw),
            "initial_margin_krw": round(init_margin_krw),
            "maintenance_margin_krw": round(maint_margin_krw),
            "expiry_date": sched["expiry_date"],
            "roll_date": sched["roll_date"],
            "days_to_roll": sched["days_to_roll"],
            "roll_required": sched["roll_required"],
            "est_rt_fee_bps": spec.round_trip_fee_bps,
            "est_annual_roll_bps": spec.annual_roll_bps,
        })
        if abs(residual_krw) >= 0.01 * float(nav_krw):
            etf_residuals.append({
                "sleeve_key": sleeve_key,
                "vehicle": "CASH_ETF_RESIDUAL",
                "ticker": spec.fallback_etf or sleeve_key,
                "target_weight": round(residual_krw / float(nav_krw), 6),
                "target_notional_krw": round(residual_krw),
                "reason": "sub_contract_residual",
            })

    required_collateral_krw = total_init_margin_krw * float(margin_buffer_mult)
    collateral_ok = required_collateral_krw <= float(nav_krw)
    free_cd91_collateral_krw = max(0.0, float(nav_krw) - total_init_margin_krw)

    # Annualized drag comparison (conservative):
    # - Cash-ETF leverage > 1.0x pays cash_margin_spread_bps on borrowed slice (gross - 1.0)
    # - Futures stack pays repo_spread_bps on excess exposure + contract roll_bps on futures gross
    levered_slice = max(0.0, total_gross_weight - 1.0)
    est_cash_margin_drag_bps = levered_slice * float(cash_margin_spread_bps)
    est_futures_drag_bps = max(0.0, futures_gross_weight - 1.0) * float(repo_spread_bps) + weighted_roll_bps
    est_collateral_yield_krw = free_cd91_collateral_krw * max(0.0, float(collateral_yield_krw_pct)) / 100.0

    return {
        "mode": "SHADOW_ONLY",
        "live_orders_submitted": 0,
        "as_of_date": as_of.isoformat(),
        "nav_krw": round(float(nav_krw)),
        "total_gross_weight": round(total_gross_weight, 4),
        "futures_gross_weight": round(futures_gross_weight, 4),
        "total_initial_margin_krw": round(total_init_margin_krw),
        "required_collateral_krw": round(required_collateral_krw),
        "margin_buffer_mult": float(margin_buffer_mult),
        "collateral_ok": bool(collateral_ok),
        "free_cd91_collateral_krw": round(free_cd91_collateral_krw),
        "est_annual_cd91_collateral_yield_krw": round(est_collateral_yield_krw),
        "est_cash_margin_drag_bps_yr": round(est_cash_margin_drag_bps, 2),
        "est_futures_stack_drag_bps_yr": round(est_futures_drag_bps, 2),
        "est_annual_drag_savings_bps": round(est_cash_margin_drag_bps - est_futures_drag_bps, 2),
        "futures_orders": orders,
        "etf_residuals": etf_residuals,
    }
