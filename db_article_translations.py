"""Translation groups and review-time language for articles.

``articles.translation_group`` links language versions of one story.
The journal turns that integer into hreflang links. Admins never type
the group number: they pick another approved public article in the
same family, keep the article's current group, or leave it standalone.
Only an explicit standalone choice removes an article from its group.

A family id is required on every read and write. ``all_families`` is
not accepted, so a family admin cannot reach another family's rows by
passing a different flag. Platform admins still cannot link across
families: the article under edit and the chosen translation must share
one family id.

When a group would be left with one member, that member's
``translation_group`` is cleared. A one-article group has no sibling
for hreflang, and leaving the number in place would keep a stale link
target after the other versions were removed.

If the chosen article has no group, but other rows already store that
article's id as their group number, the write is refused. Those rows
are treated as a past typo, not as members to merge in.
"""
from db_articles import (
    PUBLIC_ARTICLE_CATEGORIES,
    _article_table,
    _family_clause,
    _optional_group_id,
)
from db_connection import (
    Article_Categories,
    Article_State,
    DatabaseError,
    db_tables,
    get_db_connection,
    get_table_columns,
    log,
    parse_family_id,
    quote_ident,
)
from funcUtils import get_languages, ops_html_lang

# Recent approved public articles shown in the Translation of list.
# Older rows stay reachable by article id.
TRANSLATION_CANDIDATE_LIMIT = 40

# Advisory-lock namespace for translation writes. Combined with family_id
# so two families do not wait on each other, and two admins in one family
# cannot interleave a group check.
_TRANSLATION_LOCK_NS = 87231401

LANGUAGE_PLACEHOLDER = ""
# Explicit Translation of choice: leave the stored group unchanged.
KEEP_GROUP = "keep"
_EXPECTED_UNSET = object()


def supported_article_languages():
    """The 11 journal language codes, in catalog order."""
    try:
        names = list(get_languages() or [])
    except (OSError, ValueError, TypeError):
        names = []
    return [name for name in names if isinstance(name, str) and name]


def articles_have_translation_group():
    """True when ``articles.translation_group`` exists. Missing is not an error."""
    try:
        columns = get_table_columns(db_tables["articles"])
    except DatabaseError as exc:
        log.error("Error reading article columns: %s", exc)
        return False
    return "translation_group" in columns


def list_group_members(family_id, group_id, *, actor_family_id=None, platform_admin=False):
    """Every row in this family that stores ``group_id``, including pending ones.

    The keep-current-group label names these members. A missing family,
    group, or column returns an empty list.
    """
    family = _required_family(family_id)
    number = _optional_group_id(group_id)
    if family is None or number is None or not articles_have_translation_group():
        return []
    if not actor_may_use_family(
        family, actor_family_id=actor_family_id, platform_admin=platform_admin,
    ):
        return []
    family_sql, family_params = _family_clause(family)
    try:
        with get_db_connection() as conn:
            rows = conn.execute(
                f"""
                SELECT id, title, l10n, is_censored, category, translation_group
                FROM {_article_table()}
                WHERE {_group_col()} = %s AND {family_sql}
                ORDER BY id ASC
                """,
                (number, *family_params),
            ).fetchall()
        return [dict(row) for row in rows]
    except DatabaseError as exc:
        log.error("Error listing translation group %s: %s", number, exc)
        return []


def translation_choice_for_article(article, family_id, *, actor_family_id=None, platform_admin=False):
    """Article id to preselect in Translation of, or None when standalone.

    Prefers the article whose id is the group number, unless that is this
    article. Otherwise the lowest other member id in the same family.
    """
    if not isinstance(article, dict):
        return None
    family = _required_family(family_id)
    if family is None or not actor_may_use_family(
        family, actor_family_id=actor_family_id, platform_admin=platform_admin,
    ):
        return None
    group = _optional_group_id(article.get("translation_group"))
    article_id = _positive_id(article.get("id"))
    if group is None or article_id is None or not articles_have_translation_group():
        return None
    family_sql, family_params = _family_clause(family)
    try:
        with get_db_connection() as conn:
            rows = conn.execute(
                f"""
                SELECT id FROM {_article_table()}
                WHERE {_group_col()} = %s AND {family_sql}
                ORDER BY id ASC
                """,
                (group, *family_params),
            ).fetchall()
    except DatabaseError as exc:
        log.error("Error reading translation group %s: %s", group, exc)
        return None
    ids = [row["id"] for row in rows if row.get("id") != article_id]
    if not ids:
        return None
    if group != article_id and group in ids:
        return group
    return ids[0]


