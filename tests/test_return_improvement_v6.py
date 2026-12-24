"""V6 checks on synthetic inputs, independent of the local research cache."""
import numpy as np
import pandas as pd
import pytest

from scripts.research_return_improvement import v5_followthrough as v5
from scripts.research_return_improvement import v6_strategy_review as v6
from scripts.research_return_improvement.config import ExperimentConfig
from scripts.research_return_improvement.market_adaptation import single_strategy_local_adjustments


@pytest.mark.parametrize(("missing", "stage"), [
    ("price", "PRICE_CHECK"), ("adv", "LIQUIDITY"), ("fx", "FX_TRANSLATION"),
])
def test_held_but_untradable_is_never_an_implicit_sell(tmp_path, missing, stage):
    dates = list(pd.bdate_range("2026-07-02", periods=3))
    d0, d1, d2 = keys = [str(t.date()) for t in dates]
    prices = {d: {"AAPL": 100.0} for d in keys}
    rates = {d: {"AAPL": 1300.0, "USD": 1300.0} for d in keys}
    adv = {d: {"AAPL": 1e10} for d in keys}
    {"price": prices, "adv": adv, "fx": rates}[missing][d1]["AAPL"] = np.nan
    out = v5.replay_saved_targets_60d(
        label="V6_BLOCKED", cfg=ExperimentConfig(candidate_id="V6_BLOCKED", shadow_only=True),
        saved_targets_by_date={d0: {"AAPL": 0.04}, d1: {}, d2: {}}, dates_window=dates,
        price_lookup=prices, fx_lookup=rates, adv_lookup=adv, enforce_instrument_map=False,
        asset_meta={"AAPL": {"market": "SP500", "currency": "USD", "asset_class": "EQUITY", "sector": "IT"}},
        db_path=tmp_path / "blocked.db", mode="diagnostic",
    )
    bought, held, sold = out["waterfall_rows"]
    assert bought["filled_delta_qty"] > 0
    assert held["stage"] == stage and not held["order_id"] and not held["fill_id"]
    assert held["eod_qty"] == bought["eod_qty"] and held["filled_delta_qty"] == 0
    assert held["eod_krw"] == bought["eod_krw"] and held["stale_valuation"] == (missing != "adv")
    assert sold["filled_delta_qty"] == -bought["filled_delta_qty"]
    assert out["total_fills"] == 2 and out["total_qty_mismatches"] == 0
    assert out["max_unexplained_diff_krw"] == 0


def _breadth():
    dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2023-01-03", periods=7)]
    return pd.DataFrame({
        "date": dates,
        "local_asof": ["2023-01-02", "2023-01-02", "2023-01-04", "2023-01-05",
                       "2023-01-05", "2023-01-05", "2023-01-09"],
        "market": "KOSPI", "n_symbols": 10,
        "local_trend": ["BEAR", "BEAR", "BEAR", "BULL", "BULL", "BULL", "BULL"],
    })


def test_confirmation_and_recovery_use_distinct_local_sessions():
    b = _breadth()
    result = single_strategy_local_adjustments(b, "vcp_rule", confirm_bars=2)
    assert list(result) == [(d, "KOSPI") for d in b.date[2:6]]
    assert v5._count_state_switches(b, "vcp_rule", 2) == (2, 2)
    b.loc[4, "local_asof"] = "2023-01-04"
    with pytest.raises(ValueError, match="backwards"):
        single_strategy_local_adjustments(b, "vcp_rule", confirm_bars=2)


def test_paired_ic_keeps_only_common_stocks_and_rejects_constant_return():
    frame = pd.DataFrame({"short": [0, 1, 2, 3, 4, 5], "flat": 1.0})
    a = pd.Series([0, 1, 2, 3, 4, -10])
    b = pd.Series([9, 8, 7, 6, 5, np.nan])
    paired = v6.paired_ic(frame, a, b)
    assert paired.index.tolist() == ["short"]
    assert paired.loc["short"].tolist() == pytest.approx([1, -1, 5])
    assert v6.paired_ic(frame, a * 0, b).empty
    assert v6.paired_ic(frame, a, b.mask(b == 5)).empty


def test_annual_rule_uses_only_matured_past_data_and_respects_state():
    cal = pd.bdate_range("2018", "2024")
    boundary = cal[cal.searchsorted("2023-01-01") - 20]
    df = pd.DataFrame({"date": [str(t.date()) for t in cal[::32][:30]], "strategy": "vcp_rule",
                       "market": "KOSPI", "local_trend": "BEAR", "ic1": -0.001, "ic2": -0.001})
    df["realized"] = df.date
    later = df.iloc[:3].assign(realized=str(boundary.date()), ic1=1, ic2=1)
    history = pd.concat([df, later], ignore_index=True)
    rules = v6.annual_rules(history, cal, {"vcp_rule"})
    y = rules[rules.year == 2023].iloc[0]
    assert y.n == 30 and y.discount and y.last_exit < y.cutoff
    assert not rules[rules.year == 2024].discount.any()
    assert not v6.annual_rules(df.iloc[:-1], cal, {"vcp_rule"}).discount.any()
    assert not v6.annual_rules(df.assign(ic2=0), cal, {"vcp_rule"}).discount.any()
    scales = v6.market_scales(_breadth(), rules, {"vcp_rule"})
    assert set(scales) == {(d, "KOSPI") for d in _breadth().date[:3]}
    assert not v6.market_scales(_breadth(), rules, set())
    with pytest.raises(ValueError, match="before"):
        v6.market_scales(_breadth().assign(local_asof=_breadth().date), rules, {"vcp_rule"})


@pytest.mark.parametrize(("twin", "diff", "reason"), [
    (-1, 0.2, "avoided_loss"), (-1, -0.2, "extra_loss"),
    (1, -0.2, "missed_rebound"), (1, 0.2, "extra_gain"),
])
def test_risk_components_explain_signed_gap(twin, diff, reason):
    parts = v5._risk_components(twin, diff)
    assert parts[reason] == diff and sum(parts.values()) == diff
    assert len([x for x in parts.values() if x]) == 1


def test_group_overlap_skips_uninformative_top_five_and_treats_ties_symmetrically():
    x = pd.DataFrame({"a": [4, 3, 3, 0, 0], "b": [4, 3, 1, 0, 0]})
    assert np.isnan(v5._top_overlap(x, 5)).all()
    assert v5._top_overlap(x, 2) == pytest.approx((75, 35))
    assert v5._top_overlap(x.iloc[::-1], 2) == pytest.approx((75, 35))

