"""Wave 3B named pickers, relation-type dropdowns, and case-page copy."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import family_picker
from db_connection import Relation_Type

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
WAVE3B_KEYS = (
    "any_member",
    "any_relation_type",
    "case_divorce_separation",
    "case_family_from_member",
    "case_family_required",
    "case_new_adopted_child",
    "case_new_adopted_parent",
    "case_new_marriage",
    "case_new_step_child",
    "case_new_step_parent",
    "member_picker_limit",
    "member_search_none",
    "related_pick_member",
    "related_view_help",
    "relation_search_picker_help",
    "relation_type_other",
    "relation_type_other_value",
    "show_relation_graph",
)


class RelationTypeHelperTests(unittest.TestCase):
    def test_known_types_include_stored_values_and_legacy_keys(self):
        types = family_picker.known_relation_types(Relation_Type)
        self.assertIn("parent", types)
        self.assertIn("child adopted within the family", types)
        self.assertIn("child ai", types)
        self.assertEqual(types[0], "child")

    def test_search_choices_include_any_and_other(self):
        choices = family_picker.relation_type_choices(
            {"any_relation_type": "任何關係類型", "relation_type_other": "其他"},
            include_all=True,
            include_other=True,
            relation_map={"parent": "parent"},
        )
        self.assertEqual(choices[0], "任何關係類型")
        self.assertIn("parent", choices)
        self.assertEqual(choices[-1], "其他")

    def test_dropdown_labels_are_unique_and_add_uses_canonical_values(self):
        texts = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        search = family_picker.relation_type_choices(
            texts,
            include_all=True,
            include_other=True,
            relation_map=Relation_Type,
        )
        add = family_picker.relation_type_choices(
            texts,
            include_other=True,
            relation_map=Relation_Type,
            canonical_only=True,
        )
        search_labels = [
            family_picker.relation_display_label(value, texts)
            for value in search
            if value not in {texts["any_relation_type"], texts["relation_type_other"]}
        ]
        self.assertEqual(len(search_labels), len(set(search_labels)))
        self.assertNotIn("child ai", search)
        self.assertIn("child adopted within the family", search)
        self.assertNotIn("child ai", add)
        self.assertIn("child adopted within the family", add)
        self.assertEqual(
            family_picker.relation_search_values("child adopted within the family"),
            ["child adopted within the family", "child ai"],
        )

    def test_resolve_any_other_and_known_values(self):
        texts = {"any_relation_type": "Any relation type", "relation_type_other": "Other"}
        self.assertEqual(
            family_picker.resolve_relation_type("Any relation type", texts=texts, include_all=True),
            "",
        )
        self.assertEqual(
            family_picker.resolve_relation_type("Other", "godparent", texts=texts),
            "godparent",
        )
        self.assertEqual(
            family_picker.resolve_relation_type("parent", texts=texts),
            "parent",
        )

    def test_ensure_member_row_keeps_the_default_person(self):
        rows = [{"id": 2, "name": "Ben"}]
        kept = family_picker.ensure_member_row(
            rows,
            9,
            get_member=lambda member_id: {"id": member_id, "name": "Ada"},
        )
        self.assertEqual([row["id"] for row in kept], [9, 2])
        self.assertEqual(
            family_picker.ensure_member_row(rows, 2, get_member=lambda _id: None),
            rows,
        )


class PageSourceTests(unittest.TestCase):
    def test_related_page_uses_named_pickers_and_a_query_label(self):
        source = (ROOT / "pages" / "7_show_related.py").read_text(encoding="utf-8")
        self.assertIn("family_picker.render_family_select", source)
        self.assertIn("family_picker.render_member_select", source)
        self.assertIn("show_relation_graph", source)
        self.assertIn("related_view_help", source)
        self.assertNotIn("st.number_input", source)
        self.assertNotIn("UI_TEXTS['submit']", source)
        self.assertIn("st.button(", source)

    def test_case_page_replaces_raw_member_and_family_ids(self):
        source = (ROOT / "pages" / "8_caseMgmt.py").read_text(encoding="utf-8")
        self.assertIn("_case_pick_member", source)
        self.assertIn("family_id_from_parents", source)
        self.assertIn("family_id_from_member", source)
        self.assertIn("case_new_adopted_child", source)
        self.assertIn("_search_buttons", source)
        self.assertIn("_write_buttons", source)
        self.assertNotIn("search_parent_id", source)
        self.assertNotIn("adopted_parent_id", source)
        self.assertNotIn("add_adopted_parent_family_id_2\",\n                    min_value=0", source)
        self.assertNotIn('f"{UI_TEXTS[\'family\']} {UI_TEXTS[\'id\']}:** {family_id}"', source)
        self.assertIn("st.form(", source)
        self.assertIn("enter_to_submit=False", source)
        self.assertNotIn("enter_to_submit=True", source)
        self.assertNotIn('"adopted_child_family"', source)
        prefixes = []
        for line in source.splitlines():
            if "_case_pick_member(" in line:
                prefixes.append(line.split("_case_pick_member(", 1)[1].split(")", 1)[0].strip("\"' "))
        generated = []
        for prefix in prefixes:
            generated.extend([
                f"{prefix}_family",
                f"{prefix}_name_query",
                f"{prefix}_member",
            ])
        self.assertEqual(len(generated), len(set(generated)))
        self.assertNotIn("new_adopted_child_fallback_family", generated)
        self.assertIn("new_adopted_child_fallback_family", source)

    def test_relation_management_uses_member_pickers_and_type_dropdown(self):
        source = (ROOT / "pages" / "2_famMgmt.py").read_text(encoding="utf-8")
        start = source.index("def search_relations_page()")
        end = source.index("\ndef add_member_page()", start)
        page = source[start:end]
        self.assertIn("_member_picker", page)
        self.assertIn("_relation_type_select", page)
        self.assertIn("family_picker.render_member_select", source)
        self.assertNotIn("add_relation_member_id_2\"\n            )", page)
        self.assertNotIn("rel_list = dbm.Relation_Type.keys()", page)
        self.assertIn("update_family_confirm", source)
        self.assertIn("enter_to_submit=False", source)
        self.assertNotIn('with st.form("add_relation_form"):', source)

    def test_wave3b_keys_exist_in_every_catalog(self):
        tw = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        cn = json.loads((ROOT / "L10N_CN.json").read_text(encoding="utf-8"))
        us = json.loads((ROOT / "L10N_US.json").read_text(encoding="utf-8"))
        self.assertEqual(tw["show_relation_graph"], "顯示關係圖")
        self.assertEqual(cn["show_relation_graph"], "显示关系图")
        self.assertEqual(tw["case_new_adopted_child"], "新增收養子女")
        self.assertEqual(cn["case_new_adopted_child"], "新增养子女")
        self.assertEqual(us["show_relation_graph"], "Show relationship graph")
        for name in CATALOGS:
            data = json.loads((ROOT / name).read_text(encoding="utf-8"))
            missing = [key for key in WAVE3B_KEYS if key not in data]
            self.assertEqual(missing, [], name)
            missing_us = sorted(set(us) - set(data))
            self.assertEqual(missing_us, [], name)


if __name__ == "__main__":
    unittest.main()
