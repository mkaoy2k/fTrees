"""HTTP editor for articles, with the same admin login as FamilyTrees.

A platform admin or a family admin signs in with the email and password
stored on ``users``. Password checks use ``auth_utils`` (PBKDF2), the same
check as ``verify_admin`` / ``verify_padmin`` / ``verify_fadmin``. Those
Streamlit helpers also write ``st.session_state``, so this process does
the lookup itself and keeps the Flask session instead.

A family admin is limited to ``users.family_id``. A platform admin can open
any family. ``--family-id`` is optional: it is the family a platform admin
sees first. It does not widen a family admin's access.

The grid still matches ``ops_artBatch.py`` for add, delete, edit, and
refresh. Nothing is written until Save Changes is clicked. That write is
one transaction and includes only the checked rows, plus deletions already
staged by Delete. Pressing Enter in a cell does not submit the editor.

Launch::

    python ops_artHttp.py
    python ops_artHttp.py --family-id 1

Then open ``http://127.0.0.1:8502``. The listen port defaults to 8502
(``--port`` or ``ART_HTTP_PORT``). The host defaults to ``127.0.0.1``.
``ART_HTTP_URL`` is the public hostname in front of that listener
(default ``https://db.ftrees.app``). The process still binds locally.
"""
import argparse
import datetime
import json
import logging
import os
import re
import uuid

from dotenv import load_dotenv
from flask import Flask, flash, g, redirect, render_template, request, send_from_directory, session, url_for
from flask.sessions import SecureCookieSessionInterface
from flask_wtf.csrf import CSRFError, CSRFProtect

import auth_utils as au
from public_urls import editor_public_url, journal_public_url, portal_url
import funcUtils as fu
import seo
import db_utils as dbm
from db_connection import (
    Article_Categories,
    Article_State,
    DatabaseError,
    config,
    get_db_connection,
    parse_family_id,
    quote_ident,
)

log = logging.getLogger("ops_artHttp")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8502
DEFAULT_THREADS = 1

# Same defaults ops_artBatch.DatabaseViewer.insert_record writes.
NEW_ARTICLE_TEXT = {
    "title": "New Article",
    "content": "",
    "category": "News",
    "author": "",
    "source": "",
    "src_url": "",
    "image_url": "",
    "l10n": "US",
}
NEW_ARTICLE_INTS = {
    "user_id": 0,
    "is_censored": 0,
}
BLANK_INT_AS_ZERO = frozenset({"user_id", "is_censored"})
READONLY_COLUMNS = frozenset({"id", "family_id"})
MULTILINE_COLUMNS = frozenset({"content"})
# Changing only updated_at does not enable Save in the desktop editor.
STAMP_IGNORED = frozenset({"id", "updated_at", "family_id"})
INTEGER_RANGES = {
    "smallint": (-32768, 32767),
    "integer": (-2147483648, 2147483647),
    "bigint": (-9223372036854775808, 9223372036854775807),
}
INTEGER_TYPES = frozenset(INTEGER_RANGES)
KEY_RE = re.compile(r"^(?:id-\d+|new-[0-9a-f]{8,32})$")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?$")
MISSING_TABLE = "{table} is missing. Start the app once so init_db() creates it."
NO_SELECTION = "Please select a row to delete."
NO_CHANGES = "No changes to save."
NO_SELECTED_CHANGES = (
    "Nothing was saved. Check the rows you want to write, then choose Save Changes."
)
ENTER_DOES_NOT_SAVE = (
    "Nothing was saved. Pressing Enter in a cell does not write to the database. "
    "Choose Save Changes to update the selected rows."
)
UNCHECKED_LEFT = "Edits on rows that were not checked were left unchanged."
# First submit button in the editor form. Enter would activate it; it never writes.
IMPLICIT_ACTION = "implicit"
SNAPSHOT_ERROR = "Could not read the editor snapshot. Refresh and try again."
LOGIN_REQUIRED = "Email and password are required."
LOGIN_LIMITED = "Too many attempts. Try again later."
LOGIN_DENIED = (
    "Email or password is not valid, or this account cannot use the article editor."
)
FAMILY_INTEGER = "Family id must be an integer."
CHOOSE_FAMILY = "Choose a family_id to open."
NO_FAMILY = "This family admin account has no family_id."
AUTH_REQUIRED = "Authentication required."
# before_request leaves these open. An unmatched path has endpoint None
# and is also left open, so Flask returns 404 instead of redirecting to /login.
OPEN_ENDPOINTS = frozenset({
    "login",
    "logout",
    "static",
    "robots_txt",
    "sitemap_xml",
    "favicon",
})
# Plain HTTP on these hosts must not set a Secure session cookie. The CSRF
# token lives in that cookie; a browser drops a Secure cookie on http://127.0.0.1.
_LOCAL_HTTP_HOSTS = frozenset({"localhost", "127.0.0.1"})

_ROOT = os.path.dirname(os.path.abspath(__file__))
# The repository .env, beside this file. A relative load_dotenv() misses it
# when the process was not started from the application root. Existing
# variables are left in place, matching the other servers.
load_dotenv(os.path.join(_ROOT, ".env"))

# Document title and page heading. RELEASE is appended only when it is set.
EDITOR_TITLE = "FamilyTrees Article Editor"


class EditorError(Exception):
    """A save was refused. The database transaction is rolled back."""


def configure_logging():
    """Console logging for the server process. Tests leave the logger alone."""
    if log.handlers:
        return
    level_name = os.getenv("LOGGING", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    log.setLevel(level)
    handler = logging.StreamHandler()
    handler.setLevel(level)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    ))
    log.addHandler(handler)
    log.propagate = False


def _env_truthy(name):
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


_OPS_CATALOGS = None


def _ops_catalogs():
    global _OPS_CATALOGS
    if _OPS_CATALOGS is None:
        try:
            from funcUtils import load_ops_L10N
            _OPS_CATALOGS = load_ops_L10N()
        except (OSError, ValueError):
            _OPS_CATALOGS = {}
    return _OPS_CATALOGS


