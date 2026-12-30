"""Repair articles 253-256 against a throwaway local schema.

The script is imported and pointed at the isolated test schema. Nothing
here contacts a non-local database.
"""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("FAMILY_ID", "1")
os.environ.setdefault("LOGGING", "ERROR")
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_NAME", "ftrees_test")

import db_utils as dbm
import feedback_html
from db_connection import config
from scripts import repair_feedback_html as repair
from tests.db_harness import IsolatedSchema

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
FIXTURES = ROOT / "tests" / "fixtures" / "feedback_html"
SAMPLES = Path("/cursor/stores/bot/feedback-html-samples")
IDS = {
    253: "article_zh.html",
    254: "article_ja.html",
    255: "article_en.html",
    256: "article_zh_cn.html",
}


def _original(name):
    sample = SAMPLES / name
    if sample.is_file():
        return sample.read_text(encoding="utf-8")
    return (FIXTURES / name).read_text(encoding="utf-8")


class RepairFeedbackHtmlTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        if config.host not in LOCAL_HOSTS:
            raise RuntimeError(f"Refusing repair tests against database host {config.host}")
        if config.database_url:
            raise RuntimeError("Refusing repair tests that use DATABASE_URL")
        IsolatedSchema.setUp(self)
        dbm.init_db()
        self._insert_rows()

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def _insert_rows(self):
        with dbm.get_db_connection() as conn:
            for article_id, name in IDS.items():
                original = _original(name)
                conn.execute(
                    f"""
                    INSERT INTO {dbm.db_tables['articles']}
                        (id, title, content, category, author, source, family_id, is_censored)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        article_id,
                        f"Title {article_id}",
                        feedback_html.escape_plain_feedback(original),
                        "Story",
                        "Owner",
                        "Letter",
                        1,
                        1,
                    ),
                )
            conn.execute(
                f"""
                INSERT INTO {dbm.db_tables['articles']}
                    (id, title, content, category, author, source, family_id, is_censored)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    238,
                    "Leave 238",
                    "<p>Already real tags</p><br>\n<br>\n<p>Next</p>",
                    "Story",
                    "Owner",
                    "Letter",
                    1,
                    1,
                ),
            )
            conn.commit()

    def _content(self, article_id):
        with dbm.get_db_connection() as conn:
            row = conn.execute(
                f"SELECT title, content, updated_at FROM {dbm.db_tables['articles']} WHERE id = %s",
                (article_id,),
            ).fetchone()
        return row

    def test_dry_run_prints_plan_and_does_not_write(self):
        before = {article_id: self._content(article_id)["content"] for article_id in IDS}
        buf = io.StringIO()
        with redirect_stdout(buf):
            planned = repair.dry_run()
        output = buf.getvalue()
        self.assertIn("dry-run", output)
        if config.password:
            self.assertNotIn(f":{config.password}@", output)
            self.assertNotIn("password", output.lower())
        for article_id in IDS:
            self.assertIn(f"id={article_id}", output)
            self.assertIn("matches_escaped_pattern=True", output)
            self.assertEqual(self._content(article_id)["content"], before[article_id])
        self.assertTrue(all(item["matches"] for item in planned))

    def test_apply_matches_sanitize_original_and_skips_other_ids(self):
        untouched = self._content(238)["content"]
        with tempfile.TemporaryDirectory() as tmp:
            backup = Path(tmp) / "repair-feedback-html-backup.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                repair.apply_repair(backup)
            self.assertTrue(backup.is_file())
            if config.password:
                self.assertNotIn(f":{config.password}@", buf.getvalue())
                self.assertNotIn("password", buf.getvalue().lower())
            for article_id, name in IDS.items():
                expected = feedback_html.prepare_feedback_content(_original(name))
                stored = self._content(article_id)["content"]
                self.assertEqual(
                    feedback_html.normalize_newlines(stored),
                    feedback_html.normalize_newlines(expected),
                    article_id,
                )
                self.assertNotIn("&lt;p&gt;", stored)
            self.assertEqual(self._content(238)["content"], untouched)

            # Second apply is a no-op: rows no longer match the escaped pattern.
            after_first = {article_id: self._content(article_id)["content"] for article_id in IDS}
            buf = io.StringIO()
            with redirect_stdout(buf):
                repair.apply_repair(Path(tmp) / "repair-feedback-html-backup-again.json")
            self.assertIn("status=skip", buf.getvalue())
            for article_id in IDS:
                self.assertEqual(self._content(article_id)["content"], after_first[article_id])

            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)

            buf = io.StringIO()
            with redirect_stdout(buf):
                repair.restore_repair(backup)
            for article_id, name in IDS.items():
                self.assertEqual(
                    self._content(article_id)["content"],
                    feedback_html.escape_plain_feedback(_original(name)),
                )

            # After restore the rows match the escaped pattern again.
            again = Path(tmp) / "repair-feedback-html-backup-after-restore.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                repair.apply_repair(again)
            self.assertTrue(again.is_file())
            self.assertEqual(again.stat().st_mode & 0o777, 0o600)
            for article_id, name in IDS.items():
                expected = feedback_html.prepare_feedback_content(_original(name))
                stored = self._content(article_id)["content"]
                self.assertEqual(
                    feedback_html.normalize_newlines(stored),
                    feedback_html.normalize_newlines(expected),
                    article_id,
                )

    def test_apply_refuses_to_overwrite_an_existing_backup(self):
        before = {article_id: self._content(article_id)["content"] for article_id in IDS}
        with tempfile.TemporaryDirectory() as tmp:
            backup = Path(tmp) / "repair-feedback-html-backup.json"
            backup.write_text("keep this backup\n", encoding="utf-8")
            os.chmod(backup, 0o600)
            with self.assertRaises(FileExistsError):
                repair.apply_repair(backup)
            self.assertEqual(backup.read_text(encoding="utf-8"), "keep this backup\n")
            for article_id in IDS:
                self.assertEqual(self._content(article_id)["content"], before[article_id])

    def test_hand_edited_row_is_skipped(self):
        with dbm.get_db_connection() as conn:
            conn.execute(
                f"UPDATE {dbm.db_tables['articles']} SET content = %s WHERE id = %s",
                ("<p>Edited by hand</p>", 255),
            )
            conn.commit()
        with tempfile.TemporaryDirectory() as tmp:
            backup = Path(tmp) / "repair-feedback-html-backup.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                repair.apply_repair(backup)
        self.assertEqual(self._content(255)["content"], "<p>Edited by hand</p>")
        self.assertIn("id=255", buf.getvalue())
        self.assertIn("status=skip", buf.getvalue())
        self.assertNotIn("&lt;p&gt;", self._content(253)["content"])
