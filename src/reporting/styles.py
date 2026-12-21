"""
src/reporting/styles.py — Shared Dashboard CSS Styles & Drawer Markup
"""
from __future__ import annotations

REPORT_STYLE_HTML = """<style>
  :root {
    color-scheme: dark;
    --bg: #0b0f17;
    --surface: #131b26;
    --surface2: #1c2636;
    --surface3: #263346;
    --border: #2d3b4e;
    --border-color: #2d3b4e;
    --border-subtle: #1e293b;
    --text: #e2e8f0;
    --text-primary: #e2e8f0;
    --text-bright: #ffffff;
    --muted: #94a3b8;
    --text-secondary: #94a3b8;
    --green: #10b981;
    --green-glow: rgba(16, 185, 129, 0.2);
    --red: #f43f5e;
    --red-glow: rgba(244, 63, 94, 0.2);
    --yellow: #f59e0b;
    --blue: #3b82f6;
    --accent: #38bdf8;
    --accent-glow: rgba(56, 189, 248, 0.25);
    --purple: #a855f7;
    --shadow-sm: 0 2px 8px rgba(0,0,0,0.3);
    --shadow-md: 0 6px 20px rgba(0,0,0,0.45);
    --shadow-lg: 0 12px 36px rgba(0,0,0,0.65);
    --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    --radius-sm: 6px;
    --radius-md: 10px;
    --radius-lg: 14px;
    --radius-pill: 9999px;
  }

  [data-theme="terminal"] {
    color-scheme: dark;
    --bg: #04080d;
    --surface: #0a111a;
    --surface2: #101c2b;
    --surface3: #18293d;
    --border: #1e3a5f;
    --border-color: #1e3a5f;
    --border-subtle: #132438;
    --text: #00ff66;
    --text-primary: #00ff66;
    --text-bright: #55ff99;
    --muted: #009944;
    --text-secondary: #00cc55;
    --green: #00ff66;
    --green-glow: rgba(0, 255, 102, 0.25);
    --red: #ff3355;
    --red-glow: rgba(255, 51, 85, 0.25);
    --yellow: #ffcc00;
    --blue: #00d4ff;
    --accent: #00e5ff;
    --accent-glow: rgba(0, 229, 255, 0.3);
    --purple: #cc66ff;
  }

  [data-theme="light"] {
    color-scheme: light;
    --bg: #f8fafc;
    --surface: #ffffff;
    --surface2: #f1f5f9;
    --surface3: #e2e8f0;
    --border: #cbd5e1;
    --border-color: #cbd5e1;
    --border-subtle: #e2e8f0;
    --text: #0f172a;
    --text-primary: #0f172a;
    --text-bright: #020617;
    --muted: #475569;
    --text-secondary: #334155;
    --green: #059669;
    --green-glow: rgba(5, 150, 105, 0.15);
    --red: #e11d48;
    --red-glow: rgba(225, 29, 72, 0.15);
    --yellow: #d97706;
    --blue: #2563eb;
    --accent: #0284c7;
    --accent-glow: rgba(2, 132, 199, 0.15);
    --purple: #7c3aed;
    --shadow-sm: 0 1px 4px rgba(0,0,0,0.06);
    --shadow-md: 0 4px 14px rgba(0,0,0,0.08);
    --shadow-lg: 0 10px 28px rgba(0,0,0,0.12);
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { overflow-x: hidden; overflow-x: clip; width: 100%; max-width: 100vw; background: var(--bg); color: var(--text); font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Noto Sans KR', sans-serif; font-size: 13.5px; line-height: 1.5; transition: background-color .2s, color .2s; }
  .stock-link { color: var(--accent); text-decoration: none; font-weight: 600; font-family: var(--font-mono); }
  .stock-link:hover { text-decoration: underline; color: #79c0ff; }

  /* Header */
  .header { background: linear-gradient(135deg, var(--bg) 0%, var(--surface2) 60%, var(--bg) 100%); border-bottom: 1px solid var(--border); padding: 20px 32px; }
  .header-top-row { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 14px; }
  .header h1 { font-size: 22px; font-weight: 800; background: linear-gradient(90deg, #38bdf8, #34d399); -webkit-background-clip: text; -webkit-text-fill-color: transparent; background-clip: text; display: flex; align-items: center; gap: 8px; }
  .badge-quant-edition { font-size: 11px; font-weight: 700; color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.4); background: rgba(56, 189, 248, 0.12); padding: 2px 8px; border-radius: 12px; vertical-align: middle; -webkit-text-fill-color: initial; }
  .header-subtitle { font-size: 12px; color: var(--muted); margin-top: 4px; }
  
  /* Theme Switcher */
  .theme-toggle-group { display: inline-flex; background: var(--surface); border: 1px solid var(--border); border-radius: 20px; padding: 2px; }
  .theme-btn { background: transparent; border: none; color: var(--muted); font-size: 11.5px; font-weight: 600; padding: 4px 10px; border-radius: 16px; cursor: pointer; transition: all .15s; outline: none; }
  .theme-btn.active { background: var(--accent); color: #fff; box-shadow: 0 0 8px var(--accent-glow); }

  .header-meta { display: flex; gap: 10px; margin-top: 12px; flex-wrap: wrap; align-items: center; }
  .badge { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 20px; font-size: 11.5px; font-weight: 600; border: 1px solid; }
  .badge-date { color: var(--muted); border-color: var(--border); background: var(--surface2); }
  .badge-updated { color: var(--muted); border-color: var(--border); background: var(--surface2); font-size: 11px; }

  /* Live Market Hours Badges */
  .market-hours-badge { background: var(--surface2); border: 1px solid var(--border); color: var(--text); }
  .pulse-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
  .pulse-dot.open { background: #10b981; box-shadow: 0 0 8px #10b981; animation: pulse-anim 1.8s infinite; }
  .pulse-dot.pre { background: #f59e0b; box-shadow: 0 0 6px #f59e0b; }
  .pulse-dot.closed { background: #64748b; }
  @keyframes pulse-anim { 0%, 100% { transform: scale(1); opacity: 1; } 50% { transform: scale(1.35); opacity: 0.6; } }

  /* Macro strip */
  .macro-strip { background: var(--surface); border-bottom: 1px solid var(--border); padding: 12px 32px; }
  .macro-grid { display: flex; gap: 24px; flex-wrap: wrap; }
  .macro-item { display: flex; gap: 8px; align-items: center; position: relative; min-width: 0; }
  .macro-strip .macro-item { flex-direction: column; align-items: flex-start; gap: 4px; min-width: 0; }
  .macro-strip .ml { white-space: nowrap; }
  .regime-risk-body .macro-item { flex-direction: column; align-items: flex-start; gap: 4px; background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; min-width: 0; }
  .regime-risk-body .macro-item .ml { white-space: nowrap; font-size: 11.5px; }
  .regime-risk-body .macro-item .mv { font-size: 13px; line-height: 1.35; overflow-wrap: anywhere; word-break: break-word; max-width: 100%; }
  @media (min-width: 769px) {
    .regime-risk-body .macro-item-decoupling { grid-column: span 2; }
  }
  .ml { color: var(--muted); font-size: 12px; }
  .mv { font-weight: 600; font-size: 13px; }
  .fallback-badge { margin-left: 6px; padding: 1px 6px; border-radius: 10px; font-size: 10px; font-weight: 600; color: #d29922; border: 1px solid rgba(210, 153, 34, 0.5); background: rgba(210, 153, 34, 0.12); }
  .badge-na { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: 600; color: #8b949e; background: rgba(139, 148, 158, 0.15); border: 1px solid rgba(139, 148, 158, 0.3); }
  .badge-need-data { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: 600; color: #f85149; background: rgba(248, 81, 73, 0.15); border: 1px solid rgba(248, 81, 73, 0.4); }
  .badge-filtered { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: 600; color: #d29922; background: rgba(210, 153, 34, 0.15); border: 1px solid rgba(210, 153, 34, 0.4); }
  .badge-fallback { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: 600; color: #38bdf8; background: rgba(56, 189, 248, 0.15); border: 1px solid rgba(56, 189, 248, 0.4); }
  .badge-healthy { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: 600; color: #2ea043; background: rgba(46, 160, 67, 0.15); border: 1px solid rgba(46, 160, 67, 0.4); }
  .badge-partial { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: 600; color: #d29922; background: rgba(210, 153, 34, 0.15); border: 1px solid rgba(210, 153, 34, 0.4); }

  /* Regime Risk Card & Health Monitor Section */
  .regime-risk-card { margin: 16px 32px 20px; background: var(--surface); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; box-shadow: 0 4px 12px rgba(0,0,0,0.3); }
  .health-monitor-section { margin: 16px 32px 20px; background: var(--surface); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; box-shadow: var(--shadow-sm); }
  .health-monitor-header { display: flex; justify-content: space-between; align-items: center; padding: 14px 20px; background: linear-gradient(90deg, var(--surface) 0%, var(--surface2) 100%); cursor: pointer; border-bottom: 1px solid var(--border); }
  .health-header-left { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .health-header-icon { font-size: 18px; }
  .health-header-title { font-size: 15px; font-weight: 700; color: var(--text); }
  .health-summary-pills { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-left: 8px; }
  .health-pill { font-size: 11px; font-weight: 600; padding: 2px 10px; border-radius: 12px; border: 1px solid; }
  .pill-healthy { color: #2ea043; border-color: rgba(46, 160, 67, 0.5); background: rgba(46, 160, 67, 0.1); }
  .pill-partial { color: #d29922; border-color: rgba(210, 153, 34, 0.5); background: rgba(210, 153, 34, 0.1); }
  .pill-fallback { color: #38bdf8; border-color: rgba(56, 189, 248, 0.5); background: rgba(56, 189, 248, 0.1); }
  .pill-nodata { color: #f85149; border-color: rgba(248, 81, 73, 0.5); background: rgba(248, 81, 73, 0.1); }
  .pill-avg { color: #58a6ff; border-color: rgba(88, 166, 255, 0.5); background: rgba(88, 166, 255, 0.1); }
  .health-toggle-btn { font-size: 12px; color: var(--accent); font-weight: 600; }
  .health-monitor-body { padding: 16px 20px; background: var(--bg); }
  .health-guide-text { font-size: 12px; color: var(--muted); margin-bottom: 14px; padding: 8px 12px; background: var(--surface2); border-radius: 6px; border-left: 3px solid var(--accent); }
  .health-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 10px; }
  .health-card { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; cursor: pointer; transition: all .15s ease-in-out; }
  .health-card:hover { transform: translateY(-2px); border-color: var(--accent); box-shadow: 0 4px 10px rgba(0,0,0,0.4); }
  .health-card-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
  .health-card-title { font-size: 12px; font-weight: 600; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 120px; }
  .health-bar-track { height: 4px; background: var(--border); border-radius: 2px; overflow: hidden; margin-bottom: 6px; }
  .health-bar-fill { height: 100%; border-radius: 2px; transition: width .3s ease; }
  .health-card-meta { display: flex; justify-content: space-between; font-size: 10px; color: var(--muted); }
  .health-reason { max-width: 100px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  /* Status Banners */
  .strategy-status-banner { display: flex; gap: 12px; align-items: flex-start; padding: 12px 16px; border-radius: 8px; margin-bottom: 16px; font-size: 13px; line-height: 1.5; border: 1px solid; }
  .banner-icon { font-size: 20px; line-height: 1; flex-shrink: 0; }
  .banner-content { flex: 1; }
  .banner-title { font-weight: 700; margin-bottom: 2px; }
  .banner-desc { opacity: 0.9; font-size: 12px; }
  .banner-warning { background: rgba(210, 153, 34, 0.12); border-color: rgba(210, 153, 34, 0.4); color: #f0c674; }
  .banner-info { background: rgba(56, 189, 248, 0.12); border-color: rgba(56, 189, 248, 0.4); color: #7dd3fc; }
  .banner-success { background: rgba(46, 160, 67, 0.12); border-color: rgba(46, 160, 67, 0.4); color: #86efac; }

  /* Tooltip Component */
  .tooltip-wrapper { position: relative; cursor: pointer; outline: none; }
  .info-icon { font-size: 11px; margin-left: 2px; opacity: 0.8; }
  .tooltip-wrapper .tooltip-content {
    visibility: hidden;
    opacity: 0;
    width: min(300px, calc(100vw - 32px)) !important;
    max-width: 90vw !important;
    background-color: var(--surface2);
    color: var(--text);
    text-align: left;
    border-radius: 8px;
    padding: 12px 14px;
    position: absolute;
    z-index: 1000;
    top: 130%;
    left: 0;
    border: 1px solid var(--border);
    box-shadow: var(--shadow-lg);
    font-size: 12px;
    line-height: 1.55;
    transition: opacity 0.2s ease-in-out, visibility 0.2s ease-in-out, transform 0.2s ease-in-out;
    transform: translateY(-5px);
    pointer-events: auto;
    white-space: normal;
  }
  .tooltip-wrapper .tooltip-content::after {
    content: "";
    position: absolute;
    bottom: 100%;
    left: 24px;
    border-width: 6px;
    border-style: solid;
    border-color: transparent transparent var(--surface2) transparent;
  }
  .tooltip-wrapper:hover .tooltip-content,
  .tooltip-wrapper.active .tooltip-content,
  .tooltip-wrapper:focus .tooltip-content {
    visibility: visible;
    opacity: 1;
    transform: translateY(0);
  }

  /* Tabs */
  .tabs { 
    position: sticky; 
    top: 52px !important; 
    z-index: 100; 
    background: var(--surface); 
    backdrop-filter: blur(12px); 
    border-bottom: 1px solid var(--border); 
    padding: 0 32px; 
    display: flex; 
    gap: 0; 
    overflow-x: auto; 
    height: 48px;
    box-sizing: border-box;
    -webkit-overflow-scrolling: touch;
  }
  .tab { padding: 13px 20px; cursor: pointer; border: none; background: none; color: var(--muted); font-size: 13.5px; font-weight: 600; border-bottom: 2px solid transparent; transition: all .2s; white-space: nowrap; outline: none; }
  .tab:hover, .tab:focus-visible { color: var(--text); }
  .tab.active { color: var(--accent); border-bottom-color: var(--accent); font-weight: 700; }

  /* Content & Chart Containment */
  .content { padding: 24px 32px; max-width: 100%; box-sizing: border-box; }
  .tab-panel { display: none; min-width: 0; max-width: 100%; }
  .tab-panel.active { display: block; }
  .charts-grid > *, .chart-card { min-width: 0; max-width: 100%; box-sizing: border-box; overflow: hidden; }
  tr.mkt-page-hidden { display: none !important; }

  /* Market filter */
  .filter-bar { display: flex; gap: 8px; margin-bottom: 20px; flex-wrap: wrap; }
  .filter-btn { padding: 6px 14px; border-radius: 20px; border: 1px solid var(--border); background: var(--surface); color: var(--muted); cursor: pointer; font-size: 12px; font-weight: 500; transition: all .15s; outline: none; }
  .filter-btn:hover, .filter-btn:focus-visible { border-color: var(--accent); color: var(--accent); }
  .filter-btn.active { background: var(--accent); color: #fff; border-color: var(--accent); font-weight: 600; }

  /* Market panel */
  .market-panel { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; margin-bottom: 16px; overflow: visible; transition: all .2s; }
  .market-title { padding: 12px 16px; font-size: 14px; font-weight: 700; background: var(--surface2); border-bottom: 1px solid var(--border); }

  /* Table & Sticky Header Architecture */
  html { scroll-padding-top: 52px; }
  .table-wrap { 
    overflow-x: auto; 
    overflow-y: auto;
    max-height: 750px;
    -webkit-overflow-scrolling: touch; 
    max-width: 100%; 
    position: relative;
    background: var(--surface);
  }
  table { 
    width: 100%; 
    border-collapse: separate; 
    border-spacing: 0; 
    min-width: 550px; 
  }
  thead { 
    position: relative; 
    z-index: 10; 
  }
  thead th { 
    position: sticky; 
    top: 0; 
    background: var(--surface2); 
    z-index: 10; 
    padding: 10px 12px; 
    text-align: left; 
    font-size: 12px; 
    color: var(--muted); 
    font-weight: 600; 
    border-top: 1px solid var(--border);
    border-bottom: 1px solid var(--border); 
    white-space: nowrap; 
    cursor: pointer; 
    user-select: none; 
    transition: color .15s; 
    box-sizing: border-box;
  }
  thead th:hover { color: var(--accent); }
  tbody { position: relative; z-index: 1; }
  tbody td { padding: 9px 12px; border-bottom: 1px solid var(--border-subtle); white-space: nowrap; box-sizing: border-box; }
  tbody tr:last-child td { border-bottom: none; }
  
  /* Compact Density */
  body.table-compact thead th { padding: 6px 8px; font-size: 11px; }
  body.table-compact tbody td { padding: 5px 8px; font-size: 11.5px; }

  /* Clickable Table Rows with Affordance */
  .clickable-row { cursor: pointer; transition: background 0.15s ease; outline: none; }
  .clickable-row:hover { background: var(--surface2) !important; }
  .clickable-row:focus-visible { outline: 2px solid var(--accent); background: var(--surface2); }
  .row-chevron { display: inline-block; margin-left: 6px; color: var(--accent); font-size: 14px; font-weight: bold; opacity: 0.75; transition: transform .15s, opacity .15s; }
  .clickable-row:hover .row-chevron { transform: translateX(3px); opacity: 1; }

  .rank { color: var(--muted); font-size: 12px; }
  .symbol { font-family: var(--font-mono); font-weight: 600; color: var(--accent); }
  .name { max-width: 180px; overflow: hidden; text-overflow: ellipsis; color: var(--text); }
  .score { font-weight: 700; color: var(--blue); }
  .pos { color: var(--green); font-weight: 700; }
  .neg { color: var(--red); font-weight: 700; }
  .empty { color: var(--muted); text-align: center; padding: 24px; font-style: italic; }

  /* Rank Medals */
  .rank-badge { display: inline-flex; align-items: center; justify-content: center; width: 26px; height: 20px; border-radius: 4px; font-weight: 800; font-size: 11px; }
  .rank-1 { background: linear-gradient(135deg, #ffd700, #ffae00); color: #000; box-shadow: 0 0 6px rgba(255, 215, 0, 0.4); }
  .rank-2 { background: linear-gradient(135deg, #e0e0e0, #a0a0a0); color: #000; box-shadow: 0 0 6px rgba(192, 192, 192, 0.3); }
  .rank-3 { background: linear-gradient(135deg, #e6a15c, #b87333); color: #000; box-shadow: 0 0 6px rgba(205, 127, 50, 0.3); }

  /* Sticky Table Columns */
  .table-wrap th.sticky-col, .table-wrap td.sticky-col {
    position: sticky;
    background: var(--surface);
    z-index: 2;
    box-sizing: border-box;
  }
  .table-wrap th.sticky-col {
    position: sticky;
    top: 0;
    z-index: 15;
    background: var(--surface2);
  }
  .table-wrap td.sticky-rank { z-index: 4; }
  .table-wrap td.sticky-symbol { z-index: 3; }
  .table-wrap td.sticky-name { z-index: 2; }
  .table-wrap th.sticky-rank { z-index: 14; }
  .table-wrap th.sticky-symbol { z-index: 13; }
  .table-wrap th.sticky-name { z-index: 12; }
  .table-wrap .sticky-rank { left: 0; width: 58px; min-width: 58px; max-width: 58px; padding-left: 4px; padding-right: 4px; text-align: center; }
  .table-wrap .sticky-symbol { left: 58px; width: 92px; min-width: 92px; max-width: 92px; padding-left: 8px; padding-right: 8px; }
  .table-wrap .sticky-name { left: 150px; min-width: 130px; max-width: 170px; padding-left: 8px; padding-right: 8px; border-right: 2px solid var(--border); box-shadow: 3px 0 6px rgba(0,0,0,0.4); }
  tbody tr:hover td.sticky-col, .clickable-row:hover td.sticky-col { background: var(--surface2); }

  /* Prob bar */
  .prob-bar { display: flex; align-items: center; gap: 8px; min-width: 140px; }
  .prob-fill { height: 6px; border-radius: 3px; flex-shrink: 0; transition: width .3s; }
  .prob-label { font-weight: 600; font-size: 13px; white-space: nowrap; }

  /* VCP checks */
  .chk { display: inline-block; padding: 2px 6px; border-radius: 4px; font-size: 11px; margin: 1px; }
  .chk.ok { background: #2ea04320; color: var(--green); border: 1px solid #2ea04340; }
  .chk.no { background: #f8514920; color: var(--red); border: 1px solid #f8514940; }
  .contraction { font-size: 12px; color: var(--muted); max-width: 200px; }

  /* Weights & Sidebar with Visual Progress Bars */
  .weights-section { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; overflow: hidden; margin-bottom: 16px; }
  .weights-title { font-size: 13px; font-weight: 700; color: var(--text); padding: 12px 14px; background: var(--surface2); display: flex; justify-content: space-between; align-items: center; cursor: pointer; user-select: none; }
  .weight-item { display: flex; justify-content: space-between; align-items: center; padding: 7px 12px; border-bottom: 1px solid var(--border); font-size: 12px; }
  .weight-item:last-child { border-bottom: none; }
  .wk-wrap { display: flex; flex-direction: column; gap: 3px; flex: 1; margin-right: 12px; }
  .wk { color: var(--text); font-size: 11.5px; }
  .weight-mini-track { width: 100%; height: 3px; background: var(--surface2); border-radius: 2px; overflow: hidden; }
  .weight-mini-bar { height: 100%; background: var(--accent); border-radius: 2px; }
  .wv { font-weight: 700; color: var(--accent); font-size: 12px; font-family: var(--font-mono); }

  /* Row 1: Ensemble + Strategy split layout */
  .row1-wrapper { display: grid; grid-template-columns: 310px 1fr; gap: 20px; padding: 20px 32px; border-bottom: 1px solid var(--border); }
  @media (max-width: 1024px) { .row1-wrapper { grid-template-columns: 1fr; } }
  .strategy-sidebar { display: flex; flex-direction: column; gap: 0; }
  .ensemble-main { min-width: 0; }
  .ensemble-main-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; flex-wrap: wrap; gap: 10px; }
  .ensemble-main-title { font-size: 15px; font-weight: 700; color: var(--text); }
  .table-guide-banner { background: rgba(56, 189, 248, 0.1); border: 1px solid rgba(56, 189, 248, 0.3); border-radius: 6px; padding: 8px 12px; font-size: 12px; color: #bae6fd; margin-bottom: 12px; display: flex; align-items: center; gap: 6px; }

  /* Table Controls Bar */
  .ensemble-controls-bar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; background: var(--surface); padding: 10px 14px; border-radius: 8px; border: 1px solid var(--border); }
  .controls-left { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .density-toggle { display: inline-flex; background: var(--surface2); border: 1px solid var(--border); border-radius: 6px; padding: 2px; }
  .density-btn { background: transparent; border: none; color: var(--muted); font-size: 11px; font-weight: 600; padding: 3px 8px; border-radius: 4px; cursor: pointer; transition: all .15s; outline: none; }
  .density-btn.active { background: var(--accent); color: #fff; }
  .btn-export-csv { background: var(--surface2); border: 1px solid var(--border); color: var(--accent); font-size: 11.5px; font-weight: 700; padding: 5px 12px; border-radius: 6px; cursor: pointer; transition: all .15s; display: inline-flex; align-items: center; gap: 4px; }
  .btn-export-csv:hover { border-color: var(--accent); background: var(--surface3); }

  /* Search & Quick Filter UI */
  .search-bar-wrap { padding: 16px 32px 10px; display: flex; flex-direction: column; gap: 10px; position: relative; }
  .search-top-row { display: flex; gap: 16px; align-items: center; justify-content: space-between; flex-wrap: wrap; }
  .search-input-container { position: relative; flex: 1; max-width: 520px; }
  .search-input-container input { width: 100%; padding: 10px 68px 10px 38px; border-radius: 20px; border: 1px solid var(--border); background: var(--surface2); color: var(--text); font-size: 13px; outline: none; transition: border-color .2s, box-shadow .2s; }
  .search-input-container input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-glow); }
  .search-icon { position: absolute; left: 14px; top: 50%; transform: translateY(-50%); color: var(--muted); font-size: 13px; pointer-events: none; }
  .search-clear-btn { position: absolute; right: 48px; top: 50%; transform: translateY(-50%); background: none; border: none; color: var(--muted); font-size: 18px; cursor: pointer; padding: 2px 6px; display: none; line-height: 1; }
  .search-clear-btn:hover { color: var(--text); }
  .search-shortcut-badge { position: absolute; right: 12px; top: 50%; transform: translateY(-50%); background: var(--surface); border: 1px solid var(--border); color: var(--muted); font-size: 10px; font-weight: 600; padding: 2px 6px; border-radius: 4px; pointer-events: none; font-family: var(--font-mono); }
  
  .quick-filter-chips { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .quick-filter-label { font-size: 11.5px; color: var(--muted); font-weight: 600; }
  .chip-btn { padding: 4px 10px; border-radius: 14px; border: 1px solid var(--border); background: var(--surface); color: var(--muted); font-size: 11px; font-weight: 600; cursor: pointer; transition: all .15s; outline: none; }
  .chip-btn:hover { border-color: var(--accent); color: var(--accent); }
  .chip-btn.active { background: var(--accent); color: #fff; border-color: var(--accent); }
  [data-theme="light"] .table-guide-banner { color: #0369a1; background: rgba(2, 132, 199, 0.08); border-color: rgba(2, 132, 199, 0.25); }
  [data-theme="light"] .chip-btn, [data-theme="light"] .filter-btn { background: #ffffff; border-color: #cbd5e1; color: #334155; }
  [data-theme="light"] .chip-btn.active, [data-theme="light"] .filter-btn.active { background: var(--accent); color: #ffffff; border-color: var(--accent); }
  [data-theme="light"] .search-input-container input, [data-theme="light"] .market-search-input { background: #ffffff; color: #0f172a; border-color: #cbd5e1; }
  [data-theme="light"] .search-input-container input::placeholder, [data-theme="light"] .market-search-input::placeholder { color: #64748b; }
  .search-status-counter { font-size: 12.5px; color: var(--accent); font-weight: 700; }

  /* Row 2: Individual strategy tabs */
  .row2-wrapper { padding: 0; }
  .strategy-tabs-label { padding: 12px 32px 0; font-size: 12px; font-weight: 600; color: var(--muted); letter-spacing: 0.05em; text-transform: uppercase; border-top: 1px solid var(--border); }

  /* Horizon tabs */
  .hz-tabs { display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap; }
  .hz-tab { padding: 6px 14px; border-radius: 20px; border: 1px solid var(--border); background: var(--surface); color: var(--muted); cursor: pointer; font-size: 12px; font-weight: 500; outline: none; }
  .hz-tab:hover, .hz-tab:focus-visible { border-color: var(--accent); color: var(--accent); }
  .hz-tab.active { background: var(--accent); color: #fff; border-color: var(--accent); }

  /* Leader section */
  .section-title { font-size: 14px; font-weight: 600; color: var(--muted); margin: 24px 0 12px; padding-bottom: 8px; border-bottom: 1px solid var(--border); }

  /* Autocomplete search dropdown */
  #search-autocomplete-dropdown {
    display: none;
    position: absolute;
    left: 0;
    right: 0;
    top: calc(100% + 6px);
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    max-height: 380px;
    overflow-y: auto;
    z-index: 999;
    box-shadow: var(--shadow-lg);
  }
  .search-result-item {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 10px 14px;
    border-bottom: 1px solid var(--border);
    cursor: pointer;
    transition: background 0.15s;
  }
  .search-result-item:last-child {
    border-bottom: none;
  }
  .search-result-item:hover, .search-result-item.selected {
    background: var(--surface2);
  }
  .search-res-sym {
    font-weight: 700;
    color: var(--accent);
    font-family: var(--font-mono);
    font-size: 13px;
  }
  .search-res-name {
    color: var(--text);
    font-size: 13px;
    font-weight: 600;
    margin-left: 8px;
  }
  .search-res-badge {
    font-size: 11px;
    padding: 2px 6px;
    border-radius: 4px;
    background: var(--surface2);
    border: 1px solid var(--border);
    color: var(--muted);
  }

  /* View Mode Switcher (Table vs Card) */
  .view-mode-toggle {
    display: inline-flex;
    background: var(--surface2);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 2px;
  }
  .view-mode-btn {
    background: transparent;
    border: none;
    color: var(--muted);
    font-size: 11.5px;
    font-weight: 600;
    padding: 4px 10px;
    border-radius: 4px;
    cursor: pointer;
    transition: all 0.2s;
    outline: none;
  }
  .view-mode-btn.active {
    background: var(--accent);
    color: #fff;
  }

  /* Card View Layout */
  .stock-cards-wrap {
    display: none;
    grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
    gap: 14px;
    margin-top: 12px;
  }
  body.view-card-active .stock-cards-wrap {
    display: grid !important;
  }
  body.view-card-active #panel-ensemble .market-panel .table-wrap {
    display: none !important;
  }
  .stock-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 14px 16px;
    cursor: pointer;
    position: relative;
    box-shadow: 0 2px 8px rgba(0,0,0,0.25);
    transition: transform 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease;
    user-select: none;
    -webkit-tap-highlight-color: transparent;
  }
  .stock-card:hover {
    transform: translateY(-2px);
    border-color: var(--accent);
    box-shadow: 0 6px 18px rgba(0,0,0,0.35);
  }
  .stock-card:active {
    transform: scale(0.985);
  }
  .stock-card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 8px;
    gap: 8px;
  }
  .card-header-left {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .card-header-right {
    display: flex;
    align-items: center;
    flex-shrink: 0;
  }
  .card-market-badge {
    font-size: 10.5px;
    font-weight: 600;
    padding: 2px 6px;
    border-radius: 4px;
    background: var(--surface2);
    color: var(--muted);
    border: 1px solid var(--border);
  }
  .card-ret-pill {
    font-size: 11.5px;
    font-weight: 700;
    padding: 3px 8px;
    border-radius: 12px;
    font-family: var(--font-mono);
  }
  .pill-pos {
    background: rgba(16, 185, 129, 0.15);
    color: #10b981;
    border: 1px solid rgba(16, 185, 129, 0.35);
  }
  .pill-neg {
    background: rgba(239, 68, 68, 0.15);
    color: #ef4444;
    border: 1px solid rgba(239, 68, 68, 0.35);
  }
  .pill-neutral {
    background: var(--surface2);
    color: var(--muted);
    border: 1px solid var(--border);
  }
  .rank-badge.rank-other {
    background: var(--surface2);
    color: var(--muted);
    border: 1px solid var(--border);
    padding: 1px 5px;
    border-radius: 4px;
    font-size: 11px;
    font-weight: 700;
  }
  .stock-card-body {
    margin-bottom: 8px;
  }
  .stock-card-title {
    font-size: 15.5px;
    font-weight: 700;
    color: var(--text);
    margin-bottom: 2px;
    line-height: 1.35;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .stock-card-code {
    font-size: 12px;
    color: var(--accent);
    font-family: var(--font-mono);
  }
  .stock-card-score-box {
    background: var(--surface2);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 10px;
    margin-bottom: 10px;
  }
  .score-box-labels {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 11px;
    margin-bottom: 6px;
  }
  .score-title {
    color: var(--muted);
    font-weight: 600;
  }
  .score-num {
    font-weight: 800;
    font-size: 13px;
    font-family: var(--font-mono);
  }
  .score-bar-track {
    height: 6px;
    background: rgba(255, 255, 255, 0.08);
    border-radius: 3px;
    overflow: hidden;
  }
  .score-bar-fill {
    height: 100%;
    border-radius: 3px;
    transition: width 0.3s ease;
  }
  .stock-card-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
    margin-bottom: 10px;
  }
  .stock-card-chip {
    font-size: 10.5px;
    font-weight: 600;
    padding: 2px 7px;
    border-radius: 6px;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    letter-spacing: -0.2px;
  }
  .chip-surge {
    background: rgba(245, 158, 11, 0.15);
    color: #f59e0b;
    border: 1px solid rgba(245, 158, 11, 0.35);
  }
  .chip-vcp {
    background: rgba(56, 189, 248, 0.15);
    color: #38bdf8;
    border: 1px solid rgba(56, 189, 248, 0.35);
  }
  .chip-flow {
    background: rgba(168, 85, 247, 0.15);
    color: #c084fc;
    border: 1px solid rgba(168, 85, 247, 0.35);
  }
  .chip-val {
    background: rgba(16, 185, 129, 0.15);
    color: #34d399;
    border: 1px solid rgba(16, 185, 129, 0.35);
  }
  .chip-trend {
    background: rgba(59, 130, 246, 0.15);
    color: #60a5fa;
    border: 1px solid rgba(59, 130, 246, 0.35);
  }
  .chip-rev {
    background: rgba(20, 184, 166, 0.15);
    color: #2dd4bf;
    border: 1px solid rgba(20, 184, 166, 0.35);
  }
  .chip-neutral {
    background: var(--surface2);
    color: var(--muted);
    border: 1px solid var(--border);
  }
  .stock-card-footer {
    display: flex;
    justify-content: space-between;
    align-items: center;
    border-top: 1px solid var(--border);
    padding-top: 8px;
    font-size: 11px;
  }
  .footer-stats {
    color: var(--muted);
    font-size: 10.5px;
    font-family: var(--font-mono);
  }
  .footer-action {
    color: var(--accent);
    font-weight: 600;
    font-size: 11px;
    display: inline-flex;
    align-items: center;
    gap: 2px;
  }

  /* Mobile Ergonomic Bottom Navigation Bar */
  .mobile-bottom-nav {
    display: none;
    position: fixed;
    bottom: 0;
    left: 0;
    right: 0;
    height: calc(56px + env(safe-area-inset-bottom, 0px));
    padding-bottom: max(4px, env(safe-area-inset-bottom, 0px));
    box-sizing: border-box;
    background: var(--surface);
    border-top: 1px solid var(--border);
    z-index: 999;
    box-shadow: 0 -3px 12px rgba(0, 0, 0, 0.4);
    justify-content: space-around;
    align-items: center;
  }
  .mobile-nav-item {
    flex: 1;
    height: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 3px;
    background: none;
    border: none;
    color: var(--muted);
    cursor: pointer;
    transition: color 0.15s ease, transform 0.12s ease;
    padding: 4px 0;
    outline: none;
    -webkit-tap-highlight-color: transparent;
  }
  .mobile-nav-item:active {
    transform: scale(0.92);
  }
  .mobile-nav-item.active {
    color: var(--accent);
    font-weight: 700;
  }
  .mob-nav-icon {
    font-size: 19px;
    line-height: 1;
  }
  .mob-nav-label {
    font-size: 10px;
    line-height: 1;
    letter-spacing: -0.2px;
  }

  /* Mobile Strategy Hub Bottom Sheet Modal */
  #strategy-hub-overlay {
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.7);
    backdrop-filter: blur(5px);
    z-index: 1002;
    opacity: 0;
    transition: opacity 0.25s ease;
  }
  #strategy-hub-sheet {
    position: fixed;
    left: 0;
    right: 0;
    bottom: -100%;
    max-height: 84vh;
    background: var(--surface);
    border-top: 1px solid var(--border);
    border-radius: 20px 20px 0 0;
    z-index: 1003;
    box-shadow: 0 -8px 28px rgba(0, 0, 0, 0.6);
    display: flex;
    flex-direction: column;
    transition: bottom 0.32s cubic-bezier(0.16, 1, 0.3, 1);
    padding-bottom: env(safe-area-inset-bottom, 14px);
  }
  .hub-drag-handle {
    width: 44px;
    height: 5px;
    background: var(--muted);
    border-radius: 3px;
    margin: 10px auto 4px auto;
    opacity: 0.6;
    cursor: pointer;
  }
  .hub-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 10px 18px 12px 18px;
    border-bottom: 1px solid var(--border);
  }
  .hub-title {
    font-size: 15px;
    font-weight: 700;
    color: var(--text);
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .hub-close-btn {
    background: none;
    border: none;
    color: var(--muted);
    font-size: 24px;
    cursor: pointer;
    padding: 2px 8px;
    line-height: 1;
    min-width: 44px;
    min-height: 44px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
  }
  .hub-body {
    padding: 14px 16px;
    overflow-y: auto;
    -webkit-overflow-scrolling: touch;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .hub-category-block {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .hub-category-title {
    font-size: 11.5px;
    font-weight: 700;
    color: var(--accent);
    text-transform: uppercase;
    letter-spacing: 0.4px;
  }
  .hub-grid {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 7px;
  }
  .hub-item-btn {
    display: flex;
    align-items: center;
    gap: 6px;
    background: var(--surface2);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 10px;
    color: var(--text);
    font-size: 11.5px;
    font-weight: 600;
    text-align: left;
    cursor: pointer;
    transition: all 0.15s ease;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-height: 44px !important;
  }
  .hub-item-btn:active {
    background: var(--surface3);
    border-color: var(--accent);
    transform: scale(0.97);
  }
  .hub-item-dot {
    font-size: 7px;
    color: var(--accent);
  }
  .hub-item-name {
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .drawer-drag-handle {
    display: none;
  }

  /* Responsive & Mobile Enhancements */
  @media (max-width: 768px) {
    body {
      padding-bottom: calc(64px + env(safe-area-inset-bottom, 0px)) !important;
    }
    .mobile-bottom-nav {
      display: flex !important;
    }
    #btn-back-to-top {
      width: 44px !important;
      height: 44px !important;
      min-width: 44px !important;
      min-height: 44px !important;
      bottom: calc(68px + env(safe-area-inset-bottom, 0px)) !important;
      left: auto !important;
      right: max(16px, env(safe-area-inset-right, 0px)) !important;
    }
    .filter-btn, .chip-btn, .theme-btn, .drawer-nav-btn, .drawer-copy-btn, .drawer-close-btn {
      min-height: 44px !important;
      min-width: 44px !important;
    }
    .btn-watchlist {
      min-width: 40px !important;
      min-height: 44px !important;
      display: inline-flex !important;
      align-items: center !important;
      justify-content: center !important;
      box-sizing: border-box !important;
    }

    .header, .macro-strip, .tabs, .content, .row1-wrapper, .search-bar-wrap { padding-left: 14px !important; padding-right: 14px !important; }
    .regime-risk-card, .health-monitor-section { margin-left: 14px !important; margin-right: 14px !important; }
    .header h1 { font-size: 18px; }
    .header-top-row { flex-direction: column !important; align-items: flex-start !important; gap: 8px !important; }
    .header-subtitle { display: none !important; }
    .header-actions { width: 100% !important; justify-content: space-between !important; }
    .header-meta { gap: 6px !important; margin-top: 8px !important; }
    .header-meta .badge { font-size: 10px !important; padding: 2px 6px !important; }

    .row1-wrapper { grid-template-columns: 1fr; gap: 12px; padding: 12px; }


    .tabs { padding: 0 8px; height: 44px; top: 52px !important; }
    .tab { padding: 0 12px; font-size: 13px; min-height: 44px !important; display: inline-flex; align-items: center; box-sizing: border-box; }
    thead th { top: 0; padding: 8px 6px; font-size: 12px; }
    .table-wrap th.sticky-col { top: 0; }
    tbody td { padding: 8px 6px; font-size: 12px; }
    .table-wrap { -webkit-overflow-scrolling: touch; }
    .filter-bar { overflow-x: auto; flex-wrap: nowrap; padding-bottom: 4px; }
    .filter-btn { flex-shrink: 0; font-size: 11px; padding: 6px 12px; min-height: 44px !important; min-width: 44px !important; }

    /* Quick Filter Chips Mobile Scroll */
    .quick-filter-chips {
      display: flex !important;
      overflow-x: auto !important;
      scroll-snap-type: x proximity !important;
      white-space: nowrap !important;
      gap: 6px !important;
      padding-bottom: 6px !important;
      -webkit-overflow-scrolling: touch !important;
    }
    .quick-filter-label { display: none !important; }
    .chip-btn {
      flex-shrink: 0 !important;
      scroll-snap-align: start !important;
      padding: 6px 12px !important;
      font-size: 12px !important;
      min-height: 44px !important;
      min-width: 44px !important;
    }

    /* Card View Grid on Mobile */
    .stock-cards-wrap {
      grid-template-columns: 1fr !important;
      gap: 12px !important;
      padding: 6px 0 !important;
    }

    /* Stock Detail Drawer: Native Bottom Sheet on Mobile (R5) */
    #stock-drawer {
      top: auto !important;
      bottom: -100% !important;
      left: 0 !important;
      right: 0 !important;
      width: 100% !important;
      max-width: 100vw !important;
      height: 90vh !important;
      max-height: 90vh !important;
      border-radius: 16px 16px 0 0 !important;
      border-left: none !important;
      border-top: 1px solid var(--border) !important;
      box-shadow: 0 -10px 32px rgba(0,0,0,0.6) !important;
      transition: bottom 0.35s cubic-bezier(0.16, 1, 0.3, 1) !important;
      padding: 0 16px 24px 16px !important;
    }
    #stock-drawer.drawer-open-mobile {
      bottom: 0 !important;
    }
    .drawer-drag-handle {
      display: block !important;
      width: 44px;
      height: 5px;
      background: var(--muted);
      border-radius: 3px;
      margin: 10px auto 4px auto;
      opacity: 0.7;
      cursor: pointer;
    }
    .drawer-external-links {
      position: static !important;
      background: var(--surface) !important;
      padding: 12px 0 calc(20px + env(safe-area-inset-bottom, 0px)) 0 !important;
      border-top: 1px solid var(--border) !important;
      margin-top: 16px !important;
    }
    #drawer-factors-grid {
      padding-bottom: 20px;
    }
    .drawer-factor-tab {
      min-height: 44px !important;
      padding: 0 14px !important;
      display: inline-flex !important;
      align-items: center !important;
      box-sizing: border-box !important;
    }
    .ext-portal-btn {
      flex: 1 !important;
      text-align: center !important;
      padding: 10px 8px !important;
      font-size: 12px !important;
      min-height: 44px !important;
      display: inline-flex !important;
      align-items: center !important;
      justify-content: center !important;
      box-sizing: border-box !important;
    }

    /* Mobile Table Optimization: Override .col-strat suppression for market tables (R4) */
    .col-strat { display: none; }
    .market-content #market-full-table th.col-strat,
    .market-content #market-full-table td.col-strat,
    .market-content #market-full-table .col-strat,
    #market-full-table .col-strat {
      display: table-cell;
    }
    body.preset-ai .col-strat.col-cat-ai,
    body.preset-mom .col-strat.col-cat-mom,
    body.preset-val .col-strat.col-cat-val,
    body.preset-flow .col-strat.col-cat-flow,
    body.preset-micro .col-strat.col-cat-micro,
    body.preset-macro .col-strat.col-cat-macro {
      display: table-cell !important;
    }
    .table-wrap table { min-width: 100% !important; }
    .table-wrap .sticky-rank {
      left: 0 !important;
      width: 36px !important;
      min-width: 36px !important;
      max-width: 36px !important;
      padding-left: 2px !important;
      padding-right: 2px !important;
      text-align: center !important;
      display: flex !important;
      flex-direction: column !important;
      align-items: center !important;
      justify-content: center !important;
      gap: 2px !important;
    }
    .sticky-rank {
      left: 0 !important;
      width: 34px !important;
      min-width: 34px !important;
      max-width: 34px !important;
      position: sticky !important;
      z-index: 2 !important;
      background: var(--surface) !important;
      padding-left: 2px !important;
      padding-right: 2px !important;
      text-align: center !important;
      display: flex !important;
      flex-direction: column !important;
      align-items: center !important;
      justify-content: center !important;
      gap: 2px !important;
    }
    .table-wrap .sticky-symbol {
      left: 36px !important;
      width: 68px !important;
      min-width: 68px !important;
      max-width: 68px !important;
      padding-left: 4px !important;
      padding-right: 4px !important;
      font-size: 11px !important;
    }
    .sticky-symbol {
      left: 34px !important;
      width: 66px !important;
      min-width: 66px !important;
      max-width: 66px !important;
      position: sticky !important;
      z-index: 2 !important;
      background: var(--surface) !important;
      padding-left: 4px !important;
      padding-right: 4px !important;
      font-size: 11px !important;
    }
    .table-wrap .sticky-name {
      left: 104px !important;
      width: 86px !important;
      min-width: 86px !important;
      max-width: 96px !important;
      padding-left: 6px !important;
      padding-right: 6px !important;
      font-size: 11px !important;
      white-space: nowrap !important;
      overflow: hidden !important;
      text-overflow: ellipsis !important;
      border-right: 2px solid var(--border-color, rgba(255,255,255,0.1)) !important;
      box-shadow: 2px 0 4px rgba(0,0,0,0.15) !important;
    }
    .sticky-name {
      left: 100px !important;
      width: 88px !important;
      min-width: 88px !important;
      max-width: 88px !important;
      position: sticky !important;
      z-index: 2 !important;
      background: var(--surface) !important;
      padding-left: 6px !important;
      padding-right: 6px !important;
      font-size: 11px !important;
      white-space: nowrap !important;
      overflow: hidden !important;
      text-overflow: ellipsis !important;
      border-right: 2px solid var(--border-color, rgba(255,255,255,0.1)) !important;
      box-shadow: 2px 0 4px rgba(0,0,0,0.15) !important;
    }
    #market-full-table th.sticky-col,
    .table-wrap th.sticky-col {
      top: 0 !important;
      position: sticky !important;
      z-index: 12 !important;
      background: var(--surface2) !important;
    }
    #market-full-table th.sticky-rank,
    .table-wrap th.sticky-rank {
      left: 0 !important;
      width: 34px !important;
      min-width: 34px !important;
      max-width: 34px !important;
      top: 0 !important;
      z-index: 15 !important;
    }
    #market-full-table th.sticky-symbol,
    .table-wrap th.sticky-symbol {
      left: 34px !important;
      width: 66px !important;
      min-width: 66px !important;
      max-width: 66px !important;
      top: 0 !important;
      z-index: 14 !important;
    }
    #market-full-table th.sticky-name,
    .table-wrap th.sticky-name {
      left: 100px !important;
      width: 88px !important;
      min-width: 88px !important;
      max-width: 88px !important;
      top: 0 !important;
      z-index: 13 !important;
      border-right: 2px solid var(--border-color, rgba(255,255,255,0.1)) !important;
      box-shadow: 2px 0 4px rgba(0,0,0,0.15) !important;
    }
    #market-full-table td.sticky-rank,
    .table-wrap td.sticky-rank,
    td.sticky-rank {
      left: 0 !important;
      width: 34px !important;
      min-width: 34px !important;
      max-width: 34px !important;
      z-index: 2 !important;
      text-align: center !important;
      padding-left: 2px !important;
      padding-right: 2px !important;
      display: flex !important;
      flex-direction: column !important;
      align-items: center !important;
      justify-content: center !important;
      gap: 2px !important;
    }
    #market-full-table td.sticky-symbol {
      left: 34px !important;
      width: 66px !important;
      min-width: 66px !important;
      max-width: 66px !important;
      z-index: 2 !important;
      padding-left: 4px !important;
      padding-right: 4px !important;
      font-size: 11px !important;
    }
    #market-full-table td.sticky-name {
      left: 100px !important;
      width: 88px !important;
      min-width: 88px !important;
      max-width: 88px !important;
      z-index: 2 !important;
      padding-left: 6px !important;
      padding-right: 6px !important;
      font-size: 11px !important;
      white-space: nowrap !important;
      overflow: hidden !important;
      text-overflow: ellipsis !important;
      border-right: 2px solid var(--border-color, rgba(255,255,255,0.1)) !important;
      box-shadow: 2px 0 4px rgba(0,0,0,0.15) !important;
    }
    .preset-buttons {
      display: flex !important;
      overflow-x: auto !important;
      white-space: nowrap !important;
      -webkit-overflow-scrolling: touch !important;
      scrollbar-width: none !important;
      -ms-overflow-style: none !important;
      gap: 6px !important;
      padding-bottom: 4px !important;
      width: 100% !important;
    }
    .preset-buttons::-webkit-scrollbar {
      display: none !important;
    }
    .market-search-input {
      min-height: 44px !important;
      font-size: 16px !important;
      border-radius: 8px !important;
      box-sizing: border-box !important;
      width: 100% !important;
      min-width: 0 !important;
      padding: 10px 14px !important;
    }
    .btn-csv-export {
      min-height: 44px !important;
      display: inline-flex !important;
      align-items: center !important;
      justify-content: center !important;
      font-size: 13px !important;
      width: 100% !important;
      box-sizing: border-box !important;
    }
    .mobile-collapsed-body { display: none; }

    /* R3: Strategy Encyclopedia strategies.html Mobile Grid */
    .encyclopedia-intro {
      padding: 12px 14px 0 14px !important;
    }
    .encyclopedia-grid {
      grid-template-columns: repeat(auto-fill, minmax(100%, 1fr)) !important;
      gap: 14px !important;
      padding: 14px 14px !important;
    }
    .strat-encyclopedia-card {
      min-width: 0 !important;
      max-width: 100% !important;
      box-sizing: border-box !important;
      padding: 16px 14px !important;
    }
    .formula-box {
      max-width: 100% !important;
      overflow-x: auto !important;
      -webkit-overflow-scrolling: touch !important;
      box-sizing: border-box !important;
      padding: 10px 12px !important;
    }
    .formula-box mjx-container {
      max-width: 100% !important;
      overflow-x: auto !important;
      overflow-y: hidden !important;
      display: block !important;
      text-align: left !important;
    }
    .strat-regime-mini-table {
      display: block !important;
      overflow-x: auto !important;
      -webkit-overflow-scrolling: touch !important;
      max-width: 100% !important;
      width: 100% !important;
    }
    .strat-card-footer .btn {
      min-height: 44px !important;
      display: flex !important;
      align-items: center !important;
      justify-content: center !important;
      width: 100% !important;
      box-sizing: border-box !important;
      font-size: 0.85rem !important;
    }
  }

  @media (max-width: 480px) {
    .tabs {
      top: 50px !important;
    }
    .encyclopedia-intro {
      padding: 10px 10px 0 10px !important;
    }
    .encyclopedia-grid {
      grid-template-columns: 1fr !important;
      gap: 12px !important;
      padding: 10px 8px !important;
    }
    .strat-encyclopedia-card {
      padding: 12px 10px !important;
    }
    .market-toolbar {
      margin: 8px 8px !important;
      padding: 8px 8px !important;
      gap: 8px !important;
    }
    .market-content #market-full-table th.col-strat,
    .market-content #market-full-table td.col-strat,
    .market-content #market-full-table .col-strat,
    #market-full-table .col-strat {
      display: table-cell;
    }
    .sticky-rank {
      left: 0 !important;
      width: 34px !important;
      min-width: 34px !important;
      max-width: 34px !important;
    }
    .sticky-symbol {
      left: 34px !important;
      width: 66px !important;
      min-width: 66px !important;
      max-width: 66px !important;
    }
    .sticky-name {
      left: 100px !important;
      width: 88px !important;
      min-width: 88px !important;
      max-width: 88px !important;
    }
  }

  /* Strategy Info Guide Modal & Accordion */
  .strat-guide-card {
    background: var(--surface2);
    border: 1px solid var(--border);
    border-radius: 8px;
    margin-bottom: 16px;
    padding: 14px 18px;
  }
  .strat-guide-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    cursor: pointer;
    user-select: none;
  }
  .strat-guide-title {
    font-weight: 700;
    font-size: 1.05em;
    color: var(--accent);
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .strat-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
    gap: 12px;
    margin-top: 14px;
  }
  .strat-card-item {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 10px 14px;
  }
  .strat-card-name {
    font-weight: 700;
    color: #38bdf8;
    font-size: 0.95em;
    margin-bottom: 4px;
  }
  .strat-card-desc {
    font-size: 0.85em;
    color: var(--muted);
    line-height: 1.4;
  }

  /* Tactile Touch / Press Micro-Interactions & Fast Click */
  button, .btn, .tab, .filter-btn, .quick-filter-chip, .theme-btn, .mobile-nav-item,
  .btn-watchlist, .btn-back-to-top, .clickable-row, .drawer-close-btn, .drawer-nav-btn,
  .drawer-copy-btn, .drawer-factor-tab, .ext-portal-btn {
    touch-action: manipulation;
    -webkit-tap-highlight-color: transparent;
  }
  .mobile-nav-item:active,
  .filter-btn:active,
  .quick-filter-chip:active,
  .theme-btn:active,
  .btn-watchlist:active,
  .btn-back-to-top:active,
  .drawer-close-btn:active,
  .drawer-nav-btn:active,
  .drawer-copy-btn:active,
  .drawer-factor-tab:active,
  .ext-portal-btn:active,
  .tab:active {
    transform: scale(0.96) !important;
    opacity: 0.88;
    transition: transform 0.08s ease, opacity 0.08s ease;
  }
  tr.clickable-row {
    cursor: pointer;
    transition: background-color 0.12s ease;
  }
  tr.clickable-row:active {
    background-color: var(--surface3, rgba(255, 255, 255, 0.08)) !important;
  }

  /* Watchlist Star Pop Animation */
  @keyframes starPop {
    0% { transform: scale(1); }
    50% { transform: scale(1.4); }
    100% { transform: scale(1); }
  }
  .btn-watchlist.star-pop {
    animation: starPop 0.32s cubic-bezier(0.175, 0.885, 0.32, 1.275);
  }

  /* Theme Smooth Transition */
  body, .card, .table-wrap, table, tr, th, td, .header, .sticky-nav, .filter-btn, .mobile-bottom-nav {
    transition: background-color 0.2s ease, border-color 0.2s ease, color 0.2s ease;
  }

  /* Toast Notifications */
  #toast-container { position: fixed; bottom: 24px; right: 24px; z-index: 9999; display: flex; flex-direction: column; gap: 8px; pointer-events: none; }
  @media (max-width: 768px) {
    #toast-container {
      bottom: calc(72px + env(safe-area-inset-bottom, 0px)) !important;
      left: 50% !important;
      right: auto !important;
      transform: translateX(-50%) !important;
      width: calc(100% - 32px);
      max-width: 380px;
    }
  }
  .toast { padding: 10px 16px; border-radius: 8px; background: var(--surface2); border: 1px solid var(--border); color: var(--text); font-size: 12.5px; font-weight: 600; box-shadow: var(--shadow-md); display: flex; align-items: center; gap: 8px; transform: translateY(20px); opacity: 0; transition: transform .25s cubic-bezier(0.16, 1, 0.3, 1), opacity .25s ease; pointer-events: auto; }
  .toast.show { transform: translateY(0); opacity: 1; }

  /* Back to Top FAB */
  #btn-back-to-top { position: fixed; bottom: 24px; left: 24px; width: 40px; height: 40px; border-radius: 50%; background: var(--surface2); border: 1px solid var(--border); color: var(--accent); font-size: 18px; font-weight: 700; cursor: pointer; z-index: 999; display: none; align-items: center; justify-content: center; box-shadow: var(--shadow-md); transition: transform .2s, background .2s; outline: none; }
  #btn-back-to-top:hover { transform: translateY(-3px); background: var(--accent); color: #fff; }

  /* Drawer UI & Spider Radar Chart */
  .drawer-kpi-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 16px; }
  .drawer-kpi-card { background: var(--surface2); padding: 10px 12px; border-radius: 8px; border: 1px solid var(--border); text-align: center; }
  .kpi-lbl { font-size: 10.5px; color: var(--muted); font-weight: 500; }
  .kpi-val { font-size: 18px; font-weight: 700; margin-top: 2px; }
  .radar-chart-wrap { position: relative; height: 230px; margin: 12px 0; background: var(--surface2); border-radius: 8px; padding: 8px; border: 1px solid var(--border); }
  .drawer-nav-group { display: flex; gap: 4px; }
  .drawer-nav-btn { background: var(--surface2); border: 1px solid var(--border); color: var(--text); border-radius: 4px; padding: 4px 8px; cursor: pointer; font-size: 12px; font-weight: 700; transition: all .15s; outline: none; }
  .drawer-nav-btn:hover { border-color: var(--accent); color: var(--accent); }
  .drawer-copy-btn { background: var(--surface2); border: 1px solid var(--border); color: var(--muted); border-radius: 12px; padding: 2px 8px; font-size: 11px; cursor: pointer; transition: all .15s; margin-left: 8px; outline: none; }
  .drawer-copy-btn:hover { color: var(--accent); border-color: var(--accent); }
  .drawer-external-links { display: flex; gap: 8px; margin-top: 18px; flex-wrap: wrap; }
  .ext-portal-btn { flex: 1; min-width: 100px; text-align: center; text-decoration: none; padding: 10px; font-size: 12px; font-weight: 600; border-radius: 6px; border: 1px solid var(--border); background: var(--surface2); color: var(--text); transition: all .15s; }
  .ext-portal-btn:hover { border-color: var(--accent); color: var(--accent); transform: translateY(-1px); }

  /* Watchlist Button */
  .btn-watchlist { background: none; border: none; cursor: pointer; font-size: 13px; opacity: 0.35; transition: opacity .15s, transform .15s; padding: 0 4px 0 0; line-height: 1; vertical-align: middle; outline: none; }
  .btn-watchlist:hover { opacity: 0.85; transform: scale(1.2); }
  .btn-watchlist.active { opacity: 1; filter: drop-shadow(0 0 5px rgba(245, 158, 11, 0.85)); transform: scale(1.1); }

  /* Column Presets Filter Toolbar */
  .column-presets-group { display: inline-flex; background: var(--surface2); border: 1px solid var(--border); border-radius: 6px; padding: 2px; gap: 2px; align-items: center; }
  .col-preset-label { font-size: 11px; color: var(--muted); font-weight: 600; padding: 0 4px; }
  .col-preset-btn { background: transparent; border: none; color: var(--muted); font-size: 11px; font-weight: 600; padding: 3px 8px; border-radius: 4px; cursor: pointer; transition: all .15s; outline: none; }
  .col-preset-btn:hover { color: var(--text); }
  .col-preset-btn.active { background: var(--accent); color: #fff; box-shadow: 0 0 6px var(--accent-glow); }

  /* Dynamic Column Filter Rules */
  body.preset-ai .col-strat:not(.col-cat-ai),
  body.preset-mom .col-strat:not(.col-cat-mom),
  body.preset-val .col-strat:not(.col-cat-val),
  body.preset-flow .col-strat:not(.col-cat-flow),
  body.preset-macro .col-strat:not(.col-cat-macro) {
    display: none !important;
  }
  body.preset-ai .col-strat.col-cat-ai,
  body.preset-mom .col-strat.col-cat-mom,
  body.preset-val .col-strat.col-cat-val,
  body.preset-flow .col-strat.col-cat-flow,
  body.preset-micro .col-strat.col-cat-micro,
  body.preset-macro .col-strat.col-cat-macro {
    display: table-cell !important;
  }

  /* Font Scaling Controls */
  .font-scale-group { display: inline-flex; background: var(--surface); border: 1px solid var(--border); border-radius: 20px; padding: 2px; }
  .font-scale-btn { background: transparent; border: none; color: var(--muted); font-size: 11px; font-weight: 700; padding: 3px 8px; border-radius: 16px; cursor: pointer; transition: all .15s; outline: none; }
  .font-scale-btn.active { background: var(--surface3); color: var(--accent); }
  html.font-scale-small body { font-size: 12px; }
  html.font-scale-large body { font-size: 15px; }

  /* Table Sort Reset & Highlight */
  .btn-reset-sort { background: var(--surface2); border: 1px solid var(--border); color: var(--muted); font-size: 11px; font-weight: 600; padding: 4px 10px; border-radius: 6px; cursor: pointer; transition: all .15s; outline: none; }
  .btn-reset-sort:hover { color: var(--text); border-color: var(--accent); }
  thead th.sorted-active { background: var(--surface3) !important; color: var(--accent) !important; box-shadow: inset 0 -2px 0 var(--accent); }

  /* Drawer Factor Category Tabs */
  .drawer-factor-tabs { display: flex; gap: 4px; overflow-x: auto; padding-bottom: 6px; margin-bottom: 10px; }
  .drawer-factor-tab { background: var(--surface2); border: 1px solid var(--border); color: var(--muted); font-size: 11px; font-weight: 600; padding: 3px 8px; border-radius: 12px; cursor: pointer; transition: all .15s; white-space: nowrap; outline: none; }
  .drawer-factor-tab:hover { color: var(--text); }
  .drawer-factor-tab.active { background: var(--accent); color: #fff; border-color: var(--accent); }

  /* Autocomplete Keyboard Selected */
  .search-result-item.selected { background: var(--surface3) !important; border-left: 3px solid var(--accent); }

  /* Scrollbar */
  ::-webkit-scrollbar { width: 6px; height: 6px; }
  ::-webkit-scrollbar-track { background: var(--bg); }
  ::-webkit-scrollbar-thumb { background: var(--border); border-radius: 3px; }
</style>"""

