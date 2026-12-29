"""Activity logging with a caller URL, including portal login and logout."""
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import funcUtils as fu
import nav
from public_urls import portal_url
import streamlit as st


EMAIL = "mkaoy2k@gmail.com"
PORTAL = "https://www.ftrees.app"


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


def _load_ftrees():
    blank = _Session()
    with patch.object(st, "set_page_config"), patch(
        "db_utils.init_db", return_value=None
    ), patch.object(st, "session_state", blank):
        import fTrees
    return fTrees


ft = _load_ftrees()


class ActivityLogFileTests(unittest.TestCase):
    def setUp(self):
        self._cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def _log_path(self):
        month = datetime.now().strftime("%m")
        return Path("data") / f"{month}.log"

    def test_writes_timestamp_email_action_and_caller(self):
        fu.log_activity(EMAIL, "login", PORTAL)
        lines = self._log_path().read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        parsed = fu.parse_activity_log_line(lines[0])
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["user_id"], EMAIL)
        self.assertEqual(parsed["action"], "login")
        self.assertEqual(parsed["caller"], PORTAL)
        datetime.strptime(parsed["timestamp"], "%Y-%m-%d %H:%M:%S")
        self.assertEqual(lines[0].count(","), 3)
        self.assertTrue(lines[0].endswith(f",{EMAIL},login,{PORTAL}"))

    def test_omitted_caller_still_writes_four_fields(self):
        fu.log_activity(EMAIL, "logout")
        line = self._log_path().read_text(encoding="utf-8").splitlines()[0]
        parsed = fu.parse_activity_log_line(line)
        self.assertEqual(parsed["action"], "logout")
        self.assertEqual(parsed["caller"], "")
        self.assertTrue(line.endswith(f",{EMAIL},logout,"))

    def test_parser_accepts_legacy_three_column_lines(self):
        parsed = fu.parse_activity_log_line("2026-12-16 19:51:56,mkaoy2k@gmail.com,login")
        self.assertEqual(parsed["timestamp"], "2026-12-16 19:51:56")
        self.assertEqual(parsed["user_id"], EMAIL)
        self.assertEqual(parsed["action"], "login")
        self.assertEqual(parsed["caller"], "")

    def test_parser_accepts_new_four_column_lines(self):
        parsed = fu.parse_activity_log_line(
            "2026-12-16 19:51:56,mkaoy2k@gmail.com,login,https://www.ftrees.app"
        )
        self.assertEqual(parsed["caller"], PORTAL)
        self.assertEqual(parsed["action"], "login")

    def test_parser_rejects_malformed_lines(self):
        self.assertIsNone(fu.parse_activity_log_line(""))
        self.assertIsNone(fu.parse_activity_log_line("not-a-log-line"))
        self.assertIsNone(fu.parse_activity_log_line("2026-12-16,email,login"))
        self.assertIsNone(fu.parse_activity_log_line(None))

    def test_cleanup_keeps_recent_legacy_and_new_lines(self):
        now = datetime.now()
        recent = now.strftime("%Y-%m-%d %H:%M:%S")
        old = (now - timedelta(days=400)).strftime("%Y-%m-%d %H:%M:%S")
        log_path = self._log_path()
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            "\n".join([
                f"{old},old@example.com,login",
                f"{recent},legacy@example.com,logout",
                f"{recent},{EMAIL},login,{PORTAL}",
                "broken-line",
            ]) + "\n",
            encoding="utf-8",
        )
        fu.log_activity(EMAIL, "logout", PORTAL)
        kept = log_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(kept), 3)
        self.assertTrue(any(line.endswith(",legacy@example.com,logout") for line in kept))
        self.assertTrue(any(line.endswith(f",{EMAIL},login,{PORTAL}") for line in kept))
        self.assertTrue(any(line.endswith(f",{EMAIL},logout,{PORTAL}") for line in kept))
        self.assertFalse(any("old@example.com" in line for line in kept))
        self.assertFalse(any(line == "broken-line" for line in kept))


