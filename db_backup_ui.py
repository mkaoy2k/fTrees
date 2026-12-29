"""Whole-database backup controls for the platform admin backup settings."""
import streamlit as st

import db_backup
import funcUtils as fu


def _texts():
    texts = fu.session_texts()
    return texts if isinstance(texts, dict) else {}


def _text(texts, key, fallback):
    value = texts.get(key) if hasattr(texts, "get") else None
    return value if value else fallback


def format_dump_size(size):
    """Human-readable dump size."""
    size = int(size)
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _flash():
    notice = st.session_state.pop("db_dump_flash", None)
    if not notice:
        return
    kind, message = notice
    if kind == "success":
        st.success(message)
    elif kind == "warning":
        st.warning(message)
    else:
        st.error(message)


def _reset_restore_confirm_if_needed(selected):
    previous = st.session_state.get("db_dump_confirm_for")
    reset = st.session_state.pop("db_dump_reset_confirm", False)
    if previous != selected or reset:
        st.session_state["db_dump_confirm_text"] = ""
        st.session_state["db_dump_confirm_for"] = selected


def show_whole_database_backup():
    """Whole-database dump, dump list, and restore. Platform admin only."""
    texts = _texts()
    try:
        db_backup.assert_platform_admin()
    except db_backup.PermissionDenied:
        st.error(_text(texts, "permission_error", "Need permission to access this page."))
        return

    st.subheader(_text(texts, "db_dump_title", "Whole database backup"))
    st.caption(
        _text(
            texts,
            "db_dump_help",
            "Write a PostgreSQL backup of the entire database to the data folder. "
            "This sits with the per-table export and import above.",
        )
    )
    st.caption(
        _text(
            texts,
            "db_dump_cleanup",
            "After a successful backup, backup files older than 30 days are removed.",
        )
    )
    _flash()

    status = db_backup.check_client_tools()
    if not status.ok:
        if status.code == "missing":
            st.error(
                _text(
                    texts,
                    "db_dump_tools_missing",
                    "PostgreSQL client tools (pg_dump and pg_restore) are not installed.",
                )
            )
        elif status.code == "incompatible":
            st.error(
                _text(
                    texts,
                    "db_dump_tools_incompatible",
                    "The installed PostgreSQL client tools are older than the database server.",
                )
            )
        else:
            st.error(status.message)
        return

    if st.button(
        _text(texts, "db_dump_create", "Create database backup"),
        type="primary",
        key="db_dump_create_btn",
    ):
        with st.spinner(_text(texts, "db_dump_working", "Working on the database backup…")):
            _run_backup(texts)

    dumps = db_backup.list_dumps_for_admin()
    st.markdown("**" + _text(texts, "db_dump_available", "Available backup files") + "**")
    if not dumps:
        st.info(_text(texts, "db_dump_none", "No backup files found in the data folder."))
        return

    rows = []
    size_h = _text(texts, "db_dump_size", "Size")
    modified_h = _text(texts, "db_dump_modified", "Modified")
    name_h = _text(texts, "file_name", "File Name")
    for item in dumps:
        rows.append({
            name_h: item.name,
            size_h: format_dump_size(item.size),
            modified_h: item.modified.strftime("%Y-%m-%d %H:%M:%S"),
        })
    st.table(rows)

    names = [item.name for item in dumps]
    selected = st.selectbox(
        _text(texts, "db_dump_select", "Select backup file to restore"),
        names,
        key="db_dump_selected",
    )
    _reset_restore_confirm_if_needed(selected)

    st.warning(
        _text(
            texts,
            "db_dump_warning",
            "Restore replaces the current database. A safety backup is taken first, "
            "and restore stops if that backup fails.",
        )
    )

    confirm = st.text_input(
        _text(texts, "db_dump_confirm", "Type the backup file name to confirm restore"),
        key="db_dump_confirm_text",
        help=_text(
            texts,
            "db_dump_confirm_help",
            "Type the selected backup file name. Pressing Enter does not restore.",
        ),
    )
    restore_ready = bool(selected) and confirm == selected
    if st.button(
        _text(texts, "db_dump_restore", "Restore database"),
        type="primary",
        key="db_dump_restore_btn",
        disabled=not restore_ready,
    ):
        with st.spinner(_text(texts, "db_dump_working", "Working on the database backup…")):
            _run_restore(texts, selected)


def _run_backup(texts):
    try:
        result = db_backup.backup_for_admin()
        st.session_state.pop("db_dump_selected", None)
        st.session_state["db_dump_flash"] = (
            "success",
            _text(texts, "db_dump_created", "Database backup created")
            + f": {result['name']}",
        )
    except db_backup.PermissionDenied:
        st.session_state["db_dump_flash"] = (
            "error",
            _text(texts, "permission_error", "Need permission to access this page."),
        )
    except db_backup.BackupBusy:
        st.session_state["db_dump_flash"] = (
            "error",
            _text(texts, "db_dump_busy", "Another backup or restore is already running."),
        )
    except db_backup.BackupError as exc:
        st.session_state["db_dump_flash"] = (
            "error",
            _text(texts, "db_dump_failed", "Database backup failed") + f": {exc}",
        )
    st.rerun()


def _run_restore(texts, dump_name):
    try:
        db_backup.assert_platform_admin()
        result = db_backup.restore_for_admin(dump_name)
        st.session_state["db_dump_reset_confirm"] = True
        safety = _text(texts, "db_dump_safety", "Safety backup")
        st.session_state["db_dump_flash"] = (
            "success",
            _text(texts, "db_dump_restored", "Database restored")
            + f": {result['name']}. "
            + f"{safety}: {result['safety_name']}. "
            + _text(
                texts,
                "db_dump_restart",
                "Restart FamilyTreesOps and the article editor so they reconnect "
                "to the restored database.",
            ),
        )
    except db_backup.PermissionDenied:
        st.session_state["db_dump_flash"] = (
            "error",
            _text(texts, "permission_error", "Need permission to access this page."),
        )
    except db_backup.BackupBusy:
        st.session_state["db_dump_reset_confirm"] = True
        st.session_state["db_dump_flash"] = (
            "error",
            _text(texts, "db_dump_busy", "Another backup or restore is already running."),
        )
    except db_backup.BackupError as exc:
        st.session_state["db_dump_reset_confirm"] = True
        st.session_state["db_dump_flash"] = (
            "error",
            _text(texts, "db_dump_restore_failed", "Database restore failed")
            + f": {exc}",
        )
    st.rerun()
