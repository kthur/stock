"""Unit and integration tests for USD-primary / KRW-secondary display formatting."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.analysis.historical_30yr_analytics import Historical30YrAnalytics
from src.generate_report import (
    EnsembleData,
    EnsembleMarket,
    EnsembleRow,
    PortfolioAllocationData,
    PortfolioRow,
    build_30year_benchmark_dashboard_html,
    build_html,
)
from src.utils.currency_display import (
    DEFAULT_USDKRW_RATE,
    extract_usdkrw_rate,
    format_compact_usd,
    format_usd_with_krw,
    parse_money_amount_and_currency,
)


def test_extract_usdkrw_rate_parses_strings_and_fallbacks():
    assert extract_usdkrw_rate("1,342.08 KRW") == 1342.08
    assert extract_usdkrw_rate(1400.5) == 1400.5
    assert extract_usdkrw_rate("invalid") == DEFAULT_USDKRW_RATE
    assert extract_usdkrw_rate(float("nan")) == DEFAULT_USDKRW_RATE
    assert extract_usdkrw_rate(10.0) == DEFAULT_USDKRW_RATE


def test_parse_money_amount_and_currency_handles_legacy_labels():
    amt, ccy = parse_money_amount_and_currency("1,000,000,000 KRW/USD")
    assert amt == 1_000_000_000.0
    assert ccy == "KRW"

    amt_usd, ccy_usd = parse_money_amount_and_currency("$100,000 USD")
    assert amt_usd == 100_000.0
    assert ccy_usd == "USD"

    amt_bare, ccy_bare = parse_money_amount_and_currency("850,000,000", default_currency="KRW")
    assert amt_bare == 850_000_000.0
    assert ccy_bare == "KRW"


def test_format_usd_with_krw_variants():
    assert format_compact_usd(1_411_000.0) == "$1.41M"
    assert format_usd_with_krw(100_000_000.0, "KRW", fx_rate=1380.0) == "$72,464 (100,000,000 KRW)"
    assert format_usd_with_krw(100_000.0, "USD", fx_rate=1380.0) == "$100,000 (138,000,000 KRW)"
    compact = format_usd_with_krw(
        1_894_303_387.86, "KRW", fx_rate=1380.0, compact_usd=True, compact_krw=True
    )
    assert compact == "$1.37M (18.94억원)"
    fee_str = format_usd_with_krw(15.0, "KRW", fx_rate=1380.0, usd_decimals=None, krw_decimals=2)
    assert "15.00 KRW" in fee_str
    assert fee_str.startswith("$0.0109")


def test_build_30year_benchmark_dashboard_html_shows_usd_primary(tmp_path: Path):
    artifact = {
        "metadata": {
            "official_benchmark": "stock_universe",
            "verification_status": "PASSED",
            "return_multiplier": 1.0,
            "synthetic_rows": 0,
            "universe_symbols": 106,
            "registry_symbols": 106,
            "total_trading_days": 7412,
            "simulation_period": "1996-01-01 ~ 2026-08-31",
            "benchmark_name": "KOSPI",
            "benchmark_cagr_pct": 6.1,
            "benchmark_mdd_pct": -55.2,
            "base_currency": "KRW",
        },
        "portfolio_overall": {
            "initial_capital": 100_000_000.0,
            "final_equity": 1_894_303_387.86,
            "cagr_pct": 9.54,
            "total_net_return_pct": 1794.3,
            "total_gross_return_pct": 2985.77,
            "max_drawdown_pct": -23.88,
            "sharpe_ratio": 0.63,
            "sortino_ratio": 0.77,
            "win_rate_pct": 61.99,
            "profit_factor": 1.17,
            "annualized_volatility_pct": 12.51,
        },
        "historical_crises": [],
        "annual_distribution": [],
    }
    (tmp_path / "stock_universe_summary.json").write_text(
        json.dumps(artifact), encoding="utf-8"
    )
    html = build_30year_benchmark_dashboard_html(tmp_path, fx_rate=1380.0)
    assert "$1.37M (18.94억원)" in html


def test_build_html_portfolio_panel_displays_usd_and_krw():
    ensemble = EnsembleData(
        date="2026-12-17",
        regime="BULL_LOW_VOL",
        regime_code=0,
        max_allocation="85.0%",
        sp500_return="+0.12% / day",
        vix="15.2",
        us10y="4.1%",
        usdkrw="1,350.00 KRW",
        weights={"XGBoost Regression": "100%"},
        markets=[
            EnsembleMarket(
                market="SP500",
                rows=[EnsembleRow(1, "AAPL", "Apple Inc.", "85%", "+4.0%", "40%", "10%", "20%", "15%")],
            )
        ],
    )
    port_data = PortfolioAllocationData(
        date="2026-12-17 09:00 KST",
        total_capital="1,350,000,000 KRW/USD",
        target_horizon="20d",
        regime="BULL_LOW_VOL",
        max_allocation="85.0%",
        allocated_capital="675,000,000",
        allocated_capital_pct="50.00%",
        remaining_cash="675,000,000",
        remaining_cash_pct="50.00%",
        rows=[PortfolioRow(1, "AAPL", "Apple Inc.", "SP500", "+4.0%", "1.20%", "50.00%", "675,000,000")],
    )
    html = build_html(
        ensemble,
        surge_date="2026-12-17",
        surge_sections=[],
        vcp_date="2026-12-17",
        vcp_rows=[],
        lag_date="2026-12-17",
        follower_rows=[],
        leader_rows=[],
        portfolio_data=port_data,
    )
    assert "$1,000,000 (1,350,000,000 KRW)" in html
    assert "$500,000 (675,000,000 KRW)" in html
    assert "투자금액 (USD / KRW)" in html


def test_export_markdown_report_displays_usd_primary(tmp_path: Path):
    analytics = Historical30YrAnalytics()
    summary_payload = {
        "metadata": {
            "generated_at": "2026-12-17 09:00:00 KST",
            "simulation_period": "1996-01-01 ~ 2026-08-31",
            "total_trading_days": 8000,
            "markets": ["SP500", "KOSPI"],
            "base_currency": "KRW",
        },
        "portfolio_overall": {
            "initial_capital": 100_000_000.0,
            "final_equity": 1_380_000_000.0,
            "total_gross_return_pct": 1500.0,
            "total_net_return_pct": 1280.0,
            "cagr_pct": 9.0,
            "annualized_volatility_pct": 12.0,
            "sharpe_ratio": 0.65,
            "sortino_ratio": 0.8,
            "calmar_ratio": 0.4,
            "max_drawdown_pct": -22.0,
            "win_rate_pct": 60.0,
            "profit_factor": 1.2,
            "total_turnover": 50.0,
            "annualized_turnover": 1.6,
            "total_friction_bps": 2000.0,
            "total_slippage_bps": 800.0,
            "var_95_pct": 1.1,
            "cvar_95_pct": 1.8,
        },
    }
    annual_df = pd.DataFrame(
        [
            {
                "year": 2026,
                "market": "PORTFOLIO",
                "gross_return_pct": 10.0,
                "net_return_pct": 9.0,
                "annual_volatility_pct": 12.0,
                "sharpe_ratio": 0.65,
                "sortino_ratio": 0.8,
                "calmar_ratio": 0.4,
                "max_drawdown_pct": -5.0,
                "win_rate_pct": 60.0,
                "trade_count": 10,
            }
        ]
    )
    crisis_df = pd.DataFrame(
        [
            {
                "crisis_id": "2020_COVID_SHOCK",
                "crisis_name": "2020 COVID",
                "start_date": "2020-02-01",
                "end_date": "2020-05-01",
                "net_return_pct": 2.0,
                "benchmark_return_pct": -30.0,
                "max_drawdown_pct": -6.0,
                "annual_volatility_pct": 14.0,
                "sharpe_ratio": 0.5,
                "recovery_days": 30,
                "pass_flag": True,
            }
        ]
    )
    out_md = tmp_path / "report.md"
    analytics.export_markdown_report(summary_payload, annual_df, crisis_df, out_md)
    text = out_md.read_text(encoding="utf-8")
    assert "$72,464 (100,000,000 KRW)" in text
    assert "$1,000,000.00 (1,380,000,000.00 KRW)" in text
