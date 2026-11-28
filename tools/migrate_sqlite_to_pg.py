#!/usr/bin/env python3
"""Load an existing SQLite family.db into PostgreSQL.

The target comes from the environment (``DB_SVR=postgres`` plus host, port,
database, user, and password, or ``DATABASE_URL``). The script creates the
PostgreSQL schema with ``init_db()`` when it is missing.

A table that already has rows is left alone. An empty table is loaded.
Row counts are printed for every application table. The process exits 1
when a SQLite count and a PostgreSQL count disagree.

Date mapping:

- members.died ``0000-00-00`` -> death_date NULL, is_deceased false, precision unknown
- members.died ``0000-01-01`` (and ``0`` / the literal tokens) -> NULL, true, unknown
- members.died real date -> that date, true, exact
- members.died ``YYYY`` -> January 1 of that year, true, year
- members.died ``YYYY-MM`` -> NULL, true, unknown (month dropped; ambiguous)
- members.died anything else -> NULL, false, unknown
- members.born, relations.join_date, relations.end_date, mirrors.Born,
  mirrors.Married: both sentinels and ``0`` become NULL / unknown. A real
  date stays exact. A year stays January 1 / year. ``YYYY-MM`` becomes NULL
  (month dropped; ambiguous).
- mirrors.Died uses the same death mapping except both sentinels, including
  the column default ``0000-01-01``, become NULL / not deceased / unknown.
  That default is shared with Born and Married, so a default row is not
  marked deceased.
"""
import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from db_connection import config, db_tables, get_db_connection, quote_ident  # noqa: E402
from db_dates import death_from_legacy, mirror_death_from_legacy, plain_date_from_legacy  # noqa: E402
from db_schema import init_db, sync_id_sequence  # noqa: E402

APP_TABLES = (
    "families",
    "users",
    "members",
    "relations",
    "articles",
    "mirrors",
    "password_reset_tokens",
    "login_attempts",
)

POLICY = """
Sentinel policy
  members.died 0000-00-00 -> NULL, is_deceased false, unknown (alive, date unknown)
  members.died 0000-01-01, 0, YYYY, YYYY-MM, YYYY-MM-DD tokens -> NULL, true, unknown
  members.died YYYY-MM (a real month) -> NULL, true, unknown; month dropped (ambiguous)
  members.died YYYY -> Jan 1, true, year
  members.died YYYY-MM-DD -> that date, true, exact
  members.died other text -> NULL, false, unknown
  members.born, relations.join_date, relations.end_date, mirrors.Born, mirrors.Married
    both 0000-00-00 and 0000-01-01 -> NULL, precision unknown (no death flag)
    0000-01-01 on these columns is ambiguous: it is not "deceased"
    YYYY-MM -> NULL, unknown; month dropped (ambiguous)
  mirrors.Died
    real date/year -> deceased, as members.died
    0000-00-00 and 0000-01-01 -> NULL, is_deceased false, unknown
    ambiguous: Died's default is 0000-01-01, the same default as Born and Married,
    so a default mirror row is not marked deceased
""".strip()


def _sqlite_columns(conn, table):
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def _sqlite_count(conn, table):
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone():
        return None
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _pg_count(conn, table):
    row = conn.execute(
        f"SELECT COUNT(*) AS n FROM {quote_ident(table)}"
    ).fetchone()
    return int(row["n"])


def _insert(conn, table, columns, values):
    cols = ", ".join(quote_ident(name) for name in columns)
    placeholders = ", ".join(["%s"] * len(columns))
    conn.execute(
        f"INSERT INTO {quote_ident(table)} ({cols}) VALUES ({placeholders})",
        values,
    )


def _ids(conn, table):
    return {row["id"] for row in conn.execute(f"SELECT id FROM {quote_ident(table)}")}


