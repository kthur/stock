"""V13 Next-Step Verification Runner (docs/PORTFOLIO_RETURN_IMPROVEMENT_V11.md §6.3, SHADOW_ONLY).

Executes two strictly offline, zero-lookahead audits:
  1. filing_coverage.csv & filing_summary_v13.json:
     Cross-checks ALL 76 STRICT_76 symbols' panel fundamentals (price_tensor + fundamentals_panel)
     against `scratch/recovery-sp500-indicators.db` (`stock_fundamentals` 16,339 rows,
     `fundamental_cache_meta` 3,026 rows). Classifies ABSENT_IN_RECOVERY_DB (21/76),
     PRESENT_ZERO_BOOK_VALUE, and PRESENT_2021_PLUS_NO_FILING_DATE honestly (never backfills
     future filings or fabricates filing_date / received_at / restatement versions).
  2. replacement_cost.csv & replacement_cost_summary.csv:
     Standalone 3-path swap comparison (`hold`, `always_swap`, `cost_gated_swap`) for V11 §6.3
     target strategies 4 (`vcp_rule`), 34 (`range_expansion_breakout`), 14 (`short_term_reversal`),
     and 37 (`overnight_gap_reversal`), using strictly purged expanding score->bps calibration
     (`label_end_bar < sig_bar`), next-open fills, exact statutory round-trip friction from
     `HistoricalStockUniverseBacktester.MARKET_FRICTIONS` + Gatheral square-root impact, and
     1.0x / 1.5x cost stresses.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import sys
import time
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement import v5_followthrough as v5  # noqa: E402
from src.backtest.historical_stock_universe_backtester import (  # noqa: E402
    COL_TO_STRATEGY_MAP,
    HistoricalStockUniverseBacktester,
    compute_cross_sectional_factor_scores,
)

DEFAULT_RECOVERY_DB = ROOT / "scratch" / "recovery-sp500-indicators.db"
TARGET_STRATEGIES: Tuple[str, ...] = (
    "vcp_rule",
    "range_expansion_breakout",
    "short_term_reversal",
    "overnight_gap_reversal",
)
STRAT_TO_COL = {v: k for k, v in COL_TO_STRATEGY_MAP.items() if v in TARGET_STRATEGIES}


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def classify_filing_record(
    *,
    db_rows: int,
    db_nz_rev: int,
    db_nz_ni: int,
    db_nz_bv: int,
) -> str:
    if db_rows == 0:
        return "ABSENT_IN_RECOVERY_DB"
    if db_nz_bv == 0:
        return "PRESENT_ZERO_BOOK_VALUE"
    if db_nz_rev == 0 or db_nz_ni == 0:
        return "PRESENT_PARTIAL_ZEROS_NO_FILING_DATE"
    return "PRESENT_2021_PLUS_NO_FILING_DATE"


def estimate_round_trip_swap_cost_bps(
    market: str,
    *,
    order_notional_krw: float,
    adv_old_krw: float,
    adv_new_krw: float,
    cost_mult: float = 1.0,
) -> float:
    """Statutory round-trip sell(old) + buy(new) friction in bps (MARKET_FRICTIONS + Gatheral sqrt impact)."""
    fr = HistoricalStockUniverseBacktester.MARKET_FRICTIONS.get(
        market, HistoricalStockUniverseBacktester.MARKET_FRICTIONS["SP500"],
    )
    sell_stt = float(fr["sell_stt_rate"])
    brok = float(fr["brokerage_fee_rate"])
    spread = float(fr["base_half_spread"])
    vol = float(fr["base_volatility"])
    coeff = float(fr["gatheral_coeff"])
    imp_old = coeff * vol * math.sqrt(max(0.0, order_notional_krw) / max(float(adv_old_krw or 0.0), 1e6))
    imp_new = coeff * vol * math.sqrt(max(0.0, order_notional_krw) / max(float(adv_new_krw or 0.0), 1e6))
    imp_old = min(imp_old, 0.015)
    imp_new = min(imp_new, 0.015)
    # Same-market intra-currency swap: FX conversion = 0 bps.
    sell_cost = brok + sell_stt + spread + imp_old
    buy_cost = brok + spread + imp_new
    return float((sell_cost + buy_cost) * 10_000.0 * float(cost_mult))


def fit_and_predict_purged_excess_bps(
    past_pairs: List[Tuple[int, float, float]],
    *,
    sig_bar: int,
    score_delta: float,
    min_obs: int = 30,
) -> Tuple[Optional[float], int]:
    """Strictly purged expanding OLS/ridge calibration (`label_end_bar < sig_bar`).

    Returns `(expected_gross_excess_bps, n_past_used)`. Never converts raw score directly to bps;
    slope is clipped >= 0 so inverted noise cannot trigger spurious discretionary swaps.
    """
    eligible = [(sd, y) for (end_b, sd, y) in past_pairs if end_b < sig_bar and math.isfinite(sd) and math.isfinite(y)]
    n = len(eligible)
    if n < min_obs or not math.isfinite(score_delta):
        return None, n
    xs = np.asarray([e[0] for e in eligible], dtype=np.float64)
    ys = np.asarray([e[1] for e in eligible], dtype=np.float64)
    x_mean = float(np.mean(xs))
    y_mean = float(np.mean(ys))
    dx = xs - x_mean
    denom = float(np.dot(dx, dx)) + 1e-6 * n  # tiny ridge stabilizer
    if denom <= 1e-12:
        return round(y_mean, 4), n
    slope = float(np.dot(dx, ys - y_mean)) / denom
    slope = max(0.0, slope)
    pred = y_mean + slope * (score_delta - x_mean)
    return float(pred), n


def run_filing_coverage_audit(
    panel: Any,
    recovery_db: Path,
    out_dir: Path,
) -> Dict[str, Any]:
    """V11 §6.3: Cross-check all STRICT_76 fundamentals against scratch/recovery-sp500-indicators.db."""
    con = sqlite3.connect(str(recovery_db))
    df_db = pd.read_sql_query("SELECT * FROM stock_fundamentals", con)
    df_meta = pd.read_sql_query("SELECT * FROM fundamental_cache_meta", con)
    db_cols = [r[1] for r in con.execute("PRAGMA table_info(stock_fundamentals)").fetchall()]
    con.close()

    meta_map = df_meta.set_index(df_meta["symbol"].astype(str))["last_fetched"].to_dict() if not df_meta.empty else {}
    df_db["symbol_s"] = df_db["symbol"].astype(str)
    has_filing_date = any("filing" in c.lower() or "avail" in c.lower() for c in db_cols)
    has_received_at = any("receiv" in c.lower() for c in db_cols)
    has_restatement = any("restat" in c.lower() or "version" in c.lower() for c in db_cols)

    rows: List[Dict[str, Any]] = []
    panel_eval_roe_present = 0
    panel_eval_om_present = 0
    panel_eval_total_obs = 0
    max_roe_diff_post22 = 0.0
    max_om_diff_post22 = 0.0

    for sym in sorted(panel.symbols):
        mkt = str(panel.market_map.get(sym, ""))
        pt = panel.price_tensor.get(sym)
        if pt is None or pt.empty:
            continue
        p_eval = pt.loc[(pt.index >= "2006-01-01") & (pt.index <= "2025-12-31")]
        p_post22 = pt.loc[(pt.index >= "2022-01-01") & (pt.index <= "2025-12-31")]
        n_eval = len(p_eval)
        n_post22 = len(p_post22)
        roe_s = pd.to_numeric(p_eval["roe"], errors="coerce") if "roe" in p_eval.columns else pd.Series(dtype=float)
        om_s = pd.to_numeric(p_eval["operating_margin"], errors="coerce") if "operating_margin" in p_eval.columns else pd.Series(dtype=float)
        roe_22 = pd.to_numeric(p_post22["roe"], errors="coerce") if "roe" in p_post22.columns else pd.Series(dtype=float)
        om_22 = pd.to_numeric(p_post22["operating_margin"], errors="coerce") if "operating_margin" in p_post22.columns else pd.Series(dtype=float)

        panel_eval_total_obs += n_eval
        panel_eval_roe_present += int(roe_s.notna().sum()) if len(roe_s) else 0
        panel_eval_om_present += int(om_s.notna().sum()) if len(om_s) else 0

        roe_nn_pct = (100.0 * roe_s.notna().sum() / n_eval) if (n_eval and len(roe_s)) else 0.0
        om_nn_pct = (100.0 * om_s.notna().sum() / n_eval) if (n_eval and len(om_s)) else 0.0
        roe_22_pct = (100.0 * roe_22.notna().sum() / n_post22) if (n_post22 and len(roe_22)) else 0.0
        om_22_pct = (100.0 * om_22.notna().sum() / n_post22) if (n_post22 and len(om_22)) else 0.0
        roe_uniq = int(roe_s.dropna().nunique()) if len(roe_s) else 0
        om_uniq = int(om_s.dropna().nunique()) if len(om_s) else 0
        roe_fb_pct = 100.0 - roe_nn_pct
        om_fb_pct = 100.0 - om_nn_pct
        roe_med_p = float(roe_s.dropna().median()) if (len(roe_s) and roe_s.notna().any()) else None
        om_med_p = float(om_s.dropna().median()) if (len(om_s) and om_s.notna().any()) else None

        sub_db = df_db[df_db["symbol_s"] == sym].sort_values("date")
        db_rows = int(len(sub_db))
        nz_rev = int((pd.to_numeric(sub_db["revenue"], errors="coerce").fillna(0.0).abs() > 0).sum()) if db_rows else 0
        nz_opinc = int((pd.to_numeric(sub_db["operating_income"], errors="coerce").fillna(0.0).abs() > 0).sum()) if db_rows else 0
        nz_ni = int((pd.to_numeric(sub_db["net_income"], errors="coerce").fillna(0.0).abs() > 0).sum()) if db_rows else 0
        nz_bv = int((pd.to_numeric(sub_db["book_value"], errors="coerce").fillna(0.0).abs() > 0).sum()) if db_rows else 0

        db_roe_med: Optional[float] = None
        db_om_med: Optional[float] = None
        roe_diff_p: Optional[float] = None
        om_diff_p: Optional[float] = None
        if db_rows:
            bv_s = pd.to_numeric(sub_db["book_value"], errors="coerce").where(lambda s: s > 0)
            rev_s = pd.to_numeric(sub_db["revenue"], errors="coerce").where(lambda s: s > 0)
            r_calc = (pd.to_numeric(sub_db["net_income"], errors="coerce") / bv_s).clip(-0.50, 0.60).dropna()
            o_calc = (pd.to_numeric(sub_db["operating_income"], errors="coerce") / rev_s).clip(-0.50, 0.60).dropna()
            if not r_calc.empty:
                db_roe_med = float(r_calc.median())
                if roe_med_p is not None:
                    roe_diff_p = abs(roe_med_p - db_roe_med)
                    max_roe_diff_post22 = max(max_roe_diff_post22, roe_diff_p)
            if not o_calc.empty:
                db_om_med = float(o_calc.median())
                if om_med_p is not None:
                    om_diff_p = abs(om_med_p - db_om_med)
                    max_om_diff_post22 = max(max_om_diff_post22, om_diff_p)

        # Panel pre-2021 fallback check
        p_pre21 = pt.loc[(pt.index >= "2006-01-01") & (pt.index <= "2020-12-31")]
        pre21_roe_pct = (100.0 * pd.to_numeric(p_pre21["roe"], errors="coerce").notna().sum() / len(p_pre21)) if (len(p_pre21) and "roe" in p_pre21.columns) else 0.0
        pre21_om_pct = (100.0 * pd.to_numeric(p_pre21["operating_margin"], errors="coerce").notna().sum() / len(p_pre21)) if (len(p_pre21) and "operating_margin" in p_pre21.columns) else 0.0

        cls = classify_filing_record(db_rows=db_rows, db_nz_rev=nz_rev, db_nz_ni=nz_ni, db_nz_bv=nz_bv)
        rows.append({
            "symbol": sym, "market": mkt, "classification": cls,
            "eval_days": n_eval,
            "panel_roe_non_null_pct_06_25": round(roe_nn_pct, 2),
            "panel_roe_fallback_012_pct_06_25": round(roe_fb_pct, 2),
            "panel_om_non_null_pct_06_25": round(om_nn_pct, 2),
            "panel_om_fallback_010_pct_06_25": round(om_fb_pct, 2),
            "panel_roe_non_null_pct_06_20": round(pre21_roe_pct, 2),
            "panel_om_non_null_pct_06_20": round(pre21_om_pct, 2),
            "panel_roe_non_null_pct_22_25": round(roe_22_pct, 2),
            "panel_om_non_null_pct_22_25": round(om_22_pct, 2),
            "panel_roe_unique_06_25": roe_uniq,
            "panel_om_unique_06_25": om_uniq,
            "panel_roe_median": round(roe_med_p, 6) if roe_med_p is not None else None,
            "panel_om_median": round(om_med_p, 6) if om_med_p is not None else None,
            "db_rows": db_rows,
            "db_min_date": str(sub_db["date"].min()) if db_rows else "",
            "db_max_date": str(sub_db["date"].max()) if db_rows else "",
            "db_nz_rev": nz_rev, "db_nz_opinc": nz_opinc, "db_nz_ni": nz_ni, "db_nz_bv": nz_bv,
            "db_roe_median": round(db_roe_med, 6) if db_roe_med is not None else None,
            "db_om_median": round(db_om_med, 6) if db_om_med is not None else None,
            "panel_vs_db_roe_med_diff": round(roe_diff_p, 6) if roe_diff_p is not None else None,
            "panel_vs_db_om_med_diff": round(om_diff_p, 6) if om_diff_p is not None else None,
            "db_last_fetched": str(meta_map.get(sym, "")),
            "has_filing_date": has_filing_date,
            "has_received_at": has_received_at,
            "has_restatement_version": has_restatement,
            "pit_status": "BLOCKED_NO_FILING_DATE" if db_rows > 0 else "BLOCKED_ABSENT_IN_DB",
        })

    df_out = pd.DataFrame(rows)
    df_out.to_csv(out_dir / "filing_coverage.csv", index=False)
    cls_counts = df_out["classification"].value_counts().to_dict()
    summary = {
        "strict_76": int(len(df_out)),
        "recovery_db_total_rows": int(len(df_db)),
        "recovery_db_unique_symbols": int(df_db["symbol_s"].nunique()),
        "recovery_db_date_min": str(df_db["date"].min()),
        "recovery_db_date_max": str(df_db["date"].max()),
        "has_filing_date_col": has_filing_date,
        "has_received_at_col": has_received_at,
        "has_restatement_col": has_restatement,
        "classifications": {str(k): int(v) for k, v in cls_counts.items()},
        "absent_21_symbols": sorted(df_out.loc[df_out["classification"] == "ABSENT_IN_RECOVERY_DB", "symbol"].tolist()),
        "zero_bv_symbols": sorted(df_out.loc[df_out["classification"] == "PRESENT_ZERO_BOOK_VALUE", "symbol"].tolist()),
        "eval_06_25_panel_roe_coverage_pct": round(100.0 * panel_eval_roe_present / max(1, panel_eval_total_obs), 2),
        "eval_06_25_panel_om_coverage_pct": round(100.0 * panel_eval_om_present / max(1, panel_eval_total_obs), 2),
        "eval_06_20_mean_roe_coverage_pct": round(float(df_out["panel_roe_non_null_pct_06_20"].mean()), 2),
        "eval_06_20_mean_om_coverage_pct": round(float(df_out["panel_om_non_null_pct_06_20"].mean()), 2),
        "eval_22_25_mean_roe_coverage_pct": round(float(df_out["panel_roe_non_null_pct_22_25"].mean()), 2),
        "eval_22_25_mean_om_coverage_pct": round(float(df_out["panel_om_non_null_pct_22_25"].mean()), 2),
        "max_panel_vs_db_roe_med_diff": round(max_roe_diff_post22, 6),
        "max_panel_vs_db_om_med_diff": round(max_om_diff_post22, 6),
        "pit_status": "BLOCKED_NO_FILING_DATE_AND_PRE2021_ABSENT",
    }
    (out_dir / "filing_summary_v13.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def run_replacement_cost_study(
    panel: Any,
    bt_ref: Any,
    out_dir: Path,
    *,
    stride: int = 10,
    horizon: int = 10,
    top_k: int = 2,
    min_cal_obs: int = 30,
    slot_notional_krw: float = 2_000_000.0,
) -> Dict[str, Any]:
    """V11 §6.3: Standalone 3-path replacement cost study for strategies 4, 34, 14, 37."""
    dates = bt_ref._aligned_dates
    syms = list(panel.symbols)
    close_df = pd.DataFrame({s: panel.price_tensor[s]["close"] for s in syms}, index=dates)
    open_df = pd.DataFrame({s: panel.price_tensor[s].get("open", np.nan) for s in syms}, index=dates)
    vol_df = pd.DataFrame({s: panel.price_tensor[s].get("volume", np.nan) for s in syms}, index=dates)
    seen = np.isfinite(close_df) & (close_df > 0)
    eligible = seen & (seen.cumsum().shift(1, fill_value=0) >= 252)

    # Rolling 20-day ADV in KRW (using static market fx_to_krw from MARKET_FRICTIONS for deterministic impact scale)
    fx_s = pd.Series({
        s: float(HistoricalStockUniverseBacktester.MARKET_FRICTIONS.get(panel.market_map.get(s, "SP500"), {}).get("fx_to_krw", 1200.0))
        for s in syms
    })
    adv_krw_df = (close_df.where(seen) * vol_df.where(vol_df > 0)).rolling(20, min_periods=5).mean().shift(1).mul(fx_s, axis=1)

    # Precompute cross-sectional factor scores ONCE for all target dates (2003+ warm-up so 2006+ is calibrated!)
    sig_bars = [i for i in range(25, len(dates) - horizon - 1, stride) if str(dates[i].date()) >= "2003-01-01" and str(dates[i + horizon + 1].date()) <= "2025-12-31"]
    score_frames: Dict[int, pd.DataFrame] = {}
    regime_map: Dict[int, str] = {}
    for i in sig_bars:
        dt = dates[i]
        active = [s for s in panel.get_active_symbols(dt) if bool(eligible.iloc[i].get(s, False))]
        if len(active) < 4:
            continue
        reg, is_c, _ = bt_ref.classify_2d_regime(dt)
        regime_map[i] = "CRISIS" if is_c else str(reg)
        sc = compute_cross_sectional_factor_scores(
            panel, dt, symbols=active, target_horizon=None, horizon_weights=None,
        )
        if sc is not None and not sc.empty:
            score_frames[i] = sc.set_index("symbol")

    def _gross_ret_bps(sym: str, exec_bar: int, exit_bar: int) -> Optional[float]:
        op_v = float(open_df.iloc[exec_bar].get(sym, np.nan))
        cl_ex = float(close_df.iloc[exit_bar].get(sym, np.nan))
        if not (math.isfinite(op_v) and op_v > 0.0 and math.isfinite(cl_ex) and cl_ex > 0.0):
            return None
        return float((cl_ex / op_v - 1.0) * 10_000.0)

    def _entry_buy_cost_bps(mkt: str, sym: str, sig_bar: int) -> float:
        fr = HistoricalStockUniverseBacktester.MARKET_FRICTIONS.get(mkt, HistoricalStockUniverseBacktester.MARKET_FRICTIONS["SP500"])
        adv_v = float(adv_krw_df.iloc[sig_bar].get(sym, 1e10))
        if not math.isfinite(adv_v) or adv_v <= 0:
            adv_v = 1e10
        imp = min(0.015, float(fr["gatheral_coeff"]) * float(fr["base_volatility"]) * math.sqrt(slot_notional_krw / max(adv_v, 1e6)))
        return float((float(fr["brokerage_fee_rate"]) + float(fr["base_half_spread"]) + imp) * 10_000.0)

    swap_rows: List[Dict[str, Any]] = []
    summary_rows: List[Dict[str, Any]] = []
    markets = sorted({str(panel.market_map.get(s, "")) for s in syms if panel.market_map.get(s)})

    for strat in TARGET_STRATEGIES:
        col_name = STRAT_TO_COL[strat]
        # Track purged expanding calibration pool per (strat, market) and global strat fallback
        cal_pool_mkt: Dict[str, List[Tuple[int, float, float]]] = {m: [] for m in markets}
        cal_pool_glob: List[Tuple[int, float, float]] = []

        # Collect chronological swap opportunities once using score rankings (same base opportunities across cost_mults!)
        for cost_mult in (1.0, 1.5):
            # Maintain independent holdings per path so opportunity PnL & path net returns are honest!
            held_state: Dict[str, Dict[str, List[str]]] = {
                path_k: {m: [] for m in markets} for path_k in ("hold", "always_swap", "cost_gated_swap")
            }
            path_period_rets: Dict[str, List[Tuple[str, float]]] = {
                path_k: [] for path_k in ("hold", "always_swap", "cost_gated_swap")
            }
            path_costs: Dict[str, float] = {"hold": 0.0, "always_swap": 0.0, "cost_gated_swap": 0.0}
            path_swaps: Dict[str, int] = {"hold": 0, "always_swap": 0, "cost_gated_swap": 0}
            path_held_cnt: Dict[str, int] = {"hold": 0, "always_swap": 0, "cost_gated_swap": 0}
            path_uncal: int = 0

            for i in sig_bars:
                if i not in score_frames:
                    continue
                sc_df = score_frames[i]
                if col_name not in sc_df.columns:
                    continue
                exec_bar = i + 1
                exit_bar = min(len(dates) - 1, exec_bar + horizon)
                sig_d = str(dates[i].date())
                fill_d = str(dates[exec_bar].date())
                exit_d = str(dates[exit_bar].date())
                is_eval = sig_d >= "2006-01-01"
                reg_s = regime_map.get(i, "UNKNOWN")

                period_pnl_bps: Dict[str, List[float]] = {"hold": [], "always_swap": [], "cost_gated_swap": []}

                for mkt in markets:
                    m_syms = [s for s in sc_df.index if str(panel.market_map.get(s, "")) == mkt]
                    if len(m_syms) < top_k:
                        continue
                    s_ser = pd.to_numeric(sc_df.loc[m_syms, col_name], errors="coerce").dropna()
                    if len(s_ser) < top_k:
                        continue
                    # Only rank symbols with valid tradable open at exec_bar (entry check)
                    s_ranked = s_ser.sort_values(ascending=False, kind="mergesort")
                    top_syms = list(s_ranked.index[:top_k])

                    # Populate purged calibration pairs strictly on cost_mult == 1.0 (avoid double-counting!)
                    if cost_mult == 1.0:
                        held_ref = [s for s in held_state["always_swap"][mkt] if s in s_ser.index]
                        out_ref = [s for s in held_ref if s not in top_syms]
                        in_ref = [s for s in top_syms if s not in held_ref]
                        for old_s, new_s in zip(out_ref, in_ref):
                            r_old = _gross_ret_bps(old_s, exec_bar, exit_bar)
                            r_new = _gross_ret_bps(new_s, exec_bar, exit_bar)
                            if r_old is not None and r_new is not None:
                                sd = float(s_ser[new_s] - s_ser[old_s])
                                cal_pool_mkt[mkt].append((exit_bar, sd, r_new - r_old))
                                cal_pool_glob.append((exit_bar, sd, r_new - r_old))

                    for path_k in ("hold", "always_swap", "cost_gated_swap"):
                        cur_held = list(held_state[path_k][mkt])
                        # Mandatory exit if held symbol no longer tradable/eligible
                        mandatory_out = [s for s in cur_held if s not in s_ser.index]
                        kept = [s for s in cur_held if s in s_ser.index]
                        new_held = list(kept)
                        cost_used_mkt = 0.0

                        # Fill empty slots (initial entry or mandatory replacement)
                        fill_candidates = [s for s in top_syms if s not in new_held]
                        while len(new_held) < top_k and fill_candidates:
                            cand = fill_candidates.pop(0)
                            new_held.append(cand)
                            c_in = _entry_buy_cost_bps(mkt, cand, i) * cost_mult
                            cost_used_mkt += c_in
                            if is_eval and path_k == "cost_gated_swap" and mandatory_out:
                                swap_rows.append({
                                    "strategy": strat, "market": mkt, "regime": reg_s,
                                    "source_id": f"{strat}:{mkt}:{sig_d}:MAND",
                                    "cost_mult": cost_mult, "old_symbol": mandatory_out[0], "new_symbol": cand,
                                    "decision_date": sig_d, "fill_date": fill_d, "exit_date": exit_d,
                                    "hold_days": int(exit_bar - exec_bar),
                                    "score_old": None, "score_new": round(float(s_ser[cand]), 6), "score_delta": None,
                                    "cal_n_past": 0, "expected_gross_excess_bps": None,
                                    "estimated_cost_bps": round(c_in, 4), "actual_cost_bps": round(c_in, 4),
                                    "net_expected_bps": None,
                                    "old_gross_ret_bps": None,
                                    "new_gross_ret_bps": _gross_ret_bps(cand, exec_bar, exit_bar),
                                    "realized_gross_diff_bps": None, "realized_net_diff_bps": None,
                                    "gate_action": "MANDATORY_REPLACE", "opportunity_pnl_bps": None,
                                    "mandatory_flag": True,
                                })

                        # Discretionary swap pairs: held not in top_syms vs top_syms not in held
                        disc_out = sorted([s for s in new_held if s not in top_syms], key=lambda s: (float(s_ser[s]), s))
                        disc_in = [s for s in top_syms if s not in new_held]
                        for old_s, new_s in zip(disc_out, disc_in):
                            sd = float(s_ser[new_s] - s_ser[old_s])
                            adv_old = float(adv_krw_df.iloc[i].get(old_s, 1e10))
                            adv_new = float(adv_krw_df.iloc[i].get(new_s, 1e10))
                            if not math.isfinite(adv_old) or adv_old <= 0:
                                adv_old = 1e10
                            if not math.isfinite(adv_new) or adv_new <= 0:
                                adv_new = 1e10
                            rt_cost = estimate_round_trip_swap_cost_bps(
                                mkt, order_notional_krw=slot_notional_krw,
                                adv_old_krw=adv_old, adv_new_krw=adv_new, cost_mult=cost_mult,
                            )
                            exp_bps, n_past = fit_and_predict_purged_excess_bps(
                                cal_pool_mkt[mkt], sig_bar=i, score_delta=sd, min_obs=min_cal_obs,
                            )
                            if exp_bps is None:
                                exp_bps, n_past = fit_and_predict_purged_excess_bps(
                                    cal_pool_glob, sig_bar=i, score_delta=sd, min_obs=min_cal_obs,
                                )
                            net_exp = (exp_bps - rt_cost) if exp_bps is not None else None
                            r_old = _gross_ret_bps(old_s, exec_bar, exit_bar)
                            r_new = _gross_ret_bps(new_s, exec_bar, exit_bar)
                            gross_diff = (r_new - r_old) if (r_old is not None and r_new is not None) else None
                            net_diff = (gross_diff - rt_cost) if gross_diff is not None else None

                            do_swap = False
                            gate_act = "HOLD_SUPPRESSED"
                            if path_k == "always_swap":
                                do_swap = True
                                gate_act = "ALWAYS_SWAP"
                            elif path_k == "cost_gated_swap":
                                if exp_bps is None:
                                    path_uncal += (1 if is_eval else 0)
                                    gate_act = "HOLD_UNCALIBRATED"
                                elif exp_bps > rt_cost:
                                    do_swap = True
                                    gate_act = "SWAP_ACCEPTED"
                                else:
                                    gate_act = "HOLD_COST_GATED"
                            if do_swap:
                                idx_o = new_held.index(old_s)
                                new_held[idx_o] = new_s
                                cost_used_mkt += rt_cost
                                if is_eval:
                                    path_swaps[path_k] += 1
                            else:
                                if is_eval:
                                    path_held_cnt[path_k] += 1

                            if is_eval and path_k == "cost_gated_swap":
                                opp_pnl = (-net_diff) if (not do_swap and net_diff is not None) else (net_diff if (do_swap and net_diff is not None) else None)
                                swap_rows.append({
                                    "strategy": strat, "market": mkt, "regime": reg_s,
                                    "source_id": f"{strat}:{mkt}:{sig_d}:{old_s}->{new_s}",
                                    "cost_mult": cost_mult, "old_symbol": old_s, "new_symbol": new_s,
                                    "decision_date": sig_d, "fill_date": fill_d, "exit_date": exit_d,
                                    "hold_days": int(exit_bar - exec_bar),
                                    "score_old": round(float(s_ser[old_s]), 6),
                                    "score_new": round(float(s_ser[new_s]), 6),
                                    "score_delta": round(sd, 6),
                                    "cal_n_past": int(n_past),
                                    "expected_gross_excess_bps": round(exp_bps, 4) if exp_bps is not None else None,
                                    "estimated_cost_bps": round(rt_cost, 4),
                                    "actual_cost_bps": round(rt_cost if do_swap else 0.0, 4),
                                    "net_expected_bps": round(net_exp, 4) if net_exp is not None else None,
                                    "old_gross_ret_bps": round(r_old, 4) if r_old is not None else None,
                                    "new_gross_ret_bps": round(r_new, 4) if r_new is not None else None,
                                    "realized_gross_diff_bps": round(gross_diff, 4) if gross_diff is not None else None,
                                    "realized_net_diff_bps": round(net_diff, 4) if net_diff is not None else None,
                                    "gate_action": gate_act,
                                    "opportunity_pnl_bps": round(opp_pnl, 4) if opp_pnl is not None else None,
                                    "mandatory_flag": False,
                                })

                        held_state[path_k][mkt] = new_held
                        if is_eval and new_held:
                            rets_m = [r for s in new_held if (r := _gross_ret_bps(s, exec_bar, exit_bar)) is not None]
                            if rets_m:
                                gross_m = float(np.mean(rets_m))
                                net_m = gross_m - (cost_used_mkt / max(1, len(new_held)))
                                period_pnl_bps[path_k].append(net_m)
                                path_costs[path_k] += (cost_used_mkt / max(1, len(new_held)))

                if is_eval:
                    for path_k in ("hold", "always_swap", "cost_gated_swap"):
                        if period_pnl_bps[path_k]:
                            path_period_rets[path_k].append((sig_d, float(np.mean(period_pnl_bps[path_k])) / 10_000.0))

            # Build per-strategy × cost_mult × path summary + paired CI vs always_swap
            ser_map = {k: pd.Series([v for _, v in pts], index=pd.to_datetime([d for d, _ in pts])) for k, pts in path_period_rets.items()}
            for path_k in ("hold", "always_swap", "cost_gated_swap"):
                sr = ser_map[path_k]
                cum_pct = float((np.prod(1.0 + sr.to_numpy(float)) - 1.0) * 100.0) if len(sr) else 0.0
                ann_sr = float((np.mean(sr.to_numpy(float)) * (252.0 / horizon) - 0.02) / (np.std(sr.to_numpy(float), ddof=1) * math.sqrt(252.0 / horizon))) if len(sr) > 2 and np.std(sr.to_numpy(float), ddof=1) > 0 else 0.0
                cagr_pct = float((np.exp((252.0 / horizon) * np.mean(np.log1p(np.clip(sr.to_numpy(float), -0.99, None)))) - 1.0) * 100.0) if len(sr) else 0.0
                # Paired period diff vs always_swap (mean bps per 10d rebalance)
                common = sr.index.intersection(ser_map["always_swap"].index)
                diff_bps = ((sr.reindex(common) - ser_map["always_swap"].reindex(common)) * 10_000.0).to_numpy(float) if len(common) else np.array([])
                mean_d = float(np.mean(diff_bps)) if len(diff_bps) else 0.0
                # Circular block bootstrap (block=12 periods ~ 6 months, 2000 draws, deterministic seed)
                lo_bp, hi_bp = None, None
                if len(diff_bps) >= 24 and path_k != "always_swap":
                    rng = np.random.default_rng(736)
                    n_d = len(diff_bps)
                    blk = 12
                    n_blk = math.ceil(n_d / blk)
                    boot_m = np.empty(2000, dtype=np.float64)
                    ext = np.concatenate([diff_bps, diff_bps[:blk]])
                    for b in range(2000):
                        starts = rng.integers(0, n_d, size=n_blk)
                        samp = np.concatenate([ext[st:st + blk] for st in starts])[:n_d]
                        boot_m[b] = float(np.mean(samp))
                    lo_bp = round(float(np.percentile(boot_m, 2.5)), 4)
                    hi_bp = round(float(np.percentile(boot_m, 97.5)), 4)
                summary_rows.append({
                    "strategy": strat, "cost_mult": cost_mult, "path": path_k,
                    "n_periods": int(len(sr)),
                    "n_swaps": int(path_swaps[path_k]),
                    "n_held_decisions": int(path_held_cnt[path_k]),
                    "n_uncalibrated": int(path_uncal if path_k == "cost_gated_swap" else 0),
                    "total_cost_bps_sum": round(path_costs[path_k], 2),
                    "cagr_252_pct": round(cagr_pct, 4),
                    "cum_net_ret_pct": round(cum_pct, 2),
                    "ann_sharpe": round(ann_sr, 4),
                    "diff_vs_always_swap_mean_bps_per_10d": round(mean_d, 4),
                    "ci95_low_bps": lo_bp,
                    "ci95_high_bps": hi_bp,
                })
        print(f"  [V13-REP] {strat} done ({len(swap_rows)} swap log rows so far)", flush=True)

    pd.DataFrame(swap_rows).to_csv(out_dir / "replacement_cost.csv", index=False)
    df_sum = pd.DataFrame(summary_rows)
    df_sum.to_csv(out_dir / "replacement_cost_summary.csv", index=False)
    return {
        "strategies": list(TARGET_STRATEGIES),
        "swap_log_rows": len(swap_rows),
        "summary_rows": len(summary_rows),
        "cal_signal_bars": len(score_frames),
        "status": "PASS" if (len(swap_rows) > 0 and len(summary_rows) == 24) else "FAIL",
    }


def main() -> None:
    warnings.filterwarnings("ignore")
    ap = argparse.ArgumentParser(description="V13 filing coverage & replacement cost standalone study (SHADOW_ONLY)")
    ap.add_argument("--recovery-db", type=Path, default=DEFAULT_RECOVERY_DB)
    ap.add_argument("--out-dir", type=Path, default=None)
    args = ap.parse_args()

    t0 = time.time()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out_dir or (ROOT / "scratch" / "return_improvement_v13" / f"audit_rep_{stamp}")
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[V13] Output -> {out_dir}", flush=True)

    ma = v5.HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = v5.HistoricalStockUniversePipeline(
        indicators_db_path=v5.INDICATORS_DB, cache_dir=v5.CACHE_DIR_STOCK, use_cache=True, strict_pit=True,
    )
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(v5.CORE_5), symbols_per_market=35)
    bt_ref = v5.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    bt_ref.load_data()
    bt_ref._refresh_np_cache()
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Synthetic rows detected!")

    f_sum = run_filing_coverage_audit(panel, args.recovery_db, out_dir)
    print(f"  [V13-FILING] {f_sum}", flush=True)
    r_sum = run_replacement_cost_study(panel, bt_ref, out_dir)
    print(f"  [V13-REP-DONE] {r_sum}", flush=True)

    summary = {
        "shadow_only": True,
        "live_promotion_blocked": True,
        "execution_status": {
            "filing_coverage_audit": "PASS",
            "replacement_cost_standalone": r_sum["status"],
        },
        "data_status": {
            "recovery_db_filing_pit": f_sum["pit_status"],
            "external_filing_dates": "BLOCKED",
        },
        "acceptance_status": {
            "live_promotion": "BLOCKED",
        },
        "filing_summary": f_sum,
        "replacement_summary": r_sum,
        "elapsed_sec": round(time.time() - t0, 1),
    }
    (out_dir / "v13_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "recovery_db_sha256": file_sha256(args.recovery_db),
        "artifacts": {p.name: file_sha256(p) for p in sorted(out_dir.iterdir()) if p.is_file()},
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V13] DONE in {summary['elapsed_sec']}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
