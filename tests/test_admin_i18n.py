"""Admin-page Traditional Chinese i18n: labels, role values, and schema headers."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ops_dbMgmt


class AdminI18nSourceTests(unittest.TestCase):
    def test_user_management_uses_localized_role_and_action_labels(self):
        source = (ROOT / "pages" / "1_usrMgmt.py").read_text(encoding="utf-8")
        self.assertIn('UI_TEXTS.get("subscribe", "Subscribe")', source)
        self.assertIn('UI_TEXTS.get("unsubscribe", "Unsubscribe")', source)
        self.assertIn('UI_TEXTS.get("danger_zone", "Danger Zone")', source)
        self.assertNotIn('st.expander("Danger Zone"', source)
        self.assertIn('["f_admin", "f_member"]', source)
        self.assertIn("format_func=", source)
        self.assertIn('if role == "f_admin":', source)
        self.assertNotIn('["Family Admin", "Family Member"]', source)
        self.assertNotIn('if role == "Family Admin":', source)

    def test_family_management_uses_localized_date_placeholder(self):
        source = (ROOT / "pages" / "2_famMgmt.py").read_text(encoding="utf-8")
        self.assertIn("def _date_placeholder():", source)
        self.assertIn('texts.get("date_placeholder")', source)
        self.assertIn("placeholder=_date_placeholder()", source)
        self.assertIn('"in YYYY-MM-DD format"', source)

    def test_article_management_localizes_family_filters(self):
        source = (ROOT / "pages" / "5_artMgmt.py").read_text(encoding="utf-8")
        self.assertIn("_admin_label('current_family_id', 'Current family_id')", source)
        self.assertIn('"platform_admin_article_filter"', source)
        self.assertIn('_admin_label("all_families", "All families")', source)
        self.assertIn('_admin_label("filter_family_id", "Filter family_id")', source)
        self.assertIn("Current family_id", source)
        self.assertIn("All families", source)

    def test_member_search_uses_localized_date_placeholder(self):
        source = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        start = source.index("def search_members_page()")
        end = source.index("\ndef ", start + 1)
        page = source[start:end]
        self.assertIn('UI_TEXTS.get("date_placeholder", "in YYYY-MM-DD format")', page)
        self.assertNotIn('placeholder="in YYYY-MM-DD format"', page)

    def test_db_mgmt_uses_localized_schema_headers(self):
        source = (ROOT / "pages" / "12_dbMgmt.py").read_text(encoding="utf-8")
        self.assertIn("structure_display_rows", source)
        self.assertIn("structure_display_rows(columns, texts)", source)
        self.assertNotIn('"Column Name": col[1]', source)


class SchemaHeaderTests(unittest.TestCase):
    COLUMNS = [
        (1, "id", "integer", 1, None, 1),
        (2, "name", "text", 0, "'US'", 0),
    ]

    def test_english_defaults_match_the_previous_admin_headers(self):
        rows = ops_dbMgmt.structure_display_rows(self.COLUMNS)
        self.assertEqual(
            rows[0],
            {
                "Column Name": "id",
                "Data Type": "integer",
                "Allow NULL": "No",
                "Default": "None",
                "Primary Key": "Yes",
            },
        )
        self.assertEqual(rows[1]["Allow NULL"], "Yes")
        self.assertEqual(rows[1]["Default"], "'US'")
        self.assertEqual(rows[1]["Primary Key"], "No")

    def test_traditional_chinese_headers_come_from_the_catalog(self):
        texts = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        rows = ops_dbMgmt.structure_display_rows(self.COLUMNS, texts)
        self.assertEqual(list(rows[0]), ["欄位名稱", "資料類型", "允許 NULL", "預設值", "主鍵"])
        self.assertEqual(rows[0]["允許 NULL"], "否")
        self.assertEqual(rows[0]["預設值"], "無")
        self.assertEqual(rows[0]["主鍵"], "是")
        self.assertEqual(rows[1]["允許 NULL"], "是")
        self.assertEqual(rows[1]["主鍵"], "否")
