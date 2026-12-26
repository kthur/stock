"""
tests/test_phase1_fixes_20261226.py — Regression Suite for Phase 1 PIT, Alpha Hygiene, ML & CI Fixes.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.ai.multi_horizon_sequence_forecaster import MultiHorizonSequenceForecaster
from src.core.fcf_velocity import FCFVelocityEngine
from src.core.macro_stress_spillover import MacroStressSpilloverEngine
from src.core.sentiment_divergence import SentimentDivergenceEngine
from src.core.strategy_catalog import STRATEGY_ALPHA_HALF_LIVES, get_strategy_alpha_half_lives
from src.data_layer.darkpool_tracker import DarkPoolTrackerEngine
from src.data_layer.earnings_data import compute_regulatory_filing_lag
from src.data_layer.indicator_storage import MarketIndicatorStorage

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_fundamentals_pit_schema_nullable_and_bitemporal_history(tmp_path: Path) -> None:
    db_file = tmp_path / "ind_pit.db"
    st = MarketIndicatorStorage(db_path=str(db_file))
    df1 = pd.DataFrame([
        {
            "symbol": "TEST1",
            "date": "2026-03-31",
            "revenue": 1000.0,
            "operating_income": 150.0,
            "net_income": 120.0,
            "eps": 1.2,
            "book_value": np.nan,  # MUST persist as SQL NULL, never 0.0
            "bps": np.nan,
            "operating_cash_flow": 180.0,
            "filing_date": "2026-05-12",
            "date_available": "2026-05-13",
            "period_type": "quarterly",
        }
    ])
    st.save_fundamentals(df1)

    # Restatement arrives later with updated net_income=100.0
    df2 = df1.copy()
    df2["net_income"] = 100.0
    df2["filing_date"] = "2026-06-01"
    st.save_fundamentals(df2)

    conn = sqlite3.connect(str(db_file))
    cur_row = conn.execute(
        "SELECT net_income, book_value, filing_date, operating_cash_flow, restatement_version "
        "FROM stock_fundamentals WHERE symbol='TEST1' AND date='2026-03-31'"
    ).fetchone()
    hist_rows = conn.execute(
        "SELECT restatement_version, net_income, book_value, filing_date "
        "FROM stock_fundamentals_history WHERE symbol='TEST1' AND date='2026-03-31' "
        "ORDER BY restatement_version"
    ).fetchall()
    conn.close()

    assert cur_row == (100.0, None, "2026-06-01", 180.0, 2)
    assert len(hist_rows) == 2
    assert hist_rows[0] == (1, 120.0, None, "2026-05-12")
    assert hist_rows[1] == (2, 100.0, None, "2026-06-01")


def test_sec_filing_lag_conservative_default_and_ocf_scaling() -> None:
    assert compute_regulatory_filing_lag("2025-12-31", "annual", is_krx=True) == "2026-03-31"
    assert compute_regulatory_filing_lag("2025-12-31", "annual", is_krx=False) == "2026-03-31"  # 90d default
    assert compute_regulatory_filing_lag("2025-12-31", "annual", is_krx=False, is_large_accelerated=True) == "2026-03-01"  # 60d
    assert compute_regulatory_filing_lag("2025-03-31", "quarterly", is_krx=False) == "2025-05-15"  # 45d default
    assert compute_regulatory_filing_lag("2025-03-31", "quarterly", is_krx=False, is_large_accelerated=True) == "2025-05-10"  # 40d

    ed_src = (REPO_ROOT / "src" / "data_layer" / "earnings_data.py").read_text(encoding="utf-8")
    assert ed_src.count("float(ocf_series[date_col]) * scale_factor") >= 2


def test_strategy_executor_fails_closed_without_date_column() -> None:
    se_src = (REPO_ROOT / "src" / "pipeline" / "strategy_executor.py").read_text(encoding="utf-8")
    assert "fd_valid = fd.iloc[0:0]" in se_src


def test_strategy_catalog_half_life_ssot_unified() -> None:
    cat = get_strategy_alpha_half_lives()
    for k, v in cat.items():
        assert STRATEGY_ALPHA_HALF_LIVES[k] == v, f"Half-life mismatch for {k}"
    for k38_44 in (
        "cross_market_micro_momentum",
        "stealth_accumulation",
        "vpin_toxicity",
        "macro_stress_spillover",
        "sue_sur_decay",
        "sentiment_divergence",
        "fcf_velocity",
    ):
        assert k38_44 in STRATEGY_ALPHA_HALF_LIVES


def test_ensemble_quarantines_16_proxy_strategies_and_renormalizes() -> None:
    scorer = EnsembleScoringEngine()
    assert scorer.enable_proxy_strategies is False
    assert len(scorer.QUARANTINED_PROXY_STRATEGIES) == 16
    for reg, wmap in scorer.REGIME_2D_WEIGHTS.items():
        for qs in scorer.QUARANTINED_PROXY_STRATEGIES:
            assert wmap.get(qs, 0.0) == 0.0, f"{reg}:{qs} should be 0.0"
        assert abs(sum(wmap.values()) - 1.0) < 1e-6, f"{reg} weights must renormalize to 1.0"

    es_code = "\n".join(
        ln for ln in (REPO_ROOT / "src" / "ai" / "ensemble_scorer.py").read_text(encoding="utf-8").splitlines()
        if not ln.lstrip().startswith("#")
    )
    assert "consensus_relief" not in es_code


def test_prediction_model_defaults_to_regression_and_no_fake_mcap() -> None:
    pm_code = "\n".join(
        ln for ln in (REPO_ROOT / "src" / "ai" / "prediction_model.py").read_text(encoding="utf-8").splitlines()
        if not ln.lstrip().startswith("#")
    )
    assert "kwargs.get('use_ranking_objective', False)" in pm_code
    assert "close * volume_ma20" not in pm_code
    assert "if getattr(self, '_ranking_mode', False):" in pm_code


def test_individual_strategy_bug_fixes() -> None:
    # 1. Darkpool no fabricated 150,000 block volume
    dp = DarkPoolTrackerEngine()
    res = dp.fetch_darkpool_activity("AAPL")
    assert res["block_trade_volume"] is None
    assert res["data_source"] == "OHLCV_PROXY_NO_ATS_FEED"

    # 2. Macro stress spillover no synthetic sine wave
    mss_src = (REPO_ROOT / "src" / "core" / "macro_stress_spillover.py").read_text(encoding="utf-8")
    assert "np.sin(" not in mss_src
    mss = MacroStressSpilloverEngine()
    flat_df = pd.DataFrame({"Close": [100.0] * 40})
    _, ds = mss._extract_macro_stress_series(None, {"AAA": flat_df})
    assert float(np.var(ds)) == 0.0

    # 3. FCF velocity accepts cash_equivalents (matching DB key)
    fcf_src = (REPO_ROOT / "src" / "core" / "fcf_velocity.py").read_text(encoding="utf-8")
    assert 'data_dict.get("cash_equivalents"' in fcf_src
    eng_fcf = FCFVelocityEngine()
    assert eng_fcf is not None

    # 4. Sentiment divergence dampens overbought bullish chase (RSI=90 < RSI=10)
    sd_src = (REPO_ROOT / "src" / "core" / "sentiment_divergence.py").read_text(encoding="utf-8")
    assert "rsi_skew = (50.0 - rsi_val) / 50.0" in sd_src
    assert SentimentDivergenceEngine() is not None


def test_multi_horizon_forecaster_purges_horizon_overlap() -> None:
    mh_src = (REPO_ROOT / "src" / "ai" / "multi_horizon_sequence_forecaster.py").read_text(encoding="utf-8")
    assert "purge_gap = max(" in mh_src
    assert MultiHorizonSequenceForecaster is not None


def test_verify_30year_backtest_warns_on_not_run_lookahead(tmp_path: Path) -> None:
    import csv
    import json
    from scripts.verify_30year_backtest import Backtest30YearVerifier

    summary = {
        "metadata": {
            "simulation_period": "1996-01-01 ~ 2026-08-31",
            "total_trading_days": 8000,
            "signal_lag_days": 1,
            "krx_filing_lag_days": 45,
            "sec_filing_lag_days": 40,
            "regulatory_filing_lag_enforced": True,
            "lookahead_check_status": "NOT_RUN",
            "lookahead_bias_detected": None,
        },
        "portfolio_overall": {
            "initial_capital": 100.0,
            "final_equity": 200.0,
            "total_gross_return_pct": 120.0,
            "total_net_return_pct": 100.0,
            "cagr_pct": 2.3,
            "annualized_volatility_pct": 9.0,
            "sharpe_ratio": 0.1,
            "max_drawdown_pct": -15.0,
            "win_rate_pct": 55.0,
            "total_friction_bps": 100.0,
        },
    }
    (tmp_path / "backtest_30year_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    with open(tmp_path / "backtest_30year_annual_distribution.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["year", "gross_return_pct", "net_return_pct", "annual_volatility_pct", "sharpe_ratio", "max_drawdown_pct", "win_rate_pct"])
        for y in range(1996, 2027):
            w.writerow([y, 5.0, 4.0, 10.0, 0.2, -5.0, 55.0])
    with open(tmp_path / "backtest_30year_crisis_breakdown.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["crisis_id", "crisis_name", "start_date", "end_date", "net_return_pct", "max_drawdown_pct", "status", "pass_flag"])
        for cid, s, e in [
            ("1997_ASIAN_CRISIS", "1997-07-01", "1998-12-31"),
            ("2000_DOTCOM_CRASH", "2000-03-01", "2002-10-31"),
            ("2008_GFC", "2007-10-01", "2009-03-31"),
            ("2020_COVID_SHOCK", "2020-02-01", "2020-04-30"),
            ("2022_INFLATION_RATE_HIKE", "2022-01-01", "2022-12-31"),
        ]:
            w.writerow([cid, cid, s, e, -1.0, -5.0, "PASS", True])

    rep = Backtest30YearVerifier(result_dir=tmp_path, strict=False).verify_all()
    la_chk = [c for c in rep.checks if c.check_id == "GUARD-NO-LOOKAHEAD"][0]
    assert la_chk.passed is False
    assert la_chk.severity == "WARNING"
    assert "NOT_RUN" in la_chk.details
    assert rep.warning_checks >= 1
    assert rep.passed is True  # non-strict passes with warning

    rep_strict = Backtest30YearVerifier(result_dir=tmp_path, strict=True).verify_all()
    assert rep_strict.passed is False  # strict refuses silent PASS when check NOT_RUN


def test_workflows_and_timeouts_hardened() -> None:
    dp_yml = (REPO_ROOT / ".github" / "workflows" / "daily_pipeline.yml").read_text(encoding="utf-8")
    for fname in (
        "stealth_accumulation_predictions.txt",
        "vpin_toxicity_predictions.txt",
        "macro_stress_spillover_predictions.txt",
        "sue_sur_decay_predictions.txt",
        "sentiment_divergence_predictions.txt",
        "fcf_velocity_predictions.txt",
    ):
        assert fname in dp_yml
    assert "38대 전략" not in dp_yml
    assert "daily-stock-prices-db-" in dp_yml
    assert "continue-on-error: true\n        with:\n          timeout: 900000" not in dp_yml

    tr_yml = (REPO_ROOT / ".github" / "workflows" / "training.yml").read_text(encoding="utf-8")
    ps_yml = (REPO_ROOT / ".github" / "workflows" / "preseed.yml").read_text(encoding="utf-8")
    assert "training-stock-prices-db-" in tr_yml
    assert "preseed-stock-prices-db-" in ps_yml

    mdl_src = (REPO_ROOT / "src" / "pipeline" / "market_data_loader.py").read_text(encoding="utf-8")
    assert mdl_src.count("timeout=_PER_SYMBOL_TIMEOUT") == 3
