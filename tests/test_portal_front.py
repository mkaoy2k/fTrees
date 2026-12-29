"""Portal ASGI front layer: SEO HTML, robots, sitemap, 404s, and headers."""
import asyncio
import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("LOGGING", "ERROR")
os.environ.setdefault("L10N", "US")
os.environ.setdefault("APP_NAME", "FamilyTrees")

import portal_front
import portal_meta
import seo
from public_urls import password_reset_base_url, portal_url

PORTAL = "https://www.ftrees.app"
SHELL = """<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <title>Streamlit</title>
  </head>
  <body>
    <div id="root"></div>
  </body>
</html>
"""


def _scope(path="/", method="GET", headers=None, scheme="http", query=b""):
    raw = []
    for key, value in (headers or {}).items():
        raw.append((key.lower().encode("latin-1"), str(value).encode("latin-1")))
    if not any(key == b"host" for key, _ in raw):
        raw.append((b"host", b"www.ftrees.app"))
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": scheme,
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": query,
        "headers": raw,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8501),
    }


async def _call(app, scope, body=b""):
    messages = []
    sent = {"done": False}

    async def receive():
        if sent["done"]:
            return {"type": "http.disconnect"}
        sent["done"] = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    start = next(item for item in messages if item["type"] == "http.response.start")
    chunks = [item.get("body") or b"" for item in messages if item["type"] == "http.response.body"]
    headers = {}
    cookies = []
    for key, value in start.get("headers") or []:
        name = key.decode("latin-1").lower()
        text = value.decode("latin-1")
        if name == "set-cookie":
            cookies.append(text)
        else:
            headers[name] = text
    return start["status"], headers, b"".join(chunks), cookies


def call(app, scope, body=b""):
    return asyncio.run(_call(app, scope, body))


class FakeStreamlit:
    """Minimal inner app that mimics Streamlit's shell, gzip, and cookies."""

    def __init__(self, html=SHELL, gzip_html=False, extra_headers=None, status=200):
        self.html = html
        self.gzip_html = gzip_html
        self.extra_headers = extra_headers or []
        self.status = status
        self.calls = []

    async def __call__(self, scope, receive, send):
        self.calls.append(scope)
        if scope["type"] != "http":
            await send({"type": "websocket.accept"})
            return
        path = scope.get("path") or "/"
        method = scope.get("method") or "GET"
        body = self.html.encode("utf-8")
        headers = [
            (b"content-type", b"text/html; charset=utf-8"),
            (b"etag", b'"streamlit-shell"'),
            (b"set-cookie", b"_streamlit_xsrf=token; Path=/"),
        ]
        headers.extend(self.extra_headers)
        if self.gzip_html:
            body = gzip.compress(body)
            headers.append((b"content-encoding", b"gzip"))
        headers.append((b"content-length", str(len(body)).encode("latin-1")))
        if path.startswith("/_stcore/health"):
            body = b"ok"
            headers = [
                (b"content-type", b"text/plain"),
                (b"content-length", b"2"),
            ]
        await send({"type": "http.response.start", "status": self.status, "headers": headers})
        payload = b"" if method == "HEAD" else body
        await send({"type": "http.response.body", "body": payload, "more_body": False})


