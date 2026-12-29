#!/usr/bin/env python3
"""
Restore PostgreSQL database from a dump file in the data folder.

This script checks the dump, then restores it in one transaction so a failed
restore rolls back. Lock waits are limited. A safety dump of the current
database is taken first; restore aborts if that dump fails.

Usage:
    python restore_db.py <dump_file>
    python restore_db.py --list          # List available dump files
    python restore_db.py --latest       # Restore the latest backup

Credentials come from the same settings the app uses (.env, DB_* or DATABASE_URL).
The password is never placed on the command line.

Prerequisites:
    PostgreSQL client tools must be installed (pg_restore command)
    On macOS: brew install postgresql
    On Ubuntu/Debian: sudo apt-get install postgresql-client
"""
import sys
from pathlib import Path

from dotenv import load_dotenv

from db_backup import (
    BackupError,
    backup_dir,
    latest_dump,
    list_dumps,
    reload_db_config,
    restore_database,
)


def list_available_backups():
    """List all available dump files in the data directory."""
    data_dir = backup_dir()
    if not data_dir.exists():
        print(f"Data directory '{data_dir}' does not exist.")
        return []

    dump_files = list_dumps(data_dir)
    if not dump_files:
        print("No dump files found in the data directory.")
        return []

    print("\nAvailable backup files:")
    print("-" * 50)
    for i, dump_file in enumerate(dump_files, 1):
        mtime_str = dump_file.modified.strftime("%Y-%m-%d %H:%M:%S")
        print(f"{i}. {dump_file.name}")
        print(f"   Size: {dump_file.size:,} bytes | Modified: {mtime_str}")
    print("-" * 50)
    return dump_files


def get_latest_backup():
    """Get the most recent backup file."""
    latest = latest_dump()
    return latest.path if latest else None


def restore_from_path(dump_path: Path):
    """Restore database from a dump file using pg_restore."""
    if not dump_path.exists():
        print(f"✗ Dump file not found: {dump_path}")
        return False

    print("Starting database restore...")
    print(f"Dump file: {dump_path}")
    print(f"File size: {dump_path.stat().st_size:,} bytes")
    print("-" * 50)
    print("⚠️  WARNING: This will replace existing database objects!")
    print("A safety dump of the current database is taken first.")
    print("-" * 50)

    response = input("Do you want to proceed? (yes/no): ").strip().lower()
    if response not in ["yes", "y"]:
        print("Restore cancelled.")
        return False

    print("\nRestoring database...")
    print("-" * 50)

    try:
        result = restore_database(dump_path)
    except BackupError as exc:
        print("-" * 50)
        print("✗ Restore failed!")
        print(f"Error: {exc}")
        return False

    print("-" * 50)
    print("✓ Restore completed successfully!")
    print(f"✓ Database '{result['database']}' has been restored from {result['name']}")
    print(f"✓ Safety dump: {result['safety_name']}")
    print("Restart FamilyTreesOps and the article editor so they reconnect.")
    return True


def main():
    """Main entry point for the script."""
    load_dotenv()
    reload_db_config()

    if len(sys.argv) < 2:
        print("Usage:")
        print("  python restore_db.py <dump_file>")
        print("  python restore_db.py --list")
        print("  python restore_db.py --latest")
        print("\nExamples:")
        print("  python restore_db.py data/ftrees-backup-2026-12-29.dump")
        print("  python restore_db.py --list")
        print("  python restore_db.py --latest")
        sys.exit(1)

    arg = sys.argv[1]

    if arg == "--list":
        list_available_backups()
        sys.exit(0)

    if arg == "--latest":
        latest = get_latest_backup()
        if not latest:
            print("No backup files found.")
            sys.exit(1)
        print(f"Latest backup: {latest.name}")
        success = restore_from_path(latest)
        sys.exit(0 if success else 1)

    dump_path = Path(arg)
    data_dir = backup_dir()
    if not dump_path.exists() and not dump_path.is_absolute():
        dump_path = data_dir / arg

    success = restore_from_path(dump_path)
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
