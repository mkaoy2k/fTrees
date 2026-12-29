"""Database table management for platform admins.

Schema viewing, column changes, backup import/export, and the Danger Zone
live on this page so Platform Admin Home can stay a read-only overview.
Only ``users.is_admin == 2`` may open it.
"""
import streamlit as st

import context_utils as cu
import db_backup
import db_utils as dbm
import funcUtils as fu
from db_connection import DatabaseError
from nav import require_role
from ops_dbMgmt import (
    drop_table,
    get_table_structure,
    init_db_management,
    remove_column_if_exists,
    structure_display_rows,
)


def _texts():
    texts = fu.session_texts()
    return texts if isinstance(texts, dict) else {}


def _text(texts, key, fallback):
    value = texts.get(key) if hasattr(texts, "get") else None
    return value if value else fallback


def _phrase(texts, *keys, fallback):
    parts = []
    for key in keys:
        value = _text(texts, key, "")
        if not value:
            return fallback
        parts.append(str(value))
    return " ".join(parts)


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
        st.session_state["db_dump_latest_confirm_text"] = ""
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
            "Write a PostgreSQL dump of the entire database to the data folder. "
            "Per-table export and import stay below.",
        )
    )
    st.caption(
        _text(
            texts,
            "db_dump_cleanup",
            "After a successful backup, dump files older than 30 days are removed.",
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
        st.caption(status.message)
        return

    if st.button(
        _text(texts, "db_dump_create", "Create database dump"),
        type="primary",
        key="db_dump_create_btn",
    ):
        try:
            result = db_backup.backup_for_admin()
            st.session_state["db_dump_flash"] = (
                "success",
                _text(texts, "db_dump_created", "Database dump created")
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
                _text(texts, "db_dump_failed", "Database dump failed") + f": {exc}",
            )
        st.rerun()

    dumps = db_backup.list_dumps_for_admin()
    st.markdown("**" + _text(texts, "db_dump_available", "Available dump files") + "**")
    if not dumps:
        st.info(_text(texts, "db_dump_none", "No dump files found in the data folder."))
        return

    rows = []
    size_h = _text(texts, "db_dump_size", "Size")
    modified_h = _text(texts, "db_dump_modified", "Modified")
    name_h = _text(texts, "file_name", "File Name")
    for item in dumps:
        rows.append({
            name_h: item.name,
            size_h: f"{item.size:,}",
            modified_h: item.modified.strftime("%Y-%m-%d %H:%M:%S"),
        })
    st.table(rows)

    names = [item.name for item in dumps]
    selected = st.selectbox(
        _text(texts, "db_dump_select", "Select dump file"),
        names,
        key="db_dump_selected",
    )
    _reset_restore_confirm_if_needed(selected)

    latest_name = names[0]
    st.warning(
        _text(
            texts,
            "db_dump_warning",
            "Restore replaces the current database. A safety dump is taken first, "
            "and restore stops if that dump fails.",
        )
    )

    confirm = st.text_input(
        _text(texts, "db_dump_confirm", "Type the dump file name to confirm restore"),
        key="db_dump_confirm_text",
        help=_text(
            texts,
            "db_dump_confirm_help",
            "Type the selected dump file name. Pressing Enter does not restore.",
        ),
    )
    restore_ready = bool(selected) and confirm == selected
    if st.button(
        _text(texts, "db_dump_restore", "Restore database"),
        type="primary",
        key="db_dump_restore_btn",
        disabled=not restore_ready,
    ):
        _run_restore(texts, selected)

    latest_confirm = st.text_input(
        _text(
            texts,
            "db_dump_latest_confirm",
            "Type the latest dump file name to confirm restore",
        ),
        key="db_dump_latest_confirm_text",
    )
    latest_ready = latest_confirm == latest_name
    if st.button(
        _text(texts, "db_dump_restore_latest", "Restore latest dump"),
        key="db_dump_restore_latest_btn",
        disabled=not latest_ready,
    ):
        _run_restore(texts, latest_name)


def _run_restore(texts, dump_name):
    try:
        db_backup.assert_platform_admin()
        result = db_backup.restore_for_admin(dump_name)
        st.session_state["db_dump_reset_confirm"] = True
        st.session_state["db_dump_flash"] = (
            "success",
            _text(texts, "db_dump_restored", "Database restored")
            + f": {result['name']}. "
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


def show_db_management():
    """Render the existing table, column, backup, and Danger Zone workflow."""
    from fTrees import show_back_end

    texts = _texts()
    st.title(_phrase(texts, "DB", "table", "management", fallback="Database Management"))
    st.caption(
        _text(
            texts,
            "danger_zone",
            "Danger Zone",
        )
        + " — "
        + "Advanced schema and backup tools. Changes here can destroy data."
    )

    show_whole_database_backup()

    available_tables = init_db_management()
    if not available_tables:
        st.info(_text(texts, "no_tables", "No tables found in the database."))
        return

    selected_table = st.selectbox(
        _phrase(texts, "select", "table", fallback="Select Table"),
        available_tables,
    )
    if not selected_table:
        return

    st.subheader(
        f"{_phrase(texts, 'table', 'structure', fallback='Table Structure')}: {selected_table}"
    )
    columns = get_table_structure(selected_table)
    cu.update_context({
        "fss": {
            "db_tables": available_tables,
            "db_table": selected_table,
        }
    })

    if columns:
        st.table(structure_display_rows(columns, texts))

        with st.expander(_text(texts, "danger_zone", "Danger Zone"), expanded=False):
            st.warning("⚠️ This action cannot be undone!")
            if st.button(f"Drop Table '{selected_table}'", type="primary"):
                if drop_table(selected_table):
                    st.success(f"Dropped table '{selected_table}'")
                    st.rerun()
                else:
                    st.error(f"❌ Failed to drop table '{selected_table}'")

        with st.expander(
            _phrase(texts, "add", "column", fallback="Add Column"),
            expanded=False,
        ):
            with st.form("add_column_form"):
                new_col_name = st.text_input("Column Name")
                col_type = st.selectbox(
                    "Data Type",
                    ["INTEGER", "TEXT", "REAL", "BLOB", "NUMERIC"],
                )
                is_nullable = st.checkbox("Allow NULL", value=True)
                default_value = st.text_input("Default Value", "")

                if st.form_submit_button("Add Column"):
                    if new_col_name:
                        try:
                            stmt = (
                                f"ALTER TABLE {dbm.quote_ident(selected_table)} "
                                f"ADD COLUMN {dbm.quote_ident(new_col_name)} {col_type}"
                            )
                            if not is_nullable:
                                stmt += " NOT NULL"
                            if default_value:
                                stmt += f" DEFAULT '{default_value}'"

                            with dbm.get_db_connection() as conn:
                                conn.execute(stmt)
                                conn.commit()
                            st.success(
                                f"Added column '{new_col_name}' to table '{selected_table}'"
                            )
                            st.rerun()
                        except (DatabaseError, ValueError) as e:
                            fu.show_user_error("❌ Error adding column", e)
                    else:
                        st.error("❌ Please enter a column name")

        with st.expander(
            _phrase(texts, "remove", "column", fallback="Remove Column"),
            expanded=False,
        ):
            if len(columns) > 1:
                with st.form("remove_column_form"):
                    col_to_remove = st.selectbox(
                        _phrase(texts, "select", "column", fallback="Select Column")
                        + " to remove",
                        [col[1] for col in columns if col[1] != "id"],
                    )

                    if st.form_submit_button("Remove Column"):
                        if remove_column_if_exists(selected_table, col_to_remove):
                            st.success(
                                f"Removed column '{col_to_remove}' from table '{selected_table}'"
                            )
                            st.rerun()
                        else:
                            st.error(f"❌ Failed to remove column '{col_to_remove}'")
            else:
                st.warning("⚠️ Cannot remove the last column from a table")

    show_back_end(available_tables)


if __name__ == "__main__":
    cu.init_session_state()
    cu.apply_ui_preferences()
    require_role(dbm.User_State["p_admin"])
    from fTrees import show_padmin_sidebar

    show_padmin_sidebar()
    show_db_management()
