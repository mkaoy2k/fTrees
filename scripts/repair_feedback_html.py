#!/usr/bin/env python3
"""Repair stored feedback HTML for articles 253, 254, 255, and 256.

Those four rows were stored with the PR #35 transform: html.escape, then
each newline became ``<br>\\n``. This script reverses that transform and
runs the result through the same sanitizer new submissions use.

The owner runs this after a database backup. Dry run is the default.
Writes happen only with ``--apply``. A row that no longer matches the
escaped pattern is skipped, so a second run is a no-op.

Only the ``content`` column is written. The articles table has a BEFORE
UPDATE trigger that sets ``updated_at`` to the database clock; this
script does not assign that column itself.

``--restore`` writes the ``content`` values from a backup file produced
by ``--apply``. After a restore, ``--apply`` works again with a new
backup path. ``--apply`` refuses to overwrite an existing backup file.
Write the backup under the home directory, for example
``~/repair-feedback-html-backup.json``. macOS can clear ``/tmp``.
Connection settings are the app's ``DB_*`` / ``DATABASE_URL`` values.
Passwords are never printed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from db_connection import config, db_tables, get_db_connection, quote_ident
from feedback_html import (
    matches_escaped_feedback,
    prepare_feedback_content,
    reverse_escaped_feedback,
)

TARGET_IDS = (253, 254, 255, 256)


def _articles_table():
    return quote_ident(db_tables["articles"])


def _describe_target():
    """Host and database name only. Never the password or a full URL."""
    return config.describe()


def _load_rows(conn, for_update=False):
    lock = " FOR UPDATE" if for_update else ""
    rows = conn.execute(
        f"""
        SELECT id, title, content
        FROM {_articles_table()}
        WHERE id = ANY(%s)
        ORDER BY id
        {lock}
        """,
        (list(TARGET_IDS),),
    ).fetchall()
    return {int(row["id"]): row for row in rows}


def _plan(rows):
    planned = []
    for article_id in TARGET_IDS:
        row = rows.get(article_id)
        if row is None:
            planned.append({
                "id": article_id,
                "title": None,
                "status": "missing",
                "matches": False,
                "before": None,
                "after": None,
                "before_len": 0,
                "after_len": 0,
            })
            continue
        stored = row["content"] if row["content"] is not None else ""
        matches = matches_escaped_feedback(stored)
        after = None
        if matches:
            after = prepare_feedback_content(reverse_escaped_feedback(stored))
        planned.append({
            "id": article_id,
            "title": row["title"],
            "status": "ready" if matches else "skip",
            "matches": matches,
            "before": stored,
            "after": after,
            "before_len": len(stored),
            "after_len": len(after) if after is not None else 0,
        })
    return planned


def _print_plan(planned, writing):
    action = "apply" if writing else "dry-run"
    print(f"repair_feedback_html {action} target={_describe_target()}")
    for item in planned:
        title = item["title"] if item["title"] is not None else "(missing)"
        print(
            f"id={item['id']} title={title!r} "
            f"before_len={item['before_len']} after_len={item['after_len']} "
            f"matches_escaped_pattern={item['matches']} status={item['status']}"
        )


def _write_backup(path, planned):
    """Create a new 0600 backup and flush it before any content UPDATE."""
    payload = {
        "ids": list(TARGET_IDS),
        "rows": [
            {"id": item["id"], "content": item["before"]}
            for item in planned
            if item["status"] == "ready"
        ],
    }
    path = Path(path)
    if path.exists():
        raise FileExistsError(f"backup already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            fd = None
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        if fd is not None:
            os.close(fd)
        raise


def apply_repair(backup_path):
    """Lock the four rows, write a backup, then update matching content."""
    backup_path = Path(backup_path)
    if backup_path.exists():
        raise FileExistsError(f"backup already exists: {backup_path}")
    with get_db_connection() as conn:
        with conn.transaction():
            rows = _load_rows(conn, for_update=True)
            planned = _plan(rows)
            _print_plan(planned, writing=True)
            ready = [item for item in planned if item["status"] == "ready"]
            if not ready:
                print("nothing to write")
                return planned
            _write_backup(backup_path, planned)
            print(f"backup_written={backup_path}")
            for item in ready:
                conn.execute(
                    f"""
                    UPDATE {_articles_table()}
                    SET content = %s
                    WHERE id = %s
                    """,
                    (item["after"], item["id"]),
                )
            print(f"updated={len(ready)}")
            return planned


def restore_repair(backup_path):
    """Write content values from a backup file created by --apply."""
    path = Path(backup_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload.get("rows") or []
    allowed = set(TARGET_IDS)
    with get_db_connection() as conn:
        with conn.transaction():
            locked = _load_rows(conn, for_update=True)
            print(f"repair_feedback_html restore target={_describe_target()}")
            restored = 0
            for item in rows:
                article_id = int(item["id"])
                if article_id not in allowed:
                    print(f"id={article_id} status=skip_not_in_repair_set")
                    continue
                if article_id not in locked:
                    print(f"id={article_id} status=missing")
                    continue
                conn.execute(
                    f"""
                    UPDATE {_articles_table()}
                    SET content = %s
                    WHERE id = %s
                    """,
                    (item["content"], article_id),
                )
                restored += 1
                print(f"id={article_id} status=restored before_len={len(item['content'] or '')}")
            print(f"restored={restored}")
    return restored


def dry_run():
    with get_db_connection() as conn:
        planned = _plan(_load_rows(conn, for_update=False))
    _print_plan(planned, writing=False)
    return planned


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write repaired content. Without this flag the script only prints.",
    )
    parser.add_argument(
        "--backup",
        help=(
            "Backup file for --apply, or the file --restore reads. "
            "Required with --apply and --restore. Use a new path under the "
            "home directory, for example ~/repair-feedback-html-backup.json. "
            "--apply refuses to overwrite an existing file."
        ),
    )
    parser.add_argument(
        "--restore",
        action="store_true",
        help="Restore content from --backup. Does not re-sanitize.",
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.restore and args.apply:
        print("Choose either --apply or --restore.", file=sys.stderr)
        return 2
    if args.restore:
        if not args.backup:
            print("--restore needs --backup.", file=sys.stderr)
            return 2
        restore_repair(args.backup)
        return 0
    if args.apply:
        if not args.backup:
            print("--apply needs --backup.", file=sys.stderr)
            return 2
        try:
            apply_repair(args.backup)
        except FileExistsError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        return 0
    dry_run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