def editor_login_copy(accept_language=None):
    """Localized title, description, and the portal's existing reset link.

    The editor form itself stays in English. The new title, description,
    and forgot-password link use the operations catalogs. The link opens
    ``FT_SVR/?forgot=1``, which is the portal's reset request. The password
    is the same ``users`` row.
    """
    from funcUtils import match_accept_language, ops_html_lang

    catalogs = _ops_catalogs()
    options = list(catalogs)
    lang = match_accept_language(accept_language, options) if options else None
    if lang not in catalogs:
        lang = "US" if "US" in catalogs else (options[0] if options else None)
    loc = catalogs.get(lang) or {}
    sign_in = loc.get("EDITOR_LOGIN_TITLE") or "Sign in"
    product = article_editor_title()
    base = portal_url().rstrip("/")
    return {
        "title": f"{sign_in} — {product}",
        "description": loc.get("EDITOR_LOGIN_DESC") or "Sign in to the FamilyTrees article editor.",
        "forgot": loc.get("EDITOR_FORGOT") or "Forgot password?",
        "forgot_url": f"{base}/?forgot=1",
        "html_lang": ops_html_lang(lang) if lang else "en",
    }


def article_editor_title():
    """Document title and heading for the article editor pages.

    ``RELEASE`` is appended when it is set and not blank. An unset, empty,
    or whitespace-only value is left off so the title has no trailing space.
    """
    release = str(os.getenv("RELEASE", "") or "").strip()
    if not release:
        return EDITOR_TITLE
    return f"{EDITOR_TITLE} {release}"


def validate_table_name(table_name):
    """Accept a plain SQL identifier. Anything else is refused."""
    if not isinstance(table_name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table_name):
        raise ValueError(f"Invalid table name: {table_name!r}")
    return table_name


def require_family_id(value):
    """Integer family id, or SystemExit when the value is not numeric."""
    try:
        number = parse_family_id(value)
    except ValueError as exc:
        raise SystemExit(f"ops_artHttp requires a numeric family id. {exc}") from exc
    if number is None:
        raise SystemExit("ops_artHttp requires a numeric --family-id")
    return number


def optional_family_id(value):
    """CLI default family. Blank means the server starts with no default.

    A non-numeric value still refuses to start. A family admin's own
    ``users.family_id`` is what the editor enforces after login.
    """
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return require_family_id(value)


def parse_port(raw, default=DEFAULT_PORT, label="ART_HTTP_PORT"):
    """Return a TCP port. Invalid or out-of-range values fall back to ``default``."""
    try:
        port = int(str(raw).strip())
    except (TypeError, ValueError):
        log.warning("Invalid %s=%r; using %s", label, raw, default)
        return default
    if port < 1 or port > 65535:
        log.warning("%s %s is out of range; using %s", label, port, default)
        return default
    return port


def parse_threads(raw, default=DEFAULT_THREADS):
    try:
        threads = int(str(raw).strip())
    except (TypeError, ValueError):
        log.warning("Invalid ART_HTTP_THREADS=%r; using %s", raw, default)
        return default
    if threads < 1:
        log.warning("ART_HTTP_THREADS %s is below 1; using %s", threads, default)
        return default
    return threads


def server_settings(host=None, port=None):
    """Listen address, port, and waitress thread count.

    ``--host`` / ``--port`` win. Otherwise ``ART_HTTP_HOST`` and
    ``ART_HTTP_PORT`` are used. The defaults are ``127.0.0.1`` and ``8502``.
    """
    chosen_host = (host or "").strip() or os.getenv("ART_HTTP_HOST", "").strip() or DEFAULT_HOST
    if port is not None and str(port).strip() != "":
        raw_port = port
    else:
        raw_port = os.getenv("ART_HTTP_PORT", str(DEFAULT_PORT))
    return chosen_host, parse_port(raw_port), parse_threads(os.getenv("ART_HTTP_THREADS", "1"))


def build_parser():
    parser = argparse.ArgumentParser(description="HTTP article batch editor for one family")
    parser.add_argument(
        "--db",
        type=str,
        help="Ignored. The editor uses the PostgreSQL connection from the environment.",
    )
    parser.add_argument("--table", type=str, help="Article table name")
    parser.add_argument(
        "--family-id",
        "--family_id",
        dest="family_id",
        default=None,
        help=(
            "Optional starting family for a platform admin. "
            "A family admin is always limited to users.family_id."
        ),
    )
    parser.add_argument(
        "--host",
        default=None,
        help=f"Listen address (default {DEFAULT_HOST}, or ART_HTTP_HOST)",
    )
    parser.add_argument(
        "--port",
        default=None,
        help=f"Listen port (default {DEFAULT_PORT}, or ART_HTTP_PORT)",
    )
    parser.add_argument(
        "--dev",
        action="store_true",
        help="Run Flask's development server with the debugger and reloader. Not for production.",
    )
    return parser


def timestamp_now(clock=None):
    """Local timestamp in the desktop editor's format."""
    moment = clock or datetime.datetime.now()
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def format_cell(value):
    """Render a database value the way the grid displays it."""
    if value is None:
        return ""
    if isinstance(value, datetime.datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, datetime.date):
        return value.strftime("%Y-%m-%d")
    return str(value)


def row_key_for_id(article_id):
    return f"id-{int(article_id)}"


def new_row_key():
    return "new-" + uuid.uuid4().hex


def count_warning(db_count, editor_count, family_id):
    """Same text the desktop editor prints when the two counts diverge."""
    if int(db_count) != int(editor_count):
        return (
            f"Warning: family {family_id} has {db_count} rows "
            f"in the database and {editor_count} in the editor"
        )
    return None


def load_columns(table):
    """Column name and PostgreSQL data type, in table order.

    An empty list means the table is not in the current schema.
    """
    quote_ident(table)
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = %s
            ORDER BY ordinal_position
            """,
            (table,),
        ).fetchall()
    return [{"name": row["column_name"], "data_type": row["data_type"]} for row in rows]


def _writable_names(columns):
    return [column["name"] for column in columns if column["name"] != "id"]


def _kinds(columns):
    return {column["name"]: column["data_type"] for column in columns}


def build_new_row(columns, family_id, stamp=None):
    """One unsaved row, using the desktop editor's defaults."""
    stamp = stamp or timestamp_now()
    row = {"_key": new_row_key(), "id": ""}
    for column in columns:
        name = column["name"]
        if name == "id":
            continue
        if name in NEW_ARTICLE_TEXT:
            row[name] = NEW_ARTICLE_TEXT[name]
        elif name in NEW_ARTICLE_INTS:
            row[name] = str(NEW_ARTICLE_INTS[name])
        elif name in ("created_at", "updated_at"):
            row[name] = stamp
        elif name == "family_id":
            row[name] = str(int(family_id))
        else:
            row[name] = ""
    return row


