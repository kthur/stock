"""
src/report_multipage.py
Static Multi-Page Architecture generator facade for Stock Trading System Dashboard.

Heavy sections are modularized under ``src/reporting/multipage_{catalog,styles,chrome,market}.py``;
this module preserves full backward-compatible public exports.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Optional

from src.reporting.multipage_catalog import (
    MARKET_FLAGS,
    STRATEGY_CATALOG,
    get_ssot_catalog_sync_report,
)
from src.reporting.multipage_chrome import (
    _get_generated_markets,
    build_head,
    build_sticky_nav,
    build_strategy_catalog_html,
)
from src.reporting.multipage_market import (
    _build_market_mobile_bottom_nav_html,
    _render_market_page_body,
    build_market_html,
)
from src.reporting.multipage_styles import build_styles

__all__ = [
    "MARKET_FLAGS",
    "STRATEGY_CATALOG",
    "_build_market_mobile_bottom_nav_html",
    "_get_generated_markets",
    "_render_market_page_body",
    "build_all_pages",
    "build_head",
    "build_index_html",
    "build_market_html",
    "build_sticky_nav",
    "build_strategies_html",
    "build_strategy_catalog_html",
    "build_styles",
    "get_ssot_catalog_sync_report",
    "main",
]

def build_index_html(ctx: dict, is_executive_summary: bool = True) -> str:
    """Builds the Executive Summary Dashboard (index.html, < 500 KB)."""
    now_kst = ctx.get("now_kst", "")
    base_styles = ctx.get("style_content", "")
    head_html = build_head(
        title="📈 Stock Prediction Dashboard | Multi-Market & Multi-Asset Quant",
        description="한국(KRX)·미국(US)·Top-20 글로벌 유니버스 37대 다변화 전략, 4-Quadrant 매크로, Unified Portfolio Allocator & 12-Gate 기관 OMS 대시보드",
        active_page="index",
        base_styles=base_styles
    )
    nav_html = build_sticky_nav("index", now_kst, active_markets=_get_generated_markets(ctx))
    body_content = ctx.get("rendered_index_body_summary", ctx.get("rendered_index_body", "")) if is_executive_summary else ctx.get("rendered_index_body", "")
    row2_html = "" if is_executive_summary else ctx.get("rendered_row2_body", "")

    strategy_banner = """
<div class="strategy-page-banner" style="margin: 28px 32px; padding: 24px; background: linear-gradient(135deg, rgba(30,41,59,0.8), rgba(15,23,42,0.9)); border: 1px solid var(--border); border-radius: 12px; text-align: center; box-shadow: 0 4px 20px rgba(0,0,0,0.3);">
  <h3 style="color: var(--accent); font-size: 1.25rem; margin-bottom: 8px;">📚 37대 다변화 알파 전략 &amp; Multi-Asset 퀀트 아키텍처</h3>
  <p style="color: var(--text-secondary); max-width: 820px; margin: 0 auto 16px; font-size: 0.92rem; line-height: 1.5;">
    XGBoost 회귀, Surge, Strict LSTM, VCP, RIM, Stat-Arb, Supply Chain GNN 등 37대 정규 알파의 수학 공식(LaTeX), Cross-Sectional 정규화, 4-Quadrant 글로벌 매크로, BL+HERC+RP+EVT-CVaR 포트폴리오 최적화 및 전략별 라이브 후보 테이블을 전략 백과사전에서 확인하세요.
  </p>
  <a href="strategies.html" class="btn btn-primary" style="display:inline-block; padding: 12px 28px; background: var(--accent); color: #fff; text-decoration: none; border-radius: 8px; font-weight: 700; font-size: 1rem; transition: transform 0.2s ease;">
    ⚡ 37대 전략 백과사전 &amp; 기술 문서 전체 보기 &rarr;
  </a>
</div>
""" if is_executive_summary else ""
    scripts = ctx.get("rendered_script_body_summary", ctx.get("rendered_script_body", "")) if is_executive_summary else ctx.get("rendered_script_body", "")
    drawer = ctx.get("rendered_drawer_body", "")
    bottom = ctx.get("rendered_bottom_body", "")

    html_out = f"""<!DOCTYPE html>
