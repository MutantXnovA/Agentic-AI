/* ==========================================================================
   Data Ingestion View Renderer (Upload -> Source -> Column Mapping -> Result)
   Sources, accounts and recent batches all come from /api/ingestion/sources.
   ========================================================================== */

let ingestionWizardState = {
  step: 1,
  upload_id: '',
  filename: '',
  headers: [],
  sample_rows: [],
  estimated_records: 0,
  source_id: '',
  account_id: '',
  default_currency: 'INR',
  targets: null
};

// Fields the importer understands. `guess` lists header names (lower-case, no spaces/punctuation) to auto-map.
const INGEST_FIELDS = [
  { key: 'external_txn_id', label: 'Transaction ID', required: true, guess: ['txnid', 'transactionid', 'id', 'externalid', 'externaltxnid', 'paymentid', 'utr', 'txnref', 'journalid', 'vchno', 'voucherno', 'vouchernumber', 'tranid', 'transactionno'] },
  { key: 'txn_date', label: 'Transaction Date', required: true, guess: ['date', 'txndate', 'transactiondate', 'valuedate', 'postingdate', 'bookingdate', 'createdat', 'settlementdate'] },
  { key: 'amount', label: 'Amount (single signed column)', guess: ['amount', 'amt', 'value', 'transactionamount', 'netamount', 'grossamount'] },
  { key: 'debit_amount', label: 'Debit amount column', guess: ['debit', 'debitamount', 'dr', 'withdrawal', 'withdrawals', 'withdrawalamount', 'withdrawalamt', 'paidout', 'debits', 'payment', 'payments', 'amountout', 'moneyout'] },
  { key: 'credit_amount', label: 'Credit amount column', guess: ['credit', 'creditamount', 'cr', 'deposit', 'deposits', 'depositamount', 'depositamt', 'paidin', 'credits', 'receipt', 'receipts', 'amountin', 'moneyin'] },
  { key: 'source_system', label: 'Source system column', splitOnly: true, guess: ['sourcesystem', 'source', 'system', 'sourcename', 'book', 'origin'] },
  { key: 'ref_number', label: 'Reference Number / UTR', guess: ['reference', 'ref', 'refnumber', 'referencenumber', 'refno', 'utr', 'utrno', 'utrnumber', 'invoice', 'invoicenumber', 'invoiceno', 'invno', 'billno', 'billnumber', 'docno', 'documentno', 'documentnumber', 'chequeno', 'chqno', 'paymentreference', 'chqrefno', 'chequerefno', 'refchqno', 'utrref'] },
  { key: 'currency', label: 'Currency', guess: ['currency', 'ccy', 'cur', 'currencycode'] },
  { key: 'counterparty', label: 'Counterparty Name', guess: ['counterparty', 'payee', 'payer', 'customer', 'vendor', 'merchant', 'name', 'beneficiary', 'party', 'partyname', 'beneficiaryname', 'remitter'] },
  { key: 'debit_credit', label: 'Debit / Credit', guess: ['debitcredit', 'drcr', 'type', 'direction', 'crdr', 'transactiontype'] },
  { key: 'description', label: 'Description / Narration', guess: ['description', 'narration', 'details', 'memo', 'particulars', 'remarks'] }
];

function normHeader(h) {
  return String(h).toLowerCase().replace(/[^a-z0-9]/g, '');
}

function guessColumn(field, headers, taken) {
  const normalized = headers.map(normHeader);
  for (const g of field.guess) {
    const idx = normalized.indexOf(g);
    if (idx !== -1 && !taken.has(headers[idx])) return headers[idx];
  }
  return '';
}

