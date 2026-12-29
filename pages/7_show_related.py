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

import streamlit as st
import pyvis.network as net
import logging
from typing import Dict, List, Any
import db_utils as dbm
import context_utils as cu
import family_picker
import funcUtils as fu
from graph_layout import spread_nodes_across_iframe
from graph_text import center_popup, generation_level, related_popup, relation_popup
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
        if relations is None or len(relations) == 0:
            # Default to all relations
            relations = list(dbm.Relation_Type.values())
        # Get the center member
        center = dbm.get_member(member_id)
        if not center:
            texts = UI_TEXTS if isinstance(UI_TEXTS, dict) else {}
            st.error(
                f"❌ {texts.get('member', 'Member')} {texts.get('not_found', 'Not Found')}: {member_id}"
            )
            return {}
            
        # Get all relationships where this member is either member_id or partner_id
        relationships = dbm.get_relations_by_id(member_id)
        
        # Process relationships to get family member information
        family_members = []
        for rel in relationships:
            # Determine if the current member is member_id or partner_id
            if rel['member_id'] == member_id:
                partner_id = rel['partner_id']
                relation_type = rel['relation']
            else:
                partner_id = rel['member_id']
                # Reverse the relation for display (e.g., "spouse" remains the same, but "parent" becomes "child")
                relation_type = get_inverse_relation(rel['relation'])
            
            # Check if this relation matches the filter
            # The filter is bidirectional: if user selects "child", we should show relations where
            # the computed relation_type is "child" OR the inverse of relation_type is "child" (i.e., "parent")
            inverse_relation = get_inverse_relation(relation_type)
            if relation_type not in relations and inverse_relation not in relations:
                continue

            # Get partner details
            partner = dbm.get_member(partner_id)
            if partner:
                family_members.append({
                    'id': partner_id,
                    'name': partner.get('name', 'Unknown'),
                    'gen_order': partner.get('gen_order'),
                    'relation': relation_type,
                    'relation_id': rel.get('id', ''),  # Add relation_id from the relations table
                    'join_date': rel.get('join_date', ''),
                    'end_date': rel.get('end_date', '')
                })
        
        # Also query the members table for direct parent-child relationships
        # when "child" relation type is selected
        child_relation_types = [dbm.Relation_Type['child'], 'child']
        if any(rel in relations for rel in child_relation_types):
            children = dbm.get_children(member_id)
            for child in children:
                # Check if this child is already in family_members (from relations table)
                # If not, add them with the child's birth date as join_date
                child_id = child['id']
                already_exists = any(fm['id'] == child_id for fm in family_members)
                
                if not already_exists:
                    # Determine if the center member is father or mother
                    if child.get('dad_id') == member_id:
                        # Center is father, relation is child
                        relation_type = dbm.Relation_Type['child']
                    elif child.get('mom_id') == member_id:
                        # Center is mother, relation is child
                        relation_type = dbm.Relation_Type['child']
                    else:
                        continue
                    
                    # Use child's birth date as the join_date (relation start date)
                    join_date = child.get('born', '')
                    
                    family_members.append({
                        'id': child_id,
                        'name': child.get('name', 'Unknown'),
                        'gen_order': child.get('gen_order'),
                        'relation': relation_type,
                        'relation_id': '',  # No relation_id since this is from members table
                        'join_date': join_date,
                        'end_date': ''
                    })
        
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
    relation = relation_map.get(relation_type, relation_type)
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
        height="600px",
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
            "enabled": true,
            "scaleFactor": 0.8
          }
        },
        "color": {
          "inherit": true
        },
        "smooth": {
          "type": "cubicBezier",
          "forceDirection": "vertical",
          "roundness": 0.4
        },
        "font": {
          "size": 12,
          "align": "center",
          "color": "#708090"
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
    
    # Add family member nodes and edges
    for family_member in family_members:
        family_member_id = str(family_member['id'])
        family_member_name = family_member['name']
        relation_type = family_member['relation']
        display_relation = family_picker.relation_display_label(
            relation_type,
            texts,
        )
        
        # Create family member node
        family_member_label = f"{family_member_id}: {family_member_name}"
        fallback = center_level + relation_row_offset(relation_type)
        graph.add_node(
            family_member_id,
            label=family_member_label,
            title=related_popup(family_member_name, display_relation, texts),
            level=generation_level(family_member, fallback),
            color={
                'background': '#f0f8ff',  # Light blue background
                'border': '#4682b4'      # Steel blue border
            },
            shape='box',
            size=20,
            border_width=2
        )
        
        # Add edge with relation type
        graph.add_edge(
            center_id,
            family_member_id,
            label=display_relation,
            title=relation_popup(display_relation, texts),
            color='#a9a9a9'
        )
    
    return spread_nodes_across_iframe(graph)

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
        default=dbm.Relation_Type['parent'],
        help=f"{UI_TEXTS['select']} {UI_TEXTS['multiple']} {UI_TEXTS['relation_type']}",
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
            st.iframe(graph_html, width="stretch", height=600, alt="Relationship graph")
            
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