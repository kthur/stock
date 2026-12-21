"""Tier 3: Pairwise Cross-Feature Combination E2E tests (>=6 tests covering all F1-F4 pairs)."""

from __future__ import annotations

import math
import sqlite3
from pathlib import Path
from typing import Dict

import pandas as pd
import pytest

from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.analysis.regime_detector import MarketRegimeDetector
from src.backtest.historical_stock_universe_backtester import (
    HistoricalStockUniverseBacktester,
)
from src.execution.oms_engine import ExecutionOMSEngine
from src.execution.turnover_optimizer import TurnoverOptimizer
from src.risk.portfolio_allocator import PortfolioAllocator
from src.risk.risk_manager import CrisisDetector, CrisisLevel
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator

from .conftest import (
    make_macro_indicator_df,
    make_multi_stock_panel,
    make_strategy_scores_and_prices,
)


def test_pair_f1_f2_regime_posterior_alpha_and_turnover_budget_preservation() -> None:
    """Pair F1 x F2: Regime posterior weighting + multi-factor alpha + TurnoverOptimizer budget preservation."""
    macro_df = make_macro_indicator_df(n_days=120, bear_tail=False, vix_tail=15.0)
    detector = MarketRegimeDetector()
    detector.train(macro_df)
    r2d = detector.predict_2d_regime(macro_df)

    ens = EnsembleScoringEngine(config=None)
    posterior_bull = {"BULL_LOW_VOL": 0.75, "SIDEWAYS_LOW_VOL": 0.20, "BEAR_HIGH_VOL": 0.05}
    posterior_crisis = {"CRISIS": 0.80, "BEAR_HIGH_VOL": 0.15, "BULL_LOW_VOL": 0.05}

    w_bull = ens.get_base_weights(regime=r2d["combo_label"], regime_probs=posterior_bull)
    w_crisis = ens.get_base_weights(regime="CRISIS", regime_probs=posterior_crisis)
    assert sum(w_bull.values()) == pytest.approx(1.0, abs=1e-4)
    assert sum(w_crisis.values()) == pytest.approx(1.0, abs=1e-4)
    assert w_bull != w_crisis

    scores_df, prices_dict, _ = make_strategy_scores_and_prices(n_days=70, seed=61)
    scored = ens.calculate_ensemble_score(regime=r2d["combo_label"], scores_df=scores_df, prices_dict=prices_dict)
    top5 = scored["symbol"].head(5).tolist()
    current = {s: 0.16 for s in top5}
    # Slight drift inside band for first 2, larger drift for last 3
    target = {
        top5[0]: 0.162,
        top5[1]: 0.158,
        top5[2]: 0.220,
        top5[3]: 0.120,
        top5[4]: 0.140,
    }
    vols = {s: 0.02 for s in top5}
    mkts = {s: str(scored.loc[scored["symbol"] == s, "market"].iloc[0]) for s in top5}

    t_opt = TurnoverOptimizer(turnover_threshold_pct=0.05)
    opt_res = t_opt.optimize_allocations(
        current_holdings=current,
        target_allocations=target,
        total_capital=100_000_000.0,
        use_leland_bands=True,
        rebalance_mode="boundary",
        volatilities=vols,
        market_map=mkts,
        preserve_budget=True,
        max_stock_weight=0.40,
    )
    assert sum(v["target_weight"] for v in opt_res.values()) == pytest.approx(sum(target.values()), abs=1e-4)


