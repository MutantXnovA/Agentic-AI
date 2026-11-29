/* ==========================================================================
   Match Rules Builder View Renderer
   ========================================================================== */

async function renderRulesView() {
  const container = document.getElementById('view-content');

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">Matching Rule Engine Configurator</h1>
        <p class="page-subtitle">Define deterministic matching rules, Priorities 1-N, date/amount tolerances, and fuzzy thresholds</p>
      </div>
      <div>
        <button class="btn btn-primary" onclick="openRuleModal()"><i class="fa-solid fa-plus"></i> Create New Rule</button>
      </div>
    </div>

    <!-- Rules List Table -->
    <div class="table-card">
      <div class="table-wrapper">
        <table class="data-table">
          <thead>
            <tr>
              <th>Priority</th>
              <th>Rule Name</th>
              <th>Matching Fields</th>
              <th>Date Tolerance</th>
              <th>Amount Tolerance</th>
              <th>Fuzzy Threshold</th>
              <th>Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody id="rules-table-body">
            <tr><td colspan="8" style="text-align: center; padding: 24px;"><i class="fa-solid fa-spinner fa-spin"></i> Loading Rules Pipeline...</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  `;

  loadRulesPipeline();
}

let rulesCache = [];

const RULE_FIELD_OPTIONS = [
  ['external_txn_id', 'Transaction ID'],
  ['ref_number', 'Reference Number'],
  ['amount', 'Amount'],
  ['currency', 'Currency'],
  ['txn_date', 'Transaction Date'],
  ['counterparty', 'Counterparty Name']
];

async function loadRulesPipeline() {
  const res = await apiRequest('/api/rules');
  if (!res) return;
  rulesCache = res.rules;

  const tbody = document.getElementById('rules-table-body');
  if (!tbody) return;
  if (!res.rules.length) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align: center; color: var(--text-dim); padding: 24px;">No rules yet. Create one to start matching.</td></tr>`;
    return;
  }
  tbody.innerHTML = res.rules.map(r => {
    const fieldsArr = Array.isArray(r.match_fields) ? r.match_fields : JSON.parse(r.match_fields || '[]');
    const fieldsBadges = fieldsArr.map(f => `<span class="badge badge-brand badge-code" style="margin-right: 4px;">${escapeHtml(f)}</span>`).join('');

    return `
      <tr style="${r.is_active ? '' : 'opacity: 0.6;'}">
        <td><strong style="color: var(--primary);">${r.priority}</strong></td>
        <td><strong>${escapeHtml(r.rule_name)}</strong>${r.description ? `<br><span style="font-size: 11.5px; color: var(--text-dim); white-space: normal;">${escapeHtml(r.description)}</span>` : ''}</td>
        <td>${fieldsBadges}</td>
        <td>±${r.date_tolerance_days} days</td>
        <td>${formatMoney(r.amount_tolerance)}</td>
        <td>${r.fuzzy_threshold}%</td>
        <td><span class="badge ${r.is_active ? 'badge-matched' : 'badge-neutral'}">${r.is_active ? 'Active' : 'Disabled'}</span></td>
        <td>
          <div style="display: flex; gap: 6px;">
            <button class="btn btn-secondary" style="padding: 4px 10px; font-size: 11px;" onclick="openRuleModal(${r.id})"><i class="fa-solid fa-pen"></i> Edit</button>
            <button class="btn btn-secondary" style="padding: 4px 10px; font-size: 11px;" onclick="toggleRuleActive(${r.id}, ${r.is_active ? 0 : 1})">${r.is_active ? 'Disable' : 'Enable'}</button>
          </div>
        </td>
      </tr>
    `;
  }).join('');
}

async function toggleRuleActive(ruleId, newActiveState) {
  const res = await apiRequest(`/api/rules/${ruleId}`, 'PUT', { is_active: newActiveState });
  if (res) {
    showToast(newActiveState ? 'Rule enabled' : 'Rule disabled', 'success');
    loadRulesPipeline();
  }
}

