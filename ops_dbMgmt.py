"""
Database Management Operations

This module contains core database operations for the admin interface.
"""
import re
import db_utils as dbm
from db_connection import DatabaseError
import logging
from dotenv import load_dotenv
import os

# Column definitions accepted by the admin "add column" action.
_COLUMN_DEFINITION = re.compile(r"^[A-Za-z0-9_ (),'.+-]+$")

# Load environment variables from .env file
load_dotenv(".env")

# Configure log for this module
log = logging.getLogger(__name__)
# Set log level from environment variable or default to WARNING
log_level = os.getenv('LOGGING', 'WARNING').upper()
log.setLevel(getattr(logging, log_level, logging.WARNING))

# Configure console handler for debug output
console_handler = logging.StreamHandler()
console_handler.setLevel(log_level)
formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(filename)s:%(lineno)d - %(message)s')
console_handler.setFormatter(formatter)
log.addHandler(console_handler)

def init_db_management():
    """Initialize database management"""
    try:
        log.debug("Initializing database management")
        return get_tables()
    except DatabaseError as e:
        log.error(f"Database error: {e}")
        return []

def get_table_structure(table_name):
    """Get the structure of a table.

    Rows match the old PRAGMA table_info positions the admin page reads:
    name, type, not-null, default, primary key.
    """
    try:
        dbm.quote_ident(table_name)
        with dbm.get_db_connection() as conn:
            rows = conn.execute(
                """
                SELECT
                    c.ordinal_position,
                    c.column_name,
                    c.data_type,
                    CASE WHEN c.is_nullable = 'NO' THEN 1 ELSE 0 END AS notnull,
                    c.column_default,
                    CASE WHEN pk.column_name IS NULL THEN 0 ELSE 1 END AS is_pk
                FROM information_schema.columns AS c
                LEFT JOIN (
                    SELECT kcu.column_name
                    FROM information_schema.table_constraints AS tc
                    JOIN information_schema.key_column_usage AS kcu
                      ON tc.constraint_schema = kcu.constraint_schema
                     AND tc.constraint_name = kcu.constraint_name
                     AND tc.table_name = kcu.table_name
                    WHERE tc.constraint_type = 'PRIMARY KEY'
                      AND tc.table_schema = current_schema()
                      AND tc.table_name = %s
                ) AS pk ON pk.column_name = c.column_name
                WHERE c.table_schema = current_schema()
                  AND c.table_name = %s
                ORDER BY c.ordinal_position
                """,
                (table_name, table_name),
            ).fetchall()
        return [
            (
                row["ordinal_position"],
                row["column_name"],
                row["data_type"],
                row["notnull"],
                row["column_default"],
                row["is_pk"],
            )
            for row in rows
        ]
    except (DatabaseError, ValueError) as e:
        log.error(f"Error getting table structure: {e}")
        return []

def drop_table(table_name):
    """Drop a table from the database"""
    try:
        with dbm.get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(f"DROP TABLE IF EXISTS {dbm.quote_ident(table_name)}")
            conn.commit()
            return True
    except (DatabaseError, ValueError) as e:
        log.error(f"Error dropping table: {e}")
        return False

def init_admin_features():
    """Initialize admin features by adding necessary columns to user table"""
    try:
        with dbm.get_db_connection() as conn:
            cursor = conn.cursor()
            users = dbm.quote_ident(dbm.db_tables['users'])
            columns = dbm.get_table_columns(dbm.db_tables['users'])
            
            # Add password_hash column if it doesn't exist
            if 'password_hash' not in columns:
                cursor.execute(f"ALTER TABLE {users} ADD COLUMN password_hash TEXT")
            
            # Add salt column if it doesn't exist
            if 'salt' not in columns:
                cursor.execute(f"ALTER TABLE {users} ADD COLUMN salt TEXT")
            
            # Add is_admin column if it doesn't exist
            if 'is_admin' not in columns:
                cursor.execute(f"ALTER TABLE {users} ADD COLUMN is_admin INTEGER DEFAULT 0")
            
            conn.commit()
            return True
            
    except (DatabaseError, ValueError) as e:
        log.error(f"Error initializing admin features: {e}")
        return False


