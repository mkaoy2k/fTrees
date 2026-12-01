"""Subscribe a family member without a password; family admins still need one.

Membership is a genealogy row in ``members`` for this family, matched by
the whole email. A password is required only when creating a family admin.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import auth_utils as au
import db_utils as dbm
import family_accounts as fa
from tests.db_harness import IsolatedSchema

PASSWORD = "adminpass"


def _count_users():
    with dbm.get_db_connection() as conn:
        return conn.execute(
            f"SELECT COUNT(*) AS n FROM {dbm.db_tables['users']}"
        ).fetchone()["n"]


class FamilyAccountSourceTests(unittest.TestCase):
    def test_subscriber_form_does_not_ask_for_a_password(self):
        source = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        start = source.index('with st.form("subscriber_form")')
        end = source.index("available_tables", start)
        subscriber = source[start:end]
        self.assertIn("subscribe_family_member", subscriber)
        self.assertNotIn("password", subscriber.lower())
        self.assertNotIn("create_user", subscriber)

        admin = source[source.index('with st.form("admin_form")'):start]
        self.assertIn("create_family_admin_account", admin)
        self.assertIn("family_admin_password", admin)
        self.assertIn("family_admin_confirm_password", admin)
        self.assertNotIn("search_members(email=", source)


class FamilyAccountFlowTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        IsolatedSchema.setUp(self)
        dbm.init_db()
        with dbm.get_db_connection() as conn:
            conn.execute(
                "INSERT INTO families (id, name) VALUES (1, 'One'), (2, 'Two')"
            )
            conn.execute(
                """
                INSERT INTO members (name, family_id, email, born, gen_order)
                VALUES
                    ('Ada', 1, 'Member@Example.com', '1980-01-01', 1),
                    ('Bea', 2, 'other@example.com', '1981-01-01', 1),
                    ('Cam', 1, 'extraa@example.com', '1982-01-01', 1)
                """
            )

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def _member_id(self, email="member@example.com"):
        with dbm.get_db_connection() as conn:
            row = conn.execute(
                """
                SELECT id FROM members
                WHERE LOWER(TRIM(email)) = LOWER(%s) AND family_id = 1
                ORDER BY id
                LIMIT 1
                """,
                (email,),
            ).fetchone()
        return row["id"]

    def test_subscribe_member_without_password(self):
        before = _count_users()
        with patch("family_accounts.au.create_user") as create_user, \
             patch("family_accounts.au.hash_password") as hash_password:
            result = fa.subscribe_family_member("  MEMBER@example.com ", "01", "繁中")
        create_user.assert_not_called()
        hash_password.assert_not_called()
        self.assertTrue(result["ok"])
        self.assertEqual(result["reason"], "subscribed")
        self.assertEqual(result["email"], "member@example.com")
        self.assertEqual(_count_users(), before + 1)

        row = dbm.get_subscriber("member@example.com")
        self.assertEqual(row["is_active"], dbm.Subscriber_State["active"])
        self.assertEqual(row["is_admin"], dbm.User_State["f_member"])
        self.assertEqual(row["family_id"], 1)
        self.assertEqual(row["member_id"], self._member_id())
        self.assertEqual(row["l10n"], "繁中")
        self.assertEqual(row["token"], fa.SUBSCRIPTION_TOKEN)
        self.assertFalse(row["password_hash"])
        self.assertFalse(au.verify_fmember("member@example.com", ""))
        self.assertFalse(au.verify_fmember("member@example.com", PASSWORD))
        self.assertFalse(au.verify_fadmin("member@example.com", PASSWORD))

    def test_subscribe_rejects_invalid_and_non_member_emails(self):
        before = _count_users()
        invalid = fa.subscribe_family_member("not-an-email", 1, "US")
        self.assertFalse(invalid["ok"])
        self.assertEqual(invalid["reason"], "invalid_email")
        blank = fa.subscribe_family_member("   ", 1)
        self.assertEqual(blank["reason"], "invalid_email")
        missing = fa.subscribe_family_member(None, 1)
        self.assertEqual(missing["reason"], "invalid_email")

        other_family = fa.subscribe_family_member("other@example.com", 1, "US")
        self.assertFalse(other_family["ok"])
        self.assertEqual(other_family["reason"], "not_member")
        self.assertIsNone(dbm.get_subscriber("other@example.com"))

        # The old lookup used LIKE, so this shorter address matched extraa@.
        substring = fa.subscribe_family_member("a@example.com", 1, "US")
        self.assertEqual(substring["reason"], "not_member")
        self.assertIsNone(dbm.get_subscriber("a@example.com"))
        self.assertIsNone(dbm.get_subscriber("extraa@example.com"))
        self.assertEqual(_count_users(), before)

    def test_subscribe_rejects_duplicate_emails_in_the_family(self):
        with dbm.get_db_connection() as conn:
            conn.execute(
                """
                INSERT INTO members (name, family_id, email, born, gen_order)
                VALUES ('Ada Two', 1, 'member@example.com', '1983-01-01', 1)
                """
            )
        before = _count_users()
        result = fa.subscribe_family_member("Member@Example.com", 1)
        self.assertEqual(result["reason"], "ambiguous")
        self.assertEqual(_count_users(), before)

    def test_subscribe_keeps_an_existing_password_and_admin_role(self):
        member_id = self._member_id()
        au.create_user(
            "Member@Example.com",
            PASSWORD,
            role=dbm.User_State["f_admin"],
            family_id=1,
            member_id=member_id,
            is_active=dbm.Subscriber_State["inactive"],
        )
        result = fa.subscribe_family_member("member@example.com", 1, "US")
        self.assertTrue(result["ok"])
        self.assertEqual(_count_users(), 1)
        row = dbm.get_subscriber("Member@Example.com")
        self.assertEqual(row["is_admin"], dbm.User_State["f_admin"])
        self.assertEqual(row["is_active"], dbm.Subscriber_State["active"])
        self.assertEqual(row["family_id"], 1)
        self.assertTrue(au.verify_fadmin("Member@Example.com", PASSWORD))
        self.assertFalse(au.verify_fmember("Member@Example.com", PASSWORD))

    def test_admin_requires_membership_and_a_password(self):
        before = _count_users()
        missing_password = fa.create_family_admin_account(
            "Member@Example.com", "", "", 1, lang="US"
        )
        self.assertFalse(missing_password["ok"])
        self.assertEqual(missing_password["reason"], "password_required")
        self.assertEqual(_count_users(), before)
        self.assertIsNone(dbm.get_subscriber("member@example.com"))

        mismatch = fa.create_family_admin_account(
            "Member@Example.com", PASSWORD, "otherpass", 1
        )
        self.assertEqual(mismatch["reason"], "password_mismatch")
        short = fa.create_family_admin_account(
            "Member@Example.com", "short", "short", 1
        )
        self.assertEqual(short["reason"], "password_too_short")
        self.assertEqual(_count_users(), before)

        stranger = fa.create_family_admin_account(
            "other@example.com", PASSWORD, PASSWORD, 1, lang="US"
        )
        self.assertEqual(stranger["reason"], "not_member")
        self.assertIsNone(dbm.get_subscriber("other@example.com"))
        unknown = fa.create_family_admin_account(
            "nobody@example.com", PASSWORD, PASSWORD, 1
        )
        self.assertEqual(unknown["reason"], "not_member")
        invalid = fa.create_family_admin_account("not-an-email", "", "", 1)
        self.assertEqual(invalid["reason"], "invalid_email")
        self.assertIn("password_required", invalid["reasons"])
        self.assertEqual(_count_users(), before)

        created = fa.create_family_admin_account(
            "  Member@Example.com ", PASSWORD, PASSWORD, 1, lang="US"
        )
        self.assertTrue(created["ok"])
        self.assertEqual(created["reason"], "created")
        self.assertEqual(_count_users(), before + 1)
        row = dbm.get_subscriber("member@example.com")
        self.assertEqual(row["is_admin"], dbm.User_State["f_admin"])
        self.assertEqual(row["is_active"], dbm.Subscriber_State["active"])
        self.assertEqual(row["family_id"], 1)
        self.assertEqual(row["member_id"], self._member_id())
        self.assertEqual(row["token"], fa.SUBSCRIPTION_TOKEN)
        self.assertTrue(au.verify_fadmin(row["email"], PASSWORD))
        self.assertFalse(au.verify_fadmin(row["email"], "wrongpass"))
        self.assertFalse(au.verify_fmember(row["email"], PASSWORD))


if __name__ == "__main__":
    unittest.main()
