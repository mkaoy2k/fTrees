"""HTTP to HTTPS redirects on the journal and the article editor."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("FAMILY_ID", "1")
os.environ.setdefault("FLASK_SECRET_KEY", "https-redirect-test")
os.environ.setdefault("LOGGING", "ERROR")
os.environ.setdefault("L10N", "US")

import ops_artHttp
import ops_svr
import seo

JOURNAL = "https://owon.ftrees.app"
EDITOR = "https://db.ftrees.app"
HTTP_PROXY_HEADERS = (
    {"X-Forwarded-Proto": "http"},
    {"Forwarded": "for=192.0.2.1;proto=http"},
    {"CF-Visitor": '{"scheme":"http"}'},
)
HTTPS_PROXY_HEADERS = (
    {"X-Forwarded-Proto": "https"},
    {"Forwarded": "for=192.0.2.1;proto=https"},
    {"CF-Visitor": '{"scheme":"https"}'},
)


class _Request:
    def __init__(self, host="owon.ftrees.app", path="/", query_string=b"",
                 method="GET", secure=False, headers=None):
        self.host = host
        self.path = path
        self.query_string = query_string
        self.method = method
        self.is_secure = secure
        self.headers = headers or {}


class HttpsRedirectHelperTests(unittest.TestCase):
    def test_proxy_http_and_matching_host_builds_https_url(self):
        req = _Request(
            path="/login",
            query_string=b"next=%2Farticles&lang=US",
            headers={"X-Forwarded-Proto": "http"},
        )
        self.assertEqual(
            seo.https_redirect_url(req, JOURNAL),
            "https://owon.ftrees.app/login?next=%2Farticles&lang=US",
        )

    def test_each_proxy_http_header_is_enough(self):
        for headers in HTTP_PROXY_HEADERS:
            with self.subTest(headers=headers):
                req = _Request(headers=headers)
                self.assertTrue(seo.proxy_indicates_http(req))
                self.assertEqual(
                    seo.https_redirect_url(req, JOURNAL),
                    "https://owon.ftrees.app/",
                )

    def test_https_proxy_or_secure_request_does_not_redirect(self):
        for headers in HTTPS_PROXY_HEADERS:
            with self.subTest(headers=headers):
                req = _Request(headers=headers)
                self.assertTrue(seo.request_is_https(req))
                self.assertIsNone(seo.https_redirect_url(req, JOURNAL))
        secure = _Request(secure=True, headers={"X-Forwarded-Proto": "http"})
        self.assertIsNone(seo.https_redirect_url(secure, JOURNAL))

    def test_localhost_or_missing_proxy_header_does_not_redirect(self):
        local = _Request(
            host="127.0.0.1:5566",
            headers={"X-Forwarded-Proto": "http"},
        )
        self.assertIsNone(seo.https_redirect_url(local, JOURNAL))
        localhost = _Request(
            host="localhost",
            headers={"CF-Visitor": '{"scheme":"http"}'},
        )
        self.assertIsNone(seo.https_redirect_url(localhost, JOURNAL))
        missing = _Request(headers={})
        self.assertFalse(seo.proxy_indicates_http(missing))
        self.assertIsNone(seo.https_redirect_url(missing, JOURNAL))

    def test_mismatched_host_does_not_redirect(self):
        req = _Request(
            host="evil.example",
            headers={"X-Forwarded-Proto": "http"},
        )
        self.assertIsNone(seo.https_redirect_url(req, JOURNAL))
        injected = _Request(
            host="owon.ftrees.app.evil.example",
            path="/login",
            headers={"X-Forwarded-Proto": "http"},
        )
        self.assertIsNone(seo.https_redirect_url(injected, JOURNAL))

    def test_http_public_url_or_unsafe_method_does_not_redirect(self):
        req = _Request(headers={"X-Forwarded-Proto": "http"})
        self.assertIsNone(seo.https_redirect_url(req, "http://127.0.0.1:5566"))
        posted = _Request(method="POST", headers={"X-Forwarded-Proto": "http"})
        self.assertIsNone(seo.https_redirect_url(posted, JOURNAL))
        headed = _Request(method="HEAD", headers={"X-Forwarded-Proto": "http"})
        self.assertEqual(
            seo.https_redirect_url(headed, JOURNAL),
            "https://owon.ftrees.app/",
        )


class JournalHttpsRedirectTests(unittest.TestCase):
    def setUp(self):
        self.client = ops_svr.app.test_client()
        self._env = patch.dict(
            os.environ,
            {"OPS_SVR": JOURNAL, "OPS_URL": JOURNAL},
            clear=False,
        )
        self._env.start()

    def tearDown(self):
        self._env.stop()

    def _get(self, path="/robots.txt", base_url="http://owon.ftrees.app", headers=None, method="GET"):
        opener = self.client.head if method == "HEAD" else self.client.get
        return opener(path, base_url=base_url, headers=headers or {})

    def test_proxy_http_redirects_public_host_and_keeps_query(self):
        for headers in HTTP_PROXY_HEADERS:
            with self.subTest(headers=headers):
                response = self._get(
                    "/robots.txt?foo=bar&x=1",
                    headers=headers,
                )
                self.assertEqual(response.status_code, 301)
                self.assertEqual(
                    response.headers["Location"],
                    "https://owon.ftrees.app/robots.txt?foo=bar&x=1",
                )
        headed = self._get(headers={"X-Forwarded-Proto": "http"}, method="HEAD")
        self.assertEqual(headed.status_code, 301)
        self.assertEqual(headed.headers["Location"], "https://owon.ftrees.app/robots.txt")

    def test_proxy_https_does_not_redirect(self):
        for headers in HTTPS_PROXY_HEADERS:
            with self.subTest(headers=headers):
                response = self._get(headers=headers)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("Location", response.headers)

    def test_localhost_or_missing_proxy_header_does_not_redirect(self):
        local = self._get(
            base_url="http://127.0.0.1:5566",
            headers={"X-Forwarded-Proto": "http"},
        )
        self.assertEqual(local.status_code, 200)
        localhost = self._get(base_url="http://localhost:5566")
        self.assertEqual(localhost.status_code, 200)
        missing = self._get()
        self.assertEqual(missing.status_code, 200)
        self.assertNotIn("Location", missing.headers)

    def test_mismatched_host_does_not_redirect(self):
        response = self._get(
            base_url="http://evil.example",
            headers={"X-Forwarded-Proto": "http"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(
            response.headers.get("Location", ""),
            "https://evil.example/robots.txt",
        )
        other = self._get(
            base_url="http://db.ftrees.app",
            headers={"X-Forwarded-Proto": "http"},
        )
        self.assertEqual(other.status_code, 200)

    def test_post_is_not_redirected(self):
        response = self.client.post(
            "/robots.txt",
            base_url="http://owon.ftrees.app",
            headers={"X-Forwarded-Proto": "http"},
        )
        self.assertNotEqual(response.status_code, 301)


class EditorHttpsRedirectTests(unittest.TestCase):
    def setUp(self):
        self.app = ops_artHttp.create_app(1)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self._env = patch.dict(os.environ, {"ART_HTTP_URL": EDITOR}, clear=False)
        self._env.start()

    def tearDown(self):
        self._env.stop()

    def _get(self, path="/login", base_url="http://db.ftrees.app", headers=None, method="GET"):
        opener = self.client.head if method == "HEAD" else self.client.get
        return opener(path, base_url=base_url, headers=headers or {})

    def test_proxy_http_redirects_public_host_and_keeps_query(self):
        for headers in HTTP_PROXY_HEADERS:
            with self.subTest(headers=headers):
                response = self._get(
                    "/login?next=%2F&lang=US",
                    headers=headers,
                )
                self.assertEqual(response.status_code, 301)
                self.assertEqual(
                    response.headers["Location"],
                    "https://db.ftrees.app/login?next=%2F&lang=US",
                )
        root = self._get("/", headers={"X-Forwarded-Proto": "http"})
        self.assertEqual(root.status_code, 301)
        self.assertEqual(root.headers["Location"], "https://db.ftrees.app/")
        headed = self._get(headers={"CF-Visitor": '{"scheme":"http"}'}, method="HEAD")
        self.assertEqual(headed.status_code, 301)
        self.assertEqual(headed.headers["Location"], "https://db.ftrees.app/login")

    def test_proxy_https_does_not_redirect(self):
        for headers in HTTPS_PROXY_HEADERS:
            with self.subTest(headers=headers):
                response = self._get(headers=headers)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("Location", response.headers)

    def test_localhost_or_missing_proxy_header_does_not_redirect(self):
        local = self._get(
            base_url="http://127.0.0.1:8502",
            headers={"X-Forwarded-Proto": "http"},
        )
        self.assertEqual(local.status_code, 200)
        localhost = self._get(base_url="http://localhost:8502")
        self.assertEqual(localhost.status_code, 200)
        missing = self._get()
        self.assertEqual(missing.status_code, 200)
        self.assertNotIn("Location", missing.headers)

    def test_mismatched_host_does_not_redirect(self):
        response = self._get(
            base_url="http://evil.example",
            headers={"X-Forwarded-Proto": "http"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(
            response.headers.get("Location", ""),
            "https://evil.example/login",
        )
        other = self._get(
            base_url="http://owon.ftrees.app",
            headers={"Forwarded": "proto=http"},
        )
        self.assertEqual(other.status_code, 200)

    def test_post_is_not_redirected(self):
        response = self.client.post(
            "/login",
            base_url="http://db.ftrees.app",
            headers={"X-Forwarded-Proto": "http"},
            data={"email": "", "password": ""},
        )
        self.assertNotEqual(response.status_code, 301)
