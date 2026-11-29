/* ==========================================================================
   Exception Management View Renderer (Queue, Detail Drawer, AI Recommendations)
   ========================================================================== */

let excState = { page: 1, limit: 15, filter: '', search: '', totalPages: 1 };

const EXC_FILTERS = [
  { key: '', label: 'All Exceptions', icon: '' },
  { key: 'my_exceptions', label: 'My Assigned', icon: 'fa-user' },
  { key: 'critical', label: 'Critical', icon: 'fa-fire', danger: true },
  { key: 'sla_breached', label: 'SLA Breached', icon: 'fa-clock-rotate-left', danger: true },
  { key: 'pending_approval', label: 'Pending Manager Approval', icon: 'fa-user-check' }
];

const MANAGER_ROLES = ['super_admin', 'finance_admin', 'finance_manager'];

function isManager() {
  return MANAGER_ROLES.includes(state.currentUser?.role);
}

async function renderExceptionsView() {
  const container = document.getElementById('view-content');

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">Exception Management Center</h1>
        <p class="page-subtitle">Track, investigate, assign, and resolve settlement discrepancies with automated SLA & AI recommendations</p>
      </div>
    </div>

    <!-- Quick Filter Tabs -->
    <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center;">
      ${EXC_FILTERS.map(f => {
        const active = excState.filter === f.key;
        const cls = active ? (f.danger ? 'btn-danger' : 'btn-primary') : 'btn-secondary';
        return `<button class="btn ${cls}" onclick="setExcFilter('${f.key}')">
          ${f.icon ? `<i class="fa-solid ${f.icon}"></i>` : ''} ${f.label}
          <span class="exc-filter-count" data-filter="${f.key}" style="opacity: 0.75; font-weight: 500;"></span>
        </button>`;
      }).join('')}
      <div style="margin-left: auto; display: flex; gap: 8px;">
        <input type="text" class="input-control" id="exc-search-input" placeholder="Search code, type, description..." value="${escapeHtml(excState.search)}" style="width: 260px;" onkeydown="if (event.key === 'Enter') applyExcSearch()">
        <button class="btn btn-secondary" onclick="applyExcSearch()"><i class="fa-solid fa-magnifying-glass"></i> Search</button>
      </div>
    </div>

    <!-- Exception Table Card -->
    <div class="table-card">
      <div class="table-wrapper">
        <table class="data-table">
          <thead>
            <tr>
              <th>Exception Code</th>
              <th>Type</th>
              <th>Amount</th>
              <th>Priority</th>
              <th>Status</th>
              <th>Assigned Owner</th>
              <th>Ageing</th>
              <th>SLA Due</th>
              <th>SLA Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody id="exc-table-body">
            <tr><td colspan="10" style="text-align: center; padding: 24px;"><i class="fa-solid fa-spinner fa-spin"></i> Loading Exceptions Queue...</td></tr>
          </tbody>
        </table>
      </div>

      <!-- Pagination -->
      <div class="table-header-tools" style="border-top: 1px solid var(--border-color); border-bottom: none;">
        <span id="exc-pagination-info" style="font-size: 13px; color: var(--text-muted);">Showing 0 exceptions</span>
        <div style="display: flex; gap: 8px;">
          <button class="btn btn-secondary" id="btn-exc-prev" onclick="changeExcPage(-1)"><i class="fa-solid fa-chevron-left"></i> Prev</button>
          <button class="btn btn-secondary" id="btn-exc-next" onclick="changeExcPage(1)">Next <i class="fa-solid fa-chevron-right"></i></button>
        </div>
      </div>
    </div>
  `;

  loadExceptionsQueue();
  loadExcFilterCounts();
}

// Real counts for each quick-filter tab (total per filter, from the API)
async function loadExcFilterCounts() {
  const results = await Promise.all(EXC_FILTERS.map(f =>
    apiRequest(`/api/exceptions?page=1&limit=1&filter=${f.key}`).then(r => [f.key, r ? r.pagination.total : null])
  ));
  results.forEach(([key, total]) => {
    const el = document.querySelector(`.exc-filter-count[data-filter="${key}"]`);
    if (el && total !== null) el.textContent = `(${total})`;
  });
}

async function loadExceptionsQueue() {
  const query = `page=${excState.page}&limit=${excState.limit}&filter=${excState.filter}&search=${encodeURIComponent(excState.search)}`;
  const res = await apiRequest(`/api/exceptions?${query}`);
  if (!res) return;

  excState.totalPages = Math.max(1, res.pagination.total_pages);
  const prev = document.getElementById('btn-exc-prev');
  const next = document.getElementById('btn-exc-next');
  if (prev) prev.disabled = excState.page <= 1;
  if (next) next.disabled = excState.page >= excState.totalPages;

  const tbody = document.getElementById('exc-table-body');
  if (res.exceptions.length === 0) {
    tbody.innerHTML = `<tr><td colspan="10" style="text-align: center; color: var(--text-dim); padding: 24px;">No exceptions matching current filter.</td></tr>`;
    document.getElementById('exc-pagination-info').innerText = 'No exceptions';
    return;
  }

  tbody.innerHTML = res.exceptions.map(e => {
    let prioClass = `badge-${e.priority.toLowerCase()}`;
    let slaClass = 'badge-sla-ok';
    if (e.sla_status === 'SLA Breached') slaClass = 'badge-sla-breached';
    else if (e.sla_status === 'At Risk') slaClass = 'badge-sla-risk';
    const closed = ['Resolved', 'Closed'].includes(e.status);

    return `
      <tr>
        <td><strong style="color: var(--primary); font-family: var(--font-mono);">${e.exception_code}</strong></td>
        <td>${escapeHtml(e.exception_type)}</td>
        <td><strong style="font-family: var(--font-mono);">${formatMoney(e.amount, e.currency)}</strong></td>
        <td><span class="badge ${prioClass}">${e.priority}</span></td>
        <td><span class="badge ${closed ? 'badge-matched' : 'badge-neutral'}">${e.status}</span></td>
        <td>${e.owner_name ? escapeHtml(e.owner_name) : '<span style="color: var(--text-dim);">Unassigned</span>'}</td>
        <td>${e.ageing_bucket}</td>
        <td>${e.due_date ? e.due_date.substring(0, 16) : 'N/A'}</td>
        <td>${closed ? '<span style="color: var(--text-dim);">—</span>' : `<span class="badge ${slaClass}">${e.sla_status}</span>`}</td>
        <td>
          <button class="btn btn-secondary" style="padding: 4px 10px; font-size: 11px;" onclick="viewExceptionDetail(${e.id})">
            <i class="fa-solid fa-folder-open"></i> ${closed ? 'View' : 'Inspect & Resolve'}
          </button>
        </td>
      </tr>
    `;
  }).join('');

  document.getElementById('exc-pagination-info').innerText = `Showing page ${res.pagination.page} of ${excState.totalPages} (${res.pagination.total} total exceptions)`;
}

function setExcFilter(filterName) {
  excState.filter = filterName;
  excState.page = 1;
  renderExceptionsView();
}

function applyExcSearch() {
  excState.search = document.getElementById('exc-search-input').value.trim();
  excState.page = 1;
  loadExceptionsQueue();
}

function changeExcPage(delta) {
  const target = excState.page + delta;
  if (target < 1 || target > excState.totalPages) return;
  excState.page = target;
  loadExceptionsQueue();
}

async function viewExceptionDetail(excId) {
  openModal('Exception Investigation & AI Assistant', '<div style="text-align: center; padding: 20px;"><i class="fa-solid fa-spinner fa-spin"></i> Loading exception drawer...</div>');

  const [res, usersRes] = await Promise.all([
    apiRequest(`/api/exceptions/${excId}`),
    isManager() ? apiRequest('/api/users') : Promise.resolve(null)
  ]);
  if (!res) return;

  const e = res.exception;
  const comments = res.comments || [];
  const ai = res.ai_recommendation || {};
  const isClosed = e.status === 'Closed';
  const isResolved = e.status === 'Resolved';
  const pendingApproval = e.approval_status === 'Pending Approval' && e.status === 'Pending Approval';

  const activeUsers = (usersRes?.users || []).filter(u => u.is_active);
  const assignHtml = isManager() && !isClosed ? `
    <div style="display: flex; gap: 8px; align-items: center; margin-top: 12px;">
      <label class="filter-label" for="exc-assign-select" style="margin: 0; white-space: nowrap;">Assigned to:</label>
      <select class="select-control" id="exc-assign-select" style="flex: 1;">
        ${e.owner_id ? '' : '<option value="" selected>Unassigned</option>'}
        ${activeUsers.map(u => `<option value="${u.id}" ${u.id === e.owner_id ? 'selected' : ''}>${escapeHtml(u.full_name)} (${u.role.replace(/_/g, ' ')})</option>`).join('')}
      </select>
      <button class="btn btn-secondary" onclick="reassignException(${e.id})"><i class="fa-solid fa-user-pen"></i> Reassign</button>
    </div>` : `
    <div style="font-size: 12px; color: var(--text-muted); margin-top: 10px;">Assigned to: <strong style="color: var(--text-main);">${e.owner_name ? escapeHtml(e.owner_name) : 'Unassigned'}</strong></div>`;

  let actionsHtml;
  if (isClosed) {
    actionsHtml = `
      <div class="callout" style="border-left-color: var(--success); background: var(--success-bg);">
        <h4 style="color: var(--success);"><i class="fa-solid fa-lock"></i> Closed</h4>
        <p style="font-size: 13px;">${e.resolution_summary ? `Resolution: <em>${escapeHtml(e.resolution_summary)}</em>` : 'This exception is closed.'}</p>
        <div style="margin-top: 10px;"><button class="btn btn-secondary" onclick="submitExceptionResolution(${e.id}, 'Open')"><i class="fa-solid fa-rotate-left"></i> Reopen</button></div>
      </div>`;
  } else if (isResolved) {
    actionsHtml = `
      <div class="callout" style="border-left-color: var(--success); background: var(--success-bg);">
        <h4 style="color: var(--success);"><i class="fa-solid fa-circle-check"></i> Resolved</h4>
        <p style="font-size: 13px;">${e.resolution_summary ? `Resolution: <em>${escapeHtml(e.resolution_summary)}</em>` : 'Resolved, awaiting closure.'}</p>
        <div style="display: flex; gap: 10px; margin-top: 10px;">
          <button class="btn btn-primary" onclick="submitExceptionResolution(${e.id}, 'Closed')"><i class="fa-solid fa-lock"></i> Close Exception</button>
          <button class="btn btn-secondary" onclick="submitExceptionResolution(${e.id}, 'Open')"><i class="fa-solid fa-rotate-left"></i> Reopen</button>
        </div>
      </div>`;
  } else {
    actionsHtml = `
      <div style="background: var(--bg-subtle); border: 1px solid var(--border-color); border-radius: var(--radius-md); padding: 16px; margin-bottom: 20px;">
        <h4 style="margin-bottom: 12px;"><i class="fa-solid fa-check-double"></i> Propose Resolution / Update Status</h4>
        <div style="display: flex; flex-direction: column; gap: 10px;">
          <div>
            <label class="filter-label" for="exc-root-cause-input">Root Cause Analysis:</label>
            <input type="text" class="input-control" id="exc-root-cause-input" value="${escapeHtml(e.root_cause || '')}" placeholder="e.g. Bank fee deduction" style="width: 100%;">
          </div>
          <div>
            <label class="filter-label" for="exc-res-summary-input">Resolution Summary:</label>
            <input type="text" class="input-control" id="exc-res-summary-input" value="${escapeHtml(e.resolution_summary || '')}" placeholder="e.g. Posted fee adjustment entry" style="width: 100%;">
          </div>
          <div style="display: flex; gap: 10px; margin-top: 6px; flex-wrap: wrap;">
            ${e.status !== 'Investigating' ? `<button class="btn btn-secondary" onclick="submitExceptionResolution(${e.id}, 'Investigating')"><i class="fa-solid fa-magnifying-glass"></i> Mark Investigating</button>` : ''}
            ${e.status !== 'Pending Info' ? `<button class="btn btn-secondary" onclick="submitExceptionResolution(${e.id}, 'Pending Info')"><i class="fa-solid fa-circle-question"></i> Request Info</button>` : ''}
            ${pendingApproval ? '' : `<button class="btn btn-success" onclick="submitExceptionResolution(${e.id}, 'Resolved')"><i class="fa-solid fa-circle-check"></i> ${isManager() ? 'Resolve Exception' : 'Propose Resolution'}</button>`}
          </div>
        </div>
      </div>`;
  }

  const bodyHtml = `
    <!-- Top Metadata Card -->
    <div style="background: var(--bg-subtle); border: 1px solid var(--border-color); border-radius: var(--radius-md); padding: 16px; margin-bottom: 20px;">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
        <h3 style="color: var(--primary); font-family: var(--font-mono);">${e.exception_code}</h3>
        <div>
          <span class="badge badge-${e.priority.toLowerCase()}">${e.priority} Priority</span>
          <span class="badge ${['Resolved', 'Closed'].includes(e.status) ? 'badge-matched' : 'badge-neutral'}" style="margin-left: 6px;">${e.status}</span>
        </div>
      </div>
      <p style="font-size: 13px; color: var(--text-muted); margin-bottom: 8px;">${escapeHtml(e.description)}</p>
      <div style="display: flex; gap: 20px; font-size: 12px; color: var(--text-muted); flex-wrap: wrap;">
        <span>Discrepancy Amount: <strong style="color: var(--text-main);">${formatMoney(e.amount, e.currency)}</strong></span>
        <span>Ageing: <strong>${e.ageing_bucket}</strong></span>
        <span>Due: <strong>${e.due_date ? e.due_date.substring(0, 16) : 'N/A'}</strong></span>
        ${['Resolved', 'Closed'].includes(e.status) ? '' : `<span>SLA Status: <strong style="color: ${e.sla_status === 'SLA Breached' ? 'var(--danger)' : e.sla_status === 'At Risk' ? 'var(--warning)' : 'var(--success)'};">${e.sla_status}</strong></span>`}
      </div>
      ${assignHtml}
    </div>

    <!-- Suggested root cause (standard guidance by exception type) -->
    <div class="callout callout-info">
      <div style="display: flex; align-items: center; gap: 8px; margin-bottom: 8px; color: var(--primary); font-weight: 600;">
        <i class="fa-solid fa-lightbulb"></i> Suggested Root Cause & Resolution
        <span style="font-size: 11px; font-weight: 400; color: var(--text-muted); margin-left: auto;">${escapeHtml(ai.basis || 'General guidance')}</span>
      </div>
      <p style="font-size: 13px; margin-bottom: 6px;"><strong>Probable Cause:</strong> ${ai.probable_root_cause}</p>
      <p style="font-size: 13px;"><strong>Suggested Action:</strong> ${ai.suggested_resolution}</p>
    </div>

    <!-- Manager Approval -->
    ${pendingApproval ? `
      <div class="callout callout-warning">
        <h4><i class="fa-solid fa-stamp"></i> Manager Approval Required</h4>
        <p style="font-size: 13px; margin-bottom: 12px;">This high-value / critical discrepancy is pending sign-off. Proposed resolution: <em>"${escapeHtml(e.resolution_summary || 'Resolution submitted')}"</em></p>
        ${isManager() ? `
        <div style="display: flex; gap: 10px;">
          <button class="btn btn-success" onclick="approveExceptionAction(${e.id}, 'approve')"><i class="fa-solid fa-check"></i> Approve Resolution</button>
          <button class="btn btn-danger" onclick="approveExceptionAction(${e.id}, 'reject')"><i class="fa-solid fa-xmark"></i> Reject Resolution</button>
        </div>` : '<p style="font-size: 12px; color: var(--text-muted);">Waiting for a finance manager to approve or reject.</p>'}
      </div>
    ` : ''}

    ${actionsHtml}

    <!-- Audit Timeline Comments -->
    <h4 style="margin-bottom: 12px;"><i class="fa-solid fa-comments"></i> Discussion & Evidence Log</h4>
    <div style="display: flex; flex-direction: column; gap: 10px; max-height: 180px; overflow-y: auto; margin-bottom: 16px;">
      ${comments.length === 0 ? '<p style="color: var(--text-dim); font-size: 12px;">No comments yet.</p>' : comments.map(c => `
        <div style="background: var(--bg-subtle); border: 1px solid var(--border-color); padding: 10px; border-radius: 6px; font-size: 12px;">
          <div style="display: flex; justify-content: space-between; margin-bottom: 4px;">
            <strong style="color: var(--primary);">${escapeHtml(c.user_name)} (${escapeHtml(c.user_role)})</strong>
            <span style="color: var(--text-dim);">${c.created_at}</span>
          </div>
          <p style="color: var(--text-main);">${escapeHtml(c.comment)}</p>
        </div>
      `).join('')}
    </div>

    <!-- Add Comment Box -->
    <div style="display: flex; gap: 8px;">
      <input type="text" class="input-control" id="exc-comment-input" placeholder="Type investigation notes or evidence link..." style="flex: 1;" onkeydown="if (event.key === 'Enter') addCommentToException(${e.id})">
      <button class="btn btn-secondary" onclick="addCommentToException(${e.id})"><i class="fa-solid fa-paper-plane"></i> Comment</button>
    </div>
  `;

  openModal(`Exception Details: ${e.exception_code}`, bodyHtml);
}

async function afterExceptionChange() {
  closeModal();
  renderExceptionsView();
  refreshOpenExceptionBadge();
}

async function submitExceptionResolution(excId, targetStatus) {
  const rootCause = document.getElementById('exc-root-cause-input')?.value || '';
  const resSummary = document.getElementById('exc-res-summary-input')?.value || '';

  if (targetStatus === 'Resolved' && !resSummary.trim()) {
    showToast('Enter a resolution summary before resolving.', 'error');
    document.getElementById('exc-res-summary-input')?.focus();
    return;
  }

  const res = await apiRequest(`/api/exceptions/${excId}/status`, 'PUT', {
    status: targetStatus,
    root_cause: rootCause,
    resolution_summary: resSummary
  });

  if (res) {
    showToast(res.message, 'success');
    afterExceptionChange();
  }
}

async function reassignException(excId) {
  const select = document.getElementById('exc-assign-select');
  const ownerId = parseInt(select.value);
  if (!ownerId) {
    showToast('Choose who to assign this exception to.', 'error');
    return;
  }
  const res = await apiRequest(`/api/exceptions/${excId}/assign`, 'PUT', { owner_id: ownerId, reason: 'Reassigned from exception detail' });
  if (res) {
    showToast(res.message, 'success');
    loadExceptionsQueue();
    viewExceptionDetail(excId);
  }
}

async function addCommentToException(excId) {
  const input = document.getElementById('exc-comment-input');
  const commentText = input.value.trim();
  if (!commentText) return;

  const res = await apiRequest(`/api/exceptions/${excId}/comments`, 'POST', { comment: commentText });
  if (res) {
    showToast('Comment added to exception log', 'success');
    viewExceptionDetail(excId);
  }
}

async function approveExceptionAction(excId, action) {
  const defaultMsg = action === 'approve' ? 'Approved by financial manager.' : 'Resolution rejected, requires additional evidence.';
  const comments = prompt(action === 'approve' ? 'Optional manager approval comment:' : 'Enter reason for rejection:', defaultMsg);
  if (comments === null) return; // User cancelled prompt

  const res = await apiRequest(`/api/exceptions/${excId}/approve`, 'POST', {
    action: action,
    comments: comments
  });

  if (res) {
    showToast(res.message, 'success');
    afterExceptionChange();
  }
}
