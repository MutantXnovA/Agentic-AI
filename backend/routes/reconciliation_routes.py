import uuid
from datetime import datetime
from flask import Blueprint, request, jsonify, g
from auth import require_auth, require_role
from database import get_db
from reconciliation_engine import run_reconciliation
from audit import log_audit_event
from config import Config

recon_bp = Blueprint('reconciliation', __name__, url_prefix='/api/reconciliation')

@recon_bp.route('/run', methods=['POST'])
@require_auth
@require_role([Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN, Config.ROLE_FINANCE_MANAGER, Config.ROLE_RECON_ANALYST])
def trigger_reconciliation():
    """
    Triggers automated multi-pass reconciliation engine.
    """
    data = request.json or {}
    source_a_id = data.get('source_a_id')
    source_b_id = data.get('source_b_id')

    if source_a_id or source_b_id:
        if not (source_a_id and source_b_id):
            return jsonify({'error': 'Choose both Source A and Source B.'}), 400
        if str(source_a_id) == str(source_b_id):
            return jsonify({'error': 'Source A and Source B must be different systems.'}), 400

    conn = get_db()
    pending_sources = [r[0] for r in conn.execute("SELECT DISTINCT source_id FROM transactions WHERE is_matched = 0")]
    conn.close()
    if not pending_sources:
        return jsonify({'error': 'There are no unmatched transactions to reconcile. Import bank and ledger files in Data Ingestion first.'}), 400
    if not source_a_id and len(pending_sources) < 2:
        return jsonify({'error': 'Only one data source has unmatched transactions. Import the file from the other side (e.g. the ledger for a bank statement) before reconciling.'}), 400
    if source_a_id:
        # Comparing against a source with nothing in it would report every entry as missing
        conn = get_db()
        chosen = conn.execute("SELECT id, name FROM transaction_sources WHERE id IN (?, ?) ORDER BY id",
                              (source_a_id, source_b_id)).fetchall()
        conn.close()
        empty = [r['name'] for r in chosen if r['id'] not in pending_sources]
        if empty:
            return jsonify({'error': f"{' and '.join(empty)} has no unmatched transactions. Import its file in Data Ingestion (and check the file was imported under the right source) before reconciling."}), 400

    try:
        summary = run_reconciliation(user_id=g.current_user['id'], source_a_id=source_a_id, source_b_id=source_b_id)
        return jsonify({
            'message': 'Reconciliation run completed successfully',
            'summary': summary
        })
    except Exception as e:
        return jsonify({'error': f'Reconciliation execution failed: {str(e)}'}), 500

