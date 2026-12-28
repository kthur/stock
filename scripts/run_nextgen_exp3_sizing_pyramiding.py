"""
scripts/run_nextgen_exp3_sizing_pyramiding.py — Next-Gen Experiment 3 (SHADOW_ONLY).

Tests asymmetric sizing & winner-only pyramiding with FIXED validated exit (-8.5% SL / -25% trailing)
and DAILY_1_20X_TO_1_00X drift trimming on SAT_W10_K26_V35_ENG (2000-03 ~ 2026-08):
  - BASE_ENG (parity verified max_abs_diff < 1e-12)
  - CONV_TILT_TOP3_1_25X (rank top-3 tilted 1.25x, renormalized to identical gross)
  - CONV_TILT_TOP5_1_50X (rank top-5 tilted 1.50x, renormalized to identical gross)
  - PYRAMID_UP10_ADD25 (winner >= +10% & 20d high -> T+1 +25% add-on up to 1.0x cap, exact buy friction)
  - PYRAMID_UP15_ADD35 (winner >= +15% & 20d high -> T+1 +35% add-on up to 1.2x cap)
  - TILT_PLUS_PYRAMID (CONV_TILT_TOP3_1_25X + PYRAMID_UP10_ADD25)

Outputs: benchmarks/nextgen_exp3_sizing_pyramiding.json
"""

from __future__ import annotations

import json
import math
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

from scripts.run_longterm_return_opt_ab import (
    MARKETS_5,
    VOL_CAPS_35,
    _paired_dsr,
    _run_sat_with_telemetry,
)
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    MISSING_US_DELISTED_PARQUETS,
    SAT_END,
    SAT_START_FULL,
    ResearchStockBacktester,
    _apply_stock_cost_stress,
    _load_shared_stock_panel,
    _series_metrics,
)
from src.backtest.historical_stock_universe_backtester import (
    _resolve_causal_adv,
    _resolve_causal_fx_rate,
    apply_gatheral_impact_and_adv_cap,
    normalize_market,
)
from src.risk.barbell_drift_trim import compute_daily_drift_trim_orders


