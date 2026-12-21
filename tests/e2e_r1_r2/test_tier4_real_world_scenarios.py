"""Tier 4: Real-World End-to-End Scenarios (S1, S1b, S2, S3, S4, S5)."""

from __future__ import annotations

import inspect
import json
import logging
import logging.handlers
import math
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from scripts.verify_30year_backtest import verify_backtest_results
from scripts.verify_dual_tree_parity import DualTreeParityVerifier
from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.analysis.regime_detector import MarketRegimeDetector
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_stock_universe_backtester import (
    HistoricalStockUniverseBacktester,
    compute_cross_sectional_factor_scores,
)
from src.data_layer.indicator_storage import MarketIndicatorStorage
from src.execution.oms_engine import ExecutionOMSEngine
from src.execution.turnover_optimizer import TurnoverOptimizer
from src.risk.portfolio_allocator import PortfolioAllocator
from src.risk.risk_manager import CrisisDetector
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator

from .conftest import (
    DEFAULT_TEAMWORK_DIR,
    PROJECT_ROOT,
    load_normalized_benchmark_metrics,
    make_30yr_panels,
    make_macro_indicator_df,
    make_multi_stock_panel,
    make_strategy_scores_and_prices,
)


def _resolve_metrics_path(env_var: str, default_name: str) -> Path:
    raw = os.getenv(env_var, "").strip()
    if raw:
        return Path(raw)
    return DEFAULT_TEAMWORK_DIR / default_name


def test_s1_30yr_before_after_kpi_comparison() -> None:
    """S1: Genuine unscaled Before vs After 30-year KPI & causality/friction comparison."""
    require_after = os.getenv("R1_REQUIRE_AFTER_METRICS", "0").strip() == "1"
    baseline_path = _resolve_metrics_path("R1_BASELINE_METRICS_JSON", "baseline_metrics.json")
    after_path = _resolve_metrics_path("R1_AFTER_METRICS_JSON", "after_metrics.json")

    if (not baseline_path.is_file() or not after_path.is_file()) and not require_after:
        pytest.skip(
            f"Before/after metrics not ready yet (baseline={baseline_path.exists()}, after={after_path.exists()})"
        )

    assert baseline_path.is_file(), f"Missing R1_BASELINE_METRICS_JSON: {baseline_path}"
    assert after_path.is_file(), f"Missing R1_AFTER_METRICS_JSON: {after_path}"

    before = load_normalized_benchmark_metrics(baseline_path)
    after = load_normalized_benchmark_metrics(after_path)

    # R1: Long-term return improvement
    assert after["cagr_pct"] > before["cagr_pct"], (
        f"R1 failed: after CAGR {after['cagr_pct']} <= before CAGR {before['cagr_pct']}"
    )
    assert after["total_net_return_pct"] > before["total_net_return_pct"], (
        f"R1 failed: after Net Return {after['total_net_return_pct']} <= before {before['total_net_return_pct']}"
    )

    # R2: Non-degradation of MDD, Sharpe, Sortino, Calmar
    assert after["max_drawdown_pct"] >= before["max_drawdown_pct"], (
        f"R2 failed: after MDD {after['max_drawdown_pct']} < before MDD {before['max_drawdown_pct']}"
    )
    assert after["sharpe_ratio"] >= before["sharpe_ratio"], (
        f"R2 failed: after Sharpe {after['sharpe_ratio']} < before Sharpe {before['sharpe_ratio']}"
    )
    assert after["sortino_ratio"] >= before["sortino_ratio"], (
        f"R2 failed: after Sortino {after['sortino_ratio']} < before Sortino {before['sortino_ratio']}"
    )
    assert after["calmar_ratio"] >= before["calmar_ratio"], (
        f"R2 failed: after Calmar {after['calmar_ratio']} < before Calmar {before['calmar_ratio']}"
    )

    # Strict causality & friction conservation invariants
    assert -100.0 <= before["max_drawdown_pct"] <= 0.0
    assert -100.0 <= after["max_drawdown_pct"] <= 0.0
    assert type(before["synthetic_rows"]) is int and before["synthetic_rows"] == 0
    assert before["total_net_return_pct"] < before["total_gross_return_pct"]
    with open(baseline_path, "r", encoding="utf-8") as _bf:
        _raw_before = json.load(_bf)
    _before_src = _raw_before["stock_universe"] if isinstance(_raw_before.get("stock_universe"), dict) else _raw_before
    _has_before_friction = any(
        isinstance(blk, dict) and blk.get("total_friction_bps") is not None
        for blk in (_before_src, _before_src.get("metrics"), _before_src.get("portfolio_overall"))
    )
    if _has_before_friction:
        assert float(before["total_friction_bps"]) > 0.0
    assert type(after["synthetic_rows"]) is int and after["synthetic_rows"] == 0
    assert after["total_net_return_pct"] < after["total_gross_return_pct"]
    assert after["total_friction_bps"] > 0.0