// Second pass, for columns whose exact names weren't recognised: match on keywords inside
// the header (e.g. 'amount_inr' -> Amount, 'utr_reference' -> Reference, 'ledger_id' -> ID).
const INGEST_KEYWORDS = {
  external_txn_id: { contains: ['txnid', 'transactionid', 'voucher', 'vchno', 'journalid', 'entryid', 'docid'], endsWith: ['id', 'no'] },
  txn_date: { contains: ['date'] },
  debit_credit: { contains: ['drcr', 'crdr', 'debitcredit', 'creditdebit', 'direction', 'txntype'] },
  debit_amount: { contains: ['withdraw', 'debitamt', 'debitamount', 'paidout'] },
  credit_amount: { contains: ['deposit', 'creditamt', 'creditamount', 'paidin'] },
  amount: { contains: ['amount', 'amt'] },
  ref_number: { contains: ['utr', 'reference', 'refno', 'chq', 'cheque', 'invoice'] },
  currency: { contains: ['currency', 'ccy'] },
  counterparty: { contains: ['party', 'payee', 'payer', 'customer', 'vendor', 'beneficiary', 'remitter', 'counterparty'] },
  description: { contains: ['narration', 'description', 'memo', 'particular', 'remark', 'details'] },
  source_system: { contains: ['sourcesystem', 'system'] }
};

function guessColumnByKeyword(field, headers, taken) {
  const rule = INGEST_KEYWORDS[field.key];
  if (!rule) return '';
  for (let i = 0; i < headers.length; i++) {
    const h = normHeader(headers[i]);
    if (taken.has(headers[i])) continue;
    if ((rule.contains || []).some(k => h.includes(k)) || (rule.endsWith || []).some(k => h.endsWith(k) && h.length > k.length)) {
      return headers[i];
    }
  }
  return '';
}

// Exact names first for every field, then keywords for the fields still unmapped
function guessAllColumns(fields, headers) {
  const taken = new Set();
  const guesses = {};
  fields.forEach(f => {
    const g = guessColumn(f, headers, taken);
    if (g) { guesses[f.key] = g; taken.add(g); }
  });
  // Keyword order matters: specific fields (dates, Dr/Cr, debit/credit columns) before the generic ones
  const order = ['txn_date', 'debit_credit', 'debit_amount', 'credit_amount', 'ref_number', 'external_txn_id', 'currency',
                 'counterparty', 'description', 'source_system', 'amount'];
  order.forEach(key => {
    const f = fields.find(x => x.key === key);
    if (!f || guesses[key]) return;
    if (key === 'amount' && (guesses.debit_amount || guesses.credit_amount)) return;
    const g = guessColumnByKeyword(f, headers, taken);
    if (g) { guesses[key] = g; taken.add(g); }
  });
  return guesses;
}

async function renderIngestionView() {
  ingestionWizardState.step = 1;
  const container = document.getElementById('view-content');

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">Data Ingestion</h1>
        <p class="page-subtitle">Import bank statements, payment gateway settlements and ledger exports (CSV or JSON), then reconcile them</p>
      </div>
    </div>

    <!-- Wizard Stepper Header -->
    <div class="table-card" style="flex-direction: row; justify-content: space-around; padding: 14px 16px;">
      ${['Upload File', 'Source & Account', 'Map Columns', 'Import Result'].map((label, i) => `
        <div id="step-pill-${i + 1}" style="display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--text-dim);">
          <span class="step-num" style="width: 22px; height: 22px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 12px; font-weight: 600; border: 1px solid var(--border-strong);">${i + 1}</span>
          ${label}
        </div>`).join('')}
    </div>

    <div class="table-card" id="wizard-body-card" style="padding: 24px;">
      ${renderWizardStep1()}
    </div>

    <div class="table-card">
      <div class="table-header-tools"><h3><i class="fa-solid fa-clock-rotate-left" style="color: var(--text-dim);"></i> Recent Imports</h3></div>
      <div class="table-wrapper">
        <table class="data-table">
          <thead><tr><th>Batch</th><th>File</th><th>Source</th><th>Received</th><th>Accepted</th><th>Rejected</th><th>Duplicates</th><th>Uploaded By</th><th>When (UTC)</th></tr></thead>
          <tbody id="ingest-batches-body"><tr><td colspan="9" style="text-align: center; padding: 20px;"><i class="fa-solid fa-spinner fa-spin"></i></td></tr></tbody>
        </table>
      </div>
    </div>
  `;

  setStepPill(1);
  attachDropZone();
  loadIngestionTargets();
}

function setStepPill(active) {
  for (let i = 1; i <= 4; i++) {
    const pill = document.getElementById(`step-pill-${i}`);
    if (!pill) continue;
    const num = pill.querySelector('.step-num');
    const done = i < active, current = i === active;
    pill.style.color = current ? 'var(--primary)' : done ? 'var(--text-main)' : 'var(--text-dim)';
    pill.style.fontWeight = current ? '600' : '400';
    num.style.background = current ? 'var(--primary)' : done ? 'var(--success-bg)' : 'transparent';
    num.style.color = current ? '#fff' : done ? 'var(--success)' : 'var(--text-dim)';
    num.style.borderColor = current ? 'var(--primary)' : done ? 'transparent' : 'var(--border-strong)';
    num.innerHTML = done ? '<i class="fa-solid fa-check" style="font-size: 10px;"></i>' : String(i);
  }
}

async function loadIngestionTargets() {
  const res = await apiRequest('/api/ingestion/sources');
  if (!res) return;
  ingestionWizardState.targets = res;

  const tbody = document.getElementById('ingest-batches-body');
  if (!tbody) return;
  if (!res.recent_batches.length) {
    tbody.innerHTML = `<tr><td colspan="9" style="text-align: center; color: var(--text-dim); padding: 20px;">No files imported yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = res.recent_batches.map(b => `
    <tr>
      <td><span style="font-family: var(--font-mono); color: var(--primary);">${escapeHtml(b.batch_code)}</span></td>
      <td>${escapeHtml(b.filename || '')}</td>
      <td>${escapeHtml(b.source_name || '')}</td>
      <td>${b.total_records ?? 0}</td>
      <td style="color: var(--success); font-weight: 600;">${b.accepted_records ?? 0}</td>
      <td style="color: ${b.rejected_records ? 'var(--danger)' : 'var(--text-dim)'}; font-weight: 600;">${b.rejected_records ?? 0}</td>
      <td>${b.duplicate_records ?? 0}</td>
      <td>${escapeHtml(b.uploaded_by_name || '')}</td>
      <td style="color: var(--text-muted);">${(b.created_at || '').substring(0, 16)}</td>
    </tr>`).join('');
}

