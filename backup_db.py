#!/usr/bin/env python3
"""
Dump the entire PostgreSQL database to a .dump file in the data folder.

The dump file is named: ftrees-backup-YYYY-MM-DD.dump
If that file already exists, a time suffix is added and the earlier dump is kept.
Credentials come from the same settings the app uses (.env, DB_* or DATABASE_URL).
The password is never placed on the command line.

Prerequisites:
    PostgreSQL client tools must be installed (pg_dump)
    On macOS: brew install postgresql
    On Ubuntu/Debian: sudo apt-get install postgresql-client

The dump is written to a temporary file and then renamed, so a failed backup
cannot destroy a good dump. A second backup on the same day keeps the earlier
file. After a successful backup, dump files older than 30 days are removed
from the data folder.
"""
import sys

from dotenv import load_dotenv

from db_backup import BackupError, backup_database, backup_dir, reload_db_config


def main():
    load_dotenv()
    reload_db_config()
    data_dir = backup_dir()
    data_dir.mkdir(parents=True, exist_ok=True)

    print("Starting database backup...")
    print(f"Output folder: {data_dir}")
    print("-" * 50)

    try:
        result = backup_database(data_dir=data_dir)
    except BackupError as exc:
        print("-" * 50)
        print("✗ Backup failed!")
        print(f"Error: {exc}")
        return 1

    print("-" * 50)
    print("✓ Backup completed successfully!")
    print(f"✓ Dump file created: {result['path']}")
    print(f"✓ File size: {result['size']:,} bytes")
    print("-" * 50)
    print("Cleaning up backups older than 30 days...")
    if not result["removed"]:
        print("  No old backups to remove.")
    else:
        for name in result["removed"]:
            print(f"  Removed: {name}")
        print(f"✓ Removed {len(result['removed'])} old backup(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
