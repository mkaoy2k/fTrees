"""Whole-database PostgreSQL dump and restore.

Importing this module has no side effects. ``backup_db.py``, ``restore_db.py``,
and the Database Management page share these functions.

Dumps are PostgreSQL custom-format files named ``ftrees-backup-*.dump`` in the
data folder. The password is passed only through the process environment, never
on a command line.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from db_connection import User_State, config, get_db_connection

log = logging.getLogger(__name__)

DUMP_GLOB = "ftrees-backup-*.dump"
DUMP_NAME = re.compile(r"^ftrees-backup-[A-Za-z0-9._-]+\.dump$")
LOCK_NAME = ".ftrees-backup.lock"
PARTIAL_SUFFIX = ".partial"
KEEP_DAYS = 30
LOCK_WAIT_SECONDS = 8
PG_LOCK_WAIT_MS = 15000
CONNECT_TIMEOUT = 10

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt


class BackupError(Exception):
    """A dump, restore, or safety check failed. The message is safe to show."""


class BackupBusy(BackupError):
    """Another backup or restore holds the lock."""


class ToolsMissing(BackupError):
    """pg_dump or pg_restore is not installed."""


class ToolsIncompatible(BackupError):
    """The client tools are older than the database server."""


class PermissionDenied(BackupError):
    """The signed-in user is not the platform admin."""


@dataclass(frozen=True)
class DumpFile:
    name: str
    path: Path
    size: int
    modified: datetime


@dataclass(frozen=True)
class ToolStatus:
    ok: bool
    code: str
    message: str
    dump_version: str = ""
    restore_version: str = ""
    server_version: str = ""


def backup_dir(path=None) -> Path:
    """Folder that holds dump files. Defaults to ``FSS_DIR_PATH`` or ``./data``."""
    if path is not None:
        return Path(path)
    return Path(os.getenv("FSS_DIR_PATH", "./data"))


def reload_db_config():
    """Re-read connection settings from the environment into ``config``."""
    from db_connection import DatabaseConfig

    fresh = DatabaseConfig()
    config.database_url = fresh.database_url
    config.db_svr = fresh.db_svr
    config.host = fresh.host
    config.port = fresh.port
    config.dbname = fresh.dbname
    config.user = fresh.user
    config.password = fresh.password
    config.schema = fresh.schema
    return config


def current_database_name() -> str:
    """Database name from the same settings the app uses."""
    params = connection_params()
    return params["dbname"]


def connection_params():
    """Host, port, database, user, and password. ``DATABASE_URL`` wins when set."""
    if config.database_url:
        return _params_from_url(config.database_url)
    server = (config.db_svr or "postgres").lower()
    if server not in ("postgres", "postgresql"):
        raise BackupError(
            f"DB_SVR={config.db_svr!r} is not supported. "
            "fTrees uses PostgreSQL (set DB_SVR=postgres, or set DATABASE_URL)."
        )
    return {
        "host": config.host or "localhost",
        "port": str(config.port or "5432"),
        "dbname": config.dbname or "ftrees",
        "user": config.user or "ftrees",
        "password": config.password or "",
        "sslmode": "",
    }


def _params_from_url(url):
    parsed = urlparse(url)
    if parsed.scheme not in ("postgres", "postgresql"):
        raise BackupError("DATABASE_URL must be a postgresql:// URL.")
    query = parse_qs(parsed.query)
    host = unquote(parsed.hostname or "") or (query.get("host") or ["localhost"])[0]
    port = str(parsed.port or (query.get("port") or ["5432"])[0])
    dbname = unquote((parsed.path or "/").lstrip("/")) or (query.get("dbname") or ["ftrees"])[0]
    user = unquote(parsed.username or "") or (query.get("user") or ["ftrees"])[0]
    password = unquote(parsed.password or "") or (query.get("password") or [""])[0]
    sslmode = (query.get("sslmode") or [""])[0]
    return {
        "host": host,
        "port": port,
        "dbname": dbname,
        "user": user,
        "password": password,
        "sslmode": sslmode,
    }


def _as_text(value):
    """Decode client messages only. Restore SQL itself stays bytes."""
    if not value:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _redact(text, password):
    if not text:
        return ""
    cleaned = _as_text(text)
    if password:
        cleaned = cleaned.replace(password, "***")
    return cleaned


def _client_env(params, lock_timeout=False):
    env = os.environ.copy()
    env.pop("PGPASSWORD", None)
    if params.get("password"):
        env["PGPASSWORD"] = params["password"]
    env["PGCONNECT_TIMEOUT"] = str(CONNECT_TIMEOUT)
    if params.get("sslmode"):
        env["PGSSLMODE"] = params["sslmode"]
    if lock_timeout:
        env["PGOPTIONS"] = f"-c lock_timeout={PG_LOCK_WAIT_MS}"
    return env


def _conn_args(params):
    return [
        "-h", params["host"],
        "-p", str(params["port"]),
        "-U", params["user"],
        "-d", params["dbname"],
        "-w",
    ]


def _run(cmd, env, timeout=None, stdin_bytes=None):
    """Run a client tool. Never uses a shell. Password stays in ``env``.

    Output stays as bytes so restore SQL is not decoded or newline-normalized.
    """
    if any(part is None for part in cmd):
        raise BackupError("Invalid client command.")
    try:
        return subprocess.run(
            cmd,
            env=env,
            check=False,
            capture_output=True,
            timeout=timeout,
            shell=False,
            input=stdin_bytes,
        )
    except FileNotFoundError as exc:
        raise ToolsMissing(
            "PostgreSQL client tools are not installed (pg_dump / pg_restore)."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise BackupError("The database client timed out.") from exc


def _tool_version(name):
    result = _run([name, "--version"], os.environ.copy(), timeout=10)
    text = _as_text(result.stdout or result.stderr).strip()
    match = re.search(r"(\d+)(?:\.\d+)?", text)
    major = int(match.group(1)) if match else 0
    return text, major


def _server_version():
    with get_db_connection() as conn:
        row = conn.execute("SHOW server_version_num").fetchone()
    raw = next(iter(row.values())) if row else "0"
    number = int(str(raw))
    return str(raw), number // 10000


def check_client_tools():
    """Return whether pg_dump and pg_restore can work with this server."""
    dump_path = shutil.which("pg_dump")
    restore_path = shutil.which("pg_restore")
    psql_path = shutil.which("psql")
    if not dump_path or not restore_path or not psql_path:
        return ToolStatus(
            ok=False,
            code="missing",
            message=(
                "PostgreSQL client tools are not installed. "
                "Install pg_dump, pg_restore, and psql (package postgresql-client) "
                "on the machine that runs this app."
            ),
        )
    try:
        dump_text, dump_major = _tool_version("pg_dump")
        restore_text, restore_major = _tool_version("pg_restore")
        _psql_text, psql_major = _tool_version("psql")
    except ToolsMissing as exc:
        return ToolStatus(ok=False, code="missing", message=str(exc))
    except BackupError as exc:
        return ToolStatus(ok=False, code="missing", message=str(exc))

    try:
        server_text, server_major = _server_version()
    except Exception as exc:
        return ToolStatus(
            ok=False,
            code="server",
            message=f"Could not read the database server version: {exc}",
            dump_version=dump_text,
            restore_version=restore_text,
        )

    client_major = min(dump_major or 0, restore_major or 0, psql_major or 0)
    if client_major and server_major and client_major < server_major:
        return ToolStatus(
            ok=False,
            code="incompatible",
            message=(
                f"PostgreSQL client tools ({dump_text or restore_text}) are older "
                f"than the database server (version {server_major}). "
                "Install a client whose major version is at least the server version."
            ),
            dump_version=dump_text,
            restore_version=restore_text,
            server_version=server_text,
        )
    return ToolStatus(
        ok=True,
        code="ok",
        message="",
        dump_version=dump_text,
        restore_version=restore_text,
        server_version=server_text,
    )


def _ensure_tools():
    status = check_client_tools()
    if status.ok:
        return status
    if status.code == "missing":
        raise ToolsMissing(status.message)
    if status.code == "incompatible":
        raise ToolsIncompatible(status.message)
    raise BackupError(status.message)


def _is_within(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except (OSError, ValueError):
        return False


def resolve_dump_in_backup_dir(name, data_dir=None) -> Path:
    """Return a dump path inside the backup folder.

    Rejects path traversal, absolute paths, unexpected names, and symlinks
    that resolve outside the folder. The UI uses this for every restore.
    """
    folder = backup_dir(data_dir)
    if not isinstance(name, str) or not name or name.strip() != name:
        raise BackupError("Invalid dump file name.")
    if "/" in name or "\\" in name or name in (".", ".."):
        raise BackupError("Dump files must be chosen from the backup folder.")
    if not DUMP_NAME.fullmatch(name):
        raise BackupError("Dump files must be named ftrees-backup-*.dump.")
    folder.mkdir(parents=True, exist_ok=True)
    candidate = folder / name
    if candidate.is_symlink():
        target = candidate.resolve()
        if not _is_within(target, folder):
            raise BackupError("Refusing a dump symlink that points outside the backup folder.")
        raise BackupError("Refusing to restore from a symlink.")
    if not candidate.is_file():
        raise BackupError(f"Dump file not found: {name}")
    resolved = candidate.resolve()
    if not _is_within(resolved, folder) or resolved.parent != folder.resolve():
        raise BackupError("Dump files must stay inside the backup folder.")
    return resolved


def list_dumps(data_dir=None):
    """Dump files in the backup folder, newest first. Existing daily names stay listed."""
    folder = backup_dir(data_dir)
    if not folder.exists():
        return []
    dumps = []
    for path in folder.glob(DUMP_GLOB):
        try:
            if path.is_symlink():
                if not _is_within(path.resolve(), folder):
                    continue
                continue
            if not path.is_file() or not DUMP_NAME.fullmatch(path.name):
                continue
            if not _is_within(path.resolve(), folder):
                continue
            stat = path.stat()
        except OSError:
            continue
        dumps.append(
            DumpFile(
                name=path.name,
                path=path,
                size=stat.st_size,
                modified=datetime.fromtimestamp(stat.st_mtime),
            )
        )
    dumps.sort(key=lambda item: (item.modified, item.name), reverse=True)
    return dumps


def latest_dump(data_dir=None):
    dumps = list_dumps(data_dir)
    return dumps[0] if dumps else None


def cleanup_old_backups(data_dir=None, keep_path=None, days=KEEP_DAYS):
    """Remove dump files older than ``days``. Never deletes ``keep_path``."""
    folder = backup_dir(data_dir)
    if not folder.exists():
        return []
    cutoff = datetime.now() - timedelta(days=days)
    keep = Path(keep_path).resolve() if keep_path else None
    removed = []
    for item in list_dumps(folder):
        if keep and item.path.resolve() == keep:
            continue
        if item.modified < cutoff:
            try:
                item.path.unlink()
                removed.append(item.name)
            except OSError as exc:
                log.warning("Could not remove old dump %s: %s", item.name, exc)
    return removed


def _lock_acquire(fd, timeout):
    deadline = time.time() + timeout
    while True:
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return
        except (BlockingIOError, OSError):
            if time.time() >= deadline:
                raise BackupBusy(
                    "Another backup or restore is already running. Try again in a moment."
                )
            time.sleep(0.1)


def _lock_release(fd):
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
        else:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


@contextmanager
def backup_lock(data_dir=None, timeout=LOCK_WAIT_SECONDS):
    """Exclusive lock so backup and restore cannot run at the same time."""
    folder = backup_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    lock_path = folder / LOCK_NAME
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        _lock_acquire(fd, timeout)
        yield
    finally:
        _lock_release(fd)
        os.close(fd)


def _restrict_dump_file(path: Path):
    """Dump files are readable only by the owner."""
    os.chmod(path, 0o600)


def _atomic_dump(dest: Path, params):
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + PARTIAL_SUFFIX)
    if partial.exists():
        partial.unlink()
    env = _client_env(params)
    cmd = [
        "pg_dump",
        *_conn_args(params),
        "-F", "c",
        "-f", str(partial),
        f"--lock-wait-timeout={PG_LOCK_WAIT_MS}",
    ]
    result = _run(cmd, env)
    if result.returncode != 0 or not partial.is_file() or partial.stat().st_size == 0:
        if partial.exists():
            partial.unlink()
        detail = _redact(result.stderr or result.stdout, params.get("password"))
        if "lock timeout" in detail.lower() or "lock_timeout" in detail.lower():
            raise BackupError(
                "Backup stopped because the database stayed locked for more than "
                f"{PG_LOCK_WAIT_MS // 1000} seconds. The previous backup was left unchanged."
            )
        raise BackupError(detail.strip() or "pg_dump failed.")
    _restrict_dump_file(partial)
    os.replace(partial, dest)
    _restrict_dump_file(dest)
    return dest


def daily_dump_name(when=None):
    day = (when or datetime.now()).strftime("%Y-%m-%d")
    return f"ftrees-backup-{day}.dump"


def next_dump_name(folder, when=None):
    """Daily name, or a time suffix when that day's dump already exists."""
    when = when or datetime.now()
    folder = Path(folder)
    daily = daily_dump_name(when)
    if not (folder / daily).exists():
        return daily
    stamp = when.strftime("%Y-%m-%d-%H%M%S")
    name = f"ftrees-backup-{stamp}.dump"
    index = 2
    while (folder / name).exists():
        name = f"ftrees-backup-{stamp}-{index}.dump"
        index += 1
    return name


