"""HTTP article batch editor.

The desktop editor in ops_artBatch.py loads one family, edits locally, and
writes on Save. These tests cover that workflow through the pure helpers
and the Flask handlers. PostgreSQL is the only database.
"""
import contextlib
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from werkzeug.datastructures import ImmutableMultiDict

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import db_utils as dbm
import ops_artHttp
from db_connection import config
from tests.db_harness import IsolatedSchema

SAMPLE_COLUMNS = [
    {"name": "id", "data_type": "integer"},
    {"name": "title", "data_type": "text"},
    {"name": "content", "data_type": "text"},
    {"name": "category", "data_type": "text"},
    {"name": "author", "data_type": "text"},
    {"name": "source", "data_type": "text"},
    {"name": "src_url", "data_type": "text"},
    {"name": "image_url", "data_type": "text"},
    {"name": "l10n", "data_type": "text"},
    {"name": "created_at", "data_type": "timestamp without time zone"},
    {"name": "updated_at", "data_type": "timestamp without time zone"},
    {"name": "user_id", "data_type": "integer"},
    {"name": "is_censored", "data_type": "integer"},
    {"name": "family_id", "data_type": "integer"},
]


def _quiet_env():
    env = os.environ.copy()
    env["LOGGING"] = "ERROR"
    return env


