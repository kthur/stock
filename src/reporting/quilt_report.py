"""
src/reporting/quilt_report.py — Novel Investor Periodic Table (Quilt) & Ablation HTML Generator.

Layer 10 (`reporting`) module. Renders standalone `allocation_quilt.html` displaying:
- Interactive Asset Class Periodic Table (color-coded, click-to-highlight, AA_PORTFOLIO emphasis)
- Interactive S&P 500 11 GICS Sector Periodic Table (with XLRE 2015-10 / XLC 2018-06 splice badges)
- Rank persistence & cross-sectional dispersion diagnostics
- Honest unscaled A/B ablation vs static baselines (USD-primary / KRW-secondary metadata)
- SSOT registry & OMS policy caps snapshot (INDEX_ETF 15%, SECTOR_* 15%, RATES_CREDIT 15%)
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.data_layer.multi_asset_registry import (
    DEFAULT_REGION_CLUSTER_CAPS,
    NOVEL_AA_BENCHMARK_WEIGHTS,
    NOVEL_ASSET_CLASS_8_KEYS,
    NOVEL_SECTOR_11_KEYS,
    PARENT_SECTOR_COMBINED_CAPS,
    SPECS_BY_KEY,
)

DEFAULT_QUILT_DATA_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "benchmarks"
    / "allocation_ablation"
    / "allocation_quilt_data.json"
)
DEFAULT_SHADOW_SNAPSHOT_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "benchmarks"
    / "allocation_ablation"
    / "novel_plus_shadow_latest.json"
)

_QUILT_PALETTE: Dict[str, str] = {
    # Asset classes
    "SP500": "#2563eb",
    "SPY_TR": "#111827",
    "RUSSELL2000": "#7c3aed",
    "EFA_DM": "#0891b2",
    "EEM_EM": "#059669",
    "REIT_US": "#d97706",
    "AGG_BOND": "#475569",
    "CREDIT_HY": "#be123c",
    "TBILL_US": "#64748b",
    "AA_PORTFOLIO": "#111827",
    # 11 GICS sectors
    "SECTOR_TECH": "#2563eb",
    "SECTOR_HEALTH": "#0d9488",
    "SECTOR_FINANCIALS": "#4f46e5",
    "SECTOR_ENERGY": "#ea580c",
    "SECTOR_STAPLES": "#65a30d",
    "SECTOR_UTILITIES": "#ca8a04",
    "SECTOR_REAL_ESTATE": "#d97706",
    "SECTOR_CONS_DISC": "#e11d48",
    "SECTOR_INDUSTRIALS": "#0284c7",
    "SECTOR_MATERIALS": "#9333ea",
    "SECTOR_COMM": "#06b6d4",
}


def _load_quilt_data(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    p = path or DEFAULT_QUILT_DATA_PATH
    if not p.exists():
        return None
    try:
        parsed = json.loads(p.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _render_quilt_grid(quilt: Dict[str, Any], table_id: str, inception_dates: Dict[str, str], splice_notes: Dict[str, str]) -> str:
    years = quilt.get("years", [])
    cols_by_year = quilt.get("columns_by_year", {})
    is_partial = quilt.get("is_partial_year", {})
    summary = quilt.get("summary_by_asset", {})
    if not years or not cols_by_year:
        return '<div class="empty-note">백테스트 퀼트 데이터가 아직 생성되지 않았습니다. <code>python scripts/run_allocation_ablation.py</code>를 실행해 주세요.</div>'

    max_rows = max((len(v) for v in cols_by_year.values()), default=0)
    # Show latest 18 years horizontally for comfortable desktop fit (full CSV in benchmarks/)
    disp_years = years[-18:] if len(years) > 18 else years

    header_cells = "".join(
        f'<th>{html.escape(str(yr))}{"*" if is_partial.get(str(yr)) else ""}</th>'
        for yr in disp_years
    )
    body_rows: List[str] = []
    for r_idx in range(max_rows):
        cells = []
        for yr in disp_years:
            items = cols_by_year.get(str(yr), [])
            if r_idx < len(items):
                it = items[r_idx]
                key = str(it.get("key", ""))
                lbl = str(it.get("label", key))
                ret = float(it.get("return_pct", 0.0))
                is_bm = bool(it.get("is_benchmark", False))
                bg = _QUILT_PALETTE.get(key, "#334155")
                bm_cls = " quilt-bm" if is_bm else ""
                inc = inception_dates.get(key, "")
                is_spliced = bool(inc and int(inc[:4]) > int(yr))
                sp_mark = " †" if is_spliced else ""
                sign = "+" if ret > 0 else ""
                title = f"{lbl} ({yr}): {sign}{ret:.2f}%"
                if is_spliced:
                    title += f" | 스플라이스 프록시 (ETF 출시: {inc})"
                if key in splice_notes:
                    title += f" | {splice_notes[key]}"
                cells.append(
                    f'<td class="quilt-cell{bm_cls}" data-group="{html.escape(table_id)}" '
                    f'data-key="{html.escape(key)}" style="background:{bg};" '
                    f'onclick="toggleQuiltHighlight(\'{html.escape(table_id)}\', \'{html.escape(key)}\')" '
                    f'title="{html.escape(title)}">'
                    f'<div class="q-lbl">{html.escape(lbl)}{sp_mark}</div>'
                    f'<div class="q-ret">{sign}{ret:.1f}%</div></td>'
                )
            else:
                cells.append('<td class="quilt-cell quilt-empty"></td>')
        body_rows.append(f"<tr>{''.join(cells)}</tr>")

    # Summary strip
    sum_rows = []
    for key, info in sorted(summary.items(), key=lambda kv: -float(kv[1].get("ann_return_pct", 0.0))):
        bg = _QUILT_PALETTE.get(key, "#334155")
        sum_rows.append(
            f'<tr class="sum-row" onclick="toggleQuiltHighlight(\'{html.escape(table_id)}\', \'{html.escape(key)}\')">'
            f'<td><span class="dot" style="background:{bg};"></span> {html.escape(str(info.get("label", key)))}</td>'
            f'<td>{int(info.get("n_years", 0))}Y</td>'
            f'<td class="num">{float(info.get("ann_return_pct", 0.0)):+.2f}%</td>'
            f'<td class="num">{float(info.get("best_pct", 0.0)):+.2f}%</td>'
            f'<td class="num">{float(info.get("worst_pct", 0.0)):+.2f}%</td>'
            f'<td class="num">{float(info.get("median_pct", 0.0)):+.2f}%</td>'
            f'<td class="num">{float(info.get("std_pct", 0.0)):.2f}%</td>'
            f'<td class="num">{float(info.get("positive_pct", 0.0)):.1f}%</td>'
            f"</tr>"
        )

    pers = quilt.get("persistence", {})
    p_auto = pers.get("avg_rank_autocorr")
    p_win = pers.get("winner_next_avg_rank")
    p_los = pers.get("loser_next_avg_rank")
    p_lbl = pers.get("interpretation", "N/A")
    p_badge = (
        f'<div class="persistence-bar">'
        f'<span>순위 자기상관(Spearman): <strong>{p_auto if p_auto is not None else "N/A"}</strong></span>'
        f'<span>1위 익년 평균 순위: <strong>{p_win if p_win is not None else "N/A"}</strong></span>'
        f'<span>최하위 익년 평균 순위: <strong>{p_los if p_los is not None else "N/A"}</strong></span>'
        f'<span>성향: <strong>{html.escape(str(p_lbl))}</strong></span>'
        f'<button class="btn-reset" onclick="resetQuiltHighlight(\'{html.escape(table_id)}\')">하이라이트 초기화</button>'
        f"</div>"
    )

    return f"""
{p_badge}
<div class="quilt-scroll">
  <table class="quilt-table" id="{html.escape(table_id)}">
    <thead><tr>{header_cells}</tr></thead>
    <tbody>{"".join(body_rows)}</tbody>
  </table>
