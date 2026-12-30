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


def _number(app, key):
    for widget in app.number_input:
        if widget.key == key:
            return widget
    raise AssertionError(f"missing number_input {key}: {[w.key for w in app.number_input]}")


def _texts(items):
    return " ".join(str(item.value) for item in items)


def _approve_button(app, article_id):
    return next(
        button for button in app.button if button.label.startswith(f"Approve ID: {article_id}")
    )


def _lookup(app, article_id):
    id_inputs = [widget for widget in app.number_input if widget.label.startswith("Article ID")]
    id_inputs[0].set_value(article_id)
    app.run()
    query = next(button for button in app.button if button.label == "Query By ID")
    query.click()
    app.run()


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

    def test_pre_grouped_pending_approve_keeps_its_group(self):
        with dbm.get_db_connection() as conn:
            conn.execute("UPDATE articles SET translation_group = 253 WHERE id IN (253, 254)")
        app = _run_page()
        choice = _select(app, "review_254_choice")
        self.assertEqual(choice.value, dbm.KEEP_GROUP)
        labels = [str(option) for option in choice.options]
        self.assertTrue(any("Keep current group 253" in label for label in labels))
        self.assertTrue(any("253" in label and "254" in label for label in labels))
        with patch("email_utils.configured_publisher") as publisher:
            publisher.return_value.publish_email.return_value = True
            publisher.return_value.last_error = None
            _approve_button(app, 254).click()
            app.run()
        self.assertEqual(_row(254)["is_censored"], dbm.Article_State["approved"])
        self.assertEqual(_row(254)["translation_group"], 253)
        self.assertEqual(_row(253)["translation_group"], 253)

    def test_language_only_lookup_save_keeps_pending_sibling_group(self):
        with dbm.get_db_connection() as conn:
            conn.execute("UPDATE articles SET translation_group = 253 WHERE id IN (253, 254)")
        app = _run_page()
        _lookup(app, 253)
        choice = _select(app, "lookup_253_choice")
        self.assertEqual(choice.value, dbm.KEEP_GROUP)
        _select(app, "lookup_253_lang").set_value("German")
        app.run()
        save = next(button for button in app.button if button.label == "Save language and translation")
        save.click()
        app.run()
        self.assertEqual(_row(253)["l10n"], "German")
        self.assertEqual(_row(253)["translation_group"], 253)
        self.assertEqual(_row(254)["translation_group"], 253)

    def test_language_only_lookup_save_keeps_rejected_anchor_group(self):
        with dbm.get_db_connection() as conn:
            conn.execute(
                "UPDATE articles SET is_censored = %s, translation_group = 253 WHERE id = 253",
                (dbm.Article_State["rejected"],),
            )
            conn.execute(
                "UPDATE articles SET is_censored = %s, category = 'Story', translation_group = 253 WHERE id = 254",
                (dbm.Article_State["approved"],),
            )
        app = _run_page()
        _lookup(app, 254)
        self.assertEqual(_select(app, "lookup_254_choice").value, dbm.KEEP_GROUP)
        _select(app, "lookup_254_lang").set_value("German")
        app.run()
        next(button for button in app.button if button.label == "Save language and translation").click()
        app.run()
        self.assertEqual(_row(254)["l10n"], "German")
        self.assertEqual(_row(254)["translation_group"], 253)
        self.assertEqual(_row(253)["translation_group"], 253)

    def test_language_only_lookup_save_keeps_sole_member_group(self):
        with dbm.get_db_connection() as conn:
            conn.execute("UPDATE articles SET translation_group = 253 WHERE id = 253")
        app = _run_page()
        _lookup(app, 253)
        choice = _select(app, "lookup_253_choice")
        self.assertEqual(choice.value, dbm.KEEP_GROUP)
        labels = [str(option) for option in choice.options]
        self.assertTrue(any("Keep current group 253" in label and "253" in label for label in labels))
        _select(app, "lookup_253_lang").set_value("German")
        app.run()
        next(button for button in app.button if button.label == "Save language and translation").click()
        app.run()
        self.assertEqual(_row(253)["l10n"], "German")
        self.assertEqual(_row(253)["translation_group"], 253)

    def test_stale_lookup_save_is_refused_and_widgets_reload(self):
        with dbm.get_db_connection() as conn:
            conn.execute("UPDATE articles SET translation_group = 253 WHERE id = 253")
        app = _run_page()
        _lookup(app, 253)
        self.assertEqual(_select(app, "lookup_253_choice").value, dbm.KEEP_GROUP)
        with dbm.get_db_connection() as conn:
            conn.execute("UPDATE articles SET translation_group = NULL WHERE id = 253")
        next(button for button in app.button if button.label == "Save language and translation").click()
        app.run()
        self.assertEqual(_row(253)["l10n"], "繁中")
        self.assertIsNone(_row(253)["translation_group"])
        errors = _texts(app.error)
        self.assertIn("changed", errors.lower())
        self.assertIsNone(_select(app, "lookup_253_choice").value)

    def test_stale_approve_is_refused_and_widgets_reload(self):
        app = _run_page()
        self.assertIsNone(_select(app, "review_254_choice").value)
        with dbm.get_db_connection() as conn:
            conn.execute("UPDATE articles SET translation_group = 253 WHERE id IN (253, 254)")
        with patch("email_utils.configured_publisher") as publisher:
            publisher.return_value.publish_email.return_value = True
            _approve_button(app, 254).click()
            app.run()
            publisher.return_value.publish_email.assert_not_called()
        self.assertEqual(_row(254)["is_censored"], dbm.Article_State["pending"])
        self.assertEqual(_row(254)["translation_group"], 253)
        errors = _texts(app.error)
        self.assertIn("changed", errors.lower())
        self.assertEqual(_select(app, "review_254_choice").value, dbm.KEEP_GROUP)

    def test_invalid_older_id_blocks_approve_and_save(self):
        app = _run_page()
        _number(app, "review_254_older").set_value(9999)
        app.run()
        with patch("email_utils.configured_publisher") as publisher:
            publisher.return_value.publish_email.return_value = True
            _approve_button(app, 254).click()
            app.run()
            publisher.return_value.publish_email.assert_not_called()
        self.assertEqual(_row(254)["is_censored"], dbm.Article_State["pending"])
        self.assertIn("9999", _texts(app.error))

        _lookup(app, 253)
        _number(app, "lookup_253_older").set_value(9999)
        app.run()
        next(button for button in app.button if button.label == "Save language and translation").click()
        app.run()
        self.assertEqual(_row(253)["l10n"], "繁中")
        self.assertIn("9999", _texts(app.error))

    def test_review_message_sits_with_review_and_clears_on_next_interaction(self):
        app = _run_page()
        with patch("email_utils.configured_publisher") as publisher:
            publisher.return_value.publish_email.return_value = True
            publisher.return_value.last_error = None
            _approve_button(app, 254).click()
            app.run()
        successes = _texts(app.success)
        self.assertIn("254", successes)
        review_at = next(
            index for index, item in enumerate(app.subheader)
            if "Review" in str(item.value) and "Feedback" in str(item.value)
        )
        self.assertGreaterEqual(review_at, 0)
        # The result is stored for the review section, not as a page-top flash.
        self.assertIn("254", str(app.session_state["art_mgmt_review_flash"]["message"]))
        _select(app, "review_255_lang").set_value("日本語")
        app.run()
        self.assertNotIn("254", _texts(app.success))
        self.assertNotIn("art_mgmt_review_flash", app.session_state)

    def test_email_failure_says_approval_was_saved_and_shows_the_reason(self):
        app = _run_page()
        with patch("email_utils.configured_publisher") as publisher:
            publisher.return_value.publish_email.return_value = False
            publisher.return_value.last_error = "smtp-auth"
            _approve_button(app, 254).click()
            app.run()
        self.assertEqual(_row(254)["is_censored"], dbm.Article_State["approved"])
        errors = _texts(app.error)
        self.assertIn("approved and saved", errors.lower())
        self.assertIn("smtp-auth", errors)
        self.assertIn("254", errors)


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