class ArtHttpPureTests(unittest.TestCase):
    def test_parser_accepts_both_family_flags_and_ignores_db(self):
        parser = ops_artHttp.build_parser()
        dashed = parser.parse_args(["--family-id", "7", "--db", "ignored.db", "--table", "articles"])
        self.assertEqual(dashed.family_id, "7")
        self.assertEqual(dashed.db, "ignored.db")
        self.assertEqual(dashed.table, "articles")
        underscored = parser.parse_args(["--family_id", "8", "--port", "8504", "--host", "0.0.0.0"])
        self.assertEqual(underscored.family_id, "8")
        self.assertEqual(underscored.port, "8504")
        self.assertEqual(underscored.host, "0.0.0.0")
        with open(os.devnull, "w", encoding="utf-8") as sink, contextlib.redirect_stderr(sink):
            with self.assertRaises(SystemExit):
                parser.parse_args([])

    def test_family_and_table_are_refused_before_startup(self):
        with self.assertRaises(SystemExit) as bad_family:
            ops_artHttp.main(["--family-id", "fam-1"])
        self.assertIn("numeric", str(bad_family.exception))
        with self.assertRaises(SystemExit) as blank_family:
            ops_artHttp.main(["--family-id", ""])
        self.assertIn("family-id", str(blank_family.exception))
        with patch("ops_artHttp.dbm.init_db") as init_db:
            with self.assertRaises(SystemExit) as bad_table:
                ops_artHttp.main(["--family-id", "1", "--table", "articles;drop"])
        self.assertIn("Invalid table name", str(bad_table.exception))
        init_db.assert_not_called()

    def test_process_exits_nonzero_without_a_numeric_family(self):
        refused = subprocess.run(
            [sys.executable, "ops_artHttp.py", "--family-id", "fam-1"],
            cwd=ROOT,
            env=_quiet_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("numeric", (refused.stderr + refused.stdout).lower())
        missing = subprocess.run(
            [sys.executable, "ops_artHttp.py"],
            cwd=ROOT,
            env=_quiet_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(missing.returncode, 2)
        self.assertIn("family-id", missing.stderr)

    def test_port_defaults_to_8502_and_honors_cli_and_env(self):
        with patch.dict(os.environ, {"ART_HTTP_HOST": "", "ART_HTTP_PORT": "", "ART_HTTP_THREADS": "1"}, clear=False):
            self.assertEqual(ops_artHttp.server_settings(), ("127.0.0.1", 8502, 1))
        with patch.dict(os.environ, {"ART_HTTP_HOST": "0.0.0.0", "ART_HTTP_PORT": "8503"}, clear=False):
            self.assertEqual(ops_artHttp.server_settings()[:2], ("0.0.0.0", 8503))
            self.assertEqual(ops_artHttp.server_settings("10.0.0.8", "8600")[:2], ("10.0.0.8", 8600))
        with patch.dict(os.environ, {"ART_HTTP_PORT": "nope", "ART_HTTP_THREADS": "0"}, clear=False):
            with self.assertLogs("ops_artHttp", level="WARNING"):
                _host, port, threads = ops_artHttp.server_settings()
        self.assertEqual(port, 8502)
        self.assertEqual(threads, 1)
        self.assertEqual(ops_artHttp.DEFAULT_PORT, 8502)

    def test_main_starts_waitress_on_8502_for_the_family(self):
        with patch.dict(os.environ, {"ART_HTTP_PORT": "", "ART_HTTP_HOST": "", "ART_HTTP_DEV": ""}, clear=False):
            with patch("ops_artHttp.serve_http") as serve, patch("ops_artHttp.dbm.init_db") as init_db:
                ops_artHttp.main(["--family-id", "4", "--db", "unused.db"])
        init_db.assert_called_once()
        app, host, port, _threads, dev = serve.call_args.args
        self.assertEqual(host, "127.0.0.1")
        self.assertEqual(port, 8502)
        self.assertFalse(dev)
        self.assertEqual(app.config["FAMILY_ID"], 4)
        self.assertEqual(app.config["ARTICLE_TABLE"], dbm.db_tables["articles"])

    def test_dev_flag_and_env_select_the_flask_server(self):
        with patch.dict(os.environ, {"ART_HTTP_DEV": "1"}, clear=False):
            with patch("ops_artHttp.serve_http") as serve, patch("ops_artHttp.dbm.init_db"):
                ops_artHttp.main(["--family_id", " 12 "])
        self.assertTrue(serve.call_args.args[4])
        self.assertEqual(serve.call_args.args[0].config["FAMILY_ID"], 12)

    def test_new_row_uses_the_desktop_defaults(self):
        row = ops_artHttp.build_new_row(SAMPLE_COLUMNS, 3, stamp="2024-05-06 07:08:09")
        self.assertEqual(row["title"], "New Article")
        self.assertEqual(row["content"], "")
        self.assertEqual(row["category"], "News")
        self.assertEqual(row["author"], "")
        self.assertEqual(row["source"], "")
        self.assertEqual(row["src_url"], "")
        self.assertEqual(row["image_url"], "")
        self.assertEqual(row["l10n"], "US")
        self.assertEqual(row["user_id"], "0")
        self.assertEqual(row["is_censored"], "0")
        self.assertEqual(row["family_id"], "3")
        self.assertEqual(row["created_at"], "2024-05-06 07:08:09")
        self.assertEqual(row["updated_at"], "2024-05-06 07:08:09")
        self.assertEqual(row["id"], "")
        self.assertTrue(row["_key"].startswith("new-"))

    def test_updated_at_alone_is_not_dirty_and_other_edits_stamp(self):
        baseline = [{
            "id": "5",
            "title": "Hello",
            "content": "body",
            "category": "News",
            "author": "",
            "source": "",
            "src_url": "",
            "image_url": "",
            "l10n": "US",
            "created_at": "2020-01-02 03:04:05",
            "updated_at": "2020-01-02 03:04:05",
            "user_id": "0",
            "is_censored": "0",
            "family_id": "1",
        }]
        indexed = ops_artHttp.index_baseline(baseline)
        stamp_only = dict(baseline[0], _key="id-5", updated_at="2030-01-01 00:00:00")
        self.assertFalse(ops_artHttp.editor_is_dirty([stamp_only], indexed, []))
        edited = dict(stamp_only, title="Hello there", family_id="99")
        self.assertTrue(ops_artHttp.editor_is_dirty([edited], indexed, []))
        ops_artHttp.apply_stamps([edited], indexed, 1, "2024-02-03 04:05:06")
        self.assertEqual(edited["updated_at"], "2024-02-03 04:05:06")
        self.assertEqual(edited["family_id"], "1")
        self.assertTrue(ops_artHttp.editor_is_dirty([{"_key": "new-abcdef0123", "id": ""}], {}, []))
        self.assertTrue(ops_artHttp.editor_is_dirty([], {}, ["5"]))

    def test_coerce_and_count_warning(self):
        self.assertEqual(ops_artHttp.coerce_cell("user_id", "", "integer"), 0)
        self.assertEqual(ops_artHttp.coerce_cell("is_censored", " -2 ", "integer"), -2)
        self.assertEqual(ops_artHttp.coerce_cell("author", "  Ada  ", "text"), "  Ada  ")
        with self.assertRaises(ops_artHttp.EditorError):
            ops_artHttp.coerce_cell("is_censored", "nope", "integer")
        with self.assertRaises(ops_artHttp.EditorError):
            ops_artHttp.coerce_cell("is_censored", "9999999999", "integer")
        with self.assertRaises(ops_artHttp.EditorError):
            ops_artHttp.coerce_cell("updated_at", "tomorrow", "timestamp without time zone")
        self.assertEqual(
            ops_artHttp.coerce_cell("updated_at", "2024-05-06 07:08:09", "timestamp without time zone"),
            "2024-05-06 07:08:09",
        )
        self.assertEqual(
            ops_artHttp.count_warning(2, 1, 7),
            "Warning: family 7 has 2 rows in the database and 1 in the editor",
        )
        self.assertIsNone(ops_artHttp.count_warning(2, 2, 7))

    def test_posted_keys_and_snapshot_must_be_well_formed(self):
        with self.assertRaises(ops_artHttp.EditorError):
            ops_artHttp.parse_posted_rows(
                ImmutableMultiDict([("row_key", "bad key")]),
                SAMPLE_COLUMNS,
            )
        with self.assertRaises(ops_artHttp.EditorError):
            ops_artHttp.parse_baseline("{", SAMPLE_COLUMNS)
        with self.assertRaises(ops_artHttp.EditorError):
            ops_artHttp.parse_pending_delete("1,nope")
        self.assertEqual(ops_artHttp.parse_pending_delete("2, 2, 03"), ["2", "3"])

    def test_create_app_rejects_a_bad_table_without_connecting(self):
        with self.assertRaises(ValueError):
            ops_artHttp.create_app(1, "articles;drop")
        with self.assertRaises(ValueError):
            ops_artHttp.create_app("")

    def test_docs_describe_how_to_launch_on_8502(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        sample = (ROOT / "template.env.txt").read_text(encoding="utf-8")
        self.assertIn("python ops_artHttp.py --family-id 1", readme)
        self.assertIn("http://127.0.0.1:8502", readme)
        self.assertIn("ART_HTTP_PORT", readme)
        self.assertIn("ART_HTTP_HOST=127.0.0.1", sample)
        self.assertIn("ART_HTTP_PORT=8502", sample)
        self.assertIn("OPS_SVR=http://127.0.0.1:5566", sample)


class ArtHttpDatabaseTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        IsolatedSchema.setUp(self)
        dbm.init_db()
        self.table = dbm.db_tables["articles"]
        self.columns = ops_artHttp.load_columns(self.table)
        self.app = ops_artHttp.create_app(1, self.table)
        self.app.config["WTF_CSRF_ENABLED"] = False
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def _insert(self, family_id=1, title="Visible", **extra):
        payload = {
            "title": title,
            "content": "body",
            "category": "News",
            "author": "Ada",
            "source": "notes",
            "src_url": "",
            "image_url": "",
            "l10n": "US",
            "created_at": "2020-01-02 03:04:05",
            "updated_at": "2020-01-02 03:04:05",
            "user_id": 0,
            "is_censored": 0,
            "family_id": family_id,
        }
        payload.update(extra)
        names = list(payload)
        quoted = dbm.quote_ident(self.table)
        with dbm.get_db_connection() as conn:
            row = conn.execute(
                f"INSERT INTO {quoted} ({', '.join(dbm.quote_ident(name) for name in names)}) "
                f"VALUES ({', '.join('%s' for _name in names)}) RETURNING id",
                tuple(payload[name] for name in names),
            ).fetchone()
        return int(row["id"])

    def _rows(self, family_id):
        return ops_artHttp.load_family_rows(self.table, family_id, self.columns)

    def _post(self, action, rows, baseline, pending=None, selected=None):
        data = [
            ("action", action),
            ("pending_delete", ",".join(str(item) for item in (pending or []))),
            ("baseline", json.dumps(baseline)),
        ]
        for row in rows:
            data.append(("row_key", row["_key"]))
            data.append((f"id-{row['_key']}", row.get("id", "")))
            for column in self.columns:
                name = column["name"]
                if name == "id":
                    continue
                data.append((f"{name}-{row['_key']}", row.get(name, "")))
        for key in selected or []:
            data.append(("selected", key))
        return self.client.post("/", data=ImmutableMultiDict(data))

    def test_get_lists_only_this_family_and_escapes_text(self):
        self._insert(family_id=1, title='Say "hi" <b>', content="hello\nthere")
        self._insert(family_id=2, title="Secret other")
        response = self.client.get("/")
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Articles for family_id 1", body)
        self.assertIn(config.describe(), body)
        self.assertIn("postgresql://", body)
        self.assertNotIn("://ftrees:ftrees@", body)
        self.assertIn("Say &#34;hi&#34; &lt;b&gt;", body)
        self.assertIn("hello\nthere", body)
        self.assertNotIn("Secret other", body)
        self.assertIn('id="save-button" class="primary" disabled', body)
        self.assertIn("Delete ", body)
        self.assertIn("selected row(s)?", body)
        self.assertIn("pending=0", body)
        self.assertIn("approved=1", body)

    def test_missing_table_and_missing_family_column(self):
        missing = ops_artHttp.create_app(1, "not_articles")
        missing.config["WTF_CSRF_ENABLED"] = False
        response = missing.test_client().get("/")
        self.assertEqual(response.status_code, 500)
        self.assertIn(
            "not_articles is missing. Start the app once so init_db() creates it.",
            response.get_data(as_text=True),
        )
        with dbm.get_db_connection() as conn:
            conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
        bare = ops_artHttp.create_app(1, "notes")
        bare.config["WTF_CSRF_ENABLED"] = False
        refused = bare.test_client().get("/")
        self.assertEqual(refused.status_code, 400)
        self.assertIn("notes has no family_id column.", refused.get_data(as_text=True))

    def test_csrf_blocks_a_post_without_a_token(self):
        protected = ops_artHttp.create_app(1, self.table)
        client = protected.test_client()
        client.get("/")
        response = client.post("/", data={"action": "add"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("The form expired. Refresh and try again.", response.get_data(as_text=True))

    def test_add_does_not_persist_until_save_and_allows_duplicate_titles(self):
        added = self._post("add", [], [])
        body = added.get_data(as_text=True)
        self.assertEqual(added.status_code, 200)
        self.assertIn("Unsaved changes", body)
        self.assertNotIn('id="save-button" class="primary" disabled', body)
        self.assertEqual(self._rows(1), [])
        match = re.search(r'name="row_key" value="(new-[0-9a-f]+)"', body)
        self.assertIsNotNone(match)
        key = match.group(1)
        created = re.search(
            rf'name="created_at-{re.escape(key)}" value="([^"]*)"',
            body,
        ).group(1)
        updated = re.search(
            rf'name="updated_at-{re.escape(key)}" value="([^"]*)"',
            body,
        ).group(1)
        first = {"_key": key, "id": ""}
        for column in self.columns:
            name = column["name"]
            if name == "id":
                continue
            first[name] = re.search(
                rf'name="{re.escape(name)}-{re.escape(key)}" value="([^"]*)"',
                body,
            ).group(1) if name != "content" else ""
        self.assertEqual(first["title"], "New Article")
        self.assertEqual(first["category"], "News")
        self.assertEqual(first["l10n"], "US")
        self.assertEqual(first["family_id"], "1")
        self.assertEqual(first["is_censored"], "0")
        self.assertEqual(first["user_id"], "0")
        self.assertEqual(created, updated)
        second = ops_artHttp.build_new_row(self.columns, 1, stamp=created)
        second["title"] = "New Article"
        saved = self._post("save", [first, second], [])
        self.assertEqual(saved.status_code, 302)
        location = saved.headers["Location"]
        self.assertTrue(location.endswith("/"))
        self.assertTrue(location == "/" or location.startswith("http://localhost"))
        page = self.client.get("/")
        self.assertIn("Saved changes for family_id 1.", page.get_data(as_text=True))
        stored = self._rows(1)
        self.assertEqual([row["title"] for row in stored], ["New Article", "New Article"])
        self.assertEqual({row["family_id"] for row in stored}, {"1"})
        self.assertTrue(all(row["id"] for row in stored))
        self.assertNotIn("Warning: family", page.get_data(as_text=True))

    def test_edit_updates_one_family_and_pins_family_id(self):
        article_id = self._insert(family_id=1, title="Mine", content="hello\nthere")
        self._insert(family_id=2, title="Secret other")
        loaded = self._rows(1)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        edited = dict(loaded[0])
        edited["title"] = "Mine updated"
        edited["content"] = "hello\nthere!"
        edited["category"] = "Story"
        edited["is_censored"] = "1"
        edited["family_id"] = "99"
        response = self._post("save", [edited], baseline)
        self.assertEqual(response.status_code, 302)
        stored = self._rows(1)
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["id"], str(article_id))
        self.assertEqual(stored[0]["title"], "Mine updated")
        self.assertEqual(stored[0]["content"], "hello\nthere!")
        self.assertEqual(stored[0]["category"], "Story")
        self.assertEqual(stored[0]["is_censored"], "1")
        self.assertEqual(stored[0]["family_id"], "1")
        self.assertEqual(stored[0]["created_at"], "2020-01-02 03:04:05")
        self.assertNotEqual(stored[0]["updated_at"], "2020-01-02 03:04:05")
        self.assertEqual(self._rows(2)[0]["title"], "Secret other")
        self.assertEqual(self._rows(99), [])

    def test_delete_requires_a_selection_then_removes_on_save(self):
        article_id = self._insert(title="Gone soon")
        untouched = self._post("delete", self._rows(1), ops_artHttp.baseline_from_rows(self._rows(1), self.columns))
        self.assertEqual(untouched.status_code, 200)
        self.assertIn(ops_artHttp.NO_SELECTION, untouched.get_data(as_text=True))
        self.assertEqual(self._rows(1)[0]["title"], "Gone soon")

        loaded = self._rows(1)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        removed = self._post("delete", loaded, baseline, selected=[loaded[0]["_key"]])
        body = removed.get_data(as_text=True)
        self.assertNotIn('value="Gone soon"', body)
        self.assertIn("1 row(s) will be deleted when you save.", body)
        self.assertEqual(self._rows(1)[0]["title"], "Gone soon")
        saved = self._post("save", [], baseline, pending=[str(article_id)])
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(self._rows(1), [])

    def test_refresh_discards_unsaved_edits_and_clean_save_does_not_write(self):
        self._insert(title="Visible")
        loaded = self._rows(1)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        dirty = dict(loaded[0], title="Not saved")
        refreshed = self._post("refresh", [dirty], baseline)
        body = refreshed.get_data(as_text=True)
        self.assertIn('value="Visible"', body)
        self.assertNotIn('value="Not saved"', body)
        self.assertEqual(self._rows(1)[0]["title"], "Visible")

        stamp_only = dict(loaded[0], updated_at="2030-01-01 00:00:00")
        ignored = self._post("save", [stamp_only], baseline)
        self.assertEqual(ignored.status_code, 200)
        self.assertIn("No changes to save.", ignored.get_data(as_text=True))
        self.assertEqual(self._rows(1)[0]["updated_at"], "2020-01-02 03:04:05")
        self.assertEqual(self._rows(1)[0]["title"], "Visible")

    def test_invalid_integer_keeps_the_form_and_does_not_write(self):
        self._insert(title="Keep title")
        loaded = self._rows(1)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        edited = dict(loaded[0], title="Typed but not stored", is_censored="nope")
        response = self._post("save", [edited], baseline)
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn("is_censored must be an integer", body)
        self.assertIn('value="Typed but not stored"', body)
        self.assertEqual(self._rows(1)[0]["title"], "Keep title")
        self.assertEqual(self._rows(1)[0]["updated_at"], "2020-01-02 03:04:05")

    def test_other_family_rows_cannot_be_updated_or_deleted(self):
        self._insert(family_id=1, title="Mine")
        other = self._insert(family_id=2, title="Secret other")
        foreign = self._rows(2)
        foreign[0]["title"] = "Stolen"
        rejected = self._post("save", foreign, [])
        self.assertEqual(rejected.status_code, 400)
        self.assertIn(f"Article {other} belongs to family 2, not 1.", rejected.get_data(as_text=True))
        self.assertEqual(self._rows(2)[0]["title"], "Secret other")
        self.assertIn('value="Stolen"', rejected.get_data(as_text=True))

        deleted = self._post("save", [], [], pending=[str(other)])
        self.assertEqual(deleted.status_code, 400)
        self.assertEqual(self._rows(2)[0]["title"], "Secret other")
        self.assertEqual(self._rows(1)[0]["title"], "Mine")

    def test_save_failure_rolls_back_the_delete_and_the_insert(self):
        article_id = self._insert(title="Keep me")
        quoted = dbm.quote_ident(self.table)
        with dbm.get_db_connection() as conn:
            conn.execute(
                """
                CREATE OR REPLACE FUNCTION art_http_reject()
                RETURNS trigger
                LANGUAGE plpgsql
                AS $$
                BEGIN
                    RAISE EXCEPTION 'art http forced failure';
                END;
                $$
                """
            )
            conn.execute(
                f"CREATE TRIGGER art_http_reject_ins BEFORE INSERT ON {quoted} "
                "FOR EACH ROW EXECUTE FUNCTION art_http_reject()"
            )
        new_row = ops_artHttp.build_new_row(self.columns, 1, stamp="2024-05-06 07:08:09")
        new_row["title"] = "Should not land"
        baseline = ops_artHttp.baseline_from_rows(self._rows(1), self.columns)
        response = self._post("save", [new_row], baseline, pending=[str(article_id)])
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn("Save Error:", body)
        self.assertIn("art http forced failure", body)
        self.assertIn('value="Should not land"', body)
        stored = self._rows(1)
        self.assertEqual([row["title"] for row in stored], ["Keep me"])
        self.assertEqual(stored[0]["id"], str(article_id))

    def test_verify_saved_count_reads_postgres(self):
        self._insert(title="One")
        self.assertIsNone(ops_artHttp.verify_saved_count(self.table, 1, 1))
        warning = ops_artHttp.verify_saved_count(self.table, 1, 4)
        self.assertEqual(
            warning,
            "Warning: family 1 has 1 rows in the database and 4 in the editor",
        )


if __name__ == "__main__":
    unittest.main()