// Create (no id) or edit (id) a matching rule
function openRuleModal(ruleId = null) {
  const r = ruleId ? rulesCache.find(x => x.id === ruleId) : null;
  const fields = r ? (Array.isArray(r.match_fields) ? r.match_fields : JSON.parse(r.match_fields || '[]')) : ['ref_number', 'amount', 'txn_date'];
  const nextPriority = rulesCache.length ? Math.max(...rulesCache.map(x => x.priority)) + 1 : 1;

  const html = `
    <div style="display: flex; flex-direction: column; gap: 14px;">
      <div>
        <label class="filter-label" for="rule-name-input">Rule name *</label>
        <input type="text" class="input-control" id="rule-name-input" value="${escapeHtml(r ? r.rule_name : '')}" placeholder="e.g. Reference + Date ±2 Days" style="width: 100%;">
      </div>
      <div>
        <label class="filter-label" for="rule-desc-input">Description</label>
        <input type="text" class="input-control" id="rule-desc-input" value="${escapeHtml(r && r.description ? r.description : '')}" placeholder="What this rule is for" style="width: 100%;">
      </div>
      <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 14px;">
        <div>
          <label class="filter-label" for="rule-prio-input">Run order (1 runs first) *</label>
          <input type="number" min="1" class="input-control" id="rule-prio-input" value="${r ? r.priority : nextPriority}" style="width: 100%;">
        </div>
        <div>
          <label class="filter-label" for="rule-fuzzy-input">Fuzzy text threshold (%)</label>
          <input type="number" min="50" max="100" class="input-control" id="rule-fuzzy-input" value="${r ? r.fuzzy_threshold : 85}" style="width: 100%;">
        </div>
        <div>
          <label class="filter-label" for="rule-date-tol">Date tolerance (± days)</label>
          <input type="number" min="0" max="30" class="input-control" id="rule-date-tol" value="${r ? r.date_tolerance_days : 0}" style="width: 100%;">
        </div>
        <div>
          <label class="filter-label" for="rule-amount-tol">Amount tolerance (₹)</label>
          <input type="number" min="0" step="0.01" class="input-control" id="rule-amount-tol" value="${r ? r.amount_tolerance : 0}" style="width: 100%;">
        </div>
      </div>
      <div>
        <span class="filter-label">Fields that must match *</span>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 6px;">
          ${RULE_FIELD_OPTIONS.map(([key, label]) => `
            <label style="display: flex; align-items: center; gap: 8px; font-size: 13px;"><input type="checkbox" class="rule-field-chk" value="${key}" ${fields.includes(key) ? 'checked' : ''}> ${label}</label>`).join('')}
        </div>
        <p style="font-size: 12px; color: var(--text-dim); margin-top: 6px;">Reference and counterparty use the fuzzy threshold; amount and date use the tolerances.</p>
      </div>
    </div>
  `;

  const footer = `
    <button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
    <button class="btn btn-primary" onclick="submitRule(${r ? r.id : 'null'})"><i class="fa-solid fa-save"></i> ${r ? 'Save Changes' : 'Create Rule'}</button>
  `;

  openModal(r ? `Edit Rule: ${r.rule_name}` : 'Create Matching Rule', html, footer);
}

async function submitRule(ruleId) {
  const payload = {
    rule_name: document.getElementById('rule-name-input').value.trim(),
    description: document.getElementById('rule-desc-input').value.trim(),
    priority: parseInt(document.getElementById('rule-prio-input').value),
    fuzzy_threshold: parseInt(document.getElementById('rule-fuzzy-input').value),
    date_tolerance_days: parseInt(document.getElementById('rule-date-tol').value),
    amount_tolerance: parseFloat(document.getElementById('rule-amount-tol').value),
    match_fields: [...document.querySelectorAll('.rule-field-chk:checked')].map(c => c.value)
  };

  if (!payload.rule_name || payload.match_fields.length === 0) {
    showToast('Rule name and at least one matching field are required.', 'error');
    return;
  }

  const res = ruleId
    ? await apiRequest(`/api/rules/${ruleId}`, 'PUT', payload)
    : await apiRequest('/api/rules', 'POST', payload);

  if (res) {
    showToast(ruleId ? 'Rule updated' : 'Rule created', 'success');
    closeModal();
    renderRulesView();
  }
}
