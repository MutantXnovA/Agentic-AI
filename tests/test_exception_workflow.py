import sys
import os
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testenv  # noqa: F401  (isolated test DB + sample data; must load before backend modules)

from exception_engine import calculate_priority_and_sla, get_ageing_bucket, update_sla_statuses
from app import create_app
from database import get_db

class TestExceptionWorkflow(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()
        res = cls.client.post('/api/auth/demo-login')
        cls.token = res.get_json()['token']

    def test_priority_and_sla_critical(self):
        priority, severity, due_date = calculate_priority_and_sla('Failed Payment', 15000.0)
        self.assertEqual(priority, 'Critical')
        self.assertEqual(severity, 'Critical')
        expected_due = datetime.now() + timedelta(hours=4)
        self.assertAlmostEqual((due_date - expected_due).total_seconds(), 0, delta=10)

    def test_priority_and_sla_low(self):
        priority, severity, due_date = calculate_priority_and_sla('Timing Difference', 45.0)
        self.assertEqual(priority, 'Low')
        expected_due = datetime.now() + timedelta(days=7)
        self.assertAlmostEqual((due_date - expected_due).total_seconds(), 0, delta=10)

    def test_priority_uses_rupee_thresholds(self):
        # 'Missing Transaction' has no type override, so priority comes purely from the amount
        cases = [
            (1_000_000, 'Critical'), (999_999.99, 'High'),   # ₹10 lakh boundary
            (100_000, 'High'), (99_999.99, 'Medium'),        # ₹1 lakh boundary
            (10_000, 'Medium'), (9_999.99, 'Low'),           # ₹10,000 boundary
            (75_000, 'Medium'),                              # was 'Critical' under the old dollar-sized limits
        ]
        for amount, expected in cases:
            priority, _, _ = calculate_priority_and_sla('Missing Transaction', amount)
            self.assertEqual(priority, expected, amount)

    def test_format_inr_uses_indian_grouping(self):
        from config import format_inr
        self.assertEqual(format_inr(1234567.5), '₹12,34,567.50')
        self.assertEqual(format_inr(500000), '₹5,00,000.00')
        self.assertEqual(format_inr(999), '₹999.00')
        self.assertEqual(format_inr(-45), '-₹45.00')

    def test_approval_required_at_rupee_threshold(self):
        # An analyst resolving a ₹5,00,000 (non-critical type) exception is routed to manager approval
        from auth import generate_jwt
        conn = get_db()
        analyst = conn.execute("SELECT * FROM users WHERE role = 'reconciliation_analyst' LIMIT 1").fetchone()
        txn_id = conn.execute("SELECT id FROM transactions LIMIT 1").fetchone()['id']
        cur = conn.execute("""
            INSERT INTO exceptions (exception_code, transaction_id, exception_type, description, amount, currency, priority, status, due_date)
            VALUES ('EXC-INR-APPROVAL', ?, 'Amount Mismatch', 'threshold test', 500000, 'INR', 'High', 'New', '2099-01-01 00:00:00')
        """, (txn_id,))
        conn.commit()
        exc_id = cur.lastrowid
        conn.close()
        token = generate_jwt(dict(analyst))
        res = self.client.put(f'/api/exceptions/{exc_id}/status', headers={'Authorization': f'Bearer {token}'},
                              json={'status': 'Resolved', 'resolution_summary': 'fee posted'})
        self.assertEqual(res.get_json().get('status'), 'Pending Approval')

    def test_ageing_bucket_mapping(self):
        self.assertEqual(get_ageing_bucket(0), '0–1 Days')
        self.assertEqual(get_ageing_bucket(2), '2–3 Days')
        self.assertEqual(get_ageing_bucket(5), '4–7 Days')
        self.assertEqual(get_ageing_bucket(12), '8–15 Days')
        self.assertEqual(get_ageing_bucket(25), '16–30 Days')
        self.assertEqual(get_ageing_bucket(45), '30+ Days')

    def test_exceptions_list_and_filter(self):
        res = self.client.get('/api/exceptions?filter=critical', headers={'Authorization': f'Bearer {self.token}'})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn('exceptions', data)
        for exc in data['exceptions']:
            self.assertEqual(exc['priority'], 'Critical')

    def test_exception_detail_and_ai_root_cause(self):
        # Fetch first exception
        res = self.client.get('/api/exceptions?limit=1', headers={'Authorization': f'Bearer {self.token}'})
        self.assertEqual(res.status_code, 200)
        exc_id = res.get_json()['exceptions'][0]['id']

        # Fetch detail
        res_detail = self.client.get(f'/api/exceptions/{exc_id}', headers={'Authorization': f'Bearer {self.token}'})
        self.assertEqual(res_detail.status_code, 200)
        data = res_detail.get_json()
        self.assertIn('exception', data)
        self.assertIn('ai_recommendation', data)
        rec = data['ai_recommendation']
        self.assertIn('probable_root_cause', rec)
        self.assertIn('basis', rec)
        # The suggestion is a lookup by exception type, so no invented confidence score or model name
        self.assertNotIn('confidence', rec)
        self.assertNotIn('ai_model', rec)

    def test_exception_comment_addition(self):
        res = self.client.get('/api/exceptions?limit=1', headers={'Authorization': f'Bearer {self.token}'})
        exc_id = res.get_json()['exceptions'][0]['id']

        comment_res = self.client.post(
            f'/api/exceptions/{exc_id}/comments',
            headers={'Authorization': f'Bearer {self.token}'},
            json={'comment': 'QA Automated Test Comment - Verified discrepancy.'}
        )
        self.assertEqual(comment_res.status_code, 200)

    def test_manager_approval_workflow(self):
        import uuid
        # Create an exception needing approval
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM transactions LIMIT 1")
        txn_id = cursor.fetchone()['id']
        app_code = f"EXC-APP-{uuid.uuid4().hex[:6]}"
        cursor.execute("""
            INSERT INTO exceptions (exception_code, transaction_id, exception_type, description, amount, currency, priority, status, due_date, approval_status)
            VALUES (?, ?, 'Amount Mismatch', 'Test Approval', 12000.0, 'USD', 'Critical', 'Pending Approval', CURRENT_TIMESTAMP, 'Pending Approval')
        """, (app_code, txn_id))
        test_exc_id = cursor.lastrowid
        cursor.execute("""
            INSERT INTO approvals (exception_id, requested_by, proposed_resolution, status)
            VALUES (?, 1, 'Write-off approved fee discrepancy', 'Pending Approval')
        """, (test_exc_id,))
        conn.commit()
        conn.close()

        # Approve it via POST /api/exceptions/:id/approve
        app_res = self.client.post(
            f'/api/exceptions/{test_exc_id}/approve',
            headers={'Authorization': f'Bearer {self.token}'},
            json={'action': 'approve', 'comments': 'Approved by Finance Director.'}
        )
        self.assertEqual(app_res.status_code, 200)
        self.assertEqual(app_res.get_json()['status'], 'Resolved')
        self.assertEqual(app_res.get_json()['approval_status'], 'Approved')

        # Test Reject action on another exception
        conn = get_db()
        cursor = conn.cursor()
        rej_code = f"EXC-REJ-{uuid.uuid4().hex[:6]}"
        cursor.execute("""
            INSERT INTO exceptions (exception_code, transaction_id, exception_type, description, amount, currency, priority, status, due_date, approval_status)
            VALUES (?, ?, 'Settlement Difference', 'Test Rejection', 8000.0, 'USD', 'High', 'Pending Approval', CURRENT_TIMESTAMP, 'Pending Approval')
        """, (rej_code, txn_id))
        rej_exc_id = cursor.lastrowid
        cursor.execute("""
            INSERT INTO approvals (exception_id, requested_by, proposed_resolution, status)
            VALUES (?, 1, 'Proposed reversal', 'Pending Approval')
        """, (rej_exc_id,))
        conn.commit()
        conn.close()

        rej_res = self.client.post(
            f'/api/exceptions/{rej_exc_id}/approve',
            headers={'Authorization': f'Bearer {self.token}'},
            json={'action': 'reject', 'comments': 'Insufficient documentation provided.'}
        )
        self.assertEqual(rej_res.status_code, 200)
        self.assertEqual(rej_res.get_json()['status'], 'Investigating')
        self.assertEqual(rej_res.get_json()['approval_status'], 'Rejected')

    def test_sla_batch_refresh(self):
        update_sla_statuses()
        # Verify no unhandled exceptions in SLA runner

if __name__ == '__main__':
    unittest.main()
