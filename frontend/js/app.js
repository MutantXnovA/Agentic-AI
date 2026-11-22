/* ==========================================================================
   ReconX Frontend App Core State & API Client
   ========================================================================== */

const state = {
  token: localStorage.getItem('reconx_jwt') || '',
  currentUser: JSON.parse(localStorage.getItem('reconx_user') || 'null'),
  currentView: 'dashboard',
  theme: localStorage.getItem('reconx_theme') || 'dark'
};

// Apply Theme
document.documentElement.setAttribute('data-theme', state.theme);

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
  if (footerHtml) {
    document.getElementById('modal-footer-actions').innerHTML = footerHtml;
  }
  document.getElementById('app-modal').classList.add('active');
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

async function autoLoginAsAdmin() {
  // 1. Check if we already have a valid ReconX session token in localStorage
  if (state.token) {
    try {
      const res = await fetch('/api/auth/me', {
        headers: { 'Authorization': `Bearer ${state.token}` }
      });
      if (res.ok) {
        const json = await res.json();
        state.currentUser = json.user;
        localStorage.setItem('reconx_user', JSON.stringify(state.currentUser));
        updateUserProfileDisplay();
        loadNotificationBadge();
        return;
      }
    } catch (e) {
      console.warn('Existing token validation failed:', e);
    }
  }

  // 2. Automatically log in via Demo Login for immediate, normal app access
  try {
    const res = await fetch('/api/auth/demo-login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' }
    });
    if (res.ok) {
      const json = await res.json();
      state.token = json.token;
      state.currentUser = json.user;
      localStorage.setItem('reconx_jwt', state.token);
      localStorage.setItem('reconx_user', JSON.stringify(state.currentUser));
      updateUserProfileDisplay();
      loadNotificationBadge();
      return;
    }
  } catch (e) {
    console.warn('Auto demo login failed:', e);
  }

  // 3. Fallback to login modal
  showLoginModal();
}

function showLoginModal() {
  const content = `
    <div style="padding: 16px; display: flex; flex-direction: column; gap: 16px;">
      
      <!-- One-Click Demo Mode Banner -->
      <div style="background: linear-gradient(135deg, rgba(99, 102, 241, 0.15), rgba(168, 85, 247, 0.15)); border: 1px solid var(--border-focus); border-radius: 8px; padding: 14px; text-align: center;">
        <h4 style="color: var(--text-main); margin-bottom: 6px;"><i class="fa-solid fa-bolt" style="color: #f59e0b;"></i> Quick Demo Access</h4>
        <p style="color: var(--text-muted); font-size: 12px; margin-bottom: 12px;">Launch instantly as Alexander Wright (Super Admin) with pre-seeded test data.</p>
        <button class="btn btn-primary" onclick="handleDemoLogin()" style="width: 100%; justify-content: center;">
          <i class="fa-solid fa-right-to-bracket"></i> One-Click Demo Login (Super Admin)
        </button>
      </div>

      <div style="display: flex; align-items: center; gap: 10px;">
        <hr style="flex: 1; border: none; border-top: 1px solid var(--border-color);">
        <span style="font-size: 11px; color: var(--text-dim); text-transform: uppercase;">or sign in with credentials</span>
        <hr style="flex: 1; border: none; border-top: 1px solid var(--border-color);">
      </div>

      <!-- ReconX Enterprise Database Login Form -->
      <div style="display: flex; flex-direction: column; gap: 10px;">
        <input type="text" id="login-username" class="input-control" placeholder="Username or Email (e.g. admin)" value="admin" style="width: 100%;">
        <input type="password" id="login-password" class="input-control" placeholder="Password" value="Admin@123" style="width: 100%;">
        <div id="login-error" style="color: #ef4444; font-size: 12px; display: none;"></div>
        
        <div style="display: flex; gap: 8px;">
          <button class="btn btn-secondary" onclick="handleReconXLogin()" style="flex: 1; justify-content: center;">
            <i class="fa-solid fa-database"></i> Database Login
          </button>
          <button class="btn btn-secondary" onclick="handleFirebaseLogin()" style="flex: 1; justify-content: center;">
            <i class="fa-brands fa-google"></i> Firebase Sign In
          </button>
        </div>
      </div>

      <p style="font-size: 11px; color: var(--text-dim); text-align: center; margin-top: 4px;">
        Demo accounts: <code>admin / Admin@123</code> · <code>manager / Manager@123</code> · <code>analyst1 / Analyst@123</code>
      </p>
    </div>
  `;
  openModal('ReconX Enterprise Sign-In', content);
  
  const closeBtn = document.querySelector('.modal-header .btn-icon');
  if (closeBtn && !state.token) closeBtn.style.display = 'none';
  const footerBtn = document.getElementById('modal-footer-actions');
  if (footerBtn) footerBtn.innerHTML = '';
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
    document.getElementById('topbar-user-role').innerText = (state.currentUser.role || 'USER').replace('_', ' ').toUpperCase();
    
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
  document.getElementById('topbar-user-fullname').innerText = 'Not Signed In';
  document.getElementById('topbar-user-role').innerText = 'GUEST';
  document.getElementById('user-avatar-initials').innerText = '--';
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

  // Theme Toggle
  document.getElementById('theme-toggle').addEventListener('click', () => {
    state.theme = state.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', state.theme);
    localStorage.setItem('reconx_theme', state.theme);
  });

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

  // Initial View Load
  navigateTo('dashboard');
});

