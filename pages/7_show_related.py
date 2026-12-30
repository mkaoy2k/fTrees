"""
This script displays a relationship tree centered around a given 
member ID via streamlit.
It shows :
- the center member (id and name from dbm.db_tables['members'] table), 
- their related family members (id and name from dbm.db_tables['members'] table), 
- and corresponding relation types (on the label of edges) 
- draw a graph visualization using pyvis.
"""

import sys
from pathlib import Path

# Add parent directory to path for imports
parent_dir = str(Path(__file__).parent.parent)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

import json
import streamlit as st
import pyvis.network as net
import logging
from typing import Dict, List, Any
import db_utils as dbm
import context_utils as cu
import family_picker
import funcUtils as fu
import related_links
from graph_layout import spread_nodes_across_iframe
from graph_text import center_popup, generation_level, html_text, related_popup, relation_popup
from nav import render_sidebar, require_role

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def get_relationship_data(member_id: int, relations: List[str]) -> Dict[str, Any]:
    """
    Retrieve relationship data for a given member ID.
    
    Args:
        member_id: The ID of the center member
        relations: List of relations to be displayed
        
    Returns:
        Dict containing:
            - center: The center member
            - relationships: List of relationships where the member is involved
            - family_members: List of family members with their relationship info
    """
    try:
        # Empty selection means every type, including unknown stored codes.
        if relations is None:
            relations = []
        # Get the center member
        center = dbm.get_member(member_id)
        if not center:
            texts = UI_TEXTS if isinstance(UI_TEXTS, dict) else {}
            st.error(
                f"❌ {texts.get('member', 'Member')} {texts.get('not_found', 'Not Found')}: {member_id}"
            )
            return {}

        relationships = dbm.get_relations_by_id(member_id) or []
        children = dbm.get_children(member_id) or []
        members_by_id = {int(center["id"]): center}
        wanted_ids = set()
        for parent_id in (center.get("dad_id"), center.get("mom_id")):
            if parent_id:
                wanted_ids.add(int(parent_id))
        for child in children:
            if child and child.get("id"):
                members_by_id[int(child["id"])] = child
        for rel in relationships:
            for key in ("member_id", "partner_id"):
                other_id = rel.get(key)
                if other_id and int(other_id) != int(member_id):
                    wanted_ids.add(int(other_id))
        for other_id in wanted_ids:
            if other_id not in members_by_id:
                partner = dbm.get_member(other_id)
                if partner:
                    members_by_id[other_id] = partner

        # A parent-side view needs the child's other parents only when this
        # member is not already named in that child's dad_id or mom_id.
        child_relations = {}
        child_ids = {int(child["id"]) for child in children if child and child.get("id")}
        for rel in relationships:
            if related_links.relation_kind(rel.get("relation")) != "biological":
                continue
            member_ref = rel.get("member_id")
            partner_ref = rel.get("partner_id")
            if member_ref == int(member_id):
                other_id = partner_ref
            elif partner_ref == int(member_id):
                other_id = member_ref
            else:
                continue
            try:
                other_id = int(other_id)
            except (TypeError, ValueError):
                continue
            partner = members_by_id.get(other_id)
            if not partner:
                continue
            role, _source = related_links.related_role_from_row(center, partner, rel)
            if (
                related_links.relation_kind(role) == "biological"
                and related_links.canonical_relation(role).startswith("child")
            ):
                child_ids.add(other_id)
        for child_id in child_ids:
            if child_id == int(member_id):
                continue
            child = members_by_id.get(child_id)
            if not child:
                child = dbm.get_member(child_id)
                if child:
                    members_by_id[child_id] = child
            if not child:
                continue
            recorded = set()
            for slot in (child.get("dad_id"), child.get("mom_id")):
                try:
                    slot_id = int(slot) if slot not in (None, "", 0, "0") else None
                except (TypeError, ValueError):
                    slot_id = None
                if slot_id:
                    recorded.add(slot_id)
            if int(member_id) in recorded:
                continue
            child_relations[child_id] = dbm.get_relations_by_id(child_id) or []

        family_members = related_links.collect_related_links(
            center,
            relationships,
            members_by_id,
            children,
            relations,
            child_relations=child_relations,
        )
        return {
            'center': center,
            'relationships': relationships,
            'family_members': family_members
        }
        
    except Exception as e:
        fu.show_user_error("❌ Error retrieving relationship data", e)
        logger.exception(f"Error in {fu.get_function_name()}")
        return {}

