"""
src/pipeline/nextgen_shadow_stage.py — Isolated Parallel SHADOW_ONLY Logger for Next-Gen Candidates.

Layer 10 (`pipeline`) module. Tracks two Exp 6-validated frozen `SHADOW_ONLY` portfolio profiles
strictly alongside (and physically isolated from) `novel_allocation_shadow.db`:
  1. `tri_50_15_35_ema05_shadow`: 50% Core DYNFIN_200 + 15% LF_TSMOM + 35% SAT_EMA05
  2. `bb_60_0_40_ema05_shadow`:   60% Core DYNFIN_200 +  0% LF_TSMOM + 40% SAT_EMA05

Guarantees:
  - Fails closed (`PermissionError`) for any mode outside `{'SHADOW_ONLY', 'DRY_RUN'}`.
  - Never imports live brokers, never touches `trade_logs.db` or `novel_allocation_shadow.db`.
  - Uses strictly causal T-1 helpers (`compute_tsmom_sleeve_weights`, `apply_causal_ema_smoothing`,
    `blend_rank_percentile_scores`, `compute_daily_drift_trim_orders`).
  - Honest ML staleness flag (`FRESH` vs `STALE_FALLBACK_REQUIRED`); never fabricates fresh ML scores.
  - Idempotent per `(book_id, as_of_date)` via `UNIQUE` constraint and `INSERT OR REPLACE`.
"""

from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

from src.risk.asset_location_tax_optimizer import (
    IRP_ANNUAL_CONTRIB_CAP_KRW,
    ISA_ANNUAL_CONTRIB_CAP_KRW,
    build_dual_account_location_plan,
)
from src.risk.barbell_drift_trim import (
    apply_causal_ema_smoothing,
    blend_rank_percentile_scores,
    compute_daily_drift_trim_orders,
)
from src.risk.carry_and_factor_sleeve import compute_causal_fx_hedge_budget
from src.risk.cost_aware_optimizer import apply_cost_aware_no_trade_zone, optimize_cost_aware_weights
from src.risk.tsmom_cta_sleeve import compute_tsmom_sleeve_weights

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent.parent

ALLOWED_SHADOW_MODES = frozenset({"SHADOW_ONLY", "DRY_RUN"})
DEFAULT_NEXTGEN_SHADOW_DB_PATH = ROOT / "data" / "shadow" / "nextgen_shadow.db"
DEFAULT_NEXTGEN_SNAPSHOT_PATH = ROOT / "benchmarks" / "nextgen_shadow_latest.json"
CACHE_30Y = ROOT / "data" / "cache" / "historical_30yr"
DEFAULT_DAILY_SCORES_PATH = ROOT / "data" / "shadow" / "nextgen_base20_scores.parquet"
DEFAULT_DAILY_ENGINE_SCORES_PATH = ROOT / "data" / "shadow" / "nextgen_engine_scores.parquet"
DEFAULT_INDICATOR_DB_PATH = ROOT / "market_indicators.db"
DEFAULT_OOS_CACHE_PATH = ROOT / "data" / "cache" / "nextgen_exp1_oos.parquet"
KRW_CD91_PATH = CACHE_30Y / "krw_cd91_fred.parquet"
MACRO_EXT_PATH = CACHE_30Y / "macro_extended_series.parquet"

TSMOM_PANEL_FILES = (
    "sp500_panel.parquet",
    "nasdaq_panel.parquet",
    "europe_stoxx_panel.parquet",
    "japan_tse_panel.parquet",
    "tlt_panel.parquet",
    "ief_panel.parquet",
    "tip_panel.parquet",
    "gold_panel.parquet",
    "silver_panel.parquet",
    "copper_panel.parquet",
    "commodity_dbc_panel.parquet",
    "dxy_usd_panel.parquet",
    "fx_eur_panel.parquet",
    "fx_jpy_panel.parquet",
)

