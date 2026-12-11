"""Public ftrees.app URLs and the Safari rewrite for ngrok overrides.

The retired hosts are documented in scripts/migrate_ngrok_to_ftrees_app.sql.
Application code, templates, and family_template.db must not still contain them.
"""
import os
import re
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from public_urls import (
    DEFAULT_EDITOR_URL,
    DEFAULT_OPS_URL,
    DEFAULT_PORTAL_URL,
    editor_public_url,
    ops_public_url,
    password_reset_base_url,
    portal_url,
)

# Hosts that used to be hardcoded. The SQL script and this file may name
# them. Nothing else in the tree may.
RETIRED_HOSTS = (
    "crappie-on-kingfish.ngrok-free.app",
    "bold-squirrel-vertically.ngrok-free.app",
    "bold-squirrel-vertical.ngrok-free.app",
    "bold-squirrel-verticalement.ngrok-free.app",
)
NGROK_HOST = re.compile(br"ngrok(?:-free)?\.(?:app|io)", re.IGNORECASE)
ALLOWED_NGROK_FILES = {
    "scripts/migrate_ngrok_to_ftrees_app.sql",
    "tests/test_public_urls.py",
}
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", ".ruff_cache", ".pytest_cache"}


def _without(name):
    """Environ patch with one variable removed."""
    cleaned = os.environ.copy()
    cleaned.pop(name, None)
    return patch.dict(os.environ, cleaned, clear=True)


class PublicUrlTests(unittest.TestCase):
    def test_portal_defaults_to_www_and_honors_overrides(self):
        with _without("FT_SVR"):
            self.assertEqual(portal_url(), DEFAULT_PORTAL_URL)
            self.assertEqual(password_reset_base_url(), "https://www.ftrees.app")
        self.assertEqual(portal_url(""), "https://www.ftrees.app")
        self.assertEqual(portal_url("http://127.0.0.1:8501/"), "http://127.0.0.1:8501")
        self.assertEqual(
            portal_url("https://example.ngrok-free.app/"),
            "https://example.ngrok-free.app",
        )

    def test_safari_rewrite_is_limited_to_ngrok_hostnames(self):
        """Cloudflare https stays https. An ngrok override in FT_SVR still becomes http."""
        self.assertEqual(
            password_reset_base_url("https://crappie-on-kingfish.ngrok-free.app"),
            "http://crappie-on-kingfish.ngrok-free.app",
        )
        self.assertEqual(
            password_reset_base_url("https://EXAMPLE.NGROK-FREE.APP/reset"),
            "http://EXAMPLE.NGROK-FREE.APP/reset",
        )
        self.assertEqual(
            password_reset_base_url("http://example.ngrok-free.app"),
            "http://example.ngrok-free.app",
        )
        for untouched in (
            "https://www.ftrees.app",
            "https://owon.ftrees.app/feedback",
            "https://db.ftrees.app",
            "https://www.ftrees.app/path?ref=ngrok-free.app",
            "http://127.0.0.1:8501",
            "http://localhost:8501",
        ):
            self.assertEqual(password_reset_base_url(untouched), untouched)

    def test_ops_url_unset_stays_on_the_local_listener(self):
        with _without("OPS_URL"):
            self.assertEqual(ops_public_url(), "http://localhost:5566")
        self.assertEqual(ops_public_url("https://owon.ftrees.app/"), DEFAULT_OPS_URL)
        self.assertEqual(ops_public_url("http://127.0.0.1:5566"), "http://127.0.0.1:5566")

    def test_editor_url_defaults_to_the_db_hostname(self):
        with _without("ART_HTTP_URL"):
            self.assertEqual(editor_public_url(), DEFAULT_EDITOR_URL)
        self.assertEqual(editor_public_url("http://127.0.0.1:8502/"), "http://127.0.0.1:8502")

    def test_template_env_publishes_ftrees_app_and_keeps_local_binds(self):
        sample = (ROOT / "template.env.txt").read_text(encoding="utf-8")
        self.assertIn("FT_SVR=https://www.ftrees.app", sample)
        self.assertIn("OPS_URL=https://owon.ftrees.app", sample)
        self.assertIn("OPS_SVR=https://owon.ftrees.app", sample)
        self.assertIn("ART_HTTP_URL=https://db.ftrees.app", sample)
        self.assertIn("OPS_SVR_HOST=127.0.0.1", sample)
        self.assertIn("OPS_SVR_PORT=5566", sample)
        self.assertIn("ART_HTTP_HOST=127.0.0.1", sample)
        self.assertIn("ART_HTTP_PORT=8502", sample)
        self.assertIn("FT_SVR_PORT=8501", sample)
        self.assertIn("http://127.0.0.1:8501", sample)
        self.assertIn("http://127.0.0.1:5566", sample)
        self.assertIn("http://127.0.0.1:8502", sample)
        self.assertNotIn("ngrok-free.app", sample)
        self.assertNotIn("ngrok.io", sample)

    def test_sample_articles_link_feedback_on_owon(self):
        db_path = ROOT / "family_template.db"
        blob = db_path.read_bytes()
        self.assertIsNone(NGROK_HOST.search(blob))
        self.assertNotIn(b"crappie", blob.lower())
        con = sqlite3.connect(db_path)
        try:
            rows = con.execute(
                "SELECT id, l10n, content, src_url FROM articles ORDER BY id"
            ).fetchall()
        finally:
            con.close()
        linked = [row for row in rows if row[2] and "owon.ftrees.app/feedback" in row[2]]
        self.assertEqual(
            [row[0] for row in linked],
            [1, 2, 112, 122, 132, 142, 152, 162, 172, 182, 192],
        )
        for article_id, _lang, content, src_url in linked:
            self.assertIn('href="https://owon.ftrees.app/feedback"', content, article_id)
            self.assertNotIn("ngrok", content)
            self.assertNotIn("owon.ftrees.app/フィードバック", content)
            self.assertEqual(src_url, "https://owon.ftrees.app/feedback")

    def test_migration_script_covers_every_retired_host(self):
        script = (ROOT / "scripts" / "migrate_ngrok_to_ftrees_app.sql").read_text(encoding="utf-8")
        for host in RETIRED_HOSTS:
            self.assertIn(host, script)
        self.assertIn("https://owon.ftrees.app/feedback", script)
        self.assertIn("https://www.ftrees.app", script)
        self.assertIn("https://owon.ftrees.app", script)
        self.assertIn("DISABLE TRIGGER update_article_timestamp", script)
        self.assertIn("ENABLE TRIGGER update_article_timestamp", script)
        self.assertIn("フィードバック", script)

    def test_no_other_file_hardcodes_an_ngrok_host(self):
        offenders = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS]
            for name in filenames:
                path = Path(dirpath) / name
                relative = path.relative_to(ROOT).as_posix()
                if relative in ALLOWED_NGROK_FILES:
                    continue
                try:
                    blob = path.read_bytes()
                except OSError:
                    continue
                if NGROK_HOST.search(blob):
                    offenders.append(relative)
        self.assertEqual(offenders, [])

    def test_reset_and_portal_call_sites_use_the_helpers(self):
        portal = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        journal = (ROOT / "ops_svr.py").read_text(encoding="utf-8")
        editor = (ROOT / "ops_artHttp.py").read_text(encoding="utf-8")
        self.assertIn("password_reset_base_url()", portal)
        self.assertIn("portal_url()", journal)
        self.assertIn("editor_public_url()", editor)


if __name__ == "__main__":
    unittest.main()
