from flask import Blueprint, request, jsonify, g
from auth import require_auth, require_role
from database import get_db
from exception_engine import update_sla_statuses, get_ageing_bucket
from ai_assistant import analyze_exception_root_cause
from audit import log_audit_event
from config import Config
from datetime import datetime

exception_bp = Blueprint('exceptions', __name__, url_prefix='/api/exceptions')

EXCEPTION_STATUSES = ['New', 'Open', 'Investigating', 'Pending Info', 'Pending Approval', 'Resolved', 'Closed']


def sync_duplicate_pair(cursor, exc: dict, settled: bool) -> int:
    """
    A 'Duplicate Transaction' exception sits on the copy of an entry posted twice. The original
    entry was matched to its counterpart but held as 'Possible Duplicate' until someone confirms
    the copy. Settling the exception (Resolved/Closed) turns that pair into a normal Matched pair;
    reopening it puts the pair back on hold. Returns the number of pairs changed.
    """
    if exc.get('exception_type') != 'Duplicate Transaction' or not exc.get('transaction_id'):
        return 0
    copy = cursor.execute("SELECT * FROM transactions WHERE id = ?", (exc['transaction_id'],)).fetchone()
    if not copy:
        return 0
    from_status, to_status = ('Possible Duplicate', 'Matched') if settled else ('Matched', 'Possible Duplicate')
    # The original: same system, reference, amount and date as the copy
    originals = cursor.execute("""
        SELECT id FROM transactions
        WHERE id != ? AND source_id = ? AND COALESCE(ref_number, '') = COALESCE(?, '')
          AND ABS(amount - ?) < 0.005 AND substr(txn_date, 1, 10) = substr(?, 1, 10) AND status = ?
    """, (copy['id'], copy['source_id'], copy['ref_number'], copy['amount'], copy['txn_date'], from_status)).fetchall()
    changed = 0
    for orig in originals:
        pair = cursor.execute("""
            SELECT id, source_a_id, source_b_id FROM reconciliation_results
            WHERE (source_a_id = ? OR source_b_id = ?) AND source_b_id IS NOT NULL AND match_status = ?
            ORDER BY id DESC LIMIT 1
        """, (orig['id'], orig['id'], from_status)).fetchone()
        if not pair:
            continue
        note = (f"Duplicate copy settled via {exc['exception_code']}" if settled
                else 'Matched, but the same entry was posted more than once on one side')
        cursor.execute("UPDATE reconciliation_results SET match_status = ?, notes = ? WHERE id = ?", (to_status, note, pair['id']))
        cursor.execute("UPDATE transactions SET status = ? WHERE id IN (?, ?)", (to_status, pair['source_a_id'], pair['source_b_id']))
        changed += 1
    return changed

