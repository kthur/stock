"""
src/risk/asset_location_tax_optimizer.py — Korean Tax-Aware Rebalancer, Gain Harvesting & Asset Location.

Pure Layer 6 (`risk`) module modeling South Korean retail investor taxation cleanly:
  - Overseas direct stocks/ETFs (`GENERAL_OVERSEAS`): 22% capital gains tax above 2,500,000 KRW/yr
    basic deduction; **NO multi-year loss carryforward** (same-year gain/loss netting only!).
  - Domestic-listed overseas ETFs (`GENERAL_DOMESTIC_ETF`): 15.4% dividend/distribution tax on
    gains/distributions (subject to financial income comprehensive tax threshold note).
  - ISA (`ISA`, 3-year rollover): 2,000,000 KRW tax-free (4,000,000 KRW low-income) per cycle,
    9.9% separate tax on excess, 20,000,000 KRW/yr contribution cap.
  - Pension/IRP (`IRP_PENSION`): 9,000,000 KRW/yr tax-credit cap, deferred low-rate exit tax
    (3.3–5.5%; default 4.4% conservative midpoint, contribution tax credit omitted for conservatism).

Fixes Exp 5 confounds by exposing:
  1. `plan_annual_gain_harvesting` — harvests up to unused 2.5M KRW exemption for free basis step-up.
  2. `plan_same_year_tlh` — caps harvested losses strictly at `max(0, ytd_realized_gain - exemption)`
     so investors never pay switching friction for useless losses that expire on Dec 31 in Korea.
  3. `optimize_asset_location` — assigns sleeves by annual taxable drag inside ISA/IRP caps first.
  4. `simulate_after_tax_rebalanced_book` — supports BOTH drift-free annual rebalancing and realistic
     wrapper-isolated balances with explicit contribution caps and terminal liquidation taxes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Tuple

OVERSEAS_EXEMPTION_KRW: float = 2_500_000.0
OVERSEAS_TAX_RATE: float = 0.22
DOMESTIC_ETF_TAX_RATE: float = 0.154
ISA_TAX_FREE_KRW: float = 2_000_000.0
ISA_EXCESS_TAX_RATE: float = 0.099
ISA_ANNUAL_CONTRIB_CAP_KRW: float = 20_000_000.0
ISA_LIFETIME_CONTRIB_CAP_KRW: float = 100_000_000.0
IRP_ANNUAL_CONTRIB_CAP_KRW: float = 9_000_000.0
IRP_LIFETIME_CONTRIB_CAP_KRW: float = 90_000_000.0  # 10yr * 9M/yr tax-credit basis
IRP_EXIT_TAX_RATE: float = 0.044
IRP_MAX_RISKY_SHARE: float = 0.70


@dataclass
class TaxLotEntry:
    lot_id: str
    symbol: str
    account_type: str  # GENERAL_OVERSEAS | GENERAL_DOMESTIC_ETF | ISA | IRP_PENSION
    quantity: float
    cost_basis_krw_per_share: float
    current_price_krw: float
    acquired_date: str

    @property
    def market_value_krw(self) -> float:
        return self.quantity * self.current_price_krw

    @property
    def unrealized_gain_krw(self) -> float:
        return self.quantity * (self.current_price_krw - self.cost_basis_krw_per_share)


@dataclass(frozen=True)
class SleeveTaxProfile:
    sleeve_id: str
    target_weight: float
    expected_annual_return: float
    expected_realization_ratio: float  # fraction of positive gain realized yearly if in general acct
    expected_dividend_yield: float = 0.0
    prefers_direct_us: bool = False
    irp_eligible: bool = True


@dataclass
class AccountAllocationPlan:
    sleeve_to_account_krw: Dict[str, Dict[str, float]] = field(default_factory=dict)
    account_totals_krw: Dict[str, float] = field(default_factory=dict)
    estimated_annual_tax_saved_krw: float = 0.0
    rationale: List[str] = field(default_factory=list)


def plan_annual_gain_harvesting(
    lots: List[TaxLotEntry],
    *,
    ytd_realized_gain_krw: float,
    exemption_krw: float = OVERSEAS_EXEMPTION_KRW,
    tax_rate: float = OVERSEAS_TAX_RATE,
    round_trip_cost_bps: float = 16.0,
) -> List[Dict[str, float | str]]:
    """Select unrealized-gain lots in `GENERAL_OVERSEAS` to realize free basis step-up up to 2.5M KRW.

    Only executes when `tax_rate * harvested_gain > round_trip_cost_dec * notional`.
    """
    rem_exempt = max(0.0, float(exemption_krw) - float(ytd_realized_gain_krw))
    if rem_exempt <= 1.0:
        return []
    rt_dec = max(0.0, float(round_trip_cost_bps)) / 10_000.0
    candidates = [
        lot for lot in lots
        if lot.account_type == "GENERAL_OVERSEAS" and lot.quantity > 0.0 and lot.unrealized_gain_krw > 0.0
    ]
    # Prefer highest gain-to-notional ratio (maximum tax-free basis step-up per KRW of trading friction!)
    candidates.sort(
        key=lambda lot: lot.unrealized_gain_krw / max(1.0, lot.market_value_krw),
        reverse=True,
    )
    orders: List[Dict[str, float | str]] = []
    for lot in candidates:
        if rem_exempt <= 1.0:
            break
        gain_per_share = lot.current_price_krw - lot.cost_basis_krw_per_share
        if gain_per_share <= 0.0:
            continue
        max_qty = min(lot.quantity, rem_exempt / gain_per_share)
        harv_gain = max_qty * gain_per_share
        notional = max_qty * lot.current_price_krw
        tax_saved = harv_gain * float(tax_rate)
        fric = notional * rt_dec
        if tax_saved <= fric:
            continue
        orders.append({
            "action": "GAIN_HARVEST_SELL_REBUY",
            "lot_id": lot.lot_id,
            "symbol": lot.symbol,
            "quantity": round(max_qty, 6),
            "notional_krw": round(notional),
            "harvested_gain_krw": round(harv_gain),
            "tax_saved_krw": round(tax_saved),
            "friction_krw": round(fric),
            "net_benefit_krw": round(tax_saved - fric),
        })
        rem_exempt -= harv_gain
    return orders


def plan_same_year_tlh(
    lots: List[TaxLotEntry],
    *,
    ytd_realized_gain_krw: float,
    exemption_krw: float = OVERSEAS_EXEMPTION_KRW,
    tax_rate: float = OVERSEAS_TAX_RATE,
    round_trip_cost_bps: float = 24.0,
) -> List[Dict[str, float | str]]:
    """Select unrealized-loss lots strictly to offset *same-year* taxable gains above 2.5M KRW.

    In South Korean overseas equity taxation, excess capital losses expire on Dec 31 (no multi-year
    carryforward), so harvesting beyond `max(0, ytd_realized_gain_krw - exemption_krw)` is value-destroying.
    """
    taxable_gain = max(0.0, float(ytd_realized_gain_krw) - float(exemption_krw))
    if taxable_gain <= 1.0:
        return []
    rt_dec = max(0.0, float(round_trip_cost_bps)) / 10_000.0
    losers = [
        lot for lot in lots
        if lot.account_type == "GENERAL_OVERSEAS" and lot.quantity > 0.0 and lot.unrealized_gain_krw < 0.0
    ]
    # Highest loss-to-notional ratio first for minimum switching cost per KRW of tax offset
    losers.sort(
        key=lambda lot: abs(lot.unrealized_gain_krw) / max(1.0, lot.market_value_krw),
        reverse=True,
    )
    orders: List[Dict[str, float | str]] = []
    rem_offset = taxable_gain
    for lot in losers:
        if rem_offset <= 1.0:
            break
        loss_per_share = lot.cost_basis_krw_per_share - lot.current_price_krw
        if loss_per_share <= 0.0:
            continue
        max_qty = min(lot.quantity, rem_offset / loss_per_share)
        harv_loss = max_qty * loss_per_share
        notional = max_qty * lot.current_price_krw
        tax_saved = harv_loss * float(tax_rate)
        fric = notional * rt_dec
        if tax_saved <= fric:
            continue
        orders.append({
            "action": "SAME_YEAR_TLH_SWITCH",
            "lot_id": lot.lot_id,
            "symbol": lot.symbol,
            "quantity": round(max_qty, 6),
            "notional_krw": round(notional),
            "harvested_loss_krw": round(harv_loss),
            "tax_saved_krw": round(tax_saved),
            "friction_krw": round(fric),
            "net_benefit_krw": round(tax_saved - fric),
        })
        rem_offset -= harv_loss
    return orders


def optimize_asset_location(
    sleeves: List[SleeveTaxProfile],
    total_capital_krw: float,
    *,
    isa_capacity_krw: float,
    irp_capacity_krw: float,
    general_overseas_rate: float = OVERSEAS_TAX_RATE,
    domestic_etf_rate: float = DOMESTIC_ETF_TAX_RATE,
    isa_effective_rate: float = ISA_EXCESS_TAX_RATE,
    irp_effective_rate: float = IRP_EXIT_TAX_RATE,
) -> AccountAllocationPlan:
    """Assign sleeve KRW budgets to minimize annual expected tax drag under account capacity caps.

    Places highest expected taxable-drag sleeves (high turnover/distribution drag) into IRP -> ISA first,
    leaving direct-US low-tax-drag sleeves (or overflow) in `GENERAL_OVERSEAS` to utilize the 2.5M exemption.
    """
    cap = max(0.0, float(total_capital_krw))
    rem_irp = max(0.0, float(irp_capacity_krw))
    rem_isa = max(0.0, float(isa_capacity_krw))
    w_sum = sum(max(0.0, s.target_weight) for s in sleeves)
    if cap <= 0.0 or w_sum <= 0.0:
        return AccountAllocationPlan()

    def _annual_drag_rate(s: SleeveTaxProfile) -> float:
        ret = max(0.0, s.expected_annual_return)
        div = max(0.0, s.expected_dividend_yield)
        real_r = min(1.0, max(0.0, s.expected_realization_ratio))
        base_rate = general_overseas_rate if s.prefers_direct_us else domestic_etf_rate
        return ret * real_r * base_rate + div * domestic_etf_rate

    # Higher tax-drag sleeves get tax-sheltered capacity first
    ordered = sorted(sleeves, key=_annual_drag_rate, reverse=True)
    alloc: Dict[str, Dict[str, float]] = {}
    acct_totals = {"IRP_PENSION": 0.0, "ISA": 0.0, "GENERAL_OVERSEAS": 0.0, "GENERAL_DOMESTIC_ETF": 0.0}
    tax_saved = 0.0
    notes: List[str] = []

    for s in ordered:
        amt = cap * (max(0.0, s.target_weight) / w_sum)
        rem = amt
        slot: Dict[str, float] = {}
        gen_drag = _annual_drag_rate(s)

        if s.irp_eligible and rem_irp > 0.0 and rem > 0.0:
            take = min(rem, rem_irp)
            slot["IRP_PENSION"] = round(take)
            acct_totals["IRP_PENSION"] += take
            rem_irp -= take
            rem -= take
            tax_saved += take * max(0.0, gen_drag - max(0.0, s.expected_annual_return) * irp_effective_rate * 0.25)
            notes.append(f"{s.sleeve_id}: {take:,.0f} KRW -> IRP_PENSION (highest drag shelter)")

        if rem_isa > 0.0 and rem > 0.0:
            take = min(rem, rem_isa)
            slot["ISA"] = round(take)
            acct_totals["ISA"] += take
            rem_isa -= take
            rem -= take
            tax_saved += take * max(0.0, gen_drag - max(0.0, s.expected_annual_return) * isa_effective_rate * 0.50)
            notes.append(f"{s.sleeve_id}: {take:,.0f} KRW -> ISA (3y rollover 9.9%)")

        if rem > 0.0:
            dest = "GENERAL_OVERSEAS" if s.prefers_direct_us else "GENERAL_DOMESTIC_ETF"
            slot[dest] = round(rem)
            acct_totals[dest] += rem
            notes.append(f"{s.sleeve_id}: {rem:,.0f} KRW -> {dest}")
        alloc[s.sleeve_id] = slot

    return AccountAllocationPlan(
        sleeve_to_account_krw=alloc,
        account_totals_krw={k: round(v) for k, v in acct_totals.items()},
        estimated_annual_tax_saved_krw=round(tax_saved),
        rationale=notes,
    )


def simulate_after_tax_portfolio(
    sleeve_annual_returns: Mapping[str, List[float]],
    target_weights: Mapping[str, float],
    *,
    initial_capital_krw: float = 100_000_000.0,
    mode: str = "GENERAL_NAIVE",
    realization_ratio: float = 0.65,
    annual_rebalance_weights: bool = True,
    rebal_cost_bps_rt: float = 15.0,
    gain_harvest_bps_rt: float = 16.0,
    tlh_cost_bps_rt: float = 24.0,
    isa_initial_share: float = 0.40,
    irp_initial_share: float = 0.20,
    enforce_contrib_caps: bool = True,
    asset_location_rule: str = "",
    shelter_priority_sleeves: Tuple[str, ...] = ("sat",),
    irp_risky_sleeves: Tuple[str, ...] = ("sat",),
    shelter_priority_order: Tuple[str, ...] = ("sat", "core", "tsmom"),
    irp_max_risky_share: float = IRP_MAX_RISKY_SHARE,
    mig_lot_selection: str = "pro_rata",
    fair_rebalance_cgt: bool = True,
) -> Dict[str, float | int | str | bool]:
    """Controlled after-tax compounding simulator separating tax alpha from weight drift.

    Modes:
      - `GENERAL_NAIVE`: 22% overseas tax above 2.5M exemption (no deliberate gain harvest / TLH).
      - `GENERAL_GAIN_HARVEST`: adds deliberate 2.5M KRW free basis step-up each year.
      - `GENERAL_GH_PLUS_SAMEYEAR_TLH`: adds same-year loss offset strictly capped at taxable gain.
      - `WRAPPER_CONTROLLED`: places capital into IRP (capped 9M/yr inflow) + ISA (capped 20M/yr inflow,
        3yr settlement 2M free + 9.9%) + General Overseas (GH + same-year TLH), with optional
        `annual_rebalance_weights=True` to isolate pure tax-wrapper alpha from cross-account drift.
        When `asset_location_rule` is `"F_LOC_SAT_FIRST_IRP7030"` or `"F_LOC_SAT_CORE_TSMOM_IRP7030"`
        and `>= 2` sleeves are supplied, tracks distinct per-account sleeve holdings:
          * `"F_LOC_SAT_FIRST_IRP7030"`: places `shelter_priority_sleeves` in IRP <= `irp_max_risky_share`
            and ISA first, spilling remaining weights pro-rata.
          * `"F_LOC_SAT_CORE_TSMOM_IRP7030"`: separates `irp_risky_sleeves` (`("sat",)` so `defensive_keys`
            is never empty) from `shelter_priority_order` (`("sat", "core", "tsmom")`), filling IRP safe
            quota (`core -> tsmom`) and ISA (`sat -> core -> tsmom`) sequentially.
    """
    loc_rule = str(asset_location_rule).strip().upper()
    if loc_rule not in ("", "F_LOC_SAT_FIRST_IRP7030", "F_LOC_SAT_CORE_TSMOM_IRP7030"):
        raise ValueError(f"Unsupported asset_location_rule: {asset_location_rule!r}")
    mig_mode = str(mig_lot_selection).strip().lower()
    if mig_mode not in ("pro_rata", "min_gain_first"):
        raise ValueError(f"Unsupported mig_lot_selection: {mig_lot_selection!r}")
    if isinstance(irp_max_risky_share, bool):
        raise ValueError(f"irp_max_risky_share must be a float in (0.0, 1.0], got {irp_max_risky_share!r}")
    risky_lim = float(irp_max_risky_share)
    if not (math.isfinite(risky_lim) and 0.0 < risky_lim <= 1.0):
        raise ValueError(f"irp_max_risky_share must be in (0.0, 1.0], got {irp_max_risky_share!r}")
    fair_reb_cgt = bool(fair_rebalance_cgt)

    keys = [k for k, w in target_weights.items() if w > 0.0 and k in sleeve_annual_returns]
    if not keys:
        raise ValueError("No overlapping sleeve returns and positive weights.")
    n_years = min(len(sleeve_annual_returns[k]) for k in keys)
    if n_years <= 0:
        raise ValueError("Empty annual return series.")
    w_sum = sum(float(target_weights[k]) for k in keys)
    norm_w = {k: float(target_weights[k]) / w_sum for k in keys}

    # Combine sleeve annual returns under exact annual rebalancing when drift is controlled
    def _port_yr(t: int, cur_w: Dict[str, float]) -> Tuple[float, Dict[str, float]]:
        g = sum(cur_w[k] * float(sleeve_annual_returns[k][t]) for k in keys)
        post = {k: cur_w[k] * (1.0 + float(sleeve_annual_returns[k][t])) for k in keys}
        tot = sum(post.values())
        drifted = {k: (post[k] / tot if tot > 0.0 else norm_w[k]) for k in keys}
        return g, drifted

    tax_paid = 0.0
    fric_paid = 0.0
    gh_used_krw = 0.0
    tlh_used_krw = 0.0
    mode_u = mode.upper().strip()
    use_multi_sleeve_loc = (
        mode_u == "WRAPPER_CONTROLLED"
        and loc_rule in ("F_LOC_SAT_FIRST_IRP7030", "F_LOC_SAT_CORE_TSMOM_IRP7030")
        and len(sleeve_annual_returns) >= 2
        and len(keys) >= 2
    )

    def _scale_sleeve_map(s_map: Dict[str, float], ratio: float) -> None:
        r_safe = max(0.0, float(ratio))
        for k in s_map:
            s_map[k] *= r_safe

    def _harvest_same_year_tlh_from_sleeves(
        s_val: Dict[str, float],
        s_basis: Dict[str, float],
        realized_gain: float,
    ) -> Tuple[float, float]:
        """Harvest genuine unrealized sleeve losses up to `realized_gain - exemption`.

        Returns `(tlh_offset_krw, friction_krw)` and updates `s_val`/`s_basis` in place.
        """
        need = float(realized_gain) - OVERSEAS_EXEMPTION_KRW
        if need <= 1.0:
            return 0.0, 0.0
        cost_rate = float(tlh_cost_bps_rt) / 10_000.0
        losers = [
            (k, s_basis[k] - s_val[k])
            for k in s_val
            if s_val[k] > 0.0 and (s_basis[k] - s_val[k]) > 1.0
        ]
        if not losers:
            return 0.0, 0.0
        # Highest loss-to-value ratio first to minimize switching friction per KRW of tax offset
        losers.sort(key=lambda item: item[1] / max(1.0, s_val[item[0]]), reverse=True)
        tot_offset = 0.0
        tot_cost = 0.0
        rem_need = need
        for k, loss_k in losers:
            if rem_need <= 1.0:
                break
            take_loss = min(rem_need, loss_k)
            notional_k = s_val[k] * (take_loss / max(1e-12, loss_k))
            cost_k = notional_k * cost_rate
            if take_loss * OVERSEAS_TAX_RATE <= cost_k:
                continue
            s_val[k] = max(0.0, s_val[k] - cost_k)
            s_basis[k] = max(0.0, s_basis[k] - take_loss)
            tot_offset += take_loss
            tot_cost += cost_k
            rem_need -= take_loss
        return tot_offset, tot_cost

    def _step_up_sleeve_bases(s_val: Dict[str, float], s_basis: Dict[str, float], delta: float) -> None:
        d = float(delta)
        if d <= 0.0:
            return
        pos_unr = {k: max(0.0, s_val[k] - s_basis[k]) for k in s_val}
        tot_pos = sum(pos_unr.values())
        if tot_pos > 0.0:
            for k, u in pos_unr.items():
                if u > 0.0:
                    s_basis[k] += d * (u / tot_pos)
        else:
            tot_v = sum(max(0.0, v) for v in s_val.values())
            if tot_v > 0.0:
                for k, v in s_val.items():
                    if v > 0.0:
                        s_basis[k] += d * (v / tot_v)

    def _rebalance_sleeve_state(
        s_val: Dict[str, float],
        s_basis: Dict[str, float],
        new_total: float,
        rebal_active: bool,
    ) -> None:
        if new_total <= 0.0:
            for k in s_val:
                s_val[k] = 0.0
                s_basis[k] = 0.0
            return
        if not rebal_active:
            return
        released_basis = 0.0
        sold_cash = 0.0
        for k in s_val:
            tgt = new_total * norm_w[k]
            if s_val[k] > tgt:
                frac = (s_val[k] - tgt) / max(1e-12, s_val[k])
                released_basis += s_basis[k] * frac
                s_basis[k] -= s_basis[k] * frac
                sold_cash += s_val[k] - tgt
                s_val[k] = tgt
        if sold_cash > 0.0:
            deficits = {k: max(0.0, new_total * norm_w[k] - s_val[k]) for k in s_val}
            tot_def = sum(deficits.values())
            if tot_def > 0.0:
                for k, d in deficits.items():
                    if d > 0.0:
                        s_val[k] = new_total * norm_w[k]
                        s_basis[k] += released_basis * (d / tot_def)

    if mode_u in ("GENERAL_NAIVE", "GENERAL_GAIN_HARVEST", "GENERAL_GH_PLUS_SAMEYEAR_TLH"):
        val = float(initial_capital_krw)
        basis = val
        cur_w = dict(norm_w)
        s_val = {k: val * norm_w[k] for k in keys}
        s_basis = {k: val * norm_w[k] for k in keys}
        for t in range(n_years):
            r_yr, drifted = _port_yr(t, cur_w)
            gain_yr = val * r_yr
            for k in keys:
                s_val[k] *= (1.0 + float(sleeve_annual_returns[k][t]))
            val += gain_yr
            if annual_rebalance_weights:
                turn = 0.5 * sum(abs(drifted[k] - norm_w[k]) for k in keys)
                reb_mult = turn * 2.0 * (float(rebal_cost_bps_rt) / 10_000.0)
                rc = val * reb_mult
                val -= rc
                _scale_sleeve_map(s_val, 1.0 - reb_mult)
                fric_paid += rc
                cur_w = dict(norm_w)
            else:
                cur_w = drifted

            unreal = val - basis
            realized = min(max(0.0, unreal), max(0.0, gain_yr) * float(realization_ratio))
            tlh_offset = 0.0
            if mode_u == "GENERAL_GH_PLUS_SAMEYEAR_TLH" and realized > OVERSEAS_EXEMPTION_KRW:
                tlh_offset, tlh_cost = _harvest_same_year_tlh_from_sleeves(s_val, s_basis, realized)
                if tlh_offset > 0.0:
                    val = max(0.0, val - tlh_cost)
                    basis = max(0.0, basis - tlh_offset)
                    fric_paid += tlh_cost
                    tlh_used_krw += tlh_offset

            if realized > 0.0:
                taxable = max(0.0, realized - tlh_offset - OVERSEAS_EXEMPTION_KRW)
                tax_yr = taxable * OVERSEAS_TAX_RATE
                val_before_tax = val
                val -= tax_yr
                if val_before_tax > 0.0:
                    _scale_sleeve_map(s_val, val / val_before_tax)
                tax_paid += tax_yr
                step_real = max(0.0, realized - tax_yr)
                basis += step_real
                _step_up_sleeve_bases(s_val, s_basis, step_real)

            if mode_u in ("GENERAL_GAIN_HARVEST", "GENERAL_GH_PLUS_SAMEYEAR_TLH"):
                rem_ex = max(0.0, OVERSEAS_EXEMPTION_KRW - realized)
                rem_unr = max(0.0, val - basis)
                if rem_ex > 0.0 and rem_unr > 0.0:
                    step = min(rem_ex, rem_unr)
                    # Estimate notional needed as step / gain_ratio (~min 25% gain margin assumed)
                    notional_est = min(val, step / max(0.20, min(0.95, rem_unr / max(1.0, val))))
                    cost = notional_est * (float(gain_harvest_bps_rt) / 10_000.0)
                    if step * OVERSEAS_TAX_RATE > cost:
                        val_before_gh = val
                        val -= cost
                        if val_before_gh > 0.0:
                            _scale_sleeve_map(s_val, val / val_before_gh)
                        fric_paid += cost
                        basis += step
                        _step_up_sleeve_bases(s_val, s_basis, step)
                        gh_used_krw += step

            _rebalance_sleeve_state(s_val, s_basis, val, annual_rebalance_weights)

        resid_tax = max(0.0, (val - basis) - OVERSEAS_EXEMPTION_KRW) * OVERSEAS_TAX_RATE
        tax_paid += resid_tax
        end_val = val - resid_tax
    elif mode_u == "WRAPPER_CONTROLLED" and use_multi_sleeve_loc:
        cap = float(initial_capital_krw)
        if enforce_contrib_caps:
            irp_val = min(cap * float(irp_initial_share), IRP_ANNUAL_CONTRIB_CAP_KRW)
            isa_val = min(cap * float(isa_initial_share), ISA_ANNUAL_CONTRIB_CAP_KRW)
            isa_cum_contrib = isa_val
            irp_cum_years = 1
        else:
            irp_val = cap * float(irp_initial_share)
            isa_val = cap * float(isa_initial_share)
            isa_cum_contrib = isa_val
            irp_cum_years = 1
        gen_val = max(0.0, cap - irp_val - isa_val)
        gen_basis = gen_val
        isa_basis = isa_val

        if loc_rule == "F_LOC_SAT_FIRST_IRP7030":
            p_raw = [str(s).strip() for s in shelter_priority_sleeves]
            p_set = set(p_raw)
            priority_keys = [k for k in keys if k in p_set]
            if not priority_keys:
                p_low = {s.lower() for s in p_raw}
                priority_keys = [k for k in keys if k.lower() in p_low]
            defensive_keys = [k for k in keys if k not in priority_keys]
            ordered_keys = list(keys)
            ordered_def_keys = list(defensive_keys)
        else:
            r_set = {str(s).strip().lower() for s in irp_risky_sleeves}
            priority_keys = [k for k in keys if k.lower() in r_set]
            defensive_keys = [k for k in keys if k not in priority_keys]
            ord_raw = [str(s).strip().lower() for s in shelter_priority_order]
            ordered_keys = [k for ok in ord_raw for k in keys if k.lower() == ok]
            for k in keys:
                if k not in ordered_keys:
                    ordered_keys.append(k)
            ordered_def_keys = [k for k in ordered_keys if k in defensive_keys]

        def _loc_targets(
            irp_t: float, isa_t: float, gen_t: float
        ) -> Tuple[Dict[str, float], Dict[str, float], Dict[str, float], float]:
            tot_t = max(0.0, irp_t) + max(0.0, isa_t) + max(0.0, gen_t)
            if tot_t <= 0.0:
                z = {k: 0.0 for k in keys}
                return dict(z), dict(z), dict(z), 0.0
            desired_tot = {k: tot_t * norm_w[k] for k in keys}

            if loc_rule == "F_LOC_SAT_FIRST_IRP7030":
                # (a) IRP: fill risky shelter_priority_sleeves up to irp_t * risky_lim, rest to defensive
                irp_alloc = {k: 0.0 for k in keys}
                des_pri_sum = sum(desired_tot[k] for k in priority_keys)
                irp_pri_take = min(des_pri_sum, max(0.0, irp_t) * risky_lim)
                if des_pri_sum > 0.0 and irp_pri_take > 0.0:
                    for k in priority_keys:
                        irp_alloc[k] = irp_pri_take * (desired_tot[k] / des_pri_sum)
                irp_safe_rem = max(0.0, max(0.0, irp_t) - sum(irp_alloc[k] for k in priority_keys))
                des_def_sum = sum(desired_tot[k] for k in defensive_keys)
                irp_cash_rem = 0.0
                if irp_safe_rem > 0.0:
                    if des_def_sum > 0.0:
                        for k in defensive_keys:
                            irp_alloc[k] = irp_safe_rem * (desired_tot[k] / des_def_sum)
                    else:
                        irp_cash_rem = irp_safe_rem

                # (b) ISA: fill remaining unsatisfied priority demand first, then residual defensive demand
                isa_alloc = {k: 0.0 for k in keys}
                rem_pri = {k: max(0.0, desired_tot[k] - irp_alloc[k]) for k in priority_keys}
                rem_pri_sum = sum(rem_pri.values())
                isa_pri_take = min(max(0.0, isa_t), rem_pri_sum)
                if rem_pri_sum > 0.0 and isa_pri_take > 0.0:
                    for k in priority_keys:
                        isa_alloc[k] = isa_pri_take * (rem_pri[k] / rem_pri_sum)
                isa_rem = max(0.0, max(0.0, isa_t) - sum(isa_alloc[k] for k in priority_keys))
                if isa_rem > 0.0:
                    rem_def = {k: max(0.0, desired_tot[k] - irp_alloc[k]) for k in defensive_keys}
                    rem_def_sum = sum(rem_def.values())
                    if rem_def_sum > 1e-12:
                        for k in defensive_keys:
                            isa_alloc[k] = isa_rem * (rem_def[k] / rem_def_sum)
                    else:
                        w_def_sum = sum(norm_w[k] for k in defensive_keys)
                        if w_def_sum > 0.0:
                            for k in defensive_keys:
                                isa_alloc[k] = isa_rem * (norm_w[k] / w_def_sum)
                        else:
                            for k in keys:
                                isa_alloc[k] += isa_rem * norm_w[k]
            else:
                # F_LOC_SAT_CORE_TSMOM_IRP7030:
                # Separate irp_risky_sleeves=("sat",) from shelter_priority_order=("sat","core","tsmom");
                # fill IRP safe quota (core -> tsmom) and ISA (sat -> core -> tsmom) sequentially.
                irp_alloc = {k: 0.0 for k in keys}
                des_pri_sum = sum(desired_tot[k] for k in priority_keys)
                irp_pri_take = min(des_pri_sum, max(0.0, irp_t) * risky_lim)
                if des_pri_sum > 0.0 and irp_pri_take > 0.0:
                    for k in priority_keys:
                        irp_alloc[k] = irp_pri_take * (desired_tot[k] / des_pri_sum)
                irp_safe_rem = max(0.0, max(0.0, irp_t) - sum(irp_alloc[k] for k in priority_keys))
                irp_cash_rem = 0.0
                if irp_safe_rem > 0.0:
                    if ordered_def_keys:
                        rem_safe = irp_safe_rem
                        for k in ordered_def_keys:
                            if rem_safe <= 0.0:
                                break
                            take = min(rem_safe, desired_tot[k])
                            irp_alloc[k] += take
                            rem_safe -= take
                        if rem_safe > 1e-12:
                            w_def_sum = sum(norm_w[k] for k in ordered_def_keys)
                            for k in ordered_def_keys:
                                irp_alloc[k] += rem_safe * (norm_w[k] / max(1e-12, w_def_sum))
                    else:
                        irp_cash_rem = irp_safe_rem

                isa_alloc = {k: 0.0 for k in keys}
                isa_rem = max(0.0, isa_t)
                for k in ordered_keys:
                    if isa_rem <= 0.0:
                        break
                    unsat_k = max(0.0, desired_tot[k] - irp_alloc[k])
                    take = min(isa_rem, unsat_k)
                    isa_alloc[k] += take
                    isa_rem -= take
                if isa_rem > 1e-12:
                    if ordered_def_keys:
                        w_def_sum = sum(norm_w[k] for k in ordered_def_keys)
                        for k in ordered_def_keys:
                            isa_alloc[k] += isa_rem * (norm_w[k] / max(1e-12, w_def_sum))
                    else:
                        for k in keys:
                            isa_alloc[k] += isa_rem * norm_w[k]

            # (c) GENERAL_OVERSEAS: overflow / saturation clamp
            gen_alloc = {k: 0.0 for k in keys}
            if gen_t > 0.0:
                rem_gen = {k: max(0.0, desired_tot[k] - irp_alloc[k] - isa_alloc[k]) for k in keys}
                rem_gen_sum = sum(rem_gen.values())
                if rem_gen_sum > 1e-12:
                    for k in keys:
                        gen_alloc[k] = gen_t * (rem_gen[k] / rem_gen_sum)
                else:
                    for k in keys:
                        gen_alloc[k] = gen_t * norm_w[k]

            return irp_alloc, isa_alloc, gen_alloc, irp_cash_rem

        def _migrate_from_gen(
            amount: float,
            s_val: Dict[str, float],
            s_basis: Dict[str, float],
        ) -> float:
            nonlocal gen_val, gen_basis
            take_tot = min(max(0.0, float(amount)), gen_val)
            if take_tot <= 0.0:
                return 0.0
            if mig_mode == "pro_rata":
                g_pre = gen_val
                b_pre = gen_basis
                gr = max(0.0, (g_pre - b_pre) / max(1.0, g_pre))
                real_mig = take_tot * gr
                gen_val = max(0.0, g_pre - take_tot)
                gen_basis = max(0.0, b_pre - take_tot * (1.0 - gr))
                if g_pre > 0.0:
                    _scale_sleeve_map(s_val, gen_val / g_pre)
                if b_pre > 0.0:
                    _scale_sleeve_map(s_basis, gen_basis / b_pre)
                else:
                    _scale_sleeve_map(s_basis, 0.0)
                return real_mig

            # Specific-ID sleeve-level `min_gain_first`: sell lowest gain-ratio sleeves first
            rem = take_tot
            realized_net = 0.0
            sleeves_sorted = sorted(
                [k for k in keys if s_val[k] > 1e-12],
                key=lambda k: ((s_val[k] - s_basis[k]) / max(1e-12, s_val[k]), k),
            )
            for k in sleeves_sorted:
                if rem <= 1e-12:
                    break
                avail = s_val[k]
                sell_k = min(rem, avail)
                frac = sell_k / max(1e-12, avail)
                basis_removed = s_basis[k] * frac
                realized_net += sell_k - basis_removed
                s_val[k] = max(0.0, avail - sell_k)
                s_basis[k] = max(0.0, s_basis[k] - basis_removed)
                rem -= sell_k
            gen_val = sum(s_val.values())
            gen_basis = sum(s_basis.values())
            return realized_net

        def _rebalance_gen_to_target(
            s_val: Dict[str, float],
            s_basis: Dict[str, float],
            tgt_val: Dict[str, float],
            *,
            fair_cgt: bool = False,
        ) -> float:
            nonlocal gen_basis
            if not fair_cgt:
                released_basis = 0.0
                sold_cash = 0.0
                for k in keys:
                    tgt = tgt_val[k]
                    if s_val[k] > tgt:
                        frac = (s_val[k] - tgt) / max(1e-12, s_val[k])
                        released_basis += s_basis[k] * frac
                        s_basis[k] -= s_basis[k] * frac
                        sold_cash += s_val[k] - tgt
                        s_val[k] = tgt
                if sold_cash > 0.0:
                    deficits = {k: max(0.0, tgt_val[k] - s_val[k]) for k in keys}
                    tot_def = sum(deficits.values())
                    if tot_def > 0.0:
                        for k, d in deficits.items():
                            if d > 0.0:
                                s_val[k] = tgt_val[k]
                                s_basis[k] += released_basis * (d / tot_def)
                for k in keys:
                    s_val[k] = tgt_val[k]
                return 0.0

            # Fair CGT accounting: forced sales realize sleeve-level gain/loss, purchases take market basis
            realized_reb = 0.0
            sold_cash = 0.0
            for k in keys:
                tgt = tgt_val[k]
                if s_val[k] > tgt:
                    sold_amt = s_val[k] - tgt
                    gain_ratio_k = (s_val[k] - s_basis[k]) / max(1e-12, s_val[k])
                    basis_removed = sold_amt * (1.0 - gain_ratio_k)
                    realized_reb += sold_amt * gain_ratio_k
                    s_basis[k] = max(0.0, s_basis[k] - basis_removed)
                    s_val[k] = tgt
                    sold_cash += sold_amt
            if sold_cash > 0.0:
                deficits = {k: max(0.0, tgt_val[k] - s_val[k]) for k in keys}
                tot_def = sum(deficits.values())
                if tot_def > 0.0:
                    scale_buy = sold_cash / tot_def
                    for k, d in deficits.items():
                        if d > 0.0:
                            bought = d * scale_buy
                            s_val[k] = tgt_val[k]
                            s_basis[k] += bought
            for k in keys:
                s_val[k] = tgt_val[k]
            gen_basis = sum(s_basis.values())
            return realized_reb

        irp_s_val, isa_s_val, gen_s_val, irp_cash = _loc_targets(irp_val, isa_val, gen_val)
        gen_s_basis = dict(gen_s_val)

        for t in range(n_years):
            mig_irp = 0.0
            mig_isa = 0.0
            irp_val_pre_mig = irp_val
            isa_val_pre_mig = isa_val
            extra_realized_mig = 0.0
            extra_realized_reb = 0.0
            if enforce_contrib_caps and t > 0 and gen_val > 0.0:
                if mig_mode == "pro_rata" and loc_rule == "F_LOC_SAT_FIRST_IRP7030" and not fair_reb_cgt:
                    gen_val_pre_mig = gen_val
                    gen_basis_pre_mig = gen_basis
                    if irp_cum_years < 10:
                        mig_irp = min(gen_val, IRP_ANNUAL_CONTRIB_CAP_KRW)
                        gr = max(0.0, (gen_val - gen_basis) / max(1.0, gen_val))
                        extra_realized_mig += mig_irp * gr
                        gen_val -= mig_irp
                        gen_basis = max(0.0, gen_basis - mig_irp * (1.0 - gr))
                        irp_val += mig_irp
                        irp_cum_years += 1
                    isa_room = max(0.0, min(ISA_ANNUAL_CONTRIB_CAP_KRW, ISA_LIFETIME_CONTRIB_CAP_KRW - isa_cum_contrib))
                    if isa_room > 0.0 and gen_val > 0.0:
                        mig_isa = min(gen_val, isa_room)
                        gr2 = max(0.0, (gen_val - gen_basis) / max(1.0, gen_val))
                        extra_realized_mig += mig_isa * gr2
                        gen_val -= mig_isa
                        gen_basis = max(0.0, gen_basis - mig_isa * (1.0 - gr2))
                        isa_val += mig_isa
                        isa_basis += mig_isa
                        isa_cum_contrib += mig_isa
                    if gen_val_pre_mig > 0.0:
                        _scale_sleeve_map(gen_s_val, gen_val / gen_val_pre_mig)
                    if gen_basis_pre_mig > 0.0:
                        _scale_sleeve_map(gen_s_basis, gen_basis / gen_basis_pre_mig)
                    elif gen_basis == 0.0:
                        _scale_sleeve_map(gen_s_basis, 0.0)
                else:
                    if irp_cum_years < 10:
                        mig_irp = min(gen_val, IRP_ANNUAL_CONTRIB_CAP_KRW)
                        extra_realized_mig += _migrate_from_gen(mig_irp, gen_s_val, gen_s_basis)
                        irp_val += mig_irp
                        irp_cum_years += 1
                    isa_room = max(0.0, min(ISA_ANNUAL_CONTRIB_CAP_KRW, ISA_LIFETIME_CONTRIB_CAP_KRW - isa_cum_contrib))
                    if isa_room > 0.0 and gen_val > 0.0:
                        mig_isa = min(gen_val, isa_room)
                        extra_realized_mig += _migrate_from_gen(mig_isa, gen_s_val, gen_s_basis)
                        isa_val += mig_isa
                        isa_basis += mig_isa
                        isa_cum_contrib += mig_isa

            if t > 0:
                irp_tgt, isa_tgt, gen_tgt, irp_cash_tgt = _loc_targets(irp_val, isa_val, gen_val)

                # IRP start-of-year rebalance (when annual_rebalance_weights or migrating) or risky-cap clamp
                if annual_rebalance_weights or mig_irp > 0.0:
                    if irp_val_pre_mig > 0.0 and irp_val > 0.0:
                        w_pre = {k: irp_s_val[k] / irp_val_pre_mig for k in keys}
                        w_post = {k: irp_tgt[k] / irp_val for k in keys}
                        w_c_pre = irp_cash / irp_val_pre_mig
                        w_c_post = irp_cash_tgt / irp_val
                        turn_irp = 0.5 * (sum(abs(w_pre[k] - w_post[k]) for k in keys) + abs(w_c_pre - w_c_post))
                        reb_irp = turn_irp * 2.0 * (float(rebal_cost_bps_rt) / 10_000.0)
                        rc_irp = irp_val * reb_irp
                        irp_val = max(0.0, irp_val - rc_irp)
                        fric_paid += rc_irp
                        irp_s_val = {k: irp_tgt[k] * (1.0 - reb_irp) for k in keys}
                        irp_cash = irp_cash_tgt * (1.0 - reb_irp)
                    else:
                        irp_s_val = dict(irp_tgt)
                        irp_cash = irp_cash_tgt
                elif irp_val > 0.0:
                    irp_risky_val = sum(irp_s_val[k] for k in priority_keys)
                    if irp_risky_val > irp_val * risky_lim + 1e-9:
                        w_pre = {k: irp_s_val[k] / irp_val for k in keys}
                        w_c_pre = irp_cash / irp_val
                        target_risky = irp_val * risky_lim
                        excess_risky = irp_risky_val - target_risky
                        irp_capped = dict(irp_s_val)
                        scale_r = target_risky / max(1e-12, irp_risky_val)
                        for k in priority_keys:
                            irp_capped[k] = irp_s_val[k] * scale_r
                        irp_cash_cap = irp_cash
                        def_cur_sum = sum(irp_s_val[k] for k in defensive_keys)
                        if def_cur_sum > 0.0:
                            for k in defensive_keys:
                                irp_capped[k] += excess_risky * (irp_s_val[k] / def_cur_sum)
                        elif defensive_keys:
                            w_def_sum = sum(norm_w[k] for k in defensive_keys)
                            for k in defensive_keys:
                                irp_capped[k] += excess_risky * (norm_w[k] / max(1e-12, w_def_sum))
                        else:
                            irp_cash_cap += excess_risky
                        w_post = {k: irp_capped[k] / irp_val for k in keys}
                        w_c_post = irp_cash_cap / irp_val
                        turn_irp = 0.5 * (sum(abs(w_pre[k] - w_post[k]) for k in keys) + abs(w_c_pre - w_c_post))
                        reb_irp = turn_irp * 2.0 * (float(rebal_cost_bps_rt) / 10_000.0)
                        rc_irp = irp_val * reb_irp
                        irp_val = max(0.0, irp_val - rc_irp)
                        fric_paid += rc_irp
                        irp_s_val = {k: irp_capped[k] * (1.0 - reb_irp) for k in keys}
                        irp_cash = irp_cash_cap * (1.0 - reb_irp)

                # ISA start-of-year rebalance (when annual_rebalance_weights or migrating)
                if annual_rebalance_weights or mig_isa > 0.0:
                    if isa_val_pre_mig > 0.0 and isa_val > 0.0:
                        w_pre = {k: isa_s_val[k] / isa_val_pre_mig for k in keys}
                        w_post = {k: isa_tgt[k] / isa_val for k in keys}
                        turn_isa = 0.5 * sum(abs(w_pre[k] - w_post[k]) for k in keys)
                        reb_isa = turn_isa * 2.0 * (float(rebal_cost_bps_rt) / 10_000.0)
                        rc_isa = isa_val * reb_isa
                        isa_val = max(0.0, isa_val - rc_isa)
                        fric_paid += rc_isa
                        isa_s_val = {k: isa_tgt[k] * (1.0 - reb_isa) for k in keys}
                    else:
                        isa_s_val = dict(isa_tgt)

                # GENERAL_OVERSEAS start-of-year rebalance (only when annual_rebalance_weights=True and gen_val > 0)
                if annual_rebalance_weights and gen_val > 0.0:
                    w_pre = {k: gen_s_val[k] / gen_val for k in keys}
                    w_post = {k: gen_tgt[k] / gen_val for k in keys}
                    turn_gen = 0.5 * sum(abs(w_pre[k] - w_post[k]) for k in keys)
                    reb_gen = turn_gen * 2.0 * (float(rebal_cost_bps_rt) / 10_000.0)
                    extra_realized_reb = _rebalance_gen_to_target(
                        gen_s_val, gen_s_basis, gen_tgt, fair_cgt=fair_reb_cgt
                    )
                    rc_gen = gen_val * reb_gen
                    gen_val = max(0.0, gen_val - rc_gen)
                    fric_paid += rc_gen
                    _scale_sleeve_map(gen_s_val, 1.0 - reb_gen)

            # Apply year-t returns independently per account's actual sleeve holdings
            gen_start = gen_val
            for k in keys:
                rk = float(sleeve_annual_returns[k][t])
                irp_s_val[k] = max(0.0, irp_s_val[k] * (1.0 + rk))
                isa_s_val[k] = max(0.0, isa_s_val[k] * (1.0 + rk))
                gen_s_val[k] = max(0.0, gen_s_val[k] * (1.0 + rk))
            irp_val = sum(irp_s_val.values()) + irp_cash
            isa_val = sum(isa_s_val.values())
            gen_val = sum(gen_s_val.values())
            gen_gain_yr = gen_val - gen_start

            # ISA 3-year settlement
            if (t + 1) % 3 == 0:
                ig = max(0.0, isa_val - isa_basis)
                itax = max(0.0, ig - ISA_TAX_FREE_KRW) * ISA_EXCESS_TAX_RATE
                isa_val_before = isa_val
                isa_val = max(0.0, isa_val - itax)
                if isa_val_before > 0.0:
                    _scale_sleeve_map(isa_s_val, isa_val / isa_val_before)
                tax_paid += itax
                isa_basis = isa_val

            # General account overseas 22% w/ same-year TLH + gain harvesting
            gen_unr = max(0.0, gen_val - gen_basis)
            gen_real_turnover = min(gen_unr, max(0.0, gen_gain_yr) * float(realization_ratio))
            if fair_reb_cgt:
                gen_real = max(0.0, gen_real_turnover + extra_realized_mig + extra_realized_reb)
            else:
                gen_real = max(0.0, gen_real_turnover + extra_realized_mig)
            gen_tlh_offset = 0.0
            if gen_real > OVERSEAS_EXEMPTION_KRW and gen_val > 0.0:
                gen_tlh_offset, gen_tlh_cost = _harvest_same_year_tlh_from_sleeves(gen_s_val, gen_s_basis, gen_real)
                if gen_tlh_offset > 0.0:
                    gen_val = max(0.0, gen_val - gen_tlh_cost)
                    gen_basis = max(0.0, gen_basis - gen_tlh_offset)
                    fric_paid += gen_tlh_cost
                    tlh_used_krw += gen_tlh_offset
            if gen_real > 0.0:
                gtax = max(0.0, gen_real - gen_tlh_offset - OVERSEAS_EXEMPTION_KRW) * OVERSEAS_TAX_RATE
                gen_unr_post_tlh = max(0.0, gen_val - gen_basis)
                gen_val_before_tax = gen_val
                gen_val = max(0.0, gen_val - gtax)
                if gen_val_before_tax > 0.0:
                    _scale_sleeve_map(gen_s_val, gen_val / gen_val_before_tax)
                tax_paid += gtax
                if fair_reb_cgt:
                    gen_step_real = max(0.0, min(gen_unr_post_tlh, gen_real_turnover - gtax))
                else:
                    gen_step_real = max(0.0, min(gen_unr_post_tlh, gen_real - gtax))
                gen_basis += gen_step_real
                _step_up_sleeve_bases(gen_s_val, gen_s_basis, gen_step_real)
            rem_ex = max(0.0, OVERSEAS_EXEMPTION_KRW - gen_real)
            rem_unr = max(0.0, gen_val - gen_basis)
            if rem_ex > 0.0 and rem_unr > 0.0 and gen_val > 0.0:
                step = min(rem_ex, rem_unr)
                cost = min(gen_val, step / max(0.20, min(0.95, rem_unr / max(1.0, gen_val)))) * (float(gain_harvest_bps_rt) / 10_000.0)
                if step * OVERSEAS_TAX_RATE > cost:
                    gen_val_before_gh = gen_val
                    gen_val -= cost
                    if gen_val_before_gh > 0.0:
                        _scale_sleeve_map(gen_s_val, gen_val / gen_val_before_gh)
                    fric_paid += cost
                    gen_basis += step
                    _step_up_sleeve_bases(gen_s_val, gen_s_basis, step)
                    gh_used_krw += step

        # Terminal liquidation tax
        isa_fin = max(0.0, max(0.0, isa_val - isa_basis) - ISA_TAX_FREE_KRW) * ISA_EXCESS_TAX_RATE
        irp_fin = max(0.0, irp_val) * IRP_EXIT_TAX_RATE
        gen_fin = max(0.0, max(0.0, gen_val - gen_basis) - OVERSEAS_EXEMPTION_KRW) * OVERSEAS_TAX_RATE
        tax_paid += isa_fin + irp_fin + gen_fin
        end_val = (isa_val - isa_fin) + (irp_val - irp_fin) + (gen_val - gen_fin)
    elif mode_u == "WRAPPER_CONTROLLED":
        cap = float(initial_capital_krw)
        # Apply realistic Year-0 funding caps when requested (excess starts in GENERAL_OVERSEAS and migrates yearly)
        if enforce_contrib_caps:
            irp_val = min(cap * float(irp_initial_share), IRP_ANNUAL_CONTRIB_CAP_KRW)
            isa_val = min(cap * float(isa_initial_share), ISA_ANNUAL_CONTRIB_CAP_KRW)
            isa_cum_contrib = isa_val
            irp_cum_years = 1
        else:
            irp_val = cap * float(irp_initial_share)
            isa_val = cap * float(isa_initial_share)
            isa_cum_contrib = isa_val
            irp_cum_years = 1
        gen_val = max(0.0, cap - irp_val - isa_val)
        gen_basis = gen_val
        isa_basis = isa_val
        cur_w = dict(norm_w)
        gen_s_val = {k: gen_val * norm_w[k] for k in keys}
        gen_s_basis = {k: gen_val * norm_w[k] for k in keys}

        for t in range(n_years):
            # Annual migration of General cash into tax-advantaged wrappers within statutory caps
            # (ISA: 20M/yr up to 100M lifetime contrib cap; IRP: 9M/yr tax-credit cap, stop once IRP >= target cap share)
            if enforce_contrib_caps and t > 0:
                if gen_val > 0.0:
                    gen_val_pre_mig = gen_val
                    gen_basis_pre_mig = gen_basis
                    extra_realized_mig = 0.0
                    # Cap total initial-principal share allowed in tax-advantaged wrappers when rebalancing
                    if irp_cum_years < 10:
                        mig_irp = min(gen_val, IRP_ANNUAL_CONTRIB_CAP_KRW)
                        gr = max(0.0, (gen_val - gen_basis) / max(1.0, gen_val))
                        extra_realized_mig += mig_irp * gr
                        gen_val -= mig_irp
                        gen_basis = max(0.0, gen_basis - mig_irp * (1.0 - gr))
                        irp_val += mig_irp
                        irp_cum_years += 1
                    isa_room = max(0.0, min(ISA_ANNUAL_CONTRIB_CAP_KRW, ISA_LIFETIME_CONTRIB_CAP_KRW - isa_cum_contrib))
                    if isa_room > 0.0 and gen_val > 0.0:
                        mig_isa = min(gen_val, isa_room)
                        gr2 = max(0.0, (gen_val - gen_basis) / max(1.0, gen_val))
                        extra_realized_mig += mig_isa * gr2
                        gen_val -= mig_isa
                        gen_basis = max(0.0, gen_basis - mig_isa * (1.0 - gr2))
                        isa_val += mig_isa
                        isa_basis += mig_isa
                        isa_cum_contrib += mig_isa
                    if gen_val_pre_mig > 0.0:
                        _scale_sleeve_map(gen_s_val, gen_val / gen_val_pre_mig)
                    if gen_basis_pre_mig > 0.0:
                        _scale_sleeve_map(gen_s_basis, gen_basis / gen_basis_pre_mig)
                    elif gen_basis == 0.0:
                        _scale_sleeve_map(gen_s_basis, 0.0)
                else:
                    extra_realized_mig = 0.0
            else:
                extra_realized_mig = 0.0

            # Compute sleeve-level returns for this year (rebalanced vs drifted)
            r_yr, drifted = _port_yr(t, cur_w)
            if annual_rebalance_weights:
                turn = 0.5 * sum(abs(drifted[k] - norm_w[k]) for k in keys)
                reb_mult = turn * 2.0 * (float(rebal_cost_bps_rt) / 10_000.0)
                cur_w = dict(norm_w)
            else:
                reb_mult = 0.0
                cur_w = drifted

            for k in keys:
                gen_s_val[k] *= (1.0 + float(sleeve_annual_returns[k][t]))
            irp_pre = irp_val * (1.0 + r_yr)
            isa_pre = isa_val * (1.0 + r_yr)
            gen_pre = gen_val * (1.0 + r_yr)
            rc_yr = (irp_pre + isa_pre + gen_pre) * reb_mult
            irp_val = irp_pre * (1.0 - reb_mult)
            isa_val = isa_pre * (1.0 - reb_mult)
            gen_val = gen_pre * (1.0 - reb_mult)
            _scale_sleeve_map(gen_s_val, 1.0 - reb_mult)
            fric_paid += rc_yr

            # ISA 3-year settlement
            if (t + 1) % 3 == 0:
                ig = max(0.0, isa_val - isa_basis)
                itax = max(0.0, ig - ISA_TAX_FREE_KRW) * ISA_EXCESS_TAX_RATE
                isa_val -= itax
                tax_paid += itax
                isa_basis = isa_val

            # General account overseas 22% w/ same-year TLH + gain harvesting
            gen_unr = max(0.0, gen_val - gen_basis)
            gen_real = min(gen_unr, max(0.0, gen_val * r_yr) * float(realization_ratio)) + extra_realized_mig
            gen_tlh_offset = 0.0
            if gen_real > OVERSEAS_EXEMPTION_KRW:
                gen_tlh_offset, gen_tlh_cost = _harvest_same_year_tlh_from_sleeves(gen_s_val, gen_s_basis, gen_real)
                if gen_tlh_offset > 0.0:
                    gen_val = max(0.0, gen_val - gen_tlh_cost)
                    gen_basis = max(0.0, gen_basis - gen_tlh_offset)
                    fric_paid += gen_tlh_cost
                    tlh_used_krw += gen_tlh_offset
            if gen_real > 0.0:
                gtax = max(0.0, gen_real - gen_tlh_offset - OVERSEAS_EXEMPTION_KRW) * OVERSEAS_TAX_RATE
                gen_unr_post_tlh = max(0.0, gen_val - gen_basis)
                gen_val_before_tax = gen_val
                gen_val = max(0.0, gen_val - gtax)
                if gen_val_before_tax > 0.0:
                    _scale_sleeve_map(gen_s_val, gen_val / gen_val_before_tax)
                tax_paid += gtax
                gen_step_real = max(0.0, min(gen_unr_post_tlh, gen_real - gtax))
                gen_basis += gen_step_real
                _step_up_sleeve_bases(gen_s_val, gen_s_basis, gen_step_real)
            rem_ex = max(0.0, OVERSEAS_EXEMPTION_KRW - gen_real)
            rem_unr = max(0.0, gen_val - gen_basis)
            if rem_ex > 0.0 and rem_unr > 0.0:
                step = min(rem_ex, rem_unr)
                cost = min(gen_val, step / max(0.20, min(0.95, rem_unr / max(1.0, gen_val)))) * (float(gain_harvest_bps_rt) / 10_000.0)
                if step * OVERSEAS_TAX_RATE > cost:
                    gen_val_before_gh = gen_val
                    gen_val -= cost
                    if gen_val_before_gh > 0.0:
                        _scale_sleeve_map(gen_s_val, gen_val / gen_val_before_gh)
                    fric_paid += cost
                    gen_basis += step
                    _step_up_sleeve_bases(gen_s_val, gen_s_basis, step)
                    gh_used_krw += step

            _rebalance_sleeve_state(gen_s_val, gen_s_basis, gen_val, annual_rebalance_weights)

        # Terminal liquidation tax
        isa_fin = max(0.0, max(0.0, isa_val - isa_basis) - ISA_TAX_FREE_KRW) * ISA_EXCESS_TAX_RATE
        irp_fin = max(0.0, irp_val) * IRP_EXIT_TAX_RATE
        gen_fin = max(0.0, max(0.0, gen_val - gen_basis) - OVERSEAS_EXEMPTION_KRW) * OVERSEAS_TAX_RATE
        tax_paid += isa_fin + irp_fin + gen_fin
        end_val = (isa_val - isa_fin) + (irp_val - irp_fin) + (gen_val - gen_fin)
    else:
        raise ValueError(f"Unsupported mode: {mode!r}")

    cagr = (max(1.0, end_val) / float(initial_capital_krw)) ** (1.0 / n_years) - 1.0
    if not math.isfinite(cagr):
        cagr = -1.0
    return {
        "mode": mode_u,
        "years": int(n_years),
        "annual_rebalance_weights": bool(annual_rebalance_weights),
        "enforce_contrib_caps": bool(enforce_contrib_caps),
        "asset_location_rule": loc_rule if use_multi_sleeve_loc else "",
        "mig_lot_selection": mig_mode if use_multi_sleeve_loc else "pro_rata",
        "fair_rebalance_cgt": bool(fair_reb_cgt) if use_multi_sleeve_loc else False,
        "ending_krw": round(end_val),
        "after_tax_cagr_pct": round(cagr * 100.0, 2),
        "total_tax_paid_krw": round(tax_paid),
        "extra_friction_krw": round(fric_paid),
        "gain_harvested_krw": round(gh_used_krw),
        "tlh_harvested_krw": round(tlh_used_krw),
    }


def build_dual_account_location_plan(
    total_capital_krw: float,
    *,
    target_core_weight: float = 0.50,
    target_lf_weight: float = 0.15,
    target_sat_weight: float = 0.35,
    isa_balance_krw: float | None = None,
    irp_balance_krw: float | None = None,
    irp_max_risky_share: float = IRP_MAX_RISKY_SHARE,
    sat_strategy: str = "SLSQP_TAX22_HARD10",
    core_strategy: str = "CORE_BASE_D050",
    cash_sweep_rule: str = "KRW_CD91",
    asset_location_rule: str = "F_LOC_SAT_CORE_TSMOM_IRP7030",
) -> Dict[str, object]:
    """Generate the dual-account placement plan (`F_LOC_SAT_CORE_TSMOM_IRP7030` or legacy `F_LOC_SAT_FIRST_IRP7030`).

    Preserves exact total-portfolio weights (`core / lf_tsmom / sat`):
      1. Places highest-expected-return `SAT` (`SLSQP_TAX22_HARD10`) into `IRP` (capped at legal
         `70%` risky-asset limit; `>= 30%` forced to defensive `CORE`/`LF_TSMOM`) and `ISA` (`100%` risky
         eligible) FIRST, spilling overflow `SAT` into `GENERAL_OVERSEAS` (+ 2.5M gain harvesting).
      2. For `F_LOC_SAT_CORE_TSMOM_IRP7030`: fills `IRP` safe quota and `ISA` sequentially in
         `sat -> core -> tsmom` priority order (shielding `core` before `tsmom`), spilling remaining
         weights into `GENERAL_OVERSEAS`.
      3. For legacy `F_LOC_SAT_FIRST_IRP7030`: splits remaining defensive (`CORE + LF_TSMOM`) pro-rata.
    """
    loc_rule = str(asset_location_rule or "").strip().upper()
    if loc_rule not in ("F_LOC_SAT_CORE_TSMOM_IRP7030", "F_LOC_SAT_FIRST_IRP7030"):
        raise ValueError(f"Unsupported asset_location_rule: {asset_location_rule!r}")

    cap = max(0.0, float(total_capital_krw))
    w_tot = max(1e-12, float(target_core_weight) + float(target_lf_weight) + float(target_sat_weight))
    wc = max(0.0, float(target_core_weight)) / w_tot
    wl = max(0.0, float(target_lf_weight)) / w_tot
    ws = max(0.0, float(target_sat_weight)) / w_tot
    if cap <= 0.0:
        return {"rule": loc_rule, "total_capital_krw": 0, "accounts": {}, "rationale": []}

    eff_irp = min(cap, max(0.0, float(irp_balance_krw) if irp_balance_krw is not None else min(cap * 0.25, IRP_LIFETIME_CONTRIB_CAP_KRW)))
    eff_isa = min(cap - eff_irp, max(0.0, float(isa_balance_krw) if isa_balance_krw is not None else min(cap * 0.40, ISA_LIFETIME_CONTRIB_CAP_KRW)))
    eff_gen = max(0.0, cap - eff_irp - eff_isa)

    desired_sat = cap * ws
    desired_core = cap * wc
    desired_lf = cap * wl
    desired_def = cap * (wc + wl)
    risky_lim = min(1.0, max(0.0, float(irp_max_risky_share)))

    def_split_core = wc / max(1e-12, wc + wl) if (wc + wl) > 0.0 else 0.0
    def_split_lf = 1.0 - def_split_core if (wc + wl) > 0.0 else 0.0

    if loc_rule == "F_LOC_SAT_FIRST_IRP7030":
        # 1. Fill SAT into IRP risky bucket (<=70%) -> ISA (100%) -> GENERAL_OVERSEAS
        irp_sat = min(desired_sat, eff_irp * risky_lim)
        rem_sat = max(0.0, desired_sat - irp_sat)
        isa_sat = min(rem_sat, eff_isa)
        rem_sat = max(0.0, rem_sat - isa_sat)
        gen_sat = min(rem_sat, eff_gen)

        # 2. Fill defensive (CORE + LF_TSMOM) pro-rata into remaining IRP safe quota -> ISA -> GENERAL
        irp_def = max(0.0, eff_irp - irp_sat)
        isa_def = max(0.0, eff_isa - isa_sat)
        gen_def = max(0.0, eff_gen - gen_sat)

        irp_core = irp_def * def_split_core
        irp_lf = irp_def * def_split_lf
        isa_core = isa_def * def_split_core
        isa_lf = isa_def * def_split_lf
        gen_core = gen_def * def_split_core
        gen_lf = gen_def * def_split_lf
    else:
        # F_LOC_SAT_CORE_TSMOM_IRP7030: sequential sat -> core -> tsmom fill in IRP safe quota and ISA
        irp_sat = min(desired_sat, eff_irp * risky_lim)
        irp_safe_rem = max(0.0, eff_irp - irp_sat)
        irp_core = min(irp_safe_rem, desired_core)
        irp_safe_rem2 = max(0.0, irp_safe_rem - irp_core)
        irp_lf = min(irp_safe_rem2, desired_lf)
        irp_extra = max(0.0, irp_safe_rem2 - irp_lf)
        if irp_extra > 1e-9:
            irp_core += irp_extra * def_split_core
            irp_lf += irp_extra * def_split_lf

        rem_sat = max(0.0, desired_sat - irp_sat)
        rem_core = max(0.0, desired_core - irp_core)
        rem_lf = max(0.0, desired_lf - irp_lf)

        isa_sat = min(eff_isa, rem_sat)
        isa_rem = max(0.0, eff_isa - isa_sat)
        isa_core = min(isa_rem, rem_core)
        isa_rem2 = max(0.0, isa_rem - isa_core)
        isa_lf = min(isa_rem2, rem_lf)
        isa_extra = max(0.0, isa_rem2 - isa_lf)
        if isa_extra > 1e-9:
            if (wc + wl) > 0.0:
                isa_core += isa_extra * def_split_core
                isa_lf += isa_extra * def_split_lf
            else:
                isa_sat += isa_extra

        rem_g_sat = max(0.0, desired_sat - irp_sat - isa_sat)
        rem_g_core = max(0.0, desired_core - irp_core - isa_core)
        rem_g_lf = max(0.0, desired_lf - irp_lf - isa_lf)
        rem_g_sum = rem_g_sat + rem_g_core + rem_g_lf
        if rem_g_sum > 1e-12:
            gen_sat = eff_gen * (rem_g_sat / rem_g_sum)
            gen_core = eff_gen * (rem_g_core / rem_g_sum)
            gen_lf = eff_gen * (rem_g_lf / rem_g_sum)
        else:
            gen_sat = eff_gen * ws
            gen_core = eff_gen * wc
            gen_lf = eff_gen * wl

    sat_sheltered_pct = round(100.0 * (irp_sat + isa_sat) / max(1.0, desired_sat), 2) if desired_sat > 0.0 else 0.0
    irp_risky_pct = round(100.0 * irp_sat / max(1.0, eff_irp), 2) if eff_irp > 0.0 else 0.0
    assert irp_risky_pct <= risky_lim * 100.0 + 1e-6

    return {
        "rule": loc_rule,
        "total_capital_krw": round(cap),
        "target_weights": {"core": round(wc, 4), "lf_tsmom": round(wl, 4), "sat": round(ws, 4)},
        "sat_strategy": sat_strategy,
        "core_strategy": core_strategy,
        "cash_sweep_rule": cash_sweep_rule,
        "tax_shelter_total_krw": round(eff_irp + eff_isa),
        "tax_shelter_share_pct": round(100.0 * (eff_irp + eff_isa) / cap, 2),
        "sat_in_tax_shelter_pct": sat_sheltered_pct,
        "irp_risky_pct": irp_risky_pct,
        "irp_legal_max_risky_pct": round(risky_lim * 100.0, 2),
        "desired_defensive_krw": round(desired_def),
        "accounts": {
            "IRP_PENSION": {
                "total_krw": round(eff_irp),
                "sat_krw": round(irp_sat),
                "core_krw": round(irp_core),
                "lf_tsmom_krw": round(irp_lf),
                "strategy_note": f"SAT<={int(risky_lim*100)}% ({sat_strategy}); >=30% safe {core_strategy}",
            },
            "ISA": {
                "total_krw": round(eff_isa),
                "sat_krw": round(isa_sat),
                "core_krw": round(isa_core),
                "lf_tsmom_krw": round(isa_lf),
                "strategy_note": (
                    f"100% risky eligible (sequential sat->core->tsmom, {sat_strategy} first, 3y 2M free + 9.9%)"
                    if loc_rule == "F_LOC_SAT_CORE_TSMOM_IRP7030"
                    else f"100% risky eligible ({sat_strategy} first, 3y 2M free + 9.9%)"
                ),
            },
            "GENERAL_OVERSEAS": {
                "total_krw": round(eff_gen),
                "sat_krw": round(gen_sat),
                "core_krw": round(gen_core),
                "lf_tsmom_krw": round(gen_lf),
                "strategy_note": f"Overflow {sat_strategy} + {core_strategy} + annual 2.5M KRW gain harvesting + {cash_sweep_rule}",
            },
        },
        "rationale": [
            (
                f"Fill IRP risky quota (<= {int(risky_lim*100)}%) and ISA sequentially in sat -> core -> tsmom order: "
                f"{sat_sheltered_pct:.1f}% of SAT sheltered."
                if loc_rule == "F_LOC_SAT_CORE_TSMOM_IRP7030"
                else f"Fill IRP risky quota (<= {int(risky_lim*100)}%) and ISA with SAT ({sat_strategy}) first: {sat_sheltered_pct:.1f}% of SAT sheltered."
            ),
            f"Keep idle cash swept into {cash_sweep_rule} (verified p=1.000, zero added vol).",
            "Use annual 2.5M KRW gain harvesting + same-year TLH strictly on GENERAL_OVERSEAS.",
        ],
    }


FINANCIAL_INCOME_COMPREHENSIVE_THRESHOLD_KRW: float = 20_000_000.0
DEFAULT_OVERSEAS_TLH_SURROGATES: Dict[str, str] = {
    "SPY": "VOO",
    "VOO": "IVV",
    "IVV": "SPY",
    "QQQ": "QQQM",
    "QQQM": "QQQ",
    "IWM": "VTWO",
    "VTWO": "IWM",
    "TLT": "VGLT",
    "VGLT": "TLT",
    "IEF": "VGIT",
    "VGIT": "IEF",
    "SHY": "VGSH",
    "TIP": "SCHP",
    "GLD": "IAU",
    "IAU": "GLD",
    "EFA": "VEA",
    "EEM": "VWO",
}


def select_tax_lots_specific_id(
    lots: List[TaxLotEntry],
    symbol: str,
    sell_quantity: float,
    *,
    method: str = "MIN_TAX",
    account_type: str = "GENERAL_OVERSEAS",
) -> Dict[str, object]:
    """Select lots for a partial/full sale using Specific-ID tax minimization.

    Methods:
      - `MIN_TAX`: sell largest loss-per-share first (highest cost basis first), minimizing realized gain.
      - `FIFO`: earliest `acquired_date` first.
      - `HIGH_COST`: highest `cost_basis_krw_per_share` first.
    Returns exact selected lots, realized gain/loss KRW, shortfall quantity, and updated remaining lots.
    """
    qty_need = max(0.0, float(sell_quantity))
    sym_u = str(symbol).strip().upper()
    method_u = str(method).strip().upper()
    if method_u not in ("MIN_TAX", "FIFO", "HIGH_COST"):
        raise ValueError(f"Unsupported lot selection method: {method!r}")

    eligible = [
        lot for lot in lots
        if lot.symbol.upper() == sym_u and lot.account_type == account_type and lot.quantity > 0.0
    ]
    others = [lot for lot in lots if lot not in eligible]

    if method_u == "FIFO":
        ordered = sorted(eligible, key=lambda x: (x.acquired_date, x.lot_id))
    elif method_u == "HIGH_COST":
        ordered = sorted(eligible, key=lambda x: (-x.cost_basis_krw_per_share, x.acquired_date))
    else:  # MIN_TAX: lowest (price - basis) first == highest basis first
        ordered = sorted(
            eligible,
            key=lambda x: (x.current_price_krw - x.cost_basis_krw_per_share, x.acquired_date),
        )

    selected: List[Dict[str, object]] = []
    remaining: List[TaxLotEntry] = list(others)
    realized_gain = 0.0
    proceeds = 0.0
    qty_sold = 0.0

    for lot in ordered:
        if qty_need <= 1e-12:
            remaining.append(lot)
            continue
        take = min(lot.quantity, qty_need)
        gain = take * (lot.current_price_krw - lot.cost_basis_krw_per_share)
        proc = take * lot.current_price_krw
        selected.append({
            "lot_id": lot.lot_id,
            "symbol": lot.symbol,
            "acquired_date": lot.acquired_date,
            "quantity_sold": round(take, 6),
            "cost_basis_krw_per_share": round(lot.cost_basis_krw_per_share, 2),
            "sale_price_krw": round(lot.current_price_krw, 2),
            "realized_gain_krw": round(gain),
        })
        realized_gain += gain
        proceeds += proc
        qty_sold += take
        qty_need -= take
        leftover = lot.quantity - take
        if leftover > 1e-9:
            remaining.append(
                TaxLotEntry(
                    lot_id=lot.lot_id,
                    symbol=lot.symbol,
                    account_type=lot.account_type,
                    quantity=leftover,
                    cost_basis_krw_per_share=lot.cost_basis_krw_per_share,
                    current_price_krw=lot.current_price_krw,
                    acquired_date=lot.acquired_date,
                )
            )

    return {
        "symbol": sym_u,
        "method": method_u,
        "quantity_sold": round(qty_sold, 6),
        "shortfall_quantity": round(max(0.0, qty_need), 6),
        "proceeds_krw": round(proceeds),
        "realized_gain_krw": round(realized_gain),
        "selected_lots": selected,
        "remaining_lots": remaining,
    }


def plan_overseas_surrogate_tlh(
    lots: List[TaxLotEntry],
    *,
    ytd_realized_gain_krw: float,
    surrogate_map: Mapping[str, str] | None = None,
    exemption_krw: float = OVERSEAS_EXEMPTION_KRW,
    tax_rate: float = OVERSEAS_TAX_RATE,
    round_trip_cost_bps: float = 16.0,
) -> Dict[str, object]:
    """Plan same-year TLH with immediate correlated surrogate swap for Korean overseas accounts.

    Korean overseas capital gains taxation has no US IRC §1091 30-day wash-sale rule, yet excess
    losses expire on Dec 31. Therefore harvests are capped strictly at `max(0, ytd_realized - 2.5M)`.
    """
    smap = {k.upper(): v.upper() for k, v in (surrogate_map or DEFAULT_OVERSEAS_TLH_SURROGATES).items()}
    base_orders = plan_same_year_tlh(
        lots,
        ytd_realized_gain_krw=ytd_realized_gain_krw,
        exemption_krw=exemption_krw,
        tax_rate=tax_rate,
        round_trip_cost_bps=round_trip_cost_bps,
    )
    enriched: List[Dict[str, object]] = []
    tot_loss = 0.0
    tot_tax_saved = 0.0
    tot_fric = 0.0
    for ord_item in base_orders:
        sym = str(ord_item["symbol"]).upper()
        surr = smap.get(sym, sym)
        enriched.append({
            **ord_item,
            "surrogate_buy_symbol": surr,
            "wash_sale_rule_applies": False,
            "reentry_mode": "IMMEDIATE_SURROGATE_SWAP" if surr != sym else "IMMEDIATE_SAME_SYMBOL_REBUY",
        })
        tot_loss += float(ord_item["harvested_loss_krw"])
        tot_tax_saved += float(ord_item["tax_saved_krw"])
        tot_fric += float(ord_item["friction_krw"])

    return {
        "taxable_gain_before_tlh_krw": round(max(0.0, float(ytd_realized_gain_krw) - float(exemption_krw))),
        "harvested_loss_total_krw": round(tot_loss),
        "tax_saved_total_krw": round(tot_tax_saved),
        "friction_total_krw": round(tot_fric),
        "net_tax_alpha_krw": round(tot_tax_saved - tot_fric),
        "orders": enriched,
    }


def check_comprehensive_income_shield(
    projected_general_interest_div_krw: float,
    sleeves: List[SleeveTaxProfile],
    total_capital_krw: float,
    *,
    threshold_krw: float = FINANCIAL_INCOME_COMPREHENSIVE_THRESHOLD_KRW,
    marginal_income_tax_rate: float = 0.385,
) -> Dict[str, object]:
    """Flag Korean financial-income comprehensive tax (`20M KRW`) exposure and rank shelter candidates."""
    base_inc = max(0.0, float(projected_general_interest_div_krw))
    cap = max(0.0, float(total_capital_krw))
    w_sum = sum(max(0.0, s.target_weight) for s in sleeves) or 1.0

    sleeve_yields: List[Dict[str, object]] = []
    added_div_krw = 0.0
    for s in sleeves:
        amt = cap * (max(0.0, s.target_weight) / w_sum)
        yld_krw = amt * max(0.0, float(s.expected_dividend_yield))
        if not s.prefers_direct_us:
            added_div_krw += yld_krw
        sleeve_yields.append({
            "sleeve_id": s.sleeve_id,
            "projected_distribution_krw": round(yld_krw),
            "distribution_yield_pct": round(max(0.0, s.expected_dividend_yield) * 100.0, 2),
            "recommends_shelter_first": bool(s.expected_dividend_yield >= 0.025 or not s.prefers_direct_us),
        })
    sleeve_yields.sort(key=lambda r: float(r["projected_distribution_krw"]), reverse=True)
    total_proj = base_inc + added_div_krw
    excess = max(0.0, total_proj - float(threshold_krw))
    est_surcharge_krw = excess * max(0.0, float(marginal_income_tax_rate) - DOMESTIC_ETF_TAX_RATE)
    return {
        "threshold_krw": round(float(threshold_krw)),
        "projected_taxable_income_krw": round(total_proj),
        "exceeds_threshold": bool(excess > 0.0),
        "excess_krw": round(excess),
        "est_marginal_surcharge_vs_154_krw": round(est_surcharge_krw),
        "shelter_priority": sleeve_yields,
    }


def net_same_currency_rebalance_fx(
    trade_deltas_krw: Mapping[str, float],
    symbol_currency: Mapping[str, str],
    *,
    base_currency: str = "KRW",
    fx_spread_bps_one_way: float = 5.0,
) -> Dict[str, object]:
    """Net sell proceeds against buy notionals per currency to eliminate unnecessary round-trip FX.

    Example: selling `$10M KRW` of `SPY` and buying `$10M KRW` of `QQQ` settles inside USD cash (`$0` FX).
    """
    base_ccy = str(base_currency).strip().upper()
    gross_fx_no_net_krw = 0.0
    net_by_ccy: Dict[str, float] = {}
    gross_by_ccy: Dict[str, float] = {}

    for sym, delta in trade_deltas_krw.items():
        d_val = float(delta)
        if not math.isfinite(d_val) or abs(d_val) <= 1e-6:
            continue
        ccy = str(symbol_currency.get(sym, base_ccy)).strip().upper()
        if ccy == base_ccy:
            continue
        gross_fx_no_net_krw += abs(d_val)
        gross_by_ccy[ccy] = gross_by_ccy.get(ccy, 0.0) + abs(d_val)
        net_by_ccy[ccy] = net_by_ccy.get(ccy, 0.0) + d_val

    net_fx_required_krw = sum(abs(v) for v in net_by_ccy.values())
    saved_fx_notional_krw = max(0.0, gross_fx_no_net_krw - net_fx_required_krw)
    spread_dec = max(0.0, float(fx_spread_bps_one_way)) / 10_000.0
    fx_tickets = [
        {
            "currency": ccy,
            "direction": f"BUY_{ccy}" if net_amt > 0 else f"SELL_{ccy}",
            "net_notional_krw": round(abs(net_amt)),
            "gross_notional_krw": round(gross_by_ccy.get(ccy, 0.0)),
            "internal_netted_krw": round(max(0.0, gross_by_ccy.get(ccy, 0.0) - abs(net_amt))),
        }
        for ccy, net_amt in sorted(net_by_ccy.items())
        if abs(net_amt) > 1.0
    ]
    return {
        "base_currency": base_ccy,
        "gross_fx_without_netting_krw": round(gross_fx_no_net_krw),
        "net_fx_required_krw": round(net_fx_required_krw),
        "fx_notional_saved_krw": round(saved_fx_notional_krw),
        "fx_cost_saved_krw": round(saved_fx_notional_krw * spread_dec),
        "fx_tickets": fx_tickets,
    }


def plan_cash_flow_directed_rebalance(
    current_values_krw: Mapping[str, float],
    target_weights: Mapping[str, float],
    new_cash_krw: float,
    *,
    min_sell_gap_krw: float = 0.0,
    estimated_sell_tax_and_cost_bps: float = 35.0,
) -> Dict[str, object]:
    """Direct incoming cash (contributions, dividends, CD91 yield) into underweight sleeves FIRST.

    Avoids selling appreciated winners (22% tax + STT + slippage) whenever new inflows can close
    the allocation gap. Only flags residual sells if drift exceeds `min_sell_gap_krw`.
    """
    inflow = max(0.0, float(new_cash_krw))
    keys = sorted({str(k) for k in current_values_krw} | {str(k) for k in target_weights})
    w_raw = {k: max(0.0, float(target_weights.get(k, 0.0))) for k in keys}
    w_sum = sum(w_raw.values())
    if not keys or w_sum <= 0.0:
        return {
            "inflow_allocated_krw": 0,
            "buy_orders_krw": {},
            "residual_sell_orders_krw": {},
            "sells_avoided_krw": 0,
            "est_sell_drag_saved_krw": 0,
        }

    norm_w = {k: w_raw[k] / w_sum for k in keys}
    cur_v = {k: max(0.0, float(current_values_krw.get(k, 0.0))) for k in keys}
    post_total = sum(cur_v.values()) + inflow
    targets_krw = {k: post_total * norm_w[k] for k in keys}
    deficits = {k: max(0.0, targets_krw[k] - cur_v[k]) for k in keys}
    total_deficit = sum(deficits.values())

    # Allocate incoming cash strictly proportionally to positive deficits (no sells!)
    buys: Dict[str, float] = {}
    if inflow > 0.0:
        if total_deficit > 0.0:
            scale = min(1.0, inflow / total_deficit)
            for k, d in deficits.items():
                if d > 0.0:
                    buys[k] = round(d * scale)
            rem = inflow - sum(buys.values())
            if rem > 1.0:
                for k, w in norm_w.items():
                    if w > 0.0:
                        buys[k] = round(buys.get(k, 0.0) + rem * w)
        else:
            for k, w in norm_w.items():
                if w > 0.0:
                    buys[k] = round(inflow * w)

    # Naive rebalance (without cash-flow direction) sells all overweights relative to current total
    pre_total = sum(cur_v.values())
    naive_sells = sum(max(0.0, cur_v[k] - pre_total * norm_w[k]) for k in keys)

    # Residual sells strictly after applying inflow buys
    residual_sells: Dict[str, float] = {}
    post_buys = {k: cur_v[k] + buys.get(k, 0.0) for k in keys}
    for k in keys:
        excess = post_buys[k] - targets_krw[k]
        if excess > max(0.0, float(min_sell_gap_krw)) and excess > 1.0:
            residual_sells[k] = round(excess)

    tot_res_sell = sum(residual_sells.values())
    sells_avoided = max(0.0, naive_sells - tot_res_sell)
    drag_dec = max(0.0, float(estimated_sell_tax_and_cost_bps)) / 10_000.0
    post_weights = {
        k: round(post_buys[k] / max(1.0, post_total), 6)
        for k in keys
    }
    return {
        "new_cash_krw": round(inflow),
        "inflow_allocated_krw": round(sum(buys.values())),
        "post_total_krw": round(post_total),
        "buy_orders_krw": {k: v for k, v in buys.items() if v > 0},
        "residual_sell_orders_krw": residual_sells,
        "naive_sell_notional_krw": round(naive_sells),
        "residual_sell_notional_krw": round(tot_res_sell),
        "sells_avoided_krw": round(sells_avoided),
        "est_sell_drag_saved_krw": round(sells_avoided * drag_dec),
        "post_inflow_weights": post_weights,
    }


def plan_annual_tax_gain_harvest(
    lots: List[TaxLotEntry],
    *,
    ytd_realized_gain_krw: float = 0.0,
    exemption_krw: float = OVERSEAS_EXEMPTION_KRW,
    tax_rate: float = OVERSEAS_TAX_RATE,
    round_trip_cost_bps: float = 16.0,
    account_type: str = "GENERAL_OVERSEAS",
) -> Dict[str, object]:
    """Schedule year-end overseas tax-gain harvesting strictly inside the unused 2.5M KRW exemption.

    Korea imposes no wash-sale rule on overseas equities, so appreciated lots can be sold and
    immediately rebought to step up cost basis — strictly when `tax_saved > round_trip_cost`.
    """
    rem_ex = max(0.0, float(exemption_krw) - float(ytd_realized_gain_krw))
    if rem_ex <= 0.0:
        return {
            "remaining_exemption_krw": 0,
            "harvested_gain_krw": 0,
            "tax_saved_future_krw": 0,
            "friction_krw": 0,
            "net_alpha_krw": 0,
            "orders": [],
        }

    candidates = [
        lot for lot in lots
        if lot.account_type == account_type and lot.quantity > 0.0 and lot.current_price_krw > lot.cost_basis_krw_per_share
    ]
    # Prefer highest gain ratio first (steps up maximum gain per KRW of round-trip trading cost)
    candidates.sort(
        key=lambda x: ((x.current_price_krw - x.cost_basis_krw_per_share) / max(1e-6, x.current_price_krw)),
        reverse=True,
    )
    rt_dec = max(0.0, float(round_trip_cost_bps)) / 10_000.0
    orders: List[Dict[str, object]] = []
    tot_gain = 0.0
    tot_saved = 0.0
    tot_fric = 0.0

    for lot in candidates:
        if rem_ex <= 1.0:
            break
        gain_per_sh = lot.current_price_krw - lot.cost_basis_krw_per_share
        lot_gain = lot.quantity * gain_per_sh
        take_gain = min(rem_ex, lot_gain)
        take_qty = take_gain / gain_per_sh
        notional = take_qty * lot.current_price_krw
        fric = notional * rt_dec
        tax_saved = take_gain * float(tax_rate)
        if tax_saved <= fric:
            continue
        orders.append({
            "lot_id": lot.lot_id,
            "symbol": lot.symbol,
            "quantity_sell_and_rebuy": round(take_qty, 6),
            "notional_krw": round(notional),
            "gain_stepped_up_krw": round(take_gain),
            "tax_saved_future_krw": round(tax_saved),
            "friction_krw": round(fric),
            "new_cost_basis_krw_per_share": round(lot.current_price_krw, 2),
        })
        rem_ex -= take_gain
        tot_gain += take_gain
        tot_saved += tax_saved
        tot_fric += fric

    return {
        "remaining_exemption_krw": round(rem_ex),
        "harvested_gain_krw": round(tot_gain),
        "tax_saved_future_krw": round(tot_saved),
        "friction_krw": round(tot_fric),
        "net_alpha_krw": round(tot_saved - tot_fric),
        "orders": orders,
    }


DEFAULT_INCOME_SHIELD_TR_MAP: Dict[str, str] = {
    "SPY": "CSPX.L",      # S&P 500 -> accumulating S&P 500 UCITS
    "VOO": "CSPX.L",      # S&P 500 -> accumulating S&P 500 UCITS
    "SCHD": "SWRD.L",     # Developed equity dividend -> accumulating developed equity UCITS
    "QQQ": "CNDX.L",      # Nasdaq 100 -> accumulating Nasdaq 100 UCITS
    "069500.KS": "278530.KS",  # KODEX 200 -> KODEX 200TR
    "IEF": "CBU0.L",      # US 7-10Y Treasury -> accumulating 7-10Y Treasury UCITS
    "TLT": "DTLA.L",      # US 20Y+ Treasury -> accumulating 20Y+ Treasury UCITS
}


def select_income_shield_etf_substitution(
    projected_general_interest_div_krw: float,
    holdings_krw: Mapping[str, float],
    distribution_yields: Mapping[str, float],
    *,
    threshold_krw: float = FINANCIAL_INCOME_COMPREHENSIVE_THRESHOLD_KRW,
    marginal_income_tax_rate: float = 0.385,
    tr_substitution_map: Optional[Mapping[str, str]] = None,
) -> Dict[str, object]:
    """Recommend accumulating/TR ETF substitutions when projected income exceeds 20M KRW."""
    t_map = {k.upper(): v.upper() for k, v in (tr_substitution_map or DEFAULT_INCOME_SHIELD_TR_MAP).items()}
    base_inc = max(0.0, float(projected_general_interest_div_krw))
    excess = max(0.0, base_inc - float(threshold_krw))
    if excess <= 0.0:
        return {
            "exceeds_threshold": False,
            "excess_krw": 0,
            "substitutions": [],
            "est_annual_tax_saved_krw": 0,
        }

    ranked = sorted(
        [
            (str(sym).upper(), max(0.0, float(val)), max(0.0, float(distribution_yields.get(sym, 0.0))))
            for sym, val in holdings_krw.items()
            if float(val) > 0.0 and float(distribution_yields.get(sym, 0.0)) > 0.0
        ],
        key=lambda r: r[1] * r[2],
        reverse=True,
    )
    subs: List[Dict[str, object]] = []
    inc_removed = 0.0
    for sym, val, yld in ranked:
        if inc_removed >= excess:
            break
        target = t_map.get(sym)
        if not target or target == sym:
            continue
        est_div = val * yld
        subs.append({
            "from_symbol": sym,
            "to_accumulating_symbol": target,
            "notional_krw": round(val),
            "distribution_yield_pct": round(yld * 100.0, 2),
            "income_deferred_krw": round(est_div),
        })
        inc_removed += est_div

    tax_diff = max(0.0, float(marginal_income_tax_rate) - DOMESTIC_ETF_TAX_RATE)
    saved = min(excess, inc_removed) * tax_diff
    return {
        "exceeds_threshold": True,
        "excess_krw": round(excess),
        "income_deferred_krw": round(inc_removed),
        "est_annual_tax_saved_krw": round(saved),
        "substitutions": subs,
    }