def safety_dump_name(when=None, avoid=()):
    stamp = (when or datetime.now()).strftime("%Y-%m-%d-%H%M%S")
    name = f"ftrees-backup-{stamp}-prerestore.dump"
    taken = set(avoid)
    index = 2
    while name in taken:
        name = f"ftrees-backup-{stamp}-prerestore-{index}.dump"
        index += 1
    return name


def backup_database(data_dir=None, dest_name=None, cleanup=True):
    """Dump the whole database to a ``.dump`` file. Writes atomically."""
    _ensure_tools()
    folder = backup_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    params = connection_params()
    with backup_lock(folder):
        name = dest_name or next_dump_name(folder)
        if not DUMP_NAME.fullmatch(name):
            raise BackupError("Dump files must be named ftrees-backup-*.dump.")
        dest = folder / name
        if dest.exists() and dest_name is None:
            name = next_dump_name(folder)
            dest = folder / name
        _atomic_dump(dest, params)
        removed = cleanup_old_backups(folder, keep_path=dest) if cleanup else []
    return {
        "path": dest,
        "name": dest.name,
        "size": dest.stat().st_size,
        "removed": removed,
        "database": params["dbname"],
    }


_SET_LINE = re.compile(rb"^\s*SET\s+([A-Za-z_][A-Za-z0-9_]*)\s*=")
_SEARCH_PATH = b"SELECT pg_catalog.set_config('search_path'"


