"""CSP Report-Only and Permissions-Policy on the journal and the article editor."""
import os
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("FAMILY_ID", "1")
os.environ.setdefault("FLASK_SECRET_KEY", "security-header-test")
os.environ.setdefault("LOGGING", "ERROR")
os.environ.setdefault("L10N", "US")

import db_utils as dbm
import ops_artHttp
import ops_svr
import seo
from tests.db_harness import IsolatedSchema

JOURNAL = "https://journal.test"
EDITOR = "https://editor.test"

_CSP_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
_PP_ITEM = re.compile(r"^([a-z0-9-]+)=\((.*)\)$")
_REQUIRED_CSP = (
    "default-src",
    "script-src",
    "style-src",
    "img-src",
    "object-src",
    "base-uri",
    "form-action",
    "frame-ancestors",
)
_REQUIRED_PERMISSIONS = (
    "camera",
    "microphone",
    "geolocation",
    "payment",
    "usb",
)
_YOUTUBE_FEATURES = (
    "fullscreen",
    "autoplay",
    "encrypted-media",
    "picture-in-picture",
    "accelerometer",
    "gyroscope",
)


class _Request:
    def __init__(self, secure=False, headers=None):
        self.is_secure = secure
        self.headers = headers or {}


class _HeaderMap(dict):
    """Minimal stand-in for a response header mapping."""


class _Response:
    def __init__(self):
        self.headers = _HeaderMap()


def parse_csp(value):
    """Return directive name -> source list. Raise if the policy is malformed."""
    if not isinstance(value, str) or not value.strip():
        raise AssertionError("CSP is empty")
    if "\n" in value or "\r" in value:
        raise AssertionError("CSP must be a single header line")
    directives = {}
    for raw in value.split(";"):
        part = raw.strip()
        if not part:
            continue
        tokens = part.split()
        name = tokens[0]
        if not _CSP_NAME.match(name):
            raise AssertionError(f"bad CSP directive name {name!r}")
        if name in directives:
            raise AssertionError(f"duplicate CSP directive {name}")
        directives[name] = tokens[1:]
    if not directives:
        raise AssertionError("CSP has no directives")
    return directives


def parse_permissions_policy(value):
    """Return feature name -> allowlist text. Raise if the header is malformed."""
    if not isinstance(value, str) or not value.strip():
        raise AssertionError("Permissions-Policy is empty")
    if "\n" in value or "\r" in value:
        raise AssertionError("Permissions-Policy must be a single header line")
    features = {}
    for raw in value.split(","):
        part = raw.strip()
        if not part:
            raise AssertionError("Permissions-Policy has an empty item")
        match = _PP_ITEM.match(part)
        if not match:
            raise AssertionError(f"bad Permissions-Policy item {part!r}")
        name, allow = match.group(1), match.group(2).strip()
        if name in features:
            raise AssertionError(f"duplicate Permissions-Policy feature {name}")
        features[name] = allow
    return features


def assert_existing_headers(test, response):
    test.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
    test.assertEqual(response.headers["Referrer-Policy"], "strict-origin-when-cross-origin")
    test.assertEqual(response.headers["X-Frame-Options"], "SAMEORIGIN")
    test.assertNotIn("X-Robots-Tag", response.headers)
    test.assertNotIn("Content-Security-Policy", response.headers)


