"""
scripts/diagnose_g2_turnover_bypasses.py — G2 Structural Turnover-Bypass Decomposition & Low-TO Benchmark.

Measures exact turnover & friction share by Leland bypass reason in MULTI_ASSET (USD 1.00x, 1.5x cost),
compares 4 non-overfitted structural turnover controls (via runtime patch only — does NOT mutate src/),
and compares against simple quarterly 4-sleeve Inverse-Vol Risk Parity (`SP500 / AGG_BOND / GOLD / TBILL_US`)
and static 60/30/10 `AA_STATIC` under identical 1.5x cost stress.

Outputs: benchmarks/g2_turnover_bypass_audit.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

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


def _build_4sleeve_invvol_rp(bt: Historical30YrBacktester, cost_mult: float = 1.5) -> Tuple[pd.Series, float]:
    """Simple quarterly 60d-inv-vol Risk Parity across 4 liquid sleeves (no momentum/4Q/ML overlay)."""
    assert bt._np_rets is not None and bt._aligned_dates is not None and bt._np_cols is not None
    cols = list(bt._np_cols)
    rets = bt._np_rets
    dates = pd.to_datetime(bt._aligned_dates)
    pick = [k for k in ("SP500", "AGG_BOND", "GOLD", "TBILL_US") if k in cols]
    if len(pick) < 2:
        pick = [k for k in ("SP500", "TLT", "GLD", "BIL") if k in cols]
    idxs = [cols.index(k) for k in pick]
    w_cur = np.zeros(len(cols), dtype=np.float64)
    for idx in idxs:
        w_cur[idx] = 1.0 / len(idxs)
    out = np.zeros(len(dates), dtype=np.float64)
    fric_total = 0.0
    base_cost_bps = 10.0 * cost_mult
    for i in range(len(dates)):
        r_bar = np.nan_to_num(rets[i], nan=0.0, posinf=0.0, neginf=0.0)
        pr = float(np.dot(w_cur, r_bar))
        gross = w_cur * (1.0 + r_bar)
        gs = float(np.sum(gross))
        w_cur = (gross / gs) if gs > 1e-8 else w_cur
        if i >= 63 and (i % 63 == 0):
            win = np.nan_to_num(rets[i - 63:i, idxs], nan=0.0)
            vols = np.maximum(np.std(win, axis=0, ddof=1) * np.sqrt(252.0), 0.02)
            inv_v = 1.0 / vols
            inv_v /= float(np.sum(inv_v))
            w_tgt = np.zeros(len(cols), dtype=np.float64)
            for k_i, idx in enumerate(idxs):
                w_tgt[idx] = inv_v[k_i]
            to = 0.5 * float(np.sum(np.abs(w_tgt - w_cur)))
            drag = to * 2.0 * base_cost_bps
            fric_total += drag
            pr -= drag / 10_000.0
            w_cur = w_tgt
        out[i] = pr
    return pd.Series(out, index=dates), round(fric_total, 2)


def _run_case(
    label: str,
    ewma_alpha: float = 0.90,
    disable_rel_drift_bypass: bool = False,
    min_entry_weight: float = 0.0,
    track_breakdown: bool = False,
) -> Dict[str, Any]:
    bt = Historical30YrBacktester(
        start_date="1996-01-01",
        end_date="2026-08-31",
        initial_capital=72_464.0,
        target_volatility=0.12,
        rebalance_freq_days=24,
        base_currency="USD",
        use_fx_conversion=True,
        markets=["MULTI_ASSET"],
        max_gross_leverage=1.00,
        ewma_smooth_alpha=ewma_alpha,
        total_friction_multiplier=1.5,
    )
    breakdown: Dict[str, float] = {
        "FRESH_ENTRY": 0.0,
        "FULL_EXIT": 0.0,
        "SIGN_FLIP": 0.0,
        "REL_DRIFT_50_BYPASS": 0.0,
        "ABS_DRIFT_10_BYPASS": 0.0,
        "BAND_BREACH": 0.0,
    }
    orig_fn: Callable[..., np.ndarray] = bt.unified_allocator.apply_leland_no_trade_buffers

    def _wrapped(
        target_weights: np.ndarray,
        current_weights: np.ndarray,
        volatilities: np.ndarray,
        **kw: Any,
    ) -> np.ndarray:
        tgt = np.asarray(target_weights, dtype=float).copy()
        cur = np.asarray(current_weights, dtype=float)
        if min_entry_weight > 0.0:
            # Drop tiny noise entries below min_entry_weight (keep existing holdings if above threshold)
            small_new = (np.abs(cur) <= 1e-4) & (np.abs(tgt) > 0.0) & (np.abs(tgt) < min_entry_weight)
            tgt[small_new] = 0.0
            ts = float(np.sum(np.abs(tgt)))
            if ts > 1e-8 and np.any(small_new):
                tgt = tgt / ts * float(np.sum(np.abs(target_weights)))
        res = orig_fn(target_weights=tgt, current_weights=cur, volatilities=volatilities, **kw)
        out = np.asarray(res, dtype=float).copy()
        for idx in range(len(tgt)):
            cw = float(cur[idx])
            tw = float(tgt[idx])
            rw = float(out[idx])
            if abs(cw) > 1e-4 and abs(tw) > 1e-4 and (cw * tw > 0.0):
                ad = abs(cw - tw)
                rd = ad / max(abs(tw), 1e-6)
                if disable_rel_drift_bypass and rd >= 0.50 and ad < 0.10:
                    # Dampen interior jump to max 50% step of drift instead of jumping straight to target
                    out[idx] = cw + 0.50 * (rw - cw)
            if track_breakdown:
                dw = abs(float(out[idx]) - cw)
                if dw <= 1e-6:
                    continue
                if abs(cw) <= 1e-4 and abs(tw) > 1e-4:
                    breakdown["FRESH_ENTRY"] += dw
                elif abs(cw) > 1e-4 and abs(tw) <= 1e-4:
                    breakdown["FULL_EXIT"] += dw
                elif cw * tw < 0.0:
                    breakdown["SIGN_FLIP"] += dw
                elif abs(cw - tw) >= 0.10:
                    breakdown["ABS_DRIFT_10_BYPASS"] += dw
                elif abs(cw - tw) / max(abs(tw), 1e-6) >= 0.50:
                    breakdown["REL_DRIFT_50_BYPASS"] += dw
                else:
                    breakdown["BAND_BREACH"] += dw
        return out

    bt.unified_allocator.apply_leland_no_trade_buffers = _wrapped  # type: ignore[method-assign]
    res = bt.run_simulation()
    analytics = Historical30YrAnalytics(risk_free_rate=0.02)
    summary, _, _ = analytics.analyze_simulation_result(
        result=res,
        start_date="1996-01-01",
        end_date="2026-08-31",
        rebalance_freq_days=24,
        target_volatility=0.12,
        synthetic_rows=bt.data_pipeline.get_synthetic_row_count(),
    )
    aa_ret, aa_fric = _build_aa_static_returns(bt, cost_mult=1.5)
    rp_ret, rp_fric = _build_4sleeve_invvol_rp(bt, cost_mult=1.5)
    s_ret = pd.Series(res.daily_returns).sort_index()
    s_ret.index = pd.to_datetime(s_ret.index)
    idx_all = s_ret.index.intersection(aa_ret.index)
    idx_07 = idx_all[idx_all >= pd.Timestamp("2007-01-01")]

    po = summary["portfolio_overall"]
    pb = summary["parallel_period_baselines"]
    out_row: Dict[str, Any] = {
        "label": label,
        "cagr_1_5x_pct": po["cagr_pct"],
        "since_2007_cagr_1_5x_pct": pb["since_2007"].get("cagr_pct"),
        "sharpe_1_5x": po["sharpe_ratio"],
        "mdd_pct": po["max_drawdown_pct"],
        "annualized_turnover": po["annualized_turnover"],
        "friction_1_5x_bps": po["total_friction_bps"],
        "vs_aa_static_full": _block_bootstrap_sharpe_diff_ci(s_ret.loc[idx_all].to_numpy(float), aa_ret.loc[idx_all].to_numpy(float)),
        "vs_aa_static_2007": _block_bootstrap_sharpe_diff_ci(s_ret.loc[idx_07].to_numpy(float), aa_ret.loc[idx_07].to_numpy(float)),
        "aa_static_1_5x_friction_bps": aa_fric,
        "simple_4s_rp_1_5x_friction_bps": rp_fric,
        "vs_4s_rp_full": _block_bootstrap_sharpe_diff_ci(s_ret.loc[idx_all].to_numpy(float), rp_ret.loc[idx_all].to_numpy(float)),
    }
    if track_breakdown:
        tot_b = sum(breakdown.values()) or 1.0
        out_row["turnover_breakdown_pct"] = {k: round((v / tot_b) * 100.0, 2) for k, v in breakdown.items()}
    print(json.dumps({
        "label": label,
        "cagr": out_row["cagr_1_5x_pct"],
        "sharpe": out_row["sharpe_1_5x"],
        "mdd": out_row["mdd_pct"],
        "to": out_row["annualized_turnover"],
        "fric": out_row["friction_1_5x_bps"],
        "ci_aa_full": [out_row["vs_aa_static_full"]["ci_95_low"], out_row["vs_aa_static_full"]["ci_95_high"]],
        "ci_aa_07": [out_row["vs_aa_static_2007"]["ci_95_low"], out_row["vs_aa_static_2007"]["ci_95_high"]],
        "ci_rp_full": [out_row["vs_4s_rp_full"]["ci_95_low"], out_row["vs_4s_rp_full"]["ci_95_high"]],
        "breakdown": out_row.get("turnover_breakdown_pct"),
    }), flush=True)
    return out_row


def main() -> int:
    rows: List[Dict[str, Any]] = [
        _run_case("BASE_ewma090", ewma_alpha=0.90, track_breakdown=True),
        _run_case("DAMP_REL_DRIFT_50", ewma_alpha=0.90, disable_rel_drift_bypass=True),
        _run_case("MIN_ENTRY_2PCT", ewma_alpha=0.90, min_entry_weight=0.02),
        _run_case("DAMP_REL50_PLUS_MIN2PCT", ewma_alpha=0.90, disable_rel_drift_bypass=True, min_entry_weight=0.02),
        _run_case("EWMA_SMOOTH_050", ewma_alpha=0.50),
    ]
    out_path = REPO_ROOT / "benchmarks" / "g2_turnover_bypass_audit.json"
    out_path.write_text(json.dumps({
        "generated_by": "scripts/diagnose_g2_turnover_bypasses.py",
        "cost_stress_multiplier": 1.5,
        "cases": rows,
    }, indent=2), encoding="utf-8")
    print(f"Saved: {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
