"""Signed-out login page: heading, form, email input, and identifier lookup."""
import inspect
import json
import os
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


def _load_ftrees():
    blank = _Session()
    with patch.object(st, "set_page_config"), patch(
        "db_utils.init_db", return_value=None
    ), patch.object(st, "session_state", blank):
        import fTrees
    return fTrees


ft = _load_ftrees()

EMAIL = "member@example.com"
LEGACY = "legacyuser"


def _channel(value):
    value = value / 255
    if value <= 0.04045:
        return value / 12.92
    return ((value + 0.055) / 1.055) ** 2.4


def _contrast(foreground, background):
    def luminance(color):
        hex_color = color.lstrip("#")
        red = int(hex_color[0:2], 16)
        green = int(hex_color[2:4], 16)
        blue = int(hex_color[4:6], 16)
        return 0.2126 * _channel(red) + 0.7152 * _channel(green) + 0.0722 * _channel(blue)

    lighter = max(luminance(foreground), luminance(background))
    darker = min(luminance(foreground), luminance(background))
    return (lighter + 0.05) / (darker + 0.05)


class StreamlitLoginCapabilityTests(unittest.TestCase):
    def test_pinned_streamlit_text_input_accepts_email_and_autocomplete(self):
        params = inspect.signature(st.text_input).parameters
        self.assertIn("autocomplete", params)
        self.assertTrue(ft._streamlit_supports_email_input())
        self.assertIn("email", str(params["type"].annotation))
        self.assertIn("validate", params)

    def test_login_email_kwargs_keep_non_email_identifiers_submittable(self):
        recorded = {}

        def fake_text_input(label, **kwargs):
            recorded["label"] = label
            recorded["kwargs"] = kwargs
            return LEGACY

        with patch.object(st, "text_input", fake_text_input):
            value = ft._login_email_input("Email")
        self.assertEqual(value, LEGACY)
        kwargs = recorded["kwargs"]
        self.assertEqual(kwargs["key"], "login_email")
        self.assertEqual(kwargs["autocomplete"], "username")
        self.assertEqual(kwargs["type"], "email")
        self.assertEqual(kwargs["validate"], "")
        self.assertEqual(kwargs["icon"], "")
        self.assertEqual(kwargs["placeholder"], "")

    def test_older_streamlit_without_email_type_falls_back(self):
        recorded = {}

        def fake_text_input(label, **kwargs):
            recorded.update(kwargs)
            return EMAIL

        with patch.object(ft, "_streamlit_supports_email_input", return_value=False), patch.object(
            ft, "_text_input_params", return_value={"autocomplete": None, "type": None}
        ), patch.object(st, "text_input", fake_text_input):
            ft._login_email_input("Email")
        self.assertEqual(recorded.get("autocomplete"), "username")
        self.assertNotIn("type", recorded)
        self.assertNotIn("validate", recorded)

    def test_password_autocomplete_is_current_password(self):
        recorded = {}

        def fake_text_input(label, **kwargs):
            recorded.update(kwargs)
            return "secret"

        with patch.object(st, "text_input", fake_text_input):
            ft._login_password_input("Password")
        self.assertEqual(recorded["type"], "password")
        self.assertEqual(recorded["autocomplete"], "current-password")

    def test_scoped_login_button_contrast_meets_wcag_aa(self):
        self.assertLess(_contrast("#FFFFFF", "#FF4B4B"), 4.5)
        self.assertGreaterEqual(_contrast("#FFFFFF", ft._SIGNED_OUT_PRIMARY), 4.5)
        self.assertGreaterEqual(_contrast("#FFFFFF", ft._SIGNED_OUT_PRIMARY_HOVER), 4.5)
        # Global primaryColor #c62828 would fail as text on the dark page.
        self.assertLess(_contrast("#c62828", "#0E1117"), 4.5)
        self.assertGreaterEqual(_contrast("#FF4B4B", "#0E1117"), 4.5)
        source = (ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
        self.assertIn('primaryColor = "#FF4B4B"', source)
        self.assertNotIn("#c62828", source)


class LoginPageRenderTests(unittest.TestCase):
    def setUp(self):
        self.ss = _Session()
        self.ss.show_forgot_password = False
        self.titles = []
        self.headers = []
        self.forms = []
        self.inputs = []
        self.buttons = []
        self.submits = []
        self.errors = []
        self.markdowns = []
        self.events = []
        self.login_clicked = False
        self.forgot_clicked = False
        self.email_value = EMAIL
        self.password_value = "secret"
        self._ui_texts = ft.UI_TEXTS
        ft.UI_TEXTS = {
            "admin": "Admin",
            "login": "Login",
            "email": "Email",
            "password": "Password",
            "forgot": "Forgot",
            "field": "Field",
            "required": "Required",
            "not_found": "Not Found",
            "too_many_attempts": "Too many attempts. Try again later.",
        }
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.addCleanup(self._restore_texts)
        self.stack.enter_context(patch.object(st, "session_state", self.ss))
        self.stack.enter_context(patch.object(st, "query_params", {}))
        self.stack.enter_context(patch.object(st, "empty", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "title", self._title))
        self.stack.enter_context(patch.object(st, "header", self._header))
        self.stack.enter_context(patch.object(st, "markdown", self._markdown))
        self.stack.enter_context(patch.object(st, "html", lambda *a, **k: None))
        self.stack.enter_context(patch.object(st, "error", self._error))
        self.stack.enter_context(patch.object(st, "container", lambda *a, **k: _CM()))
        self.stack.enter_context(patch.object(st, "columns", self._columns))
        self.stack.enter_context(patch.object(st, "form", self._form))
        self.stack.enter_context(patch.object(st, "text_input", self._text_input))
        self.stack.enter_context(patch.object(st, "button", lambda *a, **k: False))
        self.stack.enter_context(patch.object(st, "form_submit_button", self._submit))
        self.stack.enter_context(patch.object(st, "rerun", self._rerun))
        self.stack.enter_context(patch.object(ft.nav, "hide_default_navigation", lambda: None))
        self.stack.enter_context(patch.object(ft, "_apply_signed_out_auth_chrome", lambda: None))
        self.stack.enter_context(patch.dict(os.environ, {"APP_NAME": "FamilyTrees", "RELEASE": ""}, clear=False))

    def _restore_texts(self):
        ft.UI_TEXTS = self._ui_texts

    def _title(self, text, **kwargs):
        self.titles.append(str(text).strip())

    def _header(self, text, **kwargs):
        self.headers.append(str(text))

    def _markdown(self, text, **kwargs):
        self.markdowns.append(str(text))
        self.events.append(("markdown", str(text)))

    def _error(self, message):
        self.errors.append(message)
        self.events.append(("error", message))

    def _columns(self, spec):
        count = len(spec) if isinstance(spec, (list, tuple)) else int(spec)
        return tuple(_CM() for _ in range(count))

    def _form(self, name, **kwargs):
        self.forms.append((name, kwargs))
        return _CM()

    def _text_input(self, label, **kwargs):
        self.inputs.append((label, kwargs))
        if kwargs.get("type") == "password" or kwargs.get("key") == "login_password":
            return self.password_value
        return self.email_value

    def _button(self, label, **kwargs):
        self.buttons.append(label)
        return self.forgot_clicked

    def _submit(self, label, **kwargs):
        self.submits.append(label)
        if kwargs.get("type") == "primary":
            return self.login_clicked
        self.buttons.append(label)
        return self.forgot_clicked

    def _rerun(self, *args, **kwargs):
        raise _Rerun()

    def test_empty_app_name_falls_back_to_familytrees(self):
        with patch.dict(os.environ, {"APP_NAME": "", "RELEASE": ""}, clear=False):
            self.assertEqual(ft._login_heading(), "FamilyTrees")
        with patch.dict(os.environ, {"APP_NAME": "  ", "RELEASE": "2.6"}, clear=False):
            self.assertEqual(ft._login_heading(), "FamilyTrees 2.6")

    def test_login_screen_uses_one_title_and_a_login_form(self):
        ft.show_login_page()
        self.assertEqual(self.titles, ["FamilyTrees"])
        self.assertEqual(self.headers, [])
        self.assertEqual(self.forms[0][0], "login_form")
        self.assertTrue(self.forms[0][1].get("enter_to_submit", True))
        self.assertEqual(self.submits[0], "Login")
        self.assertTrue(any("Forgot" in label for label in self.submits))
        email_kwargs = self.inputs[0][1]
        password_kwargs = self.inputs[1][1]
        self.assertEqual(email_kwargs.get("autocomplete"), "username")
        self.assertEqual(password_kwargs.get("autocomplete"), "current-password")

    def test_forgot_password_works_with_empty_fields(self):
        self.email_value = ""
        self.password_value = ""
        self.forgot_clicked = True
        with self.assertRaises(_Rerun):
            ft.show_login_page()
        self.assertTrue(self.ss.show_forgot_password)
        self.assertEqual(self.errors, [])

    def test_non_email_identifier_still_reaches_login_lookup(self):
        self.email_value = LEGACY
        self.login_clicked = True
        with patch.object(ft.au, "login_allowed", return_value=True), patch.object(
            ft.au, "verify_padmin", return_value=False
        ) as padmin, patch.object(ft.au, "verify_fadmin", return_value=False), patch.object(
            ft.au, "verify_fmember", return_value=True
        ) as member, patch.object(ft.au, "clear_auth_attempts"), patch.object(
            ft.fu, "log_activity"
        ):
            with self.assertRaises(_Rerun):
                ft.show_login_page()
        padmin.assert_called_once_with(LEGACY, "secret")
        member.assert_called_once_with(LEGACY, "secret")
        self.assertTrue(self.ss.authenticated)
        self.assertEqual(self.ss.user_email, LEGACY)

    def test_wrong_password_records_one_attempt(self):
        self.login_clicked = True
        with patch.object(ft.au, "login_allowed", return_value=True), patch.object(
            ft.au, "verify_padmin", return_value=False
        ), patch.object(ft.au, "verify_fadmin", return_value=False), patch.object(
            ft.au, "verify_fmember", return_value=False
        ), patch.object(ft.au, "record_auth_attempt") as recorded:
            ft.show_login_page()
        recorded.assert_called_once_with(EMAIL, "login")
        self.assertTrue(self.errors)
        self.assertFalse(self.ss.get("authenticated"))

    def test_login_source_puts_login_submit_before_forgot(self):
        source = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        start = source.index("def show_login_page()")
        page = source[start:]
        form_at = page.index('with st.form("login_form"')
        login_at = page.index("login_clicked = st.form_submit_button")
        forgot_at = page.index("forgot_clicked = st.form_submit_button")
        self.assertLess(form_at, login_at)
        self.assertLess(login_at, forgot_at)
        self.assertIn("enter_to_submit=True", page)
        self.assertIn("st.title(_login_heading())", page)
        self.assertNotIn("MutationObserver", source)
        self.assertNotIn("data-portal-auth-form", source)
        self.assertNotIn("_AUTH_FORM_ANCESTOR_JS", source)
        member = source[
            source.index("def show_fmember_content()"):source.index("def show_fadmin_content()")
        ]
        admin = source[
            source.index("def show_fadmin_content()"):source.index("def show_front_end()")
        ]
        self.assertNotIn("st.title(", member)
        self.assertNotIn("st.title(", admin)

    def _intro_markdown(self):
        matches = [
            text for text in self.markdowns
            if ft._LOGIN_INTRO in text or "\n- " in text
        ]
        self.assertTrue(matches, self.markdowns)
        return matches[-1]

    def test_login_screen_shows_intro_paragraph_and_role_list_below_the_form(self):
        ft.show_login_page()
        intro = self._intro_markdown()
        self.assertIn(ft._LOGIN_INTRO, intro)
        self.assertIn(f"- {ft._LOGIN_INTRO_MEMBER}", intro)
        self.assertIn(f"- {ft._LOGIN_INTRO_FAMILY_ADMIN}", intro)
        self.assertIn(f"- {ft._LOGIN_INTRO_PLATFORM_ADMIN}", intro)
        self.assertEqual(intro.count("\n- "), 3)
        self.assertFalse(intro.lstrip().startswith("#"))
        self.assertEqual(self.titles, ["FamilyTrees"])
        self.assertEqual(self.headers, [])
        heading_at = next(i for i, event in enumerate(self.events) if event[0] == "markdown")
        intro_at = next(
            i for i, event in enumerate(self.events)
            if event[0] == "markdown" and ft._LOGIN_INTRO in event[1]
        )
        self.assertLess(heading_at, intro_at)
        source = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        page = source[source.index("def show_login_page()"):source.index("def show_fmember_sidebar()")]
        form_at = page.index('with st.form("login_form"')
        intro_src = page.index("_show_login_intro()")
        self.assertLess(form_at, intro_src)
        self.assertLess(page.index("st.error("), intro_src)
        form_block = page[form_at:page.index("if forgot_clicked:")]
        self.assertNotIn("_show_login_intro()", form_block)
        self.assertEqual(page.count("st.title("), 1)
        self.assertNotIn("st.header(", page)
        self.assertNotIn("st.subheader(", page)

    def test_login_intro_uses_the_active_language(self):
        ft.UI_TEXTS = {
            **ft.UI_TEXTS,
            "login_intro": "TW_INTRO",
            "login_intro_member": "TW_MEMBER",
            "login_intro_family_admin": "TW_FAMILY_ADMIN",
            "login_intro_platform_admin": "TW_PLATFORM_ADMIN",
        }
        ft.show_login_page()
        intro = "\n".join(self.markdowns)
        self.assertIn("TW_INTRO", intro)
        self.assertIn("- TW_MEMBER", intro)
        self.assertIn("- TW_FAMILY_ADMIN", intro)
        self.assertIn("- TW_PLATFORM_ADMIN", intro)
        self.assertNotIn(ft._LOGIN_INTRO, intro)

    def test_missing_login_intro_keys_fall_back_to_english(self):
        ft.show_login_page()
        intro = self._intro_markdown()
        self.assertIn(ft._LOGIN_INTRO, intro)
        self.assertIn(ft._LOGIN_INTRO_MEMBER, intro)
        self.assertIn(ft._LOGIN_INTRO_FAMILY_ADMIN, intro)
        self.assertIn(ft._LOGIN_INTRO_PLATFORM_ADMIN, intro)

    def test_login_error_stays_above_the_intro(self):
        self.login_clicked = True
        with patch.object(ft.au, "login_allowed", return_value=True), patch.object(
            ft.au, "verify_padmin", return_value=False
        ), patch.object(ft.au, "verify_fadmin", return_value=False), patch.object(
            ft.au, "verify_fmember", return_value=False
        ), patch.object(ft.au, "record_auth_attempt"):
            ft.show_login_page()
        error_at = next(i for i, event in enumerate(self.events) if event[0] == "error")
        intro_at = next(
            i for i, event in enumerate(self.events)
            if event[0] == "markdown" and ft._LOGIN_INTRO in event[1]
        )
        self.assertLess(error_at, intro_at)
        self.assertTrue(self.errors)

    def test_reset_password_screen_does_not_show_the_login_intro(self):
        self.ss.show_forgot_password = True
        with patch.object(ft, "show_reset_password_page") as reset:
            ft.show_login_page()
        reset.assert_called_once_with()
        self.assertFalse(any(ft._LOGIN_INTRO in text for text in self.markdowns))
        source = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        reset_fn = source[
            source.index("def show_reset_password_page()"):source.index("def show_login_page()")
        ]
        self.assertNotIn("_show_login_intro", reset_fn)
        self.assertNotIn("login_intro", reset_fn)


LOGIN_INTRO_KEYS = (
    "login_intro",
    "login_intro_member",
    "login_intro_family_admin",
    "login_intro_platform_admin",
)
CATALOGS = (
    "L10N_US.json",
    "L10N_CN.json",
    "L10N_TW.json",
    "L10N_JP.json",
    "L10N_KR.json",
    "L10N_DE.json",
    "L10N_DK.json",
    "L10N_FR.json",
    "L10N_LT.json",
    "L10N_PL.json",
    "L10N_ES.json",
)
LEAKED_PAGE_NAMES = ("family media", "csv editor", "json editor")
ROLE_TERMS = {
    "L10N_US.json": ("family tree", "Family administrators", "Platform administrators"),
    "L10N_TW.json": ("族譜", "家族管理員", "平台管理員"),
    "L10N_CN.json": ("家谱", "家族管理员", "平台管理员"),
    "L10N_JP.json": ("家系図", "家族管理者", "プラットフォーム管理者"),
    "L10N_KR.json": ("가계도", "가족 관리자", "플랫폼 관리자"),
    "L10N_DK.json": ("familie træ", "Familieadministrator", "Platformsadministrator"),
    "L10N_DE.json": ("Familienstammbaum", "Familienadministrator", "Plattform-Administrator"),
    "L10N_FR.json": ("arbre généalogique", "administrateur", "plateforme"),
    "L10N_LT.json": ("giminės med", "Šeimos administrator", "Platformos administrator"),
    "L10N_PL.json": ("drzewo genealogiczne", "Administratorzy rodziny", "Administratorzy platformy"),
    "L10N_ES.json": ("árbol genealógico", "administradores familiares", "administradores de la plataforma"),
}


class LoginIntroCatalogTests(unittest.TestCase):
    def test_us_and_tw_use_the_requested_sentences(self):
        us = json.loads((ROOT / "L10N_US.json").read_text(encoding="utf-8"))
        tw = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        self.assertEqual(us["login_intro"], ft._LOGIN_INTRO)
        self.assertEqual(us["login_intro_member"], ft._LOGIN_INTRO_MEMBER)
        self.assertEqual(us["login_intro_family_admin"], ft._LOGIN_INTRO_FAMILY_ADMIN)
        self.assertEqual(us["login_intro_platform_admin"], ft._LOGIN_INTRO_PLATFORM_ADMIN)
        self.assertEqual(tw["family_tree"], "族譜")
        self.assertEqual(
            tw["login_intro"],
            "本網站服務是 FamilyTrees 平台的一部分，提供已註冊的家族成員與管理員管理前端使用者和後端資料庫。透過這項服務：",
        )
        self.assertEqual(
            tw["login_intro_member"],
            "已註冊的成員可以查看家族資料，並瀏覽自己的族譜。",
        )
        self.assertEqual(tw["login_intro_family_admin"], "家族管理員可以管理家族成員的資料。")
        self.assertEqual(tw["login_intro_platform_admin"], "平台管理員可以管理所有族譜。")
        self.assertNotIn("家族樹", tw["login_intro_member"])
        self.assertNotIn("家族樹", tw["login_intro_platform_admin"])

    def test_every_catalog_appends_fluent_login_intro_copy(self):
        us = json.loads((ROOT / "L10N_US.json").read_text(encoding="utf-8"))
        for leaked in LEAKED_PAGE_NAMES:
            for key in LOGIN_INTRO_KEYS:
                self.assertNotIn(leaked, us[key].lower())
        for name in CATALOGS:
            data = json.loads((ROOT / name).read_text(encoding="utf-8"))
            keys = list(data)
            self.assertEqual(keys[-4:], list(LOGIN_INTRO_KEYS), name)
            for key in LOGIN_INTRO_KEYS:
                self.assertTrue(data[key].strip(), f"{name} {key}")
                self.assertNotEqual(data[key], key)
            self.assertIn("FamilyTrees", data["login_intro"], name)
            tree, family_admin, platform_admin = ROLE_TERMS[name]
            blob = " ".join(data[key] for key in LOGIN_INTRO_KEYS)
            self.assertIn(tree, blob, name)
            self.assertIn(family_admin, blob, name)
            self.assertIn(platform_admin, blob, name)
            if name != "L10N_US.json":
                self.assertNotEqual(data["login_intro"], us["login_intro"], name)
                self.assertNotEqual(data["login_intro_member"], us["login_intro_member"], name)