def load_family_rows(table, family_id, columns):
    """Articles for this family, oldest id first, as grid strings."""
    names = [column["name"] for column in columns]
    quoted = quote_ident(table)
    with get_db_connection() as conn:
        records = conn.execute(
            f"SELECT * FROM {quoted} WHERE family_id = %s ORDER BY id ASC",
            (int(family_id),),
        ).fetchall()
    rows = []
    for record in records:
        row = {"_key": row_key_for_id(record["id"]), "id": str(int(record["id"]))}
        for name in names:
            if name == "id":
                continue
            row[name] = format_cell(record.get(name))
        row["family_id"] = str(int(family_id))
        rows.append(row)
    return rows


def count_family_rows(table, family_id):
    quoted = quote_ident(table)
    with get_db_connection() as conn:
        row = conn.execute(
            f"SELECT COUNT(*) AS n FROM {quoted} WHERE family_id = %s",
            (int(family_id),),
        ).fetchone()
    return int(row["n"])


def baseline_from_rows(rows, columns):
    """Snapshot of saved rows. New rows are not part of the snapshot."""
    names = _writable_names(columns)
    payload = []
    for row in rows:
        ident = str(row.get("id", "")).strip()
        if not ident:
            continue
        item = {"id": str(int(ident))}
        for name in names:
            item[name] = "" if row.get(name) is None else str(row.get(name))
        payload.append(item)
    return payload


def index_baseline(baseline):
    return {str(item["id"]): item for item in baseline}


def row_content_changed(row, baseline_row):
    """True when a stored field other than the stamp or family id changed.

    A missing snapshot counts as a change so a posted id is still checked
    against the family instead of being skipped as clean.
    """
    if baseline_row is None:
        return True
    names = set(baseline_row) | set(row)
    for name in names:
        if name in STAMP_IGNORED or name.startswith("_"):
            continue
        if str(row.get(name, "")) != str(baseline_row.get(name, "")):
            return True
    return False


def editor_is_dirty(rows, baseline_by_id, pending_delete):
    """True when Save would write something."""
    if pending_delete:
        return True
    for row in rows:
        if not str(row.get("id", "")).strip():
            return True
        if row_content_changed(row, baseline_by_id.get(str(row["id"]))):
            return True
    return False


def apply_stamps(rows, baseline_by_id, family_id, now):
    """Pin every row to this family and stamp rows whose content changed."""
    pinned = str(int(family_id))
    for row in rows:
        row["family_id"] = pinned
        ident = str(row.get("id", "")).strip()
        if ident:
            reference = baseline_by_id.get(ident)
            changed = row_content_changed(row, reference)
        else:
            changed = _new_row_content_changed(row)
        if changed and "updated_at" in row:
            row["updated_at"] = now
    return rows


def _new_row_content_changed(row):
    """True when a new row's fields differ from the Add Record defaults."""
    for name, expected in NEW_ARTICLE_TEXT.items():
        if name in row and str(row.get(name, "")) != expected:
            return True
    for name, expected in NEW_ARTICLE_INTS.items():
        if name in row and str(row.get(name, "")).strip() != str(expected):
            return True
    return False


def parse_baseline(raw, columns):
    """Decode the hidden snapshot. Raises EditorError when it is not a row list."""
    if raw is None or str(raw).strip() == "":
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise EditorError(SNAPSHOT_ERROR) from exc
    if not isinstance(data, list):
        raise EditorError(SNAPSHOT_ERROR)
    names = _writable_names(columns)
    parsed = []
    for item in data:
        if not isinstance(item, dict):
            raise EditorError(SNAPSHOT_ERROR)
        ident = str(item.get("id", "")).strip()
        if not ident:
            continue
        if not re.fullmatch(r"[+-]?\d+", ident):
            raise EditorError(SNAPSHOT_ERROR)
        row = {"id": str(int(ident))}
        for name in names:
            value = item.get(name, "")
            row[name] = "" if value is None else str(value)
        parsed.append(row)
    return parsed


def parse_posted_rows(form, columns):
    """Rebuild the grid from the submitted form."""
    names = _writable_names(columns)
    rows = []
    seen_keys = set()
    for key in form.getlist("row_key"):
        if not KEY_RE.fullmatch(key):
            raise EditorError(f"Invalid row key: {key!r}")
        if key in seen_keys:
            raise EditorError(f"Row {key} is listed twice. Refresh and try again.")
        seen_keys.add(key)
        raw_id = str(form.get(f"id-{key}", "")).strip()
        if raw_id:
            if not re.fullmatch(r"[+-]?\d+", raw_id):
                raise EditorError(f"Article id must be an integer, got {raw_id!r}")
            article_id = str(int(raw_id))
        else:
            article_id = ""
        row = {"_key": key, "id": article_id}
        for name in names:
            row[name] = form.get(f"{name}-{key}", "")
            if row[name] is None:
                row[name] = ""
        rows.append(row)
    return rows


def parse_pending_delete(raw):
    if raw is None or str(raw).strip() == "":
        return []
    pending = []
    seen = set()
    for part in str(raw).split(","):
        piece = part.strip()
        if not piece:
            continue
        if not re.fullmatch(r"[+-]?\d+", piece):
            raise EditorError(f"Article id must be an integer, got {piece!r}")
        ident = str(int(piece))
        if ident not in seen:
            pending.append(ident)
            seen.add(ident)
    return pending


def checked_row_keys(form):
    """Checkbox values that name a grid row. Anything else is ignored."""
    chosen = []
    seen = set()
    for key in form.getlist("selected"):
        if not KEY_RE.fullmatch(str(key)) or key in seen:
            continue
        chosen.append(key)
        seen.add(key)
    return chosen


def rows_by_keys(rows, keys):
    """Grid rows whose ``_key`` is in ``keys``, in grid order."""
    chosen = set(keys)
    return [row for row in rows if row.get("_key") in chosen]


