/* ==========================================================================
   Dashboard View Renderer (KPI Cards + SVG Interactive Charts)
   ========================================================================== */

let dashState = { period: 'all_time' };

const DASH_PERIODS = [
  ['today', 'Today'],
  ['last_7_days', 'Last 7 Days'],
  ['last_30_days', 'Last 30 Days'],
  ['current_month', 'Current Month'],
  ['all_time', 'All Time']
];

function setDashboardPeriod(period) {
  dashState.period = period;
  renderDashboardView();
}

async function renderDashboardView() {
  const container = document.getElementById('view-content');
  container.innerHTML = `<div style="padding: 20px; text-align: center;"><i class="fa-solid fa-spinner fa-spin fa-2x"></i> Loading Financial Dashboard...</div>`;

  const res = await apiRequest(`/api/reports/dashboard?period=${dashState.period}`);
  if (!res) return;

  const kpis = res.kpis;
  const charts = res.charts;

  container.innerHTML = `
    <!-- Page Title & Date Filter Bar -->
    <div class="page-header">
      <div>
        <h1 class="page-title">Financial Reconciliation Overview</h1>
        <p class="page-subtitle">Real-time settlement visibility, exception tracking, and matching performance</p>
      </div>
      <div class="filter-group">
        <select class="select-control" id="dash-date-filter" onchange="setDashboardPeriod(this.value)" title="Records created in this period">
          ${DASH_PERIODS.map(([v, label]) => `<option value="${v}" ${dashState.period === v ? 'selected' : ''}>${label}</option>`).join('')}
        </select>
        <button class="btn btn-secondary" onclick="renderDashboardView()"><i class="fa-solid fa-arrows-rotate"></i> Refresh</button>
      </div>
    </div>

    ${kpis.total_transactions === 0 && dashState.period === 'all_time' ? `
    <div class="callout callout-info" style="margin-bottom: 0;">
      <h4><i class="fa-solid fa-rocket"></i> Get started: no transactions have been imported yet</h4>
      <ol style="font-size: 13px; margin: 6px 0 12px 18px; line-height: 1.7;">
        <li>Import your <strong>bank statement</strong> (CSV or JSON) as the Bank Statement Feed source.</li>
        <li>Import your <strong>ledger / ERP export</strong> for the same period as the ERP General Ledger source.</li>
        <li>Open <strong>Reconciliation</strong>, pick the two sources and run it. Differences become exceptions you can work here.</li>
      </ol>
      <button class="btn btn-primary" onclick="navigateTo('ingestion')"><i class="fa-solid fa-file-arrow-up"></i> Go to Data Ingestion</button>
    </div>` : ''}

    <!-- 9 Enterprise KPI Cards -->
    <div class="kpi-grid">
      <div class="kpi-card kpi-info">
        <div class="kpi-header">
          <span>Total Volume</span>
          <i class="fa-solid fa-receipt"></i>
        </div>
        <div class="kpi-value">${kpis.total_transactions.toLocaleString('en-IN')}</div>
        <div class="kpi-subtext">Value: ${formatMoney(kpis.total_transaction_value)}</div>
      </div>

      <div class="kpi-card kpi-success">
        <div class="kpi-header">
          <span>Reconciled</span>
          <i class="fa-solid fa-circle-check"></i>
        </div>
        <div class="kpi-value">${kpis.matched_transactions.toLocaleString('en-IN')}</div>
        <div class="kpi-subtext">Success Rate: <strong style="color: var(--success);">${kpis.reconciliation_rate}%</strong></div>
      </div>

      <div class="kpi-card kpi-danger">
        <div class="kpi-header">
          <span>Unmatched</span>
          <i class="fa-solid fa-circle-xmark"></i>
        </div>
        <div class="kpi-value">${kpis.unmatched_transactions.toLocaleString('en-IN')}</div>
        <div class="kpi-subtext">No counterpart found · ${kpis.with_differences_transactions.toLocaleString('en-IN')} paired with differences</div>
      </div>

      <div class="kpi-card kpi-warning">
        <div class="kpi-header">
          <span>Total Exceptions</span>
          <i class="fa-solid fa-triangle-exclamation"></i>
        </div>
        <div class="kpi-value">${kpis.total_exceptions}</div>
        <div class="kpi-subtext">Open: ${kpis.open_exceptions} | Resolved: ${kpis.resolved_exceptions}</div>
      </div>

      <div class="kpi-card kpi-danger">
        <div class="kpi-header">
          <span>Critical Exceptions</span>
          <i class="fa-solid fa-fire-flame-curved"></i>
        </div>
        <div class="kpi-value" style="color: var(--danger);">${kpis.critical_exceptions}</div>
        <div class="kpi-subtext">Requires immediate manager sign-off</div>
      </div>
    </div>

    <!-- Interactive SVG Charts Grid -->
    <div class="charts-grid">
      
      <!-- Chart 1: Reconciliation Status Donut Chart -->
      <div class="chart-card">
        <div class="chart-title"><i class="fa-solid fa-chart-pie" style="color: var(--primary);"></i> Reconciliation Status Breakdown</div>
        <div class="chart-container" id="svg-donut-container"></div>
      </div>

      <!-- Chart 2: Exception Ageing Stacked Bar Chart -->
      <div class="chart-card">
        <div class="chart-title"><i class="fa-solid fa-clock" style="color: var(--warning);"></i> Exception Ageing Buckets (Days)</div>
        <div class="chart-container" id="svg-ageing-container"></div>
      </div>

      <!-- Chart 3: Exception Priority Distribution -->
      <div class="chart-card">
        <div class="chart-title"><i class="fa-solid fa-layer-group" style="color: var(--danger);"></i> Open Exceptions by Priority</div>
        <div class="chart-container" id="svg-priority-container"></div>
      </div>

      <!-- Chart 4: Exceptions by Assigned Owner -->
      <div class="chart-card">
        <div class="chart-title"><i class="fa-solid fa-user-gear" style="color: var(--info);"></i> Workload Distribution by Owner</div>
        <div class="chart-container" id="svg-owner-container"></div>
      </div>

    </div>
  `;

  // Draw Charts
  drawDonutChart(charts.reconciliation_status);
  // Older buckets read as more urgent: green -> blue -> amber -> orange -> red
  drawBarChart('svg-ageing-container', charts.ageing_buckets, 'bucket', 'count',
    () => null, ['var(--success)', 'var(--info)', 'var(--warning)', 'var(--orange)', 'var(--danger)', 'var(--danger)']);
  drawBarChart('svg-priority-container', charts.priority_breakdown, 'priority', 'count',
    label => PRIORITY_COLORS[label], ['var(--text-dim)']);
  drawHorizontalBarChart('svg-owner-container', charts.owner_breakdown);
  
  // Update sidebar exception badge
  refreshOpenExceptionBadge();
}