function renderWizardStep1() {
  return `
    <div style="text-align: center; padding: 40px; border: 2px dashed var(--border-strong); border-radius: 12px; background: var(--bg-subtle); transition: border-color 0.15s, background 0.15s;" id="drop-zone">
      <i class="fa-solid fa-cloud-arrow-up fa-3x" style="color: var(--primary); margin-bottom: 16px;"></i>
      <h3>Drag & drop a CSV or JSON file</h3>
      <p style="color: var(--text-muted); margin: 8px 0 20px 0;">Bank statements, gateway settlement exports, ledger / journal exports. First row must be the column headers. Max 20 MB.</p>
      <input type="file" id="file-input" accept=".csv,.json,.txt" style="display: none;" onchange="handleFileSelected(this.files[0])">
      <button class="btn btn-primary" onclick="document.getElementById('file-input').click()"><i class="fa-solid fa-folder-open"></i> Browse Files</button>
    </div>
  `;
}

function attachDropZone() {
  const zone = document.getElementById('drop-zone');
  if (!zone) return;
  const highlight = on => {
    zone.style.borderColor = on ? 'var(--primary)' : 'var(--border-strong)';
    zone.style.background = on ? 'var(--primary-glow)' : 'var(--bg-subtle)';
  };
  ['dragenter', 'dragover'].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); highlight(true); }));
  ['dragleave', 'drop'].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); highlight(false); }));
  zone.addEventListener('drop', e => {
    const file = e.dataTransfer?.files?.[0];
    if (file) handleFileSelected(file);
  });
}

