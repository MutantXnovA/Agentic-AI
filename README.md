<p align="center">
  <h1 align="center">💰 ReconX</h1>
  <p align="center">
    <strong>Enterprise Financial Reconciliation & Exception Management Platform</strong>
  </p>
  <p align="center">
    Automated multi-source transaction matching · AI-powered root cause analysis · SLA-driven exception workflows · Real-time dashboards
  </p>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white" />
  <img src="https://img.shields.io/badge/Flask-2.x-000000?style=for-the-badge&logo=flask&logoColor=white" />
  <img src="https://img.shields.io/badge/Firebase-Auth-FFCA28?style=for-the-badge&logo=firebase&logoColor=black" />
  <img src="https://img.shields.io/badge/SQLite-WAL-003B57?style=for-the-badge&logo=sqlite&logoColor=white" />
  <img src="https://img.shields.io/badge/JavaScript-ES6+-F7DF1E?style=for-the-badge&logo=javascript&logoColor=black" />
  <img src="https://img.shields.io/badge/Chart.js-v4-FF6384?style=for-the-badge&logo=chart.js&logoColor=white" />
</p>

---

## 📸 Screenshots

| Login | Dashboard |
|:---:|:---:|
| ![Login Screen](docs/screenshots/login.png) | ![Dashboard](docs/screenshots/dashboard.png) |

---

## 🏗️ Architecture Overview

```
┌─────────────────────────────────────────────────────────────┐
│                     Frontend (SPA)                          │
│  HTML5 + Vanilla JS + CSS3 (Monochromatic Dark Theme)       │
│  Firebase Auth SDK · Chart.js · Webpack                     │
└────────────────────────┬────────────────────────────────────┘
                         │ REST API (JSON)
                         ▼
┌─────────────────────────────────────────────────────────────┐
│                   Backend (Flask)                            │
│  ┌──────────┐ ┌──────────────┐ ┌─────────────────────────┐  │
│  │ Auth &   │ │ Recon Engine │ │ Exception Engine        │  │
│  │ RBAC     │ │ Multi-pass   │ │ Priority · SLA · Aging  │  │
│  └──────────┘ │ Rule-based   │ └─────────────────────────┘  │
│               │ Fuzzy Match  │ ┌─────────────────────────┐  │
│  ┌──────────┐ └──────────────┘ │ AI Assistant            │  │
│  │ Audit    │ ┌──────────────┐ │ Root Cause Analysis     │  │
│  │ Logger   │ │ Rule Engine  │ │ Anomaly Detection       │  │
│  └──────────┘ └──────────────┘ └─────────────────────────┘  │
└────────────────────────┬────────────────────────────────────┘
                         │
          ┌──────────────┼──────────────┐
          ▼              ▼              ▼
   ┌────────────┐ ┌────────────┐ ┌────────────┐
   │  SQLite    │ │  Firebase  │ │  Firebase  │
   │  (WAL)     │ │  Auth      │ │  Firestore │
   │  19 Tables │ │  ID Tokens │ │  (Planned) │
   └────────────┘ └────────────┘ └────────────┘
```

---

## ✨ Key Features

### 🔄 Reconciliation Engine
- **Multi-pass rule-based matching** — configurable priority-ordered rules evaluate transaction pairs across data sources
- **Fuzzy matching** — threshold-based string similarity on references, descriptions, and counterparty fields
- **Configurable tolerances** — date tolerance (days), amount tolerance (absolute), and currency matching
- **Automatic discrepancy detection** — Amount Mismatch, Date Mismatch, Missing in Source A/B

### 🚨 Exception Management
- **Auto-generated exceptions** from reconciliation discrepancies
- **Smart priority engine** — Critical / High / Medium / Low based on amount thresholds and exception type
- **SLA tracking** — automatic due date calculation (Critical: 4h, High: 24h, Medium: 3d, Low: 7d)
- **SLA status monitoring** — Within SLA → At Risk → SLA Breached
- **Ageing buckets** — 0–1 Days, 2–3 Days, 4–7 Days, 8–15 Days, 16–30 Days, 30+ Days
- **Full lifecycle workflow** — New → Open → Investigating → Pending Info → Pending Approval → Resolved → Closed
- **Approval workflows** — submit resolution proposals for manager sign-off
- **Assignment & escalation** — load-balanced auto-assignment to analysts + manual reassignment

### 🤖 AI Assistant
- **Root cause analysis** — rule-guided inference engine for exception diagnosis (Missing Transaction, Amount Mismatch, Duplicate, Currency Mismatch, Failed Payment)
- **Resolution recommendations** — standard suggested root cause and fix for each exception type
- **Anomaly detection** — identifies unusual round-amount transactions above $5,000 thresholds

### 📊 Reporting & Analytics
- **Real-time dashboard** — KPI cards (Total Volume, Reconciled %, Unmatched, Exceptions, Critical count)
- **Interactive charts** — Donut chart for reconciliation status breakdown (Chart.js)
- **Reconciliation run history** — detailed per-run results with matched/unmatched/exception counts
- **Exportable reports** — dashboard data and reconciliation summaries