</div>
<div class="footnote">* 부분 연도(YTD) &nbsp;|&nbsp; † ETF 출시 이전 장기 총수익 스플라이스 프록시 구간</div>
<div class="quilt-scroll" style="margin-top:12px;">
  <table class="summary-table">
    <thead>
      <tr><th>자산 / 섹터</th><th>관측</th><th>연평균(CAGR)</th><th>최고</th><th>최저</th><th>중앙값</th><th>표준편차</th><th>양(+)의 해</th></tr>
    </thead>
    <tbody>{"".join(sum_rows)}</tbody>
  </table>
</div>
"""


def _render_ablation_table(ablations: List[Dict[str, Any]], baselines: Dict[str, Any]) -> str:
    rows: List[str] = []
    for r in ablations:
        if "error" in r:
            rows.append(
                f'<tr><td>{html.escape(str(r.get("preset", "")))}</td>'
                f'<td colspan="9" class="err">{html.escape(str(r.get("error", "")))}</td></tr>'
            )
            continue
        rows.append(
            f'<tr>'
            f'<td><strong>{html.escape(str(r.get("preset", "")))}</strong></td>'
            f'<td>{int(r.get("n_assets", 0))}</td>'
            f'<td>{html.escape(str(r.get("start_date", "")))} ~ {html.escape(str(r.get("end_date", "")))}</td>'
            f'<td>{html.escape(str(r.get("base_currency", "")))}</td>'
            f'<td class="num">{float(r.get("cagr_pct", 0.0)):+.2f}%</td>'
            f'<td class="num">{float(r.get("ann_vol_pct", 0.0)):.2f}%</td>'
            f'<td class="num">{float(r.get("sharpe", 0.0)):.2f}</td>'
            f'<td class="num">{float(r.get("calmar", 0.0)):.2f}</td>'
            f'<td class="num">{float(r.get("mdd_pct", 0.0)):.2f}%</td>'
            f'<td class="num">{float(r.get("annualized_turnover", 0.0)):.2f}x / {float(r.get("total_friction_bps", 0.0)):.0f}bps</td>'
            f'</tr>'
        )
    for bname, bm in (baselines or {}).items():
        if not bm:
            continue
        rows.append(
            f'<tr class="bm-row">'
            f'<td>{html.escape(bname)} <span class="tag-bm">Baseline</span></td>'
            f'<td>-</td>'
            f'<td>{html.escape(str(bm.get("start_date", "")))} ~ {html.escape(str(bm.get("end_date", "")))}</td>'
            f'<td>USD</td>'
            f'<td class="num">{float(bm.get("cagr_pct", 0.0)):+.2f}%</td>'
            f'<td class="num">{float(bm.get("ann_vol_pct", 0.0)):.2f}%</td>'
            f'<td class="num">{float(bm.get("sharpe", 0.0)):.2f}</td>'
            f'<td class="num">{float(bm.get("calmar", 0.0)):.2f}</td>'
            f'<td class="num">{float(bm.get("mdd_pct", 0.0)):.2f}%</td>'
            f'<td class="num">Static</td>'
            f'</tr>'
        )
    if not rows:
        return '<div class="empty-note">Ablation 결과 없음</div>'
    return f"""
