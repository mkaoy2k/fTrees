"""Platform Admin Home is a dashboard; raw DB tools live on a gated page."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import db_utils as dbm
import nav


class AdminHomeDbMgmtTests(unittest.TestCase):
    def test_db_mgmt_page_requires_platform_admin(self):
        source = (ROOT / "pages" / "12_dbMgmt.py").read_text(encoding="utf-8")
        self.assertIn("require_role", source)
        self.assertIn('User_State["p_admin"]', source)
        self.assertNotIn('User_State["f_admin"]', source)
        self.assertNotIn('User_State["f_member"]', source)
        main = source[source.index('if __name__ == "__main__"'):]
        self.assertIn("init_session_state", main)
        self.assertLess(main.index("init_session_state"), main.index("require_role"))
        self.assertIn("drop_table", source)
        self.assertIn("remove_column_if_exists", source)
        self.assertIn("show_back_end", source)
        self.assertIn("danger_zone", source)

        allowed = (dbm.User_State["p_admin"],)
        self.assertEqual(
            nav.role_is_allowed(True, dbm.User_State["p_admin"], allowed),
            "ok",
        )
        self.assertEqual(
            nav.role_is_allowed(True, dbm.User_State["f_admin"], allowed),
            "denied",
        )
        self.assertEqual(
            nav.role_is_allowed(True, dbm.User_State["f_member"], allowed),
            "denied",
        )
        self.assertEqual(
            nav.role_is_allowed(False, dbm.User_State["p_admin"], allowed),
            "login",
        )

    def test_nav_lists_db_mgmt_for_platform_admin_only(self):
        platform_pages = [
            item["page"] for item in nav.navigation_links(dbm.User_State["p_admin"])
        ]
        admin_pages = [
            item["page"] for item in nav.navigation_links(dbm.User_State["f_admin"])
        ]
        member_pages = [
            item["page"] for item in nav.navigation_links(dbm.User_State["f_member"])
        ]
        self.assertIn("pages/12_dbMgmt.py", platform_pages)
        self.assertNotIn("pages/12_dbMgmt.py", admin_pages)
        self.assertNotIn("pages/12_dbMgmt.py", member_pages)

        labeled = nav.navigation_links(
            dbm.User_State["p_admin"],
            {"DB": "資料庫", "management": "管理"},
        )
        db_label = next(
            item["label"] for item in labeled if item["page"] == "pages/12_dbMgmt.py"
        )
        self.assertEqual(db_label, "資料庫 管理")

        fallback = nav.navigation_links(dbm.User_State["p_admin"], {"home": "Home"})
        fallback_label = next(
            item["label"] for item in fallback if item["page"] == "pages/12_dbMgmt.py"
        )
        self.assertEqual(fallback_label, "Database Management")

    def test_platform_admin_home_is_an_overview_without_danger_zone(self):
        source = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        start = source.index("def _padmin_count")
        end = source.index("# Main application", start)
        home = source[start:end]
        self.assertNotIn("drop_table", home)
        self.assertNotIn("init_db_management", home)
        self.assertNotIn("get_table_structure", home)
        self.assertNotIn("remove_column_if_exists", home)
        self.assertNotIn("Drop Table", home)
        self.assertIn("st.page_link", home)
        self.assertIn("pages/1_usrMgmt.py", home)
        self.assertIn("pages/2_famMgmt.py", home)
        self.assertIn("pages/5_artMgmt.py", home)
        self.assertIn("pages/10_newsletter.py", home)
        self.assertIn("pages/11_family_media.py", home)
        self.assertIn("pages/12_dbMgmt.py", home)
        self.assertIn("get_total_records", home)
        self.assertIn("reset_password_page", home)
        self.assertIn('texts.get("danger_zone"', home)

        self.assertIn("initial_sidebar_state=portal_sidebar_state(False)", source)
        self.assertNotIn('initial_sidebar_state="expanded"', source)

    def test_unauthenticated_subpage_returns_to_login_without_cookies(self):
        source = (ROOT / "nav.py").read_text(encoding="utf-8")
        self.assertIn('st.switch_page("fTrees.py")', source)
        self.assertNotIn("cookie", source.lower())
        self.assertEqual(
            nav.role_is_allowed(False, None, (dbm.User_State["p_admin"],)),
            "login",
        )
        page = (ROOT / "pages" / "12_dbMgmt.py").read_text(encoding="utf-8")
        self.assertIn("init_session_state", page)
        login = (ROOT / "fTrees.py").read_text(encoding="utf-8")
        self.assertIn("fu.session_texts()", login)
        self.assertIn("hide_default_navigation()", login)
        context = (ROOT / "context_utils.py").read_text(encoding="utf-8")
        self.assertIn('LANGUAGE = os.getenv("L10N", "US")', context)
        texts = (ROOT / "funcUtils.py").read_text(encoding="utf-8")
        self.assertIn('language = app.get("language", default)', texts)


if __name__ == "__main__":
    unittest.main()
