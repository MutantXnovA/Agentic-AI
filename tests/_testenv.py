"""
Imported first by every test module. Runs the suite against its own throwaway SQLite
database loaded with the fictional sample dataset, so tests never touch the real
backend/reconx_financial.db and the app itself starts with no invented data.
"""
import os
import sys
import tempfile

os.environ.setdefault('RECONX_DB_PATH', os.path.join(tempfile.mkdtemp(prefix='reconx_tests_'), 'test.db'))
os.environ['RECONX_DEMO_DATA'] = '1'
os.environ['RECONX_DEMO_LOGIN'] = '1'  # tests sign in through the demo admin

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend')))
