"""Streamlit page defaults for translation review, and no leak across articles."""
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import db_utils as dbm
from tests.db_harness import IsolatedSchema
from tests.test_article_translations import _add_column, _insert, _row

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "pages" / "5_artMgmt.py"


def _article_page():
    """Draw article management without the multipage sidebar.

    AppTest.from_file on ``pages/5_artMgmt.py`` has no navigation tree, so
    ``st.page_link`` cannot resolve ``fTrees.py``. The review widgets live
    in ``main``. AppTest copies this function into a temporary file, so
    the path is resolved from the working directory.
    """
    import importlib.util
    import sys
    from pathlib import Path

    root = Path.cwd()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    page_path = root / "pages" / "5_artMgmt.py"
    spec = importlib.util.spec_from_file_location("art_mgmt_page", page_path)
    page = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(page)
    page.UI_TEXTS = page._ops_texts()
    page.main()


def _run_page():
    app = AppTest.from_function(_article_page, default_timeout=15)
    app.session_state["authenticated"] = True
    app.session_state["user_state"] = dbm.User_State["p_admin"]
    app.session_state["user_email"] = "admin@example.com"
    app.session_state["app_context"] = {
        "language": "US",
        "family_id": 1,
        "dark_mode": True,
    }
    app.run()
    return app


def _select(app, key):
    for widget in app.selectbox:
        if widget.key == key:
            return widget
    raise AssertionError(f"missing selectbox {key}: {[w.key for w in app.selectbox]}")


class ArticleManagementTranslationPageTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        IsolatedSchema.setUp(self)
        os.environ.setdefault("DB_SVR", "postgres")
        dbm.init_db()
        _add_column()
        with dbm.get_db_connection() as conn:
            conn.execute(
                """
                INSERT INTO users (id, email, is_active, l10n, family_id)
                VALUES (14, 'author@example.com', 1, 'US', 1)
                """
            )
        _insert(253, title="Published ZH", l10n="繁中", category="Story")
        _insert(
            254,
            title="Pending EN",
            l10n="US",
            category="Feedback",
            state=dbm.Article_State["pending"],
            user_id=14,
        )
        _insert(
            255,
            title="Pending JP",
            l10n="日本語",
            category="Feedback",
            state=dbm.Article_State["pending"],
            user_id=14,
        )
        _insert(
            256,
            title="Unknown language",
            l10n="xx-unknown",
            category="Feedback",
            state=dbm.Article_State["pending"],
            user_id=14,
        )

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def test_review_defaults_are_standalone_and_submission_language(self):
        app = _run_page()
        self.assertFalse(app.exception)
        choice = _select(app, "review_254_choice")
        self.assertIsNone(choice.value)
        language = _select(app, "review_254_lang")
        self.assertEqual(language.value, "US")
        labels = [str(option) for option in choice.options]
        self.assertTrue(any("None, standalone article" in label for label in labels))
        self.assertTrue(any(label.startswith("253 ·") for label in labels))

    def test_unknown_language_is_visible_and_not_silently_chosen(self):
        _insert(
            250,
            title="Earlier unknown",
            l10n="",
            category="Feedback",
            state=dbm.Article_State["pending"],
        )
        app = _run_page()
        self.assertFalse(app.exception)
        language = _select(app, "review_250_lang")
        self.assertEqual(language.value, "")
        warnings = " ".join(str(item.value) for item in app.warning)
        self.assertIn("missing", warnings.lower())

    def test_selection_does_not_leak_to_the_next_article(self):
        app = _run_page()
        choice = _select(app, "review_254_choice")
        choice.set_value(253)
        language = _select(app, "review_254_lang")
        language.set_value("US")
        app.run()
        approve = None
        for button in app.button:
            if button.label.startswith("Approve ID: 254"):
                approve = button
                break
        self.assertIsNotNone(approve, [button.label for button in app.button])
        with patch("email_utils.configured_publisher") as publisher:
            publisher.return_value.publish_email.return_value = True
            publisher.return_value.last_error = None
            approve.click()
            app.run()
        self.assertEqual(_row(254)["is_censored"], dbm.Article_State["approved"])
        self.assertEqual(_row(254)["translation_group"], 253)
        next_choice = _select(app, "review_255_choice")
        self.assertIsNone(next_choice.value)
        next_language = _select(app, "review_255_lang")
        self.assertEqual(next_language.value, "日本語")
        successes = " ".join(str(item.value) for item in app.success)
        self.assertIn("254", successes)

    def test_duplicate_language_refusal_sends_no_mail_and_keeps_pending(self):
        _row(253)
        with dbm.get_db_connection() as conn:
            conn.execute(
                "UPDATE articles SET translation_group = 253 WHERE id = 253"
            )
        _insert(257, title="Already English", l10n="US", category="Story", group=253)
        app = _run_page()
        _select(app, "review_254_choice").set_value(253)
        app.run()
        approve = next(button for button in app.button if button.label.startswith("Approve ID: 254"))
        with patch("email_utils.configured_publisher") as publisher:
            publisher.return_value.publish_email.return_value = True
            approve.click()
            app.run()
            publisher.return_value.publish_email.assert_not_called()
        self.assertEqual(_row(254)["is_censored"], dbm.Article_State["pending"])
        errors = " ".join(str(item.value) for item in app.error)
        self.assertIn("257", errors)
        self.assertIn("Already English", errors)

    def test_id_lookup_shows_save_and_does_not_write_until_clicked(self):
        with dbm.get_db_connection() as conn:
            conn.execute("UPDATE articles SET translation_group = 253 WHERE id IN (253)")
        app = _run_page()
        id_inputs = [widget for widget in app.number_input if widget.label.startswith("Article ID")]
        self.assertTrue(id_inputs)
        id_inputs[0].set_value(253)
        app.run()
        query = next(button for button in app.button if button.label == "Query By ID")
        query.click()
        app.run()
        save = [button for button in app.button if button.label == "Save language and translation"]
        self.assertEqual(len(save), 1)
        language = _select(app, "lookup_253_lang")
        language.set_value("German")
        app.run()
        self.assertEqual(_row(253)["l10n"], "繁中")
        save = next(button for button in app.button if button.label == "Save language and translation")
        save.click()
        app.run()
        self.assertEqual(_row(253)["l10n"], "German")
        successes = " ".join(str(item.value) for item in app.success)
        self.assertIn("253", successes)


class MissingColumnPageTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        IsolatedSchema.setUp(self)
        dbm.init_db()
        _insert(
            254,
            title="Pending EN",
            l10n="US",
            category="Feedback",
            state=dbm.Article_State["pending"],
        )

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def test_missing_column_hides_translation_fields(self):
        app = _run_page()
        self.assertFalse(app.exception)
        keys = [widget.key for widget in app.selectbox]
        self.assertNotIn("review_254_choice", keys)
        self.assertNotIn("review_254_lang", keys)
        labels = [button.label for button in app.button]
        self.assertTrue(any(label.startswith("Approve ID: 254") for label in labels))
