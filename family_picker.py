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


def _relation_map(relation_map=None):
    mapping = relation_map
    if mapping is None:
        try:
            from db_connection import Relation_Type
            mapping = Relation_Type
        except Exception:
            mapping = {}
    return mapping if isinstance(mapping, dict) else {}


def known_relation_types(relation_map=None):
    """Canonical relation strings already used in code and the database.

    Values come first (what case forms and relation updates store), then
    any keys that differ, so older rows written as ``child ai`` still match.
    """
    mapping = _relation_map(relation_map)
    ordered = []
    seen = set()
    items = []
    items.extend(mapping.values())
    items.extend(mapping.keys())
    for item in items:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            ordered.append(text)
    return ordered


def canonical_relation_types(relation_map=None):
    """Stored relation values written by current add and update forms."""
    mapping = _relation_map(relation_map)
    ordered = []
    seen = set()
    for item in mapping.values():
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            ordered.append(text)
    return ordered


def _choice_label_marker(value, texts=None):
    label = relation_display_label(value, texts)
    return label.casefold() if label else str(value or "")


def relation_type_choices(
    texts=None,
    *,
    include_all=False,
    include_other=True,
    relation_map=None,
    current=None,
    canonical_only=False,
):
    """Selectbox values for a relation-type dropdown.

    Each localized label is offered once. ``canonical_only`` keeps the
    stored values that current forms write. Search lists the same unique
    labels; matching still covers legacy raw keys. ``include_all``
    prepends a blank-search choice. ``include_other`` appends Other so a
    stored free-text value can still be entered. ``current`` is kept, and
    replaces a same-label canonical value so an older stored key is not
    rewritten just by opening the form.
    """
    choices = []
    any_label = _text(texts, "any_relation_type", "Any relation type")
    other = _text(texts, "relation_type_other", "Other")
    if include_all:
        choices.append(any_label)
    source = (
        canonical_relation_types(relation_map)
        if canonical_only
        else known_relation_types(relation_map)
    )
    seen_labels = set()
    for item in source:
        marker = _choice_label_marker(item, texts)
        if marker in seen_labels:
            continue
        seen_labels.add(marker)
        choices.append(item)
    current_text = str(current or "").strip()
    if current_text and current_text not in choices:
        current_marker = _choice_label_marker(current_text, texts)
        replaced = False
        for index, choice in enumerate(choices):
            if choice in {any_label, other}:
                continue
            if _choice_label_marker(choice, texts) == current_marker:
                choices[index] = current_text
                replaced = True
                break
        if not replaced:
            choices.append(current_text)
    if include_other:
        if other not in choices:
            choices.append(other)
    return choices


def relation_search_values(value, relation_map=None):
    """Stored strings that share one relation label, canonical first.

    Search can show a single label and still match rows written with
    either the canonical value or a legacy raw key.
    """
    raw = "" if value is None else str(value).strip()
    if not raw:
        return []
    mapping = _relation_map(relation_map)
    label_key = _RELATION_LABEL_KEYS.get(raw) or _RELATION_LABEL_KEYS.get(raw.lower())
    aliases = []
    seen = set()

    def _add(item):
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            aliases.append(text)

    if label_key:
        for stored, key in mapping.items():
            stored_text = str(stored or "").strip()
            value_text = str(key or "").strip()
            stored_label = (
                _RELATION_LABEL_KEYS.get(value_text)
                or _RELATION_LABEL_KEYS.get(value_text.lower())
            )
            key_label = (
                _RELATION_LABEL_KEYS.get(stored_text)
                or _RELATION_LABEL_KEYS.get(stored_text.lower())
            )
            if stored_label == label_key or key_label == label_key:
                _add(value_text)
                _add(stored_text)
        for stored, key in _RELATION_LABEL_KEYS.items():
            if key == label_key:
                _add(stored)
    _add(raw)
    if raw in aliases:
        aliases.remove(raw)
        aliases.insert(0, raw)
    return aliases


def search_relations_by_type(relation_type, fetch, relation_map=None):
    """Fetch relation rows for a type, including legacy stored aliases."""
    rows = []
    seen = set()
    loader = fetch if callable(fetch) else None
    if loader is None:
        return rows
    for alias in relation_search_values(relation_type, relation_map):
        try:
            found = loader(alias) or []
        except Exception:
            found = []
        for row in found:
            if not isinstance(row, dict):
                continue
            row_id = row.get("id")
            marker = row_id if row_id is not None else id(row)
            if marker in seen:
                continue
            seen.add(marker)
            rows.append(row)
    return rows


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


def relation_choice_label(value, texts=None):
    """Dropdown label for a relation choice, including the free-text Other row."""
    raw = "" if value is None else str(value)
    other = _text(texts, "relation_type_other", "Other")
    if raw == other:
        return _text(texts, "relation_type_other_value", "Other relation type")
    return relation_display_label(raw, texts)


_MISSING_MARKERS = {"", "none", "nat", "nan", "<na>", "null"}

