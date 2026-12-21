"""HTTP article batch editor.

The desktop editor in ops_artBatch.py loads one family, edits locally, and
writes on Save. These tests cover that workflow through the pure helpers
and the Flask handlers. PostgreSQL is the only database.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from werkzeug.datastructures import ImmutableMultiDict

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import auth_utils as au
import db_utils as dbm
import funcUtils as fu
import ops_artHttp
import seo
from db_connection import config
from public_urls import editor_public_url
from tests.db_harness import IsolatedSchema

PLATFORM_EMAIL = "platform@example.com"
PLATFORM_PASSWORD = "platform-secret"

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
        omitted = parser.parse_args([])
        self.assertIsNone(omitted.family_id)

    def test_family_and_table_are_refused_before_startup(self):
        with self.assertRaises(SystemExit) as bad_family:
            ops_artHttp.main(["--family-id", "fam-1"])
        self.assertIn("numeric", str(bad_family.exception))
        with patch("ops_artHttp.serve_http") as serve, patch("ops_artHttp.dbm.init_db") as init_db:
            ops_artHttp.main(["--family-id", ""])
            ops_artHttp.main([])
        self.assertIsNone(serve.call_args_list[0].args[0].config["FAMILY_ID"])
        self.assertIsNone(serve.call_args_list[1].args[0].config["FAMILY_ID"])
        self.assertEqual(init_db.call_count, 2)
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
        self.assertIsNone(ops_artHttp.coerce_cell("translation_group", "", "integer"))
        self.assertEqual(ops_artHttp.coerce_cell("translation_group", "237", "integer"), 237)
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

    def test_explicit_save_wins_over_the_enter_sentinel(self):
        both = ImmutableMultiDict([("action", "implicit"), ("action", "save")])
        self.assertEqual(ops_artHttp.posted_action(both), "save")
        self.assertEqual(
            ops_artHttp.posted_action(ImmutableMultiDict([("action", "implicit")])),
            "implicit",
        )
        self.assertEqual(ops_artHttp.posted_action(ImmutableMultiDict()), "")
        self.assertEqual(
            ops_artHttp.checked_row_keys(ImmutableMultiDict([
                ("selected", "id-3"),
                ("selected", "nope"),
                ("selected", "id-3"),
                ("selected", "new-abcdef0123"),
            ])),
            ["id-3", "new-abcdef0123"],
        )

    def test_create_app_rejects_a_bad_table_without_connecting(self):
        with self.assertRaises(ValueError):
            ops_artHttp.create_app(1, "articles;drop")
        with self.assertRaises(ValueError):
            ops_artHttp.create_app("fam-1")
        opened = ops_artHttp.create_app("")
        self.assertIsNone(opened.config["FAMILY_ID"])
        self.assertIsNone(ops_artHttp.create_app(None).config["FAMILY_ID"])

    def test_article_editor_title_appends_release_when_set(self):
        with patch.dict(os.environ, {"RELEASE": "3.0"}, clear=False):
            self.assertEqual(
                ops_artHttp.article_editor_title(),
                "FamilyTrees Article Editor 3.0",
            )
        with patch.dict(os.environ, {"RELEASE": "v3.0"}, clear=False):
            self.assertEqual(
                ops_artHttp.article_editor_title(),
                "FamilyTrees Article Editor v3.0",
            )

    def test_article_editor_title_omits_a_blank_release(self):
        removed = {key: value for key, value in os.environ.items() if key != "RELEASE"}
        with patch.dict(os.environ, removed, clear=True):
            self.assertEqual(ops_artHttp.article_editor_title(), "FamilyTrees Article Editor")
        for blank in ("", "   ", "\t"):
            with patch.dict(os.environ, {"RELEASE": blank}, clear=False):
                self.assertEqual(
                    ops_artHttp.article_editor_title(),
                    "FamilyTrees Article Editor",
                )

    def test_login_page_title_and_heading_follow_release(self):
        app = ops_artHttp.create_app(1)
        app.config["TESTING"] = True
        client = app.test_client()
        with patch.dict(os.environ, {"RELEASE": "v3.0"}, clear=False):
            titled = client.get("/login").get_data(as_text=True)
        self.assertIn("<title>Sign in — FamilyTrees Article Editor v3.0</title>", titled)
        self.assertIn("<h1>FamilyTrees Article Editor v3.0</h1>", titled)
        self.assertNotIn("Article editor", titled)
        with patch.dict(os.environ, {"RELEASE": ""}, clear=False):
            blank = client.get("/login").get_data(as_text=True)
        self.assertIn("<title>Sign in — FamilyTrees Article Editor</title>", blank)
        self.assertIn("<h1>FamilyTrees Article Editor</h1>", blank)
        self.assertNotIn("FamilyTrees Article Editor ", blank)
        self.assertNotIn("Article editor", blank)

    def test_public_sitemap_robots_and_login_seo(self):
        app = ops_artHttp.create_app(1)
        app.config["TESTING"] = True
        client = app.test_client()
        env = {
            "ART_HTTP_URL": "https://editor.test/",
            "OPS_SVR": "https://journal.test/",
            "OPS_URL": "https://other.example",
            "FT_SVR": "https://portal.test",
            "RELEASE": "",
        }
        with patch.dict(os.environ, env, clear=False):
            sitemap_response = client.get("/sitemap.xml")
            robots = client.get("/robots.txt")
            login = client.get("/login")
            expected_robots = seo.editor_robots_txt()

        sitemap = sitemap_response.get_data(as_text=True)
        self.assertEqual(sitemap_response.status_code, 200)
        self.assertFalse(sitemap_response.headers.get("Location"))
        self.assertEqual(sitemap_response.content_type, "application/xml; charset=utf-8")
        self.assertEqual(sitemap_response.headers["Content-Type"].lower().count("charset"), 1)
        root = ET.fromstring(sitemap)
        self.assertTrue(root.tag.endswith("urlset"))
        locs = [
            node.text
            for node in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
        ]
        self.assertEqual(locs, ["https://editor.test/login"])
        self.assertEqual(editor_public_url("https://editor.test/"), "https://editor.test")

        robots_body = robots.get_data(as_text=True)
        self.assertEqual(robots.status_code, 200)
        self.assertEqual(robots.content_type, "text/plain; charset=utf-8")
        self.assertEqual(robots.headers["Content-Type"].lower().count("charset"), 1)
        self.assertEqual(robots_body, expected_robots)
        self.assertIn("User-agent: *", robots_body)
        self.assertIn("Allow: /", robots_body)
        self.assertIn("Sitemap: https://editor.test/sitemap.xml", robots_body)
        self.assertNotIn("Disallow", robots_body)

        body = login.get_data(as_text=True)
        self.assertEqual(login.status_code, 200)
        self.assertIn("<title>Sign in — FamilyTrees Article Editor</title>", body)
        self.assertIn("<h1>FamilyTrees Article Editor</h1>", body)
        ld_match = re.search(
            r'<script type="application/ld\+json">(.*?)</script>',
            body,
            re.DOTALL,
        )
        self.assertIsNotNone(ld_match)
        structured = json.loads(ld_match.group(1))
        self.assertEqual(structured["@context"], "https://schema.org")
        self.assertEqual(structured["@type"], "WebApplication")
        self.assertEqual(structured["name"], "FamilyTrees Article Editor")
        self.assertEqual(structured["url"], "https://editor.test/login")
        self.assertEqual(
            structured["description"],
            "Sign in to the FamilyTrees article editor.",
        )
        self.assertIn('href="https://journal.test/privacy"', body)
        self.assertIn('href="https://journal.test/contact"', body)
        self.assertIn(">Privacy</a>", body)
        self.assertIn(">Contact</a>", body)

        with patch.dict(os.environ, {
            "ART_HTTP_URL": "https://editor.test",
            "OPS_SVR": "",
            "OPS_URL": "https://ops.example/",
            "RELEASE": "",
        }, clear=False):
            fallback = client.get("/login").get_data(as_text=True)
        self.assertIn('href="https://ops.example/privacy"', fallback)
        self.assertIn('href="https://ops.example/contact"', fallback)

    def test_docs_describe_how_to_launch_on_8502(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        sample = (ROOT / "template.env.txt").read_text(encoding="utf-8")
        self.assertIn("python ops_artHttp.py --family-id 1", readme)
        self.assertIn("--family-id` is optional", readme)
        self.assertIn("platform admin", readme)
        self.assertIn("family admin", readme)
        self.assertIn("http://127.0.0.1:8502", readme)
        self.assertIn("ART_HTTP_PORT", readme)
        self.assertIn("ART_HTTP_HOST=127.0.0.1", sample)
        self.assertIn("ART_HTTP_PORT=8502", sample)
        self.assertIn("ART_HTTP_URL=https://db.ftrees.app", sample)
        self.assertIn("FT_SVR=https://www.ftrees.app", sample)
        self.assertIn("OPS_SVR=https://owon.ftrees.app", sample)
        self.assertIn("OPS_SVR_HOST=127.0.0.1", sample)
        source = (ROOT / "ops_artHttp.py").read_text(encoding="utf-8")
        self.assertIn('load_dotenv(os.path.join(_ROOT, ".env"))', source)


class ArtHttpDatabaseTests(IsolatedSchema, unittest.TestCase):
    _platform_hash = None

    def setUp(self):
        IsolatedSchema.setUp(self)
        dbm.init_db()
        self.table = dbm.db_tables["articles"]
        self.columns = ops_artHttp.load_columns(self.table)
        self.app = ops_artHttp.create_app(1, self.table)
        self.app.config["WTF_CSRF_ENABLED"] = False
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self._insert_user(
            PLATFORM_EMAIL, PLATFORM_PASSWORD, dbm.User_State["p_admin"], 1,
        )
        logged_in = self._login(self.client, PLATFORM_EMAIL, PLATFORM_PASSWORD)
        self.assertEqual(logged_in.status_code, 302)

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def _insert_user(self, email, password, role, family_id, password_hash=None, salt=None):
        if password_hash is None:
            if (
                password == PLATFORM_PASSWORD
                and ArtHttpDatabaseTests._platform_hash is not None
            ):
                password_hash, salt = ArtHttpDatabaseTests._platform_hash
            else:
                password_hash, salt = au.hash_password(password)
                if password == PLATFORM_PASSWORD:
                    ArtHttpDatabaseTests._platform_hash = (password_hash, salt)
        quoted = dbm.quote_ident(dbm.db_tables["users"])
        with dbm.get_db_connection() as conn:
            row = conn.execute(
                f"""
                INSERT INTO {quoted}
                    (email, password_hash, salt, is_admin, family_id, is_active, l10n)
                VALUES (%s, %s, %s, %s, %s, 1, 'US')
                RETURNING id
                """,
                (email, password_hash, salt, role, family_id),
            ).fetchone()
        return int(row["id"])

    def _login(self, client, email, password):
        return client.post("/login", data={"email": email, "password": password})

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

    def _post(self, action, rows, baseline, pending=None, selected=None, client=None, extra=None):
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
        for item in extra or []:
            data.append(item)
        return (client or self.client).post("/", data=ImmutableMultiDict(data))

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

    def test_select_and_id_stay_visible_when_the_grid_scrolls(self):
        article_id = self._insert(title="Wide row")
        body = self.client.get("/").get_data(as_text=True)
        style = body.split("<style>", 1)[1].split("</style>", 1)[0]
        self.assertIn("overflow-x: auto", style)
        self.assertIn("--freeze-select-width: 5.5rem", style)
        self.assertIn("position: sticky", style)
        self.assertIn("left: 0", style)
        self.assertIn("left: var(--freeze-select-width)", style)
        self.assertIn("z-index: 3", style)
        self.assertIn("z-index: 4", style)
        self.assertIn("background-color: var(--panel)", style)
        self.assertIn("background-color: var(--header)", style)
        self.assertIn("border-right: 1px solid var(--line)", style)
        self.assertIn("box-shadow: 4px 0 6px -4px var(--freeze-edge)", style)
        self.assertIn("pinFrozenColumns", body)
        header = re.search(r"<thead>(.*?)</thead>", body, re.S).group(1)
        heads = re.findall(r"<th([^>]*)>(.*?)</th>", header, re.S)
        self.assertIn("freeze-select", heads[0][0])
        self.assertIn("freeze-id", heads[1][0])
        self.assertEqual(heads[1][1].strip(), "id")
        self.assertNotIn("freeze-", heads[2][0])
        self.assertEqual(heads[2][1].strip(), "title")
        first = re.search(r"<tbody>\s*<tr>(.*?)</tr>", body, re.S).group(1)
        cells = re.findall(r"<td([^>]*)>", first)
        self.assertIn("freeze-select", cells[0])
        self.assertIn("freeze-id", cells[1])
        self.assertNotIn("freeze-", cells[2])
        self.assertIn(f'class="freeze-id">{article_id}<input', first)

    def test_top_panel_stays_visible_while_the_rows_scroll(self):
        self._insert(title="Pinned row")
        body = self.client.get("/").get_data(as_text=True)
        style = body.split("<style>", 1)[1].split("</style>", 1)[0]
        panel_css = style.split(".top-panel {", 1)[1].split("}", 1)[0]
        self.assertIn("position: sticky", panel_css)
        self.assertIn("top: 0", panel_css)
        self.assertIn("z-index: 6", panel_css)
        self.assertIn("background-color: var(--panel)", panel_css)
        self.assertIn("border-bottom: 1px solid var(--line)", panel_css)
        self.assertIn("box-shadow:", panel_css)
        self.assertIn("--top-panel-height: 16rem", style)
        wrap_css = style.split(".grid-wrap {", 1)[1].split("}", 1)[0]
        self.assertIn("overflow-x: auto", wrap_css)
        self.assertIn("overflow-y: auto", wrap_css)
        self.assertIn("z-index: 1", wrap_css)
        self.assertIn("max-height: max(9rem, calc(100vh - var(--top-panel-height)))", wrap_css)
        header_css = style.split("th {", 1)[1].split("}", 1)[0]
        self.assertIn("position: sticky", header_css)
        self.assertIn("top: 0", header_css)
        self.assertNotIn("--top-panel-height", header_css)
        self.assertIn("th.freeze-select,\n        th.freeze-id {\n            top: 0;", style)
        self.assertIn("function pinEditorChrome", body)
        self.assertIn("ResizeObserver", body)
        self.assertIn('addEventListener("resize", pinEditorChrome)', body)
        self.assertIn("pinFrozenColumns", body)
        self.assertLess(body.find('id="logout-form"'), body.find('id="editor-form"'))
        self.assertLess(body.find('id="family-switch"'), body.find('id="editor-form"'))
        self.assertIn('form="logout-form"', body)
        self.assertIn('form="family-switch"', body)
        editor = body.split('id="editor-form"', 1)[1].split("</form>", 1)[0]
        self.assertNotIn("<form", editor)
        self.assertLess(editor.find('value="implicit"'), editor.find('id="save-button"'))
        chrome = body.split('class="top-panel"', 1)[1]
        panel = chrome.split('id="help-dialog"', 1)[0]
        grid = body.split('class="grid-wrap"', 1)[1]
        self.assertNotIn("Edit the cells, check the rows to write, then choose Save Changes.", panel)
        self.assertNotIn("Categories:", panel)
        self.assertNotIn("pending=0", panel)
        self.assertIn("Log out", panel)
        self.assertIn("Save Changes", panel)
        self.assertIn("Add Record", panel)
        self.assertIn(">Delete</button>", panel)
        self.assertIn(">Refresh</button>", panel)
        self.assertLess(panel.find(">Refresh</button>"), panel.find('id="help-button"'))
        self.assertIn('<button type="button" id="help-button">Help</button>', panel)
        self.assertIn("<h1>", panel)
        self.assertNotIn("<table>", panel)
        self.assertIn("<table>", grid)
        dialog_css = style.split(".help-dialog {", 1)[1].split("}", 1)[0]
        self.assertIn("background-color: var(--panel)", dialog_css)
        self.assertIn("max-height: 80vh", dialog_css)
        self.assertIn("overflow: hidden", dialog_css)
        self.assertIn(".help-body {\n            overflow: auto;", style)
        self.assertIn("showModal", body)
        self.assertIn("helpDialog.close", body)
        self.assertIn("event.target === helpDialog", body)
        dialog = body.split('id="help-dialog"', 1)[1].split("</dialog>", 1)[0]
        self.assertIn("<ul>", dialog)
        self.assertIn("<li>Edit the cells, check the rows to write, then choose Save Changes.</li>", dialog)
        self.assertIn("<li>Pressing Enter in a cell does not save.</li>", dialog)
        self.assertIn("<li>Enter in <code>content</code> still starts a new line.</li>", dialog)
        self.assertIn("Add Record stays on this page and checks the new row, so Save Changes inserts it unless you uncheck it.", dialog)
        self.assertIn("<li>Refresh does that reload without writing.</li>", dialog)
        self.assertIn("<code>family_id</code> stays on 1.", dialog)
        self.assertIn("<li>Categories:", dialog)
        self.assertIn("<code>News</code>", dialog)
        self.assertIn("<li><code>is_censored</code>:", dialog)
        self.assertIn("<code>pending=0</code>", dialog)
        self.assertIn("<code>approved=1</code>", dialog)
        self.assertIn("<code>action_taken=2</code>", dialog)
        self.assertIn("<code>rejected=-1</code>", dialog)
        self.assertIn("<code>ignored=-2</code>", dialog)
        self.assertIn("<li>Any integer the column accepts can be saved.</li>", dialog)
        self.assertIn('type="button" class="help-close"', dialog)
        guard = body.split("function blockCellEnter", 1)[1].split("function splitField", 1)[0]
        self.assertIn('el.form.id !== "editor-form"', guard)

    def test_editor_page_title_and_heading_follow_release(self):
        with patch.dict(os.environ, {"RELEASE": "3.0"}, clear=False):
            titled = self.client.get("/").get_data(as_text=True)
        self.assertIn("<title>FamilyTrees Article Editor 3.0</title>", titled)
        self.assertIn("<h1>FamilyTrees Article Editor 3.0</h1>", titled)
        self.assertIn("Articles for family_id 1", titled)
        with patch.dict(os.environ, {"RELEASE": ""}, clear=False):
            blank = self.client.get("/").get_data(as_text=True)
        self.assertIn("<title>FamilyTrees Article Editor</title>", blank)
        self.assertIn("<h1>FamilyTrees Article Editor</h1>", blank)
        self.assertNotIn("FamilyTrees Article Editor ", blank)
        self.assertIn("Articles for family_id 1", blank)

    def test_missing_table_and_missing_family_column(self):
        missing = ops_artHttp.create_app(1, "not_articles")
        missing.config["WTF_CSRF_ENABLED"] = False
        missing_client = missing.test_client()
        self._login(missing_client, PLATFORM_EMAIL, PLATFORM_PASSWORD)
        response = missing_client.get("/")
        self.assertEqual(response.status_code, 500)
        self.assertIn(
            "not_articles is missing. Start the app once so init_db() creates it.",
            response.get_data(as_text=True),
        )
        with dbm.get_db_connection() as conn:
            conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
        bare = ops_artHttp.create_app(1, "notes")
        bare.config["WTF_CSRF_ENABLED"] = False
        bare_client = bare.test_client()
        self._login(bare_client, PLATFORM_EMAIL, PLATFORM_PASSWORD)
        refused = bare_client.get("/")
        self.assertEqual(refused.status_code, 400)
        self.assertIn("notes has no family_id column.", refused.get_data(as_text=True))

    def test_csrf_blocks_a_post_without_a_token(self):
        protected = ops_artHttp.create_app(1, self.table)
        client = protected.test_client()
        anonymous = client.post("/", data={"action": "save"})
        self.assertEqual(anonymous.status_code, 401)
        self.assertIn(ops_artHttp.AUTH_REQUIRED, anonymous.get_data(as_text=True))
        page = client.get("/login")
        token = re.search(
            r'name="csrf_token" value="([^"]+)"',
            page.get_data(as_text=True),
        ).group(1)
        logged_in = client.post("/login", data={
            "email": PLATFORM_EMAIL,
            "password": PLATFORM_PASSWORD,
            "csrf_token": token,
        })
        self.assertEqual(logged_in.status_code, 302)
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
        saved = self._post("save", [first, second], [], selected=[first["_key"], second["_key"]])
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
        response = self._post("save", [edited], baseline, selected=[edited["_key"]])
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

    def test_enter_in_a_cell_does_not_save(self):
        article_id = self._insert(title="Stay")
        page = self.client.get("/")
        body = page.get_data(as_text=True)
        form = body.split('id="editor-form"', 1)[1].split("</form>", 1)[0]
        self.assertLess(form.find('value="implicit"'), form.find('id="save-button"'))
        self.assertIn("function blockCellEnter", body)
        self.assertIn('el.tagName !== "INPUT"', body)
        self.assertIn('addEventListener("keydown", blockCellEnter)', body)
        self.assertIn('addEventListener("keypress", blockCellEnter)', body)
        guard = body.split("function blockCellEnter", 1)[1].split("function splitField", 1)[0]
        self.assertNotIn("TEXTAREA", guard)
        self.assertIn("preventDefault", guard)
        anon = self.app.test_client()
        login = anon.get("/login").get_data(as_text=True)
        self.assertNotIn("blockCellEnter", login)
        self.assertNotIn('value="implicit"', login)
        self.assertIn('<button type="submit">Sign in</button>', login)
        self.assertIn('name="password"', login)

        loaded = self._rows(1)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        edited = dict(loaded[0], title="Typed on Enter")
        implicit = self._post("implicit", [edited], baseline, selected=[edited["_key"]])
        implicit_body = implicit.get_data(as_text=True)
        self.assertEqual(implicit.status_code, 200)
        self.assertIn(ops_artHttp.ENTER_DOES_NOT_SAVE, implicit_body)
        self.assertIn('value="Typed on Enter"', implicit_body)
        self.assertEqual(self._rows(1)[0]["title"], "Stay")
        self.assertEqual(self._rows(1)[0]["id"], str(article_id))
        self.assertEqual(self._rows(1)[0]["updated_at"], "2020-01-02 03:04:05")

        missing = self._post("", [edited], baseline, selected=[edited["_key"]])
        self.assertEqual(missing.status_code, 400)
        self.assertIn("Unknown action", missing.get_data(as_text=True))
        self.assertEqual(self._rows(1)[0]["title"], "Stay")

        both = self._post(
            "implicit",
            [dict(loaded[0], title="Saved explicitly")],
            baseline,
            selected=[loaded[0]["_key"]],
            extra=[("action", "save")],
        )
        self.assertEqual(both.status_code, 302)
        self.assertEqual(self._rows(1)[0]["title"], "Saved explicitly")

    def test_save_writes_only_checked_rows(self):
        first = self._insert(title="Alpha", content="alpha body")
        second = self._insert(title="Beta", content="beta body")
        loaded = self._rows(1)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        edited = []
        for row, title in zip(loaded, ("Alpha saved", "Beta typed")):
            edited.append(dict(
                row,
                title=title,
                content=row["content"] + "!",
                is_censored="1",
            ))
        response = self._post("save", edited, baseline, selected=[edited[0]["_key"]])
        self.assertEqual(response.status_code, 302)
        follow = self.client.get("/").get_data(as_text=True)
        self.assertIn("Saved changes for family_id 1.", follow)
        self.assertIn(ops_artHttp.UNCHECKED_LEFT, follow)
        stored = {row["id"]: row for row in self._rows(1)}
        self.assertEqual(stored[str(first)]["title"], "Alpha saved")
        self.assertEqual(stored[str(first)]["content"], "alpha body!")
        self.assertEqual(stored[str(first)]["is_censored"], "1")
        self.assertNotEqual(stored[str(first)]["updated_at"], "2020-01-02 03:04:05")
        self.assertEqual(stored[str(second)]["title"], "Beta")
        self.assertEqual(stored[str(second)]["content"], "beta body")
        self.assertEqual(stored[str(second)]["is_censored"], "0")
        self.assertEqual(stored[str(second)]["updated_at"], "2020-01-02 03:04:05")
        self.assertIn('value="Alpha saved"', follow)
        self.assertIn('value="Beta"', follow)
        self.assertNotIn('value="Beta typed"', follow)

    def test_save_with_nothing_selected_writes_nothing(self):
        self._insert(title="Visible")
        loaded = self._rows(1)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        edited = dict(loaded[0], title="Not selected", content="still local")
        response = self._post("save", [edited], baseline)
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(ops_artHttp.NO_SELECTED_CHANGES, body)
        self.assertIn('value="Not selected"', body)
        self.assertIn("still local", body)
        self.assertNotIn(f'name="selected" value="{edited["_key"]}" checked', body)
        self.assertEqual(self._rows(1)[0]["title"], "Visible")
        self.assertEqual(self._rows(1)[0]["content"], "body")
        self.assertEqual(self._rows(1)[0]["updated_at"], "2020-01-02 03:04:05")

        empty = self._post("save", [], [])
        self.assertEqual(empty.status_code, 200)
        self.assertIn(ops_artHttp.NO_CHANGES, empty.get_data(as_text=True))
        self.assertEqual(self._rows(1)[0]["title"], "Visible")

    def test_checking_an_unchanged_row_does_not_save_other_edits(self):
        self._insert(title="Alpha")
        self._insert(title="Beta")
        loaded = self._rows(1)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        rows = [dict(loaded[0]), dict(loaded[1], title="Beta typed")]
        response = self._post("save", rows, baseline, selected=[loaded[0]["_key"]])
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(ops_artHttp.NO_SELECTED_CHANGES, body)
        self.assertIn('value="Beta typed"', body)
        self.assertIn(f'name="selected" value="{loaded[0]["_key"]}" checked', body)
        self.assertEqual([row["title"] for row in self._rows(1)], ["Alpha", "Beta"])
        self.assertEqual(self._rows(1)[1]["updated_at"], "2020-01-02 03:04:05")

    def test_add_checks_the_new_row_and_an_unchecked_new_row_is_not_inserted(self):
        self._insert(title="Visible")
        loaded = self._rows(1)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        added = self._post("add", loaded, baseline, selected=[loaded[0]["_key"]])
        body = added.get_data(as_text=True)
        self.assertEqual(added.status_code, 200)
        self.assertEqual(self._rows(1)[0]["title"], "Visible")
        self.assertIn(f'name="selected" value="{loaded[0]["_key"]}" checked', body)
        new_keys = [
            key for key in re.findall(r'name="row_key" value="([^"]+)"', body)
            if key.startswith("new-")
        ]
        self.assertEqual(len(new_keys), 1)
        new_key = new_keys[0]
        self.assertIn(f'name="selected" value="{new_key}" checked', body)

        draft = {"_key": new_key, "id": "", "content": "draft body"}
        for column in self.columns:
            name = column["name"]
            if name in ("id", "content"):
                continue
            match = re.search(
                rf'name="{re.escape(name)}-{re.escape(new_key)}" value="([^"]*)"',
                body,
            )
            draft[name] = match.group(1)
        draft["title"] = "Draft only"
        held = self._post("save", [loaded[0], draft], baseline, selected=[])
        self.assertEqual(held.status_code, 200)
        self.assertIn(ops_artHttp.NO_SELECTED_CHANGES, held.get_data(as_text=True))
        self.assertIn('value="Draft only"', held.get_data(as_text=True))
        self.assertEqual([row["title"] for row in self._rows(1)], ["Visible"])

        saved = self._post("save", [loaded[0], draft], baseline, selected=[new_key])
        self.assertEqual(saved.status_code, 302)
        stored = self._rows(1)
        self.assertEqual([row["title"] for row in stored], ["Visible", "Draft only"])
        self.assertEqual(stored[1]["content"], "draft body")
        self.assertEqual(stored[0]["updated_at"], "2020-01-02 03:04:05")

    def test_staged_delete_commits_on_save_while_unchecked_edits_stay(self):
        gone = self._insert(title="Gone soon")
        stay = self._insert(title="Keep title")
        loaded = self._rows(1)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        removed = self._post("delete", loaded, baseline, selected=[loaded[0]["_key"]])
        self.assertEqual(removed.status_code, 200)
        self.assertIn("1 row(s) will be deleted when you save.", removed.get_data(as_text=True))
        self.assertEqual(self._rows(1)[0]["title"], "Gone soon")
        remaining = dict(loaded[1], title="Should not stick")
        saved = self._post("save", [remaining], baseline, pending=[str(gone)])
        self.assertEqual(saved.status_code, 302)
        stored = self._rows(1)
        self.assertEqual([row["id"] for row in stored], [str(stay)])
        self.assertEqual(stored[0]["title"], "Keep title")
        self.assertEqual(stored[0]["updated_at"], "2020-01-02 03:04:05")
        follow = self.client.get("/").get_data(as_text=True)
        self.assertIn(ops_artHttp.UNCHECKED_LEFT, follow)
        self.assertNotIn("Gone soon", follow)

    def test_invalid_unchecked_row_does_not_block_a_checked_save(self):
        keep = self._insert(title="Keep")
        change = self._insert(title="Change")
        loaded = self._rows(1)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        rows = []
        change_key = None
        for row in loaded:
            if row["id"] == str(keep):
                rows.append(dict(row, title="Bad edit", is_censored="nope"))
            else:
                change_key = row["_key"]
                rows.append(dict(row, title="Changed"))
        response = self._post("save", rows, baseline, selected=[change_key])
        self.assertEqual(response.status_code, 302)
        stored = {row["id"]: row for row in self._rows(1)}
        self.assertEqual(stored[str(keep)]["title"], "Keep")
        self.assertEqual(stored[str(keep)]["is_censored"], "0")
        self.assertEqual(stored[str(keep)]["updated_at"], "2020-01-02 03:04:05")
        self.assertEqual(stored[str(change)]["title"], "Changed")

    def test_invalid_integer_keeps_the_form_and_does_not_write(self):
        self._insert(title="Keep title")
        loaded = self._rows(1)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        edited = dict(loaded[0], title="Typed but not stored", is_censored="nope")
        response = self._post("save", [edited], baseline, selected=[edited["_key"]])
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn("is_censored must be an integer", body)
        self.assertIn('value="Typed but not stored"', body)
        self.assertIn(f'name="selected" value="{edited["_key"]}" checked', body)
        self.assertEqual(self._rows(1)[0]["title"], "Keep title")
        self.assertEqual(self._rows(1)[0]["updated_at"], "2020-01-02 03:04:05")

    def test_other_family_rows_cannot_be_updated_or_deleted(self):
        self._insert(family_id=1, title="Mine")
        other = self._insert(family_id=2, title="Secret other")
        foreign = self._rows(2)
        foreign[0]["title"] = "Stolen"
        rejected = self._post("save", foreign, [], selected=[foreign[0]["_key"]])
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
        response = self._post(
            "save", [new_row], baseline, pending=[str(article_id)], selected=[new_row["_key"]],
        )
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn("Save Error:", body)
        self.assertIn("art http forced failure", body)
        self.assertIn('value="Should not land"', body)
        stored = self._rows(1)
        self.assertEqual([row["title"] for row in stored], ["Keep me"])
        self.assertEqual(stored[0]["id"], str(article_id))

    def test_editor_requires_an_admin_login(self):
        anon = self.app.test_client()
        home = anon.get("/")
        self.assertEqual(home.status_code, 302)
        self.assertIn("/login", home.headers["Location"])
        self._insert(title="Stay")
        for action in ("save", "refresh", "add", "delete"):
            response = anon.post("/", data={"action": action, "title-id-1": "Stolen"})
            self.assertEqual(response.status_code, 401)
            self.assertIn(ops_artHttp.AUTH_REQUIRED, response.get_data(as_text=True))
        self.assertEqual(self._rows(1)[0]["title"], "Stay")
        login = anon.get("/login")
        self.assertEqual(login.status_code, 200)
        self.assertIn("platform admin or family admin", login.get_data(as_text=True))

    def test_login_rejects_members_and_bad_passwords_the_same_way(self):
        self._insert_user("member@example.com", "member-secret", dbm.User_State["f_member"], 1)
        client = self.app.test_client()
        empty = client.post("/login", data={"email": "member@example.com", "password": ""})
        self.assertIn(ops_artHttp.LOGIN_REQUIRED, empty.get_data(as_text=True))
        self.assertEqual(au.auth_attempt_count("member@example.com", "login"), 0)
        wrong = client.post("/login", data={"email": "member@example.com", "password": "nope"})
        member = client.post("/login", data={"email": "member@example.com", "password": "member-secret"})
        unknown = client.post("/login", data={"email": "nobody@example.com", "password": "member-secret"})
        for response in (wrong, member, unknown):
            self.assertEqual(response.status_code, 200)
            self.assertIn(ops_artHttp.LOGIN_DENIED, response.get_data(as_text=True))
        self.assertEqual(client.get("/").status_code, 302)
        self.assertGreaterEqual(au.auth_attempt_count("member@example.com", "login"), 1)
        mixed = client.post("/login", data={
            "email": "Platform@Example.com",
            "password": PLATFORM_PASSWORD,
        })
        self.assertEqual(mixed.status_code, 302)
        page = client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("platform admin", page.get_data(as_text=True))

    def test_logout_ends_the_session(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        logged_out = self.client.post("/logout")
        self.assertEqual(logged_out.status_code, 302)
        self.assertIn("/login", logged_out.headers["Location"])
        self.assertEqual(self.client.get("/").status_code, 302)
        self._insert(title="Stay")
        self.assertEqual(self.client.post("/", data={"action": "delete"}).status_code, 401)
        self.assertEqual(self._rows(1)[0]["title"], "Stay")

    def _activity_lines(self):
        month = datetime.now().strftime("%m")
        path = Path("data") / f"{month}.log"
        if not path.exists():
            return []
        return path.read_text(encoding="utf-8").splitlines()

    def test_admin_login_and_logout_log_the_editor_url(self):
        previous = os.getcwd()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(lambda: os.chdir(previous))
        os.chdir(tmp.name)
        editor = "https://editor.test"
        with patch.dict(os.environ, {"ART_HTTP_URL": editor}, clear=False):
            client = self.app.test_client()
            logged_in = self._login(client, PLATFORM_EMAIL, PLATFORM_PASSWORD)
            self.assertEqual(logged_in.status_code, 302)
            login_lines = [
                fu.parse_activity_log_line(line) for line in self._activity_lines()
            ]
            self.assertEqual(len(login_lines), 1)
            self.assertEqual(login_lines[0]["user_id"], PLATFORM_EMAIL)
            self.assertEqual(login_lines[0]["action"], "login")
            self.assertEqual(login_lines[0]["caller"], editor)
            self.assertEqual(editor_public_url(), editor)
            logged_out = client.post("/logout")
            self.assertEqual(logged_out.status_code, 302)
            self.assertIn("/login", logged_out.headers["Location"])
            lines = [fu.parse_activity_log_line(line) for line in self._activity_lines()]
            self.assertEqual(len(lines), 2)
            self.assertEqual(lines[1]["user_id"], PLATFORM_EMAIL)
            self.assertEqual(lines[1]["action"], "logout")
            self.assertEqual(lines[1]["caller"], editor)

    def test_failed_editor_login_does_not_log_activity(self):
        previous = os.getcwd()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(lambda: os.chdir(previous))
        os.chdir(tmp.name)
        client = self.app.test_client()
        denied = client.post("/login", data={"email": PLATFORM_EMAIL, "password": "nope"})
        self.assertEqual(denied.status_code, 200)
        self.assertEqual(self._activity_lines(), [])

    def test_logout_without_a_session_still_redirects(self):
        previous = os.getcwd()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(lambda: os.chdir(previous))
        os.chdir(tmp.name)
        client = self.app.test_client()
        logged_out = client.post("/logout")
        self.assertEqual(logged_out.status_code, 302)
        self.assertIn("/login", logged_out.headers["Location"])
        self.assertEqual(self._activity_lines(), [])

    def test_logout_logs_email_from_a_partial_session(self):
        previous = os.getcwd()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(lambda: os.chdir(previous))
        os.chdir(tmp.name)
        editor = "https://editor.test"
        client = self.app.test_client()
        with client.session_transaction() as stored:
            stored["art_user"] = {"email": PLATFORM_EMAIL}
        with patch.dict(os.environ, {"ART_HTTP_URL": editor}, clear=False):
            logged_out = client.post("/logout")
        self.assertEqual(logged_out.status_code, 302)
        self.assertIn("/login", logged_out.headers["Location"])
        lines = [fu.parse_activity_log_line(line) for line in self._activity_lines()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["user_id"], PLATFORM_EMAIL)
        self.assertEqual(lines[0]["action"], "logout")
        self.assertEqual(lines[0]["caller"], editor)

    def test_rate_limit_uses_the_shared_login_window(self):
        email = "limited@example.com"
        self._insert_user(email, "limited-secret", dbm.User_State["p_admin"], 1)
        for _attempt in range(5):
            au.record_auth_attempt(email, "login")
        client = self.app.test_client()
        response = self._login(client, email, "limited-secret")
        self.assertIn(ops_artHttp.LOGIN_LIMITED, response.get_data(as_text=True))
        self.assertEqual(client.get("/").status_code, 302)

    def test_legacy_hash_is_rehashed_on_editor_login(self):
        email = "legacy-editor@example.com"
        password = "legacy-editor-secret"
        salt = "c" * 32
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"),
            au.LEGACY_PBKDF2_ITERATIONS,
        ).hex()
        self._insert_user(
            email, password, dbm.User_State["f_admin"], 4,
            password_hash=digest, salt=salt,
        )
        client = self.app.test_client()
        response = self._login(client, email, password)
        self.assertEqual(response.status_code, 302)
        with dbm.get_db_connection() as conn:
            row = conn.execute(
                f"SELECT password_hash, salt FROM {dbm.quote_ident(dbm.db_tables['users'])} "
                "WHERE email = %s",
                (email,),
            ).fetchone()
        self.assertTrue(row["password_hash"].startswith("pbkdf2_sha256$600000$"))
        self.assertNotEqual(row["salt"], salt)

    def test_platform_admin_can_switch_and_edit_another_family(self):
        self._insert(family_id=1, title="Mine")
        other = self._insert(family_id=2, title="Second family")
        opened = self.client.get("/?editor_family=2")
        body = opened.get_data(as_text=True)
        self.assertEqual(opened.status_code, 200)
        self.assertIn("Articles for family_id 2", body)
        self.assertIn('value="Second family"', body)
        self.assertNotIn('value="Mine"', body)
        self.assertIn("Open family", body)
        loaded = self._rows(2)
        baseline = ops_artHttp.baseline_from_rows(loaded, self.columns)
        edited = dict(loaded[0], title="Second edited", family_id="99")
        saved = self._post("save", [edited], baseline, selected=[edited["_key"]])
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(self._rows(2)[0]["title"], "Second edited")
        self.assertEqual(self._rows(2)[0]["family_id"], "2")
        self.assertEqual(self._rows(2)[0]["id"], str(other))
        self.assertEqual(self._rows(1)[0]["title"], "Mine")
        self.assertEqual(self._rows(99), [])
        added = ops_artHttp.build_new_row(self.columns, 1, stamp="2024-05-06 07:08:09")
        added["title"] = "Born in family 2"
        added["family_id"] = "1"
        created = self._post(
            "save", [added], [], extra=[("editor_family", "2")], selected=[added["_key"]],
        )
        self.assertEqual(created.status_code, 302)
        titles = [row["title"] for row in self._rows(2)]
        self.assertIn("Born in family 2", titles)
        self.assertEqual(self._rows(1)[0]["title"], "Mine")
        self.assertEqual(len(self._rows(1)), 1)
        invalid = self.client.get("/?editor_family=nope")
        self.assertEqual(invalid.status_code, 400)
        self.assertIn(ops_artHttp.FAMILY_INTEGER, invalid.get_data(as_text=True))
        self.assertIn("Articles for family_id 2", invalid.get_data(as_text=True))
        self.assertEqual(self._rows(2)[0]["title"], "Second edited")

    def test_platform_admin_without_a_default_must_choose_a_family(self):
        chooser = ops_artHttp.create_app(None, self.table)
        chooser.config["WTF_CSRF_ENABLED"] = False
        client = chooser.test_client()
        self._login(client, PLATFORM_EMAIL, PLATFORM_PASSWORD)
        page = client.get("/")
        body = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertIn(ops_artHttp.CHOOSE_FAMILY, body)
        self.assertNotIn("Articles for family_id", body)
        self._insert(family_id=1, title="Hidden until chosen")
        self.assertIn(ops_artHttp.CHOOSE_FAMILY, client.post("/", data={"action": "save"}).get_data(as_text=True))
        self.assertEqual(self._rows(1)[0]["title"], "Hidden until chosen")
        opened = client.get("/?editor_family=1")
        self.assertIn('value="Hidden until chosen"', opened.get_data(as_text=True))

    def test_family_admin_cannot_read_or_write_another_family(self):
        self._insert_user("lead@example.com", "family-secret", dbm.User_State["f_admin"], 3)
        self._insert(family_id=3, title="Lead article")
        self._insert(family_id=1, title="Other family")
        other = self._insert(family_id=2, title="Secret other")
        client = self.app.test_client()
        self.assertEqual(self._login(client, "lead@example.com", "family-secret").status_code, 302)
        page = client.get("/?editor_family=1")
        body = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Articles for family_id 3", body)
        self.assertIn("family admin", body)
        self.assertNotIn("Open family", body)
        self.assertIn('value="Lead article"', body)
        self.assertNotIn('value="Other family"', body)
        self.assertNotIn('value="Secret other"', body)
        foreign = self._rows(2)
        foreign[0]["title"] = "Stolen"
        rejected = self._post(
            "save", foreign, [], client=client, extra=[("editor_family", "2")],
            selected=[foreign[0]["_key"]],
        )
        self.assertEqual(rejected.status_code, 400)
        self.assertIn(f"Article {other} belongs to family 2, not 3.", rejected.get_data(as_text=True))
        self.assertEqual(self._rows(2)[0]["title"], "Secret other")
        planted = ops_artHttp.build_new_row(self.columns, 2, stamp="2024-05-06 07:08:09")
        planted["title"] = "Should stay in family 3"
        planted["family_id"] = "2"
        saved = self._post(
            "save", [planted], [], client=client,
            extra=[("editor_family", "1"), ("family_id", "1")],
            selected=[planted["_key"]],
        )
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(self._rows(1)[0]["title"], "Other family")
        self.assertEqual(len(self._rows(1)), 1)
        self.assertEqual(self._rows(2)[0]["title"], "Secret other")
        stored = self._rows(3)
        self.assertIn("Should stay in family 3", [row["title"] for row in stored])
        self.assertTrue(all(row["family_id"] == "3" for row in stored))
        with client.session_transaction() as sess:
            sess["art_user"]["family_id"] = 1
            sess["art_user"]["role"] = dbm.User_State["p_admin"]
            sess["editor_family"] = 1
        forged = client.get("/?editor_family=2")
        forged_body = forged.get_data(as_text=True)
        self.assertIn("Articles for family_id 3", forged_body)
        self.assertIn("family admin", forged_body)
        self.assertNotIn("platform admin", forged_body)
        self.assertNotIn('value="Secret other"', forged_body)
        with dbm.get_db_connection() as conn:
            conn.execute(
                f"UPDATE {dbm.quote_ident(dbm.db_tables['users'])} SET is_admin = %s WHERE email = %s",
                (dbm.User_State["f_member"], "lead@example.com"),
            )
        self.assertEqual(client.get("/").status_code, 302)
        self.assertEqual(client.post("/", data={"action": "save"}).status_code, 401)

    def test_family_admin_without_a_family_sees_nothing(self):
        self._insert_user("homeless@example.com", "homeless-secret", dbm.User_State["f_admin"], None)
        self._insert(family_id=1, title="Not theirs")
        client = self.app.test_client()
        self._login(client, "homeless@example.com", "homeless-secret")
        page = client.get("/?editor_family=1")
        self.assertEqual(page.status_code, 403)
        self.assertIn(ops_artHttp.NO_FAMILY, page.get_data(as_text=True))
        self.assertNotIn('value="Not theirs"', page.get_data(as_text=True))
        posted = client.post("/", data={"action": "save", "editor_family": "1"})
        self.assertEqual(posted.status_code, 403)
        self.assertEqual(self._rows(1)[0]["title"], "Not theirs")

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
