"""
scripts/run_followup_us_krx_resid_slsqp_ab.py — Full Isolated A/B Harness (`SHADOW_ONLY`).

Runs on any host with gitignored `data/cache/` populated (fails closed honestly with
`BLOCKED_MISSING_LOCAL_CACHE` otherwise — zero numbers fabricated).

Part A — Satellite Ablation (`2006-01 ~ 2026-08`, `1.5x` cost stress, `2,000`-rep block bootstrap):
  1. `ENGINE_RAW`                                  (raw baseline)
  2. `ENG65_BASECAT35_EMA05`                       (current winning satellite baseline)
  3. `ENG65_BASECAT35_EMA05_SLSQP_TAX22_HARD10`    (baseline + tax/cost SLSQP hard 10% cap)
  4. `US_CAT35_KRX_RESID35_EMA05`                  (market-split US ML + KRX residual momentum + EMA05)
  5. `US_CAT35_KRX_RESID35_EMA05_SLSQP_TAX22_HARD10`
  6. `US_CAT35_KRX_RESID35_EMA05_SLSQP_TAX22_P5`   (auto-skips secondary sleeves honestly if P5 caches missing)

Part B — Conditional `LS TSMOM` Crisis Alpha (`8,000` weekday bars, `1.5x` cost stress):
  - `TSMOM_LONG_FLAT`                              (always long-flat)
  - `TSMOM_LONG_SHORT`                             (always long-short, 37.5 bps/yr short repo @ 1.5x)
  - `COND_LS_VIX105`                               (switches LF -> LS strictly when T-1 `VIX/VIX3M > 1.05`)
  - `COND_LS_VIX105_SMA200`                        (T-1 `VIX/VIX3M > 1.05` OR `SP500 < SMA200`)
  - `COND_LS_VIX105_HALF`                          (50% short scale during backwardation)
  - Plus 3-way `TRI_50_15_35` frontier vs `CORE_DYNFIN200` (`100/0/0`) and `TRI_50_15_35` (`LF` vs `COND_LS`).

Outputs: `benchmarks/followup_us_krx_resid_slsqp_ab.json`
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.risk.independent_alpha_sleeves import (
    blend_independent_secondary_sleeves,
    blend_us_krx_split_satellite_scores,
    load_causal_filing_sentiment_scores,
    load_causal_insider_sleeve_scores,
)
from src.risk.tsmom_cta_sleeve import (
    compute_conditional_ls_tsmom_weights,
    compute_tsmom_sleeve_weights,
)

CACHE_DIR = ROOT / "data" / "cache"
CACHE_30Y = CACHE_DIR / "historical_30yr"
OOS_EXP1_PATH = CACHE_DIR / "nextgen_exp1_oos.parquet"
MACRO_EXT_PATH = CACHE_30Y / "macro_extended_series.parquet"
KRW_CD91_PATH = CACHE_30Y / "krw_cd91_fred.parquet"
SP500_PANEL_PATH = CACHE_30Y / "sp500_panel.parquet"
US_INSIDER_PATH = CACHE_DIR / "sec_pit" / "us_insider_filings.parquet"
KRX_INSIDER_PATH = CACHE_DIR / "dart_pit" / "krx_insider_filings.parquet"
FILING_SENTIMENT_DB = CACHE_DIR / "filing_pit" / "filing_sentiment_cache.db"
OUT_JSON = ROOT / "benchmarks" / "followup_us_krx_resid_slsqp_ab.json"

TSMOM_FILES: Tuple[str, ...] = (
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


def _simulate_tsmom_returns_from_weights(
    px_df: pd.DataFrame,
    w_tgt_df: pd.DataFrame,
    us3m_daily: pd.Series,
    krw_rf_daily: pd.Series,
    *,
    cost_mult: float = 1.5,
    rebal_days: int = 21,
    rt_cost_bps_1x: float = 15.0,
    short_repo_bps_yr_1x: float = 25.0,
    warmup_bars: int = 260,
) -> Tuple[pd.Series, Dict[str, float]]:
    """Simulate funded KRW-collateralized TSMOM excess returns with explicit friction & short repo drag."""
    dates = px_df.index
    rets_loc = px_df.pct_change(fill_method=None).fillna(0.0).clip(-0.30, 0.30)
    u3 = us3m_daily.reindex(dates).ffill().fillna(0.0).to_numpy(dtype=np.float64)
    ks = krw_rf_daily.reindex(dates).ffill().fillna(0.0).to_numpy(dtype=np.float64)
    ex_mat = rets_loc.to_numpy(dtype=np.float64) - u3[:, None]
    w_mat = w_tgt_df.reindex(index=dates, columns=px_df.columns).fillna(0.0).to_numpy(dtype=np.float64)

    n_b, n_c = px_df.shape
    cur_w = np.zeros(n_c, dtype=np.float64)
    out = np.zeros(n_b, dtype=np.float64)
    tot_fric_bps = 0.0
    tot_repo_bps = 0.0
    short_days = 0
    avg_gross_sum = 0.0
    avg_short_sum = 0.0
    rt_bps = float(rt_cost_bps_1x) * float(cost_mult)
    repo_daily = (float(short_repo_bps_yr_1x) * float(cost_mult) / 10_000.0) / 252.0

    for i in range(n_b):
        short_gross = float(np.sum(np.abs(np.minimum(cur_w, 0.0))))
        gross = float(np.sum(np.abs(cur_w)))
        avg_gross_sum += gross
        avg_short_sum += short_gross
        if short_gross > 1e-6:
            short_days += 1
        repo_drag = short_gross * repo_daily
        tot_repo_bps += repo_drag * 10_000.0
        r_day = ks[i] + float(np.dot(cur_w, ex_mat[i])) - repo_drag

        if i >= int(warmup_bars) and (i % int(rebal_days) == 0):
            tgt = w_mat[i]
            turn = 0.5 * float(np.sum(np.abs(tgt - cur_w)))
            drag = turn * 2.0 * (rt_bps / 10_000.0)
            tot_fric_bps += drag * 10_000.0
            r_day -= drag
            cur_w = tgt
        out[i] = float(np.clip(r_day, -0.50, 0.50))

    active_days = max(1, n_b - int(warmup_bars))
    return pd.Series(out, index=dates), {
        "friction_bps": round(tot_fric_bps, 1),
        "short_repo_bps": round(tot_repo_bps, 1),
        "short_active_pct": round(100.0 * short_days / active_days, 2),
        "avg_gross": round(avg_gross_sum / max(1, n_b), 4),
        "avg_short_gross": round(avg_short_sum / max(1, n_b), 4),
    }


def _load_p5_secondary_for_date(
    as_of_str: str,
    *,
    us_insider_path: Path,
    krx_insider_path: Path,
    sentiment_db_path: Path,
) -> Tuple[Dict[str, Dict[str, float]], Dict[str, str]]:
    """Load strictly PIT P5 secondary sleeves (`<= as_of_str`); never uses momentum fallbacks."""
    sleeves: Dict[str, Dict[str, float]] = {}
    statuses: Dict[str, str] = {}

    ins_merged: Dict[str, float] = {}
    us_ins, us_st = load_causal_insider_sleeve_scores(us_insider_path, as_of_str)
    kr_ins, kr_st = load_causal_insider_sleeve_scores(krx_insider_path, as_of_str)
    ins_merged.update(us_ins)
    ins_merged.update(kr_ins)
    if ins_merged:
        sleeves["insider"] = ins_merged
        statuses["insider"] = f"OK(us={len(us_ins)},krx={len(kr_ins)})"
    else:
        statuses["insider"] = f"UNAVAILABLE(us={us_st},krx={kr_st})"

    sent_map, sent_st = load_causal_filing_sentiment_scores(sentiment_db_path, as_of_str)
    if sent_map:
        sleeves["filing_sentiment"] = sent_map
        statuses["filing_sentiment"] = f"OK(n={len(sent_map)})"
    else:
        statuses["filing_sentiment"] = sent_st

    return sleeves, statuses


def _make_followup_backtester_cls(base_cls: type) -> type:
    """Create `FollowupP5SLSQPBacktester` extending repo's `AuditedSLSQPBacktester` lazily."""

    class FollowupP5SLSQPBacktester(base_cls):  # type: ignore[valid-type, misc]
        def __init__(
            self,
            *args,
            use_us_krx_split: bool = False,
            krx_resid_weight: float = 0.35,
            p5_secondary_weight: float = 0.0,
            p5_cache: Optional[Mapping[str, Tuple[Dict[str, Dict[str, float]], Dict[str, str]]]] = None,
            **kwargs,
        ) -> None:
            super().__init__(*args, **kwargs)
            self.use_us_krx_split = bool(use_us_krx_split)
            self.krx_resid_weight = float(krx_resid_weight)
            self.p5_secondary_weight = float(p5_secondary_weight)
            self._p5_cache = p5_cache or {}
            self.p5_active_days = 0
            self.p5_calls = 0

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
            if not self.use_us_krx_split and self.p5_secondary_weight <= 1e-12:
                return super().compute_alpha_scores(
                    date, regime, panel=panel, target_horizon=target_horizon,
                    horizon_weights=horizon_weights, regime_probs=regime_probs, **kwargs,
                )

            ts = pd.Timestamp(date)
            p = panel if panel is not None else self.load_panel()
            if self._engine_score_cache is not None and ts in self._engine_score_cache:
                base_scores = self._engine_score_cache[ts]
            else:
                # Call ResearchStockBacktester base computation via MRO
                from scripts.run_return_ceiling_boost_1_2_3 import ResearchStockBacktester
                base_scores = ResearchStockBacktester.compute_alpha_scores(
                    self, date, regime, panel=p, target_horizon=target_horizon,
                    horizon_weights=horizon_weights, regime_probs=regime_probs, **kwargs,
                )
                if self._engine_score_cache is not None:
                    self._engine_score_cache[ts] = base_scores
            if not base_scores:
                return base_scores

            # Strictly T-1 causal ML map lookup (`< ts`, max 14d stale)
            ml_map: Dict[str, float] = {}
            if self._blend_ml_weight > 1e-12 and self._blend_ml_arr.size > 0:
                dt64 = np.datetime64(ts)
                pos = int(np.searchsorted(self._blend_ml_arr, dt64, side="left")) - 1
                if pos >= 0 and int((dt64 - self._blend_ml_arr[pos]) / np.timedelta64(1, "ns")) <= 14 * 86_400 * 1_000_000_000:
                    ml_map = self._blend_ml_maps[pos]

            # Strictly T-1 causal KRX residual momentum map
            krx_map: Dict[str, float] = {}
            if self.krx_resid_weight > 1e-12 and self._krx_resid_cache:
                cutoff = ts - pd.Timedelta(days=1)
                for s, ser in self._krx_resid_cache.items():
                    if len(ser) > 0 and cutoff >= ser.index[0]:
                        v = float(ser.asof(cutoff))
                        if np.isfinite(v):
                            krx_map[s] = v

            blended = blend_us_krx_split_satellite_scores(
                base_scores,
                us_ml_scores=ml_map,
                krx_resid_mom_scores=krx_map,
                us_ml_weight=self._blend_ml_weight,
                krx_resid_weight=self.krx_resid_weight,
            )

            if self.p5_secondary_weight > 1e-12:
                self.p5_calls += 1
                as_prev = str((ts - pd.Timedelta(days=1)).date())
                if as_prev in self._p5_cache:
                    sec_sleeves, _ = self._p5_cache[as_prev]
                else:
                    sec_sleeves, _ = _load_p5_secondary_for_date(
                        as_prev,
                        us_insider_path=US_INSIDER_PATH,
                        krx_insider_path=KRX_INSIDER_PATH,
                        sentiment_db_path=FILING_SENTIMENT_DB,
                    )
                res_p5 = blend_independent_secondary_sleeves(
                    blended,
                    sec_sleeves,
                    max_total_secondary_weight=self.p5_secondary_weight,
                )
                if res_p5["status"] == "BLENDED":
                    self.p5_active_days += 1
                return dict(res_p5["scores"])
            return blended

    return FollowupP5SLSQPBacktester


