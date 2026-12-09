"""Generation grid around one member, and the cursor that walks it.

Rows are generations relative to the focus member. Columns are the people
in that generation, grouped under their parents, with a spouse beside
their partner. Up and down move one generation and prefer a blood
relative (parent or child). Left and right move one cell.
"""
from db_connection import User_State, family_ids_equal, parse_family_id

_CURRENT_SPOUSE = frozenset({"spouse", "spouse cu", "spouse dp"})


def is_current_spouse(relation) -> bool:
    """True for a spouse who is still partnered, not divorced or separated."""
    if not isinstance(relation, str):
        return False
    return relation.strip().lower() in _CURRENT_SPOUSE


def media_family_scope(role, own_family_id, requested=None):
    """Family id this signed-in role may open, or None when none is chosen.

    Platform admins pass the family they picked. Family admins and family
    members are locked to the family id from login. Any other role is refused.
    """
    if role == User_State["p_admin"]:
        number = parse_family_id(requested)
        if number is None or number <= 0:
            return None
        return number
    if role in (User_State["f_admin"], User_State["f_member"]):
        number = parse_family_id(own_family_id)
        if number is None or number <= 0:
            return None
        return number
    raise PermissionError("family media is limited to signed-in users")


def can_manage_member_links(role, own_family_id, member_family_id) -> bool:
    """Who may add or remove a member's links on the member form.

    Platform admins may edit any member. Family admins may edit a member
    in their own family. Family members can view the media page and cannot
    edit links, matching the family-management page.
    """
    if role == User_State["p_admin"]:
        return True
    if role == User_State["f_admin"]:
        return family_ids_equal(own_family_id, member_family_id)
    return False


def _name_key(person):
    born = person.get("born")
    return ("" if born is None else str(born), person.get("name") or "", person.get("id") or 0)


def _parent_maps(people):
    parents = {}
    children = {person_id: [] for person_id in people}
    for person in people.values():
        person_id = person["id"]
        found = []
        for key in ("dad_id", "mom_id"):
            parent = person.get(key)
            if isinstance(parent, int) and parent in people and parent != person_id and parent not in found:
                found.append(parent)
        parents[person_id] = found
        for parent in found:
            children[parent].append(person_id)
    for child_ids in children.values():
        child_ids.sort(key=lambda person_id: _name_key(people[person_id]))
    return parents, children


def _spouse_map(people, spouse_pairs):
    spouses = {person_id: [] for person_id in people}
    for pair in spouse_pairs or ():
        if not pair or len(pair) != 2:
            continue
        left, right = pair
        if left not in people or right not in people or left == right:
            continue
        if right not in spouses[left]:
            spouses[left].append(right)
        if left not in spouses[right]:
            spouses[right].append(left)
    for person_id in spouses:
        spouses[person_id].sort(key=lambda other: _name_key(people[other]))
    return spouses


def _generations(focus_id, parents, children, spouses, up, down):
    found = {focus_id: 0}
    queue = [focus_id]
    while queue:
        current = queue.pop(0)
        generation = found[current]
        if generation > -up:
            for parent in parents.get(current, []):
                if parent not in found:
                    found[parent] = generation - 1
                    queue.append(parent)
        if generation < down:
            for child in children.get(current, []):
                if child not in found:
                    found[child] = generation + 1
                    queue.append(child)
    for person_id, generation in list(found.items()):
        for spouse in spouses.get(person_id, []):
            if spouse not in found:
                found[spouse] = generation
    return found


def _order_generation(person_ids, generation, generations, parents, spouses, people, previous):
    def parents_in_row(person_id):
        return [parent for parent in parents.get(person_id, []) if generations.get(parent) == generation - 1]

    def group_key(person_id):
        own = parents_in_row(person_id)
        if own:
            return (min(previous.get(parent, 10**9) for parent in own), tuple(sorted(own)))
        for spouse in spouses.get(person_id, []):
            if generations.get(spouse) != generation:
                continue
            shared = parents_in_row(spouse)
            if shared:
                return (min(previous.get(parent, 10**9) for parent in shared), tuple(sorted(shared)))
        return (10**9, tuple())

    anchors = []
    for person_id in person_ids:
        own = parents_in_row(person_id)
        partner_has_parents = any(parents_in_row(spouse) for spouse in spouses.get(person_id, []))
        if own or not partner_has_parents:
            anchors.append(person_id)
    anchors.sort(key=lambda person_id: (group_key(person_id), _name_key(people[person_id])))
    placed = []
    seen = set()
    for person_id in anchors:
        if person_id in seen:
            continue
        placed.append(person_id)
        seen.add(person_id)
        for spouse in spouses.get(person_id, []):
            if spouse in person_ids and spouse not in seen and generations.get(spouse) == generation:
                placed.append(spouse)
                seen.add(spouse)
    for person_id in person_ids:
        if person_id not in seen:
            placed.append(person_id)
    return placed