### 📥 Data Ingestion
- **JSON file upload** — batch import transactions from external sources
- **Validation & deduplication** — rejects invalid records, detects duplicate transaction IDs
- **Import audit trail** — batch tracking with accepted/rejected/duplicate record counts

### 🔐 Authentication & Authorization
- **Firebase Authentication** — email/password authentication with Firebase ID token verification
- **Role-Based Access Control (RBAC)** — 7-tier role hierarchy with granular route permissions
- **Auto-provisioning** — new Firebase users are automatically created in the local database
- **JWT tokens** — signed session tokens with configurable expiration

### 📝 Audit Trail
- **Immutable audit log** — every critical action is logged with before/after state snapshots
- **Full traceability** — user, action, entity, record ID, timestamp, and IP address
- **Compliance ready** — supports SOX, PCI-DSS, and internal audit requirements

### 🔔 Notifications
- **In-app notification system** — real-time alerts for exception assignments, SLA warnings, and approvals
- **Contextual links** — each notification links directly to the relevant exception or record

---

## 🗂️ Project Structure

```
agent finance/
├── backend/
│   ├── app.py                     # Flask application factory & route registration
│   ├── config.py                  # Configuration (roles, SLA defaults, paths)
│   ├── database.py                # SQLite schema (19 tables) & connection manager
│   ├── auth.py                    # Firebase Auth + JWT + RBAC decorators
│   ├── reconciliation_engine.py   # Multi-pass transaction matching engine
│   ├── exception_engine.py        # Exception creation, priority calc, SLA engine
│   ├── rule_engine.py             # Match rule evaluation (fuzzy, tolerance-based)
│   ├── ai_assistant.py            # AI root cause analysis & anomaly detection
│   ├── audit.py                   # Immutable audit event logger
│   ├── seed_data.py               # Demo data seeder (users, transactions, rules)
│   ├── migrate_to_firestore.py    # Firestore migration utility
│   └── routes/
│       ├── auth_routes.py         # POST /api/auth/login, /register, /verify
│       ├── user_routes.py         # GET/PUT /api/users, role management
│       ├── transaction_routes.py  # GET /api/transactions (paginated, filterable)
│       ├── ingestion_routes.py    # POST /api/ingest (JSON file upload)
│       ├── reconciliation_routes.py # POST /api/reconciliation/run, GET /results
│       ├── rules_routes.py        # CRUD /api/rules (match rule configuration)
│       ├── exception_routes.py    # GET/PUT /api/exceptions, workflow actions
│       ├── sla_routes.py          # GET/PUT /api/sla (SLA rule configuration)
│       ├── report_routes.py       # GET /api/reports/dashboard, /summary
│       ├── audit_routes.py        # GET /api/audit (immutable log viewer)
│       └── notification_routes.py # GET/PUT /api/notifications
├── frontend/
│   ├── index.html                 # Single Page Application shell
│   ├── css/
│   │   └── styles.css             # Monochromatic dark theme (glassmorphism)
│   ├── js/
│   │   ├── app.js                 # Core SPA router, auth flow, API client
│   │   ├── auth.js                # Firebase Auth integration (login/register)
│   │   ├── firebase.js            # Firebase SDK initialization & config
│   │   └── views/
│   │       ├── dashboard.js       # KPI cards, charts, real-time metrics
│   │       ├── transactions.js    # Transaction list (search, filter, paginate)
│   │       ├── ingestion.js       # File upload & batch import UI
│   │       ├── reconciliation.js  # Run reconciliation & view results
│   │       ├── exceptions.js      # Exception management workspace
│   │       ├── rules.js           # Match rule configuration interface
│   │       ├── reports.js         # Reporting & analytics views
│   │       ├── audit.js           # Audit log viewer
│   │       ├── users.js           # User & role administration
│   │       └── settings.js        # System settings
│   └── package.json               # Frontend dependencies (Firebase SDK, Webpack)
└── tests/
    ├── test_auth_rbac.py          # Authentication & RBAC unit tests
    ├── test_reconciliation.py     # Reconciliation engine tests
    └── test_exception_workflow.py # Exception lifecycle workflow tests
```

---

## 🗃️ Database Schema

ReconX uses a **19-table normalized SQLite schema** with WAL journaling for concurrent access:

| Table | Purpose |
|-------|---------|
| `users` | User accounts with hashed passwords & role assignments |
| `roles` | Role definitions |
| `permissions` | Granular role → resource → action permission mappings |
| `entities` | Business entities / legal entities |
| `accounts` | Bank accounts linked to entities |
| `transaction_sources` | Data source definitions (ERP, Bank, Gateway) |
| `import_batches` | File upload batch tracking with validation stats |
| `transactions` | Core transaction records with matching status |
| `reconciliation_rules` | Configurable matching rules (priority, tolerances, fields) |
| `reconciliation_runs` | Reconciliation execution history |
| `reconciliation_results` | Per-pair match results (status, score, diffs) |
| `exceptions` | Financial exceptions with priority, SLA, aging |
| `exception_comments` | Threaded discussion on exceptions |
| `exception_attachments` | Supporting document uploads |
| `exception_assignments` | Assignment history & ownership transfers |
| `approvals` | Resolution approval workflow records |
| `sla_rules` | SLA configuration per priority level |
| `audit_logs` | Immutable compliance audit trail |
| `notifications` | In-app user notification queue |

