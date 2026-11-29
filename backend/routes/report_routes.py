import csv
import io
from datetime import datetime, timedelta, timezone
from flask import Blueprint, request, jsonify, Response
from auth import require_auth
from database import get_db
from exception_engine import update_sla_statuses

report_bp = Blueprint('reports', __name__, url_prefix='/api/reports')

# Dashboard period filter -> how far back to look, applied to each record's created_at.
# created_at is written by SQLite's CURRENT_TIMESTAMP, which is UTC, so cut-offs are computed in UTC.
PERIODS = {'today': None, 'last_7_days': 7, 'last_30_days': 30, 'current_month': None, 'all_time': None}


def period_cutoff(period: str):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if period == 'today':
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == 'current_month':
        return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    days = PERIODS.get(period)
    return now - timedelta(days=days) if days else None


@report_bp.route('/dashboard', methods=['GET'])
@require_auth
def get_dashboard_summary():
    """
    Returns enterprise dashboard KPI metrics and chart datasets for the selected period
    (?period=today|last_7_days|last_30_days|current_month|all_time, default all_time).
    """
    period = request.args.get('period', 'all_time')
    if period not in PERIODS:
        return jsonify({'error': f"Unknown period '{period}'."}), 400
    cutoff = period_cutoff(period)
    cutoff_str = cutoff.strftime('%Y-%m-%d %H:%M:%S') if cutoff else '0000-00-00'

    update_sla_statuses()
    conn = get_db()
    cursor = conn.cursor()

    # KPI Metrics. "Reconciled" means fully matched (no difference to investigate); pairs that
    # were matched with an amount/date/direction difference, and duplicates, are counted separately.
    cursor.execute("""
        SELECT COUNT(*) as total, SUM(amount) as total_value,
               COUNT(CASE WHEN status IN ('Matched', 'Manual Match', 'Split Match') THEN 1 END) as matched_count,
               COUNT(CASE WHEN is_matched = 1 AND status NOT IN ('Matched', 'Manual Match', 'Split Match') THEN 1 END) as with_differences_count,
               COUNT(CASE WHEN is_matched = 0 THEN 1 END) as unmatched_count
        FROM transactions WHERE created_at >= ?
    """, (cutoff_str,))
    txn_stats = cursor.fetchone()

    cursor.execute("""
        SELECT COUNT(*) as total_exc,
               COUNT(CASE WHEN priority = 'Critical' AND status NOT IN ('Resolved', 'Closed') THEN 1 END) as critical_cnt,
               COUNT(CASE WHEN status IN ('Resolved', 'Closed') THEN 1 END) as resolved_cnt,
               COUNT(CASE WHEN status NOT IN ('Resolved', 'Closed') THEN 1 END) as open_cnt
        FROM exceptions WHERE created_at >= ?
    """, (cutoff_str,))
    exc_stats = cursor.fetchone()

    # Chart 1: Reconciliation Status Breakdown
    cursor.execute("""
        SELECT match_status, COUNT(*) as count
        FROM reconciliation_results
        WHERE created_at >= ?
        GROUP BY match_status
    """, (cutoff_str,))
    recon_status_chart = [dict(row) for row in cursor.fetchall()]

    # Chart 2: Exception Ageing Breakdown (open exceptions)
    cursor.execute("""
        SELECT
            CASE
                WHEN ageing_days <= 1 THEN '0–1 Days'
                WHEN ageing_days <= 3 THEN '2–3 Days'
                WHEN ageing_days <= 7 THEN '4–7 Days'
                WHEN ageing_days <= 15 THEN '8–15 Days'
                WHEN ageing_days <= 30 THEN '16–30 Days'
                ELSE '30+ Days'
            END as bucket,
            MIN(ageing_days) as sort_key,
            COUNT(*) as count
        FROM exceptions
        WHERE status NOT IN ('Closed', 'Resolved') AND created_at >= ?
        GROUP BY bucket
        ORDER BY sort_key
    """, (cutoff_str,))
    ageing_chart = [{'bucket': r['bucket'], 'count': r['count']} for r in cursor.fetchall()]

    # Chart 3: Open Exceptions by Priority, most urgent first
    cursor.execute("""
        SELECT priority, COUNT(*) as count FROM exceptions
        WHERE status NOT IN ('Closed', 'Resolved') AND created_at >= ?
        GROUP BY priority
        ORDER BY CASE priority WHEN 'Critical' THEN 1 WHEN 'High' THEN 2 WHEN 'Medium' THEN 3 ELSE 4 END
    """, (cutoff_str,))
    priority_chart = [dict(row) for row in cursor.fetchall()]

    # Chart 4: Exceptions by Category / Type
    cursor.execute("""
        SELECT exception_type, COUNT(*) as count FROM exceptions WHERE created_at >= ?
        GROUP BY exception_type ORDER BY count DESC LIMIT 8
    """, (cutoff_str,))
    category_chart = [dict(row) for row in cursor.fetchall()]

    # Chart 5: Open workload by assigned owner
    cursor.execute("""
        SELECT COALESCE(u.full_name, 'Unassigned') as owner_name, COUNT(e.id) as count
        FROM exceptions e
        LEFT JOIN users u ON e.owner_id = u.id
        WHERE e.status NOT IN ('Closed', 'Resolved') AND e.created_at >= ?
        GROUP BY owner_name
        ORDER BY count DESC
    """, (cutoff_str,))
    owner_chart = [dict(row) for row in cursor.fetchall()]

    conn.close()

    total_txns = txn_stats['total'] or 0
    recon_rate = round((txn_stats['matched_count'] / total_txns) * 100.0, 1) if total_txns else 0.0

    return jsonify({
        'period': period,
        'kpis': {
            'total_transactions': total_txns,
            'total_transaction_value': round(txn_stats['total_value'] or 0.0, 2),
            'matched_transactions': txn_stats['matched_count'] or 0,
            'unmatched_transactions': txn_stats['unmatched_count'] or 0,
            'with_differences_transactions': txn_stats['with_differences_count'] or 0,
            'reconciliation_rate': recon_rate,
            'total_exceptions': exc_stats['total_exc'] or 0,
            'critical_exceptions': exc_stats['critical_cnt'] or 0,
            'open_exceptions': exc_stats['open_cnt'] or 0,
            'resolved_exceptions': exc_stats['resolved_cnt'] or 0
        },
        'charts': {
            'reconciliation_status': recon_status_chart,
            'ageing_buckets': ageing_chart,
            'priority_breakdown': priority_chart,
            'category_breakdown': category_chart,
            'owner_breakdown': owner_chart
        }
    })