def test_pair_f2_f4_crisis_recovery_allocator_and_oms_gate8_hedge(tmp_path: Path) -> None:
    """Pair F2 x F4: CrisisDetector smooth recovery -> UnifiedPortfolioAllocator -> OMS Gate 8 hedge."""
    cd = CrisisDetector()
    lvl = cd.evaluate(vix=42.0, dd=-0.14)
    assert lvl == CrisisLevel.SEVERE
    # Step down to calmer VIX -> smooth recovery still holds partial defensive posture
    cd.evaluate(vix=22.0, dd=-0.04)
    smooth_mult = cd.get_smooth_crisis_position_multiplier()
    assert 0.15 <= smooth_mult < 1.0

    scores_df, prices_dict, sector_map = make_strategy_scores_and_prices(n_days=80, seed=62)
    ens_df = EnsembleScoringEngine(config=None).calculate_ensemble_score(
        regime="BEAR_HIGH_VOL",
        scores_df=scores_df,
        prices_dict=prices_dict,
    )
    allocator = UnifiedPortfolioAllocator(max_single_weight=0.10, max_sector_weight=0.25)
    alloc_df = allocator.allocate(
        predictions_df=ens_df,
        prices_dict=prices_dict,
        total_portfolio_value=100_000_000.0,
        regime="BEAR_HIGH_VOL",
        sector_map=sector_map,
        top_n=10,
    )
    assert not alloc_df.empty
    assert float(alloc_df["weight"].sum()) <= 0.30

    weight_map = dict(zip(alloc_df["symbol"].astype(str), alloc_df["weight"].astype(float)))
    top_preds = []
    for row in alloc_df.itertuples():
        sym = str(row.symbol)
        s_row = scores_df[scores_df["symbol"] == sym].iloc[0]
        top_preds.append(
            {
                "symbol": sym,
                "market": str(s_row["market"]),
                "close_price": float(s_row["close"]),
                "adv": float(s_row["adv"]),
                "volatility_20d": float(s_row["volatility_20d"]),
                "expected_return": float(row.predicted_return) / 100.0,
            }
        )

    oms = ExecutionOMSEngine(db_path=str(tmp_path / "gate8.db"))
    plans = oms.generate_order_plan(
        top_predictions=top_preds,
        portfolio_weights=weight_map,
        total_capital=100_000_000.0,
        crisis_level="ACTIVE",
        regime_label="BEAR_HIGH_VOL",
        use_leland_buffer=False,
        prices_dict=prices_dict,
    )
    actions = {p["action"] for p in plans}
    assert "BUY_HEDGE" in actions


def test_pair_f1_f3_multi_market_scoring_and_sector_cap_redistribution() -> None:
    """Pair F1 x F3: Multi-market scoring + top_n + PortfolioAllocator sector-cap surplus redistribution."""
    scores_df, prices_dict, sector_map = make_strategy_scores_and_prices(n_days=70, seed=63)
    ens = EnsembleScoringEngine(config=None)
    scored = ens.calculate_ensemble_score(regime="BULL_LOW_VOL", scores_df=scores_df, prices_dict=prices_dict)
    top_syms = scored["symbol"].head(16).tolist()

    # Overweight Technology intentionally to force sector-cap clipping & redistribution
    raw_weights: Dict[str, float] = {}
    for s in top_syms:
        raw_weights[s] = 0.14 if sector_map[s] == "Technology" else 0.04
    tot = sum(raw_weights.values())
    raw_weights = {s: w / tot for s, w in raw_weights.items()}

    pa = PortfolioAllocator()
    constrained = pa.apply_sector_and_factor_constraints(
        weights=raw_weights,
        sector_map=sector_map,
        regime="SIDEWAYS_LOW_VOL",
        max_sector_cap=0.25,
        renormalize=True,
    )
    sec_sums: Dict[str, float] = {}
    for s, w in constrained.items():
        sec_sums[sector_map[s]] = sec_sums.get(sector_map[s], 0.0) + w
    assert all(tot_s <= 0.25 + 1e-6 for tot_s in sec_sums.values())
    assert sum(constrained.values()) <= 1.0 + 1e-6
    assert sum(constrained.values()) > 0.50