@exception_bp.route('', methods=['GET'])
@require_auth
def get_exceptions():
    """
    List, filter, and paginate exceptions.
    Quick filters: my_exceptions, critical, high_priority, sla_breached, due_today, unassigned, pending_approval.
    """
    update_sla_statuses() # Recalculate SLA statuses
    
    page = int(request.args.get('page', 1))
    limit = int(request.args.get('limit', 25))
    offset = (page - 1) * limit
    
    quick_filter = request.args.get('filter')
    status = request.args.get('status')
    priority = request.args.get('priority')
    search = request.args.get('search', '').strip()
    
    conn = get_db()
    cursor = conn.cursor()
    
    where = ["1=1"]
    params = []
    
    if quick_filter == 'my_exceptions':
        where.append("e.owner_id = ?")
        params.append(g.current_user['id'])
    elif quick_filter == 'critical':
        where.append("e.priority = 'Critical'")
    elif quick_filter == 'high_priority':
        where.append("e.priority IN ('Critical', 'High')")
    elif quick_filter == 'sla_breached':
        where.append("e.sla_status = 'SLA Breached'")
    elif quick_filter == 'unassigned':
        where.append("e.owner_id IS NULL")
    elif quick_filter == 'pending_approval':
        where.append("e.approval_status = 'Pending Approval'")

    if status:
        where.append("e.status = ?")
        params.append(status)
        
    if priority:
        where.append("e.priority = ?")
        params.append(priority)
        
    if search:
        where.append("(e.exception_code LIKE ? OR e.description LIKE ? OR t.external_txn_id LIKE ? OR t.counterparty LIKE ?)")
        s_pat = f"%{search}%"
        params.extend([s_pat] * 4)

    where_sql = " AND ".join(where)

    cursor.execute(f"SELECT COUNT(*) as total FROM exceptions e LEFT JOIN transactions t ON e.transaction_id = t.id WHERE {where_sql}", params)
    total_records = cursor.fetchone()['total']

    query = f"""
        SELECT e.*, 
               u.full_name as owner_name, u.username as owner_username,
               t.external_txn_id, t.ref_number, t.txn_date, t.counterparty, t.amount as txn_amount,
               r.match_status
        FROM exceptions e
        LEFT JOIN users u ON e.owner_id = u.id
        LEFT JOIN transactions t ON e.transaction_id = t.id
        LEFT JOIN reconciliation_results r ON e.recon_result_id = r.id
        WHERE {where_sql}
        ORDER BY CASE e.priority 
            WHEN 'Critical' THEN 1 
            WHEN 'High' THEN 2 
            WHEN 'Medium' THEN 3 
            ELSE 4 END, e.id DESC
        LIMIT ? OFFSET ?
    """
    params.extend([limit, offset])
    cursor.execute(query, params)
    exceptions = []
    for row in cursor.fetchall():
        item = dict(row)
        item['ageing_bucket'] = get_ageing_bucket(item.get('ageing_days', 0))
        exceptions.append(item)

    conn.close()
    return jsonify({
        'exceptions': exceptions,
        'pagination': {
            'total': total_records,
            'page': page,
            'limit': limit,
            'total_pages': (total_records + limit - 1) // limit
        }
    })

