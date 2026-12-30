"""Read-time relationship links for the Show Related graph.

Writers disagree about whether a stored ``relation`` describes the partner
or the member. This module normalizes direction when the graph is read.
It does not write members or relations.

Direction rules, applied in order for parent-child kinds:

1. ``members.dad_id`` / ``mom_id`` win when they name one of the two people
   as the other's parent.
2. Otherwise, if both people share the same ``family_id`` and both have a
   positive ``gen_order`` whose values differ, the lower generation is the
   parent. ``gen_order`` is per family, so it is ignored across families.
3. Otherwise the writer convention is used:
   - Biological ``parent`` / ``child`` follow the birth form: the stored
     code is the partner's role.
   - Adoptive and step codes follow the default case-form convention: the
     stored code is the member's role. The adopted-child form stores a
     child-side code with the child as ``member_id``. The adopted-parent
     form stores a parent-side code with the parent as ``member_id``.
     The default step-child option stores ``child step`` with the child as
     ``member_id``. The default step-parent option stores ``parent step``
     with the parent as ``member_id``.

Limits:

- The non-default step-form options store the opposite convention
  (``parent step`` on the step-child form, ``child step`` on the
  step-parent form). Those rows are corrected when parent ids or
  generations decide the direction. If both are missing, the default
  convention is applied and the label can be inverted.
- A manually added or imported row is treated with the same fallback.
  Birth-style biological rows are read as partner-role. Adoptive and step
  rows are read as member-role. A manual row that used the other
  convention is corrected only when parent ids or generations decide.
- Spouse, sibling, other, and unknown codes are not inverted. Unknown
  codes stay visible in the all-types view.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# Canonical stored values written by current forms, plus legacy short keys.
_CANONICAL = {
    "child": "child",
    "parent": "parent",
    "child ai": "child adopted within the family",
    "child adopted within the family": "child adopted within the family",
    "parent ai": "parent adopted within the family",
    "parent adopted within the family": "parent adopted within the family",
    "child ao": "child adopted from another family",
    "child adopted from another family": "child adopted from another family",
    "parent ao": "parent adopted from another family",
    "parent adopted from another family": "parent adopted from another family",
    "child step": "child step",
    "parent step": "parent step",
    "sibling": "sibling",
    "spouse": "spouse",
    "spouse cu": "spouse civil union",
    "spouse civil union": "spouse civil union",
    "spouse divorced": "spouse divorced",
    "spouse dp": "spouse domestic partnership",
    "spouse domestic partnership": "spouse domestic partnership",
    "spouse separated": "spouse separated",
    "other": "other",
}

_INVERSE = {
    "child": "parent",
    "parent": "child",
    "child adopted within the family": "parent adopted within the family",
    "parent adopted within the family": "child adopted within the family",
    "child adopted from another family": "parent adopted from another family",
    "parent adopted from another family": "child adopted from another family",
    "child step": "parent step",
    "parent step": "child step",
    "sibling": "sibling",
    "spouse": "spouse",
    "spouse civil union": "spouse civil union",
    "spouse divorced": "spouse divorced",
    "spouse domestic partnership": "spouse domestic partnership",
    "spouse separated": "spouse separated",
    "other": "other",
}

_PARENT_CHILD = {
    "parent",
    "child",
    "parent adopted within the family",
    "child adopted within the family",
    "parent adopted from another family",
    "child adopted from another family",
    "parent step",
    "child step",
}

_KIND = {
    "parent": "biological",
    "child": "biological",
    "parent adopted within the family": "adoptive",
    "child adopted within the family": "adoptive",
    "parent adopted from another family": "adoptive",
    "child adopted from another family": "adoptive",
    "parent step": "step",
    "child step": "step",
    "sibling": "sibling",
    "spouse": "spouse",
    "spouse civil union": "spouse",
    "spouse divorced": "spouse",
    "spouse domestic partnership": "spouse",
    "spouse separated": "spouse",
    "other": "other",
}

_MEMBER_ROLE_CODES = {
    "child adopted within the family",
    "parent adopted within the family",
    "child adopted from another family",
    "parent adopted from another family",
    "child step",
    "parent step",
}


def canonical_relation(value: Any) -> str:
    """Return the canonical stored code, or the stripped original if unknown."""
    raw = "" if value is None else str(value).strip()
    if not raw:
        return ""
    return _CANONICAL.get(raw.lower(), raw)


def inverse_relation(value: Any) -> str:
    """Inverse role for a known code. Unknown codes stay unchanged."""
    canonical = canonical_relation(value)
    return _INVERSE.get(canonical, canonical)


def relation_kind(value: Any) -> str:
    """biological, adoptive, step, spouse, sibling, other, or unknown."""
    canonical = canonical_relation(value)
    return _KIND.get(canonical, "unknown")


def is_parent_child(value: Any) -> bool:
    return canonical_relation(value) in _PARENT_CHILD


def _positive_gen(member: Optional[Dict[str, Any]]) -> Optional[int]:
    if not isinstance(member, dict):
        return None
    raw = member.get("gen_order")
    if raw is None or str(raw).strip() == "":
        return None
    try:
        level = int(raw)
    except (TypeError, ValueError):
        return None
    return level if level > 0 else None


def _parent_ids(member: Optional[Dict[str, Any]]) -> Tuple[Optional[int], Optional[int]]:
    if not isinstance(member, dict):
        return None, None
    dad = member.get("dad_id")
    mom = member.get("mom_id")
    try:
        dad_id = int(dad) if dad not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        dad_id = None
    try:
        mom_id = int(mom) if mom not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        mom_id = None
    return dad_id, mom_id


def _members_parent_of(child: Dict[str, Any], parent_id: int) -> bool:
    dad_id, mom_id = _parent_ids(child)
    return parent_id in (dad_id, mom_id)


def _family_id(member: Optional[Dict[str, Any]]) -> Optional[int]:
    if not isinstance(member, dict):
        return None
    raw = member.get("family_id")
    try:
        family_id = int(raw)
    except (TypeError, ValueError):
        return None
    return family_id if family_id > 0 else None


def _same_family(left: Dict[str, Any], right: Dict[str, Any]) -> bool:
    left_id = _family_id(left)
    right_id = _family_id(right)
    return left_id is not None and left_id == right_id


# Stored sex values written by the forms: M/F, English words, the localized
# catalog labels, and the first letter the add-member form keeps.
_MALE_SEX = {
    "m", "male", "man",
    "男", "男性", "남성", "남",
    "männlich", "mand", "homme", "h", "vyras", "v",
    "mężczyzna", "masculino",
}
_FEMALE_SEX = {
    "f", "female", "woman",
    "女", "女性", "여성", "여",
    "weiblich", "w", "kvinde", "k", "femme", "moteris",
    "kobieta", "femenino",
}


def parent_slot_for_sex(value: Any) -> Optional[str]:
    """``dad`` or ``mom`` when sex clearly names that slot, otherwise None."""
    raw = "" if value is None else str(value).strip().casefold()
    if not raw:
        return None
    if raw in _MALE_SEX:
        return "dad"
    if raw in _FEMALE_SEX:
        return "mom"
    return None


def related_role_from_row(
    center: Dict[str, Any],
    partner: Dict[str, Any],
    row: Dict[str, Any],
) -> Tuple[str, str]:
    """Return (related person's role, direction source).

    Direction source is ``members``, ``generation``, ``birth``,
    ``case_form``, ``symmetric``, or ``unknown``.
    """
    stored = canonical_relation(row.get("relation"))
    if not stored:
        return "", "unknown"
    if stored not in _PARENT_CHILD:
        if stored in _INVERSE:
            return stored, "symmetric"
        return stored, "unknown"

    center_id = int(center["id"])
    partner_id = int(partner["id"])
    if _members_parent_of(center, partner_id):
        return _parent_code(stored), "members"
    if _members_parent_of(partner, center_id):
        return _child_code(stored), "members"

    center_gen = _positive_gen(center)
    partner_gen = _positive_gen(partner)
    if (
        _same_family(center, partner)
        and center_gen is not None
        and partner_gen is not None
        and center_gen != partner_gen
    ):
        if partner_gen < center_gen:
            return _parent_code(stored), "generation"
        return _child_code(stored), "generation"

    member_id = row.get("member_id")
    partner_is_row_partner = member_id == center_id
    if stored in _MEMBER_ROLE_CODES:
        # Default adoptive/step forms store the row member's own role.
        # Center is the row member: related person is the partner, inverse role.
        # Center is the row partner: related person is the row member, stored role.
        if partner_is_row_partner:
            return inverse_relation(stored), "case_form"
        return stored, "case_form"

    # Birth convention: stored code is the partner's role.
    if partner_is_row_partner:
        return stored, "birth"
    return inverse_relation(stored), "birth"


def _parent_code(stored: str) -> str:
    canonical = canonical_relation(stored)
    if canonical.startswith("child"):
        return inverse_relation(canonical)
    if canonical in _PARENT_CHILD:
        return canonical if canonical.startswith("parent") else inverse_relation(canonical)
    return "parent"


def _child_code(stored: str) -> str:
    return inverse_relation(_parent_code(stored))


def selected_match_codes(selected: Optional[Sequence[str]]) -> Optional[set]:
    """Canonical codes kept by the symmetric filter. None means all types."""
    if selected is None:
        return None
    values = [canonical_relation(item) for item in selected if str(item or "").strip()]
    if not values:
        return None
    matched = set()
    for code in values:
        matched.add(code)
        matched.add(inverse_relation(code))
        matched.add(code.lower())
    return matched


def link_matches_filter(role: str, selected: Optional[Sequence[str]]) -> bool:
    """Keep a normalized role when the filter is empty or symmetrically matches."""
    allowed = selected_match_codes(selected)
    if allowed is None:
        return True
    canonical = canonical_relation(role)
    if canonical in allowed or canonical.lower() in allowed:
        return True
    inverse = inverse_relation(canonical)
    return inverse in allowed or inverse.lower() in allowed


def _link_key(partner_id: int, role: str) -> Tuple[int, str, str]:
    kind = relation_kind(role)
    canonical = canonical_relation(role)
    if kind == "unknown":
        return partner_id, kind, canonical.lower()
    # One edge per person per normalized relationship. Reverse duplicates of
    # the same role collapse. Distinct codes, including two adoptive subtypes,
    # stay separate.
    return partner_id, kind, canonical


def collect_related_links(
    center: Dict[str, Any],
    relations: Iterable[Dict[str, Any]],
    members_by_id: Dict[int, Dict[str, Any]],
    children: Iterable[Dict[str, Any]],
    selected: Optional[Sequence[str]] = None,
    child_relations: Optional[Dict[int, Iterable[Dict[str, Any]]]] = None,
) -> List[Dict[str, Any]]:
    """Merge member parent ids and relation rows into one-hop display links."""
    center_id = int(center["id"])
    merged: Dict[Tuple[int, str, str], Dict[str, Any]] = {}

    def add_link(partner: Dict[str, Any], role: str, source: str, row: Optional[Dict[str, Any]] = None):
        if not partner or partner.get("id") in (None, center_id):
            return
        partner_id = int(partner["id"])
        key = _link_key(partner_id, role)
        existing = merged.get(key)
        payload_row = row or {}
        if existing is None:
            merged[key] = {
                "id": partner_id,
                "name": partner.get("name") or "Unknown",
                "gen_order": partner.get("gen_order"),
                "relation": canonical_relation(role) or role,
                "kind": relation_kind(role),
                "sources": [source],
                "direction_source": source,
                "relation_id": payload_row.get("id", ""),
                "join_date": payload_row.get("join_date") or "",
                "end_date": payload_row.get("end_date") or "",
                "conflict": False,
                "conflict_reasons": [],
                "dad_id": partner.get("dad_id"),
                "mom_id": partner.get("mom_id"),
            }
            return
        if source not in existing["sources"]:
            existing["sources"].append(source)
        if not existing.get("relation_id") and payload_row.get("id"):
            existing["relation_id"] = payload_row.get("id")
        if not existing.get("join_date") and payload_row.get("join_date"):
            existing["join_date"] = payload_row.get("join_date")
        if not existing.get("end_date") and payload_row.get("end_date"):
            existing["end_date"] = payload_row.get("end_date")

    dad_id, mom_id = _parent_ids(center)
    for parent_id in (dad_id, mom_id):
        if parent_id and parent_id in members_by_id:
            add_link(members_by_id[parent_id], "parent", "members")

    for child in children or []:
        if child and child.get("id") in members_by_id:
            add_link(members_by_id[int(child["id"])], "child", "members")
        elif child:
            add_link(child, "child", "members")

    for row in relations or []:
        if not isinstance(row, dict):
            continue
        member_id = row.get("member_id")
        partner_id = row.get("partner_id")
        if member_id == center_id:
            other_id = partner_id
        elif partner_id == center_id:
            other_id = member_id
        else:
            continue
        try:
            other_id = int(other_id)
        except (TypeError, ValueError):
            continue
        partner = members_by_id.get(other_id)
        if not partner:
            continue
        role, direction_source = related_role_from_row(center, partner, row)
        if not role:
            continue
        add_link(partner, role, "relations", row)
        key = _link_key(other_id, role)
        if key in merged:
            merged[key]["direction_source"] = direction_source

    links = list(merged.values())
    _mark_conflicts(center, links, members_by_id, relations, child_relations)
    return [link for link in links if link_matches_filter(link["relation"], selected)]


def _biological_parent_ids(
    child: Dict[str, Any],
    relations: Iterable[Dict[str, Any]],
    members_by_id: Dict[int, Dict[str, Any]],
) -> set:
    """Biological parents of ``child`` from member slots and relation rows."""
    child_id = int(child["id"])
    dad_id, mom_id = _parent_ids(child)
    found = {pid for pid in (dad_id, mom_id) if pid}
    for row in relations or []:
        if not isinstance(row, dict):
            continue
        member_id = row.get("member_id")
        partner_id = row.get("partner_id")
        if member_id == child_id:
            other_id = partner_id
        elif partner_id == child_id:
            other_id = member_id
        else:
            continue
        try:
            other_id = int(other_id)
        except (TypeError, ValueError):
            continue
        partner = members_by_id.get(other_id) or {"id": other_id}
        role, _source = related_role_from_row(child, partner, row)
        if relation_kind(role) == "biological" and canonical_relation(role).startswith("parent"):
            found.add(other_id)
    return found


def extra_biological_parent(
    child: Dict[str, Any],
    parent: Dict[str, Any],
    relation_only_ids: Iterable[int],
) -> bool:
    """True when a relation-only biological parent disagrees with the child's slots.

    A missing ``mom_id`` or ``dad_id`` is incomplete data. The relation-only
    parent is a conflict only when both slots are filled, the parent's sex
    matches an occupied slot, or there are more relation-only parents than
    free slots.
    """
    child_id = int(child["id"])
    parent_id = int(parent["id"])
    dad_id, mom_id = _parent_ids(child)
    if parent_id in (dad_id, mom_id) or parent_id == child_id:
        return False
    relation_only = {int(pid) for pid in relation_only_ids if pid not in (None, child_id)}
    if parent_id not in relation_only:
        return False
    free_slots = (0 if dad_id else 1) + (0 if mom_id else 1)
    if dad_id and mom_id:
        return True
    slot = parent_slot_for_sex(parent.get("sex"))
    if slot == "dad" and dad_id:
        return True
    if slot == "mom" and mom_id:
        return True
    return len(relation_only) > free_slots


def _mark_conflicts(
    center: Dict[str, Any],
    links: List[Dict[str, Any]],
    members_by_id: Dict[int, Dict[str, Any]],
    relations: Iterable[Dict[str, Any]],
    child_relations: Optional[Dict[int, Iterable[Dict[str, Any]]]] = None,
) -> None:
    dad_id, mom_id = _parent_ids(center)
    member_parents = {pid for pid in (dad_id, mom_id) if pid}
    by_person: Dict[int, List[Dict[str, Any]]] = {}
    for link in links:
        by_person.setdefault(int(link["id"]), []).append(link)

    relation_only = []
    for person_id, person_links in by_person.items():
        bio_parent = any(
            link["kind"] == "biological" and canonical_relation(link["relation"]).startswith("parent")
            for link in person_links
        )
        if bio_parent and person_id not in member_parents:
            relation_only.append(person_id)

    child_relations = child_relations or {}
    for person_id, person_links in by_person.items():
        kinds = {link["kind"] for link in person_links}
        roles = {canonical_relation(link["relation"]) for link in person_links}
        reasons = []
        parent_sides = [role for role in roles if role.startswith("parent")]
        child_sides = [role for role in roles if role.startswith("child")]
        if parent_sides and child_sides:
            reasons.append("parent_and_child")
        if "biological" in kinds and ({"adoptive", "step"} & kinds):
            reasons.append("biological_and_other")
        parent = members_by_id.get(person_id) or {"id": person_id}
        if extra_biological_parent(center, parent, relation_only):
            reasons.append("extra_biological_parent")
        child = members_by_id.get(person_id)
        child_link = any(
            link["kind"] == "biological" and canonical_relation(link["relation"]).startswith("child")
            for link in person_links
        )
        if child and child_link:
            child_rows = child_relations.get(person_id)
            if child_rows is None and int(center["id"]) == person_id:
                child_rows = relations
            parent_ids = _biological_parent_ids(child, child_rows or [], members_by_id)
            child_dad, child_mom = _parent_ids(child)
            occupied = {pid for pid in (child_dad, child_mom) if pid}
            child_relation_only = [pid for pid in parent_ids if pid not in occupied]
            if extra_biological_parent(child, center, child_relation_only):
                reasons.append("extra_biological_parent")
        if reasons:
            for link in person_links:
                link["conflict"] = True
                link["conflict_reasons"] = list(dict.fromkeys(reasons))