def html_language(l10n):
    """HTML language the journal would emit for this stored code."""
    return ops_html_lang(l10n)


def language_is_supported(l10n):
    """True when ``l10n`` is one of the catalog keys."""
    return isinstance(l10n, str) and l10n in supported_article_languages()


def _ok(**extra):
    result = {"ok": True, "code": None}
    result.update(extra)
    return result


def _fail(code, **extra):
    result = {"ok": False, "code": code}
    result.update(extra)
    return result


def _required_family(family_id):
    """Integer family id, or None when the caller omitted a usable id."""
    try:
        number = parse_family_id(family_id)
    except ValueError:
        return None
    if number is None:
        return None
    return number


def actor_may_use_family(family_id, *, actor_family_id=None, platform_admin=False):
    """True when this actor may read or write articles in ``family_id``.

    A platform admin may use any numeric family. A family admin may use
    only their own family id. A missing actor family matches nothing.
    """
    family = _required_family(family_id)
    if family is None:
        return False
    if platform_admin:
        return True
    actor = _required_family(actor_family_id)
    return actor is not None and actor == family


def _positive_id(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
        return number if number > 0 else None
    return None


def _is_public_category(category):
    return category in PUBLIC_ARTICLE_CATEGORIES


def _is_contact(category):
    return category == Article_Categories["contact"]


def _group_col():
    return quote_ident("translation_group")


def list_translation_candidates(
    family_id,
    *,
    exclude_id=None,
    limit=None,
    actor_family_id=None,
    platform_admin=False,
):
    """Recent approved public articles in one family, newest id first.

    Contact and feedback stay out. A missing family id or a missing
    ``translation_group`` column returns an empty list. ``exclude_id``
    drops the article currently being edited.
    """
    family = _required_family(family_id)
    if family is None or not articles_have_translation_group():
        return []
    if not actor_may_use_family(
        family, actor_family_id=actor_family_id, platform_admin=platform_admin,
    ):
        return []
    size = TRANSLATION_CANDIDATE_LIMIT if limit is None else limit
    try:
        size = int(size)
    except (TypeError, ValueError):
        size = TRANSLATION_CANDIDATE_LIMIT
    if size <= 0:
        return []
    skip = _positive_id(exclude_id)
    family_sql, family_params = _family_clause(family)
    marks = ", ".join(["%s"] * len(PUBLIC_ARTICLE_CATEGORIES))
    sql = f"""
        SELECT id, title, l10n, translation_group, category, family_id
        FROM {_article_table()}
        WHERE is_censored = %s
          AND category IN ({marks})
          AND {family_sql}
    """
    params = [Article_State["approved"], *PUBLIC_ARTICLE_CATEGORIES, *family_params]
    if skip is not None:
        sql += " AND id <> %s"
        params.append(skip)
    sql += " ORDER BY id DESC LIMIT %s"
    params.append(size)
    try:
        with get_db_connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(row) for row in rows]
    except DatabaseError as exc:
        log.error("Error listing translation candidates: %s", exc)
        return []


