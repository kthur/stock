"""
scripts/run_nextgen_exp6_combo_ablation.py — Next-Gen Experiment 6 (SHADOW_ONLY).

Single-factor controlled ablation ladder uniting validated Exp 1/2/4 findings (2006-01 ~ 2026-08):
  Part A — Satellite Alpha Ablation (`W10_K26_V35`, 5,354 daily bars, 1.5x cost stress):
    1. ENGINE_RAW                             (raw orthogonalized scores; Exp 1 baseline parity)
    2. ENGINE_RANKPCT_ONLY                    ([0.05, 0.95] rank-pct only; isolates Exp 2B nuance)
    3. ENG65_BASECAT35                        (base20 CatBoostRanker 35%; Exp 1 parity)
    4. ENG65_BASECAT35_EMA05                  (base20 CatBoostRanker + causal EMA0.50; Exp 1 parity)
    5. ENG_RANKPCT_KRX_RESID35                (isolates KRX RESID_MOM_60 w/o US CatBoost)
    6. ENG65_BASECAT35_EMA05_KRX_RESID20      (EMA05 + 20% KRX RESID_MOM_60)
    7. ENG65_BASECAT35_EMA05_KRX_RESID35      (EMA05 + 35% KRX RESID_MOM_60)
    8. ENG65_BASECAT35_EMA05_KRX_MOM12_1_35   (EMA05 + 35% KRX MOM_12_1)
    Note: uses `src/risk/barbell_drift_trim.py` (`blend_rank_percentile_scores`, `smooth_score_panel_ema`).

  Part B — Portfolio-Level 3-Way Frontier (2006-01 ~ 2026-08 common dates, 1.5x cost stress):
    - Core: `KRW_TR_DYNLEV` + `financing_hurdle_spread_bps=200.0` (DYNFIN_200)
    - Diversifier: `TSMOM_LONG_FLAT` via `src/risk/tsmom_cta_sleeve.py` (FRED KRW CD91 / 100.0 causal lag)
    - Satellite: `ENGINE_RAW` vs `ENG65_BASECAT35_EMA05` (and best combo if significantly stronger)
    - Blends: 100/0/0 Core, 75/0/25 (ENG vs EMA05), 60/0/40 (EMA05), 50/0/50 (EMA05),
              60/15/25, 50/15/35, 50/20/30 (Core / LF_TSMOM / Sat), quarterly rebalance 22.5 bps RT (1.5x).

Outputs: benchmarks/nextgen_exp6_combo_ablation.json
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
    OOS_START,
    VOL_CAPS_35,
    TunableStockBacktester,
    _build_score_map,
    _paired_dsr,
    _run_sat_with_telemetry,
)
from scripts.run_return_ceiling_boost_1_2_3 import (
    BENCH_DIR,
    MISSING_US_DELISTED_PARQUETS,
    SAT_END,
    SAT_START_FULL,
    ResearchStockBacktester,
    _build_core_backtester,
    _load_shared_stock_panel,
    _load_verified_core_configs,
    _series_metrics,
)
from src.backtest.historical_stock_universe_backtester import MultiStockPanel, normalize_market
from src.risk.barbell_drift_trim import blend_rank_percentile_scores, smooth_score_panel_ema
from src.risk.tsmom_cta_sleeve import blend_core_and_cta_series, compute_tsmom_sleeve_weights

CACHE_30Y = REPO_ROOT / "data" / "cache" / "historical_30yr"
KOSPI_PATH = CACHE_30Y / "kospi_panel.parquet"
OOS_EXP1_PATH = REPO_ROOT / "data" / "cache" / "nextgen_exp1_oos.parquet"
TSMOM_FILES = [
    "sp500_panel.parquet", "nasdaq_panel.parquet", "europe_stoxx_panel.parquet", "japan_tse_panel.parquet",
    "tlt_panel.parquet", "ief_panel.parquet", "tip_panel.parquet",
    "gold_panel.parquet", "silver_panel.parquet", "copper_panel.parquet", "commodity_dbc_panel.parquet",
    "dxy_usd_panel.parquet", "fx_eur_panel.parquet", "fx_jpy_panel.parquet",
]


def _precompute_krx_alpha_caches(
    panel: MultiStockPanel,
) -> Tuple[Dict[str, pd.Series], Dict[str, pd.Series]]:
    kp = pd.read_parquet(KOSPI_PATH).sort_index()
    kp.index = pd.to_datetime(kp.index)
    kp_r1 = pd.to_numeric(kp["Close"], errors="coerce").pct_change(fill_method=None)
    kp_r60 = pd.to_numeric(kp["Close"], errors="coerce").pct_change(60, fill_method=None)

    resid_c: Dict[str, pd.Series] = {}
    mom12_1_c: Dict[str, pd.Series] = {}
    for s, df in panel.price_tensor.items():
        if normalize_market(panel.market_map.get(s, "SP500")) not in ("KOSPI", "KOSDAQ"):
            continue
        c = pd.to_numeric(df["close"], errors="coerce").mask(lambda x: x <= 0, np.nan)
        r1 = c.pct_change(fill_method=None)
        vol60 = r1.rolling(60, min_periods=40).std().replace(0, np.nan)
        mr1 = kp_r1.reindex(c.index).ffill()
        beta = (
            r1.rolling(60, min_periods=40).cov(mr1)
            / mr1.rolling(60, min_periods=40).var().replace(0, np.nan)
        ).clip(-0.5, 3.0).fillna(1.0)
        resid_c[s] = (
            (c.pct_change(60, fill_method=None) - beta * kp_r60.reindex(c.index).ffill())
            / (vol60 * math.sqrt(60.0))
        ).dropna()
        mom12_1_c[s] = (c.shift(21) / c.shift(252) - 1.0).dropna()
    return resid_c, mom12_1_c


class ControlledComboBacktester(TunableStockBacktester):
    """Single-factor ablation backtester using SSOT `blend_rank_percentile_scores`."""

    def __init__(
        self,
        *args,
        force_rankpct: bool = False,
        krx_mode: str = "none",
        krx_weight: float = 0.0,
        krx_resid_cache: Optional[Dict[str, pd.Series]] = None,
        krx_mom12_cache: Optional[Dict[str, pd.Series]] = None,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.force_rankpct = bool(force_rankpct)
        self.krx_mode = krx_mode
        self.krx_weight = float(krx_weight)
        self._krx_resid_cache = krx_resid_cache or {}
        self._krx_mom12_cache = krx_mom12_cache or {}

    def compute_alpha_scores(
        self,
        date,
        regime,
        panel=None,
        target_horizon=None,
        horizon_weights=None,
        regime_probs=None,
        **kwargs,
    ):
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

        # Pure raw baseline (no rank-pct)
        if not self.force_rankpct and self._blend_ml_weight <= 1e-12 and self.krx_weight <= 1e-12:
            return base_scores

        # Lookup strictly causal ML scores (< ts, <= 14d old)
        ml_map: Dict[str, float] = {}
        if self._blend_ml_weight > 1e-12 and self._blend_ml_arr.size > 0:
            dt64 = np.datetime64(ts)
            pos = int(np.searchsorted(self._blend_ml_arr, dt64, side="left")) - 1
            if pos >= 0 and int((dt64 - self._blend_ml_arr[pos]) / np.timedelta64(1, "ns")) <= 14 * 86_400 * 1_000_000_000:
                ml_map = self._blend_ml_maps[pos]

        # Match Exp 1 exact behavior: blend via rank-percentile when ML is active or force_rankpct is set
        if self._blend_ml_weight > 1e-12 and ml_map:
            blended = blend_rank_percentile_scores(base_scores, ml_map, ml_weight=self._blend_ml_weight)
        elif self.force_rankpct or self.krx_weight > 1e-12:
            blended = blend_rank_percentile_scores(base_scores, {}, ml_weight=0.0)
        else:
            blended = dict(base_scores)

        if self.krx_mode == "none" or self.krx_weight <= 1e-12:
            return blended

        # Strictly T-1 lagged KRX cross-sectional rank-percentile overlay
        krx_syms = [s for s in blended if normalize_market(p.market_map.get(s, "SP500")) in ("KOSPI", "KOSDAQ")]
        src_cache = self._krx_resid_cache if self.krx_mode == "resid60" else self._krx_mom12_cache
        cutoff = ts - pd.Timedelta(days=1)
        raw_k = {
            s: float(src_cache[s].asof(cutoff))
            for s in krx_syms
            if s in src_cache and len(src_cache[s]) > 0 and cutoff >= src_cache[s].index[0]
        }
        sk = pd.Series(raw_k, dtype=np.float64).replace([np.inf, -np.inf], np.nan).dropna()
        if len(sk) < 5:
            return blended
        pk = (0.05 + 0.90 * sk.rank(pct=True, method="average")).clip(0.05, 0.95)
        out = dict(blended)
        wk = self.krx_weight
        wb = 1.0 - wk
        for s, kv in pk.items():
            out[s] = float(wb * out[s] + wk * float(kv))
        return out


def _build_lf_tsmom_from_helper(dates: pd.DatetimeIndex, *, cost_mult: float = 1.5, rebal_days: int = 21) -> pd.Series:
    """Computes TSMOM_LONG_FLAT daily return stream directly via `compute_tsmom_sleeve_weights`."""
    mac = pd.read_parquet(CACHE_30Y / "macro_extended_series.parquet").sort_index()
    mac.index = pd.to_datetime(mac.index)
    us3m_s = (pd.to_numeric(mac["us3m"], errors="coerce").reindex(dates).ffill() / 100.0).clip(0.0, 0.25).shift(1).fillna(0.025) / 252.0

    kdf = pd.read_parquet(CACHE_30Y / "krw_cd91_fred.parquet")
    kdf["date_available"] = pd.to_datetime(kdf["date_available"])
    k_ser = (
        pd.to_numeric(kdf.sort_values("date_available").set_index("date_available")["krw_cd91"], errors="coerce") / 100.0
    )  # FRED percent -> decimal
    ks_arr = k_ser.clip(0.0, 0.30).reindex(dates, method="ffill").fillna(0.03).to_numpy(dtype=np.float64) / 252.0

    closes: Dict[str, pd.Series] = {}
    for fname in TSMOM_FILES:
        p = CACHE_30Y / fname
        if not p.exists():
            continue
        df = pd.read_parquet(p).sort_index()
        df.index = pd.to_datetime(df.index)
        c = pd.to_numeric(df["Close"], errors="coerce").mask(lambda x: x <= 0, np.nan).reindex(dates).ffill()
        if c.notna().sum() >= 500:
            closes[fname.replace("_panel.parquet", "")] = c
    px_df = pd.DataFrame(closes, index=dates)
    rets_loc = px_df.pct_change(fill_method=None).fillna(0.0).clip(-0.30, 0.30)
    ex_mat = rets_loc.sub(us3m_s, axis=0).to_numpy(dtype=np.float64)
    w_tgt_df = compute_tsmom_sleeve_weights(px_df, allow_short=False, target_vol=0.12, max_gross_leverage=1.80)
    w_tgt_mat = w_tgt_df.to_numpy(dtype=np.float64)

    n_b, n_c = px_df.shape
    cur_w = np.zeros(n_c, dtype=np.float64)
    out = np.zeros(n_b, dtype=np.float64)
    rt_bps = 15.0 * cost_mult
    for i in range(n_b):
        r_day = ks_arr[i] + float(np.dot(cur_w, ex_mat[i]))
        if i >= 260 and (i % rebal_days == 0):
            tgt = w_tgt_mat[i]
            turn = 0.5 * float(np.sum(np.abs(tgt - cur_w)))
            r_day -= turn * 2.0 * (rt_bps / 10_000.0)
            cur_w = tgt
        out[i] = np.clip(r_day, -0.50, 0.50)
    return pd.Series(out, index=dates)


def _blend_3way(
    core_r: pd.Series,
    cta_r: pd.Series,
    sat_r: pd.Series,
    wc0: float,
    wt0: float,
    ws0: float,
    *,
    rebal_freq_days: int = 63,
    rebal_cost_bps_rt: float = 22.5,
) -> pd.Series:
    idx = core_r.index.intersection(cta_r.index).intersection(sat_r.index).sort_values()
    rc = core_r.reindex(idx).to_numpy(dtype=np.float64)
    rt = cta_r.reindex(idx).to_numpy(dtype=np.float64)
    rs = sat_r.reindex(idx).to_numpy(dtype=np.float64)
    wc, wt, ws = wc0, wt0, ws0
    out = np.empty(len(idx), dtype=np.float64)
    for i in range(len(idx)):
        rp = wc * rc[i] + wt * rt[i] + ws * rs[i]
        vc, vt, vs = wc * (1.0 + rc[i]), wt * (1.0 + rt[i]), ws * (1.0 + rs[i])
        tot = vc + vt + vs
        if tot > 0.0:
            wcd, wtd, wsd = vc / tot, vt / tot, vs / tot
        else:
            wcd, wtd, wsd = wc0, wt0, ws0
        if i > 0 and (i % rebal_freq_days == 0):
            turn = 0.5 * (abs(wcd - wc0) + abs(wtd - wt0) + abs(wsd - ws0))
            rp -= turn * 2.0 * (rebal_cost_bps_rt / 10_000.0)
            wc, wt, ws = wc0, wt0, ws0
        else:
            wc, wt, ws = wcd, wtd, wsd
        out[i] = rp
    return pd.Series(out, index=idx)


def main() -> int:
    t0 = time.monotonic()
    print("\n=== NEXT-GEN EXP 6A: Controlled Combo Ablation (2006-01 ~ 2026-08) ===", flush=True)
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    resid_c, mom12_c = _precompute_krx_alpha_caches(panel)

    oos = pd.read_parquet(OOS_EXP1_PATH)
    oos["date"] = pd.to_datetime(oos["date"])
    # Verify our SSOT smooth_score_panel_ema reproduces Exp 1's cached z_base20_ema05 exactly
    ema_check = smooth_score_panel_ema(oos, "z_base20", alpha=0.50)
    ema_diff = float(np.max(np.abs(ema_check.to_numpy(dtype=np.float64) - oos["z_base20_ema05"].to_numpy(dtype=np.float64))))
    print(f"  [Parity] smooth_score_panel_ema vs Exp 1 z_base20_ema05 max_abs_diff = {ema_diff:.3e}", flush=True)
    assert ema_diff < 1e-12, f"EMA parity mismatch: {ema_diff}"
    oos["z_base20_ema05_ssot"] = ema_check

    dts_raw, mps_raw = _build_score_map(oos, "z_base20")
    dts_ema, mps_ema = _build_score_map(oos, "z_base20_ema05_ssot")

    shared_cache: Dict[str, Any] = {}
    eng_cache: Dict[pd.Timestamp, Dict[str, float]] = {}

    variants: List[Tuple[str, Dict[str, Any]]] = [
        ("ENGINE_RAW", dict(force_rankpct=False, blend_ml_weight=0.0, krx_mode="none", krx_weight=0.0)),
        ("ENGINE_RANKPCT_ONLY", dict(force_rankpct=True, blend_ml_weight=0.0, krx_mode="none", krx_weight=0.0)),
        ("ENG65_BASECAT35", dict(force_rankpct=True, blend_ml_dates=dts_raw, blend_ml_maps=mps_raw, blend_ml_weight=0.35, krx_mode="none", krx_weight=0.0)),
        ("ENG65_BASECAT35_EMA05", dict(force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35, krx_mode="none", krx_weight=0.0)),
        ("ENG_RANKPCT_KRX_RESID35", dict(force_rankpct=True, blend_ml_weight=0.0, krx_mode="resid60", krx_weight=0.35)),
        ("EMA05_KRX_RESID20", dict(force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35, krx_mode="resid60", krx_weight=0.20)),
        ("EMA05_KRX_RESID35", dict(force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35, krx_mode="resid60", krx_weight=0.35)),
        ("EMA05_KRX_MOM12_1_35", dict(force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35, krx_mode="mom12_1", krx_weight=0.35)),
    ]

    sat_res: Dict[str, Any] = {}
    r1_map: Dict[str, pd.Series] = {}
    r15_map: Dict[str, pd.Series] = {}
    for lbl, kw in variants:
        bt = ControlledComboBacktester(
            pipeline=pipe, start_date=OOS_START, end_date=SAT_END, markets=MARKETS_5,
            initial_capital=100_000_000.0, rebalance_freq_days=10, base_currency="KRW", use_fx_conversion=True,
            top_k=12, max_stock_weight=0.10, max_sector_weight=0.35, target_volatility=0.35,
            regime_vol_caps=VOL_CAPS_35, allow_concentrated_k=False,
            krx_resid_cache=resid_c, krx_mom12_cache=mom12_c,
            engine_score_cache=eng_cache, shared_cache=shared_cache,
            **kw,
        )
        bt._panel = panel
        r = _run_sat_with_telemetry(bt, start_date=OOS_START, end_date=SAT_END)
        r1_map[lbl] = r["_net_ret"]
        r15_map[lbl] = r["_r15"]
        sat_res[lbl] = {
            "cagr_1x_pct": r["metrics"]["cagr_pct"], "sharpe_1x": r["metrics"]["sharpe"],
            "mdd_pct": r["metrics"]["mdd_pct"], "cagr_1_5x_pct": r["metrics_15"]["cagr_pct"],
            "sharpe_1_5x": r["metrics_15"]["sharpe"], "turnover_ann": r["turnover_ann"],
            "total_friction_bps": r["total_friction_bps"],
        }

    for lbl in sat_res:
        d_raw = _paired_dsr(r15_map[lbl], r15_map["ENGINE_RAW"]) if lbl != "ENGINE_RAW" else {}
        d_pct = _paired_dsr(r15_map[lbl], r15_map["ENGINE_RANKPCT_ONLY"]) if lbl != "ENGINE_RANKPCT_ONLY" else {}
        d_ema = _paired_dsr(r15_map[lbl], r15_map["ENG65_BASECAT35_EMA05"]) if lbl != "ENG65_BASECAT35_EMA05" else {}
        sat_res[lbl]["dsr_1_5x_vs_raw"] = d_raw
        sat_res[lbl]["dsr_1_5x_vs_rankpct"] = d_pct
        sat_res[lbl]["dsr_1_5x_vs_ema05"] = d_ema
        v = sat_res[lbl]
        pr = f"{d_raw['prob_diff_gt_0']:.3f}" if d_raw else "  -  "
        pp = f"{d_pct['prob_diff_gt_0']:.3f}" if d_pct else "  -  "
        pe = f"{d_ema['prob_diff_gt_0']:.3f}" if d_ema else "  -  "
        print(
            f"  [6A {lbl:24s}] 1x {v['cagr_1x_pct']:5.2f}% SR {v['sharpe_1x']:.2f} "
            f"| 1.5x {v['cagr_1_5x_pct']:5.2f}% SR {v['sharpe_1_5x']:.2f} MDD {v['mdd_pct']:6.2f}% "
            f"| Turn {v['turnover_ann']:5.2f}x | p>RAW {pr} | p>PCT {pp} | p>EMA {pe}",
            flush=True,
        )

    # Part B — Portfolio-Level 3-Way Frontier (Core DYNFIN_200 + LF_TSMOM + Best Satellite, 2006-01 ~ 2026-08)
    print("\n=== NEXT-GEN EXP 6B: 3-Way Frontier (Core DYNFIN_200 + LF_TSMOM + Sat, 1.5x stress) ===", flush=True)
    cfgs = _load_verified_core_configs()
    bt_c1 = _build_core_backtester(cfgs["KRW_TR_DYNLEV"], dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0)
    core_1 = pd.Series(bt_c1.run_simulation().daily_returns).sort_index()
    core_1.index = pd.to_datetime(core_1.index)
    bt_c15 = _build_core_backtester(cfgs["KRW_TR_DYNLEV"], dynamic_financing_leverage=True, financing_hurdle_spread_bps=200.0, total_friction_multiplier=1.5)
    core_15 = pd.Series(bt_c15.run_simulation().daily_returns).sort_index()
    core_15.index = pd.to_datetime(core_15.index)

    cta_1 = _build_lf_tsmom_from_helper(core_1.index, cost_mult=1.0)
    cta_15 = _build_lf_tsmom_from_helper(core_1.index, cost_mult=1.5)

    # Pick strongest EMA+KRX combo if it beats EMA05 at 1.5x Sharpe; always show EMA05 too
    best_sat_lbl = max(
        ("ENG65_BASECAT35_EMA05", "EMA05_KRX_RESID20", "EMA05_KRX_RESID35", "EMA05_KRX_MOM12_1_35"),
        key=lambda k: sat_res[k]["sharpe_1_5x"],
    )
    print(f"  [6B] Best Satellite candidate by 1.5x Sharpe: {best_sat_lbl} ({sat_res[best_sat_lbl]['cagr_1_5x_pct']:.2f}% / SR {sat_res[best_sat_lbl]['sharpe_1_5x']:.2f})", flush=True)

    common_idx = core_1.index.intersection(r1_map["ENGINE_RAW"].index).sort_values()
    c1_al, c15_al = core_1.loc[common_idx], core_15.loc[common_idx]
    t1_al, t15_al = cta_1.loc[common_idx], cta_15.loc[common_idx]

    bb_specs: List[Tuple[str, float, float, float, str]] = [
        ("CORE_100_0_0", 1.00, 0.00, 0.00, "ENGINE_RAW"),
        ("BB_75_0_25_RAW", 0.75, 0.00, 0.25, "ENGINE_RAW"),
        ("BB_75_0_25_EMA05", 0.75, 0.00, 0.25, "ENG65_BASECAT35_EMA05"),
        ("BB_60_0_40_EMA05", 0.60, 0.00, 0.40, "ENG65_BASECAT35_EMA05"),
        ("BB_50_0_50_EMA05", 0.50, 0.00, 0.50, "ENG65_BASECAT35_EMA05"),
        ("TRI_60_15_25_EMA05", 0.60, 0.15, 0.25, "ENG65_BASECAT35_EMA05"),
        ("TRI_50_15_35_EMA05", 0.50, 0.15, 0.35, "ENG65_BASECAT35_EMA05"),
        ("TRI_50_20_30_EMA05", 0.50, 0.20, 0.30, "ENG65_BASECAT35_EMA05"),
    ]
    if best_sat_lbl != "ENG65_BASECAT35_EMA05":
        bb_specs.append(("BB_60_0_40_BEST", 0.60, 0.00, 0.40, best_sat_lbl))
        bb_specs.append(("TRI_50_15_35_BEST", 0.50, 0.15, 0.35, best_sat_lbl))

    port_res: Dict[str, Any] = {}
    p15_map: Dict[str, pd.Series] = {}
    for lbl, wc, wt, ws, slbl in bb_specs:
        if wt == 0.0 and ws == 0.0:
            s1, s15 = c1_al, c15_al
        elif ws == 0.0:
            s1 = blend_core_and_cta_series(c1_al, t1_al, w_core=wc, w_cta=wt, rebal_freq_days=63, rebal_cost_bps_rt=15.0)["ret"]
            s15 = blend_core_and_cta_series(c15_al, t15_al, w_core=wc, w_cta=wt, rebal_freq_days=63, rebal_cost_bps_rt=22.5)["ret"]
        else:
            s1 = _blend_3way(c1_al, t1_al, r1_map[slbl].loc[common_idx], wc, wt, ws, rebal_freq_days=63, rebal_cost_bps_rt=15.0)
            s15 = _blend_3way(c15_al, t15_al, r15_map[slbl].loc[common_idx], wc, wt, ws, rebal_freq_days=63, rebal_cost_bps_rt=22.5)
        m1 = _series_metrics(s1)
        m15 = _series_metrics(s15)
        p15_map[lbl] = s15
        port_res[lbl] = {
            "weights": {"core": wc, "lf_tsmom": wt, "sat": ws, "sat_name": slbl},
            "cagr_1x_pct": m1["cagr_pct"], "vol_1x_pct": m1["ann_vol_pct"], "sharpe_1x": m1["sharpe"],
            "mdd_1x_pct": m1["mdd_pct"], "gfc_2008": m1["gfc_2008"], "covid_2020_q1": m1["covid_2020_q1"], "hike_2022": m1["hike_2022"],
            "cagr_1_5x_pct": m15["cagr_pct"], "vol_1_5x_pct": m15["ann_vol_pct"], "sharpe_1_5x": m15["sharpe"],
            "mdd_1_5x_pct": m15["mdd_pct"],
        }

    for lbl in port_res:
        dc = _paired_dsr(p15_map[lbl], p15_map["CORE_100_0_0"]) if lbl != "CORE_100_0_0" else {}
        db = _paired_dsr(p15_map[lbl], p15_map["BB_75_0_25_RAW"]) if lbl != "BB_75_0_25_RAW" else {}
        port_res[lbl]["dsr_1_5x_vs_core"] = dc
        port_res[lbl]["dsr_1_5x_vs_bb75_raw"] = db
        v = port_res[lbl]
        pc = f"{dc['prob_diff_gt_0']:.3f}" if dc else "  -  "
        pb = f"{db['prob_diff_gt_0']:.3f}" if db else "  -  "
        print(
            f"  [6B {lbl:20s}] 1x {v['cagr_1x_pct']:5.2f}% Vol {v['vol_1x_pct']:5.2f}% SR {v['sharpe_1x']:.2f} MDD {v['mdd_1x_pct']:6.2f}% "
            f"| 1.5x {v['cagr_1_5x_pct']:5.2f}% SR {v['sharpe_1_5x']:.2f} | 2022={v['hike_2022']:+5.1f}% | p>CORE {pc} | p>RAW75 {pb}",
            flush=True,
        )

    out = BENCH_DIR / "nextgen_exp6_combo_ablation.json"
    out.write_text(json.dumps({
        "experiment": "NEXTGEN_EXP6_CONTROLLED_COMBO_ABLATION_AND_3WAY_FRONTIER",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "window": f"{common_idx[0].date()} ~ {common_idx[-1].date()} ({len(common_idx)} common bars)",
        "survivorship_warning": f"{len(panel.price_tensor)} cached stocks; {len(MISSING_US_DELISTED_PARQUETS)} US delisted parquets missing.",
        "best_satellite_by_1_5x_sharpe": best_sat_lbl,
        "part_6a_satellite_ablation": sat_res,
        "part_6b_3way_frontier": port_res,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }, indent=2), encoding="utf-8")
    print(f"Saved {out} in {time.monotonic() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
