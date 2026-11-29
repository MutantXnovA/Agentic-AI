import io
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

UPLOAD_PREFIX = 'temp_'


def resolve_upload(upload_id):
    """
    Look up a file stored by /preview. Uploads are kept in the pending_uploads table rather than
    on disk: serverless hosts (Vercel) have no shared disk between the preview and confirm
    requests. The id is only ever used as a key, so it can never point at a file on the server.
    Returns {'id', 'filename', 'content'} or None.
    """
    if not upload_id or not isinstance(upload_id, str) or not upload_id.startswith(UPLOAD_PREFIX):
        return None
    conn = get_db()
    row = conn.execute("SELECT id, filename, content FROM pending_uploads WHERE id = ?", (upload_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def decode_upload(raw: bytes) -> str:
    """Bank/ERP exports are usually UTF-8 (often with a BOM); fall back to Windows-1252."""
    for enc in ('utf-8-sig', 'cp1252'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('latin-1')


def parse_upload(filename: str, text: str):
    """Returns a list of row dicts from CSV or JSON text."""
    if filename.lower().endswith('.json'):
        data = json.loads(text)
        if isinstance(data, dict):
            return data.get('transactions') or data.get('data') or data.get('records') or [data]
        return data if isinstance(data, list) else []
    return list(csv.DictReader(io.StringIO(text)))


def parse_amount(raw: str):
    """
    Parse amounts as they appear in bank and ledger exports: thousands separators,
    currency symbols or codes, '(123.45)' or trailing '-' for negatives.
    Returns a float, or None when the value is not a number.
    """
    text = raw.strip()
    # Indian statements often write rupees as 'Rs.' / 'Rs' / 'INR'; strip those first
    for prefix in ('Rs.', 'RS.', 'rs.', 'Rs', 'RS', 'rs'):
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
            break
    negative = False
    if text.startswith('(') and text.endswith(')'):
        negative, text = True, text[1:-1]
    if text.endswith('-'):
        negative, text = True, text[:-1]
    for token in ('$', '€', '£', '₹', 'USD', 'EUR', 'GBP', 'INR', ',', ' '):
        text = text.replace(token, '')
    if text.startswith('-'):
        negative, text = (not negative), text[1:]
    if text.startswith('+'):
        text = text[1:]
    try:
        value = float(text)
    except ValueError:
        return None
    return -value if negative else value


def normalize_direction(raw: str):
    """Map common debit/credit spellings to 'Debit' / 'Credit' (None if unrecognised)."""
    v = raw.strip().lower()
    if v in ('debit', 'dr', 'd', 'withdrawal', 'out', 'payment', 'paid'):
        return 'Debit'
    if v in ('credit', 'cr', 'c', 'deposit', 'in', 'receipt', 'received'):
        return 'Credit'
    return None


SOURCE_KEYWORDS = [
    # (keywords found in the cell, source code to use, or source type to fall back to)
    (('STRIPE',), 'SRC-STRIPE-PG', 'Gateway'),
    (('RAZORPAY',), 'SRC-RAZORPAY-PG', 'Gateway'),
    (('BANK', 'BNK', 'STATEMENT', 'STMT'), 'SRC-BANK-STMT', 'Bank'),
    (('LEDGER', 'GL', 'ERP', 'BOOK', 'BOOKS', 'TALLY', 'SAP', 'ACCOUNTS'), 'SRC-INTERNAL-LEDGER', 'Ledger'),
    (('GATEWAY', 'PG', 'PSP'), None, 'Gateway'),
]


def build_source_resolver(sources):
    """
    Returns fn(cell_value) -> source id or None, for files that hold several systems'
    records with a column saying which system each row came from (e.g. BANK / LEDGER).
    Matches the source's code or name first, then common keywords.
    """
    by_code = {s['code'].upper(): s['id'] for s in sources}
    by_name = {s['name'].upper(): s['id'] for s in sources}
    by_type = {}
    for src in sources:
        by_type.setdefault(src['type'], src['id'])

    def resolve(value):
        v = (value or '').strip().upper()
        if not v:
            return None
        if v in by_code:
            return by_code[v]
        if v in by_name:
            return by_name[v]
        words = set(''.join(c if c.isalnum() else ' ' for c in v).split())
        for keywords, code, src_type in SOURCE_KEYWORDS:
            if words & set(keywords) or any(k in v for k in keywords if len(k) > 3):
                if code and code in by_code:
                    return by_code[code]
                if src_type in by_type:
                    return by_type[src_type]
        return None
    return resolve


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
        filename = secure_filename(file.filename) or 'upload.csv'
        upload_id = f"{UPLOAD_PREFIX}{uuid.uuid4().hex}"
        text = decode_upload(file.read())

        headers = []
        preview_rows = []
        total_lines = 0
        is_json = filename.lower().endswith('.json')

        try:
            if is_json:
                data = json.loads(text)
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
                reader = csv.reader(io.StringIO(text))
                headers = next(reader, [])
                for idx, row in enumerate(reader):
                    if idx < 5:
                        preview_rows.append(row)
                    total_lines += 1
        except Exception as e:
            return jsonify({'error': f'Failed to parse file: {str(e)}'}), 400

        if not headers:
            return jsonify({'error': 'The file has no header row or records.'}), 400

        conn = get_db()
        # Drop abandoned previews (never confirmed) older than a day
        conn.execute("DELETE FROM pending_uploads WHERE created_at < datetime('now', '-1 day')")
        conn.execute("INSERT INTO pending_uploads (id, filename, content, uploaded_by) VALUES (?, ?, ?, ?)",
                     (upload_id, filename, text, g.current_user['id']))
        conn.commit()
        conn.close()

        return jsonify({
            # Opaque id of the stored upload, never a filesystem path.
            # Kept under the historical key 'temp_file_path' for API compatibility.
            'upload_id': upload_id,
            'temp_file_path': upload_id,
            'filename': filename,
            'headers': headers,
            'sample_rows': preview_rows,
            'estimated_records': total_lines,
            'file_format': 'json' if is_json else 'csv'
        })

    return jsonify({'error': 'Invalid file format. Only CSV or JSON files are supported.'}), 400

@ingestion_bp.route('/sources', methods=['GET'])
@require_auth
def list_ingestion_targets():
    """Data sources and accounts that an import can be filed under (from the database)."""
    conn = get_db()
    sources = [dict(r) for r in conn.execute("""
        SELECT s.id, s.code, s.name, s.type, s.description, COUNT(t.id) as transaction_count
        FROM transaction_sources s LEFT JOIN transactions t ON t.source_id = s.id
        GROUP BY s.id ORDER BY s.id
    """)]
    accounts = [dict(r) for r in conn.execute("""
        SELECT a.id, a.account_number, a.account_name, a.bank_name, a.currency, e.name as entity_name
        FROM accounts a LEFT JOIN entities e ON e.id = a.entity_id ORDER BY a.id
    """)]
    batches = [dict(r) for r in conn.execute("""
        SELECT b.batch_code, b.filename, b.total_records, b.accepted_records, b.rejected_records, b.duplicate_records,
               b.created_at, s.name as source_name, u.full_name as uploaded_by_name
        FROM import_batches b
        LEFT JOIN transaction_sources s ON s.id = b.source_id
        LEFT JOIN users u ON u.id = b.uploaded_by
        ORDER BY b.id DESC LIMIT 10
    """)]
    conn.close()
    return jsonify({'sources': sources, 'accounts': accounts, 'recent_batches': batches})


@ingestion_bp.route('/confirm', methods=['POST'])
@require_auth
@require_role([Config.ROLE_SUPER_ADMIN, Config.ROLE_FINANCE_ADMIN, Config.ROLE_FINANCE_MANAGER, Config.ROLE_RECON_ANALYST])
def confirm_import():
    """
    Step 2: Map columns, validate rules (missing fields, dates, amounts, duplicates), insert transactions.
    Returns complete import summary (Received, Accepted, Rejected, Duplicates, Validation Errors).
    """
    data = request.json or {}
    upload = resolve_upload(data.get('upload_id') or data.get('temp_file_path'))
    source_id = data.get('source_id')
    account_id = data.get('account_id')
    entity_id = data.get('entity_id')
    mapping = data.get('mapping', {})

    if not upload:
        return jsonify({'error': 'Uploaded preview session expired or file not found. Upload the file again.'}), 400

    source_column = mapping.get('source_system')
    if not mapping or not (source_id or source_column):
        return jsonify({'error': 'Choose the data source, or the column that says which system each row is from, and map the columns.'}), 400
    missing = [label for key, label in (('external_txn_id', 'Transaction ID'), ('txn_date', 'Transaction Date')) if not mapping.get(key)]
    if not (mapping.get('amount') or mapping.get('debit_amount') or mapping.get('credit_amount')):
        missing.append('Amount (or Debit / Credit amount columns)')
    if missing:
        return jsonify({'error': f"Map a column for: {', '.join(missing)}."}), 400

    conn = get_db()
    cursor = conn.cursor()

    all_sources = [dict(r) for r in cursor.execute("SELECT id, code, name, type FROM transaction_sources ORDER BY id")]
    if source_id and not any(str(src['id']) == str(source_id) for src in all_sources):
        conn.close()
        return jsonify({'error': 'Unknown data source.'}), 400
    resolve_source = build_source_resolver(all_sources) if source_column else None
    if account_id:
        cursor.execute("SELECT entity_id FROM accounts WHERE id = ?", (account_id,))
        acc = cursor.fetchone()
        if not acc:
            conn.close()
            return jsonify({'error': 'Unknown account.'}), 400
        entity_id = entity_id or acc['entity_id']
    else:
        account_id = None
    if entity_id:
        cursor.execute("SELECT id FROM entities WHERE id = ?", (entity_id,))
        if not cursor.fetchone():
            entity_id = None

    # Create Import Batch record
    batch_code = f"BATCH-{uuid.uuid4().hex[:8].upper()}"
    filename = upload['filename']

    cursor.execute("""
        INSERT INTO import_batches (batch_code, source_id, filename, uploaded_by)
        VALUES (?, ?, ?, ?)
    """, (batch_code, source_id or all_sources[0]['id'], filename, g.current_user['id']))
    batch_id = cursor.lastrowid

    records_received = 0
    records_accepted = 0
    records_rejected = 0
    duplicates_count = 0
    errors = []

    # Existing (source, transaction id) pairs, to reject re-imports of the same record
    cursor.execute("SELECT source_id, external_txn_id FROM transactions")
    existing_ext_ids = set((row['source_id'], row['external_txn_id']) for row in cursor.fetchall())
    sources_used = set()

    try:
        rows_list = parse_upload(filename, upload['content'])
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
        currency = clean_val(row, mapping.get('currency'), data.get('default_currency') or Config.DEFAULT_CURRENCY).upper()
        counterparty = clean_val(row, mapping.get('counterparty'))
        description = clean_val(row, mapping.get('description'))
        direction_raw = clean_val(row, mapping.get('debit_credit'))

        # Which system this row belongs to
        row_source = int(source_id) if source_id else None
        if source_column:
            raw_source = clean_val(row, source_column)
            row_source = resolve_source(raw_source)
            if not row_source:
                row_errors.append(f"Row {row_num}: Unknown source system '{raw_source}' (expected e.g. BANK or LEDGER).")

        # Validation Checks
        if not ext_id:
            row_errors.append(f"Row {row_num}: Missing mandatory Transaction ID.")
        elif (row_source, ext_id) in existing_ext_ids:
            duplicates_count += 1
            row_errors.append(f"Row {row_num}: Duplicate Transaction ID '{ext_id}'.")

        amount_val = 0.0
        debit_credit = 'Credit'
        if not mapping.get('amount'):
            # Separate debit and credit columns: exactly one should hold the amount
            debit_str = clean_val(row, mapping.get('debit_amount'))
            credit_str = clean_val(row, mapping.get('credit_amount'))
            debit_val = parse_amount(debit_str) if debit_str else 0.0
            credit_val = parse_amount(credit_str) if credit_str else 0.0
            if debit_val is None or credit_val is None:
                row_errors.append(f"Row {row_num}: Non-numeric debit/credit value '{debit_str or credit_str}'.")
            elif debit_val and credit_val:
                row_errors.append(f"Row {row_num}: Both debit ({debit_str}) and credit ({credit_str}) are filled in.")
            elif not debit_val and not credit_val:
                row_errors.append(f"Row {row_num}: Zero amount.")
            else:
                amount_val = abs(debit_val or credit_val)
                debit_credit = 'Debit' if debit_val else 'Credit'
        elif not amount_str:
            row_errors.append(f"Row {row_num}: Missing mandatory Amount.")
        else:
            parsed_amount = parse_amount(amount_str)
            if parsed_amount is None:
                row_errors.append(f"Row {row_num}: Non-numeric amount value '{amount_str}'.")
            elif parsed_amount == 0:
                row_errors.append(f"Row {row_num}: Zero amount.")
            else:
                # Statements often show money out as a negative number: store the size,
                # and record the direction as Debit.
                amount_val = abs(parsed_amount)
                debit_credit = 'Debit' if parsed_amount < 0 else 'Credit'

        if direction_raw:
            direction = normalize_direction(direction_raw)
            if direction:
                debit_credit = direction
            else:
                row_errors.append(f"Row {row_num}: Unrecognised debit/credit value '{direction_raw}'.")

        if len(currency) != 3 or not currency.isalpha():
            row_errors.append(f"Row {row_num}: Invalid currency code '{currency}'.")

        # Standardize Date
        normalized_date = None
        if not txn_date_raw:
            row_errors.append(f"Row {row_num}: Missing mandatory Transaction Date.")
        else:
            parsed_dt = parse_date(txn_date_raw)
            if parsed_dt:
                normalized_date = parsed_dt.strftime('%Y-%m-%d %H:%M:%S')
            else:
                row_errors.append(f"Row {row_num}: Unrecognised date '{txn_date_raw}'.")

        if row_errors:
            records_rejected += 1
            errors.append({"row": row_num, "reasons": row_errors})
            continue

        # Insert verified transaction
        try:
            cursor.execute("""
                INSERT INTO transactions (batch_id, external_txn_id, ref_number, txn_date, amount, currency, debit_credit, account_id, entity_id, description, counterparty, source_id, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending')
            """, (batch_id, ext_id, ref_num, normalized_date, amount_val, currency, debit_credit, account_id, entity_id, description, counterparty, row_source))
            existing_ext_ids.add((row_source, ext_id))
            sources_used.add(row_source)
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

    # The stored upload has been imported; remove it
    cleanup = get_db()
    cleanup.execute("DELETE FROM pending_uploads WHERE id = ?", (upload['id'],))
    cleanup.commit()
    cleanup.close()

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
            'sources': sorted(sources_used),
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
    entity_id = None  # optional; no placeholder entity is assumed to exist

    if isinstance(data, dict):
        source_id = data.get('source_id', 1)
        account_id = data.get('account_id')
        entity_id = data.get('entity_id')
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
        curr = str(t.get('currency', Config.DEFAULT_CURRENCY)).strip()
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