async function handleFileSelected(file) {
  if (!file) return;
  if (!/\.(csv|json|txt)$/i.test(file.name)) {
    showToast('Only .csv, .json or .txt files can be imported.', 'error');
    return;
  }
  if (file.size > 20 * 1024 * 1024) {
    showToast('File is larger than 20 MB.', 'error');
    return;
  }

  const formData = new FormData();
  formData.append('file', file);
  showToast(`Reading ${file.name}...`, 'info');

  try {
    const res = await fetch('/api/ingestion/preview', {
      method: 'POST',
      headers: { 'Authorization': `Bearer ${state.token}` },
      body: formData
    });
    let json;
    try { json = await res.json(); } catch (e) { throw new Error(`Upload failed (${res.status})`); }
    if (!res.ok) throw new Error(json.error || 'Upload failed');

    Object.assign(ingestionWizardState, {
      upload_id: json.upload_id || json.temp_file_path,
      filename: json.filename,
      headers: json.headers,
      sample_rows: json.sample_rows,
      estimated_records: json.estimated_records,
      // A new file never inherits the previous file's source or account
      source_id: '',
      account_id: '',
      split_by_column: false
    });
    if (!ingestionWizardState.targets) await loadIngestionTargets();
    ingestionWizardState.step = 2;
    renderWizardStep2();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

// Guess the source from words in the file name; '' when there is no clear hint
function suggestSourceFromName(filename, sources) {
  const name = String(filename || '').toLowerCase();
  const byType = type => (sources.find(s => s.type === type) || {}).id || '';
  const byCode = code => (sources.find(s => s.code === code) || {}).id || '';
  if (/ledger|cash ?book|tally|books|erp|journal|(^|[^a-z])(gl|sap)([^a-z]|$)/.test(name)) return byType('Ledger');
  if (/stripe/.test(name)) return byCode('SRC-STRIPE-PG');
  if (/razorpay/.test(name)) return byCode('SRC-RAZORPAY-PG');
  if (/bank|statement|stmt|passbook/.test(name)) return byType('Bank');
  return '';
}

function filePreviewTable() {
  const { headers, sample_rows } = ingestionWizardState;
  return `
    <div class="table-wrapper" style="border: 1px solid var(--border-color); border-radius: 8px; max-height: 220px;">
      <table class="data-table">
        <thead><tr>${headers.map(h => `<th style="text-transform: none; letter-spacing: 0;">${escapeHtml(h)}</th>`).join('')}</tr></thead>
        <tbody>${sample_rows.map(r => `<tr>${headers.map((_, i) => `<td>${escapeHtml(Array.isArray(r) ? (r[i] ?? '') : '')}</td>`).join('')}</tr>`).join('')}</tbody>
      </table>
    </div>`;
}

function renderWizardStep2() {
  setStepPill(2);
  const t = ingestionWizardState.targets || { sources: [], accounts: [] };
  const sourceField = INGEST_FIELDS.find(f => f.key === 'source_system');
  const hasSourceColumn = !!guessColumn(sourceField, ingestionWizardState.headers, new Set());
  const preselect = ingestionWizardState.source_id || (hasSourceColumn ? 'split' : suggestSourceFromName(ingestionWizardState.filename, t.sources));
  const card = document.getElementById('wizard-body-card');
  card.innerHTML = `
    <div style="display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 12px; gap: 12px; flex-wrap: wrap;">
      <h3>${escapeHtml(ingestionWizardState.filename)}</h3>
      <span style="color: var(--text-muted); font-size: 13px;">${ingestionWizardState.estimated_records} records · ${ingestionWizardState.headers.length} columns · showing first ${ingestionWizardState.sample_rows.length}</span>
    </div>
    ${filePreviewTable()}

    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 16px; max-width: 760px; margin-top: 20px;">
      <div>
        <label class="filter-label" for="ingest-source-select">Which system is this file from? *</label>
        <select class="select-control" id="ingest-source-select" style="width: 100%;">
          <option value="" ${preselect ? '' : 'selected'}>Choose the system...</option>
          ${t.sources.map(s => `<option value="${s.id}" ${String(s.id) === String(preselect) ? 'selected' : ''}>${escapeHtml(s.name)} (${s.transaction_count} existing)</option>`).join('')}
          <option value="split" ${preselect === 'split' ? 'selected' : ''}>Several systems: a column in the file says which (e.g. BANK / LEDGER)</option>
        </select>
        <p style="font-size: 12px; color: var(--text-dim); margin-top: 4px;">Reconciliation compares one source against another, e.g. Bank Statement vs ERP Ledger.</p>
      </div>
      <div>
        <label class="filter-label" for="ingest-account-select">Bank account (optional)</label>
        <select class="select-control" id="ingest-account-select" style="width: 100%;">
          <option value="">Not linked to an account</option>
          ${t.accounts.map(a => `<option value="${a.id}" data-currency="${a.currency || ''}">${escapeHtml(a.account_number)} · ${escapeHtml(a.account_name)}${a.entity_name ? ` (${escapeHtml(a.entity_name)})` : ''}</option>`).join('')}
        </select>
      </div>
    </div>

    <div style="margin-top: 20px; display: flex; gap: 12px;">
      <button class="btn btn-secondary" onclick="renderIngestionView()"><i class="fa-solid fa-arrow-left"></i> Choose Another File</button>
      <button class="btn btn-primary" onclick="proceedToStep3()">Continue to Column Mapping <i class="fa-solid fa-arrow-right"></i></button>
    </div>
  `;
}

function proceedToStep3() {
  const sourceSel = document.getElementById('ingest-source-select');
  if (!sourceSel.value) {
    showToast('Choose which system the file is from.', 'error');
    return;
  }
  const accSel = document.getElementById('ingest-account-select');
  ingestionWizardState.source_id = sourceSel.value;
  ingestionWizardState.split_by_column = sourceSel.value === 'split';
  ingestionWizardState.account_id = accSel.value;
  const accCurrency = accSel.selectedOptions[0]?.dataset.currency;
  if (accCurrency) ingestionWizardState.default_currency = accCurrency;
  ingestionWizardState.step = 3;
  renderWizardStep3();
}

function renderWizardStep3() {
  setStepPill(3);
  const headers = ingestionWizardState.headers;
  const fields = INGEST_FIELDS.filter(f => !f.splitOnly || ingestionWizardState.split_by_column);
  const guesses = guessAllColumns(fields, headers);
  const looksLikeTransactions = guesses.txn_date && (guesses.amount || guesses.debit_amount || guesses.credit_amount);

  const fieldSelect = f => `
    <div>
      <label class="filter-label" for="map-${f.key}">${f.label}${f.required || f.splitOnly ? ' *' : ''}</label>
      <select class="select-control" id="map-${f.key}" style="width: 100%;">
        ${f.required || f.splitOnly ? '<option value="">Choose a column...</option>' : '<option value="">Not in this file</option>'}
        ${headers.map(h => `<option value="${escapeHtml(h)}" ${guesses[f.key] === h ? 'selected' : ''}>${escapeHtml(h)}</option>`).join('')}
      </select>
    </div>`;

  const card = document.getElementById('wizard-body-card');
  card.innerHTML = `
    <h3 style="margin-bottom: 6px;">Map your columns</h3>
    <p style="color: var(--text-muted); margin-bottom: 16px; font-size: 13px;">Columns were matched by name where possible; check them against the preview. Fields marked * are required, plus either an Amount column or Debit / Credit amount columns.</p>
    ${looksLikeTransactions ? '' : `
      <div class="callout callout-warning">
        <h4><i class="fa-solid fa-triangle-exclamation"></i> This doesn't look like a transaction file</h4>
        <p style="font-size: 13px;">No date or amount columns were found. Import bank statements and ledger exports here (one row per transaction, with a date and an amount). Files such as an answer key or a list of matched IDs can't be imported as transactions.</p>
      </div>`}
    ${filePreviewTable()}

    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 14px 16px; max-width: 760px; margin-top: 20px;">
      ${fields.map(fieldSelect).join('')}
      <div>
        <label class="filter-label" for="map-default-currency">Currency when the file has no currency column</label>
        <input type="text" class="input-control" id="map-default-currency" maxlength="3" value="${escapeHtml(ingestionWizardState.default_currency)}" style="width: 100%; text-transform: uppercase;">
      </div>
    </div>
    <p style="font-size: 12px; color: var(--text-dim); margin-top: 12px;">Negative amounts, "(123.45)" and "123.45-" are imported as debits. Rows with a missing ID, amount or unreadable date are rejected and listed after import.</p>

    <div style="margin-top: 20px; display: flex; gap: 12px;">
      <button class="btn btn-secondary" onclick="renderWizardStep2()"><i class="fa-solid fa-arrow-left"></i> Back</button>
      <button class="btn btn-primary" id="btn-confirm-import" onclick="confirmImportExecution()"><i class="fa-solid fa-play"></i> Validate & Import ${ingestionWizardState.estimated_records} Records</button>
    </div>
  `;
}

async function confirmImportExecution() {
  const mapping = {};
  for (const f of INGEST_FIELDS) {
    const el = document.getElementById(`map-${f.key}`);
    if (!el) continue;
    const v = el.value;
    if ((f.required || f.splitOnly) && !v) {
      showToast(`Choose the column for ${f.label}.`, 'error');
      el.focus();
      return;
    }
    if (v) mapping[f.key] = v;
  }
  if (!mapping.amount && !mapping.debit_amount && !mapping.credit_amount) {
    showToast('Choose an Amount column, or the Debit / Credit amount columns.', 'error');
    return;
  }
  if (mapping.amount && (mapping.debit_amount || mapping.credit_amount)) {
    showToast('Use either a single Amount column or Debit / Credit columns, not both.', 'error');
    return;
  }
  const defaultCurrency = document.getElementById('map-default-currency').value.trim().toUpperCase();
  if (!/^[A-Z]{3}$/.test(defaultCurrency)) {
    showToast('Default currency must be a 3-letter code such as USD or INR.', 'error');
    return;
  }
  ingestionWizardState.default_currency = defaultCurrency;

  const btn = document.getElementById('btn-confirm-import');
  btn.disabled = true;
  btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Importing...';

  const res = await apiRequest('/api/ingestion/confirm', 'POST', {
    upload_id: ingestionWizardState.upload_id,
    source_id: ingestionWizardState.split_by_column ? null : parseInt(ingestionWizardState.source_id),
    account_id: ingestionWizardState.account_id ? parseInt(ingestionWizardState.account_id) : null,
    default_currency: defaultCurrency,
    mapping: mapping
  });

  if (!res) {
    btn.disabled = false;
    btn.innerHTML = '<i class="fa-solid fa-play"></i> Validate & Import';
    return;
  }

  const s = res.summary;
  setStepPill(4);
  const card = document.getElementById('wizard-body-card');
  const errors = s.errors || [];

  card.innerHTML = `
    <div style="text-align: center; margin-bottom: 24px;">
      <i class="fa-solid ${s.records_accepted ? 'fa-circle-check' : 'fa-circle-exclamation'} fa-3x" style="color: ${s.records_accepted ? 'var(--success)' : 'var(--danger)'}; margin-bottom: 12px;"></i>
      <h2>${s.records_accepted ? 'Import complete' : 'Nothing was imported'}</h2>
      <p style="color: var(--text-muted); font-size: 13px; margin-top: 4px;">Batch <span style="font-family: var(--font-mono);">${s.batch_code}</span> · ${escapeHtml(ingestionWizardState.filename)}</p>
    </div>

    <div class="kpi-grid" style="margin-bottom: 24px;">
      <div class="kpi-card kpi-info"><div class="kpi-header"><span>Received</span></div><div class="kpi-value">${s.records_received}</div></div>
      <div class="kpi-card kpi-success"><div class="kpi-header"><span>Accepted</span></div><div class="kpi-value" style="color: var(--success);">${s.records_accepted}</div></div>
      <div class="kpi-card kpi-danger"><div class="kpi-header"><span>Rejected</span></div><div class="kpi-value" style="color: ${s.records_rejected ? 'var(--danger)' : 'var(--text-main)'};">${s.records_rejected}</div></div>
      <div class="kpi-card kpi-warning"><div class="kpi-header"><span>Duplicates</span></div><div class="kpi-value">${s.duplicate_records}</div></div>
    </div>

    ${errors.length ? `
      <div class="callout callout-warning">
        <h4><i class="fa-solid fa-triangle-exclamation"></i> Rejected rows${s.records_rejected > errors.length ? ` (first ${errors.length} of ${s.records_rejected})` : ''}</h4>
        <ul style="font-size: 13px; margin: 6px 0 0 18px; max-height: 180px; overflow-y: auto;">
          ${errors.map(e => e.reasons.map(r => `<li>${escapeHtml(r)}</li>`).join('')).join('')}
        </ul>
      </div>` : ''}

    <div style="display: flex; gap: 12px; justify-content: center;">
      <button class="btn btn-primary" onclick="navigateTo('reconciliation')"><i class="fa-solid fa-code-compare"></i> Go to Reconciliation</button>
      <button class="btn btn-secondary" onclick="renderIngestionView()"><i class="fa-solid fa-upload"></i> Import Another File</button>
    </div>
  `;

  showToast(`Imported ${s.records_accepted} of ${s.records_received} records`, s.records_accepted ? 'success' : 'error');
  loadIngestionTargets();
}
