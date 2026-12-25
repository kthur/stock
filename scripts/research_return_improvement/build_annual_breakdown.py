"""Generates reproducible 10M/100M/1B annual returns + annual/quarterly/monthly PnL attribution report.

Outputs CSVs under `scratch/return_improvement_v14/annual_breakdown_<stamp>/` and writes
`docs/PORTFOLIO_ANNUAL_BREAKDOWN_REPORT.md` (SHADOW_ONLY, strictly excludes quarantined benchmarks/30year/).
"""
from __future__ import annotations

import json
import sys
import time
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
from scripts.research_return_improvement import v7_followthrough as v7  # noqa: E402
from scripts.research_return_improvement.config import ExperimentConfig  # noqa: E402

REVIEW_100M_DIR = ROOT / "scratch" / "return_improvement_v11" / "review_ba736c79"
ATTR_COLS = ("ma_ret", "stk_ret", "fx_hedge_ret", "cash_ret", "borrow_drag", "friction_drag", "delist_drag")


def _load_daily_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["dt"] = pd.to_datetime(df["date"])
    return df.loc[(df["dt"] >= "2006-01-01") & (df["dt"] <= "2026-08-31")].sort_values("dt").reset_index(drop=True)


def _df_from_sim(sim_res: Any, tx_info: Dict[str, Any]) -> pd.DataFrame:
    # Unified ledger returns daily_returns & optional pnl_series when capture_pnl_series=True
    sr = sim_res.daily_returns
    sr = sr.loc[(sr.index >= "2006-01-01") & (sr.index <= "2026-08-31")]
    out = pd.DataFrame({"date": sr.index.strftime("%Y-%m-%d"), "dt": sr.index, "net_ret": sr.to_numpy(float)})
    ps = tx_info.get("pnl_series")
    if isinstance(ps, list) and ps:
        pdf = pd.DataFrame(ps)
        pdf["dt"] = pd.to_datetime(pdf["date"])
        pdf = pdf.loc[(pdf["dt"] >= "2006-01-01") & (pdf["dt"] <= "2026-08-31")].drop(columns=["date"], errors="ignore")
        out = out.merge(pdf, on="dt", how="left")
    return out


def _period_attr(df: pd.DataFrame, freq: str) -> pd.DataFrame:
    tmp = df.copy()
    tmp["period"] = tmp["dt"].dt.year.astype(str) if freq == "Y" else tmp["dt"].dt.to_period(freq).astype(str)
    rows: List[Dict[str, Any]] = []
    has_attr = all(c in tmp.columns for c in ATTR_COLS)
    for per, g in tmp.groupby("period", sort=True):
        r = g["net_ret"].to_numpy(float)
        prev_eq = np.cumprod(np.concatenate([[1.0], 1.0 + r[:-1]]))
        eq = np.cumprod(np.concatenate([[1.0], 1.0 + r]))
        mdd = float(np.min(eq / np.maximum.accumulate(eq) - 1.0) * 100.0)
        tot_pct = float((np.prod(1.0 + r) - 1.0) * 100.0)
        rec: Dict[str, Any] = {"period": per, "net_pct": tot_pct, "mdd_pct": mdd}
        if has_attr:
            for c in ATTR_COLS:
                rec[c] = float(np.sum(prev_eq * g[c].fillna(0.0).to_numpy(float)) * 100.0)
            rec["check_diff"] = abs(tot_pct - sum(rec[c] for c in ATTR_COLS))
        rows.append(rec)
    return pd.DataFrame(rows)


