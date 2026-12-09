"""Family media links, the generation grid, and link previews."""
import unittest
from datetime import datetime, timedelta

import db_utils as dbm
import link_preview
import media_grid
import media_urls
from db_media import copy_legacy_member_urls
from media_urls import InvalidMemberURL
from streamlit.elements.lib.shortcut_utils import normalize_shortcut
from tests.db_harness import IsolatedSchema


def _people():
    """The prototype family. Generations are derived, not stored."""
    rows = [
        (1, "Grandpa Wang", None, None, "https://www.youtube.com/watch?v=M7lc1UVf-VE"),
        (2, "Grandma Li", None, None, None),
        (3, "Dad Wang", 1, 2, "https://example.com/photos/dad.jpg"),
        (4, "Mom Chen", None, None, "https://www.facebook.com/mom.chen"),
        (5, "Uncle Wang", 1, 2, "https://example.org/"),
        (6, "Me (focus)", 3, 4, "https://youtu.be/dQw4w9WgXcQ"),
        (7, "Sister", 3, 4, "https://instagram.com/sis"),
        (8, "Cousin", 5, None, None),
        (9, "My son", 6, None, "https://example.com/son.png"),
    ]
    people = {}
    for person_id, name, dad, mom, url in rows:
        media = []
        if url:
            media.append({
                "url": url,
                "media_type": media_urls.classify_media_url(url),
                "title": "",
                "sort_order": 0,
            })
        people[person_id] = {
            "id": person_id,
            "name": name,
            "dad_id": dad,
            "mom_id": mom,
            "born": None,
            "is_deceased": False,
            "media": media,
        }
    return people


def _walk(rows, moves):
    row, col = media_grid.focus_position(rows, 6)
    names = [rows[row]["cells"][col]["name"]]
    for delta_row, delta_col in moves:
        row, col = media_grid.move_cursor(rows, row, col, delta_row, delta_col)
        names.append(rows[row]["cells"][col]["name"])
    return names


