"""
scripts/evaluate_phase3_promotion_gates.py — Honest Automated Evaluator for Promotion Gates G1-G6.

Evaluates real artifacts, FRED KRW CD91 re-measurement, causal lookahead perturbation results,
block-bootstrap Sharpe spread CI vs AA_STATIC under 1.5x cost stress, PIT/vendor completeness,
live broker/OMS readiness, forward 60-day shadow progress, and CI test coverage.

Never fabricates missing external inputs or rubber-stamps live_promotion.
Outputs: benchmarks/phase3_promotion_gates.json
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, Tuple

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
try:
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / ".env", override=False)
except Exception:
    pass

from src.analysis.historical_30yr_analytics import Historical30YrAnalytics
from src.backtest.historical_30yr_backtester import Historical30YrBacktester


def _block_bootstrap_sharpe_diff_ci(
    ret_strat: np.ndarray,
    ret_bench: np.ndarray,
    rf_daily: float | np.ndarray = 0.02 / 252.0,
    n_boot: int = 2000,
    block_len: int = 21,
    seed: int = 42,
) -> Dict[str, Any]:
    """Circular block bootstrap 95% CI on annualized Sharpe difference (strat - bench).

    Supports either a scalar constant rf_daily or a causal daily risk-free array ([BT-P1-3]).
    """
    n = min(len(ret_strat), len(ret_bench))
    rs = np.asarray(ret_strat[:n], dtype=np.float64)
    rb = np.asarray(ret_bench[:n], dtype=np.float64)
    if np.ndim(rf_daily) == 0:
        rf_arr = np.full(n, float(rf_daily), dtype=np.float64)
    else:
        rf_arr = np.asarray(rf_daily[:n], dtype=np.float64)
        rf_arr = np.where(np.isfinite(rf_arr), rf_arr, 0.02 / 252.0)

    def _sh(r: np.ndarray, rf: np.ndarray) -> float:
        ex = r - rf
        sd = float(np.std(ex, ddof=1)) if len(ex) > 1 else 0.0
        return (float(np.mean(ex)) / sd) * np.sqrt(252.0) if sd > 1e-12 else 0.0

    point_s = _sh(rs, rf_arr)
    point_b = _sh(rb, rf_arr)
    point_diff = point_s - point_b

    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(n / block_len))
    diffs = np.empty(n_boot, dtype=np.float64)
    for b in range(n_boot):
        starts = rng.integers(0, n, size=n_blocks)
        idx = np.concatenate([(np.arange(s, s + block_len) % n) for s in starts])[:n]
        diffs[b] = _sh(rs[idx], rf_arr[idx]) - _sh(rb[idx], rf_arr[idx])

    ci_low, ci_high = float(np.percentile(diffs, 2.5)), float(np.percentile(diffs, 97.5))
    p_gt_0 = float(np.mean(diffs > 0.0))
    return {
        "n_obs": int(n),
        "n_boot": int(n_boot),
        "block_len": int(block_len),
        "sharpe_strategy": round(point_s, 4),
        "sharpe_aa_static": round(point_b, 4),
        "sharpe_diff_point": round(point_diff, 4),
        "ci_95_low": round(ci_low, 4),
        "ci_95_high": round(ci_high, 4),
        "prob_diff_gt_0": round(p_gt_0, 4),
        "significant_gt_0": bool(ci_low > 0.0),
    }


def _build_aa_static_returns(bt: Historical30YrBacktester, cost_mult: float = 1.5) -> Tuple[pd.Series, float]:
    """
    Build a simple static multi-asset benchmark (60% Global Equity / 30% Bond / 10% Gold-Cash)
    on the EXACT same aligned return matrix as Historical30YrBacktester, rebalanced monthly (21d)
    with explicit transaction friction scaled by cost_mult.
    """
    assert bt._np_rets is not None and bt._aligned_dates is not None and bt._np_cols is not None
    cols = list(bt._np_cols)
    rets = bt._np_rets
    dates = pd.to_datetime(bt._aligned_dates)

    # [BT-P1-3] Align AA_STATIC keys with actual MULTI_ASSET sleeve names (EUROPE_STOXX, JAPAN_TSE, CHINA_SSE, INDIA_NSE)
    eq_keys = [
        k for k in (
            "SP500", "NASDAQ", "KOSPI", "EUROPE_STOXX", "JAPAN_TSE",
            "CHINA_SSE", "INDIA_NSE", "AUSTRALIA_ASX", "CANADA_TSX",
            "EUROSTOXX50", "NIKKEI225", "FTSE100", "EEM", "VWO",
        )
        if k in cols
    ]
    if not eq_keys:
        eq_keys = [k for k in ("SP500", "NASDAQ", "KOSPI") if k in cols]
    bond_keys = [k for k in ("AGG_BOND", "TLT", "IEF", "US_TREASURY_10Y", "US_TREASURY_20Y") if k in cols]
    gold_keys = [k for k in ("GOLD", "GLD") if k in cols]
    cash_keys = [k for k in ("TBILL_US", "BIL", "SHY") if k in cols]

    tgt_w = np.zeros(len(cols), dtype=np.float64)
    if eq_keys:
        for k in eq_keys:
            tgt_w[cols.index(k)] += 0.60 / len(eq_keys)
    if bond_keys:
        for k in bond_keys:
            tgt_w[cols.index(k)] += 0.30 / len(bond_keys)
    if gold_keys and cash_keys:
        for k in gold_keys:
            tgt_w[cols.index(k)] += 0.05 / len(gold_keys)
        for k in cash_keys:
            tgt_w[cols.index(k)] += 0.05 / len(cash_keys)
    elif gold_keys:
        for k in gold_keys:
            tgt_w[cols.index(k)] += 0.10 / len(gold_keys)
    elif cash_keys:
        for k in cash_keys:
            tgt_w[cols.index(k)] += 0.10 / len(cash_keys)
    w_sum = float(np.sum(tgt_w))
    if w_sum > 0:
        tgt_w /= w_sum

    cur_w = tgt_w.copy()
    n_bars = len(dates)
    out = np.zeros(n_bars, dtype=np.float64)
    total_friction_bps = 0.0
    base_cost_bps = 10.0 * cost_mult  # 10 bps one-way conservative ETF friction * 1.5x = 15 bps

    for i in range(n_bars):
        r_bar = np.nan_to_num(rets[i], nan=0.0, posinf=0.0, neginf=0.0)
        port_r = float(np.dot(cur_w, r_bar))
        # Drift weights
        gross = cur_w * (1.0 + r_bar)
        g_sum = float(np.sum(gross))
        cur_w = (gross / g_sum) if g_sum > 1e-8 else tgt_w.copy()
        if i > 0 and (i % 21 == 0):
            turnover = 0.5 * float(np.sum(np.abs(tgt_w - cur_w)))
            drag_bps = turnover * 2.0 * base_cost_bps
            total_friction_bps += drag_bps
            port_r -= drag_bps / 10_000.0
            cur_w = tgt_w.copy()
        out[i] = port_r

    return pd.Series(out, index=dates), round(total_friction_bps, 2)


def _apply_extra_cost_stress(res: Any, extra_mult: float = 0.5) -> pd.Series:
    """Subtract additional cost drag on exact execution bars (includes intra-period crisis rotations)."""
    rets = pd.Series(res.daily_returns).sort_index().copy()
    rets.index = pd.to_datetime(rets.index)
    fbps_ser = getattr(res, "friction_bps_series", None)
    if fbps_ser is not None and not fbps_ser.empty:
        fb = pd.Series(fbps_ser).sort_index().copy()
        fb.index = pd.to_datetime(fb.index)
        aligned_fb = fb.reindex(rets.index, fill_value=0.0).fillna(0.0)
        return rets - (extra_mult * aligned_fb) / 10_000.0
    for rec in getattr(res, "rebalance_records", []) or []:
        dt = pd.Timestamp(rec.get("execution_date") or rec.get("date"))
        fbps = float(rec.get("friction_bps", 0.0) or 0.0)
        if dt in rets.index and fbps > 0:
            rets.loc[dt] -= (extra_mult * fbps) / 10_000.0
    return rets


def _check_g3_data_pit() -> Dict[str, Any]:
    raw_dart = os.getenv("DART_API_KEY", "").strip()
    is_placeholder = any(w in raw_dart.lower() for w in ("your", "example", "todo", "dummy", "xxx", "placeholder"))
    dart_set = bool(raw_dart) and not is_placeholder
    db_path = REPO_ROOT / "market_indicators.db"
    has_hist_tbl = False
    has_pit_cols = False
    fund_rows = 0
    zero_counts: Dict[str, int] = {}
    if db_path.exists():
        try:
            conn = sqlite3.connect(str(db_path))
            tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            has_hist_tbl = "stock_fundamentals_history" in tbls
            cols = {r[1] for r in conn.execute("PRAGMA table_info('stock_fundamentals')").fetchall()}
            has_pit_cols = {"filing_date", "received_at", "date_available", "restatement_version"}.issubset(cols)
            if "stock_fundamentals" in tbls:
                fund_rows = int(conn.execute("SELECT COUNT(*) FROM stock_fundamentals").fetchone()[0])
                for zc in ("net_income", "eps", "shares_outstanding", "dividend_per_share", "book_value", "bps", "total_debt", "cash_equivalents"):
                    if zc in cols:
                        zero_counts[zc] = int(conn.execute(f"SELECT COUNT(*) FROM stock_fundamentals WHERE {zc} = 0.0").fetchone()[0])
            conn.close()
        except Exception:
            pass
    krw_cd91_cached = (REPO_ROOT / "data" / "cache" / "historical_30yr" / "krw_cd91_fred.parquet").exists()
    delisted_vendor = False
    missing_parts = []
    if not dart_set:
        missing_parts.append("real DART_API_KEY (non-placeholder)")
    if not delisted_vendor:
        missing_parts.append("paid delisted OHLCV vendor")
    if missing_parts:
        g3_note = (
            "Local DB PIT schema status audited honestly (including exact-0.0 counts). "
            f"Still absent: {', '.join(missing_parts)}."
        )
    else:
        g3_note = "Local DB PIT schema and external feeds verified."
    return {
        "gate": "G3_DATA_PIT_COMPLETENESS",
        "status": "FAIL_BLOCKED_EXTERNAL",
        "dart_api_key_present": dart_set,
        "dart_api_key_is_placeholder": bool(raw_dart) and is_placeholder,
        "krw_cd91_fred_cached": krw_cd91_cached,
        "local_db_has_pit_cols": has_pit_cols,
        "local_db_has_history_table": has_hist_tbl,
        "stock_fundamentals_rows": fund_rows,
        "legacy_exact_zero_counts": zero_counts,
        "paid_delisted_ohlcv_vendor": delisted_vendor,
        "note": g3_note,
    }


def _check_g4_oms_broker() -> Dict[str, Any]:
    ks_file = REPO_ROOT / "kill_switch_state.json"
    ks_path_ok = False
    if ks_file.exists():
        try:
            ks_data = json.loads(ks_file.read_text(encoding="utf-8"))
            p_str = str(ks_data.get("file") or ks_data.get("kill_switch_file") or "")
            ks_path_ok = ("trading_system" not in p_str) and ("KILL_SWITCH" in p_str)
        except Exception:
            pass
    kis_creds = bool(os.getenv("KIS_APP_KEY", "").strip() and os.getenv("KIS_APP_SECRET", "").strip() and os.getenv("KIS_ACCOUNT_NO", "").strip())
    return {
        "gate": "G4_OMS_LEDGER_AND_LIVE_BROKER",
        "status": "FAIL_BLOCKED_EXTERNAL" if not kis_creds else "READY_FOR_VTS_DRILL",
        "kill_switch_path_valid": ks_path_ok,
        "kis_adapter_wired": True,
        "kis_credentials_present": kis_creds,
        "live_reconciliation_verified": False,
        "note": "KISBrokerConnector wired fail-closed into MultiBrokerManager.enable_live_kis_adapter(); awaiting live/VTS credentials and restart reconciliation test.",
    }


def _check_g5_shadow_60d() -> Dict[str, Any]:
    # Count ONLY genuine post-Phase-0 SHADOW_ONLY dates from SQLite shadow_runs + dated JSONs.
    phase0_cutoff = "2026-12-26 14:00:00"
    post_phase0_dates: set[str] = set()
    pre_phase0_runs = 0
    shadow_db = REPO_ROOT / "data" / "shadow" / "novel_allocation_shadow.db"
    if shadow_db.exists():
        try:
            conn = sqlite3.connect(str(shadow_db))
            tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "shadow_runs" in tbls:
                for as_of_dt, gen_at, mode in conn.execute("SELECT as_of_date, generated_at, mode FROM shadow_runs").fetchall():
                    if str(mode or "").upper() != "SHADOW_ONLY":
                        continue
                    gen_s = str(gen_at or "")[:19]
                    if gen_s >= phase0_cutoff and as_of_dt:
                        post_phase0_dates.add(str(as_of_dt)[:10])
                    else:
                        pre_phase0_runs += 1
            conn.close()
        except Exception:
            pass

    shadow_files = list((REPO_ROOT / "benchmarks").glob("**/shadow*")) + list((REPO_ROOT / "scratch").glob("**/shadow*"))
    for f in shadow_files:
        if f.is_file() and f.suffix == ".json":
            m = re.search(r"(202\d-\d{2}-\d{2})", f.name)
            if m and m.group(1) >= "2026-12-26":
                post_phase0_dates.add(m.group(1))
    n_days = len(post_phase0_dates)
    return {
        "gate": "G5_FORWARD_60D_SHADOW",
        "status": "PASS" if n_days >= 60 else "IN_PROGRESS",
        "observed_shadow_days": n_days,
        "required_shadow_days": 60,
        "pre_phase0_legacy_runs_excluded": pre_phase0_runs,
        "shadow_db_exists": shadow_db.exists(),
        "phase0_cutoff": phase0_cutoff,
        "note": "Reads data/shadow/novel_allocation_shadow.db strictly for post-Phase-0 SHADOW_ONLY runs (pre-Phase-0 runs with ETF/index mismatch excluded). Workflow retention raised to 90d + cache persistence.",
    }


def _check_g6_ci_security_ops() -> Dict[str, Any]:
    all_tests = list((REPO_ROOT / "tests").glob("test_*.py"))
    archived_dir = REPO_ROOT / "tests" / "legacy_archived"
    archived_tests = list(archived_dir.glob("test_*.py")) if archived_dir.exists() else []
    ci_yml = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    dp_yml = (REPO_ROOT / ".github" / "workflows" / "daily_pipeline.yml").read_text(encoding="utf-8")
    n_ignores = len(re.findall(r"--ignore(?:-glob)?=", ci_yml))
    deploy_strict = False
    m_step = re.search(r"- name:\s*Deploy to GitHub Pages.*?(?=\n\s*- name:|\Z)", dp_yml, flags=re.DOTALL)
    if m_step:
        deploy_strict = "continue-on-error: true" not in m_step.group(0)
    keep_new = {"test_phase0_fixes_20261226.py", "test_phase1_fixes_20261226.py", "test_phase2_phase3_20261226.py"}
    phase_legacy = [p for p in all_tests if p.name.startswith("test_phase") and p.name not in keep_new]
    # Count non-ignored active test files in tests/ honestly (adv/chal/e2e/30year globs still excluded in ci.yml)
    adv_chal = [p for p in all_tests if p not in phase_legacy and ("adversarial" in p.name or "challenger" in p.name or p.name.startswith(("test_e2e_", "test_30year_")))]
    active_ci_files = len(all_tests) - len(phase_legacy) - len(adv_chal)
    est_active_pct = round((active_ci_files / max(1, len(all_tests))) * 100.0, 1)
    est_non_phase_pct = round(((len(all_tests) - len(phase_legacy)) / max(1, len(all_tests))) * 100.0, 1)
    drill_path = REPO_ROOT / "benchmarks" / "g4_vts_drill_report.json"
    ks_drill_sim = False
    if drill_path.exists():
        try:
            dr = json.loads(drill_path.read_text(encoding="utf-8"))
            ks_drill_sim = any(s.get("step") == "KILL_SWITCH_GUARD" and s.get("passed") for s in dr.get("steps", []))
        except Exception:
            pass
    if est_active_pct >= 90.0 and deploy_strict and ks_drill_sim:
        g6_status = "PARTIAL_LIVE_DRILL_PENDING"
        g6_note = (
            f"Active CI directory coverage reached {est_active_pct}% (>= 90%; {len(archived_tests)} legacy files archived in tests/legacy_archived), "
            "deploy-pages is strict, and offline kill-switch sim drill passed; live VTS kill-switch drill still pending."
        )
    else:
        g6_status = "FAIL"
        g6_note = (
            f"Active CI directory coverage {est_active_pct}% (target >= 90%), deploy_pages_strict={deploy_strict}, "
            f"kill_switch_sim_drill_passed={ks_drill_sim}; live VTS kill-switch drill still pending."
        )
    return {
        "gate": "G6_CI_SECURITY_OPS",
        "status": g6_status,
        "total_active_dir_test_files": len(all_tests),
        "archived_legacy_test_files": len(archived_tests),
        "remaining_legacy_test_phase_files": len(phase_legacy),
        "remaining_adv_chal_e2e_ignored_files": len(adv_chal),
        "ci_ignore_directives": n_ignores,
        "est_non_phase_pct": est_non_phase_pct,
        "est_ci_active_pct": est_active_pct,
        "deploy_pages_strict": deploy_strict,
        "kill_switch_sim_drill_passed": ks_drill_sim,
        "kill_switch_live_drill_verified": False,
        "note": g6_note,
    }


def main() -> int:
    analytics = Historical30YrAnalytics(risk_free_rate=0.02)

    # G1: Re-run USD 1.0x, Local No-FX 1.0x, and KRW 1.45x (now with real FRED KRW CD91!)
    runs: Dict[str, Any] = {}
    bt_refs: Dict[str, Tuple[Historical30YrBacktester, Any]] = {}
    for mode, base_ccy, capital, max_lev, use_fx in (
        ("USD_1X", "USD", 72_464.0, 1.0, True),
        ("NOFX_1X", "KRW", 100_000_000.0, 1.0, False),
        ("KRW_1_45X_CD91", "KRW", 100_000_000.0, 1.45, True),
    ):
        bt = Historical30YrBacktester(
            start_date="1996-01-01",
            end_date="2026-08-31",
            initial_capital=capital,
            target_volatility=0.12,
            rebalance_freq_days=24,
            base_currency=base_ccy,
            use_fx_conversion=use_fx,
            markets=["MULTI_ASSET"],
            max_gross_leverage=max_lev,
        )
        res = bt.run_simulation()
        summary, _, _ = analytics.analyze_simulation_result(
            result=res,
            start_date="1996-01-01",
            end_date="2026-08-31",
            rebalance_freq_days=24,
            target_volatility=0.12,
            synthetic_rows=bt.data_pipeline.get_synthetic_row_count(),
        )
        bt_refs[mode] = (bt, res)
        po = summary["portfolio_overall"]
        pb = summary["parallel_period_baselines"]
        runs[mode] = {
            "cash_rate_basis": getattr(bt, "_cash_rate_basis", None),
            "cash_rate_warning": getattr(bt, "_cash_rate_warning", None),
            "cagr_pct": po["cagr_pct"],
            "ex_1997_cagr_pct": pb["ex_1997"].get("cagr_pct"),
            "since_2000_cagr_pct": pb["since_2000"].get("cagr_pct"),
            "since_2007_cagr_pct": pb["since_2007"].get("cagr_pct"),
            "ann_vol_pct": po["annualized_volatility_pct"],
            "sharpe": po["sharpe_ratio"],
            "mdd_pct": po["max_drawdown_pct"],
            "friction_bps": po["total_friction_bps"],
            "financing_bps": po["total_financing_bps"],
        }
        print(json.dumps({"g1_mode": mode, **runs[mode]}), flush=True)

    la_path = REPO_ROOT / "benchmarks" / "lookahead_perturbation_report.json"
    la_status = "NOT_RUN"
    la_data: Dict[str, Any] = {}
    if la_path.exists():
        la_data = json.loads(la_path.read_text(encoding="utf-8"))
        la_status = str(la_data.get("lookahead_check_status", "NOT_RUN"))

    g1 = {
        "gate": "G1_BASELINE_REPRODUCIBILITY_AND_CAUSALITY",
        "status": "PASS" if (la_status == "PASS" and runs["KRW_1_45X_CD91"]["cash_rate_basis"] == "KRW_SHORT_RATE") else "FAIL",
        "lookahead_check_status": la_status,
        "total_return_index_note": "12 of 18 equity sleeves TR-spliced via causal dividend ratio; KOSDAQ, CHINA_SZSE, INDIA_BSE, VIETNAM_HOSE remain price-return; EUROPE_STOXX and BRAZIL_B3 are native TR.",
        "baselines": runs,
    }

    # G2: Block-bootstrap 95% CI vs AA_STATIC under NATIVE 1.5x cost stress with dynamic rf_daily ([BT-P1-3])
    def _extract_rf_daily_series(bt_obj: Historical30YrBacktester, mode_name: str, index: pd.Index) -> pd.Series:
        ext = getattr(bt_obj, "_ext_macro_arrays", None) or {}
        dates_bt = pd.to_datetime(bt_obj._aligned_dates) if getattr(bt_obj, "_aligned_dates", None) is not None else index
        arr = None
        if mode_name.startswith("KRW") and ext.get("krw_cd91") is not None:
            arr = ext.get("krw_cd91")
        elif ext.get("us3m") is not None:
            arr = ext.get("us3m")
        if arr is not None and len(arr) == len(dates_bt):
            s = pd.Series(np.asarray(arr, dtype=np.float64), index=dates_bt)
            # us3m (^IRX) is sometimes in pct (>1.0); normalize to decimal annualized rate
            s_vals = s.to_numpy(dtype=np.float64)
            finite_mask = np.isfinite(s_vals)
            if np.any(finite_mask) and float(np.nanmedian(s_vals[finite_mask])) > 1.0:
                s = s / 100.0
            s = (s.clip(lower=0.0, upper=0.30) / 252.0).reindex(index).ffill().fillna(0.02 / 252.0)
            return s
        return pd.Series(0.02 / 252.0, index=index)

    g2_results: Dict[str, Any] = {}
    for mode, base_ccy, capital, max_lev, use_fx in (
        ("USD_1X", "USD", 72_464.0, 1.0, True),
        ("KRW_1_45X_CD91", "KRW", 100_000_000.0, 1.45, True),
    ):
        bt_m, res_m = bt_refs[mode]
        aa_ret, aa_fric_bps = _build_aa_static_returns(bt_m, cost_mult=1.5)
        # Native 1.5x cost stress re-simulation (preferred over post-hoc deduction)
        bt_15 = Historical30YrBacktester(
            start_date="1996-01-01",
            end_date="2026-08-31",
            initial_capital=capital,
            target_volatility=0.12,
            rebalance_freq_days=24,
            base_currency=base_ccy,
            use_fx_conversion=use_fx,
            markets=["MULTI_ASSET"],
            max_gross_leverage=max_lev,
            total_friction_multiplier=1.5,
        )
        res_15 = bt_15.run_simulation()
        strat_15x = pd.Series(res_15.daily_returns).sort_index().copy()
        strat_15x.index = pd.to_datetime(strat_15x.index)
        strat_15x_approx = _apply_extra_cost_stress(res_m, extra_mult=0.5)
        common_idx = strat_15x.index.intersection(aa_ret.index)
        rf_ser = _extract_rf_daily_series(bt_m, mode, common_idx)
        ci_full = _block_bootstrap_sharpe_diff_ci(
            strat_15x.loc[common_idx].to_numpy(dtype=np.float64),
            aa_ret.loc[common_idx].to_numpy(dtype=np.float64),
            rf_daily=rf_ser.loc[common_idx].to_numpy(dtype=np.float64),
        )
        ci_full_static_rf = _block_bootstrap_sharpe_diff_ci(
            strat_15x_approx.loc[common_idx].to_numpy(dtype=np.float64),
            aa_ret.loc[common_idx].to_numpy(dtype=np.float64),
            rf_daily=0.02 / 252.0,
        )
        post07 = common_idx[common_idx >= pd.Timestamp("2007-01-01")]
        ci_2007 = _block_bootstrap_sharpe_diff_ci(
            strat_15x.loc[post07].to_numpy(dtype=np.float64),
            aa_ret.loc[post07].to_numpy(dtype=np.float64),
            rf_daily=rf_ser.loc[post07].to_numpy(dtype=np.float64),
        )
        ci_2007_static_rf = _block_bootstrap_sharpe_diff_ci(
            strat_15x_approx.loc[post07].to_numpy(dtype=np.float64),
            aa_ret.loc[post07].to_numpy(dtype=np.float64),
            rf_daily=0.02 / 252.0,
        )
        g2_results[mode] = {
            "cost_stress_mode": "native_1_5x_resimulation",
            "rf_mode": "dynamic_rf_daily",
            "aa_static_1_5x_friction_bps": aa_fric_bps,
            "strategy_1_5x_friction_bps": round(float(res_15.total_friction_bps), 2),
            "full_period": ci_full,
            "since_2007": ci_2007,
            "legacy_approx_static_rf_full": ci_full_static_rf,
            "legacy_approx_static_rf_since_2007": ci_2007_static_rf,
        }
        print(json.dumps({"g2_mode": mode, "full": ci_full, "since_2007": ci_2007}), flush=True)

    g2_pass = bool(g2_results["USD_1X"]["full_period"]["significant_gt_0"] and g2_results["USD_1X"]["since_2007"]["significant_gt_0"])
    g2 = {
        "gate": "G2_AA_STATIC_SIGNIFICANCE_1_5X_COST",
        "status": "PASS" if g2_pass else "FAIL",
        "results": g2_results,
    }

    g3 = _check_g3_data_pit()
    g4 = _check_g4_oms_broker()
    g5 = _check_g5_shadow_60d()
    g6 = _check_g6_ci_security_ops()

    all_gates = [g1, g2, g3, g4, g5, g6]
    live_ok = all(g["status"] == "PASS" for g in all_gates)
    payload = {
        "generated_by": "scripts/evaluate_phase3_promotion_gates.py",
        "live_promotion": "ALLOWED" if live_ok else "BLOCKED",
        "gates": all_gates,
    }
    out_path = REPO_ROOT / "benchmarks" / "phase3_promotion_gates.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved: {out_path} | live_promotion={payload['live_promotion']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
