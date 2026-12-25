"""V17 2-Phase Settled-Cash (SELL-then-BUY) Real-Instrument W6 60-Day Replay (SHADOW_ONLY).

Keeps `ExecutionOMSEngine` Gate 7 (`GATE7_INSUFFICIENT_CASH_RESERVE`) 100% STRICT and intact!
Instead of submitting simultaneous SELL+BUY orders against pre-SELL cash (which alphabetically
blocked 23/23 BUY orders = 34.9M / 42.7M KRW in single-pass V17 W6), each rebalance day runs:
  Phase 1: SELL / trim orders only -> fill -> credit settled cash (`IndependentPaperBroker` + OMS).
  Phase 2: BUY / add orders with ACTUAL post-SELL settled cash -> fill -> reconcile (<= 1 KRW, 0 qty diff).

This isolates true lot-floor tracking error from single-pass pre-SELL cash-check artifact.
"""
from __future__ import annotations

import json
import math
import sys
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement import v5_followthrough as v5  # noqa: E402
from scripts.research_return_improvement.instrument_map import (  # noqa: E402
    ETF_LIKE_SIGNALS,
    INDEX_TO_DOCUMENTED_ETF_PROXY,
    NON_CASH_OR_SYNTH_INDEX_SIGNALS,
    InstrumentSpec,
)
from scripts.research_return_improvement.v17_w6_real_60d_replay import (  # noqa: E402
    REC_ETF_DIR,
    REC_FX_DIR,
    TARGETS_DIR,
    _load_yahoo_series,
    _translate_targets,
)
from scripts.research_return_improvement.week6_replay import (  # noqa: E402
    IndependentPaperBroker,
    reconcile_oms_vs_broker,
)
from src.backtest.historical_30yr_backtester import MARKET_CURRENCY_MAP  # noqa: E402
from src.backtest.multi_asset_engine import asset_to_sleeve  # noqa: E402
from src.execution.oms_engine import ExecutionOMSEngine  # noqa: E402