def get_translation_candidate(
    article_id,
    family_id,
    *,
    actor_family_id=None,
    platform_admin=False,
):
    """One approved public article in this family, or None.

    Used when the recent list does not include an older id. A row from
    another family, a pending row, or a contact/feedback row is None.
    """
    number = _positive_id(article_id)
    family = _required_family(family_id)
    if number is None or family is None or not articles_have_translation_group():
        return None
    if not actor_may_use_family(
        family, actor_family_id=actor_family_id, platform_admin=platform_admin,
    ):
        return None
    family_sql, family_params = _family_clause(family)
    marks = ", ".join(["%s"] * len(PUBLIC_ARTICLE_CATEGORIES))
    try:
        with get_db_connection() as conn:
            row = conn.execute(
                f"""
                SELECT id, title, l10n, translation_group, category, family_id, is_censored
                FROM {_article_table()}
                WHERE id = %s
                  AND is_censored = %s
                  AND category IN ({marks})
                  AND {family_sql}
                """,
                (number, Article_State["approved"], *PUBLIC_ARTICLE_CATEGORIES, *family_params),
            ).fetchone()
        return dict(row) if row else None
    except DatabaseError as exc:
        log.error("Error reading translation candidate %s: %s", number, exc)
        return None


def _lock_family(conn, family_id):
    conn.execute(
        "SELECT pg_advisory_xact_lock(%s, %s)",
        (_TRANSLATION_LOCK_NS, int(family_id)),
    )


def _fetch_locked(conn, article_id, family_id):
    family_sql, family_params = _family_clause(family_id)
    row = conn.execute(
        f"""
        SELECT * FROM {_article_table()}
        WHERE id = %s AND {family_sql}
        FOR UPDATE
        """,
        (article_id, *family_params),
    ).fetchone()
    return dict(row) if row else None


def _lock_ids(conn, family_id, article_ids):
    """Lock the given ids in this family, lowest id first, and return the rows."""
    ids = sorted({_positive_id(article_id) for article_id in article_ids if _positive_id(article_id)})
    locked = {}
    for article_id in ids:
        row = _fetch_locked(conn, article_id, family_id)
        if row is not None:
            locked[article_id] = row
    return locked


def _lock_group_members(conn, family_id, group_id):
    """Lock every row in this family that currently stores ``group_id``."""
    number = _optional_group_id(group_id)
    family = _required_family(family_id)
    if number is None or family is None:
        return []
    family_sql, family_params = _family_clause(family)
    rows = conn.execute(
        f"""
        SELECT * FROM {_article_table()}
        WHERE {_group_col()} = %s AND {family_sql}
        ORDER BY id ASC
        FOR UPDATE
        """,
        (number, *family_params),
    ).fetchall()
    return [dict(row) for row in rows]


def _conflict_in_rows(rows, l10n, *, exclude_id=None):
    """First other row whose journal HTML language matches ``l10n``."""
    wanted = html_language(l10n)
    skip = _positive_id(exclude_id)
    for row in rows:
        if skip is not None and row.get("id") == skip:
            continue
        if html_language(row.get("l10n")) == wanted:
            return row
    return None


def _set_group(conn, article_id, family_id, group_id):
    family_sql, family_params = _family_clause(family_id)
    conn.execute(
        f"""
        UPDATE {_article_table()}
        SET {_group_col()} = %s
        WHERE id = %s AND {family_sql}
        """,
        (group_id, article_id, *family_params),
    )


def _dissolve_if_singleton(conn, family_id, group_id):
    """Clear the group when one member remains. Returns that member id or None."""
    members = _lock_group_members(conn, family_id, group_id)
    if len(members) != 1:
        return None
    leftover = members[0]
    _set_group(conn, leftover["id"], family_id, None)
    return leftover["id"]


def _leave_group(conn, article, family_id):
    """Take ``article`` out of its group and dissolve a leftover singleton."""
    current = _optional_group_id(article.get("translation_group"))
    if current is None:
        return None
    _lock_group_members(conn, family_id, current)
    _set_group(conn, article["id"], family_id, None)
    return _dissolve_if_singleton(conn, family_id, current)


