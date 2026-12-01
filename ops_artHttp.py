"""HTTP editor for one family's articles.

This is the browser form of ``ops_artBatch.py``. The desktop window loads
one family's rows, edits them locally, and writes on Save. This process
does the same work as a Flask page served by waitress:

- the grid is filtered to ``--family-id``
- Add Record appends the desktop editor's default row
- Delete drops the selected rows from the page after a confirm dialog
- edited cells stamp ``updated_at`` and pin ``family_id``
- Save Changes writes inserts, updates, and deletes in one transaction
- Refresh reloads from PostgreSQL and discards unsaved edits
- a count check reports when the database and the grid disagree

Nothing is written until Save. The working copy lives in the form, so
closing the page drops unsaved edits the way closing the Qt window does.

The listen port defaults to 8502, beside Streamlit on 8501. Override it
with ``--port`` or ``ART_HTTP_PORT``. The host defaults to ``127.0.0.1``
(``--host`` or ``ART_HTTP_HOST``). There is no login, matching the desktop
editor, so leave the bind address on localhost unless you trust the network.

Launch::

    python ops_artHttp.py --family-id 1

Then open ``http://127.0.0.1:8502``. ``--dev`` (or ``ART_HTTP_DEV=1``) uses
Flask's debugger instead of waitress. ``--db`` is accepted and ignored.
``--table`` selects the article table (default ``TBL_ARTICLES``).
"""
import argparse
import datetime
import json
import logging
import os
import re
import uuid

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect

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
SNAPSHOT_ERROR = "Could not read the editor snapshot. Refresh and try again."

_ROOT = os.path.dirname(os.path.abspath(__file__))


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


def validate_table_name(table_name):
    """Accept a plain SQL identifier. Anything else is refused."""
    if not isinstance(table_name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table_name):
        raise ValueError(f"Invalid table name: {table_name!r}")
    return table_name


def require_family_id(value):
    """Integer family id, or SystemExit with the desktop editor's wording."""
    try:
        number = parse_family_id(value)
    except ValueError as exc:
        raise SystemExit(f"ops_artHttp requires a numeric family id. {exc}") from exc
    if number is None:
        raise SystemExit("ops_artHttp requires a numeric --family-id")
    return number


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
        required=True,
        help="Integer family whose articles this server may edit",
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


def commit_editor(table, family_id, columns, rows, pending_delete, baseline):
    """Write the working copy in one transaction and check the row count.

    Returns the desktop editor's count warning, or None when the counts match.
    Raises EditorError when a value is invalid or a row is outside this family.
    The caller sees no partial insert, update, or delete.
    """
    baseline_by_id = index_baseline(baseline)
    if not editor_is_dirty(rows, baseline_by_id, pending_delete):
        return None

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