def posted_action(form):
    """Editor command. An explicit button wins over the Enter sentinel.

    The sentinel is the form's first submit button, so Enter cannot activate
    Save Changes. A click sends Save, Add, Delete, or Refresh. If a browser
    also includes the sentinel, the explicit command is the one that runs.
    """
    actions = [str(value) for value in form.getlist("action")]
    for name in ("save", "add", "delete", "refresh"):
        if name in actions:
            return name
    if IMPLICIT_ACTION in actions:
        return IMPLICIT_ACTION
    return actions[0] if actions else ""


def drop_selected(rows, selected, pending):
    """Remove selected keys from the grid. Saved ids stay pending until Save."""
    chosen = set(selected)
    kept = []
    pending_ids = list(pending)
    seen = set(pending_ids)
    for row in rows:
        if row["_key"] not in chosen:
            kept.append(row)
            continue
        ident = str(row.get("id", "")).strip()
        if ident and ident not in seen:
            pending_ids.append(ident)
            seen.add(ident)
    return kept, pending_ids


def _coerce_integer(column, text, data_type):
    stripped = str(text).strip()
    if stripped == "":
        if column in BLANK_INT_AS_ZERO:
            return 0
        return None
    if not re.fullmatch(r"[+-]?\d+", stripped):
        raise EditorError(f"{column} must be an integer, got {text!r}")
    value = int(stripped)
    low, high = INTEGER_RANGES.get(data_type, INTEGER_RANGES["integer"])
    if value < low or value > high:
        raise EditorError(f"{column} must be an integer, got {text!r}")
    return value


def _coerce_timestamp(column, text):
    stripped = str(text).strip()
    if stripped == "":
        return None
    if not TIMESTAMP_RE.fullmatch(stripped):
        raise EditorError(
            f"{column} must be a timestamp (YYYY-MM-DD HH:MM:SS), got {text!r}"
        )
    head = stripped[:19].replace("T", " ")
    try:
        datetime.datetime.strptime(head, "%Y-%m-%d %H:%M:%S")
    except ValueError as exc:
        raise EditorError(
            f"{column} must be a timestamp (YYYY-MM-DD HH:MM:SS), got {text!r}"
        ) from exc
    return stripped.replace("T", " ")


def coerce_cell(column, text, data_type):
    """Convert one grid string to the value written to PostgreSQL."""
    if data_type in INTEGER_TYPES:
        return _coerce_integer(column, text, data_type)
    if data_type.startswith("timestamp") or data_type == "date":
        return _coerce_timestamp(column, text)
    return "" if text is None else str(text)


def _pairs_for_write(row, columns, family_id):
    kinds = _kinds(columns)
    pairs = []
    for name in _writable_names(columns):
        if name == "family_id":
            pairs.append((name, int(family_id)))
            continue
        pairs.append((name, coerce_cell(name, row.get(name, ""), kinds.get(name, "text"))))
    return pairs


def _normalize_article_id(raw):
    text = str(raw).strip()
    if not text or not re.fullmatch(r"[+-]?\d+", text):
        raise EditorError(f"Article id must be an integer, got {raw!r}")
    return int(text)


def reject_conflicting_rows(rows, pending_delete):
    """Refuse a grid that lists one id twice, or both keeps and deletes it."""
    seen_ids = set()
    for row in rows:
        ident = str(row.get("id", "")).strip()
        if not ident:
            continue
        if ident in seen_ids:
            raise EditorError(f"Article {ident} is listed twice. Refresh and try again.")
        seen_ids.add(ident)
    overlap = seen_ids & set(pending_delete)
    if overlap:
        listed = ", ".join(sorted(overlap, key=int))
        raise EditorError(f"Article {listed} is both edited and deleted. Refresh and try again.")


def commit_editor(table, family_id, columns, rows, pending_delete, baseline):
    """Write ``rows`` and the staged deletions in one transaction.

    The save action passes only the checked rows. Unchecked rows must be
    left out by the caller so their posted cells are not written. Staged
    deletions are still applied. Returns the desktop editor's count warning,
    or None when the counts match. Raises EditorError when a value is invalid
    or a row is outside this family. The caller sees no partial write.
    """
    baseline_by_id = index_baseline(baseline)
    if not editor_is_dirty(rows, baseline_by_id, pending_delete):
        return None
    reject_conflicting_rows(rows, pending_delete)

    prepared = []
    for row in rows:
        ident = str(row.get("id", "")).strip()
        if ident and not row_content_changed(row, baseline_by_id.get(ident)):
            continue
        prepared.append((ident, _pairs_for_write(row, columns, family_id)))

    quoted = quote_ident(table)
    family = int(family_id)
    try:
        with get_db_connection() as conn:
            for ident in pending_delete:
                _delete_owned(conn, quoted, int(ident), family)
            for ident, pairs in prepared:
                if ident:
                    _update_owned(conn, quoted, int(ident), family, pairs)
                else:
                    _insert_row(conn, quoted, pairs)
    except EditorError:
        raise
    except DatabaseError as exc:
        log.error("Save failed for family_id=%s: %s", family, exc)
        raise EditorError(f"Save Error: {exc}") from exc

    try:
        visible = load_family_rows(table, family, columns)
        warning = verify_saved_count(table, family, len(visible))
    except DatabaseError as exc:
        log.error("Saved family_id=%s but the row count failed: %s", family, exc)
        return f"Saved, but the row count could not be checked: {exc}"
    return warning


def verify_saved_count(table, family_id, editor_count):
    """Return the desktop warning when ``editor_count`` disagrees with PostgreSQL."""
    return count_warning(count_family_rows(table, family_id), editor_count, family_id)


def _lock_article(conn, quoted, article_id):
    return conn.execute(
        f"SELECT id, family_id FROM {quoted} WHERE id = %s FOR UPDATE",
        (article_id,),
    ).fetchone()


def _delete_owned(conn, quoted, article_id, family_id):
    owned = _lock_article(conn, quoted, article_id)
    if owned is None:
        return
    if owned["family_id"] != family_id:
        raise EditorError(
            f"Article {article_id} belongs to family {owned['family_id']}, not {family_id}."
        )
    conn.execute(
        f"DELETE FROM {quoted} WHERE id = %s AND family_id = %s",
        (article_id, family_id),
    )