class SecurityHeaderHelperTests(unittest.TestCase):
    def test_journal_and_editor_policies_are_well_formed_and_distinct(self):
        journal = parse_csp(seo.JOURNAL_CSP_REPORT_ONLY)
        editor = parse_csp(seo.EDITOR_CSP_REPORT_ONLY)
        for name in _REQUIRED_CSP:
            self.assertIn(name, journal)
            self.assertIn(name, editor)
        self.assertEqual(journal["default-src"], ["'self'"])
        self.assertEqual(editor["default-src"], ["'self'"])
        self.assertIn("'unsafe-inline'", journal["script-src"])
        self.assertIn("'unsafe-inline'", journal["style-src"])
        self.assertIn("https://code.jquery.com", journal["script-src"])
        self.assertIn("https://cdnjs.cloudflare.com", journal["script-src"])
        self.assertIn("https://maxcdn.bootstrapcdn.com", journal["script-src"])
        self.assertIn("https://maxcdn.bootstrapcdn.com", journal["style-src"])
        self.assertIn("https://fonts.googleapis.com", journal["style-src"])
        self.assertIn("https://fonts.gstatic.com", journal["font-src"])
        self.assertIn("https:", journal["img-src"])
        self.assertIn("http:", journal["img-src"])
        self.assertIn("data:", journal["img-src"])
        self.assertIn("https:", journal["frame-src"])
        self.assertEqual(journal["object-src"], ["'none'"])
        self.assertEqual(editor["object-src"], ["'none'"])
        self.assertNotIn("https://code.jquery.com", editor["script-src"])
        self.assertNotIn("https://maxcdn.bootstrapcdn.com", editor["style-src"])
        self.assertNotIn("https://fonts.googleapis.com", editor["style-src"])
        self.assertNotEqual(seo.JOURNAL_CSP_REPORT_ONLY, seo.EDITOR_CSP_REPORT_ONLY)

        features = parse_permissions_policy(seo.PERMISSIONS_POLICY)
        for name in _REQUIRED_PERMISSIONS:
            self.assertEqual(features[name], "")
        for name in _YOUTUBE_FEATURES:
            self.assertNotIn(name, features)

    def test_helper_sets_report_only_csp_for_each_site(self):
        journal = seo.apply_public_security_headers(_Response(), _Request(), site="journal")
        editor = seo.apply_public_security_headers(_Response(), _Request(), site="editor")
        self.assertEqual(
            journal.headers["Content-Security-Policy-Report-Only"],
            seo.JOURNAL_CSP_REPORT_ONLY,
        )
        self.assertEqual(
            editor.headers["Content-Security-Policy-Report-Only"],
            seo.EDITOR_CSP_REPORT_ONLY,
        )
        self.assertEqual(journal.headers["Permissions-Policy"], seo.PERMISSIONS_POLICY)
        self.assertEqual(editor.headers["Permissions-Policy"], seo.PERMISSIONS_POLICY)
        self.assertNotIn("Content-Security-Policy", journal.headers)
        self.assertNotIn("Content-Security-Policy", editor.headers)
        with self.assertRaises(ValueError):
            seo.apply_public_security_headers(_Response(), _Request(), site="portal")


class JournalSecurityHeaderTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        IsolatedSchema.setUp(self)
        self._family = ops_svr.app.config.get("FAMILY_ID")
        dbm.init_db()
        ops_svr.app.config["FAMILY_ID"] = 1
        ops_svr.app.config["TESTING"] = True
        self._env = patch.dict(
            os.environ,
            {"OPS_SVR": JOURNAL, "OPS_URL": JOURNAL},
            clear=False,
        )
        self._env.start()
        ops_svr.init_globals()
        self.client = ops_svr.app.test_client()

    def tearDown(self):
        self._env.stop()
        ops_svr.app.config["FAMILY_ID"] = self._family
        IsolatedSchema.tearDown(self)

    def _assert_journal_headers(self, response):
        assert_existing_headers(self, response)
        csp = response.headers["Content-Security-Policy-Report-Only"]
        self.assertEqual(csp, seo.JOURNAL_CSP_REPORT_ONLY)
        parse_csp(csp)
        policy = response.headers["Permissions-Policy"]
        self.assertEqual(policy, seo.PERMISSIONS_POLICY)
        parse_permissions_policy(policy)

    def test_html_robots_sitemap_static_and_missing_keep_headers(self):
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self._assert_journal_headers(home)
        self.assertNotIn("Strict-Transport-Security", home.headers)

        robots = self.client.get("/robots.txt")
        self.assertEqual(robots.status_code, 200)
        self.assertEqual(robots.content_type, "text/plain; charset=utf-8")
        self._assert_journal_headers(robots)

        sitemap = self.client.get("/sitemap.xml")
        self.assertEqual(sitemap.status_code, 200)
        self.assertEqual(sitemap.content_type, "application/xml; charset=utf-8")
        self._assert_journal_headers(sitemap)

        css = self.client.get("/static/main.css")
        self.assertEqual(css.status_code, 200)
        self._assert_journal_headers(css)
        css.close()

        icon = self.client.get("/favicon.ico")
        self.assertEqual(icon.status_code, 200)
        self._assert_journal_headers(icon)
        icon.close()

        missing = self.client.get("/no-such-page")
        self.assertEqual(missing.status_code, 404)
        self._assert_journal_headers(missing)

        feedback = self.client.get("/feedback")
        self.assertEqual(feedback.status_code, 200)
        self._assert_journal_headers(feedback)

        secure = self.client.get("/", headers={"X-Forwarded-Proto": "https"})
        self._assert_journal_headers(secure)
        self.assertEqual(secure.headers["Strict-Transport-Security"], seo.HSTS_VALUE)

    def test_https_redirect_keeps_headers_and_location(self):
        with patch.dict(os.environ, {"OPS_SVR": "https://owon.ftrees.app"}, clear=False):
            response = self.client.get(
                "/robots.txt?x=1",
                base_url="http://owon.ftrees.app",
                headers={"X-Forwarded-Proto": "http"},
            )
        self.assertEqual(response.status_code, 301)
        self.assertEqual(
            response.headers["Location"],
            "https://owon.ftrees.app/robots.txt?x=1",
        )
        self._assert_journal_headers(response)