<div class="quilt-scroll">
  <table class="summary-table">
    <thead>
      <tr><th>프리셋 / 기준선</th><th>자산수</th><th>기간</th><th>통화</th><th>Net CAGR</th><th>변동성</th><th>Sharpe</th><th>Calmar</th><th>MDD</th><th>회전율 / 마찰</th></tr>
    </thead>
    <tbody>{"".join(rows)}</tbody>
  </table>
</div>
"""


def _render_ssot_table() -> str:
    keys = list(dict.fromkeys(list(NOVEL_ASSET_CLASS_8_KEYS) + list(NOVEL_SECTOR_11_KEYS)))
    rows = []
    for k in keys:
        sp = SPECS_BY_KEY.get(k)
        if sp is None:
            continue
        cap = "25% (Safe-Haven)" if sp.is_safe_haven else "15% (Broad/Sector ETF)"
        rows.append(
            f'<tr>'
            f'<td><code>{html.escape(sp.key)}</code></td>'
            f'<td><strong>{html.escape(sp.execution_ticker or "-")}</strong></td>'
            f'<td>{html.escape(sp.gics_sector or sp.novel_asset_label or "-")}</td>'
            f'<td>{html.escape(sp.asset_class)}</td>'
            f'<td>{html.escape(sp.region_cluster)}</td>'
            f'<td>{html.escape(sp.duplicate_group or "-")}</td>'
            f'<td>{html.escape(sp.inception_date or "-")}</td>'
            f'<td>{html.escape(cap)}</td>'
            f'</tr>'
        )
    return f"""
