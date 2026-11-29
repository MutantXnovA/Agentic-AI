/* ==========================================================================
   Reconciliation View Renderer (Run Engine & Manual Solver)
   ========================================================================== */

async function renderReconciliationView() {
  const container = document.getElementById('view-content');

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">Reconciliation Execution Engine</h1>
        <p class="page-subtitle">Multi-pass rule execution engine comparing one system's records against another's</p>
      </div>
    </div>

    <!-- Run controls: which two systems to compare -->
    <div class="filter-bar">
      <div class="filter-group">
        <label class="filter-label" for="recon-source-a" style="margin: 0;">Source A</label>
        <select class="select-control" id="recon-source-a" style="min-width: 230px;"><option>Loading...</option></select>
      </div>
      <i class="fa-solid fa-arrow-right-arrow-left" style="color: var(--text-dim);"></i>
      <div class="filter-group">
        <label class="filter-label" for="recon-source-b" style="margin: 0;">Source B</label>
        <select class="select-control" id="recon-source-b" style="min-width: 230px;"><option>Loading...</option></select>
      </div>
      <span id="recon-pending-info" style="font-size: 12.5px; color: var(--text-muted);"></span>
      <button class="btn btn-primary" id="btn-run-recon" style="margin-left: auto;" onclick="triggerReconciliationRun()"><i class="fa-solid fa-play"></i> Run Reconciliation</button>
    </div>

    <!-- Active Rules Pipeline Card -->
    <div class="table-card" style="padding: 20px; margin-bottom: 20px; flex-shrink: 0;">
      <h3 style="margin-bottom: 12px; font-size: 15px;"><i class="fa-solid fa-sliders" style="color: var(--primary);"></i> Active Rule Execution Pipeline</h3>
      <div id="recon-rules-pipeline" style="display: flex; gap: 12px; overflow-x: auto; padding-bottom: 8px;">
        <div style="color: var(--text-dim); padding: 12px;"><i class="fa-solid fa-spinner fa-spin"></i> Loading active rules...</div>
      </div>
    </div>

    <!-- Reconciliation Results Table -->
    <div class="table-card">
      <div class="table-header-tools">
        <h3>Reconciliation Pairings & Execution History</h3>
        <button class="btn btn-secondary" onclick="openManualMatchModal()"><i class="fa-solid fa-code-merge"></i> Manual Match Solver</button>
      </div>

      <div class="table-wrapper">
        <table class="data-table">
          <thead>
            <tr>
              <th>Pair ID</th>
              <th>Source A Txn</th>
              <th>Source B Txn</th>
              <th>Rule Applied</th>
              <th>Match Score</th>
              <th>Amount Diff</th>
              <th>Date Diff</th>
              <th>Status</th>
              <th>Exception</th>
            </tr>
          </thead>
          <tbody id="recon-results-body">
            <tr><td colspan="9" style="text-align: center; padding: 24px;"><i class="fa-solid fa-spinner fa-spin"></i> Loading Results...</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  `;

  loadReconSources();
  loadReconRulesPipeline();
  loadReconciliationResults();
}

let reconSources = [];

async function loadReconSources() {
  const [targets, pending] = await Promise.all([
    apiRequest('/api/ingestion/sources'),
    apiRequest('/api/transactions?matched=0&limit=1')
  ]);
  if (!targets) return;
  reconSources = targets.sources;
  const withData = reconSources.filter(s => s.transaction_count > 0);
  const pick = (idx) => (withData[idx] || reconSources[idx] || {}).id;
  const options = sel => reconSources.map(s => `<option value="${s.id}" ${s.id === sel ? 'selected' : ''}>${escapeHtml(s.name)} (${s.transaction_count} txns)</option>`).join('');
  const a = document.getElementById('recon-source-a');
  const b = document.getElementById('recon-source-b');
  if (!a || !b) return;
  a.innerHTML = options(pick(0));
  b.innerHTML = options(pick(1));

  const info = document.getElementById('recon-pending-info');
  const pendingCount = pending ? pending.pagination.total : 0;
  info.textContent = pendingCount ? `${pendingCount} unmatched transactions waiting` : 'No unmatched transactions. Import files in Data Ingestion.';
}

const RECON_RULE_FIELD_LABELS = {
  external_txn_id: 'Txn ID',
  ref_number: 'Reference',
  amount: 'Amount',
  currency: 'Currency',
  txn_date: 'Date',
  counterparty: 'Counterparty'
};

function describeReconRule(rule) {
  const fields = Array.isArray(rule.match_fields) ? rule.match_fields : [];
  const parts = fields.map(f => {
    const label = RECON_RULE_FIELD_LABELS[f] || f;
    if (f === 'amount' && rule.amount_tolerance > 0) return `${label} ±${rule.amount_tolerance}`;
    if (f === 'txn_date' && rule.date_tolerance_days > 0) return `${label} ±${rule.date_tolerance_days}d`;
    if ((f === 'counterparty' || f === 'ref_number') && rule.fuzzy_threshold < 100) return `${label} ≥${rule.fuzzy_threshold}%`;
    return label;
  });
  return parts.join(' + ') || 'No match fields';
}

function reconPipelineCard(title, body, color) {
  return `
    <div style="background: var(--bg-subtle); border: 1px solid var(--border-color); border-top: 2px solid ${color}; padding: 12px 14px; border-radius: 8px; min-width: 220px; flex: 1;">
      <div style="font-size: 13px; font-weight: 600; color: var(--text-main);">${title}</div>
      <p style="font-size: 12px; color: var(--text-muted); margin-top: 4px;">${body}</p>
    </div>`;
}

async function loadReconRulesPipeline() {
  const res = await apiRequest('/api/rules');
  const el = document.getElementById('recon-rules-pipeline');
  if (!el) return;
  if (!res) {
    el.innerHTML = `<div style="color: var(--text-dim); padding: 12px;">Could not load rules.</div>`;
    return;
  }

  const active = res.rules.filter(r => r.is_active);
  const cards = active.map((r, i) => reconPipelineCard(`Pass ${i + 1}: ${r.rule_name}`, describeReconRule(r), 'var(--primary)'));
  cards.push(reconPipelineCard(`Pass ${active.length + 1}: Auto Exception`, 'Unmatched Pool -> Exceptions', 'var(--warning)'));
  el.innerHTML = cards.join('');
}

async function loadReconciliationResults() {
  const res = await apiRequest('/api/reconciliation/results');
  if (!res) return;

  const tbody = document.getElementById('recon-results-body');
  if (!tbody) return;
  if (res.results.length === 0) {
    tbody.innerHTML = `<tr><td colspan="9" style="text-align: center; color: var(--text-dim); padding: 24px;">No reconciliation results yet. Import a file from each side in <a href="#" onclick="navigateTo('ingestion'); return false;">Data Ingestion</a>, then click Run Reconciliation.</td></tr>`;
    return;
  }

  tbody.innerHTML = res.results.map(r => {
    const badge = statusBadgeClass(r.match_status);

    return `
      <tr>
        <td>#${r.id}</td>
        <td><span style="color: var(--primary); font-family: var(--font-mono);">${r.source_a_ext_id || '—'}</span></td>
        <td>${r.source_b_ext_id ? `<span style="color: var(--primary); font-family: var(--font-mono);">${r.source_b_ext_id}</span>` : '<span style="color: var(--text-dim);">—</span>'}</td>
        <td style="white-space: normal; max-width: 320px;">${r.rule_name ? escapeHtml(r.rule_name) : `<span style="color: var(--text-dim);">${escapeHtml(r.notes || (r.match_status.startsWith('Missing') ? 'No counterpart found' : 'Manual'))}</span>`}</td>
        <td><span style="font-weight: 600; color: ${r.match_score >= 95 ? 'var(--success)' : r.match_score > 0 ? 'var(--warning)' : 'var(--text-dim)'};">${r.match_score}%</span></td>
        <td>${formatMoney(r.amount_diff, r.source_a_curr)}</td>
        <td>${r.date_diff_days}d</td>
        <td><span class="badge ${badge}">${r.match_status}</span></td>
        <td>${r.exception_code ? `<span class="badge badge-critical badge-code">${r.exception_code}</span>` : '-'}</td>
      </tr>
    `;
  }).join('');
}

async function triggerReconciliationRun() {
  const a = parseInt(document.getElementById('recon-source-a').value);
  const b = parseInt(document.getElementById('recon-source-b').value);
  if (!a || !b || a === b) {
    showToast('Choose two different systems to compare.', 'error');
    return;
  }
  const btn = document.getElementById('btn-run-recon');
  btn.disabled = true;
  btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Running...';

  const res = await apiRequest('/api/reconciliation/run', 'POST', { source_a_id: a, source_b_id: b });
  btn.disabled = false;
  btn.innerHTML = '<i class="fa-solid fa-play"></i> Run Reconciliation';
  if (!res) return;

  const s = res.summary;
  showToast(`Run ${s.run_code}: ${s.matched_count} matched, ${s.partial_count} with differences, ${s.unmatched_count} unmatched, ${s.exceptions_created} new exceptions`, 'success');
  renderReconciliationView();
  refreshOpenExceptionBadge();
}

function txnOptionLabel(t) {
  return `${t.external_txn_id} · ${t.txn_date.substring(0, 10)} · ${formatMoney(t.amount, t.currency)}${t.counterparty ? ' · ' + t.counterparty : ''}`;
}

// Pair two unmatched transactions by hand. preselectA/B are transaction ids (optional).
async function openManualMatchModal(preselectA = null, preselectB = null) {
  openModal('Manual Transaction Match', '<div style="text-align: center; padding: 20px;"><i class="fa-solid fa-spinner fa-spin"></i> Loading unmatched transactions...</div>');
  const res = await apiRequest('/api/transactions?matched=0&limit=200&sort_by=txn_date&sort_order=DESC');
  if (!res) return;

  const txns = res.transactions;
  if (txns.length < 2) {
    openModal('Manual Transaction Match', '<p style="color: var(--text-muted);">There need to be at least two unmatched transactions from different systems to match by hand.</p>');
    return;
  }
  const bySource = {};
  txns.forEach(t => { (bySource[t.source_name || 'Unknown source'] ||= []).push(t); });
  const grouped = sel => Object.entries(bySource).map(([src, list]) => `
    <optgroup label="${escapeHtml(src)}">
      ${list.map(t => `<option value="${t.id}" ${t.id === sel ? 'selected' : ''}>${escapeHtml(txnOptionLabel(t))}</option>`).join('')}
    </optgroup>`).join('');

  const html = `
    <p style="color: var(--text-muted); margin-bottom: 16px;">Pair two unmatched transactions from different systems that the rules could not match. Any open exceptions on them are resolved with your reason.</p>
    <div style="display: flex; flex-direction: column; gap: 12px;">
      <div>
        <label class="filter-label" for="manual-a-id">Transaction from Source A</label>
        <select class="select-control" id="manual-a-id" style="width: 100%;"><option value="">Choose a transaction...</option>${grouped(preselectA)}</select>
      </div>
      <div>
        <label class="filter-label" for="manual-b-id">Transaction from Source B</label>
        <select class="select-control" id="manual-b-id" style="width: 100%;"><option value="">Choose a transaction...</option>${grouped(preselectB)}</select>
      </div>
      <div>
        <label class="filter-label" for="manual-reason">Reason / justification *</label>
        <input type="text" class="input-control" id="manual-reason" placeholder="e.g. Verified with bank deposit slip" style="width: 100%;">
      </div>
    </div>
  `;

  const footer = `
    <button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
    <button class="btn btn-primary" onclick="submitManualMatch()"><i class="fa-solid fa-check"></i> Confirm Manual Match</button>
  `;

  openModal('Manual Transaction Match', html, footer);
}

async function submitManualMatch() {
  const aId = document.getElementById('manual-a-id').value;
  const bId = document.getElementById('manual-b-id').value;
  const reason = document.getElementById('manual-reason').value.trim();

  if (!aId || !bId) {
    showToast('Choose a transaction for both sides.', 'error');
    return;
  }
  if (!reason) {
    showToast('Enter the reason for this manual match.', 'error');
    document.getElementById('manual-reason').focus();
    return;
  }

  const res = await apiRequest('/api/reconciliation/manual-match', 'POST', {
    source_a_id: parseInt(aId),
    source_b_id: parseInt(bId),
    reason: reason
  });

  if (res) {
    showToast('Transactions manually matched', 'success');
    closeModal();
    if (state.currentView === 'transactions') loadTransactionsData();
    else renderReconciliationView();
    refreshOpenExceptionBadge();
  }
}