class PortalFrontHelperTests(unittest.TestCase):
    def setUp(self):
        self._env = patch.dict(
            os.environ,
            {"FT_SVR": PORTAL, "APP_NAME": "FamilyTrees", "L10N": "US"},
            clear=False,
        )
        self._env.start()

    def tearDown(self):
        self._env.stop()

    def test_title_reuses_portal_page_title_without_a_version(self):
        title = portal_meta.portal_page_title()
        self.assertEqual(title, "FamilyTrees — Family Tree")
        self.assertNotRegex(title, r"\d+\.\d+")
        rewritten = portal_front.rewrite_portal_html(SHELL)
        self.assertEqual(rewritten.count("<title>"), 1)
        self.assertIn(f"<title>{title}</title>", rewritten)
        self.assertNotIn("<title>Streamlit</title>", rewritten)
        self.assertNotIn("1.66", rewritten)

    def test_homepage_html_has_seo_tags_and_keeps_lang(self):
        with patch.dict(os.environ, {"FT_SVR": PORTAL, "APP_NAME": "FamilyTrees"}, clear=False):
            rewritten = portal_front.rewrite_portal_html(SHELL)
        self.assertIn('<html lang="en">', rewritten)
        self.assertIn('<meta name="description"', rewritten)
        self.assertIn(f'<link rel="canonical" href="{PORTAL}/">', rewritten)
        self.assertIn('<meta property="og:title"', rewritten)
        self.assertIn('<meta property="og:description"', rewritten)
        self.assertIn(f'<meta property="og:url" content="{PORTAL}/">', rewritten)
        self.assertIn('<meta property="og:type" content="website">', rewritten)
        self.assertIn('<meta property="og:site_name" content="FamilyTrees">', rewritten)
        self.assertIn('<meta name="twitter:card"', rewritten)
        self.assertNotIn("noindex", rewritten.lower())
        start = rewritten.index('application/ld+json">') + len('application/ld+json">')
        end = rewritten.index("</script>", start)
        payload = json.loads(rewritten[start:end])
        self.assertEqual(payload["@type"], "WebApplication")
        self.assertEqual(payload["url"], PORTAL + "/")
        self.assertEqual(payload["name"], "FamilyTrees")
        self.assertEqual(payload["applicationCategory"], "LifestyleApplication")
        description = portal_front.portal_page_description()
        self.assertGreaterEqual(len(description), 120)
        self.assertLessEqual(len(description), 150)
        self.assertIn(description, rewritten)

    def test_rewrite_escapes_values_and_drops_noindex(self):
        dirty = (
            '<html><head><title>Streamlit 1.66.1</title>'
            '<meta name="robots" content="noindex"></head><body></body></html>'
        )
        with patch.dict(os.environ, {"APP_NAME": 'Family "Trees"', "FT_SVR": PORTAL}, clear=False):
            rewritten = portal_front.rewrite_portal_html(dirty)
        self.assertIn('<html lang="en">', rewritten)
        self.assertNotIn("noindex", rewritten.lower())
        self.assertIn("Family &quot;Trees&quot;", rewritten)
        self.assertEqual(rewritten.count("<title>"), 1)

    def test_rewrite_keeps_backslashes_in_inserted_tags(self):
        markup = "<html><head></head><body></body></html>"
        with patch.dict(os.environ, {"APP_NAME": r"Family\Trees", "FT_SVR": PORTAL, "L10N": "US"}, clear=False):
            rewritten = portal_front.rewrite_portal_html(markup)
        self.assertIn(r"<title>Family\Trees — Family Tree</title>", rewritten)
        self.assertIn(r'og:site_name" content="Family\Trees"', rewritten)

    def test_gzip_body_is_rewritten_to_plain_html(self):
        compressed = gzip.compress(SHELL.encode("utf-8"))
        rewritten = portal_front.rewrite_portal_response_body(compressed, "gzip")
        self.assertIn("<title>FamilyTrees — Family Tree</title>".encode("utf-8"), rewritten)
        self.assertIn(b'rel="canonical"', rewritten)

    def test_robots_and_sitemap_use_configured_portal_url(self):
        with patch.dict(os.environ, {"FT_SVR": "https://portal.test"}, clear=False):
            robots = portal_front.portal_robots_txt()
            sitemap = portal_front.portal_sitemap_xml()
        self.assertIn("User-agent: *", robots)
        self.assertIn("Allow: /", robots)
        self.assertIn("Sitemap: https://portal.test/sitemap.xml", robots)
        self.assertNotIn("www.ftrees.app", robots)
        root = ET.fromstring(sitemap)
        locs = [node.text for node in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        self.assertEqual(locs, ["https://portal.test/"])

    def test_multipage_slugs_follow_streamlit_filename_rules(self):
        slugs = portal_front.multipage_slugs(ROOT / "pages")
        self.assertIn("usrMgmt", slugs)
        self.assertIn("show_3G", slugs)
        self.assertIn("family_media", slugs)
        self.assertNotIn("1_usrMgmt", slugs)
        self.assertTrue(portal_front.is_known_portal_path("/usrMgmt"))
        self.assertTrue(portal_front.is_known_portal_path("/show_3G"))
        self.assertTrue(portal_front.is_known_portal_path("/"))
        self.assertTrue(portal_front.is_known_portal_path("/_stcore/health"))
        self.assertTrue(portal_front.is_known_portal_path("/static/js/index.js"))
        self.assertTrue(portal_front.is_known_portal_path("/media/abc"))
        self.assertTrue(portal_front.is_known_portal_path("/component/foo"))
        self.assertTrue(portal_front.is_known_portal_path("/favicon.png"))
        self.assertTrue(portal_front.is_known_portal_path("/auth/login"))
        self.assertTrue(portal_front.is_known_portal_path("/oauth2callback"))
        self.assertFalse(portal_front.is_known_portal_path("/no-such-page"))
        self.assertFalse(portal_front.is_known_portal_path("/robots.txt"))

    def test_password_reset_and_forgot_links_stay_on_the_homepage(self):
        self.assertEqual(password_reset_base_url(PORTAL) + "/?token=abc", PORTAL + "/?token=abc")
        source = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        self.assertIn('reset_link = f"{base_url}/?token={token}"', source)
        editor = (ROOT / "ops_artHttp.py").read_text(encoding="utf-8")
        self.assertIn('/?forgot=1', editor)
        self.assertTrue(portal_front.is_known_portal_path("/"))

    def test_https_redirect_reuses_seo_logic(self):
        scope = _scope(headers={"X-Forwarded-Proto": "http", "host": "www.ftrees.app"})
        with patch.dict(os.environ, {"FT_SVR": PORTAL}, clear=False):
            target = portal_front.portal_https_redirect_url(scope)
        self.assertEqual(target, "https://www.ftrees.app/")
        local = _scope(headers={"X-Forwarded-Proto": "http", "host": "127.0.0.1:8501"})
        with patch.dict(os.environ, {"FT_SVR": PORTAL}, clear=False):
            self.assertIsNone(portal_front.portal_https_redirect_url(local))
        health = _scope(
            path="/_stcore/health",
            headers={"X-Forwarded-Proto": "http", "host": "www.ftrees.app"},
        )
        with patch.dict(os.environ, {"FT_SVR": PORTAL}, clear=False):
            self.assertIsNone(portal_front.portal_https_redirect_url(health))
        posted = _scope(method="POST", headers={"X-Forwarded-Proto": "http"})
        with patch.dict(os.environ, {"FT_SVR": PORTAL}, clear=False):
            self.assertIsNone(portal_front.portal_https_redirect_url(posted))
        ws = _scope(
            path="/_stcore/stream",
            headers={
                "X-Forwarded-Proto": "http",
                "host": "www.ftrees.app",
                "upgrade": "websocket",
                "connection": "Upgrade",
            },
        )
        with patch.dict(os.environ, {"FT_SVR": PORTAL}, clear=False):
            self.assertIsNone(portal_front.portal_https_redirect_url(ws))

    def test_https_redirect_keeps_percent_encoded_path(self):
        scope = _scope(
            path="/中",
            headers={"X-Forwarded-Proto": "http", "host": "www.ftrees.app"},
        )
        scope["raw_path"] = "/%E4%B8%AD".encode("ascii")
        with patch.dict(os.environ, {"FT_SVR": PORTAL}, clear=False):
            target = portal_front.portal_https_redirect_url(scope)
        self.assertEqual(target, "https://www.ftrees.app/%E4%B8%AD")
        spaced = _scope(
            path="/a b",
            headers={"X-Forwarded-Proto": "http", "host": "www.ftrees.app"},
        )
        spaced["raw_path"] = b"/a%20b"
        with patch.dict(os.environ, {"FT_SVR": PORTAL}, clear=False):
            self.assertEqual(
                portal_front.portal_https_redirect_url(spaced),
                "https://www.ftrees.app/a%20b",
            )
        marked = _scope(
            path="/foo?bar",
            headers={"X-Forwarded-Proto": "http", "host": "www.ftrees.app"},
        )
        marked["raw_path"] = b"/foo%3Fbar"
        with patch.dict(os.environ, {"FT_SVR": PORTAL}, clear=False):
            self.assertEqual(
                portal_front.portal_https_redirect_url(marked),
                "https://www.ftrees.app/foo%3Fbar",
            )
        decoded_only = _scope(
            path="/中",
            headers={"X-Forwarded-Proto": "http", "host": "www.ftrees.app"},
        )
        decoded_only.pop("raw_path", None)
        with patch.dict(os.environ, {"FT_SVR": PORTAL}, clear=False):
            self.assertEqual(
                portal_front.portal_https_redirect_url(decoded_only),
                "https://www.ftrees.app/%E4%B8%AD",
            )

    def test_importing_portal_front_does_not_load_dotenv(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text("FT_SVR=https://from-dotenv.test\nAPP_NAME=FromDotenv\n", encoding="utf-8")
            script = (
                "import os, sys\n"
                f"sys.path.insert(0, {str(ROOT)!r})\n"
                "os.environ.pop('FT_SVR', None)\n"
                "os.environ.pop('APP_NAME', None)\n"
                "import portal_front\n"
                "print(os.environ.get('FT_SVR', ''))\n"
                "print(os.environ.get('APP_NAME', ''))\n"
                f"portal_front.load_portal_env({str(env_path)!r})\n"
                "print(os.environ.get('FT_SVR', ''))\n"
                "print(os.environ.get('APP_NAME', ''))\n"
                "os.environ['FT_SVR'] = 'https://already-set.test'\n"
                f"portal_front.load_portal_env({str(env_path)!r})\n"
                "print(os.environ.get('FT_SVR', ''))\n"
            )
            proc = subprocess.run(
                [sys.executable, "-c", script],
                cwd=tmp,
                capture_output=True,
                text=True,
                check=False,
                env={key: value for key, value in os.environ.items() if key not in {"FT_SVR", "APP_NAME"}},
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual(lines[0], "")
        self.assertEqual(lines[1], "")
        self.assertEqual(lines[2], "https://from-dotenv.test")
        self.assertEqual(lines[3], "FromDotenv")
        self.assertEqual(lines[4], "https://already-set.test")

    def test_csp_allows_streamlit_websockets_and_family_media(self):
        policy = portal_front.PORTAL_CSP_REPORT_ONLY
        self.assertIn("wss:", policy)
        self.assertIn("ws:", policy)
        self.assertIn("https:", policy)
        self.assertIn("http:", policy)
        self.assertIn("blob:", policy)
        self.assertIn("cdnjs.cloudflare.com", policy)
        self.assertIn("cdn.jsdelivr.net", policy)
        self.assertNotIn("Content-Security-Policy:", policy)


class PortalFrontMiddlewareTests(unittest.TestCase):
    def setUp(self):
        self.inner = FakeStreamlit()
        self.app = portal_front.PortalFrontMiddleware(self.inner)
        self._env = patch.dict(
            os.environ,
            {"FT_SVR": PORTAL, "APP_NAME": "FamilyTrees", "L10N": "US"},
            clear=False,
        )
        self._env.start()

    def tearDown(self):
        self._env.stop()

    def test_homepage_is_200_without_redirect_and_sets_cookie(self):
        status, headers, body, cookies = call(self.app, _scope("/"))
        self.assertEqual(status, 200)
        self.assertNotIn("location", headers)
        text = body.decode("utf-8")
        self.assertIn("<title>FamilyTrees — Family Tree</title>", text)
        self.assertIn('rel="canonical"', text)
        self.assertEqual(headers["content-length"], str(len(body)))
        self.assertTrue(any(item.startswith("_streamlit_xsrf=") for item in cookies))
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(headers["x-frame-options"], "SAMEORIGIN")
        self.assertIn("content-security-policy-report-only", headers)
        self.assertNotIn("content-security-policy", headers)
        self.assertNotIn("x-robots-tag", headers)
        self.assertNotIn("strict-transport-security", headers)

    def test_homepage_query_strings_stay_on_slash(self):
        for query in (b"forgot=1", b"token=abc"):
            with self.subTest(query=query):
                status, headers, body, _cookies = call(self.app, _scope("/", query=query))
                self.assertEqual(status, 200)
                self.assertNotIn("location", headers)
                self.assertIn("<title>FamilyTrees — Family Tree</title>".encode("utf-8"), body)

    def test_gzip_homepage_from_inner_app_is_rewritten(self):
        app = portal_front.PortalFrontMiddleware(FakeStreamlit(gzip_html=True))
        status, headers, body, _cookies = call(
            app,
            _scope("/", headers={"Accept-Encoding": "gzip"}),
        )
        self.assertEqual(status, 200)
        self.assertNotIn("content-encoding", headers)
        self.assertIn("<title>FamilyTrees — Family Tree</title>".encode("utf-8"), body)
        self.assertEqual(headers["content-length"], str(len(body)))

    def test_etag_304_and_head(self):
        status, headers, body, _cookies = call(self.app, _scope("/"))
        etag = headers["etag"]
        self.assertTrue(etag.startswith('"'))
        cached = call(self.app, _scope("/", headers={"If-None-Match": etag}))
        self.assertEqual(cached[0], 304)
        self.assertEqual(cached[2], b"")
        self.assertNotIn("content-length", cached[1])
        headed = call(self.app, _scope("/", method="HEAD"))
        self.assertEqual(headed[0], 200)
        self.assertEqual(headed[2], b"")
        self.assertEqual(headed[1]["content-length"], str(len(body)))
        self.assertEqual(headed[1]["etag"], etag)

    def test_range_does_not_truncate_homepage(self):
        status, headers, body, _cookies = call(
            self.app,
            _scope("/", headers={"Range": "bytes=0-10"}),
        )
        self.assertEqual(status, 200)
        self.assertIn("<title>FamilyTrees — Family Tree</title>".encode("utf-8"), body)
        self.assertGreater(len(body), 11)
        self.assertEqual(headers["content-length"], str(len(body)))
        inner_headers = self.inner.calls[-1]["headers"]
        self.assertFalse(any(key == b"range" for key, _ in inner_headers))
        encodings = [value for key, value in inner_headers if key == b"accept-encoding"]
        self.assertEqual(encodings, [b"identity"])

    def test_robots_sitemap_get_and_head(self):
        status, headers, body, _cookies = call(self.app, _scope("/robots.txt"))
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("text/plain"))
        text = body.decode("utf-8")
        self.assertIn("User-agent: *", text)
        self.assertIn("Allow: /", text)
        self.assertIn(f"Sitemap: {PORTAL}/sitemap.xml", text)
        headed = call(self.app, _scope("/robots.txt", method="HEAD"))
        self.assertEqual(headed[0], 200)
        self.assertEqual(headed[2], b"")
        sitemap = call(self.app, _scope("/sitemap.xml"))
        self.assertEqual(sitemap[0], 200)
        self.assertIn("xml", sitemap[1]["content-type"])
        root = ET.fromstring(sitemap[2])
        locs = [node.text for node in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        self.assertEqual(locs, [PORTAL + "/"])
        self.assertEqual(len(self.inner.calls), 0)

    def test_unknown_path_is_404_for_crawler_and_browser(self):
        crawler = call(self.app, _scope("/no-such-page", headers={"Accept": "*/*"}))
        self.assertEqual(crawler[0], 404)
        self.assertIn(b"Not found", crawler[2])
        browser = call(self.app, _scope("/no-such-page", headers={"Accept": "text/html"}))
        self.assertEqual(browser[0], 404)
        self.assertIn(b"<html", browser[2])
        self.assertIn(b'href="/"', browser[2])
        self.assertEqual(len(self.inner.calls), 0)

    def test_known_pages_and_health_pass_through(self):
        for path in ("/usrMgmt", "/show_3G", "/_stcore/health", "/favicon.png"):
            with self.subTest(path=path):
                status, headers, body, cookies = call(self.app, _scope(path))
                self.assertEqual(status, 200)
                self.assertTrue(cookies or path.startswith("/_stcore"))
                if path == "/_stcore/health":
                    self.assertEqual(body, b"ok")
                else:
                    self.assertIn(b"Streamlit", body)
                self.assertEqual(headers["x-frame-options"], "SAMEORIGIN")

    def test_https_redirect_and_hsts(self):
        redirected = call(
            self.app,
            _scope("/", headers={"X-Forwarded-Proto": "http", "host": "www.ftrees.app"}),
        )
        self.assertEqual(redirected[0], 301)
        self.assertEqual(redirected[1]["location"], "https://www.ftrees.app/")
        self.assertEqual(len(self.inner.calls), 0)
        encoded = _scope(
            path="/中",
            headers={"X-Forwarded-Proto": "http", "host": "www.ftrees.app"},
        )
        encoded["raw_path"] = b"/%E4%B8%AD"
        redirected_encoded = call(self.app, encoded)
        self.assertEqual(redirected_encoded[0], 301)
        self.assertEqual(redirected_encoded[1]["location"], "https://www.ftrees.app/%E4%B8%AD")
        secure = call(
            self.app,
            _scope("/", headers={"X-Forwarded-Proto": "https", "host": "www.ftrees.app"}),
        )
        self.assertEqual(secure[0], 200)
        self.assertEqual(secure[1]["strict-transport-security"], seo.HSTS_VALUE)
        self.assertNotIn("includesubdomains", secure[1]["strict-transport-security"].lower())
        local = call(
            self.app,
            _scope("/", headers={"host": "127.0.0.1:8511", "X-Forwarded-Proto": "http"}),
        )
        self.assertEqual(local[0], 200)

    def test_passthrough_does_not_buffer_or_rewrite_other_html(self):
        status, _headers, body, _cookies = call(self.app, _scope("/usrMgmt"))
        self.assertEqual(status, 200)
        self.assertIn(b"<title>Streamlit</title>", body)
        self.assertNotIn(b"canonical", body)

    def test_static_assets_keep_streamlit_headers(self):
        status, headers, body, _cookies = call(self.app, _scope("/static/js/index.js"))
        self.assertEqual(status, 200)
        self.assertIn(b"Streamlit", body)
        self.assertNotIn("x-frame-options", headers)
        self.assertNotIn("content-security-policy-report-only", headers)
        self.assertEqual(headers["etag"], '"streamlit-shell"')


class PortalFrontPackagingTests(unittest.TestCase):
    def test_www_app_wraps_ftrees_and_rollback_entry_remains(self):
        wrapper = (ROOT / "www_app.py").read_text(encoding="utf-8")
        self.assertIn("st.App", wrapper)
        self.assertIn("fTrees.py", wrapper)
        self.assertIn("PortalFrontMiddleware", wrapper)
        self.assertIn("load_portal_env()", wrapper)
        front = (ROOT / "portal_front.py").read_text(encoding="utf-8")
        self.assertNotIn("load_portal_env()", front)
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("www_app.py", dockerfile)
        self.assertIn("_stcore/health", dockerfile)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("streamlit run www_app.py --server.port 8511", readme)
        self.assertIn("streamlit run fTrees.py", readme)
        self.assertIn("# Trial on port 8511", readme)
        self.assertIn("# Cut over on port 8501", readme)
        self.assertIn("# Rollback", readme)
        self.assertIn("8511", readme)
        config = (ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
        self.assertIn("showSidebarNavigation = false", config)
        self.assertTrue((ROOT / "fTrees.py").is_file())
        self.assertEqual(portal_url("https://www.ftrees.app"), PORTAL)
