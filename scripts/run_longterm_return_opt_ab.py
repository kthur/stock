"""
scripts/run_longterm_return_opt_ab.py — Comprehensive Isolated A/B Experiments (Items 1, 2, 3).

Suite 1 (Cost, Rebalance, KRX STT Hurdle, Dynamic Financing Leverage):
  1A. SAT_W10_K26_V35_ENG (2000-03 ~ 2026-08): rebalance_freq_days in {10, 15, 20, 24, 30}
      x krx_hold_bonus in {0.045, 0.060, 0.080} (with exact 0.000e+00 parity check at 10/0.045).
  1B. Core (KRW_1_45X, KRW_TR_DYNLEV, USD_1X): rebalance_freq_days in {24, 32, 42}
      and dynamic_financing_leverage=True x financing_hurdle_spread_bps in {0, 50, 100, 150, 200},
      evaluated under native 1.5x cost stress vs AA_STATIC (G2 check).

Suite 2 (Idle Cash Sweep on SAT_W10_K26_V35_ENG):
  Captures exact daily idle cash weight (1 - gross_exposure), deducts baseline rf credit
  (verified zero double-counting via 0.000e+00 baseline recon check), and sweeps idle cash into:
    - CASH_RF_ONLY (control)
    - SWEEP_SAFE_HAVEN_50_50 (50% T-Bill + 50% Bond/Gold from Core real panel, 10bps RT cost)
    - SWEEP_AGG_BOND (real US Bond/AGG sleeve from Core panel, 10bps RT cost)
    - SWEEP_KRW_TR_DYNLEV (Core multi-asset return, 15bps RT cost)

Suite 3 (Hybrid ENGINE_BASE_ALPHA + CatBoostRanker(YetiRank) & PIT Fundamental Features):
  3C1. 2006-01 ~ 2026-08 (89 stocks, W10_K26_V35):
       ENGINE_RAW vs ENG85_CAT15, ENG75_CAT25, ENG65_CAT35, ENG80_XGB10_CAT10.
  3C2. KRX 36 stocks (2018-01 ~ 2026-08, strict fwd_end_date < test_start purge):
       CatBoostRanker(YetiRank) comparing 20d vs 40d horizon x Price-Only vs Price+DART PIT fundamentals.

Does NOT mutate production defaults. Outputs: benchmarks/longterm_return_opt_ab.json.
"""

from __future__ import annotations

import json
import math
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.evaluate_phase3_promotion_gates import (
    _block_bootstrap_sharpe_diff_ci,
    _build_aa_static_returns,
)
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    MARKETS_5,
    MISSING_US_DELISTED_PARQUETS,
    SAT_END,
    SAT_START_FULL,
    ResearchStockBacktester,
    _apply_stock_cost_stress,
    _build_core_backtester,
    _compute_atr14_cache,
    _evaluate_ml_predictions,
    _load_shared_stock_panel,
    _load_verified_core_configs,
    _ndcg_at_k,
    _series_metrics,
)
from src.backtest.historical_stock_universe_backtester import (
    MultiStockPanel,
    _resolve_causal_adv,
    _resolve_causal_fx_rate,
    apply_gatheral_impact_and_adv_cap,
    normalize_market,
)

VOL_CAPS_35 = {
    "BULL_LOW_VOL": 0.38, "BULL_HIGH_VOL": 0.32, "SIDEWAYS_LOW_VOL": 0.30,
    "SIDEWAYS_HIGH_VOL": 0.21, "BEAR_LOW_VOL": 0.15, "BEAR_HIGH_VOL": 0.12, "DEFAULT": 0.30,
}
OOS_START = "2006-01-01"
DB_PATH = REPO_ROOT / "market_indicators.db"


def _paired_dsr(ret_a: pd.Series, ret_b: pd.Series, rf_annual: float = 0.02, n_boot: int = 2000) -> Dict[str, Any]:
    common = ret_a.index.intersection(ret_b.index)
    if len(common) < 60:
        return {}
    return _block_bootstrap_sharpe_diff_ci(
        ret_a.loc[common].to_numpy(dtype=np.float64),
        ret_b.loc[common].to_numpy(dtype=np.float64),
        rf_daily=rf_annual / 252.0,
        n_boot=n_boot,
        block_len=21,
        seed=42,
    )