---

## 👥 Role-Based Access Control

| Role | Level | Permissions |
|------|-------|-------------|
| **Super Admin** | 🔴 Full | All system access, user management, system configuration |
| **Finance Admin** | 🟠 High | Manage users, approve exceptions, configure rules & SLA |
| **Finance Manager** | 🟡 High | Approve resolutions, manage exceptions, run reports |
| **Reconciliation Analyst** | 🟢 Standard | Run reconciliation, manage assigned exceptions, data ingestion |
| **Reviewer** | 🔵 Review | Review exceptions, add comments, approve/reject resolutions |
| **Auditor** | 🟣 Audit | Read-only access to all data, audit logs, reports |
| **Read Only** | ⚪ View | View dashboard and transaction data only |

---

## 🚀 Getting Started

### Prerequisites

- **Python 3.10+**
- **Node.js 18+** (for frontend build)
- **Firebase Project** with Authentication enabled (Email/Password provider)

### 1. Clone the Repository

```bash
git clone https://github.com/MutantXnovA/Agentic-AI.git
cd Agentic-AI
```

### 2. Backend Setup

```bash
# Install Python dependencies
pip install flask flask-cors pyjwt firebase-admin

# Add your Firebase service account key
# Download from Firebase Console → Project Settings → Service Accounts
# Save as: backend/serviceAccountKey.json
```

### 3. Frontend Setup

```bash
cd frontend
npm install
cd ..
```

### 4. Configure Firebase

Update `frontend/js/firebase.js` with your Firebase project config:

```javascript
const firebaseConfig = {
  apiKey: "YOUR_API_KEY",
  authDomain: "YOUR_PROJECT.firebaseapp.com",
  projectId: "YOUR_PROJECT_ID",
  storageBucket: "YOUR_PROJECT.firebasestorage.app",
  messagingSenderId: "YOUR_SENDER_ID",
  appId: "YOUR_APP_ID"
};
```

### 5. Run the Application

```bash
cd backend
python app.py
```

The application will be available at **http://127.0.0.1:5000**

> **Note:** The database is automatically initialized with demo data on first run, including sample users, transactions, reconciliation rules, and pre-generated exceptions.

---

## 🔌 API Reference

All API endpoints require a valid Firebase ID token in the `Authorization: Bearer <token>` header.

### Authentication
| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/auth/login` | Authenticate user & return JWT |
| `POST` | `/api/auth/register` | Register new user account |
| `POST` | `/api/auth/verify` | Verify Firebase token validity |

### Transactions & Ingestion
| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/transactions` | List transactions (paginated, filterable) |
| `POST` | `/api/ingest` | Upload & import transaction file (JSON) |

### Reconciliation
| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/reconciliation/run` | Execute reconciliation engine |
| `GET` | `/api/reconciliation/runs` | List reconciliation run history |
| `GET` | `/api/reconciliation/results/:run_id` | Get detailed results for a run |

### Exceptions
| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/exceptions` | List all exceptions (filterable) |
| `PUT` | `/api/exceptions/:id` | Update exception status/assignment |
| `POST` | `/api/exceptions/:id/comment` | Add comment to exception thread |
| `POST` | `/api/exceptions/:id/approve` | Submit/approve resolution |

### Reports & Dashboard
| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/reports/dashboard` | Dashboard KPI metrics & charts |
| `GET` | `/api/reports/summary` | Reconciliation summary report |

### Administration
| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/users` | List all users (admin only) |
| `PUT` | `/api/users/:id` | Update user role/status |
| `GET` | `/api/audit` | View immutable audit logs |
| `GET` | `/api/sla` | Get SLA rule configuration |
| `PUT` | `/api/sla/:id` | Update SLA rules |
| `GET` | `/api/notifications` | Get user notifications |

---

## 🧪 Running Tests

```bash
cd tests
python -m pytest test_auth_rbac.py -v
python -m pytest test_reconciliation.py -v
python -m pytest test_exception_workflow.py -v
```

---

## 🛠️ Tech Stack

| Layer | Technology |
|-------|-----------|
| **Frontend** | HTML5, Vanilla JavaScript (ES6+), CSS3 |
| **UI Theme** | Custom monochromatic dark theme with glassmorphism |
| **Charts** | Chart.js v4 |
| **Auth (Client)** | Firebase Authentication SDK |
| **Backend** | Python 3.10+, Flask 2.x |
| **Auth (Server)** | Firebase Admin SDK (ID token verification) |
| **Database** | SQLite 3 (WAL mode for concurrency) |
| **Session** | JWT (PyJWT) with 24-hour expiration |
| **Build** | Webpack (frontend bundling) |

---

## 📄 License

This project is proprietary and confidential. All rights reserved.

---

## 👨‍💻 Author

**MutantXnovA** — [GitHub](https://github.com/MutantXnovA)

---

<p align="center">
  Built with ❤️ for enterprise financial operations teams
</p>
