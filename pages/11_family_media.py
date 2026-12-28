"""Family media grid.

Signed-in family members, family admins, and platform admins can open
this page. A family user sees one family. A platform admin picks a family.
Links for living members are included once someone is logged in.

Arrow keys move the highlight through ``st.button(shortcut=...)``. That
path was checked on Streamlit 1.66.1: Left, Right, Up, and Down trigger
the buttons, and they do not fire while a text field is focused. The
on-screen buttons do the same move.
"""
import streamlit as st

import context_utils as cu
import db_utils as dbm
import family_picker
import funcUtils as fu
import link_preview
from media_grid import clamp_cursor, focus_position, media_family_scope, move_cursor
from media_urls import classify_media_url, display_url, youtube_embed_url
from nav import render_sidebar, require_role

_ROLE_KEYS = {
    "focus": "media_role_focus",
    "sibling": "media_role_sibling",
    "spouse": "media_role_spouse",
    "cousin": "media_role_cousin",
    "parent": "media_role_parent",
    "child": "media_role_child",
    "relative": "media_role_relative",
}
_SOCIAL_ICON = {
    "facebook.com": "f",
    "instagram.com": "◎",
    "threads.net": "@",
    "x.com": "𝕏",
    "twitter.com": "𝕏",
    "linkedin.com": "in",
    "tiktok.com": "♪",
}


def _texts():
    return fu.session_texts()


def _host(url):
    from urllib.parse import urlparse
    return (urlparse(url).hostname or url).lower()


def _social_mark(url):
    host = _host(url)
    for suffix, mark in _SOCIAL_ICON.items():
        if host == suffix or host.endswith("." + suffix):
            return mark
    return "↗"


def _generation_label(generation, texts):
    if generation == 0:
        return texts.get("media_same_generation", "Same generation")
    return f"{texts.get('media_generation', 'Generation')} {generation:+d}"


def _when(cell):
    born = cell.get("born") or ""
    if cell.get("is_deceased"):
        died = cell.get("death_date") or ""
        return f"{born} – {died}".strip(" –")
    return str(born) if born else ""


def _render_kind(item):
    url = display_url(item.get("url"))
    if not url:
        return "none", None
    stored = item.get("media_type") or classify_media_url(url)
    if stored == "youtube" and youtube_embed_url(url):
        return "youtube", url
    if stored == "image":
        return "image", url
    if stored == "video":
        return "video", url
    if stored == "social":
        return "social", url
    if stored in {"website", "other"}:
        return "website", url
    kind = classify_media_url(url)
    if kind == "none":
        return "website", url
    return kind, url


def _selected_family(texts):
    role = st.session_state.get("user_state")
    own_family = (st.session_state.get("app_context") or {}).get("family_id")
    try:
        if role != dbm.User_State["p_admin"]:
            return media_family_scope(role, own_family)
    except PermissionError:
        st.error(texts.get("permission_error", "Need permission to access this page."))
        st.stop()
    families = family_picker.load_families()
    if not families:
        st.info(texts.get("family_picker_empty", "No families are available."))
        return None
    preferred = media_family_scope(role, own_family, own_family)
    return family_picker.render_family_select(
        texts.get("media_choose_family", "Choose a family"),
        key="media_family_choice",
        texts=texts,
        role=role,
        own_family_id=own_family,
        default_id=preferred,
        families=families,
    )


def _locked_family(family_id, texts):
    family = dbm.get_family(family_id) if family_id else None
    st.text_input(
        texts.get("family", "Family"),
        value=family_picker.family_label(family or {"id": family_id, "name": ""}, texts) if family_id else "",
        disabled=True,
        key="media_family_locked",
    )


def _search(family_id, texts):
    name = st.text_input(texts.get("name", "Name"), key="media_search_name")
    has_link = st.checkbox(texts.get("media_has_link", "Has links"), key="media_has_link")
    hits = dbm.search_members(
        name=name or "",
        family_id=family_id,
        has_link=has_link,
        limit=40,
    )
    if not hits:
        st.info(texts.get("media_grid_empty", "No relatives to show."))
        return None
    labels = [f"{row.get('name') or ''} ({row['id']})" for row in hits]
    if st.session_state.get("media_focus_choice") not in labels:
        st.session_state.media_focus_choice = labels[0]
    choice = st.selectbox(
        texts.get("media_focus", "Focus member"),
        labels,
        key="media_focus_choice",
    )
    return hits[labels.index(choice)]["id"]


def _move_buttons(rows, row_index, col_index, texts):
    left, right, up, down = st.columns(4)
    if left.button(texts.get("media_left", "Left"), shortcut="Left", key="media_left"):
        row_index, col_index = move_cursor(rows, row_index, col_index, 0, -1)
    if right.button(texts.get("media_right", "Right"), shortcut="Right", key="media_right"):
        row_index, col_index = move_cursor(rows, row_index, col_index, 0, 1)
    if up.button(texts.get("media_up", "Up"), shortcut="Up", key="media_up"):
        row_index, col_index = move_cursor(rows, row_index, col_index, -1, 0)
    if down.button(texts.get("media_down", "Down"), shortcut="Down", key="media_down"):
        row_index, col_index = move_cursor(rows, row_index, col_index, 1, 0)
    return row_index, col_index


def _draw_grid(rows, row_index, col_index, texts):
    st.markdown(
        """
        <style>
        div[class*="st-key-mediadim-"] button { opacity: 0.45; }
        </style>
        """,
        unsafe_allow_html=True,
    )
    clicked = None
    for r_index, row in enumerate(rows):
        st.caption(_generation_label(row["gen"], texts))
        cells = row["cells"]
        columns = st.columns(len(cells))
        for c_index, cell in enumerate(cells):
            selected = r_index == row_index and c_index == col_index
            key = f"{'mediadim' if not cell['has_link'] else 'mediacell'}-{cell['id']}"
            if columns[c_index].button(
                cell["name"] or str(cell["id"]),
                key=key,
                type="primary" if selected else "secondary",
                width="stretch",
                help=_when(cell) or None,
            ):
                clicked = (r_index, c_index)
    return clicked


