/* ==========================================================================
   Settings & SLA Policy Configuration View Renderer
   SLA targets drive exception due dates and "At Risk" status (backend exception_engine).
   ========================================================================== */

let slaRulesCache = [];

async function renderSettingsView() {
  const container = document.getElementById('view-content');
  container.innerHTML = `<div style="padding: 20px; text-align: center;"><i class="fa-solid fa-spinner fa-spin"></i> Loading settings...</div>`;

  const [slaRes, rulesRes, runsRes, txnRes, sourcesRes] = await Promise.all([
    apiRequest('/api/sla/rules'),
    apiRequest('/api/rules'),
    apiRequest('/api/reconciliation/runs'),
    apiRequest('/api/transactions?limit=1'),
    apiRequest('/api/ingestion/sources')
  ]);
  slaRulesCache = slaRes ? slaRes.sla_rules : [];
  const canEdit = typeof isManager === 'function' && isManager();

  const activeRules = rulesRes ? rulesRes.rules.filter(r => r.is_active).length : 0;
  const totalRules = rulesRes ? rulesRes.rules.length : 0;
  const engineRuns = runsRes ? runsRes.runs.filter(r => !String(r.run_code).startsWith('MANUAL-')) : [];
  const lastRun = engineRuns[0];
  const txnTotal = txnRes ? txnRes.pagination.total : 0;
  const sourcesWithData = sourcesRes ? sourcesRes.sources.filter(s => s.transaction_count > 0) : [];

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">System Settings & SLA Policies</h1>
        <p class="page-subtitle">SLA resolution targets for exceptions, and the current state of the reconciliation system</p>
      </div>
    </div>

    <!-- SLA Config Table Card -->
    <div class="table-card">
      <div class="table-header-tools">
        <h3><i class="fa-solid fa-clock" style="color: var(--primary);"></i> Service Level Agreement (SLA) Resolution Targets</h3>
        <span style="font-size: 12px; color: var(--text-muted);">New exceptions are due after the target time; open ones turn <strong>At Risk</strong> once the warning time has passed.</span>
      </div>
      <div class="table-wrapper">
        <table class="data-table">
          <thead>
            <tr>
              <th>Priority Level</th>
              <th>Target Resolution</th>
              <th>Warning After</th>
              <th>Escalation Email</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            ${slaRulesCache.map(r => `
              <tr>
                <td><span class="badge badge-${r.priority.toLowerCase()}">${r.priority}</span></td>
                <td><strong>${r.allowed_hours} hours</strong> <span style="color: var(--text-muted);">(${(r.allowed_hours / 24).toFixed(1)} days)</span></td>
                <td>${r.warning_hours} hours</td>
                <td>${r.escalation_email ? `<code>${escapeHtml(r.escalation_email)}</code>` : '<span style="color: var(--text-dim);">—</span>'}</td>
                <td>${canEdit
                  ? `<button class="btn btn-secondary" style="padding: 4px 10px; font-size: 11px;" onclick="openSlaEditModal(${r.id})"><i class="fa-solid fa-pen"></i> Edit</button>`
                  : '<span style="font-size: 12px; color: var(--text-dim);">Managers can edit</span>'}</td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    </div>

    <!-- Amount thresholds (from backend config.py) -->
    ${slaRes && slaRes.thresholds ? `
    <div class="table-card" style="padding: 20px;">
      <h3 style="margin-bottom: 6px;"><i class="fa-solid fa-indian-rupee-sign" style="color: var(--text-dim);"></i> Exception Priority & Approval Thresholds</h3>
      <p style="font-size: 12.5px; color: var(--text-muted); margin-bottom: 14px;">Priority comes from the discrepancy amount (some exception types, such as failed or duplicate payments, are always Critical). Change these in <code>backend/config.py</code>.</p>
      <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; font-size: 13px;">
        <div><span class="badge badge-critical">Critical</span><div style="margin-top: 6px;"><strong>${formatMoney(slaRes.thresholds.priority.Critical)}</strong> and above</div></div>
        <div><span class="badge badge-high">High</span><div style="margin-top: 6px;"><strong>${formatMoney(slaRes.thresholds.priority.High)}</strong> and above</div></div>
        <div><span class="badge badge-medium">Medium</span><div style="margin-top: 6px;"><strong>${formatMoney(slaRes.thresholds.priority.Medium)}</strong> and above</div></div>
        <div><span class="badge badge-low">Low</span><div style="margin-top: 6px;">Below <strong>${formatMoney(slaRes.thresholds.priority.Medium)}</strong></div></div>
        <div><span class="badge badge-violet">Manager approval</span><div style="margin-top: 6px;">Critical, or <strong>${formatMoney(slaRes.thresholds.approval)}</strong> and above</div></div>
      </div>
    </div>` : ''}

    <!-- Live system status (all values read from the database) -->
    <div class="table-card" style="padding: 20px;">
      <h3 style="margin-bottom: 14px;"><i class="fa-solid fa-server" style="color: var(--text-dim);"></i> System Status</h3>
      <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px; font-size: 13px;">
        <div><div style="color: var(--text-muted);">Transactions stored</div><strong style="font-size: 18px;">${txnTotal.toLocaleString('en-IN')}</strong></div>
        <div><div style="color: var(--text-muted);">Sources with data</div><strong style="font-size: 18px;">${sourcesWithData.length}</strong>
          <div style="color: var(--text-dim); font-size: 12px;">${sourcesWithData.map(s => escapeHtml(s.name)).join(', ') || 'None yet'}</div></div>
        <div><div style="color: var(--text-muted);">Matching rules active</div><strong style="font-size: 18px;">${activeRules} of ${totalRules}</strong></div>
        <div><div style="color: var(--text-muted);">Last reconciliation run</div>
          ${lastRun
            ? `<strong style="font-size: 14px; font-family: var(--font-mono);">${escapeHtml(lastRun.run_code)}</strong>
               <div style="color: var(--text-dim); font-size: 12px;">${lastRun.started_at} UTC · ${lastRun.matched_count} matched, ${lastRun.partial_count || 0} with differences, ${lastRun.unmatched_count} unmatched${lastRun.initiated_by_user ? ' · by ' + escapeHtml(lastRun.initiated_by_user) : ''}</div>`
            : '<strong style="font-size: 14px;">Never run</strong>'}
        </div>
      </div>
    </div>
  `;
}

function openSlaEditModal(ruleId) {
  const r = slaRulesCache.find(x => x.id === ruleId);
  if (!r) return;
  const html = `
    <div style="display: flex; flex-direction: column; gap: 14px;">
      <p style="font-size: 13px; color: var(--text-muted);">Applies to new <strong>${r.priority}</strong> exceptions' due dates, and to the At Risk warning on open ones.</p>
      <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 14px;">
        <div>
          <label class="filter-label" for="sla-allowed">Target resolution (hours) *</label>
          <input type="number" min="1" max="2160" class="input-control" id="sla-allowed" value="${r.allowed_hours}" style="width: 100%;">
        </div>
        <div>
          <label class="filter-label" for="sla-warning">Warning after (hours) *</label>
          <input type="number" min="0" class="input-control" id="sla-warning" value="${r.warning_hours}" style="width: 100%;">
        </div>
      </div>
      <div>
        <label class="filter-label" for="sla-email">Escalation email</label>
        <input type="email" class="input-control" id="sla-email" value="${escapeHtml(r.escalation_email || '')}" placeholder="team@yourcompany.com" style="width: 100%;">
      </div>
    </div>
  `;
  const footer = `
    <button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
    <button class="btn btn-primary" onclick="submitSlaEdit(${r.id})"><i class="fa-solid fa-save"></i> Save</button>
  `;
  openModal(`Edit ${r.priority} SLA`, html, footer);
}

async function submitSlaEdit(ruleId) {
  const allowed = parseInt(document.getElementById('sla-allowed').value);
  const warning = parseInt(document.getElementById('sla-warning').value);
  const email = document.getElementById('sla-email').value.trim();
  if (!(allowed >= 1)) {
    showToast('Target resolution must be at least 1 hour.', 'error');
    return;
  }
  if (!(warning >= 0) || warning >= allowed) {
    showToast('Warning time must be less than the target resolution time.', 'error');
    return;
  }
  const res = await apiRequest(`/api/sla/rules/${ruleId}`, 'PUT', { allowed_hours: allowed, warning_hours: warning, escalation_email: email });
  if (res) {
    showToast(res.message, 'success');
    closeModal();
    renderSettingsView();
  }
}
