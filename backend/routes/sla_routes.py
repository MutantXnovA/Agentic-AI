from flask import Blueprint, request, jsonify
from auth import require_auth, require_role
from database import get_db
from config import Config
from audit import log_audit_event

sla_bp = Blueprint('sla', __name__, url_prefix='/api/sla')

@sla_bp.route('/rules', methods=['GET'])
@require_auth
def get_sla_rules():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM sla_rules ORDER BY allowed_hours ASC")
    rules = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return jsonify({
        'sla_rules': rules,
        # Amount thresholds (in rupees) that decide priority and manager approval; set in config.py
        'thresholds': {
            'currency': Config.DEFAULT_CURRENCY,
            'priority': Config.PRIORITY_THRESHOLDS,
            'approval': Config.APPROVAL_THRESHOLD,
        }
    })

@sla_bp.route('/metrics', methods=['GET'])
@require_auth
def get_sla_metrics():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT 
            COUNT(CASE WHEN sla_status = 'Within SLA' THEN 1 END) as within_sla,
            COUNT(CASE WHEN sla_status = 'At Risk' THEN 1 END) as at_risk,
            COUNT(CASE WHEN sla_status = 'SLA Breached' THEN 1 END) as breached,
            COUNT(*) as total_active
        FROM exceptions
        WHERE status NOT IN ('Closed', 'Resolved')
    """)
    metrics = cursor.fetchone()
    conn.close()
    return jsonify({'metrics': dict(metrics)})

@sla_bp.route('/rules/<int:rule_id>', methods=['PUT'])
@require_auth
@require_role([Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN, Config.ROLE_FINANCE_MANAGER])
def update_sla_rule(rule_id):
    """Edit an SLA target. New exceptions use it for their due date; open ones use it for At Risk."""
    data = request.json or {}
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM sla_rules WHERE id = ?", (rule_id,))
    existing = cursor.fetchone()
    if not existing:
        conn.close()
        return jsonify({'error': 'SLA rule not found'}), 404

    try:
        allowed = int(data.get('allowed_hours', existing['allowed_hours']))
        warning = int(data.get('warning_hours', existing['warning_hours']))
    except (TypeError, ValueError):
        conn.close()
        return jsonify({'error': 'Hours must be whole numbers.'}), 400
    if allowed < 1 or allowed > 24 * 90:
        conn.close()
        return jsonify({'error': 'Target resolution must be between 1 hour and 90 days.'}), 400
    if warning < 0 or warning >= allowed:
        conn.close()
        return jsonify({'error': 'Warning hours must be at least 0 and less than the target resolution hours.'}), 400

    email = (data.get('escalation_email', existing['escalation_email']) or '').strip()
    if email and ('@' not in email or ' ' in email):
        conn.close()
        return jsonify({'error': 'Escalation email is not a valid address.'}), 400

    cursor.execute("UPDATE sla_rules SET allowed_hours = ?, warning_hours = ?, escalation_email = ? WHERE id = ?",
                   (allowed, warning, email, rule_id))
    conn.commit()
    conn.close()

    log_audit_event(action='UPDATE_SLA_RULE', entity='sla_rules', record_id=str(rule_id),
                    previous_value=dict(existing),
                    new_value={'allowed_hours': allowed, 'warning_hours': warning, 'escalation_email': email})
    return jsonify({'message': f"SLA target for {existing['priority']} updated"})