def _update_owned(conn, quoted, article_id, family_id, pairs):
    owned = _lock_article(conn, quoted, article_id)
    if owned is None or owned["family_id"] != family_id:
        other = owned["family_id"] if owned else None
        if other is None:
            raise EditorError(f"Article {article_id} is not in family {family_id}.")
        raise EditorError(
            f"Article {article_id} belongs to family {other}, not {family_id}."
        )
    assignments = ", ".join(f"{quote_ident(name)} = %s" for name, _value in pairs)
    conn.execute(
        f"UPDATE {quoted} SET {assignments} WHERE id = %s AND family_id = %s",
        tuple(value for _name, value in pairs) + (article_id, family_id),
    )


def _insert_row(conn, quoted, pairs):
    names = [name for name, _value in pairs]
    conn.execute(
        f"INSERT INTO {quoted} ({', '.join(quote_ident(name) for name in names)}) "
        f"VALUES ({', '.join('%s' for _name in names)})",
        tuple(value for _name, value in pairs),
    )


def state_legend():
    """Review integers stored in ``is_censored``. ``all`` is a filter, not a state."""
    order = ("pending", "approved", "action_taken", "rejected", "ignored")
    return [(name, Article_State[name]) for name in order if name in Article_State]


def category_choices():
    return [value for value in Article_Categories.values() if value != "all"]


def column_view(columns):
    view = []
    for column in columns:
        name = column["name"]
        view.append({
            "name": name,
            "data_type": column["data_type"],
            "readonly": name in READONLY_COLUMNS,
            "multiline": name in MULTILINE_COLUMNS,
        })
    return view


def _admin_roles():
    return (dbm.User_State["p_admin"], dbm.User_State["f_admin"])


def role_label(role):
    if role == dbm.User_State["p_admin"]:
        return "platform admin"
    if role == dbm.User_State["f_admin"]:
        return "family admin"
    return "member"


def _role_number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def authenticate_editor(email, password):
    """Sign in a platform admin or a family admin.

    Returns ``(identity, None)`` or ``(None, reason)``. ``reason`` is
    ``required``, ``limited``, or ``denied``. A family member and a bad
    password share ``denied`` so the page does not reveal which accounts
    may use this editor. Empty fields do not count as an attempt.
    """
    if not isinstance(email, str) or not isinstance(password, str):
        return None, "required"
    if not email.strip() or not password:
        return None, "required"
    if not au.login_allowed(email):
        return None, "limited"
    try:
        identity, password_ok, is_admin = _lookup_editor_account(email, password)
    except DatabaseError as exc:
        log.error("Login failed: %s", exc)
        return None, "denied"
    if not password_ok or not is_admin or identity is None:
        au.record_auth_attempt(email, "login")
        return None, "denied"
    au.clear_auth_attempts(email, "login")
    return identity, None


def _lookup_editor_account(email, password):
    """Return ``(identity, password_ok, is_admin)`` for one email."""
    quoted = quote_ident(dbm.db_tables["users"])
    with get_db_connection() as conn:
        row = conn.execute(
            f"""
            SELECT id, email, password_hash, salt, is_admin, family_id
            FROM {quoted}
            WHERE LOWER(email) = LOWER(%s)
            """,
            (email.strip(),),
        ).fetchone()
        if row is None:
            return None, False, False
        role = _role_number(row["is_admin"])
        is_admin = role in _admin_roles()
        if not au._password_ok(password, row["salt"], row["password_hash"]):
            return None, False, is_admin
        if not is_admin:
            return None, True, False
        au._rehash_password_if_needed(
            conn.cursor(), row["id"], password, row["password_hash"],
        )
        conn.execute(
            f"UPDATE {quoted} SET updated_at = CURRENT_TIMESTAMP WHERE id = %s",
            (row["id"],),
        )
        try:
            family = parse_family_id(row["family_id"])
        except ValueError:
            family = None
        identity = {
            "user_id": int(row["id"]),
            "email": row["email"],
            "role": role,
            "family_id": family,
        }
        return identity, True, True


def current_identity():
    """Reload the signed-in admin from PostgreSQL.

    The session stores the user id. Role and ``family_id`` come from the
    current row, so a changed account or a tampered session cannot widen
    access. ``None`` means the request is not an editor admin.
    """
    if hasattr(g, "art_identity"):
        return g.art_identity
    identity = _identity_from_session()
    g.art_identity = identity
    return identity


def _session_email(stored):
    """Email stored on the editor session, or ``None`` when it is missing."""
    if not isinstance(stored, dict):
        return None
    email = stored.get("email")
    if isinstance(email, str) and email.strip():
        return email.strip()
    return None


def _logout_email():
    """Admin email to record on logout.

    Prefer the live identity. If the session is already partial or the
    account lookup fails, fall back to the email still stored on
    ``art_user``. A missing session returns ``None`` so logout can still
    clear cookies and redirect.
    """
    stored = session.get("art_user")
    email = _session_email(stored)
    try:
        identity = current_identity()
    except Exception:
        identity = None
    if identity:
        live = identity.get("email")
        if isinstance(live, str) and live.strip():
            return live.strip()
    return email


def _identity_from_session():
    stored = session.get("art_user")
    if not isinstance(stored, dict):
        return None
    user_id = stored.get("user_id")
    if isinstance(user_id, str) and user_id.isdigit():
        user_id = int(user_id)
    user = dbm.get_user(user_id) if isinstance(user_id, int) else None
    role = _role_number(user.get("is_admin")) if user else None
    if user is None or role not in _admin_roles():
        session.pop("art_user", None)
        session.pop("editor_family", None)
        return None
    try:
        family = parse_family_id(user.get("family_id"))
    except ValueError:
        family = None
    identity = {
        "user_id": int(user["id"]),
        "email": user.get("email") or "",
        "role": role,
        "family_id": family,
    }
    session["art_user"] = identity
    return identity


def _query_family_ids(sql):
    try:
        with get_db_connection() as conn:
            rows = conn.execute(sql).fetchall()
    except DatabaseError as exc:
        log.warning("Could not list family ids: %s", exc)
        return []
    numbers = []
    for row in rows:
        try:
            number = parse_family_id(row["family_id"])
        except ValueError:
            continue
        if number is not None:
            numbers.append(number)
    return numbers


