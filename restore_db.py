#!/usr/bin/env python3
"""
Restore PostgreSQL database from a dump file in the data folder.

This script uses pg_restore with the --clean flag to drop existing
database objects before restoring from the specified dump file.

Usage:
    python restore_db.py <dump_file>
    python restore_db.py --list          # List available dump files
    python restore_db.py --latest       # Restore the latest backup

Credentials are loaded from the .env file.

Prerequisites:
    PostgreSQL client tools must be installed (pg_restore command)
    On macOS: brew install postgresql
    On Ubuntu/Debian: sudo apt-get install postgresql-client
"""
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Get database credentials from .env
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "ftrees")
DB_USER = os.getenv("DB_USER", "ftrees")
DB_PASSWORD = os.getenv("DB_PASSWORD", "ftrees")

# Set up paths
DATA_DIR = Path("data")


def list_available_backups():
    """List all available dump files in the data directory."""
    if not DATA_DIR.exists():
        print(f"Data directory '{DATA_DIR}' does not exist.")
        return []
    
    dump_files = sorted(DATA_DIR.glob("ftrees-backup-*.dump"), reverse=True)
    
    if not dump_files:
        print("No dump files found in the data directory.")
        return []
    
    print("\nAvailable backup files:")
    print("-" * 50)
    for i, dump_file in enumerate(dump_files, 1):
        file_size = dump_file.stat().st_size
        file_mtime = datetime.fromtimestamp(dump_file.stat().st_mtime)
        mtime_str = file_mtime.strftime("%Y-%m-%d %H:%M:%S")
        print(f"{i}. {dump_file.name}")
        print(f"   Size: {file_size:,} bytes | Modified: {mtime_str}")
    print("-" * 50)
    
    return dump_files


def get_latest_backup():
    """Get the most recent backup file."""
    dump_files = sorted(DATA_DIR.glob("ftrees-backup-*.dump"), 
                       key=lambda p: p.stat().st_mtime, reverse=True)
    return dump_files[0] if dump_files else None


def restore_database(dump_path: Path):
    """Restore database from a dump file using pg_restore.
    
    Args:
        dump_path: Path to the dump file to restore from
    """
    if not dump_path.exists():
        print(f"✗ Dump file not found: {dump_path}")
        return False
    
    # Construct pg_restore command
    # PGPASSWORD is used to avoid password prompt
    env = os.environ.copy()
    env["PGPASSWORD"] = DB_PASSWORD
    
    pg_restore_cmd = [
        "pg_restore",
        "-h", DB_HOST,
        "-p", DB_PORT,
        "-U", DB_USER,
        "-d", DB_NAME,
        "--clean",  # Drop existing database objects before restoring
        "--if-exists",  # Use IF EXISTS when dropping objects
        "-c",  # Clean (drop) database objects before restoring
        "-v",  # verbose
        str(dump_path),
    ]
    
    print(f"Starting database restore...")
    print(f"Database: {DB_NAME}")
    print(f"Host: {DB_HOST}:{DB_PORT}")
    print(f"Dump file: {dump_path}")
    print(f"File size: {dump_path.stat().st_size:,} bytes")
    print("-" * 50)
    print("⚠️  WARNING: This will drop existing database objects!")
    print("-" * 50)
    
    # Ask for confirmation
    response = input("Do you want to proceed? (yes/no): ").strip().lower()
    if response not in ["yes", "y"]:
        print("Restore cancelled.")
        return False
    
    print("\nRestoring database...")
    print("-" * 50)
    
    try:
        # Run pg_restore
        result = subprocess.run(
            pg_restore_cmd,
            env=env,
            check=True,
            capture_output=True,
            text=True
        )
        
        print(result.stdout)
        print("-" * 50)
        print(f"✓ Restore completed successfully!")
        print(f"✓ Database '{DB_NAME}' has been restored from {dump_path.name}")
        return True
        
    except subprocess.CalledProcessError as e:
        print("-" * 50)
        print(f"✗ Restore failed!")
        print(f"Error: {e}")
        print(f"Stderr: {e.stderr}")
        return False
    except FileNotFoundError:
        print("-" * 50)
        print("✗ pg_restore command not found!")
        print("Please ensure PostgreSQL client tools are installed.")
        print("On macOS: brew install postgresql")
        print("On Ubuntu/Debian: sudo apt-get install postgresql-client")
        return False


def main():
    """Main entry point for the script."""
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
    
    elif arg == "--latest":
        latest = get_latest_backup()
        if not latest:
            print("No backup files found.")
            sys.exit(1)
        print(f"Latest backup: {latest.name}")
        success = restore_database(latest)
        sys.exit(0 if success else 1)
    
    else:
        # Restore from specified file
        dump_path = Path(arg)
        
        # If only filename is provided, check in data directory
        if not dump_path.exists() and not dump_path.is_absolute():
            dump_path = DATA_DIR / arg
        
        success = restore_database(dump_path)
        sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