def get_inverse_relation(relation_type: str) -> str:
    """
    Get the inverse of a relationship type.
    
    Args:
        relation_type: The original relation type (e.g., 'parent', 'spouse')
        
    Returns:
        The inverse relation type (e.g., 'child' for 'parent', 'spouse' for 'spouse')
    """
    # Build a comprehensive mapping for all relation types
    relation_map = {
        # Short forms
        'parent': dbm.Relation_Type['child'],
        'child': dbm.Relation_Type['parent'],
        # Full forms from dbm.Relation_Type
        dbm.Relation_Type['parent']: dbm.Relation_Type['child'],
        dbm.Relation_Type['child']: dbm.Relation_Type['parent'],
        dbm.Relation_Type['parent ai']: dbm.Relation_Type['child ai'],
        dbm.Relation_Type['child ai']: dbm.Relation_Type['parent ai'],
        dbm.Relation_Type['parent ao']: dbm.Relation_Type['child ao'],
        dbm.Relation_Type['child ao']: dbm.Relation_Type['parent ao'],
        dbm.Relation_Type['parent step']: dbm.Relation_Type['child step'],
        dbm.Relation_Type['child step']: dbm.Relation_Type['parent step'],
        # Spouse relations (self-inverse)
        dbm.Relation_Type['spouse']: dbm.Relation_Type['spouse'],
        dbm.Relation_Type['spouse cu']: dbm.Relation_Type['spouse cu'],
        dbm.Relation_Type['spouse divorced']: dbm.Relation_Type['spouse divorced'],
        dbm.Relation_Type['spouse dp']: dbm.Relation_Type['spouse dp'],
        dbm.Relation_Type['spouse separated']: dbm.Relation_Type['spouse separated'],
        # Sibling (self-inverse)
        dbm.Relation_Type['sibling']: dbm.Relation_Type['sibling'],
        # Other (self-inverse)
        dbm.Relation_Type['other']: dbm.Relation_Type['other'],
    }
    relation = relation_map.get(relation_type, related_links.inverse_relation(relation_type))
    return relation

def relation_row_offset(relation_type: str) -> int:
    """Relative row when a person has no stored generation."""
    text = str(relation_type or "").lower()
    if text.startswith("parent"):
        return -1
    if text.startswith("child"):
        return 1
    return 0