def validate_dump(dump_path):
    """Reject a file pg_restore cannot read, before any safety dump is written."""
    path = Path(dump_path)
    result = _run(["pg_restore", "--list", str(path)], os.environ.copy(), timeout=60)
    if result.returncode != 0:
        detail = _as_text(result.stderr or result.stdout).strip()
        if "unsupported version" in detail.lower():
            raise BackupError(
                "This backup file was written by a newer PostgreSQL client than "
                "the pg_restore installed here. Install a client at least as new "
                f"as the one that created the file. {detail}"
            )
        raise BackupError(
            "This backup file is not a readable PostgreSQL dump. "
            + (detail or "pg_restore could not list its contents.")
        )
    return result


def _known_server_settings():
    """Setting names this server accepts. None means the lookup failed."""
    try:
        with get_db_connection() as conn:
            rows = conn.execute("SELECT name FROM pg_settings").fetchall()
        return {row["name"] for row in rows}
    except Exception as exc:
        log.warning("Could not read database settings before restore: %s", exc)
        return None


def prepare_restore_sql(sql, known_settings=None, server_major=0):
    """Keep restore atomic SQL, but bound locks and drop settings the server lacks.

    pg_restore writes ``SET lock_timeout = 0`` at the start of the script, which
    overrides a connection lock timeout. A client newer than the server can also
    emit settings the server does not recognize, such as ``transaction_timeout``.
    Only the session header is rewritten, so table data is left unchanged.
    ``sql`` is bytes. Line endings and non-ASCII bytes are copied through.
    """
    if not isinstance(sql, (bytes, bytearray)):
        raise BackupError("Restore script must be bytes.")
    output = []
    in_header = True
    for line in _byte_lines(sql):
        stripped = line.strip()
        if in_header:
            if (
                not stripped
                or stripped.startswith(b"--")
                or stripped.startswith(b"\\")
                or stripped in (b"BEGIN;", b"COMMIT;")
                or stripped.startswith(_SEARCH_PATH)
            ):
                output.append(line)
                continue
            match = _SET_LINE.match(stripped)
            if match:
                name = match.group(1).decode("ascii")
                if name == "lock_timeout":
                    if line.endswith(b"\r\n"):
                        ending = b"\r\n"
                    elif line.endswith(b"\n"):
                        ending = b"\n"
                    else:
                        ending = b""
                    output.append(
                        f"SET lock_timeout = '{PG_LOCK_WAIT_MS}ms';".encode("ascii") + ending
                    )
                    continue
                unknown = known_settings is not None and name not in known_settings
                too_new = (
                    known_settings is None
                    and server_major
                    and server_major < 17
                    and name == "transaction_timeout"
                )
                if unknown or too_new:
                    continue
                output.append(line)
                continue
            in_header = False
        output.append(line)
    return b"".join(output)