<div class="quilt-scroll">
  <table class="summary-table">
    <thead>
      <tr><th>SSOT 키</th><th>실행 ETF</th><th>GICS / 자산군</th><th>OMS 클래스</th><th>지역 클러스터</th><th>중복 차단 그룹</th><th>ETF 출시일</th><th>기본 OMS 캡</th></tr>
    </thead>
    <tbody>{"".join(rows)}</tbody>
  </table>
</div>
<div class="footnote">
  지역 클러스터 캡: {html.escape(json.dumps(DEFAULT_REGION_CLUSTER_CAPS))} &nbsp;|&nbsp;
  상위+서브섹터 합산 캡: {html.escape(json.dumps(PARENT_SECTOR_COMBINED_CAPS))} &nbsp;|&nbsp;
  Novel AA 비중: {html.escape(json.dumps(NOVEL_AA_BENCHMARK_WEIGHTS))}
</div>
"""


def _render_shadow_tickets_card(snapshot: Optional[Dict[str, Any]]) -> str:
    if not snapshot:
        return '<div class="empty-note">SHADOW_ONLY 스냅샷이 아직 없습니다. <code>python scripts/run_novel_shadow_allocation.py</code>를 실행해 주세요.</div>'
    tickets = snapshot.get("tickets", [])
    rows = []
    for t in tickets:
        clip_mark = " (CLIPPED)" if t.get("was_clipped") else ""
        px = t.get("close_price_usd")
        px_str = f"${float(px):,.2f}" if isinstance(px, (int, float)) else "-"
        rows.append(
            f'<tr>'
            f'<td><strong>{html.escape(str(t.get("action", "HOLD")))}</strong></td>'
            f'<td><strong>{html.escape(str(t.get("symbol", "")))}</strong> <span class="sub">({html.escape(str(t.get("display_name", "")))})</span></td>'
            f'<td>{html.escape(str(t.get("asset_class", "")))}</td>'
            f'<td>{html.escape(str(t.get("asset_bucket", "")))}</td>'
            f'<td class="num">{float(t.get("max_weight", 0.0)) * 100:.0f}%</td>'
            f'<td class="num">{float(t.get("clipped_weight", 0.0)) * 100:.2f}%{clip_mark}</td>'
            f'<td class="num">{float(t.get("delta_weight", 0.0)) * 100:+.2f}%p</td>'
            f'<td class="num">{html.escape(px_str)}</td>'
            f'<td class="num">${float(t.get("target_usd", 0.0)):,.0f} <span class="sub">(₩{float(t.get("target_krw_memo", 0.0)):,.0f})</span></td>'
            f'</tr>'
        )
    header_meta = (
        f'모드: <strong>{html.escape(str(snapshot.get("mode", "SHADOW_ONLY")))}</strong> &nbsp;|&nbsp; '
        f'Book: <code>{html.escape(str(snapshot.get("book_id", "")))}</code> &nbsp;|&nbsp; '
        f'기준일: <strong>{html.escape(str(snapshot.get("as_of_date", "")))}</strong> &nbsp;|&nbsp; '
        f'4Q: <strong>{html.escape(str(snapshot.get("dominant_quadrant", "")))}</strong> &nbsp;|&nbsp; '
        f'총 투자: <strong>{float(snapshot.get("gross_weight", 0.0)) * 100:.1f}%</strong> / 현금: <strong>{float(snapshot.get("cash_weight", 0.0)) * 100:.1f}%</strong> &nbsp;|&nbsp; '
        f'FX: <code>{html.escape(str(snapshot.get("fx_status", "")))}</code> &nbsp;|&nbsp; '
        f'실주문: <code>{int(snapshot.get("live_orders_submitted", 0))}</code>'
    )
    return f"""
