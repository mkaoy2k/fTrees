"""Display-only localization: unique relation labels, table mapping, CSV headers."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import birthday_helpers
import family_picker
import graph_text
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
    "graph_center_member",
    "graph_family_member",
    "graph_relation",
    "relation_id",
    "relation_since",
    "relation_ended",
    "choose_an_option",
    "status",
)


def _load_csv_editor():
    spec = importlib.util.spec_from_file_location(
        "csv_editor_page",
        ROOT / "pages" / "3_csv_editor.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RelationDropdownDedupTests(unittest.TestCase):
    def setUp(self):
        self.tw = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))

    def test_search_and_add_show_each_localized_label_once(self):
        search = family_picker.relation_type_choices(
            self.tw,
            include_all=True,
            include_other=True,
            relation_map=Relation_Type,
        )
        add = family_picker.relation_type_choices(
            self.tw,
            include_other=True,
            relation_map=Relation_Type,
            canonical_only=True,
        )
        for choices in (search, add):
            labels = [
                family_picker.relation_choice_label(value, self.tw)
                for value in choices
            ]
            self.assertEqual(labels, list(dict.fromkeys(labels)))
            self.assertEqual(labels.count("其他"), 1)
            self.assertIn("其他關係類型", labels)
        for legacy in (
            "child ai",
            "child ao",
            "parent ai",
            "parent ao",
            "spouse cu",
            "spouse dp",
        ):
            self.assertNotIn(legacy, search)
            self.assertNotIn(legacy, add)
        self.assertIn("child adopted within the family", add)
        self.assertTrue(set(add) - {self.tw["relation_type_other"]} <= set(Relation_Type.values()))

    def test_search_aliases_cover_canonical_and_legacy_rows(self):
        aliases = family_picker.relation_search_values(
            "child adopted within the family",
            Relation_Type,
        )
        self.assertIn("child adopted within the family", aliases)
        self.assertIn("child ai", aliases)
        stored = {
            "child adopted within the family": [{"id": 1, "relation": "child adopted within the family"}],
            "child ai": [{"id": 2, "relation": "child ai"}],
        }
        rows = family_picker.search_relations_by_type(
            "child adopted within the family",
            lambda value: stored.get(value, []),
            Relation_Type,
        )
        self.assertEqual([row["id"] for row in rows], [1, 2])

    def test_update_keeps_a_legacy_stored_value_without_duplicating_the_label(self):
        choices = family_picker.relation_type_choices(
            self.tw,
            include_other=True,
            relation_map=Relation_Type,
            current="child ai",
        )
        self.assertIn("child ai", choices)
        self.assertNotIn("child adopted within the family", choices)
        labels = [
            family_picker.relation_display_label(value, self.tw)
            for value in choices
            if value != self.tw["relation_type_other"]
        ]
        self.assertEqual(labels.count("家族內收養子女"), 1)


class DisplayMappingTests(unittest.TestCase):
    def setUp(self):
        self.tw = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        self.us = json.loads((ROOT / "L10N_US.json").read_text(encoding="utf-8"))

    def test_member_headers_gender_and_missing_values_are_localized(self):
        frame = pd.DataFrame(
            [
                {
                    "id": 1,
                    "name": "Ada",
                    "family_id": 2,
                    "alias": None,
                    "email": "",
                    "sex": "F",
                    "born": None,
                    "dad_id": None,
                },
                {
                    "id": 2,
                    "name": "Ben",
                    "family_id": 2,
                    "alias": "B",
                    "email": "ben@example.com",
                    "sex": "M",
                    "born": "1990-01-02",
                    "dad_id": 1,
                },
            ]
        )
        display = family_picker.member_search_display_frame(frame, self.tw)
        self.assertEqual(list(display.columns), list(frame.columns))
        self.assertEqual(display.loc[0, "sex"], "女")
        self.assertEqual(display.loc[1, "sex"], "男")
        self.assertEqual(display.loc[0, "alias"], "未提供")
        self.assertEqual(display.loc[0, "born"], "未提供")
        self.assertEqual(display.loc[0, "dad_id"], "未提供")
        self.assertEqual(display.loc[1, "name"], "Ben")
        precision = family_picker.member_search_display_frame(
            pd.DataFrame([{"born_date_precision": "exact", "death_date_precision": "unknown"}]),
            self.tw,
        )
        self.assertEqual(precision.loc[0, "born_date_precision"], "確切日期")
        self.assertEqual(precision.loc[0, "death_date_precision"], "未知")
        self.assertEqual(family_picker.column_display_label("family_id", self.tw), "家族 編號")
        self.assertEqual(family_picker.column_display_label("sex", self.us), "Gender")
        self.assertEqual(family_picker.sex_display_label("O", self.tw), "其他")
        self.assertEqual(family_picker.shown_missing_value(None, self.tw), "未提供")

    def test_graph_popups_use_catalog_labels_and_keep_english_defaults(self):
        self.assertEqual(graph_text.center_popup("Ada"), "Center Member: Ada")
        self.assertEqual(
            graph_text.center_popup("Ada", self.tw),
            "中心成員: Ada",
        )
        related = graph_text.related_popup("Ben", "父母", self.tw)
        self.assertIn("家族成員: Ben", related)
        self.assertIn("關係: 父母", related)
        self.assertEqual(graph_text.relation_popup("配偶", self.tw), "關係: 配偶")
        self.assertNotIn("Center Member", graph_text.center_popup("Ada", self.tw))

    def test_pages_use_display_helpers_without_rewriting_stored_fields(self):
        family = (ROOT / "pages" / "2_famMgmt.py").read_text(encoding="utf-8")
        search = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        related = (ROOT / "pages" / "7_show_related.py").read_text(encoding="utf-8")
        csv_page = (ROOT / "pages" / "3_csv_editor.py").read_text(encoding="utf-8")
        self.assertIn("canonical_only=True", family)
        self.assertIn("search_relations_by_type", family)
        self.assertIn('_ui("relation_type", "Relation Type")', family)
        self.assertIn("member_search_display_frame", search)
        self.assertIn("choose_an_option", search)
        self.assertIn("center_popup(center_name, texts)", related)
        self.assertIn("relation_id", related)
        self.assertNotIn("**Relation ID:**", related)
        self.assertNotIn("**Since:**", related)
        self.assertIn("column_config=column_config", csv_page)
        self.assertIn("save_csv(file_path, edited_df)", csv_page)
        self.assertIn("df.to_csv(target, index=False)", csv_page)

    def test_new_keys_exist_in_every_catalog(self):
        tw = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        us = json.loads((ROOT / "L10N_US.json").read_text(encoding="utf-8"))
        self.assertEqual(tw["graph_center_member"], "中心成員")
        self.assertEqual(tw["choose_an_option"], "請選擇")
        self.assertEqual(tw["status"], "狀態")
        self.assertEqual(us["relation_id"], "Relation ID")
        self.assertEqual(us["status"], "Status")
        for name in CATALOGS:
            data = json.loads((ROOT / name).read_text(encoding="utf-8"))
            missing = [key for key in NEW_KEYS if key not in data]
            self.assertEqual(missing, [], name)
            missing_us = sorted(set(us) - set(data))
            self.assertEqual(missing_us, [], name)


class CsvSaveRoundTripTests(unittest.TestCase):
    def test_display_labels_do_not_rename_saved_columns(self):
        tw = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        frame = pd.DataFrame(
            [{"id": 1, "name": "Ada", "family_id": 2, "sex": "F", "custom_col": "keep"}]
        )
        labels = family_picker.display_column_config(frame.columns, tw)
        self.assertEqual(list(labels), ["id", "name", "family_id", "sex", "custom_col"])
        self.assertEqual(labels["name"], "姓名")
        self.assertEqual(labels["custom_col"], "custom_col")
        self.assertEqual(list(frame.columns), ["id", "name", "family_id", "sex", "custom_col"])

        editor = _load_csv_editor()
        with tempfile.TemporaryDirectory(prefix="ftpe-csv-save-") as tmp:
            root = Path(tmp)
            data = root / "data"
            data.mkdir()
            path = data / "members.csv"
            frame.to_csv(path, index=False)
            editor.APP_ROOT = root
            loaded = editor.load_csv(path)
            self.assertEqual(list(loaded.columns), list(frame.columns))
            self.assertTrue(editor.save_csv(path, loaded))
            saved = path.read_text(encoding="utf-8").splitlines()[0]
            self.assertEqual(saved, "id,name,family_id,sex,custom_col")
            self.assertNotIn("姓名", saved)
            self.assertNotIn("家族", saved)

    def test_birthday_export_headers_display_in_traditional_chinese(self):
        tw = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        columns = ["ID", "Name", "Gender", "Birthday", "Email"]
        labels = family_picker.display_column_config(columns, tw)
        self.assertEqual(list(labels), columns)
        self.assertEqual(labels["ID"], "編號")
        self.assertEqual(labels["Name"], "姓名")
        self.assertEqual(labels["Gender"], "性別")
        self.assertEqual(labels["Birthday"], "生日")
        self.assertEqual(labels["Email"], "電子郵件")
        self.assertEqual(labels["Gender"], tw["sex"])
        self.assertEqual(labels["Birthday"], tw["birthday"])
        self.assertEqual(
            family_picker.column_display_label(" gender ", tw),
            "性別",
        )
        self.assertEqual(
            family_picker.column_display_label("BIRTHDAY", tw),
            "生日",
        )
        self.assertEqual(
            family_picker.column_display_label("custom_col", tw),
            "custom_col",
        )
        personal = family_picker.display_column_config(
            [
                "Name",
                "Dad",
                "Mom",
                "Born",
                "Died",
                "Relation",
                "Sex",
                "Order",
                "Aka",
                "Status",
                "Spouse",
                "Married",
                "Href",
            ],
            tw,
        )
        self.assertEqual(personal["Dad"], "父親")
        self.assertEqual(personal["Mom"], "母親")
        self.assertEqual(personal["Born"], "出生日期")
        self.assertEqual(personal["Died"], "死亡日期")
        self.assertEqual(personal["Sex"], "性別")
        self.assertEqual(personal["Order"], "世代")
        self.assertEqual(personal["Aka"], "別名")
        self.assertEqual(personal["Status"], "狀態")
        self.assertEqual(personal["Spouse"], "配偶")
        self.assertEqual(personal["Married"], "婚姻")
        self.assertEqual(personal["Href"], "網址")
        self.assertEqual(list(personal), [
            "Name",
            "Dad",
            "Mom",
            "Born",
            "Died",
            "Relation",
            "Sex",
            "Order",
            "Aka",
            "Status",
            "Spouse",
            "Married",
            "Href",
        ])

    def test_birthday_export_save_round_trip_keeps_header_bytes(self):
        editor = _load_csv_editor()
        columns = list(birthday_helpers.INTERNAL_COLUMNS)
        frame = pd.DataFrame(
            [
                {
                    "ID": 1,
                    "Name": "Ada Chen",
                    "Gender": "女",
                    "Birthday": "1990-01-02",
                    "Email": "ada@example.com",
                }
            ],
            columns=columns,
        )
        original = birthday_helpers.csv_text(frame).encode("utf-8")
        with tempfile.TemporaryDirectory(prefix="ftpe-birthday-csv-") as tmp:
            root = Path(tmp)
            data = root / "data"
            data.mkdir()
            path = data / "birthday_list_january_2026.csv"
            path.write_bytes(original)
            editor.APP_ROOT = root
            loaded = editor.load_csv(path)
            self.assertEqual(list(loaded.columns), columns)
            labels = family_picker.display_column_config(
                loaded.columns,
                json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8")),
            )
            self.assertEqual(list(labels), columns)
            self.assertEqual(labels["Gender"], "性別")
            self.assertEqual(labels["Birthday"], "生日")
            self.assertTrue(editor.save_csv(path, loaded))
            saved = path.read_bytes()
            self.assertEqual(saved.splitlines()[0], original.splitlines()[0])
            self.assertEqual(saved.splitlines()[0], b"ID,Name,Gender,Birthday,Email")
            self.assertEqual(saved, original)
            self.assertNotIn("性別".encode("utf-8"), saved)
            self.assertNotIn("生日".encode("utf-8"), saved)


if __name__ == "__main__":
    unittest.main()
