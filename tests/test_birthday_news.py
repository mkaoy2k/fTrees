"""Owon birthday list filter, access, and multilingual News articles.

These tests use an isolated schema. SMTP is never opened.
"""
import json
import os
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("FAMILY_ID", "1")
os.environ.setdefault("FLASK_SECRET_KEY", "birthday-news-test")
os.environ.setdefault("LOGGING", "ERROR")
os.environ.setdefault("L10N", "US")

import birthday_news
import db_utils as dbm
import nav
import seo
from tests.db_harness import IsolatedSchema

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
NEW_UI_KEYS = (
    "birthday_publish_confirm",
    "birthday_family_denied",
    "birthday_email_already_sent",
    "birthday_email_skipped",
    "birthday_email_skipped_short",
    "birthday_email_result",
    "birthday_articles_result",
)


def _insert_family(family_id, name):
    with dbm.get_db_connection() as conn:
        conn.execute(
            "INSERT INTO families (id, name) VALUES (%s, %s)",
            (family_id, name),
        )
        conn.commit()


def _insert_member(name, born, family_id, *, deceased=False, email=None, precision="exact"):
    with dbm.get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO members (
                name, born, born_date_precision, is_deceased,
                sex, gen_order, family_id, email
            )
            VALUES (%s, %s, %s, %s, 'F', 1, %s, %s)
            """,
            (name, born, precision, deceased, family_id, email),
        )
        conn.commit()


class BirthdayFamilyFilterTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        IsolatedSchema.setUp(self)
        dbm.init_db()
        _insert_family(1, "Owon")
        _insert_family(2, "Other")

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def test_list_keeps_living_owon_members_with_exact_dates(self):
        _insert_member("Ada Owon", "1990-05-03", 1, email="ada@example.com")
        _insert_member("Dead Owon", "1980-05-04", 1, deceased=True)
        _insert_member("Other Family", "1991-05-05", 2)
        _insert_member("Year Only", "1992-05-01", 1, precision="year")
        _insert_member("June Owon", "1993-06-01", 1)
        names = [row["name"] for row in dbm.get_members_when_born_in(5)]
        self.assertEqual(names, ["Ada Owon"])
        other = [row["name"] for row in dbm.get_members_when_born_in(5, family_id=2)]
        self.assertEqual(other, ["Other Family"])

    def test_birthday_family_id_defaults_to_owon_constant(self):
        self.assertEqual(dbm.OWON_FAMILY_ID, 1)
        with patch.dict(os.environ, {"BIRTHDAY_FAMILY_ID": ""}, clear=False):
            self.assertEqual(dbm.birthday_family_id(), 1)
        with patch.dict(os.environ, {"BIRTHDAY_FAMILY_ID": "2"}, clear=False):
            self.assertEqual(dbm.birthday_family_id(), 2)


class BirthdayAccessTests(unittest.TestCase):
    def test_platform_admin_and_owon_family_admin_are_allowed(self):
        self.assertTrue(birthday_news.birthday_access_allowed(dbm.User_State["p_admin"], 99))
        self.assertTrue(birthday_news.birthday_access_allowed(dbm.User_State["f_admin"], 1))
        self.assertTrue(birthday_news.birthday_access_allowed(dbm.User_State["f_admin"], "1"))

    def test_other_family_admin_and_members_are_refused(self):
        self.assertFalse(birthday_news.birthday_access_allowed(dbm.User_State["f_admin"], 2))
        self.assertFalse(birthday_news.birthday_access_allowed(dbm.User_State["f_admin"], None))
        self.assertFalse(birthday_news.birthday_access_allowed(dbm.User_State["f_member"], 1))

    def test_sidebar_hides_birthday_for_another_family_admin(self):
        texts = {"birthday": "Birthday"}
        hidden = [
            item["page"]
            for item in nav.navigation_links(dbm.User_State["f_admin"], texts, family_id=2)
        ]
        shown = [
            item["page"]
            for item in nav.navigation_links(dbm.User_State["f_admin"], texts, family_id=1)
        ]
        platform = [
            item["page"]
            for item in nav.navigation_links(dbm.User_State["p_admin"], texts, family_id=2)
        ]
        self.assertNotIn("pages/9_birthday.py", hidden)
        self.assertIn("pages/9_birthday.py", shown)
        self.assertIn("pages/9_birthday.py", platform)

    def test_page_refuses_before_querying(self):
        source = (ROOT / "pages" / "9_birthday.py").read_text(encoding="utf-8")
        self.assertIn("birthday_news.birthday_access_allowed", source)
        self.assertIn("_require_birthday_access()", source)
        self.assertLess(source.index("_require_birthday_access()"), source.index("sidebar()"))
        self.assertIn("family_id=dbm.birthday_family_id()", source)


class BirthdayArticleContentTests(unittest.TestCase):
    MEMBERS = [
        {
            "id": 17,
            "name": "Ada <script>",
            "born": date(1990, 5, 11),
            "email": "ada@example.com",
        },
        {
            "id": 18,
            "name": "Ben",
            "born": "1988-05-03",
            "email": "ben@example.com",
        },
    ]

    def test_eleven_languages_use_journal_l10n_codes(self):
        self.assertEqual(len(birthday_news.JOURNAL_LANGUAGES), 11)
        self.assertEqual(set(birthday_news.JOURNAL_LANGUAGES), set(fu_languages()))
        articles = birthday_news.build_articles(5, 2026, self.MEMBERS)
        self.assertEqual(len(articles), 11)
        titles = [row["title"] for row in articles]
        self.assertEqual(len(titles), len(set(titles)))
        for row in articles:
            self.assertIn(row["l10n"], birthday_news.JOURNAL_LANGUAGES)
            self.assertEqual(row["category"], "News")
            self.assertEqual(row["is_censored"], dbm.Article_State["approved"])
            self.assertIn("2026", row["title"])
            self.assertTrue(row["title"])

    def test_articles_omit_year_email_and_member_id_and_escape_names(self):
        for lang in birthday_news.JOURNAL_LANGUAGES:
            content = birthday_news.article_content(lang, 5, 2026, self.MEMBERS)
            self.assertNotIn("1990", content)
            self.assertNotIn("1988", content)
            self.assertNotIn("ada@example.com", content)
            self.assertNotIn("ben@example.com", content)
            self.assertNotIn(">17<", content)
            self.assertNotIn(">18<", content)
            self.assertIn("Ada &lt;script&gt;", content)
            self.assertNotIn("Ada <script>", content)
            self.assertNotIn("<h1", content.lower())
            self.assertNotIn("<!DOCTYPE", content)
            self.assertNotIn("<html", content.lower())
            self.assertNotIn("<body", content.lower())
            self.assertIn("owon-bday-card", content)
            self.assertIn(".owon-bday-card", content)
            ben_at = content.index("Ben")
            ada_at = content.index("Ada")
            self.assertLess(ben_at, ada_at)

    def test_month_day_formats_are_localized_without_year(self):
        born = date(1990, 5, 3)
        self.assertEqual(birthday_news.format_month_day("US", born), "May 3")
        self.assertEqual(birthday_news.format_month_day("繁中", born), "5月3日")
        self.assertEqual(birthday_news.format_month_day("简中", born), "5月3日")
        self.assertEqual(birthday_news.format_month_day("日本語", born), "5月3日")
        self.assertEqual(birthday_news.format_month_day("한국어", born), "5월 3일")
        self.assertEqual(birthday_news.format_month_day("Danish", born), "3. maj")
        self.assertEqual(birthday_news.format_month_day("German", born), "3. Mai")
        self.assertEqual(birthday_news.format_month_day("French", born), "3 mai")
        self.assertEqual(birthday_news.format_month_day("Lithuanian", born), "gegužės 3 d.")
        self.assertEqual(birthday_news.format_month_day("Polish", born), "3 maja")
        self.assertEqual(birthday_news.format_month_day("Spanish", born), "3 de mayo")
        for lang in birthday_news.JOURNAL_LANGUAGES:
            self.assertNotIn("1990", birthday_news.format_month_day(lang, born))

    def test_meta_description_does_not_add_private_fields(self):
        content = birthday_news.article_content("US", 5, 2026, self.MEMBERS)
        snippet = seo.plain_text(content)
        self.assertNotIn("ada@example.com", snippet)
        self.assertNotIn("1990", snippet)
        self.assertNotIn("id 17", snippet)

    def test_one_person_plain_text_omits_css_in_every_language(self):
        one = [{"id": 21, "name": "Mei Chen", "born": "1990-05-03", "email": ""}]
        for lang in birthday_news.JOURNAL_LANGUAGES:
            with self.subTest(lang=lang):
                content = birthday_news.article_content(lang, 5, 2026, one)
                snippet = seo.plain_text(content)
                self.assertNotIn(".owon-bday-card", snippet)
                self.assertNotIn("font-family", snippet)
                self.assertNotIn("{", snippet)
                self.assertNotIn("}", snippet)
                self.assertIn("Mei Chen", snippet)
                article = next(
                    row for row in birthday_news.build_articles(5, 2026, one) if row["l10n"] == lang
                )
                self.assertEqual(article["author"], birthday_news._COPY[lang]["author"])
                self.assertNotEqual(article["author"], "")
                if lang != "US":
                    self.assertNotEqual(article["author"], "Family Team")

    def test_chinese_card_copy_is_natural(self):
        traditional = birthday_news.article_content("繁中", 5, 2026, self.MEMBERS)
        simplified = birthday_news.article_content("简中", 5, 2026, self.MEMBERS)
        self.assertIn("祝你有個愉快的生日！", traditional)
        self.assertIn("願這個特別的日子充滿喜樂與幸福！", traditional)
        self.assertIn("祝福您", traditional)
        self.assertIn("家族團隊 敬上", traditional)
        self.assertNotIn("美好的生日慶祝", traditional)
        self.assertIn("祝你有个愉快的生日！", simplified)
        self.assertIn("愿这个特别的日子充满喜乐与幸福！", simplified)
        self.assertIn("家族团队 敬上", simplified)

    def test_new_ui_strings_exist_in_every_catalog(self):
        us = json.loads((ROOT / "L10N_US.json").read_text(encoding="utf-8"))
        self.assertIn("News", us["birthday_publish_confirm"])
        self.assertIn("email", us["birthday_publish_confirm"].lower())
        for name in CATALOGS:
            data = json.loads((ROOT / name).read_text(encoding="utf-8"))
            missing = [key for key in NEW_UI_KEYS if key not in data]
            self.assertEqual(missing, [], name)
            self.assertTrue(data["birthday_publish_confirm"])


def fu_languages():
    import funcUtils as fu
    return fu.get_languages()


class BirthdayPublishTests(IsolatedSchema, unittest.TestCase):
    MEMBERS = [
        {"id": 1, "name": "Cara", "born": "1994-05-20", "email": ""},
        {"id": 2, "name": "Drew", "born": "1991-05-02", "email": None},
    ]

    def setUp(self):
        IsolatedSchema.setUp(self)
        dbm.init_db()
        _insert_family(1, "Owon")
        _insert_family(2, "Other")

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def test_publish_writes_eleven_approved_news_articles(self):
        result = birthday_news.publish_birthday_articles(5, 2026, self.MEMBERS, family_id=1)
        self.assertEqual(result["published"], 11)
        self.assertEqual(result["failed"], 0)
        self.assertEqual(set(result["languages"]), set(birthday_news.JOURNAL_LANGUAGES))
        rows = dbm.get_articles("News", family_id=1)
        self.assertEqual(len(rows), 11)
        langs = {row["l10n"] for row in rows}
        self.assertEqual(langs, set(birthday_news.JOURNAL_LANGUAGES))
        for row in rows:
            self.assertEqual(row["is_censored"], dbm.Article_State["approved"])
            self.assertEqual(row["family_id"], 1)
            self.assertNotIn("1994", row["content"])
            self.assertIn("Cara", row["content"])

    def test_republish_updates_the_same_month_without_duplicating(self):
        first = birthday_news.publish_birthday_articles(5, 2026, self.MEMBERS, family_id=1)
        unrelated = dbm.add_or_update_article(
            {
                "title": "Unrelated May note",
                "content": "Keep me",
                "category": "News",
                "author": "Editor",
                "source": "Desk",
                "l10n": "US",
                "is_censored": dbm.Article_State["approved"],
            },
            family_id=1,
        )
        updated_members = self.MEMBERS + [
            {"id": 3, "name": "Eve", "born": "1999-05-08", "email": ""}
        ]
        second = birthday_news.publish_birthday_articles(5, 2026, updated_members, family_id=1)
        self.assertEqual(first["ids"], second["ids"])
        rows = dbm.get_articles("News", family_id=1)
        birthday_rows = [row for row in rows if row["source"] == birthday_news.BIRTHDAY_NEWS_SOURCE]
        self.assertEqual(len(birthday_rows), 11)
        kept = dbm.get_article_byId(unrelated, family_id=1)
        self.assertEqual(kept["content"], "Keep me")
        english = next(row for row in birthday_rows if row["l10n"] == "US")
        self.assertIn("Eve", english["content"])

    def test_does_not_overwrite_unrelated_article_with_the_same_title(self):
        title = birthday_news.article_title("US", 5, 2026)
        foreign = dbm.add_or_update_article(
            {
                "title": title,
                "content": "Do not touch",
                "category": "Story",
                "author": "Editor",
                "source": "Desk",
                "l10n": "US",
                "is_censored": dbm.Article_State["approved"],
            },
            family_id=1,
        )
        result = birthday_news.publish_birthday_articles(5, 2026, self.MEMBERS, family_id=1)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["published"], 10)
        kept = dbm.get_article_byId(foreign, family_id=1)
        self.assertEqual(kept["content"], "Do not touch")
        self.assertEqual(kept["category"], "Story")

    def test_no_email_members_still_publish_articles(self):
        recipients = [member.get("email") for member in self.MEMBERS if member.get("email")]
        self.assertEqual(recipients, [])
        result = birthday_news.publish_birthday_articles(5, 2026, self.MEMBERS, family_id=1)
        self.assertEqual(result["published"], 11)
        source = (ROOT / "pages" / "9_birthday.py").read_text(encoding="utf-8")
        self.assertIn("birthday_email_skipped", source)
        self.assertNotIn("if not recipients:\n                st.error", source)

    def test_translation_group_is_set_when_the_column_exists(self):
        with dbm.get_db_connection() as conn:
            conn.execute("ALTER TABLE articles ADD COLUMN translation_group INTEGER")
            conn.commit()
        result = birthday_news.publish_birthday_articles(5, 2026, self.MEMBERS, family_id=1)
        self.assertEqual(result["published"], 11)
        self.assertIsNotNone(result["translation_group"])
        rows = dbm.get_articles("News", family_id=1)
        groups = {row.get("translation_group") for row in rows}
        self.assertEqual(groups, {result["translation_group"]})

    def test_homepage_query_sees_fresh_birthday_news_in_each_language(self):
        birthday_news.publish_birthday_articles(5, 2026, self.MEMBERS, family_id=1)
        recent = dbm.get_articles_byDays("News", byDays=7, family_id=1)
        self.assertEqual(len(recent), 11)
        for lang in birthday_news.JOURNAL_LANGUAGES:
            matched = [row for row in recent if row["l10n"] == lang]
            self.assertEqual(len(matched), 1, lang)


class BirthdayEmailGuardTests(unittest.TestCase):
    def test_publish_path_keeps_checkbox_and_original_email_copy(self):
        source = (ROOT / "pages" / "9_birthday.py").read_text(encoding="utf-8")
        self.assertIn("birthday_helpers.publish_disabled(confirm_publish)", source)
        self.assertIn("Happy Birthday Celebrations", source)
        self.assertIn("Wishing you a wonderful birthday celebration!", source)
        self.assertIn("publish_birthday_articles", source)
        self.assertIn("email_already_sent", source)