def _byte_lines(data):
    """Split bytes on LF only, keeping CR and the newline bytes."""
    lines = []
    start = 0
    while start < len(data):
        newline = data.find(b"\n", start)
        if newline < 0:
            lines.append(data[start:])
            break
        lines.append(data[start:newline + 1])
        start = newline + 1
    return lines


def _restore_failure(detail):
    text = (detail or "").strip()
    lowered = text.lower()
    if "lock timeout" in lowered or "canceling statement due to lock timeout" in lowered:
        return (
            "Restore stopped because the database stayed locked for more than "
            f"{PG_LOCK_WAIT_MS // 1000} seconds. The current data was left unchanged."
        )
    return text or "pg_restore failed."


def _restore_dump_file(dump_path: Path, params):
    """Restore through SQL so the dump cannot clear the lock timeout.

    ``pg_restore --single-transaction`` wraps the script in BEGIN/COMMIT.
    ``psql`` applies that script with ON_ERROR_STOP, so a failure rolls back.
    """
    env = _client_env(params)
    generated = _run(
        [
            "pg_restore",
            "--clean",
            "--if-exists",
            "--single-transaction",
            "--exit-on-error",
            "-f",
            "-",
            str(dump_path),
        ],
        env,
    )
    if generated.returncode != 0 or not (generated.stdout or b"").strip():
        detail = _redact(generated.stderr or generated.stdout, params.get("password"))
        raise BackupError(_restore_failure(detail))

    known = _known_server_settings()
    server_major = 0
    if known is None:
        try:
            _text, server_major = _server_version()
        except Exception:
            server_major = 0
    sql = prepare_restore_sql(generated.stdout, known, server_major)
    if b"BEGIN;" not in sql or b"COMMIT;" not in sql:
        raise BackupError("Restore script was not wrapped in a single transaction.")

    applied = _run(
        [
            "psql",
            *_conn_args(params),
            "-X",
            "-v",
            "ON_ERROR_STOP=1",
            "-f",
            "-",
        ],
        env,
        stdin_bytes=sql,
    )
    if applied.returncode != 0:
        detail = _redact(applied.stderr or applied.stdout, params.get("password"))
        raise BackupError(_restore_failure(detail))
    return applied