<div class="persistence-bar">{header_meta}</div>
<div class="quilt-scroll">
  <table class="summary-table">
    <thead>
      <tr><th>액션</th><th>ETF</th><th>OMS 클래스</th><th>버킷</th><th>단일 캡</th><th>목표 비중</th><th>변동</th><th>종가(USD)</th><th>목표 금액 (USD / KRW 메모)</th></tr>
    </thead>
    <tbody>{"".join(rows)}</tbody>
  </table>
</div>
<div class="footnote">
  격리 원장: <code>{html.escape(str(snapshot.get("shadow_db_path", "")))}</code> &nbsp;|&nbsp;
  정책 버전: <code>{html.escape(str(snapshot.get("policy_version", "")))}</code> &nbsp;|&nbsp;
  환율 메모: 1 USD = {float(snapshot.get("fx_rate_memo", 0.0)):,.2f} KRW (UNVALIDATED 시 표시 전용)
</div>
"""


def build_allocation_quilt_html(
    *,
    now_kst: str = "",
    quilt_data_path: Optional[Path] = None,
    shadow_snapshot_path: Optional[Path] = None,
    nav_html: str = "",
) -> str:
    data = _load_quilt_data(quilt_data_path) or {}
    shadow_snap = _load_quilt_data(shadow_snapshot_path or DEFAULT_SHADOW_SNAPSHOT_PATH)
    meta = data.get("metadata", {})
    inc_dates = meta.get("inception_dates", {}) or {k: v.inception_date for k, v in SPECS_BY_KEY.items() if v.inception_date}
    splice_notes = {
        "SECTOR_COMM": "2018-09 GICS 대개편 이전 VOX 프록시 체이닝",
        "SECTOR_REAL_ESTATE": "2015-10 이전 VGSIX 프록시 체이닝 (REIT_US와 US_REIT 중복 차단)",
    }
    ac_html = _render_quilt_grid(data.get("asset_class_quilt", {}), "quilt-asset-class", inc_dates, splice_notes)
    sec_html = _render_quilt_grid(data.get("sector_11_quilt", {}), "quilt-sector-11", inc_dates, splice_notes)
    abl_html = _render_ablation_table(data.get("ablations", []), data.get("baselines", {}))
    ssot_html = _render_ssot_table()
    shadow_html = _render_shadow_tickets_card(shadow_snap)
    gen_at = html.escape(str(meta.get("generated_at", now_kst or "-")))
    syn = int(meta.get("synthetic_rows", 0))

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Asset Class &amp; 11 GICS Sector Quilt | Multi-Asset Quant</title>
<style>
  :root {{
    --bg: #0b1220; --surface: #111b2e; --surface2: #17233a; --border: #24334d;
    --text: #e6edf7; --muted: #94a3b8; --accent: #38bdf8;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--text); }}
  .wrap {{ max-width:1480px; margin:0 auto; padding:20px; }}
  .sticky-nav {{ position:sticky; top:0; z-index:40; background:#0f172a; border-bottom:1px solid var(--border); }}
  .sticky-nav-container {{ max-width:1480px; margin:0 auto; padding:10px 20px; display:flex; flex-wrap:wrap; gap:10px; align-items:center; justify-content:space-between; }}
  .sticky-nav-brand {{ color:var(--text); text-decoration:none; font-weight:700; display:flex; align-items:center; gap:8px; }}
  .sticky-nav-links {{ display:flex; flex-wrap:wrap; gap:6px; }}
  .nav-link {{ color:var(--muted); text-decoration:none; padding:5px 10px; border-radius:6px; font-size:0.84rem; }}
  .nav-link:hover, .nav-link.active {{ background:var(--surface2); color:var(--text); }}
  .badge {{ font-size:0.72rem; padding:2px 8px; border-radius:999px; background:#1e293b; border:1px solid var(--border); color:var(--accent); }}
  .card {{ background:var(--surface); border:1px solid var(--border); border-radius:12px; padding:18px; margin-bottom:18px; }}
  .card h2 {{ margin:0 0 8px; font-size:1.15rem; }}
  .sub {{ color:var(--muted); font-size:0.84rem; margin:0 0 12px; }}
  .persistence-bar {{ display:flex; flex-wrap:wrap; gap:14px; align-items:center; background:var(--surface2); padding:8px 12px; border-radius:8px; margin-bottom:10px; font-size:0.82rem; }}
  .btn-reset {{ margin-left:auto; background:#1e293b; color:var(--text); border:1px solid var(--border); border-radius:6px; padding:4px 10px; cursor:pointer; font-size:0.78rem; }}
  .quilt-scroll {{ overflow-x:auto; }}
  .quilt-table {{ border-collapse:separate; border-spacing:3px; min-width:980px; width:100%; }}
  .quilt-table th {{ font-size:0.76rem; color:var(--muted); padding:4px; text-align:center; }}
  .quilt-cell {{ border-radius:6px; padding:6px 4px; text-align:center; color:#fff; cursor:pointer; transition:opacity .15s, transform .12s; vertical-align:middle; min-width:68px; }}
  .quilt-cell:hover {{ transform:scale(1.03); }}
  .quilt-cell.dimmed {{ opacity:0.18; }}
  .quilt-cell.quilt-bm {{ outline:2px dashed #facc15; outline-offset:-2px; }}
  .quilt-empty {{ background:transparent !important; cursor:default; }}
  .q-lbl {{ font-size:0.66rem; font-weight:600; line-height:1.15; white-space:nowrap; }}
  .q-ret {{ font-size:0.78rem; font-weight:700; margin-top:2px; }}
  .summary-table {{ width:100%; border-collapse:collapse; font-size:0.82rem; min-width:680px; }}
  .summary-table th, .summary-table td {{ padding:7px 9px; border-bottom:1px solid var(--border); text-align:left; }}
  .summary-table th {{ color:var(--muted); font-weight:600; }}
  .summary-table td.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
  .sum-row {{ cursor:pointer; }} .sum-row:hover {{ background:var(--surface2); }}
  .bm-row {{ background:rgba(56,189,248,0.06); }}
  .tag-bm {{ font-size:0.68rem; color:#facc15; border:1px solid #facc1555; border-radius:4px; padding:1px 5px; margin-left:4px; }}
  .dot {{ display:inline-block; width:10px; height:10px; border-radius:3px; vertical-align:middle; margin-right:5px; }}
  .footnote {{ color:var(--muted); font-size:0.75rem; margin-top:8px; }}
  .empty-note {{ color:var(--muted); padding:16px; background:var(--surface2); border-radius:8px; }}
  .err {{ color:#f87171; }}
  code {{ background:#0f172a; padding:1px 5px; border-radius:4px; font-size:0.78rem; }}
</style>
</head>
<body>
{nav_html}
<div class="wrap">
  <div class="card">
    <h2>🧩 Asset Class &amp; 11 GICS Sector Periodic Tables (Novel Investor Style)</h2>
    <p class="sub">
      생성: {gen_at} &nbsp;|&nbsp; 비스케일 원시 총수익(<code>return_multiplier=1.0</code>) &nbsp;|&nbsp; 합성 행: <code>{syn}</code> &nbsp;|&nbsp; 기준 통화: USD Total Return (백테스트 Ablation은 KRW/USD 병기)
    </p>
  </div>

  <div class="card">
    <h2>1. Asset Class Returns Quilt (8대 자산군 + AA Portfolio)</h2>
    <p class="sub">셀 클릭 시 해당 자산군의 연도별 순위 이동 경로를 강조 표시합니다. 노란 점선 테두리는 Novel Investor 고정 비중 <code>AA_PORTFOLIO</code>(연 1회 리밸런싱)입니다.</p>
    {ac_html}
  </div>

  <div class="card">
    <h2>2. S&amp;P 500 11 GICS Sector Performance Quilt</h2>
    <p class="sub">11대 GICS 섹터 전체 + <code>S&amp;P 500</code> 기준선. <code>XLRE</code>(2015-10), <code>XLC</code>(2018-06) 출시 이전 구간은 프록시 체이닝(†)으로 표기합니다.</p>
    {sec_html}
  </div>

  <div class="card">
    <h2>3. Honest Unscaled A/B Ablation (SPY Total-Return &amp; Price-Only 병기)</h2>
    <p class="sub">기존 46종 <code>MULTI_ASSET</code> 기준선 보존 확인 및 50종(GICS 완성), 54종(Hybrid Dedup), Novel Investor 8/12/11 프리셋 대조. <code>SPY_TR_BH_*</code>는 배당 재투자 총수익(Total Return), <code>SP500_PRICE_BH_*</code>는 <code>^GSPC</code> 가격지수 기준입니다.</p>
    {abl_html}
  </div>

  <div class="card">
    <h2>4. NOVEL_ASSET_CLASS_PLUS — SHADOW_ONLY 현재 목표 비중 티켓</h2>
    <p class="sub">격리 원장 기반 1.0x Long-Only 모의 배분 스냅샷 (실주문 차단, <code>AGG_BOND</code> 25% Safe-Haven 캡 · 광의/섹터 ETF 15% 캡 적용).</p>
    {shadow_html}
  </div>

  <div class="card">
    <h2>5. SSOT 레지스트리 &amp; OMS 집중도 정책 매핑</h2>
    <p class="sub">단일 원천 <code>src/data_layer/multi_asset_registry.py</code> 기반 — <code>INDEX_ETF</code>/<code>SECTOR_*</code>(15%) 및 <code>SAFE_HAVEN</code>(<code>AGG</code> 포함, 25%), <code>sector_totals</code> 개별주+ETF 합산 25% 게이트 자동 연계.</p>
    {ssot_html}
  </div>
</div>
<script>
function toggleQuiltHighlight(tableId, key) {{
  const cells = document.querySelectorAll(`.quilt-cell[data-group="${{tableId}}"]`);
  let alreadyFocused = false;
  cells.forEach(c => {{
    if (c.dataset.key === key && !c.classList.contains('dimmed') && document.querySelectorAll(`.quilt-cell[data-group="${{tableId}}"].dimmed`).length > 0) {{
      alreadyFocused = true;
    }}
  }});
  if (alreadyFocused) {{
    resetQuiltHighlight(tableId);
    return;
  }}
  cells.forEach(c => {{
    if (!c.dataset.key) return;
    c.classList.toggle('dimmed', c.dataset.key !== key);
  }});
}}
function resetQuiltHighlight(tableId) {{
  document.querySelectorAll(`.quilt-cell[data-group="${{tableId}}"]`).forEach(c => c.classList.remove('dimmed'));
}}
</script>
</body>
</html>
"""
