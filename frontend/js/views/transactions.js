/* ==========================================================================
   Transactions View Renderer (Advanced Table & Side-by-Side Split View Modal)
   ========================================================================== */

let txnState = { page: 1, limit: 15, search: '', status: '', source_id: '', totalPages: 1, selected: new Map() };

async function renderTransactionsView() {
  const container = document.getElementById('view-content');
  
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">Transaction Repository</h1>
        <p class="page-subtitle">Multi-source financial transaction master ledger with side-by-side reconciliation comparison</p>
      </div>
      <div style="display: flex; gap: 8px;">
        <button class="btn btn-secondary" id="btn-match-selected" onclick="matchSelectedTransactions()" disabled title="Select one unmatched transaction from each of two systems"><i class="fa-solid fa-code-merge"></i> Match Selected <span id="txn-selected-count"></span></button>
        <button class="btn btn-secondary" onclick="openAnomaliesModal()"><i class="fa-solid fa-wand-magic-sparkles" style="color: var(--primary);"></i> AI Anomaly Detector</button>
        <button class="btn btn-secondary" onclick="exportTransactionsCSV()"><i class="fa-solid fa-download"></i> Export CSV</button>
      </div>
    </div>

    <!-- Filters Bar -->
    <div class="filter-bar">
      <div class="filter-group">
        <span class="filter-label">Search:</span>
        <input type="text" class="input-control" id="txn-search-input" placeholder="Search ID, Ref, Amount..." value="${escapeHtml(txnState.search)}" onkeydown="if (event.key === 'Enter') applyTxnFilters()">
      </div>

      <div class="filter-group">
        <span class="filter-label">Status:</span>
        <select class="select-control" id="txn-status-filter">
          <option value="">All Statuses</option>
          <option value="Matched" ${txnState.status === 'Matched' ? 'selected' : ''}>Matched</option>
          <option value="Unmatched" ${txnState.status === 'Unmatched' ? 'selected' : ''}>Unmatched</option>
          <option value="Amount Mismatch" ${txnState.status === 'Amount Mismatch' ? 'selected' : ''}>Amount Mismatch</option>
          <option value="Date Mismatch" ${txnState.status === 'Date Mismatch' ? 'selected' : ''}>Date Mismatch</option>
          <option value="Manual Match" ${txnState.status === 'Manual Match' ? 'selected' : ''}>Manual Match</option>
          <option value="Split Match" ${txnState.status === 'Split Match' ? 'selected' : ''}>Split Match</option>
          <option value="Direction Mismatch" ${txnState.status === 'Direction Mismatch' ? 'selected' : ''}>Debit/Credit Mismatch</option>
          <option value="Duplicate" ${txnState.status === 'Duplicate' ? 'selected' : ''}>Duplicate</option>
          <option value="Possible Duplicate" ${txnState.status === 'Possible Duplicate' ? 'selected' : ''}>Possible Duplicate</option>
          <option value="Pending" ${txnState.status === 'Pending' ? 'selected' : ''}>Pending (not yet reconciled)</option>
        </select>
      </div>

      <div class="filter-group">
        <span class="filter-label">Source:</span>
        <select class="select-control" id="txn-source-filter"><option value="">All Sources</option></select>
      </div>

      <button class="btn btn-primary" onclick="applyTxnFilters()"><i class="fa-solid fa-filter"></i> Apply Filters</button>
    </div>

    <!-- Data Table Card -->
    <div class="table-card">
      <div class="table-wrapper">
        <table class="data-table">
          <thead>
            <tr>
              <th title="Select for manual match"><i class="fa-solid fa-link" style="color: var(--text-dim);"></i></th>
              <th>Transaction ID</th>
              <th>Date</th>
              <th>Reference Number</th>
              <th>Source</th>
              <th>Amount</th>
              <th>Currency</th>
              <th>Counterparty</th>
              <th>Match Status</th>
              <th>Exception ID</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody id="txn-table-body">
            <tr><td colspan="11" style="text-align: center; padding: 24px;"><i class="fa-solid fa-spinner fa-spin"></i> Loading Transactions...</td></tr>
          </tbody>
        </table>
      </div>

      <!-- Pagination Controls -->
      <div class="table-header-tools" style="border-top: 1px solid var(--border-color); border-bottom: none;">
        <span id="txn-pagination-info" style="font-size: 13px; color: var(--text-muted);">Showing 0 of 0 records</span>
        <div style="display: flex; gap: 8px;">
          <button class="btn btn-secondary" id="btn-txn-prev" onclick="changeTxnPage(-1)"><i class="fa-solid fa-chevron-left"></i> Previous</button>
          <button class="btn btn-secondary" id="btn-txn-next" onclick="changeTxnPage(1)">Next <i class="fa-solid fa-chevron-right"></i></button>
        </div>
      </div>
    </div>
  `;

  txnState.selected.clear();
  updateTxnSelectionUI();
  loadTxnSourceFilter();
  loadTransactionsData();
}

async function loadTxnSourceFilter() {
  const res = await apiRequest('/api/ingestion/sources');
  const sel = document.getElementById('txn-source-filter');
  if (!res || !sel) return;
  sel.innerHTML = '<option value="">All Sources</option>' + res.sources.map(s =>
    `<option value="${s.id}" ${String(s.id) === String(txnState.source_id) ? 'selected' : ''}>${escapeHtml(s.name)}</option>`).join('');
}

function toggleTxnSelection(checkbox, txnId, sourceId) {
  if (checkbox.checked) txnState.selected.set(txnId, sourceId);
  else txnState.selected.delete(txnId);
  updateTxnSelectionUI();
}

function updateTxnSelectionUI() {
  const btn = document.getElementById('btn-match-selected');
  const count = document.getElementById('txn-selected-count');
  if (!btn) return;
  const n = txnState.selected.size;
  const sources = new Set(txnState.selected.values());
  btn.disabled = !(n === 2 && sources.size === 2);
  btn.classList.toggle('btn-primary', !btn.disabled);
  btn.classList.toggle('btn-secondary', btn.disabled);
  count.textContent = n ? `(${n})` : '';
}

function matchSelectedTransactions() {
  const ids = [...txnState.selected.keys()];
  if (ids.length !== 2) return;
  openManualMatchModal(ids[0], ids[1]);
}

async function loadTransactionsData() {
  const query = `page=${txnState.page}&limit=${txnState.limit}&search=${encodeURIComponent(txnState.search)}&status=${encodeURIComponent(txnState.status)}&source_id=${txnState.source_id}`;
  const res = await apiRequest(`/api/transactions?${query}`);
  if (!res) return;

  txnState.totalPages = Math.max(1, res.pagination.total_pages);
  const prev = document.getElementById('btn-txn-prev');
  const next = document.getElementById('btn-txn-next');
  if (prev) prev.disabled = txnState.page <= 1;
  if (next) next.disabled = txnState.page >= txnState.totalPages;

  const tbody = document.getElementById('txn-table-body');
  if (!tbody) return;
  if (res.transactions.length === 0) {
    const filtered = txnState.search || txnState.status || txnState.source_id;
    tbody.innerHTML = `<tr><td colspan="11" style="text-align: center; color: var(--text-dim); padding: 30px;">${filtered
      ? 'No transactions match these filters.'
      : 'No transactions yet. Import a bank statement or ledger export in <a href="#" onclick="navigateTo(\'ingestion\'); return false;">Data Ingestion</a>.'}</td></tr>`;
    document.getElementById('txn-pagination-info').innerText = 'No records';
    return;
  }

  tbody.innerHTML = res.transactions.map(t => {
    const badgeClass = statusBadgeClass(t.status);

    return `
      <tr>
        <td>${t.is_matched ? '' : `<input type="checkbox" aria-label="Select ${escapeHtml(t.external_txn_id)}" ${txnState.selected.has(t.id) ? 'checked' : ''} onchange="toggleTxnSelection(this, ${t.id}, ${t.source_id})">`}</td>
        <td><strong style="color: var(--primary); font-family: var(--font-mono);">${escapeHtml(t.external_txn_id)}</strong></td>
        <td>${t.txn_date.substring(0, 10)}</td>
        <td>${t.ref_number ? `<code style="font-family: var(--font-mono); color: var(--text-muted);">${escapeHtml(t.ref_number)}</code>` : '<span style="color: var(--text-dim);">—</span>'}</td>
        <td><span class="badge badge-neutral">${t.source_name || 'Source'}</span></td>
        <td><strong style="font-family: var(--font-mono);">${formatMoney(t.amount, t.currency)}</strong> <span style="font-size: 11px; color: var(--text-dim);" title="${t.debit_credit}">${t.debit_credit === 'Debit' ? 'Dr' : 'Cr'}</span></td>
        <td>${t.currency}</td>
        <td>${t.counterparty ? escapeHtml(t.counterparty) : '<span style="color: var(--text-dim);">—</span>'}</td>
        <td><span class="badge ${badgeClass}">${t.status}</span></td>
        <td>${t.exc_code ? `<span class="badge badge-critical badge-code">${t.exc_code}</span>` : '<span style="color: var(--text-dim);">-</span>'}</td>
        <td>
          <button class="btn btn-secondary" style="padding: 4px 10px; font-size: 11px;" onclick="viewSideBySideComparison(${t.id})">
            <i class="fa-solid fa-columns"></i> Compare
          </button>
        </td>
      </tr>
    `;
  }).join('');

  document.getElementById('txn-pagination-info').innerText = `Showing page ${res.pagination.page} of ${res.pagination.total_pages} (${res.pagination.total} total transactions)`;
}

function applyTxnFilters() {
  txnState.search = document.getElementById('txn-search-input').value.trim();
  txnState.status = document.getElementById('txn-status-filter').value;
  txnState.source_id = document.getElementById('txn-source-filter').value;
  txnState.page = 1;
  loadTransactionsData();
}

function changeTxnPage(delta) {
  const target = txnState.page + delta;
  if (target < 1 || target > txnState.totalPages) return;
  txnState.page = target;
  loadTransactionsData();
}

// Side-by-Side Comparison Modal (SOURCE A | SOURCE B)
async function viewSideBySideComparison(txnId) {
  openModal('Side-by-Side Transaction Comparison', '<div style="text-align: center; padding: 20px;"><i class="fa-solid fa-spinner fa-spin"></i> Loading pairing details...</div>');

  const res = await apiRequest(`/api/transactions/${txnId}/compare`);
  if (!res) return;

  const a = res.source_a;
  const b = res.source_b;
  const diff = res.diff_analysis || {};

  let bodyHtml = '';

  if (!b) {
    bodyHtml = `
      <div class="split-view">
        <div class="source-panel">
          <h4 style="color: var(--primary); margin-bottom: 12px;"><i class="fa-solid fa-building-columns"></i> SOURCE A: ${a.source_name}</h4>
          <p><strong>Txn ID:</strong> ${a.external_txn_id}</p>
          <p><strong>Ref Number:</strong> ${a.ref_number || 'N/A'}</p>
          <p><strong>Amount:</strong> ${formatMoney(a.amount, a.currency)}</p>
          <p><strong>Date:</strong> ${a.txn_date}</p>
          <p><strong>Counterparty:</strong> ${a.counterparty}</p>
        </div>

        <div class="source-panel" style="border: 2px dashed var(--danger); display: flex; flex-direction: column; align-items: center; justify-content: center;">
          <i class="fa-solid fa-circle-xmark fa-3x" style="color: var(--danger); margin-bottom: 12px;"></i>
          <h4 style="color: var(--danger);">MISSING IN SOURCE B</h4>
          <p style="color: var(--text-muted); font-size: 13px; text-align: center; margin-top: 8px;">No matching transaction paired in counterparty source ledger.</p>
        </div>
      </div>
    `;
  } else {
    bodyHtml = `
      <div style="background: var(--bg-sidebar); padding: 12px; border-radius: 8px; margin-bottom: 16px; border: 1px solid var(--border-color);">
        <div style="display: flex; justify-content: space-between; font-size: 13px;">
          <span>Matched Rule: <strong>${diff.matched_rule_name}</strong></span>
          <span>Match Score: <strong style="color: var(--success);">${diff.match_score}%</strong></span>
        </div>
      </div>

      <div class="split-view">
        <div class="source-panel">
          <h4 style="color: var(--primary); margin-bottom: 12px;"><i class="fa-solid fa-building-columns"></i> SOURCE A: ${a.source_name}</h4>
          <p><strong>Txn ID:</strong> ${a.external_txn_id}</p>
          <p><strong>Ref Number:</strong> ${a.ref_number}</p>
          <p><strong>Amount:</strong> ${formatMoney(a.amount, a.currency)}</p>
          <p><strong>Date:</strong> ${a.txn_date.substring(0, 10)}</p>
          <p><strong>Counterparty:</strong> ${a.counterparty}</p>
        </div>

        <div class="source-panel">
          <h4 style="color: var(--info); margin-bottom: 12px;"><i class="fa-solid fa-book"></i> SOURCE B: ${b.source_name}</h4>
          <p><strong>Txn ID:</strong> ${b.external_txn_id}</p>
          <p><strong>Ref Number:</strong> ${b.ref_number}</p>
          <p><strong>Amount:</strong> ${diff.amount_match ? formatMoney(b.amount, b.currency) : `<span class="diff-highlight">${formatMoney(b.amount, b.currency)} (Diff: ${formatMoney(diff.amount_diff, b.currency)})</span>`}</p>
          <p><strong>Date:</strong> ${diff.date_diff_days === 0 ? b.txn_date.substring(0, 10) : `<span class="diff-highlight">${b.txn_date.substring(0, 10)} (${diff.date_diff_days}d diff)</span>`}</p>
          <p><strong>Counterparty:</strong> ${b.counterparty}</p>
        </div>
      </div>
    `;
  }

  openModal(`Side-by-Side Comparison (${a.external_txn_id})`, bodyHtml);
}

function exportTransactionsCSV() {
  downloadFile('/api/reports/export?type=transactions', 'transactions_report.csv');
}

async function openAnomaliesModal() {
  openModal('AI Transaction Anomaly Scanner', '<div style="text-align: center; padding: 20px;"><i class="fa-solid fa-spinner fa-spin"></i> Running heuristic anomaly detection model across ledger...</div>');
  
  const res = await apiRequest('/api/transactions/anomalies');
  if (!res) return;

  const anomalies = res.anomalies || [];
  let html = '';
  if (anomalies.length === 0) {
    html = `<div style="text-align: center; padding: 20px; color: var(--success);"><i class="fa-solid fa-circle-check fa-2x"></i><p style="margin-top: 10px;">No transaction anomalies detected across ${res.total_scanned} records.</p></div>`;
  } else {
    html = `
      <div style="margin-bottom: 12px; font-size: 13px; color: var(--text-muted);">
        Scanned <strong>${res.total_scanned}</strong> transactions. Flagged <strong style="color: var(--warning);">${res.total_anomalies} anomalous items</strong> requiring review:
      </div>
      <div style="display: flex; flex-direction: column; gap: 10px; max-height: 380px; overflow-y: auto;">
        ${anomalies.map(a => `
          <div style="background: var(--bg-sidebar); border: 1px solid var(--border-color); border-radius: 8px; padding: 12px;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
              <span style="font-weight: 700; color: var(--primary); font-family: var(--font-mono);">${a.external_txn_id}</span>
              <span class="badge ${a.severity === 'Critical' ? 'badge-critical' : 'badge-high'}">${a.anomaly_type}</span>
            </div>
            <p style="font-size: 12px; color: var(--text-muted); margin-bottom: 8px;">${a.reason}</p>
            ${a.txn_id ? `<button class="btn btn-secondary" style="font-size: 11px; padding: 2px 8px;" onclick="closeModal(); viewSideBySideComparison(${a.txn_id});"><i class="fa-solid fa-columns"></i> Inspect Transaction</button>` : ''}
          </div>
        `).join('')}
      </div>
    `;
  }

  const footer = `<button class="btn btn-primary" onclick="closeModal()">Done</button>`;
  openModal('AI Transaction Anomaly Scanner', html, footer);
}