def _run_sizing_variant(
    bt: ResearchStockBacktester,
    *,
    tilt_top_n: int = 0,
    tilt_mult: float = 1.0,
    pyramid_gain_pct: Optional[float] = None,
    pyramid_add_frac: float = 0.25,
    pyramid_cap_mult: float = 1.00,
    use_drift_trim: bool = False,
) -> Dict[str, Any]:
    p = bt.load_panel()
    date_mask = (p.dates >= pd.to_datetime(SAT_START_FULL)) & (p.dates <= pd.to_datetime(SAT_END))
    sim_dates = p.dates[date_mask]
    has_fx = bool(bt.use_fx_conversion and p.fx_matrix is not None and not p.fx_matrix.empty and hasattr(p, "get_fx_returns_matrix"))
    local_r = p.get_returns_matrix(horizon=1)
    if has_fx:
        fx_r_df = p.get_fx_returns_matrix(horizon=1, base_currency=bt.base_currency)
        rets_df = ((1.0 + local_r) * (1.0 + fx_r_df) - 1.0).replace([np.inf, -np.inf], 0.0).fillna(0.0)
    else:
        fx_r_df = pd.DataFrame(0.0, index=local_r.index, columns=local_r.columns)
        rets_df = local_r
    trading_dates = pd.DatetimeIndex(sorted({d for frame in p.price_tensor.values() for d in frame.index}))
    sim_dates = sim_dates[:1].union(sim_dates[1:].intersection(trading_dates))

    close_dicts: Dict[str, Dict[pd.Timestamp, float]] = {}
    hi20_dicts: Dict[str, Dict[pd.Timestamp, float]] = {}
    for sk, dfk in p.price_tensor.items():
        if dfk is not None and not dfk.empty and "close" in dfk.columns:
            c_s = pd.to_numeric(dfk["close"], errors="coerce")
            close_dicts[sk] = dict(zip(dfk.index, c_s.to_numpy(dtype=np.float64)))
            if pyramid_gain_pct is not None:
                hi20_s = c_s.rolling(20, min_periods=10).max()
                hi20_dicts[sk] = dict(zip(dfk.index, hi20_s.to_numpy(dtype=np.float64)))

    fx_memo: Dict[Tuple[str, pd.Timestamp, bool], float] = {}
    def _fx(sym_k: str, dt_k: pd.Timestamp, allow_same: bool = True) -> float:
        k = (sym_k, dt_k, allow_same)
        v = fx_memo.get(k)
        if v is None:
            v = _resolve_causal_fx_rate(p, sym_k, dt_k, base_currency=bt.base_currency, allow_same_day=allow_same)
            fx_memo[k] = v
        return v

    def _trade_cost(sym: str, dw: float, is_sell: bool, cur_date: pd.Timestamp, pre_fee_eq: float, cur_eq: float) -> Tuple[float, float, float]:
        if dw <= 1e-6:
            return 0.0, 0.0, 0.0
        mkt_s = normalize_market(p.market_map.get(sym, "SP500"))
        fc = bt.MARKET_FRICTIONS.get(mkt_s, bt.MARKET_FRICTIONS["SP500"])
        adv = _resolve_causal_adv(p, sym, cur_date, default=1e7)
        if not math.isfinite(adv) or adv <= 0:
            adv = 1e7
        fx_b = _resolve_causal_fx_rate(p, sym, cur_date, base_currency=bt.base_currency, fric_cfg=fc) if bt.use_fx_conversion else float(fc.get("fx_to_krw", 1200.0))
        exec_d, _, imp = apply_gatheral_impact_and_adv_cap(
            target_delta_krw=dw * pre_fee_eq, adv_20d_krw=max(100.0, adv * fx_b),
            annual_vol=fc.get("base_volatility", 0.25), max_adv_participation=bt.max_adv_participation, kappa=bt.gatheral_kappa,
        )
        stt = fc["sell_stt_rate"] if is_sell else 0.0
        cost = exec_d * (stt + fc["brokerage_fee_rate"] + fc["base_half_spread"]) + imp
        return exec_d / pre_fee_eq, cost, (cost / max(1.0, cur_eq)) * 10_000.0

    # Tilt wrapper on allocate_portfolio (strictly preserves gross exposure and sector caps)
    orig_alloc = bt.allocate_portfolio
    def _tilted_alloc(*args, **kwargs):
        raw_t, exec_w, turn, fbps = orig_alloc(*args, **kwargs)
        if tilt_top_n <= 0 or tilt_mult <= 1.0 or len(exec_w) <= tilt_top_n:
            return raw_t, exec_w, turn, fbps
        cur_dt = kwargs.get("date")
        reg = kwargs.get("regime")
        gross = sum(exec_w.values())
        if gross <= 1e-4:
            return raw_t, exec_w, turn, fbps
        sc = bt.compute_alpha_scores(cur_dt, reg, panel=p)
        ranked = sorted(exec_w.keys(), key=lambda s: sc.get(s, 0.0), reverse=True)
        top_set = set(ranked[:tilt_top_n])
        tilted = {s: min(bt.max_stock_weight * 1.15, w * (tilt_mult if s in top_set else 1.0)) for s, w in exec_w.items()}
        tsum = sum(tilted.values())
        if tsum > 1e-6:
            tilted = {s: w * (gross / tsum) for s, w in tilted.items()}
        # Re-execute via engine friction model from kwargs["current_weights"]
        curr_in = kwargs.get("current_weights") or {}
        exec_new, turn_new, fbps_new = bt._execute_rebalance_orders(
            target_weights=tilted, current_weights=curr_in, date=cur_dt,
            portfolio_value=kwargs.get("portfolio_value", bt.initial_capital), panel=p,
            cooldown_symbols=kwargs.get("cooldown_symbols"), locked_symbols=kwargs.get("locked_symbols"),
            cash_limit=kwargs.get("cash_limit"),
        )
        return tilted, exec_new, turn_new, fbps_new

    try:
        setattr(p, "_immutable_sim_cache", True)
    except Exception:
        pass
    bt._sim_regime_cache = {}
    ret_idx_map = {dt: pos for pos, dt in enumerate(rets_df.index)}
    ret_col_map = {c: pos for pos, c in enumerate(rets_df.columns)}
    ret_mat = rets_df.to_numpy(dtype=np.float64)
    fx_mat = fx_r_df.to_numpy(dtype=np.float64) if has_fx else None

    eff_sl, eff_trail = float(bt.stop_loss_pct), float(bt.trailing_stop_pct)
    eq = prev_pre_fee = bt.initial_capital
    cur_h: Dict[str, float] = {}
    entry_p: Dict[str, float] = {}
    peak_p: Dict[str, float] = {}
    last_p: Dict[str, float] = {}
    stop_cd: Dict[str, int] = {}
    pending_stops: set = set()
    pending_trims: Dict[str, float] = {}
    pending_pyrs: set = set()
    pyramided_once: set = set()
    pending_redeploy_w = 0.0
    last_rebal_idx = -999
    pyr_count = 0
    max_w = 0.0
    daily_rets, fbps_list, turn_list = [], [], []
    trade_rets: List[float] = []

    for i in range(1, len(sim_dates)):
        cur_dt, prev_dt = sim_dates[i], sim_dates[i - 1]
        open_eq = eq
        r_i = ret_idx_map.get(cur_dt)
        pos_val = {}
        delisted = set()
        for sym, w in cur_h.items():
            val = w * prev_pre_fee
            meta = p.delisting_registry.get(sym)
            if meta and meta.delisting_date is not None and prev_dt < meta.delisting_date <= cur_dt:
                dm = bt._delisting_value_multiplier(sym, meta, p, prev_dt)
                c_i = ret_col_map.get(sym)
                fx_v = float(fx_mat[r_i, c_i]) if (fx_mat is not None and r_i is not None and c_i is not None) else 0.0
                pos_val[sym] = val * dm * (1.0 + fx_v)
                delisted.add(sym)
            else:
                c_i = ret_col_map.get(sym)
                rt = float(ret_mat[r_i, c_i]) if (r_i is not None and c_i is not None) else 0.0
                pos_val[sym] = val * (1.0 + rt)
        open_cash = open_eq - prev_pre_fee * sum(cur_h.values())
        eff_rf = bt.risk_free_rate
        if bt._causal_us3m_series is not None:
            try:
                prf = bt._causal_us3m_series.asof(prev_dt)
                if prf is not None and math.isfinite(float(prf)):
                    eff_rf = float(prf)
            except Exception:
                pass
        eq = open_cash * (1.0 + eff_rf / 252.0) + sum(pos_val.values())
        pre_fee = eq
        cur_h = {s: v / pre_fee for s, v in pos_val.items() if s not in delisted and v > 0}
        for s in delisted:
            entry_p.pop(s, None)
            peak_p.pop(s, None)
            last_p.pop(s, None)
            pending_stops.discard(s)
            pending_trims.pop(s, None)
            pending_pyrs.discard(s)
            pyramided_once.discard(s)

        turn_t = fbps_t = fcost_t = newly_freed = 0.0
        stops_today = set(pending_stops)
        is_rebal = (i - last_rebal_idx >= bt.rebalance_freq_days) or (i == 1)

        for sym in list(cur_h.keys()):
            cm = close_dicts.get(sym)
            if cm is None:
                continue
            pr = cm.get(cur_dt)
            if pr is None or not (math.isfinite(float(pr)) and float(pr) > 0):
                continue
            p_cur = float(pr) * (_fx(sym, cur_dt, True) if has_fx else 1.0)
            pe = entry_p.get(sym, p_cur)
            pp = last_p.get(sym, pe)
            pk = max(peak_p.get(sym, pe), p_cur)
            peak_p[sym] = pk
            last_p[sym] = p_cur

            if sym in pending_stops:
                cw = cur_h.get(sym, 0.0)
                adw, sc, fb = _trade_cost(sym, cw, True, cur_dt, pre_fee, eq)
                fcost_t += sc
                fbps_t += fb
                turn_t += adw
                newly_freed += adw
                stop_cd[sym] = i + max(5, bt.rebalance_freq_days // 2)
                if cw - adw <= 1e-6:
                    if pe > 0:
                        trade_rets.append(p_cur / pe - 1.0)
                    pending_stops.discard(sym)
                    pending_trims.pop(sym, None)
                    pending_pyrs.discard(sym)
                    pyramided_once.discard(sym)
                    cur_h.pop(sym, None)
                    entry_p.pop(sym, None)
                    peak_p.pop(sym, None)
                    last_p.pop(sym, None)
                else:
                    cur_h[sym] = cw - adw
                continue

            if not is_rebal and sym in pending_trims:
                sw = pending_trims.pop(sym)
                cw = cur_h.get(sym, 0.0)
                adw, sc, fb = _trade_cost(sym, min(cw, sw), True, cur_dt, pre_fee, eq)
                fcost_t += sc
                fbps_t += fb
                turn_t += adw
                cur_h[sym] = max(0.0, cw - adw)
            else:
                pending_trims.pop(sym, None)

            if not is_rebal and sym in pending_pyrs:
                pending_pyrs.discard(sym)
                cw = cur_h.get(sym, 0.0)
                cash_avail = max(0.0, (eq - pre_fee * sum(cur_h.values()) - fcost_t) / max(1.0, pre_fee))
                cap_w = bt.max_stock_weight * pyramid_cap_mult
                add_w = min(cw * pyramid_add_frac, max(0.0, cap_w - cw), cash_avail)
                if add_w > 0.005:
                    adw, bc, fb = _trade_cost(sym, add_w, False, cur_dt, pre_fee, eq)
                    if adw > 1e-5:
                        nw = cw + adw
                        entry_p[sym] = (cw * pe + adw * p_cur) / nw
                        cur_h[sym] = nw
                        fcost_t += bc
                        fbps_t += fb
                        turn_t += adw
                        pyramided_once.add(sym)
                        pyr_count += 1

            trig = (
                (eff_sl > 0 and p_cur < pe * (1.0 - eff_sl))
                or (eff_sl > 0 and pp > 0 and p_cur < pp * (1.0 - max(0.10, 2.0 * eff_sl)))
                or (eff_trail > 0 and p_cur < pk * (1.0 - eff_trail) and pk > pe * (1.0 + max(0.10, eff_trail)))
            )
            if trig:
                pending_stops.add(sym)
            elif pyramid_gain_pct is not None and sym not in pyramided_once and pe > 0 and (p_cur / pe - 1.0) >= pyramid_gain_pct:
                h20 = hi20_dicts.get(sym, {}).get(cur_dt)
                if h20 is not None and float(pr) >= float(h20) * 0.999 and cur_h.get(sym, 0.0) < bt.max_stock_weight * pyramid_cap_mult - 0.005:
                    pending_pyrs.add(sym)

        if not bt.disable_intra_redeploy and not is_rebal and pending_redeploy_w >= 0.01 and (i - last_rebal_idx) <= max(1, bt.rebalance_freq_days - 2):
            reg_r, is_c_r, mac_r = bt.classify_2d_regime(cur_dt, panel=p)
            if is_c_r or ("CRISIS" in str(reg_r).upper()):
                pending_redeploy_w = 0.0
            else:
                act_r = p.get_active_symbols(cur_dt)
                tr_r = bt.compute_sma_200_trend(cur_dt, panel=p) if bt.enable_sma200_gating else {s: True for s in act_r}
                mp_r = (sum(1 for s in act_r if tr_r.get(s, False)) / len(act_r)) if act_r else 0.50
                mr_r = float(mac_r.get("ret_20d", 0.0) or 0.0) if isinstance(mac_r, dict) else 0.0
                mv_r = float(mac_r.get("vol_20d", 0.15) or 0.15) if isinstance(mac_r, dict) else 0.15
                ru = str(reg_r).upper()
                rs_r = {"BULL_LOW_VOL": 1.00, "BULL_HIGH_VOL": 0.95, "SIDEWAYS_LOW_VOL": 0.92}.get(ru, 0.0) if (ru in ("BULL_LOW_VOL", "BULL_HIGH_VOL", "SIDEWAYS_LOW_VOL") and mr_r > 0 and mp_r >= 0.55 and mv_r < 0.24) else 0.0
                cg = sum(cur_h.values())
                dw = min(pending_redeploy_w, max(0.0, rs_r - cg), max(0.0, 1.0 - cg)) if rs_r >= 0.80 else 0.0
                if dw >= 0.01:
                    sc_r = bt.compute_alpha_scores(cur_dt, reg_r, panel=p, regime_probs=(mac_r.get("regime_probs") if isinstance(mac_r, dict) else None))
                    ek = max(int(bt.top_k), 26)
                    if ek * bt.max_stock_weight <= 1.0 + 1e-6:
                        ek = max(ek, int(math.ceil(1.20 / max(bt.max_stock_weight, 0.01))))
                    elig = sorted([(s, sc) for s, sc in sc_r.items() if stop_cd.get(s, -1) <= i and (not bt.enable_sma200_gating or tr_r.get(s, False))], key=lambda x: x[1], reverse=True)[:ek]
                    rd_cap = min(bt.max_stock_weight, max(0.032, bt.max_stock_weight - 0.0065)) if bt.max_stock_weight <= 0.15 else bt.max_stock_weight
                    rtw = {hs: min(rd_cap, float(hw)) for hs, hw in cur_h.items()}
                    sc_cur: Dict[str, float] = {}
                    for hs, hw in rtw.items():
                        sc_cur[p.sector_map.get(hs, "Industrials")] = sc_cur.get(p.sector_map.get(hs, "Industrials"), 0.0) + hw
                    sc_cap = max(0.0, bt.max_sector_weight - 0.008) if bt.max_sector_weight <= 0.35 else float(bt.max_sector_weight)
                    rem = dw
                    for cs, _ in [(x, y) for x, y in elig if x not in cur_h]:
                        if rem <= 1e-6:
                            break
                        csec = p.sector_map.get(cs, "Industrials")
                        aw = min(rem, max(0.0, rd_cap - rtw.get(cs, 0.0)), max(0.0, sc_cap - sc_cur.get(csec, 0.0)))
                        if aw > 1e-6:
                            rtw[cs] = rtw.get(cs, 0.0) + aw
                            sc_cur[csec] = sc_cur.get(csec, 0.0) + aw
                            rem -= aw
                    if sum(rtw.values()) > cg + 1e-5:
                        ph, pep, ppk = dict(cur_h), dict(entry_p), dict(peak_p)
                        exr, rturn, rfb = bt._execute_rebalance_orders(
                            target_weights=rtw, current_weights=cur_h, date=cur_dt, portfolio_value=eq, panel=p,
                            cooldown_symbols={s for s, ui in stop_cd.items() if ui > i}, locked_symbols=stops_today,
                            cash_limit=eq - pre_fee * sum(cur_h.values()) - fcost_t,
                        )
                        cur_h = exr
                        for s, nw in exr.items():
                            ow = ph.get(s, 0.0)
                            pr = close_dicts.get(s, {}).get(cur_dt)
                            px = float(pr) * (_fx(s, cur_dt, True) if has_fx else 1.0) if (pr is not None and math.isfinite(float(pr)) and float(pr) > 0) else None
                            if ow > 1e-6 and s in pep:
                                entry_p[s] = (ow * pep[s] + (nw - ow) * px) / nw if (nw > ow + 1e-6 and px) else pep[s]
                                peak_p[s] = max(ppk.get(s, entry_p[s]), px or ppk.get(s, entry_p[s]))
                            elif px is not None:
                                entry_p[s] = peak_p[s] = px
                            if px is not None:
                                last_p[s] = px
                        turn_t += rturn
                        fbps_t += rfb
                        fcost_t += (rfb / 10_000.0) * eq
                        pending_redeploy_w = max(0.0, pending_redeploy_w - rturn)
                    else:
                        pending_redeploy_w = 0.0
                else:
                    pending_redeploy_w = 0.0

        if not is_rebal and newly_freed > 0:
            pending_redeploy_w += newly_freed

        if is_rebal:
            pending_redeploy_w = 0.0
            pending_trims.clear()
            pending_pyrs.clear()
            reg, is_c, mac = bt.classify_2d_regime(cur_dt, panel=p)
            bt._last_macro_state = mac
            unr: Dict[str, float] = {}
            for s in cur_h:
                ep = entry_p.get(s)
                dfs = p.price_tensor.get(s)
                if ep and ep > 0 and dfs is not None:
                    dfp = dfs[dfs.index < cur_dt]
                    if not dfp.empty:
                        pv = float(dfp["close"].iloc[-1])
                        if math.isfinite(pv) and pv > 0:
                            unr[s] = (pv * (_fx(s, cur_dt, False) if has_fx else 1.0) / ep) - 1.0
            _, exw, tn, fb = _tilted_alloc(
                date=cur_dt, current_weights=cur_h, regime=reg, is_crisis=is_c, panel=p,
                portfolio_value=eq, macro=mac, unrealized_returns=unr,
                cooldown_symbols={s for s, ui in stop_cd.items() if ui > i} | stops_today,
                locked_symbols=stops_today, cash_limit=eq - pre_fee * sum(cur_h.values()) - fcost_t,
            )
            turn_t += tn
            fbps_t += fb
            fcost_t += (fb / 10_000.0) * eq
            ph, pep, ppk = dict(cur_h), dict(entry_p), dict(peak_p)
            for s, ow in ph.items():
                if ow > 1e-6 and exw.get(s, 0.0) <= 1e-6 and s in pep:
                    pr = close_dicts.get(s, {}).get(cur_dt)
                    if pr is not None and math.isfinite(float(pr)) and float(pr) > 0:
                        trade_rets.append((float(pr) * (_fx(s, cur_dt, True) if has_fx else 1.0)) / pep[s] - 1.0)
                    pyramided_once.discard(s)
            cur_h = exw
            nep, npk, nlp = {}, {}, {}
            for s, nw in exw.items():
                ow = ph.get(s, 0.0)
                pr = close_dicts.get(s, {}).get(cur_dt)
                px = float(pr) * (_fx(s, cur_dt, True) if has_fx else 1.0) if (pr is not None and math.isfinite(float(pr)) and float(pr) > 0) else None
                if ow > 1e-6 and s in pep:
                    eps = (ow * pep[s] + (nw - ow) * px) / nw if (nw > ow + 1e-6 and px) else pep[s]
                    nep[s] = eps
                    npk[s] = max(ppk.get(s, eps), px) if px else ppk.get(s, eps)
                    nlp[s] = px if px else last_p.get(s, eps)
                elif px is not None:
                    nep[s] = npk[s] = nlp[s] = px
            entry_p, peak_p, last_p = nep, npk, nlp
            last_rebal_idx = i
        elif use_drift_trim:
            pending_trims.update(
                compute_daily_drift_trim_orders(cur_h, bt.max_stock_weight, trigger_mult=1.20, target_mult=1.00, locked_symbols=pending_stops)
            )

        eq -= fcost_t
        daily_rets.append(eq / open_eq - 1.0)
        prev_pre_fee = pre_fee
        pending_stops.intersection_update(cur_h)
        if cur_h:
            max_w = max(max_w, max(cur_h.values()))
        turn_list.append(turn_t)
        fbps_list.append(fbps_t)

    bt._sim_regime_cache = None
    try:
        setattr(p, "_immutable_sim_cache", False)
    except Exception:
        pass
    idx = sim_dates[1:]
    nr = pd.Series(daily_rets, index=idx)
    fb_s = pd.Series(fbps_list, index=idx)
    r15 = _apply_stock_cost_stress(nr, fb_s, extra_mult=0.5)
    m = _series_metrics(nr, rf_annual=bt.risk_free_rate)
    m15 = _series_metrics(r15, rf_annual=bt.risk_free_rate)
    ta = np.asarray(trade_rets, dtype=np.float64)
    wins = ta[ta > 0]
    losses = ta[ta <= 0]
    payoff = round(float(abs(wins.mean() / losses.mean())), 2) if (len(wins) and len(losses) and abs(losses.mean()) > 1e-9) else 0.0
    return {
        "metrics": m, "metrics_15": m15,
        "turnover_ann": round(float(sum(turn_list) / (len(nr) / 252.0)), 2),
        "total_friction_bps": round(float(fb_s.sum()), 1),
        "max_obs_w": round(max_w, 4), "pyramid_count": pyr_count, "payoff_ratio": payoff,
        "_nr": nr, "_r15": r15,
    }


def main() -> int:
    t0 = time.monotonic()
    print("\n=== NEXT-GEN EXP 3: Conviction Tilt & Winner Pyramiding (2000-03 ~ 2026-08) ===", flush=True)
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    shared_cache: Dict[str, Any] = {}
    variants = [
        ("BASE_ENG", {}),
        ("CONV_TILT_TOP3_1_25X", dict(tilt_top_n=3, tilt_mult=1.25, use_drift_trim=True)),
        ("CONV_TILT_TOP5_1_50X", dict(tilt_top_n=5, tilt_mult=1.50, use_drift_trim=True)),
        ("PYRAMID_UP10_ADD25", dict(pyramid_gain_pct=0.10, pyramid_add_frac=0.25, pyramid_cap_mult=1.00, use_drift_trim=True)),
        ("PYRAMID_UP15_ADD35", dict(pyramid_gain_pct=0.15, pyramid_add_frac=0.35, pyramid_cap_mult=1.20, use_drift_trim=True)),
        ("TILT3_PLUS_PYR10", dict(tilt_top_n=3, tilt_mult=1.25, pyramid_gain_pct=0.10, pyramid_add_frac=0.25, pyramid_cap_mult=1.00, use_drift_trim=True)),
    ]
    out_map: Dict[str, Any] = {}
    r15_map: Dict[str, pd.Series] = {}
    for lbl, kw in variants:
        bt = ResearchStockBacktester(
            pipeline=pipe, start_date=SAT_START_FULL, end_date=SAT_END, markets=MARKETS_5,
            initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
            top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
            regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False, shared_cache=shared_cache,
        )
        bt._panel = panel
        r = _run_sizing_variant(bt, **kw)
        if lbl == "BASE_ENG":
            ref = _run_sat_with_telemetry(bt)
            cp = ref["_net_ret"].index.intersection(r["_nr"].index)
            pdiff = float(np.max(np.abs(ref["_net_ret"].loc[cp].to_numpy() - r["_nr"].loc[cp].to_numpy())))
            print(f"  [Parity] BASE_ENG max_abs_diff = {pdiff:.3e} (CAGR={r['metrics']['cagr_pct']:.2f}%)", flush=True)
            assert pdiff < 1e-12, f"Parity failed: {pdiff}"
        r15_map[lbl] = r["_r15"]
        out_map[lbl] = {
            "cagr_1x_pct": r["metrics"]["cagr_pct"], "sharpe_1x": r["metrics"]["sharpe"],
            "mdd_pct": r["metrics"]["mdd_pct"], "cagr_1_5x_pct": r["metrics_15"]["cagr_pct"],
            "sharpe_1_5x": r["metrics_15"]["sharpe"], "payoff_ratio": r["payoff_ratio"],
            "max_obs_w": r["max_obs_w"], "pyramid_count": r["pyramid_count"],
            "turnover_ann": r["turnover_ann"], "total_friction_bps": r["total_friction_bps"],
        }
    for lbl in out_map:
        d = _paired_dsr(r15_map[lbl], r15_map["BASE_ENG"]) if lbl != "BASE_ENG" else {}
        out_map[lbl]["dsr_1_5x_vs_base"] = d
        v = out_map[lbl]
        ps = f"{d['prob_diff_gt_0']:.3f}" if d else "  -  "
        print(f"  [{lbl:22s}] 1x {v['cagr_1x_pct']:5.2f}% | 1.5x {v['cagr_1_5x_pct']:5.2f}% SR {v['sharpe_1_5x']:.2f} MDD {v['mdd_pct']:6.2f}% | Payoff {v['payoff_ratio']:.2f} | MaxW {v['max_obs_w']*100:4.1f}% | Pyr {v['pyramid_count']:3d} | p>BASE {ps}", flush=True)

    out = BENCH_DIR / "nextgen_exp3_sizing_pyramiding.json"
    out.write_text(json.dumps({
        "experiment": "NEXTGEN_EXP3_CONVICTION_TILT_AND_PYRAMIDING",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "survivorship_warning": f"{len(panel.price_tensor)} cached stocks; {len(MISSING_US_DELISTED_PARQUETS)} US delisted parquets missing.",
        "results": out_map, "elapsed_sec": round(time.monotonic() - t0, 1),
    }, indent=2), encoding="utf-8")
    print(f"Saved {out} in {time.monotonic() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