def create_app(family_id, table_name=None):
    """Flask app bound to one integer family and one article table.

    Importing this module does not connect and does not require a family id.
    ``main`` validates the command line and then calls this.
    """
    try:
        family = parse_family_id(family_id)
    except ValueError as exc:
        raise ValueError(f"ops_artHttp requires a numeric family id. {exc}") from exc
    if family is None:
        raise ValueError("ops_artHttp requires a numeric --family-id")
    table = validate_table_name(table_name or dbm.db_tables["articles"])

    app = Flask("ops_artHttp", template_folder=os.path.join(_ROOT, "templates"))
    app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY") or os.urandom(24).hex()
    app.config["WTF_CSRF_TIME_LIMIT"] = None
    # The default listener is http://127.0.0.1. A Secure session cookie would
    # be dropped, and the CSRF token lives in that cookie.
    app.config["SESSION_COOKIE_SECURE"] = False
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["FAMILY_ID"] = family
    app.config["ARTICLE_TABLE"] = table
    CSRFProtect(app)

    def render_editor(rows, baseline, pending, messages, status_code=200, columns=None, baseline_raw=None):
        columns = columns or []
        indexed = index_baseline(baseline)
        dirty = editor_is_dirty(rows, indexed, pending)
        if baseline_raw is None:
            baseline_raw = json.dumps(baseline, separators=(",", ":"))
        body = render_template(
            "art_batch.html",
            family_id=family,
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

    def reload_page(messages, status_code=200):
        try:
            columns, problem = load_editor()
        except DatabaseError as exc:
            log.error("Database error opening %s: %s", table, exc)
            return render_editor([], [], [], [("error", f"Database Error: {exc}")], 500)
        if problem:
            code = 500 if "missing" in problem else 400
            return render_editor([], [], [], [("error", problem)], code)
        try:
            rows = load_family_rows(table, family, columns)
        except DatabaseError as exc:
            log.error("Database error loading family_id=%s: %s", family, exc)
            return render_editor([], [], [], [("error", f"Database Error: {exc}")], 500, columns)
        baseline = baseline_from_rows(rows, columns)
        return render_editor(rows, baseline, [], messages, status_code, columns)

    @app.get("/")
    def index():
        messages = []
        return reload_page(messages)

    @app.post("/")
    def edit():
        action = request.form.get("action", "")
        if action == "refresh":
            return reload_page([])
        try:
            columns, problem = load_editor()
        except DatabaseError as exc:
            log.error("Database error opening %s: %s", table, exc)
            return render_editor([], [], [], [("error", f"Database Error: {exc}")], 500)
        if problem:
            return render_editor([], [], [], [("error", problem)], 500)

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
                posted_rows, [], [], [("error", str(exc))], 400, columns, baseline_raw=raw_baseline,
            )

        messages = []
        if action == "add":
            rows.append(build_new_row(columns, family))
        elif action == "delete":
            selected = request.form.getlist("selected")
            if not selected:
                messages.append(("info", NO_SELECTION))
            else:
                before = (len(rows), len(pending))
                rows, pending = drop_selected(rows, selected, pending)
                if (len(rows), len(pending)) == before:
                    messages.append(("info", NO_SELECTION))
        elif action == "save":
            now = timestamp_now()
            apply_stamps(rows, index_baseline(baseline), family, now)
            if not editor_is_dirty(rows, index_baseline(baseline), pending):
                messages.append(("info", "No changes to save."))
                return render_editor(rows, baseline, pending, messages, 200, columns)
            try:
                warning = commit_editor(table, family, columns, rows, pending, baseline)
            except EditorError as exc:
                return render_editor(rows, baseline, pending, [("error", str(exc))], 400, columns)
            flash(f"Saved changes for family_id {family}.", "success")
            if warning:
                flash(warning, "warning")
                log.warning(warning)
            return redirect(url_for("index"))
        else:
            messages.append(("error", f"Unknown action: {action!r}"))
            return render_editor(rows, baseline, pending, messages, 400, columns)

        apply_stamps(rows, index_baseline(baseline), family, timestamp_now())
        return render_editor(rows, baseline, pending, messages, 200, columns)

    @app.errorhandler(CSRFError)
    def on_csrf(_exc):
        return render_editor(
            [], [], [], [("error", "The form expired. Refresh and try again.")], 400,
        )

    return app


def serve_http(app, host, port, threads, dev):
    """Serve ``app``. ``--dev`` uses Flask; the default is waitress."""
    family = app.config["FAMILY_ID"]
    if dev:
        log.warning(
            "Starting article batch editor (Flask debugger) on http://%s:%s "
            "for family_id=%s. Not for production.",
            host, port, family,
        )
        app.run(host=host, port=port, debug=True)
        return
    log.info(
        "Starting article batch editor (waitress) on http://%s:%s "
        "for family_id=%s (threads=%s)",
        host, port, family, threads,
    )
    try:
        from waitress import serve
    except ImportError:
        log.error("waitress is not installed. Install project dependencies and retry.")
        raise
    serve(app, host=host, port=port, threads=threads)


def main(argv=None):
    args = build_parser().parse_args(argv)
    family_id = require_family_id(args.family_id)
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
