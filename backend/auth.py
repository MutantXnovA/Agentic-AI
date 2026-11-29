import os
import hashlib
import secrets
import jwt
from datetime import datetime, timedelta, timezone
from functools import wraps
from flask import request, jsonify, g
from config import Config
from database import get_db

try:  # optional: only used when a Firebase service account key is configured
    import firebase_admin
    from firebase_admin import credentials, auth as firebase_auth
except ImportError:
    firebase_admin = None

# Initialize Firebase Admin App (gracefully handle missing serviceAccountKey.json)
firebase_app = None
try:
    if firebase_admin is None:
        raise ImportError
    firebase_app = firebase_admin.get_app()
except ImportError:
    firebase_app = None
except ValueError:
    key_path = os.path.join(os.path.dirname(__file__), 'serviceAccountKey.json')
    if os.path.exists(key_path):
        try:
            cred = credentials.Certificate(key_path)
            firebase_app = firebase_admin.initialize_app(cred)
            print(f"[Auth] Firebase Admin SDK initialized successfully from {key_path}")
        except Exception as e:
            print(f"[Auth] Warning: Failed to initialize Firebase Admin SDK: {e}")
            firebase_app = None
    else:
        print("[Auth] Notice: backend/serviceAccountKey.json not found. Operating with local JWT authentication.")
        firebase_app = None

def hash_password(password: str, salt: str = None) -> tuple[str, str]:
    """Generates a salted SHA-256 hash for password storage."""
    if not salt:
        salt = secrets.token_hex(16)
    salted_pwd = (password + salt).encode('utf-8')
    pwd_hash = hashlib.sha256(salted_pwd).hexdigest()
    return pwd_hash, salt

def verify_password(password: str, pwd_hash: str, salt: str) -> bool:
    """Verifies a plain password against the stored hash and salt."""
    test_hash, _ = hash_password(password, salt)
    return secrets.compare_digest(test_hash, pwd_hash)

def signing_key() -> str:
    """
    Key for signing login tokens: SECRET_KEY env var or the local key file (see config.py), or,
    on serverless hosts, a random key generated once and kept in the app_settings table so that
    every instance shares it.
    """
    if Config.SECRET_KEY:
        return Config.SECRET_KEY
    conn = get_db()
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('jwt_signing_key', ?)", (secrets.token_hex(32),))
        conn.commit()
        key = conn.execute("SELECT value FROM app_settings WHERE key = 'jwt_signing_key'").fetchone()[0]
    finally:
        conn.close()
    Config.SECRET_KEY = key
    return key


def generate_jwt(user_data: dict) -> str:
    """Generates a signed JWT token valid for Config.JWT_EXPIRATION_HOURS."""
    payload = {
        'id': user_data['id'],
        'username': user_data['username'],
        'email': user_data['email'],
        'role': user_data['role'],
        'full_name': user_data['full_name'],
        'exp': datetime.now(timezone.utc) + timedelta(hours=Config.JWT_EXPIRATION_HOURS),
        'iat': datetime.now(timezone.utc)
    }
    return jwt.encode(payload, signing_key(), algorithm=Config.JWT_ALGORITHM)

def decode_jwt(token: str) -> dict:
    """Decodes and validates a JWT token."""
    try:
        return jwt.decode(token, signing_key(), algorithms=[Config.JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None

def require_auth(f):
    """
    Flask decorator ensuring request has a valid Bearer token.
    Supports both ReconX local JWT tokens and Firebase ID tokens.
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        auth_header = request.headers.get('Authorization')
        token = None
        if auth_header and auth_header.startswith('Bearer '):
            token = auth_header.split(' ')[1]
        
        if not token:
            return jsonify({'error': 'Authentication required. Missing Bearer token.'}), 401
            
        # 1. First attempt to decode as ReconX local JWT token
        payload = decode_jwt(token)
        if payload and 'id' in payload:
            conn = get_db()
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM users WHERE id = ? AND is_active = 1", (payload['id'],))
            user = cursor.fetchone()
            conn.close()
            if user:
                g.current_user = dict(user)
                return f(*args, **kwargs)

        # 2. If not a local JWT, attempt Firebase ID token verification if Firebase Admin is active
        if firebase_app:
            try:
                decoded_token = firebase_auth.verify_id_token(token)
                email = decoded_token.get('email')
                uid = decoded_token.get('uid')
                
                # Look up user in local database
                conn = get_db()
                cursor = conn.cursor()
                cursor.execute("SELECT * FROM users WHERE email = ?", (email,))
                user = cursor.fetchone()
                
                if not user:
                    # Auto-create user if they registered via Firebase
                    username = email.split('@')[0] if email else f"user_{uid[:8]}"
                    full_name = username.capitalize()
                    cursor.execute("""
                        INSERT INTO users (username, email, password_hash, salt, full_name, role, department, is_active)
                        VALUES (?, ?, 'firebase_auth', 'firebase_auth', ?, 'super_admin', 'Finance Operations', 1)
                    """, (username, email, full_name))
                    conn.commit()
                    user_id = cursor.lastrowid
                    
                    cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
                    user = cursor.fetchone()
                    
                conn.close()
                if user and user['is_active']:
                    g.current_user = dict(user)
                    return f(*args, **kwargs)
            except Exception as e:
                return jsonify({'error': f'Invalid or expired token. Details: {str(e)}'}), 401

        return jsonify({'error': 'Invalid or expired token. Please log in again.'}), 401
    return decorated_function

def require_role(allowed_roles: list):
    """Flask decorator restricting route execution to specified roles."""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not hasattr(g, 'current_user') or not g.current_user:
                return jsonify({'error': 'Authentication required'}), 401
            
            user_role = g.current_user.get('role')
            if user_role not in allowed_roles and user_role != Config.ROLE_SUPER_ADMIN:
                return jsonify({
                    'error': f'Permission denied. Role "{user_role}" does not have access to this resource.'
                }), 403
                
            return f(*args, **kwargs)
        return decorated_function
    return decorator
