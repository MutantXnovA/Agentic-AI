import sqlite3
from flask import Blueprint, request, jsonify, g
from auth import require_auth, require_role, hash_password
from database import get_db
from audit import log_audit_event
from config import Config

user_bp = Blueprint('users', __name__, url_prefix='/api/users')

@user_bp.route('', methods=['GET'])
@require_auth
def list_users():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, username, email, full_name, role, department, is_active, created_at 
        FROM users 
        ORDER BY is_active DESC, id ASC
    """)
    users = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return jsonify({'users': users, 'roles': Config.ROLES_LIST})

@user_bp.route('', methods=['POST'])
@require_auth
@require_role([Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN])
def create_user():
    data = request.json or {}
    username = data.get('username')
    email = data.get('email')
    password = data.get('password')
    full_name = data.get('full_name')
    role = data.get('role', Config.ROLE_RECON_ANALYST)
    department = data.get('department', 'Finance')
    
    email = (email or '').strip() or None  # optional
    if not username or not password or not full_name:
        return jsonify({'error': 'Username, password, and full name are required.'}), 400
    if role not in Config.ROLES_LIST:
        return jsonify({'error': f"Unknown role '{role}'."}), 400
    if email and ('@' not in email or ' ' in email):
        return jsonify({'error': 'Enter a valid email address, or leave it blank.'}), 400
    if len(password) < 8:
        return jsonify({'error': 'Password must be at least 8 characters.'}), 400

    phash, salt = hash_password(password)

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO users (username, email, password_hash, salt, full_name, role, department)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (username.strip(), email, phash, salt, full_name.strip(), role, department))
        new_id = cursor.lastrowid
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({'error': 'A user with that username or email already exists.'}), 409
    except Exception as e:
        conn.close()
        return jsonify({'error': f'Failed to create user: {str(e)}'}), 400
        
    conn.close()
    log_audit_event(action='CREATE_USER', entity='users', record_id=str(new_id), new_value={'username': username, 'role': role})
    return jsonify({'message': 'User created successfully', 'id': new_id}), 201

@user_bp.route('/<int:user_id>', methods=['PUT'])
@require_auth
@require_role([Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN])
def update_user(user_id):
    data = request.json or {}
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
    existing = cursor.fetchone()
    if not existing:
        conn.close()
        return jsonify({'error': 'User not found'}), 404
        
    role = data.get('role', existing['role'])
    full_name = data.get('full_name', existing['full_name'])
    department = data.get('department', existing['department'])
    is_active = 1 if data.get('is_active', existing['is_active']) else 0

    if role not in Config.ROLES_LIST:
        conn.close()
        return jsonify({'error': f"Unknown role '{role}'."}), 400
    if user_id == g.current_user['id'] and (not is_active or role != existing['role']):
        conn.close()
        return jsonify({'error': 'You cannot deactivate your own account or change your own role.'}), 400

    cursor.execute("""
        UPDATE users SET role = ?, full_name = ?, department = ?, is_active = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (role, full_name, department, is_active, user_id))
    
    conn.commit()
    conn.close()
    
    log_audit_event(
        action='UPDATE_USER', 
        entity='users', 
        record_id=str(user_id), 
        previous_value=dict(existing), 
        new_value={'role': role, 'full_name': full_name, 'is_active': is_active}
    )
    
    return jsonify({'message': 'User updated successfully'})


@user_bp.route('/<int:user_id>/password', methods=['PUT'])
@require_auth
@require_role([Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN])
def set_user_password(user_id):
    """An administrator sets a new (temporary) password for another user, e.g. a forgotten one."""
    if user_id == g.current_user['id']:
        return jsonify({'error': 'Use "Change my password" for your own account.'}), 400
    new_pwd = (request.json or {}).get('new_password') or ''
    if len(new_pwd) < Config.MIN_PASSWORD_LENGTH:
        return jsonify({'error': f'Password must be at least {Config.MIN_PASSWORD_LENGTH} characters.'}), 400

    conn = get_db()
    cursor = conn.cursor()
    target = cursor.execute("SELECT id, username FROM users WHERE id = ?", (user_id,)).fetchone()
    if not target:
        conn.close()
        return jsonify({'error': 'User not found'}), 404
    phash, salt = hash_password(new_pwd)
    cursor.execute("UPDATE users SET password_hash = ?, salt = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (phash, salt, user_id))
    conn.commit()
    conn.close()
    log_audit_event(action='SET_USER_PASSWORD', entity='users', record_id=str(user_id), new_value={'username': target['username']})
    return jsonify({'message': f"Password set for {target['username']}. Ask them to change it after signing in."})