@exception_bp.route('/<int:exc_id>', methods=['GET'])
@require_auth
def get_exception_detail(exc_id):
    """
    Fetch full detail for exception view drawer, including activity timeline, comments, AI suggestions.
    """
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT e.*, 
               u.full_name as owner_name, u.email as owner_email,
               t.external_txn_id, t.ref_number, t.txn_date, t.amount as txn_amount, t.currency as txn_currency, t.counterparty, t.description as txn_desc,
               s.name as source_name
        FROM exceptions e
        LEFT JOIN users u ON e.owner_id = u.id
        LEFT JOIN transactions t ON e.transaction_id = t.id
        LEFT JOIN transaction_sources s ON t.source_id = s.id
        WHERE e.id = ?
    """, (exc_id,))
    exc = cursor.fetchone()
    
    if not exc:
        conn.close()
        return jsonify({'error': 'Exception record not found'}), 404
        
    exc_dict = dict(exc)
    exc_dict['ageing_bucket'] = get_ageing_bucket(exc_dict.get('ageing_days', 0))

    # Fetch comments
    cursor.execute("""
        SELECT c.*, u.full_name as user_name, u.role as user_role
        FROM exception_comments c
        LEFT JOIN users u ON c.user_id = u.id
        WHERE c.exception_id = ?
        ORDER BY c.id ASC
    """, (exc_id,))
    comments = [dict(row) for row in cursor.fetchall()]

    # Fetch AI Root Cause Recommendation
    ai_recommendation = analyze_exception_root_cause(
        exc_type=exc_dict['exception_type'],
        description=exc_dict['description'],
        amount=exc_dict['amount']
    )

    conn.close()
    return jsonify({
        'exception': exc_dict,
        'comments': comments,
        'ai_recommendation': ai_recommendation
    })

@exception_bp.route('/<int:exc_id>/assign', methods=['PUT'])
@require_auth
@require_role([Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN, Config.ROLE_FINANCE_MANAGER])
def reassign_exception(exc_id):
    data = request.json or {}
    new_owner_id = data.get('owner_id')
    reason = data.get('reason', 'Reassigned by manager')
    
    if not new_owner_id:
        return jsonify({'error': 'New owner ID is required.'}), 400
        
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT owner_id FROM exceptions WHERE id = ?", (exc_id,))
    existing = cursor.fetchone()
    if not existing:
        conn.close()
        return jsonify({'error': 'Exception not found'}), 404
        
    cursor.execute("SELECT id, full_name FROM users WHERE id = ? AND is_active = 1", (new_owner_id,))
    new_owner = cursor.fetchone()
    if not new_owner:
        conn.close()
        return jsonify({'error': 'Selected owner does not exist or is inactive.'}), 400

    prev_owner_id = existing['owner_id']
    if prev_owner_id == new_owner['id']:
        conn.close()
        return jsonify({'message': f"Already assigned to {new_owner['full_name']}"})
    cursor.execute("UPDATE exceptions SET owner_id = ? WHERE id = ?", (new_owner['id'], exc_id))
    
    cursor.execute("""
        INSERT INTO exception_assignments (exception_id, previous_owner_id, new_owner_id, assigned_by, reason)
        VALUES (?, ?, ?, ?, ?)
    """, (exc_id, prev_owner_id, new_owner_id, g.current_user['id'], reason))

    conn.commit()
    conn.close()
    
    log_audit_event(action='REASSIGN_EXCEPTION', entity='exceptions', record_id=str(exc_id), new_value={'new_owner_id': new_owner_id, 'reason': reason})
    return jsonify({'message': 'Exception reassigned successfully'})

@exception_bp.route('/<int:exc_id>/status', methods=['PUT'])
@require_auth
def update_exception_status(exc_id):
    """
    Updates Exception state workflow.
    High value (>= Config.APPROVAL_THRESHOLD, ₹5,00,000) or Critical priority requires Manager Approval before transitioning to Resolved.
    """
    data = request.json or {}
    new_status = data.get('status')
    resolution_summary = data.get('resolution_summary', '')
    root_cause = data.get('root_cause', '')
    
    if not new_status:
        return jsonify({'error': 'Status is required.'}), 400
    if new_status not in EXCEPTION_STATUSES:
        return jsonify({'error': f"Unknown status '{new_status}'. Allowed: {', '.join(EXCEPTION_STATUSES)}."}), 400
        
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM exceptions WHERE id = ?", (exc_id,))
    exc = cursor.fetchone()
    if not exc:
        conn.close()
        return jsonify({'error': 'Exception not found'}), 404
        
    exc_dict = dict(exc)
    if exc_dict['status'] == 'Closed' and new_status != 'Open':
        conn.close()
        return jsonify({'error': 'This exception is closed. Reopen it before making changes.'}), 409
    
    # Check Manager Approval Requirement
    requires_approval = (exc_dict['priority'] == 'Critical' or exc_dict['amount'] >= Config.APPROVAL_THRESHOLD)
    
    if new_status in ['Resolved', 'Closed'] and requires_approval and g.current_user['role'] not in [Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN, Config.ROLE_FINANCE_MANAGER]:
        # Switch to Pending Approval instead of direct resolution
        cursor.execute("""
            UPDATE exceptions 
            SET status = 'Pending Approval', approval_status = 'Pending Approval', root_cause = ?, resolution_summary = ?
            WHERE id = ?
        """, (root_cause, resolution_summary, exc_id))
        
        cursor.execute("""
            INSERT INTO approvals (exception_id, requested_by, proposed_resolution, status, comments)
            VALUES (?, ?, ?, 'Pending Approval', ?)
        """, (exc_id, g.current_user['id'], resolution_summary, f"Root cause: {root_cause}"))
        
        conn.commit()
        conn.close()
        return jsonify({'message': 'Resolution proposed. Exception submitted for Manager Approval.', 'status': 'Pending Approval'})

    # Direct Status Update
    approval_st = exc_dict['approval_status']
    closed_by = exc_dict['closed_by']
    closed_at = exc_dict['closed_at']
    
    if new_status in ('Resolved', 'Closed'):
        closed_by = g.current_user['id']
        closed_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        if new_status == 'Closed':
            approval_st = 'Approved'
    elif new_status == 'Open':  # reopening clears the closure stamp
        closed_by = None
        closed_at = None

    cursor.execute("""
        UPDATE exceptions 
        SET status = ?, root_cause = ?, resolution_summary = ?, approval_status = ?, closed_by = ?, closed_at = ?
        WHERE id = ?
    """, (new_status, root_cause or exc_dict['root_cause'], resolution_summary or exc_dict['resolution_summary'], approval_st, closed_by, closed_at, exc_id))

    was_settled = exc_dict['status'] in ('Resolved', 'Closed')
    now_settled = new_status in ('Resolved', 'Closed')
    if was_settled != now_settled:
        sync_duplicate_pair(cursor, exc_dict, settled=now_settled)

    conn.commit()
    conn.close()
    
    log_audit_event(action='UPDATE_EXCEPTION_STATUS', entity='exceptions', record_id=str(exc_id), previous_value={'status': exc_dict['status']}, new_value={'status': new_status})
    return jsonify({'message': f'Exception status updated to {new_status}'})

@exception_bp.route('/<int:exc_id>/comments', methods=['POST'])
@require_auth
def add_exception_comment(exc_id):
    data = request.json or {}
    comment = data.get('comment')
    
    if not comment:
        return jsonify({'error': 'Comment text is required.'}), 400
        
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("""
        INSERT INTO exception_comments (exception_id, user_id, comment)
        VALUES (?, ?, ?)
    """, (exc_id, g.current_user['id'], comment))
    
    conn.commit()
    conn.close()
    return jsonify({'message': 'Comment added successfully'})

@exception_bp.route('/<int:exc_id>/approve', methods=['POST'])
@require_auth
@require_role([Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN, Config.ROLE_FINANCE_MANAGER, Config.ROLE_REVIEWER])
def approve_exception_resolution(exc_id):
    """
    Approves or rejects a proposed exception resolution.
    Accepts: { 'action': 'approve' | 'reject', 'comments': '...' }
    """
    data = request.json or {}
    action = data.get('action', 'approve').lower()
    comments = data.get('comments', '')
    
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM exceptions WHERE id = ?", (exc_id,))
    exc = cursor.fetchone()
    if not exc:
        conn.close()
        return jsonify({'error': 'Exception not found'}), 404
        
    exc_dict = dict(exc)
    
    if action == 'approve':
        new_status = 'Resolved'
        approval_status = 'Approved'
        cursor.execute("""
            UPDATE exceptions 
            SET status = ?, approval_status = ?, closed_at = CURRENT_TIMESTAMP, closed_by = ?
            WHERE id = ?
        """, (new_status, approval_status, g.current_user['id'], exc_id))
        
        cursor.execute("""
            UPDATE approvals 
            SET status = 'Approved', approved_by = ?, acted_at = CURRENT_TIMESTAMP, comments = COALESCE(?, comments)
            WHERE exception_id = ? AND status = 'Pending Approval'
        """, (g.current_user['id'], comments, exc_id))

        if exc_dict['status'] not in ('Resolved', 'Closed'):
            sync_duplicate_pair(cursor, exc_dict, settled=True)

        message = 'Exception resolution approved successfully.'
        log_action = 'APPROVE_EXCEPTION_RESOLUTION'
    elif action == 'reject':
        new_status = 'Investigating'
        approval_status = 'Rejected'
        cursor.execute("""
            UPDATE exceptions 
            SET status = ?, approval_status = ?
            WHERE id = ?
        """, (new_status, approval_status, exc_id))
        
        cursor.execute("""
            UPDATE approvals 
            SET status = 'Rejected', approved_by = ?, acted_at = CURRENT_TIMESTAMP, comments = ?
            WHERE exception_id = ? AND status = 'Pending Approval'
        """, (g.current_user['id'], comments or 'Resolution rejected by reviewer.', exc_id))
        
        message = 'Exception resolution rejected. Returned to investigating state.'
        log_action = 'REJECT_EXCEPTION_RESOLUTION'
    else:
        conn.close()
        return jsonify({'error': 'Invalid action. Must be "approve" or "reject".'}), 400
        
    conn.commit()
    conn.close()
    
    log_audit_event(
        action=log_action,
        entity='exceptions',
        record_id=str(exc_id),
        previous_value={'status': exc_dict['status'], 'approval_status': exc_dict['approval_status']},
        new_value={'status': new_status, 'approval_status': approval_status, 'comments': comments}
    )
    
    return jsonify({'message': message, 'status': new_status, 'approval_status': approval_status})