def known_family_ids(table):
    """Family ids a platform admin can open: families plus article rows."""
    found = set(_query_family_ids(
        f"SELECT id AS family_id FROM {quote_ident(dbm.db_tables['families'])} "
        "WHERE id IS NOT NULL",
    ))
    try:
        article_table = validate_table_name(table)
    except ValueError:
        article_table = None
    if article_table:
        try:
            columns = load_columns(article_table)
        except DatabaseError:
            columns = []
        if any(column["name"] == "family_id" for column in columns):
            found.update(_query_family_ids(
                f"SELECT DISTINCT family_id FROM {quote_ident(article_table)} "
                "WHERE family_id IS NOT NULL",
            ))
    return sorted(found)


def _request_host(req):
    """Hostname without a port. ``request.host`` keeps a non-standard port."""
    raw = str(getattr(req, "host", "") or "").strip().lower()
    if raw.startswith("["):
        end = raw.find("]")
        if end > 1:
            return raw[1:end]
    return raw.split(":", 1)[0]


def editor_cookie_secure(req):
    """Whether this response's session cookie must be marked Secure.

    True when the request itself is HTTPS (``X-Forwarded-Proto``,
    ``Forwarded``, or ``CF-Visitor``), or when ``ART_HTTP_URL`` is https
    and the host is not localhost or 127.0.0.1. Local HTTP stays False.
    A Secure cookie on ``http://127.0.0.1`` is dropped, and the CSRF token
    lives in that cookie, so login fails.
    """
    if seo.request_is_https(req):
        return True
    public = editor_public_url()
    if not isinstance(public, str) or not public.lower().startswith("https://"):
        return False
    return _request_host(req) not in _LOCAL_HTTP_HOSTS


class EditorSessionInterface(SecureCookieSessionInterface):
    """Per-request Secure flag for the article editor session cookie.

    ``SESSION_COOKIE_SECURE`` stays False. This override is what production
    HTTPS uses. Forcing the config to True breaks login on local HTTP.
    """

    def get_cookie_secure(self, app):
        return editor_cookie_secure(request)


