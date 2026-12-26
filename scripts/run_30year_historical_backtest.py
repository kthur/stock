#!/usr/bin/env python3
"""
run_30year_historical_backtest.py — Standalone 30-Year Historical Backtest & Quantitative Benchmark Runner

Executes the institutional 30-year walk-forward backtest (1996–2026) across 5 markets
(KOSPI, KOSDAQ, SP500, NASDAQ, RUSSELL2000) using 37 multi-factor strategies, 2D regime
detection, institutional 4-model barycenter allocation, and realistic execution frictions.

Computes 15 standardized metrics, 31-year annual distribution table, 5 historical crises breakdown,
exports artifacts to designated output directory, and optionally executes independent verification.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict

# Ensure repository root is on sys.path
def _resolve_repo_root() -> Path:
    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / "src").is_dir() and (candidate / "pyproject.toml").is_file():
            return candidate
    return here.parent.parent


PROJECT_ROOT = _resolve_repo_root()
TRADING_SYSTEM_DIR = PROJECT_ROOT

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if os.environ.get("BYPASS_TORCH", "").lower() not in ("1", "true", "yes"):
    try:
        import torch  # noqa: F401 - preload c10.dll before numpy/pandas on Windows
    except Exception:
        pass

from src.backtest.historical_30yr_backtester import (
    Historical30YrBacktester,
)
from src.analysis.historical_30yr_analytics import (
    DEFAULT_4Q_CRISIS_POLICY,
    Historical30YrAnalytics,
)
from src.utils.currency_display import (
    DEFAULT_USDKRW_RATE,
    extract_usdkrw_rate,
    format_usd_with_krw,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("Run30YearBacktest")


# ==============================================================================
# Terminal Executive Summary Formatter
# ==============================================================================

def print_executive_summary_table(summary_payload: Dict[str, Any]) -> None:
    """Prints a clear, high-density terminal summary of key 30-year performance metrics."""
    overall = summary_payload.get("portfolio_overall", {})
    meta = summary_payload.get("metadata", {})
    mkt_map = summary_payload.get("market_breakdown", {})
    crises = summary_payload.get("historical_crises", [])

    print("\n" + "=" * 90)
    print("      30-YEAR HISTORICAL BACKTEST & QUANTITATIVE BENCHMARK (1996-2026)")
    print("      Execution Horizon: " + str(meta.get("simulation_period", "1996-01-01 ~ 2026-08-31")))
    print("      Total Trading Days: " + f"{meta.get('total_trading_days', 0):,} bars | Asset Sleeves: {len(meta.get('markets', []))} | Catalog: {meta.get('registered_catalog_strategies_count', 44)}")
    print("=" * 90)

    print(f"\n{'PORTFOLIO OVERALL PERFORMANCE':^90}")
    print("-" * 90)
    base_ccy = str(meta.get("base_currency") or overall.get("base_currency") or "KRW").upper()
    fx_disp = extract_usdkrw_rate(meta.get("usdkrw") or overall.get("usdkrw"), default=DEFAULT_USDKRW_RATE)
    init_disp = format_usd_with_krw(
        overall.get("initial_capital", 0.0),
        src_currency=base_ccy,
        fx_rate=fx_disp,
        usd_decimals=0,
        krw_decimals=0,
    )
    final_disp = format_usd_with_krw(
        overall.get("final_equity", 0.0),
        src_currency=base_ccy,
        fx_rate=fx_disp,
        usd_decimals=2,
        krw_decimals=2,
    )
    print(f"  Initial Capital:        {init_disp}")
    print(f"  Final Net Equity:       {final_disp}")
    print(f"  Total Gross Return:     {overall.get('total_gross_return_pct', 0.0):>15.2f} %    |  Total Net Return:     {overall.get('total_net_return_pct', 0.0):>15.2f} %")
    print(f"  CAGR (Annualized):      {overall.get('cagr_pct', 0.0):>15.2f} %    |  Annual Volatility:    {overall.get('annualized_volatility_pct', 0.0):>15.2f} %")
    print(f"  Sharpe Ratio (rf=2.0%): {overall.get('sharpe_ratio', 0.0):>15.2f}      |  Sortino Ratio:        {overall.get('sortino_ratio', 0.0):>15.2f}")
    print(f"  Calmar Ratio:           {overall.get('calmar_ratio', 0.0):>15.2f}      |  Maximum Drawdown:     {overall.get('max_drawdown_pct', 0.0):>15.2f} %")
    print(f"  Win Rate (Daily):       {overall.get('win_rate_pct', 0.0):>15.2f} %    |  Profit Factor:        {overall.get('profit_factor', 0.0):>15.2f}")
    print(f"  Total Turnover:         {overall.get('total_turnover', 0.0):>15.2f} x    |  Annual Turnover:      {overall.get('annualized_turnover', 0.0):>15.2f} x/yr")
    _slip_val = overall.get("total_slippage_bps")
    _slip_str = f"{float(_slip_val):>15.1f} bps" if _slip_val is not None else f"{'N/A (est ' + str(overall.get('slippage_model_estimate_bps', 0.0)) + ')':>19}"
    print(f"  Total Friction:         {overall.get('total_friction_bps', 0.0):>15.1f} bps  |  Slippage:             {_slip_str}")
    print(f"  Total Financing Cost:   {overall.get('total_financing_bps', 0.0):>15.1f} bps  |  Cash Basis:           {meta.get('cash_rate_basis', 'UNKNOWN')}")
    print(f"  Daily VaR (95%):        {overall.get('var_95_pct', 0.0):>15.2f} %    |  Daily CVaR (95%):     {overall.get('cvar_95_pct', 0.0):>15.2f} %")
    print("-" * 90)

    print(f"\n{'HISTORICAL CRISIS STRESS BREAKDOWN':^90}")
    print("-" * 90)
    print(f"  {'Crisis Name':<35} | {'Portfolio Net':>13} | {'Benchmark':>10} | {'Max DD':>9} | {'Recovery':>9}")
    print("-" * 90)
    for c in crises:
        c_name = c.get("crisis_name", c.get("crisis_id", "Crisis"))[:35]
        p_ret = f"{c.get('net_return_pct', 0.0):+.2f}%"
        _rd_v = c.get("recovery_days")
        rec = f"{int(_rd_v)}d" if _rd_v is not None else "N/A"
        _bm_v = c.get("benchmark_return_pct")
        b_ret = f"{float(_bm_v):+.2f}%" if _bm_v is not None else "N/A"
        mdd = f"{c.get('max_drawdown_pct', 0.0):.2f}%"
        print(f"  {c_name:<35} | {p_ret:>13} | {b_ret:>10} | {mdd:>9} | {rec:>9}")
    print("-" * 90)

    print(f"\n{f'MARKET ATTRIBUTION ({len(mkt_map)} GLOBAL MARKETS)':^90}")
    print("-" * 90)
    print(f"  {'Market':<18} | {'CAGR (%)':>12} | {'Annual Vol (%)':>16} | {'Sharpe':>10} | {'Max DD (%)':>12}")
    print("-" * 90)
    for m, s in mkt_map.items():
        cagr_s = f"{s.get('cagr_pct', 0.0):.2f}%"
        vol_s = f"{s.get('annualized_volatility_pct', 0.0):.2f}%"
        sharpe_s = f"{s.get('sharpe', 0.0):.2f}"
        mdd_s = f"{s.get('mdd_pct', 0.0):.2f}%"
        print(f"  {m:<18} | {cagr_s:>12} | {vol_s:>16} | {sharpe_s:>10} | {mdd_s:>12}")
    print("=" * 90 + "\n")


# ==============================================================================
# Main Runner Entry Point
# ==============================================================================

def run_30year_backtest(
    start_date: str = "1996-01-01",
    end_date: str = "2026-08-31",
    output_dir: str | Path = "result",
    capital: float = 100_000_000.0,
    target_vol: float = 0.12,
    rebalance_days: int = 24,
    base_currency: str = "KRW",
    use_fx_conversion: bool = True,
    markets: list[str] | None = None,
    verify: bool = False,
    max_gross_leverage: float | None = None,
    execution_vehicle_mode: str = "cash_etf",
    crisis_policy: Dict[str, Any] | None = None,
) -> int:
    """
    Executes the full 30-year historical backtest, computes analytics,
    exports artifacts, and runs verification if requested.
    """
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    logger.info("======================================================================")
    logger.info("Initializing 30-Year Historical Backtest Runner (1996–2026)")
    logger.info("  Start Date:      %s", start_date)
    logger.info("  End Date:        %s", end_date)
    logger.info("  Initial Capital: %s %s", f"{capital:,.0f}", base_currency)
    logger.info("  Target Vol:      %.1f%%", target_vol * 100.0)
    logger.info("  Rebalance Freq:  %d trading days (~quarterly)", rebalance_days)
    logger.info("  Base Currency:   %s (FX=%s)", base_currency, use_fx_conversion)
    logger.info("  Markets:         %s", "ALL (18 global indices)" if markets is None else ",".join(markets))
    logger.info("  Output Dir:      %s", out_dir)
    logger.info("  Auto Verify:     %s", verify)
    logger.info("======================================================================")

    # 1. Initialize Simulation Engine
    backtester = Historical30YrBacktester(
        start_date=start_date,
        end_date=end_date,
        initial_capital=capital,
        target_volatility=target_vol,
        rebalance_freq_days=rebalance_days,
        base_currency=base_currency,
        use_fx_conversion=use_fx_conversion,
        markets=markets,
        max_gross_leverage=max_gross_leverage,
        execution_vehicle_mode=execution_vehicle_mode,
    )

    # 2. Execute Walk-Forward Simulation
    logger.info("Step 1/4: Running walk-forward simulation across 30-year horizon...")
    sim_result = backtester.run_simulation()

    # 3. Compute Benchmark Analytics
    logger.info("Step 2/4: Computing 15 standardized metrics & stress testing slices...")
    analytics = Historical30YrAnalytics(
        risk_free_rate=0.02,
        target_volatility=target_vol,
        rebalance_freq_days=rebalance_days,
    )

    eff_crisis_policy = crisis_policy if crisis_policy is not None else DEFAULT_4Q_CRISIS_POLICY
    summary_payload, annual_df, crisis_df = analytics.analyze_simulation_result(
        result=sim_result,
        start_date=start_date,
        end_date=end_date,
        rebalance_freq_days=rebalance_days,
        target_volatility=target_vol,
        synthetic_rows=backtester.data_pipeline.get_synthetic_row_count(),
        crisis_policy=eff_crisis_policy,
    )

    # 4. Export Structured Artifacts
    logger.info("Step 3/4: Exporting artifacts to %s...", out_dir)
    exported_artifacts = analytics.export_all_artifacts(
        summary_payload=summary_payload,
        annual_df=annual_df,
        crisis_df=crisis_df,
        output_dir=out_dir,
    )

    for name, path in exported_artifacts.items():
        logger.info("  Exported %-25s -> %s", name, path)

    # 5. Print Terminal Executive Summary Table
    print_executive_summary_table(summary_payload)

    # 6. Automatic Independent Verification
    if verify:
        logger.info("Step 4/4: Executing independent verification suite (strict mode)...")
        from scripts.verify_30year_backtest import verify_backtest_results

        passed, verification_summary = verify_backtest_results(result_dir=out_dir, strict=True)
        if not passed:
            logger.error("Independent verification FAILED! Total checks: %d, Failed: %d",
                         verification_summary.get("total_checks", 0),
                         verification_summary.get("failed_checks", 0))
            return 1
        logger.info("Independent verification PASSED 100%! All integrity checks satisfied.")

    logger.info("30-Year Historical Backtest Runner completed successfully (Exit Code 0).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="30-Year Historical Backtest & Quantitative Benchmark Runner (1996-2026)"
    )
    parser.add_argument(
        "--start-date",
        type=str,
        default="1996-01-01",
        help="Backtest start date (default: 1996-01-01)",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default="2026-08-31",
        help="Backtest end date (default: 2026-08-31)",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="result",
        help="Directory to save artifacts (default: result)",
    )
    parser.add_argument(
        "--capital",
        type=float,
        default=100_000_000.0,
        help="Initial capital in KRW (default: 100,000,000.0)",
    )
    parser.add_argument(
        "--target-vol",
        type=float,
        default=0.12,
        help="Annual target portfolio volatility (default: 0.12)",
    )
    parser.add_argument(
        "--rebalance-days",
        type=int,
        default=24,
        help="Rebalance frequency in trading days (default: 24)",
    )
    parser.add_argument(
        "--base-currency",
        type=str,
        default="KRW",
        help="Portfolio FX base currency (default: KRW)",
    )
    parser.add_argument(
        "--no-fx",
        action="store_true",
        default=False,
        help="Disable causal FX conversion to base currency (evaluate in local index terms)",
    )
    parser.add_argument(
        "--markets",
        type=str,
        default="ALL",
        help="ALL (18 global indices), CORE_5, MULTI_ASSET (46-asset 4Q macro), or comma-separated market list (default: ALL)",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        default=False,
        help="Automatically run independent verification script after export",
    )
    parser.add_argument(
        "--max-leverage",
        type=float,
        default=None,
        help="Optional max gross leverage ceiling (e.g. 1.45 or 1.60 for multi-asset)",
    )
    parser.add_argument(
        "--vehicle-mode",
        type=str,
        default="cash_etf",
        choices=["cash_etf", "futures_repo"],
        help="Execution vehicle financing mode (default: cash_etf)",
    )

    args = parser.parse_args()

    mkt_raw = (args.markets or "ALL").strip()
    if mkt_raw.upper() in ("ALL", "GLOBAL", "GLOBAL_18"):
        selected_markets = None
    elif mkt_raw.upper() in ("CORE_5", "TARGET_5", "5"):
        selected_markets = ["SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ"]
    else:
        selected_markets = [m.strip().upper() for m in mkt_raw.split(",") if m.strip()]

    exit_code = run_30year_backtest(
        start_date=args.start_date,
        end_date=args.end_date,
        output_dir=args.output_dir,
        capital=args.capital,
        target_vol=args.target_vol,
        rebalance_days=args.rebalance_days,
        base_currency=args.base_currency,
        use_fx_conversion=not args.no_fx,
        markets=selected_markets,
        verify=args.verify,
        max_gross_leverage=args.max_leverage,
        execution_vehicle_mode=args.vehicle_mode,
    )
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