def create_relationship_graph(relationship_data: Dict[str, Any]) -> net.Network:
    """
    Create a Pyvis network of the relationships.

    Each generation is one horizontal row, top to bottom, using the same
    hierarchical layout as the three-generation graph. Physics is off so a
    person stays on that row. The shared layout script then spreads those
    rows across the iframe, and scales the view down when labels would overlap.
    """
    # Create a new network
    graph = net.Network(
        height="100%",
        width="100%",
        bgcolor='white',
        font_color='black',
        directed=True,
        notebook=False
    )

    # Same top-down rows as the three-generation graph. Edge labels stay gray.
    graph.set_options("""
    {
      "layout": {
        "hierarchical": {
          "enabled": true,
          "direction": "UD",
          "sortMethod": "directed",
          "levelSeparation": 150,
          "nodeSpacing": 180,
          "treeSpacing": 200,
          "shakeTowards": "roots"
        }
      },
      "physics": {
        "enabled": false
      },
      "nodes": {
        "borderWidth": 2,
        "borderWidthSelected": 3,
        "font": {
          "size": 14,
          "face": "Arial",
          "color": "black"
        }
      },
      "edges": {
        "arrows": {
          "to": {
            "enabled": false,
            "scaleFactor": 0.8
          }
        },
        "color": {
          "inherit": false
        },
        "smooth": {
          "type": "cubicBezier",
          "forceDirection": "vertical",
          "roundness": 0.4
        },
        "font": {
          "size": 14,
          "align": "horizontal",
          "color": "#1f2933",
          "background": "rgba(255,255,255,0.92)",
          "strokeWidth": 0
        }
      }
    }
    """)
    
    center = relationship_data.get('center', {})
    family_members = relationship_data.get('family_members', [])
    center_level = generation_level(center, 0)
    texts = globals().get("UI_TEXTS") or {}
    
    # Add center node
    center_id = str(center.get('id', 'unknown'))
    center_name = center.get('name', 'Unknown')
    center_label = f"{center_id}: {center_name}"
    
    graph.add_node(
        center_id,
        label=center_label,
        title=center_popup(center_name, texts),
        level=center_level,
        color={
            'background': '#ffffe0',  # Light yellow for center
            'border': '#ffd700'       # Gold border
        },
        shape='ellipse',
        size=25,
        border_width=3,
        font={'size': 16, 'bold': True}
    )
    
    # Add family member nodes and edges. One node per person; one edge per link.
    drawn_nodes = {center_id}
    for family_member in family_members:
        family_member_id = str(family_member['id'])
        family_member_name = family_member['name']
        relation_type = family_member['relation']
        display_relation = _edge_label(relation_type, texts)
        if family_member.get("conflict"):
            conflict_label = texts.get("related_conflict", "Conflict")
            display_relation = f"{display_relation} · {conflict_label}"

        family_member_label = f"{family_member_id}: {family_member_name}"
        # Rows follow the normalized role. A stored generation is per family
        # and can put a parent beside or below the child.
        fallback = center_level + relation_row_offset(relation_type)
        node_color = {
            'background': '#f0f8ff',
            'border': '#4682b4',
        }
        if family_member.get("conflict"):
            node_color = {
                'background': '#fdecea',
                'border': '#c0392b',
            }
        if family_member_id not in drawn_nodes:
            graph.add_node(
                family_member_id,
                label=family_member_label,
                title=related_popup(family_member_name, display_relation, texts),
                level=fallback,
                color=node_color,
                shape='box',
                size=20,
                border_width=3 if family_member.get("conflict") else 2,
            )
            drawn_nodes.add(family_member_id)

        edge_from, edge_to, arrows = _edge_ends(
            center_id, family_member_id, relation_type
        )
        graph.add_edge(
            edge_from,
            edge_to,
            label=display_relation,
            title=relation_popup(display_relation, texts),
            color=_edge_color(family_member),
            dashes=_edge_dashes(family_member),
            arrows=arrows,
            width=3 if family_member.get("conflict") else 1.5,
            smooth=False if not related_links.is_parent_child(relation_type) else {
                "type": "cubicBezier",
                "forceDirection": "vertical",
                "roundness": 0.4,
            },
            font={
                "size": 14,
                "color": "#1f2933",
                "background": "rgba(255,255,255,0.92)",
                "strokeWidth": 0,
                "align": "horizontal",
                "vadjust": _edge_label_shift(family_member),
            },
        )

    graph = spread_nodes_across_iframe(graph)
    return _with_related_layout(graph, center_id)


def _edge_label(relation_type, texts):
    """Short graph label. Full catalog labels stay on the details list."""
    kind_role = related_links.canonical_relation(relation_type)
    short_keys = {
        "parent": "related_edge_parent",
        "child": "related_edge_child",
        "parent adopted within the family": "related_edge_parent_ai",
        "child adopted within the family": "related_edge_child_ai",
        "parent adopted from another family": "related_edge_parent_ao",
        "child adopted from another family": "related_edge_child_ao",
        "parent step": "related_edge_parent_step",
        "child step": "related_edge_child_step",
        "sibling": "relation_label_sibling",
        "spouse": "relation_label_spouse",
        "spouse civil union": "relation_label_spouse_cu",
        "spouse divorced": "relation_label_spouse_divorced",
        "spouse domestic partnership": "relation_label_spouse_dp",
        "spouse separated": "relation_label_spouse_separated",
        "other": "relation_label_other",
    }
    key = short_keys.get(kind_role)
    if key and isinstance(texts, dict) and texts.get(key):
        return texts[key]
    return family_picker.relation_display_label(relation_type, texts)


