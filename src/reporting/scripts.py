"""
src/reporting/scripts.py — Client-Side Dashboard JavaScript Renderer
"""
from __future__ import annotations

from typing import Any

from src.reporting.parsers import _safe_json


def render_dashboard_script(
    *,
    all_stocks_universe_json: str,
    backtest_chart_ensemble_json: str,
    backtest_chart_kospi_json: str,
    backtest_chart_labels_json: str,
    backtest_chart_sp500_json: str,
    backtest_series_names: tuple[str, ...],
    hrp_labels_json: str,
    hrp_weights_json: str,
    mkt_labels_json: str,
    mkt_weights_json: str,
    scenario_universe_json: str,
) -> str:
    """Render the interactive dashboard script bundle."""
    return f"""<script>
function toggleStratGuide() {{
  const body = document.getElementById('strat-guide-body');
  const icon = document.getElementById('strat-guide-icon');
  if (body.style.display === 'none') {{
    body.style.display = 'block';
    icon.textContent = '▼ 접기';
  }} else {{
    body.style.display = 'none';
    icon.textContent = '▶ 보기';
  }}
}}

function toggleSection(bodyId, iconId) {{
  const body = document.getElementById(bodyId);
  const icon = document.getElementById(iconId);
  if (!body) return;
  const isHidden = window.getComputedStyle(body).display === 'none';
  if (isHidden) {{
    body.style.display = 'block';
    if (icon) icon.textContent = '▼ 접기';
  }} else {{
    body.style.display = 'none';
    if (icon) icon.textContent = '▶ 보기';
  }}
}}

function toggleTooltip(wrapper, event) {{
  if (event) event.stopPropagation();
  const wasActive = wrapper.classList.contains('active');
  document.querySelectorAll('.tooltip-wrapper.active').forEach(w => w.classList.remove('active'));
  if (!wasActive) {{
    wrapper.classList.add('active');
  }}
}}

document.addEventListener('click', function(e) {{
  if (!e.target.closest('.tooltip-wrapper')) {{
    document.querySelectorAll('.tooltip-wrapper.active').forEach(w => w.classList.remove('active'));
  }}
}});

function switchTab(btn, id) {{
  const nav = btn.closest('nav');
  if (nav) {{
    nav.querySelectorAll('.tab').forEach(t => {{
      t.classList.remove('active');
      t.setAttribute('aria-selected', 'false');
    }});
  }}
  btn.classList.add('active');
  btn.setAttribute('aria-selected', 'true');

  // Determine container (main-system-content or row2-content or document)
  let container = nav ? nav.nextElementSibling : null;
  while (container && !container.classList.contains('content')) {{
    container = container.nextElementSibling;
  }}
  if (!container) {{
    if (nav && nav.classList.contains('main-system-tabs')) {{
      container = document.querySelector('.main-system-content');
    }} else if (nav && nav.closest('.row2-wrapper')) {{
      container = document.querySelector('.row2-content');
    }}
  }}
  if (!container) {{
    container = document;
  }}
  container.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  const panel = document.getElementById('panel-' + id);
  if (panel) {{
    panel.classList.add('active');
    setTimeout(() => {{
      if (typeof Chart !== 'undefined' && Chart.instances) {{
        Object.values(Chart.instances).forEach(c => {{
          try {{ if (c && typeof c.resize === 'function') c.resize(); }} catch(e) {{}}
        }});
      }}
      window.dispatchEvent(new Event('resize'));
    }}, 20);
  }}
  if (typeof updateMobileNavState === 'function') {{
    updateMobileNavState(id);
  }}
}}

function switchTabById(tabId) {{
  let targetBtn = document.querySelector(`button.tab[onclick*="'${{tabId}}'"]`) ||
                  document.querySelector(`nav.tabs button[onclick*="'${{tabId}}'"]`) ||
                  document.querySelector(`button[onclick*="switchTab"][onclick*="'${{tabId}}'"]`);
  if (!targetBtn) {{
    targetBtn = document.getElementById(`tab-${{tabId}}`);
  }}
  if (targetBtn) {{
    targetBtn.click();
    targetBtn.scrollIntoView({{ behavior: 'smooth', block: 'nearest', inline: 'center' }});
  }} else {{
    // If tab not present on current page, detect whether it belongs to index.html
    const indexTabs = ['ensemble', 'portfolio', 'backtest', 'regime', 'tab-ensemble', 'tab-portfolio', 'tab-backtest', 'tab-regime'];
    const path = window.location.pathname.toLowerCase();
    const isIndex = path.endsWith('index.html') || path === '/' || path.endsWith('/') || (!path.includes('.html'));
    if (indexTabs.includes(tabId)) {{
      window.location.href = `index.html#panel-${{tabId}}`;
      return;
    }}
    if (!isIndex && !document.getElementById(`panel-${{tabId}}`)) {{
      window.location.href = `index.html#panel-${{tabId}}`;
      return;
    }}
    // Otherwise navigate to strategies.html deep-link
    window.location.href = `strategies.html#panel-${{tabId}}`;
  }}
}}

function filterHealthCards(status) {{
  document.querySelectorAll('.health-pill').forEach(pill => {{
    pill.classList.remove('active');
  }});
  const targetPill = document.querySelector(`.pill-${{status}}`);
  if (targetPill) {{
    targetPill.classList.add('active');
  }}

  const cards = document.querySelectorAll('.health-card');
  cards.forEach(card => {{
    const cardStatus = card.dataset.status;
    if (status === 'all' || cardStatus === status || (status === 'nodata' && (cardStatus === 'no_data' || cardStatus === 'nodata'))) {{
      card.style.display = 'block';
    }} else {{
      card.style.display = 'none';
    }}
  }});
}}

function filterMarket(btn, group) {{
  const bar = btn.closest('.filter-bar');
  if (bar) {{
    bar.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
  }}
  const mkt = btn.dataset.mkt || '';
  const regionRaw = btn.dataset.regionMkts || '';
  const regionSet = regionRaw ? new Set(regionRaw.split(',').map(s => s.trim().toUpperCase()).filter(Boolean)) : null;
  let panels = document.querySelectorAll('#' + group + '-panels .market-panel');
  if (panels.length === 0) {{
    const parentPanel = btn.closest('.tab-panel');
    if (parentPanel) {{
      panels = parentPanel.querySelectorAll('.market-panel');
    }}
  }}
  panels.forEach(p => {{
    const pm = (p.dataset.market || '').toUpperCase();
    const show = (mkt === 'all' || !pm || (regionSet ? regionSet.has(pm) : pm === mkt.toUpperCase()));
    p.style.display = show ? 'block' : 'none';
  }});
  filterStockTables();
}}

function setViewMode(mode) {{
  const btnTable = document.getElementById('btn-view-table');
  const btnCard = document.getElementById('btn-view-card');
  try {{ localStorage.setItem('stock_view_mode', mode); }} catch(e) {{}}
  if (mode === 'card') {{
    document.body.classList.add('view-card-active');
    if (btnTable) btnTable.classList.remove('active');
    if (btnCard) btnCard.classList.add('active');
  }} else {{
    document.body.classList.remove('view-card-active');
    if (btnCard) btnCard.classList.remove('active');
    if (btnTable) btnTable.classList.add('active');
  }}
}}

function switchHz(btn) {{
  const hz = btn.dataset.hz;
  const parent = btn.closest('.tab-panel');
  parent.querySelectorAll('.hz-tab').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  parent.querySelectorAll('.hz-content').forEach(c => {{
    c.style.display = c.dataset.hz === hz ? 'block' : 'none';
  }});
}}

const allStocksUniverse = {all_stocks_universe_json};

function getChartThemeColors() {{
  const theme = document.documentElement.getAttribute('data-theme') || 'dark';
  if (theme === 'light') {{
    return {{ text: '#1e293b', muted: '#475569', grid: 'rgba(148, 163, 184, 0.28)', angleLines: 'rgba(148, 163, 184, 0.35)' }};
  }}
  if (theme === 'terminal') {{
    return {{ text: '#00ff66', muted: '#00cc55', grid: '#1e3a5f', angleLines: 'rgba(0, 255, 102, 0.25)' }};
  }}
  return {{ text: '#e6edf3', muted: '#94a3b8', grid: '#30363d', angleLines: 'rgba(255, 255, 255, 0.15)' }};
}}

function updateChartsTheme() {{
  if (typeof Chart === 'undefined' || !Chart.instances) return;
  const tc = getChartThemeColors();
  Object.values(Chart.instances).forEach(chart => {{
    if (!chart || !chart.options) return;
    try {{
      if (chart.options.plugins && chart.options.plugins.legend && chart.options.plugins.legend.labels) {{
        chart.options.plugins.legend.labels.color = tc.text;
      }}
      if (chart.options.scales) {{
        ['x', 'y'].forEach(axis => {{
          if (chart.options.scales[axis]) {{
            if (chart.options.scales[axis].ticks) chart.options.scales[axis].ticks.color = tc.muted;
            if (chart.options.scales[axis].grid) chart.options.scales[axis].grid.color = tc.grid;
          }}
        }});
        if (chart.options.scales.r) {{
          if (chart.options.scales.r.grid) chart.options.scales.r.grid.color = tc.grid;
          if (chart.options.scales.r.angleLines) chart.options.scales.r.angleLines.color = tc.angleLines;
          if (chart.options.scales.r.pointLabels) chart.options.scales.r.pointLabels.color = tc.text;
        }}
      }}
      chart.update('none');
    }} catch(e) {{}}
  }});
}}

document.addEventListener('DOMContentLoaded', function() {{
  const hrpLabels = {hrp_labels_json};
  const hrpWeights = {hrp_weights_json};
  const mktLabels = {mkt_labels_json};
  const mktWeights = {mkt_weights_json};
  const chartColors = getChartThemeColors();

  const donutCtx = document.getElementById('hrpDonutChart');
  if (donutCtx && typeof Chart !== 'undefined' && hrpLabels.length > 0) {{
    new Chart(donutCtx, {{
      type: 'doughnut',
      data: {{
        labels: hrpLabels,
        datasets: [{{
          data: hrpWeights,
          backgroundColor: [
            '#58a6ff', '#2ea043', '#d29922', '#f85149', '#a371f7',
            '#388bfd', '#56d364', '#e3b341', '#ff7b72', '#ca70ff',
            '#79c0ff', '#7ee787', '#f2cc60', '#ffa198', '#d2a8ff',
            '#64748b'
          ]
        }}]
      }},
      options: {{
        responsive: true,
        maintainAspectRatio: false,
        plugins: {{
          legend: {{ position: 'bottom', labels: {{ color: chartColors.text, font: {{ size: 11 }}, boxWidth: 12 }} }}
        }}
      }}
    }});
  }}

  const barCtx = document.getElementById('marketExposureChart');
  if (barCtx && typeof Chart !== 'undefined' && mktLabels.length > 0) {{
    new Chart(barCtx, {{
      type: 'bar',
      data: {{
        labels: mktLabels,
        datasets: [{{
          label: '시장별 투자 비중 (%)',
          data: mktWeights,
          borderRadius: 6,
          backgroundColor: ['#2ea043', '#388bfd', '#d29922', '#58a6ff', '#a371f7', '#64748b', '#14b8a6', '#f97316', '#ec4899', '#84cc16', '#06b6d4', '#eab308']
        }}]
      }},
      options: {{
        responsive: true,
        maintainAspectRatio: false,
        scales: {{
          x: {{ ticks: {{ color: chartColors.muted }}, grid: {{ color: chartColors.grid }} }},
          y: {{
            beginAtZero: true,
            ticks: {{ color: chartColors.muted, callback: function(v) {{ return v + '%'; }} }},
            grid: {{ color: chartColors.grid }}
          }}
        }},
        plugins: {{
          legend: {{ display: false }},
          tooltip: {{
            callbacks: {{
              label: function(ctx) {{ return ctx.label + ': ' + Number(ctx.parsed.y || 0).toFixed(2) + '%'; }}
            }}
          }}
        }}
      }}
    }});
  }}

  // Unscaled 30-Year Benchmark Returns Chart
  const btCtx = document.getElementById('backtestReturnsChart');
  if (btCtx && typeof Chart !== 'undefined') {{
    const btLabels = {backtest_chart_labels_json};
    const btEnsemble = {backtest_chart_ensemble_json};
    const btSP500 = {backtest_chart_sp500_json};
    const btKOSPI = {backtest_chart_kospi_json};
    const btSeriesNames = {_safe_json(list(backtest_series_names) if backtest_series_names else ["🌐 46종 Multi-Asset 30Y 실측", "🧬 106종 PIT 주식유니버스 M3", "📊 18개 지수 Global TAA (Honest)"])};
    if (btLabels && btLabels.length > 0) {{
      new Chart(btCtx, {{
        type: 'line',
        data: {{
          labels: btLabels,
          datasets: [
            {{
              label: btSeriesNames[0] || 'Series 1',
              data: btEnsemble,
              borderColor: '#38bdf8',
              backgroundColor: 'rgba(56, 189, 248, 0.1)',
              borderWidth: 2.5,
              fill: true,
              tension: 0.25,
              pointRadius: 2
            }},
            {{
              label: btSeriesNames[1] || 'Series 2',
              data: btSP500,
              borderColor: '#2ea043',
              borderWidth: 1.8,
              borderDash: [4, 4],
              fill: false,
              tension: 0.25,
              pointRadius: 1
            }},
            {{
              label: btSeriesNames[2] || 'Series 3',
              data: btKOSPI,
              borderColor: '#e3b341',
              borderWidth: 1.8,
              borderDash: [2, 2],
              fill: false,
              tension: 0.25,
              pointRadius: 1
            }}
          ]
        }},
        options: {{
          responsive: true,
          maintainAspectRatio: false,
          interaction: {{ mode: 'index', intersect: false }},
          scales: {{
            x: {{ ticks: {{ color: chartColors.muted, maxTicksLimit: 10 }}, grid: {{ color: chartColors.grid }} }},
            y: {{ ticks: {{ color: chartColors.muted, callback: function(v) {{ return v + '%'; }} }}, grid: {{ color: chartColors.grid }} }}
          }},
          plugins: {{
            legend: {{ position: 'top', labels: {{ color: chartColors.text, font: {{ size: 11 }} }} }},
            tooltip: {{
              callbacks: {{
                label: function(ctx) {{
                  const v = ctx.parsed.y;
                  return ctx.dataset.label + ': ' + (v >= 0 ? '+' : '') + v.toFixed(1) + '%';
                }}
              }}
            }}
          }}
        }}
      }});
    }}
  }}

  // Scenario Simulator Client Logic & Market Filtering
  let currentScenarioMarket = 'all';
  const scenarioUniverse = {scenario_universe_json};

  window.filterScenarioMarket = function(btn, mkt) {{
    document.querySelectorAll('#filter-scenario .filter-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    currentScenarioMarket = mkt;
    updateScenarioSim();
  }};

  window.updateScenarioSim = function() {{
    const semiEl = document.getElementById('scen-semi');
    if (!semiEl || !document.getElementById('tbody-scenario-sim')) return;
    const sSemi = parseFloat(semiEl.value);
    const sAuto = parseFloat(document.getElementById('scen-auto').value);
    const sEnergy = parseFloat(document.getElementById('scen-energy').value);
    const sFin = parseFloat(document.getElementById('scen-fin').value);
    const sStaples = parseFloat(document.getElementById('scen-staples').value);

    const mFx = parseFloat(document.getElementById('scen-fx').value);
    const mWti = parseFloat(document.getElementById('scen-wti').value);
    const mRate = parseFloat(document.getElementById('scen-rate').value);
    const mVix = parseFloat(document.getElementById('scen-vix').value);

    document.getElementById('val-semi').innerText = sSemi.toFixed(1);
    document.getElementById('val-auto').innerText = sAuto.toFixed(1);
    document.getElementById('val-energy').innerText = sEnergy.toFixed(1);
    document.getElementById('val-fin').innerText = sFin.toFixed(1);
    document.getElementById('val-staples').innerText = sStaples.toFixed(1);

    document.getElementById('val-fx').innerText = (mFx >= 0 ? '+' : '') + mFx.toFixed(1) + '%';
    document.getElementById('val-wti').innerText = (mWti >= 0 ? '+' : '') + mWti.toFixed(0) + '%';
    document.getElementById('val-rate').innerText = mRate.toFixed(1) + '%';
    document.getElementById('val-vix').innerText = (mVix >= 0 ? '+' : '') + mVix.toFixed(0) + '%';

    const secValues = {{
      semi: sSemi,
      auto: sAuto,
      energy: sEnergy,
      materials: sEnergy,
      fin: sFin,
      reit: sFin,
      staples: sStaples,
      bio: sStaples,
      industrials: sAuto,
      utilities: sStaples,
      comm: sSemi
    }};
    const results = [];

    // Filter universe by active market tab if specified
    const activeUniverse = (currentScenarioMarket === 'all')
      ? scenarioUniverse
      : scenarioUniverse.filter(item => item.mkt === currentScenarioMarket);

    activeUniverse.forEach(item => {{
      const macroShock = ((mFx / 10.0) * item.elas.fx) + ((mWti / 10.0) * item.elas.wti) + (((mRate - 4.0) / 2.0) * item.elas.rate) + ((mVix / 20.0) * item.elas.vix);
      const secOutlook = secValues[item.key] || 0.0;
      const secShock = secOutlook * 0.25;
      const totalShock = macroShock * 0.15 + secShock;
      const simScore = Math.min(1.0, Math.max(0.0, item.base + totalShock));
      const delta = simScore - item.base;

      let reasons = [];
      if (secOutlook > 0.2) reasons.push("섹터 업황 호조 (+" + secOutlook.toFixed(1) + ")");
      else if (secOutlook < -0.2) reasons.push("섹터 업황 둔화 (" + secOutlook.toFixed(1) + ")");
      if (mFx !== 0 && item.elas.fx !== 0) reasons.push((mFx * item.elas.fx > 0) ? ("환율변동(" + (mFx > 0 ? '+' : '') + mFx + "%) 수혜") : ("환율변동(" + (mFx > 0 ? '+' : '') + mFx + "%) 부담"));
      if (mWti !== 0 && item.elas.wti !== 0) reasons.push((mWti * item.elas.wti > 0) ? ("유가변동(" + (mWti > 0 ? '+' : '') + mWti + "%) 수혜") : ("유가변동(" + (mWti > 0 ? '+' : '') + mWti + "%) 원가부담"));
      if (mRate >= 4.3 && item.elas.rate > 0) reasons.push("고금리(" + mRate + "%) 마진 확대");
      else if (mRate >= 4.3 && item.elas.rate < -0.3) reasons.push("고금리(" + mRate + "%) 할인율 부담");

      results.push({{
        sym: item.sym,
        name: item.name,
        mkt: item.mkt,
        sec: item.sec,
        base: item.base.toFixed(4),
        sim: simScore.toFixed(4),
        delta: (delta >= 0 ? '+' : '') + delta.toFixed(4),
        rationale: reasons.length > 0 ? reasons.join(', ') : '중립 시나리오 유지'
      }});
    }});

    // Sort by simulated score descending
    results.sort((a, b) => parseFloat(b.sim) - parseFloat(a.sim));

    // Limit output: 30 for overall ('all'), 20 per individual market
    const limit = (currentScenarioMarket === 'all') ? 30 : 20;
    const finalResults = results.slice(0, limit);

    const mktFlags = {{
      KOSPI: '🇰🇷', KOSDAQ: '🇰🇷', KRX: '🇰🇷',
      SP500: '🇺🇸', NASDAQ: '🇺🇸', RUSSELL2000: '🇺🇸', US: '🇺🇸',
      CHINA_SSE: '🇨🇳', CHINA_SZSE: '🇨🇳', SSE: '🇨🇳', SZSE: '🇨🇳', CHINA: '🇨🇳',
      JAPAN_TSE: '🇯🇵', TSE: '🇯🇵', JAPAN: '🇯🇵', NIKKEI: '🇯🇵',
      HKEX: '🇭🇰', HONGKONG: '🇭🇰',
      INDIA_NSE: '🇮🇳', INDIA_BSE: '🇮🇳', NSE: '🇮🇳', BSE: '🇮🇳', INDIA: '🇮🇳',
      TAIWAN_TWSE: '🇹🇼', TWSE: '🇹🇼', TAIWAN: '🇹🇼',
      UK_LSE: '🇬🇧', LSE: '🇬🇧', FTSE: '🇬🇧', UK: '🇬🇧',
      GERMANY_DAX: '🇩🇪', DAX: '🇩🇪', GERMANY: '🇩🇪',
      FRANCE_CAC: '🇫🇷', CAC: '🇫🇷', FRANCE: '🇫🇷',
      SWISS_SIX: '🇨🇭', SIX: '🇨🇭', SWISS: '🇨🇭',
      EUROPE_STOXX: '🇪🇺', EUROPE: '🇪🇺', STOXX: '🇪🇺',
      VIETNAM_HOSE: '🇻🇳', HOSE: '🇻🇳', VIETNAM: '🇻🇳',
      AUSTRALIA_ASX: '🇦🇺', ASX: '🇦🇺', AUSTRALIA: '🇦🇺',
      BRAZIL_B3: '🇧🇷', B3: '🇧🇷', BRAZIL: '🇧🇷',
      SINGAPORE_SGX: '🇸🇬', SGX: '🇸🇬', SINGAPORE: '🇸🇬',
      CANADA_TSX: '🇨🇦', TSX: '🇨🇦', CANADA: '🇨🇦'
    }};

    let html = '';
    if (finalResults.length === 0) {{
      html = '<tr><td colspan="9" class="empty">시나리오 조건에 해당하는 종목 데이터가 없습니다.</td></tr>';
    }} else {{
      finalResults.forEach((r, idx) => {{
        const deltaColor = parseFloat(r.delta) > 0 ? 'var(--green)' : (parseFloat(r.delta) < 0 ? 'var(--red)' : 'var(--muted)');
        const badgeBg = parseFloat(r.delta) > 0 ? 'rgba(46, 160, 67, 0.2)' : (parseFloat(r.delta) < 0 ? 'rgba(244, 63, 94, 0.2)' : 'transparent');
        const flag = mktFlags[r.mkt] || '';

        // Make clickable link based on market
        let symLink = r.sym;
        const cleanCode = r.sym.split('.')[0];
        if (['KOSPI', 'KOSDAQ'].includes(r.mkt)) {{
          symLink = '<a href="https://m.stock.naver.com/domestic/stock/' + cleanCode + '/total" target="_blank" rel="noopener noreferrer" class="stock-link">' + r.sym + '</a>';
        }} else {{
          symLink = '<a href="https://finance.yahoo.com/quote/' + r.sym + '" target="_blank" rel="noopener noreferrer" class="stock-link">' + r.sym + '</a>';
        }}

        html += '<tr>' +
          '<td style="text-align:center; font-weight:bold;">#' + (idx + 1) + '</td>' +
          '<td>' + flag + ' ' + r.mkt + '</td>' +
          '<td>' + symLink + '</td>' +
          '<td style="font-weight:600; color:var(--text);">' + r.name + '</td>' +
          '<td><span class="badge" style="background:var(--surface2); border-color:var(--border); color:var(--text);">' + r.sec + '</span></td>' +
          '<td>' + r.base + '</td>' +
          '<td style="font-weight:bold; color:var(--blue);">' + r.sim + '</td>' +
          '<td><span style="background:' + badgeBg + '; color:' + deltaColor + '; padding:2px 6px; border-radius:4px; font-weight:bold;">' + r.delta + '</span></td>' +
          '<td style="font-size:0.85rem; color:var(--muted);">' + r.rationale + '</td>' +
        '</tr>';
      }});
    }}

    document.getElementById('tbody-scenario-sim').innerHTML = html;
  }};

  window.applyPresetScenario = function(type) {{
    if (!document.getElementById('scen-semi')) return;
    resetScenarioSliders();
    if (type === 'semicon_boom') {{
      document.getElementById('scen-semi').value = 0.8;
      document.getElementById('scen-staples').value = -0.2;
      document.getElementById('scen-fx').value = 5.0;
    }} else if (type === 'stagflation') {{
      document.getElementById('scen-energy').value = 0.7;
      document.getElementById('scen-fin').value = 0.5;
      document.getElementById('scen-semi').value = -0.3;
      document.getElementById('scen-staples').value = -0.5;
      document.getElementById('scen-fx').value = 8.0;
      document.getElementById('scen-wti').value = 20;
      document.getElementById('scen-rate').value = 4.8;
      document.getElementById('scen-vix').value = 25;
    }}
    updateScenarioSim();
  }};

  window.resetScenarioSliders = function() {{
    if (!document.getElementById('scen-semi')) return;
    ['scen-semi', 'scen-auto', 'scen-energy', 'scen-fin', 'scen-staples', 'scen-fx', 'scen-wti', 'scen-vix'].forEach(id => {{
      const el = document.getElementById(id);
      if (el) el.value = 0;
    }});
    const rateEl = document.getElementById('scen-rate');
    if (rateEl) rateEl.value = 4.0;
    updateScenarioSim();
  }};

  // Close search dropdown on click outside
  document.addEventListener('click', function(e) {{
    const searchWrap = document.querySelector('.search-bar-wrap');
    const dropdown = document.getElementById('search-autocomplete-dropdown');
    if (dropdown && (!searchWrap || !searchWrap.contains(e.target))) {{
      dropdown.style.display = 'none';
    }}
  }});

  // Initial trigger
  // Initialize UX State
  const savedTheme = localStorage.getItem('quant_theme') || localStorage.getItem('app_theme') || localStorage.getItem('theme') || 'dark';
  switchTheme(savedTheme);

  // Deep link support for strategy panels (e.g. #panel-regression)
  if (window.location.hash) {{
    const rawHash = window.location.hash.substring(1);
    const targetStrat = rawHash.replace(/^panel-/, '').replace(/^strat-card-/, '');
    setTimeout(() => {{
      switchTabById(targetStrat);
      const targetEl = document.getElementById(rawHash) || document.getElementById('panel-' + targetStrat) || document.getElementById('strat-card-' + targetStrat);
      if (targetEl) {{
        targetEl.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
      }}
    }}, 150);
  }}
  const savedDensity = localStorage.getItem('table_density') || 'comfortable';
  if (savedDensity === 'compact') setTableDensity('compact');

  const savedViewMode = localStorage.getItem('stock_view_mode');
  if (savedViewMode) {{
    setViewMode(savedViewMode);
  }} else if (window.innerWidth <= 768) {{
    setViewMode('card');
  }}
  
  updateLiveMarketStatus();
  setInterval(updateLiveMarketStatus, 30000);

  updateScenarioSim();
  initSortableTables();
  initDrawerTouchSwipe();

  // Global Keyboard Shortcuts
  window.addEventListener('keydown', function(e) {{
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {{
      e.preventDefault();
      const input = document.getElementById('stock-search-input');
      if (input) {{ input.focus(); input.select(); }}
    }} else if (e.key === '/' && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') {{
      e.preventDefault();
      const input = document.getElementById('stock-search-input');
      if (input) {{ input.focus(); input.select(); }}
    }} else if (e.key === 'Escape') {{
      const shortcutsModal = document.getElementById('shortcuts-modal-overlay');
      const isShortcutsOpen = shortcutsModal && shortcutsModal.style.display === 'flex';
      const drawer = document.getElementById('stock-drawer');
      const isDrawerOpen = drawer && (drawer.style.right === '0px' || drawer.classList.contains('drawer-open-mobile') || drawer.style.bottom === '0px');
      const hubSheet = document.getElementById('strategy-hub-sheet');
      const isHubOpen = hubSheet && hubSheet.style.bottom === '0px';

      if (isShortcutsOpen) {{
        toggleShortcutsModal();
      }} else if (isDrawerOpen) {{
        closeStockDrawer();
      }} else if (isHubOpen) {{
        closeStrategyHub();
      }} else {{
        const dropdown = document.getElementById('search-autocomplete-dropdown');
        if (dropdown) dropdown.style.display = 'none';
        const input = document.getElementById('stock-search-input');
        if (input && input.value) clearSearchInput();
      }}
    }} else if ((e.key === '?' || (e.key === '/' && e.shiftKey)) && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') {{
      e.preventDefault();
      toggleShortcutsModal();
    }} else if ((e.key === 't' || e.key === 'T') && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') {{
      e.preventDefault();
      const currentTheme = document.documentElement.getAttribute('data-theme') || 'dark';
      const nextTheme = currentTheme === 'dark' ? 'terminal' : (currentTheme === 'terminal' ? 'light' : 'dark');
      switchTheme(nextTheme);
    }} else if ((e.key === 'd' || e.key === 'D') && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') {{
      e.preventDefault();
      const isCompact = document.body.classList.contains('table-compact') || document.documentElement.classList.contains('table-compact');
      setTableDensity(isCompact ? 'comfortable' : 'compact');
    }} else if (e.key === 'ArrowLeft') {{
      const drawer = document.getElementById('stock-drawer');
      const isDrawerOpen = drawer && (drawer.style.right === '0px' || drawer.classList.contains('drawer-open-mobile') || drawer.style.bottom === '0px');
      if (isDrawerOpen) {{
        navigateDrawerStock(-1);
      }}
    }} else if (e.key === 'ArrowRight') {{
      const drawer = document.getElementById('stock-drawer');
      const isDrawerOpen = drawer && (drawer.style.right === '0px' || drawer.classList.contains('drawer-open-mobile') || drawer.style.bottom === '0px');
      if (isDrawerOpen) {{
        navigateDrawerStock(1);
      }}
    }}
  }});

  initFontScale();
  initColumnPresets();
  updateWatchlistUI();

  // Autocomplete keyboard navigation
  const searchInput = document.getElementById('stock-search-input');
  const searchDropdown = document.getElementById('search-autocomplete-dropdown');
  if (searchInput && searchDropdown) {{
    searchInput.addEventListener('keydown', function(e) {{
      const items = searchDropdown.querySelectorAll('.search-result-item');
      if (!items || items.length === 0) return;
      if (e.key === 'ArrowDown') {{
        e.preventDefault();
        selectedAutocompleteIndex = (selectedAutocompleteIndex + 1) % items.length;
        items.forEach((it, i) => it.classList.toggle('selected', i === selectedAutocompleteIndex));
        items[selectedAutocompleteIndex].scrollIntoView({{ block: 'nearest' }});
      }} else if (e.key === 'ArrowUp') {{
        e.preventDefault();
        selectedAutocompleteIndex = (selectedAutocompleteIndex - 1 + items.length) % items.length;
        items.forEach((it, i) => it.classList.toggle('selected', i === selectedAutocompleteIndex));
        items[selectedAutocompleteIndex].scrollIntoView({{ block: 'nearest' }});
      }} else if (e.key === 'Enter') {{
        if (selectedAutocompleteIndex >= 0 && items[selectedAutocompleteIndex]) {{
          e.preventDefault();
          items[selectedAutocompleteIndex].click();
          searchDropdown.style.display = 'none';
        }}
      }}
    }});
  }}

  // Back to Top Button Visibility
  const backToTopBtn = document.getElementById('btn-back-to-top');
  window.addEventListener('scroll', function() {{
    if (backToTopBtn) {{
      backToTopBtn.style.display = window.scrollY > 350 ? 'flex' : 'none';
    }}
  }});
}});

let currentDrawerIndex = -1;
let drawerRadarChartInstance = null;

function switchTheme(theme) {{
  document.documentElement.setAttribute('data-theme', theme);
  try {{
    localStorage.setItem('quant_theme', theme);
    localStorage.setItem('app_theme', theme);
    localStorage.setItem('theme', theme);
  }} catch(e) {{}}
  const metaTheme = document.getElementById('meta-theme-color');
  if (metaTheme) {{
    metaTheme.setAttribute('content', theme === 'light' ? '#ffffff' : (theme === 'terminal' ? '#0d1117' : '#131b26'));
  }}
  document.querySelectorAll('.theme-btn').forEach(btn => {{
    btn.classList.toggle('active', btn.id === `theme-${{theme}}`);
  }});
  if (typeof updateChartsTheme === 'function') {{
    updateChartsTheme();
  }}
}}

function updateLiveMarketStatus() {{
  const now = new Date();
  const utc = now.getTime() + (now.getTimezoneOffset() * 60000);
  const kst = new Date(utc + (3600000 * 9));
  const kstDay = kst.getDay();
  const kstHour = kst.getHours();
  const kstMin = kst.getMinutes();
  const kstTime = kstHour * 60 + kstMin;

  const krxPulse = document.getElementById('krx-pulse');
  const krxText = document.getElementById('krx-status-text');

  if (krxPulse && krxText) {{
    if (kstDay >= 1 && kstDay <= 5) {{
      if (kstTime >= 540 && kstTime < 930) {{
        krxPulse.className = 'pulse-dot open';
        krxText.textContent = '개장 중 (Open)';
      }} else if (kstTime >= 510 && kstTime < 540) {{
        krxPulse.className = 'pulse-dot pre';
        krxText.textContent = '장전 호가 (Pre-Mkt)';
      }} else {{
        krxPulse.className = 'pulse-dot closed';
        krxText.textContent = '장마감 (Closed)';
      }}
    }} else {{
      krxPulse.className = 'pulse-dot closed';
      krxText.textContent = '주말 휴장 (Closed)';
    }}
  }}

  const isDST = (function(d) {{
    const jan = new Date(d.getFullYear(), 0, 1).getTimezoneOffset();
    const jul = new Date(d.getFullYear(), 6, 1).getTimezoneOffset();
    return Math.max(jan, jul) !== d.getTimezoneOffset();
  }})(now);
  const estOffset = isDST ? -4 : -5;
  const est = new Date(utc + (3600000 * estOffset));
  const estDay = est.getDay();
  const estHour = est.getHours();
  const estMin = est.getMinutes();
  const estTime = estHour * 60 + estMin;

  const usPulse = document.getElementById('us-pulse');
  const usText = document.getElementById('us-status-text');

  if (usPulse && usText) {{
    if (estDay >= 1 && estDay <= 5) {{
      if (estTime >= 570 && estTime < 960) {{
        usPulse.className = 'pulse-dot open';
        usText.textContent = '정규장 (Open)';
      }} else if (estTime >= 240 && estTime < 570) {{
        usPulse.className = 'pulse-dot pre';
        usText.textContent = 'Pre-Market';
      }} else if (estTime >= 960 && estTime < 1200) {{
        usPulse.className = 'pulse-dot pre';
        usText.textContent = 'After-Hours';
      }} else {{
        usPulse.className = 'pulse-dot closed';
        usText.textContent = '장마감 (Closed)';
      }}
    }} else {{
      usPulse.className = 'pulse-dot closed';
      usText.textContent = '주말 휴장 (Closed)';
    }}
  }}
}}

function setTableDensity(mode) {{
  if (mode === 'compact') {{
    document.body.classList.add('table-compact');
  }} else {{
    document.body.classList.remove('table-compact');
  }}
  localStorage.setItem('table_density', mode);
  document.getElementById('btn-density-compact')?.classList.toggle('active', mode === 'compact');
  document.getElementById('btn-density-comfortable')?.classList.toggle('active', mode !== 'compact');
  showToast(`테이블이 ${{mode === 'compact' ? '컴팩트' : '표준'}} 모드로 변경되었습니다.`, '📐');
}}

function showToast(msg, icon = 'ℹ️') {{
  const container = document.getElementById('toast-container');
  if (!container) return;
  const toast = document.createElement('div');
  toast.className = 'toast';
  toast.innerHTML = `<span>${{icon}}</span> <span>${{msg}}</span>`;
  container.appendChild(toast);
  setTimeout(() => toast.classList.add('show'), 10);
  setTimeout(() => {{
    toast.classList.remove('show');
    setTimeout(() => toast.remove(), 300);
  }}, 2800);
}}

function copyCurrentStockCode() {{
  const metaElem = document.getElementById('drawer-stock-meta');
  if (!metaElem) return;
  const code = metaElem.textContent.split('•')[0].trim();
  navigator.clipboard.writeText(code).then(() => {{
    showToast(`종목코드 [${{code}}] 가 클립보드에 복사되었습니다.`, '📋');
  }}).catch(() => {{
    showToast(`종목코드: ${{code}}`, '📋');
  }});
}}

function copyStockSummary() {{
  const d = window.currentDrawerStockData;
  if (!d || !d.symbol) {{
    copyCurrentStockCode();
    return;
  }}
  let summary = `📊 [${{d.name || d.symbol}}] (${{d.symbol}} • ${{d.market}})\\n`;
  summary += `• 37대 앙상블 종합 스코어: ${{d.score}}\\n`;
  summary += `• 20D 예상 기대수익률: ${{d.expectedReturn}}\\n`;
  if (d.factors && Object.keys(d.factors).length > 0) {{
    const entries = Object.entries(d.factors).filter(([k, v]) => v !== null && v !== undefined && v !== 'None' && v !== '-' && !String(v).toLowerCase().includes('nan')).slice(0, 5);
    if (entries.length > 0) {{
      summary += `• 주요 팩터 점수:\\n`;
      entries.forEach(([k, v]) => {{
        summary += `  - ${{k}}: ${{v}}\\n`;
      }});
    }}
  }}
  summary += `• 출처: Quant Dashboard (https://kthur.github.io/stock/)`;

  if (navigator.clipboard && navigator.clipboard.writeText) {{
    navigator.clipboard.writeText(summary).then(() => {{
      showToast(`[${{d.name || d.symbol}}] 퀀트 요약이 복사되었습니다.`, '📊');
    }}).catch(() => {{
      showToast(`[${{d.name || d.symbol}}] 요약 복사 완료`, '📊');
    }});
  }} else {{
    showToast(`[${{d.name || d.symbol}}] 요약 복사 완료`, '📊');
  }}
}}

function toggleShortcutsModal() {{
  const modal = document.getElementById('shortcuts-modal-overlay');
  if (!modal) return;
  const isShown = modal.style.display === 'flex';
  modal.style.display = isShown ? 'none' : 'flex';
}}

function exportEnsembleTableToCSV() {{
  const activePanel = document.querySelector('#ensemble-panels .market-panel[style*="display: block"]') || document.querySelector('#ensemble-panels .market-panel:not([style*="display: none"])') || document.querySelector('#ensemble-panels .market-panel');
  if (!activePanel) {{
    showToast('내보낼 테이블이 없습니다.', '⚠️');
    return;
  }}
  const table = activePanel.querySelector('table');
  if (!table) return;

  const rows = Array.from(table.querySelectorAll('tr'));
  let csvContent = '\uFEFF';

  rows.forEach(row => {{
    if (row.classList.contains('search-empty-row')) return;
    const cells = Array.from(row.querySelectorAll('th, td'));
    const rowData = cells.map(c => {{
      let text = c.innerText.replace(/"/g, '""').trim();
      return `"${{text}}"`;
    }}).join(',');
    csvContent += rowData + String.fromCharCode(13, 10);
  }});

  const blob = new Blob([csvContent], {{ type: 'text/csv;charset=utf-8;' }});
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.setAttribute('href', url);
  link.setAttribute('download', `Quant_Ensemble_Report_${{new Date().toISOString().slice(0,10)}}.csv`);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  showToast('앙상블 테이블 CSV가 성공적으로 다운로드되었습니다.', '📥');
}}

// ── Watchlist / Bookmark Management ──
function getWatchlist() {{
  try {{
    return JSON.parse(localStorage.getItem('quant_watchlist') || '[]');
  }} catch(e) {{
    return [];
  }}
}}

function setWatchlist(list) {{
  try {{
    localStorage.setItem('quant_watchlist', JSON.stringify(list));
  }} catch(e) {{}}
  updateWatchlistUI();
}}

function toggleWatchlist(sym, event) {{
  if (event) {{
    event.stopPropagation();
    const btn = event.currentTarget || (event.target && event.target.closest('.btn-watchlist'));
    if (btn) {{
      btn.classList.add('star-pop');
      setTimeout(() => btn.classList.remove('star-pop'), 350);
    }}
  }}
  let list = getWatchlist();
  const idx = list.indexOf(sym);
  if (idx >= 0) {{
    list.splice(idx, 1);
    showToast(`[${{sym}}] 관심종목에서 해제되었습니다.`, '⭐');
  }} else {{
    list.push(sym);
    showToast(`[${{sym}}] 관심종목에 등록되었습니다.`, '⭐');
  }}
  setWatchlist(list);
  if (currentFilterState.quickFilter === 'watchlist') {{
    applyUnifiedFilters();
  }}
}}

function updateWatchlistUI() {{
  const list = getWatchlist();
  document.querySelectorAll('.btn-watchlist').forEach(btn => {{
    const sym = btn.getAttribute('data-sym');
    btn.classList.toggle('active', list.includes(sym));
  }});
  const countElem = document.getElementById('watchlist-count');
  if (countElem) countElem.textContent = list.length;
}}

// ── Font Scaling Management ──
function setFontScale(scale) {{
  document.documentElement.classList.remove('font-scale-small', 'font-scale-normal', 'font-scale-large');
  document.documentElement.classList.add(`font-scale-${{scale}}`);
  try {{
    localStorage.setItem('quant_font_scale', scale);
  }} catch(e) {{}}
  document.querySelectorAll('.font-scale-btn').forEach(btn => {{
    btn.classList.toggle('active', btn.id === `font-scale-${{scale}}`);
  }});
  showToast(`폰트 크기가 '${{scale === 'small' ? '작게 (88%)' : (scale === 'large' ? '크게 (115%)' : '보통 (100%)')}}' 로 변경되었습니다.`, '🔍');
}}

function initFontScale() {{
  const saved = localStorage.getItem('quant_font_scale') || 'normal';
  document.documentElement.classList.add(`font-scale-${{saved}}`);
  document.querySelectorAll('.font-scale-btn').forEach(btn => {{
    btn.classList.toggle('active', btn.id === `font-scale-${{saved}}`);
  }});
}}

// ── Column Presets Filter ──
function setColumnPreset(preset, btn) {{
  document.body.classList.remove('preset-ai', 'preset-mom', 'preset-val', 'preset-flow', 'preset-macro');
  if (preset !== 'all') {{
    document.body.classList.add(`preset-${{preset}}`);
  }}
  document.querySelectorAll('.col-preset-btn').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  try {{
    localStorage.setItem('quant_col_preset', preset);
  }} catch(e) {{}}
  showToast(`컬럼 필터: '${{btn ? btn.innerText : preset}}' 컬럼만 표시합니다.`, '📊');
}}

function initColumnPresets() {{
  const saved = localStorage.getItem('quant_col_preset') || 'all';
  if (saved !== 'all') {{
    document.body.classList.add(`preset-${{saved}}`);
  }}
  const targetBtn = document.getElementById(`col-preset-${{saved}}`);
  if (targetBtn) {{
    document.querySelectorAll('.col-preset-btn').forEach(b => b.classList.remove('active'));
    targetBtn.classList.add('active');
  }}
}}

// ── Table Sort Reset ──
function resetTableSort() {{
  document.querySelectorAll('#ensemble-panels table').forEach(table => {{
    const tbody = table.querySelector('tbody');
    if (!tbody) return;
    const rows = Array.from(tbody.querySelectorAll('tr:not(.search-empty-row)'));
    rows.sort((a, b) => {{
      const idxA = parseInt(a.getAttribute('data-initial-order') || '0', 10);
      const idxB = parseInt(b.getAttribute('data-initial-order') || '0', 10);
      return idxA - idxB;
    }});
    rows.forEach(r => tbody.appendChild(r));
    table.removeAttribute('data-sort-col');
    table.removeAttribute('data-sort-order');
    table.querySelectorAll('thead th').forEach(th => {{
      th.classList.remove('sorted-active');
      th.innerText = th.innerText.replace(/ [▲▼↕]/g, '') + ' ↕';
      th.style.color = '';
    }});
  }});
  document.querySelectorAll('.stock-cards-wrap').forEach(wrap => {{
    const cards = Array.from(wrap.querySelectorAll('.stock-card'));
    cards.sort((a, b) => {{
      const idxA = parseInt(a.getAttribute('data-initial-order') || '0', 10);
      const idxB = parseInt(b.getAttribute('data-initial-order') || '0', 10);
      return idxA - idxB;
    }});
    cards.forEach(c => wrap.appendChild(c));
  }});
  showToast('테이블 및 카드 정렬이 원래 앙상블 순위로 초기화되었습니다.', '🔄');
}}

// ── Unified Multi-Criteria Filter State ──
let currentFilterState = {{
  query: '',
  quickFilter: 'all'
}};

let selectedAutocompleteIndex = -1;

function applyQuickFilter(filterType, btn) {{
  document.querySelectorAll('.quick-filter-chips .chip-btn').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  currentFilterState.quickFilter = filterType;
  applyUnifiedFilters();
  showToast(`'${{btn ? btn.innerText : filterType}}' 필터가 적용되었습니다.`, '⚡');
}}

function applyUnifiedFilters() {{
  const query = currentFilterState.query.toLowerCase().trim();
  const qf = currentFilterState.quickFilter;
  const watchlist = getWatchlist();
  
  let totalMatches = 0;

  document.querySelectorAll('#ensemble-panels table tbody').forEach(tbody => {{
    const parentPanel = tbody.closest('.market-panel');
    const isPanelHidden = parentPanel && parentPanel.style.display === 'none';
    const rows = Array.from(tbody.querySelectorAll('tr:not(.search-empty-row)'));
    let panelMatches = 0;
    
    rows.forEach((row, idx) => {{
      if (row.querySelector('.empty')) return;
      const sym = row.getAttribute('data-symbol') || '';
      const initialRank = parseInt(row.getAttribute('data-initial-rank') || `${{idx + 1}}`, 10);
      const rowText = row.innerText.toLowerCase();
      
      // 1. Text Search Match
      let textMatch = !query || rowText.includes(query) || sym.toLowerCase().includes(query);
      
      // 2. Quick Filter Match
      let qfMatch = true;
      if (qf === 'top10') {{
        qfMatch = initialRank <= 10;
      }} else if (qf === 'surge') {{
        const surgeCell = row.children[6]?.innerText || '0';
        const surgeProb = parseFloat(surgeCell.replace('%', '')) || 0;
        const scoreCell = row.querySelector('.score')?.innerText || '0';
        const scoreVal = parseFloat(scoreCell.replace('%', '')) || 0;
        qfMatch = (surgeProb >= 30.0 || scoreVal >= 75.0);
      }} else if (qf === 'rim') {{
        const rimCell = row.children[13]?.innerText || '0';
        qfMatch = rimCell.includes('+') || parseFloat(rimCell.replace('%', '')) > 20.0;
      }} else if (qf === 'vcp') {{
        const vcpCell = row.children[8]?.innerText || '';
        qfMatch = vcpCell.includes('OK') || vcpCell.includes('1') || vcpCell.includes('돌파');
      }} else if (qf === 'positive') {{
        const retText = row.querySelector('.pos, .neg')?.innerText || '0';
        const retVal = parseFloat(retText.replace(/[%+▲▼ ]/g, '')) || 0;
        qfMatch = retVal > 0 || retText.includes('+') || retText.includes('▲');
      }} else if (qf === 'watchlist') {{
        qfMatch = watchlist.includes(sym);
      }}
      
      const show = textMatch && qfMatch;
      row.style.display = show ? '' : 'none';
      if (show) {{
        panelMatches++;
        if (!isPanelHidden) {{
          totalMatches++;
        }}
      }}
    }});
    
    let emptyRow = tbody.querySelector('.search-empty-row');
    if (panelMatches === 0 && rows.length > 0 && !rows[0].querySelector('.empty')) {{
      if (!emptyRow) {{
        emptyRow = document.createElement('tr');
        emptyRow.className = 'search-empty-row';
        emptyRow.innerHTML = '<td colspan="100" class="empty" style="padding:20px; color:var(--muted); font-size:12px;">🔍 일치하는 종목이 없습니다.</td>';
        tbody.appendChild(emptyRow);
      }}
      emptyRow.style.display = '';
    }} else if (emptyRow) {{
      emptyRow.style.display = 'none';
    }}
  }});

  // Filter stock cards
  document.querySelectorAll('.stock-cards-wrap').forEach(wrap => {{
    const cards = Array.from(wrap.querySelectorAll('.stock-card'));
    let panelCardMatches = 0;
    cards.forEach(card => {{
      const sym = card.getAttribute('data-symbol') || '';
      const initialRank = parseInt(card.getAttribute('data-initial-rank') || '999', 10);
      const cardText = card.innerText.toLowerCase();
      let textMatch = !query || cardText.includes(query) || sym.toLowerCase().includes(query);
      let qfMatch = true;
      if (qf === 'top10') {{
        qfMatch = initialRank <= 10;
      }} else if (qf === 'surge') {{
        const surgeCell = card.getAttribute('data-surge') || '0';
        const surgeProb = parseFloat(surgeCell.replace('%', '')) || 0;
        const scoreVal = parseFloat(card.getAttribute('data-score') || '0') || 0;
        qfMatch = (surgeProb >= 30.0 || scoreVal >= 75.0);
      }} else if (qf === 'rim') {{
        const rimCell = card.getAttribute('data-rim') || '0';
        qfMatch = rimCell.includes('+') || parseFloat(rimCell.replace('%', '')) > 20.0;
      }} else if (qf === 'vcp') {{
        const vcpCell = card.getAttribute('data-vcp') || '';
        qfMatch = vcpCell.includes('OK') || vcpCell.includes('1') || vcpCell.includes('돌파');
      }} else if (qf === 'positive') {{
        const retText = card.getAttribute('data-ret') || '';
        const retVal = parseFloat(retText.replace(/[%+▲▼ ]/g, '')) || 0;
        qfMatch = retVal > 0 || retText.includes('+') || retText.includes('▲');
      }} else if (qf === 'watchlist') {{
        qfMatch = watchlist.includes(sym);
      }}

      const show = textMatch && qfMatch;
      card.style.display = show ? '' : 'none';
      if (show) panelCardMatches++;
    }});

    // Empty state handling for cards
    let emptyCard = wrap.querySelector('.search-empty-card');
    if (panelCardMatches === 0 && cards.length > 0) {{
      if (!emptyCard) {{
        emptyCard = document.createElement('div');
        emptyCard.className = 'search-empty-card';
        emptyCard.style.cssText = 'grid-column: 1 / -1; padding: 28px 16px; text-align: center; color: var(--muted); font-size: 13px; background: var(--surface2); border: 1px dashed var(--border); border-radius: 8px; margin: 8px 0;';
        emptyCard.innerHTML = '🔍 일치하는 종목이 없습니다. 다른 검색어나 필터를 선택해 주세요.';
        wrap.appendChild(emptyCard);
      }}
      emptyCard.style.display = '';
    }} else if (emptyCard) {{
      emptyCard.style.display = 'none';
    }}
  }});

  const status = document.getElementById('search-status');
  if (status) {{
    if (query || qf !== 'all') {{
      status.textContent = `🎯 ${{totalMatches}}개 종목 표시 중`;
    }} else {{
      status.textContent = '';
    }}
  }}
}}

function clearSearchInput() {{
  const input = document.getElementById('stock-search-input');
  if (!input) return;
  input.value = '';
  currentFilterState.query = '';
  const clearBtn = document.getElementById('search-clear-btn');
  if (clearBtn) clearBtn.style.display = 'none';
  const dropdown = document.getElementById('search-autocomplete-dropdown');
  if (dropdown) {{ dropdown.style.display = 'none'; dropdown.innerHTML = ''; }}
  applyUnifiedFilters();
  input.focus();
}}

function filterStockTables() {{
  const input = document.getElementById('stock-search-input');
  const dropdown = document.getElementById('search-autocomplete-dropdown');
  const clearBtn = document.getElementById('search-clear-btn');
  if (!input) return;
  const query = (input.value || '').toLowerCase().trim();
  currentFilterState.query = query;
  if (clearBtn) clearBtn.style.display = query ? 'block' : 'none';

  selectedAutocompleteIndex = -1;
  applyUnifiedFilters();

  // Universal Autocomplete Dropdown Search
  let universeMatchesCount = 0;
  if (typeof allStocksUniverse !== 'undefined' && allStocksUniverse.length > 0 && query) {{
    const allMatches = allStocksUniverse.filter(item => 
      item.sym.toLowerCase().includes(query) || item.name.toLowerCase().includes(query)
    );
    universeMatchesCount = allMatches.length;

    if (dropdown) {{
      if (universeMatchesCount > 0) {{
        let dropHtml = '';
        allMatches.slice(0, 15).forEach((item, idx) => {{
          const retDisp = item.ret.startsWith('+') ? `▲ ${{item.ret}}` : (item.ret.startsWith('-') ? `▼ ${{item.ret}}` : item.ret);
          const cleanName = item.name.replace(/'/g, "\'").replace(/"/g, '&quot;');
          const drawerCall = `openStockDrawer('${{item.sym}}', '${{cleanName}}', '${{item.mkt}}', '${{item.score}}', '${{retDisp}}', '${{item.factors}}', ${{idx}})`;
          dropHtml += `
            <div class="search-result-item" data-idx="${{idx}}" onclick="${{drawerCall}}">
              <div style="display:flex; align-items:center;">
                <span class="search-res-sym">${{item.sym}}</span>
                <span class="search-res-name">${{item.name}}</span>
                <span class="search-res-badge" style="margin-left:8px;">${{item.mkt}}</span>
              </div>
              <div style="display:flex; align-items:center; gap:12px;">
                <span style="font-size:12px; color:var(--blue); font-weight:700;">앙상블 ${{item.score}}</span>
                <span style="font-size:12px; color:var(--accent); font-weight:600;">상세 분석 ›</span>
              </div>
            </div>`;
        }});
        dropdown.innerHTML = dropHtml;
        dropdown.style.display = 'block';
      }} else {{
        dropdown.innerHTML = '<div style="padding:14px; color:var(--muted); font-size:12px; text-align:center;">🔍 검색된 유니버스 종목이 없습니다.</div>';
        dropdown.style.display = 'block';
      }}
    }}
  }} else if (dropdown) {{
    dropdown.style.display = 'none';
    dropdown.innerHTML = '';
  }}

  const status = document.getElementById('search-status');
  if (status) {{
    status.textContent = query ? (universeMatchesCount > 0 ? `🔍 ${{universeMatchesCount}}개 항목 일치` : '🔍 일치하는 종목 없음') : '';
  }}
}}

function initSortableTables() {{
  document.querySelectorAll('table').forEach(table => {{
    const headers = table.querySelectorAll('thead th');
    headers.forEach((header, colIdx) => {{
      header.style.cursor = 'pointer';
      header.addEventListener('click', () => sortTable(table, colIdx));
    }});
  }});
}}

function sortTable(table, colIdx) {{
  const tbody = table.querySelector('tbody');
  if (!tbody) return;
  const rows = Array.from(tbody.querySelectorAll('tr:not(.search-empty-row)'));
  if (rows.length === 0 || rows[0].querySelector('.empty')) return;
  
  let asc = table.getAttribute('data-sort-col') == colIdx && table.getAttribute('data-sort-order') === 'asc';
  
  rows.sort((a, b) => {{
    let cellA = a.children[colIdx] ? a.children[colIdx].innerText.trim() : '';
    let cellB = b.children[colIdx] ? b.children[colIdx].innerText.trim() : '';
    
    let numA = parseFloat(cellA.replace(/[^0-9.-]/g, ''));
    let numB = parseFloat(cellB.replace(/[^0-9.-]/g, ''));
    
    if (!isNaN(numA) && !isNaN(numB)) {{
      return asc ? numA - numB : numB - numA;
    }}
    return asc ? cellA.localeCompare(cellB) : cellB.localeCompare(cellA);
  }});
  
  table.setAttribute('data-sort-col', colIdx);
  table.setAttribute('data-sort-order', asc ? 'desc' : 'asc');
  
  table.querySelectorAll('thead th').forEach((th, i) => {{
    let baseText = th.innerText.replace(/ [▲▼↕]/g, '');
    if (i === colIdx) {{
      th.innerText = baseText + (asc ? ' ▲' : ' ▼');
      th.classList.add('sorted-active');
      th.style.color = 'var(--accent)';
    }} else {{
      th.innerText = baseText + ' ↕';
      th.classList.remove('sorted-active');
      th.style.color = 'var(--muted)';
    }}
  }});

  rows.forEach(r => tbody.appendChild(r));
  const marketPanel = table.closest('.market-panel');
  if (marketPanel) {{
    const cardsWrap = marketPanel.querySelector('.stock-cards-wrap');
    if (cardsWrap) {{
      rows.forEach(r => {{
        const sym = r.getAttribute('data-symbol');
        const card = cardsWrap.querySelector(`.stock-card[data-symbol="${{sym}}"]`);
        if (card) cardsWrap.appendChild(card);
      }});
    }}
  }}
}}

function renderDrawerRadarChart(factors) {{
  const canvas = document.getElementById('drawerRadarChart');
  if (!canvas || typeof Chart === 'undefined') return;

  const parseVal = (k) => {{
    const v = factors[k];
    if (v === null || v === undefined) return 50;
    let s = String(v).trim();
    if (s.toLowerCase().includes('nan') || s === 'None' || s === '-' || s === '' || s === 'N/A') return 50;
    let num = parseFloat(s.replace(/[^0-9.-]/g, ''));
    if (isNaN(num)) return 50;
    if (num > 0 && num <= 1.0 && !s.includes('%')) {{
      num = num * 100;
    }}
    return Math.min(100, Math.max(0, num));
  }};

  // Full 37-Strategy Mapping across 5 Alpha Dimensions
  const aiKeys = ['1. XGBoost 회귀', '2. Surge 분류기', '5. VCP ML', '6. Strict LSTM'];
  const aiScore = aiKeys.reduce((acc, k) => acc + parseVal(k), 0) / aiKeys.length;

  const momKeys = [
    '3. Lead-Lag', '4. VCP 패턴 (Rule)', '8. Sector Rotation', '11. MQ Factor', 
    '14. Short-Term Reversal', '27. Trend Efficiency', '34. Range Expansion', 
    '35. Dual Correction', '37. Overnight Gap'
  ];
  const momScore = momKeys.reduce((acc, k) => acc + parseVal(k), 0) / momKeys.length;

  const valKeys = [
    '9. RIM Valuation', '10. Event-Driven', '15. ARM Factor', 
    '24. Accruals Quality', '26. Value-Up Yield', '31. Tone Drift'
  ];
  const valScore = valKeys.reduce((acc, k) => acc + parseVal(k), 0) / valKeys.length;

  const flowKeys = [
    '13. Order Flow', '18. Inst & Foreign Sector', '23. Microstructure', 
    '25. Short Squeeze', '28. Gamma Squeeze', '29. Insider Buying', 
    '30. Darkpool & HFT', '36. Index Rebalance'
  ];
  const flowScore = flowKeys.reduce((acc, k) => acc + parseVal(k), 0) / flowKeys.length;

  const macroKeys = [
    '7. Stat-Arb', '12. Options IV Skew', '16. CARD Factor', '17. LATR Factor', 
    '19. Supply Chain', '20. NLP Sentiment', '21. Factor Neutralized', 
    '22. Vol Targeting', '32. Cross-Asset Spillover', '33. Supply Chain GNN'
  ];
  const macroScore = macroKeys.reduce((acc, k) => acc + parseVal(k), 0) / macroKeys.length;

  if (drawerRadarChartInstance) {{
    drawerRadarChartInstance.destroy();
  }}

  const _rc = (typeof getChartThemeColors === 'function') ? getChartThemeColors() : {{ text: '#e2e8f0', grid: 'rgba(255, 255, 255, 0.1)', angleLines: 'rgba(255, 255, 255, 0.15)' }};
  drawerRadarChartInstance = new Chart(canvas, {{
    type: 'radar',
    data: {{
      labels: ['AI/ML 예측 (4)', '모멘텀/추세 (9)', '밸류/퀄리티 (6)', '수급/스마트 (8)', '매크로/GNN (10)'],
      datasets: [{{
        label: '37대 알파 레이더',
        data: [aiScore.toFixed(1), momScore.toFixed(1), valScore.toFixed(1), flowScore.toFixed(1), macroScore.toFixed(1)],
        backgroundColor: 'rgba(56, 189, 248, 0.25)',
        borderColor: '#38bdf8',
        borderWidth: 2,
        pointBackgroundColor: '#38bdf8',
        pointBorderColor: '#fff',
        pointRadius: 3
      }}]
    }},
    options: {{
      responsive: true,
      maintainAspectRatio: false,
      scales: {{
        r: {{
          min: 0,
          max: 100,
          ticks: {{ display: false, stepSize: 25 }},
          grid: {{ color: _rc.grid }},
          angleLines: {{ color: _rc.angleLines }},
          pointLabels: {{
            color: _rc.text,
            font: {{ size: 11, weight: '600' }}
          }}
        }}
      }},
      plugins: {{
        legend: {{ display: false }}
      }}
    }}
  }});
}}

function navigateDrawerStock(direction) {{
  if (typeof allStocksUniverse === 'undefined' || allStocksUniverse.length === 0) return;
  if (currentDrawerIndex === -1) currentDrawerIndex = 0;
  
  currentDrawerIndex += direction;
  if (currentDrawerIndex < 0) currentDrawerIndex = allStocksUniverse.length - 1;
  if (currentDrawerIndex >= allStocksUniverse.length) currentDrawerIndex = 0;

  const item = allStocksUniverse[currentDrawerIndex];
  if (item) {{
    const retDisp = item.ret.startsWith('+') ? `▲ ${{item.ret}}` : (item.ret.startsWith('-') ? `▼ ${{item.ret}}` : item.ret);
    openStockDrawer(item.sym, item.name, item.mkt, item.score, retDisp, item.factors, currentDrawerIndex);
  }}
}}

function openStockDrawer(symbol, name, market, score, expectedReturn, factorObjStr, stockIndex = -1) {{
  const drawer = document.getElementById('stock-drawer');
  const overlay = document.getElementById('stock-drawer-overlay');
  if (!drawer || !overlay) return;
  
  if (typeof allStocksUniverse !== 'undefined' && allStocksUniverse.length > 0) {{
    const foundIdx = allStocksUniverse.findIndex(s => s.sym === symbol);
    if (foundIdx !== -1) {{
      currentDrawerIndex = foundIdx;
    }} else if (stockIndex !== -1) {{
      currentDrawerIndex = stockIndex;
    }}
  }} else if (stockIndex !== -1) {{
    currentDrawerIndex = stockIndex;
  }}

  document.getElementById('drawer-stock-name').textContent = name || symbol;
  document.getElementById('drawer-stock-meta').textContent = `${{symbol}} • ${{market}}`;
  
  const scoreDisp = (!score || score.toLowerCase().includes('nan') || score === 'None') ? 'N/A' : score;
  const returnDisp = (!expectedReturn || expectedReturn.toLowerCase().includes('nan') || expectedReturn === 'None') ? 'N/A' : expectedReturn;

  document.getElementById('drawer-score').textContent = scoreDisp;
  document.getElementById('drawer-return').textContent = returnDisp;
  
  const naverLink = document.getElementById('drawer-naver-link');
  const yahooLink = document.getElementById('drawer-yahoo-link');
  const tvLink = document.getElementById('drawer-tv-link');
  const cleanCode = symbol.split('.')[0];

  if (naverLink) {{
    if (market === 'KOSPI' || market === 'KOSDAQ') {{
      naverLink.href = `https://m.stock.naver.com/domestic/stock/${{cleanCode}}/total`;
      naverLink.style.display = 'inline-block';
    }} else {{
      naverLink.style.display = 'none';
    }}
  }}
  if (yahooLink) {{
    yahooLink.href = `https://finance.yahoo.com/quote/${{symbol}}`;
  }}
  if (tvLink) {{
    tvLink.href = `https://www.tradingview.com/symbols/${{cleanCode}}/`;
  }}
  
  const factorsContainer = document.getElementById('drawer-factors-grid');
  let parsedFactors = {{}};
  if (factorsContainer) {{
    if (factorObjStr) {{
      try {{
        parsedFactors = JSON.parse(decodeURIComponent(factorObjStr));
      }} catch(e) {{}}
    }}
    if ((!parsedFactors || Object.keys(parsedFactors).length === 0) && typeof allStocksUniverse !== 'undefined') {{
      const itm = allStocksUniverse.find(s => s.sym === symbol);
      if (itm && itm.factors) {{
        try {{
          parsedFactors = JSON.parse(decodeURIComponent(itm.factors));
        }} catch(e) {{}}
      }}
    }}
    if (Array.isArray(parsedFactors)) {{
      const CANONICAL_37_NAMES = [
        "1. XGBoost 회귀", "2. Surge 분류기", "3. Lead-Lag", "4. VCP 패턴 (Rule)", "5. VCP ML",
        "6. Strict LSTM", "7. Stat-Arb", "8. Sector Rotation", "9. RIM Valuation", "10. Event-Driven",
        "11. MQ Factor", "12. Options IV Skew", "13. Order Flow", "14. Short-Term Reversal", "15. ARM Factor",
        "16. CARD Factor", "17. LATR Factor", "18. Inst & Foreign Sector", "19. Supply Chain", "20. NLP Sentiment",
        "21. Factor Neutralized", "22. Vol Targeting", "23. Microstructure", "24. Accruals Quality", "25. Short Squeeze",
        "26. Value-Up Yield", "27. Trend Efficiency", "28. Gamma Squeeze", "29. Insider Buying", "30. Darkpool & HFT",
        "31. Tone Drift", "32. Cross-Asset Spillover", "33. Supply Chain GNN", "34. Range Expansion", "35. Dual Correction",
        "36. Index Rebalance", "37. Overnight Gap"
      ];
      const obj = {{}};
      CANONICAL_37_NAMES.forEach((name, idx) => {{
        obj[name] = parsedFactors[idx];
      }});
      parsedFactors = obj;
    }}
    try {{
      if (parsedFactors && Object.keys(parsedFactors).length > 0) {{
        let html = '';
        for (const [key, rawVal] of Object.entries(parsedFactors)) {{
          let valStr = (rawVal === null || rawVal === undefined) ? 'N/A' : String(rawVal).trim();
          let isNaNVal = valStr.toLowerCase().includes('nan') || valStr === 'None' || valStr === '-' || valStr === '' || valStr === 'N/A';
          
          let numVal = parseFloat(valStr) || 0;
          let barW = isNaNVal ? 0 : Math.min(100, Math.max(0, numVal));
          let badgeHtml = isNaNVal
            ? '<span class="badge-na">N/A</span>'
            : `<span style="color:${{numVal >= 70 ? '#2ea043' : (numVal >= 40 ? '#58a6ff' : '#8b949e')}}; font-weight:700;">${{valStr}}</span>`;
          
          let cat = 'macro';
          if (key.startsWith('1.') || key.startsWith('2.') || key.startsWith('5.') || key.startsWith('6.')) cat = 'ai';
          else if (key.startsWith('3.') || key.startsWith('4.') || key.startsWith('8.') || key.startsWith('11.') || key.startsWith('14.') || key.startsWith('27.') || key.startsWith('34.') || key.startsWith('35.') || key.startsWith('37.')) cat = 'mom';
          else if (key.startsWith('9.') || key.startsWith('10.') || key.startsWith('15.') || key.startsWith('24.') || key.startsWith('26.') || key.startsWith('31.')) cat = 'val';
          else if (key.startsWith('13.') || key.startsWith('18.') || key.startsWith('23.') || key.startsWith('25.') || key.startsWith('28.') || key.startsWith('29.') || key.startsWith('30.') || key.startsWith('36.')) cat = 'flow';

          html += `
            <div class="drawer-factor-item" data-factor-cat="${{cat}}" style="background:var(--surface2); padding:8px 12px; border-radius:6px; border:1px solid var(--border);">
              <div style="display:flex; justify-content:space-between; font-size:12px; margin-bottom:4px;">
                <span style="color:var(--text); font-weight:600;">${{key}}</span>
                ${{badgeHtml}}
              </div>
              <div style="height:4px; background:var(--border); border-radius:2px; overflow:hidden;">
                <div style="height:100%; width:${{barW}}%; background:${{numVal >= 70 ? '#2ea043' : (numVal >= 40 ? '#58a6ff' : '#8b949e')}}; border-radius:2px;"></div>
              </div>
            </div>`;
        }}
        factorsContainer.innerHTML = html;
      }}
    }} catch(e) {{
      factorsContainer.innerHTML = '<div style="color:var(--muted); font-size:12px;">팩터 상세 정보 없음</div>';
    }}
  }}
  
  window.currentDrawerStockData = {{
    symbol: symbol,
    name: name || symbol,
    market: market,
    score: scoreDisp,
    expectedReturn: returnDisp,
    factors: parsedFactors
  }};

  renderDrawerRadarChart(parsedFactors);

  if (window._drawerAnimTimer) {{ clearTimeout(window._drawerAnimTimer); window._drawerAnimTimer = null; }}
  if (window._drawerCloseTimer) {{ clearTimeout(window._drawerCloseTimer); window._drawerCloseTimer = null; }}
  const isMobile = window.innerWidth <= 768;
  document.body.style.overflow = 'hidden';
  overlay.style.display = 'block';
  drawer.style.visibility = 'visible';
  window._drawerAnimTimer = setTimeout(() => {{
    if (isMobile) {{
      drawer.classList.add('drawer-open-mobile');
      drawer.style.bottom = '0px';
      drawer.style.right = '0px';
    }} else {{
      drawer.style.right = '0px';
      drawer.style.bottom = '0px';
    }}
    overlay.style.opacity = '1';
  }}, 10);
}}

function filterDrawerFactors(cat, btn) {{
  document.querySelectorAll('.drawer-factor-tabs .drawer-factor-tab').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  
  let visibleCount = 0;
  document.querySelectorAll('#drawer-factors-grid .drawer-factor-item').forEach(item => {{
    const itemCat = item.getAttribute('data-factor-cat');
    const show = (cat === 'all' || itemCat === cat);
    item.style.display = show ? 'block' : 'none';
    if (show) visibleCount++;
  }});
  const countBadge = document.getElementById('drawer-factor-count-badge');
  if (countBadge) {{
    countBadge.textContent = cat === 'all' ? '37개 전수' : `${{visibleCount}}개 표시`;
  }}
}}

function closeStockDrawer() {{
  if (window._drawerAnimTimer) {{ clearTimeout(window._drawerAnimTimer); window._drawerAnimTimer = null; }}
  if (window._drawerCloseTimer) {{ clearTimeout(window._drawerCloseTimer); window._drawerCloseTimer = null; }}
  const drawer = document.getElementById('stock-drawer');
  const overlay = document.getElementById('stock-drawer-overlay');
  if (drawer) {{
    drawer.style.transform = '';
    drawer.style.right = '-520px';
    drawer.style.bottom = '-100%';
    drawer.classList.remove('drawer-open-mobile');
    drawer.classList.remove('open');
    window._drawerCloseTimer = setTimeout(() => {{
      if (drawer.style.right === '-520px' && !drawer.classList.contains('drawer-open-mobile')) {{
        drawer.style.visibility = 'hidden';
      }}
    }}, 320);
  }}
  if (overlay) {{
    overlay.style.opacity = '0';
    setTimeout(() => {{ overlay.style.display = 'none'; }}, 300);
  }}
  document.body.style.overflow = '';
}}

function initDrawerTouchSwipe() {{
  const drawer = document.getElementById('stock-drawer');
  if (!drawer) return;
  let startX = 0;
  let startY = 0;
  let currentX = 0;
  let currentY = 0;
  let isDragging = false;
  
  drawer.addEventListener('touchstart', function(e) {{
    if (e.touches.length !== 1) return;
    startX = e.touches[0].clientX;
    startY = e.touches[0].clientY;
    currentX = startX;
    currentY = startY;
    isDragging = (drawer.scrollTop <= 5);
  }}, {{ passive: true }});
  
  drawer.addEventListener('touchmove', function(e) {{
    if (!isDragging) return;
    currentX = e.touches[0].clientX;
    currentY = e.touches[0].clientY;
    const isMobile = window.innerWidth <= 768;
    if (isMobile) {{
      const diffY = currentY - startY;
      const diffX = Math.abs(currentX - startX);
      if (diffY > 0 && diffY > diffX && drawer.scrollTop <= 0) {{
        drawer.style.transform = `translateY(${{Math.min(diffY, 260)}}px)`;
        drawer.style.transition = 'none';
      }}
    }}
  }}, {{ passive: true }});
  
  drawer.addEventListener('touchend', function() {{
    const isMobile = window.innerWidth <= 768;
    drawer.style.transition = 'transform 0.25s cubic-bezier(0.16, 1, 0.3, 1), bottom 0.35s cubic-bezier(0.16, 1, 0.3, 1)';
    
    if (isMobile) {{
      const diffY = currentY - startY;
      const diffX = currentX - startX;
      if (diffY > 70 && drawer.scrollTop <= 10) {{
        drawer.style.transform = 'translateY(100%)';
        setTimeout(() => {{
          drawer.style.transform = '';
          closeStockDrawer();
        }}, 220);
      }} else {{
        drawer.style.transform = '';
        if (startY < 220 && Math.abs(diffX) > 65 && Math.abs(diffY) < 45) {{
          if (diffX < -65) navigateDrawerStock(1);
          else if (diffX > 65) navigateDrawerStock(-1);
        }}
      }}
    }} else {{
      const diffX = currentX - startX;
      if (diffX > 75) {{
        closeStockDrawer();
      }}
    }}
    isDragging = false;
  }});
}}

function switchMobileNav(tabId) {{
  document.querySelectorAll('.mobile-bottom-nav .mobile-nav-item').forEach(item => {{
    item.classList.toggle('active', item.id === `mob-nav-${{tabId}}`);
  }});

  if (tabId === 'ensemble' || tabId === 'portfolio' || tabId === 'backtest' || tabId === 'regime') {{
    const path = window.location.pathname.toLowerCase();
    const isIndex = path.endsWith('index.html') || path === '/' || path.endsWith('/') || (!path.includes('.html'));
    const target = document.querySelector('.main-system-tabs') || document.querySelector('.search-bar-wrap');
    if (!target && !isIndex) {{
      window.location.href = `index.html#panel-${{tabId}}`;
      return;
    }}
    switchTabById(tabId);
    if (target) {{
      target.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
    }}
  }}
}}

function updateMobileNavState(tabId) {{
  const mobItem = document.getElementById(`mob-nav-${{tabId}}`);
  if (mobItem) {{
    document.querySelectorAll('.mobile-bottom-nav .mobile-nav-item').forEach(item => {{
      item.classList.remove('active');
    }});
    mobItem.classList.add('active');
  }}
}}

function openStrategyHub() {{
  const overlay = document.getElementById('strategy-hub-overlay');
  const sheet = document.getElementById('strategy-hub-sheet');
  if (!overlay || !sheet) return;
  overlay.style.display = 'block';
  setTimeout(() => {{
    overlay.style.opacity = '1';
    sheet.style.bottom = '0px';
  }}, 10);
  document.body.style.overflow = 'hidden';
}}

function closeStrategyHub() {{
  const overlay = document.getElementById('strategy-hub-overlay');
  const sheet = document.getElementById('strategy-hub-sheet');
  if (sheet) sheet.style.bottom = '-100%';
  if (overlay) {{
    overlay.style.opacity = '0';
    setTimeout(() => {{ overlay.style.display = 'none'; }}, 300);
  }}
  document.body.style.overflow = '';
}}

function selectStrategyFromHub(stratId) {{
  closeStrategyHub();
  switchTabById(stratId);
  const row2 = document.querySelector('.row2-wrapper');
  if (row2) {{
    setTimeout(() => {{
      row2.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
    }}, 150);
  }}
}}
</script>

"""