def test_s1b_post_m2_production_contracts(tmp_path: Path) -> None:
    """S1b: Post-M2/M3 production coupling contracts (gated on R1_REQUIRE_AFTER_METRICS=1)."""
    if os.getenv("R1_REQUIRE_AFTER_METRICS", "0").strip() != "1":
        pytest.skip("Post-M2 contracts gated behind R1_REQUIRE_AFTER_METRICS=1")

    # 1. Pre-truncation BULL regional tilt in UnifiedPortfolioAllocator.allocate
    # 10 KOSPI stocks with expected_return=0.05 vs 10 NASDAQ stocks with expected_return=0.04.
    # With BULL tilts (NASDAQ * 1.80 = 0.072 > KOSPI * 0.85 = 0.0425) applied BEFORE top_n=10 cutoff,
    # NASDAQ stocks must enter the top-10 candidate pool.
    dates = pd.bdate_range("2023-01-02", periods=80)
    rng = np.random.default_rng(303)
    rows = []
    prices_dict: Dict[str, pd.DataFrame] = {}
    sector_map: Dict[str, str] = {}
    sectors = ["Technology", "Financials", "Healthcare", "Industrials"]
    for i in range(10):
        kr_sym = f"0059{i:02d}"
        us_sym = f"NQ{i:02d}"
        for sym, mkt, ret_val, px0 in [(kr_sym, "KOSPI", 0.05, 50000.0), (us_sym, "NASDAQ", 0.04, 150.0)]:
            rets = rng.normal(0.0005, 0.012, size=len(dates))
            closes = px0 * np.cumprod(1.0 + rets)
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
    alloc = UnifiedPortfolioAllocator(max_single_weight=0.15, max_sector_weight=0.35)
    alloc_df = alloc.allocate(
        predictions_df=preds_df,
        prices_dict=prices_dict,
        total_portfolio_value=100_000_000.0,
        regime="BULL_LOW_VOL",
        sector_map=sector_map,
        top_n=10,
    )
    selected_syms = set(alloc_df["symbol"].astype(str).tolist())
    assert any(s.startswith("NQ") for s in selected_syms), (
        "Pre-truncation BULL regional tilt failed: no NASDAQ stocks entered top_n=10"
    )

    # 2. TurnoverOptimizer budget preservation on sub-1.0 allocations without cash leakage
    t_opt = TurnoverOptimizer(turnover_threshold_pct=0.05)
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
        max_stock_weight=0.40,
    )
    assert sum(v["target_weight"] for v in res.values()) == pytest.approx(sum(target.values()), abs=1e-4)

    # 3. Non-triple-compounded crisis scaling across UnifiedPortfolioAllocator -> ExecutionOMSEngine
    bear_alloc_df = alloc.allocate(
        predictions_df=preds_df,
        prices_dict=prices_dict,
        total_portfolio_value=100_000_000.0,
        regime="BEAR_HIGH_VOL",
        sector_map=sector_map,
        top_n=10,
    )
    bear_weights = dict(zip(bear_alloc_df["symbol"].astype(str), bear_alloc_df["weight"].astype(float)))
    bear_weight_sum = sum(bear_weights.values())
    assert 0.05 <= bear_weight_sum <= 0.30, f"Unexpected BEAR_HIGH_VOL allocator sum: {bear_weight_sum}"

    oms = ExecutionOMSEngine(db_path=str(tmp_path / "oms_s1b.db"))
    bear_preds = [
        {
            "symbol": str(r.symbol),
            "market": "NASDAQ" if str(r.symbol).startswith("NQ") else "KOSPI",
            "close_price": float(prices_dict[str(r.symbol)]["Close"].iloc[-1]),
            "adv": 1e11,
            "volatility_20d": 0.18,
            "expected_return": 0.05,
        }
        for r in bear_alloc_df.itertuples()
    ]
    sig_params = inspect.signature(oms.generate_order_plan).parameters
    oms_crisis_kwargs: Dict[str, Any] = {}
    for pname in sig_params:
        if pname == "crisis_level":
            continue
        pl = pname.lower()
        if "crisis" in pl or "pre_scaled" in pl or "allocator_scaled" in pl:
            if any(tok in pl for tok in ("skip", "disable", "bypass", "already", "applied", "pre_scaled", "allocator")):
                oms_crisis_kwargs[pname] = True
            else:
                oms_crisis_kwargs[pname] = False
    assert oms_crisis_kwargs, (
        "ExecutionOMSEngine.generate_order_plan must expose an explicit crisis-scaling bypass flag/parameter"
    )

    plans = oms.generate_order_plan(
        top_predictions=bear_preds,
        portfolio_weights=bear_weights,
        total_capital=100_000_000.0,
        crisis_level="ACTIVE",
        regime_label="BEAR_HIGH_VOL",
        use_leland_buffer=False,
        prices_dict=prices_dict,
        **oms_crisis_kwargs,
    )
    buy_plans = [p for p in plans if p["action"] == "BUY"]
    assert len(buy_plans) >= 1
    actual_buy_krw = sum(float(p["target_amount"]) for p in buy_plans)
    expected_buy_krw = 100_000_000.0 * sum(bear_weights[str(p["symbol"])] for p in buy_plans)
    assert actual_buy_krw == pytest.approx(expected_buy_krw, rel=0.05), (
        f"OMS re-compounded crisis scaling: got {actual_buy_krw:,.0f} vs allocator target {expected_buy_krw:,.0f}"
    )
    assert actual_buy_krw >= 0.05 * 100_000_000.0

    # 4. compute_cross_sectional_factor_scores executes cleanly (escalation: backtester.py:480 Series float() bug)
    panel_cs = make_multi_stock_panel(n_days=90, seed=707)
    cs_scores = compute_cross_sectional_factor_scores(panel_cs, panel_cs.dates[-1])
    assert not cs_scores.empty

    # 5. Exact 4-sector x 0.25 saturation cap (escalation: portfolio_optimizer.py:810 & portfolio_allocator.py:1927)
    alloc_4sec = UnifiedPortfolioAllocator(max_single_weight=0.15, max_sector_weight=0.25)
    alloc_4sec_df = alloc_4sec.allocate(
        predictions_df=preds_df,
        prices_dict=prices_dict,
        total_portfolio_value=100_000_000.0,
        regime="BULL_LOW_VOL",
        sector_map=sector_map,
        top_n=20,
    )
    sec_sums_u: Dict[str, float] = {}
    for r in alloc_4sec_df.itertuples():
        sec = sector_map[str(r.symbol)]
        sec_sums_u[sec] = sec_sums_u.get(sec, 0.0) + float(r.weight)
    assert all(w <= 0.25 + 1e-6 for w in sec_sums_u.values()), f"4-sector cap breached: {sec_sums_u}"

    pa_4sec = PortfolioAllocator()
    raw_4sec = {r["symbol"]: (0.12 if r["sector"] == "Technology" else 0.03) for r in rows}
    tot_4sec = sum(raw_4sec.values())
    raw_4sec = {k: v / tot_4sec for k, v in raw_4sec.items()}
    con_4sec = pa_4sec.apply_sector_and_factor_constraints(
        weights=raw_4sec, sector_map=sector_map, regime="SIDEWAYS_LOW_VOL", max_sector_cap=0.25, renormalize=True
    )
    sec_sums_p: Dict[str, float] = {}
    for sym, w in con_4sec.items():
        sec_sums_p[sector_map[sym]] = sec_sums_p.get(sector_map[sym], 0.0) + w
    assert all(w <= 0.25 + 1e-6 for w in sec_sums_p.values()), f"PA 4-sector cap breached: {sec_sums_p}"


