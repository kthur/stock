"""Structural Long-Term Alpha Study — Testing Real Net-of-Cost Alpha Drivers (1996-2026).

All candidates are compared on the EXACT same 1996-2026 aligned weekday calendar against
the EXACT same LEGACY46 AA_STATIC (60/30/10) benchmark under 1.5x cost stress and dynamic
causal risk-free rate (US3M for USD, real FRED KRW CD91 for KRW).
Zero hindsight cherry-picking: subsets are defined solely by structural rules:
  - DEDUP: drop duplicate exchanges (INDIA_BSE, CHINA_SZSE)
  - ZERO_STT_ETF: keep only instruments with statutory sell_stt_rate <= 0.0001 (0-1 bps)
  - DM_SECTOR_MACRO: keep US + DM + US Sectors + Macro/Rates/Metals/Commodities (no EM)
  - COST_EFF_K: full LEGACY46 with higher statutory cost_efficiency_k penalty
  - VOL_TARGET / LEV_USD: test 1.0x vs 1.25x vs 1.45x under low USD T-Bill financing
Outputs: benchmarks/structural_alpha_study.json
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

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
from src.data_layer.multi_asset_registry import get_friction_config, get_universe_preset


def _extract_rf_daily(bt: Historical30YrBacktester, base_ccy: str, index: pd.Index) -> np.ndarray:
    ext = getattr(bt, "_ext_macro_arrays", None) or {}
    dates_bt = pd.to_datetime(bt._aligned_dates) if bt._aligned_dates is not None else index
    arr = ext.get("krw_cd91") if (base_ccy == "KRW" and ext.get("krw_cd91") is not None) else ext.get("us3m")
    if arr is not None and len(arr) == len(dates_bt):
        s = pd.Series(np.asarray(arr, dtype=np.float64), index=dates_bt)
        vals = s.to_numpy(dtype=np.float64)
        fin = np.isfinite(vals)
        if np.any(fin) and float(np.nanmedian(vals[fin])) > 1.0:
            s = s / 100.0
        return (s.clip(lower=0.0, upper=0.30) / 252.0).reindex(index).ffill().fillna(0.02 / 252.0).to_numpy(dtype=np.float64)
    return np.full(len(index), 0.02 / 252.0, dtype=np.float64)


def main() -> int:
    analytics = Historical30YrAnalytics(risk_free_rate=0.02)
    legacy46 = get_universe_preset("MULTI_ASSET")
    fc = get_friction_config()

    # Pure structural subsets (defined BEFORE looking at any backtest return!)
    dedup_mkts = [m for m in legacy46 if m not in ("INDIA_BSE", "CHINA_SZSE")]
    zero_stt_mkts = [m for m in legacy46 if float(fc.get(m, {}).get("sell_stt_rate", 0.0)) <= 0.0001]
    # Also include KOSPI/EUROPE/TAIWAN excluded? No, pure rule: zero_stt + liquid US sectors + macro
    em_set = {"KOSPI", "KOSDAQ", "CHINA_SSE", "CHINA_SZSE", "INDIA_NSE", "INDIA_BSE", "VIETNAM_HOSE", "TAIWAN_TWSE", "BRAZIL_B3", "HKEX"}
    dm_sector_macro = [m for m in legacy46 if m not in em_set]
    us_sector_macro = [
        m for m in legacy46
        if m.startswith(("SECTOR_", "CREDIT_", "FX_"))
        or m in ("SP500", "NASDAQ", "RUSSELL2000", "REIT_US", "TBILL_US", "SHY", "IEF", "TLT", "TIP", "KTB_10Y", "GOLD", "GOLD_MINERS", "SILVER", "COMMODITY_DBC", "COPPER", "AGRI_DBA", "DXY_USD")
    ]
    print(f"Universes: LEGACY46={len(legacy46)}, DEDUP={len(dedup_mkts)}, ZERO_STT={len(zero_stt_mkts)}, DM_SEC_MAC={len(dm_sector_macro)}, US_SEC_MAC={len(us_sector_macro)}", flush=True)

    # Fixed common TR-enabled AA_STATIC benchmark built once from LEGACY46!
    bt_ref = Historical30YrBacktester(
        start_date="1996-01-01", end_date="2026-08-31", initial_capital=72_464.0,
        target_volatility=0.12, rebalance_freq_days=24, base_currency="USD",
        use_fx_conversion=True, markets=legacy46, max_gross_leverage=1.0, use_tr_etf_splice=True,
    )
    bt_ref.load_data()
    bt_ref._prepare_matrices()
    aa_tr_ret, aa_tr_fric = _build_aa_static_returns(bt_ref, cost_mult=1.5)
    rf_usd_ref = _extract_rf_daily(bt_ref, "USD", aa_tr_ret.index)
    rf_usd_ser = pd.Series(rf_usd_ref, index=aa_tr_ret.index)

    # Also non-TR AA_STATIC for baseline comparison
    bt_ref_px = Historical30YrBacktester(
        start_date="1996-01-01", end_date="2026-08-31", initial_capital=72_464.0,
        target_volatility=0.12, rebalance_freq_days=24, base_currency="USD",
        use_fx_conversion=True, markets=legacy46, max_gross_leverage=1.0, use_tr_etf_splice=False,
    )
    bt_ref_px.load_data()
    bt_ref_px._prepare_matrices()
    aa_px_ret, _ = _build_aa_static_returns(bt_ref_px, cost_mult=1.5)

    # KRW CD91 reference rf
    bt_ref_krw = Historical30YrBacktester(
        start_date="1996-01-01", end_date="2026-08-31", initial_capital=100_000_000.0,
        target_volatility=0.12, rebalance_freq_days=24, base_currency="KRW",
        use_fx_conversion=True, markets=legacy46, max_gross_leverage=1.0, use_tr_etf_splice=True,
    )
    bt_ref_krw.load_data()
    bt_ref_krw._prepare_matrices()
    aa_krw_ret, _ = _build_aa_static_returns(bt_ref_krw, cost_mult=1.5)
    rf_krw_ser = pd.Series(_extract_rf_daily(bt_ref_krw, "KRW", aa_krw_ret.index), index=aa_krw_ret.index)

    cases: List[tuple[str, str, float, float, List[str], Dict[str, Any], int]] = [
        # --- USD Structural Universe & Cost-Efficiency Rules (all TR for fair alpha comparison) ---
        ("USD_LEGACY46_TR", "USD", 72_464.0, 1.0, legacy46, {"use_tr_etf_splice": True}, 24),
        ("USD_DEDUP_TR", "USD", 72_464.0, 1.0, dedup_mkts, {"use_tr_etf_splice": True}, 24),
        ("USD_ZERO_STT_TR", "USD", 72_464.0, 1.0, zero_stt_mkts, {"use_tr_etf_splice": True}, 24),
        ("USD_DM_SEC_MAC_TR", "USD", 72_464.0, 1.0, dm_sector_macro, {"use_tr_etf_splice": True}, 24),
        ("USD_US_SEC_MAC_TR", "USD", 72_464.0, 1.0, us_sector_macro, {"use_tr_etf_splice": True}, 24),
        # Cost-efficiency ranking inside full LEGACY46
        ("USD_L46_CEFF_3", "USD", 72_464.0, 1.0, legacy46, {"use_tr_etf_splice": True, "cost_efficiency_k": 3.0}, 24),
        ("USD_L46_CEFF_6", "USD", 72_464.0, 1.0, legacy46, {"use_tr_etf_splice": True, "cost_efficiency_k": 6.0}, 24),
        # Rebalance cadence on ZERO_STT (low cost enables faster trend capture!)
        ("USD_ZERO_STT_F18", "USD", 72_464.0, 1.0, zero_stt_mkts, {"use_tr_etf_splice": True}, 18),
        ("USD_ZERO_STT_F21", "USD", 72_464.0, 1.0, zero_stt_mkts, {"use_tr_etf_splice": True}, 21),
        ("USD_ZERO_STT_NO_FX_SLV", "USD", 72_464.0, 1.0, [m for m in zero_stt_mkts if not m.startswith("FX_")], {"use_tr_etf_splice": True}, 24),
        # Leverage under low USD T-Bill financing + dynamic financing guard
        ("USD_ZERO_STT_125X", "USD", 72_464.0, 1.25, zero_stt_mkts, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}, 24),
        ("USD_ZERO_STT_145X", "USD", 72_464.0, 1.45, zero_stt_mkts, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}, 24),
        ("USD_L46_TR_125X_DYN", "USD", 72_464.0, 1.25, legacy46, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}, 24),
        ("USD_L46_TR_145X_DYN", "USD", 72_464.0, 1.45, legacy46, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}, 24),
        # Higher volatility target on ZERO_STT (less uncompensated cash drag)
        ("USD_ZERO_STT_V15", "USD", 72_464.0, 1.0, zero_stt_mkts, {"use_tr_etf_splice": True, "target_multi_asset_vol": 0.16}, 24),
        # --- KRW CD91 Dynamic Financing Leverage ---
        ("KRW_L46_TR_145X", "KRW", 100_000_000.0, 1.45, legacy46, {"use_tr_etf_splice": True}, 24),
        ("KRW_L46_TR_DYNLEV", "KRW", 100_000_000.0, 1.45, legacy46, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}, 24),
        ("KRW_ZERO_STT_DYNLEV", "KRW", 100_000_000.0, 1.45, zero_stt_mkts, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}, 24),
        ("KRW_US_SEC_MAC_DYNLEV", "KRW", 100_000_000.0, 1.45, us_sector_macro, {"use_tr_etf_splice": True, "dynamic_financing_leverage": True}, 24),
    ]

    results = []
    out_path = REPO_ROOT / "benchmarks" / "structural_alpha_study.json"
    for name, ccy, cap, lev, mkts, kw, freq in cases:
        t0 = time.time()
        bt = Historical30YrBacktester(
            start_date="1996-01-01", end_date="2026-08-31", initial_capital=cap,
            target_volatility=0.12, rebalance_freq_days=freq, base_currency=ccy,
            use_fx_conversion=True, markets=mkts, max_gross_leverage=lev, **kw,
        )
        res = bt.run_simulation()
        rf_ser = rf_krw_ser if ccy == "KRW" else rf_usd_ser
        aa_ret = aa_krw_ret if ccy == "KRW" else aa_tr_ret
        summ, _, _ = analytics.analyze_simulation_result(
            result=res, start_date="1996-01-01", end_date="2026-08-31",
            rebalance_freq_days=freq, target_volatility=0.12,
            synthetic_rows=bt.data_pipeline.get_synthetic_row_count(),
            rf_daily_series=rf_ser.reindex(res.daily_returns.index).ffill().fillna(0.02 / 252.0),
        )
        po = summ["portfolio_overall"]
        pb = summ["parallel_period_baselines"]
        fb = pd.Series(res.friction_bps_series).sort_index()
        fb.index = pd.to_datetime(fb.index)
        s15 = pd.Series(res.daily_returns).sort_index()
        s15.index = pd.to_datetime(s15.index)
        s15 = s15 - (0.5 * fb.reindex(s15.index, fill_value=0.0).fillna(0.0)) / 10_000.0
        cidx = s15.index.intersection(aa_ret.index)
        rf_arr = rf_ser.reindex(cidx).ffill().fillna(0.02 / 252.0).to_numpy(dtype=np.float64)
        ci_full = _block_bootstrap_sharpe_diff_ci(s15.loc[cidx].to_numpy(dtype=np.float64), aa_ret.loc[cidx].to_numpy(dtype=np.float64), rf_daily=rf_arr, n_boot=2000, block_len=21, seed=42)
        p07 = cidx >= pd.Timestamp("2007-01-01")
        ci_s07 = _block_bootstrap_sharpe_diff_ci(s15.loc[cidx[p07]].to_numpy(dtype=np.float64), aa_ret.loc[cidx[p07]].to_numpy(dtype=np.float64), rf_daily=rf_arr[p07], n_boot=2000, block_len=21, seed=42)
        row = {
            "name": name, "ccy": ccy, "lev": lev, "n_mkts": len(mkts), "freq": freq,
            "cagr": po["cagr_pct"], "ex97": pb["ex_1997"].get("cagr_pct"), "s00": pb["since_2000"].get("cagr_pct"),
            "s07": pb["since_2007"].get("cagr_pct"), "s18": pb["since_2018"].get("cagr_pct"),
            "vol": po["annualized_volatility_pct"], "sh_rf": po["sharpe_ratio"], "mdd": po["max_drawdown_pct"],
            "turn": po["annualized_turnover"], "fric": po["total_friction_bps"], "fin": po["total_financing_bps"],
            "g2_full": ci_full, "g2_s07": ci_s07,
            "g2_pass": bool(ci_full["significant_gt_0"] and ci_s07["significant_gt_0"]),
            "sec": round(time.time() - t0, 1),
        }
        results.append(row)
        out_path.write_text(json.dumps({"results": results}, indent=2), encoding="utf-8")
        print(
            f"{name:23s} | CAGR={row['cagr']:5.2f}% (ex97={row['ex97']:5.2f} s07={row['s07']:5.2f} s18={row['s18']:5.2f}) "
            f"Vol={row['vol']:5.2f}% Sh={row['sh_rf']:4.2f} MDD={row['mdd']:6.2f}% Fric={row['fric']:6.1f} Fin={row['fin']:6.1f} | "
            f"Full p={ci_full['prob_diff_gt_0']:.4f} [{ci_full['ci_95_low']:+.3f},{ci_full['ci_95_high']:+.3f}] | "
            f"s07 p={ci_s07['prob_diff_gt_0']:.4f} [{ci_s07['ci_95_low']:+.3f},{ci_s07['ci_95_high']:+.3f}] | "
            f"PASS={row['g2_pass']} ({row['sec']}s)",
            flush=True,
        )
    print(f"Saved: {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
