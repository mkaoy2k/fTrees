"""Feedback stores plain text and rejects non-http URLs.

Run from the repo root, against a local test database:

    python -m unittest tests.test_feedback_input -v

Posts go through the Flask test client. SMTP is mocked. Nothing here
contacts the live site or a non-local database.
"""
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
os.environ.setdefault("FLASK_SECRET_KEY", "feedback-input-test")
os.environ.setdefault("LOGGING", "ERROR")
os.environ.setdefault("L10N", "US")
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_NAME", "ftrees_test")

import db_utils as dbm
import ops_svr
from db_connection import config
from tests.db_harness import IsolatedSchema

BASE = "https://localhost"
FAMILY = 1
WRITER = "writer@example.com"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

# Payloads the public page must not execute after a feedback is approved.
SCRIPT = "<script>alert(1)</script>"
ONERROR = "<img src=x onerror=alert(1)>"


def _insert_user(email, family_id, is_active=0):
    with dbm.get_db_connection() as conn:
        conn.execute(
            f"""
            INSERT INTO {dbm.db_tables['users']}
                (email, is_active, l10n, family_id)
            VALUES (%s, %s, %s, %s)
            """,
            (email, is_active, "US", family_id),
        )
        conn.commit()


def _articles():
    with dbm.get_db_connection() as conn:
        return conn.execute(
            f"""
            SELECT title, content, author, source, src_url, image_url, category
            FROM {dbm.db_tables['articles']}
            ORDER BY id
            """
        ).fetchall()


class FeedbackInputTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        if config.host not in LOCAL_HOSTS:
            raise RuntimeError(f"Refusing feedback tests against database host {config.host}")
        if config.database_url:
            raise RuntimeError("Refusing feedback tests that use DATABASE_URL")
        IsolatedSchema.setUp(self)
        dbm.init_db()
        self._family = ops_svr.app.config.get("FAMILY_ID")
        ops_svr.app.config["FAMILY_ID"] = FAMILY
        os.environ["FAMILY_ID"] = str(FAMILY)
        _insert_user(WRITER, FAMILY, is_active=dbm.Subscriber_State["active"])

    def tearDown(self):
        IsolatedSchema.tearDown(self)
        ops_svr.app.config["FAMILY_ID"] = self._family

    def _post(self, **overrides):
        data = {
            "title": "Family picnic notes",
            "content": "A note long enough to pass the feedback form.",
            "l10n": "US",
            "author": "Ada",
            "source": "Letter",
            "email": WRITER,
        }
        data.update(overrides)
        client = ops_svr.app.test_client()
        with client.session_transaction() as sess:
            sess["current_lang"] = "US"
        page = client.get("/feedback", base_url=BASE)
        html = page.get_data(as_text=True)
        token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
        if token is None:
            token = re.search(r'value="([^"]+)"[^>]*name="csrf_token"', html)
        self.assertIsNotNone(token)
        data["csrf_token"] = token.group(1)
        with patch.object(ops_svr.eu, "send_email", return_value=True) as send, \
             patch.object(ops_svr.eu, "send_verification_email", return_value=True), \
             patch.object(ops_svr.eu, "send_membership_instruction_email", return_value=True):
            response = client.post(
                "/feedback",
                data=data,
                base_url=BASE,
                headers={"Referer": f"{BASE}/feedback"},
                follow_redirects=True,
            )
        return response, send

    def test_feedback_page_does_not_offer_html(self):
        client = ops_svr.app.test_client()
        page = client.get("/feedback", base_url=BASE)
        body = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("You can use HTML tags", body)
        self.assertNotIn("HTML tags for formatting", body)
        hint = "You can use HTML tags"
        for path in [ROOT / "templates" / "feedback.html", *sorted(ROOT.glob("ops_L10N_*.json"))]:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn(hint, text, path.name)

    def test_script_and_breaks_are_text_after_approval(self):
        title = f"Picnic {SCRIPT} notes"
        content = f"Cats & dogs are here.\r\n{ONERROR}\n{SCRIPT}\nA typed <br> stays text."
        author = "Ada <b>Bold</b>"
        source = "Letter & Co"
        src_url = "HTTPS://example.com/Story?q=1&x=2"
        image_url = "https://cdn.example/pic.jpg"
        response, send = self._post(
            title=title,
            content=content,
            author=author,
            source=source,
            source_url=src_url,
            image_url=image_url,
        )
        body = response.get_data(as_text=True)
        self.assertIn("Ticket:", body)
        self.assertEqual(send.call_count, 1)
        html_body = send.call_args.args[3]
        self.assertNotIn("<script", html_body)
        self.assertNotIn("<img", html_body)
        self.assertNotIn("<b>", html_body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_body)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html_body)
        self.assertIn("Cats &amp; dogs are here.<br>", html_body)
        self.assertIn("&lt;br&gt;", html_body)
        self.assertIn("Picnic &lt;script&gt;alert(1)&lt;/script&gt; notes", html_body)
        self.assertIn("Ada &lt;b&gt;Bold&lt;/b&gt;", html_body)
        self.assertIn("Letter &amp; Co", html_body)
        self.assertIn("HTTPS://example.com/Story?q=1&amp;x=2", html_body)
        self.assertIn("https://cdn.example/pic.jpg", html_body)
        self.assertNotIn("&amp;lt;", html_body)
        self.assertNotIn("&amp;amp;", html_body)

        rows = _articles()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["title"], title)
        self.assertEqual(row["author"], author)
        self.assertEqual(row["source"], source)
        self.assertEqual(row["category"], "Feedback")
        self.assertEqual(row["src_url"], src_url)
        self.assertEqual(row["image_url"], image_url)
        self.assertNotIn("<script", row["content"])
        self.assertNotIn("<img", row["content"])
        self.assertIn("Cats &amp; dogs are here.<br>\n", row["content"])
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;<br>\n", row["content"])
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;<br>\n", row["content"])
        self.assertIn("A typed &lt;br&gt; stays text.", row["content"])
        self.assertNotIn("http://HTTPS://", row["src_url"])

        with dbm.get_db_connection() as conn:
            article_id = conn.execute(
                f"SELECT id FROM {dbm.db_tables['articles']}"
            ).fetchone()["id"]
        self.assertTrue(dbm.review_article(
            article_id,
            dbm.Article_State["approved"],
            category="Story",
            family_id=FAMILY,
        ))
        page = ops_svr.app.test_client().get(f"/article/{article_id}", base_url=BASE)
        public = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Cats &amp; dogs are here.<br>", public)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", public)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", public)
        self.assertIn("A typed &lt;br&gt; stays text.", public)
        self.assertNotIn("<script>alert(1)</script>", public)
        self.assertNotIn("<img src=x onerror=alert(1)>", public)
        self.assertNotIn("&amp;lt;", public)
        self.assertNotIn("&amp;amp;", public)
        self.assertIn('href="HTTPS://example.com/Story?q=1&amp;x=2"', public)
        self.assertIn('src="https://cdn.example/pic.jpg"', public)

    def test_javascript_and_data_urls_are_rejected(self):
        rejected = (
            "javascript:alert(1)",
            "JaVaScRiPt:alert(1)",
            "javascript://example.com/payload",
            "data:text/html,<script>alert(1)</script>",
            "data://example.com/x",
            "file:///etc/passwd",
            "ftp://example.com/a.txt",
            "https://example.com/a\r\njavascript:alert(1)",
        )
        for scheme_url in rejected:
            for field in ("source_url", "image_url"):
                response, send = self._post(**{field: scheme_url})
                body = response.get_data(as_text=True)
                self.assertNotIn("Ticket:", body, scheme_url)
                self.assertEqual(_articles(), [], scheme_url)
                send.assert_not_called()
                if "\n" in scheme_url or "\r" in scheme_url:
                    self.assertIn("Only http and https URLs are allowed", body)
                else:
                    self.assertTrue(
                        "Please enter a valid" in body or "Only http and https" in body,
                        scheme_url,
                    )

    def test_empty_urls_stay_empty(self):
        response, send = self._post(source_url="", image_url="   ")
        self.assertIn("Ticket:", response.get_data(as_text=True))
        send.assert_called_once()
        row = _articles()[0]
        self.assertIsNone(row["src_url"])
        self.assertIsNone(row["image_url"])
        html_body = send.call_args.args[3]
        self.assertIn("<p>Source URL: </p>", html_body)
        self.assertIn("<p>Image URL: </p>", html_body)
