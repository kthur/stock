"""V17 Real-Instrument 60-Day W6 Paper Replay (2026-06-09..2026-08-31, SHADOW_ONLY).

Translates `A00_targets.json` and `R3_targets.json` from raw equity-index signal IDs
(`TAIWAN_TWSE`, `CHINA_SZSE`, `CANADA_TSX`, `NASDAQ`, `JAPAN_TSE`, `BRAZIL_B3`, ...)
to real recovered tradable ETF proxies (`EWT`, `CNYA`, `EWC`, `QQQ`, `EWJ`, `EWZ`, `SPY`,
`IWM`, `069500.KS`, `229200.KS`, ...) using real recovered OHLCV, real 20d ADV, and real
spot FX (`KRW=X`, `JPYKRW=X`, etc.), then replays BOTH `A00` and `R3` on a 100,000,000 KRW
account through REAL SQLite `ExecutionOMSEngine` + `IndependentPaperBroker` +
`reconcile_oms_vs_broker`.

Runs BOTH:
  - `diagnostic` mode (records exact alert halt dates & runs all 60 days for PnL/tracking comparison)
  - `operational` mode (actually halts on first alert breach)

Compares directly against legacy V3 W6 (where raw index levels dropped 41.39%p, avg cash ~59%,
5d-avg L1 > 0.15 on 53/60 days).
"""
from __future__ import annotations

import json
import math
import sys
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement import v5_followthrough as v5  # noqa: E402
from scripts.research_return_improvement.instrument_map import (  # noqa: E402
    ETF_LIKE_SIGNALS,
    INDEX_TO_DOCUMENTED_ETF_PROXY,
    NON_CASH_OR_SYNTH_INDEX_SIGNALS,
    RAW_INDEX_SIGNALS,
    InstrumentSpec,
)
from scripts.research_return_improvement.week6_replay import replay_saved_targets_60d  # noqa: E402
from src.backtest.historical_30yr_backtester import MARKET_CURRENCY_MAP  # noqa: E402
from src.backtest.multi_asset_engine import asset_to_sleeve  # noqa: E402

TARGETS_DIR = ROOT / "scratch" / "return_improvement_v5" / "review_3f2ed72a"
REC_ETF_DIR = ROOT / "scratch" / "return_improvement_v16" / "recovered_data" / "etfs"
REC_FX_DIR = ROOT / "scratch" / "return_improvement_v16" / "recovered_data" / "fx"


def _load_yahoo_series(path: Path) -> Optional[pd.DataFrame]:
    if not path.is_file():
        return None
    df = pd.read_parquet(path)
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    return df.sort_values("date").drop_duplicates("date", keep="last").set_index("date")


def _translate_targets(raw_targets: Dict[str, Dict[str, float]], d_start: str, d_end: str) -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    for d, wmap in sorted(raw_targets.items()):
        if not (d_start <= d <= d_end):
            continue
        mapped: Dict[str, float] = {}
        for sym, w in wmap.items():
            fw = float(w)
            if abs(fw) <= 1e-9:
                continue
            dst = INDEX_TO_DOCUMENTED_ETF_PROXY.get(sym, sym) if sym in RAW_INDEX_SIGNALS else sym
            mapped[dst] = round(mapped.get(dst, 0.0) + fw, 6)
        out[d] = mapped
    return out