# Frozen SHADOW_ONLY parameters grounded in Next-Gen Exp 1/4/6 (2026-12-28)
NEXTGEN_FROZEN_BOOKS: Tuple[Dict[str, Any], ...] = (
    {
        "book_id": "tri_50_15_35_ema05_shadow",
        "label": "TRI_50_15_35_EMA05 (Risk-Adjusted / MDD Control)",
        "w_core": 0.50,
        "w_lf_tsmom": 0.15,
        "w_sat": 0.35,
        "core_financing_hurdle_bps": 200.0,
        "tsmom_allow_short": False,
        "tsmom_target_vol": 0.12,
        "tsmom_max_gross": 1.80,
        "sat_ml_weight": 0.35,
        "sat_ema_alpha": 0.50,
        "sat_max_stock_weight": 0.10,
        "drift_trim_trigger_mult": 1.20,
        "drift_trim_target_mult": 1.00,
    },
    {
        "book_id": "bb_60_0_40_ema05_shadow",
        "label": "BB_60_0_40_EMA05 (Return-Focused)",
        "w_core": 0.60,
        "w_lf_tsmom": 0.00,
        "w_sat": 0.40,
        "core_financing_hurdle_bps": 200.0,
        "tsmom_allow_short": False,
        "tsmom_target_vol": 0.12,
        "tsmom_max_gross": 1.80,
        "sat_ml_weight": 0.35,
        "sat_ema_alpha": 0.50,
        "sat_max_stock_weight": 0.10,
        "drift_trim_trigger_mult": 1.20,
        "drift_trim_target_mult": 1.00,
        "ntz_hurdle_mult": 0.0,
        "ntz_min_abs_delta": 0.0,
        "ntz_round_trip_bps": 22.0,
        "enable_dynamic_fx_hedge_budget": False,
    },
    {
        "book_id": "bb_60_0_40_ema05_ntz_dynfx_shadow",
        "label": "BB_60_0_40_EMA05 + NTZ_H10_D01 + Dynamic FX Hedge (Cost/FX-Controlled)",
        "w_core": 0.60,
        "w_lf_tsmom": 0.00,
        "w_sat": 0.40,
        "core_financing_hurdle_bps": 200.0,
        "tsmom_allow_short": False,
        "tsmom_target_vol": 0.12,
        "tsmom_max_gross": 1.80,
        "sat_ml_weight": 0.35,
        "sat_ema_alpha": 0.50,
        "sat_max_stock_weight": 0.10,
        "drift_trim_trigger_mult": 1.20,
        "drift_trim_target_mult": 1.00,
        "ntz_hurdle_mult": 1.0,
        "ntz_min_abs_delta": 0.01,
        "ntz_round_trip_bps": 22.0,
        "enable_dynamic_fx_hedge_budget": True,
        "slsqp_tax22_enabled": False,
        "slsqp_tax_rate": 0.0,
        "slsqp_hard_cap": 0.10,
    },
    {
        "book_id": "tri_50_15_35_ema05_slsqp_tax22_shadow",
        "label": "TRI_50_15_35_EMA05 + SLSQP_TAX22_HARD10 (Low-Churn / After-Tax Candidate)",
        "w_core": 0.50,
        "w_lf_tsmom": 0.15,
        "w_sat": 0.35,
        "core_financing_hurdle_bps": 200.0,
        "tsmom_allow_short": False,
        "tsmom_target_vol": 0.12,
        "tsmom_max_gross": 1.80,
        "sat_ml_weight": 0.35,
        "sat_ema_alpha": 0.50,
        "sat_max_stock_weight": 0.10,
        "drift_trim_trigger_mult": 1.20,
        "drift_trim_target_mult": 1.00,
        "ntz_hurdle_mult": 0.0,
        "ntz_min_abs_delta": 0.0,
        "ntz_round_trip_bps": 22.0,
        "enable_dynamic_fx_hedge_budget": False,
        "slsqp_tax22_enabled": True,
        "slsqp_tax_rate": 0.22,
        "slsqp_hard_cap": 0.10,
        "core_slsqp_cost_scale": 0.0,
        "cd91_idle_cash_sweep_enabled": False,
        "asset_location_rule": "",
    },
    {
        "book_id": "tri_50_15_35_ema05_core_slsqp_tax22_shadow",
        "label": "TRI_50_15_35_EMA05 + Core SLSQP_1.0X + SAT SLSQP_TAX22_HARD10 + KRW_CD91 + F_LOC_SAT_FIRST_IRP7030",
        "w_core": 0.50,
        "w_lf_tsmom": 0.15,
        "w_sat": 0.35,
        "core_financing_hurdle_bps": 200.0,
        "tsmom_allow_short": False,
        "tsmom_target_vol": 0.12,
        "tsmom_max_gross": 1.80,
        "sat_ml_weight": 0.35,
        "sat_ema_alpha": 0.50,
        "sat_max_stock_weight": 0.10,
        "drift_trim_trigger_mult": 1.20,
        "drift_trim_target_mult": 1.00,
        "ntz_hurdle_mult": 0.0,
        "ntz_min_abs_delta": 0.0,
        "ntz_round_trip_bps": 22.0,
        "enable_dynamic_fx_hedge_budget": False,
        "slsqp_tax22_enabled": True,
        "slsqp_tax_rate": 0.22,
        "slsqp_hard_cap": 0.10,
        "core_slsqp_cost_scale": 1.0,
        "cd91_idle_cash_sweep_enabled": True,
        "asset_location_rule": "F_LOC_SAT_FIRST_IRP7030",
    },
)