def _run_conditional_tsmom_part_b(
    dates: pd.DatetimeIndex,
    core_15: pd.Series,
    sat_15: pd.Series,
    *,
    cost_mult: float = 1.5,
    n_boot: int = 2000,
) -> Dict[str, Any]:
    """Compare LF, always-LS, and strictly T-1 causal `VIX/VIX3M` / `SMA200` conditional LS TSMOM."""
    from scripts.run_longterm_return_opt_ab import _paired_dsr
    from scripts.run_nextgen_exp6_combo_ablation import _blend_3way
    from scripts.run_return_ceiling_boost_1_2_3 import _series_metrics

    mac = pd.read_parquet(MACRO_EXT_PATH).sort_index()
    mac.index = pd.to_datetime(mac.index).normalize()
    us3m_d = (pd.to_numeric(mac["us3m"], errors="coerce").reindex(dates).ffill() / 100.0).clip(0.0, 0.25).shift(1).fillna(0.025) / 252.0

    kdf = pd.read_parquet(KRW_CD91_PATH)
    kdf["date_available"] = pd.to_datetime(kdf["date_available"]).dt.normalize()
    k_ser = pd.to_numeric(
        kdf.sort_values("date_available").set_index("date_available")["krw_cd91"],
        errors="coerce",
    ) / 100.0
    krw_rf_d = k_ser.clip(0.0, 0.30).reindex(dates, method="ffill").fillna(0.03) / 252.0

    # Raw unshifted series passed to compute_conditional_ls_tsmom_weights (which applies shift(1) internally!)
    vix_raw = pd.to_numeric(mac["vix"], errors="coerce") if "vix" in mac.columns else None
    vix3m_raw = pd.to_numeric(mac["vix3m"], errors="coerce") if "vix3m" in mac.columns else None

    closes: Dict[str, pd.Series] = {}
    for fname in TSMOM_FILES:
        p = CACHE_30Y / fname
        if not p.exists():
            continue
        df = pd.read_parquet(p).sort_index()
        df.index = pd.to_datetime(df.index).normalize()
        c = pd.to_numeric(df["Close"], errors="coerce").mask(lambda x: x <= 0, np.nan).reindex(dates).ffill()
        if c.notna().sum() >= 500:
            closes[fname.replace("_panel.parquet", "")] = c
    px_df = pd.DataFrame(closes, index=dates)
    eq_bench = px_df["sp500"] if "sp500" in px_df.columns else None

    w_lf = compute_tsmom_sleeve_weights(px_df, allow_short=False, target_vol=0.12, max_gross_leverage=1.80)
    w_ls = compute_tsmom_sleeve_weights(px_df, allow_short=True, target_vol=0.12, max_gross_leverage=1.80)

    specs: List[Tuple[str, pd.DataFrame, Optional[float]]] = [
        ("TSMOM_LONG_FLAT", w_lf, 0.0),
        ("TSMOM_LONG_SHORT", w_ls, 100.0),
    ]
    for label, v_thr, eq_b, s_scale in [
        ("COND_LS_VIX105", 1.05, None, 1.0),
        ("COND_LS_VIX105_SMA200", 1.05, eq_bench, 1.0),
        ("COND_LS_VIX105_HALF", 1.05, None, 0.5),
    ]:
        if vix_raw is None or vix3m_raw is None:
            continue
        out_c = compute_conditional_ls_tsmom_weights(
            px_df,
            vix=vix_raw,
            vix3m=vix3m_raw,
            equity_benchmark=eq_b,
            vix_ratio_threshold=v_thr,
            equity_sma_window=200,
            crisis_short_scale=s_scale,
            target_vol=0.12,
            max_gross_leverage=1.80,
        )
        c_frac = float(out_c["crisis_fraction"].iloc[0]) * 100.0  # type: ignore[union-attr]
        specs.append((label, out_c["weights"], round(c_frac, 2)))  # type: ignore[arg-type]

    standalone_ret: Dict[str, pd.Series] = {}
    standalone_out: Dict[str, Any] = {}
    for lbl, w_df, crisis_pct in specs:
        sr, tel = _simulate_tsmom_returns_from_weights(
            px_df, w_df, us3m_d, krw_rf_d, cost_mult=cost_mult, rebal_days=21,
        )
        standalone_ret[lbl] = sr
        m = _series_metrics(sr)
        standalone_out[lbl] = {
            "metrics_1_5x": m,
            "crisis_trigger_pct": crisis_pct,
            "telemetry": tel,
        }

    # Paired bootstrap vs LF standalone
    lf_r = standalone_ret["TSMOM_LONG_FLAT"]
    for lbl, sr in standalone_ret.items():
        if lbl != "TSMOM_LONG_FLAT":
            standalone_out[lbl]["dsr_1_5x_vs_lf"] = _paired_dsr(sr, lf_r, n_boot=n_boot)

    # 3-way TRI_50_15_35 comparison (`Core DYNFIN_200` + CTA variant + Best Sat)
    common_idx = core_15.index.intersection(sat_15.index).intersection(lf_r.index).sort_values()
    tri_out: Dict[str, Any] = {}
    tri_rets: Dict[str, pd.Series] = {}
    c_al = core_15.loc[common_idx]
    s_al = sat_15.loc[common_idx]
    tri_rets["CORE_100_0_0"] = c_al
    tri_out["CORE_100_0_0"] = {"metrics_1_5x": _series_metrics(c_al)}
    for lbl, sr in standalone_ret.items():
        br = _blend_3way(c_al, sr.loc[common_idx], s_al, 0.50, 0.15, 0.35, rebal_freq_days=63, rebal_cost_bps_rt=22.5)
        tri_rets[f"TRI_{lbl}"] = br
        tri_out[f"TRI_{lbl}"] = {
            "metrics_1_5x": _series_metrics(br),
            "dsr_1_5x_vs_core": _paired_dsr(br, c_al, n_boot=n_boot),
            "dsr_1_5x_vs_tri_lf": _paired_dsr(br, tri_rets["TRI_TSMOM_LONG_FLAT"], n_boot=n_boot) if lbl != "TSMOM_LONG_FLAT" else {},
        }

    return {
        "window_bars": int(len(dates)),
        "vix3m_available": bool(vix_raw is not None and vix3m_raw is not None),
        "standalone": standalone_out,
        "tri_50_15_35": tri_out,
    }