def _role(person_id, generation, focus_id, parents, spouses):
    if person_id == focus_id:
        return "focus"
    if generation == 0 and person_id in spouses.get(focus_id, []):
        return "spouse"
    if generation == 0 and set(parents.get(person_id, [])) & set(parents.get(focus_id, [])):
        return "sibling"
    if generation == 0:
        return "cousin"
    if generation == -1 and person_id in parents.get(focus_id, []):
        return "parent"
    if generation == 1 and focus_id in parents.get(person_id, []):
        return "child"
    return "relative"


def _cell(person, generation, role):
    media = []
    for item in person.get("media") or []:
        media.append({
            "url": item.get("url"),
            "media_type": item.get("media_type") or item.get("type"),
            "title": item.get("title") or "",
            "sort_order": item.get("sort_order") or 0,
        })
    return {
        "id": person["id"],
        "name": person.get("name") or "",
        "born": person.get("born"),
        "death_date": person.get("death_date"),
        "is_deceased": bool(person.get("is_deceased")),
        "alive": not bool(person.get("is_deceased")),
        "dad_id": person.get("dad_id"),
        "mom_id": person.get("mom_id"),
        "gen": generation,
        "role": role,
        "media": media,
        "has_link": bool(media),
    }


def build_media_grid(focus_id, people, spouse_pairs=(), *, up=2, down=2, links_only=False):
    """Build ``{focus_id, rows}`` or None when the focus member is absent.

    ``people`` maps member id to a record with ``id``, ``name``, ``dad_id``,
    ``mom_id``, and optional ``media``. ``spouse_pairs`` are ``(id, id)``.
    ``up`` and ``down`` are how many generations to walk. ``links_only``
    drops cells that have no media and drops a generation that becomes empty.
    """
    if not isinstance(people, dict) or focus_id not in people:
        return None
    up = max(0, int(up))
    down = max(0, int(down))
    parents, children = _parent_maps(people)
    spouses = _spouse_map(people, spouse_pairs)
    generations = _generations(focus_id, parents, children, spouses, up, down)
    previous = {}
    rows = []
    for generation in sorted(set(generations.values())):
        person_ids = [person_id for person_id, gen in generations.items() if gen == generation]
        ordered = _order_generation(person_ids, generation, generations, parents, spouses, people, previous)
        cells = []
        for column, person_id in enumerate(ordered):
            cell = _cell(
                people[person_id],
                generation,
                _role(person_id, generation, focus_id, parents, spouses),
            )
            if links_only and not cell["has_link"]:
                continue
            cells.append(cell)
            previous[person_id] = column
        if cells:
            rows.append({"gen": generation, "cells": cells})
    return {"focus_id": focus_id, "rows": rows}


def focus_position(rows, focus_id):
    """Row and column of the focus member, or the first cell."""
    for row_index, row in enumerate(rows or []):
        for col_index, cell in enumerate(row.get("cells") or []):
            if cell.get("id") == focus_id:
                return row_index, col_index
    return 0, 0


def clamp_cursor(rows, row_index, col_index):
    """Keep a cursor inside the grid. An empty grid stays at 0, 0."""
    if not rows:
        return 0, 0
    row_index = min(max(int(row_index), 0), len(rows) - 1)
    cells = rows[row_index].get("cells") or []
    if not cells:
        return row_index, 0
    return row_index, min(max(int(col_index), 0), len(cells) - 1)


def _blood_related(left, right) -> bool:
    left_id = left.get("id")
    right_id = right.get("id")
    return left_id in (right.get("dad_id"), right.get("mom_id")) or right_id in (
        left.get("dad_id"),
        left.get("mom_id"),
    )


def move_cursor(rows, row_index, col_index, row_delta, col_delta):
    """Move one cell. Up and down prefer the first blood relative in that row.

    A move past either edge stays put. When the next generation has no blood
    relative, the cursor keeps the same column, clamped to that row.
    """
    if not rows:
        return 0, 0
    row_index, col_index = clamp_cursor(rows, row_index, col_index)
    if col_delta:
        step = 1 if col_delta > 0 else -1
        target = col_index + step
        cells = rows[row_index].get("cells") or []
        if 0 <= target < len(cells):
            return row_index, target
        return row_index, col_index
    if not row_delta:
        return row_index, col_index
    target_row = row_index + (1 if row_delta > 0 else -1)
    if target_row < 0 or target_row >= len(rows):
        return row_index, col_index
    current = rows[row_index]["cells"][col_index]
    for index, cell in enumerate(rows[target_row].get("cells") or []):
        if _blood_related(current, cell):
            return target_row, index
    return clamp_cursor(rows, target_row, col_index)
