"""Honest unrounded Plan Section 4 metrics and canonical crisis-suite evaluator."""
from __future__ import annotations

from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

from src.analysis.historical_30yr_analytics import (
    DEFAULT_4Q_CRISIS_POLICY,
    evaluate_crisis_windows,
    summarize_crisis_suite,
)


def compute_window_metrics(
    dates: pd.DatetimeIndex,
    net_ret: np.ndarray,
    gross_ret: Optional[np.ndarray] = None,
    turnover: Optional[np.ndarray] = None,
    friction_bps: Optional[np.ndarray] = None,
    financing_bps: Optional[np.ndarray] = None,
    risk_free_rate: float = 0.02,
) -> Dict[str, Any]:
    """Compute exact 252-day and calendar-day metrics retaining unrounded floats for decisions."""
    n = int(len(net_ret))
    if n == 0:
        return {}
    net_arr = np.asarray(net_ret, dtype=np.float64)
    tot_net = float(np.prod(1.0 + net_arr) - 1.0)
    cagr_252_raw = float(((1.0 + tot_net) ** (252.0 / n) - 1.0) * 100.0) if (1.0 + tot_net) > 0 else -100.0
    cal_days = max(1, int((dates[-1] - dates[0]).days)) if len(dates) >= 2 else n
    cagr_cal_raw = float(((1.0 + tot_net) ** (365.25 / cal_days) - 1.0) * 100.0) if (1.0 + tot_net) > 0 else -100.0

    std_d = float(np.std(net_arr, ddof=1)) if n > 1 else 0.0
    ann_vol_raw = float(std_d * np.sqrt(252.0) * 100.0)
    mean_ann = float(np.mean(net_arr) * 252.0)
    sharpe_raw = float((mean_ann - risk_free_rate) / (std_d * np.sqrt(252.0))) if std_d > 1e-12 else 0.0

    down = net_arr[net_arr < 0.0]
    down_std = float(np.sqrt(np.mean(down ** 2)) * np.sqrt(252.0)) if len(down) > 0 else 0.0
    sortino_raw = float((mean_ann - risk_free_rate) / down_std) if down_std > 1e-12 else 0.0

    eq = np.cumprod(1.0 + net_arr)
    peaks = np.maximum.accumulate(np.insert(eq, 0, 1.0))[1:]
    dd = (eq / peaks) - 1.0
    mdd_raw = float(np.min(dd) * 100.0)
    calmar_raw = float(cagr_252_raw / abs(mdd_raw)) if abs(mdd_raw) > 1e-9 else 0.0
    win_rate = float(np.mean(net_arr > 0.0) * 100.0)

    tot_gross = float((np.prod(1.0 + np.asarray(gross_ret, dtype=np.float64)) - 1.0) * 100.0) if gross_ret is not None else 0.0
    tot_turn = float(np.sum(turnover)) if turnover is not None else 0.0
    ann_turn = float(tot_turn * (252.0 / n)) if turnover is not None else 0.0
    sum_fric = float(np.sum(friction_bps)) if friction_bps is not None else 0.0
    sum_fin = float(np.sum(financing_bps)) if financing_bps is not None else 0.0

    return {
        "days": n,
        "total_net_return_pct": round(tot_net * 100.0, 2),
        "total_gross_return_pct": round(tot_gross, 2),
        "cagr_252_pct": round(cagr_252_raw, 4),
        "cagr_252_pct_raw": cagr_252_raw,
        "cagr_cal_pct": round(cagr_cal_raw, 4),
        "ann_vol_pct": round(ann_vol_raw, 4),
        "ann_vol_pct_raw": ann_vol_raw,
        "sharpe": round(sharpe_raw, 4),
        "sharpe_raw": sharpe_raw,
        "sortino": round(sortino_raw, 4),
        "calmar": round(calmar_raw, 4),
        "mdd_pct": round(mdd_raw, 4),
        "mdd_pct_raw": mdd_raw,
        "win_rate_pct": round(win_rate, 2),
        "total_turnover": round(tot_turn, 2),
        "ann_turnover": round(ann_turn, 4),
        "friction_bps": round(sum_fric, 2),
        "financing_bps": round(sum_fin, 2),
    }