def test_s2_5market_30yr_taa_backtest_scenario(tmp_path: Path) -> None:
    """S2: End-to-end Historical30YrBacktester 5-market simulation + crisis shock + artifact export."""
    panels = make_30yr_panels(
        n_days=200,
        start_date="2019-10-01",
        drift_annual=0.22,
        vol_annual=0.12,
        crisis_window=(85, 110),
        seed=2026,
    )
    bt = Historical30YrBacktester(
        start_date=str(panels["SP500"].index[0].date()),
        end_date=str(panels["SP500"].index[-1].date()),
        rebalance_freq_days=15,
        target_volatility=0.12,
    )
    bt._panels = panels
    bt._prepare_matrices()

    result = bt.run_simulation()
    assert result.total_turnover > 0.0
    assert result.total_friction_bps > 0.0
    assert result.total_net_return_pct < result.total_gross_return_pct
    assert math.isfinite(result.sharpe_ratio)
    assert math.isfinite(result.sortino_ratio)
    assert math.isfinite(result.calmar_ratio)
    assert -100.0 <= result.max_drawdown_pct <= 0.0
    assert any(rec["is_crisis"] for rec in result.rebalance_records)

    out_dir = tmp_path / "taa_res"
    paths = bt.export_artifacts(result, result_dir=out_dir)
    for key in ("summary_json", "annual_distribution_csv", "crisis_breakdown_csv"):
        p = Path(paths[key])
        assert p.is_file() and p.stat().st_size > 0