def add_column_if_not_exists(table_name, column_name, column_definition):
    """
    Add a column to the specified table if it doesn't exist
    
    Args:
        table_name (str): Name of the table
        column_name (str): Name of the column to add
        column_definition (str): Column definition (e.g., "TEXT NOT NULL DEFAULT 'US'")
    """
    try:
        if not _COLUMN_DEFINITION.fullmatch(column_definition or ""):
            log.error("Rejected column definition: %s", column_definition)
            return False
        with dbm.get_db_connection() as conn:
            cursor = conn.cursor()
            table = dbm.quote_ident(table_name)
            column = dbm.quote_ident(column_name)
            columns = dbm.get_table_columns(table_name)
            
            if column_name not in columns:
                # Column doesn't exist, add it
                alter_table_sql = f"ALTER TABLE {table} ADD COLUMN {column} {column_definition}"
                cursor.execute(alter_table_sql)
                conn.commit()
                return True
            return True  # Column already exists
            
    except (DatabaseError, ValueError) as e:
        log.error(f"Error adding column: {e}")
        return False

def remove_column_if_exists(table_name, column_name):
    """
    Remove a column from a table if it exists
    
    Args:
        table_name (str): Name of the table
        column_name (str): Name of the column to remove
    """
    try:
        with dbm.get_db_connection() as conn:
            cursor = conn.cursor()
            
            table = dbm.quote_ident(table_name)
            dbm.quote_ident(column_name)
            columns = dbm.get_table_columns(table_name)

            if column_name in columns:
                if len(columns) < 2:
                    print(f"No columns found in table: {table_name}")
                    return False
                cursor.execute(
                    f"ALTER TABLE {table} DROP COLUMN {dbm.quote_ident(column_name)}"
                )
                conn.commit()
                return True
            return False  # Column doesn't exist
            
    except (DatabaseError, ValueError) as e:
        log.error(f"Error removing column: {e}")
        return False

def _schema_label(texts, key, fallback):
    """Localized schema label, or the English default when the catalog is missing it."""
    if not isinstance(texts, dict):
        return fallback
    value = texts.get(key)
    return value if isinstance(value, str) and value else fallback


def structure_display_rows(columns, texts=None):
    """Format PRAGMA-style table_info rows for the admin schema table.

    Headers use L10N keys when present: column_name, data_type, allow_null,
    column_default, primary_key, yes, no, and none. English defaults keep the
    current admin table readable when a catalog has not been loaded.
    """
    name_h = _schema_label(texts, "column_name", "Column Name")
    type_h = _schema_label(texts, "data_type", "Data Type")
    null_h = _schema_label(texts, "allow_null", "Allow NULL")
    default_h = _schema_label(texts, "column_default", "Default")
    pk_h = _schema_label(texts, "primary_key", "Primary Key")
    yes = _schema_label(texts, "yes", "Yes")
    no = _schema_label(texts, "no", "No")
    none = _schema_label(texts, "none", "None")
    rows = []
    for col in columns or []:
        rows.append({
            name_h: col[1],
            type_h: col[2],
            null_h: no if col[3] else yes,
            default_h: col[4] or none,
            pk_h: yes if col[5] else no,
        })
    return rows


def get_tables():
    """Get list of all tables in the database"""
    try:
        with dbm.get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT table_name AS name
                FROM information_schema.tables
                WHERE table_schema = current_schema()
                  AND table_type = 'BASE TABLE'
                ORDER BY table_name
                """
            )
            return [row["name"] for row in cursor.fetchall()]
    except DatabaseError as e:
        log.error(f"Error getting tables: {e}")
        return []