def evaluate_simulation(
    sim_result: Any,
    baseline_eval: Optional[Dict[str, Any]] = None,
    stress_15x_eval: Optional[Dict[str, Any]] = None,
    stress_lag1_eval: Optional[Dict[str, Any]] = None,
    stress_both_eval: Optional[Dict[str, Any]] = None,
    base_stress_15x: Optional[Dict[str, Any]] = None,
    base_stress_lag1: Optional[Dict[str, Any]] = None,
    base_stress_both: Optional[Dict[str, Any]] = None,
    crisis_policy: Optional[Dict[str, Any]] = None,
    risk_free_rate: float = 0.02,
) -> Dict[str, Any]:
    """Full evaluation using canonical crisis evaluator (never hardcodes pass_flag=True)."""
    ret_dates = sim_result.daily_returns.index
    net_s = sim_result.daily_returns.astype(float)
    gross_s = sim_result.gross_returns.reindex(ret_dates).fillna(0.0).astype(float)
    turn_s = sim_result.turnover_series.reindex(ret_dates).fillna(0.0).astype(float)
    fric_bps_s = sim_result.friction_bps_series.reindex(ret_dates).fillna(0.0).astype(float)

    eq_open = sim_result.equity_curve.to_numpy(dtype=np.float64)[:-1]
    fric_krw = sim_result.friction_series.to_numpy(dtype=np.float64)
    fric_drag = fric_krw / np.maximum(1.0, eq_open)
    fin_bps_arr = (gross_s.to_numpy(dtype=np.float64) - fric_drag - net_s.to_numpy(dtype=np.float64)) * 10_000.0
    fin_bps_s = pd.Series(fin_bps_arr, index=ret_dates)

    full = compute_window_metrics(
        ret_dates, net_s.to_numpy(), gross_s.to_numpy(), turn_s.to_numpy(),
        fric_bps_s.to_numpy(), fin_bps_s.to_numpy(), risk_free_rate=risk_free_rate,
    )

    eff_pol = crisis_policy if crisis_policy is not None else DEFAULT_4Q_CRISIS_POLICY
    crisis_df = evaluate_crisis_windows(
        equity_curve=sim_result.equity_curve,
        daily_returns=net_s,
        market_returns=sim_result.market_returns,
        market_name="PORTFOLIO",
        risk_free_rate=risk_free_rate,
        crisis_policy=eff_pol,
    )
    suite = summarize_crisis_suite(crisis_df)

    def _slice(s: str, e: str) -> Dict[str, Any]:
        mask = (ret_dates >= pd.Timestamp(s)) & (ret_dates <= pd.Timestamp(e))
        return compute_window_metrics(
            ret_dates[mask], net_s.loc[mask].to_numpy(), gross_s.loc[mask].to_numpy(),
            turn_s.loc[mask].to_numpy(), fric_bps_s.loc[mask].to_numpy(), fin_bps_s.loc[mask].to_numpy(),
            risk_free_rate=risk_free_rate,
        )

    w_train = _slice("1996-01-01", "2005-12-31")
    w_eval = _slice("2006-01-01", "2025-12-31")
    w_2026 = _slice("2026-01-01", "2026-08-31")

    # Unrounded annual returns
    ann_map_raw: Dict[int, float] = {}
    for yr in sorted(set(ret_dates.year.tolist())):
        y_vals = net_s.loc[ret_dates.year == yr].to_numpy(dtype=np.float64)
        if len(y_vals) >= 5:
            ann_map_raw[int(yr)] = float((np.prod(1.0 + y_vals) - 1.0) * 100.0)

    out: Dict[str, Any] = {
        "full": full,
        "train_1996_2005": w_train,
        "eval_2006_2025": w_eval,
        "ytd_2026": w_2026,
        "annual_net_pct_raw": ann_map_raw,
        "annual_net_pct": {k: round(v, 4) for k, v in ann_map_raw.items()},
        "crises": crisis_df.to_dict(orient="records"),
        "crisis_suite": suite,
        "crises_passed": int(suite["passed_count"]),
        "crises_total": int(suite["expected_count"]),
        "crisis_policy": eff_pol,
    }

    if baseline_eval is not None:
        b_ev = baseline_eval["eval_2006_2025"]
        b_ann_raw = baseline_eval["annual_net_pct_raw"]
        wins_20 = sum(1 for y in range(2006, 2026) if y in ann_map_raw and y in b_ann_raw and ann_map_raw[y] > b_ann_raw[y])
        # Use strictly unrounded floats for adoption checks (Review §9)
        cagr_delta_raw = w_eval["cagr_252_pct_raw"] - b_ev["cagr_252_pct_raw"]
        sharpe_ok = w_eval["sharpe_raw"] >= b_ev["sharpe_raw"]
        mdd_ok = abs(w_eval["mdd_pct_raw"]) <= abs(b_ev["mdd_pct_raw"])
        vol_ok = w_eval["ann_vol_pct_raw"] <= b_ev["ann_vol_pct_raw"]
        years_ok = wins_20 >= 12
        cagr_ok = cagr_delta_raw >= 0.50
        crisis_ok = bool(suite["all_passed"])

        s15_ok = (
            stress_15x_eval["eval_2006_2025"]["cagr_252_pct_raw"] > base_stress_15x["eval_2006_2025"]["cagr_252_pct_raw"]
            if (stress_15x_eval is not None and base_stress_15x is not None) else None
        )
        sl1_ok = (
            stress_lag1_eval["eval_2006_2025"]["cagr_252_pct_raw"] > base_stress_lag1["eval_2006_2025"]["cagr_252_pct_raw"]
            if (stress_lag1_eval is not None and base_stress_lag1 is not None) else None
        )
        sb_ok = (
            stress_both_eval["eval_2006_2025"]["cagr_252_pct_raw"] > base_stress_both["eval_2006_2025"]["cagr_252_pct_raw"]
            if (stress_both_eval is not None and base_stress_both is not None) else None
        )
        core_ok = cagr_ok and sharpe_ok and mdd_ok and vol_ok and years_ok and crisis_ok
        all_stress_ok = (s15_ok is True) and (sl1_ok is True) and (sb_ok is True)
        out["vs_baseline"] = {
            "eval_cagr_delta_pp": round(cagr_delta_raw, 4),
            "full_cagr_delta_pp": round(full["cagr_252_pct_raw"] - baseline_eval["full"]["cagr_252_pct_raw"], 4),
            "eval_sharpe_delta": round(w_eval["sharpe_raw"] - b_ev["sharpe_raw"], 4),
            "eval_mdd_delta_pp": round(w_eval["mdd_pct_raw"] - b_ev["mdd_pct_raw"], 4),
            "eval_vol_delta_pp": round(w_eval["ann_vol_pct_raw"] - b_ev["ann_vol_pct_raw"], 4),
            "wins_out_of_20": wins_20,
            "checks": {
                "cagr_ge_0_50pp": cagr_ok,
                "sharpe_non_decreasing": sharpe_ok,
                "abs_mdd_non_increasing": mdd_ok,
                "vol_non_increasing": vol_ok,
                "wins_ge_12_of_20": years_ok,
                "all_5_crises_pass": crisis_ok,
                "stress_15x_beats_base": s15_ok,
                "stress_lag1_beats_base": sl1_ok,
                "stress_both_beats_base": sb_ok,
                "core_section4_pass": core_ok,
                "full_section4_pass": core_ok and (all_stress_ok if sb_ok is not None else False),
            },
        }
    return out
