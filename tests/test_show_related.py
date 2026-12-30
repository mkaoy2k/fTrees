"""Show Related graph: merged parents, direction, filters, and conflicts."""
import importlib.util
import json
import unittest
from pathlib import Path

import db_utils as dbm
import related_links
from tests.db_harness import IsolatedSchema

ROOT = Path(__file__).resolve().parents[1]


def _load_page():
    spec = importlib.util.spec_from_file_location(
        "show_related", ROOT / "pages" / "7_show_related.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.UI_TEXTS = json.loads((ROOT / "L10N_US.json").read_text(encoding="utf-8"))
    return module


def _member(mid, name, family_id=1, sex="F", gen=2, dad=None, mom=None, born="1980-01-01"):
    dbm.insert_member({
        "id": mid,
        "name": name,
        "family_id": family_id,
        "sex": sex,
        "gen_order": gen,
        "born": born,
        "dad_id": dad,
        "mom_id": mom,
        "is_deceased": False,
    })


def _rel(member_id, partner_id, relation, join="2000-01-01"):
    return dbm.add_or_update_relation({
        "member_id": member_id,
        "partner_id": partner_id,
        "relation": relation,
        "join_date": join,
    }, update=False)


def _shown(data):
    return [
        (item["id"], item["name"], item["relation"], item.get("kind"), item.get("conflict"))
        for item in data["family_members"]
    ]


class DirectionRuleTests(unittest.TestCase):
    def test_birth_convention_labels_partner_as_parent(self):
        child = {"id": 10, "dad_id": None, "mom_id": None, "gen_order": None}
        parent = {"id": 1, "dad_id": None, "mom_id": None, "gen_order": None}
        role, source = related_links.related_role_from_row(
            child, parent, {"member_id": 10, "partner_id": 1, "relation": "parent"}
        )
        self.assertEqual(role, "parent")
        self.assertEqual(source, "birth")

    def test_adopted_child_form_inverts_child_side_code(self):
        child = {"id": 14, "gen_order": None}
        parent = {"id": 1, "gen_order": None}
        role, source = related_links.related_role_from_row(
            child,
            parent,
            {
                "member_id": 14,
                "partner_id": 1,
                "relation": "child adopted within the family",
            },
        )
        self.assertEqual(role, "parent adopted within the family")
        self.assertEqual(source, "case_form")

    def test_adopted_parent_form_reads_parent_side_code(self):
        child = {"id": 15, "gen_order": None}
        parent = {"id": 16, "gen_order": None}
        role, source = related_links.related_role_from_row(
            child,
            parent,
            {
                "member_id": 16,
                "partner_id": 15,
                "relation": "parent adopted from another family",
            },
        )
        self.assertEqual(role, "parent adopted from another family")
        self.assertEqual(source, "case_form")

    def test_legacy_and_case_codes_canonicalize(self):
        self.assertEqual(
            related_links.canonical_relation("Parent AI"),
            "parent adopted within the family",
        )
        self.assertEqual(related_links.canonical_relation("CHILD"), "child")

    def test_member_parent_ids_override_reversed_row(self):
        child = {"id": 17, "dad_id": 1, "mom_id": 2, "gen_order": 2}
        parent = {"id": 1, "gen_order": 1}
        role, source = related_links.related_role_from_row(
            child, parent, {"member_id": 1, "partner_id": 17, "relation": "parent"}
        )
        self.assertEqual(role, "parent")
        self.assertEqual(source, "members")

    def test_generation_overrides_nondefault_step_code(self):
        child = {"id": 60, "gen_order": 2}
        parent = {"id": 23, "gen_order": 1}
        role, source = related_links.related_role_from_row(
            child, parent, {"member_id": 60, "partner_id": 23, "relation": "parent step"}
        )
        self.assertEqual(role, "parent step")
        self.assertEqual(source, "generation")

    def test_empty_filter_keeps_unknown_codes(self):
        self.assertTrue(related_links.link_matches_filter("godparent", []))
        self.assertFalse(related_links.link_matches_filter("godparent", ["parent"]))
        self.assertTrue(related_links.link_matches_filter("child", ["parent"]))
        self.assertTrue(related_links.link_matches_filter("parent step", ["child step"]))


class ShowRelatedGraphTests(IsolatedSchema, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = _load_page()

    def setUp(self):
        IsolatedSchema.setUp(self)
        dbm.init_db()
        with dbm.get_db_connection() as conn:
            conn.execute("INSERT INTO families (id, name) VALUES (1, 'Chen')")
            conn.execute("INSERT INTO families (id, name) VALUES (2, 'Lin')")
            conn.commit()
        _member(1, "Wei Chen", sex="M", gen=1, born="1950-01-01")
        _member(2, "Mei Chen", sex="F", gen=1, born="1952-01-01")
        _member(3, "Hua Lin", family_id=2, sex="F", gen=1, born="1953-01-01")

    def tearDown(self):
        IsolatedSchema.tearDown(self)

    def test_members_only_parents_are_shown(self):
        _member(11, "Csv Kid", sex="M", dad=1, mom=2)
        data = self.page.get_relationship_data(11, [])
        ids = {item["id"] for item in data["family_members"]}
        self.assertEqual(ids, {1, 2})
        self.assertEqual({item["relation"] for item in data["family_members"]}, {"parent"})

    def test_missing_mother_relation_still_shows_mother_from_members(self):
        _member(12, "Half Rel Kid", dad=1, mom=2)
        _rel(12, 1, "parent")
        data = self.page.get_relationship_data(12, ["parent"])
        shown = {(item["id"], item["relation"]) for item in data["family_members"]}
        self.assertEqual(shown, {(1, "parent"), (2, "parent")})

    def test_relation_only_mother_is_shown_and_marked_when_members_disagree(self):
        _member(13, "Rel Only Mom", sex="M", dad=1, mom=None)
        _rel(13, 1, "parent")
        _rel(13, 2, "parent")
        data = self.page.get_relationship_data(13, [])
        by_id = {item["id"]: item for item in data["family_members"]}
        self.assertEqual(set(by_id), {1, 2})
        self.assertFalse(by_id[1]["conflict"])
        self.assertTrue(by_id[2]["conflict"])
        self.assertIn("extra_biological_parent", by_id[2]["conflict_reasons"])

    def test_adopted_parents_are_labeled_as_parents(self):
        _member(14, "Adopted Kid")
        _rel(14, 1, "child adopted within the family")
        _rel(14, 2, "child adopted within the family")
        hidden = self.page.get_relationship_data(14, ["parent"])
        self.assertEqual(hidden["family_members"], [])
        data = self.page.get_relationship_data(14, [])
        roles = {item["relation"] for item in data["family_members"]}
        self.assertEqual(roles, {"parent adopted within the family"})

    def test_adopted_parent_form_row_labels_adoptive_father(self):
        _member(15, "Adopt Parent Kid", sex="M")
        _member(16, "Adoptive Dad", sex="M", gen=1)
        _rel(16, 15, "parent adopted from another family")
        data = self.page.get_relationship_data(15, [])
        self.assertEqual(data["family_members"][0]["id"], 16)
        self.assertEqual(
            data["family_members"][0]["relation"],
            "parent adopted from another family",
        )

    def test_reversed_biological_rows_follow_parent_ids(self):
        _member(17, "Wrong Dir Kid", dad=1, mom=2)
        _rel(1, 17, "parent")
        _rel(2, 17, "parent")
        data = self.page.get_relationship_data(17, ["parent"])
        self.assertEqual(
            {(item["id"], item["relation"]) for item in data["family_members"]},
            {(1, "parent"), (2, "parent")},
        )

    def test_child_code_rows_follow_parent_ids(self):
        _member(18, "Child Code Kid", sex="M", dad=1, mom=2)
        _rel(18, 1, "child")
        _rel(18, 2, "CHILD")
        data = self.page.get_relationship_data(18, [])
        self.assertEqual(
            {(item["id"], item["relation"]) for item in data["family_members"]},
            {(1, "parent"), (2, "parent")},
        )

    def test_reverse_duplicate_rows_collapse_to_one_edge(self):
        _member(19, "Dup Kid", dad=1, mom=2)
        _rel(19, 1, "parent")
        _rel(1, 19, "child")
        _rel(19, 2, "parent")
        data = self.page.get_relationship_data(19, [])
        father_links = [item for item in data["family_members"] if item["id"] == 1]
        self.assertEqual(len(father_links), 1)
        graph = self.page.create_relationship_graph(data)
        father_edges = [
            edge for edge in graph.edges
            if {str(edge.get("from")), str(edge.get("to"))} == {"19", "1"}
        ]
        self.assertEqual(len(father_edges), 1)
        self.assertEqual(father_edges[0]["from"], "1")
        self.assertEqual(father_edges[0]["to"], "19")

    def test_distinct_adoptive_subtypes_to_the_same_person_are_both_kept(self):
        # One directed pair can store only one relation, so the second
        # adoptive subtype is stored on the reverse row.
        _member(27, "Two Adopt Kid")
        _rel(27, 1, "child adopted within the family")
        _rel(1, 27, "parent adopted from another family")
        data = self.page.get_relationship_data(27, [])
        roles = {
            item["relation"]
            for item in data["family_members"]
            if item["id"] == 1
        }
        self.assertEqual(
            roles,
            {
                "parent adopted within the family",
                "parent adopted from another family",
            },
        )

    def test_biological_and_adoptive_links_to_same_person_are_both_kept(self):
        # The relation writer keeps one row per directed pair, so the second
        # kind is stored on the reverse row. members.dad_id still records the
        # biological parent.
        _member(25, "Mixed Kid", dad=1, mom=2)
        _rel(1, 25, "parent adopted within the family")
        data = self.page.get_relationship_data(25, [])
        father = [item for item in data["family_members"] if item["id"] == 1]
        kinds = {item["kind"] for item in father}
        self.assertEqual(kinds, {"biological", "adoptive"})
        self.assertTrue(all(item["conflict"] for item in father))

    def test_legacy_adoptive_codes_appear_in_all_types_view(self):
        _member(24, "Legacy Adopt Kid")
        _rel(24, 1, "parent ai")
        _rel(24, 2, "parent ao")
        data = self.page.get_relationship_data(24, [])
        roles = {item["id"]: item["relation"] for item in data["family_members"]}
        self.assertEqual(roles[1], "parent adopted within the family")
        self.assertEqual(roles[2], "parent adopted from another family")

    def test_unknown_code_is_kept_when_filter_is_empty(self):
        _member(26, "Unknown Kid")
        _rel(26, 1, "godparent")
        data = self.page.get_relationship_data(26, [])
        self.assertEqual(data["family_members"][0]["relation"], "godparent")
        filtered = self.page.get_relationship_data(26, ["parent"])
        self.assertEqual(filtered["family_members"], [])

    def test_parent_filter_also_shows_children_from_both_tables(self):
        _member(10, "Complete Kid", dad=1, mom=2)
        _rel(10, 1, "parent")
        _rel(10, 2, "parent")
        _member(40, "Grandchild Members", sex="M", gen=3, mom=10)
        _member(41, "Grandchild Rels", gen=3)
        _rel(41, 10, "parent")
        data = self.page.get_relationship_data(10, ["parent"])
        shown = {(item["id"], item["relation"]) for item in data["family_members"]}
        self.assertEqual(
            shown,
            {(1, "parent"), (2, "parent"), (40, "child"), (41, "child")},
        )

    def test_spouse_does_not_infer_the_other_parent(self):
        _member(11, "Csv Kid", sex="M", dad=1, mom=None)
        _rel(1, 2, "spouse")
        data = self.page.get_relationship_data(11, [])
        ids = {item["id"] for item in data["family_members"]}
        self.assertEqual(ids, {1})

    def test_shared_parents_do_not_infer_siblings(self):
        _member(10, "Complete Kid", dad=1, mom=2)
        _member(11, "Csv Kid", sex="M", dad=1, mom=2)
        data = self.page.get_relationship_data(10, [])
        ids = {item["id"] for item in data["family_members"]}
        self.assertNotIn(11, ids)

    def test_one_hop_does_not_include_grandparents(self):
        _member(30, "Grandpa Chen", sex="M", gen=1, born="1920-01-01")
        with dbm.get_db_connection() as conn:
            conn.execute("UPDATE members SET dad_id = 30 WHERE id = 1")
            conn.commit()
        _member(10, "Complete Kid", dad=1, mom=2)
        data = self.page.get_relationship_data(10, [])
        ids = {item["id"] for item in data["family_members"]}
        self.assertEqual(ids, {1, 2})

    def test_step_default_and_cross_family_parent(self):
        _member(22, "Step Kid", sex="M", dad=1, mom=2)
        _member(23, "Step Dad", sex="M", gen=1)
        _rel(22, 23, "child step")
        _member(20, "Cross Fam Kid", sex="M", dad=1, mom=3)
        data = self.page.get_relationship_data(22, [])
        step = [item for item in data["family_members"] if item["id"] == 23][0]
        self.assertEqual(step["relation"], "parent step")
        cross = self.page.get_relationship_data(20, [])
        self.assertEqual({item["id"] for item in cross["family_members"]}, {1, 3})

    def test_graph_arrows_legend_and_three_generation_unchanged(self):
        _member(10, "Complete Kid", dad=1, mom=2)
        data = self.page.get_relationship_data(10, [])
        graph = self.page.create_relationship_graph(data)
        edges = {(edge["from"], edge["to"], edge.get("label")) for edge in graph.edges}
        self.assertIn(("1", "10", "Parent"), edges)
        self.assertIn(("2", "10", "Parent"), edges)
        html = graph.generate_html()
        self.assertNotIn("related-legend", html)
        legend = self.page.legend_markup(self.page.UI_TEXTS)
        self.assertIn("related-legend", legend)
        self.assertIn("Biological parent or child", legend)
        self.assertIn("compactRelated", html)
        spec = importlib.util.spec_from_file_location("show_3g", ROOT / "pages" / "6_show_3G.py")
        three = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(three)
        family = {
            "center": {"id": 10, "name": "Complete Kid", "sex": "F", "gen_order": 2},
            "parents": [{"id": 1, "name": "Wei Chen", "sex": "M", "gen_order": 1}],
            "children": [],
            "grandparents": [],
            "grandchildren": [],
        }
        three_graph = three.create_family_graph(family, height=8, width=10)
        three_edges = [(edge["from"], edge["to"]) for edge in three_graph.edges]
        self.assertEqual(three_edges, [("1", "10")])
        self.assertNotIn("related-legend", three_graph.generate_html())

    def test_page_defaults_to_all_types(self):
        source = (ROOT / "pages" / "7_show_related.py").read_text(encoding="utf-8")
        self.assertIn("default=[]", source)
        self.assertIn("related_all_types_help", source)
        self.assertIn("related_scope_caption", source)
        self.assertNotIn("default=dbm.Relation_Type['parent']", source)


class CatalogKeyTests(unittest.TestCase):
    def test_new_keys_exist_in_every_catalog(self):
        keys = (
            "related_scope_caption",
            "related_all_types_help",
            "related_legend_title",
            "related_conflict",
            "related_edge_parent_ai",
        )
        for name in (
            "L10N_US.json", "L10N_CN.json", "L10N_TW.json", "L10N_JP.json",
            "L10N_KR.json", "L10N_DE.json", "L10N_DK.json", "L10N_FR.json",
            "L10N_LT.json", "L10N_PL.json", "L10N_ES.json",
        ):
            data = json.loads((ROOT / name).read_text(encoding="utf-8"))
            for key in keys:
                self.assertTrue(data.get(key), f"{name} {key}")
        tw = json.loads((ROOT / "L10N_TW.json").read_text(encoding="utf-8"))
        self.assertIn("留空", tw["related_all_types_help"])
        self.assertIn("一層", tw["related_scope_caption"])
