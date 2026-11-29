import sys
import os
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testenv  # noqa: F401  (isolated test DB + sample data; must load before backend modules)

from rule_engine import evaluate_pair, normalize_reference, fuzzy_ratio
from app import create_app
from database import get_db
from reconciliation_engine import run_reconciliation

class TestReconciliationMatchingEngine(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()
        res = cls.client.post('/api/auth/demo-login')
        cls.token = res.get_json()['token']

    def test_normalize_reference(self):
        self.assertEqual(normalize_reference('REF12345'), '12345')
        self.assertEqual(normalize_reference('PAY-12345'), '12345')
        self.assertEqual(normalize_reference('INV_9941-A'), '9941A')
        self.assertEqual(normalize_reference(None), '')

    def test_fuzzy_ratio(self):
        sim = fuzzy_ratio('Acme Global Corp Inc', 'Acme Global Corporation')
        self.assertGreaterEqual(sim, 80.0)

    def test_evaluate_pair_exact_match(self):
        rule = {
            'match_fields': ['external_txn_id', 'amount'],
            'date_tolerance_days': 0,
            'amount_tolerance': 0.0,
            'currency_tolerance': 1
        }
        txn_a = {'external_txn_id': 'TXN-100', 'amount': 5000.0, 'currency': 'USD', 'txn_date': '2026-10-01 10:00:00'}
        txn_b = {'external_txn_id': 'TXN-100', 'amount': 5000.0, 'currency': 'USD', 'txn_date': '2026-10-01 10:00:00'}
        
        is_match, score, diff = evaluate_pair(txn_a, txn_b, rule)
        self.assertTrue(is_match)
        self.assertEqual(score, 100.0)
        self.assertEqual(diff['amount_diff'], 0.0)

    def test_evaluate_pair_amount_tolerance(self):
        rule = {
            'match_fields': ['ref_number', 'amount'],
            'date_tolerance_days': 1,
            'amount_tolerance': 50.0,
            'currency_tolerance': 1
        }
        txn_a = {'ref_number': 'PAY-901', 'amount': 1000.0, 'currency': 'USD', 'txn_date': '2026-10-01 10:00:00'}
        txn_b = {'ref_number': 'PAY-901', 'amount': 975.0, 'currency': 'USD', 'txn_date': '2026-10-02 10:00:00'}
        
        is_match, score, diff = evaluate_pair(txn_a, txn_b, rule)
        self.assertTrue(is_match)
        self.assertEqual(diff['amount_diff'], 25.0)

    def test_evaluate_pair_date_mismatch_out_of_tolerance(self):
        rule = {
            'match_fields': ['ref_number', 'txn_date'],
            'date_tolerance_days': 1,
            'amount_tolerance': 0.0,
            'currency_tolerance': 1
        }
        txn_a = {'ref_number': 'PAY-901', 'amount': 1000.0, 'currency': 'USD', 'txn_date': '2026-10-01 10:00:00'}
        txn_b = {'ref_number': 'PAY-901', 'amount': 1000.0, 'currency': 'USD', 'txn_date': '2026-10-05 10:00:00'}
        
        is_match, score, diff = evaluate_pair(txn_a, txn_b, rule)
        self.assertFalse(is_match)

    def test_reconciliation_results_endpoints(self):
        # Query results list
        res = self.client.get('/api/reconciliation/results', headers={'Authorization': f'Bearer {self.token}'})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn('results', data)

        # Query results by run_id path parameter
        res_run = self.client.get('/api/reconciliation/results/1', headers={'Authorization': f'Bearer {self.token}'})
        self.assertEqual(res_run.status_code, 200)

    def test_reconciliation_run_execution(self):
        res = self.client.post('/api/reconciliation/run', headers={'Authorization': f'Bearer {self.token}'}, json={})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn('summary', data)
        self.assertIn('matched_count', data['summary'])

    def _auth(self):
        return {'Authorization': f'Bearer {self.token}'}

    def _insert_txn(self, ext_id, source_id, is_matched=0):
        conn = get_db()
        cur = conn.execute("""
            INSERT INTO transactions (external_txn_id, ref_number, txn_date, amount, currency, debit_credit, source_id, status, is_matched)
            VALUES (?, ?, '2026-10-01 10:00:00', 4321.0, 'USD', 'Credit', ?, 'Pending', ?)
        """, (ext_id, ext_id, source_id, is_matched))
        conn.commit()
        txn_id = cur.lastrowid
        conn.close()
        return txn_id

    def test_exact_match_with_currency_field_scores_100(self):
        # Rule 1 in the seed data lists 'currency' as a match field; it must count as a matched field
        rule = {'match_fields': ['external_txn_id', 'amount', 'currency'], 'amount_tolerance': 0.0, 'currency_tolerance': 1}
        txn = {'external_txn_id': 'TXN-1', 'amount': 10.0, 'currency': 'USD', 'txn_date': '2026-10-01'}
        is_match, score, _ = evaluate_pair(txn, dict(txn), rule)
        self.assertTrue(is_match)
        self.assertEqual(score, 100.0)

    def test_unknown_only_fields_do_not_match_everything(self):
        rule = {'match_fields': ['not_a_field'], 'currency_tolerance': 1}
        txn = {'amount': 10.0, 'currency': 'USD', 'txn_date': '2026-10-01'}
        is_match, _, _ = evaluate_pair(txn, dict(txn), rule)
        self.assertFalse(is_match)

    def test_rerun_does_not_duplicate_results_or_reraise_closed_exceptions(self):
        # First run settles the current pool; then close every open exception
        run_reconciliation(user_id=1)
        conn = get_db()
        conn.execute("UPDATE exceptions SET status = 'Closed' WHERE status NOT IN ('Closed', 'Resolved')")
        conn.commit()
        before_results = conn.execute("SELECT COUNT(*) FROM reconciliation_results").fetchone()[0]
        before_exc = conn.execute("SELECT COUNT(*) FROM exceptions").fetchone()[0]
        conn.close()

        summary = run_reconciliation(user_id=1)

        conn = get_db()
        after_results = conn.execute("SELECT COUNT(*) FROM reconciliation_results").fetchone()[0]
        after_exc = conn.execute("SELECT COUNT(*) FROM exceptions").fetchone()[0]
        conn.close()
        self.assertEqual(after_results, before_results)
        self.assertEqual(after_exc, before_exc)
        self.assertEqual(summary['exceptions_created'], 0)

    def test_results_include_exception_code(self):
        res = self.client.get('/api/reconciliation/results', headers=self._auth())
        rows = res.get_json()['results']
        self.assertTrue(any(r.get('exception_code') for r in rows))

    def test_manual_match_validation(self):
        a = self._insert_txn('MM-A-1', source_id=1)
        b = self._insert_txn('MM-B-1', source_id=2)
        same_src = self._insert_txn('MM-A-2', source_id=1)
        matched = self._insert_txn('MM-B-2', source_id=2, is_matched=1)
        post = lambda x, y: self.client.post('/api/reconciliation/manual-match', headers=self._auth(),
                                             json={'source_a_id': x, 'source_b_id': y, 'reason': 'test'})

        self.assertEqual(post(a, a).status_code, 400)            # self-match
        self.assertEqual(post(a, same_src).status_code, 400)     # same source
        self.assertEqual(post(a, matched).status_code, 409)      # already matched
        self.assertEqual(post(a, 99999999).status_code, 404)     # not found

        ok = post(a, b)
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(post(a, b).status_code, 409)            # cannot match twice

        conn = get_db()
        row = conn.execute("""
            SELECT ru.run_code FROM reconciliation_results r JOIN reconciliation_runs ru ON ru.id = r.run_id
            WHERE r.source_a_id = ? AND r.match_status = 'Manual Match'
        """, (a,)).fetchone()
        conn.close()
        self.assertTrue(row['run_code'].startswith('MANUAL-'))

if __name__ == '__main__':
    unittest.main()
