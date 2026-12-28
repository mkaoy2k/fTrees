"""Human-readable family and member pickers for admin pages.

Family Media already labels a family as ``Name (id)``. These helpers keep
that label, role scoping, and the empty-database fallback in one place so
admin pages can drop raw numeric ``family_id`` boxes.
"""
from db_connection import User_State, parse_family_id

ALL_FAMILIES = 0


def _text(texts, key, fallback):
    if not isinstance(texts, dict):
        return fallback
    value = texts.get(key)
    return value if isinstance(value, str) and value else fallback


def family_label(family, texts=None):
    """Return ``Family Name (id)``, matching the Family Media selector."""
    family = family if isinstance(family, dict) else {}
    family_id = family.get("id")
    name = str(family.get("name") or "").strip() or _text(texts, "family", "Family")
    return f"{name} ({family_id})"


def all_families_label(texts=None):
    """Localized label for the All families / family_id 0 choice."""
    return _text(texts, "all_families", "All families")


def none_family_label(texts=None):
    """Localized label for an optional family field left unset."""
    return _text(texts, "none", "None")


def _as_family_id(value):
    if value in (None, ""):
        return None
    try:
        return parse_family_id(value)
    except (TypeError, ValueError):
        return None


def scoped_families(role, own_family_id, families):
    """Families this role may pick.

    A platform admin sees every family. A family admin or family member
    sees only the family stored at login. Unknown roles see none. When the
    database has no matching row, a family-scoped role still gets a stub
    for their own family id so the page can render a fallback label.
    """
    rows = []
    for row in families or []:
        if not isinstance(row, dict):
            continue
        family_id = _as_family_id(row.get("id"))
        if family_id is None or family_id <= 0:
            continue
        item = dict(row)
        item["id"] = family_id
        rows.append(item)
    if role == User_State["p_admin"]:
        return rows
    if role in (User_State["f_admin"], User_State["f_member"]):
        own = _as_family_id(own_family_id)
        if own is None or own <= 0:
            return []
        matched = [row for row in rows if row["id"] == own]
        if matched:
            return matched
        return [{"id": own, "name": ""}]
    return []


def load_families(get_families=None):
    """Load family rows, or an empty list when the database has none or fails."""
    loader = get_families
    if loader is None:
        try:
            import db_utils as dbm
            loader = dbm.get_families
        except Exception:
            return []
    try:
        rows = loader() or []
    except Exception:
        return []
    return [row for row in rows if isinstance(row, dict)]


def family_picker_choices(
    families,
    texts=None,
    *,
    include_all=False,
    allow_none=False,
):
    """Selectbox choices as ``{id, label}`` dicts.

    ``include_all`` prepends All families with id ``0``. ``allow_none``
    prepends None with id ``0`` for optional fields such as original family.
    """
    choices = []
    if include_all:
        choices.append({"id": ALL_FAMILIES, "label": all_families_label(texts)})
    elif allow_none:
        choices.append({"id": ALL_FAMILIES, "label": none_family_label(texts)})
    seen = set()
    for family in families or []:
        family_id = _as_family_id((family or {}).get("id") if isinstance(family, dict) else None)
        if family_id is None or family_id <= 0 or family_id in seen:
            continue
        seen.add(family_id)
        choices.append({"id": family_id, "label": family_label(family, texts)})
    return choices


def choice_id_for_label(label, choices):
    """Family id for a picker label, or None when the label is unknown."""
    for item in choices or []:
        if item.get("label") == label:
            return item.get("id")
    return None


def preferred_choice_label(choices, default_id=None, *, include_all=False):
    """Label to preselect: the requested id, All families, or the first row."""
    if not choices:
        return None
    wanted = _as_family_id(default_id)
    if wanted is None and include_all:
        wanted = ALL_FAMILIES
    for item in choices:
        if item.get("id") == wanted:
            return item.get("label")
    return choices[0].get("label")


def member_label(member):
    """Return ``Member Name (id)`` for a searchable member picker."""
    member = member if isinstance(member, dict) else {}
    member_id = member.get("id")
    name = str(member.get("name") or "").strip() or str(member_id or "")
    return f"{name} ({member_id})"


def member_matches_query(member, query):
    """True when name, alias, or id contains the query, ignoring case."""
    needle = str(query or "").strip().lower()
    if not needle:
        return True
    if not isinstance(member, dict):
        return False
    haystacks = (
        str(member.get("name") or ""),
        str(member.get("alias") or ""),
        str(member.get("id") or ""),
    )
    return any(needle in value.lower() for value in haystacks)


def filter_members(members, query=""):
    """Members whose name, alias, or id matches ``query``."""
    return [
        row for row in (members or [])
        if isinstance(row, dict) and member_matches_query(row, query)
    ]


def member_picker_choices(members, query=""):
    """Labels, ids, and rows for a member selectbox after a name filter."""
    rows = filter_members(members, query)
    labels = [member_label(row) for row in rows]
    ids = [row.get("id") for row in rows]
    return labels, ids, rows


def load_family_members(family_id, query="", *, search_members=None, limit=80):
    """Members of one family, optionally filtered by name. Empty on failure."""
    family = _as_family_id(family_id)
    if family is None or family <= 0:
        return []
    search = search_members
    if search is None:
        try:
            import db_utils as dbm
            search = dbm.search_members
        except Exception:
            return []
    try:
        rows = search(name=str(query or ""), family_id=family, limit=limit) or []
    except Exception:
        return []
    return filter_members(rows, query)


def render_family_select(
    label,
    *,
    key,
    texts=None,
    role=None,
    own_family_id=None,
    include_all=False,
    allow_none=False,
    default_id=None,
    disabled=False,
    families=None,
):
    """Render a family selectbox and return the chosen family id.

    Returns ``0`` for All families / None, a positive family id, or ``None``
    when no family can be chosen.
    """
    import streamlit as st

    rows = families if families is not None else load_families()
    scoped = scoped_families(role, own_family_id, rows)
    choices = family_picker_choices(
        scoped,
        texts,
        include_all=include_all,
        allow_none=allow_none,
    )
    if not choices:
        st.info(_text(texts, "family_picker_empty", "No families are available."))
        return ALL_FAMILIES if include_all or allow_none else None
    labels = [item["label"] for item in choices]
    if st.session_state.get(key) not in labels:
        preferred = preferred_choice_label(
            choices,
            default_id if default_id is not None else own_family_id,
            include_all=include_all,
        )
        st.session_state[key] = preferred or labels[0]
    choice = st.selectbox(label, labels, key=key, disabled=disabled)
    selected = choice_id_for_label(choice, choices)
    return selected
