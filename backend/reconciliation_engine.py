import json
import uuid
from datetime import datetime
from database import get_db
from itertools import combinations
from config import Config
from rule_engine import evaluate_pair, normalize_reference, parse_date, fuzzy_ratio
from exception_engine import create_exception_for_discrepancy
from audit import log_audit_event

def run_reconciliation(user_id: int, source_a_id: int = None, source_b_id: int = None) -> dict:
    """
    Executes multi-pass reconciliation engine comparing unmatched transactions.
    Creates reconciliation_runs, reconciliation_results, and auto-generates exceptions for discrepancies.
    """
    conn = get_db()
    cursor = conn.cursor()
    
    # 1. Fetch active rules ordered by priority ascending (Rule 1 highest priority)
    cursor.execute("""
        SELECT * FROM reconciliation_rules 
        WHERE is_active = 1 
        ORDER BY priority ASC
    """)
    rules = [dict(row) for row in cursor.fetchall()]
    
    # 2. Fetch unmatched transactions
    query_a = "SELECT * FROM transactions WHERE is_matched = 0"
    params_a = []
    if source_a_id:
        query_a += " AND source_id = ?"
        params_a.append(source_a_id)
        
    cursor.execute(query_a, params_a)
    txns_a = [dict(row) for row in cursor.fetchall()]
    
    query_b = "SELECT * FROM transactions WHERE is_matched = 0"
    params_b = []
    if source_b_id:
        query_b += " AND source_id = ?"
        params_b.append(source_b_id)
        
    cursor.execute(query_b, params_b)
    txns_b = [dict(row) for row in cursor.fetchall()]

    # If source_a_id and source_b_id were not specified, split pool into two distinct source types deterministically
    if not source_a_id and not source_b_id and txns_a:
        sources = sorted(list(set([t['source_id'] for t in txns_a])))
        if len(sources) >= 2:
            s_a = sources[0]
            s_b = sources[1]
            txns_a = [t for t in txns_a if t['source_id'] == s_a]
            txns_b = [t for t in txns_b if t['source_id'] == s_b]

    # Create Reconciliation Run Record
    run_code = f"RUN-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
    cursor.execute("""
        INSERT INTO reconciliation_runs (run_code, initiated_by, started_at, total_processed, status)
        VALUES (?, ?, CURRENT_TIMESTAMP, ?, 'Processing')
    """, (run_code, user_id, len(txns_a) + len(txns_b)))
    run_id = cursor.lastrowid
    conn.commit()

    matched_count = 0
    partial_count = 0
    unmatched_count = 0
    exceptions_created = 0
    duplicate_count = 0
    split_count = 0

    tol = Config.ROUNDING_TOLERANCE
    handled = set()  # transaction ids settled in this run (paired, split, or flagged as duplicate)

    def ref_key(t):
        return normalize_reference(t.get('ref_number'))

    def day_diff(a, b):
        da, db = parse_date(a.get('txn_date')), parse_date(b.get('txn_date'))
        return abs((da - db).days) if da and db else 0

    def same_direction(a, b):
        return not a.get('debit_credit') or not b.get('debit_credit') or a['debit_credit'] == b['debit_credit']

    def has_exception(txn_id, exc_type):
        cursor.execute("SELECT id FROM exceptions WHERE transaction_id = ? AND exception_type = ?", (txn_id, exc_type))
        return cursor.fetchone() is not None

    def raise_exception(txn, recon_res_id, exc_type, amount, description):
        nonlocal exceptions_created
        # One exception per transaction and type, in any status: a Resolved/Closed one is never re-raised
        if has_exception(txn['id'], exc_type):
            return
        create_exception_for_discrepancy(conn=conn, txn_id=txn['id'], recon_res_id=recon_res_id, exc_type=exc_type,
                                         amount=amount, currency=txn['currency'], description=description)
        exceptions_created += 1

    def insert_result(a_id, b_id, status, rule_id=None, score=0.0, amount_diff=0.0, date_diff=0, notes=None):
        cursor.execute("""
            INSERT INTO reconciliation_results (run_id, source_a_id, source_b_id, match_status, matched_rule_id, match_score, amount_diff, date_diff_days, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (run_id, a_id, b_id, status, rule_id, score, amount_diff, date_diff, notes))
        return cursor.lastrowid

    def mark(txn_ids, status, matched=1):
        for tid in txn_ids:
            cursor.execute("UPDATE transactions SET is_matched = ?, status = ? WHERE id = ?", (matched, status, tid))
            handled.add(tid)

    def fmt(t):
        return f"{t['external_txn_id']} ({t['currency']} {t['amount']:,.2f} {t.get('debit_credit') or ''} on {str(t['txn_date'])[:10]})"

    # ---------------------------------------------------------------------------------
    # 1. Duplicates inside one source: same reference + amount + date + direction.
    #    Keep the first entry for matching; flag the copies.
    # ---------------------------------------------------------------------------------
    dup_originals = {}  # original txn id -> list of duplicate copies
    for pool in (txns_a, txns_b):
        groups = {}
        for t in sorted(pool, key=lambda x: x['id']):
            key = ref_key(t)
            if not key:
                continue
            groups.setdefault((t['source_id'], key, round(float(t['amount']), 2), str(t['txn_date'])[:10], t.get('debit_credit')), []).append(t)
        for members in groups.values():
            if len(members) < 2:
                continue
            original, copies = members[0], members[1:]
            dup_originals[original['id']] = copies
            for copy in copies:
                res_id = insert_result(copy['id'], None, 'Duplicate', amount_diff=float(copy['amount']),
                                       notes=f"Same reference, amount and date as {original['external_txn_id']}")
                mark([copy['id']], 'Duplicate')
                raise_exception(copy, res_id, 'Duplicate Transaction', float(copy['amount']),
                                f"Possible duplicate entry: {fmt(copy)} has the same reference, amount and date as {original['external_txn_id']}. Confirm which entry is genuine and reverse the other.")
                duplicate_count += 1

    def record_pair(a, b, status, rule_id, score, amount_diff, date_diff, notes=None):
        """Store a 1:1 pairing and raise the exception its status calls for."""
        nonlocal matched_count, partial_count
        if status == 'Matched' and (a['id'] in dup_originals or b['id'] in dup_originals):
            status = 'Possible Duplicate'
            notes = 'Matched, but the same entry was posted more than once on one side'
        res_id = insert_result(a['id'], b['id'], status, rule_id, score, amount_diff, date_diff, notes)
        mark([a['id'], b['id']], status)
        if status == 'Matched':
            matched_count += 1
            return
        partial_count += 1
        if status == 'Amount Mismatch':
            raise_exception(a, res_id, 'Amount Mismatch', amount_diff,
                            f"Amount Mismatch: {fmt(a)} vs {fmt(b)} (difference {a['currency']} {amount_diff:,.2f}).")
        elif status == 'Date Mismatch':
            raise_exception(a, res_id, 'Date Mismatch', float(a['amount']),
                            f"Date Mismatch: {fmt(a)} vs {fmt(b)} ({date_diff} days apart, beyond the matching tolerance).")
        elif status == 'Direction Mismatch':
            raise_exception(a, res_id, 'Debit/Credit Mismatch', float(a['amount']),
                            f"Debit/Credit Mismatch: {fmt(a)} vs {fmt(b)}. Same reference and amount, opposite direction (possible reversal or wrong posting).")
        # 'Possible Duplicate' pairs are covered by the Duplicate Transaction exception on the copy

    def classify(a, b, amount_diff):
        if not same_direction(a, b):
            return 'Direction Mismatch'
        if amount_diff > tol:
            return 'Amount Mismatch'
        return 'Matched'

    # ---------------------------------------------------------------------------------
    # 2. Rule passes, in priority order. A date difference inside the rule's tolerance is a
    #    normal posting/timing difference and still counts as Matched.
    # ---------------------------------------------------------------------------------
    for rule in rules:
        for t_a in txns_a:
            if t_a['id'] in handled:
                continue
            for t_b in txns_b:
                if t_b['id'] in handled:
                    continue
                # Never pair a transaction with itself or with another record from the same system
                if t_b['id'] == t_a['id'] or t_b['source_id'] == t_a['source_id']:
                    continue
                is_match, score, diff = evaluate_pair(t_a, t_b, rule)
                if not is_match:
                    continue
                amount_diff = round(diff['amount_diff'], 2)
                record_pair(t_a, t_b, classify(t_a, t_b, amount_diff), rule['id'], score, amount_diff, diff['date_diff_days'])
                break

    # ---------------------------------------------------------------------------------
    # 3. Reference pass: same reference on both sides but outside every rule's tolerance.
    #    Pair them so the difference is investigated as one exception, not two "missing" ones.
    # ---------------------------------------------------------------------------------
    for t_a in txns_a:
        if t_a['id'] in handled or not ref_key(t_a):
            continue
        candidates = [t_b for t_b in txns_b
                      if t_b['id'] not in handled and t_b['source_id'] != t_a['source_id']
                      and ref_key(t_b) == ref_key(t_a) and day_diff(t_a, t_b) <= Config.REFERENCE_PAIR_WINDOW_DAYS]
        if not candidates:
            continue
        t_b = min(candidates, key=lambda c: (abs(float(c['amount']) - float(t_a['amount'])), day_diff(t_a, c)))
        amount_diff = round(abs(float(t_a['amount']) - float(t_b['amount'])), 2)
        status = classify(t_a, t_b, amount_diff)
        if status == 'Matched':
            status = 'Date Mismatch'  # only the date kept the rules from matching
        record_pair(t_a, t_b, status, None, 50.0, amount_diff, day_diff(t_a, t_b), 'Paired by reference')

    # ---------------------------------------------------------------------------------
    # 4. Split settlements: one entry equals the sum of 2..N entries on the other side
    #    (same direction, same counterparty or reference, close in date).
    # ---------------------------------------------------------------------------------
    def related(whole, part):
        if part['source_id'] == whole['source_id'] or not same_direction(whole, part):
            return False
        if day_diff(whole, part) > Config.SPLIT_WINDOW_DAYS:
            return False
        if ref_key(whole) and ref_key(whole) == ref_key(part):
            return True
        return bool(whole.get('counterparty')) and fuzzy_ratio(whole.get('counterparty'), part.get('counterparty')) >= 85

    for whole_side, part_side in ((txns_b, txns_a), (txns_a, txns_b)):
        for whole in sorted(whole_side, key=lambda t: -float(t['amount'])):
            if whole['id'] in handled:
                continue
            target = float(whole['amount'])
            parts_pool = [p for p in part_side if p['id'] not in handled and related(whole, p) and float(p['amount']) < target + tol]
            parts_pool = sorted(parts_pool, key=lambda p: -float(p['amount']))[:25]
            found = None
            for n in range(2, Config.SPLIT_MAX_PARTS + 1):
                for combo in combinations(parts_pool, n):
                    if abs(sum(float(p['amount']) for p in combo) - target) <= tol:
                        found = combo
                        break
                if found:
                    break
            if not found:
                continue
            diff_total = round(abs(sum(float(p['amount']) for p in found) - target), 2)
            note = f"Split: {whole['external_txn_id']} = " + ' + '.join(p['external_txn_id'] for p in found)
            for p in found:
                a, b = (p, whole) if p in txns_a else (whole, p)
                insert_result(a['id'], b['id'], 'Split Match', None, 100.0, diff_total, day_diff(whole, p), note)
            mark([whole['id']] + [p['id'] for p in found], 'Split Match')
            matched_count += 1
            split_count += 1

    # ---------------------------------------------------------------------------------
    # 5. Whatever is left is missing on the other side.
    # ---------------------------------------------------------------------------------
    unmatched_a = [t for t in txns_a if t['id'] not in handled]
    unmatched_b = [t for t in txns_b if t['id'] not in handled]

    def record_unmatched(t_un, missing_in, present_in):
        nonlocal unmatched_count
        unmatched_count += 1
        status = f'Missing in Source {missing_in}'

        # A previous run already reported this transaction as unmatched and nothing
        # has changed since, so don't add another identical result row.
        cursor.execute("""
            SELECT id FROM reconciliation_results
            WHERE source_a_id = ? AND source_b_id IS NULL AND match_status = ?
            ORDER BY id DESC LIMIT 1
        """, (t_un['id'], status))
        prior = cursor.fetchone()
        recon_res_id = prior['id'] if prior else insert_result(t_un['id'], None, status, amount_diff=float(t_un['amount']))
        cursor.execute("UPDATE transactions SET status = 'Unmatched' WHERE id = ?", (t_un['id'],))
        raise_exception(t_un, recon_res_id, 'Missing Transaction', float(t_un['amount']),
                        f"Transaction {fmt(t_un)} present in Source {present_in} but missing in Source {missing_in}.")

    for t_un in unmatched_a:
        record_unmatched(t_un, missing_in='B', present_in='A')
    for t_un in unmatched_b:
        record_unmatched(t_un, missing_in='A', present_in='B')

    # Update Reconciliation Run Record
    cursor.execute("""
        UPDATE reconciliation_runs 
        SET completed_at = CURRENT_TIMESTAMP, 
            matched_count = ?, 
            unmatched_count = ?, 
            partial_count = ?, 
            exceptions_created = ?, 
            status = 'Completed'
        WHERE id = ?
    """, (matched_count, unmatched_count, partial_count, exceptions_created, run_id))
    
    conn.commit()
    conn.close()

    log_audit_event(
        action='EXECUTE_RECONCILIATION',
        entity='reconciliation_runs',
        record_id=str(run_id),
        new_value={
            'run_code': run_code,
            'matched': matched_count,
            'unmatched': unmatched_count,
            'exceptions_created': exceptions_created,
            'duplicates': duplicate_count,
            'splits': split_count
        }
    )

    return {
        'run_id': run_id,
        'run_code': run_code,
        'matched_count': matched_count,
        'partial_count': partial_count,
        'unmatched_count': unmatched_count,
        'duplicate_count': duplicate_count,
        'split_count': split_count,
        'exceptions_created': exceptions_created
    }
