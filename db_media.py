"""member_media rows and the legacy members.url mirror.

``members.url`` stays the primary link: the media row with the lowest
sort order. Extra links live only in ``member_media``. Deleting a member
removes that member's links through the foreign key.
"""
from typing import Any, Dict, List, Optional

from db_connection import IntegrityError, db_tables, get_db_connection, quote_ident
from media_grid import build_media_grid, is_current_spouse
from media_urls import InvalidMemberURL, classify_media_url, coerce_media_type, normalize_member_url


def _media_table():
    return quote_ident(db_tables["member_media"])


def _members_table():
    return quote_ident(db_tables["members"])


def _relations_table():
    return quote_ident(db_tables["relations"])


def copy_legacy_member_urls(conn) -> int:
    """Copy real ``members.url`` values into ``member_media`` once.

    Blank and ``https://`` placeholders are skipped. ``members.url`` is
    left unchanged. Returns how many rows were inserted.
    """
    if not _media_ready(conn):
        return 0
    inserted = 0
    rows = conn.execute(f"SELECT id, url FROM {_members_table()}").fetchall()
    for row in rows:
        try:
            url = normalize_member_url(row["url"])
        except InvalidMemberURL:
            continue
        if not url:
            continue
        exists = conn.execute(
            f"SELECT 1 FROM {_media_table()} WHERE member_id = %s AND url = %s",
            (row["id"], url),
        ).fetchone()
        if exists:
            continue
        try:
            conn.execute(
                f"""
                INSERT INTO {_media_table()} (member_id, url, media_type, sort_order)
                VALUES (%s, %s, %s, 0)
                """,
                (row["id"], url, classify_media_url(url)),
            )
        except IntegrityError:
            continue
        inserted += 1
    return inserted


def _media_ready(conn) -> bool:
    found = conn.execute(
        """
        SELECT 1
        FROM information_schema.tables
        WHERE table_schema = current_schema() AND table_name = %s
        """,
        (db_tables["member_media"],),
    ).fetchone()
    return bool(found)


def _rows_for_member(conn, member_id):
    return conn.execute(
        f"""
        SELECT id, member_id, url, media_type, title, sort_order
        FROM {_media_table()}
        WHERE member_id = %s
        ORDER BY sort_order, id
        """,
        (member_id,),
    ).fetchall()


def _write_primary(conn, member_id):
    """Point ``members.url`` at the first link, or NULL when there are none."""
    first = conn.execute(
        f"""
        SELECT url FROM {_media_table()}
        WHERE member_id = %s
        ORDER BY sort_order, id
        LIMIT 1
        """,
        (member_id,),
    ).fetchone()
    conn.execute(
        f"UPDATE {_members_table()} SET url = %s WHERE id = %s",
        (first["url"] if first else None, member_id),
    )
    return first["url"] if first else None


def apply_primary_url(conn, member_id, new_url):
    """Make ``new_url`` the primary link, or clear the primary when it is None.

    ``new_url`` is already normalized. Other links stay. The legacy column
    is set to whatever link is first after the change.
    """
    rows = list(_rows_for_member(conn, member_id))
    if new_url is None:
        if rows:
            conn.execute(f"DELETE FROM {_media_table()} WHERE id = %s", (rows[0]["id"],))
        return _write_primary(conn, member_id)
    existing = next((row for row in rows if row["url"] == new_url), None)
    if existing is not None:
        ordered = [row["id"] for row in rows if row["id"] != existing["id"]]
        ordered.insert(0, existing["id"])
        for index, media_id in enumerate(ordered):
            conn.execute(
                f"UPDATE {_media_table()} SET sort_order = %s WHERE id = %s",
                (index, media_id),
            )
    elif rows:
        conn.execute(
            f"UPDATE {_media_table()} SET url = %s, media_type = %s WHERE id = %s",
            (new_url, classify_media_url(new_url), rows[0]["id"]),
        )
    else:
        conn.execute(
            f"""
            INSERT INTO {_media_table()} (member_id, url, media_type, sort_order)
            VALUES (%s, %s, %s, 0)
            """,
            (member_id, new_url, classify_media_url(new_url)),
        )
    return _write_primary(conn, member_id)


def list_member_media(member_id: int) -> List[Dict[str, Any]]:
    """Links for one member, primary first."""
    if not isinstance(member_id, int) or member_id <= 0:
        raise ValueError("member_id must be a positive integer")
    with get_db_connection() as conn:
        return [dict(row) for row in _rows_for_member(conn, member_id)]


