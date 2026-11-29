"""
End-to-end check of the files in test_data/: import the bank statement and the ledger cash book
through the import API (as the Data Ingestion wizard does), reconcile them, and compare every
transaction's status with test_data/expected_results.csv.

Uses the two gateway sources (3 and 4) so it is independent of the sample data in sources 1 and 2.
"""
import csv
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testenv  # noqa: F401  (isolated test DB + sample data; must load before backend modules)

from app import create_app
from database import get_db
from reconciliation_engine import run_reconciliation

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'test_data')
BANK_SRC, LEDGER_SRC = 3, 4

BANK_MAPPING = {  # what the wizard auto-detects for the bank statement headers
    'external_txn_id': 'Txn ID', 'txn_date': 'Date', 'description': 'Narration', 'ref_number': 'Chq./Ref.No.',
    'debit_amount': 'Withdrawal Amt.', 'credit_amount': 'Deposit Amt.', 'counterparty': 'Party',
}
LEDGER_MAPPING = {  # ... and for the Tally cash book headers
    'external_txn_id': 'Vch No.', 'txn_date': 'Date', 'counterparty': 'Party Name', 'ref_number': 'Ref No.',
    'description': 'Narration', 'debit_amount': 'Payment', 'credit_amount': 'Receipt',
}


class TestSampleFiles(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        app = create_app()
        cls.client = app.test_client()
        cls.headers = {'Authorization': f"Bearer {cls.client.post('/api/auth/demo-login').get_json()['token']}"}
        cls.imports = {}
        for name, source, mapping in (('bank_statement_nov2026.csv', BANK_SRC, BANK_MAPPING),
                                      ('ledger_cashbook_nov2026.csv', LEDGER_SRC, LEDGER_MAPPING)):
            with open(os.path.join(DATA, name), 'rb') as f:
                raw = f.read()
            prev = cls.client.post('/api/ingestion/preview', headers=cls.headers, content_type='multipart/form-data',
                                   data={'file': (io.BytesIO(raw), name)}).get_json()
            res = cls.client.post('/api/ingestion/confirm', headers=cls.headers,
                                  json={'upload_id': prev['upload_id'], 'source_id': source, 'mapping': mapping})
            cls.imports[name] = res.get_json()['summary']
        cls.summary = run_reconciliation(user_id=1, source_a_id=BANK_SRC, source_b_id=LEDGER_SRC)

        conn = get_db()
        cls.status = {(r['source_id'], r['external_txn_id']): r['status']
                      for r in conn.execute("SELECT source_id, external_txn_id, status FROM transactions WHERE source_id IN (?, ?)",
                                            (BANK_SRC, LEDGER_SRC))}
        conn.close()
        with open(os.path.join(DATA, 'expected_results.csv'), encoding='utf-8') as f:
            cls.expected = list(csv.DictReader(f))

    def test_every_row_imports(self):
        bank = self.imports['bank_statement_nov2026.csv']
        ledger = self.imports['ledger_cashbook_nov2026.csv']
        self.assertEqual((bank['records_accepted'], bank['records_rejected']), (bank['records_received'], 0), bank['errors'])
        self.assertEqual((ledger['records_accepted'], ledger['records_rejected']), (ledger['records_received'], 0), ledger['errors'])

    def test_every_case_matches_the_answer_key(self):
        wrong = []
        for case in self.expected:
            for source, ids, want in ((BANK_SRC, case['bank_txn_ids'], case['expected_bank_status']),
                                      (LEDGER_SRC, case['ledger_vch_nos'], case['expected_ledger_status'])):
                for txn_id in filter(None, ids.split(';')):
                    got = self.status.get((source, txn_id))
                    if got != want:
                        wrong.append(f"case {case['case_no']} {case['scenario']}: {txn_id} expected {want}, got {got}")
        self.assertEqual(wrong, [])

    def test_exception_count(self):
        # 4 fee/TDS + 3 date + 2 direction + 2 duplicate + 4 bank-only + 4 ledger-only
        self.assertEqual(self.summary['exceptions_created'], 19)
        self.assertEqual(self.summary['split_count'], 2)
        self.assertEqual(self.summary['duplicate_count'], 2)


if __name__ == '__main__':
    unittest.main()