def _render_item(cell, item, texts):
    kind, url = _render_kind(item)
    title = (item.get("title") or "").strip()
    if kind == "youtube":
        embed = youtube_embed_url(url)
        st.caption(texts.get(
            "media_youtube_note",
            "The video loads from YouTube after you click play.",
        ))
        play_key = (cell["id"], embed)
        if st.button(texts.get("media_play", "Click to play"), key=f"media_play_{cell['id']}"):
            st.session_state.media_play = play_key
        if st.session_state.get("media_play") == play_key and embed:
            st.iframe(embed, width="stretch", height=360)
        return
    if kind == "image":
        st.image(url, caption=title or cell["name"], width="stretch")
        return
    if kind == "video":
        st.video(url)
        return
    if kind == "social":
        st.subheader(f"{_social_mark(url)}  {title or _host(url)}")
        st.caption(texts.get("media_social", "Social profile"))
        st.link_button(texts.get("media_open", "Open"), url)
        return
    _render_website(cell, url, title, texts)


def _render_website(cell, url, title, texts):
    cached = link_preview.cached_preview(url)
    heading = title or (cached or {}).get("title") or _host(url)
    st.subheader(heading)
    description = (cached or {}).get("description") or ""
    if description:
        st.write(description)
    image = (cached or {}).get("image_url")
    if image and display_url(image):
        st.image(image, width="stretch")
    st.caption(texts.get("media_website", "Website"))
    st.link_button(texts.get("media_open", "Open"), url)
    if st.button(texts.get("media_preview", "Load preview"), key=f"media_preview_{cell['id']}"):
        with st.spinner(texts.get("media_preview", "Load preview")):
            result = link_preview.refresh_preview(url)
        if result and result.get("status") == "ok":
            st.rerun()
        st.warning(texts.get("media_preview_unavailable", "Preview unavailable."))


def _detail(cell, texts):
    st.subheader(cell["name"] or str(cell["id"]))
    role = texts.get(_ROLE_KEYS.get(cell.get("role"), "media_role_relative"), cell.get("role"))
    when = _when(cell)
    st.caption(" · ".join(part for part in (role, _generation_label(cell["gen"], texts), when) if part))
    links = [item for item in cell.get("media") or [] if display_url(item.get("url"))]
    if not links:
        st.info(texts.get("media_no_link", "No link"))
        return
    if len(links) == 1:
        item = links[0]
    else:
        labels = [item.get("title") or item.get("url") for item in links]
        choice = st.selectbox(texts.get("media_links", "Links"), labels, key=f"media_pick_{cell['id']}")
        item = links[labels.index(choice)]
    _render_item(cell, item, texts)


def main():
    """Search for a focus member and move through their relatives' links."""
    texts = _texts()
    st.header(texts.get("family_media", "Family Media"))
    st.caption(texts.get(
        "media_keys",
        "Arrow keys move one cell. Up and down stay on a blood relative when there is one.",
    ))
    role = st.session_state.get("user_state")
    if role == dbm.User_State["p_admin"]:
        family_id = _selected_family(texts)
    else:
        family_id = _selected_family(texts)
        if family_id:
            _locked_family(family_id, texts)
    if not family_id:
        if role != dbm.User_State["p_admin"]:
            st.error(texts.get("media_no_family", "Your account is not in a family."))
        return

    focus_id = _search(family_id, texts)
    if not focus_id:
        return
    depth = st.slider(
        texts.get("media_depth", "Generations above and below"),
        min_value=1,
        max_value=4,
        value=2,
        key="media_depth",
        help=texts.get(
            "media_depth_help",
            "1 shows one generation above and below the focus member. 4 shows four generations above and below.",
        ),
    )
    st.caption(texts.get(
        "media_depth_help",
        "1 shows one generation above and below the focus member. 4 shows four generations above and below.",
    ))
    links_only = st.toggle(
        texts.get("media_only_links", "Show only members with links"),
        key="media_only_links",
    )
    grid = dbm.load_media_grid(
        int(focus_id),
        int(family_id),
        up=int(depth),
        down=int(depth),
        links_only=bool(links_only),
    )
    rows = (grid or {}).get("rows") or []
    if not rows:
        st.info(texts.get("media_grid_empty", "No relatives to show."))
        return
    view_key = (focus_id, bool(links_only), int(depth))
    if st.session_state.get("media_view_key") != view_key:
        st.session_state.media_view_key = view_key
        st.session_state.media_cursor = focus_position(rows, focus_id)
    row_index, col_index = clamp_cursor(rows, *(st.session_state.get("media_cursor") or (0, 0)))
    grid_col, detail_col = st.columns([3, 2], vertical_alignment="top")
    with grid_col:
        row_index, col_index = _move_buttons(rows, row_index, col_index, texts)
        clicked = _draw_grid(rows, row_index, col_index, texts)
    if clicked:
        st.session_state.media_cursor = clicked
        st.rerun()
    st.session_state.media_cursor = (row_index, col_index)
    with detail_col:
        _detail(rows[row_index]["cells"][col_index], texts)


cu.init_session_state()
cu.apply_ui_preferences()
require_role(
    dbm.User_State["p_admin"],
    dbm.User_State["f_admin"],
    dbm.User_State["f_member"],
)
render_sidebar()
main()