def _resolve_target_group(conn, family_id, target, article_id, l10n):
    """Group number to join, after locking members. Does not write.

    Returns ``(group_id, also_set_target, error_or_None)``.
    ``also_set_target`` is True when the chosen article had no group and
    this write starts a new one numbered with that article's id.
    """
    target_id = target["id"]
    if target_id == article_id:
        return None, False, _fail("self")
    if target.get("family_id") != family_id:
        return None, False, _fail("cross_family")
    if _is_contact(target.get("category")) or not _is_public_category(target.get("category")):
        return None, False, _fail("not_public", article_id=target_id)
    if target.get("is_censored") != Article_State["approved"]:
        return None, False, _fail("not_public", article_id=target_id)

    existing = _optional_group_id(target.get("translation_group"))
    if existing is not None:
        members = _lock_group_members(conn, family_id, existing)
        conflict = _conflict_in_rows(members, l10n, exclude_id=article_id)
        if conflict is not None:
            return None, False, _fail(
                "language_conflict",
                article_id=conflict["id"],
                title=conflict.get("title") or "",
            )
        return existing, False, None

    squatters = _lock_group_members(conn, family_id, target_id)
    foreign = [row for row in squatters if row["id"] != target_id and row["id"] != article_id]
    if foreign:
        return None, False, _fail(
            "typo_group",
            article_id=target_id,
            others=[{"id": row["id"], "title": row.get("title") or ""} for row in foreign],
        )
    # Starting a new group: the chosen article's language must not collide.
    if html_language(target.get("l10n")) == html_language(l10n):
        return None, False, _fail(
            "language_conflict",
            article_id=target_id,
            title=target.get("title") or "",
        )
    return target_id, True, None


def _same_language(stored, expected):
    left = "" if stored is None else str(stored)
    right = "" if expected is None else str(expected)
    return left == right


def _stale_article(article, expected_l10n, expected_group):
    """Refuse when the locked row no longer matches what the page showed."""
    if expected_l10n is not _EXPECTED_UNSET and not _same_language(
        article.get("l10n"), expected_l10n,
    ):
        return _fail("stale", article_id=article.get("id"))
    if expected_group is not _EXPECTED_UNSET and (
        _optional_group_id(article.get("translation_group"))
        != _optional_group_id(expected_group)
    ):
        return _fail("stale", article_id=article.get("id"))
    return None


def _keep_current_group(conn, article, family_id, l10n):
    """Leave the stored group in place after checking language conflicts.

    Returns ``(dissolved_id, error)``. Keeping never dissolves a group.
    """
    current = _optional_group_id(article.get("translation_group"))
    if current is None:
        return None, None
    members = _lock_group_members(conn, family_id, current)
    conflict = _conflict_in_rows(members, l10n, exclude_id=article["id"])
    if conflict is not None:
        return None, _fail(
            "language_conflict",
            article_id=conflict["id"],
            title=conflict.get("title") or "",
        )
    return None, None


def _apply_group(conn, article, family_id, translation_of, l10n):
    """Move ``article`` onto the chosen translation, keep its group, or stand alone.

    ``translation_of`` is an article id, ``KEEP_GROUP``, or None for standalone.
    Only None removes the article from its group. Returns ``(error, dissolved_id)``.
    """
    current = _optional_group_id(article.get("translation_group"))
    if translation_of == KEEP_GROUP:
        dissolved, error = _keep_current_group(conn, article, family_id, l10n)
        return error, dissolved

    target_id = _positive_id(translation_of)
    if translation_of not in (None, "", 0) and target_id is None:
        return _fail("not_found", article_id=translation_of), None

    if target_id is None:
        dissolved = None
        if current is not None:
            dissolved = _leave_group(conn, article, family_id)
        return None, dissolved

    locked = _lock_ids(conn, family_id, [article["id"], target_id])
    target = locked.get(target_id)
    if target is None:
        # The row may exist in another family. Do not say which.
        return _fail("not_found", article_id=target_id), None
    group_id, also_set_target, error = _resolve_target_group(
        conn, family_id, target, article["id"], l10n,
    )
    if error:
        return error, None
    dissolved = None
    if current is not None and current != group_id:
        dissolved = _leave_group(conn, article, family_id)
    if also_set_target:
        _set_group(conn, target_id, family_id, group_id)
    _set_group(conn, article["id"], family_id, group_id)
    return None, dissolved


