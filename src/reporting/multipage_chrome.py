"""
src/reporting/multipage_chrome.py — Shared Head, Navigation & Strategy Catalog HTML Builders.

Extracted from ``src/report_multipage.py`` to keep a strict acyclic reporting package DAG.
"""

from __future__ import annotations

import json
from typing import Optional

from src.reporting.multipage_catalog import MARKET_FLAGS, STRATEGY_CATALOG
from src.reporting.multipage_styles import build_styles

def build_head(title: str, description: str, active_page: str, extra_head: str = "", base_styles: str = "") -> str:
    """Generates the unified <head> block for pages."""
    favicon_svg = (
        "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
        "<text y='.9em' font-size='90'>📈</text></svg>"
    )
    theme_script = """<script>
(function() {
  try {
    var t = localStorage.getItem('quant_theme') || localStorage.getItem('app_theme') || localStorage.getItem('theme');
    if (t) document.documentElement.setAttribute('data-theme', t);
    var d = localStorage.getItem('table_density');
    if (d === 'compact') {
      document.documentElement.classList.add('table-compact');
      if (document.body) document.body.classList.add('table-compact');
    }
    var f = localStorage.getItem('quant_font_scale');
    if (f) {
      document.documentElement.classList.remove('font-scale-small', 'font-scale-normal', 'font-scale-large');
      document.documentElement.classList.add('font-scale-' + f);
      if (document.body) {
        document.body.classList.remove('font-scale-small', 'font-scale-normal', 'font-scale-large');
        document.body.classList.add('font-scale-' + f);
      }
    }
  } catch(e) {}
})();
</script>"""
    return f"""<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
<title>{title}</title>
<meta name="description" content="{description}">
<meta name="theme-color" content="#131b26" id="meta-theme-color">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Quant Alpha">
<meta name="application-name" content="Quant Alpha">
<meta name="format-detection" content="telephone=no">
<link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin>
<link rel="dns-prefetch" href="https://cdn.jsdelivr.net">
<link rel="icon" href="{favicon_svg}">
{theme_script}
<script src="https://cdn.jsdelivr.net/npm/chart.js" defer></script>
{extra_head}
{build_styles(base_styles)}
</head>"""

def _get_generated_markets(ctx: Optional[dict]) -> list[str]:
    """Returns all canonical Top-20 global markets plus any extra populated markets."""
    from src.reporting.market_registry import GLOBAL_20_MARKETS

    mkts = list(GLOBAL_20_MARKETS)
    if not ctx:
        return mkts
    ensemble = ctx.get("ensemble")
    if ensemble and getattr(ensemble, "markets", None):
        for em in ensemble.markets:
            if getattr(em, "rows", None) and em.market not in mkts:
                mkts.append(em.market)
    return mkts