STOCK_DRAWER_HTML = """<!-- Stock Detail Drawer -->
<div id="stock-drawer-overlay" onclick="closeStockDrawer()" style="display:none; position:fixed; inset:0; background:rgba(0,0,0,0.65); backdrop-filter:blur(6px); z-index:1040; transition:opacity .3s;"></div>
<div id="stock-drawer" style="position:fixed; top:0; right:-520px; visibility:hidden; width:480px; max-width:95vw; height:100vh; box-sizing:border-box; background:var(--surface); border-left:1px solid var(--border); z-index:1050; padding:0 24px 24px 24px; overflow-y:auto; overscroll-behavior:contain; transition:right .3s cubic-bezier(0.16, 1, 0.3, 1); box-shadow:var(--shadow-lg);">
  <div class="drawer-drag-handle" onclick="closeStockDrawer()"></div>
  <div style="position:sticky; top:0; background:var(--surface); z-index:10; padding:14px 0 12px; margin-bottom:16px; border-bottom:1px solid var(--border);">
    <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px;">
      <div style="min-width:0; flex:1;">
        <h2 id="drawer-stock-name" style="font-size:19px; font-weight:800; color:var(--text); margin:0; word-break:keep-all; line-height:1.25;">종목 상세</h2>
        <div id="drawer-stock-meta" style="font-size:12.5px; color:var(--accent); font-family:var(--font-mono); margin-top:3px;">CODE • MARKET</div>
      </div>
      <div style="display:flex; align-items:center; gap:6px; flex-shrink:0;">
        <div class="drawer-nav-group">
          <button class="drawer-nav-btn" onclick="navigateDrawerStock(-1)" title="이전 종목 (← 키)">◀</button>
          <button class="drawer-nav-btn" onclick="navigateDrawerStock(1)" title="다음 종목 (→ 키)">▶</button>
        </div>
        <button onclick="closeStockDrawer()" aria-label="닫기" class="drawer-close-btn" style="background:none; border:none; color:var(--muted); font-size:26px; cursor:pointer; padding:4px 8px; line-height:1; min-width:44px; min-height:44px; display:inline-flex; align-items:center; justify-content:center; box-sizing:border-box;">&times;</button>
      </div>
    </div>
    <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin-top:8px;">
      <button class="drawer-copy-btn" onclick="copyCurrentStockCode()" title="종목코드 클립보드 복사" style="margin-left:0; white-space:nowrap;">📋 복사</button>
      <button class="drawer-copy-btn drawer-summary-btn" onclick="copyStockSummary()" title="종목 퀀트 요약 클립보드 복사" style="margin-left:0; white-space:nowrap;">📊 요약 복사</button>
    </div>
  </div>
  
  <div class="drawer-kpi-grid">
    <div class="drawer-kpi-card">
      <div class="kpi-lbl">37대 앙상블 종합 점수</div>
      <div id="drawer-score" class="kpi-val" style="color:var(--blue);">0.0%</div>
    </div>
    <div class="drawer-kpi-card">
      <div class="kpi-lbl">20d 예상 기대수익률</div>
      <div id="drawer-return" class="kpi-val" style="color:var(--green);">0.00%</div>
    </div>
  </div>

  <!-- Radar Spider Chart Container -->
  <div style="margin-bottom:18px;">
    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
      <h3 style="font-size:12.5px; font-weight:700; color:var(--accent);">🕸️ 5-대 알파 레이더 (Alpha Radar)</h3>
      <span style="font-size:11px; color:var(--muted);">AI • 모멘텀 • 밸류 • 수급 • 매크로</span>
    </div>
    <div class="radar-chart-wrap">
      <canvas id="drawerRadarChart"></canvas>
    </div>
  </div>

  <div style="margin-bottom:20px;">
    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
      <h3 style="font-size:12.5px; font-weight:700; color:var(--muted); margin:0;">📊 37-Factor 다변화 스코어 분해</h3>
      <span id="drawer-factor-count-badge" class="badge" style="font-size:10.5px;">37개 전수</span>
    </div>
    <div class="drawer-factor-tabs">
      <button class="drawer-factor-tab active" data-cat="all" onclick="filterDrawerFactors('all', this)">전체 (37)</button>
      <button class="drawer-factor-tab" data-cat="ai" onclick="filterDrawerFactors('ai', this)">🤖 AI/ML (4)</button>
      <button class="drawer-factor-tab" data-cat="mom" onclick="filterDrawerFactors('mom', this)">📈 모멘텀 (9)</button>
      <button class="drawer-factor-tab" data-cat="val" onclick="filterDrawerFactors('val', this)">💎 밸류 (6)</button>
      <button class="drawer-factor-tab" data-cat="flow" onclick="filterDrawerFactors('flow', this)">🌊 수급 (8)</button>
      <button class="drawer-factor-tab" data-cat="macro" onclick="filterDrawerFactors('macro', this)">🌐 매크로 (10)</button>
    </div>
    <div id="drawer-factors-grid" style="display:flex; flex-direction:column; gap:6px;"></div>
  </div>

  <div class="drawer-external-links">
    <a id="drawer-naver-link" href="#" target="_blank" rel="noopener noreferrer" class="ext-portal-btn" style="color:#03c75a; border-color:rgba(3,199,90,0.4);">🇳 네이버증권</a>
    <a id="drawer-yahoo-link" href="#" target="_blank" rel="noopener noreferrer" class="ext-portal-btn" style="color:#6001d2; border-color:rgba(96,1,210,0.4);">🟣 Yahoo Finance</a>
    <a id="drawer-tv-link" href="#" target="_blank" rel="noopener noreferrer" class="ext-portal-btn" style="color:#2962ff; border-color:rgba(41,98,255,0.4);">📈 TradingView</a>
  </div>
</div>

"""
