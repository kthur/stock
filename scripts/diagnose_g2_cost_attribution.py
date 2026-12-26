"""
scripts/diagnose_g2_cost_attribution.py — G2 Friction, Turnover & KRW Leverage Diagnostic.

Runs a pre-committed, non-cherry-picked grid comparing MULTI_ASSET (46 sleeves) across:
  - Turnover/friction controls (rebalance_freq_days, staggered_cohorts, leland_cost_bps, turnover_threshold_pct)
  - Currency & leverage ladder (USD 1.0x, NOFX 1.0x, KRW 1.0x / 1.2x / 1.45x with real FRED CD91)
under native 1.5x transaction friction stress (`total_friction_multiplier=1.5`) vs a static
monthly-rebalanced 60/30/10 AA_STATIC benchmark at the exact same 1.5x cost stress.

Outputs: benchmarks/g2_cost_attribution_audit.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.evaluate_phase3_promotion_gates import (
    _block_bootstrap_sharpe_diff_ci,
    _build_aa_static_returns,
)
from src.analysis.historical_30yr_analytics import Historical30YrAnalytics
from src.backtest.historical_30yr_backtester import Historical30YrBacktester


def main() -> int:
    configs: List[Dict[str, Any]] = [
        # USD 1.0x pre-committed turnover/friction controls
        {"label": "USD_1.00x_f24_c2_base", "base_currency": "USD", "capital": 72_464.0, "use_fx": True, "max_lev": 1.00, "freq": 24, "cohorts": 2, "leland_bps": 20.0, "tt_pct": 0.03},
        {"label": "USD_1.00x_f42_c1", "base_currency": "USD", "capital": 72_464.0, "use_fx": True, "max_lev": 1.00, "freq": 42, "cohorts": 1, "leland_bps": 20.0, "tt_pct": 0.03},
        {"label": "USD_1.00x_f63_c1", "base_currency": "USD", "capital": 72_464.0, "use_fx": True, "max_lev": 1.00, "freq": 63, "cohorts": 1, "leland_bps": 20.0, "tt_pct": 0.03},
        {"label": "USD_1.00x_f24_c2_lel40", "base_currency": "USD", "capital": 72_464.0, "use_fx": True, "max_lev": 1.00, "freq": 24, "cohorts": 2, "leland_bps": 40.0, "tt_pct": 0.03},
        {"label": "USD_1.00x_f24_c2_tt08", "base_currency": "USD", "capital": 72_464.0, "use_fx": True, "max_lev": 1.00, "freq": 24, "cohorts": 2, "leland_bps": 20.0, "tt_pct": 0.08},
        {"label": "USD_1.00x_f63_c1_lel40_tt08", "base_currency": "USD", "capital": 72_464.0, "use_fx": True, "max_lev": 1.00, "freq": 63, "cohorts": 1, "leland_bps": 40.0, "tt_pct": 0.08},
        # Currency & KRW CD91 leverage ladder
        {"label": "NOFX_1.00x_f24_c2_base", "base_currency": "KRW", "capital": 100_000_000.0, "use_fx": False, "max_lev": 1.00, "freq": 24, "cohorts": 2, "leland_bps": 20.0, "tt_pct": 0.03},
        {"label": "KRW_1.00x_f24_c2", "base_currency": "KRW", "capital": 100_000_000.0, "use_fx": True, "max_lev": 1.00, "freq": 24, "cohorts": 2, "leland_bps": 20.0, "tt_pct": 0.03},
        {"label": "KRW_1.20x_f24_c2", "base_currency": "KRW", "capital": 100_000_000.0, "use_fx": True, "max_lev": 1.20, "freq": 24, "cohorts": 2, "leland_bps": 20.0, "tt_pct": 0.03},
        {"label": "KRW_1.45x_f24_c2_base", "base_currency": "KRW", "capital": 100_000_000.0, "use_fx": True, "max_lev": 1.45, "freq": 24, "cohorts": 2, "leland_bps": 20.0, "tt_pct": 0.03},
        {"label": "KRW_1.00x_f63_c1_lel40_tt08", "base_currency": "KRW", "capital": 100_000_000.0, "use_fx": True, "max_lev": 1.00, "freq": 63, "cohorts": 1, "leland_bps": 40.0, "tt_pct": 0.08},
    ]

    analytics = Historical30YrAnalytics(risk_free_rate=0.02)
    aa_cache: Dict[tuple[str, bool], tuple[pd.Series, float]] = {}
    rows: List[Dict[str, Any]] = []

    for cfg in configs:
        bt = Historical30YrBacktester(
            start_date="1996-01-01",
            end_date="2026-08-31",
            initial_capital=cfg["capital"],
            target_volatility=0.12,
            rebalance_freq_days=cfg["freq"],
            base_currency=cfg["base_currency"],
            use_fx_conversion=cfg["use_fx"],
            markets=["MULTI_ASSET"],
            max_gross_leverage=cfg["max_lev"],
            staggered_cohorts=cfg["cohorts"],
            leland_cost_bps=cfg["leland_bps"],
            turnover_threshold_pct=cfg["tt_pct"],
            total_friction_multiplier=1.5,
        )
        res = bt.run_simulation()
        summary, _, _ = analytics.analyze_simulation_result(
            result=res,
            start_date="1996-01-01",
            end_date="2026-08-31",
            rebalance_freq_days=cfg["freq"],
            target_volatility=0.12,
            synthetic_rows=bt.data_pipeline.get_synthetic_row_count(),
        )
        aa_key = (cfg["base_currency"], cfg["use_fx"])
        if aa_key not in aa_cache:
            aa_cache[aa_key] = _build_aa_static_returns(bt, cost_mult=1.5)
        aa_ret, aa_fric_bps = aa_cache[aa_key]

        s_ret = pd.Series(res.daily_returns).sort_index()
        s_ret.index = pd.to_datetime(s_ret.index)
        common_idx = s_ret.index.intersection(aa_ret.index)
        post07 = common_idx[common_idx >= pd.Timestamp("2007-01-01")]

        ci_full = _block_bootstrap_sharpe_diff_ci(
            s_ret.loc[common_idx].to_numpy(dtype=np.float64),
            aa_ret.loc[common_idx].to_numpy(dtype=np.float64),
        )
        ci_2007 = _block_bootstrap_sharpe_diff_ci(
            s_ret.loc[post07].to_numpy(dtype=np.float64),
            aa_ret.loc[post07].to_numpy(dtype=np.float64),
        )

        po = summary["portfolio_overall"]
        pb = summary["parallel_period_baselines"]
        rebal_cnt = int(summary["rebalance_summary"]["total_rebalance_events"])
        fric_bps = float(po["total_friction_bps"])
        fin_bps = float(po["total_financing_bps"])
        total_drag_bps = round(fric_bps + fin_bps, 1)
        avg_cost_per_rebal = round(fric_bps / max(1, rebal_cnt), 2)

        row = {
            "label": cfg["label"],
            "base_currency": cfg["base_currency"],
            "use_fx": cfg["use_fx"],
            "max_lev": cfg["max_lev"],
            "freq": cfg["freq"],
            "cohorts": cfg["cohorts"],
            "leland_cost_bps": cfg["leland_bps"],
            "turnover_threshold_pct": cfg["tt_pct"],
            "cagr_1_5x_pct": po["cagr_pct"],
            "since_2007_cagr_1_5x_pct": pb["since_2007"].get("cagr_pct"),
            "ann_vol_pct": po["annualized_volatility_pct"],
            "sharpe_1_5x": po["sharpe_ratio"],
            "mdd_pct": po["max_drawdown_pct"],
            "annualized_turnover": po["annualized_turnover"],
            "rebalance_events": rebal_cnt,
            "friction_1_5x_bps": fric_bps,
            "financing_bps": fin_bps,
            "total_drag_bps": total_drag_bps,
            "avg_friction_bps_per_event": avg_cost_per_rebal,
            "aa_static_1_5x_friction_bps": aa_fric_bps,
            "vs_aa_static_full": ci_full,
            "vs_aa_static_since_2007": ci_2007,
        }
        rows.append(row)
        print(json.dumps({
            "label": row["label"],
            "cagr_1_5x": row["cagr_1_5x_pct"],
            "sharpe_1_5x": row["sharpe_1_5x"],
            "mdd": row["mdd_pct"],
            "to": row["annualized_turnover"],
            "fric_bps": fric_bps,
            "fin_bps": fin_bps,
            "ci_full": [ci_full["ci_95_low"], ci_full["ci_95_high"]],
            "ci_2007": [ci_2007["ci_95_low"], ci_2007["ci_95_high"]],
        }), flush=True)

    any_full_sig = any(r["vs_aa_static_full"]["significant_gt_0"] for r in rows)
    any_2007_sig = any(r["vs_aa_static_since_2007"]["significant_gt_0"] for r in rows)
    payload = {
        "generated_by": "scripts/diagnose_g2_cost_attribution.py",
        "cost_stress_multiplier": 1.5,
        "any_config_sig_full_95": bool(any_full_sig),
        "any_config_sig_since_2007_95": bool(any_2007_sig),
        "configs": rows,
    }
    out_path = REPO_ROOT / "benchmarks" / "g2_cost_attribution_audit.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved: {out_path} | any_sig_full={any_full_sig} | any_sig_2007={any_2007_sig}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
