"""
scripts/run_longterm_return_enhancements_ab.py — Isolated Real-Cache A/B Suite (`SHADOW_ONLY`).

Tests the 2026-12-29 long-term return enhancement additions under strict T-1 causality and
1.5x cost stress (zero fabricated data; fails closed with honest `UNAVAILABLE_*` when absent):
  1. Adaptive vol-scaled trend No-Trade Band (`Core` `USD_1X` & `KRW_1_45X` vs `BASE_D050`)
  2. Capital-efficiency return stacking (`cash_etf_margin` vs `futures_repo` 25bp+15bp roll
     vs `embedded_return_stack` 20bp TER)
  3. Unified non-compounding causal tail-risk scaler (`Moreira-Muir` vol target + `VIX/VIX3M`
     + credit stress if cached)
  4. Korean annual 2.5M KRW Tax-Gain Harvesting + 20M KRW income-shield check
  5. Commodity roll-optimized ETF proxy status audit (`DBC` / `USCI` / `PDBC` / `COMB`)

Outputs: benchmarks/longterm_return_enhancements_ab.json
"""

from __future__ import annotations

import inspect
import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.evaluate_phase3_promotion_gates import (
    _block_bootstrap_sharpe_diff_ci,
    _build_aa_static_returns,
)
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    _build_core_backtester,
    _load_verified_core_configs,
)
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.multi_asset_engine import MultiAssetPortfolioEngine
from src.execution.futures_stack_router import simulate_capital_efficient_stack_returns
from src.risk.asset_location_tax_optimizer import (
    TaxLotEntry,
    plan_annual_tax_gain_harvest,
    select_income_shield_etf_substitution,
)
from src.risk.carry_and_factor_sleeve import compute_roll_optimized_commodity_proxy_weights
from src.risk.cost_aware_optimizer import compute_vol_scaled_trend_no_trade_band
from src.risk.credit_liquidity_regime import compute_unified_tail_risk_scaler

CACHE_30Y = ROOT / "data" / "cache" / "historical_30yr"
OUT_JSON = BENCH_DIR / "longterm_return_enhancements_ab.json"


