#!/usr/bin/env python3
"""
Dump the entire PostgreSQL database to a .dump file in the data folder.

The dump file is named: ftrees-backup-YYYY-MM-DD.dump
Credentials are loaded from the .env file.
Prerequisites:
    PostgreSQL client tools must be installed (pg_restore command)
    On macOS: brew install postgresql
    On Ubuntu/Debian: sudo apt-get install postgresql-client

After a successful backup, the script automatically removes dump files
older than 30 days from the data folder to save disk space.
"""
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv


def cleanup_old_backups(data_dir: Path, current_dump_path: Path, days: int = 30):
    """Remove dump files older than specified days.
    
    Args:
        data_dir: Path to the data directory containing backup files
        current_dump_path: Path to the dump file just created (to skip)
        days: Number of days to keep backups (default: 30)
    """
    cutoff_date = datetime.now() - timedelta(days=days)
    removed_count = 0
    removed_size = 0
    
    print("-" * 50)
    print(f"Cleaning up backups older than {days} days...")
    
    # Find all .dump files in the data directory
    for dump_file in data_dir.glob("ftrees-backup-*.dump"):
        # Skip the file we just created
        if dump_file == current_dump_path:
            continue
        
        # Get file modification time
        file_mtime = datetime.fromtimestamp(dump_file.stat().st_mtime)
        
        # Check if file is older than cutoff date
        if file_mtime < cutoff_date:
            file_size = dump_file.stat().st_size
            dump_file.unlink()
            removed_count += 1
            removed_size += file_size
            print(f"  Removed: {dump_file.name} ({file_size:,} bytes)")
    
    if removed_count == 0:
        print("  No old backups to remove.")
    else:
        print(f"✓ Removed {removed_count} old backup(s)")
        print(f"✓ Freed {removed_size:,} bytes")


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
DATA_DIR.mkdir(exist_ok=True)

# Generate dump filename with today's date
today = datetime.now().strftime("%Y-%m-%d")
dump_filename = f"ftrees-backup-{today}.dump"
dump_path = DATA_DIR / dump_filename

# Construct pg_dump command
# PGPASSWORD is used to avoid password prompt
env = os.environ.copy()
env["PGPASSWORD"] = DB_PASSWORD

pg_dump_cmd = [
    "pg_dump",
    "-h", DB_HOST,
    "-p", DB_PORT,
    "-U", DB_USER,
    "-d", DB_NAME,
    "-F", "c",  # custom format
    "-f", str(dump_path),
    "-v",  # verbose
]

print(f"Starting database backup...")
print(f"Database: {DB_NAME}")
print(f"Host: {DB_HOST}:{DB_PORT}")
print(f"Output file: {dump_path}")
print("-" * 50)

try:
    # Run pg_dump
    result = subprocess.run(
        pg_dump_cmd,
        env=env,
        check=True,
        capture_output=True,
        text=True
    )
    
    print(result.stdout)
    print("-" * 50)
    print(f"✓ Backup completed successfully!")
    print(f"✓ Dump file created: {dump_path}")
    print(f"✓ File size: {dump_path.stat().st_size:,} bytes")
    
    # Clean up old backup files (older than 30 days)
    cleanup_old_backups(DATA_DIR, dump_path)
    
except subprocess.CalledProcessError as e:
    print("-" * 50)
    print(f"✗ Backup failed!")
    print(f"Error: {e}")
    print(f"Stderr: {e.stderr}")
    exit(1)
except FileNotFoundError:
    print("-" * 50)
    print("✗ pg_dump command not found!")
    print("Please ensure PostgreSQL client tools are installed.")
    print("On macOS: brew install postgresql")
    print("On Ubuntu/Debian: sudo apt-get install postgresql-client")
    exit(1)
