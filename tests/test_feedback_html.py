"""Allowlist sanitizer, HTML/plain-text rule, excerpts, and missing nh3.

These checks do not open a database. The Flask feedback tests live in
``tests.test_feedback_input``.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import feedback_html
import seo

FIXTURES = ROOT / "tests" / "fixtures" / "feedback_html"
SAMPLES = Path("/cursor/stores/bot/feedback-html-samples")
SAMPLE_NAMES = (
    "article_zh.html",
    "article_ja.html",
    "article_en.html",
    "article_zh_cn.html",
)


def _fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class HtmlPlainRuleTests(unittest.TestCase):
    def test_allowed_tags_count_as_html(self):
        self.assertTrue(feedback_html.looks_like_html("<p>Hello family</p>"))
        self.assertTrue(feedback_html.looks_like_html("Hello<br>family"))
        self.assertTrue(feedback_html.looks_like_html("<DIV CLASS='conclusion'>x</DIV>"))

    def test_plain_text_markers_are_not_html(self):
        for text in ("a < b", "AT&T", "<3", "2 < 3 and 5 > 1", "plain line"):
            self.assertFalse(feedback_html.looks_like_html(text), text)

    def test_only_disallowed_tags_are_not_treated_as_html(self):
        self.assertFalse(feedback_html.looks_like_html("<script>alert(1)</script>"))
        self.assertFalse(feedback_html.looks_like_html("<img src=x onerror=alert(1)>"))
        stored = feedback_html.prepare_feedback_content("<script>alert(1)</script>")
        self.assertEqual(stored, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotIn("<script", stored)


class SanitizeTests(unittest.TestCase):
    def test_plain_text_keeps_breaks_and_escapes_markup_characters(self):
        stored = feedback_html.prepare_feedback_content("a < b\r\nAT&T\r<3")
        self.assertEqual(stored, "a &lt; b<br>\nAT&amp;T<br>\n&lt;3")

    def test_html_does_not_get_per_line_breaks(self):
        stored = feedback_html.prepare_feedback_content("<p>One</p>\n<p>Two</p>")
        self.assertIn("<p>One</p>", stored)
        self.assertIn("<p>Two</p>", stored)
        self.assertNotIn("<br>", stored)

    def test_inline_only_html_keeps_line_breaks(self):
        stored = feedback_html.prepare_feedback_content(
            "line1\nline2 <b>bold</b>\nline3"
        )
        self.assertIn("<b>bold</b>", stored)
        self.assertIn("line1<br>\n", stored)
        self.assertIn("line3", stored)
        self.assertEqual(stored.count("<br>"), 2)

    def test_inline_only_hostile_markup_is_still_sanitized(self):
        stored = feedback_html.prepare_feedback_content(
            "line1\n<b onclick=\"alert(1)\">bold</b>\n"
            "<script>alert(1)</script>\n"
            "<a href=\"javascript:alert(1)\">x</a>\n"
            "line3"
        )
        self.assertIn("<b>bold</b>", stored)
        self.assertIn("<br>", stored)
        self.assertNotIn("onclick", stored.lower())
        self.assertNotIn("<script", stored.lower())
        self.assertNotIn("javascript", stored.lower())
        self.assertNotIn("alert(1)", stored)

    def test_block_tag_still_skips_added_line_breaks(self):
        stored = feedback_html.prepare_feedback_content(
            "line1\n<p>Two</p>\nline3 <b>bold</b>"
        )
        self.assertIn("<p>Two</p>", stored)
        self.assertIn("<b>bold</b>", stored)
        self.assertNotIn("<br>", stored)

    def test_script_img_and_event_handlers_are_removed(self):
        stored = feedback_html.prepare_feedback_content(
            "<p onclick=\"alert(1)\">Hi</p><script>alert(1)</script>"
            "<img src=x onerror=alert(1)>"
        )
        self.assertIn("<p>Hi</p>", stored)
        self.assertNotIn("script", stored.lower())
        self.assertNotIn("onclick", stored.lower())
        self.assertNotIn("onerror", stored.lower())
        self.assertNotIn("<img", stored.lower())
        self.assertNotIn("alert(1)", stored)

    def test_javascript_and_data_and_relative_hrefs_are_dropped(self):
        payloads = (
            '<p><a href="javascript:alert(1)">x</a></p>',
            '<p><a href="JaVaScRiPt:alert(1)">x</a></p>',
            '<p><a href=" javascript:alert(1)">x</a></p>',
            '<p><a href="java\tscript:alert(1)">x</a></p>',
            '<p><a href="javascript&#58;alert(1)">x</a></p>',
            '<p><a href="data:text/html,hi">x</a></p>',
            '<p><a href="//evil.example/x">x</a></p>',
            '<p><a href="/relative">x</a></p>',
        )
        for payload in payloads:
            stored = feedback_html.prepare_feedback_content(payload)
            self.assertNotIn("javascript", stored.lower(), payload)
            self.assertNotIn("data:", stored.lower(), payload)
            self.assertNotIn("evil.example", stored, payload)
            self.assertNotIn("/relative", stored, payload)
            self.assertNotIn("href=", stored, payload)

    def test_https_links_keep_href_and_rel(self):
        stored = feedback_html.prepare_feedback_content(
            '<p><a href="https://example.com/story">Story</a></p>'
        )
        self.assertIn('href="https://example.com/story"', stored)
        self.assertIn('rel="noopener noreferrer"', stored)

    def test_invalid_ipv6_href_is_dropped(self):
        self.assertIsNone(feedback_html._absolute_http_url("http://[bad"))
        stored = feedback_html.prepare_feedback_content(
            '<p><a href="http://[bad">bad</a></p>'
        )
        self.assertIn("bad", stored)
        self.assertNotIn("href=", stored)
        self.assertNotIn("[bad", stored)

    def test_style_svg_math_iframe_form_and_comments_are_removed(self):
        stored = feedback_html.prepare_feedback_content(
            "<p style=\"color:red\">Hi</p>"
            "<svg><script>alert(1)</script></svg>"
            "<math><mi>x</mi></math>"
            "<iframe src=\"https://evil.example\"></iframe>"
            "<form action=\"https://evil.example\"><p>Form</p></form>"
            "<!-- hidden -->"
        )
        lowered = stored.lower()
        self.assertIn("<p>Hi</p>", stored)
        self.assertIn("<p>Form</p>", stored)
        self.assertNotIn("style=", lowered)
        self.assertNotIn("<svg", lowered)
        self.assertNotIn("<math", lowered)
        self.assertNotIn("<iframe", lowered)
        self.assertNotIn("<form", lowered)
        self.assertNotIn("<!--", stored)
        self.assertNotIn("alert(1)", stored)

    def test_class_smuggling_keeps_only_exact_conclusion(self):
        kept = feedback_html.prepare_feedback_content(
            '<div class="conclusion"><p>End</p></div>'
        )
        self.assertIn('class="conclusion"', kept)
        dropped = feedback_html.prepare_feedback_content(
            '<div class="conclusion evil"><p>End</p></div>'
        )
        self.assertNotIn("class=", dropped)
        other = feedback_html.prepare_feedback_content(
            '<p class="conclusion">End</p>'
        )
        self.assertNotIn("class=", other)

    def test_double_encoded_script_in_html_stays_text(self):
        stored = feedback_html.prepare_feedback_content(
            "<p>&lt;script&gt;alert(1)&lt;/script&gt;</p>"
        )
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", stored)
        self.assertNotIn("<script", stored)

    def test_nested_and_broken_tags_stay_safe(self):
        stored = feedback_html.prepare_feedback_content(
            "<p><strong>Hi</p></strong><ul><li>One<li>Two</ul>"
        )
        self.assertNotIn("<script", stored)
        self.assertIn("Hi", stored)
        self.assertIn("One", stored)

    def test_sanitize_twice_is_idempotent(self):
        once = feedback_html.prepare_feedback_content(_fixture("article_zh.html"))
        twice = feedback_html.sanitize_html(once)
        self.assertEqual(once, twice)

    def test_fixture_articles_keep_structure(self):
        for name in SAMPLE_NAMES:
            stored = feedback_html.prepare_feedback_content(_fixture(name))
            self.assertIn("<p>", stored, name)
            self.assertIn("<ul>", stored, name)
            self.assertIn('class="conclusion"', stored, name)
            self.assertIn('rel="noopener noreferrer"', stored, name)
            self.assertNotIn("<br>\n", stored, name)
            excerpt = seo.plain_text(stored)
            self.assertNotIn("<", excerpt, name)
            self.assertNotIn("&lt;", excerpt, name)

    def test_defer_embeds_leaves_sanitized_html_unchanged(self):
        stored = feedback_html.prepare_feedback_content(_fixture("article_en.html"))
        self.assertEqual(seo.defer_embeds(stored, "Play video"), stored)
        self.assertNotIn("<iframe", stored.lower())
        self.assertNotIn("<button", stored.lower())

    def test_missing_nh3_escapes_html_instead_of_storing_it_raw(self):
        with patch.object(feedback_html, "nh3", None):
            stored = feedback_html.prepare_feedback_content("<p>Hello family</p>")
        self.assertEqual(stored, "&lt;p&gt;Hello family&lt;/p&gt;")
        self.assertNotIn("<p>", stored)

    def test_plain_text_keeps_escaped_comparisons_in_excerpt(self):
        excerpt = seo.plain_text("a &lt; b and c &gt; d<br>\nnext")
        self.assertEqual(excerpt, "a < b and c > d next")
        self.assertNotEqual(excerpt, "a d next")

    def test_excerpt_keeps_a_mentioned_escaped_tag(self):
        excerpt = seo.plain_text("The note mentions &lt;b&gt; as text.")
        self.assertIn("<b>", excerpt)
        self.assertIn("as text", excerpt)

    def test_sanitized_article_excerpt_has_no_tags(self):
        stored = feedback_html.prepare_feedback_content(_fixture("article_en.html"))
        excerpt = seo.plain_text(stored)
        self.assertNotIn("<", excerpt)
        self.assertNotIn(">", excerpt)
        self.assertIn("This article summarizes", excerpt)
        repaired = feedback_html.prepare_feedback_content(
            feedback_html.reverse_escaped_feedback(
                feedback_html.escape_plain_feedback(_fixture("article_en.html"))
            )
        )
        repaired_excerpt = seo.plain_text(repaired)
        self.assertEqual(repaired_excerpt, excerpt)
        self.assertNotIn("<", repaired_excerpt)

    @unittest.skipUnless(SAMPLES.is_dir(), "full sample files are local only")
    def test_full_sample_files_match_sanitizer(self):
        for name in SAMPLE_NAMES:
            original = (SAMPLES / name).read_text(encoding="utf-8")
            stored = feedback_html.prepare_feedback_content(original)
            self.assertEqual(stored, feedback_html.sanitize_html(original), name)
            self.assertIn("<p>", stored, name)
            self.assertNotIn("&lt;p&gt;", stored, name)
            escaped = feedback_html.escape_plain_feedback(original)
            recovered = feedback_html.reverse_escaped_feedback(escaped)
            self.assertEqual(
                feedback_html.normalize_newlines(recovered),
                feedback_html.normalize_newlines(original),
                name,
            )
            repaired = feedback_html.prepare_feedback_content(recovered)
            self.assertEqual(repaired, stored, name)


if __name__ == "__main__":
    unittest.main()
