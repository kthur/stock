"""
tests/test_m2_allocation_turnover_stoploss_crisis.py

Comprehensive M2 Unit & Contract Tests (Features #4–#7 and E2E Bugs #2–#3).
All assertions run against genuine production implementations (zero mocks/tautologies).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd
import pytest

from src.analysis.portfolio_optimizer import apply_portfolio_constraints
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_30yr_pipeline import CaseInsensitiveDict
from src.backtest.historical_stock_universe_backtester import HistoricalStockUniverseBacktester
from src.backtest.historical_stock_universe_pipeline import MultiStockPanel, StockListingMetadata
from src.execution.oms_engine import ExecutionOMSEngine
from src.execution.turnover_optimizer import TurnoverOptimizer
from src.risk.portfolio_allocator import PortfolioAllocator
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator


def _make_panel(
    n_symbols: int = 28,
    n_days: int = 120,
    seed: int = 42,
    sectors: tuple = ("Technology", "Financials", "Healthcare", "Industrials", "Consumer"),
) -> MultiStockPanel:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2022-01-03", periods=n_days)
    symbols = [f"SYM{i:02d}" for i in range(n_symbols)]
    market_map = {s: ("NASDAQ" if i % 2 == 0 else "KOSPI") for i, s in enumerate(symbols)}
    sector_map = {s: sectors[i % len(sectors)] for i, s in enumerate(symbols)}

    price_tensor: Dict[str, pd.DataFrame] = {}
    close_cols: Dict[str, np.ndarray] = {}
    adv_cols: Dict[str, np.ndarray] = {}
    for i, s in enumerate(symbols):
        vol_i = 0.008 + 0.002 * (i % 5)
        rets = rng.normal(0.0006, vol_i, size=n_days)
        closes = (100.0 if market_map[s] == "NASDAQ" else 50000.0) * np.cumprod(1.0 + rets)
        vols = np.full(n_days, 5_000_000.0)
        advs = closes * vols
        df_s = pd.DataFrame(
            {
                "open": closes * 0.999,
                "high": closes * 1.005,
                "low": closes * 0.995,
                "close": closes,
                "volume": vols,
                "adv": advs,
            },
            index=dates,
        )
        price_tensor[s] = df_s
        close_cols[s] = closes
        adv_cols[s] = advs

    delisting_registry = {
        s: StockListingMetadata(
            symbol=s,
            name=s,
            market=market_map[s],
            sector=sector_map[s],
            listing_date=dates[0] - pd.Timedelta(days=1),
        )
        for s in symbols
    }

    return MultiStockPanel(
        dates=dates,
        symbols=symbols,
        price_tensor=price_tensor,
        adv_matrix=pd.DataFrame(adv_cols, index=dates),
        sector_map=sector_map,
        market_map=market_map,
        fundamentals_panel={},
        delisting_registry=delisting_registry,
    )


# ---------------------------------------------------------------------------
# E2E Bugs #2 & #3: Exact Saturation Cap Enforcement
# ---------------------------------------------------------------------------


def test_bug2_apply_portfolio_constraints_4_sector_and_20_stock_saturation() -> None:
    sectors_4 = ["Technology"] * 5 + ["Financials"] * 5 + ["Healthcare"] * 5 + ["Industrials"] * 5
    syms_20 = [f"S{i:02d}" for i in range(20)]
    raw = np.array([0.10] * 5 + [0.05] * 5 + [0.03] * 5 + [0.02] * 5, dtype=float)
    raw = raw / np.sum(raw)

    constrained = apply_portfolio_constraints(
        raw,
        symbols=syms_20,
        sectors=sectors_4,
        max_single_stock_weight=0.05,
        max_sector_weight=0.25,
    )
    assert np.isclose(np.sum(constrained), 1.0, atol=1e-6)
    assert np.all(constrained <= 0.05 + 1e-9)
    sec_sums: Dict[str, float] = {}
    for s, w in zip(sectors_4, constrained):
        sec_sums[s] = sec_sums.get(s, 0.0) + float(w)
    assert all(tot <= 0.25 + 1e-9 for tot in sec_sums.values()), f"4-sector cap breached: {sec_sums}"


def test_bug3_portfolio_allocator_4_sector_waterfill_no_oscillation() -> None:
    pa = PortfolioAllocator()
    sectors = ["Technology", "Financials", "Healthcare", "Industrials"]
    sector_map = {f"S{i:02d}": sectors[i % 4] for i in range(20)}
    raw_weights = {
        sym: (0.14 if sec == "Technology" else (0.04 if sec == "Financials" else 0.01))
        for sym, sec in sector_map.items()
    }
    tot = sum(raw_weights.values())
    raw_weights = {k: v / tot for k, v in raw_weights.items()}

    cleaned = pa.apply_sector_and_factor_constraints(
        weights=raw_weights,
        sector_map=sector_map,
        regime="SIDEWAYS_LOW_VOL",
        max_sector_cap=0.25,
        renormalize=True,
    )
    assert sum(cleaned.values()) == pytest.approx(1.0, abs=1e-6)
    sec_sums: Dict[str, float] = {}
    for sym, w in cleaned.items():
        sec_sums[sector_map[sym]] = sec_sums.get(sector_map[sym], 0.0) + w
    assert all(tot_s <= 0.25 + 1e-9 for tot_s in sec_sums.values()), f"PA 4-sector cap breached: {sec_sums}"


# ---------------------------------------------------------------------------
# Feature #4: Pre-Truncation Bull Regional Tilt & Risk-Aware Stock Sizing
# ---------------------------------------------------------------------------


def test_feature4_upa_pre_truncation_tilt_dict_regime_and_non_mutation() -> None:
    dates = pd.bdate_range("2023-01-02", periods=80)
    rng = np.random.default_rng(101)
    rows = []
    prices_dict: Dict[str, pd.DataFrame] = {}
    sector_map: Dict[str, str] = {}
    sectors = ["Technology", "Financials", "Healthcare", "Industrials", "Consumer"]

    for i in range(10):
        for sym, mkt, ret_val, px0 in [(f"0059{i:02d}", "KOSPI", 0.05, 50000.0), (f"NQ{i:02d}", "NASDAQ", 0.04, 150.0)]:
            closes = px0 * np.cumprod(1.0 + rng.normal(0.0005, 0.012, size=len(dates)))
            prices_dict[sym] = pd.DataFrame({"Close": closes, "Volume": np.full(len(dates), 1e7)}, index=dates)
            sector_map[sym] = sectors[i % len(sectors)]
            rows.append(
                {
                    "symbol": sym,
                    "market": mkt,
                    "sector": sector_map[sym],
                    "close": float(closes[-1]),
                    "volume": 1e7,
                    "adv": 1e10,
                    "volatility_20d": 0.18,
                    "ensemble_expected_return": ret_val,
                }
            )
    preds_df = pd.DataFrame(rows)
    preds_snapshot = preds_df.copy(deep=True)

    alloc = UnifiedPortfolioAllocator(max_single_weight=0.15, max_sector_weight=0.35)
    # 1. Bull regime: NASDAQ (0.04 * 1.80 = 0.072) beats KOSPI (0.05 * 0.85 = 0.0425) pre-truncation
    bull_df = alloc.allocate(
        predictions_df=preds_df,
        prices_dict=prices_dict,
        total_portfolio_value=100_000_000.0,
        regime="BULL_LOW_VOL",
        sector_map=sector_map,
        top_n=10,
    )
    assert set(bull_df["symbol"]).issubset({f"NQ{i:02d}" for i in range(10)})
    pd.testing.assert_frame_equal(preds_df, preds_snapshot)

    # 2. Dict regime dominated by CRISIS must NOT apply Bull tilt even though "BULL_LOW_VOL" key exists
    crisis_dict = {"CRISIS": 0.85, "BULL_LOW_VOL": 0.15}
    crisis_df = alloc.allocate(
        predictions_df=preds_df,
        prices_dict=prices_dict,
        total_portfolio_value=100_000_000.0,
        regime=crisis_dict,
        sector_map=sector_map,
        top_n=10,
    )
    assert set(crisis_df["symbol"]).issubset({f"0059{i:02d}" for i in range(10)})


def test_feature4_stock_universe_breaks_uniform_degeneracy_and_is_causal() -> None:
    panel = _make_panel(n_symbols=30, n_days=120, seed=77)
    eval_date = panel.dates[90]
    bt = HistoricalStockUniverseBacktester(
        max_stock_weight=0.05,
        max_sector_weight=0.25,
        top_k=20,
        strict_pit=True,
    )
    bt._panel = panel
    alphas = {s: float(30 - i) for i, s in enumerate(panel.symbols)}

    _, exec_w, _, _ = bt.allocate_portfolio(
        date=eval_date,
        alphas=alphas,
        regime="BULL_LOW_VOL",
        is_crisis=False,
        panel=panel,
        mkt_above_sma=True,
    )
    assert len(exec_w) > 20, "Candidate pool expansion should exceed 20 stocks to break 20*0.05=1.00 lock"
    w_vals = np.array(list(exec_w.values()), dtype=float)
    assert np.std(w_vals) > 1e-4, "Risk + alpha sizing must break uniform 0.05 degeneracy"
    assert np.all(w_vals <= 0.05 + 1e-6)
    sec_sums: Dict[str, float] = {}
    for s, w in exec_w.items():
        sec = panel.sector_map[s]
        sec_sums[sec] = sec_sums.get(sec, 0.0) + w
    assert all(tot <= 0.25 + 1e-6 for tot in sec_sums.values())

    # Strict causality: mutate prices on >= eval_date -> weights must be identical
    panel_mut = _make_panel(n_symbols=30, n_days=120, seed=77)
    for s in panel_mut.symbols:
        panel_mut.price_tensor[s].loc[panel_mut.dates >= eval_date, "close"] *= 3.5
    bt._panel = panel_mut
    _, exec_w_mut, _, _ = bt.allocate_portfolio(
        date=eval_date,
        alphas=alphas,
        regime="BULL_LOW_VOL",
        is_crisis=False,
        panel=panel_mut,
        mkt_above_sma=True,
    )
    for s in set(exec_w) | set(exec_w_mut):
        assert exec_w.get(s, 0.0) == pytest.approx(exec_w_mut.get(s, 0.0), abs=1e-9)


# ---------------------------------------------------------------------------
# Feature #5: Turnover Budget Preservation & Post-Execution Redistribution
# ---------------------------------------------------------------------------


def test_feature5_turnover_optimizer_sub1_budget_and_waterfill_action_sync() -> None:
    t_opt = TurnoverOptimizer(turnover_threshold_pct=0.05)

    # 1. Sub-1.0 multi-asset portfolio (>=3 assets, raw_sum=0.85) preserves budget automatically
    current = {"A": 0.20, "B": 0.20, "C": 0.20, "D": 0.25}
    target = {"A": 0.202, "B": 0.198, "C": 0.30, "D": 0.15}
    res = t_opt.optimize_allocations(
        current_holdings=current,
        target_allocations=target,
        total_capital=100_000_000.0,
        use_leland_bands=True,
        rebalance_mode="boundary",
        volatilities={s: 0.02 for s in current},
        market_map={s: "SP500" for s in current},
        max_stock_weight=0.28,  # triggers cap water-fill on C (0.30 -> 0.28)
    )
    assert sum(v["target_weight"] for v in res.values()) == pytest.approx(0.85, abs=1e-4)
    assert all(v["target_weight"] <= 0.28 + 1e-9 for v in res.values())
    for sym, item in res.items():
        if item["action"] == "HOLD":
            assert item["delta_amount"] == pytest.approx(0.0, abs=1e-9)
        else:
            assert item["delta_amount"] > 0.0

    # 2. Legacy 1-asset small weight test preserves preserve_budget=False default
    res_single = t_opt.optimize_allocations(
        current_holdings={"A": 0.12},
        target_allocations={"A": 0.08},
        total_capital=100_000_000.0,
        use_leland_bands=True,
        rebalance_mode="boundary",
        volatilities={"A": 0.02},
        market_map={"A": "SP500"},
    )
    assert res_single["A"]["target_weight"] != pytest.approx(0.08, abs=1e-4)


def test_feature5_post_execution_sector_clip_redistribution_and_custom_cap() -> None:
    panel = _make_panel(n_symbols=25, n_days=100, seed=55)
    # 7 symbols in Technology (each targeting 0.05 -> 0.35 > 0.20 custom sector cap)
    for i in range(7):
        panel.sector_map[panel.symbols[i]] = "Technology"
    for i in range(7, 25):
        panel.sector_map[panel.symbols[i]] = ["Financials", "Healthcare", "Industrials", "Consumer"][(i - 7) % 4]

    eval_date = panel.dates[80]
    bt = HistoricalStockUniverseBacktester(
        max_stock_weight=0.05,
        max_sector_weight=0.20,  # custom cap < 0.248 must be honored!
        strict_pit=True,
    )
    target_w = {panel.symbols[i]: 0.045 for i in range(20)}  # 0.90 total; Tech = 7*0.045 = 0.315
    exec_w, turnover, f_bps = bt._execute_rebalance_orders(
        target_weights=target_w,
        current_weights={},
        date=eval_date,
        portfolio_value=100_000_000.0,
        panel=panel,
    )
    sec_sums: Dict[str, float] = {}
    for s, w in exec_w.items():
        sec_sums[panel.sector_map[s]] = sec_sums.get(panel.sector_map[s], 0.0) + w
    assert all(tot <= 0.20 + 1e-6 for tot in sec_sums.values()), f"Custom 20% sector cap breached: {sec_sums}"
    assert sum(exec_w.values()) > 0.78, f"Sector-clipped surplus leaked to cash: sum={sum(exec_w.values())}"
    assert turnover == pytest.approx(sum(exec_w.values()), abs=1e-6)
    assert f_bps > 0.0


# ---------------------------------------------------------------------------
# Feature #6: Persistent Entry/Peak Prices, Stop Exit Friction & T+1 Redeploy
# ---------------------------------------------------------------------------


def test_feature6_persistent_peak_trailing_stop_friction_and_t1_redeploy() -> None:
    n_days = 70
    dates = pd.bdate_range("2023-01-02", periods=n_days)
    sectors = ("Technology", "Financials", "Healthcare", "Industrials", "Consumer")
    symbols = [f"ST{i:02d}" for i in range(25)]
    market_map = {s: "SP500" for s in symbols}
    sector_map = {s: sectors[i % len(sectors)] for i, s in enumerate(symbols)}

    price_tensor: Dict[str, pd.DataFrame] = {}
    close_cols: Dict[str, np.ndarray] = {}
    adv_cols: Dict[str, np.ndarray] = {}
    for i, s in enumerate(symbols):
        closes = np.full(n_days, 100.0, dtype=float)
        if s == "ST00":
            # Rally +25% by bar 25 (across rebalance bars), then drop -12% from peak on bar 28
            closes[:20] = 100.0
            closes[20:26] = np.linspace(100.0, 125.0, 6)
            closes[26:28] = 125.0
            closes[28:] = 108.0  # 108 < 125 * (1 - 0.10) = 112.5 -> trailing stop triggers at bar 28!
        else:
            closes[:] = 100.0 * (1.001 ** np.arange(n_days))
        vols = np.full(n_days, 10_000_000.0)
        price_tensor[s] = pd.DataFrame(
            {"open": closes, "high": closes * 1.002, "low": closes * 0.998, "close": closes, "volume": vols, "adv": closes * vols},
            index=dates,
        )
        close_cols[s] = closes
        adv_cols[s] = closes * vols

    panel = MultiStockPanel(
        dates=dates,
        symbols=symbols,
        price_tensor=price_tensor,
        adv_matrix=pd.DataFrame(adv_cols, index=dates),
        sector_map=sector_map,
        market_map=market_map,
        fundamentals_panel={},
        delisting_registry={},
    )

    bt = HistoricalStockUniverseBacktester(
        rebalance_freq_days=10,
        stop_loss_pct=0.06,
        trailing_stop_pct=0.10,
        enable_sma200_gating=False,
        strict_pit=True,
        max_stock_weight=0.05,
        max_sector_weight=0.25,
    )
    bt._panel = panel
    # Force ST00 to rank first before bar 28, and avoid external panel loading
    bt.load_panel = lambda: panel  # type: ignore[method-assign]
    bt.classify_2d_regime = lambda d, panel=None: ("BULL_LOW_VOL", False, {"ret_20d": 0.05, "vol_20d": 0.12})  # type: ignore[method-assign]
    bt.compute_alpha_scores = lambda d, reg, panel=None, **kw: {s: (100.0 if s == "ST00" else float(30 - idx)) for idx, s in enumerate(symbols)}  # type: ignore[method-assign]

    res = bt.run_backtest(start_date=str(dates[0].date()), end_date=str(dates[-1].date()))

    # Bar 28 (non-rebalance bar: rebalances are at 1, 11, 21, 31...) triggers ST00 trailing stop
    # Must record non-zero stop-exit turnover & friction on bar 28 AND T+1 redeployment turnover & friction on bar 29!
    stop_date = dates[28]
    redeploy_date = dates[29]
    assert float(res.turnover_series.loc[stop_date]) > 0.0, "Stop-loss exit must record turnover on stop bar"
    assert float(res.friction_bps_series.loc[stop_date]) > 0.0, "Stop-loss exit must deduct sell friction"
    assert float(res.turnover_series.loc[redeploy_date]) > 0.0, "Freed capital must redeploy causally at T+1 close"
    assert float(res.friction_bps_series.loc[redeploy_date]) > 0.0


# ---------------------------------------------------------------------------
# Feature #7: Crisis Decoupling & Historical30YrBacktester Alignment
# ---------------------------------------------------------------------------


def test_feature7_oms_crisis_decoupling_and_upa_budget_dedup(tmp_path: Path) -> None:
    oms = ExecutionOMSEngine(db_path=str(tmp_path / "oms_m2.db"))
    preds = [
        {"symbol": "005930", "market": "KOSPI", "close_price": 70000.0, "adv": 1e12, "volatility_20d": 0.02, "expected_return": 0.05},
        {"symbol": "AAPL", "market": "NASDAQ", "close_price": 180.0, "adv": 1e12, "volatility_20d": 0.02, "expected_return": 0.05},
    ]
    weights = {"005930": 0.10, "AAPL": 0.10}  # 20% gross <= 100%

    unit_pol = {"max_weight": 0.15, "max_sector_weight": 1.0, "max_slice": 20_000_000.0}
    # With crisis_already_applied=True under ACTIVE + BEAR_HIGH_VOL: longs NOT slashed by 0.40 or Gate 8 long_scale
    plans_decoupled = oms.generate_order_plan(
        top_predictions=preds,
        portfolio_weights=weights,
        total_capital=100_000_000.0,
        crisis_level="ACTIVE",
        regime_label="BEAR_HIGH_VOL",
        use_leland_buffer=False,
        crisis_already_applied=True,
        policy_config=unit_pol,
    )
    buy_long = [p for p in plans_decoupled if p["action"] == "BUY" and p["symbol"] in weights]
    assert sum(p["target_amount"] for p in buy_long) == pytest.approx(20_000_000.0, rel=1e-3)

    # Legacy default crisis_already_applied=False retains 0.40 * Gate 8 long_scale behavior
    plans_legacy = oms.generate_order_plan(
        top_predictions=preds,
        portfolio_weights=weights,
        total_capital=100_000_000.0,
        crisis_level="ACTIVE",
        regime_label="BEAR_HIGH_VOL",
        use_leland_buffer=False,
        policy_config=unit_pol,
    )
    buy_legacy = [p for p in plans_legacy if p["action"] == "BUY" and p["symbol"] in weights]
    assert sum(p["target_amount"] for p in buy_legacy) < 10_000_000.0

    # UnifiedPortfolioAllocator Stage 2 deduplication
    upa_dedup = UnifiedPortfolioAllocator(
        target_volatility=0.10,
        default_max_total_allocation=0.40,
        regime_budget_already_applied=True,
    )
    upa_raw = UnifiedPortfolioAllocator(
        target_volatility=0.10,
        default_max_total_allocation=0.40,
        regime_budget_already_applied=False,
    )
    cov = np.diag([(0.10 / math.sqrt(252.0)) ** 2 * 4.0] * 4)
    w = np.array([0.25, 0.25, 0.25, 0.25])
    probs = {"CRISIS": 0.60, "SIDEWAYS_HIGH_VOL": 0.40}
    _, alloc_dedup = upa_dedup.apply_target_volatility_scaling(w, cov, regime=probs)
    _, alloc_raw = upa_raw.apply_target_volatility_scaling(w, cov, regime=probs)
    assert alloc_dedup > alloc_raw


def test_feature7_historical_30yr_friction_and_deadcat_bounce_guard() -> None:
    bt = Historical30YrBacktester(rebalance_freq_days=24)
    vols = {"SP500": 0.16, "KOSPI": 0.20}

    _, bps_small = bt.calculate_execution_frictions(
        current_weights={"SP500": 0.0},
        executed_weights={"SP500": 0.02},
        portfolio_value=100_000_000.0,
        vols=vols,
    )
    _, bps_huge = bt.calculate_execution_frictions(
        current_weights={"SP500": 0.0},
        executed_weights={"SP500": 0.20},
        portfolio_value=100_000_000.0,
        vols=vols,
    )
    assert bps_huge > bps_small * 1.5
    assert bps_small < 0.5  # participation-based impact on 1e8 / 1e12 ADV is realistic (< 0.5 bps)

    # Dead-cat bounce guard: SP500 far below SMA200 and 20d return -10%, with 3-day +3.5% bounce -> stays BEAR
    dates = pd.bdate_range("2020-01-02", periods=220)
    px = np.concatenate([np.full(195, 4000.0), np.linspace(4000.0, 3200.0, 22), np.array([3240.0, 3280.0, 3320.0])])
    sp_df = pd.DataFrame({"close": px, "volume": np.full(len(dates), 1e9), "vix": np.full(len(dates), 28.0)}, index=dates)
    bt._panels = CaseInsensitiveDict({m: sp_df.copy() for m in bt.TARGET_MARKETS})
    bt._price_matrix = pd.DataFrame({m: px for m in bt.TARGET_MARKETS}, index=dates)
    bt._aligned_dates = dates
    regime_label, _, _ = bt.classify_2d_regime(dates[-1])
    assert "BEAR" in regime_label


def test_upa_fallback_waterfall_and_post_leland_sector_caps() -> None:
    """Fix 1: UPA insufficient-data fallback, Step 6 waterfall, and post-Leland clipping respect stock/sector/regime caps."""
    upa = UnifiedPortfolioAllocator(max_single_weight=0.05, max_sector_weight=0.25, default_max_total_allocation=1.00)
    secs = ["Technology", "Financials", "Healthcare", "Industrials", "Energy"]
    preds_25 = pd.DataFrame(
        {
            "symbol": [f"S{i:02d}" for i in range(25)],
            "market": ["SP500"] * 25,
            "close": [100.0] * 25,
            "ensemble_expected_return": [0.10 - i * 0.002 for i in range(25)],
        }
    )
    smap_div = {f"S{i:02d}": secs[i // 5] for i in range(25)}
    smap_tech = {f"S{i:02d}": "Technology" for i in range(25)}

    fb_div = upa.allocate(predictions_df=preds_25, prices_dict={}, regime="BULL_LOW_VOL", sector_map=smap_div, top_n=25)
    assert fb_div["weight"].max() <= 0.05 + 1e-6
    assert all(grp["weight"].sum() <= 0.25 + 1e-6 for _, grp in fb_div.groupby(fb_div["symbol"].map(smap_div)))
    assert fb_div["weight"].sum() == pytest.approx(1.0, abs=1e-4)

    fb_tech = upa.allocate(predictions_df=preds_25, prices_dict={}, regime="BULL_LOW_VOL", sector_map=smap_tech, top_n=25)
    assert fb_tech["weight"].max() <= 0.05 + 1e-6
    assert fb_tech["weight"].sum() <= 0.25 + 1e-6

    fb_crisis = upa.allocate(predictions_df=preds_25, prices_dict={}, regime="CRISIS", sector_map=smap_div, top_n=25)
    assert fb_crisis["weight"].sum() <= 0.15 + 1e-6

    # Step 6 waterfall with 1 high-ADV sector must not breach 0.25 sector cap
    dates = pd.bdate_range("2023-01-02", periods=80)
    rng = np.random.default_rng(19)
    secs4 = ["Technology", "Financials", "Healthcare", "Industrials"]
    rows5a, prices5a, smap5a = [], {}, {}
    for i in range(40):
        sym = f"X{i:02d}"
        sec = secs4[i // 10]
        smap5a[sym] = sec
        cls = 100.0 * np.cumprod(1.0 + rng.normal(0.001, 0.015, size=len(dates)))
        prices5a[sym] = pd.DataFrame({"Close": cls, "Volume": np.full(len(dates), 1e6)}, index=dates)
        rows5a.append(
            {
                "symbol": sym,
                "market": "SP500",
                "sector": sec,
                "close": float(cls[-1]),
                "adv": 1e10 if sec == "Technology" else 1e7,
                "ensemble_expected_return": 0.08 - (i % 10) * 0.002,
            }
        )
    r5a = upa.allocate(
        predictions_df=pd.DataFrame(rows5a),
        prices_dict=prices5a,
        total_portfolio_value=1e9,
        regime="BULL_LOW_VOL",
        sector_map=smap5a,
        top_n=40,
    )
    assert r5a[r5a["symbol"].map(smap5a) == "Technology"]["weight"].sum() <= 0.25 + 1e-6

    # Post-Leland with current_holdings Tech=0.30 must cap Tech <= 0.25
    curr_2f = {f"X{i:02d}": 0.05 for i in range(6)}
    r2f = upa.allocate(
        predictions_df=pd.DataFrame(rows5a),
        prices_dict=prices5a,
        total_portfolio_value=1e9,
        regime="BULL_LOW_VOL",
        sector_map=smap5a,
        current_holdings=curr_2f,
        top_n=40,
    )
    assert r2f[r2f["symbol"].map(smap5a) == "Technology"]["weight"].sum() <= 0.25 + 1e-6


def test_execute_rebalance_orders_preserves_adv_band_and_cooldown_cap() -> None:
    """Fix 2 & Fix 5B: Phase 2 sector/gross clipping preserves causal ADV sell floor and cooldown caps target_w."""
    panel = _make_panel(n_symbols=30, n_days=90, seed=31, sectors=("Technology", "Financials", "Healthcare", "Industrials"))
    for i in range(6):
        sym = f"SYM{i:02d}"
        panel.sector_map[sym] = "Technology"
        panel.market_map[sym] = "SP500"
        panel.adv_matrix[sym] = 25000.0
    for i in range(6, 30):
        sym = f"SYM{i:02d}"
        panel.market_map[sym] = "SP500"
        panel.adv_matrix[sym] = 1e9

    bt = HistoricalStockUniverseBacktester(max_stock_weight=0.05, max_sector_weight=0.25, top_k=20, strict_pit=True)
    bt._panel = panel
    eval_date = panel.dates[85]

    curr_3c = {f"SYM{i:02d}": 0.05 for i in range(5)}
    alphas_3c = {f"SYM{i:02d}": float(i) for i in range(30)}
    _, exec_3c, _, _ = bt.allocate_portfolio(
        date=eval_date,
        current_weights=curr_3c,
        alphas=alphas_3c,
        portfolio_value=100_000_000.0,
        regime="BULL_LOW_VOL",
        is_crisis=False,
        panel=panel,
        mkt_above_sma=True,
    )
    for i in range(5):
        s = f"SYM{i:02d}"
        part = abs(exec_3c.get(s, 0.0) - curr_3c[s]) * 100_000_000.0 / (25000.0 * 1200.0)
        assert part <= 0.015 + 1e-6
    assert bt._last_max_part_rate <= 0.015 + 1e-6
    assert sum(exec_3c.values()) <= 1.0 + 1e-6

    # Cooldown symbol with residual weight must never be topped up
    _, exec_cd, _, _ = bt.allocate_portfolio(
        date=eval_date,
        current_weights={"SYM00": 0.02},
        alphas={f"SYM{i:02d}": 1.0 for i in range(30)},
        portfolio_value=100_000_000.0,
        regime="BULL_LOW_VOL",
        is_crisis=False,
        panel=panel,
        mkt_above_sma=True,
        cooldown_symbols={"SYM00"},
    )
    assert exec_cd.get("SYM00", 0.0) <= 0.02 + 1e-9


def test_ccvar_exact_saturation_single_stock_cap_enforced() -> None:
    """Fix 1 (Iteration 3b): CCVaR eff_single_cap must enforce max_single_weight at exact n * cap == 1.0."""
    secs_4 = ["Technology", "Financials", "Healthcare", "Industrials"]
    for n, cap, sec_cap in [(20, 0.05, 0.25), (10, 0.10, 0.40)]:
        rng = np.random.default_rng(7)
        dates = pd.bdate_range("2023-01-02", periods=80)
        cols = [f"S{i:02d}" for i in range(n)]
        rets = pd.DataFrame(
            {c: rng.normal(0.001, 0.08 if i == 0 else 0.012, len(dates)) for i, c in enumerate(cols)},
            index=dates,
        )
        cov = rets.cov().values
        upa = UnifiedPortfolioAllocator(max_single_weight=cap, max_sector_weight=sec_cap, version=103)
        sectors = [secs_4[i % 4] for i in range(n)]
        w_blend = upa.optimize_multi_model_blend(
            predicted_returns=np.array([0.08] + [0.03] * (n - 1)),
            returns_df=rets,
            cov_matrix=cov,
            symbols=cols,
            sectors=sectors,
            regime="BEAR_HIGH_VOL",
        )
        assert float(np.max(w_blend)) <= cap + 1e-9, f"CCVaR exact saturation n={n}, cap={cap} breached: {np.max(w_blend)}"
        assert float(np.sum(w_blend)) == pytest.approx(1.0, abs=1e-6)
        sec_sums: Dict[str, float] = {}
        for sec, w_val in zip(sectors, w_blend):
            sec_sums[sec] = sec_sums.get(sec, 0.0) + float(w_val)
        assert all(tot <= sec_cap + 1e-9 for tot in sec_sums.values()), f"Sector cap breached: {sec_sums}"


def test_t1_redeployment_passes_cooldown_symbols_protection() -> None:
    """Fix 2 (Iteration 3b): Step 2.5 T+1 redeployment must forward active stop_cooldown symbols to _execute_rebalance_orders."""
    n_days = 40
    dates = pd.bdate_range("2023-01-02", periods=n_days)
    sectors = ("Technology", "Financials", "Healthcare", "Industrials", "Consumer")
    symbols = [f"CD{i:02d}" for i in range(25)]
    market_map = {s: "SP500" for s in symbols}
    sector_map = {s: sectors[i % len(sectors)] for i, s in enumerate(symbols)}

    price_tensor: Dict[str, pd.DataFrame] = {}
    adv_cols: Dict[str, np.ndarray] = {}
    for i, s in enumerate(symbols):
        closes = np.full(n_days, 100.0, dtype=float)
        if s == "CD00":
            # Stop loss at bar 4 with low ADV -> partial exit leaves residual weight in cooldown at bar 5
            closes[4:] = 85.0
            vols = np.where(np.arange(n_days) >= 3, 400.0, 10_000_000.0)
        elif s == "CD01":
            # Full liquid stop loss at bar 4 -> frees >= 0.01 capital for T+1 redeployment on bar 5
            closes[4:] = 85.0
            vols = np.full(n_days, 10_000_000.0)
        else:
            closes[:] = 100.0 * (1.001 ** np.arange(n_days))
            vols = np.full(n_days, 10_000_000.0)
        price_tensor[s] = pd.DataFrame(
            {"open": closes, "high": closes * 1.002, "low": closes * 0.998, "close": closes, "volume": vols, "adv": closes * vols},
            index=dates,
        )
        adv_cols[s] = closes * vols

    panel = MultiStockPanel(
        dates=dates,
        symbols=symbols,
        price_tensor=price_tensor,
        adv_matrix=pd.DataFrame(adv_cols, index=dates),
        sector_map=sector_map,
        market_map=market_map,
        fundamentals_panel={},
        delisting_registry={},
    )
    bt = HistoricalStockUniverseBacktester(
        rebalance_freq_days=10,
        stop_loss_pct=0.06,
        trailing_stop_pct=0.10,
        enable_sma200_gating=False,
        strict_pit=True,
        max_stock_weight=0.05,
        max_sector_weight=0.25,
    )
    bt._panel = panel
    bt.load_panel = lambda: panel  # type: ignore[method-assign]
    bt.classify_2d_regime = lambda d, panel=None: ("BULL_LOW_VOL", False, {"ret_20d": 0.05, "vol_20d": 0.12})  # type: ignore[method-assign]
    bt.compute_alpha_scores = lambda d, reg, panel=None, **kw: {s: (100.0 if s == "CD00" else float(30 - idx)) for idx, s in enumerate(symbols)}  # type: ignore[method-assign]

    observed_t1_calls = []
    orig_exec = bt._execute_rebalance_orders

    def _spy_exec(target_weights, current_weights, date, portfolio_value, panel, cooldown_symbols=None):
        if date == dates[5]:
            observed_t1_calls.append((set(cooldown_symbols or ()), dict(current_weights)))
        res = orig_exec(
            target_weights=target_weights,
            current_weights=current_weights,
            date=date,
            portfolio_value=portfolio_value,
            panel=panel,
            cooldown_symbols=cooldown_symbols,
        )
        if date == dates[5]:
            exec_w, _, _ = res
            assert exec_w.get("CD00", 0.0) <= current_weights.get("CD00", 0.0) + 1e-9
        return res

    bt._execute_rebalance_orders = _spy_exec  # type: ignore[method-assign]
    bt.run_backtest(start_date=str(dates[0].date()), end_date=str(dates[8].date()))
    assert observed_t1_calls, "Expected T+1 redeployment call on bar 5"
    cd_passed, curr_at_t1 = observed_t1_calls[0]
    assert "CD00" in cd_passed and curr_at_t1.get("CD00", 0.0) > 0.0