def build_sticky_nav(
    active_page: str,
    now_kst: str = "",
    active_markets: Optional[list[str]] = None,
) -> str:
    """Builds the sticky top navigation bar with Core 5 + grouped Global (15) dropdown."""
    from src.reporting.market_registry import (
        CORE_5_MARKETS,
        GLOBAL_20_MARKETS,
        MARKET_REGIONS,
        format_market_label,
        get_session_schedule_payload,
    )

    pages = [
        ("index", "index.html", "🏠 메인 대시보드"),
        ("strategies", "strategies.html", "📚 전략 도감 (37)"),
        ("quilt", "allocation_quilt.html", "🧩 자산·섹터 퀼트"),
    ]
    mkts = active_markets or list(GLOBAL_20_MARKETS)
    core_set = set(CORE_5_MARKETS)
    core_mkts = [m for m in CORE_5_MARKETS if m in mkts]
    intl_mkts = [m for m in mkts if m not in core_set]

    for m in core_mkts:
        pages.append((m.lower(), f"market_{m.lower()}.html", format_market_label(m)))

    links_html = []
    for pid, href, label in pages:
        is_active = (active_page.lower() == pid.lower())
        active_cls = "nav-link active nav-active" if is_active else "nav-link"
        links_html.append(f'<a href="{href}" class="{active_cls}">{label}</a>')

    intl_active = active_page.upper() in {m.upper() for m in intl_mkts}
    global_dropdown_html = ""
    if intl_mkts:
        intl_set = set(intl_mkts)
        region_blocks = []
        handled = set()
        for reg in MARKET_REGIONS:
            if reg["id"] == "CORE_5":
                continue
            r_mkts = [m for m in reg["markets"] if m in intl_set]  # type: ignore[union-attr]
            if not r_mkts:
                continue
            handled.update(r_mkts)
            items = []
            for m in r_mkts:
                is_active = (active_page.lower() == m.lower())
                active_cls = "nav-link active nav-active" if is_active else "nav-link"
                items.append(
                    f'<a href="market_{m.lower()}.html" class="{active_cls}">'
                    f'<span class="session-dot" data-session-mkt="{m}"></span>'
                    f'{format_market_label(m)}</a>'
                )
            region_blocks.append(
                f'<div class="nav-global-region">'
                f'<div class="nav-global-region-title">{reg["icon"]} {reg["label"]} ({len(r_mkts)})</div>'
                f'<div class="nav-global-region-grid">{"".join(items)}</div>'
                f'</div>'
            )
        extra_mkts = [m for m in intl_mkts if m not in handled]
        if extra_mkts:
            items = [
                f'<a href="market_{m.lower()}.html" class="{"nav-link active nav-active" if active_page.lower() == m.lower() else "nav-link"}">'
                f'{MARKET_FLAGS.get(m, "🌐")} {m}</a>'
                for m in extra_mkts
            ]
            region_blocks.append(
                f'<div class="nav-global-region">'
                f'<div class="nav-global-region-title">🌐 기타 시장 ({len(extra_mkts)})</div>'
                f'<div class="nav-global-region-grid">{"".join(items)}</div>'
                f'</div>'
            )
        trigger_cls = "nav-global-trigger has-active" if intl_active else "nav-global-trigger"
        trigger_label = (
            f'{format_market_label(active_page.upper())} ▾'
            if intl_active
            else f'🌐 글로벌 ({len(intl_mkts)}) ▾'
        )
        global_dropdown_html = (
            f'<div class="nav-global-dropdown" id="nav-global-dropdown">'
            f'<button type="button" class="{trigger_cls}" id="nav-global-trigger" '
            f'aria-expanded="false" aria-controls="nav-global-menu" onclick="toggleGlobalNav(event)">'
            f'{trigger_label}</button>'
            f'<div class="nav-global-menu" id="nav-global-menu" role="menu">'
            f'{"".join(region_blocks)}'
            f'</div></div>'
        )

    schedule_json = json.dumps(get_session_schedule_payload(), ensure_ascii=False).replace("</", "<\\/")

    return f"""<!-- Sticky Global Navigation Bar -->
<header class="sticky-nav">
  <div class="sticky-nav-container">
    <a href="index.html" class="sticky-nav-brand">
      <span class="brand-icon">📈</span>
      <span class="brand-text">QUANT DASHBOARD</span>
      <span class="badge badge-quant-edition">Top-20 Global</span>
    </a>
    <nav class="sticky-nav-links">
      {"".join(links_html)}
      {global_dropdown_html}
    </nav>
    <div class="sticky-nav-actions" style="display:flex; align-items:center; gap:8px;">
      <span id="live-market-status" class="market-status-pill" title="실시간 글로벌 시장 거래 세션 상태">⚪ 장마감</span>
      <button class="btn-shortcuts-toggle" onclick="toggleShortcutsModal()" title="단축키 안내 (?)" style="background:var(--surface2); border:1px solid var(--border); color:var(--text-secondary); border-radius:6px; padding:3px 8px; font-size:0.75rem; cursor:pointer; font-weight:600;">⌨️ ?</button>
      <span class="nav-update-time" style="font-size:0.78rem; color:var(--text-secondary);">🔄 {now_kst}</span>
    </div>
  </div>
</header>
<!-- Global Keyboard Shortcuts Modal -->
<div id="shortcuts-modal-overlay" class="shortcuts-modal-overlay" onclick="if(event.target===this) toggleShortcutsModal()">
  <div class="shortcuts-modal-content" role="dialog" aria-modal="true" aria-labelledby="shortcuts-title">
    <div class="shortcuts-modal-title">
      <span id="shortcuts-title">⌨️ 퀀트 대시보드 단축키 안내</span>
      <button onclick="toggleShortcutsModal()" aria-label="닫기" style="background:none; border:none; color:var(--muted); font-size:22px; cursor:pointer; line-height:1;">&times;</button>
    </div>
    <div class="shortcuts-modal-body">
      <div class="shortcut-row"><span>통합 종목 검색창 포커스</span><div><span class="shortcut-key">Ctrl + K</span> / <span class="shortcut-key">/</span></div></div>
      <div class="shortcut-row"><span>모달 / 종목 드로어 닫기</span><div><span class="shortcut-key">Esc</span></div></div>
      <div class="shortcut-row"><span>드로어 종목 이전 / 다음 탐색</span><div><span class="shortcut-key">←</span> / <span class="shortcut-key">→</span></div></div>
      <div class="shortcut-row"><span>테마 순환 (Dark / Terminal / Light)</span><div><span class="shortcut-key">t</span></div></div>
      <div class="shortcut-row"><span>테이블 밀도 전환 (표준 / 컴팩트)</span><div><span class="shortcut-key">d</span></div></div>
      <div class="shortcut-row"><span>단축키 도움말 팝업 열기 / 닫기</span><div><span class="shortcut-key">?</span></div></div>
    </div>
  </div>
</div>
<script>
function toggleShortcutsModal() {{
  var modal = document.getElementById('shortcuts-modal-overlay');
  if (!modal) return;
  var isShown = modal.style.display === 'flex';
  modal.style.display = isShown ? 'none' : 'flex';
}}
function toggleGlobalNav(e) {{
  if (e && e.stopPropagation) e.stopPropagation();
  var dd = document.getElementById('nav-global-dropdown');
  var btn = document.getElementById('nav-global-trigger');
  if (!dd || !btn) return;
  var isOpen = dd.classList.toggle('open');
  btn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
}}
document.addEventListener('click', function(e) {{
  var dd = document.getElementById('nav-global-dropdown');
  var btn = document.getElementById('nav-global-trigger');
  if (dd && dd.classList.contains('open') && !dd.contains(e.target)) {{
    dd.classList.remove('open');
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }}
}});
document.addEventListener('keydown', function(e) {{
  if (e.key === 'Escape') {{
    var dd = document.getElementById('nav-global-dropdown');
    var btn = document.getElementById('nav-global-trigger');
    if (dd && dd.classList.contains('open')) {{
      dd.classList.remove('open');
      if (btn) btn.setAttribute('aria-expanded', 'false');
    }}
  }}
}});
(function() {{
  var active = document.querySelector('.sticky-nav-links > .active, .sticky-nav-links > .nav-active');
  var navLinks = document.querySelector('.sticky-nav-links');
  if (active && navLinks && typeof navLinks.scrollTo === 'function') {{
    navLinks.scrollLeft = Math.max(0, active.offsetLeft - (navLinks.clientWidth - active.offsetWidth) / 2);
  }} else if (active && active.scrollIntoView) {{
    active.scrollIntoView({{ inline: 'center', block: 'nearest' }});
  }}
  try {{
    var SCHED = {schedule_json};
    var now = new Date();
    var utc = now.getTime() + (now.getTimezoneOffset() * 60000);
    var kst = new Date(utc + (3600000 * 9));
    var day = kst.getDay();
    var tVal = kst.getHours() * 60 + kst.getMinutes();
    var openList = [];
    var totalCount = Object.keys(SCHED).length;
    var activeRegions = {{}};
    function _isOpenSession(hours, d, tv) {{
      for (var i = 0; i < hours.length; i++) {{
        var s = hours[i][0], e = hours[i][1];
        if (s <= e) {{
          if (d >= 1 && d <= 5 && tv >= s && tv < e) return true;
        }} else {{
          if (tv >= s && d >= 1 && d <= 5) return true;
          if (tv < e && d >= 2 && d <= 6) return true;
        }}
      }}
      return false;
    }}
    Object.keys(SCHED).forEach(function(m) {{
      var info = SCHED[m];
      var isOpen = _isOpenSession(info.hours || [], day, tVal);
      if (isOpen) {{
        openList.push(info.flag + ' ' + info.label);
        activeRegions[info.region] = true;
      }}
      document.querySelectorAll('[data-session-mkt="' + m + '"]').forEach(function(dot) {{
        dot.classList.toggle('is-open', isOpen);
        dot.title = info.label + (isOpen ? ' 정규장 개장' : ' 휴장');
      }});
    }});
    var badge = document.getElementById('live-market-status');
    if (badge) {{
      if (openList.length > 0) {{
        var rLabels = [];
        if (activeRegions.CORE_5) rLabels.push('KR·US');
        if (activeRegions.ASIA_DEV || activeRegions.ASIA_EMG) rLabels.push('아시아');
        if (activeRegions.EUROPE) rLabels.push('유럽');
        if (activeRegions.COMMODITY) rLabels.push('원자재');
        badge.textContent = '🟢 ' + openList.length + '/' + totalCount + ' 장중' + (rLabels.length ? ' (' + rLabels.join('·') + ')' : '');
        badge.className = 'market-status-pill session-krx';
        badge.title = '현재 정규장 개장 시장:\\n' + openList.join(', ');
      }} else if (day === 0 || day === 6) {{
        badge.textContent = '⚪ 주말 휴장 (0/' + totalCount + ')';
        badge.className = 'market-status-pill';
        badge.title = '주말 휴장 중 (KST 기준)';
      }} else {{
        badge.textContent = '⚪ 전 시장 휴장 (0/' + totalCount + ')';
        badge.className = 'market-status-pill';
        badge.title = '현재 정규장 개장 시장 없음 (KST 기준)';
      }}
    }}
  }} catch(e) {{}}
}})();
</script>
"""