def _init_nextgen_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS shadow_nextgen_runs (
            run_id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_id TEXT NOT NULL,
            mode TEXT NOT NULL,
            as_of_date TEXT NOT NULL,
            generated_at TEXT NOT NULL,
            w_core REAL NOT NULL,
            w_lf_tsmom REAL NOT NULL,
            w_sat REAL NOT NULL,
            core_financing_hurdle_bps REAL NOT NULL,
            krw_cd91_decimal REAL,
            krw_cd91_date_available TEXT,
            tsmom_asset_count INTEGER NOT NULL,
            tsmom_gross_weight REAL NOT NULL,
            ml_source_date TEXT,
            ml_staleness_days INTEGER,
            ml_status TEXT NOT NULL,
            sat_ema_count INTEGER NOT NULL,
            drift_trim_count INTEGER NOT NULL,
            drift_trim_orders_json TEXT NOT NULL,
            params_json TEXT NOT NULL,
            fx_hedge_ratio_target REAL,
            usd_exposure_frac_used REAL,
            ntz_enabled INTEGER NOT NULL DEFAULT 0,
            ntz_filtered_count INTEGER NOT NULL DEFAULT 0,
            slsqp_tax22_enabled INTEGER NOT NULL DEFAULT 0,
            slsqp_tax22_count INTEGER NOT NULL DEFAULT 0,
            slsqp_tax22_success INTEGER NOT NULL DEFAULT 0,
            core_slsqp_cost_scale REAL NOT NULL DEFAULT 0.0,
            cd91_idle_cash_sweep_enabled INTEGER NOT NULL DEFAULT 0,
            asset_location_rule TEXT,
            UNIQUE(book_id, as_of_date)
        )
        """
    )
    # Non-destructive schema migration for pre-existing shadow DBs
    existing_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info('shadow_nextgen_runs')").fetchall()}
    for col_name, col_ddl in (
        ("fx_hedge_ratio_target", "REAL"),
        ("usd_exposure_frac_used", "REAL"),
        ("ntz_enabled", "INTEGER NOT NULL DEFAULT 0"),
        ("ntz_filtered_count", "INTEGER NOT NULL DEFAULT 0"),
        ("slsqp_tax22_enabled", "INTEGER NOT NULL DEFAULT 0"),
        ("slsqp_tax22_count", "INTEGER NOT NULL DEFAULT 0"),
        ("slsqp_tax22_success", "INTEGER NOT NULL DEFAULT 0"),
        ("core_slsqp_cost_scale", "REAL NOT NULL DEFAULT 0.0"),
        ("cd91_idle_cash_sweep_enabled", "INTEGER NOT NULL DEFAULT 0"),
        ("asset_location_rule", "TEXT"),
    ):
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE shadow_nextgen_runs ADD COLUMN {col_name} {col_ddl}")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS shadow_nextgen_ema_state (
            book_id TEXT NOT NULL,
            as_of_date TEXT NOT NULL,
            symbol TEXT NOT NULL,
            ema_score REAL NOT NULL,
            PRIMARY KEY (book_id, as_of_date, symbol)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS shadow_nextgen_tsmom_weights (
            book_id TEXT NOT NULL,
            as_of_date TEXT NOT NULL,
            asset_key TEXT NOT NULL,
            target_weight REAL NOT NULL,
            PRIMARY KEY (book_id, as_of_date, asset_key)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS shadow_nextgen_blended_preview (
            book_id TEXT NOT NULL,
            as_of_date TEXT NOT NULL,
            symbol TEXT NOT NULL,
            blended_score REAL NOT NULL,
            PRIMARY KEY (book_id, as_of_date, symbol)
        )
        """
    )
    conn.commit()


def _load_causal_krw_cd91(as_of_ts: pd.Timestamp, path: Path = KRW_CD91_PATH) -> Tuple[Optional[float], Optional[str]]:
    """Return `(rate_decimal, date_available_str)` strictly with `date_available <= as_of_ts`."""
    if not path.exists():
        return None, None
    kdf = pd.read_parquet(path)
    if "date_available" not in kdf.columns or "krw_cd91" not in kdf.columns:
        return None, None
    kdf = kdf.copy()
    kdf["date_available"] = pd.to_datetime(kdf["date_available"])
    kdf["rate_dec"] = pd.to_numeric(kdf["krw_cd91"], errors="coerce") / 100.0  # FRED pct -> decimal
    elig = kdf[(kdf["date_available"] <= as_of_ts) & kdf["rate_dec"].notna()].sort_values("date_available")
    if elig.empty:
        return None, None
    last = elig.iloc[-1]
    rate = float(np.clip(float(last["rate_dec"]), 0.0, 0.30))
    return round(rate, 6), str(pd.Timestamp(last["date_available"]).date())


def _load_tsmom_close_panel(cache_dir: Path, end_ts: pd.Timestamp) -> pd.DataFrame:
    closes: Dict[str, pd.Series] = {}
    for fname in TSMOM_PANEL_FILES:
        p = cache_dir / fname
        if not p.exists():
            continue
        df = pd.read_parquet(p).sort_index()
        df.index = pd.to_datetime(df.index)
        df = df.loc[df.index <= end_ts]
        if "Close" not in df.columns:
            continue
        c = pd.to_numeric(df["Close"], errors="coerce")
        c = c.mask(c <= 0.0, np.nan).dropna()
        if len(c) >= 300:
            closes[fname.replace("_panel.parquet", "")] = c
    if not closes:
        return pd.DataFrame()
    return pd.DataFrame(closes).sort_index().ffill()


def _load_latest_ml_scores_from_cache(
    cache_path: Path,
    as_of_ts: pd.Timestamp,
    score_col: str = "z_base20",
) -> Tuple[Dict[str, float], Optional[str], Optional[int]]:
    if not cache_path.exists():
        return {}, None, None
    df = pd.read_parquet(cache_path)
    if df.empty or "date" not in df.columns or "symbol" not in df.columns or score_col not in df.columns:
        return {}, None, None
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    elig = df[df["date"] <= as_of_ts]
    if elig.empty:
        return {}, None, None
    last_dt = pd.Timestamp(elig["date"].max())
    sub = elig[elig["date"] == last_dt]
    out: Dict[str, float] = {}
    for sym, val in zip(sub["symbol"].astype(str), pd.to_numeric(sub[score_col], errors="coerce")):
        if pd.notna(val) and math.isfinite(float(val)):
            out[sym] = float(val)
    stale_days = int((as_of_ts - last_dt).days)
    return out, str(last_dt.date()), stale_days


