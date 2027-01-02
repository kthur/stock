"""
src/reporting/multipage_styles.py — Unified Multi-Page Dashboard Stylesheet.

Extracted from ``src/report_multipage.py``.
"""

from __future__ import annotations

def build_styles(base_styles: str = "") -> str:
    """Returns the complete unified stylesheet for all 7 dashboard pages."""
    extra_styles = """
<style>
  /* Global Mobile Hygiene (R6) */
  html, body {
    overflow-x: hidden !important;
    overflow-x: clip !important;
    max-width: 100vw;
    width: 100%;
  }

  body {
    padding-bottom: env(safe-area-inset-bottom, 0px);
  }

  /* Sticky Navigation Header */
  .sticky-nav {
    position: sticky;
    top: 0;
    z-index: 1000;
    background: rgba(19, 27, 38, 0.96);
    backdrop-filter: blur(8px);
    border-bottom: 1px solid var(--border);
    padding: 8px 24px;
    box-shadow: 0 4px 16px rgba(0,0,0,0.3);
  }
  .sticky-nav-container {
    max-width: 1600px;
    margin: 0 auto;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    flex-wrap: wrap;
  }
  .sticky-nav-brand {
    display: flex;
    align-items: center;
    gap: 8px;
    text-decoration: none;
    font-weight: 700;
    font-size: 1.05rem;
    color: var(--text-primary);
  }
  .sticky-nav-brand .brand-icon {
    font-size: 1.25rem;
  }
  .sticky-nav-links {
    display: flex;
    gap: 6px;
    align-items: center;
    flex-wrap: wrap;
  }
  .nav-link {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 12px;
    border-radius: 6px;
    font-size: 0.85rem;
    font-weight: 500;
    color: var(--text-secondary);
    text-decoration: none;
    border: 1px solid transparent;
    transition: all 0.2s ease;
  }
  .nav-link:hover {
    color: var(--text-primary);
    background: var(--surface2);
    border-color: var(--border);
  }
  .nav-link.active, .nav-link.nav-active {
    color: #fff !important;
    background: var(--accent) !important;
    border-color: var(--accent) !important;
    font-weight: 600;
  }
  [data-theme="light"] .sticky-nav {
    background: rgba(255, 255, 255, 0.96) !important;
    border-bottom: 1px solid #cbd5e1;
    box-shadow: 0 2px 12px rgba(15, 23, 42, 0.08);
  }
  [data-theme="light"] .sticky-nav-brand {
    color: #0f172a;
  }
  [data-theme="light"] .nav-link {
    color: #334155;
  }
  [data-theme="light"] .nav-link:hover {
    color: #0f172a;
    background: #f1f5f9;
    border-color: #cbd5e1;
  }
  [data-theme="light"] .market-status-pill,
  [data-theme="light"] .btn-shortcuts-toggle {
    background: #f1f5f9 !important;
    color: #334155 !important;
    border-color: #cbd5e1 !important;
  }
  @media (min-width: 769px) and (max-width: 1420px) {
    .sticky-nav {
      padding: 8px 14px;
    }
    .sticky-nav-container {
      gap: 10px;
      flex-wrap: nowrap;
    }
    .sticky-nav-brand .badge-quant-edition {
      display: none;
    }
    .sticky-nav-links {
      flex-wrap: nowrap;
      overflow-x: auto;
      scrollbar-width: none;
      min-width: 0;
    }
    .nav-link {
      padding: 5px 9px;
      font-size: 0.78rem;
      white-space: nowrap;
    }
  }

  /* Responsive Sticky Navigation Header (R1) */
  @media (max-width: 768px) {
    .sticky-nav {
      height: 52px;
      max-height: 56px;
      padding: 0 10px;
      padding-top: max(0px, env(safe-area-inset-top, 0px));
      padding-left: max(10px, env(safe-area-inset-left, 0px));
      padding-right: max(10px, env(safe-area-inset-right, 0px));
      display: flex;
      align-items: center;
      overflow: hidden;
    }
    .sticky-nav-container {
      width: 100%;
      height: 100%;
      display: flex;
      align-items: center;
      justify-content: flex-start;
      flex-wrap: nowrap !important;
      gap: 8px;
    }
    .sticky-nav-brand {
      flex-shrink: 0;
      font-size: 0.95rem;
      gap: 6px;
    }
    .sticky-nav-brand .badge-quant-edition {
      display: none !important;
    }
    .sticky-nav-actions {
      display: none !important;
    }
    .sticky-nav-links {
      display: flex !important;
      flex: 1 1 auto;
      min-width: 0;
      align-items: center;
      gap: 6px;
      flex-wrap: nowrap !important;
      overflow-x: auto !important;
      white-space: nowrap !important;
      -webkit-overflow-scrolling: touch !important;
      scrollbar-width: none !important;
      -ms-overflow-style: none !important;
      padding: 0 2px;
      height: 100%;
    }
    @media (max-width: 600px) {
      .sticky-nav-brand .brand-text {
        display: none !important;
      }
    }
    .sticky-nav-links::-webkit-scrollbar {
      display: none !important;
    }
    .nav-link {
      flex-shrink: 0 !important;
      display: inline-flex !important;
      align-items: center !important;
      justify-content: center !important;
      min-height: 44px !important;
      min-width: 44px !important;
      padding: 0 12px !important;
      font-size: 0.8rem !important;
      border-radius: 22px !important;
      touch-action: manipulation;
    }

    /* Outer Container Padding & Margin Normalization */
    .header, .content, .row2-content, .row1-wrapper, .search-bar-wrap,
    .encyclopedia-intro, .encyclopedia-grid, .market-toolbar, .market-content {
      padding-left: 14px !important;
      padding-right: 14px !important;
    }
    .regime-risk-card, .health-monitor-section, .strategy-page-banner {
      margin-left: 14px !important;
      margin-right: 14px !important;
    }

    /* CARD 1: 2D Regime & Risk Gates Console Adaptation */
    .regime-risk-card {
      margin: 12px 14px 16px !important;
      border-radius: 8px !important;
    }
    .regime-risk-header {
      padding: 10px 14px !important;
    }
    .regime-risk-body {
      padding: 12px 14px !important;
    }
    .regime-badge-strip {
      gap: 6px !important;
    }
    .macro-grid {
      display: grid !important;
      grid-template-columns: repeat(2, 1fr) !important;
      gap: 8px !important;
      overflow-x: visible !important;
      padding: 0 !important;
    }
    .macro-item {
      flex: none !important;
      min-width: 0 !important;
      width: 100% !important;
      box-sizing: border-box !important;
      padding: 8px 10px !important;
    }
    .gate-status-strip {
      display: grid !important;
      grid-template-columns: repeat(2, 1fr) !important;
      gap: 8px !important;
      padding: 10px 12px !important;
    }
    #regime-console-details {
      grid-template-columns: 1fr !important;
      gap: 12px !important;
    }

    /* CARD 2: Strategy Health Monitor Adaptation */
    .health-monitor-section {
      margin: 12px 14px 16px !important;
    }
    .health-monitor-header {
      padding: 10px 14px !important;
    }
    .health-monitor-body {
      padding: 12px 14px !important;
    }
    .health-summary-pills {
      gap: 6px !important;
      margin-top: 8px !important;
      margin-left: 0 !important;
      width: 100% !important;
    }
    .health-pill {
      min-height: 44px !important;
      padding: 6px 14px !important;
      font-size: 11.5px !important;
      display: inline-flex !important;
      align-items: center !important;
      justify-content: center !important;
      box-sizing: border-box !important;
      touch-action: manipulation !important;
    }
    .health-grid {
      grid-template-columns: repeat(2, 1fr) !important;
      gap: 8px !important;
    }
    .health-card {
      min-height: 44px !important;
      padding: 10px 12px !important;
      min-width: 0 !important;
    }
    .health-reasons-breakdown > div {
      grid-template-columns: 1fr !important;
    }

    /* CARD 3: Portfolio & Allocation Adaptation */
    .charts-grid {
      grid-template-columns: 1fr !important;
      gap: 14px !important;
      width: 100% !important;
    }
    .chart-card {
      width: 100% !important;
      max-width: 100% !important;
      box-sizing: border-box !important;
      padding: 12px 12px !important;
    }
    .chart-card > div[style*="height"] {
      height: 280px !important;
      max-width: 100% !important;
    }

    /* Ensemble Table & Market Full Table Sticky Column Compacting (R4) */
    .market-content #market-full-table th.col-strat,
    .market-content #market-full-table td.col-strat,
    .market-content #market-full-table .col-strat,
    #market-full-table .col-strat {
      display: table-cell;
    }
    .table-wrap {
      overflow-x: auto !important;
      -webkit-overflow-scrolling: touch !important;
      scroll-behavior: smooth !important;
    }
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
    .table-wrap .sticky-symbol {
      left: 36px !important;
      width: 68px !important;
      min-width: 68px !important;
      max-width: 68px !important;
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
    #market-full-table {
      min-width: 1200px;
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
    .clickable-row td {
      min-height: 44px !important;
      padding: 10px 6px !important;
    }

    /* R4: Responsive .market-toolbar on < 768px */
    .market-toolbar {
      margin: 12px 14px !important;
      padding: 10px 12px !important;
      display: flex !important;
      flex-direction: column !important;
      align-items: stretch !important;
      gap: 10px !important;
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
    .filter-btn {
      min-height: 44px !important;
      padding: 8px 14px !important;
      display: inline-flex !important;
      align-items: center !important;
      justify-content: center !important;
      flex-shrink: 0 !important;
      font-size: 12px !important;
      box-sizing: border-box !important;
      touch-action: manipulation !important;
    }
    .market-toolbar-actions {
      display: flex !important;
      flex-direction: column !important;
      align-items: stretch !important;
      gap: 8px !important;
      width: 100% !important;
    }
    .market-search-wrap {
      width: 100% !important;
      max-width: 100% !important;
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
    .drawer-close-btn, .hub-close-btn {
      min-height: 44px !important;
      min-width: 44px !important;
      display: inline-flex !important;
      align-items: center !important;
      justify-content: center !important;
    }
    .mobile-bottom-nav {
      height: calc(56px + env(safe-area-inset-bottom, 0px));
      padding-bottom: max(4px, env(safe-area-inset-bottom, 0px));
      box-sizing: border-box;
    }
    #btn-back-to-top {
      bottom: calc(68px + env(safe-area-inset-bottom, 0px)) !important;
      left: auto !important;
      right: max(16px, env(safe-area-inset-right, 0px)) !important;
      width: 44px !important;
      height: 44px !important;
      min-width: 44px !important;
      min-height: 44px !important;
    }
    .ext-portal-btn {
      min-height: 44px !important;
      display: inline-flex !important;
      align-items: center !important;
      justify-content: center !important;
      box-sizing: border-box !important;
    }
    .hub-item-btn {
      min-height: 44px !important;
      display: flex !important;
      align-items: center !important;
      box-sizing: border-box !important;
    }
    .drawer-factor-tab {
      min-height: 44px !important;
      padding: 0 14px !important;
      display: inline-flex !important;
      align-items: center !important;
      box-sizing: border-box !important;
    }
    .tab {
      min-height: 44px !important;
      display: inline-flex !important;
      align-items: center !important;
      box-sizing: border-box !important;
    }
    .btn-watchlist {
      min-width: 40px !important;
      min-height: 44px !important;
      display: inline-flex !important;
      align-items: center !important;
      justify-content: center !important;
      box-sizing: border-box !important;
    }
    .theme-btn {
      min-height: 44px !important;
      min-width: 44px !important;
      display: inline-flex !important;
      align-items: center !important;
      justify-content: center !important;
      box-sizing: border-box !important;
    }
  }

  @media (max-width: 480px) {
    .sticky-nav {
      height: 50px;
      max-height: 56px;
      padding: 0 8px;
      padding-top: max(0px, env(safe-area-inset-top, 0px));
      padding-left: max(8px, env(safe-area-inset-left, 0px));
      padding-right: max(8px, env(safe-area-inset-right, 0px));
    }
    .sticky-nav-container {
      gap: 6px;
    }
    .sticky-nav-brand {
      font-size: 0.8rem;
      gap: 4px;
    }
    .sticky-nav-links {
      gap: 4px;
    }
    .nav-link {
      min-height: 44px !important;
      padding: 0 10px !important;
      font-size: 0.78rem !important;
    }

    /* Outer Padding Reduced to 8px~10px */
    .header, .content, .row2-content, .row1-wrapper, .search-bar-wrap,
    .encyclopedia-intro, .encyclopedia-grid, .market-toolbar, .market-content {
      padding-left: 10px !important;
      padding-right: 10px !important;
    }
    .regime-risk-card, .health-monitor-section, .strategy-page-banner {
      margin-left: 8px !important;
      margin-right: 8px !important;
    }

    /* CARD 1: Single-Column Collapse */
    .regime-risk-card {
      margin: 10px 8px 14px !important;
    }
    .macro-grid {
      grid-template-columns: 1fr !important;
      gap: 6px !important;
    }
    .gate-status-strip {
      grid-template-columns: 1fr !important;
      gap: 6px !important;
      font-size: 11px !important;
    }

    /* CARD 2: Single-Column Collapse */
    .health-monitor-section {
      margin: 10px 8px 14px !important;
    }
    .health-grid {
      grid-template-columns: 1fr !important;
      gap: 6px !important;
    }

    /* CARD 3: Single-Column Collapse */
    .chart-card {
      padding: 10px 8px !important;
    }
    .chart-card > div[style*="height"] {
      height: 260px !important;
    }

    /* R3: Strategy Encyclopedia Mobile Grid < 480px */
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

    /* R4: Market full table & toolbar on < 480px */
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

  /* Strategy Encyclopedia Styling */
  .encyclopedia-intro {
    padding: 16px 32px 0 32px;
  }
  .encyclopedia-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 460px), 1fr));
    gap: 20px;
    padding: 24px 32px;
  }
  .strat-encyclopedia-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 20px;
    min-width: 0;
    max-width: 100%;
    box-sizing: border-box;
    display: flex;
    flex-direction: column;
    gap: 12px;
    transition: transform 0.2s ease, border-color 0.2s ease;
  }
  .strat-encyclopedia-card:hover {
    border-color: var(--accent);
    transform: translateY(-2px);
  }
  .strat-card-top {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 12px;
  }
  .strat-card-title-box {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .strat-card-title {
    font-size: 1.05rem;
    font-weight: 700;
    color: var(--text-primary);
  }
  .strat-card-title-en {
    font-size: 0.8rem;
    color: var(--text-secondary);
  }
  .formula-box {
    background: var(--bg);
    border: 1px solid var(--border-subtle);
    border-radius: 6px;
    padding: 10px 14px;
    font-family: 'Fira Code', 'Consolas', monospace;
    font-size: 0.88rem;
    color: #67e8f9;
    overflow-x: auto;
    max-width: 100%;
    box-sizing: border-box;
    -webkit-overflow-scrolling: touch;
  }
  .strat-desc-text {
    font-size: 0.86rem;
    color: var(--text-primary);
    line-height: 1.5;
  }
  .strat-meta-row {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 0.8rem;
    color: var(--text-secondary);
    border-top: 1px solid var(--border-subtle);
    padding-top: 10px;
  }
  .strat-regime-mini-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.76rem;
    margin-top: 4px;
  }
  .strat-regime-mini-table th, .strat-regime-mini-table td {
    padding: 4px 6px;
    border: 1px solid var(--border-subtle);
    text-align: center;
  }
  .strat-regime-mini-table th {
    background: var(--surface2);
    color: var(--text-secondary);
  }
  .strat-card-footer {
    margin-top: auto;
    padding-top: 8px;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }

  /* Dedicated Market Table Sticky Columns (Desktop & Base) */
  #market-full-table {
    width: 100%;
    border-collapse: separate;
    border-spacing: 0;
  }
  #market-full-table th.sticky-col,
  #market-full-table td.sticky-col {
    position: sticky;
    background: var(--surface);
    z-index: 2;
    box-sizing: border-box;
  }
  #market-full-table th.sticky-col {
    top: 0;
    z-index: 12;
    background: var(--surface2);
  }
  #market-full-table .sticky-rank {
    left: 0;
    width: 48px;
    min-width: 48px;
    max-width: 48px;
    text-align: center;
  }
  #market-full-table .sticky-symbol {
    left: 48px;
    width: 86px;
    min-width: 86px;
    max-width: 86px;
  }
  #market-full-table .sticky-name {
    left: 134px;
    width: 120px;
    min-width: 120px;
    max-width: 140px;
    border-right: 2px solid var(--border-color, rgba(255,255,255,0.1));
    box-shadow: 2px 0 4px rgba(0,0,0,0.15);
  }
  #market-full-table th.sticky-rank { z-index: 15; }
  #market-full-table th.sticky-symbol { z-index: 14; }
  #market-full-table th.sticky-name { z-index: 13; }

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

  /* Mobile Toast Container Positioning */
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

  /* Table Sort Active Header Indicator */
  th.sort-active {
    color: var(--accent) !important;
    background: var(--surface2) !important;
  }

  /* Dedicated Market Pages Toolbar */
  .market-toolbar {
    margin: 16px 32px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 16px;
    flex-wrap: wrap;
    background: var(--surface);
    padding: 12px 18px;
    border: 1px solid var(--border);
    border-radius: 8px;
  }
  .preset-buttons {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }
  .market-toolbar-actions {
    display: flex;
    gap: 10px;
    align-items: center;
  }
  .market-search-input {
    background: var(--surface2);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 6px 14px;
    color: var(--text-primary);
    font-size: 0.85rem;
    min-width: 220px;
  }
  .btn-csv-export {
    background: var(--surface2);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 6px 14px;
    color: var(--text-primary);
    font-size: 0.85rem;
    font-weight: 500;
    cursor: pointer;
    transition: background 0.2s ease;
  }
  .btn-csv-export:hover {
    background: var(--surface3);
    border-color: var(--accent);
  }

  /* ── UX System Enhancements ── */
  /* 1. Table Density Persistence */
  html.table-compact table td, html.table-compact table th,
  body.table-compact table td, body.table-compact table th {
    padding: 5px 8px !important;
    font-size: 0.8rem !important;
  }
  html.table-compact .clickable-row,
  body.table-compact .clickable-row {
    min-height: 38px !important;
  }
  html.table-compact .badge,
  body.table-compact .badge {
    padding: 1px 6px !important;
    font-size: 0.72rem !important;
  }

  /* 2. Global Font Scale */
  html.font-scale-small, body.font-scale-small {
    font-size: 13.5px !important;
  }
  html.font-scale-normal, body.font-scale-normal {
    font-size: 15px !important;
  }
  html.font-scale-large, body.font-scale-large {
    font-size: 16.5px !important;
  }

  /* 3. Market Quick Switcher Bar */
  .market-quick-switch-bar {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 16px;
    margin: 12px 32px 0 32px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: none;
    -ms-overflow-style: none;
    white-space: nowrap;
  }
  .market-quick-switch-bar::-webkit-scrollbar {
    display: none;
  }

  /* 3b. Market Table Pagination Bar & Virtualized Hiding */
  tr.mkt-page-hidden {
    display: none !important;
  }
  .mkt-pagination-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px;
    margin-top: 12px;
    padding: 10px 14px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    font-size: 0.85rem;
    color: var(--text-secondary);
  }
  .mkt-page-controls {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .mkt-page-btn {
    background: var(--surface2);
    border: 1px solid var(--border);
    color: var(--text-primary);
    border-radius: 6px;
    padding: 6px 12px;
    min-height: 36px;
    font-size: 0.82rem;
    font-weight: 600;
    cursor: pointer;
    touch-action: manipulation;
    transition: all 0.15s ease;
  }
  .mkt-page-btn:hover:not(:disabled) {
    border-color: var(--accent);
    color: var(--accent);
  }
  .mkt-page-btn.active {
    background: var(--accent);
    border-color: var(--accent);
    color: #fff;
  }
  .mkt-page-btn:disabled {
    opacity: 0.4;
    cursor: not-allowed;
  }
  @media (max-width: 768px) {
    .mkt-pagination-bar {
      justify-content: center;
      padding: 10px;
    }
    .mkt-page-btn {
      min-height: 44px;
      padding: 8px 14px;
    }
  }
  .market-quick-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 14px;
    background: var(--surface2);
    border: 1px solid var(--border);
    border-radius: 20px;
    font-size: 0.82rem;
    font-weight: 600;
    color: var(--text-secondary);
    text-decoration: none;
    transition: all 0.2s ease;
  }
  .market-quick-chip:hover {
    color: var(--text-primary);
    background: var(--surface3);
    border-color: var(--accent);
  }
  .market-quick-chip.active {
    background: var(--accent);
    color: #fff !important;
    border-color: var(--accent);
    box-shadow: 0 2px 8px rgba(0,0,0,0.25);
  }

  /* 4. Table Scroll Hint */
  .table-scroll-hint {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 5px 12px;
    margin-bottom: 10px;
    background: rgba(88, 166, 255, 0.12);
    border: 1px solid rgba(88, 166, 255, 0.25);
    border-radius: 16px;
    font-size: 0.78rem;
    font-weight: 600;
    color: var(--accent);
    transition: opacity 0.3s ease, transform 0.3s ease;
  }
  .table-scroll-hint.hidden {
    opacity: 0;
    pointer-events: none;
    transform: translateY(-4px);
    display: none;
  }

  /* 5. Live Market Status Badge */
  .market-status-pill {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 3px 9px;
    border-radius: 12px;
    font-size: 0.74rem;
    font-weight: 600;
    background: var(--surface2);
    border: 1px solid var(--border);
    color: var(--text-secondary);
    white-space: nowrap;
  }
  .market-status-pill.session-krx {
    border-color: rgba(46, 160, 67, 0.4);
    color: #3fb950;
    background: rgba(46, 160, 67, 0.12);
  }
  .market-status-pill.session-us {
    border-color: rgba(88, 166, 255, 0.4);
    color: #58a6ff;
    background: rgba(88, 166, 255, 0.12);
  }
  .market-status-pill.session-pre {
    border-color: rgba(210, 153, 34, 0.4);
    color: #d29922;
    background: rgba(210, 153, 34, 0.12);
  }

  /* 6. Shortcuts Modal */
  .shortcuts-modal-overlay {
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.68);
    backdrop-filter: blur(5px);
    z-index: 2000;
    align-items: center;
    justify-content: center;
    padding: 16px;
  }
  .shortcuts-modal-content {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 24px;
    max-width: 480px;
    width: 100%;
    box-shadow: 0 16px 40px rgba(0,0,0,0.5);
  }
  .shortcuts-modal-title {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 16px;
    font-size: 1.05rem;
    font-weight: 700;
    color: var(--text-primary);
  }
  .shortcut-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 8px 0;
    border-bottom: 1px solid var(--border);
    font-size: 0.85rem;
    color: var(--text-secondary);
  }
  .shortcut-key {
    background: var(--surface2);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 2px 7px;
    font-family: monospace;
    font-size: 0.82rem;
    font-weight: 700;
    color: var(--accent);
  }
  .drawer-copy-btn.drawer-summary-btn {
    background: var(--surface3);
    border-color: var(--accent);
    color: var(--accent);
  }
  .drawer-copy-btn.drawer-summary-btn:hover {
    background: var(--accent);
    color: #fff;
  }

  @media (max-width: 768px) {
    .market-quick-switch-bar {
      margin: 8px 14px 0 14px;
      padding: 8px 10px;
    }
    .market-quick-chip {
      min-height: 44px !important;
      padding: 0 14px;
      font-size: 0.85rem;
      display: inline-flex;
      align-items: center;
      justify-content: center;
    }
    .market-toolbar {
      margin: 12px 14px !important;
      padding: 10px 12px !important;
    }
    .market-content {
      padding: 0 14px 24px 14px !important;
    }
  }

  /* ── Top-20 Global Markets UX (Dropdown, Hub, Region Switcher, Live Dots) ── */
  .sticky-nav-container {
    gap: 10px;
  }
  .sticky-nav-links {
    gap: 4px;
  }
  .sticky-nav-links .nav-link {
    padding: 5px 9px;
    font-size: 0.80rem;
    white-space: nowrap;
  }
  .sticky-nav-actions {
    flex-shrink: 0;
    white-space: nowrap;
  }
  @media (min-width: 1200px) {
    .sticky-nav-container {
      flex-wrap: nowrap;
    }
    .sticky-nav-links {
      flex-wrap: nowrap;
    }
  }
  @media (max-width: 1520px) and (min-width: 1200px) {
    .sticky-nav-brand .badge-quant-edition,
    .nav-update-time {
      display: none;
    }
  }
  .nav-global-dropdown {
    position: relative;
    display: inline-flex;
    align-items: center;
  }
  .nav-global-trigger {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 6px 12px;
    border-radius: 6px;
    font-size: 0.84rem;
    font-weight: 600;
    color: var(--text-secondary);
    background: var(--surface2);
    border: 1px solid var(--border);
    cursor: pointer;
    transition: all 0.2s ease;
    white-space: nowrap;
  }
  .nav-global-trigger:hover,
  .nav-global-dropdown.open .nav-global-trigger {
    color: var(--text-primary);
    border-color: var(--accent);
  }
  .nav-global-trigger.has-active {
    color: #fff;
    background: var(--accent);
    border-color: var(--accent);
  }
  .nav-global-menu {
    display: none;
    position: absolute;
    top: calc(100% + 8px);
    right: 0;
    left: auto;
    min-width: min(640px, 92vw);
    max-width: 94vw;
    padding: 14px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    box-shadow: var(--shadow-lg);
    z-index: 1200;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
  }
  .nav-global-dropdown.open .nav-global-menu {
    display: grid;
  }
  .nav-global-region-title {
    font-size: 0.72rem;
    font-weight: 700;
    color: var(--muted);
    letter-spacing: 0.03em;
    margin-bottom: 6px;
    padding-bottom: 4px;
    border-bottom: 1px solid var(--border-subtle);
  }
  .nav-global-region-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 4px;
  }
  .nav-global-menu .nav-link {
    padding: 5px 8px;
    font-size: 0.79rem;
    justify-content: flex-start;
    white-space: nowrap;
  }
  .session-dot {
    display: inline-block;
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: #64748b;
    flex-shrink: 0;
  }
  .session-dot.is-open {
    background: #10b981;
    box-shadow: 0 0 6px rgba(16, 185, 129, 0.75);
  }

  /* 20-Market Overview Hub on Main Dashboard */
  .global-market-hub {
    margin: 14px 32px 0;
    padding: 14px 16px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
  }
  .global-hub-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
    margin-bottom: 10px;
  }
  .global-hub-title {
    font-size: 0.92rem;
    font-weight: 700;
    color: var(--text);
  }
  .global-hub-meta {
    font-size: 0.76rem;
    color: var(--muted);
  }
  .global-hub-regions {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 10px;
  }
  .global-region-card {
    background: var(--surface2);
    border: 1px solid var(--border-subtle);
    border-radius: 8px;
    padding: 8px 10px;
    min-width: 0;
  }
  .global-region-head {
    font-size: 0.72rem;
    font-weight: 700;
    color: var(--muted);
    margin-bottom: 6px;
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .global-region-tiles {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .global-mkt-tile {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding: 4px 7px;
    border-radius: 6px;
    background: var(--surface);
    border: 1px solid var(--border-subtle);
    text-decoration: none;
    color: var(--text);
    font-size: 0.76rem;
    font-weight: 600;
    transition: border-color 0.15s ease, transform 0.12s ease;
    min-width: 0;
  }
  .global-mkt-tile:hover {
    border-color: var(--accent);
    transform: translateX(1px);
  }
  .global-mkt-tile-left {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .global-mkt-count {
    font-size: 0.68rem;
    font-family: var(--font-mono);
    color: var(--muted);
    flex-shrink: 0;
  }
  .global-mkt-count.has-data {
    color: var(--accent);
    font-weight: 700;
  }

  /* Enhanced Market Page Switcher */
  .market-quick-switch-bar {
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
    white-space: normal;
  }
  .market-switch-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }
  .market-region-tabs {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .market-region-tab {
    padding: 4px 10px;
    border-radius: 14px;
    border: 1px solid var(--border);
    background: var(--surface2);
    color: var(--text-secondary);
    font-size: 0.76rem;
    font-weight: 600;
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .market-region-tab:hover {
    border-color: var(--accent);
    color: var(--text-primary);
  }
  .market-region-tab.active {
    background: var(--accent);
    border-color: var(--accent);
    color: #fff;
  }
  .market-switch-controls {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .market-jump-select {
    background: var(--surface2);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 5px 8px;
    font-size: 0.78rem;
    font-weight: 600;
    cursor: pointer;
  }
  .market-prev-next-btn {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 5px 10px;
    border-radius: 6px;
    background: var(--surface2);
    border: 1px solid var(--border);
    color: var(--text-secondary);
    text-decoration: none;
    font-size: 0.76rem;
    font-weight: 600;
    white-space: nowrap;
  }
  .market-prev-next-btn:hover {
    border-color: var(--accent);
    color: var(--text-primary);
  }
  .market-chip-row {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    padding-bottom: 2px;
  }
  .market-chip-row .market-quick-chip {
    white-space: nowrap;
    flex-shrink: 0;
    padding: 5px 12px;
  }
  .market-quick-chip.region-hidden {
    display: none !important;
  }
  .filter-btn-region {
    background: var(--surface2);
    border-style: dashed;
    font-weight: 700;
  }
  .filter-btn-sep {
    display: inline-block;
    width: 1px;
    height: 18px;
    background: var(--border);
    margin: 0 2px;
    align-self: center;
  }

  @media (max-width: 1200px) {
    .global-hub-regions {
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }
  }
  @media (max-width: 768px) {
    .global-market-hub {
      margin: 10px 14px 0;
      padding: 10px 12px;
    }
    .global-hub-regions {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
    .nav-global-menu {
      position: fixed;
      top: 56px;
      left: 8px;
      right: 8px;
      min-width: 0;
      max-height: 75vh;
      overflow-y: auto;
      grid-template-columns: 1fr;
    }
    .market-region-tab,
    .market-jump-select,
    .market-prev-next-btn {
      min-height: 36px;
    }
    .header,
    .header-top-row,
    .header-meta,
    .header-actions,
    .regime-risk-card,
    .badge,
    .badge-quant-edition {
      max-width: 100%;
      box-sizing: border-box;
      flex-wrap: wrap;
    }
    .header h1,
    .regime-risk-card .regime-risk-title {
      flex-wrap: wrap;
      word-break: break-word;
      overflow-wrap: anywhere;
    }
    .theme-toggle-group {
      max-width: 100%;
      flex-wrap: wrap;
    }
  }
  @media (max-width: 480px) {
    .global-hub-regions {
      grid-template-columns: 1fr;
    }
  }

  /* ── Multi-Asset History & Useful Assets Panels (CSS grid layout) ── */
  .au-section {
    margin: 18px 32px;
    padding: 16px 18px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    scroll-margin-top: 76px;
  }
  .au-section-global {
    margin: 14px 32px 0;
  }
  .au-header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    margin-bottom: 10px;
  }
  .au-title {
    font-size: 0.96rem;
    font-weight: 700;
    color: var(--text);
    margin: 0 0 3px;
  }
  .au-subtitle {
    font-size: 0.76rem;
    color: var(--muted);
    margin: 0;
  }
  .au-quilt-link {
    display: inline-flex;
    align-items: center;
    padding: 5px 11px;
    border-radius: 6px;
    background: var(--surface2);
    border: 1px solid var(--border);
    color: var(--accent);
    text-decoration: none;
    font-size: 0.76rem;
    font-weight: 600;
    white-space: nowrap;
  }
  .au-quilt-link:hover {
    border-color: var(--accent);
  }
  .au-insight {
    padding: 8px 12px;
    margin-bottom: 10px;
    border-radius: 8px;
    background: rgba(56, 189, 248, 0.08);
    border: 1px solid rgba(56, 189, 248, 0.25);
    font-size: 0.80rem;
    color: var(--text);
  }
  .au-cat-tabs {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
    margin-bottom: 10px;
  }
  .au-cat-tab {
    padding: 4px 11px;
    border-radius: 14px;
    border: 1px solid var(--border);
    background: var(--surface2);
    color: var(--text-secondary);
    font-size: 0.76rem;
    font-weight: 600;
    cursor: pointer;
  }
  .au-cat-tab:hover {
    border-color: var(--accent);
    color: var(--text-primary);
  }
  .au-cat-tab.active {
    background: var(--accent);
    border-color: var(--accent);
    color: #fff;
  }
  .au-grid-wrap {
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
  }
  .au-grid-table {
    min-width: 660px;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .au-row {
    display: grid;
    grid-template-columns: minmax(190px, 2.2fr) 0.9fr 0.8fr 1.35fr 0.9fr 0.65fr 1.15fr;
    align-items: center;
    gap: 10px;
    padding: 7px 10px;
    border-radius: 6px;
    background: var(--surface2);
    font-size: 0.79rem;
  }
  .au-row.au-hidden {
    display: none !important;
  }
  .au-row-head {
    background: transparent;
    color: var(--muted);
    font-size: 0.71rem;
    font-weight: 700;
    border-bottom: 1px solid var(--border);
    border-radius: 0;
    padding-bottom: 6px;
  }
  .au-row-primary {
    border: 1px solid rgba(56, 189, 248, 0.45);
    background: rgba(56, 189, 248, 0.08);
  }
  .au-cell-name {
    display: flex;
    align-items: center;
    gap: 6px;
    font-weight: 600;
    color: var(--text);
    white-space: nowrap;
  }
  .au-role {
    font-size: 0.66rem;
    padding: 1px 6px;
    border-radius: 10px;
    background: var(--surface);
    border: 1px solid var(--border);
    color: var(--muted);
    font-weight: 600;
  }
  .au-cell-num,
  .au-num-head {
    text-align: right;
    font-family: var(--font-mono);
    white-space: nowrap;
  }
  .au-cell-sharpe {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 6px;
    font-family: var(--font-mono);
  }
  .au-sharpe-val {
    min-width: 38px;
    text-align: right;
    font-weight: 700;
  }
  .au-bar-track {
    width: 64px;
    height: 6px;
    background: var(--surface);
    border-radius: 4px;
    overflow: hidden;
    flex-shrink: 0;
  }
  .au-bar-fill {
    display: block;
    height: 100%;
    border-radius: 4px;
  }
  .au-bar-pos { background: #10b981; }
  .au-bar-mid { background: #f59e0b; }
  .au-bar-neg { background: #ef4444; }
  .au-muted { color: var(--muted); }
  .au-cell-tag {
    text-align: right;
    white-space: nowrap;
  }
  .au-tag {
    display: inline-block;
    padding: 2px 7px;
    border-radius: 10px;
    font-size: 0.68rem;
    font-weight: 700;
  }
  .au-tag-alpha { background: rgba(16, 185, 129, 0.16); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.35); }
  .au-tag-defensive { background: rgba(56, 189, 248, 0.16); color: #7dd3fc; border: 1px solid rgba(56, 189, 248, 0.35); }
  .au-tag-balanced { background: rgba(148, 163, 184, 0.16); color: #cbd5e1; border: 1px solid rgba(148, 163, 184, 0.35); }
  .au-tag-warn { background: rgba(245, 158, 11, 0.16); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.35); }
  .au-tag-muted { background: rgba(239, 68, 68, 0.14); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.3); }
  .au-footnote {
    font-size: 0.70rem;
    color: var(--muted);
    margin: 8px 0 0;
  }
  @media (max-width: 768px) {
    .au-section,
    .au-section-global {
      margin: 12px 14px;
      padding: 12px;
    }
  }
</style>
"""
    return base_styles + extra_styles