def _check_missing_caches() -> List[str]:
    required = [
        OOS_EXP1_PATH,
        SP500_PANEL_PATH,
        MACRO_EXT_PATH,
        KRW_CD91_PATH,
        CACHE_30Y / "kospi_panel.parquet",
    ]
    return [str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p) for p in required if not p.exists()]


def run_ab(*, n_boot: int = 2000, cost_mult: float = 1.5, out_json: Path = OUT_JSON) -> Dict[str, Any]:
    missing = _check_missing_caches()
    if missing:
        payload: Dict[str, Any] = {
            "experiment": "FOLLOWUP_US_CAT35_KRX_RESID35_EMA05_SLSQP_TAX22_AND_COND_LS_TSMOM_AB",
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "status": "BLOCKED_MISSING_LOCAL_CACHE",
            "promotion_status": "SHADOW_ONLY",
            "live_promotion": "BLOCKED",
            "missing_files": missing,
            "optional_p5_status": {
                "us_insider_parquet": US_INSIDER_PATH.exists(),
                "krx_insider_parquet": KRX_INSIDER_PATH.exists(),
                "filing_sentiment_db": FILING_SENTIMENT_DB.exists(),
            },
            "note": (
                "Run on host with gitignored data/cache/ populated to execute full 1.5x cost-stress "
                "and 2,000-rep block bootstrap A/B comparison. Zero numbers fabricated."
            ),
        }
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[FOLLOWUP_AB] BLOCKED_MISSING_LOCAL_CACHE: {missing}")
        return payload

    t0 = time.monotonic()
    from scripts.run_longterm_return_opt_ab import (
        MARKETS_5,
        OOS_START,
        VOL_CAPS_35,
        _build_score_map,
        _paired_dsr,
        _run_sat_with_telemetry,
    )
    from scripts.run_nextgen_exp6_combo_ablation import _precompute_krx_alpha_caches
    from scripts.run_return_ceiling_boost_1_2_3 import (
        SAT_END,
        SAT_START_FULL,
        _build_core_backtester,
        _load_shared_stock_panel,
        _load_verified_core_configs,
    )
    from scripts.run_slsqp_tax22_loso_and_aftertax import AuditedSLSQPBacktester
    from src.risk.barbell_drift_trim import smooth_score_panel_ema

    print("\n=== FOLLOWUP A/B: Part A — US_CAT35_KRX_RESID35 + EMA05 + SLSQP_TAX22_HARD10 + P5 ===", flush=True)
    pipe, panel = _load_shared_stock_panel(start_date=SAT_START_FULL, end_date=SAT_END)
    resid_c, mom12_c = _precompute_krx_alpha_caches(panel)

    oos = pd.read_parquet(OOS_EXP1_PATH)
    oos["date"] = pd.to_datetime(oos["date"])
    oos["z_base20_ema05_ssot"] = smooth_score_panel_ema(oos, "z_base20", alpha=0.50)
    dts_ema, mps_ema = _build_score_map(oos, "z_base20_ema05_ssot")

    bt_cls = _make_followup_backtester_cls(AuditedSLSQPBacktester)
    shared_cache: Dict[str, Any] = {}
    eng_cache: Dict[pd.Timestamp, Dict[str, float]] = {}

    variants: List[Tuple[str, Dict[str, Any]]] = [
        ("ENGINE_RAW", dict(force_rankpct=False, blend_ml_weight=0.0, krx_mode="none", krx_weight=0.0, slsqp_cost_scale=0.0, slsqp_tax_rate=0.0, cap_mode="soft_wt12")),
        ("ENG65_BASECAT35_EMA05", dict(force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35, krx_mode="none", krx_weight=0.0, slsqp_cost_scale=0.0, slsqp_tax_rate=0.0, cap_mode="soft_wt12")),
        ("EMA05_SLSQP_TAX22_HARD10", dict(force_rankpct=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35, krx_mode="none", krx_weight=0.0, slsqp_cost_scale=1.0, slsqp_tax_rate=0.22, cap_mode="strict_hard10")),
        ("US_CAT35_KRX_RESID35_EMA05", dict(use_us_krx_split=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35, krx_resid_weight=0.35, slsqp_cost_scale=0.0, slsqp_tax_rate=0.0, cap_mode="soft_wt12")),
        ("SPLIT_EMA05_SLSQP_TAX22_HARD10", dict(use_us_krx_split=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35, krx_resid_weight=0.35, slsqp_cost_scale=1.0, slsqp_tax_rate=0.22, cap_mode="strict_hard10")),
        ("SPLIT_EMA05_SLSQP_TAX22_P5", dict(use_us_krx_split=True, blend_ml_dates=dts_ema, blend_ml_maps=mps_ema, blend_ml_weight=0.35, krx_resid_weight=0.35, slsqp_cost_scale=1.0, slsqp_tax_rate=0.22, cap_mode="strict_hard10", p5_secondary_weight=0.15)),
    ]

    sat_res: Dict[str, Any] = {}
    r15_map: Dict[str, pd.Series] = {}
    for lbl, kw in variants:
        bt = bt_cls(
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
        r15_map[lbl] = r["_r15"]
        sat_res[lbl] = {
            "cagr_1x_pct": r["metrics"]["cagr_pct"],
            "sharpe_1x": r["metrics"]["sharpe"],
            "mdd_pct": r["metrics"]["mdd_pct"],
            "cagr_1_5x_pct": r["metrics_15"]["cagr_pct"],
            "sharpe_1_5x": r["metrics_15"]["sharpe"],
            "turnover_ann": r["turnover_ann"],
            "total_friction_bps": r["total_friction_bps"],
            "slsqp_calls": int(bt.slsqp_calls),
            "slsqp_success": int(bt.slsqp_success),
            "p5_active_days": int(bt.p5_active_days),
        }

    base_ema_r = r15_map["ENG65_BASECAT35_EMA05"]
    base_hard_r = r15_map["EMA05_SLSQP_TAX22_HARD10"]
    for lbl in sat_res:
        sat_res[lbl]["dsr_1_5x_vs_ema05"] = _paired_dsr(r15_map[lbl], base_ema_r, n_boot=n_boot) if lbl != "ENG65_BASECAT35_EMA05" else {}
        sat_res[lbl]["dsr_1_5x_vs_ema05_hard10"] = _paired_dsr(r15_map[lbl], base_hard_r, n_boot=n_boot) if lbl != "EMA05_SLSQP_TAX22_HARD10" else {}

    best_sat_lbl = max(
        ("EMA05_SLSQP_TAX22_HARD10", "SPLIT_EMA05_SLSQP_TAX22_HARD10", "SPLIT_EMA05_SLSQP_TAX22_P5"),
        key=lambda k: sat_res[k]["sharpe_1_5x"],
    )

    print("\n=== FOLLOWUP A/B: Part B — Conditional LS TSMOM (VIX/VIX3M & SMA200) ===", flush=True)
    cfgs = _load_verified_core_configs()
    bt_c15 = _build_core_backtester(
        cfgs["KRW_TR_DYNLEV"],
        dynamic_financing_leverage=True,
        financing_hurdle_spread_bps=200.0,
        total_friction_multiplier=cost_mult,
    )
    core_15 = pd.Series(bt_c15.run_simulation().daily_returns).sort_index()
    core_15.index = pd.to_datetime(core_15.index).normalize()

    part_b = _run_conditional_tsmom_part_b(
        core_15.index, core_15, r15_map[best_sat_lbl], cost_mult=cost_mult, n_boot=n_boot,
    )

    payload = {
        "experiment": "FOLLOWUP_US_CAT35_KRX_RESID35_EMA05_SLSQP_TAX22_AND_COND_LS_TSMOM_AB",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "COMPLETED",
        "promotion_status": "SHADOW_ONLY",
        "live_promotion": "BLOCKED",
        "cost_stress_multiplier": float(cost_mult),
        "n_boot": int(n_boot),
        "survivorship_warning": "89 cached stocks; 15 US delisted parquets missing (paid_delisted_ohlcv_vendor=false).",
        "best_satellite_by_1_5x_sharpe": best_sat_lbl,
        "optional_p5_status": {
            "us_insider_parquet": US_INSIDER_PATH.exists(),
            "krx_insider_parquet": KRX_INSIDER_PATH.exists(),
            "filing_sentiment_db": FILING_SENTIMENT_DB.exists(),
        },
        "part_a_satellite": sat_res,
        "part_b_conditional_ls_tsmom": part_b,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[FOLLOWUP_AB] COMPLETED in {payload['elapsed_sec']}s -> {out_json}", flush=True)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Run isolated SHADOW_ONLY follow-up A/B backtests")
    parser.add_argument("--n-boot", type=int, default=2000)
    parser.add_argument("--cost-mult", type=float, default=1.5)
    parser.add_argument("--out-json", default=str(OUT_JSON))
    args = parser.parse_args()
    run_ab(n_boot=args.n_boot, cost_mult=args.cost_mult, out_json=Path(args.out_json))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