class UrlTests(unittest.TestCase):
    def test_placeholder_and_scheme(self):
        for blank in (None, "", "   ", "https://", "HTTP://", "https:///", "http://"):
            self.assertIsNone(media_urls.normalize_member_url(blank))
            self.assertIsNone(media_urls.display_url(blank))
        self.assertEqual(
            media_urls.normalize_member_url(" HTTPS://Example.COM/a "),
            "https://example.com/a",
        )
        for bad in ("javascript:alert(1)", "ftp://example.com", "data:text/html,hi", "http://user:pass@example.com", "not a url"):
            with self.assertRaises(InvalidMemberURL):
                media_urls.normalize_member_url(bad)
            self.assertIsNone(media_urls.display_url(bad))

    def test_classify_and_youtube(self):
        self.assertEqual(media_urls.youtube_id("https://www.youtube.com/watch?v=M7lc1UVf-VE"), "M7lc1UVf-VE")
        self.assertEqual(media_urls.youtube_id("https://youtu.be/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(
            media_urls.youtube_embed_url("https://www.youtube.com/shorts/abcdefghijk"),
            "https://www.youtube-nocookie.com/embed/abcdefghijk",
        )
        self.assertEqual(media_urls.classify_media_url("https://example.com/photos/dad.jpg"), "image")
        self.assertEqual(media_urls.classify_media_url("https://example.com/son.png"), "image")
        self.assertEqual(media_urls.classify_media_url("https://example.com/clip.mp4"), "video")
        self.assertEqual(media_urls.classify_media_url("https://www.facebook.com/mom.chen"), "social")
        self.assertEqual(media_urls.classify_media_url("https://instagram.com/sis"), "social")
        self.assertEqual(media_urls.classify_media_url("https://example.org/"), "website")
        self.assertEqual(media_urls.classify_media_url("https://"), "none")
        self.assertEqual(media_urls.coerce_media_type("social", "https://example.org/"), "social")
        self.assertEqual(media_urls.coerce_media_type("auto", "https://example.com/a.jpg"), "image")


class GridTests(unittest.TestCase):
    def test_prototype_arrow_path(self):
        grid = media_grid.build_media_grid(
            6,
            _people(),
            [(1, 2), (3, 4)],
            up=2,
            down=2,
        )
        names = [[cell["name"] for cell in row["cells"]] for row in grid["rows"]]
        self.assertEqual(names, [
            ["Grandma Li", "Grandpa Wang"],
            ["Dad Wang", "Mom Chen", "Uncle Wang"],
            ["Me (focus)", "Sister", "Cousin"],
            ["My son"],
        ])
        self.assertEqual(
            _walk(grid["rows"], [(-1, 0), (0, 1), (1, 0), (1, 0), (0, 1)]),
            ["Me (focus)", "Dad Wang", "Mom Chen", "Me (focus)", "My son", "My son"],
        )
        roles = {cell["name"]: cell["role"] for row in grid["rows"] for cell in row["cells"]}
        self.assertEqual(roles["Me (focus)"], "focus")
        self.assertEqual(roles["Sister"], "sibling")
        self.assertEqual(roles["Mom Chen"], "parent")
        self.assertEqual(roles["Cousin"], "cousin")
        self.assertEqual(roles["Dad Wang"], "parent")
        self.assertEqual(roles["My son"], "child")

    def test_up_from_a_spouse_without_parents_keeps_the_column(self):
        grid = media_grid.build_media_grid(6, _people(), [(1, 2), (3, 4)])
        rows = grid["rows"]
        # Mom Chen is column 1. She has no parents in the grid.
        row, col = 1, 1
        self.assertEqual(rows[row]["cells"][col]["name"], "Mom Chen")
        row, col = media_grid.move_cursor(rows, row, col, -1, 0)
        self.assertEqual(rows[row]["cells"][col]["name"], "Grandpa Wang")

    def test_links_only_hides_empty_cells_and_depth_stops(self):
        people = _people()
        people[10] = {
            "id": 10, "name": "Great", "dad_id": None, "mom_id": None,
            "born": None, "is_deceased": False, "media": [],
        }
        people[1]["dad_id"] = 10
        wide = media_grid.build_media_grid(6, people, [(1, 2), (3, 4)], up=3, down=1)
        names = [cell["name"] for row in wide["rows"] for cell in row["cells"]]
        self.assertIn("Great", names)
        short = media_grid.build_media_grid(6, people, [(1, 2), (3, 4)], up=1, down=1)
        short_names = [cell["name"] for row in short["rows"] for cell in row["cells"]]
        self.assertNotIn("Great", short_names)
        self.assertNotIn("Grandpa Wang", short_names)
        only = media_grid.build_media_grid(6, _people(), [(1, 2), (3, 4)], links_only=True)
        only_names = [cell["name"] for row in only["rows"] for cell in row["cells"]]
        self.assertNotIn("Grandma Li", only_names)
        self.assertNotIn("Cousin", only_names)
        self.assertIn("Me (focus)", only_names)

    def test_family_scope(self):
        self.assertEqual(
            media_grid.media_family_scope(dbm.User_State["f_member"], 4),
            4,
        )
        self.assertIsNone(media_grid.media_family_scope(dbm.User_State["f_admin"], 0))
        self.assertEqual(
            media_grid.media_family_scope(dbm.User_State["p_admin"], 1, 9),
            9,
        )
        self.assertIsNone(media_grid.media_family_scope(dbm.User_State["p_admin"], 1, 0))
        with self.assertRaises(PermissionError):
            media_grid.media_family_scope(7, 1)
        self.assertTrue(media_grid.can_manage_member_links(dbm.User_State["p_admin"], 1, 2))
        self.assertTrue(media_grid.can_manage_member_links(dbm.User_State["f_admin"], 3, 3))
        self.assertFalse(media_grid.can_manage_member_links(dbm.User_State["f_admin"], 3, 4))
        self.assertFalse(media_grid.can_manage_member_links(dbm.User_State["f_member"], 3, 3))


class PreviewTests(unittest.TestCase):
    def test_public_address_and_redirect_guard(self):
        self.assertTrue(link_preview.is_public_ip("8.8.8.8"))
        self.assertFalse(link_preview.is_public_ip("127.0.0.1"))
        self.assertFalse(link_preview.is_public_ip("10.1.2.3"))
        self.assertFalse(link_preview.is_public_ip("169.254.169.254"))
        self.assertFalse(link_preview.is_public_ip("100.64.0.1"))
        self.assertFalse(link_preview.public_http_target("http://127.0.0.1/secret", lambda host, port: ["8.8.8.8"]))
        self.assertFalse(link_preview.public_http_target("http://localhost/x", lambda host, port: ["8.8.8.8"]))

        def opener(url, timeout):
            if url.startswith("https://example.com"):
                return 302, {"location": "http://127.0.0.1/secret"}, b""
            return 200, {}, b"<html></html>"

        blocked = link_preview.fetch_link_preview(
            "https://example.com/page",
            resolve=lambda host, port: ["8.8.8.8"],
            opener=opener,
        )
        self.assertEqual(blocked["status"], "error")

        def ok(url, timeout):
            body = (
                b"<html><head><title>Ignored</title>"
                b'<meta property="og:title" content="Dad">'
                b'<meta property="og:description" content="Hello">'
                b'<meta property="og:image" content="https://cdn.example/a.jpg">'
                b"</head></html>"
            )
            return 200, {"content-type": "text/html"}, body

        fetched = link_preview.fetch_link_preview(
            "https://example.com/dad",
            resolve=lambda host, port: ["8.8.8.8"],
            opener=ok,
        )
        self.assertEqual(fetched["status"], "ok")
        self.assertEqual(fetched["title"], "Dad")
        self.assertEqual(fetched["description"], "Hello")
        self.assertEqual(fetched["image_url"], "https://cdn.example/a.jpg")

    def test_private_image_is_dropped(self):
        parsed = link_preview.parse_open_graph(
            '<meta property="og:image" content="http://169.254.169.254/latest">',
            "https://example.com/a",
            lambda host, port: ["8.8.8.8"],
        )
        self.assertIsNone(parsed["image_url"])


class MediaDatabaseTests(IsolatedSchema, unittest.TestCase):
    def setUp(self):
        IsolatedSchema.setUp(self)
        dbm.init_db()

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def _family(self, name):
        with dbm.get_db_connection() as conn:
            return conn.execute(
                "INSERT INTO families (name) VALUES (%s) RETURNING id",
                (name,),
            ).fetchone()["id"]

    def _member(self, name, family_id, **extra):
        data = {
            "name": name,
            "born": extra.pop("born", "1980-01-01"),
            "gen_order": 1,
            "sex": "M",
            "family_id": family_id,
        }
        data.update(extra)
        return dbm.add_or_update_member(data)

    def test_legacy_urls_are_copied_without_placeholders(self):
        with dbm.get_db_connection() as conn:
            real = conn.execute(
                """
                INSERT INTO members (name, url, gen_order, is_deceased)
                VALUES ('Real', 'HTTPS://Example.COM/tree', 1, false)
                RETURNING id
                """
            ).fetchone()["id"]
            blank = conn.execute(
                """
                INSERT INTO members (name, url, gen_order, is_deceased)
                VALUES ('Blank', 'https://', 1, false)
                RETURNING id
                """
            ).fetchone()["id"]
            copied = copy_legacy_member_urls(conn)
        self.assertEqual(copied, 1)
        self.assertEqual(dbm.list_member_media(real)[0]["url"], "https://example.com/tree")
        self.assertEqual(dbm.list_member_media(real)[0]["media_type"], "website")
        self.assertEqual(dbm.list_member_media(blank), [])
        self.assertEqual(dbm.get_member(real)["url"], "HTTPS://Example.COM/tree")
        self.assertEqual(dbm.get_member(blank)["url"], "https://")
        with dbm.get_db_connection() as conn:
            self.assertEqual(copy_legacy_member_urls(conn), 0)

    def test_writes_keep_members_url_as_the_primary_link(self):
        family_id = self._family("Wang")
        member_id = self._member("Ada", family_id, url="https://")
        self.assertIsNone(dbm.get_member(member_id)["url"])
        self.assertEqual(dbm.list_member_media(member_id), [])
        with self.assertRaises(InvalidMemberURL):
            self._member("Bad", family_id, url="javascript:alert(1)")
        kept = self._member("Bea", family_id, url="https://example.com/bea")
        self.assertEqual(dbm.get_member(kept)["url"], "https://example.com/bea")
        second = dbm.add_member_media(kept, "https://www.youtube.com/watch?v=M7lc1UVf-VE", title="Talk")
        self.assertTrue(second)
        self.assertEqual(dbm.get_member(kept)["url"], "https://example.com/bea")
        rows = dbm.list_member_media(kept)
        self.assertEqual([row["media_type"] for row in rows], ["website", "youtube"])
        self.assertTrue(dbm.move_member_media(rows[1]["id"], -1))
        self.assertEqual(dbm.get_member(kept)["url"], "https://www.youtube.com/watch?v=M7lc1UVf-VE")
        self.assertTrue(dbm.delete_member_media(dbm.list_member_media(kept)[0]["id"]))
        self.assertEqual(dbm.get_member(kept)["url"], "https://example.com/bea")
        self.assertTrue(dbm.update_member(kept, {"url": None}))
        self.assertIsNone(dbm.get_member(kept)["url"])
        self.assertEqual(dbm.list_member_media(kept), [])
        with self.assertRaises(ValueError):
            dbm.add_member_media(kept, "https://example.com/a")
            dbm.add_member_media(kept, "https://example.com/a")

    def test_search_and_grid_stay_inside_the_family(self):
        wang = self._family("Wang")
        other = self._family("Other")
        dad = self._member("Dad Wang", wang, url="https://example.com/dad.jpg")
        mom = self._member("Mom Chen", wang, url="https://www.facebook.com/mom.chen")
        me = self._member("Me", wang, dad_id=dad, mom_id=mom, url="https://youtu.be/dQw4w9WgXcQ")
        self._member("Sister", wang, dad_id=dad, mom_id=mom)
        outsider = self._member("Outsider", other, url="https://example.org/out")
        dbm.add_or_update_relation({"member_id": dad, "partner_id": mom, "relation": "spouse"})
        names = {row["name"] for row in dbm.search_members(family_id=wang, has_link=True)}
        self.assertEqual(names, {"Dad Wang", "Mom Chen", "Me"})
        self.assertNotIn("Sister", names)
        self.assertEqual(
            {row["name"] for row in dbm.search_members(family_id=other, has_link=True)},
            {"Outsider"},
        )
        grid = dbm.load_media_grid(me, wang)
        seen = [cell["name"] for row in grid["rows"] for cell in row["cells"]]
        self.assertEqual(seen, ["Dad Wang", "Mom Chen", "Me", "Sister"])
        self.assertNotIn("Outsider", seen)
        self.assertIsNone(dbm.load_media_grid(outsider, wang))
        only = dbm.load_media_grid(me, wang, links_only=True)
        only_names = [cell["name"] for row in only["rows"] for cell in row["cells"]]
        self.assertNotIn("Sister", only_names)
        self.assertIn("Mom Chen", only_names)

    def test_preview_cache_expires(self):
        now = datetime(2026, 1, 1, 12, 0, 0)
        stored = link_preview.store_preview(
            "https://example.com/a",
            {"status": "ok", "title": "A", "description": "B", "image_url": None},
            now=now,
        )
        self.assertEqual(stored["title"], "A")
        self.assertEqual(link_preview.cached_preview("https://example.com/a", now=now)["title"], "A")
        later = now + timedelta(days=31)
        self.assertIsNone(link_preview.cached_preview("https://example.com/a", now=later))
        link_preview.store_preview(
            "https://example.com/a",
            {"status": "error", "title": "", "description": "", "image_url": None},
            now=now,
        )
        self.assertIsNone(link_preview.cached_preview("https://example.com/a", now=now + timedelta(days=2)))


class PageContractTests(unittest.TestCase):
    def test_shortcuts_and_page_markers(self):
        self.assertEqual(normalize_shortcut("Left"), "left")
        self.assertEqual(normalize_shortcut("ArrowRight"), "right")
        self.assertEqual(normalize_shortcut("Up"), "up")
        self.assertEqual(normalize_shortcut("Down"), "down")
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        page = (root / "pages" / "11_family_media.py").read_text(encoding="utf-8")
        self.assertIn('shortcut="Left"', page)
        self.assertIn('shortcut="Right"', page)
        self.assertIn('shortcut="Up"', page)
        self.assertIn('shortcut="Down"', page)
        self.assertIn("youtube-nocookie", (root / "media_urls.py").read_text(encoding="utf-8"))
        self.assertIn("require_role", page)
        self.assertIn("render_sidebar", page)
        home = (root / "fTrees.py").read_text(encoding="utf-8")
        self.assertIn("LinkColumn", home)
        self.assertIn("display_url", home)
        form = (root / "pages" / "2_famMgmt.py").read_text(encoding="utf-8")
        self.assertNotIn("url if url else 'https://'", form)
        self.assertIn("render_member_link_editor", form)
        nav = (root / "nav.py").read_text(encoding="utf-8")
        self.assertIn("pages/11_family_media.py", nav)


if __name__ == "__main__":
    unittest.main()