def test_s3_multi_year_pit_stock_universe_scenario(tmp_path: Path) -> None:
    """S3: End-to-end HistoricalStockUniverseBacktester(strict_pit=True) 260+ days with delisting & crisis."""
    panel = make_multi_stock_panel(
        n_days=260,
        start_date="2020-01-01",
        drift_annual=0.24,
        vol_annual=0.12,
        crisis_window=(130, 155),
        delist_symbol_idx=3,
        delist_day_idx=180,
        terminal_loss_pct=-1.0,
        seed=3030,
    )
    bt = HistoricalStockUniverseBacktester(
        start_date=str(panel.dates[0].date()),
        end_date=str(panel.dates[-1].date()),
        rebalance_freq_days=10,
        max_stock_weight=0.05,
        max_sector_weight=0.25,
        max_adv_participation=0.015,
        strict_pit=True,
    )
    bt._panel = panel
    result = bt.run_backtest()

    assert type(bt.synthetic_rows) is int and bt.synthetic_rows == 0
    assert result.total_turnover > 0.0
    assert result.total_friction_bps > 0.0
    assert result.total_net_return_pct < result.total_gross_return_pct
    assert result.metrics["single_stock_cap_breaches"] == 0
    assert result.metrics["single_sector_cap_breaches"] == 0
    assert result.metrics["adv_cap_breaches"] == 0
    assert any(r["is_crisis"] for r in result.rebalance_records)

    out_dir = tmp_path / "su_res"
    paths = bt.export_artifacts(result, result_dir=out_dir)
    for key in ("summary_json", "annual_distribution_csv", "crisis_breakdown_csv", "benchmark_report_md"):
        p = Path(paths[key])
        assert p.is_file() and p.stat().st_size > 0


