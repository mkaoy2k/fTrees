"""Admin confirmation buttons, relation-type labels, and leftover strings."""
import json
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import birthday_helpers
import case_helpers
import editor_guard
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
NEW_KEYS = (
    "birthday_month_none",
    "not_provided",
    "relation_label_child",
    "relation_label_child_ai",
    "relation_label_child_ao",
    "relation_label_child_step",
    "relation_label_parent",
    "relation_label_parent_ai",
    "relation_label_parent_ao",
    "relation_label_parent_step",
    "relation_label_sibling",
    "relation_label_spouse",
    "relation_label_spouse_cu",
    "relation_label_spouse_divorced",
    "relation_label_spouse_dp",
    "relation_label_spouse_separated",
    "relation_label_other",
)


class ConfirmationButtonTests(unittest.TestCase):
    def test_publish_button_stays_disabled_until_confirmed(self):
        self.assertTrue(birthday_helpers.publish_disabled(False))
        self.assertTrue(birthday_helpers.publish_disabled(None))
        self.assertTrue(birthday_helpers.publish_disabled("yes"))
        self.assertFalse(birthday_helpers.publish_disabled(True))

    def test_save_button_stays_disabled_until_file_and_confirm(self):
        self.assertTrue(editor_guard.save_disabled(None, True))
        self.assertTrue(editor_guard.save_disabled("/tmp/data/me.csv", False))
        self.assertFalse(editor_guard.save_disabled("/tmp/data/me.csv", True))

    def test_pages_disable_buttons_and_keep_server_guards(self):
        birthday = (ROOT / "pages" / "9_birthday.py").read_text(encoding="utf-8")
        self.assertIn("disabled=birthday_helpers.publish_disabled(confirm_publish)", birthday)
        self.assertIn("birthday_helpers.publish_confirmed(confirm_publish)", birthday)
        self.assertIn("birthday_publish_confirm", birthday)

        for name, form_key, confirm_key in (
            ("pages/3_csv_editor.py", "csv_save_form", "csv_overwrite_confirm"),
            ("pages/4_json_editor.py", "json_save_form", "json_overwrite_confirm"),
        ):
            source = (ROOT / name).read_text(encoding="utf-8")
            with self.subTest(page=name):
                self.assertIn(f'key="{confirm_key}"', source)
                self.assertLess(
                    source.index(f'key="{confirm_key}"'),
                    source.index(f'st.form("{form_key}", enter_to_submit=False)'),
                )
                self.assertIn(
                    "disabled=editor_guard.save_disabled(file_path, confirm_overwrite)",
                    source,
                )
                self.assertIn("editor_guard.overwrite_allowed", source)
                self.assertIn("enter_to_submit=False", source)
                self.assertIn("overwrite_file_confirm", source)


