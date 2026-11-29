/* ==========================================================================
   ReconX Frontend App Core State & API Client
   ========================================================================== */

const state = {
  token: localStorage.getItem('reconx_jwt') || '',
  currentUser: JSON.parse(localStorage.getItem('reconx_user') || 'null'),
  currentView: 'dashboard'
};

// Single light theme: clear any preference saved by the old dark/light toggle
localStorage.removeItem('reconx_theme');

// API Client Helper
async function apiRequest(endpoint, method = 'GET', data = null) {
  const headers = { 'Content-Type': 'application/json' };
  if (state.token) {
    headers['Authorization'] = `Bearer ${state.token}`;
  }

  const opts = { method, headers };
  if (data && (method === 'POST' || method === 'PUT')) {
    opts.body = JSON.stringify(data);
  }

  try {
    const res = await fetch(endpoint, opts);
    if (res.status === 401 && !endpoint.includes('/auth/login') && !endpoint.includes('/auth/demo-login')) {
      showToast('Authentication required. Please sign in.', 'error');
      state.token = '';
      state.currentUser = null;
      localStorage.removeItem('reconx_jwt');
      localStorage.removeItem('reconx_user');
      showLoginModal();
      return null;
    }
    const json = await res.json();
    if (!res.ok) {
      throw new Error(json.error || 'API Request Failed');
    }
    return json;
  } catch (err) {
    showToast(err.message, 'error');
    console.error('API Error:', err);
    return null;
  }
}

// Toast System
function showToast(message, type = 'info') {
  const container = document.getElementById('toast-container');
  const toast = document.createElement('div');
  toast.className = `toast toast-${type}`;
  
  const iconMap = {
    success: 'fa-circle-check',
    error: 'fa-circle-xmark',
    info: 'fa-circle-info'
  };
  
  toast.innerHTML = `<i class="fa-solid ${iconMap[type] || 'fa-info'}"></i> <span>${message}</span>`;
  container.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = '0';
    setTimeout(() => toast.remove(), 200);
  }, 4000);
}

// Modal Handlers
function openModal(title, contentHtml, footerHtml = '') {
  document.getElementById('modal-title').innerText = title;
  document.getElementById('modal-body-content').innerHTML = contentHtml;
  // Always reset the footer so buttons from a previous modal never carry over
  document.getElementById('modal-footer-actions').innerHTML =
    footerHtml || '<button class="btn btn-secondary" onclick="closeModal()">Close</button>';
  document.getElementById('app-modal').classList.add('active');
}

// Authenticated file download: sends the token as a header (never in the URL) and saves the response
async function downloadFile(endpoint, fallbackName = 'export.csv') {
  try {
    const res = await fetch(endpoint, { headers: { 'Authorization': `Bearer ${state.token}` } });
    if (!res.ok) {
      let msg = `Download failed (${res.status})`;
      try { msg = (await res.json()).error || msg; } catch (e) { /* not JSON */ }
      throw new Error(msg);
    }
    const disposition = res.headers.get('Content-Disposition') || '';
    const match = disposition.match(/filename="?([^";]+)"?/);
    const filename = match ? match[1] : fallbackName;

    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    showToast(`Downloaded ${filename}`, 'success');
  } catch (err) {
    showToast(err.message, 'error');
  }
}

// Money: the app works in Indian Rupees. INR shows as ₹ with Indian digit grouping (₹1,50,000.00);
// any amount that arrived in another currency keeps its own code.
const APP_CURRENCY = 'INR';