def _run_2phase(
    label: str,
    tgts_by_date: Dict[str, Dict[str, float]],
    dates_window: List[pd.Timestamp],
    price_lookup: Dict[str, Dict[str, float]],
    fx_lookup: Dict[str, Dict[str, float]],
    adv_lookup: Dict[str, Dict[str, float]],
    asset_meta: Dict[str, Dict[str, Any]],
    specs: Dict[str, InstrumentSpec],
    db_path: Path,
    initial_capital_krw: float = 100_000_000.0,
    fee_bps_one_way: float = 5.0,
    krx_sell_tax_bps: float = 18.0,
) -> Dict[str, Any]:
    if db_path.exists():
        db_path.unlink()
    account_id = f"PAPER_{label}"
    oms = ExecutionOMSEngine(db_path=str(db_path), initial_capital=initial_capital_krw, account_id=account_id)
    broker = IndependentPaperBroker(initial_cash_krw=initial_capital_krw)
    policy_w6 = {
        "policy_version": "W6_SHADOW_V2_2PHASE",
        "max_single_stock_weight": 0.20,
        "max_broad_etf_weight": 0.25,
        "max_safe_haven_weight": 0.35,
        "max_sector_weight": 0.35,
        "max_slice_krw": max(25_000_000.0, 0.35 * initial_capital_krw),
        "max_adv_participation": 0.05,
        "min_reserve_ratio": 0.0,
    }
    ccy_map = {s: str(m.get("currency", "KRW")).upper() for s, m in asset_meta.items()}
    l1_hist: List[float] = []
    last_tgt: Dict[str, float] = {}
    fill_seq = 0
    total_fills = 0
    max_diff = 0.0
    tot_qty_mm = 0
    l1_breaches = 0
    first_breach = None
    daily_rows: List[Dict[str, Any]] = []

    def _exec_plans(plans: List[Dict[str, Any]], as_of_str: str, prices: Dict[str, float], fx_map: Dict[str, float]) -> None:
        nonlocal fill_seq, total_fills
        for pl in plans:
            sym = str(pl["symbol"])
            qty = int(pl.get("quantity", 0))
            if qty <= 0:
                continue
            side = str(pl.get("action", "BUY")).upper()
            px = float(prices[sym])
            ccy = ccy_map.get(sym, "USD")
            fx = 1.0 if ccy == "KRW" else float(fx_map[sym])
            notional = qty * px * fx
            fee = round(notional * (fee_bps_one_way / 10_000.0), 2)
            tax = round(notional * (krx_sell_tax_bps / 10_000.0), 2) if (side == "SELL" and ccy == "KRW") else 0.0
            fill_seq += 1
            fid = f"{label}_F{fill_seq:06d}"
            oms.record_execution(
                pl["order_id"], sym, px, px, qty,
                account_id=account_id, fill_id=fid, side=side,
                executed_at=as_of_str, fee=fee, tax=tax, fx_rate=fx, currency=ccy,
            )
            broker.apply_fill(fill_id=fid, symbol=sym, side=side, qty=qty, price=px, fx_rate=fx, fee_krw=fee, tax_krw=tax)
            total_fills += 1

    def _make_preds(syms: List[str], prices: Dict[str, float], fx_map: Dict[str, float], adv_map: Dict[str, float]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for s in syms:
            sp = specs.get(s)
            if sp is None or not sp.is_tradable_in_cash_account:
                continue
            px = prices.get(s)
            ccy = ccy_map.get(s, "USD")
            fx = 1.0 if ccy == "KRW" else fx_map.get(s)
            adv = adv_map.get(s, 0.0)
            if not (px and px > 0 and fx and fx > 0 and adv and adv > 0):
                continue
            meta = asset_meta[s]
            out.append({
                "symbol": s, "market": meta["market"], "currency": ccy, "fx_rate": float(fx),
                "sector": meta["sector"], "asset_class": meta["asset_class"],
                "is_safe_haven": bool(meta["is_safe_haven"]), "close_price": float(px), "adv": float(adv),
            })
        return out

    for dt in dates_window:
        ds = dt.strftime("%Y-%m-%d")
        as_of_1 = f"{ds} 15:25:00"
        as_of_2 = f"{ds} 15:28:00"
        as_of_eod = f"{ds} 15:30:00"
        prices = {k: v for k, v in price_lookup.get(ds, {}).items() if v and math.isfinite(v) and v > 0}
        fx_map = {k: v for k, v in fx_lookup.get(ds, {}).items() if v and math.isfinite(v) and v > 0}
        adv_map = adv_lookup.get(ds, {})
        mtm_pre = broker.mark_to_market(prices, fx_map, as_of=as_of_1, currency_map=ccy_map)
        nav = float(mtm_pre["nav_krw"])
        if ds in tgts_by_date:
            last_tgt = dict(tgts_by_date[ds])
            held_syms = sorted(k for k, q in broker.shares.items() if q > 0)
            all_syms = sorted(set(last_tgt.keys()) | set(held_syms))
            preds_all = _make_preds(all_syms, prices, fx_map, adv_map)
            ok_syms = {p["symbol"] for p in preds_all}
            # Phase 1: SELL/trim only (target <= current weight for held symbols)
            sell_targets: Dict[str, float] = {}
            for s in held_syms:
                if s not in ok_syms:
                    continue
                fx = 1.0 if ccy_map[s] == "KRW" else fx_map[s]
                cur_w = (broker.shares[s] * prices[s] * fx) / max(1.0, nav)
                tgt_w = float(last_tgt.get(s, 0.0))
                if tgt_w < cur_w - 1e-6:
                    sell_targets[s] = tgt_w
                else:
                    sell_targets[s] = cur_w
            if sell_targets:
                p_sell = oms.generate_order_plan(
                    [p for p in preds_all if p["symbol"] in sell_targets], sell_targets,
                    total_capital=nav, available_cash=max(0.0, broker.cash_krw),
                    as_of=as_of_1, account_id=account_id, policy_config=policy_w6,
                    use_leland_buffer=False, usdkrw_rate=float(fx_map["USD"]),
                )
                sells_only = [p for p in p_sell if str(p.get("action", "")).upper() == "SELL"]
                _exec_plans(sells_only, as_of_1, prices, fx_map)
            # Phase 2: BUY/add using REAL post-SELL settled cash (Gate 7 stays 100% strict!)
            nav2 = float(broker.mark_to_market(prices, fx_map, as_of=as_of_2, currency_map=ccy_map)["nav_krw"])
            full_tgts = {s: float(last_tgt.get(s, 0.0)) for s in ok_syms}
            p_buy = oms.generate_order_plan(
                preds_all, full_tgts,
                total_capital=nav2, available_cash=max(0.0, broker.cash_krw),
                as_of=as_of_2, account_id=account_id, policy_config=policy_w6,
                use_leland_buffer=False, usdkrw_rate=float(fx_map["USD"]),
            )
            buys_only = [p for p in p_buy if str(p.get("action", "")).upper() == "BUY"]
            _exec_plans(buys_only, as_of_2, prices, fx_map)

        rec = reconcile_oms_vs_broker(oms, broker, prices, fx_map, as_of_eod, account_id=account_id, currency_map=ccy_map)
        max_diff = max(max_diff, float(rec["unexplained_diff_krw"]))
        tot_qty_mm += len(rec["qty_mismatches"])
        nav_eod = float(rec["broker_nav_krw"])
        cash_pct = float(rec["broker_cash_krw"]) / max(1.0, nav_eod) * 100.0
        # Compute L1 tracking error vs last_tgt using broker's valid mark price & FX (same basis as week6_replay.py!)
        all_k = set(last_tgt.keys()) | set(broker.shares.keys())
        l1 = 0.0
        for s in all_k:
            q = broker.shares.get(s, 0)
            px = float(prices.get(s, broker.last_valid_price.get(s, (0.0, ""))[0]))
            fx = 1.0 if ccy_map.get(s, "USD") == "KRW" else float(fx_map.get(s, broker.last_valid_fx.get(s, (1.0, ""))[0]))
            aw = (q * px * fx) / max(1.0, nav_eod) if (q > 0 and px > 0) else 0.0
            l1 += abs(float(last_tgt.get(s, 0.0)) - aw)
        l1_hist.append(l1)
        r5 = float(np.mean(l1_hist[-5:]))
        if len(l1_hist) >= 5 and r5 > 0.15:
            l1_breaches += 1
            if first_breach is None:
                first_breach = ds
        daily_rows.append({
            "date": ds, "broker_nav_krw": round(nav_eod, 2), "broker_cash_krw": round(float(rec["broker_cash_krw"]), 2),
            "cash_pct": round(cash_pct, 2), "l1_te": round(l1, 4), "rolling_5d_l1_te": round(r5, 4),
            "unexplained_diff_krw": float(rec["unexplained_diff_krw"]), "qty_mismatches": len(rec["qty_mismatches"]),
        })
    ddf = pd.DataFrame(daily_rows)
    ddf.to_csv(db_path.parent / f"daily_{label}.csv", index=False)
    after = ddf[ddf["date"] >= "2026-06-17"]
    return {
        "label": label, "days": len(ddf), "total_fills": total_fills,
        "max_bal_diff_krw": round(max_diff, 4), "total_qty_mismatches": tot_qty_mm,
        "first_reb_cash_pct": round(float(ddf.iloc[6]["cash_pct"]), 2),
        "avg_cash_pct_post_reb1": round(float(after["cash_pct"].mean()), 2),
        "end_cash_pct": round(float(ddf.iloc[-1]["cash_pct"]), 2),
        "end_nav_krw": round(float(ddf.iloc[-1]["broker_nav_krw"]), 2),
        "cum_return_pct": round((float(ddf.iloc[-1]["broker_nav_krw"]) / initial_capital_krw - 1.0) * 100.0, 4),
        "max_5d_l1": round(float(ddf["rolling_5d_l1_te"].max()), 4),
        "l1_breach_days": l1_breaches, "first_l1_breach_date": first_breach,
    }


def main() -> None:
    warnings.filterwarnings("ignore")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = ROOT / "scratch" / "return_improvement_v17" / f"w6_real_60d_2phase_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)

    ma = v5.HistoricalDataPipeline(use_cache=True, auto_download=False)
    bt_ref = v5.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    bt_ref.load_data()
    pipe = v5.HistoricalStockUniversePipeline(
        indicators_db_path=v5.INDICATORS_DB, cache_dir=v5.CACHE_DIR_STOCK, use_cache=True, strict_pit=True,
    )
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(v5.CORE_5), symbols_per_market=35)
    dates_window = [d for d in bt_ref._aligned_dates if "2026-06-09" <= d.strftime("%Y-%m-%d") <= "2026-08-31"]
    d0, d1 = dates_window[0].strftime("%Y-%m-%d"), dates_window[-1].strftime("%Y-%m-%d")

    etf_dfs = {tk: _load_yahoo_series(REC_ETF_DIR / (tk.replace(".", "_").replace("=", "_") + ".parquet")) for tk in sorted(set(INDEX_TO_DOCUMENTED_ETF_PROXY.values()))}
    etf_dfs = {k: v for k, v in etf_dfs.items() if v is not None}
    usdkrw_s = _load_yahoo_series(REC_FX_DIR / "KRW_X.parquet")["close"].ffill()
    jpykrw_s = _load_yahoo_series(REC_FX_DIR / "JPYKRW_X.parquet")["close"].ffill()
    tgt_a00 = _translate_targets(json.loads((TARGETS_DIR / "A00_targets.json").read_text(encoding="utf-8")), d0, d1)
    tgt_r3 = _translate_targets(json.loads((TARGETS_DIR / "R3_targets.json").read_text(encoding="utf-8")), d0, d1)
    all_used = sorted({s for td in (tgt_a00, tgt_r3) for mp in td.values() for s in mp.keys()})

    specs: Dict[str, InstrumentSpec] = {}
    asset_meta: Dict[str, Dict[str, Any]] = {}
    for s in all_used:
        if s in etf_dfs:
            ccy = "KRW" if s.endswith(".KS") else "USD"
            specs[s] = InstrumentSpec(s, s, "ETF_PROXY", "EQUITY", "KRX" if ccy == "KRW" else "US_ETF", ccy, ccy, "IDENTITY_KRW" if ccy == "KRW" else "YAHOO_KRW_X", 1, 1.0, True, s, "1996-01-01", None, None)
            asset_meta[s] = {"market": "KOSPI" if ccy == "KRW" else "US_ETF", "currency": ccy, "sector": f"ETF_{s}", "asset_class": "EQUITY", "is_safe_haven": False}
        elif s in ETF_LIKE_SIGNALS:
            ccy = str(MARKET_CURRENCY_MAP.get(s, "USD")).upper()
            sl = asset_to_sleeve(s)
            specs[s] = InstrumentSpec(s, ETF_LIKE_SIGNALS[s], "ETF_PROXY", sl, "US_ETF", ccy, ccy, "YAHOO_KRW_X", 1, 1.0, True, ETF_LIKE_SIGNALS[s], "1996-01-01", None, None)
            asset_meta[s] = {"market": s, "currency": ccy, "sector": s, "asset_class": sl, "is_safe_haven": s in ("IEF", "TLT", "SHY", "TIPS")}
        elif s in panel.price_tensor:
            mkt = str(panel.market_map.get(s, "SP500")).upper()
            ccy = str(panel.get_symbol_currency(s)).upper()
            specs[s] = InstrumentSpec(s, s, "CASH_EQUITY", "EQUITY", mkt, ccy, ccy, "IDENTITY_KRW" if ccy == "KRW" else "YAHOO_KRW_X", 1, 1.0, True, s, "1996-01-01", None, None)
            asset_meta[s] = {"market": mkt, "currency": ccy, "sector": str(panel.sector_map.get(s, mkt)) if hasattr(panel, "sector_map") else mkt, "asset_class": "EQUITY", "is_safe_haven": False}
        elif s in NON_CASH_OR_SYNTH_INDEX_SIGNALS:
            ccy = str(MARKET_CURRENCY_MAP.get(s, "USD")).upper()
            specs[s] = InstrumentSpec(s, None, "DERIVATIVE_NOT_CASH_EQUITY", "MACRO", "MACRO", ccy, ccy, "MISSING", 1, 1.0, False, None, "1996-01-01", None, "DERIVATIVE")
            asset_meta[s] = {"market": s, "currency": ccy, "sector": s, "asset_class": "MACRO", "is_safe_haven": False}

    ma_loc = bt_ref._np_local_prices if bt_ref._np_local_prices is not None else bt_ref._np_prices
    ma_idx = {m: i for i, m in enumerate(bt_ref._np_cols)}
    ma_pos = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(bt_ref._aligned_dates)}
    etf_adv = {tk: (edf["close"] * edf["volume"].fillna(0.0)).rolling(20, min_periods=5).mean().shift(1) * (pd.Series(1.0, index=edf.index) if tk.endswith(".KS") else usdkrw_s.reindex(edf.index, method="ffill")) for tk, edf in etf_dfs.items()}

    px_lk: Dict[str, Dict[str, float]] = {}
    fx_lk: Dict[str, Dict[str, float]] = {}
    av_lk: Dict[str, Dict[str, float]] = {}
    for dt in dates_window:
        ds = dt.strftime("%Y-%m-%d")
        uk, jk = float(usdkrw_s.loc[:dt].iloc[-1]), float(jpykrw_s.loc[:dt].iloc[-1])
        pm, fm, am = {}, {"USD": uk, "KRW": 1.0, "JPY": jk}, {}
        for s in all_used:
            if s not in asset_meta:
                continue
            ccy = asset_meta[s]["currency"]
            fm[s] = 1.0 if ccy == "KRW" else (jk if ccy == "JPY" else uk)
            if s in etf_dfs:
                sub = etf_dfs[s].loc[:dt]
                if not sub.empty:
                    pm[s] = float(sub["close"].iloc[-1])
                av_s = etf_adv[s].loc[:dt].dropna()
                if not av_s.empty and float(av_s.iloc[-1]) > 0:
                    am[s] = float(av_s.iloc[-1])
            elif s in ETF_LIKE_SIGNALS and s in ma_idx and ds in ma_pos:
                pv = float(ma_loc[ma_pos[ds], ma_idx[s]])
                if math.isfinite(pv) and pv > 0:
                    pm[s] = pv
                am[s] = 50_000_000_000.0
            elif s in panel.price_tensor:
                pt = panel.price_tensor[s].loc[:dt]
                if not pt.empty:
                    cs = pd.to_numeric(pt["close"], errors="coerce").dropna()
                    if not cs.empty and float(cs.iloc[-1]) > 0:
                        pm[s] = float(cs.iloc[-1])
                    if "adv_20d" in pt.columns:
                        avs = pd.to_numeric(pt["adv_20d"], errors="coerce").dropna()
                        if not avs.empty and float(avs.iloc[-1]) > 0:
                            am[s] = float(avs.iloc[-1]) * (1.0 if ccy == "KRW" else uk)
        px_lk[ds], fx_lk[ds], av_lk[ds] = pm, fm, am

    rows = [
        _run_2phase("A00_2PHASE", tgt_a00, dates_window, px_lk, fx_lk, av_lk, asset_meta, specs, out_dir / "a00_2p.db"),
        _run_2phase("R3_2PHASE", tgt_r3, dates_window, px_lk, fx_lk, av_lk, asset_meta, specs, out_dir / "r3_2p.db"),
    ]
    pd.DataFrame(rows).to_csv(out_dir / "w6_2phase_summary.csv", index=False)
    for r in rows:
        print(f"  {r['label']:11s} | fills={r['total_fills']:3d} | bal_diff={r['max_bal_diff_krw']:.2f} | qty_mm={r['total_qty_mismatches']} | post_reb1_cash={r['avg_cash_pct_post_reb1']:.2f}% | L1_max={r['max_5d_l1']:.4f} breaches={r['l1_breach_days']}/60 | end_ret={r['cum_return_pct']:+.2f}%", flush=True)
    print(f"[V17 W6 2PHASE DONE] -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
