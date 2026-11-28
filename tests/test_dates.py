"""Death-date sentinels, month precision, and the precision check."""
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import db_utils as dbm
from db_dates import (
    DATE_PRECISIONS,
    born_summary,
    death_from_legacy,
    death_summary,
    format_stored_date,
    member_dates_from_form,
    mirror_death_from_legacy,
    plain_date_from_legacy,
)
from tests.db_harness import IsolatedSchema


class LegacyDateTests(unittest.TestCase):
    def test_member_and_mirror_sentinels(self):
        self.assertEqual(death_from_legacy("0000-00-00")[:3], (None, False, "unknown"))
        self.assertEqual(death_from_legacy("0000-01-01")[:3], (None, True, "unknown"))
        self.assertEqual(death_from_legacy("YYYY-MM")[:3], (None, True, "unknown"))
        self.assertEqual(death_from_legacy("1999")[:3], (date(1999, 1, 1), True, "year"))
        self.assertEqual(death_from_legacy("1999-05-09")[:3], (date(1999, 5, 9), True, "exact"))
        self.assertEqual(
            death_from_legacy("1999-05")[:3],
            (date(1999, 5, 1), True, "month"),
        )
        self.assertEqual(mirror_death_from_legacy("0000-00-00")[:3], (None, False, "unknown"))
        self.assertEqual(mirror_death_from_legacy("0000-01-01")[:3], (None, True, "unknown"))
        self.assertEqual(
            mirror_death_from_legacy("1942-03")[:3],
            (date(1942, 3, 1), True, "month"),
        )
        self.assertEqual(plain_date_from_legacy("0000-01-01")[:2], (None, "unknown"))
        self.assertEqual(plain_date_from_legacy("1942-03")[:2], (date(1942, 3, 1), "month"))

    def test_display_and_form(self):
        self.assertEqual(DATE_PRECISIONS, ("exact", "month", "year", "unknown"))
        self.assertEqual(format_stored_date(date(1942, 3, 1), "month"), "1942-03")
        self.assertEqual(format_stored_date(date(1942, 3, 1), "year"), "1942")
        self.assertEqual(format_stored_date(date(1942, 3, 15), "exact"), "1942-03-15")
        deceased = {
            "is_deceased": True,
            "death_date": date(1942, 3, 1),
            "death_date_precision": "month",
            "born": date(1900, 1, 1),
            "born_date_precision": "year",
        }
        self.assertEqual(death_summary(deceased), "1942-03")
        self.assertEqual(born_summary(deceased), "1900")
        self.assertEqual(death_summary({"is_deceased": True, "death_date": None}), "unknown")
        self.assertEqual(death_summary({"is_deceased": False, "death_date": date(1942, 3, 1)}), "")
        formed = member_dates_from_form("1900", "year", True, "month", "1942-03")
        self.assertEqual(formed["death_date"], date(1942, 3, 1))
        self.assertEqual(formed["death_date_precision"], "month")
        self.assertTrue(formed["is_deceased"])


class StoredPrecisionTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        IsolatedSchema.setUp(self)
        dbm.init_db()

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def test_month_precision_is_stored_and_old_checks_are_replaced(self):
        with dbm.get_db_connection() as conn:
            conn.execute(
                "ALTER TABLE members DROP CONSTRAINT IF EXISTS members_death_date_precision_known"
            )
            conn.execute(
                """
                ALTER TABLE members
                ADD CONSTRAINT members_death_date_precision_known
                CHECK (death_date_precision IN ('exact', 'year', 'unknown'))
                """
            )
        dbm.init_db()
        with dbm.get_db_connection() as conn:
            row = conn.execute(
                """
                INSERT INTO members (
                    name, born, born_date_precision,
                    death_date, is_deceased, death_date_precision, sex, gen_order
                )
                VALUES ('Month', %s, 'exact', %s, TRUE, 'month', 'M', 1)
                RETURNING id
                """,
                (date(1900, 5, 8), date(1942, 3, 1)),
            ).fetchone()
            member_id = row["id"]
            conn.execute(
                """
                INSERT INTO relations (
                    member_id, partner_id, relation, join_date, join_date_precision
                )
                VALUES (%s, %s, 'spouse', %s, 'exact')
                """,
                (member_id, member_id, date(1920, 1, 1)),
            )
        updated = dbm.update_relations_when_died(member_id, "1942-03", "month")
        self.assertTrue(updated[0])
        with dbm.get_db_connection() as conn:
            member = conn.execute(
                "SELECT death_date, is_deceased, death_date_precision FROM members WHERE id = %s",
                (member_id,),
            ).fetchone()
            relation = conn.execute(
                "SELECT end_date, end_date_precision FROM relations WHERE member_id = %s",
                (member_id,),
            ).fetchone()
        self.assertEqual(member["death_date"], date(1942, 3, 1))
        self.assertTrue(member["is_deceased"])
        self.assertEqual(member["death_date_precision"], "month")
        self.assertEqual(relation["end_date"], date(1942, 3, 1))
        self.assertEqual(relation["end_date_precision"], "month")
        self.assertEqual(dbm.death_summary(dict(member)), "1942-03")


if __name__ == "__main__":
    unittest.main()