def create_app(family_id=None, table_name=None):
    """Flask app for the article editor.

    ``family_id`` is the family a platform admin sees first. Blank means
    they choose one after login. A family admin is limited to the family
    on their user row. Importing this module does not connect.
    """
    if family_id is None or (isinstance(family_id, str) and not str(family_id).strip()):
        default_family = None
    else:
        try:
            default_family = parse_family_id(family_id)
        except ValueError as exc:
            raise ValueError(f"ops_artHttp requires a numeric family id. {exc}") from exc
    table = validate_table_name(table_name or dbm.db_tables["articles"])

    app = Flask(
        "ops_artHttp",
        template_folder=os.path.join(_ROOT, "templates"),
        static_folder=os.path.join(_ROOT, "static"),
    )
    app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY") or os.urandom(24).hex()
    app.config["WTF_CSRF_TIME_LIMIT"] = None
    # Leave this False. EditorSessionInterface.get_cookie_secure decides.
    # The CSRF token lives in the session cookie. Secure=True on a real
    # HTTP response (local http://127.0.0.1, or a tunnel request the check
    # misreads) makes the browser drop the cookie and login fails.
    # Do not "simplify" this back to True.
    app.config["SESSION_COOKIE_SECURE"] = False
    app.session_interface = EditorSessionInterface()
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["FAMILY_ID"] = default_family
    app.config["ARTICLE_TABLE"] = table

    @app.context_processor
    def inject_editor_title():
        try:
            accept = request.headers.get("Accept-Language")
            path = request.path or "/login"
        except RuntimeError:
            accept = None
            path = "/login"
        copy = editor_login_copy(accept)
        origin = editor_public_url().rstrip("/")
        cover = os.path.join(_ROOT, "static", "og-cover.png")
        og_image = origin + "/static/og-cover.png" if os.path.isfile(cover) else ""
        journal = journal_public_url().rstrip("/")
        login_url = origin + "/login"
        return {
            "editor_title": article_editor_title(),
            "login_title": copy["title"],
            "login_description": copy["description"],
            "forgot_label": copy["forgot"],
            "forgot_url": copy["forgot_url"],
            "login_lang": copy["html_lang"],
            "editor_canonical": origin + path,
            "editor_og_image": og_image,
            "editor_structured_data": seo.editor_login_json_ld(
                article_editor_title(),
                copy["description"],
                login_url,
                og_image or None,
            ),
            "journal_privacy_url": journal + "/privacy",
            "journal_contact_url": journal + "/contact",
        }

    @app.before_request
    def redirect_public_http_to_https():
        # GET/HEAD only. Login is a POST; a 301 can drop that body.
        target = seo.https_redirect_url(request, editor_public_url())
        if target:
            return redirect(target, code=301)
        return None

    @app.after_request
    def add_security_headers(response):
        return seo.apply_public_security_headers(response, request, site="editor")

    def render_editor(
        rows, baseline, pending, messages, status_code=200, columns=None,
        baseline_raw=None, identity=None, active_family=None, selected=None,
    ):
        columns = columns or []
        indexed = index_baseline(baseline)
        dirty = editor_is_dirty(rows, indexed, pending)
        selected_keys = [] if selected is None else list(selected)
        if baseline_raw is None:
            baseline_raw = json.dumps(baseline, separators=(",", ":"))
        platform = bool(identity and identity["role"] == dbm.User_State["p_admin"])
        body = render_template(
            "art_batch.html",
            family_id=active_family,
            table_name=table,
            db_target=config.describe(),
            columns=column_view(columns),
            rows=rows,
            baseline_json=baseline_raw,
            pending_delete=",".join(pending),
            pending=pending,
            dirty=dirty,
            messages=messages,
            categories=category_choices(),
            states=state_legend(),
            row_count=len(rows),
            selected_keys=selected_keys,
            platform_admin=platform,
            user_email=identity["email"] if identity else "",
            role_label=role_label(identity["role"]) if identity else "",
            family_choices=known_family_ids(table) if platform else [],
        )
        response = app.response_class(body, status=status_code, mimetype="text/html")
        response.headers["Cache-Control"] = "no-store"
        return response

    def load_editor():
        columns = load_columns(table)
        if not columns:
            return None, MISSING_TABLE.format(table=table)
        if not any(column["name"] == "family_id" for column in columns):
            return None, f"{table} has no family_id column."
        return columns, None

    def stored_editor_family():
        current = session.get("editor_family", default_family)
        if isinstance(current, bool) or not isinstance(current, int):
            current = default_family
        if isinstance(current, bool) or not isinstance(current, int):
            return None
        return current

    def scope():
        """Return ``(identity, family, problem)`` for this request.

        A family admin's family always comes from the user row. A platform
        admin may pass ``editor_family``. An invalid value does not change
        the family they already had open.
        """
        identity = current_identity()
        if identity is None:
            return None, None, "anonymous"
        if identity["role"] == dbm.User_State["f_admin"]:
            if identity["family_id"] is None:
                return identity, None, "no-family"
            return identity, identity["family_id"], None
        raw = request.values.get("editor_family")
        if raw is not None and str(raw).strip() != "":
            try:
                chosen = parse_family_id(raw)
            except ValueError:
                return identity, stored_editor_family(), "invalid"
            if chosen is None:
                return identity, stored_editor_family(), "invalid"
            session["editor_family"] = chosen
            return identity, chosen, None
        return identity, stored_editor_family(), None

    def reload_page(messages, status_code, identity, active_family):
        try:
            columns, problem = load_editor()
        except DatabaseError as exc:
            log.error("Database error opening %s: %s", table, exc)
            return render_editor(
                [], [], [], [("error", f"Database Error: {exc}")], 500,
                identity=identity, active_family=active_family,
            )
        if problem:
            code = 500 if "missing" in problem else 400
            return render_editor(
                [], [], [], [("error", problem)], code,
                identity=identity, active_family=active_family,
            )
        try:
            rows = load_family_rows(table, active_family, columns)
        except DatabaseError as exc:
            log.error("Database error loading family_id=%s: %s", active_family, exc)
            return render_editor(
                [], [], [], [("error", f"Database Error: {exc}")], 500, columns,
                identity=identity, active_family=active_family,
            )
        baseline = baseline_from_rows(rows, columns)
        return render_editor(
            rows, baseline, [], messages, status_code, columns,
            identity=identity, active_family=active_family,
        )

    def choose_or_refuse(identity, active_family, problem, action=""):
        """Page when this request must not read or write a family grid."""
        if problem == "no-family":
            return render_editor(
                [], [], [], [("error", NO_FAMILY)], 403,
                identity=identity, active_family=None,
            )
        if problem == "invalid" and active_family is None:
            return render_editor(
                [], [], [], [("error", FAMILY_INTEGER), ("info", CHOOSE_FAMILY)], 400,
                identity=identity, active_family=None,
            )
        if problem == "invalid":
            return reload_page(
                [("error", FAMILY_INTEGER)], 400, identity, active_family,
            )
        if active_family is None:
            code = 200 if request.method == "GET" or action == "refresh" else 400
            return render_editor(
                [], [], [], [("info", CHOOSE_FAMILY)], code,
                identity=identity, active_family=None,
            )
        return None

    @app.before_request
    def require_login():
        # Registered before CSRFProtect so a missing session is 401, not a
        # CSRF 400. Login and logout stay open; logout still needs the token.
        # robots.txt, sitemap.xml, favicon, and static files are public. An
        # unmatched path has no endpoint: let it through so the client gets
        # 404, not a redirect to /login. CSRF skips a missing endpoint on its own.
        if request.endpoint is None or request.endpoint in OPEN_ENDPOINTS:
            return None
        if current_identity() is None:
            if request.method == "GET":
                return redirect(url_for("login"))
            return app.response_class(AUTH_REQUIRED, status=401, mimetype="text/plain")
        return None

    CSRFProtect(app)

    @app.get("/robots.txt")
    def robots_txt():
        body = seo.editor_robots_txt()
        response = app.response_class(body, mimetype="text/plain")
        response.headers["Cache-Control"] = "public, max-age=300"
        return response

    @app.get("/sitemap.xml")
    def sitemap_xml():
        body = seo.sitemap_xml(seo.editor_sitemap_entries())
        response = app.response_class(body, mimetype="application/xml")
        response.headers["Cache-Control"] = "public, max-age=300"
        return response

    @app.get("/favicon.ico")
    def favicon():
        response = send_from_directory(
            app.static_folder, "favicon.ico", mimetype="image/x-icon",
        )
        response.headers["Cache-Control"] = "public, max-age=86400"
        return response

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_identity() is not None:
            return redirect(url_for("index"))
        messages = []
        if request.method == "POST":
            email = request.form.get("email", "")
            password = request.form.get("password", "")
            identity, reason = authenticate_editor(email, password)
            if identity is None:
                text = {
                    "required": LOGIN_REQUIRED,
                    "limited": LOGIN_LIMITED,
                }.get(reason, LOGIN_DENIED)
                messages.append(("error", text))
            else:
                session.clear()
                g.art_identity = identity
                session["art_user"] = identity
                if identity["role"] == dbm.User_State["p_admin"] and stored_editor_family() is not None:
                    session["editor_family"] = stored_editor_family()
                fu.log_activity(identity.get("email") or email, "login", editor_public_url())
                return redirect(url_for("index"))
        body = render_template("art_batch_login.html", messages=messages)
        response = app.response_class(body, status=200, mimetype="text/html")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/logout")
    def logout():
        email = _logout_email()
        if email:
            fu.log_activity(email, "logout", editor_public_url())
        session.clear()
        g.art_identity = None
        return redirect(url_for("login"))

    @app.get("/")
    def index():
        identity, active_family, problem = scope()
        refused = choose_or_refuse(identity, active_family, problem)
        if refused is not None:
            return refused
        return reload_page([], 200, identity, active_family)

    @app.post("/")
    def edit():
        action = posted_action(request.form)
        identity, active_family, problem = scope()
        refused = choose_or_refuse(identity, active_family, problem, action)
        if refused is not None:
            return refused
        if action == "refresh":
            return reload_page([], 200, identity, active_family)
        try:
            columns, problem = load_editor()
        except DatabaseError as exc:
            log.error("Database error opening %s: %s", table, exc)
            return render_editor(
                [], [], [], [("error", f"Database Error: {exc}")], 500,
                identity=identity, active_family=active_family,
            )
        if problem:
            return render_editor(
                [], [], [], [("error", problem)], 500,
                identity=identity, active_family=active_family,
            )

        raw_baseline = request.form.get("baseline", "")
        try:
            rows = parse_posted_rows(request.form, columns)
            pending = parse_pending_delete(request.form.get("pending_delete", ""))
            baseline = parse_baseline(raw_baseline, columns)
        except EditorError as exc:
            posted_rows = []
            try:
                posted_rows = parse_posted_rows(request.form, columns)
            except EditorError:
                posted_rows = []
            return render_editor(
                posted_rows, [], [], [("error", str(exc))], 400, columns,
                baseline_raw=raw_baseline, identity=identity, active_family=active_family,
            )

        # Checked rows are the only inserts and updates Save Changes writes.
        # Add Record checks the new row so the usual Add-then-Save path inserts
        # it; unchecking the row leaves it on the page and out of PostgreSQL.
        # Delete has already removed its rows from the grid and listed their
        # ids in pending_delete, so those deletions still commit when no
        # checkbox remains. A successful save reloads from PostgreSQL, which
        # drops unchecked edits from the page. They are not written.
        selected = checked_row_keys(request.form)
        messages = []
        if action == "add":
            new_row = build_new_row(columns, active_family)
            rows.append(new_row)
            if new_row["_key"] not in selected:
                selected.append(new_row["_key"])
        elif action == "delete":
            if not selected:
                messages.append(("info", NO_SELECTION))
            else:
                before = (len(rows), len(pending))
                rows, pending = drop_selected(rows, selected, pending)
                if (len(rows), len(pending)) == before:
                    messages.append(("info", NO_SELECTION))
                kept = {row["_key"] for row in rows}
                selected = [key for key in selected if key in kept]
        elif action == "save":
            try:
                reject_conflicting_rows(rows, pending)
            except EditorError as exc:
                return render_editor(
                    rows, baseline, pending, [("error", str(exc))], 400, columns,
                    identity=identity, active_family=active_family, selected=selected,
                )
            chosen = rows_by_keys(rows, selected)
            indexed = index_baseline(baseline)
            for row in rows:
                row["family_id"] = str(int(active_family))
            apply_stamps(chosen, indexed, active_family, timestamp_now())
            if not editor_is_dirty(chosen, indexed, pending):
                if editor_is_dirty(rows, indexed, []):
                    messages.append(("info", NO_SELECTED_CHANGES))
                else:
                    messages.append(("info", NO_CHANGES))
                return render_editor(
                    rows, baseline, pending, messages, 200, columns,
                    identity=identity, active_family=active_family, selected=selected,
                )
            try:
                warning = commit_editor(
                    table, active_family, columns, chosen, pending, baseline,
                )
            except EditorError as exc:
                return render_editor(
                    rows, baseline, pending, [("error", str(exc))], 400, columns,
                    identity=identity, active_family=active_family, selected=selected,
                )
            flash(f"Saved changes for family_id {active_family}.", "success")
            if warning:
                flash(warning, "warning")
                log.warning(warning)
            omitted = [row for row in rows if row.get("_key") not in set(selected)]
            if editor_is_dirty(omitted, indexed, []):
                flash(UNCHECKED_LEFT, "info")
            return redirect(url_for("index"))
        elif action == IMPLICIT_ACTION:
            messages.append(("info", ENTER_DOES_NOT_SAVE))
            return render_editor(
                rows, baseline, pending, messages, 200, columns,
                identity=identity, active_family=active_family, selected=selected,
            )
        else:
            messages.append(("error", f"Unknown action: {action!r}"))
            return render_editor(
                rows, baseline, pending, messages, 400, columns,
                identity=identity, active_family=active_family, selected=selected,
            )

        apply_stamps(rows, index_baseline(baseline), active_family, timestamp_now())
        return render_editor(
            rows, baseline, pending, messages, 200, columns,
            identity=identity, active_family=active_family, selected=selected,
        )

    @app.errorhandler(CSRFError)
    def on_csrf(_exc):
        if request.endpoint == "login":
            body = render_template(
                "art_batch_login.html",
                messages=[("error", "The form expired. Refresh and try again.")],
            )
            return app.response_class(body, status=400, mimetype="text/html")
        identity = current_identity()
        active_family = None
        if identity and identity["role"] == dbm.User_State["f_admin"]:
            active_family = identity["family_id"]
        elif identity:
            active_family = stored_editor_family()
        return render_editor(
            [], [], [], [("error", "The form expired. Refresh and try again.")], 400,
            identity=identity, active_family=active_family,
        )

    return app


