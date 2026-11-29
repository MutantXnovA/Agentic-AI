"""
Sign-in and account administration: demo login switch, passwords, deactivation.
"""
import os
import sys
import uuid
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testenv  # noqa: F401  (isolated test DB + sample data; must load before backend modules)

from app import create_app
from config import Config


class TestAccounts(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.client = create_app().test_client()
        cls.admin = {'Authorization': f"Bearer {cls.client.post('/api/auth/demo-login').get_json()['token']}"}

    def make_user(self, role='super_admin'):
        tag = uuid.uuid4().hex[:6]
        res = self.client.post('/api/users', headers=self.admin, json={
            'full_name': f'Test Person {tag}', 'username': f'tp_{tag}', 'email': f'tp_{tag}@example.com',
            'password': 'Initial#Pass1', 'role': role})
        self.assertEqual(res.status_code, 201, res.get_json())
        return res.get_json()['id'], f'tp_{tag}'

    def login(self, username, password):
        return self.client.post('/api/auth/login', json={'username': username, 'password': password})

    def test_demo_login_can_be_turned_off(self):
        original = Config.DEMO_LOGIN_ENABLED
        try:
            Config.DEMO_LOGIN_ENABLED = False
            self.assertEqual(self.client.post('/api/auth/demo-login').status_code, 403)
            self.assertFalse(self.client.get('/api/auth/options').get_json()['demo_login'])
        finally:
            Config.DEMO_LOGIN_ENABLED = original

    def test_admin_sets_password_and_user_signs_in(self):
        user_id, username = self.make_user()
        res = self.client.put(f'/api/users/{user_id}/password', headers=self.admin, json={'new_password': 'Temp#Pass2026'})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.login(username, 'Initial#Pass1').status_code, 401)
        ok = self.login(username, 'Temp#Pass2026')
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.get_json()['user']['role'], 'super_admin')

        # Too short is refused
        self.assertEqual(self.client.put(f'/api/users/{user_id}/password', headers=self.admin, json={'new_password': 'short'}).status_code, 400)

    def test_user_changes_own_password(self):
        user_id, username = self.make_user(role='reconciliation_analyst')
        token = self.login(username, 'Initial#Pass1').get_json()['token']
        me = {'Authorization': f'Bearer {token}'}
        change = lambda old, new: self.client.put('/api/auth/password', headers=me, json={'old_password': old, 'new_password': new})
        self.assertEqual(change('wrong-password', 'Another#Pass3').status_code, 400)
        self.assertEqual(change('Initial#Pass1', 'Initial#Pass1').status_code, 400)  # must differ
        self.assertEqual(change('Initial#Pass1', 'short').status_code, 400)
        self.assertEqual(change('Initial#Pass1', 'Another#Pass3').status_code, 200)
        self.assertEqual(self.login(username, 'Another#Pass3').status_code, 200)
        # An analyst is not allowed to set passwords (role check)
        self.assertEqual(self.client.put(f'/api/users/{user_id}/password', headers=me, json={'new_password': 'Whatever#123'}).status_code, 403)

    def test_user_without_email(self):
        tag = uuid.uuid4().hex[:6]
        for name in (f'noemail_a_{tag}', f'noemail_b_{tag}'):  # several blank emails are allowed
            res = self.client.post('/api/users', headers=self.admin, json={
                'full_name': name, 'username': name, 'email': '', 'password': 'Initial#Pass1', 'role': 'super_admin'})
            self.assertEqual(res.status_code, 201, res.get_json())
        self.assertEqual(self.login(f'noemail_a_{tag}', 'Initial#Pass1').status_code, 200)

    def test_old_database_gets_optional_email_without_losing_users(self):
        import sqlite3, tempfile
        import database
        path = os.path.join(tempfile.mkdtemp(), 'old.db')
        conn = sqlite3.connect(path)
        conn.execute("""CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, salt TEXT NOT NULL, full_name TEXT NOT NULL,
            role TEXT NOT NULL, department TEXT, is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        conn.execute("INSERT INTO users (id, username, email, password_hash, salt, full_name, role) VALUES (7, 'old', 'old@x.com', 'h', 's', 'Old User', 'auditor')")
        conn.commit()
        conn.close()

        original, original_url = Config.DB_PATH, Config.TURSO_DATABASE_URL
        try:
            Config.DB_PATH, Config.TURSO_DATABASE_URL = path, ''  # this test is about a local SQLite file
            database.migrate_users_email_optional()
        finally:
            Config.DB_PATH, Config.TURSO_DATABASE_URL = original, original_url

        conn = sqlite3.connect(path)
        notnull = {r[1]: r[3] for r in conn.execute("PRAGMA table_info(users)")}
        self.assertEqual(notnull['email'], 0)
        self.assertEqual(conn.execute("SELECT id, username, email FROM users").fetchall(), [(7, 'old', 'old@x.com')])
        conn.execute("INSERT INTO users (username, password_hash, salt, full_name, role) VALUES ('new', 'h', 's', 'New', 'auditor')")
        conn.close()

    def test_deactivated_user_is_locked_out(self):
        user_id, username = self.make_user()
        token = self.login(username, 'Initial#Pass1').get_json()['token']
        self.assertEqual(self.client.put(f'/api/users/{user_id}', headers=self.admin, json={'is_active': 0}).status_code, 200)
        self.assertEqual(self.login(username, 'Initial#Pass1').status_code, 401)
        # an already-issued token stops working too
        self.assertEqual(self.client.get('/api/auth/me', headers={'Authorization': f'Bearer {token}'}).status_code, 401)


if __name__ == '__main__':
    unittest.main()
