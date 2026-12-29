"""PostgreSQL connection policy and shared database constants.

Connections are thread-local. A nested ``with get_db_connection()`` reuses
the connection the outer block opened. Rows are ``dict_row`` mappings.

Configure the server with ``DB_SVR=postgres`` plus ``DB_HOST``, ``DB_PORT``,
``DB_NAME``, ``DB_USER``, and ``DB_PASSWORD``, or set ``DATABASE_URL``.
SQLite is not a runtime backend.
"""
import logging
import os
import re
import threading

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv

import funcUtils as fu

load_dotenv(".env")

log = logging.getLogger("db_utils")
if not log.handlers:
    log_level = os.getenv("LOGGING", "WARNING").upper()
    log.setLevel(getattr(logging, log_level, logging.WARNING))
    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    console_handler.setFormatter(logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(filename)s:%(lineno)d - %(message)s"
    ))
    log.addHandler(console_handler)

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

DatabaseError = psycopg.Error
IntegrityError = psycopg.errors.IntegrityError


class DatabaseConfig:
    def __init__(self):
        self.database_url = os.getenv("DATABASE_URL", "").strip()
        self.db_svr = os.getenv("DB_SVR", "postgres").strip() or "postgres"
        self.host = os.getenv("DB_HOST", "localhost").strip() or "localhost"
        self.port = os.getenv("DB_PORT", "5432").strip() or "5432"
        self.dbname = os.getenv("DB_NAME", "ftrees").strip() or "ftrees"
        self.user = os.getenv("DB_USER", "ftrees").strip() or "ftrees"
        self.password = os.getenv("DB_PASSWORD", "")
        self.schema = os.getenv("DB_SCHEMA", "public").strip() or "public"

    @property
    def database_name(self):
        """PostgreSQL database name. Kept so ``db_utils.database_name`` still assigns it."""
        return self.dbname

    @database_name.setter
    def database_name(self, value):
        self.dbname = value

    def conninfo(self):
        """libpq connection string. ``DATABASE_URL`` wins when it is set."""
        if self.database_url:
            return self.database_url
        server = (self.db_svr or "postgres").lower()
        if server not in ("postgres", "postgresql"):
            raise RuntimeError(
                f"DB_SVR={self.db_svr!r} is not supported. "
                "fTrees uses PostgreSQL (set DB_SVR=postgres, or set DATABASE_URL)."
            )
        kwargs = {
            "host": self.host,
            "port": self.port,
            "dbname": self.dbname,
            "user": self.user,
        }
        if self.password:
            kwargs["password"] = self.password
        return psycopg.conninfo.make_conninfo(**kwargs)

    def describe(self):
        """Where new connections go, without the password."""
        if self.database_url:
            return "DATABASE_URL"
        return f"postgresql://{self.user}@{self.host}:{self.port}/{self.dbname}"


config = DatabaseConfig()

db_tables = {
    "users": os.getenv("TBL_USERS", "users"),
    "members": os.getenv("TBL_MEMBERS", "members"),
    "relations": os.getenv("TBL_RELATIONS", "relations"),
    "families": os.getenv("TBL_FAMILIES", "families"),
    "mirrors": os.getenv("TBL_MIRRORS", "mirrors"),
    "articles": os.getenv("TBL_ARTICLES", "articles"),
    "member_media": os.getenv("TBL_MEMBER_MEDIA", "member_media"),
    "link_previews": os.getenv("TBL_LINK_PREVIEWS", "link_preview_cache"),
}

Subscriber_State = {
    "active": 1,
    "pending": 0,
    "inactive": -1,
    "in_contact": -2,
    "all": 9,
}

Article_State = {
    "action_taken": 2,
    "approved": 1,
    "pending": 0,
    "rejected": -1,
    "ignored": -2,
    "all": 9,
}

Article_Categories = {
    "news": "News",
    "story": "Story",
    "events": "Events",
    "faq": "FAQ",
    "about": "About",
    "contact": "Contact",
    "feedback": "Feedback",
    "all": "all",
}

User_State = {
    "p_admin": 2,
    "f_admin": 1,
    "f_member": 0,
}

Member_Status = {
    "single": 0,
    "married": 1,
    "together": 2,
}

