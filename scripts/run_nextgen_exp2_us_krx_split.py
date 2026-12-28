"""
scripts/run_nextgen_exp2_us_krx_split.py — Next-Gen Experiment 2 (SHADOW_ONLY).

Tests Market-Specific Alpha Split (US vs KRX):
  - US (52 cached stocks): low STT, trend-persistent -> compare ENG_RAW vs ENG65_CAT35 (10d).
  - KRX (36 cached stocks with real OpenDART PIT): higher STT (18bps), reversal-prone ->
    compare KRX_MOM_12_1, KRX_RESID_MOM (KOSPI beta removed 60d/120d), KRX_LOWVOL_60,
    KRX_VALUEUP_PIT (PBR + cash/assets + op_margin, date_available < t),
    KRX_RESID_VAL_LV (equal blend of RESID_MOM + LOWVOL + VALUEUP_PIT), and KRX_H40D_CAT.
  - Also tests full-engine Market-Specific Hybrid inside HistoricalStockUniverseBacktester
    (2006-01 ~ 2026-08 and 2017-01 ~ 2026-08 PIT overlap) under 1.5x cost stress.

Outputs: benchmarks/nextgen_exp2_us_krx_split.json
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
from scipy.stats import spearmanr

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.evaluate_phase3_promotion_gates import _block_bootstrap_sharpe_diff_ci
from scripts.run_longterm_return_opt_ab import (
    MARKETS_5,
    VOL_CAPS_35,
    TunableStockBacktester,
    _paired_dsr,
    _run_sat_with_telemetry,
)
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    MISSING_US_DELISTED_PARQUETS,
    SAT_END,
    SAT_START_FULL,
    ResearchStockBacktester,
    _load_shared_stock_panel,
)
from src.backtest.historical_stock_universe_backtester import MultiStockPanel, normalize_market

DB_PATH = REPO_ROOT / "market_indicators.db"
KOSPI_PATH = REPO_ROOT / "data" / "cache" / "historical_30yr" / "kospi_panel.parquet"
PRICE_DIR = REPO_ROOT / "data" / "cache" / "stock_universe_30yr"
KRX_SELL = 0.0028
KRX_BUY = 0.0012
REBAL_DAYS = 21


def _krx_factor_eval() -> Dict[str, Any]:
    conn = sqlite3.connect(str(DB_PATH))
    fund_df = pd.read_sql("SELECT * FROM stock_fundamentals WHERE period_type = 'quarterly' ORDER BY symbol, date", conn)
    conn.close()
    fund_df["symbol"] = fund_df["symbol"].astype(str).str.zfill(6)
    fund_df["date_available"] = pd.to_datetime(fund_df["date_available"])
    fund_by_sym = {s: g.sort_values("date_available").reset_index(drop=True) for s, g in fund_df.groupby("symbol")}

    kp = pd.read_parquet(KOSPI_PATH).sort_index()
    kp.index = pd.to_datetime(kp.index)
    kp_r1 = pd.to_numeric(kp["Close"], errors="coerce").pct_change(fill_method=None)
    kp_r60 = pd.to_numeric(kp["Close"], errors="coerce").pct_change(60, fill_method=None)
    kp_r120 = pd.to_numeric(kp["Close"], errors="coerce").pct_change(120, fill_method=None)

    prices: Dict[str, pd.Series] = {}
    for p in sorted(PRICE_DIR.glob("KOS*_*.parquet")):
        code = p.stem.split("_", 1)[1].zfill(6)
        if code not in fund_by_sym:
            continue
        df = pd.read_parquet(p)
        c = pd.to_numeric(df["close"], errors="coerce").mask(lambda x: x <= 0, np.nan).dropna().sort_index()
        c.index = pd.to_datetime(c.index)
        if len(c) >= 260:
            prices[code] = c

    cal = prices["005930"].loc[(prices["005930"].index >= "2017-01-01") & (prices["005930"].index <= SAT_END)].index
    reb = cal[::REBAL_DAYS]
    rows: List[Dict[str, Any]] = []
    for i in range(len(reb) - 1):
        dt, dt_n = reb[i], reb[i + 1]
        for sym, ps in prices.items():
            ps_p = ps.loc[ps.index < dt]
            if len(ps_p) < 253 or dt_n > ps.index[-1]:
                continue
            p0, p1 = float(ps.asof(dt)), float(ps.asof(dt_n))
            if not (math.isfinite(p0) and math.isfinite(p1) and p0 > 0):
                continue
            if (dt - ps.index[ps.index <= dt][-1]).days > 7:
                continue
            r1 = ps_p.pct_change(fill_method=None)
            vol60 = float(r1.iloc[-60:].std()) if len(r1) >= 60 else np.nan
            mom12_1 = float(ps_p.iloc[-21] / ps_p.iloc[-252] - 1.0)
            mr1 = kp_r1.reindex(ps_p.index).ffill()
            cov = r1.iloc[-60:].cov(mr1.iloc[-60:])
            var = mr1.iloc[-60:].var()
            beta = float(np.clip(cov / var, -0.5, 3.0)) if (var and var > 1e-10) else 1.0
            mr60 = float(kp_r60.asof(dt)) if dt >= kp_r60.index[0] else 0.0
            mr120 = float(kp_r120.asof(dt)) if dt >= kp_r120.index[0] else 0.0
            r60 = float(ps_p.iloc[-1] / ps_p.iloc[-61] - 1.0)
            r120 = float(ps_p.iloc[-1] / ps_p.iloc[-121] - 1.0)
            resid_m = ((r60 - beta * mr60) + (r120 - beta * mr120)) / max(1e-4, vol60 * math.sqrt(90.0))

            # Strict PIT ValueUp composite: B/P + cash/assets + op_margin (date_available < dt)
            qf = fund_by_sym[sym]
            qh = qf[qf["date_available"] < dt]
            val_bp = val_cash = val_opm = np.nan
            if not qh.empty:
                sh_s = pd.to_numeric(qh["shares_outstanding"], errors="coerce").dropna()
                bv = float(pd.to_numeric(qh["book_value"], errors="coerce").iloc[-1]) if pd.notna(qh["book_value"].iloc[-1]) else np.nan
                td = float(pd.to_numeric(qh["total_debt"], errors="coerce").iloc[-1]) if pd.notna(qh["total_debt"].iloc[-1]) else 0.0
                ce = float(pd.to_numeric(qh["cash_equivalents"], errors="coerce").iloc[-1]) if pd.notna(qh["cash_equivalents"].iloc[-1]) else np.nan
                opm = float(pd.to_numeric(qh["operating_margin"], errors="coerce").iloc[-1]) if pd.notna(qh["operating_margin"].iloc[-1]) else np.nan
                if not sh_s.empty and float(sh_s.iloc[-1]) > 0 and math.isfinite(bv) and bv > 0:
                    val_bp = bv / max(1e6, float(ps_p.iloc[-1]) * float(sh_s.iloc[-1]))
                if math.isfinite(bv) and math.isfinite(ce) and (bv + td) > 0:
                    val_cash = ce / (bv + td)
                if math.isfinite(opm):
                    val_opm = opm
            rows.append({
                "date": dt, "symbol": sym, "fwd_ret": p1 / p0 - 1.0,
                "mom_12_1": mom12_1, "resid_mom": resid_m, "low_vol": -vol60 if math.isfinite(vol60) else np.nan,
                "val_bp": val_bp, "val_cash": val_cash, "val_opm": val_opm,
            })

    pdf = pd.DataFrame(rows)
    for col in ("mom_12_1", "resid_mom", "low_vol", "val_bp", "val_cash", "val_opm"):
        pdf[f"r_{col}"] = pdf.groupby("date")[col].rank(pct=True, method="average")
    pdf["r_valueup"] = pdf[["r_val_bp", "r_val_cash", "r_val_opm"]].mean(axis=1, skipna=True)
    pdf["r_resid_val_lv"] = (0.45 * pdf["r_resid_mom"] + 0.30 * pdf["r_valueup"].fillna(0.50) + 0.25 * pdf["r_low_vol"])
    pdf["r_resid_lv"] = 0.60 * pdf["r_resid_mom"] + 0.40 * pdf["r_low_vol"]
    pdf["r_val_lv"] = 0.50 * pdf["r_valueup"].fillna(0.50) + 0.50 * pdf["r_low_vol"]

    ew_s = pdf.groupby("date")["fwd_ret"].mean()
    ppy = 252.0 / REBAL_DAYS
    def _st(s: List[float]) -> Dict[str, float]:
        a = np.asarray(s, dtype=np.float64)
        ny = len(a) / ppy
        eq = np.cumprod(1.0 + np.clip(a, -0.95, 5.0))
        cagr = (float(eq[-1]) ** (1.0 / ny) - 1.0) * 100.0
        vol = float(np.std(a, ddof=1) * math.sqrt(ppy) * 100.0)
        sh = ((float(np.mean(a)) - 0.02 / ppy) / (float(np.std(a, ddof=1)) + 1e-12)) * math.sqrt(ppy)
        pk = np.maximum.accumulate(eq)
        return {"cagr_pct": round(cagr, 2), "vol_pct": round(vol, 2), "sharpe": round(sh, 2), "mdd_pct": round(float(np.min((eq - pk) / pk) * 100.0), 2)}

    ew_m = _st(ew_s.tolist())
    out: Dict[str, Any] = {"krx_ew_univ": ew_m, "factors": {}}
    print(f"  [KRX_EW_UNIV] {ew_m}", flush=True)
    for lbl, col in (
        ("KRX_MOM_12_1", "r_mom_12_1"),
        ("KRX_RESID_MOM", "r_resid_mom"),
        ("KRX_LOWVOL_60", "r_low_vol"),
        ("KRX_VALUEUP_PIT", "r_valueup"),
        ("KRX_VAL_LV", "r_val_lv"),
        ("KRX_RESID_LV", "r_resid_lv"),
        ("KRX_RESID_VAL_LV", "r_resid_val_lv"),
    ):
        ics, spreads, r15, prev_s = [], [], [], set()
        for d in sorted(pdf["date"].unique()):
            sub = pdf[(pdf["date"] == d) & pdf[col].notna()].sort_values(col, ascending=False)
            if len(sub) < 15:
                continue
            ic, _ = spearmanr(sub["fwd_ret"], sub[col])
            if math.isfinite(ic):
                ics.append(float(ic))
            top = sub.head(10)
            bot = sub.tail(10)
            spreads.append(float(top["fwd_ret"].mean() - bot["fwd_ret"].mean()))
            ns = set(top["symbol"].tolist())
            cost15 = 1.5 * ((len(prev_s - ns) / 10.0) * KRX_SELL + (len(ns - prev_s) / 10.0) * KRX_BUY)
            r15.append(float(top["fwd_ret"].mean()) - cost15)
            prev_s = ns
        m15 = _st(r15)
        ci = _block_bootstrap_sharpe_diff_ci(np.asarray(r15), ew_s.to_numpy()[:len(r15)], rf_daily=0.02 / 12.0, n_boot=2000, block_len=3, seed=42)
        sc = math.sqrt(12.0 / 252.0)
        out["factors"][lbl] = {
            "rank_ic": round(float(np.mean(ics)), 4),
            "spread_21d_pct": round(float(np.mean(spreads) * 100.0), 3),
            "top10_net_1_5x": m15,
            "prob_gt_ew": ci["prob_diff_gt_0"],
            "dsr_vs_ew": round(ci["sharpe_diff_point"] * sc, 4),
        }
        print(f"  [{lbl:18s}] IC {out['factors'][lbl]['rank_ic']:+.4f} | Sprd {out['factors'][lbl]['spread_21d_pct']:+.2f}% | 1.5x {m15['cagr_pct']:5.2f}% SR {m15['sharpe']:.2f} MDD {m15['mdd_pct']:6.2f}% | p>EW {ci['prob_diff_gt_0']:.3f}", flush=True)
    return out


class MarketSplitAlphaBacktester(TunableStockBacktester):
    """Applies US-specific ML blend and KRX-specific residual-momentum/low-vol blend inside the real engine."""

    def __init__(
        self,
        *args,
        us_cat_weight: float = 0.0,
        krx_mode: str = "engine",
        krx_alpha_weight: float = 0.0,
        krx_resid_cache: Optional[Dict[str, pd.Series]] = None,
        krx_lv_cache: Optional[Dict[str, pd.Series]] = None,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.us_cat_weight = float(us_cat_weight)
        self.krx_mode = krx_mode
        self.krx_alpha_weight = float(krx_alpha_weight)
        self._krx_resid_cache = krx_resid_cache or {}
        self._krx_lv_cache = krx_lv_cache or {}

    def compute_alpha_scores(self, date, regime, panel=None, target_horizon=None, horizon_weights=None, regime_probs=None, **kwargs):
        ts = pd.Timestamp(date)
        p = panel if panel is not None else self.load_panel()
        if self._engine_score_cache is not None and ts in self._engine_score_cache:
            base_scores = self._engine_score_cache[ts]
        else:
            base_scores = ResearchStockBacktester.compute_alpha_scores(
                self, date, regime, panel=p, target_horizon=target_horizon,
                horizon_weights=horizon_weights, regime_probs=regime_probs, **kwargs,
            )
            if self._engine_score_cache is not None:
                self._engine_score_cache[ts] = base_scores
        if not base_scores:
            return base_scores
        eng_s = pd.Series(base_scores, dtype=np.float64)
        eng_pct = (0.05 + 0.90 * eng_s.rank(pct=True, method="average")).clip(0.05, 0.95)

        ml_map: Dict[str, float] = {}
        if self.us_cat_weight > 0 and self._blend_ml_arr.size > 0:
            dt64 = np.datetime64(ts)
            pos = int(np.searchsorted(self._blend_ml_arr, dt64, side="left")) - 1
            if pos >= 0 and int((dt64 - self._blend_ml_arr[pos]) / np.timedelta64(1, "ns")) <= 14 * 86_400 * 1_000_000_000:
                ml_map = self._blend_ml_maps[pos]

        # Build KRX cross-sectional custom scores strictly < ts (T-1)
        krx_syms = [s for s in eng_pct.index if normalize_market(p.market_map.get(s, "SP500")) in ("KOSPI", "KOSDAQ")]
        krx_custom: Dict[str, float] = {}
        if self.krx_mode != "engine" and self.krx_alpha_weight > 0 and krx_syms:
            raw_r = {s: float(self._krx_resid_cache[s].asof(ts - pd.Timedelta(days=1))) for s in krx_syms if s in self._krx_resid_cache and ts > self._krx_resid_cache[s].index[0]}
            raw_lv = {s: float(self._krx_lv_cache[s].asof(ts - pd.Timedelta(days=1))) for s in krx_syms if s in self._krx_lv_cache and ts > self._krx_lv_cache[s].index[0]}
            sr = pd.Series(raw_r, dtype=float).dropna()
            sl = pd.Series(raw_lv, dtype=float).dropna()
            pr = (0.05 + 0.90 * sr.rank(pct=True)) if len(sr) >= 5 else pd.Series(dtype=float)
            pl = (0.05 + 0.90 * sl.rank(pct=True)) if len(sl) >= 5 else pd.Series(dtype=float)
            for s in krx_syms:
                if self.krx_mode == "resid_lv" and s in pr.index and s in pl.index:
                    krx_custom[s] = 0.60 * float(pr[s]) + 0.40 * float(pl[s])
                elif self.krx_mode == "resid_only" and s in pr.index:
                    krx_custom[s] = float(pr[s])
                elif self.krx_mode == "lowvol" and s in pl.index:
                    krx_custom[s] = float(pl[s])

        krx_set = set(krx_syms)
        out: Dict[str, float] = {}
        for s, ev in eng_pct.items():
            if s in krx_set:
                if s in krx_custom:
                    out[s] = float((1.0 - self.krx_alpha_weight) * ev + self.krx_alpha_weight * krx_custom[s])
                else:
                    out[s] = float(ev)
            else:
                mv = ml_map.get(s)
                out[s] = float((1.0 - self.us_cat_weight) * ev + self.us_cat_weight * mv) if (mv is not None and self.us_cat_weight > 0) else float(ev)
        return out


def _precompute_krx_caches(panel: MultiStockPanel) -> Tuple[Dict[str, pd.Series], Dict[str, pd.Series]]:
    kp = pd.read_parquet(KOSPI_PATH).sort_index()
    kp.index = pd.to_datetime(kp.index)
    kp_r1 = pd.to_numeric(kp["Close"], errors="coerce").pct_change(fill_method=None)
    kp_r60 = pd.to_numeric(kp["Close"], errors="coerce").pct_change(60, fill_method=None)
    resid_c: Dict[str, pd.Series] = {}
    lv_c: Dict[str, pd.Series] = {}
    for s, df in panel.price_tensor.items():
        if normalize_market(panel.market_map.get(s, "SP500")) not in ("KOSPI", "KOSDAQ"):
            continue
        c = pd.to_numeric(df["close"], errors="coerce").mask(lambda x: x <= 0, np.nan)
        r1 = c.pct_change(fill_method=None)
        vol60 = r1.rolling(60, min_periods=40).std().replace(0, np.nan)
        mr1 = kp_r1.reindex(c.index).ffill()
        beta = (r1.rolling(60, min_periods=40).cov(mr1) / mr1.rolling(60, min_periods=40).var().replace(0, np.nan)).clip(-0.5, 3.0).fillna(1.0)
        resid_c[s] = ((c.pct_change(60, fill_method=None) - beta * kp_r60.reindex(c.index).ffill()) / (vol60 * math.sqrt(60.0))).dropna()
        lv_c[s] = (-vol60).dropna()
    return resid_c, lv_c


def main() -> int:
    t0 = time.monotonic()
    print("\n=== EXP 2A: KRX-Specific Factor Diagnostics (2017-01 ~ 2026-08, PIT) ===", flush=True)
    krx_diag = _krx_factor_eval()

    print("\n=== EXP 2B: Full-Engine Market-Specific Alpha Split (2006-01 ~ 2026-08) ===", flush=True)
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    resid_c, lv_c = _precompute_krx_caches(panel)
    oos_p = REPO_ROOT / "data" / "cache" / "priority3a_oos_cache.parquet"
    oos = pd.read_parquet(oos_p)
    oos["date"] = pd.to_datetime(oos["date"])
    dts, mps = [], []
    for dt, sub in oos.groupby("date", sort=True):
        pct = (0.05 + 0.90 * sub["p_ck"].rank(pct=True)).clip(0.05, 0.95)
        dts.append(pd.Timestamp(dt))
        mps.append(dict(zip(sub["symbol"].astype(str), pct.to_numpy(dtype=np.float64))))

    shared_cache: Dict[str, Any] = {}
    eng_cache: Dict[pd.Timestamp, Dict[str, float]] = {}
    specs = [
        ("UNIFIED_ENG_RAW", 0.0, "engine", 0.0),
        ("UNIFIED_ENG65_CAT35", 0.35, "engine_cat_both", 0.35),
        ("US_CAT35_KRX_ENG", 0.35, "engine", 0.0),
        ("US_CAT35_KRX_RESID35", 0.35, "resid_only", 0.35),
        ("US_CAT35_KRX_LV35", 0.35, "lowvol", 0.35),
        ("US_CAT35_KRX_RESLV35", 0.35, "resid_lv", 0.35),
    ]
    res_map: Dict[str, Any] = {}
    r15_map: Dict[str, pd.Series] = {}
    for lbl, us_w, km, kw in specs:
        if km == "engine_cat_both":
            bt = TunableStockBacktester(
                pipeline=pipe, start_date="2006-01-01", end_date=SAT_END, markets=MARKETS_5,
                initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
                top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
                regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
                blend_ml_dates=dts, blend_ml_maps=mps, blend_ml_weight=0.35,
                engine_score_cache=eng_cache, shared_cache=shared_cache,
            )
        else:
            bt = MarketSplitAlphaBacktester(
                pipeline=pipe, start_date="2006-01-01", end_date=SAT_END, markets=MARKETS_5,
                initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
                top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
                regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
                blend_ml_dates=dts, blend_ml_maps=mps,
                us_cat_weight=us_w, krx_mode=km, krx_alpha_weight=kw,
                krx_resid_cache=resid_c, krx_lv_cache=lv_c,
                engine_score_cache=eng_cache, shared_cache=shared_cache,
            )
        bt._panel = panel
        r = _run_sat_with_telemetry(bt, start_date="2006-01-01", end_date=SAT_END)
        r15_map[lbl] = r["_r15"]
        res_map[lbl] = {
            "cagr_1x_pct": r["metrics"]["cagr_pct"], "sharpe_1x": r["metrics"]["sharpe"],
            "mdd_pct": r["metrics"]["mdd_pct"], "cagr_1_5x_pct": r["metrics_15"]["cagr_pct"],
            "sharpe_1_5x": r["metrics_15"]["sharpe"], "turnover_ann": r["turnover_ann"],
            "total_friction_bps": r["total_friction_bps"],
        }

    for lbl in res_map:
        d_e = _paired_dsr(r15_map[lbl], r15_map["UNIFIED_ENG_RAW"]) if lbl != "UNIFIED_ENG_RAW" else {}
        d_u = _paired_dsr(r15_map[lbl], r15_map["UNIFIED_ENG65_CAT35"]) if lbl != "UNIFIED_ENG65_CAT35" else {}
        res_map[lbl]["dsr_vs_eng_raw"] = d_e
        res_map[lbl]["dsr_vs_unified_cat35"] = d_u
        v = res_map[lbl]
        pe = f"{d_e['prob_diff_gt_0']:.3f}" if d_e else "  -  "
        pu = f"{d_u['prob_diff_gt_0']:.3f}" if d_u else "  -  "
        print(f"  [{lbl:22s}] 1x {v['cagr_1x_pct']:5.2f}% | 1.5x {v['cagr_1_5x_pct']:5.2f}% SR {v['sharpe_1_5x']:.2f} MDD {v['mdd_pct']:6.2f}% Turn {v['turnover_ann']:5.2f}x | p>ENG {pe} | p>UCAT {pu}", flush=True)

    out = BENCH_DIR / "nextgen_exp2_us_krx_split.json"
    out.write_text(json.dumps({
        "experiment": "NEXTGEN_EXP2_US_KRX_MARKET_SPLIT_ALPHA",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "survivorship_warning": f"{len(panel.price_tensor)} cached stocks; {len(MISSING_US_DELISTED_PARQUETS)} US delisted parquets missing.",
        "krx_pit_factor_diagnostics": krx_diag,
        "full_engine_split_results": res_map,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }, indent=2), encoding="utf-8")
    print(f"Saved {out} in {time.monotonic() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