def test_pair_f1_f2_f3_stop_loss_delisting_exit_friction_and_redeployment() -> None:
    """Pair F1 x F2 x F3: Stop-loss drop + mid-sim delisting + subsequent rebalance redeployment."""
    panel = make_multi_stock_panel(
        n_days=140,
        drift_annual=0.22,
        vol_annual=0.10,
        delist_symbol_idx=1,  # MSFT delists mid-sim
        delist_day_idx=95,
        terminal_loss_pct=-1.0,
        seed=64,
    )
    # Inject a sharp >10% single-day drop on AAPL (symbol 0) at bar 85 to trigger stop_loss_pct=0.06,
    # followed by continued multi-day drawdown on bars 86+ so T+1 causal stop-out avoids deeper losses.
    sym_drop = panel.symbols[0]
    df_drop = panel.price_tensor[sym_drop].copy()
    decay_tail = pd.Series(
        [0.85 * (0.93 ** min(k, 10)) for k in range(1, len(df_drop) - 85)],
        index=df_drop.index[86:],
        dtype=float,
    )
    for col in ("close", "open", "high", "low"):
        col_idx = df_drop.columns.get_loc(col)
        df_drop.iloc[85, col_idx] *= 0.85
        df_drop.iloc[86:, col_idx] = df_drop.iloc[86:, col_idx].astype(float) * decay_tail
    panel.price_tensor[sym_drop] = df_drop

    bt = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        rebalance_freq_days=10,
        stop_loss_pct=0.06,
        strict_pit=True,
    )
    bt._panel = panel
    res = bt.run_backtest()

    # Differential control with stop_loss_pct=0.0: mutating stop-loss off must fail this test.
    bt_nostop = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        rebalance_freq_days=10,
        stop_loss_pct=0.0,
        strict_pit=True,
    )
    bt_nostop._panel = panel
    res_nostop = bt_nostop.run_backtest()

    assert any(r["bar_index"] < 85 and sym_drop in r["holdings"] for r in res.rebalance_records)
    assert res.final_equity > res_nostop.final_equity
    assert res.max_drawdown_pct >= res_nostop.max_drawdown_pct
    assert res.total_friction_bps > 0.0
    assert res.total_net_return_pct < res.total_gross_return_pct
    assert -100.0 <= res.max_drawdown_pct <= 0.0
    assert math.isfinite(res.sharpe_ratio)
    last_rebal = res.rebalance_records[-1]
    assert last_rebal["num_holdings"] > 0
    assert panel.symbols[1] not in last_rebal["holdings"]


def test_pair_f3_f4_e2e_lookahead_invariance_scoring_to_allocator() -> None:
    """Pair F3 x F4: Lookahead invariance from HistoricalStockUniverseBacktester.compute_alpha_scores -> Ensemble -> Allocator."""
    panel_a = make_multi_stock_panel(n_days=110, seed=65)
    panel_b = make_multi_stock_panel(n_days=110, seed=65)
    t_date = panel_a.dates[80]

    for sym, df in panel_b.price_tensor.items():
        df_mut = df.copy()
        df_mut.loc[df_mut.index >= t_date, "close"] *= 2.5
        df_mut.loc[df_mut.index >= t_date, "volume"] = 5.0
        panel_b.price_tensor[sym] = df_mut

    def _run_chain(p) -> Dict[str, float]:
        bt = HistoricalStockUniverseBacktester(strict_pit=True)
        alphas = bt.compute_alpha_scores(t_date, "BULL_LOW_VOL", panel=p)
        rows = []
        prices_causal: Dict[str, pd.DataFrame] = {}
        for s in p.symbols:
            sub = p.price_tensor[s]
            sub = sub[sub.index < t_date]
            if len(sub) < 10:
                continue
            prices_causal[s] = sub.rename(columns={"close": "Close"})
            a_val = float(alphas.get(s, 0.5))
            rows.append(
                {
                    "symbol": s,
                    "market": p.market_map[s],
                    "sector": p.sector_map[s],
                    "close": float(sub["close"].iloc[-1]),
                    "volume": float(sub["volume"].iloc[-1]),
                    "adv": float(sub["adv_20d"].iloc[-1]),
                    "volatility_20d": float(sub["volatility_20d"].iloc[-1]),
                    "reg_score": a_val,
                    "mq_score": a_val,
                }
            )
        cs_df = pd.DataFrame(rows)
        ens = EnsembleScoringEngine(config=None)
        scored = ens.calculate_ensemble_score(regime="BULL_LOW_VOL", scores_df=cs_df, prices_dict=prices_causal)
        alloc = UnifiedPortfolioAllocator(max_single_weight=0.10, max_sector_weight=0.25)
        out = alloc.allocate(
            predictions_df=scored,
            prices_dict=prices_causal,
            total_portfolio_value=100_000_000.0,
            regime="BULL_LOW_VOL",
            sector_map=p.sector_map,
            top_n=10,
        )
        return dict(zip(out["symbol"].astype(str), out["weight"].astype(float)))

    w_a = _run_chain(panel_a)
    w_b = _run_chain(panel_b)
    assert set(w_a.keys()) == set(w_b.keys())
    for sym in w_a:
        assert w_a[sym] == pytest.approx(w_b[sym], abs=1e-12)


