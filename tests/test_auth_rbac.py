import sys
import os
import unittest
import json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testenv  # noqa: F401  (isolated test DB + sample data; must load before backend modules)

from auth import hash_password, verify_password, generate_jwt, decode_jwt
from app import create_app
from database import get_db

class TestAuthRBAC(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()

    def test_password_hashing_and_verification(self):
        pwd = 'SecurePassword@123'
        phash, salt = hash_password(pwd)
        self.assertTrue(verify_password(pwd, phash, salt))
        self.assertFalse(verify_password('WrongPassword', phash, salt))

    def test_jwt_generation_and_decoding(self):
        user_payload = {
            'id': 10,
            'username': 'testuser',
            'email': 'testuser@reconx.com',
            'role': 'reconciliation_analyst',
            'full_name': 'Test User'
        }
        token = generate_jwt(user_payload)
        decoded = decode_jwt(token)
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded['username'], 'testuser')
        self.assertEqual(decoded['role'], 'reconciliation_analyst')

    def test_invalid_and_tampered_jwt(self):
        self.assertIsNone(decode_jwt('invalid.jwt.token'))
        self.assertIsNone(decode_jwt(''))

    def test_demo_login_endpoint(self):
        res = self.client.post('/api/auth/demo-login')
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn('token', data)
        self.assertEqual(data['user']['role'], 'super_admin')

    def test_login_endpoint_success_and_failure(self):
        # Valid login
        res = self.client.post('/api/auth/login', json={'username': 'admin', 'password': 'Admin@123'})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn('token', data)

        # Invalid password
        res_fail = self.client.post('/api/auth/login', json={'username': 'admin', 'password': 'WrongPassword!'})
        self.assertEqual(res_fail.status_code, 401)

    def test_unauthenticated_request_rejected(self):
        res = self.client.get('/api/users')
        self.assertEqual(res.status_code, 401)

    def test_rbac_protection_on_admin_routes(self):
        # Log in as read-only user
        res_view = self.client.post('/api/auth/login', json={'username': 'viewer', 'password': 'Viewer@123'})
        self.assertEqual(res_view.status_code, 200)
        viewer_token = res_view.get_json()['token']

        # Viewer attempting to create a user (requires super_admin/finance_admin)
        res_create = self.client.post(
            '/api/users',
            headers={'Authorization': f'Bearer {viewer_token}'},
            json={'username': 'hacker', 'email': 'hacker@test.com', 'password': '123', 'full_name': 'Hacker'}
        )
        self.assertEqual(res_create.status_code, 403)

        # Admin attempting to create a user
        res_adm = self.client.post('/api/auth/demo-login')
        admin_token = res_adm.get_json()['token']
        res_create_adm = self.client.post(
            '/api/users',
            headers={'Authorization': f'Bearer {admin_token}'},
            json={'username': f'test_user_{os.urandom(2).hex()}', 'email': f'tu_{os.urandom(2).hex()}@reconx.com', 'password': 'Test@123', 'full_name': 'Test RBAC User'}
        )
        self.assertEqual(res_create_adm.status_code, 201)

if __name__ == '__main__':
    unittest.main()