# Member-table and CSV columns whose on-screen headers can be localized
# without renaming the stored field or the file column.
_COLUMN_LABEL_PARTS = {
    "id": ("id",),
    "name": ("name",),
    "family_id": ("family", "id"),
    "alias": ("alias",),
    "email": ("email",),
    "url": ("url",),
    "born": ("born",),
    "born_date_precision": ("born", "date_precision"),
    "death_date": ("died",),
    "is_deceased": ("deceased",),
    "death_date_precision": ("died", "date_precision"),
    "sex": ("sex",),
    "gen_order": ("gen_order",),
    "dad_id": ("dad", "id"),
    "mom_id": ("mom", "id"),
    "created_at": ("created_at",),
    "updated_at": ("updated_at",),
    "background": ("background",),
    "member_id": ("member", "id"),
    "partner_id": ("partner", "id"),
    "relation": ("relation_type",),
    "original_family_id": ("original", "family", "id"),
    "original_name": ("original", "name"),
    "join_date": ("start_date",),
    "join_date_precision": ("start_date", "date_precision"),
    "end_date": ("end_date",),
    "end_date_precision": ("end_date", "date_precision"),
    "dad_name": ("dad", "name"),
    "mom_name": ("mom", "name"),
    # Birthday export and personal-edition / mirrors CSV headers.
    "gender": ("sex",),
    "birthday": ("birthday",),
    "dad": ("dad",),
    "mom": ("mom",),
    "died": ("died",),
    "aka": ("alias",),
    "order": ("gen_order",),
    "spouse": ("spouse",),
    "married": ("marriage",),
    "married_date_precision": ("marriage", "date_precision"),
    "href": ("url",),
    "status": ("status",),
    # Users-table CSV export headers.
    "is_active": ("active",),
    "l10n": ("language",),
    "is_admin": ("admin",),
}

# Case-insensitive lookup; stored column names stay unchanged.
_COLUMN_LABEL_LOOKUP = {
    key.casefold(): parts for key, parts in _COLUMN_LABEL_PARTS.items()
}


def is_missing_display_value(value):
    """True when a table cell has no stored value to show."""
    if value is None:
        return True
    try:
        if value != value:  # NaN
            return True
    except Exception:
        pass
    text = str(value).strip()
    return text.casefold() in _MISSING_MARKERS


def shown_missing_value(value, texts=None, *, blank=False):
    """Localized placeholder for a missing cell, or the original value."""
    if not is_missing_display_value(value):
        return value
    if blank:
        return ""
    return _text(texts, "not_provided", "Not provided")


def _precision_display_label(value, texts=None):
    """Localized date-precision label for a stored precision code."""
    if is_missing_display_value(value):
        return _text(texts, "not_provided", "Not provided")
    code = str(value).strip()
    return _text(texts, f"precision_{code}", code)


def sex_display_label(value, texts=None):
    """Localized gender label for a stored M/F/O code."""
    if is_missing_display_value(value):
        return _text(texts, "not_provided", "Not provided")
    raw = str(value).strip().upper()
    key = {"M": "sex_male", "F": "sex_female", "O": "sex_other"}.get(raw)
    if not key:
        return value
    fallback = {"M": "Male", "F": "Female", "O": "Other"}[raw]
    return _text(texts, key, fallback)


def column_display_label(column, texts=None):
    """On-screen header for a stored column name. Unknown names stay raw."""
    name = "" if column is None else str(column)
    parts = _COLUMN_LABEL_LOOKUP.get(name.strip().casefold())
    if not parts:
        return name
    labels = []
    fallbacks = {
        "id": "ID",
        "name": "Name",
        "family": "Family",
        "alias": "Alias",
        "email": "Email",
        "url": "Website",
        "born": "Birth Date",
        "date_precision": "precision",
        "died": "Death Date",
        "deceased": "Deceased",
        "sex": "Gender",
        "birthday": "Birthday",
        "gen_order": "Generation",
        "dad": "Father",
        "mom": "Mother",
        "created_at": "Created At",
        "updated_at": "Updated At",
        "background": "Background",
        "member": "Member",
        "partner": "Partner",
        "relation_type": "Relation Type",
        "original": "Original",
        "start_date": "Start Date",
        "end_date": "End Date",
        "spouse": "Spouse",
        "marriage": "Marriage",
        "status": "Status",
        "active": "Active",
        "language": "Language",
        "admin": "Admin",
    }
    for key in parts:
        labels.append(_text(texts, key, fallbacks.get(key, key)))
    return " ".join(labels)


def display_column_config(columns, texts=None):
    """``column_config`` labels keyed by the original column names."""
    config = {}
    for column in list(columns) if columns is not None else []:
        name = str(column)
        config[name] = column_display_label(name, texts)
    return config


def member_search_display_frame(frame, texts=None):
    """Copy of member-search rows with localized missing values and gender."""
    display = frame.copy()
    missing = _text(texts, "not_provided", "Not provided")
    for column in display.columns:
        if column == "sex":
            display[column] = display[column].map(
                lambda value: sex_display_label(value, texts)
            )
            continue
        if column in {"born_date_precision", "death_date_precision"}:
            display[column] = display[column].map(
                lambda value: _precision_display_label(value, texts)
            )
            continue
        display[column] = display[column].map(
            lambda value: shown_missing_value(value, texts)
        )
    if "url" in display.columns:
        display["url"] = display["url"].map(
            lambda value: "" if value == missing else value
        )
    return display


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
