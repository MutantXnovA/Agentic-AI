import os
import secrets
import time

# Business time zone for due dates and timestamps. Servers (e.g. Vercel) run on UTC, so pin the
# process to India time. A POSIX rule ('IST-5:30') is used so it works without tz database files.
os.environ['TZ'] = os.environ.get('RECONX_TZ', 'IST-5:30')
if hasattr(time, 'tzset'):  # not available on Windows, where the local clock is used as-is
    time.tzset()

_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_secret_key() -> str:
    """
    Key that signs login tokens. Taken from the SECRET_KEY environment variable, otherwise
    generated once and kept in backend/.secret_key (git-ignored). A fixed key in the source code
    would let anyone who has read the code forge an administrator login.
    """
    if os.environ.get('SECRET_KEY'):
        return os.environ['SECRET_KEY']
    if os.environ.get('VERCEL'):
        # Serverless: no writable disk, and each instance would make its own key (random sign-outs).
        # The key is generated once and stored in the database instead; see auth.signing_key().
        return ''
    path = os.path.join(_BACKEND_DIR, '.secret_key')
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            key = f.read().strip()
        if len(key) >= 32:
            return key
    key = secrets.token_hex(32)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(key)
    return key


def _env_flag(name: str) -> bool:
    return os.environ.get(name, '').strip().lower() in ('1', 'true', 'yes')


class Config:
    SECRET_KEY = _load_secret_key()

    # One-click "demo login" signs in as the built-in admin without a password. Off unless
    # RECONX_DEMO_LOGIN=1 is set (the test suite sets it); real users sign in with a password.
    DEMO_LOGIN_ENABLED = _env_flag('RECONX_DEMO_LOGIN')
    MIN_PASSWORD_LENGTH = 8
    JWT_ALGORITHM = 'HS256'
    JWT_EXPIRATION_HOURS = 24
    
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    DB_PATH = os.environ.get('RECONX_DB_PATH') or os.path.join(BASE_DIR, 'reconx_financial.db')
    # Hosted libSQL database (Turso). When set, it is used instead of the local SQLite file.
    TURSO_DATABASE_URL = os.environ.get('TURSO_DATABASE_URL', '').strip()
    TURSO_AUTH_TOKEN = os.environ.get('TURSO_AUTH_TOKEN', '').strip()
    IS_SERVERLESS = bool(os.environ.get('VERCEL'))
    UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')  # local legacy folder; uploads are now kept in the database
    MAX_CONTENT_LENGTH = 20 * 1024 * 1024  # reject uploads over 20 MB

    # Operating currency: used when an imported file has no currency column
    DEFAULT_CURRENCY = os.environ.get('RECONX_CURRENCY', 'INR')

    # Amount thresholds, in rupees (compared against the exception / transaction amount)
    PRIORITY_THRESHOLDS = {
        'Critical': 1_000_000,  # ₹10,00,000 (10 lakh) and above
        'High': 100_000,        # ₹1,00,000 (1 lakh) and above
        'Medium': 10_000,       # ₹10,000 and above; below this is Low
    }
    APPROVAL_THRESHOLD = 500_000          # ₹5,00,000: analysts need manager sign-off to resolve at or above this
    ANOMALY_ROUND_AMOUNT_MIN = 500_000    # ₹5,00,000: flag suspiciously round amounts from here
    ANOMALY_ROUND_AMOUNT_HIGH = 1_000_000 # ₹10,00,000: round amounts from here are High severity
    ANOMALY_OUTLIER_MIN = 5_000_000       # ₹50,00,000: flag as a high-value outlier

    # Reconciliation engine
    ROUNDING_TOLERANCE = 1.00          # amounts this close (₹1) are treated as equal (paise rounding)
    REFERENCE_PAIR_WINDOW_DAYS = 31    # same-reference entries this far apart are paired as a date mismatch
    SPLIT_WINDOW_DAYS = 5              # parts of a split payment must fall within this many days of the whole
    SPLIT_MAX_PARTS = 3                # one entry may be matched against up to this many entries on the other side
    
    # System Roles
    ROLE_SUPER_ADMIN = 'super_admin'
    ROLE_FINANCE_ADMIN = 'finance_admin'
    ROLE_FINANCE_MANAGER = 'finance_manager'
    ROLE_RECON_ANALYST = 'reconciliation_analyst'
    ROLE_REVIEWER = 'reviewer'
    ROLE_AUDITOR = 'auditor'
    ROLE_READONLY = 'readonly'
    
    ROLES_LIST = [
        ROLE_SUPER_ADMIN,
        ROLE_FINANCE_ADMIN,
        ROLE_FINANCE_MANAGER,
        ROLE_RECON_ANALYST,
        ROLE_REVIEWER,
        ROLE_AUDITOR,
        ROLE_READONLY
    ]
    
    # SLA Defaults (Hours)
    SLA_DEFAULTS = {
        'Critical': 4,
        'High': 24,
        'Medium': 72,  # 3 days
        'Low': 168     # 7 days
    }

if not Config.IS_SERVERLESS:  # read-only filesystem on Vercel
    os.makedirs(Config.UPLOAD_FOLDER, exist_ok=True)
elif not Config.TURSO_DATABASE_URL:
    # Vercel has no persistent disk: a local SQLite file would be lost (or fail to open)
    raise RuntimeError('TURSO_DATABASE_URL (and TURSO_AUTH_TOKEN) environment variables are required on Vercel. '
                       'Add them in Project Settings > Environment Variables.')


def format_inr(amount: float) -> str:
    """₹ with Indian digit grouping: 1234567.5 -> '₹12,34,567.50'."""
    sign = '-' if amount < 0 else ''
    whole, frac = f"{abs(amount):.2f}".split('.')
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ','.join(groups + [tail])
    return f"{sign}₹{whole}.{frac}"