class EditorSecurityHeaderTests(unittest.TestCase):
    def setUp(self):
        self.app = ops_artHttp.create_app(1)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self._env = patch.dict(
            os.environ,
            {"ART_HTTP_URL": EDITOR, "OPS_SVR": JOURNAL},
            clear=False,
        )
        self._env.start()

    def tearDown(self):
        self._env.stop()

    def _assert_editor_headers(self, response):
        assert_existing_headers(self, response)
        csp = response.headers["Content-Security-Policy-Report-Only"]
        self.assertEqual(csp, seo.EDITOR_CSP_REPORT_ONLY)
        parse_csp(csp)
        policy = response.headers["Permissions-Policy"]
        self.assertEqual(policy, seo.PERMISSIONS_POLICY)
        parse_permissions_policy(policy)

    def test_login_robots_sitemap_static_and_missing_keep_headers(self):
        login = self.client.get("/login")
        self.assertEqual(login.status_code, 200)
        self._assert_editor_headers(login)
        self.assertNotIn("Strict-Transport-Security", login.headers)

        robots = self.client.get("/robots.txt")
        self.assertEqual(robots.status_code, 200)
        self._assert_editor_headers(robots)

        sitemap = self.client.get("/sitemap.xml")
        self.assertEqual(sitemap.status_code, 200)
        self._assert_editor_headers(sitemap)

        icon = self.client.get("/favicon.ico")
        self.assertEqual(icon.status_code, 200)
        self._assert_editor_headers(icon)
        icon.close()

        cover = self.client.get("/static/og-cover.png")
        self.assertEqual(cover.status_code, 200)
        self._assert_editor_headers(cover)
        cover.close()

        missing = self.client.get("/no-such-page")
        self.assertEqual(missing.status_code, 404)
        self._assert_editor_headers(missing)

        root = self.client.get("/")
        self.assertEqual(root.status_code, 302)
        self._assert_editor_headers(root)

        secure = self.client.get("/login", base_url="https://editor.test")
        self._assert_editor_headers(secure)
        self.assertEqual(secure.headers["Strict-Transport-Security"], seo.HSTS_VALUE)

    def test_https_redirect_keeps_headers_and_location(self):
        with patch.dict(os.environ, {"ART_HTTP_URL": "https://db.ftrees.app"}, clear=False):
            response = self.client.get(
                "/login?next=%2F",
                base_url="http://db.ftrees.app",
                headers={"X-Forwarded-Proto": "http"},
            )
        self.assertEqual(response.status_code, 301)
        self.assertEqual(
            response.headers["Location"],
            "https://db.ftrees.app/login?next=%2F",
        )
        self._assert_editor_headers(response)