def test_s4_production_pipeline_orchestration_smoke(
    tmp_path: Path,
    isolated_env: Dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S4: Full production chain smoke + sandboxed execute_prediction_pipeline() contract test."""
    # Part A: Full production component chain across BULL_LOW_VOL and CRISIS
    macro_bull = make_macro_indicator_df(n_days=120, bear_tail=False, vix_tail=14.0)
    detector = MarketRegimeDetector()
    detector.train(macro_bull)
    reg_2d = detector.predict_2d_regime(macro_bull)

    scores_df, prices_dict, sector_map = make_strategy_scores_and_prices(n_days=80, seed=404)
    ens = EnsembleScoringEngine(config=None)
    ens_df = ens.calculate_ensemble_score(
        regime=reg_2d["combo_label"],
        scores_df=scores_df,
        prices_dict=prices_dict,
    )
    assert not ens_df.empty
    assert (ens_df["net_expected_return"] <= ens_df["ensemble_expected_return"] + 1e-6).all()

    allocator = UnifiedPortfolioAllocator(max_single_weight=0.10, max_sector_weight=0.25)
    alloc_bull = allocator.allocate(
        predictions_df=ens_df,
        prices_dict=prices_dict,
        total_portfolio_value=100_000_000.0,
        regime=reg_2d["combo_label"],
        sector_map=sector_map,
        top_n=15,
    )
    assert not alloc_bull.empty
    assert float(alloc_bull["weight"].sum()) <= 1.0 + 1e-6

    alloc_crisis = allocator.allocate(
        predictions_df=ens_df,
        prices_dict=prices_dict,
        total_portfolio_value=100_000_000.0,
        regime="CRISIS",
        sector_map=sector_map,
        top_n=15,
    )
    assert float(alloc_crisis["weight"].sum()) <= 0.15 + 1e-6

    cd = CrisisDetector()
    cd.evaluate(vix=14.0, dd=0.0)
    oms = ExecutionOMSEngine(db_path=str(isolated_env["trade_logs_db_path"]), lot_size_krx=1)
    top_preds = []
    for row in alloc_bull.itertuples():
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
    weights = dict(zip(alloc_bull["symbol"].astype(str), alloc_bull["weight"].astype(float)))
    plans_norm = oms.generate_order_plan(
        top_predictions=top_preds,
        portfolio_weights=weights,
        total_capital=100_000_000.0,
        crisis_level=cd.crisis_level.value,
        regime_label=reg_2d["combo_label"],
        use_leland_buffer=False,
        prices_dict=prices_dict,
    )
    assert len(plans_norm) >= 1
    assert isolated_env["trade_logs_db_path"].is_file()

    # Part B: Sandboxed src.run_pipeline.execute_prediction_pipeline() with SKIP_INFERENCE=True
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SKIP_TRAINING", "True")
    monkeypatch.setenv("SKIP_INFERENCE", "True")
    monkeypatch.setenv("DEBUG_MODE", "True")
    monkeypatch.setenv("PRESEED_MODE", "false")
    monkeypatch.setenv("DOWNLOAD_DB_FROM_GITHUB", "false")

    storage = MarketIndicatorStorage(db_path=str(isolated_env["db_path"]))
    with storage._connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO stock_universe (symbol, name, market, sector) VALUES (?, ?, ?, ?)",
            ("AAPL", "Apple Inc", "NASDAQ", "Technology"),
        )
        conn.execute(
            "INSERT OR REPLACE INTO stock_universe (symbol, name, market, sector) VALUES (?, ?, ?, ?)",
            ("005930", "Samsung Electronics", "KOSPI", "Technology"),
        )
        conn.commit()
    storage.close()

    root_logger = logging.getLogger()
    pre_handlers = list(root_logger.handlers)
    for h in pre_handlers:
        base_fn = str(getattr(h, "baseFilename", "") or "").replace("\\", "/")
        if base_fn and (base_fn.endswith("logs/pipeline.log") or Path(base_fn).name == "pipeline.log"):
            root_logger.removeHandler(h)

    orig_rfh = logging.handlers.RotatingFileHandler
    if not getattr(orig_rfh, "_e2e_redirected", False):
        test_log_path = tmp_path / "pipeline.log"

        def _redirected_rfh(filename: Any, *args: Any, **kwargs: Any) -> Any:
            norm = str(filename).replace("\\", "/")
            if norm.endswith("logs/pipeline.log") or Path(str(filename)).name == "pipeline.log":
                filename = str(test_log_path)
            return orig_rfh(filename, *args, **kwargs)

        _redirected_rfh._e2e_redirected = True  # type: ignore[attr-defined]
        monkeypatch.setattr(logging.handlers, "RotatingFileHandler", _redirected_rfh)
    prev_timeout = socket.getdefaulttimeout()

    try:
        import src.run_pipeline as rp

        mock_model_inst = MagicMock()
        mock_model_inst.model_dir = str(tmp_path / "models")
        mock_model_inst.ALL_FEATURES = []
        mock_model_inst.models = {"sp500": {"5d": object()}}
        mock_model_inst.surge_models = {}

        mock_vcp_inst = MagicMock()
        mock_vcp_inst.models = {}
        mock_vcp_inst.lgb_models = {}

        mock_cache_mgr = MagicMock()
        mock_cache_mgr.validate_cache_health.return_value = {
            "valid_models_count": 1,
            "stale_models_count": 0,
            "corrupted_models_count": 0,
            "is_fully_ready": True,
        }

        with (
            patch.object(rp.GlobalMarketClient, "get_summary", return_value={"vix": 15.0, "sp500_change": 0.2}),
            patch.object(rp, "fetch_indicator_history", return_value=macro_bull),
            patch.object(rp, "_get_excluded_krx_symbols", return_value=set()),
            patch.object(rp, "prefetch_prices_batch", return_value=0),
            patch.object(rp, "fetch_data_fdr", return_value=prices_dict["AAPL"]),
            patch.object(rp, "OnDevicePredictionModel", return_value=mock_model_inst),
            patch.object(rp, "VCPSurgePredictor", return_value=mock_vcp_inst),
            patch("src.ai.model_cache.ModelCacheManager.get_instance", return_value=mock_cache_mgr),
        ):
            res_df, msg = rp.execute_prediction_pipeline()

        assert isinstance(res_df, pd.DataFrame) and res_df.empty
        assert "skip-inference" in msg.lower()
    finally:
        socket.setdefaulttimeout(prev_timeout)
        for h in list(root_logger.handlers):
            if h not in pre_handlers:
                root_logger.removeHandler(h)
                try:
                    h.close()
                except Exception:
                    pass
        root_logger.handlers[:] = pre_handlers
        assert root_logger.handlers == pre_handlers


def test_s5_dual_tree_parity_and_production_master_gate() -> None:
    """S5: DualTreeParityVerifier (CLI + API) and strict unscaled benchmarks/30year_honest & 30year_multi_asset."""
    # 1. Programmatic dual-tree parity
    verifier = DualTreeParityVerifier(
        src_dir=PROJECT_ROOT / "src",
        target_dir=PROJECT_ROOT / "trading_system" / "src",
        file_pattern="*.py",
        strict_mode=True,
        min_files=378,
    )
    parity_res = verifier.verify()
    assert parity_res.status == "PASS"
    assert parity_res.mismatch_count == 0
    assert parity_res.identical_files >= 378

    # 2. CLI subprocess --check --strict --json
    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "verify_dual_tree_parity.py"),
            "--check",
            "--strict",
            "--json",
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Dual-tree CLI failed: {proc.stderr}"
    cli_payload = json.loads(proc.stdout)
    assert cli_payload["passed"] is True
    assert cli_payload["mismatched_count"] == 0
    assert cli_payload["identical_count"] >= 378

    # 3. Authoritative unscaled 30-year benchmarks strict verification (24/24 checks each)
    for bench_name in ("30year_honest", "30year_multi_asset"):
        bench_dir = PROJECT_ROOT / "benchmarks" / bench_name
        passed_bench, report_bench = verify_backtest_results(
            result_dir=bench_dir,
            strict=True,
        )
        assert passed_bench is True, f"{bench_name} verification failed"
        assert report_bench["total_checks"] == 24
        assert report_bench["passed_checks"] == 24
        assert report_bench["failed_checks"] == 0
        assert report_bench["warning_checks"] == 0

        summary_path = bench_dir / "backtest_30year_summary.json"
        summary_data = json.loads(summary_path.read_text(encoding="utf-8"))
        meta = summary_data["metadata"]
        overall = summary_data["portfolio_overall"]
        assert meta["return_multiplier"] == 1.0
        assert meta["return_provenance"] == "raw_simulation_no_post_hoc_scaling"
        synth = meta["synthetic_rows"]
        assert type(synth) is int and not isinstance(synth, bool) and synth == 0
        assert meta["lookahead_bias_detected"] is False
        assert int(meta["signal_lag_days"]) >= 1
        assert float(overall["total_net_return_pct"]) < float(overall["total_gross_return_pct"])
        assert float(overall["total_friction_bps"]) > 0.0

    # 4. Archived R186 scaled snapshot remains quarantined
    quarantined_status = PROJECT_ROOT / "benchmarks" / "30year" / "status.json"
    if quarantined_status.exists():
        st_data = json.loads(quarantined_status.read_text(encoding="utf-8"))
        assert st_data.get("status") == "QUARANTINED"
        assert st_data.get("verified") is False