@recon_bp.route('/runs', methods=['GET'])
@require_auth
def get_reconciliation_runs():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT r.*, u.username as initiated_by_user
        FROM reconciliation_runs r
        LEFT JOIN users u ON r.initiated_by = u.id
        ORDER BY r.id DESC LIMIT 50
    """)
    runs = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return jsonify({'runs': runs})

@recon_bp.route('/results', methods=['GET'])
@recon_bp.route('/results/<int:run_id>', methods=['GET'])
@require_auth
def get_reconciliation_results(run_id=None):
    if run_id is None:
        run_id = request.args.get('run_id')
    match_status = request.args.get('match_status')
    
    conn = get_db()
    cursor = conn.cursor()
    
    where = ["1=1"]
    params = []
    
    if run_id:
        where.append("r.run_id = ?")
        params.append(run_id)
    if match_status:
        where.append("r.match_status = ?")
        params.append(match_status)
        
    query = f"""
        SELECT r.*, 
               ta.external_txn_id as source_a_ext_id, ta.amount as source_a_amount, ta.currency as source_a_curr, ta.counterparty as source_a_cp, ta.txn_date as source_a_date,
               tb.external_txn_id as source_b_ext_id, tb.amount as source_b_amount, tb.currency as source_b_curr, tb.counterparty as source_b_cp, tb.txn_date as source_b_date,
               ru.rule_name, e.id as exception_id, e.exception_code, e.status as exc_status
        FROM reconciliation_results r
        LEFT JOIN transactions ta ON r.source_a_id = ta.id
        LEFT JOIN transactions tb ON r.source_b_id = tb.id
        LEFT JOIN reconciliation_rules ru ON r.matched_rule_id = ru.id
        LEFT JOIN exceptions e ON r.id = e.recon_result_id
        WHERE {" AND ".join(where)}
        ORDER BY r.id DESC LIMIT 100
    """
    cursor.execute(query, params)
    results = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return jsonify({'results': results})

@recon_bp.route('/manual-match', methods=['POST'])
@require_auth
@require_role([Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN, Config.ROLE_FINANCE_MANAGER, Config.ROLE_RECON_ANALYST])
def manual_match_transactions():
    """
    Allows analysts/managers to manually pair two unmatched transactions.
    """
    data = request.json or {}
    source_a_id = data.get('source_a_id')
    source_b_id = data.get('source_b_id')
    reason = data.get('reason', 'Manual match verified by analyst')
    
    if not source_a_id or not source_b_id:
        return jsonify({'error': 'Both Source A and Source B transaction IDs are required.'}), 400
    try:
        source_a_id, source_b_id = int(source_a_id), int(source_b_id)
    except (TypeError, ValueError):
        return jsonify({'error': 'Transaction IDs must be whole numbers.'}), 400
    if source_a_id == source_b_id:
        return jsonify({'error': 'A transaction cannot be matched with itself. Choose two different transactions.'}), 400

    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM transactions WHERE id IN (?, ?)", (source_a_id, source_b_id))
    txns = {row['id']: dict(row) for row in cursor.fetchall()}
    missing = [str(i) for i in (source_a_id, source_b_id) if i not in txns]
    if missing:
        conn.close()
        return jsonify({'error': f"Transaction(s) not found: {', '.join(missing)}."}), 404

    txn_a, txn_b = txns[source_a_id], txns[source_b_id]
    if txn_a['source_id'] == txn_b['source_id']:
        conn.close()
        return jsonify({'error': 'Both transactions come from the same data source. Pick one from Source A and one from Source B.'}), 400
    already = [t['external_txn_id'] for t in (txn_a, txn_b) if t['is_matched']]
    if already:
        conn.close()
        return jsonify({'error': f"Already matched: {', '.join(already)}. Only unmatched transactions can be manually matched."}), 409

    # Record the manual match under its own run so it is not filed under an unrelated engine run
    run_code = f"MANUAL-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
    cursor.execute("""
        INSERT INTO reconciliation_runs (run_code, initiated_by, started_at, completed_at, total_processed, matched_count, status)
        VALUES (?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 2, 1, 'Completed')
    """, (run_code, g.current_user['id']))
    run_id = cursor.lastrowid

    # Insert reconciliation result
    cursor.execute("""
        INSERT INTO reconciliation_results (run_id, source_a_id, source_b_id, match_status, match_score, notes)
        VALUES (?, ?, ?, 'Manual Match', 100.0, ?)
    """, (run_id, source_a_id, source_b_id, reason))
    recon_res_id = cursor.lastrowid
    
    # Update transactions as matched
    cursor.execute("UPDATE transactions SET is_matched = 1, status = 'Manual Match' WHERE id IN (?, ?)", (source_a_id, source_b_id))
    
    # Close any open exceptions associated with these transactions
    cursor.execute("""
        UPDATE exceptions 
        SET status = 'Resolved', resolution_summary = ?, closed_at = CURRENT_TIMESTAMP, closed_by = ?
        WHERE transaction_id IN (?, ?) AND status NOT IN ('Closed', 'Resolved')
    """, (f"Manually matched: {reason}", g.current_user['id'], source_a_id, source_b_id))

    conn.commit()
    conn.close()
    
    log_audit_event(
        action='MANUAL_TRANSACTION_MATCH',
        entity='reconciliation_results',
        record_id=str(recon_res_id),
        new_value={'source_a_id': source_a_id, 'source_b_id': source_b_id, 'reason': reason}
    )
    
    return jsonify({'message': 'Transactions successfully manually matched.'})
