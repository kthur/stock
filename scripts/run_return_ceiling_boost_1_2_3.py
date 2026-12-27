#!/usr/bin/env python3
"""
scripts/run_return_ceiling_boost_1_2_3.py — Sequential /boost Experiments 1, 2, 3A, 3B.

Tests the 3 remediation options proposed in return_ceiling_diagnosis_and_remediation_report.md
WITHOUT mutating any production src/ defaults or overwriting verified production benchmarks.

  --exp 1  : Fixed +14%/+15% full take-profit vs partial-exit + ATR Chandelier trailing stop A/B
             on the real strict_pit cached stock universe (89 US+KR stocks, 2000-03-01 ~ 2026-08-31,
             synthetic_rows=0, FX conversion, KRX STT, US fees, Gatheral 3/2 impact, T+1 close execution).
             Asserts exact bit-parity (max |diff| < 1e-12) between baseline runner and engine run_backtest().
  --exp 2  : Core (75%, LEGACY46 KRW_TR_DYNLEV / USD_1X / USD_1_25X_TR) + Concentrated Satellite
             (25%, max_stock_weight=10~12%, sector=35~40%, true top_k=10~12 bypassing hardcoded eff_k=26
             floor) barbell portfolio experiment with explicit rebalance friction, crisis correlations,
             1.5x cost stress, survivorship-bias haircut sensitivity, and bootstrap Sharpe diff CI.
  --exp 3a : ML use_ranking_objective=True A/B experiment on strict chronological expanding-window
             walk-forward (embargo = h = 20d, train-only StandardScaler):
             REG_DEFAULT vs RANK_CURRENT_SRC_BUGGY (reproduces LGBMRanker float-label crash/fallback
             & scale mismatch) vs RANK_FIXED_GRADED (per-date integer quantile grades + CatBoostRanker
             + cross-sectional z-score alignment) vs HYBRID_50_50. Reports IC, ICIR, NDCG@10,
             Precision@10, Top-Decile/Spread, +15% surge hit rate, and net long-only Top-K backtest.
  --exp 3b : MultiAssetPortfolioEngine rolling_drawdown >= 0.08 hard gate vs continuous damping
             (0.06->0.16, 0.04->0.16, 0.06->0.20, 0.08->0.20, and NO_GATE control) across
             KRW_TR_DYNLEV, LEGACY46_KRW_1_45X, USD_1_25X_TR, and USD_1X, with V-shape rebound
             episodes (2009, 2020, 2023), crisis periods (2008, 2022), frequency robustness
             (18/21/24/27/30/36d), G2 1.5x cost stress vs AA_STATIC, and lookahead checks.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Preload torch before numpy/pandas/lightgbm on Windows to prevent OpenMP DLL conflict.
try:
    import torch  # noqa: F401
except Exception:
    pass

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.evaluate_phase3_promotion_gates import (
    _apply_extra_cost_stress,
    _block_bootstrap_sharpe_diff_ci,
    _build_aa_static_returns,
)
from scripts.run_boost_experiments_1_2_3 import _subperiod_stats
from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.historical_stock_universe_backtester import (
    HistoricalStockUniverseBacktester,
    _resolve_causal_adv,
    _resolve_causal_fx_rate,
    apply_gatheral_impact_and_adv_cap,
)
from src.backtest.historical_stock_universe_pipeline import (
    HistoricalStockUniversePipeline,
    MultiStockPanel,
    normalize_market,
)
from src.backtest.multi_asset_engine import MultiAssetPortfolioEngine

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("HistoricalStockUniversePipeline").setLevel(logging.ERROR)
logging.getLogger("HistoricalStockUniverseBacktester").setLevel(logging.ERROR)
logging.getLogger("MultiAssetEngine").setLevel(logging.ERROR)
logging.getLogger("Historical30YrBacktester").setLevel(logging.ERROR)

BENCH_DIR = REPO_ROOT / "benchmarks"
MARKETS_5 = ["SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ"]
SAT_START_FULL = "2000-03-01"
SAT_END = "2026-08-31"

MISSING_US_DELISTED_PARQUETS = [
    "BBI", "BSC", "CC", "CMRC", "ENE", "ETYS", "GTAT", "IPET",
    "LEH", "NEW", "TMA", "WB", "WBVN", "WCOM", "WM",
]

# Load exact configs from lookahead_perturbation_report.json when available
def _load_verified_core_configs() -> Dict[str, Dict[str, Any]]:
    la_path = BENCH_DIR / "lookahead_perturbation_report.json"
    if la_path.exists():
        data = json.loads(la_path.read_text(encoding="utf-8"))
        modes = data.get("modes", {})
        out: Dict[str, Dict[str, Any]] = {}
        for k in ("KRW_TR_DYNLEV", "USD_DEDUP_NOFX_TR_125X", "USD_1X", "KRW_1_45X"):
            if k in modes and "config" in modes[k]:
                out[k] = dict(modes[k]["config"])
        if out:
            return out
    raise FileNotFoundError(f"Verified core configs not found in {la_path}")


# ---------------------------------------------------------------------------
# Shared Helpers
# ---------------------------------------------------------------------------

def _sanitize_nonpositive_closes(panel: MultiStockPanel) -> Dict[str, Any]:
    """
    In-memory read-only-on-disk sanitization: masks any non-positive OHLC rows
    (e.g. KOSPI_000660 inverted yfinance adjusted closes in 2000-2002) to NaN so
    pct_change() cannot emit bogus negative-to-positive jumps like -190.5%.
    """
    report: Dict[str, Any] = {"sanitized_symbols": {}}
    for sym, df in list(panel.price_tensor.items()):
        if df is None or df.empty or "close" not in df.columns:
            continue
        c = pd.to_numeric(df["close"], errors="coerce")
        bad = c <= 0.0
        n_bad = int(bad.sum())
        if n_bad > 0:
            df_clean = df.copy()
            for col in ("open", "high", "low", "close"):
                if col in df_clean.columns:
                    df_clean.loc[bad, col] = np.nan
            if "volume" in df_clean.columns:
                df_clean.loc[bad, "volume"] = np.nan
            panel.price_tensor[sym] = df_clean
            bad_idx = df.index[bad]
            report["sanitized_symbols"][sym] = {
                "n_rows_masked": n_bad,
                "first_date": str(bad_idx[0].date()),
                "last_date": str(bad_idx[-1].date()),
                "min_raw_close": round(float(c[bad].min()), 4),
            }
    return report


def _load_shared_stock_panel(start_date: str = SAT_START_FULL, end_date: str = SAT_END) -> Tuple[HistoricalStockUniversePipeline, MultiStockPanel]:
    pipe = HistoricalStockUniversePipeline(strict_pit=True)
    panel = pipe.load_30year_stock_universe_panel(
        start_date=start_date,
        end_date=end_date,
        markets=MARKETS_5,
    )
    san_rep = _sanitize_nonpositive_closes(panel)
    setattr(panel, "_sanitization_report", san_rep)
    if san_rep["sanitized_symbols"]:
        print(f"In-memory sanitized non-positive OHLC rows (parquet untouched): {san_rep['sanitized_symbols']}", flush=True)
    return pipe, panel


def _compute_atr14_cache(panel: MultiStockPanel) -> Dict[str, pd.Series]:
    """Causal trailing 14-day Wilder/SMA True Range (local currency) indexed by date."""
    out: Dict[str, pd.Series] = {}
    for sym, df in panel.price_tensor.items():
        if df is None or df.empty or "close" not in df.columns:
            continue
        c = pd.to_numeric(df["close"], errors="coerce")
        h = pd.to_numeric(df["high"], errors="coerce") if "high" in df.columns else c
        low = pd.to_numeric(df["low"], errors="coerce") if "low" in df.columns else c
        prev_c = c.shift(1)
        tr = pd.concat([(h - low).abs(), (h - prev_c).abs(), (low - prev_c).abs()], axis=1).max(axis=1)
        out[sym] = tr.rolling(14, min_periods=1).mean().ffill().fillna(0.0)
    return out


def _period_return_pct(ret_s: pd.Series, start_dt: str, end_dt: str) -> Optional[float]:
    s = ret_s.loc[(ret_s.index >= pd.Timestamp(start_dt)) & (ret_s.index <= pd.Timestamp(end_dt))].dropna()
    if len(s) < 10:
        return None
    return round(float(((1.0 + s).prod() - 1.0) * 100.0), 2)


def _series_metrics(ret_s: pd.Series, rf_annual: float = 0.02) -> Dict[str, Any]:
    s = ret_s.dropna().sort_index()
    n = len(s)
    if n < 20:
        return {}
    n_y = n / 252.0
    eq = (1.0 + s).cumprod()
    cagr = (float(eq.iloc[-1]) ** (1.0 / n_y) - 1.0) * 100.0
    vol = float(s.std(ddof=1) * math.sqrt(252.0) * 100.0)
    ex = s - rf_annual / 252.0
    sh = (float(ex.mean()) / (float(s.std(ddof=1)) + 1e-12)) * math.sqrt(252.0)
    down = np.minimum(ex.to_numpy(dtype=np.float64), 0.0)
    dd_std = float(np.sqrt(np.mean(down * down)) * math.sqrt(252.0))
    sortino = (float(ex.mean() * 252.0) / (dd_std + 1e-12)) if dd_std > 1e-12 else 0.0
    dd = (eq - eq.cummax()) / eq.cummax()
    mdd = float(dd.min() * 100.0)
    calmar = (cagr / abs(mdd)) if abs(mdd) > 1e-6 else 0.0
    # Annual return distribution
    yr_rets = (1.0 + s).groupby(s.index.year).prod() - 1.0
    n_yrs_ge15 = int((yr_rets >= 0.15).sum())
    return {
        "n_bars": int(n),
        "years": round(n_y, 2),
        "cagr_pct": round(cagr, 2),
        "ann_vol_pct": round(vol, 2),
        "sharpe": round(sh, 2),
        "sortino": round(sortino, 2),
        "mdd_pct": round(mdd, 2),
        "calmar": round(calmar, 2),
        "win_day_pct": round(float((s > 0).mean() * 100.0), 2),
        "years_ge_15pct": f"{n_yrs_ge15}/{len(yr_rets)}",
        "best_year": f"{int(yr_rets.idxmax())}: {yr_rets.max()*100:.2f}%",
        "worst_year": f"{int(yr_rets.idxmin())}: {yr_rets.min()*100:.2f}%",
        "since_2007": _subperiod_stats(s, "2007-01-01", rf_annual),
        "since_2015": _subperiod_stats(s, "2015-01-01", rf_annual),
        "gfc_2008": _period_return_pct(s, "2008-01-01", "2008-12-31"),
        "rebound_2009": _period_return_pct(s, "2009-01-01", "2009-12-31"),
        "covid_2020_q1": _period_return_pct(s, "2020-01-01", "2020-03-31"),
        "covid_2020_full": _period_return_pct(s, "2020-01-01", "2020-12-31"),
        "hike_2022": _period_return_pct(s, "2022-01-01", "2022-12-31"),
        "rebound_2023": _period_return_pct(s, "2023-01-01", "2023-12-31"),
    }


def _apply_stock_cost_stress(net_ret: pd.Series, friction_bps_s: pd.Series, extra_mult: float = 0.5) -> pd.Series:
    """Apply extra cost stress (extra_mult=0.5 => 1.5x total transaction friction)."""
    r = net_ret.copy()
    fb = friction_bps_s.reindex(r.index).fillna(0.0) / 10_000.0
    return (r - extra_mult * fb).clip(lower=-0.95)


# ---------------------------------------------------------------------------
# Subclass enabling optional concentrated top_k (bypassing hardcoded eff_k=26)
# ---------------------------------------------------------------------------

def _build_concentrated_allocate_portfolio():
    """
    Dynamically compiles an exact copy of HistoricalStockUniverseBacktester.allocate_portfolio()
    with ONLY the hardcoded `eff_k = max(int(self.top_k), 26)` floor replaced by
    `eff_k = max(int(self.top_k), int(math.ceil(1.0 / max(self.max_stock_weight, 0.01))))`.
    This preserves 100% of production logic: HRP + Ledoit-Wolf shrinkage, FX-adjusted covariance,
    vol_20d_p, TurnoverOptimizer Leland bands, deep_bear_cash, soft regime_probs blending,
    CrisisDetector, fx_damp_map, cooldown redistribution, and continuous breadth ramps.
    """
    import inspect
    import textwrap

    src = textwrap.dedent(inspect.getsource(HistoricalStockUniverseBacktester.allocate_portfolio))
    old_block = (
        "    eff_k = max(int(self.top_k), 26)\n"
        "    if eff_k * self.max_stock_weight <= 1.0 + 1e-6:\n"
        "        eff_k = max(eff_k, int(math.ceil(1.20 / max(self.max_stock_weight, 0.01))))"
    )
    new_block = (
        "    eff_k = max(int(self.top_k), int(math.ceil(1.0 / max(self.max_stock_weight, 0.01))))"
    )
    count = src.count(old_block)
    if count != 1:
        raise AssertionError(f"Expected exactly 1 eff_k floor block in allocate_portfolio(), found {count}")
    patched_src = src.replace(old_block, new_block, 1)
    ns = dict(HistoricalStockUniverseBacktester.allocate_portfolio.__globals__)
    exec(compile(patched_src, "<patched_allocate_portfolio>", "exec"), ns)
    return ns["allocate_portfolio"]


_CONCENTRATED_ALLOCATE_PORTFOLIO = _build_concentrated_allocate_portfolio()


class ResearchStockBacktester(HistoricalStockUniverseBacktester):
    """
    Opt-in subclass that:
      1) Truly bypasses the hardcoded `eff_k = max(top_k, 26)` floor in `allocate_portfolio()`
         (note: previous attempt overrode non-existent `select_portfolio()` — fixed here!).
         When `allow_concentrated_k=True`, executes the exact compiled production
         `allocate_portfolio()` body with only the 3-line `eff_k` floor changed.
      2) Optionally attaches a pure-function memoization cache (`shared_cache`) for
         `classify_2d_regime`, `compute_sma_200_trend`, and `compute_alpha_scores` —
         all strictly deterministic functions of (date, panel), giving massive speedup
         with ZERO mathematical difference.
    """

    def __init__(self, *args, allow_concentrated_k: bool = False, shared_cache: Optional[Dict[str, Any]] = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.allow_concentrated_k = bool(allow_concentrated_k)
        self._shared_cache = shared_cache

    def classify_2d_regime(self, date, panel=None):
        if self._shared_cache is None:
            return super().classify_2d_regime(date, panel=panel)
        c = self._shared_cache.setdefault("regime", {})
        key = pd.Timestamp(date)
        if key not in c:
            c[key] = super().classify_2d_regime(date, panel=panel)
        return c[key]

    def compute_sma_200_trend(self, date, panel=None):
        if self._shared_cache is None:
            return super().compute_sma_200_trend(date, panel=panel)
        c = self._shared_cache.setdefault("sma200", {})
        key = pd.Timestamp(date)
        if key not in c:
            c[key] = super().compute_sma_200_trend(date, panel=panel)
        return c[key]

    def compute_alpha_scores(self, date, regime, panel=None, target_horizon=None, horizon_weights=None, regime_probs=None, **kwargs):
        if self._shared_cache is None:
            return super().compute_alpha_scores(
                date, regime, panel=panel, target_horizon=target_horizon,
                horizon_weights=horizon_weights, regime_probs=regime_probs, **kwargs
            )
        c = self._shared_cache.setdefault("scores", {})
        rp_key = tuple(sorted((k, round(float(v), 6)) for k, v in regime_probs.items())) if isinstance(regime_probs, dict) else None
        hw_key = tuple(sorted((k, round(float(v), 6)) for k, v in horizon_weights.items())) if isinstance(horizon_weights, dict) else None
        key = (pd.Timestamp(date), str(regime), target_horizon, hw_key, rp_key)
        if key not in c:
            c[key] = super().compute_alpha_scores(
                date, regime, panel=panel, target_horizon=target_horizon,
                horizon_weights=horizon_weights, regime_probs=regime_probs, **kwargs
            )
        return c[key]

    def allocate_portfolio(self, *args, **kwargs):
        if not self.allow_concentrated_k:
            return super().allocate_portfolio(*args, **kwargs)
        return _CONCENTRATED_ALLOCATE_PORTFOLIO(self, *args, **kwargs)


# ---------------------------------------------------------------------------
# Experiment 1 Runner: Exact Engine Loop with Pluggable Exit Policy
# ---------------------------------------------------------------------------

def _run_stock_backtest_with_exit_policy(
    bt: ResearchStockBacktester,
    atr14_cache: Dict[str, pd.Series],
    exit_policy: Dict[str, Any],
    start_date: str = SAT_START_FULL,
    end_date: str = SAT_END,
) -> Dict[str, Any]:
    """
    Mirrors HistoricalStockUniverseBacktester.run_backtest() faithfully (T+1 close stop/TP execution,
    exact Gatheral 3/2 impact, KRX STT, US fees, FX conversion, cooldown, cash yield) with a
    pluggable exit_policy:
      - mode="baseline"       : exact engine stop_loss_pct / trailing_stop_pct (no fixed TP)
      - fixed_tp_pct          : if set (e.g. 0.14 or 0.15), full exit when p_cur >= entry*(1+tp)
      - partial_tp_pct        : if set (e.g. 0.14), sell partial_tp_frac ONCE per entry
      - partial_tp_frac       : e.g. 0.25 (leaves 75% to ride ATR trailing stop)
      - atr_mult              : if set (e.g. 2.5, 3.0, 3.5, 4.0), Chandelier peak - atr_mult * ATR14
      - breakeven_arm_pct     : if set (e.g. 0.08), ratchet stop >= entry * (1 + breakeven_lock_pct)
      - breakeven_lock_pct    : default 0.005 (mirrors intraday_stop_loss.py:295)
      - stop_loss_pct         : overrides bt.stop_loss_pct for exit monitoring if provided
      - trailing_stop_pct     : overrides bt.trailing_stop_pct for exit monitoring if provided
      - allow_redeploy_on_tp  : whether TP proceeds join pending_redeploy_w (default True)
    """
    mode = exit_policy.get("mode", "custom")
    eff_sl = float(exit_policy.get("stop_loss_pct", bt.stop_loss_pct))
    eff_trail = float(exit_policy.get("trailing_stop_pct", bt.trailing_stop_pct))
    fixed_tp = exit_policy.get("fixed_tp_pct")
    partial_tp = exit_policy.get("partial_tp_pct")
    partial_frac = float(exit_policy.get("partial_tp_frac", 0.25))
    atr_mult = exit_policy.get("atr_mult")
    be_arm = exit_policy.get("breakeven_arm_pct")
    be_lock = float(exit_policy.get("breakeven_lock_pct", 0.005))
    allow_redeploy_on_tp = bool(exit_policy.get("allow_redeploy_on_tp", True))

    p = bt.load_panel()
    date_mask = (p.dates >= pd.to_datetime(start_date)) & (p.dates <= pd.to_datetime(end_date))
    sim_dates = p.dates[date_mask]
    has_fx_matrix = bool(
        bt.use_fx_conversion and p.fx_matrix is not None and not p.fx_matrix.empty and hasattr(p, "get_fx_returns_matrix")
    )
    local_returns_df = p.get_returns_matrix(horizon=1)
    if has_fx_matrix:
        fx_returns_df = p.get_fx_returns_matrix(horizon=1, base_currency=bt.base_currency)
        returns_df = ((1.0 + local_returns_df) * (1.0 + fx_returns_df) - 1.0).replace([np.inf, -np.inf], 0.0).fillna(0.0)
    else:
        fx_returns_df = pd.DataFrame(0.0, index=local_returns_df.index, columns=local_returns_df.columns)
        returns_df = local_returns_df

    trading_dates = pd.DatetimeIndex(sorted({d for frame in p.price_tensor.values() for d in frame.index}))
    sim_dates = sim_dates[:1].union(sim_dates[1:].intersection(trading_dates))
    n_bars = len(sim_dates)

    current_equity = bt.initial_capital
    gross_equity = bt.initial_capital
    current_holdings: Dict[str, float] = {}
    previous_pre_fee_equity = bt.initial_capital

    daily_net_equities = [bt.initial_capital]
    daily_net_returns: List[float] = []
    daily_gross_returns: List[float] = []
    turnover_records: List[float] = []
    friction_bps_records: List[float] = []
    rebalance_log: List[Dict[str, Any]] = []

    last_rebal_idx = -999
    entry_prices: Dict[str, float] = {}
    entry_local_prices: Dict[str, float] = {}
    peak_prices: Dict[str, float] = {}
    peak_local_prices: Dict[str, float] = {}
    last_prices: Dict[str, float] = {}
    atr_stops_local: Dict[str, float] = {}
    partial_done: set = set()
    partial_realized: Dict[str, Tuple[float, float]] = {}  # sym -> (weighted_ret_sum, exited_frac_sum)
    stop_cooldown: Dict[str, int] = {}
    pending_stops: set = set()
    pending_partials: set = set()
    pending_stop_reasons: Dict[str, str] = {}
    pending_redeploy_w: float = 0.0

    # Pre-index close/atr dicts & sanitize KOSPI_000660 negative-adjusted-close check log (read-only)
    close_dicts: Dict[str, Dict[pd.Timestamp, float]] = {}
    for sym_k, df_k in p.price_tensor.items():
        if df_k is not None and not df_k.empty and "close" in df_k.columns:
            close_dicts[sym_k] = dict(zip(df_k.index, df_k["close"].to_numpy(dtype=np.float64)))
    atr_dicts: Dict[str, Dict[pd.Timestamp, float]] = {
        sym_k: dict(zip(s_k.index, s_k.to_numpy(dtype=np.float64)))
        for sym_k, s_k in atr14_cache.items()
    }
    fx_cache_memo: Dict[Tuple[str, pd.Timestamp, bool], float] = {}
    def _fx_fast(sym_k: str, dt_k: pd.Timestamp, allow_same: bool = True) -> float:
        k = (sym_k, dt_k, allow_same)
        v = fx_cache_memo.get(k)
        if v is None:
            v = _resolve_causal_fx_rate(p, sym_k, dt_k, base_currency=bt.base_currency, allow_same_day=allow_same)
            fx_cache_memo[k] = v
        return v

    # Trade-episode PnL tracking (entry -> full exit / rebalance exit, incl. partial TP leg)
    closed_trade_rets: List[float] = []
    closed_trade_details: List[Dict[str, Any]] = []
    max_win_detail: Dict[str, Any] = {"sym": None, "ret_pct": -1e9, "exit_date": None, "reason": None}
    exit_reason_counts: Dict[str, int] = {}
    max_obs_stock_w = 0.0
    max_obs_sec_w = 0.0
    gross_exposures: List[float] = []

    def _record_closed_trade(sym: str, final_ret: float, cur_date: pd.Timestamp, rsn: str) -> None:
        nonlocal max_win_detail
        p_sum, p_frac = partial_realized.pop(sym, (0.0, 0.0))
        tr_val = p_sum + max(0.0, 1.0 - p_frac) * final_ret
        closed_trade_rets.append(tr_val)
        detail = {"sym": sym, "ret_pct": round(tr_val * 100.0, 2), "exit_date": str(cur_date.date()), "reason": rsn}
        closed_trade_details.append(detail)
        if tr_val * 100.0 > max_win_detail["ret_pct"]:
            max_win_detail = detail

    def _sell_fraction(sym: str, frac: float, cur_date: pd.Timestamp, pre_fee_eq: float, cur_eq: float) -> Tuple[float, float, float]:
        curr_w = float(current_holdings.get(sym, 0.0))
        if curr_w <= 1e-6:
            return 0.0, 0.0, 0.0
        target_sell_w = curr_w * min(1.0, max(0.0, frac))
        mkt_s = normalize_market(p.market_map.get(sym, "SP500"))
        fric_cfg = bt.MARKET_FRICTIONS.get(mkt_s, bt.MARKET_FRICTIONS["SP500"])
        adv_20d = _resolve_causal_adv(p, sym, cur_date, default=1e7)
        if not math.isfinite(adv_20d) or adv_20d <= 0.0:
            adv_20d = 1e7
        fx_to_base = _resolve_causal_fx_rate(p, sym, cur_date, base_currency=bt.base_currency, fric_cfg=fric_cfg) if bt.use_fx_conversion else float(fric_cfg.get("fx_to_krw", 1200.0))
        adv_base = max(100.0, adv_20d * fx_to_base)
        exec_delta_base, _, impact_cost = apply_gatheral_impact_and_adv_cap(
            target_delta_krw=target_sell_w * pre_fee_eq,
            adv_20d_krw=adv_base,
            annual_vol=fric_cfg.get("base_volatility", 0.25),
            max_adv_participation=bt.max_adv_participation,
            kappa=bt.gatheral_kappa,
        )
        actual_dw = exec_delta_base / pre_fee_eq
        sell_fric = (
            exec_delta_base * fric_cfg["sell_stt_rate"]
            + exec_delta_base * fric_cfg["brokerage_fee_rate"]
            + exec_delta_base * fric_cfg["base_half_spread"]
            + impact_cost
        )
        fbps = (sell_fric / max(1.0, cur_eq)) * 10_000.0
        return actual_dw, sell_fric, fbps

    try:
        setattr(p, "_immutable_sim_cache", True)
    except Exception:
        pass
    bt._sim_regime_cache = {}
    target_horizon = None
    horizon_weights = None

    ret_idx_map = {dt: pos for pos, dt in enumerate(returns_df.index)}
    ret_cols = list(returns_df.columns)
    ret_col_map = {c: pos for pos, c in enumerate(ret_cols)}
    ret_mat = returns_df.to_numpy(dtype=np.float64)
    fx_mat = fx_returns_df.to_numpy(dtype=np.float64) if has_fx_matrix else None

    for i in range(1, n_bars):
        cur_date = sim_dates[i]
        prev_date = sim_dates[i - 1]
        opening_equity = current_equity
        r_row_i = ret_idx_map.get(cur_date)
        position_values = {}
        delisted_today = set()
        for sym, weight in current_holdings.items():
            value = weight * previous_pre_fee_equity
            meta = p.delisting_registry.get(sym)
            if meta and meta.delisting_date is not None and prev_date < meta.delisting_date <= cur_date:
                delist_mult = bt._delisting_value_multiplier(sym, meta, p, prev_date)
                c_i = ret_col_map.get(sym)
                fx_r = float(fx_mat[r_row_i, c_i]) if (fx_mat is not None and r_row_i is not None and c_i is not None) else 0.0
                position_values[sym] = value * delist_mult * (1.0 + fx_r)
                delisted_today.add(sym)
            else:
                c_i = ret_col_map.get(sym)
                r_tot = float(ret_mat[r_row_i, c_i]) if (r_row_i is not None and c_i is not None) else 0.0
                position_values[sym] = value * (1.0 + r_tot)
        opening_cash = opening_equity - previous_pre_fee_equity * sum(current_holdings.values())
        _eff_rf = bt.risk_free_rate
        if bt._causal_us3m_series is not None:
            try:
                _pos_rf = bt._causal_us3m_series.asof(prev_date)
                if _pos_rf is not None and math.isfinite(float(_pos_rf)):
                    _eff_rf = float(_pos_rf)
            except Exception:
                pass
        current_equity = opening_cash * (1.0 + _eff_rf / 252.0) + sum(position_values.values())
        gross_day_ret = current_equity / opening_equity - 1.0
        pre_fee_equity = current_equity
        current_holdings = {sym: val / pre_fee_equity for sym, val in position_values.items() if sym not in delisted_today and val > 0.0}
        for sym in delisted_today:
            entry_prices.pop(sym, None)
            entry_local_prices.pop(sym, None)
            peak_prices.pop(sym, None)
            peak_local_prices.pop(sym, None)
            last_prices.pop(sym, None)
            atr_stops_local.pop(sym, None)
            partial_done.discard(sym)
            partial_realized.pop(sym, None)
            pending_stops.discard(sym)
            pending_partials.discard(sym)
            pending_stop_reasons.pop(sym, None)

        turnover_today = 0.0
        friction_bps_today = 0.0
        friction_cost_today = 0.0
        newly_freed_w = 0.0
        stop_orders_today = set(pending_stops)

        for sym in list(current_holdings.keys()):
            c_map = close_dicts.get(sym)
            if c_map is None:
                continue
            p_cur_raw = c_map.get(cur_date)
            if p_cur_raw is None:
                continue
            p_cur_local = float(p_cur_raw)
            if not (math.isfinite(p_cur_local) and p_cur_local > 0.0):
                continue
            fx_rate = _fx_fast(sym, cur_date, True) if has_fx_matrix else 1.0
            p_cur = p_cur_local * fx_rate if has_fx_matrix else p_cur_local
            p_entry = entry_prices.get(sym, p_cur)
            p_entry_local = entry_local_prices.get(sym, p_cur_local)
            p_prev = last_prices.get(sym, p_entry)
            peak_p = max(peak_prices.get(sym, p_entry), p_cur)
            peak_local = max(peak_local_prices.get(sym, p_entry_local), p_cur_local)
            peak_prices[sym] = peak_p
            peak_local_prices[sym] = peak_local
            last_prices[sym] = p_cur

            # Evaluate exit trigger at cur_date close (executed on NEXT bar close, zero lookahead)
            trigger_reason = ""
            if mode == "baseline":
                trig = (
                    (eff_sl > 0 and p_cur < p_entry * (1.0 - eff_sl))
                    or (eff_sl > 0 and p_prev > 0.0 and p_cur < p_prev * (1.0 - max(0.10, 2.0 * eff_sl)))
                    or (eff_trail > 0 and p_cur < peak_p * (1.0 - eff_trail) and peak_p > p_entry * (1.0 + max(0.10, eff_trail)))
                )
                if trig:
                    trigger_reason = "BASE_STOP"
            else:
                if eff_sl > 0 and p_cur < p_entry * (1.0 - eff_sl):
                    trigger_reason = "SL"
                elif eff_sl > 0 and p_prev > 0.0 and p_cur < p_prev * (1.0 - max(0.10, 2.0 * eff_sl)):
                    trigger_reason = "GAP_SL"
                elif fixed_tp is not None and p_cur >= p_entry * (1.0 + float(fixed_tp)):
                    trigger_reason = "FIXED_TP"
                elif eff_trail > 0 and p_cur < peak_p * (1.0 - eff_trail) and peak_p > p_entry * (1.0 + max(0.10, eff_trail)):
                    trigger_reason = "PCT_TRAIL"
                if not trigger_reason and atr_mult is not None:
                    # Evaluate ATR Chandelier trailing in consistent local currency (no FX mixing with peak!)
                    a_map = atr_dicts.get(sym)
                    atr_local = float(a_map.get(cur_date, 0.0)) if a_map is not None else 0.0
                    if atr_local > 0.0:
                        raw_stop_local = peak_local - float(atr_mult) * atr_local
                        if be_arm is not None and p_entry_local > 0.0 and (p_cur_local - p_entry_local) / p_entry_local >= float(be_arm):
                            raw_stop_local = max(raw_stop_local, p_entry_local * (1.0 + be_lock))
                        eff_atr_stop_local = max(atr_stops_local.get(sym, 0.0), raw_stop_local)
                        atr_stops_local[sym] = eff_atr_stop_local
                        if p_cur_local < eff_atr_stop_local:
                            trigger_reason = "ATR_TRAIL"
                elif not trigger_reason and be_arm is not None and p_entry_local > 0.0:
                    if (p_cur_local - p_entry_local) / p_entry_local >= float(be_arm):
                        atr_stops_local[sym] = max(atr_stops_local.get(sym, 0.0), p_entry_local * (1.0 + be_lock))
                    if sym in atr_stops_local and p_cur_local < atr_stops_local[sym]:
                        trigger_reason = "BE_STOP"

            trigger_partial = (
                mode != "baseline"
                and not trigger_reason
                and partial_tp is not None
                and sym not in partial_done
                and sym not in pending_partials
                and sym not in pending_stops
                and p_cur >= p_entry * (1.0 + float(partial_tp))
            )

            # Execute queued T-1 full exit
            if sym in pending_stops:
                curr_w = float(current_holdings.get(sym, 0.0))
                if curr_w > 1e-6:
                    actual_dw, sell_fric, fbps = _sell_fraction(sym, 1.0, cur_date, pre_fee_equity, current_equity)
                    friction_cost_today += sell_fric
                    friction_bps_today += fbps
                    turnover_today += actual_dw
                    if allow_redeploy_on_tp or pending_stop_reasons.get(sym) != "FIXED_TP":
                        newly_freed_w += actual_dw
                    rem_w = max(0.0, curr_w - actual_dw)
                    stop_cooldown[sym] = i + max(5, bt.rebalance_freq_days // 2)
                    if rem_w <= 1e-6:
                        rsn = pending_stop_reasons.pop(sym, "STOP")
                        exit_reason_counts[rsn] = exit_reason_counts.get(rsn, 0) + 1
                        if p_entry > 0:
                            _record_closed_trade(sym, (p_cur / p_entry) - 1.0, cur_date, rsn)
                        pending_stops.discard(sym)
                        pending_partials.discard(sym)
                        current_holdings.pop(sym, None)
                        entry_prices.pop(sym, None)
                        entry_local_prices.pop(sym, None)
                        peak_prices.pop(sym, None)
                        peak_local_prices.pop(sym, None)
                        last_prices.pop(sym, None)
                        atr_stops_local.pop(sym, None)
                        partial_done.discard(sym)
                        partial_realized.pop(sym, None)
                    else:
                        current_holdings[sym] = rem_w
            # Execute queued T-1 partial exit (leaves remaining position to ride ATR trailing stop)
            elif sym in pending_partials:
                pending_partials.discard(sym)
                curr_w = float(current_holdings.get(sym, 0.0))
                if curr_w > 1e-6:
                    actual_dw, sell_fric, fbps = _sell_fraction(sym, partial_frac, cur_date, pre_fee_equity, current_equity)
                    sold_frac = min(1.0, max(0.0, actual_dw / max(curr_w, 1e-12)))
                    friction_cost_today += sell_fric
                    friction_bps_today += fbps
                    turnover_today += actual_dw
                    if allow_redeploy_on_tp:
                        newly_freed_w += actual_dw
                    rem_w = max(0.0, curr_w - actual_dw)
                    partial_done.add(sym)
                    exit_reason_counts["PARTIAL_TP"] = exit_reason_counts.get("PARTIAL_TP", 0) + 1
                    if p_entry > 0:
                        leg_ret = (p_cur / p_entry) - 1.0
                        prev_s, prev_f = partial_realized.get(sym, (0.0, 0.0))
                        eff_leg_f = min(max(0.0, 1.0 - prev_f), sold_frac)
                        partial_realized[sym] = (prev_s + eff_leg_f * leg_ret, prev_f + eff_leg_f)
                    if rem_w <= 1e-6:
                        if p_entry > 0:
                            _record_closed_trade(sym, (p_cur / p_entry) - 1.0, cur_date, "PARTIAL_TP")
                        current_holdings.pop(sym, None)
                        entry_prices.pop(sym, None)
                        entry_local_prices.pop(sym, None)
                        peak_prices.pop(sym, None)
                        peak_local_prices.pop(sym, None)
                        last_prices.pop(sym, None)
                        atr_stops_local.pop(sym, None)
                        partial_done.discard(sym)
                        partial_realized.pop(sym, None)
                    else:
                        current_holdings[sym] = rem_w
                        if be_arm is not None and p_entry_local > 0:
                            atr_stops_local[sym] = max(atr_stops_local.get(sym, 0.0), p_entry_local * (1.0 + be_lock))
            elif trigger_reason:
                pending_stops.add(sym)
                pending_stop_reasons[sym] = trigger_reason
            elif trigger_partial:
                pending_partials.add(sym)

        is_rebal = (i - last_rebal_idx >= bt.rebalance_freq_days) or (i == 1)

        # Intra-cycle T+1 redeployment (exact engine parity)
        if (
            not bt.disable_intra_redeploy
            and not is_rebal
            and pending_redeploy_w >= 0.01
            and (i - last_rebal_idx) <= max(1, bt.rebalance_freq_days - 2)
        ):
            reg_r, is_crisis_r, macro_r = bt.classify_2d_regime(cur_date, panel=p)
            if is_crisis_r or ("CRISIS" in str(reg_r).upper()):
                pending_redeploy_w = 0.0
            else:
                active_r = p.get_active_symbols(cur_date)
                trend_r = bt.compute_sma_200_trend(cur_date, panel=p) if bt.enable_sma200_gating else {s: True for s in active_r}
                valid_r = len(active_r)
                mkt_pct_r = (sum(1 for s in active_r if trend_r.get(s, False)) / valid_r) if valid_r > 0 else 0.50
                m_ret_r = float(macro_r.get("ret_20d", 0.0) or 0.0) if isinstance(macro_r, dict) else 0.0
                m_vol_r = float(macro_r.get("vol_20d", 0.15) or 0.15) if isinstance(macro_r, dict) else 0.15
                r_u = str(reg_r).upper()
                healthy = r_u in ("BULL_LOW_VOL", "BULL_HIGH_VOL", "SIDEWAYS_LOW_VOL")
                if not healthy or m_ret_r <= 0.0 or mkt_pct_r < 0.55 or m_vol_r >= 0.24:
                    pending_redeploy_w = 0.0
                    reg_scale_r = 0.0
                else:
                    r_ceilings = {"BULL_LOW_VOL": 1.00, "BULL_HIGH_VOL": 0.95, "SIDEWAYS_LOW_VOL": 0.92}
                    reg_scale_r = r_ceilings.get(r_u, 0.65)
                if reg_scale_r < 0.80:
                    pending_redeploy_w = 0.0
                    deploy_w = 0.0
                else:
                    cur_gross_r = sum(current_holdings.values())
                    deploy_w = min(pending_redeploy_w, max(0.0, reg_scale_r - cur_gross_r), max(0.0, 1.0 - cur_gross_r))
                if deploy_w >= 0.01:
                    scores_r = bt.compute_alpha_scores(
                        cur_date, reg_r, panel=p, target_horizon=target_horizon,
                        horizon_weights=horizon_weights, regime_probs=(macro_r.get("regime_probs") if isinstance(macro_r, dict) else None),
                    )
                    if getattr(bt, "allow_concentrated_k", False):
                        eff_k_r = max(int(bt.top_k), int(math.ceil(1.0 / max(bt.max_stock_weight, 0.01))))
                    else:
                        eff_k_r = max(int(bt.top_k), 26)
                        if eff_k_r * bt.max_stock_weight <= 1.0 + 1e-6:
                            eff_k_r = max(eff_k_r, int(math.ceil(1.20 / max(bt.max_stock_weight, 0.01))))
                    elig_r = [(s, sc) for s, sc in scores_r.items() if stop_cooldown.get(s, -1) <= i and (not bt.enable_sma200_gating or trend_r.get(s, False))]
                    elig_r.sort(key=lambda x: x[1], reverse=True)
                    elig_r = elig_r[:eff_k_r]
                    _rd_cap = min(bt.max_stock_weight, max(0.032, bt.max_stock_weight - 0.0065)) if bt.max_stock_weight <= 0.15 else bt.max_stock_weight
                    redeploy_target_w = {hs: min(_rd_cap, float(hw)) for hs, hw in current_holdings.items()}
                    sec_cur_r: Dict[str, float] = {}
                    for hs, hw in redeploy_target_w.items():
                        hsec = p.sector_map.get(hs, "Industrials")
                        sec_cur_r[hsec] = sec_cur_r.get(hsec, 0.0) + hw
                    sec_cap_r = max(0.0, bt.max_sector_weight - 0.008) if bt.max_sector_weight <= 0.35 else float(bt.max_sector_weight)
                    rem_deploy = deploy_w
                    for cand_s, _ in [(cs, sc) for cs, sc in elig_r if cs not in current_holdings]:
                        if rem_deploy <= 1e-6:
                            break
                        if stop_cooldown.get(cand_s, -1) > i:
                            continue
                        c_sec = p.sector_map.get(cand_s, "Industrials")
                        add_w = min(rem_deploy, max(0.0, _rd_cap - redeploy_target_w.get(cand_s, 0.0)), max(0.0, sec_cap_r - sec_cur_r.get(c_sec, 0.0)))
                        if add_w > 1e-6:
                            redeploy_target_w[cand_s] = redeploy_target_w.get(cand_s, 0.0) + add_w
                            sec_cur_r[c_sec] = sec_cur_r.get(c_sec, 0.0) + add_w
                            rem_deploy -= add_w
                    if sum(redeploy_target_w.values()) > cur_gross_r + 1e-5:
                        prev_h_r = dict(current_holdings)
                        prev_ep_r = dict(entry_prices)
                        prev_el_r = dict(entry_local_prices)
                        prev_pk_r = dict(peak_prices)
                        prev_pl_r = dict(peak_local_prices)
                        exec_r, r_turnover, r_fbps = bt._execute_rebalance_orders(
                            target_weights=redeploy_target_w,
                            current_weights=current_holdings,
                            date=cur_date,
                            portfolio_value=current_equity,
                            panel=p,
                            cooldown_symbols={s for s, until_i in stop_cooldown.items() if until_i > i},
                            locked_symbols=stop_orders_today,
                            cash_limit=current_equity - pre_fee_equity * sum(current_holdings.values()) - friction_cost_today,
                        )
                        current_holdings = exec_r
                        for s, new_w in exec_r.items():
                            old_w = prev_h_r.get(s, 0.0)
                            df_s = p.price_tensor.get(s)
                            p_close_loc = float(df_s.loc[cur_date, "close"]) if (df_s is not None and cur_date in df_s.index) else None
                            if p_close_loc is not None and not (math.isfinite(p_close_loc) and p_close_loc > 0.0):
                                p_close_loc = None
                            p_close = p_close_loc
                            if has_fx_matrix and p_close is not None:
                                p_close *= _resolve_causal_fx_rate(p, s, cur_date, base_currency=bt.base_currency, allow_same_day=True)
                            if old_w > 1e-6 and s in prev_ep_r:
                                entry_prices[s] = (old_w * prev_ep_r[s] + (new_w - old_w) * p_close) / new_w if (new_w > old_w + 1e-6 and p_close) else prev_ep_r[s]
                                entry_local_prices[s] = (old_w * prev_el_r.get(s, p_close_loc or 1.0) + (new_w - old_w) * p_close_loc) / new_w if (new_w > old_w + 1e-6 and p_close_loc) else prev_el_r.get(s, p_close_loc or 0.0)
                                peak_prices[s] = max(prev_pk_r.get(s, entry_prices[s]), p_close or prev_pk_r.get(s, entry_prices[s]))
                                peak_local_prices[s] = max(prev_pl_r.get(s, entry_local_prices[s]), p_close_loc or prev_pl_r.get(s, entry_local_prices[s]))
                            elif p_close is not None and p_close_loc is not None:
                                entry_prices[s] = p_close
                                entry_local_prices[s] = p_close_loc
                                peak_prices[s] = p_close
                                peak_local_prices[s] = p_close_loc
                            if p_close is not None:
                                last_prices[s] = p_close
                        turnover_today += r_turnover
                        friction_bps_today += r_fbps
                        friction_cost_today += (r_fbps / 10_000.0) * current_equity
                        pending_redeploy_w = max(0.0, pending_redeploy_w - r_turnover)
                    else:
                        pending_redeploy_w = 0.0
                else:
                    pending_redeploy_w = 0.0

        if not is_rebal and newly_freed_w > 0.0:
            pending_redeploy_w += newly_freed_w

        if is_rebal:
            pending_redeploy_w = 0.0
            regime, is_crisis, macro_state = bt.classify_2d_regime(cur_date, panel=p)
            bt._last_macro_state = macro_state
            unrealized_map: Dict[str, float] = {}
            for sym in current_holdings:
                ep = entry_prices.get(sym)
                df_s = p.price_tensor.get(sym)
                if ep and ep > 0 and df_s is not None:
                    df_prior = df_s[df_s.index < cur_date]
                    if not df_prior.empty:
                        p_prev_r = float(df_prior["close"].iloc[-1])
                        if math.isfinite(p_prev_r) and p_prev_r > 0:
                            if has_fx_matrix:
                                p_prev_r *= _resolve_causal_fx_rate(p, sym, cur_date, base_currency=bt.base_currency, allow_same_day=False)
                            unrealized_map[sym] = (p_prev_r / ep) - 1.0
            active_cooldown = {s for s, until_i in stop_cooldown.items() if until_i > i}
            _, exec_w, turnover, f_bps = bt.allocate_portfolio(
                date=cur_date,
                current_weights=current_holdings,
                regime=regime,
                is_crisis=is_crisis,
                panel=p,
                portfolio_value=current_equity,
                macro=macro_state,
                target_horizon=target_horizon,
                horizon_weights=horizon_weights,
                unrealized_returns=unrealized_map,
                cooldown_symbols=active_cooldown | stop_orders_today,
                locked_symbols=stop_orders_today,
                cash_limit=current_equity - pre_fee_equity * sum(current_holdings.values()) - friction_cost_today,
            )
            turnover_today += turnover
            friction_bps_today += f_bps
            friction_cost_today += (f_bps / 10_000.0) * current_equity

            prev_holdings = dict(current_holdings)
            prev_entry = dict(entry_prices)
            prev_entry_loc = dict(entry_local_prices)
            prev_peak = dict(peak_prices)
            prev_peak_loc = dict(peak_local_prices)
            prev_last = dict(last_prices)
            # Record closed rebalance exits
            for s, old_w in prev_holdings.items():
                if old_w > 1e-6 and exec_w.get(s, 0.0) <= 1e-6 and s in prev_entry:
                    df_s = p.price_tensor.get(s)
                    p_cl = float(df_s.loc[cur_date, "close"]) if (df_s is not None and cur_date in df_s.index) else None
                    if p_cl is not None and not (math.isfinite(p_cl) and p_cl > 0.0):
                        p_cl = None
                    if has_fx_matrix and p_cl is not None:
                        p_cl *= _resolve_causal_fx_rate(p, s, cur_date, base_currency=bt.base_currency, allow_same_day=True)
                    if p_cl is not None and prev_entry[s] > 0:
                        _record_closed_trade(s, (p_cl / prev_entry[s]) - 1.0, cur_date, "REBAL_EXIT")
                        exit_reason_counts["REBAL_EXIT"] = exit_reason_counts.get("REBAL_EXIT", 0) + 1
                    atr_stops_local.pop(s, None)
                    partial_done.discard(s)
                    partial_realized.pop(s, None)
                    pending_partials.discard(s)

            current_holdings = exec_w
            new_entry: Dict[str, float] = {}
            new_entry_loc: Dict[str, float] = {}
            new_peak: Dict[str, float] = {}
            new_peak_loc: Dict[str, float] = {}
            new_last: Dict[str, float] = {}
            for s, new_w in exec_w.items():
                old_w = prev_holdings.get(s, 0.0)
                df_s = p.price_tensor.get(s)
                p_close_loc = float(df_s.loc[cur_date, "close"]) if (df_s is not None and cur_date in df_s.index) else None
                if p_close_loc is not None and not (math.isfinite(p_close_loc) and p_close_loc > 0.0):
                    p_close_loc = None
                p_close = p_close_loc
                if has_fx_matrix and p_close is not None:
                    p_close *= _resolve_causal_fx_rate(p, s, cur_date, base_currency=bt.base_currency, allow_same_day=True)
                if old_w > 1e-6 and s in prev_entry:
                    ep_s = (old_w * prev_entry[s] + (new_w - old_w) * p_close) / new_w if (new_w > old_w + 1e-6 and p_close) else prev_entry[s]
                    el_s = (old_w * prev_entry_loc.get(s, p_close_loc or 1.0) + (new_w - old_w) * p_close_loc) / new_w if (new_w > old_w + 1e-6 and p_close_loc) else prev_entry_loc.get(s, p_close_loc or 0.0)
                    new_entry[s] = ep_s
                    new_entry_loc[s] = el_s
                    pk_prev = prev_peak.get(s, ep_s)
                    pl_prev = prev_peak_loc.get(s, el_s)
                    new_peak[s] = max(pk_prev, p_close) if p_close else pk_prev
                    new_peak_loc[s] = max(pl_prev, p_close_loc) if p_close_loc else pl_prev
                    new_last[s] = p_close if p_close else prev_last.get(s, ep_s)
                elif p_close is not None and p_close_loc is not None:
                    new_entry[s] = p_close
                    new_entry_loc[s] = p_close_loc
                    new_peak[s] = p_close
                    new_peak_loc[s] = p_close_loc
                    new_last[s] = p_close
            entry_prices = new_entry
            entry_local_prices = new_entry_loc
            peak_prices = new_peak
            peak_local_prices = new_peak_loc
            last_prices = new_last
            last_rebal_idx = i
            rebalance_log.append({"date": cur_date.strftime("%Y-%m-%d"), "n_hold": len(exec_w), "gross": sum(exec_w.values())})

        gross_equity *= (1.0 + gross_day_ret)
        current_equity -= friction_cost_today
        net_day_ret = current_equity / opening_equity - 1.0
        previous_pre_fee_equity = pre_fee_equity
        pending_stops.intersection_update(current_holdings)
        pending_partials.intersection_update(current_holdings)

        if current_holdings:
            max_obs_stock_w = max(max_obs_stock_w, max(current_holdings.values()))
            sec_tot: Dict[str, float] = {}
            for hs, hw in current_holdings.items():
                hsec = p.sector_map.get(hs, "Industrials")
                sec_tot[hsec] = sec_tot.get(hsec, 0.0) + hw
            max_obs_sec_w = max(max_obs_sec_w, max(sec_tot.values()))
        gross_exposures.append(sum(current_holdings.values()))

        daily_net_equities.append(current_equity)
        daily_net_returns.append(net_day_ret)
        daily_gross_returns.append(gross_day_ret)
        turnover_records.append(turnover_today)
        friction_bps_records.append(friction_bps_today)

    bt._sim_regime_cache = None
    try:
        setattr(p, "_immutable_sim_cache", False)
    except Exception:
        pass

    net_ret_s = pd.Series(daily_net_returns, index=sim_dates[1:])
    gross_ret_s = pd.Series(daily_gross_returns, index=sim_dates[1:])
    turn_s = pd.Series(turnover_records, index=sim_dates[1:])
    fbps_s = pd.Series(friction_bps_records, index=sim_dates[1:])
    eq_s = pd.Series(daily_net_equities, index=sim_dates)

    # Trade-level payoff / right-tail diagnostics
    t_arr = np.asarray(closed_trade_rets, dtype=np.float64)
    wins = t_arr[t_arr > 0]
    losses = t_arr[t_arr <= 0]
    pos_sum = float(wins.sum()) if len(wins) else 0.0
    if len(wins) >= 10:
        w_sorted = np.sort(wins)[::-1]
        top5_share = float(w_sorted[:max(1, int(math.ceil(0.05 * len(t_arr))))].sum() / max(1e-9, pos_sum) * 100.0)
        top10_share = float(w_sorted[:max(1, int(math.ceil(0.10 * len(t_arr))))].sum() / max(1e-9, pos_sum) * 100.0)
    else:
        top5_share = top10_share = 0.0
    avg_win = float(wins.mean() * 100.0) if len(wins) else 0.0
    avg_loss = float(losses.mean() * 100.0) if len(losses) else 0.0
    payoff = abs(avg_win / avg_loss) if abs(avg_loss) > 1e-9 else 0.0

    stress_15 = _apply_stock_cost_stress(net_ret_s, fbps_s, extra_mult=0.5)
    m = _series_metrics(net_ret_s, rf_annual=bt.risk_free_rate)
    m_gross = _series_metrics(gross_ret_s, rf_annual=bt.risk_free_rate)
    m_15 = _series_metrics(stress_15, rf_annual=bt.risk_free_rate)
    n_y = len(net_ret_s) / 252.0
    avg_hold = float(np.mean([r["n_hold"] for r in rebalance_log])) if rebalance_log else 0.0

    return {
        "metrics": m,
        "gross_cagr_pct": m_gross.get("cagr_pct"),
        "stress_1_5x_cost": {"cagr_pct": m_15.get("cagr_pct"), "sharpe": m_15.get("sharpe"), "mdd_pct": m_15.get("mdd_pct")},
        "turnover_ann": round(float(turn_s.sum() / max(1e-6, n_y)), 2),
        "total_friction_bps": round(float(fbps_s.sum()), 1),
        "avg_gross_exposure": round(float(np.mean(gross_exposures)), 4) if gross_exposures else 0.0,
        "avg_holdings": round(avg_hold, 1),
        "max_obs_stock_w": round(max_obs_stock_w, 4),
        "max_obs_sector_w": round(max_obs_sec_w, 4),
        "trade_stats": {
            "n_closed_trades": int(len(t_arr)),
            "win_rate_pct": round(float((t_arr > 0).mean() * 100.0), 2) if len(t_arr) else 0.0,
            "avg_win_pct": round(avg_win, 2),
            "avg_loss_pct": round(avg_loss, 2),
            "payoff_ratio": round(payoff, 2),
            "median_ret_pct": round(float(np.median(t_arr) * 100.0), 2) if len(t_arr) else 0.0,
            "p95_ret_pct": round(float(np.percentile(t_arr, 95) * 100.0), 2) if len(t_arr) else 0.0,
            "p99_ret_pct": round(float(np.percentile(t_arr, 99) * 100.0), 2) if len(t_arr) else 0.0,
            "max_win_pct": round(float(t_arr.max() * 100.0), 2) if len(t_arr) else 0.0,
            "trades_ge_15pct": int((t_arr >= 0.15).sum()) if len(t_arr) else 0,
            "trades_ge_30pct": int((t_arr >= 0.30).sum()) if len(t_arr) else 0,
            "top5pct_share_of_gross_wins_pct": round(top5_share, 1),
            "top10pct_share_of_gross_wins_pct": round(top10_share, 1),
            "max_win_detail": max_win_detail,
            "top5_winners": sorted(closed_trade_details, key=lambda d: d["ret_pct"], reverse=True)[:5],
            "exit_reason_counts": exit_reason_counts,
        },
        "_net_ret": net_ret_s,
        "_fbps_s": fbps_s,
        "_equity": eq_s,
    }


def run_exp1(pipe: HistoricalStockUniversePipeline, panel: MultiStockPanel) -> Dict[str, Any]:
    print("\n=== EXPERIMENT 1: Fixed +14%/+15% Take-Profit vs Partial-Exit + ATR Chandelier Trailing ===", flush=True)
    atr_cache = _compute_atr14_cache(panel)

    shared_cache: Dict[str, Any] = {}
    # Parity verification against real engine run_backtest()
    bt_ref = ResearchStockBacktester(
        pipeline=pipe, start_date=SAT_START_FULL, end_date=SAT_END,
        markets=MARKETS_5, base_currency="KRW", max_stock_weight=0.05,
        max_sector_weight=0.25, top_k=20, target_volatility=0.12, rebalance_freq_days=10,
        shared_cache=shared_cache,
    )
    bt_ref._panel = panel
    res_eng = bt_ref.run_backtest()
    res_chk = _run_stock_backtest_with_exit_policy(bt_ref, atr_cache, {"mode": "baseline"})
    common_p = res_eng.daily_returns.index.intersection(res_chk["_net_ret"].index)
    max_parity_diff = float(np.max(np.abs(res_eng.daily_returns.loc[common_p].to_numpy() - res_chk["_net_ret"].loc[common_p].to_numpy())))
    print(f"Parity check vs engine run_backtest(): max_abs_daily_ret_diff = {max_parity_diff:.3e} (eng CAGR={res_eng.cagr_pct:.2f}%, chk={res_chk['metrics']['cagr_pct']:.2f}%)", flush=True)
    assert max_parity_diff < 1e-12, f"Baseline parity check failed: {max_parity_diff}"

    # Verify patched allocate_portfolio() produces exact bit-parity with super() when eff_k=26
    bt_patch_chk = ResearchStockBacktester(
        pipeline=pipe, start_date=SAT_START_FULL, end_date=SAT_END,
        markets=MARKETS_5, base_currency="KRW", max_stock_weight=0.05,
        max_sector_weight=0.25, top_k=26, target_volatility=0.12, rebalance_freq_days=10,
        allow_concentrated_k=True, shared_cache=shared_cache,
    )
    bt_patch_chk._panel = panel
    res_patch_chk = _run_stock_backtest_with_exit_policy(bt_patch_chk, atr_cache, {"mode": "baseline"})
    common_pc = res_eng.daily_returns.index.intersection(res_patch_chk["_net_ret"].index)
    max_patch_parity_diff = float(np.max(np.abs(res_eng.daily_returns.loc[common_pc].to_numpy() - res_patch_chk["_net_ret"].loc[common_pc].to_numpy())))
    print(f"Patched allocate_portfolio() parity (top_k=26, w=5%): max_abs_daily_ret_diff = {max_patch_parity_diff:.3e}", flush=True)
    assert max_patch_parity_diff < 1e-12, f"Patched allocate_portfolio parity failed: {max_patch_parity_diff}"

    policies: List[Tuple[str, Dict[str, Any]]] = [
        ("A_FIXED_TP14_SL06", {"stop_loss_pct": 0.06, "trailing_stop_pct": 0.0, "fixed_tp_pct": 0.14}),
        ("B_FIXED_TP15_SL05", {"stop_loss_pct": 0.05, "trailing_stop_pct": 0.0, "fixed_tp_pct": 0.15}),
        ("C_FIXED_TP15_SL085", {"stop_loss_pct": 0.085, "trailing_stop_pct": 0.0, "fixed_tp_pct": 0.15}),
        ("D_ENGINE_BASE_NO_TP_TR25", {"mode": "baseline"}),
        ("E_PARTIAL25_TP14_ATR25_BE8", {"stop_loss_pct": 0.085, "trailing_stop_pct": 0.0, "partial_tp_pct": 0.14, "partial_tp_frac": 0.25, "atr_mult": 2.5, "breakeven_arm_pct": 0.08}),
        ("F_PARTIAL25_TP14_ATR35_BE8", {"stop_loss_pct": 0.085, "trailing_stop_pct": 0.0, "partial_tp_pct": 0.14, "partial_tp_frac": 0.25, "atr_mult": 3.5, "breakeven_arm_pct": 0.08}),
        ("G_NO_TP_ATR30_BE8", {"stop_loss_pct": 0.085, "trailing_stop_pct": 0.0, "atr_mult": 3.0, "breakeven_arm_pct": 0.08}),
        ("H_NO_TP_ATR40_SL085", {"stop_loss_pct": 0.085, "trailing_stop_pct": 0.0, "atr_mult": 4.0}),
        ("I_NO_TP_SL085_ONLY", {"stop_loss_pct": 0.085, "trailing_stop_pct": 0.0}),
    ]

    regimes = [
        ("BASE_W05_K26", dict(max_stock_weight=0.05, max_sector_weight=0.25, top_k=20, allow_concentrated_k=False, rebalance_freq_days=10)),
        ("SAT_W12_K10", dict(max_stock_weight=0.12, max_sector_weight=0.40, top_k=10, allow_concentrated_k=True, rebalance_freq_days=10,
                             regime_vol_caps={"BULL_LOW_VOL": 0.35, "BULL_HIGH_VOL": 0.30, "SIDEWAYS_LOW_VOL": 0.28, "SIDEWAYS_HIGH_VOL": 0.20, "BEAR_LOW_VOL": 0.14, "BEAR_HIGH_VOL": 0.12, "DEFAULT": 0.28})),
    ]

    all_rows: List[Dict[str, Any]] = []
    boot_vs_tp14: Dict[str, Any] = {}
    boot_vs_tp15_sl085: Dict[str, Any] = {}
    for reg_lbl, reg_kw in regimes:
        ref_tp14_s15: Optional[pd.Series] = None
        ref_tp15_sl085_s15: Optional[pd.Series] = None
        for p_lbl, p_kw in policies:
            bt = ResearchStockBacktester(pipeline=pipe, start_date=SAT_START_FULL, end_date=SAT_END, markets=MARKETS_5, base_currency="KRW", target_volatility=0.12, shared_cache=shared_cache, **reg_kw)
            bt._panel = panel
            r = _run_stock_backtest_with_exit_policy(bt, atr_cache, p_kw)
            s15 = _apply_stock_cost_stress(r["_net_ret"], r["_fbps_s"], 0.5)
            if p_lbl == "A_FIXED_TP14_SL06":
                ref_tp14_s15 = s15
            elif p_lbl == "C_FIXED_TP15_SL085":
                ref_tp15_sl085_s15 = s15
            if ref_tp14_s15 is not None and p_lbl in ("D_ENGINE_BASE_NO_TP_TR25", "E_PARTIAL25_TP14_ATR25_BE8", "F_PARTIAL25_TP14_ATR35_BE8", "G_NO_TP_ATR30_BE8", "H_NO_TP_ATR40_SL085", "I_NO_TP_SL085_ONLY"):
                ci = _block_bootstrap_sharpe_diff_ci(s15.to_numpy(), ref_tp14_s15.to_numpy(), rf_daily=0.02/252.0)
                ci["sharpe_ref_tp14"] = ci.pop("sharpe_aa_static")
                boot_vs_tp14[f"{reg_lbl}__{p_lbl}"] = ci
            if ref_tp15_sl085_s15 is not None and p_lbl in ("D_ENGINE_BASE_NO_TP_TR25", "E_PARTIAL25_TP14_ATR25_BE8", "F_PARTIAL25_TP14_ATR35_BE8", "G_NO_TP_ATR30_BE8", "H_NO_TP_ATR40_SL085", "I_NO_TP_SL085_ONLY"):
                ci2 = _block_bootstrap_sharpe_diff_ci(s15.to_numpy(), ref_tp15_sl085_s15.to_numpy(), rf_daily=0.02/252.0)
                ci2["sharpe_ref_tp15_sl085"] = ci2.pop("sharpe_aa_static")
                boot_vs_tp15_sl085[f"{reg_lbl}__{p_lbl}"] = ci2
            row = {
                "regime": reg_lbl,
                "policy": p_lbl,
                "metrics": r["metrics"],
                "gross_cagr_pct": r["gross_cagr_pct"],
                "stress_1_5x_cost": r["stress_1_5x_cost"],
                "turnover_ann": r["turnover_ann"],
                "total_friction_bps": r["total_friction_bps"],
                "avg_gross_exposure": r["avg_gross_exposure"],
                "avg_holdings": r["avg_holdings"],
                "max_obs_stock_w": r["max_obs_stock_w"],
                "max_obs_sector_w": r["max_obs_sector_w"],
                "trade_stats": r["trade_stats"],
            }
            all_rows.append(row)
            m = r["metrics"]
            ts = r["trade_stats"]
            print(f"[{reg_lbl}] {p_lbl:28s} | G {r['gross_cagr_pct']:5.2f}% N {m['cagr_pct']:6.2f}% (1.5x {r['stress_1_5x_cost']['cagr_pct']:6.2f}%) | Vol {m['ann_vol_pct']:5.2f}% | SR {m['sharpe']:4.2f} | MDD {m['mdd_pct']:6.2f}% | Hold {r['avg_holdings']:4.1f} | Turn {r['turnover_ann']:5.2f}x | Win {ts['win_rate_pct']:5.1f}% Payoff {ts['payoff_ratio']:4.2f} MaxW {ts['max_win_pct']:6.1f}% Top10Sh {ts['top10pct_share_of_gross_wins_pct']:4.1f}%", flush=True)

    payload = {
        "experiment": "EXP1_FIXED_TP_VS_PARTIAL_ATR_TRAILING",
        "universe": f"{len(panel.price_tensor)} strict_pit cached US+KR stocks ({SAT_START_FULL}~{SAT_END}), synthetic_rows=0",
        "sanitization_report": getattr(panel, "_sanitization_report", {}),
        "survivorship_warning": f"{len(MISSING_US_DELISTED_PARQUETS)} US bankrupt/delisted parquets missing from cache: {MISSING_US_DELISTED_PARQUETS}. Plus KOSPI 003550 skipped (cache starts 2004-11-05 < 2000-03-01). Only 2 KR delistings (008400, 091990) are cached.",
        "engine_parity_max_abs_diff": max_parity_diff,
        "patched_allocate_portfolio_parity_max_abs_diff": max_patch_parity_diff,
        "results": all_rows,
        "bootstrap_1_5x_cost_vs_fixed_tp14": boot_vs_tp14,
        "bootstrap_1_5x_cost_vs_fixed_tp15_sl085": boot_vs_tp15_sl085,
    }
    out = BENCH_DIR / "return_ceiling_boost_exp1.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


# ---------------------------------------------------------------------------
# Experiment 2: Core (75%) + Concentrated Satellite (25%) Barbell
# ---------------------------------------------------------------------------

def _align_equity_returns_union(core_ret: pd.Series, sat_ret: pd.Series) -> Tuple[pd.DatetimeIndex, pd.Series, pd.Series]:
    """
    Align two daily return series over their overlapping calendar span [max(start), min(end)]
    by compounding equity curves onto the UNION of dates (forward-filling closed-holiday days)
    so ZERO Core or Satellite trading days are dropped (fixes prior intersection() dropping
    36 Core days carrying +5.40% cumulative return!).
    """
    c_s = core_ret.dropna().sort_index()
    s_s = sat_ret.dropna().sort_index()
    start_dt = max(c_s.index[0], s_s.index[0])
    end_dt = min(c_s.index[-1], s_s.index[-1])
    c_win = c_s.loc[(c_s.index >= start_dt) & (c_s.index <= end_dt)]
    s_win = s_s.loc[(s_s.index >= start_dt) & (s_s.index <= end_dt)]
    union_idx = c_win.index.union(s_win.index).sort_values()
    eq_c = (1.0 + c_win).cumprod().reindex(union_idx).ffill().fillna(1.0)
    eq_s = (1.0 + s_win).cumprod().reindex(union_idx).ffill().fillna(1.0)
    # Prepend anchor 1.0 before union_idx[0] so the first day's return is preserved!
    rc = eq_c.pct_change()
    rc.iloc[0] = eq_c.iloc[0] - 1.0
    rs = eq_s.pct_change()
    rs.iloc[0] = eq_s.iloc[0] - 1.0
    # Exact preservation assertions
    assert abs(float((1.0 + rc).prod()) - float((1.0 + c_win).prod())) < 1e-9, "Core return compounding mismatch on union calendar!"
    assert abs(float((1.0 + rs).prod()) - float((1.0 + s_win).prod())) < 1e-9, "Sat return compounding mismatch on union calendar!"
    return union_idx, rc, rs


def _combine_barbell(
    core_ret: pd.Series,
    sat_ret: pd.Series,
    w_core: float,
    w_sat: float,
    rebal_freq_days: int = 63,
    rebal_cost_bps: float = 15.0,
) -> Dict[str, Any]:
    """Calendar-aligned (union, zero dropped days!) drifting portfolio with periodic rebalance + explicit round-trip friction."""
    idx, rc_s, rs_s = _align_equity_returns_union(core_ret, sat_ret)
    rc = rc_s.to_numpy(dtype=np.float64)
    rs = rs_s.to_numpy(dtype=np.float64)
    wc, ws = float(w_core), float(w_sat)
    n = len(idx)
    out = np.empty(n, dtype=np.float64)
    total_rebal_turn = 0.0
    total_rebal_bps = 0.0
    for i in range(n):
        r_p = wc * rc[i] + ws * rs[i]
        v_c = wc * (1.0 + rc[i])
        v_s = ws * (1.0 + rs[i])
        tot = v_c + v_s
        wc_d = v_c / tot if tot > 0 else w_core
        ws_d = v_s / tot if tot > 0 else w_sat
        if rebal_freq_days > 0 and (i + 1) % rebal_freq_days == 0:
            one_way_turn = 0.5 * (abs(wc_d - w_core) + abs(ws_d - w_sat))
            cost_dec = one_way_turn * 2.0 * (rebal_cost_bps / 10_000.0)
            r_p -= cost_dec
            total_rebal_turn += one_way_turn
            total_rebal_bps += cost_dec * 10_000.0
            wc, ws = w_core, w_sat
        else:
            wc, ws = wc_d, ws_d
        out[i] = r_p
    ret_s = pd.Series(out, index=idx)
    # Crisis correlations on union-aligned series
    def _corr_win(s_dt: str, e_dt: str) -> Optional[float]:
        sub = idx[(idx >= pd.Timestamp(s_dt)) & (idx <= pd.Timestamp(e_dt))]
        if len(sub) < 15:
            return None
        return round(float(np.corrcoef(rc_s.loc[sub].to_numpy(), rs_s.loc[sub].to_numpy())[0, 1]), 3)
    return {
        "ret": ret_s,
        "rebal_friction_bps": round(total_rebal_bps, 1),
        "corr_full": round(float(np.corrcoef(rc, rs)[0, 1]), 3),
        "corr_2008": _corr_win("2008-01-01", "2008-12-31"),
        "corr_2020_q1": _corr_win("2020-01-01", "2020-03-31"),
        "corr_2022": _corr_win("2022-01-01", "2022-12-31"),
    }


def _apply_annual_haircut(ret_s: pd.Series, annual_drag_pct: float) -> pd.Series:
    return (ret_s - (annual_drag_pct / 100.0) / 252.0).clip(lower=-0.95)


def _build_core_backtester(cfg: Dict[str, Any], **overrides: Any) -> Historical30YrBacktester:
    import inspect
    merged = {**cfg, **overrides}
    sig_bt = set(inspect.signature(Historical30YrBacktester.__init__).parameters) - {"self"}
    sig_ma = set(inspect.signature(MultiAssetPortfolioEngine.__init__).parameters) - {"self"}
    bt_kw = {k: v for k, v in merged.items() if k in sig_bt}
    ma_kw = {k: v for k, v in merged.items() if k not in sig_bt and k in sig_ma}
    bt = Historical30YrBacktester(**bt_kw)
    if ma_kw and getattr(bt, "multi_asset_engine", None) is not None:
        for k, v in ma_kw.items():
            setattr(bt.multi_asset_engine, k, v)
    return bt


def run_exp2(pipe: HistoricalStockUniversePipeline, panel: MultiStockPanel) -> Dict[str, Any]:
    print("\n=== EXPERIMENT 2: Core (75%) + Concentrated Satellite (25%, 10~12% cap) Barbell ===", flush=True)
    cfgs = _load_verified_core_configs()
    atr_cache = _compute_atr14_cache(panel)

    # 1. Run KRW Core engine (matched to KRW-denominated Satellite; avoid currency mismatch)
    core_runs: Dict[str, Tuple[Historical30YrBacktester, Any, pd.Series, pd.Series]] = {}
    for c_name in ("KRW_TR_DYNLEV",):
        bt_c = _build_core_backtester(cfgs[c_name])
        res_c = bt_c.run_simulation()
        rc = pd.Series(res_c.daily_returns).sort_index()
        rc.index = pd.to_datetime(rc.index)
        rc_15 = _apply_extra_cost_stress(res_c, extra_mult=0.5)
        core_runs[c_name] = (bt_c, res_c, rc, rc_15)
        print(f"Core [{c_name}] full CAGR={res_c.cagr_pct:.2f}% SR={res_c.sharpe_ratio:.2f} MDD={res_c.max_drawdown_pct:.2f}%", flush=True)

    # 2. Run Satellite configurations (isolating weight cap vs eff_k=26 floor vs vol cap vs exit policy)
    vol_caps_25 = {"BULL_LOW_VOL": 0.28, "BULL_HIGH_VOL": 0.25, "SIDEWAYS_LOW_VOL": 0.24, "SIDEWAYS_HIGH_VOL": 0.17, "BEAR_LOW_VOL": 0.13, "BEAR_HIGH_VOL": 0.11, "DEFAULT": 0.22}
    vol_caps_35 = {"BULL_LOW_VOL": 0.38, "BULL_HIGH_VOL": 0.32, "SIDEWAYS_LOW_VOL": 0.30, "SIDEWAYS_HIGH_VOL": 0.21, "BEAR_LOW_VOL": 0.15, "BEAR_HIGH_VOL": 0.12, "DEFAULT": 0.30}
    sat_specs: List[Tuple[str, Dict[str, Any], Dict[str, Any]]] = [
        ("SAT_BASE_W05_K26_ENG", dict(max_stock_weight=0.05, max_sector_weight=0.25, top_k=20, allow_concentrated_k=False, target_volatility=0.12), {"mode": "baseline"}),
        ("SAT_W10_K26_FLOOR_TEST", dict(max_stock_weight=0.10, max_sector_weight=0.35, top_k=12, allow_concentrated_k=False, target_volatility=0.12), {"mode": "baseline"}),
        ("SAT_W10_K26_V35_ENG", dict(max_stock_weight=0.10, max_sector_weight=0.35, top_k=12, allow_concentrated_k=False, target_volatility=0.35, regime_vol_caps=vol_caps_35), {"mode": "baseline"}),
        ("SAT_W10_K12_V25_ENG", dict(max_stock_weight=0.10, max_sector_weight=0.35, top_k=12, allow_concentrated_k=True, target_volatility=0.25, regime_vol_caps=vol_caps_25), {"mode": "baseline"}),
        ("SAT_W12_K10_V25_ENG", dict(max_stock_weight=0.12, max_sector_weight=0.40, top_k=10, allow_concentrated_k=True, target_volatility=0.25, regime_vol_caps=vol_caps_25), {"mode": "baseline"}),
        ("SAT_W12_K10_V35_ENG", dict(max_stock_weight=0.12, max_sector_weight=0.40, top_k=10, allow_concentrated_k=True, target_volatility=0.35, regime_vol_caps=vol_caps_35), {"mode": "baseline"}),
        ("SAT_W12_K10_V35_ATR30", dict(max_stock_weight=0.12, max_sector_weight=0.40, top_k=10, allow_concentrated_k=True, target_volatility=0.35, regime_vol_caps=vol_caps_35), {"stop_loss_pct": 0.085, "trailing_stop_pct": 0.0, "atr_mult": 3.0, "breakeven_arm_pct": 0.08}),
        ("SAT_W12_K10_V35_PARTIAL_ATR35", dict(max_stock_weight=0.12, max_sector_weight=0.40, top_k=10, allow_concentrated_k=True, target_volatility=0.35, regime_vol_caps=vol_caps_35), {"stop_loss_pct": 0.085, "trailing_stop_pct": 0.0, "partial_tp_pct": 0.14, "partial_tp_frac": 0.25, "atr_mult": 3.5, "breakeven_arm_pct": 0.08}),
        ("SAT_W12_K10_V35_FIXED_TP14", dict(max_stock_weight=0.12, max_sector_weight=0.40, top_k=10, allow_concentrated_k=True, target_volatility=0.35, regime_vol_caps=vol_caps_35), {"stop_loss_pct": 0.06, "trailing_stop_pct": 0.0, "fixed_tp_pct": 0.14}),
    ]

    shared_cache: Dict[str, Any] = {}
    sat_results: Dict[str, Dict[str, Any]] = {}
    sat_summaries: List[Dict[str, Any]] = []
    for s_lbl, s_kw, ex_kw in sat_specs:
        bt_s = ResearchStockBacktester(pipeline=pipe, start_date=SAT_START_FULL, end_date=SAT_END, markets=MARKETS_5, base_currency="KRW", rebalance_freq_days=10, shared_cache=shared_cache, **s_kw)
        bt_s._panel = panel
        rs = _run_stock_backtest_with_exit_policy(bt_s, atr_cache, ex_kw)
        rs["_net_15"] = _apply_stock_cost_stress(rs["_net_ret"], rs["_fbps_s"], 0.5)
        sat_results[s_lbl] = rs
        m = rs["metrics"]
        sat_summaries.append({
            "label": s_lbl,
            "max_stock_cap_cfg": s_kw["max_stock_weight"],
            "effective_total_cap_at_25pct_sat": round(0.25 * s_kw["max_stock_weight"] * 100.0, 2),
            "max_obs_stock_w": rs["max_obs_stock_w"],
            "max_obs_sector_w": rs["max_obs_sector_w"],
            "avg_holdings": rs["avg_holdings"],
            "avg_gross_exposure": rs["avg_gross_exposure"],
            "turnover_ann": rs["turnover_ann"],
            "total_friction_bps": rs["total_friction_bps"],
            "metrics": m,
            "stress_1_5x_cost": rs["stress_1_5x_cost"],
        })
        print(f"Sat [{s_lbl:31s}] CAGR {m['cagr_pct']:6.2f}% | Vol {m['ann_vol_pct']:5.2f}% | SR {m['sharpe']:4.2f} | MDD {m['mdd_pct']:6.2f}% | Hold {rs['avg_holdings']:4.1f} | MaxW {rs['max_obs_stock_w']*100:5.2f}% | Turn {rs['turnover_ann']:5.2f}x", flush=True)

    # 3. Barbell combinations against KRW_TR_DYNLEV (union-aligned 2000-03-02 ~ 2026-08-31, ZERO dropped days!)
    bt_core, res_core, core_ret, core_15 = core_runs["KRW_TR_DYNLEV"]
    aa_15, aa_fbps = _build_aa_static_returns(bt_core, cost_mult=1.5)
    idx_al, core_al_s, _ = _align_equity_returns_union(core_ret, sat_results["SAT_BASE_W05_K26_ENG"]["_net_ret"])
    _, core_15_al, _ = _align_equity_returns_union(core_15, sat_results["SAT_BASE_W05_K26_ENG"]["_net_15"])
    core_al_m = _series_metrics(core_al_s)
    # Align AA_STATIC on the same union calendar
    _, aa_15_al, _ = _align_equity_returns_union(aa_15, sat_results["SAT_BASE_W05_K26_ENG"]["_net_15"])
    print(f"Union-aligned Core [{idx_al[0].date()} ~ {idx_al[-1].date()}, {len(idx_al)} bars]: CAGR={core_al_m['cagr_pct']:.2f}% SR={core_al_m['sharpe']:.2f} MDD={core_al_m['mdd_pct']:.2f}%", flush=True)

    barbell_rows: List[Dict[str, Any]] = []
    # 75/25 direct comparison including SAT_W10_K26_FLOOR_TEST and vol-matched SAT_W10_K26_V35_ENG,
    # plus ratio sweep on SAT_W12_K10_V35_ENG.
    combos = []
    for s_lbl in (
        "SAT_BASE_W05_K26_ENG",
        "SAT_W10_K26_FLOOR_TEST",
        "SAT_W10_K26_V35_ENG",
        "SAT_W10_K12_V25_ENG",
        "SAT_W12_K10_V25_ENG",
        "SAT_W12_K10_V35_ENG",
        "SAT_W12_K10_V35_ATR30",
        "SAT_W12_K10_V35_PARTIAL_ATR35",
    ):
        combos.append((s_lbl, 0.75, 0.25))
    for w_s in (0.15, 0.20, 0.30, 0.40, 0.50):
        combos.append(("SAT_W12_K10_V35_ENG", round(1.0 - w_s, 2), round(w_s, 2)))

    for s_lbl, wc, ws in combos:
        sat_r = sat_results[s_lbl]["_net_ret"]
        sat_15 = sat_results[s_lbl]["_net_15"]
        bb = _combine_barbell(core_ret, sat_r, wc, ws, rebal_freq_days=63, rebal_cost_bps=15.0)
        bb15 = _combine_barbell(core_15, sat_15, wc, ws, rebal_freq_days=63, rebal_cost_bps=22.5)
        m_bb = _series_metrics(bb["ret"])
        m_bb15 = _series_metrics(bb15["ret"])
        # Survivorship-bias haircut sensitivity on Satellite (-2%p/yr and -4%p/yr)
        bb_hc2 = _series_metrics(_combine_barbell(core_ret, _apply_annual_haircut(sat_r, 2.0), wc, ws, 63, 15.0)["ret"])
        bb_hc4 = _series_metrics(_combine_barbell(core_ret, _apply_annual_haircut(sat_r, 4.0), wc, ws, 63, 15.0)["ret"])
        # Bootstrap Sharpe diff vs Core-only (1.5x cost) & vs AA_STATIC (1.5x cost)
        ci_core = _block_bootstrap_sharpe_diff_ci(bb15["ret"].loc[idx_al].to_numpy(), core_15_al.to_numpy(), rf_daily=0.02/252.0)
        ci_core["sharpe_core"] = ci_core.pop("sharpe_aa_static")
        c_aa = bb15["ret"].index.intersection(aa_15_al.index)
        ci_aa = _block_bootstrap_sharpe_diff_ci(bb15["ret"].loc[c_aa].to_numpy(), aa_15_al.loc[c_aa].to_numpy(), rf_daily=0.02/252.0)
        barbell_rows.append({
            "core": "KRW_TR_DYNLEV",
            "satellite": s_lbl,
            "weights": f"{int(wc*100)}/{int(ws*100)}",
            "eff_max_stock_pct_of_total": round(ws * sat_results[s_lbl]["max_obs_stock_w"] * 100.0, 2),
            "metrics": m_bb,
            "stress_1_5x_cost": {"cagr_pct": m_bb15["cagr_pct"], "sharpe": m_bb15["sharpe"], "mdd_pct": m_bb15["mdd_pct"]},
            "survivorship_haircut_2pct_yr": {"cagr_pct": bb_hc2["cagr_pct"], "sharpe": bb_hc2["sharpe"], "mdd_pct": bb_hc2["mdd_pct"]},
            "survivorship_haircut_4pct_yr": {"cagr_pct": bb_hc4["cagr_pct"], "sharpe": bb_hc4["sharpe"], "mdd_pct": bb_hc4["mdd_pct"]},
            "rebal_friction_bps": bb["rebal_friction_bps"],
            "correlations": {"full": bb["corr_full"], "2008": bb["corr_2008"], "2020_q1": bb["corr_2020_q1"], "2022": bb["corr_2022"]},
            "boot_1_5x_vs_core": ci_core,
            "boot_1_5x_vs_aa_static": ci_aa,
        })
        print(f"Barbell {int(wc*100)}/{int(ws*100)} [{s_lbl:31s}] CAGR {m_bb['cagr_pct']:5.2f}% (HC-2% {bb_hc2['cagr_pct']:5.2f}%, HC-4% {bb_hc4['cagr_pct']:5.2f}%) | Vol {m_bb['ann_vol_pct']:5.2f}% | SR {m_bb['sharpe']:4.2f} | MDD {m_bb['mdd_pct']:6.2f}% | Corr {bb['corr_full']:.2f} | p_vs_Core {ci_core['prob_diff_gt_0']:.3f} | p_vs_AA {ci_aa['prob_diff_gt_0']:.3f}", flush=True)

    payload = {
        "experiment": "EXP2_CORE_75_CONCENTRATED_SATELLITE_25_BARBELL",
        "aligned_period": f"{idx_al[0].date()} ~ {idx_al[-1].date()} ({len(idx_al)} union bars, 0 dropped days)",
        "sanitization_report": getattr(panel, "_sanitization_report", {}),
        "survivorship_warning": f"Satellite uses {len(panel.price_tensor)} cached real stocks; {len(MISSING_US_DELISTED_PARQUETS)} US bankrupt/delisted parquets missing ({MISSING_US_DELISTED_PARQUETS}) plus KOSPI 003550 skipped (starts 2004-11-05). Haircut scenarios (-2%p/yr, -4%p/yr) MUST be inspected before judging alpha.",
        "core_only_aligned_krw_tr_dynlev": core_al_m,
        "core_only_aligned_1_5x_cost": _series_metrics(core_15_al),
        "code_finding": "HistoricalStockUniverseBacktester.allocate_portfolio() L2797 & intra-redeploy L3894 hard-floor eff_k = max(top_k, 26), preventing concentration below 26 stocks unless overridden.",
        "satellite_summary": sat_summaries,
        "barbell_results": barbell_rows,
    }
    out = BENCH_DIR / "return_ceiling_boost_exp2.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


def _clone_panel_without_symbols(panel: MultiStockPanel, drop_syms: List[str]) -> MultiStockPanel:
    """Return an in-memory MultiStockPanel excluding drop_syms (original panel and parquets untouched)."""
    drop_set = set(drop_syms)
    keep_syms = [s for s in panel.symbols if s not in drop_set]
    adv_cols = [c for c in panel.adv_matrix.columns if c not in drop_set]
    return MultiStockPanel(
        dates=panel.dates,
        symbols=keep_syms,
        price_tensor={k: v for k, v in panel.price_tensor.items() if k not in drop_set},
        adv_matrix=panel.adv_matrix.loc[:, adv_cols].copy(),
        sector_map={k: v for k, v in panel.sector_map.items() if k not in drop_set},
        market_map={k: v for k, v in panel.market_map.items() if k not in drop_set},
        fundamentals_panel={k: v for k, v in panel.fundamentals_panel.items() if k not in drop_set},
        delisting_registry={k: v for k, v in panel.delisting_registry.items() if k not in drop_set},
        currency_map={k: v for k, v in panel.currency_map.items() if k not in drop_set},
        fx_matrix=panel.fx_matrix,
    )


def _clone_panel_backadjust_symbol(
    panel: MultiStockPanel,
    sym: str,
    ex_dates: List[str],
) -> Tuple[MultiStockPanel, List[Dict[str, Any]]]:
    """
    In-memory split/ex-date ratio back-adjustment for a single symbol (parquet untouched).
    Multiplies OHLC strictly before each ex-date by close[ex_date] / close[prev_valid_date]
    and divides volume by the same ratio so notional turnover (ADV) stays invariant.
    """
    if sym not in panel.price_tensor:
        raise KeyError(f"Symbol {sym} not found in panel")
    df_adj = panel.price_tensor[sym].copy()
    audit: List[Dict[str, Any]] = []
    for dt_str in sorted(ex_dates, reverse=True):
        ex_ts = pd.Timestamp(dt_str)
        if ex_ts not in df_adj.index:
            raise KeyError(f"{sym} missing ex-date {dt_str}")
        c_s = pd.to_numeric(df_adj["close"], errors="coerce")
        prior_valid = c_s.loc[(c_s.index < ex_ts) & (c_s > 0.0)].dropna()
        c_ex = float(c_s.loc[ex_ts])
        if prior_valid.empty or not (math.isfinite(c_ex) and c_ex > 0.0):
            raise ValueError(f"Invalid prices around {sym} {dt_str}")
        prev_ts = prior_valid.index[-1]
        c_prev = float(prior_valid.iloc[-1])
        ratio = c_ex / c_prev
        mask_pre = df_adj.index < ex_ts
        for col in ("open", "high", "low", "close"):
            if col in df_adj.columns:
                df_adj.loc[mask_pre, col] = pd.to_numeric(df_adj.loc[mask_pre, col], errors="coerce") * ratio
        if "volume" in df_adj.columns:
            df_adj.loc[mask_pre, "volume"] = pd.to_numeric(df_adj.loc[mask_pre, "volume"], errors="coerce") / ratio
        audit.append({
            "symbol": sym,
            "ex_date": str(ex_ts.date()),
            "prev_date": str(prev_ts.date()),
            "close_prev_before_adj": round(c_prev, 4),
            "close_ex": round(c_ex, 4),
            "ratio_applied_pre_ex": round(ratio, 6),
        })
    new_pt = dict(panel.price_tensor)
    new_pt[sym] = df_adj
    cloned = MultiStockPanel(
        dates=panel.dates,
        symbols=list(panel.symbols),
        price_tensor=new_pt,
        adv_matrix=panel.adv_matrix,
        sector_map=dict(panel.sector_map),
        market_map=dict(panel.market_map),
        fundamentals_panel=dict(panel.fundamentals_panel),
        delisting_registry=dict(panel.delisting_registry),
        currency_map=dict(panel.currency_map),
        fx_matrix=panel.fx_matrix,
    )
    return cloned, list(reversed(audit))


def run_exp2_sensitivity(pipe: HistoricalStockUniversePipeline, panel: MultiStockPanel) -> Dict[str, Any]:
    """
    Leave-one-symbol-out (LOSO) sensitivity on top KR winners (009150, 086520, 028300)
    and KOSDAQ_095660 split-gap sensitivity (exclude & in-memory ratio back-adjust) across
    Exp 2's key 75/25 barbell satellites and Exp 1's SAT_W12_K10 TP-removal comparison.
    """
    print("\n=== EXPERIMENT 2 SENSITIVITY: Top KR Winner LOSO & KOSDAQ_095660 Split-Gap Audit ===", flush=True)
    cfgs = _load_verified_core_configs()
    bt_core = _build_core_backtester(cfgs["KRW_TR_DYNLEV"])
    res_core = bt_core.run_simulation()
    core_ret = pd.Series(res_core.daily_returns).sort_index()
    core_ret.index = pd.to_datetime(core_ret.index)
    core_15 = _apply_extra_cost_stress(res_core, extra_mult=0.5)

    vol_caps_35 = {"BULL_LOW_VOL": 0.38, "BULL_HIGH_VOL": 0.32, "SIDEWAYS_LOW_VOL": 0.30, "SIDEWAYS_HIGH_VOL": 0.21, "BEAR_LOW_VOL": 0.15, "BEAR_HIGH_VOL": 0.12, "DEFAULT": 0.30}
    vol_caps_exp1_sat = {"BULL_LOW_VOL": 0.35, "BULL_HIGH_VOL": 0.30, "SIDEWAYS_LOW_VOL": 0.28, "SIDEWAYS_HIGH_VOL": 0.20, "BEAR_LOW_VOL": 0.14, "BEAR_HIGH_VOL": 0.12, "DEFAULT": 0.28}
    sat_specs = [
        ("SAT_W10_K26_FLOOR_TEST", dict(max_stock_weight=0.10, max_sector_weight=0.35, top_k=12, allow_concentrated_k=False, target_volatility=0.12)),
        ("SAT_W10_K26_V35_ENG", dict(max_stock_weight=0.10, max_sector_weight=0.35, top_k=12, allow_concentrated_k=False, target_volatility=0.35, regime_vol_caps=vol_caps_35)),
        ("SAT_W12_K10_V35_ENG", dict(max_stock_weight=0.12, max_sector_weight=0.40, top_k=10, allow_concentrated_k=True, target_volatility=0.35, regime_vol_caps=vol_caps_35)),
    ]

    scenarios: List[Tuple[str, MultiStockPanel, Dict[str, Any]]] = [
        ("FULL_89", panel, {"type": "control", "dropped": [], "adjusted": []}),
        ("DROP_009150", _clone_panel_without_symbols(panel, ["009150"]), {"type": "loso", "dropped": ["009150"], "adjusted": []}),
        ("DROP_086520", _clone_panel_without_symbols(panel, ["086520"]), {"type": "loso", "dropped": ["086520"], "adjusted": []}),
        ("DROP_028300", _clone_panel_without_symbols(panel, ["028300"]), {"type": "loso", "dropped": ["028300"], "adjusted": []}),
        ("DROP_TOP3_KR", _clone_panel_without_symbols(panel, ["009150", "086520", "028300"]), {"type": "loso_joint", "dropped": ["009150", "086520", "028300"], "adjusted": []}),
        ("DROP_095660", _clone_panel_without_symbols(panel, ["095660"]), {"type": "split_gap_drop", "dropped": ["095660"], "adjusted": []}),
    ]
    p_adj_nov, audit_nov = _clone_panel_backadjust_symbol(panel, "095660", ["2007-11-09"])
    scenarios.append(("ADJ_095660_20071109", p_adj_nov, {"type": "split_gap_backadj", "dropped": [], "adjusted": audit_nov}))
    p_adj_both, audit_both = _clone_panel_backadjust_symbol(panel, "095660", ["2007-07-02", "2007-11-09"])
    scenarios.append(("ADJ_095660_BOTH_2007", p_adj_both, {"type": "split_gap_backadj", "dropped": [], "adjusted": audit_both}))

    sat_loso_rows: List[Dict[str, Any]] = []
    exp1_tp_loso_rows: List[Dict[str, Any]] = []
    paired_full_bb15: Dict[str, pd.Series] = {}

    for sc_name, sc_panel, sc_meta in scenarios:
        # Fresh cache per altered panel so regime/SMA200/alpha scores NEVER leak across symbol sets!
        sc_cache: Dict[str, Any] = {}
        sc_atr = _compute_atr14_cache(sc_panel)
        print(f"\n--- Scenario [{sc_name}] (n_syms={len(sc_panel.price_tensor)}) ---", flush=True)
        for s_lbl, s_kw in sat_specs:
            bt_s = ResearchStockBacktester(
                pipeline=pipe, start_date=SAT_START_FULL, end_date=SAT_END,
                markets=MARKETS_5, base_currency="KRW", rebalance_freq_days=10,
                shared_cache=sc_cache, **s_kw,
            )
            bt_s._panel = sc_panel
            rs = _run_stock_backtest_with_exit_policy(bt_s, sc_atr, {"mode": "baseline"})
            sat_r = rs["_net_ret"]
            sat_15 = _apply_stock_cost_stress(sat_r, rs["_fbps_s"], 0.5)
            bb = _combine_barbell(core_ret, sat_r, 0.75, 0.25, rebal_freq_days=63, rebal_cost_bps=15.0)
            bb15 = _combine_barbell(core_15, sat_15, 0.75, 0.25, rebal_freq_days=63, rebal_cost_bps=22.5)
            if sc_name == "FULL_89":
                paired_full_bb15[s_lbl] = bb15["ret"]
            m_sat = rs["metrics"]
            m_bb = _series_metrics(bb["ret"])
            m_bb15 = _series_metrics(bb15["ret"])
            row = {
                "scenario": sc_name,
                "meta": sc_meta,
                "satellite": s_lbl,
                "n_symbols": len(sc_panel.price_tensor),
                "avg_holdings": rs["avg_holdings"],
                "max_obs_stock_w": rs["max_obs_stock_w"],
                "sat_standalone": {
                    "cagr_pct": m_sat["cagr_pct"],
                    "ann_vol_pct": m_sat["ann_vol_pct"],
                    "sharpe": m_sat["sharpe"],
                    "mdd_pct": m_sat["mdd_pct"],
                    "stress_1_5x_cagr_pct": rs["stress_1_5x_cost"]["cagr_pct"],
                    "stress_1_5x_sharpe": rs["stress_1_5x_cost"]["sharpe"],
                    "since_2007": m_sat["since_2007"],
                    "since_2015": m_sat["since_2015"],
                    "gfc_2008": m_sat["gfc_2008"],
                    "hike_2022": m_sat["hike_2022"],
                    "rebound_2023": m_sat["rebound_2023"],
                    "top5_winners": rs["trade_stats"]["top5_winners"],
                },
                "barbell_75_25": {
                    "cagr_pct": m_bb["cagr_pct"],
                    "ann_vol_pct": m_bb["ann_vol_pct"],
                    "sharpe": m_bb["sharpe"],
                    "mdd_pct": m_bb["mdd_pct"],
                    "stress_1_5x_cagr_pct": m_bb15["cagr_pct"],
                    "stress_1_5x_sharpe": m_bb15["sharpe"],
                    "corr_full": bb["corr_full"],
                    "since_2007": m_bb["since_2007"],
                    "since_2015": m_bb["since_2015"],
                },
            }
            sat_loso_rows.append(row)
            print(
                f"  {s_lbl:23s} | Sat {m_sat['cagr_pct']:5.2f}% / SR {m_sat['sharpe']:4.2f} / MDD {m_sat['mdd_pct']:6.2f}% "
                f"| BB75/25 {m_bb['cagr_pct']:5.2f}% / SR {m_bb['sharpe']:4.2f} / MDD {m_bb['mdd_pct']:6.2f}% (1.5x {m_bb15['cagr_pct']:5.2f}%)",
                flush=True,
            )

        # Check Exp 1 SAT_W12_K10 TP removal robustness on key sensitivity scenarios
        if sc_name in ("FULL_89", "DROP_TOP3_KR", "DROP_095660", "ADJ_095660_BOTH_2007"):
            exp1_policies = [
                ("C_FIXED_TP15_SL085", {"stop_loss_pct": 0.085, "trailing_stop_pct": 0.0, "fixed_tp_pct": 0.15}),
                ("D_ENGINE_BASE_NO_TP_TR25", {"mode": "baseline"}),
                ("I_NO_TP_SL085_ONLY", {"stop_loss_pct": 0.085, "trailing_stop_pct": 0.0}),
            ]
            ref_c15: Optional[pd.Series] = None
            for p_lbl, p_kw in exp1_policies:
                bt_e1 = ResearchStockBacktester(
                    pipeline=pipe, start_date=SAT_START_FULL, end_date=SAT_END,
                    markets=MARKETS_5, base_currency="KRW", target_volatility=0.12,
                    max_stock_weight=0.12, max_sector_weight=0.40, top_k=10,
                    allow_concentrated_k=True, rebalance_freq_days=10,
                    regime_vol_caps=vol_caps_exp1_sat, shared_cache=sc_cache,
                )
                bt_e1._panel = sc_panel
                re1 = _run_stock_backtest_with_exit_policy(bt_e1, sc_atr, p_kw)
                s15 = _apply_stock_cost_stress(re1["_net_ret"], re1["_fbps_s"], 0.5)
                boot_vs_c = None
                if p_lbl == "C_FIXED_TP15_SL085":
                    ref_c15 = s15
                elif ref_c15 is not None:
                    ci = _block_bootstrap_sharpe_diff_ci(s15.to_numpy(), ref_c15.to_numpy(), rf_daily=0.02 / 252.0)
                    ci["sharpe_ref_tp15_sl085"] = ci.pop("sharpe_aa_static")
                    boot_vs_c = ci
                me1 = re1["metrics"]
                exp1_tp_loso_rows.append({
                    "scenario": sc_name,
                    "policy": p_lbl,
                    "cagr_pct": me1["cagr_pct"],
                    "ann_vol_pct": me1["ann_vol_pct"],
                    "sharpe": me1["sharpe"],
                    "mdd_pct": me1["mdd_pct"],
                    "stress_1_5x_cagr_pct": re1["stress_1_5x_cost"]["cagr_pct"],
                    "stress_1_5x_sharpe": re1["stress_1_5x_cost"]["sharpe"],
                    "boot_1_5x_vs_c_tp15_sl085": boot_vs_c,
                })
                p_str = f"p={boot_vs_c['prob_diff_gt_0']:.3f} dSR={boot_vs_c['sharpe_diff_point']:+.4f}" if boot_vs_c else "ref"
                print(f"  [Exp1 SAT_W12_K10] {p_lbl:26s} | CAGR {me1['cagr_pct']:5.2f}% / SR {me1['sharpe']:4.2f} / MDD {me1['mdd_pct']:6.2f}% | vs C: {p_str}", flush=True)

    # Direct paired bootstrap on FULL_89 75/25 barbells: W10_K26 variants vs SAT_W12_K10_V35_ENG
    paired_bb_cmp: Dict[str, Any] = {}
    ref_v35 = paired_full_bb15["SAT_W12_K10_V35_ENG"]
    for cand_lbl in ("SAT_W10_K26_FLOOR_TEST", "SAT_W10_K26_V35_ENG"):
        cand_s = paired_full_bb15[cand_lbl]
        c_idx = cand_s.index.intersection(ref_v35.index)
        ci = _block_bootstrap_sharpe_diff_ci(cand_s.loc[c_idx].to_numpy(), ref_v35.loc[c_idx].to_numpy(), rf_daily=0.02 / 252.0)
        ci["sharpe_ref_sat_w12_k10_v35"] = ci.pop("sharpe_aa_static")
        paired_bb_cmp[f"{cand_lbl}_vs_SAT_W12_K10_V35_ENG"] = ci
        print(f"Paired 1.5x BB 75/25 [{cand_lbl} vs SAT_W12_K10_V35_ENG]: dSR={ci['sharpe_diff_point']:+.4f} CI=[{ci['ci_95_low']:+.4f}, {ci['ci_95_high']:+.4f}] p={ci['prob_diff_gt_0']:.3f}", flush=True)

    # Compute delta summaries vs FULL_89
    full_map = {r["satellite"]: r for r in sat_loso_rows if r["scenario"] == "FULL_89"}
    for r in sat_loso_rows:
        base = full_map[r["satellite"]]
        r["delta_vs_full_89"] = {
            "sat_cagr_pp": round(r["sat_standalone"]["cagr_pct"] - base["sat_standalone"]["cagr_pct"], 2),
            "sat_sharpe": round(r["sat_standalone"]["sharpe"] - base["sat_standalone"]["sharpe"], 2),
            "sat_mdd_pp": round(r["sat_standalone"]["mdd_pct"] - base["sat_standalone"]["mdd_pct"], 2),
            "bb75_25_cagr_pp": round(r["barbell_75_25"]["cagr_pct"] - base["barbell_75_25"]["cagr_pct"], 2),
            "bb75_25_sharpe": round(r["barbell_75_25"]["sharpe"] - base["barbell_75_25"]["sharpe"], 2),
        }

    payload = {
        "experiment": "EXP2_SENSITIVITY_LOSO_AND_095660_SPLIT_GAP",
        "sanitization_report": getattr(panel, "_sanitization_report", {}),
        "survivorship_warning": f"{len(MISSING_US_DELISTED_PARQUETS)} US bankrupt/delisted parquets missing ({MISSING_US_DELISTED_PARQUETS}) plus KOSPI 003550 skipped (starts 2004-11-05).",
        "paired_barbell_75_25_1_5x_vs_v35": paired_bb_cmp,
        "satellite_and_barbell_sensitivity": sat_loso_rows,
        "exp1_sat_w12_k10_tp_removal_sensitivity": exp1_tp_loso_rows,
    }
    out = BENCH_DIR / "return_ceiling_boost_exp2_sensitivity.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


# ---------------------------------------------------------------------------
# Experiment 3A: use_ranking_objective=True Walk-Forward A/B
# ---------------------------------------------------------------------------

def _build_ml_panel_features(panel: MultiStockPanel, horizon_steps: int = 4, sample_step: int = 5) -> Tuple[pd.DataFrame, List[pd.Timestamp]]:
    """
    Build strictly causal cross-sectional ML features on the sanitized real cached stocks
    aligned onto a SINGLE SHARED US+KR trading calendar (fixing prior per-symbol iloc[::5]
    bug that shattered ~1,000 dates into 5,097 fragmented dates with median n=7 and split
    US vs KR stocks into separate ranker groups!).

    Target: forward `horizon_steps * sample_step` (~20 shared trading days) FX-adjusted KRW
    volatility-normalized Sharpe return, measured strictly from `sample_dates[k]` to
    `sample_dates[k + horizon_steps]` (exact non-overlapping cadence when stepped by horizon_steps!).
    """
    # 1. Build a single shared trading grid: dates where >= 50% of currently known symbols traded
    sym_date_sets = {
        sym: df.index[pd.to_numeric(df["close"], errors="coerce") > 0.0]
        for sym, df in panel.price_tensor.items()
        if df is not None and len(df) >= 280 and "close" in df.columns
    }
    all_sym_list = sorted(sym_date_sets.keys())
    date_counts: Dict[pd.Timestamp, int] = {}
    first_seen: List[pd.Timestamp] = []
    for sym in all_sym_list:
        idx_s = sym_date_sets[sym]
        if len(idx_s) == 0:
            continue
        first_seen.append(pd.Timestamp(idx_s[0]))
        for d in idx_s:
            ts = pd.Timestamp(d)
            date_counts[ts] = date_counts.get(ts, 0) + 1
    first_seen_arr = np.sort(np.array(first_seen, dtype="datetime64[ns]"))
    shared_dates: List[pd.Timestamp] = []
    for d in sorted(date_counts.keys()):
        if d < pd.Timestamp(SAT_START_FULL) or d > pd.Timestamp(SAT_END):
            continue
        n_active = int(np.searchsorted(first_seen_arr, np.datetime64(d), side="right"))
        if n_active >= 20 and date_counts[d] >= max(20, int(0.55 * n_active)):
            shared_dates.append(d)
    sample_dates = shared_dates[::sample_step]
    grid_df = pd.DataFrame({"date": pd.DatetimeIndex(sample_dates)})
    fwd_end_map = {
        sample_dates[k]: sample_dates[k + horizon_steps]
        for k in range(len(sample_dates) - horizon_steps)
    }
    horizon_days = horizon_steps * sample_step
    has_fx = bool(panel.fx_matrix is not None and not panel.fx_matrix.empty)

    rows = []
    for sym in all_sym_list:
        df = panel.price_tensor[sym]
        c = pd.to_numeric(df["close"], errors="coerce")
        c = c.mask(c <= 0.0, np.nan)
        if c.notna().sum() < 280:
            continue
        h = pd.to_numeric(df["high"], errors="coerce").mask(c.isna(), np.nan) if "high" in df.columns else c
        low = pd.to_numeric(df["low"], errors="coerce").mask(c.isna(), np.nan) if "low" in df.columns else c
        v = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0) if "volume" in df.columns else pd.Series(0.0, index=df.index)

        r1 = c.pct_change(fill_method=None)
        vol20 = r1.rolling(20, min_periods=15).std().replace(0.0, np.nan)
        vol60 = r1.rolling(60, min_periods=40).std().replace(0.0, np.nan)
        sma20 = c.rolling(20, min_periods=15).mean()
        sma60 = c.rolling(60, min_periods=40).mean()
        sma200 = c.rolling(200, min_periods=150).mean()
        high_252 = c.rolling(252, min_periods=120).max()
        low_252 = c.rolling(252, min_periods=120).min()
        tr = pd.concat([(h - low).abs(), (h - c.shift(1)).abs(), (low - c.shift(1)).abs()], axis=1).max(axis=1)
        atr14_pct = tr.rolling(14, min_periods=10).mean() / c
        delta = c.diff()
        gain = delta.clip(lower=0.0).rolling(14, min_periods=10).mean()
        loss = (-delta.clip(upper=0.0)).rolling(14, min_periods=10).mean().replace(0.0, np.nan)
        rsi14 = 100.0 - 100.0 / (1.0 + gain / loss)
        vol_ma20 = v.rolling(20, min_periods=10).mean().replace(0.0, np.nan)

        mkt = normalize_market(panel.market_map.get(sym, "SP500"))
        is_krx = 1 if mkt in ("KOSPI", "KOSDAQ") else 0

        feat_raw = pd.DataFrame({
            "date": pd.to_datetime(df.index),
            "symbol": sym,
            "is_krx": is_krx,
            "close_loc": c.to_numpy(dtype=np.float64),
            "ret_1d": r1.to_numpy(dtype=np.float64),
            "ret_5d": c.pct_change(5, fill_method=None).to_numpy(dtype=np.float64),
            "ret_10d": c.pct_change(10, fill_method=None).to_numpy(dtype=np.float64),
            "ret_20d": c.pct_change(20, fill_method=None).to_numpy(dtype=np.float64),
            "ret_60d": c.pct_change(60, fill_method=None).to_numpy(dtype=np.float64),
            "ret_120d": c.pct_change(120, fill_method=None).to_numpy(dtype=np.float64),
            "mom_12_1": (c.shift(21) / c.shift(252) - 1.0).to_numpy(dtype=np.float64),
            "vol_20d": vol20.to_numpy(dtype=np.float64),
            "vol_60d": vol60.to_numpy(dtype=np.float64),
            "vol_ratio": (vol20 / vol60).to_numpy(dtype=np.float64),
            "px_sma20": (c / sma20 - 1.0).to_numpy(dtype=np.float64),
            "px_sma60": (c / sma60 - 1.0).to_numpy(dtype=np.float64),
            "px_sma200": (c / sma200 - 1.0).to_numpy(dtype=np.float64),
            "dd_52w": (c / high_252 - 1.0).to_numpy(dtype=np.float64),
            "pos_52w": ((c - low_252) / (high_252 - low_252).replace(0.0, np.nan)).to_numpy(dtype=np.float64),
            "atr14_pct": atr14_pct.to_numpy(dtype=np.float64),
            "rsi14": rsi14.to_numpy(dtype=np.float64),
            "vol_surge": (v / vol_ma20).clip(0.0, 10.0).to_numpy(dtype=np.float64),
            "intraday_range": ((h - low) / c).to_numpy(dtype=np.float64),
            "skew_20d": r1.rolling(20, min_periods=15).skew().to_numpy(dtype=np.float64),
        }).dropna(subset=["close_loc"]).sort_values("date")

        # Strictly causal alignment onto the shared grid (latest valid bar <= grid date, max 4 calendar days stale)
        aligned = pd.merge_asof(grid_df, feat_raw, on="date", direction="backward", tolerance=pd.Timedelta(days=4))
        # Convert close to KRW on the shared grid so US & KR forward returns share identical currency
        if has_fx:
            fx_vals = np.array([
                _resolve_causal_fx_rate(panel, sym, pd.Timestamp(dt), base_currency="KRW", allow_same_day=True)
                for dt in aligned["date"]
            ], dtype=np.float64)
            aligned["close_krw"] = aligned["close_loc"].to_numpy(dtype=np.float64) * fx_vals
        else:
            aligned["close_krw"] = aligned["close_loc"].to_numpy(dtype=np.float64)
        aligned["fwd_ret"] = aligned["close_krw"].shift(-horizon_steps) / aligned["close_krw"] - 1.0
        aligned["fwd_end_date"] = aligned["date"].map(fwd_end_map)
        aligned["target"] = (
            aligned["fwd_ret"] / (aligned["vol_20d"] * math.sqrt(horizon_days))
        ).clip(-5.0 * math.sqrt(horizon_days), 5.0 * math.sqrt(horizon_days))
        aligned = aligned.dropna(subset=["target", "fwd_ret", "fwd_end_date", "mom_12_1", "px_sma200", "vol_20d"])
        aligned = aligned.drop(columns=["close_loc", "close_krw"])
        if not aligned.empty:
            rows.append(aligned)

    full = pd.concat(rows, ignore_index=True)
    full["date"] = pd.to_datetime(full["date"])
    full["fwd_end_date"] = pd.to_datetime(full["fwd_end_date"])
    full = full.sort_values(["date", "symbol"]).reset_index(drop=True)
    return full, sample_dates


def _cs_zscore(df: pd.DataFrame, col: str) -> pd.Series:
    g = df.groupby("date")[col]
    mu = g.transform("mean")
    sd = g.transform("std").replace(0.0, np.nan)
    return ((df[col] - mu) / sd).fillna(0.0)


def _ndcg_at_k(y_true: np.ndarray, y_pred: np.ndarray, k: int = 10) -> float:
    if len(y_true) < 2:
        return 0.0
    # Shift true returns to non-negative relevance via rank percentile [0..1]
    order_true = np.argsort(np.argsort(y_true))
    rel = order_true / max(1, len(y_true) - 1)
    pred_order = np.argsort(y_pred)[::-1][:k]
    ideal_order = np.argsort(rel)[::-1][:k]
    discounts = 1.0 / np.log2(np.arange(2, len(pred_order) + 2))
    dcg = float(np.sum((2.0 ** rel[pred_order] - 1.0) * discounts))
    idcg = float(np.sum((2.0 ** rel[ideal_order] - 1.0) * discounts))
    return (dcg / idcg) if idcg > 1e-12 else 0.0


def _evaluate_ml_predictions(pred_df: pd.DataFrame, score_col: str, horizon_steps: int = 4, top_k: int = 10) -> Dict[str, Any]:
    from scipy.stats import spearmanr

    ics, ndcgs, p10s, top_rets, bot_rets, all_rets, hit15 = [], [], [], [], [], [], []
    # Exact non-overlapping shared-grid rebalance dates (horizon_steps * sample_step = 20 trading days)
    unique_dates = sorted(pred_df["date"].unique())
    reb_dates = unique_dates[::horizon_steps]
    used_reb_dates: List[pd.Timestamp] = []
    port_gross, port_net, port_net_15, ew_rets = [], [], [], []
    prev_syms: set = set()
    prev_sym_krx: Dict[str, int] = {}

    for d in unique_dates:
        sub = pred_df[pred_df["date"] == d]
        if len(sub) < 20:
            continue
        yt = sub["fwd_ret"].to_numpy(dtype=np.float64)
        yp = sub[score_col].to_numpy(dtype=np.float64)
        if np.std(yp) > 1e-9 and np.std(yt) > 1e-9:
            ic, _ = spearmanr(yt, yp)
            if math.isfinite(ic):
                ics.append(float(ic))
        ndcgs.append(_ndcg_at_k(yt, yp, k=top_k))
        ord_p = np.argsort(yp)[::-1]
        top_idx = ord_p[:top_k]
        bot_idx = ord_p[-top_k:]
        q90_thr = np.quantile(yt, 0.90)
        p10s.append(float(np.mean(yt[top_idx] >= q90_thr)))
        top_rets.append(float(np.mean(yt[top_idx])))
        bot_rets.append(float(np.mean(yt[bot_idx])))
        all_rets.append(float(np.mean(yt)))
        hit15.append(float(np.mean(yt[top_idx] >= 0.15)))

    for d in reb_dates:
        sub = pred_df[pred_df["date"] == d]
        if len(sub) < 20:
            continue
        used_reb_dates.append(pd.Timestamp(d))
        sub_s = sub.sort_values(score_col, ascending=False).head(top_k)
        new_syms = set(sub_s["symbol"].tolist())
        sym_krx = dict(zip(sub_s["symbol"], sub_s["is_krx"]))
        g_ret = float(sub_s["fwd_ret"].mean())
        ew_r = float(sub["fwd_ret"].mean())
        # Realistic turnover cost: US 12 bps one-way, KR 28 bps sell (STT 18bps + 10bps) / 12 bps buy
        cost_1x = 0.0
        for s in prev_syms - new_syms:
            cost_1x += (1.0 / top_k) * (0.0028 if prev_sym_krx.get(s, 0) else 0.0012)
        for s in new_syms - prev_syms:
            cost_1x += (1.0 / top_k) * 0.0012
        port_gross.append(g_ret)
        port_net.append(g_ret - cost_1x)
        port_net_15.append(g_ret - 1.5 * cost_1x)
        ew_rets.append(ew_r)
        prev_syms = new_syms
        prev_sym_krx.update(sym_krx)

    # Exact calendar span (fixes fake 34-year compounding when dates are irregular!)
    if len(used_reb_dates) >= 2:
        last_end = pred_df.loc[pred_df["date"] == used_reb_dates[-1], "fwd_end_date"].max()
        span_days = max(30, int((pd.Timestamp(last_end) - used_reb_dates[0]).days))
        span_years = span_days / 365.25
        ppy = len(used_reb_dates) / span_years
    else:
        span_years = 1.0
        ppy = 12.6

    def _pstats(arr: List[float], periods_per_yr: float) -> Dict[str, Any]:
        a = np.asarray(arr, dtype=np.float64)
        if len(a) < 5:
            return {}
        n_y = len(a) / periods_per_yr
        eq = np.cumprod(1.0 + np.clip(a, -0.95, 5.0))
        cagr = (float(eq[-1]) ** (1.0 / n_y) - 1.0) * 100.0
        vol = float(np.std(a, ddof=1) * math.sqrt(periods_per_yr) * 100.0)
        sh = ((float(np.mean(a)) - 0.02 / periods_per_yr) / (float(np.std(a, ddof=1)) + 1e-12)) * math.sqrt(periods_per_yr)
        peak = np.maximum.accumulate(eq)
        mdd = float(np.min((eq - peak) / peak) * 100.0)
        return {"cagr_pct": round(cagr, 2), "ann_vol_pct": round(vol, 2), "sharpe": round(sh, 2), "mdd_pct": round(mdd, 2)}

    ic_arr = np.asarray(ics, dtype=np.float64)
    return {
        "n_eval_dates": len(ics),
        "n_reb_periods": len(used_reb_dates),
        "span_years": round(span_years, 2),
        "eff_periods_per_yr": round(ppy, 2),
        "rank_ic_mean": round(float(np.mean(ic_arr)), 4) if len(ic_arr) else 0.0,
        "icir": round(float(np.mean(ic_arr) / (np.std(ic_arr, ddof=1) + 1e-9)), 3) if len(ic_arr) > 1 else 0.0,
        "ndcg_at_10": round(float(np.mean(ndcgs)), 4) if ndcgs else 0.0,
        "precision_at_10_top_decile": round(float(np.mean(p10s)), 4) if p10s else 0.0,
        "top10_mean_20d_ret_pct": round(float(np.mean(top_rets) * 100.0), 3) if top_rets else 0.0,
        "bot10_mean_20d_ret_pct": round(float(np.mean(bot_rets) * 100.0), 3) if bot_rets else 0.0,
        "top_minus_bot_spread_pct": round(float((np.mean(top_rets) - np.mean(bot_rets)) * 100.0), 3) if top_rets else 0.0,
        "univ_mean_20d_ret_pct": round(float(np.mean(all_rets) * 100.0), 3) if all_rets else 0.0,
        "top10_hit_rate_ge_15pct": round(float(np.mean(hit15) * 100.0), 2) if hit15 else 0.0,
        "port_top10_gross": _pstats(port_gross, ppy),
        "port_top10_net_1x": _pstats(port_net, ppy),
        "port_top10_net_1_5x": _pstats(port_net_15, ppy),
        "port_equal_weight_univ": _pstats(ew_rets, ppy),
    }


def run_exp3a(panel: MultiStockPanel) -> Dict[str, Any]:
    print("\n=== EXPERIMENT 3A: ML use_ranking_objective=True Walk-Forward A/B (Shared US+KR Grid, FX-KRW) ===", flush=True)
    import xgboost as xgb
    import lightgbm as lgb
    import catboost as cb
    from sklearn.preprocessing import StandardScaler

    horizon_steps = 4
    sample_step = 5
    horizon = horizon_steps * sample_step
    df, sample_dates = _build_ml_panel_features(panel, horizon_steps=horizon_steps, sample_step=sample_step)
    feat_cols = [
        "ret_1d", "ret_5d", "ret_10d", "ret_20d", "ret_60d", "ret_120d", "mom_12_1",
        "vol_20d", "vol_60d", "vol_ratio", "px_sma20", "px_sma60", "px_sma200",
        "dd_52w", "pos_52w", "atr14_pct", "rsi14", "vol_surge", "intraday_range", "skew_20d",
    ]
    oos_sizes = df[(df["date"] >= "2006-01-01") & (df["date"] < "2026-01-01")].groupby("date")["symbol"].count()
    oos_krx = df[(df["date"] >= "2006-01-01") & (df["date"] < "2026-01-01")].groupby("date")["is_krx"].mean()
    print(
        f"Built shared-grid ML panel: {len(df)} rows, {df['symbol'].nunique()} syms, {df['date'].nunique()} dates "
        f"({df['date'].min().date()} ~ {df['date'].max().date()}) | OOS dates={len(oos_sizes)} "
        f"(size min={int(oos_sizes.min())}, med={float(oos_sizes.median()):.0f}, max={int(oos_sizes.max())}; "
        f"krx_frac med={float(oos_krx.median()):.2f})",
        flush=True,
    )
    assert float(oos_sizes.median()) >= 50.0, f"Cross-section too small (fragmentation bug!): {oos_sizes.median()}"

    # Expanding-window walk-forward folds: 2-year windows from 2006 to 2026 (10 strict OOS folds)
    fold_bounds = [(yr, yr + 2) for yr in range(2006, 2026, 2)]
    oos_frames: List[pd.DataFrame] = []
    lgb_buggy_fallback_count = 0
    lgb_buggy_error_sample = ""

    for yr_start, yr_end in fold_bounds:
        test_start = pd.Timestamp(f"{yr_start}-01-01")
        test_end = pd.Timestamp(f"{yr_end}-01-01")
        # Strict purge/embargo: require fwd_end_date < test_start so ZERO target information overlaps test window!
        tr = df[df["fwd_end_date"] < test_start].copy()
        te = df[(df["date"] >= test_start) & (df["date"] < test_end)].copy()
        if len(tr) < 1500 or len(te) < 200:
            continue
        assert tr["fwd_end_date"].max() < test_start, "Embargo violation detected!"
        tr = tr.sort_values(["date", "symbol"]).reset_index(drop=True)
        d_counts = tr.groupby("date")["symbol"].transform("count")
        tr = tr[d_counts >= 20].reset_index(drop=True)

        scaler = StandardScaler()
        X_tr_arr = np.nan_to_num(scaler.fit_transform(tr[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)), nan=0.0, posinf=0.0, neginf=0.0)
        X_te_arr = np.nan_to_num(scaler.transform(te[feat_cols].fillna(0.0).to_numpy(dtype=np.float64)), nan=0.0, posinf=0.0, neginf=0.0)
        X_tr = pd.DataFrame(X_tr_arr, columns=feat_cols)
        X_te = pd.DataFrame(X_te_arr, columns=feat_cols)
        y_tr = tr["target"].to_numpy(dtype=np.float64)
        tr_dates = tr["date"].to_numpy()
        tr_groups = pd.Series(tr_dates).groupby(tr_dates, sort=True).size().to_numpy()

        # Per-date integer relevance grades 0..4 (quintiles) for proper LTR
        y_grade = (
            tr.groupby("date")["target"]
            .transform(lambda s: pd.qcut(s.rank(method="first"), 5, labels=False))
            .astype(int)
            .to_numpy()
        )
        _, grp_ids = np.unique(tr_dates, return_inverse=True)

        # Consistent asymmetric sample weights matching prediction_model.py:2093 (recency + positive bonus)
        max_dt = tr["date"].max()
        age_d = (max_dt - tr["date"]).dt.days.clip(lower=0).to_numpy(dtype=np.float64)
        sw = np.where(y_tr > 0.05, 1.50, 1.0) * np.maximum(0.50, np.exp(-np.log(2.0) * age_d / 756.0))
        gw = pd.Series(sw).groupby(tr_dates, sort=True).mean().to_numpy()
        gw_row = np.repeat(gw, tr_groups)

        common_xgb = dict(n_estimators=120, max_depth=4, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8, random_state=42, n_jobs=4)
        common_lgb = dict(n_estimators=120, max_depth=4, num_leaves=15, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8, random_state=42, n_jobs=4, verbose=-1)
        common_cat = dict(iterations=150, depth=4, learning_rate=0.05, random_seed=42, thread_count=4, verbose=False)

        # 1. REG_DEFAULT (XGBRegressor + LGBMRegressor + CatBoostRegressor)
        m_xr = xgb.XGBRegressor(**common_xgb).fit(X_tr, y_tr, sample_weight=sw)
        m_lr = lgb.LGBMRegressor(**common_lgb).fit(X_tr, y_tr, sample_weight=sw)
        m_cr = cb.CatBoostRegressor(**common_cat).fit(X_tr, y_tr, sample_weight=sw)
        p_xr, p_lr, p_cr = m_xr.predict(X_te), m_lr.predict(X_te), m_cr.predict(X_te)

        # 2. RANK_CURRENT_SRC_BUGGY (exact src/ai/prediction_model.py:2295-2348 behavior)
        m_xk_bug = xgb.XGBRanker(**common_xgb, objective="rank:pairwise").fit(X_tr, y_tr, group=tr_groups, sample_weight=gw, verbose=False)
        p_xk_bug = m_xk_bug.predict(X_te)
        try:
            m_lk_bug = lgb.LGBMRanker(**common_lgb, objective="lambdarank").fit(X_tr, y_tr, group=tr_groups)
            p_lk_bug = m_lk_bug.predict(X_te)
        except Exception as exc:
            lgb_buggy_fallback_count += 1
            if not lgb_buggy_error_sample:
                lgb_buggy_error_sample = f"{type(exc).__name__}: {str(exc).splitlines()[0]}"
            p_lk_bug = p_lr  # silent fallback to LGBMRegressor!

        # 3. RANK_FIXED_GRADED (proper integer relevance grades 0..4 + consistent weights + CatBoostRanker YetiRank)
        m_xk_fix = xgb.XGBRanker(**common_xgb, objective="rank:ndcg").fit(X_tr, y_grade, group=tr_groups, sample_weight=gw, verbose=False)
        m_lk_fix = lgb.LGBMRanker(**common_lgb, objective="lambdarank").fit(X_tr, y_grade, group=tr_groups, sample_weight=sw)
        m_ck_fix = cb.CatBoostRanker(iterations=150, depth=4, learning_rate=0.05, loss_function="YetiRank", random_seed=42, thread_count=4, verbose=False)
        m_ck_fix.fit(cb.Pool(X_tr, y_grade, group_id=grp_ids, group_weight=gw_row))
        p_xk_fix, p_lk_fix, p_ck_fix = m_xk_fix.predict(X_te), m_lk_fix.predict(X_te), m_ck_fix.predict(X_te)

        te_out = te[["date", "fwd_end_date", "symbol", "is_krx", "fwd_ret", "target"]].copy()
        te_out["p_xr"] = p_xr
        te_out["p_lr"] = p_lr
        te_out["p_cr"] = p_cr
        te_out["p_xk_bug"] = p_xk_bug
        te_out["p_lk_bug"] = p_lk_bug
        te_out["p_xk_fix"] = p_xk_fix
        te_out["p_lk_fix"] = p_lk_fix
        te_out["p_ck_fix"] = p_ck_fix
        te_out["reg_raw_blend"] = (p_xr + p_lr + p_cr) / 3.0
        te_out["buggy_raw_blend"] = (p_xk_bug + p_lk_bug + p_cr) / 3.0
        oos_frames.append(te_out)
        print(f"  Fold {yr_start}-{yr_end}: tr={len(tr)}, te={len(te)}, lgb_bug_fallbacks={lgb_buggy_fallback_count}", flush=True)

    oos = pd.concat(oos_frames, ignore_index=True)
    for col in ("p_xr", "p_lr", "p_cr", "p_xk_bug", "p_xk_fix", "p_lk_fix", "p_ck_fix"):
        oos[f"z_{col}"] = _cs_zscore(oos, col)
    oos["reg_csz_blend"] = (oos["z_p_xr"] + oos["z_p_lr"] + oos["z_p_cr"]) / 3.0
    oos["rank_fixed_csz_blend"] = (oos["z_p_xk_fix"] + oos["z_p_lk_fix"] + oos["z_p_ck_fix"]) / 3.0
    oos["hybrid_50_50"] = 0.5 * oos["reg_csz_blend"] + 0.5 * oos["rank_fixed_csz_blend"]

    scale_diag = {
        "p_xr_std": round(float(oos["p_xr"].std()), 4),
        "p_lr_std": round(float(oos["p_lr"].std()), 4),
        "p_cr_std": round(float(oos["p_cr"].std()), 4),
        "p_xk_bug_std": round(float(oos["p_xk_bug"].std()), 4),
        "p_xk_fix_std": round(float(oos["p_xk_fix"].std()), 4),
        "p_lk_fix_std": round(float(oos["p_lk_fix"].std()), 4),
        "p_ck_fix_std": round(float(oos["p_ck_fix"].std()), 4),
        "lgb_buggy_fallback_count": int(lgb_buggy_fallback_count),
        "total_folds": len(oos_frames),
        "lgb_buggy_error_sample": lgb_buggy_error_sample,
    }

    variants = [
        ("REG_DEFAULT_RAW", "reg_raw_blend"),
        ("REG_DEFAULT_CSZ", "reg_csz_blend"),
        ("RANK_SRC_BUGGY_RAW", "buggy_raw_blend"),
        ("RANK_FIXED_GRADED_CSZ", "rank_fixed_csz_blend"),
        ("HYBRID_50_50_CSZ", "hybrid_50_50"),
        ("XGB_REG_ONLY", "p_xr"),
        ("XGB_RANK_PAIRWISE_FLOAT", "p_xk_bug"),
        ("XGB_RANK_NDCG_GRADED", "p_xk_fix"),
        ("LGB_REG_ONLY", "p_lr"),
        ("LGB_RANK_LAMBDA_GRADED", "p_lk_fix"),
        ("CAT_REG_ONLY", "p_cr"),
        ("CAT_RANK_YETIRANK_GRADED", "p_ck_fix"),
    ]
    eval_map: Dict[str, Any] = {}
    for lbl, col in variants:
        ev = _evaluate_ml_predictions(oos, col, horizon_steps=horizon_steps, top_k=10)
        eval_map[lbl] = ev
        pn = ev["port_top10_net_1x"]
        p15 = ev["port_top10_net_1_5x"]
        print(f"[{lbl:24s}] IC {ev['rank_ic_mean']:+.4f} (ICIR {ev['icir']:+.3f}) | NDCG@10 {ev['ndcg_at_10']:.4f} | P@10 {ev['precision_at_10_top_decile']:.4f} | Sprd {ev['top_minus_bot_spread_pct']:+.2f}% | Hit15% {ev['top10_hit_rate_ge_15pct']:5.1f}% | Top10 Net1x CAGR {pn.get('cagr_pct',0):5.2f}% SR {pn.get('sharpe',0):4.2f} (1.5x {p15.get('cagr_pct',0):5.2f}%)", flush=True)

    payload = {
        "experiment": "EXP3A_ML_USE_RANKING_OBJECTIVE_AB",
        "horizon_days": horizon,
        "currency": "KRW_FX_ADJUSTED",
        "grid_diagnostics": {
            "n_oos_dates": int(len(oos_sizes)),
            "oos_cross_section_min": int(oos_sizes.min()),
            "oos_cross_section_median": float(oos_sizes.median()),
            "oos_cross_section_max": int(oos_sizes.max()),
            "oos_krx_frac_median": round(float(oos_krx.median()), 3),
        },
        "sanitization_report": getattr(panel, "_sanitization_report", {}),
        "oos_period": f"{oos['date'].min().date()} ~ {oos['date'].max().date()} ({len(oos_frames)} expanding folds, strict fwd_end_date < test_start purge)",
        "survivorship_warning": f"Trained & evaluated on {len(panel.price_tensor)} cached real stocks; {len(MISSING_US_DELISTED_PARQUETS)} US delisted parquets missing ({MISSING_US_DELISTED_PARQUETS}) plus KOSPI 003550 skipped (starts 2004-11-05). Compare relative deltas vs equal-weight universe baseline.",
        "src_bug_confirmed": scale_diag,
        "results": eval_map,
    }
    out = BENCH_DIR / "return_ceiling_boost_exp3a.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


# ---------------------------------------------------------------------------
# Experiment 3B: rolling_drawdown >= 0.08 Continuous Damping A/B
# ---------------------------------------------------------------------------

def _make_dd_patched_engine(dd_start: float, dd_end: float, mode: str = "continuous_wf"):
    """
    Create a MultiAssetPortfolioEngine subclass without mutating production source OR
    leaking into Step 4b `self.target_multi_asset_vol`:
      - mode="baseline"      : exact untouched `raw_dd` (only records dd firing stats)
      - mode="no_gate"       : passes `eff_dd = min(raw_dd, 0.035)` so `is_ultra_low_vol_bull`
                               (raw_dd < 0.03) stays EXACT while bypassing >= 0.08 & 0.04..0.08 ramp
      - mode="binary_shift"  : shifts the binary `< 0.08` waterfill switch to `< dd_end` (no damping)
      - mode="continuous_wf" : TRUE continuous damping of BOTH Step 4 overlay (`dd_damp`) AND
                               waterfill risk gap (`eff_target_vol = ex_ante_vol + (target_vol - ex_ante_vol) * wf_damp`)
                               linearly from 1.0 at `dd_start` to 0.0 at `dd_end`, with ZERO mutation
                               of Step 4b `self.target_multi_asset_vol`!
    """
    class _DDMappedEngine(MultiAssetPortfolioEngine):
        dd_hit_ge_04 = 0
        dd_hit_ge_08 = 0
        dd_hit_ge_16 = 0
        dd_total_calls = 0
        _wf_dd_damp = 1.0

        def _apply_diversified_vol_waterfill(self, *args, **kwargs):
            damp = float(getattr(self, "_wf_dd_damp", 1.0))
            if damp <= 1e-6:
                return dict(kwargs.get("weights", args[0] if args else {}))
            if damp < 0.9999:
                ex_vol = float(kwargs.get("ex_ante_vol", args[1] if len(args) > 1 else 0.0))
                t_vol = float(kwargs.get("target_vol", args[2] if len(args) > 2 else 0.0))
                if t_vol > ex_vol:
                    eff_tvol = ex_vol + (t_vol - ex_vol) * damp
                    if "target_vol" in kwargs:
                        kwargs["target_vol"] = eff_tvol
                    elif len(args) > 2:
                        args = (*args[:2], eff_tvol, *args[3:])
            return MultiAssetPortfolioEngine._apply_diversified_vol_waterfill(*args, **kwargs)

        def allocate_multi_asset(self, *args, **kwargs):
            raw_dd = float(kwargs.get("rolling_drawdown", 0.0))
            self.dd_total_calls += 1
            if raw_dd >= 0.04:
                self.dd_hit_ge_04 += 1
            if raw_dd >= 0.08:
                self.dd_hit_ge_08 += 1
            if raw_dd >= 0.16:
                self.dd_hit_ge_16 += 1

            self._wf_dd_damp = 1.0
            if mode == "baseline":
                return super().allocate_multi_asset(*args, **kwargs)
            elif mode == "no_gate":
                # Preserves exact is_ultra_low_vol_bull (< 0.03) while removing >= 0.08 gate & 0.04..0.08 ramp
                kwargs["rolling_drawdown"] = min(raw_dd, 0.035)
                return super().allocate_multi_asset(*args, **kwargs)
            elif mode == "binary_shift":
                # Pure binary threshold shift to dd_end (no damping below dd_end)
                kwargs["rolling_drawdown"] = 0.085 if raw_dd >= dd_end else min(raw_dd, 0.035)
                return super().allocate_multi_asset(*args, **kwargs)
            else:
                # True continuous damping linearly from 1.0 at dd_start -> 0.0 at dd_end
                if raw_dd <= dd_start:
                    damp = 1.0
                    eff_dd = min(raw_dd, 0.035)
                elif raw_dd >= dd_end:
                    damp = 0.0
                    eff_dd = 0.085
                else:
                    frac = (raw_dd - dd_start) / max(1e-9, dd_end - dd_start)
                    damp = max(0.0, 1.0 - frac)
                    eff_dd = 0.04 + 0.04 * frac
                self._wf_dd_damp = damp
                kwargs["rolling_drawdown"] = eff_dd
                try:
                    return super().allocate_multi_asset(*args, **kwargs)
                finally:
                    self._wf_dd_damp = 1.0

    return _DDMappedEngine


def run_exp3b() -> Dict[str, Any]:
    print("\n=== EXPERIMENT 3B: rolling_drawdown >= 0.08 Hard Gate vs True Continuous Waterfill Damping A/B ===", flush=True)
    cfgs = _load_verified_core_configs()

    dd_modes: List[Tuple[str, float, float, str]] = [
        ("DD_BASE_HARD_08", 0.04, 0.08, "baseline"),          # Exact production behavior + firing stats
        ("DD_CONT_WF_06_16", 0.06, 0.16, "continuous_wf"),    # TRUE continuous damping 6% -> 16% (waterfill + overlay)
        ("DD_CONT_WF_04_16", 0.04, 0.16, "continuous_wf"),    # Continuous damping starting at existing 4% -> 16%
        ("DD_CONT_WF_06_20", 0.06, 0.20, "continuous_wf"),    # Continuous damping 6% -> 20%
        ("DD_CONT_WF_08_20", 0.08, 0.20, "continuous_wf"),    # Continuous damping 8% -> 20%
        ("DD_BINARY_STEP_16", 0.06, 0.16, "binary_shift"),    # Pure binary shift (prior DD_CONT_06_16 equivalent)
        ("DD_NO_GATE_CTRL", -1.0, 1.0, "no_gate"),            # Remove >= 0.08 gate (preserve < 0.03 ultra-low-vol)
    ]

    targets = ["KRW_TR_DYNLEV", "USD_DEDUP_NOFX_TR_125X", "KRW_1_45X", "USD_1X"]
    rows: List[Dict[str, Any]] = []
    freq_robustness: Dict[str, List[Dict[str, Any]]] = {}

    for tgt in targets:
        if tgt not in cfgs:
            continue
        base_kw = dict(cfgs[tgt])
        bt_orig = _build_core_backtester(base_kw)
        res_orig = bt_orig.run_simulation()
        orig_ret = pd.Series(res_orig.daily_returns).sort_index()
        orig_ret.index = pd.to_datetime(orig_ret.index)
        base_15 = _apply_extra_cost_stress(res_orig, extra_mult=0.5)
        aa_15, aa_fbps = _build_aa_static_returns(bt_orig, cost_mult=1.5)
        print(f"\n--- Target: {tgt} (Unpatched CAGR={res_orig.cagr_pct:.2f}%, SR={res_orig.sharpe_ratio:.2f}, MDD={res_orig.max_drawdown_pct:.2f}%) ---", flush=True)

        for d_lbl, d_s, d_e, d_mode in dd_modes:
            bt = _build_core_backtester(base_kw)
            eng_cls = _make_dd_patched_engine(d_s, d_e, mode=d_mode)
            old_eng = bt.multi_asset_engine
            new_eng = eng_cls()
            new_eng.__dict__.update(old_eng.__dict__)
            bt.multi_asset_engine = new_eng
            res = bt.run_simulation()
            r_s = pd.Series(res.daily_returns).sort_index()
            r_s.index = pd.to_datetime(r_s.index)
            if d_lbl == "DD_BASE_HARD_08":
                diff_base = float(np.max(np.abs(orig_ret.reindex(r_s.index).fillna(0.0).to_numpy() - r_s.to_numpy())))
                assert diff_base < 1e-12, f"DD_BASE_HARD_08 parity failed on {tgt}: {diff_base}"
            dd_stats = {
                "rebal_calls": new_eng.dd_total_calls,
                "pct_dd_ge_04": round(100.0 * new_eng.dd_hit_ge_04 / max(1, new_eng.dd_total_calls), 1),
                "pct_dd_ge_08": round(100.0 * new_eng.dd_hit_ge_08 / max(1, new_eng.dd_total_calls), 1),
                "pct_dd_ge_16": round(100.0 * new_eng.dd_hit_ge_16 / max(1, new_eng.dd_total_calls), 1),
            }

            r_15 = _apply_extra_cost_stress(res, extra_mult=0.5)
            common_aa = r_15.index.intersection(aa_15.index)
            ci_aa = _block_bootstrap_sharpe_diff_ci(r_15.loc[common_aa].to_numpy(), aa_15.loc[common_aa].to_numpy(), rf_daily=0.02/252.0)
            common_base = r_15.index.intersection(base_15.index)
            if d_lbl == "DD_BASE_HARD_08":
                ci_base = {"sharpe_strategy": ci_aa["sharpe_strategy"], "sharpe_base": ci_aa["sharpe_strategy"], "sharpe_diff_point": 0.0, "ci_95_low": 0.0, "ci_95_high": 0.0, "prob_diff_gt_0": None, "significant_gt_0": False}
            else:
                ci_base = _block_bootstrap_sharpe_diff_ci(r_15.loc[common_base].to_numpy(), base_15.loc[common_base].to_numpy(), rf_daily=0.02/252.0)
                ci_base["sharpe_base"] = ci_base.pop("sharpe_aa_static")
            m = _series_metrics(r_s)
            row = {
                "target": tgt,
                "dd_mode": d_lbl,
                "dd_stats": dd_stats,
                "cagr_pct": round(float(res.cagr_pct), 2),
                "ann_vol_pct": round(float(res.annualized_volatility_pct), 2),
                "sharpe": round(float(res.sharpe_ratio), 2),
                "sortino": round(float(res.sortino_ratio), 2),
                "mdd_pct": round(float(res.max_drawdown_pct), 2),
                "turnover_ann": round(float(res.annualized_turnover), 2),
                "friction_bps": round(float(res.total_friction_bps), 1),
                "financing_bps": round(float(res.metrics.get("total_financing_bps", 0.0)), 1),
                "delta_cagr_vs_base_pp": round(float(res.cagr_pct - res_orig.cagr_pct), 2),
                "delta_mdd_vs_base_pp": round(float(res.max_drawdown_pct - res_orig.max_drawdown_pct), 2),
                "gfc_2008": m["gfc_2008"],
                "rebound_2009": m["rebound_2009"],
                "covid_2020_q1": m["covid_2020_q1"],
                "covid_2020_full": m["covid_2020_full"],
                "hike_2022": m["hike_2022"],
                "rebound_2023": m["rebound_2023"],
                "since_2007": m["since_2007"],
                "boot_1_5x_vs_base": ci_base,
                "boot_1_5x_vs_aa_static": ci_aa,
            }
            rows.append(row)
            pb_str = "   N/A" if ci_base["prob_diff_gt_0"] is None else f"{ci_base['prob_diff_gt_0']:6.3f}"
            print(f"  {d_lbl:20s} | CAGR {row['cagr_pct']:5.2f}% ({row['delta_cagr_vs_base_pp']:+5.2f}) | Vol {row['ann_vol_pct']:5.2f}% | SR {row['sharpe']:4.2f} | MDD {row['mdd_pct']:6.2f}% | 08:{m['gfc_2008']}% 09:{m['rebound_2009']}% 20:{m['covid_2020_full']}% 22:{m['hike_2022']}% 23:{m['rebound_2023']}% | p_vs_Base {pb_str} p_vs_AA {ci_aa['prob_diff_gt_0']:.3f}", flush=True)

    # Rebalance-frequency robustness check for KRW_TR_DYNLEV: DD_BASE_HARD_08 vs DD_CONT_WF_06_16
    base_kw_k = dict(cfgs["KRW_TR_DYNLEV"])
    for mode_lbl, d_s, d_e, d_mode in (("DD_BASE_HARD_08", 0.04, 0.08, "baseline"), ("DD_CONT_WF_06_16", 0.06, 0.16, "continuous_wf")):
        f_rows = []
        for freq in (18, 21, 24, 27, 30, 36):
            bt_f = _build_core_backtester(base_kw_k, rebalance_freq_days=freq)
            eng_cls = _make_dd_patched_engine(d_s, d_e, mode=d_mode)
            ne = eng_cls()
            ne.__dict__.update(bt_f.multi_asset_engine.__dict__)
            bt_f.multi_asset_engine = ne
            rf = bt_f.run_simulation()
            f_rows.append({"freq": freq, "cagr_pct": round(float(rf.cagr_pct), 2), "sharpe": round(float(rf.sharpe_ratio), 2), "mdd_pct": round(float(rf.max_drawdown_pct), 2)})
        freq_robustness[mode_lbl] = f_rows
        print(f"Freq robustness [{mode_lbl}]:", f_rows, flush=True)

    payload = {
        "experiment": "EXP3B_ROLLING_DRAWDOWN_CONTINUOUS_DAMPING_AB",
        "results": rows,
        "krw_tr_dynlev_freq_robustness": freq_robustness,
    }
    out = BENCH_DIR / "return_ceiling_boost_exp3b.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {out}", flush=True)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exp", choices=["1", "2", "2_sens", "3a", "3b", "all"], default="all")
    args = parser.parse_args()

    t0 = time.time()
    pipe: Optional[HistoricalStockUniversePipeline] = None
    panel: Optional[MultiStockPanel] = None

    if args.exp in ("1", "2", "2_sens", "3a", "all"):
        print("Loading shared strict_pit stock universe panel (89 real cached US+KR stocks)...", flush=True)
        pipe, panel = _load_shared_stock_panel()
        print(f"Loaded {len(panel.price_tensor)} stocks in {time.time() - t0:.1f}s", flush=True)

    if args.exp in ("1", "all"):
        assert pipe is not None and panel is not None
        run_exp1(pipe, panel)
    if args.exp in ("2", "all"):
        assert pipe is not None and panel is not None
        run_exp2(pipe, panel)
    if args.exp in ("2_sens", "all"):
        assert pipe is not None and panel is not None
        run_exp2_sensitivity(pipe, panel)
    if args.exp in ("3a", "all"):
        assert panel is not None
        run_exp3a(panel)
    if args.exp in ("3b", "all"):
        run_exp3b()

    print(f"\nCompleted --exp {args.exp} in {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
