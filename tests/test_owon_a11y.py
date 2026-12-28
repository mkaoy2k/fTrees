"""Owon journal accessibility: contrast, headings, skip link, feedback H1, and in-text links."""
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("FAMILY_ID", "1")
os.environ.setdefault("FLASK_SECRET_KEY", "owon-a11y-test")
os.environ.setdefault("LOGGING", "ERROR")
os.environ.setdefault("L10N", "US")
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_NAME", "ftrees_test")
os.environ.setdefault("DB_USER", "ftrees")
os.environ.setdefault("DB_PASSWORD", "ftrees")

CSS = (ROOT / "static" / "main.css").read_text(encoding="utf-8")
LAYOUT = (ROOT / "templates" / "layout.html").read_text(encoding="utf-8")
HOME = (ROOT / "templates" / "home.html").read_text(encoding="utf-8")
FEEDBACK = (ROOT / "templates" / "feedback.html").read_text(encoding="utf-8")
ABOUT = (ROOT / "templates" / "about.html").read_text(encoding="utf-8")
FAQ = (ROOT / "templates" / "faq.html").read_text(encoding="utf-8")

STEEL = "#5f788a"
NAV_LINK = "#ffffff"
BODY_LINK = "#0056b3"
BODY_LINK_HOVER = "#004085"
BODY_TEXT = "#333333"
WHITE = "#ffffff"
PAGE = "#fafafa"
CARD = "#ffffff"
KHAKI = "#e8e4a7"
BTN_PRIMARY = "#0069d9"
BTN_PRIMARY_HOVER = "#0062cc"
BTN_PRIMARY_ACTIVE = "#005cbf"
FOOTER_MUTED = "#666666"
AUTHOR = "#5f6b6c"
FEEDBACK_LABEL = "#333333"
FEEDBACK_HELPER = "#495057"
FEEDBACK_SUBMIT = "#0c5460"
AA_NORMAL = 4.5


def _channel(value):
    value = value / 255
    if value <= 0.04045:
        return value / 12.92
    return ((value + 0.055) / 1.055) ** 2.4


def relative_luminance(color):
    hex_color = color.lstrip("#")
    red = int(hex_color[0:2], 16)
    green = int(hex_color[2:4], 16)
    blue = int(hex_color[4:6], 16)
    return 0.2126 * _channel(red) + 0.7152 * _channel(green) + 0.0722 * _channel(blue)


def contrast_ratio(foreground, background):
    lighter = max(relative_luminance(foreground), relative_luminance(background))
    darker = min(relative_luminance(foreground), relative_luminance(background))
    return (lighter + 0.05) / (darker + 0.05)


def heading_levels(html):
    return [int(level) for level in re.findall(r"<h([1-6])\b", html, flags=re.IGNORECASE)]


def assert_heading_hierarchy(test, html, source):
    levels = heading_levels(html)
    test.assertTrue(levels, f"{source} has no headings")
    test.assertEqual(levels[0], 1, f"{source} must start with h1, got {levels}")
    previous = levels[0]
    for level in levels[1:]:
        test.assertLessEqual(
            level,
            previous + 1,
            f"{source} skips from h{previous} to h{level}: {levels}",
        )
        previous = level


