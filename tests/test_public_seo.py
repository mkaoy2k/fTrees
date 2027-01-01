"""Public SEO for the journal, the article editor, and the Streamlit portal."""
import json
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET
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
    def test_plain_text_drops_style_and_script_blocks(self):
        html = (
            "<p>Mei Chen — 5月3日</p>"
            "<style>.owon-bday-card { font-family: Arial; color: #333; }</style>"
            "<script>alert('x')</script>"
            "<p>生日快樂！</p>"
        )
        snippet = seo.plain_text(html)
        self.assertIn("Mei Chen", snippet)
        self.assertIn("生日快樂", snippet)
        self.assertNotIn(".owon-bday-card", snippet)
        self.assertNotIn("font-family", snippet)
        self.assertNotIn("alert", snippet)
        self.assertNotIn("{", snippet)

    def test_journal_url_prefers_ops_svr_then_ops_url(self):
        with patch.dict(os.environ, {"OPS_SVR": "https://journal.test/", "OPS_URL": "https://other.example"}, clear=False):
            self.assertEqual(journal_public_url(), "https://journal.test")
        with patch.dict(os.environ, {"OPS_SVR": "  ", "OPS_URL": "https://ops.example/"}, clear=False):
            self.assertEqual(journal_public_url(), "https://ops.example")
        self.assertEqual(journal_public_url("https://given.example/"), "https://given.example")

    def test_security_headers_skip_hsts_on_plain_http(self):
        class Response:
            def __init__(self):
                self.headers = {}

        http = seo.apply_public_security_headers(Response(), _Request())
        self.assertEqual(http.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(http.headers["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertEqual(http.headers["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(http.headers["Content-Security-Policy-Report-Only"], seo.JOURNAL_CSP_REPORT_ONLY)
        self.assertEqual(http.headers["Permissions-Policy"], seo.PERMISSIONS_POLICY)
        self.assertNotIn("Content-Security-Policy", http.headers)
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
        visitor = seo.apply_public_security_headers(
            Response(),
            _Request(headers={"CF-Visitor": '{"scheme":"https"}'}),
        )
        self.assertIn("Strict-Transport-Security", visitor.headers)
        visitor_http = seo.apply_public_security_headers(
            Response(),
            _Request(headers={"CF-Visitor": '{"scheme":"http"}'}),
        )
        self.assertNotIn("Strict-Transport-Security", visitor_http.headers)
        visitor_bad = seo.apply_public_security_headers(
            Response(),
            _Request(headers={"CF-Visitor": "not-json"}),
        )
        self.assertNotIn("Strict-Transport-Security", visitor_bad.headers)

    def test_robots_and_sitemap_builders(self):
        with patch.dict(os.environ, {"OPS_SVR": JOURNAL}, clear=False):
            robots = seo.robots_txt(seo.canonical_url("/sitemap.xml"))
            self.assertIn("User-agent: *", robots)
            self.assertIn("Allow: /", robots)
            self.assertNotIn("Disallow: /pub", robots)
            self.assertIn(f"Sitemap: {JOURNAL}/sitemap.xml", robots)
            with patch.dict(os.environ, {"ART_HTTP_URL": "https://editor.test"}, clear=False):
                editor_robots = seo.editor_robots_txt()
            self.assertEqual(
                editor_robots,
                "User-agent: *\nAllow: /\nSitemap: https://editor.test/sitemap.xml\n",
            )
            self.assertIn("User-agent: *", editor_robots)
            self.assertIn("Allow: /", editor_robots)
            self.assertNotIn("Disallow", editor_robots)
            with patch.dict(os.environ, {"ART_HTTP_URL": "https://editor.test/"}, clear=False):
                entries = seo.editor_sitemap_entries()
            self.assertEqual(entries, [{"loc": "https://editor.test/login"}])
            editor_map = seo.sitemap_xml(entries)
            self.assertIn("<loc>https://editor.test/login</loc>", editor_map)
            dumped = seo.editor_login_json_ld(
                "FamilyTrees Article Editor",
                "Sign in to the FamilyTrees article editor.",
                "https://editor.test/login",
                "https://editor.test/static/og-cover.png",
            )
            payload = json.loads(dumped)
            self.assertEqual(payload["@type"], "WebApplication")
            self.assertEqual(payload["name"], "FamilyTrees Article Editor")
            self.assertEqual(payload["url"], "https://editor.test/login")
            self.assertIn("FamilyTrees article editor", payload["description"])
            body = seo.sitemap_xml(seo.public_sitemap_entries([
                {"id": 4, "updated_at": "2026-12-01 10:00:00", "title": "Picnic"},
                {"id": "nope"},
            ]))
        self.assertIn("/articles", seo.PUBLIC_PATHS)
        self.assertIn(f"<loc>{JOURNAL}/</loc>", body)
        self.assertIn(f"<loc>{JOURNAL}/articles</loc>", body)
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

    def test_article_dates_github_image_and_hreflang(self):
        blob = "https://github.com/mkaoy2k/fTrees/blob/main/static/pic.png?raw=true"
        raw = "https://raw.githubusercontent.com/mkaoy2k/fTrees/main/static/pic.png"
        kept = "https://github.com/mkaoy2k/fTrees/blob/main/static/pic.png"
        with patch.dict(os.environ, {"OPS_SVR": JOURNAL}, clear=False):
            meta = seo.public_meta(
                {"HOME_HTML_H1": "FamilyTrees", "META_DESC_HOME": "Home"},
                "zh-Hant",
                "article",
                "/article/237",
                {
                    "id": 237,
                    "title": "家族",
                    "content": "正文",
                    "author": "Ada",
                    "image_url": blob,
                    "created_at": "2020-01-02 03:04:05",
                    "updated_at": "2024-05-06 07:08:09",
                },
            )
        self.assertEqual(meta["og_locale"], "zh_TW")
        self.assertEqual(meta["og_image"], raw)
        posting = next(
            node for node in json.loads(meta["structured_data"])["@graph"]
            if node["@type"] == "BlogPosting"
        )
        self.assertEqual(posting["inLanguage"], "zh-Hant")
        self.assertEqual(posting["datePublished"], "2020-01-02")
        self.assertEqual(posting["dateModified"], "2024-05-06")
        self.assertEqual(posting["image"], raw)
        undated = seo._article_node(
            {"title": "Picnic", "updated_at": "2024-05-06"},
            "desc",
            f"{JOURNAL}/article/1",
            "en",
            f"{JOURNAL}/static/og-cover.png",
            "FamilyTrees",
        )
        self.assertNotIn("datePublished", undated)
        self.assertEqual(undated["dateModified"], "2024-05-06")
        self.assertEqual(seo._absolute_media("http://github.com/Owner/Repo/blob/dev/a/b.jpg?raw=true"), "https://raw.githubusercontent.com/Owner/Repo/dev/a/b.jpg")
        self.assertEqual(seo._absolute_media(kept), kept)
        self.assertEqual(seo._absolute_media(raw), raw)
        page = f"{JOURNAL}/article/237"
        english = f"{JOURNAL}/article/10"
        self.assertEqual(seo.hreflang_links(page, "zh-Hant"), [
            {"hreflang": "zh-Hant", "href": page},
            {"hreflang": "x-default", "href": page},
        ])
        grouped = seo.hreflang_links(page, "zh-Hant", [
            {"hreflang": "ja", "href": f"{JOURNAL}/article/11"},
            {"hreflang": "en", "href": english},
            {"hreflang": "zh-Hant", "href": page},
        ])
        self.assertEqual([item["hreflang"] for item in grouped], ["en", "ja", "zh-Hant", "x-default"])
        self.assertEqual(grouped[-1], {"hreflang": "x-default", "href": english})
        french = seo.hreflang_links(page, "ja", [
            {"hreflang": "ja", "href": page},
            {"hreflang": "fr", "href": f"{JOURNAL}/article/12"},
        ])
        self.assertEqual(french[-1]["href"], page)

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


class MailtoEmailOffTests(unittest.TestCase):
    """mailto: links are wrapped so Cloudflare does not rewrite them."""

    LINK = '<a href="mailto:mkaoy2k@example.com" target="_blank" rel="noopener noreferrer">Michael Kao</a>'

    def test_wraps_mailto_anchor_and_keeps_surrounding_html(self):
        source = "<p>Created by " + self.LINK + "</p>\n"
        wrapped = seo.wrap_mailto_links(source)
        self.assertEqual(
            wrapped,
            "<p>Created by <!--email_off-->" + self.LINK + "<!--/email_off--></p>\n",
        )
        self.assertIn('href="mailto:mkaoy2k@example.com"', wrapped)

    def test_wrapping_is_idempotent(self):
        once = seo.wrap_mailto_links("<p>" + self.LINK + "</p>")
        self.assertEqual(seo.wrap_mailto_links(once), once)
        self.assertEqual(once.count("<!--email_off-->"), 1)
        region = "<div><!--email_off--><p>" + self.LINK + "</p><!--/email_off--></div>"
        self.assertEqual(seo.wrap_mailto_links(region), region)

    def test_single_quotes_case_and_other_links(self):
        single = "<A HREF='mailto:a@example.com'>mail</A>"
        self.assertEqual(
            seo.wrap_mailto_links(single),
            "<!--email_off-->" + single + "<!--/email_off-->",
        )
        other = '<p><a href="https://example.com">site</a> plain@example.com</p>'
        self.assertEqual(seo.wrap_mailto_links(other), other)
        two = self.LINK + " and " + single
        self.assertEqual(seo.wrap_mailto_links(two).count("<!--email_off-->"), 2)
        self.assertEqual(seo.wrap_mailto_links(None), "")

    def test_response_helper_skips_non_html(self):
        with ops_svr.app.test_request_context("/"):
            plain = ops_svr.app.response_class(self.LINK, mimetype="text/plain")
            self.assertEqual(seo.protect_mailto_links(plain).get_data(as_text=True), self.LINK)
            page = ops_svr.app.response_class(self.LINK, mimetype="text/html")
            self.assertIn("<!--email_off-->" + self.LINK, seo.protect_mailto_links(page).get_data(as_text=True))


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
        self.assertIn(f'href="/article/{film_id}"', page)
        self.assertIn(">Picnic film</a>", page)
        self.assertIn(">Read Picnic film</a>", page)
        self.assertNotIn(">here</a>", page)
        self.assertNotIn('href="/article/None"', page)
        self.assertIn('class="yt-facade"', page)
        self.assertNotIn("<iframe", page)
        self.assertIn("order-1 order-md-2", page)
        self.assertIn("order-2 order-md-1", page)

        forwarded = client.get("/", headers={"X-Forwarded-Proto": "https"})
        self.assertEqual(forwarded.headers["Strict-Transport-Security"], seo.HSTS_VALUE)

        robots = client.get("/robots.txt")
        robots_body = robots.get_data(as_text=True)
        self.assertEqual(robots.status_code, 200)
        self.assertEqual(robots.content_type, "text/plain; charset=utf-8")
        self.assertEqual(robots.headers["Content-Type"].lower().count("charset"), 1)
        self.assertIn("Allow: /", robots_body)
        self.assertIn(f"Sitemap: {JOURNAL}/sitemap.xml", robots_body)
        self.assertNotIn("Disallow: /pub", robots_body)
        self.assertNotIn("/pub", robots_body)

        sitemap_response = client.get("/sitemap.xml")
        sitemap = sitemap_response.get_data(as_text=True)
        self.assertEqual(sitemap_response.content_type, "application/xml; charset=utf-8")
        self.assertEqual(sitemap_response.headers["Content-Type"].lower().count("charset"), 1)
        self.assertIn(f"<loc>{JOURNAL}/articles</loc>", sitemap)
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
        self.assertIn(f"http://127.0.0.1:5566/article/{film_id}", mailed)

    def test_article_index_is_paged_linked_and_canonical(self):
        from datetime import datetime, timedelta

        now = datetime.now().replace(microsecond=0)

        def stamp(hours):
            return (now - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")

        def add(title, content, category, l10n, hours, family_id=1, state="approved"):
            return dbm.add_or_update_article({
                "title": title,
                "content": content,
                "category": category,
                "author": "Ada",
                "source": "Letter",
                "l10n": l10n,
                "updated_at": stamp(hours),
                "is_censored": dbm.Article_State[state],
            }, family_id=family_id)

        zh_id = add("繁中標題", "傳統中文摘要", "News", "繁中", 0)
        newest_id = add("Newest picnic", "<p>Hello <b>family</b> picnic</p>", "News", "US", 1)
        middle_id = add("Middle bulletin", "A middle bulletin", "News", "US", 2)
        story_id = add("River story", "A middle story about the river", "Story", "US", 3)
        older_id = add("Older news", "Older news body", "News", "US", 4)
        event_id = add("Town gathering", "The oldest gathering", "Events", "US", 5)
        contact_id = add("Secret note", "Please call me", "Contact", "US", 0)
        draft_id = add("Draft story", "Not ready", "Story", "US", 0, state="pending")
        other_id = add("Other house", "Hidden", "News", "US", 0, family_id=2)
        ops_svr.init_globals()
        saved_page_size = ops_svr.ARTICLES_PER_PAGE
        ops_svr.ARTICLES_PER_PAGE = 2
        try:
            client = ops_svr.app.test_client()
            with client.session_transaction() as sess:
                sess["current_lang"] = "US"

            home = client.get("/").get_data(as_text=True)
            for article_id, title in (
                (newest_id, "Newest picnic"),
                (middle_id, "Middle bulletin"),
                (older_id, "Older news"),
                (story_id, "River story"),
                (event_id, "Town gathering"),
            ):
                self.assertIn(f'href="/article/{article_id}"', home)
                self.assertIn(f">{title}</a>", home)
                self.assertIn(f">Read {title}</a>", home)
            self.assertNotIn("繁中標題", home)
            self.assertNotIn(">here</a>", home)
            self.assertNotIn("Secret note", home)
            button = home.index("navbar-toggler")
            collapse = home.index('id="navbarToggle"')
            menu_link = home.index('href="/articles"')
            nav_end = home.index("</nav>")
            self.assertLess(button, collapse)
            self.assertLess(collapse, menu_link)
            self.assertLess(menu_link, nav_end)
            self.assertIn(">Articles</a>", home)
            self.assertGreater(home.index('href="/articles"', menu_link + 1), nav_end)

            listing = client.get("/articles")
            page = listing.get_data(as_text=True)
            self.assertEqual(listing.status_code, 200)
            self.assertIn(f'rel="canonical" href="{JOURNAL}/articles"', page)
            self.assertNotIn("?page=1", page)
            self.assertIn(f'href="/article/{zh_id}"', page)
            self.assertIn(">繁中標題</a>", page)
            self.assertIn(f'href="/article/{newest_id}"', page)
            self.assertIn("Hello family picnic", page)
            self.assertNotIn("<b>", page)
            self.assertIn(f'datetime="{stamp(1)[:10]}"', page)
            self.assertNotIn("River story", page)
            self.assertNotIn("Secret note", page)
            self.assertNotIn("Draft story", page)
            self.assertNotIn("Other house", page)
            self.assertIn('href="/articles?page=2"', page)
            self.assertIn("Published articles from the family journal, newest first.", page)
            self.assertIn("Page 1 of 3", page)

            second = client.get("/articles?page=2").get_data(as_text=True)
            self.assertIn(f'rel="canonical" href="{JOURNAL}/articles?page=2"', second)
            self.assertIn(f'href="/article/{middle_id}"', second)
            self.assertIn(f'href="/article/{story_id}"', second)
            self.assertNotIn(f'href="/article/{newest_id}"', second)
            self.assertIn('rel="prev"', second)
            self.assertIn('href="/articles?page=3"', second)

            clamped = client.get("/articles?page=9")
            self.assertEqual(clamped.status_code, 301)
            self.assertTrue(clamped.headers["Location"].endswith("/articles?page=3"))
            last = client.get("/articles?page=9", follow_redirects=True)
            last_page = last.get_data(as_text=True)
            self.assertEqual(last.status_code, 200)
            self.assertIn(f'rel="canonical" href="{JOURNAL}/articles?page=3"', last_page)
            self.assertIn(f'href="/article/{older_id}"', last_page)
            self.assertIn(f'href="/article/{event_id}"', last_page)

            stories = client.get("/articles?category=Story").get_data(as_text=True)
            self.assertIn(f'rel="canonical" href="{JOURNAL}/articles?category=Story"', stories)
            self.assertIn(f'href="/article/{story_id}"', stories)
            self.assertNotIn("Newest picnic", stories)
            self.assertNotIn("articles-pager", stories)

            english = client.get("/articles?lang=us").get_data(as_text=True)
            self.assertIn(f'rel="canonical" href="{JOURNAL}/articles?lang=US"', english)
            self.assertIn("Newest picnic", english)
            self.assertIn("Middle bulletin", english)
            self.assertNotIn("繁中標題", english)

            news_page = client.get("/articles?lang=US&category=news&page=2").get_data(as_text=True)
            self.assertIn(
                f'rel="canonical" href="{JOURNAL}/articles?lang=US&amp;category=News&amp;page=2"',
                news_page,
            )
            self.assertIn(f'href="/article/{older_id}"', news_page)
            self.assertNotIn("River story", news_page)
            self.assertNotIn("繁中標題", news_page)

            ignored = client.get("/articles?category=Contact&page=abc").get_data(as_text=True)
            self.assertIn(f'rel="canonical" href="{JOURNAL}/articles"', ignored)
            self.assertIn("繁中標題", ignored)
            self.assertNotIn("Secret note", ignored)

            newest = client.get(f"/article/{newest_id}").get_data(as_text=True)
            self.assertIn('href="/articles"', newest)
            self.assertIn(">All articles</a>", newest)
            self.assertIn(f'href="/article/{zh_id}"', newest)
            self.assertIn("Previous article: 繁中標題", newest)
            self.assertIn(f'href="/article/{middle_id}"', newest)
            self.assertIn("Next article: Middle bulletin", newest)
            self.assertIn(f'rel="canonical" href="{JOURNAL}/article/{newest_id}"', newest)

            first = client.get(f"/article/{zh_id}").get_data(as_text=True)
            self.assertNotIn("Previous article", first)
            self.assertIn("Next article: Newest picnic", first)

            last = client.get(f"/article/{event_id}").get_data(as_text=True)
            self.assertIn("Previous article: Older news", last)
            self.assertNotIn("Next article", last)
            self.assertEqual(client.get(f"/article/{contact_id}").status_code, 404)
            self.assertEqual(client.get(f"/article/{draft_id}").status_code, 404)
            self.assertEqual(client.get(f"/article/{other_id}").status_code, 404)

            sitemap = client.get("/sitemap.xml").get_data(as_text=True)
            self.assertIn(f"<loc>{JOURNAL}/articles</loc>", sitemap)
            for article_id in (zh_id, newest_id, middle_id, story_id, older_id, event_id):
                self.assertIn(f"<loc>{JOURNAL}/article/{article_id}</loc>", sitemap)
            for article_id in (contact_id, draft_id, other_id):
                self.assertNotIn(f"/article/{article_id}", sitemap)

            switched = client.get("/setL10N", query_string={"lang": "繁中", "page": "articles"})
            self.assertEqual(switched.status_code, 302)
            self.assertTrue(switched.headers["Location"].endswith("/articles"))
            with client.session_transaction() as sess:
                sess["current_lang"] = "繁中"
            traditional = client.get("/articles").get_data(as_text=True)
            self.assertIn('<h1 class="mb-3">文章</h1>', traditional)
            self.assertIn("家族期刊已發表的文章，由新到舊。", traditional)
            self.assertIn(">文章</a>", traditional)
            back = client.get(f"/article/{zh_id}").get_data(as_text=True)
            self.assertIn(">所有文章</a>", back)
            self.assertIn("下一篇: Newest picnic", back)
        finally:
            ops_svr.ARTICLES_PER_PAGE = saved_page_size

    def _in_language(self, page):
        match = re.search(
            r'<script type="application/ld\+json">(.*?)</script>',
            page,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        graph = json.loads(match.group(1))["@graph"]
        website = next(node for node in graph if node.get("@type") == "WebSite" or node.get("@type") == ["WebSite", "Organization"])
        return website["inLanguage"]

    def test_article_nav_has_a_unique_landmark_label(self):
        article_id = dbm.add_or_update_article({
            "title": "Picnic film",
            "content": "Watch the picnic",
            "category": "News",
            "author": "Ada",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        ops_svr.init_globals()
        client = ops_svr.app.test_client()
        with client.session_transaction() as sess:
            sess["current_lang"] = "US"
        page = client.get(f"/article/{article_id}").get_data(as_text=True)
        self.assertIn('<nav class="article-nav"', page)
        self.assertIn('aria-label="Article navigation"', page)
        self.assertEqual(page.count('aria-label="Article navigation"'), 1)
        nav = re.search(r'<nav class="navbar\b[^>]*>', page)
        self.assertIsNotNone(nav)
        self.assertNotIn("aria-label=", nav.group(0))
        markup = (ROOT / "templates" / "article.html").read_text(encoding="utf-8")
        self.assertIn('aria-label="{{ articles_nav or \'Article navigation\' }}"', markup)

        zh_client = ops_svr.app.test_client()
        with zh_client.session_transaction() as sess:
            sess["current_lang"] = "繁中"
        traditional = zh_client.get(f"/article/{article_id}").get_data(as_text=True)
        self.assertIn('aria-label="Article navigation"', traditional)

    def test_articles_lang_filter_sets_crawler_language(self):
        dbm.add_or_update_article({
            "title": "繁中標題",
            "content": "傳統中文摘要",
            "category": "News",
            "author": "Ada",
            "source": "Letter",
            "l10n": "繁中",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        dbm.add_or_update_article({
            "title": "Newest picnic",
            "content": "Hello family picnic",
            "category": "News",
            "author": "Ada",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        ops_svr.init_globals()
        client = ops_svr.app.test_client()
        with client.session_transaction() as sess:
            sess["current_lang"] = "US"

        unfiltered = client.get("/articles").get_data(as_text=True)
        self.assertIn('<html lang="en">', unfiltered)
        self.assertIn('property="og:locale" content="en_US"', unfiltered)
        self.assertEqual(self._in_language(unfiltered), "en")
        self.assertIn("Your Language", unfiltered)

        filtered = client.get("/articles?lang=繁中").get_data(as_text=True)
        self.assertIn('<html lang="zh-Hant">', filtered)
        self.assertIn('property="og:locale" content="zh_TW"', filtered)
        self.assertEqual(self._in_language(filtered), "zh-Hant")
        self.assertIn("Your Language", filtered)
        self.assertNotIn("您的語言", filtered)
        self.assertIn("繁中標題", filtered)
        self.assertNotIn("Newest picnic", filtered)

        alias = client.get("/articles?lang=zh-Hant").get_data(as_text=True)
        self.assertIn('<html lang="zh-Hant">', alias)
        self.assertIn('property="og:locale" content="zh_TW"', alias)
        self.assertEqual(self._in_language(alias), "zh-Hant")

        english = client.get("/articles?lang=us").get_data(as_text=True)
        self.assertIn('<html lang="en">', english)
        self.assertIn('property="og:locale" content="en_US"', english)
        self.assertEqual(self._in_language(english), "en")

        ignored = client.get("/articles?lang=no-such").get_data(as_text=True)
        self.assertIn('<html lang="en">', ignored)
        self.assertIn('property="og:locale" content="en_US"', ignored)
        self.assertEqual(self._in_language(ignored), "en")

        zh_client = ops_svr.app.test_client()
        with zh_client.session_transaction() as sess:
            sess["current_lang"] = "繁中"
        visitor = zh_client.get("/articles").get_data(as_text=True)
        self.assertIn('<html lang="zh-Hant">', visitor)
        self.assertIn('property="og:locale" content="zh_TW"', visitor)
        self.assertEqual(self._in_language(visitor), "zh-Hant")
        self.assertIn("您的語言", visitor)

        switched = zh_client.get("/articles?lang=US").get_data(as_text=True)
        self.assertIn('<html lang="en">', switched)
        self.assertIn('property="og:locale" content="en_US"', switched)
        self.assertEqual(self._in_language(switched), "en")
        self.assertIn("您的語言", switched)
        self.assertNotIn("Your Language", switched)

        home = client.get("/").get_data(as_text=True)
        self.assertIn('<html lang="en">', home)
        self.assertEqual(self._in_language(home), "en")

    def test_articles_out_of_range_page_redirects(self):
        from datetime import datetime, timedelta

        now = datetime.now().replace(microsecond=0)

        def add(title, hours, category="News", l10n="US"):
            return dbm.add_or_update_article({
                "title": title,
                "content": title,
                "category": category,
                "author": "Ada",
                "source": "Letter",
                "l10n": l10n,
                "updated_at": (now - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S"),
                "is_censored": dbm.Article_State["approved"],
            }, family_id=1)

        add("Newest picnic", 1)
        add("Middle bulletin", 2)
        add("Older news", 3)
        add("Town gathering", 4)
        add("River story", 5, category="Story")
        add("繁中標題", 0, l10n="繁中")
        ops_svr.init_globals()
        saved_page_size = ops_svr.ARTICLES_PER_PAGE
        ops_svr.ARTICLES_PER_PAGE = 2
        try:
            client = ops_svr.app.test_client()
            with client.session_transaction() as sess:
                sess["current_lang"] = "US"

            listing = client.get("/articles")
            self.assertEqual(listing.status_code, 200)
            self.assertIn("Page 1 of 3", listing.get_data(as_text=True))

            last = client.get("/articles?page=3")
            self.assertEqual(last.status_code, 200)
            self.assertIn(
                f'rel="canonical" href="{JOURNAL}/articles?page=3"',
                last.get_data(as_text=True),
            )

            overflow = client.get("/articles?page=5")
            self.assertEqual(overflow.status_code, 301)
            self.assertTrue(overflow.headers["Location"].endswith("/articles?page=3"))

            filtered = client.get("/articles?lang=US&category=news&page=9")
            self.assertEqual(filtered.status_code, 301)
            location = filtered.headers["Location"]
            self.assertIn("lang=US", location)
            self.assertIn("category=News", location)
            self.assertIn("page=2", location)
            self.assertNotIn("page=9", location)

            stories = client.get("/articles?category=Story&page=4")
            self.assertEqual(stories.status_code, 301)
            self.assertTrue(stories.headers["Location"].endswith("/articles?category=Story"))
            self.assertNotIn("page=", stories.headers["Location"])

            traditional = client.get("/articles?lang=繁中&page=8")
            self.assertEqual(traditional.status_code, 301)
            self.assertIn("lang=", traditional.headers["Location"])
            self.assertNotIn("page=", traditional.headers["Location"])

            invalid = client.get("/articles?page=abc")
            self.assertEqual(invalid.status_code, 200)
            self.assertIn(
                f'rel="canonical" href="{JOURNAL}/articles"',
                invalid.get_data(as_text=True),
            )
            zero = client.get("/articles?page=0")
            self.assertEqual(zero.status_code, 200)
            self.assertIn(
                f'rel="canonical" href="{JOURNAL}/articles"',
                zero.get_data(as_text=True),
            )
            negative = client.get("/articles?page=-2")
            self.assertEqual(negative.status_code, 200)
            self.assertIn(
                f'rel="canonical" href="{JOURNAL}/articles"',
                negative.get_data(as_text=True),
            )
        finally:
            ops_svr.ARTICLES_PER_PAGE = saved_page_size

    def test_editor_login_is_indexable_and_links_the_portal_reset(self):
        app = ops_artHttp.create_app(1)
        app.config["TESTING"] = True
        client = app.test_client()
        with patch.dict(os.environ, {
            "FT_SVR": "https://portal.test",
            "ART_HTTP_URL": "https://editor.test",
            "OPS_SVR": "https://journal.test",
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
        self.assertIn('property="og:image" content="https://editor.test/static/og-cover.png"', body)
        self.assertIn('name="twitter:card" content="summary_large_image"', body)
        self.assertIn('name="twitter:title"', body)
        self.assertIn('name="twitter:image" content="https://editor.test/static/og-cover.png"', body)
        self.assertIn('href="https://portal.test/?forgot=1"', body)
        self.assertIn("Forgot password?", body)
        self.assertIn("application/ld+json", body)
        ld_match = re.search(
            r'<script type="application/ld\+json">(.*?)</script>',
            body,
            re.DOTALL,
        )
        self.assertIsNotNone(ld_match)
        structured = json.loads(ld_match.group(1))
        self.assertEqual(structured["@type"], "WebApplication")
        self.assertEqual(structured["name"], "FamilyTrees Article Editor")
        self.assertEqual(structured["url"], "https://editor.test/login")
        self.assertIn("FamilyTrees article editor", structured["description"])
        self.assertIn('href="https://journal.test/privacy"', body)
        self.assertIn('href="https://journal.test/contact"', body)
        self.assertIn(">Privacy</a>", body)
        self.assertIn(">Contact</a>", body)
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

    def test_article_language_group_and_motto(self):
        """Article 237's case: the row language, not the crawler's, is html lang."""
        blob = "https://github.com/mkaoy2k/fTrees/blob/main/cover.png?raw=true"
        raw = "https://raw.githubusercontent.com/mkaoy2k/fTrees/main/cover.png"
        os.environ["FT_SVR"] = "https://portal.test"
        ops_svr.init_globals()
        self.assertEqual(ops_svr.ft_svr, "https://portal.test")
        zh_id = dbm.add_or_update_article({
            "title": "非英文",
            "content": "繁中正文",
            "category": "News",
            "author": "Ada",
            "source": "Letter",
            "l10n": "繁中",
            "image_url": blob,
            "is_censored": dbm.Article_State["approved"],
            "translation_group": 50,
        }, family_id=1)
        en_id = dbm.add_or_update_article({
            "title": "English twin",
            "content": "English body",
            "category": "Story",
            "author": "Bea",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        ja_id = dbm.add_or_update_article({
            "title": "日本語の双子",
            "content": "日本語の本文",
            "category": "Events",
            "author": "Cy",
            "source": "Letter",
            "l10n": "日本語",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        draft_id = dbm.add_or_update_article({
            "title": "Draft twin",
            "content": "Not ready",
            "category": "News",
            "author": "Dee",
            "source": "Letter",
            "l10n": "German",
            "is_censored": dbm.Article_State["pending"],
        }, family_id=1)
        contact_id = dbm.add_or_update_article({
            "title": "Private twin",
            "content": "Call me",
            "category": "Contact",
            "author": "Eve",
            "source": "Letter",
            "l10n": "French",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        other_id = dbm.add_or_update_article({
            "title": "Other house twin",
            "content": "Hidden",
            "category": "News",
            "author": "Fay",
            "source": "Letter",
            "l10n": "한국어",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=2)
        self.assertIsNotNone(zh_id)
        self.assertEqual(dbm.list_translation_group(1, 50), [])
        self.assertNotIn("translation_group", dbm.get_table_columns(dbm.db_tables["articles"]))

        client = ops_svr.app.test_client()
        with client.session_transaction() as sess:
            sess["current_lang"] = "US"
        article = client.get(f"/article/{zh_id}")
        body = article.get_data(as_text=True)
        self.assertEqual(article.status_code, 200)
        self.assertIn('<html lang="zh-Hant">', body)
        self.assertIn('<article lang="zh-Hant">', body)
        self.assertIn("Your Language", body)
        self.assertNotIn("您的語言", body)
        self.assertIn('property="og:locale" content="zh_TW"', body)
        self.assertIn('"inLanguage":"zh-Hant"', body)
        self.assertIn(f'property="og:image" content="{raw}"', body)
        self.assertIn(f'"image":"{raw}"', body)
        stored = dbm.get_article_byId(zh_id, family_id=1)
        created = stored["created_at"]
        published = created.strftime("%Y-%m-%d") if hasattr(created, "strftime") else str(created)[:10]
        self.assertIn(f'"datePublished":"{published}"', body)
        self.assertIn('"dateModified":"', body)
        self.assertIn(f'rel="alternate" hreflang="zh-Hant" href="{JOURNAL}/article/{zh_id}"', body)
        self.assertIn(f'rel="alternate" hreflang="x-default" href="{JOURNAL}/article/{zh_id}"', body)
        self.assertEqual(body.count('rel="alternate"'), 2)
        self.assertIn('href="https://portal.test"', body)
        self.assertIn(">The Owon Kaos Family</a>", body)

        zh_client = ops_svr.app.test_client()
        with zh_client.session_transaction() as sess:
            sess["current_lang"] = "繁中"
        same = zh_client.get(f"/article/{zh_id}").get_data(as_text=True)
        self.assertIn('<html lang="zh-Hant">', same)
        self.assertIn("<article>", same)
        self.assertNotIn("<article lang=", same)
        self.assertIn("您的語言", same)
        self.assertNotIn("Your Language", same)

        previous = ops_svr.ft_svr
        ops_svr.ft_svr = ""
        try:
            empty = client.get(f"/article/{zh_id}").get_data(as_text=True)
        finally:
            ops_svr.ft_svr = previous
        self.assertNotIn('href=""', empty)
        self.assertNotIn('class="btn btn-primary" target="_blank"', empty)
        self.assertNotIn(">The Owon Kaos Family</a>", empty)

        table = dbm.quote_ident(dbm.db_tables["articles"])
        grouped_ids = [zh_id, en_id, ja_id, draft_id, contact_id, other_id]
        marks = ", ".join(["%s"] * len(grouped_ids))
        with dbm.get_db_connection() as conn:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN translation_group INTEGER")
            conn.execute(
                f"UPDATE {table} SET translation_group = %s WHERE id IN ({marks})",
                (50, *grouped_ids),
            )
        siblings = dbm.list_translation_group(1, 50)
        self.assertEqual([row["id"] for row in siblings], [zh_id, en_id, ja_id])
        grouped = client.get(f"/article/{zh_id}").get_data(as_text=True)
        self.assertIn(f'rel="alternate" hreflang="zh-Hant" href="{JOURNAL}/article/{zh_id}"', grouped)
        self.assertIn(f'rel="alternate" hreflang="en" href="{JOURNAL}/article/{en_id}"', grouped)
        self.assertIn(f'rel="alternate" hreflang="ja" href="{JOURNAL}/article/{ja_id}"', grouped)
        self.assertIn(f'rel="alternate" hreflang="x-default" href="{JOURNAL}/article/{en_id}"', grouped)
        self.assertEqual(grouped.count('rel="alternate"'), 4)
        self.assertNotIn(f"/article/{draft_id}", grouped)
        self.assertNotIn(f"/article/{contact_id}", grouped)
        self.assertNotIn(f"/article/{other_id}", grouped)
        self.assertNotIn('hreflang="de"', grouped)
        self.assertNotIn('hreflang="fr"', grouped)
        self.assertNotIn('hreflang="ko"', grouped)

        solo_id = dbm.add_or_update_article({
            "title": "Solo",
            "content": "Alone",
            "category": "FAQ",
            "author": "Ada",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        solo = client.get(f"/article/{solo_id}").get_data(as_text=True)
        self.assertIn('<html lang="en">', solo)
        self.assertIn("<article>", solo)
        self.assertNotIn("<article lang=", solo)
        self.assertIn(f'rel="alternate" hreflang="en" href="{JOURNAL}/article/{solo_id}"', solo)
        self.assertIn(f'rel="alternate" hreflang="x-default" href="{JOURNAL}/article/{solo_id}"', solo)
        self.assertEqual(solo.count('rel="alternate"'), 2)
        self.assertIn("Your Language", solo)
        self.assertNotIn("您的語言", solo)


    def assert_mailto_links_wrapped(self, page):
        links = re.findall(r"<a\b[^>]*mailto:[^>]*>.*?</a>", page, re.IGNORECASE | re.DOTALL)
        self.assertTrue(links, "expected at least one mailto: link")
        for link in links:
            self.assertIn("<!--email_off-->" + link + "<!--/email_off-->", page)
        self.assertEqual(page.count("<!--email_off-->"), len(links))
        self.assertEqual(page.count("<!--/email_off-->"), len(links))

    def test_template_mailto_links_are_wrapped_for_cloudflare(self):
        client = ops_svr.app.test_client()
        for path in ("/contact", "/privacy", "/terms"):
            with self.subTest(path=path):
                response = client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assert_mailto_links_wrapped(response.get_data(as_text=True))

    def test_article_mailto_links_from_the_database_are_wrapped(self):
        link = (
            '<a href="mailto:mkaoy2k@example.com" target="_blank" '
            'rel="noopener noreferrer">Michael Kao</a>'
        )
        article_id = dbm.add_or_update_article({
            "title": "Created by",
            "content": "<p>Created by " + link + "</p>",
            "category": "About",
            "author": "Tester",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        self.assertIsNotNone(article_id)
        client = ops_svr.app.test_client()
        with client.session_transaction() as sess:
            sess["current_lang"] = "US"
        article = client.get(f"/article/{article_id}")
        self.assertEqual(article.status_code, 200)
        page = article.get_data(as_text=True)
        self.assertIn("<p>Created by <!--email_off-->" + link + "<!--/email_off--></p>", page)
        self.assert_mailto_links_wrapped(page)

        stored = dbm.get_article_byId(article_id, family_id=1)
        self.assertIsNotNone(stored)
        self.assertIn(link, stored["content"])
        self.assertNotIn("email_off", stored["content"])

        story_id = dbm.add_or_update_article({
            "title": "Story credit",
            "content": "<p>Created by " + link + "</p>",
            "category": "Story",
            "author": "Tester",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        self.assertIsNotNone(story_id)
        ops_svr.init_globals()
        home = client.get("/")
        self.assertEqual(home.status_code, 200)
        home_page = home.get_data(as_text=True)
        self.assertIn("Story credit", home_page)
        self.assert_mailto_links_wrapped(home_page)

        robots = client.get("/robots.txt")
        self.assertNotIn("email_off", robots.get_data(as_text=True))


def _session_cookie_secure(response):
    headers = response.headers.getlist("Set-Cookie")
    matched = [header for header in headers if header.startswith("session=")]
    if not matched:
        raise AssertionError(f"missing session cookie in {headers!r}")
    parts = [part.strip().lower() for part in matched[0].split(";")]
    return "secure" in parts[1:]


class EditorPublicSurfaceTests(unittest.TestCase):
    """robots.txt, favicon, real 404s, and the session cookie Secure flag.

    The CSRF token lives in the session cookie. Secure=True on local HTTP
    drops that cookie and login fails. These cases are the two decisions.
    """

    def setUp(self):
        self.app = ops_artHttp.create_app(1)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def test_robots_favicon_and_unknown_paths_are_public(self):
        with patch.dict(os.environ, {"ART_HTTP_URL": "https://editor.test"}, clear=False):
            robots = self.client.get("/robots.txt")
            sitemap_response = self.client.get("/sitemap.xml")
            expected_robots = seo.editor_robots_txt()
        robots_body = robots.get_data(as_text=True)
        self.assertEqual(robots.status_code, 200)
        self.assertEqual(robots.content_type, "text/plain; charset=utf-8")
        self.assertEqual(robots.headers["Content-Type"].lower().count("charset"), 1)
        self.assertEqual(robots_body, expected_robots)
        self.assertIn("User-agent: *", robots_body)
        self.assertIn("Allow: /", robots_body)
        self.assertIn("Sitemap: https://editor.test/sitemap.xml", robots_body)
        self.assertEqual(robots.headers["Cache-Control"], "public, max-age=300")

        sitemap = sitemap_response.get_data(as_text=True)
        self.assertEqual(sitemap_response.status_code, 200)
        self.assertEqual(sitemap_response.content_type, "application/xml; charset=utf-8")
        self.assertEqual(sitemap_response.headers["Content-Type"].lower().count("charset"), 1)
        self.assertEqual(sitemap_response.headers["Cache-Control"], "public, max-age=300")
        self.assertFalse(sitemap_response.headers.get("Location"))
        root = ET.fromstring(sitemap)
        self.assertTrue(root.tag.endswith("urlset"))
        locs = [node.text for node in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        self.assertEqual(locs, ["https://editor.test/login"])
        self.assertIn("<loc>https://editor.test/login</loc>", sitemap)

        icon = self.client.get("/favicon.ico")
        self.assertEqual(icon.status_code, 200)
        self.assertIn("image/x-icon", icon.content_type)
        self.assertTrue(icon.data.startswith(b"\x00\x00\x01\x00"))
        icon.close()

        cover = self.client.get("/static/og-cover.png")
        self.assertEqual(cover.status_code, 200)
        self.assertTrue(cover.data.startswith(b"\x89PNG"))
        cover.close()

        missing = self.client.get("/this-page-does-not-exist")
        self.assertEqual(missing.status_code, 404)
        self.assertNotIn("login", missing.headers.get("Location", ""))
        posted = self.client.post("/this-page-does-not-exist")
        self.assertEqual(posted.status_code, 404)

        home = self.client.get("/")
        self.assertEqual(home.status_code, 302)
        self.assertIn("/login", home.headers["Location"])
        denied = self.client.post("/", data={"action": "save"})
        self.assertEqual(denied.status_code, 401)

    def test_local_http_session_cookie_is_not_secure_and_the_form_posts(self):
        env = {"ART_HTTP_URL": "https://db.ftrees.app"}
        with patch.dict(os.environ, env, clear=False):
            page = self.client.get("/login", base_url="http://127.0.0.1:8502")
            self.assertFalse(_session_cookie_secure(page))
            token = re.search(
                r'name="csrf_token" value="([^"]+)"',
                page.get_data(as_text=True),
            ).group(1)
            posted = self.client.post(
                "/login",
                base_url="http://127.0.0.1:8502",
                data={"email": "", "password": "", "csrf_token": token},
            )
        self.assertEqual(posted.status_code, 200)
        self.assertIn(ops_artHttp.LOGIN_REQUIRED, posted.get_data(as_text=True))
        self.assertNotIn("form expired", posted.get_data(as_text=True).lower())

        localhost = self.app.test_client()
        with patch.dict(os.environ, env, clear=False):
            page = localhost.get("/login", base_url="http://localhost:8502")
        self.assertFalse(_session_cookie_secure(page))

    def test_https_request_and_public_host_set_a_secure_session_cookie(self):
        https_env = {"ART_HTTP_URL": "https://db.ftrees.app"}
        cases = (
            ("http://127.0.0.1:8502", {"X-Forwarded-Proto": "https"}, https_env),
            ("http://127.0.0.1:8502", {"Forwarded": "for=1.2.3.4;proto=https"}, https_env),
            ("http://127.0.0.1:8502", {"CF-Visitor": '{"scheme":"https"}'}, https_env),
            ("https://127.0.0.1:8502", {}, https_env),
            ("http://db.ftrees.app", {}, https_env),
        )
        for base_url, headers, env in cases:
            with self.subTest(base_url=base_url, headers=sorted(headers)):
                client = self.app.test_client()
                with patch.dict(os.environ, env, clear=False):
                    page = client.get("/login", base_url=base_url, headers=headers)
                self.assertTrue(_session_cookie_secure(page))

        plain = self.app.test_client()
        with patch.dict(os.environ, {"ART_HTTP_URL": "http://127.0.0.1:8502"}, clear=False):
            page = plain.get("/login", base_url="http://db.ftrees.app")
        self.assertFalse(_session_cookie_secure(page))

        client = self.app.test_client()
        with patch.dict(os.environ, https_env, clear=False):
            page = client.get("/login", base_url="https://db.ftrees.app")
            self.assertTrue(_session_cookie_secure(page))
            token = re.search(
                r'name="csrf_token" value="([^"]+)"',
                page.get_data(as_text=True),
            ).group(1)
            posted = client.post(
                "/login",
                base_url="https://db.ftrees.app",
                headers={"Referer": "https://db.ftrees.app/login"},
                data={"email": "", "password": "", "csrf_token": token},
            )
        self.assertEqual(posted.status_code, 200)
        self.assertIn(ops_artHttp.LOGIN_REQUIRED, posted.get_data(as_text=True))
