import os
import csv
import json
import uuid
from flask import Blueprint, request, jsonify, g
from werkzeug.utils import secure_filename
from auth import require_auth, require_role
from database import get_db
from audit import log_audit_event
from config import Config

from rule_engine import parse_date

ingestion_bp = Blueprint('ingestion', __name__, url_prefix='/api/ingestion')

ALLOWED_EXTENSIONS = {'csv', 'json', 'txt'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def clean_val(row: dict, key: str, default: str = '') -> str:
    """Safely extracts and strips a string value from a dictionary row."""
    if not key or key not in row:
        return default
    val = row.get(key)
    return str(val).strip() if val is not None else default

@ingestion_bp.route('/preview', methods=['POST'])
@require_auth
@require_role([Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN, Config.ROLE_FINANCE_MANAGER, Config.ROLE_RECON_ANALYST])
def preview_file():
    """
    Step 1: Upload file for structural validation and column header preview.
    Supports CSV and JSON formats.
    """
    if 'file' not in request.files:
        return jsonify({'error': 'No file part in request.'}), 400
        
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No file selected.'}), 400
        
    if file and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        temp_path = os.path.join(Config.UPLOAD_FOLDER, f"temp_{uuid.uuid4().hex}_{filename}")
        file.save(temp_path)
        
        headers = []
        preview_rows = []
        total_lines = 0
        is_json = filename.lower().endswith('.json')
        
        try:
            if is_json:
                with open(temp_path, mode='r', encoding='utf-8') as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    items = data.get('transactions') or data.get('data') or data.get('records') or [data]
                elif isinstance(data, list):
                    items = data
                else:
                    items = []
                total_lines = len(items)
                if items and isinstance(items[0], dict):
                    headers = list(items[0].keys())
                    for idx, item in enumerate(items[:5]):
                        preview_rows.append([str(item.get(h, '')) for h in headers])
            else:
                with open(temp_path, mode='r', encoding='utf-8-sig') as f:
                    reader = csv.reader(f)
                    headers = next(reader, [])
                    for idx, row in enumerate(reader):
                        if idx < 5:
                            preview_rows.append(row)
                        total_lines += 1
        except Exception as e:
            if os.path.exists(temp_path):
                os.remove(temp_path)
            return jsonify({'error': f'Failed to parse file: {str(e)}'}), 400

        return jsonify({
            'temp_file_path': temp_path,
            'filename': filename,
            'headers': headers,
            'sample_rows': preview_rows,
            'estimated_records': total_lines,
            'file_format': 'json' if is_json else 'csv'
        })
        
    return jsonify({'error': 'Invalid file format. Only CSV or JSON files are supported.'}), 400

@ingestion_bp.route('/confirm', methods=['POST'])
@require_auth
@require_role([Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN, Config.ROLE_FINANCE_MANAGER, Config.ROLE_RECON_ANALYST])
def confirm_import():
    """
    Step 2: Map columns, validate rules (missing fields, dates, amounts, duplicates), insert transactions.
    Returns complete import summary (Received, Accepted, Rejected, Duplicates, Validation Errors).
    """
    data = request.json or {}
    temp_path = data.get('temp_file_path')
    source_id = data.get('source_id')
    account_id = data.get('account_id')
    entity_id = data.get('entity_id')
    mapping = data.get('mapping', {})
    
    if not temp_path or not os.path.exists(temp_path):
        return jsonify({'error': 'Uploaded preview session expired or file not found.'}), 400
        
    if not source_id or not mapping:
        return jsonify({'error': 'Source ID and field mapping are required.'}), 400

    conn = get_db()
    cursor = conn.cursor()
    
    # Create Import Batch record
    batch_code = f"BATCH-{uuid.uuid4().hex[:8].upper()}"
    filename = os.path.basename(temp_path)
    
    cursor.execute("""
        INSERT INTO import_batches (batch_code, source_id, filename, uploaded_by)
        VALUES (?, ?, ?, ?)
    """, (batch_code, source_id, filename, g.current_user['id']))
    batch_id = cursor.lastrowid
    
    records_received = 0
    records_accepted = 0
    records_rejected = 0
    duplicates_count = 0
    errors = []
    
    # Get existing external_txn_ids to check duplicates
    cursor.execute("SELECT external_txn_id FROM transactions WHERE source_id = ?", (source_id,))
    existing_ext_ids = set(row['external_txn_id'] for row in cursor.fetchall())

    is_json = temp_path.lower().endswith('.json')
    rows_list = []
    try:
        if is_json:
            with open(temp_path, mode='r', encoding='utf-8') as f:
                json_data = json.load(f)
            if isinstance(json_data, dict):
                rows_list = json_data.get('transactions') or json_data.get('data') or json_data.get('records') or [json_data]
            elif isinstance(json_data, list):
                rows_list = json_data
        else:
            with open(temp_path, mode='r', encoding='utf-8-sig') as f:
                rows_list = list(csv.DictReader(f))
    except Exception as e:
        conn.close()
        return jsonify({'error': f'Failed to read import file: {str(e)}'}), 400

    for row_num, row in enumerate(rows_list, start=1):
        records_received += 1
        row_errors = []
        
        # Safe extraction
        ext_id = clean_val(row, mapping.get('external_txn_id'))
        ref_num = clean_val(row, mapping.get('ref_number'))
        txn_date_raw = clean_val(row, mapping.get('txn_date'))
        amount_str = clean_val(row, mapping.get('amount'))
        currency = clean_val(row, mapping.get('currency'), 'USD')
        counterparty = clean_val(row, mapping.get('counterparty'))
        description = clean_val(row, mapping.get('description'))
        debit_credit = clean_val(row, mapping.get('debit_credit'), 'Credit')
        
        # Validation Checks
        if not ext_id:
            row_errors.append(f"Row {row_num}: Missing mandatory Transaction ID.")
        elif ext_id in existing_ext_ids:
            duplicates_count += 1
            row_errors.append(f"Row {row_num}: Duplicate Transaction ID '{ext_id}'.")

        amount_val = 0.0
        if not amount_str:
            row_errors.append(f"Row {row_num}: Missing mandatory Amount.")
        else:
            try:
                cleaned_amount = amount_str.replace(',', '').replace('$', '').replace('€', '').replace('£', '').replace('₹', '').strip()
                amount_val = float(cleaned_amount)
                if amount_val <= 0:
                    row_errors.append(f"Row {row_num}: Invalid zero or negative amount '{amount_str}'.")
            except ValueError:
                row_errors.append(f"Row {row_num}: Non-numeric amount value '{amount_str}'.")

        # Standardize Date
        if not txn_date_raw:
            row_errors.append(f"Row {row_num}: Missing mandatory Transaction Date.")
            normalized_date = None
        else:
            parsed_dt = parse_date(txn_date_raw)
            if parsed_dt:
                normalized_date = parsed_dt.strftime('%Y-%m-%d %H:%M:%S')
            else:
                normalized_date = txn_date_raw

        if row_errors:
            records_rejected += 1
            errors.append({"row": row_num, "reasons": row_errors})
            continue
            
        # Insert verified transaction
        try:
            cursor.execute("""
                INSERT INTO transactions (batch_id, external_txn_id, ref_number, txn_date, amount, currency, debit_credit, account_id, entity_id, description, counterparty, source_id, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending')
            """, (batch_id, ext_id, ref_num, normalized_date, amount_val, currency, debit_credit, account_id, entity_id, description, counterparty, source_id))
            existing_ext_ids.add(ext_id)
            records_accepted += 1
        except Exception as e:
            records_rejected += 1
            errors.append({"row": row_num, "reasons": [f"Database error: {str(e)}"]})

    # Update Batch Summary
    cursor.execute("""
        UPDATE import_batches 
        SET total_records = ?, accepted_records = ?, rejected_records = ?, duplicate_records = ?, errors_json = ?
        WHERE id = ?
    """, (records_received, records_accepted, records_rejected, duplicates_count, json.dumps(errors[:50]), batch_id))

    conn.commit()
    conn.close()
    
    # Clean up temp file
    if os.path.exists(temp_path):
        try:
            os.remove(temp_path)
        except Exception:
            pass

    log_audit_event(
        action='IMPORT_TRANSACTIONS_BATCH',
        entity='import_batches',
        record_id=str(batch_id),
        new_value={
            'batch_code': batch_code,
            'accepted': records_accepted,
            'rejected': records_rejected,
            'duplicates': duplicates_count
        }
    )

    return jsonify({
        'message': 'File processed successfully',
        'summary': {
            'batch_code': batch_code,
            'records_received': records_received,
            'records_accepted': records_accepted,
            'records_rejected': records_rejected,
            'duplicate_records': duplicates_count,
            'errors': errors[:20]
        }
    })

# Direct JSON import alias for README API endpoint POST /api/ingest
ingest_direct_bp = Blueprint('ingest_direct', __name__, url_prefix='/api/ingest')

@ingest_direct_bp.route('', methods=['POST'])
@ingestion_bp.route('/direct', methods=['POST'])
@require_auth
@require_role([Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN, Config.ROLE_FINANCE_MANAGER, Config.ROLE_RECON_ANALYST])
def direct_ingest_json():
    """
    Direct JSON ingestion endpoint for API clients and automated feeds.
    Accepts raw JSON array of transaction objects or { 'source_id': X, 'transactions': [...] }.
    """
    data = request.json
    if not data:
        return jsonify({'error': 'JSON payload required.'}), 400
        
    source_id = 1
    account_id = None
    entity_id = 1
    
    if isinstance(data, dict):
        source_id = data.get('source_id', 1)
        account_id = data.get('account_id')
        entity_id = data.get('entity_id', 1)
        txns = data.get('transactions') or data.get('data') or [data]
    elif isinstance(data, list):
        txns = data
    else:
        return jsonify({'error': 'Invalid payload format. Expected list or object.'}), 400
        
    conn = get_db()
    cursor = conn.cursor()
    
    batch_code = f"BATCH-API-{uuid.uuid4().hex[:8].upper()}"
    cursor.execute("""
        INSERT INTO import_batches (batch_code, source_id, filename, uploaded_by)
        VALUES (?, ?, 'direct_api_ingest.json', ?)
    """, (batch_code, source_id, g.current_user['id']))
    batch_id = cursor.lastrowid
    
    cursor.execute("SELECT external_txn_id FROM transactions WHERE source_id = ?", (source_id,))
    existing_ext_ids = set(row['external_txn_id'] for row in cursor.fetchall())
    
    accepted = 0
    rejected = 0
    duplicates = 0
    errors = []
    
    for idx, t in enumerate(txns, start=1):
        ext_id = str(t.get('external_txn_id', '')).strip()
        ref_num = str(t.get('ref_number', '')).strip() if t.get('ref_number') else None
        date_raw = str(t.get('txn_date', '')).strip()
        curr = str(t.get('currency', 'USD')).strip()
        cp = str(t.get('counterparty', '')).strip()
        desc = str(t.get('description', '')).strip()
        dc = str(t.get('debit_credit', 'Credit')).strip()
        
        row_errs = []
        if not ext_id:
            row_errs.append("Missing external_txn_id")
        elif ext_id in existing_ext_ids:
            duplicates += 1
            row_errs.append(f"Duplicate external_txn_id '{ext_id}'")
            
        try:
            amt = float(t.get('amount', 0))
            if amt <= 0:
                row_errs.append("Invalid amount (must be > 0)")
        except (ValueError, TypeError):
            row_errs.append(f"Non-numeric amount '{t.get('amount')}'")
            
        if not date_raw:
            row_errs.append("Missing txn_date")
        else:
            p_dt = parse_date(date_raw)
            norm_date = p_dt.strftime('%Y-%m-%d %H:%M:%S') if p_dt else date_raw
            
        if row_errs:
            rejected += 1
            errors.append({'item': idx, 'reasons': row_errs})
            continue
            
        try:
            cursor.execute("""
                INSERT INTO transactions (batch_id, external_txn_id, ref_number, txn_date, amount, currency, debit_credit, account_id, entity_id, description, counterparty, source_id, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending')
            """, (batch_id, ext_id, ref_num, norm_date, amt, curr, dc, account_id, entity_id, desc, cp, source_id))
            existing_ext_ids.add(ext_id)
            accepted += 1
        except Exception as e:
            rejected += 1
            errors.append({'item': idx, 'reasons': [str(e)]})
            
    cursor.execute("""
        UPDATE import_batches 
        SET total_records = ?, accepted_records = ?, rejected_records = ?, duplicate_records = ?, errors_json = ?
        WHERE id = ?
    """, (len(txns), accepted, rejected, duplicates, json.dumps(errors[:50]), batch_id))
    
    conn.commit()
    conn.close()
    
    log_audit_event(action='DIRECT_INGEST_API', entity='import_batches', record_id=str(batch_id), new_value={'accepted': accepted, 'rejected': rejected, 'duplicates': duplicates})
    
    return jsonify({
        'message': 'Direct ingestion completed',
        'summary': {
            'batch_code': batch_code,
            'records_received': len(txns),
            'records_accepted': accepted,
            'records_rejected': rejected,
            'duplicate_records': duplicates,
            'errors': errors[:20]
        }
    })
