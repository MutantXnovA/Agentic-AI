"""
Vercel entry point. Vercel's Python runtime loads the Flask `app` defined here.
The application code lives in backend/ and imports its modules by plain name, so that
folder is put on the import path first.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'backend'))

from app import app  # noqa: E402,F401
