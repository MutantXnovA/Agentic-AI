import sys
import os
import unittest
import json
import io

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend')))

from app import create_app
from database import get_db
from ai_assistant import detect_anomalies, analyze_exception_root_cause

class TestIngestionAndAnomalies(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()
        res = cls.client.post('/api/auth/demo-login')
        cls.token = res.get_json()['token']
        cls.headers = {'Authorization': f'Bearer {cls.token}'}

    def test_csv_file_preview_and_confirm(self):
        import uuid
        uid = uuid.uuid4().hex[:6]
        # 1. Preview CSV
        csv_data = (
            f"TxnID,RefNum,Date,Amount,Curr,Party\n"
            f"IMP-CSV-{uid}-1,REF-{uid}-1,2026-10-15,1500.50,USD,Apex Corp\n"
            f"IMP-CSV-{uid}-2,REF-{uid}-2,2026-10-15,2500.00,USD,Stripe\n"
        )
        data = {
            'file': (io.BytesIO(csv_data.encode('utf-8')), 'test_bank_feed.csv')
        }
        res_prev = self.client.post(
            '/api/ingestion/preview',
            headers=self.headers,
            content_type='multipart/form-data',
            data=data
        )
        self.assertEqual(res_prev.status_code, 200)
        p_json = res_prev.get_json()
        self.assertIn('temp_file_path', p_json)
        self.assertEqual(p_json['estimated_records'], 2)
        self.assertIn('TxnID', p_json['headers'])

        # 2. Confirm CSV Import
        mapping = {
            'external_txn_id': 'TxnID',
            'ref_number': 'RefNum',
            'txn_date': 'Date',
            'amount': 'Amount',
            'currency': 'Curr',
            'counterparty': 'Party'
        }
        res_conf = self.client.post(
            '/api/ingestion/confirm',
            headers=self.headers,
            json={
                'temp_file_path': p_json['temp_file_path'],
                'source_id': 1,
                'mapping': mapping
            }
        )
        self.assertEqual(res_conf.status_code, 200)
        c_json = res_conf.get_json()['summary']
        self.assertEqual(c_json['records_accepted'], 2)
        self.assertEqual(c_json['records_rejected'], 0)

    def test_json_file_preview_and_confirm(self):
        import uuid
        uid = uuid.uuid4().hex[:6]
        # 1. Preview JSON file
        json_content = json.dumps([
            {"external_txn_id": f"IMP-JSON-{uid}-1", "ref_number": f"REF-J{uid}-1", "txn_date": "2026-10-16", "amount": "3400.00", "currency": "USD", "counterparty": "Nexus Logistics"},
            {"external_txn_id": f"IMP-JSON-{uid}-2", "ref_number": f"REF-J{uid}-2", "txn_date": "2026-10-16", "amount": "4500.00", "currency": "USD", "counterparty": "Delta Telecom"}
        ])
        data = {
            'file': (io.BytesIO(json_content.encode('utf-8')), 'feed.json')
        }
        res_prev = self.client.post(
            '/api/ingestion/preview',
            headers=self.headers,
            content_type='multipart/form-data',
            data=data
        )
        self.assertEqual(res_prev.status_code, 200)
        p_json = res_prev.get_json()
        self.assertEqual(p_json['file_format'], 'json')
        self.assertEqual(p_json['estimated_records'], 2)

        # 2. Confirm JSON Import
        mapping = {
            'external_txn_id': 'external_txn_id',
            'ref_number': 'ref_number',
            'txn_date': 'txn_date',
            'amount': 'amount',
            'currency': 'currency',
            'counterparty': 'counterparty'
        }
        res_conf = self.client.post(
            '/api/ingestion/confirm',
            headers=self.headers,
            json={
                'temp_file_path': p_json['temp_file_path'],
                'source_id': 2,
                'mapping': mapping
            }
        )
        self.assertEqual(res_conf.status_code, 200)
        c_json = res_conf.get_json()['summary']
        self.assertEqual(c_json['records_accepted'], 2)

    def test_ingestion_validation_and_duplicate_rejection(self):
        import uuid
        uid = uuid.uuid4().hex[:6]
        # Ingestion with invalid records: non-numeric amount, negative amount, missing external_txn_id
        bad_csv = (
            f"TxnID,Amount,Date\n"
            f",500.0,2026-10-17\n"  # Missing ID
            f"BAD-{uid}-002,-100.0,2026-10-17\n"  # Negative amount
            f"BAD-{uid}-003,NOT_A_NUM,2026-10-17\n"  # Non-numeric
            f"BAD-{uid}-004,150.0,2026-10-17\n"  # Valid
            f"BAD-{uid}-004,150.0,2026-10-17\n"  # Duplicate within file
        )
        prev_res = self.client.post(
            '/api/ingestion/preview',
            headers=self.headers,
            content_type='multipart/form-data',
            data={'file': (io.BytesIO(bad_csv.encode('utf-8')), 'bad.csv')}
        )
        p_json = prev_res.get_json()

        conf_res = self.client.post(
            '/api/ingestion/confirm',
            headers=self.headers,
            json={
                'temp_file_path': p_json['temp_file_path'],
                'source_id': 1,
                'mapping': {'external_txn_id': 'TxnID', 'amount': 'Amount', 'txn_date': 'Date'}
            }
        )
        self.assertEqual(conf_res.status_code, 200)
        s = conf_res.get_json()['summary']
        self.assertEqual(s['records_accepted'], 1)  # Only BAD-004 accepted
        self.assertEqual(s['records_rejected'], 4)
        self.assertGreaterEqual(s['duplicate_records'], 1)

    def test_direct_api_ingest_json(self):
        import uuid
        uid = uuid.uuid4().hex[:6]
        payload = {
            'source_id': 1,
            'transactions': [
                {'external_txn_id': f'DIR-API-{uid}-1', 'amount': 990.0, 'currency': 'USD', 'txn_date': '2026-10-18', 'counterparty': 'Direct API Corp'},
                {'external_txn_id': f'DIR-API-{uid}-2', 'amount': 1250.0, 'currency': 'USD', 'txn_date': '2026-10-18', 'counterparty': 'Direct API Corp'}
            ]
        }
        res = self.client.post('/api/ingest', headers=self.headers, json=payload)
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data['summary']['records_accepted'], 2)

    def test_ai_anomaly_detection_logic_and_api(self):
        # 1. Test logic function
        sample_txns = [
            {'id': 1, 'external_txn_id': 'TXN-A1', 'amount': 6000.0, 'ref_number': 'REF-A'},  # Exact multiple of 1,000 above 5,000
            {'id': 2, 'external_txn_id': 'TXN-A2', 'amount': 75000.0, 'ref_number': 'REF-B'},  # Extreme outlier >= 50,000
            {'id': 3, 'external_txn_id': 'TXN-A3', 'amount': 321.45, 'ref_number': 'REF-DUP'},
            {'id': 4, 'external_txn_id': 'TXN-A4', 'amount': 321.45, 'ref_number': 'REF-DUP'},  # Duplicate reference
            {'id': 5, 'external_txn_id': 'TXN-A5', 'amount': 124.50, 'ref_number': 'REF-NORM'}
        ]
        anomalies = detect_anomalies(sample_txns)
        self.assertGreaterEqual(len(anomalies), 3)

        # 2. Test API endpoint
        res = self.client.get('/api/transactions/anomalies', headers=self.headers)
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn('anomalies', data)
        self.assertIn('total_scanned', data)

    def test_dashboard_and_reports_endpoints(self):
        # Dashboard KPIs & Charts
        res_dash = self.client.get('/api/reports/dashboard', headers=self.headers)
        self.assertEqual(res_dash.status_code, 200)
        dash_data = res_dash.get_json()
        self.assertIn('kpis', dash_data)
        self.assertIn('charts', dash_data)
        self.assertGreater(dash_data['kpis']['total_transactions'], 0)

        # Financial impact
        res_impact = self.client.get('/api/reports/financial-impact', headers=self.headers)
        self.assertEqual(res_impact.status_code, 200)
        self.assertIn('total_discrepancy_value', res_impact.get_json())

        # CSV Export for transactions
        res_csv_txn = self.client.get(f'/api/reports/export?type=transactions&token={self.token}')
        self.assertEqual(res_csv_txn.status_code, 200)
        self.assertEqual(res_csv_txn.mimetype, 'text/csv')
        self.assertIn('Txn ID', res_csv_txn.data.decode('utf-8'))

        # CSV Export for exceptions
        res_csv_exc = self.client.get(f'/api/reports/export?type=exceptions&token={self.token}')
        self.assertEqual(res_csv_exc.status_code, 200)
        self.assertEqual(res_csv_exc.mimetype, 'text/csv')
        self.assertIn('Exception Code', res_csv_exc.data.decode('utf-8'))

    def test_notifications_endpoints(self):
        res = self.client.get('/api/notifications', headers=self.headers)
        self.assertEqual(res.status_code, 200)
        self.assertIn('notifications', res.get_json())
        self.assertIn('unread_count', res.get_json())

        # Mark all read
        res_read = self.client.put('/api/notifications/read-all', headers=self.headers)
        self.assertEqual(res_read.status_code, 200)

if __name__ == '__main__':
    unittest.main()