Member_Relation = {
    "bio": 0,
    "adopt": 1,
    "step": 2,
}

Member_Sex = {
    "male": 0,
    "female": 1,
    "inlaw-male": 2,
    "inlaw-female": 3,
}

Relation_Type = {
    "child": "child",
    "child ai": "child adopted within the family",
    "child ao": "child adopted from another family",
    "child step": "child step",
    "parent": "parent",
    "parent ai": "parent adopted within the family",
    "parent ao": "parent adopted from another family",
    "parent step": "parent step",
    "sibling": "sibling",
    "spouse": "spouse",
    "spouse cu": "spouse civil union",
    "spouse divorced": "spouse divorced",
    "spouse dp": "spouse domestic partnership",
    "spouse separated": "spouse separated",
    "other": "other",
}

USER_COLUMNS = frozenset({
    "is_admin", "family_id", "member_id", "l10n", "is_active",
})
MEMBER_COLUMNS = frozenset({
    "name", "family_id", "alias", "email", "url", "born", "born_date_precision",
    "death_date", "is_deceased", "death_date_precision",
    "sex", "gen_order", "dad_id", "mom_id",
})
MEMBER_FK_COLUMNS = frozenset({"family_id", "dad_id", "mom_id"})
RELATION_COLUMNS = frozenset({
    "original_family_id", "original_name", "partner_id", "member_id",
    "relation", "dad_name", "mom_name", "join_date", "end_date",
    "join_date_precision", "end_date_precision",
})
RELATION_FK_COLUMNS = frozenset({"original_family_id", "partner_id", "member_id"})
FAMILY_COLUMNS = frozenset({"name", "background", "url"})

NULLABLE_DATE_COLUMNS = frozenset({
    "born", "death_date", "join_date", "end_date",
    "dad_id", "mom_id", "family_id", "original_family_id", "partner_id", "member_id",
})


def quote_ident(name: str) -> str:
    """Quote a SQL identifier. Rejects anything that is not a plain name."""
    if not isinstance(name, str) or not _IDENT.fullmatch(name):
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    return '"' + name + '"'


def scalar(row):
    """First column of a dict_row, or None when the row is missing."""
    if not row:
        return None
    return next(iter(row.values()))


