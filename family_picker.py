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


def any_member_label(texts=None):
    """Localized label for an optional member field left unset."""
    return _text(texts, "any_member", "Any member")


def known_relation_types(relation_map=None):
    """Canonical relation strings already used in code and the database.

    Values come first (what case forms and relation updates store), then
    any keys that differ, so older rows written as ``child ai`` still match.
    """
    mapping = relation_map
    if mapping is None:
        try:
            from db_connection import Relation_Type
            mapping = Relation_Type
        except Exception:
            mapping = {}
    ordered = []
    seen = set()
    items = []
    if isinstance(mapping, dict):
        items.extend(mapping.values())
        items.extend(mapping.keys())
    for item in items:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            ordered.append(text)
    return ordered


def relation_type_choices(
    texts=None,
    *,
    include_all=False,
    include_other=True,
    relation_map=None,
    current=None,
):
    """Selectbox labels for a relation-type dropdown.

    ``include_all`` prepends a blank-search choice. ``include_other``
    appends Other so a stored free-text value can still be entered.
    ``current`` is kept in the list when it is not already known.
    """
    choices = []
    if include_all:
        choices.append(_text(texts, "any_relation_type", "Any relation type"))
    choices.extend(known_relation_types(relation_map))
    current_text = str(current or "").strip()
    if current_text and current_text not in choices:
        choices.append(current_text)
    if include_other:
        other = _text(texts, "relation_type_other", "Other")
        if other not in choices:
            choices.append(other)
    return choices


def resolve_relation_type(choice, other_text="", texts=None, *, include_all=False):
    """Stored relation string for a dropdown choice, or ``""`` for Any."""
    selected = str(choice or "").strip()
    if include_all and selected == _text(texts, "any_relation_type", "Any relation type"):
        return ""
    if selected == _text(texts, "relation_type_other", "Other"):
        return str(other_text or "").strip()
    return selected


# Stored DB strings (canonical values and legacy keys) to catalog keys.
# Display uses the catalog; writes keep the original stored string.
_RELATION_LABEL_KEYS = {
    "child": "relation_label_child",
    "child ai": "relation_label_child_ai",
    "child adopted within the family": "relation_label_child_ai",
    "child ao": "relation_label_child_ao",
    "child adopted from another family": "relation_label_child_ao",
    "child step": "relation_label_child_step",
    "parent": "relation_label_parent",
    "parent ai": "relation_label_parent_ai",
    "parent adopted within the family": "relation_label_parent_ai",
    "parent ao": "relation_label_parent_ao",
    "parent adopted from another family": "relation_label_parent_ao",
    "parent step": "relation_label_parent_step",
    "sibling": "relation_label_sibling",
    "spouse": "relation_label_spouse",
    "spouse cu": "relation_label_spouse_cu",
    "spouse civil union": "relation_label_spouse_cu",
    "spouse divorced": "relation_label_spouse_divorced",
    "spouse dp": "relation_label_spouse_dp",
    "spouse domestic partnership": "relation_label_spouse_dp",
    "spouse separated": "relation_label_spouse_separated",
    "other": "relation_label_other",
}


def relation_display_label(value, texts=None):
    """Localized label for a stored relation type. Unknown values stay raw."""
    raw = "" if value is None else str(value).strip()
    if not raw:
        return raw
    key = _RELATION_LABEL_KEYS.get(raw) or _RELATION_LABEL_KEYS.get(raw.lower())
    if not key:
        return raw
    return _text(texts, key, raw)


def member_search_heading(texts=None, family=None):
    """Heading for member search. Omits a zero family id; names a chosen family."""
    search = _text(texts, "search", "Search")
    family_word = _text(texts, "family", "Family")
    member_word = _text(texts, "member", "Member")
    family = family if isinstance(family, dict) else {}
    try:
        family_id = int(family.get("id") or 0)
    except (TypeError, ValueError):
        family_id = 0
    name = str(family.get("name") or "").strip()
    if family_id > 0 and name:
        return f"{search} {family_word} {name} {member_word}"
    if family_id > 0:
        return f"{search} {family_word} ({_text(texts, 'id', 'ID')}: {family_id}) {member_word}"
    return f"{search} {family_word} {member_word}"


def ensure_member_row(rows, member_id, *, get_member=None):
    """Keep ``member_id`` in the picker even when the name filter hides it."""
    wanted = _as_family_id(member_id)
    current = [row for row in (rows or []) if isinstance(row, dict)]
    if wanted is None or wanted <= 0:
        return current
    if any(_as_family_id(row.get("id")) == wanted for row in current):
        return current
    loader = get_member
    if loader is None:
        try:
            import db_utils as dbm
            loader = dbm.get_member
        except Exception:
            return current
    try:
        member = loader(wanted)
    except Exception:
        return current
    if isinstance(member, dict) and _as_family_id(member.get("id")) == wanted:
        return [member] + current
    return current


def render_member_select(
    label,
    *,
    key,
    family_id,
    query="",
    texts=None,
    allow_none=False,
    default_id=None,
    disabled=False,
    search_members=None,
    get_member=None,
    limit=80,
):
    """Render a searchable member selectbox and return the chosen member id.

    Returns a positive member id, ``0`` for Any member, or ``None`` when
    no member can be chosen. The list is filtered by name and capped so a
    large family stays usable.
    """
    import streamlit as st

    rows = load_family_members(
        family_id,
        query,
        search_members=search_members,
        limit=limit,
    )
    rows = ensure_member_row(rows, default_id, get_member=get_member)
    if limit and len(rows) >= limit and not str(query or "").strip():
        st.caption(_text(
            texts,
            "member_picker_limit",
            "Type a name to narrow this list. Only the first matches are shown.",
        ))
    # Rows are already name-filtered; keep a default member even when the
    # current query would hide that person.
    labels, ids, _picked = member_picker_choices(rows, "")
    if allow_none:
        labels = [any_member_label(texts)] + labels
        ids = [ALL_FAMILIES] + ids
    if not labels:
        st.info(_text(
            texts,
            "three_gen_no_members",
            "No members match that name in this family.",
        ))
        return ALL_FAMILIES if allow_none else None
    if st.session_state.get(key) not in labels:
        preferred = None
        wanted = _as_family_id(default_id)
        if wanted is not None:
            for member_id, member_label_text in zip(ids, labels):
                if member_id == wanted:
                    preferred = member_label_text
                    break
        st.session_state[key] = preferred or labels[0]
    choice = st.selectbox(label, labels, key=key, disabled=disabled)
    try:
        return ids[labels.index(choice)]
    except ValueError:
        return ids[0] if ids else None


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