def test_pair_f1_f4_allocator_leland_to_oms_no_double_buffer_handoff(tmp_path: Path) -> None:
    """Pair F1 x F4: UnifiedPortfolioAllocator (boundary Leland) -> OMS (use_leland_buffer=False) handoff."""
    scores_df, prices_dict, sector_map = make_strategy_scores_and_prices(n_days=80, seed=66)
    ens_df = EnsembleScoringEngine(config=None).calculate_ensemble_score(
        regime="BULL_LOW_VOL",
        scores_df=scores_df,
        prices_dict=prices_dict,
    )
    current_holdings = {"AAPL": {"weight": 0.08}, "005930": {"weight": 0.08}}

    alloc = UnifiedPortfolioAllocator(
        max_single_weight=0.10,
        max_sector_weight=0.25,
        rebalance_mode="boundary",
    )
    alloc_df = alloc.allocate(
        predictions_df=ens_df,
        prices_dict=prices_dict,
        total_portfolio_value=100_000_000.0,
        regime="BULL_LOW_VOL",
        current_holdings=current_holdings,
        sector_map=sector_map,
        top_n=12,
    )
    assert not alloc_df.empty

    weight_map = dict(zip(alloc_df["symbol"].astype(str), alloc_df["weight"].astype(float)))
    top_preds = []
    for row in alloc_df.itertuples():
        sym = str(row.symbol)
        s_row = scores_df[scores_df["symbol"] == sym].iloc[0]
        top_preds.append(
            {
                "symbol": sym,
                "market": str(s_row["market"]),
                "close_price": float(s_row["close"]),
                "adv": float(s_row["adv"]),
                "volatility_20d": float(s_row["volatility_20d"]),
                "expected_return": float(row.predicted_return) / 100.0,
            }
        )

    db_file = tmp_path / "handoff_trade_logs.db"
    oms = ExecutionOMSEngine(db_path=str(db_file), lot_size_krx=1)
    plans = oms.generate_order_plan(
        top_predictions=top_preds,
        portfolio_weights=weight_map,
        current_holdings={"AAPL": 0.08, "005930": 0.08},
        total_capital=100_000_000.0,
        crisis_level="NORMAL",
        regime_label="BULL_LOW_VOL",
        use_leland_buffer=False,
        prices_dict=prices_dict,
    )
    assert len(plans) >= 1
    assert all(isinstance(p["quantity"], int) and p["quantity"] >= 1 for p in plans)
    assert db_file.exists()
    with sqlite3.connect(str(db_file)) as conn:
        db_cnt = conn.execute("SELECT COUNT(*) FROM order_plans").fetchone()[0]
    assert db_cnt == len(plans)
