"""One PostgreSQL schema per test so cases do not share rows."""
import uuid

import psycopg

from db_connection import config, quote_ident


class IsolatedSchema:
    """Create ``ft_<hex>`` and point ``config.schema`` at it for one test."""

    def setUp(self):
        self.schema = "ft_" + uuid.uuid4().hex[:16]
        self._previous_schema = config.schema
        self._previous_url = config.database_url
        config.database_url = ""
        with psycopg.connect(config.conninfo(), autocommit=True) as conn:
            conn.execute(f"CREATE SCHEMA {quote_ident(self.schema)}")
        config.schema = self.schema

    def tearDown(self):
        schema = getattr(self, "schema", None)
        config.schema = "public"
        if schema:
            with psycopg.connect(config.conninfo(), autocommit=True) as conn:
                conn.execute(f"DROP SCHEMA IF EXISTS {quote_ident(schema)} CASCADE")
        config.schema = self._previous_schema
        config.database_url = self._previous_url
