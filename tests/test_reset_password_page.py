"""Reset-password page: success must not also show the expired-token error.

After a successful reset the token row is deleted, then Streamlit reruns
the page. The link token is still in the URL on that rerun. Validating it
again paints "invalid or expired token" under the success message.
"""
import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st


class _Session(dict):
    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError:
            raise AttributeError(key)

    def __setattr__(self, key, value):
        self[key] = value

    def __delattr__(self, key):
        try:
            del self[key]
        except KeyError:
            raise AttributeError(key)


class _Rerun(BaseException):
    """Stands in for Streamlit's RerunException, which is not an Exception."""


class _CM:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _Conn:
    def __init__(self, events):
        self._events = events

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        self._events.append(("sql", " ".join(sql.split())))

    def commit(self):
        return None


def _load_ftrees():
    # Importing the portal runs page setup and session init. Neither belongs
    # in this test: the page function is what we drive.
    blank = _Session()
    with patch.object(st, "set_page_config"), patch(
        "db_utils.init_db", return_value=None
    ), patch.object(st, "session_state", blank):
        import fTrees
    return fTrees


ft = _load_ftrees()

TOKEN = "good-reset-token"
OTHER = "later-reset-token"
EMAIL = "member@example.com"
SUCCESS = "SENTINEL_SUCCESS"
INVALID = "SENTINEL_INVALID"
BACK = "SENTINEL_BACK"