def _load_causal_fx_hedge_target(
    as_of_ts: pd.Timestamp,
    *,
    macro_path: Path,
    krw_cd91_path: Path,
) -> Optional[float]:
    """Compute strictly T-1 causal USD/KRW dynamic hedge ratio target from cached macro + FRED CD91."""
    if not macro_path.exists() or not krw_cd91_path.exists():
        return None
    try:
        mac = pd.read_parquet(macro_path).sort_index()
        mac.index = pd.to_datetime(mac.index).normalize()
        mac = mac.loc[mac.index <= as_of_ts]
        if len(mac) < 260 or not {"usdkrw", "us3m", "vix"}.issubset(mac.columns):
            return None
        kdf = pd.read_parquet(krw_cd91_path)
        if "date_available" not in kdf.columns or "krw_cd91" not in kdf.columns:
            return None
        kdf = kdf.copy()
        kdf["date_available"] = pd.to_datetime(kdf["date_available"]).dt.normalize()
        k_ser = pd.to_numeric(
            kdf.sort_values("date_available").set_index("date_available")["krw_cd91"],
            errors="coerce",
        )
        k_al = k_ser.reindex(mac.index, method="ffill")
        h_ser = compute_causal_fx_hedge_budget(mac["usdkrw"], mac["us3m"], k_al, mac["vix"])
        val = float(h_ser.iloc[-1])
        return round(val, 6) if math.isfinite(val) else None
    except Exception as exc:
        logger.warning("[NEXTGEN SHADOW] Dynamic FX hedge budget computation failed: %s", exc)
        return None


def _load_latest_engine_scores(
    *,
    engine_scores_path: Optional[Path],
    indicator_db_path: Optional[Path],
    as_of_ts: pd.Timestamp,
) -> Tuple[Dict[str, float], Optional[str], Optional[int], str]:
    """Load strictly causal (`date <= as_of_ts`) live/cached engine base alpha scores.

    Tries `engine_scores_path` parquet first (`date, symbol, engine_score|score|ensemble_score`),
    then `indicator_db_path` SQLite table `ensemble_predictions`. Never fabricates neutral fills.
    """
    if engine_scores_path is not None and engine_scores_path.exists():
        try:
            df = pd.read_parquet(engine_scores_path)
            score_col = next(
                (c for c in ("engine_score", "ensemble_score", "score") if c in df.columns),
                None,
            )
            if not df.empty and "date" in df.columns and "symbol" in df.columns and score_col is not None:
                df = df.copy()
                df["date"] = pd.to_datetime(df["date"]).dt.normalize()
                elig = df[df["date"] <= as_of_ts]
                if not elig.empty:
                    last_dt = pd.Timestamp(elig["date"].max())
                    sub = elig[elig["date"] == last_dt]
                    out: Dict[str, float] = {}
                    for sym, val in zip(sub["symbol"].astype(str), pd.to_numeric(sub[score_col], errors="coerce")):
                        if pd.notna(val) and math.isfinite(float(val)):
                            out[sym] = float(val)
                    if out:
                        return out, str(last_dt.date()), int((as_of_ts - last_dt).days), engine_scores_path.name
        except Exception as exc:
            logger.warning("[NEXTGEN SHADOW] Failed reading engine_scores_path %s: %s", engine_scores_path, exc)

    if indicator_db_path is not None and indicator_db_path.exists():
        try:
            conn = sqlite3.connect(str(indicator_db_path))
            try:
                tbl = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='ensemble_predictions'"
                ).fetchone()
                if tbl is not None:
                    as_of_str = str(as_of_ts.date())
                    row = conn.execute(
                        "SELECT MAX(date) FROM ensemble_predictions WHERE substr(date, 1, 10) <= ? AND ensemble_score IS NOT NULL",
                        (as_of_str,),
                    ).fetchone()
                    if row and row[0]:
                        last_str = str(row[0])[:10]
                        rows = conn.execute(
                            "SELECT symbol, ensemble_score FROM ensemble_predictions "
                            "WHERE substr(date, 1, 10) = ? AND ensemble_score IS NOT NULL",
                            (last_str,),
                        ).fetchall()
                        out = {
                            str(sym): float(val)
                            for sym, val in rows
                            if val is not None and math.isfinite(float(val))
                        }
                        if out:
                            last_dt = pd.Timestamp(last_str).normalize()
                            return out, last_str, int((as_of_ts - last_dt).days), "market_indicators.db:ensemble_predictions"
            finally:
                conn.close()
        except Exception as exc:
            logger.warning("[NEXTGEN SHADOW] Failed reading ensemble_predictions from %s: %s", indicator_db_path, exc)

    return {}, None, None, "none"


def _load_prev_ema_state(conn: sqlite3.Connection, book_id: str, before_date: str) -> Dict[str, float]:
    row = conn.execute(
        "SELECT as_of_date FROM shadow_nextgen_ema_state WHERE book_id = ? AND as_of_date < ? "
        "ORDER BY as_of_date DESC LIMIT 1",
        (book_id, before_date),
    ).fetchone()
    if row is None:
        return {}
    prev_dt = str(row[0])
    rows = conn.execute(
        "SELECT symbol, ema_score FROM shadow_nextgen_ema_state WHERE book_id = ? AND as_of_date = ?",
        (book_id, prev_dt),
    ).fetchall()
    return {str(s): float(v) for s, v in rows}


def _count_distinct_shadow_days(conn: sqlite3.Connection, book_id: str) -> int:
    row = conn.execute(
        "SELECT COUNT(DISTINCT as_of_date) FROM shadow_nextgen_runs WHERE book_id = ? AND mode = 'SHADOW_ONLY'",
        (book_id,),
    ).fetchone()
    return int(row[0]) if row else 0