def _require_language(l10n):
    if l10n is None or (isinstance(l10n, str) and not l10n.strip()):
        return _fail("missing_language")
    if not language_is_supported(l10n):
        return _fail("unknown_language", lang=l10n)
    return None


def approve_article_with_translation(
    article_id,
    *,
    category,
    l10n,
    translation_of=None,
    family_id=None,
    actor_family_id=None,
    platform_admin=False,
    expected_l10n=_EXPECTED_UNSET,
    expected_group=_EXPECTED_UNSET,
):
    """Approve one pending article and save category, language, and group.

    All four fields commit together, or none of them do. The article must
    still be pending and must belong to ``family_id``. ``translation_of``
    is another article id in that family, ``KEEP_GROUP`` to leave the
    stored group unchanged, or None for standalone. When ``expected_l10n``
    and ``expected_group`` are passed, a locked row that no longer matches
    them is refused as stale.
    """
    number = _positive_id(article_id)
    family = _required_family(family_id)
    if number is None or family is None:
        return _fail("not_found", article_id=article_id)
    if not actor_may_use_family(
        family, actor_family_id=actor_family_id, platform_admin=platform_admin,
    ):
        return _fail("cross_family")
    if not isinstance(category, str) or category not in Article_Categories.values():
        return _fail("bad_category")
    if category == Article_Categories["all"]:
        return _fail("bad_category")
    if not articles_have_translation_group():
        return _fail("column_missing")
    language_error = _require_language(l10n)
    if language_error:
        return language_error
    if _is_contact(category) and (
        translation_of == KEEP_GROUP or _positive_id(translation_of)
    ):
        return _fail("contact")

    try:
        with get_db_connection() as conn:
            _lock_family(conn, family)
            locked = _lock_ids(conn, family, [number])
            article = locked.get(number)
            if article is None:
                return _fail("not_found", article_id=number)
            stale = _stale_article(article, expected_l10n, expected_group)
            if stale:
                return stale
            if article.get("is_censored") != Article_State["pending"]:
                return _fail("not_pending", article_id=number)
            if _is_contact(article.get("category")) and (
                translation_of == KEEP_GROUP or _positive_id(translation_of)
            ):
                return _fail("contact")

            family_sql, family_params = _family_clause(family)
            conn.execute(
                f"""
                UPDATE {_article_table()}
                SET is_censored = %s, category = %s, l10n = %s
                WHERE id = %s AND {family_sql}
                """,
                (Article_State["approved"], category, l10n, number, *family_params),
            )
            article["category"] = category
            article["l10n"] = l10n
            article["is_censored"] = Article_State["approved"]
            if _is_contact(category):
                dissolved = None
                if _optional_group_id(article.get("translation_group")) is not None:
                    dissolved = _leave_group(conn, article, family)
                return _ok(article_id=number, translation_group=None, dissolved_id=dissolved)
            error, dissolved = _apply_group(conn, article, family, translation_of, l10n)
            if error:
                raise _Abort(error)
            stored = conn.execute(
                f"SELECT translation_group FROM {_article_table()} WHERE id = %s AND {family_sql}",
                (number, *family_params),
            ).fetchone()
            return _ok(
                article_id=number,
                translation_group=None if not stored else stored.get("translation_group"),
                dissolved_id=dissolved,
            )
    except _Abort as abort:
        return abort.result
    except DatabaseError as exc:
        log.error("Error approving article %s with translation: %s", number, exc)
        return _fail("db_error")


