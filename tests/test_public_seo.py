"""Public SEO for the journal, the article editor, and the Streamlit portal."""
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
os.environ.setdefault("FLASK_SECRET_KEY", "seo-test")
os.environ.setdefault("LOGGING", "ERROR")
os.environ.setdefault("L10N", "US")

import db_utils as dbm
import ops_artHttp
import ops_svr
import portal_meta
import seo
from public_urls import journal_public_url
from tests.db_harness import IsolatedSchema

JOURNAL = "https://journal.test"


class _Request:
    def __init__(self, secure=False, headers=None):
        self.is_secure = secure
        self.headers = headers or {}


class SeoPureTests(unittest.TestCase):
    def test_journal_url_prefers_ops_svr_then_ops_url(self):
        with patch.dict(os.environ, {"OPS_SVR": "https://journal.test/", "OPS_URL": "https://other.example"}, clear=False):
            self.assertEqual(journal_public_url(), "https://journal.test")
        with patch.dict(os.environ, {"OPS_SVR": "  ", "OPS_URL": "https://ops.example/"}, clear=False):
            self.assertEqual(journal_public_url(), "https://ops.example")
        self.assertEqual(journal_public_url("https://given.example/"), "https://given.example")

    def test_security_headers_skip_hsts_on_plain_http(self):
        class Response:
            headers = {}

        http = seo.apply_public_security_headers(Response(), _Request())
        self.assertEqual(http.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(http.headers["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertEqual(http.headers["X-Frame-Options"], "SAMEORIGIN")
        self.assertNotIn("Strict-Transport-Security", http.headers)
        self.assertNotIn("X-Robots-Tag", http.headers)
        secure = seo.apply_public_security_headers(Response(), _Request(secure=True))
        self.assertEqual(secure.headers["Strict-Transport-Security"], seo.HSTS_VALUE)
        forwarded = seo.apply_public_security_headers(
            Response(),
            _Request(headers={"X-Forwarded-Proto": "https, http"}),
        )
        self.assertIn("Strict-Transport-Security", forwarded.headers)
        standard = seo.apply_public_security_headers(
            Response(),
            _Request(headers={"Forwarded": "for=1.2.3.4;proto=https"}),
        )
        self.assertIn("Strict-Transport-Security", standard.headers)

    def test_robots_and_sitemap_builders(self):
        with patch.dict(os.environ, {"OPS_SVR": JOURNAL}, clear=False):
            robots = seo.robots_txt(seo.canonical_url("/sitemap.xml"))
            self.assertIn("User-agent: *", robots)
            self.assertIn("Allow: /", robots)
            self.assertIn("Disallow: /pub", robots)
            self.assertIn(f"Sitemap: {JOURNAL}/sitemap.xml", robots)
            body = seo.sitemap_xml(seo.public_sitemap_entries([
                {"id": 4, "updated_at": "2026-12-01 10:00:00", "title": "Picnic"},
                {"id": "nope"},
            ]))
        self.assertIn(f"<loc>{JOURNAL}/</loc>", body)
        self.assertIn(f"<loc>{JOURNAL}/faq</loc>", body)
        self.assertIn(f"<loc>{JOURNAL}/article/4</loc>", body)
        self.assertIn("<lastmod>2026-12-01</lastmod>", body)
        self.assertNotIn("nope", body)
        self.assertNotIn("/pub", body)

    def test_defer_embeds_and_json_ld_escape(self):
        youtube = '<p>Watch</p><iframe src="https://www.youtube.com/embed/M7lc1UVf-VE" width="560"></iframe>'
        played = seo.defer_embeds(youtube, "Play video")
        self.assertIn('class="yt-facade"', played)
        self.assertIn("M7lc1UVf-VE", played)
        self.assertIn('loading="lazy"', played)
        self.assertNotIn("<iframe", played)
        other = seo.defer_embeds('<iframe src="https://player.example/v"></iframe>', "Play")
        self.assertIn('loading="lazy"', other)
        self.assertIn("<iframe", other)
        kept = seo.defer_embeds('<iframe loading="lazy" src="https://player.example/v"></iframe>')
        self.assertEqual(kept.count("loading="), 1)
        dumped = seo.dump_json_ld({"headline": "<script>alert(1)</script>"})
        self.assertNotIn("<script>", dumped)
        self.assertIn("\\u003c", dumped)

    def test_portal_title_sidebar_and_forgot_flag(self):
        catalogs = {
            "US": {"family_tree": "Family Tree"},
            "繁中": {"family_tree": "族譜"},
        }
        self.assertEqual(
            portal_meta.portal_page_title("", "繁中", catalogs),
            "FamilyTrees — 族譜",
        )
        self.assertEqual(
            portal_meta.portal_page_title("FamilyTrees", "US", catalogs),
            "FamilyTrees — Family Tree",
        )
        self.assertNotEqual(portal_meta.portal_page_title("", "US", catalogs), "Streamlit")
        self.assertEqual(portal_meta.portal_sidebar_state(False), "collapsed")
        self.assertEqual(portal_meta.portal_sidebar_state(True), "expanded")
        self.assertTrue(portal_meta.forgot_password_requested("1"))
        self.assertTrue(portal_meta.forgot_password_requested(["yes"]))
        self.assertFalse(portal_meta.forgot_password_requested(""))
        self.assertFalse(portal_meta.forgot_password_requested(None))

    def test_streamlit_config_hides_internal_pages_and_documents_robots(self):
        portal = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        self.assertIn("page_title=portal_page_title()", portal)
        self.assertIn("initial_sidebar_state=portal_sidebar_state(False)", portal)
        self.assertIn("hide_default_navigation()", portal)
        self.assertIn("forgot_password_requested(", portal)
        self.assertNotIn('initial_sidebar_state="expanded"', portal)
        nav = (ROOT / "nav.py").read_text(encoding="utf-8")
        self.assertIn("def hide_default_navigation(", nav)
        config = (ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
        self.assertIn("showSidebarNavigation = false", config)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("enableStaticServing", readme)
        self.assertIn("/robots.txt", readme)
        self.assertIn("sitemap.xml", readme)
        self.assertIn("Google Search Console", readme)
        self.assertIn("showSidebarNavigation", readme)


class JournalSeoTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        IsolatedSchema.setUp(self)
        self._family = ops_svr.app.config.get("FAMILY_ID")
        self._window = os.environ.get("ARTICLE_WINDOW")
        dbm.init_db()
        ops_svr.app.config["FAMILY_ID"] = 1
        os.environ["ARTICLE_WINDOW"] = "14"
        self._env = patch.dict(os.environ, {"OPS_SVR": JOURNAL, "OPS_URL": JOURNAL}, clear=False)
        self._env.start()

    def tearDown(self):
        self._env.stop()
        ops_svr.app.config["FAMILY_ID"] = self._family
        if self._window is None:
            os.environ.pop("ARTICLE_WINDOW", None)
        else:
            os.environ["ARTICLE_WINDOW"] = self._window
        IsolatedSchema.tearDown(self)

    def test_home_meta_headers_robots_sitemap_and_article(self):
        film_id = dbm.add_or_update_article({
            "title": "Picnic film",
            "content": '<p>Watch the picnic</p><iframe src="https://www.youtube.com/embed/M7lc1UVf-VE"></iframe>',
            "category": "News",
            "author": "Ada",
            "source": "Letter",
            "l10n": "US",
            "image_url": "https://cdn.example/picnic.jpg",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        contact_id = dbm.add_or_update_article({
            "title": "Secret note",
            "content": "Please call me",
            "category": "Contact",
            "author": "Bea",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        draft_id = dbm.add_or_update_article({
            "title": "Draft story",
            "content": "Not ready",
            "category": "Story",
            "author": "Cy",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["pending"],
        }, family_id=1)
        other_id = dbm.add_or_update_article({
            "title": "Other house",
            "content": "Hidden",
            "category": "News",
            "author": "Dee",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=2)
        sharp_id = dbm.add_or_update_article({
            "title": "<script>alert(1)</script>",
            "content": "Safe headline",
            "category": "FAQ",
            "author": "Eve",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        ops_svr.init_globals()
        client = ops_svr.app.test_client()
        with client.session_transaction() as sess:
            sess["current_lang"] = "US"

        home = client.get("/")
        page = home.get_data(as_text=True)
        self.assertEqual(home.status_code, 200)
        self.assertEqual(home.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(home.headers["X-Frame-Options"], "SAMEORIGIN")
        self.assertNotIn("Strict-Transport-Security", home.headers)
        self.assertNotIn("X-Robots-Tag", home.headers)
        self.assertIn('lang="en"', page)
        self.assertIn('name="description"', page)
        self.assertIn("News, stories, and events from the family journal.", page)
        self.assertIn('property="og:title"', page)
        self.assertIn('property="og:description"', page)
        self.assertIn('property="og:image"', page)
        self.assertIn(f"{JOURNAL}/static/og-cover.png", page)
        self.assertIn('property="og:url"', page)
        self.assertIn(f'rel="canonical" href="{JOURNAL}/"', page)
        self.assertIn('name="twitter:card"', page)
        self.assertIn("application/ld+json", page)
        self.assertIn("WebSite", page)
        self.assertIn('for="ops-subscribe-email"', page)
        self.assertIn('class="ops-unsub"', page)
        self.assertIn("Watch the picnic", page)
        self.assertIn('class="yt-facade"', page)
        self.assertNotIn("<iframe", page)
        self.assertIn("order-1 order-md-2", page)
        self.assertIn("order-2 order-md-1", page)

        forwarded = client.get("/", headers={"X-Forwarded-Proto": "https"})
        self.assertEqual(forwarded.headers["Strict-Transport-Security"], seo.HSTS_VALUE)

        robots = client.get("/robots.txt")
        robots_body = robots.get_data(as_text=True)
        self.assertEqual(robots.status_code, 200)
        self.assertIn("text/plain", robots.content_type)
        self.assertIn("Allow: /", robots_body)
        self.assertIn(f"Sitemap: {JOURNAL}/sitemap.xml", robots_body)
        self.assertIn("Disallow: /pub", robots_body)

        sitemap = client.get("/sitemap.xml").get_data(as_text=True)
        self.assertIn(f"<loc>{JOURNAL}/faq</loc>", sitemap)
        self.assertIn(f"<loc>{JOURNAL}/article/{film_id}</loc>", sitemap)
        self.assertIn(f"<loc>{JOURNAL}/article/{sharp_id}</loc>", sitemap)
        self.assertNotIn(f"/article/{contact_id}", sitemap)
        self.assertNotIn(f"/article/{other_id}", sitemap)
        self.assertNotIn(f"/article/{draft_id}", sitemap)

        article = client.get(f"/article/{film_id}")
        body = article.get_data(as_text=True)
        self.assertEqual(article.status_code, 200)
        self.assertIn("BlogPosting", body)
        self.assertIn("Picnic film", body)
        self.assertIn("https://cdn.example/picnic.jpg", body)
        self.assertIn(f'rel="canonical" href="{JOURNAL}/article/{film_id}"', body)
        self.assertIn("yt-facade", body)
        sharp = client.get(f"/article/{sharp_id}").get_data(as_text=True)
        self.assertIn("\\u003c", sharp)
        self.assertNotIn("<script>alert", sharp)
        self.assertEqual(client.get(f"/article/{other_id}").status_code, 404)
        self.assertEqual(client.get(f"/article/{draft_id}").status_code, 404)
        missing = client.get("/article/999999")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.headers["X-Content-Type-Options"], "nosniff")

        icon = client.get("/favicon.ico")
        self.assertEqual(icon.status_code, 200)
        self.assertTrue(icon.data.startswith(b"\x00\x00\x01\x00"))
        icon.close()
        cover = client.get("/static/og-cover.png")
        self.assertEqual(cover.status_code, 200)
        self.assertTrue(cover.data.startswith(b"\x89PNG"))
        cover.close()

        mailed = ops_svr.render_main_snapshot(1, "US", "http://127.0.0.1:5566")
        self.assertIn("<iframe", mailed)
        self.assertNotIn('class="yt-facade"', mailed)
        self.assertIn("Watch the picnic", mailed)

    def test_editor_login_is_indexable_and_links_the_portal_reset(self):
        app = ops_artHttp.create_app(1)
        app.config["TESTING"] = True
        client = app.test_client()
        with patch.dict(os.environ, {
            "FT_SVR": "https://portal.test",
            "ART_HTTP_URL": "https://editor.test",
            "RELEASE": "",
        }, clear=False):
            response = client.get("/login")
            french = client.get("/login", headers={"Accept-Language": "fr-FR,fr;q=0.9"})
            secure = client.get("/login", base_url="https://editor.test")
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("noindex", body.lower())
        self.assertIn("<title>Sign in — FamilyTrees Article Editor</title>", body)
        self.assertIn("Sign in to the FamilyTrees article editor.", body)
        self.assertIn('rel="canonical" href="https://editor.test/login"', body)
        self.assertIn('href="https://portal.test/?forgot=1"', body)
        self.assertIn("Forgot password?", body)
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["X-Frame-Options"], "SAMEORIGIN")
        self.assertNotIn("X-Robots-Tag", response.headers)
        self.assertNotIn("Strict-Transport-Security", response.headers)
        self.assertEqual(secure.headers["Strict-Transport-Security"], seo.HSTS_VALUE)
        french_body = french.get_data(as_text=True)
        self.assertIn("<title>Connexion — FamilyTrees Article Editor</title>", french_body)
        self.assertIn('lang="fr"', french_body)
        grid = (ROOT / "templates" / "art_batch.html").read_text(encoding="utf-8")
        self.assertIn('content="noindex"', grid)