def run_nextgen_shadow_snapshot(
    *,
    mode: str = "SHADOW_ONLY",
    as_of_date: Optional[str] = None,
    db_path: Optional[Path] = None,
    snapshot_path: Optional[Path] = None,
    cache_30y_dir: Optional[Path] = None,
    oos_cache_path: Optional[Path] = None,
    krw_cd91_path: Optional[Path] = None,
    macro_path: Optional[Path] = None,
    usd_exposure_frac_override: Optional[float] = None,
    engine_scores_override: Optional[Mapping[str, float]] = None,
    engine_source_date_override: Optional[str] = None,
    engine_scores_path: Optional[Path] = None,
    indicator_db_path: Optional[Path] = None,
    ml_scores_override: Optional[Mapping[str, float]] = None,
    ml_source_date_override: Optional[str] = None,
    prev_sat_weights: Optional[Mapping[str, float]] = None,
    target_sat_weights: Optional[Mapping[str, float]] = None,
    prev_sat_unrealized_returns: Optional[Mapping[str, float]] = None,
    max_ml_age_days: int = 14,
    max_engine_age_days: int = 14,
) -> Dict[str, Any]:
    """Record an idempotent causal `SHADOW_ONLY` snapshot for all frozen Next-Gen candidate books."""
    eff_mode = str(mode or "").strip().upper()
    if eff_mode not in ALLOWED_SHADOW_MODES:
        raise PermissionError(
            f"Refusing non-shadow mode={eff_mode!r}; allowed={sorted(ALLOWED_SHADOW_MODES)}."
        )

    eff_db = Path(db_path or os.environ.get("NEXTGEN_SHADOW_DB_PATH", str(DEFAULT_NEXTGEN_SHADOW_DB_PATH)))
    eff_db.parent.mkdir(parents=True, exist_ok=True)
    eff_snap = Path(snapshot_path) if snapshot_path is not None else DEFAULT_NEXTGEN_SNAPSHOT_PATH
    eff_snap.parent.mkdir(parents=True, exist_ok=True)
    eff_cache_30y = Path(cache_30y_dir) if cache_30y_dir is not None else CACHE_30Y
    if oos_cache_path is not None:
        eff_oos = Path(oos_cache_path)
    elif DEFAULT_DAILY_SCORES_PATH.exists():
        eff_oos = DEFAULT_DAILY_SCORES_PATH
    else:
        eff_oos = DEFAULT_OOS_CACHE_PATH
    eff_cd91 = Path(krw_cd91_path) if krw_cd91_path is not None else KRW_CD91_PATH

    if as_of_date:
        end_ts = pd.Timestamp(as_of_date).normalize()
    else:
        sp_path = eff_cache_30y / "sp500_panel.parquet"
        if sp_path.exists():
            sp_df = pd.read_parquet(sp_path).sort_index()
            end_ts = pd.Timestamp(pd.to_datetime(sp_df.index).max()).normalize()
        else:
            end_ts = pd.Timestamp(datetime.now(KST).date())

    px_df = _load_tsmom_close_panel(eff_cache_30y, end_ts)
    if px_df.empty or px_df.shape[1] < 4:
        raise RuntimeError(
            f"Fail-closed: insufficient cached futures-proxy panels in {eff_cache_30y} (found {px_df.shape[1]})."
        )
    actual_as_of_ts = pd.Timestamp(px_df.index[-1]).normalize() if not as_of_date else end_ts
    actual_as_of_str = str(actual_as_of_ts.date())

    # Causal FRED KRW CD91 (percent -> decimal) and optional dynamic FX hedge budget target
    cd91_dec, cd91_dt_avail = _load_causal_krw_cd91(actual_as_of_ts, path=eff_cd91)
    eff_macro = Path(macro_path) if macro_path is not None else (eff_cache_30y / "macro_extended_series.parquet")
    dyn_fx_hedge_target = _load_causal_fx_hedge_target(
        actual_as_of_ts,
        macro_path=eff_macro,
        krw_cd91_path=eff_cd91,
    )
    eff_usd_exp_frac = (
        float(np.clip(usd_exposure_frac_override, 0.0, 1.0))
        if usd_exposure_frac_override is not None and math.isfinite(float(usd_exposure_frac_override))
        else None
    )

    # Causal LF_TSMOM target weights (strictly T-1 lagged)
    w_tsmom_df = compute_tsmom_sleeve_weights(
        px_df,
        allow_short=False,
        target_vol=0.12,
        max_gross_leverage=1.80,
    )
    last_w_row = w_tsmom_df.iloc[-1]
    lf_weights: Dict[str, float] = {
        str(k): round(float(v), 6) for k, v in last_w_row.items() if math.isfinite(float(v))
    }
    lf_gross = round(float(sum(abs(v) for v in lf_weights.values())), 6)
    lf_active_count = sum(1 for v in lf_weights.values() if v > 1e-6)

    # Load ML scores honestly (reject any future override > actual_as_of_ts)
    use_override = False
    if ml_scores_override is not None:
        cand_dt = pd.Timestamp(ml_source_date_override or actual_as_of_str).normalize()
        if cand_dt <= actual_as_of_ts:
            ml_scores = {str(k): float(v) for k, v in ml_scores_override.items() if v is not None and math.isfinite(float(v))}
            ml_src_dt = str(cand_dt.date())
            ml_stale_days = int((actual_as_of_ts - cand_dt).days)
            use_override = True
        else:
            logger.warning(
                "[NEXTGEN SHADOW] Ignoring future ML override (%s > as_of=%s); loading strictly <= as_of_date.",
                cand_dt.date(), actual_as_of_str,
            )
    if not use_override:
        ml_scores, ml_src_dt, ml_stale_days = _load_latest_ml_scores_from_cache(eff_oos, actual_as_of_ts)

    if not ml_scores:
        ml_status = "UNAVAILABLE"
    elif ml_stale_days is not None and ml_stale_days <= int(max_ml_age_days):
        ml_status = "FRESH"
    else:
        ml_status = "STALE_FALLBACK_REQUIRED"

    # Load base engine scores honestly (strictly <= actual_as_of_ts; never fabricate neutral fills)
    eff_eng_path = Path(engine_scores_path) if engine_scores_path is not None else DEFAULT_DAILY_ENGINE_SCORES_PATH
    eff_ind_db = Path(indicator_db_path) if indicator_db_path is not None else DEFAULT_INDICATOR_DB_PATH
    eng_scores: Dict[str, float] = {}
    eng_src_dt: Optional[str] = None
    eng_stale_days: Optional[int] = None
    eng_source = "none"
    if engine_scores_override is not None:
        cand_eng_dt = pd.Timestamp(engine_source_date_override or actual_as_of_str).normalize()
        if cand_eng_dt <= actual_as_of_ts:
            eng_scores = {
                str(k): float(v)
                for k, v in engine_scores_override.items()
                if v is not None and math.isfinite(float(v))
            }
            eng_src_dt = str(cand_eng_dt.date())
            eng_stale_days = int((actual_as_of_ts - cand_eng_dt).days)
            eng_source = "override"
        else:
            logger.warning(
                "[NEXTGEN SHADOW] Ignoring future engine override (%s > as_of=%s).",
                cand_eng_dt.date(), actual_as_of_str,
            )
    if not eng_scores:
        eng_scores, eng_src_dt, eng_stale_days, eng_source = _load_latest_engine_scores(
            engine_scores_path=eff_eng_path,
            indicator_db_path=eff_ind_db,
            as_of_ts=actual_as_of_ts,
        )

    if not eng_scores:
        eng_status = "UNAVAILABLE"
    elif eng_stale_days is not None and eng_stale_days <= int(max_engine_age_days):
        eng_status = "FRESH"
    else:
        eng_status = "STALE_FALLBACK_REQUIRED"

    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST")
    book_results: List[Dict[str, Any]] = []

    conn = sqlite3.connect(str(eff_db))
    try:
        _init_nextgen_db(conn)
        for cfg in NEXTGEN_FROZEN_BOOKS:
            bid = str(cfg["book_id"])
            prev_ema = _load_prev_ema_state(conn, bid, before_date=actual_as_of_str)
            cur_ema = (
                apply_causal_ema_smoothing(ml_scores, prev_ema, alpha=float(cfg["sat_ema_alpha"]))
                if ml_scores
                else {}
            )

            # Blended rank-pct preview when causal FRESH engine scores and ML EMA scores are both available
            blended_preview: Dict[str, float] = {}
            if eng_scores and eng_status == "FRESH" and cur_ema and ml_status == "FRESH":
                blended_preview = blend_rank_percentile_scores(
                    eng_scores,
                    cur_ema,
                    ml_weight=float(cfg["sat_ml_weight"]),
                )
            blended_preview_count = len(blended_preview)

            drift_trims: Dict[str, float] = {}
            if prev_sat_weights:
                drift_trims = {
                    k: round(v, 6)
                    for k, v in compute_daily_drift_trim_orders(
                        prev_sat_weights,
                        float(cfg["sat_max_stock_weight"]),
                        trigger_mult=float(cfg["drift_trim_trigger_mult"]),
                        target_mult=float(cfg["drift_trim_target_mult"]),
                    ).items()
                }

            eff_tsmom_w = lf_weights if float(cfg["w_lf_tsmom"]) > 0.0 else {}
            eff_tsmom_gross = lf_gross if eff_tsmom_w else 0.0
            eff_tsmom_cnt = lf_active_count if eff_tsmom_w else 0

            # Optional Cost-Aware No-Trade Zone preview (`NTZ_H10_D01`) when current & target sat weights are given
            ntz_enabled = bool(float(cfg.get("ntz_hurdle_mult", 0.0)) > 0.0 or float(cfg.get("ntz_min_abs_delta", 0.0)) > 0.0)
            ntz_filtered: Dict[str, float] = {}
            if ntz_enabled and prev_sat_weights is not None and target_sat_weights is not None:
                ntz_filtered = {
                    k: round(v, 6)
                    for k, v in apply_cost_aware_no_trade_zone(
                        prev_sat_weights,
                        target_sat_weights,
                        round_trip_cost_bps=float(cfg.get("ntz_round_trip_bps", 22.0)),
                        hurdle_mult=float(cfg.get("ntz_hurdle_mult", 1.0)),
                        min_abs_delta=float(cfg.get("ntz_min_abs_delta", 0.01)),
                        allow_full_exits=True,
                    ).items()
                }
            fx_h_tgt = dyn_fx_hedge_target if bool(cfg.get("enable_dynamic_fx_hedge_budget", False)) else None
            fx_usd_used = eff_usd_exp_frac if fx_h_tgt is not None else None

            # Optional SLSQP Cost+Tax (`HARD10`, tax_rate=0.22) preview when weights are supplied
            slsqp_enabled = bool(cfg.get("slsqp_tax22_enabled", False))
            slsqp_weights: Dict[str, float] = {}
            slsqp_ok = False
            if slsqp_enabled and prev_sat_weights is not None and target_sat_weights is not None:
                syms = sorted(
                    {str(k) for k, v in prev_sat_weights.items() if float(v) > 1e-6}
                    | {str(k) for k, v in target_sat_weights.items() if float(v) > 1e-6}
                )
                if len(syms) >= 2:
                    n = len(syms)
                    wp = np.array([float(prev_sat_weights.get(s, 0.0)) for s in syms], dtype=np.float64)
                    wt = np.array([float(target_sat_weights.get(s, 0.0)) for s in syms], dtype=np.float64)
                    gross_tgt = float(np.sum(wt))
                    if gross_tgt > 1e-6:
                        cov = np.diag(np.full(n, 0.28 * 0.28, dtype=np.float64))
                        lam = 4.0
                        alpha = lam * (cov @ wt)
                        buy_c = np.array([0.0012 if (s.isdigit() or s.endswith((".KS", ".KQ"))) else 0.0005 for s in syms], dtype=np.float64)
                        sell_c = np.array([0.0028 if (s.isdigit() or s.endswith((".KS", ".KQ"))) else 0.0006 for s in syms], dtype=np.float64)
                        unr_map = prev_sat_unrealized_returns or {}
                        g_pos = np.array([max(0.0, float(unr_map.get(s, 0.0))) for s in syms], dtype=np.float64)
                        hard_cap = float(cfg.get("slsqp_hard_cap", 0.10))
                        ub = np.full(n, hard_cap, dtype=np.float64)
                        max_sum = min(gross_tgt + 0.02, float(np.sum(ub)))
                        min_sum = max(0.0, min(gross_tgt - 0.02, max_sum))
                        sol = optimize_cost_aware_weights(
                            alpha, cov, wp, buy_c, sell_c,
                            risk_aversion=lam, cost_scale=1.0,
                            unrealized_gain_frac=g_pos, tax_rate=float(cfg.get("slsqp_tax_rate", 0.22)),
                            lower_bounds=np.zeros(n, dtype=np.float64), upper_bounds=ub,
                            target_sum_bounds=(min_sum, max_sum), cost_multiplier=1.0, max_iter=120,
                        )
                        slsqp_ok = bool(sol.get("success", False))
                        if slsqp_ok:
                            w_arr = sol["weights"]
                            slsqp_weights = {s: round(float(w_arr[i]), 6) for i, s in enumerate(syms) if float(w_arr[i]) > 1e-4}

            core_slsqp_scale = float(cfg.get("core_slsqp_cost_scale", 0.0))
            cd91_sweep_on = bool(cfg.get("cd91_idle_cash_sweep_enabled", False))
            loc_rule = str(cfg.get("asset_location_rule", "") or "")
            idle_cash_frac_est: Optional[float] = None
            idle_cash_cd91_ann_pct: Optional[float] = None
            if cd91_sweep_on:
                if prev_sat_weights is not None:
                    gross_sat = sum(max(0.0, float(v)) for v in prev_sat_weights.values())
                    idle_cash_frac_est = round(float(np.clip(1.0 - gross_sat, 0.0, 1.0)), 4)
                    if cd91_dec is not None:
                        idle_cash_cd91_ann_pct = round(idle_cash_frac_est * float(cd91_dec) * 100.0, 4)
                elif cd91_dec is not None:
                    # Honest default estimate from `next4` observed `HARD10` idle cash (`0.222`) flagged clearly
                    idle_cash_cd91_ann_pct = round(0.222 * float(cd91_dec) * 100.0, 4)

            conn.execute(
                """
                INSERT OR REPLACE INTO shadow_nextgen_runs (
                    book_id, mode, as_of_date, generated_at,
                    w_core, w_lf_tsmom, w_sat, core_financing_hurdle_bps,
                    krw_cd91_decimal, krw_cd91_date_available,
                    tsmom_asset_count, tsmom_gross_weight,
                    ml_source_date, ml_staleness_days, ml_status,
                    sat_ema_count, drift_trim_count, drift_trim_orders_json, params_json,
                    fx_hedge_ratio_target, usd_exposure_frac_used, ntz_enabled, ntz_filtered_count,
                    slsqp_tax22_enabled, slsqp_tax22_count, slsqp_tax22_success,
                    core_slsqp_cost_scale, cd91_idle_cash_sweep_enabled, asset_location_rule
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bid,
                    eff_mode,
                    actual_as_of_str,
                    now_kst,
                    float(cfg["w_core"]),
                    float(cfg["w_lf_tsmom"]),
                    float(cfg["w_sat"]),
                    float(cfg["core_financing_hurdle_bps"]),
                    cd91_dec,
                    cd91_dt_avail,
                    eff_tsmom_cnt,
                    eff_tsmom_gross,
                    ml_src_dt,
                    ml_stale_days,
                    ml_status,
                    len(cur_ema),
                    len(drift_trims),
                    json.dumps(drift_trims, ensure_ascii=False),
                    json.dumps(cfg, ensure_ascii=False),
                    fx_h_tgt,
                    fx_usd_used,
                    1 if ntz_enabled else 0,
                    len(ntz_filtered),
                    1 if slsqp_enabled else 0,
                    len(slsqp_weights),
                    1 if slsqp_ok else 0,
                    core_slsqp_scale,
                    1 if cd91_sweep_on else 0,
                    loc_rule,
                ),
            )
            conn.execute(
                "DELETE FROM shadow_nextgen_ema_state WHERE book_id = ? AND as_of_date = ?",
                (bid, actual_as_of_str),
            )
            if cur_ema:
                conn.executemany(
                    "INSERT INTO shadow_nextgen_ema_state (book_id, as_of_date, symbol, ema_score) VALUES (?, ?, ?, ?)",
                    [(bid, actual_as_of_str, sym, float(val)) for sym, val in cur_ema.items()],
                )
            conn.execute(
                "DELETE FROM shadow_nextgen_tsmom_weights WHERE book_id = ? AND as_of_date = ?",
                (bid, actual_as_of_str),
            )
            if eff_tsmom_w:
                conn.executemany(
                    "INSERT INTO shadow_nextgen_tsmom_weights (book_id, as_of_date, asset_key, target_weight) VALUES (?, ?, ?, ?)",
                    [(bid, actual_as_of_str, ak, float(wv)) for ak, wv in eff_tsmom_w.items()],
                )
            conn.execute(
                "DELETE FROM shadow_nextgen_blended_preview WHERE book_id = ? AND as_of_date = ?",
                (bid, actual_as_of_str),
            )
            if blended_preview:
                conn.executemany(
                    "INSERT INTO shadow_nextgen_blended_preview (book_id, as_of_date, symbol, blended_score) VALUES (?, ?, ?, ?)",
                    [(bid, actual_as_of_str, sym, float(val)) for sym, val in blended_preview.items()],
                )
            conn.commit()
            obs_days = _count_distinct_shadow_days(conn, bid)

            book_results.append({
                "book_id": bid,
                "label": cfg["label"],
                "weights": {"core": cfg["w_core"], "lf_tsmom": cfg["w_lf_tsmom"], "sat": cfg["w_sat"]},
                "observed_shadow_days": obs_days,
                "required_shadow_days": 60,
                "tsmom_active_assets": eff_tsmom_cnt,
                "tsmom_gross_weight": eff_tsmom_gross,
                "tsmom_weights": {k: v for k, v in eff_tsmom_w.items() if v > 1e-6},
                "ml_source_date": ml_src_dt,
                "ml_staleness_days": ml_stale_days,
                "ml_status": ml_status,
                "engine_score_source": eng_source,
                "engine_score_date": eng_src_dt,
                "engine_staleness_days": eng_stale_days,
                "engine_status": eng_status,
                "sat_ema_count": len(cur_ema),
                "blended_preview_count": blended_preview_count,
                "top_blended_symbols": [
                    {"symbol": k, "blended_score": round(v, 4)}
                    for k, v in sorted(blended_preview.items(), key=lambda kv: -kv[1])[:10]
                ],
                "drift_trim_count": len(drift_trims),
                "drift_trim_orders": drift_trims,
                "ntz_enabled": ntz_enabled,
                "ntz_filtered_count": len(ntz_filtered),
                "slsqp_tax22_enabled": slsqp_enabled,
                "slsqp_tax22_count": len(slsqp_weights),
                "slsqp_tax22_success": slsqp_ok,
                "core_slsqp_cost_scale": core_slsqp_scale,
                "cd91_idle_cash_sweep_enabled": cd91_sweep_on,
                "idle_cash_frac_est": idle_cash_frac_est,
                "idle_cash_cd91_est_ann_pct": idle_cash_cd91_ann_pct,
                "asset_location_rule": loc_rule or None,
                "fx_hedge_ratio_target": fx_h_tgt,
                "usd_exposure_frac_used": fx_usd_used,
                "top_ema_symbols": [
                    {"symbol": k, "ema_score": round(v, 4)}
                    for k, v in sorted(cur_ema.items(), key=lambda kv: -kv[1])[:10]
                ],
            })
    finally:
        conn.close()

    dual_account_plans = {
        f"steady_{lbl}": build_dual_account_location_plan(cap_v)
        for lbl, cap_v in (("100m", 100_000_000.0), ("300m", 300_000_000.0), ("1b", 1_000_000_000.0))
    }
    dual_account_plans["year1_100m"] = build_dual_account_location_plan(
        100_000_000.0,
        isa_balance_krw=ISA_ANNUAL_CONTRIB_CAP_KRW,
        irp_balance_krw=IRP_ANNUAL_CONTRIB_CAP_KRW,
    )

    snapshot = {
        "mode": eff_mode,
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "live_orders_submitted": 0,
        "as_of_date": actual_as_of_str,
        "generated_at": now_kst,
        "krw_cd91_decimal": cd91_dec,
        "krw_cd91_date_available": cd91_dt_avail,
        "shadow_db_path": str(eff_db),
        "dual_account_location_plans": dual_account_plans,
        "books": book_results,
    }
    eff_snap.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info(
        "[NEXTGEN SHADOW] mode=%s as_of=%s books=%d tsmom_active=%d ml_status=%s cd91=%s",
        eff_mode, actual_as_of_str, len(book_results), lf_active_count, ml_status, cd91_dec,
    )
    return snapshot
