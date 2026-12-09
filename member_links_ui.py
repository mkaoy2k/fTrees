"""Link editor used by the member update form.

Family admins edit links for their own family. Platform admins edit any
member. The primary link is also the legacy ``members.url`` value.
"""
import streamlit as st

import db_utils as dbm
from media_grid import can_manage_member_links
from media_urls import MEDIA_TYPES, InvalidMemberURL, display_url, normalize_member_url


def clean_member_url(url):
    """Normalized link, or None when the field is blank. Raises when invalid."""
    return normalize_member_url(url)


def render_member_link_editor(member, texts):
    """Add, remove, and reorder links for a member the caller may edit."""
    if not member:
        return
    role = st.session_state.get("user_state")
    own_family = (st.session_state.get("app_context") or {}).get("family_id")
    if not can_manage_member_links(role, own_family, member.get("family_id")):
        st.warning(texts.get("media_other_family", "That member is in another family."))
        return
    member_id = member["id"]
    st.subheader(texts.get("media_links", "Links"))
    st.caption(texts.get(
        "media_primary_help",
        "The first link is the primary link and is stored on the member as well.",
    ))
    rows = dbm.list_member_media(member_id)
    if not rows:
        st.info(texts.get("media_no_link", "No link"))
    for row in rows:
        label, up, down, remove = st.columns([6, 1, 1, 2])
        title = row.get("title") or row.get("media_type") or ""
        label.write(f"{title} — {row.get('url')}")
        if up.button(texts.get("media_up", "Up"), key=f"media_up_{row['id']}"):
            dbm.move_member_media(row["id"], -1)
            st.rerun()
        if down.button(texts.get("media_down", "Down"), key=f"media_down_{row['id']}"):
            dbm.move_member_media(row["id"], 1)
            st.rerun()
        if remove.button(texts.get("media_remove_link", "Remove link"), key=f"media_del_{row['id']}"):
            dbm.delete_member_media(row["id"])
            st.rerun()

    with st.form(f"add_member_link_{member_id}"):
        url = st.text_input(texts.get("url", "URL"), placeholder="https://")
        title = st.text_input(texts.get("media_link_title", "Link title"))
        types = [texts.get("media_auto", "Auto")] + [
            texts.get(f"media_type_{kind}", kind) for kind in MEDIA_TYPES
        ]
        chosen = st.selectbox(texts.get("media_link_type", "Link type"), types)
        submitted = st.form_submit_button(texts.get("media_add_link", "Add link"))
    if not submitted:
        return
    try:
        kind = None
        if chosen != texts.get("media_auto", "Auto"):
            for code in MEDIA_TYPES:
                if chosen == texts.get(f"media_type_{code}", code):
                    kind = code
                    break
        dbm.add_member_media(member_id, url, title=title, media_type=kind)
        st.success(texts.get("added", "Added"))
        st.rerun()
    except InvalidMemberURL:
        st.error(texts.get(
            "media_invalid_url",
            "Enter a full http or https address, or leave the field blank.",
        ))
    except ValueError:
        st.error(texts.get("media_duplicate", "That link is already saved for this member."))


def stored_url_text(url) -> str:
    """Value to show in the primary-link field. Placeholders are blank."""
    return display_url(url) or ""