def _edge_ends(center_id, related_id, relation_type):
    """Parent-child arrows run from parent to child. Spouse and sibling have none."""
    canonical = related_links.canonical_relation(relation_type)
    if related_links.is_parent_child(canonical):
        if canonical.startswith("parent"):
            return related_id, center_id, "to"
        return center_id, related_id, "to"
    return center_id, related_id, ""


def _edge_dashes(family_member):
    kind = family_member.get("kind") or related_links.relation_kind(family_member.get("relation"))
    if kind == "adoptive":
        return True
    if kind == "step":
        return [2, 8]
    return False


def _edge_color(family_member):
    if family_member.get("conflict"):
        return "#c0392b"
    kind = family_member.get("kind") or related_links.relation_kind(family_member.get("relation"))
    return {
        "biological": "#2f4f4f",
        "adoptive": "#1f6feb",
        "step": "#8a5a00",
        "spouse": "#6b7280",
        "sibling": "#6b7280",
    }.get(kind, "#708090")


def _edge_label_shift(family_member):
    """Nudge labels off the line so nearby edges stay readable."""
    if family_member.get("conflict"):
        return -22
    kind = family_member.get("kind") or related_links.relation_kind(family_member.get("relation"))
    return {
        "biological": -16,
        "adoptive": 10,
        "step": 22,
        "spouse": -20,
        "sibling": -20,
    }.get(kind, 0)


def legend_markup(texts):
    """Legend shown under the graph, outside the iframe, so it is not clipped."""
    texts = texts if isinstance(texts, dict) else {}
    items = [
        (texts.get("related_legend_biological", "Biological parent or child"), "#2f4f4f", "solid"),
        (texts.get("related_legend_adoptive", "Adoptive parent or child"), "#1f6feb", "dashed"),
        (texts.get("related_legend_step", "Step-parent or stepchild"), "#8a5a00", "dotted"),
        (texts.get("related_legend_spouse", "Spouse or sibling, no arrow"), "#6b7280", "solid"),
        (texts.get("related_legend_conflict", "Conflict between member parents and relations"), "#c0392b", "solid"),
    ]
    rows = []
    for label, color, style in items:
        rows.append(
            "<div style='display:flex;align-items:center;gap:8px;margin:2px 0;'>"
            f"<span style='display:inline-block;width:36px;border-top:3px {style} {color};'></span>"
            f"<span>{html_text(label)}</span></div>"
        )
    title = texts.get("related_legend_title", "Legend")
    return (
        "<div id='related-legend' style='font:14px Arial,sans-serif;padding:8px 12px;"
        "border:1px solid #ddd;background:#fff;color:#222;margin-top:8px;'>"
        f"<strong>{html_text(title)}</strong>{''.join(rows)}</div>"
    )


