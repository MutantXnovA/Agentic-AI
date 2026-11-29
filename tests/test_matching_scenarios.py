"""
Matching scenarios from real bank-vs-ledger reconciliations: timing differences, rounding,
reference format changes, fees, reversals, duplicates, split settlements and missing entries.
Each test uses its own counterparty and references on the two gateway sources (3 and 4), so it
is independent of the sample data the other test modules use.
"""
import sys
import os
import io
import uuid
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testenv  # noqa: F401  (isolated test DB + sample data; must load before backend modules)

from app import create_app
from database import get_db
from reconciliation_engine import run_reconciliation

SRC_A, SRC_B = 3, 4  # Stripe / Razorpay sources from the base setup


class TestMatchingScenarios(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()
        cls.headers = {'Authorization': f"Bearer {cls.client.post('/api/auth/demo-login').get_json()['token']}"}

    def setUp(self):
        self.tag = uuid.uuid4().hex[:6].upper()

    def add(self, source, ext, date, amount, ref, direction='Credit', counterparty=None):
        conn = get_db()
        cur = conn.execute("""
            INSERT INTO transactions (external_txn_id, ref_number, txn_date, amount, currency, debit_credit, counterparty, source_id, status, is_matched)
            VALUES (?, ?, ?, ?, 'INR', ?, ?, ?, 'Pending', 0)
        """, (f"{ext}-{self.tag}", ref, f"{date} 00:00:00", amount, direction, counterparty or f"Party {self.tag}", source))
        conn.commit()
        conn.close()
        return cur.lastrowid

    def status(self, txn_id):
        conn = get_db()
        row = conn.execute("SELECT status FROM transactions WHERE id = ?", (txn_id,)).fetchone()
        conn.close()
        return row['status']

    def run_engine(self):
        return run_reconciliation(user_id=1, source_a_id=SRC_A, source_b_id=SRC_B)

    def test_exact_and_small_timing_difference_are_matched(self):
        a1 = self.add(SRC_A, 'BK1', '2026-11-03', 15000.00, f'UTR{self.tag}01')
        b1 = self.add(SRC_B, 'GL1', '2026-11-03', 15000.00, f'UTR{self.tag}01')
        a2 = self.add(SRC_A, 'BK2', '2026-11-04', 22000.00, f'UTR{self.tag}02')
        b2 = self.add(SRC_B, 'GL2', '2026-11-03', 22000.00, f'UTR{self.tag}02')  # bank posts a day later
        self.run_engine()
        for t in (a1, b1, a2, b2):
            self.assertEqual(self.status(t), 'Matched')

    def test_paise_rounding_is_matched(self):
        a = self.add(SRC_A, 'BK', '2026-11-05', 45210.50, f'UTR{self.tag}03')
        b = self.add(SRC_B, 'GL', '2026-11-05', 45210.00, f'UTR{self.tag}03')
        self.run_engine()
        self.assertEqual((self.status(a), self.status(b)), ('Matched', 'Matched'))

    def test_reference_prefix_change_is_matched(self):
        a = self.add(SRC_A, 'BK', '2026-11-06', 31000.00, f'HDFC0088{self.tag[:3]}77'.replace('A', '1'))
        b = self.add(SRC_B, 'GL', '2026-11-06', 31000.00, f'HDFCR0088{self.tag[:3]}77'.replace('A', '1'))
        self.run_engine()
        self.assertEqual((self.status(a), self.status(b)), ('Matched', 'Matched'))

    def test_references_differing_by_one_digit_never_match(self):
        a = self.add(SRC_A, 'BK', '2026-11-07', 12000.00, 'UTR400012345671', counterparty=f'Alpha {self.tag}')
        b = self.add(SRC_B, 'GL', '2026-11-07', 12500.00, 'UTR400012345672', counterparty=f'Beta {self.tag}')
        self.run_engine()
        self.assertEqual((self.status(a), self.status(b)), ('Unmatched', 'Unmatched'))

    def test_fee_shortfall_is_amount_mismatch(self):
        a = self.add(SRC_A, 'BK', '2026-11-08', 98820.00, f'UTR{self.tag}05')
        b = self.add(SRC_B, 'GL', '2026-11-08', 100000.00, f'UTR{self.tag}05')
        self.run_engine()
        self.assertEqual(self.status(a), 'Amount Mismatch')

    def test_date_beyond_tolerance_is_paired_as_date_mismatch(self):
        a = self.add(SRC_A, 'BK', '2026-11-15', 8453.56, f'UTR{self.tag}06')
        b = self.add(SRC_B, 'GL', '2026-11-09', 8453.56, f'UTR{self.tag}06')
        self.run_engine()
        self.assertEqual((self.status(a), self.status(b)), ('Date Mismatch', 'Date Mismatch'))

    def test_opposite_direction_is_flagged(self):
        a = self.add(SRC_A, 'BK', '2026-11-10', 8427.50, f'UTR{self.tag}07', direction='Debit')
        b = self.add(SRC_B, 'GL', '2026-11-10', 8427.50, f'UTR{self.tag}07', direction='Credit')
        self.run_engine()
        self.assertEqual(self.status(a), 'Direction Mismatch')

    def test_bank_duplicate_is_flagged(self):
        a1 = self.add(SRC_A, 'BK-A', '2026-11-11', 5639.90, f'UTR{self.tag}08')
        a2 = self.add(SRC_A, 'BK-B', '2026-11-11', 5639.90, f'UTR{self.tag}08')
        b = self.add(SRC_B, 'GL', '2026-11-11', 5639.90, f'UTR{self.tag}08')
        self.run_engine()
        self.assertEqual(self.status(a2), 'Duplicate')
        self.assertEqual((self.status(a1), self.status(b)), ('Possible Duplicate', 'Possible Duplicate'))

        # Resolving the duplicate exception clears the hold on the original pair; reopening restores it
        conn = get_db()
        exc_id = conn.execute("SELECT id FROM exceptions WHERE transaction_id = ? AND exception_type = 'Duplicate Transaction'", (a2,)).fetchone()['id']
        conn.close()
        put = lambda status: self.client.put(f'/api/exceptions/{exc_id}/status', headers=self.headers,
                                             json={'status': status, 'resolution_summary': 'Bank posted twice; copy to be reversed'})
        self.assertEqual(put('Resolved').status_code, 200)
        self.assertEqual((self.status(a1), self.status(b), self.status(a2)), ('Matched', 'Matched', 'Duplicate'))
        self.assertEqual(put('Open').status_code, 200)
        self.assertEqual((self.status(a1), self.status(b)), ('Possible Duplicate', 'Possible Duplicate'))

    def test_one_to_many_split_is_matched(self):
        whole = self.add(SRC_B, 'GL', '2026-11-12', 453266.00, f'INV{self.tag}09', counterparty=f'Split Co {self.tag}')
        p1 = self.add(SRC_A, 'BK1', '2026-11-12', 271959.60, f'UTR{self.tag}91', counterparty=f'Split Co {self.tag}')
        p2 = self.add(SRC_A, 'BK2', '2026-11-13', 181306.40, f'UTR{self.tag}92', counterparty=f'Split Co {self.tag}')
        summary = self.run_engine()
        self.assertGreaterEqual(summary['split_count'], 1)
        for t in (whole, p1, p2):
            self.assertEqual(self.status(t), 'Split Match')

    def test_missing_entries_on_each_side(self):
        a = self.add(SRC_A, 'BK', '2026-11-14', 450.00, f'CHG{self.tag}10', direction='Debit', counterparty=f'Bank {self.tag}')
        b = self.add(SRC_B, 'GL', '2026-11-14', 75000.00, f'CHQ{self.tag}11', counterparty=f'Vendor {self.tag}')
        self.run_engine()
        self.assertEqual((self.status(a), self.status(b)), ('Unmatched', 'Unmatched'))

    def test_run_refuses_an_empty_source(self):
        # Everything imported under one source by mistake: comparing against an empty source would
        # report every entry as missing, so the run is refused with a clear message instead.
        conn = get_db()
        conn.execute("UPDATE transactions SET is_matched = 1 WHERE source_id = ? AND is_matched = 0", (SRC_B,))
        conn.commit()
        conn.close()
        lone = self.add(SRC_A, 'BK', '2026-11-20', 1000.00, f'UTR{self.tag}99')
        res = self.client.post('/api/reconciliation/run', headers=self.headers, json={'source_a_id': SRC_A, 'source_b_id': SRC_B})
        self.assertEqual(res.status_code, 400)
        self.assertIn('Razorpay', res.get_json()['error'])
        # leave no unmatched entry behind for other test modules sharing these sources
        conn = get_db()
        conn.execute("DELETE FROM transactions WHERE id = ?", (lone,))
        conn.commit()
        conn.close()

    def test_combined_file_with_debit_credit_columns_imports_into_both_sources(self):
        csv_text = (
            "source_system,transaction_id,transaction_date,debit,credit,reference,counterparty\n"
            f"BANK,CB1-{self.tag},2026-11-01,1500.00,0.0,R{self.tag}1,Combo Co\n"
            f"LEDGER,CL1-{self.tag},2026-11-01,1500.00,0.0,R{self.tag}1,Combo Co\n"
            f"LEDGER,CL2-{self.tag},2026-11-02,0.0,250.00,R{self.tag}2,Combo Co\n"
            f"PAYPAL,CX1-{self.tag},2026-11-02,10.00,0.0,R{self.tag}3,Combo Co\n"
        )
        prev = self.client.post('/api/ingestion/preview', headers=self.headers, content_type='multipart/form-data',
                                data={'file': (io.BytesIO(csv_text.encode()), 'combined.csv')}).get_json()
        mapping = {'source_system': 'source_system', 'external_txn_id': 'transaction_id', 'txn_date': 'transaction_date',
                   'debit_amount': 'debit', 'credit_amount': 'credit', 'ref_number': 'reference', 'counterparty': 'counterparty'}
        res = self.client.post('/api/ingestion/confirm', headers=self.headers, json={'upload_id': prev['upload_id'], 'mapping': mapping})
        s = res.get_json()['summary']
        self.assertEqual((s['records_accepted'], s['records_rejected']), (3, 1))  # PAYPAL is not a configured source
        self.assertEqual(s['sources'], [1, 2])

        conn = get_db()
        rows = {r['external_txn_id']: (r['source_id'], r['amount'], r['debit_credit'], r['currency'])
                for r in conn.execute("SELECT * FROM transactions WHERE external_txn_id LIKE ?", (f"%-{self.tag}",))}
        conn.close()
        self.assertEqual(rows[f'CB1-{self.tag}'], (1, 1500.0, 'Debit', 'INR'))
        self.assertEqual(rows[f'CL2-{self.tag}'], (2, 250.0, 'Credit', 'INR'))


if __name__ == '__main__':
    unittest.main()