def add_member_media(member_id: int, url, title: Optional[str] = None, media_type: Optional[str] = None) -> int:
    """Append a link and refresh ``members.url``. Returns the new id."""
    if not isinstance(member_id, int) or member_id <= 0:
        raise ValueError("member_id must be a positive integer")
    normalized = normalize_member_url(url)
    if not normalized:
        raise InvalidMemberURL("Enter an http or https URL")
    kind = coerce_media_type(media_type, normalized)
    label = (title or "").strip() or None
    with get_db_connection() as conn:
        current = _rows_for_member(conn, member_id)
        if any(row["url"] == normalized for row in current):
            raise ValueError("That link is already saved for this member")
        sort_order = len(current)
        row = conn.execute(
            f"""
            INSERT INTO {_media_table()} (member_id, url, media_type, title, sort_order)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id
            """,
            (member_id, normalized, kind, label, sort_order),
        ).fetchone()
        _write_primary(conn, member_id)
        return row["id"]


def delete_member_media(media_id: int) -> bool:
    """Remove one link and refresh ``members.url``."""
    if not isinstance(media_id, int) or media_id <= 0:
        raise ValueError("media_id must be a positive integer")
    with get_db_connection() as conn:
        row = conn.execute(
            f"DELETE FROM {_media_table()} WHERE id = %s RETURNING member_id",
            (media_id,),
        ).fetchone()
        if not row:
            return False
        _renumber(conn, row["member_id"])
        _write_primary(conn, row["member_id"])
        return True


def move_member_media(media_id: int, direction: int) -> bool:
    """Swap a link with its neighbor. ``direction`` -1 moves it earlier."""
    if direction not in (-1, 1):
        raise ValueError("direction must be -1 or 1")
    if not isinstance(media_id, int) or media_id <= 0:
        raise ValueError("media_id must be a positive integer")
    with get_db_connection() as conn:
        owner = conn.execute(
            f"SELECT member_id FROM {_media_table()} WHERE id = %s",
            (media_id,),
        ).fetchone()
        if not owner:
            return False
        rows = list(_rows_for_member(conn, owner["member_id"]))
        index = next((pos for pos, row in enumerate(rows) if row["id"] == media_id), None)
        if index is None:
            return False
        target = index + direction
        if target < 0 or target >= len(rows):
            return False
        ordered = [row["id"] for row in rows]
        ordered[index], ordered[target] = ordered[target], ordered[index]
        for pos, item_id in enumerate(ordered):
            conn.execute(
                f"UPDATE {_media_table()} SET sort_order = %s WHERE id = %s",
                (pos, item_id),
            )
        _write_primary(conn, owner["member_id"])
        return True


def _renumber(conn, member_id):
    rows = list(_rows_for_member(conn, member_id))
    for index, row in enumerate(rows):
        if row["sort_order"] != index:
            conn.execute(
                f"UPDATE {_media_table()} SET sort_order = %s WHERE id = %s",
                (index, row["id"]),
            )


def load_media_grid(focus_id: int, family_id: int, *, up: int = 2, down: int = 2, links_only: bool = False):
    """Grid for one member of ``family_id``, or None when they are outside it.

    Relatives in another family are left out. Spouses come from current
    spouse relations. Media rows are the cell links.
    """
    if not isinstance(focus_id, int) or focus_id <= 0:
        return None
    if not isinstance(family_id, int) or family_id <= 0:
        return None
    with get_db_connection() as conn:
        members = [
            dict(row)
            for row in conn.execute(
                f"SELECT * FROM {_members_table()} WHERE family_id = %s",
                (family_id,),
            ).fetchall()
        ]
        people = {row["id"]: row for row in members}
        if focus_id not in people:
            return None
        ids = list(people)
        relations = conn.execute(
            f"""
            SELECT member_id, partner_id, relation
            FROM {_relations_table()}
            WHERE member_id = ANY(%s) OR partner_id = ANY(%s)
            """,
            (ids, ids),
        ).fetchall()
        media_rows = conn.execute(
            f"""
            SELECT member_id, url, media_type, title, sort_order
            FROM {_media_table()}
            WHERE member_id = ANY(%s)
            ORDER BY sort_order, id
            """,
            (ids,),
        ).fetchall()
    by_member = {person_id: [] for person_id in people}
    for item in media_rows:
        try:
            url = normalize_member_url(item["url"])
        except InvalidMemberURL:
            continue
        if not url:
            continue
        by_member[item["member_id"]].append({
            "url": url,
            "media_type": item["media_type"],
            "title": item["title"] or "",
            "sort_order": item["sort_order"] or 0,
        })
    for person in people.values():
        person["media"] = by_member.get(person["id"], [])
        if not person["media"]:
            try:
                legacy = normalize_member_url(person.get("url"))
            except InvalidMemberURL:
                legacy = None
            if legacy:
                person["media"] = [{
                    "url": legacy,
                    "media_type": classify_media_url(legacy),
                    "title": "",
                    "sort_order": 0,
                }]
    pairs = []
    seen = set()
    for relation in relations:
        if not is_current_spouse(relation["relation"]):
            continue
        left, right = relation["member_id"], relation["partner_id"]
        if left not in people or right not in people:
            continue
        key = tuple(sorted((left, right)))
        if key in seen:
            continue
        seen.add(key)
        pairs.append(key)
    return build_media_grid(
        focus_id,
        people,
        pairs,
        up=up,
        down=down,
        links_only=links_only,
    )