def save_article_translation(
    article_id,
    *,
    l10n,
    translation_of=None,
    family_id=None,
    actor_family_id=None,
    platform_admin=False,
    expected_l10n=_EXPECTED_UNSET,
    expected_group=_EXPECTED_UNSET,
):
    """Save language and translation group for one article already in this family.

    Used after approval from the article-ID lookup. Does not change review
    state or category. Contact rows cannot join a group. ``KEEP_GROUP``
    leaves the stored group unchanged and still checks language conflicts.
    """
    number = _positive_id(article_id)
    family = _required_family(family_id)
    if number is None or family is None:
        return _fail("not_found", article_id=article_id)
    if not actor_may_use_family(
        family, actor_family_id=actor_family_id, platform_admin=platform_admin,
    ):
        return _fail("cross_family")
    if not articles_have_translation_group():
        return _fail("column_missing")
    language_error = _require_language(l10n)
    if language_error:
        return language_error

    try:
        with get_db_connection() as conn:
            _lock_family(conn, family)
            locked = _lock_ids(conn, family, [number])
            article = locked.get(number)
            if article is None:
                return _fail("not_found", article_id=number)
            stale = _stale_article(article, expected_l10n, expected_group)
            if stale:
                return stale
            if _is_contact(article.get("category")):
                if translation_of == KEEP_GROUP or _positive_id(translation_of):
                    return _fail("contact")
                family_sql, family_params = _family_clause(family)
                conn.execute(
                    f"""
                    UPDATE {_article_table()}
                    SET l10n = %s
                    WHERE id = %s AND {family_sql}
                    """,
                    (l10n, number, *family_params),
                )
                return _ok(article_id=number, translation_group=None)

            family_sql, family_params = _family_clause(family)
            conn.execute(
                f"""
                UPDATE {_article_table()}
                SET l10n = %s
                WHERE id = %s AND {family_sql}
                """,
                (l10n, number, *family_params),
            )
            article["l10n"] = l10n
            target_id = _positive_id(translation_of)
            if (
                article.get("is_censored") != Article_State["approved"]
                or not _is_public_category(article.get("category"))
            ) and target_id is not None:
                raise _Abort(_fail("not_public", article_id=number))

            error, dissolved = _apply_group(conn, article, family, translation_of, l10n)
            if error:
                raise _Abort(error)
            stored = conn.execute(
                f"SELECT translation_group FROM {_article_table()} WHERE id = %s AND {family_sql}",
                (number, *family_params),
            ).fetchone()
            return _ok(
                article_id=number,
                translation_group=None if not stored else stored.get("translation_group"),
                dissolved_id=dissolved,
            )
    except _Abort as abort:
        return abort.result
    except DatabaseError as exc:
        log.error("Error saving translation for article %s: %s", number, exc)
        return _fail("db_error")


def reject_pending_article(
    article_id,
    *,
    category=None,
    family_id=None,
    actor_family_id=None,
    platform_admin=False,
):
    """Reject one pending article. Language and translation group stay as stored."""
    number = _positive_id(article_id)
    family = _required_family(family_id)
    if number is None or family is None:
        return _fail("not_found", article_id=article_id)
    if not actor_may_use_family(
        family, actor_family_id=actor_family_id, platform_admin=platform_admin,
    ):
        return _fail("cross_family")
    try:
        with get_db_connection() as conn:
            _lock_family(conn, family)
            locked = _lock_ids(conn, family, [number])
            article = locked.get(number)
            if article is None:
                return _fail("not_found", article_id=number)
            if article.get("is_censored") != Article_State["pending"]:
                return _fail("not_pending", article_id=number)
            family_sql, family_params = _family_clause(family)
            if category is None:
                conn.execute(
                    f"""
                    UPDATE {_article_table()}
                    SET is_censored = %s
                    WHERE id = %s AND {family_sql}
                    """,
                    (Article_State["rejected"], number, *family_params),
                )
            else:
                conn.execute(
                    f"""
                    UPDATE {_article_table()}
                    SET is_censored = %s, category = %s
                    WHERE id = %s AND {family_sql}
                    """,
                    (Article_State["rejected"], category, number, *family_params),
                )
            return _ok(article_id=number)
    except DatabaseError as exc:
        log.error("Error rejecting article %s: %s", number, exc)
        return _fail("db_error")


class _Abort(Exception):
    """Roll back the open transaction and return a refusal to the caller."""

    def __init__(self, result):
        super().__init__(result.get("code"))
        self.result = result
