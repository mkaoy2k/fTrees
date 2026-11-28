"""Unit tests for fTrees.

Database tests use PostgreSQL. ``DB_NAME`` that still points at a SQLite
file is replaced so importing a test module cannot open a file database.
"""
import os

os.environ.setdefault("DB_SVR", "postgres")
if os.environ.get("DB_SVR", "").lower() in ("", "sqlite", "sqlite3"):
    os.environ["DB_SVR"] = "postgres"
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_PORT", "5432")
os.environ.setdefault("DB_USER", "ftrees")
os.environ.setdefault("DB_PASSWORD", "ftrees")
os.environ.setdefault("LOGGING", "ERROR")

_name = os.environ.get("DB_NAME", "ftrees_test")
if not _name or "/" in _name or _name.endswith(".db"):
    _name = "ftrees_test"
os.environ["DB_NAME"] = _name
# Discrete settings own the connection so each test can SET search_path.
os.environ["DATABASE_URL"] = ""