class ContrastMathTests(unittest.TestCase):
    def test_navbar_and_body_link_pairs_meet_wcag_aa(self):
        self.assertGreaterEqual(contrast_ratio("#cbd5db", STEEL), 3.0)
        self.assertLess(contrast_ratio("#cbd5db", STEEL), AA_NORMAL)
        self.assertGreaterEqual(contrast_ratio("#007bff", WHITE), 3.9)
        self.assertLess(contrast_ratio("#007bff", WHITE), AA_NORMAL)

        self.assertAlmostEqual(contrast_ratio(NAV_LINK, STEEL), 4.625, places=3)
        self.assertGreaterEqual(contrast_ratio(NAV_LINK, STEEL), AA_NORMAL)
        self.assertAlmostEqual(contrast_ratio("#0b5ed7", WHITE), 5.839, places=3)
        self.assertLess(contrast_ratio("#0b5ed7", KHAKI), AA_NORMAL)
        self.assertAlmostEqual(contrast_ratio(BODY_LINK, WHITE), 7.042, places=3)
        self.assertGreaterEqual(contrast_ratio(BODY_LINK, WHITE), AA_NORMAL)
        self.assertGreaterEqual(contrast_ratio(BODY_LINK, PAGE), AA_NORMAL)
        self.assertGreaterEqual(contrast_ratio(BODY_LINK, CARD), AA_NORMAL)
        self.assertAlmostEqual(contrast_ratio(BODY_LINK, KHAKI), 5.394, places=3)
        self.assertGreaterEqual(contrast_ratio(BODY_LINK, KHAKI), AA_NORMAL)
        self.assertGreaterEqual(contrast_ratio(BODY_LINK_HOVER, WHITE), AA_NORMAL)
        self.assertGreaterEqual(contrast_ratio(BODY_LINK_HOVER, PAGE), AA_NORMAL)
        self.assertGreaterEqual(contrast_ratio(BODY_LINK_HOVER, KHAKI), AA_NORMAL)

    def test_in_text_link_color_cannot_meet_contrast_against_body_text(self):
        self.assertAlmostEqual(contrast_ratio(BODY_LINK, BODY_TEXT), 1.794, places=3)
        self.assertLess(contrast_ratio(BODY_LINK, BODY_TEXT), 3.0)
        self.assertGreaterEqual(contrast_ratio(BODY_LINK, WHITE), AA_NORMAL)

    def test_remaining_owon_contrast_pairs_meet_wcag_aa(self):
        self.assertAlmostEqual(contrast_ratio(WHITE, "#007bff"), 3.979, places=3)
        self.assertLess(contrast_ratio(WHITE, "#007bff"), AA_NORMAL)
        self.assertAlmostEqual(contrast_ratio(WHITE, BTN_PRIMARY), 5.221, places=3)
        self.assertGreaterEqual(contrast_ratio(WHITE, BTN_PRIMARY), AA_NORMAL)
        self.assertGreaterEqual(contrast_ratio(WHITE, BTN_PRIMARY_HOVER), AA_NORMAL)
        self.assertGreaterEqual(contrast_ratio(WHITE, BTN_PRIMARY_ACTIVE), AA_NORMAL)

        self.assertAlmostEqual(contrast_ratio("#999999", PAGE), 2.730, places=3)
        self.assertLess(contrast_ratio("#999999", PAGE), AA_NORMAL)
        self.assertAlmostEqual(contrast_ratio(FOOTER_MUTED, PAGE), 5.501, places=3)
        self.assertGreaterEqual(contrast_ratio(FOOTER_MUTED, PAGE), AA_NORMAL)

        self.assertAlmostEqual(contrast_ratio("#7f8c8d", PAGE), 3.332, places=3)
        self.assertLess(contrast_ratio("#7f8c8d", PAGE), AA_NORMAL)
        self.assertAlmostEqual(contrast_ratio(AUTHOR, PAGE), 5.286, places=3)
        self.assertGreaterEqual(contrast_ratio(AUTHOR, PAGE), AA_NORMAL)
        self.assertGreaterEqual(contrast_ratio(AUTHOR, WHITE), AA_NORMAL)

        self.assertAlmostEqual(contrast_ratio("#958ec0", KHAKI), 2.329, places=3)
        self.assertLess(contrast_ratio("#958ec0", KHAKI), AA_NORMAL)
        self.assertGreaterEqual(contrast_ratio(FEEDBACK_LABEL, KHAKI), AA_NORMAL)
        self.assertAlmostEqual(contrast_ratio("#6c757d", KHAKI), 3.592, places=3)
        self.assertLess(contrast_ratio("#6c757d", KHAKI), AA_NORMAL)
        self.assertAlmostEqual(contrast_ratio(FEEDBACK_HELPER, KHAKI), 6.263, places=3)
        self.assertGreaterEqual(contrast_ratio(FEEDBACK_HELPER, KHAKI), AA_NORMAL)
        self.assertAlmostEqual(contrast_ratio("#17a2b8", KHAKI), 2.332, places=3)
        self.assertLess(contrast_ratio("#17a2b8", KHAKI), AA_NORMAL)
        self.assertAlmostEqual(contrast_ratio(FEEDBACK_SUBMIT, KHAKI), 6.559, places=3)
        self.assertGreaterEqual(contrast_ratio(FEEDBACK_SUBMIT, KHAKI), AA_NORMAL)
        self.assertGreaterEqual(contrast_ratio(WHITE, FEEDBACK_SUBMIT), AA_NORMAL)