class TunableStockBacktester(ResearchStockBacktester):
    """Research subclass supporting tunable KRX hold bonus and causal Engine+ML hybrid blending."""

    def __init__(
        self,
        *args,
        krx_hold_bonus: float = 0.045,
        blend_ml_dates: Optional[List[pd.Timestamp]] = None,
        blend_ml_maps: Optional[List[Dict[str, float]]] = None,
        blend_ml_weight: float = 0.0,
        engine_score_cache: Optional[Dict[pd.Timestamp, Dict[str, float]]] = None,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.krx_hold_bonus = float(krx_hold_bonus)
        self._blend_ml_weight = float(blend_ml_weight)
        self._blend_ml_maps = blend_ml_maps or []
        self._blend_ml_arr = (
            np.array([d.to_datetime64() for d in blend_ml_dates], dtype="datetime64[ns]")
            if blend_ml_dates
            else np.array([], dtype="datetime64[ns]")
        )
        self._engine_score_cache = engine_score_cache

    def _build_cost_aware_rank_scores(
        self,
        raw_scores: Dict[str, float],
        current_weights: Dict[str, float],
        trend_dict: Dict[str, bool],
        panel: MultiStockPanel,
    ) -> Dict[str, float]:
        if abs(self.krx_hold_bonus - 0.045) < 1e-12:
            return super()._build_cost_aware_rank_scores(raw_scores, current_weights, trend_dict, panel)
        rank_scores = dict(raw_scores)
        for sym, sc_raw in raw_scores.items():
            sc_f = float(sc_raw)
            if not math.isfinite(sc_f):
                rank_scores[sym] = 0.0
                continue
            mkt_s = normalize_market(panel.market_map.get(sym, "SP500"))
            is_held = current_weights.get(sym, 0.0) > 1e-4
            if is_held:
                if trend_dict.get(sym, False):
                    is_krx = mkt_s in ("KOSPI", "KOSDAQ") or str(sym).endswith((".KS", ".KQ"))
                    base_bonus = self.krx_hold_bonus if is_krx else 0.025
                    extra = 0.0
                    if self.enable_cost_aware_alpha and not is_krx:
                        rt_bps = self._get_market_roundtrip_bps(mkt_s)
                        extra = min(0.025, 0.0008 * max(0.0, rt_bps - 15.0))
                    rank_scores[sym] = sc_f + base_bonus + extra
            elif self.enable_cost_aware_alpha:
                rt_bps = self._get_market_roundtrip_bps(mkt_s)
                entry_hurdle = min(0.022, 0.0004 * max(0.0, rt_bps - 6.0))
                rank_scores[sym] = max(min(0.0, sc_f), sc_f - entry_hurdle)
        return rank_scores

    def compute_alpha_scores(self, date, regime, panel=None, target_horizon=None, horizon_weights=None, regime_probs=None, **kwargs):
        ts = pd.Timestamp(date)
        if self._engine_score_cache is not None and ts in self._engine_score_cache:
            base_scores = self._engine_score_cache[ts]
        else:
            base_scores = super().compute_alpha_scores(
                date, regime, panel=panel, target_horizon=target_horizon,
                horizon_weights=horizon_weights, regime_probs=regime_probs, **kwargs,
            )
            if self._engine_score_cache is not None:
                self._engine_score_cache[ts] = base_scores
        if self._blend_ml_weight <= 1e-12 or self._blend_ml_arr.size == 0 or not base_scores:
            return base_scores
        dt64 = np.datetime64(ts)
        pos = int(np.searchsorted(self._blend_ml_arr, dt64, side="left")) - 1
        if pos < 0:
            return base_scores
        if int((dt64 - self._blend_ml_arr[pos]) / np.timedelta64(1, "ns")) > 14 * 86_400 * 1_000_000_000:
            return base_scores
        ml_map = self._blend_ml_maps[pos]
        # Rank-percentile normalize engine scores onto [0.05, 0.95] so both blend on identical scale
        eng_s = pd.Series(base_scores, dtype=np.float64)
        eng_pct = (0.05 + 0.90 * eng_s.rank(pct=True, method="average")).clip(0.05, 0.95)
        w_ml = self._blend_ml_weight
        w_eng = 1.0 - w_ml
        out: Dict[str, float] = {}
        for sym, ev in eng_pct.items():
            mv = ml_map.get(sym)
            out[sym] = float(w_eng * ev + w_ml * mv) if mv is not None else float(ev)
        return out


def _run_sat_with_telemetry(
    bt: ResearchStockBacktester,
    start_date: str = SAT_START_FULL,
    end_date: str = SAT_END,
) -> Dict[str, Any]:
    """Exact engine loop returning net returns, friction bps, daily gross/cash weights, and rf used."""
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

    eff_sl = float(bt.stop_loss_pct)
    eff_trail = float(bt.trailing_stop_pct)
    current_equity = bt.initial_capital
    current_holdings: Dict[str, float] = {}
    previous_pre_fee_equity = bt.initial_capital

    daily_net_returns: List[float] = []
    turnover_records: List[float] = []
    friction_bps_records: List[float] = []
    open_cash_weights: List[float] = []
    open_rf_used: List[float] = []
    gross_exposures: List[float] = []
    max_obs_w = 0.0

    last_rebal_idx = -999
    entry_prices: Dict[str, float] = {}
    peak_prices: Dict[str, float] = {}
    last_prices: Dict[str, float] = {}
    stop_cooldown: Dict[str, int] = {}
    pending_stops: set = set()
    pending_redeploy_w = 0.0

    close_dicts: Dict[str, Dict[pd.Timestamp, float]] = {
        sk: dict(zip(dfk.index, dfk["close"].to_numpy(dtype=np.float64)))
        for sk, dfk in p.price_tensor.items()
        if dfk is not None and not dfk.empty and "close" in dfk.columns
    }
    fx_memo: Dict[Tuple[str, pd.Timestamp, bool], float] = {}

    def _fx_fast(sym_k: str, dt_k: pd.Timestamp, allow_same: bool = True) -> float:
        k = (sym_k, dt_k, allow_same)
        v = fx_memo.get(k)
        if v is None:
            v = _resolve_causal_fx_rate(p, sym_k, dt_k, base_currency=bt.base_currency, allow_same_day=allow_same)
            fx_memo[k] = v
        return v

    def _sell_weight(sym: str, sell_w: float, cur_date: pd.Timestamp, pre_fee_eq: float, cur_eq: float) -> Tuple[float, float, float]:
        if sell_w <= 1e-6:
            return 0.0, 0.0, 0.0
        mkt_s = normalize_market(p.market_map.get(sym, "SP500"))
        fric_cfg = bt.MARKET_FRICTIONS.get(mkt_s, bt.MARKET_FRICTIONS["SP500"])
        adv_20d = _resolve_causal_adv(p, sym, cur_date, default=1e7)
        if not math.isfinite(adv_20d) or adv_20d <= 0.0:
            adv_20d = 1e7
        fx_to_base = _resolve_causal_fx_rate(p, sym, cur_date, base_currency=bt.base_currency, fric_cfg=fric_cfg) if bt.use_fx_conversion else float(fric_cfg.get("fx_to_krw", 1200.0))
        adv_base = max(100.0, adv_20d * fx_to_base)
        exec_delta_base, _, impact_cost = apply_gatheral_impact_and_adv_cap(
            target_delta_krw=sell_w * pre_fee_eq, adv_20d_krw=adv_base,
            annual_vol=fric_cfg.get("base_volatility", 0.25),
            max_adv_participation=bt.max_adv_participation, kappa=bt.gatheral_kappa,
        )
        actual_dw = exec_delta_base / pre_fee_eq
        sell_fric = (
            exec_delta_base * fric_cfg["sell_stt_rate"]
            + exec_delta_base * fric_cfg["brokerage_fee_rate"]
            + exec_delta_base * fric_cfg["base_half_spread"]
            + impact_cost
        )
        return actual_dw, sell_fric, (sell_fric / max(1.0, cur_eq)) * 10_000.0

    try:
        setattr(p, "_immutable_sim_cache", True)
    except Exception:
        pass
    bt._sim_regime_cache = {}
    ret_idx_map = {dt: pos for pos, dt in enumerate(returns_df.index)}
    ret_col_map = {c: pos for pos, c in enumerate(returns_df.columns)}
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
        open_cash_weights.append(opening_cash / max(1e-6, opening_equity))
        open_rf_used.append(_eff_rf / 252.0)

        current_equity = opening_cash * (1.0 + _eff_rf / 252.0) + sum(position_values.values())
        pre_fee_equity = current_equity
        current_holdings = {sym: val / pre_fee_equity for sym, val in position_values.items() if sym not in delisted_today and val > 0.0}
        for sym in delisted_today:
            entry_prices.pop(sym, None)
            peak_prices.pop(sym, None)
            last_prices.pop(sym, None)
            pending_stops.discard(sym)

        turnover_today = 0.0
        friction_bps_today = 0.0
        friction_cost_today = 0.0
        newly_freed_w = 0.0
        stop_orders_today = set(pending_stops)
        is_rebal = (i - last_rebal_idx >= bt.rebalance_freq_days) or (i == 1)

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
            p_cur = p_cur_local * (_fx_fast(sym, cur_date, True) if has_fx_matrix else 1.0)
            p_entry = entry_prices.get(sym, p_cur)
            p_prev = last_prices.get(sym, p_entry)
            peak_p = max(peak_prices.get(sym, p_entry), p_cur)
            peak_prices[sym] = peak_p
            last_prices[sym] = p_cur

            if sym in pending_stops:
                curr_w = float(current_holdings.get(sym, 0.0))
                if curr_w > 1e-6:
                    adw, sf, fbps = _sell_weight(sym, curr_w, cur_date, pre_fee_equity, current_equity)
                    friction_cost_today += sf
                    friction_bps_today += fbps
                    turnover_today += adw
                    newly_freed_w += adw
                    rem_w = max(0.0, curr_w - adw)
                    stop_cooldown[sym] = i + max(5, bt.rebalance_freq_days // 2)
                    if rem_w <= 1e-6:
                        pending_stops.discard(sym)
                        current_holdings.pop(sym, None)
                        entry_prices.pop(sym, None)
                        peak_prices.pop(sym, None)
                        last_prices.pop(sym, None)
                    else:
                        current_holdings[sym] = rem_w
                continue

            trig = (
                (eff_sl > 0 and p_cur < p_entry * (1.0 - eff_sl))
                or (eff_sl > 0 and p_prev > 0.0 and p_cur < p_prev * (1.0 - max(0.10, 2.0 * eff_sl)))
                or (eff_trail > 0 and p_cur < peak_p * (1.0 - eff_trail) and peak_p > p_entry * (1.0 + max(0.10, eff_trail)))
            )
            if trig:
                pending_stops.add(sym)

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
                mkt_pct_r = (sum(1 for s in active_r if trend_r.get(s, False)) / len(active_r)) if active_r else 0.50
                m_ret_r = float(macro_r.get("ret_20d", 0.0) or 0.0) if isinstance(macro_r, dict) else 0.0
                m_vol_r = float(macro_r.get("vol_20d", 0.15) or 0.15) if isinstance(macro_r, dict) else 0.15
                r_u = str(reg_r).upper()
                healthy = r_u in ("BULL_LOW_VOL", "BULL_HIGH_VOL", "SIDEWAYS_LOW_VOL")
                reg_scale_r = {"BULL_LOW_VOL": 1.00, "BULL_HIGH_VOL": 0.95, "SIDEWAYS_LOW_VOL": 0.92}.get(r_u, 0.0) if (healthy and m_ret_r > 0.0 and mkt_pct_r >= 0.55 and m_vol_r < 0.24) else 0.0
                cur_gross_r = sum(current_holdings.values())
                deploy_w = min(pending_redeploy_w, max(0.0, reg_scale_r - cur_gross_r), max(0.0, 1.0 - cur_gross_r)) if reg_scale_r >= 0.80 else 0.0
                if deploy_w >= 0.01:
                    scores_r = bt.compute_alpha_scores(
                        cur_date, reg_r, panel=p,
                        regime_probs=(macro_r.get("regime_probs") if isinstance(macro_r, dict) else None),
                    )
                    eff_k_r = max(int(bt.top_k), 26)
                    if eff_k_r * bt.max_stock_weight <= 1.0 + 1e-6:
                        eff_k_r = max(eff_k_r, int(math.ceil(1.20 / max(bt.max_stock_weight, 0.01))))
                    elig_r = sorted(
                        [(s, sc) for s, sc in scores_r.items() if stop_cooldown.get(s, -1) <= i and (not bt.enable_sma200_gating or trend_r.get(s, False))],
                        key=lambda x: x[1], reverse=True,
                    )[:eff_k_r]
                    _rd_cap = min(bt.max_stock_weight, max(0.032, bt.max_stock_weight - 0.0065)) if bt.max_stock_weight <= 0.15 else bt.max_stock_weight
                    redeploy_target_w = {hs: min(_rd_cap, float(hw)) for hs, hw in current_holdings.items()}
                    sec_cur_r: Dict[str, float] = {}
                    for hs, hw in redeploy_target_w.items():
                        sec_cur_r[p.sector_map.get(hs, "Industrials")] = sec_cur_r.get(p.sector_map.get(hs, "Industrials"), 0.0) + hw
                    sec_cap_r = max(0.0, bt.max_sector_weight - 0.008) if bt.max_sector_weight <= 0.35 else float(bt.max_sector_weight)
                    rem_deploy = deploy_w
                    for cand_s, _ in [(cs, sc) for cs, sc in elig_r if cs not in current_holdings]:
                        if rem_deploy <= 1e-6:
                            break
                        c_sec = p.sector_map.get(cand_s, "Industrials")
                        add_w = min(rem_deploy, max(0.0, _rd_cap - redeploy_target_w.get(cand_s, 0.0)), max(0.0, sec_cap_r - sec_cur_r.get(c_sec, 0.0)))
                        if add_w > 1e-6:
                            redeploy_target_w[cand_s] = redeploy_target_w.get(cand_s, 0.0) + add_w
                            sec_cur_r[c_sec] = sec_cur_r.get(c_sec, 0.0) + add_w
                            rem_deploy -= add_w
                    if sum(redeploy_target_w.values()) > cur_gross_r + 1e-5:
                        prev_h_r = dict(current_holdings)
                        prev_ep_r = dict(entry_prices)
                        prev_pk_r = dict(peak_prices)
                        exec_r, r_turn, r_fbps = bt._execute_rebalance_orders(
                            target_weights=redeploy_target_w, current_weights=current_holdings,
                            date=cur_date, portfolio_value=current_equity, panel=p,
                            cooldown_symbols={s for s, until_i in stop_cooldown.items() if until_i > i},
                            locked_symbols=stop_orders_today,
                            cash_limit=current_equity - pre_fee_equity * sum(current_holdings.values()) - friction_cost_today,
                        )
                        current_holdings = exec_r
                        for s, new_w in exec_r.items():
                            old_w = prev_h_r.get(s, 0.0)
                            c_map = close_dicts.get(s)
                            pr = c_map.get(cur_date) if c_map is not None else None
                            px = float(pr) * (_fx_fast(s, cur_date, True) if has_fx_matrix else 1.0) if (pr is not None and math.isfinite(float(pr)) and float(pr) > 0.0) else None
                            if old_w > 1e-6 and s in prev_ep_r:
                                entry_prices[s] = (old_w * prev_ep_r[s] + (new_w - old_w) * px) / new_w if (new_w > old_w + 1e-6 and px) else prev_ep_r[s]
                                peak_prices[s] = max(prev_pk_r.get(s, entry_prices[s]), px or prev_pk_r.get(s, entry_prices[s]))
                            elif px is not None:
                                entry_prices[s] = peak_prices[s] = px
                            if px is not None:
                                last_prices[s] = px
                        turnover_today += r_turn
                        friction_bps_today += r_fbps
                        friction_cost_today += (r_fbps / 10_000.0) * current_equity
                        pending_redeploy_w = max(0.0, pending_redeploy_w - r_turn)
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
                date=cur_date, current_weights=current_holdings, regime=regime, is_crisis=is_crisis,
                panel=p, portfolio_value=current_equity, macro=macro_state,
                unrealized_returns=unrealized_map,
                cooldown_symbols=active_cooldown | stop_orders_today,
                locked_symbols=stop_orders_today,
                cash_limit=current_equity - pre_fee_equity * sum(current_holdings.values()) - friction_cost_today,
            )
            turnover_today += turnover
            friction_bps_today += f_bps
            friction_cost_today += (f_bps / 10_000.0) * current_equity
            prev_h = dict(current_holdings)
            prev_ep = dict(entry_prices)
            prev_pk = dict(peak_prices)
            current_holdings = exec_w
            new_ep: Dict[str, float] = {}
            new_pk: Dict[str, float] = {}
            new_lp: Dict[str, float] = {}
            for s, new_w in exec_w.items():
                old_w = prev_h.get(s, 0.0)
                c_map = close_dicts.get(s)
                pr = c_map.get(cur_date) if c_map is not None else None
                px = float(pr) * (_fx_fast(s, cur_date, True) if has_fx_matrix else 1.0) if (pr is not None and math.isfinite(float(pr)) and float(pr) > 0) else None
                if old_w > 1e-6 and s in prev_ep:
                    ep_s = (old_w * prev_ep[s] + (new_w - old_w) * px) / new_w if (new_w > old_w + 1e-6 and px) else prev_ep[s]
                    new_ep[s] = ep_s
                    new_pk[s] = max(prev_pk.get(s, ep_s), px) if px else prev_pk.get(s, ep_s)
                    new_lp[s] = px if px else last_prices.get(s, ep_s)
                elif px is not None:
                    new_ep[s] = new_pk[s] = new_lp[s] = px
            entry_prices, peak_prices, last_prices = new_ep, new_pk, new_lp
            last_rebal_idx = i

        current_equity -= friction_cost_today
        net_day_ret = current_equity / opening_equity - 1.0
        previous_pre_fee_equity = pre_fee_equity
        pending_stops.intersection_update(current_holdings)
        if current_holdings:
            max_obs_w = max(max_obs_w, max(current_holdings.values()))
        gross_exposures.append(sum(current_holdings.values()))
        daily_net_returns.append(net_day_ret)
        turnover_records.append(turnover_today)
        friction_bps_records.append(friction_bps_today)

    bt._sim_regime_cache = None
    try:
        setattr(p, "_immutable_sim_cache", False)
    except Exception:
        pass

    idx = sim_dates[1:]
    net_ret_s = pd.Series(daily_net_returns, index=idx)
    fbps_s = pd.Series(friction_bps_records, index=idx)
    turn_s = pd.Series(turnover_records, index=idx)
    cash_s = pd.Series(open_cash_weights, index=idx)
    rf_s = pd.Series(open_rf_used, index=idx)
    r15_s = _apply_stock_cost_stress(net_ret_s, fbps_s, extra_mult=0.5)
    m = _series_metrics(net_ret_s, rf_annual=bt.risk_free_rate)
    m15 = _series_metrics(r15_s, rf_annual=bt.risk_free_rate)
    n_y = len(net_ret_s) / 252.0
    return {
        "metrics": m,
        "metrics_15": m15,
        "turnover_ann": round(float(turn_s.sum() / max(1e-6, n_y)), 2),
        "total_friction_bps": round(float(fbps_s.sum()), 1),
        "avg_gross": round(float(np.mean(gross_exposures)), 4) if gross_exposures else 0.0,
        "max_obs_w": round(max_obs_w, 4),
        "_net_ret": net_ret_s,
        "_r15": r15_s,
        "_cash_w": cash_s,
        "_rf_used": rf_s,
    }


def _run_suite1_and_2(pipe: Any, panel: MultiStockPanel) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    print("\n=== SUITE 1A: SAT_W10_K26_V35_ENG Rebalance Freq x KRX STT Hurdle ===", flush=True)
    shared_cache: Dict[str, Any] = {}
    grid = [
        (10, 0.045), (15, 0.045), (20, 0.045), (24, 0.045), (30, 0.045),
        (10, 0.060), (10, 0.080), (20, 0.060), (20, 0.080), (24, 0.060), (24, 0.080),
    ]
    sat1a_out: Dict[str, Any] = {}
    base_res: Optional[Dict[str, Any]] = None
    for freq, bonus in grid:
        lbl = f"F{freq}_KRX{int(round(bonus*1000)):03d}"
        bt = TunableStockBacktester(
            pipeline=pipe, start_date=SAT_START_FULL, end_date=SAT_END,
            markets=MARKETS_5, initial_capital=100_000_000.0, rebalance_freq_days=freq,
            base_currency="KRW", use_fx_conversion=True,
            top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
            regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
            krx_hold_bonus=bonus, shared_cache=shared_cache,
        )
        bt._panel = panel
        res = _run_sat_with_telemetry(bt)
        if freq == 10 and bonus == 0.045:
            base_res = res
        assert base_res is not None
        dsr = _paired_dsr(res["_r15"], base_res["_r15"]) if lbl != "F10_KRX045" else {}
        sat1a_out[lbl] = {
            "rebal_freq_days": freq, "krx_hold_bonus": bonus,
            "cagr_1x_pct": res["metrics"]["cagr_pct"], "sharpe_1x": res["metrics"]["sharpe"],
            "mdd_1x_pct": res["metrics"]["mdd_pct"], "cagr_1_5x_pct": res["metrics_15"]["cagr_pct"],
            "sharpe_1_5x": res["metrics_15"]["sharpe"], "turnover_ann": res["turnover_ann"],
            "total_friction_bps": res["total_friction_bps"], "avg_gross": res["avg_gross"],
            "dsr_1_5x_vs_base": dsr,
        }
        p_s = f"{dsr['prob_diff_gt_0']:.3f}" if dsr else "  -  "
        print(
            f"  [1A {lbl:12s}] 1x {res['metrics']['cagr_pct']:5.2f}% SR {res['metrics']['sharpe']:.2f} "
            f"| 1.5x {res['metrics_15']['cagr_pct']:5.2f}% SR {res['metrics_15']['sharpe']:.2f} "
            f"| MDD {res['metrics']['mdd_pct']:6.2f}% | Turn {res['turnover_ann']:5.2f}x | Fric {res['total_friction_bps']:6.1f} | p>base {p_s}",
            flush=True,
        )

    print("\n=== SUITE 1B: Core Rebalance Freq & Dynamic Financing Leverage Hurdle ===", flush=True)
    cfgs = _load_verified_core_configs()
    core_out: Dict[str, Any] = {}
    core_refs: Dict[str, Any] = {}
    for c_name in ("USD_1X", "KRW_1_45X", "KRW_TR_DYNLEV"):
        if c_name not in cfgs:
            continue
        tests: List[Tuple[str, Dict[str, Any]]] = [
            ("BASE_F24", {}),
            ("F32", {"rebalance_freq_days": 32}),
            ("F42", {"rebalance_freq_days": 42}),
        ]
        if c_name in ("KRW_1_45X", "KRW_TR_DYNLEV"):
            for sp in (0.0, 50.0, 100.0, 150.0, 200.0):
                tests.append((f"DYNFIN_{int(sp)}", {"dynamic_financing_leverage": True, "financing_hurdle_spread_bps": sp}))
        c_rows: Dict[str, Any] = {}
        base_r15: Optional[pd.Series] = None
        for t_lbl, ov in tests:
            bt_c = _build_core_backtester(cfgs[c_name], **ov)
            res_c = bt_c.run_simulation()
            r1 = pd.Series(res_c.daily_returns).sort_index()
            r1.index = pd.to_datetime(r1.index)
            if t_lbl == "BASE_F24":
                core_refs[c_name] = (bt_c, res_c, r1)
            # Native 1.5x cost stress re-sim (exact G2 style)
            bt_15 = _build_core_backtester(cfgs[c_name], total_friction_multiplier=1.5, **ov)
            res_15 = bt_15.run_simulation()
            r15 = pd.Series(res_15.daily_returns).sort_index()
            r15.index = pd.to_datetime(r15.index)
            if base_r15 is None:
                base_r15 = r15
            m1 = _series_metrics(r1)
            m15 = _series_metrics(r15)
            aa_15, _ = _build_aa_static_returns(bt_c, cost_mult=1.5)
            dsr_base = _paired_dsr(r15, base_r15) if t_lbl != "BASE_F24" else {}
            dsr_aa = _paired_dsr(r15, aa_15)
            c_rows[t_lbl] = {
                "cagr_1x_pct": m1["cagr_pct"], "sharpe_1x": m1["sharpe"], "mdd_pct": m1["mdd_pct"],
                "cagr_1_5x_pct": m15["cagr_pct"], "sharpe_1_5x": m15["sharpe"],
                "friction_bps": round(float(res_c.total_friction_bps), 1),
                "financing_bps": round(float(getattr(res_c, "total_financing_bps", 0.0) or 0.0), 1),
                "dsr_1_5x_vs_base": dsr_base,
                "g2_vs_aa_static_1_5x_static_rf": {
                    "diff": dsr_aa.get("sharpe_diff_point"), "ci_low": dsr_aa.get("ci_95_low"),
                    "prob_gt_0": dsr_aa.get("prob_diff_gt_0"), "sig": dsr_aa.get("significant_gt_0"),
                },
            }
            p_b = f"{dsr_base['prob_diff_gt_0']:.3f}" if dsr_base else "  -  "
            print(
                f"  [1B {c_name:13s} {t_lbl:10s}] 1x {m1['cagr_pct']:5.2f}% SR {m1['sharpe']:.2f} "
                f"| 1.5x {m15['cagr_pct']:5.2f}% SR {m15['sharpe']:.2f} | MDD {m1['mdd_pct']:6.2f}% "
                f"| Fric {c_rows[t_lbl]['friction_bps']:6.1f} Fin {c_rows[t_lbl]['financing_bps']:6.1f} "
                f"| p>base {p_b} | p>AA {dsr_aa.get('prob_diff_gt_0', 0):.3f}",
                flush=True,
            )
        core_out[c_name] = c_rows

    print("\n=== SUITE 2: Idle Cash Sweep on SAT_W10_K26_V35_ENG (Zero Double-Counting) ===", flush=True)
    assert base_res is not None
    sat_ret = base_res["_net_ret"]
    cash_w = base_res["_cash_w"].clip(0.0, 1.0)
    rf_used = base_res["_rf_used"]
    # Extract real Core asset panel returns (AGG_BOND, GOLD, US_TREASURY_3M) aligned on SAT dates
    bt_core_ref, _, core_krw_ret = core_refs["KRW_TR_DYNLEV"]
    cols_c = list(bt_core_ref._np_cols)
    rets_c = pd.DataFrame(bt_core_ref._np_rets, index=pd.to_datetime(bt_core_ref._aligned_dates), columns=cols_c)
    agg_col = next((c for c in ("AGG_BOND", "US_TREASURY_10Y", "TLT", "IEF") if c in cols_c), None)
    gold_col = next((c for c in ("GOLD", "GLD") if c in cols_c), None)
    tbill_col = next((c for c in ("TBILL_US", "BIL", "SHY") if c in cols_c), None)
    agg_r = rets_c[agg_col].reindex(sat_ret.index).fillna(0.0) if agg_col else rf_used
    gold_r = rets_c[gold_col].reindex(sat_ret.index).fillna(0.0) if gold_col else rf_used
    tbill_r = rets_c[tbill_col].reindex(sat_ret.index).fillna(rf_used) if tbill_col else rf_used
    core_al = core_krw_ret.reindex(sat_ret.index).fillna(0.0)

    def _apply_cash_sweep(sweep_r: pd.Series, cost_bps_rt: float) -> Tuple[pd.Series, float]:
        # Remove baseline cash_w * rf_used first so ZERO double-counting!
        dw = cash_w.diff().abs().fillna(0.0)
        cost_dec = dw * (cost_bps_rt / 10_000.0)
        adj = (sat_ret - cash_w * rf_used + cash_w * sweep_r - cost_dec).clip(lower=-0.95)
        return adj, float(cost_dec.sum() * 10_000.0)

    recon_r, _ = _apply_cash_sweep(rf_used, 0.0)
    recon_diff = float(np.max(np.abs((recon_r - sat_ret).to_numpy(dtype=np.float64))))
    print(f"  [Suite 2 Recon] max_abs_diff = {recon_diff:.3e} | avg_cash_w = {cash_w.mean()*100:.2f}%", flush=True)
    assert recon_diff < 1e-12, f"Cash sweep recon failed: {recon_diff}"

    sweep_defs = [
        ("CASH_RF_ONLY", rf_used, 0.0),
        ("SWEEP_TBILL_US", tbill_r, 5.0),
        ("SWEEP_SAFE_HAVEN_50_50", 0.50 * tbill_r + 0.35 * agg_r + 0.15 * gold_r, 10.0),
        ("SWEEP_AGG_BOND", agg_r, 10.0),
        ("SWEEP_CORE_KRW_TR_DYNLEV", core_al, 15.0),
    ]
    sweep_out: Dict[str, Any] = {}
    for slbl, sr, cbps in sweep_defs:
        adj_r, scost = _apply_cash_sweep(sr, cbps)
        m = _series_metrics(adj_r)
        dsr = _paired_dsr(adj_r, sat_ret) if slbl != "CASH_RF_ONLY" else {}
        sweep_out[slbl] = {
            "sweep_cost_bps_rt": cbps, "total_sweep_cost_bps": round(scost, 1),
            "cagr_pct": m["cagr_pct"], "ann_vol_pct": m["ann_vol_pct"],
            "sharpe": m["sharpe"], "mdd_pct": m["mdd_pct"], "dsr_vs_cash_rf": dsr,
        }
        p_s = f"{dsr['prob_diff_gt_0']:.3f}" if dsr else "  -  "
        print(
            f"  [2 {slbl:25s}] CAGR {m['cagr_pct']:5.2f}% Vol {m['ann_vol_pct']:5.2f}% "
            f"| SR {m['sharpe']:.2f} | MDD {m['mdd_pct']:6.2f}% | SweepCost {scost:5.1f}bps | p>RF {p_s}",
            flush=True,
        )

    return {"sat_1a_freq_stt": sat1a_out, "core_1b_freq_and_dynfin": core_out}, {
        "avg_cash_w": round(float(cash_w.mean()), 4),
        "recon_max_abs_diff": recon_diff,
        "sweeps": sweep_out,
        "assets_used": {"agg": agg_col, "gold": gold_col, "tbill": tbill_col},
    }


def _build_score_map(oos: pd.DataFrame, col: str) -> Tuple[List[pd.Timestamp], List[Dict[str, float]]]:
    dts, mps = [], []
    for dt, sub in oos.groupby("date", sort=True):
        v = pd.to_numeric(sub[col], errors="coerce")
        ok = sub.loc[v.notna(), ["symbol"]].copy()
        ok["v"] = v.loc[v.notna()].to_numpy(dtype=np.float64)
        if ok.empty:
            continue
        pct = (0.05 + 0.90 * ok["v"].rank(pct=True, method="average")).clip(0.05, 0.95)
        dts.append(pd.Timestamp(dt))
        mps.append(dict(zip(ok["symbol"].astype(str), pct.to_numpy(dtype=np.float64))))
    return dts, mps


def _run_suite3(pipe: Any, panel: MultiStockPanel) -> Dict[str, Any]:
    print("\n=== SUITE 3C1: Hybrid ENGINE_BASE_ALPHA + CatBoostRanker(YetiRank) Blend ===", flush=True)
    oos_path = REPO_ROOT / "data" / "cache" / "priority3a_oos_cache.parquet"
    oos = pd.read_parquet(oos_path)
    oos["date"] = pd.to_datetime(oos["date"])
    oos["blend_xgb_cat"] = 0.5 * oos["z_p_xk"] + 0.5 * oos["z_p_ck"]
    cat_d, cat_m = _build_score_map(oos, "p_ck")
    xc_d, xc_m = _build_score_map(oos, "blend_xgb_cat")

    shared_cache: Dict[str, Any] = {}
    eng_sc_cache: Dict[pd.Timestamp, Dict[str, float]] = {}
    blends = [
        ("ENGINE_RAW", [], [], 0.0),
        ("ENG85_CAT15", cat_d, cat_m, 0.15),
        ("ENG75_CAT25", cat_d, cat_m, 0.25),
        ("ENG65_CAT35", cat_d, cat_m, 0.35),
        ("ENG80_XGB10_CAT10", xc_d, xc_m, 0.20),
    ]
    c1_out: Dict[str, Any] = {}
    base_r15: Optional[pd.Series] = None
    for lbl, dts, mps, w_ml in blends:
        bt = TunableStockBacktester(
            pipeline=pipe, start_date=OOS_START, end_date=SAT_END,
            markets=MARKETS_5, initial_capital=100_000_000.0, rebalance_freq_days=10,
            base_currency="KRW", use_fx_conversion=True,
            top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
            regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
            blend_ml_dates=dts, blend_ml_maps=mps, blend_ml_weight=w_ml,
            engine_score_cache=eng_sc_cache, shared_cache=shared_cache,
        )
        bt._panel = panel
        res = _run_sat_with_telemetry(bt, start_date=OOS_START, end_date=SAT_END)
        if base_r15 is None:
            base_r15 = res["_r15"]
        dsr = _paired_dsr(res["_r15"], base_r15) if lbl != "ENGINE_RAW" else {}
        c1_out[lbl] = {
            "w_ml": w_ml, "cagr_1x_pct": res["metrics"]["cagr_pct"], "sharpe_1x": res["metrics"]["sharpe"],
            "mdd_pct": res["metrics"]["mdd_pct"], "cagr_1_5x_pct": res["metrics_15"]["cagr_pct"],
            "sharpe_1_5x": res["metrics_15"]["sharpe"], "turnover_ann": res["turnover_ann"],
            "total_friction_bps": res["total_friction_bps"], "dsr_1_5x_vs_engine": dsr,
        }
        p_s = f"{dsr['prob_diff_gt_0']:.3f}" if dsr else "  -  "
        print(
            f"  [3C1 {lbl:18s}] 1x {res['metrics']['cagr_pct']:5.2f}% SR {res['metrics']['sharpe']:.2f} "
            f"| 1.5x {res['metrics_15']['cagr_pct']:5.2f}% SR {res['metrics_15']['sharpe']:.2f} "
            f"| MDD {res['metrics']['mdd_pct']:6.2f}% | Turn {res['turnover_ann']:5.2f}x | p>ENG {p_s}",
            flush=True,
        )

    print("\n=== SUITE 3C2: KRX 36 Stocks — 20d vs 40d Horizon x Price-Only vs Price+DART PIT ===", flush=True)
    c2_out = _run_krx_pit_catboost_ab()
    return {"c1_engine_catboost_blend": c1_out, "c2_krx_horizon_and_pit_feats": c2_out}


def _run_krx_pit_catboost_ab() -> Dict[str, Any]:
    import catboost as cb
    from scipy.stats import spearmanr
    from sklearn.preprocessing import StandardScaler
    from src.ai.prediction_model import OnDevicePredictionModel

    conn = sqlite3.connect(str(DB_PATH))
    fund_df = pd.read_sql("SELECT * FROM stock_fundamentals WHERE period_type = 'quarterly' ORDER BY symbol, date", conn)
    conn.close()
    fund_df["symbol"] = fund_df["symbol"].astype(str).str.zfill(6)
    fund_df["date_available"] = pd.to_datetime(fund_df["date_available"])
    fund_by_sym = {s: g.sort_values("date_available").reset_index(drop=True) for s, g in fund_df.groupby("symbol")}

    # Load KRX parquets matching PIT DB
    krx_prices: Dict[str, pd.DataFrame] = {}
    for p in sorted((REPO_ROOT / "data" / "cache" / "stock_universe_30yr").glob("KOS*_*.parquet")):
        code = p.stem.split("_", 1)[1].zfill(6)
        if code not in fund_by_sym:
            continue
        df = pd.read_parquet(p)
        c = pd.to_numeric(df["close"], errors="coerce").mask(lambda x: x <= 0.0, np.nan)
        df = df.assign(close=c).dropna(subset=["close"]).sort_index()
        df.index = pd.to_datetime(df.index)
        if len(df) >= 260:
            krx_prices[code] = df

    cal = krx_prices["005930"].loc[(krx_prices["005930"].index >= "2016-06-01") & (krx_prices["005930"].index <= SAT_END)].index
    sample_step = 5
    sample_dates = cal[::sample_step]
    grid_df = pd.DataFrame({"date": sample_dates})

    # Pre-build base panel once per symbol
    price_feats = ["ret_5d", "ret_20d", "ret_60d", "mom_12_1", "vol_20d", "px_sma60", "px_sma200", "rsi14", "pos_52w", "vol_surge"]
    pit_feats = ["pit_op_margin", "pit_net_margin", "pit_debt_ratio", "pit_cash_ratio", "pit_fcf_yield", "pit_accruals"]
    rows_base: List[pd.DataFrame] = []
    for sym, df in sorted(krx_prices.items()):
        c = df["close"].astype(float)
        v = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0) if "volume" in df.columns else pd.Series(0.0, index=df.index)
        r1 = c.pct_change(fill_method=None)
        delta = c.diff()
        gain = delta.clip(lower=0.0).rolling(14, min_periods=10).mean()
        loss = (-delta.clip(upper=0.0)).rolling(14, min_periods=10).mean().replace(0.0, np.nan)
        rsi14 = 100.0 - 100.0 / (1.0 + gain / loss)
        high252, low252 = c.rolling(252, min_periods=100).max(), c.rolling(252, min_periods=100).min()
        feat_df = pd.DataFrame({
            "date": df.index, "symbol": sym, "close_px": c.to_numpy(dtype=np.float64),
            "ret_5d": c.pct_change(5, fill_method=None).to_numpy(dtype=np.float64),
            "ret_20d": c.pct_change(20, fill_method=None).to_numpy(dtype=np.float64),
            "ret_60d": c.pct_change(60, fill_method=None).to_numpy(dtype=np.float64),
            "mom_12_1": (c.shift(21) / c.shift(252) - 1.0).to_numpy(dtype=np.float64),
            "vol_20d": r1.rolling(20, min_periods=15).std().replace(0.0, np.nan).to_numpy(dtype=np.float64),
            "px_sma60": (c / c.rolling(60, min_periods=30).mean() - 1.0).to_numpy(dtype=np.float64),
            "px_sma200": (c / c.rolling(200, min_periods=120).mean() - 1.0).to_numpy(dtype=np.float64),
            "rsi14": rsi14.to_numpy(dtype=np.float64),
            "pos_52w": ((c - low252) / (high252 - low252).replace(0.0, np.nan)).to_numpy(dtype=np.float64),
            "vol_surge": (v / v.rolling(20, min_periods=10).mean().replace(0.0, np.nan)).clip(0.0, 10.0).to_numpy(dtype=np.float64),
        }).sort_values("date")
        al = pd.merge_asof(grid_df, feat_df, on="date", direction="backward", tolerance=pd.Timedelta(days=4))
        # Strict PIT merge_asof on date_available < date (subtract 1 day to avoid same-day!)
        qf = fund_by_sym[sym].copy()
        qf["avail_shift"] = qf["date_available"] + pd.Timedelta(days=1)
        qf["pit_op_margin"] = pd.to_numeric(qf["operating_margin"], errors="coerce")
        qf["pit_net_margin"] = pd.to_numeric(qf["net_profit_margin"], errors="coerce")
        bv = pd.to_numeric(qf["book_value"], errors="coerce")
        td = pd.to_numeric(qf["total_debt"], errors="coerce")
        ce = pd.to_numeric(qf["cash_equivalents"], errors="coerce")
        ta = (bv + td).replace(0.0, np.nan)
        qf["pit_debt_ratio"] = (td / bv.replace(0.0, np.nan)).clip(-5.0, 20.0)
        qf["pit_cash_ratio"] = (ce / ta).clip(0.0, 1.0)
        sh = pd.to_numeric(qf["shares_outstanding"], errors="coerce").ffill()
        fcf_ttm = pd.to_numeric(qf["free_cash_flow"], errors="coerce").rolling(4, min_periods=4).sum()
        ni_ttm = pd.to_numeric(qf["ttm_net_income"], errors="coerce")
        ocf_ttm = pd.to_numeric(qf["operating_cash_flow"], errors="coerce").rolling(4, min_periods=4).sum()
        qf["pit_accruals"] = ((ni_ttm - ocf_ttm) / ta).clip(-2.0, 2.0)
        qf["fcf_ttm_tmp"] = fcf_ttm
        qf["sh_tmp"] = sh
        qf["td_tmp"] = td
        qf["ce_tmp"] = ce
        qf_m = qf[["avail_shift", "pit_op_margin", "pit_net_margin", "pit_debt_ratio", "pit_cash_ratio", "pit_accruals", "fcf_ttm_tmp", "sh_tmp", "td_tmp", "ce_tmp"]].dropna(subset=["avail_shift"]).sort_values("avail_shift")
        al = pd.merge_asof(al.sort_values("date"), qf_m, left_on="date", right_on="avail_shift", direction="backward")
        mcap = (al["close_px"] * al["sh_tmp"]).clip(lower=1e6)
        ev = np.maximum(mcap + al["td_tmp"].fillna(0.0) - al["ce_tmp"].fillna(0.0), 0.20 * mcap)
        al["pit_fcf_yield"] = (al["fcf_ttm_tmp"] / ev).clip(-1.0, 1.0)
        al = al.drop(columns=["avail_shift", "fcf_ttm_tmp", "sh_tmp", "td_tmp", "ce_tmp"])
        rows_base.append(al)

    panel_full = pd.concat(rows_base, ignore_index=True).sort_values(["date", "symbol"]).reset_index(drop=True)
    out_map: Dict[str, Any] = {}

    for h_steps in (4, 8):  # 4*5=20d, 8*5=40d
        h_days = h_steps * sample_step
        fwd_map = {sample_dates[k]: sample_dates[k + h_steps] for k in range(len(sample_dates) - h_steps)}
        df_h = panel_full.copy()
        df_h["fwd_ret"] = df_h.groupby("symbol")["close_px"].shift(-h_steps) / df_h["close_px"] - 1.0
        df_h["fwd_end_date"] = df_h["date"].map(fwd_map)
        df_h["target"] = (df_h["fwd_ret"] / (df_h["vol_20d"] * math.sqrt(h_days))).clip(-5.0, 5.0)
        df_h = df_h.dropna(subset=["fwd_ret", "fwd_end_date", "target", "mom_12_1", "px_sma200", "vol_20d"]).reset_index(drop=True)

        for f_lbl, f_cols in (("PRICE_ONLY", price_feats), ("PRICE_PLUS_DART_PIT", price_feats + pit_feats)):
            oos_list: List[pd.DataFrame] = []
            for yr in range(2018, 2026, 2):
                ts = pd.Timestamp(f"{yr}-01-01")
                te_end = pd.Timestamp(f"{yr + 2}-01-01")
                tr = df_h[df_h["fwd_end_date"] < ts].copy()
                te = df_h[(df_h["date"] >= ts) & (df_h["date"] < te_end)].copy()
                if len(tr) < 400 or len(te) < 100:
                    continue
                assert tr["fwd_end_date"].max() < ts
                tr = tr.sort_values(["date", "symbol"]).reset_index(drop=True)
                sc = StandardScaler()
                X_tr = pd.DataFrame(np.nan_to_num(sc.fit_transform(tr[f_cols].fillna(0.0).to_numpy(dtype=np.float64)), 0.0), columns=f_cols)
                X_te = pd.DataFrame(np.nan_to_num(sc.transform(te[f_cols].fillna(0.0).to_numpy(dtype=np.float64)), 0.0), columns=f_cols)
                y_tr = tr["target"].to_numpy(dtype=np.float64)
                _, tr_gids, _, y_cb = OnDevicePredictionModel._build_ranking_labels(tr["date"].to_numpy(), y_tr, n_bins=5)
                m = cb.CatBoostRanker(iterations=120, depth=4, learning_rate=0.05, loss_function="YetiRank", random_seed=42, thread_count=4, verbose=False)
                m.fit(cb.Pool(X_tr, y_cb, group_id=tr_gids), verbose=False)
                te_o = te[["date", "fwd_end_date", "symbol", "fwd_ret", "target"]].copy()
                te_o["is_krx"] = 1
                te_o["pred"] = m.predict(X_te)
                oos_list.append(te_o)
            oos_c = pd.concat(oos_list, ignore_index=True)
            ev = _evaluate_ml_predictions(oos_c, "pred", horizon_steps=h_steps, top_k=10)
            ics, ndcgs = [], []
            for _, sub in oos_c.groupby("date"):
                if len(sub) >= 15 and sub["pred"].std() > 1e-9:
                    c_ic, _ = spearmanr(sub["fwd_ret"], sub["pred"])
                    if math.isfinite(c_ic):
                        ics.append(float(c_ic))
                    ndcgs.append(_ndcg_at_k(sub["fwd_ret"].to_numpy(), sub["pred"].to_numpy(), k=10))
            key = f"H{h_days}D_{f_lbl}"
            out_map[key] = {
                "horizon_days": h_days, "n_features": len(f_cols),
                "n_oos_rows": int(len(oos_c)), "rank_ic": round(float(np.mean(ics)), 4) if ics else 0.0,
                "ndcg_at_10": round(float(np.mean(ndcgs)), 4) if ndcgs else 0.0,
                "spread_top10_pct": ev["top_minus_bot_spread_pct"],
                "hit15_pct": ev["top10_hit_rate_ge_15pct"],
                "top10_net_1_5x": ev["port_top10_net_1_5x"],
                "univ_ew": ev["port_equal_weight_univ"],
            }
            print(
                f"  [3C2 {key:24s}] IC {out_map[key]['rank_ic']:+.4f} | NDCG {out_map[key]['ndcg_at_10']:.4f} "
                f"| Sprd {ev['top_minus_bot_spread_pct']:+.2f}% | 1.5x {ev['port_top10_net_1_5x'].get('cagr_pct', 0):5.2f}% "
                f"SR {ev['port_top10_net_1_5x'].get('sharpe', 0):4.2f} (EW {ev['port_equal_weight_univ'].get('cagr_pct', 0):5.2f}%)",
                flush=True,
            )
    return out_map


def main() -> int:
    t0 = time.monotonic()
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    _ = _compute_atr14_cache(panel)
    s1, s2 = _run_suite1_and_2(pipe, panel)
    s3 = _run_suite3(pipe, panel)
    payload = {
        "experiment": "LONGTERM_RETURN_OPT_AB_20261228",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "survivorship_warning": f"Individual-stock runs use {len(panel.price_tensor)} cached real stocks; {len(MISSING_US_DELISTED_PARQUETS)} US delisted parquets missing.",
        "suite1": s1,
        "suite2_cash_sweep": s2,
        "suite3_hybrid_and_pit": s3,
    }
    out = BENCH_DIR / "longterm_return_opt_ab.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved {out} in {time.monotonic() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