class ResetPasswordPageTests(unittest.TestCase):
    def setUp(self):
        self.ss = _Session()
        self.qp = {}
        self.live = set()
        self.events = []
        self.recorded = {
            "errors": [],
            "successes": [],
            "buttons": [],
            "forms": [],
            "headers": [],
            "titles": [],
            "markdowns": [],
            "writes": [],
        }
        self.submit = False
        self.click_back = False
        self._ui_texts = ft.UI_TEXTS
        ft.UI_TEXTS = {
            "back_to_login": BACK,
            "reset_password_success": SUCCESS,
            "reset_token_invalid": INVALID,
            "reset_request_message": "SENTINEL_REQUEST",
        }
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.addCleanup(self._restore_texts)
        self.stack.enter_context(patch.object(st, "session_state", self.ss))
        self.stack.enter_context(patch.object(st, "query_params", self.qp))
        self.stack.enter_context(patch.object(st, "header", self._header))
        self.stack.enter_context(patch.object(st, "title", self._title))
        self.stack.enter_context(patch.object(st, "markdown", self._markdown))
        self.stack.enter_context(patch.object(st, "html", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "write", self._write))
        self.stack.enter_context(patch.object(st, "error", self._error))
        self.stack.enter_context(patch.object(st, "success", self._success))
        self.stack.enter_context(patch.object(st, "button", self._button))
        self.stack.enter_context(patch.object(st, "columns", self._columns))
        self.stack.enter_context(patch.object(st, "form", self._form))
        self.stack.enter_context(patch.object(st, "text_input", self._text_input))
        self.stack.enter_context(
            patch.object(st, "form_submit_button", self._form_submit)
        )
        self.stack.enter_context(patch.object(st, "rerun", self._rerun))
        self.stack.enter_context(
            patch.object(ft.au, "validate_password_reset_token", self._validate)
        )
        self.stack.enter_context(
            patch.object(ft.au, "delete_password_reset_token", self._delete)
        )
        self.stack.enter_context(
            patch.object(ft.dbm, "get_db_connection", lambda: _Conn(self.events))
        )

    def _restore_texts(self):
        ft.UI_TEXTS = self._ui_texts

    def _header(self, text, **kwargs):
        self.recorded["headers"].append(str(text))

    def _title(self, text, **kwargs):
        self.recorded["titles"].append(str(text))

    def _markdown(self, text, **kwargs):
        self.recorded["markdowns"].append(str(text))

    def _write(self, text, **kwargs):
        self.recorded["writes"].append(str(text))

    def _error(self, message):
        self.recorded["errors"].append(message)

    def _success(self, message):
        self.recorded["successes"].append(message)

    def _button(self, label, **kwargs):
        self.recorded["buttons"].append(label)
        return self.click_back

    def _columns(self, spec):
        return _CM(), _CM(), _CM()

    def _form(self, name):
        self.recorded["forms"].append(name)
        return _CM()

    def _text_input(self, label, **kwargs):
        return "new-password-value"

    def _form_submit(self, label, **kwargs):
        return self.submit

    def _rerun(self, *args, **kwargs):
        raise _Rerun()

    def _validate(self, token):
        self.events.append(("validate", token))
        if token in self.live:
            return True, EMAIL
        return False, None

    def _delete(self, token):
        self.events.append(("delete", token))
        self.live.discard(token)

    def _begin_render(self):
        self.recorded["errors"].clear()
        self.recorded["successes"].clear()
        self.recorded["buttons"].clear()
        self.recorded["forms"].clear()
        self.recorded["headers"].clear()
        self.recorded["titles"].clear()
        self.recorded["markdowns"].clear()
        self.recorded["writes"].clear()

    def _settled(self, token=None):
        """Paint the page, following reruns. ``token`` is put back each run.

        The post-submit rerun still has the link token in the address bar.
        Forcing it back reproduces that, even if an earlier run removed it.
        """
        for _ in range(4):
            if token is not None:
                self.qp["token"] = token
            self._begin_render()
            events_before = len(self.events)
            try:
                ft.show_reset_password_page()
            except _Rerun:
                continue
            return {
                "errors": list(self.recorded["errors"]),
                "successes": list(self.recorded["successes"]),
                "buttons": list(self.recorded["buttons"]),
                "forms": list(self.recorded["forms"]),
                "headers": list(self.recorded["headers"]),
                "titles": list(self.recorded["titles"]),
                "markdowns": list(self.recorded["markdowns"]),
                "writes": list(self.recorded["writes"]),
                "events_before": events_before,
            }
        self.fail("reset page did not finish rendering")

    def _submit_valid_reset(self):
        self.ss.update(
            {
                "reset_token": TOKEN,
                "reset_email": EMAIL,
                "reset_error": None,
                "reset_success": None,
                "reset_completed": False,
            }
        )
        self.qp["token"] = TOKEN
        self.live.add(TOKEN)
        self.submit = True
        with self.assertRaises(_Rerun):
            ft.show_reset_password_page()
        self.submit = False

    def test_successful_reset_shows_success_without_invalid_token_error(self):
        self._submit_valid_reset()

        self.assertEqual(
            [name for name, _payload in self.events],
            ["validate", "sql", "delete"],
        )
        self.assertIn("UPDATE users", self.events[1][1])
        self.assertEqual(self.events[2][1], TOKEN)
        self.assertNotIn(TOKEN, self.live)
        self.assertTrue(self.ss.reset_completed)
        self.assertEqual(self.ss.reset_success, SUCCESS)
        self.assertIsNone(self.ss.reset_error)
        # The consumed token stays in session so the URL copy is not a new attempt.
        self.assertEqual(self.ss.reset_token, TOKEN)

        # The rerun still carries ?token= from the email link.
        painted = self._settled(token=TOKEN)

        self.assertEqual(painted["successes"], [SUCCESS])
        self.assertEqual(painted["errors"], [])
        self.assertNotIn(INVALID, painted["errors"])
        self.assertEqual(painted["forms"], [])
        self.assertTrue(any(BACK in label for label in painted["buttons"]))
        # The success screen must not validate or delete the token again.
        self.assertEqual(len(self.events), painted["events_before"])
        self.assertNotIn("token", self.qp)

        # Back to Login drops the consumed link so login is not pulled back
        # onto the reset page, where the dead token would show as expired.
        self.click_back = True
        self.qp["token"] = TOKEN
        with self.assertRaises(_Rerun):
            ft.show_reset_password_page()
        self.assertFalse(self.ss.show_forgot_password)
        self.assertFalse(self.ss.reset_completed)
        self.assertNotIn("token", self.qp)
        self.assertEqual(len(self.events), painted["events_before"])

        # A new session opening the same link is a first load of a dead token.
        self.click_back = False
        self.ss.clear()
        self.qp.clear()
        self.qp["token"] = TOKEN
        fresh = self._settled()
        self.assertEqual(fresh["errors"], [INVALID])
        self.assertEqual(fresh["successes"], [])
        self.assertEqual(fresh["forms"], [])
        self.assertEqual(
            [item for item in self.events if item[0] == "delete"],
            [("delete", TOKEN)],
        )

    def test_invalid_token_on_first_load_shows_error(self):
        self.qp["token"] = "expired-token"
        painted = self._settled()
        self.assertEqual(painted["errors"], [INVALID])
        self.assertEqual(painted["successes"], [])
        self.assertEqual(painted["forms"], [])
        self.assertEqual(
            [item for item in self.events if item[0] == "delete"],
            [],
        )
        self.assertNotIn("expired-token", self.live)

    def test_a_later_reset_link_is_not_blocked_by_the_success_screen(self):
        self._submit_valid_reset()
        self._settled(token=TOKEN)

        self.qp["token"] = OTHER
        self.live.add(OTHER)
        painted = self._settled()
        self.assertEqual(painted["forms"], ["reset_password_form"])
        self.assertEqual(painted["successes"], [])
        self.assertEqual(painted["errors"], [])
        self.assertIn(OTHER, self.live)
        self.assertEqual(
            [item for item in self.events if item[0] == "delete"],
            [("delete", TOKEN)],
        )

    def _reset_password_headings(self, painted):
        headings = list(painted["headers"]) + list(painted["titles"])
        for body in painted["markdowns"] + painted["writes"]:
            lowered = body.lower()
            if (
                "<h1" in lowered
                or "<h2" in lowered
                or "<h3" in lowered
                or body.lstrip().startswith("#")
            ):
                headings.append(body)
            elif "Reset Password" in body or "Reset Your Password" in body:
                headings.append(body)
        return [text for text in headings if "Reset Password" in text]

    def test_forgot_password_screen_shows_one_reset_password_heading(self):
        painted = self._settled()
        self.assertEqual(self._reset_password_headings(painted), ["Reset Password"])
        source = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        self.assertIn('st.title("Reset Password")', source)
        self.assertNotIn("_reset_password_heading", source)
        self.assertEqual(painted["forms"], ["request_reset_form"])
        self.assertTrue(any(BACK in label for label in painted["buttons"]))
        intro = "This web-based service is part of the FamilyTrees Platform."
        self.assertFalse(any(intro in text for text in painted["markdowns"] + painted["writes"]))

    def test_reset_token_page_shows_one_reset_password_heading(self):
        self.qp["token"] = TOKEN
        self.live.add(TOKEN)
        painted = self._settled()
        self.assertEqual(self._reset_password_headings(painted), ["Reset Password"])
        self.assertEqual(painted["forms"], ["reset_password_form"])
        self.assertFalse(
            any("Reset Your Password" in text for text in painted["writes"])
        )
        intro = "This web-based service is part of the FamilyTrees Platform."
        self.assertFalse(any(intro in text for text in painted["markdowns"] + painted["writes"]))

    def test_us_catalog_uses_the_reset_sentences(self):
        import json

        us = json.loads((ROOT / "L10N_US.json").read_text(encoding="utf-8"))
        self.assertEqual(us["reset_password_success"], ft._RESET_PASSWORD_SUCCESS)
        self.assertEqual(us["reset_token_invalid"], ft._RESET_TOKEN_INVALID)