def _load_plain(sqlite_conn, pg, table, columns):
    rows = sqlite_conn.execute(f"SELECT * FROM {table}").fetchall()
    for row in rows:
        _insert(pg, table, columns, [row[name] for name in columns])
    return len(rows)


def _load_members(sqlite_conn, pg, notes):
    table = db_tables["members"]
    rows = sqlite_conn.execute("SELECT * FROM members").fetchall()
    pending = []
    for row in rows:
        death_date, is_deceased, precision, note = death_from_legacy(row["died"])
        born, born_precision, born_note = plain_date_from_legacy(row["born"])
        if note:
            notes.append(f"members.id={row['id']} died: {note}")
        if born_note:
            notes.append(f"members.id={row['id']} born: {born_note}")
        columns = [
            "id", "name", "family_id", "alias", "email", "url",
            "born", "born_date_precision",
            "death_date", "is_deceased", "death_date_precision",
            "sex", "gen_order", "created_at", "updated_at",
        ]
        _insert(pg, table, columns, [
            row["id"], row["name"], row["family_id"] or None, row["alias"],
            row["email"], row["url"], born, born_precision,
            death_date, is_deceased, precision, row["sex"], row["gen_order"],
            row["created_at"], row["updated_at"],
        ])
        pending.append((row["id"], row["dad_id"], row["mom_id"]))
    known = _ids(pg, table)
    for member_id, dad_id, mom_id in pending:
        dad = dad_id if dad_id in known else None
        mom = mom_id if mom_id in known else None
        pg.execute(
            f"UPDATE {quote_ident(table)} SET dad_id = %s, mom_id = %s WHERE id = %s",
            (dad, mom, member_id),
        )
    return len(rows)


def _load_relations(sqlite_conn, pg, notes):
    table = db_tables["relations"]
    members = _ids(pg, db_tables["members"])
    families = _ids(pg, db_tables["families"])
    rows = sqlite_conn.execute("SELECT * FROM relations").fetchall()
    for row in rows:
        join_date, join_precision, join_note = plain_date_from_legacy(row["join_date"])
        end_date, end_precision, end_note = plain_date_from_legacy(row["end_date"])
        if join_note:
            notes.append(f"relations.id={row['id']} join_date: {join_note}")
        if end_note:
            notes.append(f"relations.id={row['id']} end_date: {end_note}")
        member_id = row["member_id"] if row["member_id"] in members else None
        partner_id = row["partner_id"] if row["partner_id"] in members else None
        family_id = row["original_family_id"] if row["original_family_id"] in families else None
        _insert(pg, table, [
            "id", "original_family_id", "original_name", "partner_id", "member_id",
            "relation", "dad_name", "mom_name",
            "join_date", "join_date_precision", "end_date", "end_date_precision",
            "created_at", "updated_at",
        ], [
            row["id"], family_id, row["original_name"], partner_id, member_id,
            row["relation"], row["dad_name"], row["mom_name"],
            join_date, join_precision, end_date, end_precision,
            row["created_at"], row["updated_at"],
        ])
    return len(rows)


def _load_mirrors(sqlite_conn, pg, notes):
    table = db_tables["mirrors"]
    rows = sqlite_conn.execute("SELECT * FROM mirrors").fetchall()
    for row in rows:
        born, born_precision, born_note = plain_date_from_legacy(row["Born"])
        married, married_precision, married_note = plain_date_from_legacy(row["Married"])
        death_date, is_deceased, precision, death_note = mirror_death_from_legacy(row["Died"])
        if born_note:
            notes.append(f"mirrors.id={row['id']} Born: {born_note}")
        if married_note:
            notes.append(f"mirrors.id={row['id']} Married: {married_note}")
        if death_note:
            notes.append(f"mirrors.id={row['id']} Died: {death_note}")
        _insert(pg, table, [
            "id", "Name", "Aka", "Sex", "Born", "born_date_precision",
            "death_date", "is_deceased", "death_date_precision",
            "Dad", "Mom", "Relation", "Spouse", "Married", "married_date_precision",
            "Order", "Href", "Status",
        ], [
            row["id"], row["Name"], row["Aka"], row["Sex"], born, born_precision,
            death_date, is_deceased, precision,
            row["Dad"], row["Mom"], row["Relation"], row["Spouse"],
            married, married_precision, row["Order"], row["Href"], row["Status"],
        ])
    return len(rows)