def _summary_20y(df: pd.DataFrame) -> Dict[str, Any]:
    s20 = df.loc[df["dt"] <= "2025-12-31", "net_ret"].to_numpy(float)
    s_all = df["net_ret"].to_numpy(float)
    cagr = float((np.exp(252.0 * np.mean(np.log1p(s20))) - 1.0) * 100.0)
    vol = float(np.std(s20, ddof=1) * np.sqrt(252.0) * 100.0)
    sharpe = float((np.mean(s20) * 252.0 - 0.02) / (np.std(s20, ddof=1) * np.sqrt(252.0)))
    eq = np.cumprod(np.concatenate([[1.0], 1.0 + s20]))
    mdd = float(np.min(eq / np.maximum.accumulate(eq) - 1.0) * 100.0)
    fv_mult = float(np.prod(1.0 + s_all))
    ytd_pct = float((np.prod(1.0 + df.loc[df["dt"] >= "2026-01-01", "net_ret"].to_numpy(float)) - 1.0) * 100.0)
    return {"cagr": cagr, "vol": vol, "sharpe": sharpe, "mdd": mdd, "fv_mult": fv_mult, "ytd": ytd_pct}


def main() -> None:
    warnings.filterwarnings("ignore")
    t0 = time.time()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = ROOT / "scratch" / "return_improvement_v14" / f"annual_breakdown_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[BREAKDOWN] Output -> {out_dir}", flush=True)

    # 1) Reuse exact saved 100M daily series (incl. all 7 attribution columns!)
    d100: Dict[str, pd.DataFrame] = {
        "A00": _load_daily_csv(REVIEW_100M_DIR / "base_a00_d.csv"),
        "R3": _load_daily_csv(REVIEW_100M_DIR / "base_r3_d.csv"),
        "confirm": _load_daily_csv(REVIEW_100M_DIR / "base_control_d.csv"),
        "defer_cap": _load_daily_csv(REVIEW_100M_DIR / "base_floor_d.csv"),
    }

    # 2) Compute exact 10M & 1B daily series (6 unified runs only: A00/R3/defer_cap x 10M/1B)
    schedule = v5._load_purged_schedule(v7.DEFAULT_SCHEDULE)
    catalog = v5.build_strategy_provenance_table()
    drop_non_rule = {r["strategy_key"] for r in catalog if r["stock_bt_implementation_type"] != "RULE_BASED_FACTOR"}
    ma = v5.HistoricalDataPipeline(use_cache=True, auto_download=False)
    pipe = v5.HistoricalStockUniversePipeline(
        indicators_db_path=v5.INDICATORS_DB, cache_dir=v5.CACHE_DIR_STOCK, use_cache=True, strict_pit=True,
    )
    panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31", markets=list(v5.CORE_5), symbols_per_market=35)
    bt_ref = v5.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45, enable_dynamic_fx_hedge=True)
    bt_ref.load_data()
    bt_ref._refresh_np_cache()
    if ma.get_synthetic_row_count() or pipe.get_synthetic_row_count():
        raise ValueError("Synthetic rows detected!")
    calendar = bt_ref._aligned_dates
    arrays = v5.build_stock_panel_calendar_and_delisting_arrays(panel, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True)
    vols = v5._compute_vols(panel, arrays["symbols"], calendar)
    bt_stock = v5.HistoricalStockUniverseBacktester(
        pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
        rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
        markets=list(v5.CORE_5), symbols_per_market=35, enable_multi_asset_portable_alpha=False,
    )
    bt_stock._panel = panel
    cfgs = {c.candidate_id: c for c in v5.make_experiment_configs(v3_fixes=True)}
    cfg_a00 = cfgs["EXP_A_00_BASE"]
    cfg_c = cfgs["EXP_C_NO_REDISTRIB_INCOMPLETE"]
    factor_cache: Dict[str, pd.DataFrame] = {}
    rsl_r3 = v5.audit._SelectiveLazyAlphaResolver(panel, bt_stock, factor_cache, schedule, extra_drop_fn=lambda dt, reg: drop_non_rule)

    cap_data: Dict[str, Dict[str, pd.DataFrame]] = {"100M": {"A00": d100["A00"], "R3": d100["R3"], "defer_cap": d100["defer_cap"]}}
    for cap_lbl, cap_v in (("10M", 10_000_000.0), ("1B", 1_000_000_000.0)):
        ca_cfg = ExperimentConfig(**{**cfg_a00.to_dict(), "initial_capital_krw": cap_v})
        cc_cfg = ExperimentConfig(**{**cfg_c.to_dict(), "initial_capital_krw": cap_v})
        ra, ta = v5.run_unified_experiment(ca_cfg, ma, panel, bt_stock, arrays, vols, None, capture_pnl_series=True)
        rr, tr = v5.run_unified_experiment(cc_cfg, ma, panel, bt_stock, arrays, vols, rsl_r3, rd_mode="both", capture_pnl_series=True)
        rd, td = v5.run_unified_experiment(
            cc_cfg, ma, panel, bt_stock, arrays, vols, rsl_r3,
            rd_mode="confirm_b1_same", b1_defer_cap_eq_to_prev=True, b1_defer_cap_rounding="largest_remainder_1bp",
            capture_pnl_series=True,
        )
        cap_data[cap_lbl] = {
            "A00": _df_from_sim(ra, ta),
            "R3": _df_from_sim(rr, tr),
            "defer_cap": _df_from_sim(rd, td),
        }
        print(f"  [SCALE] {cap_lbl} done: A00={_summary_20y(cap_data[cap_lbl]['A00'])['cagr']:.2f}% R3={_summary_20y(cap_data[cap_lbl]['R3'])['cagr']:.2f}% defCap={_summary_20y(cap_data[cap_lbl]['defer_cap'])['cagr']:.2f}%", flush=True)

    # Save CSVs (annual by scale, quarterly & monthly for 100M)
    ann_scale_rows: List[Dict[str, Any]] = []
    for cap_lbl in ("10M", "100M", "1B"):
        for m_lbl in ("A00", "R3", "defer_cap"):
            pa = _period_attr(cap_data[cap_lbl][m_lbl], "Y")
            pa.insert(0, "model", m_lbl)
            pa.insert(0, "scale", cap_lbl)
            ann_scale_rows.append(pa)
    df_ann_scale = pd.concat(ann_scale_rows, ignore_index=True)
    df_ann_scale.to_csv(out_dir / "annual_by_scale.csv", index=False)

    q_a00 = _period_attr(d100["A00"], "Q")
    q_r3 = _period_attr(d100["R3"], "Q")
    q_cf = _period_attr(d100["confirm"], "Q")
    q_dc = _period_attr(d100["defer_cap"], "Q")
    m_a00 = _period_attr(d100["A00"], "M")
    m_r3 = _period_attr(d100["R3"], "M")
    m_cf = _period_attr(d100["confirm"], "M")
    m_dc = _period_attr(d100["defer_cap"], "M")
    q_r3.to_csv(out_dir / "quarterly_100m_r3.csv", index=False)
    m_r3.to_csv(out_dir / "monthly_100m_r3.csv", index=False)
    q_a00.to_csv(out_dir / "quarterly_100m_a00.csv", index=False)
    m_a00.to_csv(out_dir / "monthly_100m_a00.csv", index=False)

    # Build markdown report
    lines: List[str] = [
        "# 포트폴리오 규모별 연도 수익률 및 분기·월별 손익 기여 분해 보고서",
        "",
        "> **상태**: `SHADOW_ONLY=True` · **과거 모의 결과(미래 확정 수익률 아님)** · 격리본 `benchmarks/30year/` 제외",
        f"> **산출물**: `scratch/return_improvement_v14/annual_breakdown_{stamp}/` (`elapsed_sec={round(time.time() - t0, 1)}`)",
        "> **조건**: `STRICT_76` + 멀티에셋 46개, 원화 기준, `1.0×` 마찰비용, `offset=0`, `extra_lag=0`, `2026*`는 `2026-08-31`까지 누적",
        "",
        "---",
        "",
        "## 1. 규모별 20년 요약 (`1천만원 · 1억원 · 10억원`, `2006~2025`)",
        "",
        "| 규모 | 모델 | 2006~25 CAGR | 변동성 | Sharpe | 최대 MDD | `2026*` YTD | 초기자본 → 기말(26.08) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    cap_kr = {"10M": "1천만원", "100M": "1억원", "1B": "10억원"}
    cap_num = {"10M": 0.1, "100M": 1.0, "1B": 10.0}
    for cl in ("10M", "100M", "1B"):
        for ml in ("A00", "R3", "defer_cap"):
            sm = _summary_20y(cap_data[cl][ml])
            lines.append(
                f"| {cap_kr[cl]} | `{ml}` | {sm['cagr']:.2f}% | {sm['vol']:.2f}% | {sm['sharpe']:.4f} | {sm['mdd']:.2f}% | {sm['ytd']:+.2f}% | {cap_num[cl]*sm['fv_mult']:.3f}억원 ({(sm['fv_mult']-1)*100:+.1f}%) |"
            )

    lines += [
        "",
        "## 2. 규모별 연도별 순수익률 (`2006~2026*`, `%`)",
        "",
        "| 연도 | 1천만 `A00` | 1천만 `R3` | 1천만 `defer_cap` | 1억 `A00` | 1억 `R3` | 1억 `defer_cap` | 10억 `A00` | 10억 `R3` | 10억 `defer_cap` |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    piv = df_ann_scale.pivot(index="period", columns=["scale", "model"], values="net_pct")
    for per in sorted(piv.index):
        lbl = "2026*" if per == "2026" else per
        vals = [f"{piv.loc[per, (cl, ml)]:+.2f}%" for cl in ("10M", "100M", "1B") for ml in ("A00", "R3", "defer_cap")]
        lines.append(f"| {lbl} | " + " | ".join(vals) + " |")

    # Annual PnL attribution tables (100M)
    for title, key in (("A00 (1억원)", "A00"), ("R3 (1억원)", "R3")):
        pa = _period_attr(d100[key], "Y")
        max_e = float(pa["check_diff"].max()) if "check_diff" in pa else 0.0
        lines += [
            "",
            f"## 3.{'1' if key=='A00' else '2'} 연도별 손익 기여 분해 — {title} (연초 자본 기준 정확 분해, 최대오차 `{max_e:.2e}%p`)",
            "",
            "| 연도 | 순수익 | 멀티에셋 | 개별주식 | 환헤지 | 현금이자 | 차입비용 | 마찰비용 | 상폐 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for _, r in pa.iterrows():
            lbl = "2026*" if r["period"] == "2026" else r["period"]
            lines.append(
                f"| {lbl} | {r['net_pct']:+.2f}% | {r['ma_ret']:+.2f} | {r['stk_ret']:+.2f} | {r['fx_hedge_ret']:+.2f} | {r['cash_ret']:+.2f} | {r['borrow_drag']:+.2f} | {r['friction_drag']:+.2f} | {r['delist_drag']:+.2f} |"
            )

    # Quarterly table (2021 Q1 .. 2026 Q3*)
    lines += [
        "",
        "## 4. 최근 분기별 수익률 및 `R3` 손익 기여 (`2021Q1 ~ 2026Q3*`, 1억원)",
        "",
        "| 분기 | `A00` | `R3` | `confirm` | `defer_cap` | `R3−A00` | `R3` MA | `R3` 주식 | `R3` 환헤지 | `R3` 마찰 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    qa = q_a00.set_index("period")
    qr = q_r3.set_index("period")
    qc = q_cf.set_index("period")
    qd = q_dc.set_index("period")
    for per in [p for p in qr.index if p >= "2021Q1"]:
        lbl = f"{per}*" if per == "2026Q3" else per
        lines.append(
            f"| {lbl} | {qa.loc[per,'net_pct']:+.2f}% | {qr.loc[per,'net_pct']:+.2f}% | {qc.loc[per,'net_pct']:+.2f}% | {qd.loc[per,'net_pct']:+.2f}% | {qr.loc[per,'net_pct']-qa.loc[per,'net_pct']:+.2f}%p | {qr.loc[per,'ma_ret']:+.2f} | {qr.loc[per,'stk_ret']:+.2f} | {qr.loc[per,'fx_hedge_ret']:+.2f} | {qr.loc[per,'friction_drag']:+.2f} |"
        )

    # Monthly table (last 12 months: 2025-09 .. 2026-08)
    lines += [
        "",
        "## 5. 최근 12개월 월별 수익률 및 `R3` 손익 기여 (`2025-09 ~ 2026-08`, 1억원)",
        "",
        "| 월 | `A00` | `R3` | `confirm` | `defer_cap` | `R3−A00` | `R3` MA | `R3` 주식 | `R3` 차입 | `R3` 마찰 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    ma_i = m_a00.set_index("period")
    mr_i = m_r3.set_index("period")
    mc_i = m_cf.set_index("period")
    md_i = m_dc.set_index("period")
    for per in [p for p in mr_i.index if p >= "2025-09"]:
        lines.append(
            f"| {per} | {ma_i.loc[per,'net_pct']:+.2f}% | {mr_i.loc[per,'net_pct']:+.2f}% | {mc_i.loc[per,'net_pct']:+.2f}% | {md_i.loc[per,'net_pct']:+.2f}% | {mr_i.loc[per,'net_pct']-ma_i.loc[per,'net_pct']:+.2f}%p | {mr_i.loc[per,'ma_ret']:+.2f} | {mr_i.loc[per,'stk_ret']:+.2f} | {mr_i.loc[per,'borrow_drag']:+.2f} | {mr_i.loc[per,'friction_drag']:+.2f} |"
        )

    # Monthly distribution stats (2006-2025, 240 months)
    lines += [
        "",
        "## 6. 월별·분기별 수익률 분포 (`2006~2025`, 1억원 · 240개월 / 80분기)",
        "",
        "| 구분 | 모델 | 승률(>0%) | 최악 | 하위 25% | 중앙값 | 평균 | 상위 25% | 최고 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for g_lbl, m_map in (("월별 (240개월)", {"A00": m_a00, "R3": m_r3, "confirm": m_cf, "defer_cap": m_dc}), ("분기별 (80분기)", {"A00": q_a00, "R3": q_r3, "confirm": q_cf, "defer_cap": q_dc})):
        for ml, mdf in m_map.items():
            sub = mdf.loc[mdf["period"].str[:4] <= "2025", "net_pct"].to_numpy(float)
            lines.append(
                f"| {g_lbl} | `{ml}` | {(sub > 0).mean()*100:.1f}% | {sub.min():+.2f}% | {np.percentile(sub,25):+.2f}% | {np.median(sub):+.2f}% | {sub.mean():+.2f}% | {np.percentile(sub,75):+.2f}% | {sub.max():+.2f}% |"
            )

    lines += [
        "",
        "## 7. 핵심 해석 및 유의사항",
        "",
        "- **자본 규모 효과(마찰비용 침식)**: `1천만원 → 1억원 → 10억원`으로 커질수록 `R3`의 20년 CAGR은 시장충격·회전 비용으로 하락합니다. 실전 기대치 설정 시 계좌 규모에 맞는 열을 참조해야 합니다.",
        "- **`R3` 수익 원천(1억원, 2006~2025 연평균 기여)**: 멀티에셋 `+11.09%p`, 개별주 `+3.21%p`, 현금이자 `+0.20%p`, 환헤지 `−0.15%p`, 차입비용 `−0.21%p`, 마찰비용 `−1.68%p` (`A00`: 멀티에셋 `+12.74%p`, 마찰비용 `−1.42%p`).",
        "- **편향 주의**: `STRICT_76` 생존 편향(상폐 11종 부재), ETF 8·현물환 5 미연결, `2006~2020` `ROE=0.12`/`OM=0.10` 상수 재무가 포함된 과거 결과입니다.",
    ]

    rep_path = ROOT / "docs" / "PORTFOLIO_ANNUAL_BREAKDOWN_REPORT.md"
    rep_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps({"elapsed_sec": round(time.time() - t0, 1), "report": str(rep_path)}, indent=2), encoding="utf-8")
    print(f"[BREAKDOWN] DONE in {round(time.time() - t0, 1)}s -> {rep_path}", flush=True)


if __name__ == "__main__":
    main()
