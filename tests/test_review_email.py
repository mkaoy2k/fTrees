"""Approval mail uses the SMTP account and reports a secret-free reason.

The article row is the shape PostgreSQL returns for ticket 224: integer ids,
NULL urls, and timestamps. SMTP is mocked. Rejecting a feedback does not send.
"""
import importlib.util
import json
import smtplib
import sys
import unittest
from email import message_from_bytes
from email.policy import default as default_policy
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import db_utils as dbm
import email_utils
from tests.db_harness import IsolatedSchema

_CONFIG_FIELDS = (
    "MAIL_USERNAME",
    "MAIL_PASSWORD",
    "MAIL_SERVER",
    "MAIL_PORT",
    "MAIL_USE_SSL",
    "MAIL_USE_TLS",
    "MAIL_TIMEOUT",
)
SECRET = "app-secret-value"
SMTP_USER = "smtp-account@example.com"
SIGNED_IN_ADMIN = "mkaoy2k@gmail.com"


def _load(module_name, relative):
    spec = importlib.util.spec_from_file_location(module_name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Screen:
    def __init__(self):
        self.errors = []
        self.successes = []

    def error(self, message):
        self.errors.append(message)

    def success(self, message):
        self.successes.append(message)


class _Smtp:
    """Stand-in for SMTP and SMTP_SSL. Records the login and the payload."""

    fail_auth = False

    def __init__(self, host, port, timeout=None, context=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.context = context
        self.tls = False
        self.login_args = None
        self.sent = None
        _Smtp.created.append(self)

    def ehlo(self):
        return (250, b"ok")

    def starttls(self, context=None):
        self.tls = True
        self.context = context
        return (220, b"ready")

    def login(self, user, password):
        self.login_args = (user, password)
        if self.fail_auth:
            # The server text echoes the password so the test can see redaction.
            raise smtplib.SMTPAuthenticationError(535, f"rejected {SECRET}".encode())

    def sendmail(self, sender, recipients, message):
        self.sent = (sender, list(recipients), message)

    def quit(self):
        return (221, b"bye")

    def close(self):
        return None


class ReviewEmailFlowTests(IsolatedSchema, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = _load("art_mgmt_review_email", "pages/5_artMgmt.py")
        cls.texts = json.loads((ROOT / "ops_L10N_TW.json").read_text(encoding="utf-8"))

    def setUp(self):
        IsolatedSchema.setUp(self)
        self._saved = {name: getattr(email_utils.Config, name) for name in _CONFIG_FIELDS}
        email_utils.Config.MAIL_USERNAME = SMTP_USER
        email_utils.Config.MAIL_PASSWORD = SECRET
        email_utils.Config.MAIL_SERVER = "smtp.example.com"
        email_utils.Config.MAIL_PORT = 465
        email_utils.Config.MAIL_USE_SSL = True
        email_utils.Config.MAIL_USE_TLS = False
        email_utils.Config.MAIL_TIMEOUT = 5
        _Smtp.created = []
        _Smtp.fail_auth = False
        dbm.init_db()
        with dbm.get_db_connection() as conn:
            conn.execute(
                """
                INSERT INTO users (id, email, is_active, l10n, family_id)
                VALUES (14, 'author@example.com', 1, 'US', 1)
                """
            )
            conn.execute(
                """
                INSERT INTO articles (
                    id, title, content, category, author, source,
                    src_url, image_url, l10n, created_at, updated_at,
                    user_id, is_censored, family_id
                ) VALUES (
                    224, %s, %s, 'Feedback', %s, 'Internet',
                    NULL, NULL, 'US',
                    TIMESTAMP '2026-12-02 17:29:37',
                    TIMESTAMP '2026-12-02 17:29:37',
                    14, 0, 1
                )
                """,
                (
                    "Frugality Is an Essential Skill",
                    "<p>Don't expect to be held in the palm of someone's hand forever.</p>",
                    "高嘉祥",
                ),
            )
        self.page.UI_TEXTS = self.texts
        self.screen = _Screen()
        self.page.st = self.screen

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(email_utils.Config, name, value)
        IsolatedSchema.tearDown(self)

    def _article(self):
        article = dbm.get_article_byId(224, family_id=1)
        self.assertIsNotNone(article)
        return article

    def test_postgres_row_matches_the_reported_ticket(self):
        article = self._article()
        self.assertEqual(article["id"], 224)
        self.assertEqual(article["user_id"], 14)
        self.assertIsInstance(article["user_id"], int)
        self.assertEqual(article["title"], "Frugality Is an Essential Skill")
        self.assertEqual(article["author"], "高嘉祥")
        self.assertEqual(article["source"], "Internet")
        self.assertIsNone(article["src_url"])
        self.assertIsNone(article["image_url"])
        self.assertEqual(article["l10n"], "US")
        self.assertEqual(article["is_censored"], 0)
        self.assertEqual(article["family_id"], 1)
        self.assertEqual(article["category"], "Feedback")
        self.assertIsNotNone(article["created_at"])
        self.assertIsNotNone(article["updated_at"])
        self.assertIn("Don't expect", article["content"])
        self.assertEqual(dbm.get_user_email(14), "author@example.com")
        # A numeric string is the same id. A bool is not user 1.
        self.assertEqual(dbm.get_user_email(self.page._positive_user_id("14")), "author@example.com")
        self.assertIsNone(self.page._positive_user_id(True))
        self.assertIsNone(self.page._positive_user_id(0))

    def test_approval_sends_as_the_smtp_account(self):
        self.assertTrue(dbm.review_article(
            224,
            dbm.Article_State["approved"],
            category="Story",
            family_id=1,
        ))
        article = self._article()
        self.assertEqual(article["is_censored"], dbm.Article_State["approved"])
        self.assertEqual(article["category"], "Story")
        # The green banner address must not become the SMTP login.
        self.assertNotEqual(SIGNED_IN_ADMIN, SMTP_USER)
        subject, html_body, success, failure = self.page.review_approval_notice(
            self.texts, article, article["id"], "Story", "http://127.0.0.1:5566",
        )
        self.assertEqual(subject, "票號: 224 已核准")
        self.assertIn("Frugality Is an Essential Skill", html_body)
        _escaped, escaped_body, _, _ = self.page.review_approval_notice(
            self.texts, {"title": "A <b>title</b>"}, 224, "Story", "http://127.0.0.1:5566",
        )
        self.assertIn("A &lt;b&gt;title&lt;/b&gt;", escaped_body)
        self.assertNotIn("<b>", escaped_body)
        publisher = email_utils.configured_publisher()
        with patch.object(email_utils.smtplib, "SMTP_SSL", _Smtp):
            self.page._notify(
                publisher, subject, html_body, article, 224, success, failure,
            )
        self.assertEqual(self.screen.successes, [success])
        self.assertEqual(self.screen.errors, [])
        self.assertIsNone(publisher.last_error)
        client = _Smtp.created[0]
        self.assertEqual(client.login_args, (SMTP_USER, SECRET))
        self.assertNotEqual(client.login_args[0], SIGNED_IN_ADMIN)
        sender, recipients, payload = client.sent
        self.assertEqual(sender, SMTP_USER)
        self.assertEqual(recipients, ["author@example.com"])
        parsed = message_from_bytes(payload, policy=default_policy)
        self.assertEqual(parsed["From"], SMTP_USER)
        self.assertEqual(parsed["To"], "author@example.com")
        self.assertEqual(parsed["Subject"], subject)
        html_part = ""
        for part in parsed.walk():
            if part.get_content_type() == "text/html":
                html_part = part.get_payload(decode=True).decode("utf-8")
        self.assertIn("Frugality Is an Essential Skill", html_part)
        self.assertIn("Story", html_part)
        self.assertNotIn(SECRET, payload.decode("ascii"))

    def test_string_user_id_still_reaches_the_author(self):
        article = self._article()
        article["user_id"] = "14"
        subject, html_body, success, failure = self.page.review_approval_notice(
            self.texts, article, 224, "Story", "http://127.0.0.1:5566",
        )
        publisher = email_utils.configured_publisher()
        with patch.object(email_utils.smtplib, "SMTP_SSL", _Smtp):
            self.page._notify(
                publisher, subject, html_body, article, 224, success, failure,
            )
        self.assertEqual(_Smtp.created[0].sent[1], ["author@example.com"])
        self.assertEqual(self.screen.errors, [])

    def test_missing_author_does_not_open_smtp(self):
        article = self._article()
        article["user_id"] = None
        with patch.object(email_utils.smtplib, "SMTP_SSL", _Smtp):
            self.page._notify(
                email_utils.configured_publisher(),
                "subject",
                "<p>x</p>",
                article,
                224,
                "ok",
                "bad",
            )
        self.assertEqual(_Smtp.created, [])
        self.assertEqual(len(self.screen.errors), 1)
        self.assertIn("未找到", self.screen.errors[0])
        self.assertIn("224", self.screen.errors[0])

    def test_auth_failure_is_logged_without_the_password(self):
        article = self._article()
        _Smtp.fail_auth = True
        subject, html_body, success, failure = self.page.review_approval_notice(
            self.texts, article, 224, "Story", "http://127.0.0.1:5566",
        )
        publisher = email_utils.configured_publisher()
        with self.assertLogs("email_utils", level="ERROR") as captured:
            with patch.object(email_utils.smtplib, "SMTP_SSL", _Smtp):
                self.page._notify(
                    publisher, subject, html_body, article, 224, success, failure,
                )
        self.assertEqual(publisher.last_error, "smtp-auth")
        self.assertEqual(self.screen.successes, [])
        self.assertEqual(
            self.screen.errors,
            ["電子郵件發送失敗，請稍後再試！. 票號 編號: 224 (smtp-auth)"],
        )
        logged = "\n".join(captured.output)
        self.assertIn("reason=smtp-auth", logged)
        self.assertIn("sender_domain=example.com", logged)
        self.assertIn("server=smtp.example.com", logged)
        self.assertNotIn(SECRET, logged)
        self.assertNotIn(SECRET, self.screen.errors[0])
        self.assertIn("***", logged)


class SmtpTransportTests(unittest.TestCase):
    def setUp(self):
        self._saved = {name: getattr(email_utils.Config, name) for name in _CONFIG_FIELDS}
        email_utils.Config.MAIL_USERNAME = SMTP_USER
        email_utils.Config.MAIL_PASSWORD = SECRET
        email_utils.Config.MAIL_SERVER = "smtp.example.com"
        email_utils.Config.MAIL_PORT = 465
        email_utils.Config.MAIL_USE_SSL = True
        email_utils.Config.MAIL_USE_TLS = False
        email_utils.Config.MAIL_TIMEOUT = 5
        _Smtp.created = []
        _Smtp.fail_auth = False

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(email_utils.Config, name, value)

    def test_starttls_when_tls_is_requested(self):
        email_utils.Config.MAIL_USE_SSL = False
        email_utils.Config.MAIL_USE_TLS = True
        email_utils.Config.MAIL_PORT = 587
        publisher = email_utils.configured_publisher()
        html = "<p>Don't expect to be held in the palm of someone's hand forever.</p>"
        with patch.object(email_utils.smtplib, "SMTP_SSL") as ssl_client, \
             patch.object(email_utils.smtplib, "SMTP", _Smtp):
            sent = publisher.publish_email(
                "票號: 224 已核准",
                "ref: 票號 編號: 224",
                html,
                ["author@example.com"],
            )
        self.assertTrue(sent)
        ssl_client.assert_not_called()
        self.assertTrue(_Smtp.created[0].tls)
        self.assertEqual(_Smtp.created[0].port, 587)
        parsed = message_from_bytes(_Smtp.created[0].sent[2], policy=default_policy)
        self.assertEqual(parsed["Subject"], "票號: 224 已核准")
        html_part = ""
        for part in parsed.walk():
            if part.get_content_type() == "text/html":
                html_part = part.get_payload(decode=True).decode("utf-8")
        self.assertIn("someone's hand", html_part)

    def test_port_587_with_both_flags_uses_starttls(self):
        email_utils.Config.MAIL_USE_SSL = True
        email_utils.Config.MAIL_USE_TLS = True
        email_utils.Config.MAIL_PORT = 587
        publisher = email_utils.configured_publisher()
        with patch.object(email_utils.smtplib, "SMTP_SSL") as ssl_client, \
             patch.object(email_utils.smtplib, "SMTP", _Smtp):
            self.assertTrue(publisher.publish_email("Hi", "text", "<p>x</p>", ["a@b.c"]))
        ssl_client.assert_not_called()
        self.assertTrue(_Smtp.created[0].tls)

    def test_missing_credentials_do_not_connect(self):
        email_utils.Config.MAIL_USERNAME = "smtp-account@example.com"
        email_utils.Config.MAIL_PASSWORD = ""
        publisher = email_utils.configured_publisher()
        with self.assertLogs("email_utils", level="ERROR") as captured:
            with patch.object(email_utils.smtplib, "SMTP_SSL") as ssl_client, \
                 patch.object(email_utils.smtplib, "SMTP") as plain_client:
                sent = publisher.publish_email("Hi", "text", "<p>x</p>", ["a@b.c"])
        self.assertFalse(sent)
        self.assertEqual(publisher.last_error, "missing-credentials")
        ssl_client.assert_not_called()
        plain_client.assert_not_called()
        logged = "\n".join(captured.output)
        self.assertIn("reason=missing-credentials", logged)
        self.assertNotIn(SECRET, logged)

    def test_bad_recipient_does_not_connect(self):
        publisher = email_utils.configured_publisher()
        with patch.object(email_utils.smtplib, "SMTP_SSL") as ssl_client:
            sent = publisher.publish_email("Hi", "text", "<p>x</p>", [None])
        self.assertFalse(sent)
        self.assertEqual(publisher.last_error, "bad-recipient")
        ssl_client.assert_not_called()

    def test_reject_feedback_does_not_send_mail(self):
        source = (ROOT / "pages" / "5_artMgmt.py").read_text(encoding="utf-8")
        self.assertNotIn('context.get("email_user")', source)
        self.assertNotIn("st.session_state.publisher", source)
        self.assertIn("configured_publisher()", source)
        reject = source.index('Article_State["rejected"]')
        contact = source.index("REVIEW']} {UI_TEXTS['CONTACT']")
        self.assertNotIn("_notify", source[reject:contact])
        nav = (ROOT / "nav.py").read_text(encoding="utf-8")
        self.assertNotIn("email_user", nav)
