"""Wave 3A safety and i18n: birthday query, editor overwrite, family/relation labels."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import birthday_helpers
import editor_guard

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
WAVE3A_KEYS = (
    "birthday_publish_confirm",
    "birthday_publish_need_confirm",
    "created_at",
    "edit_json_content",
    "editing_file",
    "end_date",
    "father_name_if_applicable",
    "join_date_from",
    "join_date_help",
    "join_date_to",
    "last_updated",
    "mother_name_if_applicable",
    "no_data_to_display",
    "no_file_selected",
    "no_valid_file",
    "number_of_rows",
    "original_family_help",
    "original_name_if_different",
    "overwrite_file_confirm",
    "overwrite_file_warning",
    "related_member_id",
    "relation_details",
    "relation_end_before_start",
    "relation_end_help",
    "relation_join_help",
    "relation_member_id_help",
    "relation_member_or_partner_id",
    "relation_partner_id_help",
    "relation_search_error",
    "relation_search_none",
    "relation_type_help",
    "relation_type_member_to_partner",
    "relation_type_placeholder",
    "save_needs_file",
    "show_family_details",
    "start_date",
    "update_family_confirm",
    "update_family_need_confirm",
    "updated_at",
    "view_formatted_json",
    "view_formatted_table",
)


class BirthdaySafetyTests(unittest.TestCase):
    MEMBERS = [
        {"id": 7, "name": "Ada", "sex": "F", "born": "1990-05-02", "email": "ada@example.com"},
        {"id": 8, "name": "Ben", "sex": "M", "born": "1988-05-11", "email": ""},
    ]

    def test_query_helpers_keep_internal_columns_and_do_not_write_csv(self):
        texts = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        frame = birthday_helpers.birthday_frame(self.MEMBERS, texts)
        self.assertEqual(list(frame.columns), list(birthday_helpers.INTERNAL_COLUMNS))
        self.assertEqual(frame.loc[0, "Gender"], texts["sex_female"])
        headers = birthday_helpers.display_headers(texts)
        self.assertEqual(headers["ID"], texts["id"])
        self.assertEqual(headers["Name"], texts["name"])
        self.assertEqual(headers["Gender"], texts["sex"])
        self.assertEqual(headers["Birthday"], texts["birthday"])
        self.assertEqual(headers["Email"], texts["email"])
        csv_data = birthday_helpers.csv_text(frame)
        self.assertTrue(csv_data.startswith("ID,Name,Gender,Birthday,Email"))
        self.assertIn("Ada", csv_data)

        with tempfile.TemporaryDirectory(prefix="ftpe-bday-") as tmp:
            before = set(Path(tmp).iterdir())
            birthday_helpers.csv_text(frame)
            birthday_helpers.csv_filename("五月", 2026)
            after = set(Path(tmp).iterdir())
            self.assertEqual(before, after)
            self.assertEqual(list(Path(tmp).glob("birthday_list_*.csv")), [])

    def test_publish_requires_explicit_confirmation(self):
        self.assertFalse(birthday_helpers.publish_confirmed(False))
        self.assertFalse(birthday_helpers.publish_confirmed(None))
        self.assertFalse(birthday_helpers.publish_confirmed("yes"))
        self.assertTrue(birthday_helpers.publish_confirmed(True))

        source = (ROOT / "pages" / "9_birthday.py").read_text(encoding="utf-8")
        self.assertNotIn("df.to_csv(csv_file", source)
        self.assertNotIn("birthday_list_", source)
        self.assertIn("birthday_helpers.csv_text", source)
        self.assertIn("st.download_button", source)
        self.assertIn("birthday_publish_confirm", source)
        self.assertIn("birthday_helpers.publish_confirmed", source)
        self.assertIn("birthday_helpers.publish_disabled", source)
        self.assertIn("birthday_helpers.display_headers", source)
        self.assertIn("birthday_helpers.empty_month_message", source)
        self.assertNotIn("on_click=on_publish", source)
        self.assertNotIn("fu.get_function_name()}: {UI_TEXTS['members']}", source)


class EditorGuardTests(unittest.TestCase):
    def test_overwrite_requires_a_target_and_confirmation(self):
        self.assertFalse(editor_guard.has_target(None))
        self.assertFalse(editor_guard.has_target(""))
        self.assertTrue(editor_guard.has_target("/tmp/data/me.csv"))
        self.assertEqual(editor_guard.target_name("/tmp/data/me.csv"), "me.csv")
        self.assertIsNone(editor_guard.target_label(None))
        self.assertFalse(editor_guard.overwrite_allowed("/tmp/data/me.csv", False))
        self.assertFalse(editor_guard.overwrite_allowed(None, True))
        self.assertTrue(editor_guard.overwrite_allowed("/tmp/data/me.csv", True))
        self.assertTrue(editor_guard.save_disabled("/tmp/data/me.csv", False))
        self.assertTrue(editor_guard.save_disabled(None, True))
        self.assertFalse(editor_guard.save_disabled("/tmp/data/me.csv", True))

    def test_csv_and_json_editors_show_the_target_and_confirm_overwrite(self):
        for name, form_key in (
            ("pages/3_csv_editor.py", "csv_save_form"),
            ("pages/4_json_editor.py", "json_save_form"),
        ):
            source = (ROOT / name).read_text(encoding="utf-8")
            with self.subTest(page=name):
                self.assertIn("editor_guard.target_label", source)
                self.assertIn("editing_file", source)
                self.assertIn("no_file_selected", source)
                self.assertIn("overwrite_file_confirm", source)
                self.assertIn("overwrite_file_warning", source)
                self.assertIn(f'st.form("{form_key}", enter_to_submit=False)', source)
                self.assertIn("disabled=editor_guard.save_disabled(file_path, confirm_overwrite)", source)
                self.assertIn("editor_guard.overwrite_allowed", source)
                self.assertIn("enter_to_submit=False", source)
                self.assertLess(
                    source.index("overwrite_file_confirm"),
                    source.index(f'st.form("{form_key}", enter_to_submit=False)'),
                )
                self.assertNotIn('st.button(texts.get("save_changes", "Save Changes"), type="primary") and file_path', source)

        csv_source = (ROOT / "pages" / "3_csv_editor.py").read_text(encoding="utf-8")
        json_source = (ROOT / "pages" / "4_json_editor.py").read_text(encoding="utf-8")
        self.assertIn("number_of_rows", csv_source)
        self.assertIn("view_formatted_table", csv_source)
        self.assertNotIn('st.write(f"Number of rows:', csv_source)
        self.assertNotIn('st.expander("View Formatted Table")', csv_source)
        self.assertIn("edit_json_content", json_source)
        self.assertIn("view_formatted_json", json_source)
        self.assertNotIn('"Edit JSON content:"', json_source)
        self.assertNotIn('st.expander("View Formatted JSON")', json_source)
        self.assertIn('st.sidebar.text_input(texts.get("new_filename"', csv_source)
        self.assertIn('st.sidebar.text_input(texts.get("new_filename"', json_source)
        self.assertLess(csv_source.index("new_filename"), csv_source.index('st.form("csv_save_form"'))
        self.assertLess(json_source.index("json_editor"), json_source.index('st.form("json_save_form"'))
        self.assertIn('editor_key = f"json_editor_{st.session_state.get(\'current_file\') or \'new\'}"', json_source)
        self.assertIn("key=editor_key", json_source)
        self.assertIn("elif file_changed and (target is None or not target.exists())", json_source)
        self.assertNotIn('key="json_editor"', json_source)


class FamilyRelationWave3ATests(unittest.TestCase):
    def test_delete_family_selector_is_enabled_and_localized(self):
        source = (ROOT / "pages" / "2_famMgmt.py").read_text(encoding="utf-8")
        start = source.index("def delete_family_page()")
        end = source.index("\ndef delete_relation_page()", start)
        page = source[start:end]
        self.assertIn("family_picker.render_family_select", page)
        self.assertIn("disabled=False", page)
        self.assertIn("disabled=family_id is None", page)
        self.assertIn('show_family_details', page)
        self.assertNotIn('st.button("Show Family Details"', page)
        self.assertIn("st.checkbox", page)
        self.assertIn("if confirm and submit_button:", page)
        self.assertIn("_positive_id", page)
        self.assertNotIn("value=st.session_state.get('delete_family_id'", page)

    def test_update_family_localizes_timestamps_and_requires_confirmation(self):
        source = (ROOT / "pages" / "2_famMgmt.py").read_text(encoding="utf-8")
        start = source.index("def update_family_page()")
        end = source.index("\ndef search_relations_page()", start)
        page = source[start:end]
        self.assertIn("_ui('created_at', 'Created')", page)
        self.assertIn("_ui('last_updated', 'Last Updated')", page)
        self.assertNotIn('st.caption(f"Created:', page)
        self.assertNotIn('st.caption(f"Last Updated:', page)
        self.assertIn("update_family_confirm", page)
        self.assertIn("update_family_need_confirm", page)
        self.assertIn("if not confirm_update:", page)
        self.assertIn("update_family_message", page)
        self.assertNotIn("st.session_state.update_message", page)
        self.assertIn("update_data['id'] = family_id", page)
        self.assertIn("update=True", page)

    def test_relation_management_uses_catalog_keys_and_has_no_stray_paren(self):
        source = (ROOT / "pages" / "2_famMgmt.py").read_text(encoding="utf-8")
        start = source.index("def search_relations_page()")
        end = source.index("\ndef add_member_page()", start)
        page = source[start:end]
        for key in (
            "relation_member_or_partner_id",
            "relation_type",
            "join_date_from",
            "join_date_to",
            "original_name_if_different",
            "father_name_if_applicable",
            "mother_name_if_applicable",
        ):
            self.assertIn(key, page)
        self.assertIn('_ui("relation_member_or_partner_id"', page)
        self.assertIn('_ui("relation_type"', page)
        self.assertNotIn("relation_type_member_to_partner", page)
        self.assertIn("_relation_type_select", page)
        self.assertIn("_member_picker", page)
        self.assertNotIn("st.number_input(\n                _ui(\"relation_member_or_partner_id\"", page)
        self.assertIn('_ui("join_date_from"', page)
        self.assertIn('_ui("join_date_to"', page)
        self.assertIn('_ui("original_name_if_different"', page)
        self.assertIn('_ui("father_name_if_applicable"', page)
        self.assertIn('_ui("mother_name_if_applicable"', page)
        self.assertNotIn("relation_end_date']})", page)
        self.assertNotIn("關係結束日期)", page)
        self.assertIn("UI_TEXTS['relation_end_date']}", page)

        for name in CATALOGS:
            data = json.loads((ROOT / name).read_text(encoding="utf-8"))
            self.assertFalse(
                str(data.get("relation_end_date", "")).endswith(")"),
                name,
            )
            self.assertNotIn("關係結束日期)", json.dumps(data, ensure_ascii=False))

    def test_wave3a_keys_exist_in_every_catalog(self):
        us = json.loads((ROOT / "L10N_US.json").read_text(encoding="utf-8"))
        tw = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        cn = json.loads((ROOT / "L10N_CN.json").read_text(encoding="utf-8"))
        self.assertEqual(tw["show_family_details"], "顯示家族詳細資料")
        self.assertEqual(cn["show_family_details"], "显示家族详细资料")
        self.assertEqual(tw["overwrite_file_confirm"], "我了解「儲存變更」會覆寫此檔案。")
        self.assertEqual(cn["overwrite_file_confirm"], "我了解“保存更改”会覆盖此文件。")
        for name in CATALOGS:
            data = json.loads((ROOT / name).read_text(encoding="utf-8"))
            missing = [key for key in WAVE3A_KEYS if key not in data]
            self.assertEqual(missing, [], name)
            missing_us = sorted(set(us) - set(data))
            self.assertEqual(missing_us, [], name)


if __name__ == "__main__":
    unittest.main()
