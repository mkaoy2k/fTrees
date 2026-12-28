"""Shared family picker labels, role scoping, and 3G member search."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import db_utils as dbm
import family_picker


FAMILIES = [
    {"id": 1, "name": "瀚海瀛汪高氏家族"},
    {"id": 2, "name": "Chen"},
    {"id": 3, "name": ""},
]


class FamilyPickerHelperTests(unittest.TestCase):
    def test_label_matches_family_media_format(self):
        self.assertEqual(
            family_picker.family_label(FAMILIES[0]),
            "瀚海瀛汪高氏家族 (1)",
        )
        self.assertEqual(family_picker.family_label({"id": 3, "name": ""}), "Family (3)")
        self.assertEqual(
            family_picker.family_label({"id": 3, "name": ""}, {"family": "家族"}),
            "家族 (3)",
        )

    def test_platform_admin_sees_every_family(self):
        scoped = family_picker.scoped_families(dbm.User_State["p_admin"], 1, FAMILIES)
        self.assertEqual([row["id"] for row in scoped], [1, 2, 3])

    def test_family_admin_sees_only_their_family(self):
        scoped = family_picker.scoped_families(dbm.User_State["f_admin"], 2, FAMILIES)
        self.assertEqual([row["id"] for row in scoped], [2])
        member = family_picker.scoped_families(dbm.User_State["f_member"], "02", FAMILIES)
        self.assertEqual([row["id"] for row in member], [2])

    def test_family_admin_falls_back_when_the_row_is_missing(self):
        scoped = family_picker.scoped_families(dbm.User_State["f_admin"], 9, FAMILIES)
        self.assertEqual(scoped, [{"id": 9, "name": ""}])
        self.assertEqual(family_picker.family_label(scoped[0]), "Family (9)")

    def test_empty_database_and_unknown_role_are_safe(self):
        self.assertEqual(family_picker.scoped_families(dbm.User_State["p_admin"], 1, []), [])
        self.assertEqual(family_picker.scoped_families(dbm.User_State["p_admin"], 1, None), [])
        self.assertEqual(family_picker.scoped_families(None, 1, FAMILIES), [])
        self.assertEqual(family_picker.load_families(lambda: None), [])
        self.assertEqual(family_picker.load_families(lambda: (_ for _ in ()).throw(RuntimeError("db"))), [])

    def test_all_families_choice_uses_a_localized_label(self):
        choices = family_picker.family_picker_choices(
            FAMILIES[:2],
            {"all_families": "所有家族"},
            include_all=True,
        )
        self.assertEqual(choices[0], {"id": 0, "label": "所有家族"})
        self.assertEqual(choices[1]["label"], "瀚海瀛汪高氏家族 (1)")
        self.assertEqual(family_picker.choice_id_for_label("所有家族", choices), 0)
        self.assertEqual(
            family_picker.preferred_choice_label(choices, include_all=True),
            "所有家族",
        )

    def test_optional_none_choice_is_not_all_families(self):
        choices = family_picker.family_picker_choices(
            FAMILIES[:1],
            {"none": "無"},
            allow_none=True,
        )
        self.assertEqual(choices[0], {"id": 0, "label": "無"})


class MemberSearchHelperTests(unittest.TestCase):
    MEMBERS = [
        {"id": 11, "name": "Wang Mei", "alias": "Mei"},
        {"id": 12, "name": "Chen Wei", "alias": ""},
        {"id": 13, "name": "高明", "alias": "Ming"},
    ]

    def test_name_alias_and_id_match_without_case(self):
        labels, ids, rows = family_picker.member_picker_choices(self.MEMBERS, "wang")
        self.assertEqual(ids, [11])
        self.assertEqual(labels, ["Wang Mei (11)"])
        self.assertEqual([row["id"] for row in family_picker.filter_members(self.MEMBERS, "ming")], [13])
        self.assertEqual([row["id"] for row in family_picker.filter_members(self.MEMBERS, "12")], [12])
        self.assertEqual(len(family_picker.filter_members(self.MEMBERS, "")), 3)
        self.assertEqual(family_picker.filter_members(self.MEMBERS, "nobody"), [])

    def test_load_family_members_filters_and_survives_errors(self):
        def search(*, name="", family_id=0, limit=None):
            self.assertEqual(family_id, 1)
            return list(self.MEMBERS)

        rows = family_picker.load_family_members(1, "chen", search_members=search)
        self.assertEqual([row["id"] for row in rows], [12])
        self.assertEqual(family_picker.load_family_members(0, "chen", search_members=search), [])
        self.assertEqual(
            family_picker.load_family_members(
                1,
                "",
                search_members=lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("db")),
            ),
            [],
        )


class PageHookupTests(unittest.TestCase):
    def test_admin_pages_use_the_shared_family_picker(self):
        fam = (ROOT / "pages" / "2_famMgmt.py").read_text(encoding="utf-8")
        art = (ROOT / "pages" / "5_artMgmt.py").read_text(encoding="utf-8")
        news = (ROOT / "pages" / "10_newsletter.py").read_text(encoding="utf-8")
        media = (ROOT / "pages" / "11_family_media.py").read_text(encoding="utf-8")
        three = (ROOT / "pages" / "6_show_3G.py").read_text(encoding="utf-8")
        self.assertIn("family_picker.render_family_select", fam)
        self.assertIn("include_all=True", fam)
        self.assertIn('_family_picker(', fam)
        self.assertNotIn("st.number_input(\n                f\"{UI_TEXTS['search']} {UI_TEXTS['family']} {UI_TEXTS['id']}\"", fam)
        self.assertIn("family_picker.render_family_select", art)
        self.assertNotIn("st.number_input(\n                _admin_label(\"filter_family_id\"", art)
        self.assertIn('key="newsletter_family_id"', news)
        self.assertIn("family_picker.render_family_select", news)
        self.assertIn("newsletter_ops_link", news)
        self.assertIn("newsletter_preview_only", news)
        self.assertIn("family_picker.family_label", media)
        self.assertIn("media_depth_help", media)
        self.assertIn("member_picker_choices", three)
        self.assertIn("three_gen_search_name", three)
        self.assertIn("three_gen_caption", three)
        self.assertNotIn("st.number_input", three)
        related = (ROOT / "pages" / "7_show_related.py").read_text(encoding="utf-8")
        case = (ROOT / "pages" / "8_caseMgmt.py").read_text(encoding="utf-8")
        self.assertIn("family_picker.render_family_select", related)
        self.assertIn("family_picker.render_member_select", related)
        self.assertIn("show_relation_graph", related)
        self.assertNotIn("st.number_input", related)
        self.assertNotIn("UI_TEXTS['submit']", related)
        self.assertIn("family_picker.render_member_select", case)
        self.assertIn("_case_pick_member", case)
        self.assertNotIn("search_parent_id", case)
        self.assertNotIn("add_adopted_parent_family_id_2\",\n                    min_value=0", case)


if __name__ == "__main__":
    unittest.main()