def reset_app_state():
    """Drop leftover connections and Streamlit caches after a restore."""
    try:
        from db_connection import close_thread_connections

        close_thread_connections()
    except Exception as exc:
        log.warning("Could not close database connections after restore: %s", exc)
    try:
        import streamlit as st

        st.cache_data.clear()
        st.cache_resource.clear()
    except Exception:
        pass


def restore_database(dump_path, data_dir=None, restrict_to_backup_dir=False):
    """Restore from a dump. Takes a safety backup first and aborts if it fails.

    When ``restrict_to_backup_dir`` is true, ``dump_path`` must be a file name
    inside the backup folder. The dump being restored is never overwritten by
    the safety backup.
    """
    _ensure_tools()
    folder = backup_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    if restrict_to_backup_dir:
        source = resolve_dump_in_backup_dir(dump_path, folder)
    else:
        source = Path(dump_path)
        if not source.is_file():
            raise BackupError(f"Dump file not found: {source}")
        source = source.resolve()

    validate_dump(source)

    params = connection_params()
    with backup_lock(folder):
        avoid = {source.name, daily_dump_name()}
        safety_name = safety_dump_name(avoid=avoid)
        safety_path = folder / safety_name
        if safety_path.resolve() == source:
            safety_name = safety_dump_name(avoid=avoid | {safety_name})
            safety_path = folder / safety_name
        try:
            _atomic_dump(safety_path, params)
        except BackupError as exc:
            raise BackupError(
                "Restore aborted because the safety backup of the current "
                f"database failed: {exc}"
            ) from exc
        if not safety_path.is_file() or safety_path.stat().st_size == 0:
            raise BackupError(
                "Restore aborted because the safety backup of the current database failed."
            )
        try:
            _restore_dump_file(source, params)
        except BackupError:
            reset_app_state()
            raise
        reset_app_state()
    return {
        "path": source,
        "name": source.name,
        "safety_name": safety_name,
        "database": params["dbname"],
    }


def assert_platform_admin():
    """Raise unless the Streamlit session is a signed-in platform admin."""
    try:
        import streamlit as st

        authenticated = bool(st.session_state.get("authenticated", False))
        role = st.session_state.get("user_state")
    except Exception as exc:
        raise PermissionDenied("Need permission to access this page.") from exc
    if not authenticated or role != User_State["p_admin"]:
        raise PermissionDenied("Need permission to access this page.")


def backup_for_admin(data_dir=None):
    assert_platform_admin()
    return backup_database(data_dir=data_dir)


def restore_for_admin(dump_name, data_dir=None):
    assert_platform_admin()
    return restore_database(
        dump_name,
        data_dir=data_dir,
        restrict_to_backup_dir=True,
    )


def list_dumps_for_admin(data_dir=None):
    assert_platform_admin()
    return list_dumps(data_dir)