def serve_http(app, host, port, threads, dev):
    """Serve ``app``. ``--dev`` uses Flask; the default is waitress."""
    family = app.config["FAMILY_ID"]
    scope_text = "no default family" if family is None else f"default family_id={family}"
    public = editor_public_url()
    if dev:
        log.warning(
            "Starting article batch editor (Flask debugger) on http://%s:%s "
            "(%s, public %s). Not for production.",
            host, port, scope_text, public,
        )
        app.run(host=host, port=port, debug=True)
        return
    log.info(
        "Starting article batch editor (waitress) on http://%s:%s "
        "(%s, threads=%s, public %s)",
        host, port, scope_text, threads, public,
    )
    try:
        from waitress import serve
    except ImportError:
        log.error("waitress is not installed. Install project dependencies and retry.")
        raise
    serve(app, host=host, port=port, threads=threads)


def main(argv=None):
    args = build_parser().parse_args(argv)
    family_id = optional_family_id(args.family_id)
    try:
        table_name = validate_table_name(args.table or dbm.db_tables["articles"])
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    configure_logging()
    dbm.init_db()
    app = create_app(family_id, table_name)
    host, port, threads = server_settings(args.host, args.port)
    serve_http(app, host, port, threads, args.dev or _env_truthy("ART_HTTP_DEV"))


if __name__ == "__main__":
    main()