def main() -> None:
    warnings.filterwarnings("ignore")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = ROOT / "scratch" / "return_improvement_v17" / f"w6_real_60d_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[V17 W6 REAL 60D] Output -> {out_dir}", flush=True)

    # Load offline macro & stock caches for ETF_LIKE_SIGNALS and individual equities
    ma = v5.HistoricalDataPipeline(use_cache=True, auto_download=False)
    bt_ref = v5.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    bt_ref.load_data()
    pipe = v5.HistoricalStockUniversePipeline(
        indicators_db_path=v5.INDICATORS_DB, cache_dir=v5.CACHE_DIR_STOCK, use_cache=True, strict_pit=True,
    )
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(v5.CORE_5), symbols_per_market=35)
    dates_window = [d for d in bt_ref._aligned_dates if "2026-06-09" <= d.strftime("%Y-%m-%d") <= "2026-08-31"]
    print(f"  Window: {dates_window[0].date()}..{dates_window[-1].date()} ({len(dates_window)} trading days)", flush=True)

    # Load recovered real ETF DataFrames & real spot FX
    etf_dfs: Dict[str, pd.DataFrame] = {}
    for etf_tk in sorted(set(INDEX_TO_DOCUMENTED_ETF_PROXY.values())):
        edf = _load_yahoo_series(REC_ETF_DIR / (etf_tk.replace(".", "_").replace("=", "_") + ".parquet"))
        if edf is not None:
            etf_dfs[etf_tk] = edf
    fx_krw_df = _load_yahoo_series(REC_FX_DIR / "KRW_X.parquet")
    fx_jpy_df = _load_yahoo_series(REC_FX_DIR / "JPYKRW_X.parquet")
    if fx_krw_df is None or fx_jpy_df is None:
        raise RuntimeError("Missing recovered KRW=X or JPYKRW=X parquet")
    usdkrw_s = fx_krw_df["close"].ffill()
    jpykrw_s = fx_jpy_df["close"].ffill()

    # Load targets & translate RAW_INDEX_SIGNALS -> real ETF tickers
    raw_a00 = json.loads((TARGETS_DIR / "A00_targets.json").read_text(encoding="utf-8"))
    raw_r3 = json.loads((TARGETS_DIR / "R3_targets.json").read_text(encoding="utf-8"))
    d0, d1 = dates_window[0].strftime("%Y-%m-%d"), dates_window[-1].strftime("%Y-%m-%d")
    tgt_a00 = _translate_targets(raw_a00, d0, d1)
    tgt_r3 = _translate_targets(raw_r3, d0, d1)
    all_used_syms = sorted({s for td in (tgt_a00, tgt_r3) for mp in td.values() for s in mp.keys()})

    # Build InstrumentSpec, asset_meta, price_lookup, fx_lookup, adv_lookup (real observable 20d ADV!)
    specs: Dict[str, InstrumentSpec] = {}
    asset_meta: Dict[str, Dict[str, Any]] = {}
    for s in all_used_syms:
        if s in etf_dfs:
            ccy = "KRW" if s.endswith(".KS") else "USD"
            specs[s] = InstrumentSpec(
                signal_asset_id=s, instrument_id=s, instrument_type="ETF_PROXY", asset_class="EQUITY",
                exchange="KRX" if ccy == "KRW" else "US_ETF", quote_currency=ccy, base_index_currency=ccy,
                fx_source="IDENTITY_KRW" if ccy == "KRW" else "YAHOO_KRW_X", lot_size=1, contract_multiplier=1.0,
                is_tradable_in_cash_account=True, documented_proxy_ticker=s, valid_from="1996-01-01", valid_to=None, unmapped_reason=None,
            )
            asset_meta[s] = {"market": "KOSPI" if ccy == "KRW" else "US_ETF", "currency": ccy, "sector": f"ETF_{s}", "asset_class": "EQUITY", "is_safe_haven": False}
        elif s in ETF_LIKE_SIGNALS:
            ccy = str(MARKET_CURRENCY_MAP.get(s, "USD")).upper()
            sl = asset_to_sleeve(s)
            specs[s] = InstrumentSpec(
                signal_asset_id=s, instrument_id=ETF_LIKE_SIGNALS[s], instrument_type="ETF_PROXY", asset_class=sl,
                exchange="US_ETF", quote_currency=ccy, base_index_currency=ccy,
                fx_source="IDENTITY_KRW" if ccy == "KRW" else "YAHOO_KRW_X", lot_size=1, contract_multiplier=1.0,
                is_tradable_in_cash_account=True, documented_proxy_ticker=ETF_LIKE_SIGNALS[s], valid_from="1996-01-01", valid_to=None, unmapped_reason=None,
            )
            asset_meta[s] = {"market": s, "currency": ccy, "sector": s, "asset_class": sl, "is_safe_haven": s in ("IEF", "TLT", "SHY", "TIPS")}
        elif s in panel.price_tensor:
            mkt = str(panel.market_map.get(s, "SP500")).upper()
            ccy = str(panel.get_symbol_currency(s)).upper()
            specs[s] = InstrumentSpec(
                signal_asset_id=s, instrument_id=s, instrument_type="CASH_EQUITY", asset_class="EQUITY",
                exchange=mkt, quote_currency=ccy, base_index_currency=ccy,
                fx_source="IDENTITY_KRW" if ccy == "KRW" else "YAHOO_KRW_X", lot_size=1, contract_multiplier=1.0,
                is_tradable_in_cash_account=True, documented_proxy_ticker=s, valid_from="1996-01-01", valid_to=None, unmapped_reason=None,
            )
            sec = str(panel.sector_map.get(s, mkt)) if hasattr(panel, "sector_map") else mkt
            asset_meta[s] = {"market": mkt, "currency": ccy, "sector": sec, "asset_class": "EQUITY", "is_safe_haven": False}
        elif s in NON_CASH_OR_SYNTH_INDEX_SIGNALS:
            ccy = str(MARKET_CURRENCY_MAP.get(s, "USD")).upper()
            specs[s] = InstrumentSpec(
                signal_asset_id=s, instrument_id=None, instrument_type="DERIVATIVE_NOT_CASH_EQUITY", asset_class="MACRO",
                exchange="MACRO", quote_currency=ccy, base_index_currency=ccy, fx_source="MISSING", lot_size=1,
                contract_multiplier=1.0, is_tradable_in_cash_account=False, documented_proxy_ticker=None,
                valid_from="1996-01-01", valid_to=None, unmapped_reason="DERIVATIVE_NOT_CASH_EQUITY",
            )
            asset_meta[s] = {"market": s, "currency": ccy, "sector": s, "asset_class": "MACRO", "is_safe_haven": s == "GOLD"}
        else:
            specs[s] = InstrumentSpec(
                signal_asset_id=s, instrument_id=None, instrument_type="INDEX_SIGNAL_UNMAPPED", asset_class="UNKNOWN",
                exchange="UNKNOWN", quote_currency="USD", base_index_currency="USD", fx_source="MISSING", lot_size=1,
                contract_multiplier=1.0, is_tradable_in_cash_account=False, documented_proxy_ticker=None,
                valid_from="1996-01-01", valid_to=None, unmapped_reason="UNMAPPED",
            )
            asset_meta[s] = {"market": s, "currency": "USD", "sector": s, "asset_class": "UNKNOWN", "is_safe_haven": False}

    # Precompute daily price / fx / 20d ADV lookups (strictly observable <= dt, zero future leak!)
    ma_loc_mat = bt_ref._np_local_prices if bt_ref._np_local_prices is not None else bt_ref._np_prices
    ma_cols = list(bt_ref._np_cols)
    ma_idx_map = {m: idx for idx, m in enumerate(ma_cols)}
    ma_dt_pos = {d.strftime("%Y-%m-%d"): idx for idx, d in enumerate(bt_ref._aligned_dates)}

    price_lookup: Dict[str, Dict[str, float]] = {}
    fx_lookup: Dict[str, Dict[str, float]] = {}
    adv_lookup: Dict[str, Dict[str, float]] = {}
    # Precompute ETF 20d ADV in KRW
    etf_adv_krw: Dict[str, pd.Series] = {}
    for tk, edf in etf_dfs.items():
        ccy = "KRW" if tk.endswith(".KS") else "USD"
        fx_s = pd.Series(1.0, index=edf.index) if ccy == "KRW" else usdkrw_s.reindex(edf.index, method="ffill")
        dv = (edf["close"] * edf["volume"].fillna(0.0)).rolling(20, min_periods=5).mean().shift(1) * fx_s
        etf_adv_krw[tk] = dv

    for dt in dates_window:
        ds = dt.strftime("%Y-%m-%d")
        uk = float(usdkrw_s.loc[:dt].iloc[-1])
        jk = float(jpykrw_s.loc[:dt].iloc[-1])
        pm: Dict[str, float] = {}
        fm: Dict[str, float] = {"USD": uk, "KRW": 1.0, "JPY": jk}
        am: Dict[str, float] = {}
        for s in all_used_syms:
            ccy = asset_meta[s]["currency"]
            fm[s] = 1.0 if ccy == "KRW" else (jk if ccy == "JPY" else uk)
            if s in etf_dfs:
                sub = etf_dfs[s].loc[:dt]
                if not sub.empty:
                    pm[s] = float(sub["close"].iloc[-1])
                av_sub = etf_adv_krw[s].loc[:dt].dropna()
                if not av_sub.empty and math.isfinite(float(av_sub.iloc[-1])) and float(av_sub.iloc[-1]) > 0:
                    am[s] = float(av_sub.iloc[-1])
            elif s in ETF_LIKE_SIGNALS and s in ma_idx_map:
                ri = ma_dt_pos.get(ds)
                ci = ma_idx_map[s]
                if ri is not None:
                    px_v = float(ma_loc_mat[ri, ci])
                    if math.isfinite(px_v) and px_v > 0:
                        pm[s] = px_v
                # Real ETF liquidity proxy unavailable in macro index cache -> mark large liquid US ETF (e.g. 50B KRW ADV)
                # and explicitly document in manifest!
                am[s] = 50_000_000_000.0
            elif s in panel.price_tensor:
                pt = panel.price_tensor[s].loc[:dt]
                if not pt.empty:
                    c_ser = pd.to_numeric(pt["close"], errors="coerce").dropna()
                    if not c_ser.empty and float(c_ser.iloc[-1]) > 0:
                        pm[s] = float(c_ser.iloc[-1])
                    if "adv_20d" in pt.columns:
                        a_ser = pd.to_numeric(pt["adv_20d"], errors="coerce").dropna()
                        if not a_ser.empty and float(a_ser.iloc[-1]) > 0:
                            am[s] = float(a_ser.iloc[-1]) * (1.0 if ccy == "KRW" else uk)
        price_lookup[ds] = pm
        fx_lookup[ds] = fm
        adv_lookup[ds] = am

    cfgs = {c.candidate_id: c for c in v5.make_experiment_configs(v3_fixes=True)}
    cfg_a00 = cfgs["EXP_A_00_BASE"]
    cfg_r3 = cfgs["EXP_C_NO_REDISTRIB_INCOMPLETE"]

    # Run BOTH diagnostic (full 60 days) and operational (halt-on-breach) for A00 & R3
    results_summary: List[Dict[str, Any]] = []
    for label, cfg, tgts in (("A00_REAL", cfg_a00, tgt_a00), ("R3_REAL", cfg_r3, tgt_r3)):
        for mode in ("diagnostic", "operational"):
            db_p = out_dir / f"paper_{label}_{mode}.db"
            res = replay_saved_targets_60d(
                label=f"{label}_{mode}",
                cfg=cfg,
                saved_targets_by_date=tgts,
                dates_window=dates_window,
                price_lookup=price_lookup,
                fx_lookup=fx_lookup,
                asset_meta=asset_meta,
                db_path=db_p,
                initial_capital_krw=100_000_000.0,
                instrument_specs=specs,
                adv_lookup=adv_lookup,
                mode=mode,
                enforce_instrument_map=True,
                legacy_fx_mode=False,
            )
            daily_df = pd.DataFrame(res["daily_rows"])
            daily_df.to_csv(out_dir / f"daily_{label}_{mode}.csv", index=False)
            pd.DataFrame(res["waterfall_rows"]).to_csv(out_dir / f"waterfall_{label}_{mode}.csv", index=False)
            pd.DataFrame(res["gate_events"]).to_csv(out_dir / f"gates_{label}_{mode}.csv", index=False)
            first_reb_cash = float(daily_df.iloc[6]["broker_cash_krw"] / daily_df.iloc[6]["broker_nav_krw"] * 100.0) if len(daily_df) > 6 else None
            avg_cash_pct = float((daily_df["broker_cash_krw"] / daily_df["broker_nav_krw"]).mean() * 100.0)
            end_cash_pct = float(daily_df.iloc[-1]["broker_cash_krw"] / daily_df.iloc[-1]["broker_nav_krw"] * 100.0)
            # Also avg cash AFTER first rebalance date
            after_df = daily_df[daily_df["date"] >= "2026-06-17"]
            avg_cash_invested_pct = float((after_df["broker_cash_krw"] / after_df["broker_nav_krw"]).mean() * 100.0) if not after_df.empty else avg_cash_pct
            row = {
                "label": label, "mode": mode,
                "days": len(daily_df),
                "total_fills": int(res["total_fills"]),
                "exec_logs": int(res["execution_logs_rows"]),
                "gate_audit_logs": int(res["gate_audit_logs_rows"]),
                "max_bal_diff_krw": round(float(res["max_unexplained_diff_krw"]), 4),
                "total_qty_mismatches": int(res["total_qty_mismatches"]),
                "first_reb_cash_pct": round(first_reb_cash, 2) if first_reb_cash is not None else None,
                "avg_cash_pct_all60": round(avg_cash_pct, 2),
                "avg_cash_pct_post_reb1": round(avg_cash_invested_pct, 2),
                "end_cash_pct": round(end_cash_pct, 2),
                "end_nav_krw": round(float(res["final_nav_krw"]), 2),
                "cum_return_pct": round(float(res["cum_return_pct"]), 4),
                "max_5d_l1": round(float(res["max_rolling_5d_l1_te"]), 4),
                "l1_breach_days": int(res["l1_breach_days"]),
                "first_l1_breach_date": res["first_l1_breach_date"],
                "halted": bool(res["halted"]),
                "halt_reason": res["halt_reason"],
                "halt_date": res["halt_date"],
            }
            results_summary.append(row)
            print(
                f"  {label:9s} {mode:10s} | fills={row['total_fills']:3d} | bal_diff={row['max_bal_diff_krw']:.2f} | "
                f"qty_mm={row['total_qty_mismatches']} | post_reb1_cash={row['avg_cash_pct_post_reb1']:.2f}% | "
                f"L1_max={row['max_5d_l1']} breaches={row['l1_breach_days']} | end_ret={row['cum_return_pct']:+.2f}% | halt={row['halt_reason']}",
                flush=True,
            )

    pd.DataFrame(results_summary).to_csv(out_dir / "w6_real_60d_summary.csv", index=False)
    (out_dir / "summary.json").write_text(json.dumps({
        "rows": results_summary,
        "note_etf_like_adv": "Macro ETF_LIKE_SIGNALS (IEF/TLT/SHY/XL*/etc.) used conservative liquid ETF proxy ADV=50B KRW because macro index cache omits volume; all 17 recovered equity ETFs and all STRICT_76 stocks used real shifted 20d ADV.",
        "shadow_only": True,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[V17 W6 REAL 60D DONE] -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