class AdaptiveBandCoreBacktester(Historical30YrBacktester):
    """Applies `compute_vol_scaled_trend_no_trade_band` strictly in non-crisis regimes."""

    def __init__(
        self,
        *args,
        base_band: float = 0.02,
        uptrend_trim_mult: float = 1.60,
        downtrend_add_mult: float = 1.30,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.base_band = float(base_band)
        self.uptrend_trim_mult = float(uptrend_trim_mult)
        self.downtrend_add_mult = float(downtrend_add_mult)

    def allocate_portfolio(self, *args, **kwargs):
        w_tgt, w_exec, turnover, f_bps = super().allocate_portfolio(*args, **kwargs)
        current_weights = kwargs.get("current_weights") or (args[2] if len(args) > 2 else {})
        as_of_dt = kwargs.get("date") if "date" in kwargs else (args[0] if len(args) > 0 else None)
        port_val = kwargs.get("portfolio_value")
        if not current_weights or as_of_dt is None or bool(kwargs.get("is_crisis", False)):
            return w_tgt, w_exec, turnover, f_bps
        reg_name = str(kwargs.get("regime", "")).upper()
        if "CRISIS" in reg_name or "BEAR_HIGH" in reg_name:
            return w_tgt, w_exec, turnover, f_bps

        ts = pd.Timestamp(as_of_dt)
        vols: Dict[str, float] = {}
        trends: Dict[str, float] = {}
        _, vols_np, cov_mkts = self.compute_covariance_matrix(ts)
        for idx_c, m in enumerate(cov_mkts):
            if idx_c < len(vols_np) and math.isfinite(float(vols_np[idx_c])):
                vols[m] = float(vols_np[idx_c])
        end_idx = self._causal_end_idx(ts)
        if end_idx >= 60 and self._np_rets is not None and self._np_cols is not None:
            col_map = {c: i for i, c in enumerate(self._np_cols)}
            start_idx = max(0, end_idx - 126)
            for m in set(w_tgt.keys()) | set(current_weights.keys()):
                ci = col_map.get(m)
                if ci is not None:
                    r_win = self._np_rets[start_idx:end_idx, ci]
                    valid = r_win[np.isfinite(r_win)]
                    if len(valid) >= 40:
                        trends[m] = float(np.prod(1.0 + np.clip(valid, -0.5, 0.5)) - 1.0)

        gross_cap = float(self.max_gross_leverage) if float(self.max_gross_leverage) > 1.01 else 1.0
        w_band = compute_vol_scaled_trend_no_trade_band(
            current_weights,
            w_tgt,
            asset_vols_ann=vols,
            asset_trend_scores=trends,
            base_band=self.base_band,
            uptrend_trim_mult=self.uptrend_trim_mult,
            downtrend_add_mult=self.downtrend_add_mult,
            gross_cap=gross_cap,
        )
        all_k = set(current_weights.keys()) | set(w_band.keys())
        new_turn = 0.5 * sum(abs(float(w_band.get(k, 0.0)) - float(current_weights.get(k, 0.0))) for k in all_k)
        vols_dict = {m: vols.get(m, 0.15) for m in all_k}
        _, new_fbps = self.calculate_execution_frictions(
            current_weights=current_weights,
            executed_weights=w_band,
            portfolio_value=port_val if port_val else self.initial_capital,
            vols=vols_dict,
        )
        return w_tgt, w_band, new_turn, float(new_fbps)


def _extract_rf_series(bt: Historical30YrBacktester, idx: pd.DatetimeIndex) -> pd.Series:
    ext = getattr(bt, "_ext_macro_arrays", {}) or {}
    bt_dates = getattr(bt, "_np_dates", None)
    rf_key = "krw_cd91" if str(bt.base_currency).upper() == "KRW" else "us3m"
    if bt_dates is not None and len(bt_dates) > 0 and rf_key in ext:
        s_rf = pd.Series(ext[rf_key], index=pd.to_datetime(bt_dates)).ffill().shift(1) / 100.0 / 252.0
        return s_rf.reindex(idx).ffill().fillna(0.025 / 252.0).clip(0.0, 0.30 / 252.0)
    return pd.Series(0.025 / 252.0, index=idx, dtype=np.float64)


def _summarize_metrics(returns: pd.Series, rf_daily: pd.Series) -> Dict[str, float]:
    arr = pd.to_numeric(returns, errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
    rf = pd.to_numeric(rf_daily.reindex(returns.index), errors="coerce").ffill().fillna(0.0).to_numpy(dtype=np.float64)
    n_b = len(arr)
    years = max(1e-6, n_b / 252.0)
    eq = np.cumprod(1.0 + np.clip(arr, -0.95, 2.0))
    cagr = float(eq[-1] ** (1.0 / years) - 1.0)
    vol = float(np.std(arr, ddof=1) * math.sqrt(252.0))
    ex = arr - rf
    sr = float(np.mean(ex) / np.std(ex, ddof=1) * math.sqrt(252.0)) if np.std(ex, ddof=1) > 1e-12 else 0.0
    peak = np.maximum.accumulate(eq)
    mdd = float(np.min(eq / np.maximum(peak, 1e-12) - 1.0))
    return {
        "cagr_pct": round(cagr * 100.0, 2),
        "ann_vol_pct": round(vol * 100.0, 2),
        "sharpe": round(sr, 2),
        "mdd_pct": round(mdd * 100.0, 2),
    }


def _build_adaptive_bt(cfg: Dict[str, Any], *, base_band: float) -> AdaptiveBandCoreBacktester:
    merged = {k: v for k, v in cfg.items() if not k.startswith("_")}
    merged["total_friction_multiplier"] = 1.5
    sig_bt = set(inspect.signature(Historical30YrBacktester.__init__).parameters) - {"self"}
    sig_ma = set(inspect.signature(MultiAssetPortfolioEngine.__init__).parameters) - {"self"}
    bt_kw = {k: v for k, v in merged.items() if k in sig_bt}
    ma_kw = {k: v for k, v in merged.items() if k not in sig_bt and k in sig_ma}
    bt = AdaptiveBandCoreBacktester(
        **bt_kw,
        base_band=base_band,
        uptrend_trim_mult=1.60,
        downtrend_add_mult=1.30,
    )
    if ma_kw and getattr(bt, "multi_asset_engine", None) is not None:
        for mk, mv in ma_kw.items():
            setattr(bt.multi_asset_engine, mk, mv)
    bt.load_data()
    return bt


def main() -> int:
    t0 = time.monotonic()
    payload: Dict[str, Any] = {
        "experiment": "LONGTERM_RETURN_ENHANCEMENTS_AB_20261229",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
    }

    configs = _load_verified_core_configs()
    adaptive_results: Dict[str, Any] = {}
    stack_results: Dict[str, Any] = {}
    tail_results: Dict[str, Any] = {}

    macro_path = CACHE_30Y / "macro_extended_series.parquet"
    vix_ratio = None
    if macro_path.exists():
        mdf = pd.read_parquet(macro_path)
        cols_lc = {str(c).lower(): c for c in mdf.columns}
        if "vix_term_ratio" in cols_lc:
            vix_ratio = pd.to_numeric(mdf[cols_lc["vix_term_ratio"]], errors="coerce")
        elif "vix" in cols_lc and "vix3m" in cols_lc:
            vix_ratio = (
                pd.to_numeric(mdf[cols_lc["vix"]], errors="coerce")
                / pd.to_numeric(mdf[cols_lc["vix3m"]], errors="coerce").replace(0.0, np.nan)
            )
        elif "vix_ratio" in cols_lc:
            vix_ratio = pd.to_numeric(mdf[cols_lc["vix_ratio"]], errors="coerce")

    for suite in ("USD_1X", "KRW_1_45X"):
        if suite not in configs:
            continue
        cfg = dict(configs[suite])
        base_bt = _build_core_backtester(cfg, total_friction_multiplier=1.5)
        base_res = base_bt.run_simulation()
        base_ret = pd.Series(base_res.daily_returns).sort_index()
        base_ret.index = pd.to_datetime(base_ret.index)
        rf_daily = _extract_rf_series(base_bt, base_ret.index)
        aa_ser, _ = _build_aa_static_returns(base_bt, cost_mult=1.5)
        idx = base_ret.index.intersection(aa_ser.index)
        b_arr = base_ret.loc[idx].to_numpy(dtype=np.float64)
        a_arr = aa_ser.loc[idx].to_numpy(dtype=np.float64)
        rf_arr = rf_daily.loc[idx].to_numpy(dtype=np.float64)

        ny = len(base_ret) / 252.0
        b_m = base_res.metrics or {}
        b_fric = float(b_m.get("total_friction_bps") or base_res.friction_bps_series.sum())
        b_turn = float(b_m.get("annualized_turnover") or (base_res.turnover_series.sum() / max(0.01, ny)))
        base_sum = {
            **_summarize_metrics(base_ret.loc[idx], rf_daily.loc[idx]),
            "friction_15x_bps": round(b_fric, 1),
            "turnover_ann": round(b_turn, 2),
        }

        band_out: Dict[str, Any] = {"BASE_D050": base_sum}
        for b_val in (0.015, 0.025, 0.040):
            bt_b = _build_adaptive_bt(cfg, base_band=b_val)
            r_b = bt_b.run_simulation()
            ret_b = pd.Series(r_b.daily_returns).sort_index()
            ret_b.index = pd.to_datetime(ret_b.index)
            ret_b = ret_b.reindex(idx).fillna(0.0)
            rb_arr = ret_b.to_numpy(dtype=np.float64)
            m_b = r_b.metrics or {}
            fb = float(m_b.get("total_friction_bps") or r_b.friction_bps_series.sum())
            tb = float(m_b.get("annualized_turnover") or (r_b.turnover_series.sum() / max(0.01, ny)))
            band_out[f"ADAPT_BAND_{int(round(b_val*10000))}BP"] = {
                **_summarize_metrics(ret_b, rf_daily.loc[idx]),
                "friction_15x_bps": round(fb, 1),
                "turnover_ann": round(tb, 2),
                "friction_saved_bps": round(b_fric - fb, 1),
                "vs_base": _block_bootstrap_sharpe_diff_ci(rb_arr, b_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42),
                "vs_aa_static": _block_bootstrap_sharpe_diff_ci(rb_arr, a_arr, rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42),
            }
        adaptive_results[suite] = band_out

        # Unified tail-risk scaler (Moreira-Muir + VIX/VIX3M strictly T-1)
        scaler = compute_unified_tail_risk_scaler(
            idx,
            portfolio_returns=base_ret.loc[idx],
            vix_ratio=vix_ratio,
            target_vol_ann=0.14 if suite == "KRW_1_45X" else 0.10,
            min_scale=0.60,
            max_scale=1.00,
        )
        sc = scaler["scale"]
        scaled_ret = sc * base_ret.loc[idx] + (1.0 - sc) * rf_daily.loc[idx]
        tail_results[suite] = {
            "available_components": scaler["available_components"],
            "avg_scale": round(float(sc.mean()), 4),
            "pct_days_throttled": round(float((sc < 0.999).mean() * 100.0), 2),
            "base": _summarize_metrics(base_ret.loc[idx], rf_daily.loc[idx]),
            "unified_tail_scaled": _summarize_metrics(scaled_ret, rf_daily.loc[idx]),
            "vs_base": _block_bootstrap_sharpe_diff_ci(
                scaled_ret.to_numpy(dtype=np.float64),
                b_arr,
                rf_daily=rf_arr,
                n_boot=2000,
                block_len=21,
                seed=42,
            ),
        }

        if suite == "KRW_1_45X":
            lev_ser = pd.Series(1.45, index=idx, dtype=float)
            unfunded = base_ret.loc[idx] - rf_daily.loc[idx]
            modes_out: Dict[str, Any] = {}
            for m in ("cash_etf_margin", "futures_repo", "embedded_return_stack"):
                sr = simulate_capital_efficient_stack_returns(
                    unfunded,
                    lev_ser,
                    rf_daily.loc[idx],
                    mode=m,
                    cost_mult=1.5,
                )
                modes_out[m] = {k: v for k, v in sr.items() if k != "returns"}
            stack_results[suite] = modes_out

    payload["a1_adaptive_vol_trend_band"] = adaptive_results
    payload["a2_capital_efficiency_stack_15x"] = stack_results
    payload["a3_unified_tail_risk_scaler_15x"] = tail_results

    # A4: Concrete tax-gain harvest & 20M KRW income-shield verification
    lots = [
        TaxLotEntry("L1", "QQQ", "GENERAL_OVERSEAS", 10.0, 400_000.0, 700_000.0, "2023-01-10"),
        TaxLotEntry("L2", "SPY", "GENERAL_OVERSEAS", 10.0, 500_000.0, 650_000.0, "2024-02-01"),
    ]
    payload["a4_tax_automation_check"] = {
        "gain_harvest_unused_2_5m": plan_annual_tax_gain_harvest(lots, ytd_realized_gain_krw=0.0, round_trip_cost_bps=16.0),
        "income_shield_28m_proj": select_income_shield_etf_substitution(
            28_000_000.0,
            {"SPY": 400_000_000.0, "SCHD": 300_000_000.0},
            {"SPY": 0.013, "SCHD": 0.036},
        ),
    }

    # A5: Commodity ETF proxy audit (honest fallback check)
    dbc_path = CACHE_30Y / "commodity_dbc_panel.parquet"
    if dbc_path.exists():
        dbc_df = pd.read_parquet(dbc_path)
        c_col = "Close" if "Close" in dbc_df.columns else dbc_df.columns[0]
        proxy_df = pd.DataFrame({"DBC": pd.to_numeric(dbc_df[c_col], errors="coerce")})
        prox = compute_roll_optimized_commodity_proxy_weights(proxy_df)
        payload["a5_commodity_proxy_audit"] = {
            "status": prox["status"],
            "note": "Only DBC cached locally; USCI/PDBC/COMB not cached yet — zero fabricated series.",
            "dbc_active_pct": round(float((prox["weights"]["DBC"] > 0.0).mean() * 100.0), 2),
        }
    else:
        payload["a5_commodity_proxy_audit"] = {"status": "UNAVAILABLE_NO_COMMODITY_CACHE"}

    payload["elapsed_sec"] = round(time.monotonic() - t0, 2)
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[ENHANCEMENTS_AB] Wrote {OUT_JSON} in {payload['elapsed_sec']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