// Colours carry meaning, so they are keyed by label rather than by position
const STATUS_COLORS = {
  'Matched': 'var(--success)',
  'Manual Match': 'var(--info)',
  'Amount Mismatch': 'var(--warning)',
  'Date Mismatch': 'var(--orange)',
  'Missing in Source A': 'var(--danger)',
  'Missing in Source B': 'var(--violet)',
  'Split Match': 'var(--info)',
  'Direction Mismatch': '#b0306b',
  'Duplicate': 'var(--text-muted)',
  'Possible Duplicate': 'var(--text-dim)'
};
const PRIORITY_COLORS = {
  'Critical': 'var(--danger)',
  'High': 'var(--orange)',
  'Medium': 'var(--warning)',
  'Low': 'var(--info)'
};
const FALLBACK_COLORS = ['var(--info)', 'var(--violet)', 'var(--text-dim)'];

// Donut Chart Generator
function drawDonutChart(data) {
  const container = document.getElementById('svg-donut-container');
  if (!data || data.length === 0) {
    container.innerHTML = `<span style="color: var(--text-dim);">No data available</span>`;
    return;
  }

  const total = data.reduce((sum, d) => sum + d.count, 0) || 1;
  let currentAngle = -90; // start at 12 o'clock

  let slices = '';
  let legendHtml = '<div style="display: flex; flex-direction: column; gap: 8px; margin-left: 20px;">';

  data.forEach((d, idx) => {
    const color = STATUS_COLORS[d.match_status] || FALLBACK_COLORS[idx % FALLBACK_COLORS.length];
    const percentage = (d.count / total) * 100;
    const angle = (d.count / total) * 360;

    if (percentage >= 99.9) {
      slices += `<circle cx="100" cy="100" r="70" style="fill: ${color}" />`;
    } else {
      const effAngle = Math.min(angle, 359.99);
      const x1 = 100 + 70 * Math.cos(Math.PI * currentAngle / 180);
      const y1 = 100 + 70 * Math.sin(Math.PI * currentAngle / 180);

      const endAngle = currentAngle + effAngle;
      const x2 = 100 + 70 * Math.cos(Math.PI * endAngle / 180);
      const y2 = 100 + 70 * Math.sin(Math.PI * endAngle / 180);

      const largeArc = effAngle > 180 ? 1 : 0;
      const pathData = `M 100 100 L ${x1} ${y1} A 70 70 0 ${largeArc} 1 ${x2} ${y2} Z`;

      slices += `<path d="${pathData}" style="fill: ${color}; stroke: var(--bg-card); stroke-width: 2;"></path>`;
      currentAngle = endAngle;
    }
    legendHtml += `
      <div style="display: flex; align-items: center; gap: 8px; font-size: 12px;">
        <span style="width: 10px; height: 10px; background: ${color}; border-radius: 3px; flex-shrink: 0;"></span>
        <span style="color: var(--text-muted);">${d.match_status}:</span>
        <strong style="color: var(--text-main);">${d.count} (${percentage.toFixed(1)}%)</strong>
      </div>
    `;
  });

  legendHtml += '</div>';

  container.innerHTML = `
    <div style="display: flex; align-items: center; justify-content: center; width: 100%;">
      <svg width="180" height="180" viewBox="0 0 200 200">
        ${slices}
        <circle cx="100" cy="100" r="46" style="fill: var(--bg-card)" />
        <text x="100" y="98" text-anchor="middle" style="fill: var(--text-main); font-size: 22px; font-weight: 650;">${total}</text>
        <text x="100" y="116" text-anchor="middle" style="fill: var(--text-dim); font-size: 10px;">pairs</text>
      </svg>
      ${legendHtml}
    </div>
  `;
}