def _with_related_layout(graph, center_id):
    """Keep the shared row layout, then pack the center row so labels stay apart.

    The shared helper stretches every generation across the iframe. On this
    page that puts the chosen member at the edge when several parents sit
    above a spouse and a sibling, and the edge labels cross. This script
    runs after that helper and places the chosen member under the middle of
    the other rows, with same-generation people beside them.

    The graph then fills the iframe. Pyvis draws a 600px card inside the
    700px frame, and the card padding makes the canvas shorter than the
    card, so a fit against the card height clips the top row and leaves a
    blank band under the graph. The fit uses the canvas itself and keeps
    the same margin on every side.
    """
    center_json = json_for_script(center_id)
    script = f"""
<script>
(function () {{
  var centerId = {center_json};
  var fillStyle = document.createElement("style");
  fillStyle.textContent = [
    "html,body{{height:100%;margin:0;padding:0;overflow:hidden;background:#fff;}}",
    ".card{{height:100%;margin:0;border:none;box-shadow:none;}}",
    "#mynetwork{{height:100% !important;width:100% !important;padding:0 !important;border:none !important;float:none !important;}}"
  ].join("");
  document.head.appendChild(fillStyle);
  function fillFrame() {{
    var frame = document.getElementById("mynetwork");
    if (!frame || typeof network === "undefined" || !network) return false;
    var width = window.innerWidth || document.documentElement.clientWidth;
    var height = window.innerHeight || document.documentElement.clientHeight;
    if (width < 40 || height < 40) return false;
    frame.style.width = width + "px";
    frame.style.height = height + "px";
    if (network.setSize) network.setSize(width + "px", height + "px");
    if (network.redraw) network.redraw();
    return true;
  }}
  function compactRelated() {{
    if (typeof network === "undefined" || typeof nodes === "undefined" || !network || !nodes) {{
      return false;
    }}
    var list = nodes.get();
    if (!list.length) return false;
    var positions = network.getPositions();
    if (!positions[centerId]) return false;
    var byLevel = {{}};
    list.forEach(function (node) {{
      var level = (node.level === undefined || node.level === null || node.level === "") ? 0 : Number(node.level);
      if (!byLevel[level]) byLevel[level] = [];
      byLevel[level].push(String(node.id));
    }});
    var levels = Object.keys(byLevel).map(Number).sort(function (a, b) {{ return a - b; }});
    var centerLevel = 0;
    list.forEach(function (node) {{
      if (String(node.id) === centerId) {{
        centerLevel = (node.level === undefined || node.level === null || node.level === "") ? 0 : Number(node.level);
      }}
    }});
    var gapX = 280;
    var gapSame = 420;
    var gapY = 280;
    var parents = [];
    var childNodes = [];
    var peers = [];
    list.forEach(function (node) {{
      var id = String(node.id);
      if (id === centerId) return;
      var level = (node.level === undefined || node.level === null || node.level === "") ? 0 : Number(node.level);
      if (level < centerLevel) parents.push(id);
      else if (level > centerLevel) childNodes.push(id);
      else peers.push(id);
    }});
    function byCurrentX(a, b) {{
      var ax = positions[a] ? positions[a].x : 0;
      var bx = positions[b] ? positions[b].x : 0;
      if (ax !== bx) return ax - bx;
      return a < b ? -1 : (a > b ? 1 : 0);
    }}
    parents.sort(byCurrentX);
    childNodes.sort(byCurrentX);
    peers.sort(byCurrentX);
    function placeRow(ids, y) {{
      var start = -((ids.length - 1) * gapX) / 2;
      ids.forEach(function (id, i) {{
        network.moveNode(id, start + (i * gapX), y);
      }});
    }}
    placeRow(parents, -gapY);
    network.moveNode(centerId, 0, 0);
    var childY = gapY;
    if (peers.length <= 2) {{
      peers.forEach(function (id, i) {{
        var side = (i % 2 === 0) ? -1 : 1;
        network.moveNode(id, side * gapSame, 0);
      }});
    }} else {{
      // A straight edge to an outer peer would run through an inner peer
      // on the center row, so three or more peers sit on their own row.
      // Leave the center column open so a child edge does not cross a peer.
      var leftCount = Math.ceil(peers.length / 2);
      peers.forEach(function (id, i) {{
        var x = i < leftCount ? (i - leftCount) * gapX : (i - leftCount + 1) * gapX;
        network.moveNode(id, x, gapY);
      }});
      childY = gapY * 2;
    }}
    placeRow(childNodes, childY);
    fillFrame();
    var frame = document.getElementById("mynetwork");
    var canvas = frame ? frame.querySelector("canvas") : null;
    var xs = [];
    var ys = [];
    nodes.get().forEach(function (node) {{
      var box = network.getBoundingBox(node.id);
      if (!box) return;
      xs.push(box.left, box.right);
      ys.push(box.top, box.bottom);
    }});
    if (frame && xs.length && ys.length) {{
      var minX = Math.min.apply(null, xs);
      var maxX = Math.max.apply(null, xs);
      var minY = Math.min.apply(null, ys);
      var maxY = Math.max.apply(null, ys);
      // Node boxes omit the edge labels and arrows that sit just outside them.
      var labelPad = 28;
      minX -= labelPad;
      maxX += labelPad;
      minY -= labelPad;
      maxY += labelPad;
      var spanX = Math.max(maxX - minX, 1);
      var spanY = Math.max(maxY - minY, 1);
      var viewW = canvas && canvas.clientWidth > 40 ? canvas.clientWidth : frame.clientWidth;
      var viewH = canvas && canvas.clientHeight > 40 ? canvas.clientHeight : frame.clientHeight;
      var margin = 36;
      var scale = Math.min((viewW - margin * 2) / spanX, (viewH - margin * 2) / spanY, 1.6);
      if (!(scale > 0)) scale = 1;
      network.moveTo({{
        position: {{x: (minX + maxX) / 2, y: (minY + maxY) / 2}},
        scale: scale,
        animation: false
      }});
    }}
    return true;
  }}
  function scheduleCompact() {{
    setTimeout(compactRelated, 80);
    setTimeout(compactRelated, 400);
    setTimeout(compactRelated, 900);
    setTimeout(compactRelated, 1600);
    setTimeout(compactRelated, 2800);
    setTimeout(compactRelated, 3800);
  }}
  scheduleCompact();
  window.addEventListener("resize", scheduleCompact);
}})();
</script>
"""
    original = graph.generate_html

    def generate_html(*args, **kwargs):
        html = original(*args, **kwargs)
        marker = "</body>"
        if marker not in html:
            return html + script
        return html.replace(marker, script + marker, 1)

    graph.generate_html = generate_html
    return graph