class StylesheetContrastTests(unittest.TestCase):
    def test_navbar_links_use_white_on_steel(self):
        self.assertIn("background-color: #5f788a;", CSS)
        self.assertNotIn("#cbd5db", CSS)
        self.assertRegex(
            CSS,
            r"\.site-header \.navbar-nav \.nav-link,\s*"
            r"\.site-header \.navbar-nav \.nav-link:visited,\s*"
            r"\.site-header \.navbar-nav \.nav-link\.active \{\s*"
            r"color: #ffffff;",
        )
        self.assertIn(".site-header .navbar-nav .nav-link:hover", CSS)
        self.assertIn(".site-header .navbar-nav .nav-link:focus", CSS)

    def test_body_and_article_nav_links_use_aa_blue(self):
        self.assertRegex(CSS, r"(?m)^a \{\s*color: #0056b3;")
        self.assertIn(".article-nav a", CSS)
        self.assertIn(".content-block a", CSS)
        self.assertRegex(
            CSS,
            r"\.article-nav a,\s*\.content-block a,\s*\.article-content a \{\s*"
            r"color: #0056b3;",
        )
        self.assertNotRegex(CSS, r"(?m)^a \{\s*color: #007bff;")
        self.assertNotIn("#0b5ed7", CSS)

    def test_in_text_links_are_underlined_without_changing_chrome(self):
        self.assertRegex(
            CSS,
            r"\.content-block a,\s*"
            r"\.article-content a,\s*"
            r"\.article-nav a,\s*"
            r"\.articles-pager a,\s*"
            r"main p a \{\s*"
            r"text-decoration: underline;\s*"
            r"text-underline-offset: 0\.15em;",
        )
        self.assertRegex(
            CSS,
            r"\.site-header a,\s*"
            r"footer a,\s*"
            r"a\.btn,\s*"
            r"a\.btn:hover,\s*"
            r"a\.btn:focus \{\s*"
            r"text-decoration: none;",
        )
        self.assertIn(".site-header .navbar-nav .nav-link:hover", CSS)
        self.assertNotRegex(CSS, r"(?m)^a \{\s*[^}]*text-decoration: underline;")

    def test_primary_buttons_use_aa_blue_in_each_state(self):
        self.assertRegex(
            CSS,
            r"\.btn-primary,\s*"
            r"\.btn-primary:disabled,\s*"
            r"\.btn-primary\.disabled \{\s*"
            r"color: #ffffff;\s*"
            r"background-color: #0069d9;",
        )
        self.assertRegex(
            CSS,
            r"\.btn-primary:hover,\s*"
            r"\.btn-primary:focus,\s*"
            r"\.btn-primary\.focus \{\s*"
            r"color: #ffffff;\s*"
            r"background-color: #0062cc;",
        )
        self.assertIn("background-color: #005cbf;", CSS)
        self.assertNotRegex(CSS, r"\.btn-primary[^{]*\{[^}]*background-color: #007bff;")

    def test_skip_link_is_hidden_until_focused(self):
        self.assertIn(".skip-link {", CSS)
        self.assertIn("left: -10000px;", CSS)
        self.assertIn(".skip-link:focus", CSS)
        self.assertIn(".skip-link:focus-visible", CSS)
        self.assertRegex(
            CSS,
            r"\.skip-link:focus,\s*\.skip-link:focus-visible \{[^}]*left: 0\.75rem;",
        )
        self.assertIn("#main-content {", CSS)
        self.assertIn("scroll-margin-top: 6rem;", CSS)


class TemplateAccessibilityTests(unittest.TestCase):
    def test_layout_has_skip_link_and_main_landmark(self):
        body_at = LAYOUT.index("<body>")
        skip_at = LAYOUT.index('<a class="skip-link" href="#main-content">Skip to content</a>')
        header_at = LAYOUT.index('<header class="site-header">')
        main_at = LAYOUT.index('<main id="main-content" role="main" class="container" tabindex="-1">')
        self.assertLess(body_at, skip_at)
        self.assertLess(skip_at, header_at)
        self.assertLess(header_at, main_at)
        self.assertEqual(LAYOUT.count('id="main-content"'), 1)
        self.assertIn('onchange="window.location.href=this.value"', LAYOUT)
        self.assertIn("color: #5f6b6c;", LAYOUT)
        self.assertNotIn(".author {\n            text-align: right;\n            color: #7f8c8d;", LAYOUT)
        self.assertIn('color: #666;">', LAYOUT)
        self.assertNotIn("color: #999;", LAYOUT)
        self.assertNotIn("<h5>", LAYOUT)
        self.assertIn('<h2> {{ settings }}</h2>', LAYOUT)
        self.assertIn('<h3 class="sidebar-heading"> {{ your_language }}</h3>', LAYOUT)
        self.assertIn('<h3 class="sidebar-heading"> {{ email_subscription }}</h3>', LAYOUT)
        self.assertEqual(heading_levels(LAYOUT), [2, 3, 3])

    def test_home_article_titles_are_h3_under_section_h2(self):
        self.assertIn('<h1 class="mb-3">{{ header }}</h1>', HOME)
        self.assertNotIn("<h4", HOME)
        self.assertEqual(HOME.count('<h3 class="home-article-title">'), 3)
        self.assertIn('<h2 style="color: red;">{{ t1 }}</h2>', HOME)
        self.assertIn('<h2 style="color: red;">{{ t2 }}</h2>', HOME)
        self.assertIn('<h2 style="color: red;">{{ t3 }}</h2>', HOME)
        assert_heading_hierarchy(self, HOME, "home.html")

    def test_feedback_page_has_an_h1(self):
        self.assertIn('<h1 class="spencerian-header border-bottom mb-4">{{ header }}</h1>', FEEDBACK)
        self.assertIn('<legend class="sr-only">{{ header }}</legend>', FEEDBACK)
        self.assertNotIn('<legend class="border-bottom mb-4 spencerian-header">', FEEDBACK)
        self.assertIn("color: #333333 !important;", FEEDBACK)
        self.assertIn("color: #495057 !important;", FEEDBACK)
        self.assertIn("color: #0c5460;", FEEDBACK)
        self.assertNotIn("rgba(29, 18, 227, 0.41)", FEEDBACK)
        self.assertIn('{{ form.submit(class="btn btn-outline-info") }}', FEEDBACK)
        h1_at = FEEDBACK.index("<h1 ")
        form_at = FEEDBACK.index("<form ")
        self.assertLess(h1_at, form_at)

    def test_optional_heading_and_language_switcher_changes_are_absent(self):
        self.assertIn('<h3 class="article-note">{{ introduction }}</h3>', ABOUT)
        self.assertIn('<h3 class="article-note">{{ repository }}</h3>', ABOUT)
        self.assertIn('<h3 class="article-title">{{ questions[i] }}</h3>', FAQ)
        self.assertIn('onchange="window.location.href=this.value"', LAYOUT)


class RenderedPageAccessibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import db_utils as dbm
        import ops_svr
        from tests.db_harness import IsolatedSchema

        cls.dbm = dbm
        cls.ops_svr = ops_svr
        cls.schema = IsolatedSchema()
        cls.schema.setUp()
        dbm.init_db()
        cls._family = ops_svr.app.config.get("FAMILY_ID")
        ops_svr.app.config["FAMILY_ID"] = 1
        dbm.add_or_update_article({
            "title": "Picnic news",
            "content": "Family picnic notes",
            "category": "News",
            "author": "Ada",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        dbm.add_or_update_article({
            "title": "River story",
            "content": "A story about the river",
            "category": "Story",
            "author": "Bea",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        dbm.add_or_update_article({
            "title": "Town gathering",
            "content": "An evening gathering",
            "category": "Events",
            "author": "Cy",
            "source": "Letter",
            "l10n": "US",
            "is_censored": dbm.Article_State["approved"],
        }, family_id=1)
        ops_svr.init_globals()

    @classmethod
    def tearDownClass(cls):
        cls.ops_svr.app.config["FAMILY_ID"] = cls._family
        cls.schema.tearDown()

    def _get(self, path):
        client = self.ops_svr.app.test_client()
        with client.session_transaction() as sess:
            sess["current_lang"] = "US"
        response = client.get(path, base_url="https://localhost")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def test_home_feedback_and_article_pages_expose_skip_link_and_headings(self):
        home = self._get("/")
        self.assertIn('<a class="skip-link" href="#main-content">Skip to content</a>', home)
        self.assertIn('<main id="main-content"', home)
        self.assertIn(">Picnic news</a>", home)
        self.assertNotIn("<h4", home)
        self.assertIn('<h3 class="home-article-title">', home)
        self.assertIn('onchange="window.location.href=this.value"', home)
        assert_heading_hierarchy(self, home, "rendered home")

        feedback = self._get("/feedback")
        self.assertRegex(feedback, r"<h1\b[^>]*>")
        self.assertIn('class="spencerian-header border-bottom mb-4"', feedback)
        self.assertIn('<a class="skip-link" href="#main-content">Skip to content</a>', feedback)
        self.assertIn("color: #333333 !important;", feedback)
        self.assertIn("color: #495057 !important;", feedback)
        self.assertIn("color: #0c5460;", feedback)
        self.assertNotIn("rgba(29, 18, 227, 0.41)", feedback)
        assert_heading_hierarchy(self, feedback, "rendered feedback")

        article_href = re.search(r'href="(/article/\d+)"', home)
        self.assertIsNotNone(article_href)
        article = self._get(article_href.group(1))
        self.assertIn('class="author"', article)
        self.assertIn("color: #5f6b6c;", article)
        self.assertIn("color: #666;", article)
        self.assertNotIn("color: #999;", article)

        css = self.ops_svr.app.test_client().get("/static/main.css", base_url="https://localhost")
        self.assertEqual(css.status_code, 200)
        stylesheet = css.get_data(as_text=True)
        self.assertIn("color: #ffffff;", stylesheet)
        self.assertIn("color: #0056b3;", stylesheet)
        self.assertIn("text-decoration: underline;", stylesheet)
        self.assertIn("background-color: #0069d9;", stylesheet)
        css.close()