<html lang="ko">
{head_html}
<body>
{nav_html}
{body_content}
{row2_html}
{strategy_banner}
{scripts}
{drawer}
{bottom}
<script>
document.addEventListener('DOMContentLoaded', function() {{
  if (typeof updateMobileNavState === 'function') {{
    updateMobileNavState('ensemble');
  }}
}});
</script>
</body>
</html>"""
    if is_executive_summary:
        def _compress_summary_css(m):
            txt = re.sub(r'/\*.*?\*/', '', m.group(1), flags=re.DOTALL)
            lines = [line.strip() for line in txt.splitlines() if line.strip()]
            return '<style>\n' + '\n'.join(lines) + '\n</style>'

        html_out = re.sub(
            r'<style>(.*?)</style>',
            _compress_summary_css,
            html_out,
            flags=re.DOTALL
        )
        html_out = re.sub(r'\n\s{4,}', '\n  ', html_out)
    return html_out

def build_strategies_html(ctx: dict) -> str:
    """Builds the Strategy Encyclopedia & Technical Docs (strategies.html)."""
    now_kst = ctx.get("now_kst", "")
    base_styles = ctx.get("style_content", "")
    mathjax_script = (
        '<script>'
        'window.MathJax = {'
        ' tex: { inlineMath: [["\\\\(", "\\\\)"]], displayMath: [["\\\\[", "\\\\]"]] },'
        ' options: { ignoreHtmlClass: "tex2jax_ignore", processHtmlClass: "formula-box" }'
        '};'
        '</script>'
        '<script src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js" id="MathJax-script" async></script>'
    )
    head_html = build_head(
        title="📚 37대 퀀트 전략 백과사전 & 기술 문서 | Institutional Quant",
        description="한국 및 미국 주식 37대 다변화 팩터 전략의 정량적 수학 공식, 퀀트 가설, 2D 레짐 민감도 가중치 및 실시간 라이브 후보 종목 전수 수록",
        active_page="strategies",
        extra_head=mathjax_script,
        base_styles=base_styles
    )
    nav_html = build_sticky_nav("strategies", now_kst, active_markets=_get_generated_markets(ctx))
    catalog_html = build_strategy_catalog_html()
    row2_html = ctx.get("rendered_row2_body", "")
    scripts = ctx.get("rendered_script_body", "")
    drawer = ctx.get("rendered_drawer_body", "")
    bottom = ctx.get("rendered_bottom_body", "")

    return f"""<!DOCTYPE html>
<html lang="ko">
{head_html}
<body class="tex2jax_ignore">
{nav_html}
<div class="header">
  <div style="font-size:0.85rem; color:var(--text-secondary); margin-bottom:8px;">
    <a href="index.html" style="color:var(--accent); text-decoration:none;">🏠 메인 대시보드</a> &gt; <span>📚 37대 퀀트 전략 백과사전 &amp; 기술 문서</span>
  </div>
  <div class="header-top-row">
    <div>
      <h1>📚 37대 퀀트 전략 백과사전 &amp; 라이브 후보 종목</h1>
      <p class="header-subtitle">37대 다변화 알파 전략의 수학적 정량 공식(LaTeX), 퀀트 가설, 2D 레짐 민감도 가중치 및 시장별 실시간 스코어링 후보 종목 전수</p>
    </div>
    <div class="header-actions" style="display:flex; gap:10px; align-items:center;">
      <div class="theme-toggle-group">
        <button class="theme-btn active" id="theme-dark" onclick="switchTheme('dark')">🌌 Dark</button>
        <button class="theme-btn" id="theme-terminal" onclick="switchTheme('terminal')">📟 Terminal</button>
        <button class="theme-btn" id="theme-light" onclick="switchTheme('light')">☀️ Light</button>
      </div>
    </div>
  </div>
  <div class="header-meta">
    <span class="badge badge-quant-edition">37 Strategies Encyclopedia</span>
    <span class="badge badge-date">📅 {ctx.get('report_date', 'N/A')}</span>
    <span class="badge badge-updated">🔄 갱신: {now_kst}</span>
  </div>
</div>

{catalog_html}

{row2_html}

{scripts}
{drawer}
{bottom}
</body>
</html>"""


def build_all_pages(ctx: dict, out_dir: Path, out_path: Optional[Path] = None) -> Dict[str, Path]:
    """Generates and writes index, strategies, all 20 global market pages, and allocation_quilt."""
    out_dir.mkdir(parents=True, exist_ok=True)
    generated = {}

    # 1. index.html
    p_index = out_dir / "index.html"
    index_content = build_index_html(ctx, is_executive_summary=True)
    p_index.write_text(index_content, encoding="utf-8", newline="\n")
    generated["index"] = p_index

    # If caller specified a non-index.html out_path (e.g. in test harness), also write to out_path
    if out_path is not None:
        try:
            if out_path.resolve() != p_index.resolve():
                out_path.write_text(index_content, encoding="utf-8", newline="\n")
                generated["out"] = out_path
        except Exception:
            pass

    # 2. strategies.html
    p_strat = out_dir / "strategies.html"
    p_strat.write_text(build_strategies_html(ctx), encoding="utf-8", newline="\n")
    generated["strategies"] = p_strat

    for m in _get_generated_markets(ctx):
        p_mkt = out_dir / f"market_{m.lower()}.html"
        p_mkt.write_text(build_market_html(m, ctx), encoding="utf-8", newline="\n")
        generated[m.lower()] = p_mkt

    # 8. allocation_quilt.html (Novel Investor Asset Class & 11 GICS Sector Periodic Tables)
    try:
        from src.reporting.quilt_report import build_allocation_quilt_html

        now_kst_val = str(ctx.get("now_kst") or ctx.get("generated_at") or "")
        nav_q = build_sticky_nav("quilt", now_kst=now_kst_val, active_markets=list(_get_generated_markets(ctx)))
        p_quilt = out_dir / "allocation_quilt.html"
        p_quilt.write_text(build_allocation_quilt_html(now_kst=now_kst_val, nav_html=nav_q), encoding="utf-8", newline="\n")
        generated["quilt"] = p_quilt
    except Exception:
        pass

    return generated


def main(args_list: Optional[list[str]] = None) -> None:
    """CLI entry point for report_multipage: delegates to generate_report for complete 7-page generation."""
    from src.generate_report import main as generate_report_main
    generate_report_main(args_list)


if __name__ == "__main__":
    main()