def nullable_fk(value):
    """Coerce the historical 0 / blank sentinel to NULL for a foreign key."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        if stripped.lstrip("-").isdigit():
            value = int(stripped)
        else:
            return value
    if isinstance(value, int):
        return value if value > 0 else None
    return value


def required_member_id(value, label):
    """Return a positive member id or raise. 0 and blanks are not members."""
    member_id = nullable_fk(value)
    if not isinstance(member_id, int):
        raise ValueError(f"{label} must be a positive member id")
    return member_id


def column_assignments(values, allowed, fk_fields=(), ignore=(), allow_null=()):
    """Build an allowlisted ``col = %s`` clause.

    Keys in ``ignore`` are skipped (for example a password that is stored in
    other columns, or an id used only to find the row). Any other key that
    is not a real column raises ValueError. None is written only for keys in
    ``allow_null`` so a death date can be cleared.
    """
    unknown = [str(key) for key in values if key not in allowed and key not in ignore]
    if unknown:
        raise ValueError("Unknown column(s): " + ", ".join(sorted(unknown)))
    fields = []
    params = []
    fk_fields = set(fk_fields)
    allow_null = set(allow_null)
    for key, value in values.items():
        if key not in allowed:
            continue
        if value is None and key not in allow_null:
            continue
        if key in fk_fields:
            value = nullable_fk(value)
        fields.append(f"{quote_ident(key)} = %s")
        params.append(value)
    return fields, params


_connections = threading.local()


def _connection_stack():
    stack = getattr(_connections, "stack", None)
    if stack is None:
        stack = []
        _connections.stack = stack
    return stack


class _ConnectionScope:
    """Context manager around one PostgreSQL connection.

    Nested ``with get_db_connection()`` calls reuse the connection already
    open on this thread. Callers that assign ``conn = get_db_connection()``
    and then ``commit()`` / ``close()`` still receive an object with those
    methods. ``__enter__`` yields the raw connection so both scopes are the
    same object.
    """

    def __init__(self, conn, owned):
        object.__setattr__(self, "_conn", conn)
        object.__setattr__(self, "_owned", owned)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_conn"), name)

    def __setattr__(self, name, value):
        if name in ("_conn", "_owned"):
            object.__setattr__(self, name, value)
            return
        setattr(object.__getattribute__(self, "_conn"), name, value)

    def __enter__(self):
        conn = object.__getattribute__(self, "_conn")
        if object.__getattribute__(self, "_owned"):
            _connection_stack().append(conn)
        return conn

    def __exit__(self, exc_type, exc, tb):
        if not object.__getattribute__(self, "_owned"):
            return False
        conn = object.__getattribute__(self, "_conn")
        stack = _connection_stack()
        if stack and stack[-1] is conn:
            stack.pop()
        try:
            if exc_type is None:
                conn.commit()
            else:
                conn.rollback()
        except DatabaseError:
            if exc_type is None:
                raise
        finally:
            if not stack:
                try:
                    conn.close()
                except DatabaseError:
                    pass
        return False


def _open_connection():
    """Open the configured database. Foreign keys are always enforced."""
    conn = psycopg.connect(config.conninfo(), row_factory=dict_row, connect_timeout=10)
    conn.execute(f"SET search_path TO {quote_ident(config.schema or 'public')}")
    conn.commit()
    return conn


def close_thread_connections():
    """Close connections left open on this thread.

    A restore replaces database objects. Any connection still sitting on the
    thread-local stack would keep talking to the old snapshot, so callers
    drop them and open a fresh connection on the next request.
    """
    stack = _connection_stack()
    while stack:
        conn = stack.pop()
        try:
            conn.close()
        except DatabaseError:
            pass


def get_db_connection():
    """Return a connection scope for the configured database.

    A nested call reuses the connection opened by the outer ``with`` block.
    """
    stack = _connection_stack()
    if stack:
        return _ConnectionScope(stack[-1], owned=False)
    return _ConnectionScope(_open_connection(), owned=True)


def get_table_columns(table: str):
    """Return column names for a table. The table name must be an identifier."""
    quote_ident(table)
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = %s
                ORDER BY ordinal_position
                """,
                (table,),
            )
            return [row["column_name"] for row in cursor.fetchall()]
    except DatabaseError as e:
        log.error(f"Database error in {fu.get_function_name()}: fetching table columns: {str(e)}")
        raise DatabaseError(f"Failed in {fu.get_function_name()}: to fetch table columns: {str(e)}")


def parse_family_id(value):
    """Integer family id, or None when the value is blank.

    ``1``, ``\"1\"``, and ``\" 01 \"`` are all ``1``. A non-numeric value
    raises ValueError. Booleans are rejected.
    """
    if isinstance(value, bool):
        raise ValueError(f"family_id must be an integer, got {value!r}")
    if value is None:
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if not text:
        return None
    if not re.fullmatch(r"[+-]?\d+", text):
        raise ValueError(f"family_id must be an integer, got {value!r}")
    return int(text)


def normalize_family_id(value):
    """Decimal text for an integer family id, or None when it is blank.

    Non-numeric values raise ValueError. Prefer ``parse_family_id`` for compares.
    """
    number = parse_family_id(value)
    if number is None:
        return None
    return str(number)


def family_ids_equal(left, right) -> bool:
    """True when both values are present and are the same integer family id."""
    try:
        expected = parse_family_id(left)
        actual = parse_family_id(right)
    except ValueError:
        return False
    return expected is not None and expected == actual


def normalize_subscriber_email(email):
    """Strip and lowercase an address. None when missing or blank."""
    if email is None or not isinstance(email, str):
        return None
    text = email.strip().lower()
    return text or None


def coerce_family_id(value):
    """Integer stored in article.family_id. Blank is None. Non-numeric raises."""
    return parse_family_id(value)


def get_total_records(table: str) -> int:
    """Return the number of rows in a table. The table name must be an identifier."""
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(f"SELECT COUNT(*) AS n FROM {quote_ident(table)}")
            result = cursor.fetchone()
            return int(scalar(result) or 0)
    except DatabaseError as e:
        log.error(f"Database error in {fu.get_function_name()}: fetching total records: {str(e)}")
        raise DatabaseError(f"Failed in {fu.get_function_name()}: to fetch total records: {str(e)}")