class PortalCallerLoggingTests(unittest.TestCase):
    def setUp(self):
        self.ss = _Session()
        self.ss.show_forgot_password = False
        self.calls = []
        self.login_clicked = False
        self.forgot_clicked = False
        self.email_value = EMAIL
        self.password_value = "secret"
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(st, "session_state", self.ss))
        self.stack.enter_context(patch.object(st, "query_params", {}))
        self.stack.enter_context(patch.object(st, "empty", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "header", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "title", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "markdown", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "html", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "error", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "container", lambda *a, **k: _CM()))
        self.stack.enter_context(patch.object(st, "columns", self._columns))
        self.stack.enter_context(patch.object(st, "form", lambda *a, **k: _CM()))
        self.stack.enter_context(patch.object(st, "text_input", self._text_input))
        self.stack.enter_context(patch.object(st, "button", self._button))
        self.stack.enter_context(patch.object(st, "form_submit_button", self._form_submit))
        self.stack.enter_context(patch.object(st, "rerun", self._rerun))
        self.stack.enter_context(patch.object(ft.nav, "hide_default_navigation", lambda: None))
        self.stack.enter_context(patch.object(ft.au, "login_allowed", lambda email: True))
        self.stack.enter_context(patch.object(ft.au, "clear_auth_attempts", lambda *a, **k: None))
        self.stack.enter_context(patch.object(ft.au, "record_auth_attempt", lambda *a, **k: None))
        self.stack.enter_context(
            patch.object(ft.fu, "log_activity", side_effect=self._record)
        )
        self.stack.enter_context(patch.dict(os.environ, {"FT_SVR": PORTAL}, clear=False))

    def _record(self, user_id, action, caller=None):
        self.calls.append((user_id, action, caller))

    def _columns(self, spec):
        count = len(spec) if isinstance(spec, (list, tuple)) else int(spec)
        return tuple(_CM() for _ in range(count))

    def _text_input(self, label, **kwargs):
        if kwargs.get("type") == "password" or kwargs.get("key") == "login_password":
            return self.password_value
        return self.email_value

    def _button(self, label, **kwargs):
        key = kwargs.get("key")
        if key == "nav_logout" or label == "Logout" or str(label).endswith("Logout"):
            return self.login_clicked
        if kwargs.get("type") == "primary" and key != "nav_logout":
            return self.login_clicked
        return self.forgot_clicked

    def _form_submit(self, label, **kwargs):
        if kwargs.get("type") == "primary":
            return self.login_clicked
        return self.forgot_clicked

    def _rerun(self, *args, **kwargs):
        raise _Rerun()

    def test_platform_admin_login_logs_portal_url(self):
        self.login_clicked = True
        with patch.object(ft.au, "verify_padmin", return_value=True):
            with self.assertRaises(_Rerun):
                ft.show_login_page()
        self.assertEqual(self.calls, [(EMAIL, "login", portal_url())])
        self.assertEqual(self.calls[0][2], PORTAL)

    def test_family_admin_login_logs_portal_url(self):
        self.login_clicked = True
        with patch.object(ft.au, "verify_padmin", return_value=False), patch.object(
            ft.au, "verify_fadmin", return_value=True
        ):
            with self.assertRaises(_Rerun):
                ft.show_login_page()
        self.assertEqual(self.calls, [(EMAIL, "login", PORTAL)])

    def test_family_member_login_logs_portal_url(self):
        self.login_clicked = True
        with patch.object(ft.au, "verify_padmin", return_value=False), patch.object(
            ft.au, "verify_fadmin", return_value=False
        ), patch.object(ft.au, "verify_fmember", return_value=True):
            with self.assertRaises(_Rerun):
                ft.show_login_page()
        self.assertEqual(self.calls, [(EMAIL, "login", PORTAL)])

    def test_failed_login_does_not_log_activity(self):
        self.login_clicked = True
        with patch.object(ft.au, "verify_padmin", return_value=False), patch.object(
            ft.au, "verify_fadmin", return_value=False
        ), patch.object(ft.au, "verify_fmember", return_value=False):
            ft.show_login_page()
        self.assertEqual(self.calls, [])

    def test_sidebar_logout_logs_portal_url(self):
        self.ss.user_email = EMAIL
        self.ss.user_state = 1
        self.login_clicked = True
        sidebar = _CM()
        self.stack.enter_context(patch.object(st, "sidebar", sidebar))
        self.stack.enter_context(patch.object(st, "title", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "subheader", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "page_link", lambda *a, **k: None))
        self.stack.enter_context(patch.object(nav.fu, "log_activity", side_effect=self._record))
        self.stack.enter_context(patch.object(nav, "hide_default_navigation", lambda: None))
        self.stack.enter_context(patch.object(nav, "_ui_texts", lambda: {"logout": "Logout", "navigation": "Navigation"}))
        with self.assertRaises(_Rerun):
            nav.render_sidebar()
        self.assertEqual(self.calls, [(EMAIL, "logout", PORTAL)])

    def test_sidebar_logout_without_email_skips_the_log(self):
        self.ss.user_email = None
        self.ss.user_state = 1
        self.login_clicked = True
        sidebar = _CM()
        self.stack.enter_context(patch.object(st, "sidebar", sidebar))
        self.stack.enter_context(patch.object(st, "title", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "subheader", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "page_link", lambda *a, **k: None))
        self.stack.enter_context(patch.object(nav.fu, "log_activity", side_effect=self._record))
        self.stack.enter_context(patch.object(nav, "hide_default_navigation", lambda: None))
        self.stack.enter_context(patch.object(nav, "_ui_texts", lambda: {"logout": "Logout", "navigation": "Navigation"}))
        with self.assertRaises(_Rerun):
            nav.render_sidebar()
        self.assertEqual(self.calls, [])

    def test_call_sites_pass_a_caller_url(self):
        sources = {
            "fTrees.py": (ROOT / "fTrees.py").read_text(encoding="utf-8"),
            "nav.py": (ROOT / "nav.py").read_text(encoding="utf-8"),
            "ops_artHttp.py": (ROOT / "ops_artHttp.py").read_text(encoding="utf-8"),
        }
        self.assertEqual(sources["fTrees.py"].count("fu.log_activity(email, 'login', portal_url())"), 3)
        self.assertIn('fu.log_activity(email, "logout", portal_url())', sources["nav.py"])
        self.assertIn('fu.log_activity(identity.get("email") or email, "login", editor_public_url())', sources["ops_artHttp.py"])
        self.assertIn('fu.log_activity(email, "logout", editor_public_url())', sources["ops_artHttp.py"])


if __name__ == "__main__":
    unittest.main()
