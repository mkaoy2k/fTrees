"""Database table management for platform admins.

Schema viewing, column changes, backup import/export, and the Danger Zone
live on this page so Platform Admin Home can stay a read-only overview.
Only ``users.is_admin == 2`` may open it.
"""
import streamlit as st

import context_utils as cu
import db_utils as dbm
import funcUtils as fu
from db_connection import DatabaseError
from nav import require_role
from ops_dbMgmt import (
    drop_table,
    get_table_structure,
    init_db_management,
    remove_column_if_exists,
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
        column_data = []
        for col in columns:
            column_data.append({
                "Column Name": col[1],
                "Data Type": col[2],
                "Allow NULL": "No" if col[3] else "Yes",
                "Default": col[4] or "None",
                "Primary Key": "Yes" if col[5] else "No",
            })
        st.table(column_data)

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