function formatMoney(amount, currency = APP_CURRENCY) {
  const value = Number(amount) || 0;
  const code = (currency || APP_CURRENCY).toUpperCase();
  try {
    return new Intl.NumberFormat('en-IN', { style: 'currency', currency: code, minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value);
  } catch (e) {
    return `${code} ${value.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }
}

// Badge class for a reconciliation / transaction status
function statusBadgeClass(status) {
  if (!status) return 'badge-neutral';
  if (['Matched', 'Manual Match', 'Split Match'].includes(status)) return 'badge-matched';
  if (status.includes('Mismatch')) return 'badge-mismatch';
  if (status === 'Pending') return 'badge-neutral';
  return 'badge-unmatched';  // Missing / Unmatched / Duplicate / Possible Duplicate
}

// Escape user/DB text before putting it into HTML
function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function closeModal() {
  document.getElementById('app-modal').classList.remove('active');
}

// Auth Helpers
function waitForFirebaseAuth() {
  return new Promise((resolve) => {
    if (window.firebaseAuth) {
      resolve(window.firebaseAuth);
      return;
    }
    let elapsed = 0;
    const interval = setInterval(() => {
      elapsed += 50;
      if (window.firebaseAuth) {
        clearInterval(interval);
        resolve(window.firebaseAuth);
      } else if (elapsed >= 2000) {
        clearInterval(interval);
        console.warn('Firebase Auth SDK initialization timed out. Defaulting to local ReconX authentication.');
        resolve(null);
      }
    }, 50);
  });
}

let signInOptions = { demo_login: false, firebase: false, min_password_length: 8 };

async function loadSignInOptions() {
  try {
    const res = await fetch('/api/auth/options');
    if (res.ok) signInOptions = await res.json();
  } catch (e) {
    console.warn('Could not load sign-in options:', e);
  }
  return signInOptions;
}

function onSignedIn() {
  updateUserProfileDisplay();
  loadNotificationBadge();
  refreshOpenExceptionBadge();
}

// Start of session: reuse a valid saved token, else demo login when the server allows it, else sign-in screen
async function autoLoginAsAdmin() {
  if (state.token) {
    try {
      const res = await fetch('/api/auth/me', {
        headers: { 'Authorization': `Bearer ${state.token}` }
      });
      if (res.ok) {
        const json = await res.json();
        state.currentUser = json.user;
        localStorage.setItem('reconx_user', JSON.stringify(state.currentUser));
        onSignedIn();
        return;
      }
    } catch (e) {
      console.warn('Existing token validation failed:', e);
    }
    state.token = '';
    state.currentUser = null;
    localStorage.removeItem('reconx_jwt');
    localStorage.removeItem('reconx_user');
  }

  await loadSignInOptions();
  if (signInOptions.demo_login) {
    try {
      const res = await fetch('/api/auth/demo-login', { method: 'POST', headers: { 'Content-Type': 'application/json' } });
      if (res.ok) {
        const json = await res.json();
        state.token = json.token;
        state.currentUser = json.user;
        localStorage.setItem('reconx_jwt', state.token);
        localStorage.setItem('reconx_user', JSON.stringify(state.currentUser));
        onSignedIn();
        return;
      }
    } catch (e) {
      console.warn('Auto demo login failed:', e);
    }
  }

  showLoginModal();
}

function showLoginModal() {
  const content = `
    <div style="padding: 8px 8px 0; display: flex; flex-direction: column; gap: 14px; max-width: 420px; margin: 0 auto; width: 100%;">
      <p style="color: var(--text-muted); font-size: 13px;">Sign in with the username or email and password your administrator gave you.</p>

      ${signInOptions.demo_login ? `
      <div class="callout callout-info" style="text-align: center; margin-bottom: 0;">
        <h4 style="justify-content: center;"><i class="fa-solid fa-bolt"></i> Demo mode</h4>
        <button class="btn btn-primary" onclick="handleDemoLogin()" style="width: 100%; justify-content: center;">
          <i class="fa-solid fa-right-to-bracket"></i> Continue as demo admin
        </button>
      </div>` : ''}

      <div style="display: flex; flex-direction: column; gap: 10px;">
        <div>
          <label class="filter-label" for="login-username">Username or email</label>
          <input type="text" id="login-username" class="input-control" autocomplete="username" style="width: 100%;" onkeydown="if (event.key === 'Enter') document.getElementById('login-password').focus()">
        </div>
        <div>
          <label class="filter-label" for="login-password">Password</label>
          <input type="password" id="login-password" class="input-control" autocomplete="current-password" style="width: 100%;" onkeydown="if (event.key === 'Enter') handleReconXLogin()">
        </div>
        <div id="login-error" style="color: var(--danger); font-size: 12px; display: none;"></div>
        <button class="btn btn-primary" onclick="handleReconXLogin()" style="width: 100%; justify-content: center;">
          <i class="fa-solid fa-right-to-bracket"></i> Sign In
        </button>
        ${signInOptions.firebase ? `
        <button class="btn btn-secondary" onclick="handleFirebaseLogin()" style="width: 100%; justify-content: center;">
          <i class="fa-brands fa-google"></i> Sign in with Google
        </button>` : ''}
      </div>
      <p style="font-size: 12px; color: var(--text-dim);">Forgot your password? Ask a Super Admin to set a new one from <strong>User &amp; Roles</strong>.</p>
    </div>
  `;
  openModal('Sign in to ReconX', content, '<span style="font-size: 12px; color: var(--text-dim);">Sign in to continue</span>');

  const closeBtn = document.querySelector('.modal-header .btn-icon');
  if (closeBtn && !state.token) closeBtn.style.display = 'none';
  const footerBtn = document.getElementById('modal-footer-actions');
  if (footerBtn) footerBtn.innerHTML = '';
  setTimeout(() => document.getElementById('login-username')?.focus(), 50);
}

// Any signed-in user can change their own password (topbar name -> Change password)
function openChangePasswordModal() {
  const min = signInOptions.min_password_length || 8;
  const html = `
    <div style="display: flex; flex-direction: column; gap: 12px; max-width: 420px;">
      <div>
        <label class="filter-label" for="pwd-current">Current password</label>
        <input type="password" class="input-control" id="pwd-current" autocomplete="current-password" style="width: 100%;">
      </div>
      <div>
        <label class="filter-label" for="pwd-new">New password (at least ${min} characters)</label>
        <input type="password" class="input-control" id="pwd-new" autocomplete="new-password" style="width: 100%;">
      </div>
      <div>
        <label class="filter-label" for="pwd-confirm">Confirm new password</label>
        <input type="password" class="input-control" id="pwd-confirm" autocomplete="new-password" style="width: 100%;" onkeydown="if (event.key === 'Enter') submitChangePassword()">
      </div>
    </div>`;
  const footer = `
    <button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
    <button class="btn btn-primary" onclick="submitChangePassword()"><i class="fa-solid fa-key"></i> Change Password</button>`;
  openModal('Change my password', html, footer);
}

async function submitChangePassword() {
  const current = document.getElementById('pwd-current').value;
  const next = document.getElementById('pwd-new').value;
  const confirmPwd = document.getElementById('pwd-confirm').value;
  const min = signInOptions.min_password_length || 8;
  if (!current || !next) {
    showToast('Fill in your current and new password.', 'error');
    return;
  }
  if (next.length < min) {
    showToast(`New password must be at least ${min} characters.`, 'error');
    return;
  }
  if (next !== confirmPwd) {
    showToast('The new passwords do not match.', 'error');
    return;
  }
  const res = await apiRequest('/api/auth/password', 'PUT', { old_password: current, new_password: next });
  if (res) {
    showToast('Password changed', 'success');
    closeModal();
  }
}

window.handleDemoLogin = async () => {
  const errorDiv = document.getElementById('login-error');
  try {
    const res = await fetch('/api/auth/demo-login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' }
    });
    const json = await res.json();
    if (!res.ok) throw new Error(json.error || 'Demo login failed');
    
    state.token = json.token;
    state.currentUser = json.user;
    localStorage.setItem('reconx_jwt', state.token);
    localStorage.setItem('reconx_user', JSON.stringify(state.currentUser));
    
    updateUserProfileDisplay();
    loadNotificationBadge();
    refreshOpenExceptionBadge();
    closeModal();
    showToast(`Signed in as ${json.user.full_name} (${json.user.role})`, 'success');
    navigateTo(state.currentView || 'dashboard');
  } catch (err) {
    if (errorDiv) {
      errorDiv.innerText = err.message;
      errorDiv.style.display = 'block';
    }
    showToast(err.message, 'error');
  }
};

window.handleReconXLogin = async () => {
  const username = document.getElementById('login-username').value.trim();
  const password = document.getElementById('login-password').value;
  const errorDiv = document.getElementById('login-error');
  
  if (!username || !password) {
    if (errorDiv) {
      errorDiv.innerText = "Please enter username and password.";
      errorDiv.style.display = 'block';
    }
    return;
  }
  
  try {
    const res = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });
    const json = await res.json();
    if (!res.ok) throw new Error(json.error || 'Invalid credentials');
    
    state.token = json.token;
    state.currentUser = json.user;
    localStorage.setItem('reconx_jwt', state.token);
    localStorage.setItem('reconx_user', JSON.stringify(state.currentUser));
    
    updateUserProfileDisplay();
    loadNotificationBadge();
    refreshOpenExceptionBadge();
    closeModal();
    showToast(`Signed in successfully as ${json.user.full_name}`, 'success');
    navigateTo(state.currentView || 'dashboard');
  } catch (err) {
    if (errorDiv) {
      errorDiv.innerText = err.message;
      errorDiv.style.display = 'block';
    }
    showToast(err.message, 'error');
  }
};

window.handleFirebaseLogin = async () => {
  const emailInput = document.getElementById('login-username');
  const passwordInput = document.getElementById('login-password');
  const email = emailInput ? emailInput.value.trim() : '';
  const password = passwordInput ? passwordInput.value : '';
  const errorDiv = document.getElementById('login-error');
  
  if (!email || !password) {
    if (errorDiv) {
      errorDiv.innerText = "Please enter email and password for Firebase Auth.";
      errorDiv.style.display = 'block';
    }
    return;
  }
  
  if (errorDiv) errorDiv.style.display = 'none';
  const firebaseAuth = window.firebaseAuth;
  if (!firebaseAuth) {
    showToast('Firebase Auth SDK is not connected. Use Database Login instead.', 'error');
    return;
  }
  
  let { user, error } = await firebaseAuth.login(email, password);
  if (error) {
     const regResult = await firebaseAuth.register(email, password);
     user = regResult.user;
     error = regResult.error;
  }
  
  if (error) {
    if (errorDiv) {
      errorDiv.innerText = "Firebase Error: " + error;
      errorDiv.style.display = 'block';
    }
    showToast(error, 'error');
  } else {
    showToast('Signed in via Firebase successfully', 'success');
  }
};

// Notification Bell & Center Helper
// Sidebar badge: all open (not Resolved/Closed) exceptions, independent of any page filter
async function refreshOpenExceptionBadge() {
  try {
    const res = await fetch('/api/reports/dashboard?period=all_time', { headers: { 'Authorization': `Bearer ${state.token}` } });
    if (!res.ok) return;
    const json = await res.json();
    const badge = document.getElementById('sidebar-open-exc-count');
    if (!badge) return;
    const open = json.kpis.open_exceptions;
    badge.innerText = open;
    badge.style.display = open ? '' : 'none';
  } catch (e) {
    console.warn('Failed to refresh exception badge:', e);
  }
}

async function loadNotificationBadge() {
  if (!state.token) return;
  try {
    const res = await apiRequest('/api/notifications');
    if (res && res.unread_count > 0) {
      const badge = document.getElementById('notif-badge');
      if (badge) {
        badge.innerText = res.unread_count;
        badge.style.display = 'inline-block';
      }
    }
  } catch (e) {
    console.warn('Failed to load notification badge:', e);
  }
}

async function openNotificationsModal() {
  openModal('System Notifications', '<div style="text-align: center; padding: 20px;"><i class="fa-solid fa-spinner fa-spin"></i> Loading notifications...</div>');
  const res = await apiRequest('/api/notifications');
  if (!res) return;

  const notifs = res.notifications || [];
  let html = '';
  if (notifs.length === 0) {
    html = `<p style="text-align: center; color: var(--text-dim); padding: 20px;">No notifications yet.</p>`;
  } else {
    html = `
      <div style="display: flex; flex-direction: column; gap: 10px; max-height: 350px; overflow-y: auto;">
        ${notifs.map(n => `
          <div style="background: var(--bg-sidebar); border: 1px solid var(--border-color); padding: 12px; border-radius: 8px;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px;">
              <strong style="color: var(--primary); font-size: 13px;">${n.title}</strong>
              <span style="font-size: 11px; color: var(--text-dim);">${n.created_at || ''}</span>
            </div>
            <p style="font-size: 12px; color: var(--text-muted);">${n.message}</p>
          </div>
        `).join('')}
      </div>
    `;
  }

  const footer = `
    <button class="btn btn-secondary" onclick="markAllNotificationsRead()"><i class="fa-solid fa-check"></i> Mark All as Read</button>
    <button class="btn btn-primary" onclick="closeModal()">Close</button>
  `;
  openModal('System Notifications', html, footer);
}

async function markAllNotificationsRead() {
  await apiRequest('/api/notifications/read-all', 'PUT');
  const badge = document.getElementById('notif-badge');
  if (badge) badge.style.display = 'none';
  closeModal();
  showToast('Notifications marked as read', 'info');
}

function updateUserProfileDisplay() {
  if (state.currentUser) {
    document.getElementById('topbar-user-fullname').innerText = state.currentUser.full_name || state.currentUser.username;
    document.getElementById('topbar-user-role').innerText = (state.currentUser.role || 'user').replace(/_/g, ' ');
    
    const initials = (state.currentUser.full_name || 'Admin').split(' ').map(n => n[0]).join('').substring(0, 2);
    document.getElementById('user-avatar-initials').innerText = initials;
  }
}

async function logoutUser() {
  localStorage.removeItem('reconx_jwt');
  localStorage.removeItem('reconx_user');
  state.token = '';
  state.currentUser = null;
  if (window.firebaseAuth) {
    try {
      await window.firebaseAuth.logout();
    } catch (e) {}
  }
  document.getElementById('topbar-user-fullname').innerText = 'Not signed in';
  document.getElementById('topbar-user-role').innerText = '';
  document.getElementById('user-avatar-initials').innerText = '--';
  // Don't leave the previous user's data on screen behind the sign-in box
  document.getElementById('view-content').innerHTML = '';
  const badge = document.getElementById('sidebar-open-exc-count');
  if (badge) badge.style.display = 'none';
  await loadSignInOptions();
  showLoginModal();
}

// Navigation & SPA Router
function navigateTo(viewName) {
  state.currentView = viewName;
  document.querySelectorAll('.nav-item').forEach(item => {
    if (item.getAttribute('data-view') === viewName) {
      item.classList.add('active');
    } else {
      item.classList.remove('active');
    }
  });

  const renderers = {
    dashboard: renderDashboardView,
    transactions: renderTransactionsView,
    ingestion: renderIngestionView,
    reconciliation: renderReconciliationView,
    exceptions: renderExceptionsView,
    rules: renderRulesView,
    reports: renderReportsView,
    audit: renderAuditView,
    users: renderUsersView,
    settings: renderSettingsView
  };

  const renderer = renderers[viewName] || renderDashboardView;
  renderer();
}

// Init Event Listeners
document.addEventListener('DOMContentLoaded', async () => {
  await autoLoginAsAdmin();
  
  // Nav Click Listeners
  document.querySelectorAll('.nav-item').forEach(item => {
    item.addEventListener('click', (e) => {
      e.preventDefault();
      const view = item.getAttribute('data-view');
      navigateTo(view);
    });
  });

  // Logout Button
  document.getElementById('btn-logout').addEventListener('click', logoutUser);

  // Notification Bell Click
  const notifBell = document.getElementById('notif-bell');
  if (notifBell) {
    notifBell.addEventListener('click', openNotificationsModal);
  }

  // Global Search Input (Search on Enter)
  const globalSearch = document.getElementById('global-search-input');
  if (globalSearch) {
    globalSearch.addEventListener('keypress', (e) => {
      if (e.key === 'Enter') {
        const val = globalSearch.value.trim();
        if (typeof txnState !== 'undefined') {
          txnState.search = val;
          txnState.page = 1;
        }
        navigateTo('transactions');
      }
    });
  }

  // Initial View Load (only once signed in; otherwise the sign-in box is showing and
  // a successful sign-in opens the dashboard)
  if (state.token) navigateTo('dashboard');
});