def _load_tokens(sqlite_conn, pg):
    emails = {row["email"] for row in pg.execute("SELECT email FROM users")}
    rows = sqlite_conn.execute("SELECT * FROM password_reset_tokens").fetchall()
    kept = 0
    for row in rows:
        if row["email"] not in emails:
            print(f"skip password_reset_tokens id={row['id']} orphan email {row['email']}")
            continue
        _insert(pg, "password_reset_tokens", [
            "id", "email", "token", "created_at", "expires_at", "used",
        ], [
            row["id"], row["email"], row["token"], row["created_at"],
            row["expires_at"], row["used"],
        ])
        kept += 1
    return kept


def migrate(sqlite_path: Path) -> int:
    print(POLICY)
    print(f"source: {sqlite_path}")
    print(f"target: {config.describe()}")
    sqlite_conn = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    sqlite_conn.row_factory = sqlite3.Row
    init_db()
    notes = []
    loaders = {
        "families": lambda pg: _load_plain(
            sqlite_conn, pg, "families",
            ["id", "name", "background", "url", "created_at", "updated_at"],
        ),
        "users": lambda pg: _load_plain(
            sqlite_conn, pg, "users",
            [
                "id", "email", "is_active", "l10n", "token", "is_admin",
                "family_id", "member_id", "password_hash", "salt",
                "created_at", "updated_at",
            ],
        ),
        "members": lambda pg: _load_members(sqlite_conn, pg, notes),
        "relations": lambda pg: _load_relations(sqlite_conn, pg, notes),
        "articles": lambda pg: _load_plain(
            sqlite_conn, pg, db_tables["articles"],
            _sqlite_columns(sqlite_conn, "articles"),
        ),
        "mirrors": lambda pg: _load_mirrors(sqlite_conn, pg, notes),
        "password_reset_tokens": lambda pg: _load_tokens(sqlite_conn, pg),
        "login_attempts": lambda pg: _load_plain(
            sqlite_conn, pg, "login_attempts",
            ["id", "email", "action", "attempted_at"],
        ),
    }
    mismatched = False
    with get_db_connection() as pg:
        for logical in APP_TABLES:
            physical = db_tables.get(logical, logical)
            source_count = _sqlite_count(sqlite_conn, logical)
            if source_count is None:
                print(f"{logical}: sqlite table missing")
                continue
            target_count = _pg_count(pg, physical)
            if target_count == 0 and source_count > 0:
                loaders[logical](pg)
                sync_id_sequence(pg, physical)
                target_count = _pg_count(pg, physical)
                action = "loaded"
            elif target_count == 0:
                action = "empty"
            else:
                action = "skipped (target already has rows)"
            print(f"{logical}: sqlite={source_count} postgres={target_count} {action}")
            if source_count != target_count:
                mismatched = True
        if notes:
            print("ambiguous or adjusted rows:")
            for note in notes:
                print(f"  {note}")
        else:
            print("ambiguous or adjusted rows: none")
    sqlite_conn.close()
    return 1 if mismatched else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Load a SQLite family.db into PostgreSQL")
    parser.add_argument(
        "sqlite_db",
        nargs="?",
        default=str(ROOT / "family_template.db"),
        help="SQLite file to read (default: family_template.db)",
    )
    args = parser.parse_args(argv)
    path = Path(args.sqlite_db)
    if not path.is_file():
        print(f"SQLite database not found: {path}", file=sys.stderr)
        return 1
    return migrate(path)


if __name__ == "__main__":
    raise SystemExit(main())
