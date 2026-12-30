"""Translation groups written from article review, not by typing a number."""
import threading
import unittest
from unittest.mock import patch

import db_utils as dbm
from tests.db_harness import IsolatedSchema


FAMILY = 1
OTHER = 2


def _add_column():
    table = dbm.quote_ident(dbm.db_tables["articles"])
    with dbm.get_db_connection() as conn:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN translation_group INTEGER")


def _insert(
    article_id,
    *,
    title,
    l10n="US",
    category="News",
    state=None,
    family_id=FAMILY,
    group=None,
    content="Body",
    user_id=0,
):
    if state is None:
        state = dbm.Article_State["approved"]
    table = dbm.quote_ident(dbm.db_tables["articles"])
    columns = dbm.get_table_columns(dbm.db_tables["articles"])
    fields = [
        "id", "title", "content", "category", "author", "source",
        "l10n", "is_censored", "family_id", "user_id",
    ]
    values = [
        article_id, title, content, category, "Ada", "Letter",
        l10n, state, family_id, user_id,
    ]
    if "translation_group" in columns:
        fields.append("translation_group")
        values.append(group)
    marks = ", ".join(["%s"] * len(fields))
    with dbm.get_db_connection() as conn:
        conn.execute(
            f"INSERT INTO {table} ({', '.join(fields)}) VALUES ({marks})",
            tuple(values),
        )
        conn.execute(
            "SELECT setval(pg_get_serial_sequence(current_schema() || '.' || %s, 'id'), %s, true)",
            (dbm.db_tables["articles"], article_id),
        )


def _row(article_id, family_id=FAMILY):
    return dbm.get_article_byId(article_id, family_id=family_id)


def _approve(article_id, *, l10n="US", translation_of=None, category="Story", family_id=FAMILY, **actor):
    if "actor_family_id" not in actor and "platform_admin" not in actor:
        actor = {"actor_family_id": family_id, "platform_admin": False}
    return dbm.approve_article_with_translation(
        article_id,
        category=category,
        l10n=l10n,
        translation_of=translation_of,
        family_id=family_id,
        **actor,
    )


class TranslationGroupTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        IsolatedSchema.setUp(self)
        dbm.init_db()
        _add_column()

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def test_standalone_approve_leaves_group_unset(self):
        _insert(253, title="Standalone source", state=dbm.Article_State["pending"], category="Feedback")
        result = _approve(253, l10n="US", translation_of=None)
        self.assertTrue(result["ok"], result)
        row = _row(253)
        self.assertEqual(row["is_censored"], dbm.Article_State["approved"])
        self.assertEqual(row["category"], "Story")
        self.assertEqual(row["l10n"], "US")
        self.assertIsNone(row["translation_group"])

    def test_starting_a_group_sets_both_rows(self):
        _insert(253, title="Original", l10n="繁中", category="Story")
        _insert(254, title="English twin", state=dbm.Article_State["pending"], category="Feedback", l10n="US")
        result = _approve(254, l10n="US", translation_of=253)
        self.assertTrue(result["ok"], result)
        self.assertEqual(_row(253)["translation_group"], 253)
        self.assertEqual(_row(254)["translation_group"], 253)

    def test_joining_an_existing_group(self):
        _insert(253, title="Original", l10n="繁中", group=253)
        _insert(254, title="English twin", l10n="US", group=253)
        _insert(255, title="Japanese twin", state=dbm.Article_State["pending"], category="Feedback", l10n="日本語")
        result = _approve(255, l10n="日本語", translation_of=253)
        self.assertTrue(result["ok"], result)
        self.assertEqual(_row(255)["translation_group"], 253)
        self.assertEqual(
            {row["id"] for row in (
                _row(253), _row(254), _row(255)
            )},
            {253, 254, 255},
        )
        self.assertEqual(_row(253)["translation_group"], 253)
        self.assertEqual(_row(254)["translation_group"], 253)

    def test_example_253_through_256_share_group_253(self):
        _insert(253, title="A", state=dbm.Article_State["pending"], category="Feedback", l10n="繁中")
        self.assertTrue(_approve(253, l10n="繁中", translation_of=None)["ok"])
        for article_id, lang in ((254, "US"), (255, "日本語"), (256, "한국어")):
            _insert(
                article_id,
                title=f"T{article_id}",
                state=dbm.Article_State["pending"],
                category="Feedback",
                l10n=lang,
            )
            result = _approve(article_id, l10n=lang, translation_of=253)
            self.assertTrue(result["ok"], result)
        for article_id in (253, 254, 255, 256):
            self.assertEqual(_row(article_id)["translation_group"], 253)

    def test_duplicate_language_is_refused_and_writes_nothing(self):
        _insert(253, title="Original English", l10n="US", group=253)
        _insert(
            254,
            title="Second English",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="US",
        )
        result = _approve(254, l10n="US", translation_of=253)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "language_conflict")
        self.assertEqual(result["article_id"], 253)
        self.assertEqual(result["title"], "Original English")
        pending = _row(254)
        self.assertEqual(pending["is_censored"], dbm.Article_State["pending"])
        self.assertEqual(pending["category"], "Feedback")
        self.assertIsNone(pending["translation_group"])
        self.assertEqual(_row(253)["translation_group"], 253)

    def test_two_codes_mapping_to_one_html_language_conflict(self):
        _insert(253, title="English catalog", l10n="US", group=253)
        _insert(
            254,
            title="English alias",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="en",
        )
        result = _approve(254, l10n="en", translation_of=253)
        # "en" is not a supported stored code, so approval asks for a language.
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "unknown_language")
        # After the admin picks US, the journal HTML language still collides.
        result = _approve(254, l10n="US", translation_of=253)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "language_conflict")
        self.assertEqual(_row(254)["is_censored"], dbm.Article_State["pending"])

        _insert(260, title="Stored as en", l10n="en", group=260)
        _insert(
            261,
            title="Stored as US",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="US",
        )
        result = _approve(261, l10n="US", translation_of=260)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "language_conflict")
        self.assertEqual(result["article_id"], 260)
        self.assertEqual(_row(261)["is_censored"], dbm.Article_State["pending"])
        self.assertIsNone(_row(261)["translation_group"])

    def test_family_admin_cannot_touch_another_family(self):
        _insert(253, title="Ours", l10n="繁中")
        _insert(
            254,
            title="Pending ours",
            state=dbm.Article_State["pending"],
            category="Feedback",
        )
        _insert(300, title="Theirs", l10n="US", family_id=OTHER)
        _insert(
            301,
            title="Pending theirs",
            state=dbm.Article_State["pending"],
            category="Feedback",
            family_id=OTHER,
        )
        listed = dbm.list_translation_candidates(
            OTHER, actor_family_id=FAMILY, platform_admin=False,
        )
        self.assertEqual(listed, [])
        self.assertIsNone(
            dbm.get_translation_candidate(300, OTHER, actor_family_id=FAMILY, platform_admin=False)
        )
        refused = _approve(
            301,
            family_id=OTHER,
            translation_of=300,
            actor_family_id=FAMILY,
            platform_admin=False,
        )
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["code"], "cross_family")
        self.assertEqual(_row(301, OTHER)["is_censored"], dbm.Article_State["pending"])
        join_foreign = _approve(254, translation_of=300, l10n="日本語")
        self.assertFalse(join_foreign["ok"])
        self.assertEqual(_row(254)["is_censored"], dbm.Article_State["pending"])
        self.assertIsNone(_row(300, OTHER)["translation_group"])
        saved = dbm.save_article_translation(
            300,
            l10n="日本語",
            translation_of=None,
            family_id=OTHER,
            actor_family_id=FAMILY,
            platform_admin=False,
        )
        self.assertFalse(saved["ok"])
        self.assertEqual(_row(300, OTHER)["l10n"], "US")

    def test_platform_admin_cannot_link_across_families(self):
        _insert(253, title="Family one", l10n="繁中")
        _insert(
            254,
            title="Pending one",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="US",
        )
        _insert(300, title="Family two", l10n="US", family_id=OTHER)
        result = _approve(
            254,
            l10n="US",
            translation_of=300,
            family_id=FAMILY,
            actor_family_id=FAMILY,
            platform_admin=True,
        )
        self.assertFalse(result["ok"])
        self.assertEqual(_row(254)["is_censored"], dbm.Article_State["pending"])
        self.assertIsNone(_row(253)["translation_group"])
        self.assertIsNone(_row(300, OTHER)["translation_group"])
        listed = dbm.list_translation_candidates(
            FAMILY, actor_family_id=0, platform_admin=True,
        )
        self.assertEqual([row["id"] for row in listed], [253])
        self.assertNotIn(300, [row["id"] for row in listed])

    def test_already_reviewed_article_is_refused(self):
        _insert(253, title="Already out", state=dbm.Article_State["approved"], category="Story")
        result = _approve(253, l10n="US")
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "not_pending")
        rejected = dbm.reject_pending_article(
            253, category="Story", family_id=FAMILY, actor_family_id=FAMILY,
        )
        self.assertFalse(rejected["ok"])
        self.assertEqual(rejected["code"], "not_pending")
        self.assertEqual(_row(253)["is_censored"], dbm.Article_State["approved"])

    def test_reject_leaves_language_and_group_alone(self):
        _insert(
            253,
            title="Pending with values",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="日本語",
            group=40,
        )
        result = dbm.reject_pending_article(
            253,
            category="Story",
            family_id=FAMILY,
            actor_family_id=FAMILY,
        )
        self.assertTrue(result["ok"], result)
        row = _row(253)
        self.assertEqual(row["is_censored"], dbm.Article_State["rejected"])
        self.assertEqual(row["l10n"], "日本語")
        self.assertEqual(row["translation_group"], 40)

    def test_lookup_move_remove_and_language_fix(self):
        _insert(253, title="ZH", l10n="繁中", group=253)
        _insert(254, title="EN", l10n="US", group=253)
        _insert(255, title="JP", l10n="日本語", group=253)
        _insert(270, title="Other ZH", l10n="繁中", group=270)
        _insert(271, title="Other EN", l10n="US", group=270)

        moved = dbm.save_article_translation(
            255,
            l10n="日本語",
            translation_of=270,
            family_id=FAMILY,
            actor_family_id=FAMILY,
        )
        self.assertTrue(moved["ok"], moved)
        self.assertEqual(_row(255)["translation_group"], 270)
        self.assertEqual(_row(253)["translation_group"], 253)
        self.assertEqual(_row(254)["translation_group"], 253)

        fixed = dbm.save_article_translation(
            254,
            l10n="German",
            translation_of=253,
            family_id=FAMILY,
            actor_family_id=FAMILY,
        )
        self.assertTrue(fixed["ok"], fixed)
        self.assertEqual(_row(254)["l10n"], "German")
        self.assertEqual(_row(254)["translation_group"], 253)

        conflict = dbm.save_article_translation(
            254,
            l10n="繁中",
            translation_of=253,
            family_id=FAMILY,
            actor_family_id=FAMILY,
        )
        self.assertFalse(conflict["ok"])
        self.assertEqual(conflict["code"], "language_conflict")
        self.assertEqual(_row(254)["l10n"], "German")

        removed = dbm.save_article_translation(
            254,
            l10n="German",
            translation_of=None,
            family_id=FAMILY,
            actor_family_id=FAMILY,
        )
        self.assertTrue(removed["ok"], removed)
        self.assertIsNone(_row(254)["translation_group"])
        # One member remains in group 253, so that leftover is dissolved.
        self.assertIsNone(_row(253)["translation_group"])

    def test_removing_the_group_number_article_keeps_the_others_linked(self):
        _insert(253, title="ZH", l10n="繁中", group=253)
        _insert(254, title="EN", l10n="US", group=253)
        _insert(255, title="JP", l10n="日本語", group=253)
        result = dbm.save_article_translation(
            253,
            l10n="繁中",
            translation_of=None,
            family_id=FAMILY,
            actor_family_id=FAMILY,
        )
        self.assertTrue(result["ok"], result)
        self.assertIsNone(_row(253)["translation_group"])
        self.assertEqual(_row(254)["translation_group"], 253)
        self.assertEqual(_row(255)["translation_group"], 253)

    def test_past_typo_group_number_is_not_merged(self):
        _insert(253, title="Chosen standalone", l10n="繁中")
        _insert(280, title="Typo row", l10n="US", group=253)
        _insert(
            254,
            title="New twin",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="日本語",
        )
        result = _approve(254, l10n="日本語", translation_of=253)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "typo_group")
        self.assertEqual(_row(254)["is_censored"], dbm.Article_State["pending"])
        self.assertIsNone(_row(253)["translation_group"])
        self.assertEqual(_row(280)["translation_group"], 253)

    def test_contact_is_never_grouped(self):
        _insert(253, title="Public", l10n="繁中")
        _insert(
            254,
            title="Please call",
            state=dbm.Article_State["pending"],
            category="Contact",
            l10n="US",
        )
        result = _approve(254, l10n="US", translation_of=253, category="Contact")
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "contact")
        self.assertEqual(_row(254)["category"], "Contact")
        saved = dbm.save_article_translation(
            254,
            l10n="US",
            translation_of=253,
            family_id=FAMILY,
            actor_family_id=FAMILY,
        )
        self.assertFalse(saved["ok"])
        self.assertEqual(saved["code"], "contact")

    def test_older_article_is_reachable_by_id(self):
        _insert(10, title="Old story", l10n="繁中")
        for article_id in range(100, 145):
            _insert(article_id, title=f"Recent {article_id}", l10n="US")
        recent = dbm.list_translation_candidates(
            FAMILY, actor_family_id=FAMILY, platform_admin=False,
        )
        self.assertEqual(len(recent), dbm.TRANSLATION_CANDIDATE_LIMIT)
        self.assertNotIn(10, [row["id"] for row in recent])
        found = dbm.get_translation_candidate(
            10, FAMILY, actor_family_id=FAMILY, platform_admin=False,
        )
        self.assertIsNotNone(found)
        self.assertEqual(found["title"], "Old story")

    def test_rollback_on_mid_transaction_error(self):
        _insert(253, title="Original", l10n="繁中")
        _insert(
            254,
            title="Twin",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="US",
        )
        calls = {"n": 0}
        real = dbm.save_article_translation.__globals__["_set_group"]

        def boom(conn, article_id, family_id, group_id):
            calls["n"] += 1
            if calls["n"] >= 1:
                raise dbm.DatabaseError("forced mid-transaction failure")
            return real(conn, article_id, family_id, group_id)

        with patch("db_article_translations._set_group", side_effect=boom):
            result = _approve(254, l10n="US", translation_of=253)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "db_error")
        pending = _row(254)
        self.assertEqual(pending["is_censored"], dbm.Article_State["pending"])
        self.assertEqual(pending["category"], "Feedback")
        self.assertEqual(pending["l10n"], "US")
        self.assertIsNone(pending["translation_group"])
        self.assertIsNone(_row(253)["translation_group"])

    def test_concurrent_approvals_cannot_both_take_one_language(self):
        _insert(253, title="ZH", l10n="繁中")
        _insert(
            254,
            title="EN one",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="US",
        )
        _insert(
            255,
            title="EN two",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="US",
        )
        barrier = threading.Barrier(2)
        results = [None, None]

        def worker(index, article_id):
            barrier.wait()
            results[index] = _approve(article_id, l10n="US", translation_of=253)

        threads = [
            threading.Thread(target=worker, args=(0, 254)),
            threading.Thread(target=worker, args=(1, 255)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)
            self.assertFalse(thread.is_alive())
        oks = [bool(item and item.get("ok")) for item in results]
        self.assertEqual(sum(oks), 1, results)
        groups = [_row(254)["translation_group"], _row(255)["translation_group"]]
        self.assertEqual(sorted(g for g in groups if g is not None), [253])
        approved = [
            article_id for article_id in (254, 255)
            if _row(article_id)["is_censored"] == dbm.Article_State["approved"]
        ]
        self.assertEqual(len(approved), 1)
        leftover = 255 if approved == [254] else 254
        self.assertEqual(_row(leftover)["is_censored"], dbm.Article_State["pending"])

    def test_keep_group_approve_leaves_a_prepared_group(self):
        _insert(253, title="Published ZH", l10n="繁中", group=253)
        _insert(
            254,
            title="Pending EN",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="US",
            group=253,
        )
        result = dbm.approve_article_with_translation(
            254,
            category="Story",
            l10n="US",
            translation_of=dbm.KEEP_GROUP,
            family_id=FAMILY,
            actor_family_id=FAMILY,
            expected_l10n="US",
            expected_group=253,
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(_row(254)["translation_group"], 253)
        self.assertEqual(_row(253)["translation_group"], 253)
        self.assertEqual(_row(254)["is_censored"], dbm.Article_State["approved"])

    def test_language_only_save_keeps_group_with_pending_sibling(self):
        _insert(253, title="Published ZH", l10n="繁中", group=253)
        _insert(
            254,
            title="Pending EN",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="US",
            group=253,
        )
        result = dbm.save_article_translation(
            253,
            l10n="German",
            translation_of=dbm.KEEP_GROUP,
            family_id=FAMILY,
            actor_family_id=FAMILY,
            expected_l10n="繁中",
            expected_group=253,
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(_row(253)["l10n"], "German")
        self.assertEqual(_row(253)["translation_group"], 253)
        self.assertEqual(_row(254)["translation_group"], 253)

    def test_language_only_save_keeps_group_with_rejected_anchor(self):
        _insert(
            253,
            title="Rejected ZH",
            l10n="繁中",
            state=dbm.Article_State["rejected"],
            group=253,
        )
        _insert(254, title="Published EN", l10n="US", group=253)
        result = dbm.save_article_translation(
            254,
            l10n="German",
            translation_of=dbm.KEEP_GROUP,
            family_id=FAMILY,
            actor_family_id=FAMILY,
            expected_l10n="US",
            expected_group=253,
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(_row(254)["l10n"], "German")
        self.assertEqual(_row(254)["translation_group"], 253)
        self.assertEqual(_row(253)["translation_group"], 253)

    def test_language_only_save_keeps_a_sole_member_group(self):
        _insert(253, title="Only member", l10n="繁中", group=253)
        result = dbm.save_article_translation(
            253,
            l10n="German",
            translation_of=dbm.KEEP_GROUP,
            family_id=FAMILY,
            actor_family_id=FAMILY,
            expected_l10n="繁中",
            expected_group=253,
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(_row(253)["l10n"], "German")
        self.assertEqual(_row(253)["translation_group"], 253)

    def test_keep_group_still_checks_language_conflict(self):
        _insert(253, title="Published ZH", l10n="繁中", group=253)
        _insert(254, title="Published EN", l10n="US", group=253)
        result = dbm.save_article_translation(
            254,
            l10n="繁中",
            translation_of=dbm.KEEP_GROUP,
            family_id=FAMILY,
            actor_family_id=FAMILY,
            expected_l10n="US",
            expected_group=253,
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "language_conflict")
        self.assertEqual(_row(254)["l10n"], "US")
        self.assertEqual(_row(254)["translation_group"], 253)

    def test_stale_lookup_save_is_refused(self):
        _insert(253, title="Published ZH", l10n="繁中", group=253)
        _insert(254, title="Published EN", l10n="US")
        result = dbm.save_article_translation(
            253,
            l10n="German",
            translation_of=dbm.KEEP_GROUP,
            family_id=FAMILY,
            actor_family_id=FAMILY,
            expected_l10n="繁中",
            expected_group=None,
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "stale")
        self.assertEqual(_row(253)["l10n"], "繁中")
        self.assertEqual(_row(253)["translation_group"], 253)

    def test_stale_approve_is_refused(self):
        _insert(
            254,
            title="Pending EN",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="US",
            group=253,
        )
        _insert(253, title="Published ZH", l10n="繁中", group=253)
        result = dbm.approve_article_with_translation(
            254,
            category="Story",
            l10n="US",
            translation_of=dbm.KEEP_GROUP,
            family_id=FAMILY,
            actor_family_id=FAMILY,
            expected_l10n="US",
            expected_group=None,
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "stale")
        self.assertEqual(_row(254)["is_censored"], dbm.Article_State["pending"])
        self.assertEqual(_row(254)["translation_group"], 253)

    def test_removing_one_article_keeps_a_pending_sibling_grouped(self):
        _insert(253, title="ZH", l10n="繁中", group=253)
        _insert(
            254,
            title="Pending EN",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="US",
            group=253,
        )
        _insert(255, title="JP", l10n="日本語", group=253)
        result = dbm.save_article_translation(
            255,
            l10n="日本語",
            translation_of=None,
            family_id=FAMILY,
            actor_family_id=FAMILY,
        )
        self.assertTrue(result["ok"], result)
        self.assertIsNone(result.get("dissolved_id"))
        self.assertIsNone(_row(255)["translation_group"])
        self.assertEqual(_row(253)["translation_group"], 253)
        self.assertEqual(_row(254)["translation_group"], 253)

    def test_dissolve_names_the_leftover_article(self):
        _insert(253, title="ZH", l10n="繁中", group=253)
        _insert(254, title="EN", l10n="US", group=253)
        result = dbm.save_article_translation(
            254,
            l10n="US",
            translation_of=None,
            family_id=FAMILY,
            actor_family_id=FAMILY,
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(result.get("dissolved_id"), 253)
        self.assertIsNone(_row(253)["translation_group"])
        self.assertIsNone(_row(254)["translation_group"])

    def test_group_members_include_pending_and_rejected_rows(self):
        _insert(253, title="Rejected ZH", l10n="繁中", state=dbm.Article_State["rejected"], group=40)
        _insert(
            254,
            title="Pending EN",
            state=dbm.Article_State["pending"],
            category="Feedback",
            l10n="US",
            group=40,
        )
        members = dbm.list_group_members(
            FAMILY, 40, actor_family_id=FAMILY, platform_admin=False,
        )
        self.assertEqual([row["id"] for row in members], [253, 254])


class MissingTranslationColumnTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        IsolatedSchema.setUp(self)
        dbm.init_db()

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def test_missing_column_hides_grouping_and_keeps_review(self):
        self.assertNotIn("translation_group", dbm.get_table_columns(dbm.db_tables["articles"]))
        self.assertFalse(dbm.articles_have_translation_group())
        _insert(
            253,
            title="Pending",
            state=dbm.Article_State["pending"],
            category="Feedback",
        )
        self.assertEqual(
            dbm.list_translation_candidates(FAMILY, actor_family_id=FAMILY),
            [],
        )
        result = _approve(253, l10n="US")
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "column_missing")
        self.assertTrue(dbm.review_article(
            253,
            dbm.Article_State["approved"],
            category="Story",
            family_id=FAMILY,
        ))
        row = _row(253)
        self.assertEqual(row["is_censored"], dbm.Article_State["approved"])
        self.assertEqual(row["category"], "Story")
        self.assertNotIn("translation_group", row)