def build_strategy_catalog_html() -> str:
    """Builds the 37-strategy encyclopedia cards with LaTeX formulas and regime weights."""
    _regime_short_labels = {
        "BULL_LOW_VOL": "강세·저",
        "BULL_HIGH_VOL": "강세·고",
        "BEAR_LOW_VOL": "약세·저",
        "BEAR_HIGH_VOL": "약세·고",
        "SIDEWAYS_LOW_VOL": "횡보·저",
        "SIDEWAYS_HIGH_VOL": "횡보·고",
    }
    cards_html = []
    for s in STRATEGY_CATALOG:
        cat_badge_class = "badge-cat-ai" if "AI" in s["category"] else ("badge-cat-mom" if "모멘텀" in s["category"] else ("badge-cat-val" if "가치" in s["category"] else ("badge-cat-flow" if "수급" in s["category"] else "badge-cat-macro")))
        regimes_th = "".join([f"<th>{_regime_short_labels.get(k, k[:4])}</th>" for k in s["regime_weights"].keys()])
        regimes_td = "".join([f"<td>{v:.1f}</td>" for v in s["regime_weights"].values()])

        cards_html.append(f"""
        <div class="strat-encyclopedia-card" id="strat-card-{s['id']}">
          <div class="strat-card-top">
            <div class="strat-card-title-box">
              <span class="strat-card-title">{s['num']}. {s['name']}</span>
              <span class="strat-card-title-en">{s['name_en']}</span>
            </div>
            <span class="badge {cat_badge_class}">{s['category']}</span>
          </div>
          <div class="formula-box">
            \\[ {s['formula']} \\]
          </div>
          <div class="strat-desc-text">
            <strong>퀀트 가설:</strong> {s['intuition']}
          </div>
          <div class="strat-meta-row">
            <div><strong>입력 팩터:</strong> {s['inputs']}</div>
            <div><strong>데이터 소스 &amp; 주기:</strong> {s['data_source']}</div>
            <div>
              <strong>2D 시장 레짐 민감도 가중치:</strong>
              <table class="strat-regime-mini-table">
                <thead><tr>{regimes_th}</tr></thead>
                <tbody><tr>{regimes_td}</tr></tbody>
              </table>
            </div>
          </div>
          <div class="strat-card-footer">
            <a href="#panel-{s['id']}" onclick="switchTabById('{s['id']}')" class="btn btn-outline" style="min-height:44px; font-size:0.85rem; text-decoration:none; padding:8px 16px; display:inline-flex; align-items:center; justify-content:center; box-sizing:border-box; color:var(--accent); background:var(--accent-glow); border:1px solid var(--accent); border-radius:8px; font-weight:600;">
              📊 라이브 후보 종목 보러가기 &darr;
            </a>
          </div>
        </div>""")

    return f"""
<div class="encyclopedia-intro">
  <div style="background:var(--surface); border:1px solid var(--border); border-radius:10px; padding:20px; margin-bottom:16px;">
    <h3 style="color:var(--text-primary); margin-bottom:8px;">💡 37대 다변화 전략 아키텍처 개요</h3>
    <p style="color:var(--text-secondary); font-size:0.9rem; line-height:1.6; margin:0;">
      본 시스템은 단일 알파의 시장 국면별 취약성을 극복하기 위해 <strong>5대 핵심 카테고리(AI/머신러닝, 모멘텀/가격액션, 가치/어닝, 수급/미시구조, 거시/밸류체인)</strong>에 걸친 37대 독립 알파 전략을 병행 운용합니다.
      각 전략은 2D 시장 레짐(Bull/Bear/Sideways x Low/High Vol)에 따라 동적으로 가중치가 조절되며, Gram-Schmidt 직교화 및 PCA-ZCA Whitening을 통해 다중공선성을 배제한 순수 알파를 추출합니다.
    </p>
  </div>
</div>
<div class="encyclopedia-grid">
  {"".join(cards_html)}
</div>
"""