def json_for_script(value):
    return json.dumps(str(value))

def main():
    """
    Main function to render the Streamlit app.
    """
    global UI_TEXTS
    
    st.set_page_config(
        page_title="Member Relationship Visualization",
        page_icon="👨‍👩‍👧‍👦",
        layout="wide"
    )
    render_sidebar()

    # Main page --- from here
    st.header(f"{UI_TEXTS['family']} {UI_TEXTS['member']} {UI_TEXTS['relation']} {UI_TEXTS['visualization']}")
    st.caption(UI_TEXTS.get(
        "related_view_help",
        "Choose a family and a member, then show the relationship graph for that person.",
    ))
    st.caption(UI_TEXTS.get(
        "related_scope_caption",
        "This graph shows one hop only: people directly linked to the chosen member. "
        "Leave the relation types empty to show every type. "
        "Choosing Parent also shows children, and choosing Child also shows parents, "
        "for biological, adoptive, and step links. Spouse and sibling filters work the same way.",
    ))

    role = st.session_state.get("user_state")
    own_family = (st.session_state.get("app_context") or {}).get("family_id")
    url_member_id = 0
    try:
        url_member_id = int(st.query_params.get("id", 0) or 0)
    except (TypeError, ValueError):
        url_member_id = 0
    url_member = dbm.get_member(url_member_id) if url_member_id > 0 else None
    default_family = (url_member or {}).get("family_id") or own_family

    if role == dbm.User_State["p_admin"]:
        family_id = family_picker.render_family_select(
            UI_TEXTS.get("media_choose_family", "Choose a family"),
            key="related_family",
            texts=UI_TEXTS,
            role=role,
            own_family_id=own_family,
            default_id=default_family,
        )
    else:
        family_id = family_picker.render_family_select(
            UI_TEXTS.get("family", "Family"),
            key="related_family_locked",
            texts=UI_TEXTS,
            role=role,
            own_family_id=own_family,
            default_id=own_family,
            disabled=True,
        )
    if not family_id:
        st.info(UI_TEXTS.get("family_picker_empty", "No families are available."))
        return

    name_query = st.text_input(
        UI_TEXTS.get("three_gen_search_name", "Search members by name"),
        key="related_name_query",
    )
    member_id = family_picker.render_member_select(
        UI_TEXTS.get("three_gen_pick_member", "Choose a member"),
        key="related_member_choice",
        family_id=family_id,
        query=name_query,
        texts=UI_TEXTS,
        default_id=url_member_id if url_member_id > 0 else None,
    )
    relations = st.multiselect(
        f"{UI_TEXTS['select']} {UI_TEXTS['relation_type']}",
        dbm.Relation_Type.values(),
        default=[],
        help=UI_TEXTS.get(
            "related_all_types_help",
            "Leave this empty to show every relation type, including unknown codes.",
        ),
        placeholder=UI_TEXTS.get("related_all_types_placeholder", "All types"),
        key="related_relation_types",
        format_func=lambda value: family_picker.relation_display_label(value, UI_TEXTS),
    )

    if st.button(
        UI_TEXTS.get("show_relation_graph", "Show relationship graph"),
        type="primary",
    ):
        if not member_id:
            st.warning(UI_TEXTS.get(
                "related_pick_member",
                "Choose a member before showing the relationship graph.",
            ))
            return
        with st.spinner(f"{UI_TEXTS['search']} {UI_TEXTS['relation']} {UI_TEXTS['in_progress']}..."):
            # Get relationship data
            relationship_data = get_relationship_data(member_id, relations)
            
            if not relationship_data:
                st.warning(f"⚠️ {fu.get_function_name()} {UI_TEXTS['relation']} {UI_TEXTS['not_found']}: {member_id}")
                return
                
            # Display the member name as a header
            st.subheader(f"{UI_TEXTS['member']} {UI_TEXTS['name']}: {relationship_data['center'].get('name', 'Unknown')}")
            
            # Display the graph
            graph = create_relationship_graph(relationship_data)
            graph_html = graph.generate_html()
            # st.iframe always shows a scrollbar when the graph is taller than the frame.
            st.iframe(graph_html, width="stretch", height=700, alt="Relationship graph")
            st.markdown(legend_markup(UI_TEXTS), unsafe_allow_html=True)
            
            # Create a container for relationship details below the graph
            with st.container():
                st.subheader(f"{UI_TEXTS['relation']} {UI_TEXTS['details']}")
                if not relationship_data['family_members']:
                    st.info(f"{UI_TEXTS['relation']} {UI_TEXTS['not_found']}")
                else:
                    # Create columns for better organization of partner details
                    cols = st.columns(2)  # 2 columns for partner details
                    
                    for i, partner in enumerate(relationship_data['family_members']):
                        # Alternate between columns for better use of space
                        with cols[i % 2]:
                            with st.expander(f"{partner['name']} (ID: {partner['id']})"):
                                relation_id = partner.get("relation_id")
                                if family_picker.is_missing_display_value(relation_id):
                                    relation_id = UI_TEXTS.get("not_provided", "Not provided")
                                st.markdown(
                                    f"**{UI_TEXTS.get('relation_id', 'Relation ID')}:** {relation_id}"
                                )
                                st.markdown(
                                    f"**{UI_TEXTS['relation']}:** "
                                    f"{family_picker.relation_display_label(partner['relation'], UI_TEXTS)}"
                                )
                                if partner.get("conflict"):
                                    st.markdown(
                                        f"**{UI_TEXTS.get('related_conflict', 'Conflict')}:** "
                                        f"{UI_TEXTS.get('related_conflict_detail', 'Member parent fields and relation rows disagree.')}"
                                    )
                                if partner.get('join_date'):
                                    st.markdown(
                                        f"**{UI_TEXTS.get('relation_since', 'Since')}:** {partner['join_date']}"
                                    )
                                if partner.get('end_date'):
                                    st.markdown(
                                        f"**{UI_TEXTS.get('relation_ended', 'Ended')}:** {partner['end_date']}"
                                    )
                            st.markdown("---")

# Streamlit runs this file as __main__. Importing it for tests does not draw the page.
if __name__ == "__main__":
    if 'app_context' not in st.session_state:
        cu.init_session_state()
    cu.apply_ui_preferences()

    UI_TEXTS = fu.session_texts()

    if not st.session_state.get('authenticated', False):
        st.switch_page("fTrees.py")
    else:
        require_role(
            dbm.User_State['p_admin'],
            dbm.User_State['f_admin'],
            dbm.User_State['f_member'],
        )
        if 'app_context' not in st.session_state:
            st.session_state.app_context = cu.init_context()
        main()