class RelationLabelTests(unittest.TestCase):
    def test_known_and_legacy_values_use_catalog_labels(self):
        texts = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        self.assertEqual(family_picker.relation_display_label("child", texts), "子女")
        self.assertEqual(family_picker.relation_display_label("parent", texts), "父母")
        self.assertEqual(family_picker.relation_display_label("other", texts), "其他")
        self.assertEqual(
            family_picker.relation_display_label("child adopted within the family", texts),
            "家族內收養子女",
        )
        self.assertEqual(
            family_picker.relation_display_label("child ai", texts),
            "家族內收養子女",
        )
        self.assertEqual(
            family_picker.relation_display_label(Relation_Type["child ai"], texts),
            "家族內收養子女",
        )

    def test_unknown_values_fall_back_to_the_raw_string(self):
        texts = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        self.assertEqual(
            family_picker.relation_display_label("godparent", texts),
            "godparent",
        )
        self.assertEqual(
            family_picker.relation_display_label("任何關係類型", texts),
            "任何關係類型",
        )
        self.assertEqual(family_picker.relation_display_label("", texts), "")
        self.assertEqual(family_picker.relation_display_label(None, texts), "")

    def test_english_labels_keep_readable_stored_wording(self):
        texts = json.loads((ROOT / "L10N_US.json").read_text(encoding="utf-8"))
        self.assertEqual(
            family_picker.relation_display_label("spouse divorced", texts),
            "Spouse (divorced)",
        )
        self.assertEqual(
            family_picker.relation_display_label("child", texts),
            "Child",
        )

    def test_pages_map_labels_without_changing_stored_values(self):
        related = (ROOT / "pages" / "7_show_related.py").read_text(encoding="utf-8")
        case = (ROOT / "pages" / "8_caseMgmt.py").read_text(encoding="utf-8")
        family = (ROOT / "pages" / "2_famMgmt.py").read_text(encoding="utf-8")
        self.assertIn("family_picker.relation_display_label", related)
        self.assertIn("format_func=", related)
        self.assertIn("label=display_relation", related)
        self.assertIn("format_func=_relation_label", case)
        self.assertIn("shown_birth_date", case)
        self.assertNotIn("{father['born']}", case)
        self.assertNotIn("selected_child.get('born', 'N/A')", case)
        self.assertIn("format_func=lambda value: family_picker.relation_display_label", family)
        self.assertIn("family_picker.relation_display_label(value, UI_TEXTS)", family)
        self.assertIn('missing = _ui("not_provided", "Not provided")', family)
        self.assertNotIn("df[col] = df[col].astype(str)", family)


class LeftoverStringTests(unittest.TestCase):
    def test_missing_birth_dates_use_localized_placeholder(self):
        texts = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        self.assertEqual(case_helpers.shown_birth_date({"born": None}, texts), "未提供")
        self.assertEqual(case_helpers.shown_birth_date({}, texts), "未提供")
        self.assertEqual(
            case_helpers.shown_birth_date(
                {"born": date(1990, 5, 2), "born_date_precision": "exact"},
                texts,
            ),
            "1990-05-02",
        )

    def test_birthday_empty_message_has_no_internal_identifier(self):
        texts = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        message = birthday_helpers.empty_month_message(texts)
        self.assertEqual(message, "這個月份找不到成員。")
        self.assertNotIn("birthday_of_the_month_page", message)
        source = (ROOT / "pages" / "9_birthday.py").read_text(encoding="utf-8")
        self.assertIn("birthday_helpers.empty_month_message", source)
        self.assertNotIn("fu.get_function_name()}: {UI_TEXTS['members']}", source)

    def test_member_search_heading_omits_zero_and_names_a_family(self):
        texts = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        self.assertEqual(
            family_picker.member_search_heading(texts, None),
            "搜尋 家族 成員",
        )
        self.assertEqual(
            family_picker.member_search_heading(texts, {"id": 0, "name": ""}),
            "搜尋 家族 成員",
        )
        self.assertEqual(
            family_picker.member_search_heading(texts, {"id": 2, "name": "Chen"}),
            "搜尋 家族 Chen 成員",
        )
        source = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        start = source.index("def search_members_page()")
        end = source.index("\ndef ", start + 1)
        page = source[start:end]
        self.assertIn("member_search_heading", page)
        self.assertNotIn("({UI_TEXTS['id']}: {family_id})", page)

    def test_new_keys_exist_in_every_catalog(self):
        tw = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        cn = json.loads((ROOT / "L10N_CN.json").read_text(encoding="utf-8"))
        us = json.loads((ROOT / "L10N_US.json").read_text(encoding="utf-8"))
        self.assertEqual(tw["not_provided"], "未提供")
        self.assertEqual(cn["not_provided"], "未提供")
        self.assertEqual(us["not_provided"], "Not provided")
        self.assertEqual(tw["relation_label_child"], "子女")
        for name in CATALOGS:
            data = json.loads((ROOT / name).read_text(encoding="utf-8"))
            missing = [key for key in NEW_KEYS if key not in data]
            self.assertEqual(missing, [], name)
            missing_us = sorted(set(us) - set(data))
            self.assertEqual(missing_us, [], name)


if __name__ == "__main__":
    unittest.main()