@report_bp.route('/financial-impact', methods=['GET'])
@require_auth
def get_financial_impact_report():
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT 
            SUM(amount) as total_discrepancy_value,
            SUM(CASE WHEN status IN ('Resolved', 'Closed') THEN amount ELSE 0 END) as recovered_amount,
            SUM(CASE WHEN status NOT IN ('Resolved', 'Closed') THEN amount ELSE 0 END) as outstanding_amount,
            SUM(CASE WHEN exception_type = 'Bank Fee Difference' AND status IN ('Resolved', 'Closed') THEN amount ELSE 0 END) as writeoffs_amount
        FROM exceptions
    """)
    impact = cursor.fetchone()
    conn.close()
    
    return jsonify({
        'total_discrepancy_value': round(impact['total_discrepancy_value'] or 0.0, 2),
        'recovered_amount': round(impact['recovered_amount'] or 0.0, 2),
        'outstanding_amount': round(impact['outstanding_amount'] or 0.0, 2),
        'writeoffs_amount': round(impact['writeoffs_amount'] or 0.0, 2)
    })

EXPORT_REPORTS = {
    'transactions': (
        'reconciliation_status_report',
        ['Txn ID', 'Reference', 'Source', 'Date', 'Amount', 'Currency', 'Debit/Credit', 'Counterparty', 'Match Status'],
        """SELECT t.external_txn_id, t.ref_number, s.name, t.txn_date, t.amount, t.currency, t.debit_credit, t.counterparty, t.status
           FROM transactions t LEFT JOIN transaction_sources s ON s.id = t.source_id ORDER BY t.id"""),
    'exceptions': (
        'exceptions_report',
        ['Exception Code', 'Type', 'Description', 'Amount', 'Currency', 'Priority', 'Status', 'Owner', 'Created', 'Due'],
        """SELECT e.exception_code, e.exception_type, e.description, e.amount, e.currency, e.priority, e.status,
                  COALESCE(u.full_name, 'Unassigned'), e.created_at, e.due_date
           FROM exceptions e LEFT JOIN users u ON u.id = e.owner_id ORDER BY e.id"""),
    'sla': (
        'exception_ageing_sla_report',
        ['Exception Code', 'Priority', 'Status', 'Ageing (Days)', 'Ageing Bucket', 'Due', 'SLA Status', 'Owner'],
        """SELECT e.exception_code, e.priority, e.status, e.ageing_days,
                  CASE WHEN e.ageing_days <= 1 THEN '0-1 Days' WHEN e.ageing_days <= 3 THEN '2-3 Days'
                       WHEN e.ageing_days <= 7 THEN '4-7 Days' WHEN e.ageing_days <= 15 THEN '8-15 Days'
                       WHEN e.ageing_days <= 30 THEN '16-30 Days' ELSE '30+ Days' END,
                  e.due_date, e.sla_status, COALESCE(u.full_name, 'Unassigned')
           FROM exceptions e LEFT JOIN users u ON u.id = e.owner_id
           WHERE e.status NOT IN ('Closed', 'Resolved')
           ORDER BY CASE e.sla_status WHEN 'SLA Breached' THEN 1 WHEN 'At Risk' THEN 2 ELSE 3 END, e.due_date"""),
    'analysts': (
        'analyst_performance_report',
        ['Analyst', 'Role', 'Assigned', 'Open', 'Resolved/Closed', 'SLA Breached (Open)', 'Avg Hours to Close'],
        """SELECT u.full_name, u.role, COUNT(e.id),
                  COUNT(CASE WHEN e.status NOT IN ('Closed', 'Resolved') THEN 1 END),
                  COUNT(CASE WHEN e.status IN ('Closed', 'Resolved') THEN 1 END),
                  COUNT(CASE WHEN e.status NOT IN ('Closed', 'Resolved') AND e.sla_status = 'SLA Breached' THEN 1 END),
                  ROUND(AVG(CASE WHEN e.closed_at IS NOT NULL
                                 THEN (julianday(e.closed_at) - julianday(e.created_at)) * 24 END), 1)
           FROM users u JOIN exceptions e ON e.owner_id = u.id
           GROUP BY u.id ORDER BY COUNT(e.id) DESC"""),
    'financial': (
        'financial_impact_report',
        ['Exception Type', 'Count', 'Total Amount', 'Recovered (Resolved/Closed)', 'Outstanding (Open)'],
        """SELECT exception_type, COUNT(*), ROUND(SUM(amount), 2),
                  ROUND(SUM(CASE WHEN status IN ('Resolved', 'Closed') THEN amount ELSE 0 END), 2),
                  ROUND(SUM(CASE WHEN status NOT IN ('Resolved', 'Closed') THEN amount ELSE 0 END), 2)
           FROM exceptions GROUP BY exception_type ORDER BY SUM(amount) DESC"""),
}


@report_bp.route('/export', methods=['GET'])
@require_auth
def export_report_csv():
    report_type = request.args.get('type', 'transactions')
    if report_type not in EXPORT_REPORTS:
        return jsonify({'error': f"Unknown report type '{report_type}'. Allowed: {', '.join(EXPORT_REPORTS)}."}), 400
    if report_type == 'sla':
        update_sla_statuses()

    filename, header, sql = EXPORT_REPORTS[report_type]
    conn = get_db()
    rows = conn.execute(sql).fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(header)
    for r in rows:
        writer.writerow(list(r))

    stamp = datetime.now().strftime('%Y%m%d_%H%M')
    response = Response(output.getvalue(), mimetype='text/csv')
    response.headers['Content-Disposition'] = f'attachment; filename={filename}_{stamp}.csv'
    return response
