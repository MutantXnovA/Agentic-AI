/* ==========================================================================
   User Management & RBAC Permissions Matrix View Renderer
   ========================================================================== */

async function renderUsersView() {
  const container = document.getElementById('view-content');

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">User & Access Management</h1>
        <p class="page-subtitle">Role-Based Access Control (RBAC) across 7 enterprise roles</p>
      </div>
      <div>
        <button class="btn btn-primary" onclick="openCreateUserModal()"><i class="fa-solid fa-user-plus"></i> Add New User</button>
      </div>
    </div>

    <!-- User Table Card -->
    <div class="table-card">
      <div class="table-wrapper">
        <table class="data-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>Full Name</th>
              <th>Username</th>
              <th>Email</th>
              <th>Role</th>
              <th>Department</th>
              <th>Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody id="users-table-body">
            <tr><td colspan="8" style="text-align: center; padding: 24px;"><i class="fa-solid fa-spinner fa-spin"></i> Loading Users...</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  `;

  loadUsersData();
}

let usersCache = [];

async function loadUsersData() {
  const res = await apiRequest('/api/users');
  if (!res) return;
  usersCache = res.users;

  const tbody = document.getElementById('users-table-body');
  tbody.innerHTML = res.users.map(u => `
    <tr>
      <td>#${u.id}</td>
      <td><strong>${escapeHtml(u.full_name)}</strong>${u.id === state.currentUser?.id ? ' <span class="badge badge-neutral" style="margin-left: 4px;">You</span>' : ''}</td>
      <td><code style="color: var(--primary);">${escapeHtml(u.username)}</code></td>
      <td>${u.email ? escapeHtml(u.email) : '<span style="color: var(--text-dim);">—</span>'}</td>
      <td><span class="badge badge-brand">${u.role.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase())}</span></td>
      <td>${u.department ? escapeHtml(u.department) : '<span style="color: var(--text-dim);">—</span>'}</td>
      <td><span class="badge ${u.is_active ? 'badge-matched' : 'badge-unmatched'}">${u.is_active ? 'Active' : 'Inactive'}</span></td>
      <td>
        ${u.id === state.currentUser?.id ? '<span style="font-size: 12px; color: var(--text-dim);">Your account</span>' : `
        <div style="display: flex; gap: 6px;">
          <button class="btn btn-secondary" style="padding: 4px 8px; font-size: 11px;" onclick="openEditRoleModal(${u.id})">
            <i class="fa-solid fa-user-gear"></i> Change Role
          </button>
          <button class="btn btn-secondary" style="padding: 4px 8px; font-size: 11px;" onclick="toggleUserActive(${u.id}, ${u.is_active ? 0 : 1})">
            <i class="fa-solid ${u.is_active ? 'fa-user-slash' : 'fa-user-check'}"></i> ${u.is_active ? 'Deactivate' : 'Activate'}
          </button>
          <button class="btn btn-secondary" style="padding: 4px 8px; font-size: 11px;" onclick="openSetPasswordModal(${u.id})">
            <i class="fa-solid fa-key"></i> Set Password
          </button>
        </div>`}
      </td>
    </tr>
  `).join('');
}

function openCreateUserModal() {
  const html = `
    <div style="display: flex; flex-direction: column; gap: 12px;">
      <div>
        <label class="filter-label">Full Name:</label>
        <input type="text" class="input-control" id="new-user-fullname" placeholder="e.g. Sarah Connor" style="width: 100%;">
      </div>
      <div>
        <label class="filter-label">Username:</label>
        <input type="text" class="input-control" id="new-user-username" placeholder="e.g. sconnor" style="width: 100%;">
      </div>
      <div>
        <label class="filter-label" for="new-user-email">Email (optional)</label>
        <input type="email" class="input-control" id="new-user-email" placeholder="Leave blank if they have none" style="width: 100%;">
      </div>
      <div>
        <label class="filter-label">Password:</label>
        <input type="password" class="input-control" id="new-user-pwd" value="Analyst@123" style="width: 100%;">
      </div>
      <div>
        <label class="filter-label">Role:</label>
        <select class="select-control" id="new-user-role" style="width: 100%;">
          <option value="super_admin">Super Admin</option>
          <option value="finance_admin">Finance Admin</option>
          <option value="finance_manager">Finance Manager</option>
          <option value="reconciliation_analyst" selected>Reconciliation Analyst</option>
          <option value="reviewer">Reviewer</option>
          <option value="auditor">Auditor</option>
          <option value="readonly">Read-only User</option>
        </select>
      </div>
    </div>
  `;

  const footer = `
    <button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
    <button class="btn btn-primary" onclick="submitCreateUser()"><i class="fa-solid fa-check"></i> Create User</button>
  `;

  openModal('Add New System User', html, footer);
}

async function submitCreateUser() {
  const payload = {
    full_name: document.getElementById('new-user-fullname').value.trim(),
    username: document.getElementById('new-user-username').value.trim(),
    email: document.getElementById('new-user-email').value.trim(),
    password: document.getElementById('new-user-pwd').value,
    role: document.getElementById('new-user-role').value
  };
  if (!payload.full_name || !payload.username || !payload.password) {
    showToast('Full name, username and password are required.', 'error');
    return;
  }
  if (payload.email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(payload.email)) {
    showToast('Enter a valid email address, or leave it blank.', 'error');
    return;
  }
  if (payload.password.length < 8) {
    showToast('Password must be at least 8 characters.', 'error');
    return;
  }
  const res = await apiRequest('/api/users', 'POST', payload);

  if (res) {
    showToast('User created successfully', 'success');
    closeModal();
    renderUsersView();
  }
}

async function toggleUserActive(userId, makeActive) {
  const u = usersCache.find(x => x.id === userId);
  if (!u) return;
  if (!makeActive && !confirm(`Deactivate ${u.full_name}? They will no longer be able to sign in or be assigned exceptions.`)) return;
  const res = await apiRequest(`/api/users/${userId}`, 'PUT', { is_active: makeActive });
  if (res) {
    showToast(`${u.full_name} ${makeActive ? 'activated' : 'deactivated'}`, 'success');
    loadUsersData();
  }
}

function openEditRoleModal(userId) {
  const u = usersCache.find(x => x.id === userId);
  if (!u) return;
  const currentRole = u.role;
  const html = `
    <div style="display: flex; flex-direction: column; gap: 12px;">
      <p>Updating permissions for <strong style="color: var(--primary);">${escapeHtml(u.full_name)}</strong> (${escapeHtml(u.username)}).</p>
      <div>
        <label class="filter-label">Select New Role:</label>
        <select class="select-control" id="edit-user-role-select" style="width: 100%;">
          <option value="super_admin" ${currentRole === 'super_admin' ? 'selected' : ''}>Super Admin</option>
          <option value="finance_admin" ${currentRole === 'finance_admin' ? 'selected' : ''}>Finance Admin</option>
          <option value="finance_manager" ${currentRole === 'finance_manager' ? 'selected' : ''}>Finance Manager</option>
          <option value="reconciliation_analyst" ${currentRole === 'reconciliation_analyst' ? 'selected' : ''}>Reconciliation Analyst</option>
          <option value="reviewer" ${currentRole === 'reviewer' ? 'selected' : ''}>Reviewer</option>
          <option value="auditor" ${currentRole === 'auditor' ? 'selected' : ''}>Auditor</option>
          <option value="readonly" ${currentRole === 'readonly' ? 'selected' : ''}>Read-only User</option>
        </select>
      </div>
    </div>
  `;

  const footer = `
    <button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
    <button class="btn btn-primary" onclick="submitEditUserRole(${userId})">Save Role</button>
  `;

  openModal('Update User Role', html, footer);
}

async function submitEditUserRole(userId) {
  const newRole = document.getElementById('edit-user-role-select').value;
  const res = await apiRequest(`/api/users/${userId}`, 'PUT', { role: newRole });
  if (res) {
    showToast('User role updated successfully', 'success');
    closeModal();
    renderUsersView();
  }
}


// A Super/Finance Admin sets a temporary password for someone else (onboarding, forgotten password)
function generateTempPassword() {
  const chars = 'ABCDEFGHJKMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789';
  const bytes = crypto.getRandomValues(new Uint8Array(12));
  return Array.from(bytes, b => chars[b % chars.length]).join('') + '#' + (10 + (bytes[0] % 90));
}

function openSetPasswordModal(userId) {
  const u = usersCache.find(x => x.id === userId);
  if (!u) return;
  const html = `
    <div style="display: flex; flex-direction: column; gap: 12px; max-width: 460px;">
      <p style="font-size: 13px; color: var(--text-muted);">Set a temporary password for <strong>${escapeHtml(u.full_name)}</strong> (${escapeHtml(u.username)}). Give it to them privately and ask them to change it with the key button next to their name after signing in.</p>
      <div>
        <label class="filter-label" for="set-pwd-input">New password (at least 8 characters)</label>
        <div style="display: flex; gap: 8px;">
          <input type="text" class="input-control" id="set-pwd-input" autocomplete="off" style="flex: 1; font-family: var(--font-mono);">
          <button class="btn btn-secondary" onclick="document.getElementById('set-pwd-input').value = generateTempPassword()"><i class="fa-solid fa-wand-magic-sparkles"></i> Generate</button>
        </div>
      </div>
    </div>`;
  const footer = `
    <button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
    <button class="btn btn-primary" onclick="submitSetPassword(${u.id})"><i class="fa-solid fa-key"></i> Set Password</button>`;
  openModal('Set Password', html, footer);
}

async function submitSetPassword(userId) {
  const pwd = document.getElementById('set-pwd-input').value;
  if (pwd.length < 8) {
    showToast('Password must be at least 8 characters.', 'error');
    return;
  }
  const res = await apiRequest(`/api/users/${userId}/password`, 'PUT', { new_password: pwd });
  if (res) {
    showToast(res.message, 'success');
    closeModal();
  }
}