// Vertical Bar Chart Generator
function drawBarChart(elementId, data, labelKey, valueKey, colorFor, fallbackColors) {
  const container = document.getElementById(elementId);
  if (!data || data.length === 0) {
    container.innerHTML = `<span style="color: var(--text-dim);">No data available</span>`;
    return;
  }

  const maxVal = Math.max(...data.map(d => d[valueKey])) || 1;

  // Plot area has a fixed height so bar heights (in %) resolve; labels sit underneath on a baseline
  let barsHtml = `<div style="display: flex; flex-direction: column; width: 100%; height: 210px;">
    <div style="flex: 1; display: flex; align-items: flex-end; justify-content: space-around; border-bottom: 1px solid var(--border-color);">`;
  let labelsHtml = `<div style="display: flex; justify-content: space-around; padding-top: 8px;">`;

  data.forEach((d, idx) => {
    const val = d[valueKey];
    const heightPercent = val > 0 ? Math.max(4, (val / maxVal) * 85) : 0;
    const color = colorFor(d[labelKey]) || fallbackColors[idx % fallbackColors.length];

    barsHtml += `
      <div style="flex: 1; height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: flex-end; gap: 6px;">
        <span style="font-size: 12px; font-weight: 600; color: var(--text-main);">${val}</span>
        <div title="${d[labelKey]}: ${val}" style="width: 36px; height: ${heightPercent}%; background: ${color}; border-radius: 5px 5px 0 0; transition: height 0.3s ease;"></div>
      </div>
    `;
    labelsHtml += `<span style="flex: 1; font-size: 11.5px; color: var(--text-muted); text-align: center; white-space: nowrap;">${d[labelKey]}</span>`;
  });

  barsHtml += `</div>${labelsHtml}</div></div>`;
  container.innerHTML = barsHtml;
}

// Horizontal Bar Chart Generator
function drawHorizontalBarChart(elementId, data) {
  const container = document.getElementById(elementId);
  if (!data || data.length === 0) {
    container.innerHTML = `<span style="color: var(--text-dim);">No data available</span>`;
    return;
  }

  const maxVal = Math.max(...data.map(d => d.count)) || 1;
  let rowsHtml = `<div style="display: flex; flex-direction: column; gap: 12px; width: 100%;">`;

  data.forEach(d => {
    const widthPercent = (d.count / maxVal) * 100;
    rowsHtml += `
      <div style="display: flex; flex-direction: column; gap: 4px;">
        <div style="display: flex; justify-content: space-between; font-size: 12px;">
          <span style="color: var(--text-main); font-weight: 600;">${d.owner_name}</span>
          <span style="color: var(--text-muted); font-weight: 600;">${d.count} exceptions</span>
        </div>
        <div style="width: 100%; background: var(--bg-input); height: 8px; border-radius: 4px; overflow: hidden;">
          <div style="width: ${widthPercent}%; background: var(--primary); height: 100%; border-radius: 4px;"></div>
        </div>
      </div>
    `;
  });

  rowsHtml += `</div>`;
  container.innerHTML = rowsHtml;
}
